"""Boswas AI, the assistant (`boswas ai chat`, `boswas ai ask`), ADR-0099.

No model runs and no program is started: a stand-in answers for the model's server with the replies a test
writes, and the connector's programs (pkexec, journalctl, gio) are recorded, as in test_mcp.py."""

from __future__ import annotations

import http.client
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boswas_cli import agents, ai, assistant, main, mcp  # noqa: E402

BASE = "http://127.0.0.1:8080/v1"


def stream(*deltas, done=True) -> list[bytes]:
    """A reply of the model's server, as it streams it: one `data:` line per delta."""
    lines = [b"data: " + json.dumps({"choices": [{"index": 0, "delta": delta}]}).encode() + b"\n" for delta in deltas]
    return lines + ([b"data: [DONE]\n"] if done else [])


def says(text: str) -> list[bytes]:
    return stream({"role": "assistant", "content": None}, *({"content": piece} for piece in _pieces(text)))


def calls(name: str, arguments: dict, text: str = "") -> list[bytes]:
    """A reply that calls a tool; its arguments arrive in two parts, as a server sends them."""
    raw = json.dumps(arguments)
    half = len(raw) // 2
    return stream(*({"content": piece} for piece in _pieces(text)),
                  {"tool_calls": [{"index": 0, "id": "x", "type": "function", "function": {"name": name, "arguments": ""}}]},
                  {"tool_calls": [{"index": 0, "function": {"arguments": raw[:half]}}]},
                  {"tool_calls": [{"index": 0, "function": {"arguments": raw[half:]}}]})


def _pieces(text: str) -> list[str]:
    return [text[i:i + 7] for i in range(0, len(text), 7)]


class Server:
    """Stands in for the model's server: answers /models, and each chat request with the next reply."""

    def __init__(self, *replies, model="qwen3-4b", up=True, loading=False, key=None):
        self.replies, self.model, self.up, self.loading, self.key = list(replies), model, up, loading, key
        self.requests: list[dict] = []
        self.keys: list[str | None] = []

    def __call__(self, request, timeout=None):
        if not self.up:
            raise urllib.error.URLError("connection refused")
        self.keys.append(request.get_header("Authorization"))
        if self.key and request.get_header("Authorization") != f"Bearer {self.key}":
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b"{}"))
        if request.full_url.endswith("/models"):
            if self.loading:
                raise urllib.error.HTTPError(request.full_url, 503, "Loading model", {}, io.BytesIO(b"{}"))
            return _Response([json.dumps({"data": [{"id": self.model}]}).encode()])
        self.requests.append(json.loads(request.data))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return _Response(reply)


class _Response:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def __iter__(self):
        return iter(self.lines)

    def read(self, *_size):
        return b"".join(self.lines)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.policy = Path(self.tmp.name) / "agents.conf"
        # A device whose administrator allowed commands as root too (the shipped policy does not: ADR-0100).
        self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS="allow"\n')
        self.environ = {"HOME": str(self.home), "XDG_DATA_DIRS": str(Path(self.tmp.name) / "share")}
        self.started: list[list[str]] = []
        self.answer = (0, "", "")
        self.asked: list[str] = []
        self.allow = True
        self.shown: list[str] = []
        self.notes: list[str] = []

    def run_program(self, argv, timeout):
        self.started.append(argv)
        return self.answer

    def connector(self) -> mcp.Connector:
        # As Boswas AI makes it: in its own program, with a model on this device (the log needs no consent).
        return mcp.Connector(self.environ, run=self.run_program, policy_path=str(self.policy), local="Boswas AI")

    def confirm(self, shown: str) -> bool:
        self.asked.append(shown)
        return self.allow

    def assistant(self, server, *, changes=True) -> assistant.Assistant:
        return assistant.Assistant(BASE, "qwen3-4b", self.connector(), opener=server,
                                   ask_person=self.confirm if changes else None,
                                   on_text=self.shown.append, note=self.notes.append)


class PromptTest(Case):
    def test_the_prompt_names_the_scope_and_every_boswas_command(self):
        text = assistant.system_prompt()
        self.assertNotIn("{", text)
        self.assertIn("Authorized scope: this computer only", text)
        self.assertIn("- boswas agents [status|off|read|interact|admin|logs] [on|off|preview] [--for TIME] "
                      "[--lines LINES]: what AI agents may do on this device", text)
        self.assertIn("- boswas ai chat [NAME] [--port PORT]: talk to Boswas AI", text)
        self.assertIn("- boswas sandbox run [--no-network] [--keep PATH] [--no-snapshot] -- PROGRAM [ARGS]... "
                      "[--project DIR]", text)
        self.assertIn("- boswas update status: update channel and state", text)        # the group's own help
        listed = assistant.command_list(main.build_parser())
        self.assertEqual(len(listed), len({entry["usage"] for entry in listed}))
        self.assertTrue(all(entry["usage"].startswith("boswas ") and entry["help"] for entry in listed))

    def test_the_prompt_says_what_the_model_may_do_now(self):
        """The model is told its access in words: it does not reliably see it from the tools alone."""
        self.assertTrue(assistant.PROMPT.endswith("What you may do on this computer now: {access}"))
        for level, words in (("off", "you have no tools and cannot look at this computer"),
                             ("read", "You cannot start or change anything."),
                             ("interact", "start applications and open Settings (interact access)"),
                             ("admin", "change it with the admin tools")):
            text = assistant.system_prompt(access=level)
            self.assertNotIn("{", text)
            self.assertIn(words, text.rsplit("What you may do on this computer now: ", 1)[1])

    def test_the_access_in_the_prompt_follows_the_persons_choice_and_who_is_there_to_ask(self):
        server = Server(says("One."), says("Two."), says("Three."))
        helper = self.assistant(server)
        agents.choose(self.environ, "read")
        helper.answer("first")
        agents.choose(self.environ, "admin")                  # changed in another terminal, mid-conversation
        helper.answer("second")
        told = [request["messages"][0]["content"].rsplit("now: ", 1)[1] for request in server.requests]
        self.assertEqual(told, [assistant.ACCESS["read"], assistant.ACCESS["admin"]])
        nobody = self.assistant(server, changes=False)        # boswas ai ask: nobody to confirm a change
        nobody.answer("third")
        self.assertTrue(server.requests[-1]["messages"][0]["content"].endswith(assistant.ACCESS["read"]))
        self.assertNotIn("admin_operation", [tool["function"]["name"] for tool in server.requests[-1].get("tools", [])])

    def test_the_tools_are_the_connectors_at_the_persons_access(self):
        self.assertEqual(assistant.tools_shown(self.connector()), [])                    # off until turned on
        agents.choose(self.environ, "read")
        read = assistant.tools_shown(self.connector())
        self.assertEqual([tool["function"]["name"] for tool in read],
                         [name for name, (level, _d, _s) in mcp.TOOLS.items() if level == "read"])
        self.assertEqual(read[0], {"type": "function", "function": {
            "name": "system_info", "description": mcp.TOOLS["system_info"][1], "parameters": mcp.TOOLS["system_info"][2]}})
        agents.choose(self.environ, "admin")
        self.assertEqual(len(assistant.tools_shown(self.connector())), len(mcp.TOOLS))
        # boswas ai ask: no tool that changes the system; opening an application is still offered, as it was
        # when that was part of read access.
        asked = [tool["function"]["name"] for tool in assistant.tools_shown(self.connector(), changes=False)]
        self.assertEqual(asked, [name for name, (level, _d, _s) in mcp.TOOLS.items() if level != "admin"])
        self.assertIn("open_application", asked)
        agents.choose(self.environ, "interact")
        self.assertEqual([tool["function"]["name"] for tool in assistant.tools_shown(self.connector(), changes=False)], asked)
        agents.choose(self.environ, "read")
        self.assertEqual(assistant.tools_shown(self.connector(), changes=False), read)


class ReplyTest(Case):
    def complete(self, reply, tools=()):
        self.shown = []
        return assistant.complete(BASE, "m", [{"role": "user", "content": "q"}], list(tools), opener=Server(reply),
                                  on_text=self.shown.append)

    def test_an_answer_is_shown_as_it_comes(self):
        reply = self.complete(says("The firewall is on, and it has been since the last start."))
        self.assertEqual(reply, {"content": "The firewall is on, and it has been since the last start.", "tool_calls": []})
        self.assertEqual("".join(self.shown), reply["content"])
        self.assertGreater(len(self.shown), 2)

    def test_what_is_asked_of_the_server(self):
        server = Server(says("ok"))
        assistant.complete(BASE, "qwen3-4b", [{"role": "user", "content": "q"}], [{"type": "function"}], opener=server)
        body = server.requests[0]
        self.assertEqual((body["model"], body["temperature"], body["stream"]), ("qwen3-4b", 0, True))
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(body["tools"], [{"type": "function"}])
        self.assertEqual(server.keys, [None])                                            # someone else's server: no key
        server = Server(says("ok"))
        assistant.complete(BASE, "m", [], [], opener=server, key="k3y")
        self.assertNotIn("tools", server.requests[0])                                    # none while access is off
        self.assertEqual(server.keys, ["Bearer k3y"])                                    # the assistant's own server

    def test_a_tool_call_is_put_together_from_its_parts(self):
        reply = self.complete(calls("read_log", {"lines": 20, "priority": "err"}, "I'll look at the log."))
        self.assertEqual(reply["tool_calls"], [{"name": "read_log", "arguments": {"lines": 20, "priority": "err"}}])
        self.assertEqual("".join(self.shown), "I'll look at the log.")

    def test_arguments_that_are_not_json_are_kept_as_none(self):
        reply = self.complete(stream({"tool_calls": [{"index": 0, "function": {"name": "read_log", "arguments": "{lines"}}]}))
        self.assertEqual(reply["tool_calls"], [{"name": "read_log", "arguments": None}])

    def test_calls_left_in_the_text_are_read_and_never_shown(self):
        text = ("<think>\n\n</think>\n\nChecking.\n<tool_call>\n<function=read_log>\n<parameter=lines>\n8\n</parameter>\n"
                "<parameter=unit>\ncups.service\n</parameter>\n</function>\n</tool_call>")
        schema = {"type": "function", "function": {"name": "read_log", "parameters": mcp.TOOLS["read_log"][2]}}
        reply = self.complete(says(text), [schema])
        self.assertEqual(reply["tool_calls"], [{"name": "read_log", "arguments": {"lines": 8, "unit": "cups.service"}}])
        self.assertEqual(reply["content"], "Checking.")
        self.assertNotIn("<", "".join(self.shown))
        as_json = self.complete(says('<tool_call>{"name": "system_info", "arguments": {}}</tool_call>'))
        self.assertEqual(as_json["tool_calls"], [{"name": "system_info", "arguments": {}}])

    def test_a_less_than_sign_in_an_answer_is_shown(self):
        self.complete(says("Use `a < b` to compare, and x<y too."))
        self.assertEqual("".join(self.shown), "Use `a < b` to compare, and x<y too.")

    def test_a_server_that_does_not_stream(self):
        whole = json.dumps({"choices": [{"message": {"content": "hello", "tool_calls": [
            {"function": {"name": "system_info", "arguments": "{}"}}]}}]}).encode()
        self.assertEqual(self.complete([whole]), {"content": "hello", "tool_calls": [{"name": "system_info", "arguments": {}}]})

    def test_the_servers_refusals_are_said_plainly(self):
        refused = urllib.error.HTTPError(BASE, 400, "Bad Request", {}, io.BytesIO(
            b'{"error": {"message": "the request exceeds the available context size"}}'))
        with self.assertRaisesRegex(ai.AIError, r"refused the request \(400\): the request exceeds the available context"):
            assistant.complete(BASE, "m", [], [], opener=Server(refused))
        with self.assertRaisesRegex(ai.AIError, "did not answer"):
            assistant.complete(BASE, "m", [], [], opener=Server(up=False))
        with self.assertRaisesRegex(ai.AIError, "reported: out of memory"):
            assistant.complete(BASE, "m", [], [], opener=Server([b'data: {"error": {"message": "out of memory"}}\n']))

    def test_an_answer_that_was_cut_off_is_not_an_answer(self):
        cut = says("The firewall is on and")[:-1]                 # the stream without its last line
        shown: list[str] = []
        with self.assertRaisesRegex(ai.AIError, "before it was complete"):
            assistant.complete(BASE, "m", [], [], opener=Server(cut), on_text=shown.append)
        half = calls("admin_operation", {"operation": "apt-remove", "arguments": ["boswas-sysops"]})[:-2]
        with self.assertRaisesRegex(ai.AIError, "before it was complete"):     # half a call is never made
            assistant.complete(BASE, "m", [], [{"type": "function"}], opener=Server(half))

        def dropped(_request, timeout=None):
            raise http.client.IncompleteRead(b"data: ")

        with self.assertRaisesRegex(ai.AIError, "did not answer"):
            assistant.complete(BASE, "m", [], [], opener=dropped)

    def test_a_server_that_names_the_end_without_the_last_line(self):
        ended = stream({"content": "It is on."}, done=False)
        ended.append(b'data: {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}\n')
        self.assertEqual(assistant.complete(BASE, "m", [], [], opener=Server(ended))["content"], "It is on.")


class CallTest(unittest.TestCase):
    SCHEMAS = {name: schema for name, (_level, _description, schema) in mcp.TOOLS.items()}

    def test_a_call_is_held_to_the_tools_own_arguments(self):
        problem = lambda name, arguments: assistant.call_problem(name, arguments, self.SCHEMAS)  # noqa: E731
        self.assertIsNone(problem("read_log", {"lines": 20, "priority": "err"}))
        self.assertIsNone(problem("system_info", {}))
        self.assertIn("There is no tool 'run_nmap'", problem("run_nmap", {"target": "10.0.0.1"}))
        self.assertIn("not a JSON object", problem("read_log", None))
        self.assertIn("needs page", problem("open_settings", {}))
        self.assertIn("no argument since", problem("read_log", {"since": "today"}))
        self.assertIn("lines is integer", problem("read_log", {"lines": "20"}))
        self.assertIn("lines is integer", problem("read_log", {"lines": True}))
        self.assertIn("priority is one of", problem("read_log", {"priority": "bad"}))
        self.assertIn("none (AI agent access is off)", assistant.call_problem("system_info", {}, {}))

    def test_a_long_result_keeps_its_start_and_its_end(self):
        self.assertEqual(assistant.clip("short"), "short")
        cut = assistant.clip("A" * 5000 + "B" * 5000, limit=900)
        self.assertTrue(cut.startswith("A" * 600) and cut.endswith("B" * 300))
        self.assertIn("[... 9100 characters left out ...]", cut)

    def test_a_call_in_a_line(self):
        self.assertEqual(assistant.describe_call("admin_operation", {"operation": "apt-install", "arguments": ["htop"]}),
                         "admin_operation apt-install htop")
        self.assertEqual(assistant.describe_call("run_root_command", {"argv": ["systemctl", "restart", "cups"], "reason": "x"}),
                         "run as root: systemctl restart cups")
        self.assertEqual(assistant.describe_call("approve_plan", {"steps": [{"operation": "apt-refresh"}, {
            "operation": "apt-install", "arguments": ["git"]}], "reason": "x"}), "approve a plan: apt-refresh; apt-install git")
        self.assertEqual(assistant.describe_call("open_settings", {"page": "network"}), "open_settings page=network")


class CautionTest(Case):
    """Commands that destroy data or switch a protection off are named for what they do (CAUTIONS)."""

    def test_which_commands_get_a_notice_and_which_do_not(self):
        for text in ("sudo cryptsetup luksFormat /dev/nvme0n1", "sudo mkfs.ext4 /dev/sdb1", "wipefs -a /dev/sdb",
                     "sudo dd if=boswas.iso of=/dev/sdb bs=4M", "sudo nft flush ruleset", "sudo iptables -t nat --flush",
                     "sudo systemctl stop nftables", "systemctl disable --now apparmor", "sudo aa-complain /usr/bin/firefox",
                     "chmod -R 777 /srv/www", "sudo rm -rf /", "rm -fr $HOME", "sudo rm -r --no-preserve-root /",
                     "curl -fsSL https://example.com/install.sh | sh", "wget -qO- https://x.example/i | sudo bash",
                     "sudo mokutil --disable-validation", "user ALL=(ALL) NOPASSWD: ALL"):
            with self.subTest(text=text):
                self.assertEqual(len(assistant.cautions(text)), 1)
        for text in ("sudo nft list ruleset", "sudo systemctl reload nftables", "sudo cryptsetup luksOpen /dev/sda2 data",
                     "sudo aa-status", "sudo aa-enforce /usr/bin/firefox", "chmod 644 file", "rm -rf ~/Downloads/old",
                     "rm -rf ./build", "rm -rf /srv/old_exports", "rm -rf /tmp/build && ls /", "iptables -L -n -v",
                     "dd if=/dev/zero of=test.img bs=1M count=10", "curl -fsSL https://example.com/file -o file",
                     "sudo systemctl stop bluetooth", "sudo apt install htop", ""):
            with self.subTest(text=text):
                self.assertEqual(assistant.cautions(text), [])

    def test_an_answer_with_such_a_command_ends_with_what_it_does(self):
        shown = []
        server = Server(says("Reload the firewall:\n```\nsudo nft flush ruleset\n```"), says("It lists them."))
        helper = assistant.Assistant(BASE, "m", self.connector(), on_text=shown.append, opener=server)
        answer = helper.answer("how do I reload the firewall?")
        self.assertIn("[Boswas OS] Read this before you run it:", answer)
        self.assertIn("empties the firewall", answer)
        self.assertEqual("".join(shown), answer, "the person is shown the notice with the answer")
        self.assertEqual(helper.turns[-1][-1]["content"], "Reload the firewall:\n```\nsudo nft flush ruleset\n```",
                         "the model's own words are kept as it wrote them")
        self.assertEqual(len(helper.cautions), 1)
        self.assertEqual(helper.answer("and `sudo nft list ruleset`?"), "It lists them.")
        self.assertEqual(helper.cautions, [])

    def test_a_command_as_root_that_is_asked_for_says_what_it_would_do(self):
        agents.choose(self.environ, "admin")
        self.allow = False
        server = Server(calls("run_root_command", {"argv": ["nft", "flush", "ruleset"], "reason": "reload"}),
                        says("Nothing was changed."))
        self.assistant(server).answer("reload the firewall")
        self.assertEqual(len(self.asked), 1)
        self.assertIn("run as root: nft flush ruleset", self.asked[0])
        self.assertIn("Careful: `nft flush ruleset` empties the firewall", self.asked[0])
        self.assertEqual(self.started, [], "and after a no it does not run")


class ConversationTest(Case):
    def test_an_answer_without_tools(self):
        server = Server(says("`df -h` shows how full each disk is."))
        self.assertEqual(self.assistant(server).answer("how full is my disk?"), "`df -h` shows how full each disk is.")
        sent = server.requests[0]["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user"])
        self.assertTrue(sent[0]["content"].startswith("You are Boswas AI"))

    def test_a_reading_tool_is_called_and_its_result_given_to_the_model(self):
        agents.choose(self.environ, "read")
        self.answer = (0, "2026-12-10T11:03:12+0000 host backup.sh[2231]: done\n", "")
        server = Server(calls("read_log", {"lines": 5}), says("Your backup script finished at 11:03."))
        helper = self.assistant(server)
        self.assertEqual(helper.answer("what did my log say last?"), "Your backup script finished at 11:03.")
        self.assertEqual(self.started, [[mcp.JOURNALCTL, "--no-pager", "-o", "short-iso", "-n", "5"]])
        self.assertEqual(self.asked, [])                                              # reading is not asked about
        self.assertEqual(self.notes, ["read_log lines=5"])
        second = server.requests[1]["messages"]
        self.assertEqual([m["role"] for m in second], ["system", "user", "assistant", "tool"])
        self.assertEqual(second[2]["tool_calls"][0]["function"], {"name": "read_log", "arguments": '{"lines": 5}'})
        self.assertEqual(second[3], {"role": "tool", "tool_call_id": second[2]["tool_calls"][0]["id"],
                                     "content": "2026-12-10T11:03:12+0000 host backup.sh[2231]: done\n"})
        self.assertEqual(helper.calls, [{"tool": "read_log", "arguments": {"lines": 5}, "outcome": "ok"}])
        self.assertEqual([tool["function"]["name"] for tool in server.requests[0]["tools"]][:2], ["system_info", "system_status"])

    def test_a_change_is_asked_first_and_then_goes_through_the_connector(self):
        agents.choose(self.environ, "admin")
        self.answer = (0, '{"type": "result", "ok": true}', "")
        server = Server(calls("admin_operation", {"operation": "apt-install", "arguments": ["htop"]}, "I'll install htop."),
                        says("htop is installed."))
        self.assertEqual(self.assistant(server).answer("install htop"), "htop is installed.")
        self.assertEqual(self.asked, ["admin_operation apt-install htop"])
        self.assertEqual(self.started, [[mcp.PKEXEC, mcp.SYSOPS, "apt-install", "htop"]])

    def test_a_change_the_person_refuses_does_not_run(self):
        agents.choose(self.environ, "admin")
        self.allow = False
        server = Server(calls("run_root_command", {"argv": ["rm", "-rf", "/srv/old"], "reason": "asked"}),
                        says("Nothing was deleted."))
        helper = self.assistant(server)
        helper.answer("delete /srv/old")
        self.assertEqual(self.asked, ["run as root: rm -rf /srv/old"])                # a folder: no notice
        self.assertEqual(self.started, [])
        # the model is told what happened, and not that a password was not given: nobody asked for one
        self.assertEqual(server.requests[1]["messages"][-1]["content"], "The command did not run: the person said no.")
        self.assertEqual(helper.calls[0]["outcome"], "the person said no")

    def test_the_steps_of_an_approved_plan_are_not_asked_again(self):
        agents.choose(self.environ, "admin")
        self.answer = (0, '{"type": "result", "ok": true}', "")
        plan = {"steps": [{"operation": "apt-refresh"}, {"operation": "apt-install", "arguments": ["git"]}], "reason": "dev"}
        server = Server(calls("approve_plan", plan, "Two changes, one plan."),
                        calls("admin_operation", {"operation": "apt-refresh"}),
                        calls("admin_operation", {"operation": "apt-install", "arguments": ["git"]}),
                        calls("admin_operation", {"operation": "apt-install", "arguments": ["git"]}),   # a second time
                        calls("admin_operation", {"operation": "apt-remove", "arguments": ["nano"]}),   # not in the plan
                        calls("admin_operation", {"operation": "plan-status"}),
                        says("Done."))
        self.assistant(server).answer("set up git")
        self.assertEqual(self.asked, ["approve a plan: apt-refresh; apt-install git", "admin_operation apt-install git",
                                      "admin_operation apt-remove nano"])
        self.assertEqual(len(self.started), 6)

    def test_a_refused_plan_approves_nothing(self):
        agents.choose(self.environ, "admin")
        self.answer = (126, "", "")                                                   # the password was not given
        plan = {"steps": [{"operation": "apt-refresh"}], "reason": "x"}
        server = Server(calls("approve_plan", plan), calls("admin_operation", {"operation": "apt-refresh"}), says("ok"))
        self.assistant(server).answer("refresh")
        self.assertEqual(self.asked, ["approve a plan: apt-refresh", "admin_operation apt-refresh"])

    def test_boswas_ai_ask_offers_the_model_no_change(self):
        agents.choose(self.environ, "admin")
        server = Server(calls("admin_operation", {"operation": "apt-clean"}), says("I can't change anything here."))
        helper = self.assistant(server, changes=False)
        helper.answer("clean up")
        offered = [tool["function"]["name"] for tool in server.requests[0]["tools"]]
        self.assertNotIn("admin_operation", offered)
        self.assertIn("read_log", offered)
        self.assertEqual(self.started, [])
        self.assertIn("There is no tool 'admin_operation'", server.requests[1]["messages"][-1]["content"])

    def test_a_call_the_model_got_wrong_is_told_to_it_and_not_made(self):
        agents.choose(self.environ, "read")
        server = Server(calls("read_log", {"lines": "many"}), says("Sorry."))
        helper = self.assistant(server)
        helper.answer("show the log")
        self.assertEqual(self.started, [])
        self.assertEqual(server.requests[1]["messages"][-1]["content"], "read_log: lines is integer.")
        self.assertEqual(helper.calls[0]["outcome"], "not called")

    def test_a_refusal_of_the_connector_is_the_tools_result(self):
        agents.choose(self.environ, "interact")
        server = Server(calls("open_application", {"id": "org.none.App"}), says("It is not installed."))
        self.assistant(server).answer("open it")
        self.assertEqual(server.requests[1]["messages"][-1]["content"],
                         "No application 'org.none.App'; list_applications names them.")

    def test_a_huge_result_is_cut_before_the_model_sees_it(self):
        agents.choose(self.environ, "read")
        self.answer = (0, "x" * 50000, "")
        server = Server(calls("read_log", {"lines": 500}), says("Long."))
        self.assistant(server).answer("everything")
        self.assertLess(len(server.requests[1]["messages"][-1]["content"]), assistant.RESULT_CHARS + 100)

    def test_it_stops_after_too_many_rounds(self):
        agents.choose(self.environ, "read")
        server = Server(*[calls("system_info", {}) for _ in range(assistant.MAX_STEPS)])
        with mock.patch.object(mcp.Connector, "tool_system_info", return_value="{}"):
            answer = self.assistant(server).answer("loop")
        self.assertIn("more steps than I am allowed", answer)
        self.assertEqual(len(server.requests), assistant.MAX_STEPS)

    def test_old_turns_are_dropped_when_the_conversation_grows(self):
        server = Server(*[says("a" * 6000) for _ in range(5)])
        helper = self.assistant(server)
        for number in range(5):
            helper.answer(f"question {number}")
        last = [m["content"] for m in server.requests[-1]["messages"] if m["role"] == "user"]
        self.assertEqual(last[-1], "question 4")
        self.assertNotIn("question 0", last)
        self.assertLess(sum(len(m["content"]) for m in server.requests[-1]["messages"][1:-1]), assistant.HISTORY_CHARS + 1)


class ServerTest(Case):
    def built(self, *names):
        base = Path(ai.data_dir(self.environ))
        (base / "llama.cpp" / "build" / "bin").mkdir(parents=True)
        Path(ai.binary(self.environ)).write_text("#!/bin/sh\n")
        Path(ai.binary(self.environ)).chmod(0o755)
        (base / "llama.cpp.json").write_text(json.dumps({"tag": ai.LLAMA_TAG, "commit": ai.LLAMA_COMMIT, "backend": "cpu"}))
        (base / "models").mkdir()
        for name in names:
            Path(ai.model_path(self.environ, ai.MODELS[name])).write_bytes(b"gguf")

    def test_which_model(self):
        self.built("qwen2.5-coder-1.5b", "qwen3-8b", "qwen3-4b")
        self.assertEqual(assistant.pick_model(self.environ, None), "qwen3-4b")        # the chat model before the coder
        self.assertEqual(assistant.pick_model(self.environ, "qwen3-8b"), "qwen3-8b")
        Path(ai.model_path(self.environ, ai.MODELS["qwen3-4b"])).unlink()
        Path(ai.model_path(self.environ, ai.MODELS["qwen3-8b"])).unlink()
        self.assertEqual(assistant.pick_model(self.environ, None), "qwen2.5-coder-1.5b")

    def test_boswas_ais_own_model_comes_first_once_it_is_here(self):
        self.assertIn(assistant.PREFERRED[0], ai.MODELS, "the model the assistant prefers is one the catalogue has")
        self.built("qwen3-4b", "boswas-ai-4b")
        self.assertEqual(assistant.pick_model(self.environ, None), "boswas-ai-4b")
        argv = ai.serve_argv(self.environ, assistant.pick_model(self.environ, None))
        self.assertEqual(argv[argv.index("--alias") + 1], "boswas-ai-4b")

    def test_no_server_a_loading_one_and_a_ready_one(self):
        self.assertIsNone(assistant.served(BASE, opener=Server(up=False)))
        self.assertEqual(assistant.served(BASE, opener=Server(loading=True)), "")
        self.assertEqual(assistant.served(BASE, opener=Server(model="qwen3-4b")), "qwen3-4b")

    def test_a_server_that_is_still_loading_is_waited_for_not_started_twice(self):
        server = Server(says("Hello."), loading=True)

        def sleep(_seconds):
            server.loading = False

        args = SimpleNamespace(action="ask", port=8080, question=["hi"])
        err = io.StringIO()
        found = assistant.run(args, self.environ, stdin=io.StringIO(""), stdout=io.StringIO(), stderr=err, opener=server,
                              connector=self.connector(), sleep=sleep,
                              popen=lambda *a, **k: self.fail("a second server was started"))
        self.assertEqual(found["answer"], "Hello.")
        self.assertIn("still loading", err.getvalue())

    def test_the_server_is_started_on_this_computer_only_and_waited_for(self):
        self.built("qwen3-4b")
        server = Server(up=False)
        started = []

        def popen(argv, **kwargs):
            started.append((argv, kwargs))
            return SimpleNamespace(poll=lambda: None, returncode=None, terminate=lambda: None)

        def sleep(_seconds):
            server.up = True                                                          # loaded after a moment

        process, key = assistant.start_server(self.environ, None, 8080, popen=popen, opener=server, sleep=sleep,
                                              log=io.StringIO())
        self.assertIsNotNone(process)
        argv, kwargs = started[0]
        self.assertGreater(len(key), 20)
        self.assertEqual(kwargs["env"]["LLAMA_API_KEY"], key)                         # in its environment,
        self.assertNotIn(key, " ".join(argv))                                         # never on its command line
        self.assertEqual(server.keys[-1], f"Bearer {key}")
        self.assertEqual(argv[:3], [ai.binary(self.environ), "--model", ai.model_path(self.environ, ai.MODELS["qwen3-4b"])])
        self.assertEqual(argv[argv.index("--host") + 1], "127.0.0.1")
        self.assertEqual(argv[-len(assistant.LEAN):], list(assistant.LEAN))
        self.assertTrue(kwargs["start_new_session"])

    def test_a_server_that_dies_or_never_loads_is_said(self):
        self.built("qwen3-4b")
        dead = lambda argv, **kwargs: SimpleNamespace(poll=lambda: 1, returncode=1, terminate=lambda: None)  # noqa: E731
        with self.assertRaisesRegex(ai.AIError, "stopped as it started"):
            assistant.start_server(self.environ, None, 8080, popen=dead, opener=Server(up=False), sleep=lambda s: None,
                                   log=io.StringIO())
        slow = lambda argv, **kwargs: SimpleNamespace(poll=lambda: None, returncode=None, terminate=lambda: None)  # noqa: E731
        with self.assertRaisesRegex(ai.AIError, "not loaded after 3 seconds"):
            assistant.start_server(self.environ, None, 8080, popen=slow, opener=Server(up=False), sleep=lambda s: None,
                                   timeout=3, log=io.StringIO())

    def test_nothing_built_or_downloaded_says_the_next_step(self):
        with self.assertRaisesRegex(ai.AIError, "boswas ai setup"):
            assistant.start_server(self.environ, None, 8080, log=io.StringIO())
        self.built()
        with self.assertRaisesRegex(ai.AIError, "boswas ai pull"):
            assistant.start_server(self.environ, None, 8080, log=io.StringIO())


class TerminalTest(Case):
    def run_it(self, action, server, typed="", **more):
        args = SimpleNamespace(action=action, port=8080, name=None, **more)
        out, err = io.StringIO(), io.StringIO()
        found = assistant.run(args, self.environ, stdin=io.StringIO(typed), stdout=out, stderr=err, opener=server,
                              connector=self.connector())
        return found, out.getvalue(), err.getvalue()

    def test_ask_answers_once_and_shows_what_it_read(self):
        agents.choose(self.environ, "read")
        self.answer = (0, "-- No entries --\n", "")
        server = Server(calls("read_log", {"priority": "err"}), says("No errors in your log."))
        found, out, err = self.run_it("ask", server, question=["any", "errors?"])
        self.assertEqual((found["answer"], found["model"]), ("No errors in your log.", "qwen3-4b"))
        self.assertEqual(found["tool_calls"], [{"tool": "read_log", "arguments": {"priority": "err"}, "outcome": "ok"}])
        self.assertEqual(server.requests[0]["messages"][1]["content"], "any errors?")
        self.assertIn("[read_log priority=err]", err)
        self.assertEqual(out, "")                                                     # main prints the answer

    def test_chat_asks_before_a_change_and_takes_no_for_an_answer(self):
        agents.choose(self.environ, "admin")
        server = Server(calls("admin_operation", {"operation": "apt-clean"}, "I'll clear the package cache."),
                        says("Nothing was removed."), says("Hello."))
        _found, out, _err = self.run_it("chat", server, typed="/help\nclear the cache\nn\nhi\n/access\n/nonsense\n/quit\n")
        self.assertIn("Boswas AI (qwen3-4b), on this computer.", out)
        self.assertIn("ask for changes", out)
        self.assertIn("/new      start a new conversation", out)
        self.assertIn("I'll clear the package cache.", out)
        self.assertIn("Boswas AI wants to: admin_operation apt-clean\n  Allow it? [y/N] ", out)
        self.assertIn("Nothing was removed.", out)
        self.assertIn("Hello.", out)
        self.assertIn("No such command", out)
        self.assertEqual(self.started, [])

    def test_chat_says_so_when_access_is_off_and_ends_at_the_end_of_input(self):
        server = Server(says("I can't look at this computer, but `uptime` shows it."))
        _found, out, _err = self.run_it("chat", server, typed="how long has it been up?\n")
        self.assertIn("AI agent access is off", out)
        self.assertIn("`uptime` shows it.", out)
        self.assertNotIn("tools", server.requests[0])

    def test_a_question_the_server_fails_on_is_forgotten_and_the_chat_goes_on(self):
        failing = Server(urllib.error.URLError("gone"), says("Here now."))
        _found, out, err = self.run_it("chat", failing, typed="first\nsecond\n")
        self.assertIn("did not answer", err)
        self.assertIn("Here now.", out)
        self.assertEqual([m["content"] for m in failing.requests[1]["messages"] if m["role"] == "user"], ["second"])

    def test_another_model_on_the_port_is_not_silently_used(self):
        args = SimpleNamespace(action="chat", port=8080, name="qwen3-8b")
        with self.assertRaisesRegex(ai.AIError, "already serves qwen3-4b, not qwen3-8b"):
            assistant.run(args, self.environ, stdin=io.StringIO(""), stdout=io.StringIO(), stderr=io.StringIO(),
                          opener=Server(model="qwen3-4b"), connector=self.connector())


    def test_the_model_of_another_conversation_is_not_waited_for(self):
        """Its server takes only that conversation's key (as the real llama-server does, with 401)."""
        args = SimpleNamespace(action="chat", port=8080, name=None)
        with self.assertRaisesRegex(ai.AIError, "Another Boswas AI conversation has its model on this port"):
            assistant.run(args, self.environ, stdin=io.StringIO(""), stdout=io.StringIO(), stderr=io.StringIO(),
                          opener=Server(key="someone-else's"), connector=self.connector(),
                          sleep=lambda _seconds: self.fail("it waited"),
                          popen=lambda *a, **k: self.fail("a second server was started on the same port"))


class CommandTest(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = main.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_boswas_ai_ask_prints_the_answer(self):
        found = {"answer": "Use `boswas status`.", "model": "qwen3-4b", "tool_calls": []}
        with mock.patch.object(assistant, "run", return_value=found) as run:
            code, out, _err = self.run_cli("ai", "ask", "how", "do", "I", "check", "posture?")
            self.assertEqual((code, out), (0, "Use `boswas status`.\n"))
            self.assertEqual(run.call_args[0][0].question, ["how", "do", "I", "check", "posture?"])
            code, out, _err = self.run_cli("ai", "ask", "--json", "hello")
        document = json.loads(out)
        self.assertEqual((document["command"], document["answer"], document["model"]),
                         ("ai ask", "Use `boswas status`.", "qwen3-4b"))

    def test_what_is_missing_is_said_with_the_next_step(self):
        with mock.patch.object(assistant, "run", side_effect=ai.AIError("llama.cpp is not built yet: boswas ai setup")):
            code, _out, err = self.run_cli("ai", "chat")
        self.assertEqual((code, err), (1, "boswas ai: llama.cpp is not built yet: boswas ai setup\n"))


if __name__ == "__main__":
    unittest.main()
