//! The on-screen keyboard: a keyboard drawn at the bottom edge of the
//! screen, for typing with the pointer or with fingers on a touch screen
//! (Settings > Accessibility > Keyboard, Super+Ctrl+O, its own key that
//! hides it, the taskbar's keyboard button).
//!
//! What it is:
//!
//! * A layer surface of the shell that never takes the keyboard focus:
//!   the window that is being typed into keeps it. It reserves its room,
//!   so a maximised or snapped window ends above it. The taskbar, when it
//!   is at the bottom, stands on the keyboard with everything that opens
//!   from it; nothing the shell shows lies under the keyboard
//!   ([`Shell::desk_size`]). A window that floats is not moved: what is
//!   under the keyboard is covered until the person moves the window or
//!   hides the keyboard.
//! * A keyboard as on a desk: its keys are the key codes of a real one, in
//!   its rows, and what is written on them is what the session's keymap
//!   types with them in the active layout ([`Keymap`]), for the levels of
//!   Shift and AltGr. A second view has the function keys and the keys
//!   for moving about.
//! * The keys go to the compositor through a virtual keyboard
//!   (`zwp_virtual_keyboard_v1`), which it offers to the shell alone and
//!   treats as keys of the session's keyboard: shortcuts, the input
//!   method, the window that has the keyboard. A key is pressed when the
//!   finger goes down and let go when it leaves, so a key that is held
//!   repeats as the session's keyboard does (the program typed into
//!   repeats it, with the session's delay and rate).
//! * Shift, Ctrl, Alt, AltGr and Super are held for the next key by one
//!   tap ([`Hold::Latched`]), kept by a second ([`Hold::Locked`]) and let
//!   go by a third. Super tapped twice is Super alone: Start.
//!
//! What it is not: it shows no text that was typed, suggests nothing and
//! keeps nothing. Nothing but the pointer's button or a finger on its own
//! surface makes it type: there is no message, file or D-Bus call for it,
//! and in the accessibility tree its keys have names and no action
//! (a11y.rs), so no program on the accessibility bus presses one. It is taken off the
//! screen when the session is locked, and the compositor drops what a
//! virtual keyboard sends then.
//!
//! **On the lock screen and the sign-in screen** the same keyboard is
//! drawn by the program that shows them (this one, started with `--lock`
//! or `--greeter`), inside its own surface, under the sign-in view
//! (lock.rs). There it types without the compositor: a key becomes the
//! key symbol and the text the session's keymap gives it ([`Keymap::typed`])
//! and goes to the field as a key of the real keyboard does
//! ([`Shell::auth_typed`]). No virtual keyboard is made, so the rule that
//! nothing types into a locked session through one stays whole, and a
//! password's keys never leave the process that checks the password. What
//! differs from the desktop's keyboard:
//!
//! * While the field holds a secret, a key that types a character does
//!   not show that it is down: whoever looks at the screen sees which
//!   field is being typed into, not which keys.
//! * Only the keys that edit repeat while they are held (Backspace,
//!   Delete, the arrows): a letter held a moment too long is not typed
//!   twice into a password that cannot be read.
//! * Dead keys compose as on the real keyboard (the accent, then the
//!   letter), with the locale's table where libxkbcommon finds one.

use std::{
    io::Write,
    time::{Duration, Instant},
};

use boswas_ui::{text::TextStyle, tokens::tokens, Scheme};
use smithay_client_toolkit::shell::wlr_layer::{Anchor, KeyboardInteractivity, Layer};
use wayland_client::protocol::wl_output::WlOutput;
use xkbcommon::xkb;

use crate::{
    a11y::Kind,
    action::Action,
    edge::Edge,
    glyph::Glyph,
    state::{Mode, State},
    ui::{ramp, Frame, Rect},
    Role, Shell, Spec,
};

/// The layer-shell namespace of the keyboard's surface.
pub const NAMESPACE: &str = "boswas-keyboard";

/// evdev key codes (linux/input-event-codes.h): what the virtual keyboard
/// sends.
pub mod code {
    pub const ESC: u32 = 1;
    pub const DIGIT_1: u32 = 2;
    pub const EQUAL: u32 = 13;
    pub const BACKSPACE: u32 = 14;
    pub const TAB: u32 = 15;
    pub const Q: u32 = 16;
    pub const RIGHTBRACE: u32 = 27;
    pub const ENTER: u32 = 28;
    pub const LEFTCTRL: u32 = 29;
    pub const A: u32 = 30;
    pub const APOSTROPHE: u32 = 40;
    pub const GRAVE: u32 = 41;
    pub const LEFTSHIFT: u32 = 42;
    pub const BACKSLASH: u32 = 43;
    pub const Z: u32 = 44;
    pub const SLASH: u32 = 53;
    pub const LEFTALT: u32 = 56;
    pub const SPACE: u32 = 57;
    pub const F1: u32 = 59;
    pub const F10: u32 = 68;
    /// The key beside the left Shift of a keyboard with 102 keys.
    pub const KEY_102ND: u32 = 86;
    pub const F11: u32 = 87;
    pub const F12: u32 = 88;
    /// Print Screen.
    pub const SYSRQ: u32 = 99;
    pub const RIGHTALT: u32 = 100;
    pub const HOME: u32 = 102;
    pub const UP: u32 = 103;
    pub const PAGEUP: u32 = 104;
    pub const LEFT: u32 = 105;
    pub const RIGHT: u32 = 106;
    pub const END: u32 = 107;
    pub const DOWN: u32 = 108;
    pub const PAGEDOWN: u32 = 109;
    pub const INSERT: u32 = 110;
    pub const DELETE: u32 = 111;
    pub const LEFTMETA: u32 = 125;
    /// The menu key.
    pub const COMPOSE: u32 = 127;
}

/// A modifier key of the keyboard.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mod {
    Shift,
    Ctrl,
    Super,
    Alt,
    AltGr,
}

impl Mod {
    pub const ALL: [Mod; 5] = [Mod::Shift, Mod::Ctrl, Mod::Super, Mod::Alt, Mod::AltGr];

    /// The key that is held for it.
    pub fn code(self) -> u32 {
        match self {
            Mod::Shift => code::LEFTSHIFT,
            Mod::Ctrl => code::LEFTCTRL,
            Mod::Super => code::LEFTMETA,
            Mod::Alt => code::LEFTALT,
            Mod::AltGr => code::RIGHTALT,
        }
    }

    fn index(self) -> usize {
        Mod::ALL.iter().position(|m| *m == self).unwrap_or(0)
    }
}

/// How a modifier (or the second view) is held.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Hold {
    #[default]
    Off,
    /// For the next key.
    Latched,
    /// Until it is tapped again.
    Locked,
}

/// What a key of the keyboard does.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Act {
    /// A key, by its evdev code.
    Key(u32),
    Mod(Mod),
    /// The second view: the function keys and the keys for moving about.
    More,
    /// Takes the keyboard off the screen.
    Hide,
}

/// What is on a key.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Face {
    /// What the session's keymap types with the key.
    Symbol,
    Word(&'static str),
    Glyph(Glyph),
    /// The space bar: the active layout, when there are several.
    Space,
}

/// One key: what it does, how wide it is (a letter key is 1.0), what is on
/// it and what a screen reader calls it (a key with a symbol is called by
/// the symbol).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Key {
    pub act: Act,
    pub units: f32,
    pub face: Face,
    pub name: &'static str,
}

const fn symbol(code: u32) -> Key {
    Key { act: Act::Key(code), units: 1.0, face: Face::Symbol, name: "" }
}

const fn word(code: u32, units: f32, label: &'static str, name: &'static str) -> Key {
    Key { act: Act::Key(code), units, face: Face::Word(label), name }
}

const fn glyph(code: u32, units: f32, glyph: Glyph, name: &'static str) -> Key {
    Key { act: Act::Key(code), units, face: Face::Glyph(glyph), name }
}

const fn modifier(m: Mod, units: f32, label: &'static str, name: &'static str) -> Key {
    Key { act: Act::Mod(m), units, face: Face::Word(label), name }
}

/// Rows of the keyboard.
pub const ROWS: usize = 5;
/// The width of every row, in letter keys.
pub const UNITS: f32 = 15.5;

/// The keys, row by row, as a keyboard on a desk has them. `more`: the
/// second view, whose two upper rows are the function keys, Print Screen
/// and the keys for moving about; the letters and the modifiers stay, so
/// Alt+F4 and Ctrl+Home are typed as on a real keyboard.
pub fn rows(more: bool) -> Vec<Vec<Key>> {
    let run = |from: u32, to: u32| (from..=to).map(symbol);
    let mut first = vec![word(code::ESC, 1.0, "Esc", "Escape")];
    let mut second = vec![word(code::TAB, 1.5, "Tab", "Tab")];
    if more {
        const NAMES: [&str; 12] = ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12"];
        let codes = (code::F1..=code::F10).chain([code::F11, code::F12]);
        first.extend(codes.zip(NAMES).map(|(code, name)| word(code, 1.0, name, name)));
        first.push(word(code::SYSRQ, 1.0, "PrtSc", "Print Screen"));
        second.extend([
            word(code::INSERT, 2.0, "Insert", "Insert"),
            word(code::HOME, 2.0, "Home", "Home"),
            word(code::END, 2.0, "End", "End"),
            word(code::PAGEUP, 2.0, "PgUp", "Page Up"),
            word(code::PAGEDOWN, 2.0, "PgDn", "Page Down"),
            word(code::COMPOSE, 2.0, "Menu", "Menu"),
            word(code::DELETE, 2.0, "Del", "Delete"),
        ]);
    } else {
        first.push(symbol(code::GRAVE));
        first.extend(run(code::DIGIT_1, code::EQUAL));
        second.extend(run(code::Q, code::RIGHTBRACE));
        second.push(symbol(code::BACKSLASH));
        second.push(word(code::DELETE, 1.0, "Del", "Delete"));
    }
    first.push(glyph(code::BACKSPACE, 1.5, Glyph::Backspace, "Backspace"));
    let mut third = vec![Key { act: Act::More, units: 1.75, face: Face::Word("Fn"), name: "Function keys" }];
    third.extend(run(code::A, code::APOSTROPHE));
    third.push(word(code::ENTER, 2.75, "Enter", "Enter"));
    let mut fourth = vec![modifier(Mod::Shift, 1.5, "Shift", "Shift"), symbol(code::KEY_102ND)];
    fourth.extend(run(code::Z, code::SLASH));
    fourth.push(glyph(code::UP, 1.0, Glyph::ArrowUp, "Up"));
    fourth.push(modifier(Mod::Shift, 2.0, "Shift", "Shift"));
    let fifth = vec![
        modifier(Mod::Ctrl, 1.25, "Ctrl", "Control"),
        modifier(Mod::Super, 1.25, "Super", "Super"),
        modifier(Mod::Alt, 1.25, "Alt", "Alt"),
        Key { act: Act::Key(code::SPACE), units: 6.5, face: Face::Space, name: "Space" },
        modifier(Mod::AltGr, 1.25, "AltGr", "AltGr"),
        glyph(code::LEFT, 1.0, Glyph::ArrowLeft, "Left"),
        glyph(code::DOWN, 1.0, Glyph::ArrowDown, "Down"),
        glyph(code::RIGHT, 1.0, Glyph::ArrowRight, "Right"),
        Key { act: Act::Hide, units: 1.0, face: Face::Glyph(Glyph::KeyboardHide), name: "Hide the keyboard" },
    ];
    vec![first, second, third, fourth, fifth]
}

/// Room between two keys, and between the keys and the edge of the board.
const GAP: f32 = 6.0;
const BORDER: f32 = 8.0;
/// The widest the rows get: on a wider screen the keys stay in its middle.
const MAX_WIDTH: f32 = 1440.0;
/// The most of the screen's height the keyboard takes.
pub const MOST_SHARE: f32 = 0.45;

/// How high the keyboard is on an output of `output` logical pixels at a
/// text size (1.0 to 2.25): its rows are 44 to 56 pixels high with the
/// screen's height, and grow with the text by half of what the text grows
/// (the letters on the keys grow fully), up to [`MOST_SHARE`] of the
/// screen.
pub fn height(output: (f32, f32), text_scale: f32) -> f32 {
    let row = (output.1 * 0.065).clamp(44.0, 56.0) * (0.5 + 0.5 * text_scale.clamp(1.0, 2.25));
    let wanted = ROWS as f32 * row + (ROWS as f32 - 1.0) * GAP + 2.0 * BORDER;
    wanted.min(output.1 * MOST_SHARE).round()
}

/// Where every key is on a board `width` by `height`, in whole pixels.
pub fn place(width: f32, height: f32, more: bool) -> Vec<(Rect, Key)> {
    let board = width.min(MAX_WIDTH);
    let left = ((width - board) / 2.0).floor() + BORDER;
    let unit = (board - 2.0 * BORDER + GAP) / UNITS;
    let row_height = (height - 2.0 * BORDER + GAP) / ROWS as f32;
    let mut keys = Vec::new();
    for (index, row) in rows(more).into_iter().enumerate() {
        let top = (BORDER + index as f32 * row_height).round();
        let bottom = (BORDER + (index + 1) as f32 * row_height - GAP).round();
        let mut at = 0.0;
        for key in row {
            let x = (left + at * unit).round();
            at += key.units;
            let right = (left + at * unit - GAP).round();
            keys.push((Rect::new(x, top, right - x, bottom - top), key));
        }
    }
    keys
}

/// The session's keymap, for what is written on the keys.
pub struct Keymap {
    keymap: xkb::Keymap,
}

impl Keymap {
    /// From the text the compositor sends with `wl_keyboard.keymap`.
    pub fn from_text(text: &str) -> Option<Self> {
        let context = xkb::Context::new(xkb::CONTEXT_NO_FLAGS);
        let text = text.trim_end_matches('\0').to_owned();
        xkb::Keymap::new_from_string(&context, text, xkb::KEYMAP_FORMAT_TEXT_V1, xkb::KEYMAP_COMPILE_NO_FLAGS).map(|keymap| Self { keymap })
    }

    /// The keymap of a layout by its name (`us`, `de`, `in`): what the
    /// keys show before the compositor has sent the session's.
    pub fn from_names(layout: &str, variant: &str) -> Option<Self> {
        let context = xkb::Context::new(xkb::CONTEXT_NO_FLAGS);
        xkb::Keymap::new_from_names(&context, "", "", layout, variant, None, xkb::KEYMAP_COMPILE_NO_FLAGS).map(|keymap| Self { keymap })
    }

    fn state(&self, group: u32, shift: bool, altgr: bool) -> xkb::State {
        let mut state = xkb::State::new(&self.keymap);
        state.update_mask(0, 0, 0, 0, 0, group.min(self.keymap.num_layouts().saturating_sub(1)));
        // As the keys are held on the session's keyboard.
        if shift {
            state.update_key((code::LEFTSHIFT + 8).into(), xkb::KeyDirection::Down);
        }
        if altgr {
            state.update_key((code::RIGHTALT + 8).into(), xkb::KeyDirection::Down);
        }
        state
    }

    /// What the key with the evdev code `code` types in the layout `group`
    /// while Shift or AltGr are held; empty for a key that types nothing.
    pub fn label(&self, code: u32, group: u32, shift: bool, altgr: bool) -> String {
        written(self.state(group, shift, altgr).key_get_one_sym((code + 8).into()))
    }

    /// What the key with the evdev code `code` is in the layout `group`
    /// while Shift or AltGr are held: its key symbol, and the text it
    /// types (empty for a key that types none, and for one whose text is
    /// a control character: Enter, Tab, Escape, Backspace and Delete are
    /// known by their symbols).
    pub fn typed(&self, code: u32, group: u32, shift: bool, altgr: bool) -> (xkb::Keysym, String) {
        let state = self.state(group, shift, altgr);
        let key = (code + 8).into();
        let text = state.key_get_utf8(key);
        (state.key_get_one_sym(key), if text.chars().any(char::is_control) { String::new() } else { text })
    }

    /// Whether the right Alt key chooses the third level in the layout
    /// (AltGr), as it does in most layouts but the American one.
    pub fn has_altgr(&self, group: u32) -> bool {
        xkb::keysym_get_name(self.state(group, false, false).key_get_one_sym((code::RIGHTALT + 8).into())) == "ISO_Level3_Shift"
    }
}

/// A key symbol as it is written on a key.
fn written(sym: xkb::Keysym) -> String {
    let name = xkb::keysym_get_name(sym);
    if let Some(mark) = name.strip_prefix("dead_") {
        // A dead key waits for the letter it goes on: the mark on its own.
        return match mark {
            "grave" => "`",
            "acute" => "\u{b4}",
            "circumflex" => "^",
            "tilde" => "~",
            "diaeresis" => "\u{a8}",
            "cedilla" => "\u{b8}",
            "caron" => "\u{2c7}",
            "abovering" => "\u{b0}",
            "macron" => "\u{af}",
            "breve" => "\u{2d8}",
            "abovedot" => "\u{2d9}",
            "doubleacute" => "\u{2dd}",
            "ogonek" => "\u{2db}",
            _ => "\u{25cc}",
        }
        .to_owned();
    }
    match char::from_u32(xkb::keysym_to_utf32(sym)) {
        Some(c) if !c.is_control() && !c.is_whitespace() => c.to_string(),
        _ => String::new(),
    }
}

/// What holds a key down: the pointer's button, or a finger.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Source {
    Pointer,
    Touch(i32),
}

/// A key event for the virtual keyboard.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Wire {
    pub code: u32,
    pub pressed: bool,
}

/// The keyboard's state.
#[derive(Default)]
pub struct Osk {
    /// It is on the screen.
    pub shown: bool,
    /// It came with a dialog of the shell that asks for text, and goes
    /// with it.
    pub for_dialog: bool,
    /// It was on the screen when the session was locked, and comes back.
    pub resume: bool,
    mods: [Hold; 5],
    /// The second view.
    pub more: Hold,
    /// The keys that are held down, and by what.
    down: Vec<(Source, u32)>,
    /// The session's keymap, once the compositor has sent it.
    pub keymap: Option<Keymap>,
    /// Lock and sign-in screens: the held key that is typed again while it
    /// is held, and when next.
    pub repeat: Option<Repeat>,
    /// Lock and sign-in screens: a dead key waits for its letter.
    compose: Option<Compose>,
}

/// A key of the lock screen's keyboard that repeats while it is held.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Repeat {
    pub source: Source,
    pub code: u32,
    pub held: Held,
    pub due: Instant,
}

/// How long a key is held before it repeats, and how long between two
/// repeats: the compositor's defaults for the session's keyboard (400 ms,
/// 30 a second).
pub const REPEAT_DELAY: Duration = Duration::from_millis(400);
pub const REPEAT_EVERY: Duration = Duration::from_millis(33);

/// Whether a key repeats on the lock screen's keyboard: the keys that edit
/// and move, not the ones that type or answer.
pub fn repeats(code: u32) -> bool {
    matches!(code, code::BACKSPACE | code::DELETE | code::LEFT | code::RIGHT)
}

/// The modifiers that were held when a key went down.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Held {
    pub shift: bool,
    pub ctrl: bool,
    pub alt: bool,
    pub logo: bool,
    pub altgr: bool,
}

/// Dead keys and the letters after them, by the locale's compose table.
struct Compose(xkb::compose::State);

impl Compose {
    /// The table of the locale the program runs in; None where libxkbcommon
    /// finds none (dead keys then type nothing, as without a table on the
    /// real keyboard).
    fn new() -> Option<Self> {
        let locale = ["LC_ALL", "LC_CTYPE", "LANG"].iter().find_map(|name| std::env::var_os(name).filter(|value| !value.is_empty())).unwrap_or_else(|| "C".into());
        let context = xkb::Context::new(xkb::CONTEXT_NO_FLAGS);
        let table = xkb::compose::Table::new_from_locale(&context, &locale, xkb::compose::COMPILE_NO_FLAGS).ok()?;
        Some(Self(xkb::compose::State::new(&table, xkb::compose::STATE_NO_FLAGS)))
    }

    /// Takes a key: None while a sequence waits for more (and for one that
    /// was not a sequence after all), else what is typed.
    fn feed(&mut self, sym: xkb::Keysym, text: String) -> Option<(xkb::Keysym, String)> {
        use xkb::compose::{FeedResult, Status};
        if self.0.feed(sym) == FeedResult::Ignored {
            return Some((sym, text));
        }
        match self.0.status() {
            Status::Nothing => Some((sym, text)),
            Status::Composing => None,
            Status::Composed => {
                let typed = (self.0.keysym().unwrap_or(sym), self.0.utf8().unwrap_or_default());
                self.0.reset();
                Some(typed)
            }
            Status::Cancelled => {
                self.0.reset();
                None
            }
        }
    }
}

impl Osk {
    pub fn hold(&self, m: Mod) -> Hold {
        self.mods[m.index()]
    }

    /// Whether the key with the evdev code `code` is held down.
    pub fn held(&self, code: u32) -> bool {
        self.down.iter().any(|(_, held)| *held == code)
    }

    /// The key that the pointer's button or a finger holds down.
    pub fn held_by(&self, source: Source) -> Option<u32> {
        self.down.iter().find(|(by, _)| *by == source).map(|(_, code)| *code)
    }

    /// The modifiers that are held now, for the next key or kept.
    pub fn held_mods(&self) -> Held {
        let on = |m: Mod| self.hold(m) != Hold::Off;
        Held { shift: on(Mod::Shift), ctrl: on(Mod::Ctrl), alt: on(Mod::Alt), logo: on(Mod::Super), altgr: on(Mod::AltGr) }
    }

    /// Lock and sign-in screens: what the key `code` types in the layout
    /// `group` with `held`: its key symbol and its text. None while a dead
    /// key waits for its letter. Without the session's keymap (the
    /// compositor has not sent it yet) the American one stands in, as it
    /// does for what is written on the keys.
    pub fn typed(&mut self, code: u32, group: u32, held: Held) -> Option<(xkb::Keysym, String)> {
        let fallback;
        let keymap = match &self.keymap {
            Some(keymap) => keymap,
            None => {
                fallback = Keymap::from_names("us", "")?;
                &fallback
            }
        };
        let (sym, text) = keymap.typed(code, group, held.shift, held.altgr);
        // A modifier is no part of a sequence, and a key typed with Ctrl,
        // Alt or Super is a command, not a letter.
        if xkb::keysym_get_name(sym).contains("Shift") || held.ctrl || held.alt || held.logo {
            return Some((sym, text));
        }
        if self.compose.is_none() {
            self.compose = Compose::new();
        }
        match self.compose.as_mut() {
            Some(compose) => compose.feed(sym, text),
            None => Some((sym, text)),
        }
    }

    /// Lock and sign-in screens: the keyboard leaves the screen, or the
    /// field changes: nothing is held, nothing repeats, no accent waits.
    pub fn forget(&mut self) {
        self.release_all();
        self.repeat = None;
        if let Some(compose) = self.compose.as_mut() {
            compose.0.reset();
        }
    }

    /// The pointer's button or a finger went down on a key: what the
    /// virtual keyboard sends for it.
    pub fn press(&mut self, source: Source, act: Act) -> Vec<Wire> {
        let mut wires = self.release(source);
        match act {
            Act::Key(code) => {
                // A key that another finger already holds is pressed once.
                if !self.held(code) {
                    wires.push(Wire { code, pressed: true });
                }
                self.down.push((source, code));
                // What was held for the next key was held for this one. It
                // is let go at once, not with the key: the next letter of
                // someone who types fast is down before this one is up.
                for m in Mod::ALL {
                    if self.mods[m.index()] == Hold::Latched {
                        self.mods[m.index()] = Hold::Off;
                        wires.push(Wire { code: m.code(), pressed: false });
                    }
                }
                if self.more == Hold::Latched {
                    self.more = Hold::Off;
                }
            }
            Act::Mod(m) => {
                let hold = &mut self.mods[m.index()];
                *hold = match *hold {
                    Hold::Off => {
                        wires.push(Wire { code: m.code(), pressed: true });
                        Hold::Latched
                    }
                    // Super twice is Super alone (Start); it is never kept.
                    // The Super that was held is let go, and Super is
                    // pressed and let go again by itself: the click that
                    // made this second tap came after the first Super went
                    // down, and the compositor takes a Super key with a
                    // click in between for the start of a drag, not for
                    // Super alone.
                    Hold::Latched if m == Mod::Super => {
                        wires.extend([false, true, false].map(|pressed| Wire { code: m.code(), pressed }));
                        Hold::Off
                    }
                    Hold::Latched => Hold::Locked,
                    Hold::Locked => {
                        wires.push(Wire { code: m.code(), pressed: false });
                        Hold::Off
                    }
                };
            }
            Act::More => {
                self.more = match self.more {
                    Hold::Off => Hold::Latched,
                    Hold::Latched => Hold::Locked,
                    Hold::Locked => Hold::Off,
                };
            }
            Act::Hide => {}
        }
        wires
    }

    /// The pointer's button or the finger went up.
    pub fn release(&mut self, source: Source) -> Vec<Wire> {
        let Some(at) = self.down.iter().position(|(held_by, _)| *held_by == source) else {
            return Vec::new();
        };
        let (_, code) = self.down.remove(at);
        if self.held(code) {
            Vec::new()
        } else {
            vec![Wire { code, pressed: false }]
        }
    }

    /// The fingers are gone without having gone up (the compositor took
    /// the touch away): their keys are let go.
    pub fn release_touches(&mut self) -> Vec<Wire> {
        let fingers: Vec<Source> = self.down.iter().map(|(source, _)| *source).filter(|source| matches!(source, Source::Touch(_))).collect();
        fingers.into_iter().flat_map(|finger| self.release(finger)).collect()
    }

    /// Everything is let go: the keyboard leaves the screen.
    pub fn release_all(&mut self) -> Vec<Wire> {
        let mut wires = Vec::new();
        while let Some((_, code)) = self.down.pop() {
            if !self.held(code) {
                wires.push(Wire { code, pressed: false });
            }
        }
        for m in Mod::ALL {
            if std::mem::take(&mut self.mods[m.index()]) != Hold::Off {
                wires.push(Wire { code: m.code(), pressed: false });
            }
        }
        self.more = Hold::Off;
        wires
    }
}

/// A style made smaller until `text` is no wider than `room`.
fn narrowed(f: &mut Frame, text: &str, style: TextStyle, room: f32) -> TextStyle {
    let mut style = style;
    while style.size > 9.0 && f.res.text.measure(text, &style).0 > room {
        style.size -= 1.0;
    }
    style
}

/// Draws the keyboard: the board over the whole surface, the keys in its
/// middle.
pub fn draw(f: &mut Frame, st: &State) {
    let (w, h) = (f.canvas.width(), f.canvas.height());
    draw_in(f, st, Rect::new(0.0, 0.0, w, h), false);
}

/// Draws the keyboard into `board`, a strip across a surface (the whole of
/// the keyboard's own surface; the bottom of the lock screen's and the
/// sign-in screen's). `secret`: what is typed is a secret, so a key that
/// types a character does not show that it is down.
pub fn draw_in(f: &mut Frame, st: &State, board: Rect, secret: bool) {
    let theme = f.theme();
    let (w, h) = (board.w, board.h);
    // The board is opaque: what is on a key has to be read over any window.
    f.canvas.fill_rect(board.x, board.y, w, h, theme.chrome);
    f.canvas.fill_rect(board.x, board.y, w, 1.0, theme.border);
    f.area(board, Action::None);
    let osk = &st.osk;
    let (shift, altgr) = (osk.hold(Mod::Shift) != Hold::Off, osk.hold(Mod::AltGr) != Hold::Off);
    let group = st.layout as u32;
    let fallback;
    let keymap = match &osk.keymap {
        Some(keymap) => Some(keymap),
        None => {
            fallback = Keymap::from_names("us", "");
            fallback.as_ref()
        }
    };
    let has_altgr = keymap.is_some_and(|keymap| keymap.has_altgr(group));
    let label = |code: u32, shift: bool, altgr: bool| keymap.map(|keymap| keymap.label(code, group, shift, altgr)).unwrap_or_default();
    let radius = tokens().radius_control;
    for (rect, key) in place(w, h, osk.more != Hold::Off) {
        let rect = Rect::new(rect.x + board.x, rect.y + board.y, rect.w, rect.h);
        // Not a stop for the Tab key: the keyboard never has the focus.
        let touch = f.area(rect, Action::Osk(key.act));
        let hold = match key.act {
            Act::Mod(m) => osk.hold(m),
            Act::More => osk.more,
            _ => Hold::Off,
        };
        let letter = matches!(key.face, Face::Symbol | Face::Space);
        // A key of a secret is not seen going down (and not seen under the
        // pointer: with a finger there is no pointer to see instead).
        let quiet = secret && letter;
        let touch = if quiet { crate::ui::Touch { hovered: false, pressed: false, ..touch } } else { touch };
        let down = !quiet && (touch.pressed || matches!(key.act, Act::Key(code) if osk.held(code)));
        // A key that is down, or kept down, is the accent colour; one that
        // waits for the next key has the accent's outline.
        let (fill, ink) = if down || hold == Hold::Locked {
            (theme.accent, theme.on_accent)
        } else if theme.is_contrast() {
            (theme.fill("control"), theme.button_text())
        } else {
            // The keys that type are the lighter ones, the others (Shift,
            // Enter, the arrows) a step back, between them and the board:
            // Gunmetal and Graphite on Onyx's Obsidian, Pure White and the
            // hover grey on Light's Silver Grey. Under the pointer a key
            // moves a little towards its ink, whichever it is.
            let fill = match (theme.scheme, letter) {
                (Scheme::Dark, true) => theme.surface_raised,
                (Scheme::Dark, false) => theme.surface,
                (Scheme::Light, true) => theme.surface,
                (Scheme::Light, false) => theme.surface_hover,
            };
            (if touch.hovered { boswas_ui::glass::blend(fill, theme.text, 0.08) } else { fill }, theme.text)
        };
        f.canvas.fill_rounded_rect(rect.x, rect.y, rect.w, rect.h, radius, fill);
        if theme.is_contrast() {
            f.canvas.stroke_rounded_rect(rect.x + 0.5, rect.y + 0.5, rect.w - 1.0, rect.h - 1.0, radius, if touch.hovered { 2.0 } else { 1.0 }, theme.border);
        }
        if hold == Hold::Latched {
            f.canvas.stroke_rounded_rect(rect.x + 1.0, rect.y + 1.0, rect.w - 2.0, rect.h - 2.0, (radius - 1.0).max(0.0), 2.0, theme.accent_text);
        }
        if matches!(key.act, Act::Mod(_) | Act::More) {
            f.kind(Kind::Toggle);
            f.checked(hold != Hold::Off);
        }
        let inner = rect.inset(4.0);
        match key.face {
            Face::Symbol => {
                let Act::Key(code) = key.act else {
                    continue;
                };
                let main = label(code, shift, altgr);
                f.name(if main.is_empty() { "Key" } else { &main });
                let style = narrowed(f, &main, ramp("subtitle", ink).weight(400), inner.w);
                f.text_centered(&main, rect, &style);
                // In the corners, small: what Shift and AltGr make of the
                // key, where that is another symbol and there is room.
                let hint = ramp("caption", if ink == theme.on_accent { ink } else { theme.text_muted });
                if rect.h < style.line_height().min(rect.h) * 0.5 + hint.line_height() * 1.6 || rect.w < 3.0 * hint.size {
                    continue;
                }
                let other = label(code, !shift, altgr);
                if !other.is_empty() && other.to_lowercase() != main.to_lowercase() {
                    f.res.text.draw(f.canvas, &other, rect.x + 6.0, rect.y + 2.0, None, &hint);
                }
                let third = if has_altgr { label(code, shift, !altgr) } else { String::new() };
                if !third.is_empty() && third != main && third != other {
                    let width = f.res.text.measure(&third, &hint).0;
                    f.res.text.draw(f.canvas, &third, rect.right() - 6.0 - width, rect.y + 2.0, None, &hint);
                }
            }
            Face::Word(text) => {
                // The right Alt key of a layout without a third level.
                let text = if key.act == Act::Mod(Mod::AltGr) && !has_altgr { "Alt" } else { text };
                f.name(if key.act == Act::Mod(Mod::AltGr) && !has_altgr { "Right Alt" } else { key.name });
                let style = narrowed(f, text, ramp("body", ink), inner.w);
                f.text_centered(text, rect, &style);
            }
            Face::Glyph(glyph) => {
                f.name(key.name);
                let side = (rect.h * 0.42).clamp(14.0, 26.0).min(inner.w);
                let (cx, cy) = rect.center();
                f.glyph(glyph, Rect::new(cx - side / 2.0, cy - side / 2.0, side, side), ink);
            }
            Face::Space => {
                f.name(key.name);
                if let Some(layout) = st.keyboard_layout() {
                    let style = ramp("caption", if ink == theme.on_accent { ink } else { theme.text_muted });
                    f.text_centered(&layout.to_uppercase(), rect, &style);
                }
            }
        }
    }
}

/// The bytes of a keymap in a file that is only in memory, as the virtual
/// keyboard protocol wants it handed over: the file and its length.
fn keymap_file(text: &str) -> Option<(std::fs::File, u32)> {
    let fd = rustix::fs::memfd_create("boswas-keymap", rustix::fs::MemfdFlags::CLOEXEC).ok()?;
    let mut file = std::fs::File::from(fd);
    let text = text.trim_end_matches('\0');
    file.write_all(text.as_bytes()).ok()?;
    file.write_all(b"\0").ok()?;
    Some((file, u32::try_from(text.len() + 1).ok()?))
}

impl Shell {
    /// The height of the on-screen keyboard on an output, in logical
    /// pixels: 0 where it is not.
    pub fn osk_inset(&self, output: &WlOutput) -> f32 {
        self.surfaces.iter().find(|s| s.role == Role::Keyboard && &s.output == output).map_or(0.0, |s| s.height as f32)
    }

    /// The size of what an output has for the desktop: all of it but the
    /// room of the on-screen keyboard at its bottom. What the shell places
    /// (flyouts, menus, dialogs, banners) is placed in this, so nothing of
    /// it lies under the keyboard; [`Shell::create_layer`] and
    /// [`Shell::reshape`] keep what is anchored to the bottom above it.
    pub fn desk_size(&self, output: &WlOutput) -> (f32, f32) {
        let (width, height) = self.output_size(output);
        (width, height - self.osk_inset(output))
    }

    /// The session's keymap came (at start, and when the layouts change):
    /// the keys are written from it, and the virtual keyboard is given it,
    /// as its protocol wants before the first key.
    pub fn osk_keymap(&mut self, text: String) {
        self.st.osk.keymap = Keymap::from_text(&text);
        self.osk_keymap_text = text;
        self.osk_send_keymap();
        self.mark(Role::Keyboard);
        // The lock screen and the sign-in screen draw the keyboard in
        // their own surface.
        self.mark(Role::Auth);
    }

    pub(crate) fn osk_send_keymap(&mut self) {
        let Some(keyboard) = &self.virtual_keyboard else {
            return;
        };
        if self.osk_keymap_text.is_empty() {
            return;
        }
        if let Some((file, size)) = keymap_file(&self.osk_keymap_text) {
            use std::os::fd::AsFd;
            // 1: XKB_V1, the only format there is.
            keyboard.keymap(1, file.as_fd(), size);
        }
    }

    fn osk_send(&mut self, wires: Vec<Wire>) {
        let Some(keyboard) = &self.virtual_keyboard else {
            return;
        };
        let time = self.osk_epoch.elapsed().as_millis() as u32;
        for wire in wires {
            keyboard.key(time, wire.code, u32::from(wire.pressed));
        }
    }

    /// The pointer's button or a finger went down on a key.
    pub fn osk_down(&mut self, source: Source, act: Act) {
        if self.st.mode != Mode::Desktop {
            return self.auth_osk_down(source, act);
        }
        if act == Act::Hide {
            return self.osk_set(false);
        }
        let wires = self.st.osk.press(source, act);
        self.osk_send(wires);
        self.mark(Role::Keyboard);
    }

    /// The pointer's button or the finger went up, or left the keyboard.
    pub fn osk_up(&mut self, source: Source) {
        if self.st.mode != Mode::Desktop {
            return self.auth_osk_up(source);
        }
        let wires = self.st.osk.release(source);
        if !wires.is_empty() {
            self.osk_send(wires);
            self.mark(Role::Keyboard);
        }
    }

    /// The compositor took the fingers away.
    pub fn osk_fingers_gone(&mut self) {
        if self.st.mode != Mode::Desktop {
            if self.st.osk.repeat.is_some_and(|repeat| matches!(repeat.source, Source::Touch(_))) {
                self.st.osk.repeat = None;
            }
            if !self.st.osk.release_touches().is_empty() {
                self.mark(Role::Auth);
            }
            return;
        }
        let wires = self.st.osk.release_touches();
        if !wires.is_empty() {
            self.osk_send(wires);
            self.mark(Role::Keyboard);
        }
    }

    /// Whether the desktop's on-screen keyboard can be on the screen now:
    /// on the desktop and not while the session is locked (the lock screen
    /// and the sign-in screen are other programs with a keyboard in their
    /// own surface, below; the compositor lets no virtual keyboard type
    /// while the session is locked), and only with a compositor that
    /// offers the shell a virtual keyboard to type through.
    fn osk_allowed(&self) -> bool {
        self.st.mode == Mode::Desktop && !self.st.locked && self.virtual_keyboards.is_some()
    }

    /// Super+Ctrl+O and the taskbar's keyboard button.
    pub fn osk_toggle(&mut self) {
        self.osk_set(!self.st.osk.shown);
    }

    /// Shows the keyboard or takes it off the screen.
    pub fn osk_set(&mut self, shown: bool) {
        if shown == self.st.osk.shown || (shown && !self.osk_allowed()) {
            return;
        }
        self.st.osk.for_dialog = false;
        if shown {
            let Some(output) = self.primary_output() else {
                return;
            };
            self.st.osk.shown = true;
            self.osk_create(&output);
        } else {
            self.st.osk.shown = false;
            // Nothing stays held down in the session.
            let wires = self.st.osk.release_all();
            self.osk_send(wires);
            self.remove(Role::Keyboard);
        }
        self.osk_moved();
    }

    /// The keyboard's surface on an output: over everything of the
    /// desktop, along the bottom edge, never with the keyboard focus. It
    /// reserves its own room, but for a taskbar that stands on it and
    /// keeps its own: that taskbar reserves the room of both, so that the
    /// two do not depend on the order the compositor arranges them in.
    fn osk_create(&mut self, output: &WlOutput) {
        let height = height(self.output_size(output), crate::ui::text_scale());
        let on_taskbar = self.st.desktop.taskbar.edge == Edge::Bottom && !self.st.desktop.taskbar.auto_hide;
        let origin = (0.0, self.output_size(output).1 - height);
        self.create_layer(
            Role::Keyboard,
            output,
            Spec {
                layer: Layer::Overlay,
                namespace: NAMESPACE,
                anchor: Anchor::BOTTOM | Anchor::LEFT | Anchor::RIGHT,
                size: (0, height as u32),
                margin: (0, 0, 0, 0),
                exclusive: if on_taskbar { -1 } else { height as i32 },
                keyboard: KeyboardInteractivity::None,
                input: true,
                origin,
                animate: false,
            },
        );
        // Known at once, not with the compositor's answer: what is placed
        // next is placed above the keyboard.
        if let Some(surface) = self.surfaces.iter_mut().find(|s| s.role == Role::Keyboard) {
            surface.height = height as u32;
        }
    }

    /// The keyboard came, went or changed its height: what the shell has
    /// on the screen goes to its place above it. What is open for a moment
    /// (a flyout, a menu, a preview, the level display) is closed; a
    /// dialog is shown again where it now belongs.
    fn osk_moved(&mut self) {
        self.close_transients();
        self.remove(Role::Osd);
        self.st.osd = None;
        self.place_taskbars();
        self.sync_toasts();
        if self.st.dialog.is_some() {
            self.show_dialog();
        }
        self.mark(Role::Taskbar);
    }

    /// After the text size, the taskbar's edge or the output's size
    /// changed: the keyboard is made again, after the taskbar (the
    /// compositor arranges what reserves room in the order it was made).
    pub fn osk_refit(&mut self) {
        if !self.st.osk.shown {
            return;
        }
        self.remove(Role::Keyboard);
        match self.primary_output() {
            Some(output) => self.osk_create(&output),
            None => self.st.osk.shown = false,
        }
        self.osk_moved();
    }

    /// The session was locked or unlocked. The keyboard is not on the
    /// lock screen: it goes before, with everything it holds down, and
    /// comes back after.
    pub fn osk_locked(&mut self, locked: bool) {
        if locked {
            let resume = self.st.osk.shown && !self.st.osk.for_dialog;
            // The surface is gone with the other overlays; the compositor
            // has let go of the keys itself.
            self.st.osk.release_all();
            self.st.osk.shown = false;
            self.st.osk.for_dialog = false;
            self.remove(Role::Keyboard);
            self.st.osk.resume = resume;
            self.place_taskbars();
        } else if std::mem::take(&mut self.st.osk.resume) {
            self.osk_set(true);
        }
    }

    /// A dialog of the shell that asks for text opens: for someone who
    /// uses the on-screen keyboard (it is turned on in Settings, or its
    /// button is on the taskbar) it comes with the dialog, which covers
    /// the taskbar and its button, and goes with it.
    pub fn osk_for_dialog(&mut self) {
        let uses = self.st.desktop.on_screen_keyboard || self.st.desktop.taskbar.keyboard_button;
        if uses && !self.st.osk.shown && self.osk_allowed() {
            if let Some(output) = self.primary_output() {
                self.st.osk.shown = true;
                self.osk_create(&output);
                self.st.osk.for_dialog = true;
                self.place_taskbars();
                self.sync_toasts();
                self.mark(Role::Taskbar);
            }
        }
    }

    /// The dialog closed: a keyboard that came with it goes.
    pub fn osk_dialog_closed(&mut self) {
        if self.st.osk.for_dialog {
            self.osk_set(false);
        }
    }
}

// ---------------------------------------------------------------------------
// On the lock screen and the sign-in screen
// ---------------------------------------------------------------------------

impl Shell {
    /// Whether the person uses the on-screen keyboard, by their settings
    /// (it is turned on in Settings, or its button is on the taskbar): the
    /// lock screen then shows it with the sign-in view. On the sign-in
    /// screen these are the settings of the device (the login screen's
    /// compositor file), since nobody is signed in.
    pub fn auth_keyboard_wanted(&self) -> bool {
        self.st.desktop_known && (self.st.desktop.on_screen_keyboard || self.st.desktop.taskbar.keyboard_button)
    }

    /// Shows the keyboard under the sign-in view, or takes it away. Either
    /// way nothing stays held, nothing repeats and no accent waits.
    pub fn auth_keyboard(&mut self, shown: bool) {
        if self.st.mode == Mode::Desktop {
            return;
        }
        self.st.osk.forget();
        self.st.auth.keyboard = shown;
        self.mark(Role::Auth);
    }

    /// The sign-in view opens: with the keyboard for someone who uses it,
    /// and for a finger (there may be no keyboard to press a key on).
    pub fn auth_wake(&mut self, by_touch: bool) {
        self.st.auth.stage = crate::lock::Stage::SignIn;
        self.auth_keyboard(by_touch || self.auth_keyboard_wanted());
    }

    fn auth_osk_down(&mut self, source: Source, act: Act) {
        if act == Act::Hide {
            return self.auth_keyboard(false);
        }
        // What is held now is what the key is typed with: a modifier held
        // for one key is let go by the press itself.
        let held = self.st.osk.held_mods();
        let wires = self.st.osk.press(source, act);
        self.st.osk.repeat = None;
        if let Act::Key(code) = act {
            // A key that another finger holds already is not typed again.
            if wires.iter().any(|wire| wire.code == code && wire.pressed) {
                self.auth_typed(code, held);
                if repeats(code) {
                    self.st.osk.repeat = Some(Repeat { source, code, held, due: Instant::now() + REPEAT_DELAY });
                }
            }
        }
        self.mark(Role::Auth);
    }

    fn auth_osk_up(&mut self, source: Source) {
        if self.st.osk.held_by(source).is_none() {
            return;
        }
        self.st.osk.release(source);
        if self.st.osk.repeat.is_some_and(|repeat| repeat.source == source) {
            self.st.osk.repeat = None;
        }
        self.mark(Role::Auth);
    }

    /// A key of the keyboard goes where a key of the real keyboard goes
    /// (`auth_key`, input.rs): as its key symbol, and as its text unless
    /// Ctrl, Alt or Super is held with it.
    pub(crate) fn auth_typed(&mut self, code: u32, held: Held) {
        let group = self.st.layout as u32;
        let Some((sym, text)) = self.st.osk.typed(code, group, held) else {
            return;
        };
        let typed = Some(text.as_str()).filter(|text| !text.is_empty() && !held.ctrl && !held.alt && !held.logo);
        self.auth_key(smithay_client_toolkit::seat::keyboard::Keysym::new(sym.raw()), typed, held.ctrl, held.shift);
    }

    /// When the held key is typed again.
    pub fn auth_repeat_due(&self) -> Option<Instant> {
        self.st.osk.repeat.map(|repeat| repeat.due)
    }

    /// Types the held key again when its time has come. The key has to be
    /// held still, on a keyboard that is still on the screen.
    pub fn auth_repeat(&mut self, now: Instant) {
        let Some(repeat) = self.st.osk.repeat.filter(|repeat| repeat.due <= now) else {
            return;
        };
        let shown = self.st.mode != Mode::Desktop && self.st.auth.keyboard && self.st.auth.stage == crate::lock::Stage::SignIn;
        if !shown || self.st.osk.held_by(repeat.source) != Some(repeat.code) {
            self.st.osk.repeat = None;
            return;
        }
        self.auth_typed(repeat.code, repeat.held);
        if let Some(repeat) = self.st.osk.repeat.as_mut() {
            repeat.due = now + REPEAT_EVERY;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ui::testing;

    fn keymap(layout: &str) -> Option<Keymap> {
        let keymap = Keymap::from_names(layout, "");
        if keymap.is_none() {
            eprintln!("skipped: no XKB data for {layout:?}");
        }
        keymap
    }

    fn presses(wires: &[Wire]) -> Vec<(u32, bool)> {
        wires.iter().map(|w| (w.code, w.pressed)).collect()
    }

    #[test]
    fn the_rows_are_those_of_a_keyboard_and_equally_wide() {
        for more in [false, true] {
            let rows = rows(more);
            assert_eq!(rows.len(), ROWS);
            for (index, row) in rows.iter().enumerate() {
                let width: f32 = row.iter().map(|key| key.units).sum();
                assert!((width - UNITS).abs() < 0.001, "row {index} (more: {more}) is {width} wide");
            }
            // Every key but the two Shift keys is there once.
            let mut seen: Vec<Act> = Vec::new();
            for key in rows.iter().flatten() {
                assert!(key.act == Act::Mod(Mod::Shift) || !seen.contains(&key.act), "{:?} twice", key.act);
                seen.push(key.act);
                assert!(key.face == Face::Symbol || !key.name.is_empty(), "{:?} has no name for a screen reader", key.act);
            }
            for wanted in [code::ESC, code::TAB, code::BACKSPACE, code::ENTER, code::DELETE, code::SPACE, code::LEFT, code::RIGHT, code::UP, code::DOWN] {
                assert!(seen.contains(&Act::Key(wanted)), "key {wanted} is missing (more: {more})");
            }
            for wanted in Mod::ALL {
                assert!(seen.contains(&Act::Mod(wanted)), "{wanted:?} is missing");
            }
            assert!(seen.contains(&Act::More) && seen.contains(&Act::Hide));
        }
        let letters: Vec<Act> = rows(false).into_iter().flatten().map(|key| key.act).collect();
        // The 48 keys that type: the 47 of an American keyboard and the
        // one beside the left Shift of the others.
        assert_eq!(rows(false).iter().flatten().filter(|key| key.face == Face::Symbol).count(), 48);
        for wanted in [code::Q, code::A, code::Z, code::GRAVE, code::KEY_102ND, code::BACKSLASH, code::SLASH] {
            assert!(letters.contains(&Act::Key(wanted)));
        }
        let more: Vec<Act> = rows(true).into_iter().flatten().map(|key| key.act).collect();
        for wanted in (code::F1..=code::F10).chain([code::F11, code::F12, code::HOME, code::END, code::PAGEUP, code::PAGEDOWN, code::INSERT, code::SYSRQ, code::COMPOSE]) {
            assert!(more.contains(&Act::Key(wanted)), "key {wanted} is not in the second view");
        }
    }

    #[test]
    fn the_keys_are_written_from_the_american_keymap() {
        let Some(us) = keymap("us") else {
            return;
        };
        assert_eq!(us.label(code::Q, 0, false, false), "q");
        assert_eq!(us.label(code::Q, 0, true, false), "Q");
        assert_eq!(us.label(code::DIGIT_1, 0, false, false), "1");
        assert_eq!(us.label(code::DIGIT_1, 0, true, false), "!");
        assert_eq!(us.label(code::GRAVE, 0, true, false), "~");
        assert_eq!(us.label(code::SLASH, 0, true, false), "?");
        // Its right Alt key is an Alt key: no third level.
        assert!(!us.has_altgr(0));
        assert_eq!(us.label(code::Q, 0, false, true), "q");
        // Keys that type nothing have nothing written on them from it.
        assert_eq!(us.label(code::ENTER, 0, false, false), "");
        assert_eq!(us.label(code::SPACE, 0, false, false), "");
    }

    #[test]
    fn the_keys_are_written_from_the_german_keymap() {
        let Some(de) = keymap("de") else {
            return;
        };
        // QWERTZ, the umlauts, and what AltGr makes of the keys.
        assert_eq!(de.label(code::Q + 5, 0, false, false), "z");
        assert_eq!(de.label(code::Z, 0, false, false), "y");
        assert_eq!(de.label(code::A + 9, 0, false, false), "ö");
        assert_eq!(de.label(code::A + 9, 0, true, false), "Ö");
        assert_eq!(de.label(code::DIGIT_1 + 9, 0, true, false), "=");
        assert!(de.has_altgr(0));
        assert_eq!(de.label(code::Q, 0, false, true), "@");
        assert_eq!(de.label(code::Q + 2, 0, false, true), "€");
        assert_eq!(de.label(code::KEY_102ND, 0, false, false), "<");
        assert_eq!(de.label(code::KEY_102ND, 0, false, true), "|");
        // A dead key shows its mark.
        assert_eq!(de.label(code::EQUAL, 0, false, false), "\u{b4}");
        assert_eq!(de.label(code::GRAVE, 0, false, false), "^");
    }

    #[test]
    fn the_keys_are_written_from_the_french_keymap() {
        let Some(fr) = keymap("fr") else {
            return;
        };
        // AZERTY: the digits are on Shift.
        assert_eq!(fr.label(code::Q, 0, false, false), "a");
        assert_eq!(fr.label(code::A, 0, false, false), "q");
        assert_eq!(fr.label(code::DIGIT_1, 0, false, false), "&");
        assert_eq!(fr.label(code::DIGIT_1, 0, true, false), "1");
        assert_eq!(fr.label(code::DIGIT_1 + 1, 0, false, false), "é");
        assert!(fr.has_altgr(0));
        assert_eq!(fr.label(code::DIGIT_1 + 2, 0, false, true), "#");
    }

    #[test]
    fn the_keys_are_written_from_an_indian_keymap_in_its_group() {
        // English and Hindi side by side, as an Indian desktop has them:
        // the second group is Devanagari (InScript).
        let Some(both) = Keymap::from_names("us,in", ",") else {
            eprintln!("skipped: no XKB data");
            return;
        };
        assert_eq!(both.label(code::A + 7, 0, false, false), "k");
        assert_eq!(both.label(code::A + 7, 1, false, false), "क");
        assert_eq!(both.label(code::A + 7, 1, true, false), "ख");
        assert_eq!(both.label(code::DIGIT_1, 1, false, false), "१");
        // A group that is not there is the last one, not a crash.
        assert_eq!(both.label(code::A + 7, 9, false, false), "क");
        let Some(hindi) = keymap("in") else {
            return;
        };
        assert_eq!(hindi.label(code::A + 2, 0, false, false), "\u{94d}", "the virama");
        assert_eq!(hindi.label(code::Q + 2, 0, false, false), "\u{93e}", "the sign of the long a");
        assert_eq!(hindi.label(code::A + 5, 0, false, false), "प");
    }

    #[test]
    fn a_keymap_is_read_from_the_text_the_compositor_sends() {
        let Some(de) = keymap("de") else {
            return;
        };
        let text = de.keymap.get_as_string(xkb::KEYMAP_FORMAT_TEXT_V1) + "\0";
        let read = Keymap::from_text(&text).expect("the keymap's own text");
        assert_eq!(read.label(code::Q + 5, 0, true, false), "Z");
        assert!(Keymap::from_text("not a keymap").is_none());
        assert!(Keymap::from_text("").is_none());
        // What goes to the virtual keyboard is that text and its end.
        let (file, size) = keymap_file(&text).expect("a file in memory");
        assert_eq!(file.metadata().unwrap().len(), u64::from(size));
        assert_eq!(size as usize, text.len());
    }

    #[test]
    fn a_tap_on_shift_holds_it_for_one_key() {
        let mut osk = Osk::default();
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Mod(Mod::Shift))), [(code::LEFTSHIFT, true)]);
        assert_eq!(osk.release(Source::Pointer), []);
        assert_eq!(osk.hold(Mod::Shift), Hold::Latched);
        // "H": pressed with Shift held, which is let go at once.
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Key(35))), [(35, true), (code::LEFTSHIFT, false)]);
        assert_eq!(osk.hold(Mod::Shift), Hold::Off);
        assert!(osk.held(35));
        assert_eq!(presses(&osk.release(Source::Pointer)), [(35, false)]);
        // "e": no Shift.
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Key(18))), [(18, true)]);
        assert_eq!(presses(&osk.release(Source::Pointer)), [(18, false)]);
        assert_eq!(osk.release(Source::Pointer), [], "nothing is let go twice");
    }

    #[test]
    fn a_second_tap_keeps_a_modifier_and_a_third_lets_it_go() {
        let mut osk = Osk::default();
        for m in [Mod::Shift, Mod::Ctrl, Mod::Alt, Mod::AltGr] {
            assert_eq!(presses(&osk.press(Source::Touch(1), Act::Mod(m))), [(m.code(), true)]);
            assert_eq!(osk.press(Source::Touch(1), Act::Mod(m)), [], "{m:?} is already held");
            assert_eq!(osk.hold(m), Hold::Locked);
            // It stays for every key.
            for key in [30, 31] {
                assert_eq!(presses(&osk.press(Source::Touch(1), Act::Key(key))), [(key, true)]);
                assert_eq!(presses(&osk.release(Source::Touch(1))), [(key, false)]);
            }
            assert_eq!(osk.hold(m), Hold::Locked);
            assert_eq!(presses(&osk.press(Source::Touch(1), Act::Mod(m))), [(m.code(), false)]);
            assert_eq!(osk.hold(m), Hold::Off);
        }
    }

    #[test]
    fn shortcuts_are_typed_as_on_a_real_keyboard() {
        let mut osk = Osk::default();
        // Ctrl+Shift+Esc: both modifiers held, then the key; both let go.
        osk.press(Source::Pointer, Act::Mod(Mod::Ctrl));
        osk.press(Source::Pointer, Act::Mod(Mod::Shift));
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Key(code::ESC))), [(code::ESC, true), (code::LEFTSHIFT, false), (code::LEFTCTRL, false)]);
        assert_eq!(presses(&osk.release(Source::Pointer)), [(code::ESC, false)]);
        // Super and a letter.
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Mod(Mod::Super))), [(code::LEFTMETA, true)]);
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Key(18))), [(18, true), (code::LEFTMETA, false)]);
        osk.release(Source::Pointer);
        // Super twice is Super alone, which opens Start: never kept. The
        // held Super is let go and Super is tapped by itself.
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Mod(Mod::Super))), [(code::LEFTMETA, true)]);
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Mod(Mod::Super))), [(code::LEFTMETA, false), (code::LEFTMETA, true), (code::LEFTMETA, false)]);
        assert_eq!(osk.hold(Mod::Super), Hold::Off);
        assert_eq!(osk.release_all(), []);
    }

    #[test]
    fn a_held_key_stays_down_until_its_finger_leaves() {
        let mut osk = Osk::default();
        // Two fingers, the second down before the first is up.
        assert_eq!(presses(&osk.press(Source::Touch(1), Act::Key(30))), [(30, true)]);
        assert_eq!(presses(&osk.press(Source::Touch(2), Act::Key(31))), [(31, true)]);
        assert!(osk.held(30) && osk.held(31));
        assert_eq!(presses(&osk.release(Source::Touch(1))), [(30, false)]);
        assert!(!osk.held(30) && osk.held(31));
        assert_eq!(presses(&osk.release(Source::Touch(2))), [(31, false)]);
        // Two fingers on one key: pressed once, let go once.
        assert_eq!(presses(&osk.press(Source::Touch(1), Act::Key(57))), [(57, true)]);
        assert_eq!(osk.press(Source::Touch(2), Act::Key(57)), []);
        assert_eq!(osk.release(Source::Touch(1)), []);
        assert_eq!(presses(&osk.release(Source::Touch(2))), [(57, false)]);
        // A finger that goes down again without having gone up lets go of
        // its key first.
        osk.press(Source::Touch(3), Act::Key(30));
        assert_eq!(presses(&osk.press(Source::Touch(3), Act::Key(31))), [(30, false), (31, true)]);
    }

    #[test]
    fn hiding_the_keyboard_lets_go_of_everything() {
        let mut osk = Osk::default();
        // Ctrl kept, a key held by a finger, Alt waiting for the next key,
        // the second view open.
        osk.press(Source::Pointer, Act::Mod(Mod::Ctrl));
        osk.press(Source::Pointer, Act::Mod(Mod::Ctrl));
        osk.press(Source::Touch(4), Act::Key(30));
        osk.press(Source::Pointer, Act::Mod(Mod::Alt));
        osk.press(Source::Pointer, Act::More);
        let mut wires = presses(&osk.release_all());
        wires.sort_unstable();
        assert_eq!(wires, [(code::LEFTCTRL, false), (30, false), (code::LEFTALT, false)]);
        assert!(!osk.held(30));
        assert_eq!(osk.release_all(), []);
        assert_eq!((osk.hold(Mod::Ctrl), osk.hold(Mod::Alt), osk.more), (Hold::Off, Hold::Off, Hold::Off));
    }

    #[test]
    fn the_second_view_is_for_one_key_or_kept() {
        let mut osk = Osk::default();
        assert_eq!(osk.press(Source::Pointer, Act::More), []);
        assert_eq!(osk.more, Hold::Latched);
        // F5, then the letters are back.
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Key(code::F1 + 4))), [(code::F1 + 4, true)]);
        assert_eq!(osk.more, Hold::Off);
        assert_eq!(presses(&osk.release(Source::Pointer)), [(code::F1 + 4, false)], "the key is let go though it is no longer shown");
        // Twice: kept. Alt+F4 with it.
        osk.press(Source::Pointer, Act::More);
        osk.press(Source::Pointer, Act::More);
        assert_eq!(osk.more, Hold::Locked);
        osk.press(Source::Pointer, Act::Mod(Mod::Alt));
        assert_eq!(presses(&osk.press(Source::Pointer, Act::Key(code::F1 + 3))), [(code::F1 + 3, true), (code::LEFTALT, false)]);
        assert_eq!(osk.more, Hold::Locked);
        osk.press(Source::Pointer, Act::More);
        assert_eq!(osk.more, Hold::Off);
    }

    #[test]
    fn the_keyboard_fits_small_and_large_screens() {
        // (output, text size) -> the smallest key that types.
        for (output, scale) in [((1024.0, 720.0), 1.0), ((1024.0, 720.0), 2.0), ((1366.0, 768.0), 1.0), ((1920.0, 1080.0), 1.0), ((1920.0, 1080.0), 2.25), ((3840.0, 2160.0), 1.0), ((3840.0, 2160.0), 2.25)] {
            let h = height(output, scale);
            assert!(h <= output.1 * MOST_SHARE + 0.5, "{output:?} at {scale}: {h} is more than its share");
            assert_eq!(h, h.round());
            for more in [false, true] {
                let keys = place(output.0, h, more);
                let smallest = keys.iter().map(|(rect, _)| rect.w.min(rect.h)).fold(f32::MAX, f32::min);
                // A finger needs 44 pixels; nothing is smaller than that.
                assert!(smallest >= 44.0, "{output:?} at {scale}: a key is {smallest} small");
                for (index, (rect, key)) in keys.iter().enumerate() {
                    assert!(rect.x >= 0.0 && rect.y >= 0.0 && rect.right() <= output.0 && rect.bottom() <= h, "{:?} lies outside", key.act);
                    // No key touches the next.
                    for (other, _) in &keys[index + 1..] {
                        assert!(!crate::ui::overlap(rect, other), "{:?} overlaps another key", key.act);
                    }
                }
                // The rows end flush, left and right.
                let left = keys.iter().map(|(r, _)| r.x).fold(f32::MAX, f32::min);
                let right = keys.iter().map(|(r, _)| r.right()).fold(0.0, f32::max);
                for row in 0..ROWS {
                    let top = keys.iter().map(|(r, _)| r.y).fold(Vec::new(), |mut tops: Vec<f32>, y| {
                        if !tops.contains(&y) {
                            tops.push(y);
                        }
                        tops
                    })[row];
                    let in_row: Vec<&Rect> = keys.iter().filter(|(r, _)| r.y == top).map(|(r, _)| r).collect();
                    assert_eq!(in_row.iter().map(|r| r.x).fold(f32::MAX, f32::min), left);
                    assert!((in_row.iter().map(|r| r.right()).fold(0.0, f32::max) - right).abs() <= 1.0);
                }
            }
        }
        // 1024 by 720, the smallest screen: a letter key is 59 or 60 wide
        // and 46 or 47 high (whole pixels).
        let keys = place(1024.0, height((1024.0, 720.0), 1.0), false);
        for (rect, key) in keys.iter().filter(|(_, key)| key.face == Face::Symbol) {
            assert!((59.0..=60.0).contains(&rect.w) && (46.0..=47.0).contains(&rect.h), "{:?} is {} by {}", key.act, rect.w, rect.h);
        }
        assert_eq!(height((1024.0, 720.0), 1.0), 274.0);
        // On a very wide screen the keys stay in the middle.
        let keys = place(3840.0, height((3840.0, 2160.0), 1.0), false);
        let left = keys.iter().map(|(r, _)| r.x).fold(f32::MAX, f32::min);
        let right = keys.iter().map(|(r, _)| r.right()).fold(0.0, f32::max);
        assert_eq!((left, right), (1208.0, 2632.0));
        // Larger text makes the keyboard higher, as far as its share goes.
        assert!(height((1920.0, 1080.0), 2.0) > height((1920.0, 1080.0), 1.0));
        assert_eq!(height((1024.0, 720.0), 2.25), (720.0 * MOST_SHARE).round());
    }

    #[test]
    fn what_opens_from_the_taskbar_fits_above_the_keyboard_at_both_edges() {
        use crate::{
            desk::{flyout_layout, preview_place},
            state::Flyout,
        };
        let mut st = State::for_tests();
        for output in [(1024.0, 720.0), (1366.0, 768.0), (1920.0, 1080.0), (3840.0, 2160.0)] {
            for scale in [1.0, 2.25] {
                // What the desktop has: the output without the keyboard.
                crate::ui::set_text_scale((scale * 100.0) as u32);
                let keyboard = height(output, scale);
                let desk = (output.0, output.1 - keyboard);
                let bar = tokens().shell("taskbar-height");
                assert!(desk.1 - bar >= 300.0, "{output:?} at {scale}: {} is left for windows", desk.1 - bar);
                for edge in [Edge::Bottom, Edge::Top] {
                    st.desktop.taskbar.edge = edge;
                    for kind in [Flyout::Start, Flyout::Quick, Flyout::Notifications, Flyout::TrayOverflow, Flyout::Clipboard, Flyout::Emoji, Flyout::Widgets, Flyout::Projection] {
                        let (anchor, ((w, h), _, (x, y))) = flyout_layout(&st, kind, desk);
                        assert!(x >= 0.0 && x + w as f32 <= desk.0, "{kind:?} at {edge:?} on {output:?}: {x} and {w} wide");
                        assert!(y >= 0.0 && y + h as f32 <= desk.1, "{kind:?} at {edge:?} on {output:?} at {scale}: from {y}, {h} high, above {}", desk.1);
                        // Held from the bottom, it is held from the top of
                        // the keyboard; held from the top, it is not moved.
                        assert_eq!(crate::lifted(Role::Flyout, anchor), anchor.contains(Anchor::BOTTOM));
                    }
                    let (anchor, ((_, h), _, (_, y))) = preview_place(edge, (300.0, 200.0), 500.0, desk);
                    assert!(y >= 0.0 && y + h as f32 <= desk.1 + 12.0, "the window previews at {edge:?} on {output:?}");
                    assert_eq!(crate::lifted(Role::Preview, anchor), edge == Edge::Bottom);
                }
            }
        }
        crate::ui::set_text_scale(100);
        // The taskbar says itself where it stands, and the keyboard is not
        // lifted above itself; what covers the whole screen stays whole.
        let along = Anchor::BOTTOM | Anchor::LEFT | Anchor::RIGHT;
        assert!(!crate::lifted(Role::Taskbar, along) && !crate::lifted(Role::Keyboard, along));
        assert!(crate::lifted(Role::Toasts, Anchor::BOTTOM | Anchor::RIGHT) && crate::lifted(Role::Dialog, Anchor::BOTTOM));
        assert!(!crate::lifted(Role::Smoke, Anchor::all()) && !crate::lifted(Role::Menu(0), Anchor::TOP | Anchor::LEFT));
    }

    #[test]
    fn the_keyboard_draws_in_both_schemes_and_says_what_is_held() {
        let mut st = State::for_tests();
        st.osk.keymap = Keymap::from_names("de", "");
        let (w, h) = (1024.0, height((1024.0, 720.0), 1.0));
        for scheme in [Scheme::Dark, Scheme::Light] {
            for scale in [1.0, 1.5, 2.0] {
                let (canvas, hits) = testing::render(w, h, scale, scheme, None, None, |f| draw(f, &st));
                assert!(testing::hits_are_inside(&hits, w, h));
                // The board is opaque everywhere.
                assert!(canvas.data().chunks_exact(4).all(|p| p[3] == 255), "the board lets the desktop through");
                // A key for every place, each with its action.
                let keys: Vec<&crate::ui::Hit> = hits.iter().filter(|hit| matches!(hit.action, Action::Osk(_))).collect();
                assert_eq!(keys.len(), rows(false).iter().map(Vec::len).sum::<usize>());
            }
        }
        // A latched Shift and a held key are drawn differently from the
        // keyboard at rest, and the second view has other keys.
        let rest = testing::render(w, h, 1.0, Scheme::Dark, None, None, |f| draw(f, &st)).0;
        st.osk.press(Source::Pointer, Act::Mod(Mod::Shift));
        let latched = testing::render(w, h, 1.0, Scheme::Dark, None, None, |f| draw(f, &st)).0;
        assert!(rest.data() != latched.data());
        st.osk.press(Source::Touch(1), Act::Mod(Mod::Shift));
        let locked = testing::render(w, h, 1.0, Scheme::Dark, None, None, |f| draw(f, &st)).0;
        assert!(latched.data() != locked.data());
        st.osk.press(Source::Pointer, Act::More);
        let (more, hits) = testing::render(w, h, 1.0, Scheme::Dark, None, None, |f| draw(f, &st));
        assert!(locked.data() != more.data());
        assert!(hits.iter().any(|hit| hit.action == Action::Osk(Act::Key(code::F12))));
        assert!(!hits.iter().any(|hit| hit.action == Action::Osk(Act::Key(code::DIGIT_1))));
    }

    #[test]
    fn a_key_of_the_lock_screens_keyboard_is_its_symbol_and_its_text() {
        let Some(us) = keymap("us") else {
            return;
        };
        let name = |(sym, text): (xkb::Keysym, String)| (xkb::keysym_get_name(sym), text);
        assert_eq!(name(us.typed(code::Q, 0, false, false)), ("q".to_owned(), "q".to_owned()));
        assert_eq!(name(us.typed(code::Q, 0, true, false)), ("Q".to_owned(), "Q".to_owned()));
        assert_eq!(name(us.typed(code::DIGIT_1, 0, true, false)), ("exclam".to_owned(), "!".to_owned()));
        assert_eq!(name(us.typed(code::SPACE, 0, false, false)), ("space".to_owned(), " ".to_owned()));
        // The keys that answer and edit are known by their symbols; the
        // control characters they stand for are never text for a field.
        for (code, symbol) in [(code::ENTER, "Return"), (code::BACKSPACE, "BackSpace"), (code::TAB, "Tab"), (code::ESC, "Escape"), (code::DELETE, "Delete"), (code::LEFT, "Left"), (code::F1, "F1")] {
            assert_eq!(name(us.typed(code, 0, false, false)), (symbol.to_owned(), String::new()), "key {code}");
        }
        // Shift+Tab is the key that goes back.
        assert_eq!(name(us.typed(code::TAB, 0, true, false)).0, "ISO_Left_Tab");
        // The layout in use, and its third level.
        if let Some(de) = keymap("de") {
            assert_eq!(name(de.typed(code::Q, 0, false, true)), ("at".to_owned(), "@".to_owned()));
            assert_eq!(name(de.typed(code::Z, 0, true, false)).1, "Y");
            assert_eq!(name(de.typed(code::A + 9, 0, false, false)).1, "ö");
        }
        if let Some(both) = Keymap::from_names("us,in", ",") {
            assert_eq!(both.typed(code::A + 7, 0, false, false).1, "k");
            assert_eq!(both.typed(code::A + 7, 1, false, false).1, "क");
        }
    }

    #[test]
    fn the_lock_screens_keyboard_types_with_what_is_held_and_composes_accents() {
        let mut osk = Osk::default();
        // Before the compositor sent the session's keymap: the American one.
        assert_eq!(osk.typed(code::A, 0, Held::default()).map(|typed| typed.1), Some("a".to_owned()));
        osk.keymap = keymap("de");
        if osk.keymap.is_none() {
            return;
        }
        // Shift held for one key: what is held is asked before the press,
        // which lets go of it.
        osk.press(Source::Touch(1), Act::Mod(Mod::Shift));
        let held = osk.held_mods();
        assert!(held.shift && !held.ctrl && !held.altgr);
        osk.press(Source::Touch(1), Act::Key(code::A));
        assert_eq!(osk.typed(code::A, 0, held).map(|typed| typed.1), Some("A".to_owned()));
        assert_eq!(osk.held_mods(), Held::default());
        assert_eq!(osk.held_by(Source::Touch(1)), Some(code::A));
        assert_eq!(osk.held_by(Source::Pointer), None);
        osk.release(Source::Touch(1));
        assert_eq!(osk.held_by(Source::Touch(1)), None);
        // A key typed with Ctrl is its symbol, for the field to act on.
        let ctrl = Held { ctrl: true, ..Held::default() };
        assert_eq!(osk.typed(code::A, 0, ctrl).map(|(sym, _)| xkb::keysym_get_name(sym)), Some("a".to_owned()));
        // The accent, then the letter (where the system has a table of
        // such sequences for the locale).
        if Compose::new().is_some() {
            assert_eq!(osk.typed(code::EQUAL, 0, Held::default()), None, "the accent waits for its letter");
            assert_eq!(osk.typed(code::Q + 2, 0, Held::default()).map(|typed| typed.1), Some("é".to_owned()));
            assert_eq!(osk.typed(code::Q + 2, 0, Held::default()).map(|typed| typed.1), Some("e".to_owned()), "the accent was for one letter");
            // An accent that waited when the keyboard left is forgotten.
            assert_eq!(osk.typed(code::EQUAL, 0, Held::default()), None);
            osk.forget();
            assert_eq!(osk.typed(code::Q + 2, 0, Held::default()).map(|typed| typed.1), Some("e".to_owned()));
        } else {
            eprintln!("skipped: no compose table for this locale");
        }
        // Forgetting lets go of everything.
        osk.press(Source::Pointer, Act::Mod(Mod::Shift));
        osk.press(Source::Touch(2), Act::Key(code::BACKSPACE));
        osk.repeat = Some(Repeat { source: Source::Touch(2), code: code::BACKSPACE, held: Held::default(), due: Instant::now() });
        osk.forget();
        assert!(osk.repeat.is_none() && !osk.held(code::BACKSPACE) && osk.held_mods() == Held::default());
    }

    #[test]
    fn only_the_keys_that_edit_repeat_on_the_lock_screen() {
        for code in [code::BACKSPACE, code::DELETE, code::LEFT, code::RIGHT] {
            assert!(repeats(code), "key {code}");
        }
        // A letter held too long is not typed twice into a password that
        // cannot be read, and Enter does not answer twice.
        for code in [code::A, code::Q, code::DIGIT_1, code::SPACE, code::ENTER, code::ESC, code::TAB, code::UP, code::F1] {
            assert!(!repeats(code), "key {code}");
        }
        assert!(REPEAT_DELAY > REPEAT_EVERY);
    }

    #[test]
    fn a_board_is_drawn_where_it_is_put_and_a_secrets_keys_do_not_show_that_they_are_down() {
        let mut st = State::for_tests();
        st.osk.keymap = Keymap::from_names("us", "");
        let (w, h) = (1024.0, 720.0);
        let board = Rect::new(0.0, h - height((w, h), 1.0), w, height((w, h), 1.0));
        let render = |st: &State, secret: bool, pointer: Option<(f32, f32)>| testing::render(w, h, 1.0, Scheme::Dark, pointer, None, |f| draw_in(f, st, board, secret));
        let (rest, hits) = render(&st, true, None);
        // Every key lies in the board, and nothing is drawn above it.
        let keys: Vec<&crate::ui::Hit> = hits.iter().filter(|hit| matches!(hit.action, Action::Osk(_))).collect();
        assert_eq!(keys.len(), rows(false).iter().map(Vec::len).sum::<usize>());
        assert!(keys.iter().all(|hit| hit.rect.y >= board.y && hit.rect.bottom() <= h && hit.rect.x >= 0.0 && hit.rect.right() <= w));
        let above = (board.y as usize) * (w as usize) * 4;
        assert!(rest.data()[..above].iter().all(|byte| *byte == 0), "the board drew above itself");
        assert!(rest.data()[above..].chunks_exact(4).all(|p| p[3] == 255), "the board is opaque");
        assert_eq!(render(&st, false, None).0.data(), rest.data(), "at rest a secret's board looks like any other");
        // The letter a held down: seen on a board for plain text, not on
        // one for a secret. The pointer over a letter: the same.
        let a = keys.iter().find(|hit| hit.action == Action::Osk(Act::Key(code::A))).unwrap().rect.center();
        st.osk.press(Source::Touch(1), Act::Key(code::A));
        assert!(render(&st, false, None).0.data() != rest.data(), "a held key shows on a plain board");
        assert_eq!(render(&st, true, None).0.data(), rest.data(), "a held letter shows on a secret's board");
        assert_eq!(render(&st, true, Some(a)).0.data(), rest.data(), "the pointer over a letter shows on a secret's board");
        st.osk.release(Source::Touch(1));
        // The digits and the space bar are part of a secret too.
        for code in [code::DIGIT_1, code::SPACE, code::SLASH] {
            st.osk.press(Source::Touch(1), Act::Key(code));
            assert_eq!(render(&st, true, None).0.data(), rest.data(), "key {code}");
            st.osk.release(Source::Touch(1));
        }
        // What says nothing about the secret is shown: Shift waiting for
        // the next key, Backspace held, the pointer over Enter.
        st.osk.press(Source::Touch(1), Act::Key(code::BACKSPACE));
        assert!(render(&st, true, None).0.data() != rest.data());
        st.osk.release(Source::Touch(1));
        st.osk.press(Source::Pointer, Act::Mod(Mod::Shift));
        assert!(render(&st, true, None).0.data() != rest.data());
        st.osk.release_all();
        let enter = keys.iter().find(|hit| hit.action == Action::Osk(Act::Key(code::ENTER))).unwrap().rect.center();
        assert!(render(&st, true, Some(enter)).0.data() != rest.data());
    }

    #[test]
    fn the_keyboard_draws_at_the_largest_text_in_a_contrast_theme_and_without_a_keymap() {
        let mut st = State::for_tests();
        crate::ui::set_text_scale(225);
        let theme = boswas_ui::Theme::chosen(Scheme::Dark, "", "starlight");
        let (w, h) = (1024.0, height((1024.0, 720.0), 2.25));
        let (canvas, hits) = testing::render_with(crate::ui::Resources::new(theme), w, h, 1.0, Some((500.0, 100.0)), None, |f| draw(f, &st));
        crate::ui::set_text_scale(100);
        assert!(testing::hits_are_inside(&hits, w, h));
        assert!(canvas.data().chunks_exact(4).all(|p| p[3] == 255));
        // Several layouts: the space bar says which one the keys show.
        st.layouts = vec!["us".into(), "in".into()];
        st.layout = 1;
        st.osk.keymap = Keymap::from_names("us,in", ",");
        let (_, hits) = testing::render(w, h, 1.0, Scheme::Light, None, None, |f| draw(f, &st));
        assert!(testing::hits_are_inside(&hits, w, h));
    }
}
