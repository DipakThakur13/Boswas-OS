"""Every page of Control Center on the smallest screen and at large text: nothing cut off, nothing out of reach.

Each category and each page the window can show on the fake system (cc_fixtures) is looked at with the layout
check of the toolkit (boswas_fluent.layoutcheck): text that does not fit its label, button or choice, text a
widget paints itself that is cut, widgets that overlap, controls and labels outside the visible part of the
window, and a window that cannot be as small as the smallest screen. The conditions: Accessibility > Text size
at 100, 150 and 200 %; the window at 1024 by 720 (what the desktop leaves at least, docs/experience) and at
the 1100 by 720 it starts with, in the dark scheme; in the light scheme at 1024 by 720. A window is built for
each text size and scheme, after both are set, as the program starts with them.

And the open window follows a change of the text size (FollowTest; layoutcheck.follow): Control Center is the
window a person has open while Accessibility > Text size is changed. Every page is built at one text size,
the size is changed, and every page is then what it is in a window started at the new size: from 100 to 200 %
and from 200 to 100 % every page, from 100 to 150 % and through several sizes the pages of FOLLOW_SOME (each
change styles every widget of the window again, which takes seconds with every page built). What a person
has typed on a page stays, and the pages are the same ones: none is built again to follow.

Run: QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests
"""

from __future__ import annotations

import unittest
from datetime import datetime
from unittest import mock

import test_pages_ui as pages

SMALLEST, DEFAULT = (1024, 720), (1100, 720)

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

# What the open window does not follow and is left for now: {"follow: path": (text sizes after the change, why)}.
FOLLOW_KNOWN: dict = {}
# What two windows do not show alike for another reason than the text size, and what is inside it: {path: why}.
FOLLOW_DATA = {
    '*HomeCard "Storage" > Label "System: *"': "the room on the disk the tests run on, which they fill",
    '*StoragePage "Storage" > Card "System (/)" > Label "* used of *"': "the room on the disk the tests run on",
}
# The pages for the changes that are not made with every page: one of each kind of content.
FOLLOW_SOME = ("home", "about", "text-size", "themes", "updates", "proxy", "keyboard", "security", "default-apps",
               "android", "storage", "date-time")

if pages.PYSIDE:
    from boswas_fluent import layoutcheck, testing

    from PySide6.QtWidgets import QComboBox, QHBoxLayout, QWidget

    from boswas_control_center import catalog
    from boswas_control_center.ui import security
    from boswas_control_center.ui.common import ChoiceBox
    from boswas_control_center.ui.settings import connectivity, system


class FitTest(pages.PageCase):
    def look(self, scale: int, scheme: str, sizes, known, last: bool) -> list[str]:
        testing.set_scheme(scheme)
        window = self.window()
        window.show()
        self.settle(window)
        states = {key: (lambda key=key: window.show_page(key)) for key in catalog.PAGE_KEYS
                  if window.page_visible(key)}
        self.assertGreater(len(states), 60, "most pages have something to show on the fake system")
        lines = layoutcheck.survey(window, scale, known, sizes=sizes, schemes=(scheme,), states=states,
                                   settle=lambda: self.settle(window), last=last)
        # Gone before the next one is built: a change of the scheme or the text size restyles every widget alive.
        self.windows.remove(window)
        window.jobs.current = None
        window.close()
        window.deleteLater()
        pages.QCoreApplication.sendPostedEvents(None, pages.QEvent.Type.DeferredDelete)
        return lines

    def fit(self, scale: int) -> None:
        self.addCleanup(testing.set_scheme, "dark")
        self.addCleanup(testing.set_text_scale, 100)
        testing.set_text_scale(scale)
        known = layoutcheck.Known(KNOWN)
        lines = self.look(scale, "dark", (SMALLEST, DEFAULT), known, last=False)
        lines += self.look(scale, "light", (SMALLEST,), known, last=True)
        if lines:
            self.fail(f"the layout does not hold at {scale} % text:\n" + "\n".join(lines))

    def test_every_page_at_100_percent_text(self):
        self.fit(100)

    def test_every_page_at_150_percent_text(self):
        self.fit(150)

    def test_every_page_at_200_percent_text(self):
        self.fit(200)


class _Clock:
    """One time of day for both windows of a test: the Security Center writes when it last asked, "11:11" is
    narrower than "23:58", and that line is one line or two by a few pixels. The clock of Date & time shows
    the same time in both, in whatever way the locale writes it."""

    @staticmethod
    def now() -> datetime:
        return datetime(2026, 1, 15, 9, 41)


class FollowTest(pages.PageCase):
    """The open window and a change of the text size: see the module text."""

    def setUp(self):
        super().setUp()
        for clock in (mock.patch.object(security, "datetime", _Clock),
                      mock.patch.object(system.DateTimeSection, "now", lambda section: _Clock.now())):
            clock.start()
            self.addCleanup(clock.stop)

    def build(self):
        window = self.window()
        window.show()
        self.settle(window)
        return window

    def person(self, window):
        """What a person has done in the window before the text size changes: it has to stay."""
        window.show_page("proxy")
        self.settle(window)
        section = window.page("proxy").findChild(connectivity.ProxySection)
        section.http_host.setText("proxy.example.org")
        window.show_page("about")
        self.settle(window)
        about = window.page("about")
        return lambda: (window.current_page(), window.page("about") is about, section.http_host.text(),
                        window.page("proxy").findChild(connectivity.ProxySection) is section)

    def follow(self, *scales: int, some: bool = False, restyle: bool = True) -> None:
        shown: dict = {}

        def states(window) -> dict:
            if window not in shown:
                shown[window] = [key for key in catalog.PAGE_KEYS
                                 if window.page_visible(key) and (not some or key in FOLLOW_SOME)]
            return {key: (lambda key=key: window.show_page(key)) for key in shown[window]}

        self.addCleanup(testing.set_text_scale, 100)
        # The pages of this suite live on a rig of their own, not on a configuration directory to write the
        # text size into: the theme manager is given it directly, which is the same from there on.
        lines = layoutcheck.follow(self.build, scales, layoutcheck.Known(FOLLOW_KNOWN), sizes=(SMALLEST,),
                                   states=states, settle=self.settle, data=FOLLOW_DATA, person=self.person,
                                   change=testing.set_text_scale, restyle=restyle)
        self.assertGreater(len(states(self.windows[0])), 10 if some else 60)
        if lines:
            self.fail(f"the open window does not follow a change of the text size ({scales}): what it is after "
                      f"the change, and what a window built at {scales[-1]} % is\n" + "\n".join(lines))

    # Every page without the second comparison, after the application was styled once more (as the next change
    # of the colours does it): with every page of two windows built that takes a quarter of a minute. The
    # tests of some pages have it.
    def test_every_page_follows_100_to_200_percent_text(self):
        self.follow(100, 200, restyle=False)

    def test_every_page_follows_200_to_100_percent_text(self):
        self.follow(200, 100, restyle=False)

    def test_some_pages_follow_100_to_150_percent_text(self):
        self.follow(100, 150, some=True)

    def test_some_pages_follow_one_text_size_after_another(self):
        self.follow(*layoutcheck.FOLLOW_STEPS[3], some=True)


if __name__ == "__main__":
    unittest.main()


class ChoiceBoxTest(pages.PageCase):
    """A combo box that a page fills after it was shown (most of them: the page reads the choices)."""

    def widths(self, kind, scales) -> int:
        """How wide a box of ``kind`` is that was shown at the first of ``scales`` and then filled, at the last."""
        self.addCleanup(testing.set_text_scale, 100)
        testing.set_text_scale(scales[0])
        host = QWidget()
        self.addCleanup(host.deleteLater)
        row = QHBoxLayout(host)
        box = kind(host)
        row.addWidget(box)
        row.addStretch(1)
        host.resize(900, 200)
        host.show()
        testing.process()
        box.addItems(["Boswas Text Editor (the default application)", "Another editor"])
        box.setPlaceholderText("No application installed")
        for scale in scales[1:]:
            testing.set_text_scale(scale)
        testing.process()
        return box.width()

    def test_a_box_filled_after_it_was_shown_is_after_a_change_as_wide_as_in_a_new_window(self):
        # Qt measures a combo box when it is first shown and again when its font changes: the box of a new
        # window is as wide as the empty one, and the box of an open window grew to its longest choice when
        # the text size changed (the Default apps page: layoutcheck.follow found it).
        self.assertEqual(self.widths(ChoiceBox, (100, 200)), self.widths(ChoiceBox, (200,)))
        self.assertEqual(self.widths(ChoiceBox, (200, 100)), self.widths(ChoiceBox, (100,)))
        self.assertEqual(self.widths(ChoiceBox, (100, 150, 125, 175)), self.widths(ChoiceBox, (175,)))
        self.assertGreater(self.widths(QComboBox, (100, 200)), self.widths(QComboBox, (200,)) * 2, "what Qt does")

    def test_a_box_that_had_its_choices_when_it_was_shown_is_measured_by_them(self):
        def width(kind, scales) -> int:
            self.addCleanup(testing.set_text_scale, 100)
            testing.set_text_scale(scales[0])
            box = kind()
            self.addCleanup(box.deleteLater)
            box.addItems(["Boswas Text Editor (the default application)", "Another editor"])
            box.show()
            testing.process()
            for scale in scales[1:]:
                testing.set_text_scale(scale)
            testing.process()
            return box.sizeHint().width()

        for scales in ((100,), (200,), (100, 200), (200, 100)):
            self.assertEqual(width(ChoiceBox, scales), width(QComboBox, scales), scales)
