"""Archive Manager's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The window without an archive and with one open, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

import support
import test_ui

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if support.PYSIDE:
    from boswas_fluent import layoutcheck

    class FitTest(layoutcheck.FitTests, test_ui.WindowCase):
        fit_sizes = (layoutcheck.SMALLEST, (1240, 740))
        fit_known = KNOWN

        def fit_window(self):
            return self.window(self.sample())

    class EmptyFitTest(layoutcheck.FitTests, test_ui.WindowCase):
        fit_sizes = (layoutcheck.SMALLEST, (1240, 740))
        fit_known = KNOWN

        def fit_window(self):
            return self.window()
