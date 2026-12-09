"""The toolkit's SVG icon engine survives a QIcon "detach" (Qt calling clone()).

PySide6 deletes the engine a Python clone() returns as soon as the call returns; the icon then draws through a
dangling pointer and the program dies with SIGSEGV (Debian 13's PySide6 6.8.2.1 and 6.12). Each case runs in a
child process, so that the crash of the old code is a failure here and not the end of the test run.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import unittest

import support

CHILD = textwrap.dedent("""
    import gc, sys
    sys.path.insert(0, sys.argv[1])
    from PySide6.QtGui import QIcon, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication([])
    from boswas_fluent import icons
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16"/></svg>'
    icon = QIcon(icons.SvgIconEngine(svg, None))
    copies = []
    for round_ in range(3):
        copy = QIcon(icon)
        copy.addPixmap(QPixmap(8, 8))            # changes a copy: Qt detaches it and calls clone()
        button = QPushButton("x")
        button.setIcon(copy)
        copies.append(button)
        del copy
        gc.collect()
    for button in copies:
        pixmap = QPixmap(32, 32)
        painter = QPainter(pixmap)
        button.icon().paint(painter, 0, 0, 32, 32)
        painter.end()
        assert not button.icon().pixmap(16, 16).isNull()
    copies.clear()
    gc.collect()
    icon.addPixmap(QPixmap(4, 4))
    print("kept", sum(1 for kept in icons._clones if icons.isValid(kept)), flush=True)
    print("ALIVE", flush=True)
""")


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class CloneTest(unittest.TestCase):
    def test_a_detached_copy_of_a_toolkit_icon_paints(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        result = subprocess.run([sys.executable, "-c", CHILD, str(support.QT_DIR)], capture_output=True, text=True,
                                timeout=120, env=env)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertIn("ALIVE", result.stdout)
        # Clones whose icons are gone are let go (at most the one made last is still there).
        kept = int(result.stdout.split("kept ", 1)[1].split()[0])
        self.assertLessEqual(kept, 1)


if __name__ == "__main__":
    unittest.main()
