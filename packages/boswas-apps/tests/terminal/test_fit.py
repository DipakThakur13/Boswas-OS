"""The Terminal window on the smallest screen and at large text: nothing cut off, nothing out of reach.

One tab with three panes, and the settings, at 1024 by 720 and at the size the window starts with, at 100, 150
and 200 % text, dark and light (boswas_fluent.layoutcheck). The text of a terminal is a grid the terminal
draws itself and is not what this looks at: it looks at the tabs, the buttons and the settings around it.
"""

from boswas_fluent import layoutcheck, testing
from test_panes import PaneCase

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, PaneCase):
    fit_sizes = (layoutcheck.SMALLEST, (960, 600))
    fit_known = KNOWN

    def fit_window(self):
        return self.three()[0]

    def fit_states(self, window):
        return {"panes": lambda: window.select_tab(0), "settings": lambda: window.trigger("Ctrl+,")}

    def fit_settle(self, window):
        testing.process(20)
