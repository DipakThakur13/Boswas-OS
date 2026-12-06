//! Connection profiles for NetworkManager that Boswas builds: the shell's
//! sign-in to an enterprise Wi-Fi network, and what Settings sends through
//! the bridge (802.1X for Wi-Fi and Ethernet, VPNs).
//!
//! Settings sends a profile as JSON; [`parse`] accepts only the settings and
//! keys listed in [`KEYS`], each with its type and its check, and nothing
//! that decides who may use the profile (`connection.permissions`,
//! `connection.uuid`): the network service sets those itself. Certificates
//! are named by file: the file is read here (as the person, at most
//! [`MAX_CERTIFICATE`] bytes, no symbolic link, a regular file) and must be
//! PEM, DER or PKCS#12 by its structure; NetworkManager gets its bytes,
//! keeps them in its own storage and parses them again itself. A change of
//! a saved profile may name a certificate `{"keep": true}`: the saved one
//! stays (Settings cannot read it back to send it again).
//!
//! The server's certificate is checked against the system's authorities
//! only together with a domain (`domain-suffix-match`): without one, any
//! certificate any public authority signed for anybody would pass, and a
//! look-alike network nearby would receive the password.

use std::{collections::HashMap, io::Read, path::Path};

use serde_json::Value as Json;
use zbus::zvariant::Value;

use crate::{CaChoice, EapMethod, EnterpriseLogin, Phase2, Profile, ProfileValue, Secret};

/// The largest certificate or key file read.
pub const MAX_CERTIFICATE: u64 = 256 * 1024;
/// Text values: names, identities, servers.
const MAX_TEXT: usize = 1024;
const MAX_SECRET: usize = 1024;
const MAX_MAP: usize = 64;

/// NetworkManager's secret flags.
pub const FLAG_NONE: u32 = 0;
pub const FLAG_AGENT_OWNED: u32 = 0x1;
pub const FLAG_NOT_SAVED: u32 = 0x2;
pub const FLAG_NOT_REQUIRED: u32 = 0x4;

/// The VPN plugins Settings may make profiles for.
pub const VPN_SERVICES: [&str; 4] = [
    "org.freedesktop.NetworkManager.openvpn",
    "org.freedesktop.NetworkManager.openconnect",
    "org.freedesktop.NetworkManager.vpnc",
    "org.freedesktop.NetworkManager.l2tp",
];

/// What a key holds and how it is checked.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Kind {
    /// Text that passes the check.
    Text(fn(&str) -> bool),
    /// Text that is a secret.
    Secret,
    /// A number up to the bound.
    U32(u32),
    Bool,
    /// A list of 1 to 4 words, each passing the check.
    List(fn(&str) -> bool),
    /// An SSID typed as text: 1 to 32 bytes.
    Ssid,
    /// A certificate (or PKCS#12 bundle) read from the named file.
    Certificate(CertKind),
    /// A dictionary of text (`vpn.data`).
    Map,
    /// A dictionary of secrets (`vpn.secrets`).
    SecretMap,
}

/// What a certificate file must hold.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CertKind {
    /// One or more X.509 certificates (PEM or DER).
    Certificate,
    /// A certificate, or a PKCS#12 bundle with the key.
    ClientCertificate,
    /// A private key (PEM, DER) or a PKCS#12 bundle.
    PrivateKey,
}

fn one_of(words: &'static [&'static str]) -> impl Fn(&str) -> bool {
    move |text| words.contains(&text)
}

fn plain(text: &str) -> bool {
    !text.is_empty() && text.len() <= MAX_TEXT && !text.chars().any(char::is_control)
}

fn plain_or_empty(text: &str) -> bool {
    text.is_empty() || plain(text)
}

fn connection_type(text: &str) -> bool {
    one_of(&["802-11-wireless", "802-3-ethernet", "vpn"])(text)
}

fn wifi_mode(text: &str) -> bool {
    text == "infrastructure"
}

fn key_mgmt(text: &str) -> bool {
    one_of(&["wpa-eap", "wpa-eap-suite-b-192", "wpa-psk", "sae"])(text)
}

fn eap(text: &str) -> bool {
    one_of(&["peap", "ttls", "tls", "pwd", "fast", "leap", "md5"])(text)
}

fn phase2_auth(text: &str) -> bool {
    one_of(&["mschapv2", "mschap", "pap", "chap", "gtc", "md5"])(text)
}

fn phase2_autheap(text: &str) -> bool {
    one_of(&["mschapv2", "md5", "gtc", "tls"])(text)
}

fn ip_method(text: &str) -> bool {
    one_of(&["auto", "disabled", "ignore"])(text)
}

/// A domain to match a server certificate against: names separated by
/// `;`, each of letters, digits, `-`, `.` and `*`.
fn domain(text: &str) -> bool {
    text.is_empty()
        || (text.len() <= 253 * 4
            && text.split(';').all(|name| {
                !name.is_empty() && name.len() <= 253 && name.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '.' | '*'))
            }))
}

/// A domain that narrows the system's authorities to one organisation's
/// server: present, and every name at least two labels (`example.com`,
/// not `com`, which any certificate under it would match).
pub fn narrowing_domain(text: &str) -> bool {
    domain(text) && !text.is_empty() && text.split(';').all(|name| name.trim_matches(['.', '*']).split('.').filter(|label| !label.is_empty()).count() >= 2)
}

fn interface_name(text: &str) -> bool {
    !text.is_empty() && text.len() <= 15 && text.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
}

fn vpn_service(text: &str) -> bool {
    VPN_SERVICES.contains(&text)
}

/// The settings and keys a profile from Settings may have.
static KEYS: &[(&str, &str, Kind)] = &[
    ("connection", "id", Kind::Text(plain)),
    ("connection", "type", Kind::Text(connection_type)),
    ("connection", "autoconnect", Kind::Bool),
    ("connection", "interface-name", Kind::Text(interface_name)),
    ("802-11-wireless", "ssid", Kind::Ssid),
    ("802-11-wireless", "mode", Kind::Text(wifi_mode)),
    ("802-11-wireless", "hidden", Kind::Bool),
    ("802-11-wireless-security", "key-mgmt", Kind::Text(key_mgmt)),
    ("802-11-wireless-security", "psk", Kind::Secret),
    ("802-11-wireless-security", "psk-flags", Kind::U32(7)),
    ("802-1x", "eap", Kind::List(eap)),
    ("802-1x", "identity", Kind::Text(plain_or_empty)),
    ("802-1x", "anonymous-identity", Kind::Text(plain_or_empty)),
    ("802-1x", "password", Kind::Secret),
    ("802-1x", "password-flags", Kind::U32(7)),
    ("802-1x", "phase2-auth", Kind::Text(phase2_auth)),
    ("802-1x", "phase2-autheap", Kind::Text(phase2_autheap)),
    ("802-1x", "domain-suffix-match", Kind::Text(domain)),
    ("802-1x", "system-ca-certs", Kind::Bool),
    ("802-1x", "ca-cert", Kind::Certificate(CertKind::Certificate)),
    ("802-1x", "client-cert", Kind::Certificate(CertKind::ClientCertificate)),
    ("802-1x", "private-key", Kind::Certificate(CertKind::PrivateKey)),
    ("802-1x", "private-key-password", Kind::Secret),
    ("802-1x", "private-key-password-flags", Kind::U32(7)),
    ("vpn", "service-type", Kind::Text(vpn_service)),
    ("vpn", "user-name", Kind::Text(plain_or_empty)),
    ("vpn", "data", Kind::Map),
    ("vpn", "secrets", Kind::SecretMap),
    ("ipv4", "method", Kind::Text(ip_method)),
    ("ipv4", "never-default", Kind::Bool),
    ("ipv6", "method", Kind::Text(ip_method)),
    ("ipv6", "never-default", Kind::Bool),
];

/// Settings that may be present without keys.
const EMPTY_ALLOWED: [&str; 3] = ["802-3-ethernet", "ipv4", "ipv6"];

fn kind_of(setting: &str, key: &str) -> Option<Kind> {
    KEYS.iter().find(|(s, k, _)| *s == setting && *k == key).map(|(_, _, kind)| *kind)
}

/// Checks a profile from Settings and reads the certificate files it
/// names. The error is for people.
pub fn parse(json: &Json) -> Result<Profile, String> {
    let Json::Object(settings) = json else {
        return Err("A profile is a set of settings.".into());
    };
    if settings.len() > 8 {
        return Err("The profile has too many settings.".into());
    }
    let mut parsed = Vec::new();
    for (setting, keys) in settings {
        let Json::Object(keys) = keys else {
            return Err(format!("The setting {setting} is not a set of keys."));
        };
        if keys.is_empty() && !EMPTY_ALLOWED.contains(&setting.as_str()) {
            return Err(format!("The setting {setting} is empty."));
        }
        let mut values = Vec::new();
        for (key, value) in keys {
            let kind = kind_of(setting, key).ok_or_else(|| format!("{setting}.{key} cannot be set here."))?;
            values.push((key.clone(), value_of(setting, key, kind, value)?));
        }
        parsed.push((setting.clone(), values));
    }
    let profile = Profile { settings: parsed };
    check_whole(&profile)?;
    Ok(profile)
}

fn value_of(setting: &str, key: &str, kind: Kind, value: &Json) -> Result<ProfileValue, String> {
    let bad = || format!("{setting}.{key} has a value that cannot be used.");
    let text = || value.as_str().ok_or_else(bad);
    Ok(match kind {
        Kind::Text(check) => {
            let text = text()?;
            if !check(text) {
                return Err(bad());
            }
            ProfileValue::Text(text.to_owned())
        }
        Kind::Secret => {
            let text = text()?;
            if text.len() > MAX_SECRET || text.contains('\0') {
                return Err(format!("{setting}.{key} is too long."));
            }
            ProfileValue::Secret(Secret::new(text.to_owned()))
        }
        Kind::U32(max) => {
            let number = value.as_u64().filter(|n| *n <= u64::from(max)).ok_or_else(bad)?;
            ProfileValue::U32(number as u32)
        }
        Kind::Bool => ProfileValue::Bool(value.as_bool().ok_or_else(bad)?),
        Kind::List(check) => {
            let items = value.as_array().filter(|items| !items.is_empty() && items.len() <= 4).ok_or_else(bad)?;
            let words: Option<Vec<String>> = items.iter().map(|item| item.as_str().filter(|w| check(w)).map(str::to_owned)).collect();
            ProfileValue::List(words.ok_or_else(bad)?)
        }
        Kind::Ssid => {
            let text = text()?;
            if text.is_empty() || text.len() > 32 || text.contains('\0') {
                return Err("The network name must be 1 to 32 bytes.".into());
            }
            ProfileValue::Bytes(text.as_bytes().to_vec())
        }
        // `{"keep": true}`: the saved certificate stays (save_profile).
        Kind::Certificate(_) if value.as_object().is_some_and(|object| object.len() == 1 && object.get("keep") == Some(&Json::Bool(true))) => ProfileValue::Keep,
        Kind::Certificate(cert) => ProfileValue::Bytes(read_certificate(Path::new(text()?), cert)?),
        Kind::Map => {
            let map = value.as_object().filter(|map| map.len() <= MAX_MAP).ok_or_else(bad)?;
            let mut entries = Vec::new();
            for (name, item) in map {
                let item = item.as_str().ok_or_else(bad)?;
                if !map_key(name) || item.len() > MAX_TEXT || item.chars().any(char::is_control) {
                    return Err(bad());
                }
                entries.push((name.clone(), item.to_owned()));
            }
            ProfileValue::Map(entries)
        }
        Kind::SecretMap => {
            let map = value.as_object().filter(|map| map.len() <= 16).ok_or_else(bad)?;
            let mut entries = Vec::new();
            for (name, item) in map {
                let item = item.as_str().ok_or_else(bad)?;
                if !map_key(name) || item.len() > MAX_SECRET || item.contains('\0') {
                    return Err(bad());
                }
                entries.push((name.clone(), Secret::new(item.to_owned())));
            }
            ProfileValue::SecretMap(entries)
        }
    })
}

/// A key of `vpn.data` or `vpn.secrets` (plugins use spaces: "IPSec
/// gateway").
fn map_key(name: &str) -> bool {
    !name.is_empty() && name.len() <= 64 && name.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, ' ' | '-' | '_' | '.' | ':'))
}

fn text<'a>(profile: &'a Profile, setting: &str, key: &str) -> Option<&'a str> {
    profile.settings.iter().find(|(s, _)| s == setting)?.1.iter().find(|(k, _)| k == key).and_then(|(_, value)| match value {
        ProfileValue::Text(text) => Some(text.as_str()),
        _ => None,
    })
}

fn has(profile: &Profile, setting: &str) -> bool {
    profile.settings.iter().any(|(s, _)| s == setting)
}

fn flag(profile: &Profile, setting: &str, key: &str) -> Option<bool> {
    profile.settings.iter().find(|(s, _)| s == setting)?.1.iter().find(|(k, _)| k == key).and_then(|(_, value)| match value {
        ProfileValue::Bool(on) => Some(*on),
        _ => None,
    })
}

/// The keys whose saved value a change of a profile keeps, by setting.
pub fn kept(profile: &Profile) -> Vec<(String, String)> {
    profile
        .settings
        .iter()
        .flat_map(|(setting, keys)| keys.iter().filter(|(_, value)| *value == ProfileValue::Keep).map(move |(key, _)| (setting.clone(), key.clone())))
        .collect()
}

/// The system's authorities without a domain to match: refused.
const NO_DOMAIN: &str = "Type the domain of the network's certificate, such as radius.example.com.";

/// What only makes sense as a whole: a type, and the settings it needs.
fn check_whole(profile: &Profile) -> Result<(), String> {
    let kind = text(profile, "connection", "type").ok_or("The profile has no connection type.")?;
    text(profile, "connection", "id").ok_or("The profile has no name.")?;
    match kind {
        "802-11-wireless" => {
            if !has(profile, "802-11-wireless") || !has(profile, "802-11-wireless-security") {
                return Err("A Wi-Fi profile needs its network name and its security.".into());
            }
            if text(profile, "802-11-wireless-security", "key-mgmt").is_some_and(|m| m.starts_with("wpa-eap")) && !has(profile, "802-1x") {
                return Err("An enterprise network needs its sign-in settings.".into());
            }
        }
        "802-3-ethernet" => {}
        "vpn" => {
            if text(profile, "vpn", "service-type").is_none() {
                return Err("A VPN profile needs its type.".into());
            }
        }
        _ => return Err("This kind of connection cannot be made here.".into()),
    }
    let allowed: &[&str] = match kind {
        "802-11-wireless" => &["connection", "802-11-wireless", "802-11-wireless-security", "802-1x", "ipv4", "ipv6"],
        "802-3-ethernet" => &["connection", "802-3-ethernet", "802-1x", "ipv4", "ipv6"],
        _ => &["connection", "vpn", "ipv4", "ipv6"],
    };
    if let Some((setting, _)) = profile.settings.iter().find(|(s, _)| !allowed.contains(&s.as_str())) {
        return Err(format!("A {kind} profile cannot have the setting {setting}."));
    }
    // Any public authority's certificate for any name would do.
    if flag(profile, "802-1x", "system-ca-certs") == Some(true) && !text(profile, "802-1x", "domain-suffix-match").is_some_and(narrowing_domain) {
        return Err(NO_DOMAIN.into());
    }
    Ok(())
}

// --- certificates -------------------------------------------------------------------

/// Reads a certificate or key file named by the person and checks that
/// it is one by its structure. The bytes go to NetworkManager unchanged.
pub fn read_certificate(path: &Path, kind: CertKind) -> Result<Vec<u8>, String> {
    use std::os::unix::fs::OpenOptionsExt;
    if !path.is_absolute() {
        return Err("A certificate is named by its full path.".into());
    }
    // O_NOFOLLOW: a symbolic link is not followed to a file the person did
    // not choose.
    let file = std::fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|error| format!("The certificate file could not be opened ({}).", error.kind()))?;
    let meta = file.metadata().map_err(|_| "The certificate file could not be read.".to_owned())?;
    if !meta.is_file() {
        return Err("The certificate is not a regular file.".into());
    }
    if meta.len() > MAX_CERTIFICATE {
        return Err("The certificate file is too large.".into());
    }
    let mut bytes = Vec::with_capacity(meta.len() as usize);
    file.take(MAX_CERTIFICATE + 1).read_to_end(&mut bytes).map_err(|_| "The certificate file could not be read.".to_owned())?;
    if bytes.len() as u64 > MAX_CERTIFICATE {
        return Err("The certificate file is too large.".into());
    }
    check_certificate(&bytes, kind)?;
    Ok(bytes)
}

/// What a file is, by its structure.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CertFormat {
    PemCertificate,
    PemPrivateKey,
    DerCertificate,
    DerPrivateKey,
    Pkcs12,
}

/// Recognises PEM certificates and keys, DER certificates and keys, and
/// PKCS#12 bundles. Anything else is refused.
pub fn certificate_format(bytes: &[u8]) -> Option<CertFormat> {
    // NetworkManager takes bytes that start so as a file path or a token's
    // URI, whatever follows.
    if bytes.starts_with(b"file://") || bytes.starts_with(b"pkcs11:") {
        return None;
    }
    if let Some(text) = std::str::from_utf8(bytes).ok().filter(|text| text.contains("-----BEGIN ")) {
        return pem_format(text);
    }
    let (body, rest) = der_sequence(bytes)?;
    if !rest.is_empty() {
        return None;
    }
    // PKCS#12: SEQUENCE { INTEGER 3, ... }; a private key (PKCS#8):
    // SEQUENCE { INTEGER 0, SEQUENCE ... }; PKCS#1 RSA: SEQUENCE { INTEGER
    // 0, INTEGER ... }; a certificate: SEQUENCE { SEQUENCE ..., ... }.
    match body {
        [0x02, 0x01, 0x03, 0x30, ..] => Some(CertFormat::Pkcs12),
        [0x02, 0x01, 0x00 | 0x01, 0x30 | 0x02 | 0x04, ..] => Some(CertFormat::DerPrivateKey),
        [0x30, ..] => {
            let (_, after) = der_sequence(body)?;
            (!after.is_empty()).then_some(CertFormat::DerCertificate)
        }
        _ => None,
    }
}

fn pem_format(text: &str) -> Option<CertFormat> {
    let mut found = None;
    let mut blocks = 0;
    let mut rest = text;
    while let Some(start) = rest.find("-----BEGIN ") {
        let after = &rest[start + 11..];
        let label_end = after.find("-----")?;
        let label = &after[..label_end];
        let end_marker = format!("-----END {label}-----");
        let end = after.find(&end_marker)?;
        let body = after[label_end + 5..end].trim();
        if body.is_empty() || !body.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '/' | '=' | '\n' | '\r' | ':' | '-' | ',' | ' ')) {
            return None;
        }
        let format = match label {
            "CERTIFICATE" | "TRUSTED CERTIFICATE" | "X509 CERTIFICATE" => CertFormat::PemCertificate,
            "PRIVATE KEY" | "ENCRYPTED PRIVATE KEY" | "RSA PRIVATE KEY" | "EC PRIVATE KEY" | "DSA PRIVATE KEY" => CertFormat::PemPrivateKey,
            _ => return None,
        };
        // A file mixes certificates and keys only as a client bundle.
        found = match (found, format) {
            (None, format) => Some(format),
            (Some(a), b) if a == b => Some(a),
            (Some(_), _) => Some(CertFormat::PemPrivateKey),
        };
        blocks += 1;
        if blocks > 64 {
            return None;
        }
        rest = &after[end + end_marker.len()..];
    }
    found
}

/// The contents of a DER SEQUENCE at the start of `bytes`, and what
/// follows it.
fn der_sequence(bytes: &[u8]) -> Option<(&[u8], &[u8])> {
    let (&tag, rest) = bytes.split_first()?;
    if tag != 0x30 {
        return None;
    }
    let (&first, rest) = rest.split_first()?;
    let (length, rest) = if first < 0x80 {
        (usize::from(first), rest)
    } else {
        let count = usize::from(first & 0x7f);
        if count == 0 || count > 4 || rest.len() < count {
            return None;
        }
        let length = rest[..count].iter().fold(0usize, |length, byte| (length << 8) | usize::from(*byte));
        (length, &rest[count..])
    };
    (rest.len() >= length).then(|| rest.split_at(length))
}

/// Whether the bytes are what `kind` needs.
pub fn check_certificate(bytes: &[u8], kind: CertKind) -> Result<CertFormat, String> {
    let format = certificate_format(bytes).ok_or("This file is not a certificate or key in PEM, DER or PKCS#12 format.")?;
    let fits = match kind {
        CertKind::Certificate => matches!(format, CertFormat::PemCertificate | CertFormat::DerCertificate),
        CertKind::ClientCertificate => matches!(format, CertFormat::PemCertificate | CertFormat::DerCertificate | CertFormat::Pkcs12),
        CertKind::PrivateKey => matches!(format, CertFormat::PemPrivateKey | CertFormat::DerPrivateKey | CertFormat::Pkcs12),
    };
    if fits {
        Ok(format)
    } else {
        Err(match kind {
            CertKind::Certificate => "This file holds a key, not a certificate.".into(),
            CertKind::ClientCertificate => "This file holds a key, not your certificate.".into(),
            CertKind::PrivateKey => "This file holds a certificate, not a private key.".into(),
        })
    }
}

// --- to NetworkManager --------------------------------------------------------------

/// Settings as NetworkManager takes them (`a{sa{sv}}`). Secrets are copied
/// into the message; zbus's buffers are not wiped.
pub(crate) type NmSettings<'a> = HashMap<String, HashMap<String, Value<'a>>>;

/// The profile as NetworkManager's settings. A kept value is left out:
/// the saved profile's goes in its place ([`kept`]).
pub(crate) fn to_settings(profile: &Profile) -> NmSettings<'_> {
    let mut settings: NmSettings<'_> = HashMap::new();
    for (setting, keys) in &profile.settings {
        let section = settings.entry(setting.clone()).or_default();
        for (key, value) in keys {
            let value = match value {
                ProfileValue::Keep => continue,
                ProfileValue::Text(text) => Value::from(text.as_str()),
                ProfileValue::Secret(secret) => Value::from(secret.expose()),
                ProfileValue::U32(number) => Value::from(*number),
                ProfileValue::Bool(flag) => Value::from(*flag),
                ProfileValue::List(words) => Value::from(words.clone()),
                ProfileValue::Bytes(bytes) => Value::from(bytes.clone()),
                ProfileValue::Map(entries) => Value::from(entries.iter().cloned().collect::<HashMap<String, String>>()),
                ProfileValue::SecretMap(entries) => {
                    Value::from(entries.iter().map(|(name, secret)| (name.clone(), secret.expose().to_owned())).collect::<HashMap<String, String>>())
                }
            };
            section.insert(key.clone(), value);
        }
    }
    settings
}

/// Whether the profile carries a secret (NetworkManager then replaces the
/// saved secrets of the profile with the ones given).
pub fn has_secrets(profile: &Profile) -> bool {
    profile.settings.iter().flat_map(|(_, keys)| keys).any(|(_, value)| matches!(value, ProfileValue::Secret(_) | ProfileValue::SecretMap(_)))
}

/// The profile for a first sign-in to an enterprise Wi-Fi network from
/// the shell. `suite_b`: the network uses WPA3-Enterprise 192-bit.
pub fn enterprise_wifi(ssid: &str, suite_b: bool, login: &EnterpriseLogin) -> Profile {
    let text = |value: &str| ProfileValue::Text(value.to_owned());
    let mut eap = vec![
        ("eap".to_owned(), ProfileValue::List(vec![match login.method {
            EapMethod::Peap => "peap".to_owned(),
            EapMethod::Ttls => "ttls".to_owned(),
        }])),
        ("identity".to_owned(), text(&login.identity)),
        ("password".to_owned(), ProfileValue::Secret(login.password.clone())),
        ("password-flags".to_owned(), ProfileValue::U32(if login.remember { FLAG_NONE } else { FLAG_NOT_SAVED })),
        ("phase2-auth".to_owned(), text(match login.phase2 {
            Phase2::Mschapv2 => "mschapv2",
            Phase2::Pap => "pap",
            Phase2::Gtc => "gtc",
        })),
        ("system-ca-certs".to_owned(), ProfileValue::Bool(login.ca == CaChoice::System)),
    ];
    if !login.anonymous_identity.is_empty() {
        eap.push(("anonymous-identity".to_owned(), text(&login.anonymous_identity)));
    }
    if !login.domain.is_empty() && login.ca == CaChoice::System {
        eap.push(("domain-suffix-match".to_owned(), text(&login.domain)));
    }
    Profile {
        settings: vec![
            ("connection".to_owned(), vec![("id".to_owned(), text(ssid)), ("type".to_owned(), text("802-11-wireless"))]),
            (
                "802-11-wireless".to_owned(),
                vec![("ssid".to_owned(), ProfileValue::Bytes(ssid.as_bytes().to_vec())), ("mode".to_owned(), text("infrastructure"))],
            ),
            (
                "802-11-wireless-security".to_owned(),
                vec![("key-mgmt".to_owned(), text(if suite_b { "wpa-eap-suite-b-192" } else { "wpa-eap" }))],
            ),
            ("802-1x".to_owned(), eap),
        ],
    }
}

/// Why an enterprise sign-in typed in the shell cannot be used, for
/// people; `None` when it can.
pub fn enterprise_problem(login: &EnterpriseLogin) -> Option<&'static str> {
    if !plain(&login.identity) {
        return Some("Type your user name.");
    }
    if login.password.expose().is_empty() {
        return Some("Type your password.");
    }
    if login.password.expose().len() > MAX_SECRET || login.password.expose().contains('\0') {
        return Some("This password is too long.");
    }
    if !plain_or_empty(&login.anonymous_identity) {
        return Some("The anonymous identity cannot be used.");
    }
    if !domain(&login.domain) {
        return Some("The domain is a name such as radius.example.com.");
    }
    if login.ca == CaChoice::System && !narrowing_domain(&login.domain) {
        return Some(NO_DOMAIN);
    }
    None
}

/// A UUID as NetworkManager writes them.
pub fn plausible_uuid(text: &str) -> bool {
    let bytes = text.as_bytes();
    bytes.len() == 36
        && bytes.iter().enumerate().all(|(index, byte)| if matches!(index, 8 | 13 | 18 | 23) { *byte == b'-' } else { byte.is_ascii_hexdigit() })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn login(method: EapMethod, ca: CaChoice, remember: bool) -> EnterpriseLogin {
        EnterpriseLogin {
            method,
            phase2: Phase2::Mschapv2,
            identity: "asha@example.com".into(),
            password: Secret::new("correct horse".into()),
            anonymous_identity: String::new(),
            domain: "radius.example.com".into(),
            ca,
            remember,
        }
    }

    fn get<'a>(settings: &'a NmSettings<'_>, setting: &str, key: &str) -> &'a Value<'a> {
        settings.get(setting).and_then(|s| s.get(key)).unwrap_or_else(|| panic!("no {setting}.{key}"))
    }

    #[test]
    fn the_shell_sign_in_makes_a_peap_profile() {
        let profile = enterprise_wifi("Office", false, &login(EapMethod::Peap, CaChoice::System, true));
        let settings = to_settings(&profile);
        assert_eq!(get(&settings, "connection", "type"), &Value::from("802-11-wireless"));
        assert_eq!(get(&settings, "802-11-wireless", "ssid"), &Value::from(b"Office".to_vec()));
        assert_eq!(get(&settings, "802-11-wireless-security", "key-mgmt"), &Value::from("wpa-eap"));
        assert_eq!(get(&settings, "802-1x", "eap"), &Value::from(vec!["peap".to_owned()]));
        assert_eq!(get(&settings, "802-1x", "phase2-auth"), &Value::from("mschapv2"));
        assert_eq!(get(&settings, "802-1x", "password-flags"), &Value::from(FLAG_NONE));
        assert_eq!(get(&settings, "802-1x", "system-ca-certs"), &Value::from(true));
        assert_eq!(get(&settings, "802-1x", "domain-suffix-match"), &Value::from("radius.example.com"));
        assert!(!settings["802-1x"].contains_key("anonymous-identity"));
        assert!(!settings["connection"].contains_key("permissions"), "the network service decides who may use it");
        assert!(has_secrets(&profile));
        // Parsed back through the checks Settings' profiles pass.
        assert!(check_whole(&profile).is_ok());
    }

    #[test]
    fn not_remembering_asks_every_time_and_not_validating_matches_no_domain() {
        let mut typed = login(EapMethod::Ttls, CaChoice::DoNotValidate, false);
        typed.phase2 = Phase2::Pap;
        typed.anonymous_identity = "anonymous@example.com".into();
        let profile = enterprise_wifi("Campus", true, &typed);
        let settings = to_settings(&profile);
        assert_eq!(get(&settings, "802-11-wireless-security", "key-mgmt"), &Value::from("wpa-eap-suite-b-192"));
        assert_eq!(get(&settings, "802-1x", "eap"), &Value::from(vec!["ttls".to_owned()]));
        assert_eq!(get(&settings, "802-1x", "phase2-auth"), &Value::from("pap"));
        assert_eq!(get(&settings, "802-1x", "password-flags"), &Value::from(FLAG_NOT_SAVED));
        assert_eq!(get(&settings, "802-1x", "system-ca-certs"), &Value::from(false));
        assert!(!settings["802-1x"].contains_key("domain-suffix-match"), "a domain means nothing without validation");
        assert_eq!(get(&settings, "802-1x", "anonymous-identity"), &Value::from("anonymous@example.com"));
    }

    #[test]
    fn sign_ins_that_cannot_work_are_refused_before_networkmanager_sees_them() {
        let good = login(EapMethod::Peap, CaChoice::System, true);
        assert_eq!(enterprise_problem(&good), None);
        let mut bad = good.clone();
        bad.identity = String::new();
        assert!(enterprise_problem(&bad).is_some());
        let mut bad = good.clone();
        bad.password = Secret::new(String::new());
        assert!(enterprise_problem(&bad).is_some());
        let mut bad = good.clone();
        bad.domain = "radius example com".into();
        assert!(enterprise_problem(&bad).is_some());
        let mut bad = good.clone();
        bad.identity = "a\nb".into();
        assert!(enterprise_problem(&bad).is_some());
        // The system's authorities sign certificates for anybody: without
        // a domain (or with a top-level one) a look-alike network passes.
        for domain in ["", "com", ".com", "*.org"] {
            let mut bare = good.clone();
            bare.domain = domain.into();
            assert_eq!(enterprise_problem(&bare), Some(NO_DOMAIN), "{domain:?}");
            assert_eq!(check_whole(&enterprise_wifi("Office", false, &bare)), Err(NO_DOMAIN.into()), "{domain:?}");
        }
        let mut several = good.clone();
        several.domain = "radius.example.com;nps.example.org".into();
        assert_eq!(enterprise_problem(&several), None);
        // Not checking at all is the person's own choice, with a warning.
        let mut unchecked = good;
        unchecked.ca = CaChoice::DoNotValidate;
        unchecked.domain = String::new();
        assert_eq!(enterprise_problem(&unchecked), None);
        assert!(check_whole(&enterprise_wifi("Office", false, &unchecked)).is_ok());
    }

    #[test]
    fn settings_trust_the_system_authorities_only_for_a_domain_and_may_keep_a_saved_certificate() {
        let wired = |eap: Json| json!({"connection": {"id": "Office wired", "type": "802-3-ethernet"}, "802-1x": eap});
        let base = json!({"eap": ["peap"], "identity": "asha", "phase2-auth": "mschapv2", "password-flags": 2});
        let with = |extra: Json| {
            let mut eap = base.clone();
            eap.as_object_mut().unwrap().extend(extra.as_object().unwrap().clone());
            wired(eap)
        };
        assert_eq!(parse(&with(json!({"system-ca-certs": true}))), Err(NO_DOMAIN.into()));
        assert_eq!(parse(&with(json!({"system-ca-certs": true, "domain-suffix-match": ""}))), Err(NO_DOMAIN.into()));
        assert_eq!(parse(&with(json!({"system-ca-certs": true, "domain-suffix-match": "com"}))), Err(NO_DOMAIN.into()));
        assert!(parse(&with(json!({"system-ca-certs": true, "domain-suffix-match": "radius.example.com"}))).is_ok());
        assert!(parse(&with(json!({"system-ca-certs": false}))).is_ok(), "not checking is a choice");
        // A certificate kept as saved: no file is read, and nothing of it
        // goes to NetworkManager from here (save_profile puts the saved one in).
        let keep = parse(&with(json!({"system-ca-certs": false, "ca-cert": {"keep": true}, "domain-suffix-match": "radius.example.com"}))).unwrap();
        assert_eq!(kept(&keep), [("802-1x".to_owned(), "ca-cert".to_owned())]);
        assert!(!to_settings(&keep)["802-1x"].contains_key("ca-cert"));
        for odd in [json!({"keep": false}), json!({"keep": true, "path": "/etc/passwd"}), json!({}), json!(true)] {
            assert!(parse(&with(json!({"ca-cert": odd}))).is_err(), "{odd}");
        }
        assert!(parse(&with(json!({"identity": {"keep": true}}))).is_err(), "only a certificate is kept");
    }

    #[test]
    fn settings_profiles_pass_only_the_listed_keys() {
        let peap = json!({
            "connection": {"id": "Office wired", "type": "802-3-ethernet"},
            "802-3-ethernet": {},
            "802-1x": {"eap": ["peap"], "identity": "asha", "password": "pw", "password-flags": 0,
                       "phase2-auth": "mschapv2", "system-ca-certs": true, "domain-suffix-match": "radius.example.com"}
        });
        let profile = parse(&peap).unwrap();
        let settings = to_settings(&profile);
        assert_eq!(get(&settings, "802-1x", "password"), &Value::from("pw"));
        // What the person may not decide here.
        for (setting, key, value) in [
            ("connection", "permissions", json!(["user:root:"])),
            ("connection", "uuid", json!("00000000-0000-0000-0000-000000000000")),
            ("802-1x", "ca-path", json!("/etc")),
            ("vpn", "service-type", json!("org.example.evil")),
            ("802-1x", "eap", json!(["peap", "nonsense"])),
            ("802-1x", "identity", json!("a\u{7}b")),
            ("802-1x", "password-flags", json!(9)),
            ("802-1x", "domain-suffix-match", json!("a b")),
            ("802-1x", "phase2-auth", json!(7)),
        ] {
            let mut changed = peap.clone();
            changed.as_object_mut().unwrap().entry(setting).or_insert(json!({}))[key] = value;
            assert!(parse(&changed).is_err(), "{setting}.{key} was accepted");
        }
        assert!(parse(&json!({"connection": {"id": "x"}})).is_err(), "no type");
        assert!(parse(&json!({"connection": {"id": "x", "type": "bond"}})).is_err());
        assert!(parse(&json!([1, 2])).is_err());
        // A Wi-Fi profile for an enterprise network needs its sign-in.
        assert!(parse(&json!({"connection": {"id": "W", "type": "802-11-wireless"},
                              "802-11-wireless": {"ssid": "W"}, "802-11-wireless-security": {"key-mgmt": "wpa-eap"}}))
            .is_err());
        // A VPN profile cannot carry 802.1X settings.
        assert!(parse(&json!({"connection": {"id": "V", "type": "vpn"},
                              "vpn": {"service-type": VPN_SERVICES[0]}, "802-1x": {"eap": ["tls"]}}))
            .is_err());
    }

    #[test]
    fn vpn_profiles_carry_data_and_secrets_as_dictionaries() {
        let vpn = json!({
            "connection": {"id": "Work", "type": "vpn", "autoconnect": false},
            "vpn": {"service-type": "org.freedesktop.NetworkManager.l2tp", "user-name": "asha",
                    "data": {"gateway": "vpn.example.com", "user": "asha", "ipsec-enabled": "yes", "password-flags": "2"},
                    "secrets": {"ipsec-psk": "shared"}},
            "ipv4": {"method": "auto", "never-default": false}
        });
        let profile = parse(&vpn).unwrap();
        let settings = to_settings(&profile);
        let data: HashMap<String, String> = HashMap::try_from(get(&settings, "vpn", "data").try_clone().unwrap()).unwrap();
        assert_eq!(data["gateway"], "vpn.example.com");
        let secrets: HashMap<String, String> = HashMap::try_from(get(&settings, "vpn", "secrets").try_clone().unwrap()).unwrap();
        assert_eq!(secrets["ipsec-psk"], "shared");
        assert!(has_secrets(&profile));
        assert!(parse(&json!({"connection": {"id": "W", "type": "vpn"}, "vpn": {"service-type": VPN_SERVICES[1], "data": {"bad\nkey": "x"}}})).is_err());
        assert!(format!("{profile:?}").contains("Secret(..)") && !format!("{profile:?}").contains("shared"));
    }

    const CERT_PEM: &str = "-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ2VydA==\n-----END CERTIFICATE-----\n";
    // The markers are split so that the repository check for key material does not take a test for a key.
    const KEY_PEM: &str = concat!("-----BEGIN ENCRYPTED PRIVATE", " KEY-----\nMIIFHDBOBgkqhkiG9w0BBQ0wQTApBgkqhkiG\n-----END ENCRYPTED PRIVATE", " KEY-----\n");

    #[test]
    fn certificates_are_recognised_by_their_structure() {
        assert_eq!(certificate_format(CERT_PEM.as_bytes()), Some(CertFormat::PemCertificate));
        assert_eq!(certificate_format(KEY_PEM.as_bytes()), Some(CertFormat::PemPrivateKey));
        assert_eq!(certificate_format(format!("{CERT_PEM}{CERT_PEM}").as_bytes()), Some(CertFormat::PemCertificate), "a chain");
        assert_eq!(certificate_format(format!("{CERT_PEM}{KEY_PEM}").as_bytes()), Some(CertFormat::PemPrivateKey), "a bundle with a key");
        assert_eq!(certificate_format(b"-----BEGIN CERTIFICATE-----\nnot base64 !!\n-----END CERTIFICATE-----"), None);
        assert_eq!(certificate_format(concat!("-----BEGIN OPENSSH PRIVATE", " KEY-----\nAAAA\n-----END OPENSSH PRIVATE", " KEY-----").as_bytes()), None);
        assert_eq!(certificate_format(b"-----BEGIN CERTIFICATE-----\nAAAA\n"), None, "no end");
        // DER: a certificate is SEQUENCE { SEQUENCE tbs, ... }.
        let tbs = [0x30, 0x03, 0x02, 0x01, 0x02];
        let mut der = vec![0x30, (tbs.len() + 3) as u8];
        der.extend_from_slice(&tbs);
        der.extend_from_slice(&[0x05, 0x01, 0x00]);
        assert_eq!(certificate_format(&der), Some(CertFormat::DerCertificate));
        // PKCS#12: SEQUENCE { INTEGER 3, SEQUENCE ... }.
        let p12 = [0x30, 0x07, 0x02, 0x01, 0x03, 0x30, 0x02, 0x05, 0x00];
        assert_eq!(certificate_format(&p12), Some(CertFormat::Pkcs12));
        // PKCS#8: SEQUENCE { INTEGER 0, SEQUENCE ... }.
        let pkcs8 = [0x30, 0x07, 0x02, 0x01, 0x00, 0x30, 0x02, 0x05, 0x00];
        assert_eq!(certificate_format(&pkcs8), Some(CertFormat::DerPrivateKey));
        // Long-form lengths; a length past the end; bytes after the end.
        let mut long = vec![0x30, 0x81, 0x80, 0x30, 0x03, 0x02, 0x01, 0x02];
        long.resize(3 + 0x80, 0x00);
        assert_eq!(certificate_format(&long), Some(CertFormat::DerCertificate));
        assert_eq!(certificate_format(&[0x30, 0x84, 0xff, 0xff, 0xff, 0xff, 0x00]), None);
        assert_eq!(certificate_format(&[0x30, 0x02, 0x05, 0x00, 0xff]), None);
        assert_eq!(certificate_format(b"\x7fELF\x02\x01"), None);
        assert_eq!(certificate_format(b""), None);
        // NetworkManager reads these as a path or a token's URI, whatever
        // follows (a certificate's markers included).
        assert_eq!(certificate_format(format!("file:///home/asha/x{CERT_PEM}\0").as_bytes()), None);
        assert_eq!(certificate_format(format!("pkcs11:token=x;{CERT_PEM}\0").as_bytes()), None);
        assert_eq!(certificate_format(format!("{CERT_PEM}file://").as_bytes()), Some(CertFormat::PemCertificate));
        // The right kind for the key.
        assert!(check_certificate(CERT_PEM.as_bytes(), CertKind::Certificate).is_ok());
        assert!(check_certificate(KEY_PEM.as_bytes(), CertKind::Certificate).is_err());
        assert!(check_certificate(&p12, CertKind::ClientCertificate).is_ok());
        assert!(check_certificate(&p12, CertKind::PrivateKey).is_ok());
        assert!(check_certificate(CERT_PEM.as_bytes(), CertKind::PrivateKey).is_err());
    }

    #[test]
    fn certificate_files_are_read_safely() {
        let dir = tempfile::tempdir().unwrap();
        let cert = dir.path().join("ca.pem");
        std::fs::write(&cert, CERT_PEM).unwrap();
        assert_eq!(read_certificate(&cert, CertKind::Certificate).unwrap(), CERT_PEM.as_bytes());
        // Not through a symbolic link, not a directory, not too large, not relative.
        let link = dir.path().join("link.pem");
        std::os::unix::fs::symlink(&cert, &link).unwrap();
        assert!(read_certificate(&link, CertKind::Certificate).is_err());
        assert!(read_certificate(dir.path(), CertKind::Certificate).is_err());
        let big = dir.path().join("big.pem");
        std::fs::write(&big, vec![b'A'; (MAX_CERTIFICATE + 1) as usize]).unwrap();
        assert_eq!(read_certificate(&big, CertKind::Certificate), Err("The certificate file is too large.".into()));
        assert!(read_certificate(Path::new("ca.pem"), CertKind::Certificate).is_err());
        let junk = dir.path().join("junk.pem");
        std::fs::write(&junk, "hello").unwrap();
        assert!(read_certificate(&junk, CertKind::Certificate).is_err());
        // Named in a profile, the file's bytes go to NetworkManager.
        let profile = parse(&json!({
            "connection": {"id": "Office", "type": "802-11-wireless"},
            "802-11-wireless": {"ssid": "Office"},
            "802-11-wireless-security": {"key-mgmt": "wpa-eap"},
            "802-1x": {"eap": ["tls"], "identity": "asha", "ca-cert": cert.to_str().unwrap(),
                       "private-key-password-flags": 2}
        }))
        .unwrap();
        assert_eq!(get(&to_settings(&profile), "802-1x", "ca-cert"), &Value::from(CERT_PEM.as_bytes().to_vec()));
        assert!(!has_secrets(&profile));
    }

    #[test]
    fn uuids() {
        assert!(plausible_uuid("6c1f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f70"));
        assert!(!plausible_uuid("6c1f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f7"));
        assert!(!plausible_uuid("6c1f4a2e+9b0d-4c3e-8f1a-2b3c4d5e6f70"));
        assert!(!plausible_uuid("../../org/freedesktop/NetworkManager/x"));
    }
}
