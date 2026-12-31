"""The Lilac wallpaper as it is computed (tools/lilac_wallpaper.py): the mark's two arches as light,
added up in floating point and dithered when it is rounded to 8 bits."""

import copy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

import support

TOOL = support.PRESETS_DIR / "tools" / "lilac_wallpaper.py"
lilac = support.load_module("lilac_wallpaper", TOOL)
WIDTH, HEIGHT = 384, 216                      # a tenth of the canvas: 10 canvas pixels to one of these


def wallpaper() -> dict:
    return copy.deepcopy(support.presets()[0]["wallpaper"])


def picture(variant: str, lock: bool = False, wp: dict | None = None, size=(WIDTH, HEIGHT)) -> list[bytes]:
    return lilac.render(wp or wallpaper(), variant, size[0], size[1], lock)


def pixel(rows: list[bytes], x: int, y: int) -> tuple[int, int, int]:
    return tuple(rows[y][3 * x:3 * x + 3])


def rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def crest(wp: dict, which: str, x: int, lock: bool = False) -> float:
    """The row (of the small picture) where the crest of an arch is in column x."""
    back_left, front_left, base, k = lilac.layout(wp, lock)
    left = back_left if which == "back" else front_left
    arch = lilac.Arch(left, base, k, [(x + 0.5) * lilac.W / WIDTH], (wp["shape"]["rise"], wp["shape"]["fall"]))
    return arch.crest[0] * WIDTH / lilac.W - 0.5


def decode(png: bytes) -> tuple[int, int, list[bytes], list[int]]:
    """Width, height, rows and row filters of an 8-bit RGB PNG whose rows use the filters none, sub and up."""
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    pos, chunks = 8, []
    while pos < len(png):
        length, kind = struct.unpack(">I4s", png[pos:pos + 8])
        body = png[pos + 8:pos + 8 + length]
        assert struct.unpack(">I", png[pos + 8 + length:pos + 12 + length])[0] == zlib.crc32(kind + body) & 0xFFFFFFFF
        chunks.append((kind, body))
        pos += 12 + length
    width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", chunks[0][1])
    assert (chunks[0][0], depth, colour, interlace) == (b"IHDR", 8, 2, 0)
    raw = zlib.decompress(b"".join(body for kind, body in chunks if kind == b"IDAT"))
    stride = width * 3 + 1
    rows, filters, above = [], [], bytes(width * 3)
    for index in range(height):
        line = raw[index * stride:(index + 1) * stride]
        row = bytearray(line[1:])
        if line[0] == 1:
            for i in range(3, len(row)):
                row[i] = (row[i] + row[i - 3]) & 255
        elif line[0] == 2:
            row = bytearray((a + b) & 255 for a, b in zip(row, above))
        else:
            assert line[0] == 0, line[0]
        filters.append(line[0])
        rows.append(bytes(row))
        above = bytes(row)
    return width, height, rows, filters


class TheArch(unittest.TestCase):
    def test_it_is_the_marks_arch(self):
        mark = support.load_module("build_mark", support.REPO / "desktop" / "branding" / "tools" / "build_mark.py")
        self.assertEqual((lilac.ARCH_SPAN, lilac.ARCH_STEP), (mark.SPAN, mark.STEP))
        self.assertEqual((lilac.ARCH_OUTER, lilac.ARCH_LIFT), (mark.FULL["outer"], mark.FULL["lift"]))
        generator = support.load_module("build_presets", support.PRESETS_DIR / "tools" / "build_presets.py")
        self.assertEqual(generator.LILAC.ARCH_OUTER, lilac.ARCH_OUTER)

    def test_it_leans_to_the_right(self):
        t, x, y = lilac.crown()
        self.assertTrue(0.55 <= x / lilac.ARCH_SPAN <= 0.6, "the crown is right of the middle")
        self.assertGreater(y, 6 * lilac.ARCH_LIFT)
        self.assertGreater(lilac.ARCH_LIFT, 0, "the right foot stands higher")

    def test_the_arches_are_cut_by_the_pictures_edges(self):
        wp = wallpaper()
        back_left, front_left, base, k = lilac.layout(wp)
        _, crown_x, crown_y = lilac.crown()
        self.assertLess(back_left, 0, "the back arch's left foot is left of the picture")
        self.assertGreater(base, lilac.H + 1000, "the feet are far below it")
        self.assertGreater(front_left + lilac.ARCH_SPAN * k, lilac.W + 1000, "the front arch leaves it on the right")
        # Both crowns are in the upper half, the back one in the right half of the picture, the front one
        # at its right edge or beyond.
        self.assertTrue(0 < base - crown_y * k < lilac.H / 2)
        self.assertTrue(lilac.W / 2 < back_left + crown_x * k < lilac.W)
        self.assertGreater(front_left + crown_x * k, lilac.W * 0.9)


class ThePicture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wp = wallpaper()
        cls.dark = picture("dark")
        cls.light = picture("light")

    def test_the_same_bytes_every_time(self):
        self.assertEqual(picture("dark"), self.dark)
        self.assertEqual(len(self.dark), HEIGHT)
        self.assertEqual({len(row) for row in self.dark}, {WIDTH * 3})

    def test_the_upper_left_is_the_ground_and_nothing_else(self):
        """Obsidian and Frost White, to the bit: the desktop's icons stand on a plain ground."""
        for rows, variant in ((self.dark, "dark"), (self.light, "light")):
            ground = rgb(self.wp[variant]["ground"])
            self.assertIn(ground, ((0x0C, 0x0C, 0x0E), (0xFA, 0xF9, 0xFC)))
            for y in range(0, HEIGHT // 3):
                for x in range(0, WIDTH // 8):
                    self.assertEqual(pixel(rows, x, y), ground, (variant, x, y))

    def test_it_is_calm_at_the_left_and_at_the_foot(self):
        """Where the icons are (the left eighth) and where the taskbar is (the lowest twelfth), the picture
        stays within a few levels of what is beside it: no line there is bright."""
        for rows, variant, limit in ((self.dark, "dark", 14), (self.light, "light", 14)):
            ground = rgb(self.wp[variant]["ground"])
            for y in range(HEIGHT):
                for x in range(WIDTH // 8):
                    self.assertLessEqual(max(abs(a - b) for a, b in zip(pixel(rows, x, y), ground)), limit,
                                         (variant, x, y))
            for y in range(HEIGHT - HEIGHT // 12, HEIGHT):
                for x in range(1, WIDTH):
                    step = max(abs(a - b) for a, b in zip(pixel(rows, x, y), pixel(rows, x - 1, y)))
                    self.assertLessEqual(step, limit, (variant, x, y))

    def test_each_arch_is_a_line_of_light_with_a_fainter_light_under_it(self):
        depth = self.wp["shape"]["depth"] * WIDTH / lilac.W
        for which, x in (("back", int(WIDTH * 0.55)), ("front", int(WIDTH * 0.93))):
            row = round(crest(self.wp, which, x))
            with self.subTest(arch=which):
                def light(y: int) -> int:
                    return sum(pixel(self.dark, x, y))
                # The brightest place of the column is the crest.
                column = [light(y) for y in range(HEIGHT)]
                self.assertLessEqual(abs(column.index(max(column)) - row), 1)
                # Over the crest there is less light than under it, and under it the light falls off inwards.
                self.assertLess(light(row - 4), light(row + 4))
                self.assertGreater(light(row + 4), light(row + 4 + int(depth * 0.5)))
                self.assertGreater(light(row), light(row + 4) + 20, "the line stands out from the light under it")

    def test_nothing_of_an_arch_is_left_beyond_its_depth(self):
        """No filled body: further inside an arch than its light reaches, the picture is the ground and the
        glow alone, to the bit."""
        without = wallpaper()
        for name in ("back", "front"):
            for key in ("band_opacity", "line_opacity", "halo_opacity"):
                without["dark"][name][key] = 0.0
        plain = picture("dark", wp=without)
        depth = self.wp["shape"]["depth"] * WIDTH / lilac.W
        x = int(WIDTH * 0.5)
        deep = int(crest(self.wp, "back", x) + depth * 1.6)       # the crest leans there: 1.6 depths down is beyond
        self.assertLess(deep, HEIGHT - 2)
        self.assertLess(crest(self.wp, "back", x), HEIGHT)
        for y in range(deep, HEIGHT):
            self.assertEqual(pixel(self.dark, x, y), pixel(plain, x, y), y)
        # And over the crests there is the glow alone too, from a little way off.
        halo = self.wp["shape"]["halo"] * WIDTH / lilac.W
        for y in range(0, int(crest(self.wp, "back", int(WIDTH * 0.6)) - halo - 2)):
            self.assertEqual(pixel(self.dark, int(WIDTH * 0.6), y), pixel(plain, int(WIDTH * 0.6), y), y)

    def test_the_back_arch_goes_out_under_the_front_one(self):
        x = int(WIDTH * 0.97)
        back_row, front_row = round(crest(self.wp, "back", x)), round(crest(self.wp, "front", x))
        self.assertGreater(back_row, front_row + 10, "there the back crest lies under the front arch")
        self.assertLess(back_row, HEIGHT - 3)
        # There the picture is what it is without the back arch, to the bit.
        without = wallpaper()
        for key in ("band_opacity", "line_opacity", "halo_opacity"):
            without["dark"]["back"][key] = 0.0
        alone = picture("dark", wp=without)
        for y in range(back_row - 3, back_row + 4):
            self.assertEqual(pixel(self.dark, x, y), pixel(alone, x, y), y)
        # Further left, before the front arch, the back arch's line is there.
        x = int(WIDTH * 0.6)
        row = round(crest(self.wp, "back", x))
        self.assertGreater(sum(pixel(self.dark, x, row)), sum(pixel(alone, x, row)) + 20)

    def test_on_light_the_crest_lines_are_deeper_than_the_mist(self):
        x = int(WIDTH * 0.93)
        row = round(crest(self.wp, "front", x))
        line, under, over = (pixel(self.light, x, y)[1] for y in (row, row + 6, row - 6))
        self.assertLess(line, under - 8, "the line is seen in the mist under it")
        self.assertLess(under, over, "the mist is under the crest")
        ground = rgb(self.wp["light"]["ground"])
        self.assertTrue(all(max(row_bytes) <= 255 and min(row_bytes) >= 140 for row_bytes in self.light),
                        "a light picture throughout")
        self.assertEqual(pixel(self.light, 0, 0), ground)

    def test_the_lock_screens_picture_is_lower_and_fainter(self):
        lock = picture("dark", lock=True)
        x = int(WIDTH * 0.6)
        self.assertGreater(crest(self.wp, "back", x, lock=True), crest(self.wp, "back", x) + 10)
        self.assertLess(max(sum(pixel(lock, x, y)) for y in range(HEIGHT)),
                        max(sum(pixel(self.dark, x, y)) for y in range(HEIGHT)))


class TheDither(unittest.TestCase):
    def test_every_threshold_once_in_blocks_of_two(self):
        rows = lilac.dither_rows(96)
        side, block = lilac.DITHER_SIDE, lilac.DITHER_BLOCK
        self.assertEqual((side, block, len(rows)), (16, 2, 32))
        self.assertTrue(all(len(row) == 96 for row in rows))
        tile = [row[:side * block] for row in rows]
        values = sorted(value for row in tile for value in row)
        self.assertEqual(values, sorted([(n + 0.5) / 256 for n in range(256)] * 4))
        for y in range(0, 32, 2):
            self.assertEqual(rows[y], rows[y + 1])
            self.assertTrue(all(rows[y][x] == rows[y][x + 1] for x in range(0, 96, 2)))
        self.assertEqual(rows[0][:32], rows[0][32:64], "the table repeats across")

    def test_a_slow_gradient_is_scattered_not_stepped(self):
        """Where the glow rises by a level over many pixels, neighbours differ by one level at most, and the
        step from a level to the next is taken back and forth many times instead of once."""
        wp = wallpaper()
        for name in ("back", "front"):
            for key in ("band_opacity", "line_opacity", "halo_opacity"):
                wp["dark"][name][key] = 0.0
        size = (1536, 864)
        rows = lilac.render(wp, "dark", *size)
        y = int(size[1] * 0.1)
        blue = [rows[y][3 * x + 2] for x in range(size[0] // 2, size[0], lilac.DITHER_BLOCK)]
        self.assertGreater(max(blue) - min(blue), 4, "the glow rises along this row")
        steps = [b - a for a, b in zip(blue, blue[1:])]
        self.assertLessEqual(max(abs(step) for step in steps), 1)
        ups, downs = steps.count(1), steps.count(-1)
        self.assertGreater(downs, 20, "scattered: the value goes back too")
        self.assertGreater(ups, downs)
        # The mean of a stretch is the value itself, between two levels: not a level.
        stretch = blue[:64]
        mean = sum(stretch) / len(stretch)
        self.assertGreater(min(mean - int(mean), int(mean) + 1 - mean), 0.02)

    def test_the_ground_alone_is_not_dithered(self):
        """A value that is a level already stays that level: the thresholds are all under 1."""
        rows = picture("dark")
        self.assertEqual(set(rows[0][0:3 * 16]), {0x0C, 0x0E})


class ThePng(unittest.TestCase):
    def test_the_tool_writes_the_picture_it_computes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for extra, lock in ((), False), (("--lock",), True):
                out = Path(tmp) / "out.png"
                result = subprocess.run([sys.executable, "-B", str(TOOL), "--variant", "light", "--size",
                                         f"{WIDTH}x{HEIGHT}", "-o", str(out), *extra], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                width, height, rows, filters = decode(out.read_bytes())
                self.assertEqual((width, height), (WIDTH, HEIGHT))
                self.assertEqual(rows, picture("light", lock=lock))
                self.assertEqual(filters, [1, 2] * (HEIGHT // 2))
                self.assertEqual(out.read_bytes(), lilac.png(rows, WIDTH, HEIGHT), "the same file every time")

    def test_it_refuses_what_it_cannot_draw(self):
        for arguments in (["--variant", "dark", "--size", "wide", "-o", "/dev/null"],
                          ["--variant", "dark", "--size", "2x2", "-o", "/dev/null"],
                          ["--variant", "dusk", "-o", "/dev/null"]):
            result = subprocess.run([sys.executable, "-B", str(TOOL), *arguments], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, arguments)

    def test_only_what_is_the_same_on_every_machine(self):
        """No library function of floating point (their last bit differs between machines and would move a
        dithered pixel): the tool does not import math and takes its square root itself."""
        text = TOOL.read_text(encoding="utf-8")
        self.assertNotIn("import math", text)
        self.assertNotIn("random", text)
        self.assertNotRegex(text, r"\*\* *0?\.\d")
        self.assertAlmostEqual(lilac._sqrt(2.0), 1.4142135623730951, places=15)


class TheSketch(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rsvg-convert"), "rsvg-convert not installed")
    def test_the_sketch_shows_the_picture(self):
        """The SVG sources of Lilac (for the preview) and the computed picture are the same picture: at a
        tenth of the size they differ by about a level on average."""
        inline = support.load_module("inline_svg", support.INLINE_SVG)
        repack = support.load_module("repack_png", support.PRESETS_DIR / "tools" / "repack_png.py")
        folder = support.PRESETS_DIR / "wallpapers" / "Boswas-Lilac"
        with tempfile.TemporaryDirectory() as tmp:
            for name, variant, lock in (("dark.svg", "dark", False), ("light.svg", "light", False),
                                        ("lock.svg", "dark", True)):
                with self.subTest(file=name):
                    flat, out = Path(tmp) / "flat.svg", Path(tmp) / "out.png"
                    ET.ElementTree(inline.inline(folder / name)).write(flat, encoding="unicode")
                    subprocess.run(["rsvg-convert", "--width", str(WIDTH), "--height", str(HEIGHT), str(flat),
                                    "-o", str(out)], check=True, capture_output=True)
                    chunks = dict(repack.chunks(out.read_bytes()))
                    _, _, depth, colour, _, _, _ = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
                    self.assertEqual(depth, 8)
                    size = {2: 3, 6: 4}[colour]
                    raw = zlib.decompress(b"".join(body for kind, body in repack.chunks(out.read_bytes())
                                                   if kind == b"IDAT"))
                    sketch = unfilter(raw, WIDTH, HEIGHT, size)
                    rows = picture(variant, lock)
                    total = 0
                    for y in range(HEIGHT):
                        for x in range(WIDTH):
                            total += sum(abs(a - b) for a, b in zip(sketch[y][size * x:size * x + 3],
                                                                    rows[y][3 * x:3 * x + 3]))
                    self.assertLess(total / (WIDTH * HEIGHT * 3), 1.5)


def unfilter(raw: bytes, width: int, height: int, size: int) -> list[bytes]:
    """The rows of a PNG's image data (8 bits a channel, `size` bytes a pixel), every filter."""
    stride = width * size
    rows, above = [], bytes(stride)
    for index in range(height):
        kind = raw[index * (stride + 1)]
        row = bytearray(raw[index * (stride + 1) + 1:(index + 1) * (stride + 1)])
        for i in range(stride):
            left = row[i - size] if i >= size else 0
            up = above[i]
            corner = above[i - size] if i >= size else 0
            if kind == 1:
                row[i] = (row[i] + left) & 255
            elif kind == 2:
                row[i] = (row[i] + up) & 255
            elif kind == 3:
                row[i] = (row[i] + (left + up) // 2) & 255
            elif kind == 4:
                p = left + up - corner
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
                row[i] = (row[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else corner)) & 255
        rows.append(bytes(row))
        above = bytes(row)
    return rows


if __name__ == "__main__":
    unittest.main()
