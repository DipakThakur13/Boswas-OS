//! Motion: the timing curves of Boswas UI and the choreography of the boot
//! screen.
//!
//! Everything that moves is a pure function of the clock, never of a count
//! of frames: a display that refreshes 120 times a second shows the same
//! motion as one that refreshes 60 times, in twice as many steps, a busy
//! system makes the picture update less often but never faster, slower or
//! uneven, and the review frames and the tests can ask for any moment.
//!
//! * **Intro** (boot, once, [`INTRO`] seconds): the back arch is drawn from
//!   its left foot over its crown to its right, then the front arch the
//!   same way, while the mark settles from [`MARK_FROM`] of its size; the
//!   light behind the arches comes up, and the ring fades in under the mark.
//!   Nothing turns and nothing bounces.
//! * **Breath**: from then on the light behind the arches breathes, once in
//!   [`BREATH`] seconds, between [`BREATH_LOW`] and its full strength, for
//!   as long as the boot screen waits. On the unlock screen it holds still
//!   (the caret of the text box is what blinks there).
//! * **Fade-in** (shutdown and restart, [`FADE_IN`]): everything appears,
//!   the whole mark with its light.
//! * **Sign-off** (shutdown and restart, [`SIGN_OFF`] seconds):
//!   [`SIGN_OFF_HOLD`] seconds after the screen is up, the mark leaves in
//!   the reverse of its intro: the light ebbs, the front arch is wiped back
//!   to its left foot, then the back arch, and what is left fades as it
//!   shrinks a little. The ring and the status line stay until the machine
//!   is off.
//! * **Glide** ([`GLIDE`]): when a passphrase is asked for, the mark glides
//!   up and shrinks and the prompt fades and slides in; when it is answered,
//!   the reverse.
//! * **Outro** ([`OUTRO`]): on `quit`, everything fades to the background;
//!   on `quit --retain`, only the ring and the text, leaving the whole mark
//!   with its light.
//!
//! With `--static` (reduced motion) nothing moves: the whole mark, its
//! light, and a still ring.

use crate::assets::{self, Part};

/// A cubic Bézier timing curve, `cubic-bezier(x1, y1, x2, y2)` in CSS terms:
/// it starts at (0, 0) and ends at (1, 1).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Curve(pub [f32; 4]);

impl Curve {
    /// The eased value at `t` (clamped to 0..=1).
    pub fn at(self, t: f32) -> f32 {
        let [x1, y1, x2, y2] = self.0;
        let t = if t.is_nan() { 0.0 } else { t.clamp(0.0, 1.0) };
        if t == 0.0 || t == 1.0 {
            return t;
        }
        let bezier = |a: f32, b: f32, s: f32| {
            let u = 1.0 - s;
            3.0 * u * u * s * a + 3.0 * u * s * s * b + s * s * s
        };
        let slope = |a: f32, b: f32, s: f32| {
            let u = 1.0 - s;
            3.0 * u * u * a + 6.0 * u * s * (b - a) + 3.0 * s * s * (1.0 - b)
        };
        // Find s with x(s) = t: Newton's method, and bisection where the
        // curve is too flat for it. x(s) rises monotonically (x1, x2 in 0..1).
        let mut s = t;
        for _ in 0..8 {
            let error = bezier(x1, x2, s) - t;
            if error.abs() < 1e-6 {
                return bezier(y1, y2, s);
            }
            let d = slope(x1, x2, s);
            if d.abs() < 1e-6 {
                break;
            }
            s = (s - error / d).clamp(0.0, 1.0);
        }
        let (mut low, mut high) = (0.0f32, 1.0f32);
        for _ in 0..40 {
            s = (low + high) / 2.0;
            if bezier(x1, x2, s) < t {
                low = s;
            } else {
                high = s;
            }
        }
        bezier(y1, y2, s)
    }
}

/// Seconds the intro takes, from the first frame to the whole mark with
/// its light up and the ring in.
pub const INTRO: f32 = 1.4;
/// The stages of the intro: (start, end) in seconds.
pub const MARK_FADE: (f32, f32) = (0.0, 0.3);
/// (Over before the light comes up: the mark is not drawn again for the
/// steps of the light.)
pub const MARK_SETTLE: (f32, f32) = (0.0, 0.85);
/// The two strokes overlap in time: the front arch starts while the back
/// arch is still rising, and passes over the back arch's right end before
/// that end is drawn, so the end (which lies under the front arch, cut
/// straight) is never seen bare. A test of the mark holds this.
pub const BACK_DRAW: (f32, f32) = (0.0, 0.85);
pub const FRONT_DRAW: (f32, f32) = (0.2, 1.05);
/// The light behind the arches comes up; its breath counts from the end of
/// this stage, which is the end of the intro.
pub const LIGHT_RISE: (f32, f32) = (0.85, INTRO);
pub const RING_FADE: (f32, f32) = (0.95, 1.35);
/// The size the mark settles from during the intro (and shrinks to as it
/// signs off).
pub const MARK_FROM: f32 = 0.96;

/// The breath of the light behind the arches: seconds from full to full, as
/// slow as someone breathing at rest.
pub const BREATH: f32 = 4.0;
/// How much of the light is left at the low of a breath.
pub const BREATH_LOW: f32 = 0.35;

/// The fade-in of the shutdown and restart screens, in seconds.
pub const FADE_IN: f32 = assets::MOTION_SLOW;
/// How long the mark stays on the shutdown and restart screens before it
/// signs off, in seconds.
pub const SIGN_OFF_HOLD: f32 = 1.8;
/// The mark's sign-off, in seconds, and its stages: (start, end) in seconds
/// after it begins. The reverse of the intro.
pub const SIGN_OFF: f32 = 1.1;
pub const OFF_LIGHT: (f32, f32) = (0.0, 0.4);
pub const OFF_FRONT: (f32, f32) = (0.1, 0.8);
pub const OFF_BACK: (f32, f32) = (0.265, 0.965);
pub const OFF_MARK_FADE: (f32, f32) = (0.8, SIGN_OFF);
pub const OFF_MARK_SHRINK: (f32, f32) = (0.3, SIGN_OFF);
/// The glide between the boot screen and the unlock screen, in seconds.
pub const GLIDE: f32 = 0.32;
/// The fade at the end, in seconds.
pub const OUTRO: f32 = assets::MOTION_NORMAL;
/// How long a reported progress takes to reach its new value, in seconds.
pub const PROGRESS_GLIDE: f32 = assets::MOTION_SLOW;

/// Where `t` is between `from` and `to`, clamped to 0..=1.
pub fn span(t: f32, (from, to): (f32, f32)) -> f32 {
    ((t - from) / (to - from)).clamp(0.0, 1.0)
}

/// From `a` to `b`; exactly `b` at the end.
fn lerp(a: f32, b: f32, t: f32) -> f32 {
    if t >= 1.0 {
        b
    } else if t <= 0.0 {
        a
    } else {
        a + (b - a) * t
    }
}

/// A soft step from 0 to 1, slow at both ends but never still for long
/// (smoothstep): the pace of a pen that draws an arch, and of the light
/// coming up.
fn smooth(s: f32) -> f32 {
    let s = if s.is_nan() { 0.0 } else { s.clamp(0.0, 1.0) };
    s * s * (3.0 - 2.0 * s)
}

/// How much of the light behind the arches shows `t` seconds after it came
/// fully up: it ebbs to [`BREATH_LOW`] and comes back, once in [`BREATH`]
/// seconds, without a corner anywhere (a cosine). Full at 0 and before.
pub fn breath(t: f32) -> f32 {
    if t.is_nan() || t <= 0.0 {
        return 1.0;
    }
    let phase = (t / BREATH).rem_euclid(1.0);
    let wave = 0.5 + 0.5 * (std::f32::consts::TAU * phase).cos();
    lerp(BREATH_LOW, 1.0, wave)
}

/// How far each arch of the mark is drawn, from its left foot to its right:
/// 1, 1 when complete.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Assembly {
    /// The back arch, 0..1.
    pub back: f32,
    /// The front arch, 0..1.
    pub front: f32,
}

impl Assembly {
    pub const DONE: Assembly = Assembly { back: 1.0, front: 1.0 };
    pub const NOTHING: Assembly = Assembly { back: 0.0, front: 0.0 };

    /// How far the arch `part` is drawn.
    pub fn of(self, part: Part) -> f32 {
        match part {
            Part::Back => self.back,
            Part::Front => self.front,
        }
    }

    /// From this towards `to`, `t` of the way.
    fn toward(self, to: Assembly, t: f32) -> Assembly {
        Assembly { back: lerp(self.back, to.back, t), front: lerp(self.front, to.front, t) }
    }
}

/// Everything that moves, at one moment.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Motion {
    pub assembly: Assembly,
    /// Opacity of the mark.
    pub mark_alpha: f32,
    /// Size of the mark about the middle of its ink, 1 at rest.
    pub mark_scale: f32,
    /// How much of the light behind the arches shows (its breath).
    pub light: f32,
    /// Opacity of the ring.
    pub ring_alpha: f32,
    /// Opacity of the text: status line, messages, the prompt.
    pub text_alpha: f32,
    /// From the boot screen (0) to the unlock screen (1), linear in time;
    /// the scene applies the curves.
    pub reveal: f32,
    /// The ring's share when it shows a progress (0..1), as it glides to the
    /// reported value. `None`: the scene takes the reported value as it is.
    pub ring_progress: Option<f32>,
}

impl Motion {
    /// Nothing moving: the whole mark with its light, everything shown, the
    /// boot screen.
    pub const REST: Motion = Motion {
        assembly: Assembly::DONE,
        mark_alpha: 1.0,
        mark_scale: 1.0,
        light: 1.0,
        ring_alpha: 1.0,
        text_alpha: 1.0,
        reveal: 0.0,
        ring_progress: None,
    };
}

/// The intro at `t` seconds.
pub fn intro(t: f32) -> Motion {
    let decelerate = assets::DECELERATE;
    Motion {
        assembly: Assembly { back: smooth(span(t, BACK_DRAW)), front: smooth(span(t, FRONT_DRAW)) },
        mark_alpha: decelerate.at(span(t, MARK_FADE)),
        mark_scale: lerp(MARK_FROM, 1.0, decelerate.at(span(t, MARK_SETTLE))),
        light: smooth(span(t, LIGHT_RISE)),
        ring_alpha: decelerate.at(span(t, RING_FADE)),
        ..Motion::REST
    }
}

/// The fade-in of the shutdown and restart screens at `t` seconds.
pub fn fade_in(t: f32) -> Motion {
    let a = assets::DECELERATE.at(t / FADE_IN);
    Motion {
        mark_alpha: a,
        mark_scale: lerp(MARK_FROM + 0.02, 1.0, a),
        light: a,
        ring_alpha: a,
        text_alpha: a,
        ..Motion::REST
    }
}

/// The mark `t` seconds into its sign-off, with its light as its breath
/// would have it (`breathing`): the intro played backwards, each stage on its
/// own curve reversed in time, so it leaves as it came. The ring and the
/// text are not part of it.
pub fn sign_off(t: f32, breathing: f32) -> Motion {
    let decelerate = assets::DECELERATE;
    let back = |stage: (f32, f32)| 1.0 - span(t, stage);
    Motion {
        assembly: Assembly { back: smooth(back(OFF_BACK)), front: smooth(back(OFF_FRONT)) },
        mark_alpha: decelerate.at(back(OFF_MARK_FADE)),
        mark_scale: lerp(MARK_FROM, 1.0, decelerate.at(back(OFF_MARK_SHRINK))),
        // The light ebbs first, from wherever its breath had it, and does
        // not come back.
        light: breathing * smooth(back(OFF_LIGHT)),
        ..Motion::REST
    }
}

/// How the screen opens.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Opening {
    /// The boot screen: the mark draws itself.
    Intro,
    /// Shutdown and restart: a short fade-in, then the mark signs off.
    FadeIn,
}

/// A value that glides between 0 and 1 at a fixed speed.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Glide {
    from: f32,
    since: f64,
    up: bool,
}

impl Glide {
    fn at(&self, now: f64, secs: f32) -> f32 {
        let moved = ((now - self.since) as f32 / secs).max(0.0);
        if self.up {
            (self.from + moved).min(1.0)
        } else {
            (self.from - moved).max(0.0)
        }
    }
}

/// The ring: seconds per cycle.
pub const RING_SECS: f32 = 2.0;

/// The state of the choreography over time. Times are seconds on any clock
/// that does not go backwards (the daemon uses the time since it started).
#[derive(Clone, Debug, PartialEq)]
pub struct Choreography {
    animate: bool,
    opening: Opening,
    opened: f64,
    reveal: Glide,
    progress: Option<(f32, f32, f64)>,
    outro: Option<(f64, bool)>,
    /// When the mark signs off (the shutdown and restart screens).
    signing_off: Option<f64>,
}

impl Choreography {
    pub fn new(opening: Opening, animate: bool, now: f64) -> Self {
        let mut c = Self {
            animate,
            opening,
            opened: now,
            reveal: Glide { from: 0.0, since: now, up: false },
            progress: None,
            outro: None,
            signing_off: None,
        };
        if opening == Opening::FadeIn {
            c.closing(true, now);
        }
        c
    }

    /// Seconds since the screen opened.
    fn age(&self, now: f64) -> f32 {
        (now - self.opened).max(0.0) as f32
    }

    /// How long the opening takes.
    fn opening_secs(&self) -> f32 {
        match self.opening {
            Opening::Intro => INTRO,
            Opening::FadeIn => FADE_IN,
        }
    }

    /// The screen became the shutdown or restart screen (`true`), or the
    /// boot screen again. Shutting down, the mark signs off
    /// [`SIGN_OFF_HOLD`] seconds from now, or from the end of the opening
    /// if that is still running: long enough to be seen whole.
    pub fn closing(&mut self, closing: bool, now: f64) {
        if !closing {
            self.signing_off = None;
            return;
        }
        if self.signing_off.is_some() {
            return;
        }
        self.signing_off = Some(now.max(self.opened + self.opening_secs() as f64) + SIGN_OFF_HOLD as f64);
    }

    /// When the mark signs off, on the clock: on the shutdown and restart
    /// screens.
    pub fn sign_off_at(&self) -> Option<f64> {
        self.signing_off
    }

    /// A passphrase prompt opened (`true`) or closed.
    pub fn prompt(&mut self, open: bool, now: f64) {
        if self.reveal.up != open {
            self.reveal = Glide { from: self.reveal.at(now, GLIDE), since: now, up: open };
        }
    }

    /// The reported progress, in percent.
    pub fn progress(&mut self, percent: u8, now: f64) {
        let to = f32::from(percent.min(100)) / 100.0;
        let from = self.progress_at(now).unwrap_or(0.0);
        self.progress = Some((from, to, now));
    }

    fn progress_at(&self, now: f64) -> Option<f32> {
        let (from, to, since) = self.progress?;
        if !self.animate {
            return Some(to);
        }
        let t = (now - since) as f32 / PROGRESS_GLIDE;
        Some(lerp(from, to, assets::DECELERATE.at(t)))
    }

    /// The screen is about to end: everything fades (`retain`: everything
    /// but the mark).
    pub fn leave(&mut self, retain: bool, now: f64) {
        self.outro.get_or_insert((now, retain));
    }

    /// Whether the farewell of [`Choreography::leave`] is complete.
    pub fn left(&self, now: f64) -> bool {
        self.outro.is_none_or(|(since, _)| !self.animate || (now - since) as f32 >= OUTRO)
    }

    /// Complete the opening and any glide by `now`, as if the screen had
    /// been up for a while, with the light at the top of a breath (tests).
    /// A sign-off keeps its time.
    pub fn settle(&mut self, now: f64) {
        self.opened = now - (self.opening_secs() + 100.0 * BREATH) as f64;
        self.reveal.since = now - 2.0 * GLIDE as f64;
        if let Some(progress) = self.progress.as_mut() {
            progress.2 = now - 2.0 * PROGRESS_GLIDE as f64;
        }
    }

    /// Where the ring is in its cycle (0..1).
    pub fn phase(&self, now: f64) -> f32 {
        if !self.animate {
            return crate::scene::REST_PHASE;
        }
        // The ring's cycle starts as it begins to fade in: with its
        // shortest arc, which then grows.
        let start = if self.opening == Opening::Intro { RING_FADE.0 } else { 0.0 };
        ((self.age(now) - start) / RING_SECS).rem_euclid(1.0)
    }

    /// Whether anything changes with time: the loop then draws a frame per
    /// refresh of the display. While the unlock screen is shown and
    /// settled, nothing does (the caret and the shake are the daemon's).
    pub fn moving(&self, now: f64) -> bool {
        if !self.animate {
            return false;
        }
        let reveal = self.reveal.at(now, GLIDE);
        let gliding = reveal != if self.reveal.up { 1.0 } else { 0.0 };
        let progressing = self.progress.is_some_and(|(_, _, since)| ((now - since) as f32) < PROGRESS_GLIDE);
        self.outro.is_some_and(|_| !self.left(now))
            || self.age(now) < self.opening_secs()
            || gliding
            || progressing
            || reveal < 1.0
    }

    /// Everything that moves, at `now`.
    pub fn motion(&self, now: f64) -> Motion {
        if !self.animate {
            return Motion {
                reveal: if self.reveal.up { 1.0 } else { 0.0 },
                ring_progress: self.progress.map(|p| p.1),
                ..Motion::REST
            };
        }
        let mut age = self.age(now);
        let reveal = self.reveal.at(now, GLIDE);
        let out = self.outro.map(|(since, retain)| (span((now - since) as f32, (0.0, OUTRO)), since, retain));
        // Leaving with the last frame kept: the mark completes its intro
        // during the farewell, so that the frame left behind is whole.
        if let Some((s, since, true)) = out {
            let then = (since - self.opened).max(0.0) as f32;
            age = age.max(lerp(then, INTRO.max(then), s));
        }
        // The light breathes from the end of the opening, which leaves it
        // fully up.
        let breathing = breath(age - self.opening_secs());
        let mut m = match self.opening {
            Opening::Intro if age < INTRO => intro(age),
            Opening::FadeIn if age < FADE_IN => fade_in(age),
            _ => Motion { light: breathing, ..Motion::REST },
        };
        // Shutting down: the mark signs off, unless a prompt is shown (then
        // the mark is above it, whole).
        if let Some(at) = self.signing_off.filter(|&at| now >= at) {
            let off = sign_off((now - at) as f32, breathing);
            let k = 1.0 - reveal;
            m.assembly = m.assembly.toward(off.assembly, k);
            m.mark_alpha = lerp(m.mark_alpha, off.mark_alpha, k);
            m.mark_scale = lerp(m.mark_scale, off.mark_scale, k);
            m.light = lerp(m.light, off.light, k);
        }
        // On the unlock screen the light holds still: the caret blinks there.
        m.light = lerp(m.light, 1.0, reveal);
        m.reveal = reveal;
        m.ring_progress = self.progress_at(now);
        if let Some((s, _, retain)) = out {
            let fade = 1.0 - assets::ACCELERATE.at(s);
            m.ring_alpha *= fade;
            m.text_alpha *= fade;
            if retain {
                // The frame left behind: the whole mark, its light up.
                m.assembly = m.assembly.toward(Assembly::DONE, s);
                m.mark_alpha = lerp(m.mark_alpha, 1.0, s);
                m.mark_scale = lerp(m.mark_scale, 1.0, s);
                m.light = lerp(m.light, 1.0, s);
            } else {
                m.mark_alpha *= fade;
            }
        }
        m
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_token_curves_ease() {
        for curve in [assets::DECELERATE, assets::ACCELERATE, assets::STANDARD] {
            assert_eq!(curve.at(0.0), 0.0);
            assert_eq!(curve.at(1.0), 1.0);
            assert_eq!(curve.at(-3.0), 0.0);
            assert_eq!(curve.at(7.0), 1.0);
            assert_eq!(curve.at(f32::NAN), 0.0);
            // Monotonic.
            let mut last = 0.0;
            for i in 1..=1000 {
                let v = curve.at(i as f32 / 1000.0);
                assert!(v >= last - 1e-5, "{curve:?} at {i}");
                last = v;
            }
        }
        // Decelerate is fast at first and slow at the end; accelerate the
        // reverse; standard slow at both ends.
        assert!(assets::DECELERATE.at(0.2) > 0.6);
        assert!(assets::ACCELERATE.at(0.5) < 0.3);
        assert!(assets::STANDARD.at(0.1) < 0.05 && assets::STANDARD.at(0.9) > 0.95);
        assert!((assets::STANDARD.at(0.5) - 0.5).abs() < 0.05);
        // A linear curve is the identity.
        let linear = Curve([0.25, 0.25, 0.75, 0.75]);
        for i in 0..=10 {
            assert!((linear.at(i as f32 / 10.0) - i as f32 / 10.0).abs() < 1e-4);
        }
    }

    /// The fastest change of `f` over `range`, per second, sampled every millisecond.
    fn fastest(f: impl Fn(f32) -> f32, range: (f32, f32)) -> f32 {
        let mut top = 0f32;
        let mut t = range.0;
        while t < range.1 {
            top = top.max((f(t + 0.001) - f(t)).abs() / 0.001);
            t += 0.001;
        }
        top
    }

    #[test]
    fn the_intro_draws_the_two_arches_and_ends_at_rest() {
        let start = intro(0.0);
        assert_eq!(start.mark_alpha, 0.0, "nothing of the mark at first");
        assert_eq!((start.assembly, start.light, start.ring_alpha), (Assembly::NOTHING, 0.0, 0.0));
        assert!((start.mark_scale - MARK_FROM).abs() < 1e-6);
        // In order: the back arch is drawn, then the front one; the light
        // comes up under them; the ring fades in.
        let early = intro(0.2);
        assert!(early.assembly.back > 0.1 && early.assembly.back < 0.3 && early.assembly.front == 0.0, "{early:?}");
        assert!(early.mark_alpha > 0.9 && early.light == 0.0 && early.ring_alpha == 0.0, "{early:?}");
        let mid = intro(0.6);
        assert!(mid.assembly.back > 0.7 && mid.assembly.back < 0.9, "{mid:?}");
        assert!(mid.assembly.front > 0.3 && mid.assembly.front < 0.6, "{mid:?}");
        assert!(mid.mark_alpha == 1.0 && mid.light == 0.0 && mid.ring_alpha == 0.0, "{mid:?}");
        let drawn = intro(0.86);
        assert!(drawn.assembly.back == 1.0 && drawn.assembly.front > 0.8 && drawn.assembly.front < 1.0, "{drawn:?}");
        let late = intro(1.1);
        assert!(late.assembly == Assembly::DONE && late.mark_scale == 1.0, "{late:?}");
        assert!(late.light > 0.3 && late.light < 0.7 && late.ring_alpha > 0.5, "{late:?}");
        // The back arch leads the front one all the way.
        for i in 0..=140 {
            let m = intro(i as f32 / 100.0);
            assert!(m.assembly.back >= m.assembly.front, "{m:?}");
            // Never turned, never bounced: the mark only settles, by four
            // percent at most, and nothing overshoots.
            assert!(m.mark_scale >= MARK_FROM - 1e-6 && m.mark_scale <= 1.0, "{m:?}");
            for v in [m.assembly.back, m.assembly.front, m.mark_alpha, m.light, m.ring_alpha] {
                assert!((0.0..=1.0).contains(&v), "{m:?}");
            }
        }
        const { assert!(MARK_FROM >= 0.95 && MARK_FROM < 1.0) };
        // Settled: the motion at the end of the intro is the motion at rest.
        assert_eq!(intro(INTRO), Motion::REST);
        const { assert!(INTRO >= 1.2 && INTRO <= 1.6) };
        const { assert!(LIGHT_RISE.1 == INTRO && RING_FADE.1 <= INTRO && FRONT_DRAW.1 <= INTRO) };
        const { assert!(MARK_SETTLE.1 <= LIGHT_RISE.0 && BACK_DRAW.0 < FRONT_DRAW.0 && BACK_DRAW.1 < FRONT_DRAW.1) };
        // No stage jumps: every change is spread over many frames (a jump
        // would be a thousand per second here), and nothing only ever goes
        // back.
        for f in [
            &(|t: f32| intro(t).mark_alpha) as &dyn Fn(f32) -> f32,
            &|t| intro(t).mark_scale,
            &|t| intro(t).assembly.back,
            &|t| intro(t).assembly.front,
            &|t| intro(t).light,
            &|t| intro(t).ring_alpha,
        ] {
            assert!(fastest(f, (0.0, INTRO)) < 30.0);
            assert!((0..1400).all(|ms| f((ms + 1) as f32 / 1000.0) >= f(ms as f32 / 1000.0) - 1e-6), "it only comes");
        }
        // An arch is drawn at a pen's pace, not snapped: never faster than
        // three of its lengths a second.
        assert!(fastest(|t| intro(t).assembly.back, (0.0, INTRO)) < 3.0);
        assert!(fastest(|t| intro(t).assembly.front, (0.0, INTRO)) < 3.0);
    }

    #[test]
    fn the_light_breathes_slowly_and_never_blinks() {
        // Full when it has come up, down to its low half a breath later,
        // full again after a whole one, and so on.
        assert_eq!(breath(0.0), 1.0);
        assert_eq!(breath(-3.0), 1.0);
        assert_eq!(breath(f32::NAN), 1.0);
        assert!((breath(BREATH / 2.0) - BREATH_LOW).abs() < 1e-5);
        assert!((breath(BREATH) - 1.0).abs() < 1e-5 && (breath(7.0 * BREATH) - 1.0).abs() < 1e-4);
        assert!((breath(BREATH / 4.0) - (1.0 + BREATH_LOW) / 2.0).abs() < 1e-4, "half-way down a quarter in");
        // It never goes out, and never above full.
        const { assert!(BREATH_LOW >= 0.25 && BREATH_LOW <= 0.6) };
        let samples: Vec<f32> = (0..12_000).map(|ms| breath(ms as f32 / 1000.0)).collect();
        assert!(samples.iter().all(|v| (BREATH_LOW - 1e-6..=1.0).contains(v)));
        // As slow as someone breathing at rest: nothing like the half-second
        // blink of a terminal's cursor. Its fastest change is the cosine's.
        const { assert!(BREATH >= 3.0 && BREATH <= 6.0) };
        let top = fastest(breath, (0.0, 3.0 * BREATH));
        let cosine = (1.0 - BREATH_LOW) / 2.0 * std::f32::consts::TAU / BREATH;
        assert!(top < cosine * 1.02 && top > cosine * 0.9, "{top} against {cosine}");
        assert!(top < 0.6, "it takes seconds, not a few frames: {top} a second");
        // The same at any pace of frames: it is a function of the time, so
        // a display that refreshes 120 times a second shows what one that
        // refreshes 60 times shows, at every moment they share.
        for frame in 0..600 {
            let at_60 = breath(frame as f32 / 60.0);
            let at_120 = breath((frame * 2) as f32 / 120.0);
            assert!((at_60 - at_120).abs() < 1e-5, "frame {frame}");
        }
    }

    #[test]
    fn the_fade_in_and_the_sign_off() {
        assert_eq!(fade_in(0.0).mark_alpha, 0.0);
        assert_eq!(fade_in(FADE_IN), Motion::REST);
        // The sign-off is the intro in reverse: the light ebbs, then the
        // front arch is wiped back, then the back arch, and the rest fades.
        let begin = sign_off(0.0, 1.0);
        assert_eq!((begin.assembly, begin.mark_alpha, begin.mark_scale, begin.light), (Assembly::DONE, 1.0, 1.0, 1.0));
        let a = sign_off(0.25, 1.0);
        assert!(a.light < 0.4 && a.assembly.front < 1.0 && a.assembly.front > 0.7 && a.assembly.back == 1.0, "{a:?}");
        let b = sign_off(0.6, 1.0);
        assert!(b.light == 0.0 && b.assembly.front < 0.3 && b.assembly.back > 0.4 && b.assembly.back < 0.8, "{b:?}");
        assert!(b.mark_alpha == 1.0, "{b:?}");
        let c = sign_off(1.0, 1.0);
        assert!(c.assembly == Assembly::NOTHING && c.mark_alpha < 1.0 && c.mark_scale < 1.0, "{c:?}");
        let end = sign_off(SIGN_OFF, 1.0);
        assert_eq!((end.assembly, end.mark_alpha, end.light), (Assembly::NOTHING, 0.0, 0.0));
        assert!((end.mark_scale - MARK_FROM).abs() < 1e-6, "never turned, only a little smaller");
        // The front arch, which came last, leaves first.
        for i in 0..=110 {
            let m = sign_off(i as f32 / 100.0, 1.0);
            assert!(m.assembly.back >= m.assembly.front, "{m:?}");
        }
        // The light ebbs from wherever its breath had it.
        assert_eq!(sign_off(0.0, 0.5).light, 0.5);
        assert!(sign_off(0.2, 0.5).light < 0.5);
        for f in [
            &(|t: f32| sign_off(t, 1.0).mark_alpha) as &dyn Fn(f32) -> f32,
            &|t| sign_off(t, 1.0).mark_scale,
            &|t| sign_off(t, 1.0).assembly.back,
            &|t| sign_off(t, 1.0).assembly.front,
            &|t| sign_off(t, 1.0).light,
        ] {
            assert!(fastest(f, (0.0, SIGN_OFF)) < 30.0);
            assert!((0..1100).all(|ms| f((ms + 1) as f32 / 1000.0) <= f(ms as f32 / 1000.0) + 1e-6), "it only goes");
        }
    }

    #[test]
    fn the_choreography_of_a_boot() {
        let mut c = Choreography::new(Opening::Intro, true, 10.0);
        assert!(c.moving(10.0));
        assert_eq!(c.motion(10.0).mark_alpha, 0.0);
        assert_eq!(c.motion(10.0 + 0.7), intro(0.7));
        assert_eq!(c.sign_off_at(), None, "the boot screen keeps its mark");
        // After the intro the light breathes, going on from where the intro
        // left it, and the ring turns.
        for t in [INTRO, INTRO + 0.3, INTRO + 2.0, INTRO + 30.7] {
            let m = c.motion(10.0 + t as f64);
            assert!((m.light - breath(t - INTRO)).abs() < 1e-4, "{t}: {m:?}");
            assert_eq!((m.assembly, m.mark_alpha, m.mark_scale, m.ring_alpha), (Assembly::DONE, 1.0, 1.0, 1.0));
        }
        let light = |t: f32| c.motion(10.0 + t as f64).light;
        assert!(fastest(light, (0.0, 12.0)) < 3.0, "no jump at the end of the intro, and no blink after it");
        assert!(fastest(light, (INTRO, 12.0)) < 0.6, "it breathes: seconds from full to low");
        assert!((light(INTRO + BREATH / 2.0) - BREATH_LOW).abs() < 1e-3, "it ebbs");
        assert!((0..600).all(|i| light(INTRO + i as f32 / 50.0) >= BREATH_LOW - 1e-4), "it never goes out");
        assert!(c.moving(30.0));
        // The ring's cycle begins as it fades in, with its shortest arc.
        assert!(c.phase(10.0 + RING_FADE.0 as f64).abs() < 1e-4);
        assert!((c.phase(10.0 + RING_FADE.0 as f64 + 0.5) - 0.25).abs() < 1e-4);

        // A prompt: the glide takes GLIDE seconds, there and back.
        c.prompt(true, 20.0);
        assert!((c.motion(20.0 + GLIDE as f64 / 2.0).reveal - 0.5).abs() < 1e-3);
        assert_eq!(c.motion(20.0 + GLIDE as f64).reveal, 1.0);
        assert!(!c.moving(21.0), "the settled unlock screen does not move");
        assert!((0..300).all(|i| c.motion(21.0 + i as f64 / 50.0).light == 1.0), "nor does the light breathe there");
        c.prompt(false, 30.0);
        c.prompt(true, 30.0 + GLIDE as f64 / 4.0);
        assert!((c.motion(30.0 + GLIDE as f64 / 4.0).reveal - 0.75).abs() < 1e-3, "turning back mid-way");

        // A progress glides to its value.
        c.progress(50, 40.0);
        assert_eq!(c.motion(40.0).ring_progress, Some(0.0));
        assert!(c.moving(40.1));
        assert_eq!(c.motion(41.0).ring_progress, Some(0.5));
        c.progress(80, 41.0);
        let between = c.motion(41.0 + PROGRESS_GLIDE as f64 / 2.0).ring_progress.unwrap();
        assert!(between > 0.6 && between < 0.8);

        // Settled: nothing left of the opening or the glide, the light up.
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        c.prompt(true, 0.1);
        c.settle(0.2);
        let settled = c.motion(0.2);
        assert_eq!((settled.reveal, settled.assembly, settled.light), (1.0, Assembly::DONE, 1.0));
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        c.settle(0.2);
        assert!((c.motion(0.2).light - 1.0).abs() < 1e-4, "at the top of a breath");
        assert_eq!(c.motion(0.2).assembly, Assembly::DONE);
    }

    #[test]
    fn the_motion_is_the_same_at_any_refresh_rate() {
        // Everything is asked for by the time, never by a count of frames: a
        // boot shown at 120 frames a second passes through exactly the
        // moments one shown at 60 does (every second frame of it), and one
        // shown at 144 or 240 ends where they end, at the same times.
        let script = |c: &mut Choreography| {
            c.prompt(true, 3.0);
            c.prompt(false, 5.0);
            c.progress(40, 6.0);
            c.leave(true, 9.0);
        };
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        script(&mut c);
        for frame in 0..600u32 {
            let at_60 = (c.motion(frame as f64 / 60.0), c.phase(frame as f64 / 60.0));
            let at_120 = (c.motion((frame * 2) as f64 / 120.0), c.phase((frame * 2) as f64 / 120.0));
            assert_eq!(at_60, at_120, "frame {frame}");
        }
        // The stages end at their times whatever the pace: seen at the
        // first frame at or after each, on any display.
        for hz in [24.0, 60.0, 75.0, 120.0, 144.0, 240.0] {
            let first_at = |t: f64| (t * hz).ceil() / hz;
            let c = Choreography::new(Opening::Intro, true, 0.0);
            let m = c.motion(first_at(INTRO as f64));
            assert_eq!((m.assembly, m.mark_alpha, m.mark_scale, m.ring_alpha), (Assembly::DONE, 1.0, 1.0, 1.0), "{hz}");
            assert!(m.light > 0.99, "{hz} Hz: {m:?}");
            let before = c.motion(first_at(INTRO as f64) - 1.5 / hz.max(60.0));
            assert!(before.light > 0.9, "{hz} Hz: the last steps are small: {before:?}");
            // The steps of a faster display are smaller, in proportion.
            let step = |hz: f64| {
                (0..(INTRO as f64 * hz) as u32)
                    .map(|i| {
                        (c.motion((i + 1) as f64 / hz).assembly.back - c.motion(i as f64 / hz).assembly.back).abs()
                    })
                    .fold(0.0, f32::max)
            };
            assert!(step(120.0) < step(60.0) * 0.55, "{} against {}", step(120.0), step(60.0));
        }
    }

    #[test]
    fn shutting_down_the_mark_is_seen_whole_then_signs_off() {
        let c = Choreography::new(Opening::FadeIn, true, 5.0);
        let at = c.sign_off_at().expect("the shutdown screen signs off");
        // The mark is whole for a good while first: from the end of the
        // fade-in for SIGN_OFF_HOLD seconds, its light breathing.
        assert!((at - (5.0 + (FADE_IN + SIGN_OFF_HOLD) as f64)).abs() < 1e-6, "{}", at - 5.0);
        const { assert!(SIGN_OFF_HOLD >= 1.5 && SIGN_OFF_HOLD <= 3.0) };
        let mut t = 5.0 + FADE_IN as f64;
        while t < at {
            let m = c.motion(t);
            assert_eq!((m.assembly, m.mark_alpha, m.mark_scale), (Assembly::DONE, 1.0, 1.0), "{t}");
            assert!(m.light >= BREATH_LOW - 1e-4, "{t}: {m:?}");
            t += 0.005;
        }
        let gone = c.motion(at + SIGN_OFF as f64);
        assert_eq!((gone.mark_alpha, gone.light, gone.assembly), (0.0, 0.0, Assembly::NOTHING));
        assert_eq!((gone.ring_alpha, gone.text_alpha), (1.0, 1.0), "the ring and the status line stay");
        assert_eq!(c.motion(at + 60.0).mark_alpha, 0.0, "and the mark does not come back");
        assert_eq!(c.motion(at + 60.0).light, 0.0, "nor its light");
        // Continuous all the way.
        for f in [
            &(|t: f32| c.motion(t as f64).mark_alpha) as &dyn Fn(f32) -> f32,
            &|t| c.motion(t as f64).light,
            &|t| c.motion(t as f64).assembly.back,
            &|t| c.motion(t as f64).assembly.front,
            &|t| c.motion(t as f64).mark_scale,
        ] {
            assert!(fastest(f, (5.0 + FADE_IN, at as f32 + SIGN_OFF + 0.5)) < 30.0);
        }
        // A prompt brings the whole mark back above it.
        let mut asked = c.clone();
        asked.prompt(true, at + 2.0);
        let m = asked.motion(at + 2.0 + GLIDE as f64);
        assert_eq!((m.mark_alpha, m.assembly, m.light), (1.0, Assembly::DONE, 1.0));

        // The boot screen told to show the shutdown screen: it signs off
        // SIGN_OFF_HOLD seconds later; back to the boot screen, it does not.
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        c.closing(true, 20.0);
        let at = c.sign_off_at().unwrap();
        assert!((at - (20.0 + SIGN_OFF_HOLD as f64)).abs() < 1e-6, "{at}");
        c.closing(true, 21.0);
        assert_eq!(c.sign_off_at(), Some(at), "asked again, it keeps its time");
        c.closing(false, 21.0);
        assert_eq!(c.sign_off_at(), None);
        assert_eq!(c.motion(at + 10.0).mark_alpha, 1.0);
        // Told during the intro: the mark is drawn first, and seen whole.
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        c.closing(true, 0.2);
        assert!((c.sign_off_at().unwrap() - (INTRO + SIGN_OFF_HOLD) as f64).abs() < 1e-6);
    }

    #[test]
    fn leaving_fades_everything_or_all_but_the_mark() {
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        c.leave(false, 5.0);
        assert!(!c.left(5.0) && c.left(5.0 + OUTRO as f64));
        let gone = c.motion(5.0 + OUTRO as f64);
        assert_eq!((gone.mark_alpha, gone.ring_alpha, gone.text_alpha), (0.0, 0.0, 0.0));
        let half = c.motion(5.0 + OUTRO as f64 / 2.0);
        assert!(half.mark_alpha > 0.0 && half.mark_alpha < 1.0);

        // Retained, and early: the mark completes, the ring goes, the light
        // is left up.
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        c.leave(true, 0.4);
        let last = c.motion(0.4 + OUTRO as f64);
        assert_eq!(last.assembly, Assembly::DONE);
        assert_eq!((last.mark_alpha, last.mark_scale, last.ring_alpha, last.text_alpha), (1.0, 1.0, 0.0, 0.0));
        assert_eq!(last.light, 1.0);
        assert!((0..100).all(|i| c.motion(1.0 + i as f64 / 20.0) == last), "and stays so");
    }

    #[test]
    fn nothing_moves_without_animation() {
        for opening in [Opening::Intro, Opening::FadeIn] {
            let mut c = Choreography::new(opening, false, 0.0);
            assert!(!c.moving(0.0));
            assert_eq!(c.motion(0.0), Motion::REST);
            assert_eq!(c.motion(60.0), Motion::REST, "the light does not breathe, the mark does not sign off");
            assert_eq!(c.phase(3.0), crate::scene::REST_PHASE);
            c.prompt(true, 1.0);
            assert_eq!(c.motion(1.0).reveal, 1.0, "the unlock screen at once");
            c.progress(30, 2.0);
            assert_eq!(c.motion(2.0).ring_progress, Some(0.3));
            c.leave(false, 3.0);
            assert!(c.left(3.0), "no farewell");
            assert!(!c.moving(3.0));
        }
    }
}
