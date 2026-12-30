"""The icons of the system theme that Photos paints in the text colour: their engine belongs to Qt alone.

PySide6 6.8 makes an icon engine written in Python a child of the one QIcon it was given to, while Qt shares the
engine among every copy of the icon: the garbage collector, clearing a window that kept such an icon, could
delete the engine under Qt, and what ``QIconEngine.clone`` returns ended before Qt had used it. Both crashed
the interpreter, at the latest when it ended. The engine of Photos (``ui/common.py``) is handed over with
``fluent.icons.engine_icon`` and ``fluent.icons.keep_for_qt`` (desktop/ui/qt/README.md, "Icons"); here it is
held to that, in a process of its own, because what this guards against is a crash of the interpreter.
"""

from __future__ import annotations

import gc
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

from boswas_fluent import testing  # noqa: E402

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QIcon, QIconEngine, QPixmap  # noqa: E402

import boswas_fluent as fluent  # noqa: E402

from boswas_apps.photos.ui import common  # noqa: E402

APPS = Path(__file__).resolve().parents[2]
QT_DIR = Path(fluent.__file__).resolve().parents[1]
SOURCES = APPS / "boswas_apps" / "photos"

class Themed(QIcon):
    """QIcon as the module sees it where the system's icon theme has every icon and Boswas Prism none."""

    @staticmethod
    def hasThemeIcon(_name: str) -> bool:
        return True

    @staticmethod
    def fromTheme(_name: str) -> "QIcon":
        pixmap = QPixmap(16, 16)
        pixmap.fill(fluent.qcolor("text"))
        return QIcon(pixmap)



class IconEngineTest(testing.FluentTestCase):
    def icon(self) -> "QIcon":
        """An icon that Photos (``ui/common.py``) draws with its own engine."""
        with mock.patch.object(fluent, "icon_path", lambda name: None), mock.patch.object(common, "QIcon", Themed), \
                mock.patch.dict(common._action_icons, clear=True):
            return common.action_icon("zoom-in")       # not in the pack: the system's, tinted by the module

    def test_the_collector_cannot_reach_the_engine_through_its_icon(self):
        icon = self.icon()
        self.assertFalse(icon.isNull())
        self.assertEqual([found for found in gc.get_referents(icon) if isinstance(found, QIconEngine)], [])
        image = icon.pixmap(QSize(16, 16)).toImage()
        self.assertTrue(any(image.pixelColor(x, y).alpha() for x in range(16) for y in range(16)), "it paints")
        as_pyside_does = QIcon(common._TintedEngine(Themed.fromTheme("zoom-in")))
        self.assertEqual(len([found for found in gc.get_referents(as_pyside_does)
                              if isinstance(found, QIconEngine)]), 1, "what engine_icon is for")

    def test_a_changed_copy_of_the_icon_has_an_engine_of_its_own(self):
        changed = QIcon(self.icon())
        changed.addPixmap(QPixmap(8, 8))               # Qt asks the engine for a clone, and owns it
        self.assertFalse(changed.pixmap(16, 16).isNull())

    def test_every_icon_on_the_engine_is_made_with_engine_icon(self):
        direct = re.compile(r"QIcon\(\s*\w*Engine\(")
        clone = re.compile(r"^\s*return (?!fluent\.icons\.keep_for_qt\()")
        for path in sorted(SOURCES.rglob("*.py")):
            lines = path.read_text(encoding="utf-8").splitlines()
            for number, line in enumerate(lines, 1):
                self.assertIsNone(direct.search(line), f"{path.name}:{number}: {line.strip()}")
                if re.match(r"\s*def clone\(self\)", line):
                    self.assertIsNone(clone.match(lines[number]), f"{path.name}:{number + 1}: {lines[number].strip()}")

    def test_a_process_with_the_icons_changed_collected_and_ended(self):
        script = self.tmp / "icons_check.py"
        script.write_text(ICONS_CHECK.replace("@APPS@", str(APPS)).replace("@QT_DIR@", str(QT_DIR)), encoding="utf-8")
        done = subprocess.run([sys.executable, "-B", "-X", "faulthandler", str(script)], capture_output=True,
                              text=True, timeout=120, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        said = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, said)
        self.assertEqual([line for line in done.stdout.splitlines() if line.isupper()],
                         ["CLONED", "COLLECTED", "PAINTED", "ENDING"], said)
        self.assertNotIn("Fatal Python error", done.stderr)


# A process of its own. The collector is switched off and called by hand, so that the order in which it meets
# the objects is the order they were made in: the icons first, then what keeps them.
ICONS_CHECK = r'''
import gc
import sys

gc.disable()
sys.path[:0] = ["@APPS@", "@QT_DIR@"]

from boswas_fluent import testing                      # Qt's offscreen platform

from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QPushButton

import boswas_fluent as fluent

app = testing.app()
fluent.icon_path = lambda name: None                   # no icon in the pack: the system's, tinted by the module

from boswas_apps.photos.ui import common


class Themed(QIcon):
    """QIcon as the module sees it where the system's icon theme has every icon and Boswas Prism none."""

    @staticmethod
    def hasThemeIcon(_name):
        return True

    @staticmethod
    def fromTheme(_name):
        pixmap = QPixmap(16, 16)
        pixmap.fill(fluent.qcolor("text"))
        return QIcon(pixmap)


common.QIcon = Themed


def icons() -> list:
    return [common.action_icon(name) for name in ("zoom-in", "zoom-out", "object-rotate-right")]


def forget() -> None:
    common._action_icons.clear()


class Holder:
    """Stands for a window that keeps its icons in attributes and is closed: only the collector ends it."""


def window_closed() -> None:
    holder = Holder()
    holder.cycle, holder.icons = holder, icons()


# A shared icon is changed: Qt asks the engine for a clone, and owns it.
changed = QIcon(icons()[0])
changed.addPixmap(QPixmap(8, 8))
assert not changed.pixmap(16, 16).isNull()
del changed
print("CLONED", flush=True)

button = QPushButton()
button.setIcon(icons()[0])                             # a copy of the icon that Qt keeps
window_closed()
forget()                                               # nothing but the closed window and Qt keep the icons now
print("collected", gc.collect())
print("COLLECTED", flush=True)
image = button.icon().pixmap(16, 16).toImage()
print("PAINTED" if any(image.pixelColor(x, y).alpha() for x in range(16) for y in range(16)) else "EMPTY",
      flush=True)

# Once more, and this time the collector meets what keeps the icons when the interpreter ends.
window_closed()
forget()
print("ENDING", flush=True)
'''


if __name__ == "__main__":
    import unittest

    unittest.main()
