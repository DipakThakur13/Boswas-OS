//! The secret agent for NetworkManager against a stand-in NetworkManager:
//! registration, each kind of secret, cancelling, waiting requests, wrong
//! callers, OpenConnect's sign-in and where secrets are kept.

use std::{collections::HashMap, sync::mpsc};

use boswas_services::{Command, Event, Secret, SecretKind, SecretProgress, SecretRequest};
use zbus::zvariant::{OwnedValue, Value};

use crate::{mocks::*, support::*};

const AGENT_PATH: &str = "/org/freedesktop/NetworkManager/SecretAgent";
const AGENT: &str = "org.freedesktop.NetworkManager.SecretAgent";
const PROFILE: &str = "/org/freedesktop/NetworkManager/Settings/9";
const ASK: u32 = 0x1;
const ASK_NEW: u32 = 0x3;

fn config() -> boswas_services::Config {
    only(|config| config.secret_agent = true)
}

fn request(event: &Event) -> Option<SecretRequest> {
    match event {
        Event::SecretRequest(request) => Some(request.clone()),
        _ => None,
    }
}

fn progress(event: &Event, wanted: u64) -> Option<SecretProgress> {
    match event {
        Event::SecretProgress { id, progress } if *id == wanted => Some(progress.clone()),
        _ => None,
    }
}

/// The agent's bus name, once it registered.
fn registered(nm: &Nm) -> String {
    let call = nm.peer.wait_call("RegisterWithCapabilities");
    let (identifier, capabilities): (String, u32) = call.args();
    assert_eq!((identifier.as_str(), capabilities), ("org.boswas.shell", 1), "VPN hints are understood");
    call.sender
}

fn settings(entries: Vec<(&str, Vec<(&str, Value<'_>)>)>) -> Settings {
    entries
        .into_iter()
        .map(|(name, keys)| (name.to_owned(), keys.into_iter().map(|(key, value)| (key.to_owned(), OwnedValue::try_from(value).unwrap())).collect()))
        .collect()
}

/// NetworkManager asks for secrets from another thread: the call waits for
/// the person.
fn get_secrets(caller: &Peer, agent: &str, connection: Settings, setting: &str, hints: &[&str], flags: u32) -> mpsc::Receiver<Result<Settings, String>> {
    let (send, receive) = mpsc::channel();
    let (conn, agent, setting) = (caller.conn.clone(), agent.to_owned(), setting.to_owned());
    let hints: Vec<String> = hints.iter().map(|hint| (*hint).to_owned()).collect();
    std::thread::spawn(move || {
        let body = (connection, path(PROFILE), setting, hints, flags);
        let result = match conn.call_method(Some(agent.as_str()), AGENT_PATH, Some(AGENT), "GetSecrets", &body) {
            Ok(reply) => reply.body().deserialize::<Settings>().map_err(|error| error.to_string()),
            Err(zbus::Error::MethodError(name, _, _)) => Err(name.to_string()),
            Err(other) => Err(other.to_string()),
        };
        let _ = send.send(result);
    });
    receive
}

fn answered(receiver: &mpsc::Receiver<Result<Settings, String>>) -> Result<Settings, String> {
    receiver.recv_timeout(TIMEOUT).expect("the agent answered NetworkManager")
}

fn text(settings: &Settings, setting: &str, key: &str) -> String {
    String::try_from(settings[setting][key].try_clone().unwrap()).unwrap()
}

fn vpn_secrets(settings: &Settings) -> HashMap<String, String> {
    HashMap::try_from(settings["vpn"]["secrets"].try_clone().unwrap()).unwrap()
}

fn wifi() -> Settings {
    settings(vec![
        ("connection", vec![("id", Value::from("Home")), ("type", Value::from("802-11-wireless"))]),
        ("802-11-wireless-security", vec![("key-mgmt", Value::from("wpa-psk"))]),
    ])
}

#[test]
fn the_agent_registers_answers_wifi_and_802_1x_and_goes_away() {
    let harness = Harness::new();
    let nm = Nm::start(&harness.system);
    let services = harness.start(config());
    let agent = registered(&nm);

    // A Wi-Fi passphrase that was wrong: asked again.
    let before = harness.events.len();
    let pending = get_secrets(&nm.peer, &agent, wifi(), "802-11-wireless-security", &[], ASK_NEW);
    let shown = harness.events.after(before, "the Wi-Fi question", request);
    assert_eq!((shown.kind, shown.connection.as_str(), shown.retry, shown.remember), (SecretKind::Wifi, "Home", true, Some(true)));
    assert_eq!(shown.fields.len(), 1);
    assert!(shown.fields[0].secret);
    // An empty answer is not passed on.
    services.send(Command::SecretRespond { id: shown.id, values: vec![(shown.fields[0].key.clone(), Secret::new(String::new()))], remember: true });
    assert_eq!(harness.events.after(before, "told to fill in", |event| progress(event, shown.id)), SecretProgress::Failed("Fill in every field.".into()));
    services.send(Command::SecretRespond { id: shown.id, values: vec![(shown.fields[0].key.clone(), Secret::new("correct horse".into()))], remember: true });
    let secrets = answered(&pending).unwrap();
    assert_eq!(text(&secrets, "802-11-wireless-security", "psk"), "correct horse");
    harness.events.after(before, "the prompt closed", |event| (progress(event, shown.id) == Some(SecretProgress::Done)).then_some(()));

    // 802.1X: the user name (shown, editable) and the password.
    let peap = settings(vec![
        ("connection", vec![("id", Value::from("Office")), ("type", Value::from("802-3-ethernet"))]),
        ("802-1x", vec![("eap", Value::from(vec!["peap"])), ("identity", Value::from("asha")), ("password-flags", Value::from(2u32))]),
    ]);
    let before = harness.events.len();
    let pending = get_secrets(&nm.peer, &agent, peap, "802-1x", &[], ASK);
    let shown = harness.events.after(before, "the sign-in", request);
    assert_eq!(shown.kind, SecretKind::Wired);
    let keys: Vec<&str> = shown.fields.iter().map(|field| field.key.as_str()).collect();
    assert_eq!(keys, ["identity", "password"]);
    assert_eq!(shown.fields[0].value, "asha");
    assert_eq!(shown.remember, Some(false), "the profile asks every time");
    services.send(Command::SecretRespond {
        id: shown.id,
        values: vec![("identity".into(), Secret::new("asha.k".into())), ("password".into(), Secret::new("pw".into())), ("ignored".into(), Secret::new("x".into()))],
        remember: false,
    });
    let secrets = answered(&pending).unwrap();
    assert_eq!((text(&secrets, "802-1x", "identity").as_str(), text(&secrets, "802-1x", "password").as_str()), ("asha.k", "pw"));
    assert!(!secrets["802-1x"].contains_key("ignored"));

    // Without permission to ask the person there is nothing to give.
    assert_eq!(answered(&get_secrets(&nm.peer, &agent, wifi(), "802-11-wireless-security", &[], 0)), Err("org.freedesktop.NetworkManager.SecretAgent.NoSecrets".into()));
    // Only NetworkManager may ask.
    let impostor = Peer::start(&harness.system, &[]);
    let shown_before = harness.events.count(|event| matches!(event, Event::SecretRequest(_)));
    assert_eq!(
        answered(&get_secrets(&impostor, &agent, wifi(), "802-11-wireless-security", &[], ASK)),
        Err("org.freedesktop.NetworkManager.SecretAgent.PermissionDenied".into())
    );
    assert_eq!(harness.events.count(|event| matches!(event, Event::SecretRequest(_))), shown_before);

    // NetworkManager restarts: the agent registers with the new one.
    nm.peer.release(NM);
    nm.peer.claim(NM);
    nm.peer.wait_call_n("RegisterWithCapabilities", 2);

    drop(services);
    nm.peer.wait_call("Unregister");
}

#[test]
fn requests_are_cancelled_queued_and_refused_cleanly() {
    let harness = Harness::new();
    let nm = Nm::start(&harness.system);
    let services = harness.start(config());
    let agent = registered(&nm);

    // The person cancels.
    let before = harness.events.len();
    let pending = get_secrets(&nm.peer, &agent, wifi(), "802-11-wireless-security", &[], ASK);
    let shown = harness.events.after(before, "the question", request);
    services.send(Command::SecretCancel { id: shown.id });
    assert_eq!(answered(&pending), Err("org.freedesktop.NetworkManager.SecretAgent.UserCanceled".into()));
    harness.events.after(before, "closed", |event| (progress(event, shown.id) == Some(SecretProgress::Done)).then_some(()));

    // A second request waits while one is shown, and comes when it is done.
    let before = harness.events.len();
    let first = get_secrets(&nm.peer, &agent, wifi(), "802-11-wireless-security", &[], ASK);
    let first_shown = harness.events.after(before, "the first", request);
    let vpn = settings(vec![
        ("connection", vec![("id", Value::from("Work VPN")), ("type", Value::from("vpn"))]),
        ("vpn", vec![("service-type", Value::from("org.freedesktop.NetworkManager.openvpn")), ("data", Value::from(HashMap::from([("connection-type".to_owned(), "password".to_owned())])))]),
    ]);
    let second = get_secrets(&nm.peer, &agent, vpn, "vpn", &[], ASK);
    // NetworkManager withdraws the first.
    let cancel = nm.peer.conn.call_method(Some(agent.as_str()), AGENT_PATH, Some(AGENT), "CancelGetSecrets", &(path(PROFILE), "802-11-wireless-security"));
    assert!(cancel.is_ok());
    assert_eq!(answered(&first), Err("org.freedesktop.NetworkManager.SecretAgent.AgentCanceled".into()));
    let second_shown = harness.events.after(before, "the second", |event| request(event).filter(|shown| shown.id != first_shown.id));
    assert_eq!((second_shown.kind, second_shown.vpn_type.as_str(), second_shown.connection.as_str()), (SecretKind::Vpn, "OpenVPN", "Work VPN"));
    // An answer to the one that was withdrawn goes nowhere.
    services.send(Command::SecretRespond { id: first_shown.id, values: vec![("psk".into(), Secret::new("late".into()))], remember: true });
    services.send(Command::SecretRespond { id: second_shown.id, values: vec![("password".into(), Secret::new("vpn-pw".into()))], remember: true });
    assert_eq!(vpn_secrets(&answered(&second).unwrap())["password"], "vpn-pw");

    // A one-time code during the connection, with the server's words.
    let vpn = settings(vec![
        ("connection", vec![("id", Value::from("Work VPN")), ("type", Value::from("vpn"))]),
        ("vpn", vec![("service-type", Value::from("org.freedesktop.NetworkManager.openvpn"))]),
    ]);
    let before = harness.events.len();
    let pending = get_secrets(&nm.peer, &agent, vpn, "vpn", &["x-dynamic-challenge:challenge-response", "x-vpn-message:Enter the code from your phone"], ASK_NEW);
    let shown = harness.events.after(before, "the code", request);
    assert_eq!(shown.message, "Enter the code from your phone");
    assert_eq!(shown.fields[0].key, "challenge-response");
    assert_eq!(shown.remember, None);
    services.send(Command::SecretRespond { id: shown.id, values: vec![("challenge-response".into(), Secret::new("123456".into()))], remember: true });
    assert_eq!(vpn_secrets(&answered(&pending).unwrap())["challenge-response"], "123456");

    // The agent stops while a request is open: NetworkManager is answered.
    let before = harness.events.len();
    let pending = get_secrets(&nm.peer, &agent, wifi(), "802-11-wireless-security", &[], ASK);
    harness.events.after(before, "one more", request);
    drop(services);
    assert!(answered(&pending).is_err());
}

#[test]
fn openconnect_signs_in_with_the_password_on_standard_input() {
    let harness = Harness::new();
    let nm = Nm::start(&harness.system);
    // A stand-in openconnect: it checks how it is called and what it reads.
    // Like openconnect 9.12 (main.c, validate_peer_cert): a server whose
    // certificate fails the check is accepted when the next line of
    // standard input is "yes", unless --non-inter was given.
    let log = harness.path("openconnect.args");
    let codes = harness.path("openconnect.code");
    let script = format!(
        r#"printf '%s\n' "$@" > {log}
read -r password
case "$password" in
  untrusted)
    echo "Certificate from VPN server \"vpn.example.com\" failed verification." >&2
    case " $* " in *" --non-inter "*) exit 1 ;; esac
    read -r answer || answer=""
    [ "$answer" = yes ] || exit 1
    password=right ;;
esac
read -r code || code=""
printf '%s' "$code" > {codes}
case "$password" in
  right) ;;
  *) echo "Login failed." >&2; exit 1 ;;
esac
echo "COOKIE='webvpn=c00kie'"
echo "HOST='198.51.100.7'"
echo "CONNECT_URL='https://vpn.example.com/'"
echo "FINGERPRINT='pin-sha256:abc='"
echo "RESOLVE='vpn.example.com:198.51.100.7'""#,
        log = log.display(),
        codes = codes.display()
    );
    let program = harness.script("openconnect", &script);
    let mut env = harness.env();
    env.openconnect = program;
    let services = boswas_services::Services::start_with(config(), env, harness.events.sink());
    let agent = registered(&nm);

    let vpn = settings(vec![
        ("connection", vec![("id", Value::from("Campus")), ("type", Value::from("vpn"))]),
        (
            "vpn",
            vec![
                ("service-type", Value::from("org.freedesktop.NetworkManager.openconnect")),
                ("user-name", Value::from("asha")),
                ("data", Value::from(HashMap::from([("gateway".to_owned(), "vpn.example.com".to_owned()), ("protocol".to_owned(), "anyconnect".to_owned())]))),
            ],
        ),
    ]);
    let before = harness.events.len();
    let pending = get_secrets(&nm.peer, &agent, vpn, "vpn", &[], ASK);
    let shown = harness.events.after(before, "the sign-in", request);
    assert_eq!(shown.vpn_type, "OpenConnect");
    assert_eq!(shown.fields[0].value, "asha");
    let answer = |password: &str, code: &str| Command::SecretRespond {
        id: shown.id,
        values: vec![("username".into(), Secret::new("asha".into())), ("password".into(), Secret::new(password.into())), ("code".into(), Secret::new(code.into()))],
        remember: false,
    };
    let failure = |from: usize| {
        harness.events.after(from, "the failure", |event| match progress(event, shown.id) {
            Some(SecretProgress::Failed(text)) => Some(text),
            _ => None,
        })
    };
    // A wrong password: the prompt says why and stays open.
    services.send(answer("wrong", "987654"));
    assert_eq!(harness.events.after(before, "working", |event| progress(event, shown.id)), SecretProgress::Working("Signing in…".into()));
    assert!(failure(before).contains("Login failed."));
    // A server whose certificate fails the check is not accepted by a
    // second code that reads "yes".
    let untrusted = harness.events.len();
    services.send(answer("untrusted", "yes"));
    failure(untrusted);
    services.send(answer("right", "987654"));
    let secrets = vpn_secrets(&answered(&pending).unwrap());
    assert_eq!(secrets["cookie"], "webvpn=c00kie");
    assert_eq!(secrets["gateway"], "https://vpn.example.com/");
    assert_eq!(secrets["gwcert"], "pin-sha256:abc=");
    assert_eq!(secrets["resolve"], "vpn.example.com:198.51.100.7");
    assert!(!secrets.contains_key("password"), "the password is not given to NetworkManager");
    let args = std::fs::read_to_string(&log).unwrap();
    assert_eq!(args.lines().collect::<Vec<_>>(), ["--authenticate", "--non-inter", "--passwd-on-stdin", "--protocol=anyconnect", "--user=asha", "--", "vpn.example.com"]);
    assert!(!args.contains("right"), "the password is never an argument");
    assert_eq!(std::fs::read_to_string(&codes).unwrap(), "987654", "the second code still arrives on standard input");
}

#[test]
fn remembering_moves_the_secret_into_networkmanagers_storage_once_connected() {
    let harness = Harness::new();
    let nm = Nm::start(&harness.system);
    nm.peer.on(NM_CONNECTION, "GetSecrets", |_, call| {
        let secrets: Settings = settings(vec![("802-1x", vec![("private-key-password", Value::from("kept"))])]);
        call.reply(&(secrets,))
    });
    let services = harness.start(config());
    let agent = registered(&nm);
    // The profile NetworkManager has, asking every time.
    let profile_settings = settings(vec![
        ("connection", vec![("id", Value::from("Office")), ("type", Value::from("802-11-wireless")), ("uuid", Value::from("6c1f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f70"))]),
        ("802-1x", vec![("eap", Value::from(vec!["peap"])), ("identity", Value::from("asha")), ("password-flags", Value::from(2u32))]),
    ]);
    nm.peer.on(NM_CONNECTION, "GetSettings", {
        let profile_settings: Settings = profile_settings.iter().map(|(k, v)| (k.clone(), v.iter().map(|(a, b)| (a.clone(), b.try_clone().unwrap())).collect())).collect();
        move |_, call| call.reply(&(&profile_settings,))
    });
    let before = harness.events.len();
    let pending = get_secrets(&nm.peer, &agent, profile_settings, "802-1x", &[], ASK);
    let shown = harness.events.after(before, "the sign-in", request);
    assert_eq!(shown.remember, Some(false));
    services.send(Command::SecretRespond {
        id: shown.id,
        values: vec![("identity".into(), Secret::new("asha".into())), ("password".into(), Secret::new("pw".into()))],
        remember: true,
    });
    answered(&pending).unwrap();
    // Not while the connection comes up; once it is up.
    nm.set_active(&[("/org/freedesktop/NetworkManager/ActiveConnection/4", PROFILE, "6c1f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f70", false, 1)]);
    std::thread::sleep(std::time::Duration::from_millis(700));
    assert!(nm.peer.calls("Update").is_empty(), "the profile is not changed during the activation");
    nm.set_active(&[("/org/freedesktop/NetworkManager/ActiveConnection/4", PROFILE, "6c1f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f70", false, 2)]);
    let update = nm.peer.wait_call("Update");
    assert_eq!(update.path, PROFILE);
    let (saved,): (Settings,) = update.args();
    assert_eq!(u32::try_from(saved["802-1x"]["password-flags"].try_clone().unwrap()).unwrap(), 0, "kept by NetworkManager");
    assert_eq!(text(&saved, "802-1x", "password"), "pw");
    assert_eq!(text(&saved, "802-1x", "private-key-password"), "kept", "the setting's other secrets are not lost");
    drop(services);
}
