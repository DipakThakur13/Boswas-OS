"""Snipping Tool's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The window with a picture open, and its settings, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window follows a change of the
text size (layoutcheck.FollowTests): it is then what a window opened at that size is, with the tool that was
chosen and the picture at the zoom it was looked at.
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.SnipCase):
    fit_sizes = (layoutcheck.SMALLEST, (1100, 720))
    fit_known = KNOWN

    def fit_window(self):
        return self.open(str(self.picture))

    def follow_person(self, window):
        window.set_tool("highlighter")
        window.canvas.set_zoom(2.0)
        return lambda: (window.tool, window.canvas.tool, window.canvas.zoom(), window.image is not None)


class SettingsFitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.SnipCase):
    fit_sizes = (layoutcheck.SMALLEST, (1100, 720))
    fit_known = KNOWN

    def fit_window(self):
        window = self.open()
        window.show_settings()
        return window
