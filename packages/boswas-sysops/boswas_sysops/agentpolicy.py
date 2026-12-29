"""The device's policy for AI agents, /etc/boswas/agents.conf (ADR-0078, ADR-0088), read as root.

Read by agent-root (commands as root: AGENTS and ROOT_COMMANDS must both be "allow") and by boswas-sysops started as
agent-sysops (operations that an agent asks for: AGENTS must be "allow"). The person's own choice
(~/.config/boswas/agents.json) is theirs to change; this file is root's, so it is checked again here.

The file says what is allowed; what it does not say is not (ADR-0100). Without it, or where it cannot be relied
on, an agent gets nothing as root.
"""

from __future__ import annotations

import re

POLICY_FILE = "/etc/boswas/agents.conf"
# The organisation's limit, from the signed Control Plane policy (the device agent writes it; ADR-0089). It can
# only make the device's own file stricter, so a missing one changes nothing.
MANAGED_FILE = "/var/lib/boswas/agent/managed-agents.conf"
POLICY_MAX = 64 * 1024
# AGENTS: deny | read (look) | interact (also open applications and Settings, ADR-0101) | allow (up to admin).
# Only "allow" lets an agent ask for anything as root.
_VALUES = {"AGENTS": ("deny", "read", "interact", "allow"), "ROOT_COMMANDS": ("deny", "allow")}
# What a file leaves unsaid (ADR-0100): the device's own file allows reading only, so nothing as root; the
# organisation's sets no limit.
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


def _policy(path: str, managed: str = MANAGED_FILE) -> dict[str, str] | None:
    """AGENTS and ROOT_COMMANDS: the stricter of the device's file and the organisation's; None when one of them
    cannot be relied on."""
    own, organisation = _file(path, UNSAID_DEVICE), _file(managed, UNSAID_ORGANISATION)
    if own is None or organisation is None:
        return None
    return _stricter(own, organisation)


def parse(text: str) -> dict[str, str] | None:
    """The settings a policy file makes; None when it cannot be relied on. Every line is a comment, empty, or one
    setting; AGENTS and ROOT_COMMANDS take only their own values and are set once. Settings this version does not
    know are left alone, whatever their value. (The same rules, and the same `_setting`, as
    boswas_cli.agents.parse_policy: the person is told there what is wrong.)"""
    if _CONTROL & set(text):
        return None
    found: dict[str, str] = {}
    for line in text.split("\n"):
        try:
            setting = _setting(line)
        except ValueError:
            return None
        if setting is None or setting[0] not in _VALUES:
            continue
        key, value = setting[0], setting[1].lower()
        if value not in _VALUES[key] or key in found:
            return None
        found[key] = value
    return found


def _file(path: str, unsaid: dict[str, str]) -> dict[str, str] | None:
    """One file's values. `unsaid` is what a missing file or a missing setting means. None when the file is there
    but cannot be relied on: unreadable, too long, not UTF-8, a line that is not a setting, a value the key does
    not have, a key set twice."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(POLICY_MAX + 1)
    except FileNotFoundError:
        return dict(unsaid)
    except OSError:
        return None
    if len(data) > POLICY_MAX:
        return None
    try:
        found = parse(data.decode("utf-8"))
    except UnicodeDecodeError:
        return None
    return None if found is None else {**unsaid, **found}


def policy_allows(path: str = POLICY_FILE, managed: str = MANAGED_FILE) -> bool:
    """AGENTS and ROOT_COMMANDS are both "allow" in the device's file, and the organisation's does not say
    otherwise. Not without the device's file, and not where a file cannot be relied on."""
    values = _policy(path, managed)
    return values is not None and values["AGENTS"] == "allow" and values["ROOT_COMMANDS"] == "allow"


def agents_may_change(path: str = POLICY_FILE, managed: str = MANAGED_FILE) -> bool:
    """AGENTS is "allow": an agent may ask for boswas-sysops' operations that change the system (agent-sysops)."""
    values = _policy(path, managed)
    return values is not None and values["AGENTS"] == "allow"


def _stricter(a: dict[str, str], b: dict[str, str]) -> dict[str, str]:
    """Each value the stricter of the two; anything unknown counts as deny."""
    agents = {"deny": 0, "read": 1, "interact": 2, "allow": 3}
    roots = {"deny": 0, "allow": 1}
    return {"AGENTS": min(a["AGENTS"], b["AGENTS"], key=lambda v: agents.get(v, 0)),
            "ROOT_COMMANDS": min(a["ROOT_COMMANDS"], b["ROOT_COMMANDS"], key=lambda v: roots.get(v, 0))}
