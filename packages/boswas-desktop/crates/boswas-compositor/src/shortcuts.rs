//! Keyboard shortcuts: which key combination runs which action
//! (`[shortcuts]` of the configuration).
//!
//! Every action the compositor runs from a key combination has a name
//! (`files`, `task_view`, `zoom_in`, ...) and up to four combinations,
//! written `Super+E`, `Ctrl+Alt+T` or `Print`:
//!
//! ```toml
//! [shortcuts]
//! files = "Super+F"                 # one combination
//! zoom_in = ["Super+Equal", "Super+KeypadPlus"]
//! widgets = []                      # no shortcut
//! ```
//!
//! [`TABLE`] holds the actions and their default combinations, the ones
//! Windows uses. The rules, which Settings' editor follows as well:
//!
//! * `lock` (Super+L) and `security_options` (Ctrl+Alt+Del) cannot be
//!   changed, and their combinations cannot be given to anything else.
//! * The families that are not single actions keep their keys and cannot
//!   be taken either: Super on its own (Start), Super+1 to 9 with and
//!   without Shift (the taskbar's applications), Alt+Tab and Alt+Shift+Tab
//!   (the window switcher) and Ctrl+Alt+F1 to F12 (the other screens).
//! * A combination needs Super, Ctrl or Alt, except for a function key,
//!   Print, Pause or Scroll Lock: anything else would take a key away from
//!   typing.
//! * A combination belongs to one action. When two actions name the same
//!   one, the action set in the more specific file keeps it (the user's
//!   file over the administrator's over the shipped defaults; the built-in
//!   defaults count least); between actions of the same file, the one
//!   earlier in [`TABLE`]. The other loses it (with a warning), so a
//!   hand-edited file never makes one key run two actions. Settings'
//!   editor writes both actions, so its files never conflict.
//!
//! `[screen_reader] shortcut` and `[color_filter] shortcut` stay the
//! switches that turn those two shortcuts on and off (Settings' Narrator
//! and Colour filters pages); `[shortcuts] screen_reader` and
//! `color_filter` choose their keys. The screen reader's combination works
//! on the lock screen too, and the screen reader can never grab it.
//!
//! An unknown action name, or a value that is neither a string nor a list
//! of strings, makes the whole file invalid, as an unknown key anywhere in
//! the configuration does. A combination that cannot be read, is reserved
//! or is taken is dropped with a warning.

use std::collections::BTreeMap;

use serde::Deserialize;
use smithay::input::keyboard::{keysyms, ModifiersState};

use crate::input::{Action, Direction, Zoom};

pub const SUPER: u8 = 1;
pub const CTRL: u8 = 2;
pub const ALT: u8 = 4;
pub const SHIFT: u8 = 8;

/// Combinations one action may have.
pub const MAX_COMBOS: usize = 4;

/// A key combination: modifiers and the key's (unshifted, lower-case)
/// keysym.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Combo {
    pub mods: u8,
    pub key: u32,
}

/// The keys a combination may end in, other than letters, digits and
/// F1 to F24: the name used in the configuration and the keysym. Names are
/// read without regard to case; the aliases after them are accepted too.
const NAMED_KEYS: &[(&str, u32, &[&str])] = &[
    ("Left", keysyms::KEY_Left, &[]),
    ("Right", keysyms::KEY_Right, &[]),
    ("Up", keysyms::KEY_Up, &[]),
    ("Down", keysyms::KEY_Down, &[]),
    ("Home", keysyms::KEY_Home, &[]),
    ("End", keysyms::KEY_End, &[]),
    ("PageUp", keysyms::KEY_Prior, &["Prior", "Page_Up"]),
    ("PageDown", keysyms::KEY_Next, &["Next", "Page_Down"]),
    ("Insert", keysyms::KEY_Insert, &["Ins"]),
    ("Delete", keysyms::KEY_Delete, &["Del"]),
    ("Backspace", keysyms::KEY_BackSpace, &["BackSpace"]),
    ("Tab", keysyms::KEY_Tab, &[]),
    ("Space", keysyms::KEY_space, &[]),
    ("Enter", keysyms::KEY_Return, &["Return"]),
    ("Esc", keysyms::KEY_Escape, &["Escape"]),
    ("Print", keysyms::KEY_Print, &["PrintScreen", "PrtSc"]),
    ("Pause", keysyms::KEY_Pause, &["Break"]),
    ("ScrollLock", keysyms::KEY_Scroll_Lock, &["Scroll_Lock"]),
    ("Menu", keysyms::KEY_Menu, &[]),
    ("Period", keysyms::KEY_period, &["."]),
    ("Comma", keysyms::KEY_comma, &[","]),
    ("Semicolon", keysyms::KEY_semicolon, &[";"]),
    ("Slash", keysyms::KEY_slash, &["/"]),
    ("Backslash", keysyms::KEY_backslash, &["\\"]),
    ("Minus", keysyms::KEY_minus, &["-"]),
    ("Equal", keysyms::KEY_equal, &["="]),
    ("Plus", keysyms::KEY_plus, &[]),
    ("BracketLeft", keysyms::KEY_bracketleft, &["["]),
    ("BracketRight", keysyms::KEY_bracketright, &["]"]),
    ("Apostrophe", keysyms::KEY_apostrophe, &["'"]),
    ("Grave", keysyms::KEY_grave, &["`"]),
    ("KeypadPlus", keysyms::KEY_KP_Add, &["KP_Add"]),
    ("KeypadMinus", keysyms::KEY_KP_Subtract, &["KP_Subtract"]),
    ("KeypadEnter", keysyms::KEY_KP_Enter, &["KP_Enter"]),
    ("KeypadDelete", keysyms::KEY_KP_Delete, &["KP_Delete"]),
    ("KeypadHome", keysyms::KEY_KP_Home, &["KP_Home"]),
];

/// The keysym a key is matched by: letters in lower case, and Shift+Tab
/// (ISO_Left_Tab) as Tab.
pub fn normalise(sym: u32) -> u32 {
    if (keysyms::KEY_A..=keysyms::KEY_Z).contains(&sym) {
        sym + (keysyms::KEY_a - keysyms::KEY_A)
    } else if sym == keysyms::KEY_ISO_Left_Tab {
        keysyms::KEY_Tab
    } else {
        sym
    }
}

/// The name of a key in the configuration, `None` for keys a combination
/// cannot end in.
pub fn key_name(sym: u32) -> Option<String> {
    let sym = normalise(sym);
    if (keysyms::KEY_a..=keysyms::KEY_z).contains(&sym) {
        return char::from_u32(sym - keysyms::KEY_a + u32::from(b'A')).map(String::from);
    }
    if (keysyms::KEY_0..=keysyms::KEY_9).contains(&sym) {
        return Some((sym - keysyms::KEY_0).to_string());
    }
    if (keysyms::KEY_F1..=keysyms::KEY_F24).contains(&sym) {
        return Some(format!("F{}", sym - keysyms::KEY_F1 + 1));
    }
    NAMED_KEYS.iter().find(|(_, key, _)| *key == sym).map(|(name, _, _)| (*name).to_owned())
}

/// The keysym of a key name (any case, or an alias).
pub fn key_from_name(name: &str) -> Option<u32> {
    let name = name.trim();
    let mut chars = name.chars();
    if let (Some(ch), None) = (chars.next(), chars.next()) {
        if ch.is_ascii_alphabetic() {
            return Some(keysyms::KEY_a + u32::from(ch.to_ascii_lowercase() as u8 - b'a'));
        }
        if ch.is_ascii_digit() {
            return Some(keysyms::KEY_0 + u32::from(ch as u8 - b'0'));
        }
    }
    if let Some(number) = name.strip_prefix(['F', 'f']).and_then(|n| n.parse::<u32>().ok()) {
        if (1..=24).contains(&number) && !name[1..].starts_with('0') {
            return Some(keysyms::KEY_F1 + number - 1);
        }
    }
    NAMED_KEYS
        .iter()
        .find(|(canonical, _, aliases)| canonical.eq_ignore_ascii_case(name) || aliases.iter().any(|a| a.eq_ignore_ascii_case(name)))
        .map(|(_, key, _)| *key)
}

/// Function keys, Print, Pause and Scroll Lock: the keys that may make a
/// shortcut without Super, Ctrl or Alt.
fn stands_alone(key: u32) -> bool {
    (keysyms::KEY_F1..=keysyms::KEY_F24).contains(&key)
        || matches!(key, keysyms::KEY_Print | keysyms::KEY_Pause | keysyms::KEY_Scroll_Lock)
}

impl Combo {
    /// Reads `Super+Shift+S`: modifiers (Super, Ctrl, Alt, Shift, each at
    /// most once, in any order and case; Win and Control are accepted)
    /// joined by `+`, then the key.
    pub fn parse(text: &str) -> Result<Combo, String> {
        let shown = || text.chars().take(64).collect::<String>();
        if text.len() > 128 {
            return Err(format!("\"{}…\" is too long for a key combination", shown()));
        }
        let parts: Vec<&str> = text.split('+').map(str::trim).collect();
        let (key, modifiers) = parts.split_last().ok_or_else(|| format!("\"{}\" is empty", shown()))?;
        let mut mods = 0u8;
        for modifier in modifiers {
            let bit = match modifier.to_ascii_lowercase().as_str() {
                "super" | "win" | "windows" | "logo" => SUPER,
                "ctrl" | "control" => CTRL,
                "alt" => ALT,
                "shift" => SHIFT,
                _ => return Err(format!("\"{}\": {modifier:?} is not Super, Ctrl, Alt or Shift", shown())),
            };
            if mods & bit != 0 {
                return Err(format!("\"{}\" names a modifier twice", shown()));
            }
            mods |= bit;
        }
        let key = key_from_name(key).ok_or_else(|| format!("\"{}\": {key:?} is not a key a shortcut can use", shown()))?;
        Ok(Combo { mods, key })
    }

    /// `Super+Ctrl+Enter`: the modifiers in the order Super, Ctrl, Alt,
    /// Shift, then the key.
    pub fn text(&self) -> String {
        let mut out = String::new();
        for (bit, name) in [(SUPER, "Super"), (CTRL, "Ctrl"), (ALT, "Alt"), (SHIFT, "Shift")] {
            if self.mods & bit != 0 {
                out.push_str(name);
                out.push('+');
            }
        }
        out.push_str(&key_name(self.key).unwrap_or_else(|| format!("{:#x}", self.key)));
        out
    }

    /// The combination being pressed: these modifiers and this key.
    pub fn pressed(mods: &ModifiersState, sym: u32) -> Combo {
        let mut bits = 0;
        for (on, bit) in [(mods.logo, SUPER), (mods.ctrl, CTRL), (mods.alt, ALT), (mods.shift, SHIFT)] {
            if on {
                bits |= bit;
            }
        }
        Combo { mods: bits, key: normalise(sym) }
    }

    /// Why this combination can never be a shortcut of its own, if it
    /// cannot: it would take a key from typing, or it belongs to one of
    /// the families that keep their keys.
    pub fn unusable(&self) -> Option<&'static str> {
        let typing = self.mods & (SUPER | CTRL | ALT) == 0;
        if typing && !stands_alone(self.key) {
            return Some("a shortcut needs Super, Ctrl or Alt (only function keys, Print, Pause and Scroll Lock work alone)");
        }
        let digit = (keysyms::KEY_1..=keysyms::KEY_9).contains(&self.key);
        if digit && (self.mods == SUPER || self.mods == SUPER | SHIFT) {
            return Some("Super+1 to Super+9 open the taskbar's applications");
        }
        if self.key == keysyms::KEY_Tab && (self.mods == ALT || self.mods == ALT | SHIFT) {
            return Some("Alt+Tab switches between windows");
        }
        if (keysyms::KEY_F1..=keysyms::KEY_F12).contains(&self.key) && self.mods & (CTRL | ALT) == CTRL | ALT && self.mods & SUPER == 0 {
            return Some("Ctrl+Alt+F1 to F12 switch to the other screens");
        }
        None
    }
}

/// An action that runs from a key combination, as the table names it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Entry {
    pub id: &'static str,
    pub action: Action,
    pub defaults: &'static [&'static str],
    /// Cannot be changed, and its combinations belong to it alone.
    pub reserved: bool,
}

const fn entry(id: &'static str, action: Action, defaults: &'static [&'static str]) -> Entry {
    Entry { id, action, defaults, reserved: false }
}

/// Every action with a shortcut, in the order of precedence (see the
/// module's rules). The defaults are the Windows shortcuts.
pub const TABLE: &[Entry] = &[
    Entry { id: "lock", action: Action::Lock, defaults: &["Super+L"], reserved: true },
    Entry { id: "security_options", action: Action::SecurityOptions, defaults: &["Ctrl+Alt+Delete", "Ctrl+Alt+KeypadDelete"], reserved: true },
    entry("screen_reader", Action::ScreenReader, &["Super+Ctrl+Enter", "Super+Ctrl+KeypadEnter"]),
    entry("capture_screen", Action::Capture { region: false }, &["Print"]),
    entry("capture_region", Action::Capture { region: true }, &["Shift+Print", "Super+Shift+S"]),
    entry("close_window", Action::Close, &["Alt+F4"]),
    entry("window_menu", Action::WindowMenu, &["Alt+Space"]),
    entry("fullscreen", Action::Fullscreen, &["F11", "Super+F11"]),
    entry("snap_up", Action::Snap(Direction::Up), &["Super+Up"]),
    entry("snap_down", Action::Snap(Direction::Down), &["Super+Down"]),
    entry("snap_left", Action::Snap(Direction::Left), &["Super+Left"]),
    entry("snap_right", Action::Snap(Direction::Right), &["Super+Right"]),
    entry("stretch_up", Action::Stretch { up: true }, &["Super+Shift+Up"]),
    entry("stretch_down", Action::Stretch { up: false }, &["Super+Shift+Down"]),
    entry("move_to_left_monitor", Action::MoveToOutput(Direction::Left), &["Super+Shift+Left"]),
    entry("move_to_right_monitor", Action::MoveToOutput(Direction::Right), &["Super+Shift+Right"]),
    entry("show_desktop", Action::ShowDesktop, &["Super+D"]),
    entry("minimize_all", Action::MinimizeAll { restore: false }, &["Super+M"]),
    entry("restore_minimized", Action::MinimizeAll { restore: true }, &["Super+Shift+M"]),
    entry("minimize_others", Action::MinimizeOthers, &["Super+Home", "Super+KeypadHome"]),
    entry("task_view", Action::Overview, &["Super+Tab", "Super+Shift+Tab"]),
    entry("previous_desktop", Action::SwitchDesktop { forward: false }, &["Super+Ctrl+Left"]),
    entry("next_desktop", Action::SwitchDesktop { forward: true }, &["Super+Ctrl+Right"]),
    entry("new_desktop", Action::NewDesktop, &["Super+Ctrl+D"]),
    entry("close_desktop", Action::CloseDesktop, &["Super+Ctrl+F4"]),
    entry("search", Action::Search, &["Super+S"]),
    entry("run", Action::Run, &["Super+R"]),
    entry("quick_links", Action::QuickLinks, &["Super+X"]),
    entry("quick_settings", Action::QuickSettings, &["Super+A"]),
    entry("notifications", Action::Notifications, &["Super+N"]),
    entry("calendar", Action::Calendar, &["Super+Alt+D"]),
    entry("widgets", Action::Widgets, &["Super+W"]),
    entry("focus_taskbar", Action::FocusTaskbar { tray: false }, &["Super+T"]),
    entry("focus_tray", Action::FocusTaskbar { tray: true }, &["Super+B"]),
    entry("clipboard", Action::Clipboard, &["Super+V"]),
    entry("emoji", Action::Emoji, &["Super+Period", "Super+Semicolon"]),
    entry("next_layout", Action::NextLayout, &["Super+Space"]),
    entry("project", Action::Project, &["Super+P"]),
    entry("files", Action::Files, &["Super+E"]),
    entry("settings", Action::Settings, &["Super+I"]),
    entry("accessibility_settings", Action::AccessibilitySettings, &["Super+U"]),
    entry("terminal", Action::Terminal, &["Ctrl+Alt+T"]),
    entry("task_manager", Action::TaskManager, &["Ctrl+Shift+Esc"]),
    entry(
        "zoom_in",
        Action::Magnify(Zoom::In),
        &["Super+Plus", "Super+Equal", "Super+KeypadPlus", "Super+Shift+Equal"],
    ),
    entry("zoom_out", Action::Magnify(Zoom::Out), &["Super+Minus", "Super+KeypadMinus"]),
    entry("zoom_off", Action::Magnify(Zoom::Off), &["Super+Esc"]),
    entry("color_filter", Action::ToggleColorFilter, &["Super+Ctrl+C"]),
    entry("on_screen_keyboard", Action::OnScreenKeyboard, &["Super+Ctrl+O"]),
];

/// The index of an action in [`TABLE`].
pub fn index_of(id: &str) -> Option<usize> {
    TABLE.iter().position(|entry| entry.id == id)
}

/// One action's keys as the configuration writes them.
#[derive(Clone, Debug, PartialEq, Deserialize)]
#[serde(untagged)]
pub enum Keys {
    One(String),
    Many(Vec<String>),
}

impl Keys {
    fn texts(&self) -> Vec<&str> {
        match self {
            Keys::One(text) if text.trim().is_empty() => Vec::new(),
            Keys::One(text) => vec![text.as_str()],
            Keys::Many(list) => list.iter().map(String::as_str).collect(),
        }
    }
}

/// The `[shortcuts]` table as written: action name to keys. An unknown
/// name makes the file invalid (see the module's rules).
#[derive(Clone, Debug, Default, PartialEq, Deserialize)]
#[serde(try_from = "BTreeMap<String, Keys>")]
pub struct Shortcuts(pub BTreeMap<String, Keys>);

impl TryFrom<BTreeMap<String, Keys>> for Shortcuts {
    type Error = String;

    fn try_from(map: BTreeMap<String, Keys>) -> Result<Self, String> {
        if let Some(unknown) = map.keys().find(|id| index_of(id).is_none()) {
            return Err(format!("[shortcuts] has no action {unknown:?}"));
        }
        Ok(Shortcuts(map))
    }
}

/// The combinations in use, for every action of [`TABLE`].
#[derive(Clone, Debug, PartialEq)]
pub struct Bindings {
    /// By action, in table order.
    combos: Vec<Vec<Combo>>,
    /// Every combination in use and its action, sorted for lookup.
    lookup: Vec<(Combo, usize)>,
}

impl Default for Bindings {
    fn default() -> Self {
        Bindings::resolve(&Shortcuts::default(), &BTreeMap::new(), &mut Vec::new())
    }
}

/// The combinations of a list of texts; what cannot be read is reported.
fn parse_all(id: &str, texts: &[&str], warnings: &mut Vec<String>) -> Vec<Combo> {
    let mut out: Vec<Combo> = Vec::new();
    for text in texts {
        match Combo::parse(text) {
            Ok(combo) if out.contains(&combo) => {}
            Ok(combo) if out.len() == MAX_COMBOS => {
                warnings.push(format!("shortcuts.{id}: at most {MAX_COMBOS} combinations; {} is ignored", combo.text()));
            }
            Ok(combo) => out.push(combo),
            Err(err) => warnings.push(format!("shortcuts.{id}: {err}; ignored")),
        }
    }
    out
}

impl Bindings {
    /// The combinations in use: the configured ones over the defaults,
    /// after the rules of the module. `ranks` says which file set an action
    /// (higher: more specific); an action configured but not in it counts
    /// as 1, one not configured (its built-in default) as 0.
    pub fn resolve(configured: &Shortcuts, ranks: &BTreeMap<String, u8>, warnings: &mut Vec<String>) -> Bindings {
        let n = TABLE.len();
        let mut wanted: Vec<Vec<Combo>> = Vec::with_capacity(n);
        let mut explicit = vec![false; n];
        for (index, entry) in TABLE.iter().enumerate() {
            let defaults = parse_all(entry.id, entry.defaults, &mut Vec::new());
            match configured.0.get(entry.id) {
                Some(keys) if entry.reserved => {
                    if parse_all(entry.id, &keys.texts(), &mut Vec::new()) != defaults {
                        warnings.push(format!("shortcuts.{}: this shortcut cannot be changed; ignored", entry.id));
                    }
                    wanted.push(defaults);
                }
                Some(keys) => {
                    let mut combos = parse_all(entry.id, &keys.texts(), warnings);
                    combos.retain(|combo| match combo.unusable() {
                        Some(why) => {
                            warnings.push(format!("shortcuts.{}: {} cannot be used: {why}", entry.id, combo.text()));
                            false
                        }
                        None => true,
                    });
                    explicit[index] = true;
                    wanted.push(combos);
                }
                None => wanted.push(defaults),
            }
        }
        // Reserved first, then by the file that set the action (the most
        // specific first, built-in defaults last); within each, table order.
        let rank = |index: usize| -> u8 {
            let entry = &TABLE[index];
            if entry.reserved {
                u8::MAX
            } else if explicit[index] {
                ranks.get(entry.id).copied().unwrap_or(1).min(u8::MAX - 1)
            } else {
                0
            }
        };
        let mut order: Vec<usize> = (0..n).collect();
        order.sort_by_key(|index| (std::cmp::Reverse(rank(*index)), *index));
        let mut combos: Vec<Vec<Combo>> = vec![Vec::new(); n];
        let mut lookup: Vec<(Combo, usize)> = Vec::new();
        for index in order {
            for combo in &wanted[index] {
                match lookup.iter().find(|(taken, _)| taken == combo) {
                    Some((_, owner)) => warnings.push(format!(
                        "shortcuts.{}: {} is already the shortcut of {}; ignored here",
                        TABLE[index].id,
                        combo.text(),
                        TABLE[*owner].id
                    )),
                    None => {
                        lookup.push((*combo, index));
                        combos[index].push(*combo);
                    }
                }
            }
        }
        lookup.sort();
        Bindings { combos, lookup }
    }

    /// The action of a combination, if it has one.
    pub fn find(&self, combo: Combo) -> Option<&'static Entry> {
        self.lookup
            .binary_search_by(|(taken, _)| taken.cmp(&combo))
            .ok()
            .map(|at| &TABLE[self.lookup[at].1])
    }

    /// The action of the keys being pressed.
    pub fn action(&self, mods: &ModifiersState, sym: u32) -> Option<Action> {
        self.find(Combo::pressed(mods, sym)).map(|entry| entry.action)
    }

    /// Whether the keys being pressed are a shortcut of the action `id`.
    pub fn is(&self, id: &str, mods: &ModifiersState, sym: u32) -> bool {
        self.find(Combo::pressed(mods, sym)).is_some_and(|entry| entry.id == id)
    }

    /// The combinations of the action `id`.
    pub fn of(&self, id: &str) -> &[Combo] {
        index_of(id).map_or(&[], |index| &self.combos[index])
    }

    /// For the control socket: every action with its combinations in use,
    /// its defaults and whether it can be changed.
    pub fn json(&self) -> serde_json::Value {
        let actions: Vec<serde_json::Value> = TABLE
            .iter()
            .zip(&self.combos)
            .map(|(entry, combos)| {
                serde_json::json!({
                    "id": entry.id,
                    "keys": combos.iter().map(Combo::text).collect::<Vec<_>>(),
                    "defaults": entry.defaults,
                    "reserved": entry.reserved,
                })
            })
            .collect();
        serde_json::json!({ "actions": actions })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mods(logo: bool, ctrl: bool, alt: bool, shift: bool) -> ModifiersState {
        ModifiersState { logo, ctrl, alt, shift, ..ModifiersState::default() }
    }

    fn shortcuts(text: &str) -> Shortcuts {
        let table: toml::Table = text.parse().unwrap();
        toml::Value::Table(table).try_into::<Shortcuts>().unwrap()
    }

    #[test]
    fn combinations_are_read_in_any_case_and_written_one_way() {
        for (text, written) in [
            ("Super+E", "Super+E"),
            ("super+e", "Super+E"),
            ("win + shift + s", "Super+Shift+S"),
            ("Shift+Super+S", "Super+Shift+S"),
            ("control+alt+del", "Ctrl+Alt+Delete"),
            ("Ctrl+Shift+Escape", "Ctrl+Shift+Esc"),
            ("Super+Ctrl+Return", "Super+Ctrl+Enter"),
            ("Super+.", "Super+Period"),
            ("Super+KP_Add", "Super+KeypadPlus"),
            ("PrtSc", "Print"),
            ("F11", "F11"),
            ("Alt+f4", "Alt+F4"),
            ("Super+page_up", "Super+PageUp"),
        ] {
            let combo = Combo::parse(text).unwrap_or_else(|err| panic!("{text}: {err}"));
            assert_eq!(combo.text(), written, "{text}");
            assert_eq!(Combo::parse(&combo.text()), Ok(combo), "the written form reads back: {written}");
        }
        for bad in ["", "Super+", "Super+Hyper+E", "Super+Super+E", "Super+F25", "Super+F01", "Super+Shift", "Ctrl+é", "Super+E+F"] {
            assert!(Combo::parse(bad).is_err(), "{bad:?} must not be read");
        }
        assert!(Combo::parse(&"Super+".repeat(40)).is_err());
    }

    #[test]
    fn every_default_is_a_usable_combination() {
        let mut seen = std::collections::BTreeSet::new();
        for entry in TABLE {
            assert!(!entry.defaults.is_empty() && entry.defaults.len() <= MAX_COMBOS, "{}", entry.id);
            for text in entry.defaults {
                let combo = Combo::parse(text).unwrap_or_else(|err| panic!("{}: {err}", entry.id));
                assert_eq!(combo.unusable(), None, "{}: {text}", entry.id);
                assert_eq!(&combo.text(), text, "defaults are written in the canonical form");
                assert!(seen.insert(combo), "{text} is the default of two actions");
            }
            assert!(index_of(entry.id).is_some());
            assert!(entry.id.chars().all(|c| c.is_ascii_lowercase() || c == '_'), "{}", entry.id);
        }
        let reserved: Vec<&str> = TABLE.iter().filter(|e| e.reserved).map(|e| e.id).collect();
        assert_eq!(reserved, ["lock", "security_options"], "only Super+L and Ctrl+Alt+Del are fixed");
    }

    #[test]
    fn the_defaults_are_the_windows_shortcuts() {
        let b = Bindings::default();
        let logo = mods(true, false, false, false);
        assert_eq!(b.action(&logo, keysyms::KEY_e), Some(Action::Files));
        assert_eq!(b.action(&logo, keysyms::KEY_E), Some(Action::Files), "Caps Lock");
        assert_eq!(b.action(&mods(true, false, false, true), keysyms::KEY_ISO_Left_Tab), Some(Action::Overview));
        assert_eq!(b.action(&mods(false, true, true, false), keysyms::KEY_Delete), Some(Action::SecurityOptions));
        assert_eq!(b.action(&mods(true, true, false, false), keysyms::KEY_KP_Enter), Some(Action::ScreenReader));
        assert_eq!(b.action(&mods(false, false, false, false), keysyms::KEY_F11), Some(Action::Fullscreen));
        assert_eq!(b.action(&mods(false, false, false, true), keysyms::KEY_Print), Some(Action::Capture { region: true }));
        assert_eq!(b.action(&mods(false, false, false, false), keysyms::KEY_e), None);
        assert!(b.is("screen_reader", &mods(true, true, false, false), keysyms::KEY_Return));
        assert!(!b.is("screen_reader", &mods(true, true, false, true), keysyms::KEY_Return));
        assert_eq!(b.of("files"), [Combo { mods: SUPER, key: keysyms::KEY_e }]);
        assert_eq!(b.of("nonsense"), []);
    }

    #[test]
    fn the_on_screen_keyboard_has_a_shortcut_no_other_action_has() {
        let b = Bindings::default();
        let combo = mods(true, true, false, false);
        assert_eq!(b.action(&combo, keysyms::KEY_o), Some(Action::OnScreenKeyboard));
        assert!(b.is("on_screen_keyboard", &combo, keysyms::KEY_o));
        // Super+O and Ctrl+O are not taken from the applications.
        assert_eq!(b.action(&mods(true, false, false, false), keysyms::KEY_o), None);
        assert_eq!(b.action(&mods(false, true, false, false), keysyms::KEY_o), None);
        // No other default uses it: nothing lost a shortcut to it.
        let owners: Vec<&str> = TABLE.iter().filter(|entry| entry.defaults.contains(&"Super+Ctrl+O")).map(|entry| entry.id).collect();
        assert_eq!(owners, ["on_screen_keyboard"]);
        // It can be changed and turned off like any other.
        let mut warnings = Vec::new();
        let changed = Bindings::resolve(&shortcuts("on_screen_keyboard = []\n"), &BTreeMap::new(), &mut warnings);
        assert_eq!(changed.action(&combo, keysyms::KEY_o), None);
        assert!(warnings.is_empty(), "{warnings:?}");
    }

    #[test]
    fn a_changed_shortcut_replaces_the_default_and_frees_it() {
        let mut warnings = Vec::new();
        let b = Bindings::resolve(&shortcuts("files = \"Super+F\"\nwidgets = []\n"), &BTreeMap::new(), &mut warnings);
        assert!(warnings.is_empty(), "{warnings:?}");
        let logo = mods(true, false, false, false);
        assert_eq!(b.action(&logo, keysyms::KEY_f), Some(Action::Files));
        assert_eq!(b.action(&logo, keysyms::KEY_e), None, "the old key is free");
        assert_eq!(b.action(&logo, keysyms::KEY_w), None, "an empty list means no shortcut");
        assert!(b.of("widgets").is_empty());
    }

    #[test]
    fn an_explicit_shortcut_takes_its_keys_from_a_default() {
        let mut warnings = Vec::new();
        // Super+D is Show desktop's by default; Files asks for it.
        let b = Bindings::resolve(&shortcuts("files = \"Super+D\"\n"), &BTreeMap::new(), &mut warnings);
        let logo = mods(true, false, false, false);
        assert_eq!(b.action(&logo, keysyms::KEY_d), Some(Action::Files));
        assert!(b.of("show_desktop").is_empty());
        assert!(warnings.iter().any(|w| w.contains("show_desktop") && w.contains("Super+D")), "{warnings:?}");
        // Two explicit claims: the action earlier in the table keeps it.
        let mut warnings = Vec::new();
        let b = Bindings::resolve(&shortcuts("files = \"Super+J\"\nsearch = \"Super+J\"\n"), &BTreeMap::new(), &mut warnings);
        assert_eq!(b.action(&logo, keysyms::KEY_j), Some(Action::Search));
        assert!(b.of("files").is_empty());
        assert_eq!(warnings.len(), 1, "{warnings:?}");
    }

    #[test]
    fn the_more_specific_file_wins_a_conflict() {
        // Every action is listed in the shipped file (rank 1); the user's
        // file (rank 3) gives Files Super+D, which the shipped file gives
        // Show desktop: the user's choice holds.
        let mut all = String::new();
        for entry in TABLE {
            let list: Vec<String> = entry.defaults.iter().map(|d| format!("{d:?}")).collect();
            all.push_str(&format!("{} = [{}]\n", entry.id, list.join(", ")));
        }
        let mut configured = shortcuts(&all);
        configured.0.insert("files".into(), Keys::One("Super+D".into()));
        let mut ranks: BTreeMap<String, u8> = TABLE.iter().map(|e| (e.id.to_owned(), 1)).collect();
        ranks.insert("files".into(), 3);
        let mut warnings = Vec::new();
        let b = Bindings::resolve(&configured, &ranks, &mut warnings);
        let logo = mods(true, false, false, false);
        assert_eq!(b.action(&logo, keysyms::KEY_d), Some(Action::Files));
        assert!(b.of("show_desktop").is_empty());
        assert_eq!(warnings.len(), 1, "{warnings:?}");
        // The administrator's file (rank 2) loses to the user's too.
        ranks.insert("show_desktop".into(), 2);
        let b = Bindings::resolve(&configured, &ranks, &mut Vec::new());
        assert_eq!(b.action(&logo, keysyms::KEY_d), Some(Action::Files));
        // ...and wins over the shipped defaults.
        ranks.insert("files".into(), 1);
        let b = Bindings::resolve(&configured, &ranks, &mut Vec::new());
        assert_eq!(b.action(&logo, keysyms::KEY_d), Some(Action::ShowDesktop));
    }

    #[test]
    fn reserved_shortcuts_and_families_cannot_be_taken() {
        let mut warnings = Vec::new();
        let b = Bindings::resolve(
            &shortcuts(concat!(
                "lock = \"Super+K\"\n",
                "files = [\"Super+L\", \"Super+3\", \"Alt+Tab\", \"Super+Q\"]\n",
                "search = [\"Ctrl+Alt+Delete\", \"Shift+Q\", \"Super+S\", \"Super+J\", \"Super+O\"]\n",
            )),
            &BTreeMap::new(),
            &mut warnings,
        );
        let logo = mods(true, false, false, false);
        assert_eq!(b.action(&logo, keysyms::KEY_l), Some(Action::Lock), "Super+L stays the lock");
        assert_eq!(b.action(&logo, keysyms::KEY_k), None, "the lock cannot be moved");
        assert_eq!(b.action(&mods(false, true, true, false), keysyms::KEY_Delete), Some(Action::SecurityOptions));
        assert_eq!(b.of("files"), [Combo::parse("Super+Q").unwrap()], "only the usable combination is kept");
        assert_eq!(b.of("search"), [Combo::parse("Super+S").unwrap(), Combo::parse("Super+J").unwrap()]);
        // Every refusal is reported.
        assert!(warnings.iter().any(|w| w.contains("lock") && w.contains("cannot be changed")), "{warnings:?}");
        assert!(warnings.iter().any(|w| w.contains("at most 4") && w.contains("Super+O")), "{warnings:?}");
        assert!(warnings.iter().any(|w| w.contains("Super+L") && w.contains("shortcut of lock")), "{warnings:?}");
        assert!(warnings.iter().any(|w| w.contains("Ctrl+Alt+Delete") && w.contains("security_options")), "{warnings:?}");
        assert!(warnings.iter().any(|w| w.contains("Super+3") && w.contains("taskbar")), "{warnings:?}");
        assert!(warnings.iter().any(|w| w.contains("Alt+Tab") && w.contains("switches")), "{warnings:?}");
        assert!(warnings.iter().any(|w| w.contains("Shift+Q") && w.contains("needs Super")), "{warnings:?}");
        assert_eq!(warnings.len(), 7, "{warnings:?}");
        // The rules one at a time.
        for (text, family) in [
            ("Super+5", true),
            ("Super+Shift+9", true),
            ("Alt+Tab", true),
            ("Alt+Shift+Tab", true),
            ("Ctrl+Alt+F1", true),
            ("Ctrl+Alt+Shift+F12", true),
            ("Q", true),
            ("Shift+Q", true),
            ("Esc", true),
            ("Super+Ctrl+5", false),
            ("Super+Alt+Tab", false),
            ("Super+Ctrl+Alt+F1", false),
            ("Shift+F12", false),
            ("Pause", false),
            ("Ctrl+Q", false),
        ] {
            assert_eq!(Combo::parse(text).unwrap().unusable().is_some(), family, "{text}");
        }
    }

    #[test]
    fn unknown_actions_and_wrong_types_make_the_table_invalid() {
        let table: toml::Table = "nonsense = \"Super+Q\"\n".parse().unwrap();
        assert!(toml::Value::Table(table).try_into::<Shortcuts>().is_err());
        let table: toml::Table = "files = 3\n".parse().unwrap();
        assert!(toml::Value::Table(table).try_into::<Shortcuts>().is_err());
        let table: toml::Table = "files = [\"Super+F\", 3]\n".parse().unwrap();
        assert!(toml::Value::Table(table).try_into::<Shortcuts>().is_err());
        // A combination that cannot be read is a warning, not an invalid file.
        let mut warnings = Vec::new();
        let b = Bindings::resolve(&shortcuts("files = \"Super+Nothing\"\n"), &BTreeMap::new(), &mut warnings);
        assert!(b.of("files").is_empty() && warnings.len() == 1, "{warnings:?}");
    }

    #[test]
    fn the_shipped_file_lists_every_action_with_its_defaults() {
        let shipped: toml::Table = include_str!("../../../config/compositor.toml").parse().unwrap();
        let table = shipped["shortcuts"].as_table().expect("[shortcuts] in the shipped file");
        assert_eq!(table.len(), TABLE.len(), "every action, nothing else");
        for entry in TABLE {
            let listed: Vec<&str> = table[entry.id].as_array().unwrap().iter().map(|v| v.as_str().unwrap()).collect();
            assert_eq!(listed, entry.defaults, "{}", entry.id);
        }
        let mut warnings = Vec::new();
        let read = Bindings::resolve(&toml::Value::Table(table.clone()).try_into::<Shortcuts>().unwrap(), &BTreeMap::new(), &mut warnings);
        assert!(warnings.is_empty(), "{warnings:?}");
        assert_eq!(read, Bindings::default());
    }

    #[test]
    fn every_key_name_reads_back() {
        for (name, sym, aliases) in NAMED_KEYS {
            assert_eq!(key_from_name(name), Some(*sym), "{name}");
            assert_eq!(key_name(*sym).as_deref(), Some(*name));
            for alias in *aliases {
                assert_eq!(key_from_name(alias), Some(*sym), "{alias}");
            }
        }
        for n in 1..=24 {
            assert_eq!(key_name(key_from_name(&format!("F{n}")).unwrap()), Some(format!("F{n}")));
        }
        assert_eq!(key_name(keysyms::KEY_Q), Some("Q".into()));
        assert_eq!(key_name(keysyms::KEY_7), Some("7".into()));
        assert_eq!(key_name(keysyms::KEY_ISO_Left_Tab), Some("Tab".into()));
        assert_eq!(key_name(keysyms::KEY_Shift_L), None);
    }
}
