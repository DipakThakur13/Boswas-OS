//! The Boswas OS mark, as the shell draws it: the twin arcs (ADR-0105),
//! on the Start button, in the simplified cut with thicker crowns that the
//! usage guide gives for 47 pixels and less. The full cut is here for
//! anything larger (nothing in the shell draws one today: the background
//! the shell draws itself carries no mark).
//!
//! The marks are the files of `desktop/branding` (drawn by
//! `desktop/branding/tools/build_mark.py`), compiled into the binary as the
//! design tokens are: nothing is read at run time, and the Start button
//! shows the mark whatever icon theme is installed. Each is rasterised once
//! per size and kept.

use std::{cell::RefCell, rc::Rc};

use boswas_ui::Scheme;
use tiny_skia::Pixmap;

/// Which of the mark's files.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Mark {
    /// The full mark: the two arches, thin at their feet.
    #[allow(dead_code)]
    Full,
    /// The simplified mark: the same arches with thicker crowns (47 pixels
    /// and less).
    Flat,
}

const FULL_DARK: &str = include_str!("../../../../../desktop/branding/boswas-os-mark.svg");
const FULL_LIGHT: &str = include_str!("../../../../../desktop/branding/boswas-os-mark-light.svg");
const FLAT_DARK: &str = include_str!("../../../../../desktop/branding/boswas-os-mark-flat.svg");
const FLAT_LIGHT: &str = include_str!("../../../../../desktop/branding/boswas-os-mark-flat-light.svg");

/// The SVG of a mark for a scheme: on dark backgrounds the back arch is
/// Platinum Lilac and the front one Pastel Indigo, on light ones the back
/// arch is Pastel Indigo and the front one a deeper lilac.
pub fn svg(mark: Mark, scheme: Scheme) -> &'static str {
    match (mark, scheme) {
        (Mark::Full, Scheme::Dark) => FULL_DARK,
        (Mark::Full, Scheme::Light) => FULL_LIGHT,
        (Mark::Flat, Scheme::Dark) => FLAT_DARK,
        (Mark::Flat, Scheme::Light) => FLAT_LIGHT,
    }
}

/// Rasterised marks kept: (mark, scheme, size in device pixels).
type Kept = Vec<((Mark, Scheme, u32), Option<Rc<Pixmap>>)>;

thread_local! {
    static KEPT: RefCell<Kept> = const { RefCell::new(Vec::new()) };
}

/// Most rasterised marks kept (the Start button at rest and grown, at two
/// scales, in two schemes, and the background's).
const MAX_KEPT: usize = 12;

/// The mark at `pixels` device pixels square, made once.
pub fn pixmap(mark: Mark, scheme: Scheme, pixels: u32) -> Option<Rc<Pixmap>> {
    if pixels == 0 || pixels > 4096 {
        return None;
    }
    let key = (mark, scheme, pixels);
    if let Some(found) = KEPT.with(|kept| kept.borrow().iter().find(|(k, _)| *k == key).map(|(_, p)| p.clone())) {
        return found;
    }
    let made = boswas_ui::icons::render_svg(svg(mark, scheme).as_bytes(), pixels).map(Rc::new);
    KEPT.with(|kept| {
        let mut kept = kept.borrow_mut();
        if kept.len() >= MAX_KEPT {
            kept.remove(0);
        }
        kept.push((key, made.clone()));
    });
    made
}

impl crate::ui::Frame<'_> {
    /// The mark in this theme's scheme, `size` logical pixels square at
    /// rest, at `factor` times that around (`cx`, `cy`) while it grows under
    /// the pointer (see [`crate::ui::Frame::scaled_icon`]): rasterised once
    /// at `most` times its size and drawn smaller on the way; at rest it
    /// stands on whole device pixels.
    #[allow(clippy::too_many_arguments)]
    pub fn brand_mark(&mut self, mark: Mark, cx: f32, cy: f32, size: f32, factor: f32, most: f32, moving: bool) {
        let scheme = self.theme().scheme;
        let scale = self.canvas.scale();
        let at_rest = factor <= 1.0 + 1e-4 || most <= 1.0 + 1e-4;
        let pixels = (size * if at_rest { 1.0 } else { most } * scale).round().max(1.0) as u32;
        let Some(picture) = pixmap(mark, scheme, pixels) else {
            return;
        };
        if at_rest || ((factor - most).abs() < 1e-4 && !moving) {
            let side = pixels as f32 / scale;
            let (x, y) = (((cx - side / 2.0) * scale).round() / scale, ((cy - side / 2.0) * scale).round() / scale);
            self.canvas.draw_pixmap(&picture, x, y, side, side, 1.0);
        } else {
            let grown = size * factor;
            self.canvas.draw_pixmap(&picture, cx - grown / 2.0, cy - grown / 2.0, grown, grown, 1.0);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_mark_renders_with_the_brand_colours() {
        for mark in [Mark::Full, Mark::Flat] {
            for scheme in [Scheme::Dark, Scheme::Light] {
                let picture = pixmap(mark, scheme, 48).expect("the mark renders");
                assert_eq!((picture.width(), picture.height()), (48, 48));
                let drawn: Vec<&[u8]> = picture.data().chunks_exact(4).filter(|p| p[3] > 200).collect();
                assert!(drawn.len() > 120, "{mark:?} {scheme:?}: {} pixels", drawn.len());
                // The arches are lilac and nothing else: every pixel is
                // bluer than it is green, and none is grey, white or black.
                assert!(drawn.iter().all(|p| p[2] > p[1].saturating_add(20) && p[2] >= p[0]), "{mark:?} {scheme:?}: a pixel that is not lilac");
                // Pastel Indigo is in every cut: the front arch on dark
                // backgrounds, the back one on light ones.
                assert!(svg(mark, scheme).contains("#C6A1FF"), "{mark:?} {scheme:?}");
            }
        }
        // The cut for light backgrounds is the deeper one.
        let weight = |scheme| {
            let picture = pixmap(Mark::Flat, scheme, 64).unwrap();
            let drawn: Vec<u32> = picture.data().chunks_exact(4).filter(|p| p[3] == 255).map(|p| u32::from(p[0]) + u32::from(p[1]) + u32::from(p[2])).collect();
            drawn.iter().sum::<u32>() / drawn.len().max(1) as u32
        };
        assert!(weight(Scheme::Dark) > weight(Scheme::Light));
        // The bolder cut covers more of a small button than the full one.
        let ink = |mark| pixmap(mark, Scheme::Dark, 24).unwrap().data().chunks_exact(4).filter(|p| p[3] > 128).count();
        assert!(ink(Mark::Flat) > ink(Mark::Full));
        assert!(pixmap(Mark::Flat, Scheme::Dark, 0).is_none());
    }
}
