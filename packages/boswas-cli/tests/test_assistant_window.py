"""What Boswas AI's window uses of the assistant (boswas-assistant, in boswas-apps): every tool call told
before and after, the context as it is sent, and an answer stopped from another thread.

The stand-ins are test_assistant.py's. Where a program has to be stopped, the connector runs a real one (this
Python, in place of journalctl or pkexec), as test_mcp_scopes.py does."""

from __future__ import annotations

import io
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from boswas_cli import agents, assistant, mcp  # noqa: E402
from test_assistant import BASE, Case, Server, calls, says  # noqa: E402


class WindowCase(Case):
    def setUp(self):
        super().setUp()
        self.told: list[dict] = []

    def helper(self, server, connector=None, **more) -> assistant.Assistant:
        more.setdefault("ask_person", self.confirm)
        return assistant.Assistant(BASE, "qwen3-4b", connector or self.connector(), opener=server,
                                   on_text=self.shown.append, note=self.notes.append, on_call=self.told.append, **more)

    def script(self, name: str, body: str) -> str:
        path = Path(self.tmp.name) / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)
        return str(path)

    def real_connector(self) -> mcp.Connector:
        """The connector running real programs, so that a stop has something to stop."""
        return mcp.Connector(self.environ, policy_path=str(self.policy), stderr=io.StringIO(), local="Boswas AI")

    def records(self) -> list[dict]:
        path = self.home / ".local" / "state" / "boswas" / "agent-calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]


class ToldTest(WindowCase):
    def test_a_call_is_told_before_it_is_made_and_with_what_came_of_it(self):
        agents.choose(self.environ, "read")
        self.answer = (0, "2026-12-10T11:03:12+0000 host backup.sh[2231]: done\n", "")
        before = []

        def run(argv, timeout):
            before.append([dict(call) for call in self.told])       # what had been told when the program began
            return self.run_program(argv, timeout)
        connector = mcp.Connector(self.environ, run=run, policy_path=str(self.policy), local="Boswas AI")
        helper = self.helper(Server(calls("read_log", {"lines": 5}), says("It finished at 11:03.")), connector)
        helper.answer("what did my log say last?")
        first = {"number": 0, "tool": "read_log", "arguments": {"lines": 5}, "shown": "read_log lines=5", "outcome": ""}
        self.assertEqual(before, [[first]], "told before the program was started")
        self.assertEqual(self.told, [first, {**first, "outcome": "ok", "stop": "", "why": "",
                                             "text": "2026-12-10T11:03:12+0000 host backup.sh[2231]: done\n"}])
        self.assertEqual(helper.calls, [{"tool": "read_log", "arguments": {"lines": 5}, "outcome": "ok"}])
        self.assertEqual(self.notes, ["read_log lines=5"], "the terminal's note is as it was")

    def test_what_failed_is_told_in_the_connectors_own_words(self):
        agents.choose(self.environ, "admin")
        self.answer = (100, '{"type": "result", "ok": false, "message": "Unable to locate package nosuch"}', "")
        helper = self.helper(Server(calls("admin_operation", {"operation": "apt-install", "arguments": ["nosuch"]}),
                                    says("I installed it.")))
        self.assertEqual(helper.answer("install nosuch"), "I installed it.", "the model's claim is the model's")
        after = self.told[-1]
        self.assertEqual((after["number"], after["outcome"], after["stop"]), (0, "refused or failed", ""))
        self.assertTrue(after["text"].startswith("The operation ended with code 100.\n"), after["text"])
        self.assertIn("Unable to locate package nosuch", after["text"])
        # A refusal (the password was not given: nothing ran) reads as the connector says it.
        self.answer = (126, "", "")
        helper = self.helper(Server(calls("admin_operation", {"operation": "apt-clean"}), says("ok")))
        helper.answer("clean")
        self.assertEqual(self.told[-1]["text"],
                         "The operation did not run: the person did not give the administrator's password.")
        self.assertEqual(self.told[-1]["number"], 0, "each conversation counts its own calls")

    def test_a_call_the_model_got_wrong_is_told_once_as_not_called(self):
        agents.choose(self.environ, "read")
        helper = self.helper(Server(calls("read_log", {"lines": "many"}), calls("run_nmap", {"target": "10.0.0.1"}),
                                    says("Sorry.")))
        helper.answer("show the log")
        self.assertEqual(self.started, [])
        self.assertEqual([(call["number"], call["tool"], call["shown"], call["outcome"]) for call in self.told],
                         [(0, "read_log", "", "not called"), (1, "run_nmap", "", "not called")])
        self.assertEqual(self.told[0]["text"], "read_log: lines is integer.")
        self.assertIn("There is no tool 'run_nmap'", self.told[1]["text"])

    def test_a_change_is_told_before_the_person_is_asked_and_a_no_is_told(self):
        agents.choose(self.environ, "admin")
        seen = []

        def ask(shown):
            seen.append((shown, [call["outcome"] for call in self.told]))
            return False
        helper = self.helper(Server(calls("run_root_command", {"argv": ["nft", "flush", "ruleset"], "reason": "reload"}),
                                    says("Nothing was changed.")), ask_person=ask)
        helper.answer("reload the firewall")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], [""], "the call was told before the question was put")
        self.assertEqual(self.told[0]["shown"], seen[0][0])
        self.assertIn("Careful: `nft flush ruleset` empties the firewall", self.told[0]["shown"])
        self.assertEqual((self.told[1]["outcome"], self.told[1]["text"]),
                         ("the person said no", "The command did not run: the person said no."))
        self.assertEqual(self.started, [])

    def test_without_a_listener_nothing_changes(self):
        agents.choose(self.environ, "read")
        self.answer = (0, "a line\n", "")
        server = Server(calls("read_log", {"lines": 1}), says("One line."))
        self.assertEqual(self.assistant(server).answer("the log?"), "One line.")
        self.assertEqual(server.requests[1]["messages"][-1]["content"], "a line\n")


class ContextTest(WindowCase):
    def test_the_context_is_what_the_model_is_sent(self):
        agents.choose(self.environ, "read")
        server = Server(says("Hello."), says("Again."))
        helper = self.helper(server)
        ahead = helper.context()
        self.assertEqual([message["role"] for message in ahead["messages"]], ["system"])
        self.assertEqual([tool["function"]["name"] for tool in ahead["tools"]],
                         [name for name, (level, _d, _s) in mcp.TOOLS.items() if level == "read"])
        helper.answer("hi")
        sent = server.requests[0]
        self.assertEqual(sent["tools"], ahead["tools"])
        self.assertEqual(sent["messages"], ahead["messages"] + [{"role": "user", "content": "hi"}])
        self.assertEqual(helper.context()["messages"], sent["messages"] + [{"role": "assistant", "content": "Hello."}])
        agents.choose(self.environ, "off")                       # changed while the conversation goes on
        self.assertEqual(helper.context()["tools"], [])
        self.assertTrue(helper.context()["messages"][0]["content"].endswith(assistant.ACCESS["off"]))
        helper.answer("and now?")
        self.assertNotIn("tools", server.requests[1])

    def test_with_nobody_to_ask_no_change_is_in_the_context(self):
        agents.choose(self.environ, "admin")
        nobody = self.helper(Server(), ask_person=None)
        self.assertNotIn("admin_operation", [tool["function"]["name"] for tool in nobody.context()["tools"]])
        self.assertTrue(nobody.context()["messages"][0]["content"].endswith(assistant.ACCESS["read"]))
        somebody = self.helper(Server())
        self.assertIn("admin_operation", [tool["function"]["name"] for tool in somebody.context()["tools"]])


class StopTest(WindowCase):
    def test_a_stop_before_the_reply_asks_the_model_nothing(self):
        server = Server(says("Here."))
        helper = self.helper(server)
        helper.stop()
        with self.assertRaises(assistant.Stopped):
            helper.answer("first")
        self.assertEqual(server.requests, [])
        helper.turns.pop()                                       # as the terminal forgets an interrupted question
        self.assertFalse(helper.stopping.is_set(), "obeyed: the next question is answered")
        self.assertEqual(helper.answer("second"), "Here.")
        self.assertEqual([m["content"] for m in server.requests[0]["messages"] if m["role"] == "user"], ["second"])

    def test_a_stop_while_the_model_writes_makes_no_call_it_wrote(self):
        agents.choose(self.environ, "read")
        helper = None

        class Stopping(list):
            """A reply during which Stop is pressed, as from the window."""

            def __iter__(self):
                for number, line in enumerate(list.__iter__(self)):
                    if number == 2:
                        helper.stop()
                    yield line
        server = Server(Stopping(calls("read_log", {"lines": 5}, "I'll look at the log.")), says("never asked"))
        helper = self.helper(server)
        with self.assertRaises(assistant.Stopped):
            helper.answer("what did my log say?")
        self.assertEqual(self.started, [], "the call the model had written was not made")
        self.assertEqual(self.told, [])
        self.assertEqual(len(server.requests), 1, "and no further reply was asked for")

    def test_a_stop_ends_the_tool_that_runs_and_says_so(self):
        agents.choose(self.environ, "read")
        slow = self.script("journalctl", "import time\nprint('a line', flush=True)\ntime.sleep(60)\n")
        server = Server(calls("read_log", {"lines": 5}), says("never asked"))
        helper = self.helper(server, self.real_connector())
        threading.Timer(0.6, helper.stop).start()
        started = time.monotonic()
        with mock.patch.object(mcp, "JOURNALCTL", slow), self.assertRaises(assistant.Stopped):
            helper.answer("what did my log say?")
        self.assertLess(time.monotonic() - started, 15)
        after = self.told[-1]
        self.assertEqual((after["outcome"], after["stop"], after["why"]),
                         ("refused or failed", "stopped", "the request was cancelled"))
        self.assertTrue(after["text"].startswith("Stopped: the request was cancelled.\n"), after["text"])
        self.assertEqual(self.records()[-1]["outcome"], "stopped: the request was cancelled")
        self.assertEqual(len(server.requests), 1, "the model was not asked again")
        self.assertIsNone(helper._running)
        self.assertEqual((helper.connector._running, helper.connector._stop), (None, None),
                         "the connector is left as a call of its own leaves it")

    def test_a_stop_while_the_person_is_asked_runs_nothing(self):
        agents.choose(self.environ, "admin")
        helper = None

        def ask(_shown):
            helper.stop()                                        # Stop in the window, with the question open
            return False
        helper = self.helper(Server(calls("admin_operation", {"operation": "apt-clean"}), says("never asked")),
                             ask_person=ask)
        with self.assertRaises(assistant.Stopped):
            helper.answer("clean up")
        self.assertEqual(self.started, [])
        self.assertEqual(self.told[-1]["outcome"], "the person said no")

    def test_a_stop_in_the_moment_before_a_call_ends_it_as_it_begins(self):
        agents.choose(self.environ, "read")
        marker = Path(self.tmp.name) / "ran"
        slow = self.script("journalctl", f"import time\ntime.sleep(1.5)\nopen({str(marker)!r}, 'w').write('x')\n")
        helper = self.helper(Server(calls("read_log", {})), self.real_connector())
        helper.note = lambda _text: helper.stopping.set()        # after the last look, before the connector's call
        started = time.monotonic()
        with mock.patch.object(mcp, "JOURNALCTL", slow), self.assertRaises(assistant.Stopped):
            helper.answer("the log?")
        self.assertLess(time.monotonic() - started, 1.4)
        self.assertEqual(self.told[-1]["stop"], "stopped")
        time.sleep(1.6)
        self.assertFalse(marker.exists())

    def roots(self):
        """A Popen whose process may not be ended, as root's helper may not by the person (test_mcp_scopes)."""
        real, made = mcp.subprocess.Popen, []

        class Roots(real):
            def kill(self):
                raise PermissionError(1, "Operation not permitted")

        def popen(*args, **kwargs):
            made.append(Roots(*args, **kwargs))
            return made[-1]

        def end_them():
            for proc in made:
                real.kill(proc)
                proc.wait()
        self.addCleanup(end_them)
        return popen

    def test_what_is_told_of_a_stop_is_what_happened(self):
        """ADR-0101's three outcomes reach the listener as the connector has them."""
        agents.choose(self.environ, "admin")
        marker = Path(self.tmp.name) / "changed"
        deaf = self.script("pkexec", "import sys, time\ntime.sleep(float(sys.argv[3].split('=')[1]))\n"
                                     f"open({str(marker)!r}, 'w').write('done')\n"
                                     "print('{\"event\": \"result\", \"ok\": true, \"message\": \"Installed.\"}')\n")

        def stopped(seconds: str, wait: float) -> dict:
            self.told.clear()
            arguments = {"operation": "apt-clean", "arguments": [f"--seconds={seconds}"]}
            helper = self.helper(Server(calls("admin_operation", arguments), says("never asked")),
                                 self.real_connector())
            threading.Timer(0.3, helper.stop).start()
            with mock.patch.object(mcp, "PKEXEC", deaf), mock.patch.object(mcp.subprocess, "Popen", self.roots()), \
                    mock.patch.object(mcp, "STOP_WAIT", wait), self.assertRaises(assistant.Stopped):
                helper.answer("clean up")
            return self.told[-1]
        # Root's helper does not obey and finishes within the time it is given: the change was made.
        after = stopped("1.2", 30.0)
        self.assertEqual((after["outcome"], after["stop"]), ("ok", "ran to its end"))
        self.assertTrue(after["text"].startswith("It was asked to stop (the request was cancelled) but ran to its end.\n"))
        self.assertTrue(marker.exists())
        # It outlasts the wait: it runs on, and nothing says it was stopped.
        marker.unlink()
        after = stopped("30", 0.5)
        self.assertEqual((after["outcome"], after["stop"]), ("refused or failed", "still runs"))
        self.assertTrue(after["text"].startswith("Asked to stop (the request was cancelled), but it runs on"), after["text"])
        self.assertEqual(self.records()[-1]["outcome"], "asked to stop (the request was cancelled); it still runs")

    def test_access_turned_off_while_a_call_runs_stops_it_and_the_model_is_told(self):
        """The connector's own look at the person's choice, through the Stop the assistant gave the call."""
        agents.choose(self.environ, "read")
        slow = self.script("journalctl", "import time\nprint('a line', flush=True)\ntime.sleep(60)\n")
        server = Server(calls("read_log", {"lines": 5}), says("I could not read it."))
        helper = self.helper(server, self.real_connector())
        threading.Timer(0.5, lambda: agents.choose(self.environ, "off")).start()
        with mock.patch.object(mcp, "JOURNALCTL", slow), mock.patch.object(mcp, "ACCESS_EVERY", 0.2):
            self.assertEqual(helper.answer("the log?"), "I could not read it.")
        after = self.told[-1]
        self.assertEqual((after["stop"], after["why"]), ("stopped", "the person turned this access off"))
        self.assertTrue(server.requests[1]["messages"][-1]["content"].startswith(
            "Stopped: the person turned this access off."))
        self.assertNotIn("tools", server.requests[1], "and it is offered no tool any more")

    def test_a_stop_that_came_after_the_answer_waits_for_whoever_asks_next(self):
        helper = self.helper(Server(says("One."), says("Two.")))
        self.assertEqual(helper.answer("first"), "One.")
        helper.stop()                                            # too late: nothing was being made
        self.assertTrue(helper.stopping.is_set())
        helper.stopping.clear()                                  # the window does this before it asks again
        self.assertEqual(helper.answer("second"), "Two.")

    def test_the_terminal_is_as_it_was(self):
        """`boswas ai chat` gives no listener and never stops: nothing of this shows there."""
        helper = self.assistant(Server(says("Hello.")))
        self.assertIsNone(helper.on_call)
        self.assertFalse(helper.stopping.is_set())
        self.assertEqual(helper.answer("hi"), "Hello.")


if __name__ == "__main__":
    unittest.main()
