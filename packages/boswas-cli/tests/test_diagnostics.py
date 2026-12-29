"""`boswas diagnostics`: what is taken out, what a failing part costs, how the report is saved (ADR-0102)."""

from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from boswas_cli import diagnostics, main, mcp

# Assembled here so that no file of the tree holds what looks like a credential.
TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
LOG = "\n".join((
    "2026-12-29T10:00:01+0000 lenovo-t14 NetworkManager[801]: <warn> device (wlp2s0): link down",
    "2026-12-29T10:00:02+0000 lenovo-t14 boswas-shell[1500]: cannot read /home/priya/.config/boswas/shell.toml",
    f"2026-12-29T10:00:03+0000 lenovo-t14 git[1701]: remote: token {TOKEN} was rejected",
    "2026-12-29T10:00:04+0000 lenovo-t14 kernel: wlp2s0: deauthenticating from 3c:22:fb:01:02:03 by local choice",
    "2026-12-29T10:00:05+0000 lenovo-t14 sshd[99]: Accepted password for priya from 192.168.1.20 port 51000",
    "2026-12-29T10:00:06+0000 lenovo-t14 mail[7]: delivered to priya.sharma@example.org",
))


class ScrubTest(unittest.TestCase):
    def scrub(self, text: str) -> tuple[str, int]:
        return diagnostics.scrub(text, user="priya", home="/home/priya", host="lenovo-t14")

    def test_what_identifies_the_person_or_opens_a_door_is_taken_out(self):
        text, count = self.scrub(LOG)
        for gone in ("priya", "lenovo-t14", TOKEN, "3c:22:fb:01:02:03", "example.org", "/home/"):
            self.assertNotIn(gone, text, gone)
        self.assertIn("HOST boswas-shell[1500]: cannot read ~/.config/boswas/shell.toml", text)
        self.assertIn("deauthenticating from MAC by local choice", text)
        self.assertIn("Accepted password for USER from 192.168.1.20", text, "network addresses stay, as the top says")
        self.assertGreaterEqual(count, 11)

    def test_a_name_is_taken_out_as_a_word_only(self):
        text, _count = diagnostics.scrub("anna opened banana.txt in /home/anna and /home/annabel", user="anna",
                                         home="/home/anna", host="pc")
        self.assertEqual(text, "USER opened banana.txt in ~ and /home/annabel")
        # Names too short or too common to be told from ordinary words are left: they would garble the report.
        self.assertEqual(diagnostics.scrub("al at localhost as root", user="al", home="", host="localhost"),
                         ("al at localhost as root", 0))
        self.assertEqual(diagnostics.scrub("root did it", user="root", home="/root", host="")[0], "root did it")

    def test_nothing_to_take_out_changes_nothing(self):
        self.assertEqual(self.scrub("kernel: usb 1-2: new high-speed USB device"),
                         ("kernel: usb 1-2: new high-speed USB device", 0))


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home" / "priya"
        self.home.mkdir(parents=True)
        self.environ = {"HOME": str(self.home)}
        self.calls: list[list[str]] = []
        self.log = (0, LOG.replace("/home/priya", str(self.home)), "")

        def run(argv, timeout, **_more):
            self.calls.append(list(argv))
            return self.log
        for patcher in (mock.patch.object(mcp, "_run", run),
                        mock.patch.object(diagnostics.system, "run", lambda argv, timeout=10.0: (
                            0, "boswas-cli 3.0~alpha1 ii \nboswas-apps 3.0~alpha1 ii ")),
                        mock.patch.object(diagnostics.os, "uname", lambda: mock.Mock(nodename="lenovo-t14.lan")),
                        mock.patch.object(diagnostics.pwd, "getpwuid", lambda uid: mock.Mock(
                            pw_name="priya", pw_dir=str(self.home)))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_report_has_its_parts_and_says_what_it_left_out(self):
        report = diagnostics.collect(50, environ=self.environ, now=0)
        text = report["text"]
        self.assertTrue(text.startswith("Boswas OS diagnostics, made 1970-01-01 00:00 UTC with `boswas diagnostics`.\n"))
        self.assertIn("Read this before you give it to anyone.", text)
        for title in ("== System ==", "== Security checks ==", "== Boswas packages ==",
                      "== Warnings and errors since this start (at most 50 lines) =="):
            self.assertIn("\n" + title + "\n", text)
        self.assertIn("boswas-apps 3.0~alpha1 ii\nboswas-cli 3.0~alpha1 ii\n", text)
        self.assertEqual(self.calls, [["/usr/bin/journalctl", "--no-pager", "-o", "short-iso", "-b", "-p", "warning",
                                       "-n", "50"]])
        for gone in ("priya", "lenovo-t14", TOKEN, str(self.home)):
            self.assertNotIn(gone, text)
        self.assertEqual([part["name"] for part in report["parts"]][:3], ["System", "Security checks", "Boswas packages"])
        self.assertEqual(report["removed"], sum(part["removed"] for part in report["parts"]))
        self.assertGreaterEqual(report["parts"][3]["removed"], 11)
        self.assertTrue(text.endswith(f"({report['removed']} things taken out as described at the top.)\n"))

    def test_a_part_that_cannot_be_made_does_not_cost_the_others(self):
        self.log = (1, "", "No journal files were opened due to insufficient permissions.")
        with mock.patch.object(diagnostics, "_checks", side_effect=RuntimeError("boom /home/priya")):
            text = diagnostics.collect(environ=self.environ)["text"]
        self.assertIn("== Security checks ==\n(this part could not be made: RuntimeError)\n", text)
        self.assertIn("(the log could not be read: No journal files were opened due to insufficient permissions.)", text)
        self.assertIn("== System ==\nVersion:", text)
        self.log = (0, "\n", "")
        self.assertIn("(no warnings or errors since this start)", diagnostics.collect(environ=self.environ)["text"])

    def test_the_number_of_lines_is_bounded(self):
        for wrong in (0, -1, 501, True, "50", 2.5, None):
            with self.assertRaises(diagnostics.DiagnosticsError, msg=repr(wrong)):
                diagnostics.collect(wrong, environ=self.environ)
        self.assertEqual(self.calls, [])

    def test_saving_makes_a_new_file_of_the_person_and_never_writes_over_one(self):
        path = diagnostics.default_path(self.environ, now=0)
        self.assertRegex(path, r"/home/priya/boswas-diagnostics-\d{8}-\d{6}\.txt$")
        saved = diagnostics.save("the report\n", path)
        self.assertEqual(Path(saved).read_text(), "the report\n")
        self.assertEqual(stat.S_IMODE(os.stat(saved).st_mode), 0o600)
        with self.assertRaises(diagnostics.DiagnosticsError) as caught:
            diagnostics.save("again\n", path)
        self.assertIn("exists already", str(caught.exception))
        self.assertEqual(Path(saved).read_text(), "the report\n")
        target = self.home / "precious.txt"
        target.write_text("keep")
        (self.home / "link.txt").symlink_to(target)
        with self.assertRaises(diagnostics.DiagnosticsError):
            diagnostics.save("x", str(self.home / "link.txt"))
        (self.home / "dangling.txt").symlink_to(self.home / "not-there.txt")
        with self.assertRaises(diagnostics.DiagnosticsError):
            diagnostics.save("x", str(self.home / "dangling.txt"))
        self.assertFalse((self.home / "not-there.txt").exists())
        self.assertEqual(target.read_text(), "keep")
        with self.assertRaises(diagnostics.DiagnosticsError):
            diagnostics.save("x", str(self.home / "no-folder" / "report.txt"))
        with self.assertRaises(diagnostics.DiagnosticsError):
            diagnostics.default_path({"HOME": "relative"})

    def boswas(self, *words: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.dict(os.environ, self.environ):
            code = main.main(["diagnostics", *words])
        return code, out.getvalue(), err.getvalue()

    def test_printed_it_is_the_preview_and_nothing_is_written(self):
        code, out, err = self.boswas()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("== System ==", out)
        self.assertTrue(out.rstrip().endswith("`boswas diagnostics --save` writes this text to a file of yours."))
        self.assertEqual(list(self.home.iterdir()), [], "nothing was saved")
        self.assertEqual(self.calls[-1][-1], "200")

    def test_saved_it_is_the_text_that_was_shown(self):
        code, out, _err = self.boswas("--save", "--lines", "20")
        self.assertEqual(code, 0)
        files = list(self.home.iterdir())
        self.assertEqual(len(files), 1)
        self.assertIn(f"Saved to {files[0]} (readable only by you).", out)
        self.assertIn("Nothing was sent anywhere.", out)
        text = files[0].read_text()
        self.assertIn("(at most 20 lines)", text)
        self.assertNotIn("priya", text)
        named = self.home / "for-it.txt"
        self.assertEqual(self.boswas("--save", str(named))[0], 0)
        self.assertTrue(named.read_text().startswith("Boswas OS diagnostics, made "))
        code, out, err = self.boswas("--save", str(named))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("exists already", err)

    def test_json_and_a_wrong_number(self):
        code, out, _err = self.boswas("--json")
        document = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(document["command"], "diagnostics")
        self.assertIsNone(document["saved"])
        self.assertEqual(len(document["parts"]), 4)
        self.assertIn("== System ==", document["text"])
        code, out, _err = self.boswas("--json", "--save")
        document = json.loads(out)
        self.assertTrue(os.path.isfile(document["saved"]))
        self.assertNotIn("text", document, "the text is in the file")
        code, _out, err = self.boswas("--lines", "9999")
        self.assertEqual(code, 2)
        self.assertIn("--lines is a number from 1 to 500", err)


if __name__ == "__main__":
    unittest.main()
