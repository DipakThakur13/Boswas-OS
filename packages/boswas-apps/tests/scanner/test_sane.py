"""Scanner without widgets: scanimage's output, the argument lists, a scan with the stand-in and with SANE's own
test backend (real scanimage, when installed), and writing PNG, JPEG and PDF."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import scanner_fixtures as fx

from boswas_apps.scanner import sane

AIRSCAN_OPTIONS = ("    --resolution 75|150|300|600dpi [300]\n    --mode Color|Gray [Color]\n"
                   "    --source Flatbed|ADF|ADF Duplex [Flatbed]\n    --three-pass[=(yes|no)] [inactive]\n")
TEST_BACKEND = ("    --mode Gray|Color [Gray]\n    --depth 1|8|16 [8]\n"
                "    --resolution 1..1200dpi (in steps of 1) [50]\n"
                "    --source Flatbed|Automatic Document Feeder [Flatbed]\n"
                "    --three-pass-order RGB|RBG|GBR|GRB|BRG|BGR [inactive]\n")


class ParsingTest(unittest.TestCase):
    def test_scanners(self):
        found = sane.parse_scanners("airscan:e0:HP MFP\tHP\tHP MFP M426\teSCL network scanner\n"
                                    "-evil\tx\ty\tz\nbad line\n" + "a:b\tV\tM\tT\n" * 3)
        self.assertEqual([s.device for s in found], ["airscan:e0:HP MFP", "a:b"])
        self.assertEqual(found[0].title, "HP MFP M426")

    def test_options(self):
        options = sane.parse_options(AIRSCAN_OPTIONS)
        self.assertEqual(options.sources, ("Flatbed", "ADF", "ADF Duplex"))
        self.assertEqual(options.modes, ("Color", "Gray"))
        self.assertEqual(options.resolutions, (75, 150, 300, 600))
        self.assertEqual((options.default_source, options.default_mode, options.default_resolution),
                         ("Flatbed", "Color", 300))
        self.assertEqual(options.feeder_sources(), ("ADF", "ADF Duplex"))
        ranged = sane.parse_options(TEST_BACKEND)
        self.assertEqual(ranged.resolution_range, (1, 1200))
        self.assertEqual(ranged.resolutions, (75, 100, 150, 200, 300, 600, 1200))
        self.assertTrue(ranged.accepts_resolution(400))
        self.assertFalse(ranged.accepts_resolution(20), "below what this program offers")
        self.assertEqual(ranged.feeder_sources(), ("Automatic Document Feeder",))
        self.assertEqual(sane.parse_options("    --mode Color|$(reboot)|Gray [Color]\n").modes, ("Color", "Gray"))
        self.assertEqual([sane.mode_label(m) for m in ("Color", "Gray", "Lineart", "Halftone")],
                         ["Colour", "Greyscale", "Black and white", "Black and white"])
        self.assertEqual([sane.source_label(s) for s in ("Flatbed", "ADF", "ADF Duplex")],
                         ["Flatbed", "Feeder", "Feeder (both sides)"])

    def test_argument_lists_take_only_what_the_device_offers(self):
        options = sane.parse_options(AIRSCAN_OPTIONS)
        request = sane.Request("airscan:e0:HP MFP", "ADF", "Gray", 150)
        self.assertEqual(sane.scan_argv(request, options, "/run/x/page.png"),
                         [sane.SCANIMAGE, "-d", "airscan:e0:HP MFP", "--format=png", "-p", "--mode", "Gray",
                          "--resolution", "150", "--source", "ADF", "-o", "/run/x/page.png"])
        self.assertEqual(sane.scan_argv(request, options, "/run/x/b", batch=True)[-1], "--batch=/run/x/b/page-%04d.png")
        self.assertIn("75", sane.scan_argv(sane.Request("a:b", "", "Color", 600, preview=True), options, "/p"))
        for bad in (sane.Request("-o/etc/x", "", "", 300), sane.Request("a:b", "Tray 9", "", 300),
                    sane.Request("a:b", "", "--help", 300), sane.Request("a:b", "", "", 200)):
            with self.assertRaises(sane.ScanError, msg=bad):
                sane.scan_argv(bad, options, "/p")
        with self.assertRaises(sane.ScanError):
            sane.scan_argv(request, options, "relative.png")
        with self.assertRaises(sane.ScanError):
            sane.options_argv("--all-options")

    def test_folder_and_names(self):
        self.assertEqual(sane.pictures_dir("/home/a", 'XDG_PICTURES_DIR="$HOME/Bilder"\n'), "/home/a/Bilder")
        self.assertEqual(sane.pictures_dir("/home/a", 'XDG_PICTURES_DIR="$HOME/../x"\n'), "/home/a/Pictures")
        self.assertEqual(sane.default_folder({"HOME": "/nonexistent/u"}), "/nonexistent/u/Pictures/Scans")
        with tempfile.TemporaryDirectory() as folder:
            first = sane.file_name(folder, "2026-12-06 101500", "pdf")
            self.assertEqual(os.path.basename(first), "Scan 2026-12-06 101500.pdf")
            Path(first).write_text("x")
            self.assertEqual(os.path.basename(sane.file_name(folder, "2026-12-06 101500", "pdf")),
                             "Scan 2026-12-06 101500 (2).pdf")
            self.assertEqual(os.path.basename(sane.file_name(folder, "2026-12-06 101500", "png", 3)),
                             "Scan 2026-12-06 101500 page 3.png")
        self.assertIn("feeder is empty", sane.friendly("sane_start: Document feeder out of documents"))


class StandInTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        patcher = mock.patch.object(sane, "SCANIMAGE", fx.install(self.base))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env = fx.environ_for(self.base)

    def test_list_options_and_a_feeder_scan(self):
        scanners = sane.parse_scanners(sane.run_query(sane.list_argv(), 10, self.env))
        self.assertEqual(len(scanners), 2)
        options = sane.parse_options(sane.run_query(sane.options_argv(scanners[0].device), 10, self.env))
        work = sane.WorkFolder(self.env)
        self.addCleanup(work.remove)
        self.assertEqual(os.stat(work.path).st_mode & 0o777, 0o700)
        folder = work.new_folder()
        job = sane.Job(sane.scan_argv(sane.Request(scanners[0].device, "ADF", "Color", 150), options, folder,
                                      batch=True), self.env)
        job.start()
        self.assertEqual(job.wait(30), 0)
        self.assertEqual(job.progress, 100.0)
        self.assertEqual([os.path.basename(p) for p in sane.batch_pages(folder)],
                         ["page-0001.png", "page-0002.png", "page-0003.png"])
        self.assertEqual(fx.calls(self.base / "calls.log")[-1][:3], ["-d", scanners[0].device, "--format=png"])

    def test_cancel_and_failure(self):
        options = sane.parse_options(AIRSCAN_OPTIONS)
        slow = dict(self.env, FAKE_SCANIMAGE_SLOW="20")
        job = sane.Job(sane.scan_argv(sane.Request("airscan:e0:Office MFP", "", "Color", 300), options,
                                      str(self.base / "p.png")), slow)
        job.start()
        job.cancel()
        self.assertNotEqual(job.wait(30), 0)
        self.assertTrue(job.cancelled)
        failing = dict(self.env, FAKE_SCANIMAGE_FAIL="Error during device I/O")
        job = sane.Job(sane.scan_argv(sane.Request("airscan:e0:Office MFP", "", "Color", 300), options,
                                      str(self.base / "q.png")), failing)
        job.start()
        self.assertEqual(job.wait(30), 7)
        self.assertEqual(job.error(), "scanimage: sane_start: Error during device I/O")

    def test_missing_scanimage(self):
        with mock.patch.object(sane, "SCANIMAGE", str(self.base / "absent")):
            with self.assertRaises(sane.ScanError) as caught:
                sane.run_query(sane.list_argv(), 10, self.env)
        self.assertIn("sane-utils", str(caught.exception))


@unittest.skipUnless(os.access("/usr/bin/scanimage", os.X_OK), "scanimage (sane-utils) is not installed")
class RealScanimageTest(unittest.TestCase):
    """The same argument lists against SANE's real scanimage and its test backend (a virtual scanner)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        config = Path(self.tmp.name) / "sane.d"
        config.mkdir()
        (config / "dll.conf").write_text("test\n")
        if os.path.exists("/etc/sane.d/test.conf"):
            shutil.copy("/etc/sane.d/test.conf", config / "test.conf")
        self.env = dict(os.environ, SANE_CONFIG_DIR=str(config), HOME=self.tmp.name)
        probe = subprocess.run(["/usr/bin/scanimage", "-L"], env=self.env, capture_output=True, text=True,
                               timeout=60)
        if "test:0" not in probe.stdout:
            self.skipTest("SANE's test backend is not available")

    def test_list_options_scan_and_feeder(self):
        scanners = sane.parse_scanners(sane.run_query(sane.list_argv(), 60, self.env))
        self.assertIn("test:0", [s.device for s in scanners])
        options = sane.parse_options(sane.run_query(sane.options_argv("test:0"), 60, self.env))
        self.assertEqual(options.modes, ("Gray", "Color"))
        self.assertEqual(options.feeder_sources(), ("Automatic Document Feeder",))
        target = str(Path(self.tmp.name) / "page.png")
        job = sane.Job(sane.scan_argv(sane.Request("test:0", "Flatbed", "Color", 75), options, target), self.env)
        job.start()
        self.assertEqual(job.wait(120), 0, job.error())
        with open(target, "rb") as handle:
            self.assertEqual(handle.read(8), b"\x89PNG\r\n\x1a\n")
        folder = Path(self.tmp.name) / "batch"
        folder.mkdir()
        job = sane.Job(sane.scan_argv(sane.Request("test:0", "Automatic Document Feeder", "Gray", 50), options,
                                      str(folder), batch=True), self.env)
        job.start()
        job.wait(300)
        self.assertEqual(len(sane.batch_pages(str(folder))), 10, "the test backend's feeder holds 10 sheets")


if __name__ == "__main__":
    unittest.main()
