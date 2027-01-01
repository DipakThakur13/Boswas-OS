"""Tests of the Boswas OS brand assets and their generators (desktop/branding).

  * tools/build_mark.py: the committed files are current, the output is
    deterministic, the marks keep their format contract (the icon generator
    and the boot screen read them), the two arches and their colours (the
    front arch the deeper one), each arch a crescent, the ink centred and
    clear of the edges, the back arch tucked under the front one in the
    colour mark and standing clear of it by the gap in the one-colour and
    the simplified mark, and no colour from outside the token palette and
    the brand colours;
  * tools/build_wordmarks.py: Inter outlines, "OS" in the grey, cropped to
    the ink (the freshness check runs when fontTools and Inter are there);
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
            BRANDING / "login-logo-light.svg", BRANDING / "boot-splash.svg",
            REPO / "installer" / "branding" / "installer-banner.svg")
THEME = REPO / "config" / "live-build" / "config" / "bootloaders" / "grub-pc" / "live-theme" / "theme.txt"
INLINE = REPO / "build" / "scripts" / "inline-svg.py"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, BRANDING / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_mark = load("build_mark")
Point = tuple[float, float]


def path_segments(d: str) -> list[tuple[str, list[Point]]]:
    """The segments of path data of absolute M, L, C, Z: (command, its points, the start point first)."""
    segments = []
    tokens = re.findall(r"[MLCZ]|-?[0-9]*\.?[0-9]+", d)
    i, current = 0, (0.0, 0.0)
    while i < len(tokens):
        command = tokens[i]
        i += 1
        if command == "M":
            current = (float(tokens[i]), float(tokens[i + 1]))
            i += 2
        elif command == "L":
            end = (float(tokens[i]), float(tokens[i + 1]))
            segments.append(("L", [current, end]))
            current = end
            i += 2
        elif command == "C":
            c1, c2, end = ((float(tokens[i + k]), float(tokens[i + k + 1])) for k in (0, 2, 4))
            segments.append(("C", [current, c1, c2, end]))
            current = end
            i += 6
    return segments


def sample(segment: tuple[str, list[Point]], steps: int = 64) -> list[Point]:
    command, points = segment
    if command == "L":
        return [tuple(a + (b - a) * k / steps for a, b in zip(*points)) for k in range(steps + 1)]
    out = []
    for k in range(steps + 1):
        t = k / steps
        out.append(tuple((1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3
                         for p0, p1, p2, p3 in zip(*points)))
    return out


def path_points(d: str) -> list[Point]:
    """Points along the outline that path data of absolute M, L, C, Z draws."""
    return [p for segment in path_segments(d) for p in sample(segment)]


def inside(polygon: list[Point], p: Point) -> bool:
    x, y = p
    found = False
    for (x0, y0), (x1, y1) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            found = not found
    return found


def distance(polygon: list[Point], p: Point) -> float:
    """From p to the outline of the polygon."""
    best = math.inf
    for (x0, y0), (x1, y1) in zip(polygon, polygon[1:] + polygon[:1]):
        dx, dy = x1 - x0, y1 - y0
        length = dx * dx + dy * dy
        s = 0.0 if length == 0 else min(1.0, max(0.0, ((p[0] - x0) * dx + (p[1] - y0) * dy) / length))
        best = min(best, math.hypot(p[0] - x0 - s * dx, p[1] - y0 - s * dy))
    return best


def luminance(colour: str) -> float:
    def linear(channel: int) -> float:
        c = channel / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (linear(int(colour[i:i + 2], 16)) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def arches(name: str) -> tuple[list, list]:
    """The segments of the back and of the front arch of a mark file."""
    root = ET.parse(BRANDING / name).getroot()
    return path_segments(root[0].get("d")), path_segments(root[1].get("d"))


class MarkGenerator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tokens = build_mark.load_tokens()
        cls.palette = build_mark.palette(cls.tokens)
        cls.brand = {name: build_mark.brand(cls.tokens, name)
                     for name in ("platinum-lilac", "pastel-indigo", "deep-lilac", "obsidian", "white")}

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
                self.assertEqual([c.tag for c in paths], [SVG + "path"] * 2, "two paths: back arch, front arch")
                for path in paths:
                    self.assertEqual(set(path.attrib), {"d", "fill"})
                    self.assertRegex(path.get("d"), r"^M[-0-9. MLCZ]+Z$", "absolute M, L, C, Z only")
                    self.assertEqual(path.get("d").count("M"), 1, "one outline to a part")
                    self.assertRegex(path.get("fill"), r"^#[0-9A-F]{6}$")
                for forbidden in ("transform", "style=", "stroke", "<image", "<text", "href", "class=", "url(",
                                  "fill-rule", "opacity"):
                    self.assertNotIn(forbidden, text)

    def test_the_arches_and_their_colours(self):
        """Back arch, front arch. On dark: Platinum Lilac behind Pastel Indigo; on light: Pastel Indigo behind
        deep lilac; the front arch is always the deeper one."""
        platinum, indigo, deep = self.brand["platinum-lilac"], self.brand["pastel-indigo"], self.brand["deep-lilac"]
        self.assertEqual((platinum, indigo, deep), ("#E8DAFE", "#C6A1FF", "#9B6FF2"), "the palette sheet's lilacs")
        expected = {
            "boswas-os-mark.svg": [platinum, indigo],
            "boswas-os-mark-light.svg": [indigo, deep],
            "boswas-os-mark-mono.svg": ["#FFFFFF", "#FFFFFF"],
            "boswas-os-mark-flat.svg": [platinum, indigo],
            "boswas-os-mark-flat-light.svg": [indigo, deep],
        }
        shapes = {name: [p.get("d") for p in ET.parse(BRANDING / name).getroot()] for name in MARKS}
        for name, fills in expected.items():
            with self.subTest(file=name):
                self.assertEqual([p.get("fill") for p in ET.parse(BRANDING / name).getroot()], fills)
                if fills[0] != fills[1]:
                    self.assertLess(luminance(fills[1]), luminance(fills[0]), "the front arch is the deeper one")
        self.assertEqual(shapes["boswas-os-mark.svg"], shapes["boswas-os-mark-light.svg"])
        self.assertEqual(shapes["boswas-os-mark-flat.svg"], shapes["boswas-os-mark-flat-light.svg"])
        # The one-colour mark has the same front arch; its back arch stops short of it.
        self.assertEqual(shapes["boswas-os-mark.svg"][1], shapes["boswas-os-mark-mono.svg"][1])
        self.assertNotEqual(shapes["boswas-os-mark.svg"][0], shapes["boswas-os-mark-mono.svg"][0])
        self.assertNotEqual(shapes["boswas-os-mark.svg"][1], shapes["boswas-os-mark-flat.svg"][1])

    def test_the_ink_is_centred_and_clear_of_the_edges(self):
        g = build_mark.GEOMETRY
        self.assertEqual(g["margin"], 12)
        self.assertEqual(g["span"] + g["step"] + 2 * g["margin"], g["view"])
        for name in MARKS:
            with self.subTest(file=name):
                root = ET.parse(BRANDING / name).getroot()
                points = [p for path in root for p in path_points(path.get("d"))]
                xs, ys = [p[0] for p in points], [p[1] for p in points]
                top, bottom, left, right = min(ys), max(ys), min(xs), max(xs)
                self.assertAlmostEqual(left, 12, delta=0.05)
                self.assertAlmostEqual(right, 244, delta=0.05)
                self.assertAlmostEqual(top, 256 - bottom, delta=0.05, msg="centred down")
                # Clear space: the arches never come nearer to an edge than the feet do.
                for margin in (top, 256 - bottom):
                    self.assertGreaterEqual(margin, 12, f"margin {margin:.2f}")
                # The mark is wider than high, and still a mark for a square: not a line.
                self.assertTrue(1.9 <= (right - left) / (bottom - top) <= 2.4, (right - left) / (bottom - top))

    def test_each_arch_is_a_crescent_that_leans_to_the_right(self):
        """Thin at its feet, thickest at its crown; the crown right of the middle, the right foot the higher."""
        for name, crown_at_least in (("boswas-os-mark.svg", 20.0), ("boswas-os-mark-flat.svg", 32.0)):
            with self.subTest(file=name):
                _, front = arches(name)
                self.assertEqual([c for c, _ in front], ["C", "C"], "the outer edge, then the inner edge back")
                outer, inner = sample(front[0], 200), sample(front[1], 200)
                left_foot, right_foot = outer[0], outer[-1]
                self.assertEqual(inner[0], right_foot)
                self.assertEqual(inner[-1], left_foot)
                self.assertAlmostEqual(right_foot[0] - left_foot[0], build_mark.SPAN, delta=0.01)
                self.assertLess(right_foot[1], left_foot[1], "the right foot stands higher")
                crown = min(outer, key=lambda p: p[1])
                self.assertTrue(0.52 <= (crown[0] - left_foot[0]) / build_mark.SPAN <= 0.62, "the crown leans right")
                # The thickness: from each point of the outer edge to the inner edge.
                thickness = [distance(inner, p) for p in outer]
                thickest = max(range(len(thickness)), key=thickness.__getitem__)
                self.assertLess(abs(outer[thickest][0] - crown[0]), 0.2 * build_mark.SPAN, "thickest at the crown")
                self.assertGreaterEqual(thickness[thickest], crown_at_least)
                self.assertLess(thickness[5], 0.25 * thickness[thickest], "thin at the left foot")
                self.assertLess(thickness[-6], 0.25 * thickness[thickest], "thin at the right foot")
                rising = thickness[:thickest + 1]
                self.assertTrue(all(b >= a - 0.05 for a, b in zip(rising, rising[1:])), "it swells to the crown")
                # The hollow under the arch stays open: the inner edge never meets the outer one between the feet.
                self.assertGreater(min(thickness[20:-20]), 4)
        # At 16 pixels the simplified mark's crown is two pixels thick, the full mark's hardly more than one.
        self.assertGreaterEqual(32.0 * 16 / 256, 2)

    def test_the_two_arches_are_the_same_arch_a_step_apart(self):
        for name in ("boswas-os-mark.svg", "boswas-os-mark-flat.svg"):
            with self.subTest(file=name):
                back, front = arches(name)
                # The back arch's edges are the beginning of the front arch's, a step to the left.
                back_outer, front_outer = sample(back[0], 8), sample(front[0], 200)
                for x, y in back_outer:
                    self.assertLess(distance(front_outer, (x + build_mark.STEP, y)), 0.05)
                self.assertEqual(back[0][1][0][1], front[0][1][0][1], "the left feet stand on one line")

    def test_the_back_arch_runs_under_the_front_arch_in_the_colour_mark(self):
        back, front = arches("boswas-os-mark.svg")
        self.assertEqual([c for c, _ in back], ["C", "L", "C"], "outer edge, the cut, inner edge")
        band = [p for segment in front for p in sample(segment, 200)]
        cut = sample(back[1], 16)
        for p in cut:
            self.assertTrue(inside(band, p), f"the back arch's cut at {p} is not covered by the front arch")
            self.assertGreater(distance(band, p), 3, "the cut lies well inside the front arch's band")
        # Nothing of the back arch shows in the hollow under the front arch.
        hull = sample(front[0], 200)                     # the front arch's outer edge, closed by its chord
        for p in [q for segment in back for q in sample(segment, 200)]:
            if inside(hull, p) and distance(hull, p) > 0.05:
                self.assertTrue(inside(band, p), f"the back arch shows under the front arch at {p}")
        # The back arch keeps its own crown: the cut is to the right of it and below it.
        crown = min(sample(back[0], 200), key=lambda p: p[1])
        self.assertTrue(all(p[0] > crown[0] and p[1] > crown[1] for p in cut))

    def test_the_back_arch_stands_clear_of_the_front_arch_where_they_have_one_colour_or_are_small(self):
        for name, cut_name in (("boswas-os-mark-mono.svg", "mono"), ("boswas-os-mark-flat.svg", "simple")):
            with self.subTest(file=name):
                gap = build_mark.GEOMETRY[cut_name]["gap"]
                self.assertGreaterEqual(gap, 5)
                back, front = arches(name)
                self.assertEqual([c for c, _ in back], ["C", "C", "C"], "outer edge, the end, inner edge")
                band = [p for segment in front for p in sample(segment, 200)]
                points = [p for segment in back for p in sample(segment, 100)]
                for p in points:
                    self.assertFalse(inside(band, p))
                    self.assertGreaterEqual(distance(band, p), gap - 0.25, f"too near the front arch at {p}")
                # The end follows the front arch's outer edge at that distance.
                for p in sample(back[1], 16):
                    self.assertAlmostEqual(distance(band, p), gap, delta=0.3)
        # At 16 pixels the gap of the simplified mark is half a pixel: enough to part the two tones.
        self.assertGreaterEqual(build_mark.GEOMETRY["simple"]["gap"] * 16 / 256, 0.5)

    def test_the_front_archs_left_foot_stands_free_under_the_back_arch(self):
        for name in MARKS:
            with self.subTest(file=name):
                back, front = arches(name)
                foot = front[0][1][0]
                outline = [p for segment in back for p in sample(segment, 100)]
                self.assertFalse(inside(outline, foot))
                self.assertGreater(distance(outline, foot), 20)

    def test_no_colour_outside_the_token_palette(self):
        files = [BRANDING / name for name in MARKS] + [FAVICON, APP_ICON, *COMPOSED, THEME]
        files += sorted(BRANDING.glob("wordmark-*.svg"))
        for path in files:
            with self.subTest(file=str(path.relative_to(REPO))):
                colours = {c.upper() for c in HEX.findall(path.read_text(encoding="utf-8"))}
                self.assertLessEqual(colours, self.palette, f"not in desktop/ui/tokens.json: {colours - self.palette}")

    def test_nothing_of_the_brand_before_this_one_is_left(self):
        """Terminal green, deep green and boot black are no colours of the brand's art any more (ADR-0106)."""
        old = {"#4ADE80", "#15803D", "#0A0A0A"}        # terminal green, deep green, boot black
        files = [BRANDING / name for name in MARKS] + [FAVICON, APP_ICON, *COMPOSED, THEME]
        files += sorted(BRANDING.glob("wordmark-*.svg"))
        for path in files:
            with self.subTest(file=str(path.relative_to(REPO))):
                text = path.read_text(encoding="utf-8")
                self.assertFalse({c.upper() for c in HEX.findall(text)} & old)
                self.assertNotIn("Orbitron", text)
        self.assertFalse((BRANDING / "wordmark-boswas-os-cursor.svg").exists(), "the wordmark has no cursor")

    def _scaled(self, element_paths, mark_name: str, place: tuple[float, float, float]):
        """The paths of a tile are the mark's, drawn in the square `place` (x, y, size): no nested <svg>."""
        x, y, size = place
        mark = ET.parse(BRANDING / mark_name).getroot()
        self.assertEqual([p.get("fill") for p in element_paths], [p.get("fill") for p in mark])
        for drawn, original in zip(element_paths, mark):
            self.assertEqual(re.sub(r"[-0-9.]+", "", drawn.get("d")), re.sub(r"[-0-9.]+", "", original.get("d")))
            got = [float(n) for n in re.findall(r"-?[0-9.]+", drawn.get("d"))]
            want = [float(n) for n in re.findall(r"-?[0-9.]+", original.get("d"))]
            for index, (a, b) in enumerate(zip(got, want)):
                self.assertAlmostEqual(a, (x if index % 2 == 0 else y) + b * size / 256, delta=0.02)

    def test_the_favicon_has_no_references(self):
        text = FAVICON.read_text(encoding="utf-8")
        root = ET.fromstring(text)
        self.assertEqual(root.get("viewBox"), "0 0 64 64")
        for forbidden in ("href", "url(", "<image", "<script", "foreignObject", "<text", "<style", "transform"):
            self.assertNotIn(forbidden, text)
        self.assertNotRegex(text, r"\son[a-z]+\s*=")
        self.assertIsNone(root.find(SVG + "svg"), "no nested <svg>: Qt's renderer skips one")
        tile = root.find(SVG + "rect")
        self.assertEqual(tile.get("fill"), self.brand["obsidian"])
        self._scaled(root.findall(SVG + "path"), "boswas-os-mark-flat.svg", build_mark.FAVICON["mark"])

    def test_the_app_icon_is_the_mark_on_an_obsidian_tile(self):
        root = ET.parse(APP_ICON).getroot()
        self.assertIsNone(root.find(SVG + "svg"), "no nested <svg>: Qt's renderer skips one")
        tile = root.find(SVG + "rect")
        self.assertEqual(tile.get("fill"), self.brand["obsidian"])
        paths = root.findall(SVG + "path")
        self._scaled(paths, "boswas-os-mark.svg", build_mark.APP_ICON["mark"])
        # The mark stays on the tile, clear of its edge by an eighth of the tile.
        at, side, _ = build_mark.APP_ICON["tile"]
        points = [p for path in paths for p in path_points(path.get("d"))]
        for value in [p[0] for p in points] + [p[1] for p in points]:
            self.assertTrue(at + side / 8 <= value <= at + side - side / 8, value)


class Wordmarks(unittest.TestCase):
    FILES = {"wordmark-boswas-os.svg": ("BOSWAS OS", ["pearl-white", "os-grey"]),
             "wordmark-boswas-os-light.svg": ("BOSWAS OS", ["carbon-black", "os-grey-light"]),
             "wordmark-boswas.svg": ("BOSWAS", ["white"]), "wordmark-os.svg": ("OS", ["white"])}

    def test_outlined_inter_capitals_on_transparent(self):
        brand = build_mark.load_tokens()["brand"]
        self.assertEqual(sorted(p.name for p in BRANDING.glob("wordmark-*.svg")), sorted(self.FILES))
        for name, (text, fills) in self.FILES.items():
            with self.subTest(file=name):
                root = ET.parse(BRANDING / name).getroot()
                title = root.find(SVG + "title").text
                self.assertEqual(title.split(" (")[0], text)
                self.assertRegex(title, r"\(Inter SemiBold and Regular [0-9.]+, tracking \+30%\)$")
                self.assertEqual([p.get("fill") for p in root.iter(SVG + "path")], [brand[f].upper() for f in fills])
                self.assertIsNone(root.find(SVG + "text"))
                x, y, w, h = (float(v) for v in root.get("viewBox").split())
                # Cropped to the ink: Inter's capitals are 0.7275 em high, at 1000 units to the em, and the
                # round letters overshoot the cap height and the baseline by about 0.01 em each.
                self.assertTrue(727 <= h <= 760, h)
                self.assertTrue(-745 <= y <= -727, y)
                self.assertAlmostEqual(float(root.get("width")), w, delta=1)
                self.assertAlmostEqual(float(root.get("height")), h, delta=1)

    def test_the_os_is_the_lighter_part(self):
        """ "OS" is lighter in weight (Regular beside SemiBold) and in tone (a grey that still reads: 4.5:1). """
        brand = build_mark.load_tokens()["brand"]

        def contrast(a: str, b: str) -> float:
            high, low = sorted((luminance(a.upper()), luminance(b.upper())), reverse=True)
            return (high + 0.05) / (low + 0.05)
        for name, os_grey, ground in (("pearl-white", "os-grey", "obsidian"), ("carbon-black", "os-grey-light",
                                                                                 "frost-white")):
            self.assertGreaterEqual(contrast(brand[os_grey], brand[ground]), 4.5)
            self.assertGreater(contrast(brand[name], brand[ground]), contrast(brand[os_grey], brand[ground]))

    def test_one_space_and_the_same_letters_across_files(self):
        widths = {name: float(ET.parse(BRANDING / name).getroot().get("viewBox").split()[2]) for name in self.FILES}
        self.assertLess(widths["wordmark-boswas.svg"] + widths["wordmark-os.svg"], widths["wordmark-boswas-os.svg"])
        self.assertEqual(widths["wordmark-boswas-os.svg"], widths["wordmark-boswas-os-light.svg"])
        # Widely tracked: nine places for six and two letters make the wordmark more than ten capitals wide.
        self.assertGreater(widths["wordmark-boswas-os.svg"], 10 * 727.5)

    def test_committed_wordmarks_are_current(self):
        try:
            import fontTools  # noqa: F401
        except ImportError:
            self.skipTest("python3-fonttools is not installed")
        module = load("build_wordmarks")
        try:
            fonts = module.load_fonts([])
        except SystemExit as missing:
            self.skipTest(f"Inter is not installed ({missing})")
        if module.committed_version() != module.font_version(fonts):
            self.skipTest(f"the wordmarks were drawn from Inter {module.committed_version()}; "
                          f"Inter {module.font_version(fonts)} is installed")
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

    def test_the_lockups_stand_on_one_line(self):
        """The wordmark's baseline is the line of the arches' left feet; its capitals are 0.36 of the mark's
        ink high and it stands 0.5 of the ink's height away. The numbers in the files follow the mark: this
        fails when the mark's geometry changes and the lockups were not set again."""
        shape = build_mark.mark(build_mark.FULL)
        feet = shape["front"]["outer"][0][1]                     # the line of the left feet
        crown = min(p[1] for p in build_mark.polyline(shape["front"]["outer"], 2000))
        left, right = build_mark.MARGIN, 256 - build_mark.MARGIN
        for name, mark_name, word_name in (("login-logo.svg", "boswas-os-mark.svg", "wordmark-boswas-os.svg"),
                                           ("login-logo-light.svg", "boswas-os-mark-light.svg",
                                            "wordmark-boswas-os-light.svg")):
            with self.subTest(file=name):
                root = ET.parse(BRANDING / name).getroot()
                mark, word = root.findall(SVG + "image")
                self.assertEqual((mark.get("href"), word.get("href")), (mark_name, word_name))
                scale = float(mark.get("width")) / 256
                ink_height = (feet - crown) * scale
                self.assertAlmostEqual(float(mark.get("x")) + left * scale, 0, delta=0.02)
                self.assertAlmostEqual(float(mark.get("y")) + crown * scale, 0, delta=0.02)
                line = float(mark.get("y")) + feet * scale
                vx, vy, vw, vh = (float(v) for v in ET.parse(BRANDING / word_name).getroot().get("viewBox").split())
                word_scale = float(word.get("height")) / vh
                self.assertAlmostEqual(float(word.get("width")) / vw, word_scale, delta=0.0001)
                self.assertAlmostEqual(float(word.get("y")) - vy * word_scale, line, delta=0.05, msg="one line")
                self.assertAlmostEqual(727.5 * word_scale / ink_height, 0.36, delta=0.005)
                gap = float(word.get("x")) - (float(mark.get("x")) + right * scale)
                self.assertAlmostEqual(gap / ink_height, 0.5, delta=0.005)
                _, _, width, height = (float(v) for v in root.get("viewBox").split())
                self.assertAlmostEqual(width, float(word.get("x")) + float(word.get("width")), delta=0.02)
                self.assertAlmostEqual(height, max(ink_height, float(word.get("y")) + float(word.get("height"))),
                                       delta=0.02)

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

    def test_the_boot_menu_theme_has_only_numbers_grub_can_read(self):
        """GRUB's theme loader (parse_proportional_spec) reads whole numbers, each with an optional %, joined by
        + and -. "23.75%" stopped the whole theme: the ISO showed GRUB's plain text menu (ADR-0107)."""
        theme = re.sub(r"^\s*#.*$", "", THEME.read_text(encoding="utf-8"), flags=re.M)
        values = re.findall(r"^\s*(left|top|width|height|item_\w+|icon_\w+) = (.+)$", theme, re.M)
        numbers = [(k, v) for k, v in values if k not in ("item_color", "item_font")]
        self.assertGreaterEqual(len(numbers), 16)
        for key, value in numbers:
            self.assertRegex(value, r"^[+-]?\d+%?([+-]\d+%?)*$", key)

    def test_boot_menu_fonts_are_made_and_loaded_under_the_names_the_theme_uses(self):
        # The menu in Inter SemiBold, the face of the interface and of the wordmark (ADR-0106):
        # render-branding.sh makes each size with grub-mkfont under the family "Inter SemiBold" (GRUB then
        # calls it "Inter SemiBold Regular <size>"), from Debian's fonts-inter, and config.cfg loads it;
        # anything else is Unifont.
        theme = THEME.read_text(encoding="utf-8")
        render = (REPO / "build" / "scripts" / "render-branding.sh").read_text(encoding="utf-8")
        prepare = (REPO / "build" / "scripts" / "prepare-live-config.sh").read_text(encoding="utf-8")
        config = (THEME.parent.parent / "config.cfg").read_text(encoding="utf-8")
        self.assertIn('-n "Inter SemiBold"', render)
        self.assertIn("/usr/share/fonts/opentype/inter/Inter-SemiBold.otf", render)
        self.assertIn("inter-semibold-$size.pf2", render)
        self.assertIn('"$art"/inter-semibold-*.pf2', prepare)
        made = {int(n) for n in re.search(r"for size in ([0-9 ]+); do", render).group(1).split()}
        used = set()
        for name in re.findall(r'font = "([^"]+)"', theme) + re.findall(r'^[a-z-]+-font: "([^"]+)"', theme, re.M):
            if name.startswith("Inter"):
                size = int(re.fullmatch(r"Inter SemiBold Regular (\d+)", name).group(1))
                used.add(size)
                self.assertIn(f"loadfont $prefix/live-theme/inter-semibold-{size}.pf2", config)
            else:
                self.assertEqual(name, "Unifont Regular 16")
        self.assertTrue(used)
        self.assertLessEqual(used, made)
        for text in (theme, render, prepare, config):
            self.assertNotIn("rbitron", text)

    def test_the_countdown_fits_the_bar_on_the_smallest_screen(self):
        """GRUB widens the bar for a text that does not fit, to the right: out of the panel (ADR-0107). Under
        Secure Boot it has Unifont only, 8 pixels for every letter."""
        bar = re.search(r"\+ progress_bar \{(.*?)\}", THEME.read_text(encoding="utf-8"), re.S).group(1)
        text = re.search(r'^\s*text = "(.+)"$', bar, re.M).group(1)
        width = int(re.search(r"^\s*width = (\d+)%$", bar, re.M).group(1)) * 800 // 100
        self.assertEqual(text.count("%d"), 1, "the seconds, in a text of our own")
        self.assertLess(8 * len(text.replace("%d", "100")), width / 2)

    def test_the_countdown_reads_on_the_bar_and_beside_it(self):
        """GRUB draws the countdown's text over the bar: over its filled part and over the rest."""
        theme = THEME.read_text(encoding="utf-8")
        bar = re.search(r"\+ progress_bar \{(.*?)\}", theme, re.S).group(1)
        colours = dict(re.findall(r'(\w+_color) = "(#[0-9A-F]{6})"', bar))

        def contrast(a: str, b: str) -> float:
            high, low = sorted((luminance(a), luminance(b)), reverse=True)
            return (high + 0.05) / (low + 0.05)
        self.assertGreaterEqual(contrast(colours["text_color"], colours["fg_color"]), 4.5)
        self.assertGreaterEqual(contrast(colours["text_color"], colours["bg_color"]), 4.5)
        self.assertGreaterEqual(contrast(colours["fg_color"], colours["bg_color"]), 1.4, "the bar shows")

    def test_the_traced_mark_is_retired_but_its_original_is_kept(self):
        self.assertFalse((BRANDING / "tools" / "trace_mark.py").exists())
        self.assertTrue((BRANDING / "source" / "boswas-os-logo.png").is_file())
        for path in [BRANDING / name for name in MARKS] + [FAVICON]:
            self.assertNotIn("trace_mark", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
