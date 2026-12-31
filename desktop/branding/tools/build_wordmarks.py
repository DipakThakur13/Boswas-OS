#!/usr/bin/env python3
"""Set the Boswas OS wordmarks in Inter capitals, as outlines.

The brand's wordmark (the twin arcs, Platinum Lilac, ADR-0106): "BOSWAS OS"
in capitals, widely tracked, as the header of the palette sheet sets it:
"BOSWAS" in Inter SemiBold and "OS" in Inter Regular and a grey, so the
name carries the weight. The wordmarks are converted to SVG paths, so
artwork renders identically everywhere without the font (Qt cannot use
<text> with a font it does not have, and GRUB and the Debian Installer get
pre-rendered images anyway).

  Inter-SemiBold.otf and Inter-Regular.otf from the Debian package
  fonts-inter (SIL OFL 1.1), read from /usr/share/fonts/opentype/inter
  (or --fonts DIR)

The letters are spaced with the font's own kerning (its GPOS "kern"
feature) and a tracking of TRACKING em, and drawn at 1000 units to the em.

Outputs (written to desktop/branding/, committed to the repository):

  wordmark-boswas-os.svg         BOSWAS OS for dark backgrounds: Pearl White, "OS" grey
  wordmark-boswas-os-light.svg   BOSWAS OS for light backgrounds: Carbon Black, "OS" grey
  wordmark-boswas.svg            BOSWAS, white
  wordmark-os.svg                OS, white

All are on a transparent background, cropped to the ink (from the cap height
to the baseline, with the overshoot of the round letters), and can be
recoloured as a whole with data-fill (see build/scripts/inline-svg.py),
which gives every part the one colour. The colours are brand colours of
desktop/ui/tokens.json.

The title of each file names the version of Inter it was drawn from. The
outlines are the font's, so another version of Inter can give other
numbers: --check compares only when the installed Inter is that version,
and says so when it is not.

Requires: python3, python3-fonttools, fonts-inter.
Run from anywhere:

  python3 desktop/branding/tools/build_wordmarks.py            # rewrite in place
  python3 desktop/branding/tools/build_wordmarks.py --check    # fail if stale
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

BRANDING = Path(__file__).resolve().parents[1]
TOKENS = BRANDING.parent / "ui" / "tokens.json"
FONT_DIRS = (Path("/usr/share/fonts/opentype/inter"), Path("/usr/share/fonts/truetype/inter"))
SEMIBOLD, REGULAR = "Inter-SemiBold", "Inter-Regular"
EM = 1000.0            # output units per em
TRACKING = 0.30        # letter spacing, in em: wide, as the palette sheet's header
WHITE = "white"        # brand colours (tokens.json "brand") by name
# file -> runs of (font, text, brand colour)
WORDMARKS = {
    "wordmark-boswas-os.svg": [(SEMIBOLD, "BOSWAS", "pearl-white"), (REGULAR, " OS", "os-grey")],
    "wordmark-boswas-os-light.svg": [(SEMIBOLD, "BOSWAS", "carbon-black"), (REGULAR, " OS", "os-grey-light")],
    "wordmark-boswas.svg": [(SEMIBOLD, "BOSWAS", WHITE)],
    "wordmark-os.svg": [(REGULAR, "OS", WHITE)],
}
TITLE = re.compile(r"\(Inter SemiBold and Regular ([0-9.]+), tracking")


def brand_colours() -> dict[str, str]:
    brand = json.loads(TOKENS.read_text(encoding="utf-8"))["brand"]
    return {name: value.upper() for name, value in brand.items() if name != "comment"}


def font_directory(argv: list[str]) -> Path:
    if "--fonts" in argv:
        return Path(argv[argv.index("--fonts") + 1])
    for directory in FONT_DIRS:
        if any((directory / f"{SEMIBOLD}.{ext}").is_file() for ext in ("otf", "ttf")):
            return directory
    raise SystemExit("Inter SemiBold not found: install fonts-inter, or pass --fonts DIR")


def load_fonts(argv: list[str]) -> dict[str, TTFont]:
    directory = font_directory(argv)
    fonts = {}
    for name in (SEMIBOLD, REGULAR):
        path = next((directory / f"{name}.{ext}" for ext in ("otf", "ttf") if (directory / f"{name}.{ext}").is_file()),
                    None)
        if path is None:
            raise SystemExit(f"{name} (.otf or .ttf) not found in {directory}")
        fonts[name] = TTFont(path)
    return fonts


def font_version(fonts: dict[str, TTFont]) -> str:
    return f"{fonts[SEMIBOLD]['head'].fontRevision:.3f}"


def kerning(font: TTFont, left: str, right: str) -> float:
    """The pair adjustment (font units) of the GPOS kern feature for two glyphs."""
    if "GPOS" not in font:
        return 0.0
    gpos = font["GPOS"].table
    indices = sorted({index for record in gpos.FeatureList.FeatureRecord if record.FeatureTag == "kern"
                      for index in record.Feature.LookupListIndex})
    total = 0.0
    for index in indices:
        lookup = gpos.LookupList.Lookup[index]
        for sub in lookup.SubTable:
            kind = lookup.LookupType
            if kind == 9:                                  # extension
                kind, sub = sub.ExtensionLookupType, sub.ExtSubTable
            if kind != 2 or left not in sub.Coverage.glyphs:
                continue
            value = None
            if sub.Format == 1:
                pairs = sub.PairSet[sub.Coverage.glyphs.index(left)].PairValueRecord
                value = next((p.Value1 for p in pairs if p.SecondGlyph == right), None)
                if value is None:
                    continue                               # not this subtable: try the next
            elif sub.Format == 2:
                class1 = sub.ClassDef1.classDefs.get(left, 0) if sub.ClassDef1 else 0
                class2 = sub.ClassDef2.classDefs.get(right, 0) if sub.ClassDef2 else 0
                value = sub.Class1Record[class1].Class2Record[class2].Value1
            total += getattr(value, "XAdvance", 0) or 0
            break                                          # the first subtable that applies wins
    return total


def outline(font: TTFont, text: str, x: float, pen_bounds: list) -> tuple[str, float]:
    """The outlines of `text` from x on, and the x after its last letter (with tracking)."""
    glyphs, cmap = font.getGlyphSet(), font.getBestCmap()
    scale = EM / font["head"].unitsPerEm
    pen = SVGPathPen(glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip(".") or "0")
    names = [cmap[ord(char)] for char in text]
    for index, (char, name) in enumerate(zip(text, names)):
        if char != " ":
            # Font units are y-up; SVG is y-down.
            transform = (scale, 0, 0, -scale, x, 0)
            glyphs[name].draw(TransformPen(pen, transform))
            bounds = BoundsPen(glyphs)
            glyphs[name].draw(TransformPen(bounds, transform))
            if bounds.bounds:
                pen_bounds.append(bounds.bounds)
        following = kerning(font, name, names[index + 1]) if index < len(text) - 1 else 0.0
        x += (glyphs[name].width + following) * scale + TRACKING * EM
    return pen.getCommands(), x


def wordmarks(fonts: dict[str, TTFont]) -> dict[str, str]:
    version = font_version(fonts)
    colours = brand_colours()
    out = {}
    for file_name, runs in WORDMARKS.items():
        bounds: list = []
        paths = []
        x = 0.0
        for font_name, text, colour in runs:
            d, x = outline(fonts[font_name], text, x, bounds)
            paths.append((colours[colour], d))
        x0 = min(b[0] for b in bounds)
        y0 = min(b[1] for b in bounds)
        x1 = max(b[2] for b in bounds)
        y1 = max(b[3] for b in bounds)
        w, h = x1 - x0, y1 - y0
        text = "".join(t for _f, t, _c in runs)
        body = "".join(f'  <path fill="{colour}" d="{d}"/>\n' for colour, d in paths)
        out[file_name] = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" '
            f'viewBox="{x0:.1f} {y0:.1f} {w:.1f} {h:.1f}">\n'
            f'  <title>{text} (Inter SemiBold and Regular {version}, tracking +{TRACKING:.0%})</title>\n'
            f'  <!-- Generated by desktop/branding/tools/build_wordmarks.py; do not edit by hand. -->\n'
            f'{body}</svg>\n')
    return out


def committed_version() -> str | None:
    """The version of Inter the committed wordmarks were drawn from (their title names it)."""
    target = BRANDING / "wordmark-boswas-os.svg"
    found = TITLE.search(target.read_text(encoding="utf-8")) if target.is_file() else None
    return found.group(1) if found else None


def main(argv: list[str]) -> int:
    fonts = load_fonts(argv)
    check = "--check" in argv
    if check and committed_version() not in (None, font_version(fonts)):
        print(f"build_wordmarks: the committed wordmarks were drawn from Inter {committed_version()}, and Inter "
              f"{font_version(fonts)} is installed: not compared", file=sys.stderr)
        return 0
    stale = []
    for file_name, svg in wordmarks(fonts).items():
        target = BRANDING / file_name
        if check:
            if not target.is_file() or target.read_text(encoding="utf-8") != svg:
                stale.append(file_name)
            continue
        target.write_text(svg, encoding="utf-8", newline="\n")
        size = re.search(r'width="([0-9]+)" height="([0-9]+)"', svg).groups()
        print(f"{file_name}: {size[0]} x {size[1]} units (1000 to the em)")
    if stale:
        print("stale (re-run desktop/branding/tools/build_wordmarks.py): " + ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
