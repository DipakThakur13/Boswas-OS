"""The Photos window on the smallest screen and at large text: nothing cut off, nothing out of reach.

Gallery, Folders and Settings with a few pictures, and the viewer with one, at 1024 by 720 and at the size the
window starts with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {
    'minimum: PhotosWindow':
        ((200,),
         "at 200 % the layout of the window needs 1092 px of width, 68 more than the smallest screen: the commands "
         "of the viewer's top bar stand in one row that does not fold"),
}
VIEWER_KNOWN: dict = {
    **KNOWN,
    'outside: PhotosWindow > Button "Edit"':
        ((200,),
         "the viewer's top bar has a fixed height: at 200 % its buttons are 12 px higher than it and cut at the "
         "bottom"),
    'text: PhotosWindow > ElidedLabel "beach.jpg"':
        ((200,),
         "the file name in the viewer's top bar of a fixed height: 32 px for a line that is 36 px high at 200 %"),
}


class FitTest(layoutcheck.FitTests, test_ui.PhotosCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        for name in ("beach.jpg", "city.png", "2025/garden.jpg"):
            self.add(name)
        return self.window()

    def fit_states(self, window):
        return {key: (lambda key=key: window.show_page(key)) for key in ("gallery", "folders", "settings")}


class ViewerFitTest(layoutcheck.FitTests, test_ui.PhotosCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = VIEWER_KNOWN

    def fit_window(self):
        self.add("city.png")
        return self.viewer(self.add("beach.jpg"))
