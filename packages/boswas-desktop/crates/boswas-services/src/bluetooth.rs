//! Bluetooth: BlueZ on the system bus, read through its object manager.
//!
//! The desktop's instance also registers the session's pairing agent (the
//! default agent, so that pairing Settings starts through the bridge, which
//! registers none, is asked here too). The agent asks the person through
//! the shell: a PIN or passkey to type, a passkey to type on the device, a
//! number to compare, a device that wants to pair or to use a service. It
//! answers only BlueZ, shows one request at a time, refuses a device the
//! person turned down for [`DECLINED_QUIET`] without asking again, shows
//! at most [`UNSOLICITED_PER_MINUTE`] requests nobody asked for a minute
//! (none for a while after the person turned one down), and agrees
//! without asking only to a service of a device the person asked to
//! connect to in the last minute. Allowing one service leaves a device
//! untrusted; pairing with it trusts it.

use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

use async_channel::{Receiver, Sender};
use async_executor::Task;
use zbus::{
    message::Header,
    zvariant::{ObjectPath, OwnedObjectPath, Value},
    Connection,
};

use crate::{
    runtime::{
        call, call_raw, earliest, idle, name_owner, owner_rule, set_property, signal_rule, subscribe, wake, Backoff, Bus, BusKind,
        CallResult, Ctx, Debounce, Exec, Flag, IdleEnd, Latest, Service, Wake, CALL_TIMEOUT, PROPERTIES,
    },
    var::{clean, prop_bool, prop_path, prop_str, prop_u32, Props},
    BluetoothDevice, BluetoothState, Command, Event, PairingKind, PairingRequest, Secret, Service as Which,
};

/// A device the person turned down is refused without asking for this
/// long, so that a device nearby cannot keep the dialog on screen. After
/// the person turned down a request nobody asked for, every other such
/// request is refused for as long (a device that changes its address is
/// a new device path each time).
const DECLINED_QUIET: Duration = Duration::from_secs(20);
/// Requests nobody asked for (no `BluetoothConnect` of that device in the
/// last minute) shown at most per minute, from all devices together.
const UNSOLICITED_PER_MINUTE: usize = 3;
/// A pairing request nobody answers is refused after this long.
const REQUEST_TIMEOUT: Duration = Duration::from_secs(60);

const BLUEZ: &str = "org.bluez";
const BLUEZ_PATH: &str = "/org/bluez";
const ADAPTER: &str = "org.bluez.Adapter1";
const DEVICE: &str = "org.bluez.Device1";
const BATTERY: &str = "org.bluez.Battery1";
const AGENT_MANAGER: &str = "org.bluez.AgentManager1";
const OBJECT_MANAGER: &str = "org.freedesktop.DBus.ObjectManager";
const AGENT_PATH: &str = "/org/boswas/shell/BluetoothAgent";

/// How long after `BluetoothConnect` the agent agrees to pair with that
/// device.
const ASKED_WINDOW: Duration = Duration::from_secs(60);
/// Discovery is stopped after this long: it costs power and airtime.
const DISCOVERY_TIME: Duration = Duration::from_secs(60);
/// Pairing waits for the person at the other device.
const PAIR_TIMEOUT: Duration = Duration::from_secs(60);
const CONNECT_TIMEOUT: Duration = Duration::from_secs(40);
/// Devices shown at most; a crowded room has dozens.
const MAX_DEVICES: usize = 256;

type Asked = Arc<Mutex<HashMap<String, Instant>>>;
type Objects = HashMap<OwnedObjectPath, HashMap<String, Props>>;

pub(crate) struct Bluetooth {
    ctx: Ctx,
    ex: Exec,
    /// The connection, kept here so that the agent can be unregistered
    /// when the service is stopped in the middle of waiting.
    bus: Option<Bus>,
    state: Latest<BluetoothState>,
    /// The adapters of the last read: (path, powered).
    adapters: Vec<(String, bool)>,
    /// The devices of the last read, by address.
    devices: HashMap<String, Known>,
    /// Device path to when the person asked to connect to it.
    asked: Asked,
    /// The connection of BlueZ: only it may talk to the agent.
    bluez_owner: Arc<Mutex<Option<String>>>,
    /// Connection attempts on their way, by address.
    connecting: HashMap<String, (u64, Task<()>)>,
    /// Counts the attempts, to tell the end of an attempt that was given
    /// up from the end of the one that followed it.
    attempts: u64,
    /// Other calls on their way.
    calls: Vec<Task<()>>,
    /// The adapters this service started discovery on, and until when.
    discovery: Option<(Vec<String>, Instant)>,
    agent_registered: bool,
    /// The pairing request shown.
    pairing: Option<Pairing>,
    next_pairing: u64,
    /// Device path to when the person turned it down.
    declined: HashMap<String, Instant>,
    /// When requests nobody asked for were shown (the last minute's), and
    /// when the person last turned one down.
    unsolicited: Unsolicited,
}

/// The limit on pairing requests nobody asked for, from all devices.
#[derive(Debug, Default)]
struct Unsolicited {
    shown: Vec<Instant>,
    declined: Option<Instant>,
}

impl Unsolicited {
    /// Whether one more may be shown now (and counts it when it may).
    fn admit(&mut self, now: Instant) -> bool {
        self.shown.retain(|at| now.saturating_duration_since(*at) < Duration::from_secs(60));
        let quiet = self.declined.is_some_and(|at| now.saturating_duration_since(at) < DECLINED_QUIET);
        if quiet || self.shown.len() >= UNSOLICITED_PER_MINUTE {
            return false;
        }
        self.shown.push(now);
        true
    }
}

struct Known {
    path: String,
    adapter: String,
    paired: bool,
}

enum Msg {
    Changed,
    /// BlueZ came or went.
    Owner,
    ConnectDone { address: String, attempt: u64 },
    /// The agent was asked; `reply` is `None` for what only shows a code.
    Ask { path: String, kind: PairingKind, reply: Option<Sender<Answer>> },
    /// BlueZ cancelled the request.
    CancelAsk,
    Lost,
}

/// One pairing request on screen.
struct Pairing {
    id: u64,
    path: String,
    kind: PairingKind,
    reply: Option<Sender<Answer>>,
    started: Instant,
}

/// The person's answer to the agent.
#[derive(Clone, Debug, PartialEq, Eq)]
enum Answer {
    Accept,
    Pin(String),
    Passkey(u32),
    Reject,
}

// --- the agent --------------------------------------------------------------------

struct Agent {
    asked: Asked,
    bluez_owner: Arc<Mutex<Option<String>>>,
    inbox: Sender<Msg>,
}

#[derive(Debug, zbus::DBusError)]
#[zbus(prefix = "org.bluez.Error")]
enum AgentError {
    #[zbus(error)]
    ZBus(zbus::Error),
    Rejected(String),
    Canceled(String),
}

/// Was this device asked for, and recently enough?
fn solicited(asked_at: Option<Instant>, now: Instant) -> bool {
    asked_at.is_some_and(|at| now.saturating_duration_since(at) <= ASKED_WINDOW)
}

/// A legacy PIN: 1 to 16 letters or digits.
fn plausible_pin(pin: &str) -> bool {
    !pin.is_empty() && pin.len() <= 16 && pin.chars().all(|c| c.is_ascii_alphanumeric())
}

/// A passkey: six digits at most.
fn passkey(text: &str) -> Option<u32> {
    (!text.is_empty() && text.len() <= 6 && text.chars().all(|c| c.is_ascii_digit())).then(|| text.parse().ok()).flatten()
}

impl Agent {
    fn from_bluez(&self, header: &Header<'_>) -> Result<(), AgentError> {
        let from_bluez = match (header.sender(), self.bluez_owner.lock()) {
            (Some(sender), Ok(owner)) => owner.as_deref() == Some(sender.as_str()),
            _ => false,
        };
        if from_bluez {
            Ok(())
        } else {
            tracing::warn!("bluetooth: a pairing request that does not come from BlueZ was refused");
            Err(AgentError::Rejected("only the Bluetooth daemon may ask".into()))
        }
    }

    fn asked_recently(&self, device: &ObjectPath<'_>) -> bool {
        let asked_at = self.asked.lock().ok().and_then(|asked| asked.get(device.as_str()).copied());
        solicited(asked_at, Instant::now())
    }

    /// Asks the person and waits for the answer.
    async fn ask(&self, device: &ObjectPath<'_>, kind: PairingKind) -> Result<Answer, AgentError> {
        let (reply, answer) = async_channel::bounded(1);
        let message = Msg::Ask { path: device.to_string(), kind, reply: Some(reply) };
        self.inbox.send(message).await.map_err(|_| AgentError::Canceled("the agent is stopping".into()))?;
        match answer.recv().await {
            Ok(Answer::Reject) => Err(AgentError::Rejected("the person said no".into())),
            Ok(answer) => Ok(answer),
            Err(_) => Err(AgentError::Canceled("nobody answered".into())),
        }
    }

    async fn show(&self, device: &ObjectPath<'_>, kind: PairingKind) {
        let _ = self.inbox.send(Msg::Ask { path: device.to_string(), kind, reply: None }).await;
    }
}

#[zbus::interface(name = "org.bluez.Agent1")]
impl Agent {
    async fn release(&self) {}

    async fn cancel(&self, #[zbus(header)] header: Header<'_>) -> Result<(), AgentError> {
        self.from_bluez(&header)?;
        let _ = self.inbox.send(Msg::CancelAsk).await;
        Ok(())
    }

    /// "Does the device show this number too?"
    async fn request_confirmation(&self, device: ObjectPath<'_>, passkey: u32, #[zbus(header)] header: Header<'_>) -> Result<(), AgentError> {
        self.from_bluez(&header)?;
        if passkey > 999_999 {
            return Err(AgentError::Rejected("not a passkey".into()));
        }
        self.ask(&device, PairingKind::Confirm(passkey)).await.map(|_| ())
    }

    async fn request_authorization(&self, device: ObjectPath<'_>, #[zbus(header)] header: Header<'_>) -> Result<(), AgentError> {
        self.from_bluez(&header)?;
        self.ask(&device, PairingKind::Authorize).await.map(|_| ())
    }

    /// A device the person asked to connect to may use its services; any
    /// other untrusted device asks.
    async fn authorize_service(&self, device: ObjectPath<'_>, uuid: String, #[zbus(header)] header: Header<'_>) -> Result<(), AgentError> {
        self.from_bluez(&header)?;
        if self.asked_recently(&device) {
            return Ok(());
        }
        self.ask(&device, PairingKind::Service(service_name(&uuid).to_owned())).await.map(|_| ())
    }

    async fn request_pin_code(&self, device: ObjectPath<'_>, #[zbus(header)] header: Header<'_>) -> Result<String, AgentError> {
        self.from_bluez(&header)?;
        match self.ask(&device, PairingKind::EnterPin).await? {
            Answer::Pin(pin) => Ok(pin),
            _ => Err(AgentError::Rejected("no PIN".into())),
        }
    }

    async fn request_passkey(&self, device: ObjectPath<'_>, #[zbus(header)] header: Header<'_>) -> Result<u32, AgentError> {
        self.from_bluez(&header)?;
        match self.ask(&device, PairingKind::EnterPasskey).await? {
            Answer::Passkey(passkey) => Ok(passkey),
            _ => Err(AgentError::Rejected("no passkey".into())),
        }
    }

    /// Shows the PIN to type on the device; BlueZ goes on at once.
    async fn display_pin_code(&self, device: ObjectPath<'_>, pincode: String, #[zbus(header)] header: Header<'_>) -> Result<(), AgentError> {
        self.from_bluez(&header)?;
        if !plausible_pin(&pincode) {
            return Err(AgentError::Rejected("not a PIN".into()));
        }
        self.show(&device, PairingKind::ShowPin(pincode)).await;
        Ok(())
    }

    async fn display_passkey(&self, device: ObjectPath<'_>, passkey: u32, entered: u16, #[zbus(header)] header: Header<'_>) -> Result<(), AgentError> {
        self.from_bluez(&header)?;
        if passkey > 999_999 {
            return Err(AgentError::Rejected("not a passkey".into()));
        }
        self.show(&device, PairingKind::ShowPasskey { passkey, entered: entered.min(6) }).await;
        Ok(())
    }
}

/// A name for people for the Bluetooth services devices ask for most.
fn service_name(uuid: &str) -> &'static str {
    match uuid.get(4..8).map(|short| short.to_ascii_lowercase()).as_deref() {
        Some("110a" | "110b" | "110d") => "audio",
        Some("110c" | "110e" | "110f") => "media controls",
        Some("1108" | "1112" | "111e" | "111f") => "calls",
        Some("1124" | "1812") => "keyboard, mouse or controller input",
        Some("1105" | "1106") => "file transfer",
        Some("112f" | "1132" | "1133" | "1134") => "contacts and messages",
        Some("1115" | "1116" | "1117") => "network access",
        _ => "a service",
    }
}

// --- the service ------------------------------------------------------------------

impl Service for Bluetooth {
    fn new(ctx: Ctx, ex: Exec) -> Self {
        Self {
            ctx,
            ex,
            bus: None,
            state: Latest::default(),
            adapters: Vec::new(),
            devices: HashMap::new(),
            asked: Arc::default(),
            bluez_owner: Arc::default(),
            connecting: HashMap::new(),
            attempts: 0,
            calls: Vec::new(),
            discovery: None,
            agent_registered: false,
            pairing: None,
            next_pairing: 1,
            declined: HashMap::new(),
            unsolicited: Unsolicited::default(),
        }
    }

    async fn run(&mut self, commands: Receiver<Command>) {
        let mut backoff = Backoff::new(Duration::from_secs(30));
        loop {
            match Bus::connect(BusKind::System, &self.ctx.env, &self.ex).await {
                Ok(bus) => {
                    backoff.reset();
                    let conn = bus.conn.clone();
                    self.bus = Some(bus);
                    match self.serve(&conn, &commands).await {
                        // `shutdown` unregisters the agent.
                        Ok(true) => return,
                        Ok(false) => {}
                        Err(error) => tracing::debug!(%error, "bluetooth: the system bus stopped answering"),
                    }
                    self.bus = None;
                }
                Err(error) => tracing::debug!(%error, "bluetooth: no system bus"),
            }
            self.forget();
            self.publish(BluetoothState::default(), false);
            match idle(&commands, backoff.next(), |command| matches!(command, Command::Refresh(Which::Bluetooth))).await {
                IdleEnd::Closed => return,
                IdleEnd::Retry => self.publish(BluetoothState::default(), true),
                IdleEnd::Elapsed => {}
            }
        }
    }

    async fn shutdown(&mut self) {
        self.end_pairing(Answer::Reject);
        self.connecting.clear();
        self.calls.clear();
        if let Some(bus) = self.bus.take() {
            self.unregister(&bus.conn).await;
        }
    }
}

impl Bluetooth {
    fn publish(&mut self, state: BluetoothState, force: bool) {
        if let Some(state) = self.state.update(state, force) {
            self.ctx.emit(Event::Bluetooth(state));
        }
    }

    fn forget(&mut self) {
        self.adapters.clear();
        self.devices.clear();
        self.connecting.clear();
        self.calls.clear();
        self.discovery = None;
        self.agent_registered = false;
        self.end_pairing(Answer::Reject);
        if let Ok(mut owner) = self.bluez_owner.lock() {
            *owner = None;
        }
    }

    /// Whether this instance is the session's pairing agent: the desktop,
    /// not the lock screen, the greeter or Settings' bridge.
    fn agent(&self) -> bool {
        self.ctx.pairing_agent && !self.ctx.restricted
    }

    async fn serve(&mut self, conn: &Connection, commands: &Receiver<Command>) -> CallResult<bool> {
        let (inbox, messages) = async_channel::unbounded::<Msg>();
        let flag = Flag::default();
        let _subscriptions = self.subscribe(conn, &inbox, &flag).await?;
        if self.agent() {
            conn.object_server()
                .at(AGENT_PATH, Agent { asked: self.asked.clone(), bluez_owner: self.bluez_owner.clone(), inbox: inbox.clone() })
                .await?;
        }
        let mut debounce = Debounce::default();
        debounce.trigger_now();
        let mut force = false;
        loop {
            let mut deadline = earliest(debounce.deadline(), self.discovery.as_ref().map(|(_, until)| *until));
            deadline = earliest(deadline, self.pairing.as_ref().map(|pairing| pairing.started + REQUEST_TIMEOUT));
            match wake(commands, &messages, deadline).await {
                Wake::Closed => return Ok(true),
                Wake::Message(Msg::Lost) => return Ok(false),
                Wake::Message(Msg::Changed) => debounce.trigger(),
                Wake::Message(Msg::Owner) => {
                    // A new BlueZ knows nothing of our agent or of what
                    // was on its way.
                    self.agent_registered = false;
                    self.connecting.clear();
                    self.discovery = None;
                    self.end_pairing(Answer::Reject);
                    debounce.trigger();
                }
                Wake::Message(Msg::Ask { path, kind, reply }) => self.ask(conn, path, kind, reply),
                Wake::Message(Msg::CancelAsk) => self.end_pairing(Answer::Reject),
                Wake::Command(Command::PairingRespond { id, accept, code }) => {
                    if self.agent() {
                        self.answer(conn, id, accept, code);
                    }
                }
                Wake::Message(Msg::ConnectDone { address, attempt }) => {
                    if self.connecting.get(&address).is_some_and(|(current, _)| *current == attempt) {
                        self.connecting.remove(&address);
                    }
                    debounce.trigger();
                }
                Wake::Command(Command::Refresh(Which::Bluetooth)) => {
                    force = true;
                    debounce.trigger_now();
                }
                Wake::Command(command) => {
                    if !self.ctx.restricted {
                        self.command(conn, command, &inbox);
                        debounce.trigger();
                    }
                }
                Wake::Timer => {
                    if self.discovery.as_ref().is_some_and(|(_, until)| *until <= Instant::now()) {
                        self.stop_discovery(conn);
                    }
                    if self.pairing.as_ref().is_some_and(|pairing| pairing.started + REQUEST_TIMEOUT <= Instant::now()) {
                        self.end_pairing(Answer::Reject);
                    }
                    if debounce.take_due() {
                        flag.clear();
                        let state = self.read(conn).await;
                        // A code shown for typing on the device is done
                        // once the device is paired.
                        let paired_now = self.pairing.as_ref().is_some_and(|pairing| {
                            pairing.reply.is_none() && self.devices.values().any(|known| known.path == pairing.path && known.paired)
                        });
                        if paired_now {
                            self.end_pairing(Answer::Accept);
                        }
                        self.publish(state, std::mem::take(&mut force));
                    }
                }
            }
        }
    }

    async fn subscribe(&self, conn: &Connection, inbox: &Sender<Msg>, flag: &Flag) -> CallResult<Vec<Task<()>>> {
        let mut tasks = Vec::new();
        tasks.push(subscribe(conn, &self.ex, owner_rule(BLUEZ)?, inbox, |_| Some(Msg::Owner), || Msg::Lost).await?);
        let changed = flag.clone();
        tasks.push(
            subscribe(
                conn,
                &self.ex,
                signal_rule(Some(BLUEZ), PROPERTIES, Some("PropertiesChanged"), None)?.path_namespace(BLUEZ_PATH)?.build(),
                inbox,
                move |_| changed.raise().then_some(Msg::Changed),
                || Msg::Lost,
            )
            .await?,
        );
        for member in ["InterfacesAdded", "InterfacesRemoved"] {
            let changed = flag.clone();
            tasks.push(
                subscribe(
                    conn,
                    &self.ex,
                    signal_rule(Some(BLUEZ), OBJECT_MANAGER, Some(member), None)?.build(),
                    inbox,
                    move |_| changed.raise().then_some(Msg::Changed),
                    || Msg::Lost,
                )
                .await?,
            );
        }
        Ok(tasks)
    }

    async fn read(&mut self, conn: &Connection) -> BluetoothState {
        // BlueZ is not started by asking: without it there is no adapter.
        let owner = name_owner(conn, BLUEZ).await;
        if let Ok(mut known) = self.bluez_owner.lock() {
            *known = owner.clone();
        }
        if owner.is_none() {
            self.adapters.clear();
            self.devices.clear();
            return BluetoothState::default();
        }
        if !self.agent_registered && self.agent() {
            self.agent_registered = register_agent(conn).await;
        }
        let objects: Objects = match call(conn, BLUEZ, "/", OBJECT_MANAGER, "GetManagedObjects", &()).await {
            Ok(objects) => objects,
            Err(error) => {
                tracing::debug!(%error, "bluetooth: BlueZ did not list its objects");
                return self.state.get().cloned().unwrap_or_default();
            }
        };
        let (state, adapters, devices) = describe(&objects, |address| self.connecting.contains_key(address));
        self.adapters = adapters;
        self.devices = devices;
        state
    }

    // --- pairing ---

    /// Whether the person asked to connect to the device at `path` in the
    /// last minute.
    fn asked_recently(&self, path: &str, now: Instant) -> bool {
        solicited(self.asked.lock().ok().and_then(|asked| asked.get(path).copied()), now)
    }

    /// The agent was asked something: show it, unless another request is
    /// on screen, the person turned this device down a moment ago, or
    /// devices nobody asked for ask too often.
    fn ask(&mut self, conn: &Connection, path: String, kind: PairingKind, reply: Option<Sender<Answer>>) {
        let now = Instant::now();
        self.declined.retain(|_, at| now.saturating_duration_since(*at) < DECLINED_QUIET);
        // BlueZ updates a shown passkey as digits are typed on the device.
        if let (Some(pairing), PairingKind::ShowPasskey { .. }) = (&mut self.pairing, &kind) {
            if pairing.path == path && matches!(pairing.kind, PairingKind::ShowPasskey { .. }) && reply.is_none() {
                pairing.kind = kind.clone();
                let id = pairing.id;
                self.emit_pairing(id, &path, kind);
                return;
            }
        }
        if self.declined.contains_key(&path) {
            tracing::info!(device = %path, "bluetooth: a device that was turned down asked again; refused without asking");
            if let Some(reply) = reply {
                let _ = reply.try_send(Answer::Reject);
            }
            return;
        }
        if self.pairing.is_some() {
            if let Some(reply) = reply {
                let _ = reply.try_send(Answer::Reject);
            }
            return;
        }
        // Nobody asked for this device: a few such questions a minute from
        // all devices together, and none for a while after the person
        // turned one down.
        if !self.asked_recently(&path, now) && !self.unsolicited.admit(now) {
            tracing::info!(device = %path, "bluetooth: too many pairing requests nobody asked for; refused without asking");
            if let Some(reply) = reply {
                let _ = reply.try_send(Answer::Reject);
            }
            return;
        }
        let _ = conn;
        let id = self.next_pairing;
        self.next_pairing += 1;
        self.pairing = Some(Pairing { id, path: path.clone(), kind: kind.clone(), reply, started: now });
        self.emit_pairing(id, &path, kind);
    }

    fn emit_pairing(&self, id: u64, path: &str, kind: PairingKind) {
        let known = self.devices.iter().find(|(_, known)| known.path == path);
        let state = self.state.get();
        let shown = known.and_then(|(address, _)| state.and_then(|state| state.devices.iter().find(|device| &device.address == address)));
        let address = known.map(|(address, _)| address.clone()).unwrap_or_else(|| address_of_path(path));
        let asked_at = self.asked.lock().ok().and_then(|asked| asked.get(path).copied());
        self.ctx.emit(Event::PairingRequest(PairingRequest {
            id,
            name: shown.map(|device| device.name.clone()).filter(|name| !name.is_empty()).unwrap_or_else(|| address.clone()),
            icon: shown.map(|device| device.icon.clone()).unwrap_or_default(),
            address,
            kind,
            solicited: solicited(asked_at, Instant::now()),
        }));
    }

    /// The person answered the request on screen.
    fn answer(&mut self, conn: &Connection, id: u64, accept: bool, code: Option<Secret>) {
        let Some(pairing) = self.pairing.as_ref().filter(|pairing| pairing.id == id) else { return };
        let answer = match (&pairing.kind, accept) {
            (_, false) => Answer::Reject,
            (PairingKind::EnterPin, true) => match code.as_ref().map(|code| code.expose().trim().to_owned()).filter(|pin| plausible_pin(pin)) {
                Some(pin) => Answer::Pin(pin),
                None => return,
            },
            (PairingKind::EnterPasskey, true) => match code.as_ref().and_then(|code| passkey(code.expose().trim())) {
                Some(passkey) => Answer::Passkey(passkey),
                None => return,
            },
            (_, true) => Answer::Accept,
        };
        let now = Instant::now();
        if answer == Answer::Reject {
            self.declined.insert(pairing.path.clone(), now);
            if !self.asked_recently(&pairing.path, now) {
                self.unsolicited.declined = Some(now);
            }
        } else if matches!(pairing.kind, PairingKind::Service(_)) {
            // One service, this time: the device stays untrusted, so that
            // the next service it wants (a keyboard's input, say) asks too.
        } else if pairing.reply.is_some() {
            // The person agreed to pair with this device: it may use its
            // services and reconnect by itself (as after pairing from the
            // shell).
            let (conn, path) = (conn.clone(), pairing.path.clone());
            if let Ok(mut asked) = self.asked.lock() {
                asked.insert(path.clone(), Instant::now());
            }
            self.spawn(async move {
                if let Err(error) = set_property(&conn, BLUEZ, &path, DEVICE, "Trusted", Value::from(true)).await {
                    tracing::debug!(%error, "bluetooth: the device was not marked as trusted");
                }
            });
        }
        self.end_pairing(answer);
    }

    /// Ends the request on screen with `answer` (BlueZ's call returns).
    fn end_pairing(&mut self, answer: Answer) {
        if let Some(pairing) = self.pairing.take() {
            if let Some(reply) = pairing.reply {
                let _ = reply.try_send(answer);
            }
            self.ctx.emit(Event::PairingClosed { id: pairing.id });
        }
    }

    fn command(&mut self, conn: &Connection, command: Command, inbox: &Sender<Msg>) {
        match command {
            Command::BluetoothSetEnabled(on) => {
                for (adapter, _) in self.adapters.clone() {
                    let conn = conn.clone();
                    self.spawn(async move {
                        if let Err(error) = set_property(&conn, BLUEZ, &adapter, ADAPTER, "Powered", Value::from(on)).await {
                            tracing::warn!(%error, "bluetooth: the adapter was not switched");
                        }
                    });
                }
            }
            Command::BluetoothDiscover(true) => {
                let adapters: Vec<String> = self.adapters.iter().filter(|(_, powered)| *powered).map(|(path, _)| path.clone()).collect();
                if adapters.is_empty() {
                    return;
                }
                for adapter in &adapters {
                    self.adapter_call(conn, adapter, "StartDiscovery");
                }
                self.discovery = Some((adapters, Instant::now() + DISCOVERY_TIME));
            }
            Command::BluetoothDiscover(false) => self.stop_discovery(conn),
            Command::BluetoothConnect { address } => {
                let Some(device) = self.devices.get(&address) else { return };
                // From now on, and for a minute, the agent agrees to pair
                // with this device.
                if let Ok(mut asked) = self.asked.lock() {
                    let now = Instant::now();
                    asked.retain(|_, at| solicited(Some(*at), now));
                    asked.insert(device.path.clone(), now);
                }
                if self.connecting.contains_key(&address) {
                    return;
                }
                let (conn, path, paired, inbox) = (conn.clone(), device.path.clone(), device.paired, inbox.clone());
                self.attempts += 1;
                let attempt = self.attempts;
                let done = address.clone();
                let task = self.ex.spawn(async move {
                    if let Err(error) = pair_and_connect(&conn, &path, paired).await {
                        tracing::warn!(%error, "bluetooth: could not connect");
                    }
                    let _ = inbox.send(Msg::ConnectDone { address: done, attempt }).await;
                });
                self.connecting.insert(address, (attempt, task));
            }
            Command::BluetoothDisconnect { address } => {
                let Some(device) = self.devices.get(&address) else { return };
                let (conn, path) = (conn.clone(), device.path.clone());
                // An attempt on its way is given up, pairing included.
                let was_connecting = self.connecting.remove(&address).is_some();
                self.spawn(async move {
                    if was_connecting {
                        let _ = call_raw(&conn, CALL_TIMEOUT, BLUEZ, &path, DEVICE, "CancelPairing", &()).await;
                    }
                    if let Err(error) = call_raw(&conn, CALL_TIMEOUT, BLUEZ, &path, DEVICE, "Disconnect", &()).await {
                        tracing::debug!(%error, "bluetooth: could not disconnect");
                    }
                });
            }
            Command::BluetoothForget { address } => {
                let Some(device) = self.devices.get(&address) else { return };
                let (conn, path, adapter) = (conn.clone(), device.path.clone(), device.adapter.clone());
                self.connecting.remove(&address);
                if let Ok(mut asked) = self.asked.lock() {
                    asked.remove(&path);
                }
                self.spawn(async move {
                    let Ok(device) = ObjectPath::try_from(path.as_str()) else { return };
                    if let Err(error) = call_raw(&conn, CALL_TIMEOUT, BLUEZ, &adapter, ADAPTER, "RemoveDevice", &(device,)).await {
                        tracing::warn!(%error, "bluetooth: the device was not removed");
                    }
                });
            }
            _ => {}
        }
    }

    fn spawn(&mut self, work: impl std::future::Future<Output = ()> + 'static) {
        self.calls.retain(|task| !task.is_finished());
        self.calls.push(self.ex.spawn(work));
    }

    fn adapter_call(&mut self, conn: &Connection, adapter: &str, method: &'static str) {
        let (conn, adapter) = (conn.clone(), adapter.to_owned());
        self.spawn(async move {
            if let Err(error) = call_raw(&conn, CALL_TIMEOUT, BLUEZ, &adapter, ADAPTER, method, &()).await {
                tracing::debug!(method, %error, "bluetooth: the adapter refused");
            }
        });
    }

    fn stop_discovery(&mut self, conn: &Connection) {
        if let Some((adapters, _)) = self.discovery.take() {
            for adapter in &adapters {
                self.adapter_call(conn, adapter, "StopDiscovery");
            }
        }
    }

    async fn unregister(&mut self, conn: &Connection) {
        if self.agent_registered {
            if let Ok(path) = ObjectPath::try_from(AGENT_PATH) {
                let _ = call_raw(conn, Duration::from_millis(500), BLUEZ, BLUEZ_PATH, AGENT_MANAGER, "UnregisterAgent", &(path,)).await;
            }
            self.agent_registered = false;
        }
    }
}

/// Registers the agent and makes it the default, so that pairing started
/// by a device, or by Settings (whose bridge registers no agent), is asked
/// here.
async fn register_agent(conn: &Connection) -> bool {
    let Ok(path) = ObjectPath::try_from(AGENT_PATH) else {
        return false;
    };
    // "KeyboardDisplay": the shell can show a code and take one, so BlueZ
    // uses the strongest pairing the device offers (numeric comparison or
    // passkey entry instead of "just works").
    match call_raw(conn, CALL_TIMEOUT, BLUEZ, BLUEZ_PATH, AGENT_MANAGER, "RegisterAgent", &(&path, "KeyboardDisplay")).await {
        Ok(_) => {}
        Err(error) if error.name() == Some("org.bluez.Error.AlreadyExists") => {}
        Err(error) => {
            tracing::debug!(%error, "bluetooth: the pairing agent was not registered");
            return false;
        }
    }
    if let Err(error) = call_raw(conn, CALL_TIMEOUT, BLUEZ, BLUEZ_PATH, AGENT_MANAGER, "RequestDefaultAgent", &(&path,)).await {
        tracing::debug!(%error, "bluetooth: the pairing agent is not the default one");
    }
    true
}

/// Pairs if needed, trusts the device (so that it may reconnect by
/// itself) and connects.
async fn pair_and_connect(conn: &Connection, path: &str, paired: bool) -> CallResult<()> {
    if !paired {
        match call_raw(conn, PAIR_TIMEOUT, BLUEZ, path, DEVICE, "Pair", &()).await {
            Ok(_) => {}
            Err(error) if error.name() == Some("org.bluez.Error.AlreadyExists") => {}
            Err(error) => return Err(error),
        }
        if let Err(error) = set_property(conn, BLUEZ, path, DEVICE, "Trusted", Value::from(true)).await {
            tracing::debug!(%error, "bluetooth: the device was not marked as trusted");
        }
    }
    match call_raw(conn, CONNECT_TIMEOUT, BLUEZ, path, DEVICE, "Connect", &()).await {
        Ok(_) => Ok(()),
        // Pairing connects some devices already.
        Err(error) if error.name() == Some("org.bluez.Error.AlreadyConnected") => Ok(()),
        Err(error) => Err(error),
    }
}

/// `AA:BB:CC:DD:EE:FF`.
fn plausible_address(address: &str) -> bool {
    address.len() == 17
        && address.bytes().enumerate().all(|(index, byte)| if index % 3 == 2 { byte == b':' } else { byte.is_ascii_hexdigit() })
}

/// The address in a device's object path (`.../dev_AA_BB_...`), for a
/// device the service has not listed yet.
fn address_of_path(path: &str) -> String {
    let address = path.rsplit('/').next().and_then(|last| last.strip_prefix("dev_")).map(|rest| rest.replace('_', ":").to_ascii_uppercase());
    address.filter(|address| plausible_address(address)).unwrap_or_else(|| "A device".to_owned())
}

/// What the shell sees of BlueZ's objects, and what the service keeps to
/// act on: the adapters and the devices by address.
fn describe(objects: &Objects, connecting: impl Fn(&str) -> bool) -> (BluetoothState, Vec<(String, bool)>, HashMap<String, Known>) {
    let mut adapters: Vec<(String, bool)> = Vec::new();
    let mut discovering = false;
    for (path, interfaces) in objects {
        if let Some(adapter) = interfaces.get(ADAPTER) {
            adapters.push((path.to_string(), prop_bool(adapter, "Powered").unwrap_or(false)));
            discovering |= prop_bool(adapter, "Discovering").unwrap_or(false);
        }
    }
    adapters.sort();

    let mut known = HashMap::new();
    let mut devices = Vec::new();
    for (path, interfaces) in objects {
        let Some(device) = interfaces.get(DEVICE) else { continue };
        let Some(address) = prop_str(device, "Address").map(|address| address.to_ascii_uppercase()).filter(|address| plausible_address(address)) else {
            continue;
        };
        let paired = prop_bool(device, "Paired").unwrap_or(false);
        let connected = prop_bool(device, "Connected").unwrap_or(false);
        // A device that was only seen and has no name is noise in a list
        // for people (BlueZ's alias for it is its address).
        let name = prop_str(device, "Name").or_else(|| (paired || connected).then(|| prop_str(device, "Alias")).flatten());
        let Some(name) = name else { continue };
        let name = prop_str(device, "Alias").map(|alias| clean(&alias, 64, false)).filter(|alias| !alias.is_empty()).unwrap_or_else(|| clean(&name, 64, false));
        if name.is_empty() {
            continue;
        }
        let icon = prop_str(device, "Icon")
            .filter(|icon| icon.len() <= 64 && icon.chars().all(|ch| ch.is_ascii_alphanumeric() || ch == '-' || ch == '_'))
            .unwrap_or_default();
        let battery = interfaces.get(BATTERY).and_then(|battery| prop_u32(battery, "Percentage")).map(|percent| percent.min(100) as u8);
        known.insert(
            address.clone(),
            Known {
                path: path.to_string(),
                adapter: prop_path(device, "Adapter").unwrap_or_else(|| parent_path(path.as_str())),
                paired,
            },
        );
        devices.push(BluetoothDevice {
            connecting: !connected && connecting(&address),
            address,
            name,
            icon,
            paired,
            connected,
            battery,
        });
    }
    // Paired devices first, then the discovered ones, each by name.
    devices.sort_by(|a, b| {
        b.paired.cmp(&a.paired).then_with(|| a.name.to_lowercase().cmp(&b.name.to_lowercase())).then_with(|| a.address.cmp(&b.address))
    });
    devices.truncate(MAX_DEVICES);
    let state = BluetoothState {
        available: !adapters.is_empty(),
        enabled: adapters.iter().any(|(_, powered)| *powered),
        discovering,
        devices,
    };
    (state, adapters, known)
}

/// `/org/bluez/hci0/dev_X` is a device of `/org/bluez/hci0`.
fn parent_path(path: &str) -> String {
    match path.rfind('/') {
        Some(0) | None => "/".to_owned(),
        Some(index) => path[..index].to_owned(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use zbus::zvariant::OwnedValue;

    #[test]
    fn requests_nobody_asked_for_are_limited_across_devices() {
        let start = Instant::now();
        let mut limit = Unsolicited::default();
        for _ in 0..UNSOLICITED_PER_MINUTE {
            assert!(limit.admit(start));
        }
        assert!(!limit.admit(start + Duration::from_secs(30)), "a fourth within the minute");
        assert!(limit.admit(start + Duration::from_secs(61)), "the next minute");
        // After the person turned one down, none for a while.
        let mut limit = Unsolicited { declined: Some(start), ..Unsolicited::default() };
        assert!(!limit.admit(start + Duration::from_secs(5)));
        assert!(limit.admit(start + DECLINED_QUIET));
    }

    #[test]
    fn the_agent_agrees_only_to_what_was_asked_for_recently() {
        let now = Instant::now();
        assert!(!solicited(None, now), "an unsolicited request is refused");
        assert!(solicited(Some(now), now));
        assert!(solicited(Some(now - Duration::from_secs(59)), now));
        assert!(!solicited(Some(now - Duration::from_secs(61)), now), "a minute later it is unsolicited again");
        assert!(!solicited(Some(now - Duration::from_secs(3600)), now));
    }

    #[test]
    fn addresses() {
        assert!(plausible_address("AA:BB:CC:DD:EE:FF"));
        assert!(plausible_address("00:1a:7D:da:71:13"));
        assert!(!plausible_address("AA:BB:CC:DD:EE"));
        assert!(!plausible_address("AA-BB-CC-DD-EE-FF"));
        assert!(!plausible_address("AA:BB:CC:DD:EE:FG"));
        assert!(!plausible_address("AA:BB:CC:DD:EE:FF:00"));
        assert!(!plausible_address(""));
    }

    fn props(entries: Vec<(&str, Value<'_>)>) -> Props {
        entries.into_iter().map(|(name, value)| (name.to_owned(), OwnedValue::try_from(value).unwrap())).collect()
    }

    fn object(path: &str, interfaces: Vec<(&str, Props)>) -> (OwnedObjectPath, HashMap<String, Props>) {
        (OwnedObjectPath::try_from(path).unwrap(), interfaces.into_iter().map(|(name, props)| (name.to_owned(), props)).collect())
    }

    #[test]
    fn describes_adapters_and_devices() {
        let objects: Objects = [
            object("/org/bluez/hci0", vec![(ADAPTER, props(vec![("Powered", Value::from(true)), ("Discovering", Value::from(true))]))]),
            object(
                "/org/bluez/hci0/dev_1",
                vec![
                    (
                        DEVICE,
                        props(vec![
                            ("Address", Value::from("aa:bb:cc:00:00:01")),
                            ("Name", Value::from("WH-1000")),
                            ("Alias", Value::from("My headphones")),
                            ("Icon", Value::from("audio-headphones")),
                            ("Paired", Value::from(true)),
                            ("Connected", Value::from(true)),
                            ("Adapter", Value::ObjectPath("/org/bluez/hci0".try_into().unwrap())),
                        ]),
                    ),
                    (BATTERY, props(vec![("Percentage", Value::U8(70))])),
                ],
            ),
            object(
                "/org/bluez/hci0/dev_2",
                vec![(DEVICE, props(vec![("Address", Value::from("AA:BB:CC:00:00:02")), ("Name", Value::from("Zebra keyboard")), ("Alias", Value::from("Zebra keyboard"))]))],
            ),
            object(
                "/org/bluez/hci0/dev_3",
                vec![(DEVICE, props(vec![("Address", Value::from("AA:BB:CC:00:00:03")), ("Name", Value::from("apple mouse")), ("Alias", Value::from("apple mouse"))]))],
            ),
            // Seen but nameless: left out.
            object("/org/bluez/hci0/dev_4", vec![(DEVICE, props(vec![("Address", Value::from("AA:BB:CC:00:00:04")), ("Alias", Value::from("AA-BB-CC-00-00-04"))]))]),
            // Nonsense: left out.
            object("/org/bluez/hci0/dev_5", vec![(DEVICE, props(vec![("Address", Value::from(5u32)), ("Name", Value::from("x"))]))]),
            object("/org/bluez/hci0/dev_6", vec![(DEVICE, props(vec![("Address", Value::from("not an address")), ("Name", Value::from("x"))]))]),
        ]
        .into();
        let (state, adapters, known) = describe(&objects, |address| address == "AA:BB:CC:00:00:03");
        assert!(state.available && state.enabled && state.discovering);
        assert_eq!(adapters, [("/org/bluez/hci0".to_owned(), true)]);
        let names: Vec<&str> = state.devices.iter().map(|device| device.name.as_str()).collect();
        assert_eq!(names, ["My headphones", "apple mouse", "Zebra keyboard"]);
        assert_eq!(
            state.devices[0],
            BluetoothDevice {
                address: "AA:BB:CC:00:00:01".into(),
                name: "My headphones".into(),
                icon: "audio-headphones".into(),
                paired: true,
                connected: true,
                connecting: false,
                battery: Some(70),
            }
        );
        assert!(state.devices[1].connecting);
        assert_eq!(known["AA:BB:CC:00:00:02"].adapter, "/org/bluez/hci0");
        assert_eq!(known.len(), 3);
    }

    #[test]
    fn no_adapter_means_unavailable() {
        let (state, adapters, known) = describe(&Objects::new(), |_| false);
        assert_eq!(state, BluetoothState::default());
        assert!(adapters.is_empty() && known.is_empty());
        assert_eq!(parent_path("/org/bluez/hci0/dev_1"), "/org/bluez/hci0");
        assert_eq!(parent_path("/x"), "/");
    }
}
