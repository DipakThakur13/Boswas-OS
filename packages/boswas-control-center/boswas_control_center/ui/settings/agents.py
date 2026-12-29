"""Privacy & security > AI agents: what AI agents may do on this device (ADR-0078), and where to get them.

The Boswas Agent Connector (`boswas mcp`) lets an agent such as Claude Code, Gemini CLI or Codex work with the
device. What it may do is the person's choice, off until they turn it on: Off, Read (the device's state: status,
hardware, applications; nothing is started or changed), Interact (also starting applications and opening pages of
Settings; nothing changes the system) or Admin (also changes, each with the administrator's password, the command
shown). The choice is read and made with `boswas agents [off|read|interact|admin]`, as the person, on a worker
thread; the device's policy (/etc/boswas/agents.conf) can allow less. The log is a consent of its own (ADR-0101):
what programs wrote there goes to the agent's vendor, so at no level is it given to agents until the person turns
that on, here or with `boswas agents logs on`. Get AI agents opens Boswas Store at its AI agents (their makers'
installers in Boswas Terminal, then Connect). The page lists what agents asked for lately, from the person's own
record (~/.local/state/boswas/agent-calls.jsonl, written by `boswas mcp`), and Turn off now stops every agent at
once (the connector reads the choice again at every call).
"""

from __future__ import annotations

import json
import os
from datetime import datetime

import boswas_fluent as fluent
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLabel, QWidget

from ... import commands
from ...errors import Failed
from . import context
from .system import ToolSection
from .widgets import set_checked

LEVELS = (("off", "Off"), ("read", "Read only"), ("interact", "Interact"), ("admin", "Admin"))
AGENTS_TIMEOUT = 30.0
CALLS = "~/.local/state/boswas/agent-calls.jsonl"
RECENT = 8                       # requests listed
# The lines of `boswas agents` that say why the level is not the one chosen, and when a choice ends: shown under
# the level. Without them a choice the policy does not allow went back with nothing but "Saved." (ADR-0100,
# ADR-0101: a policy file that cannot be relied on allows nothing, and a choice can end by itself).
WHY = ("Until ", "Your choice ended", "You chose ", "The device's policy is not followed")
TAIL_BYTES = 64 * 1024           # read from the end of the record
TOOL_WORDS = {"admin_operation": "Admin", "run_root_command": "As root", "open_application": "Opened",
              "open_settings": "Opened Settings", "read_log": "Read log"}


def calls_file(environ=os.environ) -> str:
    """The connector's record of the person's agent calls (boswas_cli.mcp writes it under XDG_STATE_HOME)."""
    base = environ.get("XDG_STATE_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(environ.get("HOME") or os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "boswas", "agent-calls.jsonl")


def recent_calls(path: str, limit: int = RECENT) -> list[dict]:
    """The last `limit` calls, newest first; nothing when there is no record or it cannot be read."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - TAIL_BYTES))
            data = handle.read(TAIL_BYTES)
    except OSError:
        return []
    lines = data.decode("utf-8", errors="replace").splitlines()
    if size > TAIL_BYTES:
        lines = lines[1:]                       # the first may be cut
    calls = []
    for line in reversed(lines):
        try:
            call = json.loads(line)
        except ValueError:
            continue
        if isinstance(call, dict) and isinstance(call.get("tool"), str):
            calls.append(call)
            if len(calls) >= limit:
                break
    return calls


def log_given(text: str) -> bool:
    """Whether the person allowed their log to be given to agents, from what `boswas --json agents logs` printed:
    "logs" there is their choice as it is stored, also while agents are off. ValueError when it does not say."""
    doc = json.loads(text)
    if not isinstance(doc, dict) or not isinstance(doc.get("logs"), bool):
        raise ValueError("the answer does not say whether the log is given")
    return doc["logs"]


def describe(call: dict) -> str:
    """One line for a call: when, what (with its operation or command), how it ended and, where the record has
    it, who asked."""
    try:
        when = datetime.fromisoformat(str(call.get("at", ""))).astimezone().strftime("%d %b %H:%M")
    except ValueError:
        when = "?"
    tool = str(call.get("tool", ""))[:60]
    arguments = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
    detail = ""
    if tool == "admin_operation":
        extra = arguments.get("arguments") if isinstance(arguments.get("arguments"), list) else []
        detail = " ".join(str(a) for a in [arguments.get("operation", ""), *extra])
    elif tool == "run_root_command" and isinstance(arguments.get("argv"), list):
        detail = " ".join(str(a) for a in arguments["argv"])
    elif tool in ("open_application", "open_settings", "read_log"):
        detail = str(next(iter(arguments.values()), "")) if arguments else ""
    what = TOOL_WORDS.get(tool, tool.replace("_", " ").capitalize())
    outcome = " ".join(str(call.get("outcome", "")).split())
    text = f"{when}  {what}{': ' + detail if detail else ''}"
    text = text if len(text) <= 110 else text[:109] + "…"
    text = f"{text}  — {outcome[:80]}" if outcome else text
    # Who asked is what the agent calls itself, not a proof: it comes last, after what happened.
    client = " ".join(str(call.get("client") or "").split())
    return f"{text}  ({client[:120]})" if client else text


class AgentsSection(ToolSection):
    page = "ai-agents"
    title = "AI agents"
    order = 10
    keywords = ("ai", "agents", "ai agents", "claude", "claude code", "gemini", "codex", "chatgpt", "mcp",
                "agent connector", "boswas mcp", "developer", "coding", "automation")

    def __init__(self, parent: QWidget | None = None, *, runner=None, calls_path: str | None = None):
        super().__init__(parent)
        self.runner = runner or context.runner()
        self.calls_path = calls_path or calls_file()
        self.level = QComboBox(self)
        for value, label in LEVELS:
            self.level.addItem(label, value)
        self.level.setAccessibleName("What AI agents may do")
        self.level.activated.connect(self._level_chosen)
        self.access = self.add(fluent.SettingsCard(
            "What AI agents may do on this device", "Off until you turn it on. Agents never get a password or a "
            "recovery key.", fluent.icon("utilities-terminal", "security-high-symbolic"), self.level, self))
        self.logs = fluent.ToggleSwitch()
        self.logs.setEnabled(False)             # until what the person allowed has been read
        self.logs_card = self.add(fluent.SettingsCard(
            "Give AI agents your log", "What programs wrote in your log goes to the agent's vendor, with "
            "credentials left out. To see what would be given, run boswas agents logs preview in a terminal.",
            fluent.icon("utilities-log-viewer-symbolic", "text-x-generic-symbolic"), self.logs, self))
        self.logs.toggled.connect(self._logs_toggled)
        self.get = fluent.Button("Get AI Agents", self)
        self.get.clicked.connect(self.open_store)
        self.add(fluent.SettingsCard(
            "Claude Code, Gemini CLI, Codex", "Boswas Store installs them with their makers' installers, in Boswas "
            "Terminal, and connects them to Boswas OS.", fluent.icon("boswas-store", "system-software-install"),
            self.get, self))
        self.stop = fluent.Button("Turn off now", self)
        self.stop.setAccessibleName("Turn AI agents off now")
        self.stop.clicked.connect(self.turn_off)
        self.stop_card = self.add(fluent.SettingsCard(
            "Stop every agent", "Agents lose access at their next request, whatever they are doing.",
            fluent.icon("process-stop-symbolic", "media-playback-stop"), self.stop, self))
        self.record = self.add(fluent.SettingsCard(
            "What agents asked for", f"Everything is recorded in {CALLS}; changes made as administrator also in "
            "/var/log/boswas/sysops.log.", fluent.icon("document-properties-symbolic"), None, self))
        self.calls = QLabel("Nothing yet.", self)
        self.calls.setObjectName("agentCalls")
        self.calls.setAccessibleName("What AI agents asked for lately")
        self.calls.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.calls.setTextFormat(Qt.TextFormat.PlainText)
        self.calls.setWordWrap(True)
        self.calls.setContentsMargins(16, 0, 16, 8)
        self.add(self.calls)
        self.current = ""

    def read(self) -> tuple[str, list[dict], bool]:
        command = commands.argv("boswas", "agents")
        if not self.runner.available(command[0]):
            raise Failed("The Boswas Agent Connector (boswas-cli) is not installed.")
        result = self.runner.run(command, AGENTS_TIMEOUT)
        if result.code != 0:
            raise Failed(result.stderr.strip()[-300:] or "boswas agents failed.")
        # What was allowed for the log is asked apart: `boswas agents` says nothing of it while agents are off.
        asked = self.runner.run(commands.argv("boswas", "--json", "agents", "logs"), AGENTS_TIMEOUT)
        if asked.code != 0:
            raise Failed(asked.stderr.strip()[-300:] or "boswas agents logs failed.")
        try:
            logs = log_given(asked.stdout)
        except ValueError:
            raise Failed("boswas agents logs did not say whether your log is given to AI agents.") from None
        return result.stdout.strip(), recent_calls(self.calls_path), logs

    def show_state(self, state) -> None:
        text, calls, logs = state
        self.calls.setText("\n".join(describe(c) for c in calls) or "Nothing yet.")
        lines = text.splitlines()
        first = lines[0] if lines else ""
        self.current = first.split(":", 1)[0].strip().lower()
        self.stop_card.setVisible(self.current in ("read", "interact", "admin"))
        index = self.level.findData(self.current)
        if index >= 0:
            self.level.setCurrentIndex(index)
        told = [line for line in lines[1:] if line.startswith(WHY)]
        self.access.set_description(" ".join([first, *told]) or "Off until you turn it on.")
        set_checked(self.logs, logs)
        self.logs.setEnabled(True)

    def _level_chosen(self, _index: int) -> None:
        level = self.level.currentData()
        if level == self.current or level not in dict(LEVELS):
            return

        def choose():
            result = self.runner.run(commands.argv("boswas", "agents", level), AGENTS_TIMEOUT)
            if result.code != 0:
                raise Failed(result.stderr.strip()[-300:] or "boswas agents failed.")
        self.change(choose, "Saved." if level == "off" else "Saved. Connect an agent to use it: Get AI Agents.")

    def _logs_toggled(self, checked: bool) -> None:
        """The consent for the log: `boswas agents logs on` or `off`, as the person."""
        if self.rendering:
            return
        choice = "on" if checked else "off"

        def choose():
            result = self.runner.run(commands.argv("boswas", "agents", "logs", choice), AGENTS_TIMEOUT)
            if result.code != 0:
                raise Failed(result.stderr.strip()[-300:] or "boswas agents logs failed.")
        self.change(choose, "Saved.")

    def turn_off(self) -> None:
        """The kill switch: `boswas agents off`, as the person."""
        if self.current == "off":
            return
        self.level.setCurrentIndex(self.level.findData("off"))

        def off():
            result = self.runner.run(commands.argv("boswas", "agents", "off"), AGENTS_TIMEOUT)
            if result.code != 0:
                raise Failed(result.stderr.strip()[-300:] or "boswas agents failed.")
        self.change(off, "AI agents are off.")

    def open_store(self) -> None:
        try:
            self.runner.start(commands.argv("boswas-store", "--page", "discover"))
        except Exception as exc:        # noqa: BLE001 - shown to the user
            self.show_error(f"Boswas Store could not be opened ({exc}).")


SECTIONS = (AgentsSection,)
