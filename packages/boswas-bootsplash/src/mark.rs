//! The mark, drawn from its vector geometry at the exact size and position
//! of each frame, and at any stage of its intro and sign-off.
//!
//! Each path is rasterised with exact-area coverage ([`crate::raster`]) by
//! its own fill rule (the gear's ring is even-odd) and filled with its flat
//! colour; the paths are composed back to front, as in the SVG.
//!
//! The intro moves the parts as the geometry allows (see
//! [`crate::assets::Mark`]): the gear comes in with the opacity and the size
//! of the whole mark (the scene's, about the gear's centre; it is never
//! turned); the arc is revealed by a soft-edged sweep round its centre from
//! its upper end to its lower end; the prompt fades in as it moves the last
//! [`PROMPT_SLIDE`] units from the left. The cursor is drawn on its own
//! ([`MarkPainter::paint_cursor`]), so that its blink repaints its own few
//! pixels and the light round it ([`Glow`]), not the mark.

use crate::assets::{Part, MARK};
use crate::gfx::{bounding_rect, Image, Rect};
use crate::motion::Assembly;
use crate::raster::{FillRule, Rasteriser};

/// Width of the arc's leading edge while it sweeps round, in degrees.
const FEATHER: f32 = 14.0;
/// How far the prompt slides in from the left, in the mark's units (the
/// view box is 256).
pub const PROMPT_SLIDE: f32 = 10.0;
/// How far the light round the cursor reaches beyond its edge, in heights
/// of the cursor.
pub const GLOW_REACH: f32 = 1.4;

/// Where the mark is drawn: a point (u, v) of its view box is at
/// (x + u * scale, y + v * scale) on the display.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Pose {
    pub x: f32,
    pub y: f32,
    pub scale: f32,
}

/// The middle of the mark's ink, in its own units.
fn ink_centre() -> (f32, f32) {
    ((MARK.ink[0] + MARK.ink[2]) / 2.0, (MARK.ink[1] + MARK.ink[3]) / 2.0)
}

impl Pose {
    /// The pose that makes the mark's ink `height` pixels high, its middle at
    /// (`cx`, `cy`).
    pub fn centred(cx: f32, cy: f32, height: f32) -> Pose {
        let scale = height / (MARK.ink[3] - MARK.ink[1]);
        let (u, v) = ink_centre();
        Pose { x: cx - u * scale, y: cy - v * scale, scale }
    }

    /// Where a point of the view box is on the display.
    pub fn map(&self, u: f32, v: f32) -> (f32, f32) {
        (self.x + u * self.scale, self.y + v * self.scale)
    }

    /// Where the middle of the ink is on the display.
    pub fn centre(&self) -> (f32, f32) {
        let (u, v) = ink_centre();
        self.map(u, v)
    }

    /// Height of the ink in pixels.
    pub fn height(&self) -> f32 {
        (MARK.ink[3] - MARK.ink[1]) * self.scale
    }

    /// Side of the mark's square view box in pixels.
    pub fn side(&self) -> f32 {
        MARK.view * self.scale
    }

    /// From this pose towards `to`, `t` of the way.
    pub fn lerp(self, to: Pose, t: f32) -> Pose {
        if t <= 0.0 {
            return self;
        }
        if t >= 1.0 {
            return to;
        }
        let mix = |a: f32, b: f32| a + (b - a) * t;
        Pose { x: mix(self.x, to.x), y: mix(self.y, to.y), scale: mix(self.scale, to.scale) }
    }

    /// The same, `k` times the size about the middle of the ink.
    pub fn grown(self, k: f32) -> Pose {
        if k == 1.0 {
            return self;
        }
        let (cx, cy) = self.centre();
        Pose::centred(cx, cy, self.height() * k)
    }

    /// The pixels a region `[x0, y0, x1, y1]` of the view box covers.
    pub fn rect_of(&self, b: [f32; 4]) -> Rect {
        let (x0, y0) = self.map(b[0], b[1]);
        let (x1, y1) = self.map(b[2], b[3]);
        bounding_rect(x0, y0, x1 - x0, y1 - y0, 1.0)
    }

    /// The pixels the mark can cover in this pose, whatever its assembly.
    pub fn rect(&self) -> Rect {
        self.rect_of(MARK.ink)
    }

    /// The pixels the cursor covers in this pose.
    pub fn cursor_rect(&self) -> Rect {
        self.rect_of(MARK.cursor)
    }

    /// The light round the cursor in this pose.
    pub fn glow(&self) -> Glow {
        let [x0, y0, x1, y1] = MARK.cursor;
        // The cursor is a bar with round ends: a line with a radius.
        let radius = (x1 - x0).min(y1 - y0) / 2.0;
        let (from, to) = if x1 - x0 >= y1 - y0 {
            let y = (y0 + y1) / 2.0;
            ((x0 + radius, y), (x1 - radius, y))
        } else {
            let x = (x0 + x1) / 2.0;
            ((x, y0 + radius), (x, y1 - radius))
        };
        let reach = GLOW_REACH * 2.0 * radius * self.scale;
        let rect = self.rect_of([x0, y0, x1, y1]);
        let rect = bounding_rect(
            rect.x as f32 - reach,
            rect.y as f32 - reach,
            rect.w as f32 + 2.0 * reach,
            rect.h as f32 + 2.0 * reach,
            0.0,
        );
        Glow { from: self.map(from.0, from.1), to: self.map(to.0, to.1), radius: radius * self.scale, reach, rect }
    }
}

/// The light round the cursor, in display pixels: the middle line of the
/// cursor (`from`, `to`) and its half height, how far the light reaches
/// beyond its edge, and the pixels the light covers.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Glow {
    pub from: (f32, f32),
    pub to: (f32, f32),
    pub radius: f32,
    pub reach: f32,
    pub rect: Rect,
}

impl Glow {
    /// How strong the light is at a point: full at the cursor's edge (and
    /// under it), falling off smoothly to nothing at `reach` beyond it.
    #[inline]
    pub fn at(&self, x: f32, y: f32) -> f32 {
        let (dx, dy) = (self.to.0 - self.from.0, self.to.1 - self.from.1);
        let length2 = dx * dx + dy * dy;
        let t = if length2 > 0.0 {
            (((x - self.from.0) * dx + (y - self.from.1) * dy) / length2).clamp(0.0, 1.0)
        } else {
            0.0
        };
        let (nx, ny) = (self.from.0 + dx * t, self.from.1 + dy * t);
        let beyond = ((x - nx).hypot(y - ny) - self.radius).max(0.0);
        let q = 1.0 - beyond / self.reach.max(f32::EPSILON);
        if q > 0.0 {
            q * q
        } else {
            0.0
        }
    }
}

/// Draws the mark.
#[derive(Default)]
pub struct MarkPainter {
    raster: Rasteriser,
    /// The picture being composed: premultiplied, in 0..=255.
    layer: Vec<[f32; 4]>,
}

impl MarkPainter {
    pub fn new() -> Self {
        Self::default()
    }

    /// Draw the mark but its cursor at `pose`, drawn as far as `assembly`
    /// says, into `image` (premultiplied RGBA8), which then covers
    /// `pose.rect()`.
    pub fn paint(&mut self, pose: Pose, assembly: Assembly, image: &mut Image) {
        self.compose(pose, pose.rect(), assembly, |part| part != Part::Cursor, image);
    }

    /// Draw the cursor alone at `pose` into `image`, which then covers
    /// `pose.cursor_rect()`.
    pub fn paint_cursor(&mut self, pose: Pose, image: &mut Image) {
        self.compose(pose, pose.cursor_rect(), Assembly::DONE, |part| part == Part::Cursor, image);
    }

    fn compose(
        &mut self,
        pose: Pose,
        area: Rect,
        assembly: Assembly,
        wanted: impl Fn(Part) -> bool,
        image: &mut Image,
    ) {
        let (w, h) = (area.w.max(0) as usize, area.h.max(0) as usize);
        self.layer.clear();
        self.layer.resize(w * h, [0.0; 4]);
        let inv = 1.0 / pose.scale.max(f32::EPSILON);
        let arc = assembly.arc.clamp(0.0, 1.0);
        let prompt = assembly.prompt.clamp(0.0, 1.0);
        for shape in MARK.shapes.iter().filter(|shape| wanted(shape.part)) {
            // The prompt slides in from the left as it fades in.
            let (shift, fade) = match shape.part {
                Part::Arc if arc <= 0.0 => continue,
                Part::Prompt if prompt <= 0.0 => continue,
                Part::Prompt => (-(1.0 - prompt) * PROMPT_SLIDE, prompt),
                _ => (0.0, 1.0),
            };
            let b = shape.outline.bounds;
            let bounds = pose.rect_of([b[0] + shift, b[1], b[2] + shift, b[3]]).intersect(&area);
            self.raster.begin(bounds);
            for contour in shape.outline.contours() {
                self.raster.contour(contour.iter().map(|p| pose.map(p[0] + shift, p[1])));
            }
            let rule = if shape.even_odd { FillRule::EvenOdd } else { FillRule::NonZero };
            let coverage = self.raster.finish_with(rule);
            if shape.part == Part::Arc && arc < 1.0 {
                sweep(coverage, bounds, pose, inv, arc * (MARK.arc.span + FEATHER));
            }

            // Fill: the shape's colour at each covered pixel, over what is beneath.
            let alpha = (shape.opacity * fade).clamp(0.0, 1.0);
            let c = shape.colour;
            let src = [c.r as f32 * alpha, c.g as f32 * alpha, c.b as f32 * alpha, 255.0 * alpha];
            let bounds = self.raster.area();
            let coverage = self.raster.coverage();
            for row in 0..bounds.h.max(0) as usize {
                let line = &coverage[row * bounds.w as usize..(row + 1) * bounds.w as usize];
                let out = (bounds.y - area.y) as usize * w + row * w + (bounds.x - area.x) as usize;
                for (col, &cover) in line.iter().enumerate() {
                    if cover <= 0.0 {
                        continue;
                    }
                    let dst = &mut self.layer[out + col];
                    let keep = 1.0 - alpha * cover;
                    for k in 0..4 {
                        dst[k] = src[k] * cover + dst[k] * keep;
                    }
                }
            }
        }

        image.width = w as u32;
        image.height = h as u32;
        image.data.clear();
        image.data.reserve(w * h * 4);
        for px in &self.layer {
            // Rounded (the values are positive, and the cast saturates);
            // premultiplied colour never exceeds its alpha.
            let a = (px[3] + 0.5) as u8;
            for &channel in &px[..3] {
                image.data.push(((channel + 0.5) as u8).min(a));
            }
            image.data.push(a);
        }
    }
}

/// Reveal the arc up to `revealed` degrees from its upper end, the way it
/// runs, with a soft leading edge.
fn sweep(coverage: &mut [f32], bounds: Rect, pose: Pose, inv: f32, revealed: f32) {
    let arc = MARK.arc;
    let w = bounds.w.max(0) as usize;
    if w == 0 {
        return;
    }
    // Angles in the opening count from the nearer end of the arc: the edge
    // pixels just beyond the round end at the start come in with it.
    let half_gap = (360.0 - arc.span) / 2.0;
    for (row, line) in coverage.chunks_mut(w).enumerate() {
        let v = ((bounds.y + row as i32) as f32 + 0.5 - pose.y) * inv;
        for (col, c) in line.iter_mut().enumerate() {
            if *c <= 0.0 {
                continue;
            }
            let u = ((bounds.x + col as i32) as f32 + 0.5 - pose.x) * inv;
            let angle = (u - arc.centre[0]).atan2(arc.centre[1] - v).to_degrees();
            let turned = if arc.clockwise { angle - arc.start } else { arc.start - angle };
            let along = (turned + half_gap).rem_euclid(360.0) - half_gap;
            *c *= ((revealed - along) / FEATHER).clamp(0.0, 1.0);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::assets::{MARK_REFERENCE, MARK_REFERENCE_PX};

    /// The mark drawn so that its whole view box fills `side` pixels from
    /// the origin, as the reference rendering does, with its cursor.
    fn draw(side: f32, assembly: Assembly) -> (Image, Rect) {
        let pose = Pose { x: 0.0, y: 0.0, scale: side / MARK.view };
        let mut painter = MarkPainter::new();
        let (mut image, mut cursor) = (Image::default(), Image::default());
        painter.paint(pose, assembly, &mut image);
        painter.paint_cursor(pose, &mut cursor);
        // The cursor over the rest, as the scene draws it.
        let (rect, at) = (pose.rect(), pose.cursor_rect());
        for y in 0..at.h {
            for x in 0..at.w {
                let s = &cursor.data[((y * at.w + x) * 4) as usize..][..4];
                let i = (((at.y + y - rect.y) * rect.w + (at.x + x - rect.x)) * 4) as usize;
                let keep = 255 - s[3] as u32;
                for (d, &c) in image.data[i..i + 4].iter_mut().zip(s) {
                    *d = (c as u32 + (*d as u32 * keep + 127) / 255).min(255) as u8;
                }
            }
        }
        (image, rect)
    }

    /// Alpha of a pixel of an image that covers `rect`.
    fn alpha_at(image: &Image, rect: Rect, x: i32, y: i32) -> u8 {
        if !rect.contains(&Rect::new(x, y, 1, 1)) {
            return 0;
        }
        image.data[(((y - rect.y) * rect.w + (x - rect.x)) * 4 + 3) as usize]
    }

    /// The area the mark but its cursor covers, in its own units.
    fn ink_area() -> f32 {
        MARK.shapes
            .iter()
            .filter(|s| s.part != Part::Cursor)
            .map(|s| if s.even_odd { s.outline.even_odd_area() } else { s.outline.area() })
            .sum()
    }

    #[test]
    fn the_mark_looks_as_the_system_renders_it() {
        // Compared with resvg's rendering of the same SVG at the same size:
        // the same colours, as much ink, and the same edges to within the
        // difference between two ways of anti-aliasing (resvg's is
        // supersampled, this one exact). The gear's ring is a ring.
        let px = MARK_REFERENCE_PX as i32;
        let (image, rect) = draw(px as f32, Assembly::DONE);
        let (mut total, mut worst, mut opaque, mut edges) = (0u64, 0u8, 0, 0);
        let (mut ink, mut reference_ink) = (0u64, 0u64);
        for y in 0..px {
            for x in 0..px {
                let reference = &MARK_REFERENCE[((y * px + x) * 4) as usize..][..4];
                let ours: [u8; 4] = if rect.contains(&Rect::new(x, y, 1, 1)) {
                    let i = (((y - rect.y) * rect.w + (x - rect.x)) * 4) as usize;
                    image.data[i..i + 4].try_into().unwrap()
                } else {
                    [0; 4]
                };
                for k in 0..4 {
                    let d = ours[k].abs_diff(reference[k]);
                    total += d as u64;
                    worst = worst.max(d);
                }
                ink += ours[3] as u64;
                reference_ink += reference[3] as u64;
                let partial = |a: u8| a > 0 && a < 255;
                edges += usize::from(partial(ours[3]) || partial(reference[3]));
                if reference[3] == 255 && ours[3] == 255 {
                    opaque += 1;
                    // Inside the shapes, the flat colours agree.
                    for k in 0..3 {
                        assert!(ours[k].abs_diff(reference[k]) <= 1, "({x}, {y}): {ours:?} vs {reference:?}");
                    }
                } else if reference[3] == 0 {
                    assert!(ours[3] < 128, "({x}, {y}): ink where resvg has none: {ours:?}");
                }
            }
        }
        // As much ink, to a tenth of a percent: the hole in the gear is a hole.
        let share = ink as f64 / reference_ink as f64;
        assert!((share - 1.0).abs() < 0.001, "{ink} vs {reference_ink}");
        // The differences are at the edges, and small there.
        let per_edge = total as f64 / (edges * 4) as f64;
        assert!(per_edge < 12.0, "{per_edge:.2} levels on average at {edges} edge pixels");
        assert!(worst < 70, "largest difference {worst} (anti-aliased edges)");
        assert!(opaque > px * px / 6, "{opaque} opaque pixels");
        // The rest of the pixels are premultiplied.
        assert!(image.data.chunks_exact(4).all(|p| p[0] <= p[3] && p[1] <= p[3] && p[2] <= p[3]));
    }

    #[test]
    fn it_is_drawn_at_any_size_and_position() {
        for height in [24.0f32, 77.5, 173.0, 640.0] {
            let pose = Pose::centred(500.3, 400.7, height);
            assert!((pose.height() - height).abs() < 1e-3);
            let (cx, cy) = pose.centre();
            assert!((cx - 500.3).abs() < 1e-3 && (cy - 400.7).abs() < 1e-3);
            // The middle of the ink is the gear's centre.
            let gear = pose.map(MARK.gear.centre[0], MARK.gear.centre[1]);
            assert!((gear.0 - cx).abs() < 1e-3 && (gear.1 - cy).abs() < 1e-3);
            let mut image = Image::default();
            MarkPainter::new().paint(pose, Assembly::DONE, &mut image);
            let rect = pose.rect();
            assert_eq!((image.width, image.height), (rect.w as u32, rect.h as u32));
            // The teeth reach every side of the box.
            let a = |x: i32, y: i32| alpha_at(&image, rect, x, y);
            let mid = (rect.y + rect.h / 2, rect.x + rect.w / 2);
            assert!((rect.y..rect.bottom()).any(|y| a(rect.x + 1, y) > 0), "left at {height}");
            assert!((rect.y..rect.bottom()).any(|y| a(rect.right() - 2, y) > 0), "right at {height}");
            assert!((rect.x..rect.right()).any(|x| a(x, rect.y + 1) > 0 && a(x, rect.bottom() - 2) > 0));
            assert_eq!(a(mid.1, rect.y), 0, "a margin at the top at {height}");
            // As much ink as the outlines enclose.
            let covered: f64 = image.data.chunks_exact(4).map(|p| p[3] as f64 / 255.0).sum();
            let expected = (ink_area() * pose.scale * pose.scale) as f64;
            assert!((covered - expected).abs() < expected * 0.02 + 2.0, "{covered} vs {expected} at {height}");
        }
    }

    #[test]
    fn the_intro_moves_the_parts() {
        let side = 256.0; // one pixel per unit
        let alpha = |a: Assembly, x: i32, y: i32| {
            let (image, rect) = draw(side, a);
            alpha_at(&image, rect, x, y)
        };
        let opaque = |a: Assembly, x: i32, y: i32| alpha(a, x, y) > 200;
        let nothing = Assembly::NOTHING;
        // The gear is an outline: its body between the teeth and the tops of
        // the teeth are ink; the hollow inside them and the hole inside the
        // body are not.
        assert!(opaque(nothing, 163, 42) && opaque(nothing, 16, 128) && opaque(nothing, 128, 16));
        assert_eq!(alpha(nothing, 128, 36), 0, "a tooth is hollow");
        assert!(alpha(Assembly::DONE, 128, 60) == 0 && alpha(Assembly::DONE, 75, 75) == 0, "even-odd: a hole");
        // At first the gear alone (and the cursor, which the scene shows
        // when it is its time).
        let (image, rect) = draw(side, nothing);
        let gear_only = MARK.shapes[0].outline.even_odd_area() + MARK.shapes[3].outline.area();
        let covered: f32 = image.data.chunks_exact(4).map(|p| p[3] as f32 / 255.0).sum();
        assert!((covered - gear_only).abs() < gear_only * 0.01, "{covered} vs {gear_only} in {rect:?}");
        // The arc is drawn from its upper end over the top and the left
        // round to its lower end, like a C.
        let drawing = |arc: f32| Assembly { arc, prompt: 0.0 };
        let (top, left, bottom) = ((128, 72), (72, 128), (128, 184));
        let (upper_end, lower_end) = ((162, 84), (162, 171));
        assert!(!opaque(drawing(0.02), top.0, top.1) && alpha(drawing(0.06), upper_end.0, upper_end.1) > 0);
        assert!(alpha(drawing(0.9), lower_end.0, lower_end.1) == 0);
        assert!(opaque(drawing(0.3), top.0, top.1) && !opaque(drawing(0.3), left.0, left.1));
        assert!(opaque(drawing(0.6), left.0, left.1) && !opaque(drawing(0.6), bottom.0, bottom.1));
        assert!(opaque(drawing(1.0), bottom.0, bottom.1) && opaque(drawing(1.0), lower_end.0, lower_end.1));
        // The prompt slides in from the left as it fades in.
        let entering = |prompt: f32| Assembly { arc: 1.0, prompt };
        assert_eq!(alpha(entering(0.0), 124, 128), 0);
        let half = alpha(entering(0.5), 124, 128);
        assert!(half > 110 && half < 145, "{half}");
        assert_eq!(alpha(entering(0.5), 130, 128), 0, "still to the left");
        assert!(opaque(entering(1.0), 130, 128));
        // Assembled, it is the mark.
        let (whole, _) = draw(side, Assembly::DONE);
        let (again, _) = draw(side, Assembly { arc: 1.0, prompt: 1.0 });
        assert_eq!(whole.data, again.data);
        let (beyond, _) = draw(side, Assembly { arc: 7.0, prompt: 3.0 });
        assert_eq!(whole.data, beyond.data);
    }

    #[test]
    fn the_cursor_is_drawn_on_its_own_in_terminal_green() {
        let pose = Pose::centred(200.0, 150.0, 173.0);
        let mut painter = MarkPainter::new();
        let mut cursor = Image::default();
        painter.paint_cursor(pose, &mut cursor);
        let rect = pose.cursor_rect();
        assert_eq!((cursor.width, cursor.height), (rect.w as u32, rect.h as u32));
        let middle = ((rect.h / 2 * rect.w + rect.w / 2) * 4) as usize;
        assert_eq!(&cursor.data[middle..middle + 4], &[0x4A, 0xDE, 0x80, 0xFF]);
        // The rest of the mark has no cursor in it.
        let mut mark = Image::default();
        painter.paint(pose, Assembly::DONE, &mut mark);
        let whole = pose.rect();
        let (x, y) = (rect.x + rect.w / 2 - whole.x, rect.y + rect.h / 2 - whole.y);
        assert_eq!(mark.data[((y * whole.w + x) * 4 + 3) as usize], 0);
        assert!(whole.contains(&rect));
    }

    #[test]
    fn poses_move_and_grow() {
        let a = Pose::centred(100.0, 100.0, 100.0);
        let b = Pose::centred(300.0, 50.0, 50.0);
        assert_eq!(a.lerp(b, 0.0), a);
        let mid = a.lerp(b, 0.5);
        assert!((mid.height() - 75.0).abs() < 1e-3);
        let grown = a.grown(1.5);
        assert!((grown.height() - 150.0).abs() < 1e-3);
        let (cx, cy) = grown.centre();
        assert!((cx - 100.0).abs() < 1e-3 && (cy - 100.0).abs() < 1e-3, "grows about its middle");
        // The light round the cursor: inside the mark's box, full at the
        // cursor, gone at its reach.
        let glow = a.glow();
        assert!(a.rect().contains(&glow.rect) && glow.rect.contains(&a.cursor_rect()), "{glow:?}");
        let (x, y) = ((glow.from.0 + glow.to.0) / 2.0, glow.from.1);
        assert_eq!(glow.at(x, y), 1.0);
        assert!(glow.at(x, y - glow.radius) > 0.999);
        let half_way = glow.at(x, y + glow.radius + glow.reach / 2.0);
        assert!((half_way - 0.25).abs() < 1e-3, "{half_way}");
        assert_eq!(glow.at(x, y - glow.radius - glow.reach - 0.5), 0.0);
        assert_eq!(glow.at(glow.to.0 + glow.radius + glow.reach + 0.5, y), 0.0);
    }
}
