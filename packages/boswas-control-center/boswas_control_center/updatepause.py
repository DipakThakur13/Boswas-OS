"""Boswas Update > Pause updates: what the pause file says, and what may be asked for (no Qt).

Automatic updates are paused by the system helper (boswas-sysops update-pause YYYY-MM-DD, an administrator
operation) and resume by themselves on that day (boswas-update-resume.timer). The pause is one file that
everyone may read, so the page needs no password to show it:

  /etc/apt/apt.conf.d/99boswas-update-pause        while paused: the day updates resume, the day the pause
                                                   began and the user who asked (settings of Boswas' own in an
                                                   APT drop-in that turns APT's periodic upgrade off)
  /var/lib/boswas/agent/managed-security.conf      MAX_UPDATE_PAUSE_DAYS, where an organisation's signed policy
                                                   shortens the longest pause or forbids pausing (0)
  /etc/passwd                                      the name of the user who paused

The helper decides; this module only reads, by the helper's rules, so that the page says what the helper will
do: a pause lasts 1 to MAX_DAYS days, fewer where the organisation says so; a policy file that cannot be
relied on allows none. A pause file that cannot be read as one still holds the updates back until the unit
removes it (at the next start of the device or within a day): it is shown as a pause without a day, never as
"not paused".
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import asdict, dataclass
from datetime import date, timedelta

PAUSE_FILE = "/etc/apt/apt.conf.d/99boswas-update-pause"
MANAGED_POLICY = "/var/lib/boswas/agent/managed-security.conf"
LIMIT_KEY = "MAX_UPDATE_PAUSE_DAYS"
MAX_DAYS = 35
WEEKS = (7, 14, 21, 28, 35)
MAX_FILE = 4096
_LINE = re.compile(r'([A-Za-z][A-Za-z:-]{0,63}) "([0-9-]{1,10})";')
_SETTINGS = {"Boswas::Update-Pause::Until": "until", "Boswas::Update-Pause::Since": "since",
             "Boswas::Update-Pause::By": "by", "APT::Periodic::Unattended-Upgrade": "switch"}
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_LIMIT = re.compile(r'^\s*' + LIMIT_KEY + r'=(?:"([^"\n]*)"|([^\s"#]*))\s*(?:#.*)?$', re.M)


def today() -> date:
    return date.today()


def parse_day(text: object) -> date | None:
    if not isinstance(text, str) or not _DATE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def day_text(day: date | str | None) -> str:
    """"Tuesday 12 January 2027"; "" for no day."""
    if isinstance(day, str):
        day = parse_day(day)
    return f"{day.strftime('%A')} {day.day} {day.strftime('%B %Y')}" if isinstance(day, date) else ""


@dataclass(frozen=True)
class State:
    paused: bool = False
    until: str = ""              # YYYY-MM-DD: the day automatic updates resume; "" when the file does not say
    since: str = ""
    by: str = ""                 # the name of the user who paused ("user 1000" without one)
    over: bool = False           # the day has come: the unit removes the pause at its next run
    max_days: int = MAX_DAYS     # the longest pause that may be asked for now (0: none)
    limit: str = ""              # the organisation's limit in words; "" without one

    def to_dict(self) -> dict:
        return asdict(self)


def parse(text: object) -> tuple[date, date, int] | None:
    """(since, until, uid) of a pause file the helper wrote; None for anything else."""
    if not isinstance(text, str) or len(text) > MAX_FILE or not text.endswith("\n"):
        return None
    found: dict[str, str] = {}
    for line in text.split("\n"):
        if not line or line.startswith("//"):
            continue
        match = _LINE.fullmatch(line)
        if match is None or match.group(1) not in _SETTINGS or _SETTINGS[match.group(1)] in found:
            return None
        found[_SETTINGS[match.group(1)]] = match.group(2)
    since, until = parse_day(found.get("since")), parse_day(found.get("until"))
    if len(found) != 4 or found["switch"] != "0" or not found["by"].isdigit() or since is None or until is None:
        return None
    return since, until, int(found["by"])


def _plain_file(path: str) -> bool:
    """A regular file (not a link) that only its owner may write, as the helper asks of what it relies on."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and not info.st_mode & 0o022


def limit(root) -> tuple[int, str]:
    """(the most days a pause may last, the organisation's limit in words or "")."""
    path = root(MANAGED_POLICY)
    if not os.path.lexists(path):
        return MAX_DAYS, ""
    text = root.read(MANAGED_POLICY, 65536) if _plain_file(path) else None
    if text is None:
        return 0, "Your organisation's policy on this device cannot be read, so updates cannot be paused."
    values = [quoted if quoted is not None else bare for quoted, bare in
              ((m.group(1), m.group(2)) for m in _LIMIT.finditer(text))]
    if not values:
        return MAX_DAYS, ""
    value = values[-1] or ""
    if not re.fullmatch(r"[0-9]{1,2}", value) or int(value) > MAX_DAYS:
        return 0, "Your organisation's policy has no valid limit for pausing updates, so they cannot be paused."
    days = int(value)
    if days == 0:
        return 0, "Your organisation does not allow pausing updates on this device."
    return days, f"Your organisation allows pausing updates for at most {days} day{'s' if days != 1 else ''}."


def user_name(root, uid: int) -> str:
    for line in (root.read("/etc/passwd", 1024 * 1024) or "").splitlines():
        fields = line.split(":")
        if len(fields) >= 3 and fields[2] == str(uid) and re.fullmatch(r"[A-Za-z0-9_.@-]{1,64}", fields[0]):
            return fields[0]
    return f"user {uid}"


def read(root, now: date | None = None) -> State:
    """The pause as the page shows it (``root``: a probes.Root)."""
    now = now or today()
    days, words = limit(root)
    path = root(PAUSE_FILE)
    if not os.path.lexists(path):
        return State(max_days=days, limit=words)
    found = parse(root.read(PAUSE_FILE, MAX_FILE + 1)) if _plain_file(path) else None
    if found is None:
        return State(paused=True, over=True, max_days=days, limit=words)
    since, until, uid = found
    ends = min(until, since + timedelta(days=min(days, MAX_DAYS)))
    nonsense = until <= since or (until - since).days > MAX_DAYS or since > now + timedelta(days=1)
    return State(paused=True, until="" if nonsense else ends.isoformat(), since="" if nonsense else since.isoformat(),
                 by=user_name(root, uid), over=nonsense or days <= 0 or now >= ends, max_days=days, limit=words)


def choices(max_days: int, now: date | None = None) -> list[tuple[str, str]]:
    """(label, the day updates resume as YYYY-MM-DD) of what the page offers: whole weeks up to the limit, and
    the limit itself where it is no whole week."""
    now = now or today()
    lengths = [n for n in WEEKS if n <= max_days]
    if 0 < max_days < MAX_DAYS and max_days not in lengths:
        lengths.append(max_days)
    out = []
    for n in sorted(lengths):
        label = f"{n // 7} week{'s' if n != 7 else ''}" if n % 7 == 0 else f"{n} day{'s' if n != 1 else ''}"
        out.append((label, (now + timedelta(days=n)).isoformat()))
    return out


def valid_argument(value: object) -> bool:
    """What the helper's update-pause takes: one day as YYYY-MM-DD (the helper checks how far away it is)."""
    return parse_day(value) is not None
