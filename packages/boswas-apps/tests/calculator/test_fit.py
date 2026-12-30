"""Calculator's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The three calculators, the date calculation and a converter, at 1024 by 720 and at the size the window starts
with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window follows a
change of the text size (layoutcheck.FollowTests): at the size it starts with, where History is a sheet over the
keypad and is open when the change comes, and at 1024 by 720; what was calculated stays on the display.
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}. A * stands for any text.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.CalculatorTestCase):
    fit_sizes = (layoutcheck.SMALLEST, (360, 600))
    fit_known = KNOWN

    def setUp(self):
        super().setUp()
        self.first = self.window

    def fit_window(self):
        if self.window is self.first:
            self.window.close()               # the one of setUp was built before the text size was set
        self.window = self.open()             # (a follow test asks for two, and both stay open)
        return self.window

    def fit_states(self, window):
        return {key: (lambda key=key: window.set_page(key))
                for key in ("standard", "scientific", "programmer", "date", "length")}

    follow_sizes = ((360, 600), layoutcheck.SMALLEST)

    def follow_states(self, window):
        def history():
            window.set_page("standard")
            if not window.is_wide() and not window.calc_page.sheet_visible():
                window.toggle_history()                  # the sheet with the history, over the keypad

        states = {key: (lambda show=show: (window.calc_page.hide_sheet(), show()))
                  for key, show in self.fit_states(window).items()}
        return {**states, "history": history}

    def follow_person(self, window):
        window.calc_page.hide_sheet()
        self.click_keys("2 + 3 = 4 * 5")
        window.toggle_history()
        sheet = window.calc_page.sheet
        return lambda: (window.page, self.display, self.expression, sheet.isVisible(),
                        [row.texts() for row in sheet.history_list.rows])
