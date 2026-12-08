#!/usr/bin/env python3
"""Set the Boswas OS wordmarks in Orbitron, as outlines.

The brand's wordmark (Boswas OS final logo, usage guide): "BOSWAS" in
Orbitron SemiBold, "OS" in Orbitron Regular, tracked +8 %. The wordmarks
are converted to SVG paths, so artwork renders identically everywhere
without the font (Qt cannot use <text> with a font it does not have, and
GRUB and the Debian Installer get pre-rendered images anyway).

  Orbitron-SemiBold.ttf and Orbitron-Regular.ttf, from desktop/fonts/orbitron/static
  in this repository (SIL OFL 1.1)

The letters are spaced with the font's own kerning (its GPOS "kern"
feature, where it has one) and a tracking of TRACKING em, and drawn at
1000 units to the em.

Outputs (written to desktop/branding/, committed to the repository):

  wordmark-boswas-os.svg          BOSWAS OS: "BOSWAS" white, "OS" signal grey
  wordmark-boswas-os-cursor.svg   BOSWAS OS_: the same with the terminal-green cursor
  wordmark-boswas.svg             BOSWAS, white
  wordmark-os.svg                 OS, white

All are on a transparent background, cropped to the ink (from the cap height
to the baseline), and can be recoloured as a whole with data-fill (see
build/scripts/inline-svg.py), which gives every part the one colour.

Requires: python3, python3-fonttools.
Run from anywhere:

  python3 desktop/branding/tools/build_wordmarks.py            # rewrite in place
  python3 desktop/branding/tools/build_wordmarks.py --check    # fail if stale
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

BRANDING = Path(__file__).resolve().parents[1]
FONTS = BRANDING.parent / "fonts" / "orbitron" / "static"
SEMIBOLD, REGULAR = "Orbitron-SemiBold.ttf", "Orbitron-Regular.ttf"
EM = 1000.0            # output units per em
TRACKING = 0.08        # letter spacing, in em: +8 %, as the usage guide sets the wordmark
WHITE, GREY, GREEN = "#FFFFFF", "#A8A8A8", "#4ADE80"     # tokens.json brand: white, signal-grey, terminal-green
CURSOR = (0.72, 0.11)  # the cursor bar after "OS": its width and height in em, on the baseline
# file -> runs of (font, text, colour); "cursor" adds the bar.
WORDMARKS = {
    "wordmark-boswas-os.svg": [(SEMIBOLD, "BOSWAS", WHITE), (REGULAR, " OS", GREY)],
    "wordmark-boswas-os-cursor.svg": [(SEMIBOLD, "BOSWAS", WHITE), (REGULAR, " OS", GREY), ("cursor", "", GREEN)],
    "wordmark-boswas.svg": [(SEMIBOLD, "BOSWAS", WHITE)],
    "wordmark-os.svg": [(REGULAR, "OS", WHITE)],
}


def load_fonts(argv: list[str]) -> dict[str, TTFont]:
    directory = Path(argv[argv.index("--fonts") + 1]) if "--fonts" in argv else FONTS
    fonts = {}
    for name in (SEMIBOLD, REGULAR):
        if not (directory / name).is_file():
            raise SystemExit(f"{name} not found in {directory}")
        fonts[name] = TTFont(directory / name)
    return fonts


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
    version = fonts[SEMIBOLD]["head"].fontRevision
    out = {}
    for file_name, runs in WORDMARKS.items():
        bounds: list = []
        paths = []
        x = 0.0
        cap = None
        for font_name, text, colour in runs:
            if font_name == "cursor":
                width, height = (v * EM for v in CURSOR)
                gap = TRACKING * EM
                r = height / 2
                x0, x1 = x + gap * 0.5, x + gap * 0.5 + width
                d = (f"M{x0 + r:.1f} 0H{x1 - r:.1f}A{r:.1f} {r:.1f} 0 0 0 {x1 - r:.1f} {-height:.1f}"
                     f"H{x0 + r:.1f}A{r:.1f} {r:.1f} 0 0 0 {x0 + r:.1f} 0Z")
                paths.append((colour, d))
                bounds.append((x0, -height, x1, 0.0))
                continue
            d, x = outline(fonts[font_name], text, x, bounds)
            paths.append((colour, d))
            cap = cap or fonts[font_name]["OS/2"].sCapHeight * EM / fonts[font_name]["head"].unitsPerEm
        x0 = min(b[0] for b in bounds)
        y0 = min(b[1] for b in bounds)
        x1 = max(b[2] for b in bounds)
        y1 = max(b[3] for b in bounds)
        w, h = x1 - x0, y1 - y0
        text = "".join(t for _f, t, _c in runs) + ("_" if any(f == "cursor" for f, _t, _c in runs) else "")
        body = "".join(f'  <path fill="{colour}" d="{d}"/>\n' for colour, d in paths)
        out[file_name] = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" '
            f'viewBox="{x0:.1f} {y0:.1f} {w:.1f} {h:.1f}">\n'
            f'  <title>{text} (Orbitron SemiBold and Regular {version:.3f}, tracking +{TRACKING:.0%})</title>\n'
            f'  <!-- Generated by desktop/branding/tools/build_wordmarks.py; do not edit by hand. -->\n'
            f'{body}</svg>\n')
    return out


def main(argv: list[str]) -> int:
    fonts = load_fonts(argv)
    stale = []
    for file_name, svg in wordmarks(fonts).items():
        target = BRANDING / file_name
        if "--check" in argv:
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
