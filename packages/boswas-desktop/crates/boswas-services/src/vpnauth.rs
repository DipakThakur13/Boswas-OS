//! Signing in to an OpenConnect VPN (AnyConnect, GlobalProtect, Pulse,
//! Fortinet, ...) for NetworkManager.
//!
//! NetworkManager's OpenConnect plugin does not sign in itself: it needs a
//! session cookie, the gateway's address and the fingerprint of its
//! certificate, which GNOME's auth dialog would get. Boswas runs
//! `openconnect --authenticate` instead, with the user name and the
//! password (and a second code) the person typed into the shell's prompt:
//! the password goes to its standard input, never on the command line, and
//! the server's certificate is checked against the system's authorities
//! (openconnect's default; nothing tells it to accept another). It runs
//! with `--non-inter`: a certificate that fails the check ends the sign-in
//! instead of asking "accept?" on standard input, where the next line is
//! the second code the person typed (a code of "yes" would have accepted
//! it). With `--passwd-on-stdin` openconnect still reads the form's other
//! answers (the second code) from standard input. What it prints is read
//! by a strict parser.

use std::{
    io::{Read, Write},
    path::Path,
    process::{Command as Process, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    },
    time::{Duration, Instant},
};

use zeroize::Zeroizing;

use crate::{runtime::Reaped, var::clean, Secret};

/// The protocols openconnect speaks, as NetworkManager's plugin names them.
pub const PROTOCOLS: [&str; 7] = ["anyconnect", "nc", "gp", "pulse", "f5", "fortinet", "array"];
/// How long a sign-in may take (a server that asks for more than was typed
/// stops at the end of its input long before this).
const SIGN_IN_TIMEOUT: Duration = Duration::from_secs(90);
const MAX_OUTPUT: u64 = 64 * 1024;

/// What the plugin needs, from the server.
#[derive(Clone, PartialEq, Eq)]
pub struct Session {
    pub cookie: Zeroizing<String>,
    /// The URL to connect to (after redirects).
    pub gateway: String,
    /// `pin-sha256:...` of the server's certificate.
    pub fingerprint: String,
    /// `host:address`, so that the connection goes to the same server.
    pub resolve: Option<String>,
}

impl std::fmt::Debug for Session {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Session").field("gateway", &self.gateway).field("fingerprint", &self.fingerprint).finish_non_exhaustive()
    }
}

/// What the profile says about the server.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Server {
    pub gateway: String,
    pub protocol: String,
    /// A CA file to trust besides the system's (`cacert`), an absolute path.
    pub ca_file: Option<String>,
    pub user_cert: Option<String>,
    pub user_key: Option<String>,
}

/// A gateway as openconnect takes it: a host name or address, perhaps a
/// port and a path; nothing that could be read as an option.
pub fn plausible_gateway(text: &str) -> bool {
    !text.is_empty()
        && text.len() <= 512
        && !text.starts_with('-')
        && text.chars().all(|c| c.is_ascii_alphanumeric() || "-._~:/?#[]@!$&()*+,;=%".contains(c))
}

fn plausible_file(text: &str) -> bool {
    text.starts_with('/') && text.len() <= 1024 && !text.chars().any(char::is_control) && !text.split('/').any(|part| part == "..")
}

/// The arguments for a sign-in. `None` when the profile names something
/// that cannot be passed safely.
pub fn arguments(server: &Server, user: &str) -> Option<Vec<String>> {
    if !plausible_gateway(&server.gateway) || !PROTOCOLS.contains(&server.protocol.as_str()) {
        return None;
    }
    if user.is_empty() || user.len() > 256 || user.chars().any(char::is_control) {
        return None;
    }
    let mut args = vec![
        "--authenticate".to_owned(),
        "--non-inter".to_owned(),
        "--passwd-on-stdin".to_owned(),
        format!("--protocol={}", server.protocol),
        format!("--user={user}"),
    ];
    for (option, file) in [("--cafile", &server.ca_file), ("--certificate", &server.user_cert), ("--sslkey", &server.user_key)] {
        if let Some(file) = file {
            if !plausible_file(file) {
                return None;
            }
            args.push(format!("{option}={file}"));
        }
    }
    args.push("--".to_owned());
    args.push(server.gateway.clone());
    Some(args)
}

/// Reads what `openconnect --authenticate` prints:
/// `COOKIE='...'`, `HOST='...'`, `CONNECT_URL='...'`, `FINGERPRINT='...'`,
/// `RESOLVE='...'` (or `RESOLVE=`).
pub fn parse_session(output: &str) -> Option<Session> {
    let mut cookie = None;
    let mut url = None;
    let mut host = None;
    let mut fingerprint = None;
    let mut resolve = None;
    for line in output.lines().take(32) {
        let Some((key, value)) = line.split_once('=') else { continue };
        let value = match value {
            "" => String::new(),
            quoted if quoted.len() >= 2 && quoted.starts_with('\'') && quoted.ends_with('\'') => quoted[1..quoted.len() - 1].to_owned(),
            _ => return None,
        };
        if value.len() > 8192 || value.contains('\'') || value.chars().any(char::is_control) {
            return None;
        }
        match key {
            "COOKIE" => cookie = Some(Zeroizing::new(value)),
            "CONNECT_URL" => url = Some(value),
            "HOST" => host = Some(value),
            "FINGERPRINT" => fingerprint = Some(value),
            "RESOLVE" => resolve = Some(value).filter(|value| !value.is_empty()),
            _ => {}
        }
    }
    let cookie = cookie.filter(|cookie| !cookie.is_empty())?;
    let gateway = url.filter(|url| !url.is_empty()).or(host).filter(|gateway| plausible_gateway(gateway))?;
    let fingerprint = fingerprint.filter(|fingerprint| !fingerprint.is_empty() && fingerprint.len() <= 256)?;
    Some(Session { cookie, gateway, fingerprint, resolve })
}

/// Runs a sign-in and waits for it (call it on a thread of its own).
/// `stop` ends it early. The error is for people.
pub fn sign_in(program: &Path, server: &Server, user: &str, password: &Secret, code: Option<&Secret>, stop: &Arc<AtomicBool>) -> Result<Session, String> {
    let args = arguments(server, user).ok_or("The VPN connection's settings cannot be used to sign in.")?;
    let child = Process::new(program)
        .args(&args)
        .env_clear()
        .env("LC_ALL", "C")
        .env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|_| "OpenConnect is not installed (package openconnect).".to_owned())?;
    let mut child = Reaped(child);
    // The password, then the second code for a server that asks for one.
    // Nothing after a line break of what was typed is sent.
    let line = |secret: &Secret| secret.expose().split(['\n', '\r', '\0']).next().unwrap_or("").to_owned();
    let mut input = Zeroizing::new(String::new());
    input.push_str(&line(password));
    input.push('\n');
    if let Some(code) = code.filter(|code| !code.expose().is_empty()) {
        input.push_str(&line(code));
        input.push('\n');
    }
    if let Some(mut stdin) = child.0.stdin.take() {
        let _ = stdin.write_all(input.as_bytes());
        // Closed here: a server that asks for more than was typed ends the
        // sign-in instead of waiting.
    }
    let readers = [child.0.stdout.take().map(|out| reader(out)), child.0.stderr.take().map(|err| reader(err))];
    let deadline = Instant::now() + SIGN_IN_TIMEOUT;
    let status = loop {
        match child.0.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) => {}
            Err(_) => break None,
        }
        if stop.load(Ordering::Relaxed) || Instant::now() >= deadline {
            break None;
        }
        std::thread::sleep(Duration::from_millis(25));
    };
    drop(child);
    let [out, err] = readers.map(|reader| reader.and_then(|handle| handle.join().ok()).unwrap_or_default());
    if stop.load(Ordering::Relaxed) {
        return Err("The sign-in was cancelled.".into());
    }
    match status {
        Some(status) if status.success() => parse_session(&out).ok_or_else(|| "The VPN server's answer could not be read.".to_owned()),
        Some(_) => Err(failure_text(&err)),
        None => Err("The VPN server did not answer in time.".into()),
    }
}

fn reader(stream: impl Read + Send + 'static) -> std::thread::JoinHandle<Zeroizing<String>> {
    std::thread::spawn(move || {
        let mut bytes = Zeroizing::new(Vec::new());
        let _ = stream.take(MAX_OUTPUT).read_to_end(&mut bytes);
        Zeroizing::new(String::from_utf8_lossy(&bytes).into_owned())
    })
}

/// What to tell the person when openconnect failed: its last meaningful
/// line (openconnect never prints a password), cleaned and cut.
pub fn failure_text(stderr: &str) -> String {
    let lines: Vec<&str> = stderr.lines().map(str::trim).filter(|line| !line.is_empty()).collect();
    let certificate = lines.iter().any(|line| line.to_ascii_lowercase().contains("certificate"));
    if certificate {
        return "The VPN server's certificate is not trusted by this device.".into();
    }
    let useful = lines
        .iter()
        .rev()
        .find(|line| !line.starts_with("POST ") && !line.starts_with("GET ") && !line.starts_with("Connected to ") && !line.starts_with("SSL negotiation"))
        .map(|line| clean(line, 200, false));
    match useful {
        Some(line) if line.contains("Failed to complete authentication") => "The VPN server did not accept the sign-in.".into(),
        Some(line) if !line.is_empty() => format!("The VPN server did not accept the sign-in: {line}"),
        _ => "The VPN server did not accept the sign-in.".into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn server() -> Server {
        Server { gateway: "vpn.example.com".into(), protocol: "anyconnect".into(), ca_file: None, user_cert: None, user_key: None }
    }

    #[test]
    fn arguments_never_carry_the_password_and_refuse_options_in_disguise() {
        let args = arguments(&server(), "asha").unwrap();
        // --non-inter: openconnect never asks "accept this certificate?" on
        // standard input, where the second code is.
        assert_eq!(args, ["--authenticate", "--non-inter", "--passwd-on-stdin", "--protocol=anyconnect", "--user=asha", "--", "vpn.example.com"]);
        let mut with_files = server();
        with_files.ca_file = Some("/etc/ssl/office.pem".into());
        assert!(arguments(&with_files, "asha").unwrap().contains(&"--cafile=/etc/ssl/office.pem".to_owned()));
        with_files.ca_file = Some("relative.pem".into());
        assert!(arguments(&with_files, "asha").is_none());
        with_files.ca_file = Some("/etc/../root/x".into());
        assert!(arguments(&with_files, "asha").is_none());
        let mut bad = server();
        bad.gateway = "--script=/tmp/x".into();
        assert!(arguments(&bad, "asha").is_none());
        bad.gateway = "vpn.example.com evil".into();
        assert!(arguments(&bad, "asha").is_none());
        let mut bad = server();
        bad.protocol = "ssh".into();
        assert!(arguments(&bad, "asha").is_none());
        assert!(arguments(&server(), "").is_none());
        assert!(arguments(&server(), "a\nb").is_none());
        assert!(plausible_gateway("https://vpn.example.com:8443/group"));
        assert!(plausible_gateway("[2001:db8::1]:443"));
    }

    #[test]
    fn the_session_is_read_strictly() {
        let output = "COOKIE='webvpn=abc123'\nHOST='198.51.100.7'\nCONNECT_URL='https://vpn.example.com/'\nFINGERPRINT='pin-sha256:AbCd='\nRESOLVE='vpn.example.com:198.51.100.7'\n";
        let session = parse_session(output).unwrap();
        assert_eq!(session.cookie.as_str(), "webvpn=abc123");
        assert_eq!(session.gateway, "https://vpn.example.com/");
        assert_eq!(session.fingerprint, "pin-sha256:AbCd=");
        assert_eq!(session.resolve.as_deref(), Some("vpn.example.com:198.51.100.7"));
        assert!(!format!("{session:?}").contains("abc123"), "the cookie does not show in logs");
        let without_resolve = output.replace("RESOLVE='vpn.example.com:198.51.100.7'", "RESOLVE=");
        assert_eq!(parse_session(&without_resolve).unwrap().resolve, None);
        // Missing parts, injected quotes, unquoted values.
        assert!(parse_session("HOST='x'\nFINGERPRINT='pin'\n").is_none());
        assert!(parse_session(&output.replace("FINGERPRINT='pin-sha256:AbCd='", "")).is_none());
        assert!(parse_session("COOKIE='a'b'\nCONNECT_URL='https://x/'\nFINGERPRINT='p'\n").is_none());
        assert!(parse_session("COOKIE=abc\nCONNECT_URL='https://x/'\nFINGERPRINT='p'\n").is_none());
        assert!(parse_session("COOKIE='a'\nCONNECT_URL='--evil'\nFINGERPRINT='p'\n").is_none());
    }

    #[test]
    fn failures_have_words() {
        assert!(failure_text("Server certificate verify failed: signer not found\n").contains("certificate"));
        assert_eq!(failure_text("POST https://x/\nFailed to complete authentication\n"), "The VPN server did not accept the sign-in.");
        assert!(failure_text("Login failed.\n").contains("Login failed."));
        assert_eq!(failure_text(""), "The VPN server did not accept the sign-in.");
        assert!(!failure_text("\u{1b}[31mbad\n").contains('\u{1b}'));
    }
}
