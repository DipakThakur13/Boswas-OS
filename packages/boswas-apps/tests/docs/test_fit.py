"""The window of Boswas Docs on the smallest screen and at large text: nothing cut off, nothing out of reach.

The first page, an article (with and without its sections beside it), a search and a search that finds nothing,
at 1024 by 720 and at the size the window starts with, at 100, 150 and 200 % text, dark and light
(boswas_fluent.layoutcheck).
"""

import test_ui

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if test_ui.PYSIDE:
    from boswas_fluent import layoutcheck, testing

    class FitTest(layoutcheck.FitTests, test_ui.BASE):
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
