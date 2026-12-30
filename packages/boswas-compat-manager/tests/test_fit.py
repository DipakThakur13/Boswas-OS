"""The Compatibility Manager on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every page of the window on the FakeBackend, at 1024 by 720 and at the size the window starts with, at 100,
150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window follows a change of the
text size (layoutcheck.FollowTests): every page is then what it is in a window started at that size, and the
page that was open and what was typed into the search of the library stay.

Run: QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests
"""

from __future__ import annotations


import test_ui

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if test_ui.PYSIDE:
    from boswas_fluent import layoutcheck, testing

    class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.UiTestCase):
        fit_sizes = (layoutcheck.SMALLEST, (1240, 760))
        fit_known = KNOWN

        def fit_window(self):
            window = self.window()
            window.show()
            return window

        def fit_states(self, window):
            return {key: (lambda key=key: window.show_page(key)) for key in window.navigation.keys()}

        def fit_settle(self, window):
            self.settle(window)

        def follow_person(self, window):
            window.show_page("applications")
            library = window.library
            library.search.setText("a")
            # With text in it the box shows its clear button and asks for more room, which Qt does not tell
            # the layout (a restyle does): told here, so that both windows are laid out for the text.
            library.search.updateGeometry()
            library.table.selectRow(0)
            self.assertIsNotNone(library.selected_id())
            return lambda: (window.navigation.current(), window.library is library, library.search.text(),
                            library.table.model().rowCount(), library.selected_id())

        def follow_change(self, scale):
            # The cases of this suite have no configuration of their own to write the text size into (they
            # are plain TestCases): the theme manager is given it directly, which is the same from there on.
            testing.set_text_scale(scale)
