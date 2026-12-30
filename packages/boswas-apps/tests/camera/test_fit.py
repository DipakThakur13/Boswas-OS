"""Camera's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The viewfinder on the fake camera and the settings page, at 1024 by 720 and at the size the window starts
with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window follows a
change of the text size (layoutcheck.FollowTests): both are then what they are in a window opened at that size,
in the mode and with the timer that were chosen.
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.CameraCase):
    fit_sizes = (layoutcheck.SMALLEST, (1040, 680))
    fit_known = KNOWN

    def fit_window(self):
        return self.open()

    def fit_states(self, window):
        return {"camera": window.show_camera, "settings": window.show_settings}

    def fit_settle(self, window):
        self.settle()

    def follow_person(self, window):
        window.show_camera()
        window.set_mode("video")
        window.timer_box.setCurrentIndex(2)
        self.settle()
        return lambda: (window.mode, window.timer_box.currentText())
