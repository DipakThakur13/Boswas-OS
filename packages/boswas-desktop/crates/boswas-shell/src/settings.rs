//! The desktop's settings as the compositor passes them on: the look, and
//! the taskbar, Start, notification, desktop icon and lock screen settings of
//! `compositor.toml` (boswas-compositor(1), CONFIGURATION). They arrive with the `config`
//! event at start and after every `reload-config`. What arrives comes from
//! files of the user and is read leniently: anything missing or of the
//! wrong kind keeps its default.

use serde_json::Value;

/// The palette hues the accent can take (`[appearance] accent`).
pub const ACCENTS: [&str; 10] = ["lilac", "green", "iris", "azure", "sky", "mint", "sun", "coral", "orchid", "slate"];

#[derive(Clone, Debug, PartialEq)]
pub struct Desktop {
    pub light: bool,
    pub wallpaper: String,
    pub reduced_motion: bool,
    pub accent: String,
    /// Materials show the blurred wallpaper through their tint.
    pub transparency: bool,
    /// The user's desktop preset is a high-contrast one: glass is off as
    /// with transparency off (the compositor reads the preset record).
    pub high_contrast: bool,
    /// The contrast theme (`[accessibility] contrast_theme`): one of the
    /// token file's, or `none`.
    pub contrast: String,
    /// Text size in percent, 100 to 225.
    pub text_scale: u32,
    /// The on-screen keyboard is shown (Accessibility > Keyboard): from
    /// sign-in on, and when the setting changes.
    pub on_screen_keyboard: bool,
    pub taskbar: Taskbar,
    pub start: Start,
    pub notifications: Notifications,
    /// The lock screen shows the weather (`[lock] show_weather`).
    pub lock_weather: bool,
    /// The clipboard history is kept (`[clipboard] history`).
    pub clipboard_history: bool,
    /// When Settings last cleared the clipboard data (`[clipboard]
    /// cleared_at`, Unix seconds; 0 never).
    pub clipboard_cleared_at: i64,
    /// The icons on the wallpaper (`[desktop]`).
    pub icons: DesktopIcons,
    /// The pointer size (`[pointer] cursor_size`, 16 to 96; 0 when the
    /// compositor did not say), for the programs the shell starts.
    pub cursor_size: u32,
    /// Switch user can be offered (the compositor has the program that
    /// starts another person's sign-in screen; switchuser.rs).
    pub switch_user: bool,
}

/// A system icon the desktop can show besides the desktop folder's files.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SystemIcon {
    Home,
    Trash,
    /// This device: the whole file system in Files.
    Computer,
}

impl SystemIcon {
    pub const ALL: [SystemIcon; 3] = [SystemIcon::Home, SystemIcon::Trash, SystemIcon::Computer];

    pub fn key(self) -> &'static str {
        match self {
            SystemIcon::Home => "home",
            SystemIcon::Trash => "trash",
            SystemIcon::Computer => "computer",
        }
    }

    fn from_key(key: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|i| i.key() == key)
    }
}

/// The size of the desktop's icons (View > Small, Medium, Large icons).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum IconSize {
    Small,
    Medium,
    Large,
}

impl IconSize {
    pub const ALL: [IconSize; 3] = [IconSize::Large, IconSize::Medium, IconSize::Small];

    pub fn key(self) -> &'static str {
        match self {
            IconSize::Small => "small",
            IconSize::Medium => "medium",
            IconSize::Large => "large",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            IconSize::Small => "Small icons",
            IconSize::Medium => "Medium icons",
            IconSize::Large => "Large icons",
        }
    }

    /// The icon's side in logical pixels.
    pub fn pixels(self) -> f32 {
        match self {
            IconSize::Small => 32.0,
            IconSize::Medium => 48.0,
            IconSize::Large => 96.0,
        }
    }

    fn from_key(key: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|s| s.key() == key)
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct DesktopIcons {
    /// The desktop folder's files and folders are shown.
    pub icons: bool,
    pub system_icons: Vec<SystemIcon>,
    pub size: IconSize,
    pub auto_arrange: bool,
    pub align_to_grid: bool,
}

impl Default for DesktopIcons {
    fn default() -> Self {
        Self {
            icons: true,
            system_icons: vec![SystemIcon::Trash],
            size: IconSize::Medium,
            auto_arrange: false,
            align_to_grid: true,
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Taskbar {
    /// Start and the applications at the left edge instead of centred.
    pub left: bool,
    pub auto_hide: bool,
    pub task_view: bool,
    pub clock_seconds: bool,
    pub badges: bool,
    /// The windows of every desktop, not only of the current one.
    pub all_desktops: bool,
    /// The widgets button (the weather) at the left end.
    pub widgets: bool,
    /// Search beside Start (Personalization > Taskbar > Search, ADR-0077).
    pub search: SearchButton,
    /// The edge of the screen the taskbar is at (`[taskbar] position`): the
    /// bottom or the top. What opens from it follows (edge.rs).
    pub edge: crate::edge::Edge,
    /// A button beside the notification area that shows and hides the
    /// on-screen keyboard (Personalization > Taskbar).
    pub keyboard_button: bool,
}

/// Search on the taskbar, as Windows offers it: a search box, a search
/// button, or nothing (Super+S and Start's own box search all the same).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum SearchButton {
    #[default]
    Box,
    Icon,
    Hidden,
}

impl SearchButton {
    /// From the compositor's `taskbar.search`: `box`, `icon` or `hidden`.
    pub fn parse(value: Option<&str>) -> Self {
        match value {
            Some("icon") => Self::Icon,
            Some("hidden") => Self::Hidden,
            _ => Self::Box,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StartLayout {
    Default,
    MorePins,
    MoreRecommendations,
}

/// The folders and places Start can show next to the power button.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Folder {
    Settings,
    Files,
    Documents,
    Downloads,
    Music,
    Pictures,
    Videos,
}

impl Folder {
    pub const ALL: [Folder; 7] = [Folder::Settings, Folder::Files, Folder::Documents, Folder::Downloads, Folder::Music, Folder::Pictures, Folder::Videos];

    pub fn key(self) -> &'static str {
        match self {
            Folder::Settings => "settings",
            Folder::Files => "files",
            Folder::Documents => "documents",
            Folder::Downloads => "downloads",
            Folder::Music => "music",
            Folder::Pictures => "pictures",
            Folder::Videos => "videos",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Folder::Settings => "Settings",
            Folder::Files => "Files",
            Folder::Documents => "Documents",
            Folder::Downloads => "Downloads",
            Folder::Music => "Music",
            Folder::Pictures => "Pictures",
            Folder::Videos => "Videos",
        }
    }

    pub fn icon(self) -> &'static str {
        match self {
            Folder::Settings => "preferences-system-symbolic",
            Folder::Files => "system-file-manager-symbolic",
            Folder::Documents => "folder-documents-symbolic",
            Folder::Downloads => "folder-download-symbolic",
            Folder::Music => "folder-music-symbolic",
            Folder::Pictures => "folder-pictures-symbolic",
            Folder::Videos => "folder-videos-symbolic",
        }
    }

    /// The XDG user directory behind a folder (`None` for Settings and
    /// Files, which are programs).
    pub fn xdg_name(self) -> Option<&'static str> {
        match self {
            Folder::Documents => Some("DOCUMENTS"),
            Folder::Downloads => Some("DOWNLOAD"),
            Folder::Music => Some("MUSIC"),
            Folder::Pictures => Some("PICTURES"),
            Folder::Videos => Some("VIDEOS"),
            Folder::Settings | Folder::Files => None,
        }
    }

    fn from_key(key: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|f| f.key() == key)
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Start {
    pub layout: StartLayout,
    pub recently_added: bool,
    pub most_used: bool,
    /// "Recommended" also shows the files opened most recently (`[start]
    /// recent_files`); off, the shared list is not read at all.
    pub recent_files: bool,
    pub folders: Vec<Folder>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Notifications {
    pub do_not_disturb: bool,
    pub scheduled: bool,
    pub from: String,
    pub to: String,
    pub banners_off: Vec<String>,
    pub toast_seconds: u32,
}

impl Default for Desktop {
    fn default() -> Self {
        Self {
            light: false,
            wallpaper: String::new(),
            reduced_motion: false,
            accent: ACCENTS[0].into(),
            transparency: true,
            high_contrast: false,
            contrast: "none".into(),
            text_scale: 100,
            on_screen_keyboard: false,
            taskbar: Taskbar::default(),
            start: Start::default(),
            notifications: Notifications::default(),
            lock_weather: true,
            clipboard_history: true,
            clipboard_cleared_at: 0,
            icons: DesktopIcons::default(),
            cursor_size: 0,
            switch_user: false,
        }
    }
}

impl Default for Taskbar {
    fn default() -> Self {
        Self {
            left: false,
            auto_hide: false,
            task_view: true,
            clock_seconds: false,
            badges: true,
            all_desktops: false,
            widgets: true,
            search: SearchButton::Box,
            edge: crate::edge::Edge::Bottom,
            keyboard_button: false,
        }
    }
}

impl Default for Start {
    fn default() -> Self {
        Self {
            layout: StartLayout::Default,
            recently_added: true,
            most_used: true,
            recent_files: true,
            folders: vec![Folder::Settings, Folder::Files],
        }
    }
}

impl Default for Notifications {
    fn default() -> Self {
        Self {
            do_not_disturb: false,
            scheduled: false,
            from: "22:00".into(),
            to: "07:00".into(),
            banners_off: Vec::new(),
            toast_seconds: 5,
        }
    }
}

/// Plain text of at most `limit` characters, without control characters.
fn text(value: &Value, limit: usize) -> Option<String> {
    let text = value.as_str()?;
    (text.chars().count() <= limit && !text.chars().any(char::is_control)).then(|| text.to_owned())
}

fn flag(value: &Value, default: bool) -> bool {
    value.as_bool().unwrap_or(default)
}

/// Parses `HH:MM` into minutes after midnight.
pub fn parse_clock(text: &str) -> Option<u32> {
    let (h, m) = text.split_once(':')?;
    if h.len() != 2 || m.len() != 2 {
        return None;
    }
    let (h, m): (u32, u32) = (h.parse().ok()?, m.parse().ok()?);
    (h < 24 && m < 60).then_some(h * 60 + m)
}

impl Desktop {
    /// Reads the `config` event (or the `appearance` part of the
    /// `subscribe` reply). `None` when it carries no scheme at all.
    pub fn parse(value: &Value) -> Option<Self> {
        let d = Self::default();
        let light = value.get("scheme")?.as_str()? == "light";
        let taskbar = &value["taskbar"];
        let start = &value["start"];
        let notes = &value["notifications"];
        let desk = &value["desktop"];
        let system_icons = match desk["system_icons"].as_array() {
            Some(list) => {
                let mut out: Vec<SystemIcon> = Vec::new();
                for icon in list.iter().filter_map(Value::as_str).filter_map(SystemIcon::from_key) {
                    if !out.contains(&icon) {
                        out.push(icon);
                    }
                }
                out
            }
            None => d.icons.system_icons.clone(),
        };
        let accent = text(&value["accent"], 16).filter(|a| ACCENTS.contains(&a.as_str())).unwrap_or(d.accent);
        let layout = match start["layout"].as_str() {
            Some("more_pins") => StartLayout::MorePins,
            Some("more_recommendations") => StartLayout::MoreRecommendations,
            _ => StartLayout::Default,
        };
        let folders = match start["folders"].as_array() {
            Some(list) => {
                let mut out: Vec<Folder> = Vec::new();
                for folder in list.iter().filter_map(Value::as_str).filter_map(Folder::from_key) {
                    if !out.contains(&folder) {
                        out.push(folder);
                    }
                }
                out
            }
            None => d.start.folders.clone(),
        };
        let clock = |value: &Value, default: &str| text(value, 5).filter(|t| parse_clock(t).is_some()).unwrap_or_else(|| default.to_owned());
        let banners_off = notes["banners_off"]
            .as_array()
            .map(|list| list.iter().take(256).filter_map(|v| text(v, 128)).collect())
            .unwrap_or_default();
        Some(Self {
            light,
            wallpaper: text(&value["wallpaper"], 4096).unwrap_or_default(),
            reduced_motion: flag(&value["reduced_motion"], false),
            accent,
            transparency: flag(&value["transparency"], true),
            high_contrast: flag(&value["high_contrast"], false),
            contrast: value["contrast"]
                .as_str()
                .filter(|name| boswas_ui::tokens::CONTRAST_THEMES.contains(name))
                .unwrap_or("none")
                .to_owned(),
            text_scale: value["text_scale"].as_u64().map_or(100, |s| s.clamp(100, 225) as u32),
            on_screen_keyboard: flag(&value["on_screen_keyboard"], false),
            taskbar: Taskbar {
                left: taskbar["alignment"].as_str() == Some("left"),
                auto_hide: flag(&taskbar["auto_hide"], d.taskbar.auto_hide),
                task_view: flag(&taskbar["task_view"], d.taskbar.task_view),
                clock_seconds: flag(&taskbar["clock_seconds"], d.taskbar.clock_seconds),
                badges: flag(&taskbar["badges"], d.taskbar.badges),
                all_desktops: taskbar["windows"].as_str() == Some("all"),
                widgets: flag(&taskbar["widgets"], d.taskbar.widgets),
                search: SearchButton::parse(taskbar["search"].as_str()),
                edge: crate::edge::Edge::parse(taskbar["position"].as_str()),
                keyboard_button: flag(&taskbar["keyboard_button"], false),
            },
            start: Start {
                layout,
                recently_added: flag(&start["recently_added"], d.start.recently_added),
                most_used: flag(&start["most_used"], d.start.most_used),
                recent_files: flag(&start["recent_files"], d.start.recent_files),
                folders,
            },
            notifications: Notifications {
                do_not_disturb: flag(&notes["do_not_disturb"], false),
                scheduled: flag(&notes["scheduled"], false),
                from: clock(&notes["from"], &d.notifications.from),
                to: clock(&notes["to"], &d.notifications.to),
                banners_off,
                toast_seconds: notes["toast_seconds"].as_u64().map_or(5, |s| s.clamp(1, 300) as u32),
            },
            lock_weather: flag(&value["lock"]["show_weather"], d.lock_weather),
            clipboard_history: flag(&value["clipboard"]["history"], d.clipboard_history),
            clipboard_cleared_at: value["clipboard"]["cleared_at"].as_i64().filter(|t| *t >= 0).unwrap_or(d.clipboard_cleared_at),
            icons: DesktopIcons {
                icons: flag(&desk["icons"], d.icons.icons),
                system_icons,
                size: desk["icon_size"].as_str().and_then(IconSize::from_key).unwrap_or(d.icons.size),
                auto_arrange: flag(&desk["auto_arrange"], d.icons.auto_arrange),
                align_to_grid: flag(&desk["align_to_grid"], d.icons.align_to_grid),
            },
            cursor_size: value["cursor_size"].as_u64().filter(|s| (16..=96).contains(s)).map_or(0, |s| s as u32),
            switch_user: value["switch_user"].as_bool().unwrap_or(false),
        })
    }
}

impl Notifications {
    /// Whether the schedule asks for do not disturb at `minutes` after local
    /// midnight (false without a schedule).
    pub fn scheduled_at(&self, minutes: u32) -> bool {
        if !self.scheduled {
            return false;
        }
        let (Some(from), Some(to)) = (parse_clock(&self.from), parse_clock(&self.to)) else {
            return false;
        };
        if from <= to {
            (from..to).contains(&minutes)
        } else {
            minutes >= from || minutes < to
        }
    }

    /// Whether an application's notifications may pop up.
    pub fn banners_for(&self, app: &str) -> bool {
        !self.banners_off.iter().any(|name| name == app)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn everything_the_compositor_sends_is_read() {
        let value = json!({
            "scheme": "light", "wallpaper": "/usr/share/w.png", "reduced_motion": true, "accent": "coral",
            "transparency": false, "text_scale": 150, "on_screen_keyboard": true,
            "taskbar": {"alignment": "left", "auto_hide": true, "task_view": false, "clock_seconds": true, "badges": false, "windows": "all", "search": "icon", "position": "top", "keyboard_button": true},
            "start": {"layout": "more_pins", "recently_added": false, "most_used": false, "recent_files": false, "folders": ["music", "settings", "music", "nope"]},
            "notifications": {"do_not_disturb": true, "scheduled": true, "from": "21:30", "to": "06:00", "banners_off": ["Mail"], "toast_seconds": 30},
            "lock": {"show_weather": false},
            "desktop": {"icons": false, "system_icons": ["computer", "home", "computer", "nope"], "icon_size": "large", "auto_arrange": true, "align_to_grid": false}
        });
        let d = Desktop::parse(&value).unwrap();
        assert!(d.light && d.reduced_motion && !d.transparency && !d.high_contrast);
        assert_eq!((d.wallpaper.as_str(), d.accent.as_str(), d.text_scale), ("/usr/share/w.png", "coral", 150));
        assert_eq!(d.taskbar, Taskbar { left: true, auto_hide: true, task_view: false, clock_seconds: true, badges: false, all_desktops: true, widgets: true, search: SearchButton::Icon, edge: crate::edge::Edge::Top, keyboard_button: true });
        assert!(d.on_screen_keyboard);
        // Neither is on unless the compositor says so.
        let plain = Desktop::parse(&json!({"scheme": "dark"})).unwrap();
        assert!(!plain.on_screen_keyboard && !plain.taskbar.keyboard_button);
        assert_eq!(d.icons, DesktopIcons { icons: false, system_icons: vec![SystemIcon::Computer, SystemIcon::Home], size: IconSize::Large, auto_arrange: true, align_to_grid: false });
        let off = Desktop::parse(&json!({"scheme": "dark", "taskbar": {"widgets": false, "search": "hidden"}})).unwrap();
        assert!(!off.taskbar.widgets);
        assert_eq!(off.taskbar.search, SearchButton::Hidden);
        let plain = Desktop::parse(&json!({"scheme": "dark"})).unwrap();
        assert_eq!(plain.taskbar.search, SearchButton::Box, "a search box unless the settings say otherwise");
        assert_eq!(plain.taskbar.edge, crate::edge::Edge::Bottom, "at the bottom unless the settings say the top");
        let sideways = Desktop::parse(&json!({"scheme": "dark", "taskbar": {"position": "left"}})).unwrap();
        assert_eq!(sideways.taskbar.edge, crate::edge::Edge::Bottom, "an edge this taskbar does not have: the bottom");
        assert_eq!(SearchButton::parse(Some("sideways")), SearchButton::Box);
        assert_eq!(d.contrast, "none");
        let dusk = Desktop::parse(&json!({"scheme": "dark", "contrast": "dusk", "high_contrast": true})).unwrap();
        assert_eq!((dusk.contrast.as_str(), dusk.high_contrast), ("dusk", true));
        let unknown = Desktop::parse(&json!({"scheme": "dark", "contrast": "neon"})).unwrap();
        assert_eq!(unknown.contrast, "none", "only the token file's themes"); 
        assert_eq!(d.start.layout, StartLayout::MorePins);
        assert!(!d.start.recently_added && !d.start.most_used && !d.start.recent_files);
        assert!(Desktop::parse(&json!({"scheme": "dark", "start": {"recent_files": "no"}})).unwrap().start.recent_files, "recent files are shown unless the settings plainly say no");
        assert_eq!(d.start.folders, [Folder::Music, Folder::Settings]);
        assert!(d.notifications.do_not_disturb && d.notifications.scheduled);
        assert_eq!((d.notifications.from.as_str(), d.notifications.to.as_str(), d.notifications.toast_seconds), ("21:30", "06:00", 30));
        assert!(!d.notifications.banners_for("Mail") && d.notifications.banners_for("Chat"));
        assert!(!d.lock_weather);
        assert_eq!(d.cursor_size, 0, "no pointer size sent");
        for (sent, kept) in [(json!(48), 48), (json!(9), 0), (json!(500), 0), (json!("48"), 0)] {
            let d = Desktop::parse(&json!({"scheme": "dark", "cursor_size": sent})).unwrap();
            assert_eq!(d.cursor_size, kept, "{sent}");
        }
    }

    #[test]
    fn an_older_or_damaged_message_keeps_the_defaults() {
        let d = Desktop::parse(&json!({"scheme": "dark", "wallpaper": ""})).unwrap();
        assert_eq!(d, Desktop::default());
        let d = Desktop::parse(&json!({"scheme": "dark", "accent": "neon", "text_scale": 9000, "taskbar": 4,
            "start": {"folders": "all"}, "notifications": {"from": "late", "banners_off": ["ok", 7, "a\u{7}b"]}}))
        .unwrap();
        assert_eq!(d.accent, "lilac");
        assert_eq!(d.text_scale, 225);
        assert_eq!(d.taskbar, Taskbar::default());
        assert_eq!(d.start.folders, Start::default().folders);
        assert_eq!(d.notifications.from, "22:00");
        assert_eq!(d.notifications.banners_off, ["ok"]);
        assert!(d.lock_weather, "the weather is shown unless the setting says otherwise");
        assert_eq!(d.icons, DesktopIcons::default());
        let odd = Desktop::parse(&json!({"scheme": "dark", "desktop": {"icons": 1, "system_icons": "trash", "icon_size": "huge"}})).unwrap();
        assert_eq!(odd.icons, DesktopIcons::default(), "values of the wrong kind keep their defaults");
        for lock in [json!({"show_weather": "no"}), json!(false), json!({"show_weather": null})] {
            assert!(Desktop::parse(&json!({"scheme": "dark", "lock": lock})).unwrap().lock_weather, "{lock}");
        }
        assert!(Desktop::parse(&json!({"wallpaper": "x"})).is_none());
    }

    #[test]
    fn the_schedule_runs_over_midnight() {
        let mut n = Notifications::default();
        assert!(!n.scheduled_at(23 * 60), "no schedule");
        n.scheduled = true;
        assert!(n.scheduled_at(23 * 60) && n.scheduled_at(3 * 60));
        assert!(!n.scheduled_at(7 * 60) && !n.scheduled_at(12 * 60));
        n.from = "09:00".into();
        n.to = "17:00".into();
        assert!(n.scheduled_at(9 * 60) && !n.scheduled_at(17 * 60));
    }
}
