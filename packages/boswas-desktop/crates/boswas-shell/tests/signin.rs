//! End to end: the on-screen keyboard of the sign-in screen and of the lock
//! screen, on the real compositor's headless back end.
//!
//! * **The sign-in screen.** The compositor runs this shell as the greeter,
//!   as on the login screen, and the test stands in for greetd, the login
//!   daemon the greeter hands the name and the password to. A finger wakes
//!   the screen, which brings the keyboard; the password is typed on it
//!   with fingers and with the pointer (Shift for one key, a key held, two
//!   fingers at once, Backspace held until what was typed is gone), and
//!   Enter on it signs in. What the stand-in is handed is what was typed,
//!   so the keys were read with the session's keymap and reached the
//!   password field. While a letter of the password is held, the keyboard
//!   looks as it does at rest.
//! * **The lock screen.** The session is locked with the compositor's own
//!   lock screen (this shell with `--lock`). A click wakes it without a
//!   keyboard; the button at the bottom shows the keyboard and takes it
//!   away again; a wrong password typed on it leaves the session locked.
//!   With the on-screen keyboard turned on in the person's settings, the
//!   keyboard comes with the sign-in view by itself.
//! * **A device's choice.** The login screen's compositor file can turn
//!   the keyboard on for the sign-in screen; without that a click wakes it
//!   without a keyboard and the button beside the power button shows it.
//!
//! Skipped (with a message) where the compositor was not built next to the
//! shell (`cargo test -p boswas-shell` alone) or no font is installed.

use std::{
    io::{BufRead, BufReader, Read, Write},
    os::unix::{
        fs::PermissionsExt,
        net::{UnixListener, UnixStream},
    },
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::mpsc,
    time::{Duration, Instant},
};

use serde_json::{json, Value};

/// The headless output, and how high the keyboard is on it at the normal
/// text size (osk.rs: five rows of 52 pixels, the gaps and the border).
const SIZE: (u32, u32) = (1280, 800);
const KEYBOARD: u32 = 300;
const BTN_LEFT: u32 = 0x110;

/// Keys by their row and place in it (osk.rs `rows`): row, letter keys
/// from the left end, width in letter keys.
const SHIFT: (u32, f64, f64) = (3, 0.0, 1.5);
const ENTER: (u32, f64, f64) = (2, 12.75, 2.75);
const BACKSPACE: (u32, f64, f64) = (0, 14.0, 1.5);
const HIDE: (u32, f64, f64) = (4, 14.5, 1.0);

fn key(place: (u32, f64, f64)) -> (f64, f64) {
    let (row, units, width) = place;
    let unit = (f64::from(SIZE.0) - 16.0 + 6.0) / 15.5;
    let row_height = (f64::from(KEYBOARD) - 16.0 + 6.0) / 5.0;
    let top = f64::from(SIZE.1 - KEYBOARD);
    (8.0 + (units + width / 2.0) * unit - 3.0, top + 8.0 + (f64::from(row) + 0.5) * row_height - 3.0)
}

fn letter(letter: char) -> (u32, f64, f64) {
    for (row, (keys, start)) in [("qwertyuiop", 1.5), ("asdfghjkl", 1.75), ("zxcvbnm", 2.5)].into_iter().enumerate() {
        if let Some(index) = keys.find(letter) {
            return (row as u32 + 1, start + index as f64, 1.0);
        }
    }
    panic!("no key for {letter:?}");
}

/// A digit of the top row: Esc, the key left of 1, then 1 to 0.
fn digit(digit: u32) -> (u32, f64, f64) {
    (0, 2.0 + f64::from((digit + 9) % 10), 1.0)
}

struct Session {
    root: PathBuf,
    child: Child,
    control: BufReader<UnixStream>,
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

impl Shot {
    /// Whether the keyboard is at the bottom of the screen: its board is
    /// one opaque colour around its keys, which no wallpaper under glass
    /// is (it has grain). Looked at along the board's upper and lower
    /// border, across the screen.
    fn has_keyboard(&self) -> bool {
        let at = |x: u32, y: u32| self.0[(y * SIZE.0 + x) as usize];
        let first = at(10, SIZE.1 - 3);
        [SIZE.1 - KEYBOARD + 4, SIZE.1 - 3].into_iter().all(|y| (10..SIZE.0 - 10).step_by(7).all(|x| at(x, y) == first))
    }
}

impl Session {
    fn call(&mut self, request: Value) -> Value {
        let sent = self.control.get_mut().write_all((request.to_string() + "\n").as_bytes());
        let mut reply = String::new();
        let read = self.control.read_line(&mut reply);
        if sent.is_err() || read.is_err() || reply.is_empty() {
            panic!("the compositor did not answer {request}\n{}", self.log());
        }
        serde_json::from_str(&reply).unwrap()
    }

    fn ok(&mut self, request: Value) -> Value {
        let reply = self.call(request.clone());
        assert_eq!(reply["ok"], true, "{request}: {reply}");
        reply["data"].clone()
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

    /// The pointer out of the way of everything that is looked at.
    fn park(&mut self) {
        self.pointer((f64::from(SIZE.0) - 3.0, 200.0));
        std::thread::sleep(Duration::from_millis(250));
    }

    /// A touch screen is plugged in, and the programs have noticed.
    fn touch_screen(&mut self) {
        self.ok(json!({"cmd": "touch", "phase": "connect"}));
        std::thread::sleep(Duration::from_millis(500));
    }

    /// A finger: `phase` is down or up.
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

    fn locked(&mut self) -> bool {
        self.ok(json!({"cmd": "version"}))["locked"].as_bool().expect("the compositor says whether the session is locked")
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

/// Starts the compositor with a configuration made by `config` from the
/// shell's path, and `greetd` as the login daemon's socket. `None`: no
/// compositor to run it on. (The configurations say `privileged_protocols
/// = "all"`, the developer's setting: with it the test's connection may
/// move the pointer and put fingers on the screen.)
fn start(config: impl FnOnce(&str) -> String, greetd: Option<&std::path::Path>, root: PathBuf) -> Option<Session> {
    let shell = PathBuf::from(env!("CARGO_BIN_EXE_boswas-shell"));
    let compositor = shell.with_file_name("boswas-compositor");
    if !compositor.is_file() {
        eprintln!("skipped: {} was not built", compositor.display());
        return None;
    }
    for dir in ["home", "run"] {
        std::fs::create_dir_all(root.join(dir)).unwrap();
    }
    std::fs::set_permissions(root.join("run"), std::fs::Permissions::from_mode(0o700)).unwrap();
    let file = root.join("compositor.toml");
    std::fs::write(&file, config(&shell.display().to_string())).unwrap();
    let mut command = Command::new(&compositor);
    command
        .args(["--backend", "headless", "--headless-size", &format!("{}x{}", SIZE.0, SIZE.1), "--test-input", "--print-env", "--config"])
        .arg(&file)
        .env("XDG_RUNTIME_DIR", root.join("run"))
        .env("HOME", root.join("home"))
        .env("XDG_DATA_DIRS", root.join("share"))
        .env("XDG_CURRENT_DESKTOP", "Boswas")
        .env("BOSWAS_LOG", "info")
        .env("LANG", "C.UTF-8")
        .env_remove("LC_ALL")
        .env_remove("XDG_CONFIG_HOME")
        .env_remove("XDG_DATA_HOME")
        .env_remove("XDG_STATE_HOME")
        .env_remove("XDG_CONFIG_DIRS")
        .env_remove("WAYLAND_DISPLAY")
        .env_remove("WAYLAND_SOCKET")
        .env_remove("GREETD_SOCK")
        .env_remove("BOSWAS_SHELL_FAKE_SERVICES")
        .stdout(Stdio::piped())
        .stderr(Stdio::from(std::fs::File::create(root.join("compositor.log")).unwrap()));
    if let Some(greetd) = greetd {
        command.env("GREETD_SOCK", greetd);
    }
    let mut child = command.spawn().expect("the compositor starts");
    let mut stdout = BufReader::new(child.stdout.take().unwrap());
    let mut socket = None;
    for _ in 0..2 {
        let mut line = String::new();
        stdout.read_line(&mut line).unwrap();
        if let Some(value) = line.trim_end().strip_prefix("BOSWAS_COMPOSITOR_SOCKET=") {
            socket = Some(PathBuf::from(value));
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
    let mut session = Session { root, child, control: BufReader::new(stream), shots: 0 };
    // Time for the shell to start, take its settings and draw.
    std::thread::sleep(Duration::from_secs(3));
    if session.log().contains("no usable font") || session.log().contains("cannot show any text") {
        eprintln!("skipped: no font is installed, so the shell does not start");
        return None;
    }
    session.park();
    Some(session)
}

/// One directory per session; Unix socket paths are short.
fn scratch(kind: &str) -> PathBuf {
    let root = PathBuf::from(format!("/tmp/bws{}-{kind}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    std::fs::create_dir_all(&root).unwrap();
    root
}

/// The people the sign-in screen lists on this machine, by the rule of the
/// greeter (lock.rs `login_users`): regular accounts with a login shell.
fn listed_people() -> Vec<String> {
    std::fs::read_to_string("/etc/passwd")
        .unwrap_or_default()
        .lines()
        .filter_map(|line| {
            let fields: Vec<&str> = line.split(':').collect();
            let uid: u32 = fields.get(2)?.parse().ok()?;
            let shell = fields.get(6)?.trim();
            ((1000..60000).contains(&uid) && !shell.ends_with("nologin") && !shell.ends_with("/false") && !fields[0].is_empty()).then(|| fields[0].to_owned())
        })
        .take(8)
        .collect()
}

fn greetd_receive(stream: &mut UnixStream) -> Value {
    let mut length = [0u8; 4];
    stream.read_exact(&mut length).expect("a message of the greeter");
    let mut body = vec![0u8; u32::from_ne_bytes(length) as usize];
    stream.read_exact(&mut body).unwrap();
    serde_json::from_slice(&body).unwrap()
}

fn greetd_send(stream: &mut UnixStream, message: Value) {
    let body = message.to_string();
    stream.write_all(&(body.len() as u32).to_ne_bytes()).unwrap();
    stream.write_all(body.as_bytes()).unwrap();
}

/// greetd for one sign-in (greetd-ipc(7)): it asks for the password, lets
/// anyone in, and tells the test who signed in with what.
fn stand_in_for_greetd(listener: UnixListener, told: mpsc::Sender<(String, String)>) {
    let (mut stream, _) = listener.accept().expect("the greeter connects");
    stream.set_read_timeout(Some(Duration::from_secs(20))).unwrap();
    let create = greetd_receive(&mut stream);
    assert_eq!(create["type"], "create_session", "{create}");
    greetd_send(&mut stream, json!({"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password: "}));
    let answer = greetd_receive(&mut stream);
    assert_eq!(answer["type"], "post_auth_message_response", "{answer}");
    told.send((create["username"].as_str().unwrap_or_default().to_owned(), answer["response"].as_str().unwrap_or_default().to_owned())).unwrap();
    greetd_send(&mut stream, json!({"type": "success"}));
    let start = greetd_receive(&mut stream);
    assert_eq!(start["type"], "start_session", "{start}");
    greetd_send(&mut stream, json!({"type": "success"}));
}

#[test]
fn a_password_typed_on_the_sign_in_screens_keyboard_signs_in() {
    let root = scratch("g");
    let socket = root.join("greetd.sock");
    let listener = UnixListener::bind(&socket).unwrap();
    let (told, hears) = mpsc::channel();
    std::thread::spawn(move || stand_in_for_greetd(listener, told));
    let config = |shell: &str| {
        format!(
            "[policy]\nprivileged_protocols = \"all\"\nlock_idle_max_seconds = 0\n[lock]\nidle_seconds = 0\ncommand = []\n[shell]\ncommand = [\"{shell}\", \"--greeter\"]\n[xwayland]\nenabled = false\n[appearance]\nreduced_motion = true\n"
        )
    };
    let Some(mut session) = start(config, Some(&socket), root) else {
        return;
    };
    let rows = SIZE.1 - KEYBOARD..SIZE.1;
    let clock = session.shot();

    // A finger on the clock: the sign-in view, and the keyboard with it,
    // because there may be nothing else to type on.
    session.touch_screen();
    session.tap((f64::from(SIZE.0) / 2.0, 300.0));
    std::thread::sleep(Duration::from_millis(700));
    let rest = session.shot();
    assert!(!clock.has_keyboard(), "a keyboard on the clock view");
    assert!(rest.has_keyboard(), "no keyboard came with the sign-in view\n{}", session.log());

    // Nobody is listed on a machine without a regular account: the name is
    // typed first, on the same keyboard, and Enter goes on to the password.
    let people = listed_people();
    let name = match people.first() {
        Some(first) => first.clone(),
        None => {
            for key_of in "asha".chars().map(letter) {
                session.tap(key(key_of));
            }
            session.tap(key(ENTER));
            "asha".to_owned()
        }
    };
    std::thread::sleep(Duration::from_millis(300));
    let before = session.shot();

    // Four letters by mistake, and Backspace held until they are gone: it
    // repeats, as the keys that edit do.
    for _ in 0..4 {
        session.tap(key(letter('z')));
    }
    session.touch(0, "down", key(BACKSPACE));
    std::thread::sleep(Duration::from_millis(1500));
    session.touch(0, "up", key(BACKSPACE));
    // "H": Shift for one key.
    session.tap(key(SHIFT));
    session.tap(key(letter('h')));
    // "q", held for more than a second: a letter does not repeat. While it
    // is held, the keyboard shows nothing of it: it is a password's key.
    session.touch(0, "down", key(letter('q')));
    std::thread::sleep(Duration::from_millis(600));
    let held = session.shot();
    assert_eq!(held.changed(&before, rows.clone()), None, "the keyboard shows which key of the password is down");
    std::thread::sleep(Duration::from_millis(600));
    session.touch(0, "up", key(letter('q')));
    // "7" with the pointer, "!" with Shift and the pointer.
    session.click(key(digit(7)));
    session.click(key(SHIFT));
    session.click(key(digit(1)));
    session.park();
    // "x", then "a" and "b" with two fingers, the second down before the
    // first is up.
    session.tap(key(letter('x')));
    session.touch(0, "down", key(letter('a')));
    session.touch(1, "down", key(letter('b')));
    session.touch(0, "up", key(letter('a')));
    session.touch(1, "up", key(letter('b')));
    std::thread::sleep(Duration::from_millis(300));
    // The field shows that something was typed; the keyboard is as it was.
    let typed = session.shot();
    assert!(typed.changed(&before, 0..SIZE.1 - KEYBOARD).is_some(), "nothing reached the password field");
    assert_eq!(typed.changed(&before, rows.clone()), None, "the keyboard looks different after typing");

    // Enter on the keyboard signs in: the login daemon is handed the
    // person and exactly what was typed. (The key acts when the finger
    // goes down; the sign-in screen and its compositor may be gone before
    // the finger is up.)
    session.touch(0, "down", key(ENTER));
    let (user, password) = hears.recv_timeout(Duration::from_secs(15)).unwrap_or_else(|_| panic!("nothing reached the login daemon\n{}", session.log()));
    assert_eq!(user, name);
    assert_eq!(password, "Hq7!xab");
    // Signed in: the sign-in screen and its compositor end, as greetd
    // needs before it starts the session.
    wait_for("the sign-in screen to end", 15, || session.child.try_wait().ok().flatten());
}

#[test]
fn a_device_without_a_keyboard_can_have_the_keyboard_on_its_sign_in_screen_from_the_start() {
    // The login screen's compositor file can say so (`[accessibility]
    // on_screen_keyboard`), for a tablet or a kiosk: then the keyboard
    // comes with the sign-in view whatever woke the screen. Without it, a
    // click wakes the screen without a keyboard, and the button shows it.
    for (kind, settings, comes) in [("t", "[accessibility]\non_screen_keyboard = true\n", true), ("u", "", false)] {
        let config = move |shell: &str| {
            format!(
                "[policy]\nprivileged_protocols = \"all\"\nlock_idle_max_seconds = 0\n[lock]\nidle_seconds = 0\ncommand = []\n[shell]\ncommand = [\"{shell}\", \"--greeter\"]\n[xwayland]\nenabled = false\n[appearance]\nreduced_motion = true\n{settings}"
            )
        };
        let Some(mut session) = start(config, None, scratch(kind)) else {
            return;
        };
        let clock = session.shot();
        session.click((f64::from(SIZE.0) / 2.0, 300.0));
        session.park();
        std::thread::sleep(Duration::from_millis(400));
        let woken = session.shot();
        assert!(!clock.has_keyboard() && woken.changed(&clock, 0..SIZE.1).is_some(), "the sign-in view did not open");
        assert_eq!(woken.has_keyboard(), comes, "the keyboard on the sign-in view\n{}", session.log());
        if !comes {
            // The button is left of the power button, at the bottom right.
            session.click((f64::from(SIZE.0) - 28.0 - 36.0 - 8.0 - 18.0, f64::from(SIZE.1) - 56.0 + 18.0));
            session.park();
            std::thread::sleep(Duration::from_millis(400));
            assert!(session.shot().has_keyboard(), "the button showed no keyboard\n{}", session.log());
        }
    }
}

#[test]
fn the_lock_screen_has_the_keyboard_and_a_wrong_password_on_it_unlocks_nothing() {
    let config = |settings: &'static str| {
        move |shell: &str| {
            format!(
                "[policy]\nprivileged_protocols = \"all\"\nlock_idle_max_seconds = 0\n[lock]\nidle_seconds = 0\ncommand = [\"{shell}\", \"--lock\"]\n[shell]\ncommand = [\"{shell}\"]\n[xwayland]\nenabled = false\n[appearance]\nreduced_motion = true\n{settings}"
            )
        }
    };
    let rows = SIZE.1 - KEYBOARD..SIZE.1;
    // The keyboard's button at the bottom right of the sign-in view, and
    // where it is while the keyboard is shown (lock.rs).
    let button = |keyboard: bool| (f64::from(SIZE.0) - 28.0 - 18.0, f64::from(SIZE.1 - if keyboard { KEYBOARD } else { 0 }) - 56.0 + 18.0);
    {
        let Some(mut session) = start(config(""), None, scratch("l")) else {
            return;
        };
        session.ok(json!({"cmd": "lock"}));
        wait_for("the session to be locked", 10, || session.locked().then_some(()));
        std::thread::sleep(Duration::from_millis(1500));
        // A click wakes the lock screen: the sign-in view, without a
        // keyboard, since this person does not use the on-screen one.
        session.click((f64::from(SIZE.0) / 2.0, 300.0));
        session.park();
        let plain = session.shot();
        // Its button shows it.
        session.click(button(false));
        session.park();
        std::thread::sleep(Duration::from_millis(300));
        let shown = session.shot();
        assert!(!plain.has_keyboard(), "a keyboard came though this person does not use it");
        assert!(shown.has_keyboard(), "the button showed no keyboard\n{}", session.log());
        // A wrong password, typed with the pointer, and Enter.
        for key_of in "nope".chars().map(letter) {
            session.click(key(key_of));
        }
        session.click(key(ENTER));
        session.park();
        // However long the check takes, the session stays locked and the
        // lock screen stays.
        std::thread::sleep(Duration::from_secs(5));
        assert!(session.locked(), "a wrong password unlocked the session");
        assert_eq!(session.child.try_wait().ok().flatten(), None, "the compositor ended");
        let after = session.shot();
        assert_eq!(after.changed(&shown, rows.clone()), None, "the keyboard changed");
        // The keyboard's own key takes it away; the button is back at the
        // bottom of the screen.
        session.click(key(HIDE));
        session.park();
        std::thread::sleep(Duration::from_millis(300));
        let hidden = session.shot();
        assert!(!hidden.has_keyboard());
        assert_eq!(hidden.changed(&plain, rows.clone()), None, "the keyboard left something behind");
        assert!(session.locked());
    }
    {
        // Someone who uses the on-screen keyboard (it is turned on in
        // Settings): it comes with the sign-in view, whatever woke the
        // lock screen.
        let Some(mut session) = start(config("[accessibility]\non_screen_keyboard = true\n"), None, scratch("m")) else {
            return;
        };
        session.ok(json!({"cmd": "lock"}));
        wait_for("the session to be locked", 10, || session.locked().then_some(()));
        std::thread::sleep(Duration::from_millis(1500));
        let clock = session.shot();
        session.click((f64::from(SIZE.0) / 2.0, 300.0));
        session.park();
        std::thread::sleep(Duration::from_millis(300));
        let woken = session.shot();
        assert!(!clock.has_keyboard());
        assert!(woken.has_keyboard(), "no keyboard came with the sign-in view\n{}", session.log());
        // Its button takes it away.
        session.click(button(true));
        session.park();
        std::thread::sleep(Duration::from_millis(300));
        assert!(!session.shot().has_keyboard(), "the button did not take the keyboard away");
        assert!(session.locked());
    }
}
