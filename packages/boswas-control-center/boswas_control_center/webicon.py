"""A web app's icon: the one the website publishes, asked for when the user installs the web app (no Qt).

Boswas OS ships no company's logo (ADR-0067). When the user installs a web app, Control Center asks the website
for the icon it gives browsers, as a browser does when it installs a site as an app (ADR-0074):

1. the page at the web app's address (HTML, at most 1 MiB): the icons of its web app manifest
   (<link rel="manifest">, JSON, at most 256 KiB; those whose "purpose" includes "any"), its
   <link rel="apple-touch-icon"> and its <link rel="icon">, the ones of about 256 pixels first;
2. /favicon.ico of the web app's host;
3. only when none of these could be used: DuckDuckGo's icon service for the web app's host
   (https://icons.duckduckgo.com/ip3/HOST.ico), the search engine Boswas OS uses by default. It learns the host
   name and nothing else (no cookie). Large sites often keep their own icons behind a sign-in redirect or a
   bot check (Microsoft 365 on the Dell G15 5520, 3.0~alpha1, kept the Boswas icon).

The page counts only while the address did not lead to another host: a sign-in page on another host (Outlook's
leads to Microsoft's sign-in) shows that host's icon, not the web app's, and then only the web app's own
/favicon.ico is asked for. Every address is https on port 443 of a public-looking host name, as
webapps.check_url() allows, redirects included (at most 5); nothing is sent but the request (no cookie, no
sign-in); the request says it comes from Firefox, the browser Boswas OS ships, because such sites turn away
clients they do not know. Each answer has a size limit and at most 10 seconds, and the search stops after 20
seconds. Without a network, or without an icon this code can use, the web app keeps the Boswas web-app icon.

What is kept is a PNG or SVG file of 32 to 1024 pixels on its longer side, at least half of that on the other
(16 to 31 pixels only when no larger one could be used: a small icon drawn larger beats none): a PNG as the
site sent it (after its header was read); of an ICO its largest image, a PNG inside it as it is and a 32-,
24-, 8-, 4- or 1-bit bitmap converted to PNG here; an SVG that parses as XML with an <svg> root and holds no
document type, script, foreign object, style import or reference outside itself (other than inline images).
JPEG, GIF and WebP icons are passed over. The shell and Control Center draw the file as any other icon.
"""

from __future__ import annotations

import html.parser
import http.client
import json
import re
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass
from xml.etree import ElementTree

from . import webapps

PAGE_MAX = 1 << 20
MANIFEST_MAX = 256 << 10
IMAGE_MAX = 1 << 20
TIMEOUT = 10.0
DEADLINE = 20.0
MAX_REDIRECTS = 5
MAX_TRIES = 8                     # icon files asked for, at most
MIN_SIDE, MAX_SIDE = 32, 1024
SMALL_SIDE = 16                   # the smallest icon kept, when no icon of MIN_SIDE or more can be used
WANT = 256                        # the side preferred: Start and the taskbar draw it smaller, sharp
# Firefox ESR's own, as Boswas OS ships it: sites behind bot checks refuse clients they do not know.
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
# Pages, manifests and the image formats this code reads; no WebP or AVIF, which it cannot use.
ACCEPT = ("text/html,application/xhtml+xml,application/manifest+json,application/json;q=0.9,"
          "image/png,image/svg+xml,image/x-icon,image/vnd.microsoft.icon;q=0.9,*/*;q=0.5")
ICON_SERVICE = "https://icons.duckduckgo.com/ip3/{host}.ico"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
IMAGE_TYPES = ("image/png", "image/svg+xml", "image/x-icon", "image/vnd.microsoft.icon", "image/ico")

# Where an icon was found: the manifest's first, then Apple's touch icon, then the page's icons, /favicon.ico,
# and DuckDuckGo's icon service last.
MANIFEST, TOUCH, LINK, FAVICON, SERVICE = 0, 1, 2, 3, 4


@dataclass(frozen=True)
class Icon:
    url: str
    side: int                     # the largest side it says it has (0: not said; an SVG "any": 1024)
    found: int                    # MANIFEST, TOUCH, LINK or FAVICON


@dataclass(frozen=True)
class Answer:
    url: str                      # the address that answered, after redirects
    type: str                     # its Content-Type, without parameters, in lower case
    body: bytes


def checked(url: str) -> str | None:
    """``url`` as webapps.check_url() gives it, or None: https, port 443, a public-looking host, no user name."""
    if not isinstance(url, str) or not url.lower().startswith("https://"):
        return None
    try:
        return webapps.check_url(url)
    except ValueError:
        return None


def host_of(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").lower()


def _absolute(base: str, reference: str) -> str | None:
    reference = (reference or "").strip()
    if not reference or reference.lower().startswith(("data:", "javascript:", "blob:")):
        return None
    return checked(urllib.parse.urljoin(base, reference))


def _side(sizes: str, mime: str = "") -> int:
    best = 0
    for token in (sizes or "").lower().split():
        if token == "any":
            best = max(best, MAX_SIDE)
        match = re.fullmatch(r"(\d{1,4})x(\d{1,4})", token)
        if match:
            best = max(best, min(int(match[1]), int(match[2])))
    if not best and mime == "image/svg+xml":
        best = MAX_SIDE
    return best


class _Links(html.parser.HTMLParser):
    """The <base>, manifest and icon links of a page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.base = ""
        self.manifest = ""
        self.icons: list[tuple[int, str, str, str]] = []     # (found, href, sizes, type)

    def handle_starttag(self, tag, attrs):
        if tag not in ("link", "base"):
            return
        values = {name.lower(): (value or "") for name, value in attrs if name}
        href = values.get("href", "").strip()
        if not href:
            return
        if tag == "base":
            self.base = self.base or href
            return
        rels = values.get("rel", "").lower().split()
        mime = values.get("type", "").strip().lower()
        if "manifest" in rels and not self.manifest:
            self.manifest = href
        if "apple-touch-icon" in rels or "apple-touch-icon-precomposed" in rels:
            self.icons.append((TOUCH, href, values.get("sizes", ""), mime))
        elif "icon" in rels:
            self.icons.append((LINK, href, values.get("sizes", ""), mime))

    handle_startendtag = handle_starttag


def parse_page(text: str, page_url: str) -> tuple[str | None, list[Icon]]:
    """The page's manifest address (or None) and its icons."""
    parser = _Links()
    try:
        parser.feed(text)
        parser.close()
    except (AssertionError, ValueError):          # html.parser on broken markup
        pass
    base = _absolute(page_url, parser.base) if parser.base else page_url
    base = base or page_url
    manifest = _absolute(base, parser.manifest) if parser.manifest else None
    icons = []
    for found, href, sizes, mime in parser.icons[:64]:
        url = _absolute(base, href)
        if url is not None and (not mime or mime in IMAGE_TYPES):
            icons.append(Icon(url, _side(sizes, mime), found))
    return manifest, icons


def manifest_icons(text: str, manifest_url: str) -> list[Icon]:
    """The icons of a web app manifest whose purpose includes "any" (not only maskable or monochrome)."""
    try:
        document = json.loads(text)
    except ValueError:
        return []
    items = document.get("icons") if isinstance(document, dict) else None
    if not isinstance(items, list):
        return []
    icons = []
    for item in items[:64]:
        if not isinstance(item, dict) or not isinstance(item.get("src"), str):
            continue
        purpose = item.get("purpose", "any")
        if not isinstance(purpose, str) or "any" not in purpose.lower().split():
            continue
        mime = item.get("type", "")
        mime = mime.strip().lower() if isinstance(mime, str) else ""
        if mime and mime not in IMAGE_TYPES:
            continue
        sizes = item.get("sizes", "")
        url = _absolute(manifest_url, item["src"])
        if url is not None:
            icons.append(Icon(url, _side(sizes if isinstance(sizes, str) else "", mime), MANIFEST))
    return icons


def ordered(icons: list[Icon]) -> list[Icon]:
    """The icons to try, best first: large ones (96 pixels or more) before small ones, each by where they were
    found, and the side nearest 256 first; each address once."""
    def key(icon: Icon):
        return (0 if icon.side >= 96 else 1, icon.found, abs(icon.side - WANT) if icon.side else WANT)
    seen, result = set(), []
    for icon in sorted(icons, key=key):
        if icon.url not in seen:
            seen.add(icon.url)
            result.append(icon)
    return result


# --- images -------------------------------------------------------------------------------------------------

def png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or not data.startswith(PNG_SIGNATURE) or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def _fits(width: int, height: int, smallest: int = MIN_SIDE) -> bool:
    """``smallest`` (32) to 1024 pixels on the longer side, at least half of that on the shorter (favicons are
    not always square: PyPI's is 32 by 30)."""
    longer, shorter = max(width, height), min(width, height)
    return smallest <= longer <= MAX_SIDE and 2 * shorter >= longer


def _png_rgba(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + row for row in rows)
    return (PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _bitmap_to_png(blob: bytes, smallest: int = MIN_SIDE) -> bytes | None:
    """An ICO's 32-, 24-, 8-, 4- or 1-bit bitmap (BITMAPINFOHEADER, a palette for 8 bits and fewer, bottom-up,
    colour rows then the AND mask) as PNG."""
    if len(blob) < 40:
        return None
    header, width, double_height, _planes, bits, compression = struct.unpack("<IiiHHI", blob[:20])
    used = struct.unpack("<I", blob[32:36])[0]
    height = abs(double_height) // 2
    if (header < 40 or compression != 0 or bits not in (1, 4, 8, 24, 32) or not 0 < width <= 256
            or not 0 < height <= 256):
        return None
    if not _fits(width, height, smallest):
        return None
    colours = (used or 1 << bits) if bits <= 8 else 0
    if colours > 1 << bits:
        return None
    palette = blob[header:header + 4 * colours]
    start = header + 4 * colours
    stride = ((width * bits + 31) // 32) * 4
    mask_stride = ((width + 31) // 32) * 4
    colours_end = start + stride * height
    if len(blob) < colours_end:
        return None
    mask = blob[colours_end:colours_end + mask_stride * height]
    has_mask = len(mask) == mask_stride * height
    pixels = []
    for y in range(height):
        row = blob[start + y * stride:start + (y + 1) * stride]
        line = bytearray(width * 4)
        if bits >= 24:
            step = bits // 8
            row = row[:width * step]
            line[0::4], line[1::4], line[2::4] = row[2::step], row[1::step], row[0::step]
            line[3::4] = row[3::4] if bits == 32 else b"\xff" * width
        else:
            per_byte, top = 8 // bits, (1 << bits) - 1
            for x in range(width):
                index = (row[x // per_byte] >> (8 - bits * (x % per_byte + 1))) & top
                if index >= colours:
                    return None
                blue, green, red = palette[4 * index:4 * index + 3]
                line[4 * x:4 * x + 4] = bytes((red, green, blue, 255))
        pixels.append(line)
    if (bits <= 24 or not any(line[3::4].strip(b"\x00") for line in pixels)) and has_mask:
        for y, line in enumerate(pixels):
            bits_row = mask[y * mask_stride:(y + 1) * mask_stride]
            for x in range(width):
                transparent = bits_row[x // 8] & (0x80 >> (x % 8))
                line[4 * x + 3] = 0 if transparent else 255
    elif bits == 32 and not any(line[3::4].strip(b"\x00") for line in pixels):
        for line in pixels:
            line[3::4] = b"\xff" * width
    top_down = [bytes(line) for line in (pixels if double_height < 0 else reversed(pixels))]
    return _png_rgba(width, height, top_down)


def ico_image(data: bytes, smallest: int = MIN_SIDE) -> bytes | None:
    """The largest image of an ICO file that can be used (``smallest`` pixels or more), as PNG."""
    if len(data) < 6:
        return None
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    if reserved != 0 or kind != 1 or not 0 < count <= 64 or len(data) < 6 + 16 * count:
        return None
    entries = []
    for index in range(count):
        width, height, _colours, _reserved, _planes, bits, size, offset = struct.unpack(
            "<BBBBHHII", data[6 + 16 * index:22 + 16 * index])
        if size < 8 or offset + size > len(data):
            continue
        entries.append((min(width or 256, height or 256), bits, data[offset:offset + size]))
    for _side_, _bits, blob in sorted(entries, key=lambda e: (e[0], e[1]), reverse=True):
        if blob.startswith(PNG_SIGNATURE):
            size = png_size(blob)
            if size and _fits(*size, smallest):
                return blob
            continue
        png = _bitmap_to_png(blob, smallest)
        if png is not None:
            return png
    return None


_SVG_REFUSED = ("<!doctype", "<!entity", "<script", "<foreignobject", "javascript:", "@import")


def svg_image(data: bytes) -> bytes | None:
    """``data`` when it is an SVG drawing that refers to nothing outside itself; else None."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    lowered = text.lower()
    if any(word in lowered for word in _SVG_REFUSED):
        return None
    for match in re.finditer(r"""\b(?:xlink:)?href\s*=\s*["']\s*([^"']*)""", text, re.IGNORECASE):
        target = match.group(1).strip().lower()
        if not (target.startswith("#") or target.startswith("data:image/png") or target.startswith("data:image/jp")):
            return None
    if re.search(r"""url\(\s*['"]?\s*(?!#)""", text, re.IGNORECASE):
        return None
    try:
        root = ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError):
        return None
    if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
        return None
    return data


def usable(data: bytes, smallest: int = MIN_SIDE) -> tuple[str, bytes] | None:
    """("png" or "svg", the file to keep) for an icon answer this code can use (``smallest`` pixels or more);
    else None."""
    if len(data) > IMAGE_MAX:
        return None
    if data.startswith(PNG_SIGNATURE):
        size = png_size(data)
        return ("png", data) if size and _fits(*size, smallest) else None
    if data[:4] == b"\x00\x00\x01\x00":
        png = ico_image(data, smallest)
        return ("png", png) if png else None
    head = data[:1024].lstrip().lower()
    if head.startswith(b"<?xml") or head.startswith(b"<svg") or head.startswith(b"<!--"):
        svg = svg_image(data)
        return ("svg", svg) if svg else None
    return None


# --- the network --------------------------------------------------------------------------------------------

class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if checked(urllib.parse.urljoin(req.full_url, newurl)) is None:
            raise urllib.error.HTTPError(req.full_url, code, "redirect to an address web apps do not use",
                                         headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, limit: int, timeout: float) -> Answer | None:
    """GET ``url`` (no cookie; the system's proxy and certificates), at most ``limit`` bytes; None on any
    failure, an answer other than 200, or an address after redirects that check() refuses."""
    if checked(url) is None or timeout <= 0:
        return None
    opener = urllib.request.build_opener(_Redirects)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": ACCEPT,
                                                   "Accept-Language": "en-US,en;q=0.5"})
    try:
        with opener.open(request, timeout=timeout) as response:          # noqa: S310 - https only, checked
            final = response.geturl()
            if response.status != 200 or checked(final) is None:
                return None
            body = response.read(limit + 1)
            if len(body) > limit:
                return None
            return Answer(final, response.headers.get_content_type().lower(), body)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return None


def find_icon(url: str, get=None, clock=time.monotonic) -> tuple[str, bytes] | None:
    """("png" or "svg", the file) of the icon the website at ``url`` publishes, or None. ``get`` stands in for
    fetch() (looked up when called, so that tests can replace the network)."""
    get = get or fetch
    start = checked(url)
    if start is None:
        return None
    home = host_of(start)
    deadline = clock() + DEADLINE

    def left() -> float:
        return min(TIMEOUT, deadline - clock())

    icons: list[Icon] = []
    page = get(start, PAGE_MAX, left())
    if page is not None and host_of(page.url) == home and page.type in ("text/html", "application/xhtml+xml"):
        manifest, links = parse_page(page.body.decode("utf-8", errors="replace"), page.url)
        icons += links
        if manifest is not None and left() > 0:
            answer = get(manifest, MANIFEST_MAX, left())
            if answer is not None:
                icons += manifest_icons(answer.body.decode("utf-8", errors="replace"), answer.url)
    # The page's best few, then always the host's /favicon.ico and, last, DuckDuckGo's icon service; a small
    # icon (16 to 31 pixels) only when none of them gives a larger one.
    tries = ordered(icons)[:MAX_TRIES - 2]
    tries += [Icon(f"https://{home}/favicon.ico", 0, FAVICON), Icon(ICON_SERVICE.format(host=home), 0, SERVICE)]
    small = None
    for icon in ordered(tries):
        if left() <= 0:
            break
        answer = get(icon.url, IMAGE_MAX, left())
        if answer is None:
            continue
        image = usable(answer.body)
        if image is not None:
            return image
        if small is None:
            small = usable(answer.body, SMALL_SIDE)
    return small
