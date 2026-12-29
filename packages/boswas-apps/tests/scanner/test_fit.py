"""The Scanner window on the smallest screen and at large text: nothing cut off, nothing out of reach.

The window on the fake scanner of the other tests, at 1024 by 720 and at the size the window starts with, at
100, 150 and 200 % text, dark and light (boswas_fluent.layoutcheck).
"""

import os
from unittest import mock

import scanner_fixtures as fx
import test_ui

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

if test_ui.PYSIDE:
    from boswas_fluent import layoutcheck

    from boswas_apps.scanner import sane

    class FitTest(layoutcheck.FitTests, test_ui.BASE):
        fit_sizes = (layoutcheck.SMALLEST, (1080, 720))
        fit_known = KNOWN
        window, settle = test_ui.WindowTest.window, test_ui.WindowTest.settle

        def setUp(self):
            super().setUp()
            patcher = mock.patch.object(sane, "SCANIMAGE", fx.install(self.tmp))
            patcher.start()
            self.addCleanup(patcher.stop)
            self.env = fx.environ_for(self.tmp, XDG_RUNTIME_DIR=os.environ["XDG_RUNTIME_DIR"])

        def fit_window(self):
            return self.window()

        def fit_settle(self, window):
            self.settle(window)
