"""Calendar's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every view (month, week, work week, day, agenda) with a few events, at 1024 by 720 and at the size the window
starts with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

from boswas_apps.calendar.settings import VIEWS  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}. A * stands for any text.
KNOWN: dict = {
    'painted: CalendarWindow > MonthView "Month" > "*"':
        ((100, 150, 200),
         "an event in a day's cell of the month view is cut where the cell is narrower than its time and "
         "title: data that no cell can always hold (the event's dialog and the Agenda view say it whole); not "
         'marked fluentElides, because at 150 % and more the same view also cuts its own headings'),
    'painted: CalendarWindow > MonthView "Month"':
        ((200,),
         'the month view paints the numbers of its days and the lines of its events into rows of fixed '
         'heights, lower than their text at 200 %'),
    'painted: CalendarWindow > WeekView "*" > _WeekGrid #1 > "*"':
        ((100, 150, 200),
         "an event's title and times in its column of the week, work week and day views are cut where the "
         'column is narrower (data, as in the month view); at 150 % and more also the hours of the time scale,'
         ' whose column has a fixed width'),
    'painted: CalendarWindow > WeekView "*" > _WeekGrid #1':
        ((150, 200),
         'the hours of the time scale and the lines of an event are painted into rows of a fixed 18 px, lower '
         'than caption text at 150 % and more'),
    'painted: CalendarWindow > WeekView "*" > _WeekHeader #1':
        ((150, 200),
         'the day numbers above the columns are painted into a fixed 26 px, lower than the subtitle font at '
         '150 % and more'),
    'painted: CalendarWindow > QWidget "fluentNavigationPane" > MiniMonth "Pick a date" > "*"':
        ((150, 200),
         'the small month of the pane has cells of a fixed 32 px: its heading (the month and the year) is '
         'wider than its 154 px at 150 % and more'),
    'minimum: CalendarWindow':
        ((200,),
         'at 200 % the layout of the window needs 1057 px of width, 33 more than the smallest screen: the pane'
         ' with the small month and the header with the search box and the views do not shrink further'),
}


class FitTest(layoutcheck.FitTests, test_ui.CalendarCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        return self.open(test_ui.ev("standup", "2026-11-17T09:30:00", "2026-11-17T10:00:00", summary="Stand-up"),
                         test_ui.ev("review", "2026-11-18T14:00:00", "2026-11-18T15:30:00", calendar="work",
                                    summary="Quarterly review with the whole team"),
                         test_ui.ev("lunch", "2026-11-20T12:00:00", "2026-11-20T13:00:00", summary="Lunch"))

    def fit_states(self, window):
        return {key: (lambda key=key: window.set_view(key)) for key in VIEWS}
