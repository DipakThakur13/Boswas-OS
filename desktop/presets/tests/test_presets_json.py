"""presets.json: schema, the eleven preset ids, and brand rules."""

import unittest

import support

PALETTE_KEYS = {
    "window", "window_alt", "view", "view_alt", "button", "button_alt",
    "header", "header_alt", "header_inactive", "tooltip",
    "complementary", "complementary_alt", "complementary_text", "complementary_muted",
    "selection", "selection_alt", "selection_text",
    "accent", "accent_hover", "accent_text", "text", "muted",
    "link", "visited", "positive", "neutral", "negative",
}
VARIANT_KEYS = {"base", "glow", "glow_opacity", "ambient", "ambient_opacity", "ring", "ring_opacity",
                "accent", "accent_hi", "mark", "mark_opacity", "motif_colors"}
# Lilac, the default, is the mark's two arches as light: its own parameters (tools/lilac_wallpaper.py).
LILAC_KEYS = {"ground", "glow", "glow_opacity", "back", "front"}
LILAC_ARCH_KEYS = {"band", "band_opacity", "line", "line_opacity", "halo_opacity"}
LILAC_SHAPE_KEYS = {"depth", "line", "halo", "veil", "rise", "fall", "glow_at", "glow_size", "lock_shift",
                    "lock_calm"}
PRESET_KEYS = {"id", "label", "name", "description", "variant", "preview", "palette", "wallpaper"}


class PresetsJsonTest(unittest.TestCase):
    def setUp(self):
        self.data = support.load_presets()
        self.presets = self.data["presets"]

    def test_the_eleven_presets_in_order(self):
        self.assertEqual([p["id"] for p in self.presets], support.PRESET_IDS)

    def test_lilac_is_the_default(self):
        """Platinum Lilac (ADR-0106): the default preset is the brand's own, first in the list."""
        self.assertEqual(self.data["default"], "lilac")
        self.assertEqual(self.presets[0]["id"], "lilac")
        self.assertEqual(self.data["schema"], 2)
        self.assertEqual(set(self.data), {"schema", "default", "presets"})

    def test_keys_and_names(self):
        for p in self.presets:
            with self.subTest(preset=p["id"]):
                self.assertEqual(set(p), PRESET_KEYS)
                self.assertEqual(p["label"].lower(), p["id"])
                self.assertEqual(p["label"], p["label"].capitalize())
                self.assertEqual(p["name"], "Boswas " + p["label"])
                self.assertTrue(10 < len(p["description"]) <= 200, p["description"])

    def test_variants(self):
        light = {p["id"] for p in self.presets if p["variant"] == "light"}
        self.assertEqual(light, {"pearl", "classic"})
        for p in self.presets:
            with self.subTest(preset=p["id"]):
                self.assertIn(p["variant"], ("dark", "light"))

    def test_preview_sketch(self):
        """How the preview picture draws the panel; nothing of the desktop follows it."""
        for p in self.presets:
            with self.subTest(preset=p["id"]):
                self.assertEqual(p["preview"], {"panel": "full-width" if p["id"] == "classic" else "floating"})

    def test_nothing_for_plasma_or_konsole(self):
        """No Plasma style, panel applet, icon theme of a Global Theme or Konsole palette is described."""
        text = support.PRESETS_FILE.read_text(encoding="utf-8").lower()
        for word in ("plasma", "org.kde", "konsole", "task_manager", "icon_theme", "terminal"):
            self.assertNotIn(word, text)

    def test_palette_tokens(self):
        for p in self.presets:
            with self.subTest(preset=p["id"]):
                self.assertEqual(set(p["palette"]), PALETTE_KEYS)
                for key, value in p["palette"].items():
                    self.assertRegex(value, support.HEX, f"{p['id']}.{key}")

    def test_accents_are_distinct(self):
        accents = [p["palette"]["accent"] for p in self.presets]
        self.assertEqual(len(set(accents)), len(accents))

    def test_the_default_is_the_brand(self):
        """Onyx: Obsidian views, Graphite windows, Pearl White text; Pastel Indigo as the accent and the
        selection, with Carbon Black on it; lilac as ink is Pastel Indigo on dark. Every colour of the
        scheme that is not a status colour is one of the token palette's."""
        tokens = support.load_tokens()
        brand = {name: value.upper() for name, value in tokens["brand"].items() if name != "comment"}
        lilac = self.presets[0]
        c = lilac["palette"]
        self.assertEqual((c["accent"], c["selection"], c["selection_text"]),
                         (brand["pastel-indigo"], brand["pastel-indigo"], brand["carbon-black"]))
        self.assertEqual((c["view"], c["header"], c["window"]), (brand["obsidian"], brand["obsidian"], brand["graphite"]))
        self.assertEqual((c["text"], c["muted"]), (brand["pearl-white"], brand["os-grey"]))
        self.assertEqual((c["accent_text"], c["link"]), (brand["pastel-indigo"], brand["pastel-indigo"]))
        wallpaper = lilac["wallpaper"]
        self.assertEqual(wallpaper["dark"]["ground"], brand["obsidian"])
        self.assertEqual(wallpaper["light"]["ground"], brand["frost-white"])
        # The crest lines have the mark's colours: on dark Platinum Lilac behind Pastel Indigo, on light
        # Pastel Indigo behind deep lilac. Every colour of the picture is one of the token palette's.
        self.assertEqual((wallpaper["dark"]["back"]["line"], wallpaper["dark"]["front"]["line"]),
                         (brand["platinum-lilac"], brand["pastel-indigo"]))
        self.assertEqual((wallpaper["light"]["back"]["line"], wallpaper["light"]["front"]["line"]),
                         (brand["pastel-indigo"], brand["deep-lilac"]))
        palette = set()

        def walk(node):
            for value in node.values() if isinstance(node, dict) else ():
                if isinstance(value, dict):
                    walk(value)
                elif isinstance(value, str) and value.startswith("#"):
                    palette.add(value.upper())
        walk(tokens["color"])
        walk(tokens["brand"])
        for variant in ("dark", "light"):
            v = wallpaper[variant]
            for colour in (v["ground"], v["glow"], v["back"]["band"], v["back"]["line"], v["front"]["band"],
                           v["front"]["line"]):
                self.assertIn(colour, palette, f"{variant}: {colour} is not a colour of desktop/ui/tokens.json")

    def test_nothing_of_the_brand_before_this_one_is_left(self):
        """No terminal green as an accent, no boot black, no preset named after the command prompt."""
        text = support.PRESETS_FILE.read_text(encoding="utf-8")
        for word in ("prompt", "Prompt", "NEW ERA", "#0A0A0A", "#15803D", "the logo's gold", "gear"):
            self.assertNotIn(word, text)
        for p in self.presets:
            self.assertNotEqual(p["palette"]["accent"], "#4ADE80", p["id"])
            for variant in ("dark", "light"):
                self.assertNotEqual(p["wallpaper"][variant].get("mark"), "colour",
                                    f"{p['id']}: an earlier look shows the mark in one tone of its own")

    def test_horizon_keeps_its_navy_and_gold(self):
        horizon = next(p for p in self.presets if p["id"] == "horizon")["palette"]
        self.assertEqual(horizon["accent"], "#D9B26E")      # Gold 500
        self.assertEqual(horizon["selection"], "#D9B26E")
        self.assertEqual(horizon["window"], "#111A2B")      # Navy 800

    def test_wallpaper_parameters(self):
        for p in self.presets:
            with self.subTest(preset=p["id"]):
                wp = p["wallpaper"]
                self.assertEqual(wp["motif"], p["id"])
                if p["id"] == "lilac":
                    continue                    # its own parameters: test_lilac_wallpaper_parameters
                x, y = wp["focus"]
                self.assertTrue(0 < x < 3840 and 0 < y < 2160)
                self.assertEqual(set(wp), {"motif", "focus", "mark_height", "dark", "light"})
                self.assertTrue(200 <= wp["mark_height"] <= 600, "the mark stays subtle")
                for variant in ("dark", "light"):
                    v = wp[variant]
                    self.assertEqual(set(v), VARIANT_KEYS)
                    self.assertEqual(len(v["base"]), 3)
                    for key in ("glow_opacity", "ambient_opacity", "ring_opacity", "mark_opacity"):
                        self.assertTrue(0.0 <= v[key] <= 0.5, f"{variant}.{key}")
                    self.assertTrue(v["mark"] == "colour" or support.HEX.match(v["mark"]))
                    for value in [*v["base"], v["glow"], v["ambient"], v["ring"], v["accent"],
                                  v["accent_hi"], *v["motif_colors"]]:
                        self.assertRegex(value, support.HEX)

    def test_lilac_wallpaper_parameters(self):
        wp = self.presets[0]["wallpaper"]
        self.assertEqual(set(wp), {"motif", "focus", "span", "shape", "dark", "light"})
        self.assertEqual(set(wp["shape"]), LILAC_SHAPE_KEYS)
        # The arches are larger than the picture: an arch is wider than the canvas, and the crown of the
        # front one is in the upper right, at the edge or beyond it.
        self.assertGreater(wp["span"], 3840)
        x, y = wp["focus"]
        self.assertTrue(x > 3840 * 0.75 and 0 < y < 2160 / 2, wp["focus"])
        shape = wp["shape"]
        self.assertTrue(400 <= shape["depth"] <= 1600, "the light fades inwards over a long way")
        self.assertTrue(1.0 <= shape["line"] <= 3.0, "the crest line is thin")
        self.assertTrue(0 < shape["halo"] <= 120 and 0 < shape["lock_calm"] <= 1)
        self.assertTrue(0 < shape["rise"] <= 1 and 0 < shape["fall"] <= 1)
        for variant in ("dark", "light"):
            v = wp[variant]
            self.assertEqual(set(v), LILAC_KEYS)
            self.assertTrue(0.0 < v["glow_opacity"] <= 0.8)
            for value in (v["ground"], v["glow"]):
                self.assertRegex(value, support.HEX)
            for name in ("back", "front"):
                part = v[name]
                self.assertEqual(set(part), LILAC_ARCH_KEYS)
                self.assertRegex(part["band"], support.HEX)
                self.assertRegex(part["line"], support.HEX)
                self.assertTrue(0.0 < part["halo_opacity"] <= part["band_opacity"] <= part["line_opacity"] <= 1.0,
                                "a line of light, the light under it, and a trace over it")
                self.assertLess(part["halo_opacity"], part["line_opacity"])
            # The back arch is the fainter one.
            self.assertLess(v["back"]["line_opacity"], v["front"]["line_opacity"])
        # Restrained on dark: the light under an arch is a veil.
        self.assertLessEqual(max(wp["dark"][name]["band_opacity"] for name in ("back", "front")), 0.2)

    def test_no_teal_hue_in_ui_palettes(self):
        """Teal was retired as the accent: no UI colour may come close to it."""
        for p in self.presets:
            for key, value in p["palette"].items():
                hue, saturation = support.hue_saturation(value)
                with self.subTest(preset=p["id"], key=key):
                    self.assertFalse(160 <= hue <= 190 and saturation > 0.35, value)


class ReadmeTest(unittest.TestCase):
    def test_token_table_matches_presets_json(self):
        readme = (support.PRESETS_DIR / "README.md").read_text(encoding="utf-8")
        for p in support.presets():
            c = p["palette"]
            row = (f"| **{p['label']}** (`{p['id']}`) | {p['variant']} | `{c['window']}` | `{c['view']}` | "
                   f"`{c['header']}` | `{c['selection']}` / `{c['selection_text']}` | `{c['accent']}` | "
                   f"`{c['text']}` / `{c['muted']}` | `{c['neutral']}` |")
            with self.subTest(preset=p["id"]):
                self.assertIn(row, readme.splitlines())


class NoTealTest(unittest.TestCase):
    def test_no_teal_anywhere_in_the_presets(self):
        for path in sorted(support.PRESETS_DIR.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".png":
                continue
            if path.name == "support.py":
                continue  # defines the forbidden values
            text = path.read_text(encoding="utf-8").upper().replace(" ", "")
            for value in support.TEAL:
                with self.subTest(path=str(path.relative_to(support.PRESETS_DIR)), value=value):
                    self.assertNotIn(value, text)


if __name__ == "__main__":
    unittest.main()
