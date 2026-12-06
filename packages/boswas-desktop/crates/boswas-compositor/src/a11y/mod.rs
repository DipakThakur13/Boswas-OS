//! The screen reader: Super+Ctrl+Enter starts and stops it (Windows'
//! Narrator shortcut), also on the lock screen and the login screen, and
//! the compositor gives it the keyboard interface it needs on Wayland.
//!
//! The screen reader is the program `[screen_reader] command` names (Orca,
//! `/usr/bin/orca`): only the system files may name it, as for the shell and
//! the input method, because it is the one program allowed to watch the
//! keyboard. It is started at sign-in when `[screen_reader] enabled` says
//! so (Settings > Accessibility > Narrator, "Start Narrator after sign-in"),
//! by the shortcut when `[screen_reader] shortcut` allows it, and by the
//! `screen-reader` command of the control socket (Settings' switch).
//!
//! Orca 48 reads the keyboard through libatspi's "a11y manager" device:
//! the interface `org.freedesktop.a11y.KeyboardMonitor` of Mutter 48, served
//! by `bus.rs` with the rules of `keys.rs`. The shortcut itself is never
//! taken by a grab, so a screen reader that hangs with the keyboard grabbed
//! can always be stopped.

pub mod bus;
pub mod keys;

use std::{
    process::Child,
    sync::{Arc, Mutex},
};

use smithay::input::keyboard::ModifiersState;
use tracing::{info, warn};

use crate::state::Boswas;

use self::{
    bus::{Service, Shared},
    keys::KeyEvent,
};

/// The screen reader process and its keyboard interface.
#[derive(Default)]
pub struct ScreenReader {
    child: Option<Child>,
    /// Stopped screen readers not yet reaped, and when they were asked to
    /// end.
    stopping: Vec<(Child, std::time::Instant)>,
    shared: Arc<Mutex<Shared>>,
    /// Started at the first start of the screen reader; it stays.
    service: Option<Service>,
    /// The keycode of the shortcut's key while it is held: its release is
    /// the compositor's too, whatever a grab says.
    shortcut_key: Option<u32>,
}

impl ScreenReader {
    pub fn running(&self) -> bool {
        self.child.is_some()
    }

    /// Whether a client asked for key events now.
    fn monitoring(&self) -> bool {
        self.service.is_some() && self.shared.lock().map(|shared| shared.grabs.is_active()).unwrap_or(false)
    }
}

/// How a window of the switcher or Task View is read out.
pub fn window_line(title: &str, index: usize, count: usize) -> String {
    let title = if title.trim().is_empty() { "Untitled window" } else { title.trim() };
    format!("{title}, {} of {count}", index + 1)
}

/// How long a stopped screen reader may take to end before it is killed.
const STOP_GRACE: std::time::Duration = std::time::Duration::from_secs(5);

/// The screen reader's shortcut: Super+Ctrl+Enter (either Enter key)
/// unless `[shortcuts] screen_reader` chose other keys. The screen reader
/// can never grab it.
pub fn is_toggle(bindings: &crate::shortcuts::Bindings, mods: &ModifiersState, sym: u32) -> bool {
    bindings.is("screen_reader", mods, sym)
}

/// The modifier bits a key event carries for `mods`.
pub fn state_of(mods: &ModifiersState) -> u32 {
    keys::state_bits(mods.shift, mods.caps_lock, mods.ctrl, mods.alt, mods.num_lock, mods.logo, mods.iso_level3_shift)
}

/// Where the screen reader of the login screen keeps its settings: in the
/// runtime directory, gone with the login screen (the greeter's account
/// has no home of its own to write to).
fn login_screen_dirs() -> Vec<(&'static str, std::path::PathBuf)> {
    let Some(runtime) = std::env::var_os("XDG_RUNTIME_DIR").map(std::path::PathBuf::from) else {
        return Vec::new();
    };
    let base = runtime.join("boswas-screen-reader");
    vec![("XDG_DATA_HOME", base.join("data")), ("XDG_CONFIG_HOME", base.join("config")), ("XDG_CACHE_HOME", base.join("cache"))]
}

impl Boswas {
    /// Starts the screen reader, or stops it.
    pub fn toggle_screen_reader(&mut self) {
        let on = !self.screen_reader.running();
        self.set_screen_reader(on);
    }

    /// Starts or stops the screen reader; whether it runs afterwards.
    pub fn set_screen_reader(&mut self, on: bool) -> bool {
        if on && !self.screen_reader.running() {
            self.start_screen_reader();
        } else if !on && self.screen_reader.running() {
            self.stop_screen_reader();
        }
        self.screen_reader.running()
    }

    /// Starts the screen reader again with its preferences window open
    /// (Orca's `--setup`): voice, speed, pitch, what it reads while typing.
    /// It is the same program, started by the compositor, so it keeps the
    /// keyboard.
    pub fn screen_reader_preferences(&mut self) {
        if self.screen_reader.running() {
            self.stop_screen_reader();
        }
        self.start_screen_reader_with(&["--setup"]);
    }

    fn start_screen_reader(&mut self) {
        self.start_screen_reader_with(&[]);
    }

    fn start_screen_reader_with(&mut self, extra: &[&str]) {
        let mut command = self.config.screen_reader.command.clone();
        if !command.is_empty() {
            command.extend(extra.iter().map(|arg| (*arg).to_owned()));
        }
        let Some((program, args)) = command.split_first() else {
            warn!("screen reader: [screen_reader] command is empty; nothing to start");
            return;
        };
        let reader = &mut self.screen_reader;
        if reader.service.is_none() {
            reader.service = Some(Service::start(Arc::clone(&reader.shared)));
        }
        let mut cmd = std::process::Command::new(program);
        cmd.args(args)
            .env("WAYLAND_DISPLAY", &self.socket_name)
            .env("XDG_CURRENT_DESKTOP", "Boswas")
            .env("XDG_SESSION_TYPE", "wayland")
            .env_remove("WAYLAND_SOCKET")
            .env_remove("BOSWAS_COMPOSITOR_FD")
            .env_remove("NO_AT_BRIDGE")
            .stdin(std::process::Stdio::null());
        // Orca 48 reads the X keymap with `xkbcomp $DISPLAY` and stops when
        // DISPLAY is not set at all. Without an X server (the login screen)
        // it is empty: xkbcomp fails quietly and Orca goes on.
        match self.x_display {
            Some(display) => cmd.env("DISPLAY", format!(":{display}")),
            None => cmd.env("DISPLAY", ""),
        };
        if self.config.is_login_screen() {
            for (variable, dir) in login_screen_dirs() {
                if std::fs::create_dir_all(&dir).is_ok() {
                    cmd.env(variable, dir);
                }
            }
        }
        // The process ID is allowed before the screen reader can first
        // call, under the same lock the bus threads check it with.
        let mut shared = reader.shared.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        match cmd.spawn() {
            Ok(child) => {
                shared.disallow();
                shared.allowed = Some(child.id());
                info!("screen reader started: {} (process {})", command.join(" "), child.id());
                reader.child = Some(child);
            }
            Err(err) => warn!("screen reader: could not start {program}: {err}"),
        }
    }

    fn stop_screen_reader(&mut self) {
        let reader = &mut self.screen_reader;
        let Some(child) = reader.child.take() else {
            return;
        };
        // Nobody may call from now on, before the process can end.
        reader.shared.lock().unwrap_or_else(|poisoned| poisoned.into_inner()).disallow();
        if let Some(pid) = rustix::process::Pid::from_raw(child.id() as i32) {
            let _ = rustix::process::kill_process(pid, rustix::process::Signal::TERM);
        }
        info!("screen reader stopped (process {})", child.id());
        reader.stopping.push((child, std::time::Instant::now()));
    }

    /// Collects a screen reader that ended (it is not started again by
    /// itself: its own "quit" command ends it too). Run once a second.
    pub fn reap_screen_reader(&mut self) {
        let reader = &mut self.screen_reader;
        reader.stopping.retain_mut(|(child, asked)| match child.try_wait() {
            Ok(None) => {
                // Asked to stop (it says so, and saves its settings), still
                // there after a while: ended by force.
                if asked.elapsed() >= STOP_GRACE {
                    let _ = child.kill();
                }
                true
            }
            _ => false,
        });
        let Some(child) = reader.child.as_mut() else {
            return;
        };
        // Checked and forgotten under the lock the bus threads hold while
        // they compare process IDs: once reaped, the ID may be reused.
        let mut shared = reader.shared.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let ended = match child.try_wait() {
            Ok(None) => return,
            Ok(Some(status)) => status.to_string(),
            Err(err) => err.to_string(),
        };
        shared.disallow();
        drop(shared);
        reader.child = None;
        info!("screen reader ended: {ended}");
    }

    /// The session started: the screen reader too, when Settings says so.
    pub fn start_screen_reader_at_sign_in(&mut self) {
        if self.config.screen_reader.enabled {
            self.set_screen_reader(true);
        }
    }

    /// The screen reader's part of a key event, before it takes its usual
    /// way. `None`: the key event takes its usual way, and the screen
    /// reader is told about it by [`Boswas::screen_reader_key`]; `Some`: it
    /// was the lone press or release of a grabbed modifier, which went to
    /// the screen reader alone and must not reach the keyboard's state.
    pub fn screen_reader_first_click(&mut self, keycode: u32, base_sym: u32, pressed: bool, mods: &ModifiersState, time: u32) -> Option<()> {
        // The shortcut's key goes its usual way, press and release.
        if pressed && is_toggle(&self.config.bindings, mods, base_sym) && self.config.screen_reader.shortcut {
            self.screen_reader.shortcut_key = Some(keycode);
            return None;
        }
        if !pressed && self.screen_reader.shortcut_key == Some(keycode) {
            self.screen_reader.shortcut_key = None;
            return None;
        }
        if !self.screen_reader.monitoring() {
            return None;
        }
        let repeat_delay = self.config.keyboard.repeat_delay.max(0) as u32;
        let reader = &self.screen_reader;
        let mut shared = reader.shared.lock().ok()?;
        let first = shared.grabs.first_click(base_sym, time, pressed, repeat_delay);
        if !first {
            return None;
        }
        let event = KeyEvent { released: !pressed, state: state_of(mods), keysym: base_sym, unichar: 0, keycode: keycode as u16 };
        let (to, _) = shared.grabs.key(&event, true);
        drop(shared);
        if let Some(service) = &reader.service {
            service.send(to, event);
        }
        Some(())
    }

    /// Tells the screen reader about a key event that takes its usual way;
    /// `true` when it grabbed it (nobody else may see it).
    pub fn screen_reader_key(&mut self, keycode: u32, keysym: u32, unichar: u32, pressed: bool, mods: &ModifiersState) -> bool {
        if self.screen_reader.shortcut_key == Some(keycode) || !self.screen_reader.monitoring() {
            return false;
        }
        let reader = &self.screen_reader;
        let Ok(mut shared) = reader.shared.lock() else {
            return false;
        };
        let event = KeyEvent { released: !pressed, state: state_of(mods), keysym, unichar, keycode: keycode as u16 };
        let (to, grabbed) = shared.grabs.key(&event, false);
        drop(shared);
        if let Some(service) = &reader.service {
            service.send(to, event);
        }
        grabbed
    }

    /// What the compositor's own surfaces (the window switcher, Task View,
    /// the window menu) select is read out by the screen reader: the shell
    /// puts it in its tree as a live region (`announce` event).
    pub fn announce(&mut self, text: String) {
        if self.screen_reader.running() && !text.is_empty() {
            self.ipc_event("announce", serde_json::json!({ "text": text }));
        }
    }

    /// The selected window of the switcher, for the screen reader.
    pub fn announce_switcher(&mut self) {
        let Some(switcher) = &self.switcher else {
            return;
        };
        let (index, count) = (switcher.index, switcher.order.len());
        let title = switcher.selected().and_then(|id| self.window_by_id(id)).map(|w| w.title()).unwrap_or_default();
        self.announce(window_line(&title, index, count));
    }

    /// The `screen-reader` answer of the control socket.
    pub fn screen_reader_json(&self) -> serde_json::Value {
        serde_json::json!({
            "running": self.screen_reader.running(),
            "shortcut": self.config.screen_reader.shortcut,
            "available": self.config.screen_reader.command.first().is_some_and(|program| std::path::Path::new(program).is_file()),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use smithay::input::keyboard::keysyms;

    fn mods(logo: bool, ctrl: bool, alt: bool, shift: bool) -> ModifiersState {
        ModifiersState { logo, ctrl, alt, shift, ..ModifiersState::default() }
    }

    #[test]
    fn super_ctrl_enter_is_the_shortcut() {
        assert!(is_toggle(&crate::shortcuts::Bindings::default(), &mods(true, true, false, false), keysyms::KEY_Return));
        assert!(is_toggle(&crate::shortcuts::Bindings::default(), &mods(true, true, false, false), keysyms::KEY_KP_Enter));
        assert!(!is_toggle(&crate::shortcuts::Bindings::default(), &mods(true, false, false, false), keysyms::KEY_Return));
        assert!(!is_toggle(&crate::shortcuts::Bindings::default(), &mods(false, true, false, false), keysyms::KEY_Return));
        assert!(!is_toggle(&crate::shortcuts::Bindings::default(), &mods(true, true, false, true), keysyms::KEY_Return));
        assert!(!is_toggle(&crate::shortcuts::Bindings::default(), &mods(true, true, true, false), keysyms::KEY_Return));
        assert!(!is_toggle(&crate::shortcuts::Bindings::default(), &mods(true, true, false, false), keysyms::KEY_space));
    }

    #[test]
    fn windows_are_read_with_their_place() {
        assert_eq!(window_line("Files", 0, 3), "Files, 1 of 3");
        assert_eq!(window_line("  ", 2, 3), "Untitled window, 3 of 3");
    }

    #[test]
    fn the_state_follows_the_modifiers() {
        let mut m = mods(true, true, false, false);
        m.num_lock = true;
        assert_eq!(state_of(&m), keys::MOD4 | keys::CONTROL | keys::MOD2);
    }

    #[test]
    fn the_login_screen_reader_keeps_its_settings_in_the_runtime_directory() {
        // XDG_RUNTIME_DIR is set in any session and in the tests' runner;
        // when it is not, nothing is set and the defaults apply.
        if std::env::var_os("XDG_RUNTIME_DIR").is_none() {
            assert!(login_screen_dirs().is_empty());
            return;
        }
        let dirs = login_screen_dirs();
        assert_eq!(dirs.iter().map(|(v, _)| *v).collect::<Vec<_>>(), ["XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"]);
        assert!(dirs.iter().all(|(_, d)| d.to_string_lossy().contains("boswas-screen-reader")));
    }
}
