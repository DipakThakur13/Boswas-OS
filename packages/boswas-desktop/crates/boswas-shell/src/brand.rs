//! The Boswas OS mark, as the shell draws it: the simplified mark on the
//! Start button (47 pixels and less, as the usage guide says) and the full
//! mark, faint, at the centre of the default background's orbit.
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
    /// The full mark: the gear, the arc, the prompt and the cursor.
    Full,
    /// The simplified mark: a heavier gear, a larger prompt and cursor, no
    /// arc (47 pixels and less).
    Flat,
}

const FULL_DARK: &str = include_str!("../../../../../desktop/branding/boswas-os-mark.svg");
const FULL_LIGHT: &str = include_str!("../../../../../desktop/branding/boswas-os-mark-light.svg");
const FLAT_DARK: &str = include_str!("../../../../../desktop/branding/boswas-os-mark-flat.svg");
const FLAT_LIGHT: &str = include_str!("../../../../../desktop/branding/boswas-os-mark-flat-light.svg");

/// The SVG of a mark for a scheme: white with the cursor in terminal green
/// on dark backgrounds, boot black with the cursor in deep green on light
/// ones.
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
                let drawn = picture.data().chunks_exact(4).filter(|p| p[3] > 200).count();
                assert!(drawn > 200, "{mark:?} {scheme:?}: {drawn} pixels");
                // The cursor is green: some pixel is clearly greener than it is red.
                assert!(picture.data().chunks_exact(4).any(|p| p[3] > 200 && p[1] > p[0].saturating_add(40)), "{mark:?} {scheme:?}: the green cursor");
            }
        }
        // On dark backgrounds the gear is white, on light ones boot black.
        let light = |scheme| pixmap(Mark::Flat, scheme, 64).unwrap().data().chunks_exact(4).filter(|p| p[3] == 255 && p[0] > 240).count();
        assert!(light(Scheme::Dark) > 300 && light(Scheme::Light) == 0);
        assert!(svg(Mark::Flat, Scheme::Dark).contains("#4ADE80") && svg(Mark::Flat, Scheme::Light).contains("#15803D"));
        assert!(pixmap(Mark::Flat, Scheme::Dark, 0).is_none());
    }
}
