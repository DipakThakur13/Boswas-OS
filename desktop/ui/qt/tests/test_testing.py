"""The helpers for tests themselves: a test that fails half way may not make the run stand still."""

import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

from boswas_fluent import testing
from boswas_fluent.widgets.dialogs import ContentDialog
from boswas_fluent.widgets.window import FluentWindow

ROOT = Path(__file__).resolve().parents[1]


class CleanupTest(unittest.TestCase):
    def test_a_window_that_asks_before_it_closes_is_answered(self):
        ended = []

        class Asks(FluentWindow):
            def closeEvent(self, event) -> None:
                if not self.ask("Close?", "Something still runs.", "Close", "Cancel"):
                    event.ignore()
                    return
                ended.append(True)
                super().closeEvent(event)

        class Inner(testing.FluentTestCase):
            def runTest(self):
                testing.show(self.keep(Asks()))
                self.fail("half way")

        waits = ContentDialog.exec
        result = Inner().run()
        self.assertEqual(len(result.failures), 1, result.errors)
        self.assertIn("half way", result.failures[0][1])
        self.assertEqual(ended, [True], "the window ended what it had started")
        self.assertIs(ContentDialog.exec, waits, "the next test's dialogs wait for its clicks again")

    def test_a_test_that_waits_for_ever_ends_the_run_and_says_where(self):
        code = textwrap.dedent("""
            import time, unittest
            from boswas_fluent import testing
            class Stuck(testing.FluentTestCase):
                HANGS_AFTER = 1
                def test_stuck(self):
                    def waits_for_nobody():
                        time.sleep(60)
                    waits_for_nobody()
            unittest.main()
        """)
        ran = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, capture_output=True, text=True,
                             timeout=50, check=False)
        self.assertNotEqual(ran.returncode, 0)
        self.assertIn("waits_for_nobody", ran.stderr)


if __name__ == "__main__":
    unittest.main()
