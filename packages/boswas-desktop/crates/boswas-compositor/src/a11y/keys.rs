//! Which key events the screen reader is told about and which it takes
//! for itself: the rules of `org.freedesktop.a11y.KeyboardMonitor` as
//! Mutter 48 carries them out (`meta-a11y-manager.c`, and the "first
//! click" of a grabbed modifier in `meta-seat-impl.c`), without D-Bus.
//!
//! A client may
//!
//! * watch the keyboard: it is told every key event, which still reaches
//!   the focused program as usual;
//! * grab the keyboard: it is told every key event, and nobody else gets
//!   it (no shortcut, no program, no change of Caps Lock or Num Lock);
//! * grab modifiers (the screen reader's own: Insert, or Caps Lock in the
//!   laptop layout) and keystrokes (a key with an exact modifier mask): those
//!   keys, and every key pressed while a grabbed modifier is held, go to
//!   the client alone. A grabbed modifier pressed once on its own does
//!   nothing else; pressed twice within the key repeat delay, its second
//!   press is an ordinary key (a double Caps Lock still locks capitals).

use std::collections::{HashMap, HashSet};

/// Most modifiers and keystrokes one client may grab (Orca 48 grabs two
/// modifiers and about two hundred keystrokes).
pub const MAX_MODIFIERS: usize = 16;
pub const MAX_KEYSTROKES: usize = 2048;

/// Keysyms of Ctrl and Super (and of Meta and Hyper, which some layouts
/// give the Windows key): the screen reader's shortcut is Super+Ctrl+Enter.
const SHORTCUT_MODIFIERS: [u32; 8] = [0xffe3, 0xffe4, 0xffeb, 0xffec, 0xffe7, 0xffe8, 0xffed, 0xffee];

/// The XKB modifier bits of the state a key event carries, as X and Mutter
/// send them (libatspi reads Mod2 as Num Lock).
pub const SHIFT: u32 = 1 << 0;
pub const LOCK: u32 = 1 << 1;
pub const CONTROL: u32 = 1 << 2;
pub const MOD1: u32 = 1 << 3;
pub const MOD2: u32 = 1 << 4;
pub const MOD4: u32 = 1 << 6;
pub const MOD5: u32 = 1 << 7;

/// One key event as the `KeyEvent` signal carries it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct KeyEvent {
    pub released: bool,
    /// The modifiers held when the key went down or up (before this key
    /// changed them), as XKB bits.
    pub state: u32,
    pub keysym: u32,
    /// The character the key types, 0 for none.
    pub unichar: u32,
    /// The XKB keycode (evdev code + 8).
    pub keycode: u16,
}

/// What one client asked for.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Client {
    pub watch_all: bool,
    pub grab_all: bool,
    /// Keysyms of grabbed modifiers.
    pub modifiers: Vec<u32>,
    /// Grabbed keystrokes: (keysym, exact modifier mask).
    pub keystrokes: Vec<(u32, u32)>,
}

impl Client {
    fn is_empty(&self) -> bool {
        !self.watch_all && !self.grab_all && self.modifiers.is_empty() && self.keystrokes.is_empty()
    }
}

/// Why a request was refused.
#[derive(Debug, PartialEq, Eq)]
pub enum Refused {
    TooMany,
}

/// The clients by unique bus name, and what the keyboard is doing now.
#[derive(Debug, Default)]
pub struct Grabs {
    clients: HashMap<String, Client>,
    /// Keys whose press went to the clients alone: their release does too.
    grabbed_presses: HashSet<u32>,
    /// The first-click rule: the last key seen and when, whether the first
    /// release of a lone grabbed modifier was seen, and the grabbed
    /// modifiers whose second press was let through (their release is
    /// ordinary too).
    last_keysym: u32,
    last_time: u32,
    saw_first_release: bool,
    pressed_modifiers: HashSet<u32>,
}

impl Grabs {
    /// Whether any client asked for anything: otherwise key events take
    /// their usual way at no cost.
    pub fn is_active(&self) -> bool {
        !self.clients.is_empty()
    }

    pub fn watch(&mut self, name: &str, on: bool) {
        self.update(name, |client| client.watch_all = on);
    }

    pub fn grab(&mut self, name: &str, on: bool) {
        self.update(name, |client| client.grab_all = on);
    }

    /// Replaces the client's grabbed modifiers and keystrokes. The modifiers
    /// of the screen reader's own shortcut (Super, Ctrl) are never taken as
    /// grabbed modifiers: a lone grabbed modifier does not reach the
    /// keyboard's state, and Super+Ctrl+Enter must always be seen.
    pub fn set_key_grabs(&mut self, name: &str, mut modifiers: Vec<u32>, keystrokes: Vec<(u32, u32)>) -> Result<(), Refused> {
        if modifiers.len() > MAX_MODIFIERS || keystrokes.len() > MAX_KEYSTROKES {
            return Err(Refused::TooMany);
        }
        modifiers.retain(|sym| !SHORTCUT_MODIFIERS.contains(sym));
        self.update(name, |client| {
            client.modifiers = modifiers;
            client.keystrokes = keystrokes;
        });
        Ok(())
    }

    fn update(&mut self, name: &str, change: impl FnOnce(&mut Client)) {
        let client = self.clients.entry(name.to_owned()).or_default();
        change(client);
        if client.is_empty() {
            self.clients.remove(name);
        }
        self.forget_stale_presses();
    }

    /// The client left the bus (or the screen reader was stopped): its
    /// grabs end at once.
    pub fn remove(&mut self, name: &str) {
        self.clients.remove(name);
        self.forget_stale_presses();
    }

    /// Ends every grab.
    pub fn clear(&mut self) {
        self.clients.clear();
        self.grabbed_presses.clear();
        self.pressed_modifiers.clear();
    }

    /// With nobody grabbing, a key held down now is released normally.
    fn forget_stale_presses(&mut self) {
        if self.clients.is_empty() {
            self.grabbed_presses.clear();
            self.pressed_modifiers.clear();
        }
    }

    fn is_grabbed_modifier(&self, keysym: u32) -> bool {
        self.clients.values().any(|client| client.modifiers.contains(&keysym))
    }

    /// Whether this event of `keysym` (its symbol without modifiers) is the
    /// lone press or release of a grabbed modifier, which goes to the
    /// clients alone and must not change the keyboard's state. Called for
    /// every key event, in order; `time` in milliseconds.
    pub fn first_click(&mut self, keysym: u32, time: u32, pressed: bool, repeat_delay: u32) -> bool {
        let same = keysym == self.last_keysym;
        let soon = time.wrapping_sub(self.last_time) < repeat_delay;
        self.last_keysym = keysym;
        self.last_time = time;
        if !self.is_grabbed_modifier(keysym) {
            return false;
        }
        if !pressed && self.pressed_modifiers.remove(&keysym) {
            // The release of a second press that was let through.
            return false;
        }
        if same && soon {
            if pressed && self.saw_first_release {
                // The second press, in time: an ordinary key.
                self.saw_first_release = false;
                self.pressed_modifiers.insert(keysym);
                return false;
            }
            // The first release: wait for a second press.
            self.saw_first_release = true;
            return true;
        }
        // Another key, the first press, or too late for a double press.
        self.saw_first_release = false;
        true
    }

    fn grabs(&self, client: &Client, keysym: u32, state: u32) -> bool {
        client.grab_all
            || client.modifiers.iter().any(|&modifier| keysym == modifier || self.grabbed_presses.contains(&modifier))
            || client.keystrokes.iter().any(|&(sym, mods)| sym == keysym && mods == state)
    }

    /// A key event: who is told about it (unique bus names), and whether it
    /// goes to them alone (`true`: nobody else may see it). `first_click`
    /// is what [`Grabs::first_click`] said about it.
    pub fn key(&mut self, event: &KeyEvent, first_click: bool) -> (Vec<String>, bool) {
        let keysym = event.keysym;
        let mut told: Vec<String> =
            self.clients.iter().filter(|(_, client)| client.watch_all || self.grabs(client, keysym, event.state)).map(|(name, _)| name.clone()).collect();
        told.sort();
        // The second press of a double-pressed modifier is ordinary.
        if self.is_grabbed_modifier(keysym) && !first_click {
            return (told, false);
        }
        let grabbed = if event.released {
            self.grabbed_presses.remove(&keysym)
        } else {
            let held = self.grabbed_presses.contains(&keysym);
            let grabs = self.clients.values().any(|client| self.grabs(client, keysym, event.state));
            if grabs {
                self.grabbed_presses.insert(keysym);
            }
            held || grabs
        };
        (told, grabbed)
    }
}

/// The modifier bits of a key event from the keyboard's modifier state.
pub fn state_bits(shift: bool, caps_lock: bool, ctrl: bool, alt: bool, num_lock: bool, logo: bool, level3: bool) -> u32 {
    let mut bits = 0;
    for (on, bit) in [(shift, SHIFT), (caps_lock, LOCK), (ctrl, CONTROL), (alt, MOD1), (num_lock, MOD2), (logo, MOD4), (level3, MOD5)] {
        if on {
            bits |= bit;
        }
    }
    bits
}

#[cfg(test)]
mod tests {
    use super::*;

    const INSERT: u32 = 0xff63;
    const CAPS: u32 = 0xffe5;
    const KEY_H: u32 = 0x68;
    const KP_ADD: u32 = 0xffab;
    const CTRL_L: u32 = 0xffe3;
    const DELAY: u32 = 400;

    fn press(keysym: u32, state: u32) -> KeyEvent {
        KeyEvent { released: false, state, keysym, unichar: 0, keycode: 0 }
    }

    fn release(keysym: u32, state: u32) -> KeyEvent {
        KeyEvent { released: true, ..press(keysym, state) }
    }

    /// One event through both rules, as the compositor runs them.
    fn feed(grabs: &mut Grabs, event: KeyEvent, time: u32) -> (Vec<String>, bool, bool) {
        let first = grabs.first_click(event.keysym, time, !event.released, DELAY);
        let (told, grabbed) = grabs.key(&event, first);
        (told, grabbed, first)
    }

    #[test]
    fn the_shortcuts_modifiers_are_never_grabbed_modifiers() {
        // A screen reader (or code running inside it) that names Super and
        // Ctrl as its modifiers would keep them from the keyboard's state,
        // and Super+Ctrl+Enter could no longer stop it.
        const SUPER_L: u32 = 0xffeb;
        let mut grabs = Grabs::default();
        grabs.set_key_grabs(":1.9", vec![SUPER_L, CTRL_L, INSERT], Vec::new()).unwrap();
        assert!(!grabs.first_click(SUPER_L, 0, true, DELAY), "Super's press changes the keyboard's state as usual");
        assert!(!grabs.first_click(CTRL_L, 10, true, DELAY));
        assert!(grabs.first_click(INSERT, 20, true, DELAY), "Insert is still the screen reader's own");
    }

    fn orca() -> Grabs {
        let mut grabs = Grabs::default();
        grabs.watch(":1.7", true);
        grabs.set_key_grabs(":1.7", vec![INSERT, 0xff9e], vec![(KP_ADD, 0)]).unwrap();
        grabs
    }

    #[test]
    fn nothing_asked_nothing_changes() {
        let mut grabs = Grabs::default();
        assert!(!grabs.is_active());
        assert_eq!(feed(&mut grabs, press(KEY_H, 0), 0), (vec![], false, false));
    }

    #[test]
    fn a_watcher_is_told_every_key_and_takes_none() {
        let mut grabs = Grabs::default();
        grabs.watch(":1.7", true);
        assert!(grabs.is_active());
        assert_eq!(feed(&mut grabs, press(KEY_H, 0), 0), (vec![":1.7".into()], false, false));
        assert_eq!(feed(&mut grabs, release(KEY_H, 0), 10), (vec![":1.7".into()], false, false));
        grabs.watch(":1.7", false);
        assert!(!grabs.is_active(), "unwatching with no grabs forgets the client");
    }

    #[test]
    fn a_keyboard_grab_takes_every_key_until_it_ends() {
        let mut grabs = Grabs::default();
        grabs.grab(":1.9", true);
        assert_eq!(feed(&mut grabs, press(KEY_H, 0), 0), (vec![":1.9".into()], true, false));
        assert_eq!(feed(&mut grabs, release(KEY_H, 0), 5), (vec![":1.9".into()], true, false));
        grabs.grab(":1.9", false);
        assert_eq!(feed(&mut grabs, press(KEY_H, 0), 10), (vec![], false, false));
    }

    #[test]
    fn keys_pressed_with_the_screen_reader_modifier_go_to_it_alone() {
        let mut grabs = orca();
        // Insert down (its lone press: taken, the keyboard state untouched).
        assert_eq!(feed(&mut grabs, press(INSERT, 0), 0), (vec![":1.7".into()], true, true));
        // H while Insert is held: taken.
        assert_eq!(feed(&mut grabs, press(KEY_H, 0), 100), (vec![":1.7".into()], true, false));
        assert_eq!(feed(&mut grabs, release(KEY_H, 0), 150), (vec![":1.7".into()], true, false));
        assert_eq!(feed(&mut grabs, release(INSERT, 0), 200).1, true);
        // H on its own again reaches the program (and the watcher hears it).
        assert_eq!(feed(&mut grabs, press(KEY_H, 0), 1000), (vec![":1.7".into()], false, false));
    }

    #[test]
    fn a_double_press_of_the_modifier_is_an_ordinary_key() {
        let mut grabs = Grabs::default();
        grabs.set_key_grabs(":1.7", vec![CAPS], vec![]).unwrap();
        let first = feed(&mut grabs, press(CAPS, 0), 0);
        assert!(first.1 && first.2, "the first press is the screen reader's");
        assert!(feed(&mut grabs, release(CAPS, 0), 50).2, "so is its release");
        let second = feed(&mut grabs, press(CAPS, 0), 120);
        assert!(!second.1 && !second.2, "the second press in time locks capitals as usual");
        let second_release = feed(&mut grabs, release(CAPS, LOCK), 160);
        assert!(!second_release.1 && !second_release.2);
        // Too slow for a double press: both presses are the screen reader's.
        assert!(feed(&mut grabs, press(CAPS, LOCK), 2000).2);
        assert!(feed(&mut grabs, release(CAPS, LOCK), 2050).2);
        assert!(feed(&mut grabs, press(CAPS, LOCK), 3000).2, "{DELAY} ms passed");
    }

    #[test]
    fn keystrokes_match_their_exact_modifiers() {
        let mut grabs = orca();
        assert!(feed(&mut grabs, press(KP_ADD, 0), 0).1, "the keypad key with no modifier");
        assert!(feed(&mut grabs, release(KP_ADD, 0), 10).1);
        assert!(!feed(&mut grabs, press(KP_ADD, MOD2), 20).1, "with Num Lock it types");
        assert!(!feed(&mut grabs, press(KP_ADD, SHIFT), 30).1);
    }

    #[test]
    fn a_held_key_released_after_the_grab_ended_is_released_normally() {
        let mut grabs = Grabs::default();
        grabs.grab(":1.9", true);
        assert!(feed(&mut grabs, press(KEY_H, 0), 0).1);
        grabs.remove(":1.9");
        assert!(!grabs.is_active());
        assert_eq!(feed(&mut grabs, release(KEY_H, 0), 10), (vec![], false, false));
    }

    #[test]
    fn ctrl_reaches_programs_and_the_watcher_hears_it() {
        // Orca stops speaking on Ctrl: it watches, it does not take it.
        let mut grabs = orca();
        assert_eq!(feed(&mut grabs, press(CTRL_L, 0), 0), (vec![":1.7".into()], false, false));
    }

    #[test]
    fn requests_are_bounded() {
        let mut grabs = Grabs::default();
        assert_eq!(grabs.set_key_grabs(":1.1", vec![1; MAX_MODIFIERS + 1], vec![]), Err(Refused::TooMany));
        assert_eq!(grabs.set_key_grabs(":1.1", vec![], vec![(1, 0); MAX_KEYSTROKES + 1]), Err(Refused::TooMany));
        assert!(!grabs.is_active());
    }

    #[test]
    fn the_state_bits_are_the_xkb_ones() {
        assert_eq!(state_bits(true, false, true, false, false, false, false), SHIFT | CONTROL);
        assert_eq!(state_bits(false, true, false, true, true, true, true), LOCK | MOD1 | MOD2 | MOD4 | MOD5);
    }
}
