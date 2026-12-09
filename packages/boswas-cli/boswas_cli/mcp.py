"""The Boswas Agent Connector: Boswas OS for AI agents, as a Model Context Protocol server (ADR-0078).

`boswas mcp` speaks MCP over standard input and output (JSON-RPC 2.0, one message per line), the transport
every MCP client offers for a local program: Claude Code (`claude mcp add boswas -- boswas mcp`), Gemini CLI
and Codex (their settings' `mcpServers`/`mcp_servers` with command `boswas`, argument `mcp`) and others. It runs
as the person who started the agent, with their rights, and gives the agent typed tools:

  read (the person chose read or admin, `boswas agents`):
    system_info        the OS, its build, the device and its compliance (as `boswas info`)
    system_status      the posture checks (as `boswas status`)
    hardware_report    the hardware report (as `boswas hwreport`, without serial numbers)
    list_applications  the applications Start shows: id, name, description
    read_log           the last lines of the journal, of one unit or a priority if asked
    open_application   start an application by its id
    open_settings      open a page of Boswas Control Center
  admin (the person chose admin and the device policy allows it):
    admin_operation    one of boswas-sysops' operations (software, updates, Android, domains, disk
                       protection...), through agent-sysops and pkexec: the administrator's password is
                       asked in a dialog that says an AI agent asks (ADR-0088)
    run_root_command   a command as root through agent-root and pkexec: the password is asked every time
                       and the prompt shows the whole command; refused where the policy says ROOT_COMMANDS=deny

Access is read again at every call (agents.py), so turning it off takes effect at once. What the agent asked
for and what came of it is kept for the person in ~/.local/state/boswas/agent-calls.jsonl (tool, arguments,
outcome; never the output). Nothing here gives an agent a secret: boswas-sysops' `recovery-key-show` (the
disk's recovery key) and `realm-join` (an account's password) are refused, and so is `--key-on-stdin`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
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
SECRET_ARGUMENTS = frozenset({"--key-on-stdin"})
OUTPUT_MAX = 256 * 1024
OPERATION_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
APP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
PAGE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
UNIT_RE = re.compile(r"^[A-Za-z0-9@._:-]{1,120}$")
PRIORITIES = ("emerg", "alert", "crit", "err", "warning", "notice", "info", "debug")
INSTRUCTIONS = (
    "Boswas OS, a Debian 13 based company desktop. These tools read its state and, where the person allowed "
    "admin access, change it: every change asks the person for the administrator's password, so say what you "
    "are about to do and why before calling admin_operation or run_root_command. Prefer admin_operation (Boswas' "
    "own checked operations) to run_root_command. Never ask for passwords or recovery keys. Read the resource "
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
- The person's own log: the read_log tool. The whole system journal needs the password:
  admin_operation journal-read [--unit=NAME] [--since=-2h] [--priority=err] [--lines=N] [--boot].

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
- run_root_command only when no operation does it; the person sees the whole command.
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
    """A refusal or failure reported to the agent as the tool's result (isError)."""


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
                 "one systemd unit or from a priority up.",
                 _schema({"lines": {"type": "integer", "minimum": 1, "maximum": 500},
                          "unit": {"type": "string"}, "priority": {"type": "string", "enum": list(PRIORITIES)}})),
    "open_application": ("read", "Start an application by its id from list_applications.",
                         _schema({"id": {"type": "string"}}, ("id",))),
    "open_settings": ("read", "Open a page of Boswas Control Center (Settings), for example network, bluetooth, "
                      "display, sound, power, storage, apps, updates, privacy, accounts.",
                      _schema({"page": {"type": "string"}}, ("page",))),
    "admin_operation": ("admin", "Run one of boswas-sysops' administrative operations, for example apt-refresh, "
                        "apt-upgrade, apt-install PACKAGE..., apt-remove PACKAGE..., apt-clean, journal-vacuum, "
                        "firmware-report, flatpak-remote-enable, android-runtime-install, realm-discover, "
                        "realm-status, tpm-status; journal-read [--unit=NAME] [--since=-2h|today|2026-12-09 10:00] "
                        "[--until=...] [--priority=err] [--lines=N] [--boot] for the whole system journal; "
                        "install-file SOURCE DESTINATION [--mode=0644] to copy a file you wrote in the person's home "
                        "to /etc, /usr/local or /opt (never accounts, sudo, polkit, APT, SSH, the boot or "
                        "/etc/boswas; the result's \"undo\" id undoes it: restore-file ID). The person is "
                        "asked for the administrator's password. Returns the operation's events and result.",
                        _schema({"operation": {"type": "string"},
                                 "arguments": {"type": "array", "items": {"type": "string"}, "maxItems": 50}},
                                ("operation",))),
    "approve_plan": ("admin", "Ask the person to approve a plan of admin_operation steps with one password: the "
                     "dialog shows every step. Then call admin_operation for each step with exactly the operation and "
                     "arguments listed: each passes once without the password until the plan expires (minutes, "
                     "default 30, at most 60). Anything else still asks. No argument may contain a space or ';'. "
                     "admin_operation plan-status shows what is left; plan-cancel ends it.",
                     _schema({"steps": {"type": "array", "minItems": 1, "maxItems": 20,
                                        "items": {"type": "object", "properties": {
                                            "operation": {"type": "string"},
                                            "arguments": {"type": "array", "items": {"type": "string"},
                                                          "maxItems": 50}},
                                            "required": ["operation"]}},
                              "minutes": {"type": "integer", "minimum": 1, "maximum": 60},
                              "reason": {"type": "string"}}, ("steps", "reason"))),
    "run_root_command": ("admin", "Run a command as root (no shell: a program and its arguments). The person "
                         "sees the whole command and must enter the administrator's password every time. Use "
                         "only when no admin_operation does it; say why in 'reason'.",
                         _schema({"argv": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                                           "maxItems": 64},
                                  "reason": {"type": "string"}}, ("argv", "reason"))),
}


def _clean_text(value: object, limit: int) -> str:
    if not isinstance(value, str) or "\0" in value or len(value) > limit:
        raise ToolError("an argument is not a short text")
    return value


class Connector:
    """One MCP session. `run(argv, timeout)` stands in for subprocess.run in tests (returns code, out, err)."""

    def __init__(self, environ=None, run=None, policy_path: str = agents.POLICY_FILE):
        self.environ = dict(os.environ if environ is None else environ)
        self.run = run or _run
        self.policy_path = policy_path
        self.protocol = PROTOCOL_VERSIONS[0]

    # --- the protocol -----------------------------------------------------------------------------------
    def handle(self, message: dict) -> dict | None:
        """The reply to one JSON-RPC message (None for a notification)."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")
        method, ident, params = message["method"], message.get("id"), message.get("params") or {}
        if ident is None:
            return None                                   # notifications/initialized and the like
        if method == "initialize":
            asked = params.get("protocolVersion") if isinstance(params, dict) else None
            self.protocol = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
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
            name = params.get("name") if isinstance(params, dict) else None
            arguments = params.get("arguments") if isinstance(params, dict) else None
            return _result(ident, self.call(name, arguments if isinstance(arguments, dict) else {}))
        if method == "resources/list":
            return _result(ident, {"resources": self.resources()})
        if method == "resources/templates/list":
            return _result(ident, {"resourceTemplates": []})
        if method == "resources/read":
            uri = params.get("uri") if isinstance(params, dict) else None
            return self.read_resource(ident, uri)
        return _error(ident, -32601, f"Method not found: {method}")

    def resources(self) -> list[dict]:
        """The resources, at read access or more (none while access is off)."""
        if not agents.access(self.environ, self.policy_path).at_least("read"):
            return []
        return [{"uri": uri, "name": uri.split("://", 1)[1], "title": title, "mimeType": mime}
                for uri, (title, mime) in RESOURCES.items()]

    def read_resource(self, ident, uri: object) -> dict:
        started = time.monotonic()
        if uri not in RESOURCES:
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
            words = {"read": "read (look and open applications; no changes)",
                     "admin": "admin (changes too, each with the administrator's password)"}
            return GUIDE.format(level=words.get(access.level, access.level), root=root)
        if uri == "boswas://info":
            return self.tool_system_info({})
        if uri == "boswas://status":
            return self.tool_system_status({})
        if uri == "boswas://dev/doctor":
            return self.tool_dev_doctor({})
        if uri == "boswas://agents/access":
            return _json(access.to_dict())
        return _json(_recent_calls(self.environ, CALLS_SHOWN))

    def tools(self) -> list[dict]:
        """The tools the person's access allows now (none while it is off)."""
        access = agents.access(self.environ, self.policy_path)
        shown = []
        for name, (level, description, schema) in TOOLS.items():
            if not access.at_least(level) or (name == "run_root_command" and not access.root_commands):
                continue
            shown.append({"name": name, "description": description, "inputSchema": schema})
        return shown

    def call(self, name: object, arguments: dict) -> dict:
        started = time.monotonic()
        working = self._working(name)
        try:
            text = self._call(name, arguments)
            outcome = "ok"
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        except ToolError as exc:
            outcome = f"refused or failed: {exc}"
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        finally:
            if working:
                try:
                    os.unlink(working)
                except OSError:
                    pass
        self._record(name, arguments, outcome, time.monotonic() - started)
        return result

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
                json.dump({"tool": str(name)[:60], "pid": os.getpid()}, handle)
            os.replace(path + ".tmp", path)
        except OSError:
            return None
        return path

    # --- the tools --------------------------------------------------------------------------------------
    def _call(self, name: object, arguments: dict) -> str:
        if name not in TOOLS:
            raise ToolError(f"There is no tool {name!r}.")
        level = TOOLS[name][0]
        access = agents.access(self.environ, self.policy_path)
        if access.level == "off":
            raise ToolError("AI agent access to this device is off. The person can turn it on with "
                            "`boswas agents read` or `boswas agents admin`.")
        if not access.at_least(level):
            raise ToolError("This needs admin access, which the person has not allowed "
                            + ("(the device policy does not allow it)." if access.allowed != "admin"
                               else "(`boswas agents admin` allows it)."))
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
        code, out, err = self.run(argv, 30)
        return out if code == 0 else _failed("journalctl", code, err)

    def tool_open_application(self, args: dict) -> str:
        app_id = _clean_text(args.get("id"), 200)
        found = next((a for a in applications(self.environ) if a["id"] == app_id), None)
        if not APP_ID_RE.match(app_id) or found is None:
            raise ToolError(f"No application {app_id!r}; list_applications names them.")
        code, _out, err = self.run([GIO, "launch", found["path"]], 30)
        if code != 0:
            raise ToolError(_failed("gio launch", code, err))
        return f"{found['name']} was started."

    def tool_open_settings(self, args: dict) -> str:
        page = _clean_text(args.get("page"), 40)
        if not PAGE_RE.match(page):
            raise ToolError("not a Settings page name")
        code, _out, err = self.run([CONTROL_CENTER, "--page", page], 30)
        if code != 0:
            raise ToolError(_failed("Boswas Control Center", code, err))
        return f"Settings was opened at {page}."

    def tool_admin_operation(self, args: dict) -> str:
        operation, arguments = _operation(args)
        code, out, err = self.run([PKEXEC, SYSOPS, operation, *arguments], 3600)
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
        code, out, err = self.run(argv, 600)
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
        code, out, err = self.run([PKEXEC, AGENT_ROOT, "--", *argv], 3600)
        return _pkexec_outcome("The command", code, out, err)

    # --- the person's record ----------------------------------------------------------------------------
    def _record(self, name: object, arguments: dict, outcome: str, seconds: float) -> None:
        base = self.environ.get("XDG_STATE_HOME") or ""
        if not os.path.isabs(base):
            base = os.path.join(self.environ.get("HOME") or os.path.expanduser("~"), ".local", "state")
        directory = os.path.join(base, "boswas")
        line = json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tool": str(name)[:60],
                           "arguments": arguments, "outcome": outcome[:300], "seconds": round(seconds, 2)},
                          ensure_ascii=True, default=str)
        try:
            os.makedirs(directory, mode=0o700, exist_ok=True)
            fd = os.open(os.path.join(directory, "agent-calls.jsonl"),
                         os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(line[:8192] + "\n")
        except OSError:
            pass


def _calls_file(environ) -> str:
    base = environ.get("XDG_STATE_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(environ.get("HOME") or os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "boswas", "agent-calls.jsonl")


def _recent_calls(environ, limit: int) -> list[dict]:
    """The last `limit` records of agent-calls.jsonl, newest first."""
    try:
        with open(_calls_file(environ), "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 256 * 1024))
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if size > 256 * 1024:
        lines = lines[1:]
    found = []
    for line in reversed(lines):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            found.append(record)
            if len(found) >= limit:
                break
    return found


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
    arguments = args.get("arguments", [])
    if not isinstance(arguments, list) or len(arguments) > 50:
        raise ToolError("arguments is a list of at most 50 texts")
    arguments = [_clean_text(a, 512) for a in arguments]
    if any("\n" in a for a in arguments) or SECRET_ARGUMENTS & set(arguments):
        raise ToolError("an argument is not allowed")
    return operation, arguments


def _pkexec_outcome(what: str, code: int, out: str, err: str) -> str:
    # pkexec: 126 the person refused or did not authenticate, 127 not authorised.
    if code == 126:
        raise ToolError(f"{what} did not run: the person did not give the administrator's password.")
    if code == 127:
        raise ToolError(f"{what} did not run: this account may not authorise it.")
    text = (out[-OUTPUT_MAX:] + ("\n" + err[-4096:] if err.strip() else "")).strip()
    if code != 0:
        raise ToolError(f"{what} ended with code {code}.\n{text}")
    return text or f"{what} succeeded."


def _failed(what: str, code: int, err: str) -> str:
    return f"{what} failed (code {code}): {err.strip()[:2000]}"


def _json(value) -> str:
    return json.dumps(value, indent=1, ensure_ascii=False, default=str)


def _result(ident, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _error(ident, code: int, message: str, data: dict | None = None) -> dict:
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": ident, "error": error}


def _run(argv: list[str], timeout: float) -> tuple[int, str, str]:
    """A program without a shell, stdin from /dev/null, its output capped; (code, stdout, stderr)."""
    try:
        proc = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, check=False)
    except FileNotFoundError:
        return 127, "", f"{argv[0]} is not installed"
    except subprocess.TimeoutExpired:
        return 124, "", "it took too long and was stopped"
    decode = lambda b: b[-OUTPUT_MAX:].decode("utf-8", errors="replace")  # noqa: E731
    return proc.returncode, decode(proc.stdout), decode(proc.stderr)


def serve(stdin=None, stdout=None, connector: Connector | None = None) -> int:
    """Reads one JSON-RPC message per line until the end of input; answers each request on one line."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    connector = connector or Connector()
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = _error(None, -32700, "Parse error")
        else:
            if isinstance(message, list):          # a batch (older protocol versions)
                replies = [r for r in (connector.handle(m) for m in message) if r is not None]
                reply = replies or None
            else:
                reply = connector.handle(message)
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0
