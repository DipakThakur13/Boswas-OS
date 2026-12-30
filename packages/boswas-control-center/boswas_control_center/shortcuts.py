"""The desktop's keyboard shortcuts as Settings shows and changes them (standard library only, no Qt).

boswas-compositor reads them from the ``[shortcuts]`` table of its
configuration (boswas-compositor(1), SHORTCUTS): an action name and up to
four key combinations, written ``Super+E`` or ``Ctrl+Alt+T``. This module
mirrors the compositor's rules (crates/boswas-compositor/src/shortcuts.rs);
tests/test_shortcuts.py checks both against the shipped defaults file.

    ACTIONS                      every action: id, label, group, defaults, reserved
    parse(text) -> Combo         raises ValueError for what the compositor cannot read
    Combo.text                   the written form ("Super+Shift+S")
    unusable(combo)              why a combination can never be a shortcut (None when it can)
    resolve(values, ranks)       the combinations in use, after the conflict rules
    assignment(bindings, action, combo)
                                 what to write so that ``combo`` runs ``action`` and nothing else

The rules:
  * lock (Super+L) and security_options (Ctrl+Alt+Del) cannot be changed;
    their combinations belong to them alone.
  * Super on its own (Start), Super+1 to 9 with or without Shift (the
    taskbar), Alt+Tab and Alt+Shift+Tab (the window switcher) and
    Ctrl+Alt+F1 to F12 (the other screens) are fixed and cannot be taken.
  * A combination needs Super, Ctrl or Alt, except function keys, Print,
    Pause and Scroll Lock.
  * One combination, one action: when two actions name it, the action set in
    the more specific file keeps it (user over administrator over the shipped
    defaults over the built-in table), then the one earlier in ACTIONS.
"""

from __future__ import annotations

from dataclasses import dataclass

SUPER, CTRL, ALT, SHIFT = 1, 2, 4, 8
MAX_COMBOS = 4
_MODIFIERS = ((SUPER, "Super"), (CTRL, "Ctrl"), (ALT, "Alt"), (SHIFT, "Shift"))
_MODIFIER_NAMES = {"super": SUPER, "win": SUPER, "windows": SUPER, "logo": SUPER, "ctrl": CTRL, "control": CTRL,
                   "alt": ALT, "shift": SHIFT}

# Keys other than letters, digits and F1-F24: (written name, aliases). The same list as the compositor's.
NAMED_KEYS = (
    ("Left", ()), ("Right", ()), ("Up", ()), ("Down", ()), ("Home", ()), ("End", ()),
    ("PageUp", ("Prior", "Page_Up")), ("PageDown", ("Next", "Page_Down")), ("Insert", ("Ins",)),
    ("Delete", ("Del",)), ("Backspace", ("BackSpace",)), ("Tab", ()), ("Space", ()), ("Enter", ("Return",)),
    ("Esc", ("Escape",)), ("Print", ("PrintScreen", "PrtSc")), ("Pause", ("Break",)),
    ("ScrollLock", ("Scroll_Lock",)), ("Menu", ()), ("Period", (".",)), ("Comma", (",",)),
    ("Semicolon", (";",)), ("Slash", ("/",)), ("Backslash", ("\\",)), ("Minus", ("-",)), ("Equal", ("=",)),
    ("Plus", ()), ("BracketLeft", ("[",)), ("BracketRight", ("]",)), ("Apostrophe", ("'",)), ("Grave", ("`",)),
    ("KeypadPlus", ("KP_Add",)), ("KeypadMinus", ("KP_Subtract",)), ("KeypadEnter", ("KP_Enter",)),
    ("KeypadDelete", ("KP_Delete",)), ("KeypadHome", ("KP_Home",)),
)
_NAMES = {}
for _name, _aliases in NAMED_KEYS:
    for _spelling in (_name, *_aliases):
        _NAMES[_spelling.lower()] = _name
# How a key is shown to people where its written name is not what the keycap says.
KEY_LABELS = {"Period": ".", "Comma": ",", "Semicolon": ";", "Slash": "/", "Backslash": "\\",
              "Equal": "=", "BracketLeft": "[", "BracketRight": "]", "Apostrophe": "'", "Grave": "`",
              "KeypadPlus": "Num Plus", "KeypadMinus": "Num Minus", "KeypadEnter": "Num Enter",
              "KeypadDelete": "Num Del", "KeypadHome": "Num Home", "PageUp": "Page Up", "PageDown": "Page Down",
              "ScrollLock": "Scroll Lock"}
_STAND_ALONE = {f"F{n}" for n in range(1, 25)} | {"Print", "Pause", "ScrollLock"}


def key_name(name: str) -> str | None:
    """The written name of a key (any case, or an alias); None for keys a shortcut cannot end in."""
    name = name.strip()
    if len(name) == 1 and name.isascii() and name.isalnum():
        return name.upper()
    if name[:1] in ("F", "f") and name[1:].isdigit() and not name[1:].startswith("0") and 1 <= int(name[1:]) <= 24:
        return f"F{int(name[1:])}"
    return _NAMES.get(name.lower())


@dataclass(frozen=True, order=True)
class Combo:
    mods: int
    key: str               # the written name of the key

    @property
    def text(self) -> str:
        return "+".join([name for bit, name in _MODIFIERS if self.mods & bit] + [self.key])

    @property
    def label(self) -> str:
        """For people: ``Super+.`` shows the keycap, ``Num +`` the keypad."""
        return "+".join([name for bit, name in _MODIFIERS if self.mods & bit] + [KEY_LABELS.get(self.key, self.key)])


def parse(text: object) -> Combo:
    """``Super+Shift+S`` as a Combo; ValueError (with words for the user) for anything the compositor cannot read."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("A key combination is written like Super+E.")
    if len(text) > 128:
        raise ValueError("That is too long for a key combination.")
    *modifiers, key = [part.strip() for part in text.split("+")]
    mods = 0
    for modifier in modifiers:
        bit = _MODIFIER_NAMES.get(modifier.lower())
        if bit is None:
            raise ValueError(f"{modifier!r} is not Super, Ctrl, Alt or Shift.")
        if mods & bit:
            raise ValueError("A modifier is named twice.")
        mods |= bit
    name = key_name(key)
    if name is None:
        raise ValueError(f"{key!r} is not a key a shortcut can use.")
    return Combo(mods, name)


def unusable(combo: Combo) -> str | None:
    """Why ``combo`` can never be a shortcut of its own (a sentence), or None."""
    if not combo.mods & (SUPER | CTRL | ALT) and combo.key not in _STAND_ALONE:
        return "A shortcut needs Super, Ctrl or Alt (only function keys, Print, Pause and Scroll " \
               "Lock work alone)."
    if combo.key in tuple("123456789") and combo.mods in (SUPER, SUPER | SHIFT):
        return "Super+1 to Super+9 open the apps on the taskbar."
    if combo.key == "Tab" and combo.mods in (ALT, ALT | SHIFT):
        return "Alt+Tab switches between windows."
    if (combo.key in {f"F{n}" for n in range(1, 13)} and combo.mods & (CTRL | ALT) == CTRL | ALT
            and not combo.mods & SUPER):
        return "Ctrl+Alt+F1 to F12 switch to the other screens."
    return None


@dataclass(frozen=True)
class Action:
    id: str
    label: str
    group: str
    defaults: tuple[str, ...]
    reserved: bool = False


WINDOWS, DESKTOPS, START, APPS, SCREENSHOTS, ACCESSIBILITY, SECURITY = (
    "Windows", "Desktops", "Start, taskbar and flyouts", "Apps", "Screenshots", "Accessibility", "Security")
GROUPS = (WINDOWS, DESKTOPS, START, APPS, SCREENSHOTS, ACCESSIBILITY, SECURITY)

# In the compositor's order (its conflict rule depends on it).
ACTIONS = (
    Action("lock", "Lock the device", SECURITY, ("Super+L",), True),
    Action("security_options", "Security options (lock, sign out, switch user, Task Manager)", SECURITY,
           ("Ctrl+Alt+Delete", "Ctrl+Alt+KeypadDelete"), True),
    Action("screen_reader", "Turn Narrator on or off", ACCESSIBILITY, ("Super+Ctrl+Enter", "Super+Ctrl+KeypadEnter")),
    Action("capture_screen", "Capture the whole screen", SCREENSHOTS, ("Print",)),
    Action("capture_region", "Capture part of the screen", SCREENSHOTS, ("Shift+Print", "Super+Shift+S")),
    Action("close_window", "Close the window", WINDOWS, ("Alt+F4",)),
    Action("window_menu", "Open the window's menu", WINDOWS, ("Alt+Space",)),
    Action("fullscreen", "Full screen", WINDOWS, ("F11", "Super+F11")),
    Action("snap_up", "Maximize the window", WINDOWS, ("Super+Up",)),
    Action("snap_down", "Restore or minimize the window", WINDOWS, ("Super+Down",)),
    Action("snap_left", "Snap the window to the left", WINDOWS, ("Super+Left",)),
    Action("snap_right", "Snap the window to the right", WINDOWS, ("Super+Right",)),
    Action("stretch_up", "Stretch the window to the top and bottom of the screen", WINDOWS, ("Super+Shift+Up",)),
    Action("stretch_down", "Undo the stretch, or minimize", WINDOWS, ("Super+Shift+Down",)),
    Action("move_to_left_monitor", "Move the window to the monitor on the left", WINDOWS, ("Super+Shift+Left",)),
    Action("move_to_right_monitor", "Move the window to the monitor on the right", WINDOWS, ("Super+Shift+Right",)),
    Action("show_desktop", "Show the desktop", WINDOWS, ("Super+D",)),
    Action("minimize_all", "Minimize all windows", WINDOWS, ("Super+M",)),
    Action("restore_minimized", "Restore minimized windows", WINDOWS, ("Super+Shift+M",)),
    Action("minimize_others", "Minimize all but the active window", WINDOWS, ("Super+Home", "Super+KeypadHome")),
    Action("task_view", "Task View", DESKTOPS, ("Super+Tab", "Super+Shift+Tab")),
    Action("previous_desktop", "Go to the previous desktop", DESKTOPS, ("Super+Ctrl+Left",)),
    Action("next_desktop", "Go to the next desktop", DESKTOPS, ("Super+Ctrl+Right",)),
    Action("new_desktop", "Add a desktop", DESKTOPS, ("Super+Ctrl+D",)),
    Action("close_desktop", "Close the desktop", DESKTOPS, ("Super+Ctrl+F4",)),
    Action("search", "Search", START, ("Super+S",)),
    Action("run", "Run", START, ("Super+R",)),
    Action("quick_links", "Quick link menu", START, ("Super+X",)),
    Action("quick_settings", "Quick settings", START, ("Super+A",)),
    Action("notifications", "Notifications", START, ("Super+N",)),
    Action("calendar", "Calendar", START, ("Super+Alt+D",)),
    Action("widgets", "Widgets", START, ("Super+W",)),
    Action("focus_taskbar", "Go to the apps on the taskbar", START, ("Super+T",)),
    Action("focus_tray", "Go to the taskbar corner", START, ("Super+B",)),
    Action("clipboard", "Clipboard history", START, ("Super+V",)),
    Action("emoji", "Emoji and symbols", START, ("Super+Period", "Super+Semicolon")),
    Action("next_layout", "Next keyboard layout", START, ("Super+Space",)),
    Action("project", "Project to a second screen", START, ("Super+P",)),
    Action("files", "Open Files", APPS, ("Super+E",)),
    Action("settings", "Open Settings", APPS, ("Super+I",)),
    Action("accessibility_settings", "Open the accessibility settings", ACCESSIBILITY, ("Super+U",)),
    Action("terminal", "Open Terminal", APPS, ("Ctrl+Alt+T",)),
    Action("task_manager", "Open Task Manager", APPS, ("Ctrl+Shift+Esc",)),
    Action("zoom_in", "Magnifier: zoom in", ACCESSIBILITY,
           ("Super+Plus", "Super+Equal", "Super+KeypadPlus", "Super+Shift+Equal")),
    Action("zoom_out", "Magnifier: zoom out", ACCESSIBILITY, ("Super+Minus", "Super+KeypadMinus")),
    Action("zoom_off", "Magnifier: turn off", ACCESSIBILITY, ("Super+Esc",)),
    Action("color_filter", "Colour filter on or off", ACCESSIBILITY, ("Super+Ctrl+C",)),
    Action("on_screen_keyboard", "On-screen keyboard: show or hide", ACCESSIBILITY, ("Super+Ctrl+O",)),
)
BY_ID = {action.id: action for action in ACTIONS}

# The shortcuts that are not single actions and keep their keys.
FIXED = (
    ("Super", "Open Start"),
    ("Super+1 … Super+9", "Open the app pinned at that place on the taskbar (with Shift: a new window)"),
    ("Alt+Tab", "Switch between windows (Alt+Shift+Tab goes back)"),
    ("Ctrl+Alt+F1 … F12", "Switch to another screen"),
)


def combos(texts: object) -> list[Combo]:
    """The combinations of a configuration value (a string or a list of strings), as the compositor reads them:
    what cannot be read is left out, at most MAX_COMBOS, each once."""
    if isinstance(texts, str):
        texts = [texts] if texts.strip() else []
    out: list[Combo] = []
    for text in texts if isinstance(texts, (list, tuple)) else ():
        try:
            combo = parse(text)
        except ValueError:
            continue
        if combo not in out and len(out) < MAX_COMBOS:
            out.append(combo)
    return out


def tidy(action_id: str, value: object) -> list[str]:
    """A value as the compositor uses it for one action, before conflicts: readable, usable combinations."""
    action = BY_ID[action_id]
    if action.reserved:
        return list(action.defaults)
    return [combo.text for combo in combos(value) if unusable(combo) is None]


def check(action_id: str, value: object) -> list[str]:
    """``value`` as Settings writes it (a list of written combinations); ValueError when it cannot be used."""
    action = BY_ID.get(action_id)
    if action is None:
        raise ValueError(f"{action_id!r} is not a shortcut of the desktop.")
    if isinstance(value, str):
        value = [value] if value.strip() else []
    if not isinstance(value, (list, tuple)) or len(value) > MAX_COMBOS:
        raise ValueError(f"A shortcut has at most {MAX_COMBOS} key combinations.")
    written: list[str] = []
    for text in value:
        combo = parse(text)
        why = unusable(combo)
        if why:
            raise ValueError(why)
        if combo.text not in written:
            written.append(combo.text)
    if action.reserved and written != list(action.defaults):
        raise ValueError(f"{action.label} keeps its shortcut ({action.defaults[0]}).")
    return written


def accepts(value: object) -> bool:
    """Whether the compositor can read the value at all (a string or a list of strings)."""
    return isinstance(value, str) or (isinstance(value, list) and all(isinstance(item, str) for item in value))


# Which file set a value: the more specific wins a conflict (built-in 0, shipped 1, administrator 2, user 3).
RANKS = {"built-in": 0, "defaults": 1, "system": 2, "user": 3}


def resolve(values: dict[str, list[str]], ranks: dict[str, int] | None = None) -> dict[str, list[str]]:
    """The combinations in use: ``values`` maps action ids to tidy values; ``ranks`` to RANKS values (missing: 1
    for an action in ``values``, 0 for one that is not)."""
    ranks = ranks or {}
    wanted: dict[str, list[str]] = {}
    rank: dict[str, int] = {}
    for action in ACTIONS:
        if action.id in values:
            wanted[action.id] = tidy(action.id, values[action.id])
            rank[action.id] = 1000 if action.reserved else ranks.get(action.id, 1)
        else:
            wanted[action.id] = list(action.defaults)
            rank[action.id] = 1000 if action.reserved else 0
    order = sorted(range(len(ACTIONS)), key=lambda index: (-rank[ACTIONS[index].id], index))
    taken: dict[str, str] = {}
    result: dict[str, list[str]] = {action.id: [] for action in ACTIONS}
    for index in order:
        action = ACTIONS[index]
        for text in wanted[action.id]:
            if text not in taken:
                taken[text] = action.id
                result[action.id].append(text)
    return result


def in_use(snapshot) -> dict[str, list[str]]:
    """The combinations in use according to a compositorconfig.Snapshot (its ``get`` and ``source``)."""
    values = {action.id: snapshot.get("shortcuts", action.id) for action in ACTIONS}
    ranks = {action.id: RANKS.get(snapshot.source("shortcuts", action.id), 3) for action in ACTIONS}
    return resolve(values, ranks)


def holder(bindings: dict[str, list[str]], combo: Combo) -> str | None:
    """The action that has ``combo`` now, if any."""
    for action_id, texts in bindings.items():
        if combo.text in texts:
            return action_id
    return None


def assignment(bindings: dict[str, list[str]], action_id: str, combo: Combo) -> dict[str, list[str]]:
    """What to write so that ``combo`` is the one shortcut of ``action_id``: the action itself and, when another
    action has the combination, that action without it. ValueError when it cannot be done."""
    action = BY_ID[action_id]
    if action.reserved:
        raise ValueError(f"{action.label} keeps its shortcut ({action.defaults[0]}).")
    why = unusable(combo)
    if why:
        raise ValueError(why)
    other = holder(bindings, combo)
    if other is not None and other != action_id and BY_ID[other].reserved:
        raise ValueError(f"{combo.label} is reserved for “{BY_ID[other].label}”.")
    changes = {action_id: [combo.text]}
    if other is not None and other != action_id:
        changes[other] = [text for text in bindings[other] if text != combo.text]
    return changes
