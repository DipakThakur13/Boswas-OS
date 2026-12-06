//! `org.freedesktop.a11y.KeyboardMonitor` on the session bus.
//!
//! The service runs on threads of its own, so the compositor's event loop
//! never waits for the bus: zbus's executor answers the method calls, one
//! thread sends the `KeyEvent` signals the event loop queues, and one
//! notices clients that left the bus.
//!
//! **Who may call it.** Every key stroke passes through this interface, so
//! it is a key logger in the wrong hands. A call is answered only when the
//! caller's connection was made by the screen reader the compositor itself
//! started (`Shared::allowed`); every other caller gets `AccessDenied`.
//! The caller is identified on every call, never from a cache:
//!
//! * by its process descriptor: the bus daemon takes a pidfd of the process
//!   that made the connection when it was made (`SO_PEERPIDFD`) and gives it
//!   as `ProcessFD` of `GetConnectionCredentials` (dbus-daemon 1.16 and
//!   dbus-broker 37 in Debian 13, on Linux 6.5 or later). The descriptor
//!   names that very process: once it has ended and been reaped, its process
//!   ID reads as -1, so a connection that was made by another process and
//!   handed to the screen reader, or made before it started by a process
//!   whose ID it then got, does not pass;
//! * on a bus without process descriptors, by the process ID the bus
//!   recorded (`ProcessID`), and only for a connection first seen after
//!   the screen reader was started (`Shared::seen`): one that called, or
//!   was seen joining the bus, before it does not pass.
//!
//! The compositor keeps its child unreaped until it has stopped allowing it,
//! so its process ID cannot pass to another program in between.

use std::{
    collections::HashMap,
    os::fd::{AsFd, AsRawFd},
    sync::{
        mpsc::{self, Receiver, SyncSender, TrySendError},
        Arc, Mutex,
    },
};

use tracing::{debug, info, warn};
use zbus::{fdo, message::Header};

use super::keys::{Grabs, KeyEvent, Refused};

pub const NAME: &str = "org.freedesktop.a11y.Manager";
pub const PATH: &str = "/org/freedesktop/a11y/Manager";
pub const INTERFACE: &str = "org.freedesktop.a11y.KeyboardMonitor";

/// Key events waiting to be sent; more are dropped (the bus is stuck).
const QUEUE: usize = 1024;
/// Connections remembered by when they were first seen; the oldest are
/// forgotten past this (they left the bus long ago, or never called).
const MAX_SEEN: usize = 4096;

/// What the bus says about the process behind a connection.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Caller {
    /// From the connection's process descriptor: the process ID it has now,
    /// `None` when that process has ended.
    ProcessFd(Option<u32>),
    /// Only the process ID recorded when the connection was made.
    ProcessId(u32),
    /// Nothing.
    Unknown,
}

/// What the event loop and the bus threads share.
#[derive(Debug, Default)]
pub struct Shared {
    pub grabs: Grabs,
    /// The process ID of the screen reader the compositor started and has
    /// not reaped, and the start it was ([`Shared::allow`]): the only
    /// process whose calls are answered.
    allowed: Option<(u32, u64)>,
    /// Counts the starts of the screen reader.
    start: u64,
    /// Unique names by the start current when they were first seen (they
    /// are never reused on one bus).
    seen: HashMap<String, u64>,
}

impl Shared {
    /// The screen reader the compositor just started (process `pid`) may
    /// call; nothing that was there before may.
    pub fn allow(&mut self, pid: u32) {
        self.disallow();
        self.start += 1;
        self.allowed = Some((pid, self.start));
    }

    /// Whether the connection `name`, whose process the bus describes as
    /// `caller`, may use the interface now.
    pub fn may_call(&mut self, name: &str, caller: Caller) -> bool {
        let first_seen = self.seen_now(name);
        let Some((pid, start)) = self.allowed else {
            return false;
        };
        match caller {
            Caller::ProcessFd(now) => now == Some(pid),
            Caller::ProcessId(recorded) => recorded == pid && first_seen == start,
            Caller::Unknown => false,
        }
    }

    /// Notes `name` as seen (if it was not) and says at which start. Names
    /// are forgotten when they leave the bus; past [`MAX_SEEN`] connected at
    /// once, a new one is not noted (it counts as seen now).
    fn seen_now(&mut self, name: &str) -> u64 {
        if let Some(start) = self.seen.get(name) {
            return *start;
        }
        if self.seen.len() < MAX_SEEN {
            self.seen.insert(name.to_owned(), self.start);
        }
        self.start
    }

    /// The screen reader is gone or was stopped: nobody may call any more
    /// and every grab ends.
    pub fn disallow(&mut self) {
        self.allowed = None;
        self.grabs.clear();
    }

    /// `name` left the bus: its grabs end, and it is not remembered any
    /// more (unique names are never reused).
    fn forget(&mut self, name: &str) {
        self.grabs.remove(name);
        self.seen.remove(name);
    }
}

/// The process ID a pidfd names now (`Pid:` of its fdinfo), `None` when
/// that process has ended and was reaped (the kernel says -1).
pub fn pidfd_pid(fd: impl AsFd) -> Option<u32> {
    let info = std::fs::read_to_string(format!("/proc/self/fdinfo/{}", fd.as_fd().as_raw_fd())).ok()?;
    let line = info.lines().find_map(|line| line.strip_prefix("Pid:"))?;
    line.trim().parse::<i64>().ok().filter(|pid| *pid > 0).and_then(|pid| u32::try_from(pid).ok())
}

/// The running service: where the event loop queues key events.
pub struct Service {
    events: SyncSender<(Vec<String>, KeyEvent)>,
}

impl Service {
    /// Connects to the session bus, takes the name and serves the
    /// interface, on threads of their own; returns at once.
    pub fn start(shared: Arc<Mutex<Shared>>) -> Self {
        let (events, queue) = mpsc::sync_channel(QUEUE);
        let spawned = std::thread::Builder::new().name("boswas-a11y-bus".into()).spawn(move || {
            if let Err(err) = serve(shared, queue) {
                warn!("screen reader keyboard: the session bus service failed: {err}; the screen reader gets no key events");
            }
        });
        if let Err(err) = spawned {
            warn!("screen reader keyboard: no thread for the session bus: {err}");
        }
        Self { events }
    }

    /// Queues `event` for the clients `to`; never waits.
    pub fn send(&self, to: Vec<String>, event: KeyEvent) {
        if to.is_empty() {
            return;
        }
        match self.events.try_send((to, event)) {
            Ok(()) => {}
            Err(TrySendError::Full(_)) => debug!("screen reader keyboard: the bus is behind; a key event was dropped"),
            Err(TrySendError::Disconnected(_)) => {}
        }
    }
}

fn serve(shared: Arc<Mutex<Shared>>, queue: Receiver<(Vec<String>, KeyEvent)>) -> zbus::Result<()> {
    let monitor = Monitor { shared: Arc::clone(&shared) };
    let connection = zbus::blocking::connection::Builder::session()?.serve_at(PATH, monitor)?.name(NAME)?.build()?;
    info!("screen reader keyboard: serving {INTERFACE} as {NAME}");

    // Clients that leave the bus lose their grabs at once; clients that
    // join are noted with the start of the screen reader they joined in
    // (for a bus without process descriptors, `Shared::may_call`).
    let watcher = connection.clone();
    let left = Arc::clone(&shared);
    std::thread::Builder::new().name("boswas-a11y-left".into()).spawn(move || {
        let Ok(proxy) = zbus::blocking::fdo::DBusProxy::new(&watcher) else {
            return;
        };
        let Ok(changes) = proxy.receive_name_owner_changed() else {
            return;
        };
        for change in changes {
            let Ok(args) = change.args() else { continue };
            let name = args.name().as_str();
            if !name.starts_with(':') {
                continue;
            }
            if let Ok(mut shared) = left.lock() {
                if args.new_owner().is_none() {
                    shared.forget(name);
                } else {
                    shared.seen_now(name);
                }
            }
        }
    })?;

    for (to, event) in queue {
        let body = (event.released, event.state, event.keysym, event.unichar, event.keycode);
        for name in to {
            if let Err(err) = connection.emit_signal(Some(name.as_str()), PATH, INTERFACE, "KeyEvent", &body) {
                debug!("screen reader keyboard: a key event could not be sent: {err}");
            }
        }
    }
    Ok(())
}

struct Monitor {
    shared: Arc<Mutex<Shared>>,
}

impl Monitor {
    /// The caller's unique name when it is the screen reader the compositor
    /// started; `AccessDenied` otherwise.
    async fn caller(&self, header: &Header<'_>, connection: &zbus::Connection) -> fdo::Result<String> {
        let sender = header.sender().ok_or_else(|| fdo::Error::AccessDenied("no sender".into()))?.to_owned();
        let name = sender.as_str().to_owned();
        // Asked anew for every call: what a connection was once is no
        // proof of what it is now.
        let proxy = fdo::DBusProxy::new(connection).await?;
        let credentials = proxy.get_connection_credentials(sender.into()).await?;
        let caller = match (credentials.process_fd(), credentials.process_id()) {
            (Some(fd), _) => Caller::ProcessFd(pidfd_pid(fd)),
            (None, Some(pid)) => Caller::ProcessId(pid),
            (None, None) => Caller::Unknown,
        };
        let allowed = self.shared.lock().map(|mut shared| shared.may_call(&name, caller)).unwrap_or(false);
        if allowed {
            Ok(name)
        } else {
            warn!("screen reader keyboard: a call from {name} ({caller:?}), which is not the screen reader the desktop started, was refused");
            Err(fdo::Error::AccessDenied("only the screen reader the desktop started may use the keyboard monitor".into()))
        }
    }

    fn change(&self, name: &str, change: impl FnOnce(&mut Grabs, &str) -> Result<(), Refused>) -> fdo::Result<()> {
        let mut shared = self.shared.lock().map_err(|_| fdo::Error::Failed("internal error".into()))?;
        change(&mut shared.grabs, name).map_err(|_| fdo::Error::LimitsExceeded("too many key grabs".into()))
    }
}

#[zbus::interface(name = "org.freedesktop.a11y.KeyboardMonitor")]
impl Monitor {
    async fn grab_keyboard(&self, #[zbus(header)] header: Header<'_>, #[zbus(connection)] connection: &zbus::Connection) -> fdo::Result<()> {
        let name = self.caller(&header, connection).await?;
        self.change(&name, |grabs, name| {
            grabs.grab(name, true);
            Ok(())
        })
    }

    async fn ungrab_keyboard(&self, #[zbus(header)] header: Header<'_>, #[zbus(connection)] connection: &zbus::Connection) -> fdo::Result<()> {
        let name = self.caller(&header, connection).await?;
        self.change(&name, |grabs, name| {
            grabs.grab(name, false);
            Ok(())
        })
    }

    async fn watch_keyboard(&self, #[zbus(header)] header: Header<'_>, #[zbus(connection)] connection: &zbus::Connection) -> fdo::Result<()> {
        let name = self.caller(&header, connection).await?;
        self.change(&name, |grabs, name| {
            grabs.watch(name, true);
            Ok(())
        })
    }

    async fn unwatch_keyboard(&self, #[zbus(header)] header: Header<'_>, #[zbus(connection)] connection: &zbus::Connection) -> fdo::Result<()> {
        let name = self.caller(&header, connection).await?;
        self.change(&name, |grabs, name| {
            grabs.watch(name, false);
            Ok(())
        })
    }

    async fn set_key_grabs(
        &self,
        modifiers: Vec<u32>,
        keystrokes: Vec<(u32, u32)>,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] connection: &zbus::Connection,
    ) -> fdo::Result<()> {
        let name = self.caller(&header, connection).await?;
        self.change(&name, |grabs, name| grabs.set_key_grabs(name, modifiers, keystrokes))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_allowed_process_may_call_and_stopping_ends_the_grabs() {
        let mut shared = Shared::default();
        assert!(!shared.may_call(":1.4", Caller::ProcessFd(Some(42))), "nobody before the screen reader runs");
        shared.allow(42);
        assert!(shared.may_call(":1.5", Caller::ProcessFd(Some(42))));
        assert!(!shared.may_call(":1.6", Caller::ProcessFd(Some(43))));
        assert!(!shared.may_call(":1.7", Caller::Unknown), "a bus that says nothing: refused");
        shared.grabs.grab(":1.5", true);
        assert!(shared.grabs.is_active());
        shared.disallow();
        assert!(!shared.may_call(":1.5", Caller::ProcessFd(Some(42))));
        assert!(!shared.grabs.is_active());
    }

    #[test]
    fn a_connection_from_before_the_start_or_from_a_process_that_ended_does_not_pass() {
        // Process 42 connects (:1.4), calls and is refused, hands its
        // connection to another process and ends; the screen reader then
        // starts and gets process ID 42.
        let mut shared = Shared::default();
        assert!(!shared.may_call(":1.4", Caller::ProcessId(42)));
        shared.allow(42);
        // With the bus's process descriptor: it names the process that
        // ended (the kernel reads its ID as -1).
        assert!(!shared.may_call(":1.4", Caller::ProcessFd(None)));
        // Without one: the connection was seen before the start.
        assert!(!shared.may_call(":1.4", Caller::ProcessId(42)));
        // Seen joining the bus before the start, calling only after it.
        let mut shared = Shared::default();
        shared.seen_now(":1.8");
        shared.allow(42);
        assert!(!shared.may_call(":1.8", Caller::ProcessId(42)));
        // The screen reader's own connection, made after it started.
        assert!(shared.may_call(":1.9", Caller::ProcessId(42)));
        assert!(shared.may_call(":1.9", Caller::ProcessFd(Some(42))));
        // A later start of the screen reader does not take the earlier
        // one's connections.
        shared.allow(43);
        assert!(!shared.may_call(":1.9", Caller::ProcessId(43)));
    }

    #[test]
    fn a_client_that_leaves_loses_its_grabs() {
        let mut shared = Shared::default();
        shared.allow(7);
        assert!(shared.may_call(":1.5", Caller::ProcessId(7)));
        shared.grabs.watch(":1.5", true);
        shared.forget(":1.5");
        assert!(!shared.grabs.is_active());
        assert!(shared.seen.is_empty());
        assert!(shared.may_call(":1.6", Caller::ProcessId(7)), "the screen reader itself may come back on a new connection");
    }

    #[test]
    fn a_pidfd_names_its_process_until_it_is_gone() {
        let mut child = std::process::Command::new("sleep").arg("30").spawn().expect("sleep runs");
        let pid = rustix::process::Pid::from_raw(child.id() as i32).unwrap();
        let fd = rustix::process::pidfd_open(pid, rustix::process::PidfdFlags::empty()).expect("pidfd_open (Linux 5.3)");
        assert_eq!(pidfd_pid(&fd), Some(child.id()));
        child.kill().unwrap();
        child.wait().unwrap();
        // Reaped: the process ID may go to another process; the descriptor
        // says so.
        assert_eq!(pidfd_pid(&fd), None);
    }
}
