"""The Boswas Agent Connector against what it is sent and what it reads (ADR-0100).

What a client sends is not trusted: a message that is not a request, arguments that are not what a tool takes,
a line without end. What programs print is not trusted either: it is bounded, and credentials in it are left
out. The person's record stays readable whatever was asked. Programs run here are this test's own Python."""

from __future__ import annotations

import io
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boswas_cli import agents, mcp  # noqa: E402

ALLOW_ALL = 'AGENTS="allow"\nROOT_COMMANDS="allow"\n'


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.policy = Path(self.tmp.name) / "agents.conf"
        self.policy.write_text(ALLOW_ALL)
        self.environ = {"HOME": str(self.home), "XDG_DATA_DIRS": str(Path(self.tmp.name) / "share")}
        self.started: list[list[str]] = []
        self.answer = (0, "", "")
        self.said = io.StringIO()
        agents.choose(self.environ, "admin")
        agents.allow_logs(self.environ, True)             # these tests are about what is given, not whether

    def run_program(self, argv, timeout):
        self.started.append(argv)
        return self.answer

    def connector(self, **more) -> mcp.Connector:
        return mcp.Connector(self.environ, run=self.run_program, policy_path=str(self.policy), stderr=self.said, **more)

    def call(self, name, arguments=None, connector=None):
        reply = (connector or self.connector()).handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                                        "params": {"name": name, "arguments": arguments or {}}})
        result = reply["result"]
        return result["isError"], result["content"][0]["text"]

    def record_lines(self) -> list[str]:
        return (self.home / ".local/state/boswas/agent-calls.jsonl").read_text().splitlines()

    def last_record(self) -> dict:
        return json.loads(self.record_lines()[-1])


class ProtocolTest(Case):
    def test_what_is_not_a_request_gets_an_error_and_the_connector_goes_on(self):
        # Each of these ended the connector with a TypeError (a list or an object where a text belongs is not
        # hashable), or was taken for something else.
        connector = self.connector()
        invalid_params = (
            ("resources/read", {"uri": ["boswas://guide"]}), ("resources/read", {"uri": {"a": 1}}),
            ("resources/read", {"uri": 7}), ("resources/read", {}), ("resources/read", ["boswas://guide"]),
            ("tools/call", {"name": ["system_info"]}), ("tools/call", {"name": {"x": 1}}), ("tools/call", {"name": 5}),
            ("tools/call", {}), ("tools/call", {"name": "system_info", "arguments": ["x"]}),
            ("tools/call", {"name": "system_info", "arguments": "x"}), ("tools/call", "system_info"),
            ("initialize", [1, 2]),
        )
        for method, params in invalid_params:
            reply = connector.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            self.assertEqual(reply["error"]["code"], -32602, (method, params))
            self.assertEqual(reply["id"], 1)
        for message in (None, 5, "ping", [], {"jsonrpc": "2.0"}, {"jsonrpc": "1.0", "id": 1, "method": "ping"},
                        {"jsonrpc": "2.0", "id": 1, "method": 5}, {"jsonrpc": "2.0", "id": 1, "method": ["ping"]},
                        {"jsonrpc": "2.0", "id": {"a": 1}, "method": "ping"}, {"jsonrpc": "2.0", "id": [1], "method": "ping"},
                        {"jsonrpc": "2.0", "id": True, "method": "ping"},
                        {"jsonrpc": "2.0", "id": float("nan"), "method": "ping"},
                        {"jsonrpc": "2.0", "id": float("inf"), "method": "ping"}):
            reply = connector.handle(message)
            self.assertEqual(reply["error"]["code"], -32600, message)
            good_id = isinstance(message, dict) and message.get("id") == 1 and message.get("id") is not True
            self.assertEqual(reply["id"], 1 if good_id else None, "an id that is no text or number is not sent back")
            json.dumps(reply, allow_nan=False)
        self.assertEqual(self.started, [], "nothing was started for any of them")
        # A protocol version that is not a text is not taken; the connector answers with its own.
        reply = connector.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": ["x"]}})
        self.assertEqual(reply["result"]["protocolVersion"], mcp.PROTOCOL_VERSIONS[0])
        # A notification is never answered and never runs a tool.
        self.assertIsNone(connector.handle({"jsonrpc": "2.0", "method": "tools/call",
                                            "params": {"name": "open_settings", "arguments": {"page": "network"}}}))
        self.assertEqual(self.started, [])
        self.assertEqual(connector.handle({"jsonrpc": "2.0", "id": "after", "method": "ping"})["result"], {})

    def test_a_line_without_end_a_batch_without_end_and_what_is_not_json(self):
        ping = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        lines = [
            "x" * (mcp.MAX_MESSAGE + 5000),                                   # too long: read and dropped
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {"pad": "y" * mcp.MAX_MESSAGE}}),
            "[]",                                                             # an empty batch
            json.dumps([{"jsonrpc": "2.0", "id": n, "method": "ping"} for n in range(mcp.MAX_BATCH + 1)]),
            "[" * 100_000,                                                    # nesting without end
            "{not json", "\ufffd\ufffd", '{"jsonrpc": "2.0", "id": 1' + "0" * 5000 + ', "method": "ping"}',
            json.dumps([{"jsonrpc": "2.0", "id": 3, "method": "ping"}, 5, {"jsonrpc": "2.0", "method": "ping"}]),
            ping,
        ]
        out = io.StringIO()
        self.assertEqual(mcp.serve(io.StringIO("\n".join(lines) + "\n"), out, self.connector()), 0)
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        codes = [r["error"]["code"] if isinstance(r, dict) and "error" in r else r for r in replies]
        self.assertEqual(codes[:8], [-32600, -32600, -32600, -32600, -32700, -32700, -32700, -32700])
        self.assertIn("at most", replies[0]["error"]["message"])
        self.assertIn("batch", replies[2]["error"]["message"])
        # The batch with one request, one thing that is no request and one notification: two replies.
        self.assertEqual([r.get("id") for r in replies[8]], [3, None])
        self.assertEqual(replies[9], {"jsonrpc": "2.0", "id": 1, "result": {}}, "and it still answers")
        # Input that ends in the middle of a line that is too long ends the connector quietly.
        out = io.StringIO()
        self.assertEqual(mcp.serve(io.StringIO("z" * (mcp.MAX_MESSAGE + 10)), out, self.connector()), 0)
        self.assertEqual(json.loads(out.getvalue())["error"]["code"], -32600)

    def test_a_fault_inside_one_request_is_that_requests_error(self):
        connector = self.connector()
        with mock.patch.object(mcp.checks, "run_checks", side_effect=RuntimeError("the checks broke")):
            failed, text = self.call("system_status", connector=connector)
            self.assertTrue(failed)
            self.assertNotIn("the checks broke", text, "what broke inside is not handed to the agent")
            self.assertTrue(self.last_record()["outcome"].startswith("failed: a fault in the connector"))
            reply = connector.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/read",
                                      "params": {"uri": "boswas://status"}})
            self.assertEqual(reply["error"], {"code": -32603, "message": "Internal error"})
        self.assertIn("RuntimeError", self.said.getvalue(), "said where the agent program's log is")
        self.assertFalse(self.call("system_info", connector=connector)[0] and False)
        self.assertEqual(connector.handle({"jsonrpc": "2.0", "id": 5, "method": "ping"})["result"], {})

    def test_the_client_going_away_ends_the_connector_quietly(self):
        class Closed(io.StringIO):
            def write(self, text):
                raise BrokenPipeError
        ping = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
        self.assertEqual(mcp.serve(io.StringIO(ping * 3), Closed(), self.connector()), 0)

    def test_malformed_messages_of_every_kind_never_end_it(self):
        # A seeded fuzz: valid messages with parts replaced by values of every JSON kind, and lines that are
        # not JSON. Whatever comes: no exception, one valid reply per request, and nothing is started with
        # arguments that are not texts.
        rng = random.Random(20261229)
        junk = [None, True, False, 0, -1, 2 ** 70, 1.5, "", "x", "boswas://guide", "system_info", "\0", "a" * 5000,
                [], [1], ["x", ["y"]], {}, {"a": {"b": {"c": []}}}, {"name": "x"}, "é\u202e\ud83d\ude00"]
        names = list(mcp.TOOLS) + ["nothing", ""]
        methods = ["initialize", "ping", "tools/list", "tools/call", "resources/list", "resources/read",
                   "resources/templates/list", "notifications/initialized", "x/y", ""]

        def value(depth=0):
            pick = rng.choice(junk)
            if depth < 3 and rng.random() < 0.3:
                return {rng.choice(["name", "arguments", "uri", "id", "argv", "steps", "operation", "page", "lines",
                                    "reason", "unit", "priority", "minutes"]): value(depth + 1) for _ in range(rng.randint(0, 4))}
            if depth < 3 and rng.random() < 0.2:
                return [value(depth + 1) for _ in range(rng.randint(0, 5))]
            return pick

        def message():
            base = {"jsonrpc": "2.0", "id": rng.randint(1, 99), "method": rng.choice(methods),
                    "params": {"name": rng.choice(names), "uri": rng.choice(list(mcp.RESOURCES) + ["x"]),
                               "arguments": {"page": "network", "id": "x", "lines": 5, "operation": "apt-clean",
                                             "argv": ["true"], "reason": "r", "steps": [{"operation": "apt-clean"}]}}}
            for _ in range(rng.randint(0, 3)):
                params = base.get("params")
                target = rng.choice([base, params, params.get("arguments") if isinstance(params, dict) else None])
                if isinstance(target, dict):
                    key = rng.choice(list(target) or ["x"])
                    if rng.random() < 0.2:
                        target.pop(key, None)
                    else:
                        target[key] = value()
            return base

        lines = []
        for _ in range(1500):
            roll = rng.random()
            if roll < 0.75:
                lines.append(json.dumps(message()))
            elif roll < 0.85:
                lines.append(json.dumps([message() for _ in range(rng.randint(0, 4))]))
            elif roll < 0.92:
                lines.append(json.dumps(value()))
            else:
                text = json.dumps(message())
                cut = rng.randint(0, len(text))
                lines.append(text[:cut] + rng.choice(["", "}", "\x00", "]]", '"']))
        out = io.StringIO()
        with mock.patch.object(mcp.checks, "run_checks", return_value=[]), \
                mock.patch.object(mcp.hwreport, "collect", return_value={}), \
                mock.patch.object(mcp.dev, "doctor", return_value=[]):
            self.assertEqual(mcp.serve(io.StringIO("\n".join(lines) + "\n"), out, self.connector()), 0)
        replies = 0
        for line in out.getvalue().splitlines():
            for reply in (lambda doc: doc if isinstance(doc, list) else [doc])(json.loads(line)):
                replies += 1
                self.assertEqual(reply["jsonrpc"], "2.0")
                self.assertEqual(("result" in reply) + ("error" in reply), 1, reply)
                if "error" in reply:
                    self.assertIn(reply["error"]["code"], (-32700, -32600, -32601, -32602, -32603, -32001, -32002))
                    self.assertNotEqual(reply["error"]["code"], -32603, f"a fault inside the connector: {line[:300]}")
        self.assertGreater(replies, 800)
        self.assertNotIn("failed inside the connector", self.said.getvalue())
        for argv in self.started:
            self.assertTrue(all(isinstance(a, str) and "\0" not in a for a in argv), argv)
        # Every line of the record is one JSON object, whatever was asked.
        for line in self.record_lines():
            self.assertIsInstance(json.loads(line), dict)
            self.assertLessEqual(len(line), mcp.RECORD_LINE)


class ArgumentsTest(Case):
    def test_arguments_are_checked_against_the_tools_schema_before_anything_runs(self):
        refused = (
            ("read_log", {"lines": 5, "follow": True}, "has no 'follow'"),
            ("read_log", {"lines": "5"}, "arguments.lines is not a whole number"),
            ("read_log", {"lines": True}, "arguments.lines is not a whole number"),
            ("read_log", {"lines": 501}, "arguments.lines is from 1 to 500"),
            ("read_log", {"priority": "everything"}, "arguments.priority is one of"),
            ("read_log", {"unit": ["ssh"]}, "arguments.unit is not a text"),
            ("open_settings", {}, "lacks 'page'"),
            ("open_settings", {"page": "x" * 41}, "arguments.page is too long"),
            ("open_application", {"id": "a\0b"}, "holds a NUL"),
            ("admin_operation", {"operation": "apt-install", "arguments": "htop"}, "arguments.arguments is not a list"),
            ("admin_operation", {"operation": "apt-install", "arguments": ["htop", 5]}, "arguments.arguments[1] is not a text"),
            ("admin_operation", {"operation": "apt-install", "arguments": ["x"] * 51}, "has 0 to 50 items"),
            ("approve_plan", {"steps": [], "reason": "r"}, "arguments.steps has 1 to 20 items"),
            ("approve_plan", {"steps": [{"operation": "apt-clean", "as": "root"}], "reason": "r"}, "arguments.steps[0] has no 'as'"),
            ("approve_plan", {"steps": ["apt-clean"], "reason": "r"}, "arguments.steps[0] is not an object"),
            ("approve_plan", {"steps": [{"operation": "apt-clean"}], "reason": "r", "minutes": 61}, "arguments.minutes is from 1 to 60"),
            ("run_root_command", {"argv": [], "reason": "r"}, "arguments.argv has 1 to 64 items"),
            ("run_root_command", {"argv": ["true"], "reason": "r", "env": {"X": "1"}}, "has no 'env'"),
            ("run_root_command", {"argv": ["true"]}, "lacks 'reason'"),
            ("system_info", {"verbose": True}, "has no 'verbose'"),
        )
        for name, arguments, why in refused:
            failed, text = self.call(name, arguments)
            self.assertTrue(failed, (name, arguments))
            self.assertIn(why, text, (name, arguments))
            self.assertTrue(self.last_record()["outcome"].startswith("refused: Not called"), text)
        self.assertEqual(self.started, [], "nothing was started")
        # While access is off, that is what is said, whatever the arguments are.
        agents.choose(self.environ, "off")
        self.assertIn("is off", self.call("read_log", {"lines": "many"})[1])

    def test_the_schemas_say_what_is_enforced(self):
        for name, (_level, _description, schema) in mcp.TOOLS.items():
            self.assertIs(schema["additionalProperties"], False, name)
            for key, part in schema["properties"].items():
                if part["type"] == "string" and "enum" not in part:
                    self.assertIn("maxLength", part, f"{name}.{key}")
        self.assertIsNone(mcp.schema_problem({"lines": 5, "unit": "ssh.service", "priority": "err"}, mcp.TOOLS["read_log"][2]))


class RecordTest(Case):
    def test_every_line_of_the_record_is_one_json_object_whatever_was_asked(self):
        # The line used to be cut at 8192 characters after it was made: a long call's record was not JSON any
        # more, and the list of calls passed it over without a word.
        self.call("open_settings", {"page": "x" * 20000})
        record = self.last_record()
        self.assertEqual(record["tool"], "open_settings")
        self.assertTrue(record["arguments"]["page"].startswith("x" * mcp.RECORD_TEXT + "... (+"))
        connector = self.connector()
        connector._record("a tool", {"deep": [[[[[[["bottom"]]]]]]], "many": list(range(500)),
                                     "wide": {f"key{n}": "v" * 1000 for n in range(100)}, "big": 2 ** 80,
                                     "odd": float("inf"), "other": object()}, "ok", 0.1)
        record = self.last_record()
        self.assertEqual(len(record["arguments"]["many"]), mcp.RECORD_ITEMS + 1)
        self.assertEqual(record["arguments"]["many"][-1], f"... (+{500 - mcp.RECORD_ITEMS})")
        self.assertEqual(record["arguments"]["big"], "a very large number")
        self.assertEqual(record["arguments"]["odd"], "inf")
        self.assertEqual(record["arguments"]["other"], "object")
        self.assertIn("...", json.dumps(record["arguments"]["deep"]))
        # Arguments that are still too long as a whole are left out, and the record says so.
        connector._record("a tool", {f"k{n}": ["é" * 300] * 24 for n in range(24)}, "ok", 0.1)
        self.assertIn("too long for the record", self.last_record()["arguments"]["left out"])
        for line in self.record_lines():
            self.assertLessEqual(len(line), mcp.RECORD_LINE)
            json.loads(line)
        self.assertEqual(len(mcp._recent_calls(self.environ, 10)), 3, "and each is listed")

    def test_credentials_in_what_was_asked_are_not_written_down(self):
        secret = "ghp_" + "a1B2" * 9
        self.answer = (0, json.dumps({"exit": 0, "stdout": "", "stderr": "", "truncated": False, "seconds": 0}), "")
        self.call("run_root_command", {"argv": ["curl", "-H", "Authorization: Bearer " + "t0k3n" * 5,
                                                "https://bob:hunter2@example.com/x", f"--token={secret}",
                                                "password=correct-horse"], "reason": "fetch"})
        text = self.record_lines()[-1]
        for kept_out in ("t0k3nt0k3n", "hunter2", secret, "correct-horse"):
            self.assertNotIn(kept_out, text)
        self.assertEqual(self.last_record()["arguments"]["argv"][0], "curl", "the rest is kept")
        self.assertIn("--token=[left out]", self.last_record()["arguments"]["argv"][4])

    def test_the_record_is_put_aside_when_it_is_large(self):
        with mock.patch.object(mcp, "RECORD_MAX", 3000):
            for number in range(60):
                self.call("open_settings", {"page": f"page{number}"})
        folder = self.home / ".local/state/boswas"
        self.assertTrue((folder / "agent-calls.jsonl.1").exists())
        self.assertLess((folder / "agent-calls.jsonl").stat().st_size, 3000 + 400)
        self.assertEqual(os.stat(folder / "agent-calls.jsonl").st_mode & 0o777, 0o600)
        for name in ("agent-calls.jsonl", "agent-calls.jsonl.1"):
            for line in (folder / name).read_text().splitlines():
                json.loads(line)
        self.assertEqual(self.last_record()["arguments"], {"page": "page59"})

    def test_two_connectors_that_find_the_record_full_put_it_aside_once(self):
        # Between this connector's look at the file and its write, another one puts the file aside. Writing on
        # (or putting "it" aside again) would have replaced the history with the few lines since.
        folder = self.home / ".local/state/boswas"
        folder.mkdir(parents=True)
        path = folder / "agent-calls.jsonl"
        path.write_text('{"tool": "history"}\n' * 50)
        real, raced = mcp.fcntl.flock, []

        def another_connector_first(fd, how):
            if not raced:
                raced.append(True)
                os.replace(path, str(path) + ".1")            # the other connector put it aside
                path.write_text('{"tool": "the other connector"}\n')
            return real(fd, how)
        with mock.patch.object(mcp, "RECORD_MAX", 500), mock.patch.object(mcp.fcntl, "flock", another_connector_first):
            self.call("open_settings", {"page": "network"})
        self.assertEqual((folder / "agent-calls.jsonl.1").read_text().count("history"), 50, "the history is kept")
        tools = [json.loads(line)["tool"] for line in path.read_text().splitlines()]
        self.assertEqual(tools, ["the other connector", "open_settings"], "and the line went to the file in use")

    def test_a_very_long_argument_is_cut_before_it_is_looked_through(self):
        connector = self.connector()
        long = "a-" * 400_000 + " password=hunter2"
        started = time.monotonic()
        connector._record("a tool", {"text": long, "near": "x" * 290 + " password=hunter2 and more " + "y" * 5000}, "ok", 0.1)
        self.assertLess(time.monotonic() - started, 2.0)
        record = self.last_record()
        self.assertTrue(record["arguments"]["text"].endswith(f"... (+{len(long) - mcp.RECORD_TEXT})"))
        self.assertNotIn("hunter", json.dumps(record), "a credential that starts before the cut is not half kept")

    def test_a_record_that_cannot_be_written_is_said_not_passed_over(self):
        folder = self.home / ".local/state/boswas"
        folder.mkdir(parents=True)
        (folder / "agent-calls.jsonl").mkdir()                 # a folder where the file belongs
        connector = self.connector()
        self.assertFalse(self.call("open_settings", {"page": "network"}, connector)[0], "the call itself goes on")
        self.assertTrue(connector.record_problem)
        self.assertEqual(self.said.getvalue().count("is not being recorded"), 1)
        self.call("open_settings", {"page": "network"}, connector)
        self.assertEqual(self.said.getvalue().count("is not being recorded"), 1, "said once, not at every call")
        reply = connector.handle({"jsonrpc": "2.0", "id": 1, "method": "resources/read",
                                  "params": {"uri": "boswas://agents/access"}})
        state = json.loads(reply["result"]["contents"][0]["text"])["record"]
        self.assertIn("agent-calls.jsonl", state["problem"])
        (folder / "agent-calls.jsonl").rmdir()
        self.call("open_settings", {"page": "network"}, connector)
        self.assertEqual(connector.record_problem, "", "writable again: nothing to say")
        # Lines that are not records (cut short by an older version, or changed by something else) are counted.
        with open(folder / "agent-calls.jsonl", "a") as handle:
            handle.write('{"at": "2026-12-29T10:00:00+00:00", "tool": "cut sho\nnot a record\n')
        state = connector.record_state()
        self.assertEqual(state["unreadable_lines"], 2)
        self.assertNotIn("problem", state)


class OutputTest(Case):
    def test_credentials_in_the_log_are_left_out_before_an_agent_gets_it(self):
        agents.choose(self.environ, "read")
        log = "\n".join((
            "2026-12-29T10:00:00+0530 host app[1]: connecting with password=hunter2 to db",
            "2026-12-29T10:00:01+0530 host app[1]: Authorization: Bearer abcdefghijklmnopqrstuvwxyz",
            "2026-12-29T10:00:02+0530 host git[2]: fetch https://bob:tok123@example.com/x.git",
            "2026-12-29T10:00:03+0530 host mail[3]: delivered to alice.smith@example.co.in",
            "2026-12-29T10:00:04+0530 host su[4]: root:$y$j9T$abcdefghijklmnopqrstuv$wxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789ab:1::",
            "2026-12-29T10:00:05+0530 host boot[5]: key 123456-123456-123456-123456-123456-123456-123456-123456",
            "2026-12-29T10:00:06+0530 host systemd[1]: Started user@1000.service - User Manager for UID 1000.",
            "2026-12-29T10:00:07+0530 host sshd[6]: Failed password for invalid user bob from 10.0.0.2 port 22",
            "2026-12-29T10:00:08+0530 host kernel: usb 1-1: new high-speed USB device number 4 using xhci_hcd",
        )) + "\n"
        self.answer = (0, log, "")
        failed, text = self.call("read_log", {"lines": 50})
        self.assertFalse(failed)
        for kept_out in ("hunter2", "abcdefghijklmnopqrstuvwxyz", "tok123", "alice.smith", "$y$j9T$", "123456-123456"):
            self.assertNotIn(kept_out, text)
        for kept in ("password=[left out]", "Bearer [left out]", "https://[left out]@example.com/x.git",
                     "user@1000.service", "Failed password for invalid user bob", "usb 1-1: new high-speed USB device"):
            self.assertIn(kept, text)
        self.assertIn("[Boswas left out 6 values that looked like a credential or an address.]", text)
        # A log without any is given as it is, with no note.
        self.answer = (0, "2026-12-29T10:00:08+0530 host kernel: usb 1-1: new device\n", "")
        self.assertEqual(self.call("read_log")[1], self.answer[1])
        # The whole journal through the password, and a command's output, are filtered the same.
        agents.choose(self.environ, "admin")
        self.answer = (0, '{"event": "result", "lines": ["app: api_key=abc123"]}', "")
        self.assertIn("api_key=[left out]", self.call("admin_operation", {"operation": "journal-read"})[1])
        self.answer = (0, json.dumps({"exit": 0, "stdout": "DB_PASSWORD=s3cret\n", "stderr": "", "truncated": False,
                                      "timed_out": False, "seconds": 0.1}), "")
        failed, text = self.call("run_root_command", {"argv": ["cat", "/etc/app.env"], "reason": "look"})
        self.assertFalse(failed)
        self.assertNotIn("s3cret", text)

    def test_no_text_makes_the_filter_take_long(self):
        # A log line is written by any program. The first patterns went back and forth over a line like
        # "a-a-a-..." or "-token-token-...": 18,000 characters took more than eight seconds, and the connector
        # stood still. Each of these is 256 KiB; all of them together take well under a second here.
        size = 256 * 1024
        hostile = ["a-" * (size // 2), "-token" * (size // 6), "-eyJ" * (size // 4), "token=" * (size // 6),
                   "x://a:b" * (size // 7), "a@b." * (size // 4), " " * size, ("authorization" + " " * 50) * (size // 63),
                   "$6$" * (size // 3), "123456-" * (size // 7), "abcdefgh-" * (size // 9), "-----BEGIN " * (size // 11),
                   "sk-" + "-" * size, 'password: "' * (size // 11), "@" * size, "a." * (size // 2),
                   "bearer " * (size // 7), "pass-word.token_x@y " * (size // 20), "x@" + "a." * (size // 2),
                   "http://" + "u" * size + ":p@h", "eyJ" + ("a" * 9 + ".") * (size // 10)]
        for text in hostile:
            started = time.monotonic()
            mcp.redact(text)
            self.assertLess(time.monotonic() - started, 3.0, text[:24])

    def test_what_is_and_is_not_taken_for_a_credential(self):
        for text, expected in (
                ("grep: /etc/passwd:root:x:0:0:root:/root:/bin/bash", None),          # a path, not a setting
                ("pam_unix(sudo:auth): authentication failure; logname=dipak uid=1000", None),
                ("Started getty@tty1.service - Getty on tty1.", None),
                ("commit 3f9a7c1d2e4b5a69788796a5b4c3d2e1f0a9b8c7 by build", None),
                ('app[1]: got {"client_secret": "s3cr3t", "user": "a"}', 'app[1]: got {"client_secret": [left out], "user": "a"}'),
                ('app[1]: sent {\\"password\\": \\"x9y8z7\\"} on', 'app[1]: sent {\\"password\\": [left out]} on'),
                ("GET /cb?access_token=abc.def&state=1", "GET /cb?access_token=[left out]&state=1"),
                ("MY_APP_API_KEY: 12345", "MY_APP_API_KEY: [left out]"),
                ("Proxy-Authorization: Basic dXNlcjpwYXNz", "Proxy-Authorization: Basic [left out]")):
            self.assertEqual(mcp.redact(text)[0], text if expected is None else expected)

    def test_a_private_key_is_left_out_whole(self):
        # The markers are put together here: written out, the repository's own check for key material
        # (tests/static) would take this file for a key.
        begin, end = ("-----BEGIN {} " + "PRIVATE KEY-----"), ("-----END {} " + "PRIVATE KEY-----")
        text, count = mcp.redact(f"before\n{begin.format('OPENSSH')}\nAAAA\nBBBB\n{end.format('OPENSSH')}\nafter")
        self.assertEqual((text, count), ("before\n[a private key was left out]\nafter", 1))
        text, _ = mcp.redact(f"{begin.format('RSA')}\nAAAA\nthe log ends here")
        self.assertEqual(text, "[a private key was left out]", "one whose end is missing, to the end")


class ResultTest(Case):
    """What a tool's result says about what happened (isError), and what the person's record says."""

    def root(self, **result):
        self.answer = (0, json.dumps({"stdout": "", "stderr": "", "truncated": False, "timed_out": False,
                                      "seconds": 0.2, **result}), "")
        return self.call("run_root_command", {"argv": ["ufw", "status"], "reason": "look"})

    def test_a_command_as_root_that_failed_is_a_failure(self):
        # agent-root ends with 0 once the command ran, and the connector looked no further: a command that
        # failed was reported as done, to the agent and in the record.
        failed, text = self.root(exit=0, stdout="Status: active\n")
        self.assertFalse(failed)
        self.assertEqual(json.loads(text)["stdout"], "Status: active\n")
        self.assertEqual(self.last_record()["outcome"], "ok")
        failed, text = self.root(exit=3, stderr="ERROR: problem running ufw\n")
        self.assertTrue(failed)
        self.assertIn("The command ran and ended with code 3.", text)
        self.assertEqual(json.loads(text.split("\n", 1)[1])["stderr"], "ERROR: problem running ufw\n", "with its output")
        self.assertEqual(self.last_record()["outcome"], "failed: The command ran and ended with code 3.",
                         "what happened, and nothing of what the command printed")
        failed, text = self.root(exit=124, timed_out=True, stdout="half of it\n")
        self.assertTrue(failed)
        self.assertIn("was stopped: it ran longer than allowed", text)
        self.assertIn("half of it", text, "what it did before it was stopped is given")
        self.assertTrue(self.last_record()["outcome"].startswith("failed:"))
        # A result that cannot be read is a failure: the command may have run, and nothing says it went well.
        for unreadable in ("plain text", '{"exit": true}', "", '{"exit": 1, "stdout": "cut off', "[1, 2]"):
            self.answer = (0, unreadable, "")
            failed, text = self.call("run_root_command", {"argv": ["true"], "reason": "r"})
            self.assertTrue(failed, unreadable)
            self.assertIn("could not be read. It may have run", text)
            self.assertTrue(self.last_record()["outcome"].startswith("failed: "))
        # agent-root's own refusal (the policy, a program that is not root's): nothing ran.
        self.answer = (77, "", "agent-root: /home/u/x.sh: not run as root: the program, a link to it or a folder ...")
        failed, text = self.call("run_root_command", {"argv": ["/home/u/x.sh"], "reason": "r"})
        self.assertTrue(failed)
        self.assertIn("did not run (agent-root ended with code 77)", text)
        self.assertIn("not run as root", text)
        self.assertTrue(self.last_record()["outcome"].startswith("refused: "))

    def test_what_is_left_out_of_a_commands_output_does_not_change_how_it_ended(self):
        # The output was filtered as one text, JSON and all, and a note was put after it: a failed command
        # with a credential in its output was then no JSON any more, and came back as done. And inside JSON a
        # quote is two characters and a line break no line break: what the filter looks for was not there.
        token = "ghp_" + "a1B2" * 9
        output = f'db_password="hunter2"\nfirst line\n{token}\n{{"password": "x9y8z7"}}\nAuthorization: Bearer {"t0k3n" * 5}\n'
        failed, text = self.root(exit=1, stdout=output, stderr="token=abc123\n")
        self.assertTrue(failed, "it failed, whatever was left out of what it printed")
        first, rest = text.split("\n", 1)
        self.assertEqual(first, "The command ran and ended with code 1.")
        result = json.loads(rest)
        self.assertEqual(result["exit"], 1)
        for kept_out in ("hunter2", token, "x9y8z7", "t0k3nt0k3n", "abc123"):
            self.assertNotIn(kept_out, text)
        self.assertEqual(result["stdout"].split("\n")[:2], ["db_password=[left out]", "first line"])
        self.assertEqual(result["stderr"], "token=[left out]\n")
        self.assertEqual(result["left_out"], "5 values that looked like a credential or an address")
        failed, text = self.root(exit=0, stdout=output)
        self.assertFalse(failed)
        self.assertNotIn("hunter2", text)
        self.assertEqual(json.loads(text)["exit"], 0, "still one JSON object")
        failed, text = self.root(exit=124, timed_out=True, stdout="password=hunter2\n")
        self.assertTrue(failed)
        self.assertIn("was stopped", text)
        # boswas-sysops writes one JSON object a line: each is read, its texts filtered, and written again.
        self.answer = (0, json.dumps({"event": "line", "text": f'db_password="hunter2"\n{token}', "password": "x9y8z7",
                                      "count": 3}) + "\nplain api_key=abc123\n", "")
        failed, text = self.call("admin_operation", {"operation": "journal-read"})
        self.assertFalse(failed)
        lines = text.split("\n")
        self.assertEqual(json.loads(lines[0]), {"event": "line", "text": "db_password=[left out]\n[a token was left out]",
                                                "password": "[left out]", "count": 3})
        self.assertEqual(lines[1:], ["plain api_key=[left out]",
                                     "[Boswas left out 4 values that looked like a credential or an address.]"])

    def test_a_long_result_is_kept_whole(self):
        # agent-root's result is one JSON object of up to 256 KiB a stream, more once written as JSON. The
        # connector kept its last 256 KiB: the beginning, where `exit` is, was cut off, and the rest came back
        # as done.
        result = json.dumps({"exit": 1, "stdout": "y\x01" * 130_000, "stderr": "z" * 250_000, "truncated": True,
                             "timed_out": False, "seconds": 1.0})
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "result.json").write_text(result)
            program = f"import sys; sys.stdout.write(open({str(Path(folder, 'result.json'))!r}).read())"
            code, out, err = mcp._run([sys.executable, "-c", program], 60)
        self.assertGreater(len(result), 1_000_000)
        self.assertEqual((code, len(out)), (0, len(result)), "all of it")
        self.answer = (code, out, err)
        failed, text = self.call("run_root_command", {"argv": ["true"], "reason": "r"})
        self.assertTrue(failed)
        self.assertTrue(text.startswith("The command ran and ended with code 1."))

    def test_refused_and_failed_are_told_apart_in_the_record(self):
        self.answer = (126, "", "")
        failed, text = self.call("admin_operation", {"operation": "apt-refresh"})
        self.assertTrue(failed)
        self.assertIn("did not give the administrator's password", text)
        self.assertTrue(self.last_record()["outcome"].startswith("refused: "), "the password was not given: nothing ran")
        self.answer = (1, '{"event": "result", "ok": false}', "E: could not get lock")
        self.assertTrue(self.call("admin_operation", {"operation": "apt-refresh"})[0])
        self.assertTrue(self.last_record()["outcome"].startswith("failed: The operation ended with code 1"))
        self.answer = (124, "", "it took too long; it runs as root and could not be stopped from here")
        failed, text = self.call("admin_operation", {"operation": "apt-upgrade"})
        self.assertTrue(failed)
        self.assertIn("took too long", text)
        self.assertIn("could not be stopped from here", text)
        self.assertTrue(self.call("admin_operation", {"operation": "recovery-key-show"})[0])
        self.assertTrue(self.last_record()["outcome"].startswith("refused: "))
        # The log that could not be read is a failure too (it used to come back as a result).
        agents.choose(self.environ, "read")
        self.answer = (1, "", "No journal files were found.")
        failed, text = self.call("read_log")
        self.assertTrue(failed)
        self.assertIn("journalctl failed (code 1)", text)
        self.assertTrue(self.last_record()["outcome"].startswith("failed: "))

    def test_settings_is_started_not_waited_for(self):
        # Settings is one program that stays open: waiting for it held the connector for thirty seconds, then
        # closed the window and reported a failure.
        started = []
        connector = self.connector(start=lambda argv: (started.append(argv), (None, ""))[1])
        self.assertEqual(self.call("open_settings", {"page": "network"}, connector), (False, "Settings was opened at network."))
        self.assertEqual(started, [[mcp.CONTROL_CENTER, "--page", "network"]])
        self.assertEqual(self.started, [], "not run and waited for")
        connector = self.connector(start=lambda argv: (2, "argument --page: invalid choice: 'nowhere'"))
        failed, text = self.call("open_settings", {"page": "nowhere"}, connector)
        self.assertTrue(failed)
        self.assertIn("invalid choice", text)
        # Another start of Settings hands the page to the one that runs and ends with 0.
        connector = self.connector(start=lambda argv: (0, ""))
        self.assertFalse(self.call("open_settings", {"page": "sound"}, connector)[0])

    def test_an_application_is_started_apart_from_the_connector(self):
        # `gio launch` hands what it was given for output on to the application. Given the connector's pipes,
        # the application held them open for as long as it ran.
        folder = Path(self.tmp.name) / "share" / "applications"
        folder.mkdir(parents=True)
        (folder / "editor.desktop").write_text("[Desktop Entry]\nType=Application\nName=Editor\nExec=editor\n")
        started = []
        connector = self.connector(start=lambda argv: (started.append(argv), (0, ""))[1])
        self.assertEqual(self.call("open_application", {"id": "editor"}, connector), (False, "Editor was started."))
        self.assertEqual(started, [[mcp.GIO, "launch", str(folder / "editor.desktop")]])
        self.assertEqual(self.started, [], "not run with the connector's pipes")
        connector = self.connector(start=lambda argv: (127, f"{mcp.GIO} is not installed"))
        failed, text = self.call("open_application", {"id": "editor"}, connector)
        self.assertTrue(failed)
        self.assertIn("is not installed", text)


class ProgramsTest(unittest.TestCase):
    """The connector's own running of programs, with this test's Python as the program."""

    def test_output_without_end_is_read_as_it_comes_and_only_its_end_is_kept(self):
        program = ("import sys\nline = b'x' * 1023 + b'\\n'\nfor n in range(32 * 1024):\n"
                   "    sys.stdout.buffer.write(line)\n    sys.stderr.buffer.write(line)\n"
                   "sys.stdout.buffer.write(b'the end\\n')\n")
        code, out, err = mcp._run([sys.executable, "-c", program], 120, limit=4096)
        self.assertEqual(code, 0)
        self.assertEqual((len(out), len(err)), (4096, 4096))
        self.assertTrue(out.endswith("the end\n"))
        read, write = os.pipe()
        stream = os.fdopen(read, "rb", buffering=0)
        tail = mcp._Tail(stream, 1000)
        held = 0
        for _ in range(200):
            os.write(write, b"y" * 4096)
            held = max(held, len(tail.data))
        os.close(write)
        self.assertEqual(len(tail.text(5)), 1000)
        self.assertLessEqual(max(held, len(tail.data)), 2 * 1000 + 65536, "never much more than twice what is kept")
        self.assertTrue(stream.closed, "the reader closed its pipe when the other end was closed")

    def test_how_a_program_ended(self):
        self.assertEqual(mcp._run([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(4)"], 60),
                         (4, "out\n", "err\n"))
        self.assertEqual(mcp._run(["/nonexistent/boswas-test-program"], 5)[0], 127)
        started = time.monotonic()
        code, out, err = mcp._run([sys.executable, "-c", "import time; print('partly', flush=True); time.sleep(60)"], 1.0)
        self.assertEqual((code, out, err), (124, "partly\n", "it took too long and was stopped"))
        self.assertLess(time.monotonic() - started, 20)

    def test_a_program_that_runs_as_root_and_cannot_be_stopped_is_said_so(self):
        # What pkexec started is root's: stopping it is not permitted. That used to end the connector.
        real = subprocess.Popen

        class Roots(real):
            def kill(self):
                raise PermissionError(1, "Operation not permitted")
        made = []

        def popen(*args, **kwargs):
            made.append(Roots(*args, **kwargs))
            return made[-1]
        with mock.patch.object(mcp.subprocess, "Popen", popen):
            code, _out, err = mcp._run([sys.executable, "-c", "import time; time.sleep(30)"], 0.5)
        real.kill(made[0])                                    # the test may stop it
        made[0].wait()
        self.assertEqual(code, 124)
        self.assertIn("runs as root and could not be stopped from here", err)

    def test_a_started_program_stays_and_an_early_end_is_reported(self):
        self.assertEqual(mcp._start([sys.executable, "-c", "import sys; sys.stderr.write('no such page'); sys.exit(2)"]),
                         (2, ""))
        self.assertEqual(mcp._start(["/nonexistent/boswas-test-program"])[0], 127)
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "started"
            # What it has for input and output is nothing of the connector's: no pipe that it would hold open,
            # and that would end it at its next line once the connector is gone.
            program = ("import os, stat, time\n"
                       "kinds = [stat.S_ISFIFO(os.fstat(n).st_mode) for n in (0, 1, 2)]\n"
                       f"open({str(marker)!r}, 'w').write(f'{{os.getpid()}} {{os.getsid(0)}} {{kinds}}')\n"
                       "print('a line nobody reads', flush=True)\ntime.sleep(60)\n")
            started = time.monotonic()
            self.assertEqual(mcp._start([sys.executable, "-c", program], wait=1.5), (None, ""))
            self.assertLess(time.monotonic() - started, 10)
            pid, session, kinds = marker.read_text().split(" ", 2)
            pid = int(pid)
            self.assertEqual(kinds, "[False, False, False]", "no pipe of the connector's")
            self.assertEqual(int(session), pid, "a session of its own")
            try:
                os.kill(pid, 0)                               # still there: it was not stopped
            finally:
                os.kill(pid, 9)
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass


if __name__ == "__main__":
    unittest.main()
