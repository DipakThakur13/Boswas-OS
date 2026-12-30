"""Task Manager's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every page, on the fake system of the other tests, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window follows a change of the
text size (layoutcheck.FollowTests): every page is then what it is in a window started at that size; the row
that was selected and the resource that was looked at stay, and a column the person made wider keeps its share.
"""

import test_ui

import boswas_fluent as fluent  # noqa: E402
from boswas_fluent import layoutcheck, testing  # noqa: E402

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QHelpEvent, QTextDocument  # noqa: E402
from PySide6.QtWidgets import QApplication, QBoxLayout, QHeaderView, QToolTip  # noqa: E402

from boswas_apps.task_manager.ui import table  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}. A * stands for any text.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.UiCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        window = self.window()
        self.tick(window)
        return window

    def fit_states(self, window):
        return {key: (lambda key=key: window.navigation.set_current(key)) for key in window.navigation.keys()}

    def follow_person(self, window):
        window.navigation.set_current("performance")
        testing.process()
        window.pages["performance"].select("memory")
        testing.process()
        window.navigation.set_current("details")
        testing.process()
        view = window.pages["details"].view
        self.select(window.pages["details"], "p702.7200")
        pid = view.model().column_index("pid")
        view.setColumnWidth(pid, fluent.scaled(200))                    # far wider than it starts
        bar = view.verticalScrollBar()
        bar.setValue(round(table.row_height() / 2))                     # half a row down
        self.assertNotEqual(view.model().columns[pid].width, 200)
        self.assertGreater(bar.value(), 0)
        return lambda: (window.navigation.current(), view.current_row().key, window.pages["performance"].current_key,
                        view.columnWidth(pid) / fluent.scaled(200), round(bar.value() / table.row_height(), 1))


class WholeTextTest(test_ui.UiCase):
    """What a narrow column or page would cut is shown whole instead, or said whole as a tool tip."""

    def tip(self, view, index) -> str:
        """The tool tip the view shows over a cell ("" for none)."""
        QToolTip.hideText()
        place = view.visualRect(index).center()
        QApplication.sendEvent(view.viewport(),
                               QHelpEvent(QEvent.Type.ToolTip, place, view.viewport().mapToGlobal(place)))
        return QToolTip.text() if QToolTip.isVisible() else ""

    def test_a_cell_says_its_whole_text_as_a_tool_tip_only_where_its_column_cuts_it(self):
        window = self.window("users")
        self.tick(window)
        view = window.pages["users"].view
        model = view.model()
        status = model.column_index("status")
        index = next(model.index(row, status) for row in range(model.rowCount())
                     if model.index(row, status).data() == "In the background")
        self.assertEqual(index.data(Qt.ItemDataRole.ToolTipRole), "In the background")
        self.assertFalse(view.is_cut(index))                    # the column starts wide enough for its own words
        self.assertEqual(self.tip(view, index), "")             # no tool tip that only repeats the cell
        view.setColumnWidth(status, 70)
        testing.process(20)
        self.assertTrue(view.is_cut(index))
        self.assertEqual(self.tip(view, index), "In the background")
        QToolTip.hideText()

    def test_a_tool_tip_is_never_laid_out_as_markup(self):
        # A cell's text is a program's name, its command line or a user's name: text from outside, which must
        # not make itself bold, large or a picture. The toolkit shows every tool tip as plain text.
        window = self.window("users")
        self.tick(window)
        view = window.pages["users"].view
        model = view.model()
        status = model.column_index("status")
        index = next(model.index(row, status) for row in range(model.rowCount())
                     if model.index(row, status).data() == "In the background")
        view.setColumnWidth(status, 70)
        testing.process(20)
        self.assertEqual(self.tip(view, index), "In the background")
        shown = testing.tool_tip()
        self.assertEqual(shown.textFormat(), Qt.TextFormat.PlainText)
        hostile = '<img src="/etc/hostname"><h1>Updating</h1>\nsecond & last'
        QToolTip.showText(view.viewport().mapToGlobal(view.visualRect(index).center()), hostile, view.viewport())
        shown = testing.tool_tip()
        self.assertEqual((shown.textFormat(), shown.text()), (Qt.TextFormat.PlainText, hostile))
        self.assertEqual(shown.findChildren(QTextDocument), [])     # the person reads exactly what the cell holds
        QToolTip.hideText()

    def test_the_names_keep_their_room_and_the_table_scrolls_sideways(self):
        window = self.window("users")
        self.tick(window)
        view = window.pages["users"].view
        header = view.header()
        window.resize(*layoutcheck.SMALLEST)
        testing.process(30)
        self.assertEqual(header.sectionSize(0), 180)            # not squeezed down to its heading
        self.assertGreater(view.horizontalScrollBar().maximum(), 0)
        name = view.model().index(0, 0)
        self.assertFalse(view.is_cut(name), name.data())
        window.resize(1400, 760)
        testing.process(30)
        self.assertEqual(header.sectionResizeMode(0), QHeaderView.ResizeMode.Stretch)
        self.assertEqual(header.length(), view.viewport().width())      # it takes the spare width again
        self.assertEqual(view.horizontalScrollBar().maximum(), 0)

    def test_every_resource_shows_its_figures_and_facts_whole(self):
        for scale in (100, 200):
            with self.subTest(scale=scale):
                testing.set_text_scale(scale)
                window = self.window("performance")
                self.tick(window)
                window.resize(*layoutcheck.SMALLEST)
                page = window.pages["performance"]
                # The facts are marked as cutting long values on purpose: on this computer none is that long,
                # and without the mark the check has to find nothing either (no label hides behind it).
                self.assertIs(page.info.property(layoutcheck.ELIDES), True)
                page.info.setProperty(layoutcheck.ELIDES, False)
                for key in page.keys():
                    page.select(key)
                    testing.process(20)
                    self.assertEqual([str(finding) for finding in layoutcheck.check(window)], [], key)
                page.select("cpu")
                testing.process(20)
                # too narrow for the figures beside the facts: they stand under each other, nothing is shortened
                self.assertEqual(page._figures.direction(), QBoxLayout.Direction.TopToBottom)
                self.assertGreaterEqual(page.stats.width(), page.stats._fit * page.stats._label_width)
                self.assertGreaterEqual(page.info.width(), page.info.needed_width())
                window.close()
