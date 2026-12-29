//! The notification centre across a restart of the shell.
//!
//! The notification server lives in the shell (ADR-0035) and the compositor
//! starts the shell again when it ends. Without this module a shell that
//! ended took the notification centre with it, and the ids applications
//! still held meant nothing to the new server, or meant another
//! application's notification.
//!
//! The desktop shell keeps what the centre holds in
//! `$XDG_RUNTIME_DIR/boswas/notifications.json`: memory, not a disk, readable
//! by the person only (mode 0600), gone when their last session ends and at
//! every restart of the computer. Where the runtime directory is not memory
//! (logind's is a tmpfs) nothing is kept at all, so notifications are still
//! never written to a disk. A shell that starts reads the file back:
//!
//! * the centre shows what it held, with the times; nothing pops up again;
//! * the notification service is told the ids that were open and the next
//!   id ([`boswas_services::RestoredNotifications`]), so a button still
//!   reaches the application, the application can still close or replace
//!   what it sent, and no id is handed out twice;
//! * a notification whose sender can no longer be told (it expired there)
//!   comes back without its buttons.
//!
//! What is kept: at most [`MAX_NOTES`] notifications and [`MAX_BYTES`], the
//! newest first when that is not enough; never a transient notification
//! (the centre does not hold those), never a picture (only the icon's name
//! or path, as the centre holds it). With them: how many had not been
//! looked at, and that do not disturb was on (it stays on; the setting and
//! the schedule act as at any start). A notification is carried across at
//! most [`MAX_RESTARTS`] restarts, so nothing in the file can keep a shell
//! from starting for good.
//!
//! The file is the person's own, but it is read as untrusted input: only a
//! regular file of theirs with mode 0600, opened without following a link,
//! of this version, of this sign-in ([`session_token`]) and within every
//! limit the notification service itself keeps. Anything else is ignored as
//! a whole and removed. It is written beside itself and renamed.
//!
//! The lock screen and the login screen are other processes of this
//! program; they never open the file.

use std::{
    io::{Read, Write},
    os::fd::OwnedFd,
    path::{Path, PathBuf},
    time::{Duration, Instant},
};

use boswas_services::{Notification, OpenNotification, RestoredNotifications, Urgency};
use rustix::{
    fs::{AtFlags, FileType, Mode, OFlags},
    io::Errno,
};
use serde::{Deserialize, Serialize};

/// The folder in the runtime directory, and the file in it.
pub const DIR: &str = "boswas";
pub const FILE: &str = "notifications.json";
const VERSION: u32 = 1;

/// Notifications kept: what the centre holds.
pub const MAX_NOTES: usize = crate::notify::MAX_HISTORY;
/// The largest file written or read.
pub const MAX_BYTES: usize = 1024 * 1024;
/// Room left for everything in the file that is not a notification.
const HEADER_ROOM: usize = 1024;
/// Restarts of the shell a notification is carried across.
pub const MAX_RESTARTS: u8 = 3;
/// The notification service's ids are below this (what it takes over at a
/// restart, too); the shell's own notifications count down from the top
/// of the range to it.
pub const SERVICE_IDS: u32 = boswas_services::RESTORED_ID_LIMIT;
/// Ids skipped at every restart: the service may have handed out a few
/// that never reached the file.
pub const ID_GAP: u32 = 1024;
/// Files behind the shell's own notifications that are remembered.
pub const MAX_FILES: usize = 32;
/// The shortest time between two writes while notifications keep changing
/// (a progress bar).
const WRITE_INTERVAL: Duration = Duration::from_millis(250);

// What the notification service lets through (boswas-services,
// notifications.rs): nothing beyond it is read back.
const APP_NAME: usize = 128;
const SUMMARY: usize = 256;
const BODY: usize = 4096;
const LABEL: usize = 128;
const ACTIONS: usize = 16;
const KEY_BYTES: usize = 1024;
const ICON_BYTES: usize = 4096;
const ICON_NAME: usize = 256;
const ENTRY: usize = 256;
const PATH_BYTES: usize = 4096;
const SESSION_BYTES: usize = 64;

/// One notification of the centre, with what the shell knows beyond what
/// it shows.
#[derive(Clone, Debug, PartialEq)]
pub struct Kept {
    pub note: Notification,
    /// Its sender can still be told of an action; for one of the shell's
    /// own, its actions can still be carried out.
    pub open: bool,
    /// The file behind one of the shell's own notifications.
    pub file: Option<PathBuf>,
    /// Restarts of the shell it has been carried across.
    pub restarts: u8,
}

/// What the centre holds, as it is kept.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Snapshot {
    /// The id the notification service gives next, as far as the shell saw.
    pub next_id: u32,
    /// The id the shell's next own notification gets.
    pub next_own_id: u32,
    pub unread: usize,
    pub dnd: bool,
    /// Oldest first, as the centre holds them.
    pub notes: Vec<Kept>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Document {
    version: u32,
    session: String,
    next_id: u32,
    next_own_id: u32,
    unread: u32,
    dnd: bool,
    notes: Vec<Entry>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    id: u32,
    app: String,
    icon: String,
    entry: Option<String>,
    summary: String,
    body: String,
    actions: Vec<(String, String)>,
    urgency: u8,
    timeout_ms: Option<u32>,
    progress: Option<u8>,
    time: u64,
    open: bool,
    file: Option<String>,
    restarts: u8,
}

/// Text as the notification service hands it on: within `max` characters,
/// without control characters (a line break only when `multiline`) and
/// without the characters that turn the direction of text around.
fn plain(text: &str, max: usize, multiline: bool) -> bool {
    text.chars().count() <= max
        && text.chars().all(|ch| match ch {
            '\n' => multiline,
            '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}' => false,
            ch => !ch.is_control(),
        })
}

/// An icon as the service takes it: none, an absolute path or an icon name.
fn icon_ok(icon: &str) -> bool {
    if icon.is_empty() {
        return true;
    }
    if icon.starts_with('/') {
        return icon.len() <= ICON_BYTES && !icon.chars().any(char::is_control);
    }
    icon.len() <= ICON_NAME && icon.chars().all(|ch| ch.is_ascii_alphanumeric() || matches!(ch, '-' | '_' | '.' | '+'))
}

fn entry_ok(entry: &Entry) -> bool {
    let own = entry.id >= SERVICE_IDS;
    entry.id != 0
        && plain(&entry.app, APP_NAME, false)
        && icon_ok(&entry.icon)
        && entry.entry.as_deref().is_none_or(|e| !e.is_empty() && !e.contains('/') && plain(e, ENTRY, false))
        && plain(&entry.summary, SUMMARY, false)
        && plain(&entry.body, BODY, true)
        && entry.actions.len() <= ACTIONS
        && entry.actions.iter().all(|(key, label)| !key.is_empty() && key.len() <= KEY_BYTES && plain(label, LABEL, false))
        && entry.urgency <= 2
        && entry.progress.is_none_or(|value| value <= 100)
        && entry.restarts <= MAX_RESTARTS
        // Only the shell's own notifications have a file behind them.
        && entry.file.as_deref().is_none_or(|file| own && file.starts_with('/') && file.len() <= PATH_BYTES && !file.contains('\0'))
}

fn document_ok(doc: &Document, session: &str) -> bool {
    let mut ids: Vec<u32> = doc.notes.iter().map(|entry| entry.id).collect();
    ids.sort_unstable();
    let unique = ids.windows(2).all(|pair| pair[0] != pair[1]);
    doc.version == VERSION
        && !session.is_empty()
        && session.len() <= SESSION_BYTES
        && doc.session == session
        && (1..SERVICE_IDS - ID_GAP).contains(&doc.next_id)
        && doc.next_own_id >= SERVICE_IDS
        && doc.unread as usize <= MAX_NOTES
        && doc.notes.len() <= MAX_NOTES
        && unique
        && doc.notes.iter().all(|entry| {
            // An id of the service was handed out before the next one; one
            // of the shell's own lies above its next (they count down, and
            // stay at the lowest once it is reached).
            let numbered = if entry.id < SERVICE_IDS { entry.id < doc.next_id } else { entry.id > doc.next_own_id || doc.next_own_id == SERVICE_IDS };
            numbered && entry_ok(entry)
        })
}

fn entry_of(kept: &Kept) -> Option<Entry> {
    let note = &kept.note;
    if note.transient {
        return None;
    }
    let entry = Entry {
        id: note.id,
        app: note.app_name.clone(),
        icon: note.app_icon.clone(),
        entry: note.desktop_entry.clone(),
        summary: note.summary.clone(),
        body: note.body.clone(),
        actions: note.actions.clone(),
        urgency: match note.urgency {
            Urgency::Low => 0,
            Urgency::Normal => 1,
            Urgency::Critical => 2,
        },
        timeout_ms: note.timeout_ms,
        progress: note.progress,
        time: note.time,
        open: kept.open,
        // A path that is not text cannot be written: the notification is
        // kept without it, and comes back without its buttons.
        file: kept.file.as_deref().and_then(Path::to_str).map(str::to_owned),
        restarts: kept.restarts,
    };
    entry_ok(&entry).then_some(entry)
}

fn kept_of(entry: Entry) -> Kept {
    Kept {
        open: entry.open,
        file: entry.file.map(PathBuf::from),
        restarts: entry.restarts,
        note: Notification {
            id: entry.id,
            app_name: entry.app,
            app_icon: entry.icon,
            desktop_entry: entry.entry,
            summary: entry.summary,
            body: entry.body,
            actions: entry.actions,
            urgency: match entry.urgency {
                0 => Urgency::Low,
                2 => Urgency::Critical,
                _ => Urgency::Normal,
            },
            timeout_ms: entry.timeout_ms,
            transient: false,
            progress: entry.progress,
            time: entry.time,
            replaces_existing: false,
        },
    }
}

/// The file's text for what the centre holds. A notification that would
/// not be read back (text the service would not have let through) is left
/// out; when everything is more than [`MAX_BYTES`], so are the oldest.
/// `None` when nothing can be kept at all (no sign-in to tie it to, ids
/// beyond the range).
pub fn encode(session: &str, snapshot: &Snapshot) -> Option<String> {
    let mut entries = Vec::new();
    let mut size = HEADER_ROOM;
    for kept in snapshot.notes.iter().rev().take(MAX_NOTES) {
        // An id the header does not cover is not written (it could not be
        // read back): the header is what the shell saw last.
        let covered = if kept.note.id < SERVICE_IDS { kept.note.id < snapshot.next_id } else { kept.note.id > snapshot.next_own_id || snapshot.next_own_id == SERVICE_IDS };
        let Some(entry) = entry_of(kept).filter(|_| covered) else {
            continue;
        };
        let Ok(text) = serde_json::to_string(&entry) else {
            continue;
        };
        if size + text.len() + 1 > MAX_BYTES {
            break;
        }
        size += text.len() + 1;
        entries.push(entry);
    }
    entries.reverse();
    let doc = Document {
        version: VERSION,
        session: session.to_owned(),
        next_id: snapshot.next_id,
        next_own_id: snapshot.next_own_id,
        unread: snapshot.unread.min(entries.len()) as u32,
        dnd: snapshot.dnd,
        notes: entries,
    };
    if !document_ok(&doc, session) {
        return None;
    }
    serde_json::to_string(&doc).ok().filter(|text| text.len() <= MAX_BYTES)
}

/// What a file's text holds, when it is whole, of this version, of this
/// sign-in and within every limit; else nothing of it.
pub fn decode(text: &str, session: &str) -> Option<Snapshot> {
    if text.len() > MAX_BYTES {
        return None;
    }
    let doc: Document = serde_json::from_str(text).ok()?;
    if !document_ok(&doc, session) {
        return None;
    }
    Some(Snapshot {
        next_id: doc.next_id,
        next_own_id: doc.next_own_id,
        unread: (doc.unread as usize).min(doc.notes.len()),
        dnd: doc.dnd,
        notes: doc.notes.into_iter().map(kept_of).collect(),
    })
}

/// What a snapshot becomes at a restart: each notification has been carried
/// across one restart more, those carried across [`MAX_RESTARTS`] already
/// stay behind, and the service's next id moves on by [`ID_GAP`].
pub fn carried_over(mut snapshot: Snapshot) -> Snapshot {
    snapshot.notes.retain(|kept| kept.restarts < MAX_RESTARTS);
    for kept in &mut snapshot.notes {
        kept.restarts += 1;
    }
    snapshot.unread = snapshot.unread.min(snapshot.notes.len());
    snapshot.next_id = snapshot.next_id.saturating_add(ID_GAP);
    snapshot
}

/// What the shell and the notification service start from.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Restored {
    /// The centre's notifications, oldest first.
    pub history: Vec<Notification>,
    /// Those whose actions cannot be carried out any more.
    pub expired: Vec<u32>,
    /// Restarts each has been carried across.
    pub carried: Vec<(u32, u8)>,
    /// The files behind the shell's own notifications.
    pub files: Vec<(u32, PathBuf)>,
    pub unread: usize,
    pub dnd: bool,
    /// The highest id the notification service has used.
    pub last_id: u32,
    pub next_own_id: u32,
    pub service: RestoredNotifications,
}

/// Sorts a snapshot into what the centre shows again and what the
/// notification service goes on from. `now` is in seconds since the epoch:
/// a notification whose sender gave it a time has what is left of it.
pub fn restore(snapshot: Snapshot, now: u64) -> Restored {
    let mut out = Restored {
        unread: snapshot.unread.min(snapshot.notes.len()),
        dnd: snapshot.dnd,
        last_id: snapshot.next_id.saturating_sub(1),
        next_own_id: snapshot.next_own_id.max(SERVICE_IDS),
        service: RestoredNotifications { next_id: snapshot.next_id, open: Vec::new() },
        ..Restored::default()
    };
    for kept in snapshot.notes {
        let id = kept.note.id;
        let mut open = kept.open;
        if id >= SERVICE_IDS {
            // One of the shell's own: its buttons open its file.
            out.next_own_id = out.next_own_id.min(id.saturating_sub(1)).max(SERVICE_IDS);
            match kept.file {
                Some(file) if open => out.files.push((id, file)),
                _ => open = open && kept.note.actions.is_empty(),
            }
        } else if open {
            let left = kept.note.timeout_ms.map(|ms| {
                let ends = kept.note.time.saturating_mul(1000).saturating_add(u64::from(ms));
                Duration::from_millis(ends.saturating_sub(now.saturating_mul(1000)).min(u64::from(ms)))
            });
            out.service.open.push(OpenNotification {
                id,
                action_keys: kept.note.actions.iter().map(|(key, _)| key.clone()).collect(),
                critical: kept.note.urgency == Urgency::Critical,
                expires_in: left,
            });
        }
        if !open {
            out.expired.push(id);
        }
        out.carried.push((id, kept.restarts));
        out.history.push(kept.note);
    }
    // The newest files only (the shell's own ids count down).
    out.files.sort_by_key(|(id, _)| *id);
    for (id, _) in out.files.split_off(out.files.len().min(MAX_FILES)) {
        out.expired.push(id);
    }
    out
}

/// What tells this sign-in from another one of the same person, whose
/// runtime directory may outlive a sign-out by some seconds or for good
/// (lingering): the process that started the shell, which is the
/// compositor, and when that process started. A shell started again by the
/// same compositor reads the same.
pub fn session_token() -> Option<String> {
    let parent = rustix::process::getppid()?.as_raw_nonzero().get();
    let stat = std::fs::read_to_string(format!("/proc/{parent}/stat")).ok()?;
    Some(format!("{parent}:{}", start_time(&stat)?))
}

/// The start time of a `/proc/PID/stat` line (field 22, in clock ticks
/// since the computer started). The program's name, in parentheses, may
/// itself hold spaces and parentheses.
fn start_time(stat: &str) -> Option<u64> {
    stat.rsplit_once(')')?.1.split_ascii_whitespace().nth(19)?.parse().ok()
}

fn refused(what: &str) -> std::io::Error {
    std::io::Error::other(what.to_owned())
}

/// Whether a directory is memory and not a disk: a tmpfs or a ramfs, as the
/// runtime directory logind makes is.
fn in_memory(dir: &Path) -> bool {
    const TMPFS: u64 = 0x0102_1994;
    const RAMFS: u64 = 0x8584_58f6;
    rustix::fs::statfs(dir).is_ok_and(|stat| matches!(stat.f_type as u64 & 0xffff_ffff, TMPFS | RAMFS))
}

/// The store's folder, opened without following a link: a directory of the
/// person's own, made (mode 0700) when `create` and it is not there.
fn open_dir(dir: &Path, create: bool) -> std::io::Result<OwnedFd> {
    let flags = OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC;
    let fd = match rustix::fs::open(dir, flags, Mode::empty()) {
        Ok(fd) => fd,
        Err(Errno::NOENT) if create => {
            match rustix::fs::mkdir(dir, Mode::RWXU) {
                Ok(()) | Err(Errno::EXIST) => {}
                Err(err) => return Err(err.into()),
            }
            rustix::fs::open(dir, flags, Mode::empty())?
        }
        Err(err) => return Err(err.into()),
    };
    let stat = rustix::fs::fstat(&fd)?;
    if stat.st_uid != rustix::process::geteuid().as_raw() {
        return Err(refused("the folder is not the person's own"));
    }
    Ok(fd)
}

/// Writes the file as a whole: a new file of mode 0600 beside it, never
/// through a link, renamed over it.
fn write_file(dir: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let folder = open_dir(dir, true)?;
    let temporary = format!(".{FILE}.{}", std::process::id());
    let _ = rustix::fs::unlinkat(&folder, &temporary, AtFlags::empty());
    let result = (|| -> std::io::Result<()> {
        let flags = OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL | OFlags::NOFOLLOW | OFlags::CLOEXEC;
        let fd = rustix::fs::openat(&folder, &temporary, flags, Mode::RUSR | Mode::WUSR)?;
        // Mode 0600 whatever the umask took away.
        rustix::fs::fchmod(&fd, Mode::RUSR | Mode::WUSR)?;
        let mut file = std::fs::File::from(fd);
        file.write_all(bytes)?;
        drop(file);
        rustix::fs::renameat(&folder, &temporary, &folder, FILE)?;
        Ok(())
    })();
    if result.is_err() {
        let _ = rustix::fs::unlinkat(&folder, &temporary, AtFlags::empty());
    }
    result
}

enum Found {
    /// There is no file (or no folder).
    Nothing,
    /// There is something that is not ours to read.
    Refused,
    Text(String),
}

/// Reads the file: only a regular file of the person's own with mode 0600
/// and within [`MAX_BYTES`], opened without following a link and without
/// waiting for anything (a pipe someone put there).
fn read_file(dir: &Path) -> Found {
    let Ok(folder) = open_dir(dir, false) else {
        return Found::Nothing;
    };
    let flags = OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC;
    let fd = match rustix::fs::openat(&folder, FILE, flags, Mode::empty()) {
        Ok(fd) => fd,
        Err(Errno::NOENT) => return Found::Nothing,
        Err(_) => return Found::Refused,
    };
    let Ok(stat) = rustix::fs::fstat(&fd) else {
        return Found::Refused;
    };
    let regular = FileType::from_raw_mode(stat.st_mode) == FileType::RegularFile;
    let private = stat.st_mode & 0o7777 == 0o600;
    let own = stat.st_uid == rustix::process::geteuid().as_raw();
    if !(regular && private && own) || !(0..=MAX_BYTES as i64).contains(&stat.st_size) {
        return Found::Refused;
    }
    let mut text = String::new();
    match std::fs::File::from(fd).take(MAX_BYTES as u64 + 1).read_to_string(&mut text) {
        Ok(_) if text.len() <= MAX_BYTES => Found::Text(text),
        _ => Found::Refused,
    }
}

/// Removes the file, or whatever is in its place (a link itself, not what
/// it points to; an empty folder).
fn remove_file(dir: &Path) -> bool {
    let Ok(folder) = open_dir(dir, false) else {
        return false;
    };
    match rustix::fs::unlinkat(&folder, FILE, AtFlags::empty()) {
        Ok(()) | Err(Errno::NOENT) => true,
        Err(_) => rustix::fs::unlinkat(&folder, FILE, AtFlags::REMOVEDIR).is_ok(),
    }
}

/// What a write is made from: when it differs from the last one written,
/// the file is behind.
pub type Stamp = (u64, bool, usize, u32);

/// The file and when it was last written.
#[derive(Debug, Default)]
pub struct Store {
    /// `$XDG_RUNTIME_DIR/boswas`. `None`: nothing is kept (not the desktop,
    /// no runtime directory, or the sign-in cannot be told).
    dir: Option<PathBuf>,
    session: String,
    written: Option<Stamp>,
    written_at: Option<Instant>,
    /// A failed write was already said.
    complained: bool,
}

impl Store {
    /// The store of a desktop session in the runtime directory `runtime`
    /// (`$XDG_RUNTIME_DIR`), for the sign-in `session`. Only where that
    /// directory is memory: notifications are not written to a disk.
    pub fn open(runtime: Option<&Path>, session: Option<String>) -> Self {
        match runtime {
            Some(runtime) if runtime.is_absolute() && !in_memory(runtime) => {
                tracing::info!("{} is not memory (a tmpfs): the notification centre is not kept across a restart of the shell", runtime.display());
                Self::default()
            }
            _ => Self::at(runtime, session),
        }
    }

    /// [`Store::open`] wherever the directory is.
    fn at(runtime: Option<&Path>, session: Option<String>) -> Self {
        match (runtime.filter(|path| path.is_absolute()), session.filter(|token| !token.is_empty() && token.len() <= SESSION_BYTES)) {
            (Some(runtime), Some(session)) => Self { dir: Some(runtime.join(DIR)), session, ..Self::default() },
            _ => Self::default(),
        }
    }

    /// Whether anything is kept at all.
    #[cfg(test)]
    pub fn enabled(&self) -> bool {
        self.dir.is_some()
    }

    /// What the file holds, at the start of the shell. A file that cannot
    /// be relied on is removed. What is returned has already been written
    /// back as carried across this restart ([`carried_over`]): should what
    /// it holds ever end the shell, it is not there for ever.
    pub fn load(&mut self) -> Option<Snapshot> {
        let dir = self.dir.as_deref()?;
        let text = match read_file(dir) {
            Found::Nothing => return None,
            Found::Refused => {
                tracing::warn!("{} cannot be relied on (not this user's own regular file with mode 0600, or too large): removed", dir.join(FILE).display());
                remove_file(dir);
                return None;
            }
            Found::Text(text) => text,
        };
        let Some(snapshot) = decode(&text, &self.session) else {
            tracing::info!("the kept notifications are of another sign-in or version, or damaged: removed");
            remove_file(dir);
            return None;
        };
        let snapshot = carried_over(snapshot);
        let written = encode(&self.session, &snapshot).is_some_and(|text| write_file(dir, text.as_bytes()).is_ok());
        // Not written back: without the file they cannot come back a
        // second time either. Neither: they are let go now.
        if !written && !remove_file(dir) {
            return None;
        }
        Some(snapshot)
    }

    /// The file holds what `stamp` stands for (what was just read back, or
    /// a centre that has not held anything yet): nothing is written until
    /// something changes.
    pub fn up_to_date(&mut self, stamp: Stamp) {
        self.written = Some(stamp);
    }

    /// When the file is to be written for `stamp`: now, or a little later
    /// when it was written a moment ago. `None`: it is up to date.
    pub fn due(&self, stamp: Stamp, now: Instant) -> Option<Instant> {
        if self.dir.is_none() || self.written == Some(stamp) {
            return None;
        }
        Some(self.written_at.map_or(now, |at| (at + WRITE_INTERVAL).max(now)))
    }

    /// Writes what the centre holds now. What cannot be kept at all
    /// ([`encode`]) leaves no file behind.
    pub fn save(&mut self, snapshot: &Snapshot, stamp: Stamp, now: Instant) {
        let Some(dir) = self.dir.as_deref() else {
            return;
        };
        self.written = Some(stamp);
        self.written_at = Some(now);
        let result = match encode(&self.session, snapshot) {
            Some(text) => write_file(dir, text.as_bytes()),
            None => {
                remove_file(dir);
                Ok(())
            }
        };
        match result {
            Ok(()) => self.complained = false,
            Err(err) if !self.complained => {
                self.complained = true;
                tracing::warn!("the notification centre cannot be kept in {}: {err}", dir.join(FILE).display());
            }
            Err(_) => {}
        }
    }
}

impl crate::Shell {
    /// At the start of the desktop shell: brings back what the notification
    /// centre held before the shell was started again, without showing any
    /// of it as new. Returns what the notification service goes on from.
    pub fn restore_notes(&mut self, runtime: Option<&Path>) -> RestoredNotifications {
        self.note_store = Store::open(runtime, session_token());
        let service = match self.note_store.load() {
            Some(snapshot) => {
                let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs());
                let restored = restore(snapshot, now);
                tracing::info!("the notification centre holds {} notifications again", restored.history.len());
                self.next_note_id = restored.next_own_id;
                self.shell_notes = restored.files.into_iter().collect();
                self.st.notes.restore(restored.history, restored.expired, restored.carried, restored.unread, restored.last_id);
                // Do not disturb the person chose for the session holds;
                // the setting can still turn it on.
                self.st.notes.dnd |= restored.dnd;
                restored.service
            }
            None => RestoredNotifications::default(),
        };
        self.note_store.up_to_date(self.notes_stamp());
        service
    }

    fn notes_stamp(&self) -> Stamp {
        (self.st.notes.revision(), self.st.notes.dnd, self.st.notes.unread, self.next_note_id)
    }

    fn notes_snapshot(&self) -> Snapshot {
        let notes = &self.st.notes;
        Snapshot {
            next_id: notes.last_id().saturating_add(1),
            next_own_id: self.next_note_id,
            unread: notes.unread,
            dnd: notes.dnd,
            notes: notes
                .history
                .iter()
                .map(|note| Kept {
                    note: note.clone(),
                    open: notes.can_invoke(note.id),
                    file: self.shell_notes.get(&note.id).cloned(),
                    restarts: notes.carried(note.id),
                })
                .collect(),
        }
    }

    /// When the kept notifications are next to be written.
    pub fn notes_due(&self, now: Instant) -> Option<Instant> {
        self.note_store.due(self.notes_stamp(), now)
    }

    /// Writes the notification centre to its file when it changed.
    pub fn keep_notes(&mut self, now: Instant) {
        let stamp = self.notes_stamp();
        if self.note_store.due(stamp, now).is_some_and(|due| due <= now) {
            let snapshot = self.notes_snapshot();
            self.note_store.save(&snapshot, stamp, now);
        }
    }
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::{MetadataExt, PermissionsExt};

    use super::*;

    const SESSION: &str = "4242:1234567";

    fn note(id: u32, app: &str) -> Notification {
        Notification {
            id,
            app_name: app.into(),
            app_icon: "mail-unread".into(),
            desktop_entry: Some("org.example.Mail".into()),
            summary: format!("Summary {id}"),
            body: "Two lines\nof body".into(),
            actions: vec![("default".into(), "Open".into()), ("reply".into(), "Reply".into())],
            urgency: Urgency::Normal,
            timeout_ms: None,
            transient: false,
            progress: None,
            time: 1_767_000_000 + u64::from(id),
            replaces_existing: false,
        }
    }

    fn kept(id: u32, app: &str) -> Kept {
        Kept { note: note(id, app), open: true, file: None, restarts: 0 }
    }

    fn own(id: u32, file: Option<&str>) -> Kept {
        let mut note = note(id, "Boswas OS");
        note.app_icon = "boswas-logo".into();
        note.desktop_entry = None;
        note.actions = vec![("default".into(), "Open".into()), ("folder".into(), "Open folder".into())];
        Kept { note, open: true, file: file.map(PathBuf::from), restarts: 0 }
    }

    fn snapshot(notes: Vec<Kept>) -> Snapshot {
        let next_id = notes.iter().map(|k| k.note.id).filter(|id| *id < SERVICE_IDS).max().map_or(1, |id| id + 1);
        let next_own_id = notes.iter().map(|k| k.note.id).filter(|id| *id >= SERVICE_IDS).min().map_or(u32::MAX, |id| id - 1);
        Snapshot { next_id, next_own_id, unread: 1, dnd: false, notes }
    }

    fn folder(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("boswas-notestore-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700)).unwrap();
        dir
    }

    /// A store in a folder of the tests, which may be on a disk.
    fn store(runtime: &Path) -> Store {
        Store::at(Some(runtime), Some(SESSION.into()))
    }

    #[test]
    fn what_the_centre_holds_reads_back_as_it_was() {
        let mut critical = kept(7, "Battery");
        critical.note.urgency = Urgency::Critical;
        critical.note.actions.clear();
        critical.note.desktop_entry = None;
        critical.note.app_icon = "/usr/share/icons/a face.png".into();
        let mut timed = kept(9, "Files");
        timed.note.timeout_ms = Some(8000);
        timed.note.progress = Some(40);
        timed.note.body = "ä 😀 \"quoted\" \\ back".into();
        timed.open = false;
        timed.restarts = 2;
        let shot = own(u32::MAX - 3, Some("/home/asha/Pictures/Screenshots/Screenshot 1.png"));
        let all = Snapshot { unread: 3, dnd: true, ..snapshot(vec![kept(3, "Mail"), critical, timed, shot]) };
        let text = encode(SESSION, &all).unwrap();
        assert_eq!(decode(&text, SESSION).unwrap(), all);
        // An empty centre keeps the ids.
        let empty = Snapshot { next_id: 58, next_own_id: u32::MAX - 9, ..Snapshot::default() };
        assert_eq!(decode(&encode(SESSION, &empty).unwrap(), SESSION).unwrap(), empty);
        // The unread count never claims more than the centre holds.
        let few = Snapshot { unread: 90, ..snapshot(vec![kept(1, "Mail")]) };
        assert_eq!(decode(&encode(SESSION, &few).unwrap(), SESSION).unwrap().unread, 1);
    }

    #[test]
    fn what_must_not_be_kept_is_left_out_of_the_file() {
        let mut transient = kept(2, "Volume");
        transient.note.transient = true;
        // What the service would never have let through cannot have come
        // from it: such a notification is not written.
        let mut bell = kept(3, "Odd");
        bell.note.body = "a\u{7}b".into();
        let mut turned = kept(4, "Odd");
        turned.note.summary = "evil\u{202e}txt.exe".into();
        let mut long = kept(5, "Odd");
        long.note.summary = "s".repeat(SUMMARY + 1);
        let mut slashed = kept(6, "Odd");
        slashed.note.desktop_entry = Some("../../etc/passwd".into());
        let mut many = kept(7, "Odd");
        many.note.actions = (0..ACTIONS + 1).map(|i| (format!("k{i}"), "Label".to_owned())).collect();
        let mut pictured = kept(8, "Odd");
        pictured.note.app_icon = "https://example.org/track.png".into();
        // A file belongs to the shell's own notifications only.
        let mut foreign = kept(9, "Odd");
        foreign.file = Some("/etc/shadow".into());
        let text = encode(SESSION, &snapshot(vec![kept(1, "Mail"), transient, bell, turned, long, slashed, many, pictured, foreign, kept(10, "Chat")])).unwrap();
        let back = decode(&text, SESSION).unwrap();
        assert_eq!(back.notes.iter().map(|k| k.note.id).collect::<Vec<_>>(), [1, 10]);
        assert!(!text.contains("track.png") && !text.contains("shadow"));
        // A path that is not text: the notification is kept without it.
        use std::os::unix::ffi::OsStringExt;
        let mut shot = own(u32::MAX - 1, None);
        shot.file = Some(PathBuf::from(std::ffi::OsString::from_vec(b"/home/a/\xff.png".to_vec())));
        let back = decode(&encode(SESSION, &snapshot(vec![shot])).unwrap(), SESSION).unwrap();
        assert_eq!(back.notes[0].file, None);
        // Without a sign-in to tie it to, or with ids beyond the range,
        // nothing is kept at all.
        assert_eq!(encode("", &snapshot(vec![kept(1, "Mail")])), None);
        assert_eq!(encode(SESSION, &Snapshot { next_id: SERVICE_IDS - 5, next_own_id: u32::MAX, ..Snapshot::default() }), None);
        assert_eq!(encode(SESSION, &Snapshot { next_id: 0, next_own_id: u32::MAX, ..Snapshot::default() }), None);
    }

    #[test]
    fn the_file_is_bounded_in_number_and_size() {
        // A hundred at most: the centre's own limit.
        let many: Vec<Kept> = (1..=(MAX_NOTES as u32 + 40)).map(|id| kept(id, "App")).collect();
        let back = decode(&encode(SESSION, &snapshot(many)).unwrap(), SESSION).unwrap();
        assert_eq!(back.notes.len(), MAX_NOTES);
        assert_eq!(back.notes[0].note.id, 41, "the oldest are left out");
        assert_eq!(back.notes.last().unwrap().note.id, MAX_NOTES as u32 + 40);
        // The largest notifications the service lets through, a hundred of
        // them: the newest that fit in the file, never more than its limit.
        let large = |id: u32| {
            let mut kept = kept(id, &"a".repeat(APP_NAME));
            kept.note.summary = "\"".repeat(SUMMARY);
            kept.note.body = "\u{10FFFF}".repeat(BODY);
            kept.note.app_icon = format!("/{}", "i".repeat(ICON_BYTES - 1));
            kept.note.actions = (0..ACTIONS).map(|i| (format!("{i}{}", "\\".repeat(KEY_BYTES - 2)), "\"".repeat(LABEL))).collect();
            kept
        };
        let text = encode(SESSION, &snapshot((1..=MAX_NOTES as u32).map(large).collect())).unwrap();
        assert!(text.len() <= MAX_BYTES, "{} bytes", text.len());
        let back = decode(&text, SESSION).unwrap();
        assert!(back.notes.len() >= 10 && back.notes.len() < MAX_NOTES, "{} fit", back.notes.len());
        assert_eq!(back.notes.last().unwrap().note.id, MAX_NOTES as u32, "the newest are the ones kept");
        assert_eq!(back.notes.last().unwrap().note, large(MAX_NOTES as u32).note);
        // A file over the limit is not read at all, whatever it holds.
        let mut padded = encode(SESSION, &snapshot(vec![kept(1, "Mail")])).unwrap();
        padded.push_str(&" ".repeat(MAX_BYTES));
        assert_eq!(decode(&padded, SESSION), None);
    }

    #[test]
    fn a_damaged_or_foreign_file_is_ignored_as_a_whole() {
        let good = encode(SESSION, &snapshot(vec![kept(1, "Mail"), kept(2, "Chat"), own(u32::MAX, Some("/tmp/a.png"))])).unwrap();
        assert!(decode(&good, SESSION).is_some());
        // Another sign-in, another version.
        assert_eq!(decode(&good, "4242:999"), None);
        assert_eq!(decode(&good, ""), None);
        assert_eq!(decode(&good.replace("\"version\":1", "\"version\":2"), SESSION), None);
        assert_eq!(decode(&good.replace("\"version\":1", "\"version\":\"1\""), SESSION), None);
        // Not JSON, not the document, cut short.
        for bad in ["", "not json", "[]", "{}", "null", "{\"version\":1}", &good[..good.len() / 2], &format!("{good}x")] {
            assert_eq!(decode(bad, SESSION), None, "{bad:?}");
        }
        // One entry that is not as written rejects everything: a field of
        // the wrong type, a field too many, a field missing, text beyond a
        // limit, an id twice, an id the service never handed out, an
        // urgency or a value that does not exist.
        let value: serde_json::Value = serde_json::from_str(&good).unwrap();
        let changed = |change: &dyn Fn(&mut serde_json::Value)| {
            let mut copy = value.clone();
            change(&mut copy);
            decode(&copy.to_string(), SESSION)
        };
        assert!(changed(&|_| {}).is_some());
        assert_eq!(changed(&|v| v["notes"][0]["id"] = "1".into()), None);
        assert_eq!(changed(&|v| v["notes"][0]["extra"] = true.into()), None);
        assert_eq!(changed(&|v| v["extra"] = true.into()), None);
        assert_eq!(changed(&|v| drop(v["notes"][0].as_object_mut().unwrap().remove("summary"))), None);
        assert_eq!(changed(&|v| v["notes"][0]["summary"] = "s".repeat(SUMMARY + 1).into()), None);
        assert_eq!(changed(&|v| v["notes"][0]["body"] = "b".repeat(BODY + 1).into()), None);
        assert_eq!(changed(&|v| v["notes"][0]["app"] = "a\nb".into()), None);
        assert_eq!(changed(&|v| v["notes"][0]["icon"] = "../x".into()), None);
        assert_eq!(changed(&|v| v["notes"][0]["entry"] = "a/b".into()), None);
        assert_eq!(changed(&|v| v["notes"][1]["id"] = 1.into()), None);
        assert_eq!(changed(&|v| v["notes"][1]["id"] = 0.into()), None);
        assert_eq!(changed(&|v| v["notes"][1]["id"] = 3.into()), None, "not below the next id");
        assert_eq!(changed(&|v| v["notes"][1]["id"] = (u64::from(u32::MAX) + 1).into()), None);
        assert_eq!(changed(&|v| v["notes"][0]["urgency"] = 3.into()), None);
        assert_eq!(changed(&|v| v["notes"][0]["progress"] = 101.into()), None);
        assert_eq!(changed(&|v| v["notes"][0]["restarts"] = (MAX_RESTARTS + 1).into()), None);
        assert_eq!(changed(&|v| v["notes"][0]["actions"] = serde_json::json!([["", "Label"]])), None);
        assert_eq!(changed(&|v| v["notes"][0]["actions"] = serde_json::json!([["key"]])), None);
        assert_eq!(changed(&|v| v["notes"][0]["file"] = "/etc/passwd".into()), None, "a file behind another program's notification");
        assert_eq!(changed(&|v| v["notes"][2]["file"] = "relative.png".into()), None);
        assert_eq!(changed(&|v| v["next_id"] = 0.into()), None);
        assert_eq!(changed(&|v| v["next_id"] = SERVICE_IDS.into()), None);
        assert_eq!(changed(&|v| v["next_own_id"] = 5.into()), None);
        assert_eq!(changed(&|v| v["unread"] = 1000.into()), None);
        assert_eq!(changed(&|v| v["dnd"] = 1.into()), None);
        let crowd: Vec<serde_json::Value> = (1..=(MAX_NOTES as u32 + 1)).map(|id| serde_json::to_value(entry_of(&kept(id, "App")).unwrap()).unwrap()).collect();
        assert_eq!(
            changed(&|v| {
                v["next_id"] = 5000.into();
                v["notes"] = crowd.clone().into();
            }),
            None,
            "more than the centre holds"
        );
        // Deeply nested input ends the reading, not the shell.
        assert_eq!(decode(&"[".repeat(100_000), SESSION), None);
    }

    #[test]
    fn a_notification_is_carried_across_three_restarts_and_ids_move_on() {
        let mut snapshot = snapshot(vec![kept(1, "Mail"), kept(2, "Chat")]);
        snapshot.notes[0].restarts = MAX_RESTARTS - 1;
        snapshot.unread = 2;
        let once = carried_over(snapshot);
        assert_eq!(once.notes.iter().map(|k| (k.note.id, k.restarts)).collect::<Vec<_>>(), [(1, MAX_RESTARTS), (2, 1)]);
        assert_eq!(once.next_id, 3 + ID_GAP, "ids handed out in the last moment are not used again");
        let twice = carried_over(once);
        assert_eq!(twice.notes.iter().map(|k| k.note.id).collect::<Vec<_>>(), [2], "the fourth restart leaves it behind");
        assert_eq!((twice.unread, twice.next_id), (1, 3 + 2 * ID_GAP));
        // Still a file that reads back.
        assert!(decode(&encode(SESSION, &twice).unwrap(), SESSION).is_some());
    }

    #[test]
    fn restoring_sorts_out_who_can_still_be_told() {
        let now = 1_767_000_100;
        let mut expired = kept(3, "Chat");
        expired.open = false;
        let mut critical = kept(4, "Battery");
        critical.note.urgency = Urgency::Critical;
        critical.restarts = 2;
        // A minute was given 40 seconds ago; ten seconds were given long ago.
        let mut running = kept(5, "Files");
        running.note.timeout_ms = Some(60_000);
        running.note.time = now - 40;
        let mut over = kept(6, "Files");
        over.note.timeout_ms = Some(10_000);
        over.note.time = now - 500;
        // A clock that went back gives no more time than was asked for.
        let mut early = kept(7, "Files");
        early.note.timeout_ms = Some(5_000);
        early.note.time = now + 3600;
        let shot = own(u32::MAX - 2, Some("/home/asha/Pictures/Screenshots/a.png"));
        let lost = own(u32::MAX - 5, None);
        let mut said = own(u32::MAX - 6, None);
        said.note.actions.clear();
        let snapshot = Snapshot { next_id: 9 + ID_GAP, next_own_id: u32::MAX - 6, unread: 50, dnd: true, notes: vec![kept(2, "Mail"), expired, critical, running, over, early, shot, lost, said] };
        let restored = restore(snapshot, now);
        assert_eq!(restored.history.iter().map(|n| n.id).collect::<Vec<_>>(), [2, 3, 4, 5, 6, 7, u32::MAX - 2, u32::MAX - 5, u32::MAX - 6]);
        assert_eq!(restored.unread, 9, "never more than the centre holds");
        assert!(restored.dnd);
        // The service goes on from the ids, with the open ones open again.
        assert_eq!(restored.service.next_id, 9 + ID_GAP);
        assert_eq!(restored.last_id, 8 + ID_GAP);
        let open: Vec<(u32, bool, Option<u64>)> = restored.service.open.iter().map(|o| (o.id, o.critical, o.expires_in.map(|d| d.as_secs()))).collect();
        assert_eq!(open, [(2, false, None), (4, true, None), (5, false, Some(20)), (6, false, Some(0)), (7, false, Some(5))]);
        assert_eq!(restored.service.open[0].action_keys, ["default", "reply"]);
        // What expired has no buttons; nor has a notification of the
        // shell's own whose file is not known any more. One that never had
        // buttons is as it was.
        assert_eq!(restored.expired, [3, u32::MAX - 5]);
        assert_eq!(restored.files, [(u32::MAX - 2, PathBuf::from("/home/asha/Pictures/Screenshots/a.png"))]);
        assert_eq!(restored.next_own_id, u32::MAX - 7, "the shell's own ids go on below the lowest in use");
        assert!(restored.carried.contains(&(4, 2)));
        // Only so many files are remembered: the newest.
        let shots: Vec<Kept> = (0..MAX_FILES as u32 + 3).map(|i| own(u32::MAX - i, Some("/tmp/a.png"))).collect();
        let restored = restore(Snapshot { next_id: 1, next_own_id: u32::MAX - 100, unread: 0, dnd: false, notes: shots }, now);
        assert_eq!(restored.files.len(), MAX_FILES);
        assert_eq!(restored.expired, [u32::MAX - 2, u32::MAX - 1, u32::MAX], "the oldest come back without their buttons");
    }

    #[test]
    fn the_taskbars_badges_and_the_bell_agree_with_a_restored_centre() {
        use crate::{notify, state::State, taskbar};
        // What the centre held: two notifications of Firefox (one by its
        // desktop entry, one by the name it sends), one of another sender;
        // two of the three had not been looked at.
        let mut by_entry = kept(3, "Somebody");
        by_entry.note.desktop_entry = Some("firefox-esr".into());
        let mut by_name = kept(4, "Firefox");
        by_name.note.desktop_entry = None;
        let mut critical = kept(5, "Battery");
        critical.note.urgency = Urgency::Critical;
        critical.note.desktop_entry = None;
        let text = encode(SESSION, &Snapshot { unread: 2, ..snapshot(vec![by_entry, by_name, critical]) }).unwrap();
        let restored = restore(carried_over(decode(&text, SESSION).unwrap()), 1_767_000_100);
        let mut st = State::for_tests();
        st.notes = notify::Notes::default();
        st.notes.restore(restored.history, restored.expired, restored.carried, restored.unread, restored.last_id);
        // The button of Firefox counts its two, the bell the two unread.
        let firefox = st.tasks().into_iter().find(|task| task.id == "firefox-esr").unwrap();
        assert_eq!(taskbar::badge_count(&st, &firefox), 2);
        assert_eq!(st.notes.unread, 2);
        st.desktop.taskbar.badges = true;
        let (with, _) = crate::ui::testing::render(1366.0, 48.0, 1.0, boswas_ui::Scheme::Dark, None, None, |f| taskbar::draw(f, &st));
        st.notes.seen();
        let (seen, _) = crate::ui::testing::render(1366.0, 48.0, 1.0, boswas_ui::Scheme::Dark, None, None, |f| taskbar::draw(f, &st));
        assert_ne!(with.data(), seen.data(), "the bell showed the unread count until the centre was opened");
        // Nothing is on screen as a toast, not even the critical one: the
        // surface that holds toasts has nothing to show.
        assert!(st.notes.toasts.is_empty());
        let (_, height) = notify::toasts_size(&mut boswas_ui::text::TextEngine::new(), &st.notes);
        assert!(height <= 24.0, "{height}");
        // The centre lists all three, with their buttons: the service has
        // them open again under the ids their applications hold.
        let (_, hits) = crate::ui::testing::render(388.0, 1224.0, 1.0, boswas_ui::Scheme::Dark, None, None, |f| notify::draw_centre(f, &st, crate::ui::Rect::new(12.0, 12.0, 364.0, 1200.0)));
        for id in [3, 4, 5] {
            assert!(hits.iter().any(|hit| hit.action == crate::action::Action::Notify(notify::Act::Body(id))), "{id}");
            assert!(hits.iter().any(|hit| hit.action == crate::action::Action::Notify(notify::Act::Invoke(id, "reply".into()))), "{id}");
        }
        assert_eq!(restored.service.open.iter().map(|open| (open.id, open.critical)).collect::<Vec<_>>(), [(3, false), (4, false), (5, true)]);
        assert_eq!(restored.service.next_id, 6 + ID_GAP);
        // Dismissing one is followed by the badge.
        st.notes.dismiss(3, Instant::now(), true);
        assert_eq!(taskbar::badge_count(&st, &firefox), 1);
    }

    #[test]
    fn the_sign_in_is_told_by_the_process_that_started_the_shell() {
        // Field 22 of the line, whatever the program is called.
        let line = |name: &str| format!("4242 ({name}) S 1 4242 4242 0 -1 4194560 100 0 0 0 5 3 0 0 20 0 7 0 1234567 100000 200 18446744073709551615 1 1 0 0 0 0 0 0 0 0 0 0 17 2 0 0 0 0 0");
        assert_eq!(start_time(&line("boswas-composit")), Some(1_234_567));
        assert_eq!(start_time(&line("a) S 1 (b c")), Some(1_234_567));
        assert_eq!(start_time("4242 (x) S 1 2"), None);
        assert_eq!(start_time(""), None);
        assert_eq!(start_time("no parenthesis at all"), None);
        // This process has a parent, and the token is the same each time.
        let token = session_token().expect("the parent's start time can be read");
        assert_eq!(Some(&token), session_token().as_ref());
        assert!(token.len() <= SESSION_BYTES && token.contains(':'));
    }

    #[test]
    fn the_file_is_written_whole_private_and_never_through_a_link() {
        let runtime = folder("write");
        let dir = runtime.join(DIR);
        let file = dir.join(FILE);
        let mut store = store(&runtime);
        assert!(store.enabled());
        assert_eq!(store.load(), None, "nothing was kept yet");
        let first = snapshot(vec![kept(1, "Mail")]);
        store.save(&first, (1, false, 1, u32::MAX), Instant::now());
        let meta = std::fs::symlink_metadata(&file).unwrap();
        assert!(meta.is_file());
        assert_eq!(meta.permissions().mode() & 0o7777, 0o600);
        assert_eq!(std::fs::metadata(&dir).unwrap().permissions().mode() & 0o777, 0o700);
        assert_eq!(meta.uid(), rustix::process::geteuid().as_raw());
        // Replaced as a whole: another file under the same name, and
        // nothing left beside it.
        let second = snapshot(vec![kept(1, "Mail"), kept(2, "Chat")]);
        store.save(&second, (2, false, 1, u32::MAX), Instant::now());
        assert_ne!(std::fs::symlink_metadata(&file).unwrap().ino(), meta.ino());
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 1);
        assert_eq!(decode(&std::fs::read_to_string(&file).unwrap(), SESSION).unwrap(), second);
        // A link in the file's place is replaced, not written through.
        let elsewhere = runtime.join("elsewhere");
        std::fs::write(&elsewhere, "untouched").unwrap();
        std::fs::remove_file(&file).unwrap();
        std::os::unix::fs::symlink(&elsewhere, &file).unwrap();
        store.save(&second, (3, false, 1, u32::MAX), Instant::now());
        assert_eq!(std::fs::read_to_string(&elsewhere).unwrap(), "untouched");
        assert!(std::fs::symlink_metadata(&file).unwrap().is_file());
        // A link in the place of the file written beside it: neither.
        let aside = dir.join(format!(".{FILE}.{}", std::process::id()));
        std::os::unix::fs::symlink(&elsewhere, &aside).unwrap();
        store.save(&first, (4, false, 1, u32::MAX), Instant::now());
        assert_eq!(std::fs::read_to_string(&elsewhere).unwrap(), "untouched");
        assert_eq!(decode(&std::fs::read_to_string(&file).unwrap(), SESSION).unwrap(), first);
        // A folder that is a link to somewhere else is not used at all.
        std::fs::remove_dir_all(&dir).unwrap();
        let other = runtime.join("other");
        std::fs::create_dir(&other).unwrap();
        std::os::unix::fs::symlink(&other, &dir).unwrap();
        store.save(&second, (5, false, 1, u32::MAX), Instant::now());
        assert_eq!(std::fs::read_dir(&other).unwrap().count(), 0);
        assert_eq!(store.load(), None);
        // What cannot be kept at all (ids beyond the range) leaves no file.
        std::fs::remove_file(&dir).unwrap();
        store.save(&second, (6, false, 1, u32::MAX), Instant::now());
        assert!(file.is_file());
        store.save(&Snapshot { next_id: SERVICE_IDS, ..second.clone() }, (7, false, 0, u32::MAX), Instant::now());
        assert!(!file.exists());
        // Nothing is written while the file is up to date.
        store.up_to_date((8, false, 0, u32::MAX));
        assert_eq!(store.due((8, false, 0, u32::MAX), Instant::now()), None);
        let _ = std::fs::remove_dir_all(&runtime);
    }

    #[test]
    fn only_the_persons_own_private_regular_file_is_read_and_the_rest_removed() {
        let runtime = folder("read");
        let dir = runtime.join(DIR);
        let file = dir.join(FILE);
        let good = encode(SESSION, &snapshot(vec![kept(1, "Mail")])).unwrap();
        let plant = |mode: u32, text: &str| {
            let _ = std::fs::remove_file(&file);
            std::fs::create_dir_all(&dir).unwrap();
            std::fs::write(&file, text).unwrap();
            std::fs::set_permissions(&file, std::fs::Permissions::from_mode(mode)).unwrap();
        };
        // As written: read, and written back as carried across a restart.
        plant(0o600, &good);
        let loaded = store(&runtime).load().unwrap();
        assert_eq!(loaded.notes.iter().map(|k| (k.note.id, k.restarts)).collect::<Vec<_>>(), [(1, 1)]);
        assert_eq!(decode(&std::fs::read_to_string(&file).unwrap(), SESSION).unwrap(), loaded);
        assert_eq!(loaded.next_id, 2 + ID_GAP);
        // Readable or writable by others: not relied on, and removed.
        for mode in [0o644, 0o660, 0o604, 0o666, 0o400, 0o700, 0o4600] {
            plant(mode, &good);
            assert_eq!(store(&runtime).load(), None, "{mode:o}");
            assert!(!file.exists(), "{mode:o}: removed");
        }
        // Damaged, of another sign-in, too large: ignored and removed.
        for bad in ["", "{", "{\"version\":2}", &good.replace(SESSION, "1:1"), &" ".repeat(MAX_BYTES + 1)] {
            plant(0o600, bad);
            assert_eq!(store(&runtime).load(), None);
            assert!(!file.exists(), "removed");
        }
        // Not text.
        plant(0o600, "");
        std::fs::write(&file, [0xff, 0xfe, 0x00, 0x80]).unwrap();
        assert_eq!(store(&runtime).load(), None);
        assert!(!file.exists());
        // A link to a file that would be valid: not followed; the link is
        // removed, what it points to stays.
        let target = runtime.join("target.json");
        std::fs::write(&target, &good).unwrap();
        std::fs::set_permissions(&target, std::fs::Permissions::from_mode(0o600)).unwrap();
        std::os::unix::fs::symlink(&target, &file).unwrap();
        assert_eq!(store(&runtime).load(), None);
        assert!(std::fs::symlink_metadata(&file).is_err(), "the link is gone");
        assert_eq!(std::fs::read_to_string(&target).unwrap(), good);
        // A folder, and a pipe nobody writes to: no waiting, no reading.
        std::fs::create_dir(&file).unwrap();
        assert_eq!(store(&runtime).load(), None);
        assert!(!file.exists(), "an empty folder in its place is removed");
        rustix::fs::mknodat(rustix::fs::CWD, &file, FileType::Fifo, Mode::RUSR | Mode::WUSR, 0).unwrap();
        assert_eq!(store(&runtime).load(), None);
        assert!(!file.exists());
        // The folder itself a link: nothing is read through it.
        std::fs::remove_dir_all(&dir).unwrap();
        let other = runtime.join("other");
        std::fs::create_dir(&other).unwrap();
        std::fs::write(other.join(FILE), &good).unwrap();
        std::fs::set_permissions(other.join(FILE), std::fs::Permissions::from_mode(0o600)).unwrap();
        std::os::unix::fs::symlink(&other, &dir).unwrap();
        assert_eq!(store(&runtime).load(), None);
        assert!(other.join(FILE).exists(), "and nothing is removed through it");
        // Without a runtime directory or a sign-in, nothing is kept.
        for mut store in [Store::at(None, Some(SESSION.into())), Store::at(Some(&runtime), None), Store::at(Some(Path::new("relative")), Some(SESSION.into())), Store::open(None, Some(SESSION.into())), Store::default()] {
            assert!(!store.enabled());
            assert_eq!(store.load(), None);
            store.save(&snapshot(vec![kept(1, "Mail")]), (1, false, 0, 0), Instant::now());
            assert_eq!(store.due((2, false, 0, 0), Instant::now()), None);
        }
        let _ = std::fs::remove_dir_all(&runtime);
    }

    #[test]
    fn nothing_is_kept_where_the_runtime_directory_is_a_disk() {
        // Memory: a tmpfs, as logind's runtime directory is. Anything else
        // (a file system of the kernel's own, a folder that is not there)
        // is not, and a session there keeps nothing.
        assert!(!in_memory(Path::new("/proc")));
        assert!(!in_memory(Path::new("/nonexistent/runtime")));
        assert!(!Store::open(Some(Path::new("/proc")), Some(SESSION.into())).enabled());
        assert!(!Store::open(Some(Path::new("/nonexistent/runtime")), Some(SESSION.into())).enabled());
        let mounts = std::fs::read_to_string("/proc/self/mounts").unwrap_or_default();
        let kind = |dir: &str| mounts.lines().map(|line| line.split(' ').collect::<Vec<_>>()).filter(|fields| fields.len() > 2 && fields[1] == dir).map(|fields| fields[2].to_owned()).next_back();
        for dir in ["/dev/shm", "/tmp", "/run", "/"] {
            if let Some(kind) = kind(dir) {
                assert_eq!(in_memory(Path::new(dir)), kind == "tmpfs" || kind == "ramfs", "{dir} is {kind}");
                assert_eq!(Store::open(Some(Path::new(dir)), Some(SESSION.into())).enabled(), kind == "tmpfs" || kind == "ramfs", "{dir}");
            }
        }
    }

    #[test]
    fn a_fourth_restart_in_a_row_starts_with_an_empty_centre() {
        let runtime = folder("restarts");
        let mut first = store(&runtime);
        first.save(&snapshot(vec![kept(1, "Mail")]), (1, false, 1, u32::MAX), Instant::now());
        // Three shells that end before they write anything of their own
        // still find it; the fourth does not, and the ids still move on.
        for restart in 1..=MAX_RESTARTS {
            let loaded = store(&runtime).load().unwrap();
            assert_eq!(loaded.notes[0].restarts, restart);
            assert_eq!(loaded.next_id, 2 + u32::from(restart) * ID_GAP);
        }
        let last = store(&runtime).load().unwrap();
        assert!(last.notes.is_empty());
        assert_eq!(last.next_id, 2 + (u32::from(MAX_RESTARTS) + 1) * ID_GAP);
        let _ = std::fs::remove_dir_all(&runtime);
    }

    #[test]
    fn writes_follow_changes_but_not_faster_than_four_a_second() {
        let runtime = folder("pace");
        let mut store = store(&runtime);
        let now = Instant::now();
        let stamp = |revision: u64| (revision, false, 0, u32::MAX);
        assert_eq!(store.due(stamp(1), now), Some(now), "the first change is written at once");
        store.save(&snapshot(vec![kept(1, "Mail")]), stamp(1), now);
        assert_eq!(store.due(stamp(1), now + Duration::from_secs(9)), None, "nothing changed");
        // A change right after a write waits for the rest of the interval.
        let soon = now + Duration::from_millis(10);
        assert_eq!(store.due(stamp(2), soon), Some(now + WRITE_INTERVAL));
        assert_eq!(store.due(stamp(2), now + Duration::from_secs(2)), Some(now + Duration::from_secs(2)));
        // Do not disturb, the unread count and the shell's own ids are
        // part of what is kept.
        assert!(store.due((1, true, 0, u32::MAX), soon).is_some());
        assert!(store.due((1, false, 3, u32::MAX), soon).is_some());
        assert!(store.due((1, false, 0, u32::MAX - 1), soon).is_some());
        let _ = std::fs::remove_dir_all(&runtime);
    }
}
