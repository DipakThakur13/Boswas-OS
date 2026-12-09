"""Reading the system journal and installing a file, for the person or an AI agent acting for them (ADR-0090).

journal-read  [--unit=NAME] [--since=WHEN] [--until=WHEN] [--priority=LEVEL] [--lines=N] [--boot]
    The system journal (every unit and user, which the person's own account may not read), newest last, at most
    MAX_LINES lines and MAX_TEXT bytes. Each option is checked against a pattern; journalctl gets no other
    argument.

install-file  SOURCE DESTINATION [--mode=MODE]
    Copies a regular file of the person's (not a link, at most MAX_FILE bytes) to DESTINATION as root:root with
    MODE (0644 by default). DESTINATION is under /etc, /usr/local or /opt, never where accounts, sign-in,
    administrator rights, the package trust or Boswas' own policy live (DENIED), and every directory on its way
    must already exist as a real directory (no link) owned by root. A file it replaces is kept first in
    BACKUP_DIR, and the result names that copy so the change can be undone.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import time

from .context import Context
from .protocol import SysopsError
from .runner import argv

TIMEOUT = 60
MAX_LINES, DEFAULT_LINES = 2000, 200
MAX_TEXT = 256 * 1024
MAX_FILE = 16 * 1024 * 1024
BACKUP_DIR = "/var/backups/boswas-sysops"

UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9@_.:\\-]{0,199}")
WHEN = re.compile(r"(today|yesterday|now|-\d{1,6}(s|min|h|d|w)|\d{4}-\d\d-\d\d( \d\d:\d\d(:\d\d)?)?)")
PRIORITIES = ("emerg", "alert", "crit", "err", "warning", "notice", "info", "debug")

ALLOWED_PREFIXES = ("/etc/", "/usr/local/", "/opt/")
# Accounts and passwords, sign-in, administrator rights, polkit, the package trust, Boswas' own policy (an agent
# must not loosen its limits), and the boot: changed only by the tools made for them.
DENIED = ("/etc/passwd", "/etc/shadow", "/etc/group", "/etc/gshadow", "/etc/subuid", "/etc/subgid",
          "/etc/sudoers", "/etc/sudoers.d/", "/etc/pam.d/", "/etc/security/", "/etc/polkit-1/", "/etc/apt/",
          "/etc/boswas/", "/etc/ssh/", "/etc/crypttab", "/etc/fstab", "/etc/default/grub", "/etc/grub.d/",
          "/etc/kernel/", "/etc/initramfs-tools/", "/etc/ld.so.preload", "/etc/environment", "/etc/profile",
          "/etc/profile.d/", "/etc/shells", "/etc/login.defs", "/etc/nsswitch.conf", "/etc/live/")
MODES = {"0644": 0o644, "0640": 0o640, "0600": 0o600, "0755": 0o755, "0750": 0o750, "0700": 0o700}


# --- journal-read ---------------------------------------------------------------------------------------

def journal_arguments(args: list[str]) -> list[str]:
    """journalctl's arguments for the options given; SysopsError for anything else."""
    out = ["--no-pager", "--quiet", "--output=short-iso"]
    lines, seen = DEFAULT_LINES, set()
    for arg in args:
        name, _, value = arg.partition("=")
        if name in seen:
            raise SysopsError("INVALID_ARGUMENT", f"{name} is given twice.")
        seen.add(name)
        if name == "--unit" and UNIT.fullmatch(value):
            out.append(f"--unit={value}")
        elif name in ("--since", "--until") and WHEN.fullmatch(value):
            out.append(f"{name}={value}")
        elif name == "--priority" and (value in PRIORITIES or value in tuple("01234567")):
            out.append(f"--priority={value}")
        elif name == "--lines" and value.isdigit() and 1 <= int(value) <= MAX_LINES:
            lines = int(value)
        elif arg == "--boot":
            out.append("--boot")
        else:
            raise SysopsError("INVALID_ARGUMENT", f"Not an option of journal-read: {arg[:80]!r}. Options: --unit=, "
                              "--since=, --until= (today, yesterday, -2h, 2026-12-09 10:00), --priority= (err, "
                              f"warning, ... or 0-7), --lines= (1-{MAX_LINES}), --boot.")
    out.append(f"--lines={lines}")
    return out


def journal_read(ctx: Context, args: list[str]) -> tuple[str, dict]:
    command = argv("journalctl", *journal_arguments(args))
    result = ctx.runner.run(command, TIMEOUT)
    if result.code != 0:
        raise SysopsError("FAILED", f"Reading the system journal failed (journalctl exit code {result.code}).",
                          {"detail": result.stderr.strip()[-1000:]})
    text = result.stdout
    truncated = len(text.encode("utf-8")) > MAX_TEXT
    if truncated:                                       # keep the newest lines
        text = text.encode("utf-8")[-MAX_TEXT:].decode("utf-8", errors="ignore").split("\n", 1)[-1]
    lines = text.splitlines()
    return f"{len(lines)} lines of the system journal.", {"lines": lines, "truncated": truncated}


# --- install-file ---------------------------------------------------------------------------------------

def _clean_path(path: str, what: str) -> str:
    if (not isinstance(path, str) or not path.startswith("/") or "\0" in path or "\n" in path or len(path) > 4096
            or os.path.normpath(path) != path or path.endswith("/")):
        raise SysopsError("INVALID_ARGUMENT", f"The {what} must be an absolute path, written plainly.")
    return path


def install_arguments(args: list[str]) -> tuple[str, str, int]:
    mode = 0o644
    rest = []
    for arg in args:
        if arg.startswith("--mode="):
            if arg[7:] not in MODES:
                raise SysopsError("INVALID_ARGUMENT", f"--mode is one of {', '.join(MODES)}.")
            mode = MODES[arg[7:]]
        else:
            rest.append(arg)
    if len(rest) != 2:
        raise SysopsError("INVALID_ARGUMENT", "Give the file to install and where: SOURCE DESTINATION [--mode=0644].")
    source, destination = _clean_path(rest[0], "file to install"), _clean_path(rest[1], "destination")
    if not destination.startswith(ALLOWED_PREFIXES):
        raise SysopsError("NOT_ALLOWED", "Files are installed under /etc, /usr/local or /opt only.")
    for denied in DENIED:
        if destination == denied.rstrip("/") or (denied.endswith("/") and destination.startswith(denied)):
            raise SysopsError("NOT_ALLOWED", f"{destination} is changed only by the tools made for it, not by "
                                             "install-file.")
    return source, destination, mode


def _read_source(ctx: Context, path: str) -> bytes:
    try:
        fd = os.open(ctx.root(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOCTTY)
    except FileNotFoundError:
        raise SysopsError("NOT_FOUND", f"{path} does not exist.") from None
    except OSError as exc:
        raise SysopsError("INVALID_ARGUMENT", f"{path} cannot be opened ({exc.strerror}).") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SysopsError("INVALID_ARGUMENT", f"{path} is not a regular file.")
        if st.st_uid not in (0, ctx.uid):
            raise SysopsError("NOT_ALLOWED", f"{path} belongs to another user.")
        if st.st_size > MAX_FILE:
            raise SysopsError("INVALID_ARGUMENT", f"{path} is larger than {MAX_FILE // (1024 * 1024)} MB.")
        chunks, size = [], 0
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_FILE:
                raise SysopsError("INVALID_ARGUMENT", f"{path} grew while it was being read.")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _check_directories(ctx: Context, destination: str) -> None:
    """Every directory from / to the destination's exists, is not a link, and (as root) belongs to root."""
    parts = destination.strip("/").split("/")[:-1]
    current = ""
    for part in parts:
        current += "/" + part
        try:
            st = os.lstat(ctx.root(current))
        except FileNotFoundError:
            raise SysopsError("NOT_FOUND", f"{current} does not exist; install-file makes no directories.") from None
        if not stat.S_ISDIR(st.st_mode):
            raise SysopsError("NOT_ALLOWED", f"{current} is not a directory (or is a link).")
        if os.geteuid() == 0 and (st.st_uid != 0 or st.st_mode & 0o022):
            raise SysopsError("NOT_ALLOWED", f"{current} is not a directory that only root may change.")


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def _backup(ctx: Context, destination: str, old: bytes) -> str:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    directory = f"{BACKUP_DIR}/{stamp}-{os.getpid()}"
    base = ctx.root(BACKUP_DIR)
    os.makedirs(base, mode=0o700, exist_ok=True)
    os.chmod(base, 0o700)
    os.makedirs(ctx.root(directory), mode=0o700, exist_ok=False)
    path = f"{directory}/{destination.strip('/').replace('/', '__')}"
    fd = os.open(ctx.root(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        _write_all(fd, old)
        os.fsync(fd)
    finally:
        os.close(fd)
    return path


def install_file(ctx: Context, args: list[str]) -> tuple[str, dict]:
    source, destination, mode = install_arguments(args)
    data = _read_source(ctx, source)
    _check_directories(ctx, destination)
    target = ctx.root(destination)
    backup, previous = None, None
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        st = None
    if st is not None:
        if not stat.S_ISREG(st.st_mode):
            raise SysopsError("NOT_ALLOWED", f"{destination} exists and is not a regular file (or is a link).")
        fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            old = b""
            while True:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                old += chunk
        finally:
            os.close(fd)
        previous = hashlib.sha256(old).hexdigest()
        backup = _backup(ctx, destination, old)
    ctx.emit.progress("install", None, f"Installing {destination}", cancellable=False)
    tmp = os.path.join(os.path.dirname(target), f".{os.path.basename(target)}.boswas-sysops.tmp")
    if os.path.lexists(tmp):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        if os.geteuid() == 0:
            os.fchown(fd, 0, 0)
        os.fchmod(fd, mode)
        _write_all(fd, data)
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.close(fd)
    os.replace(tmp, target)
    digest = hashlib.sha256(data).hexdigest()
    return (f"Installed {destination} ({len(data)} bytes, mode {mode:04o})"
            + (f"; the file it replaced is kept in {backup}." if backup else "."),
            {"destination": destination, "bytes": len(data), "mode": f"{mode:04o}", "sha256": digest,
             "replaced_sha256": previous, "backup": backup})
