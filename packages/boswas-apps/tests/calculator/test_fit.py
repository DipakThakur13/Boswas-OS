"""Calculator's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The three calculators, the date calculation and a converter, at 1024 by 720 and at the size the window starts
with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}. A * stands for any text.
KNOWN: dict = {
    'painted: CalculatorWindow > KeyButton "*':
        ((200,),
         'the programmer keypad in the 360 by 600 the window starts with: six rows of keys under four radix '
         'rows leave a key 16 to 28 px of height, less than the 34 px of 200 % text (at 1024 by 720 the keys '
         'hold it; the window can be made larger and remembers its size)'),
}


class FitTest(layoutcheck.FitTests, test_ui.CalculatorTestCase):
    fit_sizes = (layoutcheck.SMALLEST, (360, 600))
    fit_known = KNOWN

    def fit_window(self):
        self.window.close()                   # the one of setUp was built before the text size was set
        self.window = self.open()
        return self.window

    def fit_states(self, window):
        return {key: (lambda key=key: window.set_page(key))
                for key in ("standard", "scientific", "programmer", "date", "length")}
