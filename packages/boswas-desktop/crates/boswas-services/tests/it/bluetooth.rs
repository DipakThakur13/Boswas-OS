//! The Bluetooth service and its pairing agent against a stand-in BlueZ.

use boswas_services::{BluetoothDevice, BluetoothState, Command, Config, Event, PairingKind, PairingRequest, Secret, Service};
use zbus::zvariant::{OwnedObjectPath, OwnedValue};

use crate::{mocks::*, support::*};

const HEADSET: &str = "AA:BB:CC:00:00:01";
const KEYBOARD: &str = "AA:BB:CC:00:00:02";
const STRANGER: &str = "AA:BB:CC:00:00:99";

fn bluetooth(event: &Event) -> Option<&BluetoothState> {
    match event {
        Event::Bluetooth(state) => Some(state),
        _ => None,
    }
}

fn device<'a>(state: &'a BluetoothState, address: &str) -> &'a BluetoothDevice {
    state.devices.iter().find(|device| device.address == address).unwrap_or_else(|| panic!("no device {address} in {state:#?}"))
}

/// The agent our service registered: (its bus name, its object path).
fn agent(bluez: &Peer) -> (String, String) {
    let call = bluez.wait_call("RegisterAgent");
    let (object, capability): (OwnedObjectPath, String) = call.args();
    // The shell shows codes and takes them.
    assert_eq!(capability, "KeyboardDisplay");
    bluez.wait_call("RequestDefaultAgent");
    (call.sender, object.to_string())
}

fn pairing(event: &Event) -> Option<PairingRequest> {
    match event {
        Event::PairingRequest(request) => Some(request.clone()),
        _ => None,
    }
}

/// Calls the agent from another thread (the call waits for the person);
/// the reply arrives on the returned channel.
fn ask_later<B, R>(caller: &Peer, agent: &(String, String), method: &'static str, body: B) -> std::sync::mpsc::Receiver<Result<R, String>>
where
    B: serde::Serialize + zbus::zvariant::DynamicType + Send + 'static,
    R: serde::de::DeserializeOwned + zbus::zvariant::Type + Send + 'static,
{
    let (send, receive) = std::sync::mpsc::channel();
    let (conn, agent) = (caller.conn.clone(), agent.clone());
    std::thread::spawn(move || {
        let result = match conn.call_method(Some(agent.0.as_str()), agent.1.as_str(), Some(BLUEZ_AGENT), method, &body) {
            Ok(reply) => reply.body().deserialize::<R>().map_err(|error| error.to_string()),
            Err(zbus::Error::MethodError(name, _, _)) => Err(name.to_string()),
            Err(other) => Err(other.to_string()),
        };
        let _ = send.send(result);
    });
    receive
}

fn reply<R>(receiver: &std::sync::mpsc::Receiver<Result<R, String>>) -> Result<R, String> {
    receiver.recv_timeout(TIMEOUT).expect("the agent answered")
}

/// Calls a method of the agent as `caller`; the error name if it refuses.
fn ask<B: serde::Serialize + zbus::zvariant::DynamicType>(caller: &Peer, agent: &(String, String), method: &str, body: &B) -> Result<(), String> {
    match caller.conn.call_method(Some(agent.0.as_str()), agent.1.as_str(), Some(BLUEZ_AGENT), method, body) {
        Ok(_) => Ok(()),
        Err(zbus::Error::MethodError(name, _, _)) => Err(name.to_string()),
        Err(other) => Err(other.to_string()),
    }
}

#[test]
fn without_bluez_bluetooth_is_unavailable() {
    let harness = Harness::new();
    let services = harness.start(status_config());
    assert_eq!(harness.events.latest("the first state", bluetooth, |_| true), BluetoothState::default());
    services.send(Command::BluetoothSetEnabled(true));
    services.send(Command::BluetoothConnect { address: HEADSET.into() });
    let before = harness.events.len();
    services.send(Command::Refresh(Service::Bluetooth));
    assert!(!harness.events.after(before, "the state again", |event| bluetooth(event).cloned()).available);
}

#[test]
fn adapter_and_devices_are_read_and_followed() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    let headset = bluez_device(&bluez, HEADSET, Some("Headset"), true);
    bluez.set_quietly(&headset, BLUEZ_DEVICE, "Icon", owned("audio-headset"));
    bluez.set_quietly(&headset, BLUEZ_DEVICE, "Alias", owned("My headset"));
    bluez.set_quietly(&headset, BLUEZ_DEVICE, "Connected", owned(true));
    bluez.add(&headset, BLUEZ_BATTERY, props([("Percentage", owned(64u8))]));
    bluez_device(&bluez, KEYBOARD, Some("apple keyboard"), false);
    bluez_device(&bluez, "AA:BB:CC:00:00:03", Some("Zeppelin"), true);
    // Seen in passing, without a name: not for the list.
    bluez_device(&bluez, "AA:BB:CC:00:00:04", None, false);
    let services = harness.start(with_pairing_agent());

    let state = harness.events.latest("the devices", bluetooth, |state| state.devices.len() == 3);
    assert!(state.available && state.enabled && !state.discovering);
    // Paired first, then discovered, each by name.
    let names: Vec<&str> = state.devices.iter().map(|device| device.name.as_str()).collect();
    assert_eq!(names, ["My headset", "Zeppelin", "apple keyboard"]);
    assert_eq!(
        state.devices[0],
        BluetoothDevice {
            address: HEADSET.into(),
            name: "My headset".into(),
            icon: "audio-headset".into(),
            paired: true,
            connected: true,
            connecting: false,
            battery: Some(64),
        }
    );

    bluez.set(&headset, BLUEZ_BATTERY, "Percentage", owned(63u8));
    harness.events.latest("the battery level", bluetooth, |state| device(state, HEADSET).battery == Some(63));

    services.send(Command::BluetoothSetEnabled(false));
    let set = bluez.wait_call("Set");
    assert_eq!(set.path, HCI0);
    let (interface, name, value): (String, String, OwnedValue) = set.args();
    assert_eq!((interface.as_str(), name.as_str(), bool::try_from(value).unwrap()), (BLUEZ_ADAPTER, "Powered", false));
    harness.events.latest("Bluetooth off", bluetooth, |state| state.available && !state.enabled);
    services.send(Command::BluetoothSetEnabled(true));
    harness.events.latest("Bluetooth on", bluetooth, |state| state.enabled);

    // BlueZ stops and starts.
    bluez.release(BLUEZ);
    harness.events.latest("unavailable", bluetooth, |state| !state.available && state.devices.is_empty());
    bluez.claim(BLUEZ);
    harness.events.latest("available again", bluetooth, |state| state.available && state.devices.len() == 3);
    // The agent is registered with the new daemon too.
    bluez.wait_call_n("RegisterAgent", 2);

    // The adapter is unplugged.
    bluez.remove(&headset);
    bluez.remove(HCI0);
    harness.events.latest("no adapter", bluetooth, |state| !state.available);
}

#[test]
fn discovery_finds_devices() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    let services = harness.start(status_config());
    harness.events.latest("the adapter", bluetooth, |state| state.available);

    services.send(Command::BluetoothDiscover(true));
    assert_eq!(bluez.wait_call("StartDiscovery").path, HCI0);
    harness.events.latest("discovering", bluetooth, |state| state.discovering);
    bluez_device(&bluez, KEYBOARD, Some("Keyboard"), false);
    let state = harness.events.latest("the found device", bluetooth, |state| state.devices.len() == 1);
    assert_eq!(state.devices[0].name, "Keyboard");
    assert!(!state.devices[0].paired);

    services.send(Command::BluetoothDiscover(false));
    assert_eq!(bluez.wait_call("StopDiscovery").path, HCI0);
    harness.events.latest("not discovering", bluetooth, |state| !state.discovering);
    // Stopping what was not started asks BlueZ nothing.
    services.send(Command::BluetoothDiscover(false));
    services.send(Command::Refresh(Service::Bluetooth));
    let before = harness.events.len();
    services.send(Command::Refresh(Service::Bluetooth));
    harness.events.after(before, "the state again", |event| bluetooth(event).cloned());
    assert_eq!(bluez.calls("StopDiscovery").len(), 1);
}

#[test]
fn connecting_pairs_trusts_and_connects() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    let keyboard = bluez_device(&bluez, KEYBOARD, Some("Keyboard"), false);
    let headset = bluez_device(&bluez, HEADSET, Some("Headset"), true);
    // Pairing takes a while: the test answers it.
    bluez.on(BLUEZ_DEVICE, "Pair", |_, _| Reply::Silence);
    let services = harness.start(status_config());
    harness.events.latest("the devices", bluetooth, |state| state.devices.len() == 2);

    services.send(Command::BluetoothConnect { address: KEYBOARD.into() });
    let pair = bluez.wait_call("Pair");
    assert_eq!(pair.path, keyboard);
    let state = harness.events.latest("connecting", bluetooth, |state| device(state, KEYBOARD).connecting);
    assert!(!device(&state, KEYBOARD).connected && !device(&state, HEADSET).connecting);
    // The service is not stuck while pairing waits.
    bluez.set(&headset, BLUEZ_DEVICE, "Alias", owned("Renamed"));
    harness.events.latest("a change during pairing", bluetooth, |state| device(state, HEADSET).name == "Renamed");
    // A second request for the same device does not start a second pairing.
    services.send(Command::BluetoothConnect { address: KEYBOARD.into() });

    bluez.set(&keyboard, BLUEZ_DEVICE, "Paired", owned(true));
    bluez.answer(&pair, &());
    let connect = bluez.wait_call("Connect");
    assert_eq!(connect.path, keyboard);
    let state = harness.events.latest("paired and connected", bluetooth, |state| {
        let device = device(state, KEYBOARD);
        device.paired && device.connected && !device.connecting
    });
    assert_eq!(state.devices.len(), 2);
    // Between pairing and connecting the device was marked as trusted.
    let order: Vec<String> = bluez.all_calls().into_iter().filter(|call| call.path == keyboard).map(|call| call.member).collect();
    assert_eq!(order, ["Pair", "Set", "Connect"]);
    assert!(bool::try_from(bluez.get(&keyboard, BLUEZ_DEVICE, "Trusted").unwrap()).unwrap());
    assert_eq!(bluez.calls("Pair").len(), 1);

    // A paired device is only connected.
    services.send(Command::BluetoothConnect { address: HEADSET.into() });
    harness.events.latest("the headset connected", bluetooth, |state| device(state, HEADSET).connected);
    assert_eq!(bluez.calls("Pair").len(), 1);

    services.send(Command::BluetoothDisconnect { address: HEADSET.into() });
    harness.events.latest("the headset disconnected", bluetooth, |state| !device(state, HEADSET).connected);
    assert_eq!(bluez.wait_call("Disconnect").path, headset);

    services.send(Command::BluetoothForget { address: KEYBOARD.into() });
    let remove = bluez.wait_call("RemoveDevice");
    assert_eq!(remove.path, HCI0);
    assert_eq!(remove.args::<(OwnedObjectPath,)>().0.as_str(), keyboard);
    harness.events.latest("the keyboard forgotten", bluetooth, |state| state.devices.len() == 1);

    // Addresses that are no device of BlueZ's are not acted on.
    services.send(Command::BluetoothConnect { address: STRANGER.into() });
    services.send(Command::BluetoothDisconnect { address: "../../org/bluez".into() });
    services.send(Command::BluetoothForget { address: String::new() });
    services.send(Command::BluetoothDisconnect { address: HEADSET.into() });
    bluez.wait_call_n("Disconnect", 2);
    assert_eq!(bluez.calls("RemoveDevice").len(), 1);
}

#[test]
fn a_failed_connection_stops_showing_as_connecting() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    bluez_device(&bluez, HEADSET, Some("Headset"), true);
    bluez.on(BLUEZ_DEVICE, "Connect", |_, _| Reply::Silence);
    let services = harness.start(status_config());
    harness.events.latest("the device", bluetooth, |state| state.devices.len() == 1);
    services.send(Command::BluetoothConnect { address: HEADSET.into() });
    let connect = bluez.wait_call("Connect");
    harness.events.latest("connecting", bluetooth, |state| device(state, HEADSET).connecting);
    bluez.fail(&connect, "org.bluez.Error.Failed", "br-connection-page-timeout");
    harness.events.latest("not connecting any more", bluetooth, |state| !device(state, HEADSET).connecting && !device(state, HEADSET).connected);

    // Giving up an attempt on its way: pairing is cancelled.
    let keyboard = bluez_device(&bluez, KEYBOARD, Some("Keyboard"), false);
    bluez.on(BLUEZ_DEVICE, "Pair", |_, _| Reply::Silence);
    harness.events.latest("two devices", bluetooth, |state| state.devices.len() == 2);
    services.send(Command::BluetoothConnect { address: KEYBOARD.into() });
    bluez.wait_call("Pair");
    harness.events.latest("connecting", bluetooth, |state| device(state, KEYBOARD).connecting);
    services.send(Command::BluetoothDisconnect { address: KEYBOARD.into() });
    assert_eq!(bluez.wait_call("CancelPairing").path, keyboard);
    harness.events.latest("given up", bluetooth, |state| !device(state, KEYBOARD).connecting);
}

#[test]
fn the_agent_asks_the_person_for_codes_and_answers_bluez() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    let keyboard = bluez_device(&bluez, KEYBOARD, Some("Keyboard"), false);
    let stranger = bluez_device(&bluez, STRANGER, Some("Free headphones"), false);
    let services = harness.start(with_pairing_agent());
    harness.events.latest("the devices", bluetooth, |state| state.devices.len() == 2);
    let agent = agent(&bluez);
    let rejected = Err("org.bluez.Error.Rejected".to_owned());

    // An old device asks for a PIN: the person types it.
    let before = harness.events.len();
    let pin = ask_later::<_, String>(&bluez, &agent, "RequestPinCode", (path(&keyboard),));
    let request = harness.events.after(before, "the PIN question", pairing);
    assert_eq!((request.kind.clone(), request.name.as_str(), request.address.as_str()), (PairingKind::EnterPin, "Keyboard", KEYBOARD));
    assert!(!request.solicited, "nobody asked from the shell");
    // What is not a PIN is not passed on; the question stays.
    services.send(Command::PairingRespond { id: request.id, accept: true, code: Some(Secret::new("12 34;".into())) });
    services.send(Command::PairingRespond { id: request.id + 7, accept: true, code: Some(Secret::new("0000".into())) });
    services.send(Command::PairingRespond { id: request.id, accept: true, code: Some(Secret::new("0000".into())) });
    assert_eq!(reply(&pin), Ok("0000".to_owned()));
    harness.events.after(before, "the question closed", |event| matches!(event, Event::PairingClosed { id } if *id == request.id).then_some(()));
    // A device the person agreed to is trusted, so it may reconnect.
    eventually("the keyboard trusted", || bluez.get(&keyboard, BLUEZ_DEVICE, "Trusted").is_some_and(|v| bool::try_from(v).unwrap()));

    // A passkey shown by the device.
    let before = harness.events.len();
    let passkey = ask_later::<_, u32>(&bluez, &agent, "RequestPasskey", (path(&keyboard),));
    let request = harness.events.after(before, "the passkey question", pairing);
    assert_eq!(request.kind, PairingKind::EnterPasskey);
    services.send(Command::PairingRespond { id: request.id, accept: true, code: Some(Secret::new("1234567".into())) });
    services.send(Command::PairingRespond { id: request.id, accept: true, code: Some(Secret::new("012345".into())) });
    assert_eq!(reply(&passkey), Ok(12345));

    // Numeric comparison: the person compares and confirms.
    let before = harness.events.len();
    let confirm = ask_later::<_, ()>(&bluez, &agent, "RequestConfirmation", (path(&keyboard), 654321u32));
    let request = harness.events.after(before, "the comparison", pairing);
    assert_eq!(request.kind, PairingKind::Confirm(654321));
    // Another request while one is on screen is refused at once.
    assert_eq!(ask(&bluez, &agent, "RequestAuthorization", &(path(&stranger),)), rejected);
    services.send(Command::PairingRespond { id: request.id, accept: true, code: None });
    assert_eq!(reply(&confirm), Ok(()));

    // A device that asks to pair by itself and is turned down cannot ask
    // again at once.
    let before = harness.events.len();
    let authorize = ask_later::<_, ()>(&bluez, &agent, "RequestAuthorization", (path(&stranger),));
    let request = harness.events.after(before, "the stranger's question", pairing);
    assert_eq!((request.kind.clone(), request.name.as_str()), (PairingKind::Authorize, "Free headphones"));
    services.send(Command::PairingRespond { id: request.id, accept: false, code: None });
    assert_eq!(reply(&authorize), rejected);
    let shown = harness.events.count(|event| matches!(event, Event::PairingRequest(_)));
    assert_eq!(ask(&bluez, &agent, "RequestConfirmation", &(path(&stranger), 111111u32)), rejected);
    assert_eq!(harness.events.count(|event| matches!(event, Event::PairingRequest(_))), shown, "not shown again");
    assert!(!bluez.get(&stranger, BLUEZ_DEVICE, "Trusted").is_some_and(|v| bool::try_from(v).unwrap()));

    // Somebody who is not BlueZ is refused without a question.
    let impostor = Peer::start(&harness.system, &[]);
    assert_eq!(ask(&impostor, &agent, "RequestPinCode", &(path(&keyboard),)), rejected);
    assert_eq!(ask(&impostor, &agent, "Cancel", &()), rejected);
    assert_eq!(harness.events.count(|event| matches!(event, Event::PairingRequest(_))), shown);
    // Nonsense arguments are an error, not a crash.
    assert!(ask(&bluez, &agent, "RequestConfirmation", &("not a path", "not a number")).is_err());
    assert_eq!(ask(&bluez, &agent, "RequestConfirmation", &(path(&keyboard), 1_000_000u32)), rejected);

    // BlueZ cancels a question the person has not answered.
    let before = harness.events.len();
    let pending = ask_later::<_, String>(&bluez, &agent, "RequestPinCode", (path(&keyboard),));
    let request = harness.events.after(before, "another PIN question", pairing);
    assert_eq!(ask(&bluez, &agent, "Cancel", &()), Ok(()));
    harness.events.after(before, "closed by BlueZ", |event| matches!(event, Event::PairingClosed { id } if *id == request.id).then_some(()));
    assert!(reply(&pending).is_err());

    // Dropping the services takes the agent back.
    drop(services);
    let unregister = bluez.wait_call("UnregisterAgent");
    assert_eq!(unregister.args::<(OwnedObjectPath,)>().0.as_str(), agent.1);
}

#[test]
fn devices_nobody_asked_for_cannot_keep_asking_under_new_addresses() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    // One device nearby that changes its address: a new device each time.
    let addresses: Vec<String> = (0..6).map(|n| format!("AA:BB:CC:00:01:{n:02X}")).collect();
    let devices: Vec<String> = addresses.iter().map(|address| bluez_device(&bluez, address, Some("Free headphones"), false)).collect();
    let keyboard = bluez_device(&bluez, KEYBOARD, Some("Keyboard"), false);
    bluez.on(BLUEZ_DEVICE, "Pair", |_, _| Reply::Silence);
    let services = harness.start(with_pairing_agent());
    harness.events.latest("the devices", bluetooth, |state| state.devices.len() == 7);
    let agent = agent(&bluez);
    let rejected = Err("org.bluez.Error.Rejected".to_owned());
    let shown = || harness.events.count(|event| matches!(event, Event::PairingRequest(_)));

    // Three a minute are shown (BlueZ gives up on each), the fourth is not.
    for device in &devices[..3] {
        let before = harness.events.len();
        let pending = ask_later::<_, ()>(&bluez, &agent, "RequestAuthorization", (path(device),));
        let request = harness.events.after(before, "the question", pairing);
        assert!(!request.solicited);
        assert_eq!(ask(&bluez, &agent, "Cancel", &()), Ok(()));
        harness.events.after(before, "closed", |event| matches!(event, Event::PairingClosed { id } if *id == request.id).then_some(()));
        assert!(reply(&pending).is_err());
    }
    let before = shown();
    assert_eq!(ask(&bluez, &agent, "RequestAuthorization", &(path(&devices[3]),)), rejected);
    assert_eq!(shown(), before, "not shown");

    // A device the person asks to connect to is still asked about.
    services.send(Command::BluetoothConnect { address: KEYBOARD.into() });
    bluez.wait_call("Pair");
    let before = harness.events.len();
    let confirm = ask_later::<_, ()>(&bluez, &agent, "RequestConfirmation", (path(&keyboard), 123456u32));
    let request = harness.events.after(before, "the keyboard's question", pairing);
    assert!(request.solicited);
    services.send(Command::PairingRespond { id: request.id, accept: false, code: None });
    assert!(reply(&confirm).is_err());
}

#[test]
fn turning_one_down_quiets_every_device_nobody_asked_for() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    let first = bluez_device(&bluez, "AA:BB:CC:00:02:01", Some("Speaker"), false);
    let second = bluez_device(&bluez, "AA:BB:CC:00:02:02", Some("Speaker"), false);
    let services = harness.start(with_pairing_agent());
    harness.events.latest("the devices", bluetooth, |state| state.devices.len() == 2);
    let agent = agent(&bluez);
    let before = harness.events.len();
    let pending = ask_later::<_, ()>(&bluez, &agent, "RequestAuthorization", (path(&first),));
    let request = harness.events.after(before, "the question", pairing);
    services.send(Command::PairingRespond { id: request.id, accept: false, code: None });
    assert!(reply(&pending).is_err());
    let shown = harness.events.count(|event| matches!(event, Event::PairingRequest(_)));
    // The same device under another address asks again at once: refused.
    assert_eq!(ask(&bluez, &agent, "RequestPinCode", &(path(&second),)), Err("org.bluez.Error.Rejected".to_owned()));
    assert_eq!(harness.events.count(|event| matches!(event, Event::PairingRequest(_))), shown);
}

#[test]
fn codes_to_type_on_the_device_are_shown_until_it_is_paired() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    let keyboard = bluez_device(&bluez, KEYBOARD, Some("Keyboard"), false);
    let headset = bluez_device(&bluez, HEADSET, Some("Headset"), true);
    bluez.on(BLUEZ_DEVICE, "Pair", |_, _| Reply::Silence);
    let services = harness.start(with_pairing_agent());
    harness.events.latest("the devices", bluetooth, |state| state.devices.len() == 2);
    let agent = agent(&bluez);

    // The person connects from quick settings: pairing is solicited.
    services.send(Command::BluetoothConnect { address: KEYBOARD.into() });
    let pair = bluez.wait_call("Pair");
    let before = harness.events.len();
    assert_eq!(ask(&bluez, &agent, "DisplayPasskey", &(path(&keyboard), 31415u32, 0u16)), Ok(()), "BlueZ goes on at once");
    let shown = harness.events.after(before, "the passkey to type", pairing);
    assert_eq!(shown.kind, PairingKind::ShowPasskey { passkey: 31415, entered: 0 });
    assert!(shown.solicited);
    // Keys typed on the device update what is shown, under the same id.
    assert_eq!(ask(&bluez, &agent, "DisplayPasskey", &(path(&keyboard), 31415u32, 3u16)), Ok(()));
    let update = harness.events.after(before + 1, "the update", |event| pairing(event).filter(|request| request.kind != shown.kind));
    assert_eq!((update.id, update.kind), (shown.id, PairingKind::ShowPasskey { passkey: 31415, entered: 3 }));
    // Paired: the code goes away.
    bluez.set(&keyboard, BLUEZ_DEVICE, "Paired", owned(true));
    harness.events.after(before, "closed when paired", |event| matches!(event, Event::PairingClosed { id } if *id == shown.id).then_some(()));
    bluez.answer(&pair, &());
    bluez.wait_call("Connect");

    // A service of a device the person asked to connect to is allowed
    // without a question; another device asks.
    assert_eq!(ask(&bluez, &agent, "AuthorizeService", &(path(&keyboard), "00001124-0000-1000-8000-00805f9b34fb")), Ok(()));
    // The headset is paired but not trusted (BlueZ asks only then).
    bluez.set(&headset, BLUEZ_DEVICE, "Trusted", owned(false));
    let before = harness.events.len();
    let service = ask_later::<_, ()>(&bluez, &agent, "AuthorizeService", (path(&headset), "0000110b-0000-1000-8000-00805f9b34fb".to_owned()));
    let request = harness.events.after(before, "the service question", pairing);
    assert_eq!(request.kind, PairingKind::Service("audio".into()));
    services.send(Command::PairingRespond { id: request.id, accept: true, code: None });
    assert_eq!(reply(&service), Ok(()));
    // Allowing audio this once does not trust the headset: the next
    // service it wants (keyboard input) asks too.
    let before = harness.events.len();
    let input = ask_later::<_, ()>(&bluez, &agent, "AuthorizeService", (path(&headset), "00001124-0000-1000-8000-00805f9b34fb".to_owned()));
    let request = harness.events.after(before, "the second service question", pairing);
    assert_eq!(request.kind, PairingKind::Service("keyboard, mouse or controller input".into()));
    assert_eq!(ask(&bluez, &agent, "Cancel", &()), Ok(()));
    harness.events.after(before, "closed", |event| matches!(event, Event::PairingClosed { id } if *id == request.id).then_some(()));
    assert!(reply(&input).is_err());
    assert!(!bluez.get(&headset, BLUEZ_DEVICE, "Trusted").is_some_and(|v| bool::try_from(v).unwrap()), "one service is not trust");
    // A PIN to type on an old keyboard.
    let before = harness.events.len();
    assert_eq!(ask(&bluez, &agent, "DisplayPinCode", &(path(&headset), "4711")), Ok(()));
    let request = harness.events.after(before, "the PIN to type", pairing);
    assert_eq!(request.kind, PairingKind::ShowPin("4711".into()));
    assert_eq!(ask(&bluez, &agent, "Cancel", &()), Ok(()));
    harness.events.after(before, "closed", |event| matches!(event, Event::PairingClosed { id } if *id == request.id).then_some(()));
    assert_eq!(ask(&bluez, &agent, "DisplayPinCode", &(path(&headset), "not a pin!")), Err("org.bluez.Error.Rejected".to_owned()));
}

#[test]
fn settings_leaves_pairing_to_the_shells_agent() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    bluez_device(&bluez, KEYBOARD, Some("Keyboard"), false);
    let services = harness.start(Config::settings());
    harness.events.latest("the device", bluetooth, |state| state.devices.len() == 1);
    services.send(Command::BluetoothConnect { address: KEYBOARD.into() });
    // Settings pairs; BlueZ then asks the default agent (the shell's).
    bluez.wait_call("Pair");
    bluez.wait_call("Connect");
    assert!(bluez.calls("RegisterAgent").is_empty(), "the bridge registers no agent");
    services.send(Command::PairingRespond { id: 1, accept: true, code: None });
    let before = harness.events.len();
    services.send(Command::Refresh(Service::Bluetooth));
    harness.events.after(before, "the state again", |event| bluetooth(event).cloned());
    assert_eq!(harness.events.count(|event| matches!(event, Event::PairingRequest(_) | Event::PairingClosed { .. })), 0);
}

#[test]
fn the_lock_screen_registers_no_agent_and_changes_nothing() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    bluez_device(&bluez, HEADSET, Some("Headset"), true);
    let services = harness.start(Config::status_only());
    harness.events.latest("the device", bluetooth, |state| state.devices.len() == 1);
    services.send(Command::BluetoothSetEnabled(false));
    services.send(Command::BluetoothDiscover(true));
    services.send(Command::BluetoothConnect { address: HEADSET.into() });
    services.send(Command::BluetoothDisconnect { address: HEADSET.into() });
    services.send(Command::BluetoothForget { address: HEADSET.into() });
    // Refresh is obeyed; by the time it is answered the commands before it
    // have been dealt with.
    let before = harness.events.len();
    services.send(Command::Refresh(Service::Bluetooth));
    harness.events.after(before, "the state again", |event| bluetooth(event).cloned());
    let members: Vec<String> = bluez.all_calls().into_iter().map(|call| call.member).collect();
    assert!(members.iter().all(|member| member == "GetManagedObjects"), "{members:?}");
}

#[test]
fn a_bluez_that_lies_does_not_break_the_service() {
    let harness = Harness::new();
    let bluez = bluez(&harness.system);
    bluez.add(
        "/org/bluez/hci0/dev_liar",
        BLUEZ_DEVICE,
        props([("Address", owned(17u32)), ("Name", owned(true)), ("Alias", owned(vec![1u8])), ("Paired", owned("yes")), ("Connected", owned(2u8))]),
    );
    let long = bluez_device(&bluez, KEYBOARD, Some(&format!("K\u{1b}[31m{}", "e".repeat(10_000))), true);
    bluez.set_quietly(&long, BLUEZ_DEVICE, "Icon", owned("../../../etc/passwd"));
    bluez.add(&long, BLUEZ_BATTERY, props([("Percentage", owned(250u8))]));
    bluez.set_quietly(HCI0, BLUEZ_ADAPTER, "Powered", owned("on"));
    for index in 0..400 {
        bluez_device(&bluez, &format!("AA:BB:CC:00:{:02X}:{:02X}", index / 256 + 1, index % 256), Some(&format!("crowd {index:03}")), false);
    }
    let _services = harness.start(status_config());
    let state = harness.events.latest("the devices", bluetooth, |state| state.devices.len() >= 200);
    assert_eq!(state.devices.len(), 256, "the list is bounded");
    assert!(state.available && !state.enabled);
    let keyboard = device(&state, KEYBOARD);
    assert!(keyboard.name.starts_with("K[31m"));
    assert_eq!(keyboard.name.chars().count(), 64);
    assert_eq!(keyboard.icon, "");
    assert_eq!(keyboard.battery, Some(100));
    assert!(state.devices.iter().all(|device| device.address.len() == 17));
}
