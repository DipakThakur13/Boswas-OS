"""WCAG 2.1 contrast of everything the toolkit draws text on (standard library only).

Text: at least 4.5:1 (1.4.3) on every surface it can appear on, in every
state of the control. Exempt, as in WCAG: disabled controls and their text;
placeholder text is held to 3:1 here. Boundaries and marks of controls
(1.4.11): at least 3:1.
"""

from __future__ import annotations

import unittest

import support  # noqa: F401

from boswas_fluent.tokens import ACCENTS, SCHEMES, TEXT_CONTRAST, Theme, contrast

PAGE = ("background", "layer", "surface")                     # what a page is made of
SURFACES = PAGE + ("surface-raised", "flyout", "tooltip", "input-active", "card")
# The parts of a control that are drawn in the accent hue as a line or a mark (ADR-0106): the selection pill, a
# progress bar, the filled part of a slider, the underline of a focused text box, a progress ring, the dot of a
# slider's thumb. The accent itself is a fill behind 'on-accent' and need not stand out from the page.
ACCENT_MARK = "accent-text"
STATE_LAYERS = ("fill-control", "fill-control-hover", "fill-control-pressed", "fill-subtle-hover",
                "fill-subtle-pressed", "fill-disabled")
STATUSES = ("info", "success", "warning", "danger")


def themes():
    """Both schemes with every accent colour the desktop offers (Personalization > Colours)."""
    return [Theme(scheme, accent=accent) for scheme in SCHEMES for accent in ACCENTS]


class ContrastTest(unittest.TestCase):
    def check(self, theme: Theme, foreground: str, background: str, minimum: float, what: str) -> None:
        ratio = contrast(foreground, background)
        self.assertGreaterEqual(ratio, minimum, f"{theme!r}: {what}: {foreground} on {background} is "
                                                 f"{ratio:.2f}:1, needs {minimum}:1")

    def controls(self, theme: Theme) -> dict[str, str]:
        """Every opaque colour a control can have behind its text: each state layer on each page surface."""
        return {f"{layer} on {base}": theme.over(layer, base) for layer in STATE_LAYERS
                for base in PAGE + ("flyout",)}

    def test_body_text_on_every_surface_and_state(self):
        for theme in themes():
            backgrounds = {name: theme.color(name) for name in SURFACES} | self.controls(theme)
            backgrounds |= {f"{status}-tint": theme.color(f"{status}-tint") for status in STATUSES}
            for text in ("text", "text-secondary"):
                for name, colour in backgrounds.items():
                    self.check(theme, theme.color(text), colour, TEXT_CONTRAST, f"{text} on {name}")

    def test_muted_text(self):
        for theme in themes():
            for name in SURFACES:
                self.check(theme, theme.color("text-muted"), theme.color(name), TEXT_CONTRAST, f"muted on {name}")
            # Placeholder text in a text box (rest, hover, focused): the documented exemption, held to 3:1.
            for base in PAGE:
                for layer in ("fill-control", "fill-control-hover"):
                    self.check(theme, theme.color("text-muted"), theme.over(layer, base), 3.0,
                               f"placeholder on {layer} on {base}")

    def test_text_on_the_accent(self):
        for theme in themes():
            for fill in ("accent", "accent-fill-hover", "accent-fill-pressed"):
                self.check(theme, theme.color("on-accent"), theme.color(fill), TEXT_CONTRAST, f"on-accent on {fill}")
            for status in STATUSES:
                self.check(theme, theme.color("on-accent"), theme.color(f"{status}-fill"), TEXT_CONTRAST,
                           f"badge text on {status}-fill")

    def test_coloured_text(self):
        for theme in themes():
            for name in ("accent-text", "info-text", "success-text", "warning-text", "danger-text"):
                for surface in PAGE:
                    self.check(theme, theme.color(name), theme.color(surface), TEXT_CONTRAST, f"{name} on {surface}")
            # A hyperlink while hovered or pressed.
            for layer in ("fill-subtle-hover", "fill-subtle-pressed"):
                for base in ("background", "surface"):
                    self.check(theme, theme.color("accent-text-strong"), theme.over(layer, base), TEXT_CONTRAST,
                               f"link on {layer} on {base}")

    def test_control_boundaries_and_marks(self):
        for theme in themes():
            for base in PAGE:
                surface = theme.color(base)
                self.check(theme, theme.over("stroke-strong", base), surface, 3.0, f"strong stroke on {base}")
                self.check(theme, theme.color(ACCENT_MARK), surface, 3.0, f"accent mark on {base}")
                self.check(theme, theme.color("focus"), surface, 3.0, f"focus ring on {base}")
                for status in STATUSES:
                    self.check(theme, theme.color(status), surface, 3.0, f"{status} icon on {base}")
            for status in STATUSES:                               # the glyph inside a status icon
                self.check(theme, theme.color("on-status"), theme.color(status), 3.0, f"glyph on {status}")
            # What tells the state of a control that is filled with the accent: its glyph (the check of a check
            # box, the dot of a radio button, the thumb of a switch), in the ink of the accent.
            for fill in ("accent", "accent-fill-hover", "accent-fill-pressed", "accent-selected"):
                self.check(theme, theme.color("on-accent"), theme.color(fill), 3.0, f"glyph on {fill}")
            # The thumb of a slider carries the accent mark.
            self.check(theme, theme.color(ACCENT_MARK), theme.color("control-solid"), 3.0, "the dot of a thumb")
            # Between the ring and the control lies a line in the page colour, so the ring stands out
            # next to a control of any colour (an accent button, a status bar).
            self.check(theme, theme.color("focus"), theme.color("background"), 3.0, "focus ring on its inner line")

    def test_disabled_text_stays_visible(self):
        """Exempt from the 4.5:1 rule, but it must not vanish."""
        for theme in themes():
            for base in PAGE:
                self.check(theme, theme.over("text-disabled", base), theme.color(base), 2.0, f"disabled on {base}")


    def test_every_accent_has_a_colour_of_its_own(self):
        for scheme in SCHEMES:
            accents = [Theme(scheme, accent=accent).color("accent") for accent in ACCENTS]
            self.assertEqual(len(set(accents)), len(ACCENTS), f"{scheme}: {accents}")
            self.assertEqual(Theme(scheme, accent="lilac").color("accent"), Theme(scheme).color("accent"),
                             "the default hue is the token file's accent")

    def test_selections(self):
        """A selected row is the soft selection behind the text colours; the chosen segment carries the ink of
        the accent; the pill beside a selected row stands out on it (ADR-0106)."""
        for theme in themes():
            soft = theme.color("accent-soft")
            for text in ("text", "text-secondary"):
                self.check(theme, theme.color(text), soft, TEXT_CONTRAST, f"{text} on a selected row")
                self.check(theme, theme.color(text), theme.over("fill-subtle-hover", "accent-soft"), TEXT_CONTRAST,
                           f"{text} on a selected row under the pointer")
            self.check(theme, theme.color(ACCENT_MARK), soft, 3.0, "the pill on a selected row")
            self.check(theme, theme.color("on-accent"), theme.color("accent-selected"), TEXT_CONTRAST,
                       "the chosen segment")


if __name__ == "__main__":
    unittest.main()
