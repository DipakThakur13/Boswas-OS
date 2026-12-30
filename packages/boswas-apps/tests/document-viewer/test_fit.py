"""The Document Viewer window on the smallest screen and at large text: nothing cut off, nothing out of reach.

A document of twelve pages with an outline open, and the window without a document, at 1024 by 720 and at the
size the window starts with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). The page
itself is a picture of the document and is not what this looks at: it looks at the tabs, the toolbar, the side
pane and the status line around it. The side pane is looked at with its thumbnails and with its list of
highlights and notes: notes of other programs with long texts and long names, one made here that is not saved
(so the tab has its mark), a row selected, the buttons under the list. Without pypdf the list is the sentence
that says what to install, which has to fit as well.

And the open window follows a change of the text size (layoutcheck.FollowTests), with a document and without
one: the bar's buttons and boxes, the groups it has room for, the side pane's width and its thumbnails are
after the change what they are in a window opened at the new size; the page a person was on, the zoom and
the note that was chosen stay.
"""

import pdfgen
import test_ui
from pdfgen import make_pdf

LONG = ("A note that goes on for a good while, because people write what they think into the margin and do "
        "not count the words while they do it")
NOTES = [
    (0, f"/Subtype /Highlight /Rect [72 600 300 612] /QuadPoints [72 612 300 612 72 600 300 600] /C [0 1 0] "
        f"/Contents ({LONG}) /T (Bartholomew Featherstonehaugh-Cholmondeley) /M (D:20261201093000Z)"),
    (0, "/Subtype /Text /Rect [400 700 420 720] /Contents (Short) /T (Carol) /M (D:20261115120000Z)"),
    (1, f"/Subtype /FreeText /Rect [100 100 300 140] /Contents ({LONG}) /DA (/Helv 12 Tf 0 g)"),
    (2, "/Subtype /Underline /Rect [72 600 300 612] /QuadPoints [72 612 300 612 72 600 300 600] /C [1 0 0]"),
]

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if pdfgen.PYSIDE:
    from boswas_fluent import layoutcheck, testing

    class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.WindowCase):
        fit_sizes = (layoutcheck.SMALLEST, (1180, 800))
        fit_known = KNOWN

        def fit_window(self):
            path = self.tmp / "Annual report with notes.pdf"
            if not path.exists():           # (written once: a window that is open sees its file change)
                make_pdf(path, 12, outline=test_ui.OUTLINE, annotations=NOTES)
            window = self.window(path)
            tab = window.current_tab()
            self.assertTrue(testing.wait_until(lambda: not tab.notes_reading, 30))
            if tab.notes is not None:
                tab.view._select_range(0, 19, 30)
                window.highlight_action.trigger()
            return window

        def fit_states(self, window):
            sidebar = window.current_tab().sidebar

            def notes() -> None:
                sidebar.show_tab("notes")
                if sidebar.notes_model.rowCount():
                    sidebar.notes.setCurrentIndex(sidebar.notes_model.index(0))

            return {"pages": lambda: sidebar.show_tab("thumbnails"), "notes": notes}

        def fit_settle(self, window):
            testing.process(20)

        def follow_person(self, window):
            """What a person has done when the text size changes: zoomed in, gone to page 5, chosen a note."""
            tab = window.current_tab()
            tab.view.set_zoom(1.5)
            tab.view.go_to_page(4)
            testing.process(20)
            sidebar = tab.sidebar
            sidebar.show_tab("notes")
            if sidebar.notes_model.rowCount() > 1:
                sidebar.notes.setCurrentIndex(sidebar.notes_model.index(1))
            return lambda: (window.current_tab() is tab, tab.sidebar is sidebar, tab.view.current_page(),
                            round(tab.view.zoom, 3), sidebar.notes.currentIndex().row(), tab.is_changed())

        def test_a_side_pane_the_person_made_wider_keeps_its_width(self):
            # After a change of the text size the side pane is as wide as in a window opened then (as it starts,
            # or as its row of tabs needs): unless the person has moved the handle.
            window = self.fit_window()
            tab = window.current_tab()
            starts = tab.sidebar.width()
            layoutcheck.desktop_text_scale(200)
            self.addCleanup(testing.set_text_scale, 100)
            testing.process(20)
            self.assertGreater(tab.sidebar.width(), starts + 100, "its row of tabs needs more")
            layoutcheck.desktop_text_scale(100)
            testing.process(20)
            self.assertEqual(tab.sidebar.width(), starts)
            tab.splitter.setSizes([starts + 90, tab.view.width() - 90])
            tab.splitter.splitterMoved.emit(starts + 90, 1)          # what the handle says when it is dragged
            layoutcheck.desktop_text_scale(125)
            testing.process(20)
            layoutcheck.desktop_text_scale(100)
            testing.process(20)
            self.assertEqual(tab.sidebar.width(), starts + 90)

    class EmptyFitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.WindowCase):
        fit_sizes = (layoutcheck.SMALLEST,)
        fit_known = KNOWN

        def fit_window(self):
            return self.window()

        def fit_settle(self, window):
            testing.process(20)
