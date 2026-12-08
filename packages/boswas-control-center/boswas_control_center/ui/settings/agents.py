"""Privacy & security > AI agents: what AI agents may do on this device (ADR-0078), and where to get them.

The Boswas Agent Connector (`boswas mcp`) lets an agent such as Claude Code, Gemini CLI or Codex work with the
device. What it may do is the person's choice, off until they turn it on: Off, Read (the device's state, hardware,
applications and logs; opening applications and Settings) or Admin (also changes, each with the administrator's
password, the command shown). The choice is read and made with `boswas agents [off|read|admin]`, as the person,
on a worker thread; the device's policy (/etc/boswas/agents.conf) can allow less. Get AI agents opens Boswas Store
at its AI agents (their makers' installers in Boswas Terminal, then Connect).
"""

from __future__ import annotations

import boswas_fluent as fluent
from PySide6.QtWidgets import QComboBox, QWidget

from ... import commands
from ...errors import Failed
from . import context
from .system import ToolSection

LEVELS = (("off", "Off"), ("read", "Read only"), ("admin", "Admin, with your password each time"))
AGENTS_TIMEOUT = 30.0
CALLS = "~/.local/state/boswas/agent-calls.jsonl"


class AgentsSection(ToolSection):
    page = "ai-agents"
    title = "AI agents"
    order = 10
    keywords = ("ai", "agents", "ai agents", "claude", "claude code", "gemini", "codex", "chatgpt", "mcp",
                "agent connector", "boswas mcp", "developer", "coding", "automation")

    def __init__(self, parent: QWidget | None = None, *, runner=None):
        super().__init__(parent)
        self.runner = runner or context.runner()
        self.level = QComboBox(self)
        for value, label in LEVELS:
            self.level.addItem(label, value)
        self.level.setAccessibleName("What AI agents may do")
        self.level.activated.connect(self._level_chosen)
        self.access = self.add(fluent.SettingsCard(
            "What AI agents may do on this device", "Off until you turn it on. Agents never get a password or a "
            "recovery key.", fluent.icon("boswas-ai", "security-high-symbolic"), self.level, self))
        self.get = fluent.Button("Get AI Agents", self)
        self.get.clicked.connect(self.open_store)
        self.add(fluent.SettingsCard(
            "Claude Code, Gemini CLI, Codex", "Boswas Store installs them with their makers' installers, in Boswas "
            "Terminal, and connects them to Boswas OS.", fluent.icon("boswas-store", "system-software-install"),
            self.get, self))
        self.add(fluent.SettingsCard(
            "Everything an agent asks for is recorded", f"In {CALLS}; commands run as root also in "
            "/var/log/boswas/sysops.log.", fluent.icon("document-properties-symbolic"), None, self))
        self.current = ""

    def read(self) -> str:
        command = commands.argv("boswas", "agents")
        if not self.runner.available(command[0]):
            raise Failed("The Boswas Agent Connector (boswas-cli) is not installed.")
        result = self.runner.run(command, AGENTS_TIMEOUT)
        if result.code != 0:
            raise Failed(result.stderr.strip()[-300:] or "boswas agents failed.")
        return result.stdout.strip()

    def show_state(self, text: str) -> None:
        first = text.splitlines()[0] if text else ""
        self.current = first.split(":", 1)[0].strip().lower()
        index = self.level.findData(self.current)
        if index >= 0:
            self.level.setCurrentIndex(index)
        self.access.set_description(first or "Off until you turn it on.")

    def _level_chosen(self, _index: int) -> None:
        level = self.level.currentData()
        if level == self.current or level not in dict(LEVELS):
            return

        def choose():
            result = self.runner.run(commands.argv("boswas", "agents", level), AGENTS_TIMEOUT)
            if result.code != 0:
                raise Failed(result.stderr.strip()[-300:] or "boswas agents failed.")
        self.change(choose, "Saved." if level == "off" else "Saved. Connect an agent to use it: Get AI Agents.")

    def open_store(self) -> None:
        try:
            self.runner.start(commands.argv("boswas-store", "--page", "discover"))
        except Exception as exc:        # noqa: BLE001 - shown to the user
            self.show_error(f"Boswas Store could not be opened ({exc}).")


SECTIONS = (AgentsSection,)
