//! `org.freedesktop.a11y.KeyboardMonitor` on the session bus.
//!
//! The service runs on threads of its own, so the compositor's event loop
//! never waits for the bus: zbus's executor answers the method calls, one
//! thread sends the `KeyEvent` signals the event loop queues, and one
//! notices clients that left the bus.
//!
//! **Who may call it.** Every key stroke passes through this interface, so
//! it is a key logger in the wrong hands. A call is answered only when the
//! caller's process (the process ID the bus daemon recorded for the
//! connection when it was made, from the kernel's peer credentials) is
//! the screen reader the compositor itself started (`Shared::allowed`);
//! every other caller gets `AccessDenied`. The compositor keeps that child
//! unreaped until it has stopped allowing it, so its process ID cannot pass
//! to another program in between.

use std::{
    collections::HashMap,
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

/// What the event loop and the bus threads share.
#[derive(Debug, Default)]
pub struct Shared {
    pub grabs: Grabs,
    /// The process ID of the screen reader the compositor started and has
    /// not reaped: the only process whose calls are answered.
    pub allowed: Option<u32>,
    /// The process of each caller seen (unique names are never reused on
    /// one bus).
    callers: HashMap<String, u32>,
}

impl Shared {
    /// Whether the connection `name` of process `pid` may use the
    /// interface now.
    pub fn may_call(&self, pid: u32) -> bool {
        self.allowed == Some(pid)
    }

    /// The screen reader is gone or was stopped: nobody may call any more
    /// and every grab ends.
    pub fn disallow(&mut self) {
        self.allowed = None;
        self.grabs.clear();
        self.callers.clear();
    }

    fn forget(&mut self, name: &str) {
        self.callers.remove(name);
        self.grabs.remove(name);
    }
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

    // Clients that leave the bus lose their grabs at once.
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
            if args.new_owner().is_none() && args.name().as_str().starts_with(':') {
                if let Ok(mut shared) = left.lock() {
                    shared.forget(args.name().as_str());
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
        let known = self.shared.lock().ok().and_then(|shared| shared.callers.get(&name).copied());
        let pid = match known {
            Some(pid) => pid,
            None => {
                let proxy = fdo::DBusProxy::new(connection).await?;
                let pid = proxy.get_connection_unix_process_id(sender.into()).await?;
                if let Ok(mut shared) = self.shared.lock() {
                    shared.callers.insert(name.clone(), pid);
                }
                pid
            }
        };
        let allowed = self.shared.lock().map(|shared| shared.may_call(pid)).unwrap_or(false);
        if allowed {
            Ok(name)
        } else {
            warn!("screen reader keyboard: a call from process {pid}, which is not the screen reader the desktop started, was refused");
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
        assert!(!shared.may_call(42), "nobody before the screen reader runs");
        shared.allowed = Some(42);
        assert!(shared.may_call(42));
        assert!(!shared.may_call(43));
        shared.callers.insert(":1.5".into(), 42);
        shared.grabs.grab(":1.5", true);
        assert!(shared.grabs.is_active());
        shared.disallow();
        assert!(!shared.may_call(42));
        assert!(!shared.grabs.is_active());
        assert!(shared.callers.is_empty());
    }

    #[test]
    fn a_client_that_leaves_loses_its_grabs() {
        let mut shared = Shared { allowed: Some(7), ..Shared::default() };
        shared.callers.insert(":1.5".into(), 7);
        shared.grabs.watch(":1.5", true);
        shared.forget(":1.5");
        assert!(!shared.grabs.is_active());
        assert!(shared.callers.is_empty());
        assert!(shared.may_call(7), "the screen reader itself may come back on a new connection");
    }
}
