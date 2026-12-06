//! The session's side of logind: the lock is reported as LockedHint, and
//! Switch user starts another person's sign-in screen once the session is
//! locked.
//!
//! **LockedHint.** When the session locks (the moment applications are
//! neither drawn nor given input any more, handlers/session_lock.rs) the
//! compositor sets logind's LockedHint of its session, and clears it when
//! the lock screen unlocks. `loginctl` shows it, and boswas-sysops'
//! `switch-user` starts a second sign-in screen only in front of a session
//! whose LockedHint is set.
//!
//! **Switch user** (the shell's `switch-user`, from the Ctrl+Alt+Del screen
//! and Start's account menu): the session locks first, then the hint is
//! set, then `[switch_user] command` runs (`pkexec
//! /usr/libexec/boswas/sysops switch-user`): boswas-sysops checks the hint
//! and starts a second greetd on another virtual terminal, which comes to
//! the front. Returning is only through this session's lock screen. The
//! command's result comes back as the `switch-user` event, for the lock
//! screen to show a failure.
//!
//! The D-Bus calls and the command block, so they run on a thread of their
//! own, one request after the other: a switch always finds the hint of the
//! lock that came before it.

use std::{
    io::Read,
    process::{Command, Stdio},
    sync::mpsc::{Receiver, Sender},
    time::{Duration, Instant},
};

use serde_json::Value;
use smithay::reexports::calloop::channel;
use tracing::{debug, info, warn};

use crate::state::Boswas;

const LOGIN1: &str = "org.freedesktop.login1";
/// The longest the switch command may take (polkit asks nothing for it).
const SWITCH_TIMEOUT: Duration = Duration::from_secs(60);
/// The most of the command's output that is read.
const MAX_OUTPUT: u64 = 256 * 1024;

/// What the thread is asked to do.
enum Request {
    Locked(bool),
    SwitchUser { command: Vec<String>, socket: Option<std::path::PathBuf> },
}

/// How a switch went: `Ok` with what the helper said, or why it failed.
#[derive(Debug, Clone, PartialEq)]
pub struct Switched {
    pub ok: bool,
    pub message: String,
}

/// The thread that talks to logind and runs the switch command.
#[derive(Default)]
pub struct Logind {
    requests: Option<Sender<Request>>,
    /// Why the last Switch user failed, until the session is unlocked: the
    /// lock screen may start after the answer came.
    pub failure: Option<String>,
}

impl Logind {
    fn send(&mut self, state_loop: &smithay::reexports::calloop::LoopHandle<'static, Boswas>, request: Request) {
        if self.requests.is_none() {
            let (sender, receiver) = std::sync::mpsc::channel();
            let (done, events) = channel::channel::<Switched>();
            let inserted = state_loop.insert_source(events, |event, _, state| {
                if let channel::Event::Msg(switched) = event {
                    state.switch_user_done(switched);
                }
            });
            if let Err(err) = inserted {
                warn!("logind: no way back for results: {err}");
                return;
            }
            let spawned = std::thread::Builder::new().name("logind".into()).spawn(move || serve(receiver, done));
            if let Err(err) = spawned {
                warn!("logind: no thread: {err}");
                return;
            }
            self.requests = Some(sender);
        }
        if let Some(sender) = &self.requests {
            if sender.send(request).is_err() {
                self.requests = None;
            }
        }
    }
}

/// The session's object path in logind: the one `XDG_SESSION_ID` names,
/// else the one of this process.
fn own_session(connection: &zbus::blocking::Connection) -> zbus::Result<zbus::zvariant::OwnedObjectPath> {
    const PATH: &str = "/org/freedesktop/login1";
    const MANAGER: &str = "org.freedesktop.login1.Manager";
    if let Some(id) = std::env::var("XDG_SESSION_ID").ok().filter(|id| plausible_id(id)) {
        let named = connection
            .call_method(Some(LOGIN1), PATH, Some(MANAGER), "GetSession", &(id.as_str(),))
            .and_then(|reply| reply.body().deserialize::<zbus::zvariant::OwnedObjectPath>());
        if let Ok(path) = named {
            return Ok(path);
        }
    }
    let reply = connection.call_method(Some(LOGIN1), PATH, Some(MANAGER), "GetSessionByPID", &(std::process::id(),))?;
    reply.body().deserialize()
}

/// A session id is a short token logind made up.
fn plausible_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

/// Sets or clears the session's LockedHint.
fn set_locked_hint(connection: &mut Option<zbus::blocking::Connection>, locked: bool) -> Result<(), String> {
    if connection.is_none() {
        *connection = Some(zbus::blocking::Connection::system().map_err(|e| format!("no system bus ({e})"))?);
    }
    let bus = connection.as_ref().ok_or("no system bus")?;
    let path = own_session(bus).map_err(|e| format!("this session is not known to logind ({e})"))?;
    let set = bus.call_method(Some(LOGIN1), path.as_str(), Some("org.freedesktop.login1.Session"), "SetLockedHint", &(locked,));
    set.map(|_| ()).map_err(|e| {
        // A broken connection is opened again next time.
        *connection = None;
        format!("logind refused ({e})")
    })
}

fn serve(requests: Receiver<Request>, done: channel::Sender<Switched>) {
    let mut connection: Option<zbus::blocking::Connection> = None;
    for request in requests {
        match request {
            Request::Locked(locked) => {
                if let Err(err) = set_locked_hint(&mut connection, locked) {
                    debug!("logind: LockedHint {locked} not set: {err}");
                }
            }
            Request::SwitchUser { command, socket } => {
                // The helper checks the hint; it is set again here so that it
                // cannot be behind the lock that came just before.
                if let Err(err) = set_locked_hint(&mut connection, true) {
                    warn!("logind: LockedHint not set before switching user: {err}");
                }
                let result = run_switch(&command, socket.as_deref());
                if done.send(result).is_err() {
                    return;
                }
            }
        }
    }
}

/// Runs the switch command and reads its result (boswas-sysops' JSON
/// Lines: the last `result` object; a program that writes none counts by
/// its exit status).
fn run_switch(command: &[String], socket: Option<&std::path::Path>) -> Switched {
    let failed = |message: String| Switched { ok: false, message };
    let Some((program, args)) = command.split_first() else {
        return failed("switching user is turned off on this device".into());
    };
    let mut cmd = Command::new(program);
    cmd.args(args).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
    if let Some(socket) = socket {
        cmd.env("BOSWAS_COMPOSITOR_SOCKET", socket);
    }
    let mut child = match cmd.spawn() {
        Ok(child) => child,
        Err(err) => return failed(format!("{program} could not be started ({err})")),
    };
    let mut output = String::new();
    if let Some(stdout) = child.stdout.take() {
        let _ = stdout.take(MAX_OUTPUT).read_to_string(&mut output);
    }
    let deadline = Instant::now() + SWITCH_TIMEOUT;
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(50)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                break None;
            }
        }
    };
    outcome(&output, status.and_then(|status| status.code()))
}

/// What the helper's output and exit status say.
pub fn outcome(output: &str, code: Option<i32>) -> Switched {
    let result = output
        .lines()
        .filter_map(|line| serde_json::from_str::<Value>(line).ok())
        .filter(|event| event.get("type").and_then(Value::as_str) == Some("result"))
        .last();
    match result {
        Some(result) => Switched {
            ok: result.get("ok").and_then(Value::as_bool) == Some(true) && code == Some(0),
            message: result
                .get("message")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .chars()
                .filter(|c| !c.is_control())
                .take(300)
                .collect(),
        },
        None if code == Some(0) => Switched { ok: true, message: String::new() },
        // pkexec: 126 when the person dismissed the question, 127 when not allowed.
        None if matches!(code, Some(126) | Some(127)) => Switched { ok: false, message: "Switching user is not allowed here.".into() },
        None => Switched { ok: false, message: "The sign-in screen could not be started.".into() },
    }
}

impl Boswas {
    /// The lock came into force (`true`) or ended: logind's LockedHint.
    pub fn report_locked(&mut self, locked: bool) {
        if self.config.is_login_screen() {
            return;
        }
        let handle = self.loop_handle.clone();
        self.logind.send(&handle, Request::Locked(locked));
    }

    /// Whether this session can switch user (a desktop session whose
    /// switch command exists).
    pub fn can_switch_user(&self) -> bool {
        !self.config.is_login_screen()
            && self
                .config
                .switch_user
                .command
                .first()
                .is_some_and(|program| std::path::Path::new(program).is_file())
    }

    /// Switch user: lock now, then start the sign-in screen for another
    /// person (see the module text).
    pub fn switch_user(&mut self) -> Result<(), String> {
        if self.config.is_login_screen() {
            return Err("the login screen has no session to switch from".into());
        }
        let command = self.config.switch_user.command.clone();
        if command.is_empty() {
            return Err("switching user is turned off on this device".into());
        }
        // The lock first: applications are hidden and get no input from here on.
        self.lock_session();
        info!("switching user: the session is locked; starting the sign-in screen");
        let socket = self.ipc.socket_path.clone();
        let handle = self.loop_handle.clone();
        self.logind.send(&handle, Request::SwitchUser { command, socket });
        Ok(())
    }

    /// The switch command finished.
    fn switch_user_done(&mut self, switched: Switched) {
        self.logind.failure = (!switched.ok).then(|| switched.message.clone());
        if switched.ok {
            info!("switching user: the sign-in screen was started");
        } else {
            warn!("switching user failed: {}", switched.message);
        }
        self.ipc_event("switch-user", serde_json::json!({ "ok": switched.ok, "message": switched.message }));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_helpers_result_decides() {
        let ok = "{\"type\": \"start\", \"operation\": \"switch-user\"}\n{\"type\": \"result\", \"ok\": true, \"code\": \"OK\", \"message\": \"A sign-in screen for another person was started.\", \"data\": {}}\n";
        assert_eq!(outcome(ok, Some(0)), Switched { ok: true, message: "A sign-in screen for another person was started.".into() });
        let refused = "{\"type\": \"result\", \"ok\": false, \"code\": \"NOT_ALLOWED\", \"message\": \"Lock the session first.\"}\n";
        assert_eq!(outcome(refused, Some(2)), Switched { ok: false, message: "Lock the session first.".into() });
        // A result that says ok with a failing status is not believed.
        assert!(!outcome(ok, Some(1)).ok);
        assert!(!outcome(ok, None).ok, "killed after the time limit");
        // Without a result line: the exit status, and pkexec's refusals.
        assert!(outcome("", Some(0)).ok);
        assert_eq!(outcome("", Some(126)).message, "Switching user is not allowed here.");
        assert!(!outcome("garbage\n", Some(1)).ok);
        // Control characters never reach the lock screen.
        let noisy = "{\"type\": \"result\", \"ok\": false, \"message\": \"a\\u001b[31mb\\nc\"}\n";
        assert_eq!(outcome(noisy, Some(1)).message, "a[31mbc");
    }

    #[test]
    fn session_ids_are_tokens() {
        assert!(plausible_id("3") && plausible_id("c12") && !plausible_id("") && !plausible_id("../1") && !plausible_id(&"9".repeat(65)));
    }
}
