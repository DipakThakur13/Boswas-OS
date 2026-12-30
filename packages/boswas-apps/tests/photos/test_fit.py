"""The Photos window on the smallest screen and at large text: nothing cut off, nothing out of reach.

Gallery, Folders and Settings with a few pictures, the viewer with one and the editor with its four tools, at
1024 by 720 and at the size the window starts with, at 100, 150 and 200 % text, dark and light
(boswas_fluent.layoutcheck). And the open window follows a change of the text size (layoutcheck.FollowTests):
each of them is then what it is in a window opened at that size; a search that was typed in the gallery stays,
and so do the tool and the adjustment that were chosen in the editor.
"""

import test_ui

from boswas_fluent import layoutcheck, testing  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}
VIEWER_KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.PhotosCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        for name in ("beach.jpg", "city.png", "2025/garden.jpg"):
            self.add(name)
        return self.window()

    def fit_states(self, window):
        return {key: (lambda key=key: window.show_page(key)) for key in ("gallery", "folders", "settings")}

    def follow_person(self, window):
        window.show_page("gallery")
        page = window.gallery_page
        testing.type_text(page.search, "bea")
        self.wait(lambda: True)
        return lambda: (window.gallery_page is page, page.search.text(), page.isVisible())


class ViewerFitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.PhotosCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = VIEWER_KNOWN

    def fit_window(self):
        self.add("city.png")
        return self.viewer(self.add("beach.jpg"))

    # (From 100 to 150 % the gallery's window above is changed; here 100 to 200 %, 200 to 100 %, and one size
    # after another, which goes through 150 %: the suite is long enough.)
    test_open_window_follows_100_to_150_percent_text = None


class EditorFitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.PhotosCase):
    """The editor: its bar (which folds into two rows where one is too wide) and the pages of its panel."""

    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))

    def fit_window(self):
        window = self.viewer(self.add("beach.jpg"))
        window.edit_current()
        editor = window.editor
        self.wait(lambda: editor.canvas.preview() is not None and editor.preview_idle())
        return window

    def fit_states(self, window):
        def show(key):
            window.editor.tabs.set_current(key)
            window.editor.set_mode(key)
        return {key: (lambda key=key: show(key)) for key in ("crop", "adjust", "filter", "markup")}

    def follow_person(self, window):
        editor = window.editor
        editor.tabs.set_current("adjust")
        editor.set_mode("adjust")
        editor.sliders["brightness"].set_value(0.3)
        return lambda: (window.editor is editor, editor.mode(), editor.tabs.current(),
                        editor.sliders["brightness"].value(), editor.isVisible())

    test_open_window_follows_100_to_150_percent_text = None         # as for the viewer
