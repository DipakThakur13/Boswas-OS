//! End to end: the screen reader's keyboard interface
//! (`org.freedesktop.a11y.KeyboardMonitor`, a11y/ in the compositor) on a
//! private session bus, with the real compositor on its headless backend.
//!
//! What it pins down:
//!
//! * the control socket's `screen-reader` command starts the program
//!   `[screen_reader] command` names (here this test binary, acting as
//!   the screen reader the way libatspi does for Orca 48) and stops it
//! * the screen reader is told about every key it watches, which still
//!   reaches the focused window; a key it grabbed, its modifier pressed
//!   alone and the keys pressed while that modifier is held reach nobody
//!   else
//! * a process the compositor did not start is refused
//! * the screen reader inherits no Python, GTK or loader paths from the
//!   session and does not read the person's own Python packages
//! * with the whole keyboard grabbed, and Super and Ctrl asked for as its
//!   modifiers, Super+Ctrl+Enter still stops the screen reader, and every
//!   grab ends with it
//!
//! The tests need `dbus-daemon`; where it is not installed they pass
//! without running.

use std::{
    io::{BufRead, BufReader, Write},
    os::unix::net::UnixStream,
    path::PathBuf,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

use serde_json::{json, Value};
use wayland_client::{
    delegate_noop,
    globals::{registry_queue_init, GlobalListContents},
    protocol::{wl_buffer, wl_compositor, wl_keyboard, wl_registry, wl_seat, wl_shm, wl_shm_pool, wl_surface},
    Connection, Dispatch, QueueHandle,
};
use wayland_protocols::xdg::shell::client::{xdg_surface, xdg_toplevel, xdg_wm_base};

const KEY_ENTER: u32 = 28;
const KEY_LEFTCTRL: u32 = 29;
const KEY_G: u32 = 34;
const KEY_H: u32 = 35;
const KEY_INSERT: u32 = 110;
const KEY_LEFTMETA: u32 = 125;
const SYM_G: u32 = 0x67;
const SYM_H: u32 = 0x68;
const SYM_INSERT: u32 = 0xff63;
const SYM_SUPER_L: u32 = 0xffeb;
const SYM_CONTROL_L: u32 = 0xffe3;

fn installed(program: &str) -> bool {
    std::env::var_os("PATH").is_some_and(|path| std::env::split_paths(&path).any(|dir| dir.join(program).is_file()))
}

fn wait_for<T>(what: &str, mut probe: impl FnMut() -> Option<T>) -> T {
    let deadline = Instant::now() + Duration::from_secs(15);
    loop {
        if let Some(value) = probe() {
            return value;
        }
        assert!(Instant::now() < deadline, "timed out waiting for {what}");
        std::thread::sleep(Duration::from_millis(30));
    }
}

/// A private session bus.
struct Bus {
    child: Child,
    address: String,
}

impl Bus {
    fn start() -> Self {
        let mut child = Command::new("dbus-daemon")
            .args(["--session", "--nofork", "--print-address=1"])
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .expect("dbus-daemon starts");
        let mut line = String::new();
        BufReader::new(child.stdout.take().unwrap()).read_line(&mut line).unwrap();
        Self { child, address: line.trim().to_owned() }
    }
}

impl Drop for Bus {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

struct Compositor {
    child: Child,
    _stdout: BufReader<std::process::ChildStdout>,
    runtime: tempfile::TempDir,
    display: String,
    control: PathBuf,
}

impl Compositor {
    fn start(bus: &Bus) -> Self {
        let runtime = tempfile::Builder::new().prefix("bwsr").tempdir_in("/tmp").unwrap();
        let exe = std::env::current_exe().unwrap();
        let helper = format!("[{:?}, \"screen_reader_helper\", \"--exact\", \"--ignored\", \"--nocapture\"]", exe.to_str().unwrap());
        let config = format!(
            "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[appearance]\nreduced_motion = true\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n[screen_reader]\nshortcut = true\ncommand = {helper}\n"
        );
        let config_path = runtime.path().join("compositor.toml");
        std::fs::write(&config_path, config).unwrap();
        let log = std::fs::File::create(runtime.path().join("compositor.log")).unwrap();
        let mut child = Command::new(env!("CARGO_BIN_EXE_boswas-compositor"))
            .args(["--backend", "headless", "--headless-size", "800x600", "--test-input", "--print-env", "--config"])
            .arg(&config_path)
            .env("XDG_RUNTIME_DIR", runtime.path())
            .env("XDG_CONFIG_HOME", runtime.path().join("config"))
            .env("DBUS_SESSION_BUS_ADDRESS", &bus.address)
            // Put into the session by some program: the screen reader must
            // not load code from where they say.
            .env("PYTHONPATH", "/nonexistent-boswas/python")
            .env("GTK_MODULES", "boswas-test-module")
            .env("BOSWAS_TEST_ROLE", "screen-reader")
            .env("BOSWAS_TEST_OUT", runtime.path().join("reader.out"))
            .env_remove("WAYLAND_DISPLAY")
            .env_remove("WAYLAND_SOCKET")
            .env_remove("BOSWAS_LOG")
            .stdout(Stdio::piped())
            .stderr(Stdio::from(log))
            .spawn()
            .expect("the compositor starts");
        let mut stdout = BufReader::new(child.stdout.take().unwrap());
        let (mut display, mut control) = (String::new(), PathBuf::new());
        for _ in 0..2 {
            let mut line = String::new();
            stdout.read_line(&mut line).unwrap();
            match line.trim_end().split_once('=') {
                Some(("WAYLAND_DISPLAY", value)) => display = value.to_owned(),
                Some(("BOSWAS_COMPOSITOR_SOCKET", value)) => control = PathBuf::from(value),
                _ => panic!("unexpected line: {line}"),
            }
        }
        Self { child, _stdout: stdout, runtime, display, control }
    }

    fn call(&self, request: Value) -> Value {
        let mut stream = UnixStream::connect(&self.control).unwrap();
        stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
        stream.write_all((request.to_string() + "\n").as_bytes()).unwrap();
        let mut reply = String::new();
        BufReader::new(stream).read_line(&mut reply).unwrap();
        serde_json::from_str(&reply).unwrap()
    }

    fn key(&self, code: u32, pressed: bool) {
        // (The configuration trusts every connection: key injection is for
        // trusted ones.)
        let reply = self.call(json!({"cmd": "key", "keycode": code, "pressed": pressed}));
        assert_eq!(reply["ok"], true, "{reply}");
    }

    fn reader_lines(&self) -> Vec<String> {
        std::fs::read_to_string(self.runtime.path().join("reader.out")).unwrap_or_default().lines().map(str::to_owned).collect()
    }

    fn log(&self) -> String {
        std::fs::read_to_string(self.runtime.path().join("compositor.log")).unwrap_or_default()
    }

    fn wayland(&self) -> Connection {
        Connection::from_socket(UnixStream::connect(self.runtime.path().join(&self.display)).unwrap()).unwrap()
    }
}

impl Drop for Compositor {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// A window that records the keys it gets.
#[derive(Default)]
struct Typist {
    configured: bool,
    entered: bool,
    keys: Vec<(u32, bool)>,
}

impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for Typist {
    fn event(_: &mut Self, _: &wl_registry::WlRegistry, _: wl_registry::Event, _: &GlobalListContents, _: &Connection, _: &QueueHandle<Self>) {}
}

impl Dispatch<xdg_wm_base::XdgWmBase, ()> for Typist {
    fn event(_: &mut Self, base: &xdg_wm_base::XdgWmBase, event: xdg_wm_base::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_wm_base::Event::Ping { serial } = event {
            base.pong(serial);
        }
    }
}

impl Dispatch<xdg_surface::XdgSurface, ()> for Typist {
    fn event(state: &mut Self, surface: &xdg_surface::XdgSurface, event: xdg_surface::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_surface::Event::Configure { serial } = event {
            surface.ack_configure(serial);
            state.configured = true;
        }
    }
}

impl Dispatch<wl_seat::WlSeat, ()> for Typist {
    fn event(_: &mut Self, seat: &wl_seat::WlSeat, event: wl_seat::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        if let wl_seat::Event::Capabilities { capabilities: wayland_client::WEnum::Value(caps) } = event {
            if caps.contains(wl_seat::Capability::Keyboard) {
                seat.get_keyboard(qh, ());
            }
        }
    }
}

impl Dispatch<wl_keyboard::WlKeyboard, ()> for Typist {
    fn event(state: &mut Self, _: &wl_keyboard::WlKeyboard, event: wl_keyboard::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wl_keyboard::Event::Enter { .. } => state.entered = true,
            wl_keyboard::Event::Leave { .. } => state.entered = false,
            wl_keyboard::Event::Key { key, state: wayland_client::WEnum::Value(pressed), .. } => {
                state.keys.push((key, pressed == wl_keyboard::KeyState::Pressed));
            }
            _ => {}
        }
    }
}

delegate_noop!(Typist: ignore wl_compositor::WlCompositor);
delegate_noop!(Typist: ignore wl_surface::WlSurface);
delegate_noop!(Typist: ignore wl_shm::WlShm);
delegate_noop!(Typist: ignore wl_shm_pool::WlShmPool);
delegate_noop!(Typist: ignore wl_buffer::WlBuffer);
delegate_noop!(Typist: ignore xdg_toplevel::XdgToplevel);

struct Window {
    queue: wayland_client::EventQueue<Typist>,
    state: Typist,
}

impl Window {
    fn open(conn: &Connection) -> Self {
        let (globals, mut queue) = registry_queue_init::<Typist>(conn).unwrap();
        let qh = queue.handle();
        let compositor: wl_compositor::WlCompositor = globals.bind(&qh, 1..=4, ()).unwrap();
        let shm: wl_shm::WlShm = globals.bind(&qh, 1..=1, ()).unwrap();
        let wm: xdg_wm_base::XdgWmBase = globals.bind(&qh, 1..=3, ()).unwrap();
        let _seat: wl_seat::WlSeat = globals.bind(&qh, 1..=7, ()).unwrap();
        let surface = compositor.create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let toplevel = xdg.get_toplevel(&qh, ());
        toplevel.set_app_id("com.boswas.test".into());
        surface.commit();
        let mut state = Typist::default();
        while !state.configured {
            queue.blocking_dispatch(&mut state).unwrap();
        }
        let (w, h) = (200i32, 120i32);
        let file = tempfile::tempfile().unwrap();
        file.set_len((w * h * 4) as u64).unwrap();
        use std::os::fd::AsFd;
        let pool = shm.create_pool(file.as_fd(), w * h * 4, &qh, ());
        let buffer = pool.create_buffer(0, w, h, w * 4, wl_shm::Format::Argb8888, &qh, ());
        surface.attach(Some(&buffer), 0, 0);
        surface.commit();
        let mut window = Self { queue, state };
        window.until("the keyboard", |s| s.entered);
        std::mem::forget((toplevel, xdg, surface, buffer, pool));
        window
    }

    fn until(&mut self, what: &str, done: impl Fn(&Typist) -> bool) {
        let deadline = Instant::now() + Duration::from_secs(15);
        while !done(&self.state) {
            assert!(Instant::now() < deadline, "timed out waiting for {what}: {:?}", self.state.keys);
            self.queue.roundtrip(&mut self.state).unwrap();
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    /// The keys received so far, after the compositor had time to send
    /// any that were due.
    fn settled_keys(&mut self) -> Vec<(u32, bool)> {
        std::thread::sleep(Duration::from_millis(200));
        self.queue.roundtrip(&mut self.state).unwrap();
        std::mem::take(&mut self.state.keys)
    }
}

/// `key released=R sym=0xS` lines the screen reader wrote for `sym`.
fn heard(compositor: &Compositor, sym: u32) -> Vec<String> {
    compositor.reader_lines().into_iter().filter(|line| line.ends_with(&format!(" sym={sym:#x}"))).collect()
}

fn tap(compositor: &Compositor, code: u32) {
    compositor.key(code, true);
    compositor.key(code, false);
}

#[test]
fn the_screen_reader_hears_the_keyboard_and_takes_only_its_keys() {
    if !installed("dbus-daemon") {
        eprintln!("dbus-daemon is not installed: skipped");
        return;
    }
    let bus = Bus::start();
    let compositor = Compositor::start(&bus);
    let conn = compositor.wayland();
    let mut window = Window::open(&conn);

    let reply = compositor.call(json!({"cmd": "screen-reader", "query": true}));
    assert_eq!(reply["data"]["running"], false, "{reply}");
    assert_eq!(reply["data"]["shortcut"], true);
    let reply = compositor.call(json!({"cmd": "screen-reader", "on": true}));
    assert_eq!(reply["data"]["running"], true, "{reply}: {}", compositor.log());
    wait_for("the screen reader to watch the keyboard", || compositor.reader_lines().iter().any(|l| l == "ready").then_some(()));
    // It was started without the session's code paths, and without the
    // person's own Python packages.
    let env: Vec<String> = compositor.reader_lines().into_iter().filter(|l| l.starts_with("env ")).collect();
    assert_eq!(env, ["env PYTHONNOUSERSITE=1", "env PYTHONPATH=", "env GTK_MODULES="]);

    // A key it watches: the window gets it, and the screen reader hears it.
    tap(&compositor, KEY_H);
    assert_eq!(window.settled_keys(), [(KEY_H, true), (KEY_H, false)]);
    wait_for("h to be heard", || (heard(&compositor, SYM_H).len() == 2).then_some(()));
    assert_eq!(heard(&compositor, SYM_H), ["key released=false sym=0x68", "key released=true sym=0x68"]);

    // A keystroke it grabbed: the screen reader alone.
    tap(&compositor, KEY_G);
    wait_for("g to be heard", || (heard(&compositor, SYM_G).len() == 2).then_some(()));
    assert_eq!(window.settled_keys(), [], "a grabbed key reaches no window");

    // Its modifier, alone and with a key: the screen reader alone.
    compositor.key(KEY_INSERT, true);
    tap(&compositor, KEY_H);
    compositor.key(KEY_INSERT, false);
    wait_for("Insert+H to be heard", || (heard(&compositor, SYM_INSERT).len() == 2 && heard(&compositor, SYM_H).len() == 4).then_some(()));
    assert_eq!(window.settled_keys(), [], "the screen reader's modifier and its keys reach no window");

    // Anybody else is refused.
    let me = zbus::blocking::connection::Builder::address(bus.address.as_str()).unwrap().build().unwrap();
    let refused = me.call_method(Some("org.freedesktop.a11y.Manager"), "/org/freedesktop/a11y/Manager", Some("org.freedesktop.a11y.KeyboardMonitor"), "WatchKeyboard", &());
    let error = refused.expect_err("a process the compositor did not start is refused");
    assert!(error.to_string().contains("AccessDenied"), "{error}");

    // The whole keyboard grabbed: Super+Ctrl+Enter still stops it.
    std::fs::write(compositor.runtime.path().join("grab-all"), "").unwrap();
    wait_for("the whole keyboard to be grabbed", || compositor.reader_lines().iter().any(|l| l == "grabbed").then_some(()));
    tap(&compositor, KEY_H);
    wait_for("h to be heard again", || (heard(&compositor, SYM_H).len() == 6).then_some(()));
    assert_eq!(window.settled_keys(), [], "everything is the screen reader's");
    compositor.key(KEY_LEFTMETA, true);
    compositor.key(KEY_LEFTCTRL, true);
    tap(&compositor, KEY_ENTER);
    compositor.key(KEY_LEFTCTRL, false);
    compositor.key(KEY_LEFTMETA, false);
    let reply = compositor.call(json!({"cmd": "screen-reader", "query": true}));
    assert_eq!(reply["data"]["running"], false, "the shortcut stopped it: {reply}");
    window.settled_keys();
    // Every grab ended with it: the keys reach the window again.
    tap(&compositor, KEY_G);
    assert_eq!(window.settled_keys(), [(KEY_G, true), (KEY_G, false)]);
    let log = compositor.log();
    assert!(log.contains("screen reader stopped"), "{log}");
}

/// This test binary, started by the compositor as the screen reader: it
/// asks for the keyboard as libatspi's a11y-manager device does for Orca
/// 48 and writes down what it hears.
#[test]
#[ignore = "the screen reader the compositor starts in the test above"]
fn screen_reader_helper() {
    if std::env::var("BOSWAS_TEST_ROLE").as_deref() != Ok("screen-reader") {
        return;
    }
    let out = PathBuf::from(std::env::var("BOSWAS_TEST_OUT").unwrap());
    let write = |line: &str| {
        let mut file = std::fs::OpenOptions::new().create(true).append(true).open(&out).unwrap();
        writeln!(file, "{line}").unwrap();
    };
    let bus = zbus::blocking::Connection::session().expect("the session bus");
    bus.request_name("org.gnome.Orca.KeyboardMonitor").unwrap();
    let rule = zbus::MatchRule::builder()
        .msg_type(zbus::message::Type::Signal)
        .interface("org.freedesktop.a11y.KeyboardMonitor")
        .unwrap()
        .member("KeyEvent")
        .unwrap()
        .build();
    let signals = zbus::blocking::MessageIterator::for_match_rule(rule, &bus, Some(64)).unwrap();
    let call = |method: &str, body: &(Vec<u32>, Vec<(u32, u32)>), with_body: bool| {
        let path = "/org/freedesktop/a11y/Manager";
        let iface = Some("org.freedesktop.a11y.KeyboardMonitor");
        if with_body {
            bus.call_method(Some("org.freedesktop.a11y.Manager"), path, iface, method, body).map(|_| ())
        } else {
            bus.call_method(Some("org.freedesktop.a11y.Manager"), path, iface, method, &()).map(|_| ())
        }
    };
    let none = (Vec::new(), Vec::new());
    // The compositor's service may still be taking its name.
    let deadline = Instant::now() + Duration::from_secs(10);
    while call("WatchKeyboard", &none, false).is_err() {
        assert!(Instant::now() < deadline, "the keyboard monitor never answered");
        std::thread::sleep(Duration::from_millis(50));
    }
    // Super and Ctrl asked for as its modifiers too: they are not given
    // (Super+Ctrl+Enter must keep working).
    call("SetKeyGrabs", &(vec![SYM_INSERT, SYM_SUPER_L, SYM_CONTROL_L], vec![(SYM_G, 0)]), true).unwrap();
    for name in ["PYTHONNOUSERSITE", "PYTHONPATH", "GTK_MODULES"] {
        write(&format!("env {name}={}", std::env::var(name).unwrap_or_default()));
    }
    write("ready");
    let grab_file = out.with_file_name("grab-all");
    let mut grabbed = false;
    let heard_file = out.clone();
    let watcher = std::thread::spawn(move || {
        for message in signals {
            let Ok(message) = message else { continue };
            let Ok((released, _state, sym, _unichar, _code)) = message.body().deserialize::<(bool, u32, u32, u32, u16)>() else {
                continue;
            };
            let mut file = std::fs::OpenOptions::new().create(true).append(true).open(&heard_file).unwrap();
            writeln!(file, "key released={released} sym={sym:#x}").unwrap();
        }
    });
    let deadline = Instant::now() + Duration::from_secs(60);
    while Instant::now() < deadline && !watcher.is_finished() {
        if !grabbed && grab_file.exists() {
            call("GrabKeyboard", &none, false).unwrap();
            grabbed = true;
            write("grabbed");
        }
        std::thread::sleep(Duration::from_millis(30));
    }
}
