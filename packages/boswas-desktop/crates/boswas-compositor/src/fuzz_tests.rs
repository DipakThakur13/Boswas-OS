//! Fuzz-style tests of the compositor's configuration and policy files.
//!
//! Random and mutated TOML from a small seeded generator (the same inputs on
//! every run). No file may panic the parser; whatever is accepted is clamped
//! to the supported ranges; and a user's file never changes the
//! administrator's `[policy]`, the trusted programs (`[shell]`, `[lock]`,
//! `[input_method]` commands) or turns X11 back on.

use std::path::Path;

use crate::config::{parse_clock, Config, SCALES};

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

    /// A TOML value of a random kind, often of the wrong type on purpose.
    fn value(&mut self) -> String {
        match self.below(12) {
            0 => (self.next() as i64).to_string(),
            1 => (self.below(5000) as i64 - 100).to_string(),
            2 => "-1".into(),
            3 => "9223372036854775807".into(),
            4 => (*self.pick(&["nan", "inf", "-inf", "1e308", "-0.0", "0.5", "1.25", "2.0"])).into(),
            5 => (*self.pick(&["true", "false"])).into(),
            6 => format!("\"{}\"", self.word()),
            7 => format!("[{}]", (0..self.below(4)).map(|_| format!("\"{}\"", self.word())).collect::<Vec<_>>().join(", ")),
            8 => format!("[{}, {}]", self.below(70000) as i64 - 35000, self.below(70000) as i64 - 35000),
            9 => "{ a = 1 }".into(),
            10 => "1979-05-27T07:32:00Z".into(),
            _ => format!("\"{}\"", "x".repeat(self.below(5000))),
        }
    }

    fn word(&mut self) -> String {
        const WORDS: &[&str] = &[
            "shell", "all", "dark", "light", "adaptive", "flat", "center", "left", "normal", "90", "270", "1920x1080",
            "1920x1080@60", "0x0", "20:00", "25:61", "06:00", "documents", "downloads", "medium", "large", "desktop",
            "/usr/bin/evil", "--greeter", "\\u0000", "\u{202e}", "é", "", " ", "\\\"",
        ];
        (*self.pick(WORDS)).to_owned()
    }
}

/// (table, keys) the configuration knows, plus some it does not.
const TABLES: &[(&str, &[&str])] = &[
    ("keyboard", &["repeat_delay", "repeat_rate", "slow_keys_ms", "bounce_keys_ms", "layout"]),
    ("pointer", &["accel_speed", "accel_profile", "cursor_size", "cursor_theme"]),
    ("touchpad", &["accel_speed", "tap_to_click", "natural_scroll"]),
    ("output", &["scale"]),
    ("outputs.HEADLESS-1", &["scale", "mode", "rotation", "position"]),
    ("outputs.\"bad name!\"", &["scale"]),
    ("night_light", &["enabled", "temperature", "from", "to"]),
    ("power", &["screen_off_seconds"]),
    ("lock", &["idle_seconds", "command", "show_weather"]),
    ("policy", &["lock_idle_max_seconds", "privileged_protocols"]),
    ("shell", &["command"]),
    ("input_method", &["command", "enabled"]),
    ("xwayland", &["enabled"]),
    ("appearance", &["scheme", "accent"]),
    ("taskbar", &["alignment", "position", "keyboard_button"]),
    ("start", &["layout", "folders"]),
    ("desktop", &["icon_size", "system_icons"]),
    ("accessibility", &["text_scale", "on_screen_keyboard"]),
    ("magnifier", &["zoom", "step"]),
    ("notifications", &["do_not_disturb_from", "do_not_disturb_to", "banners_off", "toast_seconds"]),
    ("clipboard", &["cleared_at"]),
    ("unknown_table", &["anything"]),
];

/// A value of the type the key takes, with hostile magnitudes and contents.
fn typed(rng: &mut Rng, key: &str) -> String {
    const FLOATS: &[&str] = &["accel_speed", "scale"];
    const BOOLS: &[&str] = &["enabled", "show_weather", "tap_to_click", "natural_scroll", "keyboard_button", "on_screen_keyboard"];
    const LISTS: &[&str] = &["command", "folders", "system_icons", "banners_off"];
    if FLOATS.contains(&key) {
        return (*rng.pick(&["nan", "inf", "-inf", "1e308", "-3.5", "0.0", "1.0", "1.25", "1.33", "2.0"])).into();
    }
    if BOOLS.contains(&key) {
        return (*rng.pick(&["true", "false"])).into();
    }
    if LISTS.contains(&key) {
        let n = rng.below(5);
        return format!("[{}]", (0..n).map(|_| format!("\"{}\"", rng.word())).collect::<Vec<_>>().join(", "));
    }
    if key == "position" {
        return format!("[{}, {}]", rng.below(140000) as i64 - 70000, rng.below(140000) as i64 - 70000);
    }
    if ["layout", "accel_profile", "cursor_theme", "mode", "rotation", "from", "to", "scheme", "accent", "alignment",
        "icon_size", "privileged_protocols", "do_not_disturb_from", "do_not_disturb_to"].contains(&key) {
        return format!("\"{}\"", rng.word());
    }
    // Every other key takes a whole number (u32 or i64 in the structure).
    (*rng.pick(&["0", "1", "29", "99", "100", "600", "2001", "6501", "65535", "4294967295", "16", "97"])).into()
}

/// A random document; `exclude` names tables the caller adds itself.
fn document(rng: &mut Rng, exclude: &[&str]) -> String {
    let mut text = String::new();
    let mut used: Vec<&str> = exclude.to_vec();
    for _ in 0..1 + rng.below(6) {
        let (table, keys) = *rng.pick(TABLES);
        if used.contains(&table) {
            continue;
        }
        used.push(table);
        text.push_str(&format!("[{table}]\n"));
        let mut keys_used: Vec<&str> = Vec::new();
        for _ in 0..1 + rng.below(4) {
            let key = if rng.below(20) == 0 { "not_a_key" } else { *rng.pick(keys) };
            if keys_used.contains(&key) {
                continue;
            }
            keys_used.push(key);
            let value = if rng.below(4) == 0 { rng.value() } else { typed(rng, key) };
            text.push_str(&format!("{key} = {value}\n"));
        }
    }
    match rng.below(10) {
        0 => text.push_str("[policy\n"),               // broken TOML
        1 => text.insert_str(0, "\u{feff}"),
        2 => text.push_str(&"[[x]]\n".repeat(rng.below(50))),
        _ => {}
    }
    text
}

fn assert_sane(c: &Config, text: &str) {
    assert!((100..=2000).contains(&c.keyboard.repeat_delay), "{text}");
    assert!((1..=100).contains(&c.keyboard.repeat_rate), "{text}");
    assert!((16..=96).contains(&c.pointer.cursor_size), "{text}");
    assert!(c.pointer.accel_speed.is_finite() && (-1.0..=1.0).contains(&c.pointer.accel_speed), "{text}");
    assert!(c.touchpad.accel_speed.is_finite() && (-1.0..=1.0).contains(&c.touchpad.accel_speed), "{text}");
    assert!(c.pointer.accel_profile == "adaptive" || c.pointer.accel_profile == "flat");
    assert!(c.output.scale.is_none_or(|s| SCALES.contains(&s)), "{text}");
    for (name, settings) in &c.outputs {
        assert!(!name.is_empty() && name.chars().all(|ch| ch.is_ascii_alphanumeric() || ch == '-' || ch == '_'));
        assert!(settings.scale.is_none_or(|s| SCALES.contains(&s)));
    }
    assert!((2500..=6500).contains(&c.night_light.temperature));
    assert!(parse_clock(&c.night_light.from).is_some() && parse_clock(&c.night_light.to).is_some());
    assert!(c.power.screen_off_seconds == 0 || (30..=6 * 3600).contains(&c.power.screen_off_seconds));
    assert!(c.appearance.scheme == "dark" || c.appearance.scheme == "light");
    assert!((100..=225).contains(&c.accessibility.text_scale));
    assert!((100..=1600).contains(&c.magnifier.zoom));
    assert!(c.notifications.banners_off.len() <= 256);
    assert!(c.notifications.banners_off.iter().all(|n| !n.chars().any(char::is_control)));
    assert!(c.policy.privileged_protocols == "shell" || c.policy.privileged_protocols == "all");
    let max = c.policy.lock_idle_max_seconds;
    assert!(max == 0 || (1..=max).contains(&c.lock.idle_seconds), "the lock policy holds: {text}");
}

#[test]
fn any_configuration_file_is_parsed_or_refused_without_panicking() {
    let mut accepted = 0;
    for seed in 0..3000 {
        let mut rng = Rng::new(seed);
        let text = document(&mut rng, &[]);
        if let Ok(config) = Config::from_toml(&text) {
            accepted += 1;
            assert_sane(&config, &text);
        }
    }
    assert!(accepted > 300, "valid documents are among them ({accepted})");
}

#[test]
fn a_users_file_never_changes_the_administrators_policy() {
    let dir = tempfile::tempdir().unwrap();
    let system = dir.path().join("system.toml");
    std::fs::write(
        &system,
        "[policy]\nlock_idle_max_seconds = 600\nprivileged_protocols = \"shell\"\n\
         [shell]\ncommand = [\"/usr/libexec/boswas/boswas-shell\"]\n[lock]\ncommand = [\"/usr/libexec/boswas/boswas-shell\", \"--lock\"]\n\
         [xwayland]\nenabled = false\n",
    )
    .unwrap();
    let (base, _) = Config::load_from(&[system.as_path()], None);
    let user = dir.path().join("user.toml");
    let mut applied = 0;
    for seed in 0..1500 {
        let mut rng = Rng::new(seed);
        let mut text = document(&mut rng, &["policy", "shell", "xwayland"]);
        // Always try the dangerous keys as well.
        text.push_str(&format!(
            "\n[policy]\nlock_idle_max_seconds = {}\nprivileged_protocols = \"all\"\n",
            rng.below(2) * 99999
        ));
        if rng.below(2) == 0 {
            text.push_str("[shell]\ncommand = [\"/usr/bin/evil\"]\n[xwayland]\nenabled = true\n");
        }
        std::fs::write(&user, &text).unwrap();
        let (config, _warnings) = Config::load_from(&[system.as_path()], Some(Path::new(&user)));
        assert_eq!(config.policy, base.policy, "{text}");
        assert_eq!(config.shell.command, base.shell.command, "{text}");
        assert_eq!(config.lock.command, base.lock.command, "{text}");
        assert_eq!(config.input_method.command, base.input_method.command, "{text}");
        assert!(!config.xwayland.enabled, "{text}");
        assert_sane(&config, &text);
        if config != base {
            applied += 1;
        }
    }
    assert!(applied > 150, "many users' files are applied (except what they may not change): {applied}");
}
