"""Highlights and notes in PDF files, without a window: reading, writing, saving, and files that mean harm.

The files are written by ``pdfgen`` and by hand, in the temporary directory of each test; nothing else is
written. Everything that needs pypdf (Debian's python3-pypdf) is skipped where it is not installed. What a file
looks like on the screen after it was written is in test_notes.py.
"""

from __future__ import annotations

import datetime
import os
import random
import re
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

import pdfgen
from pdfgen import make_pdf

from boswas_apps.document_viewer import annotations as an

YELLOW, BLUE = (1.0, 0.855, 0.549), (0.561, 0.867, 0.969)
OTHERS = [
    (0, "/Subtype /Highlight /Rect [72 760 300 776] /QuadPoints [72 776 300 776 72 760 300 760] /C [0 1 0] "
        "/Contents (Check this figure) /T (Bob Example) /M (D:20261201093000+01'00') /NM (bob-1) /Popup 99 0 R"),
    (0, "/Subtype /Text /Rect [400 700 420 720] /Contents (A note from another program) /T (Carol) /F 28 "
        "/M (D:20261115120000Z)"),
    (0, "/Subtype /Underline /Rect [72 600 300 612] /QuadPoints [72 612 300 612 72 600 300 600] /C [1 0 0]"),
    (1, "/Subtype /FreeText /Rect [100 100 300 140] /Contents (Typed on the page) /DA (/Helv 12 Tf 0 g)"),
    (1, "/Subtype /Ink /Rect [50 50 90 90] /InkList [[50 50 90 90]] /F 4"),
    (1, "/Subtype /Text /Rect [10 10 30 30] /Contents (Nobody sees this) /F 2"),
    (2, "direct:/Subtype /Text /Rect [300 300 320 320] /Contents (Written into the list itself)"),
]


def raw_pdf(objects: list[bytes], trailer: bytes = b"/Root 1 0 R") -> bytes:
    """A PDF from the bodies of its objects (numbered from 1), with a plain index."""
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d " % (len(objects) + 1) + trailer + b" >>\nstartxref\n%d\n%%%%EOF\n" % start
    return bytes(out)


def one_page(extra: bytes = b"", more: tuple = (), box: bool = True) -> bytes:
    """A document of one empty page; ``extra`` goes into the page's dictionary, after an A4 /MediaBox unless
    ``box`` is False; ``more`` are objects 4 and on."""
    return raw_pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                    b"<< /Type /Page /Parent 2 0 R " + (b"/MediaBox [0 0 595 842] " if box else b"") + extra + b" >>",
                    *more])


class TextFromOutsideTest(unittest.TestCase):
    def test_clean_is_plain_bounded_text(self):
        self.assertEqual(an.clean("a\x00b\x07c\x1b[31md\x7fe\x9bf"), "abc[31mdef")
        self.assertEqual(an.clean("one\r\ntwo\rthree\u2028four", lines=True), "one\ntwo\nthree\nfour")
        self.assertEqual(an.clean("one\ntwo\t three  four"), "one two three four")
        self.assertEqual(len(an.clean("x" * 100_000)), an.MAX_TEXT)
        self.assertEqual(an.clean("  name \n", 10), "name")
        self.assertEqual(an.clean(b"caf\xe9"), "caf\u00e9")
        for nothing in (None, 12, 1.5, ["a"], {"a": 1}):
            self.assertEqual(an.clean(nothing), "")

    def test_clean_drops_what_turns_text_around(self):
        # "safe" followed by an override that would show the rest backwards, an isolate, a byte order mark.
        self.assertEqual(an.clean("safe\u202egnp.exe\u202c \u2066x\u2069\ufeff"), "safegnp.exe x")
        joined = "\u0915\u094d\u200d\u0937"                                          # a joiner that Hindi needs
        self.assertEqual(an.clean(joined), joined)
        self.assertEqual(an.clean("a\ud800b"), "ab")

    def test_dates(self):
        moment = an.parse_date("D:20261201093000+01'00'")
        self.assertEqual(moment.utcoffset(), datetime.timedelta(hours=1))
        self.assertEqual((moment.year, moment.month, moment.day, moment.hour, moment.minute), (2026, 12, 1, 9, 30))
        self.assertEqual(an.parse_date("D:2026").month, 1)
        self.assertEqual(an.parse_date("20261115120000Z").tzinfo, datetime.timezone.utc)
        for wrong in ("", "yesterday", "D:20261340000000", "D:20260230", None, 5, "D:20260101000000+99'00'"):
            self.assertIsNone(an.parse_date(wrong), wrong)
            self.assertEqual(an.date_text(wrong), "")
        self.assertRegex(an.date_text("D:20261201093000+01'00'"), r"^2026-12-01 \d\d:\d\d$")
        self.assertEqual(an.date_text("D:20261201093000"), "2026-12-01 09:30")      # without a zone: as written
        stamp = an.pdf_date(datetime.datetime(2026, 12, 29, 20, 15, 7, tzinfo=datetime.timezone.utc))
        self.assertEqual(stamp, "D:20261229201507Z")
        self.assertEqual(an.parse_date(stamp).hour, 20)

    def test_colours_have_names(self):
        for colour, name in (((1, 1, 0), "Yellow"), ((0, 1, 0), "Green"), ((0, 0, 1), "Blue"), ((1, 0, 0), "Red"),
                             ((1, 0.5, 0), "Orange"), ((1, 0.4, 0.8), "Pink"), ((0.6, 0.2, 0.9), "Purple"),
                             ((0.5, 0.5, 0.5), "Grey"), ((1, 1, 1), "White"), ((0, 0, 0), "Black"),
                             (YELLOW, "Yellow"), (BLUE, "Blue")):
            self.assertEqual(an.colour_name(colour), name, colour)
        self.assertEqual(an.colour_name(None), "")
        self.assertEqual(an.colour_name((0.2, 0.3, 0.9), (("Ink", (0.2, 0.3, 0.9)),)), "Ink")
        note = an.note(1, 0, 10, 10, BLUE, "x")
        self.assertEqual((note.title(), an.highlight(2, 0, [(1, 1, 5, 5)], YELLOW).title()),
                         ("Blue note", "Yellow highlight"))

    def test_pieces_of_a_line_become_one_rectangle(self):
        pieces = [(100, 50, 40, 12), (140, 50.5, 60, 11.5), (72, 66, 300, 12), (205, 50, 30, 12), (72, 82, 0, 12)]
        self.assertEqual(an.lines_of(pieces), [(100, 50, 135, 12), (72, 66, 300, 12)])
        self.assertEqual(an.lines_of([]), [])
        # A rectangle per letter, each as high as the letter: b, u, d, g with its tail, e, t; then the next line.
        letters = [(112, 128, 7, 10), (121, 130, 6, 8), (129, 128, 7, 10), (137, 130, 7, 11), (146, 130, 7, 8),
                   (154, 128, 4, 10), (112, 144, 7, 10), (121, 146, 6, 8)]
        self.assertEqual(an.lines_of(letters), [(112, 128, 46, 13), (112, 144, 15, 10)])
        # Two columns side by side are two pieces, not one bar across the gap between them.
        self.assertEqual(an.lines_of([(72, 100, 150, 12), (330, 100, 150, 12)]),
                         [(72, 100, 150, 12), (330, 100, 150, 12)])
        with self.assertRaises(ValueError):
            an.highlight(1, 0, [(1, 1, 0, 5)], YELLOW)

    def test_places_convert_both_ways_on_turned_and_cropped_pages(self):
        for rotate in (0, 90, 180, 270):
            geometry = an.Geometry(50.0, 100.0, 500.0, 800.0, rotate)
            width, height = geometry.size()
            self.assertEqual((width, height), (700.0, 450.0) if rotate in (90, 270) else (450.0, 700.0))
            for point in ((0.0, 0.0), (width, height), (12.5, 300.25)):
                there = geometry.to_file(*point)
                self.assertTrue(50 <= there[0] <= 500 and 100 <= there[1] <= 800, (rotate, point, there))
                back = geometry.to_view(*there)
                self.assertAlmostEqual(back[0], point[0])
                self.assertAlmostEqual(back[1], point[1])
            rect = (20.0, 30.0, 100.0, 12.0)
            self.assertEqual([round(value, 6) for value in geometry.view_rect(geometry.corners(rect))], list(rect))


@unittest.skipUnless(pdfgen.PYPDF, "pypdf is not installed")
class Case(unittest.TestCase):
    def setUp(self) -> None:
        self._scratch = pdfgen.enter_scratch_directory()
        self.addCleanup(lambda: self.assertEqual(pdfgen.leave_scratch_directory(self._scratch), [],
                                                 "something was written into the working directory"))
        self._tmp = tempfile.TemporaryDirectory(prefix="bw-notes-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def read(self, path, password: str = "", pages: int | None = None) -> an.Source:
        return an.read(Path(path).read_bytes(), password, pages)

    def kinds(self, source: an.Source) -> list[tuple]:
        return [(item.page, item.label, item.text) for item in source.annotations]


class ReadTest(Case):
    def test_annotations_of_other_programs(self):
        path = make_pdf(self.tmp / "a.pdf", 3, annotations=OTHERS, links=[(0, (72, 60, 300, 16), 2)])
        source = self.read(path, "", 3)
        self.assertEqual(self.kinds(source), [
            (0, "Highlight", "Check this figure"), (0, "Note", "A note from another program"), (0, "Underline", ""),
            (1, "Text box", "Typed on the page"), (1, "Drawing", ""), (2, "Note", "Written into the list itself")])
        first, second, third, box = source.annotations[:4]
        self.assertEqual((first.kind, first.author, first.name, first.colour), (an.HIGHLIGHT, "Bob Example", "bob-1",
                                                                                (0.0, 1.0, 0.0)))
        self.assertEqual(first.rects, ((72.0, 66.0, 228.0, 16.0),))               # from the top of an A4 page
        self.assertRegex(first.modified, r"^2026-12-01 \d\d:\d\d$")
        self.assertEqual((second.kind, second.author, second.rects), (an.NOTE, "Carol", ((400.0, 122.0, 20.0, 20.0),)))
        self.assertTrue(first.editable and second.editable)
        self.assertEqual((third.kind, third.editable, box.kind, box.editable), (an.OTHER, False, an.OTHER, False))
        self.assertEqual((source.refusal, source.signed, source.encrypted, source.truncated), ("", False, False, False))
        self.assertEqual([len(page.items) for page in source.pages], [4, 3, 1])  # the link and the hidden one stay

    def test_strings_of_a_file_are_plain_bounded_text(self):
        long_text = "x" * 9000
        hostile = [
            (0, "/Subtype /Text /Rect [10 10 30 30] /Contents (one\\000two\\033[2Jthree\\r\\nfour) "
                "/T (Eve\\nline two\\007) /M (not a date <script>) /NM (a\\tb)"),
            (0, f"/Subtype /Text /Rect [40 10 60 30] /Contents ({long_text}) /T ({'n' * 500})"),
            # UTF-16 with an override that would show "exe.gnp" as "png.exe" in a list.
            (0, "/Subtype /Text /Rect [70 10 90 30] /Contents <FEFF0073006100660065202E0067006E0070002E006500780065>"),
            (0, "/Subtype /Text /Rect [100 10 120 30] /Contents 42 /T [1 2] /M << /A 1 >> /C (red)"),
        ]
        source = self.read(make_pdf(self.tmp / "h.pdf", 1, annotations=hostile))
        first, second, third, fourth = source.annotations
        self.assertEqual(first.text, "onetwo[2Jthree\nfour")
        self.assertEqual((first.author, first.modified, first.name), ("Eve line two", "", "a b"))
        self.assertEqual((len(second.text), len(second.author)), (an.MAX_TEXT, an.MAX_NAME))
        self.assertEqual(third.text, "safegnp.exe")
        self.assertEqual((fourth.text, fourth.author, fourth.modified, fourth.colour), ("", "", "", None))
        for item in source.annotations:
            for value in (item.text, item.author, item.modified, item.name, item.label):
                self.assertNotRegex(value, r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e]")

    def test_numbers_of_a_file_are_checked_before_they_are_places(self):
        odd = [
            (0, "/Subtype /Highlight /Rect [72 700 300 716] /QuadPoints [72 716 300 716 72 700]"),      # not eight
            (0, "/Subtype /Highlight /Rect [1e30 0 2e30 10] /QuadPoints [1e30 1 2e30 1 1e30 0 2e30 0]"),
            (0, "/Subtype /Text /Rect [(a) (b) (c) (d)]"),
            (0, "/Subtype /Text /Rect [5000 5000 5020 5020] /Contents (far outside the page)"),
            (0, "/Subtype /Text /Rect [10 10 30]"),
            (0, "/Subtype /Text /Rect [30 30 10 10] /C [2 0 0]"),                                       # upside down
        ]
        source = self.read(make_pdf(self.tmp / "n.pdf", 1, annotations=odd))
        self.assertEqual(len(source.annotations), 6)
        first, *without, last = source.annotations
        self.assertEqual(first.rects, ((72.0, 126.0, 228.0, 16.0),))                 # its /Rect, the quads being odd
        for item in without:
            self.assertEqual((item.rects, item.placed, item.editable), ((), False, False))
        self.assertEqual((last.rects, last.colour), (((10.0, 812.0, 20.0, 20.0),), None))

    def test_a_page_in_other_units_or_boxes_gets_no_new_annotations(self):
        data = one_page(b"/UserUnit 2 /Annots [<< /Type /Annot /Subtype /Text /Rect [10 10 30 30] /Contents (n) >>]")
        source = an.read(data, "", 1)
        self.assertIsNone(source.pages[0].geometry)
        self.assertFalse(source.can_annotate(0))
        self.assertEqual([(item.placed, item.editable) for item in source.annotations], [(False, False)])
        for page, expected in ((b"/MediaBox [0 0 595 842] /Rotate null", (595.0, 842.0)),
                               (b"/Rotate -90", (792.0, 612.0)),                   # no box of its own: Letter
                               (b"/MediaBox [595 842 0 0] /CropBox null /Rotate 450", (842.0, 595.0))):
            self.assertEqual(an.read(one_page(page, box=False)).pages[0].geometry.size(), expected, page)
        plain = self.read(make_pdf(self.tmp / "p.pdf", 2, annotations=OTHERS[:1]))
        plain.match_sizes([(595.0, 842.0), (300.0, 300.0)])                         # the viewer shows page 2 otherwise
        self.assertTrue(plain.can_annotate(0))
        self.assertFalse(plain.can_annotate(1))
        self.assertTrue(plain.annotations[0].placed)

    def test_protected_files(self):
        locked = make_pdf(self.tmp / "locked.pdf", 2, password="s3cret")
        source = self.read(locked, "s3cret", 2)
        self.assertEqual((source.encrypted, source.refusal), (True, ""))
        for wrong in ("", "nope"):
            with self.assertRaises(an.Problem) as caught:
                self.read(locked, wrong, 2)
            self.assertEqual(caught.exception.kind, "password")
        limited = make_pdf(self.tmp / "limited.pdf", 2, password="s3cret", permissions=pdfgen.NO_ANNOTATING,
                           owner="the-author", annotations=None)
        self.assertEqual(self.read(limited, "the-author", 2).refusal, "")            # the author may
        source = self.read(limited, "s3cret", 2)
        self.assertIn("does not allow", source.refusal)
        self.assertFalse(source.can_annotate(0))
        changes = an.Changes(source)
        changes.add(an.note(changes.next_key(), 0, 10, 10, BLUE, "no"))
        with self.assertRaises(an.Problem) as caught:
            changes.data()
        self.assertEqual(caught.exception.kind, "refused")

    def test_a_signed_file_is_recognised(self):
        self.assertTrue(self.read(make_pdf(self.tmp / "s.pdf", 2, signed=True)).signed)
        self.assertFalse(self.read(make_pdf(self.tmp / "u.pdf", 2)).signed)
        self.assertEqual(self.kinds(self.read(self.tmp / "s.pdf")), [])              # its field is no note

    def test_what_is_refused_says_why(self):
        good = make_pdf(self.tmp / "g.pdf", 3).read_bytes()
        with self.assertRaises(an.Problem) as caught:
            an.read(good, "", 4)                                                     # the viewer shows four pages
        self.assertEqual(caught.exception.kind, "pages")
        with mock.patch.object(an, "MAX_BYTES", 1000), self.assertRaises(an.Problem) as caught:
            an.read(good)
        self.assertEqual(caught.exception.kind, "too-large")
        self.assertIn("up to", str(caught.exception))
        with mock.patch.object(an, "MAX_BYTES", 1000), self.assertRaises(an.Problem) as caught:
            an.read_file(str(self.tmp / "g.pdf"))
        self.assertEqual(caught.exception.kind, "too-large")
        for junk in (b"", b"%PDF-1.7\nnothing useful here\n", b"\x00" * 4096, b"<html>not a pdf</html>"):
            with self.assertRaises(an.Problem) as caught:
                an.read(junk)
            self.assertEqual(caught.exception.kind, "unreadable")
            self.assertNotIn("Traceback", str(caught.exception))
        with self.assertRaises(an.Problem) as caught:
            an.read_file(str(self.tmp / "missing.pdf"))
        self.assertEqual(caught.exception.kind, "io")

    def test_a_document_with_too_many_annotations_is_listed_in_part_and_not_changed(self):
        path = make_pdf(self.tmp / "many.pdf", 2, annotations=[
            (page, f"/Subtype /Text /Rect [10 {10 + 3 * n} 30 {30 + 3 * n}] /Contents (n{n})") for page in (0, 1)
            for n in range(4)])
        with mock.patch.object(an, "MAX_LISTED", 5):
            source = self.read(path)
        self.assertEqual((len(source.annotations), source.truncated), (5, True))
        self.assertIn("more than 5", source.refusal)
        self.assertFalse(any(item.editable for item in source.annotations))
        with mock.patch.object(an, "MAX_PAGE_ITEMS", 3):
            source = self.read(path)
        self.assertEqual((source.annotations, [page.writable for page in source.pages]), ([], [False, False]))

    def test_a_damaged_end_of_file_refuses_writing_and_still_lists(self):
        data = make_pdf(self.tmp / "d.pdf", 2, annotations=OTHERS[:2]).read_bytes()
        cut = data[:data.rindex(b"startxref")] + b"startxref\n17\n%%EOF\n"           # points into nowhere
        source = an.read(cut)
        self.assertEqual(len(source.annotations), 2)
        self.assertEqual(source.refusal, an.DAMAGED)
        self.assertFalse(any(item.editable for item in source.annotations))


class WriteTest(Case):
    def changed(self, path, password: str = "", **options) -> tuple[an.Source, an.Changes]:
        source = self.read(path, password)
        return source, an.Changes(source)

    def test_round_trip_of_a_highlight_and_a_note(self):
        path = make_pdf(self.tmp / "a.pdf", 3)
        source, changes = self.changed(path)
        when = datetime.datetime(2026, 12, 29, 20, 15, tzinfo=datetime.timezone.utc)
        changes.add(an.highlight(changes.next_key(), 1, [(73, 63, 150, 12), (223, 63, 161, 12), (73, 79, 224, 12)],
                                 YELLOW, "Ask finance", when=when))
        changes.add(an.note(changes.next_key(), 2, 420, 100, BLUE, "A note\nwith two lines, \u00fcml\u00e4ut and "
                            "\u0939\u093f\u0928\u094d\u0926\u0940", when=when))
        self.assertEqual(changes.summary(), "1 highlight and 1 note added")
        data = changes.data()
        self.assertTrue(data.startswith(source.data), "the file as it was is not the start of the new one")
        self.assertEqual(path.read_bytes(), source.data)                             # nothing was written anywhere
        an.verify(data, "", 3, changes.items)
        back = an.read(data, "", 3)
        mark, note = back.annotations
        self.assertEqual((mark.page, mark.kind, mark.text, mark.colour), (1, an.HIGHLIGHT, "Ask finance", YELLOW))
        self.assertEqual(mark.rects, ((73.0, 63.0, 311.0, 12.0), (73.0, 79.0, 224.0, 12.0)))    # one per line
        self.assertEqual((note.page, note.kind, note.rects, note.colour), (2, an.NOTE, ((420.0, 100.0, 18.0, 18.0),),
                                                                          (0.561, 0.867, 0.969)))
        self.assertEqual(note.text, "A note\nwith two lines, \u00fcml\u00e4ut and \u0939\u093f\u0928\u094d\u0926\u0940")
        self.assertTrue(mark.editable and note.editable)
        self.assertEqual((mark.author, note.author), ("", ""))
        self.assertTrue(mark.name.startswith("boswas-") and note.name.startswith("boswas-") and mark.name != note.name)
        added = data[len(source.data):]
        for wanted in (b"/Subtype /Highlight", b"/QuadPoints", b"/Subtype /Text", b"/AP", b"/BM /Multiply", b"/NM",
                       b"D\\07220261229201500Z", b"/Prev", b"%%EOF"):
            self.assertIn(wanted, added)
        self.assertNotIn(b"/T ", added)                                              # no name was asked for

    def test_a_name_is_written_only_when_it_is_given(self):
        path = make_pdf(self.tmp / "a.pdf", 1)
        _source, changes = self.changed(path)
        changes.add(an.note(changes.next_key(), 0, 10, 10, BLUE, "signed", "Ada Lovelace\nx"))
        changes.add(an.highlight(changes.next_key(), 0, [(73, 63, 100, 12)], YELLOW))
        back = an.read(changes.data())
        self.assertEqual(sorted(item.author for item in back.annotations), ["", "Ada Lovelace x"])
        self.assertEqual(changes.data().count(b"/T "), 1)

    def test_without_a_change_the_bytes_are_the_file(self):
        source, changes = self.changed(make_pdf(self.tmp / "a.pdf", 2, annotations=OTHERS[:3]))
        self.assertIs(changes.data(), source.data)
        changes.add(an.note(changes.next_key(), 0, 10, 10, BLUE, "x"))
        self.assertIsNot(changes.data(), source.data)
        changes.undo()
        self.assertIs(changes.data(), source.data)
        self.assertFalse(changes.changed)

    def test_everything_else_in_the_file_stays(self):
        import pypdf
        path = make_pdf(self.tmp / "a.pdf", 4, annotations=OTHERS, links=[(0, (72, 60, 300, 16), 3)],
                        outline=[("Introduction", 0, []), ("Results", 2, [("Costs", 3, [])])],
                        info={"Title": "Annual report 2026", "Author": "Finance"})
        source, changes = self.changed(path)
        changes.add(an.highlight(changes.next_key(), 0, [(73, 200, 150, 12)], YELLOW, "new"))
        changes.add(an.note(changes.next_key(), 3, 30, 30, BLUE, "on a page without any"))
        data = changes.data()
        self.assertTrue(data.startswith(source.data))
        before, after = pypdf.PdfReader(str(path)), pypdf.PdfReader(pdfgen_bytes(data))
        self.assertEqual(len(after.pages), 4)
        self.assertEqual(after.metadata.title, "Annual report 2026")
        self.assertEqual([(entry if isinstance(entry, list) else entry.title) for entry in _flat(after.outline)],
                         ["Introduction", "Results", "Costs"])
        for number in range(4):
            self.assertEqual(after.pages[number].extract_text(), before.pages[number].extract_text())
            old = [_written(entry.get_object()) for entry in before.pages[number].get("/Annots", [])]
            new = [_written(entry.get_object()) for entry in after.pages[number].get("/Annots", [])]
            self.assertEqual(new[:len(old)], old, f"the annotations of page {number + 1} changed")
        self.assertEqual([len(page.get("/Annots", [])) for page in after.pages], [5, 3, 1, 1])
        self.assertEqual(self.kinds(an.read(data))[:3], self.kinds(source)[:3])

    def test_change_and_remove_what_was_in_the_file(self):
        extra = [*OTHERS[:3], (0, "/Subtype /Popup /Rect [300 700 500 800] /Parent 5 0 R"),
                 (0, "/Subtype /Text /Rect [20 20 40 40] /Contents (I agree) /IRT 10 0 R"),
                 (0, "/Subtype /Text /Rect [50 20 70 40] /Contents (So do I) /RC (<body>rich</body>)")]
        path = make_pdf(self.tmp / "a.pdf", 1, annotations=extra)
        data = path.read_bytes()
        # The object numbers pdfgen gave: make the pop-up and the reply point at the highlight.
        highlight = int(re.search(rb"(\d+) 0 obj\n<< /Type /Annot /Subtype /Highlight", data).group(1))
        pop_up = int(re.search(rb"(\d+) 0 obj\n<< /Type /Annot /Subtype /Popup", data).group(1))
        data = data.replace(b"/Popup 99 0 R", b"/Popup %2d 0 R" % pop_up)
        data = data.replace(b"/IRT 10 0 R", b"/IRT %2d 0 R" % highlight)
        source = an.read(data)
        self.assertEqual([item.label for item in source.annotations],
                         ["Highlight", "Note", "Underline", "Reply", "Note"])
        changes = an.Changes(source)
        by_text = {item.text: item for item in changes.items}
        self.assertFalse(by_text["I agree"].editable)                                # a reply is not ours to change
        self.assertFalse(changes.remove(by_text[""].key))                            # nor an underline
        self.assertTrue(changes.remove(by_text["Check this figure"].key))
        self.assertTrue(changes.set_text(by_text["So do I"].key, "So do I, mostly"))
        self.assertFalse(changes.set_text(by_text["So do I"].key, "So do I, mostly"))  # the same text: no change
        self.assertEqual(changes.summary(), "1 note changed, 1 highlight and 1 note removed")    # with its reply
        written = changes.data()
        an.verify(written, "", 1, changes.items)
        back = an.read(written)
        self.assertEqual(self.kinds(back), [(0, "Note", "A note from another program"), (0, "Underline", ""),
                                            (0, "Note", "So do I, mostly")])         # the reply and pop-up went too
        self.assertEqual(len(back.pages[0].items), 3)
        self.assertNotIn(b"/RC", written[len(data):])                                # the old text's formatted twin
        self.assertTrue(written.startswith(data))

    def test_lists_that_are_objects_of_their_own_and_entries_written_into_the_list(self):
        path = make_pdf(self.tmp / "a.pdf", 3, annotations=OTHERS, shared_list=True)
        source, changes = self.changed(path)
        self.assertEqual([page.holder is not None for page in source.pages], [True, True, True])
        direct = next(item for item in changes.items if item.text == "Written into the list itself")
        self.assertTrue(changes.set_text(direct.key, "Changed in place"))
        changes.add(an.note(changes.next_key(), 2, 10, 10, BLUE, "second"))
        written = changes.data()
        self.assertNotIn(b"/Type /Page\n", written[len(source.data):])               # only the lists were written again
        self.assertEqual(self.kinds(an.read(written))[-2:], [(2, "Note", "Changed in place"), (2, "Note", "second")])

    def test_a_file_with_a_stream_as_its_index_gets_one(self):
        path = make_pdf(self.tmp / "c.pdf", 3, compressed=True, annotations=OTHERS[:2],
                        outline=[("Introduction", 0, [])], info={"Title": "Packed"})
        source, changes = self.changed(path)
        self.assertTrue(source.stream_index)
        changes.add(an.highlight(changes.next_key(), 2, [(73, 63, 150, 12)], YELLOW, "in a packed file"))
        self.assertTrue(changes.remove(changes.items[0].key))
        written = changes.data()
        added = written[len(source.data):]
        self.assertIn(b"/Type /XRef", added)
        self.assertNotIn(b"trailer", added)
        an.verify(written, "", 3, changes.items)
        self.assertEqual(self.kinds(an.read(written, "", 3)), [(0, "Note", "A note from another program"),
                                                              (2, "Highlight", "in a packed file")])

    def test_an_encrypted_file_stays_encrypted(self):
        path = make_pdf(self.tmp / "locked.pdf", 2, password="s3cret", info={"Title": "Secret plans"})
        source, changes = self.changed(path, "s3cret")
        changes.add(an.note(changes.next_key(), 0, 30, 30, BLUE, "The launch code is 0000"))
        changes.add(an.highlight(changes.next_key(), 1, [(73, 63, 150, 12)], YELLOW, "sensitive"))
        written = changes.data()
        added = written[len(source.data):]
        self.assertNotIn(b"launch code", added)                                      # not in the clear
        self.assertNotIn(b"sensitive", added)
        self.assertIn(b"/Encrypt", added)
        an.verify(written, "s3cret", 2, changes.items)
        with self.assertRaises(an.Problem):
            an.read(written, "wrong", 2)
        back = an.read(written, "s3cret", 2)
        self.assertEqual(self.kinds(back), [(0, "Note", "The launch code is 0000"), (1, "Highlight", "sensitive")])
        again = an.Changes(back)                                                     # and once more on top of it
        self.assertTrue(again.set_text(again.items[0].key, "Changed"))
        self.assertEqual(self.kinds(an.read(again.data(), "s3cret", 2))[0], (0, "Note", "Changed"))

    def test_files_another_program_wrote_and_encrypted_with_aes(self):
        """pypdf's own writer stands in for another program: it lays a file out its way, and encrypts it with
        RC4 or AES. What is added must come back under either password, and not be readable without one."""
        import pypdf
        plain = make_pdf(self.tmp / "plain.pdf", 3, info={"Title": "From elsewhere"}, outline=[("One", 0, [])])
        done = []
        for algorithm in ("RC4-128", "AES-128", "AES-256"):
            writer = pypdf.PdfWriter(clone_from=str(plain))
            try:
                writer.encrypt("user-pw", "owner-pw", algorithm=algorithm)
                target = self.tmp / f"{algorithm}.pdf"
                with open(target, "wb") as handle:
                    writer.write(handle)
            except pypdf.errors.DependencyError:                                     # no AES library is installed
                continue
            data = target.read_bytes()
            for password in ("user-pw", "owner-pw"):
                changes = an.Changes(an.read(data, password, 3))
                changes.add(an.note(changes.next_key(), 0, 30, 30, BLUE, "The launch code is 0000 \u00e9\u0939"))
                changes.add(an.highlight(changes.next_key(), 1, [(73, 63, 150, 12)], YELLOW, "sensitive"))
                written = changes.data()
                self.assertTrue(written.startswith(data))
                self.assertNotIn(b"launch code", written[len(data):], algorithm)
                an.verify(written, password, 3, changes.items)
                self.assertEqual(self.kinds(an.read(written, password, 3)),
                                 [(0, "Note", "The launch code is 0000 \u00e9\u0939"), (1, "Highlight", "sensitive")])
                with self.assertRaises(an.Problem):
                    an.read(written, "", 3)
                after = pypdf.PdfReader(pdfgen_bytes(written), password=password)
                self.assertEqual((after.metadata.title, after.outline[0].title), ("From elsewhere", "One"))
            done.append(algorithm)
        self.assertIn("RC4-128", done)
        if len(done) == 1:
            self.skipTest("no library for AES is installed (python3-cryptography or python3-pycryptodome)")

    def test_places_on_turned_and_cropped_pages(self):
        for rotate in (0, 90, 180, 270):
            path = make_pdf(self.tmp / f"r{rotate}.pdf", 1, rotate=rotate, crop=(50, 100, 500, 800))
            source, changes = self.changed(path)
            self.assertEqual(source.pages[0].geometry.size(), (700.0, 450.0) if rotate in (90, 270) else (450.0, 700.0))
            changes.add(an.highlight(changes.next_key(), 0, [(120, 21, 63, 11)], YELLOW))
            changes.add(an.note(changes.next_key(), 0, 20, 40, BLUE, "upright"))
            back = an.read(changes.data())
            self.assertEqual([tuple(round(value, 3) for value in item.rects[0]) for item in back.annotations],
                             [(120, 21, 63, 11), (20, 40, 18, 18)], rotate)

    def test_saved_twice_from_one_session_is_one_update(self):
        path = make_pdf(self.tmp / "a.pdf", 2)
        source, changes = self.changed(path)
        changes.add(an.note(changes.next_key(), 0, 10, 10, BLUE, "first"))
        first = changes.data()
        changes.mark_saved()
        self.assertFalse(changes.changed)
        changes.add(an.note(changes.next_key(), 1, 10, 10, BLUE, "second"))
        self.assertEqual(changes.summary(), "1 note added")                          # compared with the file on disk
        second = changes.data()
        self.assertEqual(second.count(b"%%EOF"), source.data.count(b"%%EOF") + 1)
        self.assertEqual(first.count(b"%%EOF"), second.count(b"%%EOF"))
        changes.undo()
        changes.undo()
        self.assertTrue(changes.changed)                                             # the file on disk has a note
        self.assertEqual(changes.summary(), "1 note removed")
        self.assertIs(changes.data(), source.data)                                   # and it is gone from the bytes

    def test_undo_redo_and_what_a_save_would_write(self):
        _source, changes = self.changed(make_pdf(self.tmp / "a.pdf", 2, annotations=OTHERS[:2]))
        self.assertFalse(changes.can_undo() or changes.can_redo() or changes.changed)
        self.assertEqual(changes.summary(), "")
        mark = an.highlight(changes.next_key(), 1, [(73, 63, 150, 12)], YELLOW)
        changes.add(mark)
        changes.add(an.highlight(changes.next_key(), 1, [(73, 79, 150, 12)], YELLOW))
        self.assertTrue(changes.set_text(mark.key, "why"))
        self.assertTrue(changes.remove(changes.items[0].key))
        self.assertEqual(changes.summary(), "2 highlights added, 1 highlight removed")
        self.assertEqual(changes.touched(), {0, 1})
        self.assertEqual([item.text for item in changes.items], ["A note from another program", "why", ""])
        for _ in range(4):
            self.assertTrue(changes.undo())
        self.assertFalse(changes.undo())
        self.assertFalse(changes.changed)
        for _ in range(3):
            self.assertTrue(changes.redo())
        self.assertEqual(changes.get(mark.key).text, "why")
        changes.add(an.note(changes.next_key(), 0, 5, 5, BLUE, "new branch"))
        self.assertFalse(changes.can_redo())                                         # a new change ends the redo list
        self.assertEqual(changes.at(1, 80, 68).key, mark.key)
        self.assertIsNone(changes.at(1, 400, 400))
        self.assertEqual(changes.at(0, 10, 10).text, "new branch")
        with mock.patch.object(an, "HISTORY", 5):
            for number in range(12):
                changes.set_text(mark.key, f"text {number}")
            self.assertEqual(len(changes._undo), 5)

    def test_what_was_written_is_read_again_and_compared(self):
        path = make_pdf(self.tmp / "a.pdf", 2)
        source, changes = self.changed(path)
        changes.add(an.note(changes.next_key(), 0, 10, 10, BLUE, "first"))
        data = changes.data()
        an.verify(data, "", 2, changes.items)
        for wrong, pages, items in ((source.data, 2, changes.items), (data, 3, changes.items), (data, 2, []),
                                    (data[:-40], 2, changes.items), (b"%PDF-1.4 junk", 2, changes.items)):
            with self.assertRaises(an.Problem) as caught:
                an.verify(wrong, "", pages, items)
            self.assertEqual(caught.exception.kind, "check")
            self.assertIn("Nothing was replaced", str(caught.exception))

    @unittest.skipUnless(shutil.which("pdfinfo"), "pdfinfo (poppler-utils) is not installed")
    def test_another_reader_accepts_what_was_written(self):
        for name, options, password in (("plain", {}, ""), ("packed", {"compressed": True}, ""),
                                        ("locked", {"password": "s3cret"}, "s3cret"), ("turned", {"rotate": 90}, "")):
            path = make_pdf(self.tmp / f"{name}.pdf", 3, annotations=None if password else OTHERS[1:3], **options)
            _source, changes = self.changed(path, password)
            changes.add(an.highlight(changes.next_key(), 1, [(73, 63, 150, 12)], YELLOW, "note"))
            changes.add(an.note(changes.next_key(), 2, 30, 30, BLUE, "note"))
            out = self.tmp / f"{name}-out.pdf"
            out.write_bytes(changes.data())
            done = subprocess.run([shutil.which("pdfinfo"), *(("-upw", password) if password else ()), str(out)],
                                  capture_output=True, text=True, timeout=60, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertRegex(done.stdout, r"Pages:\s+3\b")
            self.assertNotIn("Error", done.stderr, name)


def pdfgen_bytes(data: bytes):
    import io
    return io.BytesIO(data)


def _written(value) -> bytes:
    """An object of a file as it would be written: what two readers' objects are compared by."""
    import io
    out = io.BytesIO()
    value.write_to_stream(out)
    return out.getvalue()


def _flat(outline: list) -> list:
    found = []
    for entry in outline:
        found.extend(_flat(entry) if isinstance(entry, list) else [entry])
    return found


class SaveTest(Case):
    def test_the_file_is_replaced_whole_and_keeps_its_mode(self):
        target = self.tmp / "folder" / "a.pdf"
        target.parent.mkdir()
        target.write_bytes(b"old")
        os.chmod(target, 0o640)
        before = an.signature(str(target))
        seen = []
        mark = an.write_file(str(target), b"new content", seen.append)
        self.assertEqual(target.read_bytes(), b"new content")
        self.assertEqual(seen, [b"new content"])                                     # the check saw what was written
        self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o640)
        self.assertEqual(os.listdir(target.parent), ["a.pdf"])                       # no temporary file is left
        self.assertEqual(mark, an.signature(str(target)))
        self.assertNotEqual(mark, before)
        fresh = target.parent / "new.pdf"
        mask = os.umask(0o027)
        try:
            an.write_file(str(fresh), b"x")
        finally:
            os.umask(mask)
        self.assertEqual(stat.S_IMODE(os.stat(fresh).st_mode), 0o640)

    def test_a_failed_check_or_write_leaves_the_file_as_it_was(self):
        target = self.tmp / "a.pdf"
        target.write_bytes(b"the original")

        def refuse(_data: bytes) -> None:
            raise an.Problem("check", "not what was meant")

        with self.assertRaises(an.Problem) as caught:
            an.write_file(str(target), b"new content", refuse)
        self.assertEqual(str(caught.exception), "not what was meant")
        self.assertEqual(target.read_bytes(), b"the original")
        self.assertEqual(os.listdir(self.tmp), ["a.pdf"])
        with mock.patch.object(os, "replace", side_effect=OSError(28, "No space left on device")), \
                self.assertRaises(an.Problem) as caught:
            an.write_file(str(target), b"new content")
        self.assertIn("no space left", str(caught.exception))
        self.assertEqual((target.read_bytes(), os.listdir(self.tmp)), (b"the original", ["a.pdf"]))
        with self.assertRaises(an.Problem) as caught:
            an.write_file(str(self.tmp / "missing" / "a.pdf"), b"x")
        self.assertIn("is not there", str(caught.exception))
        self.assertNotIn("Traceback", str(caught.exception))
        folder = self.tmp / "folder.pdf"
        folder.mkdir()
        with self.assertRaises(an.Problem) as caught:
            an.write_file(str(folder), b"x")
        self.assertEqual(caught.exception.kind, "special")

    def test_a_file_that_changed_since_the_person_was_asked_is_not_replaced(self):
        target = self.tmp / "a.pdf"
        target.write_bytes(b"the original")
        seen = an.signature(str(target))
        target.write_bytes(b"changed by another program meanwhile")
        with self.assertRaises(an.Problem) as caught:
            an.write_file(str(target), b"new content", None, seen)
        self.assertEqual(caught.exception.kind, "changed")
        self.assertEqual(target.read_bytes(), b"changed by another program meanwhile")
        self.assertEqual(os.listdir(self.tmp), ["a.pdf"])
        an.write_file(str(target), b"new content", None, an.signature(str(target)))
        self.assertEqual(target.read_bytes(), b"new content")

    def test_a_link_is_neither_followed_nor_replaced(self):
        real = self.tmp / "real.pdf"
        real.write_bytes(b"the original")
        link = self.tmp / "link.pdf"
        link.symlink_to(real)
        dangling = self.tmp / "dangling.pdf"
        dangling.symlink_to(self.tmp / "nowhere.pdf")
        for path in (link, dangling):
            with self.assertRaises(an.Problem) as caught:
                an.write_file(str(path), b"new content")
            self.assertEqual(caught.exception.kind, "link")
        self.assertEqual(real.read_bytes(), b"the original")
        self.assertTrue(link.is_symlink() and dangling.is_symlink())
        self.assertFalse((self.tmp / "nowhere.pdf").exists())
        self.assertEqual(sorted(os.listdir(self.tmp)), ["dangling.pdf", "link.pdf", "real.pdf"])

    @unittest.skipIf(os.geteuid() == 0, "root may write anywhere")
    def test_a_folder_that_may_not_be_written(self):
        folder = self.tmp / "closed"
        folder.mkdir()
        target = folder / "a.pdf"
        target.write_bytes(b"the original")
        os.chmod(folder, 0o500)
        try:
            with self.assertRaises(an.Problem) as caught:
                an.write_file(str(target), b"new content")
        finally:
            os.chmod(folder, 0o700)
        self.assertIn("may not write", str(caught.exception))
        self.assertEqual(target.read_bytes(), b"the original")


class HostileFilesTest(Case):
    """Files made to waste time or memory, and files that are merely broken: an answer comes, soon, and it is
    a list of annotations or a ``Problem``."""

    def outcome(self, data: bytes, password: str = "", seconds: float = 5.0):
        started = time.monotonic()
        try:
            result = an.bounded(an.read, seconds * 1.1 + 0.2, data, password, None, seconds)
        except an.Problem as problem:
            result = problem
        self.assertLess(time.monotonic() - started, seconds + 4)
        return result

    def test_the_time_limit_stops_what_does_not_stop_itself(self):
        def forever() -> None:
            while True:
                pass

        started = time.monotonic()
        with self.assertRaises(an.Problem) as caught:
            an.bounded(forever, 0.3)
        self.assertEqual(caught.exception.kind, "slow")
        self.assertLess(time.monotonic() - started, 3)

        def fails() -> None:
            raise RuntimeError("from inside")

        with self.assertRaises(an.Problem) as caught:
            an.bounded(fails, 5)
        self.assertEqual((caught.exception.kind, str(caught.exception)), ("unreadable", an.UNREADABLE))
        self.assertEqual(an.bounded(lambda value: value * 2, 5, 21), 42)

    @unittest.skipUnless(os.path.exists("/proc/self/statm"), "no /proc to measure memory with")
    def test_the_memory_limit_stops_what_keeps_growing(self):
        def hog() -> None:
            kept = []
            while True:
                kept.append(b"\x01" * (8 * an.MIB))
                time.sleep(0.01)

        started = time.monotonic()
        with self.assertRaises(an.Problem):
            an.bounded(hog, 30, growth=96 * an.MIB)
        self.assertLess(time.monotonic() - started, 10)

    def test_an_index_that_points_at_itself(self):
        data = make_pdf(self.tmp / "a.pdf", 2).read_bytes()
        start = int(re.search(rb"startxref\n(\d+)", data).group(1))
        looped = data.replace(b"trailer\n<< ", b"trailer\n<< /Prev %d " % start)
        result = self.outcome(looped, seconds=0.4)
        self.assertIsInstance(result, (an.Source, an.Problem))
        if isinstance(result, an.Problem):
            self.assertIn(result.kind, ("slow", "unreadable"))

    def test_page_trees_that_go_round(self):
        circle = raw_pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R 2 0 R] /Count 2 >>",
                          b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>"])
        self.assertIsInstance(self.outcome(circle), an.Problem)
        # A tree of twenty-four levels in which every level names the next twice: sixteen million pages.
        levels = [b"<< /Type /Pages /Kids [%d 0 R %d 0 R] /Count 2 >>" % (number + 3, number + 3)
                  for number in range(24)]
        wide = raw_pdf([b"<< /Type /Catalog /Pages 2 0 R >>", *levels,
                        b"<< /Type /Page /MediaBox [0 0 595 842] >>"])
        result = self.outcome(wide, seconds=0.4)
        self.assertIsInstance(result, an.Problem)

    def test_a_stream_that_unpacks_to_gigabytes_is_not_unpacked(self):
        an._library()
        import pypdf.filters
        self.assertTrue(hasattr(pypdf.filters, "ZLIB_MAX_OUTPUT_LENGTH")
                        or pypdf.filters.decompress.__module__ == an.__name__, "no limit on unpacking is in effect")
        if hasattr(pypdf.filters, "ZLIB_MAX_OUTPUT_LENGTH"):
            self.skipTest("this pypdf has a limit of its own")
        bomb = zlib.compress(b"\0" * (48 * an.MIB), 9)                               # about 47 KB
        self.assertLess(len(bomb), 64 * 1024)
        with mock.patch.object(an, "MAX_INFLATED", 4 * an.MIB):
            with self.assertRaises(ValueError):
                pypdf.filters.decompress(bomb)
            self.assertEqual(pypdf.filters.decompress(zlib.compress(b"fine")), b"fine")
            head = b"%PDF-1.5\n"
            body = (b"1 0 obj\n<< /Type /XRef /Size 2 /W [1 4 2] /Root 1 0 R /Filter /FlateDecode /Length %d >>\n"
                    b"stream\n" % len(bomb)) + bomb + b"\nendstream\nendobj\n"
            data = head + body + b"startxref\n%d\n%%%%EOF\n" % len(head)
            before = an._grown()
            result = self.outcome(data)
            self.assertIsInstance(result, an.Problem)
            if before:
                self.assertLess(an._grown() - before, 40 * an.MIB)

    def test_deep_nesting_and_absurd_numbers(self):
        deep = one_page(b"/Annots " + b"[" * 6000 + b"]" * 6000)
        self.assertIsInstance(self.outcome(deep), (an.Source, an.Problem))
        nested = one_page(b"/Annots [4 0 R]", (b"<< /Type /Annot /Subtype /Text /Rect [1 1 9 9] /Contents "
                                              + b"<< /A " * 3000 + b"1" + b" >>" * 3000 + b" >>",))
        self.assertIsInstance(self.outcome(nested), (an.Source, an.Problem))
        for page in (b"/MediaBox [0 0 1e308 842]", b"/MediaBox [0 0 99999999999 842]", b"/MediaBox [5 5 5 5]",
                     b"/MediaBox [0 0 595 842] /Rotate 7", b"/MediaBox [0 0 595 842] /Rotate (90)",
                     b"/MediaBox [0 0 595 842] /CropBox [900 900 950 950]"):
            result = self.outcome(raw_pdf([b"<< /Type /Catalog /Pages 2 0 R >>",
                                           b"<< /Type /Pages /Kids [3 0 R] /Count 2147483647 >>",
                                           b"<< /Type /Page /Parent 2 0 R " + page + b" >>"]))
            self.assertIsInstance(result, (an.Source, an.Problem), page)
            if isinstance(result, an.Source) and b"1e308" not in page:               # that one is no number at all
                self.assertFalse(result.can_annotate(0), page)
        huge = an.read(one_page().replace(b"/Size 4 ", b"/Size 2147483647 "))
        self.assertEqual(huge.refusal, an.DAMAGED)                                   # object numbers beyond any reader

    def test_annotations_that_point_at_themselves_and_each_other(self):
        tangled = one_page(b"/Annots 4 0 R", (
            b"[5 0 R 6 0 R 4 0 R 3 0 R 5 0 R 99 0 R null 12 (text) 7 0 R]",
            b"<< /Type /Annot /Subtype /Highlight /Rect [10 10 90 30] /Popup 5 0 R /IRT 6 0 R /Contents 5 0 R >>",
            b"<< /Type /Annot /Subtype /Text /Rect [10 40 30 60] /IRT 5 0 R /Contents (reply) >>",
            b"<< /Type /Annot /Subtype /Text /Rect 7 0 R /C 7 0 R /T 7 0 R /M 7 0 R >>"))
        source = an.read(tangled)
        self.assertEqual([item.label for item in source.annotations], ["Highlight", "Reply", "Note"])
        self.assertEqual([item.editable for item in source.annotations], [False, False, False])
        changes = an.Changes(source)
        changes.add(an.note(changes.next_key(), 0, 100, 100, BLUE, "still works"))
        back = an.read(changes.data())
        self.assertEqual(back.annotations[-1].text, "still works")
        # Taking the first one out takes what answers it along, and ends although they answer each other.
        source.annotations[0] = an.replace(source.annotations[0], editable=True)
        changes = an.Changes(source)
        self.assertTrue(changes.remove(source.annotations[0].key))
        self.assertEqual([item.label for item in an.read(changes.data()).annotations], ["Note"])

    def test_damaged_files_never_hang_or_crash(self):
        """A fuzz run with a fixed seed: every damaged file ends as a list of annotations or as a ``Problem``,
        within its time, and a file that still reads can be written into or says why not."""
        bases = [
            (make_pdf(self.tmp / "plain.pdf", 3, annotations=OTHERS, outline=[("One", 0, [("Two", 1, [])])],
                      links=[(0, (72, 60, 300, 16), 2)], info={"Title": "Fuzz"}).read_bytes(), ""),
            (make_pdf(self.tmp / "packed.pdf", 3, annotations=OTHERS[:3], compressed=True).read_bytes(), ""),
            (make_pdf(self.tmp / "locked.pdf", 2, password="s3cret").read_bytes(), "s3cret"),
        ]
        own = an.Changes(an.read(bases[0][0]))
        own.add(an.highlight(own.next_key(), 1, [(73, 63, 150, 12)], YELLOW, "ours"))
        bases.append((own.data(), ""))                                               # one that was written here
        chance = random.Random(20261229)
        tokens = (b"/Annots", b"/Kids", b"/Count", b"/Rect", b"/QuadPoints", b"/Prev", b"/Size", b"/Root", b"/Length",
                  b"/Parent", b"/Contents", b"/Subtype", b"startxref", b"endobj", b"xref", b" 0 R", b"/Type")
        started = time.monotonic()
        outcomes = {"listed": 0, "refused": 0, "written": 0}
        for round_number in range(600):
            data, password = bases[round_number % len(bases)]
            damaged = bytearray(data)
            for _ in range(chance.randint(1, 3)):
                kind = chance.randrange(7)
                place = chance.randrange(len(damaged))
                if kind == 0:                                                        # cut off
                    del damaged[place:]
                elif kind == 1:                                                      # single bytes
                    for _ in range(chance.randint(1, 8)):
                        damaged[chance.randrange(len(damaged))] = chance.randrange(256)
                elif kind == 2:                                                      # a piece is gone
                    del damaged[place:place + chance.randint(1, 400)]
                elif kind == 3:                                                      # a piece comes twice
                    piece = damaged[place:place + chance.randint(1, 400)]
                    damaged[place:place] = piece
                elif kind == 4:                                                      # a number becomes absurd
                    numbers = list(re.finditer(rb"\d+", bytes(damaged)))
                    if numbers:
                        match = chance.choice(numbers)
                        damaged[match.start():match.end()] = chance.choice(
                            (b"0", b"-1", b"99999999999", b"2147483648", b"1e400", b"3 0 R", b"null"))
                elif kind == 5:                                                      # a key word is damaged or moved
                    token = chance.choice(tokens)
                    spots = [match.start() for match in re.finditer(re.escape(token), bytes(damaged))]
                    if spots:
                        spot = chance.choice(spots)
                        damaged[spot:spot + len(token)] = chance.choice((b"", token * 2, token[::-1], b"/Xx"))
                else:                                                                # noise in the middle
                    damaged[place:place] = bytes(chance.randrange(256) for _ in range(chance.randint(1, 200)))
                if not damaged:
                    damaged = bytearray(b"%")
            result = self.outcome(bytes(damaged), password, seconds=4.0)
            self.assertIsInstance(result, (an.Source, an.Problem), f"round {round_number}")
            if isinstance(result, an.Problem):
                outcomes["refused"] += 1
                self.assertTrue(str(result) and "Traceback" not in str(result))
                continue
            outcomes["listed"] += 1
            for item in result.annotations:
                self.assertLessEqual(len(item.text), an.MAX_TEXT)
                for rect in item.rects:
                    self.assertTrue(all(abs(value) <= 4 * an.MAX_COORDINATE for value in rect))
            changes = an.Changes(result)
            page = next((number for number in range(len(result.pages)) if result.can_annotate(number)), None)
            if page is None:
                continue
            changes.add(an.note(changes.next_key(), page, 10, 10, BLUE, "written into a damaged file"))
            try:
                written = an.bounded(changes.data, 5)
            except an.Problem:
                continue
            self.assertTrue(written.startswith(bytes(damaged)))
            outcomes["written"] += 1
            try:                                                                     # what a save would do next
                an.bounded(an.verify, 5, written, password, len(result.pages), changes.items, 4.0)
            except an.Problem:
                pass
        self.assertLess(time.monotonic() - started, 60)
        self.assertGreater(outcomes["refused"], 20, outcomes)                        # the damage did reach the parser
        self.assertGreater(outcomes["listed"], 20, outcomes)


if __name__ == "__main__":
    unittest.main()
