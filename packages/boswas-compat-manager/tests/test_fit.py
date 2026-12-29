"""The Compatibility Manager on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every page of the window on the FakeBackend, at 1024 by 720 and at the size the window starts with, at 100,
150 and 200 % text, dark and light (boswas_fluent.layoutcheck).

Run: QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests
"""

from __future__ import annotations

import gc

import test_ui

# What the check finds and is left for now: {finding: (text sizes, why)}.
CONTENT = 'MainWindow > QWidget "fluentNavigationContent" > '
COUNTERS = ("the four counters of the Dashboard (a number over a word) are buttons of a fixed height: 50 px for two "
            "lines that are 68 px high at 200 %")
OPTIONS = ("Install, the options for applications that are not in the catalog: the group box is given the height of "
           "its form with the hint on one line; at 200 % the hint wraps onto two, and the rows are 3 to 37 px short")
BOXES = ("the same group box: its two text boxes keep the height the style sheet gives them at 200 % (text boxes "
         "grow with the text size), so in the rows that are too low they lie 15 px over each other and over the hint")
KNOWN: dict = {
    **{f'text: {CONTENT}Button "{name}"': ((200,), COUNTERS)
       for name in ("Installed", "Need attention", "Running", "Updates")},
    **{f'text: {CONTENT}Label "{name}"': ((200,), OPTIONS)
       for name in ("Application ID", "Display name", "Lower-case letters, digits and dashes, in parts…")},
    **{f"overlap: {CONTENT}QLineEdit #{number}": ((200,), BOXES) for number in (1, 2)},
}

if test_ui.PYSIDE:
    from boswas_fluent import layoutcheck

    class FitTest(layoutcheck.FitTests, test_ui.UiTestCase):
        fit_sizes = (layoutcheck.SMALLEST, (1240, 760))
        fit_known = KNOWN

        def tearDown(self):
            super().tearDown()
            self.windows.clear()
            gc.collect()                 # the windows go while the application lives (see FluentTestCase.tearDown)

        def fit_window(self):
            window = self.window()
            window.show()
            return window

        def fit_states(self, window):
            return {key: (lambda key=key: window.show_page(key)) for key in window.navigation.keys()}

        def fit_settle(self, window):
            self.settle(window)
