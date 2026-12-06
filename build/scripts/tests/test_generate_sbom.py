"""Tests of build/scripts/generate-sbom.py (CycloneDX 1.5).

Run: python3 -B -m unittest discover -s build/scripts/tests

Structural tests always run. With BOSWAS_CYCLONEDX_SCHEMA_DIR pointing at the
official schema files (bom-1.5.schema.json, spdx.schema.json and
jsf-0.82.schema.json, as published by CycloneDX or bundled with
cyclonedx-python-lib) and the jsonschema module installed, every generated
document is also validated against the schema.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
spec = importlib.util.spec_from_file_location("generate_sbom", HERE.parents[1] / "generate-sbom.py")
gs = importlib.util.module_from_spec(spec)
sys.modules["generate_sbom"] = gs
spec.loader.exec_module(gs)

SCHEMA_DIR = os.environ.get("BOSWAS_CYCLONEDX_SCHEMA_DIR")

STATUS = """\
Package: bash
Status: install ok installed
Priority: required
Architecture: amd64
Multi-Arch: foreign
Maintainer: Matthias Klose <doko@debian.org>
Version: 5.2.37-2+b5
Homepage: https://tiswww.case.edu/php/chet/bash/bashtop.html
Description: GNU Bourne Again SHell
 Bash is an sh-compatible command language interpreter.

Package: libc6
Status: install ok installed
Architecture: amd64
Source: glibc
Version: 2.41-12
Description: GNU C Library: Shared libraries

Package: libc6
Status: install ok installed
Architecture: i386
Source: glibc
Version: 2.41-12
Description: GNU C Library: Shared libraries

Package: libwine
Status: install ok installed
Architecture: amd64
Source: wine (10.0~repack-6)
Version: 10.0~repack-6+b1
Description: Windows API implementation - library

Package: python3-pyside6.qtwidgets
Status: install ok installed
Architecture: amd64
Source: pyside6
Version: 6.8.2.1-2
Description: Python bindings for Qt 6 (QtWidgets)

Package: openssl
Status: install ok installed
Architecture: amd64
Version: 3.5.1-1
Description: Secure Sockets Layer toolkit

Package: epoch-pkg
Status: install ok installed
Architecture: all
Version: 1:2.0-1
Description: a package with an epoch

Package: removed-pkg
Status: deinstall ok config-files
Architecture: amd64
Version: 1.0
Description: gone

Package: boswas-cli
Status: install ok installed
Architecture: all
Version: 3.0~alpha1
Depends: python3 (>= 3.11)
Description: Boswas OS command-line tools
"""

DEP5 = """\
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: bash

Files: *
Copyright: Free Software Foundation
License: GPL-3+

Files: lib/readline/*
License: GPL-3+ or Artistic

License: GPL-3+
 On Debian systems ...
"""

CARGO_LOCK = """\
version = 4

[[package]]
name = "boswas-shell"
version = "3.0.0-alpha.1"
dependencies = [
 "serde",
 "toml 0.8.19",
]

[[package]]
name = "serde"
version = "1.0.219"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "5f0e2c6ed6606019b4e29e69dbaba95b11854410e5347d525002456dbbb786b6"

[[package]]
name = "toml"
version = "0.8.19"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "a1ed1f98e3fdc28d6d910e6737ae6ab1a93bf1985935a1193e68f93eeb68d24e"
dependencies = [
 "serde",
]

[[package]]
name = "toml"
version = "0.5.11"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "f4f7f0dd8d50a853a531c426359045b1998f04219d88799810762cd4ad314234"

[[package]]
name = "gitdep"
version = "0.1.0"
source = "git+https://example.invalid/gitdep?rev=abc#abc"
"""


def make_deb(directory: Path, name: str, version: str, depends: str) -> Path:
    root = directory / name
    (root / "DEBIAN").mkdir(parents=True)
    (root / "DEBIAN/control").write_text(f"Package: {name}\nVersion: {version}\nArchitecture: all\n"
                                         f"Maintainer: T <t@boswas.invalid>\nDepends: {depends}\n"
                                         f"Description: {name} test\n longer\n")
    out = directory / f"{name}_{version}_all.deb"
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(root), str(out)], capture_output=True, check=True)
    shutil.rmtree(root)
    return out


def validate(doc: dict) -> None:
    """Validate against the official CycloneDX 1.5 schema (if provided)."""
    import jsonschema
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT7
    base = Path(SCHEMA_DIR)

    def load(*names):
        for name in names:
            if (base / name).is_file():
                return json.loads((base / name).read_text())
        raise FileNotFoundError(names[0])
    bom = load("bom-1.5.schema.json", "bom-1.5.SNAPSHOT.schema.json")
    spdx = load("spdx.schema.json", "spdx.SNAPSHOT.schema.json")
    jsf = load("jsf-0.82.schema.json", "jsf-0.82.SNAPSHOT.schema.json")
    resources = []
    for schema, names in ((spdx, ("spdx.schema.json", "spdx.SNAPSHOT.schema.json")),
                          (jsf, ("jsf-0.82.schema.json", "jsf-0.82.SNAPSHOT.schema.json"))):
        resource = Resource.from_contents(schema, default_specification=DRAFT7)
        for name in names:
            resources.append((f"http://cyclonedx.org/schema/{name}", resource))
        resources.append((schema["$id"], resource))
    registry = Registry().with_resources(resources)
    validator = jsonschema.Draft7Validator(bom, registry=registry, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(doc), key=lambda e: list(e.path))
    if errors:
        raise AssertionError("; ".join(f"{list(e.path)}: {e.message[:200]}" for e in errors[:5]))


class SbomTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.chroot = self.tmp / "chroot"
        doc = self.chroot / "usr/share/doc"
        (doc / "bash").mkdir(parents=True)
        (doc / "bash/copyright").write_text(DEP5)
        (doc / "libc6").mkdir()
        (doc / "libc6/copyright").write_text("This is the GNU C library.\nNot machine readable.\n")
        (doc / "libwine").mkdir()
        (doc / "libwine/copyright").symlink_to("/etc/shadow")            # escapes the chroot: ignored
        (doc / "python3-pyside6.qtwidgets").symlink_to("bash")           # a shared doc directory
        self.status = self.tmp / "status"
        self.status.write_text(STATUS)
        self.lock = self.tmp / "Cargo.lock"
        self.lock.write_text(CARGO_LOCK)
        self.registry = self.tmp / "registry"
        for name, version, lic in (("serde", "1.0.219", "MIT OR Apache-2.0"), ("toml", "0.8.19", "MIT/Apache-2.0")):
            crate = self.registry / "index.crates.io-x" / f"{name}-{version}"
            crate.mkdir(parents=True)
            (crate / "Cargo.toml").write_text(f'[package]\nname = "{name}"\nversion = "{version}"\nlicense = "{lic}"\n')
        self.control = self.tmp / "control"
        self.control.mkdir()
        (self.control / "control").write_text("Source: boswas-cli\n\nPackage: boswas-cli\nArchitecture: all\n"
                                              "Depends: python3 (>= 3.11), python3-pyside6.qtwidgets, ${misc:Depends}\n")

    def generate(self, *extra, status=True) -> dict:
        out = self.tmp / "sbom.json"
        argv = ["--output", str(out), "--cargo-lock", str(self.lock), "--cargo-registry", str(self.registry),
                "--control", str(self.control)]
        if status:
            argv += ["--dpkg-status", str(self.status), "--chroot", str(self.chroot)]
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1790000000"}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(gs.main(argv + list(extra)), 0)
        doc = json.loads(out.read_text())
        if SCHEMA_DIR:
            validate(doc)
        return doc

    def component(self, doc, name, arch=None):
        found = [c for c in doc["components"] if c["name"] == name and
                 (arch is None or f"arch={arch}" in c.get("purl", ""))]
        self.assertEqual(len(found), 1, f"{name} {arch}: {[c.get('bom-ref') for c in found]}")
        return found[0]

    def test_document_frame(self):
        doc = self.generate()
        self.assertEqual((doc["bomFormat"], doc["specVersion"], doc["version"]), ("CycloneDX", "1.5", 1))
        self.assertRegex(doc["serialNumber"], r"^urn:uuid:[0-9a-f-]{36}$")
        self.assertEqual(doc["metadata"]["timestamp"], "2026-09-21T14:13:20Z")
        self.assertEqual(doc["metadata"]["component"]["type"], "operating-system")
        self.assertEqual(doc["metadata"]["component"]["name"], "Boswas OS")
        refs = [c["bom-ref"] for c in doc["components"]]
        self.assertEqual(len(refs), len(set(refs)), "bom-refs are unique")
        self.assertEqual(self.generate(), doc, "deterministic for the same inputs")

    def test_debian_packages_from_dpkg_status(self):
        doc = self.generate()
        names = {c["name"] for c in doc["components"]}
        self.assertNotIn("removed-pkg", names)
        bash = self.component(doc, "bash")
        self.assertEqual(bash["purl"], "pkg:deb/debian/bash@5.2.37-2%2Bb5?arch=amd64&distro=debian-13")
        self.assertEqual(bash["version"], "5.2.37-2+b5")
        self.assertEqual(bash["supplier"], {"name": "Debian"})
        self.assertEqual(bash["licenses"], [{"license": {"id": "GPL-3.0-or-later"}},
                                            {"license": {"id": "Artistic-1.0-Perl"}}])
        self.assertEqual(bash["externalReferences"][0]["url"], "https://tiswww.case.edu/php/chet/bash/bashtop.html")
        self.component(doc, "libc6", "amd64")
        libc_i386 = self.component(doc, "libc6", "i386")
        self.assertIn({"name": "debian:source", "value": "glibc"}, libc_i386["properties"])
        self.assertIn({"name": "debian:copyright", "value": "not machine-readable; see /usr/share/doc/libc6/copyright"},
                      libc_i386["properties"])
        self.assertNotIn("licenses", self.component(doc, "libwine"), "a link out of the chroot is not followed")
        self.assertEqual(self.component(doc, "python3-pyside6.qtwidgets")["licenses"][0], {"license": {"id": "GPL-3.0-or-later"}})
        self.assertEqual(self.component(doc, "epoch-pkg")["purl"], "pkg:deb/debian/epoch-pkg@1%3A2.0-1?arch=all&distro=debian-13")

    def test_boswas_packages_and_their_dependencies(self):
        debs = self.tmp / "debs"
        debs.mkdir()
        deb = make_deb(debs, "boswas-cli", "3.0~alpha1", "python3 (>= 3.11), python3-pyside6.qtwidgets | x, openssl")
        doc = self.generate("--debs", str(debs))
        cli = self.component(doc, "boswas-cli")
        self.assertEqual(cli["purl"], "pkg:deb/boswas/boswas-cli@3.0~alpha1?arch=all&distro=debian-13")
        self.assertEqual(cli["licenses"], [{"expression": "LicenseRef-Boswas-Internal"}])
        self.assertEqual(cli["hashes"], [{"alg": "SHA-256", "content": gs.sha256_file(deb)}])
        deps = {d["ref"]: d["dependsOn"] for d in doc["dependencies"]}
        targets = deps[cli["bom-ref"]]
        self.assertIn(self.component(doc, "python3-pyside6.qtwidgets")["bom-ref"], targets)
        self.assertIn(self.component(doc, "openssl")["bom-ref"], targets)
        self.assertIn(cli["bom-ref"], deps["boswas-os-image"])
        self.assertNotIn(cli["bom-ref"], targets)

    def test_rust_crates_with_hashes_licences_and_edges(self):
        doc = self.generate()
        serde = self.component(doc, "serde")
        self.assertEqual(serde["purl"], "pkg:cargo/serde@1.0.219")
        self.assertEqual(serde["hashes"][0]["content"], "5f0e2c6ed6606019b4e29e69dbaba95b11854410e5347d525002456dbbb786b6")
        self.assertEqual(serde["licenses"], [{"expression": "MIT OR Apache-2.0"}])
        toml = [c for c in doc["components"] if c["name"] == "toml"]
        self.assertEqual(sorted(c["version"] for c in toml), ["0.5.11", "0.8.19"])
        self.assertEqual([c for c in toml if c["version"] == "0.8.19"][0]["licenses"],
                         [{"expression": "MIT OR Apache-2.0"}], "the old slash form becomes OR")
        self.assertNotIn("licenses", [c for c in toml if c["version"] == "0.5.11"][0], "unknown: not asserted")
        git = self.component(doc, "gitdep")
        self.assertEqual(git["properties"][0]["name"], "cargo:source")
        shell = self.component(doc, "boswas-shell")
        self.assertNotIn("purl", shell, "workspace members are not crates.io packages")
        deps = {d["ref"]: d["dependsOn"] for d in doc["dependencies"]}
        self.assertEqual(deps[shell["bom-ref"]], ["pkg:cargo/serde@1.0.219", "pkg:cargo/toml@0.8.19"])
        self.assertEqual(deps["pkg:cargo/toml@0.8.19"], ["pkg:cargo/serde@1.0.219"])
        props = {p["name"]: p["value"] for p in doc["metadata"]["properties"]}
        self.assertEqual(props["boswas:crate-licences"], "2 of 4 crates from their Cargo.toml")
        self.assertIn("no PyPI", props["boswas:python-dependencies"])

    def test_package_list_and_package_lists_fallbacks(self):
        listing = self.tmp / "image.packages"
        listing.write_text("bash\t5.2.37-2+b5\nlibc6:i386\t2.41-12\n\nbroken\n")
        doc = self.generate("--package-list", str(listing), status=False)
        self.assertEqual(self.component(doc, "libc6")["purl"], "pkg:deb/debian/libc6@2.41-12?arch=i386&distro=debian-13")
        lists = self.tmp / "lists"
        lists.mkdir()
        (lists / "a.list.chroot").write_text("# comment\nbash coreutils\nwine32:i386 # 32-bit\n")
        doc = self.generate("--package-lists", str(lists), status=False)
        wine32 = self.component(doc, "wine32")
        self.assertNotIn("version", wine32)
        self.assertIn({"name": "boswas:version", "value": "unresolved: from the image's package lists"},
                      wine32["properties"])
        props = {p["name"]: p["value"] for p in doc["metadata"]["properties"]}
        self.assertEqual(props["boswas:unresolved-versions"], "3")

    def test_the_repository_inputs(self):
        """The real Cargo.lock files and package lists of this checkout."""
        out = self.tmp / "repo-sbom.json"
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1790000000"}), \
                contextlib.redirect_stdout(io.StringIO()):
            code = gs.main(["--output", str(out), "--package-lists", str(REPO / "config/live-build/config/package-lists")])
        self.assertEqual(code, 0)
        doc = json.loads(out.read_text())
        if SCHEMA_DIR:
            validate(doc)
        names = {c["name"] for c in doc["components"]}
        self.assertTrue({"smithay", "tiny-skia", "boswas-compositor", "boswas-bootsplash"} <= names)
        self.assertGreater(sum(1 for c in doc["components"] if c.get("purl", "").startswith("pkg:cargo/")), 300)
        self.assertIn("boswas-desktop", names)


if __name__ == "__main__":
    unittest.main()
