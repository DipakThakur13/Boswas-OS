"""Media Player's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every page of the navigation with a small library, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window follows a change of the
text size (layoutcheck.FollowTests): the pages with the songs, the videos, the queue and the settings and the bar
under them are then what they are in a window started at that size (Home and Playlists are left out: without
anything played they show the same empty page as the queue); the search that was typed, the songs it found and
the one that was selected stay.
"""

import test_ui

from boswas_fluent import layoutcheck, testing  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}. A * stands for any text.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.WindowCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        self.library()
        return self.open()

    def fit_states(self, window):
        return {key: (lambda key=key: window.navigation.set_current(key)) for key in window.navigation.keys()}

    def fit_settle(self, window):
        self.settle()

    # Left out of the comparison of two windows, with the reason (see layoutcheck.follow).
    follow_data = {
        'MainWindow > QWidget "fluentNavigationContent" > TrackTable "Songs"':
            "the titles take the width the other columns leave, and where they leave none (150 % text and more "
            "at 1024 px) Qt keeps the width the column had last: that follows the sizes the window went through, "
            "not the text size. TrackColumnsTest holds the other columns to what a window opened now has",
    }

    def follow_states(self, window):
        return {key: show for key, show in self.fit_states(window).items() if key not in ("home", "playlists")}

    def follow_person(self, window):
        window.navigation.set_current("music")
        page = window.music_page
        testing.type_text(page.search, "blue")
        self.settle()
        page.table.selectRow(1)
        return lambda: (window.navigation.current(), page.search.text(),
                        [song.title for song in page.table.songs.songs],
                        [song.title for song in page.table.selected_songs()])


class TrackColumnsTest(test_ui.WindowCase):
    """The columns of the list of songs when the text size changes under the open window."""

    def widths(self, window) -> dict[str, int]:
        table = window.music_page.table
        header = table.horizontalHeader()
        return {name: header.sectionSize(section) for section, name in enumerate(table._columns) if name != "Title"}

    def test_the_columns_follow_and_a_width_the_person_gave_keeps_its_share(self):
        self.library()
        window = self.open()
        window.navigation.set_current("music")
        self.settle()
        normal = self.widths(window)
        self.assertEqual(normal, {"Artist": 180, "Album": 200, "Year": 64, "Genre": 120, "Length": 72})
        testing.set_text_scale(200)
        self.settle()
        self.assertEqual(self.widths(window), {name: 2 * width for name, width in normal.items()})
        table = window.music_page.table
        table.setColumnWidth(table._columns.index("Album"), 500)        # the person makes it wider: 250 px of 100 %
        testing.set_text_scale(150)
        self.settle()
        self.assertEqual(self.widths(window), {"Artist": 270, "Album": 375, "Year": 96, "Genre": 180, "Length": 108})
        testing.set_text_scale(100)
        self.settle()
        self.assertEqual(self.widths(window), {**normal, "Album": 250})
