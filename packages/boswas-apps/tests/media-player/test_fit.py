"""Media Player's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every page of the navigation with a small library, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}. A * stands for any text.
KNOWN: dict = {
    'painted: MainWindow > QWidget "fluentNavigationContent" > TileView "Videos"':
        ((150, 200),
         'the tiles of the video library paint the length of a video into a badge of a fixed 16 px, lower than'
         ' caption text at 150 % and more'),
    'painted: MainWindow > NowPlayingBar "Now playing" > ElidedLabel "Nothing is playing"':
        ((200,),
         'the bar at the bottom has a fixed height (116 px) that leaves the title 28 px, less than the 34 px '
         'of 200 % text'),
}


class FitTest(layoutcheck.FitTests, test_ui.WindowCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        self.library()
        return self.open()

    def fit_states(self, window):
        return {key: (lambda key=key: window.navigation.set_current(key)) for key in window.navigation.keys()}

    def fit_settle(self, window):
        self.settle()
