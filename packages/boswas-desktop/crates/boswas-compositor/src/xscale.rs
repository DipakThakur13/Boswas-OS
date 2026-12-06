//! X11 applications on scaled monitors (`[xwayland] scaling`).
//!
//! **native** (the default): the X server is told that every monitor has
//! the pixels it really has. Smithay's client scale for the Xwayland client
//! maps its coordinates: an X11 window of 1600x1200 pixels covers 800x600
//! on a monitor at 200 %, and its buffer is shown pixel for pixel. The X11
//! toolkits are told the scale so they draw text and controls large enough:
//!
//! * XSETTINGS (the window manager's settings, read by GTK 2 and 3, Qt 5.15
//!   and 6, Chromium/Electron and Java): `Xft/DPI` = 96 × scale,
//!   `Gdk/WindowScalingFactor` = the whole part of the scale,
//!   `Gdk/UnscaledDPI` = what GTK multiplies by that factor, and the cursor
//!   theme and size.
//! * The root window's `RESOURCE_MANAGER` (what `xrdb` writes; read by Xlib
//!   and Xft programs such as xterm, by libXcursor and by Qt 5's first
//!   look): `Xft.dpi`, `Xcursor.size`, `Xcursor.theme`.
//!
//! `GDK_SCALE` and `QT_SCALE_FACTOR` are not set: in the environment they
//! would also reach the Wayland applications, which the compositor already
//! scales, and those would be scaled twice.
//!
//! **Monitors with different scales:** there is one X server, and an X11
//! window can be on any monitor, so X11 gets the largest scale of all
//! monitors. On a monitor with a smaller scale the compositor shrinks X11
//! windows (drawn at 200 %, shown at 100 %: still sharp, slightly soft, the
//! same as macOS does for every window there). The other choice, the
//! smallest scale, would leave them blurry on the monitor that most needs
//! the pixels (the laptop's own panel).
//!
//! **enlarge**: client scale 1, 96 DPI: X11 applications draw at 100 % and
//! the compositor enlarges them, as before. For programs that ignore every
//! hint and come out tiny in the native mode (xeyes, old Motif programs);
//! it applies to all X11 programs of the session at once, because they all
//! share one X server.

use std::collections::BTreeMap;

use smithay::xwayland::xwm::settings::Value as XSettingsValue;
use tracing::debug;

/// The DPI of an X11 program at 100 %.
pub const BASE_DPI: f64 = 96.0;

/// The scale X11 applications are told and drawn at, from the scales of
/// the monitors: the largest in the native mode, 1 when enlarging or
/// without monitors.
pub fn x11_scale(scaling: &str, outputs: impl IntoIterator<Item = f64>) -> f64 {
    if scaling != "native" {
        return 1.0;
    }
    outputs
        .into_iter()
        .filter(|scale| scale.is_finite() && *scale >= 1.0)
        .fold(1.0, f64::max)
        .min(4.0)
}

/// The DPI that goes with a scale, as X11 writes it (a whole number).
pub fn dpi(scale: f64) -> u32 {
    (BASE_DPI * scale).round() as u32
}

/// The whole-number scale GTK and Java apply to everything they draw (at
/// least 1); the rest of a fractional scale goes to the text size.
pub fn window_scale(scale: f64) -> i32 {
    (scale.floor() as i32).max(1)
}

/// The cursor size in X11 pixels, for a cursor of `size` at 100 %.
pub fn cursor_pixels(size: u32, scale: f64) -> u32 {
    (f64::from(size) * scale).round() as u32
}

/// The XSETTINGS for a scale, the cursor theme and its size at 100 %.
pub fn xsettings(scale: f64, cursor_theme: &str, cursor_size: u32) -> Vec<(String, XSettingsValue)> {
    let dpi_1024 = |dpi: f64| (dpi * 1024.0).round() as i32;
    let whole = window_scale(scale);
    let mut out = vec![
        ("Xft/DPI".to_owned(), XSettingsValue::Integer(dpi_1024(BASE_DPI * scale))),
        ("Gdk/WindowScalingFactor".to_owned(), XSettingsValue::Integer(whole)),
        // GTK multiplies the unscaled DPI by its window scale for text.
        ("Gdk/UnscaledDPI".to_owned(), XSettingsValue::Integer(dpi_1024(BASE_DPI * scale / f64::from(whole)))),
        ("Gtk/CursorThemeSize".to_owned(), XSettingsValue::Integer(cursor_pixels(cursor_size, scale) as i32)),
        ("Xft/Antialias".to_owned(), XSettingsValue::Integer(1)),
        ("Xft/Hinting".to_owned(), XSettingsValue::Integer(1)),
        ("Xft/HintStyle".to_owned(), XSettingsValue::String("hintslight".into())),
        ("Xft/RGBA".to_owned(), XSettingsValue::String("rgb".into())),
    ];
    if !cursor_theme.is_empty() {
        out.push(("Gtk/CursorThemeName".to_owned(), XSettingsValue::String(cursor_theme.to_owned())));
    }
    out
}

/// The X resources for a scale (`Xft.dpi` and the cursor).
pub fn resources(scale: f64, cursor_theme: &str, cursor_size: u32) -> Vec<(String, String)> {
    let mut out = vec![
        ("Xft.dpi".to_owned(), dpi(scale).to_string()),
        ("Xcursor.size".to_owned(), cursor_pixels(cursor_size, scale).to_string()),
    ];
    if !cursor_theme.is_empty() && cursor_theme.chars().all(|c| !c.is_control()) {
        out.push(("Xcursor.theme".to_owned(), cursor_theme.to_owned()));
    }
    out
}

/// The root window's `RESOURCE_MANAGER` text with `ours` set: lines of
/// other resources are kept as they were (a user's `xrdb -merge`), lines
/// for the same names are replaced. Resource names compare without case,
/// as Xlib's do not, but `Xft.dpi` and `Xft.Dpi` must not both stay.
pub fn merge_resources(existing: &str, ours: &[(String, String)]) -> String {
    let name_of = |line: &str| line.split_once(':').map(|(name, _)| name.trim().to_ascii_lowercase());
    let replaced: Vec<String> = ours.iter().map(|(name, _)| name.to_ascii_lowercase()).collect();
    let mut out = String::new();
    for line in existing.lines() {
        if line.trim().is_empty() || name_of(line).is_some_and(|name| replaced.contains(&name)) {
            continue;
        }
        out.push_str(line);
        out.push('\n');
    }
    for (name, value) in ours {
        out.push_str(&format!("{name}:\t{value}\n"));
    }
    out
}

/// The scale in effect, and what the X server was last told: the window
/// manager's settings only need sending again when this changes.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Told {
    pub scale: f64,
    pub cursor_theme: String,
    pub cursor_size: u32,
}

/// Writes the resources to the root window of display `:display`, on a
/// thread of its own: the X server answers the compositor's window
/// manager, and a connection of its own must never hold up the event loop.
pub fn write_resources_in_background(number: u32, resources: Vec<(String, String)>) {
    let spawned = std::thread::Builder::new().name("x-resources".into()).spawn(move || {
        if let Err(err) = write_resources(number, &resources) {
            debug!("could not write the X resources on :{number}: {err}");
        }
    });
    if let Err(err) = spawned {
        debug!("no thread for the X resources: {err}");
    }
}

fn write_resources(display: u32, resources: &[(String, String)]) -> Result<(), Box<dyn std::error::Error>> {
    use x11rb::{
        connection::Connection,
        protocol::xproto::{AtomEnum, ConnectionExt as _, PropMode},
        wrapper::ConnectionExt as _,
    };
    let (conn, screen) = x11rb::rust_connection::RustConnection::connect(Some(&format!(":{display}")))?;
    let root = conn.setup().roots.get(screen).ok_or("no X screen")?.root;
    let reply = conn
        .get_property(false, root, AtomEnum::RESOURCE_MANAGER, AtomEnum::STRING, 0, 64 * 1024)?
        .reply()?;
    let existing = String::from_utf8_lossy(&reply.value).into_owned();
    let merged = merge_resources(&existing, resources);
    conn.change_property8(PropMode::REPLACE, root, AtomEnum::RESOURCE_MANAGER, AtomEnum::STRING, merged.as_bytes())?;
    conn.flush()?;
    // A round trip, so the change has arrived before the connection closes.
    conn.get_input_focus()?.reply()?;
    Ok(())
}

/// What the tests and the control socket show of the X11 scale (`display`:
/// the X display number, which every program the session starts sees in
/// `DISPLAY` anyway).
pub fn json(told: &Told, scaling: &str, display: Option<u32>) -> serde_json::Value {
    let resources: BTreeMap<String, String> = resources(told.scale, &told.cursor_theme, told.cursor_size).into_iter().collect();
    serde_json::json!({
        "display": display,
        "scaling": scaling,
        "scale": told.scale,
        "dpi": dpi(told.scale),
        "resources": resources,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn x11_takes_the_largest_scale_in_the_native_mode() {
        assert_eq!(x11_scale("native", [1.0, 2.0, 1.25]), 2.0);
        assert_eq!(x11_scale("native", [1.25]), 1.25);
        assert_eq!(x11_scale("native", []), 1.0, "no monitor yet");
        assert_eq!(x11_scale("enlarge", [2.0]), 1.0);
        assert_eq!(x11_scale("native", [f64::NAN, 0.5, 1.5]), 1.5, "nonsense is ignored");
        assert_eq!(x11_scale("native", [9.0]), 4.0);
    }

    #[test]
    fn the_toolkits_are_told_the_scale() {
        let find = |settings: &[(String, XSettingsValue)], name: &str| -> i32 {
            match settings.iter().find(|(n, _)| n == name).map(|(_, v)| v) {
                Some(XSettingsValue::Integer(value)) => *value,
                other => panic!("{name}: {other:?}"),
            }
        };
        let two = xsettings(2.0, "Boswas-Cursors", 24);
        assert_eq!(find(&two, "Xft/DPI"), 192 * 1024);
        assert_eq!(find(&two, "Gdk/WindowScalingFactor"), 2);
        assert_eq!(find(&two, "Gdk/UnscaledDPI"), 96 * 1024, "GTK doubles it itself");
        assert_eq!(find(&two, "Gtk/CursorThemeSize"), 48);
        assert!(two.iter().any(|(n, v)| n == "Gtk/CursorThemeName" && matches!(v, XSettingsValue::String(s) if s == "Boswas-Cursors")));
        // 125 %: GTK stays at 1 and its text grows by the rest.
        let fractional = xsettings(1.25, "", 24);
        assert_eq!(find(&fractional, "Xft/DPI"), 120 * 1024);
        assert_eq!(find(&fractional, "Gdk/WindowScalingFactor"), 1);
        assert_eq!(find(&fractional, "Gdk/UnscaledDPI"), 120 * 1024);
        assert_eq!(find(&fractional, "Gtk/CursorThemeSize"), 30);
        assert!(!fractional.iter().any(|(n, _)| n == "Gtk/CursorThemeName"), "no theme named: none set");
        // Enlarging: everything at 100 %.
        let one = xsettings(1.0, "", 32);
        assert_eq!((find(&one, "Xft/DPI"), find(&one, "Gdk/WindowScalingFactor"), find(&one, "Gtk/CursorThemeSize")), (96 * 1024, 1, 32));
        assert_eq!(window_scale(1.75), 1);
        assert_eq!(window_scale(0.5), 1);
        assert_eq!(dpi(1.5), 144);
    }

    #[test]
    fn the_resources_of_others_are_kept_and_ours_replaced() {
        let ours = resources(2.0, "Boswas-Cursors", 24);
        assert_eq!(
            ours,
            [
                ("Xft.dpi".to_owned(), "192".to_owned()),
                ("Xcursor.size".to_owned(), "48".to_owned()),
                ("Xcursor.theme".to_owned(), "Boswas-Cursors".to_owned()),
            ]
        );
        let existing = "XTerm*faceName:\tMonospace\nXft.dpi:\t96\n\nxft.DPI: 120\n*background: black\n";
        let merged = merge_resources(existing, &ours);
        assert_eq!(
            merged,
            "XTerm*faceName:\tMonospace\n*background: black\nXft.dpi:\t192\nXcursor.size:\t48\nXcursor.theme:\tBoswas-Cursors\n"
        );
        // Merging again changes nothing.
        assert_eq!(merge_resources(&merged, &ours), merged);
        assert_eq!(merge_resources("", &resources(1.0, "", 24)), "Xft.dpi:\t96\nXcursor.size:\t24\n");
        // A theme name with a line break in it would add a resource.
        assert_eq!(resources(1.0, "evil\nXft.dpi: 1", 24).len(), 2);
    }
}
