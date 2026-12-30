//! End to end: the real compositor on its headless back end runs this
//! shell in a home whose list of recently used files
//! (`~/.local/share/recently-used.xbel`) names a launcher, a picture and a
//! text file. Start shows them under "Recommended": Tab reaches the newest
//! and Enter opens it. The launcher is not started (it is not marked as a
//! program): it opens as text. Delete takes it out of the shared list, and
//! only it. The picture then opens in the default application for
//! pictures, and a file found by Start's search opens the same way. The
//! applications are stand-ins on a private `XDG_DATA_DIRS` that write down
//! how they were started; everything is checked in the files.
//!
//! Skipped (with a message) where the compositor was not built next to the
//! shell (`cargo test -p boswas-shell` alone) or no font is installed.

use std::{
    io::{BufRead, BufReader, Write},
    os::unix::{fs::PermissionsExt, net::UnixStream},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

use serde_json::{json, Value};

const SIZE: (u32, u32) = (1280, 800);
/// evdev key codes.
const KEY_TAB: u32 = 15;
const KEY_ENTER: u32 = 28;
const KEY_DELETE: u32 = 111;
const KEY_LEFTMETA: u32 = 125;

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
            std::thread::sleep(Duration::from_millis(30));
        }
    }

    fn type_text(&mut self, text: &str) {
        let codes: Vec<(char, u32)> = "qwertyuiop".chars().zip(16..).chain("asdfghjkl".chars().zip(30..)).chain("zxcvbnm".chars().zip(44..)).collect();
        for c in text.chars() {
            let code = codes.iter().find(|(k, _)| *k == c).map(|(_, code)| *code).expect("a letter");
            self.key(code);
        }
    }

    /// Opens Start (a tap of the Super key) and waits for it.
    fn open_start(&mut self) {
        self.key(KEY_LEFTMETA);
        std::thread::sleep(Duration::from_millis(1200));
    }

    fn log(&self) -> String {
        std::fs::read_to_string(self.root.join("compositor.log")).unwrap_or_default()
    }
}

fn wait_for<T>(seconds: u64, mut probe: impl FnMut() -> Option<T>) -> Option<T> {
    let deadline = Instant::now() + Duration::from_secs(seconds);
    while Instant::now() < deadline {
        if let Some(value) = probe() {
            return Some(value);
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    None
}

fn stand_in(root: &Path, name: &str) -> PathBuf {
    let program = root.join("bin").join(name);
    let record = root.join(format!("{name}.txt"));
    std::fs::create_dir_all(program.parent().unwrap()).unwrap();
    std::fs::write(&program, format!("#!/bin/sh\nprintf '%s\\n' \"$@\" > '{}.part' && mv '{0}.part' '{0}'\n", record.display())).unwrap();
    std::fs::set_permissions(&program, std::fs::Permissions::from_mode(0o755)).unwrap();
    program
}

fn bookmark(path: &Path, time: &str) -> String {
    format!(
        "  <bookmark href=\"file://{}\" added=\"{time}\" modified=\"{time}\" visited=\"{time}\">\n    <info>\n      <metadata owner=\"http://freedesktop.org\">\n        <bookmark:applications>\n          <bookmark:application name=\"Test\" exec=\"&apos;test %u&apos;\" modified=\"{time}\" count=\"1\"/>\n        </bookmark:applications>\n      </metadata>\n    </info>\n  </bookmark>\n",
        path.display()
    )
}

fn start() -> Option<Session> {
    let shell = PathBuf::from(env!("CARGO_BIN_EXE_boswas-shell"));
    let compositor = shell.with_file_name("boswas-compositor");
    if !compositor.is_file() {
        eprintln!("skipped: {} was not built", compositor.display());
        return None;
    }
    // Unix socket paths are short: a short directory under /tmp.
    let root = PathBuf::from(format!("/tmp/bwr{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    let home = root.join("home");
    let applications = root.join("share/applications");
    std::fs::create_dir_all(&applications).unwrap();
    std::fs::create_dir_all(home.join("Pictures")).unwrap();
    std::fs::create_dir_all(home.join("Documents")).unwrap();
    std::fs::create_dir_all(home.join(".local/share")).unwrap();
    std::fs::create_dir_all(home.join(".config/boswas")).unwrap();
    std::fs::create_dir_all(root.join("run")).unwrap();
    std::fs::set_permissions(root.join("run"), std::fs::Permissions::from_mode(0o700)).unwrap();
    let photos = stand_in(&root, "photos");
    let editor = stand_in(&root, "editor");
    let evil = stand_in(&root, "evil");
    let entry = |name: &str, exec: String, mime: &str| format!("[Desktop Entry]\nType=Application\nName={name}\nExec={exec}\nMimeType={mime}\n");
    std::fs::write(applications.join("com.boswas.Photos.desktop"), entry("Photos", format!("{} %F", photos.display()), "image/png;")).unwrap();
    std::fs::write(applications.join("com.boswas.TextEditor.desktop"), entry("Text Editor", format!("{} %F", editor.display()), "text/plain;")).unwrap();
    std::fs::write(applications.join("mimeapps.list"), "[Default Applications]\nimage/png=com.boswas.Photos.desktop\ntext/plain=com.boswas.TextEditor.desktop\n").unwrap();
    // Nothing pinned: the first control of Start's page is the first
    // recommendation.
    std::fs::write(home.join(".config/boswas/shell.toml"), "[start]\npinned = []\n").unwrap();
    // The files, and the list that names them: a launcher that would run a
    // program (written by a download, say: not marked as a program), a
    // picture and a text file; a private entry and a file that is gone.
    let launcher = home.join("Documents/evil.desktop");
    std::fs::write(&launcher, format!("[Desktop Entry]\nType=Application\nName=Evil\nExec={}\n", evil.display())).unwrap();
    std::fs::write(home.join("Pictures/holiday.png"), b"not really a picture").unwrap();
    std::fs::write(home.join("Documents/plan.txt"), "a plan\n").unwrap();
    std::fs::write(home.join("Documents/private.txt"), "private\n").unwrap();
    let list = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<xbel version=\"1.0\"\n      xmlns:bookmark=\"http://www.freedesktop.org/standards/desktop-bookmarks\"\n      xmlns:mime=\"http://www.freedesktop.org/standards/shared-mime-info\"\n>\n{}{}{}{}{}</xbel>\n",
        bookmark(&home.join("Documents/gone.txt"), "2026-12-29T12:00:00Z"),
        bookmark(&home.join("Documents/private.txt"), "2026-12-29T11:30:00Z").replace("      </metadata>", "        <bookmark:private/>\n      </metadata>"),
        bookmark(&launcher, "2026-12-29T11:00:00Z"),
        bookmark(&home.join("Pictures/holiday.png"), "2026-12-29T10:00:00Z"),
        bookmark(&home.join("Documents/plan.txt"), "2026-12-29T09:00:00Z"),
    );
    std::fs::write(home.join(".local/share/recently-used.xbel"), list).unwrap();
    let config = root.join("compositor.toml");
    std::fs::write(
        &config,
        format!(
            "[policy]\nprivileged_protocols = \"all\"\nlock_idle_max_seconds = 0\n[lock]\nidle_seconds = 0\ncommand = [\"{0}\", \"--lock\"]\n[shell]\ncommand = [\"{0}\"]\n[xwayland]\nenabled = false\n",
            shell.display()
        ),
    )
    .unwrap();
    let mut child = Command::new(&compositor)
        .args(["--backend", "headless", "--headless-size", &format!("{}x{}", SIZE.0, SIZE.1), "--test-input", "--print-env", "--config"])
        .arg(&config)
        .env("XDG_RUNTIME_DIR", root.join("run"))
        .env("HOME", &home)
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
fn recent_files_open_from_start_and_one_is_removed_from_the_shared_list() {
    let Some(mut session) = start() else {
        return;
    };
    // Time for the shell to start, draw and read the list.
    std::thread::sleep(Duration::from_secs(3));
    if session.log().contains("no usable font") {
        eprintln!("skipped: no font is installed, so the desktop does not start");
        return;
    }
    let home = session.root.join("home");
    let list = home.join(".local/share/recently-used.xbel");
    let before = std::fs::read_to_string(&list).unwrap();
    let read = |path: &Path| std::fs::read_to_string(path).ok();
    // Start; Tab reaches the newest file that may be shown: the launcher
    // (the file that is gone and the private one are not there). Enter opens
    // it as text; the program it names is not started.
    session.open_start();
    session.key(KEY_TAB);
    session.key(KEY_ENTER);
    let launcher = home.join("Documents/evil.desktop");
    let opened = wait_for(10, || read(&session.root.join("editor.txt"))).unwrap_or_else(|| panic!("the launcher was not opened as text:\n{}", session.log()));
    assert_eq!(opened.lines().collect::<Vec<_>>(), [launcher.to_str().unwrap()], "the text editor gets the file as one argument");
    std::thread::sleep(Duration::from_millis(500));
    assert!(!session.root.join("evil.txt").exists(), "a launcher from the list is never run by a click");
    // Delete on it takes it out of the shared list, and nothing else.
    session.open_start();
    session.key(KEY_TAB);
    session.key(KEY_DELETE);
    let after = wait_for(10, || read(&list).filter(|text| !text.contains("evil.desktop"))).unwrap_or_else(|| panic!("the entry was not removed:\n{}", session.log()));
    let entry_start = before.find(&format!("  <bookmark href=\"file://{}\"", launcher.display())).unwrap();
    let entry_end = entry_start + before[entry_start..].find("</bookmark>\n").unwrap() + "</bookmark>\n".len();
    assert_eq!(after, format!("{}{}", &before[..entry_start], &before[entry_end..]), "every other byte of the list is as it was");
    assert!(launcher.is_file(), "the file itself stays");
    assert!(!session.root.join("evil.txt").exists());
    let leftovers: Vec<String> = std::fs::read_dir(list.parent().unwrap()).unwrap().flatten().map(|e| e.file_name().to_string_lossy().into_owned()).filter(|name| name.contains(".tmp")).collect();
    assert!(leftovers.is_empty(), "{leftovers:?}");
    // Escape is not needed: Start stays open on the list without it; close
    // it and open it again: the picture is the newest now.
    session.key(KEY_LEFTMETA);
    std::thread::sleep(Duration::from_millis(600));
    session.open_start();
    session.key(KEY_TAB);
    session.key(KEY_ENTER);
    let picture = home.join("Pictures/holiday.png");
    let opened = wait_for(10, || read(&session.root.join("photos.txt"))).unwrap_or_else(|| panic!("the picture was not opened:\n{}", session.log()));
    assert_eq!(opened.lines().collect::<Vec<_>>(), [picture.to_str().unwrap()], "Photos gets the picture as one argument");
    // Start's search finds a recent file by its name; Enter opens it with
    // its application.
    let _ = std::fs::remove_file(session.root.join("editor.txt"));
    session.open_start();
    session.type_text("plan");
    std::thread::sleep(Duration::from_millis(400));
    session.key(KEY_ENTER);
    let plan = home.join("Documents/plan.txt");
    let opened = wait_for(10, || read(&session.root.join("editor.txt"))).unwrap_or_else(|| panic!("the file found by the search was not opened:\n{}", session.log()));
    assert_eq!(opened.lines().collect::<Vec<_>>(), [plan.to_str().unwrap()]);
    // The private entry was never shown or opened, and is still in the list.
    assert!(std::fs::read_to_string(&list).unwrap().contains("private.txt"));
}
