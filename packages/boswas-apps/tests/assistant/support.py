"""What the tests of Boswas AI's window share: the engine of this checkout, a device that never existed (a policy
file, an access choice, a folder with a "built" llama.cpp whose server is the stand-in), and a window on it.

The engine is the real one: ``packages/boswas-cli`` of this checkout is put on ``sys.path`` here, since the suite
is run with the applications and the toolkit on it and nothing else. No model runs (``fake_llama``), and no
program of the system is started: the connector's programs are a stand-in that records them, except where a test
needs something to stop and gives the connector a program of its own.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path

APPS = Path(__file__).resolve().parents[2]
REPO = APPS.parents[1]
CLI = REPO / "packages" / "boswas-cli"
if str(CLI) not in sys.path:
    sys.path.insert(0, str(CLI))

import fake_llama  # noqa: E402

try:
    from boswas_fluent import testing
    from PySide6.QtCore import Qt
    PYSIDE = True
except ImportError:                     # the suite runs without PySide6 too
    PYSIDE = False

from boswas_apps.assistant import engine  # noqa: E402

if PYSIDE:
    from boswas_apps.assistant import window  # noqa: E402
    from boswas_apps.assistant.window import AssistantWindow  # noqa: E402
    BASE = testing.FluentTestCase
else:
    BASE = unittest.TestCase

LOADED = engine.load()
agents, ai, assistant, mcp = LOADED.agents, LOADED.ai, LOADED.assistant, LOADED.mcp
SHOTS = os.environ.get("BOSWAS_TEST_SHOTS")


def children() -> list[int]:
    """The processes this one has started and not yet collected (Linux)."""
    found = []
    for task in Path(f"/proc/{os.getpid()}/task").iterdir():
        try:
            found += [int(pid) for pid in (task / "children").read_text().split()]
        except OSError:
            pass
    return sorted(set(found))


class Device:
    """A device for one test: its policy, the person's choice, what the connector's programs answer."""

    def __init__(self, tmp: Path, *, root_commands: bool = False) -> None:
        self.tmp = tmp
        self.home = tmp / "home"
        self.home.mkdir(exist_ok=True)
        self.policy = tmp / "agents.conf"
        self.policy.write_text(f'AGENTS="allow"\nROOT_COMMANDS="{"allow" if root_commands else "deny"}"\n')
        # The XDG folders are the test's own (FluentTestCase); the home folder is too.
        self.environ = {**os.environ, "HOME": str(self.home), "XDG_DATA_DIRS": str(tmp / "share")}
        self.started: list[list[str]] = []
        self.answer: tuple[int, str, str] = (0, "", "")
        self.entered, self.gate = threading.Event(), None

    def run_program(self, argv, timeout):
        self.started.append(list(argv))
        if self.gate is not None:           # a program that takes its time: until the test lets it end
            self.entered.set()
            self.gate.wait(20)
        return self.answer

    def hold(self) -> None:
        """The connector's next program does not end until ``release()``."""
        self.entered, self.gate = threading.Event(), threading.Event()

    def release(self) -> None:
        if self.gate is not None:
            self.gate.set()

    def connector(self, *, real: bool = False):
        """The connector as Boswas AI makes it. ``real``: it runs programs itself, so that one can be stopped."""
        if real:
            return mcp.Connector(self.environ, policy_path=str(self.policy), local="Boswas AI")
        return mcp.Connector(self.environ, run=self.run_program, policy_path=str(self.policy), local="Boswas AI")

    def choose(self, level: str, seconds: int | None = None, now: float | None = None) -> None:
        agents.choose(self.environ, level, seconds, now)

    def records(self) -> list[dict]:
        path = Path(mcp._calls_file(self.environ))
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def script(self, name: str, body: str) -> str:
        path = self.tmp / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)
        return str(path)

    def build(self, *models: str, replies=(), loading: float = 0, exit_code: int | None = None) -> None:
        """llama.cpp as `boswas ai setup` leaves it, with the stand-in as its server, and these models as
        `boswas ai pull` leaves them."""
        base = Path(ai.data_dir(self.environ))
        (base / "llama.cpp" / "build" / "bin").mkdir(parents=True, exist_ok=True)
        binary = Path(ai.binary(self.environ))
        behaviour = base / "fake-llama.json"
        binary.write_text(f"#!{sys.executable}\nimport runpy, sys\n"
                          f"sys.exit(runpy.run_path({str(Path(fake_llama.__file__))!r})['main'](sys.argv, "
                          f"{str(behaviour)!r}))\n")
        binary.chmod(0o755)
        (base / "llama.cpp.json").write_text(json.dumps({"tag": ai.LLAMA_TAG, "commit": ai.LLAMA_COMMIT,
                                                         "backend": "cpu"}))
        (base / "models").mkdir(exist_ok=True)
        for name in models:
            Path(ai.model_path(self.environ, ai.MODELS[name])).write_bytes(b"gguf")
        # How the stand-in behaves is read by it when it starts: a file, so that a test can change it for the
        # next start (the window's copy of the environment is made once).
        self.requests_file = self.tmp / "requests.jsonl"
        behaviour.write_text(json.dumps({"replies": list(replies), "requests": str(self.requests_file),
                                         "loading": loading, "exit": exit_code}))

    def requests(self) -> list[dict]:
        """What the server the window started was asked."""
        if not self.requests_file.exists():
            return []
        return [json.loads(line) for line in self.requests_file.read_text().splitlines()]


class Case(BASE):
    """A test with a device, a model's server on a thread, and a window."""

    root_commands = False

    def setUp(self) -> None:
        super().setUp()
        self.device = Device(self.tmp, root_commands=self.root_commands)
        self.servers: list[fake_llama.Server] = []
        self.opened: list[list[str]] = []
        self.can_open = True
        self._pace, self._watch = engine.Model.pace, AssistantWindow.WATCH_MS
        engine.Model.pace, AssistantWindow.WATCH_MS = 0.05, 100
        self._threads = threading.active_count()
        self._children = children()

    def tearDown(self) -> None:
        engine.Model.pace, AssistantWindow.WATCH_MS = self._pace, self._watch
        self.device.release()
        try:
            super().tearDown()          # closes the windows, which end what they started
        finally:
            for server in self.servers:
                server.close()

    def server(self, *replies: dict, **options) -> fake_llama.Server:
        made = fake_llama.Server(*replies, **options)
        self.servers.append(made)
        return made

    def open(self, port: int, *arguments: str, connector=None, wait: str | None = "ready", width: int = 1100,
             height: int = 760):
        """The window on ``port``; waits until the model is in the state ``wait``."""
        def starter(argv):
            self.opened.append(list(argv))
            return self.can_open
        made = AssistantWindow(["--port", str(port), *arguments],
                               connector=connector if connector is not None else self.device.connector(),
                               starter=starter)
        self.show(made, width, height)
        if wait is not None:
            self.until(lambda: made.model_state() == wait, f"the model is {wait}", made)
            self.until(lambda: made.allowance is not None, "the access was read", made)
        return made

    def until(self, condition, what: str = "", made=None, timeout: float = 15.0) -> None:
        if not testing.wait_until(condition, timeout):
            state = f" (the model: {made.model_state()}, {made.status})" if made is not None else ""
            self.fail(f"waited {timeout} s in vain: {what}{state}")
        testing.process()                   # what the change made the window do next (a block is shown, laid out)

    def ask(self, made, text: str, *, wait: bool = True) -> None:
        """Type a message and send it; with ``wait``, until the answer has ended."""
        made.composer.setPlainText(text)
        testing.key(made.composer, Qt.Key.Key_Return)
        if wait:
            self.idle(made)

    def idle(self, made) -> None:
        self.until(lambda: not made.busy and not made.worker.busy("answer"), "the answer ended", made)
        testing.process()

    def blocks(self, made, kind=None) -> list:
        found = made.thread.blocks()
        return [block for block in found if isinstance(block, kind)] if kind else found

    def receipts(self, made) -> list:
        return self.blocks(made, window.Receipt)

    def shot(self, made, name: str) -> None:
        if SHOTS:
            testing.grab(made, Path(SHOTS) / f"assistant-{name}.png")

    def settle(self, seconds: float = 0.3) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            testing.process(10)
