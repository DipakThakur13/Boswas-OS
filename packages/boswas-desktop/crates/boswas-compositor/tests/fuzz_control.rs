//! Fuzz-style test of the public control socket: the real compositor on its
//! headless backend receives a few hundred random and mutated request lines
//! from a small seeded generator (the same lines on every run).
//!
//! Every line must be answered with a JSON object, a privileged command must
//! never succeed on the public socket, and the compositor must stay up and
//! keep answering. A line the compositor refuses to read (too long, not
//! UTF-8) may close the connection; a new one must then work.

use std::{
    io::{BufRead, BufReader, Write},
    os::unix::net::UnixStream,
    path::PathBuf,
    process::{Child, Command, Stdio},
    time::Duration,
};

use serde_json::{json, Map, Value};

/// Allowed on a public connection (docs/security/baseline.md).
const PUBLIC: &[&str] = &["version", "lock", "reload-config", "outputs", "capture"];
const COMMANDS: &[&str] = &[
    "version", "lock", "reload-config", "outputs", "capture", "windows", "subscribe", "workspaces", "quit",
    "screenshot", "thumbnail", "activate", "close", "tile", "overview", "show-desktop", "night-light", "next-layout",
    "new-workspace", "close-workspace", "move-to-workspace", "pointer", "key", "button", "paste", "unlock",
    "set-output", "", "VERSION", "version\u{0}",
];

struct Rng(u64);

impl Rng {
    fn new(seed: u64) -> Self {
        Self(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1)
    }

    fn next(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        self.0 = x;
        x.wrapping_mul(0x2545_F491_4F6C_DD1D)
    }

    fn below(&mut self, n: usize) -> usize {
        (self.next() % n.max(1) as u64) as usize
    }

    fn pick<'a, T>(&mut self, items: &'a [T]) -> &'a T {
        &items[self.below(items.len())]
    }

    fn value(&mut self, depth: usize) -> Value {
        match self.below(if depth > 3 { 4 } else { 6 }) {
            0 => Value::Null,
            1 => json!(self.next() as i64),
            2 => json!(*self.pick(&["/tmp/x.png", "HEADLESS-1", "../../etc/passwd", "\u{202e}", "", "a\tb"])),
            3 => json!(self.below(2) == 0),
            4 => Value::Array((0..self.below(4)).map(|_| self.value(depth + 1)).collect()),
            _ => {
                let mut map = Map::new();
                for _ in 0..self.below(4) {
                    let key = *self.pick(&["cmd", "id", "path", "window", "x", "y", "key", "workspace", "name", "z"]);
                    map.insert(key.into(), self.value(depth + 1));
                }
                Value::Object(map)
            }
        }
    }

    /// One request line, without its newline.
    fn line(&mut self) -> Vec<u8> {
        match self.below(8) {
            0 => {
                // Random bytes (newlines removed: one line, one request).
                (0..self.below(200)).map(|_| self.next() as u8).map(|b| if b == b'\n' { b' ' } else { b }).collect()
            }
            1 => self.value(0).to_string().into_bytes(),
            2 => "[".repeat(self.below(400)).into_bytes(),
            3 => format!("{{\"cmd\":\"version\",\"id\":\"{}\"}}", "x".repeat(self.below(8000))).into_bytes(),
            _ => {
                let mut request = Map::new();
                request.insert("cmd".into(), json!(*self.pick(COMMANDS)));
                request.insert("id".into(), self.value(2));
                for _ in 0..self.below(4) {
                    let key = *self.pick(&["path", "window", "x", "y", "key", "workspace", "name", "trusted"]);
                    request.insert(key.into(), self.value(1));
                }
                Value::Object(request).to_string().into_bytes()
            }
        }
    }
}

struct Compositor {
    child: Child,
    _runtime: tempfile::TempDir,
    control: PathBuf,
}

impl Drop for Compositor {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn start() -> Compositor {
    let runtime = tempfile::Builder::new().prefix("bwf").tempdir_in("/tmp").unwrap();
    let config = runtime.path().join("compositor.toml");
    // No shell and no lock screen: nothing but the compositor runs.
    std::fs::write(&config, "[shell]\ncommand = []\n[lock]\nidle_seconds = 0\ncommand = []\n[policy]\nlock_idle_max_seconds = 0\n")
        .unwrap();
    let mut child = Command::new(env!("CARGO_BIN_EXE_boswas-compositor"))
        .args(["--backend", "headless", "--headless-size", "640x480", "--print-env", "--config"])
        .arg(&config)
        .env("XDG_RUNTIME_DIR", runtime.path())
        .env("XDG_CONFIG_HOME", runtime.path().join("config"))
        .env_remove("WAYLAND_DISPLAY")
        .env_remove("WAYLAND_SOCKET")
        .env_remove("BOSWAS_LOG")
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("the compositor starts");
    let mut stdout = BufReader::new(child.stdout.take().unwrap());
    let mut control = PathBuf::new();
    for _ in 0..2 {
        let mut line = String::new();
        stdout.read_line(&mut line).expect("the compositor prints its environment");
        if let Some(value) = line.trim_end().strip_prefix("BOSWAS_COMPOSITOR_SOCKET=") {
            control = PathBuf::from(value);
        }
    }
    assert!(!control.as_os_str().is_empty(), "the control socket is announced");
    Compositor { child, _runtime: runtime, control }
}

fn connect(path: &PathBuf) -> BufReader<UnixStream> {
    let stream = UnixStream::connect(path).expect("the control socket");
    stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
    BufReader::new(stream)
}

#[test]
fn the_public_control_socket_survives_random_requests() {
    let mut compositor = start();
    let mut connection = connect(&compositor.control);
    let (mut answered, mut reconnected) = (0, 0);
    for seed in 0..400u64 {
        let mut rng = Rng::new(seed);
        let mut line = rng.line();
        line.push(b'\n');
        let sent = connection.get_mut().write_all(&line).is_ok();
        let mut reply = String::new();
        let read = if sent { connection.read_line(&mut reply).unwrap_or(0) } else { 0 };
        if read == 0 {
            // The compositor dropped this connection (a line it would not read): a new one must work.
            assert!(compositor.child.try_wait().unwrap().is_none(), "the compositor is still running (seed {seed})");
            connection = connect(&compositor.control);
            reconnected += 1;
            continue;
        }
        let reply: Value = serde_json::from_str(&reply).unwrap_or_else(|_| panic!("seed {seed}: not JSON: {reply:?}"));
        let ok = reply.get("ok").and_then(Value::as_bool).unwrap_or_else(|| panic!("seed {seed}: no \"ok\": {reply}"));
        answered += 1;
        if ok {
            let request: Value = serde_json::from_slice(&line).unwrap_or(Value::Null);
            let cmd = request.get("cmd").and_then(Value::as_str).unwrap_or("");
            assert!(PUBLIC.contains(&cmd), "seed {seed}: \"{cmd}\" succeeded on the public socket: {reply}");
        }
    }
    assert!(answered > 300, "most lines are answered ({answered} answered, {reconnected} reconnects)");
    assert!(compositor.child.try_wait().unwrap().is_none(), "the compositor is still running");
    let mut fresh = connect(&compositor.control);
    fresh.get_mut().write_all(b"{\"cmd\":\"version\",\"id\":1}\n").unwrap();
    let mut reply = String::new();
    fresh.read_line(&mut reply).unwrap();
    let reply: Value = serde_json::from_str(&reply).unwrap();
    assert_eq!((reply["ok"].as_bool(), reply["data"]["trusted"].as_bool()), (Some(true), Some(false)));
}
