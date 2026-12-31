//! Choosing the monitor to share.
//!
//! xdg-desktop-portal-wlr runs `boswas-shell --choose-output` as its
//! chooser (`chooser_type=dmenu`): the names of the monitors it can share
//! arrive on standard input, one per line, and the chosen name goes to
//! standard output; nothing printed means "none". That program asks the
//! running shell (`boswas_services::chooser`), which shows this dialog: the
//! monitors as they are arranged, each with its name, its model and its
//! size, from what the compositor says of its outputs. Choosing a monitor
//! does not let anybody see it: the program that captures it then asks
//! the compositor, which asks the person (ADR-0037).

use std::io::{BufRead, Write};

use crate::{
    action::Action,
    dialogs::{self, Act},
    glyph::Glyph,
    ui::{ramp, Frame, Rect},
};

pub const WIDTH: f32 = 520.0;
const ROW: f32 = 44.0;
const MAP_H: f32 = 132.0;
/// Most monitors offered.
const MAX_OUTPUTS: usize = 8;

/// A monitor as the compositor describes it.
#[derive(Clone, Debug, PartialEq)]
pub struct Monitor {
    /// The compositor's name (`HDMI-A-1`): what is printed.
    pub name: String,
    /// The model for people, when the compositor knows it.
    pub model: String,
    /// The current mode in pixels.
    pub pixels: (i32, i32),
    /// Where it is in the layout, in logical pixels.
    pub area: (i32, i32, i32, i32),
}

pub struct ChooserDialog {
    pub id: u64,
    pub monitors: Vec<Monitor>,
    pub selected: Option<usize>,
    /// When it appeared: keys typed for something else in the first
    /// moment do not answer it (dialogs::Dialog::takes_keys).
    pub opened: std::time::Instant,
}

impl ChooserDialog {
    pub fn new(id: u64, mut monitors: Vec<Monitor>) -> Self {
        monitors.truncate(MAX_OUTPUTS);
        // One monitor: it is chosen already, the person confirms.
        let selected = (monitors.len() == 1).then_some(0);
        Self { id, monitors, selected, opened: std::time::Instant::now() }
    }

    pub fn choose(&mut self, index: usize) {
        if index < self.monitors.len() {
            self.selected = Some(index);
        }
    }

    pub fn chosen(&self) -> Option<String> {
        self.selected.and_then(|index| self.monitors.get(index)).map(|monitor| monitor.name.clone())
    }

    pub fn height(&self) -> f32 {
        112.0 + MAP_H + 12.0 + ROW * self.monitors.len() as f32 + 8.0 + 72.0
    }

    /// Up and Down move through the monitors.
    pub fn step(&mut self, down: bool) {
        let count = self.monitors.len();
        if count == 0 {
            return;
        }
        self.selected = Some(match (self.selected, down) {
            (None, _) => 0,
            (Some(index), true) => (index + 1) % count,
            (Some(index), false) => (index + count - 1) % count,
        });
    }
}

/// A line for people: model, size.
pub fn describe(monitor: &Monitor) -> String {
    let size = format!("{} × {}", monitor.pixels.0, monitor.pixels.1);
    if monitor.model.is_empty() {
        size
    } else {
        format!("{} · {size}", monitor.model)
    }
}

/// Where each monitor goes in a map of `room`: the layout scaled to fit.
pub fn map(monitors: &[Monitor], room: Rect) -> Vec<Rect> {
    if monitors.is_empty() {
        return Vec::new();
    }
    let left = monitors.iter().map(|m| m.area.0).min().unwrap_or(0) as f32;
    let top = monitors.iter().map(|m| m.area.1).min().unwrap_or(0) as f32;
    let right = monitors.iter().map(|m| m.area.0 + m.area.2.max(1)).max().unwrap_or(1) as f32;
    let bottom = monitors.iter().map(|m| m.area.1 + m.area.3.max(1)).max().unwrap_or(1) as f32;
    let (width, height) = ((right - left).max(1.0), (bottom - top).max(1.0));
    let scale = ((room.w - 16.0) / width).min((room.h - 16.0) / height);
    let (ox, oy) = (room.x + (room.w - width * scale) / 2.0, room.y + (room.h - height * scale) / 2.0);
    monitors
        .iter()
        .map(|m| Rect::new(ox + (m.area.0 as f32 - left) * scale, oy + (m.area.1 as f32 - top) * scale, m.area.2.max(1) as f32 * scale, m.area.3.max(1) as f32 * scale))
        .collect()
}

pub fn draw(f: &mut Frame, dialog: &ChooserDialog, panel: Rect) {
    let theme = f.theme();
    let radius = boswas_ui::tokens::tokens().radius_control;
    let x = panel.x + 24.0;
    let w = panel.w - 48.0;
    // Drawn by the shell itself: no icon theme can leave a placeholder here.
    f.glyph(Glyph::Monitor, Rect::new(x, panel.y + 26.0, 20.0, 20.0), theme.text);
    f.text_left("Choose a screen to share", Rect::new(x + 30.0, panel.y + 20.0, w - 30.0, 32.0), &ramp("subtitle", theme.text));
    f.text_wrapped(
        "A program asked to share a screen. After you choose, you are asked whether it may see it.",
        x,
        panel.y + 58.0,
        w,
        2,
        &ramp("caption", theme.text_secondary),
    );
    let room = Rect::new(x, panel.y + 104.0, w, MAP_H);
    f.card(room, radius);
    for (index, rect) in map(&dialog.monitors, room).into_iter().enumerate() {
        let rect = rect.inset(2.0);
        let chosen = dialog.selected == Some(index);
        let touch = f.hit(rect, Action::Dialog(Act::Output(index)));
        let fill = if chosen {
            theme.accent
        } else if touch.hovered {
            f.res.fill("control-hover")
        } else {
            f.res.fill("control")
        };
        f.canvas.fill_rounded_rect(rect.x, rect.y, rect.w, rect.h, 4.0, fill);
        let stroke = f.res.stroke("control");
        f.canvas.stroke_rounded_rect(rect.x, rect.y, rect.w, rect.h, 4.0, 1.0, stroke);
        let ink = if chosen { theme.on_accent } else { theme.text };
        f.text_centered(&(index + 1).to_string(), rect, &ramp("subtitle", ink));
        if touch.focused {
            f.focus_ring(rect, 4.0);
        }
    }
    let mut y = room.bottom() + 12.0;
    for (index, monitor) in dialog.monitors.iter().enumerate() {
        let row = Rect::new(x - 8.0, y, w + 16.0, ROW - 4.0);
        let chosen = dialog.selected == Some(index);
        let touch = f.hit(row, Action::Dialog(Act::Output(index)));
        f.selectable_row(row, radius, touch, chosen);
        if chosen {
            f.canvas.fill_rounded_rect(row.x, row.y + (row.h - 16.0) / 2.0, 3.0, 16.0, 1.5, theme.accent_text);
        }
        f.text_left(&format!("{}  {}", index + 1, monitor.name), Rect::new(row.x + 14.0, row.y, 150.0, row.h), &ramp("body-strong", theme.text));
        f.text_left(&describe(monitor), Rect::new(row.x + 170.0, row.y, row.w - 180.0, row.h), &ramp("body", theme.text_secondary));
        y += ROW;
    }
    dialogs::footer(f, panel, "Share", "Cancel", dialog.selected.is_some(), true);
}

// --- the chooser program ----------------------------------------------------------

/// `boswas-shell --choose-output`: reads the portal's output names, asks the
/// running shell, prints the answer. Always exits 0 (127 would tell the
/// portal that the program is missing).
pub fn run() {
    let mut names = Vec::new();
    for line in std::io::stdin().lock().lines().take(16) {
        let Ok(line) = line else { break };
        let name = line.trim().to_owned();
        if boswas_services::chooser::plausible_output(&name) && !names.contains(&name) {
            names.push(name);
        }
    }
    match boswas_services::chooser::ask_shell(&names, None) {
        Ok(Some(name)) => {
            let mut out = std::io::stdout().lock();
            let _ = writeln!(out, "{name}");
            let _ = out.flush();
        }
        Ok(None) => {}
        Err(error) => eprintln!("boswas-shell: the shell did not answer which screen to share: {error}"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn monitor(name: &str, area: (i32, i32, i32, i32)) -> Monitor {
        Monitor { name: name.into(), model: String::new(), pixels: (area.2 * 2, area.3 * 2), area }
    }

    #[test]
    fn the_map_keeps_the_arrangement() {
        let monitors = [monitor("eDP-1", (0, 0, 1280, 800)), monitor("HDMI-A-1", (1280, 0, 1920, 1080))];
        let rects = map(&monitors, Rect::new(0.0, 0.0, 400.0, 132.0));
        assert_eq!(rects.len(), 2);
        assert!(rects[0].right() <= rects[1].x + 0.01, "side by side, left to right");
        assert!(rects[1].w > rects[0].w, "the larger one is larger");
        assert!(rects.iter().all(|r| r.x >= 0.0 && r.right() <= 400.0 && r.bottom() <= 132.0));
        assert!(map(&[], Rect::new(0.0, 0.0, 10.0, 10.0)).is_empty());
    }

    #[test]
    fn the_title_glyph_needs_no_icon_theme() {
        // Where no icon theme has a monitor icon (the shell's pictures were made with one that had none),
        // the dialog showed the grey placeholder square; the glyph is drawn by the shell itself.
        let missing = std::env::temp_dir().join(format!("boswas-chooser-no-icons-{}", std::process::id()));
        let mut res = crate::ui::Resources::new(boswas_ui::Theme::of(boswas_ui::Scheme::Dark));
        res.icons = boswas_ui::icons::IconLoader::with_base_dirs("Boswas-Prism", &[missing]);
        let dialog = ChooserDialog::new(1, vec![monitor("eDP-1", (0, 0, 1280, 800))]);
        let (canvas, _) = crate::ui::testing::render_with(res, WIDTH, 400.0, 1.0, None, None, |f| draw(f, &dialog, Rect::new(0.0, 0.0, WIDTH, 400.0)));
        let (w, _) = canvas.pixel_size();
        let alpha = |x: u32, y: u32| canvas.data()[((y * w + x) * 4 + 3) as usize];
        // The square of the icon: 20 x 20 at (24, 26). An outline with an empty middle, not a filled square.
        assert_eq!(alpha(24 + 10, 26 + 8), 0, "the middle of the screen is empty");
        let inked = (26..46).flat_map(|y| (24..44).map(move |x| (x, y))).filter(|&(x, y)| alpha(x, y) > 0).count();
        assert!((40..300).contains(&inked), "{inked} pixels of the glyph");
    }

    #[test]
    fn one_monitor_is_chosen_already_and_arrows_move() {
        let one = ChooserDialog::new(1, vec![monitor("eDP-1", (0, 0, 1280, 800))]);
        assert_eq!(one.chosen().as_deref(), Some("eDP-1"));
        let mut two = ChooserDialog::new(2, vec![monitor("eDP-1", (0, 0, 1280, 800)), monitor("HDMI-A-1", (1280, 0, 1920, 1080))]);
        assert_eq!(two.chosen(), None, "with two, the person chooses");
        two.step(true);
        assert_eq!(two.chosen().as_deref(), Some("eDP-1"));
        two.step(true);
        two.step(true);
        assert_eq!(two.chosen().as_deref(), Some("eDP-1"), "wraps around");
        two.step(false);
        assert_eq!(two.chosen().as_deref(), Some("HDMI-A-1"));
        two.choose(9);
        assert_eq!(two.chosen().as_deref(), Some("HDMI-A-1"));
        let mut described = monitor("DP-1", (0, 0, 1920, 1080));
        described.model = "Studio 27".into();
        assert_eq!(describe(&described), "Studio 27 · 3840 × 2160");
    }
}
