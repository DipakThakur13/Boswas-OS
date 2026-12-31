"""Boswas AI's window without its widgets: the engine it uses, the model's server, one conversation, the words.
No Qt.

    options()        ``--port`` and ``--model`` of the command line
    load()           boswas-cli's assistant and connector, or Missing with what the person can do about it
    Line             the line to the model's server: 127.0.0.1 and nowhere else, and ``hang_up()`` for Stop
    Model            the model's server: the one on the port, or one started for this window and stopped with it
    Conversation     one conversation: a question answered, a change allowed or not, an answer stopped
    allowance()      what the assistant may do now, in words and tool by tool
    context_text()   what the assistant is told, as the text the window shows
    with_output()    the person's message with what a small terminal printed
    receipt(), model_words(), setup_steps()    the words of the window

Nothing here decides what the assistant may do. The person's choice and the device's policy are read by
``boswas_cli.agents``, every tool call is made, checked and recorded by ``boswas_cli.mcp.Connector``, and the
conversation is ``boswas_cli.assistant.Assistant``, the one ``boswas ai chat`` runs. What is here stands between
that engine and a window: its callbacks arrive on worker threads and are handed on, a call's outcome is put into
one word for a receipt, and the server is started through ``boswas_cli.assistant.start_server`` and ended again.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import socket
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace

from . import jobs

HOST = "127.0.0.1"
DEFAULT_PORT = 8080                     # boswas_cli.ai.DEFAULT_PORT (the tests hold the two together)
SETTINGS = ["/usr/bin/boswas-control-center", "--page", "ai-agents"]
STOP_SECONDS = 10                       # a server that was told to end is given this long, as `boswas ai chat` gives
RECORD_TAIL = 64 * 1024                 # of the person's record of calls, what is read to find one call's outcome

NOT_INSTALLED = ("Boswas AI's engine is not installed. This window needs the package boswas-cli (the boswas "
                 "command): install it, then open Boswas AI again.")
TOO_OLD = ("The installed boswas-cli is older than this window. Update Boswas OS, then open Boswas AI again.")
ON_THIS_COMPUTER = ("Boswas AI runs on this computer: nothing you type and nothing it reads leaves it. This "
                    "conversation is kept only until the window closes.")
LEVEL_NAMES = {"off": "Off", "read": "Read", "interact": "Interact", "admin": "Admin"}


_PORT = re.compile(r"^[0-9]{4,5}$")
_MODEL = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def options(arguments: list[str]) -> tuple[int, str | None]:
    """``--port N`` and ``--model NAME`` of a start: (the port, the model or None). ValueError says what is wrong
    with anything else."""
    port, model, rest = DEFAULT_PORT, None, [str(argument) for argument in arguments]
    while rest:
        word = rest.pop(0)
        name, equals, value = word.partition("=")
        if name not in ("--port", "--model"):
            raise ValueError(f"unknown option {word[:60]!r}" if word.startswith("-") else
                             f"unexpected argument {word[:60]!r}")
        if not equals:
            if not rest:
                raise ValueError(f"{name} needs a value")
            value = rest.pop(0)
        if name == "--port":
            if not _PORT.match(value) or not 1024 <= int(value) <= 65535:
                raise ValueError("--port is a number from 1024 to 65535")
            port = int(value)
        else:
            if not _MODEL.match(value):
                raise ValueError("--model is the name of a model, as `boswas ai models` lists it")
            model = value
    return port, model


class Missing(Exception):
    """boswas-cli is not there, or is older than this window. The text is for the person."""


def load() -> SimpleNamespace:
    """The engine: boswas-cli's ``agents``, ``ai``, ``assistant`` and ``mcp``. Missing when it cannot be used."""
    try:
        from boswas_cli import agents, ai, assistant, mcp
    except ImportError as exc:
        raise Missing(NOT_INSTALLED) from exc
    except Exception as exc:                                # noqa: BLE001  an installation that is damaged
        raise Missing(f"{NOT_INSTALLED} (It is there and cannot be read: {type(exc).__name__}.)") from exc
    # What the window is built on and an older boswas-cli does not have.
    if not all(hasattr(assistant.Assistant, name) for name in ("stop", "context")) or not hasattr(assistant, "Stopped"):
        raise Missing(TOO_OLD)
    return SimpleNamespace(agents=agents, ai=ai, assistant=assistant, mcp=mcp)


# --- the line to the model's server -------------------------------------------------------------------------

class Line:
    """How the window asks the model's server: an opener for ``boswas_cli.assistant`` (``opener=``).

    * The address is ``http://127.0.0.1:PORT/...`` or the request is refused here, the proxies of the
      environment are not used, and a redirect is not followed: what is asked cannot leave the computer through
      this line, whatever answers on the port.
    * ``hang_up()``, from another thread, ends the reply that is being read (Stop). The connection is shut, the
      read returns, and the engine sees a server that stopped answering. Until ``resume()`` nothing more is
      asked on this line: a request that was just about to be made when Stop came is not made.
    * A reply that ends before it is complete is an ``OSError`` to the engine, which then says "did not
      answer": a connection that ends in the middle (``http.client`` has exceptions of its own for it, which
      the engine does not expect), and a stream that just ends without its last line (``data: [DONE]``), which
      the engine would take for the whole answer.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sockets: set = set()
        self._calling = threading.local()
        self._held = False
        line = self

        class Connection(http.client.HTTPConnection):
            def connect(self) -> None:
                super().connect()
                line._opened(self.sock)

        class Handler(urllib.request.HTTPHandler):
            def http_open(self, request):
                return self.do_open(Connection, request)

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_arguments, **_more):
                return None

        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({}), Handler, NoRedirect).open

    def __call__(self, request, timeout=None):
        address = urllib.parse.urlsplit(request.full_url)
        if address.scheme != "http" or address.hostname != HOST:
            raise urllib.error.URLError("Boswas AI asks a model on this computer only")
        if self._held:
            raise urllib.error.URLError("the request was stopped")
        sockets = self._calling.sockets = []
        try:
            response = self._open(request) if timeout is None else self._open(request, timeout=timeout)
        except BaseException:
            self._release(sockets)
            raise
        finally:
            self._calling.sockets = None
        return _Reply(response, lambda: self._release(sockets))

    def _opened(self, sock) -> None:
        calling = getattr(self._calling, "sockets", None)
        with self._lock:
            self._sockets.add(sock)
            held = self._held
        if calling is not None:
            calling.append(sock)
        if held:                                            # Stop came while the connection was being made
            self._shut(sock)

    def _release(self, sockets: list) -> None:
        with self._lock:
            self._sockets.difference_update(sockets)

    def open_connections(self) -> int:
        with self._lock:
            return len(self._sockets)

    def hang_up(self) -> None:
        """End every reply that is being read on this line, and ask nothing more until ``resume()``."""
        with self._lock:
            self._held = True
            sockets = list(self._sockets)
        for sock in sockets:
            self._shut(sock)

    def resume(self) -> None:
        """The line may be used again (before the next question is asked)."""
        with self._lock:
            self._held = False

    @staticmethod
    def _shut(sock) -> None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:                                     # it had ended by itself
            pass


class _Reply:
    """A reply of the model's server, as ``boswas_cli.assistant`` reads one: lines, or all of it."""

    def __init__(self, response, release) -> None:
        self._response, self._release = response, release

    def __enter__(self) -> "_Reply":
        return self

    def __exit__(self, *_exc) -> bool:
        self.close()
        return False

    def close(self) -> None:
        try:
            self._response.close()
        except (OSError, http.client.HTTPException):
            pass
        self._release()

    def __iter__(self):
        stream = "text/event-stream" in (self._response.headers.get("Content-Type") or "")
        try:
            for line in self._response:
                yield line                                  # the engine stops reading at `data: [DONE]`
        except http.client.HTTPException as exc:
            raise OSError(f"the connection ended ({type(exc).__name__})") from None
        if stream:                                          # read to its end, and the last line never came
            raise OSError("the reply ended before it was complete")

    def read(self, *size):
        try:
            return self._response.read(*size)
        except http.client.HTTPException as exc:
            raise OSError(f"the connection ended ({type(exc).__name__})") from None


# --- the model's server ---------------------------------------------------------------------------------------

CHECKING, NOTHING, STARTING, LOADING, READY, STOPPED, FAILED, TAKEN, OFFLINE = (
    "checking", "nothing", "starting", "loading", "ready", "stopped", "failed", "taken", "offline")
STATES = (CHECKING, NOTHING, STARTING, LOADING, READY, STOPPED, FAILED, TAKEN, OFFLINE)


@dataclass(frozen=True)
class Status:
    """The model's server as the window shows it."""
    state: str = CHECKING
    model: str = ""                     # the model's name, where one is known
    own: bool = False                   # this window started the server, and ends it
    detail: str = ""                    # why, in the engine's words
    steps: tuple[str, ...] = ()         # NOTHING: what to run in a terminal, as `boswas ai doctor` lists it


class _Cancelled(Exception):
    """The start was taken back: the person stopped the model, or the window closes."""


class _Quiet:
    """Where ``start_server`` writes its line for a terminal: the window shows the state instead."""

    def write(self, _text: str) -> int:
        return 0

    def flush(self) -> None:
        pass


class Model:
    """The model's server for one window.

    ``connect()`` does what ``boswas ai chat`` does when it begins: it uses the server on the port when one
    answers there (waiting for one that is still loading), and otherwise starts ``llama-server`` itself through
    ``boswas_cli.assistant.start_server`` (bound to 127.0.0.1, with a key made for this run). Only a server
    started here is ever ended here: by ``stop()`` when the person says so, by ``shutdown()`` when the window
    closes. ``look()`` is the check in between: a server that ended or no longer answers is OFFLINE.

    ``connect``, ``stop`` and ``look`` wait for programs and the network and belong on a worker thread;
    ``shutdown`` is for the thread that closes the window. ``on_change(status)`` is called on whichever thread
    made the change.
    """

    pace = 1.0                          # how long a second of waiting for the server is (tests make it short)

    def __init__(self, engine: SimpleNamespace, environ, port: int = DEFAULT_PORT, wanted: str | None = None, *,
                 on_change=None) -> None:
        self.engine, self.environ, self.port, self.wanted = engine, environ, port, wanted
        self.base_url = f"http://{HOST}:{port}/v1"
        self.on_change = on_change or (lambda status: None)
        self.status = Status()
        self.key = ""                   # of a server started here; "" for one that was already running
        self.line = Line()              # for looking at the server; a conversation has a line of its own
        self._lock = threading.RLock()
        self._connecting = threading.Lock()
        self._cancel = threading.Event()
        self._process: subprocess.Popen | None = None
        self._stopping = False          # stop() is ending the server: what look() sees then is not "offline"
        self._closed = False

    # --- what the window asks for ---

    def connect(self) -> Status:
        """Find the server or start one; the status afterwards."""
        with self._connecting:
            if self._closed:
                return self.status
            self._cancel.clear()
            ai, assistant = self.engine.ai, self.engine.assistant
            self._set(Status(CHECKING))
            try:
                model = assistant.served(self.base_url, opener=self.line)
            except ai.AIError as exc:                       # the server of another conversation: it takes its key
                return self._set(Status(TAKEN, detail=str(exc)))
            if model is None:
                return self._start()
            if model == "":                                 # `boswas ai serve`, started a moment ago
                self._set(Status(LOADING))
                try:
                    model = assistant.wait_for(self.base_url, opener=self.line, sleep=self._sleep)
                except _Cancelled:
                    return self._set(Status(STOPPED))
                except ai.AIError as exc:
                    return self._set(Status(FAILED, detail=str(exc)))
            if self.wanted and model != self.wanted:
                return self._set(Status(FAILED, model=model, detail=(
                    f"A server on port {self.port} already serves {model}, not {self.wanted}: stop it, or choose "
                    "another --port.")))
            self.key = ""
            return self._set(Status(READY, model=model))

    def stop(self) -> Status:
        """The person stops the model this window started (or a start that is under way)."""
        self._stopping = True
        try:
            self._cancel.set()
            self._end_process()
            with self._lock:
                if self.status.own and self.status.state in (STARTING, READY):
                    self._set(Status(STOPPED, model=self.status.model, own=True))
        finally:
            self._stopping = False
        return self.status

    def shutdown(self) -> None:
        """The window closes: nothing is started any more, and the server started here is ended."""
        self._closed = True
        self._cancel.set()
        self._end_process()

    def look(self) -> Status:
        """Whether the server that was there still is. Changes the status only where it was READY, LOADING or
        OFFLINE and nothing else is being done to it."""
        seen = self.status
        if self._closed or self._stopping or seen.state not in (READY, LOADING, OFFLINE) or self._connecting.locked():
            return seen
        if seen.own:
            if seen.state != READY:
                return seen                                 # one that ended is started again by the person
            process = self._process
            if process is not None and process.poll() is None:
                return seen
            code = process.returncode if process is not None else "?"
            self._end_process()
            return self._set_after(seen, Status(OFFLINE, model=seen.model, own=True, detail=(
                f"The model's server ended (exit {code}); its own messages are in {self.log_path()}")))
        try:
            model = self.engine.assistant.served(self.base_url, opener=self.line)
        except self.engine.ai.AIError as exc:
            return self._set_after(seen, Status(TAKEN, detail=str(exc)))
        if model is None:
            return self._set_after(seen, Status(OFFLINE, model=seen.model, detail=(
                f"No server answers at {self.base_url} any more. Start it again (boswas ai serve), or let this "
                "window start one.")))
        if model == "":
            return self._set_after(seen, Status(LOADING, model=seen.model))
        if self.wanted and model != self.wanted:
            return seen
        return seen if (seen.state, seen.model) == (READY, model) else self._set_after(seen, Status(READY, model=model))

    def log_path(self) -> str:
        return os.path.join(self.engine.ai.data_dir(self.environ), "assistant-server.log")

    def running(self) -> bool:
        """Whether a server started here is running now."""
        process = self._process
        return process is not None and process.poll() is None

    # --- inside ---

    def _start(self) -> Status:
        ai, assistant = self.engine.ai, self.engine.assistant
        name = assistant.pick_model(self.environ, self.wanted)
        try:
            ai.serve_argv(self.environ, name, port=self.port)       # says what is missing, in `boswas ai`'s words
        except ai.AIError as exc:
            return self._set(Status(NOTHING, detail=str(exc), steps=setup_steps(ai.doctor(self.environ))))
        self._set(Status(STARTING, model=name or "", own=True))
        try:
            _process, key = assistant.start_server(self.environ, self.wanted, self.port, popen=self._popen,
                                                   opener=self.line, sleep=self._sleep, log=_Quiet())
        except _Cancelled:
            self._end_process()
            return self._set(Status(STOPPED, model=name or "", own=True))
        except ai.AIError as exc:
            self._end_process()
            if self._cancel.is_set():
                return self._set(Status(STOPPED, model=name or "", own=True))
            return self._set(Status(FAILED, model=name or "", own=True, detail=str(exc)))
        self.key = key
        try:
            model = assistant.served(self.base_url, key=key, opener=self.line) or name or ""
        except ai.AIError:
            model = name or ""
        return self._set(Status(READY, model=model, own=True))

    def _popen(self, argv, **options):
        """``subprocess.Popen`` for ``start_server``, which keeps the process to itself while it waits: the
        window has to be able to end it in that time too."""
        with self._lock:
            if self._cancel.is_set():
                raise _Cancelled()
            self._process = subprocess.Popen(argv, **options)
            return self._process

    def _sleep(self, seconds: float) -> None:
        if self._cancel.wait(seconds * self.pace):
            raise _Cancelled()

    def _end_process(self) -> None:
        with self._lock:
            process, self._process = self._process, None
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=STOP_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=STOP_SECONDS)
        self.key = ""

    def _set(self, status: Status) -> Status:
        with self._lock:
            changed = status != self.status
            self.status = status
        if changed:
            self.on_change(status)
        return status

    def _set_after(self, seen: Status, status: Status) -> Status:
        """``status``, unless something else changed the status since ``seen`` was read."""
        with self._lock:
            if self.status is not seen or self._stopping or self._closed:
                return self.status
            self.status = status
        self.on_change(status)
        return status


def setup_steps(doctor: dict) -> tuple[str, ...]:
    """What to run before Boswas AI can answer: the steps of ``boswas ai doctor``, in its words,
    without its last one (to start the conversation in the terminal: the window is that conversation)."""
    return tuple(step for step in doctor.get("next", ()) if not step.startswith("boswas ai chat"))


NAME_SHOWN = 40                         # of a model's name in a title; a server may call its model anything


def model_words(status: Status, port: int = DEFAULT_PORT) -> dict:
    """The model's status in words: ``kind`` (a status symbol), ``title``, ``detail``, and ``action``, the one
    thing the person can do about it here ("setup", "start", "stop" or "")."""
    name = status.model or "A local model"
    whole = ""
    if "/" in name or len(name) > NAME_SHOWN:           # a server without an alias names its model by its file
        whole = f" The model, as its server names it: {name}"
        name = name.rstrip("/").rsplit("/", 1)[-1]
        name = name if len(name) <= NAME_SHOWN else name[:NAME_SHOWN - 1] + "\u2026"
    if status.state == CHECKING:
        return {"kind": "busy", "title": "Looking for the model\u2026", "detail": "", "action": "", "label": ""}
    if status.state == NOTHING:
        return {"kind": "attention", "title": "Boswas AI is not set up on this computer yet",
                "detail": status.detail, "action": "setup", "label": "Set it up"}
    if status.state == STARTING:
        return {"kind": "busy", "title": f"Starting {name}\u2026", "detail": "The first answer takes a moment.",
                "action": "stop", "label": "Stop the model"}
    if status.state == LOADING:
        return {"kind": "busy", "title": "The model's server is still loading\u2026",
                "detail": f"A server on port {port} was started a moment ago.", "action": "", "label": ""}
    if status.state == READY and status.own:
        return {"kind": "success", "title": f"{name} is running",
                "detail": "Started by this window; it stops when the window closes.",
                "action": "stop", "label": "Stop the model"}
    if status.state == READY:
        return {"kind": "success", "title": f"{name} is running",
                "detail": f"On a server that was already running on port {port} (boswas ai serve). This window "
                          f"leaves it running.{whole}", "action": "", "label": ""}
    if status.state == STOPPED:
        return {"kind": "neutral", "title": "The model is stopped", "detail": "Start it to ask again.",
                "action": "start", "label": "Start the model"}
    if status.state == TAKEN:
        return {"kind": "warning", "title": "The model is in use by another conversation",
                "detail": status.detail, "action": "start", "label": "Check again"}
    if status.state == OFFLINE:
        return {"kind": "danger", "title": "The model is offline", "detail": status.detail, "action": "start",
                "label": "Start it again" if status.own else "Check again"}
    return {"kind": "danger", "title": "The model could not be started", "detail": status.detail,
            "action": "start", "label": "Try again"}


# --- what the assistant may do --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Tool:
    name: str
    level: str                          # read, interact or admin: the access it needs
    description: str                    # as the model is told
    offered: bool                       # the assistant is offered it now
    why: str                            # in words: allowed and how, or what it would need


@dataclass(frozen=True)
class Allowance:
    """What the assistant may do now: the person's choice within the device's policy, as the connector has it."""
    level: str
    title: str                          # "AI agent access: Read"
    lines: tuple[str, ...]              # its end, the policy's limit, a policy file that is not followed
    sentence: str                       # what that means for the assistant (boswas_cli.assistant.access_line)
    tools: tuple[Tool, ...]


def when(until: str) -> str:
    """An end time of the person's choice in their own time, as ``boswas agents`` prints it."""
    try:
        return datetime.fromisoformat(until).astimezone().strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError):
        return until


def allowance(engine: SimpleNamespace, connector) -> Allowance:
    """Read the person's access again and say what it offers the assistant, in the words ``boswas agents`` uses."""
    agents, mcp = engine.agents, engine.mcp
    access = agents.access(connector.environ, connector.policy_path)
    lines = []
    if access.ended:
        lines.append(f"Your choice ended at {when(access.until)}: choose again to turn AI agents on.")
    elif access.until and access.level != "off":
        lines.append(f"Until {when(access.until)}; then off.")
    if access.level != access.chosen:
        lines.append(f"You chose {access.chosen}; this device's policy allows at most {access.allowed}.")
    if access.problem:
        lines.append(f"The device's policy is not followed as written: {access.problem}.")
    offered = {tool["name"] for tool in connector.tools()}
    tools = []
    for name, (level, description, _schema) in mcp.TOOLS.items():
        if name in offered:
            why = {"read": "Allowed: it looks, and starts or changes nothing.",
                   "interact": "Allowed: it opens this on your desktop.",
                   "admin": "Allowed one change at a time: you are asked here first, then for the administrator's "
                            "password."}[level]
        elif access.level == "off":
            why = "Not offered: AI agent access is off."
        elif not access.at_least(level):
            limited = agents.LEVELS.index(access.allowed) < agents.LEVELS.index(level)
            why = f"Not offered: it needs {level} access" + (", which this device's policy does not allow."
                                                              if limited else ".")
        else:
            why = "Not offered: this device's policy has commands as root off."
        tools.append(Tool(name, level, description, name in offered, why))
    return Allowance(access.level, f"AI agent access: {LEVEL_NAMES.get(access.level, access.level)}", tuple(lines),
                     engine.assistant.access_line(connector.environ, connector.policy_path), tuple(tools))


# --- a tool call's receipt --------------------------------------------------------------------------------------

# kind: (the status symbol, the word)
RECEIPTS = {
    "running": ("busy", "Running"),
    "asking": ("attention", "Waiting for you"),
    "ok": ("success", "Done"),
    "refused": ("warning", "Refused"),
    "failed": ("danger", "Failed"),
    "unknown": ("danger", "Refused or failed"),
    "stopped": ("neutral", "Stopped"),
    "ran": ("warning", "Ran to its end"),
    "runs": ("danger", "Still runs"),
    "not-called": ("neutral", "Not called"),
    "said-no": ("neutral", "Not allowed"),
    "not-asked": ("neutral", "Not run"),
}
LEVEL_WORDS = {"read": "Looks at this computer (read access).",
               "interact": "Opens something on your desktop (interact access).",
               "admin": "Changes the system (admin access)."}
ASKING = ("Boswas AI wants to change the system. Nothing runs unless you allow it here, and then the desktop asks "
          "for the administrator's password.")


def receipt(call: dict) -> dict:
    """A call as its receipt shows it: ``symbol`` and ``word`` (RECEIPTS), ``line`` (the call as the engine words
    it), ``about`` (what kind of call it is, and how it was approved), ``text`` (the outcome in the connector's own
    words, or the engine's for a call that was not made) and ``final``."""
    kind = call.get("kind") or "running"
    symbol, word = RECEIPTS.get(kind, RECEIPTS["unknown"])
    line = call.get("shown") or f"{call.get('tool')} {json.dumps(call.get('arguments'), ensure_ascii=False)}"
    about = LEVEL_WORDS.get(call.get("level") or "", "")
    if call.get("approval") == "asked":
        about += " You allowed it here; the administrator's password is the desktop's to ask for."
    elif call.get("approval") == "plan":
        about += " A step of the plan you approved: not asked again."
    elif call.get("approval") == "own":
        about += " It shows or ends the plan: nothing is asked for it."
    text = call.get("text") or ""
    if kind == "not-called":
        about = "The model asked for a call that cannot be made, and was told so. Nothing ran."
    elif kind == "said-no":
        text = "You did not allow it. Nothing ran."
    elif kind == "not-asked":
        text = "Stopped before you answered. Nothing ran."
    return {"kind": kind, "symbol": symbol, "word": word, "line": line, "about": about, "text": text,
            "final": kind not in ("running", "asking")}


def plan_text(call: dict) -> str:
    """What a change would do beyond its line: the steps of a plan and how long it holds, and the reason the
    model gives (the model's words, shown as such)."""
    tool, arguments = call.get("tool"), call.get("arguments")
    if not isinstance(arguments, dict):
        return ""
    lines = []
    if tool == "approve_plan":
        steps = [step for step in arguments.get("steps") or [] if isinstance(step, dict)]
        lines.append("The plan, step by step:")
        lines += [f"  {number}. " + " ".join([str(step.get("operation")), *map(str, step.get("arguments") or [])])
                  for number, step in enumerate(steps, 1)]
        lines.append("One password for all of it; each step then runs once, within at most "
                     f"{arguments.get('minutes', 30)} minutes.")
    if tool in ("approve_plan", "run_root_command") and str(arguments.get("reason") or "").strip():
        lines.append(f"The reason Boswas AI gives: {str(arguments['reason']).strip()}")
    return "\n".join(lines)


# --- one conversation -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Answer:
    said: str                           # the model's words
    cautions: tuple[str, ...]           # the engine's notices on commands in them (boswas_cli.assistant.cautions)
    note: str                           # the notices as the terminal prints them (caution_note)


class Conversation:
    """One conversation with the assistant, for a window: ``boswas_cli.assistant.Assistant`` and what a window
    needs around it.

    ``listener.text(text)``, ``listener.call(call)`` and ``listener.approval(call)`` are called on the thread
    that answers. A call is the engine's own telling (``Assistant.on_call``) with ``level``, ``kind`` (see
    RECEIPTS) and, for a change, ``approval``: "asked", "plan" (a step of the plan the person approved) or "own".
    After ``approval`` the answer waits until ``decide(True or False)``; nothing is allowed for good.

    ``ask`` runs on a worker thread. ``begin``, ``decide`` and ``stop`` are for the thread of the window.
    """

    def __init__(self, engine: SimpleNamespace, connector, model: Model, listener, parser=None) -> None:
        self.engine, self.connector, self.model, self.listener = engine, connector, model, listener
        self.line = Line()
        self._stopping = False
        self._decided = threading.Event()
        self._decision = False
        self._asked = False
        self._record: str | None = None
        self.assistant = engine.assistant.Assistant(
            model.base_url, model.status.model, connector, ask_person=self._ask_person, on_text=listener.text,
            on_call=self._told, key=model.key, opener=self.line, parser=parser)

    def again(self) -> "Conversation":
        """A new conversation with the same model and access (the parser of the commands is kept)."""
        return Conversation(self.engine, self.connector, self.model, self.listener, self.assistant.parser)

    # --- from the window's thread ---

    def begin(self) -> None:
        """Before a question is handed to ``ask``: a Stop from before no longer counts."""
        self._stopping = False
        self.assistant.stopping.clear()
        self.line.resume()

    def decide(self, allowed: bool) -> None:
        """The person's answer to the change that is asked about."""
        self._decision = bool(allowed)
        self._decided.set()

    def stop(self) -> None:
        """Stop the answer: no further reply and no further call, the call that runs is stopped as the connector
        stops one, the reply that is being read is ended, and a change that waits for an answer is not allowed."""
        self._stopping = True
        self.assistant.stop()
        self.line.hang_up()
        self._decision = False
        self._decided.set()

    def stopping(self) -> bool:
        return self._stopping

    # --- on a worker ---

    def ask(self, question: str) -> Answer:
        """The answer to one message. ``Stopped`` when ``stop()`` ended it, ``AIError`` when the model's server
        failed; the question is forgotten then, as ``boswas ai chat`` forgets one that was interrupted."""
        assistant, module = self.assistant, self.engine.assistant
        assistant.model, assistant.key = self.model.status.model, self.model.key
        try:
            answer = assistant.answer(question)
        except Exception:
            if assistant.turns:
                assistant.turns.pop()
            if self._stopping:                              # whatever ended it, it was the Stop
                raise module.Stopped("stopped") from None
            raise
        note = module.caution_note(assistant.cautions)
        said = answer[:len(answer) - len(note)] if note and answer.endswith(note) else answer
        return Answer(said, tuple(assistant.cautions), note)

    def context(self) -> dict:
        """What the next reply would be asked with (``Assistant.context``)."""
        return self.assistant.context()

    def _ask_person(self, shown: str) -> bool:
        self._decision = False
        self._decided.clear()
        if self._stopping:
            return False
        self._asked = True
        self.listener.approval({"shown": shown})
        self._decided.wait()
        return self._decision and not self._stopping

    def _told(self, call: dict) -> None:
        mcp = self.engine.mcp
        tool, outcome = call.get("tool"), call.get("outcome")
        call["level"] = mcp.TOOLS[tool][0] if tool in mcp.TOOLS else ""
        if not outcome:
            self._asked = False
            call["kind"] = "running"
        elif outcome == "not called":
            call["kind"] = "not-called"
        elif outcome == "the person said no":
            call["kind"] = "not-asked" if self._stopping else "said-no"
        elif call.get("stop") == "still runs":
            call["kind"] = "runs"
        elif outcome == "ok":
            call["kind"] = "ran" if call.get("stop") else "ok"
        elif call.get("stop") == "stopped":
            call["kind"] = "stopped"
        else:
            call["kind"] = self._record_kind(str(tool), call.get("text") or "") or "unknown"
        if outcome and call["level"] == "admin" and call["kind"] not in ("not-called", "said-no", "not-asked"):
            arguments = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
            own = tool == "admin_operation" and arguments.get("operation") in self.engine.assistant.PLAN_OWN
            call["approval"] = "asked" if self._asked else "own" if own else "plan"
        self.listener.call(call)

    def _record_kind(self, tool: str, text: str) -> str:
        """Whether a call that did not succeed was "refused" (nothing was started) or "failed" (something was
        started and failed): the connector says which in the person's record of the call, and only there. ""
        where that record cannot be read or is not this call's."""
        mcp = self.engine.mcp
        try:
            if self._record is None:
                self._record = str(self.connector.record_state()["file"])
            with open(self._record, "rb") as handle:
                handle.seek(0, os.SEEK_END)
                handle.seek(max(0, handle.tell() - RECORD_TAIL))
                lines = handle.read().decode("utf-8", errors="replace").splitlines()
        except (OSError, KeyError, TypeError):
            return ""
        first, who = text.split("\n", 1)[0], self.connector.who()
        for line in reversed(lines[-40:]):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict) or record.get("tool") != tool or record.get("client", "") != who:
                continue
            outcome = str(record.get("outcome", ""))
            for kind in ("refused", "failed"):                  # as Connector._record writes it
                if outcome == mcp.redact(f"{kind}: {first}"[:812])[0][:300]:
                    return kind
            return "failed" if outcome.startswith("failed: a fault in the connector") else ""
        return ""


def with_output(engine: SimpleNamespace, question: str, output: jobs.Output) -> str:
    """The person's message with what a small terminal printed: without what looks like a credential and cut to a
    size the model can hold, as the connector and the engine do with a tool's result, and said to be data."""
    output = jobs.Output(engine.mcp.redact(output.command)[0], output.text, output.ended)
    return jobs.message(question, output, redact=engine.mcp._filtered, clip=engine.assistant.clip)


def context_text(context: dict) -> str:
    """What the assistant is told with the next message, as plain text: the instructions and the tools exactly
    as they are sent, then the conversation as the model has it."""
    messages, tools = list(context.get("messages") or []), list(context.get("tools") or [])
    system = messages[0]["content"] if messages and messages[0].get("role") == "system" else ""
    parts = ["THE INSTRUCTIONS", "", system, "", f"THE TOOLS IT IS OFFERED NOW ({len(tools)})", ""]
    parts.append(json.dumps(tools, indent=1, ensure_ascii=False) if tools else
                 "None. With AI agent access off, Boswas AI has no tools and cannot look at this computer.")
    rest = messages[1:] if system else messages
    parts += ["", f"THE CONVERSATION AS THE MODEL HAS IT ({len(rest)} message{'s' if len(rest) != 1 else ''})", ""]
    if not rest:
        parts.append("Nothing yet.")
    for message in rest:
        role, content = message.get("role"), (message.get("content") or "").rstrip("\n")
        if role == "user":
            parts.append(f"You: {content}")
        elif role == "assistant":
            if content:
                parts.append(f"Boswas AI: {content}")
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                parts.append(f"Boswas AI called: {function.get('name')} {function.get('arguments')}")
        else:
            parts.append(f"The result it was given: {content}")
        parts.append("")
    return "\n".join(parts).rstrip("\n") + "\n"
