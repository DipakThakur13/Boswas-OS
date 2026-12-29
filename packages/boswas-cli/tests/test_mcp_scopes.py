"""What an AI agent may do, in parts (ADR-0101): looking is not acting, the log is a consent of its own, a
choice can end by itself, the record says who asked, and a call that runs can be stopped.

Programs run here are this test's own Python."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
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
        self.policy = Path(self.tmp.name) / "agents.conf"
        self.policy.write_text(ALLOW_ALL)
        self.environ = {"HOME": str(self.home), "XDG_DATA_DIRS": str(Path(self.tmp.name) / "share")}
        self.started: list[list[str]] = []
        self.answer = (0, "", "")

    def run_program(self, argv, timeout):
        self.started.append(argv)
        return self.answer

    def connector(self, **more) -> mcp.Connector:
        return mcp.Connector(self.environ, run=self.run_program, policy_path=str(self.policy), stderr=io.StringIO(), **more)

    def call(self, name, arguments=None, connector=None):
        reply = (connector or self.connector()).handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                                        "params": {"name": name, "arguments": arguments or {}}})
        result = reply["result"]
        return result["isError"], result["content"][0]["text"]

    def records(self) -> list[dict]:
        path = self.home / ".local/state/boswas/agent-calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]

    def script(self, name: str, text: str) -> str:
        path = Path(self.tmp.name) / name
        path.write_text(f"#!{sys.executable}\n{text}")
        path.chmod(0o755)
        return str(path)

    def boswas(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.environ, clear=True), mock.patch.object(sys, "stdout", out), \
                mock.patch.object(sys, "stderr", err), mock.patch.object(agents, "POLICY_FILE", str(self.policy)), \
                mock.patch.object(agents, "MANAGED_FILE", str(Path(self.tmp.name) / "no-managed.conf")):
            try:
                code = main.main(list(argv))
            except SystemExit as stop:                    # argparse: a word it does not know
                code = stop.code
        return code, out.getvalue(), err.getvalue()


class LevelsTest(Case):
    def test_looking_is_not_acting(self):
        # Read access used to start applications and open Settings: a program started for the person is not
        # something that was read. That is the interact level now.
        self.assertEqual(agents.LEVELS, ("off", "read", "interact", "admin"))
        self.assertEqual({name: level for name, (level, _d, _s) in mcp.TOOLS.items() if level != "admin"},
                         {"system_info": "read", "system_status": "read", "dev_doctor": "read", "hardware_report": "read",
                          "list_applications": "read", "read_log": "read", "open_application": "interact",
                          "open_settings": "interact"})
        agents.choose(self.environ, "read")
        names = [tool["name"] for tool in self.connector().tools()]
        self.assertNotIn("open_application", names)
        self.assertNotIn("open_settings", names)
        for tool, arguments in (("open_settings", {"page": "network"}), ("open_application", {"id": "x"})):
            failed, text = self.call(tool, arguments)
            self.assertTrue(failed)
            self.assertEqual(text, "This needs interact access, which the person has not allowed "
                                   "(`boswas agents interact` allows it).")
        self.assertEqual(self.started, [], "nothing was started")
        agents.choose(self.environ, "interact")
        names = [tool["name"] for tool in self.connector().tools()]
        self.assertIn("open_settings", names)
        self.assertNotIn("admin_operation", names)
        self.assertEqual(self.call("open_settings", {"page": "network"}), (False, "Settings was opened at network."))
        failed, text = self.call("admin_operation", {"operation": "apt-clean"})
        self.assertIn("This needs admin access", text)
        self.assertIn("`boswas agents admin` allows it", text)

    def test_the_policy_can_stop_at_interact(self):
        agents.choose(self.environ, "admin")

        def now():
            a = agents.access(self.environ, str(self.policy), str(Path(self.tmp.name) / "managed.conf"))
            return a.level, a.allowed, a.root_commands
        self.policy.write_text('AGENTS="interact"\nROOT_COMMANDS="allow"\n')
        self.assertEqual(now(), ("interact", "interact", False), "no admin, so nothing as root either")
        failed, text = self.call("admin_operation", {"operation": "apt-clean"})
        self.assertIn("the device policy does not allow it", text)
        self.assertFalse(self.call("open_settings", {"page": "sound"})[0])
        self.policy.write_text('AGENTS="read"\n')
        self.assertEqual(now()[0], "read")
        failed, text = self.call("open_settings", {"page": "sound"})
        self.assertIn("This needs interact access", text)
        self.assertIn("the device policy does not allow it", text)
        # The organisation's file limits the same way, and never widens.
        self.policy.write_text(ALLOW_ALL)
        (Path(self.tmp.name) / "managed.conf").write_text('AGENTS="interact"\n')
        self.assertEqual(now(), ("interact", "interact", False))
        self.policy.write_text('AGENTS="read"\n')
        self.assertEqual(now()[0], "read")

    def test_boswas_agents_interact(self):
        code, out, _ = self.boswas("agents", "interact")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Interact: AI agents may look at this device's state, start applications and open "
                                       "Settings; nothing changes the system."))
        code, out, _ = self.boswas("agents", "read")
        self.assertIn("nothing is started or changed", out)
        code, out, _ = self.boswas("--json", "agents")
        self.assertEqual(json.loads(out)["access"]["level"], "read")
        self.assertEqual(self.boswas("agents", "everything")[0], 2)


class LogsTest(Case):
    LOG = ("2026-12-29T10:00:00+0530 host app[1]: connecting with password=hunter2 to db\n"
           "2026-12-29T10:00:08+0530 host kernel: usb 1-1: new device\n")

    def test_the_log_is_given_only_where_the_person_allowed_it(self):
        # What programs wrote in the log goes to the agent's vendor. Whatever the level, the person says so
        # for the log itself.
        self.answer = (0, self.LOG, "")
        for level in ("read", "interact", "admin"):
            agents.choose(self.environ, level)
            failed, text = self.call("read_log", {"lines": 5})
            self.assertTrue(failed, level)
            self.assertIn("`boswas agents logs preview`", text)
            self.assertIn("`boswas agents logs on`", text)
        self.assertEqual(self.started, [], "the log was not even read")
        self.assertTrue(self.records()[-1]["outcome"].startswith("refused: The person has not allowed the log"))
        self.assertIn("read_log", [tool["name"] for tool in self.connector().tools()], "offered, so that it can be asked for")
        agents.allow_logs(self.environ, True)
        failed, text = self.call("read_log", {"lines": 5})
        self.assertFalse(failed)
        self.assertNotIn("hunter2", text)
        self.assertTrue(agents.access(self.environ, str(self.policy)).to_dict()["logs"])
        # Changing the level keeps what was said about the log; turning agents off gives nothing.
        agents.choose(self.environ, "read")
        self.assertFalse(self.call("read_log")[0])
        agents.choose(self.environ, "off")
        self.assertFalse(agents.access(self.environ, str(self.policy)).logs)
        self.assertIn("is off", self.call("read_log")[1])
        agents.choose(self.environ, "read")
        agents.allow_logs(self.environ, False)
        self.assertTrue(self.call("read_log")[0])

    def test_an_assistant_on_this_device_sends_the_log_nowhere(self):
        agents.choose(self.environ, "read")
        self.answer = (0, self.LOG, "")
        local = self.connector(local="Boswas AI")
        failed, text = self.call("read_log", {"lines": 5}, local)
        self.assertFalse(failed)
        self.assertNotIn("hunter2", text, "filtered all the same")
        self.assertEqual(self.records()[-1]["client"], "Boswas AI")

    def test_boswas_agents_logs(self):
        self.boswas("agents", "read")
        code, out, _ = self.boswas("agents", "logs")
        self.assertEqual(code, 0)
        self.assertIn("Your log is not given to AI agents", out)
        code, out, _ = self.boswas("agents")
        self.assertIn("Your log: not given to AI agents (boswas agents logs preview shows what would be given", out)
        # The preview is what an agent would get: the person sees it before saying yes, whatever is allowed.
        with mock.patch.object(mcp, "_run", return_value=(0, self.LOG, "")) as ran:
            code, out, err = self.boswas("agents", "logs", "preview", "--lines", "20")
        self.assertEqual(code, 0)
        self.assertEqual(ran.call_args.args[0][:1] + ran.call_args.args[0][-2:], [mcp.JOURNALCTL, "-n", "20"])
        self.assertIn("password=[left out]", out)
        self.assertNotIn("hunter2", out)
        self.assertIn("What an AI agent would be given", err)
        self.assertFalse(agents.read_settings(self.environ)["logs"], "looking allowed nothing")
        code, out, _ = self.boswas("agents", "logs", "on")
        self.assertIn("Your log is given to AI agents that ask for it", out)
        self.assertIn("goes to the agent's vendor", out)
        self.assertIn("Your log: given to AI agents", self.boswas("agents")[1])
        code, out, _ = self.boswas("--json", "agents", "logs", "off")
        self.assertIs(json.loads(out)["logs"], False)
        self.boswas("agents", "logs", "on")
        self.boswas("agents", "off")
        self.assertIn("would be given to AI agents, but AI agents are off", self.boswas("agents", "logs")[1])
        self.assertEqual(self.boswas("agents", "logs", "sometimes")[0], 2)
        self.assertEqual(self.boswas("agents", "read", "on")[0], 2, "on belongs to logs")
        self.assertEqual(self.boswas("agents", "logs", "on", "--for", "1h")[0], 2)


class LeaseTest(Case):
    def test_a_choice_can_end_by_itself(self):
        start = 1_800_000_000.0
        agents.choose(self.environ, "admin", seconds=agents.duration("2h"), now=start)

        def at(seconds):
            a = agents.access(self.environ, str(self.policy), now=start + seconds)
            return a.level, a.ended
        self.assertEqual(at(60), ("admin", False))
        self.assertEqual(at(2 * 3600 - 1), ("admin", False))
        self.assertEqual(at(2 * 3600), ("off", True), "off again, by itself")
        doc = agents.access(self.environ, str(self.policy), now=start + 3 * 3600).to_dict()
        self.assertEqual((doc["level"], doc["chosen"], doc["ended"], doc["until"]),
                         ("off", "off", True, "2027-01-15T10:00:00+00:00"))
        # Choosing again without a time has no end; an end that cannot be read has come.
        agents.choose(self.environ, "read")
        self.assertNotIn("until", agents.access(self.environ, str(self.policy), now=start + 10 ** 9).to_dict())
        path = Path(agents.user_file(self.environ))
        path.write_text('{"access": "admin", "until": "whenever"}')
        self.assertEqual(agents.access(self.environ, str(self.policy)).level, "off")
        path.write_text('{"access": "admin", "until": 5}')
        self.assertEqual(agents.access(self.environ, str(self.policy)).level, "off")
        path.write_text(json.dumps({"access": ["admin"], "until": [[[["deep"]]]], "logs": "yes", "more": {"x": 1}}))
        agents.allow_logs(self.environ, True)
        self.assertEqual(json.loads(path.read_text()), {"logs": True}, "only what the file is known to hold, as it is")
        for text, seconds in (("30m", 1800), ("45 min", 2700), ("2h", 7200), ("1d", 86400), ("30d", 30 * 86400)):
            self.assertEqual(agents.duration(text), seconds)
        for text in ("0m", "31d", "2w", "soon", "", "-1h", "1.5h", "99999d"):
            with self.assertRaises(ValueError, msg=text):
                agents.duration(text)

    def test_boswas_agents_for(self):
        code, out, _ = self.boswas("agents", "admin", "--for", "2h")
        self.assertEqual(code, 0)
        self.assertIn("\nUntil 20", out)
        self.assertIn("; then off.", out)
        until = agents.read_settings(self.environ)["until"]
        self.assertTrue(until.endswith("+00:00"))
        for wrong in (("agents", "admin", "--for", "soon"), ("agents", "admin", "--for", "90d"),
                      ("agents", "admin", "--for", ""), ("agents", "admin", "--for", " "),
                      ("agents", "off", "--for", "1h"), ("agents", "--for", "1h"), ("agents", "--for", "")):
            code, _out, err = self.boswas(*wrong)
            self.assertEqual(code, 2, wrong)
        self.assertEqual(agents.read_settings(self.environ)["until"], until, "a wrong time changed nothing")
        # An ended choice is said, with when.
        Path(agents.user_file(self.environ)).write_text('{"access": "admin", "until": "2026-01-01T00:00:00+00:00"}')
        code, out, _ = self.boswas("agents")
        self.assertTrue(out.startswith("Off: "))
        self.assertIn("Your choice ended at 20", out)


class WhoAsksTest(Case):
    def test_the_record_says_who_asked(self):
        agents.choose(self.environ, "interact")
        with mock.patch.object(mcp, "_parent_program", return_value="claude"):
            connector = self.connector()
        connector.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                          "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "claude-code", "version": "2.1.0"}}})
        self.call("open_settings", {"page": "network"}, connector)
        self.assertEqual(self.records()[-1]["client"], "claude-code 2.1.0 via claude")
        # What a client says of itself is cut and cleaned; what is no name is none.
        for info, expected in (({"name": "x" * 200, "version": "1"}, "x" * 40 + " 1 via claude"),
                               ({"name": "evil\nname\x1b[31m"}, "evilname[31m via claude"),
                               ({"name": ["a"], "version": 5}, "claude"), ("claude-code", "claude"), (None, "claude")):
            connector.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": info}})
            self.assertEqual(connector.who(), expected)
        with mock.patch.object(mcp, "_parent_program", return_value=""):
            self.assertEqual(self.connector().who(), "")
            self.call("open_settings", {"page": "network"})
        self.assertNotIn("client", self.records()[-1])
        self.assertEqual(mcp._parent_program("/nonexistent"), "")
        self.assertTrue(mcp._parent_program(), "this test's own parent has a name")


class StopTest(Case):
    """A call that runs is stopped when the person turns the access off or the agent takes the request back."""

    def test_a_program_is_stopped_when_asked(self):
        started = time.monotonic()
        code, out, err = mcp._run([sys.executable, "-c", "import time; print('begun', flush=True); time.sleep(60)"], 120,
                                  stop=lambda: time.monotonic() - started > 0.6)
        self.assertEqual((code, out, err), (mcp.EXIT_STOPPED, "begun\n", "it was stopped"))
        self.assertLess(time.monotonic() - started, 15)

    def roots(self):
        """A Popen whose process may not be ended, as root's helper may not by the person; and those made."""
        real = mcp.subprocess.Popen
        made = []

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

    def test_roots_helper_is_asked_through_its_input_and_ends_by_itself(self):
        # What pkexec starts is root's: it is not stopped from here, it is told. agent-root and boswas-sysops
        # read "cancel" on their standard input; here a stand-in for them does.
        obeys = self.script("obeys", "import sys\nprint('running', flush=True)\n"
                                     "for line in sys.stdin:\n    if line.strip() == 'cancel':\n"
                                     "        print('stopped as asked'); sys.exit(3)\nprint('input ended'); sys.exit(0)\n")
        stop = mcp.Stop()
        with mock.patch.object(mcp, "PKEXEC", obeys), mock.patch.object(mcp.subprocess, "Popen", self.roots()):
            started = time.monotonic()
            threading.Timer(0.6, stop.cancelled.set).start()
            code, out, err = mcp._run([obeys], 120, stop=stop)
        self.assertEqual((code, out), (3, "running\nstopped as asked\n"), "its own end, with its own result")
        self.assertEqual(stop.how, "ended")
        self.assertLess(time.monotonic() - started, 15)
        # Not asked, it is given no line, and its input stays open while it runs (its end is not a cancel).
        quick = self.script("quick", "import sys, select\nready = select.select([sys.stdin], [], [], 0.5)[0]\n"
                                     "print('input has something' if ready else 'input is open and silent')\n")
        with mock.patch.object(mcp, "PKEXEC", quick):
            self.assertEqual(mcp._run([quick], 60)[1], "input is open and silent\n")
        # One that does not obey is waited for, then said to be still running where it cannot be stopped.
        deaf = self.script("deaf", "import time\ntime.sleep(60)\n")
        stop = mcp.Stop()
        stop.cancelled.set()
        with mock.patch.object(mcp, "PKEXEC", deaf), mock.patch.object(mcp.subprocess, "Popen", self.roots()):
            started = time.monotonic()
            code, _out, err = mcp._run([deaf], 120, stop=stop, stop_wait=1.0)
        self.assertEqual(code, mcp.EXIT_STOPPED)
        self.assertIn("asked to stop and still runs", err)
        self.assertEqual(stop.how, "runs")
        self.assertGreater(time.monotonic() - started, 0.9, "it was given the time to end by itself")

    def test_a_stop_while_the_password_is_asked_for_means_nothing_runs(self):
        # Until the person has answered the dialog, pkexec is their own process. A stop in that time used to
        # be written to its input and waited out: the dialog stayed, and with the password the change was made.
        marker = Path(self.tmp.name) / "changed"
        dialog = self.script("pkexec", f"import time\ntime.sleep(1.5)\nopen({str(marker)!r}, 'w').write('as root')\n")
        stop = mcp.Stop()
        with mock.patch.object(mcp, "PKEXEC", dialog):
            started = time.monotonic()
            threading.Timer(0.3, stop.cancelled.set).start()
            code, _out, err = mcp._run([dialog], 120, stop=stop)
        self.assertEqual((code, err, stop.how), (mcp.EXIT_STOPPED, "it was stopped", "stopped"))
        self.assertLess(time.monotonic() - started, 1.4)
        time.sleep(1.6)
        self.assertFalse(marker.exists(), "what was asked for never ran")

    def test_what_is_said_of_a_stop_is_what_happened(self):
        # The result and the record said "stopped" whenever a stop had been asked for: also for a change that
        # was made all the same, and for a helper that runs on.
        agents.choose(self.environ, "admin")
        marker = Path(self.tmp.name) / "changed"
        deaf = self.script("pkexec", "import sys, time\ntime.sleep(float(sys.argv[3].split('=')[1]))\n"
                                     f"open({str(marker)!r}, 'w').write('done')\n"
                                     "print('{\"event\": \"result\", \"ok\": true, \"message\": \"Installed.\"}')\n")
        connector = mcp.Connector(self.environ, policy_path=str(self.policy), stderr=io.StringIO())
        # It does not obey and finishes within the time it is given: the change was made, and that is said.
        with mock.patch.object(mcp, "PKEXEC", deaf), mock.patch.object(mcp.subprocess, "Popen", self.roots()), \
                mock.patch.object(mcp, "ACCESS_EVERY", 0.2):
            threading.Timer(0.3, lambda: agents.choose(self.environ, "off")).start()
            failed, text = self.call("admin_operation", {"operation": "apt-clean", "arguments": ["--seconds=1.2"]}, connector)
        self.assertFalse(failed, text)
        self.assertTrue(text.startswith("It was asked to stop (the person turned this access off) but ran to its end.\n"))
        self.assertTrue(marker.exists())
        self.assertEqual(self.records()[-1]["outcome"],
                         "ok (asked to stop: the person turned this access off; it ran to its end)")
        # It does not obey and outlasts the wait: it runs on, and nothing says it was stopped.
        marker.unlink()
        agents.choose(self.environ, "admin")
        with mock.patch.object(mcp, "PKEXEC", deaf), mock.patch.object(mcp.subprocess, "Popen", self.roots()), \
                mock.patch.object(mcp, "ACCESS_EVERY", 0.2), mock.patch.object(mcp, "STOP_WAIT", 0.5):
            threading.Timer(0.3, lambda: agents.choose(self.environ, "off")).start()
            failed, text = self.call("admin_operation", {"operation": "apt-clean", "arguments": ["--seconds=30"]}, connector)
        self.assertTrue(failed)
        self.assertTrue(text.startswith("Asked to stop (the person turned this access off), but it runs on: it cannot "
                                        "be stopped at this point."), text)
        self.assertNotIn("Stopped:", text)
        self.assertEqual(self.records()[-1]["outcome"], "asked to stop (the person turned this access off); it still runs")

    def test_a_request_taken_back_as_it_begins_is_stopped(self):
        # Between the moment a request began and the moment its call could be stopped there was a gap: a
        # cancellation that came then was lost, and the call ran to its end and was answered.
        agents.choose(self.environ, "read")
        agents.allow_logs(self.environ, True)
        slow = self.script("journalctl", "import time\nprint('a line', flush=True)\ntime.sleep(60)\n")
        connector = mcp.Connector(self.environ, policy_path=str(self.policy), stderr=io.StringIO())
        working = connector._working
        connector._working = lambda name: (connector.cancel(7), working(name))[1]      # as early as can be
        started = time.monotonic()
        with mock.patch.object(mcp, "JOURNALCTL", slow):
            reply = connector.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                      "params": {"name": "read_log", "arguments": {}}})
        self.assertIsNone(reply, "taken back: not answered")
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual(self.records()[-1]["outcome"], "stopped: the request was cancelled")

    def test_taking_back_what_does_not_wait_is_forgotten(self):
        # A cancellation for a request that was answered already (or never came) was kept: the next request
        # with that id was never answered, and after 256 of them none could be taken back any more.
        agents.choose(self.environ, "read")
        connector = self.connector()

        def feed(send):
            send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
            for _ in range(300):
                send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": "old"}})
            send({"jsonrpc": "2.0", "id": 1, "method": "ping"})
            time.sleep(0.3)                               # answered by now
            send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
            send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 2.0}})
            send({"jsonrpc": "2.0", "id": 1, "method": "ping"})
            send({"jsonrpc": "2.0", "id": 2, "method": "ping"})
            send({"jsonrpc": "2.0", "id": "old", "method": "ping"})
        self.assertEqual([reply["id"] for reply in self.serve(feed, connector)], [1, 1, 2, "old"])
        self.assertEqual((connector._waiting, connector._taken_back), ({}, set()), "nothing is kept")

    def test_nothing_ends_the_answering_but_the_end(self):
        agents.choose(self.environ, "read")
        # A fault outside what a request catches, and nobody to tell it to (no standard error).
        connector = self.connector()
        connector.stderr = object()
        real = connector.handle
        connector.handle = lambda message: (_ for _ in ()).throw(RuntimeError("x")) if message.get("id") == 1 else real(message)
        out = io.StringIO()
        lines = "".join(json.dumps({"jsonrpc": "2.0", "id": n, "method": "ping"}) + "\n" for n in (1, 2, 3))
        self.assertEqual(mcp.serve(io.StringIO(lines), out, connector), 0)
        self.assertEqual([json.loads(line)["id"] for line in out.getvalue().splitlines()], [2, 3])
        # A client that takes no more answers but keeps its end of the input open: the connector ends at once
        # (it used to read on, and with many requests waiting it never ended).
        for failure in (BrokenPipeError(), OSError(28, "No space left on device")):
            class Full(io.StringIO):
                def write(self, text, failure=failure):
                    raise failure
            read, write = os.pipe()
            with os.fdopen(write, "w") as feed, os.fdopen(read, "r") as stream:
                for number in range(300):
                    feed.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": "ping"}) + "\n")
                feed.flush()
                started = time.monotonic()
                self.assertEqual(mcp.serve(stream, Full(), self.connector()), 0)
                self.assertLess(time.monotonic() - started, 5, "with the input still open")

    def test_a_plan_does_not_outlive_the_choice_it_was_approved_under(self):
        # `--for 5m`, then a plan for an hour: ten minutes later the choice had ended and the plan's steps
        # still passed without a password.
        now = time.time()
        agents.choose(self.environ, "admin", seconds=5 * 60, now=now)
        self.answer = (0, '{"event": "result", "ok": true}', "")
        self.call("approve_plan", {"steps": [{"operation": "apt-clean"}], "reason": "tidy", "minutes": 60})
        self.assertEqual(self.started[-1][:4], [mcp.PKEXEC, mcp.SYSOPS, "plan-approve", "--minutes=4"])
        agents.choose(self.environ, "admin")              # a choice without an end: the plan as asked
        self.call("approve_plan", {"steps": [{"operation": "apt-clean"}], "reason": "tidy", "minutes": 60})
        self.assertEqual(self.started[-1][3], "--minutes=60")
        agents.choose(self.environ, "admin", seconds=60, now=now - 30)
        started = len(self.started)
        failed, text = self.call("approve_plan", {"steps": [{"operation": "apt-clean"}], "reason": "tidy"})
        self.assertTrue(failed)
        self.assertIn("ends in less than a minute", text)
        self.assertEqual(len(self.started), started)
        # And choosing a level below admin ends the plan, as turning agents off does.
        for level, cancelled in (("admin", 0), ("interact", 1), ("read", 1), ("off", 1), ("status", 0)):
            with mock.patch.object(agents, "cancel_plan") as cancel:
                self.boswas("agents", level)
            self.assertEqual(cancel.call_count, cancelled, level)

    def test_turning_the_access_off_stops_the_call_that_runs(self):
        # `boswas agents off` used to change nothing for a call that already ran.
        agents.choose(self.environ, "read")
        agents.allow_logs(self.environ, True)
        slow = self.script("journalctl", "import time\nprint('a line', flush=True)\ntime.sleep(60)\n")
        connector = mcp.Connector(self.environ, policy_path=str(self.policy), stderr=io.StringIO())
        threading.Timer(0.7, lambda: agents.choose(self.environ, "off")).start()
        started = time.monotonic()
        with mock.patch.object(mcp, "JOURNALCTL", slow), mock.patch.object(mcp, "ACCESS_EVERY", 0.2):
            failed, text = self.call("read_log", {"lines": 5}, connector)
        self.assertLess(time.monotonic() - started, 15)
        self.assertTrue(failed)
        self.assertTrue(text.startswith("Stopped: the person turned this access off.\n"), text)
        self.assertEqual(self.records()[-1]["outcome"], "stopped: the person turned this access off")
        # A level that still covers the tool stops nothing.
        agents.choose(self.environ, "admin")
        quick = self.script("journalctl2", "import time\ntime.sleep(0.8)\nprint('all of it')\n")
        threading.Timer(0.3, lambda: agents.choose(self.environ, "read")).start()
        with mock.patch.object(mcp, "JOURNALCTL", quick), mock.patch.object(mcp, "ACCESS_EVERY", 0.2):
            self.assertEqual(self.call("read_log", {"lines": 5}, connector), (False, "all of it\n"))

    def test_a_command_as_root_that_was_stopped_says_so(self):
        agents.choose(self.environ, "admin")
        self.answer = (0, json.dumps({"exit": 130, "stdout": "half\n", "stderr": "", "truncated": False,
                                      "timed_out": False, "stopped": "asked", "seconds": 4.0}), "")
        failed, text = self.call("run_root_command", {"argv": ["sleep", "60"], "reason": "r"})
        self.assertTrue(failed)
        self.assertTrue(text.startswith("The command was stopped: it was asked to stop.\n"))
        self.answer = (0, json.dumps({"exit": 130, "stdout": "", "stderr": "", "stopped": "policy"}), "")
        self.assertIn("the device's policy no longer allows it", self.call("run_root_command", {"argv": ["x"], "reason": "r"})[1])
        self.answer = (mcp.EXIT_STOPPED, '{"type": "start", "operation": "apt-upgrade"}',
                       "it was asked to stop and still runs: it cannot be stopped at this point")
        failed, text = self.call("admin_operation", {"operation": "apt-upgrade"})
        self.assertTrue(failed)
        self.assertTrue(text.startswith("The operation was asked to stop: it was asked to stop and still runs"), text)
        self.assertNotIn("ended with code", text, "it has not ended")
        self.assertIn('"operation": "apt-upgrade"', text, "what it said so far is given")

    def serve(self, feed, connector) -> list:
        """Runs the connector on a pipe that `feed(write)` writes to from another thread; the replies."""
        read, write = os.pipe()
        out = io.StringIO()

        def writer():
            with os.fdopen(write, "w", encoding="utf-8") as stream:
                def send(message):
                    stream.write(json.dumps(message) + "\n")
                    stream.flush()
                feed(send)
        thread = threading.Thread(target=writer)
        thread.start()
        with os.fdopen(read, "r", encoding="utf-8") as stream:
            self.assertEqual(mcp.serve(stream, out, connector), 0)
        thread.join()
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_an_agent_takes_a_request_back(self):
        # `notifications/cancelled` used to be read only after the call it meant had ended.
        agents.choose(self.environ, "read")
        agents.allow_logs(self.environ, True)
        slow = self.script("journalctl", "import time\nprint('a line', flush=True)\ntime.sleep(60)\n")
        connector = mcp.Connector(self.environ, policy_path=str(self.policy), stderr=io.StringIO())

        def feed(send):
            send({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_log", "arguments": {}}})
            send({"jsonrpc": "2.0", "id": 2, "method": "ping"})              # waits its turn
            send({"jsonrpc": "2.0", "id": 3, "method": "ping"})
            time.sleep(0.8)
            send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 3}})   # not begun yet
            send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1, "reason": "the user"}})
            send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": ["x"]}})
            send({"jsonrpc": "2.0", "method": "notifications/cancelled"})
            send({"jsonrpc": "2.0", "id": 4, "method": "ping"})
        started = time.monotonic()
        with mock.patch.object(mcp, "JOURNALCTL", slow):
            replies = self.serve(feed, connector)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual([reply["id"] for reply in replies], [2, 4],
                         "the call that was taken back is not answered, nor the one taken back before its turn")
        self.assertEqual(self.records()[-1]["outcome"], "stopped: the request was cancelled")
        self.assertEqual(self.records()[-1]["tool"], "read_log")

    def test_requests_are_answered_in_the_order_they_came(self):
        agents.choose(self.environ, "interact")
        connector = self.connector(start=lambda argv: (time.sleep(0.05), (0, ""))[1])

        def feed(send):
            for number in range(40):
                send({"jsonrpc": "2.0", "id": number, "method": "tools/call",
                      "params": {"name": "open_settings", "arguments": {"page": f"page{number}"}}} if number % 4 == 0
                     else {"jsonrpc": "2.0", "id": number, "method": "ping"})
        replies = self.serve(feed, connector)
        self.assertEqual([reply["id"] for reply in replies], list(range(40)))

    def test_what_decides_a_stop(self):
        stop = mcp.Stop(lambda: False)
        self.assertFalse(stop(), "the access is not read again before a second has passed")
        with mock.patch.object(mcp, "ACCESS_EVERY", 0.0):
            self.assertTrue(stop())
        self.assertEqual(stop.why, "the person turned this access off")
        stop = mcp.Stop()
        self.assertFalse(stop())
        stop.cancelled.set()
        self.assertTrue(stop())
        self.assertEqual(stop.why, "the request was cancelled")


if __name__ == "__main__":
    unittest.main()
