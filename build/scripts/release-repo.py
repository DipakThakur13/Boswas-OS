#!/usr/bin/env python3
"""Boswas OS release tool: a signed APT repository and signed release files.

  release-repo.py publish  --repo DIR --channel CH DEB_OR_DIR... [signing]
  release-repo.py promote  --repo DIR --from CH --to CH [signing]
  release-repo.py resign   --repo DIR [--channel CH] [signing]
  release-repo.py sign-artifacts [--dir DIR] FILE... [signing]
  release-repo.py export-key --output FILE [signing]
  release-repo.py verify   --repo DIR --keyring FILE [--channel CH]
  release-repo.py verify-artifacts --dir DIR --keyring FILE

Signing (docs/security/release-signing.md):
  --key-file FILE        an exported secret signing subkey. It is imported into a
                         private GnuPG home (0700) that exists only while this
                         command runs; the key never touches the repository.
  --key-id FINGERPRINT   the (sub)key to sign with. Without --key-file it is used
                         from the caller's GnuPG home through gpg-agent, so the
                         key may live on a smartcard or an HSM.
  --gnupghome DIR        GnuPG home for --key-id (default: GNUPGHOME or ~/.gnupg)
  --passphrase-file FILE passphrase of a --key-file key (never on the command line)

Repository layout (one suite per update channel, docs/architecture/
update-architecture.md; the suite is "<Debian codename>-<channel>"):

  pool/main/<p>/<source>/<package>_<version>_<arch>.deb   immutable once published
  dists/trixie-stable/InRelease, Release, Release.gpg      signed (SHA-512 digest)
  dists/trixie-stable/main/binary-amd64/Packages{,.gz,.xz}
  dists/trixie-stable/main/binary-amd64/by-hash/SHA{256,512}/<hash>

Release files carry Valid-Until (default 14 days): a device refuses metadata
past that date, so an attacker cannot replay an old, vulnerable package set
forever. Re-sign before then ("resign"). Every signature is verified with the
public key right after signing, with sqv (the verifier apt uses on Debian 13)
when it is installed, otherwise gpgv.

Nothing here runs a shell, and every external program gets an argument list.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import gzip
import hashlib
import io
import lzma
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
RELEASE_CONF = HERE.parents[2] / "config/boswas/release.conf"

CHANNELS = ("dev", "qa", "stable")          # CHANNEL in /etc/boswas/update.conf
COMPONENT = "main"
ARCH = "amd64"
ORIGIN = "Boswas"
LABEL = "Boswas OS"
DEFAULT_VALID_DAYS = 14
INDEX_NAMES = ("Packages", "Packages.gz", "Packages.xz")
STRIPPED_FIELDS = {"filename", "size", "md5sum", "sha1", "sha256", "sha512", "description-md5"}

PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")
VERSION_RE = re.compile(r"^(?:[0-9]+:)?[0-9][A-Za-z0-9.+~-]*$")
ARCH_RE = re.compile(r"^(amd64|all)$")
CODENAME_RE = re.compile(r"^[a-z][a-z0-9]{1,15}$")
FPR_RE = re.compile(r"^(?:0x)?([0-9A-Fa-f]{16}|[0-9A-Fa-f]{40}|[0-9A-Fa-f]{64})!?$")
FIELD_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*):(.*)$")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class ReleaseError(Exception):
    pass


# --- small helpers ---------------------------------------------------------------------

def run(argv: list[str], *, env: dict | None = None, input_bytes: bytes | None = None,
        timeout: float = 300) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, input=input_bytes, capture_output=True, timeout=timeout, check=False,
                              env=env, stdin=None if input_bytes is not None else subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReleaseError(f"{argv[0]} could not run: {type(exc).__name__}: {exc}") from exc


def digests(path: Path) -> tuple[int, str, str]:
    """(size, sha256, sha512) of a file."""
    h256, h512, size = hashlib.sha256(), hashlib.sha512(), 0
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            size += len(block)
            h256.update(block)
            h512.update(block)
    return size, h256.hexdigest(), h512.hexdigest()


def atomic_write(path: Path, data: bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def rfc2822(moment: datetime) -> str:
    """'Sat, 06 Dec 2026 12:00:00 UTC' without depending on the locale."""
    moment = moment.astimezone(timezone.utc)
    return (f"{DAYS[moment.weekday()]}, {moment.day:02d} {MONTHS[moment.month - 1]} {moment.year} "
            f"{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d} UTC")


def parse_rfc2822(value: str) -> datetime:
    m = re.fullmatch(r"(?:[A-Z][a-z]{2}, )?(\d{1,2}) ([A-Z][a-z]{2}) (\d{4}) (\d{2}):(\d{2}):(\d{2}) (UTC|GMT|\+0000)",
                     value.strip())
    if not m or m.group(2) not in MONTHS:
        raise ReleaseError(f"not a date: {value!r}")
    return datetime(int(m.group(3)), MONTHS.index(m.group(2)) + 1, int(m.group(1)), int(m.group(4)),
                    int(m.group(5)), int(m.group(6)), tzinfo=timezone.utc)


def load_release_conf(path: Path = RELEASE_CONF) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for line in text.splitlines():
        m = re.fullmatch(r'\s*([A-Z_]+)="([^"]*)"\s*(#.*)?', line)
        if m:
            values[m.group(1)] = m.group(2)
    return values


# --- deb822 ------------------------------------------------------------------------------

def parse_stanzas(text: str) -> list[list[tuple[str, str]]]:
    """Paragraphs of 'Field: value' lines (continuation lines start with a space)."""
    stanzas: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    for raw in text.split("\n"):
        if raw.strip() == "":
            if current:
                stanzas.append(current)
                current = []
            continue
        if raw[0] in " \t":
            if not current:
                raise ReleaseError("continuation line without a field")
            name, value = current[-1]
            current[-1] = (name, value + "\n" + raw)
            continue
        m = FIELD_RE.match(raw)
        if not m:
            raise ReleaseError(f"not a control field: {raw[:60]!r}")
        current.append((m.group(1), m.group(2).strip() if "\n" not in m.group(2) else m.group(2)))
    if current:
        stanzas.append(current)
    return stanzas


def field_map(stanza: list[tuple[str, str]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in stanza:
        key = name.lower()
        if key in out:
            raise ReleaseError(f"duplicate field {name}")
        out[key] = value
    return out


def render_stanza(stanza: list[tuple[str, str]]) -> str:
    lines = []
    for name, value in stanza:
        first, *rest = value.split("\n")
        lines.append(f"{name}: {first.strip()}" if first.strip() else f"{name}:")
        lines.extend(rest)
    return "\n".join(lines) + "\n"


# --- packages ------------------------------------------------------------------------------

@dataclass
class Deb:
    path: Path
    control: list[tuple[str, str]]
    package: str
    version: str
    architecture: str
    source: str
    size: int = 0
    sha256: str = ""
    sha512: str = ""

    @property
    def pool_path(self) -> str:
        prefix = self.source[:4] if self.source.startswith("lib") and len(self.source) > 3 else self.source[0]
        version = self.version.split(":", 1)[-1]
        return f"pool/{COMPONENT}/{prefix}/{self.source}/{self.package}_{version}_{self.architecture}.deb"


def read_deb(path: Path) -> Deb:
    proc = run(["dpkg-deb", "--field", str(path)])
    if proc.returncode != 0:
        raise ReleaseError(f"{path.name}: not a Debian package ({proc.stderr.decode(errors='replace').strip()[:200]})")
    stanzas = parse_stanzas(proc.stdout.decode("utf-8", errors="strict"))
    if len(stanzas) != 1:
        raise ReleaseError(f"{path.name}: control file has {len(stanzas)} paragraphs")
    control = [(n, v) for n, v in stanzas[0] if n.lower() not in STRIPPED_FIELDS]
    fields = field_map(control)
    package, version, arch = fields.get("package", ""), fields.get("version", ""), fields.get("architecture", "")
    if not PACKAGE_RE.fullmatch(package):
        raise ReleaseError(f"{path.name}: invalid package name {package!r}")
    if not VERSION_RE.fullmatch(version):
        raise ReleaseError(f"{path.name}: invalid version {version!r}")
    if not ARCH_RE.fullmatch(arch):
        raise ReleaseError(f"{path.name}: architecture {arch!r} is not amd64 or all")
    source = fields.get("source", package).split(" ", 1)[0].strip()
    if not PACKAGE_RE.fullmatch(source):
        raise ReleaseError(f"{path.name}: invalid source name {source!r}")
    if control[0][0].lower() != "package":
        control = [c for c in control if c[0].lower() == "package"] + [c for c in control if c[0].lower() != "package"]
    deb = Deb(path, control, package, version, arch, source)
    deb.size, deb.sha256, deb.sha512 = digests(path)
    return deb


def packages_entry(deb: Deb) -> str:
    stanza = list(deb.control) + [("Filename", deb.pool_path), ("Size", str(deb.size)), ("SHA256", deb.sha256),
                                  ("SHA512", deb.sha512)]
    return render_stanza(stanza)


def collect_debs(inputs: list[str]) -> list[Path]:
    files: list[Path] = []
    for item in inputs:
        path = Path(item)
        if path.is_dir():
            files.extend(sorted(p for p in path.iterdir() if p.suffix == ".deb" and p.is_file()))
        elif path.is_file() and path.suffix == ".deb":
            files.append(path)
        else:
            raise ReleaseError(f"{item}: not a .deb file or a directory")
    if not files:
        raise ReleaseError("no .deb files given")
    return files


# --- OpenPGP signing (gpg) and verification (sqv or gpgv) ------------------------------

def short_tmp() -> str:
    """A temporary directory short enough for gpg-agent's socket path."""
    tmp = tempfile.gettempdir()
    return tmp if len(tmp) <= 40 else "/tmp"


class Signer:
    """Signs with gpg: a key file in a private temporary home, or a key in an existing home."""

    def __init__(self, *, key_file: Path | None = None, key_id: str | None = None, gnupghome: Path | None = None,
                 passphrase_file: Path | None = None):
        if key_file is None and key_id is None:
            raise ReleaseError("signing needs --key-file or --key-id")
        if key_id is not None and not FPR_RE.fullmatch(key_id):
            raise ReleaseError("--key-id must be a key ID or fingerprint in hexadecimal")
        if shutil.which("gpg") is None:
            raise ReleaseError("gpg is not installed (Debian package gpg)")
        self.key_file, self.passphrase_file = key_file, passphrase_file
        self.key_id = FPR_RE.fullmatch(key_id).group(1).upper() if key_id else None
        self._tmp: str | None = None
        if key_file is not None:
            self._tmp = tempfile.mkdtemp(prefix="bwgpg-", dir=short_tmp())
            os.chmod(self._tmp, 0o700)
            self.home = Path(self._tmp)
        else:
            self.home = Path(gnupghome or os.environ.get("GNUPGHOME") or Path.home() / ".gnupg")
        self.env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GNUPGHOME": str(self.home), "HOME": str(self.home)}
        for var in ("GPG_TTY", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR"):
            if var in os.environ and key_file is None:
                self.env[var] = os.environ[var]

    def __enter__(self) -> "Signer":
        try:
            if self.key_file is not None:
                self._import()
            self.fingerprint = self._signing_fingerprint()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        if self._tmp:
            run(["gpgconf", "--homedir", self._tmp, "--kill", "all"], env=self.env, timeout=30)
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None

    def _gpg(self, *args: str, input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
        argv = ["gpg", "--homedir", str(self.home), "--batch", "--no-tty", "--yes", "--no-auto-key-locate",
                "--no-auto-key-retrieve"]
        if self.passphrase_file is not None:
            argv += ["--pinentry-mode", "loopback", "--passphrase-file", str(self.passphrase_file)]
        return run(argv + list(args), env=self.env, input_bytes=input_bytes)

    def _import(self) -> None:
        if not self.key_file.is_file():
            raise ReleaseError(f"{self.key_file}: no such key file")
        proc = self._gpg("--import", str(self.key_file))
        if proc.returncode != 0:
            raise ReleaseError(f"the signing key could not be imported: {proc.stderr.decode(errors='replace')[-300:]}")

    def _signing_fingerprint(self) -> str:
        """The fingerprint of the (sub)key that will sign: usable secret key with signing capability."""
        args = ["--with-colons", "--fixed-list-mode", "--with-fingerprint", "--with-fingerprint", "--list-secret-keys"]
        if self.key_id:
            args.append(self.key_id)
        proc = self._gpg(*args)
        if proc.returncode != 0:
            raise ReleaseError("no secret key found for signing" + (f" ({self.key_id})" if self.key_id else ""))
        candidates: list[str] = []
        current = None
        for line in proc.stdout.decode(errors="replace").splitlines():
            parts = line.split(":")
            if parts[0] in ("sec", "ssb"):
                # field 12: capabilities; field 15: card serial or "+" / "#" (no secret part)
                usable = "s" in parts[11] and parts[1] not in ("r", "e", "d", "i") and \
                    (len(parts) < 15 or parts[14] != "#")
                current = usable
            elif parts[0] == "fpr" and current is not None:
                if current:
                    candidates.append(parts[9].upper())
                current = None
        if self.key_id:
            exact = [c for c in candidates if c.endswith(self.key_id)]
            if exact:
                return exact[0]
        if len(candidates) == 1:
            return candidates[0]
        if not candidates:
            raise ReleaseError("the key has no usable secret signing (sub)key (offline primary without a "
                               "signing subkey?)")
        raise ReleaseError("several signing keys are available; name one with --key-id")

    def sign(self, data_path: Path, out: Path, *, clear: bool = False, armor: bool = True) -> None:
        tmp = out.with_name(f".{out.name}.signing")
        mode = ["--clearsign"] if clear else ["--detach-sign"]
        proc = self._gpg("--digest-algo", "SHA512", "--local-user", f"{self.fingerprint}!",
                         *(["--armor"] if armor else []), *mode, "--output", str(tmp), str(data_path))
        if proc.returncode != 0 or not tmp.is_file():
            tmp.unlink(missing_ok=True)
            raise ReleaseError(f"signing failed: {proc.stderr.decode(errors='replace')[-300:]}")
        os.chmod(tmp, 0o644)
        os.replace(tmp, out)

    def export_public(self, out: Path) -> None:
        proc = self._gpg("--export", "--export-options", "export-minimal", self.fingerprint)
        if proc.returncode != 0 or not proc.stdout:
            raise ReleaseError("the public key could not be exported")
        check_public_keyring(proc.stdout)
        atomic_write(out, proc.stdout, 0o644)


def check_public_keyring(data: bytes) -> None:
    """Refuse anything but OpenPGP public key packets at the start (no secret key material)."""
    if not data:
        raise ReleaseError("empty keyring")
    tag = data[0]
    if tag & 0x80 == 0:
        raise ReleaseError("not a binary OpenPGP keyring")
    packet = (tag & 0x3F) if tag & 0x40 else ((tag >> 2) & 0x0F)
    if packet != 6:                         # 6: public key; 5 would be a secret key
        raise ReleaseError("the keyring does not start with a public key")
    if b"PRIVATE KEY BLOCK" in data:              # an armored secret key
        raise ReleaseError("the keyring contains secret key material")


def verifier() -> str:
    for tool in ("sqv", "gpgv"):
        if shutil.which(tool):
            return tool
    raise ReleaseError("neither sqv nor gpgv is installed")


def verify_detached(keyring: Path, signature: Path, data: Path) -> tuple[bool, str]:
    tool = verifier()
    if tool == "sqv":
        proc = run(["sqv", "--keyring", str(keyring), str(signature), str(data)])
    else:
        with tempfile.TemporaryDirectory(prefix="bwgpgv-", dir=short_tmp()) as home:
            proc = run(["gpgv", "--homedir", home, "--keyring", str(Path(keyring).resolve()), str(signature),
                        str(data)], env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    return proc.returncode == 0, f"{tool}: {(proc.stderr or proc.stdout).decode(errors='replace').strip()[-300:]}"


def split_clearsigned(text: str) -> tuple[str, str]:
    """(signed text, armored signature) of a cleartext-signed message (RFC 4880, section 7)."""
    lines = text.split("\n")
    if not lines or lines[0] != "-----BEGIN PGP SIGNED MESSAGE-----":
        raise ReleaseError("InRelease is not a cleartext-signed message")
    i = 1
    while i < len(lines) and lines[i].strip() != "":
        if not lines[i].startswith("Hash: "):
            raise ReleaseError("unexpected armor header in InRelease")
        i += 1
    i += 1
    body: list[str] = []
    while i < len(lines) and lines[i] != "-----BEGIN PGP SIGNATURE-----":
        line = lines[i]
        if line.startswith("-"):
            if not line.startswith("- "):
                raise ReleaseError("badly dash-escaped line in InRelease")
            line = line[2:]
        body.append(line)
        i += 1
    if i >= len(lines):
        raise ReleaseError("InRelease has no signature")
    end = next((j for j in range(i, len(lines)) if lines[j] == "-----END PGP SIGNATURE-----"), None)
    if end is None or any(line.strip() for line in lines[end + 1:]):
        raise ReleaseError("unexpected content after the signature in InRelease")
    # The line break before the signature is not part of the signed text.
    return "\n".join(body), "\n".join(lines[i:end + 1]) + "\n"


def verify_inrelease(keyring: Path, inrelease: Path, release: Path | None = None) -> tuple[bool, str]:
    """Verify InRelease as apt does: split it, verify the detached signature over the text."""
    signed, signature = split_clearsigned(inrelease.read_text(encoding="utf-8"))
    if release is not None and release.read_text(encoding="utf-8") != signed + "\n":
        return False, "InRelease and Release differ"
    with tempfile.TemporaryDirectory(prefix="bwinrel-", dir=short_tmp()) as tmp:
        data, sig = Path(tmp) / "data", Path(tmp) / "data.asc"
        data.write_text(signed, encoding="utf-8")
        sig.write_text(signature, encoding="ascii")
        return verify_detached(keyring, sig, data)


# --- repository -----------------------------------------------------------------------------

@dataclass
class Repo:
    root: Path
    codename: str
    version: str | None = None
    valid_days: int = DEFAULT_VALID_DAYS
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc).replace(microsecond=0))

    def suite(self, channel: str) -> str:
        if channel not in CHANNELS:
            raise ReleaseError(f"unknown channel {channel!r} (channels: {', '.join(CHANNELS)})")
        return f"{self.codename}-{channel}"

    def suite_dir(self, channel: str) -> Path:
        return self.root / "dists" / self.suite(channel)

    def index_dir(self, channel: str) -> Path:
        return self.suite_dir(channel) / COMPONENT / f"binary-{ARCH}"

    @contextlib.contextmanager
    def locked(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / ".lock", "w") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ReleaseError(f"{self.root} is being changed by another release command") from None
            yield

    # --- pool ---
    def add_to_pool(self, deb: Deb) -> None:
        """Copy a package into the pool. A published file is never replaced by different content."""
        target = self.root / deb.pool_path
        if target.exists():
            size, sha256, _ = digests(target)
            if (size, sha256) != (deb.size, deb.sha256):
                raise ReleaseError(f"{deb.pool_path} is already published with different content: "
                                   f"publish a new version instead of replacing {deb.package} {deb.version}")
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.part")
        shutil.copyfile(deb.path, tmp)
        if digests(tmp)[1] != deb.sha256:
            tmp.unlink(missing_ok=True)
            raise ReleaseError(f"{deb.path.name} changed while it was copied")
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)

    # --- indexes ---
    def current_packages(self, channel: str) -> str | None:
        path = self.index_dir(channel) / "Packages"
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def write_indexes(self, channel: str, packages_text: str) -> None:
        index = self.index_dir(channel)
        raw = packages_text.encode("utf-8")
        blobs = {"Packages": raw, "Packages.gz": gzip.compress(raw, compresslevel=9, mtime=0),
                 "Packages.xz": lzma.compress(raw, preset=6)}
        # apt fetches an index by the strongest hash Release lists (SHA512), so both exist.
        for name, data in blobs.items():
            atomic_write(index / "by-hash" / "SHA256" / hashlib.sha256(data).hexdigest(), data)
            atomic_write(index / "by-hash" / "SHA512" / hashlib.sha512(data).hexdigest(), data)
        for name, data in blobs.items():
            atomic_write(index / name, data)

    def release_text(self, channel: str) -> str:
        suite = self.suite(channel)
        base = self.suite_dir(channel)
        files = []
        for name in INDEX_NAMES:
            path = base / COMPONENT / f"binary-{ARCH}" / name
            size, sha256, sha512 = digests(path)
            files.append((f"{COMPONENT}/binary-{ARCH}/{name}", size, sha256, sha512))
        width = max(len(str(f[1])) for f in files)
        fields = [("Origin", ORIGIN), ("Label", LABEL), ("Suite", suite), ("Codename", suite)]
        if self.version:
            fields.append(("Version", self.version))
        fields += [("Date", rfc2822(self.now)),
                   ("Valid-Until", rfc2822(self.now + timedelta(days=self.valid_days))),
                   ("Architectures", ARCH), ("Components", COMPONENT),
                   ("Description", f"{LABEL} packages, {channel} channel ({self.codename})"),
                   ("Acquire-By-Hash", "yes")]
        text = "".join(f"{k}: {v}\n" for k, v in fields)
        text += "SHA256:\n" + "".join(f" {h256} {size:>{width}} {name}\n" for name, size, h256, _ in files)
        text += "SHA512:\n" + "".join(f" {h512} {size:>{width}} {name}\n" for name, size, _, h512 in files)
        return text

    def sign_suite(self, channel: str, signer: Signer) -> None:
        base = self.suite_dir(channel)
        old_release = base / "Release"
        keep = referenced_hashes(old_release) if old_release.is_file() else set()
        text = self.release_text(channel)
        staged = base / ".Release.new"
        atomic_write(staged, text.encode("utf-8"))
        signer.sign(staged, base / ".Release.gpg.new")
        signer.sign(staged, base / ".InRelease.new", clear=True)
        with tempfile.TemporaryDirectory(prefix="bwkey-", dir=short_tmp()) as tmp:
            keyring = Path(tmp) / "key.pgp"
            signer.export_public(keyring)
            ok, why = verify_detached(keyring, base / ".Release.gpg.new", staged)
            ok2, why2 = verify_inrelease(keyring, base / ".InRelease.new", staged)
        if not (ok and ok2):
            for name in (".Release.new", ".Release.gpg.new", ".InRelease.new"):
                (base / name).unlink(missing_ok=True)
            raise ReleaseError(f"the new signature does not verify: {why if not ok else why2}")
        os.replace(base / ".Release.new", base / "Release")
        os.replace(base / ".Release.gpg.new", base / "Release.gpg")
        os.replace(base / ".InRelease.new", base / "InRelease")
        keep |= referenced_hashes(base / "Release")
        for algorithm in ("SHA256", "SHA512"):
            by_hash = self.index_dir(channel) / "by-hash" / algorithm
            if by_hash.is_dir():
                for path in by_hash.iterdir():
                    if path.name not in keep and not path.name.startswith("."):
                        path.unlink()

    def channels_present(self) -> list[str]:
        return [c for c in CHANNELS if (self.suite_dir(c) / "Release").is_file()]


def referenced_hashes(release: Path) -> set[str]:
    try:
        fields = field_map(parse_stanzas(release.read_text(encoding="utf-8"))[0])
    except (OSError, ReleaseError, IndexError):
        return set()
    return {line.split()[0] for key in ("sha256", "sha512") for line in fields.get(key, "").split("\n")
            if line.strip()}


def build_packages_text(debs: list[Deb]) -> str:
    seen: dict[tuple[str, str, str], Deb] = {}
    for deb in debs:
        key = (deb.package, deb.version, deb.architecture)
        if key in seen and seen[key].sha256 != deb.sha256:
            raise ReleaseError(f"two different files for {deb.package} {deb.version} {deb.architecture}")
        seen[key] = deb
    return "\n".join(packages_entry(seen[k]) for k in sorted(seen))


# --- verification --------------------------------------------------------------------------------

def verify_repo(root: Path, keyring: Path, codename: str, channels: list[str] | None = None,
                now: datetime | None = None) -> list[str]:
    """Problems with a published repository (empty: everything verifies)."""
    now = now or datetime.now(timezone.utc)
    repo = Repo(root, codename)
    problems: list[str] = []
    channels = channels or repo.channels_present()
    if not channels:
        return [f"{root}: no signed suite found"]
    for channel in channels:
        base = repo.suite_dir(channel)
        name = repo.suite(channel)
        release, inrelease, gpgsig = base / "Release", base / "InRelease", base / "Release.gpg"
        if not (release.is_file() and inrelease.is_file() and gpgsig.is_file()):
            problems.append(f"{name}: Release, InRelease or Release.gpg missing")
            continue
        try:
            ok, why = verify_inrelease(keyring, inrelease, release)
        except ReleaseError as exc:
            ok, why = False, str(exc)
        if not ok:
            problems.append(f"{name}: InRelease does not verify ({why})")
            continue
        ok, why = verify_detached(keyring, gpgsig, release)
        if not ok:
            problems.append(f"{name}: Release.gpg does not verify ({why})")
            continue
        fields = field_map(parse_stanzas(release.read_text(encoding="utf-8"))[0])
        if fields.get("suite") != name:
            problems.append(f"{name}: Release names suite {fields.get('suite')!r}")
        try:
            if parse_rfc2822(fields.get("valid-until", "")) <= now:
                problems.append(f"{name}: expired (Valid-Until {fields.get('valid-until')}); re-sign it")
        except ReleaseError:
            problems.append(f"{name}: no valid Valid-Until")
        listed = {}
        for line in fields.get("sha256", "").split("\n"):
            parts = line.split()
            if len(parts) == 3:
                listed[parts[2]] = (int(parts[1]), parts[0])
        packages_rel = f"{COMPONENT}/binary-{ARCH}/Packages"
        if packages_rel not in listed:
            problems.append(f"{name}: Release does not list {packages_rel}")
            continue
        for rel, (size, sha256) in listed.items():
            path = base / rel
            if not path.is_file():
                problems.append(f"{name}: {rel} listed but missing")
                continue
            got = digests(path)
            if (got[0], got[1]) != (size, sha256):
                problems.append(f"{name}: {rel} does not match its hash in Release")
        try:
            stanzas = parse_stanzas((base / packages_rel).read_text(encoding="utf-8"))
        except (OSError, ReleaseError) as exc:
            problems.append(f"{name}: Packages unreadable ({exc})")
            continue
        for stanza in stanzas:
            entry = field_map(stanza)
            rel = entry.get("filename", "")
            pool = (root / rel).resolve()
            if not rel.startswith(f"pool/{COMPONENT}/") or ".." in rel.split("/") or root.resolve() not in pool.parents:
                problems.append(f"{name}: {entry.get('package')}: file outside the pool ({rel!r})")
                continue
            if not pool.is_file():
                problems.append(f"{name}: {rel} missing")
                continue
            size, sha256, sha512 = digests(pool)
            if str(size) != entry.get("size") or sha256 != entry.get("sha256") or sha512 != entry.get("sha512"):
                problems.append(f"{name}: {rel} does not match its hashes in Packages")
    return problems


def sums_text(files: list[Path], algorithm: str) -> str:
    lines = []
    for path in sorted(files, key=lambda p: p.name):
        size, sha256, sha512 = digests(path)
        lines.append(f"{sha256 if algorithm == 'sha256' else sha512}  {path.name}")
    return "\n".join(lines) + "\n"


def verify_artifacts(directory: Path, keyring: Path) -> list[str]:
    problems: list[str] = []
    found = False
    for algorithm in ("sha256", "sha512"):
        sums = directory / f"{algorithm.upper()}SUMS"
        sig = directory / f"{algorithm.upper()}SUMS.sign"
        if not sums.is_file():
            continue
        found = True
        ok, why = verify_detached(keyring, sig, sums) if sig.is_file() else (False, "no .sign file")
        if not ok:
            problems.append(f"{sums.name}: signature does not verify ({why})")
            continue
        for line in sums.read_text(encoding="utf-8").splitlines():
            m = re.fullmatch(r"([0-9a-f]{64}|[0-9a-f]{128})  ([^/\x00]+)", line)
            if not m:
                problems.append(f"{sums.name}: malformed line {line[:80]!r}")
                continue
            path = directory / m.group(2)
            if not path.is_file():
                problems.append(f"{sums.name}: {m.group(2)} missing")
                continue
            _, sha256, sha512 = digests(path)
            if m.group(1) != (sha256 if algorithm == "sha256" else sha512):
                problems.append(f"{m.group(2)}: does not match {sums.name}")
            detached = directory / f"{m.group(2)}.sig"
            if algorithm == "sha256" and detached.is_file():
                ok, why = verify_detached(keyring, detached, path)
                if not ok:
                    problems.append(f"{detached.name}: does not verify ({why})")
    if not found:
        problems.append(f"{directory}: no SHA256SUMS or SHA512SUMS")
    return problems


# --- commands ------------------------------------------------------------------------------

def signer_from(args) -> Signer:
    return Signer(key_file=Path(args.key_file) if args.key_file else None, key_id=args.key_id,
                  gnupghome=Path(args.gnupghome) if args.gnupghome else None,
                  passphrase_file=Path(args.passphrase_file) if args.passphrase_file else None)


def repo_from(args) -> Repo:
    conf = load_release_conf()
    codename = args.codename or conf.get("BOSWAS_BASE_CODENAME") or "trixie"
    if not CODENAME_RE.fullmatch(codename):
        raise ReleaseError(f"invalid codename {codename!r}")
    now = datetime.fromtimestamp(args.now, timezone.utc) if getattr(args, "now", None) is not None \
        else datetime.now(timezone.utc).replace(microsecond=0)
    valid = getattr(args, "valid_days", DEFAULT_VALID_DAYS)
    if not 1 <= valid <= 90:
        raise ReleaseError("--valid-days must be 1 to 90")
    return Repo(Path(args.repo), codename, version=getattr(args, "release_version", None) or None,
                valid_days=valid, now=now)


def cmd_publish(args) -> int:
    repo = repo_from(args)
    repo.suite(args.channel)
    debs = [read_deb(p) for p in collect_debs(args.debs)]
    text = build_packages_text(debs)
    with repo.locked(), signer_from(args) as signer:
        for deb in debs:
            repo.add_to_pool(deb)
        repo.write_indexes(args.channel, text)
        repo.sign_suite(args.channel, signer)
    print(f"published {len(debs)} package(s) to {repo.suite(args.channel)}, signed by {signer.fingerprint}")
    return 0


def cmd_promote(args) -> int:
    repo = repo_from(args)
    if args.source == args.target:
        raise ReleaseError("--from and --to name the same channel")
    text = repo.current_packages(args.source)
    if text is None:
        raise ReleaseError(f"{repo.suite(args.source)} has not been published")
    repo.suite(args.target)
    for stanza in parse_stanzas(text):
        entry = field_map(stanza)
        path = repo.root / entry["filename"]
        if not path.is_file() or digests(path)[1] != entry.get("sha256"):
            raise ReleaseError(f"{entry['filename']} is missing or damaged; nothing promoted")
    with repo.locked(), signer_from(args) as signer:
        repo.write_indexes(args.target, text)
        repo.sign_suite(args.target, signer)
    print(f"promoted {repo.suite(args.source)} to {repo.suite(args.target)} (same files, re-signed)")
    return 0


def cmd_resign(args) -> int:
    repo = repo_from(args)
    channels = [args.channel] if args.channel else repo.channels_present()
    if not channels:
        raise ReleaseError("nothing to re-sign")
    with repo.locked(), signer_from(args) as signer:
        for channel in channels:
            if repo.current_packages(channel) is None:
                raise ReleaseError(f"{repo.suite(channel)} has not been published")
            repo.sign_suite(channel, signer)
    print(f"re-signed {', '.join(repo.suite(c) for c in channels)}")
    return 0


def cmd_sign_artifacts(args) -> int:
    files = [Path(f) for f in args.files]
    for path in files:
        if not path.is_file():
            raise ReleaseError(f"{path}: no such file")
    directory = Path(args.dir) if args.dir else files[0].parent
    if any(p.resolve().parent != directory.resolve() for p in files):
        raise ReleaseError("the files must be in the output directory (checksum files name them by base name)")
    with signer_from(args) as signer:
        for algorithm in ("sha256", "sha512"):
            sums = directory / f"{algorithm.upper()}SUMS"
            atomic_write(sums, sums_text(files, algorithm).encode())
            signer.sign(sums, directory / f"{sums.name}.sign")
        for path in files:
            signer.sign(path, directory / f"{path.name}.sig", armor=False)
        with tempfile.TemporaryDirectory(prefix="bwkey-", dir=short_tmp()) as tmp:
            keyring = Path(tmp) / "key.pgp"
            signer.export_public(keyring)
            problems = verify_artifacts(directory, keyring)
    if problems:
        raise ReleaseError("; ".join(problems))
    print(f"signed {len(files)} file(s) in {directory} with {signer.fingerprint}")
    return 0


def cmd_export_key(args) -> int:
    with signer_from(args) as signer:
        signer.export_public(Path(args.output))
    print(f"public key of {signer.fingerprint} written to {args.output}")
    return 0


def cmd_verify(args) -> int:
    conf = load_release_conf()
    codename = args.codename or conf.get("BOSWAS_BASE_CODENAME") or "trixie"
    problems = verify_repo(Path(args.repo), Path(args.keyring), codename, [args.channel] if args.channel else None)
    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print(f"OK: {args.repo} verifies against {args.keyring} ({verifier()})")
    return 1 if problems else 0


def cmd_verify_artifacts(args) -> int:
    problems = verify_artifacts(Path(args.dir), Path(args.keyring))
    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print(f"OK: release files in {args.dir} verify against {args.keyring} ({verifier()})")
    return 1 if problems else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="release-repo.py", description="Boswas OS signed APT repository and release files.")
    sub = p.add_subparsers(dest="command", required=True)

    def signing(s):
        s.add_argument("--key-file")
        s.add_argument("--key-id")
        s.add_argument("--gnupghome")
        s.add_argument("--passphrase-file")

    def repo(s):
        s.add_argument("--repo", required=True)
        s.add_argument("--codename", help="Debian codename (default: BOSWAS_BASE_CODENAME of release.conf)")
        s.add_argument("--valid-days", type=int, default=DEFAULT_VALID_DAYS)
        s.add_argument("--release-version", help="Version field of the Release files")
        s.add_argument("--now", type=int, help=argparse.SUPPRESS)

    s = sub.add_parser("publish", help="set a channel to exactly these packages and sign it")
    repo(s), signing(s)
    s.add_argument("--channel", required=True, choices=CHANNELS)
    s.add_argument("debs", nargs="+")
    s.set_defaults(handler=cmd_publish)
    s = sub.add_parser("promote", help="give a channel the package set of another (same files)")
    repo(s), signing(s)
    s.add_argument("--from", dest="source", required=True, choices=CHANNELS)
    s.add_argument("--to", dest="target", required=True, choices=CHANNELS)
    s.set_defaults(handler=cmd_promote)
    s = sub.add_parser("resign", help="sign again with a new Date and Valid-Until")
    repo(s), signing(s)
    s.add_argument("--channel", choices=CHANNELS)
    s.set_defaults(handler=cmd_resign)
    s = sub.add_parser("sign-artifacts", help="SHA256SUMS, SHA512SUMS and detached signatures")
    signing(s)
    s.add_argument("--dir")
    s.add_argument("files", nargs="+")
    s.set_defaults(handler=cmd_sign_artifacts)
    s = sub.add_parser("export-key", help="write the public key (binary keyring, .pgp)")
    signing(s)
    s.add_argument("--output", required=True)
    s.set_defaults(handler=cmd_export_key)
    s = sub.add_parser("verify", help="verify signatures and every hash of a repository")
    s.add_argument("--repo", required=True)
    s.add_argument("--keyring", required=True)
    s.add_argument("--codename")
    s.add_argument("--channel", choices=CHANNELS)
    s.set_defaults(handler=cmd_verify)
    s = sub.add_parser("verify-artifacts", help="verify signed checksum files and detached signatures")
    s.add_argument("--dir", required=True)
    s.add_argument("--keyring", required=True)
    s.set_defaults(handler=cmd_verify_artifacts)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except ReleaseError as exc:
        sys.stderr.write(f"release-repo.py: {exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
