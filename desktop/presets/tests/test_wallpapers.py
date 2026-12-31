"""Wallpaper packages, lock screens and previews (SVG sources)."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import support

SVG = "{http://www.w3.org/2000/svg}"


def wallpaper_dir(p) -> Path:
    return support.PRESETS_DIR / "wallpapers" / f"Boswas-{p['label']}"


def sources():
    for p in support.presets():
        for name in ("light.svg", "dark.svg", "lock.svg"):
            yield p, wallpaper_dir(p) / name


class WallpaperPackageTest(unittest.TestCase):
    def test_metadata(self):
        for p in support.presets():
            with self.subTest(preset=p["id"]):
                data = json.loads((wallpaper_dir(p) / "metadata.json").read_text(encoding="utf-8"))
                self.assertEqual(data, {"KPlugin": {
                    "Authors": [{"Name": "Boswas Group"}],
                    "Id": f"Boswas-{p['label']}",
                    "License": "MIT",
                    "Name": p["name"],
                }})

    def test_default_wallpaper_name(self):
        data = json.loads((support.PRESETS_DIR / "wallpapers" / "Boswas" / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(data["KPlugin"]["Id"], "Boswas")
        self.assertEqual(sorted(p.name for p in (support.PRESETS_DIR / "wallpapers" / "Boswas").iterdir()),
                         ["metadata.json"])

    def test_svg_sources(self):
        for p, path in sources():
            with self.subTest(file=str(path.relative_to(support.PRESETS_DIR))):
                root = ET.parse(path).getroot()
                self.assertEqual(root.tag, SVG + "svg")
                self.assertEqual((root.get("width"), root.get("height"), root.get("viewBox")),
                                 ("3840", "2160", "0 0 3840 2160"))
                ids = [e.get("id") for e in root.iter() if e.get("id")]
                self.assertEqual(len(ids), len(set(ids)), "duplicate ids")
                for ref in re.findall(r"url\(#([^)]+)\)", path.read_text(encoding="utf-8")):
                    self.assertIn(ref, ids)
                images = list(root.iter(SVG + "image"))
                if p["id"] == "lilac":
                    self.assertEqual(images, [], "Lilac is drawn from the arches themselves: no small mark")
                    continue
                self.assertEqual(len(images), 1, "the mark, once")
                href = images[0].get("href")
                # In one tone of the look's own: the brand's lilacs belong to Lilac.
                self.assertRegex(href, r"^\.\./\.\./\.\./branding/boswas-os-mark-mono\.svg$")
                self.assertTrue((path.parent / href).resolve().is_file())
                self.assertRegex(images[0].get("data-fill"), support.HEX)
                self.assertLessEqual(float(images[0].get("opacity")), 0.35, "the mark stays subtle")
                self.assertLessEqual(float(images[0].get("height")), 600)

    def test_the_earlier_looks_keep_their_orbit(self):
        """Each of the ten earlier looks carries the orbit (rings), the dot and the blade: their own geometry."""
        for p, path in sources():
            if p["id"] == "lilac":
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(support.PRESETS_DIR))):
                self.assertGreaterEqual(len(re.findall(r'<circle cx="[^"]+" cy="[^"]+" r="[^"]+" stroke-opacity', text)), 3)
                self.assertRegex(text, r'<circle [^>]*r="1[0-9](\.\d+)?" fill="#')  # the dot
                if path.name != "lock.svg":
                    self.assertRegex(text, r'd="M[\d.]+ [\d.]+A[\d.]+ [\d.]+ 0 0 1 ')  # the blade

    def test_lilac_is_drawn_from_the_arches_of_the_mark(self):
        """Two hills, the back one first; on each crest the light of an arch of the mark, kept inside the
        hill and softened; no orbit, no dot. The arch is the mark generator's."""
        generator = support.load_module("build_presets", support.PRESETS_DIR / "tools" / "build_presets.py")
        mark = support.load_module("build_mark", support.REPO / "desktop" / "branding" / "tools" / "build_mark.py")
        self.assertEqual((generator.ARCH_SPAN, generator.ARCH_STEP), (mark.SPAN, mark.STEP))
        self.assertEqual((generator.ARCH_OUTER, generator.ARCH_INNER, generator.ARCH_LIFT),
                         (mark.FULL["outer"], mark.FULL["inner"], mark.FULL["lift"]))
        lilac = support.presets()[0]
        wp = lilac["wallpaper"]
        k = wp["span"] / generator.ARCH_SPAN
        for name in ("dark.svg", "light.svg", "lock.svg"):
            path = wallpaper_dir(lilac) / name
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=name):
                root = ET.parse(path).getroot()
                self.assertEqual(list(root.iter(SVG + "circle")), [], "no orbit and no dot")
                self.assertEqual(len(list(root.iter(SVG + "clipPath"))), 2, "two hills")
                self.assertEqual(text.count("feGaussianBlur"), 2, "the light on each crest is soft")
                # The grain: added to the whole finished picture, as much darker as lighter (k4 = -k3 / 2),
                # with a fixed seed, so that two renderings are the same picture.
                variant = "light" if name == "light.svg" else "dark"
                grain = re.findall(r'<feTurbulence type="fractalNoise" [^>]*seed="7"[^>]*/>.*?'
                                   r'<feComposite in="SourceGraphic" in2="grey" operator="arithmetic" k1="0" '
                                   r'k2="1" k3="([\d.]+)" k4="(-[\d.]+)"/>', text)
                self.assertEqual(len(grain), 1)
                self.assertEqual(float(grain[0][0]), wp[variant]["grain"])
                self.assertAlmostEqual(float(grain[0][1]), -wp[variant]["grain"] / 2, places=3)
                body = [child for child in root if child.tag != SVG + "title" and child.tag != SVG + "defs"]
                self.assertEqual([(child.tag, bool(re.fullmatch(r"url\(#w-grain\d+\)", child.get("filter", ""))))
                                  for child in body], [(SVG + "g", True)], "everything is drawn under the grain")
                # The hills' crests: paths that start at a left foot and follow the arch's outer edge.
                feet = [float(x) for x in re.findall(r'<path d="M(-?[\d.]+) [\d.]+C[^"]*V[\d.]+H[^"]*Z" fill="url', text)]
                self.assertEqual(len(feet), 2)
                self.assertAlmostEqual(feet[1] - feet[0], generator.ARCH_STEP * k, delta=0.02)
                # The crown of the front hill is where presets.json puts it (lower on the lock screen).
                crown_x, _ = generator._arch_crown()
                focus_x = wp["focus"][0] + (260 if name == "lock.svg" else 0)
                self.assertAlmostEqual(feet[1] + crown_x * k, focus_x, delta=0.02)
        # The light and the dark artwork differ in colour only.
        shape = [re.sub(r"#[0-9A-F]{6}|stop-opacity=\"[\d.]+\"|<title>[^<]*</title>", "", (wallpaper_dir(lilac) / name)
                        .read_text(encoding="utf-8")) for name in ("dark.svg", "light.svg")]
        self.assertEqual(re.findall(r' d="[^"]+Z"', shape[0]), re.findall(r' d="[^"]+Z"', shape[1]))

    def test_previews(self):
        for p in support.presets():
            path = support.PRESETS_DIR / "previews" / f"{p['id']}.svg"
            with self.subTest(preset=p["id"]):
                root = ET.parse(path).getroot()
                self.assertEqual((root.get("width"), root.get("height")), ("1920", "1080"))
                for image in root.iter(SVG + "image"):
                    self.assertTrue((path.parent / image.get("href")).resolve().is_file(), image.get("href"))
                variant = "dark" if p["variant"] == "dark" else "light"
                self.assertIn(f"../wallpapers/Boswas-{p['label']}/{variant}.svg", path.read_text(encoding="utf-8"))


class InlineAndRenderTest(unittest.TestCase):
    """The sources work with the build pipeline: inline-svg.py, then rsvg-convert."""

    @classmethod
    def setUpClass(cls):
        cls.inline = support.load_module("inline_svg", support.INLINE_SVG)

    def test_inlined_sources_are_self_contained(self):
        files = [path for _, path in sources()] + sorted((support.PRESETS_DIR / "previews").glob("*.svg"))
        for path in files:
            with self.subTest(file=str(path.relative_to(support.PRESETS_DIR))):
                root = self.inline.inline(path)
                hrefs = [e.get("href") for e in root.iter(SVG + "image")]
                self.assertEqual(hrefs, [])

    @unittest.skipUnless(shutil.which("rsvg-convert"), "rsvg-convert not installed")
    def test_render_small(self):
        with tempfile.TemporaryDirectory() as tmp:
            for p in support.presets():
                for name in ("dark.svg", "light.svg", "lock.svg"):
                    with self.subTest(preset=p["id"], file=name):
                        flat = Path(tmp) / "flat.svg"
                        out = Path(tmp) / "out.png"
                        root = self.inline.inline(wallpaper_dir(p) / name)
                        ET.ElementTree(root).write(flat, encoding="unicode")
                        result = subprocess.run(["rsvg-convert", "--width", "96", "--height", "54",
                                                 str(flat), "-o", str(out)], capture_output=True, text=True)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertTrue(out.read_bytes().startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
