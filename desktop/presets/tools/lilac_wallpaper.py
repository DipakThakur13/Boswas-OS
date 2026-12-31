#!/usr/bin/env python3
"""Compute the Lilac wallpaper, the default picture of Boswas OS, and write it as a PNG.

Platinum Lilac (ADR-0106). The picture is the Boswas OS mark at the size of the
screen and made of light: the mark's two arches, so large that the picture's
edges cut them (their feet stand far outside it, below and to the left), so
that what is seen are two long curves that sweep up from the lower left and
turn over in the right half. Each arch is a band of light, not a body: a thin
bright line along its outer edge, the crest, and below it light that fades
inwards over a long way to nothing. The back arch is the fainter and lighter
one; where it passes under the front arch it goes out. Behind both is one
broad, very soft glow. Nothing is filled and nothing has an edge but the two
crest lines.

Why this picture is computed here and not drawn as an SVG like the others: a
slow gradient that is rasterised into 8 bits a channel shows as rings (each
ring one level of 255), and rsvg-convert rounds every layer to 8 bits where it
draws it, with no way to ask for more. So the light is added up in floating
point for every pixel of the output, and only the finished value is rounded,
with an ordered dither: before the rounding a threshold between 0 and 1 is
added, taken from a 16 by 16 table (a Bayer matrix), so that the place where
a value steps to the next level is spread over a pattern instead of drawn as
a line. A threshold covers two pixels across and two down: a screen of half
the picture's size then shows each block as one pixel, and the picture stays
free of rings when it is scaled to 1920 by 1080 (the scaler rounds to 8 bits
again; a dither of single pixels is averaged away there and the rings come
back, which was tried). The threshold is the same for the three channels of
a pixel. The pattern repeats, so the PNG stays under a megabyte.

The arch is the mark's (ARCH_* in build_presets.py, which a test compares with
desktop/branding/tools/build_mark.py); the colours and strengths are in
presets.json (the "wallpaper" of the preset "lilac").

Only +, -, *, / and comparisons on floats, and integer arithmetic for the
noise: the same bytes on every machine. Python 3 standard library only.

Usage:
  lilac_wallpaper.py --variant dark|light [--lock] [--size 3840x2160] [--presets FILE] -o OUT.png
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import zlib
from pathlib import Path

PRESETS_DIR = Path(__file__).resolve().parent.parent

# The design is laid out on this canvas; any output size shows the same picture.
W, H = 3840.0, 2160.0

# An arch of the mark (build_presets.py ARCH_*; desktop/branding/tools/build_mark.py SPAN, STEP, FULL).
ARCH_SPAN, ARCH_STEP, ARCH_LIFT = 160.0, 72.0, 16.0
ARCH_OUTER = ((48.0, 124.0), (128.0, 142.0))

DITHER_SIDE = 16            # the dither's table: a Bayer matrix of this size
DITHER_BLOCK = 2            # a threshold covers this many pixels across and down


def rgb(value: str) -> tuple[float, float, float]:
    value = value.lstrip("#")
    return float(int(value[0:2], 16)), float(int(value[2:4], 16)), float(int(value[4:6], 16))


# --------------------------------------------------------------------------
# The arch, column by column
# --------------------------------------------------------------------------
def _outer(t: float) -> tuple[float, float, float, float]:
    """The outer edge of the arch at t, from the left foot (x right, y up): x, y, dx/dt, dy/dt."""
    u = 1.0 - t
    (x1, y1), (x2, y2) = ARCH_OUTER
    x3, y3 = ARCH_SPAN, ARCH_LIFT
    x = 3 * u * u * t * x1 + 3 * u * t * t * x2 + t * t * t * x3
    y = 3 * u * u * t * y1 + 3 * u * t * t * y2 + t * t * t * y3
    dx = 3 * (u * u * x1 + 2 * u * t * (x2 - x1) + t * t * (x3 - x2))
    dy = 3 * (u * u * y1 + 2 * u * t * (y2 - y1) + t * t * (y3 - y2))
    return x, y, dx, dy


def crown() -> tuple[float, float, float]:
    """Where the outer edge is highest: t, and x and y from the left foot."""
    low, high = 0.0, 1.0
    for _ in range(60):                       # dy/dt falls through zero once
        middle = (low + high) / 2
        if _outer(middle)[3] > 0:
            low = middle
        else:
            high = middle
    x, y, _, _ = _outer(low)
    return low, x, y


def _sqrt(value: float) -> float:
    """The square root by Newton's steps: the same on every machine."""
    if value <= 0.0:
        return 0.0
    root = value if value > 1.0 else 1.0
    for _ in range(40):
        root = (root + value / root) / 2
    return root


def _ease(z: float) -> float:
    """0 at 0, 1 at 1, level at both ends."""
    if z <= 0.0:
        return 0.0
    if z >= 1.0:
        return 1.0
    return z * z * (3.0 - 2.0 * z)


class Arch:
    """An arch on the canvas, k canvas pixels to a unit of the mark, its left foot at (left, base): for every
    column of the output the height of its crest there, how steep the crest is, and how strong its light."""

    def __init__(self, left: float, base: float, k: float, xs: list[float], reach: tuple[float, float]):
        t_crown, _, _ = crown()
        rise, fall = reach
        self.crest: list[float] = []          # canvas y of the outer edge in this column (far below, if none)
        self.lean: list[float] = []           # the cosine of the crest's slope: depth below it * lean = distance
        self.strength: list[float] = []       # 0 at the feet, 1 round the crown
        for x in xs:
            target = (x - left) / k
            if not 0.0 < target < ARCH_SPAN:
                self.crest.append(1e9)
                self.lean.append(1.0)
                self.strength.append(0.0)
                continue
            low, high = 0.0, 1.0
            for _ in range(48):               # x grows with t
                middle = (low + high) / 2
                if _outer(middle)[0] < target:
                    low = middle
                else:
                    high = middle
            t = (low + high) / 2
            _, y, dx, dy = _outer(t)
            slope = dy / dx
            self.crest.append(base - y * k)
            self.lean.append(1.0 / _sqrt(1.0 + slope * slope))
            # The light comes up from the foot over `rise` of the way to the crown and goes down over `fall`
            # of the way from the crown to the right foot.
            if t < t_crown:
                self.strength.append(_ease(t / (t_crown * rise)))
            else:
                self.strength.append(_ease((1.0 - t) / ((1.0 - t_crown) * fall)))


# --------------------------------------------------------------------------
# The picture
# --------------------------------------------------------------------------
def layout(wallpaper: dict, lock: bool = False) -> tuple[float, float, float, float]:
    """Where the arches stand on the canvas: the left foot of the back arch, of the front arch, the height
    of both left feet, and k, the canvas pixels to a unit of the mark."""
    k = wallpaper["span"] / ARCH_SPAN
    fx, fy = wallpaper["focus"]                               # the crown of the front arch
    if lock:
        # Lower and further right: the middle stays free for the clock and the password field.
        fx, fy = fx + wallpaper["shape"]["lock_shift"][0], fy + wallpaper["shape"]["lock_shift"][1]
    _, crown_x, crown_y = crown()
    front_left = fx - crown_x * k
    return front_left - ARCH_STEP * k, front_left, fy + crown_y * k, k


def band(z: float) -> float:
    """The light of an arch at z of the way into it (0 at the crest, 1 where it has gone): level at its end."""
    return (1.0 - z) ** 3 if 0.0 <= z < 1.0 else 0.0


def glow(r2: float) -> float:
    """The glow at the squared distance r2 from its middle (1 at its rim): level at the middle and the rim."""
    return (1.0 - r2) ** 3 if r2 < 1.0 else 0.0


def dither_rows(width: int) -> list[list[float]]:
    """The dither: the thresholds for the rows of the picture, DITHER_SIDE * DITHER_BLOCK of them and then
    again from the first. A Bayer matrix: every threshold between 0 and 1 once in the table, the near ones
    far apart."""
    matrix = [[0]]
    while len(matrix) < DITHER_SIDE:
        side = len(matrix)
        matrix = [[4 * matrix[y % side][x % side] + ((0, 2), (3, 1))[y // side][x // side]
                   for x in range(2 * side)] for y in range(2 * side)]
    cells = DITHER_SIDE * DITHER_SIDE
    repeats = width // (DITHER_SIDE * DITHER_BLOCK) + 1
    rows = []
    for line in matrix:
        wide = [(value + 0.5) / cells for value in line for _ in range(DITHER_BLOCK)]
        row = (wide * repeats)[:width]
        rows.extend([row] * DITHER_BLOCK)
    return rows


def render(wallpaper: dict, variant: str, width: int, height: int, lock: bool = False) -> list[bytes]:
    """The rows of the picture, each `width` pixels of three bytes (red, green, blue)."""
    v = wallpaper[variant]
    shape = wallpaper["shape"]
    scale = width / W
    xs = [(i + 0.5) / scale for i in range(width)]
    back_left, front_left, base, k = layout(wallpaper, lock)
    calm = shape["lock_calm"] if lock else 1.0                # the lock screen's picture is fainter
    reach = (shape["rise"], shape["fall"])
    back = Arch(back_left, base, k, xs, reach)
    front = Arch(front_left, base, k, xs, reach)

    depth = shape["depth"]                    # how far the light reaches into an arch, in canvas pixels
    # The crest line: at least a little over a pixel of the output wide, with the same amount of light.
    line = shape["line"]
    half = max(line, 0.75 / scale) * 3.0      # the line's light is within `half` of the crest
    line_gain = line * 3.0 / half
    halo = shape["halo"]                      # a little light spills over the crest, this far
    before, after = shape["veil"]             # the back arch goes out from `before` the front crest to `after` it
    veil = before + after

    ground = rgb(v["ground"])
    glow_c = rgb(v["glow"])
    glow_x = front_left + crown()[1] * k - ARCH_STEP * k * shape["glow_at"][0]
    glow_y = base - crown()[2] * k + shape["glow_at"][1]
    glow_rx, glow_ry = shape["glow_size"]
    glow_dx = [((x - glow_x) / glow_rx) ** 2 for x in xs]
    glow_a = v["glow_opacity"] * calm

    b_band, f_band = rgb(v["back"]["band"]), rgb(v["front"]["band"])
    b_line, f_line = rgb(v["back"]["line"]), rgb(v["front"]["line"])
    b_band_a, f_band_a = v["back"]["band_opacity"] * calm, v["front"]["band_opacity"] * calm
    b_line_a, f_line_a = v["back"]["line_opacity"] * calm * line_gain, v["front"]["line_opacity"] * calm * line_gain
    b_halo_a, f_halo_a = v["back"]["halo_opacity"] * calm, v["front"]["halo_opacity"] * calm
    thresholds = dither_rows(width)
    rows = []
    for j in range(height):
        y = (j + 0.5) / scale
        gy = ((y - glow_y) / glow_ry) ** 2
        # The glow: strongest at its middle, level there and at its rim.
        lit = [glow_a * (1.0 - gx - gy) ** 3 if gx + gy < 1.0 else 0.0 for gx in glow_dx]
        # The distance below each crest (negative above it).
        fd = [(y - crest) * lean for crest, lean in zip(front.crest, front.lean)]
        bd = [(y - crest) * lean for crest, lean in zip(back.crest, back.lean)]
        # The back arch goes out as it comes to the front one and is gone a little under its crest.
        shown = [s if d <= -before else (s * (1.0 - (d + before) / veil) ** 2 if d < after else 0.0)
                 for s, d in zip(back.strength, fd)]
        # Inside an arch its light, falling off inwards; just outside it a little that spills over.
        b_in = [s * b_band_a * (1.0 - d / depth) ** 3 if 0.0 <= d < depth else
                (s * b_halo_a * (1.0 + d / halo) ** 3 if -halo < d < 0.0 else 0.0) for s, d in zip(shown, bd)]
        f_in = [s * f_band_a * (1.0 - d / depth) ** 3 if 0.0 <= d < depth else
                (s * f_halo_a * (1.0 + d / halo) ** 3 if -halo < d < 0.0 else 0.0)
                for s, d in zip(front.strength, fd)]
        # The crest lines.
        b_on = [s * b_line_a * (1.0 - (d / half) ** 2) ** 3 if -half < d < half else 0.0 for s, d in zip(shown, bd)]
        f_on = [s * f_line_a * (1.0 - (d / half) ** 2) ** 3 if -half < d < half else 0.0
                for s, d in zip(front.strength, fd)]
        channels = []
        dither = thresholds[j % len(thresholds)]
        for c in range(3):
            g0, gl, bb, bl, fb, fl = ground[c], glow_c[c], b_band[c], b_line[c], f_band[c], f_line[c]
            values = [g0 + a * (gl - g0) for a in lit]
            values = [p + a * (bb - p) for p, a in zip(values, b_in)]
            values = [p + a * (bl - p) for p, a in zip(values, b_on)]
            values = [p + a * (fb - p) for p, a in zip(values, f_in)]
            values = [p + a * (fl - p) for p, a in zip(values, f_on)]
            # Rounded here and nowhere before: with the threshold, a value of 12.3 becomes 13 in three
            # pixels of ten, not a ring where 12 ends.
            channels.append(bytes([int(p + n) for p, n in zip(values, dither)]))
        row = bytearray(width * 3)
        row[0::3], row[1::3], row[2::3] = channels
        rows.append(bytes(row))
    return rows


def png(rows: list[bytes], width: int, height: int) -> bytes:
    """An 8-bit RGB PNG of the rows, deflated at the highest level. The row filters are fixed: "sub" (each
    byte less the one a pixel before) for every first row of a dither block and "up" (less the byte above)
    for the rows after it, which differ from the row above in few places."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    packer = zlib.compressobj(9)
    parts = []
    above = b""
    for index, row in enumerate(rows):
        if index % DITHER_BLOCK:
            line = b"\x02" + bytes([(a - b) & 255 for a, b in zip(row, above)])
        else:
            line = b"\x01" + row[:3] + bytes([(a - b) & 255 for a, b in zip(row[3:], row)])
        parts.append(packer.compress(line))
        above = row
    data = b"".join(parts) + packer.flush()
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"sRGB", b"\x00") + chunk(b"IDAT", data) + chunk(b"IEND", b""))


def load(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    return next(p for p in data["presets"] if p["wallpaper"]["motif"] == "lilac")["wallpaper"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--presets", type=Path, default=PRESETS_DIR / "presets.json")
    parser.add_argument("--variant", choices=("dark", "light"), required=True)
    parser.add_argument("--lock", action="store_true", help="the calmer picture of the lock screen")
    parser.add_argument("--size", default="3840x2160", help="WIDTHxHEIGHT (default: %(default)s)")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        width, height = (int(n) for n in args.size.split("x"))
    except ValueError:
        parser.error("--size is WIDTHxHEIGHT")
    if not (16 <= width <= 16384 and 9 <= height <= 16384):
        parser.error("--size is out of range")
    rows = render(load(args.presets), args.variant, width, height, args.lock)
    args.output.write_bytes(png(rows, width, height))
    return 0


if __name__ == "__main__":
    sys.exit(main())
