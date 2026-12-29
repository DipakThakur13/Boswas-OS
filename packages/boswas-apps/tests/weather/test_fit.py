"""Weather's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The forecast of a place, Manage places and Settings, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

import test_ui

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if test_ui.PYSIDE:
    from boswas_fluent import layoutcheck

    class FitTest(layoutcheck.FitTests, test_ui.WeatherCase):
        fit_sizes = (layoutcheck.SMALLEST, (1100, 720))
        fit_known = KNOWN

        def fit_window(self):
            self.save_places("berlin", "sydney", home="berlin")
            return self.open()

        def fit_states(self, window):
            return {key: (lambda key=key: window.navigation.set_current(key)) for key in window.navigation.keys()}

        def fit_settle(self, window):
            self.settle(window)
