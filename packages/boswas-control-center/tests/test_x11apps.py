"""System > Display > Older apps (ui/settings/x11apps.py): [xwayland] scaling, offscreen against real files."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures  # noqa: E402,F401  (import paths)
import test_settings_display as shared  # noqa: E402
import test_settings_taskbar as base  # noqa: E402

if shared.HAVE_QT:
    from boswas_fluent import testing

    from boswas_control_center.ui.settings import x11apps

    class OlderAppsTest(base.DesktopCase):
        def test_sharp_by_default_and_enlarged_on_request(self):
            section = self.open(x11apps.OlderAppsSection(config=self.settings), height=200)
            self.assertTrue(section.sharp.isChecked(), "native scaling unless chosen otherwise")
            testing.click(section.sharp)
            shared.settle(section)
            self.assertEqual(self.written(), {"xwayland": {"scaling": "enlarge"}})
            self.assertGreaterEqual(self.compositor.reloads, 1)
            self.assertFalse(section.sharp.isChecked())
            testing.click(section.sharp)
            shared.settle(section)
            self.assertEqual(self.get("xwayland", "scaling"), "native")
            self.pictures(section, "older-apps")

        def test_hidden_when_x11_apps_are_off(self):
            self.user.parent.mkdir(parents=True, exist_ok=True)
            self.user.write_text("[xwayland]\nenabled = false\n", encoding="utf-8")
            section = self.open(x11apps.OlderAppsSection(config=self.settings), height=200)
            self.assertTrue(section.isHidden())


if __name__ == "__main__":
    unittest.main()
