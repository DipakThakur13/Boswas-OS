"""Switch user: a second sign-in screen while the session in front stays signed in, and locked.

    switch-user                the active local session's owner only (polkit allow_active=yes, as for a
                               program that only shows something): starts a sign-in screen on another
                               virtual terminal, if and only if the session in front of seat0 is the
                               caller's own, local and graphical, and locked

greetd runs one sign-in screen and, once someone signs in, waits for that session to end; it cannot show
a second one while a session runs. A second greetd is started instead, as the unit
boswas-switch-greeter@N.service (N = 1 to 4), with /usr/share/boswas/greetd-switch.toml: the same login
screen (boswas-greeter --switch) on the next free virtual terminal, which it switches to. There a person
signs in to a new session on that terminal, or chooses a person who is signed in already: the login
screen asks logind to bring that session to the front (polkit org.freedesktop.login1.chvt, allowed for
the active session), which shows that session's own lock screen, and ends. The lock screen is the only
way back into a session.

What the helper checks (anything else: NOT_ALLOWED, nothing is started):
  * logind's session in front of seat0 (ActiveSession) belongs to the caller (PKEXEC_UID), is a local
    (not remote), active, graphical (wayland or x11) user session,
  * and it is locked: LockedHint, which the Boswas compositor sets once its lock is in force (applications
    are neither drawn nor given input from then on) and clears when it is unlocked.
At most four such sign-in screens exist at once (LOCKED when all are in use); a slot whose last
sign-in screen failed is reset before it is used again.

Every program is started through the runner with a fixed argument list; the session id logind reports
is validated before it is passed on.
"""

from __future__ import annotations

import re

from .context import Context
from .protocol import SysopsError
from .runner import argv

SLOTS = 4
UNIT = "boswas-switch-greeter@{}.service"
LOGINCTL_TIMEOUT = 15.0
SYSTEMCTL_TIMEOUT = 30.0
GRAPHICAL = ("wayland", "x11")
_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_PROPERTIES = ("Id", "User", "Seat", "Class", "Type", "Remote", "Active", "LockedHint", "State")


def _properties(text: str) -> dict[str, str]:
    """``Key=value`` lines (loginctl show-*) as a dict; other lines are ignored."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in _PROPERTIES and key not in out:
            out[key] = value.strip()
    return out


def front_session(ctx: Context) -> dict[str, str]:
    """logind's session in front of seat0, with the properties the check needs; NOT_ALLOWED without one."""
    seat = ctx.runner.run(argv("loginctl", "show-seat", "seat0", "--property=ActiveSession", "--value"),
                          LOGINCTL_TIMEOUT)
    session = seat.stdout.strip()
    if seat.code != 0 or not _SESSION_ID.fullmatch(session):
        raise SysopsError("NOT_ALLOWED", "No session is in front of this screen.")
    shown = ctx.runner.run(argv("loginctl", "show-session", session, *(f"--property={p}" for p in _PROPERTIES)),
                           LOGINCTL_TIMEOUT)
    if shown.code != 0:
        raise SysopsError("NOT_ALLOWED", "The session in front of this screen could not be read.")
    properties = _properties(shown.stdout)
    properties.setdefault("Id", session)
    return properties


def check_front(properties: dict[str, str], uid: int | None) -> None:
    """Refuses unless the session in front is the caller's own local graphical session and is locked."""
    if uid is None or properties.get("User") != str(uid):
        raise SysopsError("NOT_ALLOWED", "Only the person whose session is on the screen can switch user.")
    if properties.get("Remote") != "no" or properties.get("Seat") != "seat0" or properties.get("Active") != "yes":
        raise SysopsError("NOT_ALLOWED", "Switching user works only from the session on this device's screen.")
    if properties.get("Class") != "user" or properties.get("Type") not in GRAPHICAL:
        raise SysopsError("NOT_ALLOWED", "Switching user works only from a desktop session.")
    if properties.get("LockedHint") != "yes":
        raise SysopsError("NOT_ALLOWED", "Lock the session first: another person's sign-in screen appears only "
                                         "in front of a locked session.")


def free_slot(ctx: Context) -> tuple[int, bool]:
    """The first sign-in screen slot not in use, and whether it has to be reset first (it failed last time)."""
    for slot in range(1, SLOTS + 1):
        shown = ctx.runner.run(argv("systemctl", "show", UNIT.format(slot), "--property=ActiveState", "--value"),
                               SYSTEMCTL_TIMEOUT)
        state = shown.stdout.strip()
        if shown.code == 0 and state in ("inactive", "failed"):
            return slot, state == "failed"
    raise SysopsError("LOCKED", f"{SLOTS} sign-in screens are open already; return to one of them, or sign out "
                                "of a session first.")


def switch_user(ctx: Context, args: list[str]) -> tuple[str, dict]:
    if args:
        raise SysopsError("INVALID_ARGUMENT", "switch-user takes no arguments.")
    properties = front_session(ctx)
    check_front(properties, ctx.uid)
    slot, failed = free_slot(ctx)
    unit = UNIT.format(slot)
    if failed:
        ctx.runner.run(argv("systemctl", "reset-failed", unit), SYSTEMCTL_TIMEOUT)
    started = ctx.runner.run(argv("systemctl", "start", "--no-block", unit), SYSTEMCTL_TIMEOUT)
    if started.code != 0:
        raise SysopsError("FAILED", "The sign-in screen could not be started.",
                          {"detail": (started.stderr or started.stdout).strip()[:500]})
    return "A sign-in screen for another person was started.", {"slot": slot, "session": properties["Id"]}
