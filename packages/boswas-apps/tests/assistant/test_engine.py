"""Boswas AI's window without its widgets: the engine found or missing, the line to the model's server, the
server found, started and stopped, what the assistant may do, a conversation, and the words. No Qt.

The model's server is ``fake_llama`` over real HTTP on 127.0.0.1; the engine is boswas-cli's, of this checkout."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import fake_llama
import support
from support import LOADED, agents, ai, assistant, mcp

from boswas_apps.assistant import engine

REPO = support.REPO


class EngineCase(unittest.TestCase):
    """A device for one test, without Qt: private folders for everything the engine reads or writes."""

    root_commands = False

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="assistant-test-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        keys = ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR")
        patched = {}
        for key in keys:
            (self.tmp / key.lower()).mkdir(mode=0o700)
            patched[key] = str(self.tmp / key.lower())
        environment = mock.patch.dict(os.environ, patched)
        environment.start()
        self.addCleanup(environment.stop)
        self.device = support.Device(self.tmp, root_commands=self.root_commands)
        self.servers: list[fake_llama.Server] = []
        self.models: list[engine.Model] = []
        pace = mock.patch.object(engine.Model, "pace", 0.05)
        pace.start()
        self.addCleanup(pace.stop)
        self.addCleanup(self._end)
        self._children = support.children()

    def _end(self) -> None:
        for model in self.models:
            model.shutdown()
        for server in self.servers:
            server.close()

    def server(self, *replies: dict, **options) -> fake_llama.Server:
        self.servers.append(fake_llama.Server(*replies, **options))
        return self.servers[-1]

    def model(self, port: int, wanted: str | None = None) -> engine.Model:
        self.changes: list[engine.Status] = []
        self.models.append(engine.Model(LOADED, self.device.environ, port, wanted, on_change=self.changes.append))
        return self.models[-1]

    def states(self) -> list[str]:
        return [status.state for status in self.changes]


class OptionsTest(unittest.TestCase):
    def test_the_port_and_the_model_of_a_start(self):
        self.assertEqual(engine.options([]), (engine.DEFAULT_PORT, None))
        self.assertEqual(engine.options(["--port", "9001"]), (9001, None))
        self.assertEqual(engine.options(["--port=9001", "--model", "qwen3-4b"]), (9001, "qwen3-4b"))
        self.assertEqual(engine.options(["--model=boswas-ai-4b"]), (engine.DEFAULT_PORT, "boswas-ai-4b"))
        self.assertEqual(engine.DEFAULT_PORT, ai.DEFAULT_PORT, "the window and `boswas ai chat` look at the same port")

    def test_anything_else_is_refused_with_what_is_wrong(self):
        for wrong, said in ((["--port"], "needs a value"), (["--port", "80"], "1024 to 65535"),
                            (["--port", "eighty"], "1024 to 65535"), (["--port", "70000"], "1024 to 65535"),
                            (["--port", "-8080"], "1024 to 65535"), (["--model"], "needs a value"),
                            (["--model", "../x"], "name of a model"), (["--model", "a b"], "name of a model"),
                            (["--model", ""], "name of a model"), (["--frobnicate"], "unknown option"),
                            (["question"], "unexpected argument"), (["--port", "9001", "x"], "unexpected argument")):
            with self.assertRaises(ValueError, msg=wrong) as caught:
                engine.options(wrong)
            self.assertIn(said, str(caught.exception), wrong)


class LoadTest(unittest.TestCase):
    def test_the_engine_is_boswas_clis(self):
        loaded = engine.load()
        self.assertIs(loaded.assistant.Assistant, assistant.Assistant)
        self.assertTrue(Path(loaded.assistant.__file__).is_relative_to(REPO / "packages" / "boswas-cli"),
                        "the tests use the engine of this checkout")

    def test_a_missing_engine_is_said_not_raised_as_an_import_error(self):
        with mock.patch.dict(sys.modules, {"boswas_cli": None}):
            with self.assertRaises(engine.Missing) as caught:
                engine.load()
        self.assertEqual(str(caught.exception), engine.NOT_INSTALLED)
        self.assertIn("boswas-cli", engine.NOT_INSTALLED)

    def test_an_engine_from_before_the_window_is_said_to_be_too_old(self):
        with mock.patch.object(assistant.Assistant, "stop", create=True):
            engine.load()                                   # with everything there, it loads
        stop = assistant.Assistant.stop
        try:
            del assistant.Assistant.stop
            with self.assertRaises(engine.Missing) as caught:
                engine.load()
        finally:
            assistant.Assistant.stop = stop
        self.assertEqual(str(caught.exception), engine.TOO_OLD)

    def test_a_damaged_engine_is_said_too(self):
        broken = mock.MagicMock()
        type(broken).agents = mock.PropertyMock(side_effect=RuntimeError("damaged"))
        with mock.patch.dict(sys.modules, {"boswas_cli": broken}):
            with self.assertRaises(engine.Missing) as caught:
                engine.load()
        self.assertIn("cannot be read", str(caught.exception))


class LineTest(EngineCase):
    def test_it_asks_this_computer_and_nothing_else(self):
        line = engine.Line()
        for address in ("http://example.com/v1/models", "https://127.0.0.1:8080/v1/models", "http://127.0.0.2/x",
                        "http://localhost:8080/v1/models", "file:///etc/passwd", "ftp://127.0.0.1/x"):
            with self.assertRaises(urllib.error.URLError, msg=address) as caught:
                line(urllib.request.Request(address), timeout=2)
            self.assertIn("this computer only", str(caught.exception))

    def test_the_proxies_of_the_environment_are_not_used(self):
        server = self.server()
        with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9",
                                          "all_proxy": "http://127.0.0.1:9", "no_proxy": ""}):
            self.assertEqual(assistant.served(f"http://127.0.0.1:{server.port}/v1", opener=engine.Line()), "qwen3-4b")

    def test_a_redirect_is_not_followed(self):
        asked = []

        class Elsewhere(BaseHTTPRequestHandler):
            def do_GET(self):       # noqa: N802
                asked.append(self.path)
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/elsewhere")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_arguments):
                pass
        server = HTTPServer(("127.0.0.1", 0), Elsewhere)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(5)))
        base = f"http://127.0.0.1:{server.server_port}/v1"
        with self.assertRaises(urllib.error.HTTPError):
            engine.Line()(urllib.request.Request(base + "/models"), timeout=2)
        self.assertEqual(asked, ["/v1/models"], "it went nowhere else")
        self.assertEqual(assistant.served(base, opener=engine.Line()), "", "to the engine: a server that says not yet")

    def test_hanging_up_ends_the_reply_that_is_being_read(self):
        server = self.server({"say": "The firewall is on, and", "stall": True})
        line, shown = engine.Line(), []
        threading.Thread(target=lambda: (server.stalled.wait(10), line.hang_up()), daemon=True).start()
        started = time.monotonic()
        with self.assertRaises(ai.AIError) as caught:
            assistant.complete(f"http://127.0.0.1:{server.port}/v1", "m", [{"role": "user", "content": "q"}], [],
                               on_text=shown.append, opener=line, timeout=60)
        self.assertLess(time.monotonic() - started, 5)
        self.assertIn("did not answer", str(caught.exception))
        self.assertIn("The firewall is on", "".join(shown), "what had come was shown")
        self.assertTrue(server.hung_up.wait(5), "the server saw the client go")
        self.assertEqual(line.open_connections(), 0)
        # A request that was about to be made when Stop came is not made; the next question's is.
        server.add({"say": "Not asked."}, {"say": "Asked."})
        base = f"http://127.0.0.1:{server.port}/v1"
        with self.assertRaisesRegex(ai.AIError, "the request was stopped"):
            assistant.complete(base, "m", [], [], opener=line)
        self.assertEqual(len(server.requests), 1)
        line.resume()
        self.assertEqual(assistant.complete(base, "m", [], [], opener=line)["content"], "Not asked.")
        line.hang_up()                                      # with nothing to end: nothing

    def test_a_reply_the_server_cuts_off_is_a_server_that_did_not_answer(self):
        server = self.server({"say": "Half an ans", "stall": True})
        threading.Thread(target=lambda: (server.stalled.wait(10), server.released.set()), daemon=True).start()
        with self.assertRaises(ai.AIError) as caught:      # and not an exception of http.client
            assistant.complete(f"http://127.0.0.1:{server.port}/v1", "m", [], [], opener=engine.Line(), timeout=60)
        self.assertIn("did not answer", str(caught.exception))

    def test_a_whole_reply_and_a_refusal_pass_as_they_are(self):
        server = self.server({"say": "Use `df -h`."}, {"status": 400, "error": "the request exceeds the context"})
        base, line = f"http://127.0.0.1:{server.port}/v1", engine.Line()
        self.assertEqual(assistant.complete(base, "m", [], [], opener=line)["content"], "Use `df -h`.")
        with self.assertRaisesRegex(ai.AIError, r"refused the request \(400\): the request exceeds the context"):
            assistant.complete(base, "m", [], [], opener=line)
        self.assertEqual(line.open_connections(), 0)


class ModelTest(EngineCase):
    def test_nothing_built_says_what_to_run_in_boswas_ais_own_words(self):
        model = self.model(fake_llama.free_port())
        status = model.connect()
        self.assertEqual(status.state, engine.NOTHING)
        self.assertEqual(status.detail, "llama.cpp is not built yet: boswas ai setup")
        doctor = ai.doctor(self.device.environ)["next"]
        self.assertEqual(list(status.steps), doctor[:-1], "the steps of `boswas ai doctor`, as it prints them")
        self.assertIn("boswas ai setup", status.steps)
        self.assertTrue(any(step.startswith("boswas ai pull ") for step in status.steps))
        self.assertFalse(any(step.startswith("boswas ai chat") for step in status.steps))
        self.assertEqual(support.children(), self._children, "nothing was started: no build, no download")
        self.assertEqual(self.states(), [engine.NOTHING])

    def test_built_without_a_model_says_which_to_pull(self):
        self.device.build()
        status = self.model(fake_llama.free_port()).connect()
        self.assertEqual(status.state, engine.NOTHING)
        self.assertIn("No model yet: boswas ai pull", status.detail)
        self.assertEqual(status.steps[-1].split()[:3], ["boswas", "ai", "pull"])
        self.assertNotIn("boswas ai setup", status.steps, "it is built")
        # A model that was asked for by name and is not downloaded: the same state, with its name.
        self.device.build("qwen3-4b")
        status = self.model(fake_llama.free_port(), "qwen3-8b").connect()
        self.assertEqual((status.state, status.detail),
                         (engine.NOTHING, "qwen3-8b is not downloaded: boswas ai pull qwen3-8b"))

    def test_a_server_that_runs_is_used_and_never_ended(self):
        server = self.server(model="boswas-ai-4b")
        self.device.build("qwen3-4b")                        # it could start one, and does not
        model = self.model(server.port)
        status = model.connect()
        self.assertEqual((status.state, status.model, status.own, model.key), (engine.READY, "boswas-ai-4b", False, ""))
        self.assertEqual(support.children(), self._children)
        model.stop()
        model.shutdown()
        self.assertEqual(assistant.served(model.base_url), "boswas-ai-4b", "it is not this window's to stop")

    def test_a_server_that_is_still_loading_is_waited_for(self):
        server = self.server(loading=True)
        model = self.model(server.port)
        threading.Timer(0.3, server.set_loading, [False]).start()
        status = model.connect()
        self.assertEqual((status.state, status.own), (engine.READY, False))
        self.assertEqual(self.states(), [engine.LOADING, engine.READY])

    def test_another_model_on_the_port_is_not_silently_used(self):
        server = self.server(model="qwen3-4b")
        status = self.model(server.port, "qwen3-8b").connect()
        self.assertEqual(status.state, engine.FAILED)
        self.assertIn(f"A server on port {server.port} already serves qwen3-4b, not qwen3-8b", status.detail)

    def test_the_server_of_another_conversation_is_not_used(self):
        """It takes only the key of the conversation that started it: llama-server answers 401."""
        server = self.server(key="someone-else's")
        self.device.build("qwen3-4b")
        status = self.model(server.port).connect()
        self.assertEqual(status.state, engine.TAKEN)
        self.assertIn("Another Boswas AI conversation has its model on this port", status.detail)
        self.assertEqual(support.children(), self._children, "and no second server was started on that port")

    def test_with_no_server_it_starts_one_and_ends_it_again(self):
        self.device.build("qwen2.5-coder-1.5b", "qwen3-4b", replies=[{"say": "Hello."}])
        model = self.model(fake_llama.free_port())
        status = model.connect()
        self.assertEqual((status.state, status.model, status.own), (engine.READY, "qwen3-4b", True))
        self.assertEqual(self.states(), [engine.STARTING, engine.READY])
        self.assertEqual(self.changes[0].model, "qwen3-4b", "the chat model before the coder, as `boswas ai chat`")
        self.assertGreater(len(model.key), 20)
        self.assertTrue(model.running())
        self.assertEqual(len(support.children()), len(self._children) + 1)
        # It takes requests only with the key made for this run.
        self.assertEqual(assistant.served(model.base_url, key=model.key, opener=model.line), "qwen3-4b")
        with self.assertRaises(ai.AIError):
            assistant.served(model.base_url, opener=model.line)
        reply = assistant.complete(model.base_url, "qwen3-4b", [{"role": "user", "content": "hi"}], [],
                                   key=model.key, opener=engine.Line())
        self.assertEqual(reply["content"], "Hello.")
        self.assertEqual(model.stop().state, engine.STOPPED)
        self.assertFalse(model.running())
        self.assertEqual(support.children(), self._children, "the server it started is gone")
        self.assertIsNone(assistant.served(model.base_url))
        self.assertEqual(model.key, "")
        # And it can be started again.
        self.assertEqual(model.connect().state, engine.READY)
        model.shutdown()
        self.assertEqual(support.children(), self._children)
        self.assertEqual(model.connect().state, engine.READY, "the status stays; after shutdown nothing is started")
        self.assertEqual(support.children(), self._children)

    def test_a_server_that_ends_as_it_starts_is_said_with_the_reason(self):
        self.device.build("qwen3-4b", exit_code=3)
        model = self.model(fake_llama.free_port())
        status = model.connect()
        self.assertEqual((status.state, status.own), (engine.FAILED, True))
        self.assertIn("stopped as it started (exit 3)", status.detail)
        self.assertIn(model.log_path(), status.detail)
        self.assertIn("told to fail as it starts", Path(model.log_path()).read_text())
        self.assertEqual(support.children(), self._children)

    def test_a_start_that_is_under_way_can_be_stopped(self):
        self.device.build("qwen3-4b", loading=600)
        model = self.model(fake_llama.free_port())
        found = []
        thread = threading.Thread(target=lambda: found.append(model.connect()))
        thread.start()
        deadline = time.monotonic() + 10
        while not model.running() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(model.status.state, engine.STARTING)
        started = time.monotonic()
        model.stop()
        thread.join(10)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual((found[0].state, model.status.state), (engine.STOPPED, engine.STOPPED))
        self.assertEqual(support.children(), self._children)

    def test_closing_during_a_start_leaves_no_server(self):
        self.device.build("qwen3-4b", loading=600)
        model = self.model(fake_llama.free_port())
        thread = threading.Thread(target=model.connect)
        thread.start()
        time.sleep(0.05)                                    # somewhere in the start: before or after the process
        model.shutdown()
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertFalse(model.running())
        self.assertEqual(support.children(), self._children)

    def test_a_server_that_was_there_and_is_gone_is_offline(self):
        server = self.server()
        model = self.model(server.port)
        self.assertEqual(model.connect().state, engine.READY)
        self.assertIs(model.look(), model.status, "still there: nothing changes")
        server.close()
        status = model.look()
        self.assertEqual((status.state, status.model), (engine.OFFLINE, "qwen3-4b"))
        self.assertIn("No server answers", status.detail)
        again = self.server(model="qwen3-4b", port=server.port)   # the person starts `boswas ai serve` again
        self.assertEqual(model.look().state, engine.READY)
        again.set_loading(True)
        self.assertEqual(model.look().state, engine.LOADING)
        again.set_loading(False)
        self.assertEqual(model.look().state, engine.READY)

    def test_its_own_server_ending_is_offline_with_the_code(self):
        self.device.build("qwen3-4b")
        model = self.model(fake_llama.free_port())
        model.connect()
        model._process.kill()
        model._process.wait(10)
        status = model.look()
        self.assertEqual((status.state, status.own), (engine.OFFLINE, True))
        self.assertIn("The model's server ended (exit -9)", status.detail)
        self.assertIs(model.look(), status, "it is the person who starts it again")
        self.assertEqual(model.connect().state, engine.READY)

    def test_every_state_has_its_words_and_one_thing_to_do(self):
        for state in engine.STATES:
            for own in (False, True):
                words = engine.model_words(engine.Status(state, model="qwen3-4b", own=own, detail="why"), 8080)
                self.assertTrue(words["title"], state)
                self.assertIn(words["kind"], ("busy", "attention", "success", "neutral", "warning", "danger"))
                self.assertIn(words["action"], ("", "terminal", "start", "stop"))
                self.assertEqual(bool(words["action"]), bool(words["label"]), state)
        ready = engine.model_words(engine.Status(engine.READY, model="qwen3-4b"), 8080)
        self.assertEqual((ready["title"], ready["action"]), ("qwen3-4b is running", ""), "not its own: no Stop")
        own = engine.model_words(engine.Status(engine.READY, model="qwen3-4b", own=True), 8080)
        self.assertEqual((own["action"], own["label"]), ("stop", "Stop the model"))
        self.assertEqual(engine.model_words(engine.Status(engine.NOTHING), 8080)["action"], "terminal")
        # A server without an alias names its model by its file: the title stays short, the detail has all of it.
        path = "/srv/models/" + "a-very-long-name-of-a-model-file-without-any-space-" * 2 + "Q4_K_M.gguf"
        long = engine.model_words(engine.Status(engine.READY, model=path), 8080)
        self.assertEqual(long["title"], "a-very-long-name-of-a-model-file-withou\u2026 is running")
        self.assertTrue(long["detail"].endswith(f"The model, as its server names it: {path}"))
        offline = engine.model_words(engine.Status(engine.OFFLINE, detail="gone"), 8080)
        self.assertEqual((offline["title"], offline["detail"]), ("The model is offline", "gone"))


class AllowanceTest(EngineCase):
    root_commands = True

    def allowance(self) -> engine.Allowance:
        return engine.allowance(LOADED, self.device.connector())

    def offered(self, allowance: engine.Allowance) -> list[str]:
        return [tool.name for tool in allowance.tools if tool.offered]

    def test_each_level_in_the_words_of_boswas_agents(self):
        off = self.allowance()
        self.assertEqual((off.level, off.title, off.lines), ("off", "AI agent access: Off", ()))
        self.assertEqual(off.sentence, assistant.access_line(self.device.environ, str(self.device.policy)))
        self.assertEqual(self.offered(off), [])
        self.assertEqual([tool.name for tool in off.tools], list(mcp.TOOLS), "every tool is listed, offered or not")
        self.assertTrue(all(tool.why == "Not offered: AI agent access is off." for tool in off.tools))
        for level in ("read", "interact", "admin"):
            self.device.choose(level)
            found = self.allowance()
            self.assertEqual(found.title, f"AI agent access: {level.capitalize()}")
            self.assertEqual(self.offered(found), [tool["name"] for tool in self.device.connector().tools()])
            self.assertEqual(found.sentence, assistant.access_line(self.device.environ, str(self.device.policy)))
        by_name = {tool.name: tool for tool in found.tools}
        self.assertIn("asked here first, then for the administrator's password", by_name["admin_operation"].why)
        self.assertEqual(by_name["read_log"].description, mcp.TOOLS["read_log"][1], "as the model is told")
        self.device.choose("read")
        by_name = {tool.name: tool for tool in self.allowance().tools}
        self.assertEqual(by_name["open_settings"].why, "Not offered: it needs interact access.")
        self.assertEqual(by_name["admin_operation"].why, "Not offered: it needs admin access.")

    def test_a_choice_that_ends_and_one_that_has_ended(self):
        self.device.choose("read", seconds=3600)
        found = self.allowance()
        until = agents.access(self.device.environ, str(self.device.policy)).until
        self.assertEqual(found.lines, (f"Until {engine.when(until)}; then off.",))
        self.assertRegex(found.lines[0], r"^Until \d{4}-\d\d-\d\d \d\d:\d\d; then off\.$")
        self.device.choose("admin", seconds=60, now=time.time() - 3600)
        ended = self.allowance()
        self.assertEqual((ended.level, ended.title), ("off", "AI agent access: Off"))
        self.assertRegex(ended.lines[0], r"^Your choice ended at \d{4}-\d\d-\d\d \d\d:\d\d: choose again to turn AI "
                                         r"agents on\.$")
        self.assertEqual(self.offered(ended), [])
        self.assertEqual(engine.when("not a time"), "not a time")

    def test_the_devices_policy_limits_and_says_so(self):
        self.device.choose("admin")
        self.device.policy.write_text('AGENTS="read"\n')
        found = self.allowance()
        self.assertEqual(found.title, "AI agent access: Read")
        self.assertEqual(found.lines, ("You chose admin; this device's policy allows at most read.",))
        by_name = {tool.name: tool for tool in found.tools}
        self.assertEqual(by_name["admin_operation"].why,
                         "Not offered: it needs admin access, which this device's policy does not allow.")
        self.device.policy.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        by_name = {tool.name: tool for tool in self.allowance().tools}
        self.assertTrue(by_name["admin_operation"].offered)
        self.assertEqual((by_name["run_root_command"].offered, by_name["run_root_command"].why),
                         (False, "Not offered: this device's policy has commands as root off."))
        self.device.policy.write_text("AGENTS='allow'\n")    # not KEY="value": a policy that allows nothing
        broken = self.allowance()
        self.assertEqual(broken.level, "off")
        self.assertTrue(any("is not followed as written" in line for line in broken.lines), broken.lines)


class ConversationTest(EngineCase):
    """One conversation as the window holds it; the listener is the test's."""

    def setUp(self) -> None:
        super().setUp()
        self.texts: list[str] = []
        self.calls: list[dict] = []
        self.asked: list[dict] = []
        self.decision: bool | None = True
        self.talk: engine.Conversation | None = None

    def text(self, text: str) -> None:
        self.texts.append(text)

    def call(self, call: dict) -> None:
        self.calls.append(call)

    def approval(self, call: dict) -> None:
        self.asked.append(call)
        if self.decision is not None:
            self.talk.decide(self.decision)

    def conversation(self, *replies: dict, connector=None) -> engine.Conversation:
        server = self.server(*replies)
        model = self.model(server.port)
        self.assertEqual(model.connect().state, engine.READY)
        self.fake = server
        self.talk = engine.Conversation(LOADED, connector or self.device.connector(), model, self)
        return self.talk

    def test_an_answer_and_the_engines_notice_apart_from_it(self):
        talk = self.conversation({"say": "Reload the firewall:\n```\nsudo nft flush ruleset\n```"},
                                 {"say": "It lists them."})
        talk.begin()
        answer = talk.ask("how do I reload the firewall?")
        self.assertEqual(answer.said, "Reload the firewall:\n```\nsudo nft flush ruleset\n```")
        self.assertEqual(len(answer.cautions), 1)
        self.assertEqual(answer.note, assistant.caution_note(list(answer.cautions)), "as the terminal prints it")
        self.assertIn("[Boswas OS] Read this before you run it:", answer.note)
        self.assertEqual("".join(self.texts), answer.said + answer.note, "and it came with the answer, as there")
        plain = talk.ask("and `sudo nft list ruleset`?")
        self.assertEqual((plain.said, plain.cautions, plain.note), ("It lists them.", (), ""))
        self.assertEqual(self.fake.requests[0]["model"], "qwen3-4b")

    def test_a_call_gets_its_kind_from_the_engine_and_the_connectors_record(self):
        self.device.choose("admin")
        self.device.answer = (0, "a line\n", "")
        talk = self.conversation({"call": {"name": "read_log", "arguments": {"lines": 1}}}, {"say": "ok"})
        talk.begin()
        talk.ask("the log?")
        self.assertEqual([(call["kind"], call["level"]) for call in self.calls], [("running", "read"), ("ok", "read")])
        self.assertNotIn("approval", self.calls[-1])

        def kind_of(reply: dict, answer: tuple[int, str, str]) -> dict:
            self.calls.clear()
            self.device.answer = answer
            self.fake.add(reply, {"say": "ok"})
            talk.ask("go on")
            return self.calls[-1]
        clean = {"call": {"name": "admin_operation", "arguments": {"operation": "apt-clean"}}}
        # Something was started and failed; nothing was started (two refusals); a call the model got wrong.
        failed = kind_of(clean, (100, '{"ok": false}', "E: broken"))
        self.assertEqual((failed["kind"], failed["approval"]), ("failed", "asked"))
        self.assertIn("ended with code 100", failed["text"])
        self.assertEqual(self.device.records()[-1]["outcome"], "failed: The operation ended with code 100.")
        self.assertEqual(kind_of(clean, (126, "", ""))["kind"], "refused")
        self.assertEqual(kind_of(clean, (127, "", ""))["kind"], "refused")
        self.assertIn("this account may not authorise it", self.calls[-1]["text"])
        secret = kind_of({"call": {"name": "admin_operation", "arguments": {"operation": "recovery-key-show"}}},
                         (0, "", ""))
        self.assertEqual(secret["kind"], "refused")
        self.assertIn("hands over or takes a secret", secret["text"])
        wrong = kind_of({"call": {"name": "read_log", "arguments": {"lines": "many"}}}, (0, "", ""))
        self.assertEqual((wrong["kind"], wrong["text"]), ("not-called", "read_log: lines is integer."))
        # A message with something the record leaves out is still matched to its record.
        mail = kind_of({"call": {"name": "read_log", "arguments": {}}}, (1, "", "mail root@example.org failed"))
        self.assertEqual(mail["kind"], "failed")
        self.assertIn("[an address was left out]", self.device.records()[-1]["outcome"])
        # Where the record cannot be read, it is neither word: the engine's "refused or failed".
        Path(mcp._calls_file(self.device.environ)).unlink()
        with mock.patch.object(mcp.Connector, "_record"):
            self.assertEqual(kind_of(clean, (126, "", ""))["kind"], "unknown")

    def test_the_record_of_another_agent_is_not_taken_for_this_calls(self):
        self.device.choose("read")
        self.device.answer = (1, "", "boom")
        talk = self.conversation({"call": {"name": "read_log", "arguments": {}}}, {"say": "ok"})
        other = mcp.Connector(self.device.environ, run=self.device.run_program, policy_path=str(self.device.policy))
        record = mcp.Connector._record

        def then_another(connector, *arguments):
            record(connector, *arguments)                   # this call's, then one of another agent's for the tool
            if connector is not other:
                other._record("read_log", {}, "refused: something else", 0.1)
        with mock.patch.object(mcp.Connector, "_record", then_another):
            talk.begin()
            talk.ask("the log?")
        self.assertEqual(self.calls[-1]["kind"], "failed", "its own record, not the newer line of the other")

    def test_a_change_waits_for_the_persons_answer_each_time(self):
        self.device.choose("admin")
        self.device.answer = (0, '{"type": "result", "ok": true}', "")
        install = {"call": {"name": "admin_operation",
                            "arguments": {"operation": "apt-install", "arguments": ["htop"]}}}
        talk = self.conversation(install, {"say": "Installed."}, install, {"say": "Not installed."})
        talk.begin()
        self.assertEqual(talk.ask("install htop").said, "Installed.")
        self.assertEqual(self.asked, [{"shown": "admin_operation apt-install htop"}])
        self.assertEqual(self.device.started, [[mcp.PKEXEC, mcp.SYSOPS, "apt-install", "htop"]],
                         "through pkexec: the password dialog is the desktop's")
        self.assertEqual((self.calls[-1]["kind"], self.calls[-1]["approval"]), ("ok", "asked"))
        self.decision = False
        talk.begin()
        self.assertEqual(talk.ask("again").said, "Not installed.")
        self.assertEqual(len(self.asked), 2, "an answer holds for one call")
        self.assertEqual(len(self.device.started), 1)
        self.assertEqual(self.calls[-1]["kind"], "said-no")
        self.assertEqual(self.fake.requests[-1]["messages"][-1]["content"],
                         "The operation did not run: the person said no.")

    def test_the_steps_of_an_approved_plan_are_marked_as_such(self):
        self.device.choose("admin")
        self.device.answer = (0, '{"type": "result", "ok": true}', "")
        plan = {"steps": [{"operation": "apt-refresh"}, {"operation": "apt-install", "arguments": ["git"]}],
                "reason": "development tools", "minutes": 10}
        talk = self.conversation({"call": {"name": "approve_plan", "arguments": plan}},
                                 {"call": {"name": "admin_operation", "arguments": {"operation": "apt-refresh"}}},
                                 {"call": {"name": "admin_operation", "arguments": {"operation": "plan-status"}}},
                                 {"call": {"name": "admin_operation", "arguments": {"operation": "apt-clean"}}},
                                 {"say": "Done."})
        talk.begin()
        talk.ask("set up git")
        ended = [call for call in self.calls if call["outcome"]]
        self.assertEqual([call["approval"] for call in ended], ["asked", "plan", "own", "asked"])
        self.assertEqual([one["shown"] for one in self.asked],
                         ["approve a plan: apt-refresh; apt-install git", "admin_operation apt-clean"])
        text = engine.plan_text(ended[0])
        self.assertIn("  1. apt-refresh\n  2. apt-install git\n", text)
        self.assertIn("within at most 10 minutes", text)
        self.assertIn("The reason Boswas AI gives: development tools", text)
        self.assertEqual(engine.plan_text(ended[1]), "")
        self.assertIn("A step of the plan you approved: not asked again.", engine.receipt(ended[1])["about"])
        self.assertIn("nothing is asked for it", engine.receipt(ended[2])["about"])

    def test_stop_while_a_change_waits_allows_nothing(self):
        self.device.choose("admin")
        self.decision = None                                # nobody answers
        talk = self.conversation({"call": {"name": "admin_operation", "arguments": {"operation": "apt-clean"}}},
                                 {"say": "never asked"})
        talk.begin()
        threading.Thread(target=lambda: (self._until(lambda: self.asked), talk.stop()), daemon=True).start()
        with self.assertRaises(assistant.Stopped):
            talk.ask("clean up")
        self.assertEqual(self.device.started, [])
        self.assertEqual(self.calls[-1]["kind"], "not-asked")
        self.assertEqual(engine.receipt(self.calls[-1])["text"], "Stopped before you answered. Nothing ran.")
        self.assertEqual(len(self.fake.requests), 1)
        self.assertEqual(talk.assistant.turns, [], "the question is forgotten, as in the terminal")

    def test_stop_during_the_reply_is_a_stop_whatever_ended_the_read(self):
        talk = self.conversation({"say": "The firewall is", "stall": True}, {"say": "Here."})
        talk.begin()
        threading.Thread(target=lambda: (self.fake.stalled.wait(10), talk.stop()), daemon=True).start()
        started = time.monotonic()
        with self.assertRaises(assistant.Stopped):
            talk.ask("is my firewall on?")
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(self.fake.hung_up.wait(5))
        self.assertTrue(talk.stopping())
        talk.begin()                                        # the next question is answered
        self.assertFalse(talk.stopping())
        self.assertEqual(talk.ask("and now?").said, "Here.")
        self.assertEqual([m["content"] for m in self.fake.requests[-1]["messages"] if m["role"] == "user"],
                         ["and now?"])

    def test_a_server_that_goes_away_is_an_error_not_a_stop(self):
        talk = self.conversation({"say": "Half", "stall": True})
        talk.begin()
        threading.Thread(target=lambda: (self.fake.stalled.wait(10), self.fake.released.set()), daemon=True).start()
        with self.assertRaisesRegex(ai.AIError, "did not answer"):
            talk.ask("hello?")
        self.assertEqual(talk.assistant.turns, [])

    def test_the_model_and_the_key_are_the_servers_of_now(self):
        self.device.build("qwen3-4b", replies=[{"say": "From my own server."}])
        model = self.model(fake_llama.free_port())
        self.talk = engine.Conversation(LOADED, self.device.connector(), model, self)   # made before the server
        self.assertEqual(model.connect().state, engine.READY)
        self.talk.begin()
        self.assertEqual(self.talk.ask("hi").said, "From my own server.")
        self.assertEqual(self.device.requests()[0]["model"], "qwen3-4b")

    def test_what_it_is_told_as_text(self):
        self.device.choose("read")
        self.device.answer = (0, "a line\n", "")
        talk = self.conversation({"say": "Looking.", "call": {"name": "read_log", "arguments": {"lines": 1}}},
                                 {"say": "One line."})
        before = engine.context_text(talk.context())
        self.assertTrue(before.startswith("THE INSTRUCTIONS\n\nYou are Boswas AI"))
        self.assertIn(assistant.ACCESS["read"], before)
        self.assertIn(f"THE TOOLS IT IS OFFERED NOW ({len(talk.context()['tools'])})", before)
        self.assertIn("Nothing yet.", before)
        talk.begin()
        talk.ask("the log?")
        sent = self.fake.requests[0]
        self.assertIn(sent["messages"][0]["content"], before, "the instructions as they were sent")
        self.assertIn(json.dumps(sent["tools"], indent=1, ensure_ascii=False), before, "the tools as they were sent")
        after = engine.context_text(talk.context())
        for line in ("You: the log?", "Boswas AI: Looking.", 'Boswas AI called: read_log {"lines": 1}',
                     "The result it was given: a line", "Boswas AI: One line.",
                     "THE CONVERSATION AS THE MODEL HAS IT (4 messages)"):
            self.assertIn(line, after)
        self.device.choose("off")
        self.assertIn("THE TOOLS IT IS OFFERED NOW (0)\n\nNone.", engine.context_text(talk.context()))

    def _until(self, condition, timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            time.sleep(0.01)


class WordsTest(unittest.TestCase):
    def test_a_receipt_says_what_the_connector_said(self):
        call = {"number": 0, "tool": "read_log", "arguments": {"lines": 5}, "shown": "read_log lines=5",
                "outcome": "", "level": "read", "kind": "running"}
        running = engine.receipt(call)
        self.assertEqual((running["word"], running["symbol"], running["line"], running["final"]),
                         ("Running", "busy", "read_log lines=5", False))
        self.assertEqual(running["about"], "Looks at this computer (read access).")
        for kind, word, symbol in (("ok", "Done", "success"), ("refused", "Refused", "warning"),
                                   ("failed", "Failed", "danger"), ("unknown", "Refused or failed", "danger"),
                                   ("stopped", "Stopped", "neutral"), ("ran", "Ran to its end", "warning"),
                                   ("runs", "Still runs", "danger")):
            shown = engine.receipt({**call, "kind": kind, "text": "the connector's own words"})
            self.assertEqual((shown["word"], shown["symbol"], shown["text"], shown["final"]),
                             (word, symbol, "the connector's own words", True))
        self.assertEqual(engine.receipt({**call, "kind": "said-no", "text": "x"})["text"],
                         "You did not allow it. Nothing ran.")
        wrong = engine.receipt({"number": 1, "tool": "run_nmap", "arguments": {"target": "10.0.0.1"}, "shown": "",
                                "kind": "not-called", "text": "There is no tool 'run_nmap'.", "level": ""})
        self.assertEqual((wrong["word"], wrong["line"], wrong["text"]),
                         ("Not called", 'run_nmap {"target": "10.0.0.1"}', "There is no tool 'run_nmap'."))
        self.assertIn("Nothing ran", wrong["about"])
        self.assertEqual(engine.receipt({"kind": "something new"})["word"], "Refused or failed")
        self.assertFalse(engine.receipt({**call, "kind": "asking"})["final"])
        admin = engine.receipt({**call, "level": "admin", "kind": "ok", "approval": "asked"})
        self.assertEqual(admin["about"], "Changes the system (admin access). You allowed it here; the administrator's "
                                         "password is the desktop's to ask for.")
        self.assertEqual(engine.receipt({**call, "level": "admin"})["about"], "Changes the system (admin access).")

    def test_what_a_command_as_root_would_do_is_in_its_line_and_its_reason_is_the_models(self):
        call = {"tool": "run_root_command", "arguments": {"argv": ["nft", "flush", "ruleset"], "reason": "reload it"}}
        self.assertEqual(engine.plan_text(call), "The reason Boswas AI gives: reload it")
        self.assertEqual(engine.plan_text({"tool": "admin_operation", "arguments": {"operation": "apt-clean"}}), "")
        self.assertEqual(engine.plan_text({"tool": "approve_plan", "arguments": None}), "")

    def test_the_programs_the_window_opens_are_fixed_and_shipped(self):
        self.assertEqual(engine.TERMINAL, ["/usr/bin/boswas-terminal"], "Terminal, with nothing typed")
        self.assertEqual(engine.SETTINGS, ["/usr/bin/boswas-control-center", "--page", "ai-agents"])
        self.assertTrue((support.APPS / "bin" / "boswas-terminal").is_file())
        center = REPO / "packages" / "boswas-control-center"
        self.assertTrue((center / "bin" / "boswas-control-center").is_file())
        sys.path.insert(0, str(center))
        try:
            from boswas_control_center import catalog
        finally:
            sys.path.remove(str(center))
        self.assertIn("ai-agents", catalog.PAGE_KEYS)

    def test_it_says_once_where_the_conversation_lives(self):
        self.assertIn("nothing you type and nothing it reads leaves it", engine.ON_THIS_COMPUTER)
        self.assertIn("kept only until the window closes", engine.ON_THIS_COMPUTER)


if __name__ == "__main__":
    unittest.main()
