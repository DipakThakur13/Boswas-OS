"""The Text Editor window on the smallest screen and at large text: nothing cut off, nothing out of reach.

A Python file open (its language in the status bar) and the settings page, at 1024 by 720 and at the size the
window starts with, at 100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open
window follows a change of the text size (layoutcheck.FollowTests): its bars and its settings are then what
they are in a window opened at that size, and what was typed and not saved and the selection stay.
"""

from PySide6.QtGui import QTextCursor

from boswas_fluent import layoutcheck
from test_ui import EditorTestCase

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}


class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, EditorTestCase):
    fit_sizes = (layoutcheck.SMALLEST, (900, 600))
    fit_known = KNOWN

    def fit_window(self):
        path = self.docs / "report.py"
        if not path.exists():                       # written once: an open window sees its file change
            path.write_text('"""Totals."""\n\nimport csv\n\n\ndef total(rows):\n    return sum(float(row["amount"]) '
                            'for row in rows)  # in rupees\n', encoding="utf-8")
        window = self.new_window()                  # built now, at the text size of the test
        self.open(str(path), window=window)
        return window

    def fit_states(self, window):
        return {"a file": window.hide_settings, "settings": window.show_settings}

    def fit_settle(self, window):
        self.wait(window)

    def follow_person(self, window):
        window.hide_settings()
        tab = window.current_tab()
        self.type("typed and not saved ", window)
        cursor = tab.area.textCursor()
        cursor.setPosition(6)
        cursor.setPosition(13, QTextCursor.MoveMode.KeepAnchor)
        tab.area.setTextCursor(cursor)
        return lambda: (window.current_tab() is tab, tab.area.toPlainText()[:23], tab.area.textCursor().selectedText(),
                        tab.area.document().isModified())
