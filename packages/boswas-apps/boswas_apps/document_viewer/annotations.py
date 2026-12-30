"""Highlights and notes of a PDF file: reading the ones a file holds and writing changes back. No Qt.

Qt PDF shows a document and cannot change it. This module reads the annotations of a file with pypdf (Debian's
``python3-pypdf``) and writes new, changed and removed ones as an *incremental update*: the file as it was, byte
for byte, followed by the objects that changed (the annotations, and the list of annotations of each page that
was touched) and a new cross-reference section. The pages, the forms, the outline, the metadata and the
annotations of other programs are not rewritten, so they cannot be lost in the writing.

What is written are standard annotations: ``/Highlight`` with quad points and ``/Text`` notes, each with
``/Contents``, ``/M``, a ``/NM`` name, ``/T`` only when the person agreed to put their name on notes, and an
appearance stream, so that a reader that draws only appearance streams shows them too.

A file comes from outside:

* it is read on a thread of its own with a limit on its size, on the time the reading may take and on the memory
  it may use (``bounded``), and a compressed stream is inflated to a limited size only (``_library``);
* every string taken from it is plain text, cut to a length, without control characters (``clean``);
* every number is checked before it is used as a place on a page, and nothing in the file is evaluated.

What cannot be written is said in ``Source.refusal`` (nothing can be changed: the permissions of an encrypted
file exclude annotating, the file's index is damaged) or ``Source.signed`` (a signed file: only a copy is
written), and a file that could not be read at all raises ``Problem`` with a text fit to show.

Places on a page are kept as the viewer knows them: points from the top left corner of the page as it is shown,
that is of the crop box after the page's own rotation. ``Geometry`` converts to and from the file's user space.
"""

from __future__ import annotations

import colorsys
import ctypes
import datetime
import errno
import importlib.util
import io
import logging
import math
import os
import re
import stat
import tempfile
import threading
import time
import unicodedata
import uuid
import zlib
from dataclasses import dataclass, field, replace

AVAILABLE = importlib.util.find_spec("pypdf") is not None
PACKAGE = "python3-pypdf"
MISSING = (f"Highlights and notes need the package {PACKAGE}, which is not installed. Install it in Software "
           f"Center, or with “sudo apt install {PACKAGE}”, and start Document Viewer again.")

MIB = 1024 * 1024
MAX_BYTES = 128 * MIB              # a larger file is shown, and not read for notes
READ_SECONDS = 20.0                # reading a file for its annotations is given up after this long
MAX_GROWTH = 1024 * MIB            # ... or when the program has grown by this much memory meanwhile
MAX_INFLATED = 64 * MIB            # the size a compressed stream of the file's structure may unpack to
MAX_LISTED = 5000                  # annotations of one document that are listed
MAX_PAGE_ITEMS = 10_000            # entries in the annotation list of one page
MAX_QUADS = 2000                   # lines of one highlight
MAX_TEXT = 4000                    # characters of one note
MAX_NAME = 120                     # characters of an author's name
MAX_COORDINATE = 1_000_000.0
MAX_OBJECTS = 8_000_000            # object numbers a file may use (readers stop at 8,388,607)
HISTORY = 200                      # changes that can be undone

HIGHLIGHT, NOTE, OTHER = "highlight", "note", "other"
NOTE_SIZE = 18.0                   # the side of a note's icon in points
# The marker pens: key, name, and the colour as a reference into the design tokens' palette. The viewer hands
# the colour itself (red, green and blue from 0 to 1) to ``highlight`` and ``note``.
COLOURS = (("yellow", "Yellow", "sun.300"), ("green", "Green", "green.300"), ("blue", "Blue", "sky.300"),
           ("pink", "Pink", "orchid.300"))

_SKIPPED = ("/Link", "/Popup", "/Widget", "/PrinterMark", "/TrapNet", "/Watermark", "/Movie", "/Screen", "/3D",
            "/RichMedia")
_LABELS = {"/Highlight": "Highlight", "/Text": "Note", "/Underline": "Underline", "/StrikeOut": "Strikethrough",
           "/Squiggly": "Wavy underline", "/FreeText": "Text box", "/Line": "Line", "/Square": "Rectangle",
           "/Circle": "Ellipse", "/Polygon": "Shape", "/PolyLine": "Line", "/Ink": "Drawing", "/Stamp": "Stamp",
           "/Caret": "Insertion mark", "/FileAttachment": "Attached file", "/Sound": "Sound",
           "/Redact": "Redaction mark"}
_MARKUP = ("/Highlight", "/Underline", "/StrikeOut", "/Squiggly")
_HIDDEN, _NO_ROTATE, _NO_VIEW, _READ_ONLY, _LOCKED, _LOCKED_CONTENTS = 2, 16, 32, 64, 128, 512
_PRINT = 4
_ANNOTATE = 32                     # the permission of an encrypted file to add and change annotations

UNREADABLE = ("Document Viewer can show this document, but cannot read its structure well enough to write "
              "highlights and notes into it.")
SLOW = ("Reading this document for its notes took too long and was stopped. It can be read here, but "
        "highlights and notes cannot be added.")
DAMAGED = ("The index at the end of this file is damaged. Document Viewer can show the document, but does not "
           "write into a file in that state.")

Rect = tuple[float, float, float, float]            # x, y, width, height: points from the top left of a page


class Problem(Exception):
    """Why a file cannot be read for its annotations, or written: ``kind``, and a text fit to show."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


class _Stop(BaseException):
    """Raised in the reading thread when its time is up. Not an Exception: a parser's ``except`` must not eat it."""


# --- text from outside ----------------------------------------------------------------------------------------

# Characters that turn the direction of the text around them: a note could show one thing and say another.
_DIRECTION = frozenset(map(chr, (*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x061C, 0xFEFF)))


def clean(value: object, limit: int = MAX_TEXT, lines: bool = False) -> str:
    """Text from a file as plain text: no control characters, at most ``limit`` characters.

    With ``lines`` line breaks stay (a note has paragraphs); without, the text is one line.
    """
    if isinstance(value, bytes):
        value = value[:limit * 4].decode("latin-1")
    if not isinstance(value, str):
        return ""
    value = value[:limit * 4].replace("\r\n", "\n").replace("\r", "\n").replace("\u2028", "\n")
    value = value.replace("\u2029", "\n")
    kept = []
    for character in value:
        if character == "\n":
            kept.append("\n" if lines else " ")
        elif character == "\t":
            kept.append(" ")
        elif character in _DIRECTION or unicodedata.category(character) in ("Cc", "Cs", "Cn"):
            continue
        else:
            kept.append(character)
    text = "".join(kept)
    if not lines:
        text = " ".join(text.split())
    return text.strip()[:limit].rstrip()


_DATE = re.compile(r"^(?:D:)?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?\s*(?:([Zz])|([+-])(\d{2})'?(\d{2})?'?)?")


def parse_date(value: object) -> datetime.datetime | None:
    """A PDF date (``D:20261229201500+01'00'``) as a time with its zone; None for anything else."""
    text = clean(value, 64)
    match = _DATE.match(text)
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(part) if part else default for part, default in
                                              zip(match.groups()[:6], (0, 1, 1, 0, 0, 0)))
    zone: datetime.tzinfo | None = None
    if match.group(7):
        zone = datetime.timezone.utc
    elif match.group(8):
        offset = datetime.timedelta(hours=int(match.group(9)), minutes=int(match.group(10) or 0))
        if offset >= datetime.timedelta(hours=24):
            return None
        zone = datetime.timezone(offset if match.group(8) == "+" else -offset)
    try:
        return datetime.datetime(year, month, day, hour, minute, min(second, 59), tzinfo=zone)
    except ValueError:
        return None


def date_text(value: object) -> str:
    """A PDF date for people, in this computer's time zone: ``2026-12-29 20:15``. Empty when it is no date."""
    moment = parse_date(value)
    if moment is None:
        return ""
    try:
        if moment.tzinfo is not None:
            moment = moment.astimezone()
        return moment.strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError, OSError):
        return ""


def pdf_date(moment: datetime.datetime) -> str:
    """``moment`` as a PDF date in universal time."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(datetime.timezone.utc)
    return moment.strftime("D:%Y%m%d%H%M%SZ")


def colour_name(colour: tuple | None, known: tuple = ()) -> str:
    """A word for a colour (red, green and blue from 0 to 1): a list names it, so that the colour is never the
    only thing that tells two highlights apart. ``known`` holds colours that have a name already, as
    ``(name, colour)``: the marker pens of the application."""
    if colour is None:
        return ""
    red, green, blue = colour
    for name, (known_red, known_green, known_blue) in known:
        if abs(red - known_red) < 0.02 and abs(green - known_green) < 0.02 and abs(blue - known_blue) < 0.02:
            return name
    hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
    if saturation < 0.12:
        return "White" if value > 0.9 else "Black" if value < 0.2 else "Grey"
    if value < 0.2:
        return "Black"
    degrees = hue * 360
    for limit, name in ((15, "Red"), (38, "Orange"), (70, "Yellow"), (165, "Green"), (185, "Turquoise"),
                        (260, "Blue"), (290, "Purple"), (345, "Pink")):
        if degrees < limit:
            return name
    return "Red"


# --- what the application sees --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Annotation:
    """One highlight, note or other mark of a document."""
    key: int                                    # its number in this session; the same through undo and redo
    page: int                                   # zero-based
    kind: str                                   # HIGHLIGHT, NOTE or OTHER
    label: str                                  # what it is, in a word: "Highlight", "Note", "Drawing"
    rects: tuple[Rect, ...]                     # where: one rectangle per line of a highlight, else one
    colour: tuple[float, float, float] | None = None
    text: str = ""                              # the note
    author: str = ""
    modified: str = ""                          # for people ("2026-12-29 20:15"), or empty
    stamp: str = ""                             # of a new or changed one: when, as the file will say it (/M)
    name: str = ""                              # /NM, which tells annotations apart in the file
    editable: bool = False                      # one of ours in kind, and not locked: its note can be changed,
    #                                             and it can be removed
    placed: bool = True                         # False: on a page whose layout the viewer does not follow
    position: int = -1                          # its place in the annotation list of its page in the file; -1: new
    answers: int = -1                           # the key of the annotation it is a reply to; -1: none

    @property
    def new(self) -> bool:
        return self.position < 0

    def bounds(self) -> Rect:
        """The rectangle around all of it."""
        if not self.rects:
            return (0.0, 0.0, 0.0, 0.0)
        left = min(rect[0] for rect in self.rects)
        top = min(rect[1] for rect in self.rects)
        right = max(rect[0] + rect[2] for rect in self.rects)
        bottom = max(rect[1] + rect[3] for rect in self.rects)
        return (left, top, right - left, bottom - top)

    def contains(self, x: float, y: float, reach: float = 0.0) -> bool:
        return any(rect[0] - reach <= x <= rect[0] + rect[2] + reach and rect[1] - reach <= y <= rect[1] + rect[3]
                   + reach for rect in self.rects)

    def title(self, known: tuple = ()) -> str:
        """``Yellow highlight``, ``Blue note``, ``Drawing``: the kind, with the colour of a highlight or note in
        a word (``colour_name``)."""
        colour = colour_name(self.colour, known)
        if self.kind == HIGHLIGHT and colour:
            return f"{colour} highlight"
        if self.kind == NOTE and colour:
            return f"{colour} note"
        return self.label


@dataclass(frozen=True)
class Geometry:
    """The visible box of a page in the file's user space and the page's own rotation in degrees."""
    x0: float
    y0: float
    x1: float
    y1: float
    rotate: int = 0

    def size(self) -> tuple[float, float]:
        """Width and height of the page as it is shown."""
        width, height = self.x1 - self.x0, self.y1 - self.y0
        return (height, width) if self.rotate in (90, 270) else (width, height)

    def to_file(self, x: float, y: float) -> tuple[float, float]:
        """A point of the page as shown (from its top left) in user space."""
        if self.rotate == 90:
            return self.x0 + y, self.y0 + x
        if self.rotate == 180:
            return self.x1 - x, self.y0 + y
        if self.rotate == 270:
            return self.x1 - y, self.y1 - x
        return self.x0 + x, self.y1 - y

    def to_view(self, x: float, y: float) -> tuple[float, float]:
        """A point of user space on the page as shown."""
        if self.rotate == 90:
            return y - self.y0, x - self.x0
        if self.rotate == 180:
            return self.x1 - x, y - self.y0
        if self.rotate == 270:
            return self.y1 - y, self.x1 - x
        return x - self.x0, self.y1 - y

    def corners(self, rect: Rect) -> list[tuple[float, float]]:
        """The corners of a rectangle of the shown page in user space: top left, top right, bottom left, bottom
        right as the reader sees them, which is the order of ``/QuadPoints``."""
        x, y, width, height = rect
        return [self.to_file(x, y), self.to_file(x + width, y), self.to_file(x, y + height),
                self.to_file(x + width, y + height)]

    def view_rect(self, points: list[tuple[float, float]]) -> Rect:
        """The rectangle around points of user space, on the page as shown."""
        shown = [self.to_view(x, y) for x, y in points]
        left, top = min(x for x, _y in shown), min(y for _x, y in shown)
        return (left, top, max(x for x, _y in shown) - left, max(y for _x, y in shown) - top)


@dataclass
class _Page:
    """What the writer needs of a page."""
    reference: tuple[int, int] | None           # object number and generation of the page
    object: object                              # its dictionary
    geometry: Geometry | None                   # None: the page's boxes could not be read
    holder: tuple[int, int] | None = None       # the object that is the page's /Annots array, if it is one
    items: list = field(default_factory=list)   # the entries of /Annots as they are in the file
    writable: bool = True


@dataclass
class Source:
    """A file as it was read: its bytes, its annotations, and what is needed to append to it."""
    data: bytes
    annotations: list[Annotation]
    pages: list[_Page]
    refusal: str = ""                           # why nothing can be changed in this file; empty: it can
    signed: bool = False                        # writing into the file would break a signature
    encrypted: bool = False
    truncated: bool = False                     # more annotations than MAX_LISTED: the rest is not listed
    reader: object = None
    password: str = ""
    startxref: int = -1
    stream_index: bool = False                  # the file's index is a cross-reference stream
    size: int = 0                               # the first object number that is free

    def geometry(self, page: int) -> Geometry | None:
        return self.pages[page].geometry if 0 <= page < len(self.pages) else None

    def can_annotate(self, page: int) -> bool:
        """Whether a new highlight or note can be put on ``page``."""
        return (not self.refusal and 0 <= page < len(self.pages) and self.pages[page].writable
                and self.pages[page].geometry is not None)

    def match_sizes(self, sizes: list[tuple[float, float]], tolerance: float = 1.0) -> None:
        """Compare each page with the size the viewer shows it at. A page that the viewer lays out differently
        from what this module read (other units, a box it understands differently) gets no new annotations, and
        its annotations are listed without a place: a mark at a wrong place would be worse than none."""
        off = set()
        for number, (record, size) in enumerate(zip(self.pages, sizes)):
            shown = record.geometry.size() if record.geometry is not None else None
            if shown is None or abs(shown[0] - size[0]) > tolerance or abs(shown[1] - size[1]) > tolerance:
                record.geometry = None
                off.add(number)
        if off:
            self.annotations = [replace(item, placed=False, editable=False, rects=()) if item.page in off else item
                                for item in self.annotations]


# --- the library ----------------------------------------------------------------------------------------------

_library_lock = threading.Lock()
_loaded = None


def _library():
    """pypdf, imported when it is first needed (it is not needed to read a document, and takes a moment)."""
    global _loaded
    if not AVAILABLE:
        raise Problem("missing", MISSING)
    with _library_lock:
        if _loaded is None:
            try:
                import pypdf
                import pypdf.errors
                import pypdf.filters
                import pypdf.generic
            except Exception:                   # installed, and broken
                raise Problem("missing", MISSING) from None
            # What the library says about a damaged file holds text of the file: it is not printed.
            logging.getLogger("pypdf").setLevel(logging.CRITICAL)
            _limit_inflation(pypdf.filters)
            _loaded = pypdf
        return _loaded


def _limit_inflation(filters) -> None:
    """Give the library's zlib step a limit where it has none.

    pypdf before 6.0 inflates a compressed stream to whatever size its data asks for, in one call that cannot
    be stopped: a small file can ask for many gigabytes. Reading annotations unpacks only the file's structure
    (cross-reference and object streams), which is never that large, so the step is replaced by one that stops
    at ``MAX_INFLATED``. pypdf 6.0 and later have a limit of their own (``ZLIB_MAX_OUTPUT_LENGTH``) and are left
    alone. ``tests/document-viewer/test_annotations.py`` fails when the limit is not in effect.
    """
    if hasattr(filters, "ZLIB_MAX_OUTPUT_LENGTH") or not hasattr(filters, "decompress"):
        return

    def decompress(data: bytes) -> bytes:
        inflater = zlib.decompressobj()
        try:
            unpacked = inflater.decompress(data, MAX_INFLATED)
        except zlib.error:
            # A stream with a damaged start or end: what can be unpacked of it, within the same limit.
            inflater = zlib.decompressobj(zlib.MAX_WBITS | 32)
            try:
                unpacked = inflater.decompress(data, MAX_INFLATED)
            except zlib.error as error:
                raise ValueError("a compressed stream is damaged") from error
        if inflater.unconsumed_tail:
            raise ValueError("a compressed stream unpacks to more than the limit")
        return unpacked

    filters.decompress = decompress


class _Stream(io.BytesIO):
    """The bytes of a file for the parser, which gives up when the time is over."""

    def __init__(self, data: bytes, deadline: float) -> None:
        super().__init__(data)
        self.deadline = deadline
        self._reads = 0

    def read(self, size: int | None = -1) -> bytes:
        self._reads += 1
        if not self._reads & 0x3FF and time.monotonic() > self.deadline:
            raise _Stop()
        return super().read(size)


def _grown() -> int:
    """The memory this program holds now, in bytes (0 where the system does not say)."""
    try:
        with open("/proc/self/statm", "rb") as handle:
            return int(handle.read(256).split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return 0


def bounded(function, seconds: float, *arguments, growth: int = MAX_GROWTH):
    """``function(*arguments)`` on a thread of its own, given up after ``seconds`` or ``growth`` bytes of memory.

    Returns what the function returns. Raises ``Problem``: the function's own, ``slow`` when it was stopped,
    ``unreadable`` for any other failure. The thread is stopped by an exception raised in it, which reaches
    Python code at its next step; a step inside a C function ends first.
    """
    box: dict = {}
    finished, release = threading.Event(), threading.Event()

    def run() -> None:
        try:
            try:
                box["value"] = function(*arguments)
            except _Stop:
                box["stopped"] = True
            except BaseException as error:      # also MemoryError and RecursionError: the file decides
                box["error"] = error
            finished.set()
            release.wait()
        except _Stop:
            pass

    thread = threading.Thread(target=run, name="pdf-notes", daemon=True)
    before = _grown()
    start = time.monotonic()
    thread.start()
    while not finished.wait(0.05):
        if time.monotonic() - start > seconds or (before and _grown() - before > growth):
            # The thread waits for ``release`` before it ends, so the number still names it.
            ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread.ident), ctypes.py_object(_Stop))
            finished.wait(2.0)
            release.set()
            raise Problem("slow", SLOW)
    release.set()
    if "value" in box:
        return box["value"]
    error = box.get("error")
    if isinstance(error, Problem):
        raise error
    raise Problem("slow", SLOW) if box.get("stopped") else Problem("unreadable", UNREADABLE)


# --- reading --------------------------------------------------------------------------------------------------

def read_file(path: str, password: str = "", pages: int | None = None, seconds: float = READ_SECONDS) -> Source:
    """Read the file at ``path`` for its annotations (``read``). Call it through ``bounded``."""
    if not AVAILABLE:
        raise Problem("missing", MISSING)
    try:
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            if size > MAX_BYTES:
                raise Problem("too-large", f"This document is {size_text(size)}. Highlights and notes can be "
                                           f"added to documents of up to {size_text(MAX_BYTES)}.")
            data = handle.read(MAX_BYTES + 1)
    except OSError as error:
        raise Problem("io", f"The file could not be read for its notes: {error.strerror or error}.") from None
    return read(data, password, pages, seconds)


def size_text(size: int) -> str:
    return f"{size / MIB:.0f} MB" if size >= 10 * MIB else f"{size / MIB:.1f} MB" if size >= MIB \
        else f"{max(1, size // 1024)} KB"


def read(data: bytes, password: str = "", pages: int | None = None, seconds: float = READ_SECONDS) -> Source:
    """The annotations of a PDF file given as bytes, and what is needed to write into it.

    ``pages`` is the number of pages the viewer shows: a file that the library reads differently is refused,
    because a note could land on another page. Raises ``Problem``.
    """
    if len(data) > MAX_BYTES:
        raise Problem("too-large", f"This document is {size_text(len(data))}. Highlights and notes can be added "
                                   f"to documents of up to {size_text(MAX_BYTES)}.")
    pypdf = _library()
    deadline = time.monotonic() + seconds
    try:
        return _read(pypdf, data, password, pages, deadline)
    except Problem:
        raise
    except _Stop:
        raise Problem("slow", SLOW) from None
    except pypdf.errors.DependencyError:
        raise Problem("crypto", "This document is encrypted with AES. Writing into it needs the package "
                                "python3-cryptography or python3-pycryptodome.") from None
    except Exception:                           # also RecursionError and MemoryError: the file decides
        raise Problem("unreadable", UNREADABLE) from None


def _resolved(value: object, depth: int = 8) -> object:
    """``value`` itself, or what a reference in the file leads to; None for what cannot be followed."""
    for _ in range(depth):
        if not hasattr(value, "idnum"):
            return value
        value = value.get_object()
    return None


def _entry(dictionary: object, key: str) -> object:
    """The value of ``key`` in a dictionary of the file, references followed; None when it has none."""
    if not isinstance(dictionary, dict):
        return None
    return _resolved(dict.get(dictionary, key))


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) and abs(value) <= MAX_COORDINATE else None


def _numbers(value: object, count: int | None = None, limit: int = 8 * MAX_QUADS) -> list[float] | None:
    """A list of the file as numbers that can be used as places; None when it is anything else."""
    value = _resolved(value)
    if not isinstance(value, list) or len(value) > limit or (count is not None and len(value) != count):
        return None
    numbers = [_number(_resolved(item)) for item in value]
    return None if any(number is None for number in numbers) else numbers


def _inherited(page: object, key: str) -> object:
    """The value of ``key`` for a page: its own, or the one its place in the page tree gives it. A value that
    is the file's "null" counts as none."""
    node = page
    for _ in range(64):
        if not isinstance(node, dict):
            return None
        value = _resolved(dict.get(node, key))
        if value is not None and type(value).__name__ != "NullObject":
            return value
        node = _resolved(dict.get(node, "/Parent"))
    return None


def _geometry(page: object) -> Geometry | None:
    """The box a reader shows of a page (the crop box inside the media box) and the page's rotation."""
    media = _inherited(page, "/MediaBox")
    media = [0.0, 0.0, 612.0, 792.0] if media is None else _numbers(media, 4)     # without one: Letter, as readers do
    if media is None:
        return None
    x0, x1 = sorted((media[0], media[2]))
    y0, y1 = sorted((media[1], media[3]))
    crop = _numbers(_inherited(page, "/CropBox"), 4)
    if crop is not None:
        cx0, cx1 = sorted((crop[0], crop[2]))
        cy0, cy1 = sorted((crop[1], crop[3]))
        if cx1 > cx0 and cy1 > cy0:
            x0, y0, x1, y1 = max(x0, cx0), max(y0, cy0), min(x1, cx1), min(y1, cy1)
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    rotate = _inherited(page, "/Rotate")
    if rotate is None:
        rotate = 0
    if isinstance(rotate, bool) or not isinstance(rotate, int) or rotate % 90:
        return None
    unit = _entry(page, "/UserUnit")
    if unit is not None and _number(unit) != 1.0:
        return None                             # a page in other units: its places are not ours to compute
    return Geometry(x0, y0, x1, y1, rotate % 360)


def _colour(value: object) -> tuple[float, float, float] | None:
    numbers = _numbers(value, None, 4)
    if not numbers or any(not 0.0 <= number <= 1.0 for number in numbers):
        return None
    if len(numbers) == 1:
        return (numbers[0],) * 3
    if len(numbers) == 3:
        return (numbers[0], numbers[1], numbers[2])
    if len(numbers) == 4:
        cyan, magenta, yellow, black = numbers
        return ((1 - cyan) * (1 - black), (1 - magenta) * (1 - black), (1 - yellow) * (1 - black))
    return None


def _described(entry: object, key: int, page: int, position: int, geometry: Geometry | None) -> Annotation | None:
    """One entry of a page's annotation list as the application shows it; None for what is not listed."""
    subtype = _entry(entry, "/Subtype")
    if not isinstance(subtype, str) or subtype in _SKIPPED:
        return None
    flags = _entry(entry, "/F")
    flags = flags if isinstance(flags, int) and not isinstance(flags, bool) else 0
    if flags & (_HIDDEN | _NO_VIEW):
        return None
    rects: list[Rect] = []
    placed = geometry is not None
    if geometry is not None:
        quads = _numbers(dict.get(entry, "/QuadPoints")) if subtype in _MARKUP else None
        if quads and len(quads) % 8 == 0:
            for start in range(0, len(quads), 8):
                rects.append(geometry.view_rect(list(zip(quads[start:start + 8:2], quads[start + 1:start + 8:2]))))
        else:
            box = _numbers(dict.get(entry, "/Rect"), 4)
            if box is not None and flags & _NO_ROTATE and geometry.rotate:
                # It does not turn with its page: it stands upright at its top left corner (a note's icon).
                left, top = geometry.to_view(min(box[0], box[2]), max(box[1], box[3]))
                rects.append((left, top, abs(box[2] - box[0]), abs(box[3] - box[1])))
            elif box is not None:
                rects.append(geometry.view_rect([(box[0], box[1]), (box[2], box[3])]))
        width, height = geometry.size()
        rects = [rect for rect in rects if rect[2] >= 0 and rect[3] >= 0 and rect[0] < width + 1
                 and rect[1] < height + 1 and rect[0] + rect[2] > -1 and rect[1] + rect[3] > -1]
        placed = bool(rects)
    reply = dict.__contains__(entry, "/IRT")       # an answer to another annotation, or a part of a group
    ours = subtype in ("/Highlight", "/Text") and not reply
    kind = HIGHLIGHT if subtype == "/Highlight" else NOTE if subtype == "/Text" and not reply else OTHER
    label = "Reply" if reply and subtype == "/Text" else _LABELS.get(subtype, "Annotation")
    return Annotation(
        key=key, page=page, kind=kind, label=label, rects=tuple(rects),
        colour=_colour(dict.get(entry, "/C")), text=clean(_entry(entry, "/Contents"), MAX_TEXT, lines=True),
        author=clean(_entry(entry, "/T"), MAX_NAME),
        modified=date_text(_entry(entry, "/M")) or date_text(_entry(entry, "/CreationDate")),
        name=clean(_entry(entry, "/NM"), MAX_NAME),
        editable=ours and placed and not flags & (_READ_ONLY | _LOCKED | _LOCKED_CONTENTS),
        placed=placed, position=position)


def _link_replies(annotations: list[Annotation], first: int, items: list) -> None:
    """Note for the annotations of one page (from ``first`` on) which of them each is a reply to: what answers
    an annotation is removed with it."""
    listed = {id(items[item.position]): item.key for item in annotations[first:]}
    by_reference = {(entry.idnum, entry.generation): listed[id(entry)] for entry in items
                    if hasattr(entry, "idnum") and id(entry) in listed}
    for number in range(first, len(annotations)):
        item = annotations[number]
        entry = _resolved(items[item.position])
        target = dict.get(entry, "/IRT") if isinstance(entry, dict) else None
        if hasattr(target, "idnum"):
            answered = by_reference.get((target.idnum, target.generation), -1)
            if answered not in (-1, item.key):
                annotations[number] = replace(item, answers=answered)


def _index_kind(data: bytes) -> tuple[int, bool] | None:
    """Where the file's newest index starts and whether it is a stream; None when the end of the file is not as
    it should be."""
    tail = data[-2048:]
    marks = list(re.finditer(rb"startxref\s+(\d{1,12})\s+%%EOF", tail))
    if not marks:
        return None
    offset = int(marks[-1].group(1))
    if data[offset:offset + 4] == b"xref":
        return offset, False
    if re.match(rb"\d{1,10}\s+\d{1,5}\s+obj\b", data[offset:offset + 40]):
        return offset, True
    return None


def _read(pypdf, data: bytes, password: str, expected: int | None, deadline: float) -> Source:
    def check() -> None:
        if time.monotonic() > deadline:
            raise _Stop()

    stream = _Stream(data, deadline)
    reader = pypdf.PdfReader(stream, strict=False)
    refusal = ""
    encrypted = bool(reader.is_encrypted)
    if encrypted:
        try:
            unlocked = int(reader.decrypt(password or ""))
        except pypdf.errors.DependencyError:
            raise
        except Exception:
            raise Problem("encryption", "This document is protected in a way that Document Viewer can show, "
                                        "and cannot write into.") from None
        if not unlocked:
            raise Problem("password", "The password this document was opened with does not unlock it for "
                                      "writing, so highlights and notes cannot be added.")
        permissions = reader.user_access_permissions
        if unlocked != 2 and permissions is not None and not int(permissions) & _ANNOTATE:
            refusal = ("This document is protected, and its author does not allow highlights and notes to be "
                       "added to it.")
    try:
        reader.pages[0]                         # lays the page tree out
    except IndexError:
        raise Problem("unreadable", UNREADABLE) from None
    flattened = reader.flattened_pages or []
    if not flattened or (expected is not None and len(flattened) != expected):
        raise Problem("pages", UNREADABLE)
    trailer = reader.trailer
    root = dict.get(trailer, "/Root")
    index = _index_kind(data)
    numbers = [number for entries in reader.xref.values() for number in entries] + list(reader.xref_objStm)
    declared = _entry(trailer, "/Size")
    size = max([declared if isinstance(declared, int) and not isinstance(declared, bool) else 0,
                *(number + 1 for number in numbers)])
    if not hasattr(root, "idnum") or index is None or not 0 < size <= MAX_OBJECTS:
        refusal = refusal or DAMAGED
    source = Source(data=data, annotations=[], pages=[], refusal=refusal, encrypted=encrypted, reader=reader,
                    password=password or "", startxref=index[0] if index else -1,
                    stream_index=bool(index and index[1]), size=size)
    source.signed = _is_signed(data, reader)
    holders: set = set()
    seen: set = set()
    key = 0
    for number, page in enumerate(flattened):
        check()
        reference = getattr(page, "indirect_reference", None)
        record = _Page((reference.idnum, reference.generation) if reference is not None else None, page,
                       _geometry(page))
        record.writable = record.reference is not None and record.reference not in seen
        seen.add(record.reference)
        source.pages.append(record)
        raw = dict.get(page, "/Annots")
        if raw is None:
            continue
        if source.truncated:
            record.writable = False             # its list was not read
            continue
        if hasattr(raw, "idnum"):
            record.holder = (raw.idnum, raw.generation)
            if record.holder in holders:
                record.writable = False         # two pages share one list: a change to one would change both
            holders.add(record.holder)
        items = _resolved(raw)
        if not isinstance(items, list) or len(items) > MAX_PAGE_ITEMS:
            record.holder, record.writable = None, False
            continue
        record.items = list(items)
        first = len(source.annotations)
        for position, item in enumerate(record.items):
            if hasattr(item, "idnum"):
                if (item.idnum, item.generation) in seen:
                    continue                    # listed twice, or a page given as an annotation
                seen.add((item.idnum, item.generation))
            entry = _resolved(item)
            if not isinstance(entry, dict):
                continue
            if len(source.annotations) >= MAX_LISTED:
                source.truncated, record.writable = True, False
                break
            check()
            described = _described(entry, key, number, position, record.geometry)
            if described is not None:
                if not record.writable or source.refusal:
                    described = replace(described, editable=False)
                source.annotations.append(described)
                key += 1
        _link_replies(source.annotations, first, record.items)
    if source.truncated:
        source.refusal = source.refusal or (f"This document holds more than {MAX_LISTED:,} annotations. The first "
                                            f"{MAX_LISTED:,} are listed; Document Viewer does not change a document "
                                            "it has not read whole.")
        source.annotations = [replace(item, editable=False) for item in source.annotations]
    stream.deadline = math.inf                  # the reader is kept; what it still looks up has no time limit
    return source


def _is_signed(data: bytes, reader) -> bool:
    """Whether the document carries a digital signature, which a change to the file would break or qualify."""
    if b"/ByteRange" in data:
        return True
    try:
        root = reader.root_object
        if dict.__contains__(root, "/Perms"):
            return True
        flags = _entry(_entry(root, "/AcroForm"), "/SigFlags")
        return isinstance(flags, int) and bool(flags & 1)
    except Exception:
        return False


# --- new annotations ------------------------------------------------------------------------------------------

def lines_of(rects: list[Rect]) -> list[Rect]:
    """The rectangles of selected text as one rectangle per line.

    A PDF engine gives the pieces as the file has them: a rectangle per run of text, or per letter, each as
    high as its own letters. Pieces that share most of their height are one line; a line is cut only where a
    gap is wider than a column gap (two and a half times its height).
    """
    lines: list[list] = []                      # top, bottom, the pieces
    for piece in sorted((rect for rect in rects[:20_000] if rect[2] > 0 and rect[3] > 0),
                        key=lambda rect: (rect[1], rect[0])):
        _x, y, _width, height = piece
        for line in lines:
            shared = min(line[1], y + height) - max(line[0], y)
            if shared > 0.5 * min(line[1] - line[0], height):
                line[0], line[1] = min(line[0], y), max(line[1], y + height)
                line[2].append(piece)
                break
        else:
            lines.append([y, y + height, [piece]])
    found: list[Rect] = []
    for top, bottom, pieces in lines:
        runs: list[list[float]] = []
        for x, _y, width, _height in sorted(pieces):
            if runs and x - runs[-1][1] <= 2.5 * (bottom - top):
                runs[-1][1] = max(runs[-1][1], x + width)
            else:
                runs.append([x, x + width])
        found.extend((left, top, right - left, bottom - top) for left, right in runs)
    return found


def _when(moment: datetime.datetime | None) -> tuple[str, str]:
    moment = moment or datetime.datetime.now(datetime.timezone.utc)
    return pdf_date(moment), date_text(pdf_date(moment))


def highlight(key: int, page: int, rects: list[Rect], colour: tuple[float, float, float], text: str = "",
              author: str = "", when: datetime.datetime | None = None) -> Annotation:
    """A new highlight over ``rects`` (the pieces of the selected text) of ``page``. ``author`` is written into
    the file as the person who made it: give it only when they agreed to that."""
    kept = tuple((float(x), float(y), float(w), float(h)) for x, y, w, h in lines_of(rects)[:MAX_QUADS])
    if not kept:
        raise ValueError("nothing to highlight")
    stamp, modified = _when(when)
    return Annotation(key=key, page=page, kind=HIGHLIGHT, label="Highlight", rects=kept, colour=tuple(colour),
                      text=clean(text, MAX_TEXT, lines=True), author=clean(author, MAX_NAME), modified=modified,
                      stamp=stamp, name=f"boswas-{uuid.uuid4()}", editable=True)


def note(key: int, page: int, x: float, y: float, colour: tuple[float, float, float], text: str, author: str = "",
         when: datetime.datetime | None = None) -> Annotation:
    """A new note whose icon has its top left corner at ``x``, ``y`` of ``page``."""
    stamp, modified = _when(when)
    return Annotation(key=key, page=page, kind=NOTE, label="Note", rects=((float(x), float(y), NOTE_SIZE, NOTE_SIZE),),
                      colour=tuple(colour), text=clean(text, MAX_TEXT, lines=True), author=clean(author, MAX_NAME),
                      modified=modified, stamp=stamp, name=f"boswas-{uuid.uuid4()}", editable=True)


class Changes:
    """The annotations of an open document and what was done to them: add, change, remove, undo, redo.

    ``items`` is what the document holds now, in reading order. The state is a list of ``Annotation``s, which do
    not change, so undoing is going back to the list before. ``changed`` compares with what is in the file on
    disk (``mark_saved`` after a save), not with what the file held when it was opened.
    """

    def __init__(self, source: Source) -> None:
        self.source = source
        self.items: list[Annotation] = self._ordered(source.annotations)
        self._saved = list(self.items)
        self._undo: list[list[Annotation]] = []
        self._redo: list[list[Annotation]] = []
        self._key = max((item.key for item in self.items), default=-1) + 1

    @staticmethod
    def _ordered(items: list[Annotation]) -> list[Annotation]:
        return sorted(items, key=lambda item: (item.page, round(item.bounds()[1], 1), item.bounds()[0], item.key))

    def next_key(self) -> int:
        self._key += 1
        return self._key - 1

    def get(self, key: int) -> Annotation | None:
        return next((item for item in self.items if item.key == key), None)

    def at(self, page: int, x: float, y: float, reach: float = 2.0) -> Annotation | None:
        """The annotation at a point of a page: a note before a highlight, the smaller before the larger."""
        found = [item for item in self.items if item.page == page and item.placed and item.contains(x, y, reach)]
        found.sort(key=lambda item: (item.kind != NOTE, item.bounds()[2] * item.bounds()[3]))
        return found[0] if found else None

    def _set(self, items: list[Annotation]) -> None:
        self._undo.append(self.items)
        del self._undo[:-HISTORY]
        self._redo.clear()
        self.items = self._ordered(items)

    def add(self, annotation: Annotation) -> None:
        self._set([*self.items, annotation])

    def set_text(self, key: int, text: str, when: datetime.datetime | None = None) -> bool:
        text = clean(text, MAX_TEXT, lines=True)
        found = self.get(key)
        if found is None or not found.editable or found.text == text:
            return False
        stamp, modified = _when(when)
        self._set([replace(item, text=text, stamp=stamp, modified=modified) if item.key == key else item
                   for item in self.items])
        return True

    def remove(self, key: int) -> bool:
        """Take an annotation out, and with it the replies to it (and theirs): they are about something that is
        not there any more."""
        found = self.get(key)
        if found is None or not found.editable:
            return False
        gone = {key}
        for _ in range(len(self.items)):
            more = {item.key for item in self.items if item.answers in gone} - gone
            if not more:
                break
            gone |= more
        self._set([item for item in self.items if item.key not in gone])
        return True

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self.items)
        self.items = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self.items)
        self.items = self._redo.pop()
        return True

    def drop_last(self) -> None:
        """Take the last change back as if it had not been made (it could not be shown)."""
        if self._undo:
            self.items = self._undo.pop()

    @property
    def changed(self) -> bool:
        return self.items != self._saved

    def mark_saved(self, items: list[Annotation] | None = None) -> None:
        """``items`` (by default: what the document holds now) is what the file on disk holds."""
        self._saved = list(self.items if items is None else items)

    def touched(self, other: list[Annotation] | None = None) -> set[int]:
        """The pages on which ``items`` differs from ``other`` (by default: from the file as it was opened)."""
        base = {item.key: item for item in (self.source.annotations if other is None else other)}
        now = {item.key: item for item in self.items}
        return {item.page for key, item in now.items() if base.get(key) != item} | {
            item.page for key, item in base.items() if key not in now}

    def summary(self) -> str:
        """What a save writes, in words: ``2 highlights and 1 note added, 1 note changed``. Compared with the
        file on disk."""
        saved = {item.key: item for item in self._saved}
        now = {item.key: item for item in self.items}
        added = [item for key, item in now.items() if key not in saved]
        removed = [item for key, item in saved.items() if key not in now]
        edited = [item for key, item in now.items() if key in saved and saved[key] != item]
        parts = []
        for items, verb in ((added, "added"), (edited, "changed"), (removed, "removed")):
            if items:
                parts.append(f"{_counted(items)} {verb}")
        return ", ".join(parts)

    def data(self) -> bytes:
        """The file with the annotations as they are now: the bytes that were opened, and what changed after
        them (``build``)."""
        return build(self.source, self.items)


def _counted(items: list[Annotation]) -> str:
    highlights = sum(1 for item in items if item.kind == HIGHLIGHT)
    notes = len(items) - highlights
    parts = []
    if highlights:
        parts.append(f"{highlights:,} highlight{'s' if highlights != 1 else ''}")
    if notes:
        parts.append(f"{notes:,} note{'s' if notes != 1 else ''}")
    return " and ".join(parts)


# --- writing --------------------------------------------------------------------------------------------------

def _real(value: float):
    from pypdf.generic import FloatObject
    return FloatObject(round(float(value), 3))


def _array(values) -> object:
    from pypdf.generic import ArrayObject
    return ArrayObject(_real(value) for value in values)


def _path(points: list[tuple[float, float]], close: bool = True) -> str:
    head, *rest = points
    text = f"{head[0]:.3f} {head[1]:.3f} m " + " ".join(f"{x:.3f} {y:.3f} l" for x, y in rest)
    return text + (" h" if close else "")


def _form(content: str, box: tuple[float, float, float, float], resources=None):
    """An appearance stream: a form with ``content`` inside ``box`` (user space)."""
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject
    form = DecodedStreamObject()
    form[NameObject("/Type")] = NameObject("/XObject")
    form[NameObject("/Subtype")] = NameObject("/Form")
    form[NameObject("/FormType")] = NumberObject(1)
    form[NameObject("/BBox")] = _array(box)
    form[NameObject("/Resources")] = resources if resources is not None else DictionaryObject()
    form.set_data(content.encode("ascii"))
    return form


def _appearance(annotation: Annotation, geometry: Geometry):
    """What a reader draws for one of our annotations, and the box around it in user space."""
    from pypdf.generic import BooleanObject, DictionaryObject, NameObject
    red, green, blue = annotation.colour or (1.0, 0.9, 0.3)
    paint = f"{red:.3f} {green:.3f} {blue:.3f} rg"
    if annotation.kind == HIGHLIGHT:
        quads = [geometry.corners(rect) for rect in annotation.rects]
        points = [point for quad in quads for point in quad]
        box = (min(x for x, _y in points), min(y for _x, y in points), max(x for x, _y in points),
               max(y for _x, y in points))
        # The marker is multiplied with the page under it, as ink is: black text stays black.
        state = DictionaryObject({NameObject("/Type"): NameObject("/ExtGState"),
                                  NameObject("/AIS"): BooleanObject(False), NameObject("/BM"): NameObject("/Multiply")})
        resources = DictionaryObject({NameObject("/ExtGState"): DictionaryObject({NameObject("/GS"): state})})
        fills = "\n".join(_path([quad[0], quad[1], quad[3], quad[2]]) + " f" for quad in quads)
        return _form(f"/GS gs\n{paint}\n{fills}\n", box, resources), box, quads
    # A note's icon does not turn with its page (the annotation says so, and readers that follow the standard
    # do it for every note): it is drawn upright in the file's own directions, and a reader turns it about its
    # top left corner, which is the place the person chose.
    x, y, width, height = annotation.rects[0]
    left, top = geometry.to_file(x, y)

    def at(dx: float, dy: float) -> tuple[float, float]:
        return left + dx * width, top - dy * height

    # A sheet of paper with a folded corner and three lines of writing.
    sheet = [at(0.06, 0.06), at(0.94, 0.06), at(0.94, 0.66), at(0.66, 0.94), at(0.06, 0.94)]
    fold = [at(0.94, 0.66), at(0.66, 0.66), at(0.66, 0.94)]
    lines = [[at(0.24, 0.30), at(0.76, 0.30)], [at(0.24, 0.47), at(0.76, 0.47)], [at(0.24, 0.64), at(0.52, 0.64)]]
    content = (f"{paint}\n0.25 G\n0.9 w\n1 j\n{_path(sheet)} B\n{_path(fold, close=False)} S\n"
               + "\n".join(f"{_path(line, close=False)} S" for line in lines) + "\n")
    box = (left, top - height, left + width, top)
    return _form(content, box), box, []


def _text_string(text: str):
    from pypdf.generic import TextStringObject
    return TextStringObject(text)


def _as_written(value):
    """Binary strings of the file's trailer exactly as they were read (the library took them for text)."""
    from pypdf.generic import ArrayObject, ByteStringObject, DictionaryObject, TextStringObject
    if isinstance(value, TextStringObject):
        return ByteStringObject(value.original_bytes)
    if isinstance(value, ArrayObject):
        return ArrayObject(_as_written(item) for item in value)
    if isinstance(value, DictionaryObject) and not hasattr(value, "get_data"):
        copy = DictionaryObject()
        for key, item in value.items():
            copy[key] = _as_written(item)
        return copy
    return value


def build(source: Source, items: list[Annotation]) -> bytes:
    """The file of ``source`` with the annotations ``items``: its bytes as they are, and an update after them.

    Compared are the annotations the file held when it was read: what is new is added to its page, what is gone
    is taken off its page's list (with its pop-up and the replies to it), and a note whose text changed gets the
    new text. Without a difference the bytes come back as they are. Raises ``Problem`` when the file cannot be
    written into.
    """
    before = {item.key: item for item in source.annotations}
    after = {item.key: item for item in items}
    added = [item for item in items if item.key not in before]
    removed = [item for key, item in before.items() if key not in after]
    edited = [item for item in items if item.key in before and before[item.key].text != item.text]
    if not (added or removed or edited):
        return source.data
    if source.refusal:
        raise Problem("refused", source.refusal)
    from pypdf.generic import (ArrayObject, DictionaryObject, IndirectObject, NameObject, NumberObject)
    reader = source.reader
    encryption = getattr(reader, "_encryption", None) if source.encrypted else None
    if source.encrypted and encryption is None:
        raise Problem("encryption", "This document is protected in a way that Document Viewer cannot write into.")
    now = pdf_date(datetime.datetime.now(datetime.timezone.utc))
    objects: dict[int, tuple[int, object]] = {}             # object number → (generation, object)
    next_number = source.size
    pages: dict[int, list] = {}

    def page_items(number: int) -> list:
        record = source.pages[number]
        if not record.writable or record.reference is None:
            raise Problem("page", f"Page {number + 1} of this document cannot be written into.")
        if number not in pages:
            pages[number] = list(record.items)
        return pages[number]

    for item in removed:
        entries = page_items(item.page)
        target = source.pages[item.page].items[item.position]
        gone = [target]
        pop_up = dict.get(_resolved(target), "/Popup") if isinstance(_resolved(target), dict) else None
        if pop_up is not None:
            gone.append(pop_up)
        # What answers a removed annotation goes with it (bounded: each pass removes at least one entry).
        for _ in range(len(entries)):
            more = [entry for entry in entries if entry not in gone and isinstance(_resolved(entry), dict)
                    and dict.get(_resolved(entry), "/IRT") in gone]
            if not more:
                break
            gone.extend(more)
        pages[item.page] = [entry for entry in entries if not any(entry is other or entry == other for other in gone)]
    for item in edited:
        entries = page_items(item.page)
        target = source.pages[item.page].items[item.position]
        old = _resolved(target)
        if not isinstance(old, dict):
            raise Problem("page", "A note of this document cannot be changed.")
        new = DictionaryObject()
        for name, value in old.items():
            if name not in ("/RC", "/Contents", "/M"):       # /RC is the same text with formatting: it would stay
                new[name] = value
        new[NameObject("/Contents")] = _text_string(item.text)
        new[NameObject("/M")] = _text_string(item.stamp or now)
        if hasattr(target, "idnum"):
            objects[target.idnum] = (target.generation, new)
        else:
            pages[item.page] = [new if entry is target else entry for entry in entries]
    for item in added:
        entries = page_items(item.page)
        record = source.pages[item.page]
        if record.geometry is None:
            raise Problem("page", f"Page {item.page + 1} of this document cannot be written into.")
        form, box, quads = _appearance(item, record.geometry)
        form_number, number = next_number, next_number + 1
        next_number += 2
        objects[form_number] = (0, form)
        entry = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Highlight" if item.kind == HIGHLIGHT else "/Text"),
            NameObject("/Rect"): _array(box),
            NameObject("/F"): NumberObject(_PRINT if item.kind == HIGHLIGHT else _PRINT | _NO_ROTATE),
            NameObject("/P"): IndirectObject(record.reference[0], record.reference[1], reader),
            NameObject("/NM"): _text_string(item.name or f"boswas-{uuid.uuid4()}"),
            NameObject("/M"): _text_string(item.stamp or now),
            NameObject("/CreationDate"): _text_string(item.stamp or now),
            NameObject("/Contents"): _text_string(item.text),
            NameObject("/AP"): DictionaryObject({NameObject("/N"): IndirectObject(form_number, 0, reader)}),
        })
        if item.colour is not None:
            entry[NameObject("/C")] = _array(item.colour)
        if item.kind == HIGHLIGHT:
            entry[NameObject("/QuadPoints")] = _array(value for quad in quads for point in quad for value in point)
        else:
            entry[NameObject("/Name")] = NameObject("/Note")
            entry[NameObject("/Open")] = _false()
        if item.author:
            entry[NameObject("/T")] = _text_string(item.author)
        objects[number] = (0, entry)
        entries.append(IndirectObject(number, 0, reader))
    for number, entries in pages.items():
        record = source.pages[number]
        listed = ArrayObject(entries)
        if record.holder is not None:
            objects[record.holder[0]] = (record.holder[1], listed)
        else:
            page = DictionaryObject()
            for name, value in dict.items(record.object):
                page[name] = value
            page[NameObject("/Annots")] = listed
            objects[record.reference[0]] = (record.reference[1], page)
    return _append(source, objects, next_number, encryption)


def _false():
    from pypdf.generic import BooleanObject
    return BooleanObject(False)


def _append(source: Source, objects: dict[int, tuple[int, object]], next_number: int, encryption) -> bytes:
    """``source.data`` with ``objects`` after it as an incremental update."""
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject
    if source.startxref < 0:
        raise Problem("damaged", DAMAGED)
    out = io.BytesIO()
    out.write(source.data)
    if not source.data.endswith((b"\n", b"\r")):
        out.write(b"\n")
    places: dict[int, tuple[int, int]] = {}
    for number in sorted(objects):
        generation, value = objects[number]
        places[number] = (out.tell(), generation)
        out.write(b"%d %d obj\n" % (number, generation))
        if encryption is not None:
            value = encryption.encrypt_object(value, number, generation)
        value.write_to_stream(out)
        out.write(b"\nendobj\n")
    trailer = DictionaryObject()
    old = source.reader.trailer
    for name in ("/Root", "/Info", "/ID", "/Encrypt"):
        if dict.__contains__(old, name):
            trailer[NameObject(name)] = _as_written(dict.get(old, name))
    trailer[NameObject("/Prev")] = NumberObject(source.startxref)
    start = out.tell()
    if source.stream_index:
        # A file whose index is a stream gets a stream: readers of such files expect no table after one.
        places[next_number] = (start, 0)
        numbers = sorted(places)
        runs: list[list[int]] = []
        for number in numbers:
            if runs and runs[-1][0] + runs[-1][1] == number:
                runs[-1][1] += 1
            else:
                runs.append([number, 1])
        index = DecodedStreamObject()
        index.update(trailer)
        index[NameObject("/Type")] = NameObject("/XRef")
        index[NameObject("/Size")] = NumberObject(next_number + 1)
        index[NameObject("/W")] = _integers((1, 4, 2))
        index[NameObject("/Index")] = _integers(value for run in runs for value in run)
        index.set_data(b"".join(b"\x01" + places[number][0].to_bytes(4, "big") + places[number][1].to_bytes(2, "big")
                                for number in numbers))
        out.write(b"%d 0 obj\n" % next_number)
        index.write_to_stream(out)
        out.write(b"\nendobj\n")
    else:
        trailer[NameObject("/Size")] = NumberObject(next_number)
        out.write(b"xref\n")
        numbers = sorted(places)
        position = 0
        while position < len(numbers):
            end = position
            while end + 1 < len(numbers) and numbers[end + 1] == numbers[end] + 1:
                end += 1
            out.write(b"%d %d\n" % (numbers[position], end - position + 1))
            for number in numbers[position:end + 1]:
                out.write(b"%010d %05d n \n" % places[number])
            position = end + 1
        out.write(b"trailer\n")
        trailer.write_to_stream(out)
        out.write(b"\n")
    out.write(b"startxref\n%d\n%%%%EOF\n" % start)
    if out.tell() >= 2 ** 32:
        raise Problem("too-large", "The document would become too large to be written.")
    return out.getvalue()


def _integers(values) -> object:
    from pypdf.generic import ArrayObject, NumberObject
    return ArrayObject(NumberObject(value) for value in values)


# --- checking and saving --------------------------------------------------------------------------------------

def fingerprint(items: list[Annotation]) -> list[tuple]:
    """What must be the same in a written file as in the document that was shown: per annotation its page, its
    kind and its note, in the order of the file."""
    return sorted((item.page, item.kind, item.label, item.text) for item in items)


def verify(data: bytes, password: str, pages: int, items: list[Annotation], seconds: float = READ_SECONDS) -> None:
    """Read ``data`` again as a file and compare it with what was meant to be written. Raises ``Problem``."""
    try:
        written = read(data, password, pages, seconds)
    except Problem as problem:
        raise Problem("check", "The document was written, read again to check it, and could not be read. "
                               f"Nothing was replaced. ({problem})") from None
    if len(written.pages) != pages or fingerprint(written.annotations) != fingerprint(items):
        raise Problem("check", "The document was written and read again to check it, and its highlights and "
                               "notes were not what was meant to be written. Nothing was replaced.")


def signature(path: str) -> tuple | None:
    """What tells that a file on disk is still the one that was read: time, size, inode, device."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size, info.st_ino, info.st_dev


def write_file(path: str, data: bytes, check=None, expected: tuple | None = None) -> tuple:
    """Put ``data`` at ``path`` so that the file is either the old one or the new one, never half of it.

    The bytes go to a temporary file in the same folder and nowhere else; it is flushed to the disk, checked
    (``check(data)`` may raise), given the mode of the file it replaces (and its owner and group, where the
    system allows; of a new file: what the umask leaves) and renamed over ``path``. A symbolic link is not
    followed and not replaced: writing through one would change a file the person did not choose. With
    ``expected``, the ``signature`` the file had when the person was last asked about it, a file that changed
    since is not replaced. Returns the ``signature`` of the new file. Raises ``Problem``; the file that was
    there is untouched then.
    """
    name = os.path.basename(path)
    folder = os.path.dirname(os.path.abspath(path))
    try:
        if os.path.islink(path):
            raise Problem("link", f"“{name}” is a link to another file. Document Viewer does not write through "
                                  "links: save a copy under another name.")
        try:
            previous = os.lstat(path)
        except FileNotFoundError:
            previous = None
        if previous is not None and not stat.S_ISREG(previous.st_mode):
            raise Problem("special", f"“{name}” is not a regular file and cannot be written.")
        descriptor, temporary = tempfile.mkstemp(prefix=f".{name[:64]}.", suffix=".tmp", dir=folder)
    except OSError as error:
        raise Problem("io", _write_error(name, folder, error)) from None
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            if previous is not None:
                os.fchmod(handle.fileno(), stat.S_IMODE(previous.st_mode))
                if (previous.st_uid, previous.st_gid) != (os.geteuid(), os.getegid()):
                    try:
                        os.fchown(handle.fileno(), previous.st_uid, previous.st_gid)
                    except OSError:
                        pass                    # not ours to give away: the file becomes the person's own
            else:
                mask = os.umask(0)
                os.umask(mask)
                os.fchmod(handle.fileno(), 0o666 & ~mask)
            os.fsync(handle.fileno())
        if check is not None:
            with open(temporary, "rb") as handle:
                check(handle.read(len(data) + 1))
        if expected is not None and signature(path) != expected:
            raise Problem("changed", f"“{name}” was changed by another program while it was being saved. "
                                     "Nothing was replaced.")
        os.replace(temporary, path)
    except BaseException as error:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        if isinstance(error, OSError):
            raise Problem("io", _write_error(name, folder, error)) from None
        raise
    try:
        directory = os.open(folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory)                 # the new name is on the disk too
        finally:
            os.close(directory)
    except OSError:
        pass
    return signature(path)


def _write_error(name: str, folder: str, error: OSError) -> str:
    if isinstance(error, PermissionError) or error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return f"“{name}” could not be saved: you may not write in {folder}."
    if error.errno == errno.ENOSPC:
        return f"“{name}” could not be saved: there is no space left on that drive."
    if isinstance(error, FileNotFoundError):
        return f"“{name}” could not be saved: the folder {folder} is not there."
    return f"“{name}” could not be saved: {error.strerror or error}."
