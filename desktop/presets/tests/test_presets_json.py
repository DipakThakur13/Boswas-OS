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
PRESET_KEYS = {"id", "label", "name", "description", "variant", "preview", "palette", "wallpaper"}


class PresetsJsonTest(unittest.TestCase):
    def setUp(self):
        self.data = support.load_presets()
        self.presets = self.data["presets"]

    def test_the_eleven_presets_in_order(self):
        self.assertEqual([p["id"] for p in self.presets], support.PRESET_IDS)

    def test_prompt_is_the_default(self):
        """NEW ERA: the default preset is the brand's own, first in the list."""
        self.assertEqual(self.data["default"], "prompt")
        self.assertEqual(self.presets[0]["id"], "prompt")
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
        """Boot black, white text, signal grey, and the terminal green of the mark's cursor as the accent."""
        prompt = self.presets[0]
        c = prompt["palette"]
        self.assertEqual((c["accent"], c["selection"], c["text"], c["muted"]), ("#4ADE80", "#4ADE80", "#FFFFFF", "#A8A8A8"))
        self.assertEqual((c["view"], c["header"]), ("#0A0A0A", "#0A0A0A"))
        self.assertEqual(prompt["wallpaper"]["dark"]["accent_hi"], "#4ADE80")
        self.assertEqual(prompt["wallpaper"]["light"]["accent"], "#15803D", "deep green on light")

    def test_flagship_uses_the_logo_gold(self):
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
