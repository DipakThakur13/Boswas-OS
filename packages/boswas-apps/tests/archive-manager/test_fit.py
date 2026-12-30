"""Archive Manager's window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The window without an archive and with one open, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck). And the open window follows a change of the
text size (layoutcheck.FollowTests): it is then what a window opened at that size is, the columns of the list
included; the folder that was open, the file that was selected and a column the person made wider stay.
"""

import support
import test_ui

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if support.PYSIDE:
    import os

    import boswas_fluent as fluent
    from boswas_fluent import layoutcheck, testing

    from boswas_apps.archive_manager.ui import listmodel
    from boswas_apps.archive_manager.ui.window import ArchiveWindow

    class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.WindowCase):
        fit_sizes = (layoutcheck.SMALLEST, (1240, 740))
        fit_known = KNOWN

        def fit_window(self):
            # Each window as on a first start: the one before it has put the archive on the list of recent
            # ones, which a window shows on its first page (and is higher for it, also while it is not shown).
            for window in self._kept:
                if isinstance(window, ArchiveWindow) and window.state.path and os.path.exists(window.state.path):
                    os.remove(window.state.path)
            return self.window(self.sample())

        def follow_person(self, window):
            view = window.view
            model = view.model()
            docs = next(model.index(row, 0) for row in range(model.rowCount()) if model.index(row, 0).data() == "docs")
            window._activated(docs)                          # into the folder, as a double click goes
            testing.process(20)
            view.setCurrentIndex(model.index(1, 0))
            header = view.header()
            header.resizeSection(listmodel.MODIFIED, fluent.scaled(240))        # far wider than it starts
            return lambda: (window.view is view, view.currentIndex().data(), model.rowCount(),
                            header.sectionSize(listmodel.MODIFIED) / fluent.scaled(240))

    class EmptyFitTest(layoutcheck.FitTests, layoutcheck.FollowTests, test_ui.WindowCase):
        fit_sizes = (layoutcheck.SMALLEST, (1240, 740))
        fit_known = KNOWN

        def fit_window(self):
            return self.window()
