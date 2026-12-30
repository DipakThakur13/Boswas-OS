"""The Files window on the smallest screen and at large text: nothing cut off, nothing out of reach.

A folder with files and folders in it, as a list with details and as large icons, at 1024 by 720 and at the
size the window starts with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the
open window follows a change of the text size (layoutcheck.FollowTests): it is then what a window opened at
that size is, the columns nobody gave a width included; what was selected and the width the person gave a
column stay, and no width is saved that the person did not choose.
"""

import os

from ui_support import FilesCase

from boswas_fluent import layoutcheck, testing  # noqa: E402

STAMP = 1794994200          # the time the files of the test were changed at: the same in every window

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, FilesCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        for name in ("Report 2026.odt", "notes.md", "Holiday.jpg"):
            os.utime(self.write(f"home/Documents/{name}", name), (STAMP, STAMP))
        os.utime(self.mkdir("home/Documents/Projects"), (STAMP, STAMP))
        return self.window()

    def fit_states(self, window):
        return {mode: (lambda mode=mode: window.set_view_mode(mode)) for mode in ("details", "icons-large")}

    def fit_settle(self, window):
        self.settle(window)

    def follow_person(self, window):
        window.set_view_mode("details")
        self.settle(window)
        view = window.tab().view
        view.select_paths([os.path.join(self.docs, "notes.md")])
        header = view.tree.header()
        header.resizeSection(1, 222)                # a width the person chose; the other columns have none
        testing.process(450)                        # it is saved a moment later
        saved = window.services.settings
        return lambda: ([entry.name for entry in view.selected_entries()], view.view_mode, header.sectionSize(1),
                        dict(saved.get("column_widths")) == {"name": header.sectionSize(0), "date": 222,
                                                             "type": header.sectionSize(2),
                                                             "size": header.sectionSize(3)})


class ColumnsTest(FilesCase):
    """The columns of the details view when the text size changes under the open window."""

    def widths(self, window) -> list[int]:
        header = window.tab().view.tree.header()
        return [header.sectionSize(section) for section in range(header.count())]

    def test_default_widths_follow_and_none_is_saved(self):
        window = self.window()
        normal = self.widths(window)
        testing.set_text_scale(200)
        self.settle(window)
        testing.process(450)                        # longer than the view waits before it saves widths
        self.assertEqual(self.widths(window), [2 * width for width in normal])
        self.assertEqual(self.widths(window), self.widths(self.window()), "as in a window opened at 200 %")
        self.assertEqual(window.services.settings.get("column_widths"), {},
                         "the change of the text size is not the person's choice of a width")
        testing.set_text_scale(100)
        self.settle(window)
        testing.process(450)
        self.assertEqual(self.widths(window), normal)
        self.assertEqual(window.services.settings.get("column_widths"), {})
