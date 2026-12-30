"""Pausing automatic updates, and ending the pause on time.

  update-pause YYYY-MM-DD   automatic updates install nothing until that day: tomorrow at the earliest and
                            MAX_DAYS days from today at the most, fewer where the organisation's signed policy
                            says so (0: never). While a pause holds, a new day replaces the old one, and the
                            pause still counts from the day it began
  update-resume             automatic updates install again
  /usr/libexec/boswas/update-resume
                            boswas-update-resume.service, at every start of the device and once a day
                            (boswas-update-resume.timer): removes a pause whose day has come, and one that
                            cannot be relied on. Nobody has to open Settings for updates to come back

The pause is one file, PAUSE_FILE: an APT configuration drop-in, read after Debian's and Boswas' own
(/etc/apt/apt.conf.d/21boswas-periodic), that turns APT's periodic unattended-upgrade run off and says in
keys of Boswas' own since when, until when and for whom:

    Boswas::Update-Pause::Until "2027-01-12";
    Boswas::Update-Pause::Since "2026-12-29";
    Boswas::Update-Pause::By "1000";
    APT::Periodic::Unattended-Upgrade "0";

What holds the updates back and what says until when are the same file, so the two cannot disagree. It is
readable by everyone (0644): Settings and `boswas status` show the pause without a password. The package
lists are still refreshed every day, so Settings shows what is waiting, and updates can be installed by hand
(apt-upgrade) at any time.

The safe side is updates on. A pause is over, and its file is removed, when its day has come; when the file
is not what this module writes (a link, a file of another owner or one others may write, a line that is not
one of the four settings, a setting twice or missing, a date that is none); when it is longer than MAX_DAYS
or than the organisation allows, or began in the future (the clock was changed). Days are days of the
device's own time zone: both the operation and the unit run as root with the system's.

The organisation's limit is MAX_UPDATE_PAUSE_DAYS in /var/lib/boswas/agent/managed-security.conf, which the
device agent writes from the signed policy (security.max_update_pause_days). Without that file, or without the
setting in it, there is no limit of the organisation's. A file that cannot be relied on, or a value that is
no number from 0 to MAX_DAYS, allows no pause.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from dataclasses import dataclass
from datetime import date, timedelta

from . import audit, conffile, validate
from .context import Context
from .protocol import EXIT_CODES, Emitter, SysopsError
from .rootfs import Root
from .runner import SAFE_ENV

PAUSE_FILE = "/etc/apt/apt.conf.d/99boswas-update-pause"
MANAGED_POLICY = "/var/lib/boswas/agent/managed-security.conf"
LIMIT_KEY = "MAX_UPDATE_PAUSE_DAYS"
MAX_DAYS = 35                    # five weeks, as Windows Update allows
MAX_FILE = 4096
CLOCK_SLACK = 1                  # days a pause may begin "after today" (a clock that is a little behind)

UNTIL, SINCE, BY = "Boswas::Update-Pause::Until", "Boswas::Update-Pause::Since", "Boswas::Update-Pause::By"
SWITCH = "APT::Periodic::Unattended-Upgrade"
HEADER = ("// Boswas OS: automatic updates are paused until the day below (Settings > Boswas Update).\n"
          "// Written by boswas-sysops (update-pause); removed by update-resume, and by\n"
          "// boswas-update-resume.timer when the day has come. A file that is not what\n"
          "// boswas-sysops writes counts as a pause that is over and is removed. boswas-sysops(8)\n")
_LINE = re.compile(r'([A-Za-z][A-Za-z:-]{0,63}) "([0-9-]{1,10})";')
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_UID = re.compile(r"[0-9]{1,10}")


@dataclass(frozen=True)
class Pause:
    since: date
    until: date
    uid: int


def render(pause: Pause) -> str:
    return (f'{HEADER}{UNTIL} "{pause.until.isoformat()}";\n{SINCE} "{pause.since.isoformat()}";\n'
            f'{BY} "{pause.uid}";\n{SWITCH} "0";\n')


def _day(text: str) -> date | None:
    if not _DATE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def parse(text: object) -> Pause | None:
    """The pause a file's text holds; None unless it is the four settings, each once, and comments."""
    if not isinstance(text, str) or len(text) > MAX_FILE or not text.endswith("\n"):
        return None
    found: dict[str, str] = {}
    for line in text.split("\n"):
        if not line or line.startswith("//"):
            continue
        match = _LINE.fullmatch(line)
        if match is None or match.group(1) in found:
            return None
        found[match.group(1)] = match.group(2)
    if set(found) != {UNTIL, SINCE, BY, SWITCH} or found[SWITCH] != "0" or not _UID.fullmatch(found[BY]):
        return None
    since, until = _day(found[SINCE]), _day(found[UNTIL])
    if since is None or until is None:
        return None
    return Pause(since, until, int(found[BY]))


def _roots_file(root, path: str) -> bool:
    """A regular file of root's (of the test's user, in the tests) that nobody else may write; never a link."""
    try:
        st = os.lstat(root(path))
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_uid in {0, os.geteuid()} and not st.st_mode & 0o022


def read(root) -> tuple[str, Pause | None]:
    """("none", None): no pause file; ("paused", Pause); ("unreliable", None): a file that is not ours."""
    if not root.exists(PAUSE_FILE):
        return "none", None
    if not _roots_file(root, PAUSE_FILE):
        return "unreliable", None
    data = root.read_bytes(PAUSE_FILE, MAX_FILE + 1)
    try:
        pause = parse(data.decode("utf-8")) if data is not None else None
    except UnicodeDecodeError:
        pause = None
    return ("paused", pause) if pause is not None else ("unreliable", None)


def limit(root) -> tuple[int, str]:
    """(the most days a pause may last, why it is not MAX_DAYS: "" or a sentence about the organisation)."""
    if not root.exists(MANAGED_POLICY):
        return MAX_DAYS, ""
    if not _roots_file(root, MANAGED_POLICY):
        return 0, "The organisation's policy on this device cannot be relied on, so updates cannot be paused."
    text = root.read(MANAGED_POLICY, 65536)
    if text is None:
        return 0, "The organisation's policy on this device cannot be read, so updates cannot be paused."
    values = conffile.parse(text)
    if LIMIT_KEY not in values:
        return MAX_DAYS, ""
    value = values[LIMIT_KEY]
    if not re.fullmatch(r"[0-9]{1,2}", value) or int(value) > MAX_DAYS:
        return 0, f"The organisation's policy has no valid {LIMIT_KEY}, so updates cannot be paused."
    days = int(value)
    if days == 0:
        return 0, "Your organisation does not allow pausing updates on this device."
    return days, f"Your organisation allows pausing updates for at most {days} day{'s' if days != 1 else ''}."


def ends(pause: Pause, days: int) -> date:
    """The day a pause is over: its own, or earlier where the limit became shorter after it began."""
    return min(pause.until, pause.since + timedelta(days=min(days, MAX_DAYS)))


def over(pause: Pause, today: date, days: int) -> str:
    """Why a pause is over, "" while it holds."""
    if pause.until <= pause.since or (pause.until - pause.since).days > MAX_DAYS:
        return f"it is not a pause of 1 to {MAX_DAYS} days"
    if pause.since > today + timedelta(days=CLOCK_SLACK):
        return "it begins in the future (the clock of this device was changed)"
    if days <= 0:
        return "the organisation's policy does not allow a pause"
    if today >= pause.until:
        return "its day has come"
    if today >= ends(pause, days):
        return f"the organisation's policy allows {days} day{'s' if days != 1 else ''}"
    return ""


def _today() -> date:
    return date.today()


def _remove(root) -> bool:
    """Remove the pause file (a link as itself); whether there was one."""
    try:
        return root.remove_file(PAUSE_FILE)
    except OSError as exc:
        raise SysopsError("FAILED", f"{PAUSE_FILE} could not be removed ({exc.strerror or type(exc).__name__}). "
                                    "Automatic updates stay paused until an administrator removes it.") from None


def _state(root, today: date) -> tuple[Pause | None, int, str]:
    """(the pause that holds now or None, the limit in days, the limit's sentence)."""
    days, why = limit(root)
    state, pause = read(root)
    if state != "paused" or over(pause, today, days):
        return None, days, why
    return pause, days, why


def _data(pause: Pause | None, days: int) -> dict:
    data: dict = {"paused": pause is not None, "max_days": days}
    if pause is not None:
        data.update(until=ends(pause, days).isoformat(), since=pause.since.isoformat(), by=pause.uid)
    return data


def _show(day: date) -> str:
    return f"{day.day} {day.strftime('%B %Y')}"


def pause(ctx: Context, args: list[str], today: date | None = None) -> tuple[str, dict]:
    """update-pause YYYY-MM-DD: automatic updates install nothing until that day."""
    if len(args) != 1 or not isinstance(args[0], str) or _day(args[0]) is None:
        raise SysopsError("INVALID_ARGUMENT", "Name the day automatic updates resume, as YYYY-MM-DD.")
    until = _day(args[0])
    today = today or _today()
    current, days, why = _state(ctx.root, today)
    if days <= 0:
        raise SysopsError("NOT_ALLOWED", why, {"max_days": 0})
    if until <= today:
        raise SysopsError("INVALID_ARGUMENT", f"{_show(until)} is not after today. Updates can be paused until "
                                              "tomorrow at the earliest.", {"max_days": days})
    since = current.since if current is not None and current.since <= today else today
    latest = since + timedelta(days=days)
    if until > latest:
        if days < MAX_DAYS:
            raise SysopsError("NOT_ALLOWED", f"{why} That is until {_show(latest)} at the latest.",
                              {"max_days": days, "latest": latest.isoformat()})
        raise SysopsError("INVALID_ARGUMENT", f"Updates can be paused for at most {MAX_DAYS} days, until "
                                              f"{_show(latest)} at the latest.",
                          {"max_days": days, "latest": latest.isoformat()})
    uid = ctx.uid if isinstance(ctx.uid, int) and not isinstance(ctx.uid, bool) and ctx.uid >= 0 else 0
    new = Pause(since, until, uid)
    if read(ctx.root)[0] == "unreliable":
        _remove(ctx.root)                 # a link, or something that is not a file: never written through
    ctx.root.write_file(PAUSE_FILE, render(new), 0o644)
    return (f"Automatic updates are paused until {_show(until)}. Security updates are not installed by "
            "themselves until then; you can still install updates in Settings.", _data(new, days))


def resume(ctx: Context, args: list[str]) -> tuple[str, dict]:
    """update-resume: automatic updates install again (whatever the pause file holds)."""
    validate.no_arguments(args)
    was = _remove(ctx.root)
    data = {"paused": False, "was_paused": bool(was), "max_days": limit(ctx.root)[0]}
    if not was:
        return "Automatic updates were not paused.", data
    return "Automatic updates are on again.", data


# --- the unit: a pause ends by itself -----------------------------------------------------------------------

def expire(root, today: date | None = None) -> tuple[str, dict]:
    """Remove a pause that is over or cannot be relied on. (message, {"removed", "reason", ...})."""
    today = today or _today()
    state, found = read(root)
    if state == "none":
        return "Automatic updates are not paused.", {"removed": False}
    if state == "unreliable":
        _remove(root)
        return ("The pause of automatic updates could not be relied on (its file is not what boswas-sysops "
                "writes) and was removed: automatic updates are on."), {"removed": True, "reason": "unreliable"}
    days = limit(root)[0]
    reason = over(found, today, days)
    if reason:
        _remove(root)
        return (f"The pause of automatic updates is over ({reason}): automatic updates are on again.",
                {"removed": True, "reason": reason, "until": found.until.isoformat()})
    return (f"Automatic updates stay paused until {_show(ends(found, days))}.",
            {"removed": False, "until": ends(found, days).isoformat()})


def main(argv: list[str] | None = None, *, root: Root | None = None, euid: int | None = None, stdout=None,
         today: date | None = None) -> int:
    """/usr/libexec/boswas/update-resume: boswas-update-resume.service. Root only, no arguments."""
    argv = list(sys.argv[1:] if argv is None else argv)
    euid = os.geteuid() if euid is None else euid
    emitter = Emitter(stdout or sys.stdout)
    if euid != 0 or argv:
        emitter.result(False, "INVALID_ARGUMENT", "update-resume runs only as root (systemd), without arguments.")
        return EXIT_CODES["INVALID_ARGUMENT"]
    if root is None:
        os.environ.clear()
        os.environ.update(SAFE_ENV)
        os.umask(0o022)
        root = Root("/")
    emitter.start("update-resume-due", False)
    code, removed, detail = "FAILED", False, ""
    try:
        message, data = expire(root, today)
        code, removed, detail = "OK", bool(data.get("removed")), str(data.get("reason", ""))
        emitter.result(True, "OK", message, data)
    except SysopsError as exc:
        code = exc.code
        emitter.result(False, exc.code, exc.message, exc.data)
    except Exception as exc:          # never a traceback on the journal's protocol lines
        emitter.result(False, "FAILED", f"Unexpected error in update-resume ({type(exc).__name__}).",
                       {"detail": str(exc)[:500]})
    finally:
        if removed or code != "OK":   # a line for a pause that ended, not for every day nothing was paused
            audit.record(root, None, "update-resume-due", [detail] if detail else [], code)
    return EXIT_CODES[code]
