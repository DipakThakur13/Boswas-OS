//! Start, as Windows 11 has it since 2025: the search box over one
//! scrolling page with the pinned applications (the first rows; "Show all"
//! shows every pin), the recommended applications and the files opened
//! most recently (recent.rs), and every application under "All" (by
//! category, in a grid, or in a list under letter headings whose letters
//! open an index). While something is typed the search results take the
//! page's place. The user and the power button stay at the bottom.
//!
//! The page is laid out once per drawing and per key ([`page`]) in its own
//! coordinates; it is drawn through a window that scrolls smoothly, and
//! the keyboard moves through all of it, also through what is scrolled out
//! of sight.

use std::{
    collections::HashMap,
    time::{Duration, Instant},
};

use boswas_ui::{
    text::TextEngine,
    tokens::{cubic_bezier, tokens},
    Rgba,
};
use smithay_client_toolkit::seat::keyboard::Keysym;

use crate::{
    action::Action,
    apps::{self, App},
    config::{AllView, SeenApps, ShellConfig, DEFAULT_START},
    glyph::Glyph,
    recent,
    settings::{self, Folder, StartLayout},
    state::State,
    ui::{ramp, Frame, Hit, Nav, Rect, TextField},
};

#[derive(Clone, Debug, PartialEq)]
pub enum Act {
    /// The search box (a click puts the caret there; typing always does).
    SearchBox,
    /// A pinned application, by index into the application list.
    App(usize),
    /// The same, from "Recommended" (a control of its own, so the keyboard
    /// focus can tell the sections apart).
    Recommended(usize),
    /// The same, under "All".
    All(usize),
    /// A recently opened file under "Recommended", by its place in the
    /// list of recent files.
    RecentFile(usize),
    /// "More files" or "Fewer files" under "Recommended".
    MoreFiles,
    /// "Show all" or "Show less" of the pinned applications.
    ShowAll,
    /// How "All" lists the applications.
    View(AllView),
    /// A letter heading of the list: opens the index of letters.
    Letter(char),
    /// A letter of the index: goes to its heading.
    Jump(char),
    /// Closes the index of letters (a click beside its letters).
    CloseIndex,
    /// A search result by position.
    Result(usize),
    User,
    Power,
    /// A folder or place next to the power button.
    Folder(Folder),
}

impl Act {
    /// The controls that scroll with the page (everything but the search
    /// box, the search results, the index and the buttons at the bottom).
    pub fn on_page(&self) -> bool {
        matches!(self, Act::App(_) | Act::Recommended(_) | Act::All(_) | Act::RecentFile(_) | Act::MoreFiles | Act::ShowAll | Act::View(_) | Act::Letter(_))
    }

    /// The buttons at the bottom of Start.
    pub fn in_footer(&self) -> bool {
        matches!(self, Act::User | Act::Power | Act::Folder(_))
    }
}

/// One search result.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ResultItem {
    App(usize),
    /// Index into [`SETTINGS`].
    Setting(usize),
    /// A recently opened file, by its place in the list of recent files.
    /// It is opened with its application, never run.
    File(usize),
    /// Run what was typed as a command.
    Run(String),
    /// Search the web for what was typed, with DuckDuckGo in the default
    /// browser (ADR-0077). Nothing typed leaves the computer before this is
    /// chosen.
    Web(String),
}

/// What Start's search box says while it is empty.
pub const SEARCH_HINT: &str = "Search apps, settings and the web";

/// The web search Start offers: DuckDuckGo, which keeps no search history
/// and no profile of the person (ADR-0077).
pub const WEB_SEARCH: &str = "https://duckduckgo.com/?q=";
/// The longest text offered to the web search.
pub const WEB_QUERY_MAX: usize = 400;

/// The address of a web search for `query`: every byte other than
/// RFC 3986's unreserved characters percent-encoded, so that nothing typed
/// can end the query or reach another address.
pub fn web_search_url(query: &str) -> String {
    let mut url = String::from(WEB_SEARCH);
    for byte in query.trim().bytes() {
        if byte.is_ascii_alphanumeric() || b"-._~".contains(&byte) {
            url.push(byte as char);
        } else {
            url.push_str(&format!("%{byte:02X}"));
        }
    }
    url
}

/// The pages of Boswas Control Center that search offers: key, label, icon
/// and extra words to match.
pub const SETTINGS: &[(&str, &str, &str, &[&str])] = &[
    ("personalization", "Personalization", "preferences-desktop-theme-global", &["theme", "wallpaper", "colours", "colors", "dark", "light", "background"]),
    ("network", "Network & internet", "preferences-system-network", &["wifi", "wi-fi", "ethernet", "vpn", "proxy", "internet"]),
    ("bluetooth", "Bluetooth", "preferences-system-bluetooth", &["pair", "wireless", "headphones"]),
    ("display", "Display", "preferences-desktop-display", &["monitor", "screen", "resolution", "scale", "night light", "brightness"]),
    ("sound", "Sound", "preferences-desktop-sound", &["audio", "volume", "speakers", "microphone"]),
    ("power", "Power & battery", "preferences-system-power-management", &["battery", "sleep", "suspend", "energy"]),
    ("storage", "Storage", "boswas-storage", &["disk", "space", "cleanup", "drive"]),
    ("applications", "Apps", "boswas-software-center", &["software", "install", "remove", "programs", "default apps", "startup"]),
    ("windows", "Windows compatibility", "boswas-compat-manager", &["wine", "exe", "msi"]),
    ("android", "Android apps", "boswas-control-center", &["apk", "waydroid"]),
    ("security", "Security", "boswas-security-center", &["firewall", "protection", "encryption", "lock"]),
    ("users", "Accounts", "preferences-system-users", &["user", "password", "sign-in", "login"]),
    ("updates", "Updates", "boswas-update-center", &["upgrade", "patch", "update"]),
    ("devices", "Mouse, keyboard & touchpad", "preferences-desktop-peripherals", &["mouse", "keyboard", "touchpad", "tablet", "pointer", "layout"]),
    ("privacy-security", "Privacy & security", "preferences-system-privacy", &["telemetry", "history", "data", "privacy"]),
    ("hardware", "Hardware & drivers", "boswas-hardware", &["driver", "firmware", "device", "graphics"]),
    ("time-language", "Language, region & time", "preferences-system", &["language", "region", "date", "time", "locale"]),
    ("notifications", "Notifications", "preferences-desktop-notification-bell", &["do not disturb", "dnd", "banners", "quiet hours"]),
    ("clipboard", "Clipboard", "edit-paste-symbolic", &["clipboard history", "copy", "paste", "emoji", "symbols", "super+v"]),
    ("multitasking", "Multitasking", "preferences-system-windows", &["snap", "split screen", "alt+tab", "desktops"]),
    ("taskbar", "Taskbar settings", "boswas-shell", &["taskbar", "auto hide", "alignment", "task view"]),
    ("start", "Start settings", "boswas-logo", &["start menu", "pinned", "recommended", "folders"]),
    ("text-size", "Text size", "preferences-desktop-font", &["font size", "bigger text", "larger text"]),
    ("magnifier", "Magnifier", "zoom-in-symbolic", &["zoom", "magnify", "enlarge"]),
    ("color-filters", "Colour filters", "eye-open-symbolic", &["color filters", "grayscale", "greyscale", "invert", "colour blindness"]),
    ("contrast-themes", "Contrast themes", "preferences-desktop-theme-global", &["high contrast", "contrast", "low vision"]),
    ("narrator", "Narrator", "preferences-desktop-accessibility", &["screen reader", "orca", "read aloud", "text to speech", "speech"]),
    ("accessibility-keyboard", "Sticky keys and filter keys", "input-keyboard", &["sticky keys", "filter keys", "accessibility"]),
    ("about", "About this device", "boswas-logo", &["version", "specification", "system information"]),
];

/// The command that opens a settings page.
pub fn settings_command(key: &str) -> Vec<String> {
    vec!["boswas-control-center".into(), "--page".into(), key.to_owned()]
}

const FOOTER_H: f32 = 64.0;
/// Results of each kind shown.
const MAX_APP_RESULTS: usize = 7;
const MAX_SETTING_RESULTS: usize = 4;
const MAX_FILE_RESULTS: usize = 3;
/// Pins a new user's Start is filled up to with other installed
/// applications when defaults are missing: two rows of eight.
const DEFAULT_FILL: usize = 16;
/// Room kept between a control the keyboard moved to and the edges of the
/// page's window.
const REVEAL_MARGIN: f32 = 12.0;
/// Width of the narrowest column of tiles.
const MIN_CELL_W: f32 = 84.0;

/// The applications pinned to Start, as ids: the user's list, or for a new
/// user the defaults followed by other installed applications.
pub fn pinned_ids(config: &ShellConfig, apps: &[App]) -> Vec<String> {
    if let Some(list) = &config.start {
        return list.iter().filter(|id| apps.iter().any(|a| &a.id == *id)).cloned().collect();
    }
    let mut ids: Vec<String> = DEFAULT_START.iter().filter(|id| apps.iter().any(|a| a.id == **id)).map(|id| (*id).to_owned()).collect();
    for app in apps {
        if ids.len() >= DEFAULT_FILL {
            break;
        }
        if !ids.contains(&app.id) {
            ids.push(app.id.clone());
        }
    }
    ids
}

/// The applications started most often, most used first.
pub fn recommended(apps: &[App], usage: &HashMap<String, u32>, count: usize) -> Vec<usize> {
    let mut used: Vec<(u32, usize)> = apps.iter().enumerate().filter_map(|(i, a)| usage.get(&a.id).filter(|n| **n > 0).map(|n| (*n, i))).collect();
    used.sort_by(|a, b| b.0.cmp(&a.0).then(a.1.cmp(&b.1)));
    used.into_iter().take(count).map(|(_, i)| i).collect()
}

/// Why an application is recommended.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Why {
    RecentlyAdded,
    FrequentlyUsed,
}

impl Why {
    pub fn label(self) -> &'static str {
        match self {
            Why::RecentlyAdded => "Recently added",
            Why::FrequentlyUsed => "Frequently used",
        }
    }
}

/// What "Recommended" shows, as far as Personalization > Start allows:
/// applications added lately (newest first), then the most used, each once.
pub fn recommendations(apps: &[App], usage: &HashMap<String, u32>, seen: &SeenApps, start: &settings::Start, now: u64, count: usize) -> Vec<(usize, Why)> {
    let mut out: Vec<(usize, Why)> = Vec::new();
    if start.recently_added {
        for id in seen.recent(now) {
            if let Some(index) = apps.iter().position(|a| a.id == id) {
                out.push((index, Why::RecentlyAdded));
            }
        }
        out.truncate(count.div_ceil(2).max(1).min(count));
    }
    if start.most_used {
        for index in recommended(apps, usage, count) {
            if out.len() < count && !out.iter().any(|(i, _)| *i == index) {
                out.push((index, Why::FrequentlyUsed));
            }
        }
    }
    out.truncate(count);
    out
}

/// How the places of "Recommended" are shared between applications and
/// recently opened files: the files get half of them, and each kind what
/// the other leaves free. Returns how many of each are shown.
pub fn share(apps: usize, files: usize, places: usize) -> (usize, usize) {
    let for_files = files.min((places / 2).max(places.saturating_sub(apps)));
    (apps.min(places - for_files), for_files)
}

/// What "Recommended" says while it has nothing to show, by what it is
/// set to show.
pub fn empty_hint(start: &settings::Start) -> &'static str {
    match (start.recently_added || start.most_used, start.recent_files) {
        (true, true) => "New applications, the applications you use most and the files you opened last will appear here.",
        (false, true) => "The files you opened last will appear here.",
        _ => "New applications and the applications you use most will appear here.",
    }
}

/// A row of the list of all applications.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ListRow {
    Letter(char),
    App(usize),
}

/// The heading an application is listed under: its first letter, or "#"
/// for names that do not start with a letter.
pub fn letter_of(app: &App) -> char {
    app.name.chars().next().filter(|c| c.is_alphabetic()).and_then(|c| c.to_uppercase().next()).unwrap_or('#')
}

/// All applications under letter headings. `apps` is sorted by name.
pub fn all_rows(apps: &[App]) -> Vec<ListRow> {
    let mut rows = Vec::new();
    let mut current = None;
    for (index, app) in apps.iter().enumerate() {
        let letter = letter_of(app);
        if current != Some(letter) {
            rows.push(ListRow::Letter(letter));
            current = Some(letter);
        }
        rows.push(ListRow::App(index));
    }
    rows
}

/// The letters of the index: A to Z, then "#", and the letters of other
/// scripts that names start with.
pub fn index_letters(apps: &[App]) -> Vec<char> {
    let mut letters: Vec<char> = ('A'..='Z').collect();
    for app in apps {
        let letter = letter_of(app);
        if letter != '#' && !letters.contains(&letter) {
            letters.push(letter);
        }
    }
    letters.push('#');
    letters
}

/// The groups of the category view, in the order they are shown.
pub const CATEGORIES: [&str; 7] = ["Productivity", "Creativity", "Utilities & tools", "Entertainment", "Internet", "System", "Other"];

/// Which group of [`CATEGORIES`] an application belongs to, from the
/// `Categories` of its desktop entry. The first rule that matches wins:
/// what an application makes (pictures, recordings) before what it plays,
/// before what it is for, before the general "Utility" and "System".
pub fn category_of(app: &App) -> usize {
    const RULES: [(usize, &[&str]); 6] = [
        (1, &["Graphics", "2DGraphics", "3DGraphics", "VectorGraphics", "RasterGraphics", "Photography", "Publishing", "Art", "AudioVideoEditing", "Recorder", "Midi", "Mixer", "Sequencer", "Scanning", "ImageProcessing"]),
        (3, &["Game", "AudioVideo", "Audio", "Video", "Player", "Music", "TV", "Amusement", "Emulator"]),
        (4, &["Network", "WebBrowser", "Email", "Chat", "InstantMessaging", "IRCClient", "Feed", "FileTransfer", "News", "P2P", "RemoteAccess", "Telephony", "VideoConference"]),
        (0, &["Office", "Calendar", "ContactManagement", "Database", "Dictionary", "Chart", "Finance", "FlowChart", "PDA", "ProjectManagement", "Presentation", "Spreadsheet", "WordProcessor", "TextEditor", "Development", "IDE", "Education", "Science", "Math"]),
        (2, &["Utility", "Accessibility", "Archiving", "Compression", "Calculator", "Clock", "FileManager", "FileTools", "Filesystem", "TextTools", "Maps"]),
        (5, &["System", "Settings", "Monitor", "PackageManager", "Security", "TerminalEmulator", "HardwareSettings", "DesktopSettings", "Core"]),
    ];
    RULES
        .iter()
        .find(|(_, names)| app.categories.iter().any(|c| names.contains(&c.as_str())))
        .map_or(CATEGORIES.len() - 1, |(group, _)| *group)
}

/// The non-empty groups of the category view with their applications (in
/// the order of `apps`, which is by name).
pub fn category_groups(apps: &[App]) -> Vec<(usize, Vec<usize>)> {
    let mut groups: Vec<(usize, Vec<usize>)> = (0..CATEGORIES.len()).map(|g| (g, Vec::new())).collect();
    for (index, app) in apps.iter().enumerate() {
        groups[category_of(app)].1.push(index);
    }
    groups.retain(|(_, members)| !members.is_empty());
    groups
}

fn setting_matches(index: usize, query: &str) -> Option<u8> {
    let (_, label, _, keywords) = SETTINGS[index];
    let label = label.to_lowercase();
    if label.starts_with(query) {
        Some(0)
    } else if label.split_whitespace().any(|w| w.starts_with(query)) || keywords.iter().any(|k| k.starts_with(query)) {
        Some(1)
    } else if query.len() >= 3 && (label.contains(query) || keywords.iter().any(|k| k.contains(query))) {
        Some(2)
    } else {
        None
    }
}

/// How well a recently opened file's name matches (the query in lower
/// case): it starts with it, a word of it does, or it holds it.
fn file_matches(entry: &recent::Entry, query: &str) -> Option<u8> {
    let name = entry.name.to_lowercase();
    if name.starts_with(query) {
        Some(0)
    } else if name.split(|c: char| !c.is_alphanumeric()).any(|word| !word.is_empty() && word.starts_with(query)) {
        Some(1)
    } else if query.chars().count() >= 3 && name.contains(query) {
        Some(2)
    } else {
        None
    }
}

/// What a search for `query` offers: applications, then settings pages,
/// then recently opened files by their names (`files`: the list Start's
/// "Recommended" shows from, empty while that is turned off), then the web
/// (DuckDuckGo, only when chosen), then running the text as a command.
/// Searching is local: nothing is sent while typing.
pub fn search(apps: &[App], usage: &HashMap<String, u32>, files: &[recent::Entry], query: &str) -> Vec<ResultItem> {
    let trimmed = query.trim();
    if trimmed.is_empty() {
        return Vec::new();
    }
    let lower = trimmed.to_lowercase();
    let found: Vec<usize> = apps::search(apps, trimmed, usage).into_iter().take(MAX_APP_RESULTS).collect();
    let mut settings: Vec<(u8, usize)> = (0..SETTINGS.len()).filter_map(|i| setting_matches(i, &lower).map(|rank| (rank, i))).collect();
    settings.sort();
    settings.truncate(MAX_SETTING_RESULTS);
    let mut results: Vec<ResultItem> = Vec::new();
    // The best match is a settings page when it matches by name and no
    // application does (an application that merely mentions the word in
    // its description must not come first).
    let app_rank = found.first().and_then(|i| apps::match_rank(&apps[*i], &lower)).unwrap_or(u8::MAX);
    if settings.first().is_some_and(|(rank, _)| *rank == 0 && app_rank >= 2) {
        results.push(ResultItem::Setting(settings.remove(0).1));
    }
    results.extend(found.into_iter().map(ResultItem::App));
    results.extend(settings.into_iter().map(|(_, i)| ResultItem::Setting(i)));
    // The best matches, and of those the ones opened last (the list's order).
    let mut matching: Vec<(u8, usize)> = files.iter().enumerate().filter_map(|(i, entry)| file_matches(entry, &lower).map(|rank| (rank, i))).collect();
    matching.sort();
    results.extend(matching.into_iter().take(MAX_FILE_RESULTS).map(|(_, i)| ResultItem::File(i)));
    if trimmed.chars().count() <= WEB_QUERY_MAX {
        results.push(ResultItem::Web(trimmed.to_owned()));
    }
    results.push(ResultItem::Run(trimmed.to_owned()));
    results
}

/// What a key press in Start led to.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum KeyOutcome {
    /// Not a key Start handles itself.
    Ignored,
    Redraw,
    Activate(ResultItem),
    Close,
}

#[derive(Default)]
pub struct Start {
    pub query: TextField,
    pub results: Vec<ResultItem>,
    /// The highlighted search result.
    pub selected: usize,
    /// Every pin is shown ("Show all"), not only the first rows.
    pub expanded: bool,
    /// Every recent file is shown ("More files"), not only those that
    /// share the rows of "Recommended" with the applications.
    pub more_files: bool,
    /// The index of letters is open over the list.
    pub index: bool,
    /// Where the page is scrolled to, in logical pixels from its top: the
    /// end of a scroll that is still moving.
    pub scroll: f32,
    /// Where a moving scroll started, and when.
    scroll_from: f32,
    scroll_since: Option<Instant>,
}

/// How long a scroll by the wheel or the keyboard moves.
fn scroll_duration() -> Duration {
    Duration::from_millis(u64::from(tokens().motion_normal_ms))
}

impl Start {
    /// Returns Start to its opening state.
    pub fn reset(&mut self) {
        self.query.clear();
        self.results.clear();
        self.selected = 0;
        self.expanded = false;
        self.more_files = false;
        self.index = false;
        self.scroll = 0.0;
        self.scroll_from = 0.0;
        self.scroll_since = None;
    }

    pub fn searching(&self) -> bool {
        !self.query.text().trim().is_empty()
    }

    fn refresh(&mut self, apps: &[App], usage: &HashMap<String, u32>, files: &[recent::Entry]) {
        self.results = search(apps, usage, files, self.query.text());
        self.selected = 0;
    }

    /// The list of recent files changed while Start is open: the results
    /// name its files by their places, so a search is made again.
    pub fn files_changed(&mut self, apps: &[App], usage: &HashMap<String, u32>, files: &[recent::Entry]) {
        if self.searching() {
            self.refresh(apps, usage, files);
        }
    }

    /// Typed text goes to the search box wherever the focus is.
    pub fn typed(&mut self, text: &str, apps: &[App], usage: &HashMap<String, u32>, files: &[recent::Entry]) -> KeyOutcome {
        if self.query.insert(text) {
            self.index = false;
            self.refresh(apps, usage, files);
            KeyOutcome::Redraw
        } else {
            KeyOutcome::Ignored
        }
    }

    /// Handles Esc and the keys that belong to the search box and its
    /// results.
    pub fn key(&mut self, keysym: Keysym, ctrl: bool, apps: &[App], usage: &HashMap<String, u32>, files: &[recent::Entry]) -> KeyOutcome {
        match keysym {
            Keysym::Escape => {
                if self.index {
                    self.index = false;
                } else if self.query.is_empty() {
                    return KeyOutcome::Close;
                } else {
                    self.query.clear();
                    self.results.clear();
                }
                KeyOutcome::Redraw
            }
            _ if !self.searching() && !matches!(keysym, Keysym::BackSpace) => KeyOutcome::Ignored,
            Keysym::Return | Keysym::KP_Enter => match self.results.get(self.selected) {
                Some(result) => KeyOutcome::Activate(result.clone()),
                None => KeyOutcome::Ignored,
            },
            Keysym::Down | Keysym::Tab => {
                if !self.results.is_empty() {
                    self.selected = (self.selected + 1) % self.results.len();
                }
                KeyOutcome::Redraw
            }
            Keysym::Up | Keysym::ISO_Left_Tab => {
                if !self.results.is_empty() {
                    self.selected = (self.selected + self.results.len() - 1) % self.results.len();
                }
                KeyOutcome::Redraw
            }
            _ => {
                let before = self.query.text().to_owned();
                if !self.query.key(keysym, ctrl) {
                    return KeyOutcome::Ignored;
                }
                if before != self.query.text() {
                    self.refresh(apps, usage, files);
                }
                KeyOutcome::Redraw
            }
        }
    }

    /// Where the page is at `now`: on its way to [`Start::scroll`] while a
    /// scroll moves (it slows down towards its end).
    pub fn offset(&self, now: Instant) -> f32 {
        match self.scroll_since {
            Some(since) => {
                let t = now.saturating_duration_since(since).as_secs_f32() / scroll_duration().as_secs_f32();
                if t >= 1.0 {
                    self.scroll
                } else {
                    self.scroll_from + (self.scroll - self.scroll_from) * cubic_bezier(tokens().curve("decelerate"), t.max(0.0))
                }
            }
            None => self.scroll,
        }
    }

    /// Whether a scroll is moving: the page is drawn frame by frame.
    pub fn animating(&self, now: Instant) -> bool {
        self.scroll_since.is_some_and(|since| now.saturating_duration_since(since) < scroll_duration())
    }

    /// Scrolls to `target` (kept within 0 to `max`), smoothly unless
    /// `jump`. Returns whether the page moves.
    pub fn scroll_to(&mut self, target: f32, max: f32, now: Instant, jump: bool) -> bool {
        let target = target.clamp(0.0, max.max(0.0));
        if (target - self.scroll).abs() < 0.01 {
            return false;
        }
        if jump {
            self.scroll_since = None;
        } else {
            self.scroll_from = self.offset(now);
            self.scroll_since = Some(now);
        }
        self.scroll = target;
        true
    }

    /// Scrolls by `delta` logical pixels (see [`Start::scroll_to`]).
    pub fn scroll_by(&mut self, delta: f32, max: f32, now: Instant, jump: bool) -> bool {
        self.scroll_to(self.scroll + delta, max, now, jump)
    }

    /// Scrolls as little as needed to show `rect` (page coordinates) in a
    /// window `height` high.
    pub fn reveal(&mut self, rect: Rect, height: f32, max: f32, now: Instant, jump: bool) -> bool {
        let top = rect.y - REVEAL_MARGIN;
        let bottom = rect.bottom() + REVEAL_MARGIN;
        if top < self.scroll {
            self.scroll_to(top, max, now, jump)
        } else if bottom > self.scroll + height {
            self.scroll_to(bottom - height, max, now, jump)
        } else {
            false
        }
    }

    /// Keeps the scroll within a page that changed.
    pub fn clamp(&mut self, max: f32) {
        if self.scroll > max.max(0.0) {
            self.scroll = max.max(0.0);
            self.scroll_since = None;
        }
    }
}

/// The number of tile columns of Start on an output of the given size
/// (logical pixels): eight where the output is at least
/// `start-wide-output` large, else six.
pub fn columns_for(output: (f32, f32)) -> usize {
    let t = tokens();
    let (w, h) = t.shell_size("start-wide-output");
    let key = if output.0 >= w && output.1 >= h { "start-columns" } else { "start-columns-narrow" };
    t.shell(key) as usize
}

/// The size of Start's panel on an output of the given size: as wide as
/// its columns of tiles, as high as `start-height-fraction` of the output
/// (at most `start-max-height`), and never over the taskbar.
pub fn panel_size(output: (f32, f32)) -> (f32, f32) {
    let t = tokens();
    let margin = t.shell("flyout-margin");
    let cell = t.shell_size("start-cell").0;
    let wanted_w = columns_for(output) as f32 * cell + 2.0 * t.shell("start-padding");
    let w = wanted_w.min(output.0 - 2.0 * margin).max(240.0);
    let room = output.1 - t.shell("taskbar-height") - 2.0 * margin;
    let wanted_h = (output.1 * t.shell("start-height-fraction")).min(t.shell("start-max-height"));
    let h = wanted_h.min(room).max(240.0).floor();
    (w.floor(), h)
}

/// Sizes of the page at the current text size: rows grow with the text so
/// that names stay whole up to 225 %.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Metrics {
    /// Icons of the tiles (pins, the grid and the categories).
    pub icon: f32,
    /// Icons of the list.
    pub list_icon: f32,
    pub cell_h: f32,
    /// The line of a tile's name.
    pub label_h: f32,
    /// A section's title line.
    pub header_h: f32,
    /// A row of the list.
    pub row_h: f32,
    /// A row of "Recommended".
    pub rec_h: f32,
}

pub fn metrics() -> Metrics {
    let t = tokens();
    let icon = t.shell("start-icon");
    let label_h = ramp("caption", Rgba::WHITE).line_height().max(16.0);
    let body = ramp("body", Rgba::WHITE).line_height();
    let strong = ramp("body-strong", Rgba::WHITE).line_height();
    Metrics {
        icon,
        list_icon: t.shell("start-list-icon"),
        cell_h: t.shell_size("start-cell").1.max(12.0 + icon + 8.0 + label_h + 10.0),
        label_h,
        header_h: (strong + 8.0).max(28.0),
        row_h: (body + 16.0).max(40.0),
        rec_h: (body + label_h + 16.0).max(52.0),
    }
}

/// The fixed parts of Start inside its panel.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Geometry {
    pub search: Rect,
    /// The window the page scrolls in (and the search results' place).
    pub view: Rect,
    /// Left edge and width of the content column.
    pub x: f32,
    pub w: f32,
    pub footer: Rect,
    pub columns: usize,
    pub cell_w: f32,
    /// Rows of pins before "Show all", and rows of "Recommended" (two
    /// applications each).
    pub pin_rows: usize,
    pub recommended_rows: usize,
    pub m: Metrics,
}

/// Rows of pins and of recommendations of each layout (Personalization >
/// Start > Layout): `start-rows` and `start-recommended-rows`, or one row
/// more of one and one less of the other.
pub fn layout_rows(layout: StartLayout) -> (usize, usize) {
    let t = tokens();
    let (pins, recommended) = (t.shell("start-rows") as usize, t.shell("start-recommended-rows") as usize);
    match layout {
        StartLayout::Default => (pins, recommended),
        StartLayout::MorePins => (pins + 1, recommended.saturating_sub(1).max(1)),
        StartLayout::MoreRecommendations => (pins.saturating_sub(1).max(1), recommended + 1),
    }
}

pub fn geometry(panel: Rect, layout: StartLayout) -> Geometry {
    let m = metrics();
    let pad = if panel.w >= 560.0 { tokens().shell("start-padding") } else { 16.0 };
    let search_h = (ramp("body", Rgba::WHITE).line_height() + 14.0).max(36.0);
    let search = Rect::new(panel.x + pad, panel.y + 24.0, panel.w - 2.0 * pad, search_h);
    let footer = Rect::new(panel.x, panel.bottom() - FOOTER_H, panel.w, FOOTER_H);
    let top = search.bottom() + 12.0;
    let view = Rect::new(panel.x + 1.0, top, panel.w - 2.0, (footer.y - top).max(1.0));
    let w = panel.w - 2.0 * pad;
    let columns = ((w / MIN_CELL_W).floor() as usize).clamp(1, tokens().shell("start-columns") as usize);
    let (pin_rows, recommended_rows) = layout_rows(layout);
    Geometry {
        search,
        view,
        x: panel.x + pad,
        w,
        footer,
        columns,
        cell_w: w / columns as f32,
        pin_rows,
        recommended_rows,
        m,
    }
}

/// The window the page scrolls in, for Start in `panel`: all that changes
/// while the page scrolls.
pub fn page_window(panel: Rect, st: &State) -> Rect {
    geometry(panel, st.desktop.start.layout).view
}

/// What a part of the page shows.
#[derive(Clone, Debug, PartialEq)]
pub enum Piece {
    /// A section's title.
    Title(&'static str),
    /// A group's name in the category view.
    Group(&'static str),
    /// Words in place of what is missing.
    Hint(&'static str),
    /// A button at a section's right edge: "Show all", "Show less".
    Button(&'static str, Glyph),
    /// One of the views of "All"; `true` for the one shown.
    Choice(AllView, bool),
    /// An application as its icon with its name under it.
    Tile(usize),
    /// An application in a row: icon and name, and for a recommendation
    /// why it is recommended.
    Row(usize, Option<Why>),
    /// A recently opened file in a row of "Recommended", by its place in
    /// the list: the icon of its type, its name, where it is and when it
    /// was opened.
    File(usize),
    /// A letter heading of the list.
    Letter(char),
}

/// One part of the page, in page coordinates: x as on the surface, y from
/// the top of the page.
#[derive(Clone, Debug, PartialEq)]
pub struct Element {
    pub rect: Rect,
    pub piece: Piece,
    pub act: Option<Act>,
}

/// The scrolling page.
#[derive(Clone, Debug, PartialEq)]
pub struct Page {
    pub elements: Vec<Element>,
    pub height: f32,
}

impl Page {
    /// How far the page scrolls in a window `height` high.
    pub fn max_scroll(&self, height: f32) -> f32 {
        (self.height - height).max(0.0)
    }

    /// The part a control is drawn at.
    pub fn find(&self, act: &Act) -> Option<&Element> {
        self.elements.iter().find(|e| e.act.as_ref() == Some(act))
    }

    /// The page's controls as hits, for keyboard navigation (page
    /// coordinates).
    pub fn hits(&self) -> Vec<Hit> {
        self.elements
            .iter()
            .filter_map(|e| {
                e.act.clone().map(|act| Hit {
                    rect: e.rect,
                    action: Action::Start(act),
                    focusable: true,
                    tooltip: None,
                    drag: false,
                })
            })
            .collect()
    }
}

/// Whether "Recommended" is shown: one of its three settings is on.
pub fn shows_recommended(st: &State) -> bool {
    st.desktop.start.recently_added || st.desktop.start.most_used || st.desktop.start.recent_files
}

/// The recently opened files "Recommended" may show: none while their
/// setting is off.
pub fn recent_files(st: &State) -> &[recent::Entry] {
    if st.desktop.start.recent_files {
        &st.recent.entries
    } else {
        &[]
    }
}

/// Lays the page out.
pub fn page(st: &State, geo: &Geometry, text: &mut TextEngine) -> Page {
    let m = geo.m;
    let mut out: Vec<Element> = Vec::new();
    let mut push = |rect: Rect, piece: Piece, act: Option<Act>| out.push(Element { rect, piece, act });
    let (x, w) = (geo.x, geo.w);
    let title_w = |text: &mut TextEngine, label: &str| text.measure(label, &ramp("body-strong", Rgba::WHITE)).0;
    let button_w = |text: &mut TextEngine, label: &str| text.measure(label, &ramp("caption", Rgba::WHITE)).0 + 36.0;
    let tiles = |push: &mut dyn FnMut(Rect, Piece, Option<Act>), top: f32, apps: &[usize], act: fn(usize) -> Act| -> f32 {
        for (slot, index) in apps.iter().enumerate() {
            let rect = Rect::new(x + (slot % geo.columns) as f32 * geo.cell_w, top + (slot / geo.columns) as f32 * m.cell_h, geo.cell_w, m.cell_h);
            push(rect, Piece::Tile(*index), Some(act(*index)));
        }
        apps.len().div_ceil(geo.columns) as f32 * m.cell_h
    };
    let mut y = 4.0;

    // Pinned.
    let pins: Vec<usize> = st.start_pins().iter().filter_map(|id| st.app_index(id)).collect();
    let capacity = geo.pin_rows * geo.columns;
    let header = y;
    push(Rect::new(x + 8.0, y, w - 16.0, m.header_h), Piece::Title("Pinned"), None);
    y += m.header_h + 8.0;
    if pins.is_empty() {
        push(Rect::new(x + 8.0, y, w - 16.0, m.row_h), Piece::Hint("Nothing is pinned. Right-click an application under All to pin it."), None);
        y += m.row_h;
    } else {
        let shown = if st.start.expanded { pins.len() } else { pins.len().min(capacity) };
        y += tiles(&mut push, y, &pins[..shown], Act::App);
    }
    // After the pins in keyboard order: Down and Tab from the search box
    // go to the first pin.
    if pins.len() > capacity {
        let (label, glyph) = if st.start.expanded { ("Show less", Glyph::ChevronUp) } else { ("Show all", Glyph::ChevronDown) };
        let bw = button_w(text, label).min(w / 2.0);
        push(Rect::new(x + w - bw - 4.0, header, bw, m.header_h), Piece::Button(label, glyph), Some(Act::ShowAll));
    }
    y += 16.0;

    // Recommended: applications, then the files opened last; they share
    // the layout's rows, and "More files" shows every recent file.
    if shows_recommended(st) && geo.recommended_rows > 0 {
        let header = y;
        push(Rect::new(x + 8.0, y, w - 16.0, m.header_h), Piece::Title("Recommended"), None);
        y += m.header_h + 8.0;
        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs());
        let places = 2 * geo.recommended_rows;
        let list = recommendations(&st.apps, &st.usage.counts, &st.seen, &st.desktop.start, now, places);
        let files = recent_files(st).len();
        let (apps_shown, files_fit) = share(list.len(), files, places);
        let files_shown = if st.start.more_files { files } else { files_fit };
        if apps_shown + files_shown == 0 {
            let hint = empty_hint(&st.desktop.start);
            let lines = text.wrap(hint, &ramp("body", Rgba::WHITE), w - 16.0, 3).len().max(1);
            let h = lines as f32 * ramp("body", Rgba::WHITE).line_height();
            push(Rect::new(x + 8.0, y, w - 16.0, h), Piece::Hint(hint), None);
            y += h;
        } else {
            let column = w / 2.0;
            let place = |slot: usize| Rect::new(x + (slot % 2) as f32 * column, y + (slot / 2) as f32 * m.rec_h, column - 8.0, m.rec_h - 4.0);
            for (slot, (index, why)) in list.iter().take(apps_shown).enumerate() {
                push(place(slot), Piece::Row(*index, Some(*why)), Some(Act::Recommended(*index)));
            }
            for file in 0..files_shown {
                push(place(apps_shown + file), Piece::File(file), Some(Act::RecentFile(file)));
            }
            y += (apps_shown + files_shown).div_ceil(2) as f32 * m.rec_h;
        }
        // After the rows in keyboard order, as "Show all" is after the pins.
        if files > files_fit {
            let (label, glyph) = if st.start.more_files { ("Fewer files", Glyph::ChevronUp) } else { ("More files", Glyph::ChevronDown) };
            let bw = button_w(text, label).min(w / 2.0);
            push(Rect::new(x + w - bw - 4.0, header, bw, m.header_h), Piece::Button(label, glyph), Some(Act::MoreFiles));
        }
        y += 16.0;
    }

    // All: the title, the three views at the right.
    push(Rect::new(x + 8.0, y, w - 16.0, m.header_h), Piece::Title("All"), None);
    let room = (w - title_w(text, "All") - 24.0).max(0.0);
    // Measured as the chosen view is drawn (strong text).
    let widths: Vec<f32> = AllView::ALL.iter().map(|v| text.measure(v.label(), &ramp("body-strong", Rgba::WHITE)).0 + 20.0).collect();
    let total: f32 = widths.iter().sum();
    let shrink = if total > room { room / total } else { 1.0 };
    let mut right = x + w - 4.0;
    for (view, width) in AllView::ALL.iter().zip(&widths).rev() {
        let width = width * shrink;
        right -= width;
        push(Rect::new(right, y, width, m.header_h), Piece::Choice(*view, *view == st.config.view), Some(Act::View(*view)));
    }
    y += m.header_h + 8.0;
    let everything: Vec<usize> = (0..st.apps.len()).collect();
    if st.apps.is_empty() {
        push(Rect::new(x + 8.0, y, w - 16.0, m.row_h), Piece::Hint("No applications are installed."), None);
        y += m.row_h;
    } else {
        match st.config.view {
            AllView::Grid => y += tiles(&mut push, y, &everything, Act::All),
            AllView::Category => {
                for (group, members) in category_groups(&st.apps) {
                    push(Rect::new(x + 8.0, y, w - 16.0, m.header_h), Piece::Group(CATEGORIES[group]), None);
                    y += m.header_h;
                    y += tiles(&mut push, y, &members, Act::All) + 8.0;
                }
            }
            AllView::List => {
                for row in all_rows(&st.apps) {
                    match row {
                        ListRow::Letter(letter) => {
                            push(Rect::new(x, y + 2.0, m.row_h.max(48.0), m.row_h - 4.0), Piece::Letter(letter), Some(Act::Letter(letter)));
                        }
                        ListRow::App(index) => {
                            push(Rect::new(x, y + 2.0, w, m.row_h - 4.0), Piece::Row(index, None), Some(Act::All(index)));
                        }
                    }
                    y += m.row_h;
                }
            }
        }
    }
    y += 16.0;
    Page { elements: out, height: y }
}

/// The grid of the index of letters, centred in the page's window.
pub fn index_cells(geo: &Geometry, letters: &[char]) -> Vec<(char, Rect)> {
    let size = (geo.m.row_h + 8.0).max(48.0);
    let columns = ((geo.w / size).floor() as usize).clamp(1, 7);
    let rows = letters.len().div_ceil(columns);
    let left = geo.x + (geo.w - columns as f32 * size) / 2.0;
    let top = geo.view.y + ((geo.view.h - rows as f32 * size) / 2.0).max(8.0);
    letters
        .iter()
        .enumerate()
        .map(|(i, c)| (*c, Rect::new(left + (i % columns) as f32 * size, top + (i / columns) as f32 * size, size - 4.0, size - 4.0)))
        .collect()
}

pub fn draw(f: &mut Frame, st: &State, panel: Rect) {
    let theme = f.theme();
    let geo = geometry(panel, st.desktop.start.layout);
    let chrome = f.panel(panel, "acrylic");
    f.area(panel, Action::None);

    if st.start.searching() {
        draw_results(f, st, &geo);
    } else {
        let page = page(st, &geo, &mut f.res.text);
        let offset = st.start.offset(Instant::now()).clamp(0.0, page.max_scroll(geo.view.h));
        draw_page(f, st, &geo, &page, offset, chrome.as_deref());
    }

    // Search box: always has the caret, whatever else is focused.
    let touch = f.area(geo.search, Action::Start(Act::SearchBox));
    f.field(geo.search, &st.start.query, SEARCH_HINT, true, crate::ui::Echo::Plain);
    let fill = if touch.hovered { f.res.fill("control-hover") } else { f.res.fill("control") };
    let round = geo.search.h / 2.0;
    f.canvas.fill_rounded_rect(geo.search.x, geo.search.y, geo.search.w, geo.search.h, round, fill);
    // A pill; while something is typed, its outline is the accent's.
    if st.start.query.is_empty() {
        let stroke = f.res.stroke("control");
        f.canvas.stroke_rounded_rect(geo.search.x, geo.search.y, geo.search.w, geo.search.h, round, 1.0, stroke);
    } else {
        let s = geo.search;
        f.canvas.stroke_rounded_rect(s.x + 0.75, s.y + 0.75, s.w - 1.5, s.h - 1.5, round - 0.75, 1.5, theme.accent_text);
    }
    f.icon("system-search-symbolic", geo.search.x + 14.0, geo.search.y + (geo.search.h - 16.0) / 2.0, 16.0);
    let style = ramp("body", theme.text);
    let text_x = geo.search.x + 40.0;
    let text_y = geo.search.y + (geo.search.h - style.line_height()) / 2.0;
    let caret_y = geo.search.y + (geo.search.h - 18.0) / 2.0;
    if st.start.query.is_empty() {
        f.text(SEARCH_HINT, text_x, text_y, Some(geo.search.w - 56.0), &ramp("body", theme.text_muted));
        f.canvas.fill_rect(text_x, caret_y, 1.0, 18.0, theme.text);
    } else {
        let before: String = st.start.query.text().chars().take(st.start.query.cursor()).collect();
        let caret = f.res.text.measure(&before, &style).0;
        f.text(st.start.query.text(), text_x, text_y, Some(geo.search.w - 56.0), &style);
        f.canvas.fill_rect((text_x + caret).min(geo.search.right() - 16.0), caret_y, 1.0, 18.0, theme.text);
    }
    if !st.start.searching() && st.start.index && st.config.view == AllView::List {
        draw_index(f, st, &geo);
    }

    // Footer: the user at the left, power at the right.
    let footer_tint = if theme.scheme == boswas_ui::Scheme::Dark { boswas_ui::Rgba::BLACK.alpha(0.18) } else { boswas_ui::Rgba::BLACK.alpha(0.04) };
    f.canvas.fill_rounded_rect4(geo.footer.x + 1.0, geo.footer.y, geo.footer.w - 2.0, geo.footer.h - 1.0, [0.0, 0.0, crate::ui::panel_radius("acrylic"), crate::ui::panel_radius("acrylic")], footer_tint);
    f.divider(geo.footer.x + 1.0, geo.footer.y, geo.footer.w - 2.0);
    let name_style = ramp("body", theme.text);
    let name_w = f.res.text.measure(&st.user_name, &name_style).0.min(geo.w - 120.0).max(0.0);
    let user = Rect::new(geo.x - 8.0, geo.footer.y + 12.0, 32.0 + 12.0 + name_w + 20.0, 40.0);
    let touch = f.hit(user, Action::Start(Act::User));
    f.icon_look(user, crate::ui::pill(user), touch);
    // The account picture, where there is one (accounts.rs); it grows under
    // the pointer (ADR-0076).
    let avatar = Rect::new(user.x + 8.0, user.y + 4.0, 32.0, 32.0);
    let (factor, _, _) = f.growth(crate::magnify::Key("start-user", 0), avatar, user, touch.focused, crate::magnify::Axis::Alone);
    let r = 16.0 * factor;
    if !crate::accounts::draw(f, st.pictures.get(&st.user), user.x + 24.0, user.y + 20.0, r) {
        f.canvas.fill_circle(user.x + 24.0, user.y + 20.0, r, theme.surface_hover);
        let side = 16.0 * factor;
        f.icon("avatar-default-symbolic", user.x + 24.0 - side / 2.0, user.y + 20.0 - side / 2.0, side);
    }
    f.text_left(&st.user_name, Rect::new(user.x + 52.0, user.y, name_w + 4.0, 40.0), &name_style);
    let power = Rect::new(geo.x + geo.w - 32.0, geo.footer.y + 12.0, 40.0, 40.0);
    let touch = f.hit(power, Action::Start(Act::Power));
    f.tip("Power");
    f.icon_look(power, crate::ui::pill(power), touch);
    let side = if touch.pressed { 14.0 } else { 16.0 };
    let (cx, cy) = power.center();
    let icon = Rect::new(cx - side / 2.0, cy - side / 2.0, side, side);
    f.grow_icon(crate::magnify::Key("start-footer", 0), &["system-shutdown-symbolic"], icon, power, touch.focused, crate::magnify::Axis::Row);
    // The folders chosen in Personalization > Start, next to the power
    // button, as long as they leave the user's name room.
    for (slot, folder) in folder_slots(&st.desktop.start.folders, power.x - (user.right() + 8.0)).into_iter().enumerate() {
        let rect = Rect::new(power.x - (slot as f32 + 1.0) * 44.0, power.y, 40.0, 40.0);
        let touch = f.hit(rect, Action::Start(Act::Folder(folder)));
        f.tip(folder.label());
        f.icon_look(rect, crate::ui::pill(rect), touch);
        let side = if touch.pressed { 14.0 } else { 16.0 };
        let (cx, cy) = rect.center();
        let icon = Rect::new(cx - side / 2.0, cy - side / 2.0, side, side);
        f.grow_icon(crate::magnify::Key("start-footer", slot + 1), &[folder.icon(), "folder-symbolic"], icon, rect, touch.focused, crate::magnify::Axis::Row);
    }
}

/// The folders that fit into `room` logical pixels of the footer, nearest
/// to the power button first (the first of the list is next to it).
pub fn folder_slots(folders: &[Folder], room: f32) -> Vec<Folder> {
    let fit = (room.max(0.0) / 44.0).floor() as usize;
    folders.iter().copied().take(fit).collect()
}

/// Draws the part of the page that shows in its window, scrolled by
/// `offset`: straight onto the panel, and then what fell above or below
/// the window is wiped by putting those rows back as the panel (`chrome`)
/// has them, so that a row half scrolled out is cut at the window's edge
/// (the canvas is Start's own surface: the panel and its shadow).
/// Its controls react only where they show. Nothing else is drawn again
/// per frame: the panel itself is reused.
fn draw_page(f: &mut Frame, st: &State, geo: &Geometry, page: &Page, offset: f32, chrome: Option<&tiny_skia::Pixmap>) {
    let scale = f.canvas.scale();
    // Whole device pixels: the page is drawn as sharp as when it stands.
    let offset = (offset * scale).round() / scale;
    let window = geo.view;
    let first_hit = f.hits.len();
    let pointer = f.pointer;
    f.pointer = pointer.filter(|p| window.contains(*p));
    for element in &page.elements {
        if element.rect.bottom() + 4.0 < offset || element.rect.y - 4.0 > offset + window.h {
            continue;
        }
        let rect = Rect::new(element.rect.x, window.y + element.rect.y - offset, element.rect.w, element.rect.h);
        draw_element(f, st, geo, element, rect);
    }
    f.pointer = pointer;
    if let Some(chrome) = chrome {
        let height = f.canvas.height();
        f.restore_rows(chrome, 0.0, window.y);
        f.restore_rows(chrome, window.bottom(), height);
    }
    // The controls, cut to the window.
    let mut kept = Vec::new();
    for mut hit in f.hits.drain(first_hit..) {
        let r = hit.rect;
        let (y0, y1) = (r.y.max(window.y), r.bottom().min(window.bottom()));
        if y1 - y0 >= 1.0 {
            hit.rect = Rect::new(r.x, y0, r.w, y1 - y0);
            kept.push(hit);
        }
    }
    f.hits.extend(kept);
    f.scrollbar(Rect::new(window.x, window.y, window.w - 4.0, window.h), page.height, offset);
}

fn draw_element(f: &mut Frame, st: &State, geo: &Geometry, element: &Element, rect: Rect) {
    let theme = f.theme();
    let radius = tokens().radius_control;
    let m = geo.m;
    let action = element.act.clone().map(Action::Start);
    match &element.piece {
        Piece::Title(title) => {
            f.text_left(title, rect, &ramp("body-strong", theme.text));
        }
        Piece::Group(name) => {
            f.text_left(name, rect, &ramp("caption", theme.text_secondary));
        }
        Piece::Hint(hint) => {
            f.text_wrapped(hint, rect.x, rect.y, rect.w, 3, &ramp("body", theme.text_muted));
        }
        Piece::Button(label, glyph) => {
            let touch = f.hit(rect, action.unwrap_or(Action::None));
            let fill = f.res.fill(if touch.pressed {
                "control-pressed"
            } else if touch.hovered {
                "control-hover"
            } else {
                "control"
            });
            // A pill.
            let stroke = f.res.stroke("control");
            let r = rect;
            let round = crate::ui::pill(r);
            f.canvas.fill_rounded_rect(r.x, r.y, r.w, r.h, round, fill);
            f.canvas.stroke_rounded_rect(r.x, r.y, r.w, r.h, round, 1.0, stroke);
            if touch.focused {
                f.focus_ring(r, round);
            }
            f.text_left(label, Rect::new(r.x + 12.0, r.y, r.w - 34.0, r.h), &ramp("caption", theme.text));
            f.glyph(*glyph, Rect::new(r.right() - 22.0, r.y + (r.h - 12.0) / 2.0, 12.0, 12.0), theme.text_secondary);
        }
        Piece::Choice(view, selected) => {
            // A selector bar: the chosen view has strong text and an accent
            // mark under it.
            let touch = f.hit(rect, action.unwrap_or(Action::None));
            f.tip(&format!("{} view", view.label()));
            f.state_layer(rect, crate::ui::pill(rect), touch, false);
            let color = if *selected { theme.text } else { theme.text_secondary };
            let style = if *selected { ramp("body-strong", color) } else { ramp("body", color) };
            f.text_centered(view.label(), Rect::new(rect.x + 2.0, rect.y, rect.w - 4.0, rect.h - 4.0), &style);
            if *selected {
                let mark = (rect.w * 0.4).clamp(12.0, 24.0);
                f.canvas.fill_rounded_rect(rect.x + (rect.w - mark) / 2.0, rect.bottom() - 3.0, mark, 3.0, 1.5, theme.accent_text);
            }
        }
        Piece::Tile(index) => {
            let app = &st.apps[*index];
            let button = rect.inset(2.0);
            let touch = f.hit(button, action.unwrap_or(Action::None));
            // No square under the pointer: the icon grows (ADR-0076).
            f.icon_look(button, radius, touch);
            let size = if touch.pressed { m.icon - 4.0 } else { m.icon };
            // Magnified under the pointer, growing into the room above it.
            let (x, y) = (rect.x + (rect.w - size) / 2.0, rect.y + 12.0 + (m.icon - size) / 2.0);
            // Keyed by its place on the page, which scrolling does not change.
            let place = ((element.rect.y.max(0.0) as usize) << 16) | element.rect.x.max(0.0) as usize;
            f.magnified_icon(crate::magnify::Key("start", place), &[&app.icon, "application-x-executable"], x, y, size, button, touch.focused, y - button.y);
            let label = Rect::new(rect.x + 4.0, rect.y + 12.0 + m.icon + 6.0, rect.w - 8.0, m.label_h + 2.0);
            f.text_centered(&app.name, label, &ramp("caption", theme.text));
        }
        Piece::Row(index, why) => {
            let app = &st.apps[*index];
            let touch = f.hit(rect, action.unwrap_or(Action::None));
            // No square under the pointer: the row's icon grows (ADR-0076).
            f.icon_look(rect, radius, touch);
            let place = ((element.rect.y.max(0.0) as usize) << 16) | element.rect.x.max(0.0) as usize;
            let key = crate::magnify::Key("start-row", place);
            let names = [app.icon.as_str(), "application-x-executable"];
            match why {
                Some(why) => {
                    let icon = 32.0 - if touch.pressed { 2.0 } else { 0.0 };
                    let square = Rect::new(rect.x + 10.0 + (32.0 - icon) / 2.0, rect.y + (rect.h - icon) / 2.0, icon, icon);
                    f.grow_icon(key, &names, square, rect, touch.focused, crate::magnify::Axis::Column);
                    let text_x = rect.x + 54.0;
                    let mid = rect.y + rect.h / 2.0;
                    let body = ramp("body", theme.text).line_height();
                    f.text_left(&app.name, Rect::new(text_x, mid - body, rect.w - 62.0, body), &ramp("body", theme.text));
                    f.text_left(why.label(), Rect::new(text_x, mid, rect.w - 62.0, m.label_h + 2.0), &ramp("caption", theme.text_muted));
                }
                None => {
                    let icon = m.list_icon;
                    let side = icon - if touch.pressed { 2.0 } else { 0.0 };
                    let square = Rect::new(rect.x + 12.0 + (icon - side) / 2.0, rect.y + (rect.h - side) / 2.0, side, side);
                    f.grow_icon(key, &names, square, rect, touch.focused, crate::magnify::Axis::Column);
                    f.text_left(&app.name, Rect::new(rect.x + 24.0 + icon, rect.y, rect.w - 36.0 - icon, rect.h), &ramp("body", theme.text));
                }
            }
        }
        Piece::File(index) => {
            let Some(entry) = recent_files(st).get(*index) else {
                return;
            };
            let touch = f.hit(rect, action.unwrap_or(Action::None));
            let when = recent::when_text(&chrono::Local::now(), entry.at);
            // The screen reader reads all of it; the pointer's tip is the
            // name and the whole folder.
            f.name(&file_reading(entry, &when));
            f.tip(&format!("{}\n{}", entry.name, entry.path.parent().map(|folder| folder.to_string_lossy()).unwrap_or_default()));
            f.icon_look(rect, radius, touch);
            let place = ((element.rect.y.max(0.0) as usize) << 16) | element.rect.x.max(0.0) as usize;
            let icon = 32.0 - if touch.pressed { 2.0 } else { 0.0 };
            let square = Rect::new(rect.x + 10.0 + (32.0 - icon) / 2.0, rect.y + (rect.h - icon) / 2.0, icon, icon);
            f.grow_icon(crate::magnify::Key("start-file", place), entry.kind.icons, square, rect, touch.focused, crate::magnify::Axis::Column);
            let text_x = rect.x + 54.0;
            let room = rect.w - 62.0;
            let mid = rect.y + rect.h / 2.0;
            let body = ramp("body", theme.text).line_height();
            f.text_left(&entry.name, Rect::new(text_x, mid - body, room, body), &ramp("body", theme.text));
            let caption = ramp("caption", theme.text_muted);
            let line = where_and_when(&mut f.res.text, &entry.folder, &when, &caption, room);
            f.text_left(&line, Rect::new(text_x, mid, room, m.label_h + 2.0), &caption);
        }
        Piece::Letter(letter) => {
            let touch = f.hit(rect, action.unwrap_or(Action::None));
            f.tip("Go to a letter");
            f.state_layer(rect, radius, touch, false);
            f.text_left(&letter.to_string(), Rect::new(rect.x + 16.0, rect.y, rect.w - 16.0, rect.h), &ramp("body-strong", theme.text));
        }
    }
}

/// What the screen reader says of a recent file: its name, that it is a
/// file, where it is and when it was opened.
pub fn file_reading(entry: &recent::Entry, when: &str) -> String {
    if when.is_empty() {
        format!("{}, file in {}", entry.name, entry.folder)
    } else {
        format!("{}, file in {}, opened {}", entry.name, entry.folder, when.to_lowercase())
    }
}

/// The second line of a recent file: where it is and when it was opened.
/// In a narrow row the folder is cut short and the time stays.
fn where_and_when(text: &mut TextEngine, folder: &str, when: &str, style: &boswas_ui::text::TextStyle, room: f32) -> String {
    if when.is_empty() {
        return folder.to_owned();
    }
    let tail = format!(" · {when}");
    let left = (room - text.measure(&tail, style).0).max(0.0);
    format!("{}{tail}", text.elide(folder, style, left))
}

/// The index of letters over the list: a letter with applications goes to
/// its heading; the others are shown dimmed.
fn draw_index(f: &mut Frame, st: &State, geo: &Geometry) {
    let theme = f.theme();
    let radius = tokens().radius_control;
    f.material(geo.view, [0.0; 4], "acrylic");
    f.area(geo.view, Action::Start(Act::CloseIndex));
    let present: Vec<char> = st.apps.iter().map(letter_of).collect();
    for (letter, rect) in index_cells(geo, &index_letters(&st.apps)) {
        let label = letter.to_string();
        if present.contains(&letter) {
            let touch = f.hit(rect, Action::Start(Act::Jump(letter)));
            f.state_layer(rect, radius, touch, false);
            f.text_centered(&label, rect, &ramp("subtitle", theme.text));
        } else {
            f.text_centered(&label, rect, &ramp("body-large", theme.text_muted.alpha(0.45)));
        }
    }
}

fn draw_results(f: &mut Frame, st: &State, geo: &Geometry) {
    let theme = f.theme();
    let radius = tokens().radius_control;
    let row_h = geo.m.row_h;
    let mut y = geo.view.y + 4.0;
    let bottom = geo.footer.y - 8.0;
    let mut last_kind = 0u8;
    let heading_h = geo.m.header_h + 4.0;
    for (position, result) in st.start.results.iter().enumerate() {
        let (kind, heading) = match result {
            _ if position == 0 => (1, "Best match"),
            ResultItem::App(_) => (2, "Apps"),
            ResultItem::Setting(_) => (3, "Settings"),
            ResultItem::File(_) => (4, "Recent files"),
            ResultItem::Web(_) => (5, "Search the web"),
            ResultItem::Run(_) => (6, "Command"),
        };
        let height = if position == 0 { (row_h + 24.0).max(64.0) } else { row_h };
        let heading_height = if kind != last_kind { heading_h } else { 0.0 };
        if y + heading_height + height > bottom {
            break;
        }
        if kind != last_kind {
            f.text_left(heading, Rect::new(geo.x + 8.0, y, geo.w - 16.0, heading_h), &ramp("body-strong", theme.text));
            y += heading_h;
            last_kind = kind;
        }
        let row = Rect::new(geo.x, y + 2.0, geo.w, height - 4.0);
        let mut touch = f.area(row, Action::Start(Act::Result(position)));
        touch.focused = false;
        let selected = st.start.selected == position;
        // No square: the result Enter opens has its accent bar, and the icon
        // under the pointer grows (ADR-0076); a contrast theme keeps its
        // outlines.
        if theme.is_contrast() {
            f.selectable_row(row, radius, touch, selected);
        }
        if selected {
            f.canvas.fill_rounded_rect(row.x, row.y + (row.h - 16.0) / 2.0, 3.0, 16.0, 1.5, theme.accent_text);
        }
        let icon_size = if position == 0 { 40.0 } else { 24.0 };
        // The best match is large at rest: it grows under the pointer and not
        // for being selected, or it would lie against its bar and its name.
        let grown = selected && position != 0;
        let (icon_x, icon_y) = (row.x + 14.0, row.y + (row.h - icon_size) / 2.0);
        let square = Rect::new(icon_x, icon_y, icon_size, icon_size);
        let key = crate::magnify::Key("start-result", position);
        let text_x = icon_x + icon_size + 12.0;
        let text_w = row.right() - text_x - 12.0;
        let (title, subtitle): (String, String) = match result {
            ResultItem::App(index) => {
                let app = &st.apps[*index];
                f.grow_icon(key, &[&app.icon, "application-x-executable"], square, row, grown, crate::magnify::Axis::Column);
                (app.name.clone(), "App".into())
            }
            ResultItem::Setting(index) => {
                let (_, label, icon, _) = SETTINGS[*index];
                f.grow_icon(key, &[icon, "preferences-system"], square, row, grown, crate::magnify::Axis::Column);
                (label.to_owned(), "Settings".into())
            }
            ResultItem::File(index) => match st.recent.entries.get(*index) {
                Some(entry) => {
                    f.name(&format!("{}, recent file in {}", entry.name, entry.folder));
                    f.grow_icon(key, entry.kind.icons, square, row, grown, crate::magnify::Axis::Column);
                    (entry.name.clone(), format!("Recent file in {}", entry.folder))
                }
                None => (String::new(), String::new()),
            },
            ResultItem::Web(query) => {
                f.grow_icon(key, &["web-browser", "applications-internet", "system-search"], square, row, grown, crate::magnify::Axis::Column);
                (format!("Search DuckDuckGo for “{query}”"), "Opens your browser".into())
            }
            ResultItem::Run(command) => {
                f.grow_icon(key, &["utilities-terminal"], square, row, grown, crate::magnify::Axis::Column);
                (format!("Run “{command}”"), "Command".into())
            }
        };
        if position == 0 {
            let body = ramp("body-strong", theme.text).line_height();
            let mid = row.y + row.h / 2.0;
            f.text_left(&title, Rect::new(text_x, mid - body, text_w, body), &ramp("body-strong", theme.text));
            f.text_left(&subtitle, Rect::new(text_x, mid, text_w, geo.m.label_h + 2.0), &ramp("caption", theme.text_muted));
        } else {
            f.text_left(&title, Rect::new(text_x, row.y, text_w, row.h), &ramp("body", theme.text));
        }
        y += height;
    }
    if st.start.results.is_empty() {
        f.text_left("No results", Rect::new(geo.x + 8.0, y, geo.w - 16.0, 32.0), &ramp("body", theme.text_muted));
    }
}

/// Where the keyboard focus goes from `current` in direction `nav`: through
/// the whole page (also what is scrolled out of sight), then to the
/// buttons at the bottom (`footer`, surface coordinates) and back.
/// `None` leaves the focus in the search box.
pub fn navigate(page: &Page, footer: &[Hit], current: Option<&Action>, nav: Nav) -> Option<Action> {
    let content = page.hits();
    let on_page = matches!(current, Some(Action::Start(act)) if act.on_page());
    let in_footer = matches!(current, Some(Action::Start(act)) if act.in_footer());
    let first_footer = || footer.first().map(|h| h.action.clone());
    let last_footer = || footer.last().map(|h| h.action.clone());
    let first_content = || content.first().map(|h| h.action.clone());
    let last_content = || content.last().map(|h| h.action.clone());
    if on_page {
        if let Some(next) = crate::ui::navigate(&content, current, nav) {
            // Tab and Shift+Tab leave the page at its ends.
            let position = content.iter().position(|h| Some(&h.action) == current);
            let wrapped = match (nav, position) {
                (Nav::Next, Some(p)) => p + 1 == content.len(),
                (Nav::Previous, Some(p)) => p == 0,
                _ => false,
            };
            if !wrapped {
                return Some(next);
            }
        }
        return match nav {
            Nav::Down | Nav::Next => first_footer().or_else(first_content),
            Nav::Previous => last_footer().or_else(last_content),
            Nav::Up => None,
            _ => current.cloned(),
        };
    }
    if in_footer {
        return match nav {
            Nav::Left | Nav::Right => crate::ui::navigate(footer, current, nav).or_else(|| current.cloned()),
            Nav::Next => {
                let position = footer.iter().position(|h| Some(&h.action) == current);
                match position {
                    Some(p) if p + 1 < footer.len() => Some(footer[p + 1].action.clone()),
                    _ => first_content().or_else(first_footer),
                }
            }
            Nav::Previous => {
                let position = footer.iter().position(|h| Some(&h.action) == current);
                match position {
                    Some(p) if p > 0 => Some(footer[p - 1].action.clone()),
                    _ => last_content().or_else(last_footer),
                }
            }
            Nav::Up => last_content().or_else(|| current.cloned()),
            Nav::Down => current.cloned(),
        };
    }
    // From the search box.
    match nav {
        Nav::Down | Nav::Next | Nav::Right => first_content().or_else(first_footer),
        Nav::Previous => last_footer().or_else(last_content),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn app(id: &str, name: &str, keywords: &[&str]) -> App {
        App {
            id: id.into(),
            name: name.into(),
            comment: String::new(),
            icon: String::new(),
            exec: vec![id.into()],
            terminal: false,
            keywords: keywords.iter().map(|k| (*k).to_owned()).collect(),
            wm_class: String::new(),
            actions: Vec::new(),
            categories: Vec::new(),
        }
    }

    fn apps() -> Vec<App> {
        vec![
            app("com.boswas.ArchiveManager", "Archive Manager", &[]),
            app("com.boswas.Calculator", "Calculator", &[]),
            app("com.boswas.Files", "Files", &["folder"]),
            app("firefox-esr", "Firefox", &["browser", "web"]),
            app("com.boswas.Terminal", "Terminal", &["shell"]),
            app("zz.app", "9 Lives", &[]),
        ]
    }

    #[test]
    fn a_new_user_gets_the_defaults_then_everything_else() {
        let apps = apps();
        let ids = pinned_ids(&ShellConfig::default(), &apps);
        assert_eq!(&ids[..5], ["firefox-esr", "com.boswas.Files", "com.boswas.Calculator", "com.boswas.Terminal", "com.boswas.ArchiveManager"]);
        assert_eq!(ids.len(), apps.len(), "the page is filled with the other applications");
        let mut config = ShellConfig::default();
        config.start = Some(vec!["firefox-esr".into(), "not.installed".into()]);
        assert_eq!(pinned_ids(&config, &apps), ["firefox-esr"], "the user's list is used as it is");
        config.start = Some(Vec::new());
        assert!(pinned_ids(&config, &apps).is_empty());
        // Many other applications: the first rows are filled, no more.
        let mut many = apps.clone();
        many.extend((0..40).map(|i| app(&format!("other{i:02}"), &format!("Other {i:02}"), &[])));
        let ids = pinned_ids(&ShellConfig::default(), &many);
        assert_eq!(ids.len(), DEFAULT_FILL);
        assert_eq!(&ids[..2], ["firefox-esr", "com.boswas.Files"], "the defaults that are installed come first");
    }

    #[test]
    fn the_web_search_is_duckduckgo_and_its_query_cannot_escape() {
        // ADR-0077.
        assert_eq!(web_search_url("boswas os"), "https://duckduckgo.com/?q=boswas%20os");
        assert_eq!(web_search_url("  a&b=c#d?e/f+g  "), "https://duckduckgo.com/?q=a%26b%3Dc%23d%3Fe%2Ff%2Bg");
        assert_eq!(web_search_url("ünï \"x\" <y> %"), "https://duckduckgo.com/?q=%C3%BCn%C3%AF%20%22x%22%20%3Cy%3E%20%25");
        assert_eq!(web_search_url("a-b_c.d~e"), "https://duckduckgo.com/?q=a-b_c.d~e");
        let url = web_search_url("x\ny https://evil.example/ $(reboot)");
        assert!(url.starts_with(WEB_SEARCH) && url[WEB_SEARCH.len()..].chars().all(|c| c.is_ascii_alphanumeric() || "-._~%".contains(c)), "{url}");
    }

    #[test]
    fn search_offers_apps_settings_and_a_command() {
        let apps = apps();
        let usage = HashMap::new();
        assert!(search(&apps, &usage, &[], "  ").is_empty());
        let results = search(&apps, &usage, &[], "fi");
        assert_eq!(results[0], ResultItem::App(2), "Files starts with the query");
        assert_eq!(results[1], ResultItem::App(3));
        assert_eq!(results.last(), Some(&ResultItem::Run("fi".into())));
        assert_eq!(results[results.len() - 2], ResultItem::Web("fi".into()), "the web before the command");
        let wifi = search(&apps, &usage, &[], "wifi");
        assert!(wifi.iter().any(|r| matches!(r, ResultItem::Setting(i) if SETTINGS[*i].0 == "network")), "{wifi:?}");
        let display = search(&apps, &usage, &[], "Disp");
        assert!(matches!(display[0], ResultItem::Setting(i) if SETTINGS[i].0 == "display"), "{display:?}");
        // An application that only mentions the word does not outrank the page.
        let mut more = apps.clone();
        let mut viewer = app("im.display", "ImageMagick", &[]);
        viewer.comment = "Display and edit images".into();
        more.push(viewer);
        let display = search(&more, &usage, &[], "disp");
        assert!(matches!(display[0], ResultItem::Setting(i) if SETTINGS[i].0 == "display"), "{display:?}");
        assert!(display.contains(&ResultItem::App(more.len() - 1)));
        assert_eq!(display.iter().filter(|r| matches!(r, ResultItem::Setting(_))).count(), 1);
        assert_eq!(search(&apps, &usage, &[], "xyzzy"), [ResultItem::Web("xyzzy".into()), ResultItem::Run("xyzzy".into())]);
        let long = "x".repeat(WEB_QUERY_MAX + 1);
        assert!(!search(&apps, &usage, &[], &long).iter().any(|r| matches!(r, ResultItem::Web(_))), "not too long a text");
        assert_eq!(settings_command("display"), ["boswas-control-center", "--page", "display"]);
    }

    #[test]
    fn settings_keys_are_unique_and_plain() {
        let mut keys: Vec<&str> = SETTINGS.iter().map(|s| s.0).collect();
        // Words of lower-case letters joined by hyphens: safe as an argument, and Control Center's own keys.
        assert!(keys.iter().all(|k| !k.is_empty() && k.split('-').all(|w| !w.is_empty() && w.chars().all(|c| c.is_ascii_lowercase()))));
        keys.sort_unstable();
        keys.dedup();
        assert_eq!(keys.len(), SETTINGS.len());
    }

    #[test]
    fn keys_edit_the_query_and_walk_the_results() {
        let apps = apps();
        let usage = HashMap::new();
        let mut start = Start::default();
        assert_eq!(start.key(Keysym::Down, false, &apps, &usage, &[]), KeyOutcome::Ignored, "with no query the page has the arrows");
        assert_eq!(start.key(Keysym::Page_Down, false, &apps, &usage, &[]), KeyOutcome::Ignored, "and the page keys");
        assert_eq!(start.key(Keysym::Escape, false, &apps, &usage, &[]), KeyOutcome::Close);
        assert_eq!(start.typed("f", &apps, &usage, &[]), KeyOutcome::Redraw);
        assert!(start.searching() && start.results.len() >= 3);
        assert_eq!(start.key(Keysym::Down, false, &apps, &usage, &[]), KeyOutcome::Redraw);
        assert_eq!(start.selected, 1);
        assert_eq!(start.key(Keysym::Up, false, &apps, &usage, &[]), KeyOutcome::Redraw);
        assert_eq!(start.key(Keysym::Up, false, &apps, &usage, &[]), KeyOutcome::Redraw);
        assert_eq!(start.selected, start.results.len() - 1, "wraps to the command row");
        assert!(matches!(start.key(Keysym::Return, false, &apps, &usage, &[]), KeyOutcome::Activate(ResultItem::Run(_))));
        assert_eq!(start.key(Keysym::BackSpace, false, &apps, &usage, &[]), KeyOutcome::Redraw);
        assert!(!start.searching() && start.results.is_empty());
        start.typed("te", &apps, &usage, &[]);
        assert_eq!(start.key(Keysym::Escape, false, &apps, &usage, &[]), KeyOutcome::Redraw, "Esc first clears the query");
        assert!(start.query.is_empty());
        start.index = true;
        assert_eq!(start.key(Keysym::Escape, false, &apps, &usage, &[]), KeyOutcome::Redraw, "then closes the index of letters");
        assert!(!start.index);
        assert_eq!(start.key(Keysym::Escape, false, &apps, &usage, &[]), KeyOutcome::Close, "then closes Start");
        start.index = true;
        start.typed("x", &apps, &usage, &[]);
        assert!(!start.index, "typing closes the index");
    }

    #[test]
    fn all_apps_are_listed_under_letters() {
        let rows = all_rows(&apps());
        assert_eq!(rows[0], ListRow::Letter('A'));
        assert_eq!(rows[1], ListRow::App(0));
        assert_eq!(rows[2], ListRow::Letter('C'));
        assert_eq!(rows.iter().filter(|r| matches!(r, ListRow::Letter('F'))).count(), 1, "Files and Firefox share one heading");
        assert_eq!(rows[rows.len() - 2], ListRow::Letter('#'));
        assert!(all_rows(&[]).is_empty());
        let mut more = apps();
        more.push(app("de.example", "Ärzte", &[]));
        more.push(app("in.example", "हिंदी", &[]));
        let letters = index_letters(&more);
        assert_eq!(&letters[..26], ('A'..='Z').collect::<Vec<_>>().as_slice());
        assert_eq!(letters.last(), Some(&'#'));
        assert!(letters.contains(&'Ä') && letters.contains(&'ह'), "{letters:?}");
    }

    #[test]
    fn applications_fall_into_categories_like_windows() {
        let with = |name: &str, categories: &str| App { categories: categories.split(';').filter(|c| !c.is_empty()).map(str::to_owned).collect(), ..app(name, name, &[]) };
        // The Categories of the system applications' desktop entries.
        let cases = [
            ("Firefox", "Network;WebBrowser;", "Internet"),
            ("Files", "System;FileTools;FileManager;Utility;Core;Qt;", "Utilities & tools"),
            ("Photos", "Graphics;Viewer;2DGraphics;RasterGraphics;Photography;Qt;", "Creativity"),
            ("Camera", "AudioVideo;Video;Recorder;Graphics;Photography;Qt;", "Creativity"),
            ("Media Player", "AudioVideo;Audio;Video;Player;Qt;", "Entertainment"),
            ("Calendar", "Office;Calendar;Qt;", "Productivity"),
            ("Document Viewer", "Office;Viewer;Qt;", "Productivity"),
            ("Text Editor", "Utility;TextEditor;Qt;", "Productivity"),
            ("Calculator", "Utility;Calculator;Qt;", "Utilities & tools"),
            ("Archive Manager", "Utility;Archiving;Compression;Qt;", "Utilities & tools"),
            ("Terminal", "System;TerminalEmulator;", "System"),
            ("Control Center", "Settings;System;Qt;", "System"),
            ("Task Manager", "System;Monitor;", "System"),
            ("A game", "Game;ArcadeGame;", "Entertainment"),
            ("Unsorted", "", "Other"),
            ("Qt only", "Qt;KDE;", "Other"),
        ];
        for (name, categories, group) in cases {
            assert_eq!(CATEGORIES[category_of(&with(name, categories))], group, "{name}");
        }
        let list: Vec<App> = cases.iter().map(|(n, c, _)| with(n, c)).collect();
        let groups = category_groups(&list);
        let names: Vec<&str> = groups.iter().map(|(g, _)| CATEGORIES[*g]).collect();
        assert_eq!(names, ["Productivity", "Creativity", "Utilities & tools", "Entertainment", "Internet", "System", "Other"]);
        assert_eq!(groups.iter().map(|(_, m)| m.len()).sum::<usize>(), list.len(), "every application once");
        assert!(category_groups(&[]).is_empty());
    }

    #[test]
    fn recommended_lists_the_most_used_first() {
        let apps = apps();
        let usage: HashMap<String, u32> = [("firefox-esr".to_owned(), 9), ("com.boswas.Calculator".to_owned(), 2), ("gone".to_owned(), 50), ("com.boswas.ArchiveManager".to_owned(), 0)].into();
        assert_eq!(recommended(&apps, &usage, 6), [3, 1]);
        assert_eq!(recommended(&apps, &usage, 1), [3]);
        assert!(recommended(&apps, &HashMap::new(), 6).is_empty());
    }

    #[test]
    fn recommendations_follow_the_settings() {
        let apps = apps();
        let usage: HashMap<String, u32> = [("firefox-esr".to_owned(), 9), ("com.boswas.Calculator".to_owned(), 2)].into();
        let mut seen = SeenApps::default();
        let ids: Vec<&str> = apps.iter().map(|a| a.id.as_str()).filter(|id| *id != "zz.app" && *id != "firefox-esr").collect();
        seen.update(&ids, 10);
        let all: Vec<&str> = apps.iter().map(|a| a.id.as_str()).collect();
        seen.update(&all, 100);
        let mut start = settings::Start::default();
        let list = recommendations(&apps, &usage, &seen, &start, 200, 6);
        assert_eq!(list[0].1, Why::RecentlyAdded);
        assert_eq!(list.iter().filter(|(_, why)| *why == Why::RecentlyAdded).count(), 2, "Firefox and 9 Lives are new");
        assert_eq!(list.iter().filter(|(i, _)| *i == 3).count(), 1, "Firefox is listed once");
        assert!(list.contains(&(1, Why::FrequentlyUsed)));
        start.recently_added = false;
        assert_eq!(recommendations(&apps, &usage, &seen, &start, 200, 6), [(3, Why::FrequentlyUsed), (1, Why::FrequentlyUsed)]);
        start.most_used = false;
        assert!(recommendations(&apps, &usage, &seen, &start, 200, 6).is_empty());
        start.recently_added = true;
        assert_eq!(recommendations(&apps, &usage, &seen, &start, 200, 2).len(), 1, "new ones take half the room at most");
        assert_eq!(why_labels(), ["Recently added", "Frequently used"]);
        assert_eq!(folder_slots(&[Folder::Settings, Folder::Music, Folder::Videos], 100.0), [Folder::Settings, Folder::Music]);
        assert!(folder_slots(&[Folder::Settings], -5.0).is_empty());
    }

    fn why_labels() -> [&'static str; 2] {
        [Why::RecentlyAdded.label(), Why::FrequentlyUsed.label()]
    }

    #[test]
    fn start_grows_with_the_output_and_keeps_off_the_taskbar() {
        // Eight columns of pins on wide outputs, six where eight do not fit.
        assert_eq!(columns_for((1920.0, 1080.0)), 8);
        assert_eq!(columns_for((2560.0, 1440.0)), 8);
        assert_eq!(columns_for((1600.0, 900.0)), 8);
        assert_eq!(columns_for((1366.0, 768.0)), 6);
        assert_eq!(columns_for((1536.0, 864.0)), 6, "1920x1080 at 125 %");
        assert_eq!(columns_for((1280.0, 1024.0)), 6);
        // 832 x 918 at 1920x1080: 8 x 96 + 2 x 32, and 85 % of the height.
        assert_eq!(panel_size((1920.0, 1080.0)), (832.0, 918.0));
        assert_eq!(panel_size((1366.0, 768.0)), (640.0, 652.0));
        assert_eq!(panel_size((2560.0, 1440.0)), (832.0, 1200.0), "at most start-max-height");
        assert_eq!(panel_size((1536.0, 864.0)), (640.0, 734.0));
        // Never over the taskbar and its margins, never wider than the output.
        let (w, h) = panel_size((800.0, 600.0));
        assert_eq!((w, h), (640.0, 510.0));
        let (w, h) = panel_size((480.0, 400.0));
        assert!(w <= 480.0 - 24.0 && h <= 400.0 - 48.0 - 24.0, "{w} x {h}");
        let geo = geometry(Rect::new(12.0, 12.0, 832.0, 918.0), StartLayout::Default);
        assert_eq!((geo.columns, geo.cell_w), (8, 96.0));
        assert_eq!((geo.pin_rows, geo.recommended_rows), (2, 2));
        assert!(geo.footer.bottom() == 930.0 && geo.search.x == 44.0 && geo.view.bottom() == geo.footer.y);
        let narrow = geometry(Rect::new(12.0, 12.0, 640.0, 652.0), StartLayout::Default);
        assert_eq!((narrow.columns, narrow.cell_w), (6, 96.0));
        assert_eq!(geometry(Rect::new(12.0, 12.0, 400.0, 360.0), StartLayout::Default).columns, 4);
        // The layouts trade rows of pins for rows of recommendations.
        assert_eq!(layout_rows(StartLayout::MorePins), (3, 1));
        assert_eq!(layout_rows(StartLayout::MoreRecommendations), (1, 3));
        // Pins and the grid at 36 px (Windows: 32), the list at 24.
        let m = metrics();
        assert_eq!((m.icon, m.list_icon, m.cell_h), (36.0, 24.0, 88.0));
    }

    #[test]
    fn recommended_shares_its_places_between_applications_and_files() {
        // (applications, files, places) -> (applications shown, files shown).
        for (given, shown) in [
            ((4, 0, 4), (4, 0)),
            ((4, 1, 4), (3, 1)),
            ((4, 9, 4), (2, 2)),
            ((1, 9, 4), (1, 3)),
            ((0, 9, 4), (0, 4)),
            ((0, 0, 4), (0, 0)),
            ((2, 9, 2), (1, 1)),
            ((0, 1, 2), (0, 1)),
            ((6, 2, 6), (4, 2)),
            ((6, 9, 6), (3, 3)),
            ((2, 3, 6), (2, 3)),
        ] {
            assert_eq!(share(given.0, given.1, given.2), shown, "{given:?}");
            assert!(shown.0 + shown.1 <= given.2);
        }
        let mut start = settings::Start::default();
        assert!(empty_hint(&start).contains("files you opened last") && empty_hint(&start).contains("applications"));
        start.recent_files = false;
        assert_eq!(empty_hint(&start), "New applications and the applications you use most will appear here.");
        start = settings::Start { recently_added: false, most_used: false, ..settings::Start::default() };
        assert_eq!(empty_hint(&start), "The files you opened last will appear here.");
    }

    /// The pieces of "Recommended" on a page: its applications, its files
    /// and its button.
    fn recommended_pieces(page: &Page) -> (Vec<Rect>, Vec<(usize, Rect)>, Option<&'static str>) {
        let apps = page.elements.iter().filter(|e| matches!(e.piece, Piece::Row(_, Some(_)))).map(|e| e.rect).collect();
        let files = page.elements.iter().filter_map(|e| if let Piece::File(index) = e.piece { Some((index, e.rect)) } else { None }).collect();
        let button = page.elements.iter().find(|e| e.act == Some(Act::MoreFiles)).and_then(|e| if let Piece::Button(label, _) = e.piece { Some(label) } else { None });
        (apps, files, button)
    }

    #[test]
    fn recent_files_are_laid_out_with_none_one_and_many_in_every_layout() {
        let mut st = State::for_tests();
        // Two recommended applications: Firefox is used, the long one too.
        st.usage.counts.insert("zz.long".into(), 2);
        let panel = Rect::new(12.0, 12.0, 832.0, 918.0);
        let mut text = TextEngine::new();
        for (layout, places) in [(StartLayout::Default, 4), (StartLayout::MorePins, 2), (StartLayout::MoreRecommendations, 6)] {
            st.desktop.start.layout = layout;
            let geo = geometry(panel, layout);
            assert_eq!(2 * geo.recommended_rows, places);
            st.recent.entries.clear();
            st.start.reset();
            let without = page(&st, &geo, &mut text);
            let (apps, files, button) = recommended_pieces(&without);
            assert_eq!((apps.len(), files.len(), button), (2, 0, None), "{layout:?}: no files, no button");
            for count in [1, 12] {
                st.recent.entries = recent::sample(count);
                st.start.reset();
                let collapsed = page(&st, &geo, &mut text);
                let (apps, files, button) = recommended_pieces(&collapsed);
                let (apps_fit, files_fit) = share(2, count, places);
                assert_eq!((apps.len(), files.len()), (apps_fit, files_fit), "{layout:?} with {count}");
                assert!(apps.len() + files.len() <= places, "the layout's rows hold");
                assert_eq!(button, (count > files_fit).then_some("More files"), "{layout:?} with {count}");
                assert_eq!(files.iter().map(|(index, _)| *index).collect::<Vec<_>>(), (0..files_fit).collect::<Vec<_>>(), "the newest first");
                // Two to a row inside the content column, applications
                // first, nothing on top of anything.
                let rows: Vec<Rect> = apps.iter().copied().chain(files.iter().map(|(_, r)| *r)).collect();
                for (slot, rect) in rows.iter().enumerate() {
                    assert!(rect.x >= geo.x && rect.right() <= geo.x + geo.w + 0.5 && rect.w >= 200.0, "{rect:?}");
                    assert_eq!(rect.x, geo.x + (slot % 2) as f32 * geo.w / 2.0);
                    assert_eq!(rect.y, rows[0].y + (slot / 2) as f32 * geo.m.rec_h);
                    assert!(rows.iter().enumerate().all(|(other, r)| other == slot || !crate::ui::overlap(rect, r)), "{rect:?} overlaps");
                }
                let grown = (rows.len().div_ceil(2) as f32 - 1.0) * geo.m.rec_h;
                assert!((collapsed.height - (without.height + grown.max(0.0))).abs() < 0.01, "the page grows by whole rows only");
                // "More files": every file, the applications as they were.
                st.start.more_files = true;
                let all = page(&st, &geo, &mut text);
                let (apps_all, files_all, button) = recommended_pieces(&all);
                assert_eq!((apps_all.len(), files_all.len()), (apps_fit, count));
                assert_eq!(button, (count > files_fit).then_some("Fewer files"));
                assert!(all.height >= collapsed.height);
                // The button sits in the title's line, at the right, clear of the title.
                if let Some(element) = all.find(&Act::MoreFiles) {
                    let title = all.elements.iter().find(|e| e.piece == Piece::Title("Recommended")).unwrap();
                    assert_eq!(element.rect.y, title.rect.y);
                    assert!(element.rect.right() <= geo.x + geo.w && element.rect.x > geo.x + 200.0);
                }
            }
        }
        // Each of the three switches alone keeps the section; the files'
        // switch off shows none of them, whatever was read before.
        st.desktop.start.layout = StartLayout::Default;
        let geo = geometry(panel, StartLayout::Default);
        st.recent.entries = recent::sample(12);
        st.start.reset();
        st.desktop.start.recent_files = false;
        let (apps, files, button) = recommended_pieces(&page(&st, &geo, &mut text));
        assert_eq!((apps.len(), files.len(), button), (2, 0, None));
        st.desktop.start.recently_added = false;
        st.desktop.start.most_used = false;
        let none = page(&st, &geo, &mut text);
        assert!(!none.elements.iter().any(|e| e.piece == Piece::Title("Recommended")), "all three off: the section is gone");
        st.desktop.start.recent_files = true;
        let only_files = page(&st, &geo, &mut text);
        let (apps, files, button) = recommended_pieces(&only_files);
        assert_eq!((apps.len(), files.len(), button), (0, 4, Some("More files")), "files take the applications' places");
        st.recent.entries.clear();
        let empty = page(&st, &geo, &mut text);
        assert!(empty.elements.iter().any(|e| e.piece == Piece::Hint("The files you opened last will appear here.")));
        // A narrow Start (a small screen) still holds two to a row.
        let small = geometry(Rect::new(12.0, 12.0, 400.0, 360.0), StartLayout::Default);
        st.recent.entries = recent::sample(3);
        let (_, files, _) = recommended_pieces(&page(&st, &small, &mut text));
        assert!(files.iter().all(|(_, r)| r.x >= small.x && r.right() <= small.x + small.w + 0.5));
    }

    #[test]
    fn the_keyboard_reaches_the_recent_files_and_their_button() {
        let mut st = State::for_tests();
        // Two recommended applications (Firefox, then the long one) over
        // two files, and more files than fit.
        st.usage.counts.insert("zz.long".into(), 2);
        st.recent.entries = recent::sample(7);
        let panel = Rect::new(12.0, 12.0, 640.0, 652.0);
        let geo = geometry(panel, st.desktop.start.layout);
        let mut text = TextEngine::new();
        let page = page(&st, &geo, &mut text);
        assert!(Act::RecentFile(0).on_page() && Act::MoreFiles.on_page());
        let from = |act: Act, nav: Nav| navigate(&page, &[], Some(&Action::Start(act)), nav);
        let (firefox, long) = (st.app_index("firefox-esr").unwrap(), st.app_index("zz.long").unwrap());
        // The arrows: down from an application to the file under it, across
        // the row, back up, and on down to "All".
        assert_eq!(from(Act::Recommended(firefox), Nav::Down), Some(Action::Start(Act::RecentFile(0))));
        assert_eq!(from(Act::Recommended(long), Nav::Down), Some(Action::Start(Act::RecentFile(1))));
        assert_eq!(from(Act::RecentFile(0), Nav::Right), Some(Action::Start(Act::RecentFile(1))));
        assert_eq!(from(Act::RecentFile(1), Nav::Left), Some(Action::Start(Act::RecentFile(0))));
        assert_eq!(from(Act::RecentFile(0), Nav::Up), Some(Action::Start(Act::Recommended(firefox))));
        assert!(matches!(from(Act::RecentFile(0), Nav::Down), Some(Action::Start(Act::All(_) | Act::View(_)))));
        // Down from the pins comes through the section (from a pin over a row).
        let mut focus: Option<Action> = None;
        let mut through = false;
        for pin in page.hits().iter().filter(|hit| matches!(hit.action, Action::Start(Act::App(_)))) {
            focus = Some(pin.action.clone());
            for _ in 0..8 {
                focus = navigate(&page, &[], focus.as_ref(), Nav::Down);
                through |= matches!(focus, Some(Action::Start(Act::RecentFile(_))));
            }
        }
        assert!(through, "the arrows lead from the pins to the files: {focus:?}");
        // Tab goes through every file, then to "More files", then on.
        let order: Vec<Act> = page.hits().into_iter().filter_map(|hit| if let Action::Start(act) = hit.action { Some(act) } else { None }).collect();
        let files: Vec<usize> = order.iter().filter_map(|a| if let Act::RecentFile(i) = a { Some(*i) } else { None }).collect();
        assert_eq!(files, [0, 1], "two applications and two files in the default layout");
        let button = order.iter().position(|a| *a == Act::MoreFiles).expect("more files than fit");
        assert_eq!(order[button - 1], Act::RecentFile(1), "the button follows the files");
        assert_eq!(order[button - 3], Act::Recommended(long), "which follow the applications");
        assert_eq!(from(Act::RecentFile(1), Nav::Next), Some(Action::Start(Act::MoreFiles)));
        assert!(matches!(from(Act::MoreFiles, Nav::Next), Some(Action::Start(Act::View(_)))));
        assert_eq!(from(Act::MoreFiles, Nav::Previous), Some(Action::Start(Act::RecentFile(1))));
        // Every file of the longer list too, scrolled to as the focus goes.
        st.start.more_files = true;
        let all = super::page(&st, &geo, &mut text);
        let mut focus = Some(Action::Start(Act::RecentFile(0)));
        let mut reached = vec![0];
        for _ in 0..7 {
            focus = navigate(&all, &[], focus.as_ref(), Nav::Next);
            if let Some(Action::Start(Act::RecentFile(index))) = &focus {
                reached.push(*index);
                let element = all.find(&Act::RecentFile(*index)).unwrap();
                st.start.reveal(element.rect, geo.view.h, all.max_scroll(geo.view.h), Instant::now(), true);
                assert!(element.rect.y >= st.start.scroll - 0.5 && element.rect.bottom() <= st.start.scroll + geo.view.h + 0.5);
            }
        }
        assert_eq!(reached, [0, 1, 2, 3, 4, 5, 6]);
    }

    #[test]
    fn search_finds_recent_files_by_name_and_never_runs_them() {
        let apps = apps();
        let usage = HashMap::new();
        let home = std::path::Path::new("/home/asha");
        let file = |name: &str| recent::Entry::new(home.join(name), 1, Some(home));
        let files = vec![file("Documents/fire drill.sh"), file("Documents/Annual report.pdf"), file("Downloads/firefox-setup.exe"), file("Documents/campfire.txt"), file("Music/Fireworks.flac"), file("fi.desktop")];
        let results = search(&apps, &usage, &files, "fire");
        // Applications first, then the files, then the web and the command.
        assert_eq!(results[0], ResultItem::App(3), "Firefox, the application");
        let found: Vec<usize> = results.iter().filter_map(|r| if let ResultItem::File(i) = r { Some(*i) } else { None }).collect();
        assert_eq!(found, [0, 2, 4], "names that start with it, the newest first, three at most");
        let kinds: Vec<u8> = results
            .iter()
            .map(|r| match r {
                ResultItem::App(_) => 0,
                ResultItem::Setting(_) => 1,
                ResultItem::File(_) => 2,
                ResultItem::Web(_) => 3,
                ResultItem::Run(_) => 4,
            })
            .collect();
        assert!(kinds.windows(2).all(|pair| pair[0] <= pair[1]), "{results:?}");
        assert_eq!(results.last(), Some(&ResultItem::Run("fire".into())), "the command is the text typed, never a file");
        assert!(!results.iter().any(|r| matches!(r, ResultItem::Run(command) if command != "fire")));
        // A word inside the name, and part of a word from three letters on.
        assert!(search(&apps, &usage, &files, "report").contains(&ResultItem::File(1)));
        assert!(search(&apps, &usage, &files, "REP").contains(&ResultItem::File(1)));
        assert!(search(&apps, &usage, &files, "mpf").contains(&ResultItem::File(3)));
        assert!(!search(&apps, &usage, &files, "mp").contains(&ResultItem::File(3)));
        // Where it is does not match: only the name.
        assert!(!search(&apps, &usage, &files, "documents").iter().any(|r| matches!(r, ResultItem::File(_))));
        // With nothing else found a file is the best match; Enter opens it
        // (with its application: `activate_result` goes to `open_recent`).
        let only = search(&apps, &usage, &files, "annual");
        assert_eq!(only, [ResultItem::File(1), ResultItem::Web("annual".into()), ResultItem::Run("annual".into())]);
        // Without the list (the setting off) nothing changes.
        assert_eq!(search(&apps, &usage, &[], "annual"), [ResultItem::Web("annual".into()), ResultItem::Run("annual".into())]);
        // The results follow the list while Start is open.
        let mut start = Start::default();
        start.typed("annual", &apps, &usage, &files);
        assert_eq!(start.results[0], ResultItem::File(1));
        start.files_changed(&apps, &usage, &files[2..]);
        assert!(!start.results.iter().any(|r| matches!(r, ResultItem::File(_))), "the file left the list");
        let mut idle = Start::default();
        idle.files_changed(&apps, &usage, &files);
        assert!(idle.results.is_empty(), "nothing is searched while nothing is typed");
    }

    #[test]
    fn recent_files_are_drawn_with_name_place_time_and_the_icon_of_their_type() {
        use crate::ui::testing;
        let mut st = State::for_tests();
        st.recent.entries = recent::sample(12);
        st.start.more_files = true;
        for (output, text_scale) in [((1920.0, 1080.0), 100), ((1366.0, 768.0), 100), ((800.0, 600.0), 100), ((1920.0, 1080.0), 225)] {
            crate::ui::set_text_scale(text_scale);
            let (w, h) = panel_size(output);
            let panel = Rect::new(12.0, 12.0, w, h);
            let (sw, sh) = (w + 24.0, h + 24.0);
            for scale in [1.0, 1.5, 2.0] {
                let (canvas, hits) = testing::render(sw, sh, scale, boswas_ui::Scheme::Dark, None, None, |f| draw(f, &st, panel));
                assert!(canvas.data().chunks_exact(4).any(|p| p[3] > 0));
                assert!(testing::hits_are_inside(&hits, sw, sh), "{output:?} at {scale}");
                let files: Vec<&Hit> = hits.iter().filter(|h| matches!(h.action, Action::Start(Act::RecentFile(_)))).collect();
                assert!(!files.is_empty(), "{output:?}: some recent files are in sight");
                assert!(files.iter().all(|h| h.focusable && h.tooltip.as_deref().is_some_and(|tip| tip.contains("\n/home/asha/"))), "the tip is the name and the whole folder");
            }
        }
        crate::ui::set_text_scale(100);
        // A row draws other pixels than the bare panel: the icon and two lines.
        let panel = Rect::new(12.0, 12.0, 832.0, 918.0);
        let (with, hits) = testing::render(856.0, 942.0, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, &st, panel));
        let row = hits.iter().find(|h| h.action == Action::Start(Act::RecentFile(0))).unwrap().rect;
        st.recent.entries.clear();
        let (bare, _) = testing::render(856.0, 942.0, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, &st, panel));
        let differing = |x0: f32, x1: f32, y0: f32, y1: f32| {
            let mut count = 0;
            for y in y0 as u32..y1 as u32 {
                for x in x0 as u32..x1 as u32 {
                    if with.pixmap().pixel(x, y) != bare.pixmap().pixel(x, y) {
                        count += 1;
                    }
                }
            }
            count
        };
        let mid = row.y + row.h / 2.0;
        assert!(differing(row.x + 10.0, row.x + 42.0, row.y, row.bottom()) > 40, "the icon (or its stand-in)");
        assert!(differing(row.x + 54.0, row.right(), row.y, mid) > 20, "the name");
        assert!(differing(row.x + 54.0, row.right(), mid, row.bottom()) > 20, "where and when");
        // What the screen reader is told, and the second line when it is narrow.
        let entry = &recent::sample(1)[0];
        assert_eq!(file_reading(entry, "2 minutes ago"), "Annual report 2026.pdf, file in Documents/Reports, opened 2 minutes ago");
        assert_eq!(file_reading(entry, ""), "Annual report 2026.pdf, file in Documents/Reports");
        let mut text = TextEngine::new();
        let style = ramp("caption", Rgba::WHITE);
        assert_eq!(where_and_when(&mut text, "Documents/Reports", "2 minutes ago", &style, 400.0), "Documents/Reports · 2 minutes ago");
        let narrow = where_and_when(&mut text, "Documents/Reports/A rather long folder name", "Yesterday", &style, 150.0);
        assert!(narrow.ends_with(" · Yesterday") && narrow.contains('…') && text.measure(&narrow, &style).0 <= 152.0, "{narrow}");
        assert_eq!(where_and_when(&mut text, "Documents", "", &style, 400.0), "Documents");
    }

    #[test]
    fn the_page_scrolls_smoothly_and_reveals_the_focus() {
        let now = Instant::now();
        let mut start = Start::default();
        assert!(!start.animating(now));
        assert!(start.scroll_by(120.0, 1000.0, now, false));
        assert!(start.animating(now));
        assert!(start.offset(now) < 0.01, "it starts where it was");
        let mid = start.offset(now + scroll_duration() / 2);
        assert!(mid > 60.0 && mid < 120.0, "and slows down towards its end: {mid}");
        assert_eq!(start.offset(now + scroll_duration()), 120.0);
        assert!(!start.animating(now + scroll_duration()));
        // A second turn of the wheel while it moves goes on from there.
        let later = now + scroll_duration() / 2;
        assert!(start.scroll_by(120.0, 1000.0, later, false));
        assert_eq!(start.scroll, 240.0);
        assert!((start.offset(later) - mid).abs() < 0.01);
        // Kept within the page.
        assert!(start.scroll_to(5000.0, 1000.0, now, true));
        assert_eq!((start.scroll, start.offset(now)), (1000.0, 1000.0), "reduced motion jumps");
        assert!(!start.scroll_by(10.0, 1000.0, now, true), "the end stays");
        assert!(start.scroll_to(-50.0, 1000.0, now, true) && start.scroll == 0.0);
        // Revealing: as little as needed, with a margin.
        assert!(!start.reveal(Rect::new(0.0, 100.0, 50.0, 50.0), 400.0, 1000.0, now, true));
        assert!(start.reveal(Rect::new(0.0, 500.0, 50.0, 50.0), 400.0, 1000.0, now, true));
        assert_eq!(start.scroll, 550.0 + REVEAL_MARGIN - 400.0);
        assert!(start.reveal(Rect::new(0.0, 20.0, 50.0, 50.0), 400.0, 1000.0, now, true));
        assert_eq!(start.scroll, 20.0 - REVEAL_MARGIN);
        start.scroll = 900.0;
        start.clamp(300.0);
        assert_eq!(start.scroll, 300.0);
        start.reset();
        assert_eq!((start.scroll, start.expanded, start.index), (0.0, false, false));
    }
}
