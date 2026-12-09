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
    ROOT_COMMANDS="allow"   allow | deny: commands as root at all (agent-root checks it again as root)

Any value the policy file does not know counts as the stricter one.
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
_LINE = re.compile(r'^\s*([A-Z_]+)\s*=\s*"?([A-Za-z]*)"?\s*(#.*)?$')


@dataclass(frozen=True)
class Access:
    level: str               # off, read or admin: what the agents may do now
    chosen: str              # what the person chose
    allowed: str             # the most the device policy allows
    root_commands: bool      # commands as root, within admin

    def at_least(self, level: str) -> bool:
        return LEVELS.index(self.level) >= LEVELS.index(level)

    def to_dict(self) -> dict:
        return {"level": self.level, "chosen": self.chosen, "allowed_by_policy": self.allowed,
                "root_commands": self.root_commands}


def config_dir(environ) -> str:
    base = environ.get("XDG_CONFIG_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(environ.get("HOME") or os.path.expanduser("~"), ".config")
    return os.path.join(base, "boswas")


def user_file(environ) -> str:
    return os.path.join(config_dir(environ), "agents.json")


def read_policy(path: str = POLICY_FILE, managed: str = MANAGED_FILE) -> dict:
    """AGENTS and ROOT_COMMANDS: the stricter of the device's policy file and the organisation's."""
    return _stricter(_read_file(path), _read_file(managed))


def _read_file(path: str) -> dict:
    """One policy file; a missing file allows everything (as shipped), an unreadable one nothing."""
    values = {"AGENTS": "allow", "ROOT_COMMANDS": "allow"}
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read(64 * 1024)
    except FileNotFoundError:
        return values
    except OSError:
        return {"AGENTS": "deny", "ROOT_COMMANDS": "deny"}       # unreadable: the strict side
    for line in text.splitlines():
        match = _LINE.match(line)
        if match and match.group(1) in values:
            values[match.group(1)] = match.group(2).lower()
    return values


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


def access(environ, policy_path: str = POLICY_FILE, managed_path: str = MANAGED_FILE) -> Access:
    policy = read_policy(policy_path, managed_path)
    allowed = {"allow": "admin", "read": "read"}.get(policy["AGENTS"], "off")
    chosen = read_choice(environ)
    level = LEVELS[min(LEVELS.index(chosen), LEVELS.index(allowed))]
    return Access(level, chosen, allowed, level == "admin" and policy["ROOT_COMMANDS"] == "allow")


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

