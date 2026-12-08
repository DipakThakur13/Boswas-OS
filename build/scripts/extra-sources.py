#!/usr/bin/env python3
"""Adds to the image's Debian source tar the sources live-build's source stage leaves out (ADR-0080).

live-build's source stage fetches, with `apt-get --only-source source`, the source of every package
installed in the image, and of the boot loaders by their *binary* names (grub-pc, grub-efi). Those are
not source packages, so GRUB's source (grub2) never comes. It also reads no Built-Using, the field Debian
uses for licence compliance: the signed kernel's binary is built from `linux`, the signed GRUB and shim
from `grub2` and `shim`, static Go and Rust programs from their libraries' sources.

This adds, at the exact versions:
  * the source of every package the binary stage installed into the chroot and removed again (the boot
    loaders, isolinux, xorriso, mtools: their files are on the medium; the chroot's dpkg log has them);
  * every source named in Built-Using by a package installed in the image or by one of those.
It fetches them from the mirrors live-build's source stage used (LBDIR/config). A source that cannot be
fetched fails the build: the image could not be given to anyone.

    extra-sources.py [--dry-run] LBDIR SOURCE_TAR

--dry-run lists what would be added and checks that APT can fetch it, without downloading.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BUILT_USING = re.compile(r"([a-z0-9][a-z0-9+.-]+)\s*\(\s*=\s*([^)\s]+)\s*\)")
# 2026-12-08 10:23:29 install grub-pc-bin:amd64 <none> 2.12-9+deb13u4
DPKG_LOG_INSTALL = re.compile(r"^\S+ \S+ install (\S+) \S+ (\S+)$")
LB_ASSIGNMENT = re.compile(r'^(LB_[A-Z_]+)="([^"]*)"$')


def parse_built_using(value: str) -> list[tuple[str, str]]:
    """The (source, version) pairs of a Built-Using field."""
    return BUILT_USING.findall(value or "")


def temporary_installs(dpkg_log: str, installed: set[str]) -> list[tuple[str, str]]:
    """(package, version) the dpkg log shows installed but that is not installed now: what live-build's
    binary stage put into the chroot to make the medium and removed again. Arch :all is dropped (APT
    names those without it); other architecture qualifiers stay."""
    found = []
    for line in dpkg_log.splitlines():
        match = DPKG_LOG_INSTALL.match(line.strip())
        if not match:
            continue
        package, version = match.groups()
        name = package.split(":", 1)[0]
        if name in installed:
            continue
        if package.endswith(":all"):
            package = name
        if (package, version) not in found:
            found.append((package, version))
    return found


def without_epoch(version: str) -> str:
    return version.split(":", 1)[1] if ":" in version else version


def pool_letter(source: str) -> str:
    """live-build's directory for a source package in the tar (lib* sources by their first four letters)."""
    return source[:4] if source.startswith("lib") and len(source) > 3 else source[:1]


def sources_in_tar(listing: str) -> set[tuple[str, str]]:
    """(source, version without epoch) of every .dsc in the tar listing."""
    found = set()
    for line in listing.splitlines():
        match = re.match(r"^source/debian/[^/]+/([^/]+)/([^/]+)\.dsc$", line.strip())
        if match and match.group(2).startswith(match.group(1) + "_"):
            found.add((match.group(1), match.group(2)[len(match.group(1)) + 1:]))
    return found


def control_field(stanza: str, field: str) -> str:
    """A field of one deb822 stanza, continuation lines joined."""
    value, inside = [], False
    for line in stanza.splitlines():
        if line.startswith(field + ":"):
            value.append(line.split(":", 1)[1].strip())
            inside = True
        elif inside and line[:1] in (" ", "\t"):
            value.append(line.strip())
        else:
            inside = False
    return " ".join(value)


def source_of(stanza: str, package: str, version: str) -> tuple[str, str]:
    """The source package and version of a binary package's stanza (Source: name [(version)])."""
    source = control_field(stanza, "Source")
    if not source:
        return package.split(":", 1)[0], version
    match = re.match(r"^(\S+)(?:\s+\((\S+)\))?$", source)
    if not match:
        raise ValueError(f"unexpected Source field for {package}: {source}")
    return match.group(1), match.group(2) or version


def live_build_config(lbdir: Path) -> dict[str, str]:
    values = {}
    for path in sorted((lbdir / "config").glob("*")):
        if path.is_file():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                match = LB_ASSIGNMENT.match(line.strip())
                if match:
                    values[match.group(1)] = match.group(2)
    return values


class Apt:
    """apt-get and apt-cache on their own state directory, with the source stage's mirrors."""

    def __init__(self, root: Path, config: dict[str, str]):
        mirror = config.get("LB_MIRROR_CHROOT") or config["LB_PARENT_MIRROR_CHROOT"]
        security = config.get("LB_MIRROR_CHROOT_SECURITY") or config["LB_PARENT_MIRROR_CHROOT_SECURITY"]
        suite = config["LB_DISTRIBUTION"]
        areas = config.get("LB_ARCHIVE_AREAS", "main")
        arch = config.get("LB_ARCHITECTURE", "amd64")
        keyring = next((k for k in ("/usr/share/keyrings/debian-archive-keyring.pgp",
                                    "/usr/share/keyrings/debian-archive-keyring.gpg") if os.path.exists(k)), None)
        if keyring is None:
            raise SystemExit("extra-sources: no Debian archive keyring (debian-archive-keyring)")
        for sub in ("etc/apt/sources.list.d", "etc/apt/preferences.d", "var/lib/apt/lists/partial",
                    "var/cache/apt/archives/partial", "var/lib/dpkg"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        (root / "var/lib/dpkg/status").touch()
        suites = f"{suite} {suite}-updates" if config.get("LB_UPDATES", "true") == "true" else suite
        (root / "etc/apt/sources.list.d/debian.sources").write_text(
            f"Types: deb deb-src\nURIs: {mirror}\nSuites: {suites}\nComponents: {areas}\nSigned-By: {keyring}\n\n"
            f"Types: deb deb-src\nURIs: {security}\nSuites: {suite}-security\nComponents: {areas}\n"
            f"Signed-By: {keyring}\n", encoding="utf-8")
        self.options = ["-o", f"Dir={root}", "-o", f"Dir::State::status={root}/var/lib/dpkg/status",
                        "-o", f"APT::Architecture={arch}", "-o", f"APT::Architectures::={arch}",
                        "-o", "Debug::NoLocking=1", "-o", "APT::Sandbox::User=root", "-q"]

    def run(self, tool: str, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([tool, *self.options, *args], cwd=cwd, text=True, capture_output=True)

    def update(self) -> None:
        result = self.run("apt-get", "update")
        if result.returncode != 0:
            raise SystemExit(f"extra-sources: apt-get update failed:\n{result.stderr.strip()}")

    def stanza(self, package: str, version: str) -> str:
        result = self.run("apt-cache", "show", f"{package}={version}")
        if result.returncode != 0 or not result.stdout.strip():
            raise SystemExit(f"extra-sources: {package} {version} is not in the archive: {result.stderr.strip()}")
        return result.stdout.split("\n\n", 1)[0]


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    args = [a for a in argv[1:] if a != "--dry-run"]
    if len(args) != 2:
        sys.stderr.write(__doc__.split("\n\n")[-2].strip() + "\n")
        return 2
    lbdir, tar = Path(args[0]), Path(args[1])
    chroot = lbdir / "chroot"
    query = subprocess.run(
        ["dpkg-query", f"--admindir={chroot}/var/lib/dpkg", "-W",
         "-f=${db:Status-Abbrev}\t${binary:Package}\t${Built-Using}\n"],
        text=True, capture_output=True, check=True).stdout
    installed, needed = set(), {}
    for line in query.splitlines():
        status, package, built_using = (line.split("\t") + ["", ""])[:3]
        if not status.startswith("ii"):
            continue
        installed.add(package.split(":", 1)[0])
        for pair in parse_built_using(built_using):
            needed.setdefault(pair, f"Built-Using of {package}")

    dpkg_log = chroot / "var/log/dpkg.log"
    log_text = dpkg_log.read_text(encoding="utf-8", errors="replace") if dpkg_log.exists() else ""
    with tempfile.TemporaryDirectory(prefix="boswas-extra-sources-") as tmp:
        apt = Apt(Path(tmp) / "apt", live_build_config(lbdir))
        apt.update()
        for package, version in temporary_installs(log_text, installed):
            stanza = apt.stanza(package, version)
            needed.setdefault(source_of(stanza, package, version), f"{package} {version}, used to make the medium")
            for pair in parse_built_using(control_field(stanza, "Built-Using")):
                needed.setdefault(pair, f"Built-Using of {package}")

        listing = subprocess.run(["tar", "-tf", str(tar)], text=True, capture_output=True, check=True).stdout
        present = sources_in_tar(listing)
        missing = sorted(pair for pair in needed if (pair[0], without_epoch(pair[1])) not in present)
        if not missing:
            print("extra-sources: the tar already holds every source the image needs")
            return 0

        stage, failed, added = Path(tmp) / "stage", [], []
        for source, version in missing:
            where = stage / "source/debian" / pool_letter(source) / source
            where.mkdir(parents=True, exist_ok=True)
            action = ("--print-uris",) if dry_run else ()
            result = apt.run("apt-get", *action, "--only-source", "--download-only", "source",
                             f"{source}={version}", cwd=where)
            if result.returncode != 0 or (not dry_run and not any(where.glob("*.dsc"))):
                failed.append(f"{source} {version} ({needed[(source, version)]}): "
                              f"{(result.stderr.strip().splitlines() or ['no .dsc'])[-1]}")
                continue
            added.append(f"{source} {version} ({needed[(source, version)]})")
        for line in added:
            print(("would add " if dry_run else "added ") + line)
        if failed:
            print("extra-sources: sources the image needs that could not be fetched:", file=sys.stderr)
            for line in failed:
                print("  " + line, file=sys.stderr)
            return 1
        if dry_run:
            return 0
        members = sorted(str(p.relative_to(stage)) for p in stage.rglob("*") if p.is_file())
        command = ["tar", "-C", str(stage), "--owner=0", "--group=0", "--numeric-owner", "-rf", str(tar)]
        if os.environ.get("SOURCE_DATE_EPOCH"):
            command.insert(1, f"--mtime=@{os.environ['SOURCE_DATE_EPOCH']}")
        subprocess.run([*command, *members], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
