//! The edge of the screen the taskbar is at (`[taskbar] position`: the
//! bottom, as Windows 11 has it, or the top), and where everything that
//! opens from the taskbar goes because of it: Start, quick settings, the
//! notification centre, the widgets board, the hidden icons, menus, tool
//! tips, window previews, the volume and brightness display, the banners of
//! notifications and the Run dialog. They open away from the taskbar: up
//! from a taskbar at the bottom, down from one at the top.
//!
//! Everything here is arithmetic on sizes, so that every place can be
//! tested for both edges without a screen. The left and right edges are
//! not offered: a taskbar that stands upright is another taskbar (its
//! buttons under each other, a clock that fits a narrow column), not this
//! one turned.

use smithay_client_toolkit::shell::wlr_layer::Anchor;

/// Where a layer surface goes: its size, its margins (top, right, bottom,
/// left) and the position of its top-left corner on the output.
pub type Placement = ((u32, u32), (i32, i32, i32, i32), (f32, f32));

/// The edge of the screen the taskbar is at.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Edge {
    #[default]
    Bottom,
    Top,
}

/// Where along the taskbar's edge something goes.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Across {
    /// At the left edge of the output.
    Left,
    /// In the middle.
    Centre,
    /// At the right edge of the output.
    Right,
    /// This far from the left edge.
    FromLeft(f32),
    /// This far from the right edge.
    FromRight(f32),
}

impl Edge {
    /// From the compositor's `taskbar.position`: `top`, or anything else for
    /// the bottom.
    pub fn parse(value: Option<&str>) -> Self {
        match value {
            Some("top") => Edge::Top,
            _ => Edge::Bottom,
        }
    }

    pub fn is_top(self) -> bool {
        self == Edge::Top
    }

    /// The layer-shell anchor of the edge.
    pub fn anchor(self) -> Anchor {
        match self {
            Edge::Bottom => Anchor::BOTTOM,
            Edge::Top => Anchor::TOP,
        }
    }

    /// The margins (top, right, bottom, left) of a surface anchored to the
    /// edge that keeps `gap` from it.
    pub fn margins(self, gap: i32, right: i32, left: i32) -> (i32, i32, i32, i32) {
        match self {
            Edge::Bottom => (0, right, gap, left),
            Edge::Top => (gap, right, 0, left),
        }
    }

    /// The top of a surface `height` high that keeps `gap` from the edge
    /// of an output `output_height` high.
    pub fn top_of(self, output_height: f32, height: f32, gap: f32) -> f32 {
        match self {
            Edge::Bottom => output_height - gap - height,
            Edge::Top => gap,
        }
    }

    /// A surface of `size` that keeps `gap` from the edge of an output of
    /// size `output`, `across` it: its anchor and where it is.
    pub fn beside(self, across: Across, size: (f32, f32), output: (f32, f32), gap: f32) -> (Anchor, Placement) {
        let (sw, sh) = size;
        let (w, h) = output;
        let top = self.top_of(h, sh, gap);
        let (side, right, left, x) = match across {
            Across::Left => (Anchor::LEFT, 0.0, 0.0, 0.0),
            Across::Centre => (Anchor::empty(), 0.0, 0.0, ((w - sw) / 2.0).floor()),
            Across::Right => (Anchor::RIGHT, 0.0, 0.0, w - sw),
            Across::FromLeft(left) => (Anchor::LEFT, 0.0, left, left),
            Across::FromRight(right) => (Anchor::RIGHT, right, 0.0, w - right - sw),
        };
        (self.anchor() | side, ((sw as u32, sh as u32), self.margins(gap as i32, right as i32, left as i32), (x, top)))
    }

    /// Where a menu opened from the taskbar starts, for a taskbar whose
    /// surface has its top at `bar_top` and is `bar_height` high: the y of
    /// the menu's near edge, and whether it grows upwards from there. A
    /// little away from the bar, on the side of the screen's middle.
    pub fn menu_from_bar(self, bar_top: f32, bar_height: f32) -> (f32, bool) {
        match self {
            Edge::Bottom => (bar_top - 4.0, true),
            Edge::Top => (bar_top + bar_height + 4.0, false),
        }
    }

    /// The glyph of the button that shows the hidden icons: it points to
    /// where they open.
    pub fn opens_upwards(self) -> bool {
        self == Edge::Bottom
    }
}

/// The top of a tool tip's surface (`height` high, with `margin` of
/// shadow room around its box) for a control from `control_top` to
/// `control_bottom` on an output `output_height` high: above the control,
/// or below it when there is no room above or the control is on a taskbar
/// at the top (`below_first`), a few pixels away, and always on the output.
pub fn tooltip_top(control_top: f32, control_bottom: f32, height: f32, margin: f32, output_height: f32, below_first: bool) -> f32 {
    let above = control_top - 4.0 - height + margin;
    let below = (control_bottom + 4.0 - margin).min(output_height - height);
    if below_first || above < 0.0 { below.max(0.0) } else { above }.round()
}

#[cfg(test)]
mod tests {
    use super::*;

    const BAR: f32 = 48.0;
    const OUTPUTS: [(f32, f32); 4] = [(1024.0, 720.0), (1366.0, 768.0), (1920.0, 1080.0), (3840.0, 2160.0)];

    /// The rectangle a placement covers on the output.
    fn rect(placement: &Placement) -> (f32, f32, f32, f32) {
        let ((w, h), _, (x, y)) = *placement;
        (x, y, x + w as f32, y + h as f32)
    }

    #[test]
    fn the_position_is_read_as_the_compositor_sends_it() {
        assert_eq!(Edge::parse(Some("top")), Edge::Top);
        assert_eq!(Edge::parse(Some("bottom")), Edge::Bottom);
        assert_eq!(Edge::parse(None), Edge::Bottom, "older compositors do not say: the bottom");
        for odd in ["left", "right", "Top", "", "top "] {
            assert_eq!(Edge::parse(Some(odd)), Edge::Bottom, "{odd:?}: only the two edges this taskbar has");
        }
        assert_eq!(Edge::default(), Edge::Bottom);
        assert!(Edge::Top.is_top() && !Edge::Bottom.is_top());
        assert_eq!((Edge::Bottom.anchor(), Edge::Top.anchor()), (Anchor::BOTTOM, Anchor::TOP));
        assert!(Edge::Bottom.opens_upwards() && !Edge::Top.opens_upwards());
    }

    #[test]
    fn what_opens_from_the_taskbar_keeps_off_it_and_stays_on_the_output() {
        for output in OUTPUTS {
            for size in [(360.0, 500.0), (856.0, output.1 - BAR), (200.0, 80.0)] {
                // As far in from a side as the callers ask for: never further
                // than the surface leaves room.
                let room = (output.0 - size.0).max(0.0);
                for across in [Across::Left, Across::Centre, Across::Right, Across::FromLeft(room.min(300.0)), Across::FromRight(room.min(140.0))] {
                    for edge in [Edge::Bottom, Edge::Top] {
                        let (anchor, placement) = edge.beside(across, size, output, BAR);
                        let (left, top, right, bottom) = rect(&placement);
                        assert!(left >= 0.0 && right <= output.0 && top >= 0.0 && bottom <= output.1, "{edge:?} {across:?} {size:?} on {output:?}: {placement:?}");
                        // Clear of the taskbar's strip, and touching it.
                        match edge {
                            Edge::Bottom => assert_eq!(bottom, output.1 - BAR, "{across:?}: it ends where the taskbar begins"),
                            Edge::Top => assert_eq!(top, BAR, "{across:?}: it begins where the taskbar ends"),
                        }
                        // Anchored to the taskbar's edge and to no other, with
                        // the gap as the margin on that side: the compositor
                        // puts it where `origin` says.
                        assert!(anchor.contains(edge.anchor()) && !anchor.contains(if edge.is_top() { Anchor::BOTTOM } else { Anchor::TOP }));
                        let (_, (mt, mr, mb, ml), (x, _)) = placement;
                        assert_eq!(if edge.is_top() { (mt, mb) } else { (mb, mt) }, (BAR as i32, 0));
                        match across {
                            Across::Left => assert!(anchor.contains(Anchor::LEFT) && x == 0.0 && (ml, mr) == (0, 0)),
                            Across::Right => assert!(anchor.contains(Anchor::RIGHT) && right == output.0 && (ml, mr) == (0, 0)),
                            Across::Centre => assert!(!anchor.intersects(Anchor::LEFT | Anchor::RIGHT) && (x - (output.0 - size.0) / 2.0).abs() <= 1.0),
                            Across::FromLeft(by) => assert!(anchor.contains(Anchor::LEFT) && x == by && ml == by as i32),
                            Across::FromRight(by) => assert!(anchor.contains(Anchor::RIGHT) && right == output.0 - by && mr == by as i32),
                        }
                    }
                }
            }
        }
        // The same thing at the two edges is mirrored: as far below a
        // taskbar at the top as it is above one at the bottom.
        let (_, below) = Edge::Top.beside(Across::Centre, (640.0, 500.0), (1366.0, 768.0), BAR);
        let (_, above) = Edge::Bottom.beside(Across::Centre, (640.0, 500.0), (1366.0, 768.0), BAR);
        assert_eq!(rect(&below).1, 768.0 - rect(&above).3);
        assert_eq!((below.2).0, (above.2).0);
    }

    #[test]
    fn the_taskbar_itself_sits_at_its_edge_and_hides_behind_it() {
        for (_, h) in OUTPUTS {
            assert_eq!(Edge::Bottom.top_of(h, BAR, 0.0), h - BAR);
            assert_eq!(Edge::Top.top_of(h, BAR, 0.0), 0.0);
        }
        // Shown: no margin. Hidden: all but a sliver beyond the edge it is at.
        assert_eq!(Edge::Bottom.margins(0, 0, 0), (0, 0, 0, 0));
        assert_eq!(Edge::Bottom.margins(-46, 0, 0), (0, 0, -46, 0));
        assert_eq!(Edge::Top.margins(-46, 0, 0), (-46, 0, 0, 0));
    }

    #[test]
    fn menus_open_away_from_the_taskbar() {
        // A taskbar at the bottom of 1080: its surface begins at 1032.
        assert_eq!(Edge::Bottom.menu_from_bar(1032.0, BAR), (1028.0, true), "upwards, from just above it");
        assert_eq!(Edge::Top.menu_from_bar(0.0, BAR), (52.0, false), "downwards, from just below it");
    }

    #[test]
    fn tool_tips_go_above_a_control_or_below_one_on_a_taskbar_at_the_top() {
        let (height, margin, output) = (52.0, 12.0, 1080.0);
        // A button of a taskbar at the bottom (1036 to 1076): above it.
        let top = tooltip_top(1036.0, 1076.0, height, margin, output, false);
        assert_eq!(top + height - margin, 1032.0, "its box ends four pixels above the button");
        // A button of a taskbar at the top (4 to 44): below it, as near.
        let top = tooltip_top(4.0, 44.0, height, margin, output, true);
        assert_eq!(top + margin, 48.0, "its box begins four pixels below the button");
        assert!(top + height <= output);
        // A control near the top of a flyout: below, because above is off the output.
        assert_eq!(tooltip_top(10.0, 50.0, height, margin, output, false), 42.0);
        // Below is never off the output either.
        assert_eq!(tooltip_top(1040.0, 1078.0, height, margin, output, true), output - height);
        assert!(tooltip_top(0.0, 20.0, 400.0, margin, 300.0, true) >= 0.0);
    }
}
