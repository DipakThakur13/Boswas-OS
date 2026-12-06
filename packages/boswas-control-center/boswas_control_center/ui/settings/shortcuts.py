"""Accessibility > Keyboard shortcuts: every shortcut of the desktop, and changing it.

Page "keyboard-shortcuts":
  Keyboard shortcuts  every action of [shortcuts] (shortcuts.ACTIONS) in its
                      group, with the combinations in use. "Change" records
                      new keys: the compositor's ``capture-keys`` hands over
                      the next combination as [shortcuts] writes it (so
                      Super+E is recorded rather than run); without a
                      running desktop the dialog reads the keys itself. A
                      combination another action has moves here when it is
                      saved (both actions are written, so the files never
                      conflict); one that can never be a shortcut, and the
                      reserved Super+L and Ctrl+Alt+Del, are refused with
                      the reason. "Reset" goes back to the default (taking
                      it back from an action that has it now), "Reset all"
                      removes every change. Actions without a shortcut
                      because another action took theirs say so.
  Fixed shortcuts     Super, Super+1 to 9, Alt+Tab and Ctrl+Alt+F1 to F12,
                      which keep their keys.
"""

from __future__ import annotations

import boswas_fluent as fluent
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ... import compositorconfig as cc
from ... import shortcuts as sc
from .display import ConfigSection

RECORD_SECONDS = 15

# Qt keys to the names [shortcuts] writes; symbols typed with Shift on a US keyboard name their key.
_QT_KEYS = {
    Qt.Key.Key_Left: "Left", Qt.Key.Key_Right: "Right", Qt.Key.Key_Up: "Up", Qt.Key.Key_Down: "Down",
    Qt.Key.Key_Home: "Home", Qt.Key.Key_End: "End", Qt.Key.Key_PageUp: "PageUp", Qt.Key.Key_PageDown: "PageDown",
    Qt.Key.Key_Insert: "Insert", Qt.Key.Key_Delete: "Delete", Qt.Key.Key_Backspace: "Backspace",
    Qt.Key.Key_Tab: "Tab", Qt.Key.Key_Backtab: "Tab", Qt.Key.Key_Space: "Space", Qt.Key.Key_Return: "Enter",
    Qt.Key.Key_Enter: "KeypadEnter", Qt.Key.Key_Escape: "Esc", Qt.Key.Key_Print: "Print",
    Qt.Key.Key_Pause: "Pause", Qt.Key.Key_ScrollLock: "ScrollLock", Qt.Key.Key_Menu: "Menu",
    Qt.Key.Key_Period: "Period", Qt.Key.Key_Comma: "Comma", Qt.Key.Key_Semicolon: "Semicolon",
    Qt.Key.Key_Slash: "Slash", Qt.Key.Key_Backslash: "Backslash", Qt.Key.Key_Minus: "Minus",
    Qt.Key.Key_Equal: "Equal", Qt.Key.Key_Plus: "Plus", Qt.Key.Key_BracketLeft: "BracketLeft",
    Qt.Key.Key_BracketRight: "BracketRight", Qt.Key.Key_Apostrophe: "Apostrophe", Qt.Key.Key_QuoteLeft: "Grave",
    Qt.Key.Key_Exclam: "1", Qt.Key.Key_At: "2", Qt.Key.Key_NumberSign: "3", Qt.Key.Key_Dollar: "4",
    Qt.Key.Key_Percent: "5", Qt.Key.Key_AsciiCircum: "6", Qt.Key.Key_Ampersand: "7", Qt.Key.Key_Asterisk: "8",
    Qt.Key.Key_ParenLeft: "9", Qt.Key.Key_ParenRight: "0", Qt.Key.Key_Underscore: "Minus",
    Qt.Key.Key_Colon: "Semicolon", Qt.Key.Key_Less: "Comma", Qt.Key.Key_Greater: "Period",
    Qt.Key.Key_Question: "Slash", Qt.Key.Key_Bar: "Backslash", Qt.Key.Key_BraceLeft: "BracketLeft",
    Qt.Key.Key_BraceRight: "BracketRight", Qt.Key.Key_QuoteDbl: "Apostrophe", Qt.Key.Key_AsciiTilde: "Grave",
}
_QT_KEYPAD = {Qt.Key.Key_Plus: "KeypadPlus", Qt.Key.Key_Minus: "KeypadMinus", Qt.Key.Key_Enter: "KeypadEnter",
              Qt.Key.Key_Delete: "KeypadDelete", Qt.Key.Key_Home: "KeypadHome"}
_QT_MODIFIER_KEYS = {Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_Super_L,
                     Qt.Key.Key_Super_R, Qt.Key.Key_AltGr, Qt.Key.Key_CapsLock, Qt.Key.Key_NumLock,
                     Qt.Key.Key_Hyper_L, Qt.Key.Key_Hyper_R}


def combo_from_qt(key: int, modifiers) -> sc.Combo | None:
    """The combination of a Qt key event; None for a modifier on its own or a key a shortcut cannot use."""
    key = Qt.Key(key)
    if key in _QT_MODIFIER_KEYS:
        return None
    mods = 0
    for flag, bit in ((Qt.KeyboardModifier.MetaModifier, sc.SUPER), (Qt.KeyboardModifier.ControlModifier, sc.CTRL),
                      (Qt.KeyboardModifier.AltModifier, sc.ALT), (Qt.KeyboardModifier.ShiftModifier, sc.SHIFT)):
        if modifiers & flag:
            mods |= bit
    name = None
    if modifiers & Qt.KeyboardModifier.KeypadModifier:
        name = _QT_KEYPAD.get(key)
    if name is None and key == Qt.Key.Key_Plus and mods & sc.SHIFT:
        name = "Equal"                     # Shift and the = key
    if name is None:
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z or Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            name = chr(int(key))
        elif Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
            name = f"F{int(key) - int(Qt.Key.Key_F1) + 1}"
        else:
            name = _QT_KEYS.get(key)
    return sc.Combo(mods, name) if name else None


def keys_text(texts: list[str]) -> str:
    """Combinations as people read them: ``Super+. or Super+;`` (two at most, then how many more); ``None``
    when there are none."""
    labels = []
    for text in texts:
        try:
            labels.append(sc.parse(text).label)
        except ValueError:
            continue
    if not labels:
        return "None"
    if len(labels) > 2:
        return f"{labels[0]} or {labels[1]} (and {len(labels) - 2} more)"
    return " or ".join(labels)


def record(control: object, seconds: int = RECORD_SECONDS) -> dict:
    """The next combination, from the desktop (``capture-keys``); raises cc.ControlError without one."""
    if isinstance(control, cc.Control):
        control = cc.Control(control.environ, path=control.path, timeout=seconds + 5.0)
    answer = control.request("capture-keys", seconds=seconds)
    return answer if isinstance(answer, dict) else {"cancelled": True}


def reset(bindings: dict[str, list[str]], action_id: str) -> dict[str, list[str] | None]:
    """What to write so that ``action_id`` has its defaults again: its own setting removed, and its default
    combinations taken back from the actions that have them now."""
    changes: dict[str, list[str] | None] = {action_id: None}
    for text in sc.BY_ID[action_id].defaults:
        other = sc.holder(bindings, sc.parse(text))
        if other is not None and other != action_id and not sc.BY_ID[other].reserved:
            current = changes[other] if other in changes else bindings[other]
            remaining = [t for t in (current or []) if t != text]
            changes[other] = remaining
    return changes


class RecordDialog(fluent.ContentDialog):
    """Press the new keys: shows what was pressed, whether it can be used, and whose it is now."""

    def __init__(self, parent: QWidget, action: sc.Action, bindings: dict[str, list[str]],
                 control: object) -> None:
        super().__init__(parent, f"Shortcut for “{action.label}”",
                         "Press the keys you want to use, for example Super and a letter. "
                         "Esc cancels.", primary="Save", secondary="No shortcut", close="Cancel")
        self.action = action
        self.bindings = bindings
        self.control = control
        self.combo: sc.Combo | None = None
        self.listening = False
        self._generation = 0
        self.keys = fluent.Label("…", "title", self)
        self.keys.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.keys.setAccessibleName("Keys pressed")
        # Without a desktop to record them, the keys come to this label.
        self.keys.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.local = False
        self.content_layout.addWidget(self.keys)
        self.problem = fluent.InfoBar("info", parent=self, closable=False)
        self.problem.hide()
        self.content_layout.addWidget(self.problem)
        self.record_again = fluent.Button("Record again", self)
        self.record_again.setAccessibleName("Record other keys")
        self.content_layout.addWidget(self.record_again, 0, Qt.AlignmentFlag.AlignLeft)
        self.record_again.clicked.connect(self.listen)
        self.primary_button.setEnabled(False)
        self.keys.installEventFilter(self)

    def relayout(self) -> None:
        """Make the card fit what it shows now (a message appeared or went)."""
        if self.is_open():
            QTimer.singleShot(0, lambda: self.is_open() and self._place())

    # --- recording ---
    def listen(self) -> None:
        """Wait for keys: from the desktop when it runs, else from this dialog's own key events."""
        self._generation += 1
        generation = self._generation
        self.combo = None
        self.listening = True
        self.keys.setText("Waiting for keys…")
        self.problem.hide()
        self.relayout()
        self.primary_button.setEnabled(False)
        self.record_again.setEnabled(False)
        self.local = False
        self.keys.setFocus()

        def done(answer: dict) -> None:
            if generation != self._generation or not self.is_open():
                return
            self.listening = False
            self.record_again.setEnabled(True)
            if answer.get("cancelled"):
                if answer.get("why") is None:      # Esc: the person cancelled
                    self.reject()
                else:
                    self.keys.setText("…")
                    self.problem.show_message("info", "No keys were recorded. Choose Record again to try again.")
                    self.relayout()
                return
            text = answer.get("keys")
            if not isinstance(text, str):
                self.show_problem(None, "That key cannot be part of a shortcut.")
                return
            try:
                self.shown(sc.parse(text))
            except ValueError as exc:
                self.show_problem(None, str(exc))

        def failed(_exc: Exception) -> None:
            if generation == self._generation and self.is_open():
                self.keys.setText("Press the keys now")     # no desktop to record them: this dialog reads them
                self.local = True

        fluent.run_in_thread(lambda: record(self.control), on_done=done, on_error=failed)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and self.listening and self.local and self.is_open():
            if event.key() == Qt.Key.Key_Escape and event.modifiers() == Qt.KeyboardModifier.NoModifier:
                self.reject()
                return True
            combo = combo_from_qt(event.key(), event.modifiers())
            if combo is not None:
                self.listening = False
                self.record_again.setEnabled(True)
                self.shown(combo)
            return True
        return super().eventFilter(obj, event)

    # --- what was pressed ---
    def show_problem(self, combo: sc.Combo | None, text: str) -> None:
        self.keys.setText(combo.label if combo else "…")
        self.problem.show_message("warning", text)
        self.primary_button.setEnabled(False)
        self.relayout()

    def shown(self, combo: sc.Combo) -> None:
        """Show ``combo`` and whether Save can take it."""
        why = sc.unusable(combo)
        if why:
            return self.show_problem(combo, why)
        other = sc.holder(self.bindings, combo)
        if other is not None and sc.BY_ID[other].reserved:
            return self.show_problem(combo, f"{combo.label} is reserved for “{sc.BY_ID[other].label}”.")
        self.combo = combo
        self.keys.setText(combo.label)
        if other is not None and other != self.action.id:
            self.problem.show_message("warning", f"{combo.label} is the shortcut of “{sc.BY_ID[other].label}”. "
                                      "Saving moves it here, and that action keeps its other shortcuts only.")
        else:
            self.problem.hide()
        self.primary_button.setEnabled(True)
        self.set_default("primary")
        self.relayout()

    def changes(self) -> dict[str, list[str]]:
        """What Save writes."""
        return sc.assignment(self.bindings, self.action.id, self.combo) if self.combo else {}


class ShortcutRow(QWidget):
    """The keys of one action and its buttons (the trailing control of a row)."""

    def __init__(self, action: sc.Action, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.action = action
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.keys = fluent.Label("", "body-strong", self)
        self.keys.setAccessibleName(f"Shortcut of {action.label}")
        layout.addWidget(self.keys)
        self.change = fluent.Button("Change", self)
        self.change.setAccessibleName(f"Change the shortcut of {action.label}")
        self.reset = fluent.Button("Reset", self, subtle=True)
        self.reset.setAccessibleName(f"Reset the shortcut of {action.label}")
        layout.addWidget(self.reset)
        layout.addWidget(self.change)
        if action.reserved:
            self.change.hide()
            self.reset.hide()


class KeyboardShortcutsSection(ConfigSection):
    page = "keyboard-shortcuts"
    title = "Keyboard shortcuts"
    order = 10
    keywords = ("keyboard shortcuts", "shortcut", "hotkey", "key combination", "keys", "change shortcut",
                "super key", "logo key", "reset shortcuts")
    reports_files = True

    def build(self) -> None:
        self.reset_all = fluent.Button("Reset all")
        self.reset_all.setAccessibleName("Reset all keyboard shortcuts")
        self.card("Your keyboard shortcuts", "Change the keys of a shortcut, or go back to the default shortcuts",
                  "input-keyboard-symbolic", self.reset_all)
        self.reset_all.clicked.connect(self._reset_all)
        self.items: dict[str, tuple[fluent.SettingsCard, ShortcutRow]] = {}
        self.groups: dict[str, fluent.SettingsExpander] = {}
        for group in sc.GROUPS:
            expander = self.add(fluent.SettingsExpander(group, "", "input-keyboard-symbolic", None, self,
                                                        expanded=True))
            self.groups[group] = expander
            for action in (a for a in sc.ACTIONS if a.group == group):
                row = ShortcutRow(action)
                card = expander.add_row(action.label, "", row)
                row.change.clicked.connect(lambda _=False, a=action: self._change(a))
                row.reset.clicked.connect(lambda _=False, a=action: self._reset(a))
                self.items[action.id] = (card, row)
        fixed = self.add(fluent.SettingsExpander("Shortcuts that cannot be changed", "", "changes-prevent-symbolic",
                                                 None, self))
        for keys, what in sc.FIXED:
            label = fluent.Label(keys, "body-strong")
            fixed.add_row(what, "", label)
        self.bindings: dict[str, list[str]] = {}
        self.dialog: RecordDialog | None = None

    def load(self) -> object:
        snapshot = self.config.snapshot()
        return snapshot, sc.in_use(snapshot)

    def show_state(self, state: object) -> None:
        snapshot, bindings = state
        self.bindings = bindings
        changed_any = False
        for action_id, (card, row) in self.items.items():
            action = sc.BY_ID[action_id]
            texts = bindings[action_id]
            row.keys.setText(keys_text(texts))
            changed = texts != list(action.defaults)
            changed_any = changed_any or changed
            row.reset.setVisible(changed and not action.reserved)
            note = ""
            if action.reserved:
                note = "Always this shortcut"
            elif not texts:
                takers = [sc.BY_ID[holder].label for holder in
                          (sc.holder(bindings, sc.parse(text)) for text in action.defaults) if holder]
                note = f"Its keys are used by “{takers[0]}”" if takers else "No shortcut"
            elif changed:
                note = f"Default: {keys_text(list(action.defaults))}"
            card.set_description(note)
        self.reset_all.setEnabled(changed_any)

    # --- changing ---
    def _change(self, action: sc.Action) -> None:
        if self.busy or action.reserved:
            return
        dialog = RecordDialog(self, action, dict(self.bindings), self.config.control)
        self.dialog = dialog

        def finished(result) -> None:
            self.dialog = None
            if result == fluent.ContentDialog.Result.PRIMARY:
                changes = dialog.changes()
                if changes:
                    self.change({("shortcuts", action_id): keys for action_id, keys in changes.items()})
            elif result == fluent.ContentDialog.Result.SECONDARY:
                self.change({("shortcuts", action.id): []})
            dialog.deleteLater()
        dialog.finished.connect(finished)
        dialog.open()
        dialog.listen()

    def _reset(self, action: sc.Action) -> None:
        if not action.reserved:
            self.change({("shortcuts", action_id): keys for action_id, keys in reset(self.bindings, action.id).items()})

    def _reset_all(self) -> None:
        self.change({("shortcuts", action.id): None for action in sc.ACTIONS if not action.reserved})


SECTIONS = (KeyboardShortcutsSection,)
