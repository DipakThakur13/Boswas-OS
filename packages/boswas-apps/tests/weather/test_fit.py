"""Weather's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The forecast of a place, Manage places and Settings, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window follows a change of the
text size (layoutcheck.FollowTests): every page is then what it is in a window started at that size, and the
place that was open, the hour and the day that were chosen and the hours that were scrolled to stay.
"""

import test_ui

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if test_ui.PYSIDE:
    from boswas_fluent import layoutcheck

    class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.WeatherCase):
        fit_sizes = (layoutcheck.SMALLEST, (1100, 720))
        fit_known = KNOWN

        def fit_window(self):
            self.save_places("berlin", "sydney", home="berlin")
            return self.open()

        def fit_states(self, window):
            return {key: (lambda key=key: window.navigation.set_current(key)) for key in window.navigation.keys()}

        def fit_settle(self, window):
            self.settle(window)

        def follow_person(self, window):
            window.navigation.set_current("place-1")
            self.settle(window)
            view = window.forecast_view
            view.hourly.set_cursor(14)                      # the strip scrolls to the hour
            view.daily.set_cursor(3)
            bar = view.hourly_area.horizontalScrollBar()
            self.assertGreater(bar.value(), 0)
            return lambda: (window.navigation.current(), view.hourly.cursor(), view.daily.cursor(),
                            round(bar.value() / view.hourly.CELL, 1))
