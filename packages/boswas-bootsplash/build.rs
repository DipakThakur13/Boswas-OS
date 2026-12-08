//! Build-time asset preparation for the Boswas OS boot screen.
//!
//! Everything the daemon draws is prepared here, so that at boot it parses no
//! SVG, font or image file. What is embedded is vector geometry, drawn at run
//! time at the exact size of the display:
//!
//! * the official mark: its four filled paths (the gear, the arc, the
//!   command prompt and the cursor, in that order), flattened to line
//!   segments with sub-pixel precision in its 256-unit view box, each with
//!   its flat colour and fill rule (the gear's ring is even-odd), and the
//!   geometry of the parts that the intro animates: the gear's centre and
//!   radii, the arc's centre, radius and the angles it covers, the bounds of
//!   the prompt and of the cursor;
//! * the outlines of the printable ASCII glyphs of two weights of the
//!   typeface, flattened the same way in em units, with their advances and
//!   the pair kerning of the font's `kern` feature;
//! * the colours, the type ramp, the corner radius and the motion curves of
//!   the Boswas UI token file.
//!
//! Sources (repository root is two levels up; the staged package build tree
//! keeps this layout):
//!   desktop/branding/boswas-os-mark.svg        the mark, full colour
//!   desktop/ui/tokens.json                     Boswas UI design tokens
//!
//! The text is set in Inter, the Boswas UI typeface. Inter is not in the
//! repository: its Regular and SemiBold fonts are read from the Debian
//! package `fonts-inter` on the build machine (a build dependency of the
//! Debian package; SIL OFL 1.1). Only the outlines of its printable ASCII
//! glyphs end up in the programs. On a build machine without Inter they are
//! taken from the repository's brand typeface instead, with a warning:
//!   desktop/fonts/orbitron/static/Orbitron-Medium.ttf, Orbitron-SemiBold.ttf
//! `BOSWAS_BOOTSPLASH_INTER_DIR` names the directory to look for the Inter
//! fonts in instead; `BOSWAS_BOOTSPLASH_REQUIRE_INTER=1` (set by
//! debian/rules) makes a build without them fail.
//!
//! For the tests only, the mark is also rendered once with resvg (the
//! renderer of the rest of the system) and written next to the generated
//! code: the boot screen's own rasteriser is compared with it. It is not
//! embedded in the programs.

use std::env;
use std::fmt::Write as _;
use std::fs;
use std::path::{Path, PathBuf};

use resvg::tiny_skia;
use resvg::usvg;
use usvg::tiny_skia_path::PathSegment;

const FIRST_CHAR: u8 = 0x20;
const LAST_CHAR: u8 = 0x7e;

/// Largest size of a logical pixel (`scene::MAX_UNIT`).
const MAX_UNIT: f32 = 3.2;
/// Largest height of the mark's ink in logical pixels (`scene::MARK_MAX`).
const MARK_MAX: f32 = 200.0;
/// The largest error allowed when a curve is replaced by line segments, in
/// display pixels at the largest size anything is drawn at.
const FLATNESS_PX: f32 = 0.02;

/// Size of the reference rendering of the mark the tests compare with.
const REFERENCE_PX: u32 = 240;

/// Where Debian's `fonts-inter` installs the static fonts.
const INTER_DIRS: &[&str] = &["/usr/share/fonts/opentype/inter", "/usr/share/fonts/truetype/inter"];

/// Palette colours the boot screen uses: (Rust constant, token). A token is
/// `brand.NAME` for a colour of the Boswas OS brand (`brand` in the token
/// file), `family.shade`, a plain colour name, or `@role` for a role of the
/// dark theme (`semantic.dark`).
const COLOURS: &[(&str, &str)] = &[
    // The brand: boot black behind white text and the mark, signal grey for
    // what is secondary, terminal green for the accents (the ring, the focus
    // line of the text box).
    ("BACKGROUND", "brand.boot-black"),
    ("TEXT", "brand.white"),
    ("TEXT_SECONDARY", "brand.signal-grey"),
    ("TEXT_MUTED", "brand.signal-grey"),
    ("ACCENT", "brand.terminal-green"),
    ("DANGER", "@danger"),
    ("WARNING", "@warning"),
    // The faint bloom behind the mark, as on the boot menu (boot-splash.svg).
    ("BLOOM_GREEN", "brand.terminal-green"),
    ("BLOOM_DEEP", "brand.deep-green"),
    // The light round the mark's cursor.
    ("GLOW", "brand.terminal-green"),
];

/// Type styles of the ramp the boot screen uses: (Rust constant, ramp entry).
const STYLES: &[(&str, &str)] =
    &[("CAPTION", "caption"), ("BODY", "body"), ("BODY_LARGE", "body-large"), ("SUBTITLE", "subtitle")];

type Colour = (u8, u8, u8);

fn main() {
    let manifest = PathBuf::from(env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR"));
    let out = PathBuf::from(env::var("OUT_DIR").expect("OUT_DIR"));
    let desktop = manifest.join("../../desktop");
    let mark_svg = desktop.join("branding/boswas-os-mark.svg");
    let tokens_json = desktop.join("ui/tokens.json");
    for path in [&mark_svg, &tokens_json] {
        println!("cargo:rerun-if-changed={}", path.display());
    }
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-env-changed=BOSWAS_BOOTSPLASH_INTER_DIR");
    println!("cargo:rerun-if-env-changed=BOSWAS_BOOTSPLASH_REQUIRE_INTER");

    let mut code = String::from("// Generated by build.rs; do not edit.\n\n");
    let tokens: serde_json::Value =
        serde_json::from_str(&read_text(&tokens_json)).expect("desktop/ui/tokens.json is not valid JSON");

    // Colours.
    for (name, token) in COLOURS {
        let (r, g, b) = token_colour(&tokens, token);
        let token = token.strip_prefix('@').map(|role| format!("semantic.dark.{role}")).unwrap_or(token.to_string());
        writeln!(
            code,
            "/// Token `{token}` (`#{r:02X}{g:02X}{b:02X}`).\npub const {name}: Rgb = Rgb::new({r}, {g}, {b});"
        )
        .unwrap();
    }
    // Controls are a translucent fill with a translucent outline over
    // whatever lies beneath: a colour and two opacities.
    let layer = |group: &str| {
        let colour = tokens[group]["dark"]["color"].as_str().unwrap_or_else(|| panic!("token {group}.dark.color"));
        let opacity = tokens[group]["dark"]["control"].as_f64().unwrap_or_else(|| panic!("token {group}.dark.control"));
        assert!((0.0..=1.0).contains(&opacity), "{group}.dark.control: {opacity}");
        (colour, opacity)
    };
    let ((fill_colour, fill), (stroke_colour, stroke)) = (layer("fill"), layer("stroke"));
    assert_eq!(fill_colour, stroke_colour, "the fill and the outline of a control are layers of one colour");
    let (r, g, b) = token_colour(&tokens, fill_colour);
    writeln!(
        code,
        "/// Boswas UI token `fill.dark.color` (`{fill_colour}`): the colour of the state layers of controls.\n\
         pub const CONTROL_LAYER: Rgb = Rgb::new({r}, {g}, {b});\n\
         /// Boswas UI token `fill.dark.control`: the fill of a control, as an opacity of the layer colour.\n\
         pub const FILL_CONTROL: f32 = {fill};\n\
         /// Boswas UI token `stroke.dark.control`: the outline of a control, as an opacity of the layer colour.\n\
         pub const STROKE_CONTROL: f32 = {stroke};"
    )
    .unwrap();

    // Geometry and type.
    let radius = tokens["radius"]["control"].as_f64().expect("token radius.control");
    writeln!(
        code,
        "\n/// Boswas UI token `radius.control`, in logical pixels.\npub const RADIUS_CONTROL: f32 = {radius:.1};"
    )
    .unwrap();
    let mut largest = [0f32; 2]; // largest size per weight: regular, semibold
    for (name, entry) in STYLES {
        let style = tokens["type"]["ramp"][entry].as_array().unwrap_or_else(|| panic!("token type.ramp.{entry}"));
        let number = |i: usize| style.get(i).and_then(|v| v.as_f64()).unwrap_or_else(|| panic!("type.ramp.{entry}"));
        let (size, line, weight) = (number(0), number(1), number(2));
        let semibold = weight >= 600.0;
        largest[semibold as usize] = largest[semibold as usize].max(size as f32);
        writeln!(
            code,
            "/// Boswas UI token `type.ramp.{entry}`: size and line height in logical pixels.\n\
             pub const {name}: TextStyle = TextStyle {{ size: {size:.1}, line: {line:.1}, weight: Weight::{} }};",
            if semibold { "SemiBold" } else { "Regular" }
        )
        .unwrap();
    }

    // Motion: the durations and timing curves of the token file.
    let motion = &tokens["motion"];
    for (name, key) in [("MOTION_FAST", "fast-ms"), ("MOTION_NORMAL", "normal-ms"), ("MOTION_SLOW", "slow-ms")] {
        let ms = motion[key].as_f64().unwrap_or_else(|| panic!("token motion.{key}"));
        writeln!(code, "/// Boswas UI token `motion.{key}`, in seconds.\npub const {name}: f32 = {};", ms / 1000.0)
            .unwrap();
    }
    for (name, key) in [("DECELERATE", "decelerate"), ("ACCELERATE", "accelerate"), ("STANDARD", "standard")] {
        let curve = motion["curves"][key].as_array().unwrap_or_else(|| panic!("token motion.curves.{key}"));
        let p: Vec<f64> = curve.iter().map(|v| v.as_f64().expect("a number")).collect();
        assert!(p.len() == 4 && (0.0..=1.0).contains(&p[0]) && (0.0..=1.0).contains(&p[2]), "motion.curves.{key}");
        writeln!(
            code,
            "/// Boswas UI token `motion.curves.{key}`: a cubic Bézier timing curve.\n\
             pub const {name}: Curve = Curve([{:?}, {:?}, {:?}, {:?}]);",
            p[0] as f32, p[1] as f32, p[2] as f32, p[3] as f32
        )
        .unwrap();
    }

    // The mark.
    mark(&mut code, &out, &mark_svg);

    // Glyph outlines: printable ASCII in two weights.
    let (family, licence, regular, semibold) = match find_inter() {
        Some((regular, semibold)) => ("Inter", "SIL OFL 1.1, from the Debian package fonts-inter", regular, semibold),
        None => {
            if env::var("BOSWAS_BOOTSPLASH_REQUIRE_INTER").is_ok_and(|v| v == "1") {
                panic!(
                    "Inter-Regular and Inter-SemiBold (.otf or .ttf) were not found in {INTER_DIRS:?}: \
                     install fonts-inter or set BOSWAS_BOOTSPLASH_INTER_DIR"
                );
            }
            println!(
                "cargo:warning=Inter is not installed (Debian package fonts-inter): the boot screen's text is \
                 built from Orbitron instead. Install it, or set BOSWAS_BOOTSPLASH_INTER_DIR, and rebuild."
            );
            let dir = desktop.join("fonts/orbitron/static");
            ("Orbitron", "SIL OFL 1.1", dir.join("Orbitron-Medium.ttf"), dir.join("Orbitron-SemiBold.ttf"))
        }
    };
    writeln!(
        code,
        "\n/// The typeface the glyph outlines were taken from ({licence}).\npub const TYPEFACE: &str = \"{family}\";"
    )
    .unwrap();
    for (name, path, size) in [("REGULAR", &regular, largest[0]), ("SEMIBOLD", &semibold, largest[1])] {
        println!("cargo:rerun-if-changed={}", path.display());
        face(&mut code, name, path, size * MAX_UNIT);
    }

    fs::write(out.join("assets.rs"), code).expect("write assets.rs");
}

/// The Inter Regular and SemiBold font files, when the build machine has
/// them: in the directory `BOSWAS_BOOTSPLASH_INTER_DIR` names if it is set
/// (and nowhere else), otherwise where `fonts-inter` installs them.
fn find_inter() -> Option<(PathBuf, PathBuf)> {
    let dirs: Vec<PathBuf> = match env::var_os("BOSWAS_BOOTSPLASH_INTER_DIR") {
        Some(dir) => vec![PathBuf::from(dir)],
        None => INTER_DIRS.iter().map(PathBuf::from).collect(),
    };
    for dir in dirs {
        for extension in ["otf", "ttf"] {
            let regular = dir.join(format!("Inter-Regular.{extension}"));
            let semibold = dir.join(format!("Inter-SemiBold.{extension}"));
            if regular.is_file() && semibold.is_file() {
                return Some((regular, semibold));
            }
        }
    }
    None
}

/// Curves replaced by line segments. Every contour is closed; its last
/// point is not repeated.
struct Flattener {
    /// Largest distance between a curve and its segments.
    tolerance: f32,
    points: Vec<[f32; 2]>,
    ends: Vec<usize>,
    start: [f32; 2],
    current: [f32; 2],
}

impl Flattener {
    fn new(tolerance: f32) -> Self {
        Self { tolerance, points: Vec::new(), ends: Vec::new(), start: [0.0; 2], current: [0.0; 2] }
    }

    fn move_to(&mut self, p: [f32; 2]) {
        self.close();
        self.points.push(p);
        self.start = p;
        self.current = p;
    }

    fn line_to(&mut self, p: [f32; 2]) {
        if p != self.current {
            self.points.push(p);
        }
        self.current = p;
    }

    /// Enough segments that none is further than the tolerance from the
    /// curve: a curve's distance from its chord is at most an eighth of the
    /// square of the parameter step times its second derivative.
    fn steps(&self, bend: f32) -> usize {
        ((bend / self.tolerance).sqrt().ceil() as usize).clamp(1, 512)
    }

    fn quad_to(&mut self, c: [f32; 2], p: [f32; 2]) {
        let p0 = self.current;
        let bend = (p0[0] - 2.0 * c[0] + p[0]).hypot(p0[1] - 2.0 * c[1] + p[1]) / 4.0;
        let n = self.steps(bend);
        for i in 1..=n {
            let t = i as f32 / n as f32;
            let u = 1.0 - t;
            let at = |k: usize| u * u * p0[k] + 2.0 * u * t * c[k] + t * t * p[k];
            self.line_to(if i == n { p } else { [at(0), at(1)] });
        }
    }

    fn cubic_to(&mut self, c1: [f32; 2], c2: [f32; 2], p: [f32; 2]) {
        let p0 = self.current;
        let dd = |a: [f32; 2], b: [f32; 2], c: [f32; 2]| (a[0] - 2.0 * b[0] + c[0]).hypot(a[1] - 2.0 * b[1] + c[1]);
        let bend = 0.75 * dd(p0, c1, c2).max(dd(c1, c2, p));
        let n = self.steps(bend);
        for i in 1..=n {
            let t = i as f32 / n as f32;
            let u = 1.0 - t;
            let at =
                |k: usize| u * u * u * p0[k] + 3.0 * u * u * t * c1[k] + 3.0 * u * t * t * c2[k] + t * t * t * p[k];
            self.line_to(if i == n { p } else { [at(0), at(1)] });
        }
    }

    fn close(&mut self) {
        let begun = self.ends.last().copied().unwrap_or(0);
        if self.points.len() > begun && self.points.last() == Some(&self.start) && self.points.len() - begun > 1 {
            self.points.pop();
        }
        match self.points.len() - begun {
            0 => {}
            1 | 2 => self.points.truncate(begun), // no area
            _ => self.ends.push(self.points.len()),
        }
        self.current = self.start;
    }

    fn finish(mut self) -> (Vec<[f32; 2]>, Vec<usize>) {
        self.close();
        (self.points, self.ends)
    }
}

impl ttf_parser::OutlineBuilder for Flattener {
    fn move_to(&mut self, x: f32, y: f32) {
        Flattener::move_to(self, [x, y]);
    }
    fn line_to(&mut self, x: f32, y: f32) {
        Flattener::line_to(self, [x, y]);
    }
    fn quad_to(&mut self, x1: f32, y1: f32, x: f32, y: f32) {
        Flattener::quad_to(self, [x1, y1], [x, y]);
    }
    fn curve_to(&mut self, x1: f32, y1: f32, x2: f32, y2: f32, x: f32, y: f32) {
        Flattener::cubic_to(self, [x1, y1], [x2, y2], [x, y]);
    }
    fn close(&mut self) {
        Flattener::close(self);
    }
}

/// `[x0, y0, x1, y1]` of a set of points.
fn bounds(points: &[[f32; 2]]) -> [f32; 4] {
    let mut b = [f32::MAX, f32::MAX, f32::MIN, f32::MIN];
    for p in points {
        b = [b[0].min(p[0]), b[1].min(p[1]), b[2].max(p[0]), b[3].max(p[1])];
    }
    if points.is_empty() {
        [0.0; 4]
    } else {
        b
    }
}

fn union(a: [f32; 4], b: [f32; 4]) -> [f32; 4] {
    [a[0].min(b[0]), a[1].min(b[1]), a[2].max(b[2]), a[3].max(b[3])]
}

/// An outline as Rust source: points, contour ends and bounds, numbers with
/// `decimals` places.
fn outline_code(points: &[[f32; 2]], ends: &[usize], decimals: usize) -> String {
    let mut s = String::from("Outline { points: &[");
    for p in points {
        write!(s, "[{:.*}, {:.*}],", decimals, p[0], decimals, p[1]).unwrap();
    }
    s.push_str("], ends: &[");
    for e in ends {
        write!(s, "{e},").unwrap();
    }
    let b = bounds(points);
    write!(
        s,
        "], bounds: [{:.*}, {:.*}, {:.*}, {:.*}] }}",
        decimals, b[0], decimals, b[1], decimals, b[2], decimals, b[3]
    )
    .unwrap();
    s
}

/// The parts of the mark, in the order of its paths: the format of the mark
/// (`desktop/branding/tools/build_mark.py`) has the gear, the arc, the
/// command prompt and the cursor, in that order.
const PARTS: [&str; 4] = ["Gear", "Arc", "Prompt", "Cursor"];

struct MarkShape {
    colour: Colour,
    opacity: f32,
    even_odd: bool,
    points: Vec<[f32; 2]>,
    ends: Vec<usize>,
}

fn collect_paths(group: &usvg::Group, shapes: &mut Vec<MarkShape>, tolerance: f32) {
    for node in group.children() {
        match node {
            usvg::Node::Group(group) => {
                assert!(group.opacity().get() == 1.0, "the mark's groups are opaque (format of the mark)");
                collect_paths(group, shapes, tolerance);
            }
            usvg::Node::Path(path) => {
                assert!(path.stroke().is_none(), "the mark is filled paths only (no strokes)");
                let Some(fill) = path.fill() else { continue };
                let usvg::Paint::Color(c) = fill.paint() else {
                    panic!("the mark's paths are flat colours (no gradients, no patterns: format of the mark)")
                };
                let t = path.abs_transform();
                let map = |p: usvg::tiny_skia_path::Point| {
                    let mut p = p;
                    t.map_point(&mut p);
                    [p.x, p.y]
                };
                let mut flat = Flattener::new(tolerance);
                for segment in path.data().segments() {
                    match segment {
                        PathSegment::MoveTo(p) => flat.move_to(map(p)),
                        PathSegment::LineTo(p) => flat.line_to(map(p)),
                        PathSegment::QuadTo(c, p) => flat.quad_to(map(c), map(p)),
                        PathSegment::CubicTo(c1, c2, p) => flat.cubic_to(map(c1), map(c2), map(p)),
                        PathSegment::Close => flat.close(),
                    }
                }
                let (points, ends) = flat.finish();
                shapes.push(MarkShape {
                    colour: (c.red, c.green, c.blue),
                    opacity: fill.opacity().get(),
                    even_odd: fill.rule() == usvg::FillRule::EvenOdd,
                    points,
                    ends,
                });
            }
            usvg::Node::Image(_) | usvg::Node::Text(_) => panic!("the mark is filled paths only (no images, no text)"),
        }
    }
}

/// Angle of a point round a centre, in degrees clockwise from 12 o'clock
/// (y points down), in 0..360.
fn clock_angle(p: [f32; 2], centre: [f32; 2]) -> f32 {
    (p[0] - centre[0]).atan2(centre[1] - p[1]).to_degrees().rem_euclid(360.0)
}

fn distance(p: [f32; 2], centre: [f32; 2]) -> f32 {
    (p[0] - centre[0]).hypot(p[1] - centre[1])
}

/// The nearest and the farthest of `points` from `centre`.
fn radii(points: &[[f32; 2]], centre: [f32; 2]) -> (f32, f32) {
    points.iter().map(|&p| distance(p, centre)).fold((f32::MAX, 0.0), |(near, far), d| (near.min(d), far.max(d)))
}

/// The arc: a band round a centre, open on one side. Its outer radius is
/// half its larger extent; of the centres that radius allows (the band
/// reaching its full extent on the three closed sides), the one the band's
/// points are farthest from no more than the radius. Returns the centre, the
/// radius of the band's middle, and the angles it covers: from `start`
/// over `span` degrees, clockwise or not, beginning at its upper end (the
/// sweep of the intro starts there).
fn arc_geometry(points: &[[f32; 2]]) -> ([f32; 2], f32, f32, f32, bool) {
    let b = bounds(points);
    let outer = (b[2] - b[0]).max(b[3] - b[1]) / 2.0;
    let (mx, my) = ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0);
    let candidates = [[b[0] + outer, my], [b[2] - outer, my], [mx, b[1] + outer], [mx, b[3] - outer]];
    let centre = candidates
        .into_iter()
        .min_by(|a, c| radii(points, *a).1.total_cmp(&radii(points, *c).1))
        .expect("four candidates");
    let (near, far) = radii(points, centre);
    // The angles its points cover: all but the widest gap between them.
    let mut angles: Vec<f32> = points.iter().map(|&p| clock_angle(p, centre)).collect();
    angles.sort_by(f32::total_cmp);
    let mut gap = (angles[0] + 360.0 - angles[angles.len() - 1], angles[angles.len() - 1], angles[0]);
    for pair in angles.windows(2) {
        if pair[1] - pair[0] > gap.0 {
            gap = (pair[1] - pair[0], pair[0], pair[1]);
        }
    }
    // Clockwise from the end of the gap (gap.2) round to its start (gap.1).
    let span = 360.0 - gap.0;
    let height = |angle: f32| centre[1] - far * angle.to_radians().cos();
    if height(gap.1) < height(gap.2) {
        // The upper end is where the clockwise run ends: the sweep runs back.
        (centre, (near + far) / 2.0, gap.1, span, false)
    } else {
        (centre, (near + far) / 2.0, gap.2, span, true)
    }
}

/// The mark: its paths with their colours, and the geometry of its parts.
fn mark(code: &mut String, out: &Path, svg: &Path) {
    let tree = usvg::Tree::from_str(&read_text(svg), &usvg::Options::default())
        .unwrap_or_else(|e| panic!("{}: {e}", svg.display()));
    let size = tree.size();
    assert!(size.width() == size.height(), "the mark's view box is square (format of the mark)");
    // Fine enough at the largest size the mark is drawn at.
    let largest_px = MARK_MAX * MAX_UNIT;
    let mut shapes = Vec::new();
    collect_paths(tree.root(), &mut shapes, FLATNESS_PX * size.height() / largest_px);
    assert!(
        shapes.len() == PARTS.len() && shapes.iter().all(|s| !s.points.is_empty()),
        "{}: the mark is four filled paths, gear, arc, prompt and cursor (format of the mark); found {}",
        svg.display(),
        shapes.len()
    );
    let [gear, arc, prompt, cursor] = &shapes[..] else { unreachable!() };

    let ink = shapes.iter().map(|s| bounds(&s.points)).reduce(union).unwrap();
    // The gear is round: its centre is the middle of its extent, its radii
    // the nearest and the farthest of its points (the inner edge of its
    // ring and the corners of its teeth).
    let gb = bounds(&gear.points);
    let gear_centre = [(gb[0] + gb[2]) / 2.0, (gb[1] + gb[3]) / 2.0];
    let (gear_inner, gear_outer) = radii(&gear.points, gear_centre);
    let (arc_centre, arc_radius, arc_start, arc_span, clockwise) = arc_geometry(&arc.points);

    writeln!(code, "\n/// The official Boswas OS mark (`desktop/branding/boswas-os-mark.svg`), as vector geometry.")
        .unwrap();
    writeln!(
        code,
        "pub static MARK: Mark = Mark {{\n    view: {:?},\n    ink: {:?},\n    shapes: &[",
        size.width(),
        ink
    )
    .unwrap();
    for (shape, part) in shapes.iter().zip(PARTS) {
        let (r, g, b) = shape.colour;
        writeln!(
            code,
            "        Shape {{ part: Part::{part}, colour: Rgb::new({r}, {g}, {b}), opacity: {:?}, even_odd: {}, \
             outline: {} }},",
            shape.opacity,
            shape.even_odd,
            outline_code(&shape.points, &shape.ends, 3)
        )
        .unwrap();
    }
    writeln!(code, "    ],").unwrap();
    writeln!(code, "    gear: Gear {{ centre: {gear_centre:?}, inner: {gear_inner:?}, outer: {gear_outer:?} }},")
        .unwrap();
    writeln!(
        code,
        "    arc: Arc {{ centre: {arc_centre:?}, radius: {arc_radius:?}, start: {arc_start:?}, span: {arc_span:?}, \
         clockwise: {clockwise} }},"
    )
    .unwrap();
    writeln!(code, "    prompt: {:?},\n    cursor: {:?},", bounds(&prompt.points), bounds(&cursor.points)).unwrap();
    writeln!(code, "}};").unwrap();

    // The reference rendering for the tests: premultiplied RGBA8, the whole
    // view box at REFERENCE_PX square.
    let mut pixmap = tiny_skia::Pixmap::new(REFERENCE_PX, REFERENCE_PX).expect("pixmap");
    let scale = REFERENCE_PX as f32 / size.width();
    resvg::render(&tree, tiny_skia::Transform::from_scale(scale, scale), &mut pixmap.as_mut());
    fs::write(out.join("mark-reference.rgba"), pixmap.data()).expect("write mark-reference.rgba");
    writeln!(
        code,
        "\n/// Size of the reference rendering of the mark (tests only).\n#[cfg(test)]\npub const MARK_REFERENCE_PX: u32 = {REFERENCE_PX};"
    )
    .unwrap();
}

/// The pair kerning of a font's `kern` feature for printable ASCII, in font
/// units: (left, right, adjustment).
fn kerning(face: &ttf_parser::Face, glyphs: &[(u8, ttf_parser::GlyphId)]) -> Vec<(u8, u8, i32)> {
    use ttf_parser::gpos::{PairAdjustment, PositioningSubtable};
    let Some(gpos) = face.tables().gpos else { return Vec::new() };
    let mut lookups: Vec<u16> = Vec::new();
    for feature in gpos.features {
        if &feature.tag.to_bytes() == b"kern" {
            for index in feature.lookup_indices {
                if !lookups.contains(&index) {
                    lookups.push(index);
                }
            }
        }
    }
    lookups.sort_unstable();
    let mut pairs = Vec::new();
    for &(left, first) in glyphs {
        for &(right, second) in glyphs {
            let mut adjust = 0i32;
            for &index in &lookups {
                let Some(lookup) = gpos.lookups.get(index) else { continue };
                for subtable in lookup.subtables.into_iter::<PositioningSubtable>() {
                    let PositioningSubtable::Pair(pair) = subtable else { continue };
                    let Some(covered) = pair.coverage().get(first) else { continue };
                    // The first subtable that applies to the pair is used:
                    // a list of pairs applies when it names the second
                    // glyph, a class table whenever it covers the first.
                    let value = match pair {
                        PairAdjustment::Format1 { sets, .. } => {
                            match sets.get(covered).and_then(|set| set.get(second)) {
                                Some(values) => values.0.x_advance,
                                None => continue,
                            }
                        }
                        PairAdjustment::Format2 { classes, matrix, .. } => {
                            matrix.get((classes.0.get(first), classes.1.get(second))).map_or(0, |v| v.0.x_advance)
                        }
                    };
                    adjust += i32::from(value);
                    break;
                }
            }
            if adjust != 0 {
                pairs.push((left, right, adjust));
            }
        }
    }
    pairs
}

/// The printable ASCII glyphs of one font as outlines in em units (y up),
/// flattened finely enough for `largest_px`, emitted as the face `name`.
fn face(code: &mut String, name: &str, path: &Path, largest_px: f32) {
    let bytes = fs::read(path).unwrap_or_else(|e| panic!("{}: {e}", path.display()));
    let face = ttf_parser::Face::parse(&bytes, 0).unwrap_or_else(|e| panic!("{}: {e}", path.display()));
    let em = face.units_per_em() as f32;
    let tolerance = FLATNESS_PX * em / largest_px; // in font units
    let glyphs: Vec<(u8, ttf_parser::GlyphId)> = (FIRST_CHAR..=LAST_CHAR)
        .map(|ch| {
            let id = face
                .glyph_index(ch as char)
                .unwrap_or_else(|| panic!("{}: no glyph for {:?}", path.display(), ch as char));
            (ch, id)
        })
        .collect();
    let mut table = String::new();
    for &(_, id) in &glyphs {
        let advance = face.glyph_hor_advance(id).unwrap_or(0) as f32 / em;
        let mut flat = Flattener::new(tolerance);
        face.outline_glyph(id, &mut flat);
        let (points, ends) = flat.finish();
        let points: Vec<[f32; 2]> = points.iter().map(|p| [p[0] / em, p[1] / em]).collect();
        writeln!(table, "        Glyph {{ advance: {advance:.5}, outline: {} }},", outline_code(&points, &ends, 5))
            .unwrap();
    }
    let mut kerns = String::new();
    for (left, right, adjust) in kerning(&face, &glyphs) {
        write!(kerns, "({left}, {right}, {:.5}),", adjust as f32 / em).unwrap();
    }
    let source = path.file_name().and_then(|n| n.to_str()).unwrap_or("font");
    writeln!(
        code,
        "\n/// Glyph outlines: printable ASCII of {source}.\n\
         pub static {name}: Face = Face {{\n    ascent: {:.5},\n    descent: {:.5},\n    first: {FIRST_CHAR},\n    \
         last: {LAST_CHAR},\n    glyphs: &[\n{table}    ],\n    kerning: &[{kerns}],\n}};",
        face.ascender() as f32 / em,
        face.descender() as f32 / em,
    )
    .unwrap();
}

fn read_text(path: &Path) -> String {
    fs::read_to_string(path).unwrap_or_else(|e| panic!("{}: {e}", path.display()))
}

fn hex_colour(token: &str, hex: &str) -> Colour {
    let hex = hex.strip_prefix('#').unwrap_or_else(|| panic!("token {token} is not #RRGGBB: {hex}"));
    assert!(hex.len() == 6 && hex.is_ascii(), "token {token} is not #RRGGBB: {hex}");
    let channel = |i: usize| u8::from_str_radix(&hex[i..i + 2], 16).unwrap_or_else(|_| panic!("token {token}: {hex}"));
    (channel(0), channel(2), channel(4))
}

/// Resolve a colour in the token file: `brand.NAME` (for example
/// `brand.boot-black`), `family.shade` (`neutral.950`), a plain name
/// (`white`), or `@role` of the dark theme.
fn token_colour(tokens: &serde_json::Value, token: &str) -> Colour {
    if let Some(role) = token.strip_prefix('@') {
        let reference = tokens["semantic"]["dark"][role]
            .as_str()
            .unwrap_or_else(|| panic!("token semantic.dark.{role} is missing from desktop/ui/tokens.json"));
        return token_colour(tokens, reference);
    }
    let value = match token.split_once('.') {
        Some(("brand", name)) => &tokens["brand"][name],
        Some((family, shade)) => &tokens["color"][family][shade],
        None => &tokens["color"][token],
    };
    let hex = value.as_str().unwrap_or_else(|| panic!("token {token} is missing from desktop/ui/tokens.json"));
    hex_colour(token, hex)
}
