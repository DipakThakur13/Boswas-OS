"""Does an open window follow a change of the text size? The check itself (``layoutcheck.follow``,
``FollowTests``) on small made-up windows: each way a widget can keep what it took from the text size when it
was built is found and named, the documented way to follow passes, and what is data is left out. Then the
gallery through the mixin, as an application's ``test_fit.py`` uses it."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support

if support.PYSIDE:
    from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt, QTimer
    from PySide6.QtGui import QFontMetrics, QPainter
    from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QStyledItemDelegate,
                                   QTextEdit, QVBoxLayout, QWidget)

    import boswas_fluent as fluent
    from boswas_fluent import gallery, layoutcheck, testing

    Base = testing.FluentTestCase
    Follow = layoutcheck.FollowTests
else:
    Base = unittest.TestCase
    Follow = object
    QWidget = QStyledItemDelegate = QAbstractListModel = object


class Probe(QWidget):
    """A window of one column of widgets."""

    def __init__(self, *widgets) -> None:
        super().__init__()
        self.setObjectName("probe")
        layout = QVBoxLayout(self)
        for widget in widgets:
            layout.addWidget(widget)
        layout.addStretch(1)


class Row(QWidget):
    """A row as an application writes one: a height that holds a line of text."""

    def __init__(self, follows: bool) -> None:
        super().__init__()
        self.follows = follows
        self.setFixedHeight(fluent.grown(40))

    def fluent_text_size_changed(self) -> None:
        if self.follows:
            self.setFixedHeight(fluent.grown(40))


class Painted(QWidget):
    """A widget that paints its text itself, in a font it took when it was built or takes when it paints."""

    def __init__(self, follows: bool) -> None:
        super().__init__()
        self.follows = follows
        self._font = fluent.font("body-strong")
        self.setMinimumHeight(80)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setFont(fluent.font("body-strong") if self.follows else self._font)
        painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "Seven")
        painter.drawText(4, 20, "at a point")


class Rows(QStyledItemDelegate):
    """A delegate with a row height of its own: measured once, or whenever it is asked."""

    def __init__(self, follows: bool, parent) -> None:
        super().__init__(parent)
        self.follows = follows
        self._height = fluent.grown(44)

    def sizeHint(self, option, index) -> "QSize":
        return QSize(120, fluent.grown(44) if self.follows else self._height)


class Names(QAbstractListModel):
    """A model that gives its rows a font: one it kept, or the one of now."""

    def __init__(self, follows: bool) -> None:
        super().__init__()
        self.follows = follows
        self._font = fluent.font("caption")

    def rowCount(self, _parent=QModelIndex()) -> int:
        return 3

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return f"Row {index.row()}"
        if role == Qt.ItemDataRole.FontRole:
            return fluent.font("caption") if self.follows else self._font
        return None


class Cards(QWidget):
    """Two cards beside each other where both fit, under each other where they do not: decided from the
    width when the widget is built and when it is resized, and with ``follows`` also when the text size changes."""

    def __init__(self, follows: bool) -> None:
        super().__init__()
        self.follows = follows
        self._layout = QHBoxLayout(self)
        for text in ("Session", "Break"):
            self._layout.addWidget(QLabel(text))
        self._arrange()

    def _arrange(self) -> None:
        wide = self.width() >= fluent.scaled(260)
        self._layout.setDirection(QHBoxLayout.Direction.LeftToRight if wide else QHBoxLayout.Direction.TopToBottom)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._arrange()

    def fluent_text_size_changed(self) -> None:
        if self.follows:
            self._arrange()


class Stepped(Probe):
    """A window that gives its label a font when it is built, and again when the text size changes."""

    def __init__(self, give) -> None:
        self.label = QLabel("Step")
        self.label.setFont(fluent.font("title"))
        super().__init__(self.label)
        self.give = give

    def fluent_text_size_changed(self) -> None:
        self.give(self.label, fluent.font("title"))


class Page(Probe):
    """An article laid out as rich text, with the size of its type written into the markup."""

    def __init__(self, follows: bool) -> None:
        self.article = QTextEdit()
        self.article.setReadOnly(True)
        self.article.setFixedHeight(200)
        super().__init__(self.article)
        self.follows = follows
        self._write()

    def _write(self) -> None:
        size = fluent.font("body-large").pixelSize()
        self.article.setHtml("".join(f'<p style="font-size: {size}px">Paragraph {number}</p>' for number in range(12)))

    def fluent_text_size_changed(self) -> None:
        if self.follows:
            self._write()


class Late(QWidget):
    """A row that takes its height a moment after the text size changed (as a text that is laid out in steps)."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(fluent.grown(40))

    def fluent_text_size_changed(self) -> None:
        QTimer.singleShot(40, self, lambda: self.setFixedHeight(fluent.grown(40)))


class Rebuilt(QWidget):
    """A window that follows by building its content again: it looks right, and what was typed is gone."""

    def __init__(self, rebuilds: bool) -> None:
        super().__init__()
        self.setObjectName("probe")
        self.rebuilds = rebuilds
        self._layout = QVBoxLayout(self)
        self._build()

    def _build(self) -> None:
        self.field, self.row = QLineEdit(), Row(True)
        self._layout.addWidget(self.field)
        self._layout.addWidget(self.row)

    def fluent_text_size_changed(self) -> None:
        if self.rebuilds:
            for widget in (self.field, self.row):
                self._layout.removeWidget(widget)
                widget.setParent(None)
            self._build()


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class FollowTest(Base):
    """``follow``: what an open window keeps of the text size it was built at, by widget, with the numbers."""

    def setUp(self) -> None:
        super().setUp()
        patience = mock.patch.object(layoutcheck, "_PATIENCE", 1)       # these windows have nothing left to do
        patience.start()
        self.addCleanup(patience.stop)

    def lines(self, make, scales=(100, 200), **options) -> list[str]:
        options.setdefault("sizes", ((420, 400),))
        return layoutcheck.follow(lambda: self.show(make()), scales, **options)

    def grown(self, pixels: int, scale: int = 200) -> int:
        testing.set_text_scale(scale)
        return fluent.grown(pixels)

    def test_a_height_from_grown_that_is_kept(self):
        taller = self.grown(40)
        self.assertGreater(taller, 50)
        self.assertEqual(self.lines(lambda: Probe(Row(False))),
                         [f"[100 to 200 % 420x400] follow: Probe > Row #1: it is 398 x 40 px, built at 200 %: "
                          f"398 x {taller} px"])
        self.assertEqual(fluent.theme().text_scale, 200, "the window to compare with was built at the new size")
        self.assertEqual(self.lines(lambda: Probe(Row(True))), [], "set again in fluent_text_size_changed()")
        back = self.lines(lambda: Probe(Row(False)), (200, 100))
        self.assertEqual(back, [f"[200 to 100 % 420x400] follow: Probe > Row #1: it is 398 x {taller} px, built at "
                                "100 %: 398 x 40 px"], "and smaller text leaves it too high")
        self.assertIsNone(fluent.manager()._forced_reduced, "the motion setting is put back")

    def test_what_stands_under_a_widget_that_is_kept_is_said_after_it(self):
        lines = self.lines(lambda: Probe(Row(False), fluent.Label("Under it")))
        self.assertEqual(len(lines), 2)
        self.assertIn("Row #1: it is 398 x 40 px", lines[0])
        self.assertRegex(lines[1], r'Label "Under it": it is at 11, \d+ in its parent, built at 200 %: at 11, \d+$')

    def test_a_font_that_is_kept(self):
        def kept() -> "QWidget":
            label = QLabel("Title")
            label.setFont(fluent.font("subtitle"))                      # taken once
            return Probe(label)

        lines = self.lines(kept)
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r'^\[100 to 200 % 420x400\] follow: Probe > QLabel "Title": its font is 20 px, '
                                   r'built at 200 %: 40 px; it is 398 x \d+ px, built at 200 %: 398 x \d+ px$')
        self.assertEqual(self.lines(lambda: Probe(fluent.Label("Title", "subtitle"))), [], "the toolkit's label")

    def test_a_font_given_to_a_shown_widget_with_setfont_is_lost(self):
        # Both set the font again when the text size changes. What setFont alone gave, the style sheet takes
        # back the next time the application is styled (it keeps the font of the first show): the check
        # styles it once more after the change, as the next change of the scheme does.
        lines = self.lines(lambda: Stepped(QLabel.setFont))
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r'^\[100 to 200 %, and the application styled once more 420x400\] follow: Stepped > '
                                   r'QLabel "Step": its font is 28 px, built at 200 %: 56 px; ')
        self.assertEqual(self.lines(lambda: Stepped(QLabel.setFont), restyle=False), [], "what the change alone shows")
        self.assertEqual(self.lines(lambda: Stepped(fluent.set_font)), [])

    def test_a_window_that_is_right_only_when_it_is_styled_once_more_does_not_follow(self):
        class Early(QWidget):
            """A label with room for its longest text, which is measured before it is given the room of the
            new size: QLabel counts its least width into what it asks for, and keeps that."""

            def __init__(self) -> None:
                super().__init__()
                self.label = fluent.Label("On", "body", self)
                row = QHBoxLayout(self)
                row.addWidget(self.label)
                row.addStretch(1)
                self.fluent_text_size_changed()

            def fluent_text_size_changed(self) -> None:
                self.label.sizeHint()
                self.label.setMinimumWidth(QFontMetrics(self.label.font()).horizontalAdvance("Not available") + 8)

        made = []

        def window() -> "QWidget":
            made.append(Early())
            return Probe(made[-1])

        # Styling the application once more makes every label measure again, and this one is right then:
        # that comes after the comparison, not before it.
        lines = self.lines(window, (200, 100))
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r'^\[200 to 100 % 420x400\] follow: Probe > Label "On": it is \d+ x \d+ px, '
                                   r'built at 100 %: \d+ x \d+ px$')
        live, built = made[0].label, made[1].label
        self.assertEqual(live.width(), built.width(), "styled once more, it is as wide as the one built at 100 %")
        self.assertIn(f"built at 100 %: {built.width()} x", lines[0])
        self.assertEqual(self.lines(window, (100, 200)), [], "(with larger text the least width holds it)")

    def test_a_delegate_that_keeps_its_size_hint(self):
        def window(follows: bool) -> "QWidget":
            view = QListWidget()
            view.addItems(["One", "Two", "Three"])
            view.setItemDelegate(Rows(follows, view))
            return Probe(view)

        lines = self.lines(lambda: window(False))
        self.assertEqual(len(lines), 1)
        taller = self.grown(44)
        self.assertRegex(lines[0], rf"QListWidget #1: 3 of its first 3 items differ: item 1 is \d+ x 44 px at 0, 0, "
                                   rf"built at 200 %: \d+ x {taller} px at 0, 0$")
        self.assertEqual(self.lines(lambda: window(True)), [], "the toolkit lays an item view out again")

    def test_a_font_a_model_keeps(self):
        def window(follows: bool) -> "QWidget":
            view = QListView()
            view.setModel(Names(follows))
            view.model().setParent(view)
            return Probe(view)

        lines = self.lines(lambda: window(False))
        self.assertEqual(len(lines), 1)
        self.assertIn("the font of its model 12 px, built at 200 %:", lines[0])
        self.assertIn("the font of its model 24 px", lines[0])
        self.assertEqual(self.lines(lambda: window(True)), [])

    def test_text_painted_in_a_font_that_is_kept(self):
        lines = self.lines(lambda: Probe(Painted(False)))
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r'Painted #1: it paints "Seven" in a font \d+ px high into 398 x 80 px at 0, 0, '
                                   r'built at 200 %: in a font \d+ px high into 398 x 80 px at 0, 0 '
                                   r'\(and 1 more of the 2 texts it paints\)$')
        low, high = (int(number) for number in
                     __import__("re").findall(r"in a font (\d+) px high", lines[0]))
        self.assertEqual(high, QFontMetrics(fluent.font("body-strong")).height())
        self.assertLess(low, high)
        self.assertEqual(self.lines(lambda: Probe(Painted(True))), [], "a widget that asks the theme when it paints")

    def test_an_arrangement_decided_from_a_width(self):
        lines = self.lines(lambda: Probe(Cards(False)), (100, 200))
        self.assertTrue(any('QLabel "Break"' in line and "it is at 202, 9 in its parent, built at 200 %: at 9, "
                            in line for line in lines), lines)
        self.assertEqual(self.lines(lambda: Probe(Cards(True))), [])

    def test_text_laid_out_in_a_font_that_is_kept(self):
        lines = self.lines(lambda: Page(False))
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"Page > QTextEdit #1: it scrolls 0 sideways and \d+ up and down, built at "
                                   r"200 %: 0 and \d+$")
        self.assertEqual(self.lines(lambda: Page(True)), [])

    def test_a_window_that_is_still_at_work_is_given_time(self):
        self.assertEqual(len(self.lines(lambda: Probe(Late()))), 1, "looked at too early both times")
        with mock.patch.object(layoutcheck, "_PATIENCE", 150):
            self.assertEqual(self.lines(lambda: Probe(Late())), [], "what differs is looked at again after a pause")
            self.assertEqual(len(self.lines(lambda: Probe(Row(False)))), 1, "and what stays is a difference")

    def test_a_window_without_states_is_looked_at_as_it_is(self):
        for states in (None, lambda window: {}):
            lines = self.lines(lambda: Probe(Row(False)), states=states)
            self.assertEqual(len(lines), 1, states)
            self.assertTrue(lines[0].startswith("[100 to 200 % 420x400] follow: Probe > Row #1"))

    def test_the_window_to_compare_with_is_another_one_and_both_stay_open(self):
        window = self.show(Probe(Row(False)))
        with self.assertRaisesRegex(ValueError, "returned or closed the window it made before"):
            layoutcheck.follow(lambda: window, (100, 200), sizes=((420, 400),))
        made = []

        def one_at_a_time() -> "QWidget":
            for earlier in made:
                earlier.close()
            made.append(self.show(Probe(Row(True))))
            return made[-1]

        with self.assertRaisesRegex(ValueError, "leave the one that was changed open"):
            layoutcheck.follow(one_at_a_time, (100, 200), sizes=((420, 400),))

    def test_one_size_after_another_and_every_state(self):
        def window() -> "QWidget":
            made = Probe(Row(False), Row(True))
            made.rows = made.findChildren(Row)
            return made

        def states(window) -> dict:
            return {"first": lambda: (window.rows[0].show(), window.rows[1].hide()),
                    "second": lambda: (window.rows[1].show(), window.rows[0].hide())}

        lines = self.lines(window, (100, 150, 125, 175), states=states, sizes=((420, 400), (500, 300)))
        self.assertEqual([line.split("]")[0] + "]" for line in lines],
                         ["[100 to 150 to 125 to 175 % 420x400 first]", "[100 to 150 to 125 to 175 % 500x300 first]"])
        self.assertIn("built at 175 %", lines[0])

    def test_what_is_data_is_left_out_with_a_reason(self):
        made = []

        def window() -> "QWidget":
            made.append(None)
            holder = QWidget()
            holder.setObjectName("clock")
            row = QHBoxLayout(holder)
            row.addWidget(QLabel(f"12:00:0{len(made)}"))               # another second in every window
            return Probe(holder, Row(True))

        lines = self.lines(window)
        self.assertEqual(len(lines), 2, "a text of its own is a widget of its own")
        self.assertIn('QWidget "clock" > QLabel "12:00:01": it is shown, built at 200 %: not there', lines[0])
        self.assertIn('QWidget "clock" > QLabel "12:00:02": it is not there, built at 200 %: shown', lines[1])
        data = {'Probe > QWidget "clock" > QLabel "12:00:??"': "the time of day"}
        self.assertEqual(self.lines(window, data=data), [])
        self.assertEqual(self.lines(window, data={'Probe > QWidget "clock"': "the time, and all that is in it"}), [])
        stale = self.lines(window, data={**data, 'Probe > QLabel "dice"': "a number thrown"})
        self.assertEqual(stale, ['[100 to 200 %] matches no widget any more, take it out of the data that is left '
                                 'out: Probe > QLabel "dice"'])

    def test_known_differences_new_ones_and_stale_ones(self):
        def window() -> "QWidget":
            return Probe(Row(False))

        entry = {"follow: Probe > Row #1": ((200,), "the row is replaced next")}
        self.assertEqual(self.lines(window, known=layoutcheck.Known(entry)), [])
        self.assertEqual(len(self.lines(window, (100, 150), known=layoutcheck.Known(entry))), 1, "known at 200 % only")
        gone = self.lines(lambda: Probe(Row(True)), known=layoutcheck.Known(entry))
        self.assertEqual(gone, ["[100 to 200 %] not found any more, take it out of the known differences: "
                                "follow: Probe > Row #1"])
        self.assertEqual(self.lines(lambda: Probe(Row(True)), known=layoutcheck.Known(entry), last=False), [])

    def test_every_difference_goes_to_the_report(self):
        report = self.tmp / "report.txt"
        with mock.patch.dict(os.environ, {"BOSWAS_LAYOUT_REPORT": str(report)}):
            self.lines(lambda: Probe(Row(False)), known=layoutcheck.Known({"follow: Probe > Row #1": ((200,), "")}))
        self.assertEqual(len(report.read_text().splitlines()), 1)
        self.assertTrue(report.read_text().startswith("[100 to 200 % 420x400] follow: Probe > Row #1: it is"))

    def test_what_the_person_did_stays(self):
        def typed(window):
            window.field.setText("half a sentence")
            return lambda: window.field.text()

        self.assertEqual(self.lines(lambda: Rebuilt(False), person=typed), [])
        lines = self.lines(lambda: Rebuilt(True), person=typed)
        self.assertEqual(lines, ["[100 to 200 %] what the person had done in the window did not stay: "
                                 "'half a sentence' before the change of the text size, '' after it"],
                         "the window is as one built at 200 %, and that is not enough")

    def test_the_layout_check_is_part_of_the_comparison(self):
        def window() -> "QWidget":
            return self.show(Probe(fluent.Label("A name that is longer than the room it has", elide=True)), 200, 100)

        changed = layoutcheck.snapshot(window())
        self.assertEqual(changed.findings, {}, "cut on purpose, and whole in the tool tip")
        self.assertEqual(len(changed.widgets['Probe > Label "A name that is longer than the room it has"']), 1)
        other = layoutcheck.snapshot(window())
        self.assertEqual(layoutcheck.differences(changed, other, 100), [])
        finding = layoutcheck.Finding("text", "Probe > QLabel #1", "the text needs 90 px and has 60 px")
        other.findings[finding.key] = finding
        self.assertEqual([str(found) for found in layoutcheck.differences(changed, other, 100)],
                         ['follow: Probe > QLabel #1: the layout check finds nothing, built at 100 %: '
                          '"text: the text needs 90 px and has 60 px"'])
        self.assertEqual([found.detail for found in layoutcheck.differences(other, changed, 100)],
                         ['the layout check finds "text: the text needs 90 px and has 60 px", built at 100 %: '
                          'nothing'])

    def test_widgets_of_one_path(self):
        def window(follows) -> "QWidget":
            made = QWidget()
            made.setObjectName("probe")
            column = QVBoxLayout(made)
            for follow in follows:                  # each in a holder without a name: one path for both rows
                holder = QWidget()
                QVBoxLayout(holder).addWidget(Row(follow))
                column.addWidget(holder)
            column.addStretch(1)
            return made

        lines = self.lines(lambda: window((True, False)))
        self.assertTrue(any("QWidget > Row #1: the 2. of 2: it is" in line for line in lines), lines)
        self.assertFalse(any("the 1. of 2" in line and "Row #1" in line for line in lines), lines)
        self.assertEqual(self.lines(lambda: window((True, True))), [])

    def test_a_window_that_is_not_shown(self):
        with self.assertRaises(ValueError):
            layoutcheck.snapshot(QWidget())


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class DesktopTextScaleTest(Base):
    """``desktop_text_scale``: the text size through the desktop's configuration, as Settings changes it."""

    def test_it_writes_the_configuration_and_the_application_reads_it(self):
        target = Path(os.environ["XDG_CONFIG_HOME"]) / "boswas" / "compositor.toml"
        label = fluent.Label("Text", "subtitle")
        self.show(Probe(label))
        layoutcheck.desktop_text_scale(150)
        self.assertEqual(target.read_text(), "[accessibility]\ntext_scale = 150\n")
        self.assertEqual((fluent.theme().text_scale, label.font().pixelSize()), (150, 30), "open widgets follow")
        fluent.manager().reload()                                # whoever reads the desktop's look again finds it
        self.assertEqual(fluent.theme().text_scale, 150)
        layoutcheck.desktop_text_scale(100)
        self.assertEqual((target.read_text(), label.font().pixelSize()), ("[accessibility]\ntext_scale = 100\n", 20))

    def test_the_rest_of_the_configuration_stays(self):
        change = layoutcheck._with_text_scale
        self.assertEqual(change("", 200), "[accessibility]\ntext_scale = 200\n")
        self.assertEqual(change('[appearance]\nscheme = "light"\n', 125),
                         '[appearance]\nscheme = "light"\n[accessibility]\ntext_scale = 125\n')
        both = '[accessibility]  # what Settings wrote\nalways_show_scrollbars = true\ntext_scale=100\n\n' \
               '[appearance]\naccent = "iris"\n'
        self.assertEqual(change(both, 175), both.replace("text_scale=100", "text_scale = 175"))
        without = '[accessibility]\nalways_show_scrollbars = true\n[input]\ntext_scale = 3\n'
        self.assertEqual(change(without, 150), '[accessibility]\ntext_scale = 150\nalways_show_scrollbars = true\n'
                                               '[input]\ntext_scale = 3\n')
        target = Path(os.environ["XDG_CONFIG_HOME"]) / "boswas" / "compositor.toml"
        target.parent.mkdir()
        target.write_text('[appearance]\naccent = "iris"\n')
        layoutcheck.desktop_text_scale(125)
        self.assertEqual((fluent.theme().text_scale, fluent.theme().accent), (125, "iris"))

    def test_it_is_the_way_of_set_text_scale_from_the_reading_on(self):
        def lines(change) -> list[str]:
            return layoutcheck.follow(lambda: self.show(Probe(Row(False), fluent.Label("Text", "title"))),
                                      (100, 200, 150), sizes=((420, 400),), change=change)

        through_the_file, direct = lines(None), lines(testing.set_text_scale)
        self.assertEqual(through_the_file, direct)
        self.assertEqual(len(direct), 2)

    def test_nobodys_own_desktop_is_changed(self):
        home = Path.home() / ".config"
        for value in ("", "relative", str(home)):
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": value}):
                if not home.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()):
                    with self.assertRaises(ValueError):
                        layoutcheck.desktop_text_scale(150)
        self.assertEqual(fluent.theme().text_scale, 100)


def result_of(case: "unittest.TestCase") -> "unittest.TestResult":
    result = unittest.TestResult()
    case.run(result)
    return result


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class MixinTest(Base):
    """``FollowTests`` in a test case, as an application's ``test_fit.py`` has it."""

    def setUp(self) -> None:
        super().setUp()
        patience = mock.patch.object(layoutcheck, "_PATIENCE", 1)
        patience.start()
        self.addCleanup(patience.stop)

    def case(self, follows: bool, **attributes):
        class WindowCase(layoutcheck.FitTests, layoutcheck.FollowTests, testing.FluentTestCase):
            fit_sizes = ((420, 400), (640, 480))

            def fit_window(self):
                return self.show(Probe(Row(follows), fluent.Label("Under it")))

        for name, value in attributes.items():
            setattr(WindowCase, name, value)
        return WindowCase

    def names(self, case) -> list[str]:
        return unittest.defaultTestLoader.getTestCaseNames(case)

    def test_four_tests_beside_the_three_of_the_layout(self):
        names = self.names(self.case(True))
        self.assertEqual([name for name in names if "follows" in name],
                         ["test_open_window_follows_100_to_150_percent_text",
                          "test_open_window_follows_100_to_200_percent_text",
                          "test_open_window_follows_200_to_100_percent_text",
                          "test_open_window_follows_one_text_size_after_another"])
        self.assertEqual(len(names), 7)
        for name in names:
            result = result_of(self.case(True)(name))
            self.assertEqual((result.testsRun, result.failures, result.errors), (1, [], []), name)
        self.assertEqual(fluent.theme().text_scale, 100, "the text size is put back")

    def test_a_widget_that_keeps_its_height_fails_the_test_with_its_path_and_measures(self):
        result = result_of(self.case(False)("test_open_window_follows_100_to_200_percent_text"))
        self.assertEqual((len(result.failures), result.errors), (1, []))
        said = result.failures[0][1]
        testing.set_text_scale(200)
        taller = fluent.grown(40)
        testing.set_text_scale(100)
        self.assertIn("the open window does not follow a change of the text size from 100 to 200 %: what it is "
                      "after the change, and what a window built at 200 % is\n"
                      f"[100 to 200 % 420x400] follow: Probe > Row #1: it is 398 x 40 px, built at 200 %: 398 x "
                      f"{taller} px\n", said)
        self.assertEqual(said.count("[100 to 200 % 420x400]"), 2, "at the first of fit_sizes, and what moved with it")
        self.assertEqual(fluent.theme().text_scale, 100)
        down = result_of(self.case(False)("test_open_window_follows_200_to_100_percent_text"))
        self.assertIn(f"it is 398 x {taller} px, built at 100 %: 398 x 40 px", down.failures[0][1])
        steps = result_of(self.case(False)("test_open_window_follows_one_text_size_after_another"))
        self.assertIn("from 100 to 150 to 125 to 175 %", steps.failures[0][1])
        self.assertTrue(result_of(self.case(False)("test_layout_at_200_percent_text")).wasSuccessful(),
                        "what the layout tests cannot see: built at any size, the window holds")

    def test_known_data_sizes_states_and_the_person_are_the_test_cases(self):
        known = {"follow: Probe > Row #1": ((150, 175, 200, 100), "kept for the test"),
                 'follow: Probe > Label "Under it"': ((150, 175, 200, 100), "moves with the row")}
        left = self.case(False, follow_known=known)
        for name in self.names(left):
            self.assertTrue(result_of(left(name)).wasSuccessful(), name)
        stale = result_of(self.case(True, follow_known=known)("test_open_window_follows_100_to_150_percent_text"))
        self.assertIn("not found any more, take it out of the known differences", stale.failures[0][1])
        apart = self.case(False, follow_data={"Probe > Row #1": "kept for the test",
                                              'Probe > Label "Under it"': "moves with the row"})
        self.assertTrue(result_of(apart("test_open_window_follows_100_to_200_percent_text")).wasSuccessful())
        both = result_of(self.case(False, follow_sizes=((420, 400), (640, 480)))(
            "test_open_window_follows_100_to_200_percent_text"))
        self.assertIn("[100 to 200 % 640x480] follow: Probe > Row #1: it is 618 x 40 px", both.failures[0][1])
        visited = []
        states = self.case(True, follow_states=lambda self, window: {"one": lambda: visited.append(window)})
        self.assertTrue(result_of(states("test_open_window_follows_100_to_150_percent_text")).wasSuccessful())
        self.assertEqual(len(visited), 4, "each of the two windows: before the change, and to be looked at")
        self.assertIsNot(visited[0], visited[2])
        del visited[:]
        self.assertTrue(result_of(states("test_open_window_follows_100_to_200_percent_text")).wasSuccessful())
        self.assertEqual([visited.index(window) for window in visited], [0, 0, 2, 2, 0, 2],
                         "and both again when the application was styled once more")
        del visited[:]
        plain = self.case(True, follow_restyle=False,
                          follow_states=lambda self, window: {"one": lambda: visited.append(window)})
        self.assertTrue(result_of(plain("test_open_window_follows_100_to_200_percent_text")).wasSuccessful())
        self.assertEqual(len(visited), 4, "unless the test case says not to")

        def person(self, window):
            window.setWindowTitle("typed")
            return lambda: fluent.theme().text_scale        # stands for something that does not stay

        lost = result_of(self.case(True, follow_person=person)("test_open_window_follows_100_to_150_percent_text"))
        self.assertIn("what the person had done in the window did not stay: 100 before the change of the text "
                      "size, 150 after it", lost.failures[0][1])

    def test_the_change_is_the_desktops(self):
        changes = []

        def change(self, scale):
            changes.append((scale, (Path(os.environ["XDG_CONFIG_HOME"]) / "boswas" / "compositor.toml").exists()))
            layoutcheck.FollowTests.follow_change(self, scale)

        case = self.case(True, follow_change=change)
        self.assertTrue(result_of(case("test_open_window_follows_200_to_100_percent_text")).wasSuccessful())
        self.assertEqual(changes, [(200, False), (100, True)], "the configuration file, in the test's own directory")


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class GalleryFollowTest(Follow, Base):
    """The gallery through the mixin: pages with the widgets that keep a size or a font of the text size
    (``tests/test_text_size.py`` compares every page of it)."""

    fit_sizes = (layoutcheck.SMALLEST,) if support.PYSIDE else ()

    def fit_window(self):
        return self.show(gallery.GalleryWindow(states=True))

    def fit_states(self, window):
        nav = window.navigation
        return {key: (lambda key=key: nav.set_current(key)) for key in ("typography", "lists", "commands", "input")}

    def follow_person(self, window):
        field = window.findChild(QLineEdit)
        field.setText("typed before the text size changed")
        return lambda: (field.text(), window.navigation.current(), QRect(window.geometry()).size())


if __name__ == "__main__":
    unittest.main()
