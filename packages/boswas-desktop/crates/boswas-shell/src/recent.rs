//! The files the person opened most recently, for Start's "Recommended".
//!
//! They come from the list applications share,
//! `$XDG_DATA_HOME/recently-used.xbel` (the freedesktop "desktop bookmarks"
//! that GTK programs, Firefox, LibreOffice and KDE programs write), the
//! same list Settings > Privacy & security > Activity history empties. The
//! shell only reads it, and takes single entries out when the person asks
//! ("Remove from list"); it adds nothing to it.
//!
//! The list is the person's own file, but any of their programs writes it,
//! so it is read as untrusted input:
//!
//! * only a regular file of the person, never through a link, at most
//!   [`MAX_BYTES`] long and with at most [`MAX_BOOKMARKS`] entries;
//! * by a small strict reader of the few elements that matter
//!   ([`parse`]): there is no document type and no entity but XML's five,
//!   so nothing can be expanded; a list that is not well formed shows
//!   nothing, and nothing is taken out of it;
//! * only `file:` addresses of this computer, decoded and normalised
//!   ([`local_path`]); nothing private (`<bookmark:private/>`), nothing
//!   hidden and nothing in the Trash ([`listed`]);
//! * only files that are still there, looked at for the newest
//!   [`MAX_CANDIDATES`] entries at most.
//!
//! All of it happens on a worker thread (ADR-0064): the event loop only
//! compares what `lstat` says of the list with what it last read, and
//! Start draws what is in memory. The lock screen and the login screen,
//! which are this program too, never read the list ([`wanted`]).

use std::{
    borrow::Cow,
    ffi::OsString,
    io::{Read, Write},
    os::{
        fd::OwnedFd,
        unix::ffi::{OsStrExt, OsStringExt},
    },
    path::{Component, Path, PathBuf},
    time::Duration,
};

use rustix::{
    fs::{AtFlags, Mode, OFlags},
    io::Errno,
};
use smithay_client_toolkit::reexports::calloop::channel::{self, Sender};

use crate::{
    desktop_files::{self as files, FileType as Kind},
    menu::{Cmd as MenuCmd, Item},
    state::{Flyout, Mode as ShellMode},
    Role, Shell,
};

/// The list's name in the data directory.
pub const FILE: &str = "recently-used.xbel";
/// The largest list that is read: what Settings counts and clears too
/// (Control Center's `MAX_RECENT`).
pub const MAX_BYTES: u64 = 16 * 1024 * 1024;
/// The most entries a list may hold; one with more is not used.
pub const MAX_BOOKMARKS: usize = 20_000;
/// How deep elements may be nested.
const MAX_DEPTH: usize = 32;
/// The most attributes of one element.
const MAX_ATTRIBUTES: usize = 32;
/// The longest address looked at.
const MAX_HREF: usize = 8192;
/// The newest entries whose files are looked for.
pub const MAX_CANDIDATES: usize = 64;
/// The files kept for Start.
pub const MAX_ENTRIES: usize = 20;

// ---------------------------------------------------------------------------
// Reading the list's text
// ---------------------------------------------------------------------------

/// One `<bookmark>` of the list.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Bookmark {
    /// Where the element is in the text: from its `<` to the end of its end
    /// tag.
    pub span: std::ops::Range<usize>,
    /// Its address, with the character references resolved.
    pub href: Option<String>,
    /// When the file was last opened, in seconds since the epoch: the later
    /// of `visited` and `modified`, else `added`; 0 when none can be read.
    pub at: i64,
    /// Marked private: not shown outside the application that added it.
    pub private: bool,
}

/// Why a text is not a list the shell uses.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Malformed(pub &'static str);

fn is_space(byte: u8) -> bool {
    matches!(byte, b' ' | b'\t' | b'\r' | b'\n')
}

fn find(text: &str, from: usize, what: &str) -> Option<usize> {
    text.get(from..)?.find(what).map(|at| from + at)
}

/// A value with XML's own five entities and its character references
/// resolved. Any other entity is refused: there is no document type that
/// could have declared one.
fn unescape(value: &str) -> Result<Cow<'_, str>, Malformed> {
    if !value.contains('&') {
        return Ok(Cow::Borrowed(value));
    }
    let mut out = String::with_capacity(value.len());
    let mut rest = value;
    while let Some(position) = rest.find('&') {
        out.push_str(&rest[..position]);
        let after = &rest[position + 1..];
        let end = after.find(';').filter(|end| *end <= 10).ok_or(Malformed("an unfinished character reference"))?;
        let name = &after[..end];
        let character = match name {
            "amp" => '&',
            "lt" => '<',
            "gt" => '>',
            "quot" => '"',
            "apos" => '\'',
            _ => {
                let code = match (name.strip_prefix("#x"), name.strip_prefix('#')) {
                    (Some(hex), _) if !hex.is_empty() && hex.bytes().all(|b| b.is_ascii_hexdigit()) => u32::from_str_radix(hex, 16).ok(),
                    (None, Some(decimal)) if !decimal.is_empty() && decimal.bytes().all(|b| b.is_ascii_digit()) => decimal.parse().ok(),
                    (None, None) => return Err(Malformed("an entity that XML does not define")),
                    _ => None,
                };
                code.and_then(char::from_u32).filter(|c| *c != '\0').ok_or(Malformed("a character reference that names no character"))?
            }
        };
        out.push(character);
        rest = &after[end + 1..];
    }
    out.push_str(rest);
    Ok(Cow::Owned(out))
}

/// What a start tag says.
struct Tag<'a> {
    name: &'a str,
    attributes: Vec<(&'a str, Cow<'a, str>)>,
    /// `<name/>`: it has no content and no end tag.
    empty: bool,
    /// Where the text goes on after the tag.
    end: usize,
}

impl Tag<'_> {
    fn attribute(&self, name: &str) -> Option<&str> {
        self.attributes.iter().find(|(n, _)| *n == name).map(|(_, v)| v.as_ref())
    }
}

fn valid_name(name: &str) -> bool {
    let mut chars = name.chars();
    chars.next().is_some_and(|c| c.is_alphabetic() || c == '_' || c == ':') && chars.all(|c| c.is_alphanumeric() || matches!(c, '_' | '-' | '.' | ':'))
}

/// Reads the start tag whose `<` is at `at`.
fn start_tag(text: &str, at: usize) -> Result<Tag<'_>, Malformed> {
    let bytes = text.as_bytes();
    let mut i = at + 1;
    let name_start = i;
    while i < bytes.len() && !is_space(bytes[i]) && bytes[i] != b'/' && bytes[i] != b'>' {
        i += 1;
    }
    let name = &text[name_start..i];
    if !valid_name(name) {
        return Err(Malformed("a tag without a proper name"));
    }
    let mut attributes: Vec<(&str, Cow<str>)> = Vec::new();
    loop {
        let spaced = i < bytes.len() && is_space(bytes[i]);
        while i < bytes.len() && is_space(bytes[i]) {
            i += 1;
        }
        match bytes.get(i) {
            None => return Err(Malformed("an unfinished tag")),
            Some(b'>') => return Ok(Tag { name, attributes, empty: false, end: i + 1 }),
            Some(b'/') if bytes.get(i + 1) == Some(&b'>') => return Ok(Tag { name, attributes, empty: true, end: i + 2 }),
            Some(_) if !spaced => return Err(Malformed("attributes that run into each other")),
            Some(_) => {}
        }
        let key_start = i;
        while i < bytes.len() && !is_space(bytes[i]) && !matches!(bytes[i], b'=' | b'/' | b'>' | b'<' | b'"' | b'\'') {
            i += 1;
        }
        let key = &text[key_start..i];
        while i < bytes.len() && is_space(bytes[i]) {
            i += 1;
        }
        if !valid_name(key) || bytes.get(i) != Some(&b'=') {
            return Err(Malformed("an attribute without a value"));
        }
        i += 1;
        while i < bytes.len() && is_space(bytes[i]) {
            i += 1;
        }
        let quote = match bytes.get(i) {
            Some(quote @ (b'"' | b'\'')) => *quote,
            _ => return Err(Malformed("an attribute value without quotes")),
        };
        let value_start = i + 1;
        let value_end = bytes[value_start..].iter().position(|b| *b == quote).map(|n| value_start + n).ok_or(Malformed("an unfinished attribute value"))?;
        let raw = &text[value_start..value_end];
        if raw.contains('<') {
            return Err(Malformed("a tag inside an attribute value"));
        }
        if attributes.len() >= MAX_ATTRIBUTES || attributes.iter().any(|(k, _)| *k == key) {
            return Err(Malformed("an attribute twice, or too many of them"));
        }
        attributes.push((key, unescape(raw)?));
        i = value_end + 1;
    }
}

/// The local name of an element or attribute: without its prefix.
fn local(name: &str) -> &str {
    name.rsplit(':').next().unwrap_or(name)
}

/// Seconds since the epoch of an ISO 8601 time as the list has them
/// (`2026-12-29T10:15:00.123456Z`).
fn timestamp(value: Option<&str>) -> Option<i64> {
    chrono::DateTime::parse_from_rfc3339(value?.trim()).ok().map(|time| time.timestamp())
}

/// The bookmark a `<bookmark>` start tag begins.
fn bookmark_of(tag: &Tag, at: usize) -> Bookmark {
    let seen = timestamp(tag.attribute("visited")).max(timestamp(tag.attribute("modified")));
    // A `private` attribute, whatever its prefix, hides the entry unless it
    // plainly says no.
    let private = tag.attributes.iter().any(|(name, value)| local(name) == "private" && !matches!(value.trim(), "no" | "false" | "0"));
    Bookmark {
        span: at..tag.end,
        href: tag.attribute("href").filter(|href| href.len() <= MAX_HREF).map(str::to_owned),
        at: seen.or_else(|| timestamp(tag.attribute("added"))).unwrap_or(0).max(0),
        private,
    }
}

/// Reads the list's text: every `<bookmark>` under the root `<xbel>`, in
/// the order of the file. Strict: the text has to be well formed as far as
/// this reader looks (tags that match, quoted attributes, nothing outside
/// the one root), without a document type that declares anything and
/// without entities of its own; otherwise nothing of it is used.
pub fn parse(text: &str) -> Result<Vec<Bookmark>, Malformed> {
    let bytes = text.as_bytes();
    let mut at = if text.starts_with('\u{feff}') { 3 } else { 0 };
    let mut open: Vec<&str> = Vec::new();
    let mut out: Vec<Bookmark> = Vec::new();
    // The bookmark being read, and how many elements are open inside the
    // root while it is (itself included).
    let mut current: Option<(usize, Bookmark)> = None;
    let (mut root_seen, mut root_closed) = (false, false);
    while at < bytes.len() {
        if bytes[at] != b'<' {
            let end = bytes[at..].iter().position(|b| *b == b'<').map_or(bytes.len(), |n| at + n);
            if open.is_empty() && !bytes[at..end].iter().all(|b| is_space(*b)) {
                return Err(Malformed("text outside the list"));
            }
            at = end;
            continue;
        }
        let rest = &text[at..];
        if rest.starts_with("<!--") {
            at = find(text, at + 4, "-->").ok_or(Malformed("an unfinished comment"))? + 3;
        } else if rest.starts_with("<![CDATA[") {
            if open.is_empty() {
                return Err(Malformed("text outside the list"));
            }
            at = find(text, at + 9, "]]>").ok_or(Malformed("an unfinished CDATA section"))? + 3;
        } else if rest.starts_with("<?") {
            let end = find(text, at + 2, "?>").ok_or(Malformed("an unfinished processing instruction"))?;
            let body = &text[at + 2..end];
            if body.strip_prefix("xml").is_some_and(|after| after.is_empty() || after.starts_with(|c: char| c.is_ascii_whitespace())) {
                // The text was read as UTF-8: a declaration may not say otherwise.
                if declared_encoding(body).is_some_and(|encoding| !encoding.eq_ignore_ascii_case("utf-8") && !encoding.eq_ignore_ascii_case("utf8")) {
                    return Err(Malformed("an encoding other than UTF-8"));
                }
            }
            at = end + 2;
        } else if rest.starts_with("<!DOCTYPE") {
            if root_seen {
                return Err(Malformed("a document type inside the list"));
            }
            at = skip_doctype(text, at)?;
        } else if rest.starts_with("<!") {
            return Err(Malformed("a declaration the list cannot have"));
        } else if rest.starts_with("</") {
            let end = find(text, at + 2, ">").ok_or(Malformed("an unfinished end tag"))?;
            let name = text[at + 2..end].trim_end_matches(|c: char| c.is_ascii_whitespace());
            if open.pop() != Some(name) {
                return Err(Malformed("an end tag that matches no start tag"));
            }
            at = end + 1;
            if current.as_ref().is_some_and(|(depth, _)| open.len() < *depth) {
                let (_, mut bookmark) = current.take().ok_or(Malformed("an end tag that matches no start tag"))?;
                bookmark.span.end = at;
                out.push(bookmark);
            }
            root_closed = open.is_empty();
        } else {
            if root_closed {
                return Err(Malformed("more than one list"));
            }
            let tag = start_tag(text, at)?;
            if open.is_empty() && tag.name != "xbel" {
                return Err(Malformed("not a list of bookmarks"));
            }
            root_seen = true;
            if open.len() >= MAX_DEPTH {
                return Err(Malformed("elements nested too deeply"));
            }
            match current.as_mut() {
                Some(_) if tag.name == "bookmark" => return Err(Malformed("a bookmark inside a bookmark")),
                Some((_, bookmark)) => bookmark.private |= local(tag.name) == "private",
                None if tag.name == "bookmark" && !open.is_empty() => {
                    if out.len() >= MAX_BOOKMARKS {
                        return Err(Malformed("too many entries"));
                    }
                    let bookmark = bookmark_of(&tag, at);
                    if tag.empty {
                        out.push(bookmark);
                    } else {
                        current = Some((open.len() + 1, bookmark));
                    }
                }
                None => {}
            }
            if tag.empty {
                root_closed = open.is_empty();
            } else {
                open.push(tag.name);
            }
            at = tag.end;
        }
    }
    if !root_seen || !open.is_empty() {
        return Err(Malformed("an unfinished list"));
    }
    Ok(out)
}

/// The `encoding` an XML declaration names.
fn declared_encoding(declaration: &str) -> Option<&str> {
    let after = &declaration[declaration.find("encoding")? + "encoding".len()..];
    let after = after.trim_start().strip_prefix('=')?.trim_start();
    let quote = after.chars().next().filter(|c| matches!(c, '"' | '\''))?;
    let value = &after[1..];
    value.find(quote).map(|end| &value[..end])
}

/// Steps over a `<!DOCTYPE ...>` that only names a document type. One with
/// declarations of its own (`[ ... ]`, where entities are made) is refused.
fn skip_doctype(text: &str, at: usize) -> Result<usize, Malformed> {
    let mut quote: Option<u8> = None;
    for (offset, byte) in text.as_bytes()[at..].iter().enumerate() {
        match (quote, byte) {
            (Some(open), b) if *b == open => quote = None,
            (Some(_), _) => {}
            (None, b'"' | b'\'') => quote = Some(*byte),
            (None, b'[') => return Err(Malformed("a document type with declarations of its own")),
            (None, b'>') => return Ok(at + offset + 1),
            (None, _) => {}
        }
    }
    Err(Malformed("an unfinished document type"))
}

// ---------------------------------------------------------------------------
// Addresses and files
// ---------------------------------------------------------------------------

/// The file on this computer a bookmark's address names: `file:///path`,
/// `file://localhost/path` or `file:/path`, with every `%XX` decoded, as an
/// absolute path without `.` and without doubled slashes. `None` for any
/// other scheme or host, for an address that is not plainly one path (a
/// query, a fragment, a bad escape, a NUL byte), and for a path with `..`.
pub fn local_path(href: &str) -> Option<PathBuf> {
    let rest = href.get(..5).filter(|scheme| scheme.eq_ignore_ascii_case("file:")).map(|_| &href[5..])?;
    let rest = match rest.strip_prefix("//") {
        Some(after) => {
            let slash = after.find('/')?;
            let host = &after[..slash];
            if !(host.is_empty() || host.eq_ignore_ascii_case("localhost")) {
                return None;
            }
            &after[slash..]
        }
        None => rest,
    };
    if !rest.starts_with('/') || rest.len() > MAX_HREF || rest.contains(['?', '#']) {
        return None;
    }
    let bytes = rest.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            let digit = |b: Option<&u8>| b.and_then(|b| (*b as char).to_digit(16));
            let (high, low) = (digit(bytes.get(i + 1))?, digit(bytes.get(i + 2))?);
            out.push((high * 16 + low) as u8);
            i += 3;
        } else {
            out.push(bytes[i]);
            i += 1;
        }
    }
    if out.contains(&0) || out.len() > libc::PATH_MAX as usize {
        return None;
    }
    let decoded = PathBuf::from(OsString::from_vec(out));
    let mut path = PathBuf::from("/");
    for component in decoded.components() {
        match component {
            Component::RootDir | Component::CurDir => {}
            Component::Normal(part) => path.push(part),
            Component::ParentDir | Component::Prefix(_) => return None,
        }
    }
    (path.parent().is_some()).then_some(path)
}

/// Whether a file may be listed by where it is: nothing hidden (the file
/// or a folder above it whose name starts with a dot, which is also where
/// every Trash is), and nothing in the home Trash wherever that is.
pub fn listed(path: &Path, trash: Option<&Path>) -> bool {
    let hidden = path.components().any(|c| matches!(c, Component::Normal(part) if part.as_bytes().first() == Some(&b'.')));
    !hidden && !trash.is_some_and(|trash| path.starts_with(trash))
}

/// The bookmarks worth looking for, newest first: public ones with an
/// address of a local file that may be listed, each file once (with its
/// latest time; a time in the future counts as now), the newest
/// [`MAX_CANDIDATES`].
pub fn candidates(bookmarks: &[Bookmark], trash: Option<&Path>, now: i64) -> Vec<(PathBuf, i64)> {
    let mut found: Vec<(PathBuf, i64)> = Vec::new();
    let mut seen: std::collections::HashMap<PathBuf, usize> = std::collections::HashMap::new();
    for bookmark in bookmarks.iter().filter(|b| !b.private) {
        let Some(path) = bookmark.href.as_deref().and_then(local_path).filter(|path| listed(path, trash)) else {
            continue;
        };
        let at = bookmark.at.min(now);
        match seen.get(&path) {
            Some(index) => found[*index].1 = found[*index].1.max(at),
            None => {
                seen.insert(path.clone(), found.len());
                found.push((path, at));
            }
        }
    }
    // Stable: entries of the same second stay in the list's order.
    found.sort_by_key(|(_, at)| std::cmp::Reverse(*at));
    found.truncate(MAX_CANDIDATES);
    found
}

/// A recently opened file, as Start shows it.
#[derive(Clone, Debug, PartialEq)]
pub struct Entry {
    pub path: PathBuf,
    /// Its name, as shown.
    pub name: String,
    /// The folder it is in, shortened for showing: `Documents/Reports`.
    pub folder: String,
    /// When it was last opened, in seconds since the epoch; 0 when the list
    /// does not say.
    pub at: i64,
    /// What kind of file its name says it is: the icon.
    pub kind: Kind,
}

/// Text that is safe to draw: control characters as spaces.
fn shown(text: &str) -> String {
    text.chars().map(|c| if c.is_control() { ' ' } else { c }).collect()
}

/// A folder for showing: inside the home folder without it (`Home` for the
/// home folder itself), else from the root; of a long path the first part
/// and the last two.
pub fn short_folder(folder: &Path, home: Option<&Path>) -> String {
    let (inside, relative) = match home.and_then(|home| folder.strip_prefix(home).ok()) {
        Some(relative) => (true, relative),
        None => (false, folder),
    };
    let parts: Vec<String> = relative.components().filter_map(|c| if let Component::Normal(part) = c { Some(shown(&part.to_string_lossy())) } else { None }).collect();
    let joined = match parts.as_slice() {
        [first, .., before, last] if parts.len() > 3 => format!("{first}/…/{before}/{last}"),
        _ => parts.join("/"),
    };
    match (inside, joined.is_empty()) {
        (true, true) => "Home".into(),
        (true, false) => joined,
        (false, _) => format!("/{joined}"),
    }
}

impl Entry {
    /// The entry of a file at `path`, last opened at `at`.
    pub fn new(path: PathBuf, at: i64, home: Option<&Path>) -> Self {
        let name = shown(&path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default());
        let folder = short_folder(path.parent().unwrap_or(Path::new("/")), home);
        let kind = files::file_type(&name, false, false);
        Self { path, name, folder, at, kind }
    }
}

/// When a file was opened, in words, for someone reading at `now`: minutes
/// and hours within the day, "Yesterday", days within the week, then the
/// date. Empty when the list does not say.
pub fn when_text<Tz: chrono::TimeZone>(now: &chrono::DateTime<Tz>, at: i64) -> String
where
    Tz::Offset: std::fmt::Display,
{
    let Some(then) = chrono::DateTime::from_timestamp(at, 0).filter(|_| at > 0).map(|t| t.with_timezone(&now.timezone())) else {
        return String::new();
    };
    let seconds = (now.timestamp() - at).max(0);
    let days = (now.date_naive() - then.date_naive()).num_days();
    let some = |count: i64, unit: &str| format!("{count} {unit}{} ago", if count == 1 { "" } else { "s" });
    match (seconds, days) {
        (0..=59, _) => "Just now".into(),
        (60..=3599, _) => some(seconds / 60, "minute"),
        (_, 0) => some(seconds / 3600, "hour"),
        // Late yesterday is still "hours ago" until it is half a day away.
        (0..=43_199, 1) => some(seconds / 3600, "hour"),
        (_, 1) => "Yesterday".into(),
        (_, 2..=6) => some(days, "day"),
        _ => then.format("%-d %B %Y").to_string(),
    }
}

// ---------------------------------------------------------------------------
// The file
// ---------------------------------------------------------------------------

/// What tells one state of the list from another without reading it: the
/// file itself (device and inode), its length and when it was written.
pub type Stamp = (u64, u64, u64, i64, i64);

fn stamp_from(meta: &std::fs::Metadata) -> Stamp {
    use std::os::unix::fs::MetadataExt;
    (meta.dev(), meta.ino(), meta.size(), meta.mtime(), meta.mtime_nsec())
}

/// The stamp of the list in `dir` now (`None`: there is none, or it is not
/// a regular file). One `lstat`.
pub fn stamp_of(dir: &Path) -> Option<Stamp> {
    std::fs::symlink_metadata(dir.join(FILE)).ok().filter(|meta| meta.file_type().is_file()).as_ref().map(stamp_from)
}

fn open_dir(dir: &Path) -> Result<OwnedFd, Errno> {
    rustix::fs::open(dir, OFlags::RDONLY | OFlags::DIRECTORY | OFlags::CLOEXEC, Mode::empty())
}

/// Why the list was not read.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Refused {
    /// There is no list: nothing was opened yet, or it was removed.
    Missing,
    /// A link, a folder, a pipe, or somebody else's file.
    NotOurs,
    TooLarge,
    Unreadable,
    /// Other programs kept writing it while it was to be changed.
    Changing,
    Malformed(Malformed),
}

impl Refused {
    /// The reason, as the log and a notice say it.
    pub fn reason(self) -> &'static str {
        match self {
            Refused::Missing => "there is no list",
            Refused::NotOurs => "it is a link, not a regular file, or not your own file",
            Refused::TooLarge => "it is too large",
            Refused::Unreadable => "it cannot be read or written",
            Refused::Changing => "other programs kept changing it",
            Refused::Malformed(Malformed(what)) => what,
        }
    }
}

/// Reads the list in the open folder: a regular file of the person, opened
/// without following a link and without waiting for a pipe, at most
/// [`MAX_BYTES`] of UTF-8.
fn read_list(folder: &OwnedFd) -> Result<(String, Stamp), Refused> {
    let flags = OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::NOCTTY | OFlags::CLOEXEC;
    let fd = match rustix::fs::openat(folder, FILE, flags, Mode::empty()) {
        Ok(fd) => fd,
        Err(Errno::NOENT) => return Err(Refused::Missing),
        // ELOOP: the list is a symbolic link.
        Err(Errno::LOOP | Errno::NXIO) => return Err(Refused::NotOurs),
        Err(_) => return Err(Refused::Unreadable),
    };
    let file = std::fs::File::from(fd);
    let meta = file.metadata().map_err(|_| Refused::Unreadable)?;
    if !meta.file_type().is_file() || std::os::unix::fs::MetadataExt::uid(&meta) != rustix::process::geteuid().as_raw() {
        return Err(Refused::NotOurs);
    }
    if meta.len() > MAX_BYTES {
        return Err(Refused::TooLarge);
    }
    let mut bytes = Vec::with_capacity(meta.len() as usize);
    file.take(MAX_BYTES + 1).read_to_end(&mut bytes).map_err(|_| Refused::Unreadable)?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err(Refused::TooLarge);
    }
    let text = String::from_utf8(bytes).map_err(|_| Refused::Malformed(Malformed("text that is not UTF-8")))?;
    Ok((text, stamp_from(&meta)))
}

/// What a reading of the list found.
#[derive(Clone, Debug, PartialEq)]
pub struct Loaded {
    pub entries: Vec<Entry>,
    /// The list as it was read (`None`: there was none to read).
    pub stamp: Option<Stamp>,
    /// Why nothing is shown, when that is not simply an empty or missing
    /// list.
    pub problem: Option<Refused>,
}

/// Reads the list in `dir` (the data directory) and looks for its newest
/// files: those that are still there as regular files, and are neither
/// hidden nor in the Trash once every link on the way is resolved. Slow
/// work (the file, up to [`MAX_CANDIDATES`] look-ups): for a worker thread.
pub fn load(dir: &Path, home: Option<&Path>, trash: Option<&Path>, now: i64) -> Loaded {
    let read = open_dir(dir).map_err(|_| Refused::Missing).and_then(|folder| read_list(&folder));
    let (text, stamp) = match read {
        Ok(read) => read,
        Err(Refused::Missing) => return Loaded { entries: Vec::new(), stamp: None, problem: None },
        Err(problem) => return Loaded { entries: Vec::new(), stamp: stamp_of(dir), problem: Some(problem) },
    };
    let bookmarks = match parse(&text) {
        Ok(bookmarks) => bookmarks,
        Err(malformed) => return Loaded { entries: Vec::new(), stamp: Some(stamp), problem: Some(Refused::Malformed(malformed)) },
    };
    // The Trash by its real place too: what a link leads into counts.
    let real_trash = trash.and_then(|trash| std::fs::canonicalize(trash).ok());
    let mut entries = Vec::new();
    for (path, at) in candidates(&bookmarks, trash, now) {
        if entries.len() >= MAX_ENTRIES {
            break;
        }
        let Ok(real) = std::fs::canonicalize(&path) else {
            continue;
        };
        if !listed(&real, real_trash.as_deref().or(trash)) || !std::fs::metadata(&real).is_ok_and(|meta| meta.is_file()) {
            continue;
        }
        entries.push(Entry::new(path, at, home));
    }
    Loaded { entries, stamp: Some(stamp), problem: None }
}

/// The text without the bookmarks at `spans` (in the text's order): each
/// goes with the indentation before it and the line break after it, so
/// that no empty line stays.
fn without(text: &str, spans: &[std::ops::Range<usize>]) -> String {
    let bytes = text.as_bytes();
    let mut out = String::with_capacity(text.len());
    let mut kept = 0;
    for span in spans {
        let mut start = span.start;
        while start > kept && matches!(bytes[start - 1], b' ' | b'\t') {
            start -= 1;
        }
        let mut end = span.end;
        if start == 0 || bytes[start - 1] == b'\n' {
            if bytes.get(end) == Some(&b'\r') {
                end += 1;
            }
            if bytes.get(end) == Some(&b'\n') {
                end += 1;
            }
        } else {
            // Something else is on its line: only the bookmark goes.
            start = span.start;
            end = span.end;
        }
        out.push_str(&text[kept..start]);
        kept = end;
    }
    out.push_str(&text[kept..]);
    out
}

static TEMPORARIES: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// Takes the file `target` out of the list in `dir`: every bookmark whose
/// address is that file, and nothing else (the rest of the text stays byte
/// for byte). The new list is written beside the old one (mode 0600, never
/// through a link) and renamed over it, so every reader sees the old list
/// or the new one; when the list changed in between, it is read again.
/// Returns how many bookmarks went (0: the file was not in the list, which
/// is then left untouched). A list that is not the person's own regular
/// file, too large or not well formed is not written at all.
pub fn remove(dir: &Path, target: &Path) -> Result<usize, Refused> {
    let folder = open_dir(dir).map_err(|_| Refused::Missing)?;
    for _attempt in 0..3 {
        let (text, stamp) = read_list(&folder)?;
        let bookmarks = parse(&text).map_err(Refused::Malformed)?;
        let spans: Vec<std::ops::Range<usize>> = bookmarks.iter().filter(|b| b.href.as_deref().and_then(local_path).as_deref() == Some(target)).map(|b| b.span.clone()).collect();
        if spans.is_empty() {
            return Ok(0);
        }
        let shorter = without(&text, &spans);
        // What is written must read as the same list less those entries.
        if parse(&shorter).map(|left| left.len()) != Ok(bookmarks.len() - spans.len()) {
            return Err(Refused::Malformed(Malformed("entries that cannot be taken out one by one")));
        }
        let number = TEMPORARIES.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let temporary = format!(".{FILE}.{}.{number}.tmp", std::process::id());
        let written = (|| -> Result<bool, Errno> {
            let flags = OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL | OFlags::NOFOLLOW | OFlags::CLOEXEC;
            let fd = rustix::fs::openat(&folder, &temporary, flags, Mode::RUSR | Mode::WUSR)?;
            rustix::fs::fchmod(&fd, Mode::RUSR | Mode::WUSR)?;
            let mut file = std::fs::File::from(fd);
            file.write_all(shorter.as_bytes()).and_then(|()| file.sync_all()).map_err(|err| err.raw_os_error().map_or(Errno::IO, Errno::from_raw_os_error))?;
            drop(file);
            // Still the list that was read? Another program may have
            // written its own meanwhile: then that one is read again.
            if stamp_of(dir) != Some(stamp) {
                return Ok(false);
            }
            rustix::fs::renameat(&folder, &temporary, &folder, FILE)?;
            Ok(true)
        })();
        match written {
            Ok(true) => return Ok(spans.len()),
            Ok(false) => {
                let _ = rustix::fs::unlinkat(&folder, &temporary, AtFlags::empty());
            }
            Err(_) => {
                let _ = rustix::fs::unlinkat(&folder, &temporary, AtFlags::empty());
                return Err(Refused::Unreadable);
            }
        }
    }
    Err(Refused::Changing)
}

// ---------------------------------------------------------------------------
// In the shell
// ---------------------------------------------------------------------------

/// Whether this process reads the list at all: only the desktop (never
/// the lock screen or the login screen), once the settings have arrived,
/// and while Personalization > Start > "Show recently opened files" is on.
pub fn wanted(mode: ShellMode, settings_known: bool, setting: bool) -> bool {
    mode == ShellMode::Desktop && settings_known && setting
}

/// What a menu entry of a recent file does.
#[derive(Clone, Debug, PartialEq)]
pub enum Cmd {
    /// Opens the file as a click on it does.
    Open(PathBuf),
    /// Takes the file out of the shared list.
    Remove(PathBuf),
}

/// What the worker threads send back.
pub enum Msg {
    Loaded(Loaded),
    /// The list changed on disk (the watch).
    Changed,
    Removed { path: PathBuf, result: Result<usize, Refused> },
}

/// The recent files Start shows, and the reading that is under way.
#[derive(Default)]
pub struct Recent {
    pub entries: Vec<Entry>,
    /// The list as it was when `entries` were read.
    stamp: Option<Stamp>,
    /// A worker is reading; `again`: and the list changed since it began.
    loading: bool,
    again: bool,
    /// The data directory is being watched.
    watching: bool,
    /// A problem with the list was already said in the log.
    complained: Option<Refused>,
    sender: Option<Sender<Msg>>,
}

/// The session's data directory, where the list is.
fn data_dir() -> Option<PathBuf> {
    crate::agenda::data_home()
}

fn home_dir() -> Option<PathBuf> {
    std::env::var_os("HOME").map(PathBuf::from).filter(|p| p.is_absolute())
}

/// The menu of a recent file: Open, Open file location (Files with the
/// file selected, as for applications; without Files the folder's default
/// application) and Remove from list.
pub fn menu(exists: &dyn Fn(&str) -> bool, entry: &Entry) -> Vec<Item> {
    let mut items = vec![Item::new("Open", entry.kind.icons.first().copied().unwrap_or(""), MenuCmd::Recent(Cmd::Open(entry.path.clone())))];
    let location = if exists("boswas-files") {
        Some(MenuCmd::Spawn(vec!["boswas-files".into(), "--select".into(), entry.path.to_string_lossy().into_owned()]))
    } else {
        entry.path.parent().map(|folder| MenuCmd::Shell(crate::quicklinks::ShellCmd::OpenFolder(folder.to_path_buf())))
    };
    if let Some(cmd) = location {
        items.push(Item::new("Open file location", "folder-open-symbolic", cmd));
    }
    items.push(Item::separator());
    items.push(Item::new("Remove from list", "edit-delete-symbolic", MenuCmd::Recent(Cmd::Remove(entry.path.clone()))));
    items
}

/// Watches the data directory with inotify and says when the list in it
/// was written, replaced or removed (a burst of changes once); waits for
/// the directory when it is not there yet. Ends when nobody listens.
fn watch(dir: &Path, sender: &Sender<Msg>) {
    use rustix::fs::inotify::{self, CreateFlags, ReadFlags, WatchFlags};
    let flags = WatchFlags::CREATE | WatchFlags::DELETE | WatchFlags::MOVED_FROM | WatchFlags::MOVED_TO | WatchFlags::CLOSE_WRITE | WatchFlags::DELETE_SELF | WatchFlags::MOVE_SELF | WatchFlags::ONLYDIR;
    loop {
        let Ok(fd) = inotify::init(CreateFlags::CLOEXEC) else {
            return;
        };
        if inotify::add_watch(&fd, dir, flags).is_err() {
            std::thread::sleep(Duration::from_secs(30));
            if sender.send(Msg::Changed).is_err() {
                return;
            }
            continue;
        }
        let mut buffer = [std::mem::MaybeUninit::<u8>::uninit(); 4096];
        let mut reader = inotify::Reader::new(&fd, &mut buffer);
        let mut gone = false;
        while !gone {
            let mut ours = false;
            let note = |event: &inotify::Event| {
                let itself = event.events().intersects(ReadFlags::DELETE_SELF | ReadFlags::MOVE_SELF | ReadFlags::IGNORED);
                (itself, itself || event.file_name().is_some_and(|name| name.to_bytes() == FILE.as_bytes()))
            };
            match reader.next() {
                Ok(event) => (gone, ours) = note(&event),
                Err(Errno::INTR) => continue,
                Err(_) => gone = true,
            }
            // Let a burst of changes settle, then say it once.
            std::thread::sleep(Duration::from_millis(150));
            let _ = rustix::io::ioctl_fionbio(&fd, true);
            while let Ok(event) = reader.next() {
                let (itself, list) = note(&event);
                gone |= itself;
                ours |= list;
            }
            let _ = rustix::io::ioctl_fionbio(&fd, false);
            if (ours || gone) && sender.send(Msg::Changed).is_err() {
                return;
            }
        }
        std::thread::sleep(Duration::from_secs(1));
    }
}

impl Shell {
    fn recent_sender(&mut self) -> Option<Sender<Msg>> {
        if self.st.recent.sender.is_none() {
            let (sender, receiver) = channel::channel::<Msg>();
            let inserted = self.loop_handle.insert_source(receiver, |event, _, shell| {
                if let channel::Event::Msg(message) = event {
                    shell.recent_message(message);
                }
            });
            if inserted.is_err() {
                return None;
            }
            self.st.recent.sender = Some(sender);
        }
        self.st.recent.sender.clone()
    }

    fn recent_wanted(&self) -> bool {
        wanted(self.st.mode, self.st.desktop_known, self.st.desktop.start.recent_files)
    }

    /// Start shows other recent files now: its page, its search results
    /// and the keyboard's place follow.
    fn recent_changed(&mut self) {
        if self.st.flyout != Some(Flyout::Start) {
            return;
        }
        if matches!(&self.st.focus, Some(crate::action::Action::Start(crate::start::Act::RecentFile(index))) if *index >= self.st.recent.entries.len()) {
            self.st.focus = None;
        }
        self.st.start.files_changed(&self.st.apps, &self.st.usage.counts, &self.st.recent.entries);
        self.clamp_start();
        self.mark(Role::Flyout);
    }

    /// Brings the recent files up to date: at once nothing while the
    /// setting is off or this is not the desktop; else the list is read
    /// again on a worker thread. What is shown meanwhile is what was read
    /// last, unless the list on disk is no longer that one (it was cleared
    /// in Settings, say): then nothing is shown until the new one is read.
    pub fn recent_refresh(&mut self) {
        if !self.recent_wanted() {
            let shown = !self.st.recent.entries.is_empty();
            self.st.recent.entries.clear();
            self.st.recent.stamp = None;
            self.st.recent.again = false;
            if shown {
                self.recent_changed();
            }
            return;
        }
        let (Some(dir), Some(sender)) = (data_dir(), self.recent_sender()) else {
            return;
        };
        if stamp_of(&dir) != self.st.recent.stamp && !self.st.recent.entries.is_empty() {
            self.st.recent.entries.clear();
            self.recent_changed();
        }
        if !self.st.recent.watching {
            self.st.recent.watching = true;
            let (dir, sender) = (dir.clone(), sender.clone());
            let _ = std::thread::Builder::new().name("recent-watch".into()).spawn(move || watch(&dir, &sender));
        }
        if self.st.recent.loading {
            self.st.recent.again = true;
            return;
        }
        self.st.recent.loading = true;
        let spawned = std::thread::Builder::new().name("recent-files".into()).spawn(move || {
            let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64);
            let _ = sender.send(Msg::Loaded(load(&dir, home_dir().as_deref(), files::home_trash().as_deref(), now)));
        });
        if spawned.is_err() {
            self.st.recent.loading = false;
        }
    }

    pub fn recent_message(&mut self, message: Msg) {
        match message {
            Msg::Changed => {
                if self.recent_wanted() {
                    self.recent_refresh();
                }
            }
            Msg::Loaded(loaded) => {
                self.st.recent.loading = false;
                let again = std::mem::take(&mut self.st.recent.again);
                if !self.recent_wanted() {
                    // Turned off while it was read: nothing of it is kept.
                    return self.recent_refresh();
                }
                if loaded.problem != self.st.recent.complained {
                    if let Some(problem) = loaded.problem {
                        tracing::warn!("the list of recent files ({FILE}) is not shown: {}", problem.reason());
                    }
                    self.st.recent.complained = loaded.problem;
                }
                self.st.recent.stamp = loaded.stamp;
                if self.st.recent.entries != loaded.entries {
                    self.st.recent.entries = loaded.entries;
                    self.recent_changed();
                }
                if again {
                    self.recent_refresh();
                }
            }
            Msg::Removed { path, result } => {
                if let Err(problem) = result {
                    let name = path.file_name().map(|n| shown(&n.to_string_lossy())).unwrap_or_default();
                    self.notice("The file was not removed from the list", &format!("{name}: the list of recent files could not be changed ({}).", problem.reason()), None);
                }
                self.recent_refresh();
            }
        }
    }

    /// The menu of the recent file at `index` of the list.
    pub fn recent_menu(&self, index: usize) -> Vec<Item> {
        self.st.recent.entries.get(index).map(|entry| menu(&crate::quicklinks::installed, entry)).unwrap_or_default()
    }

    /// Opens the recent file at `index`.
    pub fn open_recent(&mut self, index: usize) {
        if let Some(path) = self.st.recent.entries.get(index).map(|entry| entry.path.clone()) {
            self.recent_command(Cmd::Open(path));
        }
    }

    /// Takes the recent file at `index` out of the list.
    pub fn forget_recent(&mut self, index: usize) {
        if let Some(path) = self.st.recent.entries.get(index).map(|entry| entry.path.clone()) {
            self.recent_command(Cmd::Remove(path));
        }
    }

    pub fn recent_command(&mut self, cmd: Cmd) {
        match cmd {
            Cmd::Open(path) => {
                self.close_transients();
                if std::fs::metadata(&path).is_ok_and(|meta| meta.is_file()) {
                    self.open_file(&path);
                } else {
                    let name = path.file_name().map(|n| shown(&n.to_string_lossy())).unwrap_or_default();
                    self.notice("The file is no longer there", &format!("{name} was moved, renamed or deleted."), None);
                    self.st.recent.entries.retain(|entry| entry.path != path);
                    self.recent_refresh();
                }
            }
            Cmd::Remove(path) => {
                // Gone from Start at once; the list follows on a worker.
                let before = self.st.recent.entries.len();
                self.st.recent.entries.retain(|entry| entry.path != path);
                if self.st.recent.entries.len() != before {
                    self.recent_changed();
                }
                let (Some(dir), Some(sender)) = (data_dir(), self.recent_sender()) else {
                    return;
                };
                let spawned = std::thread::Builder::new().name("recent-remove".into()).spawn(move || {
                    let result = remove(&dir, &path);
                    let _ = sender.send(Msg::Removed { path, result });
                });
                if spawned.is_err() {
                    self.recent_refresh();
                }
            }
        }
    }
}

/// Recent files for drawing tests: documents, pictures and one long name,
/// the newest first, an hour apart.
#[cfg(test)]
pub fn sample(count: usize) -> Vec<Entry> {
    const NAMES: [&str; 6] = [
        "Documents/Reports/Annual report 2026.pdf",
        "Pictures/Holiday/2026/Goa/beach.jpg",
        "Documents/notes.txt",
        "Downloads/A file with an exceptionally long name that does not fit its row.odt",
        "Music/song.flac",
        "Documents/budget.ods",
    ];
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64);
    let home = Path::new("/home/asha");
    (0..count)
        .map(|i| {
            let name = NAMES[i % NAMES.len()];
            let name = if i < NAMES.len() { name.to_owned() } else { name.replacen('/', &format!("/{i} "), 1) };
            Entry::new(home.join(name), now - 3600 * i as i64 - 120, Some(home))
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use rustix::fs::FileType;
    use std::os::unix::fs::{MetadataExt, PermissionsExt};

    /// A home with a data directory, removed afterwards.
    struct Home(PathBuf);

    impl Home {
        fn new(name: &str) -> Self {
            let root = std::env::temp_dir().join(format!("boswas-shell-recent-{name}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&root);
            std::fs::create_dir_all(root.join(".local/share")).unwrap();
            Self(std::fs::canonicalize(root).unwrap())
        }

        fn data(&self) -> PathBuf {
            self.0.join(".local/share")
        }

        fn list(&self) -> PathBuf {
            self.data().join(FILE)
        }

        fn file(&self, relative: &str) -> PathBuf {
            let path = self.0.join(relative);
            std::fs::create_dir_all(path.parent().unwrap()).unwrap();
            std::fs::write(&path, "x").unwrap();
            path
        }

        fn write_list(&self, text: &str) {
            std::fs::write(self.list(), text).unwrap();
            std::fs::set_permissions(self.list(), std::fs::Permissions::from_mode(0o600)).unwrap();
        }

        fn load(&self) -> Loaded {
            load(&self.data(), Some(&self.0), Some(&self.data().join("Trash")), NOW)
        }

        fn names(&self) -> Vec<String> {
            self.load().entries.into_iter().map(|e| e.name).collect()
        }
    }

    impl Drop for Home {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    /// 2026-12-29T12:00:00Z.
    const NOW: i64 = 1_798_545_600;

    /// A list as GLib's GBookmarkFile (GTK, Firefox) writes it.
    fn glib(bookmarks: &[String]) -> String {
        format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<xbel version=\"1.0\"\n      xmlns:bookmark=\"http://www.freedesktop.org/standards/desktop-bookmarks\"\n      xmlns:mime=\"http://www.freedesktop.org/standards/shared-mime-info\"\n>\n{}</xbel>\n",
            bookmarks.concat()
        )
    }

    /// One entry; the address is written as XML wants it (`&` as `&amp;`).
    fn bookmark(href: &str, time: &str, extra: &str) -> String {
        let href = href.replace('&', "&amp;");
        format!(
            "  <bookmark href=\"{href}\" added=\"2026-01-01T00:00:00.000000Z\" modified=\"{time}\" visited=\"{time}\">\n    <info>\n      <metadata owner=\"http://freedesktop.org\">\n        <mime:mime-type type=\"application/pdf\"/>\n        <bookmark:applications>\n          <bookmark:application name=\"Document Viewer\" exec=\"&apos;evince %u&apos;\" modified=\"{time}\" count=\"1\"/>\n        </bookmark:applications>\n{extra}      </metadata>\n    </info>\n  </bookmark>\n"
        )
    }

    fn uri(path: &Path) -> String {
        files::path_to_uri(path)
    }

    #[test]
    fn a_list_as_glib_writes_it_is_read_newest_first() {
        let home = Home::new("read");
        let report = home.file("Documents/Reports/Annual report 2026.pdf");
        let notes = home.file("Documents/notes & ideas.txt");
        let photo = home.file("Pictures/Holiday/2026/Goa/beach.jpg");
        let list = glib(&[
            bookmark(&uri(&notes), "2026-12-29T11:30:00.123456Z", ""),
            bookmark(&uri(&report), "2026-12-29T11:59:30Z", ""),
            // A time with an offset: 09:00 at +05:30 is 03:30 UTC.
            bookmark(&uri(&photo), "2026-12-28T09:00:00+05:30", ""),
        ]);
        assert!(list.contains("notes%20&amp;%20ideas.txt"), "GLib leaves the ampersand to XML");
        let bookmarks = parse(&list).unwrap();
        assert_eq!(bookmarks.len(), 3);
        assert_eq!(bookmarks[1].at, NOW - 30);
        assert_eq!(&list[bookmarks[0].span.clone()][..16], "<bookmark href=\"");
        assert!(list[bookmarks[2].span.clone()].ends_with("</bookmark>"));
        assert!(bookmarks.iter().all(|b| !b.private));
        home.write_list(&list);
        let loaded = home.load();
        assert_eq!(loaded.problem, None);
        assert!(loaded.stamp.is_some() && loaded.stamp == stamp_of(&home.data()));
        let shown: Vec<(&str, &str)> = loaded.entries.iter().map(|e| (e.name.as_str(), e.folder.as_str())).collect();
        assert_eq!(shown, [("Annual report 2026.pdf", "Documents/Reports"), ("notes & ideas.txt", "Documents"), ("beach.jpg", "Pictures/…/2026/Goa")]);
        assert_eq!(loaded.entries[0].path, report);
        assert_eq!(loaded.entries[0].kind.icons[0], "application-pdf", "the icon of its type");
        assert_eq!(loaded.entries[2].at, NOW - 86_400 - 8 * 3600 - 1800);
        // An entity in the address, and the same file named twice: once,
        // with its latest time.
        let twice = glib(&[bookmark(&uri(&notes), "2026-12-01T00:00:00Z", ""), bookmark(&uri(&report), "2026-12-02T00:00:00Z", ""), bookmark(&uri(&notes).replace('&', "%26"), "2026-12-03T00:00:00Z", "")]);
        home.write_list(&twice);
        assert_eq!(home.names(), ["notes & ideas.txt", "Annual report 2026.pdf"]);
        // No list at all, and an empty one.
        std::fs::remove_file(home.list()).unwrap();
        assert_eq!(home.load(), Loaded { entries: Vec::new(), stamp: None, problem: None });
        home.write_list(&glib(&[]));
        assert!(home.load().entries.is_empty() && home.load().problem.is_none());
        // Other writers' forms: no declaration, single quotes, a comment, an
        // empty element, a document type that only names itself.
        let other = format!("<!DOCTYPE xbel PUBLIC \"+//IDN python.org//DTD XML Bookmark Exchange Language 1.0//EN//XML\" \"http://www.python.org/topics/xml/dtds/xbel-1.0.dtd\">\n<xbel version='1.0'><!-- recent --><bookmark href='{}' visited='2026-12-29T10:00:00Z'/><folder><title>Old &amp; new</title><bookmark href='{}'><title><![CDATA[a < b]]></title></bookmark></folder></xbel>", uri(&report), uri(&photo));
        home.write_list(&other);
        assert_eq!(home.names(), ["Annual report 2026.pdf", "beach.jpg"], "a file without a time comes last");
    }

    #[test]
    fn what_settings_clears_the_list_to_reads_as_empty() {
        // Control Center's "Clear activity history" replaces the list with
        // this (boswas_control_center/userfiles.py, EMPTY_RECENT).
        let cleared = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<xbel version=\"1.0\"\n      xmlns:bookmark=\"http://www.freedesktop.org/standards/desktop-bookmarks\"\n      xmlns:mime=\"http://www.freedesktop.org/standards/shared-mime-info\"\n></xbel>\n";
        assert_eq!(parse(cleared), Ok(Vec::new()));
        let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../boswas-control-center/boswas_control_center/userfiles.py");
        let python = std::fs::read_to_string(source).expect("Control Center is in the repository");
        assert!(python.contains(&format!("RECENT_FILE = \"{FILE}\"")), "Settings clears another file than Start reads");
        assert_eq!(MAX_BYTES, 16 * 1024 * 1024);
        assert!(python.contains("MAX_RECENT = 16 * 1024 * 1024"), "Settings counts a list of another size than Start reads");
        // The literal there, line by line, is the text above.
        for line in cleared.lines() {
            assert!(python.contains(&line.replace('"', "\\\"")) || python.contains(line), "EMPTY_RECENT changed: {line}");
        }
        // And in a home: a list with entries, cleared, shows nothing and has
        // another stamp, which is what empties an open Start at once.
        let home = Home::new("cleared");
        let file = home.file("Documents/a.txt");
        home.write_list(&glib(&[bookmark(&uri(&file), "2026-12-29T11:00:00Z", "")]));
        let before = home.load();
        assert_eq!(before.entries.len(), 1);
        let replacement = home.data().join("new");
        std::fs::write(&replacement, cleared).unwrap();
        std::fs::rename(&replacement, home.list()).unwrap();
        assert_ne!(stamp_of(&home.data()), before.stamp);
        assert!(home.load().entries.is_empty());
    }

    #[test]
    fn a_list_that_is_not_well_formed_shows_nothing() {
        let good = bookmark("file:///tmp/a.txt", "2026-12-29T11:00:00Z", "");
        let cases: [(&str, String); 22] = [
            ("empty", String::new()),
            ("not XML", "recently used".into()),
            ("another root", "<bookmarks/>".into()),
            ("unfinished", format!("<xbel>{good}")),
            ("an unfinished bookmark", "<xbel><bookmark href=\"file:///tmp/a\"></xbel>".into()),
            ("crossed tags", "<xbel><bookmark href=\"file:///tmp/a\"><info></bookmark></info></xbel>".into()),
            ("an end tag too many", format!("<xbel>{good}</xbel></xbel>")),
            ("two lists", format!("<xbel>{good}</xbel><xbel>{good}</xbel>")),
            ("text after the list", format!("<xbel>{good}</xbel>and more")),
            ("text before the list", format!("recent <xbel>{good}</xbel>")),
            ("a bookmark in a bookmark", "<xbel><bookmark href=\"file:///tmp/a\"><bookmark href=\"file:///tmp/b\"/></bookmark></xbel>".into()),
            ("an attribute without quotes", "<xbel><bookmark href=file:///tmp/a/></xbel>".into()),
            ("an attribute without a value", "<xbel><bookmark href/></xbel>".into()),
            ("an attribute twice", "<xbel><bookmark href=\"file:///tmp/a\" href=\"file:///tmp/b\"/></xbel>".into()),
            ("attributes that touch", "<xbel><bookmark href=\"file:///tmp/a\"visited=\"x\"/></xbel>".into()),
            ("an unfinished attribute", "<xbel><bookmark href=\"file:///tmp/a/></xbel>".into()),
            ("a tag in an attribute", "<xbel><bookmark href=\"<x>\"/></xbel>".into()),
            ("an unfinished comment", format!("<xbel><!-- {good}</xbel>")),
            ("an entity of its own", "<xbel><bookmark href=\"file:///tmp/&home;\"/></xbel>".into()),
            ("an unfinished reference", "<xbel><bookmark href=\"file:///tmp/a&amp\"/></xbel>".into()),
            ("a reference to nothing", "<xbel><bookmark href=\"file:///tmp/&#xD800;\"/></xbel>".into()),
            ("another encoding", format!("<?xml version=\"1.0\" encoding=\"ISO-8859-1\"?><xbel>{good}</xbel>")),
        ];
        for (what, text) in &cases {
            assert!(parse(text).is_err(), "{what}: {:?}", parse(text));
        }
        // Entities are never expanded: a document type that declares any
        // is refused whole (the "billion laughs"), also behind a name that
        // holds a `>`.
        let laughs = format!("<?xml version=\"1.0\"?>\n<!DOCTYPE xbel [\n<!ENTITY a \"ha\">\n<!ENTITY b \"&a;&a;&a;&a;&a;&a;&a;&a;\">\n<!ENTITY c \"&b;&b;&b;&b;&b;&b;&b;&b;\">\n]>\n<xbel><bookmark href=\"file:///tmp/&c;\"/>{good}</xbel>");
        assert_eq!(parse(&laughs), Err(Malformed("a document type with declarations of its own")));
        assert!(parse(&format!("<!DOCTYPE xbel SYSTEM \"a>b\" [<!ENTITY x SYSTEM \"file:///etc/passwd\">]><xbel>{good}</xbel>")).is_err());
        assert!(parse(&format!("<xbel><!DOCTYPE xbel>{good}</xbel>")).is_err());
        assert!(parse("<!DOCTYPE xbel").is_err());
        // The same in a home: nothing is shown, and the reason is kept.
        let home = Home::new("malformed");
        let file = home.file("a.txt");
        home.write_list(&format!("<xbel>{}", bookmark(&uri(&file), "2026-12-29T11:00:00Z", "")));
        let loaded = home.load();
        assert!(loaded.entries.is_empty());
        assert_eq!(loaded.problem, Some(Refused::Malformed(Malformed("an unfinished list"))));
        std::fs::write(home.list(), [b'<', b'x', b'b', b'e', b'l', b'>', 0xff, 0xfe, b'<', b'/', b'x', b'b', b'e', b'l', b'>']).unwrap();
        assert_eq!(home.load().problem, Some(Refused::Malformed(Malformed("text that is not UTF-8"))));
        // What XML itself defines is read.
        let fine = parse("\u{feff}<?xml version=\"1.0\" encoding='utf-8'?><xbel><bookmark href=\"file:///tmp/R&amp;D%20&#x41;&#66;&lt;&gt;&quot;&apos;.txt\"/></xbel>").unwrap();
        assert_eq!(fine[0].href.as_deref(), Some("file:///tmp/R&D%20AB<>\"'.txt"));
    }

    #[test]
    fn a_huge_list_is_not_used() {
        // More entries than any real list has.
        let many = format!("<xbel>{}</xbel>", "<bookmark href=\"file:///tmp/a\"/>".repeat(MAX_BOOKMARKS + 1));
        assert_eq!(parse(&many), Err(Malformed("too many entries")));
        assert_eq!(parse(&format!("<xbel>{}</xbel>", "<bookmark href=\"file:///tmp/a\"/>".repeat(MAX_BOOKMARKS))).map(|b| b.len()), Ok(MAX_BOOKMARKS));
        // Nesting, attributes and addresses without end.
        let deep = format!("<xbel>{}{}</xbel>", "<folder>".repeat(MAX_DEPTH), "</folder>".repeat(MAX_DEPTH));
        assert_eq!(parse(&deep), Err(Malformed("elements nested too deeply")));
        let attributes: String = (0..=MAX_ATTRIBUTES).map(|i| format!(" a{i}=\"x\"")).collect();
        assert!(parse(&format!("<xbel><bookmark{attributes}/></xbel>")).is_err());
        let long = parse(&format!("<xbel><bookmark href=\"file:///tmp/{}\"/></xbel>", "a".repeat(MAX_HREF))).unwrap();
        assert_eq!(long[0].href, None, "an address longer than any path is not kept");
        // A file larger than the limit is not read at all (a sparse file:
        // nothing of it is on disk), and nothing is taken out of it.
        let home = Home::new("huge");
        let file = std::fs::File::create(home.list()).unwrap();
        file.set_len(MAX_BYTES + 1).unwrap();
        let started = std::time::Instant::now();
        let loaded = home.load();
        assert!(loaded.entries.is_empty());
        assert_eq!(loaded.problem, Some(Refused::TooLarge));
        assert_eq!(remove(&home.data(), Path::new("/tmp/a")), Err(Refused::TooLarge));
        assert!(started.elapsed() < Duration::from_secs(2), "{:?}", started.elapsed());
        // Many files in a good list: the newest only, and no more look-ups
        // than the limit.
        let files: Vec<PathBuf> = (0..MAX_CANDIDATES + 30).map(|i| home.file(&format!("Documents/file {i:03}.txt"))).collect();
        let list: Vec<String> = files.iter().enumerate().map(|(i, path)| bookmark(&uri(path), &format!("2026-12-{:02}T10:{:02}:00Z", 1 + i / 60, i % 60), "")).collect();
        home.write_list(&glib(&list));
        let loaded = home.load();
        assert_eq!(loaded.entries.len(), MAX_ENTRIES);
        assert_eq!(loaded.entries[0].name, format!("file {:03}.txt", files.len() - 1));
        let bookmarks = parse(&glib(&list)).unwrap();
        assert_eq!(candidates(&bookmarks, None, NOW).len(), MAX_CANDIDATES);
        // With the newest all gone, nothing older is looked for beyond the limit.
        for path in files.iter().rev().take(MAX_CANDIDATES) {
            std::fs::remove_file(path).unwrap();
        }
        assert!(home.load().entries.is_empty());
    }

    #[test]
    fn only_addresses_of_local_files_are_taken() {
        let path = |href: &str| local_path(href).map(|p| p.to_string_lossy().into_owned());
        assert_eq!(path("file:///home/asha/Documents/a%20b.txt").as_deref(), Some("/home/asha/Documents/a b.txt"));
        assert_eq!(path("file://localhost/home/asha/a.txt").as_deref(), Some("/home/asha/a.txt"));
        assert_eq!(path("FILE:///home/asha/a.txt").as_deref(), Some("/home/asha/a.txt"));
        assert_eq!(path("file:/home/asha/a.txt").as_deref(), Some("/home/asha/a.txt"));
        assert_eq!(path("file:///home//asha/./a.txt").as_deref(), Some("/home/asha/a.txt"), "normalised");
        assert_eq!(path("file:///home/asha/%C3%BC%2Fx").as_deref(), Some("/home/asha/ü/x"));
        let refused = [
            "", "file:", "file://", "file:///", "/home/asha/a.txt", "home/asha/a.txt", "file:home/asha/a.txt",
            "http://example.org/a.txt", "https://example.org/a.txt", "smb://server/share/a.txt", "sftp://host/home/a",
            "trash:///a.txt", "recent:///a.txt", "computer:///", "javascript:alert(1)", "data:text/plain,x",
            // Another computer.
            "file://server/share/a.txt", "file://example.org/etc/passwd", "file://localhost.evil.example/a",
            // Up and out.
            "file:///home/asha/../../etc/passwd", "file:///home/asha/%2E%2E/x", "file:///..",
            // Not plainly one path.
            "file:///home/asha/a.txt?x=1", "file:///home/asha/a.txt#top", "file:///home/asha/a%00.txt", "file:///home/asha/%zz",
            "file:///home/asha/%4", "file:///home/asha/%", "file:///home/asha/%+f",
        ];
        for href in refused {
            assert_eq!(path(href), None, "{href:?}");
        }
        assert_eq!(path(&format!("file:///{}", "a/".repeat(4000))), None, "longer than a path can be");
        // Hidden files and folders, and the Trash wherever it is.
        let trash = Path::new("/data/share/Trash");
        for (file, shown) in [
            ("/home/asha/Documents/a.txt", true),
            ("/home/asha/.bashrc", false),
            ("/home/asha/.config/app/settings.ini", false),
            ("/home/asha/Documents/.drafts/a.txt", false),
            ("/home/asha/.local/share/Trash/files/a.txt", false),
            ("/media/usb/.Trash-1000/files/a.txt", false),
            ("/data/share/Trash/files/a.txt", false),
            ("/data/share/Trashcan/a.txt", true),
        ] {
            assert_eq!(listed(Path::new(file), Some(trash)), shown, "{file}");
        }
    }

    #[test]
    fn hostile_private_and_missing_entries_are_left_out() {
        let home = Home::new("left-out");
        let shown = home.file("Documents/shown.txt");
        let private = home.file("Documents/private.txt");
        let flagged = home.file("Documents/flagged.txt");
        let hidden = home.file(".secrets/hidden.txt");
        let dotfile = home.file("Documents/.hidden.txt");
        let trashed = home.file(".local/share/Trash/files/trashed.txt");
        let gone = home.0.join("Documents/gone.txt");
        let folder = home.0.join("Documents");
        // A link to a file may be listed; one that leads into a hidden
        // folder or to nothing may not.
        std::os::unix::fs::symlink(&shown, home.0.join("Documents/link.txt")).unwrap();
        std::os::unix::fs::symlink(home.0.join(".secrets"), home.0.join("Documents/door")).unwrap();
        std::os::unix::fs::symlink(home.0.join("nowhere"), home.0.join("Documents/dangling.txt")).unwrap();
        // A named pipe is no file to open (and is not waited for).
        let pipe = home.0.join("Documents/pipe");
        rustix::fs::mknodat(rustix::fs::CWD, &pipe, FileType::Fifo, Mode::RUSR | Mode::WUSR, 0).unwrap();
        let time = "2026-12-29T11:00:00Z";
        let list = glib(&[
            bookmark(&uri(&shown), time, ""),
            bookmark(&uri(&private), time, "        <bookmark:private/>\n"),
            format!("  <bookmark href=\"{}\" visited=\"{time}\" bookmark:private=\"true\"/>\n", uri(&flagged)),
            bookmark(&uri(&hidden), time, ""),
            bookmark(&uri(&dotfile), time, ""),
            bookmark(&uri(&trashed), time, ""),
            bookmark(&uri(&gone), time, ""),
            bookmark(&uri(&folder), time, ""),
            bookmark(&uri(&home.0.join("Documents/link.txt")), time, ""),
            bookmark(&uri(&home.0.join("Documents/door/hidden.txt")), time, ""),
            bookmark(&uri(&home.0.join("Documents/dangling.txt")), time, ""),
            bookmark(&uri(&pipe), time, ""),
            bookmark("https://example.org/Documents/web.txt", time, ""),
            bookmark("file://fileserver/Documents/remote.txt", time, ""),
            bookmark(&format!("{}/../Documents/shown.txt", uri(&home.0)), time, ""),
            bookmark("file:///etc/../etc/passwd", time, ""),
            bookmark("file:///proc/self/environ%00", time, ""),
            "  <bookmark added=\"2026-12-29T11:00:00Z\"/>\n".to_owned(),
        ]);
        let bookmarks = parse(&list).unwrap();
        assert_eq!(bookmarks.iter().filter(|b| b.private).count(), 2, "the element and the attribute");
        home.write_list(&list);
        let started = std::time::Instant::now();
        assert_eq!(home.names(), ["shown.txt", "link.txt"]);
        assert!(started.elapsed() < Duration::from_secs(2), "nothing waits for the pipe");
        // A private flag that plainly says no is none.
        assert!(!parse("<xbel><bookmark href=\"file:///a\" private=\"no\"/></xbel>").unwrap()[0].private);
        assert!(parse("<xbel><bookmark href=\"file:///a\" private=\"\"/></xbel>").unwrap()[0].private);
        // A time in the future does not put a file first for good.
        let later = home.file("Documents/later.txt");
        home.write_list(&glib(&[bookmark(&uri(&later), "2099-01-01T00:00:00Z", ""), bookmark(&uri(&shown), "2026-12-29T11:59:59Z", "")]));
        let entries = home.load().entries;
        assert_eq!((entries[0].name.as_str(), entries[0].at), ("later.txt", NOW));
        // Names are shown without control characters.
        let odd = home.file("Documents/line\nbreak\u{7}.txt");
        home.write_list(&glib(&[bookmark(&uri(&odd), time, "")]));
        assert_eq!(home.names(), ["line break .txt"]);
    }

    #[test]
    fn the_list_itself_must_be_the_persons_own_regular_file() {
        let home = Home::new("own");
        let file = home.file("Documents/a.txt");
        let text = glib(&[bookmark(&uri(&file), "2026-12-29T11:00:00Z", "")]);
        // A symbolic link in its place is not followed, to read or to write.
        let elsewhere = home.0.join("elsewhere.xbel");
        std::fs::write(&elsewhere, &text).unwrap();
        std::os::unix::fs::symlink(&elsewhere, home.list()).unwrap();
        let loaded = home.load();
        assert!(loaded.entries.is_empty());
        assert_eq!(loaded.problem, Some(Refused::NotOurs));
        assert_eq!(stamp_of(&home.data()), None);
        assert_eq!(remove(&home.data(), &file), Err(Refused::NotOurs));
        assert_eq!(std::fs::read_to_string(&elsewhere).unwrap(), text, "what the link points to is untouched");
        assert!(std::fs::symlink_metadata(home.list()).unwrap().file_type().is_symlink());
        // A folder or a pipe in its place.
        std::fs::remove_file(home.list()).unwrap();
        std::fs::create_dir(home.list()).unwrap();
        assert_eq!(home.load().problem, Some(Refused::NotOurs));
        std::fs::remove_dir(home.list()).unwrap();
        rustix::fs::mknodat(rustix::fs::CWD, home.list(), FileType::Fifo, Mode::RUSR | Mode::WUSR, 0).unwrap();
        let started = std::time::Instant::now();
        assert_eq!(home.load().problem, Some(Refused::NotOurs));
        assert_eq!(remove(&home.data(), &file), Err(Refused::NotOurs));
        assert!(started.elapsed() < Duration::from_secs(2), "a pipe is not waited for");
        std::fs::remove_file(home.list()).unwrap();
        // Somebody else's file (only root can make one).
        home.write_list(&text);
        assert_eq!(home.load().entries.len(), 1);
        if rustix::process::geteuid().is_root() {
            std::os::unix::fs::chown(home.list(), Some(12345), None).unwrap();
            assert_eq!(home.load().problem, Some(Refused::NotOurs));
            assert_eq!(remove(&home.data(), &file), Err(Refused::NotOurs));
        }
        // No data directory at all.
        let nowhere = home.0.join("no/such/dir");
        assert_eq!(load(&nowhere, None, None, NOW), Loaded { entries: Vec::new(), stamp: None, problem: None });
        assert_eq!(remove(&nowhere, &file), Err(Refused::Missing));
    }

    #[test]
    fn removing_takes_one_file_out_and_leaves_the_rest_byte_for_byte() {
        let home = Home::new("remove");
        let (a, b, c) = (home.file("Documents/a.txt"), home.file("Documents/b & c.txt"), home.file("Pictures/c.png"));
        let entries = [
            bookmark(&uri(&a), "2026-12-29T11:00:00Z", ""),
            bookmark(&uri(&b), "2026-12-29T10:00:00Z", "        <bookmark:private/>\n"),
            bookmark(&uri(&c), "2026-12-29T09:00:00Z", ""),
            // The same file once more, as another program wrote it.
            format!("  <bookmark href='file://localhost{}' visited='2026-12-01T00:00:00Z'/>\n", a.display()),
        ];
        let text = glib(&entries);
        home.write_list(&text);
        std::fs::set_permissions(home.list(), std::fs::Permissions::from_mode(0o644)).unwrap();
        let inode = std::fs::metadata(home.list()).unwrap().ino();
        assert_eq!(remove(&home.data(), &a), Ok(2), "every entry of the file");
        let after = std::fs::read_to_string(home.list()).unwrap();
        assert_eq!(after, glib(&[entries[1].clone(), entries[2].clone()]), "the other entries and the frame, as they were");
        let meta = std::fs::metadata(home.list()).unwrap();
        assert_ne!(meta.ino(), inode, "a new file took its place: no reader saw half a list");
        assert_eq!(meta.mode() & 0o7777, 0o600);
        let left: Vec<String> = std::fs::read_dir(home.data()).unwrap().flatten().map(|e| e.file_name().to_string_lossy().into_owned()).collect();
        assert_eq!(left, [FILE], "no temporary file stays");
        assert_eq!(home.names(), ["c.png"], "the private entry is still there, and still not shown");
        assert!(a.is_file(), "the file itself is not touched");
        // A file that is not in the list: nothing is written.
        let inode = meta.ino();
        assert_eq!(remove(&home.data(), &home.0.join("Documents/never.txt")), Ok(0));
        assert_eq!(remove(&home.data(), &a), Ok(0));
        assert_eq!(std::fs::metadata(home.list()).unwrap().ino(), inode);
        // The last one: an empty list stays.
        assert_eq!(remove(&home.data(), &c), Ok(1));
        assert_eq!(remove(&home.data(), &b), Ok(1));
        assert_eq!(std::fs::read_to_string(home.list()).unwrap(), glib(&[]));
        // Entries on one line: only the entry goes.
        home.write_list(&format!("<xbel><bookmark href=\"{}\"/><bookmark href=\"{}\"/> <bookmark href=\"{0}\"/></xbel>", uri(&a), uri(&c)));
        assert_eq!(remove(&home.data(), &a), Ok(2));
        assert_eq!(std::fs::read_to_string(home.list()).unwrap(), format!("<xbel><bookmark href=\"{}\"/> </xbel>", uri(&c)));
        // A list that is not well formed is not rewritten.
        let broken = format!("<xbel>{}", bookmark(&uri(&a), "2026-12-29T11:00:00Z", ""));
        home.write_list(&broken);
        assert_eq!(remove(&home.data(), &a), Err(Refused::Malformed(Malformed("an unfinished list"))));
        assert_eq!(std::fs::read_to_string(home.list()).unwrap(), broken);
        // A temporary name that is taken (a link someone put there) is not
        // written through.
        home.write_list(&glib(&[bookmark(&uri(&a), "2026-12-29T11:00:00Z", "")]));
        let victim = home.file("victim.txt");
        let number = TEMPORARIES.load(std::sync::atomic::Ordering::Relaxed);
        for n in number..number + 64 {
            std::os::unix::fs::symlink(&victim, home.data().join(format!(".{FILE}.{}.{n}.tmp", std::process::id()))).unwrap();
        }
        assert_eq!(remove(&home.data(), &a), Err(Refused::Unreadable));
        assert_eq!(std::fs::read_to_string(&victim).unwrap(), "x");
        assert_eq!(home.names(), ["a.txt"], "the list is as it was");
    }

    #[test]
    fn folders_and_times_are_said_shortly() {
        let home = Path::new("/home/asha");
        let folder = |path: &str| short_folder(Path::new(path), Some(home));
        assert_eq!(folder("/home/asha"), "Home");
        assert_eq!(folder("/home/asha/Documents"), "Documents");
        assert_eq!(folder("/home/asha/Documents/Reports/2026"), "Documents/Reports/2026");
        assert_eq!(folder("/home/asha/Documents/Reports/2026/Q4/Drafts"), "Documents/…/Q4/Drafts");
        assert_eq!(folder("/media/usb/Projects"), "/media/usb/Projects");
        assert_eq!(folder("/"), "/");
        assert_eq!(folder("/home/ashabel/x"), "/home/ashabel/x", "another home is not this one");
        assert_eq!(short_folder(Path::new("/home/asha/Documents"), None), "/home/asha/Documents");
        // Times, read at noon on 29 December 2026.
        let now = chrono::DateTime::from_timestamp(NOW, 0).unwrap();
        let when = |ago: i64| when_text(&now, NOW - ago);
        assert_eq!(when(0), "Just now");
        assert_eq!(when(59), "Just now");
        assert_eq!(when(60), "1 minute ago");
        assert_eq!(when(45 * 60), "45 minutes ago");
        assert_eq!(when(3600), "1 hour ago");
        assert_eq!(when(11 * 3600), "11 hours ago");
        assert_eq!(when(13 * 3600), "Yesterday", "23:00 the day before");
        assert_eq!(when(36 * 3600), "Yesterday");
        assert_eq!(when(3 * 86_400), "3 days ago");
        assert_eq!(when(6 * 86_400 + 3600), "6 days ago");
        assert_eq!(when(7 * 86_400), "22 December 2026");
        assert_eq!(when(400 * 86_400), "24 November 2025");
        assert_eq!(when_text(&now, 0), "", "the list did not say");
        assert_eq!(when_text(&now, NOW + 500), "Just now", "a clock that runs ahead");
        // Late in the evening, something opened after midnight the night
        // before last reads by the calendar, in the reader's zone.
        let ist = chrono::FixedOffset::east_opt(5 * 3600 + 1800).unwrap();
        let evening = chrono::DateTime::from_timestamp(NOW + 6 * 3600, 0).unwrap().with_timezone(&ist);
        assert_eq!(when_text(&evening, NOW + 6 * 3600 - 20 * 3600), "20 hours ago", "03:30 the same day");
        assert_eq!(when_text(&evening, NOW + 6 * 3600 - 30 * 3600), "Yesterday");
    }

    #[test]
    fn only_the_desktop_with_the_setting_on_reads_the_list() {
        assert!(wanted(ShellMode::Desktop, true, true));
        assert!(!wanted(ShellMode::Desktop, true, false), "turned off in Settings");
        assert!(!wanted(ShellMode::Desktop, false, true), "before the settings are known");
        for mode in [ShellMode::Lock, ShellMode::Greeter] {
            for (known, setting) in [(true, true), (false, true), (true, false)] {
                assert!(!wanted(mode, known, setting), "{mode:?} never reads it");
            }
        }
        // The state the lock screen and the login screen start with holds
        // nothing, and nothing but `recent_refresh` (which asks `wanted`)
        // fills it.
        let recent = Recent::default();
        assert!(recent.entries.is_empty() && recent.stamp.is_none() && !recent.watching && !recent.loading);
    }

    #[test]
    fn the_menu_of_a_file_opens_shows_its_folder_and_removes() {
        let entry = Entry::new(PathBuf::from("/home/asha/Documents/report.pdf"), NOW, Some(Path::new("/home/asha")));
        let labels = |items: &[Item]| items.iter().map(|i| if i.separator { "-".to_owned() } else { i.label.clone() }).collect::<Vec<_>>();
        let items = menu(&|_: &str| true, &entry);
        assert_eq!(labels(&items), ["Open", "Open file location", "-", "Remove from list"]);
        assert_eq!(items[0].cmd, MenuCmd::Recent(Cmd::Open(entry.path.clone())));
        assert_eq!(items[1].cmd, MenuCmd::Spawn(vec!["boswas-files".into(), "--select".into(), "/home/asha/Documents/report.pdf".into()]), "Files, as for applications");
        assert_eq!(items[3].cmd, MenuCmd::Recent(Cmd::Remove(entry.path.clone())));
        let without_files = menu(&|_: &str| false, &entry);
        assert_eq!(without_files[1].cmd, MenuCmd::Shell(crate::quicklinks::ShellCmd::OpenFolder("/home/asha/Documents".into())));
        // No entry starts a program named by the list: the file is always an argument.
        for item in &items {
            if let MenuCmd::Spawn(argv) = &item.cmd {
                assert_eq!(argv[0], "boswas-files");
            }
        }
    }
}
