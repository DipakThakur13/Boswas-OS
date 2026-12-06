//! Fuzz-style tests of the shell's parsers of untrusted input: the shared
//! background file (written by the desktop, read by the lock screen),
//! desktop entries, the emoji panel's and the clipboard history's files, the
//! saved desktop layout, and the compositor's control messages.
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
