//! Recording a key combination for Settings' shortcut editor
//! (`capture-keys` on the control socket).
//!
//! A program asks for the next combination the person presses; the
//! compositor answers with it as `[shortcuts]` writes it (`Super+Shift+S`),
//! so the editor sees exactly what the compositor will match, on any
//! keyboard layout. While it waits, the combinations reach neither the
//! shortcuts nor the application: Super+E is recorded, not run.
//!
//! The rules that keep this from being a way to take the keyboard:
//!
//! * Only the program whose window has the keyboard may ask: the control
//!   connection's peer (kernel credentials) must be the process of the
//!   focused Wayland client. Moving the keyboard elsewhere ends the
//!   recording.
//! * Super+L, Ctrl+Alt+Del, the screen reader's shortcut, Ctrl+Alt+F1 to F12
//!   and the media keys keep working and are never recorded; locking ends the
//!   recording.
//! * One recording at a time, for at most 30 seconds; Escape on its own
//!   cancels it.

use std::time::{Duration, Instant};

use serde_json::{json, Value};

use crate::{shortcuts::Combo, state::Boswas};

/// The longest a recording may wait.
pub const MAX_WAIT: Duration = Duration::from_secs(30);
/// How long it waits when the request does not say.
pub const DEFAULT_WAIT: Duration = Duration::from_secs(15);

/// A recording waiting for its keys.
pub struct KeyCapture {
    connection: u64,
    request_id: Value,
    /// The process that asked and whose window has the keyboard.
    pid: i32,
    deadline: Instant,
}

/// What a recorded combination is answered with: its written form, or why
/// it cannot be a shortcut (the editor says so and waits for other keys).
pub fn answer(combo: Combo) -> Value {
    match crate::shortcuts::key_name(combo.key) {
        None => json!({ "keys": null, "unusable": "this key cannot be part of a shortcut" }),
        Some(_) => json!({ "keys": combo.text(), "unusable": combo.unusable() }),
    }
}

impl Boswas {
    /// The process of the client whose surface has the keyboard.
    fn keyboard_client_pid(&self) -> Option<i32> {
        use smithay::reexports::wayland_server::Resource;
        let surface = self.keyboard_surface()?;
        let client = surface.client()?;
        client.get_credentials(&self.display_handle).ok().map(|credentials| credentials.pid)
    }

    /// `capture-keys` from control connection `connection` (whose peer is
    /// `peer`): `Some(reply)` when it is refused, `None` when the answer
    /// comes with the keys.
    pub fn start_key_capture(&mut self, connection: u64, request_id: Value, peer: Option<i32>, seconds: Option<f64>) -> Option<Value> {
        let refuse = |error: &str| Some(json!({ "id": request_id, "ok": false, "error": error }));
        if self.lock.locked {
            return refuse("the session is locked");
        }
        let Some(pid) = peer.filter(|pid| *pid > 0) else {
            return refuse("the program asking is not known");
        };
        if self.keyboard_client_pid() != Some(pid) {
            return refuse("only the program whose window has the keyboard can record keys");
        }
        self.cancel_key_capture("another recording started");
        let wait = seconds
            .filter(|s| s.is_finite() && *s > 0.0)
            .map_or(DEFAULT_WAIT, Duration::from_secs_f64)
            .min(MAX_WAIT);
        self.key_capture = Some(KeyCapture { connection, request_id, pid, deadline: Instant::now() + wait });
        None
    }

    /// Whether a key press goes to the recording (the caller has already
    /// let the keys that are never recorded through).
    pub fn capturing_keys(&mut self) -> bool {
        let Some(capture) = &self.key_capture else {
            return false;
        };
        if self.keyboard_client_pid() != Some(capture.pid) {
            self.cancel_key_capture("the keyboard went to another window");
            return false;
        }
        true
    }

    /// The combination that was pressed: the answer to the recording.
    /// Escape on its own cancels.
    pub fn finish_key_capture(&mut self, combo: Combo) {
        let Some(capture) = self.key_capture.take() else {
            return;
        };
        let data = if combo == (Combo { mods: 0, key: smithay::input::keyboard::keysyms::KEY_Escape }) {
            json!({ "cancelled": true })
        } else {
            answer(combo)
        };
        let reply = json!({ "id": capture.request_id, "ok": true, "data": data });
        self.ipc_send(capture.connection, &reply);
    }

    /// Ends a recording without keys (`why` goes into the answer).
    pub fn cancel_key_capture(&mut self, why: &str) {
        if let Some(capture) = self.key_capture.take() {
            let reply = json!({ "id": capture.request_id, "ok": true, "data": { "cancelled": true, "why": why } });
            self.ipc_send(capture.connection, &reply);
        }
    }

    /// Ends a recording that waited too long, or whose program went away.
    pub fn key_capture_tick(&mut self) {
        let expired = self.key_capture.as_ref().is_some_and(|c| Instant::now() >= c.deadline || !self.ipc.is_open(c.connection));
        if expired {
            self.cancel_key_capture("no keys were pressed");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::shortcuts::{ALT, CTRL, SHIFT, SUPER};
    use smithay::input::keyboard::keysyms;

    #[test]
    fn a_recorded_combination_is_answered_as_the_configuration_writes_it() {
        let combo = Combo { mods: SUPER | SHIFT, key: keysyms::KEY_s };
        assert_eq!(answer(combo), json!({ "keys": "Super+Shift+S", "unusable": null }));
        // Keys that can never be a shortcut on their own are said so.
        let typing = answer(Combo { mods: SHIFT, key: keysyms::KEY_q });
        assert_eq!(typing["keys"], "Shift+Q");
        assert!(typing["unusable"].as_str().unwrap().contains("Super, Ctrl or Alt"));
        let vt = answer(Combo { mods: CTRL | ALT, key: keysyms::KEY_F3 });
        assert!(vt["unusable"].as_str().unwrap().contains("other screens"));
        // A key without a name (a dead key, a media key) cannot be written.
        assert_eq!(answer(Combo { mods: SUPER, key: keysyms::KEY_dead_acute })["keys"], Value::Null);
    }
}
