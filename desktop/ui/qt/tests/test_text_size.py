"""A change of the text size under open windows (Accessibility > Text size): the widgets that exist follow.

What a widget took from the theme once, when it was built (a font of the type ramp, a height from ``grown``),
it takes again when the manager tells it (``fluent_text_size_changed``, ``polish.follow_text_size``). The
measure of every test here is a widget built at the new size: after a live change an open widget has its
font and its size.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

import support

if support.PYSIDE:
    from PySide6.QtCore import SIGNAL, QCoreApplication, QEvent, QSize
    from PySide6.QtGui import QFont, QFontMetrics
    from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget,
                                   QTableWidget, QTreeWidget, QVBoxLayout, QWidget)

    import boswas_fluent as fluent
    from boswas_fluent import gallery, layoutcheck, polish, testing
    from boswas_fluent.widgets.navigation import row_height

    Base = testing.FluentTestCase
else:
    Base = unittest.TestCase

GALLERY_SIZE = (1180, 820)


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class GalleryTest(Base):
    """Every widget of the toolkit, as the gallery shows it: changed live, it is what it is when built anew."""

    def setUp(self) -> None:
        super().setUp()
        fluent.manager().set_reduced_motion(True)            # nothing is measured in the middle of an animation
        self.addCleanup(fluent.manager().set_reduced_motion, None)
        self.pages = [key for key, _title, _icon in gallery.PAGES] + ["about"]

    def build(self) -> "gallery.GalleryWindow":
        window = self.show(gallery.GalleryWindow(states=True), *GALLERY_SIZE)
        for key in self.pages:                               # every page exists before the text size changes
            window.navigation.set_current(key)
            testing.process()
        return window

    def measures(self, window) -> dict[str, dict[str, tuple[int, int, int]]]:
        """{page: {widget: (width, height, the pixel size of its font)}} of what is visible on each page."""
        found = {}
        for key in self.pages:
            window.navigation.set_current(key)
            testing.process(5)
            self.assertEqual(layoutcheck.check(window), [], f"the page {key} holds")
            found[key] = {layoutcheck.path(widget, window): (widget.width(), widget.height(), widget.font().pixelSize())
                          for widget in window.findChildren(QWidget) if widget.isVisibleTo(window)}
        return found

    def assert_as_built(self, live, scale: int) -> None:
        self.assertEqual(fluent.theme().text_scale, scale)
        changed = self.measures(live)
        built = self.measures(self.build())
        for key in self.pages:
            self.assertGreater(len(built[key]), 10, key)
            different = {path: (changed[key].get(path), size) for path, size in built[key].items()
                         if changed[key].get(path) != size}
            self.assertEqual(different, {}, f"{key}: (after the change, built at {scale} %)")
            self.assertEqual(sorted(changed[key]), sorted(built[key]), key)

    def test_larger_text_through_the_desktops_configuration(self):
        manager = fluent.manager()
        directory = Path(os.environ["XDG_CONFIG_HOME"]) / "boswas"
        directory.mkdir()
        target = directory / "compositor.toml"
        live = self.build()
        try:
            target.write_text("[accessibility]\ntext_scale = 200\n")      # what Settings writes
            manager.reload()                                 # what the application does when the file changed
            testing.process()
            self.assert_as_built(live, 200)
        finally:
            target.unlink()
            manager.reload()
        self.assertEqual(fluent.theme().text_scale, 100)

    def test_smaller_text(self):
        testing.set_text_scale(225)
        live = self.build()
        testing.set_text_scale(100)
        self.assert_as_built(live, 100)

    def test_one_size_after_another(self):
        live = self.build()
        for scale in (150, 125, 175):
            testing.set_text_scale(scale)
        self.assert_as_built(live, 175)


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class WidgetTest(Base):
    """One widget at a time: what it took from the text size when it was built."""

    def setUp(self) -> None:
        super().setUp()
        fluent.manager().set_reduced_motion(True)
        self.addCleanup(fluent.manager().set_reduced_motion, None)

    def host(self, *widgets: "QWidget", width: int = 700, height: int = 500) -> "QWidget":
        window = QWidget()
        layout = QVBoxLayout(window)
        for widget in widgets:
            layout.addWidget(widget)
        layout.addStretch(1)
        return self.show(window, width, height)

    def test_labels_take_the_font_of_their_step(self):
        title, note, cut = fluent.Label("Title", "title"), fluent.Label("Note", "caption"), fluent.Label(
            "A name that is longer than its room", "subtitle", elide=True)
        cut.setFixedWidth(150)
        self.host(title, note, cut)
        self.assertEqual((title.font().pixelSize(), note.font().pixelSize()), (28, 12))
        height = title.height()
        testing.set_text_scale(150)
        self.assertEqual((title.font().pixelSize(), note.font().pixelSize(), cut.font().pixelSize()), (42, 18, 30))
        self.assertEqual(title.font(), fluent.font("title"))
        self.assertGreater(title.height(), height, "and the layout gave it the room")
        self.assertTrue(cut.is_cut())
        self.assertEqual(cut.toolTip(), cut.text())
        testing.set_text_scale(100)
        self.assertEqual((title.font(), title.height()), (fluent.font("title"), height))
        title.set_style("subtitle")
        testing.set_text_scale(200)
        self.assertEqual(title.font().pixelSize(), 40, "the step it has now")

    def test_the_new_size_stays_when_the_application_is_styled_again(self):
        # Qt puts the font a widget was first shown with back whenever the style sheet is set again: a
        # label that had followed the text size was at its old size after the next change of the scheme.
        label, badge, switch = fluent.Label("Text", "subtitle"), fluent.Badge("Beta"), fluent.SegmentedControl()
        switch.add_item("on", "On")
        crumbs = fluent.BreadcrumbBar(items=["Home", "Documents"])
        self.host(label, badge, switch, crumbs)
        testing.set_text_scale(150)

        def sizes() -> list[int]:
            return [widget.font().pixelSize() for widget in (label, badge, switch.item("on"), crumbs._crumbs[0])]

        self.assertEqual(sizes(), [30, 18, 21, 21])
        testing.set_scheme("light")
        self.assertEqual(sizes(), [30, 18, 21, 21])
        fluent.manager().set_glass(True)                     # one more reason to style the application again
        testing.process()
        self.assertEqual(sizes(), [30, 18, 21, 21])
        testing.set_text_scale(100)
        testing.set_scheme("dark")
        self.assertEqual(sizes(), [20, 12, 14, 14])

    def test_a_font_given_to_a_shown_widget_is_kept(self):
        label, plain, lost = fluent.Label("Step", "body"), QLabel("plain"), QLabel("lost")
        self.host(label, plain, lost)
        label.set_style("title")                             # after it was shown
        fluent.set_font(plain, fluent.font("subtitle"))
        lost.setFont(fluent.font("subtitle"))                # what Qt forgets: the reason for set_font
        testing.set_scheme("light")
        self.assertEqual((label.font().pixelSize(), plain.font().pixelSize(), lost.font().pixelSize()), (28, 20, 14))
        hidden = QLabel("never shown")
        fluent.set_font(hidden, fluent.font("caption"))      # before a widget is shown it is setFont, no more
        self.assertEqual((hidden.font().pixelSize(), hidden.dynamicPropertyNames()), (12, []))

    def test_a_font_given_to_a_shown_text_box_reaches_its_viewport(self):
        # Under the style sheet a box that was shown keeps its viewport at the font of the first show: a box
        # that sets its fixed-width type again when the text size changes had a viewport one size behind
        # (the text preview of Archive Manager: layoutcheck.follow found it).
        given, plain = QPlainTextEdit("typed"), QPlainTextEdit("typed")
        given.setFont(fluent.font("caption"))
        plain.setFont(fluent.font("caption"))
        self.host(given, plain)
        for step in ("subtitle", "body", "title"):
            fluent.set_font(given, fluent.font(step))
            plain.setFont(fluent.font(step))
        self.assertEqual((given.font().pixelSize(), given.viewport().font().pixelSize()), (28, 28))
        self.assertEqual((plain.font().pixelSize(), plain.viewport().font().pixelSize()), (28, 12), "what Qt does")
        testing.set_scheme("light")
        self.assertEqual((given.font().pixelSize(), given.viewport().font().pixelSize()), (28, 28))

    def test_a_font_of_the_applications_own_is_left_alone(self):
        clock, plain = fluent.Label("12:00", "title"), QLabel("plain")
        digits = fluent.font("title")
        digits.setStyleHint(QFont.StyleHint.Monospace)
        digits.setItalic(True)
        clock.setFont(digits)                               # what Clock does for its digits
        badge = fluent.Badge("New")
        badge.setFont(fluent.font("body-strong"))
        self.host(clock, plain, badge)
        testing.set_text_scale(150)
        self.assertEqual((clock.font(), badge.font().pixelSize()), (digits, 14), "theirs to change")
        self.assertEqual(plain.font().pixelSize(), 21, "a widget without a font of its own has the application's")
        clock.set_style("title")                            # asked for a step again: the toolkit's once more
        testing.set_text_scale(100)
        self.assertEqual(clock.font(), fluent.font("title"))

    def test_what_a_font_takes_over_from_a_parent_does_not_make_it_the_applications(self):
        from boswas_fluent.widgets.basic import follow_font

        class Stand:
            """A widget as ``follow_font`` sees it."""

            def __init__(self, font) -> None:
                self.font = lambda: font

            def setFont(self, font) -> None:
                self.font = lambda: font

            def property(self, _name):
                return None

        given = fluent.font("subtitle")
        slanted = QFont()
        slanted.setItalic(True)
        inherited = Stand(given.resolve(slanted))             # the step of the ramp, slanted as its parent is
        self.assertTrue(inherited.font().italic())
        spaced_font = fluent.font("subtitle")
        spaced_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3.0)
        spaced = Stand(spaced_font)                           # a font the program set on the widget itself
        testing.set_text_scale(150)
        self.assertEqual(follow_font(inherited, given, "subtitle").pixelSize(), 30)
        self.assertEqual(inherited.font().pixelSize(), 30)
        self.assertIs(follow_font(spaced, given, "subtitle"), given)
        self.assertEqual(spaced.font().pixelSize(), 20)

    def test_badges_chips_and_switches(self):
        def sizes() -> list:
            return [QSize(widget.sizeHint()) for widget in (badge, count, chip, switch)]

        badge, count, chip, switch = (fluent.Badge("Beta"), fluent.InfoBadge(12), fluent.TagChip("Tag"),
                                      fluent.ToggleSwitch())
        self.host(badge, count, chip, switch)
        normal = sizes()
        testing.set_text_scale(200)
        self.assertEqual((badge.font().pixelSize(), count.font().pixelSize()), (24, 24))
        fresh = [fluent.Badge("Beta"), fluent.InfoBadge(12), fluent.TagChip("Tag"), fluent.ToggleSwitch()]
        self.host(*fresh)
        self.assertEqual(sizes(), [widget.sizeHint() for widget in fresh])
        self.assertEqual([widget.size() for widget in (badge, count, chip, switch)],
                         [widget.size() for widget in fresh], "and they have that size")
        self.assertGreater(badge.width(), normal[0].width())
        testing.set_text_scale(100)
        self.assertEqual(sizes(), normal)

    def test_rows_bars_and_selectors_of_a_fixed_height(self):
        def make() -> list:
            bar = fluent.CommandBar()
            for name in ("New folder", "Rename", "Delete", "Properties"):
                bar.add_command(name, fluent.icon("list-add", symbolic=True))
            switch, pivot = fluent.SegmentedControl(), fluent.Pivot()
            for control in (switch, pivot):
                control.add_item("dark", "Dark")
                control.add_item("light", "Light")
            crumbs = fluent.BreadcrumbBar(items=["Home", "Documents", "Reports"], style="subtitle")
            return [bar, switch, pivot, crumbs, fluent.ListItem("Ada", "ada@example.org"), fluent.ListItem("Ada")]

        def measure(widgets) -> list:
            bar, switch, pivot, crumbs, two, one = widgets
            shown = [button for button in bar.findChildren(fluent.widgets.bars.CommandButton) if not button.isHidden()]
            return [bar.height(), [button.size() for button in shown],
                    [action.text() for action in bar.overflowed()], switch.size(), switch.item("dark").size(),
                    switch.item("dark").font(), pivot.item("light").geometry(), pivot.indicator_rect(),
                    crumbs.hidden_count(), [crumb.font() for crumb in crumbs._crumbs],
                    [part.geometry() for part in (*crumbs._crumbs, *crumbs._chevrons) if not part.isHidden()],
                    two.height(), one.height()]

        live = make()
        self.host(*live, width=560)
        normal = measure(live)
        self.assertEqual((normal[0], normal[-2], normal[-1], normal[2]), (32, 56, 40, []))
        for scale in (200, 150, 100):
            testing.set_text_scale(scale)
            fresh = make()
            self.host(*fresh, width=560)
            self.assertEqual(measure(live), measure(fresh), f"at {scale} %")
            if scale == 200:
                self.assertEqual((live[0].height(), live[-1].height()), (32 + fluent.grown(0), 40 + fluent.grown(0)))
                self.assertTrue(live[0].overflowed(), "what no longer fits is in the More menu")
                self.assertEqual(live[3].hidden_count(), 1, "and the start of the path in the menu of the bar")
        self.assertEqual(measure(live), normal)

    def test_a_command_comes_back_from_the_more_menu_when_the_text_gets_smaller(self):
        # Showing a button laid the bar out and resized it in the middle of its fitting, which then went on
        # with what it had decided for the old width: "Open in Photos" stayed in the More menu of Snipping
        # Tool after the text size went from 200 to 100 %, beside free room (layoutcheck.follow found it).
        def make() -> "QWidget":
            holder = QWidget()
            row = QHBoxLayout(holder)
            bar = fluent.CommandBar()
            for name in ("Save", "Copy", "Share", "Open in Photos"):
                bar.add_command(name, fluent.icon("list-add", symbolic=True))
            row.addWidget(bar, 1)
            row.addWidget(fluent.Label("A picture of the whole screen", "subtitle"))     # has its size before the bar
            holder.bar = bar
            return holder

        testing.set_text_scale(200)
        live = make()
        self.host(live, width=1000)
        self.assertEqual([action.text() for action in live.bar.overflowed()], ["Share", "Open in Photos"],
                         "the test needs a bar that has room for two commands at 200 %")
        testing.set_text_scale(100)
        fresh = make()
        self.host(fresh, width=1000)
        self.assertEqual(fresh.bar.overflowed(), [])
        self.assertEqual(live.bar.overflowed(), [], "as in a bar built at this size")
        self.assertEqual(live.bar.size(), fresh.bar.size())

    def test_a_height_of_the_programs_own_is_left_alone(self):
        row = fluent.ListItem("Ada", "ada@example.org")
        row.setFixedHeight(72)
        self.host(row)
        testing.set_text_scale(200)
        self.assertEqual(row.height(), 72)

    def navigation(self) -> "fluent.NavigationView":
        nav = fluent.NavigationView(pane_width=240, compact_below=720, search=True)
        nav.add_section("Collections")
        for key, title in (("home", "Home"), ("net", "Network connections of this device"), ("apps", "Apps")):
            nav.add_page(key, title, QWidget())
        nav.add_page("settings", "Settings", QWidget(), footer=True)
        nav.set_item_badge("apps", 12)
        return nav

    def test_the_navigation_pane(self):
        def measure(nav) -> list:
            return [nav.pane.width(), nav.is_compact(), nav.footer_list.height(), nav.title_label.font(),
                    [nav.list.visualRect(nav.list.model().index(row, 0)) for row in range(nav.list.count())]]

        live = self.show(self.navigation(), 1500, 600)
        normal = measure(live)
        self.assertEqual(normal[:3], [240, False, 40])
        testing.set_text_scale(200)
        self.assertEqual(live.pane.width(), 360, "wider for its longest label")
        self.assertEqual((live.footer_list.height(), live.list.visualRect(live.list.model().index(1, 0)).height()),
                         (row_height(), row_height()))
        self.assertEqual(measure(live), measure(self.show(self.navigation(), 1500, 600)))
        testing.set_text_scale(100)
        self.assertEqual(measure(live), normal)
        # The width under which the pane shows icons only follows the text size, in an open window too.
        narrow = self.show(self.navigation(), 1000, 600)
        self.assertFalse(narrow.is_compact())
        testing.set_text_scale(150)
        self.assertEqual((narrow.is_compact(), narrow.pane.width()), (True, narrow.COMPACT_WIDTH))
        testing.set_text_scale(100)
        self.assertEqual((narrow.is_compact(), narrow.pane.width()), (False, 240))

    def test_tables_and_trees(self):
        def make() -> list:
            table, tree = QTableWidget(3, 3), QTreeWidget()
            table.setHorizontalHeaderLabels(["Name", "New version", "Type"])
            table.setColumnWidth(0, 210)                       # a width the program gave
            tree.setColumnCount(2)
            return [table, tree]

        def measure(widgets) -> list:
            table, tree = widgets
            return [[table.columnWidth(column) for column in range(3)], table.rowHeight(0),
                    table.horizontalHeader().defaultSectionSize(), tree.header().defaultSectionSize()]

        live = make()
        self.host(*live)
        self.assertEqual(measure(live), [[210, 100, 100], 36, 100, 100])
        testing.set_text_scale(150)
        self.assertEqual(measure(live), [[210, 150, 150], fluent.grown(36), 150, 150],
                         "the rows and the columns nobody gave a width")
        fresh = make()
        self.host(*fresh)
        self.assertEqual(measure(live)[1:], measure(fresh)[1:])
        testing.set_text_scale(225)
        self.assertEqual(measure(live), [[210, 225, 225], fluent.grown(36), 225, 225])
        testing.set_text_scale(100)
        self.assertEqual(measure(live), [[210, 100, 100], 36, 100, 100], "and back")
        # Rows as high as the program wants them stay; a column the person made wider stays.
        tall = QTableWidget(2, 2)
        tall.verticalHeader().setDefaultSectionSize(64)
        self.host(tall)
        tall.setColumnWidth(1, 180)
        testing.set_text_scale(200)
        testing.set_text_scale(100)
        self.assertEqual((tall.rowHeight(0), tall.columnWidth(0), tall.columnWidth(1)), (64, 100, 180))

    def test_a_page_that_is_not_shown_asks_for_the_room_of_the_new_size(self):
        # A layout remembers the sizes of the layouts nested in it until Qt lays its widget out again, which
        # it does not do for a hidden one: the page of a stack that was not shown went on asking for the room
        # its row of buttons needed at the old text size, and its stack with it (Clock's Focus page kept its
        # cards under each other after the text had become smaller: layoutcheck.follow found it).
        def make() -> "QStackedWidget":
            stack = QStackedWidget()
            stack.addWidget(QLabel("Shown"))
            page = QWidget()
            column = QVBoxLayout(page)
            buttons = QHBoxLayout()                          # a layout in a layout
            for text in ("Pause the session", "End the session"):
                buttons.addWidget(QPushButton(text))
            column.addWidget(QLabel("Not shown"))
            column.addLayout(buttons)
            stack.addWidget(page)
            return stack

        testing.set_text_scale(200)
        live = make()
        self.host(live)
        large = live.minimumSizeHint()
        testing.set_text_scale(100)
        fresh = make()
        self.host(fresh)
        self.assertEqual(live.minimumSizeHint(), fresh.minimumSizeHint())
        self.assertLess(live.minimumSizeHint().width(), large.width() * 0.7)
        self.assertEqual(live.size(), fresh.size())

    def test_a_label_in_a_page_that_is_not_shown_takes_the_least_width_of_the_new_size(self):
        # QLabel counts its least width into the size it asks for, and keeps that until its text or its font
        # changes. A row that gives a label room for its longest text does so in fluent_text_size_changed();
        # when the widgets that are not shown were laid out before they were told, the label had been
        # measured with the least width of the old size, and stayed that wide after the text had become
        # smaller (the status rows of Control Center: layoutcheck.follow found it).
        class Line(QWidget):
            def __init__(self) -> None:
                super().__init__()
                self.state = fluent.Label("On", "body", self)
                row = QHBoxLayout(self)
                row.addWidget(fluent.Label("Firewall", "body", self), 1)
                row.addWidget(self.state)
                self.fluent_text_size_changed()

            def fluent_text_size_changed(self) -> None:
                self.state.setMinimumWidth(QFontMetrics(self.state.font()).horizontalAdvance("Not available") + 8)

        def make() -> "QStackedWidget":
            stack = QStackedWidget()
            stack.addWidget(QLabel("Shown"))
            stack.addWidget(Line())
            stack.setCurrentIndex(1)                         # opened once
            return self.show(stack, 600, 200)

        def width(stack) -> int:
            stack.setCurrentIndex(1)
            testing.process()
            return stack.widget(1).state.width()

        testing.set_text_scale(200)
        live = make()
        large = width(live)
        live.setCurrentIndex(0)
        testing.process()
        testing.set_text_scale(100)
        fresh = make()
        self.assertEqual(width(live), width(fresh))
        self.assertLess(width(live), large * 0.6)

    def test_a_scroll_area_that_is_not_shown_gives_its_page_the_height_of_the_new_size(self):
        # A scroll area makes the widget it scrolls as high as that asks for when it hears that the layout
        # changed, and Qt says that only to what is shown: on a settings page that was not open when the text
        # became larger, the cards shared the height they had needed before, each a few pixels too low for
        # its lines, until the application was styled again (Terminal's settings: layoutcheck.follow found it).
        def make() -> "QStackedWidget":
            stack = QStackedWidget()
            stack.addWidget(QLabel("Shown"))
            area, page = QScrollArea(), QWidget()
            area.setWidgetResizable(True)
            column = QVBoxLayout(page)
            for number in range(12):
                column.addWidget(fluent.SettingsCard(f"Setting {number}", "What it does, in a line of small text."))
            area.setWidget(page)
            stack.addWidget(area)
            stack.setCurrentIndex(1)                         # opened once, as a page a person has been to
            return self.show(stack, 600, 300)                # (a window: the page is as large at any text size)

        def cards(stack) -> list:
            stack.setCurrentIndex(1)
            testing.process()
            return [(card.height(), card.title_label.height())
                    for card in stack.widget(1).widget().findChildren(fluent.SettingsCard)]

        live = make()
        small = cards(live)
        live.setCurrentIndex(0)
        testing.process()
        testing.set_text_scale(200)
        fresh = make()
        self.assertEqual(cards(live), cards(fresh))
        self.assertGreater(cards(live)[0][1], small[0][1] * 1.8, "a line of the title is as high as its type")
        self.assertEqual(live.widget(1).widget().height(), fresh.widget(1).widget().height())

    def test_a_plain_text_box_counts_its_lines_again(self):
        # Qt gives a QPlainTextEdit the new font and leaves its scroll bar as it was until the box is resized:
        # with larger text the last lines of a note could not be scrolled to (layoutcheck.follow found it).
        def make() -> "QPlainTextEdit":
            box = QPlainTextEdit("\n".join(f"line {number}" for number in range(30)))
            box.setFixedHeight(200)
            return box

        def measure(box) -> tuple:
            return box.verticalScrollBar().maximum(), box.verticalScrollBar().pageStep()

        live = make()
        self.host(live)
        normal = measure(live)
        live.verticalScrollBar().setValue(7)
        testing.set_text_scale(200)
        fresh = make()
        self.host(fresh)
        self.assertEqual(measure(live), measure(fresh))
        self.assertGreater(measure(live)[0], normal[0], "fewer lines fit: there is further to scroll")
        self.assertEqual(live.verticalScrollBar().value(), 7, "and the place the person had scrolled to stays")
        testing.set_text_scale(100)
        self.assertEqual(measure(live), normal)

    def test_an_open_dialog_and_an_open_flyout(self):
        anchor = QPushButton("Anchor")
        window = self.host(anchor, width=900, height=700)
        dialog = fluent.ContentDialog(window, "Remove the printer?", "It can be added again at any time. " * 4,
                                      primary="Remove")
        dialog.open()
        tip = fluent.TeachingTip("Pinned", "Pinned folders stay at the top of the list. " * 2, window)
        tip.show_at(anchor)
        testing.process()
        card, flyout = dialog.card.height(), tip.size()
        testing.set_text_scale(200)
        self.assertGreater(dialog.card.height(), card + 40, "the card is as high as its text needs now")
        self.assertEqual(dialog.card.geometry().center().y(), dialog.rect().center().y(), "and still in the middle")
        self.assertEqual(dialog.card.strip_top, dialog._strip.geometry().top())
        self.assertEqual(layoutcheck.check(window, kinds=("text",)), [])
        self.assertGreater(tip.height(), flyout.height())
        self.assertEqual(tip.size(), tip.sizeHint())
        dialog.reject()
        tip.close()
        testing.set_text_scale(100)                         # a closed dialog is placed when it is opened
        dialog.open()
        self.assertEqual(dialog.card.height(), card)
        dialog.reject()


class Told(QWidget if support.PYSIDE else object):
    """A widget of an application that follows the text size."""

    calls: list = []

    def __init__(self, name: str, parent=None) -> None:
        super().__init__(parent)
        self.name = name
        self.fluent_text_size_changed()

    def fluent_text_size_changed(self) -> None:
        self.setFixedHeight(fluent.grown(40))
        Told.calls.append((self.name, fluent.theme().text_scale, self.font().pixelSize()))


class Broken(QWidget if support.PYSIDE else object):
    def fluent_text_size_changed(self) -> None:
        raise ValueError("a mistake in a widget")


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class HookTest(Base):
    """``fluent_text_size_changed()``: who is told, when and in which order."""

    def setUp(self) -> None:
        super().setUp()
        Told.calls = []

    def test_an_applications_widget_is_told_once_children_first(self):
        window = Told("window")
        row = QHBoxLayout(window)
        page = Told("page", window)
        row.addWidget(page)
        inner = QHBoxLayout(page)
        leaf, plain = Told("leaf", page), QWidget(page)
        inner.addWidget(leaf)
        inner.addWidget(plain)
        self.show(window, 300, 200)
        Told.calls = []
        testing.set_scheme("light")
        self.assertEqual(Told.calls, [], "a change of the colours is not a change of the text size")
        changes = []
        fluent.manager().changed.connect(changes.append)
        self.addCleanup(fluent.manager().changed.disconnect, changes.append)
        Told.calls = [("changed is emitted", 0, 0)] if changes else []
        testing.set_text_scale(150)
        self.assertEqual(Told.calls, [("leaf", 150, 21), ("page", 150, 21), ("window", 150, 21)],
                         "the theme and the application's font are the new ones already")
        self.assertEqual([theme.text_scale for theme in changes], [150], "and changed comes afterwards")
        self.assertEqual((leaf.height(), window.height()), (fluent.grown(40), fluent.grown(40)))
        testing.set_text_scale(150)
        self.assertEqual(len(Told.calls), 3, "nothing changed: nobody is told")

    def test_widgets_that_are_gone_and_widgets_that_are_new(self):
        gone = Told("gone")
        self.keep(Told("stays"))
        gone.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        testing.set_text_scale(125)
        later = self.keep(Told("later"))                     # built at 125 %: it is told of the next change
        self.assertEqual([name for name, _scale, _font in Told.calls], ["gone", "stays", "stays", "later"])
        Told.calls = []
        testing.set_text_scale(100)
        self.assertEqual(sorted(name for name, _scale, _font in Told.calls), ["later", "stays"])
        self.assertEqual(later.height(), 40)

    def test_no_widget_is_connected_to_the_manager(self):
        manager = fluent.manager()
        signal = SIGNAL("changed(PyObject)")
        before = manager.receivers(signal)
        manager.changed.connect(self.setUp)
        self.assertEqual(manager.receivers(signal), before + 1, "connections are counted")
        manager.changed.disconnect(self.setUp)
        window = self.show(gallery.GalleryWindow(), 900, 600)
        labels = len(window.findChildren(fluent.Label))
        self.assertGreater(labels, 20)
        self.assertEqual(manager.receivers(signal), before + 1, "the gallery's own connection, and no widget's")
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertEqual(manager.receivers(signal), before, "which went with the window")

    def test_a_widget_that_fails_does_not_keep_the_others_small(self):
        window = QWidget()
        row = QHBoxLayout(window)
        label, broken, told = fluent.Label("Text", "subtitle"), Broken(), Told("told")
        for widget in (label, broken, told):
            row.addWidget(widget)
        self.show(window, 400, 100)
        Told.calls = []
        testing.set_text_scale(200)
        self.assertEqual(label.font().pixelSize(), 40)
        self.assertEqual(Told.calls, [("told", 200, 28)])
        self.assertEqual(len(self.callback_errors), 1, "and the mistake is reported")
        self.assertIn("ValueError: a mistake in a widget", self.callback_errors[0])
        self.callback_errors.clear()

    def test_the_pass_is_one_look_per_widget(self):
        others = polish.follow_text_size(self.app)          # what other tests may have left alive
        window = QWidget()
        row = QHBoxLayout(window)
        for _ in range(40):
            row.addWidget(QWidget())
        row.addWidget(fluent.Label("One"))
        self.show(window, 400, 100)
        self.assertEqual(polish.follow_text_size(self.app), others + 1, "only the label had something to do")
        self.assertEqual(polish._follows[QWidget], (False, False, False))
        self.assertEqual(polish._follows[fluent.Label], (True, False, False))
        self.assertEqual(polish._follows.get(QTableWidget, (False, True, False)), (False, True, False))


if __name__ == "__main__":
    unittest.main()
