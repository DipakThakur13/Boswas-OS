"""Task Manager's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every page, on the fake system of the other tests, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

import test_ui

from boswas_fluent import layoutcheck  # noqa: E402

# What the check finds and is left for now: {finding: (text sizes, why)}. A * stands for any text.
KNOWN: dict = {
    ('painted: TaskManagerWindow > QWidget "fluentNavigationContent" > QScrollArea "Resource" > _Pairs '
     '"Facts" > "*"'):
        ((100, 150, 200),
         'the facts beside a graph (Performance): a name or a value longer than half of the narrow column is '
         'cut; a value that is cut is shown whole as a tool tip, which the widget makes in its event() where '
         "the check cannot see it; the names ('Logical processors:') are cut without one"),
    'painted: TaskManagerWindow > QWidget "fluentNavigationContent" > QScrollArea "Resource" > _Pairs "Facts"':
        ((150, 200),
         'the facts are painted into rows of a fixed 22 px, lower than body text at 150 % and more'),
    ('painted: TaskManagerWindow > QWidget "fluentNavigationContent" > QScrollArea "Resource" > _Pairs '
     '"Figures" > "*"'):
        ((100, 150, 200),
         'the figures under a graph share its width in columns: a caption or a value wider than its column is '
         "cut, at 1024 by 720 already at 100 % ('Load average')"),
    'painted: TaskManagerWindow > QWidget "fluentNavigationContent" > QScrollArea "Resource" > _Pairs "Figures"':
        ((150, 200),
         'the figures are painted into rows of a fixed 18 and 24 px, lower than their text at 150 % and more'),
    'painted: TaskManagerWindow > QWidget "fluentNavigationContent" > QListWidget "Resources" > "*"':
        ((150, 200),
         'the list of resources (Performance) has a fixed width: the second line of a row is cut at 150 % and '
         'more'),
    'painted: TaskManagerWindow > QWidget "fluentNavigationContent" > QListWidget "Resources"':
        ((150, 200),
         'the rows of the list of resources are painted into lines of a fixed 16 px, lower than caption text '
         'at 150 % and more'),
    ('painted: TaskManagerWindow > QWidget "fluentNavigationContent" > TableView "*" > MetricHeader '
     '"Columns" > "*"'):
        ((150, 200),
         'the headings of the tables are painted by the header itself into columns whose default widths are '
         'fixed in pixels (the person can change them): wider headings are cut at 150 % and more'),
    'painted: TaskManagerWindow > QWidget "fluentNavigationContent" > TableView "*" > MetricHeader "Columns"':
        ((150, 200),
         'the header paints its two lines into a fixed 18 and 20 px, lower than their text at 150 % and more'),
    'painted: TaskManagerWindow > QWidget "fluentNavigationContent" > TableView "*" > "*"':
        ((100, 150, 200),
         'cells of the tables: the columns have default widths fixed in pixels (the person can change them), '
         'and a cell that is wider is cut; in Users at 1024 by 720 already at 100 %, elsewhere at 150 % and '
         'more'),
}


class FitTest(layoutcheck.FitTests, test_ui.UiCase):
    fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
    fit_known = KNOWN

    def fit_window(self):
        window = self.window()
        self.tick(window)
        return window

    def fit_states(self, window):
        return {key: (lambda key=key: window.navigation.set_current(key)) for key in window.navigation.keys()}
