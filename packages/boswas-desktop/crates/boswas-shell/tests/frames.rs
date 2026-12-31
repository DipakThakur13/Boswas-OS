//! End to end: frames at the display's pace, and nothing drawn that did not
//! change (ADR-0106). The real compositor on its headless back end, at
//! 120 Hz, runs this shell, both with their per-frame statistics on
//! (`boswas_compositor::stats=trace`, `boswas_shell::stats=debug`).
//!
//! - A still desktop draws nothing, and the shell does not wake: no frame
//!   of the compositor, no drawing of the shell, and far fewer wake-ups of
//!   the shell's main thread than the display has refreshes (a timer of the
//!   shell that fired every frame would show here).
//! - A notification's banner slides in and out frame by frame, drawn by the
//!   shell: its frames come a refresh of the 120 Hz output apart, not the
//!   16.7 ms of a 60 Hz clock (which is what the shell kept for them before
//!   ADR-0106), and each draws only a part of the screen.
//! - Start opens and closes, faded and slid by the compositor with the
//!   drawing the shell sent once: its frames come a refresh apart too, and
//!   the shell draws no frame of the transition.
//! - A pointer on the taskbar draws only the controls it touches, and a
//!   selection band dragged over the desktop only the band, not the whole
//!   background (which it did until ADR-0106).
//! - With `[appearance] reduced_motion = true` none of it moves: Start is
//!   there in a frame or two and gone in as few, and a banner is drawn
//!   where it stands, not on its way.
//!
//! The headless back end draws with pixman and has no vertical blank (a
//! timer stands in for it): this holds the pacing and the damage, and says
//! nothing about a graphics chip. The limits are wide enough for a slow,
//! shared machine: what they catch is a 60 Hz clock and a whole-screen
//! redraw, not a millisecond.
//!
//! Skipped (with a message) where the compositor was not built next to the
//! shell (`cargo test -p boswas-shell` alone) or no font is installed (the
//! desktop does not start without one).

use std::{
    io::{BufRead, BufReader, Write},
    os::unix::{fs::PermissionsExt, net::UnixStream},
    path::PathBuf,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

use serde_json::{json, Value};

const SIZE: (u32, u32) = (1280, 800);
const HERTZ: u32 = 120;
/// One refresh of the output, in milliseconds.
const REFRESH_MS: f64 = 1000.0 / HERTZ as f64;
/// evdev key codes.
const KEY_ENTER: u32 = 28;
const KEY_LEFTMETA: u32 = 125;
const KEY_SYSRQ: u32 = 99;
const BTN_LEFT: u32 = 0x110;

struct Session {
    root: PathBuf,
    child: Child,
    control: BufReader<UnixStream>,
}

impl Drop for Session {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
        let _ = std::fs::remove_dir_all(&self.root);
    }
}

/// One frame of the compositor, from its log.
#[derive(Clone, Copy, Debug)]
struct Frame {
    /// Milliseconds since the frame of the output before it.
    interval: f64,
    /// The share of the output it drew.
    drawn: f64,
}

impl Session {
    fn call(&mut self, request: Value) -> Value {
        let stream = self.control.get_mut();
        stream.write_all((request.to_string() + "\n").as_bytes()).unwrap();
        let mut reply = String::new();
        self.control.read_line(&mut reply).unwrap();
        serde_json::from_str(&reply).unwrap()
    }

    fn key(&mut self, code: u32) {
        for pressed in [true, false] {
            self.call(json!({"cmd": "key", "keycode": code, "pressed": pressed}));
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    fn log(&self) -> String {
        std::fs::read_to_string(self.root.join("desktop.log")).unwrap_or_default()
    }

    /// What was logged since `mark` (a length of the log).
    fn since(&self, mark: usize) -> String {
        self.log().get(mark..).unwrap_or_default().to_owned()
    }

    /// Waits until the shell has drawn its taskbar; `false`, with a
    /// message, where it does not (no font is installed).
    fn ready(&self) -> bool {
        let deadline = Instant::now() + Duration::from_secs(20);
        while Instant::now() < deadline && !self.log().contains("stats: draw Taskbar") {
            std::thread::sleep(Duration::from_millis(200));
        }
        let drawn = self.log().contains("stats: draw Taskbar");
        if !drawn {
            eprintln!("skipped: the shell drew no taskbar (no font is installed?)\n{}", self.log());
        }
        drawn
    }

    /// The shell's process: the child of the compositor that runs the shell.
    fn shell_pid(&self) -> Option<u32> {
        let compositor = self.child.id();
        std::fs::read_dir("/proc").ok()?.flatten().find_map(|entry| {
            let pid: u32 = entry.file_name().to_str()?.parse().ok()?;
            let stat = std::fs::read_to_string(entry.path().join("stat")).ok()?;
            // "pid (comm) state ppid ...": the name may hold spaces.
            let after = stat.rsplit_once(") ")?.1;
            let parent: u32 = after.split(' ').nth(1)?.parse().ok()?;
            let name = std::fs::read_to_string(entry.path().join("comm")).ok()?;
            (parent == compositor && name.trim() == "boswas-shell").then_some(pid)
        })
    }
}

/// How often a thread gave the processor up to wait (each wake-up is one).
fn waits(pid: u32, thread: u32) -> Option<u64> {
    let status = std::fs::read_to_string(format!("/proc/{pid}/task/{thread}/status")).ok()?;
    status.lines().find_map(|line| line.strip_prefix("voluntary_ctxt_switches:")?.trim().parse().ok())
}

fn frames(log: &str) -> Vec<Frame> {
    log.lines()
        .filter(|line| line.contains("stats: frame "))
        .filter_map(|line| {
            let field = |name: &str| line.split_whitespace().find_map(|word| word.strip_prefix(name));
            Some(Frame { interval: field("interval_us=")?.parse::<f64>().ok()? / 1000.0, drawn: field("drawn=")?.parse().ok()? })
        })
        .collect()
}

/// The shell's drawings of one surface: the share of the surface each sent.
fn drawings(log: &str, surface: &str) -> Vec<f64> {
    log.lines()
        .filter(|line| line.contains("stats: draw ") && line.contains(&format!("draw {surface}")))
        .filter_map(|line| {
            let mut words = line.split_whitespace().skip_while(|word| *word != "draw").skip(2);
            let (w, h) = words.next()?.split_once('x')?;
            let damage = line.split_whitespace().find_map(|word| word.strip_prefix("damage="))?;
            let size = damage.split('+').next()?;
            let Some((dw, dh)) = size.split_once('x') else {
                return Some(0.0);
            };
            Some(dw.parse::<f64>().ok()? * dh.parse::<f64>().ok()? / (w.parse::<f64>().ok()? * h.parse::<f64>().ok()?).max(1.0))
        })
        .collect()
}

fn median(mut values: Vec<f64>) -> f64 {
    values.sort_by(f64::total_cmp);
    values.get(values.len() / 2).copied().unwrap_or(0.0)
}

/// The times between frames that followed one another (a pause before a
/// transition is not a frame time).
fn paced(frames: &[Frame]) -> Vec<f64> {
    frames.iter().map(|frame| frame.interval).filter(|interval| *interval > 0.0 && *interval < 4.0 * REFRESH_MS).collect()
}

/// A desktop; `more` is added to the compositor's configuration.
fn start(more: &str) -> Option<Session> {
    let shell = PathBuf::from(env!("CARGO_BIN_EXE_boswas-shell"));
    let compositor = shell.with_file_name("boswas-compositor");
    if !compositor.is_file() {
        eprintln!("skipped: {} was not built", compositor.display());
        return None;
    }
    // Unix socket paths are short: a short directory under /tmp.
    let root = PathBuf::from(format!("/tmp/bwf{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    std::fs::create_dir_all(root.join("home/Pictures")).unwrap();
    std::fs::create_dir_all(root.join("run")).unwrap();
    std::fs::set_permissions(root.join("run"), std::fs::Permissions::from_mode(0o700)).unwrap();
    let config = root.join("compositor.toml");
    std::fs::write(
        &config,
        format!(
            "[policy]\nprivileged_protocols = \"all\"\nlock_idle_max_seconds = 0\n[lock]\nidle_seconds = 0\ncommand = [\"{0}\", \"--lock\"]\n[shell]\ncommand = [\"{0}\"]\n[xwayland]\nenabled = false\n{more}",
            shell.display()
        ),
    )
    .unwrap();
    let mut child = Command::new(&compositor)
        .args(["--backend", "headless", "--headless-size", &format!("{}x{}", SIZE.0, SIZE.1), "--headless-refresh", &HERTZ.to_string(), "--test-input", "--print-env", "--config"])
        .arg(&config)
        .env("XDG_RUNTIME_DIR", root.join("run"))
        .env("HOME", root.join("home"))
        .env("XDG_DATA_DIRS", "/usr/share")
        .env("XDG_CURRENT_DESKTOP", "Boswas")
        .env("BOSWAS_LOG", "warn,boswas_compositor::stats=trace,boswas_shell::stats=debug")
        .env("NO_COLOR", "1")
        .env_remove("XDG_CONFIG_HOME")
        .env_remove("XDG_DATA_HOME")
        .env_remove("XDG_STATE_HOME")
        .env_remove("XDG_CONFIG_DIRS")
        .env_remove("WAYLAND_DISPLAY")
        .env_remove("WAYLAND_SOCKET")
        .env_remove("BOSWAS_SHELL_FAKE_SERVICES")
        .stdout(Stdio::piped())
        .stderr(Stdio::from(std::fs::File::create(root.join("desktop.log")).unwrap()))
        .spawn()
        .expect("the compositor starts");
    let mut stdout = BufReader::new(child.stdout.take().unwrap());
    let mut socket = None;
    for _ in 0..2 {
        let mut line = String::new();
        stdout.read_line(&mut line).unwrap();
        if let Some(value) = line.trim_end().strip_prefix("BOSWAS_COMPOSITOR_SOCKET=") {
            socket = Some(PathBuf::from(value));
        }
    }
    // Programs the compositor starts write to this pipe: keep it open.
    std::thread::spawn(move || {
        let mut sink = String::new();
        while stdout.read_line(&mut sink).is_ok_and(|n| n > 0) {
            sink.clear();
        }
    });
    let stream = UnixStream::connect(socket.expect("the control socket")).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
    Some(Session { root, child, control: BufReader::new(stream) })
}

#[test]
fn frames_come_at_the_displays_pace_and_only_what_changed_is_drawn() {
    let Some(mut session) = start("") else {
        return;
    };
    if !session.ready() {
        return;
    }
    // The pointer away from everything, then quiet.
    session.call(json!({"cmd": "pointer", "x": f64::from(SIZE.0) / 2.0, "y": f64::from(SIZE.1) / 3.0}));
    std::thread::sleep(Duration::from_secs(5));

    // 1. A still desktop: nothing is drawn, and the shell sleeps. (The
    // clock is drawn again when its minute turns: one drawing is allowed.)
    let pid = session.shell_pid().expect("the compositor runs the shell");
    let mark = session.log().len();
    let before = waits(pid, pid).expect("the shell's main thread");
    std::thread::sleep(Duration::from_secs(2));
    let woken = waits(pid, pid).expect("the shell's main thread") - before;
    let quiet = session.since(mark);
    assert!(frames(&quiet).len() <= 2, "a still desktop draws nothing:\n{quiet}");
    assert!(quiet.matches("stats: draw ").count() <= 2, "the shell draws nothing while nothing changes:\n{quiet}");
    let refreshes = u64::from(2 * HERTZ);
    eprintln!("still desktop: {} frames, {woken} wake-ups of the shell in 2 s", frames(&quiet).len());
    assert!(woken < refreshes / 4, "the shell's main thread woke {woken} times in 2 s on a still desktop ({refreshes} refreshes): a timer runs");

    // 2. A banner (the notification of a screenshot: Print shows the
    // capture view, Enter takes the picture) slides in, drawn by the shell
    // frame by frame.
    session.key(KEY_SYSRQ);
    std::thread::sleep(Duration::from_millis(1500));
    assert!(!session.log().contains("stats: draw Toasts"), "no banner before the screenshot's");
    session.key(KEY_ENTER);
    let deadline = Instant::now() + Duration::from_secs(15);
    while Instant::now() < deadline && !session.log().contains("stats: draw Toasts") {
        std::thread::sleep(Duration::from_millis(2));
    }
    // From its first drawing on: what the capture view drew is before it.
    let log = session.log();
    let mark = log.find("stats: draw Toasts").and_then(|at| log[..at].rfind('\n')).unwrap_or(0);
    let deadline = Instant::now() + Duration::from_secs(10);
    while Instant::now() < deadline && drawings(&session.since(mark), "Toasts").len() < 8 {
        std::thread::sleep(Duration::from_millis(50));
    }
    std::thread::sleep(Duration::from_millis(600));
    let toast = session.since(mark);
    let slides = drawings(&toast, "Toasts");
    assert!(slides.len() >= 8, "the banner is drawn frame by frame as it slides in: {} drawings\n{toast}", slides.len());
    // Its frames follow the 120 Hz output, not a 60 Hz clock.
    let pace = median(paced(&frames(&toast)));
    assert!(pace > 0.5 * REFRESH_MS && pace < 1.6 * REFRESH_MS, "a sliding banner's frames come {pace:.1} ms apart on a {HERTZ} Hz output (a refresh is {REFRESH_MS:.1} ms; 16.7 would be a 60 Hz clock)");
    let slide_share = median(frames(&toast).iter().map(|frame| frame.drawn).collect());
    eprintln!("a banner sliding in: {} drawings, frames {pace:.1} ms apart, {:.1} % of the screen each", slides.len(), slide_share * 100.0);
    assert!(slide_share < 0.3, "a frame of the slide draws {:.0} % of the screen", slide_share * 100.0);
    // It stands: nothing more is drawn, and the shell sleeps again.
    std::thread::sleep(Duration::from_millis(800));
    let mark = session.log().len();
    let before = waits(pid, pid).unwrap_or(0);
    std::thread::sleep(Duration::from_secs(1));
    let woken = waits(pid, pid).unwrap_or(0) - before;
    let standing = session.since(mark);
    assert!(drawings(&standing, "Toasts").is_empty(), "a banner that stands is not drawn again:\n{standing}");
    assert!(woken < u64::from(HERTZ) / 4, "the shell woke {woken} times in a second while a banner stood");
    // Let it leave (its time is a few seconds), frame by frame as well.
    let mark = session.log().len();
    let deadline = Instant::now() + Duration::from_secs(12);
    while Instant::now() < deadline && drawings(&session.since(mark), "Toasts").len() < 4 {
        std::thread::sleep(Duration::from_millis(100));
    }
    std::thread::sleep(Duration::from_millis(600));
    assert!(drawings(&session.since(mark), "Toasts").len() >= 4, "the banner leaves frame by frame:\n{}", session.since(mark));

    // 3. Start, opened and closed three times: the compositor fades and
    // slides it; the shell draws it once or not at all.
    session.key(KEY_LEFTMETA);
    std::thread::sleep(Duration::from_millis(700));
    session.key(KEY_LEFTMETA);
    std::thread::sleep(Duration::from_millis(700));
    let mark = session.log().len();
    for _ in 0..3 {
        session.key(KEY_LEFTMETA);
        std::thread::sleep(Duration::from_millis(600));
        session.key(KEY_LEFTMETA);
        std::thread::sleep(Duration::from_millis(600));
    }
    let opened = session.since(mark);
    let transition = frames(&opened);
    // Three openings of 180 ms and three closings of 120 ms at 120 Hz are
    // about a hundred frames; half of that at 60.
    assert!(transition.len() >= 60, "Start's transitions are drawn at the display's pace: {} frames in 0.9 s of motion", transition.len());
    let pace = median(paced(&transition));
    assert!(pace > 0.5 * REFRESH_MS && pace < 1.6 * REFRESH_MS, "Start's frames come {pace:.1} ms apart on a {HERTZ} Hz output");
    let drawn = drawings(&opened, "Flyout");
    eprintln!("Start opened and closed three times: {} frames, {pace:.1} ms apart, {} drawings of the shell", transition.len(), drawn.len());
    let whole = drawn.iter().filter(|share| **share > 0.5).count();
    assert!(whole <= 6, "the shell draws Start once per opening at most, not every frame: {whole} whole drawings of {}", drawn.len());

    // 4. The pointer along the taskbar: only the controls it touches.
    let y = f64::from(SIZE.1) - 24.0;
    session.call(json!({"cmd": "pointer", "x": 300.0, "y": y}));
    std::thread::sleep(Duration::from_millis(400));
    let mark = session.log().len();
    for step in 0..120 {
        session.call(json!({"cmd": "pointer", "x": 300.0 + f64::from(step) * 5.0, "y": y}));
        std::thread::sleep(Duration::from_micros(1_000_000 / u64::from(HERTZ)));
    }
    std::thread::sleep(Duration::from_millis(400));
    let hover = session.since(mark);
    let parts = drawings(&hover, "Taskbar");
    assert!(!parts.is_empty(), "the taskbar answers the pointer:\n{hover}");
    let sent = median(parts.iter().copied().filter(|share| *share > 0.0).collect());
    assert!(sent < 0.25, "a hover on the taskbar sends {:.0} % of it", sent * 100.0);
    let screen = median(frames(&hover).iter().map(|frame| frame.drawn).collect());
    eprintln!("a pointer along the taskbar: {} drawings sending {:.1} % of it, {:.2} % of the screen per frame", parts.len(), sent * 100.0, screen * 100.0);
    assert!(screen < 0.05, "and the compositor draws {:.1} % of the screen for it", screen * 100.0);

    // A selection band dragged over the empty desktop: the band, not the
    // background.
    session.call(json!({"cmd": "pointer", "x": 120.0, "y": 240.0}));
    std::thread::sleep(Duration::from_millis(300));
    let mark = session.log().len();
    session.call(json!({"cmd": "button", "button": BTN_LEFT, "pressed": true}));
    for step in 0..90 {
        session.call(json!({"cmd": "pointer", "x": 120.0 + f64::from(step) * 2.0, "y": 240.0 + f64::from(step) * 2.5}));
        std::thread::sleep(Duration::from_micros(1_000_000 / u64::from(HERTZ)));
    }
    session.call(json!({"cmd": "button", "button": BTN_LEFT, "pressed": false}));
    std::thread::sleep(Duration::from_millis(400));
    let band = session.since(mark);
    let parts: Vec<f64> = drawings(&band, "Wallpaper").into_iter().filter(|share| *share > 0.0).collect();
    assert!(parts.len() >= 20, "the band follows the pointer: {} drawings\n{band}", parts.len());
    let sent = median(parts.clone());
    let screen = median(frames(&band).iter().map(|frame| frame.drawn).collect());
    eprintln!("a selection band on the desktop: {} drawings sending {:.1} % of the background, {:.1} % of the screen per frame", parts.len(), sent * 100.0, screen * 100.0);
    assert!(sent < 0.25 && screen < 0.25, "a band of a few hundred pixels sends {:.0} % of the background and draws {:.0} % of the screen", sent * 100.0, screen * 100.0);

    // 5. Reduced motion: the same actions, and nothing on its way.
    drop(session);
    let Some(mut session) = start("[appearance]\nreduced_motion = true\n") else {
        return;
    };
    if !session.ready() {
        return;
    }
    session.call(json!({"cmd": "pointer", "x": f64::from(SIZE.0) / 2.0, "y": f64::from(SIZE.1) / 3.0}));
    std::thread::sleep(Duration::from_secs(4));
    session.key(KEY_LEFTMETA);
    std::thread::sleep(Duration::from_millis(700));
    session.key(KEY_LEFTMETA);
    std::thread::sleep(Duration::from_millis(700));
    let mark = session.log().len();
    for _ in 0..3 {
        session.key(KEY_LEFTMETA);
        std::thread::sleep(Duration::from_millis(600));
        session.key(KEY_LEFTMETA);
        std::thread::sleep(Duration::from_millis(600));
    }
    let still = frames(&session.since(mark));
    eprintln!("reduced motion, Start opened and closed three times: {} frames", still.len());
    assert!(!still.is_empty(), "Start is shown");
    assert!(still.len() <= 30, "with reduced motion Start is there and gone without a transition: {} frames for three openings and closings (about a hundred with motion)", still.len());
    session.key(KEY_SYSRQ);
    std::thread::sleep(Duration::from_millis(1500));
    let mark = session.log().len();
    session.key(KEY_ENTER);
    let deadline = Instant::now() + Duration::from_secs(15);
    while Instant::now() < deadline && drawings(&session.since(mark), "Toasts").is_empty() {
        std::thread::sleep(Duration::from_millis(20));
    }
    std::thread::sleep(Duration::from_millis(800));
    let banner = drawings(&session.since(mark), "Toasts");
    eprintln!("reduced motion, a banner: {} drawings", banner.len());
    assert!(!banner.is_empty() && banner.len() <= 4, "with reduced motion a banner is drawn where it stands: {} drawings (about twenty on its way)", banner.len());
}
