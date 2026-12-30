"""Clock's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every page of the navigation, with an alarm, a timer and two world clocks, at 1024 by 720 and at the size the
window starts with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window
follows a change of the text size: after it, every page is what it is in a window started at that size, and
what the person had set on the Focus page is still there (layoutcheck.FollowTests).
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

from boswas_apps.clock import model  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}. A * stands for any text.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.ClockCase):
    fit_sizes = (layoutcheck.SMALLEST, (1000, 680))
    fit_known = KNOWN

    def fit_window(self):
        doc = model.empty_doc()
        doc["alarms"].append(model.make_alarm(7, 30, days=(0, 1), now_wall=self.clock.wall - 10))
        model.world_add(doc, "Asia/Tokyo", "Tokyo")
        return self.open(doc=doc)

    def fit_states(self, window):
        return {key: (lambda key=key: window.navigation.set_current(key)) for key in window.navigation.keys()}

    def follow_person(self, window):
        page = self.page(window, "focus")
        page.minutes.setValue(50)
        page.skip.setChecked(True)
        return lambda: (window.navigation.current(), window.navigation.page("focus") is page,
                        page.minutes.int_value(), page.skip.isChecked())
