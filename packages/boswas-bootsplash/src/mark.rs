//! The mark, the twin arcs, drawn from its vector geometry at the exact size
//! and position of each frame, and at any stage of its intro and sign-off.
//!
//! Each path is rasterised with exact-area coverage ([`crate::raster`]) by
//! its own fill rule and filled with its flat colour; the paths are composed
//! back to front, as in the SVG: the back arch, then the front arch over it.
//!
//! The intro draws each arch from its left foot over its crown to its right
//! foot, the back one first: a soft-edged sweep round the middle between the
//! arch's feet reveals it (see [`crate::assets::Arch`]). The sign-off wipes
//! them back the same way, the front one first. The mark is never turned or
//! stretched; the scene fades it and lets it settle by a few percent.
//!
//! Behind the arches lies a soft light ([`Light`]), wider than the mark and
//! an item of its own on screen: while the system starts it breathes,
//! slowly, and a step of that repaints its own rectangle with the mark as
//! it was last drawn.

use crate::assets::{Arch, MARK};
use crate::gfx::{bounding_rect, Image, Rect};
use crate::motion::Assembly;
use crate::raster::{FillRule, Rasteriser};

/// Width of an arch's leading edge while it is drawn, in degrees of its
/// sweep.
const FEATHER: f32 = 18.0;
/// The light behind the arches: where its middle is in the box of the
/// mark's ink (from its left and from its top), and how far it reaches from
/// there, in widths and in heights of that box. Its middle lies between the
/// arches, a little under their crowns, and it reaches well beyond the mark
/// on every side, so that it reads as light in the air and not as a shape.
pub const LIGHT_AT: (f32, f32) = (0.5, 0.56);
pub const LIGHT_REACH: (f32, f32) = (0.9, 0.9);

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

/// Width and height of the mark's ink, in its own units.
fn ink_size() -> (f32, f32) {
    (MARK.ink[2] - MARK.ink[0], MARK.ink[3] - MARK.ink[1])
}

impl Pose {
    /// The pose that makes the longer side of the mark's ink (its width:
    /// the arches lie side by side) `size` pixels, its middle at (`cx`,
    /// `cy`).
    pub fn fitted(cx: f32, cy: f32, size: f32) -> Pose {
        let (w, h) = ink_size();
        let scale = size / w.max(h);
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

    /// The longer side of the ink in pixels.
    pub fn size(&self) -> f32 {
        let (w, h) = ink_size();
        w.max(h) * self.scale
    }

    /// Width and height of the ink in pixels.
    pub fn width(&self) -> f32 {
        ink_size().0 * self.scale
    }

    pub fn height(&self) -> f32 {
        ink_size().1 * self.scale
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
        Pose::fitted(cx, cy, self.size() * k)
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

    /// The light behind the arches in this pose.
    pub fn light(&self) -> Light {
        let (w, h) = ink_size();
        let (cx, cy) = self.map(MARK.ink[0] + LIGHT_AT.0 * w, MARK.ink[1] + LIGHT_AT.1 * h);
        let (rx, ry) = (LIGHT_REACH.0 * w * self.scale, LIGHT_REACH.1 * h * self.scale);
        let reach = bounding_rect(cx - rx, cy - ry, 2.0 * rx, 2.0 * ry, 0.0);
        Light { cx, cy, rx: rx.max(f32::EPSILON), ry: ry.max(f32::EPSILON), rect: reach.union(&self.rect()) }
    }
}

/// The light behind the arches, in display pixels: its middle, how far it
/// reaches sideways and up and down, and the pixels it covers (the mark's
/// box is inside them).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Light {
    pub cx: f32,
    pub cy: f32,
    pub rx: f32,
    pub ry: f32,
    pub rect: Rect,
}

impl Light {
    /// How strong the light is at a point: full at its middle, falling off
    /// smoothly to nothing at its reach (flat at the middle, and so gentle
    /// towards the rim that it has no edge there).
    #[inline]
    pub fn at(&self, x: f32, y: f32) -> f32 {
        let (dx, dy) = ((x - self.cx) / self.rx, (y - self.cy) / self.ry);
        let q = 1.0 - dx * dx - dy * dy;
        if q > 0.0 {
            q * q * q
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

    /// Draw the mark at `pose`, each arch as far as `assembly` says, into
    /// `image` (premultiplied RGBA8), which then covers `pose.rect()`.
    pub fn paint(&mut self, pose: Pose, assembly: Assembly, image: &mut Image) {
        let area = pose.rect();
        let (w, h) = (area.w.max(0) as usize, area.h.max(0) as usize);
        self.layer.clear();
        self.layer.resize(w * h, [0.0; 4]);
        let inv = 1.0 / pose.scale.max(f32::EPSILON);
        for shape in MARK.shapes {
            let drawn = assembly.of(shape.part);
            let drawn = if drawn.is_nan() { 0.0 } else { drawn.clamp(0.0, 1.0) };
            if drawn <= 0.0 {
                continue;
            }
            let bounds = pose.rect_of(shape.outline.bounds).intersect(&area);
            self.raster.begin(bounds);
            for contour in shape.outline.contours() {
                self.raster.contour(contour.iter().map(|p| pose.map(p[0], p[1])));
            }
            let rule = if shape.even_odd { FillRule::EvenOdd } else { FillRule::NonZero };
            let coverage = self.raster.finish_with(rule);
            if drawn < 1.0 {
                let arch = MARK.arch(shape.part);
                sweep(coverage, bounds, pose, inv, arch, drawn * (arch.span + FEATHER));
            }

            // Fill: the shape's colour at each covered pixel, over what is beneath.
            let alpha = shape.opacity.clamp(0.0, 1.0);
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

/// How far round its sweep a point of the view box lies on `arch`, in
/// degrees from the left foot's side; a point in the opening below the feet
/// counts from the nearer end (negative before the left foot).
pub fn along(arch: Arch, u: f32, v: f32) -> f32 {
    let angle = (u - arch.centre[0]).atan2(arch.centre[1] - v).to_degrees();
    let half_gap = (360.0 - arch.span) / 2.0;
    (angle - arch.start + half_gap).rem_euclid(360.0) - half_gap
}

/// Reveal an arch up to `revealed` degrees of its sweep from its left foot,
/// with a soft leading edge.
fn sweep(coverage: &mut [f32], bounds: Rect, pose: Pose, inv: f32, arch: Arch, revealed: f32) {
    let w = bounds.w.max(0) as usize;
    if w == 0 {
        return;
    }
    for (row, line) in coverage.chunks_mut(w).enumerate() {
        let v = ((bounds.y + row as i32) as f32 + 0.5 - pose.y) * inv;
        for (col, c) in line.iter_mut().enumerate() {
            if *c <= 0.0 {
                continue;
            }
            let u = ((bounds.x + col as i32) as f32 + 0.5 - pose.x) * inv;
            *c *= ((revealed - along(arch, u, v)) / FEATHER).clamp(0.0, 1.0);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::assets::{Part, MARK_REFERENCE, MARK_REFERENCE_PX};

    /// The mark drawn so that its whole view box fills `side` pixels from
    /// the origin, as the reference rendering does.
    fn draw(side: f32, assembly: Assembly) -> (Image, Rect) {
        let pose = Pose { x: 0.0, y: 0.0, scale: side / MARK.view };
        let mut image = Image::default();
        MarkPainter::new().paint(pose, assembly, &mut image);
        (image, pose.rect())
    }

    /// Alpha of a pixel of an image that covers `rect`.
    fn alpha_at(image: &Image, rect: Rect, x: i32, y: i32) -> u8 {
        if !rect.contains(&Rect::new(x, y, 1, 1)) {
            return 0;
        }
        image.data[(((y - rect.y) * rect.w + (x - rect.x)) * 4 + 3) as usize]
    }

    /// The ink of an image, in whole pixels.
    fn covered(image: &Image) -> f64 {
        image.data.chunks_exact(4).map(|p| p[3] as f64 / 255.0).sum()
    }

    /// The pixels of `image` (covering `rect`) that are more than half
    /// covered, as a rectangle.
    fn extent(image: &Image, rect: Rect) -> Rect {
        let mut area = Rect::default();
        for y in rect.y..rect.bottom() {
            for x in rect.x..rect.right() {
                if alpha_at(image, rect, x, y) > 127 {
                    area = area.union(&Rect::new(x, y, 1, 1));
                }
            }
        }
        area
    }

    #[test]
    fn the_mark_looks_as_the_system_renders_it() {
        // Compared with resvg's rendering of the same SVG at the same size:
        // the same colours, as much ink, and the same edges to within the
        // difference between two ways of anti-aliasing (resvg's is
        // supersampled, this one exact). The front arch lies over the back.
        let px = MARK_REFERENCE_PX as i32;
        let (image, rect) = draw(px as f32, Assembly::DONE);
        let (mut total, mut worst, mut opaque, mut edges, mut between) = (0u64, 0u8, 0, 0, 0);
        let (mut ink, mut reference_ink) = (0u64, 0u64);
        let [back, front] = [MARK.shapes[0].colour, MARK.shapes[1].colour];
        let is = |p: &[u8], c: crate::gfx::Rgb| {
            p[0].abs_diff(c.r) <= 1 && p[1].abs_diff(c.g) <= 1 && p[2].abs_diff(c.b) <= 1
        };
        let (mut backs, mut fronts) = (0, 0);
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
                    let flat = |p: &[u8]| is(p, back) || is(p, front);
                    if flat(&ours) && flat(reference) {
                        // Inside an arch, the flat colours agree.
                        assert_eq!(is(&ours, back), is(reference, back), "({x}, {y}): {ours:?} vs {reference:?}");
                        backs += usize::from(is(&ours, back));
                        fronts += usize::from(is(&ours, front));
                    } else {
                        // Where the edge of the front arch crosses the back
                        // one, both are ink and the pixel is a mix of the
                        // two colours, nothing else: an edge like any other.
                        between += 1;
                        for (k, (b, f)) in
                            [(back.r, front.r), (back.g, front.g), (back.b, front.b)].into_iter().enumerate()
                        {
                            for p in [ours[k], reference[k]] {
                                let (low, high) = (b.min(f).saturating_sub(1), b.max(f).saturating_add(1));
                                assert!((low..=high).contains(&p), "({x}, {y}): {ours:?} vs {reference:?}");
                            }
                        }
                    }
                } else if reference[3] == 0 {
                    assert!(ours[3] < 128, "({x}, {y}): ink where resvg has none: {ours:?}");
                }
            }
        }
        // As much ink, to three tenths of a percent: where the arches
        // overlap, the ink is counted once. (An arch ends in fine points,
        // of which resvg's sixteen samples a pixel see a little less than
        // there is; that this rasteriser covers exactly the area of each
        // outline, to a twentieth of a percent, is held below.)
        let share = ink as f64 / reference_ink as f64;
        assert!((share - 1.0).abs() < 0.003, "{ink} vs {reference_ink}");
        // The differences are at the edges, and small there.
        let per_edge = total as f64 / ((edges + between) * 4) as f64;
        assert!(per_edge < 12.0, "{per_edge:.2} levels on average at {edges} edge pixels");
        assert!(worst < 70, "largest difference {worst} (anti-aliased edges)");
        // Two thin crescents: a twentieth of the box at least is solid ink,
        // a good part of it in each arch's flat colour, and only a thin
        // line of it where one arch's edge crosses the other.
        assert!(opaque > px * px / 20, "{opaque} opaque pixels");
        assert!(backs > opaque as usize / 6 && fronts > opaque as usize / 6, "{backs} and {fronts} of {opaque}");
        assert!(between < opaque as usize / 20, "{between} of {opaque}");
        // The rest of the pixels are premultiplied.
        assert!(image.data.chunks_exact(4).all(|p| p[0] <= p[3] && p[1] <= p[3] && p[2] <= p[3]));
    }

    #[test]
    fn it_is_drawn_at_any_size_and_position() {
        let mut per_unit = Vec::new();
        for size in [24.0f32, 77.5, 216.0, 832.0] {
            let pose = Pose::fitted(500.3, 400.7, size);
            assert!((pose.size() - size).abs() < 1e-3);
            assert!((pose.width().max(pose.height()) - size).abs() < 1e-3);
            let (cx, cy) = pose.centre();
            assert!((cx - 500.3).abs() < 1e-3 && (cy - 400.7).abs() < 1e-3);
            let mut image = Image::default();
            MarkPainter::new().paint(pose, Assembly::DONE, &mut image);
            let rect = pose.rect();
            assert_eq!((image.width, image.height), (rect.w as u32, rect.h as u32));
            // The arches reach every side of the box: the left foot of the
            // back one, the right foot of the front one, a crown, the feet.
            // (A foot is a fine point: its last pixels hold next to no ink.)
            let mut drawn = Rect::default();
            for y in rect.y..rect.bottom() {
                for x in rect.x..rect.right() {
                    if alpha_at(&image, rect, x, y) > 0 {
                        drawn = drawn.union(&Rect::new(x, y, 1, 1));
                    }
                }
            }
            let fine = 2 + (size * 0.03) as i32;
            assert!(drawn.x - rect.x <= fine && rect.right() - drawn.right() <= fine, "{drawn:?} of {rect:?}");
            assert!(drawn.y - rect.y <= 2 && rect.bottom() - drawn.bottom() <= fine, "{drawn:?} of {rect:?}");
            per_unit.push(covered(&image) / (pose.scale * pose.scale) as f64);
        }
        // As much ink at every size, in the mark's own units (the smallest
        // to a few pixels of rounding at its edges).
        let reference = per_unit[3];
        assert!((per_unit[2] - reference).abs() < reference * 0.01, "{per_unit:?}");
        assert!((per_unit[1] - reference).abs() < reference * 0.02, "{per_unit:?}");
        assert!((per_unit[0] - reference).abs() < reference * 0.08, "{per_unit:?}");
        // Less than the two crescents' areas together: where they overlap
        // the front one covers the back one.
        let both: f32 = MARK.shapes.iter().map(|s| s.outline.area()).sum();
        assert!(reference < both as f64 && reference > both as f64 * 0.8, "{reference} of {both}");
    }

    #[test]
    fn the_intro_draws_each_arch_from_its_left_foot_to_its_right() {
        let side = 512.0; // two pixels per unit
        let whole = draw(side, Assembly::DONE);
        assert!(covered(&draw(side, Assembly::NOTHING).0) == 0.0, "nothing at first");
        for part in [Part::Back, Part::Front] {
            let only = |drawn: f32| match part {
                Part::Back => Assembly { back: drawn, front: 0.0 },
                Part::Front => Assembly { back: 0.0, front: drawn },
            };
            let (full, rect) = draw(side, only(1.0));
            let all = extent(&full, rect);
            let ink = covered(&full);
            // The other arch is not touched: alone, it is its own outline,
            // and covers exactly the area that outline encloses (to the
            // rounding of each edge pixel to one of 256 levels).
            let outline = MARK.shapes[part as usize].outline;
            let area = (outline.area() * 4.0) as f64;
            assert!((ink - area).abs() < area * 0.0005, "{part:?}: {ink} vs {area}");
            // Step by step: more ink every time, growing from the left foot
            // to the right: the left edge stays, the right edge advances.
            let (mut last_ink, mut last_right) = (0.0, all.x);
            for step in 1..=20 {
                let t = step as f32 / 20.0;
                let (image, rect) = draw(side, only(t));
                let now = covered(&image);
                assert!(now > last_ink - 1e-6, "{part:?} at {t}: {now} after {last_ink}");
                let drawn = extent(&image, rect);
                if step >= 3 {
                    assert!(drawn.x <= all.x + 2, "{part:?} at {t}: it starts at its left foot: {drawn:?} of {all:?}");
                    assert!(drawn.right() >= last_right, "{part:?} at {t}: {drawn:?}");
                }
                if step <= 14 {
                    assert!(drawn.right() < all.right() - 4, "{part:?} at {t}: not yet at its right foot");
                }
                // What is drawn is part of the arch, never more than it.
                for (p, q) in image.data.chunks_exact(4).zip(full.data.chunks_exact(4)) {
                    assert!(p[3] <= q[3]);
                }
                (last_ink, last_right) = (now, drawn.right());
            }
            assert!((last_ink - ink).abs() < 1e-6 && last_right == all.right(), "{part:?}: whole at the end");
            // Half-way it has left its foot and risen, and its right end is
            // still missing.
            let (half, rect) = draw(side, only(0.55));
            let drawn = extent(&half, rect);
            assert!(drawn.right() > all.x + all.w / 5 && drawn.y < all.bottom() - all.h / 2, "{drawn:?} of {all:?}");
            assert!(drawn.right() < all.right() - all.w / 6, "{part:?}: {drawn:?} of {all:?}");
            // The leading edge is soft: some pixels are partly drawn where
            // the whole arch is solid.
            let soft = half.data.chunks_exact(4).zip(full.data.chunks_exact(4));
            assert!(soft.filter(|(p, q)| q[3] == 255 && p[3] > 40 && p[3] < 215).count() > 30, "{part:?}");
        }
        // Assembled, it is the mark; beyond, and with nonsense, nothing else.
        let (again, _) = draw(side, Assembly { back: 1.0, front: 1.0 });
        assert_eq!(whole.0.data, again.data);
        let (beyond, _) = draw(side, Assembly { back: 7.0, front: 3.0 });
        assert_eq!(whole.0.data, beyond.data);
        let (nan, _) = draw(side, Assembly { back: f32::NAN, front: -1.0 });
        assert!(covered(&nan) == 0.0);
    }

    #[test]
    fn the_end_of_the_back_arch_is_never_seen_bare() {
        // The right end of the back arch lies under the front arch (it may
        // be cut straight there). While the mark is drawn and while it is
        // wiped away again, whatever of that end is drawn is covered by the
        // front arch at that moment: the two strokes are timed for it.
        let pose = Pose { x: 0.0, y: 0.0, scale: 1.5 };
        let mut painter = MarkPainter::new();
        let alone = |painter: &mut MarkPainter, back: f32, front: f32| {
            let mut image = Image::default();
            painter.paint(pose, Assembly { back, front }, &mut image);
            image.data.chunks_exact(4).map(|p| p[3]).collect::<Vec<u8>>()
        };
        let (back, front) = (alone(&mut painter, 1.0, 0.0), alone(&mut painter, 0.0, 1.0));
        let under: Vec<usize> = (0..back.len()).filter(|&i| back[i] == 255 && front[i] == 255).collect();
        assert!(under.len() > 40, "the arches overlap: {} pixels", under.len());
        let mut worst = (0u32, 0.0f32);
        let mut moments: Vec<(f32, Assembly)> = Vec::new();
        for step in 0..=(crate::motion::INTRO * 120.0) as u32 {
            moments.push((step as f32 / 120.0, crate::motion::intro(step as f32 / 120.0).assembly));
        }
        for step in 0..=(crate::motion::SIGN_OFF * 120.0) as u32 {
            moments.push((-(step as f32) / 120.0, crate::motion::sign_off(step as f32 / 120.0, 1.0).assembly));
        }
        for (t, assembly) in moments {
            if assembly.back <= 0.5 {
                continue; // nowhere near its end yet
            }
            let (b, f) = (alone(&mut painter, assembly.back, 0.0), alone(&mut painter, 0.0, assembly.front));
            for &i in &under {
                let bare = b[i] as u32 * (255 - f[i] as u32) / 255;
                if bare > worst.0 {
                    worst = (bare, t);
                }
            }
        }
        assert!(worst.0 <= 10, "{} of 255 of the back arch's end shows bare at {} s", worst.0, worst.1);
    }

    #[test]
    fn the_sweep_of_an_arch_runs_from_foot_to_foot() {
        for (shape, arch) in MARK.shapes.iter().zip(MARK.arches) {
            let b = shape.outline.bounds;
            // The middle between the feet, and half a turn or a little more
            // from one foot over the crown to the other.
            assert!((arch.centre[0] - (b[0] + b[2]) / 2.0).abs() < 0.01, "{arch:?} in {b:?}");
            assert!(arch.span >= 179.9 && arch.span < 215.0, "{arch:?}");
            let points = shape.outline.points;
            let left = points.iter().copied().min_by(|p, q| p[0].total_cmp(&q[0])).unwrap();
            let right = points.iter().copied().max_by(|p, q| p[0].total_cmp(&q[0])).unwrap();
            let top = points.iter().copied().min_by(|p, q| p[1].total_cmp(&q[1])).unwrap();
            let (at_left, at_top, at_right) =
                (along(arch, left[0], left[1]), along(arch, top[0], top[1]), along(arch, right[0], right[1]));
            assert!(at_left < at_top && at_top < at_right, "{at_left} {at_top} {at_right}");
            assert!(at_right - at_left > 179.0 && at_right <= arch.span + 0.01 && at_left >= -0.01, "{arch:?}");
            for p in points {
                let a = along(arch, p[0], p[1]);
                assert!((-0.01..=arch.span + 0.01).contains(&a), "{p:?} at {a} of {arch:?}");
            }
        }
    }

    #[test]
    fn poses_move_and_grow() {
        let a = Pose::fitted(100.0, 100.0, 100.0);
        let b = Pose::fitted(300.0, 50.0, 50.0);
        assert_eq!(a.lerp(b, 0.0), a);
        assert_eq!(a.lerp(b, 1.0), b);
        let mid = a.lerp(b, 0.5);
        assert!((mid.size() - 75.0).abs() < 1e-3);
        let grown = a.grown(1.5);
        assert!((grown.size() - 150.0).abs() < 1e-3);
        let (cx, cy) = grown.centre();
        assert!((cx - 100.0).abs() < 1e-3 && (cy - 100.0).abs() < 1e-3, "grows about its middle");
        // The mark is wider than high: two arches side by side.
        assert!(a.width() > a.height() * 1.5 && (a.width() - 100.0).abs() < 1e-3, "{} by {}", a.width(), a.height());
    }

    #[test]
    fn the_light_lies_behind_the_arches() {
        let pose = Pose::fitted(400.0, 300.0, 216.0);
        let light = pose.light();
        let mark = pose.rect();
        assert!(light.rect.contains(&mark), "{light:?} round {mark:?}");
        // Full at its middle, which lies between the arches, under their
        // crowns; half-way out a good half is left (it is flat in the
        // middle); nothing at its reach or beyond.
        assert_eq!(light.at(light.cx, light.cy), 1.0);
        assert!((light.cx - 400.0).abs() < 1.0 && light.cy > 300.0 && light.cy < mark.bottom() as f32);
        let half = light.at(light.cx + light.rx / 2.0, light.cy);
        assert!((half - 0.421_875).abs() < 1e-3, "{half}");
        let near = light.at(light.cx, light.cy + light.ry / 5.0);
        assert!(near > 0.88, "flat in the middle: {near}");
        assert_eq!(light.at(light.cx + light.rx, light.cy), 0.0);
        assert_eq!(light.at(light.cx, light.cy - light.ry - 0.5), 0.0);
        // It reaches well beyond the mark on every side, and is faint where
        // the mark's box ends: light in the air, not a shape under the
        // arches. Nothing of it at the edges of its rectangle.
        let r = light.rect;
        assert!(mark.x - r.x > mark.w / 4 && r.right() - mark.right() > mark.w / 4, "{r:?} round {mark:?}");
        assert!(mark.y - r.y > mark.h / 4 && r.bottom() - mark.bottom() > mark.h / 4, "{r:?} round {mark:?}");
        // But not far: it stays with the mark, and clear of what is under it.
        assert!(r.bottom() - mark.bottom() < mark.h * 3 / 5 && r.w < mark.w * 2, "{r:?} round {mark:?}");
        for (x, y) in [(r.x, r.y), (r.right(), r.y), (r.x, r.bottom()), (r.right(), r.bottom())] {
            assert_eq!(light.at(x as f32, y as f32), 0.0);
        }
        for x in r.x..r.right() {
            assert!(
                light.at(x as f32 + 0.5, r.y as f32 + 0.5) < 0.01
                    && light.at(x as f32 + 0.5, r.bottom() as f32 - 0.5) < 0.01
            );
        }
        for y in r.y..r.bottom() {
            assert!(
                light.at(r.x as f32 + 0.5, y as f32 + 0.5) < 0.01
                    && light.at(r.right() as f32 - 0.5, y as f32 + 0.5) < 0.01
            );
        }
        // The same light at any size, in proportion.
        let twice = Pose::fitted(400.0, 300.0, 432.0).light();
        assert!((twice.rx - 2.0 * light.rx).abs() < 1e-2 && (twice.ry - 2.0 * light.ry).abs() < 1e-2);
    }
}
