"""Contrast themes (Accessibility > Contrast themes): every text at 7:1 or more, outlines and focus visible, the
setting read from the compositor's files, glass off, and the style sheet and palette built from them."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import support

from boswas_fluent import appearance
from boswas_fluent.tokens import CONTRAST_TEXT, CONTRAST_THEMES, ROLES, Theme, TokenError, contrast

if support.PYSIDE:
    from PySide6.QtGui import QPalette

    import boswas_fluent as fluent
    from boswas_fluent import qss, testing, theming

    Base = testing.FluentTestCase
else:
    Base = unittest.TestCase

TEXTS = ("text", "text-secondary", "text-muted", "info", "danger", "warning", "success", "accent-text", "info-text",
         "danger-text")
SURFACES = ("background", "surface", "surface-raised", "chrome", "layer", "card", "flyout", "tooltip")


class ContrastTokensTest(unittest.TestCase):
    """The themes of the token file (standard library only)."""

    def test_every_text_has_seven_to_one_on_every_surface(self):
        for name in CONTRAST_THEMES:
            theme = Theme("dark", contrast=name)
            for surface in SURFACES:
                for text in TEXTS:
                    ratio = contrast(theme.color(text), theme.color(surface))
                    self.assertGreaterEqual(ratio, CONTRAST_TEXT, f"{name}: {text} on {surface}: {ratio:.2f}")
            self.assertGreaterEqual(contrast(theme.color("on-accent"), theme.color("accent")), CONTRAST_TEXT, name)
            self.assertGreaterEqual(contrast(theme.system_colour("button-text"), theme.system_colour("button-face")),
                                    CONTRAST_TEXT, name)
            self.assertGreaterEqual(contrast(theme.system_colour("hyperlink"), theme.color("background")),
                                    CONTRAST_TEXT, name)

    def test_outlines_focus_and_selection_are_visible_and_opaque(self):
        for name in CONTRAST_THEMES:
            theme = Theme("light", contrast=name)
            for stroke in ("stroke-control", "stroke-surface", "stroke-divider", "stroke-window", "stroke-strong"):
                colour, alpha = theme.rgba(stroke)
                self.assertEqual((colour, alpha), (theme.color("text"), 1.0), f"{name} {stroke}")
            self.assertGreaterEqual(contrast(theme.color("focus"), theme.color("background")), 3.0, name)
            self.assertGreaterEqual(contrast(theme.color("accent"), theme.color("background")), 3.0, name)
            self.assertEqual(theme.rgba("fill-subtle-hover")[1], 0.0, f"{name}: no translucent hover layer")
            self.assertEqual(theme.rgba("fill-control"), (theme.system_colour("button-face"), 1.0))
            self.assertEqual(theme.rgba("text-disabled"), (theme.system_colour("disabled-text"), 1.0))

    def test_a_contrast_theme_brings_its_scheme_and_is_its_own_theme(self):
        self.assertEqual(Theme("dark", contrast="dune").scheme, "light")
        self.assertEqual(Theme("light", contrast="starlight").scheme, "dark")
        self.assertNotEqual(Theme("dark", contrast="dusk"), Theme("dark"))
        self.assertEqual(Theme("dark", contrast="dusk"), Theme("dark", contrast="dusk"))
        self.assertIn("contrast='dusk'", repr(Theme("dark", contrast="dusk")))
        with self.assertRaises(TokenError):
            Theme("dark", contrast="neon")
        with self.assertRaises(TokenError):
            Theme("dark").system_colour("text")
        for role in ROLES:
            Theme("dark", contrast="lagoon").color(role)


class ContrastAppearanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.user = Path(self.tmp.name) / "boswas"
        self.user.mkdir()

    def read(self) -> appearance.Appearance:
        return appearance.read_appearance(system_files=(), user=self.user)

    def test_the_setting_is_read_and_turns_glass_off(self):
        self.assertEqual((self.read().contrast, self.read().high_contrast), ("", False))
        (self.user / "compositor.toml").write_text('[accessibility]\ncontrast_theme = "dusk"\n')
        self.assertEqual((self.read().contrast, self.read().high_contrast), ("dusk", True))
        (self.user / "compositor.toml").write_text('[accessibility]\ncontrast_theme = "none"\n')
        self.assertEqual(self.read().contrast, "")
        (self.user / "compositor.toml").write_text('[accessibility]\ncontrast_theme = "neon"\n')
        self.assertEqual(self.read().contrast, "", "an unknown theme is none")
        # [accessibility] is never in the preset's file: a preset does not end a contrast theme.
        (self.user / "compositor.toml").write_text('[accessibility]\ncontrast_theme = "starlight"\n')
        (self.user / "appearance.toml").write_text('[appearance]\nscheme = "light"\n')
        self.assertEqual(self.read().contrast, "starlight")


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
class ContrastStyleTest(Base):
    def test_the_style_sheet_and_the_palette_take_the_system_colours(self):
        for name in CONTRAST_THEMES:
            theme = Theme("dark", contrast=name)
            sheet = qss.build(theme, "/nonexistent")
            self.assertIn(theme.color("text"), sheet.upper())
            self.assertIn(theme.system_colour("button-face"), sheet.upper(), f"{name}: buttons have their face")
            palette = theming.build_palette(theme)
            self.assertEqual(palette.color(QPalette.ColorRole.Window).name().upper(), theme.system_colour("background"))
            self.assertEqual(palette.color(QPalette.ColorRole.Highlight).name().upper(),
                             theme.system_colour("selected-background"))
            self.assertEqual(palette.color(QPalette.ColorRole.HighlightedText).name().upper(),
                             theme.system_colour("selected-text"))
            disabled = palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text).name().upper()
            self.assertGreaterEqual(contrast(disabled, theme.system_colour("background")), CONTRAST_TEXT, name)


if __name__ == "__main__":
    unittest.main()
