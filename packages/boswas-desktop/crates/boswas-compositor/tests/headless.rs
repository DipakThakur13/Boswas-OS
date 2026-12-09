//! End-to-end tests: the real compositor binary on its headless backend,
//! driven by real Wayland clients and the control socket.
//!
//! What they pin down:
//!
//! * an ordinary client is offered the application protocols and none of
//!   the privileged ones; a program the compositor starts itself is
//! * the public control socket answers `version`, `lock` and
//!   `reload-config` and refuses everything else
//! * a window is mapped, listed, tiled, drawn (checked in a screenshot) and
//!   closed
//! * a locked session stays locked when the lock screen dies, and unlocks
//!   only when a lock client says so; the lock screen learns whether to
//!   show the weather
//! * a login screen that keeps failing ends the compositor with the exit
//!   status its start script falls back to the text login on, while a
//!   desktop session stays and tries its shell again with a growing pause
//! * a seat that cannot be opened ends the compositor with the start-up
//!   status and a message that names the causes
//! * the shell's `paste` gives the focused window Ctrl+V (Ctrl+Shift+V in a
//!   terminal) and the window reads the clipboard; not while locked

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
    protocol::{
        wl_buffer, wl_callback, wl_compositor, wl_data_device, wl_data_device_manager, wl_data_offer, wl_data_source,
        wl_keyboard, wl_pointer, wl_registry, wl_seat, wl_shm, wl_shm_pool, wl_subcompositor, wl_subsurface, wl_surface,
    },
    Connection, Dispatch, QueueHandle,
};
use wayland_protocols::{
    ext::session_lock::v1::client::{ext_session_lock_manager_v1, ext_session_lock_v1},
    xdg::shell::client::{xdg_surface, xdg_toplevel, xdg_wm_base},
};

const PRIVILEGED: &[&str] = &[
    "zwlr_layer_shell_v1",
    "ext_session_lock_manager_v1",
    "ext_foreign_toplevel_list_v1",
    "zwlr_data_control_manager_v1",
    // Being the input method or a virtual keyboard means seeing or making
    // every key stroke.
    "zwp_input_method_manager_v2",
    "zwp_virtual_keyboard_manager_v1",
];
const APPLICATION: &[&str] = &[
    "wl_compositor",
    "wl_shm",
    "wl_seat",
    "wl_output",
    "wl_data_device_manager",
    "xdg_wm_base",
    "zxdg_decoration_manager_v1",
    "xdg_activation_v1",
    "wp_viewporter",
    "wp_fractional_scale_manager_v1",
    "wp_presentation",
    "wp_cursor_shape_manager_v1",
    "zwp_pointer_constraints_v1",
    "zwp_relative_pointer_manager_v1",
    "zwp_idle_inhibit_manager_v1",
    "wp_security_context_manager_v1",
    "zwp_text_input_manager_v3",
    "ext_idle_notifier_v1",
    "zxdg_exporter_v2",
    "zxdg_importer_v2",
    "wp_alpha_modifier_v1",
    "wp_content_type_manager_v1",
    "zwp_tablet_manager_v2",
    "xdg_system_bell_v1",
];

/// A compositor process with its own runtime directory.
struct Compositor {
    child: Child,
    /// Kept open: programs the compositor starts inherit this pipe as their
    /// standard output and would die writing to a closed one.
    _stdout: BufReader<std::process::ChildStdout>,
    runtime: tempfile::TempDir,
    display: String,
    control: PathBuf,
}

impl Compositor {
    /// Starts the compositor with `config` (TOML). `role` names the helper
    /// (see `trusted_helper`) that programs started by the compositor run.
    fn start(config: &str, role: &str) -> Self {
        Self::start_with(config, role, &[])
    }

    /// The same, with more options for the compositor.
    fn start_with(config: &str, role: &str, options: &[&str]) -> Self {
        Self::start_logged(config, role, options, None)
    }

    /// The same, logging what `log` (a `BOSWAS_LOG` filter) asks for.
    fn start_logged(config: &str, role: &str, options: &[&str], log: Option<&str>) -> Self {
        // Unix socket paths are short; keep the directory name short too.
        let runtime = tempfile::Builder::new().prefix("bw").tempdir_in("/tmp").unwrap();
        let config_path = runtime.path().join("compositor.toml");
        std::fs::write(&config_path, config.replace("@HELPER@", &helper_command())).unwrap();
        let log_file = std::fs::File::create(runtime.path().join("compositor.log")).unwrap();
        let mut command = Command::new(env!("CARGO_BIN_EXE_boswas-compositor"));
        command
            .args(["--backend", "headless", "--headless-size", "800x600", "--test-input", "--print-env"])
            .args(options)
            .arg("--config")
            .arg(&config_path)
            .env("XDG_RUNTIME_DIR", runtime.path())
            // A reload reads the user's file from here (`user_config`).
            .env("XDG_CONFIG_HOME", runtime.path().join("config"))
            .env("BOSWAS_TEST_ROLE", role)
            .env("BOSWAS_TEST_OUT", runtime.path().join("helper.out"))
            .env_remove("WAYLAND_DISPLAY")
            .env_remove("WAYLAND_SOCKET")
            .env_remove("BOSWAS_LOG")
            .stdout(Stdio::piped())
            .stderr(Stdio::from(log_file));
        if let Some(filter) = log {
            command.env("BOSWAS_LOG", filter);
        }
        let mut child = command.spawn().expect("the compositor starts");
        let mut stdout = BufReader::new(child.stdout.take().unwrap());
        let mut display = String::new();
        let mut control = PathBuf::new();
        for _ in 0..2 {
            let mut line = String::new();
            stdout.read_line(&mut line).expect("the compositor prints its environment");
            match line.trim_end().split_once('=') {
                Some(("WAYLAND_DISPLAY", value)) => display = value.to_owned(),
                Some(("BOSWAS_COMPOSITOR_SOCKET", value)) => control = PathBuf::from(value),
                _ => panic!("unexpected line: {line}"),
            }
        }
        Self {
            child,
            _stdout: stdout,
            runtime,
            display,
            control,
        }
    }

    fn wayland(&self) -> Connection {
        let stream = UnixStream::connect(self.runtime.path().join(&self.display)).expect("the Wayland socket");
        Connection::from_socket(stream).unwrap()
    }

    fn control(&self) -> Control {
        Control::connect(&self.control)
    }

    fn helper_output(&self) -> String {
        std::fs::read_to_string(self.runtime.path().join("helper.out")).unwrap_or_default()
    }

    /// What the compositor wrote to standard error so far.
    fn log(&self) -> String {
        std::fs::read_to_string(self.runtime.path().join("compositor.log")).unwrap_or_default()
    }

    /// Waits for the compositor to end by itself and returns its exit
    /// status.
    fn wait_for_exit(&mut self) -> Option<i32> {
        wait_for("the compositor to end", || self.child.try_wait().unwrap()).code()
    }
}

/// The lines the compositor logged as errors.
fn error_lines(log: &str) -> Vec<&str> {
    log.lines().filter(|line| line.contains(" ERROR ")).collect()
}

impl Drop for Compositor {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// A control-socket connection.
struct Control {
    reader: BufReader<UnixStream>,
}

impl Control {
    fn connect(path: &Path) -> Self {
        let stream = UnixStream::connect(path).expect("the control socket");
        stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
        Self {
            reader: BufReader::new(stream),
        }
    }

    fn raw(&mut self, line: &str) -> Option<Value> {
        self.reader.get_mut().write_all(line.as_bytes()).ok()?;
        let mut reply = String::new();
        self.reader.read_line(&mut reply).ok().filter(|n| *n > 0)?;
        serde_json::from_str(&reply).ok()
    }

    fn call(&mut self, request: Value) -> Value {
        self.raw(&(request.to_string() + "\n")).expect("a reply")
    }

    fn ok(&mut self, request: Value) -> Value {
        let reply = self.call(request.clone());
        assert_eq!(reply["ok"], true, "{request} -> {reply}");
        reply["data"].clone()
    }
}

fn wait_for<T>(what: &str, mut probe: impl FnMut() -> Option<T>) -> T {
    let deadline = Instant::now() + Duration::from_secs(15);
    loop {
        if let Some(value) = probe() {
            return value;
        }
        assert!(Instant::now() < deadline, "timed out waiting for {what}");
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// This test binary, run as a helper program: `trusted_helper` below.
fn helper_command() -> String {
    let exe = std::env::current_exe().unwrap();
    format!("[{:?}, \"trusted_helper\", \"--exact\", \"--ignored\", \"--nocapture\"]", exe.to_str().unwrap())
}

// ---------------------------------------------------------------------------
// A minimal Wayland client
// ---------------------------------------------------------------------------

#[derive(Default)]
struct Client {
    configured: bool,
    closed: bool,
    locked: Option<bool>,
    /// Frame callbacks received.
    frames: u32,
}

impl Dispatch<wl_callback::WlCallback, ()> for Client {
    fn event(state: &mut Self, _: &wl_callback::WlCallback, event: wl_callback::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let wl_callback::Event::Done { .. } = event {
            state.frames += 1;
        }
    }
}

impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for Client {
    fn event(_: &mut Self, _: &wl_registry::WlRegistry, _: wl_registry::Event, _: &GlobalListContents, _: &Connection, _: &QueueHandle<Self>) {}
}

impl Dispatch<xdg_wm_base::XdgWmBase, ()> for Client {
    fn event(_: &mut Self, base: &xdg_wm_base::XdgWmBase, event: xdg_wm_base::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_wm_base::Event::Ping { serial } = event {
            base.pong(serial);
        }
    }
}

impl Dispatch<xdg_surface::XdgSurface, ()> for Client {
    fn event(state: &mut Self, surface: &xdg_surface::XdgSurface, event: xdg_surface::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_surface::Event::Configure { serial } = event {
            surface.ack_configure(serial);
            state.configured = true;
        }
    }
}

impl Dispatch<xdg_toplevel::XdgToplevel, ()> for Client {
    fn event(state: &mut Self, _: &xdg_toplevel::XdgToplevel, event: xdg_toplevel::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_toplevel::Event::Close = event {
            state.closed = true;
        }
    }
}

impl Dispatch<ext_session_lock_v1::ExtSessionLockV1, ()> for Client {
    fn event(state: &mut Self, _: &ext_session_lock_v1::ExtSessionLockV1, event: ext_session_lock_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            ext_session_lock_v1::Event::Locked => state.locked = Some(true),
            ext_session_lock_v1::Event::Finished => state.locked = Some(false),
            _ => {}
        }
    }
}

delegate_noop!(Client: ignore wl_compositor::WlCompositor);
delegate_noop!(Client: ignore wl_surface::WlSurface);
delegate_noop!(Client: ignore wl_shm::WlShm);
delegate_noop!(Client: ignore wl_shm_pool::WlShmPool);
delegate_noop!(Client: ignore wl_buffer::WlBuffer);
delegate_noop!(Client: ignore wl_subcompositor::WlSubcompositor);
delegate_noop!(Client: ignore wl_subsurface::WlSubsurface);
delegate_noop!(Client: ignore ext_session_lock_manager_v1::ExtSessionLockManagerV1);

/// The interfaces a connection is offered.
fn globals_of(conn: &Connection) -> Vec<String> {
    let (globals, _queue) = registry_queue_init::<Client>(conn).unwrap();
    globals.contents().with_list(|list| list.iter().map(|g| g.interface.clone()).collect())
}

/// Opens a 320x200 toplevel filled with one opaque colour (ARGB).
fn open_window(conn: &Connection, title: &str, argb: u32) -> (wayland_client::EventQueue<Client>, Client, xdg_toplevel::XdgToplevel) {
    let (queue, client, toplevel, _surface, _buffer) = open_drawn_window(conn, title, argb);
    (queue, client, toplevel)
}

/// The same, with the window's surface and buffer, to draw again.
#[allow(clippy::type_complexity)]
fn open_drawn_window(
    conn: &Connection,
    title: &str,
    argb: u32,
) -> (wayland_client::EventQueue<Client>, Client, xdg_toplevel::XdgToplevel, wl_surface::WlSurface, wl_buffer::WlBuffer) {
    let (globals, mut queue) = registry_queue_init::<Client>(conn).unwrap();
    let qh = queue.handle();
    let compositor: wl_compositor::WlCompositor = globals.bind(&qh, 1..=4, ()).unwrap();
    let shm: wl_shm::WlShm = globals.bind(&qh, 1..=1, ()).unwrap();
    let wm: xdg_wm_base::XdgWmBase = globals.bind(&qh, 1..=3, ()).unwrap();
    let surface = compositor.create_surface(&qh, ());
    let xdg = wm.get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_title(title.into());
    toplevel.set_app_id("com.boswas.test".into());
    surface.commit();
    let mut client = Client::default();
    while !client.configured {
        queue.blocking_dispatch(&mut client).unwrap();
    }
    let (w, h) = (320i32, 200i32);
    let mut file = tempfile::tempfile().unwrap();
    for _ in 0..(w * h) {
        file.write_all(&argb.to_le_bytes()).unwrap();
    }
    file.flush().unwrap();
    use std::os::fd::AsFd;
    let pool = shm.create_pool(file.as_fd(), w * h * 4, &qh, ());
    let buffer = pool.create_buffer(0, w, h, w * 4, wl_shm::Format::Argb8888, &qh, ());
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, w, h);
    surface.commit();
    queue.roundtrip(&mut client).unwrap();
    (queue, client, toplevel, surface, buffer)
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

const LOCKED_DOWN: &str = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\n";

#[test]
fn ordinary_clients_get_application_protocols_only() {
    let compositor = Compositor::start(LOCKED_DOWN, "none");
    let globals = globals_of(&compositor.wayland());
    for interface in APPLICATION {
        assert!(globals.iter().any(|g| g == interface), "{interface} is missing from {globals:?}");
    }
    for interface in PRIVILEGED {
        assert!(!globals.iter().any(|g| g == interface), "{interface} is offered to an ordinary client");
    }
}

#[test]
fn the_public_control_socket_is_limited() {
    let compositor = Compositor::start(LOCKED_DOWN, "none");
    let mut control = compositor.control();
    let version = control.ok(json!({"cmd": "version"}));
    assert_eq!(version["name"], "boswas-compositor");
    assert_eq!(version["trusted"], false);
    assert_eq!(version["locked"], false);
    // What draws the desktop, for boswas hwreport: the headless backend draws with pixman.
    assert_eq!(version["renderer"], "pixman");
    for cmd in [
        "windows", "subscribe", "workspaces", "quit", "screenshot", "thumbnail", "activate", "close", "tile",
        "overview", "show-desktop", "night-light", "next-layout", "new-workspace", "close-workspace",
        "move-to-workspace", "pointer", "key", "button", "paste",
    ] {
        let reply = control.call(json!({"cmd": cmd, "id": 7, "path": "/tmp/boswas-test-shot.png", "window": 1}));
        assert_eq!(reply["ok"], false, "{cmd} must be refused on a public connection: {reply}");
        assert_eq!(reply["id"], 7);
    }
    control.ok(json!({"cmd": "reload-config"}));
    // The monitors are no secret, and Settings needs their modes.
    let outputs = control.ok(json!({"cmd": "outputs"}));
    assert_eq!(outputs[0]["name"], "HEADLESS-1");
    assert_eq!((outputs[0]["width"].as_i64(), outputs[0]["height"].as_i64()), (Some(800), Some(600)));
    assert_eq!(outputs[0]["modes"][0]["preferred"], true);
    assert_eq!(outputs[0]["mode"]["refresh"], 60_000, "60 Hz without --headless-refresh");
    // The headless output has no variable refresh rate to offer.
    assert_eq!(outputs[0]["adaptive_sync"], json!({ "supported": false, "enabled": false }));
    // Starting the capture screen is allowed (the user confirms there);
    // without a shell there is nobody to show it, and nothing is captured.
    control.ok(json!({"cmd": "capture"}));
    for garbage in ["not json\n", "[1, 2]\n", "{}\n", "{\"cmd\": 5}\n", "\"version\"\n"] {
        let reply = control.raw(garbage).expect("garbage gets an error reply, not a hang-up");
        assert_eq!(reply["ok"], false, "{garbage:?}");
    }
    // Still alive and answering after the garbage.
    control.ok(json!({"cmd": "version"}));
    // An endless line is cut off instead of being buffered.
    let mut flood = compositor.control();
    let chunk = "x".repeat(8192);
    let mut refused = false;
    for _ in 0..64 {
        if flood.reader.get_mut().write_all(chunk.as_bytes()).is_err() {
            refused = true;
            break;
        }
    }
    let mut line = String::new();
    let ended = matches!(flood.reader.read_line(&mut line), Ok(0) | Err(_));
    assert!(refused || ended, "an oversized request must close the connection");
    compositor.control().ok(json!({"cmd": "version"}));
}

/// Settings reads the recommended scale with the monitors; an output
/// without a scale of its own (the shipped defaults set none) uses it.
#[test]
fn an_output_without_a_scale_setting_takes_the_recommended_one() {
    // A 27-inch 4K monitor (597 x 336 mm): 150 %, as Windows recommends.
    let monitor = ["--headless-size", "3840x2160", "--headless-physical-size", "597x336"];
    let compositor = Compositor::start_with(LOCKED_DOWN, "none", &monitor);
    let outputs = compositor.control().ok(json!({"cmd": "outputs"}));
    assert_eq!((outputs[0]["physical_width_mm"].as_i64(), outputs[0]["physical_height_mm"].as_i64()), (Some(597), Some(336)));
    assert_eq!(outputs[0]["recommended_scale"], 1.5);
    assert_eq!(outputs[0]["scale"], 1.5);
    assert_eq!((outputs[0]["width"].as_i64(), outputs[0]["height"].as_i64()), (Some(2560), Some(1440)), "the desktop is 3840x2160 at 150 %");
    drop(compositor);
    // A scale that is set wins: for every output, and an output's own.
    for (setting, expected) in [("[output]\nscale = 1.0\n", 1.0), ("[output]\nscale = 1.0\n[outputs.HEADLESS-1]\nscale = 1.25\n", 1.25)] {
        let compositor = Compositor::start_with(&format!("{LOCKED_DOWN}{setting}"), "none", &monitor);
        let outputs = compositor.control().ok(json!({"cmd": "outputs"}));
        assert_eq!((outputs[0]["scale"].as_f64(), outputs[0]["recommended_scale"].as_f64()), (Some(expected), Some(1.5)), "{setting}");
    }
    // Without a size (and so in the other tests): 100 %.
    let compositor = Compositor::start(LOCKED_DOWN, "none");
    let outputs = compositor.control().ok(json!({"cmd": "outputs"}));
    assert_eq!((outputs[0]["scale"].as_f64(), outputs[0]["recommended_scale"].as_f64()), (Some(1.0), Some(1.0)));
}

#[test]
fn a_program_the_compositor_starts_is_trusted() {
    let config = "[shell]\ncommand = @HELPER@\n[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\n";
    let compositor = Compositor::start(config, "shell");
    let report = wait_for("the helper's report", || {
        let text = compositor.helper_output();
        text.contains("done").then_some(text)
    });
    for interface in PRIVILEGED {
        assert!(report.contains(&format!("global {interface}\n")), "{interface} is not offered to the shell:\n{report}");
    }
    assert!(report.contains("ipc version trusted=true"), "{report}");
    assert!(report.contains("ipc windows ok=true"), "{report}");
    assert!(report.contains("ipc subscribe ok=true"), "{report}");
    // The same compositor still refuses the public socket.
    let reply = compositor.control().call(json!({"cmd": "windows"}));
    assert_eq!(reply["ok"], false);
    // And an ordinary client still sees no privileged global.
    let globals = globals_of(&compositor.wayland());
    assert!(!globals.iter().any(|g| PRIVILEGED.contains(&g.as_str())), "{globals:?}");
}

/// How many frames a second a client that draws again on every frame
/// callback gets, over a second and a half.
fn frames_per_second(compositor: &Compositor) -> f64 {
    let conn = compositor.wayland();
    let (mut queue, mut client, _toplevel, surface, buffer) = open_drawn_window(&conn, "Busy", 0xFF20_4060);
    let qh = queue.handle();
    let mut draw = |client: &mut Client| {
        let before = client.frames;
        surface.frame(&qh, ());
        surface.attach(Some(&buffer), 0, 0);
        surface.damage_buffer(0, 0, 320, 200);
        surface.commit();
        while client.frames == before {
            queue.blocking_dispatch(client).unwrap();
        }
    };
    // The window has appeared and the compositor draws at its pace.
    for _ in 0..30 {
        draw(&mut client);
    }
    let started = Instant::now();
    let mut frames = 0u32;
    while started.elapsed() < Duration::from_millis(1500) {
        draw(&mut client);
        frames += 1;
    }
    f64::from(frames) / started.elapsed().as_secs_f64()
}

#[test]
fn an_output_with_nothing_new_is_not_drawn_and_clients_still_get_frames() {
    // A client that asks for a frame callback on every commit but changes
    // nothing (a shell surface waiting out a transition, say): the output
    // is not drawn again, and the callbacks still come at its pace, not at
    // once and not never.
    let compositor = Compositor::start_logged(LOCKED_DOWN, "none", &[], Some("warn,boswas_compositor::stats=trace"));
    let conn = compositor.wayland();
    let (mut queue, mut client, _toplevel, surface, _buffer) = open_drawn_window(&conn, "Still", 0xFF20_4060);
    let qh = queue.handle();
    let mut idle_frame = |client: &mut Client| {
        let before = client.frames;
        surface.frame(&qh, ());
        surface.commit();
        while client.frames == before {
            queue.blocking_dispatch(client).unwrap();
        }
    };
    // The window has appeared and been drawn.
    for _ in 0..10 {
        idle_frame(&mut client);
    }
    let drawn = |log: &str| log.lines().filter(|line| line.contains("stats: frame ")).count();
    let before = drawn(&compositor.log());
    assert!(before > 0, "the window was drawn (and the frames are logged)");
    let started = Instant::now();
    for _ in 0..60 {
        idle_frame(&mut client);
    }
    let took = started.elapsed();
    assert_eq!(drawn(&compositor.log()), before, "frames were drawn with nothing new on the output");
    assert!(took > Duration::from_millis(700) && took < Duration::from_millis(3000), "60 frame callbacks took {took:?} at 60 Hz");
}

#[test]
fn a_browser_asking_for_frames_without_drawing_gets_each_one_at_the_display_pace() {
    // 2026-12-09: keys, the pointer and pastes showed late in every browser.
    // Firefox and Chromium keep time with the display by asking for frame
    // callbacks, often without drawing anything new. A frame with nothing
    // new draws nothing, and its callbacks were sent as if no surface were
    // shown anywhere: a shown surface then got its callback only once
    // something else on the screen was drawn, up to a second and more later
    // (ADR-0098). Here, as in a browser, the page is a desynchronised
    // subsurface of the window. It draws, then asks for frames without
    // drawing, several times over; no callback may take longer than a few
    // refreshes of the 60 Hz output (16.7 ms each), and none may be lost.
    let compositor = Compositor::start(LOCKED_DOWN, "none");
    let conn = compositor.wayland();
    let (mut queue, mut client, _toplevel, window, _buffer) = open_drawn_window(&conn, "Browser", 0xFF20_4060);
    let qh = queue.handle();
    let (globals, _globals_queue) = registry_queue_init::<Client>(&conn).unwrap();
    let wl_compositor: wl_compositor::WlCompositor = globals.bind(&qh, 1..=4, ()).unwrap();
    let subcompositor: wl_subcompositor::WlSubcompositor = globals.bind(&qh, 1..=1, ()).unwrap();
    let shm: wl_shm::WlShm = globals.bind(&qh, 1..=1, ()).unwrap();
    let page = wl_compositor.create_surface(&qh, ());
    let subsurface = subcompositor.get_subsurface(&page, &window, &qh, ());
    subsurface.set_position(20, 20);
    subsurface.set_desync();
    window.commit();
    // Two pictures of the page, to draw something new each time.
    let (w, h) = (200i32, 120i32);
    let mut file = tempfile::tempfile().unwrap();
    for argb in [0xFFC0_4020u32, 0xFF20_C040] {
        for _ in 0..(w * h) {
            file.write_all(&argb.to_le_bytes()).unwrap();
        }
    }
    file.flush().unwrap();
    use std::os::fd::AsFd;
    let pool = shm.create_pool(file.as_fd(), 2 * w * h * 4, &qh, ());
    let pictures = [0, 1].map(|n| pool.create_buffer(n * w * h * 4, w, h, w * 4, wl_shm::Format::Argb8888, &qh, ()));

    // One frame of the page: a new picture, or nothing new. Returns how
    // long its callback took.
    let limit = Duration::from_secs(2);
    let mut frame = |client: &mut Client, picture: Option<&wl_buffer::WlBuffer>| -> Duration {
        let before = client.frames;
        let started = Instant::now();
        page.frame(&qh, ());
        if let Some(buffer) = picture {
            page.attach(Some(buffer), 0, 0);
            page.damage_buffer(0, 0, w, h);
        }
        page.commit();
        while client.frames == before {
            assert!(started.elapsed() < limit, "no frame callback within {limit:?}");
            queue.roundtrip(client).unwrap();
            std::thread::sleep(Duration::from_millis(1));
        }
        started.elapsed()
    };
    let mut slowest = Duration::ZERO;
    for round in 0..6 {
        frame(&mut client, Some(&pictures[round % 2]));
        for _ in 0..15 {
            slowest = slowest.max(frame(&mut client, None));
        }
    }
    assert!(slowest < Duration::from_millis(250), "a frame callback with nothing new took {slowest:?}");
}

#[test]
fn a_client_draws_at_the_refresh_rate_of_its_output() {
    // 60 Hz by default; a 144 Hz output gets 144 frames a second, not 60,
    // and never more than its refresh rate.
    for (options, hertz) in [(&[][..], 60.0), (&["--headless-refresh", "144"][..], 144.0)] {
        let compositor = Compositor::start_with(LOCKED_DOWN, "none", options);
        let outputs = compositor.control().ok(json!({"cmd": "outputs"}));
        assert_eq!(outputs[0]["mode"]["refresh"].as_f64(), Some(hertz * 1000.0));
        let rate = frames_per_second(&compositor);
        println!("{hertz} Hz output: {rate:.1} frames a second");
        assert!(rate > hertz * 0.75 && rate < hertz * 1.03, "{rate:.1} frames a second on a {hertz} Hz output");
    }
}

#[test]
fn a_window_is_mapped_listed_tiled_drawn_and_closed() {
    // Development policy: the public control socket is trusted, so the test
    // can drive the window manager and take screenshots.
    let config = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n";
    let compositor = Compositor::start(config, "none");
    let mut control = compositor.control();
    assert_eq!(control.ok(json!({"cmd": "version"}))["trusted"], true);
    assert_eq!(control.ok(json!({"cmd": "windows"})), json!([]));

    let conn = compositor.wayland();
    let (mut queue, mut client, _toplevel) = open_window(&conn, "Integration test", 0xFF00_C000);
    let window = wait_for("the window in the list", || {
        control.ok(json!({"cmd": "windows"})).as_array().and_then(|list| list.first().cloned())
    });
    assert_eq!(window["title"], "Integration test");
    assert_eq!(window["app_id"], "com.boswas.test");
    assert_eq!(window["active"], true);
    assert_eq!(window["tile"], "floating");
    assert_eq!((window["width"].as_i64(), window["height"].as_i64()), (Some(320), Some(200)));
    let (x, y) = (window["x"].as_i64().unwrap(), window["y"].as_i64().unwrap());
    assert!((0..800 - 320).contains(&x) && (0..600 - 200).contains(&y), "placed on screen: {x},{y}");

    // The screenshot shows the client's pixels where the window is, once
    // the window has finished appearing (it opens with a short animation,
    // during which it is translucent).
    let shot = compositor.runtime.path().join("shot.png");
    let screenshot = |control: &mut Control| -> Vec<u8> {
        let reply = control.ok(json!({"cmd": "screenshot", "path": shot}));
        assert_eq!((reply["width"].as_i64(), reply["height"].as_i64()), (Some(800), Some(600)));
        let decoder = png::Decoder::new(std::io::BufReader::new(std::fs::File::open(&shot).unwrap()));
        let mut reader = decoder.read_info().unwrap();
        let mut pixels = vec![0u8; reader.output_buffer_size()];
        reader.next_frame(&mut pixels).unwrap();
        pixels
    };
    let pixel = |pixels: &[u8], px: i64, py: i64| {
        let i = ((py * 800 + px) * 4) as usize;
        (pixels[i], pixels[i + 1], pixels[i + 2])
    };
    let pixels = wait_for("the window to be fully shown", || {
        let pixels = screenshot(&mut control);
        (pixel(&pixels, x + 160, y + 100) == (0x00, 0xC0, 0x00)).then_some(pixels)
    });
    let corner = pixel(&pixels, 799, 599);
    assert_ne!(corner, (0x00, 0xC0, 0x00));
    assert!(corner.0 < 48 && corner.1 < 48 && corner.2 < 60, "the background is the dark theme colour: {corner:?}");

    // Snap to the left half through the control socket.
    let id = window["id"].clone();
    control.ok(json!({"cmd": "tile", "window": id, "tile": "left"}));
    let tiled = wait_for("the window to be tiled", || {
        queue.roundtrip(&mut client).ok()?;
        let w = control.ok(json!({"cmd": "windows"}))[0].clone();
        (w["tile"] == "left").then_some(w)
    });
    assert_eq!((tiled["x"].as_i64(), tiled["y"].as_i64()), (Some(0), Some(0)));
    assert_eq!(control.call(json!({"cmd": "tile", "window": id, "tile": "sideways"}))["ok"], false);
    assert_eq!(control.call(json!({"cmd": "activate", "window": 999}))["ok"], false);

    // A thumbnail of the window: scaled down, never up, with its own colour.
    let thumb = compositor.runtime.path().join("thumb.png");
    let reply = control.ok(json!({"cmd": "thumbnail", "window": id, "path": thumb, "width": 100}));
    assert_eq!(reply["width"], 100);
    let decoder = png::Decoder::new(std::io::BufReader::new(std::fs::File::open(&thumb).unwrap()));
    let mut reader = decoder.read_info().unwrap();
    let mut small = vec![0u8; reader.output_buffer_size()];
    let info = reader.next_frame(&mut small).unwrap();
    assert_eq!(info.width, 100);
    assert_eq!(i64::from(info.height), reply["height"].as_i64().unwrap());
    let middle = ((info.height / 2 * info.width + info.width / 2) * 4) as usize;
    assert_eq!(&small[middle..middle + 4], &[0x00, 0xC0, 0x00, 0xFF]);
    assert_eq!(control.call(json!({"cmd": "thumbnail", "window": 999, "path": thumb}))["ok"], false);
    assert_eq!(control.call(json!({"cmd": "thumbnail", "window": id, "path": "relative.png"}))["ok"], false);

    // Desktops: a session starts with one; the window stays on it.
    assert_eq!(control.ok(json!({"cmd": "workspaces"})), json!({"active": 0, "count": 1}));
    assert_eq!(control.ok(json!({"cmd": "workspace", "index": 1}))["active"], 0, "there is no second desktop yet");
    assert_eq!(control.ok(json!({"cmd": "new-workspace"}))["count"], 2);
    assert_eq!(control.ok(json!({"cmd": "workspace", "index": 1}))["active"], 1);
    assert_eq!(control.ok(json!({"cmd": "windows"}))[0]["workspace"], 0);
    assert_eq!(control.ok(json!({"cmd": "workspace", "index": 99}))["active"], 1, "an unknown desktop is ignored");
    // Closing the first desktop moves its window to the one that remains.
    control.ok(json!({"cmd": "move-to-workspace", "window": id, "index": 1}));
    assert_eq!(control.ok(json!({"cmd": "windows"}))[0]["workspace"], 1);
    control.ok(json!({"cmd": "move-to-workspace", "window": id, "index": 0}));
    assert_eq!(control.ok(json!({"cmd": "close-workspace", "index": 0})), json!({"active": 0, "count": 1}));
    assert_eq!(control.ok(json!({"cmd": "windows"}))[0]["workspace"], 0);
    assert_eq!(control.ok(json!({"cmd": "close-workspace", "index": 0}))["count"], 1, "the last desktop stays");

    // Show desktop hides the window and brings it back.
    assert_eq!(control.ok(json!({"cmd": "show-desktop"}))["active"], true);
    assert_eq!(control.ok(json!({"cmd": "windows"}))[0]["minimized"], true);
    assert_eq!(control.ok(json!({"cmd": "show-desktop"}))["active"], false);
    let restored = control.ok(json!({"cmd": "windows"}))[0].clone();
    assert_eq!((restored["minimized"].clone(), restored["active"].clone()), (json!(false), json!(true)));

    // Night light and the keyboard layout are reported and switchable.
    let night = control.ok(json!({"cmd": "night-light", "enabled": true, "temperature": 3000}));
    assert_eq!((night["enabled"].clone(), night["temperature"].clone()), (json!(true), json!(3000)));
    assert_eq!(control.ok(json!({"cmd": "night-light", "enabled": false}))["enabled"], false);
    assert_eq!(control.ok(json!({"cmd": "next-layout"}))["active"], 0, "one layout: nothing to switch to");

    // Closing asks the client; when it goes, the list is empty again.
    control.ok(json!({"cmd": "close", "window": id}));
    wait_for("the close request", || {
        queue.roundtrip(&mut client).ok()?;
        client.closed.then_some(())
    });
    drop((queue, conn));
    wait_for("the window to disappear", || {
        (control.ok(json!({"cmd": "windows"})) == json!([])).then_some(())
    });
}

/// Fills a new `w` x `h` buffer with one colour, attaches it and commits.
fn draw<D>(conn: &Connection, queue: &mut wayland_client::EventQueue<D>, client: &mut D, surface: &wl_surface::WlSurface, w: i32, h: i32, argb: u32)
where
    D: Dispatch<wl_registry::WlRegistry, GlobalListContents>
        + Dispatch<wl_shm::WlShm, ()>
        + Dispatch<wl_shm_pool::WlShmPool, ()>
        + Dispatch<wl_buffer::WlBuffer, ()>
        + 'static,
{
    let (globals, _globals_queue) = registry_queue_init::<D>(conn).unwrap();
    let qh = queue.handle();
    let shm: wl_shm::WlShm = globals.bind(&qh, 1..=1, ()).unwrap();
    let mut file = tempfile::tempfile().unwrap();
    let row: Vec<u8> = std::iter::repeat_n(argb.to_le_bytes(), w as usize).flatten().collect();
    for _ in 0..h {
        file.write_all(&row).unwrap();
    }
    file.flush().unwrap();
    use std::os::fd::AsFd;
    let pool = shm.create_pool(file.as_fd(), w * h * 4, &qh, ());
    let buffer = pool.create_buffer(0, w, h, w * 4, wl_shm::Format::Argb8888, &qh, ());
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, w, h);
    surface.commit();
    queue.roundtrip(client).unwrap();
}

#[test]
fn a_window_that_maximizes_itself_stays_behind_the_focused_one() {
    // The Dell G15 5520 (3.0~alpha1): Chromium came in front of Terminal,
    // which kept the keyboard; a click on Terminal's taskbar button then
    // minimized Terminal. Placing a window (a client asking to be
    // maximized, refitting after a panel changed) raised it without the
    // focus.
    let config = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n[appearance]\nreduced_motion = true\n";
    let compositor = Compositor::start(config, "none");
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let (mut back_queue, mut back_client, back, back_surface, _b) = open_drawn_window(&conn, "Behind", 0xFF00_C000);
    let (mut front_queue, mut front_client, _front) = open_window(&conn, "In front", 0xFF00_00C0);
    let windows = wait_for("both windows, the second one focused", || {
        front_queue.roundtrip(&mut front_client).ok()?;
        let list = control.ok(json!({"cmd": "windows"}));
        let list = list.as_array()?.clone();
        (list.len() == 2 && list.iter().any(|w| w["title"] == "In front" && w["active"] == true)).then_some(list)
    });
    let front = windows.iter().find(|w| w["title"] == "In front").unwrap().clone();
    let (fx, fy) = (front["x"].as_i64().unwrap() + 160, front["y"].as_i64().unwrap() + 100);

    let shot = compositor.runtime.path().join("stack.png");
    let colour_at = |control: &mut Control, px: i64, py: i64| {
        control.ok(json!({"cmd": "screenshot", "path": shot}));
        let decoder = png::Decoder::new(std::io::BufReader::new(std::fs::File::open(&shot).unwrap()));
        let mut reader = decoder.read_info().unwrap();
        let mut pixels = vec![0u8; reader.output_buffer_size()];
        reader.next_frame(&mut pixels).unwrap();
        let i = ((py * 800 + px) * 4) as usize;
        (pixels[i], pixels[i + 1], pixels[i + 2])
    };
    wait_for("the focused window drawn", || (colour_at(&mut control, fx, fy) == (0x00, 0x00, 0xC0)).then_some(()));

    // The window behind asks to be maximized and draws itself over the
    // whole screen.
    back.set_maximized();
    wait_for("the window behind maximized", || {
        back_queue.roundtrip(&mut back_client).ok()?;
        let list = control.ok(json!({"cmd": "windows"}));
        list.as_array()?.iter().any(|w| w["title"] == "Behind" && w["tile"] == "maximized").then_some(())
    });
    draw(&conn, &mut back_queue, &mut back_client, &back_surface, 800, 600, 0xFF00_C000);
    std::thread::sleep(Duration::from_millis(200));
    assert_eq!(colour_at(&mut control, fx, fy), (0x00, 0x00, 0xC0), "the focused window stays in front");
    let list = control.ok(json!({"cmd": "windows"}));
    let active: Vec<&Value> = list.as_array().unwrap().iter().filter(|w| w["active"] == true).collect();
    assert_eq!(active.len(), 1);
    assert_eq!(active[0]["title"], "In front");
    // The stacking order the shell is told matches what is drawn.
    assert_eq!(list.as_array().unwrap().last().unwrap()["title"], "In front");

    // Activating it still brings it in front.
    let id = list.as_array().unwrap().iter().find(|w| w["title"] == "Behind").unwrap()["id"].clone();
    control.ok(json!({"cmd": "activate", "window": id}));
    wait_for("the activated window in front", || {
        back_queue.roundtrip(&mut back_client).ok()?;
        (colour_at(&mut control, fx, fy) == (0x00, 0xC0, 0x00)).then_some(())
    });
}

#[test]
fn the_input_method_gets_its_two_protocols_and_no_other_privilege() {
    let config = "[shell]\ncommand = []\n[input_method]\ncommand = @HELPER@\n[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\n";
    // The helper reports what it is offered, as it does for the shell.
    let compositor = Compositor::start(config, "shell");
    let report = wait_for("the helper's report", || {
        let text = compositor.helper_output();
        text.contains("done").then_some(text)
    });
    for interface in ["zwp_input_method_manager_v2", "zwp_virtual_keyboard_manager_v1"] {
        assert!(report.contains(&format!("global {interface}\n")), "{interface} is not offered to the input method:\n{report}");
    }
    for interface in ["zwlr_layer_shell_v1", "ext_session_lock_manager_v1", "ext_foreign_toplevel_list_v1", "zwlr_data_control_manager_v1"] {
        assert!(!report.contains(&format!("global {interface}\n")), "{interface} is offered to the input method:\n{report}");
    }
    // Its control connection is what the public socket is: no window list,
    // no events.
    assert!(report.contains("ipc version trusted=false"), "{report}");
    assert!(report.contains("ipc windows ok=false"), "{report}");
    assert!(report.contains("ipc subscribe ok=false"), "{report}");
}

/// Presses or releases a key by its evdev code.
fn key(control: &mut Control, code: u32, pressed: bool) {
    control.ok(json!({"cmd": "key", "keycode": code, "pressed": pressed}));
}

/// A full key stroke.
fn tap(control: &mut Control, code: u32) {
    key(control, code, true);
    key(control, code, false);
}

const KEY_ESC: u32 = 1;
const KEY_TAB: u32 = 15;
const KEY_ENTER: u32 = 28;
const KEY_LEFTALT: u32 = 56;
const KEY_LEFTMETA: u32 = 125;
const KEY_LEFT: u32 = 105;
const KEY_UP: u32 = 103;
const KEY_DOWN: u32 = 108;

#[test]
fn the_switcher_task_view_and_snap_keys_manage_windows() {
    let config = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[appearance]\nreduced_motion = true\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n";
    let compositor = Compositor::start(config, "none");
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let (mut first_queue, mut first_client, _first) = open_window(&conn, "First", 0xFF40_4040);
    let second_conn = compositor.wayland();
    let (mut second_queue, mut second_client, _second) = open_window(&second_conn, "Second", 0xFF80_8080);
    let mut pump = |control: &mut Control| {
        first_queue.roundtrip(&mut first_client).unwrap();
        second_queue.roundtrip(&mut second_client).unwrap();
        control.ok(json!({"cmd": "windows"}))
    };
    let active = |windows: &Value| -> String {
        windows
            .as_array()
            .unwrap()
            .iter()
            .find(|w| w["active"] == true)
            .map(|w| w["title"].as_str().unwrap().to_owned())
            .unwrap_or_default()
    };
    wait_for("both windows", || (pump(&mut control).as_array().unwrap().len() == 2).then_some(()));
    assert_eq!(active(&pump(&mut control)), "Second", "the newest window has the keyboard");

    // Alt+Tab goes to the window used before; nothing changes until Alt is
    // released, and Escape leaves everything as it was.
    key(&mut control, KEY_LEFTALT, true);
    tap(&mut control, KEY_TAB);
    assert_eq!(active(&pump(&mut control)), "Second", "still choosing");
    key(&mut control, KEY_LEFTALT, false);
    assert_eq!(active(&pump(&mut control)), "First");
    key(&mut control, KEY_LEFTALT, true);
    tap(&mut control, KEY_TAB);
    tap(&mut control, KEY_ESC);
    key(&mut control, KEY_LEFTALT, false);
    assert_eq!(active(&pump(&mut control)), "First", "Escape cancels the switcher");
    // Two steps come back to where it started.
    key(&mut control, KEY_LEFTALT, true);
    tap(&mut control, KEY_TAB);
    tap(&mut control, KEY_TAB);
    key(&mut control, KEY_LEFTALT, false);
    assert_eq!(active(&pump(&mut control)), "First");

    // Task View: Super+Tab opens it, applications lose the keyboard, Tab
    // moves the selection and Enter goes to the selected window.
    key(&mut control, KEY_LEFTMETA, true);
    tap(&mut control, KEY_TAB);
    key(&mut control, KEY_LEFTMETA, false);
    assert_eq!(control.ok(json!({"cmd": "overview"}))["active"], false, "the command toggled it off again");
    assert_eq!(control.ok(json!({"cmd": "overview", "active": true}))["active"], true);
    assert_eq!(active(&pump(&mut control)), "", "no application has the keyboard in Task View");
    // One frame, so Task View knows where its cells are.
    let shot = compositor.runtime.path().join("task-view.png");
    control.ok(json!({"cmd": "screenshot", "path": shot}));
    tap(&mut control, KEY_TAB);
    tap(&mut control, KEY_ENTER);
    assert_eq!(control.ok(json!({"cmd": "overview", "active": false}))["active"], false);
    assert_eq!(active(&pump(&mut control)), "Second", "Tab then Enter chose the other window");
    // Escape leaves Task View with the window that was active.
    control.ok(json!({"cmd": "overview", "active": true}));
    tap(&mut control, KEY_ESC);
    assert_eq!(active(&pump(&mut control)), "Second");

    // Super+arrows: left half, upper-left quarter, maximized, and back down.
    let tile = |control: &mut Control, windows: Value| -> String {
        let _ = control;
        windows.as_array().unwrap().iter().find(|w| w["title"] == "Second").unwrap()["tile"].as_str().unwrap().to_owned()
    };
    let press = |control: &mut Control, code: u32| {
        key(control, KEY_LEFTMETA, true);
        tap(control, code);
        // Another key in between, so releasing Super is not a tap (Start).
        key(control, KEY_LEFTMETA, false);
    };
    for (code, expected) in [(KEY_LEFT, "left"), (KEY_UP, "top-left"), (KEY_UP, "maximized"), (KEY_DOWN, "floating")] {
        press(&mut control, code);
        let windows = pump(&mut control);
        assert_eq!(tile(&mut control, windows), expected);
    }
    press(&mut control, KEY_DOWN);
    let windows = pump(&mut control);
    let second = windows.as_array().unwrap().iter().find(|w| w["title"] == "Second").unwrap().clone();
    assert_eq!(second["minimized"], true, "Super+Down on a floating window minimizes it");
    assert_eq!(active(&windows), "First");
}

const KEY_SPACE: u32 = 57;
const KEY_RIGHT: u32 = 106;
const KEY_LEFTCTRL: u32 = 29;

#[test]
fn the_window_menu_maximizes_restores_and_moves_with_the_keyboard() {
    let config = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[appearance]\nreduced_motion = true\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n";
    let compositor = Compositor::start(config, "none");
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let (mut queue, mut client, _toplevel) = open_window(&conn, "Menu", 0xFF40_4040);
    let mut window = |control: &mut Control| -> Option<Value> {
        queue.roundtrip(&mut client).unwrap();
        control.ok(json!({"cmd": "windows"})).as_array().unwrap().first().cloned()
    };
    wait_for("the window", || window(&mut control));
    let alt_space = |control: &mut Control| {
        key(control, KEY_LEFTALT, true);
        tap(control, KEY_SPACE);
        key(control, KEY_LEFTALT, false);
    };

    // A floating window's menu starts at Move (Restore is not available):
    // three rows down is Maximize.
    alt_space(&mut control);
    for _ in 0..3 {
        tap(&mut control, KEY_DOWN);
    }
    tap(&mut control, KEY_ENTER);
    assert_eq!(window(&mut control).unwrap()["tile"], "maximized");
    // The menu's picture is drawn without trouble.
    alt_space(&mut control);
    let shot = compositor.runtime.path().join("window-menu.png");
    control.ok(json!({"cmd": "screenshot", "path": shot}));
    // Now Restore is the first row.
    tap(&mut control, KEY_ENTER);
    assert_eq!(window(&mut control).unwrap()["tile"], "floating");

    // Escape closes the menu and nothing happens; Enter then belongs to
    // the application again.
    alt_space(&mut control);
    tap(&mut control, KEY_ESC);
    tap(&mut control, KEY_ENTER);
    let before = window(&mut control).unwrap();
    assert_eq!(before["tile"], "floating");
    assert_eq!(before["minimized"], false);

    // Move: the arrow keys move the window, Ctrl for single pixels, and
    // Enter finishes.
    alt_space(&mut control);
    tap(&mut control, KEY_ENTER);
    tap(&mut control, KEY_RIGHT);
    tap(&mut control, KEY_DOWN);
    key(&mut control, KEY_LEFTCTRL, true);
    tap(&mut control, KEY_LEFT);
    key(&mut control, KEY_LEFTCTRL, false);
    tap(&mut control, KEY_ENTER);
    let after = window(&mut control).unwrap();
    assert_eq!(after["x"].as_i64().unwrap() - before["x"].as_i64().unwrap(), 23);
    assert_eq!(after["y"].as_i64().unwrap() - before["y"].as_i64().unwrap(), 24);
    tap(&mut control, KEY_RIGHT);
    assert_eq!(window(&mut control).unwrap()["x"], after["x"], "the move is over");

    // Minimize from the menu: Move, Size, Minimize.
    alt_space(&mut control);
    tap(&mut control, KEY_DOWN);
    tap(&mut control, KEY_DOWN);
    tap(&mut control, KEY_ENTER);
    assert_eq!(window(&mut control).unwrap()["minimized"], true);
}

/// Whether a program is on the PATH.
fn installed(program: &str) -> bool {
    std::env::var_os("PATH")
        .is_some_and(|path| std::env::split_paths(&path).any(|dir| dir.join(program).is_file()))
}

impl Control {
    /// Reads until the event `name` arrives and returns its data; replies
    /// and other events in between are skipped.
    fn event(&mut self, name: &str) -> Value {
        loop {
            let mut line = String::new();
            let read = self.reader.read_line(&mut line).unwrap_or_else(|err| panic!("no \"{name}\" event: {err}"));
            assert!(read > 0, "the connection closed before \"{name}\"");
            let message: Value = serde_json::from_str(&line).expect("a JSON line");
            if message["event"] == name {
                return message["data"].clone();
            }
        }
    }

    /// Sends a request without waiting for its reply.
    fn send(&mut self, request: Value) {
        self.reader.get_mut().write_all((request.to_string() + "\n").as_bytes()).unwrap();
    }
}

/// Runs grim (a screenshot tool that speaks wlr-screencopy) against a
/// compositor; returns whether it got its picture and where it is.
fn grim(compositor: &Compositor, name: &str, args: &[&str]) -> std::thread::JoinHandle<(bool, PathBuf)> {
    let path = compositor.runtime.path().join(name);
    let mut command = Command::new("grim");
    command
        .args(args)
        .arg(&path)
        .env("XDG_RUNTIME_DIR", compositor.runtime.path())
        .env("WAYLAND_DISPLAY", &compositor.display)
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    std::thread::spawn(move || (command.status().expect("grim runs").success(), path))
}

/// Width and height from a PNG file's header.
fn png_size(path: &Path) -> (u32, u32) {
    let bytes = std::fs::read(path).expect("the picture");
    assert_eq!(&bytes[..8], b"\x89PNG\r\n\x1a\n");
    let number = |at: usize| u32::from_be_bytes(bytes[at..at + 4].try_into().unwrap());
    (number(16), number(20))
}

const CAPTURE_CONFIG: &str = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[appearance]\nreduced_motion = true\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n";

#[test]
fn a_program_sees_the_screen_only_after_the_user_allowed_it() {
    if !installed("grim") {
        eprintln!("skipped: grim is not installed");
        return;
    }
    let compositor = Compositor::start(CAPTURE_CONFIG, "none");

    // Without a shell nobody can ask the user: the answer is no.
    let (ok, path) = grim(&compositor, "nobody.png", &[]).join().unwrap();
    assert!(!ok && !path.exists(), "no capture without a way to ask");

    let mut shell = compositor.control();
    let state = shell.ok(json!({"cmd": "subscribe"}));
    assert_eq!(state["capturing"]["programs"], json!([]));

    // Allowed: the picture has the output's size, and the shell is told
    // who is capturing.
    let shot = grim(&compositor, "allowed.png", &[]);
    let request = shell.event("capture-request");
    assert_eq!(request["program"], "grim");
    shell.send(json!({"cmd": "capture-answer", "request": request["id"], "allow": true}));
    assert_eq!(shell.event("capturing")["programs"], json!(["grim"]));
    let (ok, path) = shot.join().unwrap();
    assert!(ok);
    assert_eq!(png_size(&path), (800, 600));

    // Every run of the tool is asked about again. A region is cut out of
    // the output, with the pointer when that is wanted.
    let shot = grim(&compositor, "region.png", &["-c", "-g", "10,20 200x100"]);
    let request = shell.event("capture-request");
    shell.send(json!({"cmd": "capture-answer", "request": request["id"], "allow": true}));
    let (ok, path) = shot.join().unwrap();
    assert!(ok);
    assert_eq!(png_size(&path), (200, 100));

    // Refused: no picture, and the same tool is not asked about again at
    // once (the next question would have the next id; there is none).
    let shot = grim(&compositor, "refused.png", &[]);
    let request = shell.event("capture-request");
    let asked = request["id"].as_u64().unwrap();
    shell.send(json!({"cmd": "capture-answer", "request": asked, "allow": false}));
    let (ok, path) = shot.join().unwrap();
    assert!(!ok && !path.exists());
    let (ok, _) = grim(&compositor, "again.png", &[]).join().unwrap();
    assert!(!ok, "a refusal holds for a while");
    let mut other = compositor.control();
    let reply = other.call(json!({"cmd": "capture-answer", "request": asked + 1, "allow": true}));
    assert_eq!(reply["ok"], false, "no second question was asked: {reply}");
}

#[test]
fn nothing_is_captured_while_the_session_is_locked() {
    if !installed("grim") {
        eprintln!("skipped: grim is not installed");
        return;
    }
    let compositor = Compositor::start(CAPTURE_CONFIG, "none");
    let mut shell = compositor.control();
    shell.ok(json!({"cmd": "subscribe"}));
    let mut control = compositor.control();
    control.ok(json!({"cmd": "lock"}));
    let (ok, path) = grim(&compositor, "locked.png", &[]).join().unwrap();
    assert!(!ok && !path.exists());
    let reply = control.call(json!({"cmd": "capture-answer", "request": 1, "allow": true}));
    assert_eq!(reply["ok"], false, "the user is not even asked: {reply}");
}

#[test]
fn an_x11_application_gets_a_window_like_any_other() {
    // Needs the XWayland server and one small X11 program; without them
    // (a minimal build environment) there is nothing to test.
    if !installed("Xwayland") || !installed("xclock") {
        eprintln!("skipped: Xwayland or xclock is not installed");
        return;
    }
    let config = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[apps]\nfiles = [\"xclock\"]\n[appearance]\nreduced_motion = true\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n";
    let compositor = Compositor::start(config, "none");
    let mut control = compositor.control();
    // Super+E starts the "files" program, here an X11 clock. The compositor
    // gives it DISPLAY; XWayland comes up when the clock connects.
    const KEY_E: u32 = 18;
    key(&mut control, KEY_LEFTMETA, true);
    tap(&mut control, KEY_E);
    key(&mut control, KEY_LEFTMETA, false);
    let window = wait_for("the X11 window", || {
        control
            .ok(json!({"cmd": "windows"}))
            .as_array()
            .and_then(|list| list.first().cloned())
            .filter(|w| w["active"] == true)
    });
    assert_eq!(window["x11"], true);
    assert_eq!(window["app_id"], "XClock", "the X11 class is the application id");
    assert_eq!(window["tile"], "floating");
    let (width, height) = (window["width"].as_i64().unwrap(), window["height"].as_i64().unwrap());
    assert!(width >= 100 && height >= 132, "the frame adds a title bar: {width}x{height}");

    // It is managed like every window: maximized through the control
    // socket it fills the screen, and closing it removes it.
    let id = window["id"].clone();
    control.ok(json!({"cmd": "tile", "window": id, "tile": "maximized"}));
    let maximized = wait_for("the X11 window to be maximized", || {
        let w = control.ok(json!({"cmd": "windows"}))[0].clone();
        (w["tile"] == "maximized").then_some(w)
    });
    assert_eq!((maximized["width"].as_i64(), maximized["height"].as_i64()), (Some(800), Some(600)));
    let shot = compositor.runtime.path().join("x11.png");
    control.ok(json!({"cmd": "screenshot", "path": shot}));
    control.ok(json!({"cmd": "close", "window": id}));
    wait_for("the X11 window to close", || {
        (control.ok(json!({"cmd": "windows"})) == json!([])).then_some(())
    });
}

#[test]
fn x11_applications_draw_at_the_monitors_resolution_and_are_told_the_scale() {
    use x11rb::{
        connection::Connection as _,
        protocol::xproto::{AtomEnum, ConnectionExt as _},
    };
    if !installed("Xwayland") || !installed("xclock") {
        eprintln!("skipped: Xwayland or xclock is not installed");
        return;
    }
    // An 800x600 monitor at 200 %: the desktop is 400x300.
    let config = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[apps]\nfiles = [\"xclock\", \"-geometry\", \"200x200\"]\n[output]\nscale = 2.0\n[appearance]\nreduced_motion = true\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n";
    let compositor = Compositor::start(config, "none");
    let mut control = compositor.control();
    let x11 = wait_for("the X server", || {
        let version = control.ok(json!({"cmd": "version"}));
        version["x11"]["display"].is_u64().then(|| version["x11"].clone())
    });
    assert_eq!((x11["scaling"].as_str(), x11["scale"].as_f64(), x11["dpi"].as_u64()), (Some("native"), Some(2.0), Some(192)));
    let display = x11["display"].as_u64().unwrap();
    let (conn, screen) = x11rb::rust_connection::RustConnection::connect(Some(&format!(":{display}"))).expect("the X display");
    let root = conn.setup().roots[screen].root;
    let screen_size = |conn: &x11rb::rust_connection::RustConnection| {
        conn.get_geometry(root).ok()?.reply().ok().map(|g| (g.width, g.height))
    };
    // The X server sees the monitor's pixels, not the desktop's 400x300.
    wait_for("the X screen in the monitor's pixels", || (screen_size(&conn) == Some((800, 600))).then_some(()));
    // Xlib and Xft programs read the DPI from the resources...
    let resources = |conn: &x11rb::rust_connection::RustConnection| -> Option<String> {
        let reply = conn.get_property(false, root, AtomEnum::RESOURCE_MANAGER, AtomEnum::STRING, 0, 4096).ok()?.reply().ok()?;
        Some(String::from_utf8_lossy(&reply.value).into_owned())
    };
    wait_for("Xft.dpi 192", || resources(&conn).filter(|r| r.contains("Xft.dpi:\t192\n")).map(|_| ()));
    // ...and GTK, Qt, Java and Chromium from the window manager's settings.
    let selection = conn.intern_atom(false, b"_XSETTINGS_S0").unwrap().reply().unwrap().atom;
    let settings_atom = conn.intern_atom(false, b"_XSETTINGS_SETTINGS").unwrap().reply().unwrap().atom;
    let owner = conn.get_selection_owner(selection).unwrap().reply().unwrap().owner;
    assert_ne!(owner, 0, "the window manager owns the XSETTINGS selection");
    let settings = conn.get_property(false, owner, settings_atom, settings_atom, 0, 4096).unwrap().reply().unwrap().value;
    let after = |name: &[u8]| settings.windows(name.len()).position(|w| w == name).map(|at| settings[at + name.len()..].to_vec());
    let dpi = after(b"Xft/DPI").expect("Xft/DPI in XSETTINGS");
    assert!(dpi.windows(4).any(|w| w == (192 * 1024i32).to_le_bytes()), "192 DPI, in 1024ths");
    let factor = after(b"Gdk/WindowScalingFactor").expect("the GTK scale in XSETTINGS");
    assert!(factor.windows(4).any(|w| w == 2i32.to_le_bytes()));

    // A window of 200x200 X pixels covers 100x100 of the desktop, under
    // the frame's title bar.
    const KEY_E: u32 = 18;
    key(&mut control, KEY_LEFTMETA, true);
    tap(&mut control, KEY_E);
    key(&mut control, KEY_LEFTMETA, false);
    let window = wait_for("the X11 window", || {
        control.ok(json!({"cmd": "windows"})).as_array().and_then(|list| list.first().cloned()).filter(|w| w["width"] == 100)
    });
    let height = window["height"].as_i64().unwrap();
    assert!((100..=160).contains(&height), "100 under a title bar: {height}");

    // Input in the X server's pixels: a window of our own that listens for
    // clicks; a click 25 desktop points into it arrives 50 X pixels in.
    use x11rb::protocol::{
        xproto::{CreateWindowAux, EventMask, WindowClass},
        Event,
    };
    let ours = conn.generate_id().unwrap();
    let aux = CreateWindowAux::new().event_mask(EventMask::BUTTON_PRESS).background_pixel(conn.setup().roots[screen].white_pixel);
    conn.create_window(0, ours, root, 0, 0, 160, 160, 0, WindowClass::INPUT_OUTPUT, 0, &aux).unwrap();
    conn.map_window(ours).unwrap();
    conn.flush().unwrap();
    let placed = wait_for("our X11 window", || {
        control.ok(json!({"cmd": "windows"})).as_array()?.iter().find(|w| w["width"] == 80).cloned()
    });
    let bar = placed["height"].as_f64().unwrap() - 80.0;
    let (x, y) = (placed["x"].as_f64().unwrap() + 25.0, placed["y"].as_f64().unwrap() + bar + 25.0);
    control.ok(json!({"cmd": "pointer", "x": x, "y": y}));
    control.ok(json!({"cmd": "button", "button": 0x110, "pressed": true}));
    control.ok(json!({"cmd": "button", "button": 0x110, "pressed": false}));
    let press = wait_for("the click in X pixels", || match conn.poll_for_event().ok().flatten() {
        Some(Event::ButtonPress(press)) if press.event == ours => Some(press),
        _ => None,
    });
    assert_eq!((press.event_x, press.event_y), (50, 50), "25 desktop points are 50 X pixels at 200 %");
    conn.destroy_window(ours).unwrap();
    conn.flush().unwrap();
    wait_for("our window to go", || (control.ok(json!({"cmd": "windows"})).as_array()?.len() == 1).then_some(()));

    // "enlarge": the X server is told 100 % again, the window keeps its
    // place and size on the desktop and is drawn with half the pixels.
    compositor.user_config("[xwayland]\nscaling = \"enlarge\"\n");
    control.ok(json!({"cmd": "reload-config"}));
    wait_for("the X server at 100 %", || {
        (control.ok(json!({"cmd": "version"}))["x11"]["scale"].as_f64() == Some(1.0)).then_some(())
    });
    wait_for("the X screen in the desktop's size", || (screen_size(&conn) == Some((400, 300))).then_some(()));
    wait_for("Xft.dpi 96", || resources(&conn).filter(|r| r.contains("Xft.dpi:\t96\n") && !r.contains("192")).map(|_| ()));
    let same = control.ok(json!({"cmd": "windows"}))[0].clone();
    assert_eq!((same["x"].clone(), same["y"].clone(), same["width"].clone()), (window["x"].clone(), window["y"].clone(), window["width"].clone()));
}

#[test]
fn a_locked_session_stays_locked_when_the_lock_screen_dies() {
    // The lock program takes the lock and exits without unlocking, every
    // time it is started.
    let config = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = @HELPER@\n[policy]\nlock_idle_max_seconds = 0\n";
    let compositor = Compositor::start(config, "lock-and-die");
    let mut control = compositor.control();
    assert_eq!(control.ok(json!({"cmd": "version"}))["locked"], false);
    control.ok(json!({"cmd": "lock"}));
    // From the reply on, and across at least two crashed lock screens, the
    // session is never unlocked.
    let started = Instant::now();
    let mut samples = 0;
    while compositor.helper_output().matches("locked").count() < 2 {
        assert_eq!(control.ok(json!({"cmd": "version"}))["locked"], true, "unlocked after {:?}", started.elapsed());
        samples += 1;
        assert!(started.elapsed() < Duration::from_secs(30), "the lock screen was not restarted");
        std::thread::sleep(Duration::from_millis(100));
    }
    assert!(samples > 10, "only {samples} samples");
    assert_eq!(control.ok(json!({"cmd": "version"}))["locked"], true);
    assert!(!compositor.helper_output().contains("finished"), "a new lock screen must be able to take over");
}

#[test]
fn only_a_lock_client_unlocks_the_session() {
    let config = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = @HELPER@\n[policy]\nlock_idle_max_seconds = 0\n";
    let compositor = Compositor::start(config, "lock-and-unlock");
    let mut control = compositor.control();
    control.ok(json!({"cmd": "lock"}));
    assert_eq!(control.ok(json!({"cmd": "version"}))["locked"], true, "locked before the lock screen is even up");
    wait_for("the lock screen to unlock", || {
        (control.ok(json!({"cmd": "version"}))["locked"] == false).then_some(())
    });
    assert!(compositor.helper_output().contains("locked"));
}

#[test]
fn the_lock_screen_learns_whether_to_show_the_weather() {
    // The lock screen is a trusted client: it subscribes and finds
    // `[lock] show_weather` in the session's settings.
    for (setting, expected) in [("show_weather = false\n", "false"), ("", "true")] {
        let config = format!("[shell]\ncommand = []\n[lock]\nidle_seconds = 0\n{setting}command = @HELPER@\n[policy]\nlock_idle_max_seconds = 0\n");
        let compositor = Compositor::start(&config, "lock-settings");
        compositor.control().ok(json!({"cmd": "lock"}));
        let line = wait_for("the lock screen's settings", || {
            compositor.helper_output().lines().find(|line| line.starts_with("show_weather=")).map(str::to_owned)
        });
        assert_eq!(line, format!("show_weather={expected}"), "{setting:?}");
    }
}

/// The rest of a configuration whose shell is under test.
const NO_LOCK: &str = "[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\n";

#[test]
fn a_login_screen_that_keeps_failing_ends_the_compositor_with_its_own_status() {
    // The shell is the login screen (`--greeter`) and ends at once.
    let config = format!("[shell]\ncommand = [\"/bin/sh\", \"-c\", \"exit 7\", \"--greeter\"]\n{NO_LOCK}");
    let mut compositor = Compositor::start(&config, "none");
    // (Within the patience of `wait_for`: three starts and one pause.)
    assert_eq!(compositor.wait_for_exit(), Some(4), "{}", compositor.log());
    let log = compositor.log();
    let errors = error_lines(&log);
    assert_eq!(errors.len(), 1, "one line says why: {log}");
    for part in ["the login screen (/bin/sh -c exit 7 --greeter) ended 3 times in a row", "exit status: 7", "text login"] {
        assert!(errors[0].contains(part), "{part}: {}", errors[0]);
    }
    assert_eq!(log.matches("started the shell").count(), 3, "{log}");
    assert!(!compositor.control.exists(), "the control socket is removed on the way out");
}

#[test]
fn a_login_screen_that_cannot_be_started_ends_the_compositor_too() {
    let config = format!("[shell]\ncommand = [\"/nonexistent/boswas-shell\", \"--greeter\"]\n{NO_LOCK}");
    let mut compositor = Compositor::start(&config, "none");
    assert_eq!(compositor.wait_for_exit(), Some(4), "{}", compositor.log());
    let log = compositor.log();
    let errors = error_lines(&log);
    assert_eq!(errors.len(), 1, "{log}");
    assert!(errors[0].contains("it could not be started: /nonexistent/boswas-shell"), "{}", errors[0]);
}

#[test]
fn a_desktop_session_stays_when_its_shell_keeps_failing() {
    let config = format!("[shell]\ncommand = [\"/bin/sh\", \"-c\", \"exit 7\"]\n{NO_LOCK}");
    let mut compositor = Compositor::start(&config, "none");
    // The pauses grow: 2 s after the second failed start, 4 s after the third.
    for pause in ["tried again in 2 s", "tried again in 4 s"] {
        wait_for(pause, || compositor.log().contains(pause).then_some(()));
    }
    let log = compositor.log();
    assert!(log.contains("ended 3 times in a row right after it started (last: exit status: 7); the session stays"), "{log}");
    assert!(error_lines(&log).is_empty(), "{log}");
    // The session is still there for its applications.
    assert!(compositor.child.try_wait().unwrap().is_none(), "the compositor ended: {log}");
    let conn = compositor.wayland();
    let (mut queue, mut client, _toplevel) = open_window(&conn, "Still here", 0xff20_4060);
    let mut control = compositor.control();
    wait_for("the window", || {
        queue.roundtrip(&mut client).unwrap();
        control.raw("{\"cmd\":\"version\"}\n").filter(|reply| reply["ok"] == true)
    });
}

#[test]
fn a_shell_that_says_quit_and_leaves_ends_the_compositor_normally() {
    // What the login screen does after a successful login: it asks the
    // compositor to end and is gone before the compositor has read that.
    let config = format!("[shell]\ncommand = @HELPER@\n{NO_LOCK}");
    let mut compositor = Compositor::start(&config, "quit-and-leave");
    assert_eq!(compositor.wait_for_exit(), Some(0), "{}", compositor.log());
    let log = compositor.log();
    assert_eq!(log.matches("started the shell").count(), 1, "the shell is not started again: {log}");
    assert!(log.contains("boswas-compositor stopped"), "{log}");
    assert!(error_lines(&log).is_empty(), "{log}");
}

#[test]
fn the_login_screen_runs_no_x_server() {
    // What the shell is given as its X display, in a desktop session and on
    // the login screen.
    let display_of = |greeter: &str| {
        let script = "echo display=${DISPLAY:-none} > \\\"$BOSWAS_TEST_OUT\\\"; exec sleep 30";
        let config = format!("[shell]\ncommand = [\"/bin/sh\", \"-c\", \"{script}\"{greeter}]\n{NO_LOCK}");
        let compositor = Compositor::start(&config, "none");
        let output = wait_for("the shell", || Some(compositor.helper_output()).filter(|out| out.contains("display=")));
        (output.trim().to_owned(), compositor.log())
    };
    let (display, log) = display_of(", \"--greeter\"");
    assert_eq!(display, "display=none", "{log}");
    assert!(!log.contains("XWayland"), "the X server is not even looked for: {log}");
    if installed("Xwayland") {
        let (display, log) = display_of("");
        assert!(display.starts_with("display=:"), "{display}: {log}");
    }
}

#[cfg(feature = "udev")]
#[test]
fn without_a_seat_the_compositor_ends_with_the_start_up_status_and_says_why() {
    // libseat is told to use a seat daemon that is not there, so no seat
    // can be opened wherever this test runs.
    let runtime = tempfile::Builder::new().prefix("bw").tempdir_in("/tmp").unwrap();
    let config = runtime.path().join("compositor.toml");
    std::fs::write(&config, "[shell]\ncommand = []\n").unwrap();
    let started = Instant::now();
    let output = Command::new(env!("CARGO_BIN_EXE_boswas-compositor"))
        .args(["--backend", "udev", "--config"])
        .arg(&config)
        .env("XDG_RUNTIME_DIR", runtime.path())
        .env("LIBSEAT_BACKEND", "seatd")
        .env("SEATD_SOCK", runtime.path().join("no-seatd.sock"))
        .env_remove("WAYLAND_DISPLAY")
        .env_remove("WAYLAND_SOCKET")
        .env_remove("BOSWAS_LOG")
        .stdin(Stdio::null())
        .output()
        .expect("the compositor starts");
    let log = String::from_utf8_lossy(&output.stderr);
    assert_eq!(output.status.code(), Some(3), "{log}");
    assert!(started.elapsed() < Duration::from_secs(15), "it does not wait for a seat that cannot come: {:?}", started.elapsed());
    let errors = error_lines(&log);
    assert_eq!(errors.len(), 1, "one line says why: {log}");
    for part in ["no usable seat: no seat could be opened", "virtual terminal", "polkit is not running", "another display server"] {
        assert!(errors[0].contains(part), "{part}: {}", errors[0]);
    }
    // What libseat itself had to say is in the log, and quoted in the reason.
    assert!(log.lines().any(|line| line.contains(" libseat: ")), "{log}");
    assert!(errors[0].contains("libseat reported: "), "{}", errors[0]);
}

/// A window that records the keys it gets and can read the clipboard (for
/// the paste test).
#[derive(Default)]
struct Typist {
    configured: bool,
    /// The serial of the keyboard's arrival, needed to set the clipboard.
    entered: Option<u32>,
    /// Key strokes as (evdev key code, pressed).
    keys: Vec<(u32, bool)>,
    /// The clipboard as offered to this client.
    selection: Option<wl_data_offer::WlDataOffer>,
    /// What this client itself put on the clipboard.
    text: String,
    /// The locked modifiers the compositor last sent (Num Lock, Caps Lock).
    locked: Option<u32>,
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
            wl_keyboard::Event::Enter { serial, .. } => state.entered = Some(serial),
            wl_keyboard::Event::Leave { .. } => state.entered = None,
            wl_keyboard::Event::Key { key, state: wayland_client::WEnum::Value(pressed), .. } => {
                state.keys.push((key, pressed == wl_keyboard::KeyState::Pressed));
            }
            wl_keyboard::Event::Modifiers { mods_locked, .. } => state.locked = Some(mods_locked),
            _ => {}
        }
    }
}

impl Dispatch<wl_data_device::WlDataDevice, ()> for Typist {
    fn event(state: &mut Self, _: &wl_data_device::WlDataDevice, event: wl_data_device::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let wl_data_device::Event::Selection { id } = event {
            state.selection = id;
        }
    }

    wayland_client::event_created_child!(Typist, wl_data_device::WlDataDevice, [
        wl_data_device::EVT_DATA_OFFER_OPCODE => (wl_data_offer::WlDataOffer, ()),
    ]);
}

impl Dispatch<wl_data_source::WlDataSource, ()> for Typist {
    fn event(state: &mut Self, _: &wl_data_source::WlDataSource, event: wl_data_source::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let wl_data_source::Event::Send { fd, .. } = event {
            let mut pipe = std::fs::File::from(fd);
            let _ = pipe.write_all(state.text.as_bytes());
        }
    }
}

delegate_noop!(Typist: ignore wl_compositor::WlCompositor);
delegate_noop!(Typist: ignore wl_surface::WlSurface);
delegate_noop!(Typist: ignore wl_shm::WlShm);
delegate_noop!(Typist: ignore wl_shm_pool::WlShmPool);
delegate_noop!(Typist: ignore wl_buffer::WlBuffer);
delegate_noop!(Typist: ignore xdg_toplevel::XdgToplevel);
delegate_noop!(Typist: ignore wl_data_device_manager::WlDataDeviceManager);
delegate_noop!(Typist: ignore wl_data_offer::WlDataOffer);

/// A window of an application with the keyboard, which copies `text`.
struct Window {
    queue: wayland_client::EventQueue<Typist>,
    state: Typist,
}

impl Window {
    fn open(conn: &Connection, app_id: &str, text: &str) -> Self {
        let (globals, mut queue) = registry_queue_init::<Typist>(conn).unwrap();
        let qh = queue.handle();
        let compositor: wl_compositor::WlCompositor = globals.bind(&qh, 1..=4, ()).unwrap();
        let shm: wl_shm::WlShm = globals.bind(&qh, 1..=1, ()).unwrap();
        let wm: xdg_wm_base::XdgWmBase = globals.bind(&qh, 1..=3, ()).unwrap();
        let seat: wl_seat::WlSeat = globals.bind(&qh, 1..=7, ()).unwrap();
        let manager: wl_data_device_manager::WlDataDeviceManager = globals.bind(&qh, 1..=3, ()).unwrap();
        let device = manager.get_data_device(&seat, &qh, ());
        let surface = compositor.create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let toplevel = xdg.get_toplevel(&qh, ());
        toplevel.set_app_id(app_id.into());
        surface.commit();
        let mut state = Typist { text: text.into(), ..Typist::default() };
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
        window.until("the keyboard", |s| s.entered.is_some());
        // Copy: this window's text goes on the clipboard.
        let source = manager.create_data_source(&qh, ());
        source.offer("text/plain;charset=utf-8".into());
        device.set_selection(Some(&source), window.state.entered.unwrap());
        window.until("the clipboard", |s| s.selection.is_some());
        // The objects live as long as the connection.
        std::mem::forget((toplevel, xdg, surface, source, buffer, pool, device));
        window
    }

    fn until(&mut self, what: &str, done: impl Fn(&Typist) -> bool) {
        let deadline = Instant::now() + Duration::from_secs(15);
        while !done(&self.state) {
            assert!(Instant::now() < deadline, "timed out waiting for {what}");
            self.queue.roundtrip(&mut self.state).unwrap();
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    /// What a paste here would insert: the clipboard's text.
    fn read_clipboard(&mut self) -> String {
        let offer = self.state.selection.clone().expect("something is on the clipboard");
        let (mut reader, writer) = UnixStream::pair().unwrap();
        use std::os::fd::AsFd;
        offer.receive("text/plain;charset=utf-8".into(), writer.as_fd());
        self.queue.roundtrip(&mut self.state).unwrap();
        drop(writer);
        reader.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
        let mut text = String::new();
        use std::io::Read;
        reader.read_to_string(&mut text).unwrap();
        text
    }
}

#[test]
fn the_shell_pastes_into_the_focused_window_with_the_key_that_pastes_there() {
    const CTRL: u32 = 29;
    const SHIFT: u32 = 42;
    const V: u32 = 47;
    let config = "[shell]\ncommand = @HELPER@\n[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\n";
    let compositor = Compositor::start(config, "paster");
    wait_for("the helper", || compositor.helper_output().contains("ready").then_some(()));
    let go = |n: u32| std::fs::write(compositor.runtime.path().join(format!("go-{n}")), "").unwrap();
    let reply = |n: u32| {
        wait_for("the paste's reply", || {
            compositor.helper_output().lines().find(|l| l.starts_with(&format!("paste {n} "))).map(str::to_owned)
        })
    };

    // An editor: Ctrl+V, and what it reads is what was copied.
    let conn = compositor.wayland();
    let mut editor = Window::open(&conn, "com.boswas.TextEditor", "copied in the editor");
    editor.state.keys.clear();
    go(1);
    assert_eq!(reply(1), "paste 1 ok=true keys=\"ctrl+v\" error=null");
    editor.until("the paste keys", |s| s.keys.len() >= 4);
    assert_eq!(editor.state.keys, [(CTRL, true), (V, true), (V, false), (CTRL, false)]);
    assert_eq!(editor.read_clipboard(), "copied in the editor");

    // A terminal: Ctrl+Shift+V.
    let conn2 = compositor.wayland();
    let mut terminal = Window::open(&conn2, "foot", "copied in the terminal");
    terminal.state.keys.clear();
    go(2);
    assert_eq!(reply(2), "paste 2 ok=true keys=\"ctrl+shift+v\" error=null");
    terminal.until("the paste keys", |s| s.keys.len() >= 6);
    assert_eq!(terminal.state.keys, [(CTRL, true), (SHIFT, true), (V, true), (V, false), (SHIFT, false), (CTRL, false)]);
    assert_eq!(terminal.read_clipboard(), "copied in the terminal");
    editor.queue.roundtrip(&mut editor.state).unwrap();
    assert_eq!(editor.state.keys.len(), 4, "the editor, without the keyboard, got nothing more: {:?}", editor.state.keys);

    // Locked: nothing is pasted anywhere.
    compositor.control().ok(json!({"cmd": "lock"}));
    terminal.state.keys.clear();
    go(3);
    assert_eq!(reply(3), "paste 3 ok=false keys=null error=\"the session is locked\"");
    std::thread::sleep(Duration::from_millis(300));
    terminal.queue.roundtrip(&mut terminal.state).unwrap();
    assert!(terminal.state.keys.is_empty(), "{:?}", terminal.state.keys);
}

// ---------------------------------------------------------------------------
// The shell round: Num Lock, night light now, Windows shortcuts, projection
// ---------------------------------------------------------------------------

/// A configuration where the test's control connection is trusted and no
/// shell or lock screen runs.
const TRUSTED: &str = "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[appearance]\nreduced_motion = true\n[policy]\nlock_idle_max_seconds = 0\nprivileged_protocols = \"all\"\n";

impl Compositor {
    /// Writes the user's configuration file a reload reads.
    fn user_config(&self, text: &str) {
        let dir = self.runtime.path().join("config/boswas");
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("compositor.toml"), text).unwrap();
    }
}

const KEY_NUMLOCK: u32 = 69;

#[test]
fn the_shortcut_editor_records_a_combination_instead_of_running_it() {
    const KEY_E: u32 = 18;
    const KEY_J: u32 = 36;
    const KEY_L: u32 = 38;
    const KEY_ESC: u32 = 1;
    let compositor = Compositor::start(TRUSTED, "none");
    let mut keys = compositor.control();
    // Sends a request without waiting for its answer, which comes later.
    let ask = |control: &mut Control, request: Value| {
        control.reader.get_mut().write_all((request.to_string() + "\n").as_bytes()).unwrap();
    };
    let answer = |control: &mut Control| -> Value {
        let mut line = String::new();
        control.reader.read_line(&mut line).expect("an answer");
        serde_json::from_str(&line).unwrap()
    };

    // Nobody's window has the keyboard: the test process may not record.
    let mut editor = compositor.control();
    let refused = editor.call(json!({"cmd": "capture-keys", "id": 1}));
    assert_eq!(refused["ok"], false, "{refused}");

    // With its window focused it may; Super+E is recorded, not run, and
    // the window does not get the E.
    let conn = compositor.wayland();
    let mut window = Window::open(&conn, "com.boswas.ControlCenter", "x");
    window.state.keys.clear();
    ask(&mut editor, json!({"cmd": "capture-keys", "id": 2}));
    std::thread::sleep(Duration::from_millis(100));
    key(&mut keys, KEY_LEFTMETA, true);
    tap(&mut keys, KEY_E);
    key(&mut keys, KEY_LEFTMETA, false);
    let recorded = answer(&mut editor);
    assert_eq!(recorded, json!({"id": 2, "ok": true, "data": {"keys": "Super+E", "unusable": null}}));
    window.until("the Super key's release", |s| s.keys.contains(&(KEY_LEFTMETA, false)));
    assert!(!window.state.keys.iter().any(|(code, _)| *code == KEY_E), "{:?}", window.state.keys);
    assert_eq!(control_windows(&mut keys), 1, "Super+E started nothing");

    // Escape on its own cancels; a combination that cannot be a shortcut
    // is recorded with the reason.
    ask(&mut editor, json!({"cmd": "capture-keys", "id": 3}));
    std::thread::sleep(Duration::from_millis(100));
    tap(&mut keys, KEY_ESC);
    assert_eq!(answer(&mut editor)["data"]["cancelled"], true);
    ask(&mut editor, json!({"cmd": "capture-keys", "id": 4}));
    std::thread::sleep(Duration::from_millis(100));
    tap(&mut keys, KEY_J);
    let typing = answer(&mut editor);
    assert_eq!(typing["data"]["keys"], "J");
    assert!(typing["data"]["unusable"].is_string(), "{typing}");

    // Super+L is never recorded: it locks, and locking ends the recording.
    ask(&mut editor, json!({"cmd": "capture-keys", "id": 5, "seconds": 20}));
    std::thread::sleep(Duration::from_millis(100));
    key(&mut keys, KEY_LEFTMETA, true);
    tap(&mut keys, KEY_L);
    key(&mut keys, KEY_LEFTMETA, false);
    let locked = answer(&mut editor);
    assert_eq!(locked["data"]["cancelled"], true, "{locked}");
    assert_eq!(keys.ok(json!({"cmd": "version"}))["locked"], true);
    let refused = editor.call(json!({"cmd": "capture-keys", "id": 6}));
    assert_eq!(refused["ok"], false, "not while locked: {refused}");
}

#[test]
fn switch_user_locks_the_session_before_the_sign_in_screen_starts() {
    let config = format!("{TRUSTED}[switch_user]\ncommand = @HELPER@\n");
    let compositor = Compositor::start(&config, "switch-user");
    let mut control = compositor.control();
    let version = control.ok(json!({"cmd": "version"}));
    assert_eq!((version["switch_user"].clone(), version["locked"].clone()), (json!(true), json!(false)));
    let mut events = compositor.control();
    events.ok(json!({"cmd": "subscribe"}));
    control.ok(json!({"cmd": "switch-user"}));
    // The program that starts the sign-in screen found the session locked.
    wait_for("the switch command", || compositor.helper_output().contains("switch-user started").then_some(()));
    assert!(compositor.helper_output().contains("locked=true"), "{}", compositor.helper_output());
    // Its answer comes back for the lock screen.
    let answer = loop {
        let mut line = String::new();
        events.reader.read_line(&mut line).expect("an event");
        let event: Value = serde_json::from_str(&line).unwrap();
        if event["event"] == "switch-user" {
            break event["data"].clone();
        }
    };
    assert_eq!(answer, json!({"ok": true, "message": "A sign-in screen for another person was started."}));
    assert_eq!(control.ok(json!({"cmd": "version"}))["locked"], true, "and stays locked");
    // The public side cannot ask for it.
    let public = Compositor::start(LOCKED_DOWN, "none");
    let refused = public.control().call(json!({"cmd": "switch-user"}));
    assert_eq!(refused["ok"], false);
    assert_eq!(public.control().ok(json!({"cmd": "version"}))["locked"], false);
}

/// How many windows the compositor lists.
fn control_windows(control: &mut Control) -> usize {
    control.ok(json!({"cmd": "windows"})).as_array().map_or(0, Vec::len)
}

#[test]
fn num_lock_is_on_as_the_setting_says_at_start_and_after_a_change_in_settings() {
    let compositor = Compositor::start(&format!("{TRUSTED}[keyboard]\nnumlock = true\n"), "none");
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let mut window = Window::open(&conn, "com.boswas.test", "x");
    window.until("the modifiers", |s| s.locked.is_some());
    assert_ne!(window.state.locked, Some(0), "Num Lock is locked as the session starts");
    // Settings turns it off: the reload applies it.
    compositor.user_config("[keyboard]\nnumlock = false\n");
    control.ok(json!({"cmd": "reload-config"}));
    window.until("Num Lock off", |s| s.locked == Some(0));
    // Turned on by hand, it stays on over a reload that leaves the setting
    // as it was (a new keymap would start with it off).
    tap(&mut control, KEY_NUMLOCK);
    window.until("Num Lock on by hand", |s| s.locked.is_some_and(|m| m != 0));
    control.ok(json!({"cmd": "reload-config"}));
    window.queue.roundtrip(&mut window.state).unwrap();
    window.until("the reload's modifiers", |s| s.locked.is_some());
    assert_ne!(window.state.locked, Some(0), "kept over the reload");
}

/// Local time `minutes` after midnight, as `HH:MM`.
fn clock(minutes: u32) -> String {
    format!("{:02}:{:02}", (minutes / 60) % 24, minutes % 60)
}

#[test]
fn night_light_turned_on_now_holds_against_the_schedule_until_settings_change_it() {
    use chrono::Timelike;
    let now = chrono::Local::now();
    let minutes = now.hour() * 60 + now.minute();
    // A schedule that begins in two hours: night light is switched on but
    // the screens are neutral now.
    let later = format!("[night_light]\nenabled = true\nscheduled = true\nfrom = \"{}\"\nto = \"{}\"\n", clock(minutes + 120), clock(minutes + 240));
    let compositor = Compositor::start(&format!("{TRUSTED}{later}"), "none");
    let mut control = compositor.control();
    let state = control.ok(json!({"cmd": "night-light", "active": true}));
    assert_eq!((state["active"].clone(), state["override"].clone(), state["enabled"].clone()), (json!(true), json!(true), json!(true)), "{state}");
    assert_eq!(state["available"], false, "the headless backend cannot tint");
    let state = control.ok(json!({"cmd": "night-light", "active": false}));
    assert_eq!((state["active"].clone(), state["override"].clone()), (json!(false), json!(false)), "the schedule agrees: no override");

    // Inside the schedule (Settings changed it): on; turned off now, it
    // stays off over a reload that keeps the settings.
    let inside = format!("[night_light]\nenabled = true\nscheduled = true\nfrom = \"{}\"\nto = \"{}\"\n", clock(minutes + 1440 - 60), clock(minutes + 60));
    compositor.user_config(&inside);
    control.ok(json!({"cmd": "reload-config"}));
    let state = control.ok(json!({"cmd": "night-light", "active": false}));
    assert_eq!((state["active"].clone(), state["override"].clone()), (json!(false), json!(true)), "{state}");
    control.ok(json!({"cmd": "reload-config"}));
    let state = control.ok(json!({"cmd": "night-light", "temperature": 4500, "enabled": true}));
    assert_eq!(state["active"], false, "a reload with the same settings keeps the choice: {state}");
    // A change in Settings ends it.
    compositor.user_config(&format!("{inside}temperature = 3500\n"));
    control.ok(json!({"cmd": "reload-config"}));
    let state = control.ok(json!({"cmd": "night-light", "temperature": 3500, "enabled": true}));
    assert_eq!((state["active"].clone(), state["override"].clone()), (json!(true), json!(false)), "{state}");
}

/// Reads a subscribed connection until the event `name` arrives.
fn next_event(control: &mut Control, name: &str) -> Value {
    let deadline = Instant::now() + Duration::from_secs(10);
    loop {
        assert!(Instant::now() < deadline, "no \"{name}\" event");
        let mut line = String::new();
        control.reader.read_line(&mut line).expect("an event");
        let message: Value = serde_json::from_str(&line).unwrap_or_default();
        if message["event"] == name {
            return message["data"].clone();
        }
    }
}

#[test]
fn the_windows_shortcuts_reach_the_shell_and_manage_the_windows() {
    const KEY_S: u32 = 31;
    const KEY_X: u32 = 45;
    const KEY_T: u32 = 20;
    const KEY_B: u32 = 48;
    const KEY_P: u32 = 25;
    const KEY_D: u32 = 32;
    const KEY_HOME: u32 = 102;
    const KEY_DELETE: u32 = 111;
    const KEY_LEFTSHIFT: u32 = 42;
    let compositor = Compositor::start(TRUSTED, "none");
    let mut control = compositor.control();
    let mut shell = compositor.control();
    shell.ok(json!({"cmd": "subscribe"}));
    let chord = |control: &mut Control, keys: &[u32]| {
        for code in keys {
            key(control, *code, true);
        }
        for code in keys.iter().rev() {
            key(control, *code, false);
        }
    };
    // What the shell shows.
    chord(&mut control, &[KEY_LEFTMETA, KEY_S]);
    next_event(&mut shell, "search");
    chord(&mut control, &[KEY_LEFTMETA, KEY_X]);
    next_event(&mut shell, "quick-links");
    chord(&mut control, &[KEY_LEFTMETA, KEY_LEFTALT, KEY_D]);
    next_event(&mut shell, "calendar");
    chord(&mut control, &[KEY_LEFTMETA, KEY_T]);
    assert_eq!(next_event(&mut shell, "focus-taskbar")["area"], "apps");
    chord(&mut control, &[KEY_LEFTMETA, KEY_B]);
    assert_eq!(next_event(&mut shell, "focus-taskbar")["area"], "tray");
    chord(&mut control, &[KEY_LEFTCTRL, KEY_LEFTALT, KEY_DELETE]);
    next_event(&mut shell, "security");
    chord(&mut control, &[KEY_LEFTMETA, KEY_P]);
    assert_eq!(next_event(&mut shell, "projection"), json!({"outputs": 1, "mode": "extend"}));

    // Projection with one monitor: only "PC screen only" and "Extend".
    let reply = control.call(json!({"cmd": "project", "mode": "second-only"}));
    assert_eq!(reply["ok"], false, "{reply}");
    assert_eq!(control.ok(json!({"cmd": "project", "mode": "pc-only"}))["mode"], "pc-only");
    assert_eq!(control.ok(json!({"cmd": "projection"})), json!({"outputs": 1, "mode": "pc-only"}));

    // Super+Home: every window but the active one goes; again, they come back.
    let conn = compositor.wayland();
    let (mut first_queue, mut first_client, _first) = open_window(&conn, "First", 0xFF40_4040);
    let second_conn = compositor.wayland();
    let (mut second_queue, mut second_client, _second) = open_window(&second_conn, "Second", 0xFF80_8080);
    let mut pump = |control: &mut Control| {
        first_queue.roundtrip(&mut first_client).unwrap();
        second_queue.roundtrip(&mut second_client).unwrap();
        control.ok(json!({"cmd": "windows"}))
    };
    let window = |windows: &Value, title: &str| windows.as_array().unwrap().iter().find(|w| w["title"] == title).cloned().unwrap();
    wait_for("both windows", || (pump(&mut control).as_array().unwrap().len() == 2).then_some(()));
    chord(&mut control, &[KEY_LEFTMETA, KEY_HOME]);
    let windows = pump(&mut control);
    assert_eq!(window(&windows, "First")["minimized"], true);
    assert_eq!((window(&windows, "Second")["minimized"].clone(), window(&windows, "Second")["active"].clone()), (json!(false), json!(true)));
    chord(&mut control, &[KEY_LEFTMETA, KEY_HOME]);
    let windows = pump(&mut control);
    assert_eq!(window(&windows, "First")["minimized"], false, "Super+Home again brings it back");
    assert_eq!(window(&windows, "Second")["active"], true, "the active window stays in front");

    // Super+Shift+Up: the whole height, at its place; Super+Shift+Down: back,
    // then minimised.
    let before = window(&pump(&mut control), "Second");
    assert!(before["y"].as_i64().unwrap() > 0, "{before}");
    chord(&mut control, &[KEY_LEFTMETA, KEY_LEFTSHIFT, KEY_UP]);
    let stretched = window(&pump(&mut control), "Second");
    assert_eq!((stretched["x"].clone(), stretched["y"].clone(), stretched["tile"].clone()), (before["x"].clone(), json!(0), json!("floating")));
    chord(&mut control, &[KEY_LEFTMETA, KEY_LEFTSHIFT, KEY_DOWN]);
    let back = window(&pump(&mut control), "Second");
    assert_eq!((back["x"].clone(), back["y"].clone()), (before["x"].clone(), before["y"].clone()));
    chord(&mut control, &[KEY_LEFTMETA, KEY_LEFTSHIFT, KEY_DOWN]);
    assert_eq!(window(&pump(&mut control), "Second")["minimized"], true);
}

/// Not a test of its own: the body of the helper program the compositor
/// starts in the tests above (this binary with `--ignored --exact`).
#[test]
#[ignore = "helper program for the tests above"]
fn trusted_helper() {
    let Ok(role) = std::env::var("BOSWAS_TEST_ROLE") else {
        return;
    };
    let out = PathBuf::from(std::env::var("BOSWAS_TEST_OUT").unwrap());
    let report = |line: &str| {
        let mut file = std::fs::OpenOptions::new().create(true).append(true).open(&out).unwrap();
        writeln!(file, "{line}").unwrap();
    };
    if role == "switch-user" {
        // Started as [switch_user] command, as boswas-sysops would be: it
        // finds the session locked already, and answers in sysops' JSON Lines.
        let socket = std::env::var("BOSWAS_COMPOSITOR_SOCKET").expect("the public control socket");
        let version = Control::connect(Path::new(&socket)).call(json!({"cmd": "version"}));
        report(&format!("switch-user started; locked={}", version["data"]["locked"]));
        println!("{}", json!({"type": "start", "operation": "switch-user"}));
        println!("{}", json!({"type": "result", "ok": true, "code": "OK", "message": "A sign-in screen for another person was started."}));
        return;
    }
    // The trusted Wayland connection the compositor handed over.
    let conn = Connection::connect_to_env().expect("WAYLAND_SOCKET");
    match role.as_str() {
        "shell" => {
            for interface in globals_of(&conn) {
                report(&format!("global {interface}"));
            }
            use std::os::fd::FromRawFd;
            let fd: i32 = std::env::var("BOSWAS_COMPOSITOR_FD").unwrap().parse().unwrap();
            // SAFETY: the descriptor was passed to this process by the
            // compositor for exactly this use.
            let stream = unsafe { UnixStream::from_raw_fd(fd) };
            stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
            let mut control = Control {
                reader: BufReader::new(stream),
            };
            let version = control.call(json!({"cmd": "version"}));
            report(&format!("ipc version trusted={}", version["data"]["trusted"]));
            for cmd in ["windows", "subscribe"] {
                report(&format!("ipc {cmd} ok={}", control.call(json!({"cmd": cmd}))["ok"]));
            }
            report("done");
            // Stay alive like a shell would; the compositor is killed by the test.
            std::thread::sleep(Duration::from_secs(60));
        }
        "quit-and-leave" => {
            use std::os::fd::FromRawFd;
            let fd: i32 = std::env::var("BOSWAS_COMPOSITOR_FD").unwrap().parse().unwrap();
            // SAFETY: the descriptor was passed to this process by the
            // compositor for exactly this use.
            let mut stream = unsafe { UnixStream::from_raw_fd(fd) };
            stream.write_all(b"{\"cmd\":\"quit\"}\n").unwrap();
            // Closed at once: the request and the end of the connection
            // reach the compositor together.
            drop(stream);
            std::thread::sleep(Duration::from_millis(300));
        }
        "lock-settings" => {
            use std::os::fd::FromRawFd;
            let fd: i32 = std::env::var("BOSWAS_COMPOSITOR_FD").unwrap().parse().unwrap();
            // SAFETY: the descriptor was passed to this process by the
            // compositor for exactly this use.
            let stream = unsafe { UnixStream::from_raw_fd(fd) };
            stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
            let mut control = Control {
                reader: BufReader::new(stream),
            };
            let reply = control.call(json!({"cmd": "subscribe"}));
            report(&format!("show_weather={}", reply["data"]["appearance"]["lock"]["show_weather"]));
            // Until the compositor is gone (or ten quiet seconds).
            let mut line = String::new();
            while matches!(control.reader.read_line(&mut line), Ok(n) if n > 0) {
                line.clear();
            }
        }
        "paster" => {
            use std::os::fd::FromRawFd;
            let fd: i32 = std::env::var("BOSWAS_COMPOSITOR_FD").unwrap().parse().unwrap();
            // SAFETY: the descriptor was passed to this process by the
            // compositor for exactly this use.
            let stream = unsafe { UnixStream::from_raw_fd(fd) };
            stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
            let mut control = Control {
                reader: BufReader::new(stream),
            };
            report("ready");
            // Each "go-N" file the test writes asks for one paste.
            let dir = out.parent().unwrap().to_owned();
            for n in 1..=3 {
                let go = dir.join(format!("go-{n}"));
                let deadline = Instant::now() + Duration::from_secs(30);
                while !go.exists() && Instant::now() < deadline {
                    std::thread::sleep(Duration::from_millis(20));
                }
                let reply = control.call(json!({"cmd": "paste"}));
                report(&format!("paste {n} ok={} keys={} error={}", reply["ok"], reply["data"]["keys"], reply["error"]));
            }
            std::thread::sleep(Duration::from_secs(30));
        }
        "lock-and-die" | "lock-and-unlock" => {
            let (globals, mut queue) = registry_queue_init::<Client>(&conn).unwrap();
            let qh = queue.handle();
            let manager: ext_session_lock_manager_v1::ExtSessionLockManagerV1 = globals.bind(&qh, 1..=1, ()).unwrap();
            let lock = manager.lock(&qh, ());
            let mut client = Client::default();
            while client.locked.is_none() {
                queue.blocking_dispatch(&mut client).unwrap();
            }
            report(if client.locked == Some(true) { "locked" } else { "finished" });
            if role == "lock-and-unlock" && client.locked == Some(true) {
                std::thread::sleep(Duration::from_millis(300));
                lock.unlock_and_destroy();
                queue.roundtrip(&mut client).unwrap();
            }
            // "lock-and-die": exit here, holding the lock, like a crash.
        }
        _ => {}
    }
}

// ---------------------------------------------------------------------------
// Drag and drop between two applications
// ---------------------------------------------------------------------------

/// A window that can start a drag or take a drop.
#[derive(Default)]
struct Dragger {
    configured: bool,
    /// The size the compositor asked for (tiled).
    size: (i32, i32),
    /// The serial of the last button press on this window.
    pressed: Option<u32>,
    /// The drag over this window: its offer, its serial and the types offered.
    over: Option<(wl_data_offer::WlDataOffer, u32)>,
    types: Vec<String>,
    dropped: bool,
    /// What this window drags.
    payload: String,
    finished: bool,
    cancelled: bool,
}

impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for Dragger {
    fn event(_: &mut Self, _: &wl_registry::WlRegistry, _: wl_registry::Event, _: &GlobalListContents, _: &Connection, _: &QueueHandle<Self>) {}
}

impl Dispatch<xdg_wm_base::XdgWmBase, ()> for Dragger {
    fn event(_: &mut Self, base: &xdg_wm_base::XdgWmBase, event: xdg_wm_base::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_wm_base::Event::Ping { serial } = event {
            base.pong(serial);
        }
    }
}

impl Dispatch<xdg_surface::XdgSurface, ()> for Dragger {
    fn event(state: &mut Self, surface: &xdg_surface::XdgSurface, event: xdg_surface::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_surface::Event::Configure { serial } = event {
            surface.ack_configure(serial);
            state.configured = true;
        }
    }
}

impl Dispatch<xdg_toplevel::XdgToplevel, ()> for Dragger {
    fn event(state: &mut Self, _: &xdg_toplevel::XdgToplevel, event: xdg_toplevel::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_toplevel::Event::Configure { width, height, .. } = event {
            if width > 0 && height > 0 {
                state.size = (width, height);
            }
        }
    }
}

impl Dispatch<wl_seat::WlSeat, ()> for Dragger {
    fn event(_: &mut Self, seat: &wl_seat::WlSeat, event: wl_seat::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        if let wl_seat::Event::Capabilities { capabilities: wayland_client::WEnum::Value(caps) } = event {
            if caps.contains(wl_seat::Capability::Pointer) {
                seat.get_pointer(qh, ());
            }
        }
    }
}

impl Dispatch<wl_pointer::WlPointer, ()> for Dragger {
    fn event(state: &mut Self, _: &wl_pointer::WlPointer, event: wl_pointer::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let wl_pointer::Event::Button { serial, state: wayland_client::WEnum::Value(wl_pointer::ButtonState::Pressed), .. } = event {
            state.pressed = Some(serial);
        }
    }
}

impl Dispatch<wl_data_device::WlDataDevice, ()> for Dragger {
    fn event(state: &mut Self, _: &wl_data_device::WlDataDevice, event: wl_data_device::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wl_data_device::Event::Enter { serial, id: Some(offer), .. } => state.over = Some((offer, serial)),
            wl_data_device::Event::Leave => state.over = None,
            wl_data_device::Event::Drop => state.dropped = true,
            _ => {}
        }
    }

    wayland_client::event_created_child!(Dragger, wl_data_device::WlDataDevice, [
        wl_data_device::EVT_DATA_OFFER_OPCODE => (wl_data_offer::WlDataOffer, ()),
    ]);
}

impl Dispatch<wl_data_offer::WlDataOffer, ()> for Dragger {
    fn event(state: &mut Self, _: &wl_data_offer::WlDataOffer, event: wl_data_offer::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let wl_data_offer::Event::Offer { mime_type } = event {
            state.types.push(mime_type);
        }
    }
}

impl Dispatch<wl_data_source::WlDataSource, ()> for Dragger {
    fn event(state: &mut Self, _: &wl_data_source::WlDataSource, event: wl_data_source::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wl_data_source::Event::Send { fd, .. } => {
                let mut pipe = std::fs::File::from(fd);
                let _ = pipe.write_all(state.payload.as_bytes());
            }
            wl_data_source::Event::DndFinished => state.finished = true,
            wl_data_source::Event::Cancelled => state.cancelled = true,
            _ => {}
        }
    }
}

delegate_noop!(Dragger: ignore wl_compositor::WlCompositor);
delegate_noop!(Dragger: ignore wl_surface::WlSurface);
delegate_noop!(Dragger: ignore wl_shm::WlShm);
delegate_noop!(Dragger: ignore wl_shm_pool::WlShmPool);
delegate_noop!(Dragger: ignore wl_buffer::WlBuffer);
delegate_noop!(Dragger: ignore wl_data_device_manager::WlDataDeviceManager);

struct DragWindow {
    queue: wayland_client::EventQueue<Dragger>,
    state: Dragger,
    surface: wl_surface::WlSurface,
    device: wl_data_device::WlDataDevice,
    manager: wl_data_device_manager::WlDataDeviceManager,
}

impl DragWindow {
    fn open(conn: &Connection, title: &str, payload: &str) -> Self {
        let (globals, mut queue) = registry_queue_init::<Dragger>(conn).unwrap();
        let qh = queue.handle();
        let compositor: wl_compositor::WlCompositor = globals.bind(&qh, 1..=4, ()).unwrap();
        let wm: xdg_wm_base::XdgWmBase = globals.bind(&qh, 1..=3, ()).unwrap();
        let seat: wl_seat::WlSeat = globals.bind(&qh, 1..=7, ()).unwrap();
        let manager: wl_data_device_manager::WlDataDeviceManager = globals.bind(&qh, 3..=3, ()).unwrap();
        let device = manager.get_data_device(&seat, &qh, ());
        let surface = compositor.create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let toplevel = xdg.get_toplevel(&qh, ());
        toplevel.set_title(title.into());
        toplevel.set_app_id("com.boswas.test".into());
        surface.commit();
        let mut state = Dragger { payload: payload.into(), size: (320, 200), ..Dragger::default() };
        while !state.configured {
            queue.blocking_dispatch(&mut state).unwrap();
        }
        let mut window = Self { queue, state, surface, device, manager };
        window.redraw(conn);
        window
    }

    fn redraw(&mut self, conn: &Connection) {
        let (w, h) = self.state.size;
        draw(conn, &mut self.queue, &mut self.state, &self.surface, w, h, 0xFF80_8080);
    }

    fn until(&mut self, what: &str, done: impl Fn(&Dragger) -> bool) {
        let deadline = Instant::now() + Duration::from_secs(10);
        while !done(&self.state) {
            assert!(Instant::now() < deadline, "timed out waiting for {what}");
            self.queue.roundtrip(&mut self.state).unwrap();
            std::thread::sleep(Duration::from_millis(10));
        }
    }
}

#[test]
fn a_drag_from_one_application_drops_into_another() {
    // The Dell G15 5520 (3.0~alpha1): dragging a picture from one
    // application into another did nothing. Between two Wayland
    // applications the drag goes through the compositor: the target is
    // offered the source's types, and the drop hands it the data.
    const BTN_LEFT: i64 = 0x110;
    let compositor = Compositor::start(TRUSTED, "none");
    let mut control = compositor.control();
    let conn = compositor.wayland();
    let mut source = DragWindow::open(&conn, "Drag source", "a picture's address");
    let mut target = DragWindow::open(&conn, "Drop target", "");
    let list = wait_for("both windows", || {
        let list = control.ok(json!({"cmd": "windows"}));
        (list.as_array()?.len() == 2).then_some(list)
    });
    let id = |title: &str| list.as_array().unwrap().iter().find(|w| w["title"] == title).unwrap()["id"].clone();
    control.ok(json!({"cmd": "tile", "window": id("Drag source"), "tile": "left"}));
    control.ok(json!({"cmd": "tile", "window": id("Drop target"), "tile": "right"}));
    for window in [&mut source, &mut target] {
        window.until("the tiled size", |s| s.size.0 >= 380);
        window.redraw(&conn);
    }
    let centre = |control: &mut Control, title: &str| -> (f64, f64) {
        let list = control.ok(json!({"cmd": "windows"}));
        let w = list.as_array().unwrap().iter().find(|w| w["title"] == title).unwrap().clone();
        let (x, y, width, height) = (w["x"].as_f64().unwrap(), w["y"].as_f64().unwrap(), w["width"].as_f64().unwrap(), w["height"].as_f64().unwrap());
        (x + width / 2.0, y + height / 2.0)
    };

    // Press on the source; it starts a drag of text with that serial.
    let (sx, sy) = centre(&mut control, "Drag source");
    control.ok(json!({"cmd": "pointer", "x": sx, "y": sy}));
    control.ok(json!({"cmd": "button", "button": BTN_LEFT, "pressed": true}));
    source.until("the press", |s| s.pressed.is_some());
    let qh = source.queue.handle();
    let data = source.manager.create_data_source(&qh, ());
    data.offer("text/plain;charset=utf-8".into());
    data.set_actions(wl_data_device_manager::DndAction::Copy);
    source.device.start_drag(Some(&data), &source.surface, None, source.state.pressed.unwrap());
    source.queue.roundtrip(&mut source.state).unwrap();

    // Over the target: it is offered the type and accepts a copy.
    let (tx, ty) = centre(&mut control, "Drop target");
    for step in 1..=4 {
        let f = f64::from(step) / 4.0;
        control.ok(json!({"cmd": "pointer", "x": sx + (tx - sx) * f, "y": sy + (ty - sy) * f}));
    }
    target.until("the drag over the target", |s| s.over.is_some());
    assert!(target.state.types.iter().any(|t| t == "text/plain;charset=utf-8"), "offered: {:?}", target.state.types);
    let (offer, serial) = target.state.over.clone().unwrap();
    offer.accept(serial, Some("text/plain;charset=utf-8".into()));
    offer.set_actions(wl_data_device_manager::DndAction::Copy, wl_data_device_manager::DndAction::Copy);
    target.queue.roundtrip(&mut target.state).unwrap();
    source.queue.roundtrip(&mut source.state).unwrap();

    // Let go: the target gets the drop and reads the data from the source.
    control.ok(json!({"cmd": "button", "button": BTN_LEFT, "pressed": false}));
    target.until("the drop", |s| s.dropped);
    let (mut reader, writer) = UnixStream::pair().unwrap();
    use std::os::fd::AsFd;
    offer.receive("text/plain;charset=utf-8".into(), writer.as_fd());
    target.queue.roundtrip(&mut target.state).unwrap();
    source.until("the request for the data", |_| true);
    source.queue.roundtrip(&mut source.state).unwrap();
    drop(writer);
    reader.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    let mut text = String::new();
    use std::io::Read;
    reader.read_to_string(&mut text).unwrap();
    assert_eq!(text, "a picture's address");
    offer.finish();
    target.queue.roundtrip(&mut target.state).unwrap();
    source.until("the drag to finish", |s| s.finished);
    assert!(!source.state.cancelled);
}
