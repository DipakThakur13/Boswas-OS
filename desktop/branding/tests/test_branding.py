"""Tests of the Boswas OS brand assets and their generators (desktop/branding).

  * tools/build_mark.py: the committed files are current, the output is
    deterministic, the marks keep their format contract (the icon generator
    and the boot screen read them), the parts and colours of the usage guide
    (the gear never green, the cursor through the arc's opening, the
    simplified mark without the arc), the margins, and no colour from outside
    the token palette and the brand colours;
  * tools/build_wordmarks.py: Orbitron outlines, "OS" in signal grey, cropped
    to the ink (the freshness check runs when fontTools is there);
  * the composed artwork: every reference resolves, inlining makes it
    self-contained, every colour is a token colour, and the boot menu keeps
    the panel that the GRUB theme draws its menu in.

Run: python3 -B -m unittest discover -s tests   (from desktop/branding)
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import math
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

BRANDING = Path(__file__).resolve().parents[1]
REPO = BRANDING.parents[1]
SVG = "{http://www.w3.org/2000/svg}"
HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")
MARKS = ("boswas-os-mark.svg", "boswas-os-mark-light.svg", "boswas-os-mark-mono.svg", "boswas-os-mark-flat.svg",
         "boswas-os-mark-flat-light.svg")
FAVICON = REPO / "control-plane" / "dashboard" / "favicon.svg"
APP_ICON = BRANDING / "boswas-app-icon.svg"
COMPOSED = (BRANDING / "boswas-mark.svg", BRANDING / "boswas-about-logo.svg", BRANDING / "login-logo.svg",
            BRANDING / "boot-splash.svg", REPO / "installer" / "branding" / "installer-banner.svg")
THEME = REPO / "config" / "live-build" / "config" / "bootloaders" / "grub-pc" / "live-theme" / "theme.txt"
INLINE = REPO / "build" / "scripts" / "inline-svg.py"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, BRANDING / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_mark = load("build_mark")


def path_points(d: str) -> list[tuple[float, float]]:
    """Points along path data of absolute M, L, C, Z (cubic segments sampled)."""
    points: list[tuple[float, float]] = []
    tokens = re.findall(r"[MLCZ]|-?[0-9]*\.?[0-9]+", d)
    i, current = 0, (0.0, 0.0)
    while i < len(tokens):
        command = tokens[i]
        i += 1
        if command in "ML":
            current = (float(tokens[i]), float(tokens[i + 1]))
            points.append(current)
            i += 2
        elif command == "C":
            c1, c2, end = ((float(tokens[i + k]), float(tokens[i + k + 1])) for k in (0, 2, 4))
            for step in range(1, 21):
                t = step / 20
                points.append(tuple((1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2
                                    + t ** 3 * p3 for p0, p1, p2, p3 in zip(current, c1, c2, end)))
            current = end
            i += 6
    return points


class MarkGenerator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tokens = build_mark.load_tokens()
        cls.palette = build_mark.palette(cls.tokens)
        cls.brand = {name: build_mark.brand(cls.tokens, name)
                     for name in ("boot-black", "white", "terminal-green", "deep-green", "signal-grey")}

    def test_committed_files_are_current(self):
        self.assertEqual(build_mark.main(["--check"]), 0, "re-run desktop/branding/tools/build_mark.py")

    def test_output_is_deterministic(self):
        self.assertEqual(build_mark.outputs(self.tokens), build_mark.outputs(build_mark.load_tokens()))
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            for target in (one, two):
                subprocess.run([sys.executable, "-B", str(BRANDING / "tools" / "build_mark.py"), "--output", target],
                               check=True, capture_output=True)
            for relative in build_mark.outputs(self.tokens):
                first, second = (Path(t) / relative for t in (one, two))
                self.assertEqual(first.read_bytes(), second.read_bytes(), relative)
                self.assertEqual(first.read_bytes(), (REPO / relative).read_bytes(), relative)
                self.assertNotIn(b"\r", first.read_bytes(), relative)

    def test_check_reports_a_stale_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                build_mark.main(["--output", tmp])
            self.assertEqual(build_mark.main(["--output", tmp, "--check"]), 0)
            (Path(tmp) / "desktop/branding/boswas-os-mark-flat.svg").write_text("<svg/>", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(build_mark.main(["--output", tmp, "--check"]), 1)
            self.assertIn("boswas-os-mark-flat.svg", err.getvalue())

    def test_the_marks_keep_their_format_contract(self):
        """What desktop/icons/tools/build_prism.py and the boot screen's build rely on (README.md)."""
        for name in MARKS:
            with self.subTest(file=name):
                text = (BRANDING / name).read_text(encoding="utf-8")
                root = ET.fromstring(text)
                self.assertEqual((root.tag, root.get("viewBox"), root.get("width"), root.get("height")),
                                 (SVG + "svg", "0 0 256 256", "256", "256"))
                paths = list(root)
                self.assertTrue(paths and all(c.tag == SVG + "path" for c in paths), "paths only")
                for path in paths:
                    self.assertLessEqual(set(path.attrib), {"d", "fill", "fill-rule"})
                    self.assertRegex(path.get("d"), r"^M[-0-9. MLCZ]+Z$", "absolute M, L, C, Z only")
                    self.assertRegex(path.get("fill"), r"^#[0-9A-F]{6}$")
                for forbidden in ("transform", "style=", "stroke", "<image", "<text", "href", "class=", "url("):
                    self.assertNotIn(forbidden, text)

    def test_the_parts_and_their_colours(self):
        """Gear, arc, prompt, cursor; white with a terminal-green cursor on dark, boot black with a deep-green
        cursor on light; the simplified mark drops the arc."""
        white, black = self.brand["white"], self.brand["boot-black"]
        green, deep = self.brand["terminal-green"], self.brand["deep-green"]
        expected = {
            "boswas-os-mark.svg": [white, white, white, green],
            "boswas-os-mark-light.svg": [black, black, black, deep],
            "boswas-os-mark-mono.svg": ["#FFFFFF"] * 4,
            "boswas-os-mark-flat.svg": [white, white, green],
            "boswas-os-mark-flat-light.svg": [black, black, deep],
        }
        full = [p.get("d") for p in ET.parse(BRANDING / "boswas-os-mark.svg").getroot()]
        for name, fills in expected.items():
            with self.subTest(file=name):
                root = ET.parse(BRANDING / name).getroot()
                self.assertEqual([p.get("fill") for p in root], fills)
                self.assertEqual(root[0].get("fill-rule"), "evenodd", "the gear is a ring")
                if "flat" not in name:
                    self.assertEqual([p.get("d") for p in root], full, "the same shapes in every colour")

    def test_the_gear_is_never_green(self):
        greens = {self.brand["terminal-green"], self.brand["deep-green"]}
        for name in MARKS:
            gear = ET.parse(BRANDING / name).getroot()[0]
            self.assertNotIn(gear.get("fill"), greens, name)

    def test_the_mark_fills_the_view_box_with_a_balanced_margin(self):
        root = ET.parse(BRANDING / "boswas-os-mark.svg").getroot()
        points = [p for path in root.iter(SVG + "path") for p in path_points(path.get("d"))]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        top, bottom, left, right = min(ys), max(ys), min(xs), max(xs)
        for margin in (top, 256 - bottom, left, 256 - right):
            self.assertTrue(8 <= margin <= 12, f"margin {margin:.2f}")
        self.assertAlmostEqual(left, 256 - right, delta=0.5, msg="centred across")
        self.assertAlmostEqual(top, 256 - bottom, delta=0.5, msg="centred down")

    def test_the_parts_keep_clear_of_each_other(self):
        g = build_mark.GEOMETRY
        cx, cy = g["centre"]
        arc_r, arc_open = g["arc"]
        stroke = g["stroke"]
        full = g["full"]
        gear_inner = g["body"] - full["gear"] / 2
        self.assertGreaterEqual(gear_inner - (arc_r + stroke / 2), 16, "the arc clear of the gear")
        reach = max(math.hypot(x - cx, y - cy) for x, y in full["prompt"]) + stroke / 2
        self.assertGreaterEqual(arc_r - stroke / 2 - reach, 4, "the prompt inside the arc")
        x0, x1, y = full["cursor"]
        # The cursor runs out through the arc's opening, clear of the arc's round ends.
        self.assertLess(math.degrees(math.asin((y - cy) / arc_r)), arc_open)
        end = (cx + arc_r * math.cos(math.radians(arc_open)), cy + arc_r * math.sin(math.radians(arc_open)))
        self.assertGreaterEqual(abs(end[1] - y) - stroke, 6, "clear of the arc's lower end")
        self.assertGreater(x1 + stroke / 2, cx + arc_r - stroke / 2, "it reaches into the opening")
        self.assertGreaterEqual(x0 - stroke / 2 - (full["prompt"][1][0] + stroke / 2), 4, "clear of the prompt")
        # At 16 pixels (simplified mark) the gear's stroke is still a pixel wide.
        self.assertGreaterEqual(g["simple"]["gear"] * 16 / 256, 1)
        self.assertFalse(g["simple"]["arc"])

    def test_no_colour_outside_the_token_palette(self):
        files = [BRANDING / name for name in MARKS] + [FAVICON, APP_ICON, *COMPOSED, THEME]
        for path in files:
            with self.subTest(file=str(path.relative_to(REPO))):
                colours = {c.upper() for c in HEX.findall(path.read_text(encoding="utf-8"))}
                self.assertLessEqual(colours, self.palette, f"not in desktop/ui/tokens.json: {colours - self.palette}")

    def test_the_favicon_has_no_references(self):
        text = FAVICON.read_text(encoding="utf-8")
        root = ET.fromstring(text)
        self.assertEqual(root.get("viewBox"), "0 0 64 64")
        for forbidden in ("href", "url(", "<image", "<script", "foreignObject", "<text", "<style"):
            self.assertNotIn(forbidden, text)
        self.assertNotRegex(text, r"\son[a-z]+\s*=")
        nested = root.find(SVG + "svg")
        self.assertEqual(nested.get("viewBox"), "0 0 256 256")
        mark = ET.parse(BRANDING / "boswas-os-mark-flat.svg").getroot()
        self.assertEqual([(p.get("d"), p.get("fill")) for p in nested],
                         [(p.get("d"), p.get("fill")) for p in mark])

    def test_the_app_icon_is_the_mark_on_a_boot_black_tile(self):
        root = ET.parse(APP_ICON).getroot()
        tile = root.find(SVG + "rect")
        self.assertEqual(tile.get("fill"), self.brand["boot-black"])
        nested = root.find(SVG + "svg")
        mark = ET.parse(BRANDING / "boswas-os-mark.svg").getroot()
        self.assertEqual([p.get("d") for p in nested], [p.get("d") for p in mark])


class Wordmarks(unittest.TestCase):
    FILES = {"wordmark-boswas-os.svg": ("BOSWAS OS", ["#FFFFFF", "#A8A8A8"]),
             "wordmark-boswas-os-cursor.svg": ("BOSWAS OS_", ["#FFFFFF", "#A8A8A8", "#4ADE80"]),
             "wordmark-boswas.svg": ("BOSWAS", ["#FFFFFF"]), "wordmark-os.svg": ("OS", ["#FFFFFF"])}

    def test_outlined_orbitron_on_transparent(self):
        for name, (text, fills) in self.FILES.items():
            with self.subTest(file=name):
                root = ET.parse(BRANDING / name).getroot()
                title = root.find(SVG + "title").text
                self.assertEqual(title.split(" (")[0], text)
                self.assertIn("Orbitron SemiBold and Regular", title)
                self.assertIn("tracking +8%", title)
                self.assertEqual([p.get("fill") for p in root.iter(SVG + "path")], fills)
                self.assertIsNone(root.find(SVG + "text"))
                x, y, w, h = (float(v) for v in root.get("viewBox").split())
                # Cropped to the ink: Orbitron's capitals are 0.72 em high, at 1000 units to the em.
                self.assertTrue(700 <= h <= 740, h)
                self.assertAlmostEqual(float(root.get("width")), w, delta=1)
                self.assertAlmostEqual(float(root.get("height")), h, delta=1)

    def test_one_space_and_the_same_letters_across_files(self):
        widths = {name: float(ET.parse(BRANDING / name).getroot().get("viewBox").split()[2]) for name in self.FILES}
        self.assertLess(widths["wordmark-boswas.svg"] + widths["wordmark-os.svg"], widths["wordmark-boswas-os.svg"])
        self.assertLess(widths["wordmark-boswas-os.svg"], widths["wordmark-boswas-os-cursor.svg"])

    def test_committed_wordmarks_are_current(self):
        try:
            import fontTools  # noqa: F401
        except ImportError:
            self.skipTest("python3-fonttools is not installed")
        module = load("build_wordmarks")
        self.assertEqual(module.main(["--check"]), 0, "re-run desktop/branding/tools/build_wordmarks.py")


class ComposedArtwork(unittest.TestCase):
    def test_references_resolve_and_inlining_makes_each_file_self_contained(self):
        for path in COMPOSED:
            with self.subTest(file=str(path.relative_to(REPO))):
                root = ET.parse(path).getroot()
                images = list(root.iter(SVG + "image"))
                self.assertTrue(images, "uses the mark")
                for image in images:
                    target = (path.parent / image.get("href")).resolve()
                    self.assertTrue(target.is_file(), image.get("href"))
                    self.assertTrue(target.name in MARKS or target.name.startswith("wordmark-"), target.name)
                    if target.name in ("wordmark-boswas.svg", "wordmark-os.svg", "boswas-os-mark-mono.svg"):
                        self.assertRegex(image.get("data-fill", ""), r"^#[0-9A-F]{6}$", "one-colour art is coloured")
                with tempfile.TemporaryDirectory() as tmp:
                    out = Path(tmp) / "out.svg"
                    subprocess.run([sys.executable, "-B", str(INLINE), str(path), str(out)], check=True)
                    text = out.read_text(encoding="utf-8")
                    inlined = ET.fromstring(text)
                    self.assertIsNone(inlined.find(f".//{SVG}image"))
                    ids = [e.get("id") for e in inlined.iter() if e.get("id")]
                    self.assertEqual(len(ids), len(set(ids)), "duplicate ids after inlining")
                    for ref in re.findall(r"url\(#([^)]+)\)", text):
                        self.assertIn(ref, ids)

    def test_artwork_that_shows_the_mark_whole_keeps_it_square(self):
        for path in COMPOSED:
            for image in ET.parse(path).getroot().iter(SVG + "image"):
                if Path(image.get("href")).name in MARKS:
                    self.assertAlmostEqual(float(image.get("width")), float(image.get("height")), places=2)

    def test_boot_menu_keeps_the_panel_the_grub_theme_draws_its_menu_in(self):
        root = ET.parse(BRANDING / "boot-splash.svg").getroot()
        # 16:9 at 1920x1080: GRUB runs at the display's own mode and fits the picture to the screen, so a
        # wide display shows it unstretched (ADR-0086; at 800x600 it was stretched sideways).
        self.assertEqual((root.get("width"), root.get("height")), ("1920", "1080"))
        vx, vy, vw, vh = (float(n) for n in root.get("viewBox").split())
        self.assertAlmostEqual(vw / vh, 16 / 9, places=3)
        backgrounds = [r for r in root.iter(SVG + "rect") if r.get("height") == "600"]
        self.assertTrue(backgrounds)
        for rect in backgrounds:              # the background reaches both edges of the wider picture
            self.assertAlmostEqual(float(rect.get("x")), vx, places=2)
            self.assertAlmostEqual(float(rect.get("width")), vw, places=2)
        panels = [r for r in root.iter(SVG + "rect") if r.get("y") == "282"]
        self.assertTrue(panels)
        x, y, w, h = (float(panels[0].get(k)) for k in ("x", "y", "width", "height"))
        theme = THEME.read_text(encoding="utf-8")
        self.assertIn("y 282-532", theme)
        menu = {k: float(v) for k, v in re.findall(r"^\s*(left|top|width|height) = ([0-9.]+)%", theme, re.M)[:4]}
        self.assertGreaterEqual(vx + menu["left"] / 100 * vw, x)
        self.assertGreaterEqual(vy + menu["top"] / 100 * vh, y)
        self.assertLessEqual(vx + (menu["left"] + menu["width"]) / 100 * vw, x + w)
        self.assertLessEqual(vy + (menu["top"] + menu["height"]) / 100 * vh, y + h)
        self.assertIn("@BOSWAS_VERSION@", (BRANDING / "boot-splash.svg").read_text(encoding="utf-8"))

    def test_boot_menu_fonts_are_made_and_loaded_under_the_names_the_theme_uses(self):
        # The menu in Orbitron SemiBold, as on the lock screen's clock (ADR-0086): render-branding.sh makes
        # each size with grub-mkfont under the family "Orbitron SemiBold" (GRUB then calls it
        # "Orbitron SemiBold Regular <size>"), and config.cfg loads it; anything else is Unifont.
        theme = THEME.read_text(encoding="utf-8")
        render = (REPO / "build" / "scripts" / "render-branding.sh").read_text(encoding="utf-8")
        config = (THEME.parent.parent / "config.cfg").read_text(encoding="utf-8")
        self.assertIn('-n "Orbitron SemiBold"', render)
        self.assertTrue((REPO / "desktop" / "fonts" / "orbitron" / "static" / "Orbitron-SemiBold.ttf").is_file())
        made = {int(n) for n in re.search(r"for size in ([0-9 ]+); do", render).group(1).split()}
        used = set()
        for name in re.findall(r'font = "([^"]+)"', theme) + re.findall(r'^[a-z-]+-font: "([^"]+)"', theme, re.M):
            if name.startswith("Orbitron"):
                size = int(re.fullmatch(r"Orbitron SemiBold Regular (\d+)", name).group(1))
                used.add(size)
                self.assertIn(f"loadfont $prefix/live-theme/orbitron-semibold-{size}.pf2", config)
            else:
                self.assertEqual(name, "Unifont Regular 16")
        self.assertTrue(used)
        self.assertLessEqual(used, made)

    def test_the_traced_mark_is_retired_but_its_original_is_kept(self):
        self.assertFalse((BRANDING / "tools" / "trace_mark.py").exists())
        self.assertTrue((BRANDING / "source" / "boswas-os-logo.png").is_file())
        for path in [BRANDING / name for name in MARKS] + [FAVICON]:
            self.assertNotIn("trace_mark", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
