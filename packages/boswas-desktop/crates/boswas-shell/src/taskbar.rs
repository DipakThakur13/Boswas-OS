//! The taskbar: Start, Task View and the applications centred as one group;
//! the tray, the status cluster and the clock at the right edge; the
//! widgets button at the left end (beside the tray when the group sits at
//! the left).
//!
//! NEW ERA: the bar floats. Its surface is the whole strip of
//! `taskbar-height` at the bottom of the output, or at its top
//! (`[taskbar] position`, edge.rs): what windows leave free. The bar is a
//! rounded glass slab inside it, [`INSET_X`] from the output's sides and
//! [`INSET_Y`] from the strip's top and bottom, with a soft shadow under
//! it: the wallpaper shows around it. The strip is the same at both edges;
//! only the marks of running applications and open flyouts (at the
//! screen's edge) and the chevron of the hidden icons (it points to where
//! they open) know which edge it is.

use boswas_services::{TrayItem, TrayStatus};
use boswas_ui::tokens::tokens;

use crate::{
    action::Action,
    apps::App,
    control::WindowInfo,
    glyph::Glyph,
    state::{Flyout, State},
    ui::{ramp, Frame, Rect},
};

/// Tray icons shown on the taskbar itself; the rest are behind the chevron.
pub const TRAY_INLINE: usize = 3;
const TRAY_SLOT: f32 = 28.0;
const GAP: f32 = 4.0;
/// The search box's width beside Start (ADR-0077), about Windows' own.
pub const SEARCH_BOX_W: f32 = 200.0;
/// The buttons a search box must leave room for, else it is a button.
const SEARCH_BOX_ROOM: usize = 6;
/// How far the floating bar stays from the output's left and right edges:
/// the margin of the flyouts too, so that their edges line up with the
/// bar's ends.
pub const INSET_X: f32 = 12.0;
/// How far the floating bar stays from the top and the bottom of its strip.
pub const INSET_Y: f32 = 4.0;
/// The room between the bar's ends and the first and last buttons.
const EDGE: f32 = 3.0;

/// The floating bar inside a taskbar surface of `width` x `height`.
pub fn bar_rect(width: f32, height: f32) -> Rect {
    Rect::new(INSET_X, INSET_Y, (width - 2.0 * INSET_X).max(0.0), (height - 2.0 * INSET_Y).max(0.0))
}

/// Where the line that marks a running application or an open flyout
/// goes in its button, for a line `height` thick: at the button's edge
/// that is nearest the screen's edge.
pub fn mark_y(button: Rect, height: f32, edge: crate::edge::Edge) -> f32 {
    if edge.is_top() {
        button.y + 1.0
    } else {
        button.bottom() - height - 1.0
    }
}

/// The corner radius of the floating bar.
pub fn bar_radius(bar: Rect) -> f32 {
    tokens().shell("taskbar-radius").clamp(0.0, bar.h / 2.0)
}

#[derive(Clone, Debug, PartialEq)]
pub enum Act {
    Start,
    /// The search box or button beside Start: Start's search (ADR-0077).
    Search,
    TaskView,
    /// The nth entry of [`tasks`].
    Task(usize),
    TrayOverflow,
    /// A tray item by key.
    Tray(String),
    Layout,
    /// The mark shown while a program may capture the screen: stops it.
    StopCapture,
    /// The mark shown while an AI agent works: turns agents off.
    StopAgents,
    /// Network, volume and battery: opens quick settings.
    Status,
    Clock,
    ShowDesktop,
    /// The widgets button: opens the widgets board.
    Widgets,
    /// The keyboard button: shows and hides the on-screen keyboard.
    Keyboard,
}

#[derive(Clone, Debug, PartialEq)]
pub enum PreviewAct {
    Activate(u64),
    Close(u64),
}

/// How long the button of an application that was started shows the faint
/// mark of one that is starting, at most: until its first window, which
/// shows the real mark, or this long when none comes.
pub const STARTING_MARK: std::time::Duration = std::time::Duration::from_secs(8);

/// One button of the application group: a pinned application, a running
/// one, or both.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Task {
    /// Index into the application list, when the application is known.
    pub app: Option<usize>,
    /// Desktop file id, or the window's app id when no entry matches.
    pub id: String,
    pub name: String,
    pub icon: String,
    /// Windows on the current desktop, in the compositor's order.
    pub windows: Vec<u64>,
    pub active: bool,
    pub attention: bool,
    pub pinned: bool,
}

/// The buttons of the application group: the pinned applications in their
/// order, then other applications with windows on this desktop (`None`: on
/// any desktop), in `order` (see [`task_order`]) and then in the order their
/// first window opened. Giving an application the focus never moves its
/// button: the compositor lists windows in stacking order, which changes with
/// every click, so the list is put in opening order first (window ids grow).
pub fn tasks(apps: &[App], pinned: &[String], windows: &[WindowInfo], workspace: Option<usize>, order: &[String]) -> Vec<Task> {
    let mut out: Vec<Task> = pinned
        .iter()
        .filter_map(|id| apps.iter().position(|a| &a.id == id))
        .map(|index| Task {
            app: Some(index),
            id: apps[index].id.clone(),
            name: apps[index].name.clone(),
            icon: apps[index].icon.clone(),
            windows: Vec::new(),
            active: false,
            attention: false,
            pinned: true,
        })
        .collect();
    let mut shown: Vec<&WindowInfo> = windows.iter().filter(|w| workspace.is_none_or(|current| w.workspace == current) || w.urgent).collect();
    shown.sort_by_key(|w| w.id);
    for window in shown {
        let owner = apps.iter().position(|a| a.owns_window(&window.app_id));
        let slot = out.iter().position(|t| match owner {
            Some(index) => t.app == Some(index),
            None => t.app.is_none() && t.id == window.app_id,
        });
        let slot = slot.unwrap_or_else(|| {
            out.push(match owner {
                Some(index) => Task {
                    app: Some(index),
                    id: apps[index].id.clone(),
                    name: apps[index].name.clone(),
                    icon: apps[index].icon.clone(),
                    windows: Vec::new(),
                    active: false,
                    attention: false,
                    pinned: false,
                },
                None => Task {
                    app: None,
                    id: window.app_id.clone(),
                    name: if window.title.is_empty() { window.app_id.clone() } else { window.title.clone() },
                    icon: window.app_id.clone(),
                    windows: Vec::new(),
                    active: false,
                    attention: false,
                    pinned: false,
                },
            });
            out.len() - 1
        });
        out[slot].windows.push(window.id);
        out[slot].active |= window.active;
        out[slot].attention |= window.urgent && !window.active;
    }
    let first_unpinned = out.iter().position(|t| !t.pinned).unwrap_or(out.len());
    out[first_unpinned..].sort_by_key(|t| order.iter().position(|id| *id == t.id).unwrap_or(usize::MAX));
    out
}

/// The order of the buttons of running applications that are not pinned, to
/// keep from one window list to the next: the ones already there keep their
/// places (wherever their windows are stacked), a new one goes at the end, a
/// closed one leaves. Counted over every desktop, so switching desktops keeps
/// it too.
pub fn task_order(apps: &[App], pinned: &[String], windows: &[WindowInfo], previous: &[String]) -> Vec<String> {
    tasks(apps, pinned, windows, None, previous).into_iter().filter(|t| !t.pinned).map(|t| t.id).collect()
}

/// The window a click on a task goes to: the only window, or the one after
/// the active one. `None` when the task has no window (it is launched).
pub fn click_target(task: &Task, windows: &[WindowInfo]) -> Option<u64> {
    let active = task.windows.iter().position(|id| windows.iter().any(|w| w.id == *id && w.active));
    match (task.windows.len(), active) {
        (0, _) => None,
        (n, Some(position)) if n > 1 => Some(task.windows[(position + 1) % n]),
        _ => task.windows.first().copied(),
    }
}

/// Where everything on a taskbar of a given width goes.
#[derive(Clone, Debug, PartialEq)]
pub struct Layout {
    pub start: Rect,
    /// Search beside Start, when it is shown; a box or a button
    /// (`search_box`).
    pub search: Option<Rect>,
    pub search_box: bool,
    /// `None` when the Task View button is turned off.
    pub task_view: Option<Rect>,
    /// One rectangle per task that fits.
    pub tasks: Vec<Rect>,
    pub overflow: Option<Rect>,
    pub tray: Vec<Rect>,
    /// The keyboard button, when there is one: between the tray's icons
    /// and the layout indicator.
    pub keyboard: Option<Rect>,
    pub layout: Option<Rect>,
    pub status: Rect,
    pub clock: Rect,
    pub show_desktop: Rect,
    /// The widgets button, when there is one.
    pub widgets: Option<Rect>,
}

/// What the widgets button shows (Personalization > Taskbar > Widgets).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum WidgetsButton {
    #[default]
    None,
    /// A plain widgets mark: there is no weather summary.
    Plain,
    /// The weather icon and the temperature.
    Weather,
}

/// Width of the widgets button with the weather: the temperature and the
/// condition where the taskbar is wide enough, else the temperature.
fn widgets_width(kind: WidgetsButton, width: f32, button: f32) -> f32 {
    match kind {
        WidgetsButton::None => 0.0,
        WidgetsButton::Plain => button,
        WidgetsButton::Weather if width >= 900.0 => 136.0,
        WidgetsButton::Weather => 84.0,
    }
}

/// How the application group is arranged (Personalization > Taskbar).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub struct Arrangement {
    /// At the left edge instead of centred.
    pub left: bool,
    pub task_view: bool,
    pub widgets: WidgetsButton,
    pub search: crate::settings::SearchButton,
    /// The button that shows and hides the on-screen keyboard.
    pub keyboard: bool,
}

impl Arrangement {
    pub fn of(st: &State) -> Self {
        Self {
            left: st.desktop.taskbar.left,
            task_view: st.desktop.taskbar.task_view,
            widgets: crate::widgets::button_kind(st),
            search: st.desktop.taskbar.search,
            keyboard: keyboard_button(st),
        }
    }
}

/// Lays the taskbar out. `status_icons` is 2 or 3 (with a battery).
#[allow(clippy::too_many_arguments)]
pub fn layout(
    width: f32,
    task_count: usize,
    tray_inline: usize,
    tray_overflow: bool,
    has_layout: bool,
    status_icons: usize,
    clock_width: f32,
    arrangement: Arrangement,
) -> Layout {
    let t = tokens();
    let height = t.shell("taskbar-height");
    let button = t.shell("taskbar-button");
    let y = (height - button) / 2.0;
    // The right edge, from the outside in. Show desktop is the sliver at the
    // bar's end, and reaches the output's edge: the pointer thrown into the
    // corner finds it.
    let show_desktop = Rect::new(width - INSET_X - 6.0, 0.0, INSET_X + 6.0, height);
    let mut x = show_desktop.x - EDGE;
    let clock = Rect::new(x - clock_width, y, clock_width, button);
    x = clock.x - GAP;
    let status_width = status_icons as f32 * 16.0 + (status_icons as f32 - 1.0) * 8.0 + 20.0;
    let status = Rect::new(x - status_width, y, status_width, button);
    x = status.x - GAP;
    let layout = has_layout.then(|| {
        let rect = Rect::new(x - 40.0, y, 40.0, button);
        x = rect.x - GAP;
        rect
    });
    let keyboard = arrangement.keyboard.then(|| {
        let rect = Rect::new(x - TRAY_SLOT, y, TRAY_SLOT, button);
        x = rect.x;
        rect
    });
    let mut tray = Vec::new();
    for _ in 0..tray_inline {
        tray.push(Rect::new(x - TRAY_SLOT, y, TRAY_SLOT, button));
        x -= TRAY_SLOT;
    }
    tray.reverse();
    let overflow = tray_overflow.then(|| {
        let rect = Rect::new(x - TRAY_SLOT, y, TRAY_SLOT, button);
        x = rect.x;
        rect
    });
    // The widgets button: at the left end, or before the tray when the
    // group is at the left (as Windows moves it).
    let widgets_w = widgets_width(arrangement.widgets, width, button);
    let widgets = (widgets_w > 0.0).then(|| {
        if arrangement.left {
            let rect = Rect::new(x - GAP - widgets_w, y, widgets_w, button);
            x = rect.x;
            rect
        } else {
            Rect::new(INSET_X + EDGE, y, widgets_w, button)
        }
    });
    let left_limit = match widgets {
        Some(rect) if !arrangement.left => rect.right() + 8.0,
        _ => INSET_X + EDGE,
    };
    let right_edge = x - 8.0;
    // The group: Start, search, Task View, then the applications that fit;
    // centred, or at the left edge. Search is a box where it leaves room
    // for some buttons, else a button (as Windows does on small screens).
    let slot = button + GAP;
    let fixed = if arrangement.task_view { 2 } else { 1 };
    let available = (right_edge - left_limit).max(0.0);
    let (search_w, search_box) = match arrangement.search {
        crate::settings::SearchButton::Hidden => (0.0, false),
        crate::settings::SearchButton::Box if available >= SEARCH_BOX_W + GAP + (fixed + SEARCH_BOX_ROOM) as f32 * slot => (SEARCH_BOX_W + GAP, true),
        _ => (slot, false),
    };
    let fit = (((available - search_w) / slot).floor().max(0.0) as usize).saturating_sub(fixed).min(task_count);
    let group = (fit + fixed) as f32 * slot - GAP + search_w;
    let mut gx = if arrangement.left { INSET_X + EDGE } else { ((width - group) / 2.0).min(right_edge - group).max(left_limit).round() };
    let start = Rect::new(gx, y, button, button);
    gx += slot;
    let search = (search_w > 0.0).then(|| {
        let rect = Rect::new(gx, y, search_w - GAP, button);
        gx += search_w;
        rect
    });
    let task_view = arrangement.task_view.then(|| {
        let rect = Rect::new(gx, y, button, button);
        gx += slot;
        rect
    });
    let tasks = (0..fit).map(|i| Rect::new(gx + i as f32 * slot, y, button, button)).collect();
    Layout {
        start,
        search,
        search_box,
        task_view,
        tasks,
        overflow,
        tray,
        keyboard,
        layout,
        status,
        clock,
        show_desktop,
        widgets,
    }
}

/// Whether the taskbar has the keyboard button: when the person asked for
/// it (Personalization > Taskbar), and always while the on-screen keyboard
/// is turned on in Settings, so that a keyboard that was hidden can be
/// brought back without one.
pub fn keyboard_button(st: &State) -> bool {
    st.mode == crate::state::Mode::Desktop && (st.desktop.taskbar.keyboard_button || st.desktop.on_screen_keyboard)
}

/// Tray places taken by the marks before the tray's items: the capture
/// mark while any program may capture the screen, then the agent mark while
/// an AI agent works.
pub fn capture_marks(st: &State) -> usize {
    usize::from(!st.capturing.is_empty()) + usize::from(st.agent.active())
}

/// What the capture mark says when the pointer rests on it.
pub fn capture_tip(programs: &[String]) -> String {
    let who = match programs {
        [] => return String::new(),
        [one] => one.clone(),
        [first, second] => format!("{first} and {second}"),
        [first, rest @ ..] => format!("{first} and {} more", rest.len()),
    };
    format!("{who} can see your screen\nClick to stop")
}

/// The tray items shown on the taskbar and those behind the chevron.
pub fn split_tray(items: &[TrayItem]) -> (Vec<&TrayItem>, Vec<&TrayItem>) {
    let (mut inline, mut hidden) = (Vec::new(), Vec::new());
    for item in items {
        if item.status != TrayStatus::Passive && inline.len() < TRAY_INLINE {
            inline.push(item);
        } else {
            hidden.push(item);
        }
    }
    (inline, hidden)
}

/// Draws a tray item's icon in a 16 px square.
/// A tray icon at `factor` times its 16 pixels around (`cx`, `cy`), growing
/// under the pointer (ADR-0076): a named icon rasterised once at `most`
/// times, a picture the program sent scaled, the initial as a stand-in.
pub fn draw_tray_icon_scaled(f: &mut Frame, item: &TrayItem, cx: f32, cy: f32, factor: f32, most: f32, moving: bool) {
    if factor <= 1.0 + 1e-4 {
        draw_tray_icon(f, item, cx - 8.0, cy - 8.0);
        return;
    }
    if !item.icon_name.is_empty() && f.scaled_icon(&[&item.icon_name], cx, cy, 16.0, factor, most, moving) {
        return;
    }
    let side = 16.0 * factor;
    let (x, y) = (cx - side / 2.0, cy - side / 2.0);
    if let Some(pixmap) = &item.icon_pixmap {
        if let Some(converted) = pixmap_from_rgba(pixmap.width, pixmap.height, &pixmap.rgba) {
            f.canvas.draw_pixmap(&converted, x, y, side, side, 1.0);
            return;
        }
    }
    let theme = f.theme();
    f.canvas.fill_rounded_rect(x + factor, y + factor, side - 2.0 * factor, side - 2.0 * factor, 4.0 * factor, theme.surface_hover);
    let initial: String = item.title.chars().next().map(|c| c.to_uppercase().collect()).unwrap_or_default();
    f.text_centered(&initial, Rect::new(x, y, side, side), &ramp("caption", theme.text));
}

pub fn draw_tray_icon(f: &mut Frame, item: &TrayItem, x: f32, y: f32) {
    if !item.icon_name.is_empty() && f.icon(&item.icon_name, x, y, 16.0) {
        return;
    }
    if let Some(pixmap) = &item.icon_pixmap {
        if let Some(converted) = pixmap_from_rgba(pixmap.width, pixmap.height, &pixmap.rgba) {
            f.canvas.draw_pixmap(&converted, x, y, 16.0, 16.0, 1.0);
            return;
        }
    }
    let theme = f.theme();
    f.canvas.fill_rounded_rect(x + 1.0, y + 1.0, 14.0, 14.0, 4.0, theme.surface_hover);
    let initial: String = item.title.chars().next().map(|c| c.to_uppercase().collect()).unwrap_or_default();
    f.text_centered(&initial, Rect::new(x, y, 16.0, 16.0), &ramp("caption", theme.text));
}

/// A premultiplied pixmap from straight RGBA bytes another program sent.
pub fn pixmap_from_rgba(width: u32, height: u32, rgba: &[u8]) -> Option<tiny_skia::Pixmap> {
    if width == 0 || height == 0 || width > 512 || height > 512 || rgba.len() != (width * height * 4) as usize {
        return None;
    }
    let mut pixmap = tiny_skia::Pixmap::new(width, height)?;
    for (dst, src) in pixmap.data_mut().chunks_exact_mut(4).zip(rgba.chunks_exact(4)) {
        let a = u32::from(src[3]);
        dst[0] = ((u32::from(src[0]) * a + 127) / 255) as u8;
        dst[1] = ((u32::from(src[1]) * a + 127) / 255) as u8;
        dst[2] = ((u32::from(src[2]) * a + 127) / 255) as u8;
        dst[3] = src[3];
    }
    Some(pixmap)
}

/// The clock's two lines, at the text size as far as the taskbar allows.
fn clock_style(color: boswas_ui::Rgba) -> boswas_ui::text::TextStyle {
    let room = (tokens().shell("taskbar-button") - 4.0) / 2.0;
    crate::ui::ramp_within("caption", color, room)
}

/// Width of the clock button for the given time and date strings.
pub fn clock_width(f: &mut Frame, st: &State) -> f32 {
    let style = clock_style(f.theme().text);
    let widest = f.res.text.measure(&st.status.time, &style).0.max(f.res.text.measure(&st.status.date, &style).0);
    let bell = if st.notes.dnd || st.notes.unread > 0 { 22.0 } else { 0.0 };
    (widest + 20.0 + bell).round()
}

pub fn draw(f: &mut Frame, st: &State) {
    let theme = f.theme();
    let t = tokens();
    let (w, h) = (f.canvas.width(), f.canvas.height());
    // Controls on the bar are icons (round focus rings, no squares).
    let radius = t.radius_pill;
    // The floating bar: a soft shadow on the wallpaper, the glass, its
    // glow and hairline (the plain outline with glass off).
    let bar = bar_rect(w, h);
    let round = bar_radius(bar);
    let e = t.elevation("tooltip");
    f.canvas.shadow(bar.x, bar.y, bar.w, bar.h, round, e.blur.min(INSET_Y + 2.0), e.y.min(INSET_Y / 2.0), e.alpha);
    f.material(bar, [round; 4], "chrome");
    f.glass_edges(bar, round, "chrome");
    f.area(Rect::new(0.0, 0.0, w, h), Action::None);

    let list = st.tasks();
    let (inline, hidden) = split_tray(&st.sys.tray);
    let status_icons = if st.sys.power.battery.is_some() { 3 } else { 2 };
    let clock_w = clock_width(f, st);
    // While a program may capture the screen, its mark takes the tray's
    // first place.
    let marks = capture_marks(st);
    let lay = layout(w, list.len(), inline.len() + marks, !hidden.is_empty(), st.keyboard_layout().is_some(), status_icons, clock_w, Arrangement::of(st));

    // Start.
    let touch = f.hit(lay.start, Action::Taskbar(Act::Start));
    f.tip("Start");
    f.expanded(st.flyout == Some(Flyout::Start));
    // The taskbar's buttons are icons: no square under the pointer, the icon
    // grows; an open flyout is the accent line under its button (ADR-0076).
    f.icon_look(lay.start, radius, touch);
    let edge = st.desktop.taskbar.edge;
    if st.flyout == Some(Flyout::Start) {
        f.open_mark(lay.start, edge);
    }
    // The Boswas OS mark in its bolder cut (47 pixels and less): the twin
    // arcs, Platinum Lilac and Pastel Indigo on dark glass, Pastel Indigo
    // and a deeper lilac on light glass.
    let size = if touch.pressed { 22.0 } else { 26.0 };
    let (cx, cy) = lay.start.center();
    let logo = Rect::new(cx - size / 2.0, cy - size / 2.0, size, size);
    let (factor, most, moving) = f.growth(crate::magnify::Key("taskbar-start", 0), logo, lay.start, touch.focused, crate::magnify::Axis::Row);
    f.brand_mark(crate::brand::Mark::Flat, cx, cy, size, factor, most, moving);

    // Search (ADR-0077): a box, as Windows has, or a button. It opens Start's
    // search; nothing typed leaves the computer unless the web search is
    // chosen there.
    if let Some(rect) = lay.search {
        let touch = f.hit(rect, Action::Taskbar(Act::Search));
        f.tip("Search (Super+S)");
        let key = crate::magnify::Key("taskbar-search", 0);
        if lay.search_box {
            // A text box: its rounded outline is what it is, and the
            // magnifier grows under the pointer.
            let field = Rect::new(rect.x, rect.y + 4.0, rect.w, rect.h - 8.0);
            let round = field.h / 2.0;
            let fill = f.res.fill(if touch.hovered { "control-hover" } else { "control" });
            let stroke = f.res.stroke("control");
            f.canvas.fill_rounded_rect(field.x, field.y, field.w, field.h, round, fill);
            f.canvas.stroke_rounded_rect(field.x, field.y, field.w, field.h, round, 1.0, stroke);
            if touch.focused {
                f.focus_ring(field, round);
            }
            let icon = Rect::new(field.x + 12.0, field.center().1 - 8.0, 16.0, 16.0);
            f.grow_icon(key, &["system-search-symbolic"], icon, field, touch.focused, crate::magnify::Axis::Alone);
            f.text_left("Search", Rect::new(field.x + 38.0, field.y, field.w - 46.0, field.h), &ramp("body", theme.text_secondary));
        } else {
            f.icon_look(rect, radius, touch);
            let (cx, cy) = rect.center();
            let side = if touch.pressed { 16.0 } else { 18.0 };
            let icon = Rect::new(cx - side / 2.0, cy - side / 2.0, side, side);
            f.grow_icon(key, &["system-search-symbolic"], icon, rect, touch.focused, crate::magnify::Axis::Row);
        }
    }

    if let Some(rect) = lay.widgets {
        crate::widgets::draw_button(f, st, rect);
    }

    // Task View.
    if let Some(rect) = lay.task_view {
        let touch = f.hit(rect, Action::Taskbar(Act::TaskView));
        f.tip("Task View");
        f.icon_look(rect, radius, touch);
        let (cx, cy) = rect.center();
        let side = if touch.pressed { 18.0 } else { 20.0 };
        let (factor, _, _) = f.growth(crate::magnify::Key("taskbar-taskview", 0), Rect::new(cx - side / 2.0, cy - side / 2.0, side, side), rect, touch.focused, crate::magnify::Axis::Row);
        let side = side * factor;
        f.glyph(Glyph::TaskView, Rect::new(cx - side / 2.0, cy - side / 2.0, side, side), theme.text);
    }

    // Applications.
    let icon_size = t.shell("taskbar-icon");
    let (idle_w, idle_h) = t.shell_size("taskbar-indicator");
    let (active_w, _) = t.shell_size("taskbar-indicator-active");
    for (index, (task, rect)) in list.iter().zip(&lay.tasks).enumerate() {
        let touch = f.hit(*rect, Action::Taskbar(Act::Task(index)));
        f.tip(&task.name);
        // No square for the active application or under the pointer
        // (ADR-0076): the active one has the long accent line under it, one
        // asking for attention the long line in the warning colour, and the
        // icon under the pointer grows.
        f.icon_look(*rect, radius, touch);
        let size = if touch.pressed { icon_size - 4.0 } else { icon_size };
        let (cx, cy) = rect.center();
        let generic = if task.app.is_some() { "application-x-executable" } else { "" };
        // The icon keeps a pixel clear of its mark, which is at the
        // screen's edge of the button.
        let away = if edge.is_top() { 1.0 } else { -1.0 };
        let square = Rect::new(cx - size / 2.0, cy - size / 2.0 + away, size, size);
        f.grow_icon(crate::magnify::Key("taskbar-task", index), &[&task.icon, generic], square, *rect, touch.focused, crate::magnify::Axis::Row);
        let mark = mark_y(*rect, idle_h, edge);
        if task.attention {
            f.canvas.fill_rounded_rect(cx - active_w / 2.0, mark, active_w, idle_h, idle_h / 2.0, theme.warning);
        } else if !task.windows.is_empty() {
            let (pw, color) = if task.active { (active_w, theme.accent_text) } else { (idle_w, theme.text_muted) };
            f.canvas.fill_rounded_rect(cx - pw / 2.0, mark, pw, idle_h, idle_h / 2.0, color);
        } else if st.starting.iter().any(|(id, _)| *id == task.id) {
            // Started a moment ago, no window yet: the mark of a running
            // application, faint, from the click on (ADR-0106).
            f.canvas.fill_rounded_rect(cx - idle_w / 2.0, mark, idle_w, idle_h, idle_h / 2.0, theme.text_muted.alpha(0.5));
        }
        let count = if st.desktop.taskbar.badges { badge_count(st, task) } else { 0 };
        if count > 0 {
            // The number of the application's notifications in the centre.
            let label = if count > 9 { "9+".to_owned() } else { count.to_string() };
            let style = ramp("caption", theme.on_accent).weight(600);
            let bw = (f.res.text.measure(&label, &style).0 + 8.0).max(16.0);
            let badge = Rect::new((rect.right() - bw - 1.0).min(cx + icon_size / 2.0 + 4.0 - bw / 2.0), rect.y + 1.0, bw, 16.0);
            f.canvas.fill_rounded_rect(badge.x - 1.0, badge.y - 1.0, badge.w + 2.0, badge.h + 2.0, 9.0, theme.background);
            f.canvas.fill_rounded_rect(badge.x, badge.y, badge.w, badge.h, 8.0, theme.accent);
            f.text_centered(&label, badge, &style);
        }
    }

    // Tray.
    if let Some(rect) = lay.overflow {
        let touch = f.hit(rect, Action::Taskbar(Act::TrayOverflow));
        f.tip("Show hidden icons");
        f.expanded(st.flyout == Some(Flyout::TrayOverflow));
        f.icon_look(rect, radius, touch);
        if st.flyout == Some(Flyout::TrayOverflow) {
            f.open_mark(rect, edge);
        }
        let (cx, cy) = rect.center();
        let (factor, _, _) = f.growth(crate::magnify::Key("taskbar-overflow", 0), Rect::new(cx - 6.0, cy - 6.0, 12.0, 12.0), rect, touch.focused, crate::magnify::Axis::Row);
        let side = 12.0 * factor;
        // It points to where the hidden icons open.
        let chevron = if edge.opens_upwards() { Glyph::ChevronUp } else { Glyph::ChevronDown };
        f.glyph(chevron, Rect::new(cx - side / 2.0, cy - side / 2.0, side, side), theme.text);
    }
    let capture_mark = usize::from(!st.capturing.is_empty());
    if let Some(rect) = lay.tray.get(capture_mark).filter(|_| st.agent.active()) {
        let touch = f.hit(*rect, Action::Taskbar(Act::StopAgents));
        f.tip(&st.agent.tip());
        f.icon_look(*rect, radius, touch);
        let (cx, cy) = rect.center();
        let (factor, _, _) = f.growth(crate::magnify::Key("taskbar-agent", 0), Rect::new(cx - 7.0, cy - 7.0, 14.0, 14.0), *rect, touch.focused, crate::magnify::Axis::Row);
        // A ring in the accent colour, filled while a call runs.
        f.canvas.fill_circle(cx, cy, 7.0 * factor, theme.accent_text);
        if st.agent.working.is_none() {
            f.canvas.fill_circle(cx, cy, 4.5 * factor, theme.background);
        }
    }
    if let Some(rect) = lay.tray.first().filter(|_| capture_mark > 0) {
        let touch = f.hit(*rect, Action::Taskbar(Act::StopCapture));
        f.tip(&capture_tip(&st.capturing));
        f.icon_look(*rect, radius, touch);
        let (cx, cy) = rect.center();
        let (factor, _, _) = f.growth(crate::magnify::Key("taskbar-capture", 0), Rect::new(cx - 7.0, cy - 7.0, 14.0, 14.0), *rect, touch.focused, crate::magnify::Axis::Row);
        f.canvas.fill_circle(cx, cy, 7.0 * factor, theme.danger.alpha(0.28));
        f.canvas.fill_circle(cx, cy, 4.0 * factor, theme.danger);
    }
    for (slot, (item, rect)) in inline.iter().zip(lay.tray.iter().skip(marks)).enumerate() {
        let touch = f.hit(*rect, Action::Taskbar(Act::Tray(item.key.clone())));
        f.tip(if item.tooltip.is_empty() { &item.title } else { &item.tooltip });
        f.icon_look(*rect, radius, touch);
        let (cx, cy) = rect.center();
        let (factor, most, moving) = f.growth(crate::magnify::Key("taskbar-tray", slot), Rect::new(cx - 8.0, cy - 8.0, 16.0, 16.0), *rect, touch.focused, crate::magnify::Axis::Row);
        draw_tray_icon_scaled(f, item, cx, cy, factor, most, moving);
        if item.status == TrayStatus::NeedsAttention {
            f.canvas.fill_circle(rect.right() - 7.0, rect.y + 11.0, 3.0, theme.warning);
        }
    }

    // The on-screen keyboard's button.
    if let Some(rect) = lay.keyboard {
        let touch = f.hit(rect, Action::Taskbar(Act::Keyboard));
        f.name("On-screen keyboard");
        f.tip(if st.osk.shown { "Hide the on-screen keyboard" } else { "Show the on-screen keyboard" });
        f.kind(crate::a11y::Kind::Toggle);
        f.checked(st.osk.shown);
        f.icon_look(rect, radius, touch);
        let (cx, cy) = rect.center();
        let (factor, _, _) = f.growth(crate::magnify::Key("taskbar-keyboard", 0), Rect::new(cx - 8.0, cy - 8.0, 16.0, 16.0), rect, touch.focused, crate::magnify::Axis::Row);
        let side = 16.0 * factor;
        if !f.icon_tinted("input-keyboard-symbolic", cx - side / 2.0, cy - side / 2.0, side, theme.text) {
            f.glyph(Glyph::KeyboardHide, Rect::new(cx - side / 2.0, cy - side / 2.0, side, side), theme.text);
        }
        if st.osk.shown {
            f.open_mark(rect, edge);
        }
    }

    // Keyboard layout.
    if let (Some(rect), Some(name)) = (lay.layout, st.keyboard_layout()) {
        let touch = f.hit(rect, Action::Taskbar(Act::Layout));
        f.tip("Keyboard layout: click to switch");
        f.state_layer(rect.inset(4.0), radius, touch, false);
        let label: String = name.chars().take(3).collect::<String>().to_uppercase();
        f.text_centered(&label, rect, &ramp("caption", theme.text));
    }

    // Network, volume, battery.
    let touch = f.hit(lay.status, Action::Taskbar(Act::Status));
    f.name("Quick settings");
    f.expanded(st.flyout == Some(Flyout::Quick));
    let mut tip = format!("{}\n{}", st.sys.network_text(), st.sys.volume_text());
    if let Some(battery) = st.sys.battery_text() {
        tip.push('\n');
        tip.push_str(&battery);
    }
    f.tip(&tip);
    f.icon_look(lay.status, radius, touch);
    if st.flyout == Some(Flyout::Quick) {
        f.open_mark(lay.status, edge);
    }
    // One button: its icons grow together, each within its 24 pixels.
    let cy = lay.status.y + lay.status.h / 2.0;
    let mut x = lay.status.x + 10.0;
    let first = Rect::new(x, cy - 8.0, 16.0, 16.0);
    let most = (22.0f32 / 16.0).min(crate::magnify::room(first, lay.status));
    let factor = f.magnify(crate::magnify::Key("taskbar-status", 0), lay.status, touch.focused, most, crate::magnify::Axis::Alone);
    let moving = f.res.magnifying.last() == Some(&lay.status);
    for icon in [Some(st.sys.network_icon()), Some(st.sys.volume_icon()), st.sys.battery_icon()].into_iter().flatten() {
        f.scaled_icon(&[icon], x + 8.0, cy, 16.0, factor, most, moving);
        x += 24.0;
    }

    // Clock, with the notification mark.
    let touch = f.hit(lay.clock, Action::Taskbar(Act::Clock));
    f.expanded(st.flyout == Some(Flyout::Notifications));
    f.tip(&chrono::Local::now().format("%A, %-d %B %Y").to_string());
    f.state_layer(lay.clock.inset(2.0), radius, touch, st.flyout == Some(Flyout::Notifications));
    let caption = clock_style(theme.text);
    let line = caption.line_height();
    let mark = if st.notes.dnd || st.notes.unread > 0 { 22.0 } else { 0.0 };
    let text = Rect::new(lay.clock.x + 8.0, lay.clock.y, lay.clock.w - 16.0 - mark, lay.clock.h);
    let top = lay.clock.y + (lay.clock.h - 2.0 * line) / 2.0;
    f.text_right(&st.status.time, Rect::new(text.x, top, text.w, line), &caption);
    f.text_right(&st.status.date, Rect::new(text.x, top + line, text.w, line), &caption);
    if st.notes.dnd {
        f.icon("notification-disabled-symbolic", lay.clock.right() - 24.0, lay.clock.y + (lay.clock.h - 16.0) / 2.0, 16.0);
    } else if st.notes.unread > 0 {
        let (cx, cy) = (lay.clock.right() - 16.0, lay.clock.y + lay.clock.h / 2.0);
        f.canvas.fill_circle(cx, cy, 8.0, theme.accent);
        let count = if st.notes.unread > 9 { "9+".to_owned() } else { st.notes.unread.to_string() };
        f.text_centered(&count, Rect::new(cx - 8.0, cy - 8.0, 16.0, 16.0), &ramp("caption", theme.on_accent).weight(600));
    }

    // Show desktop: a hairline at the bar's end, a pill of light under the
    // pointer.
    let touch = f.area(lay.show_desktop, Action::Taskbar(Act::ShowDesktop));
    f.tip("Show desktop");
    let line_color = if touch.hovered { theme.accent_text } else { f.res.stroke("divider") };
    let line_w = if touch.hovered { 3.0 } else { 1.0 };
    f.canvas.fill_rounded_rect(lay.show_desktop.x, 14.0, line_w, h - 28.0, line_w / 2.0, line_color);
}

/// How many notifications of a task's application the notification centre
/// holds: those whose desktop entry is the application's, or whose sender
/// calls itself by the application's name.
pub fn badge_count(st: &State, task: &Task) -> usize {
    st.notes
        .history
        .iter()
        .filter(|note| note.desktop_entry.as_deref().is_some_and(|entry| entry == task.id || entry.strip_suffix(".desktop") == Some(task.id.as_str())) || note.app_name == task.name)
        .count()
}

/// The flyout of tray items that are not on the taskbar: a grid of icons.
pub fn overflow_size(st: &State) -> (f32, f32) {
    let count = split_tray(&st.sys.tray).1.len().max(1);
    let columns = count.min(5);
    let rows = count.div_ceil(5);
    (columns as f32 * 40.0 + 8.0, rows as f32 * 40.0 + 8.0)
}

pub fn draw_overflow(f: &mut Frame, st: &State, panel: Rect) {
    f.panel(panel, "flyout");
    f.area(panel, Action::None);
    let radius = tokens().radius_control;
    let (_, hidden) = split_tray(&st.sys.tray);
    for (index, item) in hidden.iter().enumerate() {
        let rect = Rect::new(panel.x + 4.0 + (index % 5) as f32 * 40.0, panel.y + 4.0 + (index / 5) as f32 * 40.0, 40.0, 40.0);
        let touch = f.hit(rect, Action::Taskbar(Act::Tray(item.key.clone())));
        f.tip(if item.tooltip.is_empty() { &item.title } else { &item.tooltip });
        f.icon_look(rect.inset(2.0), radius, touch);
        let (cx, cy) = rect.center();
        let (factor, most, moving) =
            f.growth(crate::magnify::Key("tray-hidden", index), Rect::new(cx - 8.0, cy - 8.0, 16.0, 16.0), rect.inset(2.0), touch.focused, crate::magnify::Axis::Row);
        draw_tray_icon_scaled(f, item, cx, cy, factor, most, moving);
    }
}

/// The window previews of one task, shown beside its button: above a
/// taskbar at the bottom, under one at the top.
#[derive(Clone, Debug, PartialEq)]
pub struct Preview {
    /// Index of the task in [`tasks`].
    pub task: usize,
    pub windows: Vec<u64>,
    /// Centre of the task's button on the output.
    pub x: f32,
    /// The pointer left both the button and the preview at this time.
    pub left_at: Option<std::time::Instant>,
}

const CARD_W: f32 = 208.0;
const CARD_H: f32 = 156.0;

impl Preview {
    /// Size of the preview's panel.
    pub fn size(&self) -> (f32, f32) {
        let count = self.windows.len().clamp(1, 6) as f32;
        (count * CARD_W + 8.0, CARD_H + 8.0)
    }
}

pub fn draw_preview(f: &mut Frame, st: &State, preview: &Preview, panel: Rect) {
    let theme = f.theme();
    let radius = tokens().radius_control;
    f.panel(panel, "flyout");
    f.area(panel, Action::None);
    for (index, id) in preview.windows.iter().take(6).enumerate() {
        let Some(window) = st.windows.iter().find(|w| w.id == *id) else {
            continue;
        };
        let card = Rect::new(panel.x + 4.0 + index as f32 * CARD_W, panel.y + 4.0, CARD_W, CARD_H);
        let touch_card = f.hit(card.inset(2.0), Action::Preview(PreviewAct::Activate(*id)));
        f.state_layer(card.inset(2.0), radius, touch_card, window.active);
        let app = st.apps.iter().find(|a| a.owns_window(&window.app_id));
        let icon = app.map_or(window.app_id.as_str(), |a| a.icon.as_str());
        f.icon_or_placeholder(&[icon], card.x + 12.0, card.y + 10.0, 16.0);
        let title = if window.title.is_empty() { app.map_or("Window", |a| a.name.as_str()) } else { window.title.as_str() };
        f.text_left(title, Rect::new(card.x + 36.0, card.y + 6.0, CARD_W - 36.0 - 36.0, 24.0), &ramp("caption", theme.text));
        let close = Rect::new(card.right() - 32.0, card.y + 6.0, 24.0, 24.0);
        if touch_card.hovered {
            let touch = f.hit(close, Action::Preview(PreviewAct::Close(*id)));
            f.tip("Close");
            if touch.hovered {
                let danger = tokens().shell_color("caption-close-hover");
                f.canvas.fill_rounded_rect(close.x, close.y, close.w, close.h, radius, danger);
            }
            f.glyph(Glyph::Close, close.inset(6.0), theme.text);
        }
        let area = Rect::new(card.x + 10.0, card.y + 36.0, CARD_W - 20.0, CARD_H - 46.0);
        match st.thumbnails.get(id) {
            Some(thumbnail) => {
                // Fit inside the area, aspect kept.
                let (tw, th) = (thumbnail.width() as f32, thumbnail.height() as f32);
                let scale = (area.w / tw).min(area.h / th);
                let (dw, dh) = (tw * scale, th * scale);
                f.pixmap(thumbnail, Rect::new(area.x + (area.w - dw) / 2.0, area.y + (area.h - dh) / 2.0, dw, dh));
            }
            None => {
                let fill = f.res.fill("control");
                f.canvas.fill_rounded_rect(area.x, area.y, area.w, area.h, radius, fill);
                let (cx, cy) = area.center();
                f.icon_or_placeholder(&[icon], cx - 24.0, cy - 24.0, 48.0);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_keyboard_button_is_beside_the_notification_area_for_who_uses_the_keyboard() {
        let mut st = State::for_tests();
        // Not there unless asked for.
        assert!(!keyboard_button(&st));
        let (canvas_w, canvas_h) = (1280.0, 48.0);
        let hits_of = |st: &State| crate::ui::testing::render(canvas_w, canvas_h, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, st)).1;
        let button = |hits: &[crate::ui::Hit]| hits.iter().find(|hit| hit.action == Action::Taskbar(Act::Keyboard)).map(|hit| hit.rect);
        assert_eq!(button(&hits_of(&st)), None);
        // Asked for on the taskbar's page; or the on-screen keyboard is
        // turned on, and must be brought back after it was hidden.
        st.desktop.taskbar.keyboard_button = true;
        assert!(keyboard_button(&st));
        let hits = hits_of(&st);
        let rect = button(&hits).expect("the keyboard button");
        st.desktop.taskbar.keyboard_button = false;
        st.desktop.on_screen_keyboard = true;
        assert_eq!(button(&hits_of(&st)), Some(rect), "the same place for the same button");
        // It lies on the bar, right of the applications and left of the
        // status icons, on nothing else.
        assert!(crate::ui::testing::hits_are_inside(&hits, canvas_w, canvas_h));
        let status = hits.iter().find(|hit| hit.action == Action::Taskbar(Act::Status)).unwrap().rect;
        assert!(rect.right() <= status.x && rect.x > canvas_w / 2.0, "{rect:?} and the status icons at {status:?}");
        for hit in hits.iter().filter(|hit| !matches!(hit.action, Action::None | Action::Taskbar(Act::Keyboard))) {
            let apart = hit.rect.right() <= rect.x || rect.right() <= hit.rect.x;
            assert!(apart, "{:?} lies on the keyboard button", hit.action);
        }
        // With the tray's icons, the layout indicator and little room, it
        // still has a place of its own; the applications give way.
        for width in [1024.0, 1366.0, 3840.0] {
            for left in [false, true] {
                let arrangement = Arrangement { left, task_view: true, widgets: WidgetsButton::Weather, search: crate::settings::SearchButton::Box, keyboard: true };
                let lay = layout(width, 12, 4, true, true, 3, 96.0, arrangement);
                let keyboard = lay.keyboard.expect("the button");
                let layout_indicator = lay.layout.unwrap();
                assert!(keyboard.right() <= layout_indicator.x, "left of the layout indicator at {width}");
                assert!(lay.tray.iter().all(|tray| tray.right() <= keyboard.x), "right of the tray's icons at {width}");
                assert!(lay.tasks.iter().all(|task| task.right() <= keyboard.x), "the applications end before it at {width}");
                let without = layout(width, 12, 4, true, true, 3, 96.0, Arrangement { keyboard: false, ..arrangement });
                assert_eq!(without.keyboard, None);
                assert_eq!((without.clock, without.status, without.layout), (lay.clock, lay.status, lay.layout), "nothing right of it moves");
            }
        }
        // Not on the lock screen or the login screen, whatever is set.
        st.mode = crate::state::Mode::Lock;
        assert!(!keyboard_button(&st));
    }

    /// A hover on the glass taskbar draws its button again, not the glass:
    /// the filled backdrop is kept and the glow is shaded only near it.
    #[test]
    fn a_hover_on_the_glass_taskbar_keeps_its_glass() {
        let st = State::for_tests();
        let theme = boswas_ui::Theme::of(boswas_ui::Scheme::Dark);
        let mut res = crate::ui::Resources::new(theme);
        let mut wallpaper = tiny_skia::Pixmap::new(320, 180).unwrap();
        wallpaper.fill(tiny_skia::Color::from_rgba8(90, 60, 150, 255));
        res.backdrop = boswas_ui::material::Backdrop::new(&wallpaper, 2560.0, 1440.0);
        let (w, h, scale) = (2560.0, 48.0, 2.0);
        let mut canvas = boswas_ui::Canvas::new(w, h, scale).unwrap();
        let draw = |res: &mut crate::ui::Resources, canvas: &mut boswas_ui::Canvas, pointer: Option<(f32, f32)>| {
            let mut hits = Vec::new();
            draw(&mut Frame { canvas, res, pointer, pressed: false, hits: &mut hits, focus: None, origin: (0.0, 1392.0) }, &st);
        };
        draw(&mut res, &mut canvas, None);
        let filled = res.backdrop.as_ref().unwrap().renders();
        assert!(filled >= 1, "the glass is filled once");
        let started = std::time::Instant::now();
        for i in 0..20 {
            let x = 1240.0 + (i % 4) as f32 * 44.0;
            canvas.begin_clip(&[((x * scale) as u32, 0, (44.0 * scale) as u32, (48.0 * scale) as u32)]);
            draw(&mut res, &mut canvas, Some((x + 20.0, 24.0)));
            canvas.end_clip();
        }
        let each = started.elapsed() / 20;
        assert_eq!(res.backdrop.as_ref().unwrap().renders(), filled, "a hover fills nothing again");
        eprintln!("a hover on the taskbar at 200 %: {each:?}");
        assert!(each < std::time::Duration::from_millis(60), "{each:?}");
    }

    /// No square behind the active application or under the pointer
    /// (ADR-0076): a button's corner shows the taskbar as it is beside the
    /// buttons, and the icon under the pointer is larger.
    #[test]
    fn taskbar_buttons_have_no_square_and_their_icons_grow() {
        crate::magnify::set_enabled(true);
        let mut st = State::for_tests();
        st.apps = vec![app("firefox-esr", "Firefox"), app("org.kde.konsole", "Terminal")];
        st.windows = vec![window(1, "firefox-esr", true, st.workspace), window(2, "org.kde.konsole", false, st.workspace)];
        let (w, h) = (1280.0, 48.0);
        let render = |pointer: Option<(f32, f32)>| {
            let mut res = crate::ui::Resources::new(boswas_ui::Theme::of(boswas_ui::Scheme::Dark));
            res.reduced_motion = true; // the size at once
            crate::ui::testing::render_with(res, w, h, 1.0, pointer, None, |f| draw(f, &st))
        };
        let (plain, hits) = render(None);
        let tasks: Vec<Rect> = hits
            .iter()
            .filter(|hit| matches!(hit.action, Action::Taskbar(Act::Task(_))))
            .map(|hit| hit.rect)
            .collect();
        assert!(tasks.len() >= 2, "{tasks:?}");
        // The floating bar beside the buttons: just left of Start, where
        // nothing is drawn on the glass.
        let start = hits.iter().find(|hit| hit.action == Action::Taskbar(Act::Start)).unwrap().rect;
        let bare = start.x - 10.0;
        assert!(bare > bar_rect(w, h).x + bar_radius(bar_rect(w, h)), "inside the bar, away from its rounded end");
        let pixel = |canvas: &boswas_ui::Canvas, x: f32, y: f32| {
            let px = canvas.pixmap().pixel(x as u32, y as u32).unwrap();
            [px.red(), px.green(), px.blue(), px.alpha()]
        };
        // Three corners (the top right one may hold a notification count),
        // and the bar beside the buttons at the same heights (it is shaded
        // from top to bottom).
        let points = |rect: Rect| [(rect.x + 3.0, rect.y + 4.0), (rect.x + 3.0, rect.bottom() - 4.0), (rect.right() - 4.0, rect.bottom() - 4.0)];
        let corners = |canvas: &boswas_ui::Canvas, rect: Rect| points(rect).map(|(x, y)| pixel(canvas, x, y));
        let beside = |rect: Rect| points(rect).map(|(_, y)| pixel(&plain, bare, y));
        for rect in &tasks {
            assert_eq!(corners(&plain, *rect), beside(*rect), "no square behind {rect:?} (one is the active application)");
        }
        for rect in &tasks {
            let (cx, cy) = rect.center();
            let (hovered, _) = render(Some((cx, cy)));
            assert_eq!(corners(&hovered, *rect), beside(*rect), "no square under the pointer on {rect:?}");
            // The icon is larger: more of the button differs from the bar
            // around its centre.
            let changed = |canvas: &boswas_ui::Canvas| {
                let mut n = 0;
                for y in (rect.y as u32 + 2)..(rect.bottom() as u32 - 6) {
                    for x in (rect.x as u32 + 2)..(rect.right() as u32 - 2) {
                        if pixel(canvas, x as f32, y as f32) != pixel(&plain, bare, y as f32) {
                            n += 1;
                        }
                    }
                }
                n
            };
            assert!(changed(&hovered) > changed(&plain), "the icon grows under the pointer on {rect:?}");
        }
        crate::magnify::set_enabled(false);
    }

    /// At the top edge (`[taskbar] position = "top"`) the taskbar has the
    /// same buttons at the same places; the marks of running applications
    /// and of an open flyout are at the screen's edge of their buttons, and
    /// the chevron of the hidden icons points down, where they open.
    #[test]
    fn at_the_top_the_marks_are_at_the_screens_edge_and_the_chevron_points_down() {
        use crate::edge::Edge;
        let mut st = State::for_tests();
        st.apps = vec![app("firefox-esr", "Firefox"), app("org.kde.konsole", "Terminal")];
        st.windows = vec![window(1, "firefox-esr", true, st.workspace), window(2, "org.kde.konsole", false, st.workspace)];
        st.flyout = Some(Flyout::Start);
        // Enough tray items for some to be hidden behind the chevron.
        let first = st.sys.tray.first().cloned().expect("the simulated services have tray items");
        for n in 0..4 {
            st.sys.tray.push(TrayItem { key: format!("more{n}"), id: format!("more{n}"), status: TrayStatus::Active, ..first.clone() });
        }
        let (w, h) = (1280.0, 48.0);
        let render = |st: &State| crate::ui::testing::render(w, h, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, st));
        let (bottom, hits_bottom) = render(&st);
        st.desktop.taskbar.edge = Edge::Top;
        let (top, hits_top) = render(&st);
        assert_eq!(hits_bottom, hits_top, "the same controls at the same places in the strip");
        assert!(testing_inside(&hits_top, w, h));
        let pixel = |canvas: &boswas_ui::Canvas, x: f32, y: f32| {
            let px = canvas.pixmap().pixel(x as u32, y as u32).unwrap();
            [px.red(), px.green(), px.blue(), px.alpha()]
        };
        let rect_of = |wanted: Act| hits_top.iter().find(|hit| hit.action == Action::Taskbar(wanted.clone())).map(|hit| hit.rect).unwrap_or_else(|| panic!("{wanted:?} is on the taskbar"));
        let (_, mark_h) = tokens().shell_size("taskbar-indicator");
        // The active application, the other running one, and Start (open).
        for act in [Act::Task(0), Act::Task(1), Act::Start] {
            let rect = rect_of(act.clone());
            let cx = rect.center().0;
            let low = mark_y(rect, mark_h, Edge::Bottom) + mark_h / 2.0;
            let high = mark_y(rect, mark_h, Edge::Top) + mark_h / 2.0;
            assert!(high < rect.y + 5.0 && low > rect.bottom() - 5.0, "{act:?}: {high} and {low} in {rect:?}");
            assert_eq!(pixel(&top, cx, high), pixel(&bottom, cx, low), "{act:?}: the same mark, at the other edge of the button");
            assert_ne!(pixel(&top, cx, high), pixel(&bottom, cx, high), "{act:?}: no mark at the top with the taskbar at the bottom");
            assert_ne!(pixel(&top, cx, low), pixel(&bottom, cx, low), "{act:?}: no mark at the bottom with the taskbar at the top");
        }
        // The chevron: the same strokes, upside down.
        let chevron = rect_of(Act::TrayOverflow);
        let (cx, cy) = chevron.center();
        // Whole rows above and below the middle: row `cy - n` mirrors row `cy + n - 1`.
        let column = |canvas: &boswas_ui::Canvas, dx: f32| (-7..7).map(|dy| pixel(canvas, cx + dx, cy + dy as f32)).collect::<Vec<_>>();
        let mut differs = false;
        for dx in [-4.0, -2.0, 0.0, 2.0, 4.0] {
            let (up, down) = (column(&bottom, dx), column(&top, dx));
            differs |= up != down;
            let mirrored: Vec<[u8; 4]> = down.iter().rev().copied().collect();
            let near = |a: &[u8; 4], b: &[u8; 4]| a.iter().zip(b).all(|(x, y)| x.abs_diff(*y) <= 24);
            assert!(up.iter().zip(&mirrored).all(|(a, b)| near(a, b)), "the chevron is turned over (column {dx})");
        }
        assert!(differs, "it points the other way");
    }

    #[test]
    fn a_started_application_is_marked_before_its_window_comes() {
        let mut st = State::for_tests();
        st.apps = vec![app("firefox-esr", "Firefox"), app("org.kde.konsole", "Terminal")];
        st.config.taskbar = vec!["firefox-esr".into(), "org.kde.konsole".into()];
        st.windows = Vec::new();
        let (w, h) = (1280.0, 48.0);
        let render = |st: &State| crate::ui::testing::render(w, h, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, st));
        let (idle, hits) = render(&st);
        let rect = hits.iter().find(|hit| hit.action == Action::Taskbar(Act::Task(0))).map(|hit| hit.rect).expect("the pinned application's button");
        let (_, mark_h) = tokens().shell_size("taskbar-indicator");
        let at = (rect.center().0 as u32, (mark_y(rect, mark_h, st.desktop.taskbar.edge) + mark_h / 2.0) as u32);
        let pixel = |canvas: &boswas_ui::Canvas| {
            let px = canvas.pixmap().pixel(at.0, at.1).unwrap();
            [px.red(), px.green(), px.blue()]
        };
        // Started: a mark at once, fainter than a running application's.
        st.starting.push(("firefox-esr".into(), std::time::Instant::now()));
        let (starting, _) = render(&st);
        assert_ne!(pixel(&starting), pixel(&idle), "the click is answered on the button");
        st.windows = vec![window(1, "firefox-esr", false, st.workspace)];
        let (running, _) = render(&st);
        let light = |p: [u8; 3]| u32::from(p[0]) + u32::from(p[1]) + u32::from(p[2]);
        assert!(light(pixel(&running)) > light(pixel(&starting)) && light(pixel(&starting)) > light(pixel(&idle)), "idle, starting, running: each a step");
        // Only its own button, and nothing else on the bar changes.
        let other = hits.iter().find(|hit| hit.action == Action::Taskbar(Act::Task(1))).map(|hit| hit.rect).unwrap();
        let there = (other.center().0 as u32, at.1);
        assert_eq!(starting.pixmap().pixel(there.0, there.1), idle.pixmap().pixel(there.0, there.1));
        assert!(STARTING_MARK >= std::time::Duration::from_secs(3) && STARTING_MARK <= std::time::Duration::from_secs(15));
    }

    #[test]
    fn the_mark_of_a_button_is_at_the_screens_edge() {
        use crate::edge::Edge;
        let button = Rect::new(100.0, 4.0, 40.0, 40.0);
        assert_eq!(mark_y(button, 3.0, Edge::Bottom), 40.0, "under the icon: the last pixels of the button but one");
        assert_eq!(mark_y(button, 3.0, Edge::Top), 5.0, "over the icon: the first pixels of the button but one");
        for edge in [Edge::Bottom, Edge::Top] {
            let y = mark_y(button, 3.0, edge);
            assert!(y >= button.y && y + 3.0 <= button.bottom());
        }
    }

    fn app(id: &str, name: &str) -> App {
        App {
            id: id.into(),
            name: name.into(),
            comment: String::new(),
            icon: id.into(),
            exec: vec![id.into()],
            terminal: false,
            keywords: Vec::new(),
            wm_class: String::new(),
            actions: Vec::new(),
            categories: Vec::new(),
        }
    }

    fn window(id: u64, app_id: &str, active: bool, workspace: usize) -> WindowInfo {
        WindowInfo {
            id,
            title: format!("Window {id}"),
            app_id: app_id.into(),
            active,
            minimized: false,
            workspace,
            urgent: false,
        }
    }

    /// NEW ERA: the bar floats inside its strip, with the wallpaper around
    /// it, its ends lined up with the flyouts' edges; show desktop still
    /// reaches the output's corner.
    #[test]
    fn the_bar_floats_with_rounded_ends() {
        let (w, h) = (1366.0, tokens().shell("taskbar-height"));
        let bar = bar_rect(w, h);
        assert_eq!((bar.x, bar.right()), (crate::PAD, w - crate::PAD), "lined up with the flyouts");
        assert!(bar.y > 0.0 && bar.bottom() < h && bar_radius(bar) >= 12.0);
        let st = State::for_tests();
        let (canvas, hits) = crate::ui::testing::render(w, h, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, &st));
        let alpha = |x: f32, y: f32| canvas.pixmap().pixel(x as u32, y as u32).unwrap().alpha();
        assert_eq!(alpha(1.0, h - 1.0), 0, "the corner of the strip is the wallpaper's");
        assert_eq!(alpha(bar.x + 1.0, bar.y + 1.0), 0, "the bar's corner is round");
        assert_eq!(alpha(w / 2.0 - 300.0, h / 2.0), 255, "the bar is opaque glass here (no backdrop known: its tint)");
        let show = hits.iter().find(|hit| hit.action == Action::Taskbar(Act::ShowDesktop)).unwrap().rect;
        assert_eq!(show.right(), w, "show desktop reaches the corner");
        assert!(testing_inside(&hits, w, h));
    }

    fn testing_inside(hits: &[crate::ui::Hit], w: f32, h: f32) -> bool {
        crate::ui::testing::hits_are_inside(hits, w, h)
    }

    #[test]
    fn the_capture_mark_names_who_can_see_the_screen() {
        assert_eq!(capture_tip(&[]), "");
        assert_eq!(capture_tip(&["obs".into()]), "obs can see your screen\nClick to stop");
        assert_eq!(capture_tip(&["obs".into(), "grim".into()]), "obs and grim can see your screen\nClick to stop");
        assert_eq!(capture_tip(&["a".into(), "b".into(), "c".into()]), "a and 2 more can see your screen\nClick to stop");
    }

    #[test]
    fn tasks_group_windows_under_pinned_and_running_applications() {
        let apps = vec![app("org.kde.dolphin", "Files"), app("firefox-esr", "Firefox"), app("org.kde.konsole", "Terminal")];
        let pinned = vec!["org.kde.dolphin".to_owned(), "missing.app".to_owned(), "firefox-esr".to_owned()];
        let mut urgent = window(6, "org.kde.konsole", false, 3);
        urgent.urgent = true;
        let windows = vec![
            window(1, "org.kde.konsole", false, 0),
            window(2, "firefox-esr", true, 0),
            window(3, "foot", false, 0),
            window(4, "org.kde.dolphin", false, 1),
            window(5, "firefox-esr", false, 0),
            urgent,
        ];
        let list = tasks(&apps, &pinned, &windows, Some(0), &[]);
        assert_eq!(list.iter().map(|t| t.name.as_str()).collect::<Vec<_>>(), ["Files", "Firefox", "Terminal", "Window 3"]);
        assert!(list[0].pinned && list[0].windows.is_empty(), "the window on another desktop is not shown");
        assert_eq!(list[1].windows, [2, 5]);
        assert!(list[1].active && !list[1].attention);
        assert_eq!(list[2].windows, [1, 6], "an urgent window shows from any desktop");
        assert!(list[2].attention && !list[2].pinned);
        assert_eq!((list[3].app, list[3].id.as_str()), (None, "foot"));
        // Multitasking > "show windows of all desktops on the taskbar".
        let all = tasks(&apps, &pinned, &windows, None, &[]);
        assert_eq!(all[0].windows, [4], "the window on desktop 2 is there too");
        assert_eq!(all.len(), list.len());
    }

    /// Other vendors' applications keep their own icons (ADR-0106): a
    /// button's icon is the `Icon` of the application's desktop entry, or
    /// for a window without an entry its application id as it is. Nothing
    /// maps an application to an icon of the Boswas pack, and a window
    /// without an entry gets no generic drawing in its place.
    #[test]
    fn a_button_shows_the_applications_own_icon_name() {
        let mut firefox = app("firefox-esr", "Firefox");
        firefox.icon = "firefox-esr".into();
        let apps = vec![firefox];
        let windows = vec![window(1, "firefox-esr", true, 0), window(2, "org.videolan.VLC", false, 0), window(3, "steam", false, 0)];
        let list = tasks(&apps, &[], &windows, None, &[]);
        let icon_of = |id: &str| list.iter().find(|task| task.id == id).map(|task| (task.icon.as_str(), task.app.is_some()));
        assert_eq!(icon_of("firefox-esr"), Some(("firefox-esr", true)));
        assert_eq!(icon_of("org.videolan.VLC"), Some(("org.videolan.VLC", false)), "the id itself, to be found in hicolor or not at all");
        assert_eq!(icon_of("steam"), Some(("steam", false)));
        assert!(list.iter().all(|task| !task.icon.starts_with("boswas-")), "no Boswas icon stands in: {list:?}");
    }

    #[test]
    fn a_button_keeps_its_place_when_its_application_gets_the_focus() {
        // The Dell G15 5520 (3.0~alpha1): Terminal was the last button; a
        // click on Firefox raised it, the compositor listed its window last,
        // and Firefox's button moved behind Terminal's.
        let apps = vec![app("firefox-esr", "Firefox"), app("org.kde.konsole", "Terminal"), app("org.kde.dolphin", "Files")];
        let names = |list: &[Task]| list.iter().map(|t| t.name.clone()).collect::<Vec<_>>();
        // Opened: Firefox (1), Terminal (2); stacked with Terminal on top.
        let mut windows = vec![window(1, "firefox-esr", false, 0), window(2, "org.kde.konsole", true, 0)];
        let mut order = task_order(&apps, &[], &windows, &[]);
        assert_eq!(names(&tasks(&apps, &[], &windows, Some(0), &order)), ["Firefox", "Terminal"]);
        // A click on Firefox raises it: the compositor now lists it last.
        windows = vec![window(2, "org.kde.konsole", false, 0), window(1, "firefox-esr", true, 0)];
        order = task_order(&apps, &[], &windows, &order);
        assert_eq!(names(&tasks(&apps, &[], &windows, Some(0), &order)), ["Firefox", "Terminal"]);
        // A second Firefox window, then the first one closes: Firefox's only
        // window is now younger than Terminal's, and its button stays first.
        windows = vec![window(2, "org.kde.konsole", false, 0), window(1, "firefox-esr", false, 0), window(7, "firefox-esr", true, 0)];
        order = task_order(&apps, &[], &windows, &order);
        windows.retain(|w| w.id != 1);
        order = task_order(&apps, &[], &windows, &order);
        assert_eq!(names(&tasks(&apps, &[], &windows, Some(0), &order)), ["Firefox", "Terminal"]);
        // A new application goes at the end; a closed one leaves.
        windows.push(window(9, "org.kde.dolphin", true, 0));
        order = task_order(&apps, &[], &windows, &order);
        assert_eq!(names(&tasks(&apps, &[], &windows, Some(0), &order)), ["Firefox", "Terminal", "Files"]);
        windows.retain(|w| w.app_id != "org.kde.konsole");
        order = task_order(&apps, &[], &windows, &order);
        assert_eq!(order, ["firefox-esr", "org.kde.dolphin"]);
        // Pinned applications keep the pinned order, before the others,
        // whatever is focused.
        let pinned = vec!["org.kde.dolphin".to_owned()];
        assert_eq!(names(&tasks(&apps, &pinned, &windows, Some(0), &order)), ["Files", "Firefox"]);
        // The order holds across desktops: Terminal on desktop 2 keeps its
        // place while desktop 1 is shown.
        let windows = vec![window(3, "org.kde.konsole", false, 1), window(1, "firefox-esr", false, 0), window(4, "org.kde.dolphin", true, 0)];
        let order = task_order(&apps, &[], &windows, &["org.kde.dolphin".to_owned(), "org.kde.konsole".to_owned(), "firefox-esr".to_owned()]);
        assert_eq!(order, ["org.kde.dolphin", "org.kde.konsole", "firefox-esr"]);
        assert_eq!(names(&tasks(&apps, &[], &windows, Some(0), &order)), ["Files", "Firefox"]);
    }

    #[test]
    fn a_click_goes_to_the_only_window_or_cycles() {
        let apps = vec![app("firefox-esr", "Firefox")];
        let windows = vec![window(2, "firefox-esr", false, 0), window(5, "firefox-esr", true, 0), window(7, "firefox-esr", false, 0)];
        let list = tasks(&apps, &[], &windows, Some(0), &[]);
        assert_eq!(click_target(&list[0], &windows), Some(7), "the window after the active one");
        let inactive: Vec<WindowInfo> = windows.iter().cloned().map(|mut w| { w.active = false; w }).collect();
        assert_eq!(click_target(&list[0], &inactive), Some(2));
        let single = vec![window(9, "firefox-esr", true, 0)];
        let list = tasks(&apps, &[], &single, Some(0), &[]);
        assert_eq!(click_target(&list[0], &single), Some(9), "the caller minimises an active single window");
        let pinned = tasks(&apps, &["firefox-esr".to_owned()], &[], Some(0), &[]);
        assert_eq!(click_target(&pinned[0], &[]), None);
    }

    #[test]
    fn the_layout_centres_the_group_and_never_overlaps_the_tray() {
        let centred = Arrangement { left: false, task_view: true, ..Default::default() };
        let lay = layout(1920.0, 6, 2, true, false, 3, 80.0, centred);
        let left = lay.start.x;
        let right = lay.tasks.last().unwrap().right();
        assert!(((left + right) / 2.0 - 960.0).abs() <= 1.0, "centred: {left}..{right}");
        assert_eq!(lay.tasks.len(), 6);
        assert_eq!(lay.start.w, 40.0);
        assert_eq!(lay.show_desktop.right(), 1920.0);
        assert!(lay.clock.right() < lay.show_desktop.x);
        assert!(lay.status.right() <= lay.clock.x);
        assert!(lay.tray[1].right() <= lay.status.x && lay.tray[0].right() <= lay.tray[1].x + 0.1);
        assert!(lay.overflow.unwrap().right() <= lay.tray[0].x + 0.1);
        assert!(lay.layout.is_none());

        // A narrow output: the group moves left and drops what does not fit.
        let narrow = layout(640.0, 30, 3, true, true, 3, 80.0, centred);
        let last = narrow.tasks.last().unwrap();
        assert!(last.right() <= narrow.overflow.unwrap().x - 7.9, "{last:?} vs {:?}", narrow.overflow);
        assert!(narrow.tasks.len() < 30 && narrow.start.x >= 8.0);
        assert!(narrow.layout.unwrap().right() <= narrow.status.x);
        let tiny = layout(200.0, 5, 0, false, false, 2, 60.0, centred);
        assert!(tiny.tasks.len() <= 1);
    }

    #[test]
    fn the_group_can_sit_at_the_left_without_task_view() {
        let left = layout(1920.0, 6, 2, true, false, 3, 80.0, Arrangement { left: true, task_view: true, search: crate::settings::SearchButton::Hidden, ..Default::default() });
        assert_eq!(left.start.x, INSET_X + EDGE, "Start at the left end of the floating bar");
        assert_eq!(left.task_view.unwrap().x, left.start.right() + GAP);
        assert_eq!(left.tasks[0].x, left.task_view.unwrap().right() + GAP);
        let without = layout(1920.0, 6, 2, true, false, 3, 80.0, Arrangement { left: false, task_view: false, search: crate::settings::SearchButton::Hidden, ..Default::default() });
        assert!(without.task_view.is_none());
        assert_eq!(without.tasks[0].x, without.start.right() + GAP, "the applications follow Start");
        let right = without.tasks.last().unwrap().right();
        assert!(((without.start.x + right) / 2.0 - 960.0).abs() <= 1.0, "still centred");
        let narrow = layout(640.0, 30, 3, true, true, 3, 80.0, Arrangement { left: true, task_view: false, search: crate::settings::SearchButton::Hidden, ..Default::default() });
        assert!(narrow.tasks.last().unwrap().right() <= narrow.overflow.unwrap().x - 7.9);
    }

    #[test]
    fn search_sits_beside_start_as_a_box_or_a_button() {
        use crate::settings::SearchButton;
        // ADR-0077: a box beside Start where there is room, as Windows has.
        let wide = layout(1920.0, 6, 2, true, false, 3, 80.0, Arrangement { task_view: true, ..Default::default() });
        let search = wide.search.expect("search is shown by default");
        assert!(wide.search_box);
        assert_eq!((search.x, search.w), (wide.start.right() + GAP, SEARCH_BOX_W));
        assert_eq!(wide.task_view.unwrap().x, search.right() + GAP, "then Task View and the applications");
        assert_eq!(wide.tasks.len(), 6);
        let right = wide.tasks.last().unwrap().right();
        assert!(((wide.start.x + right) / 2.0 - 960.0).abs() <= 1.0, "the group with the box is centred");
        // A small screen: a button, as Windows does.
        let small = layout(800.0, 10, 2, true, false, 3, 80.0, Arrangement { task_view: true, ..Default::default() });
        assert!(!small.search_box);
        assert_eq!(small.search.unwrap().w, small.start.w);
        let last = small.tasks.last().unwrap();
        assert!(last.right() <= small.overflow.unwrap().x, "{last:?}");
        // Chosen as a button, or hidden.
        let icon = layout(1920.0, 6, 2, true, false, 3, 80.0, Arrangement { search: SearchButton::Icon, ..Default::default() });
        assert!(!icon.search_box && icon.search.unwrap().w == icon.start.w);
        let hidden = layout(1920.0, 6, 2, true, false, 3, 80.0, Arrangement { search: SearchButton::Hidden, ..Default::default() });
        assert!(hidden.search.is_none());
        assert_eq!(hidden.tasks[0].x, hidden.start.right() + GAP);
    }

    /// The search box on the drawn taskbar: it is there, says Search, and a
    /// click on it is Start's search.
    #[test]
    fn the_search_box_is_drawn_and_opens_search() {
        let st = State::for_tests();
        let (_, hits) = crate::ui::testing::render(1920.0, 48.0, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, &st));
        let search: Vec<_> = hits.iter().filter(|hit| hit.action == Action::Taskbar(Act::Search)).collect();
        assert_eq!(search.len(), 1);
        assert_eq!(search[0].rect.w, SEARCH_BOX_W);
        assert!(search[0].focusable, "reachable with the keyboard");
        let start = hits.iter().find(|hit| hit.action == Action::Taskbar(Act::Start)).unwrap();
        assert_eq!(search[0].rect.x, start.rect.right() + GAP);
    }

    #[test]
    fn the_widgets_button_sits_at_the_left_end_or_beside_the_tray() {
        for kind in [WidgetsButton::Plain, WidgetsButton::Weather] {
            let centred = layout(1920.0, 6, 2, true, false, 3, 80.0, Arrangement { left: false, task_view: true, widgets: kind, ..Default::default() });
            let widgets = centred.widgets.unwrap();
            assert_eq!(widgets.x, INSET_X + EDGE, "at the left end of the floating bar");
            assert!(widgets.right() < centred.start.x, "before the group");
            let right = centred.tasks.last().unwrap().right();
            assert!(((centred.start.x + right) / 2.0 - 960.0).abs() <= 1.0, "the group stays centred");
            let left = layout(1920.0, 6, 2, true, false, 3, 80.0, Arrangement { left: true, task_view: true, widgets: kind, ..Default::default() });
            let widgets = left.widgets.unwrap();
            assert_eq!(left.start.x, INSET_X + EDGE);
            assert!(widgets.right() <= left.overflow.unwrap().x + 0.1 && widgets.x > left.tasks.last().unwrap().right(), "beside the tray: {widgets:?}");
            // A narrow taskbar never lets the group run into the button.
            let narrow = layout(640.0, 30, 3, true, true, 3, 80.0, Arrangement { left: false, task_view: true, widgets: kind, ..Default::default() });
            assert!(narrow.start.x >= narrow.widgets.unwrap().right() + 7.9);
            assert!(narrow.tasks.last().unwrap().right() <= narrow.overflow.unwrap().x - 7.9);
        }
        assert_eq!(layout(1920.0, 6, 2, true, false, 3, 80.0, Arrangement::default()).widgets, None);
        assert_eq!(widgets_width(WidgetsButton::Weather, 1920.0, 40.0), 136.0);
        assert_eq!(widgets_width(WidgetsButton::Weather, 800.0, 40.0), 84.0, "only the temperature where the taskbar is narrow");
    }

    #[test]
    fn passive_and_surplus_tray_items_go_behind_the_chevron() {
        let item = |key: &str, status| TrayItem {
            key: key.into(),
            id: key.into(),
            title: key.into(),
            icon_name: String::new(),
            icon_theme_path: String::new(),
            icon_pixmap: None,
            tooltip: String::new(),
            status,
            has_menu: false,
        };
        let items = vec![
            item("a", TrayStatus::Active),
            item("b", TrayStatus::Passive),
            item("c", TrayStatus::NeedsAttention),
            item("d", TrayStatus::Active),
            item("e", TrayStatus::Active),
        ];
        let (inline, hidden) = split_tray(&items);
        assert_eq!(inline.iter().map(|i| i.key.as_str()).collect::<Vec<_>>(), ["a", "c", "d"]);
        assert_eq!(hidden.iter().map(|i| i.key.as_str()).collect::<Vec<_>>(), ["b", "e"]);
    }

    #[test]
    fn pixmaps_from_other_programs_are_checked() {
        assert!(pixmap_from_rgba(2, 2, &[255; 16]).is_some());
        assert!(pixmap_from_rgba(2, 2, &[255; 15]).is_none());
        assert!(pixmap_from_rgba(0, 2, &[]).is_none());
        assert!(pixmap_from_rgba(4096, 4096, &[]).is_none());
        let half = pixmap_from_rgba(1, 1, &[200, 100, 50, 128]).unwrap();
        assert_eq!(half.data(), [100, 50, 25, 128], "stored premultiplied");
    }
}
