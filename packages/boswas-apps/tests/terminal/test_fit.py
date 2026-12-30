"""The Terminal window on the smallest screen and at large text: nothing cut off, nothing out of reach.

One tab with three panes, and the settings, at 1024 by 720 and at the size the window starts with, at 100, 150
and 200 % text, dark and light (boswas_fluent.layoutcheck). The text of a terminal is a grid the terminal
draws itself and is not what this looks at: it looks at the tabs, the buttons and the settings around it.
And the open window follows a change of the text size (layoutcheck.FollowTests): the tabs, the panes and the
settings are then what they are in a window opened at that size, and the panes keep their grids, what was
typed into them and the place their output was scrolled to.
"""

from boswas_fluent import layoutcheck, testing
from test_panes import PaneCase

from boswas_apps.terminal import cli

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, PaneCase):
    fit_sizes = (layoutcheck.SMALLEST, (960, 600))
    fit_known = KNOWN

    def fit_window(self):
        return self.three(cli.Request(new_window=True))[0]       # a window of its own, the second time too

    def fit_states(self, window):
        return {"panes": lambda: window.select_tab(0), "settings": lambda: window.trigger("Ctrl+,")}

    def fit_settle(self, window):
        testing.process(20)

    def follow_person(self, window):
        window.select_tab(0)
        tab, pane = window.current_tab(), window.current_pane()
        self.play(window, "".join(f"line {number}\r\n" for number in range(80)))
        testing.type_text(pane.view, "make")
        pane.view.scroll_lines(-12)                         # back into what scrolled away
        return lambda: (window.strip.current(), window.current_pane() is pane, len(tab.panes()),
                        [each.view.grid_size() for each in tab.panes()], bytes(pane.session.written),
                        pane.view.scroll_offset())
