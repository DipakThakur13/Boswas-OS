"""The Accessibility category: text size, visual effects, colour filters, the magnifier and the keyboard.

Page "text-size":
  Text size         100 to 225 percent, previewed and applied with a button
                    (as dragging the slider would re-lay every window out at
                    each step): [accessibility] text_scale. The shell, the
                    title bars and every Qt application draw their text that
                    much larger; nothing else grows.
Page "visual-effects" (with Animation effects of personalize.MotionSection
and Transparency effects of colors.TransparencySection):
  Visual effects    always show scroll bars ([accessibility]
                    always_show_scrollbars, the Qt applications) and how long
                    notifications stay ([notifications] toast_seconds).
Page "color-filters":
  Colour filters    on or off, the filter, and the Super+Ctrl+C shortcut:
                    [color_filter] enabled, filter, shortcut. Drawn by the
                    compositor with OpenGL ES; where it draws with pixman the
                    page says that they are not available (the compositor's
                    ``version`` answer tells).
Page "magnifier":
  Magnifier         on or off, the zoom and the zoom increment of
                    Super+Plus and Super+Minus: [magnifier] enabled, zoom,
                    step.
Page "contrast-themes":
  Contrast themes   [accessibility] contrast_theme: none or a theme of the
                    token file (Lagoon, Dune, Dusk, Starlight), shown in a
                    preview drawn with its own colours and applied with a
                    button. The shell, the compositor's own surfaces and every
                    Qt application take it; glass is off with it.
Page "narrator":
  Narrator          the screen reader (Orca) on or off now: the compositor's
                    ``screen-reader`` command, as Super+Ctrl+Enter.
  Start after sign-in, keyboard shortcut
                    [screen_reader] enabled, shortcut.
  Narrator settings voice, speed, pitch and what it reads while typing are
                    the screen reader's own settings: the button starts it
                    again with its preferences window open (``preferences``
                    of the same command), so it keeps the keyboard.
Page "accessibility-keyboard":
  Sticky keys       [keyboard] sticky_keys, sticky_keys_lock.
  Filter keys       [keyboard] filter_keys, slow_keys_ms, bounce_keys_ms.
  On-screen keyboard
                    the shell's keyboard at the bottom of the screen, shown
                    now and from sign-in on: [accessibility]
                    on_screen_keyboard. Super+Ctrl+O, the keyboard's own key
                    and the taskbar's keyboard button (Personalization >
                    Taskbar) show and hide it in between.
"""

from __future__ import annotations

import boswas_fluent as fluent
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QSlider, QWidget

from ... import compositorconfig as cc
from .display import ConfigSection, combo, select

TOAST_TIMES = ((5, "5 seconds"), (7, "7 seconds"), (15, "15 seconds"), (30, "30 seconds"), (60, "1 minute"),
               (300, "5 minutes"))
FILTERS = (("grayscale", "Greyscale"), ("inverted", "Inverted"), ("grayscale_inverted", "Greyscale inverted"),
           ("deuteranopia", "Red-green (green weak, deuteranopia)"),
           ("protanopia", "Red-green (red weak, protanopia)"),
           ("tritanopia", "Blue-yellow (tritanopia)"))
ZOOM_STEPS = tuple((f"{step} %", step) for step in cc.MAGNIFIER_STEPS)
SLOW_KEYS = ((0, "Off"), (300, "0.3 seconds"), (500, "0.5 seconds"), (1000, "1 second"), (1500, "1.5 seconds"),
             (2000, "2 seconds"))
BOUNCE_KEYS = ((0, "Off"), (300, "0.3 seconds"), (500, "0.5 seconds"), (1000, "1 second"), (2000, "2 seconds"))
SAMPLE = "The quick brown fox jumps over the lazy dog. Drag the slider until this text is easy to read."
# Accessibility > Contrast themes, in the order Settings offers them ("none" first).
CONTRAST_LABELS = (("none", "None"), ("lagoon", "Lagoon"), ("dune", "Dune"), ("dusk", "Dusk"),
                   ("starlight", "Starlight"))


def seconds_text(milliseconds: int) -> str:
    if milliseconds == 0:
        return "Off"
    value = f"{milliseconds / 1000:.2f}".rstrip("0").rstrip(".")
    return f"{value} second{'s' if value != '1' else ''}"


class TextSizeSection(ConfigSection):
    page = "text-size"
    title = "Text size"
    order = 10
    keywords = ("text size", "font size", "bigger text", "larger text", "make text bigger", "zoom text", "dpi")
    reports_files = True

    def build(self) -> None:
        card = self.add(fluent.Card(self, padding=16, spacing=12))
        card.add(fluent.Label("Text size", "body-strong", card))
        card.add(fluent.Label("Text in the taskbar, Start, title bars and applications; nothing else grows", "caption",
                              card, tone="secondary", wrap=True))
        self.preview = fluent.Label(SAMPLE, "body", card, wrap=True)
        self.preview.setMinimumHeight(72)
        self.preview.setAccessibleName("Text size preview")
        card.add(self.preview)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(*cc.TEXT_SCALE)
        self.slider.setSingleStep(5)
        self.slider.setPageStep(25)
        self.slider.setMinimumWidth(160)
        self.slider.setAccessibleName("Text size")
        self.percent = fluent.Label("100 %", "body", tone="secondary")
        self.percent.setMinimumWidth(52)
        self.apply_button = fluent.Button("Apply", accent=True)
        self.apply_button.setEnabled(False)
        row.addWidget(self.slider, 1)
        row.addWidget(self.percent)
        row.addWidget(self.apply_button)
        card.add_layout(row)
        self.slider.valueChanged.connect(self._moved)
        self.apply_button.clicked.connect(self._apply)
        self.current = 100
        # The window's own restyling (a scheme change) resets the preview's font: set it again.
        fluent.manager().changed.connect(self._restyled)

    def _restyled(self, _theme=None) -> None:
        self._moved(self.slider.value())

    def _moved(self, value: int) -> None:
        self.percent.setText(f"{value} %")
        self.slider.setAccessibleDescription(f"{value} percent")
        font = QFont(fluent.font("body"))
        base = fluent.theme().type("body").size * 100 / max(fluent.theme().text_scale, 100)
        font.setPixelSize(max(1, round(base * value / 100)))
        self.preview.setFont(font)
        self.apply_button.setEnabled(value != self.current)

    def _apply(self) -> None:
        self.change({("accessibility", "text_scale"): self.slider.value()})

    def show_state(self, snapshot: cc.Snapshot) -> None:
        self.current = snapshot.get("accessibility", "text_scale")
        if not self.slider.isSliderDown():
            self.slider.setValue(self.current)
        self._moved(self.slider.value())


class VisualEffectsSection(ConfigSection):
    page = "visual-effects"
    title = "Visual effects"
    order = 10
    keywords = ("scroll bars", "scrollbars", "always show scrollbars", "notifications", "dismiss notifications",
                "notification time", "toast")
    reports_files = True

    def build(self) -> None:
        self.scrollbars = self.toggle("Always show scroll bars", "Full scroll bars instead of thin lines that widen "
                                      "under the pointer, in Boswas applications", "view-list-symbolic",
                                      "accessibility", "always_show_scrollbars")
        self.toasts = combo(((label, seconds) for seconds, label in TOAST_TIMES), width=180)
        self.toasts.setAccessibleName("Dismiss notifications after this amount of time")
        self.card("Dismiss notifications after this amount of time", "How long a notification stays on screen at "
                  "least", "notification-symbolic", self.toasts)
        self.toasts.activated.connect(
            lambda _i: self.change({("notifications", "toast_seconds"): self.toasts.currentData()}))

    def show_state(self, snapshot: cc.Snapshot) -> None:
        self.scrollbars.setChecked(snapshot.get("accessibility", "always_show_scrollbars"))
        select(self.toasts, snapshot.get("notifications", "toast_seconds"))


class ColourFiltersSection(ConfigSection):
    page = "color-filters"
    title = "Colour filters"
    order = 10
    keywords = ("colour filters", "color filters", "greyscale", "grayscale", "invert", "inverted colours",
                "colour blindness", "color blindness", "deuteranopia", "protanopia", "tritanopia", "red-green",
                "blue-yellow")
    reports_files = True

    def build(self) -> None:
        self.enabled = self.toggle("Colour filters", "Show the whole screen through a filter: greyscale, inverted, "
                                   "or one that helps to tell colours apart", "eye-open-symbolic",
                                   "color_filter", "enabled")
        self.filter = combo(((label, name) for name, label in FILTERS), width=300)
        self.filter.setAccessibleName("Colour filter")
        self.filter_card = self.card("Filter", "", "draw-highlight-symbolic", self.filter)
        self.filter.activated.connect(lambda _i: self.change({("color_filter", "filter"): self.filter.currentData()}))
        self.shortcut = self.toggle("Keyboard shortcut for colour filters", "Super+Ctrl+C turns the filter on and off",
                                    "input-keyboard-symbolic", "color_filter", "shortcut")
        self.unavailable = self.add(fluent.InfoBar("info", parent=self, closable=False))
        self.unavailable.hide()

    def load(self) -> object:
        snapshot = self.config.snapshot()
        try:
            answer = self.config.control.request("version")
        except cc.ControlError:
            answer = None                      # no desktop here: the settings wait for the next sign-in
        available = answer.get("color_filters") if isinstance(answer, dict) else None
        return snapshot, available

    def show_state(self, state: object) -> None:
        snapshot, available = state
        self.enabled.setChecked(snapshot.get("color_filter", "enabled"))
        select(self.filter, snapshot.get("color_filter", "filter"))
        self.shortcut.setChecked(snapshot.get("color_filter", "shortcut"))
        usable = available is not False
        for control in (self.enabled, self.filter, self.shortcut):
            control.setEnabled(usable)
        if usable:
            self.unavailable.hide()
        else:
            self.unavailable.show_message("info", "Colour filters are drawn with OpenGL ES. This device draws the "
                                          "screen in software (pixman), so they are not available here.")


class MagnifierSection(ConfigSection):
    page = "magnifier"
    title = "Magnifier"
    order = 10
    keywords = ("magnifier", "magnify", "zoom", "enlarge", "bigger", "lens", "screen zoom")
    reports_files = True

    def build(self) -> None:
        self.enabled = self.toggle("Magnifier", "Enlarge the screen around the pointer. Super+Plus starts it and "
                                   "zooms in, Super+Minus zooms out, Super+Esc ends it", "zoom-in-symbolic",
                                   "magnifier", "enabled")
        self.zoom = fluent.NumberBox(value=200, minimum=cc.MAGNIFIER_ZOOM[0], maximum=cc.MAGNIFIER_ZOOM[1], step=100,
                                     suffix=" %")
        self.zoom.setAccessibleName("Zoom level")
        self.zoom.setMinimumWidth(120)
        self.card("Zoom level", "How much Magnifier enlarges when it starts", "zoom-fit-best-symbolic", self.zoom)
        self.zoom.valueChanged.connect(self._zoom_changed)
        self.step = combo(ZOOM_STEPS, width=120)
        self.step.setAccessibleName("Zoom increment")
        self.card("Zoom increment", "How much each Super+Plus and Super+Minus changes the zoom", "list-add-symbolic",
                  self.step)
        self.step.activated.connect(lambda _i: self.change({("magnifier", "step"): self.step.currentData()}))

    def _zoom_changed(self, value: float) -> None:
        self.change_later({("magnifier", "zoom"): int(round(value))})

    def show_state(self, snapshot: cc.Snapshot) -> None:
        self.enabled.setChecked(snapshot.get("magnifier", "enabled"))
        step = snapshot.get("magnifier", "step")
        select(self.step, step, f"{step} %")
        self.zoom.setSingleStep(step)
        if not self.zoom.hasFocus():
            blocked = self.zoom.blockSignals(True)
            self.zoom.setValue(snapshot.get("magnifier", "zoom"))
            self.zoom.blockSignals(blocked)


class ContrastPreview(QWidget):
    """A small window drawn in a contrast theme's own colours: text, a link, disabled text, a selected item and
    a button (or, for "none", in the current theme's)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme_name = "none"
        self.setMinimumHeight(176)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Contrast theme preview")

    def set_theme(self, name: str) -> None:
        self.theme_name = name
        self.setAccessibleDescription("Preview of " + dict(CONTRAST_LABELS).get(name, name))
        self.update()

    def colours(self) -> dict[str, str]:
        """The system colours shown: the theme's, or the current theme's roles for "none"."""
        if self.theme_name != "none":
            theme = fluent.Theme("dark", contrast=self.theme_name)
            return {key: theme.system_colour(key) for key in ("background", "text", "hyperlink", "disabled-text",
                                                              "selected-text", "selected-background", "button-text",
                                                              "button-face")}
        theme = fluent.theme()
        return {"background": theme.color("background"), "text": theme.color("text"),
                "hyperlink": theme.color("accent-text"), "disabled-text": theme.color("text-muted"),
                "selected-text": theme.color("on-accent"), "selected-background": theme.color("accent"),
                "button-text": theme.color("text"), "button-face": theme.color("surface")}

    def paintEvent(self, _event) -> None:
        colours = {key: QColor(value) for key, value in self.colours().items()}
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(colours["text"], 1))
        painter.setBrush(colours["background"])
        painter.drawRoundedRect(box, 8, 8)
        font = QFont(fluent.font("body"))
        painter.setFont(font)
        line = max(20, font.pixelSize() + 8)
        x, y = box.left() + 16, box.top() + 12
        for key, text in (("text", "Text"), ("hyperlink", "Hyperlink"), ("disabled-text", "Disabled text")):
            painter.setPen(colours[key])
            painter.drawText(QRectF(x, y, box.width() - 32, line), Qt.AlignmentFlag.AlignVCenter, text)
            y += line
        selected = QRectF(x - 6, y + 2, min(220.0, box.width() - 32), line)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colours["selected-background"])
        painter.drawRoundedRect(selected, 4, 4)
        painter.setPen(colours["selected-text"])
        painter.drawText(selected.adjusted(6, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "Selected text")
        y += line + 10
        button = QRectF(x - 6, y, 120, line + 8)
        painter.setPen(QPen(colours["button-text"], 1))
        painter.setBrush(colours["button-face"])
        painter.drawRoundedRect(button, 4, 4)
        painter.setPen(colours["button-text"])
        painter.drawText(button, Qt.AlignmentFlag.AlignCenter, "Button")
        painter.end()


class ContrastThemesSection(ConfigSection):
    page = "contrast-themes"
    title = "Contrast themes"
    order = 10
    keywords = ("contrast themes", "high contrast", "contrast", "low vision", "light sensitivity", "lagoon", "dune",
                "dusk", "starlight")
    reports_files = True

    def build(self) -> None:
        card = self.add(fluent.Card(self, padding=16, spacing=12))
        card.add(fluent.Label("Contrast themes", "body-strong", card))
        card.add(fluent.Label("Colours that make text and controls easier to see: every text at least 7:1 against "
                              "what it is drawn on, outlines and the keyboard focus drawn in the text colour, and "
                              "no transparency. The desktop and the applications take them.", "caption", card,
                              tone="secondary", wrap=True))
        self.preview = ContrastPreview(card)
        card.add(self.preview)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.choice = combo(((label, name) for name, label in CONTRAST_LABELS), width=220)
        self.choice.setAccessibleName("Contrast theme")
        self.apply_button = fluent.Button("Apply", accent=True)
        self.apply_button.setEnabled(False)
        row.addWidget(self.choice)
        row.addStretch(1)
        row.addWidget(self.apply_button)
        card.add_layout(row)
        self.choice.currentIndexChanged.connect(self._chosen)
        self.apply_button.clicked.connect(self._apply)
        self.current = "none"

    def _chosen(self, _index: int = 0) -> None:
        name = self.choice.currentData() or "none"
        self.preview.set_theme(name)
        self.apply_button.setEnabled(name != self.current)

    def _apply(self) -> None:
        self.change({("accessibility", "contrast_theme"): self.choice.currentData() or "none"})

    def show_state(self, snapshot: cc.Snapshot) -> None:
        self.current = snapshot.get("accessibility", "contrast_theme")
        select(self.choice, self.current)
        self._chosen()


class NarratorSection(ConfigSection):
    page = "narrator"
    title = "Narrator"
    order = 10
    keywords = ("narrator", "screen reader", "orca", "read aloud", "text to speech", "speech", "voice", "blind",
                "super+ctrl+enter")
    reports_files = True

    def build(self) -> None:
        self.running = fluent.ToggleSwitch()
        self.running.setAccessibleName("Narrator")
        self.card("Narrator", "Narrator reads aloud what is on the screen and what you type. Super+Ctrl+Enter "
                  "starts and stops it", "audio-speakers-symbolic", self.running)
        self.running.clicked.connect(self._switch)
        self.signin = self.toggle("Start Narrator after you sign in", "Narrator starts with the desktop",
                                  "system-log-out-symbolic", "screen_reader", "enabled")
        self.shortcut = self.toggle("Keyboard shortcut for Narrator", "Super+Ctrl+Enter starts and stops Narrator, "
                                    "also on the lock screen and the sign-in screen", "input-keyboard-symbolic",
                                    "screen_reader", "shortcut")
        self.settings_button = fluent.Button("Open Narrator settings")
        self.settings_button.setAccessibleName("Open Narrator settings")
        self.card("Voice, speed and what Narrator reads", "Narrator's own settings: the voice, its speed and pitch, "
                  "and whether it reads the characters and words you type", "preferences-desktop-accessibility",
                  self.settings_button)
        self.settings_button.clicked.connect(self._preferences)
        self.unavailable = self.add(fluent.InfoBar("info", parent=self, closable=False))
        self.unavailable.hide()

    def load(self) -> object:
        snapshot = self.config.snapshot()
        try:
            answer = self.config.control.request("screen-reader", query=True)
        except cc.ControlError:
            answer = None                      # no desktop here: the settings wait for the next sign-in
        return snapshot, answer if isinstance(answer, dict) else None

    def _ask(self, **arguments) -> None:
        def ask() -> object:
            return self.config.control.request("screen-reader", **arguments)

        def failed(exc: Exception) -> None:
            if isinstance(exc, cc.ControlError):
                self.notice.show_message("warning", "Narrator can be started once the desktop is running.")
            else:
                self.notice.show_message("error", f"Narrator could not be started ({exc}).")
            self.refresh()
        fluent.run_in_thread(ask, on_done=lambda _answer: self.refresh(), on_error=failed)

    def _switch(self, on: bool) -> None:
        if not self.loading:
            self._ask(on=bool(on))

    def _preferences(self) -> None:
        self._ask(preferences=True)

    def show_state(self, state: object) -> None:
        snapshot, answer = state
        self.signin.setChecked(snapshot.get("screen_reader", "enabled"))
        self.shortcut.setChecked(snapshot.get("screen_reader", "shortcut"))
        running = bool(answer and answer.get("running"))
        installed = answer is None or answer.get("available") is not False
        self.running.setChecked(running)
        self.running.setEnabled(answer is not None and installed)
        self.settings_button.setEnabled(answer is not None and installed)
        if not installed:
            self.unavailable.show_message("info", "The screen reader (Orca) is not installed on this device.")
        elif answer is None:
            self.unavailable.show_message("info", "Narrator can be turned on once the desktop is running; the "
                                          "settings below apply from the next sign-in.")
        else:
            self.unavailable.hide()


class KeyboardAccessSection(ConfigSection):
    page = "accessibility-keyboard"
    title = "Keyboard"
    order = 10
    keywords = ("sticky keys", "filter keys", "slow keys", "bounce keys", "modifier keys", "shift", "keyboard",
                "repeated keystrokes", "accessibility keyboard")
    reports_files = True

    def build(self) -> None:
        self.sticky = fluent.ToggleSwitch()
        self.sticky_row = self.add(fluent.SettingsExpander(
            "Sticky keys", "Press Shift, Ctrl or Alt and then the other key, one after the other",
            "input-keyboard-symbolic", self.sticky, self))
        self.sticky.clicked.connect(lambda on: self.change({("keyboard", "sticky_keys"): bool(on)}))
        self.lock = fluent.ToggleSwitch()
        self.sticky_row.add_row("Lock shortcut keys when pressed twice in a row", "Press the key a third time to "
                                "release it", self.lock)
        self.lock.clicked.connect(lambda on: self.change({("keyboard", "sticky_keys_lock"): bool(on)}))

        self.filter = fluent.ToggleSwitch()
        self.filter_row = self.add(fluent.SettingsExpander(
            "Filter keys", "Ignore brief or repeated keystrokes", "input-keyboard-symbolic", self.filter, self))
        self.filter.clicked.connect(lambda on: self.change({("keyboard", "filter_keys"): bool(on)}))
        self.slow = combo(((label, ms) for ms, label in SLOW_KEYS), width=160)
        self.slow.setAccessibleName("Ignore quick keystrokes")
        self.filter_row.add_row("Ignore quick keystrokes", "A key counts only after it was held this long", self.slow)
        self.slow.activated.connect(lambda _i: self.change({("keyboard", "slow_keys_ms"): self.slow.currentData()}))
        self.bounce = combo(((label, ms) for ms, label in BOUNCE_KEYS), width=160)
        self.bounce.setAccessibleName("Ignore unintended keystrokes")
        self.filter_row.add_row("Ignore unintended keystrokes", "A key pressed again this soon after it was "
                                "released does not count", self.bounce)
        self.bounce.activated.connect(lambda _i: self.change({("keyboard", "bounce_keys_ms"): self.bounce.currentData()}))
        self._opened = False

    def show_state(self, snapshot: cc.Snapshot) -> None:
        sticky, filtering = snapshot.get("keyboard", "sticky_keys"), snapshot.get("keyboard", "filter_keys")
        self.sticky.setChecked(sticky)
        self.lock.setChecked(snapshot.get("keyboard", "sticky_keys_lock"))
        self.lock.setEnabled(sticky)
        self.filter.setChecked(filtering)
        for box, key in ((self.slow, "slow_keys_ms"), (self.bounce, "bounce_keys_ms")):
            value = snapshot.get("keyboard", key)
            select(box, value, seconds_text(value))
            box.setEnabled(filtering)
        if not self._opened:
            self._opened = True
            self.sticky_row.set_expanded(sticky, animate=False)
            self.filter_row.set_expanded(filtering, animate=False)


class OnScreenKeyboardSection(ConfigSection):
    """The shell's on-screen keyboard: a keyboard at the bottom of the screen that is typed on with the pointer or
    with fingers ([accessibility] on_screen_keyboard). The switch shows it now and from sign-in on; Super+Ctrl+O,
    its own key and the taskbar's keyboard button show and hide it in between, which the switch does not follow."""

    page = "accessibility-keyboard"
    title = "On-screen keyboard"
    order = 20
    keywords = ("on-screen keyboard", "onscreen keyboard", "screen keyboard", "virtual keyboard", "touch keyboard",
                "touch screen", "tablet", "type with the mouse", "type with the pointer", "osk", "keyboard button")
    reports_files = True

    def build(self) -> None:
        self.keyboard = self.toggle(
            "On-screen keyboard", "A keyboard at the bottom of the screen, for typing with the pointer or on a touch "
            "screen. It is there when you sign in; Super+Ctrl+O and the keyboard button on the taskbar hide it and "
            "bring it back", "input-keyboard-symbolic", "accessibility", "on_screen_keyboard")
        self.note = self.add(fluent.Label(
            "The keyboard types what your keyboard layout types and works with shortcuts. It shows no text and keeps "
            "nothing you type. With this on, it also comes with the lock screen when you unlock; on the lock screen "
            "and the sign-in screen a touch or the keyboard button there shows it for anyone.",
            "caption", tone="secondary"))
        self.note.setWordWrap(True)
        self.note.setContentsMargins(4, 6, 4, 2)

    def show_state(self, snapshot: cc.Snapshot) -> None:
        self.keyboard.setChecked(snapshot.get("accessibility", "on_screen_keyboard"))


SECTIONS = (TextSizeSection, VisualEffectsSection, ColourFiltersSection, MagnifierSection, ContrastThemesSection,
            NarratorSection, KeyboardAccessSection, OnScreenKeyboardSection)
