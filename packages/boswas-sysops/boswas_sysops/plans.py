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
                     "steps": [{"operation": s["operation"], "arguments": s["arguments"], "used": s["used"]}
                               for s in plan["steps"]]}}


# --- the operations (as root, through agent-sysops) ----------------------------------------------------

def approve(ctx: Context, args: list[str], allowed: set[str], now: float | None = None):
    minutes, steps = parse(args, allowed)
    now = time.time() if now is None else now
    owner = _owner_for(ctx)
    if os.geteuid() == 0 and owner is None:
        raise SysopsError("FAILED", f"There is no {POLKIT_USER} user to keep the plan.")
    directory = _directory(ctx, owner)
    plan = {"schema": PLAN_SCHEMA, "uid": ctx.uid, "approved": now, "expires": now + minutes * 60,
            "steps": [{"operation": op, "arguments": arguments, "command_line": command_line(op, arguments),
                       "used": False} for op, arguments in steps]}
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

def use_step(directory: str, user: str, line: str, now: float | None = None, lookup=pwd.getpwnam) -> bool:
    """Whether `line` is an unused step of `user`'s plan, which has not expired; if so it is marked used."""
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
                step["used"] = True
                handle.seek(0)
                handle.truncate()
                json.dump(plan, handle)
                handle.flush()
                os.fsync(handle.fileno())
                return True
    return False
