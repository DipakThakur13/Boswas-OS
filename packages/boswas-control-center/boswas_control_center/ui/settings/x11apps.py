"""System > Display: how older (X11) apps meet a scaled monitor.

Section "Older apps" on page "display":
  Sharp older apps  [xwayland] scaling: "native" (on: X11 apps draw at the
                    monitors' own resolution and are told the scale, so
                    their text is sharp) or "enlarge" (off: they draw at
                    100 % and are enlarged, which looks soft but suits a
                    program that comes out too small). The desktop takes it
                    at once; programs that are open may have to be started
                    again to change their text size. Shown only while the
                    administrator has not turned X11 apps off.
"""

from __future__ import annotations

from ... import compositorconfig as cc
from .display import ConfigSection


class OlderAppsSection(ConfigSection):
    page = "display"
    title = "Older apps"
    order = 30
    keywords = ("x11", "xwayland", "blurry apps", "fix scaling for apps", "sharp text", "older programs", "dpi")

    def build(self) -> None:
        self.sharp = self.toggle(
            "Make older apps sharp on scaled screens",
            "Apps made for X11 draw at the screen's own resolution. Turn this off for an app that comes out too "
            "small: it is then enlarged and looks soft. Apps that are open may need to be started again",
            "preferences-desktop-display", "xwayland", "scaling")
        self.sharp.clicked.disconnect()
        self.sharp.clicked.connect(lambda on: self.change({("xwayland", "scaling"): "native" if on else "enlarge"}))

    def show_state(self, snapshot: cc.Snapshot) -> None:
        self.sharp.setChecked(snapshot.get("xwayland", "scaling") == "native")
        self.setVisible(bool(snapshot.get("xwayland", "enabled")))


SECTIONS = (OlderAppsSection,)
