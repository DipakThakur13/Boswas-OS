"""Fuzz-style tests of the release and SBOM tools' parsers.

Run: python3 -B -m unittest discover -s build/scripts/tests

Seeded random and mutated input (the same on every run): control files and
Release files (deb822), cleartext-signed InRelease files, dates, Debian
copyright files, dependency fields, Cargo.lock. A parser may only succeed or
refuse with its own error (ReleaseError, SbomError, a TOML error).
"""

from __future__ import annotations

import importlib.util
import random
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

HERE = Path(__file__).resolve()


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE.parents[1] / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


rr = sys.modules.get("release_repo") or load("release_repo", "release-repo.py")
gs = sys.modules.get("generate_sbom") or load("generate_sbom", "generate-sbom.py")

PIECES = ["Package", "Version", "Suite", "SHA256", "Hash", ":", ": ", " ", "\t", "\n", "\n\n", "-", "- ", "--",
          "-----BEGIN PGP SIGNED MESSAGE-----", "-----BEGIN PGP SIGNATURE-----", "-----END PGP SIGNATURE-----",
          "Hash: SHA512", "Format: https://x", "License: GPL-2+", " or ", ",", "|", "(", ")", "[", "]", "<", ">",
          "${misc:Depends}", ":any", "é", "\x00", "‮", "0", "1:2.0-1", "Sat, 06 Dec 2026 12:00:00 UTC"]


def noise(rng: random.Random, n: int = 40) -> str:
    return "".join(rng.choice(PIECES) for _ in range(rng.randrange(n)))


class ReleaseParserFuzz(unittest.TestCase):
    def test_deb822_clearsigned_and_dates(self):
        for seed in range(4000):
            rng = random.Random(seed)
            text = noise(rng, 60)
            try:
                stanzas = rr.parse_stanzas(text)
                for stanza in stanzas:
                    try:
                        rr.field_map(stanza)
                    except rr.ReleaseError:
                        pass
                    self.assertTrue(rr.render_stanza(stanza).endswith("\n"))
            except rr.ReleaseError:
                pass
            try:
                signed, signature = rr.split_clearsigned(text)
                self.assertTrue(signature.startswith("-----BEGIN PGP SIGNATURE-----"))
                self.assertIsInstance(signed, str)
            except rr.ReleaseError:
                pass
            try:
                rr.parse_rfc2822(noise(rng, 8))
            except rr.ReleaseError:
                pass
            self.assertIsInstance(rr.referenced_hashes(Path("/nonexistent/Release")), set)

    def test_a_release_file_of_any_content_lists_hashes_or_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Release"
            for seed in range(1000):
                rng = random.Random(seed)
                path.write_text("Origin: Boswas\nSHA256:\n " + noise(rng, 30))
                self.assertIsInstance(rr.referenced_hashes(path), set)


class SbomParserFuzz(unittest.TestCase):
    def test_control_files_dependencies_and_copyright(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "usr/share/doc/p").mkdir(parents=True)
            status = root / "status"
            for seed in range(3000):
                rng = random.Random(seed)
                text = noise(rng, 50)
                self.assertIsInstance(gs.deb822(text), list)
                groups = gs.dependency_names(noise(rng, 20))
                self.assertTrue(all(all(gs.PACKAGE_RE.fullmatch(n) for n in g) for g in groups))
                (root / "usr/share/doc/p/copyright").write_text(noise(rng, 50))
                result = gs.copyright_licenses(root, "p")
                self.assertTrue(result is None or isinstance(result[0], list))
                for obj in gs.license_objects(result[0] if result else []):
                    self.assertTrue("id" in obj["license"] or "name" in obj["license"])
                status.write_text("Package: p\nStatus: install ok installed\nVersion: 1\n" + noise(rng, 30))
                for pkg in gs.dpkg_status(status):
                    self.assertRegex(pkg["name"], gs.PACKAGE_RE)

    def test_cargo_lock_of_any_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "Cargo.lock"
            for seed in range(1000):
                rng = random.Random(seed)
                body = "".join(rng.choice(['[[package]]\n', 'name = "x"\n', 'version = "1"\n', 'source = 5\n',
                                           'dependencies = ["a b c"]\n', 'checksum = "zz"\n', "garbage\n", "\n"])
                               for _ in range(rng.randrange(10)))
                lock.write_text(body)
                try:
                    crates = gs.cargo_lock(lock)
                except (tomllib.TOMLDecodeError, gs.SbomError):
                    continue
                for crate in crates:
                    self.assertIn("name", crate)


if __name__ == "__main__":
    unittest.main()
