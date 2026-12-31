//! Hover layers that fade (ADR-0106).
//!
//! The layer of light under the pointer (a row of Start, a menu's entry, a
//! button) no longer jumps: it is there at once at a part of its strength,
//! so that the pointer is answered within the frame it arrives in, and
//! takes the fast duration of the motion tokens to settle; when the pointer
//! leaves it fades the same way. Like the icons that grow under the
//! pointer (magnify.rs), a layer on its way reports its control
//! ([`Resources::magnifying`](crate::ui::Resources)) and only that control
//! is drawn again, frame by frame at the display's pace, until it stands.
//! The level is a function of the time since it turned, not of a number of
//! frames. A pressed control is not faded: it shows at once. With reduced
//! motion a layer is simply there or not, and a contrast theme, which
//! draws an outline in place of the layer, does not fade either.

use std::{
    cell::{Cell, RefCell},
    collections::HashMap,
    time::{Duration, Instant},
};

use boswas_ui::tokens::{cubic_bezier, tokens};

use crate::ui::Rect;

/// How much of the layer is there in the frame the pointer arrives in.
pub const FIRST: f32 = 0.4;

/// A layer nobody drew for this long is forgotten (its surface was closed
/// with the pointer on it): it must not fade out when the surface is next
/// shown.
const STALE: Duration = Duration::from_millis(400);

#[derive(Clone, Copy, Debug)]
struct Fade {
    from: f32,
    to: f32,
    start: Instant,
    seen: Instant,
}

thread_local! {
    static FADES: RefCell<HashMap<u64, Fade>> = RefCell::new(HashMap::new());
    /// Drawing tests leave the fading off unless they ask for it (a hover
    /// would otherwise change between the drawings they compare).
    static ENABLED: Cell<bool> = const { Cell::new(!cfg!(test)) };
}

/// Turns the fading on or off (tests).
#[cfg(test)]
pub fn set_enabled(on: bool) {
    ENABLED.with(|enabled| enabled.set(on));
    FADES.with(|fades| fades.borrow_mut().clear());
}

/// Which control: where its surface is on the output and where it is on
/// the surface, to a quarter of a pixel.
pub fn key(origin: (f32, f32), rect: Rect) -> u64 {
    use std::hash::{Hash, Hasher};
    let mut hasher = std::collections::hash_map::DefaultHasher::new();
    for value in [origin.0, origin.1, rect.x, rect.y, rect.w, rect.h] {
        ((value * 4.0).round() as i64).hash(&mut hasher);
    }
    hasher.finish()
}

/// How much of the hover layer of the control `key` shows at `now` (0.0 to
/// 1.0), on its way to `hovered`; and whether it is still on its way.
pub fn level(key: u64, hovered: bool, now: Instant, reduced_motion: bool) -> (f32, bool) {
    let target = if hovered { 1.0 } else { 0.0 };
    if reduced_motion || !ENABLED.with(Cell::get) {
        FADES.with(|fades| fades.borrow_mut().remove(&key));
        return (target, false);
    }
    let duration = tokens().motion_fast_ms as f32 / 1000.0;
    let curve = tokens().curve("decelerate");
    FADES.with(|fades| {
        let mut fades = fades.borrow_mut();
        // Forgotten layers go when the table is used, not on a timer.
        if fades.len() > 64 {
            fades.retain(|_, fade| now.saturating_duration_since(fade.seen) < STALE);
        }
        let known = fades.get(&key).copied().filter(|fade| now.saturating_duration_since(fade.seen) < STALE);
        let Some(fade) = known else {
            fades.remove(&key);
            if !hovered {
                return (0.0, false);
            }
            fades.insert(key, Fade { from: FIRST, to: 1.0, start: now, seen: now });
            return (FIRST, true);
        };
        let t = (now.saturating_duration_since(fade.start).as_secs_f32() / duration.max(1e-3)).clamp(0.0, 1.0);
        let value = fade.from + (fade.to - fade.from) * cubic_bezier(curve, t);
        if (fade.to - target).abs() > 1e-4 {
            // The pointer came or went: from where the layer is now.
            fades.insert(key, Fade { from: value, to: target, start: now, seen: now });
            return (value, true);
        }
        if t >= 1.0 {
            if hovered {
                fades.insert(key, Fade { seen: now, ..fade });
            } else {
                fades.remove(&key);
            }
            return (target, false);
        }
        fades.insert(key, Fade { seen: now, ..fade });
        (value, true)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_hover_layer_answers_at_once_then_settles_and_fades_when_the_pointer_leaves() {
        set_enabled(true);
        let fast = Duration::from_millis(u64::from(tokens().motion_fast_ms));
        let key = key((0.0, 852.0), Rect::new(16.0, 4.0, 200.0, 36.0));
        let start = Instant::now();
        // Not under the pointer: nothing, and nothing to draw again.
        assert_eq!(level(key, false, start, false), (0.0, false));
        // The pointer arrives: part of the layer in that very frame.
        let (first, moving) = level(key, true, start, false);
        assert!(first >= 0.3 && first < 1.0 && moving, "{first}");
        // It only grows, whatever the display's pace, and stands after the
        // fast duration: then the control is not drawn again.
        for hz in [60u32, 120, 240] {
            set_enabled(true);
            let (mut last, _) = level(key, true, start, false);
            let mut frames = 0;
            let mut now = start;
            loop {
                now += Duration::from_secs(1) / hz;
                let (value, moving) = level(key, true, now, false);
                assert!(value >= last - 1e-4 && value <= 1.0, "{hz} Hz: {value} after {last}");
                last = value;
                frames += 1;
                if !moving {
                    break;
                }
            }
            assert_eq!(last, 1.0);
            let took = now - start;
            assert!(took >= fast && took < fast + Duration::from_secs(1) / hz + Duration::from_millis(1), "{hz} Hz: {took:?}");
            assert!(frames >= fast.as_millis() as u32 * hz / 1000, "{hz} Hz: one drawing per frame of the display, {frames}");
        }
        // The pointer leaves halfway through: the layer goes from where it
        // is, down to nothing, and is then forgotten.
        set_enabled(true);
        level(key, true, start, false);
        let (mid, _) = level(key, true, start + fast / 4, false);
        let (leaving, moving) = level(key, false, start + fast / 4, false);
        assert!(moving && (leaving - mid).abs() < 1e-4, "no jump: {leaving} after {mid}");
        let (later, _) = level(key, false, start + fast / 2, false);
        assert!(later < leaving && later >= 0.0);
        assert_eq!(level(key, false, start + fast * 2, false), (0.0, false));
        assert!(FADES.with(|fades| fades.borrow().is_empty()));
        // Reduced motion: there or not, never on its way.
        assert_eq!(level(key, true, start, true), (1.0, false));
        assert_eq!(level(key, false, start, true), (0.0, false));
        // A layer left on a surface that was closed is not faded out when
        // the surface is shown again.
        level(key, true, start, false);
        assert_eq!(level(key, false, start + Duration::from_secs(3), false), (0.0, false));
        // Two controls are two layers, and the same control on another
        // surface is another one.
        assert_ne!(key, super::key((0.0, 852.0), Rect::new(16.0, 44.0, 200.0, 36.0)));
        assert_ne!(key, super::key((12.0, 400.0), Rect::new(16.0, 4.0, 200.0, 36.0)));
        set_enabled(false);
        assert_eq!(level(key, true, start, false), (1.0, false), "off in drawing tests");
    }
}
