"""The Boswas Agent Connector: Boswas OS for AI agents, as a Model Context Protocol server (ADR-0078).

`boswas mcp` speaks MCP over standard input and output (JSON-RPC 2.0, one message per line), the transport
every MCP client offers for a local program: Claude Code (`claude mcp add boswas -- boswas mcp`), Gemini CLI
and Codex (their settings' `mcpServers`/`mcp_servers` with command `boswas`, argument `mcp`) and others. It runs
as the person who started the agent, with their rights, and gives the agent typed tools:

  read (the person chose read or more, `boswas agents`): looking, nothing is started or changed
    system_info        the OS, its build, the device and its compliance (as `boswas info`)
    system_status      the posture checks (as `boswas status`)
    hardware_report    the hardware report (as `boswas hwreport`, without serial numbers)
    list_applications  the applications Start shows: id, name, description
    read_log           the last lines of the journal, of one unit or a priority if asked; only where the
                       person allowed the log to be given to agents (`boswas agents logs on`, ADR-0101)
  interact (interact or admin, ADR-0101): acting on the desktop as the person could
    open_application   start an application by its id
    open_settings      open a page of Boswas Control Center
  admin (the person chose admin and the device policy allows it):
    admin_operation    one of boswas-sysops' operations (software, updates, Android, domains, disk
                       protection...), through agent-sysops and pkexec: the administrator's password is
                       asked in a dialog that says an AI agent asks (ADR-0088)
    run_root_command   a command as root through agent-root and pkexec: the password is asked every time
                       and the prompt shows the whole command; refused where the policy says ROOT_COMMANDS=deny

Access is read again at every call (agents.py), and once a second while a call runs: turning it off stops
what runs (ADR-0101). The connector cannot stop root's process itself; it writes "cancel" on the standard input
of the helper it started, which agent-root obeys at once and boswas-sysops where its operation can be stopped
safely. An agent taking its request back (`notifications/cancelled`) does the same. Requests are answered one
at a time, in the order they came, on a thread of their own, so that a cancellation is read while a call runs.
Each record says who asked: the name the client gave for itself and the program that started the connector
(what the client says, not a proof: every program of the person can use the connector as the person). What the agent asked for and what came of it is kept for
the person in ~/.local/state/boswas/agent-calls.jsonl (tool, arguments, outcome; never the output). Nothing
here gives an agent a secret: boswas-sysops' `recovery-key-show` (the disk's recovery key) and `realm-join` (an
account's password) are refused, and so is `--key-on-stdin`. Nor does an agent hold security updates back:
`update-pause` is refused (`update-resume` is not).

What comes in is not trusted (ADR-0100). A message is one line of at most 1 MiB, a batch at most 50 messages;
what is not a JSON-RPC request gets an error and the connector goes on; a tool's arguments are checked against
its schema before anything runs; a fault inside one request is that request's error, never the end of the
connector. What goes out is bounded and filtered: a program's output is read as it comes and only its end is
kept, and what looks like a credential in a log or in a command's output (a password or token setting, a key, a
password hash, a recovery key, an address) is left out before the agent gets it, from the text itself (JSON is
read first) and in time that grows with the text's length. How a command as root ended is read from agent-root's
result before anything is filtered, and a result that cannot be read is a failure. Desktop programs are started
apart from the connector and not waited for. The record's fields are cut to size before they are written, so
every line stays one JSON object; the file is put aside as agent-calls.jsonl.1 at 4 MiB; a record that cannot
be written is said on standard error and in boswas://agents/access.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

from . import __version__, agents, checks, dev, hwreport, identity

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
PKEXEC = "/usr/bin/pkexec"
# boswas-sysops for an AI agent: polkit actions of their own, whose dialog says that an AI agent asks (ADR-0088).
SYSOPS = "/usr/libexec/boswas/agent-sysops"
AGENT_ROOT = "/usr/libexec/boswas/agent-root"
CONTROL_CENTER = "/usr/bin/boswas-control-center"
GIO = "/usr/bin/gio"
JOURNALCTL = "/usr/bin/journalctl"
# boswas-sysops operations an agent may not ask for: they hand over or take secrets.
SECRET_OPERATIONS = frozenset({"recovery-key-show", "realm-join"})
# ... and the one whose whole effect is that the device gets no security updates for weeks: the person pauses
# updates in Settings > Boswas Update, where the page says what it means. An agent may ask for update-resume.
# agent-sysops refuses the same (AGENT_REFUSED), and neither has a polkit action for agents.
WEAKENING_OPERATIONS = frozenset({"update-pause"})
SECRET_ARGUMENTS = frozenset({"--key-on-stdin"})
OUTPUT_MAX = 256 * 1024
# What is kept of a program's output while it runs. agent-root's result is one JSON object holding up to
# OUTPUT_MAX of each stream, and a control character in it takes six characters there: the whole of it must
# fit, or its beginning (where `exit` is) would be cut off.
CAPTURE_MAX = 4 * 1024 * 1024
# What one client may send at once (ADR-0100): a message is a line of at most this many characters, a batch at
# most this many messages.
MAX_MESSAGE = 1024 * 1024
MAX_BATCH = 50
# The person's record: what is kept of one text, of one list or object, how deep, and of one line; the size at
# which the file is put aside as agent-calls.jsonl.1.
RECORD_TEXT, RECORD_ITEMS, RECORD_DEPTH, RECORD_LINE = 300, 24, 4, 16 * 1024
RECORD_MAX = 4 * 1024 * 1024
# How long a started desktop program is watched for an early end (a wrong page, a missing program).
START_WAIT = 2.0
# While a program runs: how often it is looked at, how often the person's access is read again, how long a
# helper that was asked to stop is waited for, and the code of a program that was stopped.
LOOK, ACCESS_EVERY, STOP_WAIT, EXIT_STOPPED = 0.25, 1.0, 30.0, 130
# Requests read and not yet answered: with these waiting, the next line is read only when one is answered (so
# a request that is taken back is seen at once as long as fewer wait).
MAX_WAITING = 64
OPERATION_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
APP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
PAGE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
UNIT_RE = re.compile(r"^[A-Za-z0-9@._:-]{1,120}$")
PRIORITIES = ("emerg", "alert", "crit", "err", "warning", "notice", "info", "debug")
INSTRUCTIONS = (
    "Boswas OS, a Debian 13 based company desktop. These tools read its state and, where the person allowed "
    "admin access, change it: every change asks the person for the administrator's password, so say what you "
    "are about to do and why before calling admin_operation or run_root_command. Use admin_operation (Boswas' "
    "own checked operations); run_root_command exists only where this device's administrator allowed commands as "
    "root, and only for what no operation does. Never ask for passwords or recovery keys. Read the resource "
    "boswas://guide first: what this device offers agents (the sandbox, boswas dev test, journal-read, "
    "install-file and its undo).")

# What an agent should know before it works here (resource boswas://guide, ADR-0093). Plain text an agent reads.
GUIDE = """# Working on Boswas OS as an AI agent

Boswas OS is a Debian 13 desktop. You reach it through this connector (`boswas mcp`). The person chose what you
may do here: {level}. {root}

## Reading
- Resources: boswas://info, boswas://status (posture checks), boswas://dev/doctor (what is ready for
  development), boswas://agents/access, boswas://agents/calls (what you and other agents asked for lately).
- Every `boswas` command takes `--json`: `boswas info`, `boswas status`, `boswas dev doctor`, `boswas agents`.
- The person's own log: the read_log tool, where the person allowed it (they can look first:
  `boswas agents logs preview`). The whole system journal needs the password:
  admin_operation journal-read [--unit=NAME] [--since=-2h] [--priority=err] [--lines=N] [--boot].
- If the person turns your access off, or you take a request back (notifications/cancelled), what runs for
  it is stopped. A result that begins "Stopped:" says so; do not start it again without being asked.

## Developing
- `boswas dev test [--project DIR] [--sandbox] --json` finds how a project is tested and runs it.
- `boswas dev setup PRESET` installs a language's tools (c, python, web, rust, go, java, containers);
  `boswas dev setup` lists them. It asks the person for the password.
- `boswas sandbox run -- PROGRAM` runs a program with the system read-only, only the project writable, no root
  and no desktop session; the project is copied first and `boswas sandbox undo` puts it back.

## Using desktop programs (in a private desktop, never the person's)
- `boswas desktop start` starts an invisible desktop of your own; `boswas desktop run -- PROGRAM` starts a
  program in it. The person's screen is another desktop, which you cannot see or touch.
- `boswas desktop tree --json` lists the elements of its programs: role, name, text, states, actions and
  their middle (`x`, `y`) on the private screen. `boswas desktop press PATH` does an element's action;
  prefer it to clicking.
- `boswas desktop screenshot`, `click X Y`, `type TEXT` (US layout), `key ctrl+s`, `windows`, `stop`.

## Changing the system (admin access only; the person types the password every time or nearly)
- Say what you will do and why before you call admin_operation or run_root_command.
- Prefer admin_operation: apt-install / apt-remove PACKAGE..., apt-upgrade, apt-refresh, journal-read,
  install-file SOURCE DESTINATION [--mode=0644] (a file you wrote in the home folder, to /etc, /usr/local or
  /opt; its result's "undo" id is undone with restore-file ID), and the others listed in the tool.
- Several changes for one task: approve_plan with all the steps and a reason; the person types the password once,
  then call admin_operation for each step exactly as listed (each passes once, until the plan expires).
- run_root_command only where it is offered (the device's policy turns commands as root off unless its
  administrator allowed them) and only when no operation does it; the person sees the whole command. It runs
  programs of the system (/usr/bin, /usr/sbin and the like), never one in a home folder under its own name.
- Pausing automatic updates is the person's own decision (Settings > Boswas Update): update-pause is refused to
  you. update-resume, which ends a pause, is not.
- A result with isError says the change was refused or failed; read its text, do not assume it happened.
- Never ask for passwords or recovery keys; never try to get root another way (sudo with a typed password, a
  setuid program). Accounts, sudo, polkit, APT's sources and keys, SSH, the boot and /etc/boswas are not yours to
  change.
"""

# Resources (ADR-0093): read at read access, never while access is off.
RESOURCES = {
    "boswas://guide": ("Working on Boswas OS as an AI agent", "text/markdown"),
    "boswas://info": ("This device: OS, build, enrollment, compliance", "application/json"),
    "boswas://status": ("Posture checks: Secure Boot, encryption, firewall, updates...", "application/json"),
    "boswas://dev/doctor": ("What is ready for development, and the fix for what is not", "application/json"),
    "boswas://agents/access": ("What AI agents may do here", "application/json"),
    "boswas://agents/calls": ("What AI agents asked for lately, newest first", "application/json"),
}
CALLS_SHOWN = 50


class ToolError(Exception):
    """A refusal or failure reported to the agent as the tool's result (isError). `ran` says that something
    was started and failed, where a refusal started nothing: the person's record tells the two apart."""

    def __init__(self, message: str, ran: bool = False):
        super().__init__(message)
        self.ran = ran


class InvalidParams(Exception):
    """A request whose parameters are not what the method takes (JSON-RPC -32602)."""


class Stop:
    """Whether the call that runs is to stop, and why: its request was taken back, or the person no longer
    allows it. Asked by the program runner while it waits."""

    def __init__(self, allowed=None):
        self.cancelled = threading.Event()
        self.allowed = allowed                        # () -> bool, read again every ACCESS_EVERY
        self.why = ""
        # What came of it, said by the runner: "stopped" (it was ended), "ended" (asked, it ended by itself:
        # its own result says how), "runs" (asked, and it runs on: it could not be stopped at that point).
        self.how = ""
        self._looked = time.monotonic()

    def __call__(self) -> bool:
        if not self.why:
            if self.cancelled.is_set():
                self.why = "the request was cancelled"
            elif self.allowed is not None and time.monotonic() - self._looked >= ACCESS_EVERY:
                self._looked = time.monotonic()
                if not self.allowed():
                    self.why = "the person turned this access off"
        return bool(self.why)


def _schema(properties: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


TOOLS = {
    "system_info": ("read", "The OS (Boswas OS version, build, Debian base, kernel, desktop), the device "
                    "(id, enrollment) and its compliance summary.", _schema({})),
    "system_status": ("read", "Boswas OS's local posture checks (Secure Boot, disk encryption, firewall, "
                      "updates, AppArmor...), each PASS, WARN, FAIL or UNKNOWN with its detail.", _schema({})),
    "dev_doctor": ("read", "What is ready for development on this device (Git and its identity, compilers, "
                   "Node.js, Rust, Go, Java, Podman, the AI agents, the sandbox), each gap with the command that "
                   "fixes it. Also: `boswas dev test --json` runs a project's tests.", _schema({})),
    "hardware_report": ("read", "The hardware report of this computer: model, firmware, CPU, memory, graphics, "
                        "displays, storage, network adapters, sound, camera, battery, missing firmware, and "
                        "findings. No serial numbers.", _schema({})),
    "list_applications": ("read", "The applications installed for this person (as Start lists them): "
                          "id, name and description.", _schema({})),
    "read_log": ("read", "The last lines of the system journal (what this person may read), optionally of "
                 "one systemd unit or from a priority up. Only where the person allowed the log to be given to "
                 "AI agents (`boswas agents logs on`); credentials in it are left out.",
                 _schema({"lines": {"type": "integer", "minimum": 1, "maximum": 500},
                          "unit": {"type": "string", "maxLength": 120},
                          "priority": {"type": "string", "enum": list(PRIORITIES)}})),
    "open_application": ("interact", "Start an application by its id from list_applications.",
                         _schema({"id": {"type": "string", "maxLength": 200}}, ("id",))),
    "open_settings": ("interact", "Open a page of Boswas Control Center (Settings), for example network, bluetooth, "
                      "display, sound, power, storage, apps, updates, privacy, accounts.",
                      _schema({"page": {"type": "string", "maxLength": 40}}, ("page",))),
    "admin_operation": ("admin", "Run one of boswas-sysops' administrative operations, for example apt-refresh, "
                        "apt-upgrade, apt-install PACKAGE..., apt-remove PACKAGE..., apt-clean, update-resume (end a "
                        "pause of automatic updates; pausing is the person's, in Settings), journal-vacuum, "
                        "firmware-report, flatpak-remote-enable, android-runtime-install, realm-discover, "
                        "realm-status, tpm-status; journal-read [--unit=NAME] [--since=-2h|today|2026-12-09 10:00] "
                        "[--until=...] [--priority=err] [--lines=N] [--boot] for the whole system journal; "
                        "install-file SOURCE DESTINATION [--mode=0644] to copy a file you wrote in the person's home "
                        "to /etc, /usr/local or /opt (never accounts, sudo, polkit, APT, SSH, the boot or "
                        "/etc/boswas; the result's \"undo\" id undoes it: restore-file ID). The person is "
                        "asked for the administrator's password. Returns the operation's events and result.",
                        _schema({"operation": {"type": "string", "maxLength": 41},
                                 "arguments": {"type": "array", "items": {"type": "string", "maxLength": 512},
                                               "maxItems": 50}},
                                ("operation",))),
    "approve_plan": ("admin", "Ask the person to approve a plan of admin_operation steps with one password: the "
                     "dialog shows every step. Then call admin_operation for each step with exactly the operation and "
                     "arguments listed: each passes once without the password until the plan expires (minutes, "
                     "default 30, at most 60). Anything else still asks. No argument may contain a space or ';'. "
                     "admin_operation plan-status shows what is left; plan-cancel ends it.",
                     _schema({"steps": {"type": "array", "minItems": 1, "maxItems": 20,
                                        "items": {"type": "object", "properties": {
                                            "operation": {"type": "string", "maxLength": 41},
                                            "arguments": {"type": "array",
                                                          "items": {"type": "string", "maxLength": 512},
                                                          "maxItems": 50}},
                                            "required": ["operation"], "additionalProperties": False}},
                              "minutes": {"type": "integer", "minimum": 1, "maximum": 60},
                              "reason": {"type": "string", "maxLength": 500}}, ("steps", "reason"))),
    "run_root_command": ("admin", "Run a command as root (no shell: a program and its arguments). The person "
                         "sees the whole command and must enter the administrator's password every time. Use "
                         "only when no admin_operation does it; say why in 'reason'.",
                         _schema({"argv": {"type": "array", "items": {"type": "string", "maxLength": 4096},
                                           "minItems": 1, "maxItems": 64},
                                  "reason": {"type": "string", "maxLength": 500}}, ("argv", "reason"))),
}


def _clean_text(value: object, limit: int) -> str:
    if not isinstance(value, str) or "\0" in value or len(value) > limit:
        raise ToolError("an argument is not a short text")
    return value


_TYPES = {"object": dict, "array": list, "string": str, "integer": int}
_TYPE_WORDS = {"object": "an object", "array": "a list", "string": "a text", "integer": "a whole number"}


def schema_problem(value: object, schema: dict, where: str = "arguments") -> str | None:
    """Why `value` is not what `schema` describes, or None. Covers what the tools' schemas use: type, properties,
    required, additionalProperties: false, items, enum, minimum, maximum, minItems, maxItems, maxLength. A text
    never holds a NUL."""
    kind = schema.get("type")
    if kind in _TYPES and (not isinstance(value, _TYPES[kind]) or isinstance(value, bool)):
        return f"{where} is not {_TYPE_WORDS[kind]}"
    if "enum" in schema and not any(value == choice and type(value) is type(choice) for choice in schema["enum"]):
        return f"{where} is one of " + ", ".join(map(str, schema["enum"]))
    if isinstance(value, str):
        if "\0" in value or len(value) > schema.get("maxLength", MAX_MESSAGE):
            return f"{where} is too long or holds a NUL"
    elif isinstance(value, int):
        if not schema.get("minimum", value) <= value <= schema.get("maximum", value):
            return f"{where} is from {schema.get('minimum', '-')} to {schema.get('maximum', '-')}"
    elif isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            return f"{where} has {schema.get('minItems', 0)} to {schema.get('maxItems', 'any number of')} items"
        for index, item in enumerate(value):
            problem = schema_problem(item, schema.get("items") or {}, f"{where}[{index}]")
            if problem:
                return problem
    elif isinstance(value, dict):
        properties = schema.get("properties") or {}
        for name in schema.get("required") or ():
            if name not in value:
                return f"{where} lacks '{name}'"
        for name, item in value.items():
            if name in properties:
                problem = schema_problem(item, properties[name], f"{where}.{name}")
                if problem:
                    return problem
            elif schema.get("additionalProperties") is False:
                return f"{where} has no '{str(name)[:60]}'"
    return None


# What looks like a credential, and what stands in its place (ADR-0100). Not a guarantee: a secret in a shape
# nobody expected passes. It keeps the usual ones out of what an agent, and the service behind it, is given.
#
# Every pattern reads a text in time that grows with its length, whatever the text (a log line is written by
# any program): a match starts only where a word of its kind starts (the look-behind), and what follows is
# bounded or runs to the end of the word with nothing after it to go back for. The tests time them.
_UNITS = "service|socket|target|mount|device|scope|slice|timer|path|swap|automount"
_SECRET_WORD = (r"(?:passw(?:or)?d|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key"
                r"|credential)")
_SECRET_KEY = re.compile(_SECRET_WORD, re.I)
_REDACTIONS = tuple((re.compile(pattern, flags), put) for pattern, flags, put in (
    (r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]{0,40}PRIVATE KEY-----|\Z)", re.S,
     "[a private key was left out]"),
    (r"(?<![A-Za-z0-9_-])((?:proxy-)?authorization[ \t]{0,8}[:=][ \t]{0,8}(?:(?:bearer|basic|digest|token)[ \t]{1,8})?)"
     r"[^\s\"',;]+", re.I, r"\1[left out]"),
    (r"(?<![A-Za-z0-9_-])(bearer[ \t]{1,8})[A-Za-z0-9._~+/=-]{16,}", re.I, r"\1[left out]"),
    # NAME=value and NAME: value where the name says it is a secret; the value in quotes (also as they stand
    # inside a JSON text within a text) or up to the next space or separator. Not a path (/etc/passwd:...).
    (r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_.-]{0,64}" + _SECRET_WORD + r"s?[A-Za-z0-9_.-]{0,64}\\?[\"']?"
     r"[ \t]{0,4}[=:][ \t]{0,4})"
     r"(?:\\?\"[^\"\n]{0,4096}\"|'[^'\n]{0,4096}'|[^\s,;&\"']{1,4096})", re.I, r"\1[left out]"),
    (r"(?<![A-Za-z0-9+.-])([a-z][a-z0-9+.-]{0,20}://)[^\s/@:]{1,256}:[^\s/@]{1,256}@", re.I, r"\1[left out]@"),
    (r"(?<![A-Za-z0-9_-])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{20,}"
     r"|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}"
     r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,})", 0, "[a token was left out]"),
    (r"\$(?:y|gy|6|5|1|2[abxy]?|argon2(?:id|i|d)?)\$[./A-Za-z0-9$=,+-]{16,}", 0, "[a password hash was left out]"),
    (r"(?<![0-9-])(?:\d{6}-){7}\d{6}(?![0-9-])|(?<![a-z-])(?:[a-z]{8}-){7}[a-z]{8}(?![a-z-])", 0,
     "[a recovery key was left out]"),
    (r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@"
     rf"(?![A-Za-z0-9.-]{{0,255}}\.(?:{_UNITS})(?![A-Za-z0-9-]))"
     r"[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24}(?![A-Za-z0-9-])", 0,
     "[an address was left out]"),
))
_LEFT_OUT = "[Boswas left out {} that looked like a credential or an address.]"


def redact(text: str) -> tuple[str, int]:
    """`text` without what looks like a credential or an e-mail address, and how many were left out."""
    count = 0
    for pattern, put in _REDACTIONS:
        text, found = pattern.subn(put, text)
        count += found
    return text, count


def _redact_value(value: object, count: list[int]) -> object:
    """A value read from JSON with every text in it filtered, and a text under a name that says it is a secret
    ("password": "...") left out whole. `count[0]` grows by what was left out."""
    if isinstance(value, str):
        text, found = redact(value)
        count[0] += found
        return text
    if isinstance(value, list):
        return [_redact_value(item, count) for item in value]
    if isinstance(value, dict):
        kept = {}
        for key, item in value.items():
            if isinstance(item, str) and item and _SECRET_KEY.search(str(key)[:200]):
                kept[key] = "[left out]"
                count[0] += 1
            else:
                kept[key] = _redact_value(item, count)
        return kept
    return value


def _values(count: int) -> str:
    return f"{count} value{'s' if count != 1 else ''}"


def _filtered(text: str) -> str:
    """A program's output as an agent gets it: credentials left out, and a line that says so. A line that is
    JSON (boswas-sysops writes one object a line) is read first and its texts are filtered as they are, not
    as JSON writes them: inside JSON a quote is two characters and a line break is not one, and the patterns
    would not see what they look for."""
    count = [0]
    lines = []
    for line in text.split("\n"):
        if line.lstrip()[:1] in ("{", "["):
            try:
                lines.append(json.dumps(_redact_value(json.loads(line), count), ensure_ascii=False))
                continue
            except (ValueError, RecursionError):
                pass
        cleaned, found = redact(line)
        count[0] += found
        lines.append(cleaned)
    text = "\n".join(lines)
    if count[0]:
        text = text.rstrip("\n") + "\n" + _LEFT_OUT.format(_values(count[0]))
    return text


def _bounded(value: object, depth: int = 0) -> object:
    """`value` as the record keeps it: texts cut to RECORD_TEXT and without credentials, lists and objects cut
    to RECORD_ITEMS, nothing deeper than RECORD_DEPTH. What comes out always serialises to JSON."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        # Cut first (with room for a credential that starts before the cut to be seen whole), then filtered.
        text = redact(value[:RECORD_TEXT + 512])[0]
        return text if len(value) <= RECORD_TEXT else f"{text[:RECORD_TEXT]}... (+{len(value) - RECORD_TEXT})"
    if isinstance(value, int):
        return value if abs(value) < 2 ** 63 else "a very large number"
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (list, tuple, dict)):
        if depth >= RECORD_DEPTH:
            return "..."
        more = len(value) - RECORD_ITEMS
        if isinstance(value, dict):
            kept: object = {str(key)[:60]: _bounded(item, depth + 1) for key, item in list(value.items())[:RECORD_ITEMS]}
            if more > 0:
                kept["..."] = f"+{more}"             # type: ignore[index]
        else:
            kept = [_bounded(item, depth + 1) for item in value[:RECORD_ITEMS]]
            if more > 0:
                kept.append(f"... (+{more})")        # type: ignore[union-attr]
        return kept
    return type(value).__name__


class Connector:
    """One MCP session. `run(argv, timeout)` stands in for running a program in tests (returns code, out, err);
    `start(argv)` for starting a desktop program that stays (returns its early exit code or None, and stderr)."""

    def __init__(self, environ=None, run=None, policy_path: str | None = None, start=None, stderr=None,
                 local: str = ""):
        self.environ = dict(os.environ if environ is None else environ)
        self.run = run or _run
        # Who asks, for the record: the name the client gives at `initialize`, and the program that started
        # the connector. `local`: the name of an assistant on this device that uses the connector inside its
        # own program (Boswas AI): what it reads goes to no vendor, so the log needs no consent of its own.
        self.local = local
        self.client = local
        self.program = "" if local else _parent_program()
        self._stop: Stop | None = None
        self._lock = threading.Lock()
        self._running = None                          # the request that runs, as _key has it
        self._waiting: dict = {}                      # requests read and not begun (serve tells of them): how many
        self._taken_back: set = set()                 # of those, the ones taken back
        # In tests a stand-in for `run` stands in for `start` too, so that nothing real is started.
        self.start = start or (_start_through(run) if run else _start)
        self.policy_path = policy_path                # None: the device's file, where agents.py has it when asked
        self.protocol = PROTOCOL_VERSIONS[0]
        self.stderr = stderr
        # Why the last record could not be written ("" when it was).
        self.record_problem = ""

    # --- the protocol -----------------------------------------------------------------------------------
    def handle(self, message: object) -> dict | None:
        """The reply to one JSON-RPC message (None for a notification). Never raises: what is not a request is
        answered with an error, and so is a fault inside this request."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" \
                or not isinstance(message.get("method"), str):
            return _error(_ident(message.get("id")) if isinstance(message, dict) else None, -32600, "Invalid Request")
        ident = message.get("id")
        if ident is not None and _ident(ident) is None:
            return _error(None, -32600, "Invalid Request: id is a text or a number")
        if ident is None:
            return None                                   # notifications/initialized and the like
        key = self._key(ident)
        with self._lock:
            if key in self._waiting:
                self._waiting[key] -= 1
                if self._waiting[key] <= 0:
                    del self._waiting[key]
            if key in self._taken_back:                   # taken back before its turn: not done, not answered
                if key not in self._waiting:
                    self._taken_back.discard(key)
                return None
            # From here on a cancellation finds something to stop: there is no moment in between.
            self._running, self._stop = key, Stop()
            stop = self._stop
        try:
            reply = self._handle(message["method"][:200], ident, message.get("params"))
            return None if stop.cancelled.is_set() else reply   # a request that was taken back gets no answer
        except InvalidParams as exc:
            return _error(ident, -32602, f"Invalid params: {exc}")
        except Exception as exc:                          # noqa: BLE001  one request's fault stays its own
            self._say(f"a request ({message['method'][:60]}) failed inside the connector: {type(exc).__name__}")
            return _error(ident, -32603, "Internal error")
        finally:
            with self._lock:
                self._running, self._stop = None, None

    @staticmethod
    def _key(ident: object) -> tuple:
        """A request's id with its kind: 1, 1.0 and "1" are three requests."""
        return type(ident).__name__, ident

    def expect(self, message: object) -> None:
        """A request was read and waits its turn (said by the thread that reads): until it begins, taking it
        back means never beginning it."""
        if isinstance(message, dict) and _ident(message.get("id")) is not None:
            key = self._key(message["id"])
            with self._lock:
                self._waiting[key] = self._waiting.get(key, 0) + 1

    def cancel(self, ident: object) -> None:
        """The client takes request `ident` back (`notifications/cancelled`). From another thread than the one
        that answers: what runs for it is stopped, and one that waits is not begun. A request that is neither
        (it was answered already, or never came) is not remembered: the id may be used again."""
        if _ident(ident) is None:
            return
        key = self._key(ident)
        with self._lock:
            if self._running == key and self._stop is not None:
                self._stop.cancelled.set()
            elif key in self._waiting:
                self._taken_back.add(key)

    def _handle(self, method: str, ident, params: object) -> dict:
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise InvalidParams("params is an object")
        if method == "initialize":
            asked = params.get("protocolVersion")
            self.protocol = asked if isinstance(asked, str) and asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            self.client = self.local or _client_name(params.get("clientInfo"))
            return _result(ident, {"protocolVersion": self.protocol,
                                   "capabilities": {"tools": {"listChanged": False},
                                                    "resources": {"listChanged": False}},
                                   "serverInfo": {"name": "boswas", "title": "Boswas OS", "version": __version__},
                                   "instructions": INSTRUCTIONS})
        if method == "ping":
            return _result(ident, {})
        if method == "tools/list":
            return _result(ident, {"tools": self.tools()})
        if method == "tools/call":
            name, arguments = params.get("name"), params.get("arguments")
            if not isinstance(name, str):
                raise InvalidParams("name is the tool's name")
            if arguments is not None and not isinstance(arguments, dict):
                raise InvalidParams("arguments is an object")
            return _result(ident, self.call(name, arguments or {}))
        if method == "resources/list":
            return _result(ident, {"resources": self.resources()})
        if method == "resources/templates/list":
            return _result(ident, {"resourceTemplates": []})
        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str):
                raise InvalidParams("uri is a text")
            return self.read_resource(ident, uri)
        return _error(ident, -32601, f"Method not found: {method}")

    def _say(self, text: str) -> None:
        """One line for whoever reads the connector's standard error (the agent program's log)."""
        try:
            (self.stderr or sys.stderr).write(f"boswas mcp: {text}\n")
        except Exception:                                 # noqa: BLE001  no standard error: nobody to tell
            pass

    def resources(self) -> list[dict]:
        """The resources, at read access or more (none while access is off)."""
        if not agents.access(self.environ, self.policy_path).at_least("read"):
            return []
        return [{"uri": uri, "name": uri.split("://", 1)[1], "title": title, "mimeType": mime}
                for uri, (title, mime) in RESOURCES.items()]

    def read_resource(self, ident, uri: str) -> dict:
        started = time.monotonic()
        if not isinstance(uri, str) or uri not in RESOURCES:
            self._record("resources/read", {"uri": str(uri)[:200]}, "refused: no such resource", 0.0)
            return _error(ident, -32002, "Resource not found", {"uri": str(uri)[:200]})
        access = agents.access(self.environ, self.policy_path)
        if not access.at_least("read"):
            self._record("resources/read", {"uri": uri}, "refused: access is off", 0.0)
            return _error(ident, -32001, "AI agent access to this device is off. The person can turn it on with "
                                         "`boswas agents read` or `boswas agents admin`.")
        text = self._resource_text(uri, access)
        self._record("resources/read", {"uri": uri}, "ok", time.monotonic() - started)
        return _result(ident, {"contents": [{"uri": uri, "mimeType": RESOURCES[uri][1], "text": text}]})

    def _resource_text(self, uri: str, access) -> str:
        if uri == "boswas://guide":
            root = ("Commands as root are allowed, with the password every time." if access.root_commands
                    else "Commands as root are not allowed here.") if access.level == "admin" else ""
            words = {"read": "read (look; nothing is started or changed)",
                     "interact": "interact (look, start applications and open Settings; no changes to the system)",
                     "admin": "admin (changes too, each with the administrator's password)"}
            log = ("The person lets you read their log (read_log)." if access.logs else
                   "The person has not allowed their log to be given to you: read_log is refused until they run "
                   "`boswas agents logs on`.")
            return GUIDE.format(level=words.get(access.level, access.level), root=" ".join(filter(None, (root, log))))
        if uri == "boswas://info":
            return self.tool_system_info({})
        if uri == "boswas://status":
            return self.tool_system_status({})
        if uri == "boswas://dev/doctor":
            return self.tool_dev_doctor({})
        if uri == "boswas://agents/access":
            return _json({**access.to_dict(), "record": self.record_state()})
        return _json(_recent_calls(self.environ, CALLS_SHOWN))

    def record_state(self) -> dict:
        """The person's record of calls: its file, why the last call could not be written to it if it could
        not, and how many of its last lines are not records (cut short or changed by something else)."""
        state: dict = {"file": _calls_file(self.environ)}
        if self.record_problem:
            state["problem"] = self.record_problem
        unreadable = _read_calls(self.environ, CALLS_SHOWN)[1]
        if unreadable:
            state["unreadable_lines"] = unreadable
        return state

    def tools(self) -> list[dict]:
        """The tools the person's access allows now (none while it is off)."""
        access = agents.access(self.environ, self.policy_path)
        shown = []
        for name, (level, description, schema) in TOOLS.items():
            if not access.at_least(level) or (name == "run_root_command" and not access.root_commands):
                continue
            shown.append({"name": name, "description": description, "inputSchema": schema})
        return shown

    def call(self, name: object, arguments: dict, *, stop: Stop | None = None) -> dict:
        """One tool call: its result as MCP has it. isError says that it was refused or that what it started
        failed; the person's record says which ("refused: ...", "failed: ...", or "ok").

        ``stop`` is for a caller that calls directly and not through `handle` (Boswas AI): the Stop of this
        call, which the caller sets from another thread to end what the call started, as a request that is
        taken back ends it. A request that runs has its own, and that one holds."""
        started = time.monotonic()
        working = self._working(name)
        level = TOOLS[name][0] if isinstance(name, str) and name in TOOLS else "admin"
        with self._lock:
            direct = self._running is None or self._stop is None    # called directly, not through handle
            if direct:
                self._stop = stop if isinstance(stop, Stop) else Stop()
            stop = self._stop
        stop.allowed = lambda: agents.access(self.environ, self.policy_path).at_least(level)
        try:
            text = self._call(name, arguments)
            outcome = "ok"
            result = {"content": [{"type": "text", "text": text}], "isError": False}
            if stop.why and stop.how == "runs":
                outcome, result = self._runs_on(stop, text)
            elif stop.why:                                # asked to stop, and it ran to its end: that is what holds
                outcome = f"ok (asked to stop: {stop.why}; it ran to its end)"
                result["content"][0]["text"] = f"It was asked to stop ({stop.why}) but ran to its end.\n{text}"
        except ToolError as exc:
            # The record keeps what happened, never what a program printed: the first line only.
            outcome = f"{'failed' if exc.ran else 'refused'}: " + str(exc).split("\n", 1)[0]
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            if stop.why and stop.how == "runs":
                outcome, result = self._runs_on(stop, str(exc))
            elif stop.why and stop.how:                   # it was ended, or ended itself when asked
                outcome = f"stopped: {stop.why}"
                result["content"][0]["text"] = f"Stopped: {stop.why}.\n{exc}"
        except Exception as exc:                          # noqa: BLE001  a fault in a tool is that call's failure
            self._say(f"{str(name)[:60]} failed inside the connector: {type(exc).__name__}")
            outcome = f"failed: a fault in the connector ({type(exc).__name__})"
            result = {"content": [{"type": "text", "text": "The connector failed on this call; nothing more is "
                                                             "known about what it did."}], "isError": True}
        finally:
            if working:
                try:
                    os.unlink(working)
                except OSError:
                    pass
            if direct:                                    # a direct call's Stop ends with it, as a request's does
                with self._lock:
                    if self._stop is stop:
                        self._stop = None
        self._record(name, arguments, outcome, time.monotonic() - started)
        return result

    @staticmethod
    def _runs_on(stop: Stop, text: str) -> tuple[str, dict]:
        """What is said of a call that was asked to stop and runs on: not that it was stopped."""
        return (f"asked to stop ({stop.why}); it still runs",
                {"content": [{"type": "text", "text": f"Asked to stop ({stop.why}), but it runs on: it cannot be "
                                                       f"stopped at this point. What it does is not undone.\n{text}"}],
                 "isError": True})

    def _working(self, name: object) -> str | None:
        """While a call runs, `$XDG_RUNTIME_DIR/boswas/agent-working` names it, for the taskbar's agent mark
        (ADR-0096): the record in agent-calls.jsonl is written only when the call ends."""
        runtime = self.environ.get("XDG_RUNTIME_DIR") or ""
        if not os.path.isabs(runtime):
            return None
        path = os.path.join(runtime, "boswas", "agent-working")
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as handle:
                json.dump({"tool": str(name)[:60], "pid": os.getpid(), "client": self.who()}, handle)
            os.replace(path + ".tmp", path)
        except OSError:
            return None
        return path

    # --- the tools --------------------------------------------------------------------------------------
    def _call(self, name: object, arguments: dict) -> str:
        if not isinstance(name, str) or name not in TOOLS:
            raise ToolError(f"There is no tool {str(name)[:60]!r}.")
        level = TOOLS[name][0]
        access = agents.access(self.environ, self.policy_path)
        if access.level == "off":
            raise ToolError("AI agent access to this device is off. The person can turn it on with "
                            "`boswas agents read` or `boswas agents admin`.")
        if not access.at_least(level):
            policy = agents.LEVELS.index(access.allowed) < agents.LEVELS.index(level)
            raise ToolError(f"This needs {level} access, which the person has not allowed "
                            + ("(the device policy does not allow it)." if policy
                               else f"(`boswas agents {level}` allows it)."))
        problem = schema_problem(arguments, TOOLS[name][2])
        if problem:
            raise ToolError(f"Not called: {problem}.")
        return getattr(self, f"tool_{name}")(arguments)

    def tool_system_info(self, _args: dict) -> str:
        results = checks.run_checks()
        return _json({"os": identity.os_identity(), "device": identity.device_config(),
                      "compliance": checks.compliance(results)})

    def tool_system_status(self, _args: dict) -> str:
        results = checks.run_checks(checks.ALL_CHECKS)
        return _json({"compliance": checks.compliance(results), "checks": [c.to_dict() for c in results]})

    def tool_dev_doctor(self, _args: dict) -> str:
        return _json({"checks": dev.doctor(self.environ)})

    def tool_hardware_report(self, _args: dict) -> str:
        return _json(hwreport.collect(include_serials=False))

    def tool_list_applications(self, _args: dict) -> str:
        return _json(applications(self.environ))

    def tool_read_log(self, args: dict) -> str:
        # What programs wrote in the log goes to the agent's vendor: the person allows that apart from the
        # level (ADR-0101). An assistant on this device sends it nowhere.
        if not self.local and not agents.access(self.environ, self.policy_path).logs:
            raise ToolError("The person has not allowed the log to be given to AI agents. They can see what would "
                            "be given with `boswas agents logs preview`, and allow it with `boswas agents logs on`.")
        return self.log(args)

    def log(self, args: dict) -> str:
        """The log as an agent gets it (also what `boswas agents logs preview` shows the person)."""
        lines = args.get("lines", 100)
        if not isinstance(lines, int) or isinstance(lines, bool) or not 1 <= lines <= 500:
            raise ToolError("lines is a number from 1 to 500")
        argv = [JOURNALCTL, "--no-pager", "-o", "short-iso", "-n", str(lines)]
        if "unit" in args:
            unit = _clean_text(args["unit"], 120)
            if not UNIT_RE.match(unit):
                raise ToolError("not a unit name")
            argv += ["-u", unit]
        if "priority" in args:
            if args["priority"] not in PRIORITIES:
                raise ToolError("priority is one of " + ", ".join(PRIORITIES))
            argv += ["-p", args["priority"]]
        code, out, err = self._program(argv, 30)
        if code != 0:
            raise ToolError(_failed("journalctl", code, err), ran=True)
        return _filtered(out[-OUTPUT_MAX:])

    def tool_open_application(self, args: dict) -> str:
        app_id = _clean_text(args.get("id"), 200)
        found = next((a for a in applications(self.environ) if a["id"] == app_id), None)
        if not APP_ID_RE.match(app_id) or found is None:
            raise ToolError(f"No application {app_id!r}; list_applications names them.")
        # Started apart from the connector, like Settings below: the application inherits what `gio launch`
        # was given, so it must not be the connector's pipes (it would hold them open, and its next line of
        # output after the agent left would end it).
        code, err = self.start([GIO, "launch", found["path"]])
        if code not in (None, 0):
            raise ToolError(_failed("gio launch", code, err), ran=True)
        return f"{found['name']} was started."

    def tool_open_settings(self, args: dict) -> str:
        page = _clean_text(args.get("page"), 40)
        if not PAGE_RE.match(page):
            raise ToolError("not a Settings page name")
        # Settings stays open as long as the person wants: it is started, not waited for. A wrong page or a
        # missing program ends it at once, and that is reported.
        code, err = self.start([CONTROL_CENTER, "--page", page])
        if code not in (None, 0):
            raise ToolError(_failed("Boswas Control Center", code, err), ran=True)
        return f"Settings was opened at {page}."

    def tool_admin_operation(self, args: dict) -> str:
        operation, arguments = _operation(args)
        code, out, err = self._program([PKEXEC, SYSOPS, operation, *arguments], 3600)
        return _pkexec_outcome("The operation", code, out, err)

    def tool_approve_plan(self, args: dict) -> str:
        steps = args.get("steps")
        if not isinstance(steps, list) or not 1 <= len(steps) <= 20:
            raise ToolError("steps is a list of 1 to 20 steps, each {operation, arguments}")
        if not _clean_text(args.get("reason", ""), 500).strip():
            raise ToolError("say why in 'reason'")
        minutes = args.get("minutes", 30)
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 60:
            raise ToolError("minutes is from 1 to 60")
        # A plan does not outlive the choice it was approved under (ADR-0101): one that ends by itself ends it.
        until = agents.access(self.environ, self.policy_path).until
        if until:
            try:
                left = int((datetime.fromisoformat(until).timestamp() - time.time()) // 60)
            except (ValueError, OverflowError):
                left = 0
            if left < 1:
                raise ToolError("The person's choice ends in less than a minute: no plan can be approved now.")
            minutes = min(minutes, left)
        argv = [PKEXEC, SYSOPS, "plan-approve", f"--minutes={minutes}"]
        for index, step in enumerate(steps):
            if not isinstance(step, dict):
                raise ToolError("each step is {operation, arguments}")
            operation, arguments = _operation(step)
            if operation.startswith("plan-"):
                raise ToolError("a plan cannot hold plan operations")
            if any(not a or any(c.isspace() or c == ";" for c in a) for a in arguments):
                raise ToolError(f"step {index + 1}: no argument may be empty or contain a space or ';'")
            argv += ([";"] if index else []) + [operation, *arguments]
        code, out, err = self._program(argv, 600)
        return _pkexec_outcome("Approving the plan", code, out, err)

    def tool_run_root_command(self, args: dict) -> str:
        access = agents.access(self.environ, self.policy_path)
        if not access.root_commands:
            raise ToolError("Commands as root are not allowed on this device (its policy says ROOT_COMMANDS=deny).")
        argv = args.get("argv")
        if not isinstance(argv, list) or not 1 <= len(argv) <= 64:
            raise ToolError("argv is a list of 1 to 64 texts: the program and its arguments")
        argv = [_clean_text(a, 4096) for a in argv]
        reason = _clean_text(args.get("reason", ""), 500)
        if not reason.strip():
            raise ToolError("say why in 'reason'")
        code, out, err = self._program([PKEXEC, AGENT_ROOT, "--", *argv], 3600)
        return _root_outcome(code, out, err)

    def _program(self, argv: list[str], timeout: float) -> tuple[int, str, str]:
        """Runs a program for the call that runs now, to be stopped with it. (A stand-in given for tests is
        called as it is.)"""
        if self.run is not _run:
            return self.run(argv, timeout)
        return _run(argv, timeout, stop=self._stop)

    def who(self) -> str:
        """Who asks, as the record has it: what the client calls itself, and the program that started this."""
        return " via ".join(part for part in (self.client, self.program) if part)

    # --- the person's record ----------------------------------------------------------------------------
    def _record(self, name: object, arguments: object, outcome: str, seconds: float) -> None:
        """One line of the person's record. Every field is cut to size before it is written, so the line is
        always one JSON object; credentials in the arguments are left out; the file is put aside at RECORD_MAX.
        A record that cannot be written is said (standard error, boswas://agents/access), not passed over."""
        record = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tool": str(name)[:60],
                  "arguments": _bounded(arguments), "outcome": redact(str(outcome)[:812])[0][:300],
                  "seconds": round(seconds, 2)}
        if self.who():
            record["client"] = self.who()
        line = json.dumps(record, ensure_ascii=True, allow_nan=False)
        if len(line) > RECORD_LINE:
            record["arguments"] = {"left out": f"too long for the record ({len(line)} characters)"}
            line = json.dumps(record, ensure_ascii=True, allow_nan=False)
        path = _calls_file(self.environ)
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            _append(path, (line + "\n").encode("ascii"))
        except OSError as exc:
            problem = f"{path}: {exc.strerror or exc}"
            if problem != self.record_problem:
                self._say(f"what agents ask for is not being recorded ({problem}); Settings > AI agents will not "
                          "show these calls")
            self.record_problem = problem
        else:
            self.record_problem = ""


def _append(path: str, line: bytes) -> None:
    """Adds one line to the record, putting the file aside as `path`.1 first when it is over RECORD_MAX. Under
    a lock on the file, and only on the file that `path` still names: two connectors that find it full at the
    same moment put it aside once (the second would otherwise replace the history with the few lines written
    since)."""
    for _ in range(4):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            mine = os.fstat(fd)
            try:
                named = os.lstat(path)
            except FileNotFoundError:
                continue                              # put aside by another connector meanwhile
            if (named.st_dev, named.st_ino) != (mine.st_dev, mine.st_ino):
                continue
            if mine.st_size > RECORD_MAX:
                os.replace(path, path + ".1")
                continue
            os.write(fd, line)
            return
        finally:
            os.close(fd)
    raise OSError(0, "the record kept being put aside")


def _calls_file(environ) -> str:
    base = environ.get("XDG_STATE_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(environ.get("HOME") or os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "boswas", "agent-calls.jsonl")


def _recent_calls(environ, limit: int) -> list[dict]:
    """The last `limit` records of agent-calls.jsonl, newest first."""
    return _read_calls(environ, limit)[0]


def _read_calls(environ, limit: int) -> tuple[list[dict], int]:
    """The last `limit` records, newest first, and how many lines among them are not records."""
    try:
        with open(_calls_file(environ), "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 256 * 1024))
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return [], 0
    if size > 256 * 1024:
        lines = lines[1:]
    found, unreadable = [], 0
    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if isinstance(record, dict):
            found.append(record)
            if len(found) >= limit:
                break
        else:
            unreadable += 1
    return found, unreadable


def applications(environ) -> list[dict]:
    """The desktop entries Start would list: id, name, comment and file, the person's own first."""
    data_home = environ.get("XDG_DATA_HOME") or os.path.join(environ.get("HOME") or "~", ".local", "share")
    dirs = [data_home] + [d for d in (environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    seen, found = set(), []
    for base in dirs:
        folder = os.path.join(base, "applications")
        try:
            names = sorted(os.listdir(folder))[:2000]
        except OSError:
            continue
        for file_name in names:
            if not file_name.endswith(".desktop") or file_name in seen:
                continue
            seen.add(file_name)
            path = os.path.join(folder, file_name)
            entry = _entry(path)
            if entry and entry.get("Type") == "Application" and entry.get("NoDisplay") != "true" \
                    and entry.get("Hidden") != "true" and entry.get("Name"):
                found.append({"id": file_name[:-len(".desktop")], "name": entry["Name"][:200],
                              "description": entry.get("Comment", "")[:300], "path": path})
    return found


def _entry(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read(64 * 1024)
    except OSError:
        return None
    keys, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
        elif inside and "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            keys.setdefault(key.strip(), value.strip())
    return keys


def _operation(args: dict) -> tuple[str, list[str]]:
    """An operation of agent-sysops and its arguments, as admin_operation and approve_plan take them."""
    operation = _clean_text(args.get("operation"), 41)
    if not OPERATION_RE.match(operation):
        raise ToolError("not an operation name")
    if operation in SECRET_OPERATIONS:
        raise ToolError(f"{operation} hands over or takes a secret; the person does it in Settings.")
    if operation in WEAKENING_OPERATIONS:
        raise ToolError(f"{operation} holds security updates back; the person does it in Settings > Boswas Update. "
                        "You may ask for update-resume.")
    arguments = args.get("arguments", [])
    if not isinstance(arguments, list) or len(arguments) > 50:
        raise ToolError("arguments is a list of at most 50 texts")
    arguments = [_clean_text(a, 512) for a in arguments]
    if any("\n" in a for a in arguments) or SECRET_ARGUMENTS & set(arguments):
        raise ToolError("an argument is not allowed")
    return operation, arguments


def _pkexec_refusal(what: str, code: int) -> None:
    # pkexec: 126 the person refused or did not authenticate, 127 not authorised.
    if code == 126:
        raise ToolError(f"{what} did not run: the person did not give the administrator's password.")
    if code == 127:
        raise ToolError(f"{what} did not run: this account may not authorise it.")


def _pkexec_outcome(what: str, code: int, out: str, err: str) -> str:
    _pkexec_refusal(what, code)
    text = _filtered((out[-OUTPUT_MAX:] + ("\n" + err[-4096:] if err.strip() else "")).strip())
    if code == EXIT_STOPPED:                          # the connector's own word (no helper ends with it): not "ended"
        said = _filtered(out[-OUTPUT_MAX:].strip())
        raise ToolError(f"{what} was asked to stop: {err.strip()[:300]}." + (f"\n{said}" if said else ""), ran=True)
    if code == 124 and not out.strip():
        raise ToolError(f"{what} took too long. {err.strip()[:300]}".strip(), ran=True)
    if code != 0:
        raise ToolError(f"{what} ended with code {code}.\n{text}", ran=True)
    return text or f"{what} succeeded."


def _root_outcome(code: int, out: str, err: str) -> str:
    """agent-root's result as the tool's. agent-root ends with 0 once the command ran and says in its JSON how
    the command itself ended: that is read first, from what agent-root wrote and nothing else, and decides.
    Then the command's output is filtered, as the text it is. A result that cannot be read is a failure: the
    command may have run."""
    _pkexec_refusal("The command", code)
    if code == EXIT_STOPPED:
        raise ToolError(f"The command was asked to stop: {err.strip()[:300]}.", ran=True)
    if code == 124:
        raise ToolError(f"The command took too long. {err.strip()[:300]}".strip(), ran=True)
    if code != 0:                                     # agent-root's own refusal: nothing ran
        raise ToolError(f"The command did not run (agent-root ended with code {code}). "
                        + redact(err.strip()[-2000:])[0])
    try:
        result = json.loads(out)
    except (ValueError, RecursionError):
        result = None
    if not isinstance(result, dict) or type(result.get("exit")) is not int:
        raise ToolError("The command's result could not be read. It may have run: look before running it again.",
                        ran=True)
    count = [0]
    for stream in ("stdout", "stderr"):
        if isinstance(result.get(stream), str):
            result[stream] = _redact_value(result[stream], count)
    if count[0]:
        result["left_out"] = _values(count[0]) + " that looked like a credential or an address"
    text = json.dumps(result, ensure_ascii=False)
    if result.get("stopped"):
        why = {"asked": "it was asked to stop", "policy": "the device's policy no longer allows it"}
        raise ToolError(f"The command was stopped: {why.get(result['stopped'], 'it was stopped')}.\n{text}", ran=True)
    if result.get("timed_out"):
        raise ToolError(f"The command was stopped: it ran longer than allowed.\n{text}", ran=True)
    if result["exit"] != 0:
        raise ToolError(f"The command ran and ended with code {result['exit']}.\n{text}", ran=True)
    return text


def _failed(what: str, code: int, err: str) -> str:
    said = redact(err.strip()[:2000])[0]
    return f"{what} failed (code {code})" + (f": {said}" if said else ".")


def _json(value) -> str:
    return json.dumps(value, indent=1, ensure_ascii=False, default=str)


def _result(ident, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _error(ident, code: int, message: str, data: dict | None = None) -> dict:
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": ident, "error": error}


def _client_name(info: object) -> str:
    """What an MCP client calls itself at `initialize` (clientInfo: name, version), short and printable."""
    if not isinstance(info, dict):
        return ""
    parts = [str(info.get(key))[:40] for key in ("name", "version") if isinstance(info.get(key), str)]
    return "".join(c for c in " ".join(parts) if c.isprintable())[:80].strip()


def _parent_program(proc: str = "/proc") -> str:
    """The name of the program that started the connector, as the kernel has it; "" where it cannot be read."""
    try:
        with open(os.path.join(proc, str(os.getppid()), "comm"), encoding="utf-8", errors="replace") as handle:
            return "".join(c for c in handle.read(64).strip() if c.isprintable())[:32]
    except OSError:
        return ""


def _ident(value: object):
    """A request's id as it may be sent back: a text or a finite number; None for anything else."""
    if isinstance(value, str):
        return value[:200]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) and abs(value) < 2 ** 63 else None


class _Tail:
    """The end of a pipe, read as it comes: at most `limit` bytes are kept and at most twice that held, so a
    program that prints without end fills no memory. The reader owns the pipe: it closes it when the other end
    is closed, and nothing else does (a pipe closed under a waiting reader could be another file by then)."""

    def __init__(self, stream, limit: int):
        self.limit, self.data = limit, bytearray()
        self.thread = threading.Thread(target=self._read, args=(stream,), daemon=True)
        self.thread.start()

    def _read(self, stream) -> None:
        try:
            with stream:
                while True:
                    chunk = os.read(stream.fileno(), 65536)
                    if not chunk:
                        break
                    self.data += chunk
                    if len(self.data) > 2 * self.limit:
                        del self.data[:-self.limit]
        except (OSError, ValueError):
            pass

    def text(self, wait: float) -> str:
        self.thread.join(wait)
        return bytes(self.data[-self.limit:]).decode("utf-8", errors="replace")


def _run(argv: list[str], timeout: float, limit: int = CAPTURE_MAX, stop=None,
         stop_wait: float | None = None) -> tuple[int, str, str]:
    """A program without a shell; (code, stdout, stderr), each the last `limit` bytes. Code 124: it took too
    long; EXIT_STOPPED: `stop()` said so while it ran and it did not end by itself.

    What pkexec starts runs as root, and this person cannot stop root's process. It is given a pipe for its
    input, and "cancel" is written there: agent-root and boswas-sysops read it (the end of input is not a
    cancel, so the pipe stays open while the helper runs). Then it is waited for, `stop_wait` at most; if it
    ended by itself, its own result says how. Anything else has no input and is stopped directly."""
    helper = argv[:1] == [PKEXEC]
    stop_wait = STOP_WAIT if stop_wait is None else stop_wait
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE if helper else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
    except FileNotFoundError:
        return 127, "", f"{argv[0]} is not installed"
    except OSError as exc:
        return 126, "", f"{argv[0]} could not be started ({exc.strerror or exc})"
    out, err = _Tail(proc.stdout, limit), _Tail(proc.stderr, limit)
    started, code, note, asked, told = time.monotonic(), None, "", None, False

    def said(how: str) -> None:
        if stop is not None and not callable(getattr(stop, "how", None)):
            try:
                stop.how = how
            except AttributeError:
                pass

    def end() -> bool:
        """Ends the program; False where this person may not (it runs as root)."""
        try:
            proc.kill()
            proc.wait(timeout=10)
        except (PermissionError, subprocess.TimeoutExpired):
            return False
        except ProcessLookupError:
            pass
        return True

    while code is None:
        try:
            code = proc.wait(timeout=LOOK)
            if asked is not None:
                said("ended")                         # by itself, after it was asked: its own result says how
            break
        except subprocess.TimeoutExpired:
            pass
        now = time.monotonic()
        late = now - started >= timeout
        if asked is None and (late or (stop is not None and stop())):
            asked = now
            # While the password is asked for, pkexec is still this person's process: ended now, nothing runs.
            # Once it has become root's helper it cannot be ended from here, and is told instead.
            if end():
                code, note = (124, "it took too long and was stopped") if late else (EXIT_STOPPED, "it was stopped")
                said("stopped")
                break
            if helper and not late:
                try:
                    os.write(proc.stdin.fileno(), b"cancel\n")
                    told = True
                except OSError:
                    pass
                continue
        if asked is not None and (late or not told or now - asked >= stop_wait):
            code = 124 if late else EXIT_STOPPED
            note = ("it took too long; it runs as root and could not be stopped from here" if late else
                    "it was asked to stop and still runs: it cannot be stopped at this point")
            said("runs")
    if proc.stdin is not None:
        try:
            proc.stdin.close()
        except OSError:
            pass
    return code, out.text(2.0), (note or err.text(2.0))


def _start(argv: list[str], wait: float = START_WAIT) -> tuple[int | None, str]:
    """Starts a desktop program that stays open, apart from the connector: a session of its own, and nothing
    of the connector's for input or output. (Not a pipe for what it says: it would hold the pipe as long as it
    runs, and once the connector is gone its next line would end it.) Returns its exit code if it ended within
    `wait`, else None; the text is why it could not be started at all."""
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except FileNotFoundError:
        return 127, f"{argv[0]} is not installed"
    except OSError as exc:
        return 126, f"{argv[0]} could not be started ({exc.strerror or exc})"
    try:
        return proc.wait(timeout=wait), ""
    except subprocess.TimeoutExpired:
        # It is running: the person closes it. Its end is collected when it comes.
        threading.Thread(target=proc.wait, daemon=True).start()
        return None, ""


def _start_through(run):
    def start(argv: list[str]) -> tuple[int | None, str]:
        code, _out, err = run(argv, 30)
        return code, err
    return start


def _read_message(stdin) -> tuple[str | None, bool]:
    """One line of input and whether it was too long (the rest of it is read and dropped); (None, False) at the
    end of input."""
    line = stdin.readline(MAX_MESSAGE + 1)
    if not line:
        return None, False
    if len(line) <= MAX_MESSAGE or line.endswith("\n"):
        return line, len(line.rstrip("\n")) > MAX_MESSAGE
    while True:
        rest = stdin.readline(65536)
        if not rest or rest.endswith("\n"):
            return "", True


def serve(stdin=None, stdout=None, connector: Connector | None = None) -> int:
    """Reads one JSON-RPC message per line until the end of input; answers each request on one line. A line
    that is too long, is not JSON, or is a batch that is empty or too long gets an error, and the next line is
    read: nothing a client sends ends the connector.

    A thread of its own reads; this one answers, one request at a time in the order they came. So a
    `notifications/cancelled` is read while a call runs, and stops it (Connector.cancel). At the end of input,
    what was read is still answered. When the client no longer takes answers, the connector ends at once
    (the reading thread ends with it); nothing that goes wrong in one request ends the answering."""
    if stdin is None:
        stdin = sys.stdin
        try:                                          # bytes that are not UTF-8 become a parse error, not a crash
            stdin.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    if stdout is None:
        stdout = sys.stdout
        try:
            stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, ValueError, OSError):
            pass
    connector = connector or Connector()
    waiting: queue.Queue = queue.Queue(MAX_WAITING)
    end = object()

    def batch(messages: list):
        replies = [r for r in (connector.handle(m) for m in messages) if r is not None]
        return replies or None

    def read() -> None:
        try:
            while True:
                try:
                    line, too_long = _read_message(stdin)
                except (OSError, ValueError):
                    return
                if line is None:
                    return
                if too_long:
                    reply = _error(None, -32600, f"Invalid Request: a message is at most {MAX_MESSAGE} characters")
                    work = lambda reply=reply: reply  # noqa: E731
                elif not line.strip():
                    continue
                else:
                    try:
                        message = json.loads(line)
                    except (ValueError, RecursionError):
                        reply = _error(None, -32700, "Parse error")
                        work = lambda reply=reply: reply    # noqa: E731
                    else:
                        if isinstance(message, list):     # a batch (older protocol versions)
                            if not message or len(message) > MAX_BATCH:
                                reply = _error(None, -32600,
                                               f"Invalid Request: a batch holds 1 to {MAX_BATCH} messages")
                                work = lambda reply=reply: reply    # noqa: E731
                            else:
                                for one in message:
                                    if not _take_back(connector, one):
                                        connector.expect(one)
                                work = lambda message=message: batch(message)   # noqa: E731
                        else:
                            if _take_back(connector, message):
                                continue
                            connector.expect(message)
                            work = lambda message=message: connector.handle(message)   # noqa: E731
                waiting.put(work)
        finally:
            waiting.put(end)

    threading.Thread(target=read, name="boswas-mcp-reads", daemon=True).start()
    while True:
        work = waiting.get()
        if work is end:
            return 0
        try:
            reply = work()
        except Exception as exc:                      # noqa: BLE001  whatever it is, the next request is answered
            connector._say(f"a request failed inside the connector: {type(exc).__name__}")
            continue
        if reply is not None:
            try:
                stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
                stdout.flush()
            except (OSError, ValueError):
                _let_go(stdout)
                return 0                              # the client takes no more answers


def _let_go(stdout) -> None:
    """The client takes no more answers. What Python still holds for the real standard output is given
    nowhere, so that ending does not fail on writing it out once more."""
    if stdout is not sys.stdout:
        return
    try:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except (OSError, ValueError, AttributeError):
        pass


def _take_back(connector: Connector, message: object) -> bool:
    """Whether `message` is a client taking a request back; if so, that request is stopped or never begun."""
    if not isinstance(message, dict) or message.get("method") != "notifications/cancelled" or "id" in message:
        return False
    params = message.get("params")
    if isinstance(params, dict):
        connector.cancel(params.get("requestId"))
    return True
