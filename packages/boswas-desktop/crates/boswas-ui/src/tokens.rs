//! Boswas UI design tokens.
//!
//! `desktop/ui/tokens.json` is the single source of truth for colours, radii,
//! type and motion. It is compiled into the binary, so no file is read (or
//! trusted) at run time.

use std::sync::OnceLock;

use serde_json::Value;

const TOKENS_JSON: &str = include_str!(concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../../../../desktop/ui/tokens.json"
));

/// A straight (not premultiplied) 8-bit RGBA colour.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Rgba {
    pub r: u8,
    pub g: u8,
    pub b: u8,
    pub a: u8,
}

impl Rgba {
    pub const TRANSPARENT: Rgba = Rgba::rgba(0, 0, 0, 0);
    pub const WHITE: Rgba = Rgba::rgb(255, 255, 255);
    pub const BLACK: Rgba = Rgba::rgb(0, 0, 0);

    pub const fn rgb(r: u8, g: u8, b: u8) -> Self {
        Self { r, g, b, a: 255 }
    }

    pub const fn rgba(r: u8, g: u8, b: u8, a: u8) -> Self {
        Self { r, g, b, a }
    }

    /// Parses `#RRGGBB` or `#RRGGBBAA`.
    pub fn from_hex(text: &str) -> Option<Self> {
        let hex = text.strip_prefix('#')?;
        if !hex.is_ascii() || (hex.len() != 6 && hex.len() != 8) {
            return None;
        }
        let byte = |i: usize| u8::from_str_radix(&hex[i..i + 2], 16).ok();
        Some(Self {
            r: byte(0)?,
            g: byte(2)?,
            b: byte(4)?,
            a: if hex.len() == 8 { byte(6)? } else { 255 },
        })
    }

    /// The same colour with its alpha multiplied by `opacity` (0.0 to 1.0).
    #[must_use]
    pub fn alpha(self, opacity: f32) -> Self {
        let a = (f32::from(self.a) * opacity.clamp(0.0, 1.0)).round() as u8;
        Self { a, ..self }
    }

    /// Linear interpolation towards `other` (`t` from 0.0 to 1.0).
    #[must_use]
    pub fn mix(self, other: Rgba, t: f32) -> Self {
        let t = t.clamp(0.0, 1.0);
        let lerp = |a: u8, b: u8| (f32::from(a) + (f32::from(b) - f32::from(a)) * t).round() as u8;
        Self {
            r: lerp(self.r, other.r),
            g: lerp(self.g, other.g),
            b: lerp(self.b, other.b),
            a: lerp(self.a, other.a),
        }
    }

    /// Straight RGBA as floats, as renderers take clear and solid colours.
    pub fn to_f32(self) -> [f32; 4] {
        [
            f32::from(self.r) / 255.0,
            f32::from(self.g) / 255.0,
            f32::from(self.b) / 255.0,
            f32::from(self.a) / 255.0,
        ]
    }

    /// Premultiplied RGBA as floats.
    pub fn to_premultiplied_f32(self) -> [f32; 4] {
        let [r, g, b, a] = self.to_f32();
        [r * a, g * a, b * a, a]
    }

    /// WCAG relative luminance (alpha ignored).
    pub fn luminance(self) -> f32 {
        let channel = |c: u8| {
            let c = f32::from(c) / 255.0;
            if c <= 0.03928 {
                c / 12.92
            } else {
                ((c + 0.055) / 1.055).powf(2.4)
            }
        };
        0.2126 * channel(self.r) + 0.7152 * channel(self.g) + 0.0722 * channel(self.b)
    }

    /// WCAG contrast ratio between two opaque colours (1.0 to 21.0).
    pub fn contrast(self, other: Rgba) -> f32 {
        let (a, b) = (self.luminance(), other.luminance());
        let (hi, lo) = if a > b { (a, b) } else { (b, a) };
        (hi + 0.05) / (lo + 0.05)
    }
}

impl From<Rgba> for tiny_skia::Color {
    fn from(c: Rgba) -> Self {
        tiny_skia::Color::from_rgba8(c.r, c.g, c.b, c.a)
    }
}

/// Light or dark appearance.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum Scheme {
    #[default]
    Dark,
    Light,
}

impl Scheme {
    fn key(self) -> &'static str {
        match self {
            Scheme::Dark => "dark",
            Scheme::Light => "light",
        }
    }
}

/// The semantic colours of one scheme, resolved from the palette.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Theme {
    pub scheme: Scheme,
    pub background: Rgba,
    pub surface: Rgba,
    pub surface_raised: Rgba,
    pub surface_hover: Rgba,
    /// The tint of the taskbar and of window chrome.
    pub chrome: Rgba,
    pub border: Rgba,
    pub text: Rgba,
    pub text_secondary: Rgba,
    pub text_muted: Rgba,
    /// The accent as a fill: a primary button, a tile or a switch that is
    /// on, the pill of a selected row, a progress bar. Its ink is
    /// [`Theme::on_accent`], never this colour's own scheme's text.
    pub accent: Rgba,
    pub accent_hover: Rgba,
    pub accent_pressed: Rgba,
    pub on_accent: Rgba,
    /// The accent as ink on the theme's own surfaces: a small indicator, a
    /// mark, an outline, a caret, a link (`accent-text` in the token file).
    /// With an accent that is a light fill (Platinum Lilac, ADR-0106) this
    /// is the fill itself on dark and a deep shade of its hue on light,
    /// where the fill would not be seen.
    pub accent_text: Rgba,
    /// The soft selection: what a selected row lies on, with the text
    /// colours on it and a pill in [`Theme::accent_text`] beside it. As the
    /// Qt toolkit's `accent-soft`: the accent at 22 % over the surface on
    /// dark; on light the hue's shade 100 (Platinum Lilac for lilac), or
    /// the accent at 40 % over the surface for a hue without one. In a
    /// contrast theme the background (its selection is an outline).
    pub accent_soft: Rgba,
    pub focus: Rgba,
    pub success: Rgba,
    pub warning: Rgba,
    pub danger: Rgba,
    pub info: Rgba,
    /// The system colours of a contrast theme, when this is one (its roles
    /// above are made from them: see [`Theme::contrast`]).
    pub contrast: Option<Contrast>,
}

/// The system colours of a contrast theme (`contrast` in the token file).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Contrast {
    pub name: &'static str,
    pub background: Rgba,
    pub text: Rgba,
    pub hyperlink: Rgba,
    pub disabled_text: Rgba,
    pub selected_text: Rgba,
    pub selected_background: Rgba,
    pub button_text: Rgba,
    pub button_face: Rgba,
}

/// The contrast themes of the token file, in Settings' order.
pub const CONTRAST_THEMES: [&str; 4] = ["lagoon", "dune", "dusk", "starlight"];

/// The contrast every text of a contrast theme keeps (WCAG 2.1, 1.4.6).
pub const CONTRAST_TEXT: f32 = 7.0;

impl Theme {
    pub fn dark() -> &'static Theme {
        &tokens().dark
    }

    pub fn light() -> &'static Theme {
        &tokens().light
    }

    pub fn of(scheme: Scheme) -> &'static Theme {
        match scheme {
            Scheme::Dark => Theme::dark(),
            Scheme::Light => Theme::light(),
        }
    }

    fn of_tokens(tokens: &Tokens, scheme: Scheme) -> &Theme {
        match scheme {
            Scheme::Dark => &tokens.dark,
            Scheme::Light => &tokens.light,
        }
    }

    /// A contrast theme by name (one of [`CONTRAST_THEMES`]). Its roles are
    /// its system colours: surfaces are its background, all text its text
    /// (muted text its disabled text), outlines and focus its text, the
    /// accent its selected background with the selected text on it, and
    /// status colours its text or links, so nothing drawn is under 7:1.
    pub fn contrast(name: &str) -> Option<&'static Theme> {
        tokens().contrast.iter().find(|theme| theme.contrast.is_some_and(|c| c.name == name))
    }

    /// The theme the desktop's settings ask for: a contrast theme when one
    /// is chosen (`none` or an unknown name is none), else the scheme with
    /// its accent.
    pub fn chosen(scheme: Scheme, accent: &str, contrast: &str) -> &'static Theme {
        Theme::contrast(contrast).unwrap_or_else(|| Theme::accented(scheme, accent))
    }

    /// A one-pixel outline colour of this theme (see [`Tokens::stroke`]);
    /// in a contrast theme the text colour, opaque.
    pub fn stroke(&self, kind: &str) -> Rgba {
        match self.contrast {
            Some(c) => c.text,
            None => tokens().stroke(self.scheme, kind),
        }
    }

    /// A state layer of this theme (see [`Tokens::fill`]); in a contrast
    /// theme controls are the button face, and hover and pressed layers are
    /// not drawn (an outline in the selected background shows them).
    pub fn fill(&self, kind: &str) -> Rgba {
        match self.contrast {
            Some(c) if matches!(kind, "control" | "control-hover" | "control-pressed") => c.button_face,
            Some(_) => Rgba::TRANSPARENT,
            None => tokens().fill(self.scheme, kind),
        }
    }

    /// The colour of text on a standard button.
    pub fn button_text(&self) -> Rgba {
        self.contrast.map_or(self.text, |c| c.button_text)
    }

    /// Whether this is a contrast theme.
    pub fn is_contrast(&self) -> bool {
        self.contrast.is_some()
    }

    /// The theme of `scheme` with another hue of the palette as its accent
    /// (one of [`ACCENT_HUES`]; any other name gives the token file's own
    /// accent). The accent takes the same shades of the hue as the token
    /// file's accent takes of its own: the fill, its hover and pressed
    /// shades, the ink (`accent-text`) and, where the token file's focus
    /// ring is a shade of its accent, the focus ring. A fill is moved away
    /// from its ink just far enough for the ink to keep 4.5:1 on it, and
    /// the ink towards the text colour just far enough to keep 4.5:1 on the
    /// theme's surfaces.
    pub fn accented(scheme: Scheme, hue: &str) -> &'static Theme {
        tokens()
            .accented
            .iter()
            .find(|(name, _, _)| *name == hue)
            .map(|(_, dark, light)| match scheme {
                Scheme::Dark => dark,
                Scheme::Light => light,
            })
            .unwrap_or_else(|| Theme::of(scheme))
    }
}

/// The hues of the palette that can be the accent colour. The first is the
/// token file's own accent: lilac, the brand's Pastel Indigo as a fill with
/// Carbon Black on it (Platinum Lilac, ADR-0106).
pub const ACCENT_HUES: [&str; 10] = ["lilac", "green", "iris", "azure", "sky", "mint", "sun", "coral", "orchid", "slate"];

/// The contrast text on the accent keeps (WCAG 2.1, 1.4.3).
pub const TEXT_CONTRAST: f32 = 4.5;

/// `colour`, moved towards `towards` in steps of 5 % until it has
/// [`TEXT_CONTRAST`] against `other`; unchanged when it already has.
pub fn readable(colour: Rgba, other: Rgba, towards: Rgba) -> Rgba {
    readable_on(colour, &[other], towards)
}

/// `colour`, moved towards `towards` in steps of 5 % until it has
/// [`TEXT_CONTRAST`] against each of `others`; unchanged when it already
/// has.
pub fn readable_on(colour: Rgba, others: &[Rgba], towards: Rgba) -> Rgba {
    let holds = |c: Rgba| others.iter().all(|other| c.contrast(*other) >= TEXT_CONTRAST);
    if holds(colour) {
        return colour;
    }
    let mut candidate = colour;
    for step in 1..=20 {
        candidate = colour.mix(towards, step as f32 * 0.05);
        if holds(candidate) {
            break;
        }
    }
    candidate
}

/// Where a fill moves to give its ink more contrast: of the text colour
/// and the surface, the one further from that ink (the surface where the
/// ink is dark, as on the lilac accent of the light scheme; the text colour
/// on the dark one). As the Qt toolkit's `_off_ink`.
fn away_from(ink: Rgba, text: Rgba, surface: Rgba) -> Rgba {
    if text.contrast(ink) >= surface.contrast(ink) {
        text
    } else {
        surface
    }
}

/// How much of the accent lies over the surface in a soft selection, where
/// the hue has no shade of its own for it (dark, light): the toolkit's
/// `accent-soft`.
const ACCENT_SOFT: (f32, f32) = (0.22, 0.4);
/// How far the hover fill moves towards its ink for the pressed fill, the
/// same for every hue (the toolkit's `accent-pressed`): a pressed accent
/// stays a light fill, never a family's deep shade.
const ACCENT_PRESSED: f32 = 0.14;

/// The accent fills of a theme once its accent is known: the pressed fill
/// from the hover fill, and the soft selection (`light_soft`: the hue's own
/// shade for it on light, where it has one).
fn with_fills(mut theme: Theme, light_soft: Option<Rgba>) -> Theme {
    let off = away_from(theme.on_accent, theme.text, theme.surface);
    let hold = |fill: Rgba| readable(readable(fill, theme.on_accent, theme.accent), theme.on_accent, off);
    theme.accent_hover = hold(theme.accent_hover);
    theme.accent_pressed = hold(Rgba { a: 255, ..theme.accent_hover.mix(theme.on_accent, ACCENT_PRESSED) });
    theme.accent_soft = match (theme.scheme, light_soft) {
        (Scheme::Light, Some(shade)) => shade,
        (Scheme::Light, None) => Rgba { a: 255, ..theme.surface.mix(theme.accent, ACCENT_SOFT.1) },
        (Scheme::Dark, _) => Rgba { a: 255, ..theme.surface.mix(theme.accent, ACCENT_SOFT.0) },
    };
    theme
}

/// A translucent surface drawn from the blurred wallpaper under a tint.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Material {
    /// The tint colour (opaque).
    pub tint: Rgba,
    /// How much of the tint covers the blurred wallpaper (0.0 to 1.0).
    pub tint_opacity: f32,
    /// Blur radius of the wallpaper in logical pixels.
    pub blur: f32,
}

impl Material {
    /// The colour to use where no wallpaper is available.
    pub fn fallback(&self) -> Rgba {
        self.tint
    }
}

/// One step of the type ramp.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TypeStyle {
    pub size: f32,
    pub line_height: f32,
    pub weight: u16,
}

/// Shadow of one elevation level.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Elevation {
    pub blur: f32,
    pub y: f32,
    pub alpha: f32,
}

/// The parsed token file.
#[derive(Debug)]
pub struct Tokens {
    raw: Value,
    pub dark: Theme,
    pub light: Theme,
    /// The themes with another accent: (hue, dark, light).
    accented: Vec<(&'static str, Theme, Theme)>,
    /// The contrast themes, in the order of [`CONTRAST_THEMES`].
    contrast: Vec<Theme>,
    /// Corner radius of windows and cards (logical pixels).
    pub radius_window: f32,
    /// Corner radius of controls.
    pub radius_control: f32,
    /// Corner radius of cards and highlighted items.
    pub radius_card: f32,
    /// Corner radius of flyouts and menus.
    pub radius_flyout: f32,
    /// Corner radius of the large panels of the shell (Start, quick
    /// settings, the notification centre, the calendar).
    pub radius_panel: f32,
    /// The radius of a pill: buttons, toggles, chips (clamped to half the
    /// height of what is drawn).
    pub radius_pill: f32,
    /// Corner radius of tooltips.
    pub radius_tooltip: f32,
    /// The spacing grid unit.
    pub spacing: f32,
    pub motion_fast_ms: u32,
    pub motion_normal_ms: u32,
    pub motion_slow_ms: u32,
    /// UI font families, most preferred first.
    pub font_families: Vec<String>,
    pub display_family: String,
    /// The fixed type scale, smallest first.
    pub type_scale: Vec<f32>,
}

/// The compiled-in tokens. Panics only if `tokens.json` itself is malformed,
/// which the unit tests of this crate catch at build time.
pub fn tokens() -> &'static Tokens {
    static TOKENS: OnceLock<Tokens> = OnceLock::new();
    TOKENS.get_or_init(|| Tokens::parse(TOKENS_JSON).expect("desktop/ui/tokens.json is valid"))
}

impl Tokens {
    fn parse(text: &str) -> Result<Self, String> {
        let raw: Value = serde_json::from_str(text).map_err(|e| e.to_string())?;
        let number = |path: &[&str]| -> Result<f64, String> {
            let mut v = &raw;
            for key in path {
                v = v.get(key).ok_or_else(|| format!("missing {}", path.join(".")))?;
            }
            v.as_f64().ok_or_else(|| format!("{} is not a number", path.join(".")))
        };
        let theme = |scheme: Scheme| -> Result<Theme, String> {
            let get = |name: &str| -> Result<Rgba, String> {
                let reference = raw["semantic"][scheme.key()][name]
                    .as_str()
                    .ok_or_else(|| format!("missing semantic.{}.{name}", scheme.key()))?;
                resolve(&raw, reference).ok_or_else(|| format!("unknown colour {reference}"))
            };
            Ok(Theme {
                scheme,
                background: get("background")?,
                surface: get("surface")?,
                surface_raised: get("surface-raised")?,
                surface_hover: get("surface-hover")?,
                chrome: get("chrome")?,
                border: get("border")?,
                text: get("text")?,
                text_secondary: get("text-secondary")?,
                text_muted: get("text-muted")?,
                accent: get("accent")?,
                accent_hover: get("accent-hover")?,
                accent_pressed: get("accent-pressed")?,
                on_accent: get("on-accent")?,
                // A token file without the role draws its marks in the
                // accent itself, as every palette before Platinum Lilac.
                accent_text: get("accent-text").or_else(|_| get("accent"))?,
                // Made in `with_fills`.
                accent_soft: get("surface")?,
                focus: get("focus")?,
                success: get("success")?,
                warning: get("warning")?,
                danger: get("danger")?,
                info: get("info")?,
                contrast: None,
            })
        };
        let contrast = |name: &'static str| -> Result<Theme, String> {
            let get = |key: &str| -> Result<Rgba, String> {
                raw["contrast"][name][key]
                    .as_str()
                    .and_then(Rgba::from_hex)
                    .ok_or_else(|| format!("missing or bad contrast.{name}.{key}"))
            };
            let c = Contrast {
                name,
                background: get("background")?,
                text: get("text")?,
                hyperlink: get("hyperlink")?,
                disabled_text: get("disabled-text")?,
                selected_text: get("selected-text")?,
                selected_background: get("selected-background")?,
                button_text: get("button-text")?,
                button_face: get("button-face")?,
            };
            let scheme = match raw["contrast"][name]["scheme"].as_str() {
                Some("light") => Scheme::Light,
                Some("dark") => Scheme::Dark,
                _ => return Err(format!("contrast.{name}.scheme is neither light nor dark")),
            };
            Ok(Theme {
                scheme,
                background: c.background,
                surface: c.background,
                surface_raised: c.background,
                surface_hover: c.background,
                chrome: c.background,
                border: c.text,
                text: c.text,
                text_secondary: c.text,
                text_muted: c.disabled_text,
                accent: c.selected_background,
                accent_hover: c.selected_background,
                accent_pressed: c.selected_background,
                on_accent: c.selected_text,
                accent_text: c.selected_background,
                accent_soft: c.background,
                focus: c.text,
                success: c.text,
                warning: c.text,
                danger: c.text,
                info: c.hyperlink,
                contrast: Some(c),
            })
        };
        let strings = |v: &Value| -> Vec<String> {
            v.as_array()
                .map(|a| a.iter().filter_map(|s| s.as_str().map(str::to_owned)).collect())
                .unwrap_or_default()
        };
        // The shade 100 of a hue, where its family has one: its own soft
        // selection on light (Platinum Lilac is lilac's).
        let shade_100 = |hue: &str| resolve(&raw, &format!("{hue}.100"));
        let own_hue = |scheme: Scheme| raw["semantic"][scheme.key()]["accent"].as_str().and_then(|r| r.split_once('.')).map(|(family, _)| family.to_owned());
        let based = |scheme: Scheme| -> Result<Theme, String> { Ok(with_fills(theme(scheme)?, own_hue(scheme).and_then(|hue| shade_100(&hue)))) };
        let (dark, light) = (based(Scheme::Dark)?, based(Scheme::Light)?);
        let contrast = CONTRAST_THEMES.iter().map(|name| contrast(name)).collect::<Result<Vec<_>, String>>()?;
        let accented = |base: &Theme, hue: &str| -> Option<Theme> {
            let reference = |role: &str| raw["semantic"][base.scheme.key()][role].as_str().and_then(|r| r.split_once('.'));
            let shade = |role: &str| -> Option<Rgba> {
                let (_, shade) = reference(role)?;
                resolve(&raw, &format!("{hue}.{shade}"))
            };
            let fill = |role: &str| Some(readable(shade(role)?, base.on_accent, away_from(base.on_accent, base.text, base.surface)));
            let surfaces = [base.background, base.surface, base.surface_raised, base.chrome];
            let ink = |role: &str| Some(readable_on(shade(role)?, &surfaces, base.text));
            // The focus ring follows the accent where the token file's own
            // is a shade of its accent, and stays the file's otherwise.
            let own = reference("accent").map(|(family, _)| family);
            let focus_follows = own.is_some() && reference("focus").map(|(family, _)| family) == own;
            let accented = Theme {
                accent: fill("accent")?,
                accent_hover: shade("accent-hover")?,
                accent_text: if reference("accent-text").is_some() { ink("accent-text")? } else { fill("accent")? },
                focus: if focus_follows { ink("focus")? } else { base.focus },
                ..*base
            };
            Some(with_fills(accented, shade_100(hue)))
        };
        let accented = ACCENT_HUES
            .iter()
            .map(|hue| Ok((*hue, accented(&dark, hue).ok_or(format!("no accent shades of {hue}"))?, accented(&light, hue).ok_or(format!("no accent shades of {hue}"))?)))
            .collect::<Result<Vec<_>, String>>()?;
        Ok(Self {
            dark,
            light,
            accented,
            contrast,
            radius_window: number(&["radius", "window"])? as f32,
            radius_control: number(&["radius", "control"])? as f32,
            radius_card: number(&["radius", "card"])? as f32,
            radius_flyout: number(&["radius", "flyout"])? as f32,
            radius_panel: number(&["radius", "panel"]).or_else(|_| number(&["radius", "flyout"]))? as f32,
            radius_pill: number(&["radius", "pill"]).unwrap_or(999.0) as f32,
            radius_tooltip: number(&["radius", "tooltip"])? as f32,
            spacing: number(&["spacing", "unit"])? as f32,
            motion_fast_ms: number(&["motion", "fast-ms"])? as u32,
            motion_normal_ms: number(&["motion", "normal-ms"])? as u32,
            motion_slow_ms: number(&["motion", "slow-ms"])? as u32,
            font_families: strings(&raw["type"]["family"]),
            display_family: raw["type"]["display-family"].as_str().unwrap_or("Inter").to_owned(),
            type_scale: raw["type"]["scale"]
                .as_array()
                .map(|a| a.iter().filter_map(Value::as_f64).map(|v| v as f32).collect())
                .unwrap_or_default(),
            raw,
        })
    }

    /// A palette colour by reference: `"iris.500"`, `"white"` or `"#RRGGBB"`.
    pub fn color(&self, reference: &str) -> Option<Rgba> {
        resolve(&self.raw, reference)
    }

    /// The shadow of an elevation level (`desktop`, `window`, `flyout`, `dialog`).
    pub fn elevation(&self, level: &str) -> Elevation {
        let e = &self.raw["elevation"][level];
        Elevation {
            blur: e["blur"].as_f64().unwrap_or(0.0) as f32,
            y: e["y"].as_f64().unwrap_or(0.0) as f32,
            alpha: e["alpha"].as_f64().unwrap_or(0.0) as f32,
        }
    }

    /// A one-pixel outline colour: `control`, `surface`, `divider` or
    /// `window`. Translucent, to be drawn over the surface it outlines.
    pub fn stroke(&self, scheme: Scheme, kind: &str) -> Rgba {
        self.layer("stroke", scheme, kind)
    }

    /// A state layer of a control: `control`, `control-hover`,
    /// `control-pressed`, `subtle-hover`, `subtle-pressed` or `disabled`.
    /// Translucent, to be drawn over the surface the control sits on.
    pub fn fill(&self, scheme: Scheme, kind: &str) -> Rgba {
        self.layer("fill", scheme, kind)
    }

    fn layer(&self, group: &str, scheme: Scheme, kind: &str) -> Rgba {
        let values = &self.raw[group][scheme.key()];
        let color = values["color"].as_str().and_then(|r| self.color(r)).unwrap_or(Rgba::WHITE);
        color.alpha(values[kind].as_f64().unwrap_or(0.0) as f32)
    }

    /// A material: `mica`, `acrylic`, `chrome` or `smoke`.
    pub fn material(&self, scheme: Scheme, name: &str) -> Material {
        let m = &self.raw["material"][name];
        let theme = Theme::of_tokens(self, scheme);
        let tint = match m["tint"].as_str() {
            Some("@background") => theme.background,
            Some("@surface") => theme.surface,
            Some("@surface-raised") => theme.surface_raised,
            Some("@chrome") => theme.chrome,
            Some(reference) => self.color(reference).unwrap_or(theme.background),
            None => theme.background,
        };
        Material {
            tint,
            tint_opacity: m["tint-opacity"].as_f64().unwrap_or(1.0) as f32,
            blur: m["blur"].as_f64().unwrap_or(0.0) as f32,
        }
    }

    /// A number of `material.glass` (see [`crate::glass`]): the scheme's
    /// own value (`dark` or `light` table) where it has one, else the
    /// shared one; `None` when the token file has neither.
    pub fn glass_number(&self, scheme: Scheme, key: &str) -> Option<f32> {
        let glass = &self.raw["material"]["glass"];
        glass[scheme.key()][key].as_f64().or_else(|| glass[key].as_f64()).map(|v| v as f32)
    }

    /// A tint of `material.glass` (`tint`, `card-tint`, ...): a role of the
    /// theme (`@background`, `@surface`, `@chrome`, ...) or a palette colour.
    pub fn glass_tint(&self, theme: &Theme, key: &str) -> Option<Rgba> {
        Some(match self.raw["material"]["glass"][key].as_str()? {
            "@background" => theme.background,
            "@surface" => theme.surface,
            "@surface-raised" => theme.surface_raised,
            "@chrome" => theme.chrome,
            reference => self.color(reference)?,
        })
    }

    /// A fixed size of the shell or the window frames (`shell` section),
    /// in logical pixels: `taskbar-height`, `titlebar-height`, ...
    pub fn shell(&self, key: &str) -> f32 {
        self.raw["shell"][key].as_f64().unwrap_or(0.0) as f32
    }

    /// A `[width, height]` size of the `shell` section: `caption-button`,
    /// `taskbar-indicator`, ...
    pub fn shell_size(&self, key: &str) -> (f32, f32) {
        let v = &self.raw["shell"][key];
        (v[0].as_f64().unwrap_or(0.0) as f32, v[1].as_f64().unwrap_or(0.0) as f32)
    }

    /// A colour of the `shell` section (`caption-close-hover`, ...).
    pub fn shell_color(&self, key: &str) -> Rgba {
        self.raw["shell"][key].as_str().and_then(|r| self.color(r)).unwrap_or(Rgba::BLACK)
    }

    /// A step of the type ramp: `caption`, `body`, `body-strong`,
    /// `body-large`, `subtitle`, `title` or `title-large`.
    pub fn type_style(&self, name: &str) -> TypeStyle {
        let v = &self.raw["type"]["ramp"][name];
        TypeStyle {
            size: v[0].as_f64().unwrap_or(14.0) as f32,
            line_height: v[1].as_f64().unwrap_or(20.0) as f32,
            weight: v[2].as_u64().unwrap_or(400) as u16,
        }
    }

    /// The control points of a motion curve: `decelerate` (things that
    /// enter), `accelerate` (things that leave) or `standard`.
    pub fn curve(&self, name: &str) -> [f32; 4] {
        let v = &self.raw["motion"]["curves"][name];
        let at = |i: usize| v[i].as_f64().unwrap_or(if i == 3 { 1.0 } else { 0.0 }) as f32;
        [at(0), at(1), at(2), at(3)]
    }

    /// The colours of one of the icon pack's materials (`icon.materials`:
    /// `lilac`, `silver`, `carbon`, `white`): its lit top, its own colour,
    /// the glyph drawn on it and its accent. The shell and the compositor
    /// draw icons from the pack's files and nothing from these; this is the
    /// one reader of the `icon` section in Rust, and it reads no key of the
    /// hue families the pack had before Platinum Lilac (`icon.hues`).
    pub fn icon_material(&self, material: &str) -> Option<[Rgba; 4]> {
        let m = &self.raw["icon"]["materials"][material];
        let get = |k: &str| m[k].as_str().and_then(|r| self.color(r));
        Some([get("from")?, get("to")?, get("glyph")?, get("accent")?])
    }
}

fn resolve(raw: &Value, reference: &str) -> Option<Rgba> {
    if reference.starts_with('#') {
        return Rgba::from_hex(reference);
    }
    let colors = &raw["color"];
    let value = match reference.split_once('.') {
        Some((family, shade)) => &colors[family][shade],
        None => &colors[reference],
    };
    Rgba::from_hex(value.as_str()?)
}

/// A CSS-style cubic Bézier easing: the curve through (0,0), (x1,y1),
/// (x2,y2) and (1,1), evaluated at time `t` (0.0 to 1.0).
pub fn cubic_bezier(points: [f32; 4], t: f32) -> f32 {
    let [x1, y1, x2, y2] = points;
    let t = t.clamp(0.0, 1.0);
    let bezier = |a: f32, b: f32, s: f32| {
        let inv = 1.0 - s;
        3.0 * inv * inv * s * a + 3.0 * inv * s * s * b + s * s * s
    };
    // Solve x(s) = t by bisection: x is monotonic for x1, x2 in 0..=1.
    let (mut lo, mut hi) = (0.0f32, 1.0f32);
    for _ in 0..24 {
        let mid = (lo + hi) / 2.0;
        if bezier(x1, x2, mid) < t {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    bezier(y1, y2, (lo + hi) / 2.0)
}

/// Ease-out cubic, the Boswas UI motion curve (`t` from 0.0 to 1.0).
pub fn ease_out_cubic(t: f32) -> f32 {
    let t = 1.0 - t.clamp(0.0, 1.0);
    1.0 - t * t * t
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn token_file_parses_and_resolves() {
        let t = tokens();
        assert_eq!(t.color("iris.500"), Rgba::from_hex("#7C5CFF"));
        assert_eq!(t.color("white"), Some(Rgba::WHITE));
        assert_eq!(t.color("nope.500"), None);
        // NEW ERA: nothing is square; overlays are rounder than controls.
        assert_eq!(t.radius_window, 12.0);
        assert_eq!(t.radius_control, 8.0);
        assert_eq!((t.radius_flyout, t.radius_panel), (16.0, 20.0));
        assert!(t.radius_pill >= 999.0);
        // Platinum Lilac (ADR-0106): the palette sheet's eleven colours.
        let hex = |reference: &str| t.color(reference).unwrap_or_else(|| panic!("{reference} is in the token file"));
        assert_eq!((hex("lilac.50"), hex("lilac.100"), hex("lilac.300")), (Rgba::rgb(0xF2, 0xEA, 0xFF), Rgba::rgb(0xE8, 0xDA, 0xFE), Rgba::rgb(0xC6, 0xA1, 0xFF)));
        let (dark, light) = (Theme::dark(), Theme::light());
        assert_eq!((dark.background, dark.surface, dark.text), (Rgba::rgb(0x0C, 0x0C, 0x0E), Rgba::rgb(0x17, 0x17, 0x19), Rgba::rgb(0xFA, 0xFA, 0xFA)), "Onyx: Obsidian, Graphite, Pearl White");
        assert_eq!((light.background, light.surface, light.text), (Rgba::rgb(0xFA, 0xF9, 0xFC), Rgba::WHITE, Rgba::rgb(0x18, 0x18, 0x1B)), "Light: Frost White, Pure White, Carbon Black");
        for theme in [dark, light] {
            assert_eq!((theme.accent, theme.on_accent), (hex("lilac.300"), Rgba::rgb(0x18, 0x18, 0x1B)), "the accent is Pastel Indigo with Carbon Black on it, in both schemes");
        }
        assert_eq!((dark.accent_text, light.accent_text), (hex("lilac.300"), hex("lilac.700")), "lilac as ink");
        assert_eq!(t.spacing, 4.0);
        assert_eq!(t.type_scale, vec![12.0, 14.0, 16.0, 20.0, 28.0, 40.0]);
        // Motion is short: what leaves is the fastest, what travels far the
        // slowest, and nothing takes longer than a quarter of a second.
        assert!((100..=240).contains(&t.motion_fast_ms) && (100..=240).contains(&t.motion_slow_ms));
        assert!(t.motion_fast_ms < t.motion_normal_ms && t.motion_normal_ms < t.motion_slow_ms);
        assert_eq!(t.display_family, "Inter", "the display face is Inter (no Orbitron)");
        // The icon pack's four materials (ADR-0106).
        for material in ["lilac", "silver", "carbon", "white"] {
            assert!(t.icon_material(material).is_some(), "{material}");
        }
        assert_eq!(t.icon_material("lilac").map(|m| m[1]), Some(hex("lilac.300")), "the lilac material is Pastel Indigo");
        assert!(t.icon_material("green").is_none());
        assert!(!t.font_families.is_empty());
    }

    #[test]
    fn fluent_layers_materials_and_geometry_resolve() {
        let t = tokens();
        for scheme in [Scheme::Dark, Scheme::Light] {
            for kind in ["control", "surface", "divider", "window"] {
                let stroke = t.stroke(scheme, kind);
                assert!(stroke.a > 0 && stroke.a < 80, "{scheme:?} stroke {kind}: {stroke:?}");
            }
            for kind in ["control", "control-hover", "control-pressed", "subtle-hover", "subtle-pressed", "disabled"] {
                assert!(t.fill(scheme, kind).a > 0, "{scheme:?} fill {kind}");
            }
            for name in ["mica", "acrylic", "chrome", "smoke"] {
                let m = t.material(scheme, name);
                assert_eq!(m.tint.a, 255, "{name}");
                assert!(m.tint_opacity > 0.0 && m.tint_opacity <= 1.0, "{name}");
            }
            assert_eq!(t.material(scheme, "mica").tint, Theme::of(scheme).background);
            assert_eq!(t.material(scheme, "chrome").tint, Theme::of(scheme).chrome);
        }
        assert_eq!(t.shell("taskbar-height"), 48.0);
        assert_eq!(t.shell("titlebar-height"), 32.0);
        assert_eq!(t.shell_size("caption-button"), (46.0, 32.0));
        assert_eq!(t.shell_color("caption-close-hover"), Rgba::rgb(0xC4, 0x2B, 0x1C));
        assert!(t.radius_control < t.radius_card && t.radius_window <= t.radius_flyout && t.radius_flyout <= t.radius_panel);
        assert_eq!(t.type_style("body"), TypeStyle { size: 14.0, line_height: 20.0, weight: 400 });
        assert_eq!(t.type_style("subtitle").weight, 600);
    }

    #[test]
    fn bezier_curves_run_from_zero_to_one() {
        for name in ["decelerate", "accelerate", "standard"] {
            let curve = tokens().curve(name);
            assert!(cubic_bezier(curve, 0.0).abs() < 0.01, "{name}");
            assert!((cubic_bezier(curve, 1.0) - 1.0).abs() < 0.01, "{name}");
            let mut last = -0.01;
            for i in 0..=50 {
                let v = cubic_bezier(curve, i as f32 / 50.0);
                assert!(v >= last - 0.001, "{name} is monotonic");
                last = v;
            }
        }
        // Things that enter move fast first; things that leave move fast last.
        assert!(cubic_bezier(tokens().curve("decelerate"), 0.3) > 0.6);
        assert!(cubic_bezier(tokens().curve("accelerate"), 0.5) < 0.3);
        // Nothing overshoots or bounces: no curve leaves the range it runs
        // through, at any moment.
        for name in ["decelerate", "accelerate", "standard"] {
            let [x1, y1, x2, y2] = tokens().curve(name);
            assert!([x1, y1, x2, y2].iter().all(|v| (0.0..=1.0).contains(v)), "{name}: control points within the unit square");
            for i in 0..=200 {
                let v = cubic_bezier(tokens().curve(name), i as f32 / 200.0);
                assert!((-0.001..=1.001).contains(&v), "{name} at {i}: {v}");
            }
        }
    }

    #[test]
    fn retired_teal_is_not_in_the_palette() {
        let lower = TOKENS_JSON.to_ascii_lowercase();
        assert!(!lower.contains("#17c6c0") && !lower.contains("#2ed3cd"));
    }

    #[test]
    fn text_meets_wcag_aa_in_both_schemes() {
        for theme in [Theme::dark(), Theme::light()] {
            for surface in [theme.background, theme.surface, theme.surface_raised] {
                assert!(theme.text.contrast(surface) >= 7.0, "{theme:?}");
                assert!(theme.text_secondary.contrast(surface) >= 4.5, "{theme:?}");
                assert!(theme.text_muted.contrast(surface) >= 4.5, "{theme:?}");
            }
            // The accent is a fill: its ink keeps 4.5:1 on it at rest,
            // under the pointer and pressed. The accent as ink keeps 4.5:1
            // on every surface, and the focus ring 3:1.
            for fill in [theme.accent, theme.accent_hover, theme.accent_pressed] {
                assert!(theme.on_accent.contrast(fill) >= TEXT_CONTRAST, "{theme:?}");
            }
            for surface in [theme.background, theme.surface, theme.surface_raised, theme.chrome] {
                assert!(theme.accent_text.contrast(surface) >= TEXT_CONTRAST, "{theme:?}");
                assert!(theme.focus.contrast(surface) >= 3.0, "{theme:?}");
            }
        }
    }

    #[test]
    fn every_accent_keeps_the_contrast_rules() {
        assert_eq!(ACCENT_HUES[0], "lilac", "lilac is the first accent and the default");
        assert!(ACCENT_HUES.contains(&"green"), "green stays selectable");
        for scheme in [Scheme::Dark, Scheme::Light] {
            assert_eq!(Theme::accented(scheme, "lilac"), Theme::of(scheme), "the default hue is the token file's accent");
            assert_eq!(Theme::accented(scheme, "teal"), Theme::of(scheme), "an unknown hue is the default");
            let mut accents = Vec::new();
            for hue in ACCENT_HUES {
                let theme = Theme::accented(scheme, hue);
                assert_eq!(theme.scheme, scheme);
                // A fill with its ink on it: at rest, under the pointer, pressed.
                for (state, fill) in [("rest", theme.accent), ("hover", theme.accent_hover), ("pressed", theme.accent_pressed)] {
                    assert!(theme.on_accent.contrast(fill) >= TEXT_CONTRAST, "{scheme:?} {hue} {state}: ink on the accent {:.2}", theme.on_accent.contrast(fill));
                }
                // As ink on the theme's own surfaces: a mark, an outline, a link.
                for surface in [theme.background, theme.surface, theme.surface_raised, theme.chrome] {
                    assert!(theme.accent_text.contrast(surface) >= TEXT_CONTRAST, "{scheme:?} {hue}: the accent as ink {:.2}", theme.accent_text.contrast(surface));
                    assert!(theme.focus.contrast(surface) >= 3.0, "{scheme:?} {hue}: the focus ring");
                }
                assert_eq!((theme.text, theme.background, theme.on_accent), (Theme::of(scheme).text, Theme::of(scheme).background, Theme::of(scheme).on_accent));
                assert!(!accents.contains(&theme.accent), "{hue} has a colour of its own");
                accents.push(theme.accent);
            }
        }
        // Every accent is what lilac is: a light fill in both schemes, and
        // a deep ink of its hue on light.
        let t = tokens();
        assert_eq!(Some(Theme::accented(Scheme::Dark, "azure").accent), t.color("azure.300"));
        assert_eq!(Some(Theme::accented(Scheme::Light, "azure").accent), t.color("azure.300"));
        assert_eq!(Some(Theme::accented(Scheme::Light, "azure").accent_text), t.color("azure.700"));
        assert_eq!(Theme::accented(Scheme::Dark, "azure").accent_text, Theme::accented(Scheme::Dark, "azure").accent);
        // The focus ring follows the accent, as the token file's own does.
        assert_eq!(Theme::dark().focus, Theme::dark().accent_text);
        assert_eq!(Theme::accented(Scheme::Light, "mint").focus, Theme::accented(Scheme::Light, "mint").accent_text);
        // A shade that needs it is moved just far enough, no further: a
        // fill away from its ink, an ink towards the text colour.
        let grey = Rgba::rgb(0x80, 0x80, 0x80);
        let ink = Rgba::rgb(0x18, 0x18, 0x1B);
        let moved = readable(grey, ink, away_from(ink, ink, Rgba::WHITE));
        assert!(moved.luminance() > grey.luminance() && ink.contrast(moved) >= TEXT_CONTRAST && ink.contrast(moved) < TEXT_CONTRAST + 0.8);
        assert_eq!(away_from(Rgba::WHITE, Rgba::WHITE, Rgba::BLACK), Rgba::BLACK);
        // A pressed accent stays a light fill: the hover fill a little
        // towards its ink, for every hue (green's shade 500 is a deep
        // green; no fill is drawn with it).
        for scheme in [Scheme::Dark, Scheme::Light] {
            for hue in ACCENT_HUES {
                let theme = Theme::accented(scheme, hue);
                assert!(theme.accent_pressed.luminance() < theme.accent_hover.luminance() + 1e-4, "{scheme:?} {hue}: pressed is the deeper");
                assert!(theme.accent_pressed.luminance() > 0.18, "{scheme:?} {hue}: and still a light fill: {:?}", theme.accent_pressed);
            }
        }
        // The hover fill is the family's shade 400 and the pressed fill
        // that with 14 % of the ink over it, as the Qt toolkit computes
        // them (only slate needs moving to keep its ink at 4.5:1): the
        // same colours in the shell and in the applications.
        let pressed = [
            ("lilac", "#9B78D9"),
            ("green", "#43C272"),
            ("iris", "#897ADF"),
            ("azure", "#5290DF"),
            ("sky", "#4EAFD4"),
            ("mint", "#3FB98D"),
            ("sun", "#DFAA48"),
            ("coral", "#DF6A79"),
            ("orchid", "#C66FBE"),
        ];
        for scheme in [Scheme::Dark, Scheme::Light] {
            for (hue, hex) in pressed {
                let theme = Theme::accented(scheme, hue);
                assert_eq!(Some(theme.accent_hover), t.color(&format!("{hue}.400")), "{scheme:?} {hue}: the hover fill");
                assert_eq!(Some(theme.accent_pressed), Rgba::from_hex(hex), "{scheme:?} {hue}: the pressed fill");
            }
            let slate = Theme::accented(scheme, "slate");
            assert_ne!(Some(slate.accent_hover), t.color("slate.400"), "slate's hover fill is moved towards its accent");
            assert!(slate.on_accent.contrast(slate.accent_hover) >= TEXT_CONTRAST && slate.on_accent.contrast(slate.accent_pressed) >= TEXT_CONTRAST);
            assert_eq!(Theme::of(scheme).accent_pressed, Rgba::rgb(0x9B, 0x78, 0xD9), "the token file's own accent too: never lilac.500");
        }
        // The soft selection: Platinum Lilac on light, the accent at 22 %
        // over the surface on dark; the text colours read on it and its
        // pill (the accent's ink) is seen on it.
        assert_eq!(Some(Theme::light().accent_soft), t.color("lilac.100"));
        assert_eq!(Theme::dark().accent_soft, Rgba { a: 255, ..Theme::dark().surface.mix(Theme::dark().accent, 0.22) });
        assert_eq!(Theme::accented(Scheme::Light, "green").accent_soft, Rgba { a: 255, ..Theme::light().surface.mix(Theme::accented(Scheme::Light, "green").accent, 0.4) }, "a hue without a shade 100");
        for scheme in [Scheme::Dark, Scheme::Light] {
            for hue in ACCENT_HUES {
                let theme = Theme::accented(scheme, hue);
                assert!(theme.text.contrast(theme.accent_soft) >= 7.0 && theme.text_secondary.contrast(theme.accent_soft) >= TEXT_CONTRAST, "{scheme:?} {hue}");
                assert!(theme.accent_text.contrast(theme.accent_soft) >= 3.0, "{scheme:?} {hue}: the pill on the soft fill {:.2}", theme.accent_text.contrast(theme.accent_soft));
            }
        }
        assert_eq!(readable_on(ink, &[Rgba::WHITE, grey.mix(Rgba::WHITE, 0.6)], Rgba::BLACK), ink, "unchanged when it already holds");
    }

    #[test]
    fn contrast_themes_keep_every_text_at_seven_to_one() {
        for name in CONTRAST_THEMES {
            let theme = Theme::contrast(name).unwrap_or_else(|| panic!("{name} is in the token file"));
            let c = theme.contrast.expect("a contrast theme has its system colours");
            assert_eq!(c.name, name);
            assert!(theme.is_contrast());
            let pairs = [
                ("text", c.text, c.background),
                ("hyperlink", c.hyperlink, c.background),
                ("disabled text", c.disabled_text, c.background),
                ("selected text", c.selected_text, c.selected_background),
                ("button text", c.button_text, c.button_face),
                ("button text on the background", c.button_text, c.background),
            ];
            for (what, fg, bg) in pairs {
                assert!(fg.contrast(bg) >= CONTRAST_TEXT, "{name}: {what} {:.2}", fg.contrast(bg));
            }
            // What the shell and the compositor draw with the theme's roles.
            for surface in [theme.background, theme.surface, theme.surface_raised, theme.chrome] {
                for text in [theme.text, theme.text_secondary, theme.text_muted, theme.info, theme.danger] {
                    assert!(text.contrast(surface) >= CONTRAST_TEXT, "{name}");
                }
                assert!(theme.focus.contrast(surface) >= 3.0, "{name}: the focus rectangle is visible");
                assert!(theme.accent.contrast(surface) >= 3.0, "{name}: selection and hover are visible");
                assert!(theme.stroke("control").contrast(surface) >= 3.0, "{name}: outlines are visible");
            }
            assert!(theme.on_accent.contrast(theme.accent) >= CONTRAST_TEXT, "{name}: text on the accent");
            assert_eq!(theme.accent_text, c.selected_background, "{name}: marks stay the selected background");
            assert_eq!(theme.accent_soft, c.background, "{name}: a selection is an outline, not a fill");
            assert_eq!(theme.stroke("divider").a, 255, "{name}: outlines are opaque");
            assert_eq!(theme.fill("subtle-hover").a, 0, "{name}: no translucent hover layer");
            assert_eq!(theme.fill("control"), c.button_face);
            assert_eq!(theme.button_text(), c.button_text);
        }
        assert_eq!(Theme::contrast("none"), None);
        assert_eq!(Theme::chosen(Scheme::Light, "mint", "none"), Theme::accented(Scheme::Light, "mint"));
        assert_eq!(Theme::chosen(Scheme::Light, "mint", "starlight"), Theme::contrast("starlight").unwrap());
        assert_eq!(Theme::contrast("dune").map(|t| t.scheme), Some(Scheme::Light));
        assert!(!Theme::dark().is_contrast());
        assert_eq!(Theme::dark().stroke("control"), tokens().stroke(Scheme::Dark, "control"));
        assert_eq!(Theme::light().fill("subtle-hover"), tokens().fill(Scheme::Light, "subtle-hover"));
    }

    #[test]
    fn hex_parsing_rejects_bad_input() {
        assert_eq!(Rgba::from_hex("#0B0A12"), Some(Rgba::rgb(0x0B, 0x0A, 0x12)));
        assert_eq!(Rgba::from_hex("#0B0A1280"), Some(Rgba::rgba(0x0B, 0x0A, 0x12, 0x80)));
        for bad in ["", "#", "0B0A12", "#0B0A1", "#GGGGGG", "#ééé"] {
            assert_eq!(Rgba::from_hex(bad), None, "{bad}");
        }
    }

    #[test]
    fn easing_is_monotonic_and_bounded() {
        assert_eq!(ease_out_cubic(0.0), 0.0);
        assert_eq!(ease_out_cubic(1.0), 1.0);
        let mut last = 0.0;
        for i in 0..=100 {
            let v = ease_out_cubic(i as f32 / 100.0);
            assert!(v >= last);
            last = v;
        }
    }
}
