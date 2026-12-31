//! The desktop background.
//!
//! With no wallpaper set, the background is the system's default
//! wallpaper (ADR-0106): the default look's picture, which
//! `desktop/presets/install.sh` installs under the name "Boswas", one for
//! the dark scheme and one for the light one ([`default_picture`]); the
//! lock screen and the sign-in screen show the dark one in both schemes.
//! Where that file is not there (a test machine, a broken installation)
//! the shell draws a fallback itself: plain and quiet, in the brand's
//! colours (Obsidian with a soft glow of deep lilac in the dark scheme,
//! Frost White with a mist of Platinum Lilac in the light one), and
//! nothing on it. The fallback decodes no file, is exact at every
//! resolution and is rendered once per output size. A picture somebody
//! chose replaces either when `[appearance] wallpaper`
//! is set in the compositor configuration (a desktop preset writes it to
//! `~/.config/boswas/appearance.toml`); the compositor passes the path on.

use std::path::{Path, PathBuf};

use boswas_ui::{tokens, Canvas, Rgba, Theme};
use tiny_skia::Pixmap;

/// A soft light: `color` at full `strength` in the centre, fading to
/// nothing at `radius` (all in device pixels).
struct Glow {
    x: f32,
    y: f32,
    radius: f32,
    color: [f32; 3],
    strength: f32,
}

/// Interleaved gradient noise in [0, 1): a cheap, even dither pattern.
fn dither(x: u32, y: u32) -> f32 {
    let v = 0.067_110_56 * x as f32 + 0.005_837_15 * y as f32;
    fract(52.982_918 * fract(v))
}

/// `v.fract()` for `v` from 0 to 2^31, without a call into the C library
/// (on processors without a rounding instruction `fract` is one); the
/// result is the same.
fn fract(v: f32) -> f32 {
    v - v as i32 as f32
}

/// `v.round()` (halves away from zero) for `v` from -2^31 to 2^31, without
/// a call into the C library; the result is the same.
fn round(v: f32) -> f32 {
    let t = v as i32 as f32;
    match v - t {
        f if f >= 0.5 => t + 1.0,
        f if f <= -0.5 => t - 1.0,
        _ => t,
    }
}

/// Pixels below which the background is drawn on one thread.
const THREADED_PIXELS: u32 = 512 * 512;

/// Where the second, softer glow of the default background is centred, as
/// fractions of the output's width and height: on the right, so that the
/// left stays calm for desktop icons and windows (the geometry of the
/// desktop presets).
pub const FOCUS: (f32, f32) = (0.74, 0.42);

/// The base colour and the four glows of the default background on a
/// canvas of `w` x `h` device pixels: the scheme's background (Obsidian,
/// Frost White) lit by the brand's lilacs, a deep lilac rising from the
/// lower left and a softer one on the right, and a lift of Gunmetal (white
/// in light) in the upper right for depth. Every colour is a shade of the
/// token file; no hue but lilac.
fn glows(theme: &Theme, w: f32, h: f32) -> ([Glow; 4], [f32; 3]) {
    let t = tokens();
    let unit = w.max(h);
    let rgb = |c: Rgba| [f32::from(c.r), f32::from(c.g), f32::from(c.b)];
    let color = |reference: &str| rgb(t.color(reference).unwrap_or(theme.accent));
    let (fx, fy) = (w * FOCUS.0, h * FOCUS.1);
    if theme.scheme == boswas_ui::Scheme::Dark {
        let glows = [
            Glow { x: w * 0.08, y: h * 1.1, radius: unit * 0.7, color: color("lilac.900"), strength: 0.62 },
            Glow { x: w * 0.98, y: h * -0.16, radius: unit * 0.56, color: rgb(theme.surface_raised), strength: 0.5 },
            Glow { x: fx, y: fy, radius: unit * 0.4, color: color("lilac.800"), strength: 0.16 },
            Glow { x: fx, y: fy, radius: unit * 0.16, color: color("lilac.700"), strength: 0.05 },
        ];
        (glows, rgb(theme.background))
    } else {
        let glows = [
            Glow { x: w * 0.08, y: h * 1.1, radius: unit * 0.7, color: color("lilac.200"), strength: 0.5 },
            Glow { x: w * 0.98, y: h * -0.16, radius: unit * 0.56, color: color("white"), strength: 0.8 },
            Glow { x: fx, y: fy, radius: unit * 0.36, color: color("lilac.100"), strength: 0.5 },
            Glow { x: fx, y: fy, radius: unit * 0.13, color: color("lilac.50"), strength: 0.3 },
        ];
        (glows, rgb(theme.background))
    }
}

/// Draws the default Boswas background onto a canvas: the scheme's
/// background lit by the brand's lilacs ([`glows`]), and nothing else. The
/// colours are computed per pixel in floating point and dithered when they
/// are quantised, so the wide gradients show no banding.
pub fn draw_default(canvas: &mut Canvas, theme: &Theme) {
    draw_glows(canvas, theme);
}

/// The glows of the default background (see [`glows`]).
fn draw_glows(canvas: &mut Canvas, theme: &Theme) {
    let (pw, ph) = canvas.pixel_size();
    let (glows, base) = glows(theme, pw as f32, ph as f32);
    let data = canvas.pixmap_mut().data_mut();
    // A whole screen is a few million pixels (at 2560 x 1440 a tenth of a
    // second on one core, which the lock screen's first frame waited for):
    // bands of rows are drawn side by side.
    let threads = if pw * ph < THREADED_PIXELS { 1 } else { std::thread::available_parallelism().map_or(1, |n| n.get()).min(4) };
    let band_rows = ph.div_ceil(threads as u32).max(1);
    let band_bytes = (band_rows * pw * 4) as usize;
    if threads == 1 {
        return draw_rows(data, 0, pw, &glows, base);
    }
    std::thread::scope(|scope| {
        for (band, rows) in data.chunks_mut(band_bytes).enumerate() {
            let glows = &glows;
            scope.spawn(move || draw_rows(rows, band as u32 * band_rows, pw, glows, base));
        }
    });
}

/// The rows of the default background from row `first` on, each `width`
/// pixels.
fn draw_rows(rows: &mut [u8], first: u32, width: u32, glows: &[Glow; 4], base: [f32; 3]) {
    for (index, row) in rows.chunks_exact_mut(width as usize * 4).enumerate() {
        let y = first + index as u32;
        // The columns each glow can reach on this row, a pixel or two wider
        // than exact: the test below still decides, as before.
        let spans = glows.each_ref().map(|glow| {
            let dy = y as f32 - glow.y;
            let rest = glow.radius * glow.radius - dy * dy;
            if rest <= 0.0 {
                return (0, 0);
            }
            let half = rest.sqrt();
            let from = ((glow.x - half).floor() - 1.0).max(0.0) as usize;
            let to = ((glow.x + half).ceil() + 2.0).clamp(0.0, width as f32) as usize;
            (from, to)
        });
        for (x, pixel) in row.chunks_exact_mut(4).enumerate() {
            let mut c = base;
            for (glow, &(from, to)) in glows.iter().zip(&spans) {
                if x < from || x >= to {
                    continue;
                }
                let (dx, dy) = (x as f32 - glow.x, y as f32 - glow.y);
                let d2 = dx * dx + dy * dy;
                if d2 >= glow.radius * glow.radius {
                    continue;
                }
                // Smooth falloff with zero slope at the centre and the rim.
                let f = 1.0 - d2.sqrt() / glow.radius;
                let a = glow.strength * f * f * (3.0 - 2.0 * f);
                for i in 0..3 {
                    c[i] += (glow.color[i] - c[i]) * a;
                }
            }
            let noise = dither(x as u32, y) - 0.5;
            for i in 0..3 {
                pixel[i] = round(c[i] + noise).clamp(0.0, 255.0) as u8;
            }
            pixel[3] = 255;
        }
    }
}

/// Scales a picture to cover the canvas, centred.
pub fn draw_picture(canvas: &mut Canvas, picture: &Pixmap) {
    let (w, h) = (canvas.width(), canvas.height());
    let (pw, ph) = (picture.width() as f32, picture.height() as f32);
    let scale = (w / pw).max(h / ph);
    let (dw, dh) = (pw * scale, ph * scale);
    canvas.draw_pixmap(picture, (w - dw) / 2.0, (h - dh) / 2.0, dw, dh, 1.0);
}

/// How bright a background is, coarsely: the mean relative luminance of
/// each cell of a small grid over it. What is drawn straight on the
/// wallpaper (the desktop icons' names) takes its ink from it: dark on a
/// light picture, white on a dark one, place by place.
#[derive(Clone, Debug, PartialEq)]
pub struct Brightness {
    cells: Vec<f32>,
}

impl Brightness {
    const COLUMNS: usize = 32;
    const ROWS: usize = 18;
    /// Pixels sampled along each side of a cell.
    const SAMPLES: usize = 4;

    /// Measures an opaque picture (a few thousand of its pixels).
    pub fn of(picture: &Pixmap) -> Self {
        let (w, h) = (picture.width() as usize, picture.height() as usize);
        let data = picture.data();
        let mut cells = Vec::with_capacity(Self::COLUMNS * Self::ROWS);
        for row in 0..Self::ROWS {
            for column in 0..Self::COLUMNS {
                let mut sum = 0.0;
                for sy in 0..Self::SAMPLES {
                    for sx in 0..Self::SAMPLES {
                        let x = ((column * Self::SAMPLES + sx) * 2 + 1) * w / (Self::COLUMNS * Self::SAMPLES * 2);
                        let y = ((row * Self::SAMPLES + sy) * 2 + 1) * h / (Self::ROWS * Self::SAMPLES * 2);
                        let i = (y.min(h.saturating_sub(1)) * w + x.min(w.saturating_sub(1))) * 4;
                        sum += data.get(i..i + 3).map_or(0.0, |p| Rgba::rgb(p[0], p[1], p[2]).luminance());
                    }
                }
                cells.push(sum / (Self::SAMPLES * Self::SAMPLES) as f32);
            }
        }
        Self { cells }
    }

    /// The mean luminance under a rectangle (`x`, `y`, `w`, `h`) of a
    /// background `size` logical pixels wide and high.
    pub fn under(&self, rect: (f32, f32, f32, f32), size: (f32, f32)) -> f32 {
        let (x, y, w, h) = rect;
        let cell = |v: f32, of: f32, count: usize| ((v / of.max(1.0)).clamp(0.0, 0.9999) * count as f32) as usize;
        let (c0, c1) = (cell(x, size.0, Self::COLUMNS), cell(x + w, size.0, Self::COLUMNS));
        let (r0, r1) = (cell(y, size.1, Self::ROWS), cell(y + h, size.1, Self::ROWS));
        let mut sum = 0.0;
        for row in r0..=r1 {
            for column in c0..=c1 {
                sum += self.cells[row * Self::COLUMNS + column];
            }
        }
        sum / ((r1 - r0 + 1) * (c1 - c0 + 1)) as f32
    }
}

/// The luminance of the wallpaper above which a name on it is dark. White
/// with its shadow reads on dark and middle tones; from here up only a dark
/// ink does (it has 9:1 or more on what is this bright).
pub const DARK_INK_ABOVE: f32 = 0.45;

/// Largest wallpaper file that is read.
const MAX_PICTURE_BYTES: u64 = 64 * 1024 * 1024;

/// Where the system's default wallpaper is, under a data directory, for the
/// dark and for the light scheme: the pictures `desktop/presets/install.sh`
/// installs under the name "Boswas" (the default look's, Boswas Lilac).
pub const DEFAULT_DARK: &str = "wallpapers/Boswas/contents/images_dark/3840x2160.png";
pub const DEFAULT_LIGHT: &str = "wallpapers/Boswas/contents/images/3840x2160.png";

/// The system's data directories as `XDG_DATA_DIRS` names them (`value`:
/// the variable; unset or empty is `/usr/local/share:/usr/share`), in
/// order, absolute entries only. The person's own data directory is not
/// among them: the default look is the system's.
pub fn system_data_dirs(value: Option<&str>) -> Vec<PathBuf> {
    let value = value.filter(|v| !v.is_empty()).unwrap_or("/usr/local/share:/usr/share");
    value.split(':').map(PathBuf::from).filter(|dir| dir.is_absolute()).collect()
}

/// The system's default wallpaper for a scheme, decoded: in each of `dirs`
/// in order, [`DEFAULT_DARK`] or [`DEFAULT_LIGHT`]; the first that is a
/// regular file of at most [`MAX_PICTURE_BYTES`] and decodes. `None` where
/// there is none (a test machine, a broken installation): the background
/// is then the drawn one.
pub fn default_picture(dirs: &[PathBuf], light: bool) -> Option<Pixmap> {
    let name = if light { DEFAULT_LIGHT } else { DEFAULT_DARK };
    dirs.iter().filter(|dir| dir.is_absolute()).map(|dir| dir.join(name)).find_map(|file| {
        std::fs::metadata(&file).ok().filter(|m| m.is_file() && m.len() <= MAX_PICTURE_BYTES)?;
        std::fs::read(&file).ok().and_then(|bytes| boswas_ui::icons::decode_image(&bytes))
    })
}

/// What the shared background reader brings: the background the desktop
/// shared, and the dark default picture where the lock screen will need it
/// in its place.
type Read = (Option<(Pixmap, String, bool)>, Option<Pixmap>);

/// The background for a surface of this size, rendered once and reused by
/// the wallpaper, the lock screen and the greeter.
///
/// With no wallpaper set (an empty path), the background is the system's
/// default wallpaper of the scheme ([`default_picture`], ADR-0106); the
/// drawn glows ([`draw_default`]) show only where that file is not there.
/// A wallpaper the person or a preset chose wins, as before.
#[derive(Default)]
pub struct Background {
    /// Where the system's default wallpaper is looked for; empty (tests,
    /// and until [`Background::use_system_default`]): never looked for.
    data_dirs: Vec<PathBuf>,
    /// The lock screen and the sign-in screen: with no wallpaper set they
    /// show the dark default picture in both schemes.
    always_dark: bool,
    /// The system's default wallpaper as decoded last: which (`true`: the
    /// light scheme's) and the picture (`None`: there is none).
    system: std::cell::RefCell<Option<(bool, Option<std::rc::Rc<Pixmap>>)>>,
    cached: Option<(u32, u32, Pixmap)>,
    /// How bright `cached` is (see [`Brightness`]), measured when asked.
    brightness: Option<std::rc::Rc<Brightness>>,
    picture: Option<Pixmap>,
    /// The wallpaper asked for (empty: the drawn background).
    path: String,
    /// The picture at `path` was not decoded: the background the desktop
    /// shared is that picture (see `adopt_shared`); it is decoded only if
    /// it is needed at another size.
    undecoded: bool,
    /// What the shared background `cached` holds came from: the wallpaper
    /// and the scheme.
    adopted: Option<(String, bool)>,
    /// Where the background is shared once drawn (the desktop only).
    share: Option<PathBuf>,
    /// The shared background being read, on a thread of its own while the
    /// lock screen connects (see `settle`).
    reading: Option<std::thread::JoinHandle<Read>>,
}

impl Background {
    /// From now on an empty wallpaper setting shows the system's default
    /// wallpaper, looked for in `dirs` ([`system_data_dirs`]). `always_dark`
    /// (the lock screen and the sign-in screen): the dark scheme's picture
    /// in both schemes, Obsidian with the arcs under white text, as the
    /// boot screen before them; a wallpaper somebody chose is not affected.
    pub fn use_system_default(&mut self, dirs: Vec<PathBuf>, always_dark: bool) {
        self.data_dirs = dirs;
        self.always_dark = always_dark;
        *self.system.borrow_mut() = None;
        if self.picture.is_none() && !self.undecoded {
            self.cached = None;
            self.brightness = None;
        }
    }

    /// Which default picture a theme takes here (`true`: the light one).
    fn default_is_light(&self, theme: &Theme) -> bool {
        theme.scheme == boswas_ui::Scheme::Light && !self.always_dark
    }

    /// The theme the drawn fallback takes: the dark one on the lock and
    /// sign-in screens, whatever the scheme.
    fn fallback_theme(&self, theme: &'static Theme) -> &'static Theme {
        if self.always_dark && !theme.is_contrast() {
            Theme::dark()
        } else {
            theme
        }
    }

    /// The system's default wallpaper for `theme`, decoded once per scheme
    /// and kept; `None`: there is none, or it is not looked for.
    fn system_picture(&self, theme: &Theme) -> Option<std::rc::Rc<Pixmap>> {
        if self.data_dirs.is_empty() {
            return None;
        }
        let light = self.default_is_light(theme);
        let mut kept = self.system.borrow_mut();
        match &*kept {
            Some((which, picture)) if *which == light => picture.clone(),
            _ => {
                let picture = default_picture(&self.data_dirs, light).map(std::rc::Rc::new);
                *kept = Some((light, picture.clone()));
                picture
            }
        }
    }

    /// Uses a picture instead of the drawn background.
    pub fn set_picture(&mut self, picture: Option<Pixmap>) {
        self.picture = picture;
        self.cached = None;
        self.brightness = None;
        self.undecoded = false;
        self.adopted = None;
    }

    /// The scheme changed: the default background differs between the two
    /// (the system's default wallpaper has a picture for each, and so has
    /// the drawn fallback; a chosen picture does not), so it is drawn again
    /// at the next paint, and shared again for the lock screen.
    pub fn scheme_changed(&mut self) {
        if self.picture.is_none() && !self.undecoded {
            self.cached = None;
            self.brightness = None;
        }
    }

    /// Loads the picture at `path`, or returns to the drawn background when
    /// `path` is empty or cannot be used. The file is decoded here, in the
    /// unprivileged shell, never in the compositor.
    pub fn load_picture(&mut self, path: &str) {
        const MAX_BYTES: u64 = MAX_PICTURE_BYTES;
        self.settle();
        if self.adopted.as_ref().is_some_and(|(shared, _)| shared == path) {
            // The background the desktop shared is this picture, drawn.
            self.path = path.to_owned();
            self.undecoded = !path.is_empty();
            return;
        }
        let picture = (!path.is_empty() && std::path::Path::new(path).is_absolute())
            .then(|| std::fs::metadata(path).ok().filter(|m| m.is_file() && m.len() <= MAX_BYTES))
            .flatten()
            .and_then(|_| std::fs::read(path).ok())
            .and_then(|bytes| boswas_ui::icons::decode_image(&bytes));
        if picture.is_none() && !path.is_empty() {
            tracing::warn!("wallpaper {path} could not be used; showing the default background");
        }
        self.set_picture(picture);
        self.path = path.to_owned();
    }

    /// How bright the background painted last is, place by place: measured
    /// once per painting and kept. `None` before the first painting.
    pub fn brightness(&mut self) -> Option<std::rc::Rc<Brightness>> {
        if self.brightness.is_none() {
            self.brightness = self.cached.as_ref().map(|(_, _, pixmap)| std::rc::Rc::new(Brightness::of(pixmap)));
        }
        self.brightness.clone()
    }

    /// A reduced rendering of the background for an output of `width` x
    /// `height` logical pixels: what the materials are blurred from.
    pub fn reduced(&self, theme: &'static Theme, width: f32, height: f32) -> Option<Pixmap> {
        let scale = (320.0 / width.max(1.0)).min(1.0);
        let mut canvas = Canvas::new(width, height, scale)?;
        let shared = self.cached.as_ref().filter(|_| self.undecoded).map(|(_, _, pixmap)| pixmap);
        let system = if self.picture.is_none() && shared.is_none() { self.system_picture(theme) } else { None };
        match self.picture.as_ref().or(shared).or(system.as_deref()) {
            Some(picture) => {
                canvas.clear(theme.background);
                draw_picture(&mut canvas, picture);
            }
            None => draw_default(&mut canvas, self.fallback_theme(theme)),
        }
        Some(canvas.into_pixmap())
    }

    /// Fills the canvas with the background.
    pub fn paint(&mut self, canvas: &mut Canvas, theme: &'static Theme) {
        self.settle();
        let (pw, ph) = canvas.pixel_size();
        // Which default this is: the scheme's, or the dark one on the lock
        // and sign-in screens. A shared background says which it was.
        let light = self.default_is_light(theme);
        let sized = matches!(&self.cached, Some((w, h, _)) if (*w, *h) == (pw, ph));
        // A shared drawn background is of one scheme (a picture is the same
        // in both).
        let adopted_fits = self.adopted.as_ref().is_none_or(|(path, shared_light)| !path.is_empty() || *shared_light == light);
        if !sized || !adopted_fits {
            if self.undecoded {
                let path = std::mem::take(&mut self.path);
                self.adopted = None;
                self.load_picture(&path);
            }
            self.adopted = None;
            // Drawn whole on a canvas of its own, then copied (also when
            // only a part of `canvas` is being drawn again).
            let Some(mut whole) = Canvas::new(canvas.width(), canvas.height(), canvas.scale()) else {
                return;
            };
            let system = if self.picture.is_none() { self.system_picture(theme) } else { None };
            match self.picture.as_ref().or(system.as_deref()) {
                Some(picture) => {
                    whole.clear(theme.background);
                    draw_picture(&mut whole, picture);
                }
                None => draw_default(&mut whole, self.fallback_theme(theme)),
            }
            let pixmap = whole.into_pixmap();
            if let Some(file) = &self.share {
                shared::write(file.clone(), &pixmap, &self.path, light);
            }
            self.cached = Some((pw, ph, pixmap));
            self.brightness = None;
        }
        if let Some((_, _, pixmap)) = &self.cached {
            canvas.copy_from_full(pixmap);
        }
    }

    /// The desktop: every background drawn is shared in `file`, for the
    /// lock screen.
    pub fn share_in(&mut self, file: PathBuf) {
        self.share = Some(file);
    }

    /// The lock screen: takes the background the desktop shared in `file`,
    /// so that its first frame shows at once, without drawing the
    /// background or decoding the picture again. Used while its size and
    /// its wallpaper are those of the lock screen.
    ///
    /// Where the desktop shared the light default picture and this is the
    /// lock screen, which shows the dark one, that picture is decoded on
    /// the same thread, beside the connecting, not in the first frame.
    pub fn adopt_shared(&mut self, file: &Path) {
        let file = file.to_owned();
        let (dirs, always_dark) = (self.data_dirs.clone(), self.always_dark);
        self.reading = std::thread::Builder::new()
            .name("background".into())
            .spawn(move || {
                let shared = shared::read(&file);
                let dark = match &shared {
                    Some((_, path, true)) if always_dark && path.is_empty() => default_picture(&dirs, false),
                    _ => None,
                };
                (shared, dark)
            })
            .ok();
    }

    /// Takes the shared background once it is read (waiting for the read
    /// if it is still going on); drawing and loading a picture do this
    /// first.
    pub fn settle(&mut self) {
        let Some(reading) = self.reading.take() else {
            return;
        };
        let (shared, dark) = reading.join().unwrap_or((None, None));
        if let Some(dark) = dark {
            *self.system.borrow_mut() = Some((false, Some(std::rc::Rc::new(dark))));
        }
        if let Some((pixmap, path, light)) = shared {
            self.path = path.clone();
            self.undecoded = !path.is_empty();
            self.cached = Some((pixmap.width(), pixmap.height(), pixmap));
            self.brightness = None;
            self.adopted = Some((path, light));
        }
    }
}

/// The background the desktop drew last, in a file of the user's runtime
/// directory: the lock screen is a process of its own, started when the
/// session locks, and showed its first frame only after drawing the
/// background again (a tenth of a second at 2560 x 1440) or decoding the
/// picture. The file holds the drawing as it is (premultiplied RGBA), with
/// what it was drawn from; it is replaced whole (written aside, then
/// renamed), and read with limits: a file that is not one of these, or too
/// large, is ignored. Anything the user's programs can write, they could
/// as well set as the wallpaper, so the file is not a way past the lock.
mod shared {
    use std::{
        io::{Read, Write},
        os::unix::fs::OpenOptionsExt,
        path::{Path, PathBuf},
    };

    use tiny_skia::{IntSize, Pixmap};

    const MAGIC: &[u8; 8] = b"BWSBG001";
    /// Largest drawing shared (a 5K screen; larger ones are drawn again).
    pub const MAX_BYTES: usize = 64 * 1024 * 1024;
    const MAX_PATH: usize = 4096;

    /// Header: magic, width, height, scheme, length of the wallpaper's path.
    const HEADER: usize = 8 + 4 + 4 + 1 + 4;

    pub fn encode(pixmap: &Pixmap, path: &str, light: bool) -> Option<Vec<u8>> {
        if pixmap.data().len() > MAX_BYTES || path.len() > MAX_PATH {
            return None;
        }
        let mut bytes = Vec::with_capacity(HEADER + path.len() + pixmap.data().len());
        bytes.extend_from_slice(MAGIC);
        bytes.extend_from_slice(&pixmap.width().to_le_bytes());
        bytes.extend_from_slice(&pixmap.height().to_le_bytes());
        bytes.push(u8::from(light));
        bytes.extend_from_slice(&(path.len() as u32).to_le_bytes());
        bytes.extend_from_slice(path.as_bytes());
        bytes.extend_from_slice(pixmap.data());
        Some(bytes)
    }

    /// The drawing, its wallpaper and scheme, if `bytes` are a whole and
    /// valid file. Every pixel is made opaque (a background is), so no
    /// value in the file can be out of range for drawing.
    pub fn decode(mut bytes: Vec<u8>) -> Option<(Pixmap, String, bool)> {
        let word = |at: usize| -> Option<u32> { Some(u32::from_le_bytes(bytes.get(at..at + 4)?.try_into().ok()?)) };
        if bytes.get(..8)? != MAGIC {
            return None;
        }
        let (w, h, path_len) = (word(8)?, word(12)?, word(17)? as usize);
        let light = match bytes.get(16)? {
            0 => false,
            1 => true,
            _ => return None,
        };
        let size = IntSize::from_wh(w, h)?;
        let pixels = (w as usize).checked_mul(h as usize)?.checked_mul(4)?;
        if w > 16384 || h > 16384 || pixels > MAX_BYTES || path_len > MAX_PATH || bytes.len() != HEADER + path_len + pixels {
            return None;
        }
        let path = String::from_utf8(bytes.get(HEADER..HEADER + path_len)?.to_vec()).ok()?;
        let mut data = bytes.split_off(HEADER + path_len);
        for pixel in data.chunks_exact_mut(4) {
            pixel[3] = 255;
        }
        Some((Pixmap::from_vec(data, size)?, path, light))
    }

    /// Writes the shared background on a thread of its own (the desktop
    /// goes on drawing meanwhile).
    pub fn write(file: PathBuf, pixmap: &Pixmap, path: &str, light: bool) {
        let Some(bytes) = encode(pixmap, path, light) else {
            let _ = std::fs::remove_file(&file);
            return;
        };
        let _ = std::thread::Builder::new().name("background".into()).spawn(move || {
            let aside = file.with_extension(format!("{}.part", std::process::id()));
            let written = std::fs::OpenOptions::new()
                .write(true)
                .create(true)
                .truncate(true)
                .mode(0o600)
                .custom_flags(libc::O_NOFOLLOW)
                .open(&aside)
                .and_then(|mut out| out.write_all(&bytes));
            match written {
                Ok(()) => {
                    if std::fs::rename(&aside, &file).is_err() {
                        let _ = std::fs::remove_file(&aside);
                    }
                }
                Err(err) => {
                    let _ = std::fs::remove_file(&aside);
                    tracing::debug!("the background could not be shared: {err}");
                }
            }
        });
    }

    /// Reads the shared background, if there is a valid one.
    pub fn read(file: &Path) -> Option<(Pixmap, String, bool)> {
        let mut input = std::fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW).open(file).ok()?;
        let meta = input.metadata().ok()?;
        if !meta.is_file() || meta.len() > (HEADER + MAX_PATH + MAX_BYTES) as u64 {
            return None;
        }
        let mut bytes = Vec::with_capacity(meta.len() as usize);
        Read::by_ref(&mut input).take((HEADER + MAX_PATH + MAX_BYTES) as u64 + 1).read_to_end(&mut bytes).ok()?;
        decode(bytes)
    }
}

/// For the fuzz tests (fuzz_tests.rs).
#[cfg(test)]
pub(crate) use shared::{decode as decode_shared_background, encode as encode_shared_background};

/// The file the desktop shares its background in, in the user's runtime
/// directory.
pub fn shared_file() -> Option<PathBuf> {
    let dir = PathBuf::from(std::env::var_os("XDG_RUNTIME_DIR")?);
    dir.is_absolute().then(|| dir.join("boswas-shell-background"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_default_background_is_opaque_and_not_flat() {
        let mut canvas = Canvas::new(320.0, 200.0, 1.0).unwrap();
        draw_default(&mut canvas, Theme::dark());
        assert!(canvas.data().chunks_exact(4).all(|p| p[3] == 255), "no transparent pixel");
        let glow = canvas.pixmap().pixel(40, 190).unwrap();
        assert!(glow.blue() > glow.green() + 20 && glow.red() > glow.green() + 6, "the lower left carries the lilac glow: {glow:?}");
        let corner = canvas.pixmap().pixel(2, 2).unwrap();
        assert!(corner.red() < 32 && corner.green() < 32 && corner.blue() < 40, "Obsidian around it: {corner:?}");
        // No hue but lilac, in either scheme: no pixel is clearly green
        // (the old look's glow, trail and dot), and none is saturated.
        for theme in [Theme::dark(), Theme::light()] {
            let mut canvas = Canvas::new(320.0, 200.0, 1.0).unwrap();
            draw_default(&mut canvas, theme);
            for p in canvas.data().chunks_exact(4) {
                assert!(p[1] <= p[0].saturating_add(6) && p[1] <= p[2].saturating_add(6), "{:?}: a pixel greener than it is red or blue: {p:?}", theme.scheme);
            }
        }
        // The light scheme's is light all over: Frost White lit by lilac.
        let mut light = Canvas::new(320.0, 200.0, 1.0).unwrap();
        draw_glows(&mut light, Theme::light());
        assert!(light.data().chunks_exact(4).all(|p| p[0] > 200 && p[1] > 180 && p[2] > 220));
    }

    /// The straightforward drawing (one thread, every glow tested at every
    /// pixel, the standard library's rounding): what the background was
    /// before it was made fast.
    fn draw_reference(canvas: &mut Canvas, theme: &Theme) {
        let (pw, ph) = canvas.pixel_size();
        let (glows, base) = glows(theme, pw as f32, ph as f32);
        let data = canvas.pixmap_mut().data_mut();
        for y in 0..ph {
            let row = &mut data[(y * pw * 4) as usize..((y + 1) * pw * 4) as usize];
            for (x, pixel) in row.chunks_exact_mut(4).enumerate() {
                let mut c = base;
                for glow in &glows {
                    let (dx, dy) = (x as f32 - glow.x, y as f32 - glow.y);
                    let d2 = dx * dx + dy * dy;
                    if d2 >= glow.radius * glow.radius {
                        continue;
                    }
                    let f = 1.0 - d2.sqrt() / glow.radius;
                    let a = glow.strength * f * f * (3.0 - 2.0 * f);
                    for i in 0..3 {
                        c[i] += (glow.color[i] - c[i]) * a;
                    }
                }
                let v = 0.067_110_56 * x as f32 + 0.005_837_15 * y as f32;
                let noise = (52.982_918 * v.fract()).fract() - 0.5;
                for i in 0..3 {
                    pixel[i] = (c[i] + noise).round().clamp(0.0, 255.0) as u8;
                }
                pixel[3] = 255;
            }
        }
    }

    #[test]
    fn the_fast_background_is_the_straightforward_one_pixel_for_pixel() {
        for (w, h, scale) in [(1280.0, 720.0, 2.0), (1536.0, 864.0, 1.25), (300.0, 200.0, 1.0), (1366.0, 768.0, 1.0)] {
            for theme in [Theme::dark(), Theme::light()] {
                let mut fast = Canvas::new(w, h, scale).unwrap();
                draw_glows(&mut fast, theme);
                let mut reference = Canvas::new(w, h, scale).unwrap();
                draw_reference(&mut reference, theme);
                assert!(fast.data() == reference.data(), "{w} x {h} at {scale}");
            }
        }
        for v in [-0.5f32, -0.49999997, -0.3, 0.0, 0.49999997, 0.5, 1.5, 2.5, 254.5, 255.49998, 7.999999] {
            assert_eq!(round(v), v.round(), "{v}");
        }
        for v in [0.0f32, 0.25, 1.75, 600.000_06, 52.982_918] {
            assert_eq!(fract(v), v.fract(), "{v}");
        }
    }

    #[test]
    fn wide_gradients_are_dithered() {
        let mut canvas = Canvas::new(400.0, 40.0, 1.0).unwrap();
        draw_glows(&mut canvas, Theme::dark());
        // Along a row, neighbouring pixels differ by at most a couple of
        // levels, and the pattern is not constant over long runs.
        let row: Vec<u8> = (0..400).map(|x| canvas.pixmap().pixel(x, 20).unwrap().blue()).collect();
        assert!(row.windows(2).all(|p| p[0].abs_diff(p[1]) <= 3));
        let longest_run = row.chunk_by(|a, b| a == b).map(<[u8]>::len).max().unwrap();
        assert!(longest_run < 40, "a flat band of {longest_run} pixels");
        for v in [dither(0, 0), dither(17, 3), dither(1919, 1079)] {
            assert!((0.0..1.0).contains(&v));
        }
    }

    #[test]
    fn the_drawn_background_follows_the_scheme() {
        let mut background = Background::default();
        let dark = Theme::dark();
        let light = Theme::light();
        let mut first = Canvas::new(64.0, 48.0, 1.0).unwrap();
        background.paint(&mut first, dark);
        background.scheme_changed();
        let mut second = Canvas::new(64.0, 48.0, 1.0).unwrap();
        background.paint(&mut second, light);
        let mut fresh = Canvas::new(64.0, 48.0, 1.0).unwrap();
        Background::default().paint(&mut fresh, light);
        assert_ne!(first.pixmap().data(), second.pixmap().data(), "the light scheme's drawing, not the dark one kept");
        assert_eq!(second.pixmap().data(), fresh.pixmap().data());
        // A picture is the same in both schemes: kept.
        let mut pictured = Background::default();
        pictured.set_picture(Some(first.pixmap().clone()));
        let mut a = Canvas::new(64.0, 48.0, 1.0).unwrap();
        pictured.paint(&mut a, dark);
        pictured.scheme_changed();
        assert!(pictured.cached.is_some());
    }

    #[test]
    fn the_brightness_of_a_background_is_known_place_by_place() {
        // The drawn backgrounds: dark all over, and light all over.
        let mut background = Background::default();
        assert!(background.brightness().is_none(), "nothing painted yet");
        let mut canvas = Canvas::new(320.0, 180.0, 1.0).unwrap();
        background.paint(&mut canvas, Theme::dark());
        let dark = background.brightness().unwrap();
        assert!(dark.under((8.0, 8.0, 80.0, 30.0), (320.0, 180.0)) < 0.05);
        background.scheme_changed();
        background.paint(&mut canvas, Theme::light());
        let light = background.brightness().unwrap();
        assert!(light.under((8.0, 8.0, 80.0, 30.0), (320.0, 180.0)) > DARK_INK_ABOVE, "the light background takes dark names");
        assert!(std::rc::Rc::ptr_eq(&light, &background.brightness().unwrap()), "measured once per painting");
        // A picture that is dark on the left and light on the right.
        let mut picture = Pixmap::new(200, 100).unwrap();
        for (i, p) in picture.data_mut().chunks_exact_mut(4).enumerate() {
            let v = if i % 200 < 100 { 20 } else { 240 };
            p.copy_from_slice(&[v, v, v, 255]);
        }
        let b = Brightness::of(&picture);
        assert!(b.under((10.0, 10.0, 40.0, 20.0), (200.0, 100.0)) < 0.02);
        assert!(b.under((150.0, 60.0, 40.0, 20.0), (200.0, 100.0)) > 0.8);
        let across = b.under((80.0, 40.0, 40.0, 20.0), (200.0, 100.0));
        assert!(across > 0.2 && across < 0.7, "a name across the edge is in between: {across}");
        // Outside the picture is its edge, never a panic.
        assert!(b.under((-50.0, -50.0, 10.0, 10.0), (200.0, 100.0)) < 0.02);
        assert!(b.under((900.0, 900.0, 10.0, 10.0), (200.0, 100.0)) > 0.8);
        assert!(Brightness::of(&Pixmap::new(1, 1).unwrap()).under((0.0, 0.0, 1.0, 1.0), (0.0, 0.0)) < 0.01);
    }

    #[test]
    fn the_background_is_cached_per_size() {
        let mut background = Background::default();
        let mut a = Canvas::new(64.0, 48.0, 1.0).unwrap();
        background.paint(&mut a, Theme::dark());
        let first = a.data().to_vec();
        let mut b = Canvas::new(64.0, 48.0, 1.0).unwrap();
        background.paint(&mut b, Theme::dark());
        assert_eq!(first, b.data(), "the cached copy equals the first rendering");
        let mut c = Canvas::new(32.0, 48.0, 1.0).unwrap();
        background.paint(&mut c, Theme::dark());
        assert_eq!(c.pixel_size(), (32, 48));
    }

    #[test]
    fn the_shared_background_is_read_back_only_whole_and_valid() {
        let mut canvas = Canvas::new(40.0, 30.0, 2.0).unwrap();
        draw_default(&mut canvas, Theme::dark());
        let pixmap = canvas.into_pixmap();
        let bytes = shared::encode(&pixmap, "/usr/share/w.png", true).unwrap();
        let (back, path, light) = shared::decode(bytes.clone()).unwrap();
        assert_eq!((back.data(), path.as_str(), light), (pixmap.data(), "/usr/share/w.png", true));
        // Truncated, padded, another magic, an impossible scheme, a size
        // that does not match the pixels: ignored.
        assert!(shared::decode(bytes[..bytes.len() - 1].to_vec()).is_none());
        assert!(shared::decode([bytes.as_slice(), &[0]].concat()).is_none());
        let mut other = bytes.clone();
        other[0] = b'X';
        assert!(shared::decode(other).is_none());
        let mut other = bytes.clone();
        other[16] = 7;
        assert!(shared::decode(other).is_none());
        let mut other = bytes.clone();
        other[8..12].copy_from_slice(&81u32.to_le_bytes());
        assert!(shared::decode(other).is_none());
        let mut huge = bytes[..21].to_vec();
        huge[8..12].copy_from_slice(&16384u32.to_le_bytes());
        huge[12..16].copy_from_slice(&16384u32.to_le_bytes());
        assert!(shared::decode(huge).is_none(), "larger than the limit");
        // Values that are not premultiplied cannot come in: a background is
        // opaque.
        let mut odd = bytes;
        let first = odd.len() - pixmap.data().len();
        odd[first + 3] = 0;
        let (back, _, _) = shared::decode(odd).unwrap();
        assert!(back.data().chunks_exact(4).all(|p| p[3] == 255));
    }

    #[test]
    fn the_lock_screen_shows_the_background_the_desktop_shared() {
        let dir = tempfile_dir();
        let file = dir.join("boswas-shell-background");
        let mut desktop = Background::default();
        desktop.share_in(file.clone());
        let mut drawn = Canvas::new(64.0, 48.0, 2.0).unwrap();
        desktop.paint(&mut drawn, Theme::dark());
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
        while !file.exists() && std::time::Instant::now() < deadline {
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
        let mut lock = Background::default();
        lock.adopt_shared(&file);
        lock.settle();
        assert!(lock.cached.is_some(), "the shared background was taken");
        // The configuration names the same wallpaper (here the drawn one):
        // nothing is drawn or decoded again, and the pixels are the desktop's.
        lock.load_picture("");
        let mut shown = Canvas::new(64.0, 48.0, 2.0).unwrap();
        lock.paint(&mut shown, Theme::dark());
        assert_eq!(shown.data(), drawn.data());
        // The other scheme, or another size: drawn anew.
        let mut light = Canvas::new(64.0, 48.0, 2.0).unwrap();
        lock.paint(&mut light, Theme::light());
        let mut expected = Canvas::new(64.0, 48.0, 2.0).unwrap();
        draw_default(&mut expected, Theme::light());
        assert_eq!(light.data(), expected.data());
        // A shared picture is used for that picture only, and decoded when
        // it is needed at another size (here it cannot be: the default).
        let mut lock = Background::default();
        lock.cached = Some((128, 96, drawn.pixmap().clone()));
        lock.adopted = Some(("/nonexistent/w.png".into(), false));
        lock.load_picture("/nonexistent/w.png");
        assert!(lock.undecoded && lock.cached.is_some(), "not decoded: the shared drawing is that picture");
        assert!(lock.reduced(Theme::dark(), 64.0, 48.0).is_some());
        let mut other = Canvas::new(32.0, 24.0, 2.0).unwrap();
        lock.paint(&mut other, Theme::dark());
        assert!(!lock.undecoded && lock.adopted.is_none());
        let mut lock = Background::default();
        lock.adopted = Some(("/nonexistent/w.png".into(), false));
        lock.load_picture("/other.png");
        assert!(lock.adopted.is_none(), "another wallpaper: the shared one is dropped");
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// A data directory with the default wallpaper's two pictures: a dark
    /// one (a deep violet) and a light one (a pale lilac), small.
    fn data_dir_with_defaults(root: &Path) -> PathBuf {
        let share = root.join("share");
        for (name, colour) in [(DEFAULT_DARK, Rgba::rgb(20, 12, 40)), (DEFAULT_LIGHT, Rgba::rgb(240, 230, 255))] {
            let file = share.join(name);
            std::fs::create_dir_all(file.parent().unwrap()).unwrap();
            let mut picture = Canvas::new(32.0, 18.0, 1.0).unwrap();
            picture.clear(colour);
            std::fs::write(&file, boswas_ui::icons::encode_png(picture.pixmap()).unwrap()).unwrap();
        }
        share
    }

    fn middle(background: &mut Background, theme: &'static Theme) -> (u8, u8, u8) {
        let mut canvas = Canvas::new(64.0, 36.0, 1.0).unwrap();
        background.paint(&mut canvas, theme);
        let p = canvas.pixmap().pixel(32, 18).unwrap();
        (p.red(), p.green(), p.blue())
    }

    #[test]
    fn the_systems_data_directories_are_those_of_xdg_data_dirs() {
        let standard = vec![PathBuf::from("/usr/local/share"), PathBuf::from("/usr/share")];
        assert_eq!(system_data_dirs(None), standard, "unset");
        assert_eq!(system_data_dirs(Some("")), standard, "empty");
        assert_eq!(system_data_dirs(Some("/opt/look/share:/usr/share")), [PathBuf::from("/opt/look/share"), PathBuf::from("/usr/share")]);
        // Entries that are not absolute are not looked in.
        assert_eq!(system_data_dirs(Some("share:./x::/usr/share:../y")), [PathBuf::from("/usr/share")]);
        assert!(system_data_dirs(Some("relative")).is_empty());
    }

    #[test]
    fn with_no_wallpaper_set_the_background_is_the_systems_default_wallpaper() {
        let root = tempfile_dir();
        let share = data_dir_with_defaults(&root);
        let (dark, light) = ((20, 12, 40), (240, 230, 255));
        // A picture per scheme, and a change of scheme swaps it.
        let mut background = Background::default();
        background.use_system_default(vec![root.join("nothing-here"), share.clone()], false);
        background.load_picture("");
        assert_eq!(middle(&mut background, Theme::dark()), dark, "the dark scheme's picture, from the first directory that has it");
        background.scheme_changed();
        assert_eq!(middle(&mut background, Theme::light()), light, "the light scheme's picture");
        background.scheme_changed();
        assert_eq!(middle(&mut background, Theme::dark()), dark);
        // It feeds the glass and the brightness map like any background.
        let reduced = background.reduced(Theme::dark(), 64.0, 36.0).unwrap();
        let p = reduced.pixel(reduced.width() / 2, reduced.height() / 2).unwrap();
        assert_eq!((p.red(), p.green(), p.blue()), dark);
        assert!(background.brightness().unwrap().under((0.0, 0.0, 64.0, 36.0), (64.0, 36.0)) < 0.05);
        background.scheme_changed();
        middle(&mut background, Theme::light());
        assert!(background.brightness().unwrap().under((0.0, 0.0, 64.0, 36.0), (64.0, 36.0)) > DARK_INK_ABOVE, "names on the light picture are dark");
        // The first directory wins.
        let other = root.join("other");
        let file = other.join(DEFAULT_DARK);
        std::fs::create_dir_all(file.parent().unwrap()).unwrap();
        let mut picture = Canvas::new(8.0, 8.0, 1.0).unwrap();
        picture.clear(Rgba::rgb(200, 0, 0));
        std::fs::write(&file, boswas_ui::icons::encode_png(picture.pixmap()).unwrap()).unwrap();
        let mut first = Background::default();
        first.use_system_default(vec![other.clone(), share.clone()], false);
        assert_eq!(middle(&mut first, Theme::dark()), (200, 0, 0));
        // A wallpaper somebody chose wins over it, and going back to none
        // shows it again.
        let chosen = root.join("chosen.png");
        picture.clear(Rgba::rgb(0, 120, 0));
        std::fs::write(&chosen, boswas_ui::icons::encode_png(picture.pixmap()).unwrap()).unwrap();
        first.load_picture(chosen.to_str().unwrap());
        assert_eq!(middle(&mut first, Theme::dark()), (0, 120, 0));
        first.load_picture("");
        assert_eq!(middle(&mut first, Theme::dark()), (200, 0, 0));
        // A file that is missing, broken, not a regular file or too large to
        // be one, and a directory that is not absolute: the drawn glows.
        let mut glows = Canvas::new(64.0, 36.0, 1.0).unwrap();
        draw_default(&mut glows, Theme::dark());
        let drawn = {
            let p = glows.pixmap().pixel(32, 18).unwrap();
            (p.red(), p.green(), p.blue())
        };
        std::fs::write(&file, b"this is not a picture").unwrap();
        let mut broken = Background::default();
        broken.use_system_default(vec![other.clone()], false);
        assert_eq!(middle(&mut broken, Theme::dark()), drawn, "a broken file");
        std::fs::remove_file(&file).unwrap();
        std::fs::create_dir(&file).unwrap();
        broken.use_system_default(vec![other.clone()], false);
        assert_eq!(middle(&mut broken, Theme::dark()), drawn, "a directory at the file's place");
        let mut missing = Background::default();
        missing.use_system_default(vec![root.join("nothing-here")], false);
        assert_eq!(middle(&mut missing, Theme::dark()), drawn, "no file");
        assert!(default_picture(&[PathBuf::from("share")], false).is_none(), "a relative directory is not looked in");
        // A broken file in the first directory does not hide a good one in
        // the next.
        std::fs::remove_dir(&file).unwrap();
        std::fs::write(&file, b"broken").unwrap();
        let mut second = Background::default();
        second.use_system_default(vec![other, share.clone()], false);
        assert_eq!(middle(&mut second, Theme::dark()), dark);
        // Without directories (tests, and before the shell names them)
        // nothing is looked for.
        assert_eq!(middle(&mut Background::default(), Theme::dark()), drawn);
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn the_lock_and_sign_in_screens_show_the_dark_default_in_both_schemes() {
        let root = tempfile_dir();
        let share = data_dir_with_defaults(&root);
        let (dark, light) = ((20, 12, 40), (240, 230, 255));
        let mut lock = Background::default();
        lock.use_system_default(vec![share.clone()], true);
        assert_eq!(middle(&mut lock, Theme::dark()), dark);
        lock.scheme_changed();
        assert_eq!(middle(&mut lock, Theme::light()), dark, "the dark picture under the light scheme too");
        let reduced = lock.reduced(Theme::light(), 64.0, 36.0).unwrap();
        let p = reduced.pixel(reduced.width() / 2, reduced.height() / 2).unwrap();
        assert_eq!((p.red(), p.green(), p.blue()), dark, "and its glass is made from it");
        // Without the file: the dark glows, in both schemes.
        let mut bare = Background::default();
        bare.use_system_default(vec![root.join("nothing-here")], true);
        let mut expected = Canvas::new(64.0, 36.0, 1.0).unwrap();
        draw_default(&mut expected, Theme::dark());
        let mut shown = Canvas::new(64.0, 36.0, 1.0).unwrap();
        bare.paint(&mut shown, Theme::light());
        assert_eq!(shown.data(), expected.data());
        // A wallpaper somebody chose is shown as it is, as before.
        let chosen = root.join("chosen.png");
        let mut picture = Canvas::new(8.0, 8.0, 1.0).unwrap();
        picture.clear(Rgba::rgb(250, 250, 250));
        std::fs::write(&chosen, boswas_ui::icons::encode_png(picture.pixmap()).unwrap()).unwrap();
        lock.load_picture(chosen.to_str().unwrap());
        assert_eq!(middle(&mut lock, Theme::light()), (250, 250, 250));
        // What the desktop shared. In the dark scheme it is the dark
        // default: taken as it is, nothing decoded or drawn again.
        let file = root.join("boswas-shell-background");
        let share_from = |theme: &'static Theme| {
            let _ = std::fs::remove_file(&file);
            let mut desktop = Background::default();
            desktop.use_system_default(vec![share.clone()], false);
            desktop.share_in(file.clone());
            let colour = middle(&mut desktop, theme);
            let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
            while !file.exists() && std::time::Instant::now() < deadline {
                std::thread::sleep(std::time::Duration::from_millis(10));
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
            colour
        };
        assert_eq!(share_from(Theme::dark()), dark);
        let mut lock = Background::default();
        lock.use_system_default(vec![share.clone()], true);
        lock.adopt_shared(&file);
        lock.settle();
        assert!(lock.cached.is_some() && lock.system.borrow().is_none(), "the shared drawing is taken, no picture decoded");
        lock.load_picture("");
        assert_eq!(middle(&mut lock, Theme::dark()), dark);
        assert!(lock.system.borrow().is_none(), "still nothing decoded: the pixels are the desktop's");
        // In the light scheme the desktop shared the light picture: the
        // lock screen shows the dark one, decoded beside the reading.
        assert_eq!(share_from(Theme::light()), light);
        let mut lock = Background::default();
        lock.use_system_default(vec![share.clone()], true);
        lock.adopt_shared(&file);
        lock.settle();
        assert!(matches!(&*lock.system.borrow(), Some((false, Some(_)))), "the dark picture came with the reading");
        lock.load_picture("");
        assert_eq!(middle(&mut lock, Theme::light()), dark);
        let _ = std::fs::remove_dir_all(&root);
    }

    fn tempfile_dir() -> PathBuf {
        let dir = std::env::temp_dir().join(format!("bwbg-{}-{:?}", std::process::id(), std::thread::current().id()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn unusable_pictures_fall_back_to_the_default() {
        let mut background = Background::default();
        for path in ["", "relative.png", "/nonexistent/picture.png", "/etc/passwd"] {
            background.load_picture(path);
            assert!(background.picture.is_none(), "{path}");
        }
    }

    #[test]
    fn a_picture_covers_the_canvas() {
        let mut picture = Pixmap::new(10, 40).unwrap();
        picture.fill(tiny_skia::Color::from_rgba8(200, 10, 10, 255));
        let mut canvas = Canvas::new(100.0, 50.0, 1.0).unwrap();
        draw_picture(&mut canvas, &picture);
        for (x, y) in [(0, 0), (99, 0), (0, 49), (99, 49), (50, 25)] {
            let p = canvas.pixmap().pixel(x, y).unwrap();
            assert_eq!((p.red(), p.alpha()), (200, 255), "({x},{y})");
        }
    }
}
