"""An application started with standard error on /dev/null (as the desktop starts them) leaves its last words in
the journal: Python's traceback of a crash, an uncaught exception, Qt's fatal messages.

A stand-in journald listens on a stream socket in a temporary directory; each case runs in a child process.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest

import support

CHILD = textwrap.dedent("""
    import sys
    sys.path.insert(0, sys.argv[1])
    from boswas_fluent import diagnostics
    print(diagnostics.keep("com.example.Crashes", path=sys.argv[2]), flush=True)
    if sys.argv[3] == "segfault":
        import ctypes
        ctypes.string_at(0)
    elif sys.argv[3] == "exception":
        raise RuntimeError("the window could not be built")
    else:
        sys.stderr.write("a Qt warning\\n")
""")


class Journal:
    """Accepts journal streams and keeps what arrives on each."""

    def __init__(self, path: str):
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        self.server.listen(4)
        self.streams: list[bytes] = []
        self.thread = threading.Thread(target=self._accept, daemon=True)
        self.thread.start()

    def _accept(self) -> None:
        try:
            conn, _ = self.server.accept()
        except OSError:
            return
        data = b""
        with conn:
            while chunk := conn.recv(65536):
                data += chunk
        self.streams.append(data)

    def close(self) -> None:
        self.server.close()


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class JournalTest(unittest.TestCase):
    def run_child(self, case: str, stderr=subprocess.DEVNULL):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "stdout")
        journal = Journal(path)
        self.addCleanup(journal.close)
        result = subprocess.run([sys.executable, "-c", CHILD, str(support.QT_DIR), path, case],
                                stdout=subprocess.PIPE, stderr=stderr, timeout=60, text=True)
        journal.thread.join(5)
        return result, b"".join(journal.streams).decode("utf-8", "replace")

    def test_a_crash_leaves_the_python_stack_in_the_journal(self):
        result, text = self.run_child("segfault")
        self.assertEqual(result.returncode, -11)
        self.assertEqual(result.stdout.strip(), "True")
        header, _, body = text.partition("0\n0\n0\n0\n")
        self.assertEqual(header.split("\n")[:3], ["com.example.Crashes", "", "4"])
        self.assertIn("Fatal Python error: Segmentation fault", body)
        self.assertIn('File "<string>"', body)

    def test_an_uncaught_exception_is_in_the_journal(self):
        result, text = self.run_child("exception")
        self.assertEqual(result.returncode, 1)
        self.assertIn("RuntimeError: the window could not be built", text)

    def test_a_standard_error_somebody_reads_is_left_alone(self):
        result, text = self.run_child("warning", stderr=subprocess.PIPE)
        self.assertEqual(result.stdout.strip(), "False")
        self.assertIn("a Qt warning", result.stderr)
        self.assertEqual(text, "")

    def test_without_a_journal_nothing_changes(self):
        from boswas_fluent import diagnostics
        before = diagnostics.stderr_discarded()
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.devnull, "w") as null:
                saved = os.dup(2)
                try:
                    os.dup2(null.fileno(), 2)
                    self.assertTrue(diagnostics.stderr_discarded())
                    self.assertFalse(diagnostics.keep("com.example.App", path=os.path.join(tmp, "missing")))
                finally:
                    os.dup2(saved, 2)
                    os.close(saved)
        self.assertEqual(diagnostics.stderr_discarded(), before)
        with self.assertRaises(ValueError):
            diagnostics.journal_stream("bad id\nwith a line break")


if __name__ == "__main__":
    unittest.main()
