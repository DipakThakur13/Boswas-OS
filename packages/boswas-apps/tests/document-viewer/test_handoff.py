"""Office documents opened in Document Viewer go to LibreOffice; a PDF with an office extension stays."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pdfgen
from pdfgen import make_pdf

from boswas_apps.document_viewer import handoff

if pdfgen.PYSIDE:
    from boswas_fluent import testing

    from boswas_apps.document_viewer.window import ViewerWindow
    BASE = testing.FluentTestCase
else:
    BASE = unittest.TestCase


class HandoffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_kinds_and_arguments(self):
        docx = self.base / "Budget 2026.DOCX"
        docx.write_bytes(b"PK\x03\x04[Content_Types].xml")
        self.assertEqual(handoff.office_kind(str(docx)), "Word document")
        self.assertEqual(handoff.office_kind(str(self.base / "x.xlsx")), "Excel workbook")
        self.assertEqual(handoff.office_kind(str(self.base / "x.pptx")), "PowerPoint presentation")
        self.assertEqual(handoff.office_kind(str(self.base / "x.pdf")), "")
        self.assertEqual(handoff.office_kind(str(self.base / "notes.txt")), "")
        disguised = self.base / "really-a-pdf.doc"
        disguised.write_bytes(b"\n%PDF-1.7\n")
        self.assertEqual(handoff.office_kind(str(disguised)), "", "the content says PDF: Document Viewer shows it")
        self.assertEqual(handoff.argv(str(docx)), [handoff.LIBREOFFICE, "--view", str(docx)])
        for bad in ("relative.docx", str(self.base / "missing.docx"), str(self.base), f"{docx}\n"):
            with self.assertRaises(ValueError, msg=bad):
                handoff.argv(bad)

    def test_started_without_a_shell(self):
        docx = self.base / "-rf.docx"
        docx.write_bytes(b"PK")
        with mock.patch.object(handoff.subprocess, "Popen") as popen:
            handoff.hand_off(str(docx))
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [handoff.LIBREOFFICE, "--view", str(docx)], "an absolute path is never an option")
        self.assertTrue(kwargs["start_new_session"])
        self.assertNotIn("shell", kwargs)


@unittest.skipUnless(pdfgen.PYSIDE, "PySide6 with Qt PDF is not installed")
class WindowHandoffTest(BASE):
    def setUp(self):
        super().setUp()
        self._scratch = pdfgen.enter_scratch_directory()
        self.addCleanup(lambda: pdfgen.leave_scratch_directory(self._scratch))

    def window(self, available: bool = True) -> "ViewerWindow":
        window = ViewerWindow([])
        window.handed = []
        window.hand_off = lambda path: window.handed.append(path)
        window.office_available = lambda: available
        self.show(window, 1180, 800)
        testing.process(20)
        return window

    def test_office_documents_go_to_libreoffice(self):
        docx = self.tmp / "Minutes.docx"
        docx.write_bytes(b"PK\x03\x04")
        report = make_pdf(self.tmp / "Report.pdf", 2)
        window = self.window()
        self.assertIsNone(window.open_document(str(docx)))
        self.assertEqual(window.handed, [str(docx)])
        self.assertEqual(window.tabs, [])
        self.assertIn("opens in LibreOffice", window.banner.message())
        self.assertIsNotNone(window.open_document(str(report)))
        self.assertEqual(len(window.tabs), 1)

    def test_without_libreoffice(self):
        xlsx = self.tmp / "Sales.xlsx"
        xlsx.write_bytes(b"PK\x03\x04")
        window = self.window(available=False)
        window.open_document(str(xlsx))
        self.assertEqual(window.handed, [])
        self.assertIn("not installed", window.banner.message())
        self.assertEqual(window.tabs, [])


if __name__ == "__main__":
    unittest.main()
