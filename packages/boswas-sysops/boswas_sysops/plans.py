"""Plans an AI agent asks the person to approve once (ADR-0097).

    plan-approve [--minutes=N] STEP [; STEP]...      STEP: OPERATION [ARGUMENT]...
    plan-status
    plan-cancel

Only through agent-sysops. `plan-approve` always asks for the administrator's password, and the password dialog
shows the whole plan (it is the command line). It writes the plan to PLAN_DIR/<uid>.json: each step is the exact
command line pkexec will report for it (`/usr/libexec/boswas/agent-sysops OPERATION ARGUMENT...`), and the plan
expires after N minutes (default 30, at most 60). A new plan replaces the last one.

The polkit rule `50-boswas-agent-plan.rules` lets an agent action of agent-sysops through without a password when
`/usr/libexec/boswas/agent-plan-check USER COMMAND_LINE` says yes: the command line is a step of that person's
plan not used yet, and the plan has not expired. The check runs as the polkitd user and marks the step used, so
every step runs once. The agent itself cannot write PLAN_DIR (root's and polkitd's), so it cannot make or widen a
plan without the dialog. pkexec joins the arguments with spaces, so no argument of a step may contain a space.

`plan-status` and `plan-cancel` need no password (they show or end the caller's own plan); `boswas agents off`
cancels the plan.

What a step reads is pinned (ADR-0101). The dialog shows `install-file SOURCE DESTINATION` or
`apt-install-local FILE.deb`, not what the file holds, and the file is the person's: an agent could change it
between the approval and the step. So the plan keeps the SHA-256 of the file as it was when the plan was
approved, and the step installs only that: a changed file is refused.

The pin goes with the run, not with the plan. When the check lets a pinned step through, it writes a grant
(PLAN_DIR/<uid>.<pid>.grant: the command line, the pin, and which process polkit asked about, by its number and
the moment it started). pkexec becomes the operation without becoming another process, so the operation finds
the grant that names itself, however long it was held up on the way, and whether or not the plan is still there
(cancelling or replacing the plan between the check and the operation used to take the pin away). A grant that
names another process still pins the same command line for GRANT_SECONDS: better one run refused that the
password had allowed than one let through unpinned. A pinned step is not let through at all where the check is
not told the process, or cannot write the grant.

A plan is the person's, not one program's: whatever runs as the person in the active local session can use a
step (it is the same pkexec command line, whoever writes it), and that cannot be told apart here. What a plan
fixes is what may run, once, until when; not who asks.
"""

from __future__ import annotations

import fcntl
import json
import os
import pwd
import re
import time

from . import AGENT_HELPER_PATH
from .context import Context
from .protocol import SysopsError

PLAN_DIR = "/run/boswas/agent-plans"
PLAN_SCHEMA = "boswas-agent-plan/1"
SEPARATOR = ";"
DEFAULT_MINUTES, MAX_MINUTES = 30, 60
MAX_STEPS, MAX_ARGUMENTS, MAX_ARGUMENT = 20, 50, 512
POLKIT_USER = "polkitd"
ARGUMENT = re.compile(r"[^\s;\x00-\x1f\x7f]+")
MINUTES = re.compile(r"--minutes=(\d{1,3})")
# What a plan may not hold: the plan operations themselves.
PLAN_OPERATIONS = frozenset({"plan-approve", "plan-status", "plan-cancel"})
GRANT_SCHEMA = "boswas-agent-grant/1"
# How long a grant that names another process still pins its command line (see above).
GRANT_SECONDS = 120


def command_line(operation: str, arguments: list[str]) -> str:
    """The command line pkexec reports for agent-sysops OPERATION ARGUMENTS (its argv joined by spaces)."""
    return " ".join([AGENT_HELPER_PATH, operation, *arguments])


def parse(args: list[str], allowed: set[str]) -> tuple[int, list[tuple[str, list[str]]]]:
    """`[--minutes=N] STEP [; STEP]...` as (minutes, [(operation, arguments)])."""
    minutes = DEFAULT_MINUTES
    if args and args[0].startswith("--minutes"):
        match = MINUTES.fullmatch(args[0])
        if not match or not 1 <= int(match.group(1)) <= MAX_MINUTES:
            raise SysopsError("INVALID_ARGUMENT", f"--minutes is from 1 to {MAX_MINUTES}.")
        minutes, args = int(match.group(1)), args[1:]
    steps, current = [], []
    for word in [*args, SEPARATOR]:
        if word != SEPARATOR:
            current.append(word)
            continue
        if not current:
            raise SysopsError("INVALID_ARGUMENT", "A plan is steps separated by ';', none of them empty.")
        operation, arguments = current[0], current[1:]
        if operation in PLAN_OPERATIONS or operation not in allowed:
            raise SysopsError("INVALID_ARGUMENT", f"{operation[:60]!r} cannot be a step of a plan.")
        if len(arguments) > MAX_ARGUMENTS or any(len(a) > MAX_ARGUMENT or not ARGUMENT.fullmatch(a)
                                                 for a in arguments):
            raise SysopsError("INVALID_ARGUMENT", f"An argument of {operation} is empty, too long, or holds a space, "
                                                  "';' or a control character.")
        steps.append((operation, arguments))
        current = []
    if not 1 <= len(steps) <= MAX_STEPS:
        raise SysopsError("INVALID_ARGUMENT", f"A plan has 1 to {MAX_STEPS} steps.")
    return minutes, steps


def _plan_file(directory: str, uid: int) -> str:
    return os.path.join(directory, f"{int(uid)}.json")


def _polkit_owner() -> tuple[int, int] | None:
    try:
        entry = pwd.getpwnam(POLKIT_USER)
    except KeyError:
        return None
    return entry.pw_uid, entry.pw_gid


def _write(directory: str, uid: int, plan: dict, owner) -> None:
    path = _plan_file(directory, uid)
    temporary = path + ".new"
    try:
        os.unlink(temporary)
    except FileNotFoundError:
        pass
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(plan, handle)
        if owner is not None:
            os.fchown(handle.fileno(), *owner)
    os.replace(temporary, path)


def _directory(ctx: Context, owner) -> str:
    directory = ctx.root(PLAN_DIR)
    os.makedirs(os.path.dirname(directory), mode=0o755, exist_ok=True)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    if os.path.islink(directory) or not os.path.isdir(directory):
        raise SysopsError("FAILED", f"{PLAN_DIR} is not a folder.")
    os.chmod(directory, 0o700)
    if owner is not None:
        os.chown(directory, *owner)
    return directory


def _owner_for(ctx: Context):
    """polkitd owns the plans (the check marks steps used); only root can give them to it."""
    return _polkit_owner() if os.geteuid() == 0 else None


def _read(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as handle:
            plan = json.load(handle)
    except (OSError, ValueError):
        return None
    return plan if isinstance(plan, dict) and plan.get("schema") == PLAN_SCHEMA else None


def describe(plan: dict | None, now: float) -> dict:
    if plan is None or plan.get("expires", 0) <= now:
        return {"plan": None}
    return {"plan": {"expires_in_minutes": max(0, round((plan["expires"] - now) / 60, 1)),
                     "steps": [{"operation": s["operation"], "arguments": s["arguments"], "used": s["used"],
                                **({"input_sha256": s["input_sha256"]} if s.get("input_sha256") else {})}
                               for s in plan["steps"]]}}


# --- the operations (as root, through agent-sysops) ----------------------------------------------------

def approve(ctx: Context, args: list[str], allowed: set[str], now: float | None = None, inputs=None):
    """`inputs`: for an operation that reads a file of the person's, what gives the SHA-256 of that file for
    its arguments (ctx, arguments); it is kept with the step, and the step runs only on that."""
    minutes, steps = parse(args, allowed)
    pins = []
    for number, (operation, arguments) in enumerate(steps, 1):
        try:
            pins.append(inputs[operation](ctx, arguments) if inputs and operation in inputs else None)
        except SysopsError as exc:
            raise SysopsError(exc.code, f"Step {number} ({operation}): {exc.message}") from None
    now = time.time() if now is None else now
    owner = _owner_for(ctx)
    if os.geteuid() == 0 and owner is None:
        raise SysopsError("FAILED", f"There is no {POLKIT_USER} user to keep the plan.")
    directory = _directory(ctx, owner)
    plan = {"schema": PLAN_SCHEMA, "uid": ctx.uid, "approved": now, "expires": now + minutes * 60,
            "steps": [{"operation": op, "arguments": arguments, "command_line": command_line(op, arguments),
                       "used": False, **({"input_sha256": pin} if pin else {})}
                      for (op, arguments), pin in zip(steps, pins)]}
    _write(directory, ctx.uid, plan, owner)
    listed = "; ".join(" ".join([op, *arguments]) for op, arguments in steps)
    return (f"Plan approved for {minutes} minutes: {listed}. Each step runs once without asking again; "
            "anything else still asks."), describe(plan, now)


def status(ctx: Context, args: list[str], now: float | None = None):
    if args:
        raise SysopsError("INVALID_ARGUMENT", "plan-status takes no arguments.")
    now = time.time() if now is None else now
    found = describe(_read(_plan_file(ctx.root(PLAN_DIR), ctx.uid)), now)
    if found["plan"] is None:
        return "No plan is approved.", found
    left = sum(1 for s in found["plan"]["steps"] if not s["used"])
    return f"{left} step(s) of the plan left, for {found['plan']['expires_in_minutes']} more minutes.", found


def cancel(ctx: Context, args: list[str]):
    if args:
        raise SysopsError("INVALID_ARGUMENT", "plan-cancel takes no arguments.")
    try:
        os.unlink(_plan_file(ctx.root(PLAN_DIR), ctx.uid))
    except FileNotFoundError:
        return "No plan was approved.", {"cancelled": False}
    return "The plan is cancelled: every step asks for the password again.", {"cancelled": True}


# --- the check (as polkitd, through agent-plan-check) --------------------------------------------------

def started(pid: int, proc: str = "/proc") -> str | None:
    """The moment process `pid` started, as the kernel counts it (it stays the same when the process becomes
    another program, and no later process with the same number has it); None when there is no such process."""
    try:
        with open(os.path.join(proc, str(int(pid)), "stat"), encoding="utf-8", errors="replace") as handle:
            return handle.read(4096).rsplit(")", 1)[1].split()[19]
    except (OSError, ValueError, IndexError):
        return None


def _grant_file(directory: str, uid: int, pid: int) -> str:
    return os.path.join(directory, f"{int(uid)}.{int(pid)}.grant")


def _write_grant(directory: str, uid: int, pid: int, start: str, step: dict, now: float) -> bool:
    path = _grant_file(directory, uid, pid)
    try:
        try:
            os.unlink(path)                                       # left by an earlier process of that number
        except FileNotFoundError:
            pass
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"schema": GRANT_SCHEMA, "uid": uid, "pid": pid, "start": start, "granted": now,
                       "command_line": step["command_line"], "input_sha256": step["input_sha256"]}, handle)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        return False
    return True


def use_step(directory: str, user: str, line: str, now: float | None = None, lookup=pwd.getpwnam,
             pid: int | None = None, started=started) -> bool:
    """Whether `line` is an unused step of `user`'s plan, which has not expired; if so it is marked used. `pid`:
    the process polkit asks about. A step with a pin passes only with a grant written for that process."""
    now = time.time() if now is None else now
    try:
        uid = lookup(user).pw_uid
    except (KeyError, TypeError):
        return False
    path = _plan_file(directory, uid)
    try:
        fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return False
    with os.fdopen(fd, "r+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        if not os.path.exists(path) or os.stat(path).st_ino != os.fstat(handle.fileno()).st_ino:
            return False                                          # replaced or cancelled meanwhile
        try:
            plan = json.load(handle)
        except ValueError:
            return False
        if not isinstance(plan, dict) or plan.get("schema") != PLAN_SCHEMA or plan.get("uid") != uid:
            return False
        if not isinstance(plan.get("expires"), (int, float)) or plan["expires"] <= now:
            return False
        for step in plan.get("steps", []):
            if isinstance(step, dict) and step.get("command_line") == line and step.get("used") is False:
                if step.get("input_sha256") is not None:
                    start = started(pid) if isinstance(pid, int) and not isinstance(pid, bool) and pid > 1 else None
                    if (not isinstance(step["input_sha256"], str) or start is None
                            or not _write_grant(directory, uid, pid, start, step, now)):
                        return False                              # the password dialog
                step["used"] = True
                handle.seek(0)
                handle.truncate()
                json.dump(plan, handle)
                handle.flush()
                os.fsync(handle.fileno())
                return True
    return False


# --- what a step reads (as root, in the operation the plan let through) ----------------------------------

def pinned(ctx: Context, operation: str, arguments: list[str], now: float | None = None, pid: int | None = None,
           started=started) -> str | None:
    """The SHA-256 the input of `operation arguments` had when the plan was approved, when the plan's check
    let this run through; None when the plan has no say (the run was allowed with the password). Asked before
    the input is read, and once: the grant is taken away with the asking."""
    now = time.time() if now is None else now
    pid = os.getpid() if pid is None else pid
    directory = ctx.root(PLAN_DIR)
    line = command_line(operation, arguments)
    try:
        names = [name for name in os.listdir(directory)
                 if name.startswith(f"{int(ctx.uid)}.") and name.endswith(".grant")]
    except OSError:
        return None
    found = None
    for name in sorted(names):
        path = os.path.join(directory, name)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            with os.fdopen(fd, encoding="utf-8") as handle:
                grant = json.loads(handle.read(64 * 1024))
        except (OSError, ValueError):
            continue
        if (not isinstance(grant, dict) or grant.get("schema") != GRANT_SCHEMA or grant.get("uid") != ctx.uid
                or not isinstance(grant.get("input_sha256"), str) or not isinstance(grant.get("granted"), (int, float))):
            continue
        mine = grant.get("pid") == pid and grant.get("start") == started(pid)
        fresh = 0 <= now - grant["granted"] <= GRANT_SECONDS
        gone = started(grant.get("pid")) != grant.get("start") if isinstance(grant.get("pid"), int) else True
        if grant.get("command_line") == line and (mine or fresh) and (found is None or mine):
            found = (path, grant["input_sha256"], mine)
        elif not fresh and gone:
            _unlink(path)                                         # of a run that ended long ago
    if found is None:
        return None
    _unlink(found[0])
    return found[1]


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
