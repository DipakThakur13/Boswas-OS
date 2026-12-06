//! Connections that work in an office: signing in to an enterprise Wi-Fi
//! network, VPN profiles in the state and started from it, profiles from
//! Settings, and the screen-sharing chooser's question.

use boswas_services::{CaChoice, Command, EapMethod, EnterpriseLogin, Event, NetworkState, Phase2, Secret, Service};
use serde_json::json;
use zbus::zvariant::OwnedObjectPath;

use crate::{mocks::*, support::*};

fn network(event: &Event) -> Option<&NetworkState> {
    match event {
        Event::Network(state) => Some(state),
        _ => None,
    }
}

fn text(settings: &Settings, section: &str, key: &str) -> Option<String> {
    settings.get(section)?.get(key).and_then(|value| <&str>::try_from(&**value).ok()).map(str::to_owned)
}

fn login(remember: bool) -> Box<EnterpriseLogin> {
    Box::new(EnterpriseLogin {
        method: EapMethod::Peap,
        phase2: Phase2::Mschapv2,
        identity: "asha@example.com".into(),
        password: Secret::new("s3cret".into()),
        anonymous_identity: String::new(),
        domain: "radius.example.com".into(),
        ca: CaChoice::System,
        remember,
    })
}

#[test]
fn an_enterprise_network_is_joined_with_the_sign_in_typed_in_the_shell() {
    let harness = Harness::new();
    let nm = Nm::start(&harness.system);
    nm.add_access_point(1, b"Office", 80, ENTERPRISE);
    nm.add_access_point(2, b"Home", 60, WPA2);
    let services = harness.start(status_config());
    let state = harness.events.latest("the networks", network, |state| state.access_points.len() == 2);
    let office = state.access_points.iter().find(|ap| ap.ssid == "Office").unwrap();
    assert!(office.enterprise && office.secured && !office.known);
    assert!(!state.access_points.iter().find(|ap| ap.ssid == "Home").unwrap().enterprise);

    // A passphrase alone cannot join it; the error says what is needed.
    services.send(Command::WifiConnect { ssid: "Office".into(), passphrase: Some(Secret::new("x".into())) });
    let error = harness.events.latest("the refusal", network, |state| state.error.is_some()).error.unwrap();
    assert!(error.contains("user name"), "{error}");

    services.send(Command::WifiConnectEnterprise { ssid: "Office".into(), login: login(false) });
    let call = nm.peer.wait_call("AddAndActivateConnection");
    let (settings, device, _ap): (Settings, OwnedObjectPath, OwnedObjectPath) = call.args();
    assert_eq!(device.as_str(), WIFI);
    assert_eq!(text(&settings, "802-11-wireless-security", "key-mgmt").as_deref(), Some("wpa-eap"));
    assert_eq!(text(&settings, "802-1x", "identity").as_deref(), Some("asha@example.com"));
    assert_eq!(text(&settings, "802-1x", "password").as_deref(), Some("s3cret"));
    assert_eq!(u32::try_from(settings["802-1x"]["password-flags"].try_clone().unwrap()).unwrap(), 2, "asked every time");
    assert_eq!(text(&settings, "802-1x", "domain-suffix-match").as_deref(), Some("radius.example.com"));
    assert!(bool::try_from(settings["802-1x"]["system-ca-certs"].try_clone().unwrap()).unwrap());
    harness.events.latest("connecting", network, |state| state.access_points.iter().any(|ap| ap.ssid == "Office" && ap.connecting));

    // A sign-in that cannot work is refused before NetworkManager sees it,
    // and so is one for a network that is not enterprise.
    let mut empty = login(true);
    empty.identity = String::new();
    services.send(Command::WifiConnectEnterprise { ssid: "Office".into(), login: empty });
    harness.events.latest("an empty user name refused", network, |state| state.error.as_deref() == Some("Type your user name."));
    services.send(Command::WifiConnectEnterprise { ssid: "Home".into(), login: login(true) });
    harness.events.latest("not an enterprise network", network, |state| state.error.as_deref().is_some_and(|e| e.contains("does not sign in")));
    assert_eq!(nm.peer.calls("AddAndActivateConnection").len(), 1);
}

#[test]
fn vpn_profiles_show_with_their_state_and_start_by_uuid() {
    const WORK: &str = "6c1f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f70";
    const HOME: &str = "7d2f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f71";
    let harness = Harness::new();
    let nm = Nm::start(&harness.system);
    let work = nm.add_vpn("Work", WORK, "org.freedesktop.NetworkManager.openconnect");
    nm.add_vpn("home wg", HOME, "");
    nm.add_vpn("No uuid", "not-a-uuid", "org.freedesktop.NetworkManager.openvpn");
    let services = harness.start(status_config());
    let state = harness.events.latest("the VPNs", network, |state| state.vpns.len() == 2);
    let names: Vec<(&str, &str)> = state.vpns.iter().map(|vpn| (vpn.name.as_str(), vpn.kind.as_str())).collect();
    assert_eq!(names, [("home wg", "WireGuard"), ("Work", "OpenConnect")]);
    assert!(!state.vpn && state.vpns.iter().all(|vpn| !vpn.active && !vpn.connecting));

    services.send(Command::VpnConnect { uuid: WORK.into() });
    let call = nm.peer.wait_call("ActivateConnection");
    let (profile, device, specific): (OwnedObjectPath, OwnedObjectPath, OwnedObjectPath) = call.args();
    assert_eq!((profile.as_str(), device.as_str(), specific.as_str()), (work.as_str(), "/", "/"));
    nm.set_active(&[("/org/freedesktop/NetworkManager/ActiveConnection/7", &work, WORK, true, 1)]);
    harness.events.latest("connecting", network, |state| state.vpns.iter().any(|vpn| vpn.uuid == WORK && vpn.connecting));
    nm.set_active(&[("/org/freedesktop/NetworkManager/ActiveConnection/7", &work, WORK, true, 2)]);
    let state = harness.events.latest("connected", network, |state| state.vpn);
    assert!(state.vpns.iter().any(|vpn| vpn.uuid == WORK && vpn.active));

    services.send(Command::VpnDisconnect { uuid: WORK.into() });
    let call = nm.peer.wait_call("DeactivateConnection");
    assert_eq!(call.args::<(OwnedObjectPath,)>().0.as_str(), "/org/freedesktop/NetworkManager/ActiveConnection/7");
    // UUIDs that are no VPN of NetworkManager's are not acted on.
    services.send(Command::VpnConnect { uuid: "../../x".into() });
    services.send(Command::VpnDisconnect { uuid: HOME.into() });
    let before = harness.events.len();
    services.send(Command::Refresh(Service::Network));
    harness.events.after(before, "the state again", |event| network(event).cloned());
    assert_eq!(nm.peer.calls("ActivateConnection").len(), 1);
    assert_eq!(nm.peer.calls("DeactivateConnection").len(), 1);
}

fn saved(event: &Event, wanted: u32) -> Option<Result<String, String>> {
    match event {
        Event::ProfileSaved { request, result } if *request == wanted => Some(result.clone()),
        _ => None,
    }
}

#[test]
fn profiles_from_settings_are_added_and_changed() {
    let harness = Harness::new();
    let nm = Nm::start(&harness.system);
    let services = harness.start(status_config());
    harness.events.latest("NetworkManager", network, |state| state.available);

    let wired = json!({
        "connection": {"id": "Office wired", "type": "802-3-ethernet"},
        "802-3-ethernet": {},
        "802-1x": {"eap": ["ttls"], "identity": "asha", "phase2-auth": "pap", "password-flags": 2, "system-ca-certs": true,
                   "domain-suffix-match": "radius.example.com"}
    });
    let profile = boswas_services::profile::parse(&wired).unwrap();
    services.send(Command::ProfileSave { request: 1, uuid: None, profile: Box::new(profile) });
    let uuid = harness.events.wait("saved", |events| events.iter().find_map(|event| saved(event, 1))).unwrap();
    let add = nm.peer.wait_call("AddConnection");
    let (settings,): (Settings,) = add.args();
    assert_eq!(text(&settings, "802-1x", "phase2-auth").as_deref(), Some("pap"));
    assert!(!settings["connection"].contains_key("permissions"), "the person may change system settings here");

    // A change keeps what it does not name (the UUID among it).
    let change = json!({
        "connection": {"id": "Office (wired)", "type": "802-3-ethernet"},
        "802-1x": {"eap": ["peap"], "identity": "asha", "phase2-auth": "mschapv2", "password": "pw", "password-flags": 0}
    });
    let profile = boswas_services::profile::parse(&change).unwrap();
    services.send(Command::ProfileSave { request: 2, uuid: Some(uuid.clone()), profile: Box::new(profile) });
    assert_eq!(harness.events.wait("changed", |events| events.iter().find_map(|event| saved(event, 2))), Ok(uuid.clone()));
    let update = nm.peer.wait_call("Update");
    let (settings,): (Settings,) = update.args();
    assert_eq!(text(&settings, "connection", "uuid").as_deref(), Some(uuid.as_str()));
    assert_eq!(text(&settings, "connection", "id").as_deref(), Some("Office (wired)"));
    assert_eq!(text(&settings, "802-1x", "password").as_deref(), Some("pw"));
    assert!(settings.contains_key("802-3-ethernet"));

    // A profile that does not exist, or a change of kind, is refused.
    let profile = boswas_services::profile::parse(&change).unwrap();
    services.send(Command::ProfileSave { request: 3, uuid: Some("00000000-0000-4000-8000-999999999999".into()), profile: Box::new(profile) });
    assert!(harness.events.wait("refused", |events| events.iter().find_map(|event| saved(event, 3))).is_err());
    let vpn = boswas_services::profile::parse(&json!({"connection": {"id": "V", "type": "vpn"}, "vpn": {"service-type": "org.freedesktop.NetworkManager.vpnc"}})).unwrap();
    services.send(Command::ProfileSave { request: 4, uuid: Some(uuid), profile: Box::new(vpn) });
    assert_eq!(harness.events.wait("refused", |events| events.iter().find_map(|event| saved(event, 4))), Err("A connection cannot change its kind.".into()));
}

#[test]
fn a_change_keeps_the_saved_certificate_and_trusts_public_authorities_only_with_a_domain() {
    const CERT_PEM: &str = "-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ2VydA==\n-----END CERTIFICATE-----\n";
    let harness = Harness::new();
    let nm = Nm::start(&harness.system);
    let services = harness.start(status_config());
    harness.events.latest("NetworkManager", network, |state| state.available);
    let dir = tempfile::tempdir().unwrap();
    let ca = dir.path().join("office-ca.pem");
    std::fs::write(&ca, CERT_PEM).unwrap();

    // Saved with the organisation's own authority and a domain.
    let first = json!({
        "connection": {"id": "Office", "type": "802-3-ethernet"},
        "802-3-ethernet": {},
        "802-1x": {"eap": ["peap"], "identity": "asha", "phase2-auth": "mschapv2", "password": "old", "password-flags": 0,
                   "system-ca-certs": false, "ca-cert": ca.to_str().unwrap(), "domain-suffix-match": "radius.example.com"}
    });
    services.send(Command::ProfileSave { request: 1, uuid: None, profile: Box::new(boswas_services::profile::parse(&first).unwrap()) });
    let uuid = harness.events.wait("saved", |events| events.iter().find_map(|event| saved(event, 1))).unwrap();
    nm.peer.wait_call("AddConnection");

    // A new password, the certificate kept: the Update carries the saved
    // certificate's bytes and the domain, not a profile that checks nothing.
    let change = json!({
        "connection": {"id": "Office", "type": "802-3-ethernet"},
        "802-1x": {"eap": ["peap"], "identity": "asha", "phase2-auth": "mschapv2", "password": "new", "password-flags": 0,
                   "system-ca-certs": false, "ca-cert": {"keep": true}, "domain-suffix-match": "radius.example.com"}
    });
    services.send(Command::ProfileSave { request: 2, uuid: Some(uuid.clone()), profile: Box::new(boswas_services::profile::parse(&change).unwrap()) });
    assert_eq!(harness.events.wait("changed", |events| events.iter().find_map(|event| saved(event, 2))), Ok(uuid.clone()));
    let (settings,): (Settings,) = nm.peer.wait_call("Update").args();
    assert_eq!(<Vec<u8>>::try_from(settings["802-1x"]["ca-cert"].try_clone().unwrap()).unwrap(), CERT_PEM.as_bytes());
    assert_eq!(text(&settings, "802-1x", "domain-suffix-match").as_deref(), Some("radius.example.com"));
    assert_eq!(text(&settings, "802-1x", "password").as_deref(), Some("new"));

    // Keeping what is not there, or in a new profile, saves nothing.
    let none = json!({
        "connection": {"id": "Office", "type": "802-3-ethernet"},
        "802-1x": {"eap": ["peap"], "identity": "asha", "phase2-auth": "mschapv2", "password-flags": 2, "system-ca-certs": false}
    });
    services.send(Command::ProfileSave { request: 3, uuid: Some(uuid.clone()), profile: Box::new(boswas_services::profile::parse(&none).unwrap()) });
    assert!(harness.events.wait("changed", |events| events.iter().find_map(|event| saved(event, 3))).is_ok());
    services.send(Command::ProfileSave { request: 4, uuid: Some(uuid.clone()), profile: Box::new(boswas_services::profile::parse(&change).unwrap()) });
    assert!(harness.events.wait("refused", |events| events.iter().find_map(|event| saved(event, 4))).is_err());
    services.send(Command::ProfileSave { request: 5, uuid: None, profile: Box::new(boswas_services::profile::parse(&change).unwrap()) });
    assert!(harness.events.wait("refused", |events| events.iter().find_map(|event| saved(event, 5))).is_err());
    assert_eq!(nm.peer.calls("Update").len(), 2);
    assert_eq!(nm.peer.calls("AddConnection").len(), 1);

    // Any public authority, without a domain: refused before it is sent,
    // from Settings and from the shell alike.
    let mut public = first.clone();
    public["802-1x"] = json!({"eap": ["peap"], "identity": "asha", "phase2-auth": "mschapv2", "password-flags": 2, "system-ca-certs": true});
    assert!(boswas_services::profile::parse(&public).is_err());
    public["802-1x"]["domain-suffix-match"] = json!("com");
    assert!(boswas_services::profile::parse(&public).is_err(), "a top-level domain matches everybody's certificate");
    nm.add_access_point(1, b"Corp", 80, ENTERPRISE);
    harness.events.latest("the network", network, |state| state.access_points.iter().any(|ap| ap.ssid == "Corp"));
    let mut bare = login(true);
    bare.domain = String::new();
    services.send(Command::WifiConnectEnterprise { ssid: "Corp".into(), login: bare });
    harness.events.latest("no domain refused", network, |state| state.error.as_deref().is_some_and(|e| e.contains("domain")));
    assert!(nm.peer.calls("AddAndActivateConnection").is_empty());
}

#[test]
fn the_screen_chooser_asks_the_shell_once_at_a_time() {
    let harness = Harness::new();
    let services = harness.start(only(|config| config.screen_chooser = true));
    let client = harness.session.connect();
    wait_for_name(&client, boswas_services::chooser::NAME);
    let address = harness.session.address.clone();
    let outputs = vec!["HDMI-A-1".to_owned(), "eDP-1".to_owned(), "bad name".to_owned()];
    let ask = {
        let (address, outputs) = (address.clone(), outputs.clone());
        std::thread::spawn(move || boswas_services::chooser::ask_shell(&outputs, Some(&address)))
    };
    let (id, offered) = harness.events.wait("the question", |events| {
        events.iter().find_map(|event| match event {
            Event::ChooseOutput { id, outputs } => Some((*id, outputs.clone())),
            _ => None,
        })
    });
    assert_eq!(offered, ["HDMI-A-1", "eDP-1"], "names that are not output names are dropped");
    // A second question while one is open is answered "none" at once.
    assert_eq!(boswas_services::chooser::ask_shell(&outputs, Some(&address)), Ok(None));
    // An output that was not offered is not passed on.
    services.send(Command::ChooseOutputAnswer { id, output: Some("DP-9".into()) });
    assert_eq!(ask.join().unwrap(), Ok(None));
    let ask = std::thread::spawn(move || boswas_services::chooser::ask_shell(&outputs, Some(&address)));
    let id = harness.events.wait("the second question", |events| {
        events.iter().filter_map(|event| match event {
            Event::ChooseOutput { id, .. } => Some(*id),
            _ => None,
        }).nth(1)
    });
    services.send(Command::ChooseOutputAnswer { id, output: Some("eDP-1".into()) });
    assert_eq!(ask.join().unwrap(), Ok(Some("eDP-1".into())));
    drop(services);
    // Without a shell there is nobody to ask.
    assert!(boswas_services::chooser::ask_shell(&["HDMI-A-1".to_owned()], Some(&harness.session.address)).is_err());
}
