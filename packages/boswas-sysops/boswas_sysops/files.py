"""Reading the system journal and installing a file, for the person or an AI agent acting for them (ADR-0090).

journal-read  [--unit=NAME] [--since=WHEN] [--until=WHEN] [--priority=LEVEL] [--lines=N] [--boot]
    The system journal (every unit and user, which the person's own account may not read), newest last, at most
    MAX_LINES lines and MAX_TEXT bytes. Each option is checked against a pattern; journalctl gets no other
    argument.

install-file  SOURCE DESTINATION [--mode=MODE]
    Copies a regular file of the person's (not a link, at most MAX_FILE bytes) to DESTINATION as root:root with
    MODE (0644 by default). DESTINATION is under /etc, /usr/local or /opt, never where accounts, sign-in,
    administrator rights, the package trust or Boswas' own policy live (DENIED), and every directory on its way
    must already exist as a real directory (no link) owned by root. Every change is recorded first in
    BACKUP_DIR/<id>/ (the file it replaces, or that there was none); the result's "undo" is that id.

restore-file  ID
    Undoes a change of install-file (or of restore-file, ADR-0091): puts back the file it replaced with its mode
    and owner, or removes the file it added. Refused when the file was changed since. It is itself recorded, so it
    can be undone in turn.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time

from . import plans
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
    return source, _check_destination(destination), mode


def _check_destination(destination: str) -> str:
    if not destination.startswith(ALLOWED_PREFIXES):
        raise SysopsError("NOT_ALLOWED", "Files are installed under /etc, /usr/local or /opt only.")
    for denied in DENIED:
        if destination == denied.rstrip("/") or (denied.endswith("/") and destination.startswith(denied)):
            raise SysopsError("NOT_ALLOWED", f"{destination} is changed only by the tools made for it, not by "
                                             "install-file.")
    return destination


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


CHANGE_SCHEMA = "boswas-sysops-change/1"
CHANGE_ID = re.compile(r"\d{8}T\d{6}Z-\d{9}-[0-9a-f]{4}")


def _read_existing(target: str) -> tuple[bytes, os.stat_result] | None:
    """The destination's content and status, None when it does not exist; refused when it is not a regular file."""
    try:
        fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError:
        raise SysopsError("NOT_ALLOWED", f"{target} exists and is not a regular file (or is a link).") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SysopsError("NOT_ALLOWED", f"{target} exists and is not a regular file (or is a link).")
        chunks = []
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks), st
    finally:
        os.close(fd)


def _record_change(ctx: Context, operation: str, destination: str, existing, installed: bytes | None) -> str:
    """Keep what `destination` held (or that it did not exist) in BACKUP_DIR/<id>/, so restore-file can put it
    back; the change's id."""
    base = ctx.root(BACKUP_DIR)
    os.makedirs(base, mode=0o700, exist_ok=True)
    os.chmod(base, 0o700)
    now = time.time_ns()
    ident = f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now / 1e9))}-{now % 10 ** 9:09d}-{os.urandom(2).hex()}"
    directory = ctx.root(f"{BACKUP_DIR}/{ident}")
    os.mkdir(directory, 0o700)
    meta = {"schema": CHANGE_SCHEMA, "operation": operation, "destination": destination,
            "existed": existing is not None,
            "installed_sha256": hashlib.sha256(installed).hexdigest() if installed is not None else None}
    if existing is not None:
        old, st = existing
        meta.update({"replaced_sha256": hashlib.sha256(old).hexdigest(), "mode": stat.S_IMODE(st.st_mode),
                     "uid": st.st_uid, "gid": st.st_gid})
        _write_new(os.path.join(directory, "previous"), old, 0o600)
    _write_new(os.path.join(directory, "change.json"),
               (json.dumps(meta, sort_keys=True) + "\n").encode("utf-8"), 0o600)
    return ident


def _write_new(path: str, data: bytes, mode: int) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode)
    try:
        _write_all(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace(target: str, data: bytes, mode: int, uid: int = 0, gid: int = 0) -> None:
    """Write target atomically (temporary file in its directory, then rename), never through a link."""
    tmp = os.path.join(os.path.dirname(target), f".{os.path.basename(target)}.boswas-sysops.tmp")
    if os.path.lexists(tmp):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        if os.geteuid() == 0:
            os.fchown(fd, uid, gid)
        os.fchmod(fd, mode)
        _write_all(fd, data)
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.close(fd)
    os.replace(tmp, target)


def source_digest(ctx: Context, args: list[str]) -> str:
    """The SHA-256 of what `install-file ARGS` would install now (for a plan, which pins it: plans.py)."""
    source, _destination, _mode = install_arguments(args)
    return hashlib.sha256(_read_source(ctx, source)).hexdigest()


def install_file(ctx: Context, args: list[str]) -> tuple[str, dict]:
    source, destination, mode = install_arguments(args)
    # A step of an approved plan installs what the file held when the plan was approved, or nothing. The plan
    # is asked before anything is read (a run that fails still used its grant up); what is compared is what was
    # read, and that is what is written below.
    pin = plans.pinned(ctx, "install-file", args)
    data = _read_source(ctx, source)
    if pin is not None and pin != hashlib.sha256(data).hexdigest():
        raise SysopsError("NOT_ALLOWED", f"{source} is not what it was when the plan was approved, so it was not "
                                         "installed. Ask for the step on its own (the person is asked for the "
                                         "password) or for a new plan.")
    _check_directories(ctx, destination)
    target = ctx.root(destination)
    existing = _read_existing(target)
    change = _record_change(ctx, "install-file", destination, existing, data)
    ctx.emit.progress("install", None, f"Installing {destination}", cancellable=False)
    _replace(target, data, mode)
    return (f"Installed {destination} ({len(data)} bytes, mode {mode:04o}). restore-file {change} undoes it.",
            {"destination": destination, "bytes": len(data), "mode": f"{mode:04o}",
             "sha256": hashlib.sha256(data).hexdigest(),
             "replaced_sha256": hashlib.sha256(existing[0]).hexdigest() if existing else None, "undo": change})


def restore_file(ctx: Context, args: list[str]) -> tuple[str, dict]:
    """Undo an install-file (or a restore-file): put back what the destination held, or remove a file it added.
    Refused when the file was changed since; the state it replaces is kept, so this can be undone in turn."""
    if len(args) != 1 or not CHANGE_ID.fullmatch(args[0]):
        raise SysopsError("INVALID_ARGUMENT", "Name one change, as install-file reported it (its \"undo\").")
    directory = ctx.root(f"{BACKUP_DIR}/{args[0]}")
    try:
        with open(os.path.join(directory, "change.json"), encoding="utf-8") as handle:
            meta = json.load(handle)
    except FileNotFoundError:
        raise SysopsError("NOT_FOUND", f"There is no change {args[0]}.") from None
    except (OSError, ValueError):
        raise SysopsError("FAILED", f"The record of change {args[0]} cannot be read.") from None
    if not isinstance(meta, dict) or meta.get("schema") != CHANGE_SCHEMA:
        raise SysopsError("FAILED", f"The record of change {args[0]} is not one of boswas-sysops'.")
    destination = meta.get("destination")
    _check_destination(_clean_path(destination, "destination"))
    _check_directories(ctx, destination)
    target = ctx.root(destination)
    current = _read_existing(target)
    current_sha = hashlib.sha256(current[0]).hexdigest() if current else None
    if current_sha != meta.get("installed_sha256"):
        raise SysopsError("NOT_ALLOWED", f"{destination} was changed after change {args[0]}; it is not put back "
                                         "over that.")
    previous = None
    if meta.get("existed"):
        previous = _read_existing(os.path.join(directory, "previous"))
        if previous is None or hashlib.sha256(previous[0]).hexdigest() != meta.get("replaced_sha256"):
            raise SysopsError("FAILED", f"The copy kept by change {args[0]} is missing or damaged.")
    change = _record_change(ctx, "restore-file", destination, current, previous[0] if previous else None)
    ctx.emit.progress("install", None, f"Putting back {destination}", cancellable=False)
    if previous is not None:
        mode = int(meta.get("mode", 0o644)) & 0o777               # never set-id bits
        _replace(target, previous[0], mode, int(meta.get("uid", 0)), int(meta.get("gid", 0)))
        message = f"{destination} is back as it was before change {args[0]}."
    else:
        if current is not None:
            os.unlink(target)
        message = f"{destination}, added by change {args[0]}, was removed."
    return f"{message} restore-file {change} undoes this.", {"destination": destination, "restored": args[0],
                                                              "undo": change}
