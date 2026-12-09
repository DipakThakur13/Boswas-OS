"""The device's policy for AI agents, /etc/boswas/agents.conf (ADR-0078, ADR-0088), read as root.

Read by agent-root (commands as root: AGENTS and ROOT_COMMANDS must both be "allow") and by boswas-sysops started as
agent-sysops (operations that an agent asks for: AGENTS must be "allow"). The person's own choice
(~/.config/boswas/agents.json) is theirs to change; this file is root's, so it is checked again here.
"""

from __future__ import annotations

import re

POLICY_FILE = "/etc/boswas/agents.conf"
_LINE = re.compile(r'^\s*([A-Z_]+)\s*=\s*"?([A-Za-z]*)"?\s*(#.*)?$')


def _policy(path: str) -> dict[str, str] | None:
    """AGENTS and ROOT_COMMANDS of the device policy: "allow" when the file is missing (as shipped), None unreadable."""
    values = {"AGENTS": "allow", "ROOT_COMMANDS": "allow"}
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read(64 * 1024)
    except FileNotFoundError:
        return values
    except OSError:
        return None
    for line in text.splitlines():
        match = _LINE.match(line)
        if match and match.group(1) in values:
            values[match.group(1)] = match.group(2).lower()
    return values


def policy_allows(path: str = POLICY_FILE) -> bool:
    """AGENTS and ROOT_COMMANDS are both "allow"; a missing file allows (as shipped), an unreadable one does not."""
    values = _policy(path)
    return values is not None and values["AGENTS"] == "allow" and values["ROOT_COMMANDS"] == "allow"


def agents_may_change(path: str = POLICY_FILE) -> bool:
    """AGENTS is "allow": an agent may ask for boswas-sysops' operations that change the system (agent-sysops)."""
    values = _policy(path)
    return values is not None and values["AGENTS"] == "allow"
