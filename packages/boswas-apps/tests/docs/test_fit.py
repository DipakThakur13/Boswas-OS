"""The window of Boswas Docs on the smallest screen and at large text: nothing cut off, nothing out of reach.

The first page, an article (with and without its sections beside it), a search and a search that finds nothing,
at 1024 by 720 and at the size the window starts with, at 100, 150 and 200 % text, dark and light
(boswas_fluent.layoutcheck). And the open window follows a change of the text size (layoutcheck.FollowTests):
every page is then what it is in a window started at that size, and the article that was being read is still
open at the place it was read to.
"""

import test_ui

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if test_ui.PYSIDE:
    from boswas_fluent import layoutcheck, testing

    from PySide6.QtCore import QPoint

    class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.BASE):
        fit_sizes = (layoutcheck.SMALLEST, (1180, 760))
        fit_known = KNOWN

        def fit_window(self):
            made = test_ui.DocsWindow([], starter=lambda argv: True)
            self.show(made, 1180, 760)
            testing.process()
            return made

        def fit_states(self, window):
            def search(text):
                window.navigation.search_box.setText(text)

            return {"home": lambda: window.show_place("welcome") or window.navigation.set_current(test_ui.window.HOME),
                    "article": lambda: window.show_place("shortcuts"),
                    "long article": lambda: window.show_place("settings"),
                    "search": lambda: search("wifi password"),
                    "nothing found": lambda: search("xyzzyqq")}

        def fit_settle(self, window):
            testing.process()

        def follow_person(self, window):
            window.show_place("settings")
            testing.process(30)
            page = window.navigation.stack.currentWidget()
            bar = page.view.verticalScrollBar()
            bar.setValue(bar.maximum() // 2)                # half way down the article

            def paragraph() -> int:
                return page.view.cursorForPosition(QPoint(0, 0)).block().blockNumber()

            self.assertGreater(paragraph(), 3)
            return lambda: (window.navigation.stack.currentWidget() is page, page.chapter.title, paragraph())
