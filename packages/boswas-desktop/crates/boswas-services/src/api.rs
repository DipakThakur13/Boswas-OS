//! The contract between the shell and the system services.
//!
//! The shell sends [`Command`]s and receives [`Event`]s. Every event that
//! describes a service carries that service's *whole* current state, so the
//! shell never has to merge deltas: it replaces what it shows.
//!
//! Nothing here blocks the shell: commands are queued, and a service that is
//! missing (no NetworkManager, no BlueZ, no battery) reports
//! `available: false` or `None` instead of failing.

use zeroize::Zeroizing;

/// A secret typed by the user (a Wi-Fi passphrase, a password). Wiped from
/// memory when dropped; never logged (its `Debug` prints nothing of it).
#[derive(Clone, PartialEq, Eq)]
pub struct Secret(Zeroizing<String>);

impl Secret {
    pub fn new(text: String) -> Self {
        Self(Zeroizing::new(text))
    }

    pub fn expose(&self) -> &str {
        &self.0
    }
}

impl std::fmt::Debug for Secret {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("Secret(..)")
    }
}

// --- network ----------------------------------------------------------------

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct NetworkState {
    /// NetworkManager is running and answering.
    pub available: bool,
    /// What the taskbar icon shows.
    pub connectivity: Connectivity,
    /// A wired device is connected.
    pub wired: bool,
    /// There is a Wi-Fi device.
    pub wifi_present: bool,
    pub wifi_enabled: bool,
    /// The connected access point, if any.
    pub wifi_connected: Option<String>,
    /// A scan is running.
    pub wifi_scanning: bool,
    /// Visible networks, strongest first, one entry per SSID.
    pub access_points: Vec<AccessPoint>,
    /// A VPN connection is active.
    pub vpn: bool,
    /// The VPN and WireGuard profiles, by name.
    pub vpns: Vec<VpnConnection>,
    /// Airplane mode: every radio is off.
    pub airplane: bool,
    /// The last failed connection attempt (wrong passphrase, timeout), for
    /// the shell to show once.
    pub error: Option<String>,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Connectivity {
    /// No connection.
    #[default]
    None,
    /// Connected to a network without internet access.
    Limited,
    /// A login page is in the way.
    Portal,
    /// Internet access.
    Full,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AccessPoint {
    pub ssid: String,
    /// 0 to 100.
    pub strength: u8,
    /// The network needs a passphrase (or other credentials).
    pub secured: bool,
    /// NetworkManager already has a profile for it, so connecting needs no
    /// passphrase.
    pub known: bool,
    pub connected: bool,
    pub connecting: bool,
    /// The network signs people in with 802.1X (WPA2/WPA3-Enterprise):
    /// connecting to it needs [`Command::WifiConnectEnterprise`] the first
    /// time.
    pub enterprise: bool,
}

/// A VPN or WireGuard connection profile of NetworkManager.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct VpnConnection {
    pub uuid: String,
    pub name: String,
    /// What kind of VPN, for people: "WireGuard", "OpenVPN", "OpenConnect",
    /// "L2TP/IPsec", "Cisco IPsec (vpnc)" or "VPN".
    pub kind: String,
    pub active: bool,
    pub connecting: bool,
}

// --- Bluetooth --------------------------------------------------------------

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct BluetoothState {
    /// BlueZ is running and there is an adapter.
    pub available: bool,
    pub enabled: bool,
    pub discovering: bool,
    /// Paired devices first, then discovered ones, each by name.
    pub devices: Vec<BluetoothDevice>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct BluetoothDevice {
    /// `AA:BB:CC:DD:EE:FF`.
    pub address: String,
    pub name: String,
    /// The freedesktop icon name BlueZ suggests (`audio-headphones`,
    /// `input-keyboard`, ...), or empty.
    pub icon: String,
    pub paired: bool,
    pub connected: bool,
    pub connecting: bool,
    /// Battery level 0 to 100, when the device reports one.
    pub battery: Option<u8>,
}

// --- audio ------------------------------------------------------------------

#[derive(Clone, Debug, Default, PartialEq)]
pub struct AudioState {
    /// The sound server answers.
    pub available: bool,
    /// The default output, if any.
    pub output: Option<AudioDevice>,
    /// The default input, if any.
    pub input: Option<AudioDevice>,
    pub outputs: Vec<AudioDevice>,
    pub inputs: Vec<AudioDevice>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct AudioDevice {
    /// The sound server's id of the device.
    pub id: u32,
    /// A name for people ("Speakers", "USB headset").
    pub name: String,
    /// 0.0 to 1.5 (above 1.0 is amplified).
    pub volume: f32,
    pub muted: bool,
    pub is_default: bool,
}

// --- power ------------------------------------------------------------------

#[derive(Clone, Debug, Default, PartialEq)]
pub struct PowerState {
    pub battery: Option<Battery>,
    /// Running on external power.
    pub on_ac: bool,
    /// The active power profile, when power-profiles-daemon is there.
    pub profile: Option<PowerProfile>,
    /// The profiles that can be chosen.
    pub profiles: Vec<PowerProfile>,
    /// What logind lets this session do.
    pub can_suspend: bool,
    pub can_hibernate: bool,
    pub can_reboot: bool,
    pub can_power_off: bool,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Battery {
    /// 0 to 100.
    pub percent: u8,
    pub charging: bool,
    pub full: bool,
    /// Seconds until empty (discharging) or full (charging), when known.
    pub seconds_left: Option<u64>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PowerProfile {
    PowerSaver,
    Balanced,
    Performance,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PowerAction {
    Suspend,
    Hibernate,
    Reboot,
    PowerOff,
    /// End this session (back to the login screen).
    LogOut,
}

/// The backlight of the built-in display.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Brightness {
    /// 0.0 to 1.0.
    pub level: f32,
}

// --- notifications ----------------------------------------------------------

#[derive(Clone, Debug, PartialEq)]
pub struct Notification {
    pub id: u32,
    /// The application's name as it gave it.
    pub app_name: String,
    /// A freedesktop icon name or an absolute file path; may be empty.
    pub app_icon: String,
    /// The `desktop-entry` hint (an application id), when given.
    pub desktop_entry: Option<String>,
    pub summary: String,
    /// Plain text: markup is removed by the service.
    pub body: String,
    /// (action key, label) pairs; the key `default` is the body click.
    pub actions: Vec<(String, String)>,
    pub urgency: Urgency,
    /// Milliseconds the toast stays; `None` leaves it to the shell's default.
    /// Critical notifications stay until dismissed.
    pub timeout_ms: Option<u32>,
    /// The notification asked not to be kept in the notification centre.
    pub transient: bool,
    /// A progress value 0 to 100 (the `value` hint), when given.
    pub progress: Option<u8>,
    /// Seconds since the Unix epoch when it arrived.
    pub time: u64,
    /// It replaces the notification with the same id that is already shown.
    pub replaces_existing: bool,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, PartialOrd, Ord)]
pub enum Urgency {
    Low,
    #[default]
    Normal,
    Critical,
}

/// Ids taken over from an earlier run of the notification server
/// ([`RestoredNotifications`]) are below this: half the range, which no
/// session reaches. The shell numbers its own notices from the top of the
/// range down to it, so the two never meet.
pub const RESTORED_ID_LIMIT: u32 = u32::MAX / 2;

/// A notification that was open when the program that ran the notification
/// server ended: what the server needs to go on answering for it
/// ([`RestoredNotifications`]).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct OpenNotification {
    pub id: u32,
    /// The keys of its actions (`default` needs none).
    pub action_keys: Vec<String>,
    pub critical: bool,
    /// What is left of the time its sender gave it (zero: it is over);
    /// `None` stays open until it is dismissed or closed.
    pub expires_in: Option<std::time::Duration>,
}

/// Where the notification server goes on after its program was started
/// again ([`crate::Services::start_restoring`]; the shell after a restart,
/// which keeps this itself). The senders still hold the ids they were
/// given and listen to the server's name, whoever owns it: with the ids
/// known again, `CloseNotification`, a replacement and `ActionInvoked`
/// mean what they meant before, and no id is handed out twice.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct RestoredNotifications {
    /// The id the next new notification gets (0 and 1: none was used; one
    /// at or beyond [`RESTORED_ID_LIMIT`] is not taken).
    pub next_id: u32,
    /// The notifications that were open, with ids below
    /// [`RESTORED_ID_LIMIT`]. They are taken as not resident: one whose
    /// action is invoked is closed.
    pub open: Vec<OpenNotification>,
}

// --- tray -------------------------------------------------------------------

/// A StatusNotifierItem.
#[derive(Clone, Debug, PartialEq)]
pub struct TrayItem {
    /// Stable key of the item (bus name and object path).
    pub key: String,
    pub id: String,
    pub title: String,
    /// A freedesktop icon name, when the item gives one.
    pub icon_name: String,
    /// Extra icon theme directory the item ships (`IconThemePath`).
    pub icon_theme_path: String,
    /// The item's own pixmap (straight RGBA), when it gives no icon name.
    pub icon_pixmap: Option<Pixmap>,
    pub tooltip: String,
    pub status: TrayStatus,
    /// The item has a menu the shell can ask for.
    pub has_menu: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Pixmap {
    pub width: u32,
    pub height: u32,
    /// `width * height * 4` bytes, straight (not premultiplied) RGBA.
    pub rgba: Vec<u8>,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum TrayStatus {
    Passive,
    #[default]
    Active,
    NeedsAttention,
}

/// One entry of a tray item's menu (com.canonical.dbusmenu).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MenuEntry {
    pub id: i32,
    /// The label without mnemonic underscores.
    pub label: String,
    pub enabled: bool,
    pub separator: bool,
    pub toggle: MenuToggle,
    pub icon_name: String,
    pub children: Vec<MenuEntry>,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum MenuToggle {
    #[default]
    None,
    Checkmark(bool),
    Radio(bool),
}

// --- media ------------------------------------------------------------------

/// An MPRIS media player.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MediaPlayer {
    /// The player's bus name.
    pub key: String,
    /// The player's name for people.
    pub identity: String,
    pub desktop_entry: Option<String>,
    pub title: String,
    pub artist: String,
    /// A local file path of the cover art, when the player gives one.
    pub art_path: Option<String>,
    pub playing: bool,
    pub can_play_pause: bool,
    pub can_next: bool,
    pub can_previous: bool,
}

// --- session and authentication -----------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SessionEvent {
    /// logind asks this session to lock (`loginctl lock-session`).
    Lock,
    /// logind asks this session to unlock.
    Unlock,
    /// The machine is about to sleep (`true`) or has woken up (`false`).
    PrepareForSleep(bool),
}

/// polkit asks the user to authenticate for an action.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AuthRequest {
    /// Identifies the request in [`Command::AuthRespond`] and
    /// [`Command::AuthCancel`].
    pub cookie: String,
    pub action_id: String,
    /// polkit's message for people ("Authentication is required to ...").
    pub message: String,
    pub icon_name: String,
    /// The users who may authenticate, the session's own user first when
    /// it is among them.
    pub users: Vec<String>,
}

/// How an authentication attempt went.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum AuthProgress {
    /// The helper asks for input; `echo` is false for passwords.
    Prompt { text: String, echo: bool },
    /// A message from PAM to show ("Place your finger on the reader").
    Info(String),
    /// The attempt failed; the request stays open for another attempt.
    Failed(String),
    /// Authenticated, or the request went away: close the dialog.
    Done { authorized: bool },
}

// --- connections: network secrets, sign-in, profiles, pairing, sharing ----------

/// What NetworkManager asks a secret for.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SecretKind {
    /// The passphrase of a Wi-Fi network (WPA, WPA3, WEP).
    Wifi,
    /// Signing in to a Wi-Fi network with 802.1X (enterprise).
    WifiEnterprise,
    /// Signing in to a wired network with 802.1X.
    Wired,
    /// A VPN: password, one-time code, key passphrase.
    Vpn,
    /// Anything else (a WireGuard key, a mobile broadband PIN).
    Other,
}

/// One field of a secret request.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SecretField {
    /// Names the field in [`Command::SecretRespond`]; opaque to the shell.
    pub key: String,
    /// What to call it ("Password", "User name", "Verification code").
    pub label: String,
    /// What is typed is hidden.
    pub secret: bool,
    /// Text already known (a user name; never a secret).
    pub value: String,
    /// It may be left empty.
    pub optional: bool,
}

/// NetworkManager (through the session's secret agent) needs something
/// from the person to connect.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SecretRequest {
    /// Names the request in [`Command::SecretRespond`] and
    /// [`Command::SecretCancel`].
    pub id: u64,
    pub kind: SecretKind,
    /// The connection's name for people (the network's or VPN's name).
    pub connection: String,
    /// The kind of VPN for people ("OpenVPN"), empty for other kinds.
    pub vpn_type: String,
    /// What the server or the VPN said ("Enter the code from your token"),
    /// cleaned; may be empty.
    pub message: String,
    pub fields: Vec<SecretField>,
    /// Whether the answer can be kept by NetworkManager for next time, and
    /// whether it is now (`Some(true)`: it is saved). `None`: no choice
    /// (a one-time code, or a sign-in that is done again each time).
    pub remember: Option<bool>,
    /// The last answer was not accepted: ask again.
    pub retry: bool,
}

/// How an answer to a secret request is coming along. Requests that are
/// answered at once (most) only get [`SecretProgress::Done`]; a VPN that
/// signs in first (OpenConnect) reports `Working` and may fail and ask
/// again.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum SecretProgress {
    /// Signing in with what was typed ("Signing in…").
    Working(String),
    /// The sign-in failed; the request stays open for another try.
    Failed(String),
    /// Answered, cancelled or withdrawn by NetworkManager: close the prompt.
    Done,
}

/// The way an enterprise network signs people in (802.1X EAP).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EapMethod {
    /// Protected EAP (most offices, Windows' default).
    Peap,
    /// Tunnelled TLS.
    Ttls,
}

/// The inner sign-in inside PEAP or TTLS.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Phase2 {
    Mschapv2,
    Pap,
    Gtc,
}

/// How the network's server certificate is checked.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CaChoice {
    /// Against the certificate authorities the system trusts.
    System,
    /// Not at all: anybody who runs a network of that name can read the
    /// password. Offered with a warning.
    DoNotValidate,
}

/// What the person typed into the shell's sign-in for an enterprise Wi-Fi
/// network. User certificates (EAP-TLS) and certificate files are set up
/// in Settings.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EnterpriseLogin {
    pub method: EapMethod,
    pub phase2: Phase2,
    pub identity: String,
    pub password: Secret,
    /// The outer identity sent before the tunnel is up; empty for none.
    pub anonymous_identity: String,
    /// The server certificate must be for this domain (or a subdomain);
    /// empty for any.
    pub domain: String,
    pub ca: CaChoice,
    /// NetworkManager keeps the password; otherwise it is asked every time.
    pub remember: bool,
}

/// A connection profile for NetworkManager built by Settings and checked
/// by [`crate::profile::parse`]: settings, each a list of keys and values.
#[derive(Clone, Debug, PartialEq)]
pub struct Profile {
    pub settings: Vec<(String, Vec<(String, ProfileValue)>)>,
}

/// One value of a [`Profile`], by the type NetworkManager expects.
#[derive(Clone, Debug, PartialEq)]
pub enum ProfileValue {
    Text(String),
    Secret(Secret),
    U32(u32),
    Bool(bool),
    List(Vec<String>),
    /// Bytes: an SSID, or a certificate read from a file.
    Bytes(Vec<u8>),
    /// A dictionary of text (a VPN's `data`).
    Map(Vec<(String, String)>),
    /// A dictionary of secrets (a VPN's `secrets`).
    SecretMap(Vec<(String, Secret)>),
    /// The value the saved profile has (a certificate the person keeps
    /// while changing other settings): only for a change of a profile.
    Keep,
}

/// What Bluetooth pairing asks the person.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PairingKind {
    /// Type the PIN the device shows or its manual names (older devices).
    EnterPin,
    /// Type the six-digit passkey the device shows.
    EnterPasskey,
    /// Type this PIN on the device.
    ShowPin(String),
    /// Type this passkey on the device; `entered` digits are typed so far.
    ShowPasskey { passkey: u32, entered: u16 },
    /// Does the device show this number too?
    Confirm(u32),
    /// The device asks to pair without a code.
    Authorize,
    /// A paired device that is not trusted asks to use a service (its
    /// name for people).
    Service(String),
}

/// BlueZ asks the session's pairing agent.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PairingRequest {
    /// Names the request in [`Command::PairingRespond`].
    pub id: u64,
    pub address: String,
    pub name: String,
    pub icon: String,
    pub kind: PairingKind,
    /// The person asked to connect to this device in the last minute (from
    /// quick settings or Settings); otherwise the device started it.
    pub solicited: bool,
}

// --- the two directions --------------------------------------------------------

/// Which services [`Command::Refresh`] re-reads.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Service {
    Network,
    Bluetooth,
    Audio,
    Power,
    Brightness,
    Tray,
    Media,
}

/// From the services to the shell.
#[derive(Clone, Debug, PartialEq)]
pub enum Event {
    Network(NetworkState),
    Bluetooth(BluetoothState),
    Audio(AudioState),
    Power(PowerState),
    /// `None`: there is no backlight to control.
    Brightness(Option<Brightness>),
    /// A notification arrived or replaced an earlier one.
    Notify(Notification),
    /// A notification was closed by its application or expired at the
    /// service; the shell removes its toast (and its entry, if the
    /// application withdrew it).
    NotificationClosed { id: u32, withdrawn: bool },
    /// All tray items, in the order they registered.
    Tray(Vec<TrayItem>),
    /// The menu asked for with [`Command::TrayMenu`].
    TrayMenu { key: String, entries: Vec<MenuEntry> },
    /// All media players, the most recently active first.
    Media(Vec<MediaPlayer>),
    Session(SessionEvent),
    AuthRequest(AuthRequest),
    AuthProgress { cookie: String, progress: AuthProgress },
    /// NetworkManager needs a secret; answer with [`Command::SecretRespond`]
    /// or [`Command::SecretCancel`]. Requests come one at a time.
    SecretRequest(SecretRequest),
    SecretProgress { id: u64, progress: SecretProgress },
    /// A profile asked for with [`Command::ProfileSave`] was saved (its
    /// UUID) or refused (why, for people).
    ProfileSaved { request: u32, result: Result<String, String> },
    /// BlueZ asks the pairing agent; answer with
    /// [`Command::PairingRespond`]. One at a time.
    PairingRequest(PairingRequest),
    /// The pairing request ended (answered, cancelled by the device or
    /// BlueZ, or timed out): close what shows it.
    PairingClosed { id: u64 },
    /// The screen-sharing portal asks which monitor to share; `outputs`
    /// are the names it can share. Answer with
    /// [`Command::ChooseOutputAnswer`].
    ChooseOutput { id: u64, outputs: Vec<String> },
    /// The program that asked went away or gave up.
    ChooseOutputClosed { id: u64 },
}

/// From the shell to the services.
#[derive(Clone, Debug, PartialEq)]
pub enum Command {
    /// Re-read a service and send its state again.
    Refresh(Service),

    WifiSetEnabled(bool),
    WifiScan,
    /// Connect to a visible network; `passphrase` is needed for a secured
    /// network NetworkManager has no profile for.
    WifiConnect { ssid: String, passphrase: Option<Secret> },
    WifiDisconnect,
    /// Forget the saved profile of a network.
    WifiForget { ssid: String },
    AirplaneMode(bool),

    BluetoothSetEnabled(bool),
    BluetoothDiscover(bool),
    /// Pair if needed, then connect.
    BluetoothConnect { address: String },
    BluetoothDisconnect { address: String },
    BluetoothForget { address: String },

    /// Volume of the default output, 0.0 to 1.5.
    SetVolume(f32),
    SetMuted(bool),
    /// Volume of the default input.
    SetInputVolume(f32),
    SetInputMuted(bool),
    SetDefaultOutput { id: u32 },
    SetDefaultInput { id: u32 },

    /// 0.0 to 1.0.
    SetBrightness(f32),
    SetPowerProfile(PowerProfile),
    Power(PowerAction),

    /// The user chose an action of a notification (`default` for its body).
    NotificationAction { id: u32, action: String },
    /// The user dismissed a notification.
    NotificationDismiss { id: u32 },
    /// While set, the service still records notifications but tells the
    /// shell nothing except critical ones... the shell decides what to show;
    /// the service reports the flag to applications (`Inhibited`).
    SetDoNotDisturb(bool),

    /// Primary click on a tray item at global logical coordinates.
    TrayActivate { key: String, x: i32, y: i32 },
    /// Middle click.
    TraySecondaryActivate { key: String, x: i32, y: i32 },
    /// Scroll over a tray item; `delta` in wheel steps.
    TrayScroll { key: String, delta: i32, horizontal: bool },
    /// Ask for the item's menu; answered with [`Event::TrayMenu`].
    TrayMenu { key: String },
    /// The user chose a menu entry.
    TrayMenuActivate { key: String, id: i32 },

    MediaPlayPause { key: String },
    MediaNext { key: String },
    MediaPrevious { key: String },

    /// Answer the current prompt of an authentication request.
    AuthRespond { cookie: String, response: Secret },
    AuthCancel { cookie: String },
    /// Authenticate as another of the request's `users`: the attempt starts
    /// over for that user and a new [`AuthProgress::Prompt`] follows. A
    /// user that is not among the request's `users` is ignored.
    AuthChooseUser { cookie: String, user: String },

    /// Connect to an enterprise (802.1X) Wi-Fi network for the first time:
    /// a profile is made with this sign-in and activated.
    WifiConnectEnterprise { ssid: String, login: Box<EnterpriseLogin> },
    /// Start a VPN or WireGuard profile by its UUID.
    VpnConnect { uuid: String },
    VpnDisconnect { uuid: String },
    /// Save a profile from Settings: a new one (`uuid: None`) or a change
    /// of one NetworkManager has. Answered with [`Event::ProfileSaved`].
    ProfileSave { request: u32, uuid: Option<String>, profile: Box<Profile> },

    /// Answer a secret request; `values` by field key. Keys the request did
    /// not offer are ignored. `remember`: keep the answer for next time,
    /// where the request offered the choice.
    SecretRespond { id: u64, values: Vec<(String, Secret)>, remember: bool },
    SecretCancel { id: u64 },

    /// Answer a pairing request: `accept`, with the PIN or passkey typed
    /// when the request asked for one.
    PairingRespond { id: u64, accept: bool, code: Option<Secret> },

    /// Answer the portal's question: the output to share, or `None`.
    ChooseOutputAnswer { id: u64, output: Option<String> },
}
