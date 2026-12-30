//! End to end: the real compositor on its headless back end runs this
//! shell with its on-screen keyboard, and a small Wayland client opens a
//! window that writes down the keys it is sent.
//!
//! * Typed with the pointer, the keys arrive in the window that has the
//!   keyboard: "Hello", its first letter with Shift, which one click holds
//!   for the next key and two keep.
//! * A shortcut of the compositor is typed on it (Super, then Up: the
//!   window is maximised), and the maximised window ends above the taskbar,
//!   which stands on the keyboard; with the taskbar at the top the
//!   keyboard is at the bottom edge and the window between the two. When
//!   the keyboard goes, the window has the room back.
//! * Fingers on a touch screen: a key is down while its finger is (so the
//!   window repeats it, with the session's delay and rate), two fingers
//!   hold two keys, and a finger on the taskbar clicks it.
//! * It is shown and hidden by Super+Ctrl+O, by the setting, by its own
//!   key and by the taskbar's keyboard button; a dialog of the shell that
//!   asks for text brings it and takes it away again, and what is typed on
//!   it goes into the dialog.
//! * Start opens above a taskbar that stands on the keyboard, and never
//!   under the keyboard.
//! * While the session is locked the keyboard is not on the screen; it is
//!   back when the session is unlocked.
//!
//! Where things are is read from the compositor (its `outputs` and
//! `windows`) and from its screenshots.
//!
//! Skipped (with a message) where the compositor was not built next to the
//! shell (`cargo test -p boswas-shell` alone) or no font is installed.

use std::{
    io::{BufRead, BufReader, Write},
    os::{
        fd::AsFd,
        unix::{fs::PermissionsExt, net::UnixStream},
    },
    path::PathBuf,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

use serde_json::{json, Value};
use wayland_client::{
    delegate_noop,
    globals::{registry_queue_init, GlobalListContents},
    protocol::{wl_buffer, wl_compositor, wl_keyboard, wl_output, wl_registry, wl_seat, wl_shm, wl_shm_pool, wl_surface},
    Connection, Dispatch, EventQueue, QueueHandle, WEnum,
};
use wayland_protocols::{
    ext::session_lock::v1::client::{ext_session_lock_manager_v1, ext_session_lock_surface_v1, ext_session_lock_v1},
    xdg::shell::client::{xdg_surface, xdg_toplevel, xdg_wm_base},
};

const SIZE: (u32, u32) = (1280, 800);
/// The taskbar's height (`taskbar-height` of the design tokens).
const BAR: i64 = 48;
/// The keyboard's height on a screen 800 high at the normal text size:
/// five rows of 52, 6 between them and 8 around them (osk.rs).
const KEYBOARD: i64 = 300;
/// evdev codes.
const KEY_ESC: u32 = 1;
const KEY_E: u32 = 18;
const KEY_R: u32 = 19;
const KEY_I: u32 = 23;
const KEY_O: u32 = 24;
const KEY_LEFTCTRL: u32 = 29;
const KEY_A: u32 = 30;
const KEY_H: u32 = 35;
const KEY_L: u32 = 38;
const KEY_LEFTSHIFT: u32 = 42;
const KEY_X: u32 = 45;
const KEY_B: u32 = 48;
const KEY_LEFTMETA: u32 = 125;
const BTN_LEFT: u32 = 0x110;

/// Where keys are, as (row, letter keys from the left, width).
const SHIFT: (u32, f64, f64) = (3, 0.0, 1.5);
const SUPER: (u32, f64, f64) = (4, 1.25, 1.25);
const UP: (u32, f64, f64) = (3, 12.5, 1.0);
const ENTER: (u32, f64, f64) = (2, 12.75, 2.75);
const HIDE: (u32, f64, f64) = (4, 14.5, 1.0);

/// The middle of a key on the screen (the rows of osk.rs: 15.5 letter
/// keys wide, at most 1440 pixels).
fn key(place: (u32, f64, f64)) -> (f64, f64) {
    let (row, units, width) = place;
    let unit = (f64::from(SIZE.0) - 16.0 + 6.0) / 15.5;
    let row_height = (KEYBOARD as f64 - 16.0 + 6.0) / 5.0;
    let top = f64::from(SIZE.1) - KEYBOARD as f64;
    (8.0 + (units + width / 2.0) * unit - 3.0, top + 8.0 + (f64::from(row) + 0.5) * row_height - 3.0)
}

/// The place of a letter's key.
fn letter(letter: char) -> (u32, f64, f64) {
    for (row, (keys, start)) in [("qwertyuiop", 1.5), ("asdfghjkl", 1.75), ("zxcvbnm", 2.5)].into_iter().enumerate() {
        if let Some(index) = keys.find(letter) {
            return (row as u32 + 1, start + index as f64, 1.0);
        }
    }
    panic!("no key for {letter:?}");
}

struct Session {
    root: PathBuf,
    child: Child,
    control: BufReader<UnixStream>,
    display: String,
    shots: u32,
}

impl Drop for Session {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
        let _ = std::fs::remove_dir_all(&self.root);
    }
}

struct Shot(Vec<[u8; 4]>);

impl Shot {
    /// The rectangle that differs from `other` within the rows `rows`:
    /// left, top, right, bottom.
    fn changed(&self, other: &Shot, rows: std::ops::Range<u32>) -> Option<(u32, u32, u32, u32)> {
        let mut found: Option<(u32, u32, u32, u32)> = None;
        for y in rows {
            for x in 0..SIZE.0 {
                let index = (y * SIZE.0 + x) as usize;
                if self.0[index] != other.0[index] {
                    let (l, t, r, b) = found.unwrap_or((x, y, x, y));
                    found = Some((l.min(x), t.min(y), r.max(x), b.max(y)));
                }
            }
        }
        found
    }
}

impl Session {
    fn call(&mut self, request: Value) -> Value {
        let stream = self.control.get_mut();
        stream.write_all((request.to_string() + "\n").as_bytes()).unwrap();
        let mut reply = String::new();
        self.control.read_line(&mut reply).unwrap();
        serde_json::from_str(&reply).unwrap()
    }

    fn ok(&mut self, request: Value) -> Value {
        let reply = self.call(request.clone());
        assert_eq!(reply["ok"], true, "{request}: {reply}");
        reply["data"].clone()
    }

    /// Keys of the real keyboard: pressed in order, let go in reverse.
    fn keys(&mut self, codes: &[u32]) {
        for code in codes {
            self.ok(json!({"cmd": "key", "keycode": code, "pressed": true}));
            std::thread::sleep(Duration::from_millis(20));
        }
        for code in codes.iter().rev() {
            self.ok(json!({"cmd": "key", "keycode": code, "pressed": false}));
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    fn pointer(&mut self, at: (f64, f64)) {
        self.ok(json!({"cmd": "pointer", "x": at.0, "y": at.1}));
    }

    fn button(&mut self, pressed: bool) {
        self.ok(json!({"cmd": "button", "button": BTN_LEFT, "pressed": pressed}));
        std::thread::sleep(Duration::from_millis(40));
    }

    fn click(&mut self, at: (f64, f64)) {
        self.pointer(at);
        std::thread::sleep(Duration::from_millis(120));
        self.button(true);
        self.button(false);
    }

    /// A touch screen is plugged in, and the programs have noticed.
    fn touch_screen(&mut self) {
        self.ok(json!({"cmd": "touch", "phase": "connect"}));
        std::thread::sleep(Duration::from_millis(500));
    }

    /// A finger: `phase` is down, motion or up.
    fn touch(&mut self, finger: u32, phase: &str, at: (f64, f64)) {
        self.ok(json!({"cmd": "touch", "id": finger, "phase": phase, "x": at.0, "y": at.1}));
        std::thread::sleep(Duration::from_millis(60));
    }

    fn tap(&mut self, at: (f64, f64)) {
        self.touch(0, "down", at);
        self.touch(0, "up", at);
    }

    fn shot(&mut self) -> Shot {
        self.shots += 1;
        let path = self.root.join(format!("shot{}.png", self.shots));
        self.ok(json!({"cmd": "screenshot", "path": path}));
        let picture = boswas_ui::icons::decode_image(&std::fs::read(&path).unwrap()).expect("the screenshot is a picture");
        Shot(picture.pixels().iter().map(|p| [p.red(), p.green(), p.blue(), p.alpha()]).collect())
    }

    /// What the compositor leaves to windows on the output: x, y, width, height.
    fn usable(&mut self) -> (i64, i64, i64, i64) {
        let outputs = self.ok(json!({"cmd": "outputs"}));
        let usable = &outputs[0]["usable"];
        let field = |name: &str| usable[name].as_i64().unwrap_or_else(|| panic!("no usable area in {outputs}"));
        (field("x"), field("y"), field("width"), field("height"))
    }

    /// Waits until the windows have this much room.
    fn room(&mut self, what: &str, wanted: (i64, i64, i64, i64)) {
        let deadline = Instant::now() + Duration::from_secs(10);
        while self.usable() != wanted {
            assert!(Instant::now() < deadline, "{what}: the windows have {:?}, not {wanted:?}\n{}", self.usable(), self.log());
            std::thread::sleep(Duration::from_millis(100));
        }
    }

    /// The person's own settings, as Settings writes them, then read.
    fn settings(&mut self, text: &str) {
        let user = self.root.join("home/.config/boswas/compositor.toml");
        std::fs::create_dir_all(user.parent().unwrap()).unwrap();
        std::fs::write(&user, format!("[appearance]\nreduced_motion = true\n{text}")).unwrap();
        self.ok(json!({"cmd": "reload-config"}));
    }

    fn connect(&self) -> Connection {
        Connection::from_socket(UnixStream::connect(self.root.join("run").join(&self.display)).unwrap()).unwrap()
    }

    fn log(&self) -> String {
        std::fs::read_to_string(self.root.join("compositor.log")).unwrap_or_default()
    }
}

fn wait_for<T>(what: &str, seconds: u64, mut probe: impl FnMut() -> Option<T>) -> T {
    let deadline = Instant::now() + Duration::from_secs(seconds);
    loop {
        if let Some(value) = probe() {
            return value;
        }
        assert!(Instant::now() < deadline, "timed out waiting for {what}");
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// Starts a desktop whose compositor configuration ends with `settings`.
/// `None`: no compositor to run it on.
fn start(settings: &str) -> Option<Session> {
    let shell = PathBuf::from(env!("CARGO_BIN_EXE_boswas-shell"));
    let compositor = shell.with_file_name("boswas-compositor");
    if !compositor.is_file() {
        eprintln!("skipped: {} was not built", compositor.display());
        return None;
    }
    // One directory per session; Unix socket paths are short.
    static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let n = NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let root = PathBuf::from(format!("/tmp/bwk{}-{n}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    for dir in ["home", "run", "bin"] {
        std::fs::create_dir_all(root.join(dir)).unwrap();
    }
    std::fs::set_permissions(root.join("run"), std::fs::Permissions::from_mode(0o700)).unwrap();
    // A program for Run to start: it writes down that it was started.
    let program = root.join("bin/hi");
    std::fs::write(&program, format!("#!/bin/sh\nprintf 'started\\n' > '{0}.part' && mv '{0}.part' '{0}'\n", root.join("hi.txt").display())).unwrap();
    std::fs::set_permissions(&program, std::fs::Permissions::from_mode(0o755)).unwrap();
    let config = root.join("compositor.toml");
    std::fs::write(
        &config,
        format!(
            "[policy]\nprivileged_protocols = \"all\"\nlock_idle_max_seconds = 0\n[lock]\nidle_seconds = 0\ncommand = []\n[shell]\ncommand = [\"{0}\"]\n[xwayland]\nenabled = false\n[appearance]\nreduced_motion = true\n{settings}",
            shell.display()
        ),
    )
    .unwrap();
    let path = format!("{}:{}", root.join("bin").display(), std::env::var("PATH").unwrap_or_default());
    let mut child = Command::new(&compositor)
        .args(["--backend", "headless", "--headless-size", &format!("{}x{}", SIZE.0, SIZE.1), "--test-input", "--print-env", "--config"])
        .arg(&config)
        .env("XDG_RUNTIME_DIR", root.join("run"))
        .env("HOME", root.join("home"))
        .env("PATH", path)
        .env("XDG_DATA_DIRS", root.join("share"))
        .env("XDG_CURRENT_DESKTOP", "Boswas")
        .env("BOSWAS_LOG", "info")
        .env_remove("XDG_CONFIG_HOME")
        .env_remove("XDG_DATA_HOME")
        .env_remove("XDG_STATE_HOME")
        .env_remove("XDG_CONFIG_DIRS")
        .env_remove("WAYLAND_DISPLAY")
        .env_remove("WAYLAND_SOCKET")
        .env_remove("BOSWAS_SHELL_FAKE_SERVICES")
        .stdout(Stdio::piped())
        .stderr(Stdio::from(std::fs::File::create(root.join("compositor.log")).unwrap()))
        .spawn()
        .expect("the compositor starts");
    let mut stdout = BufReader::new(child.stdout.take().unwrap());
    let (mut socket, mut display) = (None, String::new());
    for _ in 0..2 {
        let mut line = String::new();
        stdout.read_line(&mut line).unwrap();
        if let Some(value) = line.trim_end().strip_prefix("BOSWAS_COMPOSITOR_SOCKET=") {
            socket = Some(PathBuf::from(value));
        }
        if let Some(value) = line.trim_end().strip_prefix("WAYLAND_DISPLAY=") {
            display = value.to_owned();
        }
    }
    std::thread::spawn(move || {
        let mut sink = String::new();
        while stdout.read_line(&mut sink).is_ok_and(|n| n > 0) {
            sink.clear();
        }
    });
    let stream = UnixStream::connect(socket.expect("the control socket")).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
    let mut session = Session { root, child, control: BufReader::new(stream), display, shots: 0 };
    // Time for the shell to start, take its settings and draw.
    std::thread::sleep(Duration::from_secs(3));
    if session.log().contains("no usable font") {
        eprintln!("skipped: no font is installed, so the desktop does not start");
        return None;
    }
    // The pointer out of the way of everything that is looked at.
    session.pointer((f64::from(SIZE.0) - 3.0, 200.0));
    std::thread::sleep(Duration::from_millis(300));
    Some(session)
}

/// The application: one window that draws itself at the size it is given
/// and writes down the keys it is sent.
#[derive(Default)]
struct App {
    configured: bool,
    /// The size the compositor last asked for (0: as the window likes).
    wanted: (i32, i32),
    has_keyboard: bool,
    /// Key strokes, as (evdev code, pressed).
    keys: Vec<(u32, bool)>,
    /// Whether Shift is held, and the other keys pressed while it was.
    shift: bool,
    shifted: Vec<u32>,
    /// How the session's keyboard repeats: per second, and after how long.
    repeat: (i32, i32),
    /// The session lock, when this program holds it.
    locked: bool,
    asked_for_keyboard: bool,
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
    fn event(app: &mut Self, surface: &xdg_surface::XdgSurface, event: xdg_surface::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_surface::Event::Configure { serial } = event {
            surface.ack_configure(serial);
            app.configured = true;
        }
    }
}

impl Dispatch<xdg_toplevel::XdgToplevel, ()> for App {
    fn event(app: &mut Self, _: &xdg_toplevel::XdgToplevel, event: xdg_toplevel::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_toplevel::Event::Configure { width, height, .. } = event {
            app.wanted = (width, height);
        }
    }
}

impl Dispatch<wl_seat::WlSeat, ()> for App {
    fn event(app: &mut Self, seat: &wl_seat::WlSeat, event: wl_seat::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        if let wl_seat::Event::Capabilities { capabilities: WEnum::Value(caps) } = event {
            // Once: the seat says what it has again when a touch screen comes.
            if caps.contains(wl_seat::Capability::Keyboard) && !std::mem::replace(&mut app.asked_for_keyboard, true) {
                seat.get_keyboard(qh, ());
            }
        }
    }
}

impl Dispatch<wl_keyboard::WlKeyboard, ()> for App {
    fn event(app: &mut Self, _: &wl_keyboard::WlKeyboard, event: wl_keyboard::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wl_keyboard::Event::Enter { .. } => app.has_keyboard = true,
            wl_keyboard::Event::Leave { .. } => app.has_keyboard = false,
            wl_keyboard::Event::Key { key, state: WEnum::Value(pressed), .. } => {
                let pressed = pressed == wl_keyboard::KeyState::Pressed;
                app.keys.push((key, pressed));
                if pressed && app.shift && key != KEY_LEFTSHIFT {
                    app.shifted.push(key);
                }
            }
            // Shift is the first modifier of every keymap.
            wl_keyboard::Event::Modifiers { mods_depressed, .. } => app.shift = mods_depressed & 1 != 0,
            wl_keyboard::Event::RepeatInfo { rate, delay } => app.repeat = (rate, delay),
            _ => {}
        }
    }
}

impl Dispatch<ext_session_lock_v1::ExtSessionLockV1, ()> for App {
    fn event(app: &mut Self, _: &ext_session_lock_v1::ExtSessionLockV1, event: ext_session_lock_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let ext_session_lock_v1::Event::Locked = event {
            app.locked = true;
        }
    }
}

impl Dispatch<ext_session_lock_surface_v1::ExtSessionLockSurfaceV1, ()> for App {
    fn event(app: &mut Self, surface: &ext_session_lock_surface_v1::ExtSessionLockSurfaceV1, event: ext_session_lock_surface_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let ext_session_lock_surface_v1::Event::Configure { serial, width, height } = event {
            surface.ack_configure(serial);
            app.wanted = (width as i32, height as i32);
            app.configured = true;
        }
    }
}

delegate_noop!(App: ignore wl_compositor::WlCompositor);
delegate_noop!(App: ignore wl_surface::WlSurface);
delegate_noop!(App: ignore wl_shm::WlShm);
delegate_noop!(App: ignore wl_shm_pool::WlShmPool);
delegate_noop!(App: ignore wl_buffer::WlBuffer);
delegate_noop!(App: ignore wl_output::WlOutput);
delegate_noop!(App: ignore ext_session_lock_manager_v1::ExtSessionLockManagerV1);

/// Attaches a buffer of one colour to a surface.
fn paint(shm: &wl_shm::WlShm, surface: &wl_surface::WlSurface, qh: &QueueHandle<App>, size: (i32, i32)) {
    static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let (w, h) = size;
    let path = format!("/tmp/bwk-buffer-{}-{}", std::process::id(), NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed));
    let mut file = std::fs::OpenOptions::new().read(true).write(true).create(true).truncate(true).open(&path).unwrap();
    let row: Vec<u8> = std::iter::repeat_n(0xFF20_6080u32.to_le_bytes(), w as usize).flatten().collect();
    for _ in 0..h {
        file.write_all(&row).unwrap();
    }
    file.flush().unwrap();
    let pool = shm.create_pool(file.as_fd(), w * h * 4, qh, ());
    let buffer = pool.create_buffer(0, w, h, w * 4, wl_shm::Format::Xrgb8888, qh, ());
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, w, h);
    surface.commit();
    let _ = std::fs::remove_file(&path);
    std::mem::forget((buffer, pool));
}

struct Window {
    queue: EventQueue<App>,
    app: App,
    shm: wl_shm::WlShm,
    surface: wl_surface::WlSurface,
    size: (i32, i32),
}

impl Window {
    fn open(conn: &Connection) -> Self {
        let (globals, mut queue) = registry_queue_init::<App>(conn).unwrap();
        let qh = queue.handle();
        let compositor: wl_compositor::WlCompositor = globals.bind(&qh, 1..=4, ()).unwrap();
        let shm: wl_shm::WlShm = globals.bind(&qh, 1..=1, ()).unwrap();
        let wm: xdg_wm_base::XdgWmBase = globals.bind(&qh, 1..=3, ()).unwrap();
        let seat: wl_seat::WlSeat = globals.bind(&qh, 1..=7, ()).unwrap();
        let surface = compositor.create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let toplevel = xdg.get_toplevel(&qh, ());
        toplevel.set_title("Window".into());
        toplevel.set_app_id("com.boswas.test".into());
        surface.commit();
        let mut app = App::default();
        while !app.configured {
            queue.blocking_dispatch(&mut app).unwrap();
        }
        std::mem::forget((toplevel, xdg, wm, compositor, seat));
        let mut window = Self { queue, app, shm, surface, size: (0, 0) };
        window.draw();
        window.until("the keyboard", |app| app.has_keyboard);
        window
    }

    /// Draws the window at the size the compositor asked for (480 by 320
    /// while it leaves the size to the window), when that changed.
    fn draw(&mut self) {
        let wanted = match self.app.wanted {
            (w, h) if w > 0 && h > 0 => (w, h),
            _ => (480, 320),
        };
        if wanted != self.size {
            paint(&self.shm, &self.surface, &self.queue.handle(), wanted);
            self.size = wanted;
        }
    }

    /// Takes what the compositor sent and answers it.
    fn turn(&mut self) {
        self.queue.roundtrip(&mut self.app).unwrap();
        self.draw();
        self.queue.roundtrip(&mut self.app).unwrap();
    }

    fn until(&mut self, what: &str, done: impl Fn(&App) -> bool) {
        let deadline = Instant::now() + Duration::from_secs(15);
        while !done(&self.app) {
            assert!(Instant::now() < deadline, "timed out waiting for {what}: the window was sent {:?}", self.app.keys);
            self.turn();
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    /// The keys the window was sent since the last look.
    fn take(&mut self) -> Vec<(u32, bool)> {
        for _ in 0..4 {
            self.turn();
            std::thread::sleep(Duration::from_millis(50));
        }
        self.app.shifted.clear();
        std::mem::take(&mut self.app.keys)
    }
}

/// The window as the compositor lists it once it is arranged as `tile`:
/// x, y, width, height of its frame.
fn settled(session: &mut Session, window: &mut Window, tile: &str) -> (i64, i64, i64, i64) {
    let mut last = (0, 0, 0, 0);
    let mut same = 0;
    let deadline = Instant::now() + Duration::from_secs(15);
    loop {
        window.turn();
        let listed = session.ok(json!({"cmd": "windows"}))[0].clone();
        let now = (listed["x"].as_i64().unwrap_or(-1), listed["y"].as_i64().unwrap_or(-1), listed["width"].as_i64().unwrap_or(-1), listed["height"].as_i64().unwrap_or(-1));
        // Arranged, and at rest: the same for a few looks in a row.
        same = if listed["tile"] == tile && now == last { same + 1 } else { 0 };
        last = now;
        if same >= 3 {
            return now;
        }
        assert!(Instant::now() < deadline, "the window was not arranged as {tile}; it is {listed}");
        std::thread::sleep(Duration::from_millis(100));
    }
}

fn stroke(code: u32) -> [(u32, bool); 2] {
    [(code, true), (code, false)]
}

#[test]
fn the_keyboard_types_with_the_pointer_and_with_fingers_and_the_window_ends_above_it() {
    let Some(mut session) = start("[accessibility]\non_screen_keyboard = true\n[keyboard]\nrepeat_delay = 350\nrepeat_rate = 20\n") else {
        return;
    };
    let (w, h) = (i64::from(SIZE.0), i64::from(SIZE.1));
    // On from sign-in: the taskbar stands on the keyboard, and the windows
    // have what is above the two.
    session.room("the keyboard at sign-in", (0, 0, w, h - BAR - KEYBOARD));
    let conn = session.connect();
    let mut window = Window::open(&conn);

    // "Hello": Shift, clicked once, is held for the H and let go with it.
    session.click(key(SHIFT));
    for c in "hello".chars() {
        session.click(key(letter(c)));
    }
    window.until("Hello", |app| app.keys.len() == 12);
    assert_eq!(window.app.shifted, [KEY_H], "only the first letter is a capital");
    let mut wanted = vec![(KEY_LEFTSHIFT, true), (KEY_H, true), (KEY_LEFTSHIFT, false), (KEY_H, false)];
    wanted.extend([KEY_E, KEY_L, KEY_L, KEY_O].into_iter().flat_map(stroke));
    assert_eq!(window.take(), wanted);

    // Clicked twice, Shift is kept until it is clicked again.
    session.click(key(SHIFT));
    session.click(key(SHIFT));
    session.click(key(letter('a')));
    session.click(key(letter('b')));
    window.until("AB", |app| app.keys.len() == 5);
    assert_eq!(window.app.shifted, [KEY_A, KEY_B]);
    session.click(key(SHIFT));
    session.click(key(letter('a')));
    window.until("a", |app| app.keys.len() == 8);
    assert_eq!(window.app.shifted, [KEY_A, KEY_B], "Shift was let go");
    let mut wanted = vec![(KEY_LEFTSHIFT, true)];
    wanted.extend([KEY_A, KEY_B].into_iter().flat_map(stroke));
    wanted.push((KEY_LEFTSHIFT, false));
    wanted.extend(stroke(KEY_A));
    assert_eq!(window.take(), wanted);

    // A shortcut of the compositor: Super, then the Up key, maximises the
    // window, which ends above the taskbar on the keyboard. Neither key is
    // sent to the window.
    session.click(key(SUPER));
    session.click(key(UP));
    assert_eq!(settled(&mut session, &mut window, "maximized"), (0, 0, w, h - BAR - KEYBOARD));
    // (The window is told of Super, as of a real one; not of the Up key.)
    assert_eq!(window.take(), stroke(KEY_LEFTMETA), "a shortcut's key is the compositor's");

    // A finger: the key is down while the finger is, so the window repeats
    // it as it repeats a real key, with the session's delay and rate.
    assert_eq!(window.app.repeat, (20, 350));
    session.touch_screen();
    session.touch(0, "down", key(letter('x')));
    window.until("x", |app| app.keys == [(KEY_X, true)]);
    std::thread::sleep(Duration::from_millis(700));
    assert_eq!(window.take(), [(KEY_X, true)], "the key is still down");
    session.touch(0, "up", key(letter('x')));
    window.until("x let go", |app| app.keys == [(KEY_X, false)]);
    window.take();
    // Two fingers hold two keys.
    session.touch(0, "down", key(letter('a')));
    session.touch(1, "down", key(letter('b')));
    session.touch(0, "up", key(letter('a')));
    session.touch(1, "up", key(letter('b')));
    window.until("two keys", |app| app.keys.len() == 4);
    assert_eq!(window.take(), [(KEY_A, true), (KEY_B, true), (KEY_A, false), (KEY_B, false)]);
    // The pointer that leaves the keyboard lets go of its key.
    session.pointer(key(letter('i')));
    session.button(true);
    window.until("i", |app| app.keys == [(KEY_I, true)]);
    session.pointer((400.0, 200.0));
    window.until("i let go", |app| app.keys == [(KEY_I, true), (KEY_I, false)]);
    session.button(false);
    assert_eq!(window.take(), stroke(KEY_I));

    // Its own key takes the keyboard away, and the window has the room.
    session.tap(key(HIDE));
    session.room("the keyboard hidden", (0, 0, w, h - BAR));
    assert_eq!(settled(&mut session, &mut window, "maximized"), (0, 0, w, h - BAR));
    assert_eq!(window.take(), [], "no key was left held down");
    drop(window);
}

#[test]
fn with_the_taskbar_at_the_top_the_keyboard_is_at_the_bottom_and_start_opens_between_them() {
    let Some(mut session) = start("[accessibility]\non_screen_keyboard = true\n[taskbar]\nposition = \"top\"\n") else {
        return;
    };
    let (w, h) = (i64::from(SIZE.0), i64::from(SIZE.1));
    session.room("the keyboard under a taskbar at the top", (0, BAR, w, h - BAR - KEYBOARD));
    let conn = session.connect();
    let mut window = Window::open(&conn);
    let id = session.ok(json!({"cmd": "windows"}))[0]["id"].clone();
    session.ok(json!({"cmd": "tile", "window": id, "tile": "maximized"}));
    assert_eq!(settled(&mut session, &mut window, "maximized"), (0, BAR, w, h - BAR - KEYBOARD));
    // The keys are where they are with the taskbar at the bottom.
    session.touch_screen();
    session.tap(key(letter('o')));
    window.until("o", |app| app.keys.len() == 2);
    assert_eq!(window.take(), stroke(KEY_O));
    // Start opens under the taskbar and ends above the keyboard.
    session.ok(json!({"cmd": "minimize", "window": id}));
    std::thread::sleep(Duration::from_millis(900));
    let before = session.shot();
    session.keys(&[KEY_LEFTMETA]);
    std::thread::sleep(Duration::from_millis(1500));
    let (_, up, _, down) = session.shot().changed(&before, BAR as u32..SIZE.1).unwrap_or_else(|| panic!("Start did not open:\n{}", session.log()));
    assert!(i64::from(up) >= BAR && i64::from(down) < h - KEYBOARD, "Start between the taskbar and the keyboard: {up} to {down}");
    session.keys(&[KEY_ESC]);
    drop(window);
}

#[test]
fn a_taskbar_that_hides_itself_comes_out_above_the_keyboard() {
    let Some(mut session) = start("[accessibility]\non_screen_keyboard = true\n[taskbar]\nauto_hide = true\n") else {
        return;
    };
    let (w, h) = (i64::from(SIZE.0), i64::from(SIZE.1));
    // The taskbar reserves nothing; the keyboard reserves its own room.
    session.room("the keyboard with a hiding taskbar", (0, 0, w, h - KEYBOARD));
    let strip = (h - KEYBOARD - BAR + 4) as u32..(h - KEYBOARD - 4) as u32;
    let changed = |shot: &Shot, other: &Shot| shot.changed(other, strip.clone()).map_or(0, |(left, _, right, _)| right - left);
    std::thread::sleep(Duration::from_millis(800));
    let hidden = session.shot();
    // The pointer on its sliver, just above the keyboard: there it is,
    // standing on the keyboard, across the screen.
    session.pointer((f64::from(SIZE.0) / 2.0, (h - KEYBOARD - 1) as f64));
    let shown = wait_for("the taskbar to come", 10, || {
        let shot = session.shot();
        (changed(&shot, &hidden) > SIZE.0 / 2).then_some(shot)
    });
    // The keyboard under it is as it was (but for the pointer's arrow,
    // which hangs into its first row).
    assert!(shown.changed(&hidden, (h - KEYBOARD + 60) as u32..h as u32).is_none(), "the keyboard changed with the taskbar");
    session.room("the room with the taskbar in sight", (0, 0, w, h - KEYBOARD));
    // Away from it: gone again after a moment.
    session.pointer((f64::from(SIZE.0) - 3.0, 200.0));
    wait_for("the taskbar to go", 10, || (changed(&session.shot(), &hidden) < 40).then_some(()));
}

#[test]
fn the_keyboard_is_shown_and_hidden_by_its_shortcut_the_setting_the_taskbar_and_a_dialog() {
    let Some(mut session) = start("") else {
        return;
    };
    let (w, h) = (i64::from(SIZE.0), i64::from(SIZE.1));
    let (with, without) = ((0, 0, w, h - BAR - KEYBOARD), (0, 0, w, h - BAR));
    // Off as shipped.
    assert_eq!(session.usable(), without);

    // Super+Ctrl+O on the real keyboard shows it and hides it.
    session.keys(&[KEY_LEFTMETA, KEY_LEFTCTRL, KEY_O]);
    session.room("the keyboard by its shortcut", with);
    // Start opens above the taskbar, which stands on the keyboard.
    std::thread::sleep(Duration::from_millis(600));
    let before = session.shot();
    session.keys(&[KEY_LEFTMETA]);
    std::thread::sleep(Duration::from_millis(1500));
    let (_, up, _, down) = session.shot().changed(&before, 0..(h - BAR - KEYBOARD) as u32).unwrap_or_else(|| panic!("Start did not open:\n{}", session.log()));
    assert!(up > 0 && (h - BAR - KEYBOARD - 14..h - BAR - KEYBOARD).contains(&i64::from(down)), "Start above the taskbar: {up} to {down}");
    session.keys(&[KEY_ESC]);
    std::thread::sleep(Duration::from_millis(900));
    // Super on the on-screen keyboard, tapped twice, is Super alone: Start
    // again, in the same place.
    assert!(session.shot().changed(&before, 0..(h - BAR - KEYBOARD) as u32).is_none(), "Start is closed");
    // (The pointer is on the key in every picture that is compared.)
    session.pointer(key(SUPER));
    std::thread::sleep(Duration::from_millis(300));
    let closed = session.shot();
    session.click(key(SUPER));
    std::thread::sleep(Duration::from_millis(400));
    assert!(session.shot().changed(&closed, 0..(h - BAR - KEYBOARD) as u32).is_none(), "one tap holds Super and opens nothing");
    session.click(key(SUPER));
    std::thread::sleep(Duration::from_millis(1500));
    let (_, again_up, _, again_down) = session.shot().changed(&closed, 0..(h - BAR - KEYBOARD) as u32).unwrap_or_else(|| panic!("Super twice did not open Start:\n{}", session.log()));
    assert_eq!((again_up, again_down), (up, down), "Start, as the Super key opens it");
    session.pointer((f64::from(SIZE.0) - 3.0, 200.0));
    session.keys(&[KEY_ESC]);
    std::thread::sleep(Duration::from_millis(600));
    session.keys(&[KEY_LEFTMETA, KEY_LEFTCTRL, KEY_O]);
    session.room("the keyboard hidden by its shortcut", without);

    // The setting, as Settings changes it: on shows it, off hides it.
    session.settings("[accessibility]\non_screen_keyboard = true\n");
    session.room("the keyboard by its setting", with);
    session.settings("[accessibility]\non_screen_keyboard = false\n");
    session.room("the keyboard hidden by its setting", without);

    // The taskbar's keyboard button, for someone who asked for it: found
    // where the taskbar changed when it came.
    std::thread::sleep(Duration::from_millis(600));
    let bar = (h - BAR) as u32..h as u32;
    let before = session.shot();
    session.settings("[taskbar]\nkeyboard_button = true\n");
    let (left, top, right, bottom) = wait_for("the keyboard button", 10, || session.shot().changed(&before, bar.clone()));
    assert!(right - left <= 40 && i64::from(left) > w / 2, "one button in the notification area: {left} to {right}");
    let button = (f64::from(left + right) / 2.0, f64::from(top + bottom) / 2.0);
    session.click(button);
    session.room("the keyboard by the taskbar's button", with);
    // The taskbar stands on the keyboard now, and its button with it; a
    // finger on it hides the keyboard.
    session.pointer((f64::from(SIZE.0) - 3.0, 200.0));
    session.touch_screen();
    session.tap((button.0, button.1 - KEYBOARD as f64));
    session.room("the keyboard hidden by a finger on the taskbar's button", without);

    // Run asks for text: the keyboard comes with it for someone who uses
    // it (the button is on the taskbar), what is typed on it goes into
    // the dialog, and it goes when the dialog does.
    session.keys(&[KEY_LEFTMETA, KEY_R]);
    session.room("the keyboard with the Run dialog", with);
    std::thread::sleep(Duration::from_millis(800));
    for c in "hi".chars() {
        session.click(key(letter(c)));
    }
    session.click(key(ENTER));
    let record = session.root.join("hi.txt");
    wait_for("the program typed into Run", 10, || record.is_file().then_some(()));
    session.room("the keyboard gone with the dialog", without);
}

#[test]
fn the_keyboard_is_not_on_a_locked_screen_and_comes_back() {
    let Some(mut session) = start("[accessibility]\non_screen_keyboard = true\n") else {
        return;
    };
    let (w, h) = (i64::from(SIZE.0), i64::from(SIZE.1));
    session.room("the keyboard at sign-in", (0, 0, w, h - BAR - KEYBOARD));
    // Shift is held on it when the screen is locked.
    session.click(key(SHIFT));
    let away = (f64::from(SIZE.0) - 3.0, 200.0);
    session.pointer(away);
    std::thread::sleep(Duration::from_millis(300));
    let shown = session.shot();
    let rows = (h - KEYBOARD) as u32..h as u32;

    // A lock screen (this program, with the compositor's lock protocol,
    // which the test's settings let any program use): the session is
    // locked, and the keyboard's surface is gone.
    let conn = session.connect();
    let (globals, mut queue) = registry_queue_init::<App>(&conn).unwrap();
    let qh = queue.handle();
    let compositor: wl_compositor::WlCompositor = globals.bind(&qh, 1..=4, ()).unwrap();
    let shm: wl_shm::WlShm = globals.bind(&qh, 1..=1, ()).unwrap();
    let output: wl_output::WlOutput = globals.bind(&qh, 1..=1, ()).unwrap();
    let locks: ext_session_lock_manager_v1::ExtSessionLockManagerV1 = globals.bind(&qh, 1..=1, ()).unwrap();
    let mut app = App::default();
    let lock = locks.lock(&qh, ());
    let surface = compositor.create_surface(&qh, ());
    let lock_surface = lock.get_lock_surface(&surface, &output, &qh, ());
    while !(app.locked && app.configured) {
        queue.blocking_dispatch(&mut app).unwrap();
    }
    paint(&shm, &surface, &qh, app.wanted);
    queue.roundtrip(&mut app).unwrap();
    session.room("the keyboard's room given back", (0, 0, w, h - BAR));
    std::thread::sleep(Duration::from_millis(500));
    // Where the keyboard was is the lock screen's one colour: no key.
    let locked = session.shot();
    let first = locked.0[(rows.start * SIZE.0) as usize];
    assert!(locked.0[(rows.start * SIZE.0) as usize..].iter().all(|pixel| *pixel == first), "something is on the locked screen where the keyboard was");
    assert!(locked.changed(&shown, rows.clone()).is_some());
    // A click where a key was and the keyboard's shortcut show nothing.
    session.click(key(letter('a')));
    session.pointer(away);
    session.keys(&[KEY_LEFTMETA, KEY_LEFTCTRL, KEY_O]);
    std::thread::sleep(Duration::from_millis(500));
    assert!(session.shot().changed(&locked, rows.clone()).is_none(), "the keyboard came onto the locked screen");

    // Unlocked: the keyboard is back, with nothing held.
    lock.unlock_and_destroy();
    lock_surface.destroy();
    queue.roundtrip(&mut app).unwrap();
    session.room("the keyboard after the lock", (0, 0, w, h - BAR - KEYBOARD));
    std::thread::sleep(Duration::from_millis(600));
    let mut window = Window::open(&conn);
    session.click(key(letter('e')));
    window.until("e", |app| app.keys.len() == 2);
    assert!(window.app.shifted.is_empty(), "Shift was still held after the lock");
    assert_eq!(window.take(), stroke(KEY_E));
    drop(window);
}
