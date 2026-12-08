"""extra-sources.py: the sources live-build's source stage leaves out (ADR-0080)."""

import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "extra-sources.py"
spec = importlib.util.spec_from_file_location("extra_sources", SCRIPT)
extra_sources = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extra_sources)

# Lines of a chroot's dpkg log after live-build's binary stage (2026-12-08 build).
DPKG_LOG = """2026-12-08 10:22:52 startup archives unpack
2026-12-08 10:22:52 install gettext-base:amd64 <none> 0.23.1-2
2026-12-08 10:22:52 status half-installed gettext-base:amd64 0.23.1-2
2026-12-08 10:23:01 install shim-signed:amd64 <none> 1.51~1+deb13u1+16.1-2~deb13u1
2026-12-08 10:23:03 install grub-efi-amd64-signed:amd64 <none> 1+2.12+9+deb13u4
2026-12-08 10:23:04 install shim-signed-common:all <none> 1.51~1+deb13u1+16.1-2~deb13u1
2026-12-08 10:23:04 remove shim-signed:amd64 1.51~1+deb13u1+16.1-2~deb13u1 <none>
2026-12-08 10:23:29 install grub-pc-bin:amd64 <none> 2.12-9+deb13u4
2026-12-08 10:23:29 install isolinux:all <none> 3:6.04~git20190206.bf6db5b4+dfsg1-3.1
2026-12-08 10:23:30 install grub-pc-bin:amd64 <none> 2.12-9+deb13u4
"""


class ExtraSourcesTest(unittest.TestCase):
    def test_built_using(self):
        self.assertEqual(extra_sources.parse_built_using("linux (= 6.12.121-1)"), [("linux", "6.12.121-1")])
        self.assertEqual(
            extra_sources.parse_built_using("golang-1.24 (= 1.24.4-1), golang-golang-x-net (= 1:0.27.0-2)"),
            [("golang-1.24", "1.24.4-1"), ("golang-golang-x-net", "1:0.27.0-2")])
        self.assertEqual(extra_sources.parse_built_using(""), [])

    def test_temporary_installs_are_what_the_binary_stage_installed_and_removed(self):
        found = extra_sources.temporary_installs(DPKG_LOG, installed={"gettext-base"})
        self.assertEqual(found, [
            ("shim-signed:amd64", "1.51~1+deb13u1+16.1-2~deb13u1"),
            ("grub-efi-amd64-signed:amd64", "1+2.12+9+deb13u4"),
            ("shim-signed-common", "1.51~1+deb13u1+16.1-2~deb13u1"),     # :all is named without it
            ("grub-pc-bin:amd64", "2.12-9+deb13u4"),                     # once, though installed twice
            ("isolinux", "3:6.04~git20190206.bf6db5b4+dfsg1-3.1"),
        ])

    def test_source_of_a_binary_package(self):
        self.assertEqual(extra_sources.source_of("Package: grub-pc-bin\nSource: grub2\nVersion: 2.12-9\n",
                                                 "grub-pc-bin:amd64", "2.12-9"), ("grub2", "2.12-9"))
        # A binNMU: the source's version is given in parentheses.
        self.assertEqual(extra_sources.source_of("Package: xorriso\nSource: libisoburn (1.5.6-1.2)\n",
                                                 "xorriso:amd64", "1.5.6-1.2+b1"), ("libisoburn", "1.5.6-1.2"))
        self.assertEqual(extra_sources.source_of("Package: mtools\nVersion: 4.0.48-1\n", "mtools:amd64", "4.0.48-1"),
                         ("mtools", "4.0.48-1"))

    def test_a_field_spread_over_lines(self):
        stanza = "Package: x\nBuilt-Using: grub2 (= 2.12-9),\n shim (= 16.1-2)\nDescription: y\n"
        self.assertEqual(extra_sources.parse_built_using(extra_sources.control_field(stanza, "Built-Using")),
                         [("grub2", "2.12-9"), ("shim", "16.1-2")])

    def test_sources_in_tar(self):
        listing = "\n".join([
            "source/debian/",
            "source/debian/7/7zip/7zip_25.01+dfsg-1~deb13u2.dsc",
            "source/debian/7/7zip/7zip_25.01+dfsg-1~deb13u2.debian.tar.xz",
            "source/debian/libb/libburn/libburn_1.5.6-1.1.dsc",
            "source/debian/g/golang-golang-x-net/golang-golang-x-net_0.27.0-2.dsc",
        ])
        present = extra_sources.sources_in_tar(listing)
        self.assertEqual(present, {("7zip", "25.01+dfsg-1~deb13u2"), ("libburn", "1.5.6-1.1"),
                                   ("golang-golang-x-net", "0.27.0-2")})
        # The tar names versions without the epoch.
        self.assertIn(("golang-golang-x-net", extra_sources.without_epoch("1:0.27.0-2")), present)

    def test_pool_letter_matches_live_build(self):
        self.assertEqual(extra_sources.pool_letter("grub2"), "g")
        self.assertEqual(extra_sources.pool_letter("libisofs"), "libi")
        self.assertEqual(extra_sources.pool_letter("linux"), "l")
        self.assertEqual(extra_sources.pool_letter("lib"), "l")

    def test_live_build_config(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "config").mkdir()
            (Path(tmp) / "config" / "bootstrap").write_text(
                '# comment\nLB_MIRROR_CHROOT="http://deb.debian.org/debian/"\nLB_DISTRIBUTION="trixie"\n')
            self.assertEqual(extra_sources.live_build_config(Path(tmp)),
                             {"LB_MIRROR_CHROOT": "http://deb.debian.org/debian/", "LB_DISTRIBUTION": "trixie"})


if __name__ == "__main__":
    unittest.main()
