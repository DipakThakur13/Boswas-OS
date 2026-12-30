"""The Boswas Agent Connector (`boswas mcp`) and the access switch (`boswas agents`), ADR-0078.

No program runs: a stand-in records what would be started (pkexec, gio, journalctl)."""

from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boswas_cli import agents, main, mcp  # noqa: E402


ALLOW_ALL = 'AGENTS="allow"\nROOT_COMMANDS="allow"\n'


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        # A device whose administrator allowed everything, commands as root too (the shipped file does not:
        # ADR-0100); the tests of the policy itself write their own.
        self.policy = Path(self.tmp.name) / "agents.conf"
        self.policy.write_text(ALLOW_ALL)
        self.environ = {"HOME": str(self.home), "XDG_DATA_DIRS": str(Path(self.tmp.name) / "share")}
        self.started: list[list[str]] = []
        self.answer = (0, "", "")

    def run_program(self, argv, timeout):
        self.started.append(argv)
        return self.answer

    def connector(self) -> mcp.Connector:
        return mcp.Connector(self.environ, run=self.run_program, policy_path=str(self.policy))

    def call(self, name, arguments=None):
        reply = self.connector().handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                         "params": {"name": name, "arguments": arguments or {}}})
        result = reply["result"]
        return result["isError"], result["content"][0]["text"]


class AccessTest(Case):
    def test_off_until_the_person_turns_it_on(self):
        self.assertEqual(agents.access(self.environ, str(self.policy)).level, "off")
        path = agents.choose(self.environ, "read")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(agents.access(self.environ, str(self.policy)).level, "read")
        agents.choose(self.environ, "admin")
        access = agents.access(self.environ, str(self.policy))
        self.assertEqual((access.level, access.root_commands), ("admin", True))
        with self.assertRaises(ValueError):
            agents.choose(self.environ, "root")

    def test_the_device_policy_is_the_most_anyone_may_choose(self):
        agents.choose(self.environ, "admin")
        self.policy.write_text('AGENTS="read"\n')
        self.assertEqual(agents.access(self.environ, str(self.policy)).level, "read")
        self.policy.write_text('AGENTS="deny"\n')
        self.assertEqual(agents.access(self.environ, str(self.policy)).level, "off")
        self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        access = agents.access(self.environ, str(self.policy))
        self.assertEqual((access.level, access.root_commands), ("admin", False))
        self.policy.write_text('AGENTS="whatever"\n')
        self.assertEqual(agents.access(self.environ, str(self.policy)).level, "off", "unknown is the strict side")

    def test_what_the_device_policy_does_not_say_is_not_allowed(self):
        # ADR-0100: the device's file says what is allowed. Without it, or without a setting, agents may read
        # and nothing more; commands as root need ROOT_COMMANDS="allow" written out.
        agents.choose(self.environ, "admin")

        def now():
            a = agents.access(self.environ, str(self.policy), str(Path(self.tmp.name) / "no-managed.conf"))
            return a.level, a.root_commands, a.problem
        self.policy.unlink()
        level, root, problem = now()
        self.assertEqual((level, root), ("read", False), "no device policy: no privileged access")
        self.assertIn("is missing", problem)
        self.policy.write_text("# nothing set\n\n")
        self.assertEqual(now(), ("read", False, ""))
        self.policy.write_text('ROOT_COMMANDS="allow"\n')
        self.assertEqual(now()[:2], ("read", False), "AGENTS unsaid: reading only, so no commands as root")
        self.policy.write_text('AGENTS="allow"\n')
        self.assertEqual(now(), ("admin", False, ""), "ROOT_COMMANDS unsaid: none")
        self.policy.write_text('AGENTS=allow  # no quotes\n  ROOT_COMMANDS = "ALLOW"\nNEWER_SETTING="x"\n'
                               'MAX_MINUTES="30"\nOPERATIONS=apt-install,apt-clean\n')
        self.assertEqual(now(), ("admin", True, ""), "both forms of a setting; settings of a newer version, whatever "
                                                     "their values, are left alone")
        self.policy.write_bytes(ALLOW_ALL.replace("\n", "\r\n").encode())
        self.assertEqual(now(), ("admin", True, ""), "line ends of another system")
        # A line as long as the file may be is read in no time.
        import time
        self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS=' + " " * 60000 + "x y\n")
        started = time.monotonic()
        self.assertEqual(now()[0], "off")
        self.assertLess(time.monotonic() - started, 2)

    def test_a_policy_that_cannot_be_relied_on_allows_nothing_and_says_why(self):
        # A mistyped line used to be skipped, and what it meant to forbid stayed allowed.
        agents.choose(self.environ, "admin")
        broken = {
            "AGENTS='deny'\nROOT_COMMANDS=\"allow\"\n": 'line 1 is not KEY="value"',
            'AGENTS="deny\nROOT_COMMANDS="allow"\n': "line 1",
            'AGENTS="allow"\nROOT_COMMANDS = deny now\n': "line 2",
            'AGENTS="deny"\nROOT_COMMANDS="deny"\nAGENTS="allow"\nROOT_COMMANDS="allow"\n': "line 3 sets AGENTS a second time",
            'AGENTS="allow"\nROOT_COMMANDS="perhaps"\n': "ROOT_COMMANDS is one of deny, allow",
            'AGENTS=""\n': "AGENTS is one of deny, read, interact, allow",
            "allow everything\n": "line 1",
            'AGENTS="allow"\nROOT_COMMANDS=allow#no-space\n': "line 2",
            'AGENTS="allow"\nexport ROOT_COMMANDS="allow"\n': "line 2",
            'AGENTS="allow"\nroot_commands="allow"\n': "line 2",
            # A form feed ends a line for some programs: the rest of this comment was read as a setting.
            'AGENTS="allow"\n# before: \x0cROOT_COMMANDS="allow"\n': "it holds a control character",
            'AGENTS="allow"\n# before: \u2028ROOT_COMMANDS="allow"\n': "it holds a control character",
        }
        for text, why in broken.items():
            self.policy.write_text(text)
            access = agents.access(self.environ, str(self.policy))
            self.assertEqual((access.level, access.root_commands), ("off", False), text)
            self.assertIn(why, access.problem, text)
            self.assertIn("policy_problem", access.to_dict())
        self.policy.write_bytes(b'AGENTS="allow"\nROOT_COMMANDS="allow"\n# caf\xe9\n')
        access = agents.access(self.environ, str(self.policy))
        self.assertEqual(access.level, "off", "not UTF-8: not read at all (this used to end the connector)")
        self.assertIn("not UTF-8", access.problem)
        self.policy.write_text(ALLOW_ALL + "#" * agents.POLICY_MAX)
        self.assertIn("longer than", agents.access(self.environ, str(self.policy)).problem)
        self.policy.unlink()
        self.policy.mkdir()
        access = agents.access(self.environ, str(self.policy))
        self.assertEqual(access.level, "off")
        self.assertIn("cannot be read", access.problem)
        # A good file has no problem, and says so by saying nothing.
        self.policy.rmdir()
        self.policy.write_text(ALLOW_ALL)
        self.assertNotIn("policy_problem", agents.access(self.environ, str(self.policy)).to_dict())

    def test_the_organisations_policy_can_only_make_it_stricter(self):
        # ADR-0089: managed-agents.conf, from the signed Control Plane policy.
        managed = Path(self.tmp.name) / "managed-agents.conf"
        agents.choose(self.environ, "admin")

        def level():
            a = agents.access(self.environ, str(self.policy), str(managed))
            return a.level, a.root_commands
        self.assertEqual(level(), ("admin", True), "no managed file: nothing changes")
        managed.write_text('AGENTS="read"\nROOT_COMMANDS="deny"\n')
        self.assertEqual(level(), ("read", False))
        self.policy.write_text('AGENTS="deny"\n')
        self.assertEqual(level(), ("off", False), "the device's own file is stricter here")
        self.policy.write_text(ALLOW_ALL)
        managed.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        self.assertEqual(level(), ("admin", False))
        managed.write_text('AGENTS="allow"\nROOT_COMMANDS="allow"\n')
        self.policy.write_text('AGENTS="read"\n')
        self.assertEqual(level(), ("read", False), "a lax managed file never loosens the device's")
        self.policy.write_text('AGENTS="allow"\n')
        self.assertEqual(level(), ("admin", False), "nor does it turn on what the device's file leaves unsaid")
        self.policy.write_text(ALLOW_ALL)
        managed.write_text('AGENTS="read"\n')
        self.assertEqual(level(), ("read", False), "what the organisation's file leaves unsaid is not limited by it")
        managed.write_text('AGENTS="sometimes"\n')
        self.assertEqual(level()[0], "off", "unknown is the strict side")
        managed.write_text('AGENTS="allow"\nAGENTS="allow"\n')
        self.assertEqual(level()[0], "off", "a managed file that cannot be relied on allows nothing either")

    def test_a_broken_choice_is_off(self):
        (self.home / ".config" / "boswas").mkdir(parents=True)
        (self.home / ".config" / "boswas" / "agents.json").write_text('{"access": "everything"}')
        self.assertEqual(agents.access(self.environ, str(self.policy)).level, "off")


class ProtocolTest(Case):
    def test_initialize_ping_and_unknown_methods(self):
        c = self.connector()
        reply = c.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                          "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}})
        self.assertEqual(reply["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(reply["result"]["serverInfo"]["name"], "boswas")
        self.assertIn("tools", reply["result"]["capabilities"])
        newer = c.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2099-01-01"}})
        self.assertEqual(newer["result"]["protocolVersion"], mcp.PROTOCOL_VERSIONS[0], "ours, when theirs is unknown")
        self.assertIsNone(c.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(c.handle({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"], {})
        self.assertEqual(c.handle({"jsonrpc": "2.0", "id": 4, "method": "prompts/list"})["error"]["code"], -32601)
        self.assertEqual(c.handle({"id": 5, "method": "ping"})["error"]["code"], -32600)

    def test_serve_reads_and_answers_one_message_per_line(self):
        agents.choose(self.environ, "read")
        lines = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            "not json",
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        ]) + "\n"
        out = io.StringIO()
        mcp.serve(io.StringIO(lines), out, self.connector())
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([r.get("id") for r in replies], [1, None, 2])
        self.assertEqual(replies[1]["error"]["code"], -32700)
        names = [t["name"] for t in replies[2]["result"]["tools"]]
        self.assertIn("system_status", names)
        self.assertNotIn("admin_operation", names, "read access lists no admin tools")

    def test_tools_follow_the_access(self):
        self.assertEqual(self.connector().tools(), [], "off: nothing")
        agents.choose(self.environ, "admin")
        names = [t["name"] for t in self.connector().tools()]
        self.assertEqual(names, list(mcp.TOOLS))
        for tool in self.connector().tools():
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertTrue(tool["description"])
        self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        self.assertNotIn("run_root_command", [t["name"] for t in self.connector().tools()])


class ResourcesTest(Case):
    """ADR-0093: what an agent can read without calling a tool."""

    def rpc(self, method, params=None):
        return self.connector().handle({"jsonrpc": "2.0", "id": 9, "method": method, "params": params or {}})

    def test_listed_and_read_only_with_access(self):
        init = self.rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]
        self.assertIn("resources", init["capabilities"])
        self.assertIn("boswas://guide", init["instructions"])
        self.assertEqual(self.rpc("resources/list")["result"]["resources"], [], "off: nothing")
        refused = self.rpc("resources/read", {"uri": "boswas://guide"})
        self.assertEqual(refused["error"]["code"], -32001)
        self.assertIn("boswas agents read", refused["error"]["message"])
        agents.choose(self.environ, "read")
        listed = self.rpc("resources/list")["result"]["resources"]
        self.assertEqual([r["uri"] for r in listed], list(mcp.RESOURCES))
        for resource in listed:
            self.assertTrue(resource["title"] and resource["mimeType"] and resource["name"])
        self.assertEqual(self.rpc("resources/templates/list")["result"], {"resourceTemplates": []})
        missing = self.rpc("resources/read", {"uri": "boswas://nothing"})
        self.assertEqual((missing["error"]["code"], missing["error"]["data"]["uri"]), (-32002, "boswas://nothing"))

    def test_the_guide_follows_the_access(self):
        agents.choose(self.environ, "read")
        content = self.rpc("resources/read", {"uri": "boswas://guide"})["result"]["contents"][0]
        self.assertEqual((content["uri"], content["mimeType"]), ("boswas://guide", "text/markdown"))
        self.assertIn("read (look; nothing is started or changed)", content["text"])
        self.assertIn("read_log is refused until they run `boswas agents logs on`", content["text"])
        self.assertIn("boswas sandbox run", content["text"])
        self.assertIn("restore-file", content["text"])
        agents.choose(self.environ, "admin")
        text = self.rpc("resources/read", {"uri": "boswas://guide"})["result"]["contents"][0]["text"]
        self.assertIn("Commands as root are allowed", text)
        self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        text = self.rpc("resources/read", {"uri": "boswas://guide"})["result"]["contents"][0]["text"]
        self.assertIn("Commands as root are not allowed here.", text)

    def test_access_calls_and_doctor(self):
        agents.choose(self.environ, "read")
        access = json.loads(self.rpc("resources/read", {"uri": "boswas://agents/access"})
                            ["result"]["contents"][0]["text"])
        self.assertEqual(access["level"], "read")
        self.rpc("resources/read", {"uri": "boswas://guide"})
        calls = json.loads(self.rpc("resources/read", {"uri": "boswas://agents/calls"})
                           ["result"]["contents"][0]["text"])
        self.assertEqual(calls[0]["tool"], "resources/read", "newest first, reads are recorded too")
        self.assertEqual([c["arguments"]["uri"] for c in calls[:2]], ["boswas://guide", "boswas://agents/access"])
        with mock.patch.object(mcp.dev, "doctor", lambda environ: [{"id": "git", "state": "ok"}]):
            doctor = json.loads(self.rpc("resources/read", {"uri": "boswas://dev/doctor"})
                                ["result"]["contents"][0]["text"])
            self.assertEqual(doctor, {"checks": [{"id": "git", "state": "ok"}]})
            failed, text = self.call("dev_doctor")
        self.assertFalse(failed)
        self.assertIn('"git"', text)


class ToolsTest(Case):
    def test_a_running_call_is_named_for_the_taskbar_and_the_name_goes_when_it_ends(self):
        runtime = Path(self.tmp.name) / "run"
        runtime.mkdir()
        self.environ["XDG_RUNTIME_DIR"] = str(runtime)
        working = runtime / "boswas" / "agent-working"
        seen = {}

        def during(name, arguments):
            seen.update(json.loads(working.read_text()))
            return "fine"

        connector = self.connector()
        with mock.patch.object(connector, "_call", side_effect=during):
            connector.call("system_status", {})
        self.assertEqual({key: seen[key] for key in ("tool", "pid")}, {"tool": "system_status", "pid": os.getpid()})
        self.assertIsInstance(seen["client"], str, "and who asks (ADR-0101)")
        self.assertFalse(working.exists())

    def test_off_refuses_everything_and_says_how_to_turn_it_on(self):
        failed, text = self.call("system_info")
        self.assertTrue(failed)
        self.assertIn("boswas agents read", text)
        self.assertEqual(self.started, [])
        record = (self.home / ".local/state/boswas/agent-calls.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(record[0])["tool"], "system_info", "the person sees what was asked")
        self.assertTrue(json.loads(record[0])["outcome"].startswith("refused"))

    def test_read_tools(self):
        agents.choose(self.environ, "read")
        with mock.patch.object(mcp.checks, "run_checks", return_value=[]), \
                mock.patch.object(mcp.identity, "os_identity", return_value={"name": "Boswas OS"}), \
                mock.patch.object(mcp.identity, "device_config", return_value={}):
            failed, text = self.call("system_info")
        self.assertFalse(failed)
        self.assertEqual(json.loads(text)["os"]["name"], "Boswas OS")
        agents.allow_logs(self.environ, True)             # the log is a consent of its own (ADR-0101)
        self.answer = (0, "2026-12-08T07:00:00+0530 laptop kernel: hello\n", "")
        failed, text = self.call("read_log", {"lines": 20, "unit": "NetworkManager.service", "priority": "err"})
        self.assertFalse(failed)
        self.assertEqual(self.started[-1], [mcp.JOURNALCTL, "--no-pager", "-o", "short-iso", "-n", "20",
                                            "-u", "NetworkManager.service", "-p", "err"])
        for bad in ({"lines": 0}, {"lines": 9999}, {"unit": "a; rm -rf /"}, {"priority": "loud"}, {"lines": True}):
            self.assertTrue(self.call("read_log", bad)[0], bad)

    def test_applications_are_listed_and_started_by_id(self):
        agents.choose(self.environ, "interact")           # starting something is not reading (ADR-0101)
        apps = Path(self.environ["XDG_DATA_DIRS"]) / "applications"
        apps.mkdir(parents=True)
        (apps / "org.example.Files.desktop").write_text("[Desktop Entry]\nType=Application\nName=Files\nComment=Browse\nExec=files\n")
        (apps / "hidden.desktop").write_text("[Desktop Entry]\nType=Application\nName=Hidden\nNoDisplay=true\n")
        failed, text = self.call("list_applications")
        listed = json.loads(text)
        self.assertEqual([a["id"] for a in listed], ["org.example.Files"])
        self.assertFalse(self.call("open_application", {"id": "org.example.Files"})[0])
        self.assertEqual(self.started[-1], [mcp.GIO, "launch", str(apps / "org.example.Files.desktop")])
        self.assertTrue(self.call("open_application", {"id": "../../bin/sh"})[0])
        self.assertTrue(self.call("open_application", {"id": "hidden"})[0])
        self.assertFalse(self.call("open_settings", {"page": "network"})[0])
        self.assertEqual(self.started[-1], [mcp.CONTROL_CENTER, "--page", "network"])
        self.assertTrue(self.call("open_settings", {"page": "--help"})[0])

    def test_admin_tools_need_admin(self):
        agents.choose(self.environ, "read")
        failed, text = self.call("admin_operation", {"operation": "apt-refresh"})
        self.assertTrue(failed)
        self.assertIn("boswas agents admin", text)
        self.assertEqual(self.started, [])

    def test_a_plan_is_approved_with_one_dialog_that_lists_every_step(self):
        agents.choose(self.environ, "read")
        failed, _ = self.call("approve_plan", {"steps": [{"operation": "apt-clean"}], "reason": "tidy"})
        self.assertTrue(failed, "admin only")
        agents.choose(self.environ, "admin")
        self.answer = (0, '{"event": "result", "code": "OK"}\n', "")
        failed, _ = self.call("approve_plan", {"minutes": 15, "reason": "set up the build", "steps": [
            {"operation": "apt-install", "arguments": ["cmake", "glslc"]}, {"operation": "apt-clean"}]})
        self.assertFalse(failed)
        self.assertEqual(self.started[-1], [mcp.PKEXEC, mcp.SYSOPS, "plan-approve", "--minutes=15",
                                            "apt-install", "cmake", "glslc", ";", "apt-clean"])
        refused = [
            {"steps": [{"operation": "apt-clean"}]},                                          # no reason
            {"reason": "x", "steps": []},
            {"reason": "x", "steps": [{"operation": "apt-clean"}] * 21},
            {"reason": "x", "minutes": 61, "steps": [{"operation": "apt-clean"}]},
            {"reason": "x", "minutes": True, "steps": [{"operation": "apt-clean"}]},
            {"reason": "x", "steps": [{"operation": "recovery-key-show"}]},
            {"reason": "x", "steps": [{"operation": "update-pause", "arguments": ["2027-01-12"]}]},
            {"reason": "x", "steps": [{"operation": "plan-cancel"}]},
            {"reason": "x", "steps": [{"operation": "apt-install", "arguments": ["two words"]}]},
            {"reason": "x", "steps": [{"operation": "apt-install", "arguments": ["a;b"]}]},
            {"reason": "x", "steps": ["apt-clean"]},
        ]
        before = len(self.started)
        for arguments in refused:
            failed, _ = self.call("approve_plan", arguments)
            self.assertTrue(failed, arguments)
        self.assertEqual(len(self.started), before, "nothing refused reaches pkexec")

    def test_turning_agents_off_cancels_a_plan_only_where_one_was_ever_approved(self):
        started = []
        helper = Path(self.tmp.name) / "agent-sysops"
        helper.write_text("#!/bin/sh\n")
        helper.chmod(0o755)
        plan_dir = Path(self.tmp.name) / "agent-plans"
        run = lambda argv: started.append(argv) or 0  # noqa: E731
        self.assertFalse(agents.cancel_plan(str(helper), run, str(plan_dir)))
        plan_dir.mkdir()
        self.assertTrue(agents.cancel_plan(str(helper), run, str(plan_dir)))
        self.assertEqual(started, [["/usr/bin/pkexec", str(helper), "plan-cancel"]])
        self.assertFalse(agents.cancel_plan(str(Path(self.tmp.name) / "missing"), run, str(plan_dir)))

    def test_admin_operations_go_through_pkexec_and_sysops(self):
        agents.choose(self.environ, "admin")
        self.answer = (0, '{"event": "result", "code": "OK"}\n', "")
        failed, text = self.call("admin_operation", {"operation": "apt-install", "arguments": ["htop"]})
        self.assertFalse(failed)
        self.assertEqual(self.started[-1], [mcp.PKEXEC, mcp.SYSOPS, "apt-install", "htop"])
        self.assertEqual(mcp.SYSOPS, "/usr/libexec/boswas/agent-sysops")   # the dialog says an AI agent asks
        self.assertIn('"code": "OK"', text)
        self.answer = (126, "", "")
        failed, text = self.call("admin_operation", {"operation": "apt-upgrade"})
        self.assertTrue(failed)
        self.assertIn("did not give the administrator's password", text)

    def test_no_secret_reaches_an_agent(self):
        agents.choose(self.environ, "admin")
        for arguments in ({"operation": "recovery-key-show"}, {"operation": "realm-join", "arguments": ["corp.example"]},
                          {"operation": "tpm-reseal", "arguments": ["--key-on-stdin"]},
                          {"operation": "apt-install", "arguments": ["a\nb"]}, {"operation": "Apt Install"},
                          {"operation": "apt-install", "arguments": ["x"] * 51}):
            self.assertTrue(self.call("admin_operation", arguments)[0], arguments)
        self.assertEqual(self.started, [])

    def test_an_agent_may_not_pause_updates_and_may_resume_them(self):
        """Pausing holds security updates back for weeks: the person does it in Settings. Nothing is started."""
        agents.choose(self.environ, "admin")
        failed, text = self.call("admin_operation", {"operation": "update-pause", "arguments": ["2027-01-12"]})
        self.assertTrue(failed)
        self.assertIn("holds security updates back", text)
        self.assertIn("update-resume", text)
        self.assertEqual(self.started, [])
        record = (self.home / ".local/state/boswas/agent-calls.jsonl").read_text().splitlines()
        self.assertTrue(json.loads(record[-1])["outcome"].startswith("refused: "))
        self.assertEqual(mcp.WEAKENING_OPERATIONS, {"update-pause"})
        self.assertEqual(mcp.SECRET_OPERATIONS, {"recovery-key-show", "realm-join"})
        self.answer = (0, '{"type": "result", "ok": true, "code": "OK", "message": "Automatic updates are on again."}\n',
                       "")
        failed, text = self.call("admin_operation", {"operation": "update-resume"})
        self.assertFalse(failed, text)
        self.assertEqual(self.started, [[mcp.PKEXEC, mcp.SYSOPS, "update-resume"]])
        self.assertIn("update-resume", mcp.TOOLS["admin_operation"][1])

    def test_root_commands_show_the_command_and_need_a_reason(self):
        agents.choose(self.environ, "admin")
        self.answer = (0, '{"exit": 0, "stdout": "Status: active", "stderr": ""}\n', "")
        failed, _ = self.call("run_root_command", {"argv": ["ufw", "status"], "reason": "Check the firewall"})
        self.assertFalse(failed)
        self.assertEqual(self.started[-1], [mcp.PKEXEC, mcp.AGENT_ROOT, "--", "ufw", "status"])
        self.assertTrue(self.call("run_root_command", {"argv": ["ufw", "status"], "reason": " "})[0])
        self.assertTrue(self.call("run_root_command", {"argv": [], "reason": "x"})[0])
        self.assertTrue(self.call("run_root_command", {"argv": "rm -rf /", "reason": "x"})[0], "a list, not a line")
        self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        failed, text = self.call("run_root_command", {"argv": ["ufw", "status"], "reason": "x"})
        self.assertTrue(failed)
        self.assertIn("ROOT_COMMANDS=deny", text)
        self.assertEqual(len(self.started), 1)

    def test_unknown_tools(self):
        agents.choose(self.environ, "admin")
        self.assertTrue(self.call("format_disk")[0])


class CliTest(Case):
    def test_boswas_agents(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.environ, clear=True), mock.patch.object(sys, "stdout", out), \
                mock.patch.object(agents, "POLICY_FILE", str(self.policy)), \
                mock.patch.object(agents, "MANAGED_FILE", str(Path(self.tmp.name) / "no-managed.conf")):
            self.assertEqual(main.main(["agents"]), 0)
            self.assertIn("Off", out.getvalue())
            self.assertEqual(main.main(["agents", "admin"]), 0)
            self.assertIn("claude mcp add boswas -- boswas mcp", out.getvalue())
            as_json = io.StringIO()
            with mock.patch.object(sys, "stdout", as_json):
                self.assertEqual(main.main(["--json", "agents"]), 0)
            # A policy file that cannot be relied on: nothing is allowed, and the person is told why.
            self.policy.write_text("AGENTS='allow'\n")
            told = io.StringIO()
            with mock.patch.object(sys, "stdout", told):
                self.assertEqual(main.main(["agents"]), 0)
        doc = json.loads(as_json.getvalue())
        self.assertEqual(doc["access"]["level"], "admin")
        self.assertIn("Off", told.getvalue())
        self.assertIn("is not followed as written", told.getvalue())
        self.assertIn('line 1 is not KEY="value"', told.getvalue())


if __name__ == "__main__":
    unittest.main()
