"""The layout check (boswas_fluent.layoutcheck): its rules on small made-up windows, then the toolkit's own
widgets through the gallery at the smallest screen and at large text, and what the toolkit does for large text."""

from __future__ import annotations

import os
import unittest

import support

if support.PYSIDE:
    from PySide6.QtCore import QRect, QRectF, QSize, Qt
    from PySide6.QtGui import QFontMetrics, QPainter, QPixmap
    from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QListWidget, QPushButton, QRadioButton,
                                   QScrollArea, QStyledItemDelegate, QTabBar, QTableWidget, QToolButton, QVBoxLayout,
                                   QWidget)

    import boswas_fluent as fluent
    from boswas_fluent import gallery, layoutcheck, paint, testing
    from boswas_fluent.widgets.navigation import ROW_HEIGHT, row_height

    Base = testing.FluentTestCase
    Fit = layoutcheck.FitTests
else:
    Base = unittest.TestCase
    Fit = object


def keys(findings) -> list[str]:
    return [finding.key for finding in findings]


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class RulesTest(Base):
    """Each rule finds what it is for, and nothing in a layout that holds."""

    def window(self, *widgets: "QWidget", width: int = 400, height: int = 300) -> "QWidget":
        """A window with ``widgets`` as children at the places they were given (no layout)."""
        window = QWidget()
        window.setObjectName("probe")
        for widget in widgets:
            widget.setParent(window)
        return self.show(window, width, height)

    def check(self, window, **options):
        return layoutcheck.check(window, **options)

    # --- text ---
    def test_a_label_narrower_or_lower_than_its_text(self):
        fits, narrow, low = QLabel("Fits"), QLabel("This sentence is far too long"), QLabel("Low")
        fits.setGeometry(10, 10, 200, 30)
        narrow.setGeometry(10, 50, 60, 30)
        low.setGeometry(10, 90, 200, 8)
        findings = self.check(self.window(fits, narrow, low))
        self.assertEqual(keys(findings), ['text: QWidget > QLabel "Low"',
                                          'text: QWidget > QLabel "This sentence is far too long"'])
        self.assertIn("of height", findings[0].detail)
        self.assertRegex(findings[1].detail, r"^the text needs \d+ px and has 60 px$")
        self.assertEqual(str(findings[1]), f"{findings[1].key}: {findings[1].detail}")

    def test_a_wrapped_label_needs_the_height_of_its_lines(self):
        wrapped = QLabel("One two three four five six seven eight nine ten eleven twelve")
        wrapped.setWordWrap(True)
        wrapped.setGeometry(10, 10, 120, 20)
        findings = self.check(self.window(wrapped))
        self.assertEqual(len(findings), 1)
        self.assertIn("the wrapped text needs", findings[0].detail)
        wrapped.setGeometry(10, 10, 120, wrapped.heightForWidth(120))
        self.assertEqual(self.check(wrapped.window()), [])
        wrapped.setText("Incomprehensibilities")
        wrapped.setGeometry(10, 10, 40, 100)
        self.assertIn("the longest word", self.check(wrapped.window())[0].detail)

    def test_a_picture_and_an_empty_label_are_not_text(self):
        picture, empty = QLabel(), QLabel("")
        picture.setPixmap(QPixmap(64, 64))
        picture.setGeometry(0, 0, 16, 16)
        empty.setGeometry(0, 40, 0, 0)
        self.assertEqual(self.check(self.window(picture, empty)), [])

    def test_a_tolerance_of_two_pixels(self):
        label = QLabel("Tolerance")
        width = label.sizeHint().width()
        label.setGeometry(10, 10, width - 2, 30)
        window = self.window(label)
        self.assertEqual(self.check(window), [])
        label.setGeometry(10, 10, width - 3, 30)
        self.assertEqual(len(self.check(window)), 1)
        self.assertEqual(self.check(window, tolerance=5), [])

    def test_buttons_are_measured_not_asked_for_their_hint(self):
        short, cut = QPushButton("Go"), QPushButton("Remove everything")
        short.setMinimumHeight(0)
        short.setGeometry(10, 10, 120, 26)                  # lower than its size hint, high enough for its text
        self.assertLess(short.height(), short.sizeHint().height())
        cut.setGeometry(10, 60, 70, 32)
        box, radio = QCheckBox("Start at sign-in"), QRadioButton("Every week")
        box.setGeometry(10, 110, 60, 24)
        radio.setGeometry(10, 150, 40, 24)
        findings = self.check(self.window(short, cut, box, radio))
        self.assertEqual(keys(findings), ['text: QWidget > QCheckBox "Start at sign-in"',
                                          'text: QWidget > QPushButton "Remove everything"',
                                          'text: QWidget > QRadioButton "Every week"'])
        self.assertRegex(findings[1].detail, r"^the text needs \d+ px and has \d+ px$")

    def test_tool_buttons_with_text_and_combo_boxes(self):
        icon_only = fluent.IconButton("view-refresh", "Refresh")
        icon_only.move(10, 10)
        labelled = QToolButton()
        labelled.setText("Synchronise now")
        labelled.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        labelled.setGeometry(10, 60, 50, 32)
        roomy = QToolButton()
        roomy.setText("Sync")
        roomy.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        roomy.setGeometry(10, 100, 70, 32)                  # lower than its hint (the style's 22 px and padding)
        combo, editable = QComboBox(), QComboBox()
        combo.addItems(["A choice with a long name", "B"])
        combo.setGeometry(10, 150, 90, 32)
        editable.setEditable(True)
        editable.addItems(["A choice with a long name"])
        editable.setGeometry(10, 200, 90, 32)
        findings = self.check(self.window(icon_only, labelled, roomy, combo, editable))
        self.assertEqual(keys(findings), ['text: QWidget > QComboBox "A choice with a long name"',
                                          'text: QWidget > QToolButton "Synchronise now"'])
        combo.setCurrentIndex(1)
        self.assertEqual(keys(self.check(combo.window())), ['text: QWidget > QToolButton "Synchronise now"'])

    def test_tabs_and_column_headings_that_qt_cuts(self):
        bar = QTabBar()
        bar.setUsesScrollButtons(False)
        bar.setElideMode(Qt.TextElideMode.ElideRight)
        for name in ("Documents and settings", "Pictures of the summer", "Music"):
            bar.addTab(name)
        bar.setGeometry(0, 0, 220, 40)
        bar.setAccessibleName("Open folders")
        table = QTableWidget(1, 2)
        table.setAccessibleName("Files")
        table.setHorizontalHeaderLabels(["Date of the last change", "Size"])
        table.setColumnWidth(0, 60)
        table.setGeometry(0, 60, 380, 120)
        window = self.window(bar, table)
        findings = self.check(window)
        header = layoutcheck.path(table.horizontalHeader())
        self.assertTrue(header.startswith('QWidget > QTableWidget "Files" > QHeaderView #'), header)
        self.assertEqual({finding.widget for finding in findings}, {'QWidget > QTabBar "Open folders"', header})
        details = " ".join(finding.detail for finding in findings)
        self.assertIn('the tab "Documents and settings"', details)
        self.assertIn('the column "Date of the last change"', details)
        self.assertNotIn('"Size"', details)
        # The whole text in the tool tip: cut on purpose.
        for index in range(bar.count()):
            bar.setTabToolTip(index, bar.tabText(index))
        table.horizontalHeaderItem(0).setToolTip("Date of the last change")
        self.assertEqual(self.check(window), [])

    # --- painted text ---
    class Painter(QWidget if support.PYSIDE else object):
        """Paints one text into a rectangle, the way the widget of an application does."""

        def __init__(self, text: str, rect: "QRect", *, elide: bool = True, flags: int = 0) -> None:
            super().__init__()
            self.text, self.rect_, self.elide, self.flags = text, rect, elide, flags
            self.setAccessibleName("Row")

        def paintEvent(self, _event) -> None:
            painter = QPainter(self)
            if self.elide:
                paint.elided(painter, self.rect_, self.text, fluent.font("body"), "text")
            else:
                painter.setFont(fluent.font("body"))
                painter.drawText(self.rect_, int(Qt.AlignmentFlag.AlignLeft) | self.flags, self.text)

    def painted(self, *arguments, **options) -> "QWidget":
        widget = self.Painter(*arguments, **options)
        widget.setGeometry(0, 0, 300, 100)
        self.window(widget)
        return widget

    def test_text_a_widget_paints_and_cuts(self):
        long = "A name that is longer than its row"
        widget = self.painted(long, QRect(0, 0, 90, 30))
        findings = self.check(widget.window())
        self.assertEqual(keys(findings), [f'painted: QWidget > Painter "Row" > "{long}"'])
        self.assertEqual(findings[0].detail, "is cut with an ellipsis")
        self.assertEqual(self.check(widget.window(), painted=False), [])
        self.assertEqual(self.check(widget.window(), kinds=("text", "overlap", "outside", "minimum")), [])
        self.assertEqual(self.check(self.painted(long, QRect(0, 0, 290, 30)).window()), [])
        # Without an ellipsis: clipped by the rectangle, unless the text wraps or may leave it.
        clipped = self.painted(long, QRect(0, 0, 90, 30), elide=False)
        self.assertRegex(self.check(clipped.window())[0].detail, r"^is cut: the text needs \d+ px and has 90 px$")
        for flags in (Qt.TextFlag.TextWordWrap, Qt.TextFlag.TextDontClip):
            self.assertEqual(self.check(self.painted(long, QRect(0, 0, 90, 90), elide=False,
                                                     flags=int(flags)).window()), [])

    def test_text_painted_into_a_row_that_is_too_low(self):
        widget = self.painted("Low", QRect(0, 0, 200, 9))
        findings = self.check(widget.window())
        self.assertEqual(keys(findings), ['painted: QWidget > Painter "Row"'])
        self.assertRegex(findings[0].detail, r'^1 text is cut at the top and bottom: "Low" in a font \d+ px high '
                                             r'has 9 px$')

    def test_elision_is_deliberate_where_the_whole_text_is_offered(self):
        long = "A name that is longer than its row"
        with_tip = self.painted(long, QRect(0, 0, 90, 30))
        with_tip.setToolTip(f"File: {long}")
        self.assertEqual(self.check(with_tip.window()), [])
        marked = self.painted(long, QRect(0, 0, 90, 9))
        marked.setProperty(layoutcheck.ELIDES, True)
        self.assertEqual(keys(self.check(marked.window())), ['painted: QWidget > Painter "Row"'],
                         "a row that is too low is a finding all the same")

    def test_text_a_delegate_paints_belongs_to_its_view(self):
        class Delegate(QStyledItemDelegate):
            def paint(self, painter, option, index) -> None:
                paint.elided(painter, QRectF(option.rect), index.data(), fluent.font("body"), "text")

        view = QListWidget()
        view.setAccessibleName("Files")
        view.setItemDelegate(Delegate(view))
        view.addItems(["A file with a name that no list is wide enough for.odt", "b.txt"])
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setGeometry(0, 0, 150, 200)
        window = self.window(view)
        self.assertEqual(keys(self.check(window)), [
            'painted: QWidget > QListWidget "Files" > "A file with a name that no list is wide enough …"'])
        view.item(0).setToolTip(view.item(0).text())
        self.assertEqual(self.check(window), [])
        view.item(0).setToolTip("")
        view.setProperty(layoutcheck.ELIDES, True)
        self.assertEqual(self.check(window), [])

    def test_painting_is_watched_only_during_the_check(self):
        before = (QPainter.drawText, QFontMetrics.elidedText)
        self.check(self.painted("x", QRect(0, 0, 50, 30)).window())
        self.assertEqual((QPainter.drawText, QFontMetrics.elidedText), before)

    # --- overlap ---
    def test_siblings_that_overlap(self):
        first, second, apart = QPushButton("First"), QPushButton("Second"), QPushButton("Apart")
        first.setGeometry(10, 10, 120, 32)
        second.setGeometry(100, 20, 120, 32)
        apart.setGeometry(10, 100, 120, 32)
        window = self.window(first, second, apart)
        findings = self.check(window)
        self.assertEqual(keys(findings), ['overlap: QWidget > QPushButton "First"'])
        self.assertEqual(findings[0].detail, 'overlaps QWidget > QPushButton "Second" by 30 x 22 px')
        second.setGeometry(128, 10, 120, 32)                # two pixels: within the tolerance
        self.assertEqual(self.check(window), [])

    def test_layers_and_floating_widgets_do_not_count(self):
        row = fluent.SettingsCard("Night light", "Warmer colours in the evening", None, fluent.ToggleSwitch(),
                                  clickable=True)
        row.setGeometry(0, 0, 380, 80)                      # its RowButton lies under the labels, on purpose
        picture, badge = QLabel(), fluent.InfoBadge(3)
        picture.setPixmap(QPixmap(48, 48))
        picture.setGeometry(10, 100, 48, 48)
        badge.setGeometry(46, 96, 16, 16)
        window = self.window(row, picture, badge)
        self.assertEqual(keys(self.check(window)), ["overlap: QWidget > QLabel #1"])
        badge.setProperty(layoutcheck.FLOATS, True)
        self.assertEqual(self.check(window), [])

    # --- outside ---
    def test_a_control_beyond_the_edge_of_its_window(self):
        inside, partly, gone, disabled = (QPushButton(name) for name in ("Inside", "Partly", "Gone", "Disabled"))
        inside.setGeometry(10, 10, 120, 32)
        partly.setGeometry(330, 60, 120, 32)
        gone.setGeometry(10, 400, 120, 32)
        disabled.setGeometry(330, 110, 120, 32)
        disabled.setEnabled(False)
        findings = self.check(self.window(inside, partly, gone, disabled))
        self.assertEqual(keys(findings), ['outside: QWidget > QPushButton "Gone"',
                                          'outside: QWidget > QPushButton "Partly"'])
        self.assertEqual(findings[0].detail, "wholly outside QWidget (its container): 132 px beyond the bottom")
        self.assertEqual(findings[1].detail, "partly outside QWidget (its container): 50 px beyond the right edge")

    def test_a_label_counts_by_its_text_not_its_width(self):
        wide, cut = QLabel("Short"), QLabel("Cut off")
        wide.setGeometry(10, 10, 900, 30)                   # the text is at the left, inside
        cut.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        cut.setGeometry(10, 50, 900, 30)                    # the text is at the right, outside
        self.assertEqual(keys(self.check(self.window(wide, cut))), ['outside: QWidget > QLabel "Cut off"'])

    def scroller(self, horizontal: bool) -> "QScrollArea":
        area = QScrollArea()
        area.setAccessibleName("Page")
        area.setWidgetResizable(True)
        if not horizontal:
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        row = QHBoxLayout()
        for name in ("One", "Two", "Three"):
            button = QPushButton(name)
            button.setFixedWidth(200)
            row.addWidget(button)
        layout.addLayout(row)
        for index in range(12):
            below = QPushButton(f"Below {index}")
            below.setFixedWidth(120)
            layout.addWidget(below)
        area.setWidget(content)
        area.setGeometry(0, 0, 400, 300)
        return area

    def test_what_a_scroll_area_can_scroll_to_is_in_reach(self):
        self.assertEqual(self.check(self.window(self.scroller(horizontal=True))), [])

    def test_what_a_scroll_area_cannot_scroll_to_is_not(self):
        findings = self.check(self.window(self.scroller(horizontal=False)))
        self.assertEqual(keys(findings), ['outside: QWidget > QScrollArea "Page"',
                                          'outside: QWidget > QScrollArea "Page" > QPushButton "Three"',
                                          'outside: QWidget > QScrollArea "Page" > QPushButton "Two"'])
        self.assertRegex(findings[0].detail, r"^its content is \d+ px wider than the scroll area, which does not "
                                             r"scroll sideways$")
        self.assertRegex(findings[1].detail, r'^wholly outside QWidget > QScrollArea "Page" \(a scroll area that '
                                             r'does not scroll that way\): \d+ px beyond the right edge$')
        self.assertTrue(findings[2].detail.startswith("partly outside"))

    # --- minimum ---
    def test_a_window_that_cannot_be_as_small_as_the_smallest_screen(self):
        self.assertEqual(layoutcheck.SMALLEST, (1024, 720))
        small = self.window()
        small.setMinimumSize(1024, 720)
        self.assertEqual(self.check(small), [])
        large = self.window()
        large.setMinimumSize(1200, 700)
        findings = self.check(large)
        self.assertEqual(keys(findings), ["minimum: QWidget"])
        self.assertEqual(findings[0].detail, "minimumSize is 1200 x 700 px: larger than 1024 x 720")
        needs = QWidget()
        layout = QHBoxLayout(needs)
        for _index in range(6):
            button = QPushButton("A button")
            button.setMinimumWidth(220)
            layout.addWidget(button)
        needs.setMinimumSize(300, 100)                      # the window may be small; its content cannot
        self.show(needs, 1024, 720)
        self.assertRegex(" ".join(str(finding) for finding in self.check(needs)),
                         r"minimum: QWidget: minimumSizeHint is \d{4} x \d+ px: larger than 1024 x 720")
        self.assertEqual(self.check(large, smallest=(1280, 800)), [])

    # --- the check itself ---
    def test_only_a_shown_window_and_only_known_kinds(self):
        hidden = self.keep(QWidget())
        with self.assertRaisesRegex(ValueError, "not shown"):
            self.check(hidden)
        with self.assertRaisesRegex(ValueError, "unknown kind of finding: 'colour'"):
            self.check(self.window(), kinds=("colour",))

    def test_hidden_widgets_and_other_windows_are_not_looked_at(self):
        hidden, popup = QLabel("This sentence is far too long"), QLabel("This sentence is far too long")
        hidden.setGeometry(0, 0, 20, 20)
        window = self.window(hidden)
        hidden.hide()
        popup.setParent(window, Qt.WindowType.ToolTip)
        popup.setGeometry(0, 0, 20, 20)
        popup.show()
        self.assertEqual(self.check(window), [])

    def test_paths_name_a_widget_so_that_it_can_be_found(self):
        window = QWidget()
        outer = QVBoxLayout(window)
        group = QWidget()
        group.setAccessibleName("Sound")
        inner = QVBoxLayout(group)
        named, plain_one, plain_two, by_object = QPushButton("Mute"), QWidget(), QWidget(), QWidget()
        named.setAccessibleName("Mute the speakers")
        by_object.setObjectName("meter")
        for widget in (named, plain_one, plain_two, by_object):
            inner.addWidget(widget)
        outer.addWidget(group)
        self.show(window, 300, 300)
        self.assertEqual(layoutcheck.path(named), 'QWidget > QWidget "Sound" > QPushButton "Mute the speakers"')
        self.assertEqual(layoutcheck.path(plain_one), 'QWidget > QWidget "Sound" > QWidget #1')
        self.assertEqual(layoutcheck.path(plain_two), 'QWidget > QWidget "Sound" > QWidget #2')
        plain_one.raise_()                                  # the order of the children changes, the number does not
        self.assertEqual(layoutcheck.path(plain_two), 'QWidget > QWidget "Sound" > QWidget #2')
        self.assertEqual(layoutcheck.path(by_object), 'QWidget > QWidget "Sound" > QWidget "meter"')
        self.assertEqual(layoutcheck.path(window), "QWidget")
        long = QLabel("x" * 80, window)
        self.assertEqual(layoutcheck.path(long), f'QWidget > QLabel "{"x" * 47}…"')


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class SurveyTest(Base):
    def test_known_findings_new_ones_and_stale_ones(self):
        finding = layoutcheck.Finding
        known = layoutcheck.Known({
            'text: Window > QLabel "Title"': ((150, 200), "the header has a fixed height"),
            'painted: Window > List > "*"': ((200,), "file names"),
            "overlap: Window > Gone": ((100, 200), "fixed since"),
        })
        found = [finding("text", 'Window > QLabel "Title"', "…"),
                 finding("painted", 'Window > List > "a.txt"', "…"), finding("minimum", "Window", "…")]
        self.assertEqual([item.key for item in known.new(found, 200)], ["minimum: Window"])
        self.assertEqual(known.stale(200), ["overlap: Window > Gone"])
        self.assertEqual([item.key for item in known.new(found, 100)],
                         ['text: Window > QLabel "Title"', 'painted: Window > List > "a.txt"', "minimum: Window"],
                         "known at other text sizes only")
        self.assertEqual(known.stale(150), ['text: Window > QLabel "Title"'])
        self.assertEqual(layoutcheck.Known().new(found, 100), found)

    def window(self) -> "QWidget":
        window = QWidget()
        self.label = QLabel("A label that needs its room", window)
        self.label.setGeometry(10, 10, 300, 30)
        self.button = QPushButton("Far to the right", window)
        self.button.setGeometry(1040, 60, 160, 32)
        self.show(window, 1200, 400)
        return window

    def test_every_size_scheme_and_state(self):
        window, shown = self.window(), []
        states = {"wide": lambda: (shown.append("wide"), self.label.resize(300, 30)),
                  "narrow": lambda: (shown.append("narrow"), self.label.resize(40, 30))}
        report = self.tmp / "report.txt"
        os.environ["BOSWAS_LAYOUT_REPORT"] = str(report)
        self.addCleanup(os.environ.pop, "BOSWAS_LAYOUT_REPORT", None)
        known = layoutcheck.Known({'outside: QWidget > QPushButton "Far to the right"': ((100,), "test"),
                                   "minimum: QWidget": ((100,), "not there")})
        lines = layoutcheck.survey(window, 100, known, sizes=((1024, 720), (1200, 400)), states=states)
        label = 'text: QWidget > QLabel "A label that needs its room"'
        self.assertEqual([line.split(": the text")[0] for line in lines], [
            f"[100 % dark 1024x720 narrow] {label}", f"[100 % dark 1200x400 narrow] {label}",
            f"[100 % light 1024x720 narrow] {label}", f"[100 % light 1200x400 narrow] {label}",
            "[100 %] not found any more, take it out of the known findings: minimum: QWidget"])
        self.assertEqual(shown, ["wide", "narrow"] * 4)
        self.assertEqual(fluent.manager().scheme, "dark", "the scheme is put back")
        self.assertIsNone(fluent.manager()._forced_reduced, "and so is the motion setting")
        written = report.read_text().splitlines()
        self.assertEqual(len(written), 8, "every finding, known or not: the button at 1024 wide in both states "
                                          "and schemes, the label where it is narrow")
        self.assertTrue(written[0].startswith("[100 % dark 1024x720 wide] outside: QWidget > QPushButton"))
        self.assertEqual(layoutcheck.survey(window, 100, known, sizes=((1200, 400),), schemes=("dark",),
                                            last=False), [f"[100 % dark 1200x400] {label}: "
                                                          f"{layoutcheck.check(window)[0].detail}"])


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class GalleryFitTest(Fit, Base):
    """Every widget of the toolkit, as the gallery shows it: at 1024 by 720 and at the gallery's own size, at
    100, 150 and 200 % text, dark and light. Nothing is known and left."""

    fit_sizes = (layoutcheck.SMALLEST, (1180, 820)) if support.PYSIDE else ()

    def fit_window(self):
        return self.show(gallery.GalleryWindow(states=True))

    def fit_states(self, window):
        nav = window.navigation
        pages = [key for key, _title, _icon in gallery.PAGES] + ["about"]
        return {key: (lambda key=key: nav.set_current(key)) for key in pages}


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class LargeTextTest(Base):
    """What the toolkit does so that Accessibility > Text size does not cut text."""

    def test_heights_and_widths_that_follow_the_text_size(self):
        self.assertEqual((fluent.grown(32), fluent.grown(18, "caption"), fluent.scaled(100)), (32, 18, 100))
        body = fluent.font("body").pixelSize()
        normal = QFontMetrics(fluent.font("body")).height()
        testing.set_text_scale(200)
        self.assertEqual(fluent.font("body").pixelSize(), body * 2)
        taller = QFontMetrics(fluent.font("body")).height() - normal
        self.assertGreater(taller, 10)
        self.assertEqual((fluent.grown(32), fluent.scaled(100), fluent.scaled(72)), (32 + taller, 200, 144))
        testing.set_text_scale(100)
        self.assertEqual(fluent.grown(32), 32)

    def test_the_controls_of_the_style_sheet_grow_with_the_text(self):
        self.assertIn("min-height: 30px;", self.app.styleSheet())
        testing.set_text_scale(200)
        sheet = self.app.styleSheet()
        self.assertIn("QCheckBox, QRadioButton { color: #FFFFFF; spacing: 8px; background: transparent; "
                      "min-height: 42px;", sheet)
        self.assertIn("min-height: 50px;", sheet)
        self.assertNotIn("min-height: 30px;", sheet)
        # A button whose height the program fixed for normal text is not cut: the style sheet's minimum wins.
        window = QWidget()
        layout = QVBoxLayout(window)
        button, box = QPushButton("Apply"), QCheckBox("Start at sign-in")
        button.setFixedHeight(32)
        layout.addWidget(button)
        layout.addWidget(box)
        self.show(window, 300, 60)                          # too low for both: each keeps its line of text
        self.assertGreaterEqual(button.height(), button.fontMetrics().height())
        self.assertGreaterEqual(box.height(), box.fontMetrics().height())
        self.assertEqual([finding.key for finding in layoutcheck.check(window, kinds=("text",))], [])

    def test_a_small_icon_button_has_the_size_it_was_given(self):
        small, usual = fluent.IconButton("view-refresh", "Refresh", size=26, icon_size=14), fluent.IconButton(
            "view-refresh", "Refresh")
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(small)
        row.addWidget(usual)
        holder.setFixedHeight(30)                           # a status bar: the 26 px button was 32 high and cut
        self.show(holder)
        self.assertEqual((small.size(), usual.size()), (QSize(26, 26), QSize(32, 32)))
        self.assertEqual(layoutcheck.check(holder), [])

    def test_a_label_that_elides_says_the_whole_text_in_its_tool_tip(self):
        text = "Tuesday, 17 November 2026"
        label = fluent.Label(text, "subtitle", elide=True)
        self.assertTrue(label.elides())
        self.assertLess(label.minimumSizeHint().width(), 60, "it can be far narrower than its text")
        holder = QWidget()
        label.setParent(holder)
        label.setGeometry(0, 0, 120, 40)
        self.show(holder, 400, 100)
        self.assertTrue(label.is_cut())
        self.assertEqual(label.toolTip(), text)
        self.assertEqual(layoutcheck.check(holder), [], "cut on purpose, and whole in the tool tip")
        colours = {label.grab().toImage().pixelColor(x, y).name() for x in range(120) for y in range(40)}
        self.assertGreater(len(colours), 1, "the text is painted")
        label.setGeometry(0, 0, 390, 40)
        testing.process()
        self.assertFalse(label.is_cut())
        self.assertEqual(label.toolTip(), "")
        label.setText(text * 3)
        self.assertEqual(label.toolTip(), text * 3)
        plain = fluent.Label(text, "subtitle")
        self.assertFalse(plain.elides() or plain.is_cut())
        self.assertGreater(plain.minimumSizeHint().width(), 200)

    def navigation(self, width: int) -> "fluent.NavigationView":
        nav = fluent.NavigationView(pane_width=240, compact_below=720)
        nav.add_section("Collections")
        for key, title in (("home", "Home"), ("net", "Network connections of this device"), ("apps", "Apps")):
            nav.add_page(key, title, QWidget(), tooltip=f"All about {key}")
        nav.set_item_badge("apps", 12)
        self.show(nav, width, 600)
        return nav

    def test_the_navigation_pane_at_the_normal_text_size(self):
        nav = self.navigation(1000)
        self.assertEqual((nav.pane.width(), nav.is_compact(), row_height()), (240, False, ROW_HEIGHT))
        self.assertTrue(self.navigation(700).is_compact())
        delegate, index = nav.list.itemDelegate(), nav.list.model().index(2, 0)
        rect = QRectF(nav.list.visualRect(index))
        self.assertEqual(delegate.tool_tip(rect, nav.list.model().index(1, 0)), "All about home")
        self.assertEqual(delegate.tool_tip(rect, index), "Network connections of this device\nAll about net",
                         "a label that is cut is said whole before the tool tip")
        self.assertEqual(layoutcheck.check(nav), [], "which makes cutting it deliberate")

    def test_the_navigation_pane_at_large_text(self):
        testing.set_text_scale(200)
        self.assertGreater(row_height(), ROW_HEIGHT)
        nav = self.navigation(1500)
        self.assertEqual(nav.pane.width(), 360, "wider for its longest label, up to half as wide again")
        self.assertFalse(nav.is_compact())
        self.assertEqual(nav.list.visualRect(nav.list.model().index(1, 0)).height(), row_height())
        self.assertTrue(self.navigation(1400).is_compact(), "the width under which it shows icons only doubled")
        self.assertEqual(layoutcheck.check(nav), [], "the labels, the header and the badge are whole")

    def test_rows_and_bars_of_a_fixed_height_at_large_text(self):
        def heights() -> list[int]:
            bar = fluent.CommandBar()
            new = bar.add_command("New", fluent.icon("list-add", symbolic=True))
            switch = fluent.SegmentedControl()
            switch.add_item("dark", "Dark")
            return [bar.sizeHint().height(), bar.button(new).height(),
                    switch.item("dark").sizeHint().height(), fluent.ListItem("Ada", "ada@example.org").height(),
                    fluent.ListItem("Ada").height(), fluent.InfoBadge(3).sizeHint().height(),
                    fluent.TagChip("Tag").sizeHint().height()]

        self.assertEqual(heights(), [32, 32, 30, 56, 40, 16, 28])
        testing.set_text_scale(200)
        body, caption = fluent.grown(0), fluent.grown(0, "caption")
        self.assertGreater(min(body, caption), 10)
        self.assertEqual(heights(), [32 + body, 32 + body, 30 + body, 56 + body + caption, 40 + body,
                                     QFontMetrics(fluent.font("caption")).height(), 28 + body])

    def test_columns_nobody_gave_a_width_are_wider_at_large_text(self):
        normal = QTableWidget(1, 2)
        self.show(normal, 400, 200)
        self.assertEqual(normal.horizontalHeader().defaultSectionSize(), 100)
        testing.set_text_scale(150)
        table = QTableWidget(1, 2)
        table.setHorizontalHeaderLabels(["New version", "Type"])
        self.show(table, 400, 200)
        self.assertEqual(table.horizontalHeader().defaultSectionSize(), 150)
        self.assertEqual(table.columnWidth(0), 150)
        self.assertGreaterEqual(table.verticalHeader().defaultSectionSize(), fluent.grown(36))
        self.assertEqual(layoutcheck.check(table), [])

    def test_the_text_size_of_a_test_is_put_back(self):
        testing.set_text_scale(150)
        self.assertEqual(fluent.theme().text_scale, 150)
        super().tearDown()
        try:
            self.assertEqual(fluent.theme().text_scale, 100)
            self.assertEqual(self._kept, [])
        finally:
            super().setUp()


if __name__ == "__main__":
    unittest.main()
