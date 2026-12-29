"""Plans an AI agent asks the person to approve once (ADR-0097): approving, the polkit check, status, cancel."""

from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sysops_fixtures import Harness  # noqa: E402

from boswas_sysops import AGENT_HELPER_PATH, cli, plans  # noqa: E402
from boswas_sysops.protocol import EXIT_CODES, Emitter, SysopsError  # noqa: E402

PACKAGE = Path(__file__).resolve().parents[1]
ALLOWED = set(cli.OPERATIONS) - cli.AGENT_REFUSED
NOW = 1_800_000_000.0


def setUpModule():
    # The package build runs the tests as root on a host without a polkitd user (every device has one):
    # there the plans go to the user running the tests.
    patcher = mock.patch.object(plans, "_polkit_owner", return_value=(os.getuid(), os.getgid()))
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def users(name):
    if name == "dipak":
        return SimpleNamespace(pw_uid=1000)
    if name == "other":
        return SimpleNamespace(pw_uid=1001)
    raise KeyError(name)


class ParseTest(unittest.TestCase):
    def test_steps_are_separated_by_semicolons(self):
        minutes, steps = plans.parse(["--minutes=10", "apt-install", "foo", "bar", ";", "journal-read",
                                      "--unit=ssh"], ALLOWED)
        self.assertEqual(minutes, 10)
        self.assertEqual(steps, [("apt-install", ["foo", "bar"]), ("journal-read", ["--unit=ssh"])])
        self.assertEqual(plans.parse(["apt-clean"], ALLOWED), (30, [("apt-clean", [])]))

    def test_what_cannot_be_a_plan(self):
        bad = [
            [],                                                   # no step
            [";"], ["apt-clean", ";"], ["apt-clean", ";", ";", "apt-clean"],   # empty steps
            ["--minutes=0", "apt-clean"], ["--minutes=61", "apt-clean"], ["--minutes", "apt-clean"],
            ["recovery-key-show"], ["realm-join", "example.com"],  # secrets, never
            ["plan-approve", "apt-clean"], ["plan-cancel"],        # no plans in plans
            ["nonsense"],
            ["apt-install", "two words"], ["apt-install", ""], ["apt-install", "a\tb"], ["apt-install", "x" * 513],
            ["apt-install", "a;b"],
            ["apt-clean"] * 1 + [x for _ in range(20) for x in (";", "apt-clean")],   # 21 steps
        ]
        for args in bad:
            with self.assertRaises(SysopsError, msg=args):
                plans.parse(args, ALLOWED)

    def test_the_command_line_is_what_pkexec_reports(self):
        self.assertEqual(plans.command_line("apt-install", ["foo", "bar"]),
                         f"{AGENT_HELPER_PATH} apt-install foo bar")


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.h = Harness(uid=1000)
        self.addCleanup(self.h.close)
        self.directory = self.h.path(plans.PLAN_DIR)

    def approve(self, *args):
        return plans.approve(self.h.ctx, list(args), ALLOWED, now=NOW)

    def use(self, line, user="dipak", now=NOW + 60):
        return plans.use_step(self.directory, user, line, now=now, lookup=users)

    def test_approving_keeps_the_plan_for_the_caller_only(self):
        message, data = self.approve("--minutes=15", "apt-install", "foo", ";", "apt-clean")
        self.assertIn("15 minutes", message)
        self.assertIn("apt-install foo; apt-clean", message)
        self.assertEqual(data["plan"]["expires_in_minutes"], 15)
        path = Path(self.directory) / "1000.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(Path(self.directory).stat().st_mode), 0o700)
        plan = json.loads(path.read_text())
        self.assertEqual([s["command_line"] for s in plan["steps"]],
                         [f"{AGENT_HELPER_PATH} apt-install foo", f"{AGENT_HELPER_PATH} apt-clean"])

    def test_as_root_without_a_polkitd_user_no_plan_is_kept(self):
        with mock.patch.object(plans, "_polkit_owner", return_value=None), \
                mock.patch.object(plans.os, "geteuid", return_value=0):
            with self.assertRaises(SysopsError):
                self.approve("apt-clean")
        self.assertFalse(os.path.exists(self.directory))

    def test_each_step_passes_once(self):
        self.approve("apt-install", "foo", ";", "apt-install", "foo")
        line = f"{AGENT_HELPER_PATH} apt-install foo"
        self.assertTrue(self.use(line))
        self.assertTrue(self.use(line), "the same step twice in the plan: twice")
        self.assertFalse(self.use(line))
        _, data = plans.status(self.h.ctx, [], now=NOW + 60)
        self.assertEqual([s["used"] for s in data["plan"]["steps"]], [True, True])

    def test_only_the_exact_step_of_the_persons_own_plan_before_it_expires(self):
        self.approve("--minutes=5", "apt-install", "foo")
        line = f"{AGENT_HELPER_PATH} apt-install foo"
        self.assertFalse(self.use(f"{AGENT_HELPER_PATH} apt-install foo bar"))
        self.assertFalse(self.use(f"{AGENT_HELPER_PATH} apt-install fo"))
        self.assertFalse(self.use(f"/usr/libexec/boswas/sysops apt-install foo"))
        self.assertFalse(self.use(line, user="other"))
        self.assertFalse(self.use(line, user="nobody-known"))
        self.assertFalse(self.use(line, now=NOW + 5 * 60 + 1))
        self.assertTrue(self.use(line, now=NOW + 5 * 60 - 1))

    def test_a_new_plan_replaces_the_last(self):
        self.approve("apt-install", "foo")
        self.approve("apt-clean")
        self.assertFalse(self.use(f"{AGENT_HELPER_PATH} apt-install foo"))
        self.assertTrue(self.use(f"{AGENT_HELPER_PATH} apt-clean"))

    def test_a_plan_file_not_written_by_approve_is_not_trusted(self):
        os.makedirs(self.directory, exist_ok=True)
        line = f"{AGENT_HELPER_PATH} apt-clean"
        step = {"operation": "apt-clean", "arguments": [], "command_line": line, "used": False}
        for plan in ({"schema": "other", "uid": 1000, "expires": NOW + 999, "steps": [step]},
                     {"schema": plans.PLAN_SCHEMA, "uid": 1001, "expires": NOW + 999, "steps": [step]},
                     {"schema": plans.PLAN_SCHEMA, "uid": 1000, "expires": "never", "steps": [step]}):
            (Path(self.directory) / "1000.json").write_text(json.dumps(plan))
            self.assertFalse(self.use(line), plan)
        (Path(self.directory) / "1000.json").write_text("{not json")
        self.assertFalse(self.use(line))
        os.unlink(Path(self.directory) / "1000.json")
        os.symlink(self.h.path("/elsewhere.json"), Path(self.directory) / "1000.json")
        self.assertFalse(self.use(line), "never through a link")

    def test_status_and_cancel(self):
        self.assertEqual(plans.status(self.h.ctx, [], now=NOW)[1], {"plan": None})
        self.approve("apt-clean")
        message, data = plans.status(self.h.ctx, [], now=NOW + 60)
        self.assertIn("1 step(s)", message)
        self.assertEqual(plans.status(self.h.ctx, [], now=NOW + 31 * 60)[1], {"plan": None}, "expired")
        self.assertEqual(plans.cancel(self.h.ctx, [])[1], {"cancelled": True})
        self.assertFalse(self.use(f"{AGENT_HELPER_PATH} apt-clean"))
        self.assertEqual(plans.cancel(self.h.ctx, [])[1], {"cancelled": False})


class CliTest(unittest.TestCase):
    def test_plans_are_agent_sysops_only_and_cancelling_always_works(self):
        with tempfile.TemporaryDirectory() as directory:
            policy = Path(directory) / "agents.conf"
            h = Harness()
            self.addCleanup(h.close)
            env = {"PKEXEC_UID": "1000"}

            def run(*argv, agent=True):
                h.ctx.emit = Emitter(io.StringIO())
                return cli.main(list(argv), ctx=h.ctx, euid=0, environ=env, stdin=False, agent=agent,
                                agents_policy=str(policy))

            self.assertEqual(run("plan-approve", "apt-clean", agent=False), EXIT_CODES["INVALID_ARGUMENT"])
            self.assertEqual(run("plan-approve", "apt-clean"), EXIT_CODES["NOT_ALLOWED"], "no device policy: nothing")
            policy.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')   # as shipped (ADR-0100)
            self.assertEqual(run("plan-approve", "apt-clean"), 0)
            policy.write_text('AGENTS="read"\n')
            self.assertEqual(run("plan-approve", "apt-clean"), EXIT_CODES["NOT_ALLOWED"])
            self.assertEqual(run("plan-status"), 0)
            self.assertEqual(run("plan-cancel"), 0)
            self.assertFalse(os.path.exists(h.path(f"{plans.PLAN_DIR}/1000.json")))


class RuleTest(unittest.TestCase):
    def test_the_rule_asks_the_check_for_agent_sysops_steps_only(self):
        rule = (PACKAGE / "data" / "50-boswas-agent-plan.rules").read_text(encoding="utf-8")
        self.assertIn('action.id === prefix + "plan-approve"', rule, "approving a plan always asks")
        self.assertIn('"com.boswas.agent.sysops."', rule)
        self.assertIn("!subject.local || !subject.active", rule)
        self.assertIn('program !== "/usr/libexec/boswas/agent-sysops"', rule)
        self.assertIn('polkit.spawn(["/usr/libexec/boswas/agent-plan-check", String(subject.user), String(line), '
                      'String(subject.pid)])',
                      rule)
        self.assertEqual(rule.count("polkit.Result.YES"), 1)
        self.assertNotIn("agent.root", rule, "commands as root are never part of a plan")
        check = (PACKAGE / "bin" / "agent-plan-check").read_text(encoding="utf-8")
        self.assertTrue(check.startswith("#!/usr/bin/python3 -IB\n"))
        rules = (PACKAGE / "debian" / "rules").read_text(encoding="utf-8")
        self.assertIn("bin/agent-plan-check $(PKG)/usr/libexec/boswas/agent-plan-check", rules)
        self.assertIn("/usr/share/polkit-1/rules.d/50-boswas-agent-plan.rules", rules)


if __name__ == "__main__":
    unittest.main()
