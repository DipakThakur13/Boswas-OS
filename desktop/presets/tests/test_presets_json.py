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
# Lilac, the default, is drawn from the arches of the mark: no orbit, no dot, no small mark.
LILAC_KEYS = {"base", "glow", "glow_opacity", "ambient", "ambient_opacity", "hills", "arcs", "arc_opacity",
              "rim", "soft", "hairline", "grain"}
PRESET_KEYS = {"id", "label", "name", "description", "variant", "preview", "palette", "wallpaper"}


class PresetsJsonTest(unittest.TestCase):
    def setUp(self):
        self.data = support.load_presets()
        self.presets = self.data["presets"]

    def test_the_eleven_presets_in_order(self):
        self.assertEqual([p["id"] for p in self.presets], support.PRESET_IDS)

    def test_lilac_is_the_default(self):
        """Platinum Lilac (ADR-0105): the default preset is the brand's own, first in the list."""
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
        self.assertEqual(wallpaper["dark"]["base"][0], brand["obsidian"])
        self.assertEqual(wallpaper["light"]["base"][0], brand["frost-white"])
        # The light on the hills has the mark's colours: on dark Platinum Lilac behind Pastel Indigo, on
        # light Pastel Indigo behind deep lilac.
        self.assertEqual(wallpaper["dark"]["arcs"], [brand["platinum-lilac"], brand["pastel-indigo"]])
        self.assertEqual(wallpaper["light"]["arcs"], [brand["pastel-indigo"], brand["deep-lilac"]])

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
                x, y = wp["focus"]
                self.assertTrue(0 < x < 3840 and 0 < y < 2160)
                if p["id"] == "lilac":
                    continue                    # its own parameters: test_lilac_wallpaper_parameters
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
        self.assertEqual(set(wp), {"motif", "focus", "span", "dark", "light"})
        x, y = wp["focus"]
        # The crown of the front hill: in the lower right, so that the upper half and the left stay empty.
        self.assertTrue(x > 3840 / 2 and y > 2160 / 2, wp["focus"])
        self.assertTrue(1600 <= wp["span"] <= 3200)
        for variant in ("dark", "light"):
            v = wp[variant]
            self.assertEqual(set(v), LILAC_KEYS)
            self.assertEqual((len(v["base"]), len(v["hills"]), len(v["arcs"]), len(v["arc_opacity"])), (3, 2, 2, 2))
            for value in [*v["base"], v["glow"], v["ambient"], *v["hills"], *v["arcs"]]:
                self.assertRegex(value, support.HEX)
            # Faint: a light, never a picture of the logo.
            for key in ("glow_opacity", "ambient_opacity"):
                self.assertTrue(0.0 <= v[key] <= 0.5, f"{variant}.{key}")
            self.assertTrue(all(0.0 < value <= 0.45 for value in v["arc_opacity"]), v["arc_opacity"])
            self.assertTrue(0.3 <= v["rim"] <= 1.0 and 20 <= v["soft"] <= 120 and v["hairline"] >= 0)
            # The grain hides the 8-bit steps of the slow gradients and is itself not to be seen: a
            # spread of 0.06 is about a level and a half of 255 either way.
            self.assertTrue(0.0 <= v["grain"] <= 0.06, v["grain"])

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
