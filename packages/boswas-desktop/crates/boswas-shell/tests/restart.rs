//! End to end: the real compositor on its headless back end runs this
//! shell on a private session bus. An application sends notifications; the
//! shell is killed; the compositor starts it again. The new shell holds
//! the notification centre it had (its file in the runtime directory says
//! so), and its notification server knows the ids the application still
//! has: an update keeps its id, the application can still close what it
//! sent and is told so, and a new notification gets an id that was never
//! used.
//!
//! The runtime directory of the test is in `/dev/shm`: the shell keeps its
//! notification centre only where that directory is memory, as logind's is.
//!
//! Skipped (with a message) where the compositor was not built next to the
//! shell (`cargo test -p boswas-shell` alone), `dbus-daemon` is not
//! installed, `/dev/shm` is not a tmpfs or no font is installed (the
//! desktop does not start without one).

use std::{
    collections::HashMap,
    io::{BufRead, BufReader},
    os::unix::fs::PermissionsExt,
    path::PathBuf,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

use serde_json::Value;
use zbus::{
    blocking::{Connection, MessageIterator},
    message::Type as MessageType,
    zvariant::Value as Variant,
};

const NAME: &str = "org.freedesktop.Notifications";
const PATH: &str = "/org/freedesktop/Notifications";
const BUS: &str = "org.freedesktop.DBus";

struct Session {
    root: PathBuf,
    compositor: Child,
    bus: Child,
    address: String,
}

impl Drop for Session {
    fn drop(&mut self) {
        for child in [&mut self.compositor, &mut self.bus] {
            let _ = child.kill();
            let _ = child.wait();
        }
        let _ = std::fs::remove_dir_all(&self.root);
    }
}

impl Session {
    fn log(&self) -> String {
        std::fs::read_to_string(self.root.join("compositor.log")).unwrap_or_default()
    }

    /// The file the shell keeps its notification centre in, as JSON.
    fn kept(&self) -> Option<Value> {
        serde_json::from_str(&std::fs::read_to_string(self.root.join("run/boswas/notifications.json")).ok()?).ok()
    }

    /// The desktop shell the compositor runs now.
    fn shell(&self) -> Option<u32> {
        let parent = self.compositor.id().to_string();
        std::fs::read_dir("/proc").ok()?.flatten().find_map(|entry| {
            let pid: u32 = entry.file_name().to_str()?.parse().ok()?;
            let stat = std::fs::read_to_string(entry.path().join("stat")).ok()?;
            let (name, rest) = stat.split_once('(')?.1.rsplit_once(')')?;
            (name == "boswas-shell" && rest.split_ascii_whitespace().nth(1) == Some(parent.as_str())).then_some(pid)
        })
    }
}

fn wait_for<T>(seconds: u64, mut probe: impl FnMut() -> Option<T>) -> Option<T> {
    let deadline = Instant::now() + Duration::from_secs(seconds);
    while Instant::now() < deadline {
        if let Some(value) = probe() {
            return Some(value);
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    None
}

fn start() -> Option<Session> {
    let shell = PathBuf::from(env!("CARGO_BIN_EXE_boswas-shell"));
    let compositor = shell.with_file_name("boswas-compositor");
    if !compositor.is_file() {
        eprintln!("skipped: {} was not built", compositor.display());
        return None;
    }
    // Memory, as the runtime directory of a session is.
    let memory = std::path::Path::new("/dev/shm");
    if !rustix::fs::statfs(memory).is_ok_and(|stat| stat.f_type as u64 & 0xffff_ffff == 0x0102_1994) {
        eprintln!("skipped: {} is not a tmpfs to stand in for the runtime directory", memory.display());
        return None;
    }
    // Unix socket paths are short: a short directory.
    let root = memory.join(format!("bwr{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    std::fs::create_dir_all(root.join("home")).unwrap();
    std::fs::create_dir_all(root.join("share/applications")).unwrap();
    std::fs::create_dir_all(root.join("run")).unwrap();
    std::fs::set_permissions(root.join("run"), std::fs::Permissions::from_mode(0o700)).unwrap();
    // A session bus of the test's own, with no service directories:
    // nothing on the machine can be started through it.
    let bus_config = root.join("bus.conf");
    std::fs::write(
        &bus_config,
        format!(
            "<!DOCTYPE busconfig PUBLIC \"-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN\"\n \"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd\">\n<busconfig>\n  <type>session</type>\n  <keep_umask/>\n  <listen>unix:path={}</listen>\n  <auth>EXTERNAL</auth>\n  <policy context=\"default\">\n    <allow send_destination=\"*\" eavesdrop=\"true\"/>\n    <allow eavesdrop=\"true\"/>\n    <allow own=\"*\"/>\n  </policy>\n</busconfig>\n",
            root.join("bus").display()
        ),
    )
    .unwrap();
    let mut bus = match Command::new("dbus-daemon")
        .arg(format!("--config-file={}", bus_config.display()))
        .args(["--print-address", "--nofork"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
    {
        Ok(bus) => bus,
        Err(err) => {
            eprintln!("skipped: dbus-daemon could not be started ({err})");
            let _ = std::fs::remove_dir_all(&root);
            return None;
        }
    };
    let mut address = String::new();
    BufReader::new(bus.stdout.take().unwrap()).read_line(&mut address).unwrap();
    let address = address.trim().split(',').next().unwrap_or_default().to_owned();
    assert!(address.starts_with("unix:path="), "dbus-daemon printed {address:?}");
    let config = root.join("compositor.toml");
    std::fs::write(
        &config,
        format!(
            "[policy]\nprivileged_protocols = \"all\"\nlock_idle_max_seconds = 0\n[lock]\nidle_seconds = 0\ncommand = [\"{0}\", \"--lock\"]\n[shell]\ncommand = [\"{0}\"]\n[xwayland]\nenabled = false\n",
            shell.display()
        ),
    )
    .unwrap();
    let compositor = Command::new(&compositor)
        .args(["--backend", "headless", "--headless-size", "1280x800", "--config"])
        .arg(&config)
        .env("XDG_RUNTIME_DIR", root.join("run"))
        .env("HOME", root.join("home"))
        .env("XDG_DATA_DIRS", format!("{}:/usr/share", root.join("share").display()))
        .env("XDG_CURRENT_DESKTOP", "Boswas")
        .env("DBUS_SESSION_BUS_ADDRESS", &address)
        // No system bus of the machine's: an address nobody listens at.
        .env("BOSWAS_SERVICES_SYSTEM_BUS", format!("unix:path={}", root.join("no-system-bus").display()))
        .env("BOSWAS_LOG", "info")
        .env_remove("XDG_CONFIG_HOME")
        .env_remove("XDG_DATA_HOME")
        .env_remove("XDG_STATE_HOME")
        .env_remove("XDG_CONFIG_DIRS")
        .env_remove("WAYLAND_DISPLAY")
        .env_remove("WAYLAND_SOCKET")
        .env_remove("BOSWAS_SHELL_FAKE_SERVICES")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::from(std::fs::File::create(root.join("compositor.log")).unwrap()))
        .spawn()
        .expect("the compositor starts");
    Some(Session { root, compositor, bus, address })
}

/// The unique name of whoever serves notifications now.
fn server(client: &Connection) -> Option<String> {
    client.call_method(Some(BUS), "/org/freedesktop/DBus", Some(BUS), "GetNameOwner", &(NAME,)).ok()?.body().deserialize::<String>().ok()
}

fn notify(client: &Connection, app: &str, replaces: u32, summary: &str, actions: &[&str]) -> u32 {
    let hints: HashMap<&str, Variant<'_>> = HashMap::new();
    let reply = client
        .call_method(Some(NAME), PATH, Some(NAME), "Notify", &(app, replaces, "", summary, "A body", actions, hints, -1i32))
        .expect("the notification is taken");
    reply.body().deserialize::<u32>().unwrap()
}

/// The summaries the kept file holds, by id.
fn summaries(kept: &Value) -> Vec<(u64, String)> {
    kept["notes"].as_array().map(Vec::as_slice).unwrap_or_default().iter().map(|note| (note["id"].as_u64().unwrap_or(0), note["summary"].as_str().unwrap_or_default().to_owned())).collect()
}

#[test]
fn the_notification_centre_and_its_ids_survive_a_restart_of_the_shell() {
    let Some(session) = start() else {
        return;
    };
    let client = zbus::blocking::connection::Builder::address(session.address.as_str()).unwrap().build().expect("a connection to the test's bus");
    let Some(first) = wait_for(30, || server(&client)) else {
        if session.log().contains("no usable font") {
            eprintln!("skipped: no font is installed, so the desktop does not start");
            return;
        }
        panic!("the shell did not take the notification server's name:\n{}", session.log());
    };

    // An application sends three notifications.
    let kept = notify(&client, "Mail", 0, "Kept across the restart", &["reply", "Reply"]);
    let untouched = notify(&client, "Mail", 0, "Left as it was", &[]);
    let closed = notify(&client, "Chat", 0, "Closed by its application", &[]);
    assert_eq!((kept, untouched, closed), (1, 2, 3));
    // The shell keeps them in its file in the runtime directory: memory,
    // the person's own, mode 0600.
    let file = session.root.join("run/boswas/notifications.json");
    wait_for(20, || session.kept().filter(|kept| summaries(kept).len() == 3)).unwrap_or_else(|| panic!("the three notifications were not kept:\n{}", session.log()));
    assert_eq!(std::fs::metadata(&file).unwrap().permissions().mode() & 0o7777, 0o600);
    assert_eq!(std::fs::metadata(file.parent().unwrap()).unwrap().permissions().mode() & 0o777, 0o700);

    // The shell ends at once, as in a crash; the compositor starts it again.
    let shell = session.shell().unwrap_or_else(|| panic!("the compositor runs no shell:\n{}", session.log()));
    assert!(Command::new("kill").args(["-KILL", &shell.to_string()]).status().unwrap().success());
    let second = wait_for(30, || server(&client).filter(|owner| *owner != first)).unwrap_or_else(|| panic!("no new shell took the name:\n{}", session.log()));
    assert_ne!(session.shell(), Some(shell), "another process");
    assert!(session.log().contains("the notification centre holds 3 notifications again"), "{}", session.log());

    // The server's signals, as the application sees them (read on a thread
    // of their own, so that a missing one ends the test instead of holding it).
    let rule = zbus::MatchRule::builder().msg_type(MessageType::Signal).interface(NAME).unwrap().build();
    let incoming = MessageIterator::for_match_rule(rule, &client, Some(64)).unwrap();
    let (sender, signals) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        for message in incoming.flatten() {
            if sender.send(message).is_err() {
                break;
            }
        }
    });
    // The application updates the one it still holds: the new server knows
    // the id, so the update replaces it instead of being a new notification.
    assert_eq!(notify(&client, "Mail", kept, "Updated after the restart", &["reply", "Reply"]), kept);
    // It closes another one, and is told so by the new server.
    client.call_method(Some(NAME), PATH, Some(NAME), "CloseNotification", &(closed,)).unwrap();
    let signal = signals.recv_timeout(Duration::from_secs(20)).unwrap_or_else(|_| panic!("the application was not told:\n{}", session.log()));
    assert_eq!(signal.header().member().map(|member| member.as_str().to_owned()).as_deref(), Some("NotificationClosed"));
    assert_eq!(signal.header().sender().map(|sender| sender.as_str().to_owned()), Some(second));
    assert_eq!(signal.body().deserialize::<(u32, u32)>().unwrap(), (closed, 3));
    // A new notification gets an id that was never handed out.
    let fresh = notify(&client, "Chat", 0, "Sent after the restart", &[]);
    assert!(fresh > closed + 1000, "{fresh}");

    // The centre as the new shell keeps it: what it held, with the update
    // in place, without what was closed, and with the new one.
    let after = wait_for(20, || session.kept().filter(|kept| summaries(kept).iter().any(|(_, summary)| summary == "Sent after the restart") && summaries(kept).len() == 3))
        .unwrap_or_else(|| panic!("the kept centre did not follow: {:?}\n{}", session.kept(), session.log()));
    assert_eq!(
        summaries(&after),
        [(u64::from(untouched), "Left as it was".to_owned()), (u64::from(kept), "Updated after the restart".to_owned()), (u64::from(fresh), "Sent after the restart".to_owned())]
    );
    let restarts = |id: u32| after["notes"].as_array().unwrap().iter().find(|note| note["id"] == id).map(|note| note["restarts"].as_u64().unwrap());
    assert_eq!(restarts(untouched), Some(1), "carried across one restart");
    assert_eq!((restarts(kept), restarts(fresh)), (Some(0), Some(0)), "what arrived since is new to this shell");
    assert!(after["next_id"].as_u64().unwrap() > u64::from(fresh));
}
