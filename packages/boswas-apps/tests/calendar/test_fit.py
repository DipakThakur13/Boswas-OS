"""Calendar's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every view (month, week, work week, day, agenda) with a few events, at 1024 by 720 and at the size the window
starts with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window follows
a change of the text size (layoutcheck.FollowTests): every view is then what it is in a window started at that
size, and the week stays at the hour the person had scrolled to, with the half hour that was chosen.
"""

import datetime as dt

import re

import test_ui

from boswas_fluent import layoutcheck, testing  # noqa: E402

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QHelpEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolTip  # noqa: E402

from boswas_apps.calendar.settings import VIEWS  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}. A * stands for any text.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.CalendarCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        return self.open(test_ui.ev("standup", "2026-11-17T09:30:00", "2026-11-17T10:00:00", summary="Stand-up"),
                         test_ui.ev("review", "2026-11-18T14:00:00", "2026-11-18T15:30:00", calendar="work",
                                    summary="Quarterly review with the whole team"),
                         test_ui.ev("lunch", "2026-11-20T12:00:00", "2026-11-20T13:00:00", summary="Lunch"))

    def fit_states(self, window):
        return {key: (lambda key=key: window.set_view(key)) for key in VIEWS}

    def follow_person(self, window):
        window.set_view("week")
        testing.process(20)
        week = window.week
        week.set_slot(dt.datetime(2026, 11, 18, 15, 30))
        week.scroll_to_hour(11.5)
        bar = week.scroll.verticalScrollBar()
        return lambda: (window.current_view() is week, week.slot, round(bar.value() * 24 / week.grid.height(), 1))


class WholeEventTest(test_ui.CalendarCase):
    """What a narrow day cuts of an event is offered whole (the views are marked ``fluentElides`` for that)."""

    def test_the_tool_tip_over_an_event_says_it_whole(self):
        window = self.open(test_ui.ev("review", "2026-11-18T14:00:00", "2026-11-18T15:30:00", location="Room <b>4</b>",
                                      summary="Quarterly review with the whole team"),
                           test_ui.ev("fair", "2026-11-19", "2026-11-21", summary="Trade fair"))
        whole = "Quarterly review with the whole team\nWed 18 Nov 2026, 14:00 – 15:30\nRoom <b>4</b>"
        review, fair = (next(occ for occ in window.month.occurrences() if occ.event.uid == uid)
                        for uid in ("review", "fair"))
        month = window.month
        self.assertEqual(month.tip_at(month.rect_of(review).center()), whole)
        self.assertEqual(month.tip_at(QPointF(3, 3)), "")                     # the names of the days: no event
        place = month.rect_of(review).center().toPoint()
        QApplication.sendEvent(month, QHelpEvent(QEvent.Type.ToolTip, place, month.mapToGlobal(place)))
        self.assertTrue(QToolTip.isVisible())
        shown = testing.tool_tip()
        self.assertEqual(shown.text(), whole)
        self.assertEqual(shown.textFormat(), Qt.TextFormat.PlainText)         # a place from a file is text, not markup
        QToolTip.hideText()
        window.set_view("week")
        testing.process(30)
        week = window.week
        self.assertEqual(week.grid.tip_at(week.grid.rect_of(review).center()), whole)
        self.assertEqual(week.grid.tip_at(QPointF(week.grid.width() - 3, 3)), "")
        strip = next(rect for rect, target in week.header._hits if target is not None and not isinstance(target, tuple)
                     and target.event.uid == "fair")
        self.assertEqual(week.header.tip_at(strip.center()), "Trade fair\n" + window.context.span_text(fair))
        for view in (month, week.grid, week.header):
            self.assertIs(view.property(layoutcheck.ELIDES), True)

    def test_the_marks_cover_nothing_but_the_events(self):
        """Without the marks the check finds the texts of events cut, and nothing else: no heading, no hour, no
        number of a day hides behind them."""
        events = {"Stand-up", "Quarterly review with the whole team", "Lunch"}
        times = re.compile(r"\d\d:\d\d – \d\d:\d\d")
        for scale in layoutcheck.TEXT_SCALES:
            with self.subTest(scale=scale):
                testing.set_text_scale(scale)
                window = FitTest.fit_window(self)
                for view in (window.month, window.week.grid, window.week.header):
                    view.setProperty(layoutcheck.ELIDES, False)
                for size in (layoutcheck.SMALLEST, (1180, 760)):
                    window.resize(*size)
                    for key in VIEWS:
                        window.set_view(key)
                        testing.process(20)
                        for finding in layoutcheck.check(window):
                            text = finding.widget.rsplit(' > "', 1)[-1].rstrip('"')
                            self.assertEqual((finding.kind, finding.detail), ("painted", "is cut with an ellipsis"),
                                             f"{scale} % {size} {key}: {finding}")
                            self.assertTrue(times.fullmatch(text) or any(title in text for title in events),
                                            f"{scale} % {size} {key}: {finding}")
                window.close()
