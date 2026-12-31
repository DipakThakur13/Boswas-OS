"""theming.py, polish.py, icons.py: applying the theme, following the desktop, focus ring, icons (Qt, offscreen)."""

from __future__ import annotations

import gc
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import support

if support.PYSIDE:
    from PySide6.QtCore import QEvent, QPoint, QSize, Qt
    from PySide6.QtGui import QColor, QHelpEvent, QIcon, QImage, QPalette, QTextDocument
    from PySide6.QtGui import Qt as QtGuiNames      # Qt's functions for rich text are in QtGui's part of Qt
    from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QLabel, QLineEdit, QListWidget, QMenu,
                                   QPushButton, QSpinBox, QTableWidget, QToolTip, QTreeWidget, QTreeWidgetItem,
                                   QVBoxLayout, QWidget)

    import boswas_fluent as fluent
    from boswas_fluent import assets, icons, polish, testing, theming

    Base = testing.FluentTestCase
else:
    Base = unittest.TestCase


def colours_of(image) -> set[str]:
    """The distinct colours of the fully opaque pixels of an image (as #rrggbb)."""
    found = set()
    for y in range(image.height()):
        for x in range(image.width()):
            pixel = image.pixelColor(x, y)
            if pixel.alpha() == 255:
                found.add(pixel.name())
    return found


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class ApplyTest(Base):
    def test_apply_styles_the_application(self):
        theme = fluent.theme()
        manager = fluent.manager()
        self.assertTrue(manager.applied)
        self.assertEqual(manager.scheme, "dark")
        palette = self.app.palette()
        self.assertEqual(palette.color(QPalette.ColorRole.Window).name().upper(), theme.color("background"))
        self.assertEqual(palette.color(QPalette.ColorRole.WindowText).name().upper(), theme.color("text"))
        self.assertEqual(palette.color(QPalette.ColorRole.Highlight).name().upper(), theme.color("accent"))
        self.assertEqual(palette.color(QPalette.ColorRole.HighlightedText).name().upper(), theme.color("on-accent"))
        self.assertEqual(palette.color(QPalette.ColorRole.PlaceholderText).name().upper(), theme.color("text-muted"))
        sheet = self.app.styleSheet()
        self.assertIn("QPushButton", sheet)
        self.assertNotIn("@", sheet)
        self.assertEqual(self.app.font().pixelSize(), theme.type("body").size)
        self.assertEqual(self.app.font().families(), list(theme.families))
        self.assertEqual(QIcon.themeName(), "Boswas-Prism")
        self.assertEqual(QIcon.fallbackThemeName(), "breeze-dark")
        self.assertIn(self.app.style().metaObject().className(), ("QStyleSheetStyle",))

    def test_fonts_follow_the_type_ramp(self):
        for name in ("caption", "body", "body-strong", "subtitle", "title", "title-large"):
            step = fluent.theme().type(name)
            font = fluent.font(name)
            self.assertEqual(font.pixelSize(), step.size)
            self.assertEqual(int(font.weight()), step.weight)
        self.assertIn(fluent.manager().font_family(), fluent.theme().families)

    def test_images_are_written_once_to_the_cache(self):
        directory = assets.ensure(fluent.theme())
        self.assertTrue((directory / ".complete").is_file())
        for name in assets.sources(fluent.theme()):
            for suffix in (".svg", ".png", "@2x.png"):
                self.assertGreater((directory / f"{name}{suffix}").stat().st_size, 0, name + suffix)
        self.assertIn(str(directory), self.app.styleSheet())
        stamp = (directory / "check.png").stat().st_mtime_ns
        self.assertEqual(assets.ensure(fluent.theme()), directory)
        self.assertEqual((directory / "check.png").stat().st_mtime_ns, stamp)

    def test_images_fall_back_to_a_private_directory(self):
        blocked = self.tmp / "file-not-directory"
        blocked.write_text("x")
        usual = assets.cache_root()
        self.addCleanup(assets.set_cache_root, usual)
        assets.set_cache_root(None)
        os.environ["XDG_CACHE_HOME"] = str(blocked)
        self.assertEqual(assets.cache_root(), blocked / "boswas-fluent")
        directory = assets.ensure(fluent.theme())
        self.assertTrue((directory / "check.png").is_file())
        self.assertNotIn(str(blocked), str(directory))

    def test_a_scheme_switch_restyles_open_windows(self):
        window = QWidget()
        layout = QVBoxLayout(window)
        button = QPushButton("Button", window)
        switch = fluent.ToggleSwitch("Switch", window, checked=True)
        layout.addWidget(button)
        layout.addWidget(switch)
        self.show(window, 240, 160)
        changes = []
        fluent.manager().changed.connect(changes.append)
        self.addCleanup(fluent.manager().changed.disconnect, changes.append)
        dark = fluent.theme()
        dark_sheet = self.app.styleSheet()
        before = window.grab().toImage()
        self.assertEqual(before.pixelColor(2, 2).name().upper(), dark.color("background"))
        self.assertIn(dark.color("accent").lower(), colours_of(switch.grab().toImage()))

        testing.set_scheme("light")
        light = fluent.theme()
        self.assertEqual(light.scheme, "light")
        self.assertEqual([theme.scheme for theme in changes], ["light"])
        self.assertNotEqual(self.app.styleSheet(), dark_sheet)
        self.assertEqual(window.palette().color(QPalette.ColorRole.Window).name().upper(), light.color("background"))
        after = window.grab().toImage()
        self.assertEqual(after.pixelColor(2, 2).name().upper(), light.color("background"))
        self.assertIn(light.color("accent").lower(), colours_of(switch.grab().toImage()))
        self.assertEqual(button.palette().color(QPalette.ColorRole.ButtonText).name().upper(), light.color("text"))
        self.assertEqual(QIcon.themeName(), "Boswas-Prism-Light")

    def test_the_desktop_file_is_followed_live(self):
        config = Path(os.environ["XDG_CONFIG_HOME"])
        manager = fluent.manager()
        manager.set_scheme(None)
        manager.apply(self.app, watch=True)
        manager.reload()
        self.assertEqual(manager.scheme, "dark")
        self.assertTrue(manager.follows_desktop)
        window = self.show(QLabel("text"), 120, 40)
        (config / "boswas").mkdir()
        target = config / "boswas" / "appearance.toml"
        target.write_text('[appearance]\nscheme = "light"\n')
        self.assertTrue(testing.wait_until(lambda: manager.scheme == "light"), "the new file was not noticed")
        self.assertEqual(window.grab().toImage().pixelColor(1, 1).name().upper(), fluent.theme().color("background"))
        # boswas-preset replaces the file as a whole (rename): the watch must survive that.
        replacement = config / "boswas" / "appearance.toml.new"
        replacement.write_text('[appearance]\nscheme = "dark"\nreduced_motion = true\n')
        os.replace(replacement, target)
        self.assertTrue(testing.wait_until(lambda: manager.scheme == "dark"), "the replaced file was not noticed")
        self.assertTrue(manager.reduced_motion)
        self.assertEqual(fluent.duration("normal"), 0)
        target.unlink()
        self.assertTrue(testing.wait_until(lambda: not manager.reduced_motion), "the removal was not noticed")
        self.assertEqual(fluent.duration("normal"), fluent.theme().duration("normal"))

    def test_accent_text_size_and_scroll_bars_follow_the_desktop(self):
        config = Path(os.environ["XDG_CONFIG_HOME"])
        manager = fluent.manager()
        manager.set_scheme(None)
        manager.apply(self.app, watch=True)
        self.addCleanup(manager.reload)
        (config / "boswas").mkdir(exist_ok=True)
        target = config / "boswas" / "compositor.toml"
        self.addCleanup(lambda: target.unlink(missing_ok=True))
        body = fluent.font("body").pixelSize()
        switch = self.show(fluent.ToggleSwitch(checked=True), 80, 40)
        target.write_text('[appearance]\naccent = "coral"\n[accessibility]\ntext_scale = 150\n'
                          'always_show_scrollbars = true\n')
        self.assertTrue(testing.wait_until(lambda: manager.theme.accent == "coral"), "the accent was not noticed")
        self.assertEqual(manager.theme.text_scale, 150)
        self.assertTrue(manager.always_show_scrollbars)
        self.assertEqual(fluent.font("body").pixelSize(), round(body * 1.5))
        self.assertEqual(self.app.font().pixelSize(), round(body * 1.5), "the application font follows")
        coral = {fluent.theme().color(name).lower() for name in ("accent", "accent-hover", "accent-fill-hover")}
        self.assertTrue(coral & colours_of(switch.grab().toImage()), "the switch is drawn in the new accent")
        self.assertIn("margin: 3px 3px 3px 3px;\n}\nQScrollBar::handle:horizontal", self.app.styleSheet())
        target.write_text('[appearance]\naccent = "iris"\n')
        self.assertTrue(testing.wait_until(lambda: manager.theme.accent == "iris"))
        self.assertFalse(manager.always_show_scrollbars)
        self.assertEqual(fluent.font("body").pixelSize(), body)
        self.assertIn("margin: 3px 5px 3px 5px;", self.app.styleSheet())

    def test_reduced_motion_and_fixed_scheme(self):
        manager = fluent.manager()
        manager.set_reduced_motion(True)
        self.addCleanup(manager.set_reduced_motion, None)
        self.assertEqual((fluent.duration("fast"), fluent.duration("slow")), (0, 0))
        manager.set_reduced_motion(False)
        self.assertEqual(fluent.duration("fast"), fluent.theme().duration("fast"))
        self.assertGreater(fluent.duration("fast"), 0)
        with self.assertRaises(fluent.TokenError):
            manager.set_scheme("sepia")
        self.assertFalse(manager.follows_desktop)                 # the tests fix the scheme
        curve = fluent.easing("decelerate")
        self.assertAlmostEqual(curve.valueForProgress(1.0), 1.0, places=3)
        self.assertGreater(curve.valueForProgress(0.3), 0.5)      # fast first, then slow


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class PolishTest(Base):
    def test_item_views_get_fluent_rows(self):
        holder = QWidget()
        layout = QVBoxLayout(holder)
        plain = QListWidget()
        plain.addItems(["one", "two", "three"])
        plain.setCurrentRow(1)                                    # lays the list out before it is styled
        tree = QTreeWidget()
        tree.setColumnCount(2)
        for name in ("a", "b"):
            tree.addTopLevelItem(QTreeWidgetItem([name, "x"]))
        table = QTableWidget(3, 2)
        for view in (plain, tree, table):
            layout.addWidget(view)
        self.show(holder, 400, 600)
        testing.process(20)
        self.assertEqual(plain.visualItemRect(plain.item(1)).top() - plain.visualItemRect(plain.item(0)).top(), 36)
        self.assertEqual(tree.visualItemRect(tree.topLevelItem(1)).top(), 32)
        self.assertEqual(table.rowHeight(0), 36)
        self.assertFalse(table.horizontalHeader().highlightSections())
        self.assertIsInstance(tree.itemDelegate(), polish.TreeItemDelegate)

    def test_a_tree_row_shows_one_pill(self):
        tree = QTreeWidget()
        tree.setColumnCount(2)
        top = QTreeWidgetItem(["parent", "x"])
        top.addChild(QTreeWidgetItem(["child", "y"]))
        tree.addTopLevelItem(top)
        top.setExpanded(True)
        tree.setCurrentItem(top.child(0))
        self.show(tree, 320, 160)
        testing.process(20)
        image = tree.viewport().grab().toImage()
        accent = QColor(fluent.theme().color("accent-text"))
        row = tree.visualItemRect(top.child(0))
        columns = [x for x in range(image.width())
                   if any(image.pixelColor(x, y) == accent for y in range(row.top(), row.bottom()))]
        self.assertTrue(columns, "no selection pill")
        self.assertLessEqual(max(columns) - min(columns), 3, "more than one pill in the row")
        self.assertLess(max(columns), 6, "the pill is not at the start of the row")

    def test_popups_get_round_corners(self):
        window = self.show(QWidget(), 200, 100)
        menu = QMenu(window)
        menu.addAction("One")
        menu.popup(window.mapToGlobal(window.rect().center()))
        testing.process(20)
        self.assertTrue(menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertTrue(menu.windowFlags() & Qt.WindowType.NoDropShadowWindowHint)
        corner = menu.grab().toImage().pixelColor(0, 0)
        self.assertEqual(corner.alpha(), 0, "the corner of a menu is transparent")
        menu.hide()
        combo = QComboBox(window)
        combo.addItems(["a", "b"])
        combo.show()
        combo.showPopup()
        testing.process(20)
        self.assertTrue(combo.view().window().testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        combo.hidePopup()

    def test_a_tool_tip_is_text_and_never_markup(self):
        # Most tool tips hold text from outside the program (a file's name, a command line, a title a
        # program gave its terminal tab). Qt would lay such a text out as markup where it looks like markup.
        hostile = '<img src="/etc/hostname"><h1>Updating</h1>\nsecond &amp; last'
        self.assertTrue(QtGuiNames.mightBeRichText(hostile))
        window = self.show(QWidget(), 300, 200)
        try:
            # Through QToolTip, as a widget that answers the tool tip event itself does.
            QToolTip.showText(window.mapToGlobal(QPoint(10, 10)), hostile, window)
            tip = testing.tool_tip()
            self.assertIsNotNone(tip)
            self.assertEqual(tip.textFormat(), Qt.TextFormat.PlainText)
            self.assertEqual(tip.text(), hostile)                        # the person reads exactly this
            self.assertEqual(tip.findChildren(QTextDocument), [])        # nothing was parsed
            # The same tip shown again with another text keeps the format.
            QToolTip.showText(window.mapToGlobal(QPoint(14, 14)), "<b>bold?</b>", window)
            tip = testing.tool_tip()
            self.assertEqual((tip.textFormat(), tip.text()), (Qt.TextFormat.PlainText, "<b>bold?</b>"))
            QToolTip.hideText()
            testing.process(20)
            # Through a widget's own tool tip.
            button = QPushButton("Open", window)
            button.setToolTip("<h1>a file's name.txt</h1>")
            button.show()
            place = button.rect().center()
            QApplication.sendEvent(button, QHelpEvent(QEvent.Type.ToolTip, place, button.mapToGlobal(place)))
            tip = testing.tool_tip()
            self.assertEqual((tip.textFormat(), tip.text()), (Qt.TextFormat.PlainText, "<h1>a file's name.txt</h1>"))
            QToolTip.hideText()
            testing.process(20)
            # Through an item's ToolTipRole, which Qt's views show by themselves.
            names = QListWidget(window)
            names.addItem("report.pdf")
            names.item(0).setToolTip('<img src="x">report.pdf')
            names.setGeometry(0, 60, 200, 100)
            names.show()
            testing.process(20)
            place = names.visualItemRect(names.item(0)).center()
            QApplication.sendEvent(names.viewport(),
                                   QHelpEvent(QEvent.Type.ToolTip, place, names.viewport().mapToGlobal(place)))
            tip = testing.tool_tip()
            self.assertEqual((tip.textFormat(), tip.text()), (Qt.TextFormat.PlainText, '<img src="x">report.pdf'))
            # An ordinary tool tip is unchanged.
            QToolTip.showText(window.mapToGlobal(QPoint(10, 10)), "Save (Ctrl+S)", window)
            self.assertEqual(testing.tool_tip().text(), "Save (Ctrl+S)")
        finally:
            QToolTip.hideText()

    def test_no_tool_tip_of_the_toolkit_is_written_as_markup(self):
        # With the plain format, markup or an escape in a tool tip would be shown as it is written.
        package = Path(fluent.__file__).parent
        found = []
        for path in sorted(package.rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"(setToolTip|showText)\(.*(<qt>|<b>|<br>|<i>|&amp;|&lt;)", line):
                    found.append(f"{path.name}:{number}")
        self.assertEqual(found, [])

    def test_spin_boxes_are_as_high_as_text_boxes_and_inset(self):
        holder = QWidget()
        layout = QVBoxLayout(holder)
        spin, edit, combo, button = QSpinBox(), QLineEdit(), QComboBox(), QPushButton("x")
        for widget in (spin, edit, combo, button):
            layout.addWidget(widget)
        self.show(holder, 240, 240)
        self.assertEqual({spin.height(), edit.height(), combo.height(), button.height()}, {32})
        self.assertEqual(spin.findChild(QLineEdit).textMargins().left(), 8)

    def test_the_focus_ring_follows_the_keyboard_only(self):
        window = QWidget()
        layout = QVBoxLayout(window)
        layout.setContentsMargins(20, 20, 20, 20)
        first, second, text = QPushButton("First"), QCheckBox("Second"), QLineEdit()
        for widget in (first, second, text):
            layout.addWidget(widget)
        self.show(window, 240, 200)
        window.activateWindow()
        polisher = fluent.manager()._polisher
        ring = polisher.ring
        first.setFocus(Qt.FocusReason.OtherFocusReason)
        testing.process(10)
        self.assertFalse(ring.isVisible(), "focus set by the program draws no ring")

        testing.key(first, Qt.Key.Key_Tab)
        testing.process(20)
        focused = QApplication.focusWidget()
        if focused is None:
            self.skipTest("this platform gives no keyboard focus to hidden windows")
        self.assertIs(focused, second)
        self.assertTrue(ring.isVisible())
        self.assertIs(ring.target, second)
        self.assertEqual(ring.geometry(), second.geometry().adjusted(-3, -3, 3, 3))
        image = ring.grab().toImage()
        self.assertEqual(image.pixelColor(image.width() // 2, 0).name().upper(), fluent.theme().color("focus"))
        self.assertEqual(image.pixelColor(image.width() // 2, 1).name().upper(), fluent.theme().color("focus"))
        self.assertEqual(image.pixelColor(image.width() // 2, 2).name().upper(), fluent.theme().color("background"))
        self.assertEqual(image.pixelColor(image.width() // 2, image.height() // 2).alpha(), 0)

        testing.key(second, Qt.Key.Key_Tab)                       # a text box shows focus with its underline
        testing.process(20)
        self.assertIs(QApplication.focusWidget(), text)
        self.assertFalse(ring.isVisible())
        testing.key(text, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        testing.process(20)
        self.assertTrue(ring.isVisible())
        testing.click(first)                                      # the pointer takes over: no ring
        testing.process(20)
        self.assertFalse(ring.isVisible())

    def test_the_wheel_scrolls_the_page_and_never_changes_a_choice(self):
        # The Dell G15 5520 (3.0~alpha1): scrolling Settings > Display over
        # "Refresh rate" switched the 120 Hz screen to 60 Hz.
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QScrollArea, QSlider

        area = QScrollArea()
        page = QWidget()
        layout = QVBoxLayout(page)
        rate = QComboBox()
        rate.addItems(["120 Hz (default)", "60 Hz"])
        chosen = []
        rate.activated.connect(chosen.append)
        spin = QSpinBox()
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 100)
        slider.setValue(50)
        for widget in (rate, spin, slider):
            layout.addWidget(widget)
        layout.addSpacing(2000)
        area.setWidget(page)
        self.show(area, 300, 300)
        bar = area.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)

        def wheel(widget):
            centre = QPointF(widget.rect().center())
            event = QWheelEvent(centre, QPointF(widget.mapToGlobal(centre.toPoint())), QPoint(0, 0), QPoint(0, -120),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase,
                                False)
            QApplication.sendEvent(widget, event)
            testing.process(5)

        for widget in (rate, spin, slider):
            self.assertTrue(polish.scrolls_page(widget))
            before = bar.value()
            wheel(widget)
            self.assertGreater(bar.value(), before, f"the page scrolls over {type(widget).__name__}")
        self.assertEqual((rate.currentIndex(), chosen), (0, []), "the refresh rate stays as it was")
        self.assertEqual((spin.value(), slider.value()), (0, 50))
        # A spin box or slider the user clicked (keyboard focus) takes the
        # wheel; a combo box never; scroll bars keep theirs.
        slider.setFocus()
        testing.process(5)
        self.assertFalse(polish.scrolls_page(slider))
        wheel(slider)
        self.assertNotEqual(slider.value(), 50)
        rate.setFocus()
        testing.process(5)
        self.assertTrue(polish.scrolls_page(rate))
        self.assertFalse(polish.scrolls_page(bar))
        self.assertIsNone(polish.page_under(area))

    def test_icon_buttons_are_round(self):
        from PySide6.QtWidgets import QToolButton
        from boswas_fluent import qss
        window = self.show(QWidget(), 200, 100)
        icon_only = QToolButton(window)
        icon_only.setFixedSize(32, 32)
        texted = QToolButton(window)
        texted.setText("Open")
        texted.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        growing = QToolButton(window)                      # (the style makes a tool button at least 32 x 32)
        for button in (icon_only, texted, growing):
            button.show()
        testing.process(10)
        self.assertEqual(icon_only.property("fluentRadius"), "16")
        self.assertIsNone(texted.property("fluentRadius"), "a button with text keeps the control radius")
        growing.resize(48, 48)
        testing.process(10)
        self.assertEqual(growing.property("fluentRadius"), "24", "follows its size")
        # Rounded by the application style sheet, never by a style sheet of the button's own.
        for button in (icon_only, texted, growing):
            self.assertEqual(button.styleSheet(), "")
        sheet = QApplication.instance().styleSheet()
        self.assertIn('QToolButton[fluentRadius="16"] { border-radius: 16px; }', sheet)
        self.assertIn('QToolButton[fluentRadius="24"] { border-radius: 24px; }', sheet)
        self.assertEqual(len(qss.ROUND_RADII), 25)

    def test_ring_rules(self):
        window = self.show(QWidget(), 100, 100)
        self.assertFalse(polish.wants_ring(window))
        self.assertFalse(polish.wants_ring(QLineEdit(window)))
        self.assertFalse(polish.wants_ring(QSpinBox(window)))
        self.assertTrue(polish.wants_ring(QPushButton(window)))
        quiet = QPushButton(window)
        quiet.setProperty("fluentFocusRing", False)
        self.assertFalse(polish.wants_ring(quiet))
        views = QListWidget(window)
        views.addItems(["a", "b"])
        views.setCurrentRow(1)
        views.show()
        testing.process(10)
        host, rect = polish.focus_rect(views)
        self.assertIs(host, views.viewport())
        self.assertEqual(rect.adjusted(-3, -3, 3, 3), views.visualItemRect(views.item(1)))


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class IconTest(Base):
    def render(self, icon, size=32, mode=None):
        mode = QIcon.Mode.Normal if mode is None else mode
        return icon.pixmap(QSize(size, size), 1.0, mode, QIcon.State.Off).toImage()

    def test_names_resolve_in_boswas_prism(self):
        prism = support.REPO / "desktop" / "icons" / "Boswas-Prism" / "scalable"
        self.assertEqual(icons.icon_path("go-next-symbolic"), prism / "actions" / "go-next-symbolic.svg")
        self.assertEqual(icons.icon_path("folder"), prism / "places" / "folder.svg")
        self.assertEqual(icons.icon_path("boswas-control-center"), prism / "apps" / "boswas-control-center.svg")
        self.assertFalse(fluent.icon("go-next").isNull(), "a name without -symbolic finds the symbolic icon")
        self.assertFalse(fluent.icon("no-such-icon", "also-missing", "folder").isNull(), "fallback names")
        self.assertTrue(fluent.has_icon("dialog-warning"))
        self.assertIs(fluent.icon("folder"), fluent.icon("folder"), "icons are cached")

    def test_unknown_and_unsafe_names(self):
        self.assertTrue(fluent.icon("no-such-icon-anywhere").isNull())
        self.assertIn("no-such-icon-anywhere", fluent.missing_icons())
        self.assertFalse(fluent.has_icon("no-such-icon-anywhere"))
        for name in ("../../../etc/passwd", "a/b", "", "x" * 200, "..", ".hidden", "name\n", None):
            self.assertIsNone(icons.icon_path(name), repr(name))
        self.assertTrue(fluent.icon("../../../etc/passwd").isNull())

    def test_an_icon_directory_that_may_not_be_read_is_skipped(self):
        from unittest import mock
        real = Path.is_file

        def is_file(path):
            if "/forbidden/" in str(path):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)

        icons.clear_cache()
        roots = [Path("/forbidden/share/icons")] + icons.icon_roots()
        with mock.patch.object(icons, "icon_roots", return_value=roots), mock.patch.object(Path, "is_file", is_file):
            self.assertIsNotNone(icons.icon_path("folder"), "the next directory still answers")
            self.assertIsNone(icons.icon_path("no-such-icon-in-any-directory"))
        icons.clear_cache()

    def test_a_program_keeps_its_own_icon(self):
        """Prism, then the icon the program installed in hicolor, and only then Qt's theme (Breeze)."""
        import tempfile
        from unittest import mock
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        first, second = work / "a" / "icons", work / "b" / "icons"
        for size in (48, 128):
            directory = first / "hicolor" / f"{size}x{size}" / "apps"
            directory.mkdir(parents=True, exist_ok=True)
            image = QImage(size, size, QImage.Format.Format_ARGB32)
            image.fill(QColor("#13a10e"))
            self.assertTrue(image.save(str(directory / "some-other-program.png")))
        scalable = second / "hicolor" / "scalable" / "apps"
        scalable.mkdir(parents=True)
        (scalable / "some-other-program.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16" fill="#c42b1c"/></svg>')
        (scalable / "vector-program.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16" fill="#0078d4"/></svg>')
        breeze = QIcon(fluent.pixmap("folder", 48))       # stands in for Breeze's drawing of the same name
        roots = [first, second] + icons.icon_roots()
        icons.clear_cache()
        self.addCleanup(icons.clear_cache)
        with mock.patch.object(icons, "icon_roots", return_value=roots), \
                mock.patch.object(icons, "_from_theme", return_value=breeze):
            files = icons.hicolor_files("some-other-program")
            self.assertEqual([size for size, _path in files], [128, 48], "the first directory that has it, largest first")
            own = fluent.icon("some-other-program")
            self.assertIsNot(own, breeze)
            self.assertEqual(colours_of(self.render(own, 48)), {"#13a10e"}, "the program's own PNG, not Breeze's")
            vector = fluent.icon("vector-program")
            self.assertEqual(colours_of(self.render(vector, 32)), {"#0078d4"}, "a scalable icon of its own")
            self.assertEqual(icons.hicolor_files("some-other-program-symbolic"), [], "no symbolic names")
            self.assertEqual(icons.hicolor_files("../escape"), [])
            # Prism's own names still come from Prism, and names hicolor lacks still reach Qt's theme.
            self.assertIsNotNone(icons.icon_path("boswas-files"))
            self.assertGreater(len(colours_of(self.render(fluent.icon("boswas-files"), 48))), 3)
            self.assertIs(fluent.icon("only-breeze-draws-this"), breeze)

    def test_a_programs_own_icon_wins_over_a_glyph_of_the_pack_with_its_name(self):
        """ADR-0105: another vendor's application keeps its icon. The pack has symbolic glyphs with everyday
        names (timer-symbolic, flag-symbolic, ...); a program whose entry says Icon=timer shows the icon it
        installed in hicolor, not the pack's glyph. Without such a program the name still finds the glyph, and
        asked for as a glyph (symbolic=True) it is the glyph."""
        import tempfile
        from unittest import mock
        glyphs = [name for name in ("timer", "flag", "globe", "focus", "screenshot", "hourglass", "go-next")
                  if icons.icon_path(f"{name}-symbolic") is not None and icons.icon_path(name) is None]
        self.assertTrue(glyphs, "the pack has no glyph without a coloured icon of its name")
        name = glyphs[0]
        text = fluent.theme().color("text").lower()
        self.assertEqual(colours_of(self.render(fluent.icon(name))), {text}, "the glyph, while no program has it")
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        directory = work / "icons" / "hicolor" / "48x48" / "apps"
        directory.mkdir(parents=True)
        image = QImage(48, 48, QImage.Format.Format_ARGB32)
        image.fill(QColor("#13a10e"))
        self.assertTrue(image.save(str(directory / f"{name}.png")))
        roots = icons.icon_roots() + [work / "icons"]              # the pack's directories first, as installed
        icons.clear_cache()
        self.addCleanup(icons.clear_cache)
        with mock.patch.object(icons, "icon_roots", return_value=roots):
            self.assertEqual(colours_of(self.render(fluent.icon(name), 48)), {"#13a10e"}, "the program's own icon")
            self.assertTrue(fluent.has_icon(name))
            self.assertEqual(colours_of(self.render(fluent.icon(name, symbolic=True))), {text},
                             "asked for as a glyph")
            self.assertEqual(colours_of(self.render(fluent.icon(f"{name}-symbolic"))), {text})
            # A coloured icon of the pack still comes first: Boswas's own applications and the system's places.
            (directory / "boswas-files.png").write_bytes((directory / f"{name}.png").read_bytes())
            icons.clear_cache()
            self.assertGreater(len(colours_of(self.render(fluent.icon("boswas-files"), 48))), 3)

    def test_symbolic_icons_take_the_text_colour(self):
        icon = fluent.icon("go-next-symbolic")
        dark = fluent.theme().color("text").lower()
        self.assertEqual(colours_of(self.render(icon)), {dark})
        disabled = self.render(icon, mode=QIcon.Mode.Disabled)
        centre = max((disabled.pixelColor(x, 16) for x in range(32)), key=lambda c: c.alpha())
        self.assertLess(centre.alpha(), 128)                      # the text colour at the disabled opacity
        self.assertGreater(centre.alpha(), 40)
        self.assertGreater(centre.lightness(), 240)
        testing.set_scheme("light")
        light = fluent.theme().color("text").lower()
        self.assertNotEqual(light, dark)
        self.assertEqual(colours_of(self.render(icon)), {light}, "the same QIcon follows the scheme")

    def test_a_colour_can_be_named(self):
        accent = fluent.icon("go-next-symbolic", color="accent")
        self.assertEqual(colours_of(self.render(accent)), {fluent.theme().color("accent").lower()})

    def test_coloured_icons_are_left_alone(self):
        folder = self.render(fluent.icon("folder"), 48)
        self.assertGreater(len(colours_of(folder)), 3)
        self.assertNotIn(fluent.theme().color("text").lower(), {folder.pixelColor(24, 30).name()})

    def test_symbolic_preference(self):
        tile = colours_of(self.render(fluent.icon("preferences-system"), 48))
        line = colours_of(self.render(fluent.icon("preferences-system", symbolic=True), 48))
        self.assertGreater(len(tile), 3)
        self.assertEqual(line, {fluent.theme().color("text").lower()})
        # With symbolic=False a name is never answered with its symbolic variant. Whatever other icon
        # themes this machine has installed is left out of the question.
        original = icons._from_theme
        icons._from_theme = lambda _name: QIcon()
        self.addCleanup(setattr, icons, "_from_theme", original)
        icons.clear_cache()
        self.assertTrue(fluent.icon("go-next", symbolic=False).isNull())
        self.assertFalse(fluent.icon("go-next").isNull())

    def test_glyphs_and_pixmaps(self):
        glyph = fluent.glyph_icon("chevron-down", "accent")
        self.assertEqual(colours_of(self.render(glyph, 24)), {fluent.theme().color("accent").lower()})
        pixmap = fluent.pixmap("folder", 24, ratio=2.0)
        self.assertEqual((pixmap.width(), pixmap.devicePixelRatio()), (48, 2.0))


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class IconEngineTest(Base):
    """An icon engine written in Python belongs to Qt alone (``icons.engine_icon``, ``icons.keep_for_qt``).

    With ``QIcon(engine)`` PySide6 6.8 keeps the engine's Python object as a child of that QIcon object. The
    garbage collector, clearing a closed window that kept the icon, could reach the engine first and
    delete it under the icon: the interpreter crashed in the collector, at the latest when it ended
    (Clock and Weather after a change of the text size, which empties the icon cache).
    """

    SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16"/></svg>'

    def engines_of(self, icon) -> list:
        """The icon engines the collector would reach from the Python object of ``icon``."""
        return [found for found in gc.get_referents(icon) if isinstance(found, icons.SvgIconEngine)]

    def test_the_collector_cannot_reach_an_engine_through_its_icon(self):
        engine = icons.SvgIconEngine(self.SVG, "text")
        as_pyside_does = QIcon(icons.SvgIconEngine(self.SVG, "text"))
        self.assertEqual(len(self.engines_of(as_pyside_does)), 1, "what engine_icon is for")
        icon = icons.engine_icon(engine)
        self.assertEqual(self.engines_of(icon), [])
        self.assertEqual(colours_of(icon.pixmap(QSize(16, 16)).toImage()), {fluent.theme().color("text").lower()})
        prism = support.REPO / "desktop" / "icons" / "Boswas-Prism" / "scalable"
        made = [fluent.icon("go-next-symbolic"), fluent.icon("folder"), fluent.glyph_icon("close"),
                fluent.icon("no-such-icon", "boswas-files")]
        self.assertTrue((prism / "apps" / "boswas-files.svg").is_file())
        for icon in made:
            self.assertFalse(icon.isNull())
            self.assertEqual(self.engines_of(icon), [])

    def test_an_engine_lives_as_long_as_a_copy_of_its_icon(self):
        ended = []

        class Engine(icons.SvgIconEngine):
            def __del__(self) -> None:
                ended.append(self._tint)

        class Holder:
            pass

        icon = icons.engine_icon(Engine(self.SVG, "accent"))
        copy = QIcon(icon)                                      # as a button or an action keeps one
        holder = Holder()
        holder.cycle, holder.icon = holder, icon                # as a window that is closed keeps it
        del icon, holder
        gc.collect()
        self.assertEqual(ended, [], "the collector took the holder, and left the engine to Qt")
        self.assertEqual(colours_of(copy.pixmap(QSize(16, 16)).toImage()), {fluent.theme().color("accent").lower()})
        del copy
        self.assertEqual(ended, ["accent"], "it ends with the last copy of the icon")

    def test_every_icon_on_a_python_engine_is_made_with_engine_icon(self):
        direct = re.compile(r"QIcon\(\s*\w*Engine\(")
        for path in sorted((support.QT_DIR / "boswas_fluent").rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                self.assertIsNone(direct.search(line), f"{path.name}:{number}: {line.strip()}")

    def test_a_process_with_icons_restyled_collected_and_ended(self):
        script = self.tmp / "icons_check.py"
        script.write_text(ICONS_CHECK.replace("@QT_DIR@", str(support.QT_DIR)))
        done = subprocess.run([sys.executable, "-B", "-X", "faulthandler", str(script)], capture_output=True,
                              text=True, timeout=120, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        said = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, said)
        self.assertEqual([line for line in done.stdout.splitlines() if line.isupper()],
                         ["CLONED", "COLLECTED", "PAINTED", "ENDING"], said)
        self.assertNotIn("Fatal Python error", done.stderr)


# A process of its own, because what this guards against is a crash of the interpreter. The collector is
# switched off and called by hand, so that the order in which it meets the objects is the order they were
# made in: the icons first, then the window that keeps them.
ICONS_CHECK = r'''
import gc
import sys

gc.disable()
sys.path.insert(0, "@QT_DIR@")

from boswas_fluent import testing                      # Qt's offscreen platform

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

import boswas_fluent as fluent

app = testing.app()

# A shared icon is changed: Qt asks the engine for a clone, and owns it.
changed = QIcon(fluent.icon("go-next-symbolic"))
changed.addPixmap(QPixmap(8, 8))
assert not changed.pixmap(16, 16).isNull()
del changed
print("CLONED", flush=True)


class Window(fluent.FluentWindow):
    def __init__(self) -> None:
        super().__init__("", "Icons", navigation=True)
        page = QWidget()
        layout = QVBoxLayout(page)
        self.cards = [fluent.SettingsCard(title, "Opens something", "preferences-system", clickable=True)
                      for title in ("First", "Second")]
        for card in self.cards:
            layout.addWidget(card)
        page.window_ = self                            # a reference cycle: only the collector ends the window
        self.page = page
        self.navigation.add_page("page", "Page", page, icon="preferences-system")


def window_restyled_and_closed(scale: int) -> None:
    window = Window()
    window.show()
    app.processEvents()
    window.grab()
    testing.set_text_scale(scale)                      # the application is styled again: the icon cache is emptied
    window.grab()
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# The icons exist before the window that keeps them, as after any earlier window of the process.
fluent.icon("preferences-system")
button = QPushButton()
button.setIcon(fluent.glyph_icon("chevron-right"))     # a copy of the icon that Qt keeps
window_restyled_and_closed(150)
print("collected", gc.collect())
print("COLLECTED", flush=True)
image = button.icon().pixmap(16, 16).toImage()
print("PAINTED" if any(image.pixelColor(x, y).alpha() for x in range(16) for y in range(16)) else "EMPTY",
      flush=True)

# Once more, and this time the collector meets the window when the interpreter ends.
fluent.icon("preferences-system")
fluent.glyph_icon("chevron-right")
window_restyled_and_closed(100)
print("ENDING", flush=True)
'''


if __name__ == "__main__":
    unittest.main()
