//! End to end: the real compositor on its headless back end runs this
//! shell with the taskbar at the bottom edge (as a new user has it) and at
//! the top edge (`[taskbar] position = "top"`), and a small Wayland client
//! opens a window.
//!
//! * The room the taskbar reserves is at its edge: what the compositor
//!   leaves to windows begins under a taskbar at the top, and a maximised
//!   or snapped window takes exactly that.
//! * Dragged by its title bar to the top of the screen, the window is
//!   maximised; with the taskbar at the top, a drop on the taskbar counts
//!   as the top edge. Dragged near the middle of the top, the snap layouts
//!   open (under a taskbar at the top), and a drop on a zone snaps it.
//!   A window that was maximised that way comes back, and one that is
//!   dropped just under a taskbar at the top stays, with its title bar in
//!   reach, not under the taskbar.
//! * Start (the Super key) opens beside the taskbar: above one at the
//!   bottom, under one at the top, in the middle, on the screen.
//! * A right-click on the taskbar opens its menu away from it.
//! * A taskbar at the top that hides itself leaves the whole screen to
//!   the windows, comes into sight when the pointer reaches the top edge,
//!   and goes again.
//! * Moved to the top while the session runs (the setting, then
//!   `reload-config`, as Settings does it), the taskbar reserves its room
//!   there, maximised windows follow, a window whose title bar would lie
//!   under it comes down, and Start opens under it; moved back, all of it
//!   goes back.
//!
//! Where things are is read from the compositor (its `outputs` and
//! `windows`) and from its screenshots, compared with each other: what
//! changed on the screen when something opened is where it opened.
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
    protocol::{wl_buffer, wl_compositor, wl_registry, wl_shm, wl_shm_pool, wl_surface},
    Connection, Dispatch, EventQueue, QueueHandle,
};
use wayland_protocols::xdg::{
    decoration::zv1::client::{zxdg_decoration_manager_v1, zxdg_toplevel_decoration_v1},
    shell::client::{xdg_surface, xdg_toplevel, xdg_wm_base},
};

const SIZE: (u32, u32) = (1280, 800);
/// The taskbar's height (`taskbar-height` of the design tokens).
const BAR: i64 = 48;
/// evdev codes.
const KEY_ESC: u32 = 1;
const KEY_LEFTMETA: u32 = 125;
const BTN_LEFT: u32 = 0x110;
const BTN_RIGHT: u32 = 0x111;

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

/// A screenshot: its pixels as RGBA, row by row.
struct Shot(Vec<[u8; 4]>);

impl Shot {
    fn at(&self, x: u32, y: u32) -> [u8; 4] {
        self.0[(y * SIZE.0 + x) as usize]
    }

    /// The rows and columns in which this picture differs from `other`
    /// outside the rows `skip` (the taskbar's strip, whose clock and marks
    /// change by themselves): (left, top, right, bottom), ends exclusive.
    fn changed(&self, other: &Shot, skip: std::ops::Range<u32>) -> Option<(u32, u32, u32, u32)> {
        let mut bounds: Option<(u32, u32, u32, u32)> = None;
        for y in (0..SIZE.1).filter(|y| !skip.contains(y)) {
            for x in 0..SIZE.0 {
                if self.at(x, y) != other.at(x, y) {
                    let (l, t, r, b) = bounds.unwrap_or((x, y, x + 1, y + 1));
                    bounds = Some((l.min(x), t.min(y), r.max(x + 1), b.max(y + 1)));
                }
            }
        }
        bounds
    }

    /// How many pixels of the rows `rows` differ from `other`.
    fn differing(&self, other: &Shot, rows: std::ops::Range<u32>) -> usize {
        rows.flat_map(|y| (0..SIZE.0).map(move |x| (x, y))).filter(|(x, y)| self.at(*x, *y) != other.at(*x, *y)).count()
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

    fn key(&mut self, code: u32) {
        for pressed in [true, false] {
            self.call(json!({"cmd": "key", "keycode": code, "pressed": pressed}));
            std::thread::sleep(Duration::from_millis(30));
        }
    }

    fn pointer(&mut self, x: f64, y: f64) {
        self.call(json!({"cmd": "pointer", "x": x, "y": y}));
    }

    /// Presses the primary button at `from`, moves the pointer through
    /// `path` and lets go at its last point.
    fn drag(&mut self, from: (f64, f64), path: &[(f64, f64)]) {
        self.pointer(from.0, from.1);
        std::thread::sleep(Duration::from_millis(150));
        self.call(json!({"cmd": "button", "button": BTN_LEFT, "pressed": true}));
        for (x, y) in path {
            std::thread::sleep(Duration::from_millis(150));
            self.pointer(*x, *y);
        }
        std::thread::sleep(Duration::from_millis(400));
        self.call(json!({"cmd": "button", "button": BTN_LEFT, "pressed": false}));
    }

    fn shot(&mut self) -> Shot {
        self.shots += 1;
        let path = self.root.join(format!("shot{}.png", self.shots));
        let reply = self.ok(json!({"cmd": "screenshot", "path": path}));
        assert_eq!((reply["width"].as_u64(), reply["height"].as_u64()), (Some(u64::from(SIZE.0)), Some(u64::from(SIZE.1))));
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

/// Starts a desktop whose compositor configuration has `taskbar` as its
/// `[taskbar]` table. `None`: no compositor to run it on.
fn start(taskbar: &str) -> Option<Session> {
    let shell = PathBuf::from(env!("CARGO_BIN_EXE_boswas-shell"));
    let compositor = shell.with_file_name("boswas-compositor");
    if !compositor.is_file() {
        eprintln!("skipped: {} was not built", compositor.display());
        return None;
    }
    // One directory per session; Unix socket paths are short.
    static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let n = NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let root = PathBuf::from(format!("/tmp/bwt{}-{n}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    std::fs::create_dir_all(root.join("home")).unwrap();
    std::fs::create_dir_all(root.join("run")).unwrap();
    std::fs::create_dir_all(root.join("bin")).unwrap();
    std::fs::set_permissions(root.join("run"), std::fs::Permissions::from_mode(0o700)).unwrap();
    // Settings is "installed", so the taskbar's own menu has an entry.
    let settings = root.join("bin/boswas-control-center");
    std::fs::write(&settings, "#!/bin/sh\nexit 0\n").unwrap();
    std::fs::set_permissions(&settings, std::fs::Permissions::from_mode(0o755)).unwrap();
    let config = root.join("compositor.toml");
    std::fs::write(
        &config,
        format!(
            "[policy]\nprivileged_protocols = \"all\"\nlock_idle_max_seconds = 0\n[lock]\nidle_seconds = 0\ncommand = [\"{0}\", \"--lock\"]\n[shell]\ncommand = [\"{0}\"]\n[xwayland]\nenabled = false\n[appearance]\nreduced_motion = true\n[taskbar]\n{taskbar}\n",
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
    session.pointer(f64::from(SIZE.0) - 3.0, f64::from(SIZE.1) / 2.0);
    std::thread::sleep(Duration::from_millis(300));
    Some(session)
}

/// The application: one window that draws itself at the size it is given.
#[derive(Default)]
struct App {
    configured: bool,
    /// The size the compositor last asked for (0: as the window likes).
    wanted: (i32, i32),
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

delegate_noop!(App: ignore wl_compositor::WlCompositor);
delegate_noop!(App: ignore wl_surface::WlSurface);
delegate_noop!(App: ignore wl_shm::WlShm);
delegate_noop!(App: ignore wl_shm_pool::WlShmPool);
delegate_noop!(App: ignore wl_buffer::WlBuffer);
delegate_noop!(App: ignore zxdg_decoration_manager_v1::ZxdgDecorationManagerV1);
delegate_noop!(App: ignore zxdg_toplevel_decoration_v1::ZxdgToplevelDecorationV1);

struct Window {
    queue: EventQueue<App>,
    app: App,
    shm: wl_shm::WlShm,
    surface: wl_surface::WlSurface,
    size: (i32, i32),
    buffers: u32,
}

impl Window {
    fn open(conn: &Connection) -> Self {
        let (globals, mut queue) = registry_queue_init::<App>(conn).unwrap();
        let qh = queue.handle();
        let compositor: wl_compositor::WlCompositor = globals.bind(&qh, 1..=4, ()).unwrap();
        let shm: wl_shm::WlShm = globals.bind(&qh, 1..=1, ()).unwrap();
        let wm: xdg_wm_base::XdgWmBase = globals.bind(&qh, 1..=3, ()).unwrap();
        let surface = compositor.create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let toplevel = xdg.get_toplevel(&qh, ());
        toplevel.set_title("Window".into());
        toplevel.set_app_id("com.boswas.test".into());
        // The compositor's frame, with its title bar, as most applications have it.
        let decorations: zxdg_decoration_manager_v1::ZxdgDecorationManagerV1 = globals.bind(&qh, 1..=1, ()).unwrap();
        let decoration = decorations.get_toplevel_decoration(&toplevel, &qh, ());
        decoration.set_mode(zxdg_toplevel_decoration_v1::Mode::ServerSide);
        surface.commit();
        let mut app = App::default();
        while !app.configured {
            queue.blocking_dispatch(&mut app).unwrap();
        }
        std::mem::forget((toplevel, xdg, wm, compositor, decoration, decorations));
        let mut window = Self { queue, app, shm, surface, size: (0, 0), buffers: 0 };
        window.draw();
        window
    }

    /// Draws the window at the size the compositor asked for (480 by 320
    /// while it leaves the size to the window), when that changed.
    fn draw(&mut self) {
        let wanted = match self.app.wanted {
            (w, h) if w > 0 && h > 0 => (w, h),
            _ => (480, 320),
        };
        if wanted == self.size {
            return;
        }
        let (w, h) = wanted;
        self.buffers += 1;
        let path = format!("/tmp/bwt-buffer-{}-{}", std::process::id(), self.buffers);
        let mut file = std::fs::OpenOptions::new().read(true).write(true).create(true).truncate(true).open(&path).unwrap();
        let row: Vec<u8> = std::iter::repeat_n(0xFF20_6080u32.to_le_bytes(), w as usize).flatten().collect();
        for _ in 0..h {
            file.write_all(&row).unwrap();
        }
        file.flush().unwrap();
        let qh = self.queue.handle();
        let pool = self.shm.create_pool(file.as_fd(), w * h * 4, &qh, ());
        let buffer = pool.create_buffer(0, w, h, w * 4, wl_shm::Format::Xrgb8888, &qh, ());
        self.surface.attach(Some(&buffer), 0, 0);
        self.surface.damage_buffer(0, 0, w, h);
        self.surface.commit();
        let _ = std::fs::remove_file(&path);
        std::mem::forget((buffer, pool));
        self.size = wanted;
    }

    /// Takes what the compositor sent and answers it.
    fn turn(&mut self) {
        self.queue.roundtrip(&mut self.app).unwrap();
        self.draw();
        self.queue.roundtrip(&mut self.app).unwrap();
    }
}

/// Arranges the window as `tile` and returns where it then is.
fn tiled(session: &mut Session, window: &mut Window, id: &Value, tile: &str) -> (i64, i64, i64, i64) {
    session.ok(json!({"cmd": "tile", "window": id, "tile": tile}));
    settled(session, window, tile)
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

/// Everything that depends on where the taskbar is, for one edge.
fn check(top: bool) {
    let Some(mut session) = start(if top { "position = \"top\"" } else { "position = \"bottom\"" }) else {
        return;
    };
    let (w, h) = (i64::from(SIZE.0), i64::from(SIZE.1));
    let edge = if top { "top" } else { "bottom" };
    // The room the taskbar reserves is at its edge.
    let usable = wait_for("the taskbar to reserve its room", 10, || Some(session.usable()).filter(|usable| usable.3 == h - BAR));
    assert_eq!(usable, (0, if top { BAR } else { 0 }, w, h - BAR), "what is left to windows with the taskbar at the {edge}:\n{}", session.log());
    let strip = if top { 0..BAR as u32 } else { (h - BAR) as u32..h as u32 };

    // A window, maximised and snapped: it takes what the taskbar leaves.
    let conn = {
        let path = session.root.join("run").join(&session.display);
        Connection::from_socket(UnixStream::connect(path).unwrap()).unwrap()
    };
    let mut window = Window::open(&conn);
    let id = wait_for("the window in the list", 10, || {
        window.turn();
        session.ok(json!({"cmd": "windows"})).as_array().and_then(|list| list.first().map(|w| w["id"].clone()))
    });
    assert_eq!(tiled(&mut session, &mut window, &id, "maximized"), usable, "a maximised window with the taskbar at the {edge}");
    let (ux, uy, uw, uh) = usable;
    assert_eq!(tiled(&mut session, &mut window, &id, "left"), (ux, uy, uw / 2, uh), "the left half");
    let quarter = tiled(&mut session, &mut window, &id, "bottom-right");
    assert_eq!((quarter.1 + quarter.3, quarter.0 + quarter.2), (uy + uh, ux + uw), "the lower right quarter ends at the corner of what is left");
    assert_eq!(quarter.1, uy + uh - quarter.3);
    assert!(quarter.1 >= uy + uh / 2 - 1, "{quarter:?}");
    let upper = tiled(&mut session, &mut window, &id, "top-left");
    assert_eq!((upper.0, upper.1), (ux, uy), "the upper left quarter begins where the taskbar ends");

    // Dragged by its title bar to the top edge of the screen, the window
    // is maximised.
    let middle = w as f64 / 2.0;
    let grab = |rect: (i64, i64, i64, i64)| (rect.0 as f64 + 120.0, rect.1 as f64 + 16.0);
    let floating = tiled(&mut session, &mut window, &id, "floating");
    assert!(floating.1 >= uy && floating.2 < uw, "a floating window lies in what is left: {floating:?}");
    session.drag(grab(floating), &[(middle + 300.0, 300.0), (middle + 300.0, 2.0)]);
    assert_eq!(settled(&mut session, &mut window, "maximized"), usable, "dropped at the top edge of the screen");
    // Restored, it is where it was dropped (held 16 under its top, let go
    // at y 2), but not with its title bar under a taskbar at the top.
    let floating = tiled(&mut session, &mut window, &id, "floating");
    let expected = if top { uy } else { 2 - 16 };
    assert_eq!(floating.1, expected, "a window maximised at the top edge comes back with its title bar in reach");
    if top {
        // The taskbar is the top edge: a drop on it maximises too (the
        // window would lie with its title bar under the taskbar).
        session.drag(grab(floating), &[(middle + 300.0, 300.0), (middle + 300.0, 30.0)]);
        assert_eq!(settled(&mut session, &mut window, "maximized"), usable, "dropped on the taskbar");
        // Dropped just under the taskbar (held at the foot of its title
        // bar, so that its top would be in the taskbar's strip): it stays
        // a floating window, under the taskbar's lower edge.
        let floating = tiled(&mut session, &mut window, &id, "floating");
        let foot = (floating.0 as f64 + 120.0, floating.1 as f64 + 30.0);
        session.drag(foot, &[(middle + 300.0, 300.0), (middle + 300.0, uy as f64 + 14.0)]);
        let dropped = settled(&mut session, &mut window, "floating");
        assert_eq!(dropped.1, uy, "dropped with its top in the taskbar's strip, it lies under the taskbar");
    }
    // Dragged near the middle of the top, the snap layouts open there,
    // under a taskbar at the top; a drop on the first zone snaps the window
    // to the left half. (The layouts are 339 wide, centred, 8 under the
    // edge; their zones begin 12 in.)
    let floating = tiled(&mut session, &mut window, &id, "floating");
    let layouts_top = uy as f64 + 8.0;
    session.drag(grab(floating), &[(middle, 300.0), (middle, uy as f64 + 10.0), (middle - 339.0 / 2.0 + 12.0 + 20.0, layouts_top + 12.0 + 20.0)]);
    assert_eq!(settled(&mut session, &mut window, "left"), (ux, uy, uw / 2, uh), "dropped on the first zone of the snap layouts");
    // Out of the way again for the pictures.
    session.ok(json!({"cmd": "minimize", "window": id}));
    std::thread::sleep(Duration::from_millis(700));

    // Start opens beside the taskbar, away from it, in the middle.
    let before = session.shot();
    session.key(KEY_LEFTMETA);
    std::thread::sleep(Duration::from_millis(1500));
    let open = session.shot();
    let (left, up, right, down) = open.changed(&before, strip.clone()).unwrap_or_else(|| panic!("Start did not open:\n{}", session.log()));
    let (left, up, right, down) = (i64::from(left), i64::from(up), i64::from(right), i64::from(down));
    assert!(right - left >= 600 && down - up >= 400, "Start is a large panel: {left}, {up} to {right}, {down}");
    assert!(((left + right) / 2 - w / 2).abs() <= 2, "in the middle: {left} to {right}");
    if top {
        assert!((BAR..=BAR + 14).contains(&up), "Start begins right under the taskbar: at {up}");
        assert!(down <= h - 30, "and ends on the screen, well above its lower edge: at {down}");
    } else {
        assert!((h - BAR - 14..=h - BAR).contains(&down), "Start ends right above the taskbar: at {down}");
        assert!(up >= 30, "and begins on the screen, well under its upper edge: at {up}");
    }
    session.key(KEY_ESC);
    std::thread::sleep(Duration::from_millis(800));
    assert_eq!(session.shot().changed(&before, strip.clone()), None, "Start is gone again");

    // The taskbar's own menu (a right-click on its background, left of the
    // group in the middle) opens away from it.
    let bar_y = if top { 24.0 } else { h as f64 - 24.0 };
    session.pointer(200.0, bar_y);
    std::thread::sleep(Duration::from_millis(300));
    let closed = session.shot();
    for pressed in [true, false] {
        session.call(json!({"cmd": "button", "button": BTN_RIGHT, "pressed": pressed}));
        std::thread::sleep(Duration::from_millis(30));
    }
    std::thread::sleep(Duration::from_millis(800));
    let menu = session.shot();
    let (left, up, right, down) = menu.changed(&closed, strip.clone()).unwrap_or_else(|| panic!("the taskbar's menu did not open:\n{}", session.log()));
    let (left, up, right, down) = (i64::from(left), i64::from(up), i64::from(right), i64::from(down));
    assert!(left <= 200 + 14 && (200 + 100..=200 + 400).contains(&right), "at the pointer: {left} to {right}");
    if top {
        assert!((BAR..=BAR + 8).contains(&up) && down <= BAR + 200, "the menu hangs under the taskbar: {up} to {down}");
    } else {
        assert!((h - BAR - 8..=h - BAR).contains(&down) && up >= h - BAR - 200, "the menu stands on the taskbar: {up} to {down}");
    }
    session.key(KEY_ESC);
    std::thread::sleep(Duration::from_millis(500));
    drop(window);
}

#[test]
fn at_the_bottom_windows_and_start_keep_above_the_taskbar() {
    check(false);
}

#[test]
fn at_the_top_windows_and_start_keep_under_the_taskbar() {
    check(true);
}

#[test]
fn a_taskbar_at_the_top_that_hides_itself_comes_when_the_pointer_reaches_the_top_edge() {
    let Some(mut session) = start("position = \"top\"\nauto_hide = true") else {
        return;
    };
    let (w, h) = (i64::from(SIZE.0), i64::from(SIZE.1));
    // It reserves nothing: windows have the whole screen.
    assert_eq!(session.usable(), (0, 0, w, h), "{}", session.log());
    let strip = 4..BAR as u32 - 4;
    let area = (strip.end - strip.start) as usize * SIZE.0 as usize;
    // Out of sight (the pointer is at the right edge, half way down).
    std::thread::sleep(Duration::from_millis(800));
    let hidden = session.shot();
    // The pointer at the top edge: there it is, along the top.
    session.pointer(f64::from(SIZE.0) / 2.0, 0.0);
    let shown = wait_for("the taskbar to come", 10, || {
        let shot = session.shot();
        (shot.differing(&hidden, strip.clone()) > area / 2).then_some(shot)
    });
    // Nothing but its strip at the top changed (the pointer itself, which
    // was at the right edge, is the little that did).
    let elsewhere = shown.differing(&hidden, BAR as u32 + 12..SIZE.1);
    assert!(elsewhere < 1500, "something else changed with it: {elsewhere} pixels");
    assert_eq!(session.usable(), (0, 0, w, h), "it still reserves nothing");
    // Away from it: gone again after a moment.
    session.pointer(f64::from(SIZE.0) - 3.0, f64::from(SIZE.1) / 2.0);
    wait_for("the taskbar to go", 10, || (session.shot().differing(&hidden, strip.clone()) < area / 100).then_some(()));
}

#[test]
fn the_taskbar_moves_to_the_top_and_back_while_the_session_runs() {
    let Some(mut session) = start("position = \"bottom\"") else {
        return;
    };
    let (w, h) = (i64::from(SIZE.0), i64::from(SIZE.1));
    assert_eq!(session.usable(), (0, 0, w, h - BAR));
    let conn = {
        let path = session.root.join("run").join(&session.display);
        Connection::from_socket(UnixStream::connect(path).unwrap()).unwrap()
    };
    let mut window = Window::open(&conn);
    let id = wait_for("the window in the list", 10, || {
        window.turn();
        session.ok(json!({"cmd": "windows"})).as_array().and_then(|list| list.first().map(|w| w["id"].clone()))
    });
    // A floating window near the top of the screen: its title bar is where
    // a taskbar at the top will be.
    let floating = settled(&mut session, &mut window, "floating");
    session.drag((floating.0 as f64 + 120.0, floating.1 as f64 + 16.0), &[(700.0, 300.0), (700.0, 36.0)]);
    let high = settled(&mut session, &mut window, "floating");
    assert_eq!(high.1, 20, "dropped near the top, with the taskbar at the bottom: {high:?}");
    // Settings writes the user's file and asks the compositor to read it.
    let user = session.root.join("home/.config/boswas/compositor.toml");
    std::fs::create_dir_all(user.parent().unwrap()).unwrap();
    let set = |session: &mut Session, position: &str| {
        std::fs::write(&user, format!("[appearance]\nreduced_motion = true\n[taskbar]\nposition = \"{position}\"\n")).unwrap();
        session.ok(json!({"cmd": "reload-config"}));
    };
    set(&mut session, "top");
    wait_for("the taskbar to reserve its room at the top", 10, || (session.usable() == (0, BAR, w, h - BAR)).then_some(()));
    // The window came down from under it.
    let low = settled(&mut session, &mut window, "floating");
    assert_eq!((low.0, low.1, low.2, low.3), (high.0, BAR, high.2, high.3), "its title bar is in reach again");
    // A maximised window takes the new room, and Start opens under the taskbar.
    assert_eq!(tiled(&mut session, &mut window, &id, "maximized"), (0, BAR, w, h - BAR));
    session.ok(json!({"cmd": "minimize", "window": id}));
    std::thread::sleep(Duration::from_millis(900));
    let before = session.shot();
    session.key(KEY_LEFTMETA);
    std::thread::sleep(Duration::from_millis(1500));
    let (_, up, _, down) = session.shot().changed(&before, 0..BAR as u32).unwrap_or_else(|| panic!("Start did not open:\n{}", session.log()));
    assert!((BAR..=BAR + 14).contains(&i64::from(up)) && i64::from(down) <= h - 30, "Start under the taskbar: {up} to {down}");
    session.key(KEY_ESC);
    std::thread::sleep(Duration::from_millis(800));
    // And back to the bottom.
    set(&mut session, "bottom");
    wait_for("the taskbar to reserve its room at the bottom", 10, || (session.usable() == (0, 0, w, h - BAR)).then_some(()));
    session.ok(json!({"cmd": "activate", "window": id}));
    assert_eq!(settled(&mut session, &mut window, "maximized"), (0, 0, w, h - BAR), "the maximised window follows");
    session.ok(json!({"cmd": "minimize", "window": id}));
    std::thread::sleep(Duration::from_millis(900));
    let before = session.shot();
    session.key(KEY_LEFTMETA);
    std::thread::sleep(Duration::from_millis(1500));
    let (_, up, _, down) = session.shot().changed(&before, (h - BAR) as u32..h as u32).unwrap_or_else(|| panic!("Start did not open:\n{}", session.log()));
    assert!((h - BAR - 14..=h - BAR).contains(&i64::from(down)) && i64::from(up) >= 30, "Start above the taskbar: {up} to {down}");
    session.key(KEY_ESC);
    drop(window);
}
