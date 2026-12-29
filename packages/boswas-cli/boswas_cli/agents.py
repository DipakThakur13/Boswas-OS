"""AI agents' access to this device: the person's choice and the device policy (ADR-0078).

AI agents (Claude Code, Gemini CLI, Codex and others) reach Boswas OS through the Boswas Agent Connector,
`boswas mcp` (mcp.py). What they may do there is the lower of two settings:

* the person's own, ~/.config/boswas/agents.json (`$XDG_CONFIG_HOME` when set), written by
  `boswas agents off|read|admin`:
    off    nothing: every tool is refused (the default, until the person turns it on);
    read   read the device's state (status, hardware, applications, logs) and open applications and
           Settings pages: nothing that changes the system;
    admin  also ask to change the system: Boswas' own administrative operations (boswas-sysops) and
           commands as root (agent-root). Each asks for the administrator's password, shown with what
           will run; nothing changes without it.
* the device policy, /etc/boswas/agents.conf (a conffile; the organisation's, later from the Control Plane):
    AGENTS="allow"          allow | read | deny: the most a person may choose
    ROOT_COMMANDS="deny"    allow | deny: commands as root at all (agent-root checks it again as root)

The device's file says what is allowed, and what it does not say is not (ADR-0100): without the file, or
without a key, agents may read and nothing more. The organisation's file only limits, so without it there is
no limit. A file that is there but cannot be relied on (unreadable, not UTF-8, a line that is neither a comment
nor `KEY="value"`, a value the key does not have, a key set twice) allows nothing, and `boswas agents` says why.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass

LEVELS = ("off", "read", "admin")
POLICY_FILE = "/etc/boswas/agents.conf"
# The organisation's limit from the signed Control Plane policy, written by the device agent (ADR-0089). It can only
# make the device's own file stricter: a missing one changes nothing.
MANAGED_FILE = "/var/lib/boswas/agent/managed-agents.conf"
POLICY_MAX = 64 * 1024
_VALUES = {"AGENTS": ("deny", "read", "allow"), "ROOT_COMMANDS": ("deny", "allow")}
NOTHING = {"AGENTS": "deny", "ROOT_COMMANDS": "deny"}
# What a file leaves unsaid: the device's own file allows reading only, the organisation's sets no limit.
UNSAID_DEVICE = {"AGENTS": "read", "ROOT_COMMANDS": "deny"}
UNSAID_ORGANISATION = {"AGENTS": "allow", "ROOT_COMMANDS": "allow"}


_KEY = re.compile(r"[A-Z][A-Z0-9_]*\Z")
# Characters that end a line for some programs and not for others, and the other control characters: a file
# that holds one is not read (a form feed inside a comment made the rest of the comment a setting).
_CONTROL = frozenset(chr(n) for n in range(32)) - {"\t", "\n", "\r"} | {"\x7f", "\x85", "\u2028", "\u2029"}


def _setting(line: str) -> tuple[str, str] | None:
    """(key, value) of one line; None for an empty line or a comment; ValueError when it is neither. Read by
    hand, left to right, so that no line takes more than its length to read."""
    line = line.strip(" \t\r")
    if not line or line.startswith("#"):
        return None
    key, equals, rest = line.partition("=")
    key, rest = key.rstrip(" \t"), rest.lstrip(" \t")
    if not equals or not _KEY.match(key):
        raise ValueError
    if rest.startswith('"'):
        end = rest.find('"', 1)
        after = rest[end + 1:].lstrip(" \t")
        if end < 0 or "\\" in rest[1:end] or (after and not after.startswith("#")):
            raise ValueError
        return key, rest[1:end]
    for index, character in enumerate(rest):           # a comment starts at a # after a space, or at once
        if character == "#" and (index == 0 or rest[index - 1] in " \t"):
            rest = rest[:index]
            break
    value = rest.rstrip(" \t")
    if any(character in " \t\"'#" for character in value):
        raise ValueError
    return key, value


@dataclass(frozen=True)
class Access:
    level: str               # off, read or admin: what the agents may do now
    chosen: str              # what the person chose
    allowed: str             # the most the device policy allows
    root_commands: bool      # commands as root, within admin
    problem: str = ""        # why a policy file is not followed as written, when one is not

    def at_least(self, level: str) -> bool:
        return LEVELS.index(self.level) >= LEVELS.index(level)

    def to_dict(self) -> dict:
        found = {"level": self.level, "chosen": self.chosen, "allowed_by_policy": self.allowed,
                 "root_commands": self.root_commands}
        if self.problem:
            found["policy_problem"] = self.problem
        return found


def config_dir(environ) -> str:
    base = environ.get("XDG_CONFIG_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(environ.get("HOME") or os.path.expanduser("~"), ".config")
    return os.path.join(base, "boswas")


def user_file(environ) -> str:
    return os.path.join(config_dir(environ), "agents.json")


def read_policy(path: str | None = None, managed: str | None = None) -> dict:
    """AGENTS and ROOT_COMMANDS: the stricter of the device's policy file and the organisation's."""
    return policy_and_problem(path, managed)[0]


def policy_and_problem(path: str | None = None, managed: str | None = None) -> tuple[dict, str]:
    """The same, with why a file is not followed as written ("" when both are). Without a path: POLICY_FILE
    and MANAGED_FILE as they are when called."""
    own, own_problem = _read_file(path or POLICY_FILE, UNSAID_DEVICE)
    organisation, organisation_problem = _read_file(managed or MANAGED_FILE, UNSAID_ORGANISATION)
    return _stricter(own, organisation), own_problem or organisation_problem


def parse_policy(text: str) -> tuple[dict, str]:
    """The settings a policy file makes, and what is wrong with it ("" when nothing). Every line is a comment,
    empty, or one setting; AGENTS and ROOT_COMMANDS take only their own values and are set once. Settings this
    version does not know are left alone, whatever their value (a newer file stays readable)."""
    if _CONTROL & set(text):
        return {}, "it holds a control character"
    found: dict[str, str] = {}
    for number, line in enumerate(text.split("\n"), 1):
        try:
            setting = _setting(line)
        except ValueError:
            return {}, f'line {number} is not KEY="value"'
        if setting is None or setting[0] not in _VALUES:
            continue
        key, value = setting[0], setting[1].lower()
        if value not in _VALUES[key]:
            return {}, f"line {number}: {key} is one of {', '.join(_VALUES[key])}"
        if key in found:
            return {}, f"line {number} sets {key} a second time"
        found[key] = value
    return found, ""


def _read_file(path: str, unsaid: dict) -> tuple[dict, str]:
    """One policy file's AGENTS and ROOT_COMMANDS, and why it is not followed as written. `unsaid` is what a
    missing file or a missing setting means; a file that cannot be relied on allows nothing."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(POLICY_MAX + 1)
    except FileNotFoundError:
        missing = unsaid is UNSAID_DEVICE
        return dict(unsaid), (f"{path} is missing, so AI agents may read and nothing more" if missing else "")
    except OSError as exc:
        return dict(NOTHING), f"{path} cannot be read ({exc.strerror or exc})"
    if len(data) > POLICY_MAX:
        return dict(NOTHING), f"{path} is longer than {POLICY_MAX // 1024} KiB"
    try:
        found, problem = parse_policy(data.decode("utf-8"))
    except UnicodeDecodeError:
        return dict(NOTHING), f"{path} is not UTF-8 text"
    if problem:
        return dict(NOTHING), f"{path}: {problem}"
    return {**unsaid, **found}, ""


def _stricter(a: dict[str, str], b: dict[str, str]) -> dict[str, str]:
    """Each value the stricter of the two; anything unknown counts as deny."""
    agents = {"deny": 0, "read": 1, "allow": 2}
    roots = {"deny": 0, "allow": 1}
    return {"AGENTS": min(a["AGENTS"], b["AGENTS"], key=lambda v: agents.get(v, 0)),
            "ROOT_COMMANDS": min(a["ROOT_COMMANDS"], b["ROOT_COMMANDS"], key=lambda v: roots.get(v, 0))}


def read_choice(environ) -> str:
    """The person's level; off when not chosen or unreadable."""
    try:
        with open(user_file(environ), encoding="utf-8") as handle:
            level = json.loads(handle.read(4096)).get("access")
    except (OSError, ValueError, AttributeError):
        return "off"
    return level if level in LEVELS else "off"


def access(environ, policy_path: str | None = None, managed_path: str | None = None) -> Access:
    policy, problem = policy_and_problem(policy_path, managed_path)
    allowed = {"allow": "admin", "read": "read"}.get(policy["AGENTS"], "off")
    chosen = read_choice(environ)
    level = LEVELS[min(LEVELS.index(chosen), LEVELS.index(allowed))]
    return Access(level, chosen, allowed, level == "admin" and policy["ROOT_COMMANDS"] == "allow", problem)


def choose(environ, level: str) -> str:
    """Writes the person's choice (0600, replaced atomically); returns the file."""
    if level not in LEVELS:
        raise ValueError(f"not one of {', '.join(LEVELS)}")
    directory = config_dir(environ)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    path = user_file(environ)
    fd, temp = tempfile.mkstemp(dir=directory, prefix=".agents.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"access": level}, handle)
            handle.write("\n")
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
    return path


AGENT_SYSOPS = "/usr/libexec/boswas/agent-sysops"
PLAN_DIR = "/run/boswas/agent-plans"


def cancel_plan(helper: str = AGENT_SYSOPS, run=None, plan_dir: str = PLAN_DIR) -> bool:
    """Ends the plan an agent had approved (ADR-0097); no password is asked. Nothing is started where no plan was
    ever approved since start-up (the folder is made by the first one)."""
    if not os.access(helper, os.X_OK) or not os.path.isdir(plan_dir):
        return False
    import subprocess
    run = run or (lambda argv: subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                              stderr=subprocess.DEVNULL, timeout=20, check=False).returncode)
    try:
        return run(["/usr/bin/pkexec", helper, "plan-cancel"]) == 0
    except (OSError, subprocess.SubprocessError):
        return False

