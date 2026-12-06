//! The session's secret agent for NetworkManager.
//!
//! NetworkManager asks the agents of the person's session when a connection
//! needs something it does not have: a Wi-Fi passphrase, an 802.1X user
//! name and password, a key's passphrase, a VPN password or one-time code.
//! The agent turns the request into fields for the shell's prompt and the
//! answer into the secrets NetworkManager expects.
//!
//! - Only NetworkManager may call the agent: the caller must own
//!   `org.freedesktop.NetworkManager` at that moment (asked on each call).
//! - One request is shown at a time; others wait (at most [`MAX_QUEUE`]).
//!   NetworkManager's `CancelGetSecrets` and a time limit end a request.
//! - Nothing is kept by the agent. Where the answer is kept is
//!   NetworkManager's choice, by the secret's flags: saved by
//!   NetworkManager in its own storage (flag 0), or asked every time
//!   (flag `NOT_SAVED`). The image has no keyring, so the agent stores
//!   nothing itself (`AGENT_OWNED` secrets are asked every time); "Remember"
//!   moves a secret to NetworkManager's storage, or out of it, by changing
//!   the profile's flag once the connection is up.
//! - Secrets are never logged; the copies this code makes are wiped. The
//!   copy inside the D-Bus reply belongs to zbus and is not.

use std::{
    collections::{HashMap, VecDeque},
    sync::{atomic::AtomicBool, Arc},
    time::{Duration, Instant},
};

use async_channel::{Receiver, Sender};
use async_executor::Task;
use zbus::{
    message::Header,
    zvariant::{ObjectPath, OwnedObjectPath, OwnedValue, Value},
    Connection,
};
use zeroize::Zeroizing;

use crate::{
    profile::{FLAG_AGENT_OWNED, FLAG_NONE, FLAG_NOT_REQUIRED, FLAG_NOT_SAVED},
    runtime::{call, call_raw, earliest, idle, name_owner, owner_rule, subscribe, wake, Backoff, Bus, BusKind, CallResult, Ctx, Exec, IdleEnd, Service, Wake, CALL_TIMEOUT},
    var::{as_dict, as_list, as_str, as_u32, clean, peel},
    vpnauth::{self, Server},
    Command, Event, Secret, SecretField, SecretKind, SecretProgress, SecretRequest,
};

const NM: &str = "org.freedesktop.NetworkManager";
const NM_PATH: &str = "/org/freedesktop/NetworkManager";
const AGENT_MANAGER_PATH: &str = "/org/freedesktop/NetworkManager/AgentManager";
const AGENT_MANAGER: &str = "org.freedesktop.NetworkManager.AgentManager";
const AGENT_PATH: &str = "/org/freedesktop/NetworkManager/SecretAgent";
const NM_CONNECTION: &str = "org.freedesktop.NetworkManager.Settings.Connection";
const NM_ACTIVE: &str = "org.freedesktop.NetworkManager.Connection.Active";
/// The agent's name for NetworkManager (one per user and name).
const IDENTIFIER: &str = "org.boswas.shell";
/// The agent understands the hints VPN plugins send.
const CAPABILITY_VPN_HINTS: u32 = 0x1;

// GetSecrets flags.
const ALLOW_INTERACTION: u32 = 0x1;
const REQUEST_NEW: u32 = 0x2;

/// Requests that wait while one is shown.
const MAX_QUEUE: usize = 8;
/// A request nobody answers is refused after this long (NetworkManager
/// usually gives up first and cancels it).
const REQUEST_TIMEOUT: Duration = Duration::from_secs(180);
/// How long the agent waits for a connection to come up before changing
/// where its secret is kept.
const STORAGE_WAIT: Duration = Duration::from_secs(150);
const MAX_FIELDS: usize = 6;
const MAX_HINTS: usize = 16;

pub(crate) type Settings = HashMap<String, HashMap<String, OwnedValue>>;

pub(crate) struct Secrets {
    ctx: Ctx,
    ex: Exec,
    bus: Option<Bus>,
    registered: bool,
    /// The connection of NetworkManager when the agent was registered.
    manager: Option<String>,
    current: Option<Active>,
    queue: VecDeque<Request>,
    next_id: u64,
    /// Changes of where a secret is kept, waiting for their connection.
    calls: Vec<Task<()>>,
}

/// One `GetSecrets` call.
struct Request {
    id: u64,
    path: String,
    setting: String,
    plan: Plan,
    started: Instant,
    done: Sender<Result<Settings, Refusal>>,
}

/// The request shown, and an OpenConnect sign-in on its way.
struct Active {
    request: Request,
    signing_in: Option<Arc<AtomicBool>>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Refusal {
    UserCanceled,
    AgentCanceled,
    NoSecrets,
}

enum Msg {
    Get(Box<Request>),
    Cancel { path: String, setting: String },
    SignedIn { id: u64, result: Result<vpnauth::Session, String> },
    Owner,
    Lost,
}

// --- what to ask, and how to answer ----------------------------------------------------

/// Where an answer goes in the secrets NetworkManager gets.
#[derive(Clone, Debug, PartialEq, Eq)]
enum Target {
    /// `setting[key]`.
    Setting(String),
    /// `vpn.secrets[key]`.
    VpnSecret(String),
    /// Used to sign in (OpenConnect), not returned.
    SignIn,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Field {
    shown: SecretField,
    target: Target,
    /// The secret's flags in the profile; `None` for what is no secret.
    flags: Option<u32>,
}

/// What the agent asks for one request and how it answers.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct Plan {
    kind: SecretKind,
    connection: String,
    vpn_type: String,
    message: String,
    fields: Vec<Field>,
    remember: Option<bool>,
    retry: bool,
    /// An OpenConnect server to sign in to with what was typed.
    sign_in: Option<Server>,
}

impl Plan {
    fn shown(&self, id: u64) -> SecretRequest {
        SecretRequest {
            id,
            kind: self.kind,
            connection: self.connection.clone(),
            vpn_type: self.vpn_type.clone(),
            message: self.message.clone(),
            fields: self.fields.iter().map(|field| field.shown.clone()).collect(),
            remember: self.remember,
            retry: self.retry,
        }
    }
}

fn section<'a>(connection: &'a Settings, name: &str) -> Option<&'a HashMap<String, OwnedValue>> {
    connection.get(name)
}

fn text_of(connection: &Settings, setting: &str, key: &str) -> Option<String> {
    section(connection, setting)?.get(key).and_then(|value| as_str(value)).map(str::to_owned)
}

fn u32_of(connection: &Settings, setting: &str, key: &str) -> Option<u32> {
    section(connection, setting)?.get(key).and_then(|value| as_u32(value))
}

/// `vpn.data` as text.
fn vpn_data(connection: &Settings) -> HashMap<String, String> {
    section(connection, "vpn")
        .and_then(|vpn| vpn.get("data"))
        .map(|data| as_dict(data).into_iter().filter_map(|(key, value)| Some((key.to_owned(), as_str(value)?.to_owned()))).take(256).collect())
        .unwrap_or_default()
}

fn first_eap(connection: &Settings) -> Option<String> {
    section(connection, "802-1x")?.get("eap").and_then(|value| as_list(peel(value))).and_then(|list| list.first()).and_then(as_str).map(str::to_owned)
}

fn label_for(key: &str) -> String {
    match key {
        "psk" | "password" | "leap-password" | "Xauth password" | "wep-key0" | "wep-key1" | "wep-key2" | "wep-key3" => "Password".into(),
        "identity" => "User name".into(),
        "private-key-password" | "phase2-private-key-password" | "cert-pass" | "user-certpass" | "key_pass" => "Private key password".into(),
        "pin" => "PIN".into(),
        "http-proxy-password" => "Proxy password".into(),
        "challenge-response" => "Response".into(),
        "IPSec secret" => "Group password".into(),
        "ipsec-psk" => "Pre-shared key".into(),
        "private-key" => "Private key".into(),
        other => clean(other, 40, false),
    }
}

fn vpn_type_name(service: &str) -> &'static str {
    match service.rsplit('.').next().unwrap_or("") {
        "openvpn" => "OpenVPN",
        "openconnect" => "OpenConnect",
        "vpnc" => "Cisco IPsec (vpnc)",
        "l2tp" => "L2TP/IPsec",
        "strongswan" => "IPsec (strongSwan)",
        _ => "VPN",
    }
}

fn plausible_key(key: &str) -> bool {
    !key.is_empty() && key.len() <= 64 && key.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, ' ' | '-' | '_' | '.'))
}

/// Turns NetworkManager's request into what to ask. `Err` when the agent
/// has nothing to ask for this request (NetworkManager is told there are
/// no secrets).
pub(crate) fn plan(connection: &Settings, setting: &str, hints: &[String], flags: u32) -> Result<Plan, &'static str> {
    if flags & ALLOW_INTERACTION == 0 {
        return Err("the agent keeps no secrets and may not ask");
    }
    let kind_of_connection = text_of(connection, "connection", "type").unwrap_or_default();
    let name = text_of(connection, "connection", "id").map(|id| clean(&id, 128, false)).filter(|id| !id.is_empty()).unwrap_or_else(|| "this network".into());
    let hints: Vec<&str> = hints.iter().take(MAX_HINTS).map(String::as_str).collect();
    let flag_of = |key: &str| u32_of(connection, setting, &format!("{key}-flags")).unwrap_or(FLAG_NONE);
    let secret_field = |key: &str, optional: bool| Field {
        shown: SecretField { key: key.to_owned(), label: label_for(key), secret: true, value: String::new(), optional },
        target: Target::Setting(key.to_owned()),
        flags: Some(flag_of(key)),
    };
    let mut plan = Plan {
        kind: SecretKind::Other,
        connection: name,
        vpn_type: String::new(),
        message: String::new(),
        fields: Vec::new(),
        remember: None,
        retry: flags & REQUEST_NEW != 0,
        sign_in: None,
    };
    match setting {
        "802-11-wireless-security" => {
            plan.kind = SecretKind::Wifi;
            let key = match text_of(connection, setting, "key-mgmt").as_deref() {
                Some("wpa-psk" | "sae") | None => "psk".to_owned(),
                Some("none") => format!("wep-key{}", u32_of(connection, setting, "wep-tx-keyidx").unwrap_or(0).min(3)),
                Some("leap") => "leap-password".to_owned(),
                Some(_) => return Err("this Wi-Fi security asks nothing of the person"),
            };
            plan.fields.push(secret_field(&key, false));
        }
        "802-1x" => {
            plan.kind = if kind_of_connection == "802-11-wireless" { SecretKind::WifiEnterprise } else { SecretKind::Wired };
            let identity = Field {
                shown: SecretField {
                    key: "identity".into(),
                    label: "User name".into(),
                    secret: false,
                    value: text_of(connection, setting, "identity").map(|id| clean(&id, 256, false)).unwrap_or_default(),
                    optional: false,
                },
                target: Target::Setting("identity".into()),
                flags: None,
            };
            let wanted: Vec<&str> = hints.iter().copied().filter(|hint| {
                matches!(*hint, "identity" | "password" | "private-key-password" | "phase2-private-key-password" | "pin")
            }).collect();
            if !wanted.is_empty() {
                for key in wanted {
                    if key == "identity" {
                        plan.fields.push(identity.clone());
                    } else {
                        plan.fields.push(secret_field(key, false));
                    }
                }
            } else {
                match first_eap(connection).as_deref() {
                    Some("tls") => {
                        plan.fields.push(identity);
                        plan.fields.push(secret_field("private-key-password", false));
                    }
                    Some(_) | None => {
                        plan.fields.push(identity);
                        plan.fields.push(secret_field("password", false));
                    }
                }
            }
        }
        "vpn" => {
            plan.kind = SecretKind::Vpn;
            vpn_plan(connection, &hints, &mut plan)?;
        }
        "wireguard" => plan.fields.push(secret_field("private-key", false)),
        "gsm" | "cdma" => {
            let keys: Vec<&str> = hints.iter().copied().filter(|hint| matches!(*hint, "pin" | "password")).collect();
            for key in if keys.is_empty() { vec!["password"] } else { keys } {
                plan.fields.push(secret_field(key, false));
            }
        }
        _ => return Err("the agent does not know this setting"),
    }
    plan.fields.truncate(MAX_FIELDS);
    if plan.fields.is_empty() {
        return Err("nothing to ask");
    }
    // Remember is offered where every secret is one NetworkManager can
    // keep: not for one-time codes, nor for a sign-in done again each time.
    if plan.remember.is_none() && plan.sign_in.is_none() {
        let flags: Vec<u32> = plan.fields.iter().filter_map(|field| field.flags).collect();
        let one_time = plan.fields.iter().any(|field| matches!(&field.target, Target::VpnSecret(key) if key.contains("challenge")));
        if !flags.is_empty() && !one_time {
            plan.remember = Some(flags.iter().all(|flags| flags & (FLAG_NOT_SAVED | FLAG_AGENT_OWNED) == 0));
        }
    }
    Ok(plan)
}

fn vpn_plan(connection: &Settings, hints: &[&str], plan: &mut Plan) -> Result<(), &'static str> {
    let service = text_of(connection, "vpn", "service-type").unwrap_or_default();
    let data = vpn_data(connection);
    plan.vpn_type = vpn_type_name(&service).to_owned();
    let vpn_flag = |key: &str| data.get(&format!("{key}-flags")).and_then(|flags| flags.parse::<u32>().ok()).unwrap_or(FLAG_NONE);
    let field = |key: &str, secret: bool, optional: bool| Field {
        shown: SecretField { key: key.to_owned(), label: label_for(key), secret, value: String::new(), optional },
        target: Target::VpnSecret(key.to_owned()),
        flags: Some(vpn_flag(key)),
    };
    let user_name = text_of(connection, "vpn", "user-name")
        .or_else(|| data.get("username").cloned())
        .or_else(|| data.get("user").cloned())
        .or_else(|| data.get("Xauth username").cloned())
        .map(|name| clean(&name, 256, false))
        .unwrap_or_default();

    if service.ends_with(".openconnect") {
        let protocol = data.get("protocol").cloned().unwrap_or_else(|| "anyconnect".into());
        let gateway = data.get("gateway").cloned().unwrap_or_default();
        let file = |key: &str| data.get(key).filter(|path| !path.is_empty()).cloned();
        let server = Server { gateway, protocol, ca_file: file("cacert"), user_cert: file("usercert"), user_key: file("userkey") };
        if vpnauth::arguments(&server, "user").is_none() {
            return Err("the OpenConnect profile names no usable server");
        }
        plan.sign_in = Some(server);
        let sign_in = |key: &str, label: &str, secret: bool, value: String, optional: bool| Field {
            shown: SecretField { key: key.to_owned(), label: label.to_owned(), secret, value, optional },
            target: Target::SignIn,
            flags: None,
        };
        plan.fields.push(sign_in("username", "User name", false, user_name, false));
        plan.fields.push(sign_in("password", "Password", true, String::new(), false));
        plan.fields.push(sign_in("code", "Second password or code (if you have one)", true, String::new(), true));
        return Ok(());
    }

    for hint in hints {
        if let Some(message) = hint.strip_prefix("x-vpn-message:") {
            plan.message = clean(message, 400, true);
        } else if let Some(key) = hint.strip_prefix("x-dynamic-challenge-echo:") {
            if plausible_key(key) {
                plan.fields.push(Field { shown: SecretField { label: "Response".into(), ..field(key, false, false).shown }, ..field(key, false, false) });
            }
        } else if let Some(key) = hint.strip_prefix("x-dynamic-challenge:") {
            if plausible_key(key) {
                plan.fields.push(Field { shown: SecretField { label: "Response".into(), ..field(key, true, false).shown }, ..field(key, true, false) });
            }
        } else if *hint == "username" {
            plan.message = "This VPN connection has no user name. Add it in Settings > Network & internet > VPN.".into();
        } else if hint.starts_with("x-") {
            // Hints this agent does not know are left alone.
        } else if plausible_key(hint) {
            plan.fields.push(field(hint, true, false));
        }
    }
    if plan.fields.is_empty() && plan.message.is_empty() {
        // The first request comes without hints: ask what the plugin
        // needs by its settings.
        let not_required = |key: &str| vpn_flag(key) & FLAG_NOT_REQUIRED != 0;
        match service.rsplit('.').next().unwrap_or("") {
            "openvpn" => match data.get("connection-type").map(String::as_str) {
                Some("tls") => plan.fields.push(field("cert-pass", true, true)),
                Some("static-key") => return Err("a static-key OpenVPN connection needs no secret"),
                _ => {
                    if !not_required("password") {
                        plan.fields.push(field("password", true, false));
                    }
                }
            },
            "vpnc" => {
                if data.get("xauth-password-type").map(String::as_str) != Some("unused") {
                    plan.fields.push(field("Xauth password", true, false));
                }
                if data.get("ipsec-secret-type").map(String::as_str) == Some("ask") {
                    plan.fields.push(field("IPSec secret", true, false));
                }
            }
            "l2tp" => {
                plan.fields.push(field("password", true, false));
                if data.get("ipsec-enabled").map(String::as_str) == Some("yes") && vpn_flag("ipsec-psk") & FLAG_NOT_SAVED != 0 {
                    plan.fields.push(field("ipsec-psk", true, false));
                }
            }
            _ => plan.fields.push(field("password", true, false)),
        }
    }
    Ok(())
}

/// The secrets for NetworkManager from what was typed. Values for fields
/// the plan did not offer are ignored.
fn answer(plan: &Plan, setting: &str, values: &[(String, Secret)], session: Option<&vpnauth::Session>) -> Settings {
    let mut out: Settings = HashMap::new();
    let mut vpn: HashMap<String, String> = HashMap::new();
    for field in &plan.fields {
        let Some((_, value)) = values.iter().find(|(key, _)| *key == field.shown.key) else { continue };
        match &field.target {
            Target::Setting(key) => {
                if let Ok(value) = OwnedValue::try_from(Value::from(value.expose())) {
                    out.entry(setting.to_owned()).or_default().insert(key.clone(), value);
                }
            }
            Target::VpnSecret(key) => {
                vpn.insert(key.clone(), value.expose().to_owned());
            }
            Target::SignIn => {}
        }
    }
    if let Some(session) = session {
        vpn.insert("cookie".into(), session.cookie.as_str().to_owned());
        vpn.insert("gateway".into(), session.gateway.clone());
        vpn.insert("gwcert".into(), session.fingerprint.clone());
        if let Some(resolve) = &session.resolve {
            vpn.insert("resolve".into(), resolve.clone());
        }
    }
    if !vpn.is_empty() {
        if let Ok(value) = OwnedValue::try_from(Value::from(vpn.clone())) {
            out.entry("vpn".into()).or_default().insert("secrets".into(), value);
        }
        // The copies made here are wiped.
        for (_, mut secret) in vpn.drain() {
            zeroize::Zeroize::zeroize(&mut secret);
        }
    }
    out
}

// --- the agent object ---------------------------------------------------------------

struct Agent {
    inbox: Sender<Msg>,
    next: Arc<std::sync::atomic::AtomicU64>,
}

#[derive(Debug, zbus::DBusError)]
#[zbus(prefix = "org.freedesktop.NetworkManager.SecretAgent")]
enum AgentError {
    #[zbus(error)]
    ZBus(zbus::Error),
    PermissionDenied(String),
    InvalidConnection(String),
    UserCanceled(String),
    AgentCanceled(String),
    NoSecrets(String),
}

/// A request is believed only from NetworkManager itself.
async fn from_manager(conn: &Connection, header: &Header<'_>) -> Result<(), AgentError> {
    let manager = name_owner(conn, NM).await;
    match (header.sender(), manager) {
        (Some(sender), Some(manager)) if sender.as_str() == manager => Ok(()),
        _ => {
            tracing::warn!("secrets: a request that does not come from NetworkManager was refused");
            Err(AgentError::PermissionDenied("only NetworkManager may ask the agent".into()))
        }
    }
}

#[zbus::interface(name = "org.freedesktop.NetworkManager.SecretAgent")]
impl Agent {
    #[allow(clippy::too_many_arguments)]
    async fn get_secrets(
        &self,
        connection: Settings,
        connection_path: OwnedObjectPath,
        setting_name: String,
        hints: Vec<String>,
        flags: u32,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] conn: &Connection,
    ) -> Result<Settings, AgentError> {
        from_manager(conn, &header).await?;
        if connection.len() > 64 || setting_name.len() > 64 {
            return Err(AgentError::InvalidConnection("the connection is not usable".into()));
        }
        let plan = match plan(&connection, &setting_name, &hints, flags) {
            Ok(plan) => plan,
            Err(why) => {
                tracing::debug!(setting = %setting_name, why, "secrets: nothing to ask");
                return Err(AgentError::NoSecrets("the agent has no secrets for this connection".into()));
            }
        };
        let (done, outcome) = async_channel::bounded(1);
        let request = Request {
            id: self.next.fetch_add(1, std::sync::atomic::Ordering::Relaxed),
            path: connection_path.to_string(),
            setting: setting_name,
            plan,
            started: Instant::now(),
            done,
        };
        let stopping = || AgentError::AgentCanceled("the agent is stopping".into());
        self.inbox.send(Msg::Get(Box::new(request))).await.map_err(|_| stopping())?;
        match outcome.recv().await {
            Ok(Ok(secrets)) => Ok(secrets),
            Ok(Err(Refusal::UserCanceled)) => Err(AgentError::UserCanceled("the person cancelled".into())),
            Ok(Err(Refusal::NoSecrets)) => Err(AgentError::NoSecrets("no answer".into())),
            Ok(Err(Refusal::AgentCanceled)) | Err(_) => Err(stopping()),
        }
    }

    async fn cancel_get_secrets(
        &self,
        connection_path: OwnedObjectPath,
        setting_name: String,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] conn: &Connection,
    ) -> Result<(), AgentError> {
        from_manager(conn, &header).await?;
        let _ = self.inbox.send(Msg::Cancel { path: connection_path.to_string(), setting: setting_name }).await;
        Ok(())
    }

    /// The agent keeps nothing: agent-owned secrets are asked each time.
    async fn save_secrets(
        &self,
        _connection: Settings,
        _connection_path: OwnedObjectPath,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] conn: &Connection,
    ) -> Result<(), AgentError> {
        from_manager(conn, &header).await
    }

    async fn delete_secrets(
        &self,
        _connection: Settings,
        _connection_path: OwnedObjectPath,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] conn: &Connection,
    ) -> Result<(), AgentError> {
        from_manager(conn, &header).await
    }
}

// --- the service --------------------------------------------------------------------

impl Service for Secrets {
    fn new(ctx: Ctx, ex: Exec) -> Self {
        Self { ctx, ex, bus: None, registered: false, manager: None, current: None, queue: VecDeque::new(), next_id: 1, calls: Vec::new() }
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
                        Ok(true) => return,
                        Ok(false) => {}
                        Err(error) => tracing::debug!(%error, "secrets: the system bus stopped answering"),
                    }
                    self.abandon_all(Refusal::AgentCanceled);
                    self.registered = false;
                    self.bus = None;
                }
                Err(error) => tracing::debug!(%error, "secrets: no system bus"),
            }
            if let IdleEnd::Closed = idle(&commands, backoff.next(), |_| false).await {
                return;
            }
        }
    }

    async fn shutdown(&mut self) {
        self.abandon_all(Refusal::AgentCanceled);
        self.calls.clear();
        if let Some(bus) = self.bus.take() {
            if self.registered {
                let _ = call_raw(&bus.conn, Duration::from_millis(500), NM, AGENT_MANAGER_PATH, AGENT_MANAGER, "Unregister", &()).await;
                self.registered = false;
            }
        }
    }
}

impl Secrets {
    async fn serve(&mut self, conn: &Connection, commands: &Receiver<Command>) -> CallResult<bool> {
        let (inbox, messages) = async_channel::unbounded::<Msg>();
        let _owner = subscribe(conn, &self.ex, owner_rule(NM)?, &inbox, |_| Some(Msg::Owner), || Msg::Lost).await?;
        let next = Arc::new(std::sync::atomic::AtomicU64::new(self.next_id));
        conn.object_server().at(AGENT_PATH, Agent { inbox: inbox.clone(), next }).await?;
        self.register(conn).await;
        loop {
            let deadline = earliest(
                self.current.as_ref().map(|active| active.request.started + REQUEST_TIMEOUT),
                self.queue.iter().map(|request| request.started + REQUEST_TIMEOUT).min(),
            );
            match wake(commands, &messages, deadline).await {
                Wake::Closed => return Ok(true),
                Wake::Message(Msg::Lost) => return Ok(false),
                Wake::Message(Msg::Owner) => {
                    let manager = name_owner(conn, NM).await;
                    if manager != self.manager {
                        // A new NetworkManager knows nothing of the agent
                        // or of what the old one asked.
                        self.abandon_all(Refusal::AgentCanceled);
                        self.registered = false;
                    }
                    if !self.registered && manager.is_some() {
                        self.register(conn).await;
                    }
                }
                Wake::Message(Msg::Get(request)) => self.begin(*request),
                Wake::Message(Msg::Cancel { path, setting }) => self.withdraw(&path, &setting),
                Wake::Message(Msg::SignedIn { id, result }) => self.signed_in(id, result),
                Wake::Timer => self.expire(),
                Wake::Command(Command::SecretRespond { id, values, remember }) => self.respond(conn, id, values, remember, &inbox),
                Wake::Command(Command::SecretCancel { id }) => {
                    if self.current.as_ref().is_some_and(|active| active.request.id == id) {
                        self.finish(Err(Refusal::UserCanceled));
                    }
                }
                Wake::Command(_) => {}
            }
        }
    }

    async fn register(&mut self, conn: &Connection) {
        if name_owner(conn, NM).await.is_none() {
            return;
        }
        self.registered = true;
        match call_raw(conn, CALL_TIMEOUT, NM, AGENT_MANAGER_PATH, AGENT_MANAGER, "RegisterWithCapabilities", &(IDENTIFIER, CAPABILITY_VPN_HINTS)).await {
            Ok(_) => {
                self.manager = name_owner(conn, NM).await;
                tracing::debug!("secrets: registered as NetworkManager's secret agent");
            }
            Err(error) => {
                self.registered = false;
                self.manager = None;
                tracing::debug!(%error, "secrets: NetworkManager did not take the agent");
            }
        }
    }

    fn progress(&self, id: u64, progress: SecretProgress) {
        self.ctx.emit(Event::SecretProgress { id, progress });
    }

    fn begin(&mut self, request: Request) {
        self.next_id = self.next_id.max(request.id + 1);
        if self.queue.len() >= MAX_QUEUE {
            let _ = request.done.try_send(Err(Refusal::NoSecrets));
            return;
        }
        self.queue.push_back(request);
        self.next();
    }

    fn next(&mut self) {
        while self.current.is_none() {
            let Some(request) = self.queue.pop_front() else { return };
            if request.done.is_closed() {
                continue;
            }
            self.ctx.emit(Event::SecretRequest(request.plan.shown(request.id)));
            self.current = Some(Active { request, signing_in: None });
        }
    }

    /// NetworkManager withdrew a request.
    fn withdraw(&mut self, path: &str, setting: &str) {
        let matches = |request: &Request| request.path == path && request.setting == setting;
        if self.current.as_ref().is_some_and(|active| matches(&active.request)) {
            self.finish(Err(Refusal::AgentCanceled));
        }
        self.queue.retain(|request| {
            let keep = !matches(request);
            if !keep {
                let _ = request.done.try_send(Err(Refusal::AgentCanceled));
            }
            keep
        });
    }

    fn expire(&mut self) {
        let now = Instant::now();
        if self.current.as_ref().is_some_and(|active| active.request.started + REQUEST_TIMEOUT <= now) {
            self.finish(Err(Refusal::NoSecrets));
        }
        self.queue.retain(|request| {
            let keep = request.started + REQUEST_TIMEOUT > now;
            if !keep {
                let _ = request.done.try_send(Err(Refusal::NoSecrets));
            }
            keep
        });
    }

    fn respond(&mut self, conn: &Connection, id: u64, values: Vec<(String, Secret)>, remember: bool, inbox: &Sender<Msg>) {
        let Some(active) = self.current.as_mut().filter(|active| active.request.id == id) else { return };
        let plan = &active.request.plan;
        // Everything that is not optional must be there.
        let missing = plan.fields.iter().any(|field| {
            !field.shown.optional && !values.iter().any(|(key, value)| *key == field.shown.key && !value.expose().is_empty())
        });
        if missing {
            self.progress(id, SecretProgress::Failed("Fill in every field.".into()));
            return;
        }
        if let Some(server) = plan.sign_in.clone() {
            if active.signing_in.is_some() {
                return;
            }
            let get = |key: &str| values.iter().find(|(name, _)| name == key).map(|(_, value)| value.clone());
            let user = get("username").map(|user| user.expose().trim().to_owned()).unwrap_or_default();
            let (Some(password), code) = (get("password"), get("code")) else { return };
            let stop = Arc::new(AtomicBool::new(false));
            active.signing_in = Some(stop.clone());
            let (program, inbox) = (self.ctx.env.openconnect.clone(), inbox.clone());
            self.progress(id, SecretProgress::Working("Signing in…".into()));
            let spawned = std::thread::Builder::new().name("boswas-vpn-sign-in".into()).spawn(move || {
                let result = vpnauth::sign_in(&program, &server, &user, &password, code.as_ref(), &stop);
                let _ = inbox.try_send(Msg::SignedIn { id, result });
            });
            if spawned.is_err() {
                self.finish(Err(Refusal::NoSecrets));
            }
            return;
        }
        let secrets = answer(plan, &active.request.setting, &values, None);
        let change = plan.remember.is_some_and(|initial| initial != remember);
        let storage = change.then(|| (active.request.path.clone(), active.request.setting.clone(), storage_fields(plan, &values)));
        if let Some((path, setting, fields)) = storage {
            self.change_storage(conn, path, setting, fields, remember);
        }
        self.finish(Ok(secrets));
    }

    fn signed_in(&mut self, id: u64, result: Result<vpnauth::Session, String>) {
        let Some(active) = self.current.as_mut().filter(|active| active.request.id == id) else { return };
        active.signing_in = None;
        match result {
            Ok(session) => {
                let secrets = answer(&active.request.plan, &active.request.setting, &[], Some(&session));
                self.finish(Ok(secrets));
            }
            Err(message) => self.progress(id, SecretProgress::Failed(message)),
        }
    }

    /// Ends the shown request and answers NetworkManager.
    fn finish(&mut self, outcome: Result<Settings, Refusal>) {
        if let Some(active) = self.current.take() {
            if let Some(stop) = &active.signing_in {
                stop.store(true, std::sync::atomic::Ordering::Relaxed);
            }
            self.progress(active.request.id, SecretProgress::Done);
            let _ = active.request.done.try_send(outcome);
        }
        self.next();
    }

    fn abandon_all(&mut self, refusal: Refusal) {
        self.finish(Err(refusal));
        for request in self.queue.drain(..) {
            let _ = request.done.try_send(Err(refusal));
        }
    }

    /// The person chose to keep the secret for next time, or not to: once
    /// the connection is up, the profile's flag says so (and NetworkManager
    /// keeps or drops the secret). Changing the profile while it is being
    /// activated would end the activation, so this waits.
    fn change_storage(&mut self, conn: &Connection, path: String, setting: String, fields: Vec<(Target, Option<Zeroizing<String>>)>, remember: bool) {
        let conn = conn.clone();
        self.calls.retain(|task| !task.is_finished());
        self.calls.push(self.ex.spawn(async move {
            if !wait_until_up(&conn, &path).await && remember {
                return;
            }
            if let Err(error) = store(&conn, &path, &setting, &fields, remember).await {
                tracing::warn!(%error, "secrets: where the secret is kept could not be changed");
            }
        }));
    }
}

/// The secrets of a request whose flags change, with what was typed for
/// them (a copy that wipes itself).
fn storage_fields(plan: &Plan, values: &[(String, Secret)]) -> Vec<(Target, Option<Zeroizing<String>>)> {
    plan.fields
        .iter()
        .filter(|field| field.flags.is_some())
        .map(|field| {
            let value = values.iter().find(|(key, _)| *key == field.shown.key).map(|(_, value)| Zeroizing::new(value.expose().to_owned()));
            (field.target.clone(), value)
        })
        .collect()
}

/// Waits until the profile at `path` is active (true) or its activation
/// is over without it (false).
async fn wait_until_up(conn: &Connection, path: &str) -> bool {
    let deadline = Instant::now() + STORAGE_WAIT;
    let mut seen = false;
    while Instant::now() < deadline {
        let actives: Vec<OwnedObjectPath> = match crate::runtime::get_property(conn, NM, NM_PATH, NM, "ActiveConnections").await {
            Ok(value) => as_list(peel(&value)).map(|list| list.iter().filter_map(|item| OwnedObjectPath::try_from(item.clone()).ok()).collect()).unwrap_or_default(),
            Err(_) => return false,
        };
        let mut state = None;
        for active in actives.iter().take(32) {
            let profile = crate::runtime::get_property(conn, NM, active.as_str(), NM_ACTIVE, "Connection").await.ok();
            if profile.as_ref().and_then(|value| crate::var::as_path(value)) == Some(path) {
                state = crate::runtime::get_property(conn, NM, active.as_str(), NM_ACTIVE, "State").await.ok().and_then(|value| as_u32(&value));
            }
        }
        match state {
            Some(2) => return true,
            Some(1) => seen = true,
            _ if seen => return false,
            _ => {}
        }
        async_io::Timer::after(Duration::from_millis(500)).await;
    }
    false
}

/// Changes the flags of the secrets in the profile (and, to keep them,
/// gives NetworkManager the secrets of the setting, which it would
/// otherwise drop on an update that carries some).
async fn store(conn: &Connection, path: &str, setting: &str, fields: &[(Target, Option<Zeroizing<String>>)], remember: bool) -> CallResult<()> {
    let flags = if remember { FLAG_NONE } else { FLAG_NOT_SAVED };
    let mut settings: Settings = call(conn, NM, path, NM_CONNECTION, "GetSettings", &()).await?;
    let mut secrets: Settings = if remember { call(conn, NM, path, NM_CONNECTION, "GetSecrets", &(setting,)).await.unwrap_or_default() } else { HashMap::new() };
    let section = settings.entry(setting.to_owned()).or_default();
    for (target, value) in fields {
        match target {
            Target::Setting(key) => {
                section.insert(format!("{key}-flags"), OwnedValue::from(flags));
                if let (true, Some(value)) = (remember, value) {
                    if let Ok(value) = OwnedValue::try_from(Value::from(value.as_str())) {
                        secrets.entry(setting.to_owned()).or_default().insert(key.clone(), value);
                    }
                }
            }
            Target::VpnSecret(key) => {
                let mut data: HashMap<String, String> = section
                    .get("data")
                    .map(|data| as_dict(data).into_iter().filter_map(|(k, v)| Some((k.to_owned(), as_str(v)?.to_owned()))).collect())
                    .unwrap_or_default();
                data.insert(format!("{key}-flags"), flags.to_string());
                if let Ok(value) = OwnedValue::try_from(Value::from(data)) {
                    section.insert("data".into(), value);
                }
                if let (true, Some(value)) = (remember, value) {
                    let current = secrets.get("vpn").and_then(|vpn| vpn.get("secrets")).map(|value| {
                        as_dict(value).into_iter().filter_map(|(k, v)| Some((k.to_owned(), as_str(v)?.to_owned()))).collect::<HashMap<String, String>>()
                    });
                    let mut map = current.unwrap_or_default();
                    map.insert(key.clone(), value.as_str().to_owned());
                    if let Ok(value) = OwnedValue::try_from(Value::from(map)) {
                        secrets.entry("vpn".into()).or_default().insert("secrets".into(), value);
                    }
                }
            }
            Target::SignIn => {}
        }
    }
    for (name, values) in secrets {
        let section = settings.entry(name).or_default();
        for (key, value) in values {
            section.insert(key, value);
        }
    }
    let path = ObjectPath::try_from(path).map_err(|error| crate::runtime::CallError::Bus(error.into()))?;
    call_raw(conn, crate::runtime::CALL_TIMEOUT, NM, path.as_str(), NM_CONNECTION, "Update", &(settings,)).await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn settings(entries: Vec<(&str, Vec<(&str, Value<'_>)>)>) -> Settings {
        entries
            .into_iter()
            .map(|(name, keys)| (name.to_owned(), keys.into_iter().map(|(key, value)| (key.to_owned(), OwnedValue::try_from(value).unwrap())).collect()))
            .collect()
    }

    fn keys(plan: &Plan) -> Vec<&str> {
        plan.fields.iter().map(|field| field.shown.key.as_str()).collect()
    }

    const ASK: u32 = ALLOW_INTERACTION;

    #[test]
    fn wifi_passphrases() {
        let wpa = settings(vec![
            ("connection", vec![("id", Value::from("Home")), ("type", Value::from("802-11-wireless"))]),
            ("802-11-wireless-security", vec![("key-mgmt", Value::from("wpa-psk"))]),
        ]);
        let plan = plan(&wpa, "802-11-wireless-security", &[], ASK | REQUEST_NEW).unwrap();
        assert_eq!((plan.kind, plan.connection.as_str(), keys(&plan)), (SecretKind::Wifi, "Home", vec!["psk"]));
        assert!(plan.retry && plan.fields[0].shown.secret);
        assert_eq!(plan.remember, Some(true), "a passphrase without flags is kept by NetworkManager");
        let wep = settings(vec![("802-11-wireless-security", vec![("key-mgmt", Value::from("none")), ("wep-tx-keyidx", Value::from(2u32))])]);
        assert_eq!(keys(&plan_of(&wep, "802-11-wireless-security")), ["wep-key2"]);
        // Without permission to ask, there is nothing to give.
        assert!(super::plan(&wpa, "802-11-wireless-security", &[], 0).is_err());
        let answer = answer(&plan, "802-11-wireless-security", &[("psk".into(), Secret::new("correct horse".into())), ("other".into(), Secret::new("x".into()))], None);
        assert_eq!(answer.len(), 1);
        assert_eq!(answer["802-11-wireless-security"].len(), 1, "keys that were not asked for are dropped");
        assert_eq!(as_str(&answer["802-11-wireless-security"]["psk"]), Some("correct horse"));
    }

    fn plan_of(connection: &Settings, setting: &str) -> Plan {
        plan(connection, setting, &[], ASK).unwrap()
    }

    #[test]
    fn enterprise_sign_ins_ask_name_and_password_or_the_key_passphrase() {
        let peap = settings(vec![
            ("connection", vec![("id", Value::from("Office")), ("type", Value::from("802-11-wireless"))]),
            ("802-1x", vec![("eap", Value::from(vec!["peap"])), ("identity", Value::from("asha")), ("password-flags", Value::from(2u32))]),
        ]);
        let plan = plan_of(&peap, "802-1x");
        assert_eq!((plan.kind, keys(&plan)), (SecretKind::WifiEnterprise, vec!["identity", "password"]));
        assert_eq!(plan.fields[0].shown.value, "asha");
        assert!(!plan.fields[0].shown.secret && plan.fields[1].shown.secret);
        assert_eq!(plan.remember, Some(false), "asked every time");
        let answer = answer(&plan, "802-1x", &[("identity".into(), Secret::new("asha2".into())), ("password".into(), Secret::new("pw".into()))], None);
        assert_eq!(as_str(&answer["802-1x"]["identity"]), Some("asha2"));
        assert_eq!(as_str(&answer["802-1x"]["password"]), Some("pw"));

        let tls = settings(vec![
            ("connection", vec![("id", Value::from("Wired")), ("type", Value::from("802-3-ethernet"))]),
            ("802-1x", vec![("eap", Value::from(vec!["tls"]))]),
        ]);
        let plan = plan_of(&tls, "802-1x");
        assert_eq!((plan.kind, keys(&plan)), (SecretKind::Wired, vec!["identity", "private-key-password"]));
        // NetworkManager's hints win.
        let plan = super::plan(&peap, "802-1x", &["password".into(), "nonsense".into()], ASK).unwrap();
        assert_eq!(keys(&plan), ["password"]);
    }

    fn vpn(service: &str, data: Vec<(&str, &str)>) -> Settings {
        let data: HashMap<String, String> = data.into_iter().map(|(k, v)| (k.to_owned(), v.to_owned())).collect();
        settings(vec![
            ("connection", vec![("id", Value::from("Work")), ("type", Value::from("vpn"))]),
            ("vpn", vec![("service-type", Value::from(service)), ("data", Value::from(data))]),
        ])
    }

    #[test]
    fn vpn_requests_follow_the_plugin_and_its_hints() {
        let openvpn = vpn("org.freedesktop.NetworkManager.openvpn", vec![("connection-type", "password-tls"), ("password-flags", "2")]);
        let plan = plan_of(&openvpn, "vpn");
        assert_eq!((plan.kind, plan.vpn_type.as_str(), keys(&plan)), (SecretKind::Vpn, "OpenVPN", vec!["password"]));
        assert_eq!(plan.remember, Some(false));
        let answer = answer(&plan, "vpn", &[("password".into(), Secret::new("pw".into()))], None);
        let secrets: HashMap<String, String> = HashMap::try_from(answer["vpn"]["secrets"].try_clone().unwrap()).unwrap();
        assert_eq!(secrets["password"], "pw");

        // A one-time code asked for during the connection, with the server's text.
        let hints = vec!["x-dynamic-challenge:challenge-response".to_owned(), "x-vpn-message:Enter the code from your phone\u{1b}[0m".to_owned()];
        let plan = super::plan(&openvpn, "vpn", &hints, ASK | REQUEST_NEW).unwrap();
        assert_eq!(keys(&plan), ["challenge-response"]);
        assert_eq!(plan.fields[0].shown.label, "Response");
        assert_eq!(plan.message, "Enter the code from your phone[0m");
        assert_eq!(plan.remember, None, "a one-time code is not kept");
        let echo = super::plan(&openvpn, "vpn", &["x-dynamic-challenge-echo:challenge-response".to_owned()], ASK).unwrap();
        assert!(!echo.fields[0].shown.secret);
        // The private key passphrase.
        let plan = super::plan(&openvpn, "vpn", &["cert-pass".to_owned(), "x-vpn-message:A private key password is required.".to_owned()], ASK).unwrap();
        assert_eq!(keys(&plan), ["cert-pass"]);
        assert_eq!(plan.fields[0].shown.label, "Private key password");
        // Hints that are not keys are not fields.
        let plan = super::plan(&openvpn, "vpn", &["../../x".to_owned(), "password".to_owned()], ASK).unwrap();
        assert_eq!(keys(&plan), ["password"]);

        let vpnc = vpn("org.freedesktop.NetworkManager.vpnc", vec![("ipsec-secret-type", "ask")]);
        assert_eq!(keys(&plan_of(&vpnc, "vpn")), ["Xauth password", "IPSec secret"]);
        let l2tp = vpn("org.freedesktop.NetworkManager.l2tp", vec![("ipsec-enabled", "yes"), ("ipsec-psk-flags", "2")]);
        assert_eq!(keys(&plan_of(&l2tp, "vpn")), ["password", "ipsec-psk"]);
        assert_eq!(plan_of(&l2tp, "vpn").vpn_type, "L2TP/IPsec");
        let static_key = vpn("org.freedesktop.NetworkManager.openvpn", vec![("connection-type", "static-key")]);
        assert!(super::plan(&static_key, "vpn", &[], ASK).is_err());
    }

    #[test]
    fn openconnect_signs_in_with_what_was_typed() {
        let oc = vpn("org.freedesktop.NetworkManager.openconnect", vec![("gateway", "vpn.example.com"), ("protocol", "gp")]);
        let plan = plan_of(&oc, "vpn");
        assert_eq!(keys(&plan), ["username", "password", "code"]);
        assert!(plan.fields[2].shown.optional);
        assert_eq!(plan.remember, None);
        assert_eq!(plan.sign_in.as_ref().unwrap().protocol, "gp");
        let session = vpnauth::Session {
            cookie: Zeroizing::new("webvpn=1".into()),
            gateway: "https://vpn.example.com/".into(),
            fingerprint: "pin-sha256:x".into(),
            resolve: None,
        };
        // The typed password is not among what NetworkManager gets.
        let answer = answer(&plan, "vpn", &[("password".into(), Secret::new("pw".into()))], Some(&session));
        let secrets: HashMap<String, String> = HashMap::try_from(answer["vpn"]["secrets"].try_clone().unwrap()).unwrap();
        assert_eq!(secrets.len(), 3);
        assert_eq!((secrets["cookie"].as_str(), secrets["gwcert"].as_str()), ("webvpn=1", "pin-sha256:x"));
        let bad = vpn("org.freedesktop.NetworkManager.openconnect", vec![("gateway", "-oProxyCommand=x")]);
        assert!(super::plan(&bad, "vpn", &[], ASK).is_err());
    }

    #[test]
    fn unknown_settings_ask_nothing() {
        let other = settings(vec![("connection", vec![("id", Value::from("x"))])]);
        assert!(super::plan(&other, "bond", &[], ASK).is_err());
        let gsm = settings(vec![("gsm", vec![])]);
        assert_eq!(keys(&plan_of(&gsm, "gsm")), ["password"]);
    }
}
