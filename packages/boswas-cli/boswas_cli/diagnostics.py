"""`boswas diagnostics`: a report for whoever helps with a problem, shown before it is saved (ADR-0102).

    boswas diagnostics                  print the report: this is the preview, and nothing is written
    boswas diagnostics --save [FILE]    write exactly that text to a new file of yours (mode 0600);
                                        without FILE: ~/boswas-diagnostics-DATE-TIME.txt
    boswas diagnostics --json           the report with its parts, their sizes and what was taken out

Nothing is sent anywhere: the person reads the report and decides whom to give it to. What it holds: the version
and kind of the system, the results of the security checks (`boswas status`), the versions of the Boswas
packages, the kind of hardware, and the warnings and errors of this start from the system log.

Taken out before anything is shown, and counted: what looks like a credential or an e-mail address (the Agent
Connector's patterns), the person's name (USER), their home folder (~), the device's name (HOST) and hardware
addresses (MAC). Serial numbers and the device's ID are never collected. Network addresses stay: a network
problem cannot be read without them; the report says so at its top.
"""

from __future__ import annotations

import os
import pwd
import re
import time

from . import checks, identity, mcp, system

DPKG_QUERY = "/usr/bin/dpkg-query"
DEFAULT_LINES, MAX_LINES = 200, 500
PART_MAX = 200_000                  # characters of a part; the log is cut from its beginning
_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_GENERIC_HOSTS = {"localhost", "debian", "boswas", "live"}

HEADER = """Boswas OS diagnostics, made {when} with `boswas diagnostics`.
Read this before you give it to anyone. Left out: passwords, keys and tokens (as far as they can be recognised),
e-mail addresses, your user name (USER), your home folder (~), this device's name (HOST), hardware addresses
(MAC) and serial numbers. Network addresses and the names of programs and files in the log are still here."""


class DiagnosticsError(Exception):
    pass


def scrub(text: str, *, user: str = "", home: str = "", host: str = "") -> tuple[str, int]:
    """``text`` without credentials, e-mail addresses, the person's name and home, the device's name and
    hardware addresses, and how many things were taken out."""
    text, count = mcp.redact(text)
    if home and len(home) > 1:
        text, found = re.subn(re.escape(home.rstrip("/")) + r"(?=/|\b)", "~", text)
        count += found
    for word, put in ((user, "USER"), (host, "HOST")):
        # A name of two characters, or one that is a common word of every log, would take half the text along.
        if len(word) >= 3 and word.lower() not in _GENERIC_HOSTS and word.lower() != "root":
            text, found = re.subn(r"(?<![A-Za-z0-9_-])" + re.escape(word) + r"(?![A-Za-z0-9_-])", put, text)
            count += found
    text, found = _MAC.subn("MAC", text)
    return text, count + found


def _system() -> str:
    ident = identity.os_identity()
    hardware = identity.hardware_summary()
    rows = [("Version", f"{ident['name']} {ident['version']} ({ident['version_id']})"),
            ("Build", ident["build"]["id"] or "unknown"), ("Channel", ident["channel"]),
            ("Package base", f"{ident['base']['name']} {ident['base']['version']} ({ident['base']['codename']})"),
            ("Architecture", ident["architecture"]), ("Kernel", ident["kernel"]), ("Desktop", ident["desktop"]),
            ("Boot", ident["boot_mode"]),
            ("Session", "live (not installed)" if ident["live_session"] else "installed"),
            ("Maker", hardware["vendor"] or "unknown"), ("Model", hardware["product"] or "unknown"),
            ("Firmware", hardware["firmware_version"] or "unknown"), ("Processor", hardware["cpu"] or "unknown"),
            ("Memory", f"{hardware['memory_gib']} GiB" if hardware["memory_gib"] else "unknown")]
    width = max(len(name) for name, _value in rows) + 2
    return "\n".join(f"{(name + ':').ljust(width)}{value}" for name, value in rows)


def _checks() -> str:
    results = checks.run_checks()
    width = max((len(check.id) for check in results), default=0) + 2
    return "\n".join(f"{check.id.ljust(width)}{check.status.ljust(9)}{check.detail}" for check in results)


def _packages() -> str:
    code, out = system.run([DPKG_QUERY, "-W", "-f", "${Package} ${Version} ${db:Status-Abbrev}\\n", "boswas-*"])
    if code != 0 or not out:
        return "(the package list could not be read)"
    return "\n".join(sorted(line.rstrip() for line in out.splitlines() if line.strip()))


def _log(lines: int) -> str:
    code, out, err = mcp._run([mcp.JOURNALCTL, "--no-pager", "-o", "short-iso", "-b", "-p", "warning",
                               "-n", str(lines)], 30)
    if code != 0:
        return f"(the log could not be read: {(err.strip() or f'journalctl ended with code {code}')[:200]})"
    return out.strip() or "(no warnings or errors since this start)"


def collect(lines: int = DEFAULT_LINES, *, environ=None, now: float | None = None) -> dict:
    """The report: ``text`` (what is shown and saved), ``parts`` (name, lines, removed) and ``removed``."""
    if not isinstance(lines, int) or isinstance(lines, bool) or not 1 <= lines <= MAX_LINES:
        raise DiagnosticsError(f"--lines is a number from 1 to {MAX_LINES}")
    environ = os.environ if environ is None else environ
    try:
        account = pwd.getpwuid(os.getuid())
        user, home = account.pw_name, account.pw_dir
    except KeyError:
        user, home = "", ""
    home = environ.get("HOME") or home
    host = os.uname().nodename.split(".")[0]
    when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(time.time() if now is None else now))
    out, parts, total = [HEADER.format(when=when)], [], 0
    for name, make in (("System", _system), ("Security checks", _checks), ("Boswas packages", _packages),
                       (f"Warnings and errors since this start (at most {lines} lines)", lambda: _log(lines))):
        try:
            raw = make()
        except Exception as exc:                    # one part that fails does not cost the others
            raw = f"(this part could not be made: {type(exc).__name__})"
        text, removed = scrub(raw[-PART_MAX:], user=user, home=home, host=host)
        text = "".join(char for char in text if char == "\n" or char == "\t" or char.isprintable())
        parts.append({"name": name, "lines": text.count("\n") + 1, "removed": removed})
        total += removed
        out += ["", f"== {name} ==", text]
    out += ["", f"({total} thing{'s' if total != 1 else ''} taken out as described at the top.)"]
    return {"text": "\n".join(out) + "\n", "parts": parts, "removed": total}


def default_path(environ=None, now: float | None = None) -> str:
    environ = os.environ if environ is None else environ
    home = environ.get("HOME") or ""
    if not os.path.isabs(home):
        raise DiagnosticsError("HOME is not set: name the file to save to.")
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() if now is None else now))
    return os.path.join(home, f"boswas-diagnostics-{stamp}.txt")


def save(text: str, path: str) -> str:
    """Write the report to a new file readable only by its owner. An existing file or a link is never written
    to. Returns the path."""
    path = os.path.abspath(os.path.expanduser(path))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError:
        raise DiagnosticsError(f"{path} exists already: name another file.") from None
    except OSError as exc:
        raise DiagnosticsError(f"{path} cannot be written: {exc.strerror}.") from None
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path
