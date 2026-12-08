//! Motion: the timing curves of Boswas UI and the choreography of the boot
//! screen.
//!
//! Everything that moves is a pure function of the clock, so a busy system
//! makes the picture update less often but never faster, slower or uneven,
//! and the review frames and the tests can ask for any moment.
//!
//! * **Intro** (boot, once, [`INTRO`] seconds): the gear fades in and
//!   settles from 94 % to its size (never turned); the arc is drawn by a
//!   soft-edged sweep from its upper end round to its lower end; the command
//!   prompt `>` fades in as it slides the last few units from the left; then
//!   the cursor comes on, and the ring fades in under the mark.
//! * **Cursor**: from then on the cursor blinks like a terminal's, on for
//!   [`BLINK_HALF`] seconds and off as long, each change eased over
//!   [`BLINK_EASE`] seconds, for as long as the boot screen waits. On the
//!   unlock screen it stays on (the caret of the text box blinks there).
//! * **Fade-in** (shutdown and restart, [`FADE_IN`]): everything appears,
//!   the whole mark with its cursor on.
//! * **Sign-off** (shutdown and restart, [`SIGN_OFF`] seconds): once the
//!   cursor has blinked [`SIGN_OFF_BLINKS`] times, the mark leaves in the
//!   reverse of its intro: the cursor goes out, the prompt slides back to
//!   the left as it fades, the arc is wiped back to its upper end, the gear
//!   fades as it shrinks. The ring and the status line stay until the
//!   machine is off.
//! * **Glide** ([`GLIDE`]): when a passphrase is asked for, the mark glides
//!   up and shrinks and the prompt fades and slides in; when it is answered,
//!   the reverse.
//! * **Outro** ([`OUTRO`]): on `quit`, everything fades to the background;
//!   on `quit --retain`, only the ring and the text, leaving the whole mark
//!   with its cursor on.
//!
//! With `--static` (reduced motion) nothing moves: the whole mark with its
//! cursor on, and a still ring.

use crate::assets;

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

/// Seconds the intro takes, from the first frame to the mark complete
/// with its cursor on and the ring in.
pub const INTRO: f32 = 1.4;
/// The stages of the intro: (start, end) in seconds.
pub const GEAR_FADE: (f32, f32) = (0.0, 0.5);
pub const GEAR_SETTLE: (f32, f32) = (0.0, 0.9);
pub const ARC_SWEEP: (f32, f32) = (0.2, 0.85);
pub const PROMPT_IN: (f32, f32) = (0.6, 1.0);
/// The moment the cursor is first fully on (it fades in over the
/// [`BLINK_EASE`] before it); its blink counts from here.
pub const CURSOR_ON: f32 = 1.15;
pub const RING_FADE: (f32, f32) = (0.9, 1.3);
/// The size the gear settles from during the intro (and the mark shrinks
/// to as it signs off).
pub const MARK_FROM: f32 = 0.94;

/// The cursor's blink: on for this long, then off as long (a terminal's
/// cursor, and the caret of the text box, blink at this rate).
pub const BLINK_HALF: f32 = 0.53;
/// How long the cursor takes to come on or go out (part of each half).
pub const BLINK_EASE: f32 = 0.14;
/// A whole blink, on and off.
pub const BLINK_PERIOD: f32 = 2.0 * BLINK_HALF;

/// The fade-in of the shutdown and restart screens, in seconds.
pub const FADE_IN: f32 = assets::MOTION_SLOW;
/// How often the cursor blinks on the shutdown and restart screens before
/// the mark signs off.
pub const SIGN_OFF_BLINKS: u32 = 2;
/// The mark's sign-off, in seconds, and its stages: (start, end) in seconds
/// after it begins. The reverse of the intro.
pub const SIGN_OFF: f32 = 1.2;
pub const OFF_PROMPT: (f32, f32) = (0.1, 0.45);
pub const OFF_ARC: (f32, f32) = (0.3, 0.9);
pub const OFF_GEAR_FADE: (f32, f32) = (0.65, SIGN_OFF);
pub const OFF_GEAR_SHRINK: (f32, f32) = (0.5, SIGN_OFF);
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
/// (smoothstep): the pace of the arc's sweep and of the cursor's blink.
fn smooth(s: f32) -> f32 {
    let s = if s.is_nan() { 0.0 } else { s.clamp(0.0, 1.0) };
    s * s * (3.0 - 2.0 * s)
}

/// How much of the cursor shows `t` seconds after it came fully on: on for
/// a half of the blink, then off for the other, each change a soft fade.
/// A little before 0 it is coming on.
pub fn blink(t: f32) -> f32 {
    let p = t.rem_euclid(BLINK_PERIOD);
    if p < BLINK_HALF - BLINK_EASE {
        1.0
    } else if p < BLINK_HALF {
        1.0 - smooth((p - (BLINK_HALF - BLINK_EASE)) / BLINK_EASE)
    } else if p < BLINK_PERIOD - BLINK_EASE {
        0.0
    } else {
        smooth((p - (BLINK_PERIOD - BLINK_EASE)) / BLINK_EASE)
    }
}

/// How far the mark is drawn, beyond the gear (which the mark's opacity and
/// size bring in): 1, 1 when complete.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Assembly {
    /// The sweep that draws the arc from its upper end, 0..1.
    pub arc: f32,
    /// The prompt: it fades in as it slides the last few units from the
    /// left, 0..1.
    pub prompt: f32,
}

impl Assembly {
    pub const DONE: Assembly = Assembly { arc: 1.0, prompt: 1.0 };
    pub const NOTHING: Assembly = Assembly { arc: 0.0, prompt: 0.0 };

    /// From this towards `to`, `t` of the way.
    fn toward(self, to: Assembly, t: f32) -> Assembly {
        Assembly { arc: lerp(self.arc, to.arc, t), prompt: lerp(self.prompt, to.prompt, t) }
    }
}

/// Everything that moves, at one moment.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Motion {
    pub assembly: Assembly,
    /// Opacity of the mark (during the intro: of the gear).
    pub mark_alpha: f32,
    /// Size of the mark about the gear's centre, 1 at rest.
    pub mark_scale: f32,
    /// How much of the cursor shows (its blink), with the light round it.
    pub cursor: f32,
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
    /// Nothing moving: the whole mark with its cursor on, everything shown,
    /// the boot screen.
    pub const REST: Motion = Motion {
        assembly: Assembly::DONE,
        mark_alpha: 1.0,
        mark_scale: 1.0,
        cursor: 1.0,
        ring_alpha: 1.0,
        text_alpha: 1.0,
        reveal: 0.0,
        ring_progress: None,
    };
}

/// The cursor during the intro, `t` seconds in: off, then coming on just
/// before [`CURSOR_ON`], then blinking.
fn intro_cursor(t: f32) -> f32 {
    if t < CURSOR_ON - BLINK_EASE {
        0.0
    } else {
        blink(t - CURSOR_ON)
    }
}

/// The intro at `t` seconds.
pub fn intro(t: f32) -> Motion {
    let decelerate = assets::DECELERATE;
    Motion {
        assembly: Assembly { arc: smooth(span(t, ARC_SWEEP)), prompt: decelerate.at(span(t, PROMPT_IN)) },
        mark_alpha: decelerate.at(span(t, GEAR_FADE)),
        mark_scale: lerp(MARK_FROM, 1.0, decelerate.at(span(t, GEAR_SETTLE))),
        cursor: intro_cursor(t),
        ring_alpha: decelerate.at(span(t, RING_FADE)),
        ..Motion::REST
    }
}

/// The fade-in of the shutdown and restart screens at `t` seconds.
pub fn fade_in(t: f32) -> Motion {
    let a = assets::DECELERATE.at(t / FADE_IN);
    Motion { mark_alpha: a, mark_scale: lerp(MARK_FROM + 0.03, 1.0, a), ring_alpha: a, text_alpha: a, ..Motion::REST }
}

/// The mark `t` seconds into its sign-off, with the cursor as its blink
/// would have it (`blinking`): the intro played backwards, each stage on its
/// own curve reversed in time, so it leaves as it came. The ring and the
/// text are not part of it.
pub fn sign_off(t: f32, blinking: f32) -> Motion {
    let decelerate = assets::DECELERATE;
    let back = |stage: (f32, f32)| 1.0 - span(t, stage);
    Motion {
        assembly: Assembly { arc: smooth(back(OFF_ARC)), prompt: decelerate.at(back(OFF_PROMPT)) },
        mark_alpha: decelerate.at(back(OFF_GEAR_FADE)),
        mark_scale: lerp(MARK_FROM, 1.0, decelerate.at(back(OFF_GEAR_SHRINK))),
        // The cursor goes out first, as it would in its blink, and does not
        // come back.
        cursor: blinking.min(1.0 - smooth(t / BLINK_EASE)),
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

    /// Seconds after the opening when the cursor is first fully on: its
    /// blink counts from there.
    fn cursor_on(&self) -> f32 {
        match self.opening {
            Opening::Intro => CURSOR_ON,
            Opening::FadeIn => FADE_IN,
        }
    }

    /// The screen became the shutdown or restart screen (`true`), or the
    /// boot screen again. Shutting down, the mark signs off once its cursor
    /// has blinked [`SIGN_OFF_BLINKS`] more times: as it goes out the next
    /// time after that, so that the cursor's last blink is its sign-off.
    pub fn closing(&mut self, closing: bool, now: f64) {
        if !closing {
            self.signing_off = None;
            return;
        }
        if self.signing_off.is_some() {
            return;
        }
        let blinks = SIGN_OFF_BLINKS as f64 * BLINK_PERIOD as f64;
        let first_out = self.opened + (self.cursor_on() + BLINK_HALF - BLINK_EASE) as f64;
        let earliest = now.max(self.opened + self.opening_secs() as f64) + blinks;
        let periods = ((earliest - first_out) / BLINK_PERIOD as f64).ceil().max(0.0);
        self.signing_off = Some(first_out + periods * BLINK_PERIOD as f64);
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
    /// been up for a while, with the cursor at the start of a blink (tests).
    /// A sign-off keeps its time.
    pub fn settle(&mut self, now: f64) {
        self.opened = now - (self.cursor_on() + 100.0 * BLINK_PERIOD) as f64;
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
    /// refresh. While the unlock screen is shown and settled, nothing does
    /// (the caret and the shake are the daemon's).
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
        let blinking = blink(age - self.cursor_on());
        let mut m = match self.opening {
            Opening::Intro if age < INTRO => intro(age),
            Opening::FadeIn if age < FADE_IN => fade_in(age),
            _ => Motion { cursor: blinking, ..Motion::REST },
        };
        // Shutting down: the mark signs off, unless a prompt is shown (then
        // the mark is above it, whole).
        if let Some(at) = self.signing_off.filter(|&at| now >= at) {
            let off = sign_off((now - at) as f32, blinking);
            let k = 1.0 - reveal;
            m.assembly = m.assembly.toward(off.assembly, k);
            m.mark_alpha = lerp(m.mark_alpha, off.mark_alpha, k);
            m.mark_scale = lerp(m.mark_scale, off.mark_scale, k);
            m.cursor = lerp(m.cursor, off.cursor, k);
        }
        // On the unlock screen the cursor stays on: the caret blinks there.
        m.cursor = lerp(m.cursor, 1.0, reveal);
        m.reveal = reveal;
        m.ring_progress = self.progress_at(now);
        if let Some((s, _, retain)) = out {
            let fade = 1.0 - assets::ACCELERATE.at(s);
            m.ring_alpha *= fade;
            m.text_alpha *= fade;
            if retain {
                // The frame left behind: the whole mark, its cursor on.
                m.assembly = m.assembly.toward(Assembly::DONE, s);
                m.mark_alpha = lerp(m.mark_alpha, 1.0, s);
                m.mark_scale = lerp(m.mark_scale, 1.0, s);
                m.cursor = lerp(m.cursor, 1.0, s);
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
    fn the_intro_draws_the_mark_and_ends_at_rest() {
        let start = intro(0.0);
        assert_eq!(start.mark_alpha, 0.0, "nothing of the mark at first");
        assert_eq!((start.assembly, start.cursor, start.ring_alpha), (Assembly::NOTHING, 0.0, 0.0));
        assert!((start.mark_scale - MARK_FROM).abs() < 1e-6);
        // In order: the gear comes in, the arc is drawn, the prompt slides
        // in, the cursor comes on.
        let early = intro(0.3);
        assert!(early.mark_alpha > 0.5 && early.assembly.arc < 0.2 && early.assembly.prompt == 0.0);
        let mid = intro(0.7);
        assert!(mid.mark_alpha == 1.0 && mid.assembly.arc > 0.6 && mid.assembly.arc < 1.0, "{mid:?}");
        assert!(mid.assembly.prompt > 0.0 && mid.assembly.prompt < 0.9 && mid.cursor == 0.0, "{mid:?}");
        let late = intro(1.0);
        assert!(late.assembly == Assembly::DONE && late.cursor == 0.0 && late.ring_alpha > 0.0, "{late:?}");
        assert_eq!(intro(CURSOR_ON).cursor, 1.0);
        assert!(intro(CURSOR_ON - BLINK_EASE / 2.0).cursor > 0.0, "it comes on gently");
        // Never turned: the gear only fades and grows, by six percent at most.
        for i in 0..=140 {
            let m = intro(i as f32 / 100.0);
            assert!(m.mark_scale >= MARK_FROM - 1e-6 && m.mark_scale <= 1.0);
        }
        // Settled: the motion at the end of the intro is the motion at rest.
        assert_eq!(intro(INTRO), Motion::REST);
        const { assert!(INTRO >= 1.2 && INTRO <= 1.6) };
        // No stage jumps: every change is spread over many frames (a jump
        // would be a thousand per second here).
        for f in [
            &(|t: f32| intro(t).mark_alpha) as &dyn Fn(f32) -> f32,
            &|t| intro(t).mark_scale,
            &|t| intro(t).assembly.arc,
            &|t| intro(t).assembly.prompt,
            &|t| intro(t).cursor,
            &|t| intro(t).ring_alpha,
        ] {
            assert!(fastest(f, (0.0, INTRO)) < 30.0);
        }
    }

    #[test]
    fn the_cursor_blinks_like_a_terminals() {
        // On for 530 ms and off for as long, each change eased.
        assert_eq!(blink(0.0), 1.0);
        assert_eq!(blink(BLINK_HALF - BLINK_EASE - 0.001), 1.0);
        assert_eq!(blink(BLINK_HALF + 0.001), 0.0);
        assert_eq!(blink(BLINK_PERIOD - BLINK_EASE - 0.001), 0.0);
        assert!((blink(BLINK_PERIOD) - 1.0).abs() < 1e-5 && (blink(7.0 * BLINK_PERIOD) - 1.0).abs() < 1e-3);
        let half_out = blink(BLINK_HALF - BLINK_EASE / 2.0);
        assert!(half_out > 0.2 && half_out < 0.8, "{half_out}");
        // Shown as long as hidden.
        let shown = (0..1060).filter(|ms| blink(*ms as f32 / 1000.0) >= 0.5).count();
        assert!((shown as i32 - 530).abs() <= 2, "{shown} ms");
        // Eased, not switched: at most a few frames from one to the other.
        let top = fastest(blink, (0.0, 3.0 * BLINK_PERIOD));
        assert!(top < 1.6 / BLINK_EASE && top > 1.0 / BLINK_EASE, "{top}");
    }

    #[test]
    fn the_fade_in_and_the_sign_off() {
        assert_eq!(fade_in(0.0).mark_alpha, 0.0);
        assert_eq!(fade_in(FADE_IN), Motion::REST);
        // The sign-off is the intro in reverse: the cursor goes out, then the
        // prompt, the arc and the gear.
        let begin = sign_off(0.0, 1.0);
        assert_eq!((begin.assembly, begin.mark_alpha, begin.mark_scale, begin.cursor), (Assembly::DONE, 1.0, 1.0, 1.0));
        let a = sign_off(0.2, 1.0);
        assert!(a.cursor == 0.0 && a.assembly.prompt < 1.0 && a.assembly.arc == 1.0, "{a:?}");
        let b = sign_off(0.6, 1.0);
        assert!(b.assembly.prompt == 0.0 && b.assembly.arc > 0.0 && b.assembly.arc < 1.0 && b.mark_alpha == 1.0);
        let c = sign_off(1.0, 1.0);
        assert!(c.assembly.arc == 0.0 && c.mark_alpha > 0.0 && c.mark_alpha < 1.0 && c.mark_scale < 1.0, "{c:?}");
        let end = sign_off(SIGN_OFF, 1.0);
        assert_eq!((end.assembly, end.mark_alpha, end.cursor), (Assembly::NOTHING, 0.0, 0.0));
        assert!((end.mark_scale - MARK_FROM).abs() < 1e-6, "never turned, only smaller");
        // A cursor that is out in its blink stays out.
        assert_eq!(sign_off(0.01, 0.0).cursor, 0.0);
        for f in [
            &(|t: f32| sign_off(t, 1.0).mark_alpha) as &dyn Fn(f32) -> f32,
            &|t| sign_off(t, 1.0).mark_scale,
            &|t| sign_off(t, 1.0).assembly.arc,
            &|t| sign_off(t, 1.0).assembly.prompt,
        ] {
            assert!(fastest(f, (0.0, SIGN_OFF)) < 30.0);
        }
    }

    #[test]
    fn the_choreography_of_a_boot() {
        let mut c = Choreography::new(Opening::Intro, true, 10.0);
        assert!(c.moving(10.0));
        assert_eq!(c.motion(10.0).mark_alpha, 0.0);
        assert_eq!(c.motion(10.0 + 0.7), intro(0.7));
        assert_eq!(c.sign_off_at(), None, "the boot screen keeps its mark");
        // After the intro the cursor blinks, going on from where the intro
        // left it, and the ring turns.
        for t in [INTRO, INTRO + 0.3, INTRO + 2.0, INTRO + 30.7] {
            let m = c.motion(10.0 + t as f64);
            assert_eq!(m.cursor, blink(t - CURSOR_ON));
            assert_eq!((m.assembly, m.mark_alpha, m.ring_alpha), (Assembly::DONE, 1.0, 1.0));
        }
        let cursor = |t: f32| c.motion(10.0 + t as f64).cursor;
        assert!(fastest(cursor, (0.0, 6.0)) < 30.0, "no jump at the end of the intro");
        assert!((0..100).any(|i| cursor(3.0 + i as f32 / 50.0) == 0.0), "it goes out");
        assert!(c.moving(30.0));
        // The ring's cycle begins as it fades in, with its shortest arc.
        assert!(c.phase(10.0 + RING_FADE.0 as f64).abs() < 1e-4);
        assert!((c.phase(10.0 + RING_FADE.0 as f64 + 0.5) - 0.25).abs() < 1e-4);

        // A prompt: the glide takes GLIDE seconds, there and back.
        c.prompt(true, 20.0);
        assert!((c.motion(20.0 + GLIDE as f64 / 2.0).reveal - 0.5).abs() < 1e-3);
        assert_eq!(c.motion(20.0 + GLIDE as f64).reveal, 1.0);
        assert!(!c.moving(21.0), "the settled unlock screen does not move");
        assert!((0..100).all(|i| c.motion(21.0 + i as f64 / 50.0).cursor == 1.0), "nor does the cursor");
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

        // Settled: nothing left of the opening or the glide, the cursor on.
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        c.prompt(true, 0.1);
        c.settle(0.2);
        let settled = c.motion(0.2);
        assert_eq!((settled.reveal, settled.assembly, settled.cursor), (1.0, Assembly::DONE, 1.0));
    }

    #[test]
    fn shutting_down_the_cursor_blinks_then_the_mark_signs_off() {
        let c = Choreography::new(Opening::FadeIn, true, 5.0);
        let at = c.sign_off_at().expect("the shutdown screen signs off");
        // The cursor blinks, then goes out as the mark signs off: twice it
        // goes out and comes back first.
        let cursor = |t: f64| c.motion(t).cursor;
        let mut outs = 0;
        let mut was_on = true;
        let mut t = 5.0 + FADE_IN as f64;
        while t < at {
            let on = cursor(t) > 0.5;
            outs += usize::from(was_on && !on);
            was_on = on;
            t += 0.005;
        }
        assert_eq!(outs, SIGN_OFF_BLINKS as usize, "blinks before the sign-off");
        assert!(at - 5.0 > 2.0 && at - 5.0 < 3.2, "{}", at - 5.0);
        assert_eq!(c.motion(at - 0.001).mark_alpha, 1.0);
        let gone = c.motion(at + SIGN_OFF as f64);
        assert_eq!((gone.mark_alpha, gone.cursor, gone.assembly), (0.0, 0.0, Assembly::NOTHING));
        assert_eq!((gone.ring_alpha, gone.text_alpha), (1.0, 1.0), "the ring and the status line stay");
        assert_eq!(c.motion(at + 60.0).mark_alpha, 0.0, "and the mark does not come back");
        // Continuous all the way.
        for f in [
            &(|t: f32| c.motion(t as f64).mark_alpha) as &dyn Fn(f32) -> f32,
            &|t| c.motion(t as f64).cursor,
            &|t| c.motion(t as f64).assembly.arc,
            &|t| c.motion(t as f64).mark_scale,
        ] {
            assert!(fastest(f, (5.0 + FADE_IN, at as f32 + SIGN_OFF + 0.5)) < 30.0);
        }
        // A prompt brings the whole mark back above it.
        let mut asked = c.clone();
        asked.prompt(true, at + 2.0);
        let m = asked.motion(at + 2.0 + GLIDE as f64);
        assert_eq!((m.mark_alpha, m.assembly, m.cursor), (1.0, Assembly::DONE, 1.0));

        // The boot screen told to show the shutdown screen: it signs off after
        // two more blinks, as its cursor goes out; back to the boot screen, it
        // does not.
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        c.closing(true, 20.0);
        let at = c.sign_off_at().unwrap();
        assert!(at >= 20.0 + 2.0 * BLINK_PERIOD as f64 && at < 20.0 + 3.0 * BLINK_PERIOD as f64, "{at}");
        let phase = ((at as f32 - CURSOR_ON) / BLINK_PERIOD).fract() * BLINK_PERIOD;
        assert!((phase - (BLINK_HALF - BLINK_EASE)).abs() < 1e-3, "{phase}");
        c.closing(true, 21.0);
        assert_eq!(c.sign_off_at(), Some(at), "asked again, it keeps its time");
        c.closing(false, 21.0);
        assert_eq!(c.sign_off_at(), None);
        assert_eq!(c.motion(at + 10.0).mark_alpha, 1.0);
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

        // Retained, and early: the mark completes, the ring goes, the cursor
        // is left on.
        let mut c = Choreography::new(Opening::Intro, true, 0.0);
        c.leave(true, 0.4);
        let last = c.motion(0.4 + OUTRO as f64);
        assert_eq!(last.assembly, Assembly::DONE);
        assert_eq!((last.mark_alpha, last.mark_scale, last.ring_alpha, last.text_alpha), (1.0, 1.0, 0.0, 0.0));
        assert_eq!(last.cursor, 1.0);
        assert!((0..100).all(|i| c.motion(1.0 + i as f64 / 20.0) == last), "and stays so");
    }

    #[test]
    fn nothing_moves_without_animation() {
        for opening in [Opening::Intro, Opening::FadeIn] {
            let mut c = Choreography::new(opening, false, 0.0);
            assert!(!c.moving(0.0));
            assert_eq!(c.motion(0.0), Motion::REST);
            assert_eq!(c.motion(60.0), Motion::REST, "the cursor does not blink, the mark does not sign off");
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
