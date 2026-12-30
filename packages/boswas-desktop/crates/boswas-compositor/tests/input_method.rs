//! End-to-end tests of the input method: the real compositor on its headless
//! backend, a stand-in input method (this test binary, started by the
//! compositor as `[input_method] command`) and applications with text
//! fields (real Wayland clients that speak text-input-v3).
//!
//! The stand-in is a worse input method than any real one: it takes the
//! keyboard the moment it starts and again whenever the test says so,
//! whether a text field asked for it or not, and it writes down everything
//! it is sent. What it wrote down is what an input method can read.
//!
//! What they pin down:
//!
//! * it runs only for a person who turned it on (`[input_method] enabled`,
//!   also from the person's own file), a `reload-config` starts and stops
//!   it in the running session, and the `input-method` command says so
//! * it gets the input-method and virtual-keyboard protocols, no control
//!   connection, and Boswas' tools first on its `PATH`
//! * on the login screen it is not started
//! * while the session is locked it is handed no key, whatever it does, and
//!   cannot type either
//! * a password field does not turn it on, and gives it no key even when it
//!   holds on to the keyboard; nor does a window without a text field in use
//! * a window that had the keyboard before the input method started gets it
//!   without being clicked again
//! * one that ends by itself is started again; one that keeps ending is
//!   given up after three starts; a program that is not installed is said
//!   once
//! * the real fcitx5, where it is installed: keys typed on the headless
//!   compositor arrive as Hindi in a text field, and a password field's
//!   keys do not reach it
//!
//! And the shell's on-screen keyboard, with a stand-in for the shell that
//! types through a virtual keyboard as boswas-shell does (`osk_helper`):
//!
//! * its keys are keys of the session's keyboard: they reach the window
//!   that has it, run the compositor's shortcuts, and go to the input
//!   method when one has the keyboard (the real fcitx5 makes Hindi of
//!   them); a key it holds is let go when it goes away
//! * a program that is not the shell cannot type that way: it is not
//!   offered a virtual keyboard, and where a developer's setting offers
//!   one to every program, its keys run no shortcut
//! * while the session is locked nothing it sends arrives, and what it
//!   held down is let go when the lock begins

use std::{
    io::{BufRead, BufReader, Write},
    os::unix::net::UnixStream,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

use serde_json::{json, Value};
use wayland_client::{
    delegate_noop,
    globals::{registry_queue_init, GlobalListContents},
    protocol::{wl_buffer, wl_compositor, wl_keyboard, wl_registry, wl_seat, wl_shm, wl_shm_pool, wl_surface},
    Connection, Dispatch, QueueHandle, WEnum,
};
use wayland_protocols::{
    wp::text_input::zv3::client::{
        zwp_text_input_manager_v3::ZwpTextInputManagerV3,
        zwp_text_input_v3::{self, ContentHint, ContentPurpose, ZwpTextInputV3},
    },
    xdg::shell::client::{xdg_surface, xdg_toplevel, xdg_wm_base},
};
use wayland_protocols_misc::{
    zwp_input_method_v2::client::{
        zwp_input_method_keyboard_grab_v2::{self, ZwpInputMethodKeyboardGrabV2},
        zwp_input_method_manager_v2::ZwpInputMethodManagerV2,
        zwp_input_method_v2::{self, ZwpInputMethodV2},
    },
    zwp_virtual_keyboard_v1::client::{
        zwp_virtual_keyboard_manager_v1::ZwpVirtualKeyboardManagerV1, zwp_virtual_keyboard_v1::ZwpVirtualKeyboardV1,
    },
};

// ---------------------------------------------------------------------------
// The compositor
// ---------------------------------------------------------------------------

/// No shell, no lock screen program, and a control connection that may
/// inject keys (`privileged_protocols = "all"`).
const BASE: &str = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[appearance]\nreduced_motion = true\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n";
/// The stand-in as the input method, turned on.
const ON: &str = "[input_method]\nenabled = true\ncommand = @HELPER@\n";
/// The stand-in as the input method, not turned on.
const OFF: &str = "[input_method]\ncommand = @HELPER@\n";
/// The stand-in for the shell, with its on-screen keyboard (`osk_helper`),
/// and two layouts for Super+Space to switch between.
const SHELL: &str = "[shell]\ncommand = @SHELL@\n[keyboard]\nlayout = \"us,de\"\n[lock]\nidle_seconds = 0\ncommand = []\n[appearance]\nreduced_motion = true\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n";

struct Compositor {
    child: Child,
    _stdout: BufReader<std::process::ChildStdout>,
    runtime: tempfile::TempDir,
    display: String,
    control: PathBuf,
}

impl Compositor {
    fn start(config: &str, role: &str) -> Self {
        Self::start_in(config, role, &[])
    }

    /// Starts the compositor with `config` (TOML); `role` says what the
    /// stand-in does, `env` is added to the environment.
    fn start_in(config: &str, role: &str, env: &[(&str, &Path)]) -> Self {
        let runtime = tempfile::Builder::new().prefix("bw").tempdir_in("/tmp").unwrap();
        let config_path = runtime.path().join("compositor.toml");
        std::fs::write(&config_path, config.replace("@HELPER@", &helper_command("im_helper")).replace("@SHELL@", &helper_command("osk_helper"))).unwrap();
        let log_file = std::fs::File::create(runtime.path().join("compositor.log")).unwrap();
        let mut command = Command::new(env!("CARGO_BIN_EXE_boswas-compositor"));
        command
            .args(["--backend", "headless", "--headless-size", "800x600", "--test-input", "--print-env", "--config"])
            .arg(&config_path)
            .env("XDG_RUNTIME_DIR", runtime.path())
            // A reload reads the person's own file from here.
            .env("XDG_CONFIG_HOME", runtime.path().join("config"))
            .env("BOSWAS_TEST_ROLE", role)
            .env("BOSWAS_TEST_OUT", runtime.path().join("helper.out"))
            .env_remove("WAYLAND_DISPLAY")
            .env_remove("WAYLAND_SOCKET")
            .env_remove("BOSWAS_LOG")
            .env_remove("DBUS_SESSION_BUS_ADDRESS")
            .stdout(Stdio::piped())
            .stderr(Stdio::from(log_file));
        for (name, value) in env {
            command.env(name, value);
        }
        let mut child = command.spawn().expect("the compositor starts");
        let mut stdout = BufReader::new(child.stdout.take().unwrap());
        let (mut display, mut control) = (String::new(), PathBuf::new());
        for _ in 0..2 {
            let mut line = String::new();
            stdout.read_line(&mut line).expect("the compositor prints its environment");
            match line.trim_end().split_once('=') {
                Some(("WAYLAND_DISPLAY", value)) => display = value.to_owned(),
                Some(("BOSWAS_COMPOSITOR_SOCKET", value)) => control = PathBuf::from(value),
                _ => panic!("unexpected line: {line}"),
            }
        }
        Self { child, _stdout: stdout, runtime, display, control }
    }

    fn wayland(&self) -> Connection {
        let stream = UnixStream::connect(self.runtime.path().join(&self.display)).expect("the Wayland socket");
        Connection::from_socket(stream).unwrap()
    }

    fn control(&self) -> Control {
        Control::connect(&self.control)
    }

    /// What the stand-in wrote down so far, line by line.
    fn heard(&self) -> Vec<String> {
        std::fs::read_to_string(self.runtime.path().join("helper.out")).unwrap_or_default().lines().map(str::to_owned).collect()
    }

    fn log(&self) -> String {
        std::fs::read_to_string(self.runtime.path().join("compositor.log")).unwrap_or_default()
    }

    /// Whether the compositor is still there (it answers).
    fn alive(&self) -> bool {
        self.control().call(json!({"cmd": "version"}))["data"]["name"] == "boswas-compositor"
    }

    /// Writes the person's own configuration file and has it read.
    fn settings(&self, text: &str) -> Value {
        let dir = self.runtime.path().join("config/boswas");
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("compositor.toml"), text).unwrap();
        self.control().ok(json!({"cmd": "reload-config"}))
    }

    /// Tells the stand-in to do something (see `im_helper`) and waits until
    /// it says it did.
    fn tell(&self, what: &str, content: &str) {
        let before = self.heard().iter().filter(|line| *line == &format!("did {what}")).count();
        std::fs::write(self.runtime.path().join(format!("im-{what}")), content).unwrap();
        wait_for(&format!("the stand-in to {what}"), || {
            (self.heard().iter().filter(|line| *line == &format!("did {what}")).count() > before).then_some(())
        });
    }

    /// Has the stand-in shell's on-screen keyboard send key events (evdev
    /// code, pressed) and waits until it has.
    fn osk(&self, keys: &[(u32, bool)]) {
        let file = self.runtime.path().join("osk-keys");
        let lines: String = keys.iter().map(|(code, pressed)| format!("{code} {}\n", u8::from(*pressed))).collect();
        std::fs::write(self.runtime.path().join("osk-keys.part"), lines).unwrap();
        std::fs::rename(self.runtime.path().join("osk-keys.part"), &file).unwrap();
        wait_for("the stand-in shell to type", || (!file.exists()).then_some(()));
        std::thread::sleep(Duration::from_millis(80));
    }

    fn osk_tap(&self, code: u32) {
        self.osk(&[(code, true), (code, false)]);
    }

    /// The stand-in's process IDs, in the order it was started.
    fn starts(&self) -> Vec<i32> {
        self.heard().iter().filter_map(|line| line.strip_prefix("started pid=")?.parse().ok()).collect()
    }
}

impl Drop for Compositor {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
        // A stand-in that outlives its compositor ends by itself (its
        // connection is gone); one that does not is not left behind.
        for pid in self.starts() {
            if let Some(pid) = rustix::process::Pid::from_raw(pid).filter(|_| pid > 1) {
                let _ = rustix::process::kill_process(pid, rustix::process::Signal::TERM);
            }
        }
    }
}

struct Control {
    reader: BufReader<UnixStream>,
}

impl Control {
    fn connect(path: &Path) -> Self {
        let stream = UnixStream::connect(path).expect("the control socket");
        stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
        Self { reader: BufReader::new(stream) }
    }

    fn call(&mut self, request: Value) -> Value {
        self.reader.get_mut().write_all((request.to_string() + "\n").as_bytes()).unwrap();
        let mut reply = String::new();
        self.reader.read_line(&mut reply).unwrap();
        serde_json::from_str(&reply).expect("a reply")
    }

    fn ok(&mut self, request: Value) -> Value {
        let reply = self.call(request.clone());
        assert_eq!(reply["ok"], true, "{request} -> {reply}");
        reply["data"].clone()
    }

    /// A full key stroke by evdev code.
    fn tap(&mut self, code: u32) {
        for pressed in [true, false] {
            self.ok(json!({"cmd": "key", "keycode": code, "pressed": pressed}));
        }
    }

    fn input_method(&mut self) -> Value {
        self.ok(json!({"cmd": "input-method"}))
    }
}

fn wait_for<T>(what: &str, mut probe: impl FnMut() -> Option<T>) -> T {
    let deadline = Instant::now() + Duration::from_secs(20);
    loop {
        if let Some(value) = probe() {
            return value;
        }
        assert!(Instant::now() < deadline, "timed out waiting for {what}");
        std::thread::sleep(Duration::from_millis(40));
    }
}

/// This test binary, run as a stand-in: `im_helper` or `osk_helper` below.
fn helper_command(helper: &str) -> String {
    let exe = std::env::current_exe().unwrap();
    format!("[{:?}, {helper:?}, \"--exact\", \"--ignored\", \"--nocapture\"]", exe.to_str().unwrap())
}

fn installed(program: &str) -> bool {
    std::env::var_os("PATH").is_some_and(|path| std::env::split_paths(&path).any(|dir| dir.join(program).is_file()))
}

const KEY_LEFTSHIFT: u32 = 42;
const KEY_SPACE: u32 = 57;
const KEY_LEFTMETA: u32 = 125;
const KEY_A: u32 = 30;
const KEY_S: u32 = 31;
const KEY_D: u32 = 32;
const KEY_F: u32 = 33;

// ---------------------------------------------------------------------------
// An application with a text field
// ---------------------------------------------------------------------------

#[derive(Default)]
struct App {
    configured: bool,
    has_keyboard: bool,
    /// Key strokes the window itself was sent, as (evdev code, pressed).
    keys: Vec<(u32, bool)>,
    /// Whether Shift is held, as the compositor says, and the keys other
    /// than Shift that were pressed while it was.
    shift: bool,
    shifted: Vec<u32>,
    /// The session's keymap.
    keymap: Option<(std::os::fd::OwnedFd, u32)>,
    /// The text field: what the compositor told it.
    entered: u32,
    left: u32,
    committed: String,
    preedit: String,
    done: u32,
}

impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for App {
    fn event(_: &mut Self, _: &wl_registry::WlRegistry, _: wl_registry::Event, _: &GlobalListContents, _: &Connection, _: &QueueHandle<Self>) {}
}

impl Dispatch<xdg_wm_base::XdgWmBase, ()> for App {
    fn event(_: &mut Self, base: &xdg_wm_base::XdgWmBase, event: xdg_wm_base::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_wm_base::Event::Ping { serial } = event {
            base.pong(serial);
        }
    }
}

impl Dispatch<xdg_surface::XdgSurface, ()> for App {
    fn event(state: &mut Self, surface: &xdg_surface::XdgSurface, event: xdg_surface::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_surface::Event::Configure { serial } = event {
            surface.ack_configure(serial);
            state.configured = true;
        }
    }
}

impl Dispatch<wl_seat::WlSeat, ()> for App {
    fn event(_: &mut Self, seat: &wl_seat::WlSeat, event: wl_seat::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        if let wl_seat::Event::Capabilities { capabilities: WEnum::Value(caps) } = event {
            if caps.contains(wl_seat::Capability::Keyboard) {
                seat.get_keyboard(qh, ());
            }
        }
    }
}

impl Dispatch<wl_keyboard::WlKeyboard, ()> for App {
    fn event(state: &mut Self, _: &wl_keyboard::WlKeyboard, event: wl_keyboard::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wl_keyboard::Event::Enter { .. } => state.has_keyboard = true,
            wl_keyboard::Event::Leave { .. } => state.has_keyboard = false,
            wl_keyboard::Event::Key { key, state: WEnum::Value(pressed), .. } => {
                let pressed = pressed == wl_keyboard::KeyState::Pressed;
                state.keys.push((key, pressed));
                if pressed && state.shift && key != KEY_LEFTSHIFT {
                    state.shifted.push(key);
                }
            }
            wl_keyboard::Event::Keymap { fd, size, .. } => state.keymap = Some((fd, size)),
            // Shift is the first modifier of every keymap.
            wl_keyboard::Event::Modifiers { mods_depressed, .. } => state.shift = mods_depressed & 1 != 0,
            _ => {}
        }
    }
}

impl Dispatch<ZwpTextInputV3, ()> for App {
    fn event(state: &mut Self, _: &ZwpTextInputV3, event: zwp_text_input_v3::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            zwp_text_input_v3::Event::Enter { .. } => state.entered += 1,
            zwp_text_input_v3::Event::Leave { .. } => state.left += 1,
            zwp_text_input_v3::Event::CommitString { text } => state.committed.push_str(&text.unwrap_or_default()),
            zwp_text_input_v3::Event::PreeditString { text, .. } => state.preedit = text.unwrap_or_default(),
            zwp_text_input_v3::Event::Done { .. } => state.done += 1,
            _ => {}
        }
    }
}

delegate_noop!(App: ignore wl_compositor::WlCompositor);
delegate_noop!(App: ignore wl_surface::WlSurface);
delegate_noop!(App: ignore wl_shm::WlShm);
delegate_noop!(App: ignore wl_shm_pool::WlShmPool);
delegate_noop!(App: ignore wl_buffer::WlBuffer);
delegate_noop!(App: ignore xdg_toplevel::XdgToplevel);
delegate_noop!(App: ignore ZwpTextInputManagerV3);

/// A window with the keyboard and one text field.
struct Window {
    queue: wayland_client::EventQueue<App>,
    app: App,
    field: ZwpTextInputV3,
}

impl Window {
    fn open(conn: &Connection, title: &str) -> Self {
        let (globals, mut queue) = registry_queue_init::<App>(conn).unwrap();
        let qh = queue.handle();
        let compositor: wl_compositor::WlCompositor = globals.bind(&qh, 1..=4, ()).unwrap();
        let shm: wl_shm::WlShm = globals.bind(&qh, 1..=1, ()).unwrap();
        let wm: xdg_wm_base::XdgWmBase = globals.bind(&qh, 1..=3, ()).unwrap();
        let seat: wl_seat::WlSeat = globals.bind(&qh, 1..=7, ()).unwrap();
        let fields: ZwpTextInputManagerV3 = globals.bind(&qh, 1..=1, ()).unwrap();
        let field = fields.get_text_input(&seat, &qh, ());
        let surface = compositor.create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let toplevel = xdg.get_toplevel(&qh, ());
        toplevel.set_title(title.into());
        toplevel.set_app_id("com.boswas.TextEditor".into());
        surface.commit();
        let mut app = App::default();
        while !app.configured {
            queue.blocking_dispatch(&mut app).unwrap();
        }
        let (w, h) = (300i32, 160i32);
        let file = tempfile::tempfile().unwrap();
        file.set_len((w * h * 4) as u64).unwrap();
        use std::os::fd::AsFd;
        let pool = shm.create_pool(file.as_fd(), w * h * 4, &qh, ());
        let buffer = pool.create_buffer(0, w, h, w * 4, wl_shm::Format::Argb8888, &qh, ());
        surface.attach(Some(&buffer), 0, 0);
        surface.commit();
        let mut window = Self { queue, app, field };
        window.until("the keyboard", |app| app.has_keyboard);
        // The objects live as long as the connection.
        std::mem::forget((toplevel, xdg, surface, buffer, pool, fields));
        window
    }

    fn until(&mut self, what: &str, done: impl Fn(&App) -> bool) {
        let deadline = Instant::now() + Duration::from_secs(20);
        while !done(&self.app) {
            assert!(Instant::now() < deadline, "timed out waiting for {what}");
            self.queue.roundtrip(&mut self.app).unwrap();
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    fn settle(&mut self) {
        for _ in 0..3 {
            self.queue.roundtrip(&mut self.app).unwrap();
            std::thread::sleep(Duration::from_millis(60));
        }
        self.queue.roundtrip(&mut self.app).unwrap();
    }

    /// The cursor is in a text field of this kind: the program asks for
    /// the input method, as a toolkit does.
    fn focus_field(&mut self, hint: ContentHint, purpose: ContentPurpose) {
        self.field.enable();
        self.field.set_content_type(hint, purpose);
        self.field.set_cursor_rectangle(12, 40, 2, 16);
        self.field.commit();
        self.settle();
    }

    /// The cursor left every text field.
    fn leave_field(&mut self) {
        self.field.disable();
        self.field.commit();
        self.settle();
    }
}

const TEXT: ContentHint = ContentHint::None;

// ---------------------------------------------------------------------------
// The tests
// ---------------------------------------------------------------------------

/// The key strokes the stand-in was handed after the first `skip` lines of
/// what it wrote down.
fn keys_heard(heard: &[String], skip: usize) -> Vec<String> {
    heard.iter().skip(skip).filter(|line| line.starts_with("key ")).cloned().collect()
}

#[test]
fn the_input_method_runs_only_for_a_person_who_turned_it_on() {
    let compositor = Compositor::start(&format!("{BASE}{OFF}"), "im");
    let mut control = compositor.control();
    // Not turned on: not started, though the system names a program.
    std::thread::sleep(Duration::from_millis(2500));
    assert!(compositor.starts().is_empty(), "{:?}", compositor.heard());
    let state = control.input_method();
    assert_eq!((state["available"].clone(), state["enabled"].clone(), state["running"].clone()), (json!(true), json!(false), json!(false)), "{state}");

    // The person turns it on in their own file; the program stays the
    // system's, whatever that file names.
    let reply = compositor.settings("[input_method]\nenabled = true\ncommand = [\"/bin/false\"]\n");
    assert!(reply["warnings"].to_string().contains("[input_method] command is ignored"), "{reply}");
    wait_for("the input method to start", || (compositor.starts().len() == 1).then_some(()));
    let state = control.input_method();
    assert_eq!((state["enabled"].clone(), state["running"].clone(), state["problem"].clone()), (json!(true), json!(true), Value::Null), "{state}");
    let first = compositor.starts()[0];
    assert!(Path::new(&format!("/proc/{first}")).exists());
    // A reload that changes nothing about it leaves it running.
    compositor.settings("[input_method]\nenabled = true\n[keyboard]\nrepeat_rate = 20\n");
    std::thread::sleep(Duration::from_millis(1500));
    assert_eq!(compositor.starts(), [first], "not started twice");

    // Turned off: stopped, in the running session.
    compositor.settings("[input_method]\nenabled = false\n");
    wait_for("the input method to end", || (!Path::new(&format!("/proc/{first}/exe")).exists() || is_zombie(first)).then_some(()));
    assert_eq!(control.input_method()["running"], false);
    std::thread::sleep(Duration::from_millis(2500));
    assert_eq!(compositor.starts().len(), 1, "it is not started again by itself");

    // And on again: a new one.
    compositor.settings("[input_method]\nenabled = true\n");
    wait_for("the input method to start again", || (compositor.starts().len() == 2).then_some(()));
    assert_eq!(control.input_method()["running"], true);
    let log = compositor.log();
    assert_eq!(log.matches("started the input method").count(), 2, "{log}");
    assert_eq!(log.matches("stopped the input method").count(), 1, "{log}");
    assert!(!log.contains("ended by itself"), "a stop is not a crash: {log}");
}

/// Whether a process has ended and only waits to be collected.
fn is_zombie(pid: i32) -> bool {
    std::fs::read_to_string(format!("/proc/{pid}/stat")).is_ok_and(|stat| stat.rsplit(')').next().is_some_and(|rest| rest.trim_start().starts_with('Z')))
}

#[test]
fn the_input_method_gets_its_two_protocols_boswas_tools_and_no_control_connection() {
    // The trust policy as shipped: only what the compositor starts itself
    // is offered anything privileged.
    let config = format!("[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\n{ON}");
    let compositor = Compositor::start(&config, "im");
    let heard = wait_for("the stand-in's report", || Some(compositor.heard()).filter(|heard| heard.iter().any(|line| line == "ready")));
    for interface in ["zwp_input_method_manager_v2", "zwp_virtual_keyboard_manager_v1"] {
        assert!(heard.contains(&format!("global {interface}")), "{interface} is not offered to the input method: {heard:?}");
    }
    for interface in ["zwlr_layer_shell_v1", "ext_session_lock_manager_v1", "ext_foreign_toplevel_list_v1", "zwlr_data_control_manager_v1"] {
        assert!(!heard.contains(&format!("global {interface}")), "{interface} is offered to the input method: {heard:?}");
    }
    assert!(heard.contains(&"control=none".to_owned()), "no control connection is handed over: {heard:?}");
    assert!(heard.contains(&"tools=/usr/libexec/boswas/input-method".to_owned()), "{heard:?}");
    // An ordinary program is offered neither protocol: a copy of the input
    // method started from anywhere else reads nothing.
    let conn = compositor.wayland();
    let (globals, _queue) = registry_queue_init::<App>(&conn).unwrap();
    let offered: Vec<String> = globals.contents().with_list(|list| list.iter().map(|g| g.interface.clone()).collect());
    assert!(offered.contains(&"zwp_text_input_manager_v3".to_owned()), "text input is for every program: {offered:?}");
    for interface in ["zwp_input_method_manager_v2", "zwp_virtual_keyboard_manager_v1"] {
        assert!(!offered.contains(&interface.to_owned()), "{interface} is offered to an ordinary program");
    }
}

#[test]
fn no_input_method_is_started_on_the_login_screen() {
    let started = |greeter: &str| {
        let script = "echo started >> \\\"$BOSWAS_TEST_OUT\\\"; exec sleep 30";
        let config = format!(
            "[shell]\ncommand = [\"/bin/sh\", \"-c\", \"exec sleep 30\"{greeter}]\n[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\n[input_method]\nenabled = true\ncommand = [\"/bin/sh\", \"-c\", \"{script}\"]\n"
        );
        let compositor = Compositor::start(&config, "none");
        std::thread::sleep(Duration::from_millis(3000));
        let state = compositor.control().input_method();
        (compositor.heard().len(), state, compositor.log())
    };
    // In a session, with the same settings, it is started.
    let (starts, state, log) = started("");
    assert_eq!(starts, 1, "{log}");
    assert_eq!((state["available"].clone(), state["running"].clone()), (json!(true), json!(true)));
    // On the login screen it is not, though turned on and named.
    let (starts, state, log) = started(", \"--greeter\"");
    assert_eq!(starts, 0, "{log}");
    assert_eq!((state["available"].clone(), state["running"].clone()), (json!(false), json!(false)), "{state}");
    assert!(!log.contains("input method"), "it is not even tried: {log}");
}

#[test]
fn a_locked_session_gives_the_input_method_no_key() {
    let compositor = Compositor::start(&format!("{BASE}{ON}"), "im");
    wait_for("the stand-in", || compositor.heard().iter().any(|line| line == "ready").then_some(()));
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let mut window = Window::open(&conn, "Notes");
    window.focus_field(TEXT, ContentPurpose::Normal);
    wait_for("the input method to be turned on", || compositor.heard().iter().any(|line| line == "activate").then_some(()));
    compositor.tell("grab", "");

    // The control: unlocked, with a text field in use, the stand-in is
    // handed the keys (and the window is not).
    let before = compositor.heard().len();
    control.tap(KEY_A);
    wait_for("the key", || (keys_heard(&compositor.heard(), before).len() == 2).then_some(()));
    assert_eq!(keys_heard(&compositor.heard(), before), [format!("key {KEY_A} 1"), format!("key {KEY_A} 0")]);
    window.settle();
    assert!(window.app.keys.is_empty(), "the input method had the keyboard: {:?}", window.app.keys);

    // Locked: the input method is told it is off, and no key reaches it.
    control.ok(json!({"cmd": "lock"}));
    assert_eq!(control.ok(json!({"cmd": "version"}))["locked"], true);
    let locked_at = compositor.heard().len();
    for code in [KEY_S, KEY_D, KEY_F] {
        control.tap(code);
    }
    // It takes the keyboard again while the session is locked, and again
    // after the first key: still nothing.
    compositor.tell("grab", "");
    control.tap(KEY_S);
    compositor.tell("grab", "");
    for code in [KEY_D, KEY_F, KEY_A] {
        control.tap(code);
    }
    std::thread::sleep(Duration::from_millis(400));
    let heard = compositor.heard();
    assert!(keys_heard(&heard, locked_at).is_empty(), "keys reached the input method while locked: {:?}", &heard[locked_at..]);
    assert!(
        !heard.iter().skip(locked_at).any(|line| line == "activate" || line.starts_with("content_type") || line.starts_with("surrounding")),
        "the input method was told of a text field while locked: {:?}",
        &heard[locked_at..]
    );
    assert!(heard.iter().skip(before).any(|line| line == "deactivate"), "it was turned off when the session locked: {heard:?}");

    // Nor can it type: what its virtual keyboard sends while locked is
    // dropped. (Unlocked it types, as the next test shows.)
    window.app.keys.clear();
    compositor.tell("type", &KEY_F.to_string());
    compositor.tell("say", "secret");
    window.settle();
    assert!(window.app.keys.is_empty(), "{:?}", window.app.keys);
    assert_eq!(window.app.committed, "", "nothing is written anywhere while locked");
    assert!(compositor.alive(), "{}", compositor.log());
}

#[test]
fn a_password_field_does_not_turn_the_input_method_on_and_gives_it_no_key() {
    let compositor = Compositor::start(&format!("{BASE}{ON}"), "im");
    wait_for("the stand-in", || compositor.heard().iter().any(|line| line == "ready").then_some(()));
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let mut window = Window::open(&conn, "Sign in");

    // A window with no text field in use: the input method holds on to the
    // keyboard anyway, and the keys go to the window all the same.
    compositor.tell("grab", "");
    let start = compositor.heard().len();
    control.tap(KEY_A);
    window.until("the key", |app| app.keys.len() == 2);
    assert!(keys_heard(&compositor.heard(), start).is_empty(), "{:?}", compositor.heard());

    // Password fields as the toolkits describe them: Qt (the text is
    // hidden), GTK (the purpose), a PIN.
    for (hint, purpose) in [
        (ContentHint::HiddenText | ContentHint::SensitiveData, ContentPurpose::Normal),
        (ContentHint::None, ContentPurpose::Password),
        (ContentHint::None, ContentPurpose::Pin),
    ] {
        let before = compositor.heard().len();
        window.app.keys.clear();
        window.focus_field(hint, purpose);
        // It takes the keyboard unasked, twice.
        compositor.tell("grab", "");
        control.tap(KEY_S);
        compositor.tell("grab", "");
        control.tap(KEY_D);
        window.until("the keys", |app| app.keys.len() == 4);
        assert_eq!(window.app.keys, [(KEY_S, true), (KEY_S, false), (KEY_D, true), (KEY_D, false)], "the field gets its keys as without an input method");
        let heard = compositor.heard();
        let told: Vec<&String> = heard.iter().skip(before).filter(|line| !line.starts_with("did ")).collect();
        assert!(told.is_empty(), "{hint:?} {purpose:?}: the input method was told {told:?}");
        window.leave_field();
    }

    // An ordinary text field in the same window turns it on, and then it
    // is handed the keys; what it writes arrives in the field.
    let before = compositor.heard().len();
    window.app.keys.clear();
    window.focus_field(TEXT, ContentPurpose::Normal);
    wait_for("activate", || compositor.heard().iter().skip(before).any(|line| line == "activate").then_some(()));
    assert!(compositor.heard().iter().skip(before).any(|line| line == "content_type 0 0"), "{:?}", compositor.heard());
    compositor.tell("grab", "");
    control.tap(KEY_F);
    wait_for("the key", || (keys_heard(&compositor.heard(), before).len() == 2).then_some(()));
    compositor.tell("say", "नमस्ते");
    window.until("the text", |app| app.committed == "नमस्ते");
    // And it types a key itself (what fcitx5 does with a key it does not use).
    compositor.tell("type", &KEY_A.to_string());
    window.until("the typed key", |app| app.keys.len() == 2);
    assert_eq!(window.app.keys, [(KEY_A, true), (KEY_A, false)], "only what the input method typed: {:?}", window.app.keys);

    // The cursor goes on to a password field (one text-input object for the
    // window, as Qt has): off again, at once, without the field being left.
    let before = compositor.heard().len();
    window.app.keys.clear();
    window.focus_field(ContentHint::HiddenText | ContentHint::SensitiveData, ContentPurpose::Normal);
    control.tap(KEY_S);
    window.until("the key", |app| app.keys.len() == 2);
    let heard = compositor.heard();
    assert!(heard.iter().skip(before).any(|line| line == "deactivate"), "{heard:?}");
    assert!(keys_heard(&heard, before).is_empty(), "{:?}", &heard[before..]);
    assert!(!heard.iter().skip(before).any(|line| line.starts_with("content_type")), "{:?}", &heard[before..]);

    // A program that sends values the protocol does not have is ignored,
    // not the end of the session.
    window.field.enable();
    window.field.set_content_type(ContentHint::None, ContentPurpose::Normal);
    window.settle();
    send_unknown_content_purpose(&conn, &window.field);
    window.field.commit();
    window.settle();
    assert!(compositor.alive(), "{}", compositor.log());
    assert_eq!(control.ok(json!({"cmd": "version"}))["name"], "boswas-compositor");
}

/// `set_content_type` with a purpose the protocol does not define, written
/// as the raw request (the typed interface cannot send one).
fn send_unknown_content_purpose(conn: &Connection, field: &ZwpTextInputV3) {
    use wayland_client::{backend::protocol::{Argument, Message}, Proxy};
    let message = Message { sender_id: field.id(), opcode: 5, args: [Argument::Uint(0), Argument::Uint(9999)].into_iter().collect() };
    conn.backend().send_request(message, None, None).expect("the request is sent");
    conn.flush().unwrap();
}

#[test]
fn a_window_that_had_the_keyboard_before_the_input_method_started_gets_it() {
    let compositor = Compositor::start(&format!("{BASE}{OFF}"), "im");
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let mut window = Window::open(&conn, "Notes");
    // Without an input method the field is not told anything, and the keys
    // are the window's.
    window.focus_field(TEXT, ContentPurpose::Normal);
    assert_eq!(window.app.entered, 0);
    control.tap(KEY_A);
    window.until("the key", |app| app.keys.len() == 2);

    // The person turns the input method on while the window has the
    // keyboard: the window's text field is told, and asks for it.
    compositor.settings("[input_method]\nenabled = true\n");
    wait_for("the stand-in", || compositor.heard().iter().any(|line| line == "ready").then_some(()));
    window.until("the text field to be told", |app| app.entered == 1);
    window.focus_field(TEXT, ContentPurpose::Normal);
    wait_for("activate", || compositor.heard().iter().any(|line| line == "activate").then_some(()));
    compositor.tell("grab", "");
    let before = compositor.heard().len();
    window.app.keys.clear();
    control.tap(KEY_S);
    wait_for("the key", || (keys_heard(&compositor.heard(), before).len() == 2).then_some(()));

    // Turned off again: cut off at once; the field is told, and the keys
    // are the window's again.
    compositor.settings("[input_method]\nenabled = false\n");
    window.until("the text field to be told", |app| app.left >= 1);
    window.app.keys.clear();
    control.tap(KEY_D);
    window.until("the key", |app| app.keys.len() == 2);
    assert_eq!(window.app.keys, [(KEY_D, true), (KEY_D, false)]);
}

#[test]
fn an_input_method_that_ends_is_started_again_and_one_that_keeps_ending_is_given_up() {
    // It ends once (a crash): started again, and then it stays.
    let compositor = Compositor::start(&format!("{BASE}{ON}"), "im-die-once");
    wait_for("the second start", || (compositor.starts().len() == 2).then_some(()));
    std::thread::sleep(Duration::from_millis(2500));
    assert_eq!(compositor.starts().len(), 2, "{}", compositor.log());
    let mut control = compositor.control();
    assert_eq!(control.input_method()["running"], true);
    let log = compositor.log();
    assert_eq!(log.matches("the input method ended by itself").count(), 1, "{log}");
    drop(compositor);

    // It ends every time: three starts, then no more, and the log says so
    // once. The session goes on.
    let compositor = Compositor::start(&format!("{BASE}{ON}"), "im-die");
    wait_for("the input method to be given up", || compositor.log().contains("it is not started again until").then_some(()));
    let starts = compositor.starts().len();
    assert_eq!(starts, 3, "{}", compositor.log());
    std::thread::sleep(Duration::from_millis(4000));
    assert_eq!(compositor.starts().len(), 3, "it is not tried a fourth time");
    let log = compositor.log();
    assert_eq!(log.matches("ended 3 times in a row right after it started; it is not started again").count(), 1, "{log}");
    assert!(!log.contains(" ERROR "), "{log}");
    let mut control = compositor.control();
    let state = control.input_method();
    assert_eq!((state["enabled"].clone(), state["running"].clone()), (json!(true), json!(false)), "{state}");
    assert!(state["problem"].as_str().is_some_and(|problem| problem.contains("3 times")), "{state}");
    // Off and on again in Settings is a new start: three more tries.
    compositor.settings("[input_method]\nenabled = false\n");
    compositor.settings("[input_method]\nenabled = true\n");
    wait_for("three more tries", || (compositor.starts().len() == 6).then_some(()));
    assert!(compositor.alive(), "the session goes on");
}

#[test]
fn an_input_method_that_is_not_installed_is_said_once() {
    let config = format!("{BASE}[input_method]\nenabled = true\ncommand = [\"/nonexistent/fcitx5\", \"-r\"]\n");
    let compositor = Compositor::start(&config, "none");
    std::thread::sleep(Duration::from_millis(4500));
    let log = compositor.log();
    assert_eq!(log.matches("/nonexistent/fcitx5").count(), 1, "one line, not one a second: {log}");
    assert!(log.contains("is not installed"), "{log}");
    assert!(!log.contains(" ERROR "), "{log}");
    let mut control = compositor.control();
    let state = control.input_method();
    assert_eq!((state["available"].clone(), state["enabled"].clone(), state["running"].clone()), (json!(false), json!(true), json!(false)), "{state}");
    // Other settings changing does not try again (nor say it again).
    compositor.settings("[input_method]\nenabled = true\n[keyboard]\nrepeat_rate = 25\n");
    std::thread::sleep(Duration::from_millis(1500));
    assert_eq!(compositor.log().matches("/nonexistent/fcitx5").count(), 1);
    // An administrator who names no program: nothing to turn on, nothing said.
    let compositor = Compositor::start(&format!("{BASE}[input_method]\nenabled = true\ncommand = []\n"), "none");
    std::thread::sleep(Duration::from_millis(2000));
    assert!(!compositor.log().contains("input method"), "{}", compositor.log());
    assert_eq!(compositor.control().input_method()["available"], false);
}

// ---------------------------------------------------------------------------
// The real fcitx5
// ---------------------------------------------------------------------------

/// A session bus of its own for fcitx5 (it starts without one, but says so
/// at length).
struct Bus {
    child: Child,
    address: String,
}

impl Bus {
    fn start(dir: &Path) -> Self {
        let socket = dir.join("bus");
        let mut child = Command::new("dbus-daemon")
            .args(["--session", "--nofork", "--nopidfile", "--print-address=1"])
            .arg(format!("--address=unix:path={}", socket.display()))
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .expect("dbus-daemon starts");
        let mut address = String::new();
        BufReader::new(child.stdout.take().unwrap()).read_line(&mut address).unwrap();
        Self { child, address: address.trim().to_owned() }
    }
}

impl Drop for Bus {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// Evdev codes of the letters of "namaste" and the space bar.
const NAMASTE: [u32; 8] = [49, 30, 50, 30, 31, 20, 18, 57];

#[test]
fn the_real_fcitx5_types_hindi_and_is_not_handed_a_password() {
    let fcitx5 = Path::new("/usr/bin/fcitx5");
    let table = Path::new("/usr/share/m17n/hi-itrans.mim");
    if !fcitx5.is_file() || !table.is_file() || !installed("dbus-daemon") {
        eprintln!("fcitx5 with m17n's tables (and dbus-daemon) is not installed: skipped");
        return;
    }
    // A home of its own.
    let home = tempfile::Builder::new().prefix("bwhome").tempdir_in("/tmp").unwrap();
    let bus = Bus::start(home.path());
    // fcitx5 as the shipped configuration starts it, with its Wayland
    // messages written down: every key it is handed is a line there.
    let shipped: toml::Table = include_str!("../../../config/compositor.toml").parse().unwrap();
    let arguments: Vec<String> = shipped["input_method"]["command"].as_array().unwrap().iter().skip(1).map(|a| a.as_str().unwrap().to_owned()).collect();
    let trace = home.path().join("fcitx5.trace");
    let script = home.path().join("im.sh");
    let quoted: Vec<String> = arguments.iter().map(|a| format!("'{a}'")).collect();
    std::fs::write(&script, format!("#!/bin/sh\nexport WAYLAND_DEBUG=1\nexec /usr/bin/fcitx5 {} 2>>'{}'\n", quoted.join(" "), trace.display())).unwrap();
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&script, std::fs::Permissions::from_mode(0o755)).unwrap();
    let settings = format!("{SHELL}[input_method]\ncommand = [\"{}\"]\n", script.display());
    let address = PathBuf::from(&bus.address);
    let compositor = Compositor::start_in(&settings, "none", &[("HOME", home.path()), ("DBUS_SESSION_BUS_ADDRESS", &address)]);
    // The person's list of input methods, as Settings writes it, with Hindi
    // (by sound) as the one in use; then the switch.
    let config = compositor.runtime.path().join("config/fcitx5");
    std::fs::create_dir_all(&config).unwrap();
    std::fs::write(
        config.join("profile"),
        "[Groups/0]\nName=Default\nDefault Layout=us\nDefaultIM=m17n_hi_itrans\n\n[Groups/0/Items/0]\nName=keyboard-us\nLayout=\n\n[Groups/0/Items/1]\nName=m17n_hi_itrans\nLayout=\n\n[GroupOrder]\n0=Default\n",
    )
    .unwrap();
    std::fs::write(config.join("config"), "[Behavior]\nActiveByDefault=True\n").unwrap();
    compositor.settings("[input_method]\nenabled = true\n");
    let keys_handed = || {
        std::fs::read_to_string(&trace).unwrap_or_default().lines().filter(|line| line.contains("zwp_input_method_keyboard_grab_v2") && line.contains(".key(")).count()
    };
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let mut window = Window::open(&conn, "Notes");
    wait_for("fcitx5", || {
        window.queue.roundtrip(&mut window.app).unwrap();
        (window.app.entered >= 1).then_some(())
    });

    // A password field first, as Qt describes one: fcitx5 is not turned on
    // and is handed nothing; the field gets the keys themselves.
    window.focus_field(ContentHint::HiddenText | ContentHint::SensitiveData, ContentPurpose::Normal);
    for code in NAMASTE {
        control.tap(code);
    }
    window.until("the password's keys", |app| app.keys.len() == 16);
    std::thread::sleep(Duration::from_millis(500));
    assert_eq!(keys_handed(), 0, "fcitx5 was handed keys of a password field");
    assert_eq!(window.app.committed, "", "and wrote nothing into it");
    window.leave_field();

    // A text field: the same keys arrive as Hindi.
    window.app.keys.clear();
    window.focus_field(TEXT, ContentPurpose::Normal);
    for code in NAMASTE {
        control.tap(code);
        std::thread::sleep(Duration::from_millis(30));
    }
    wait_for("the Hindi text", || {
        window.queue.roundtrip(&mut window.app).unwrap();
        window.app.committed.starts_with("नमस्ते").then_some(())
    });
    assert_eq!(window.app.committed.trim_end(), "नमस्ते");
    assert_eq!(keys_handed(), 16, "every key stroke went to fcitx5, and only those");
    // The window itself is sent no letter as a key press (fcitx5 passes on
    // the releases of the keys it used, and the space bar it had no use for).
    let letters: Vec<(u32, bool)> = window.app.keys.iter().copied().filter(|(code, pressed)| *code != 57 && *pressed).collect();
    assert!(letters.is_empty(), "the window was sent letters as keys: {:?}", window.app.keys);

    // The same keys from the shell's on-screen keyboard: fcitx5 is handed
    // them as it is handed a real keyboard's, and the word is there twice.
    wait_for("the stand-in shell", || compositor.heard().iter().any(|line| line == "osk ready").then_some(()));
    for code in NAMASTE {
        compositor.osk_tap(code);
    }
    wait_for("the Hindi text from the on-screen keyboard", || {
        window.queue.roundtrip(&mut window.app).unwrap();
        (window.app.committed.matches("नमस्ते").count() == 2).then_some(())
    });
    assert_eq!(keys_handed(), 32, "the on-screen keyboard's keys went to fcitx5");

    // Locked: nothing more reaches it, from the keyboard or from the
    // on-screen keyboard.
    control.ok(json!({"cmd": "lock"}));
    for code in NAMASTE {
        control.tap(code);
    }
    compositor.osk_tap(NAMASTE[0]);
    std::thread::sleep(Duration::from_millis(500));
    assert_eq!(keys_handed(), 32, "fcitx5 was handed keys while the session was locked");

    // Turned off: it ends, and none is left running.
    let pid = wait_for("fcitx5's process", || find_process(&script));
    compositor.settings("[input_method]\nenabled = false\n");
    wait_for("fcitx5 to end", || (!Path::new(&format!("/proc/{pid}")).exists() || is_zombie(pid)).then_some(()));
    drop(compositor);
    drop(bus);
}

// ---------------------------------------------------------------------------
// The shell's on-screen keyboard
// ---------------------------------------------------------------------------

#[test]
fn the_on_screen_keyboard_types_as_the_sessions_keyboard_and_only_the_shell_has_it() {
    let compositor = Compositor::start(SHELL, "none");
    wait_for("the stand-in shell", || compositor.heard().iter().any(|line| line == "osk ready").then_some(()));
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let mut window = Window::open(&conn, "Notes");
    // (Asked on a connection of its own: one that subscribed is sent events.)
    let layout = || compositor.control().ok(json!({"cmd": "subscribe"}))["layout"]["active"].as_u64();
    assert_eq!(layout(), Some(0));

    // A key: the window that has the keyboard is sent it, with Shift held
    // as a real Shift key is.
    compositor.osk(&[(KEY_LEFTSHIFT, true), (KEY_A, true), (KEY_LEFTSHIFT, false), (KEY_A, false)]);
    window.until("the keys", |app| app.keys.len() == 4);
    assert_eq!(window.app.keys, [(KEY_LEFTSHIFT, true), (KEY_A, true), (KEY_LEFTSHIFT, false), (KEY_A, false)]);
    assert_eq!(window.app.shifted, [KEY_A], "Shift was held when the letter came");

    // A shortcut of the compositor: Super+Space is the next layout, and
    // the window is not sent the space.
    window.app.keys.clear();
    compositor.osk(&[(KEY_LEFTMETA, true), (KEY_SPACE, true), (KEY_LEFTMETA, false), (KEY_SPACE, false)]);
    wait_for("the next layout", || (layout() == Some(1)).then_some(()));
    window.settle();
    assert!(!window.app.keys.contains(&(KEY_SPACE, true)), "the shortcut's key went to the window: {:?}", window.app.keys);

    // A program that is not the shell: with the developer's setting that
    // offers every program the privileged protocols it gets a virtual
    // keyboard, but not the shell's: its keys go to the window as they
    // are and run no shortcut.
    {
        let (globals, mut queue) = registry_queue_init::<StandIn>(&conn).unwrap();
        let qh = queue.handle();
        let mut state = StandIn { out: compositor.runtime.path().join("other.out"), keymap: None, done: 0 };
        let seat: wl_seat::WlSeat = globals.bind(&qh, 1..=7, ()).unwrap();
        let keyboards: ZwpVirtualKeyboardManagerV1 = globals.bind(&qh, 1..=1, ()).unwrap();
        let keyboard = keyboards.create_virtual_keyboard(&seat, &qh, ());
        // The session's keymap, as the window was sent it.
        let (keymap, size) = window.app.keymap.as_ref().expect("the keymap");
        use std::os::fd::AsFd;
        keyboard.keymap(1, keymap.as_fd(), *size);
        for (code, pressed) in [(KEY_LEFTMETA, 1), (KEY_SPACE, 1), (KEY_SPACE, 0), (KEY_LEFTMETA, 0)] {
            keyboard.key(1, code, pressed);
        }
        queue.roundtrip(&mut state).unwrap();
        std::thread::sleep(Duration::from_millis(300));
        assert_eq!(layout(), Some(1), "a program's virtual keyboard ran the compositor's shortcut");
        keyboard.destroy();
        queue.roundtrip(&mut state).unwrap();
    }

    // A key the on-screen keyboard holds is let go when it goes away (the
    // shell ended): the window is told, and nothing stays held.
    window.settle();
    window.app.keys.clear();
    compositor.osk(&[(KEY_LEFTSHIFT, true)]);
    window.until("Shift", |app| app.keys == [(KEY_LEFTSHIFT, true)]);
    std::fs::write(compositor.runtime.path().join("osk-quit"), "").unwrap();
    window.until("Shift to be let go", |app| app.keys == [(KEY_LEFTSHIFT, true), (KEY_LEFTSHIFT, false)]);
    control.tap(KEY_A);
    window.until("a letter", |app| app.keys.len() == 4);
    assert_eq!(window.app.shifted, [KEY_A], "no Shift is held after the on-screen keyboard went");
    assert!(compositor.alive(), "{}", compositor.log());
}

#[test]
fn a_program_is_not_offered_a_virtual_keyboard() {
    // The shipped policy: the privileged protocols are for the programs
    // the compositor starts itself.
    let compositor = Compositor::start(&SHELL.replace("privileged_protocols = \"all\"\n", ""), "none");
    wait_for("the stand-in shell", || compositor.heard().iter().any(|line| line == "osk ready").then_some(()));
    let conn = compositor.wayland();
    let (globals, _queue) = registry_queue_init::<StandIn>(&conn).unwrap();
    let offered: Vec<String> = globals.contents().with_list(|list| list.iter().map(|g| g.interface.clone()).collect());
    assert!(offered.iter().any(|name| name == "wl_seat"));
    for name in ["zwp_virtual_keyboard_manager_v1", "zwp_input_method_manager_v2"] {
        assert!(!offered.iter().any(|offer| offer == name), "{name} is offered to any program");
    }
}

#[test]
fn the_on_screen_keyboard_reaches_the_input_method_and_nothing_while_locked() {
    let compositor = Compositor::start(&format!("{SHELL}{ON}"), "im");
    wait_for("the stand-ins", || {
        let heard = compositor.heard();
        (heard.iter().any(|line| line == "ready") && heard.iter().any(|line| line == "osk ready")).then_some(())
    });
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let mut window = Window::open(&conn, "Notes");
    window.focus_field(TEXT, ContentPurpose::Normal);
    wait_for("the input method to be turned on", || compositor.heard().iter().any(|line| line == "activate").then_some(()));
    compositor.tell("grab", "");

    // A text field in use: the input method is handed the on-screen
    // keyboard's key, as it is handed a real one's, and the window is not.
    let before = compositor.heard().len();
    compositor.osk_tap(KEY_A);
    wait_for("the key", || (keys_heard(&compositor.heard(), before).len() == 2).then_some(()));
    assert_eq!(keys_heard(&compositor.heard(), before), [format!("key {KEY_A} 1"), format!("key {KEY_A} 0")]);
    window.settle();
    assert!(window.app.keys.is_empty(), "the input method had the keyboard: {:?}", window.app.keys);

    // A password field: the key goes to the field, not to the input
    // method.
    window.leave_field();
    window.focus_field(ContentHint::HiddenText | ContentHint::SensitiveData, ContentPurpose::Password);
    window.settle();
    let before = compositor.heard().len();
    compositor.osk_tap(KEY_S);
    window.until("the password's key", |app| app.keys == [(KEY_S, true), (KEY_S, false)]);
    assert!(keys_heard(&compositor.heard(), before).is_empty(), "the input method was handed a password's key");
    window.leave_field();

    // Shift is held on the on-screen keyboard when the session is locked:
    // it is let go as the lock begins, and what the on-screen keyboard
    // sends after that arrives nowhere.
    window.settle();
    window.app.keys.clear();
    compositor.osk(&[(KEY_LEFTSHIFT, true)]);
    window.until("Shift", |app| app.keys == [(KEY_LEFTSHIFT, true)]);
    control.ok(json!({"cmd": "lock"}));
    assert_eq!(control.ok(json!({"cmd": "version"}))["locked"], true);
    window.until("Shift to be let go", |app| app.keys == [(KEY_LEFTSHIFT, true), (KEY_LEFTSHIFT, false)]);
    let locked_at = compositor.heard().len();
    compositor.osk(&[(KEY_D, true), (KEY_D, false), (KEY_LEFTMETA, true), (KEY_SPACE, true), (KEY_SPACE, false), (KEY_LEFTMETA, false), (KEY_LEFTSHIFT, false)]);
    std::thread::sleep(Duration::from_millis(400));
    window.settle();
    assert_eq!(window.app.keys.len(), 2, "a key of the on-screen keyboard arrived while locked: {:?}", window.app.keys);
    assert!(keys_heard(&compositor.heard(), locked_at).is_empty());
    assert_eq!(compositor.control().ok(json!({"cmd": "subscribe"}))["layout"]["active"], 0, "a shortcut ran while locked");
    assert!(compositor.alive(), "{}", compositor.log());
}

/// The process that runs `fcitx5` started by `script` (it was exec'd from
/// it, so it has the script's process ID; found by its trace file's name
/// in the environment being impossible, by its parent's command line not
/// being available either: by the open trace file).
fn find_process(script: &Path) -> Option<i32> {
    let trace = script.with_file_name("fcitx5.trace");
    for entry in std::fs::read_dir("/proc").ok()?.flatten() {
        let Ok(pid) = entry.file_name().to_string_lossy().parse::<i32>() else {
            continue;
        };
        if std::fs::read_link(format!("/proc/{pid}/exe")).is_ok_and(|exe| exe.ends_with("fcitx5"))
            && std::fs::read_link(format!("/proc/{pid}/fd/2")).is_ok_and(|err| err == trace)
        {
            return Some(pid);
        }
    }
    None
}

// ---------------------------------------------------------------------------
// The stand-in input method
// ---------------------------------------------------------------------------

struct StandIn {
    out: PathBuf,
    /// The keymap the compositor sent with the keyboard grab.
    keymap: Option<(std::os::fd::OwnedFd, u32)>,
    done: u32,
}

impl StandIn {
    fn report(&self, line: &str) {
        let mut file = std::fs::OpenOptions::new().create(true).append(true).open(&self.out).unwrap();
        // In one piece: the stand-in for the shell and the one for the
        // input method write to the same file at the same time.
        file.write_all(format!("{line}\n").as_bytes()).unwrap();
    }
}

impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for StandIn {
    fn event(_: &mut Self, _: &wl_registry::WlRegistry, _: wl_registry::Event, _: &GlobalListContents, _: &Connection, _: &QueueHandle<Self>) {}
}

impl Dispatch<ZwpInputMethodV2, ()> for StandIn {
    fn event(state: &mut Self, _: &ZwpInputMethodV2, event: zwp_input_method_v2::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            zwp_input_method_v2::Event::Activate => state.report("activate"),
            zwp_input_method_v2::Event::Deactivate => state.report("deactivate"),
            zwp_input_method_v2::Event::SurroundingText { text, .. } => state.report(&format!("surrounding {text}")),
            zwp_input_method_v2::Event::TextChangeCause { .. } => state.report("text_change_cause"),
            zwp_input_method_v2::Event::ContentType { hint, purpose } => {
                let hint = match hint {
                    WEnum::Value(hint) => hint.bits(),
                    WEnum::Unknown(bits) => bits,
                };
                let purpose = match purpose {
                    WEnum::Value(purpose) => u32::from(purpose),
                    WEnum::Unknown(value) => value,
                };
                state.report(&format!("content_type {hint} {purpose}"));
            }
            zwp_input_method_v2::Event::Done => {
                state.done += 1;
                state.report("done");
            }
            zwp_input_method_v2::Event::Unavailable => state.report("unavailable"),
            _ => {}
        }
    }
}

impl Dispatch<ZwpInputMethodKeyboardGrabV2, ()> for StandIn {
    fn event(state: &mut Self, _: &ZwpInputMethodKeyboardGrabV2, event: zwp_input_method_keyboard_grab_v2::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            zwp_input_method_keyboard_grab_v2::Event::Keymap { fd, size, .. } => state.keymap = Some((fd, size)),
            zwp_input_method_keyboard_grab_v2::Event::Key { key, state: pressed, .. } => {
                let pressed = matches!(pressed, WEnum::Value(wl_keyboard::KeyState::Pressed));
                state.report(&format!("key {key} {}", u8::from(pressed)));
            }
            zwp_input_method_keyboard_grab_v2::Event::Modifiers { mods_depressed, .. } if mods_depressed != 0 => {
                state.report(&format!("modifiers {mods_depressed}"));
            }
            _ => {}
        }
    }
}

delegate_noop!(StandIn: ignore wl_seat::WlSeat);
delegate_noop!(StandIn: ignore ZwpInputMethodManagerV2);
delegate_noop!(StandIn: ignore ZwpVirtualKeyboardManagerV1);
delegate_noop!(StandIn: ignore ZwpVirtualKeyboardV1);

/// The stand-in for the shell: a program the compositor starts as its
/// shell, which types through a virtual keyboard as the shell's on-screen
/// keyboard does. It is told what to do through files beside its output:
///
/// * `osk-keys`: lines of `code pressed` (evdev code, 1 or 0) to send
/// * `osk-quit`: end, with whatever is held down
///
/// It gives its virtual keyboard no keymap: the compositor reads the
/// shell's keys with the session's.
#[test]
#[ignore = "the stand-in shell of the tests above"]
fn osk_helper() {
    if std::env::var("BOSWAS_TEST_ROLE").is_err() {
        return;
    }
    let out = PathBuf::from(std::env::var("BOSWAS_TEST_OUT").unwrap());
    let dir = out.parent().unwrap().to_owned();
    let mut state = StandIn { out, keymap: None, done: 0 };
    let conn = Connection::connect_to_env().expect("WAYLAND_SOCKET");
    let (globals, mut queue) = registry_queue_init::<StandIn>(&conn).unwrap();
    let qh = queue.handle();
    let seat: wl_seat::WlSeat = globals.bind(&qh, 1..=7, ()).unwrap();
    let keyboards: ZwpVirtualKeyboardManagerV1 = globals.bind(&qh, 1..=1, ()).unwrap();
    let keyboard = keyboards.create_virtual_keyboard(&seat, &qh, ());
    queue.roundtrip(&mut state).unwrap();
    state.report("osk ready");
    let deadline = Instant::now() + Duration::from_secs(120);
    let mut time = 0;
    while Instant::now() < deadline {
        if queue.roundtrip(&mut state).is_err() {
            return;
        }
        if std::fs::remove_file(dir.join("osk-quit")).is_ok() {
            return;
        }
        let file = dir.join("osk-keys");
        if let Ok(content) = std::fs::read_to_string(&file) {
            for line in content.lines() {
                let (code, pressed) = line.split_once(' ').unwrap();
                time += 1;
                keyboard.key(time, code.parse().unwrap(), pressed.parse().unwrap());
            }
            queue.roundtrip(&mut state).unwrap();
            let _ = std::fs::remove_file(&file);
        }
        std::thread::sleep(Duration::from_millis(15));
    }
}

/// Not a test of its own: the body of the stand-in input method the
/// compositor starts in the tests above (this binary with `--ignored
/// --exact`). What it does is `BOSWAS_TEST_ROLE`; what the test tells it
/// arrives as files `im-WHAT` beside its report:
///
/// * `im-grab`: take the keyboard (again)
/// * `im-type`: type the key whose evdev code the file holds, through a
///   virtual keyboard
/// * `im-say`: write the file's text into the text field
#[test]
#[ignore = "the stand-in input method of the tests above"]
fn im_helper() {
    let Ok(role) = std::env::var("BOSWAS_TEST_ROLE") else {
        return;
    };
    let out = PathBuf::from(std::env::var("BOSWAS_TEST_OUT").unwrap());
    let dir = out.parent().unwrap().to_owned();
    let mut state = StandIn { out, keymap: None, done: 0 };
    state.report(&format!("started pid={}", std::process::id()));
    match role.as_str() {
        "im-die" => std::process::exit(3),
        "im-die-once" => {
            let marker = dir.join("died-once");
            if !marker.exists() {
                std::fs::write(&marker, "").unwrap();
                std::process::exit(3);
            }
        }
        _ => {}
    }
    state.report(&format!("control={}", std::env::var("BOSWAS_COMPOSITOR_FD").unwrap_or_else(|_| "none".into())));
    state.report(&format!("tools={}", std::env::var("PATH").unwrap_or_default().split(':').next().unwrap_or_default()));
    let conn = Connection::connect_to_env().expect("WAYLAND_SOCKET");
    let (globals, mut queue) = registry_queue_init::<StandIn>(&conn).unwrap();
    let qh = queue.handle();
    for interface in globals.contents().with_list(|list| list.iter().map(|g| g.interface.clone()).collect::<Vec<_>>()) {
        state.report(&format!("global {interface}"));
    }
    let seat: wl_seat::WlSeat = globals.bind(&qh, 1..=7, ()).unwrap();
    let manager: ZwpInputMethodManagerV2 = globals.bind(&qh, 1..=1, ()).unwrap();
    let keyboards: ZwpVirtualKeyboardManagerV1 = globals.bind(&qh, 1..=1, ()).unwrap();
    let method = manager.get_input_method(&seat, &qh, ());
    // The keyboard at once, without being asked.
    let mut grabs = vec![method.grab_keyboard(&qh, ())];
    let mut keyboard: Option<ZwpVirtualKeyboardV1> = None;
    queue.roundtrip(&mut state).unwrap();
    state.report("ready");
    let deadline = Instant::now() + Duration::from_secs(120);
    while Instant::now() < deadline {
        if queue.roundtrip(&mut state).is_err() {
            // The compositor closed the connection: turned off.
            return;
        }
        for what in ["grab", "type", "say"] {
            let file = dir.join(format!("im-{what}"));
            let Ok(content) = std::fs::read_to_string(&file) else {
                continue;
            };
            let _ = std::fs::remove_file(&file);
            match what {
                "grab" => grabs.push(method.grab_keyboard(&qh, ())),
                "type" => {
                    let code: u32 = content.trim().parse().unwrap();
                    if keyboard.is_none() {
                        if let Some((fd, size)) = &state.keymap {
                            use std::os::fd::AsFd;
                            let virtual_keyboard = keyboards.create_virtual_keyboard(&seat, &qh, ());
                            virtual_keyboard.keymap(1, fd.as_fd(), *size);
                            keyboard = Some(virtual_keyboard);
                        }
                    }
                    if let Some(keyboard) = &keyboard {
                        keyboard.key(1, code, 1);
                        keyboard.key(2, code, 0);
                    }
                }
                _ => {
                    method.commit_string(content);
                    method.commit(state.done);
                }
            }
            if queue.roundtrip(&mut state).is_err() {
                return;
            }
            state.report(&format!("did {what}"));
        }
        std::thread::sleep(Duration::from_millis(15));
    }
}
