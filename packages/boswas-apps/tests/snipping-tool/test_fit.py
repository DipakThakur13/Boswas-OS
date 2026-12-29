"""Snipping Tool's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The window with a picture open, and its settings, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, test_ui.SnipCase):
    fit_sizes = (layoutcheck.SMALLEST, (1100, 720))
    fit_known = KNOWN

    def fit_window(self):
        return self.open(str(self.picture))


class SettingsFitTest(layoutcheck.FitTests, test_ui.SnipCase):
    fit_sizes = (layoutcheck.SMALLEST, (1100, 720))
    fit_known = KNOWN

    def fit_window(self):
        window = self.open()
        window.show_settings()
        return window
