"""Scanner's window, driven offscreen with the stand-in scanimage: choices, preview, PNG and JPEG, a PDF of
several pages from the feeder, a failure and Cancel. Set BOSWAS_TEST_SHOTS to a folder to keep screenshots
(BOSWAS_TEST_SCHEME=light for the light scheme)."""

from __future__ import annotations

import os
import re
import time
import unittest
from pathlib import Path
from unittest import mock

import scanner_fixtures as fx

try:
    from boswas_fluent import testing
    from PySide6.QtCore import QCoreApplication
    PYSIDE = True
except ImportError:                     # the suite runs without PySide6 too
    PYSIDE = False

if PYSIDE:
    from boswas_apps.scanner import output, sane
    from boswas_apps.scanner.window import ScannerWindow
    BASE = testing.FluentTestCase
else:
    BASE = unittest.TestCase

SHOTS = os.environ.get("BOSWAS_TEST_SHOTS")
SCHEME = "light" if os.environ.get("BOSWAS_TEST_SCHEME") == "light" else "dark"


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class WindowTest(BASE):
    scheme = SCHEME

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(sane, "SCANIMAGE", fx.install(self.tmp))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env = fx.environ_for(self.tmp, XDG_RUNTIME_DIR=os.environ["XDG_RUNTIME_DIR"])

    def window(self, **extra) -> "ScannerWindow":
        window = ScannerWindow([], environ=dict(self.env, **extra))
        window.ask = lambda *a, **k: True
        window.opened = []
        window.open_path = lambda path: window.opened.append(str(path)) or True
        self.show(window, 1080, 720)
        self.settle(window)
        return window

    def settle(self, window, until=None, seconds: float = 20.0) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            window.worker.wait(50) if hasattr(window.worker, "wait") else None
            QCoreApplication.processEvents()
            testing.process()
            if (until() if until is not None else not window.busy_text and window.job is None):
                QCoreApplication.processEvents()
                return
            time.sleep(0.02)

    def shot(self, window, name: str) -> None:
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            window.grab().save(str(Path(SHOTS) / f"scanner-{name}-{SCHEME}.png"))

    def test_choices_preview_and_pictures(self):
        w = self.window()
        self.assertEqual([w.scanner_box.itemText(i) for i in range(w.scanner_box.count())],
                         ["Office MFP M426", "Epson Perfection V39"])
        self.assertEqual([w.source_box.itemText(i) for i in range(w.source_box.count())],
                         ["Flatbed", "Feeder", "Feeder (both sides)"])
        self.assertEqual(w.mode_box.currentText(), "Colour")
        self.assertEqual(w.resolution_box.currentData(), 300)
        self.assertTrue(w.scan_button.isEnabled())
        self.assertEqual(w.folder, str(self.tmp / "home" / "Pictures" / "Scans"))
        w.preview_button.click()
        self.settle(w)
        self.assertIsNotNone(w.preview.image)
        last = fx.calls(self.tmp / "calls.log")[-1]
        self.assertIn("75", last, "the preview is quick and coarse")
        self.shot(w, "preview")
        w.type_box.setCurrentIndex(w.type_box.findData("png"))
        w.scan_button.click()
        self.settle(w)
        saved = sorted((self.tmp / "home" / "Pictures" / "Scans").iterdir())
        self.assertEqual(len(saved), 1)
        self.assertRegex(saved[0].name, r"^Scan \d{4}-\d{2}-\d{2} \d{6}\.png$")
        self.assertIn("Saved", w.notice.message())
        w.notice_action.click()
        self.assertEqual(w.opened, [w.folder])
        w.type_box.setCurrentIndex(w.type_box.findData("jpeg"))
        w.scan_button.click()
        self.settle(w)
        self.assertEqual(len([p for p in (self.tmp / "home/Pictures/Scans").iterdir() if p.suffix == ".jpg"]), 1)
        # The second scanner: a range of resolutions and three colour modes, no source.
        w.scanner_box.setCurrentIndex(1)
        self.settle(w)
        self.assertEqual(w.source_box.count(), 0)
        self.assertFalse(w.source_box.isEnabled())
        self.assertEqual(w.mode_box.count(), 3)
        self.assertIn(1200, [w.resolution_box.itemData(i) for i in range(w.resolution_box.count())])

    def test_a_pdf_of_several_pages_from_the_feeder(self):
        w = self.window()
        w.type_box.setCurrentIndex(w.type_box.findData("pdf"))
        w.source_box.setCurrentIndex(w.source_box.findData("ADF"))
        w.resolution_box.setCurrentIndex(w.resolution_box.findData(150))
        w.scan_button.click()
        self.settle(w)
        self.assertEqual(len(w.pages), 3)
        self.assertEqual(w.strip.count(), 3)
        self.assertTrue(any(a.startswith("--batch=") for a in fx.calls(self.tmp / "calls.log")[-1]))
        self.assertEqual(w.scan_button.text(), "Scan more")
        self.assertFalse(w.type_box.isEnabled(), "the file type stays while pages wait")
        w.source_box.setCurrentIndex(w.source_box.findData("Flatbed"))
        w.scan_button.click()
        self.settle(w)
        self.assertEqual(len(w.pages), 4)
        self.assertEqual(w.save_button.text(), "Save PDF (4)")
        self.shot(w, "pages")
        w.save_button.click()
        self.settle(w)
        pdfs = list((self.tmp / "home/Pictures/Scans").glob("*.pdf"))
        self.assertEqual(len(pdfs), 1)
        data = pdfs[0].read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertEqual(len(re.findall(rb"/Type\s*/Page[^s]", data)), 4)
        self.assertEqual(w.pages, [])
        self.assertTrue(w.strip.isHidden())
        self.assertEqual(list((self.tmp / "home/Pictures/Scans").glob(".*part")), [], "no temporary file is left")

    def test_failure_and_cancel(self):
        w = self.window(FAKE_SCANIMAGE_FAIL="Device busy")
        w.scan_button.click()
        self.settle(w)
        self.assertIn("busy", w.notice.message())
        self.assertTrue(w.notice_action.isHidden())
        w.environ["FAKE_SCANIMAGE_FAIL"] = ""
        w.environ["FAKE_SCANIMAGE_SLOW"] = "30"
        self.assertTrue(w.scan_button.isEnabled(), w.notice.message())
        w.scan_button.click()
        self.assertIsNotNone(w.job, w.notice.message())
        self.assertFalse(w.cancel_button.isHidden())
        self.assertFalse(w.scan_button.isEnabled())
        w.cancel_button.click()
        self.settle(w)
        self.assertIn("cancelled", w.notice.message())
        self.assertIsNone(w.job)

    def test_no_scanner(self):
        with mock.patch.object(sane, "SCANIMAGE", str(self.tmp / "absent")):
            w = self.window()
        self.assertIn("sane-utils", w.notice.message())
        self.assertFalse(w.scan_button.isEnabled())

    def test_work_folder_is_removed_on_close(self):
        w = self.window()
        folder = w.work.path
        self.assertTrue(os.path.isdir(folder))
        w.close()
        self.assertFalse(os.path.exists(folder))


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class OutputTest(BASE):
    def test_page_sizes_and_limits(self):
        fake = fx.install(self.tmp)
        env = fx.environ_for(self.tmp)
        target = str(self.tmp / "a.png")
        with mock.patch.object(sane, "SCANIMAGE", fake):
            job = sane.Job(sane.scan_argv(sane.Request("a:b", "", "", 300), sane.Options(), target), env)
            job.start()
            job.wait(30)
        page = output.read_page(target, 300)
        self.assertEqual((page.width, page.height), (30, 42))
        pdf = output.save_pdf([page], str(self.tmp / "out.pdf"))
        self.assertTrue(Path(pdf).read_bytes().startswith(b"%PDF"))
        with self.assertRaises(output.OutputError):
            output.save_pdf([page], pdf)
        (self.tmp / "junk.png").write_bytes(b"not a picture")
        with self.assertRaises(output.OutputError):
            output.read_page(str(self.tmp / "junk.png"), 300)
        with mock.patch.object(output, "MAX_PIXELS", 100):
            with self.assertRaises(output.OutputError):
                output.read_page(target, 300)


if __name__ == "__main__":
    unittest.main()
