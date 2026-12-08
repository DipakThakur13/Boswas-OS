"""The icon a website publishes, for its web app (webicon.py), and where the web app keeps it (ADR-0074).

No network: a stand-in answers for the websites. The images are built here, and the PNG files this code makes
are read back with a small reader of its own (one IDAT, filter 0, which is what webicon writes).
"""

from __future__ import annotations

import os
import stat
import struct
import sys
import tempfile
import unittest
import urllib.error
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures as fx  # noqa: E402,F401  (import path)

from boswas_control_center import userfiles, webapps, webicon  # noqa: E402


def png(width: int, height: int, rgba=(10, 20, 30, 255)) -> bytes:
    return webicon._png_rgba(width, height, [bytes(rgba) * width for _ in range(height)])


def read_png(data: bytes) -> tuple[int, int, list[bytes]]:
    width, height = struct.unpack(">II", data[16:24])
    position, idat = 8, b""
    while position < len(data):
        length, = struct.unpack(">I", data[position:position + 4])
        tag = data[position + 4:position + 8]
        if tag == b"IDAT":
            idat += data[position + 8:position + 8 + length]
        position += 12 + length
    raw = zlib.decompress(idat)
    stride = 1 + width * 4
    return width, height, [raw[y * stride + 1:(y + 1) * stride] for y in range(height)]


def bitmap(width: int, height: int, bits: int, pixel, mask_row: bytes | None = None, alpha: int = 255) -> bytes:
    """A bottom-up BITMAPINFOHEADER image of an ICO: colour rows, then the AND mask."""
    stride = ((width * bits + 31) // 32) * 4
    mask_stride = ((width + 31) // 32) * 4
    header = struct.pack("<IiiHHIIiiII", 40, width, height * 2, 1, bits, 0, 0, 0, 0, 0, 0)
    b, g, r = pixel
    one = bytes((b, g, r, alpha)) if bits == 32 else bytes((b, g, r))
    row = (one * width).ljust(stride, b"\0")
    mask = (mask_row or b"").ljust(mask_stride, b"\0")[:mask_stride]
    return header + row * height + mask * height


def palette_bitmap(width: int, height: int, bits: int, colours: list[tuple[int, int, int]], index_at,
                   mask_row: bytes | None = None) -> bytes:
    """A bottom-up 1-, 4- or 8-bit BITMAPINFOHEADER image of an ICO: the palette (B, G, R, 0), the colour rows as
    palette indexes (``index_at(x, y)``, y counted from the bottom row), then the AND mask."""
    stride = ((width * bits + 31) // 32) * 4
    mask_stride = ((width + 31) // 32) * 4
    header = struct.pack("<IiiHHIIiiII", 40, width, height * 2, 1, bits, 0, 0, 0, 0, len(colours), 0)
    palette = b"".join(bytes((b, g, r, 0)) for r, g, b in colours)
    rows = b""
    for y in range(height):
        row = bytearray(stride)
        for x in range(width):
            shift = 8 - bits * (x % (8 // bits) + 1)
            row[x * bits // 8] |= index_at(x, y) << shift
        rows += bytes(row)
    mask = (mask_row or b"").ljust(mask_stride, b"\0")[:mask_stride]
    return header + palette + rows + mask * height


def ico(*images: tuple[int, bytes]) -> bytes:
    """An ICO file of (side, image data) entries."""
    directory, blobs = b"", b""
    offset = 6 + 16 * len(images)
    for side, blob in images:
        bits = 32 if blob.startswith(webicon.PNG_SIGNATURE) or len(blob) < 16 else struct.unpack("<H", blob[14:16])[0]
        directory += struct.pack("<BBBBHHII", side % 256, side % 256, 0, 0, 1, bits, len(blob), offset + len(blobs))
        blobs += blob
    return struct.pack("<HHH", 0, 1, len(images)) + directory + blobs


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><circle cx="24" cy="24" r="20" fill="#d93025"/></svg>'


class AddressesTest(unittest.TestCase):
    def test_only_https_on_public_hosts(self):
        self.assertEqual(webicon.checked("https://Mail.Example.com/i.png"), "https://mail.example.com/i.png")
        for bad in ("http://mail.example.com/i.png", "https://10.0.0.1/i.png", "https://localhost/i.png",
                    "https://u:p@example.com/i.png", "https://example.com:8443/i.png", "ftp://example.com/i.png",
                    "data:image/png;base64,AAAA", "", None):
            self.assertIsNone(webicon.checked(bad), bad)

    def test_a_redirect_elsewhere_is_refused(self):
        handler = webicon._Redirects()
        request = SimpleNamespace(full_url="https://mail.example.com/")
        for target in ("http://mail.example.com/", "https://192.168.0.1/admin", "https://intranet:8080/"):
            with self.assertRaises(urllib.error.HTTPError, msg=target):
                handler.redirect_request(request, None, 302, "Found", {}, target)


class PageTest(unittest.TestCase):
    def test_links_of_a_page(self):
        page = """<!doctype html><html><head>
            <link rel="manifest" href="/app.webmanifest">
            <link rel="icon" href="favicon-32.png" sizes="32x32" type="image/png">
            <link rel="shortcut icon" href="/favicon.ico">
            <link rel="apple-touch-icon" href="https://cdn.example.net/touch.png">
            <link rel="icon" href="data:image/png;base64,AAAA">
            <link rel="icon" href="http://insecure.example.com/i.png">
            <link rel="icon" href="/big.webp" sizes="512x512" type="image/webp">
            <link rel="icon" href="/logo.svg" type="image/svg+xml">
            <link rel="stylesheet" href="/site.css">
            </head><body><link rel="icon" href="/late.png"></body></html>"""
        manifest, icons = webicon.parse_page(page, "https://mail.example.com/inbox/")
        self.assertEqual(manifest, "https://mail.example.com/app.webmanifest")
        self.assertEqual([(i.url, i.side, i.found) for i in icons], [
            ("https://mail.example.com/inbox/favicon-32.png", 32, webicon.LINK),
            ("https://mail.example.com/favicon.ico", 0, webicon.LINK),
            ("https://cdn.example.net/touch.png", 0, webicon.TOUCH),
            ("https://mail.example.com/logo.svg", 1024, webicon.LINK),
            ("https://mail.example.com/late.png", 0, webicon.LINK),
        ])

    def test_base_and_broken_markup(self):
        manifest, icons = webicon.parse_page('<base href="https://static.example.org/m/"><link rel=icon href=i.png'
                                             ' sizes=64x64><link rel="manifest" href="<', "https://x.example.com/")
        self.assertEqual([i.url for i in icons], ["https://static.example.org/m/i.png"])
        self.assertIsNone(manifest)

    def test_manifest_icons(self):
        text = """{"name": "Mail", "icons": [
            {"src": "/i/192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/i/512-maskable.png", "sizes": "512x512", "purpose": "maskable"},
            {"src": "/i/512.png", "sizes": "512x512", "purpose": "any maskable"},
            {"src": "/i/mono.svg", "purpose": "monochrome", "type": "image/svg+xml"},
            {"src": "/i/256.webp", "sizes": "256x256", "type": "image/webp"},
            {"src": 7}, "junk", {"src": "http://example.com/i.png"}]}"""
        icons = webicon.manifest_icons(text, "https://mail.example.com/manifest.json")
        self.assertEqual([(i.url, i.side) for i in icons], [("https://mail.example.com/i/192.png", 192),
                                                            ("https://mail.example.com/i/512.png", 512)])
        self.assertEqual(webicon.manifest_icons("not json", "https://a.example.com/m"), [])
        self.assertEqual(webicon.manifest_icons('{"icons": {}}', "https://a.example.com/m"), [])

    def test_the_best_icons_first(self):
        icons = [webicon.Icon("https://a.example.com/fav.ico", 0, webicon.FAVICON),
                 webicon.Icon("https://a.example.com/16.png", 16, webicon.LINK),
                 webicon.Icon("https://a.example.com/touch.png", 180, webicon.TOUCH),
                 webicon.Icon("https://a.example.com/48.png", 48, webicon.MANIFEST),
                 webicon.Icon("https://a.example.com/512.png", 512, webicon.MANIFEST),
                 webicon.Icon("https://a.example.com/192.png", 192, webicon.MANIFEST),
                 webicon.Icon("https://a.example.com/192.png", 192, webicon.LINK)]
        self.assertEqual([i.url.rsplit("/", 1)[1] for i in webicon.ordered(icons)],
                         ["192.png", "512.png", "touch.png", "48.png", "16.png", "fav.ico"])


class ImagesTest(unittest.TestCase):
    def test_png_as_sent(self):
        data = png(64, 64)
        self.assertEqual(webicon.usable(data), ("png", data))
        for width, height in ((16, 16), (31, 31), (2048, 2048), (64, 200), (64, 31)):
            self.assertIsNone(webicon.usable(png(width, height)), (width, height))
        self.assertEqual(webicon.usable(png(32, 30))[0], "png", "PyPI's favicon is 32 by 30")
        self.assertIsNone(webicon.usable(webicon.PNG_SIGNATURE + b"\0" * 30))

    def test_the_largest_image_of_an_ico(self):
        small = bitmap(32, 32, 32, (0, 0, 255))
        large = png(64, 64, (1, 2, 3, 255))
        self.assertEqual(webicon.usable(ico((32, small), (64, large))), ("png", large))
        kind, data = webicon.usable(ico((16, bitmap(16, 16, 32, (0, 0, 0))), (32, small)))
        width, height, rows = read_png(data)
        self.assertEqual((kind, width, height), ("png", 32, 32))
        self.assertEqual(rows[0][:4], bytes((255, 0, 0, 255)), "BGRA becomes RGBA")
        self.assertIsNone(webicon.usable(ico((16, bitmap(16, 16, 32, (0, 0, 0))))), "16 pixels is too small")
        _w, _h, rows = read_png(webicon.ico_image(ico((32, bitmap(32, 30, 32, (0, 0, 0))))))
        self.assertEqual((_w, _h, len(rows)), (32, 30, 30), "a bitmap that is not square")

    def test_bitmaps_take_their_transparency_from_the_mask_when_they_have_no_alpha(self):
        # The left half of every row is masked out.
        data = webicon.ico_image(ico((32, bitmap(32, 32, 24, (0, 255, 0), mask_row=b"\xff\xff\x00\x00"))))
        _w, _h, rows = read_png(data)
        self.assertEqual(rows[5][:4], bytes((0, 255, 0, 0)))
        self.assertEqual(rows[5][-4:], bytes((0, 255, 0, 255)))
        data = webicon.ico_image(ico((32, bitmap(32, 32, 32, (9, 9, 9), alpha=0))))
        self.assertEqual(read_png(data)[2][0][3], 255, "32-bit without alpha and without mask is opaque")

    def test_bitmaps_are_turned_upright(self):
        blob = bytearray(bitmap(32, 32, 32, (0, 0, 0)))
        blob[40:44] = bytes((0, 0, 255, 255))         # the first stored row is the bottom one: red at its left
        _w, _h, rows = read_png(webicon.ico_image(ico((32, bytes(blob)))))
        self.assertEqual(rows[31][:4], bytes((255, 0, 0, 255)))
        self.assertEqual(rows[0][:4], bytes((0, 0, 0, 255)))

    def test_broken_icos(self):
        two = [(0, 0, 0), (255, 255, 255)]
        for data in (b"\0\0\1\0", b"\0\0\1\0\x05\0" + b"\0" * 16, ico((32, b"\0" * 12)),
                     ico((32, bitmap(32, 32, 16, (0, 0, 0)))), ico((32, bitmap(32, 32, 32, (0, 0, 0))[:60])),
                     ico((32, palette_bitmap(32, 32, 8, two, lambda x, y: 0)[:500])),          # cut off in its palette
                     ico((32, palette_bitmap(32, 32, 4, two, lambda x, y: 7)))):              # beyond its palette
            self.assertIsNone(webicon.usable(data))

    def test_palette_bitmaps(self):
        # Older favicons keep 256, 16 or 2 colours in a palette; the AND mask says what is transparent.
        colours = [(0, 0, 0), (217, 48, 37), (0, 120, 212), (255, 255, 255)]
        for bits in (8, 4):
            data = webicon.ico_image(ico((32, palette_bitmap(32, 32, bits, colours, lambda x, y: 1 if x < 16 else 2,
                                                             mask_row=b"\x00\x00\x00\x01"))))
            width, height, rows = read_png(data)
            self.assertEqual((width, height), (32, 32))
            self.assertEqual(rows[0][:4], bytes((217, 48, 37, 255)), f"{bits}-bit: the left half")
            self.assertEqual(rows[0][4 * 20:4 * 21], bytes((0, 120, 212, 255)))
            self.assertEqual(rows[0][-4:], bytes((0, 120, 212, 0)), "the last pixel is masked out")
        # 1 bit: a 2-colour checkerboard, stored bottom row first.
        data = webicon.ico_image(ico((32, palette_bitmap(32, 32, 1, [(255, 255, 255), (0, 0, 0)],
                                                         lambda x, y: (x + y) % 2))))
        _w, _h, rows = read_png(data)
        self.assertEqual(rows[31][:8], bytes((255, 255, 255, 255, 0, 0, 0, 255)), "the bottom row, stored first")

    def test_small_icons_only_when_asked_for(self):
        sixteen = ico((16, bitmap(16, 16, 32, (0, 120, 212))))
        self.assertIsNone(webicon.usable(sixteen))
        self.assertEqual(read_png(webicon.usable(sixteen, webicon.SMALL_SIDE)[1])[:2], (16, 16))
        self.assertIsNone(webicon.usable(png(8, 8), webicon.SMALL_SIDE), "never smaller than 16")

    def test_svg_that_refers_to_nothing_outside(self):
        self.assertEqual(webicon.usable(SVG), ("svg", SVG))
        self.assertEqual(webicon.usable(b'<?xml version="1.0"?>' + SVG)[0], "svg")
        for bad in (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
                    b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://t.example.com/p.png"/></svg>',
                    b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:x="http://www.w3.org/1999/xlink">'
                    b'<use x:href="file:///etc/passwd"/></svg>',
                    b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]><svg>&a;</svg>',
                    b'<svg xmlns="http://www.w3.org/2000/svg"><rect style="fill:url(https://t.example.com/x)"/></svg>',
                    b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
                    b"<svg><unclosed></svg>", b'<?xml version="1.0"?><html/>', b"\xff\xfe<svg/>"):
            self.assertIsNone(webicon.usable(bad), bad)
        inner = b'<svg xmlns="http://www.w3.org/2000/svg"><use href="#a"/><rect id="a" fill="url(#g)"/></svg>'
        self.assertEqual(webicon.usable(inner)[0], "svg")

    def test_other_formats_are_passed_over(self):
        for data in (b"\xff\xd8\xff\xe0JFIF", b"GIF89a", b"RIFF\0\0\0\0WEBPVP8 ", b"<!doctype html><title>x</title>",
                     png(64, 64) + b"\0" * webicon.IMAGE_MAX):
            self.assertIsNone(webicon.usable(data))


class Site:
    """A stand-in for the network: answers by address; records what was asked for."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.asked: list[str] = []

    def __call__(self, url, limit, timeout):
        self.asked.append(url)
        assert url.startswith("https://") and timeout > 0
        answer = self.answers.get(url)
        if answer is None:
            return None
        final, kind, body = answer
        return webicon.Answer(final, kind, body) if len(body) <= limit else None


class FindIconTest(unittest.TestCase):
    def test_the_manifest_icon_of_a_page(self):
        site = Site({
            "https://mail.example.com/": ("https://mail.example.com/u/0/", "text/html",
                                          b'<link rel="manifest" href="/m.json"><link rel="icon" href="/f.png">'),
            "https://mail.example.com/m.json": ("https://mail.example.com/m.json", "application/manifest+json",
                                                b'{"icons": [{"src": "https://cdn.example.net/256.png", '
                                                b'"sizes": "256x256", "type": "image/png"}]}'),
            "https://cdn.example.net/256.png": ("https://cdn.example.net/256.png", "image/png", png(256, 256)),
        })
        self.assertEqual(webicon.find_icon("https://mail.example.com/", get=site), ("png", png(256, 256)))
        self.assertEqual(site.asked, ["https://mail.example.com/", "https://mail.example.com/m.json",
                                      "https://cdn.example.net/256.png"])

    def test_a_sign_in_page_elsewhere_gives_only_the_web_apps_own_favicon(self):
        # Outlook's address leads to Microsoft's sign-in page: its icons are not Outlook's.
        site = Site({
            "https://outlook.example.com/mail/": ("https://login.example.net/signin", "text/html",
                                                  b'<link rel="icon" href="/signin.png" sizes="256x256">'),
            "https://outlook.example.com/favicon.ico": ("https://outlook.example.com/favicon.ico", "image/x-icon",
                                                        ico((32, bitmap(32, 32, 32, (0, 120, 212))))),
        })
        kind, data = webicon.find_icon("https://outlook.example.com/mail/", get=site)
        self.assertEqual((kind, read_png(data)[:2]), ("png", (32, 32)))
        self.assertEqual(site.asked, ["https://outlook.example.com/mail/", "https://outlook.example.com/favicon.ico"])

    def test_unusable_answers_are_passed_over(self):
        site = Site({
            "https://docs.example.com/": ("https://docs.example.com/", "text/html",
                                          b'<link rel="apple-touch-icon" href="/t.png">'
                                          b'<link rel="icon" href="/i.svg" type="image/svg+xml">'),
            "https://docs.example.com/t.png": ("https://docs.example.com/t.png", "text/html", b"<html>not found</html>"),
            "https://docs.example.com/i.svg": ("https://docs.example.com/i.svg", "image/svg+xml", SVG),
        })
        self.assertEqual(webicon.find_icon("https://docs.example.com/", get=site), ("svg", SVG))

    def test_nothing_to_use(self):
        site = Site({})
        self.assertIsNone(webicon.find_icon("https://offline.example.com/", get=site))
        self.assertEqual(site.asked, ["https://offline.example.com/", "https://offline.example.com/favicon.ico",
                                      "https://icons.duckduckgo.com/ip3/offline.example.com.ico"])
        self.assertIsNone(webicon.find_icon("http://plain.example.com/", get=site))
        self.assertEqual(len(site.asked), 3, "an address web apps do not use is not asked for")

    def test_duckduckgo_only_when_the_site_gives_nothing_usable(self):
        # Word (web) on the Dell G15 5520 (3.0~alpha1): the page went to a sign-in on another host and the
        # site's own favicon could not be used; the web app kept the Boswas icon.
        service = "https://icons.duckduckgo.com/ip3/www.office.example.com.ico"
        site = Site({
            "https://www.office.example.com/launch/word": ("https://login.example.com/", "text/html",
                                                           b'<link rel="icon" href="/login.png" sizes="256x256">'),
            "https://www.office.example.com/favicon.ico": ("https://www.office.example.com/favicon.ico",
                                                           "image/x-icon", b"GIF89a not an icon"),
            service: (service, "image/x-icon", ico((64, bitmap(64, 64, 32, (43, 87, 154))))),
        })
        kind, data = webicon.find_icon("https://www.office.example.com/launch/word", get=site)
        self.assertEqual((kind, read_png(data)[:2]), ("png", (64, 64)))
        self.assertEqual(site.asked[-1], service, "asked last")
        # The site's own icon, when it has one, and DuckDuckGo is never asked.
        site = Site({"https://docs.example.com/favicon.ico": ("https://docs.example.com/favicon.ico", "image/x-icon",
                                                              ico((32, bitmap(32, 32, 32, (1, 2, 3)))))})
        self.assertIsNotNone(webicon.find_icon("https://docs.example.com/", get=site))
        self.assertNotIn("https://icons.duckduckgo.com/ip3/docs.example.com.ico", site.asked)

    def test_a_small_icon_rather_than_none(self):
        sixteen = ico((16, bitmap(16, 16, 32, (0, 120, 212))))
        site = Site({"https://tiny.example.com/favicon.ico": ("https://tiny.example.com/favicon.ico", "image/x-icon",
                                                              sixteen)})
        kind, data = webicon.find_icon("https://tiny.example.com/", get=site)
        self.assertEqual((kind, read_png(data)[:2]), ("png", (16, 16)))
        self.assertIn("https://icons.duckduckgo.com/ip3/tiny.example.com.ico", site.asked,
                      "a larger one was looked for first")

    def test_requests_say_they_come_from_firefox(self):
        sent = []

        class Opener:
            def open(self, request, timeout):
                sent.append(request)
                raise urllib.error.URLError("offline")
        with mock.patch.object(webicon.urllib.request, "build_opener", lambda *_handlers: Opener()):
            self.assertIsNone(webicon.fetch("https://mail.example.com/", 100, 5.0))
        headers = dict(sent[0].header_items())
        self.assertIn("Firefox/", headers["User-agent"])
        self.assertNotIn("webp", headers["Accept"])
        self.assertIn("image/x-icon", headers["Accept"])

    def test_the_search_stops_at_its_deadline(self):
        now = [0.0]
        page = b"".join(b'<link rel="icon" href="/%d.png" sizes="128x128">' % n for n in range(20))
        answers = {"https://slow.example.com/": ("https://slow.example.com/", "text/html", page)}

        def slow(url, limit, timeout):
            now[0] += 6.0
            return Site(answers)(url, limit, timeout)
        self.assertIsNone(webicon.find_icon("https://slow.example.com/", get=slow, clock=lambda: now[0]))
        self.assertLessEqual(now[0], webicon.DEADLINE + 6.0)

    def test_at_most_eight_icon_files(self):
        page = b"".join(b'<link rel="icon" href="/%d.png" sizes="128x128">' % n for n in range(20))
        site = Site({"https://many.example.com/": ("https://many.example.com/", "text/html", page)})
        self.assertIsNone(webicon.find_icon("https://many.example.com/", get=site))
        self.assertEqual(len(site.asked), 1 + webicon.MAX_TRIES)


class WebAppIconFilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.environ = {"HOME": str(self.home)}
        self.entry = self.home / ".local/share/applications/com.boswas.WebApp.gmail.desktop"
        self.icons = self.home / ".local/share/boswas/web-app-icons"

    def test_the_icon_is_kept_and_named_by_the_entry(self):
        app = userfiles.install_web_app(self.environ, "gmail", "Gmail", "https://mail.google.com/", ("png", png(64, 64)))
        icon = self.icons / "gmail.png"
        self.assertEqual(app.icon, str(icon))
        self.assertEqual(icon.read_bytes(), png(64, 64))
        self.assertEqual(stat.S_IMODE(icon.stat().st_mode), 0o644)
        self.assertIn(f"Icon={icon}\n", self.entry.read_text())
        self.assertEqual([a.icon for a in userfiles.list_web_apps(self.environ)], [str(icon)])
        userfiles.remove_web_app(self.environ, "gmail")
        self.assertFalse(icon.exists())
        self.assertFalse(self.entry.exists())

    def test_without_an_icon_the_boswas_icon(self):
        for icon in (None, ("gif", b"GIF89a"), ("png", "text"), ("png",)):
            app = userfiles.install_web_app(self.environ, "gmail", "Gmail", "https://mail.google.com/", icon)
            self.assertEqual(app.icon, webapps.ICON, icon)
            self.assertIn("Icon=boswas-web-app\n", self.entry.read_text())
            userfiles.remove_web_app(self.environ, "gmail")

    def test_a_linked_icon_folder_is_not_written_through(self):
        elsewhere = Path(self.tmp.name) / "elsewhere"
        elsewhere.mkdir()
        (self.home / ".local/share/boswas").mkdir(parents=True)
        self.icons.symlink_to(elsewhere)
        app = userfiles.install_web_app(self.environ, "gmail", "Gmail", "https://mail.google.com/", ("svg", SVG))
        self.assertEqual(app.icon, webapps.ICON, "installed all the same, with the Boswas icon")
        self.assertEqual(os.listdir(elsewhere), [])
        self.assertTrue(self.entry.exists())

    def test_a_new_icon_replaces_the_other_kind(self):
        userfiles.install_web_app(self.environ, "gmail", "Gmail", "https://mail.google.com/", ("png", png(64, 64)))
        self.entry.unlink()
        userfiles.install_web_app(self.environ, "gmail", "Gmail", "https://mail.google.com/", ("svg", SVG))
        self.assertEqual(sorted(os.listdir(self.icons)), ["gmail.svg"])

    def test_the_entry_holds_only_icons_it_can(self):
        self.assertEqual(webapps.check_icon("boswas-web-app"), "boswas-web-app")
        self.assertEqual(webapps.check_icon("/home/a/.local/share/boswas/web-app-icons/x.svg"),
                         "/home/a/.local/share/boswas/web-app-icons/x.svg")
        for bad in ("relative.png", "/a/x.gif", "/a/b\n[Desktop Action x].png", '/a/"x".png', "/a/$x.png",
                    "/a/x%.png", "/a/x\\.png", "other-icon"):
            with self.assertRaises(ValueError, msg=bad):
                webapps.check_icon(bad)
        text = webapps.desktop_entry("x", "X", "https://x.example.com/", "/h/p", "/h/icons/x.png")
        self.assertIn("Icon=/h/icons/x.png\n", text)
        self.assertEqual(webapps.parse_entry("x", text).icon, "/h/icons/x.png")
        self.assertEqual(webapps.parse_entry("x", text.replace("/h/icons/x.png", "/h/x.gif")).icon, webapps.ICON)


if __name__ == "__main__":
    unittest.main()
