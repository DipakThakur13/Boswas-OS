#!/usr/bin/env python3
"""Software bill of materials of a Boswas OS build (CycloneDX 1.5, JSON).

Usage:
  generate-sbom.py --output FILE
                   [--dpkg-status FILE [--chroot DIR]]   the image's installed packages (best)
                   [--package-list FILE]                 live-build's <image>.packages (name, version)
                   [--package-lists DIR]                 config/live-build/config/package-lists (names only)
                   [--debs DIR]...                       the built boswas-*.deb files
                   [--cargo-lock FILE]...                default: both Cargo.lock files of the repository
                   [--cargo-registry DIR]                crates' licences (default: $CARGO_HOME/registry/src)
                   [--image-info FILE]                   build ID and version of the image
                   [--control DIR]...                    debian/control files of Boswas packages
                                                         (default: packages/*/debian, control-plane/debian)

What it lists:
  * every Debian package of the image: from the chroot's dpkg status when the
    build kept it (exact versions, architectures, source packages; licences
    from the machine-readable /usr/share/doc/<package>/copyright files), else
    from live-build's package list (names and versions), else from the
    package lists of the image configuration (names only, marked unresolved);
  * every Boswas package (boswas-*), with its SHA-256 when the .deb is given;
  * every Rust crate compiled into the native desktop and the boot screen,
    from Cargo.lock (version and the crate file's SHA-256), with the licence
    expression from the crate's Cargo.toml when the crate sources are at hand;
  * the dependencies: the image on its packages, each Boswas package on the
    Debian packages it depends on (its Python dependencies are Debian
    python3-* packages: no PyPI package is used), the Rust packages on their
    crates and each crate on its own dependencies.

Licences are the ones the copyright file or the crate names, as a list (a
record of what applies, not a legal expression); a licence without an SPDX
identifier is given by name. Output is deterministic for the same inputs
(SOURCE_DATE_EPOCH sets the timestamp; the serial number is derived from the
content).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
SPEC = "1.5"
MAX_COPYRIGHT = 2 * 1024 * 1024
BOSWAS_LICENSE = "LicenseRef-Boswas-Internal"
CRATES_IO = "registry+https://github.com/rust-lang/crates.io-index"

# Debian copyright (DEP-5) short names -> SPDX identifiers.
DEP5_TO_SPDX = {
    "gpl-1": "GPL-1.0-only", "gpl-1+": "GPL-1.0-or-later", "gpl-2": "GPL-2.0-only", "gpl-2+": "GPL-2.0-or-later",
    "gpl-2.0": "GPL-2.0-only", "gpl-2.0+": "GPL-2.0-or-later", "gpl-3": "GPL-3.0-only", "gpl-3+": "GPL-3.0-or-later",
    "gpl-3.0": "GPL-3.0-only", "gpl-3.0+": "GPL-3.0-or-later", "lgpl-2": "LGPL-2.0-only",
    "lgpl-2+": "LGPL-2.0-or-later", "lgpl-2.0": "LGPL-2.0-only", "lgpl-2.0+": "LGPL-2.0-or-later",
    "lgpl-2.1": "LGPL-2.1-only", "lgpl-2.1+": "LGPL-2.1-or-later", "lgpl-3": "LGPL-3.0-only",
    "lgpl-3+": "LGPL-3.0-or-later", "lgpl-3.0": "LGPL-3.0-only", "lgpl-3.0+": "LGPL-3.0-or-later",
    "agpl-3": "AGPL-3.0-only", "agpl-3+": "AGPL-3.0-or-later", "agpl-3.0": "AGPL-3.0-only",
    "agpl-3.0+": "AGPL-3.0-or-later", "gfdl-1.2": "GFDL-1.2-only", "gfdl-1.2+": "GFDL-1.2-or-later",
    "gfdl-1.3": "GFDL-1.3-only", "gfdl-1.3+": "GFDL-1.3-or-later", "expat": "MIT", "mit": "MIT",
    "bsd-2-clause": "BSD-2-Clause", "bsd-3-clause": "BSD-3-Clause", "bsd-4-clause": "BSD-4-Clause",
    "apache-2": "Apache-2.0", "apache-2.0": "Apache-2.0", "mpl-1.1": "MPL-1.1", "mpl-2.0": "MPL-2.0",
    "isc": "ISC", "zlib": "Zlib", "cc0-1.0": "CC0-1.0", "cc0": "CC0-1.0", "cc-by-3.0": "CC-BY-3.0",
    "cc-by-4.0": "CC-BY-4.0", "cc-by-sa-3.0": "CC-BY-SA-3.0", "cc-by-sa-4.0": "CC-BY-SA-4.0",
    "artistic": "Artistic-1.0-Perl", "artistic-2.0": "Artistic-2.0", "ofl-1.1": "OFL-1.1", "x11": "X11",
    "openssl": "OpenSSL", "psf-2": "PSF-2.0", "python-2.0": "Python-2.0", "unlicense": "Unlicense",
    "wtfpl": "WTFPL", "bsl-1.0": "BSL-1.0", "boost-1.0": "BSL-1.0", "ftl": "FTL", "curl": "curl",
    "unicode-dfs-2016": "Unicode-DFS-2016", "epl-1.0": "EPL-1.0", "epl-2.0": "EPL-2.0", "cddl-1.0": "CDDL-1.0",
    "sleepycat": "Sleepycat", "libpng": "Libpng", "ijg": "IJG", "0bsd": "0BSD", "mit-0": "MIT-0",
}
SPDX_EXPRESSION_RE = re.compile(r"^[A-Za-z0-9.+\-()/ ]{1,400}$")
PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")


class SbomError(Exception):
    pass


# --- inputs -----------------------------------------------------------------------------

def deb822(text: str) -> list[dict[str, str]]:
    """Paragraphs of a control-style file (field names lower-case; continuation lines kept)."""
    out, current, last = [], {}, None
    for line in text.splitlines():
        if not line.strip():
            if current:
                out.append(current)
            current, last = {}, None
        elif line[0] in " \t":
            if last:
                current[last] += "\n" + line.strip()
        elif ":" in line:
            name, _, value = line.partition(":")
            last = name.strip().lower()
            current[last] = value.strip()
    if current:
        out.append(current)
    return out


def dpkg_status(path: Path) -> list[dict]:
    packages = []
    for p in deb822(path.read_text(encoding="utf-8", errors="replace")):
        if p.get("status", "").split()[-1:] != ["installed"] or not PACKAGE_RE.fullmatch(p.get("package", "")):
            continue
        source = (p.get("source") or p["package"]).split()[0]
        m = re.search(r"\(([^)]+)\)", p.get("source", ""))
        packages.append({"name": p["package"], "version": p.get("version"), "arch": p.get("architecture"),
                         "source": source, "source_version": m.group(1) if m else p.get("version"),
                         "maintainer": p.get("maintainer"), "homepage": p.get("homepage"),
                         "description": (p.get("description") or "").split("\n")[0][:200]})
    return packages


def package_list(path: Path) -> list[dict]:
    """live-build's <image>.packages: 'name[:arch] version' per line."""
    packages = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        name, _, arch = parts[0].partition(":")
        if PACKAGE_RE.fullmatch(name):
            packages.append({"name": name, "version": parts[1], "arch": arch or None})
    return packages


def package_lists(directory: Path) -> list[dict]:
    """Package names of the image configuration (no versions)."""
    names: set[str] = set()
    for path in sorted(directory.glob("*.list.chroot")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("!"):
                continue
            for word in line.split():
                name = word.split(":", 1)[0]
                if PACKAGE_RE.fullmatch(name):
                    names.add(name)
    return [{"name": n, "version": None, "arch": None, "unresolved": True} for n in sorted(names)]


def read_debs(directories: list[Path]) -> list[dict]:
    debs = []
    for directory in directories:
        for path in sorted(directory.glob("*.deb")):
            proc = subprocess.run(["dpkg-deb", "--field", str(path)], capture_output=True, check=False,
                                  stdin=subprocess.DEVNULL)
            if proc.returncode != 0:
                raise SbomError(f"{path.name}: not a Debian package")
            fields = deb822(proc.stdout.decode("utf-8", errors="replace"))[0]
            debs.append({"name": fields["package"], "version": fields["version"], "arch": fields["architecture"],
                         "depends": fields.get("depends", ""), "sha256": sha256_file(path),
                         "description": fields.get("description", "").split("\n")[0][:200]})
    return debs


def control_depends(directories: list[Path]) -> dict[str, str]:
    """Package name -> Depends (with substitution variables) of Boswas debian/control files."""
    out = {}
    for directory in directories:
        control = directory / "control"
        if not control.is_file():
            continue
        for p in deb822(control.read_text(encoding="utf-8")):
            if "package" in p:
                out[p["package"]] = p.get("depends", "")
    return out


def dependency_names(depends: str) -> list[list[str]]:
    """'a (>= 1) | b, ${misc:Depends}, c:any' -> [['a', 'b'], ['c']]."""
    groups = []
    for clause in depends.replace("\n", " ").split(","):
        names = []
        for alt in clause.split("|"):
            alt = re.sub(r"\(.*?\)|\[.*?\]|<.*?>", "", alt).strip()
            name = alt.split(":", 1)[0].strip()
            if PACKAGE_RE.fullmatch(name):
                names.append(name)
        if names:
            groups.append(names)
    return groups


def safe_path(root: Path, rel: str) -> Path | None:
    """rel inside root, following symbolic links only while they stay inside root."""
    current = root
    parts = [p for p in rel.strip("/").split("/") if p]
    hops = 0
    while parts:
        part = parts.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            current = current.parent if current != root else root
            continue
        candidate = current / part
        if candidate.is_symlink():
            hops += 1
            if hops > 16:
                return None
            target = os.readlink(candidate)
            parts = [p for p in target.split("/") if p] + parts
            current = root if target.startswith("/") else current
            continue
        current = candidate
    try:
        current.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    return current


def copyright_licenses(chroot: Path | None, package: str) -> tuple[list[str], bool] | None:
    """(short licence names, machine readable) of a package's copyright file, or None if absent."""
    if chroot is None:
        return None
    path = safe_path(chroot, f"usr/share/doc/{package}/copyright")
    if path is None or not path.is_file():
        return None
    data = path.read_bytes()[:MAX_COPYRIGHT].decode("utf-8", errors="replace")
    if not re.match(r"(?i)^format:\s*\S+", data.lstrip()):
        return [], False
    names: list[str] = []
    for m in re.finditer(r"(?im)^license:[ \t]*(\S[^\n]*)$", data):
        for name in re.split(r"\s+(?:or|and)\s+|\s*,\s*|\s*\|\s*", m.group(1).strip()):
            name = name.strip().strip("()")
            if name and len(name) <= 80 and name not in names:
                names.append(name)
    return names, True


def license_objects(names: list[str]) -> list[dict]:
    out, seen = [], set()
    for name in names:
        spdx = DEP5_TO_SPDX.get(name.lower())
        key = spdx or name
        if key in seen:
            continue
        seen.add(key)
        out.append({"license": {"id": spdx}} if spdx else {"license": {"name": name}})
    return out


def cargo_lock(path: Path) -> list[dict]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    packages = data.get("package", [])
    if not isinstance(packages, list):
        raise SbomError(f"{path}: not a Cargo.lock")
    crates = []
    for p in packages:
        deps = p.get("dependencies", []) if isinstance(p, dict) else None
        if not (isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("version"), str)
                and isinstance(p.get("source", ""), str) and isinstance(p.get("checksum", ""), str)
                and isinstance(deps, list) and all(isinstance(d, str) and d.strip() for d in deps)):
            raise SbomError(f"{path}: malformed package entry")
        crates.append({"name": p["name"], "version": p["version"], "source": p.get("source"),
                       "checksum": p.get("checksum"), "dependencies": list(deps)})
    return crates


def crate_license(registry: Path | None, name: str, version: str) -> str | None:
    if registry is None or not registry.is_dir():
        return None
    for index in sorted(registry.iterdir()):
        manifest = index / f"{name}-{version}" / "Cargo.toml"
        if manifest.is_file():
            try:
                package = tomllib.loads(manifest.read_text(encoding="utf-8")).get("package", {})
            except (tomllib.TOMLDecodeError, UnicodeDecodeError):
                return None
            value = package.get("license")
            if isinstance(value, str) and SPDX_EXPRESSION_RE.fullmatch(value):
                return " OR ".join(part.strip() for part in value.split("/")) if "/" in value else value
            return None
    return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r'\s*([A-Z_]+)="?([^"]*)"?\s*', line)
        if m:
            values[m.group(1)] = m.group(2)
    return values


# --- the document ------------------------------------------------------------------------

def deb_purl(name: str, version: str | None, arch: str | None, namespace: str, distro: str | None) -> str:
    purl = f"pkg:deb/{namespace}/{quote(name, safe='')}"
    if version:
        purl += "@" + quote(version, safe=".-_~")
    qualifiers = []
    if arch:
        qualifiers.append(f"arch={quote(arch, safe='')}")
    if distro:
        qualifiers.append(f"distro={quote(distro, safe='-.')}")
    return purl + ("?" + "&".join(qualifiers) if qualifiers else "")


def crate_ref(name: str, version: str) -> str:
    return f"pkg:cargo/{quote(name, safe='-_')}@{quote(version, safe='.-_+')}"


def build(args) -> dict:
    release = parse_env(REPO / "config/boswas/release.conf") if (REPO / "config/boswas/release.conf").is_file() else {}
    info = parse_env(Path(args.image_info)) if args.image_info else {}
    version = info.get("BOSWAS_VERSION_ID") or release.get("BOSWAS_VERSION_ID") or "unknown"
    base_version = info.get("BOSWAS_BASE_VERSION") or release.get("BOSWAS_BASE_VERSION") or "13"
    distro = f"debian-{base_version}"
    chroot = Path(args.chroot) if args.chroot else None

    if args.dpkg_status:
        debian, source = dpkg_status(Path(args.dpkg_status)), "dpkg-status"
    elif args.package_list:
        debian, source = package_list(Path(args.package_list)), "package-list"
    elif args.package_lists:
        debian, source = package_lists(Path(args.package_lists)), "package-lists (names only, versions unresolved)"
    else:
        debian, source = [], "none"
    ours = read_debs([Path(d) for d in args.debs])
    ours_by_name = {d["name"]: d for d in ours}
    controls = control_depends([Path(c) for c in args.control] if args.control else
                               sorted((REPO / "packages").glob("*/debian")) + [REPO / "control-plane/debian"])

    components: dict[str, dict] = {}
    by_name: dict[str, str] = {}
    unresolved = 0
    for pkg in debian:
        name = pkg["name"]
        if name.startswith("boswas-") or name in ours_by_name:
            continue
        ref = deb_purl(name, pkg.get("version"), pkg.get("arch"), "debian", distro)
        comp = {"type": "library" if name.startswith("lib") else "application", "bom-ref": ref, "name": name,
                "supplier": {"name": "Debian"}, "purl": ref}
        if pkg.get("version"):
            comp["version"] = pkg["version"]
        else:
            unresolved += 1
        if pkg.get("description"):
            comp["description"] = pkg["description"]
        props = []
        if pkg.get("source") and pkg["source"] != name:
            props.append({"name": "debian:source", "value": pkg["source"]})
        if pkg.get("arch"):
            props.append({"name": "debian:architecture", "value": pkg["arch"]})
        if pkg.get("maintainer"):
            props.append({"name": "debian:maintainer", "value": pkg["maintainer"][:200]})
        if pkg.get("unresolved"):
            props.append({"name": "boswas:version", "value": "unresolved: from the image's package lists"})
        lic = copyright_licenses(chroot, name)
        if lic is not None:
            names, machine = lic
            if names:
                comp["licenses"] = license_objects(names)
            if not machine:
                props.append({"name": "debian:copyright", "value": "not machine-readable; see "
                                                                   f"/usr/share/doc/{name}/copyright"})
        if (pkg.get("homepage") or "").startswith(("https://", "http://")):
            comp["externalReferences"] = [{"type": "website", "url": pkg["homepage"]}]
        if props:
            comp["properties"] = props
        components[ref] = comp
        by_name.setdefault(name, ref)

    # Boswas packages: built .debs first, then those the image lists.
    boswas = {d["name"]: d for d in debian if d["name"].startswith("boswas-")}
    boswas.update(ours_by_name)
    for name in sorted(boswas):
        pkg = boswas[name]
        ref = deb_purl(name, pkg.get("version"), pkg.get("arch"), "boswas", distro)
        comp = {"type": "application", "bom-ref": ref, "name": name, "supplier": {"name": "Boswas Group"},
                "purl": ref, "licenses": [{"expression": BOSWAS_LICENSE}]}
        if pkg.get("version"):
            comp["version"] = pkg["version"]
        if pkg.get("description"):
            comp["description"] = pkg["description"]
        if pkg.get("sha256"):
            comp["hashes"] = [{"alg": "SHA-256", "content": pkg["sha256"]}]
        components[ref] = comp
        by_name[name] = ref

    # Rust crates.
    registry = Path(args.cargo_registry) if args.cargo_registry else \
        Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo") / "registry" / "src"
    locks = [Path(p) for p in args.cargo_lock] if args.cargo_lock else \
        [REPO / "packages/boswas-desktop/Cargo.lock", REPO / "packages/boswas-bootsplash/Cargo.lock"]
    crate_deps: dict[str, set[str]] = {}
    roots: dict[str, set[str]] = {}
    licensed = crates_total = 0
    for lock in locks:
        if not lock.is_file():
            continue
        owner = "boswas-bootsplash" if "bootsplash" in str(lock) else "boswas-desktop"
        crates = cargo_lock(lock)
        versions: dict[str, list[str]] = {}
        for c in crates:
            versions.setdefault(c["name"], []).append(c["version"])
        for c in crates:
            ref = crate_ref(c["name"], c["version"])
            if c["source"] is None:                      # a member of the Boswas workspace
                roots.setdefault(owner, set()).add(ref)
                comp = {"type": "library", "bom-ref": ref, "name": c["name"], "version": c["version"],
                        "supplier": {"name": "Boswas Group"}, "licenses": [{"expression": BOSWAS_LICENSE}],
                        "properties": [{"name": "boswas:origin", "value": f"workspace of {owner}"}]}
            else:
                comp = {"type": "library", "bom-ref": ref, "name": c["name"], "version": c["version"], "purl": ref}
                if c["checksum"] and re.fullmatch(r"[0-9a-f]{64}", c["checksum"]):
                    comp["hashes"] = [{"alg": "SHA-256", "content": c["checksum"]}]
                if c["source"] != CRATES_IO:
                    comp["properties"] = [{"name": "cargo:source", "value": c["source"][:300]}]
                expression = crate_license(registry, c["name"], c["version"])
                crates_total += 1 if ref not in components else 0
                if expression:
                    comp["licenses"] = [{"expression": expression}]
                    licensed += 1 if ref not in components else 0
            components.setdefault(ref, comp)
            deps = crate_deps.setdefault(ref, set())
            for dep in c["dependencies"]:
                parts = dep.split()
                dname = parts[0]
                dversion = parts[1] if len(parts) > 1 else (versions.get(dname) or [None])[0]
                if dversion:
                    deps.add(crate_ref(dname, dversion))

    # Dependencies.
    dependencies: dict[str, set[str]] = {}
    image_ref = "boswas-os-image"
    dependencies[image_ref] = {r for r in components if r.startswith("pkg:deb/")}
    for name in sorted(boswas):
        ref = by_name[name]
        depends = boswas[name].get("depends") or controls.get(name, "")
        targets = set()
        for group in dependency_names(depends):
            hit = next((by_name[n] for n in group if n in by_name), None)
            if hit and hit != ref:
                targets.add(hit)
        targets |= roots.get(name, set())
        dependencies[ref] = targets
    for ref, deps in crate_deps.items():
        dependencies.setdefault(ref, set()).update(d for d in deps if d in components)

    timestamp = datetime.fromtimestamp(int(os.environ["SOURCE_DATE_EPOCH"]), timezone.utc) \
        if os.environ.get("SOURCE_DATE_EPOCH", "").isdigit() else datetime.now(timezone.utc)
    build_id = info.get("BOSWAS_BUILD_ID")
    metadata_props = [{"name": "boswas:debian-packages-from", "value": source},
                      {"name": "boswas:python-dependencies",
                       "value": "Debian python3-* packages only (no PyPI packages are used)"}]
    if crates_total:
        metadata_props.append({"name": "boswas:crate-licences", "value": f"{licensed} of {crates_total} crates from "
                                                                         "their Cargo.toml"})
    if unresolved:
        metadata_props.append({"name": "boswas:unresolved-versions", "value": str(unresolved)})
    os_component = {"type": "operating-system", "bom-ref": image_ref, "name": "Boswas OS", "version": version,
                    "supplier": {"name": release.get("BOSWAS_VENDOR") or "Boswas Group"},
                    "licenses": [{"expression": BOSWAS_LICENSE}],
                    "properties": [{"name": "boswas:base", "value": f"Debian {base_version} "
                                                                     f"{release.get('BOSWAS_BASE_CODENAME', '')}".strip()}]}
    if build_id:
        os_component["properties"].append({"name": "boswas:build-id", "value": build_id})
    ordered = [components[k] for k in sorted(components)]
    deps_list = [{"ref": k, "dependsOn": sorted(v)} for k, v in sorted(dependencies.items())]
    digest = hashlib.sha256(json.dumps([ordered, deps_list, version, build_id], sort_keys=True).encode()).hexdigest()
    return {
        "bomFormat": "CycloneDX",
        "specVersion": SPEC,
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'https://boswas.invalid/sbom/' + digest)}",
        "version": 1,
        "metadata": {
            "timestamp": timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": {"components": [{"type": "application", "group": "Boswas OS", "name": "generate-sbom.py",
                                      "version": release.get("BOSWAS_VERSION_ID", "unknown")}]},
            "component": os_component,
            "supplier": {"name": release.get("BOSWAS_VENDOR") or "Boswas Group"},
            "properties": metadata_props,
        },
        "components": ordered,
        "dependencies": deps_list,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="generate-sbom.py", description="CycloneDX 1.5 SBOM of a Boswas OS build.")
    ap.add_argument("--output", required=True)
    ap.add_argument("--dpkg-status")
    ap.add_argument("--chroot")
    ap.add_argument("--package-list")
    ap.add_argument("--package-lists")
    ap.add_argument("--debs", action="append", default=[])
    ap.add_argument("--cargo-lock", action="append", default=[])
    ap.add_argument("--cargo-registry")
    ap.add_argument("--image-info")
    ap.add_argument("--control", action="append", default=[])
    args = ap.parse_args(argv)
    try:
        doc = build(args)
    except (SbomError, OSError, KeyError, tomllib.TOMLDecodeError) as exc:
        sys.stderr.write(f"generate-sbom.py: {exc}\n")
        return 1
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.name}.tmp")
    tmp.write_text(json.dumps(doc, indent=1, sort_keys=False, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    print(f"SBOM: {out} ({len(doc['components'])} components, CycloneDX {SPEC})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
