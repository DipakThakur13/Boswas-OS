//! Switch user.
//!
//! **On the desktop.** "Switch user" on the Ctrl+Alt+Del screen and in
//! Start's account menu asks the compositor (`switch-user`): it locks the
//! session first, then has boswas-sysops start another person's sign-in
//! screen on the next free virtual terminal, in front of the locked session
//! (the compositor's logind.rs, boswas-sysops' switchuser.py). The only way
//! back into this session is its own lock screen. The entries are offered
//! where the compositor says the helper is there (`switch_user` in its
//! settings); everything the lock closes (dialogs, flyouts, the questions
//! of the network and Bluetooth agents) is closed by the lock the switch
//! starts with.
//!
//! **On the sign-in screen.** The people who are signed in already
//! (logind's local graphical sessions on seat0) are marked in the list.
//! Choosing one shows "Go to this account": logind brings that session to
//! the front (ActivateSession; polkit's `org.freedesktop.login1.chvt`
//! allows it for the active session), where its lock screen asks for the
//! password. A sign-in by name for a person who is signed in goes to their
//! session too: one session per person, as the desktop's services
//! (notifications, the tray, the agents) exist once per person. Only a
//! locked session is brought to the front from here. A sign-in screen
//! started for switching (`boswas-greeter --switch`,
//! `BOSWAS_GREETER_SWITCH=1`) ends once it has handed over, and its greetd
//! with it; the first sign-in screen stays.

use crate::{
    action::Action,
    lock::{Act, AuthView},
    Shell,
    ui::{ButtonKind, Frame, Rect},
};

const LOGIN1: &str = "org.freedesktop.login1";
const MANAGER_PATH: &str = "/org/freedesktop/login1";
const MANAGER: &str = "org.freedesktop.login1.Manager";
const SESSION: &str = "org.freedesktop.login1.Session";
/// Sessions read at most (a seat has a handful).
const MAX_SESSIONS: usize = 64;

/// The hint under a signed-in person's name on the sign-in screen.
pub const SIGNED_IN_HINT: &str = "Signed in. Go to this account: its lock screen asks for the password.";
/// What the list says under a signed-in person's name.
pub const SIGNED_IN: &str = "Signed in";

/// A person with a session on this screen.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SignedIn {
    /// The login name.
    pub user: String,
    /// logind's session id.
    pub session: String,
    /// The session's lock is in force (its LockedHint).
    pub locked: bool,
}

/// One session as logind describes it.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct RawSession {
    pub id: String,
    pub user: String,
    pub seat: String,
    pub class: String,
    pub kind: String,
    pub remote: bool,
    pub state: String,
    pub locked: bool,
}

/// A session id is a short token logind made up.
fn plausible_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

/// The people signed in on this screen: local graphical user sessions on
/// seat0 that are not ending, one per person (a locked one first).
pub fn signed_in(sessions: &[RawSession]) -> Vec<SignedIn> {
    let mut out: Vec<SignedIn> = Vec::new();
    for raw in sessions {
        let usable = raw.seat == "seat0"
            && raw.class == "user"
            && matches!(raw.kind.as_str(), "wayland" | "x11")
            && !raw.remote
            && raw.state != "closing"
            && plausible_id(&raw.id)
            && !raw.user.is_empty();
        if !usable {
            continue;
        }
        match out.iter_mut().find(|known| known.user == raw.user) {
            Some(known) if !known.locked && raw.locked => {
                known.session = raw.id.clone();
                known.locked = true;
            }
            Some(_) => {}
            None => out.push(SignedIn { user: raw.user.clone(), session: raw.id.clone(), locked: raw.locked }),
        }
    }
    out
}

fn system_bus() -> Result<zbus::blocking::Connection, String> {
    zbus::blocking::Connection::system().map_err(|e| format!("no system bus ({e})"))
}

/// logind's sessions, read over the system bus.
pub fn query() -> Result<Vec<SignedIn>, String> {
    use zbus::zvariant::{OwnedObjectPath, OwnedValue};
    let bus = system_bus()?;
    let reply = bus
        .call_method(Some(LOGIN1), MANAGER_PATH, Some(MANAGER), "ListSessions", &())
        .map_err(|e| format!("logind did not answer ({e})"))?;
    let listed: Vec<(String, u32, String, String, OwnedObjectPath)> =
        reply.body().deserialize().map_err(|e| format!("logind's answer could not be read ({e})"))?;
    let mut sessions = Vec::new();
    for (id, _uid, user, seat, path) in listed.into_iter().take(MAX_SESSIONS) {
        let properties = bus.call_method(Some(LOGIN1), path.as_str(), Some("org.freedesktop.DBus.Properties"), "GetAll", &(SESSION,));
        let Ok(properties) = properties else {
            continue;
        };
        let Ok(map) = properties.body().deserialize::<std::collections::HashMap<String, OwnedValue>>() else {
            continue;
        };
        let text = |key: &str| map.get(key).and_then(|v| String::try_from(v.clone()).ok()).unwrap_or_default();
        let flag = |key: &str| map.get(key).and_then(|v| bool::try_from(v.clone()).ok()).unwrap_or(false);
        sessions.push(RawSession {
            id,
            user,
            seat,
            class: text("Class"),
            kind: text("Type"),
            remote: flag("Remote"),
            state: text("State"),
            locked: flag("LockedHint"),
        });
    }
    Ok(signed_in(&sessions))
}

/// Brings a session to the front (its lock screen is what shows).
pub fn activate(session: &str) -> Result<(), String> {
    if !plausible_id(session) {
        return Err("That session is not known.".into());
    }
    let bus = system_bus()?;
    bus.call_method(Some(LOGIN1), MANAGER_PATH, Some(MANAGER), "ActivateSession", &(session,))
        .map(|_| ())
        .map_err(|e| format!("This account could not be brought to the screen ({e})."))
}

/// Whether this sign-in screen was started for switching user (it ends
/// once it has handed over).
pub fn switch_mode() -> bool {
    std::env::var("BOSWAS_GREETER_SWITCH").is_ok_and(|value| value == "1")
}

impl AuthView {
    /// The session of the person the sign-in is for, when they are signed
    /// in already.
    pub fn signed_in_session(&self) -> Option<&SignedIn> {
        let name = self.login_name();
        self.signed_in.iter().find(|s| !name.is_empty() && s.user == name)
    }

    /// The people logind says are signed in: marked in the list, and added
    /// to it when they are not there (a domain account, say).
    pub fn set_signed_in(&mut self, signed_in: Vec<SignedIn>) {
        for person in &signed_in {
            if !self.users.iter().any(|(login, _)| *login == person.user) && self.users.len() < 12 {
                self.users.push((person.user.clone(), String::new()));
            }
        }
        self.signed_in = signed_in;
        if self.signed_in_session().is_some() && self.state == crate::lock::AuthState::Idle {
            self.hint = SIGNED_IN_HINT.into();
        }
    }
}

/// The sign-in screen's button for a person who is signed in, in place of
/// the password field.
pub fn draw_go_to(f: &mut Frame, rect: Rect, checking: bool) {
    let label = if checking { "Going to this account…" } else { "Go to this account" };
    f.button(rect, label, ButtonKind::Accent, !checking, Action::Lock(Act::Submit));
}

impl Shell {
    /// Switch user from the desktop: the compositor locks and starts the
    /// other person's sign-in screen.
    pub fn switch_user(&mut self) {
        self.close_transients();
        self.close_security();
        self.send_control("switch-user");
    }

    /// The compositor says how the switch went: a failure is told on the
    /// lock screen, which is where the person is.
    pub fn switch_user_done(&mut self, ok: bool, message: String) {
        if ok || self.st.mode != crate::state::Mode::Lock {
            return;
        }
        let message = if message.is_empty() { "The sign-in screen for another person could not be started.".into() } else { message };
        self.st.auth.stage = crate::lock::Stage::SignIn;
        self.st.auth.state = crate::lock::AuthState::Failed(message);
        self.mark(crate::Role::Auth);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn session(id: &str, user: &str, locked: bool) -> RawSession {
        RawSession {
            id: id.into(),
            user: user.into(),
            seat: "seat0".into(),
            class: "user".into(),
            kind: "wayland".into(),
            remote: false,
            state: "online".into(),
            locked,
        }
    }

    #[test]
    fn only_local_graphical_sessions_on_this_screen_count() {
        let mut ssh = session("4", "ravi", false);
        ssh.remote = true;
        ssh.kind = "tty".into();
        let mut greeter = session("c1", "_greetd", false);
        greeter.class = "greeter".into();
        let mut other_seat = session("5", "meera", true);
        other_seat.seat = "seat1".into();
        let mut closing = session("6", "kiran", true);
        closing.state = "closing".into();
        let mut evil = session("../7", "eve", true);
        evil.id = "../7".into();
        let found = signed_in(&[session("2", "asha", true), ssh, greeter, other_seat, closing, evil]);
        assert_eq!(found, [SignedIn { user: "asha".into(), session: "2".into(), locked: true }]);
    }

    #[test]
    fn one_entry_per_person_the_locked_session_first() {
        let found = signed_in(&[session("2", "asha", false), session("3", "asha", true), session("8", "ravi", false)]);
        assert_eq!(found.len(), 2);
        assert_eq!((found[0].session.as_str(), found[0].locked), ("3", true));
        assert_eq!((found[1].user.as_str(), found[1].locked), ("ravi", false));
    }

    #[test]
    fn the_sign_in_screen_marks_and_adds_signed_in_people() {
        let mut view = AuthView { greeter: true, users: vec![("asha".into(), "Asha Rao".into()), ("ravi".into(), "Ravi".into())], ..AuthView::default() };
        view.select(0);
        view.set_signed_in(vec![
            SignedIn { user: "asha".into(), session: "2".into(), locked: true },
            SignedIn { user: "alice@corp.example".into(), session: "9".into(), locked: true },
        ]);
        assert_eq!(view.users.len(), 3, "the domain account is listed");
        assert_eq!(view.signed_in_session().map(|s| s.session.as_str()), Some("2"));
        assert_eq!(view.hint, SIGNED_IN_HINT);
        view.select(1);
        assert!(view.signed_in_session().is_none(), "Ravi signs in with a password");
        // By name too.
        view.other_user();
        assert!(view.signed_in_session().is_none(), "nothing typed yet");
    }

    #[test]
    fn session_ids_are_tokens() {
        assert!(plausible_id("2") && plausible_id("c12") && !plausible_id("") && !plausible_id("2 3") && !plausible_id(&"1".repeat(65)));
        assert!(activate("../1").is_err());
    }
}
