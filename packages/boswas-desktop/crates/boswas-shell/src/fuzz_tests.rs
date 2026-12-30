//! Fuzz-style tests of the shell's parsers of untrusted input: the shared
//! background file (written by the desktop, read by the lock screen),
//! desktop entries, the emoji panel's and the clipboard history's files, the
//! kept notification centre, the saved desktop layout, the compositor's
//! control messages, and the list of recently used files that applications
//! share.
//!
//! Thousands of random and mutated inputs from a small seeded generator (the
//! same inputs on every run): no input may panic, and what is accepted must
//! keep the limits each parser promises.

use serde_json::{json, Map, Value};
use tiny_skia::Pixmap;

/// xorshift64*: deterministic, no dependency.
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

    fn chance(&mut self, one_in: usize) -> bool {
        self.below(one_in) == 0
    }

    fn pick<'a, T>(&mut self, items: &'a [T]) -> &'a T {
        &items[self.below(items.len())]
    }

    fn bytes(&mut self, max: usize) -> Vec<u8> {
        let n = self.below(max + 1);
        (0..n).map(|_| self.next() as u8).collect()
    }

    /// Text from an alphabet that provokes parsers: separators, quotes,
    /// escapes, control and direction characters, non-ASCII.
    fn text(&mut self, max: usize) -> String {
        const PIECES: &[&str] = &[
            "a", "Z", "0", "9", " ", "\t", "=", ";", "[", "]", "\"", "'", "\\", "%", "%f", "%U", "%%", "#", "/", ".",
            ":", ",", "{", "}", "-", "_", "\u{0}", "\u{7}", "\u{1b}", "\r", "\u{202e}", "\u{feff}", "é", "ß", "😀",
            "👍🏽", "\u{fffd}", "~", "$", "`", "*", "?", "file://", "../", "Exec", "Name", "Desktop Entry",
        ];
        let n = self.below(max + 1);
        (0..n).map(|_| *self.pick(PIECES)).collect()
    }

    fn number(&mut self) -> Value {
        match self.below(6) {
            0 => json!(self.next() as i64),
            1 => json!(-(self.below(1000) as i64)),
            2 => json!(self.below(10)),
            3 => json!(u64::MAX),
            4 => json!((self.next() as f64) / 7.0),
            _ => json!(i64::MIN),
        }
    }

    /// A random JSON value; keys come from `keys` (the ones a parser looks
    /// for) or are random.
    fn value(&mut self, keys: &[&str], depth: usize) -> Value {
        match self.below(if depth > 4 { 4 } else { 7 }) {
            0 => Value::Null,
            1 => Value::Bool(self.chance(2)),
            2 => self.number(),
            3 => Value::String(self.text(24)),
            4 => Value::Array((0..self.below(6)).map(|_| self.value(keys, depth + 1)).collect()),
            _ => {
                let mut map = Map::new();
                for _ in 0..self.below(6) {
                    let key = if keys.is_empty() || self.chance(3) { self.text(8) } else { (*self.pick(keys)).to_owned() };
                    map.insert(key, self.value(keys, depth + 1));
                }
                Value::Object(map)
            }
        }
    }
}

const ROUNDS: u64 = 2000;

// --- the shared background --------------------------------------------------------

#[test]
fn the_shared_background_file_survives_any_content() {
    use crate::wallpaper::{decode_shared_background as decode, encode_shared_background as encode};
    let mut picture = Pixmap::new(3, 2).unwrap();
    for (i, byte) in picture.data_mut().iter_mut().enumerate() {
        *byte = (i * 37) as u8;
    }
    let valid = encode(&picture, "/usr/share/wallpapers/Boswas/contents/images/3840x2160.png", true).unwrap();
    assert!(decode(valid.clone()).is_some(), "the unchanged file is read");
    const HEADER: usize = 8 + 4 + 4 + 1 + 4;
    let mut accepted = 0;
    for seed in 0..ROUNDS * 2 {
        let mut rng = Rng::new(seed);
        let mut bytes = valid.clone();
        for _ in 0..1 + rng.below(3) {
            match rng.below(6) {
                0 if !bytes.is_empty() => {
                    let at = rng.below(bytes.len());
                    bytes[at] ^= 1 << rng.below(8);
                }
                1 => bytes.truncate(rng.below(bytes.len() + 1)),
                2 => bytes.extend(rng.bytes(16)),
                3 => {
                    // A header word (width, height or path length) with a hostile value.
                    let at = *rng.pick(&[8usize, 12, 17]);
                    let random = rng.next() as u32;
                    let word: u32 = *rng.pick(&[0, 1, 16384, 16385, 0x4000_0000, u32::MAX, random]);
                    if bytes.len() >= at + 4 {
                        bytes[at..at + 4].copy_from_slice(&word.to_le_bytes());
                    }
                }
                4 if bytes.len() > 16 => bytes[16] = rng.next() as u8,
                _ => bytes = rng.bytes(64),
            }
        }
        if let Some((pixmap, path, _light)) = decode(bytes.clone()) {
            accepted += 1;
            assert_eq!(bytes.len(), HEADER + path.len() + pixmap.data().len(), "seed {seed}");
            assert!(pixmap.width() <= 16384 && pixmap.height() <= 16384);
            assert!(pixmap.data().chunks_exact(4).all(|p| p[3] == 255), "every pixel is opaque");
        }
    }
    assert!(accepted > 0, "some mutations (pixel bytes) leave a valid file");
    // A header that claims an enormous picture is refused without allocating it.
    let mut huge = valid[..HEADER].to_vec();
    huge[8..12].copy_from_slice(&16384u32.to_le_bytes());
    huge[12..16].copy_from_slice(&16384u32.to_le_bytes());
    huge[17..21].copy_from_slice(&0u32.to_le_bytes());
    assert!(decode(huge).is_none());
}

// --- desktop entries ------------------------------------------------------------------------

const ENTRY: &str = "[Desktop Entry]\nType=Application\nName=Files\nName[de]=Dateien\nGenericName=File manager\n\
Comment=Browse folders\nExec=files --new-window %U\nIcon=system-file-manager\nTerminal=false\n\
Keywords=folder;directory;\nCategories=System;\nActions=new;private;\nStartupWMClass=files\n\
[Desktop Action new]\nName=New window\nExec=files --new\n[Desktop Action private]\nName=Private\nExec=\"files\" --private \"%f\"\n";

#[test]
fn desktop_entries_survive_any_content() {
    let lines: Vec<&str> = ENTRY.lines().collect();
    assert!(crate::apps::parse_entry("files", ENTRY, "de_DE.UTF-8").is_some());
    let mut accepted = 0;
    for seed in 0..ROUNDS * 2 {
        let mut rng = Rng::new(seed);
        let mut out: Vec<String> = lines.iter().map(|l| (*l).to_owned()).collect();
        for _ in 0..1 + rng.below(4) {
            let at = rng.below(out.len() + 1);
            match rng.below(7) {
                0 if !out.is_empty() => {
                    out.remove(at.min(out.len() - 1));
                }
                1 if !out.is_empty() => {
                    let line = out[at.min(out.len() - 1)].clone();
                    out.insert(at, line);
                }
                2 => {
                    let key = *rng.pick(&["Exec", "Name", "Type", "Hidden", "NoDisplay", "TryExec", "Actions",
                                          "Terminal", "Icon", "OnlyShowIn", "Name[de]", "Exec[x]", ""]);
                    out.insert(at, format!("{key}={}", rng.text(40)));
                }
                3 => out.insert(at, rng.text(60)),
                4 => out.insert(at, format!("[{}]", rng.text(20))),
                5 => out.insert(at, format!("Exec={}", "\"a\\\\".repeat(rng.below(3000)))),
                _ => out.insert(at, String::from_utf8_lossy(&rng.bytes(80)).into_owned()),
            }
        }
        let text = out.join("\n");
        let locale = *rng.pick(&["", "C", "de_DE.UTF-8", "sr_RS@latin", "zz", "\u{0}"]);
        if let Some(app) = crate::apps::parse_entry("files", &text, locale) {
            accepted += 1;
            assert!(!app.exec.is_empty(), "an application is started by a program: {text:?}");
            assert_eq!(app.id, "files");
        }
    }
    assert!(accepted > 0);
}

// --- the emoji panel's file ------------------------------------------------------------------------

#[test]
fn the_emoji_file_survives_any_content() {
    for seed in 0..ROUNDS {
        let mut rng = Rng::new(seed);
        let value = match rng.below(3) {
            0 => rng.value(&["recent", "tone"], 0),
            1 => json!({
                "recent": (0..rng.below(80)).map(|_| match rng.below(3) {
                    0 => json!(*rng.pick(&["😀", "👍", "❤️", "🇩🇪", "x", ""])),
                    1 => json!(rng.text(6)),
                    _ => rng.value(&[], 2),
                }).collect::<Vec<_>>(),
                "tone": rng.number(),
            }),
            _ => Value::String(rng.text(40)),
        };
        let text = if rng.chance(5) { rng.text(50) } else { value.to_string() };
        let recent = crate::emoji::Recent::parse(&text);
        assert!(recent.tone <= 5, "seed {seed}");
        assert!(recent.items.len() <= 64);
        let mut seen = recent.items.clone();
        seen.sort();
        seen.dedup();
        assert_eq!(seen.len(), recent.items.len(), "each item once");
    }
}

// --- the clipboard history's pinned items -------------------------------------------------------------

#[test]
fn the_pinned_clipboard_file_survives_any_content() {
    for seed in 0..ROUNDS {
        let mut rng = Rng::new(seed);
        let items: Vec<Value> = (0..rng.below(60))
            .map(|_| {
                let kind = *rng.pick(&["text", "files", "image", "html", "", "TEXT"]);
                match rng.below(4) {
                    0 => json!({ "kind": kind, "text": rng.text(200) }),
                    1 => json!({ "kind": kind, "uris": (0..rng.below(5)).map(|_| json!(format!("file:///{}", rng.text(20)))).collect::<Vec<_>>() }),
                    2 => json!({ "kind": kind, "png": rng.text(400) }),
                    _ => rng.value(&["kind", "text", "uris", "png"], 1),
                }
            })
            .collect();
        let text = match rng.below(4) {
            0 => rng.value(&["version", "items"], 0).to_string(),
            1 => rng.text(80),
            _ => json!({ "version": rng.number(), "items": items }).to_string(),
        };
        let pinned = crate::clipboard::parse_pinned(&text);
        assert!(pinned.len() <= crate::clipboard::MAX_PINNED, "seed {seed}");
    }
}

// --- the notification centre kept across a restart of the shell ----------------------------------------

#[test]
fn the_kept_notifications_file_survives_any_content() {
    use crate::notestore::{carried_over, decode, encode, restore, Kept, Snapshot, MAX_BYTES, MAX_FILES, MAX_NOTES, MAX_RESTARTS, SERVICE_IDS};
    use boswas_services::{Notification, Urgency};
    const SESSION: &str = "77:123456";
    const TOP: &[&str] = &["version", "session", "next_id", "next_own_id", "unread", "dnd", "notes"];
    const FIELDS: &[&str] = &[
        "id", "app", "icon", "entry", "summary", "body", "actions", "urgency", "timeout_ms", "progress", "time", "open", "file", "restarts",
    ];
    let note = |id: u32, app: &str| Notification {
        id,
        app_name: app.into(),
        app_icon: "mail-unread".into(),
        desktop_entry: Some("org.example.Mail".into()),
        summary: "A summary".into(),
        body: "Two lines\nof body".into(),
        actions: vec![("default".into(), "Open".into()), ("reply".into(), "Reply".into())],
        urgency: Urgency::Normal,
        timeout_ms: Some(8000),
        transient: false,
        progress: Some(40),
        time: 1_767_000_000,
        replaces_existing: false,
    };
    let mut own = note(u32::MAX - 1, "Boswas OS");
    own.desktop_entry = None;
    let valid = encode(
        SESSION,
        &Snapshot {
            next_id: 9,
            next_own_id: u32::MAX - 2,
            unread: 2,
            dnd: false,
            notes: vec![
                Kept { note: note(3, "Mail"), open: true, file: None, restarts: 0 },
                Kept { note: note(8, "Chat"), open: false, file: None, restarts: 1 },
                Kept { note: own, open: true, file: Some("/home/asha/Pictures/Screenshots/a.png".into()), restarts: 0 },
            ],
        },
    )
    .unwrap();
    let document: Value = serde_json::from_str(&valid).unwrap();
    assert!(decode(&valid, SESSION).is_some(), "the unchanged file is read");
    let mut accepted = 0;
    for seed in 0..ROUNDS * 3 {
        let mut rng = Rng::new(seed);
        let text = match rng.below(6) {
            0 => rng.value(&[TOP, FIELDS].concat(), 0).to_string(),
            1 => rng.text(80),
            2 => {
                // The file's bytes: a bit turned, cut short, something added.
                let mut bytes = valid.clone().into_bytes();
                for _ in 0..1 + rng.below(3) {
                    match rng.below(3) {
                        0 => {
                            let at = rng.below(bytes.len());
                            bytes[at] ^= 1 << rng.below(8);
                        }
                        1 => bytes.truncate(rng.below(bytes.len() + 1)),
                        _ => bytes.extend(rng.bytes(16)),
                    }
                }
                String::from_utf8_lossy(&bytes).into_owned()
            }
            _ => {
                // The document with one to three of its values replaced.
                let mut copy = document.clone();
                for _ in 0..1 + rng.below(3) {
                    let value = match rng.below(5) {
                        0 => Value::String(rng.text(12)),
                        1 => rng.number(),
                        2 => Value::Bool(rng.chance(2)),
                        3 => json!(*rng.pick(&[0u64, 1, 2, 3, 100, 101, 4_294_967_295, 4_294_967_296, 2_147_483_647, 2_147_483_646])),
                        _ => rng.value(FIELDS, 2),
                    };
                    if rng.chance(3) {
                        copy[*rng.pick(TOP)] = value;
                    } else {
                        let index = rng.below(4);
                        if let Some(entry) = copy["notes"].get_mut(index).and_then(Value::as_object_mut) {
                            entry.insert((*rng.pick(FIELDS)).to_owned(), value);
                        }
                    }
                }
                if rng.chance(6) {
                    // Many copies of an entry: over the centre's limit, or ids twice.
                    let entry = copy["notes"][0].clone();
                    let many: Vec<Value> = (0..rng.below(300)).map(|_| entry.clone()).collect();
                    copy["notes"] = many.into();
                }
                copy.to_string()
            }
        };
        let session = if rng.chance(12) { rng.text(6) } else { SESSION.to_owned() };
        let Some(snapshot) = decode(&text, &session) else {
            continue;
        };
        accepted += 1;
        assert_eq!(session, SESSION, "seed {seed}: only this sign-in's file is read");
        assert!(text.len() <= MAX_BYTES && snapshot.notes.len() <= MAX_NOTES && snapshot.unread <= snapshot.notes.len(), "seed {seed}");
        assert!(snapshot.next_id >= 1 && snapshot.next_id < SERVICE_IDS && snapshot.next_own_id >= SERVICE_IDS, "seed {seed}");
        let mut ids: Vec<u32> = snapshot.notes.iter().map(|kept| kept.note.id).collect();
        ids.sort_unstable();
        ids.dedup();
        assert_eq!(ids.len(), snapshot.notes.len(), "seed {seed}: each id once");
        for kept in &snapshot.notes {
            let note = &kept.note;
            let own = note.id >= SERVICE_IDS;
            assert!(note.id != 0 && (own || note.id < snapshot.next_id), "seed {seed}");
            assert!(!note.transient && !note.replaces_existing && kept.restarts <= MAX_RESTARTS, "seed {seed}");
            assert!(note.app_name.chars().count() <= 128 && note.summary.chars().count() <= 256 && note.body.chars().count() <= 4096, "seed {seed}");
            for (text, multiline) in [(&note.app_name, false), (&note.summary, false), (&note.body, true)] {
                assert!(!text.chars().any(|c| (c.is_control() && !(multiline && c == '\n')) || c == '\u{202e}'), "seed {seed}: {text:?}");
            }
            assert!(note.actions.len() <= 16 && note.progress.is_none_or(|value| value <= 100), "seed {seed}");
            assert!(note.desktop_entry.as_deref().is_none_or(|entry| !entry.contains('/')), "seed {seed}");
            assert!(kept.file.as_deref().is_none_or(|file| own && file.is_absolute()), "seed {seed}: {:?}", kept.file);
        }
        // What was read can be written again and reads back the same.
        let again = encode(&session, &snapshot).unwrap_or_else(|| panic!("seed {seed}: not written again"));
        assert_eq!(decode(&again, &session).as_ref(), Some(&snapshot), "seed {seed}");
        // And it is restored without ado, whatever the clock says.
        let random = rng.next();
        let now = *rng.pick(&[0, 1_767_000_003, u64::MAX, random]);
        let restored = restore(carried_over(snapshot.clone()), now);
        assert!(restored.history.len() <= snapshot.notes.len() && restored.unread <= restored.history.len(), "seed {seed}");
        assert!(restored.files.len() <= MAX_FILES && restored.next_own_id >= SERVICE_IDS, "seed {seed}");
        assert!(restored.service.open.iter().all(|open| open.id < restored.service.next_id && open.id < SERVICE_IDS), "seed {seed}");
        assert!(restored.history.iter().all(|note| note.id >= SERVICE_IDS || note.id <= restored.last_id), "seed {seed}");
    }
    assert!(accepted > 50, "some changes leave a valid file: {accepted}");
}

// --- the saved desktop layout and the compositor's messages --------------------------------------------

#[test]
fn the_desktop_layout_and_control_messages_survive_any_content() {
    const MESSAGE_KEYS: &[&str] = &[
        "event", "data", "windows", "id", "app_id", "title", "workspace", "workspaces", "active", "scheme", "accent",
        "enabled", "layout", "capturing", "locked", "outputs", "name", "focused", "minimized", "night_light",
    ];
    for seed in 0..ROUNDS {
        let mut rng = Rng::new(seed);
        let layout = rng.value(&["sort", "icons", "x", "y", "name", "column", "row"], 0);
        let _ = crate::desktop_files::Saved::parse(&layout.to_string());
        let _ = crate::desktop_files::Saved::parse(&rng.text(60));
        let message = match rng.below(3) {
            0 => rng.value(MESSAGE_KEYS, 0),
            _ => {
                let event = *rng.pick(&["windows", "workspace", "appearance", "night-light", "layout", "capturing",
                                        "locked", "outputs", "unknown", ""]);
                json!({ "event": event, "data": rng.value(MESSAGE_KEYS, 1) })
            }
        };
        let _ = crate::control::parse_message(&message);
    }
}

// --- the list of recently used files ---------------------------------------------------------------

const RECENT: &str = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<xbel version=\"1.0\"\n      xmlns:bookmark=\"http://www.freedesktop.org/standards/desktop-bookmarks\"\n      xmlns:mime=\"http://www.freedesktop.org/standards/shared-mime-info\"\n>\n  <bookmark href=\"file:///home/asha/Documents/R&amp;D%20plan.odt\" added=\"2026-12-01T09:00:00.000000Z\" modified=\"2026-12-29T10:15:00.123456Z\" visited=\"2026-12-29T10:15:00.123456Z\">\n    <info>\n      <metadata owner=\"http://freedesktop.org\">\n        <mime:mime-type type=\"application/vnd.oasis.opendocument.text\"/>\n        <bookmark:applications>\n          <bookmark:application name=\"LibreOffice\" exec=\"&apos;soffice %u&apos;\" modified=\"2026-12-29T10:15:00.123456Z\" count=\"3\"/>\n        </bookmark:applications>\n      </metadata>\n    </info>\n  </bookmark>\n  <bookmark href=\"file:///home/asha/Pictures/secret.png\" visited=\"2026-12-28T08:00:00Z\">\n    <info>\n      <metadata owner=\"http://freedesktop.org\">\n        <bookmark:private/>\n      </metadata>\n    </info>\n  </bookmark>\n  <bookmark href=\"file://localhost/home/asha/notes.txt\"/>\n</xbel>\n";

#[test]
fn the_list_of_recent_files_survives_any_content() {
    use crate::recent::{candidates, local_path, parse, MAX_BOOKMARKS, MAX_CANDIDATES};
    use std::path::Component;
    let good = parse(RECENT).unwrap();
    assert_eq!((good.len(), good.iter().filter(|b| b.private).count()), (3, 1));
    const PIECES: &[&str] = &[
        "<", ">", "</", "/>", "<bookmark", "</bookmark>", "<xbel>", "</xbel>", "href=\"", "\"", "'", "=", "&", "&amp;", "&lt;", "&#x41;", "&#0;",
        "&#xD800;", "&#99999999;", "&bomb;", ";", "<!--", "-->", "<![CDATA[", "]]>", "<?xml", "?>", "<!DOCTYPE xbel [", "<!ENTITY a \"&a;&a;\">", "]>",
        "file://", "file:///", "localhost", "/../", "/./", "//", "%", "%2e%2e", "%00", "%2F", "%zz", "?", "#", "private", "<bookmark:private/>",
        "visited=\"2026-12-29T10:15:00Z\"", "visited=\"x\"", "\u{0}", "\u{feff}", "\u{202e}", "é", "😀", " ", "\n", "\t",
    ];
    let mut accepted = 0;
    for seed in 0..ROUNDS * 2 {
        let mut rng = Rng::new(seed);
        // The good list, changed in a few places; or pieces thrown together.
        let text = if rng.chance(4) {
            (0..rng.below(60)).map(|_| *rng.pick(PIECES)).collect::<String>()
        } else {
            let mut text = RECENT.to_owned();
            for _ in 0..1 + rng.below(4) {
                let mut at = rng.below(text.len() + 1);
                while !text.is_char_boundary(at) {
                    at -= 1;
                }
                match rng.below(5) {
                    0 => text.insert_str(at, rng.pick::<&str>(PIECES)),
                    1 => text.truncate(at),
                    2 => {
                        let mut end = (at + rng.below(40)).min(text.len());
                        while !text.is_char_boundary(end) {
                            end -= 1;
                        }
                        text.replace_range(at..end, "");
                    }
                    3 => text.insert_str(at, &rng.text(12)),
                    _ => {
                        let piece = rng.pick(PIECES).repeat(rng.below(200));
                        text.insert_str(at, &piece);
                    }
                }
            }
            text
        };
        let Ok(bookmarks) = parse(&text) else {
            continue;
        };
        accepted += 1;
        assert!(bookmarks.len() <= MAX_BOOKMARKS, "seed {seed}");
        let mut end = 0;
        for bookmark in &bookmarks {
            // Each entry is a piece of the text, after the one before it,
            // and that piece is a `<bookmark>` from its first to its last byte.
            assert!(bookmark.span.start >= end && bookmark.span.end <= text.len() && bookmark.span.start < bookmark.span.end, "seed {seed}");
            let piece = &text[bookmark.span.clone()];
            assert!(piece.starts_with("<bookmark") && piece.ends_with('>'), "seed {seed}: {piece:?}");
            assert!(bookmark.at >= 0, "seed {seed}");
            end = bookmark.span.end;
        }
        // What is taken for showing is an absolute path without `..`, a
        // NUL or a hidden part, each once.
        let found = candidates(&bookmarks, None, 1_798_545_600);
        assert!(found.len() <= MAX_CANDIDATES && found.len() <= bookmarks.len(), "seed {seed}");
        for (path, at) in &found {
            let text = path.to_string_lossy();
            assert!(path.is_absolute() && !text.contains('\0') && *at <= 1_798_545_600, "seed {seed}: {path:?}");
            assert!(path.components().skip(1).all(|c| matches!(c, Component::Normal(part) if !part.to_string_lossy().starts_with('.'))), "seed {seed}: {path:?}");
            assert_eq!(found.iter().filter(|(other, _)| other == path).count(), 1, "seed {seed}");
        }
    }
    assert!(accepted > 50, "some changes leave a list: {accepted}");
    // Addresses on their own.
    for seed in 0..ROUNDS * 2 {
        let mut rng = Rng::new(seed);
        let href = format!("{}{}", rng.pick(&["file://", "file:///", "file:/", "FILE://localhost/", "file://host/", "http://", ""]), rng.text(24));
        if let Some(path) = local_path(&href) {
            assert!(path.is_absolute() && path.components().all(|c| matches!(c, Component::RootDir | Component::Normal(_))), "{href:?} -> {path:?}");
            assert!(!path.to_string_lossy().contains('\0'), "{href:?}");
        }
    }
}
