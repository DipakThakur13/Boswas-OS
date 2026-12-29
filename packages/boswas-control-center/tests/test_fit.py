"""Every page of Control Center on the smallest screen and at large text: nothing cut off, nothing out of reach.

Each category and each page the window can show on the fake system (cc_fixtures) is looked at with the layout
check of the toolkit (boswas_fluent.layoutcheck): text that does not fit its label, button or choice, text a
widget paints itself that is cut, widgets that overlap, controls and labels outside the visible part of the
window, and a window that cannot be as small as the smallest screen. The conditions: Accessibility > Text size
at 100, 150 and 200 %; the window at 1024 by 720 (what the desktop leaves at least, docs/experience) and at
the 1100 by 720 it starts with, in the dark scheme; in the light scheme at 1024 by 720. A window is built for
each text size and scheme, after both are set, as the program starts with them.

Run: QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests
"""

from __future__ import annotations

import gc
import unittest

import test_pages_ui as pages

SMALLEST, DEFAULT = (1024, 720), (1100, 720)

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if pages.PYSIDE:
    from boswas_fluent import layoutcheck, testing

    from boswas_control_center import catalog


class FitTest(pages.PageCase):
    def tearDown(self):
        super().tearDown()
        self.windows.clear()
        gc.collect()                     # the windows go while the application lives (see FluentTestCase.tearDown)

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


if __name__ == "__main__":
    unittest.main()
