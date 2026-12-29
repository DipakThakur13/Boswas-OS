"""The Files window on the smallest screen and at large text: nothing cut off, nothing out of reach.

A folder with files and folders in it, as a list with details and as large icons, at 1024 by 720 and at the
size the window starts with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

from ui_support import FilesCase

from boswas_fluent import layoutcheck  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, FilesCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        for name in ("Report 2026.odt", "notes.md", "Holiday.jpg"):
            self.write(f"home/Documents/{name}", name)
        self.mkdir("home/Documents/Projects")
        return self.window()

    def fit_states(self, window):
        return {mode: (lambda mode=mode: window.set_view_mode(mode)) for mode in ("details", "icons-large")}

    def fit_settle(self, window):
        self.settle(window)
