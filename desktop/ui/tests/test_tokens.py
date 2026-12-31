"""The Boswas UI token file and the KDE colour schemes generated from it
(standard library only)."""

from __future__ import annotations

import importlib.util
import json
import re
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parent.parent
HEX = re.compile(r"^#[0-9A-F]{6}$")


def load_generator():
    spec = importlib.util.spec_from_file_location("build_kde_colors", UI / "tools" / "build_kde_colors.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def luminance(colour: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class Tokens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tokens = json.loads((UI / "tokens.json").read_text(encoding="utf-8"))
        cls.generator = load_generator()

    def test_palette_is_upper_case_hex_without_the_retired_teal(self):
        colours = []
        for family, value in self.tokens["color"].items():
            colours += list(value.values()) if isinstance(value, dict) else [value]
        self.assertGreater(len(colours), 40)
        for colour in colours:
            self.assertRegex(colour, HEX)
            self.assertNotIn(colour, ("#17C6C0", "#2ED3CD"))

    def test_contrast_themes_keep_every_text_at_seven_to_one(self):
        """Accessibility > Contrast themes: WCAG 2.1 AAA (1.4.6) for every text of every theme."""
        themes = {name: value for name, value in self.tokens["contrast"].items() if name != "comment"}
        self.assertEqual(sorted(themes), ["dune", "dusk", "lagoon", "starlight"])
        keys = {"label", "scheme", "background", "text", "hyperlink", "disabled-text", "selected-text",
                "selected-background", "button-text", "button-face"}
        labels = set()
        for name, theme in themes.items():
            self.assertEqual(set(theme), keys, name)
            self.assertIn(theme["scheme"], ("dark", "light"), name)
            for key in keys - {"label", "scheme"}:
                self.assertRegex(theme[key], HEX, f"{name}.{key}")
            for text, behind in (("text", "background"), ("hyperlink", "background"), ("disabled-text", "background"),
                                 ("selected-text", "selected-background"), ("button-text", "button-face"),
                                 ("button-text", "background")):
                ratio = contrast(theme[text], theme[behind])
                self.assertGreaterEqual(ratio, 7.0, f"{name}: {text} on {behind}: {ratio:.2f}")
            self.assertGreaterEqual(contrast(theme["selected-background"], theme["background"]), 3.0,
                                    f"{name}: the selection and the hover outline are visible")
            dark = luminance(theme["background"]) < luminance(theme["text"])
            self.assertEqual(theme["scheme"], "dark" if dark else "light", f"{name}: its icons go with it")
            labels.add(theme["label"])
        self.assertEqual(len(labels), len(themes), "each theme has a name of its own")

    def test_every_reference_resolves(self):
        for scheme in ("dark", "light"):
            for name, reference in self.tokens["semantic"][scheme].items():
                self.assertRegex(self.generator.resolve(self.tokens, scheme, "@" + name), HEX, f"{scheme}.{name}")
        icon = self.tokens["icon"]
        for group in ("hues", "materials"):
            for name, parts in icon[group].items():
                for key in ("from", "to", "light", "deep", "glyph", "accent"):
                    self.assertRegex(self.generator.resolve(self.tokens, "dark", parts[key]), HEX,
                                     f"icon.{group}.{name}.{key}")
        for key in ("highlight", "shade", "shadow"):
            self.assertRegex(self.generator.resolve(self.tokens, "dark", icon["light"][key]), HEX, f"icon.light.{key}")

    def test_the_specification_values(self):
        """The fixed values of the Boswas UI specification."""
        self.assertEqual(self.tokens["radius"]["window"], 12)
        self.assertEqual(self.tokens["radius"]["control"], 8)
        self.assertEqual(self.tokens["spacing"]["unit"], 4)
        self.assertEqual(self.tokens["type"]["scale"], [12, 14, 16, 20, 28, 40])
        for key in ("fast-ms", "normal-ms", "slow-ms"):
            self.assertTrue(120 <= self.tokens["motion"][key] <= 250, key)
        self.assertLessEqual({"desktop", "window", "flyout", "dialog"}, set(self.tokens["elevation"]))

    def test_the_fluent_geometry(self):
        """Nothing is square: controls are rounded, cards and windows rounder, flyouts and the shell's panels
        rounder still, and buttons are pills; the shell's fixed sizes are whole logical pixels."""
        radius = self.tokens["radius"]
        self.assertGreaterEqual(radius["control"], 8)
        self.assertLess(radius["control"], radius["card"])
        self.assertLessEqual(radius["window"], radius["flyout"])
        self.assertLessEqual(radius["flyout"], radius["panel"])
        self.assertTrue(16 <= radius["flyout"] <= 20 and 16 <= radius["panel"] <= 20)
        self.assertGreaterEqual(radius["pill"], 999)
        shell = self.tokens["shell"]
        self.assertEqual(shell["taskbar-height"], 48)
        self.assertEqual(shell["titlebar-height"], 32)
        self.assertEqual(shell["caption-button"], [46, 32])
        for scheme in ("dark", "light"):
            for group in ("stroke", "fill"):
                values = self.tokens[group][scheme]
                self.assertIn(values["color"], ("white", "black"))
                for key, value in values.items():
                    if key != "color":
                        self.assertTrue(0 < value <= 0.25, f"{group}.{scheme}.{key}")
        for name, material in self.tokens["material"].items():
            if name == "comment":
                continue
            self.assertTrue(0 < material["tint-opacity"] <= 1, name)
            self.assertRegex(self.generator.resolve(self.tokens, "dark", material["tint"]), HEX, name)

    def test_glass(self):
        """Boswas glass (material.glass): its tints resolve, both schemes give every level as an opacity,
        the blur, saturation and grain stay in their ranges, and glass grows more opaque from the pane over
        the card to the flyout, which stands over content."""
        glass = self.tokens["material"]["glass"]
        for key in ("tint", "pane-tint", "card-tint", "flyout-tint"):
            for scheme in ("dark", "light"):
                self.assertRegex(self.generator.resolve(self.tokens, scheme, glass[key]), HEX, key)
        self.assertTrue(0 < glass["blur"] <= 200)
        self.assertTrue(1.0 <= glass["saturation"] <= 2.0)
        self.assertTrue(0 < glass["noise"] <= 0.05)
        for scheme in ("dark", "light"):
            levels = glass[scheme]
            self.assertEqual(set(levels), {"tint-opacity", "pane", "card", "flyout", "highlight", "highlight-hover",
                                           "glow", "shadow"}, scheme)
            for key, value in levels.items():
                self.assertTrue(0 < value <= 1, f"glass.{scheme}.{key}")
            self.assertLess(levels["pane"], levels["card"])
            self.assertLess(levels["card"], levels["flyout"])
            self.assertLessEqual(levels["highlight"], levels["highlight-hover"])

    def test_platinum_lilac_is_the_default_look(self):
        """Platinum Lilac (ADR-0105): the palette sheet's eleven colours are in the file under their roles. The
        accent is one fill in both schemes, Pastel Indigo, with Carbon Black on it; lilac as ink ('accent-text':
        a link, an indicator, the focus ring) is lilac.700 on Light and Pastel Indigo on Onyx, and it is what
        has to stand out on the page; the three signature lilacs are too light to be ink on white."""
        resolve = lambda scheme, ref: self.generator.resolve(self.tokens, scheme, ref)  # noqa: E731
        self.assertEqual(self.tokens["palette"], "Platinum Lilac")
        lilac = self.tokens["color"]["lilac"]
        self.assertEqual(lilac, {"50": "#F2EAFF", "100": "#E8DAFE", "200": "#D7BEFF", "300": "#C6A1FF",
                                 "400": "#B088F8", "500": "#9B6FF2", "600": "#7F52DB", "700": "#6540B8",
                                 "800": "#4B2E8C", "900": "#32205E"})
        sheet = {
            "light": {"@background": "#FAF9FC", "@surface": "#FFFFFF", "@border": "#E5E5E7", "@chrome": "#E5E5E7",
                      "@text": "#18181B", "@accent": "#C6A1FF", "@on-accent": "#18181B", "@accent-text": "#6540B8",
                      "@focus": "#6540B8"},
            "dark": {"@background": "#0C0C0E", "@surface": "#171719", "@surface-raised": "#303034",
                     "@border": "#303034", "@text": "#FAFAFA", "@accent": "#C6A1FF", "@on-accent": "#18181B",
                     "@accent-text": "#C6A1FF", "@focus": "#C6A1FF"},
        }
        for scheme, roles in sheet.items():
            for role, colour in roles.items():
                self.assertEqual(resolve(scheme, role), colour, f"{scheme} {role}")
        for scheme in ("dark", "light"):
            self.assertEqual(set(self.tokens["semantic"]["dark"]), set(self.tokens["semantic"][scheme]))
            on = resolve(scheme, "@on-accent")
            for fill in ("@accent", "@accent-hover", "@accent-pressed"):
                self.assertGreaterEqual(contrast(on, resolve(scheme, fill)), 4.5, f"{scheme}: text on {fill}")
            for surface in ("@background", "@surface", "@surface-raised"):
                self.assertGreaterEqual(contrast(resolve(scheme, "@accent-text"), resolve(scheme, surface)), 4.5,
                                        f"{scheme}: lilac as ink on {surface}")
                self.assertGreaterEqual(contrast(resolve(scheme, "@focus"), resolve(scheme, surface)), 3.0,
                                        f"{scheme}: the focus ring on {surface}")
            for text in ("@text", "@text-secondary", "@text-muted"):
                for surface in ("@background", "@surface", "@surface-raised", "@surface-hover"):
                    self.assertGreaterEqual(contrast(resolve(scheme, text), resolve(scheme, surface)), 4.5,
                                            f"{scheme}: {text} on {surface}")
            # Every accent a person can choose has the shades the accent's roles take of lilac.
            shades = {str(self.tokens["semantic"][scheme][role]).partition(".")[2]
                      for role in ("accent", "accent-hover", "accent-pressed", "accent-text", "focus")}
            for hue in ("lilac", "green", "iris", "azure", "sky", "mint", "sun", "coral", "orchid", "slate"):
                self.assertLessEqual(shades, set(self.tokens["color"][hue]), f"{scheme}: {hue}")
        self.assertLess(luminance(resolve("dark", "@background")), 0.01, "Obsidian is near black")
        self.assertEqual(self.tokens["type"]["display-family"], "Inter")

    def test_icon_colours_are_lit_from_the_top_and_keep_symbols_readable(self):
        """The icon pack's colour roles: every family runs from light to deep
        (light >= from >= to >= deep), a symbol drawn on it ('glyph') has
        3:1 against its deeper end, and the light's opacities are fractions."""
        icon = self.tokens["icon"]
        for group in ("hues", "materials"):
            for name, parts in icon[group].items():
                resolve = lambda key: self.generator.resolve(self.tokens, "dark", parts[key])  # noqa: E731
                steps = [luminance(resolve(key)) for key in ("light", "from", "to", "deep")]
                self.assertEqual(steps, sorted(steps, reverse=True), f"{name}: light, from, to, deep")
                self.assertGreaterEqual(contrast(resolve("glyph"), resolve("to")), 3.0, f"{name}: glyph on to")
        for key in ("highlight", "shade", "shadow"):
            self.assertTrue(0 < icon["light"][f"{key}-opacity"] <= 1, key)


class KdeColourSchemes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.generator = load_generator()
        cls.tokens = cls.generator.load_tokens()

    def test_committed_schemes_are_current(self):
        self.assertEqual(self.generator.main(["--check"]), 0)

    def test_text_meets_wcag_aa_on_every_background(self):
        for scheme in ("dark", "light"):
            for group, colours in self.generator.groups(self.tokens, scheme).items():
                if not group.startswith("Colors:"):
                    continue
                for background in ("BackgroundNormal", "BackgroundAlternate"):
                    for role in ("ForegroundNormal", "ForegroundInactive", "ForegroundLink", "ForegroundVisited",
                                 "ForegroundNegative", "ForegroundNeutral", "ForegroundPositive"):
                        if group == "Colors:Selection" and role != "ForegroundNormal":
                            continue  # status colours on a selection are decorative
                        ratio = contrast(colours[role], colours[background])
                        self.assertGreaterEqual(ratio, 4.5, f"{scheme} {group} {role} on {background}: {ratio:.2f}")
                    self.assertGreaterEqual(contrast(colours["DecorationFocus"], colours[background]), 3.0,
                                            f"{scheme} {group} focus on {background}")

    def test_terminal_colours_are_readable(self):
        for scheme in ("dark", "light"):
            colours = self.generator.terminal_colours(self.tokens, scheme)
            background = colours["Background"]
            self.assertGreaterEqual(contrast(colours["Foreground"], background), 7.0, scheme)
            # Colour 0 is "black": a background shade, not text.
            for index in range(1, 8):
                for suffix in ("", "Intense"):
                    name = f"Color{index}{suffix}"
                    self.assertGreaterEqual(contrast(colours[name], background), 4.5, f"{scheme} {name}")

    def test_only_the_colour_schemes_are_generated(self):
        """The terminal palette is a table for Boswas Terminal; no Konsole scheme or profile is written."""
        self.assertEqual(sorted(path.relative_to(UI).as_posix() for path in self.generator.outputs(self.tokens)),
                         ["color-schemes/BoswasPrism.colors", "color-schemes/BoswasPrismLight.colors"])
        self.assertFalse((UI / "konsole").exists())
        for scheme in ("dark", "light"):
            self.assertEqual(set(self.generator.terminal_colours(self.tokens, scheme)),
                             {"Background", "Foreground"} | {f"Color{index}{suffix}" for index in range(8)
                                                             for suffix in ("", "Intense")})

    def test_window_titles_are_readable(self):
        for scheme in ("dark", "light"):
            wm = self.generator.groups(self.tokens, scheme)["WM"]
            self.assertGreaterEqual(contrast(wm["activeForeground"], wm["activeBackground"]), 7.0)
            self.assertGreaterEqual(contrast(wm["inactiveForeground"], wm["inactiveBackground"]), 4.5)

    def test_schemes_have_every_group_kde_reads(self):
        for file_id, name in self.generator.SCHEMES.values():
            text = (UI / "color-schemes" / f"{file_id}.colors").read_text(encoding="utf-8")
            for group in ("Colors:Button", "Colors:Complementary", "Colors:Header", "Colors:Header][Inactive",
                          "Colors:Selection", "Colors:Tooltip", "Colors:View", "Colors:Window", "General", "KDE",
                          "WM", "ColorEffects:Disabled", "ColorEffects:Inactive"):
                self.assertIn(f"[{group}]", text, f"{file_id}: {group}")
            self.assertIn(f"ColorScheme={file_id}\n", text)
            self.assertIn(f"Name={name}\n", text)
            self.assertNotIn("\r", text)
            self.assertNotRegex(text, r"(?i)23,198,192|46,211,205", "no retired teal")


if __name__ == "__main__":
    unittest.main()
