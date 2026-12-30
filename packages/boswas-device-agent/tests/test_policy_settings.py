"""Optional policy settings: direct Wine, the update channel and the required EDR agent.

Run: python3 -B -m unittest discover -s tests

They are validated like every other field, absent unless set (so a policy
without them stays valid for older agents), and applied on the device as
managed files that root units and `boswas status` read: the WinCompat policy
(DIRECT_WINE), managed-update.conf (CHANNEL) and managed-security.conf
(REQUIRED_EDR).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agent_testlib  # noqa: E402,F401  (sets up the import paths)
from test_service import AgentCase  # noqa: E402

from boswas_agent import daemon, policydoc  # noqa: E402
from boswas_compat import policy as compat_policy  # noqa: E402


def policy(sequence=2, **parts):
    doc = policydoc.default_policy(sequence=sequence, issued_at=f"2026-0{min(sequence, 9)}-01T00:00:00Z")
    for key, value in parts.items():
        section, _, field = key.partition("__")
        if field:
            doc[section][field] = value
        else:
            doc[section] = value
    return doc


class ValidationTests(unittest.TestCase):
    def test_the_settings_are_optional(self):
        self.assertEqual(policydoc.validate_policy(policydoc.default_policy()), [])
        self.assertNotIn("security", policydoc.default_policy())
        doc = policy(compat__direct_wine="allow", updates__channel="qa", security={"required_edr": "wazuh-agent"})
        self.assertEqual(policydoc.validate_policy(doc), [])
        self.assertEqual(policydoc.validate_policy(policy(security={"required_edr": None})), [])

    def test_bad_values_are_refused(self):
        for doc, problem in ((policy(compat__direct_wine="yes"), "policy.compat.direct_wine"),
                             (policy(updates__channel="beta"), "policy.updates.channel"),
                             (policy(security={"required_edr": "a b"}), "policy.security.required_edr"),
                             (policy(security={"required_edr": "x" * 65}), "policy.security.required_edr"),
                             (policy(security={"required_edr": "x", "other": 1}), "unknown key 'other'"),
                             (policy(security={}), "missing key 'required_edr'"),
                             (policy(security="mdatp"), "policy.security: must be an object"),
                             (policy(updates__channels="qa"), "unknown key 'channels'")):
            problems = policydoc.validate_policy(doc)
            self.assertTrue(any(problem in p for p in problems), (problem, problems))

    def test_the_longest_pause_of_updates(self):
        # 0 (never) to 35 days; absent: the device's own limit. Written for boswas-sysops' update-pause.
        self.assertIsNone(policydoc.max_update_pause_days(policydoc.default_policy()))
        self.assertIsNone(policydoc.max_update_pause_days(policy(security={"required_edr": None})))
        self.assertNotIn("MAX_UPDATE_PAUSE_DAYS", policydoc.render_security_conf(policy(security={"required_edr": None})))
        for days in (0, 1, 7, 35):
            doc = policy(security={"required_edr": None, "max_update_pause_days": days})
            self.assertEqual(policydoc.validate_policy(doc), [], days)
            self.assertEqual(policydoc.max_update_pause_days(doc), days)
            self.assertIn(f'MAX_UPDATE_PAUSE_DAYS="{days}"\n', policydoc.render_security_conf(doc))
        self.assertEqual(policydoc.MAX_UPDATE_PAUSE_DAYS, 35)
        for bad in (-1, 36, 7.0, "7", True, None, [7]):
            problems = policydoc.validate_policy(policy(security={"required_edr": None, "max_update_pause_days": bad}))
            self.assertTrue(any("policy.security.max_update_pause_days" in p for p in problems), (bad, problems))
        for not_a_number in (7.0, "7", True, None, [7]):
            self.assertIsNone(policydoc.max_update_pause_days({"security": {"max_update_pause_days": not_a_number}}))
        schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" / "policy-v1.schema.json").read_text())
        entry = schema["properties"]["security"]["properties"]["max_update_pause_days"]
        self.assertEqual((entry["type"], entry["minimum"], entry["maximum"]), ("integer", 0, 35))
        self.assertNotIn("max_update_pause_days", schema["properties"]["security"]["required"])

    def test_ai_agents(self):
        # ADR-0089: what AI agents may do, the organisation's limit.
        self.assertNotIn("ai_agents", policydoc.default_policy())
        self.assertIsNone(policydoc.render_agents_conf(policydoc.default_policy()))
        for value in ({"access": "allow"}, {"access": "interact"}, {"access": "read"}, {"access": "deny"},
                      {"access": "allow", "root_commands": "deny"}):
            self.assertEqual(policydoc.validate_policy(policy(ai_agents=value)), [], value)
        for value, problem in (({"access": "admin"}, "policy.ai_agents.access"), ({}, "missing key 'access'"),
                               ({"access": "allow", "root_commands": "yes"}, "policy.ai_agents.root_commands"),
                               ({"access": "read", "other": 1}, "unknown key 'other'"),
                               ("deny", "policy.ai_agents: must be an object")):
            problems = policydoc.validate_policy(policy(ai_agents=value))
            self.assertTrue(any(problem in p for p in problems), (value, problems))
        text = policydoc.render_agents_conf(policy(ai_agents={"access": "allow", "root_commands": "deny"}))
        self.assertIn('AGENTS="allow"\nROOT_COMMANDS="deny"\n', text)
        self.assertIn("MANAGED", text)
        self.assertIn('ROOT_COMMANDS="allow"', policydoc.render_agents_conf(policy(ai_agents={"access": "allow"})))
        self.assertIn('AGENTS="read"\nROOT_COMMANDS="deny"', policydoc.render_agents_conf(
            policy(ai_agents={"access": "read", "root_commands": "allow"})), "root commands only with allow")
        # ADR-0101: reading, and starting applications and opening Settings; nothing as root.
        self.assertIn('AGENTS="interact"\nROOT_COMMANDS="deny"', policydoc.render_agents_conf(
            policy(ai_agents={"access": "interact", "root_commands": "allow"})))

    def test_rendering(self):
        doc = policy(compat__direct_wine="allow", updates__channel="stable", security={"required_edr": "mdatp"})
        compat_text = policydoc.render_compat_policy(doc)
        self.assertIn('DIRECT_WINE="allow"\n', compat_text)
        self.assertIn('DIRECT_WINE="deny"\n', policydoc.render_compat_policy(policydoc.default_policy()))
        self.assertIn('CHANNEL="stable"\n', policydoc.render_update_conf(doc))
        self.assertIn('REQUIRED_EDR="mdatp"\n', policydoc.render_security_conf(doc))
        self.assertIsNone(policydoc.render_update_conf(policydoc.default_policy()))
        self.assertIsNone(policydoc.render_security_conf(policydoc.default_policy()))
        self.assertIn('REQUIRED_EDR=""\n', policydoc.render_security_conf(policy(security={"required_edr": None})))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.conf"
            path.write_text(compat_text)
            parsed = compat_policy.Policy.load(path)
        self.assertEqual((parsed.problems, parsed.direct_wine), ((), True))


class DeviceTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.enroll()

    def apply(self, doc):
        self.cp.set_policy(doc)
        self.agent.sync()

    def test_the_device_writes_the_managed_files_and_removes_them_again(self):
        self.apply(policy(2, compat__direct_wine="allow", updates__channel="qa",
                          security={"required_edr": "falcon-sensor"}, ai_agents={"access": "read"}))
        self.assertIn('AGENTS="read"', self.paths.managed_agents.read_text())
        self.assertEqual(self.paths.managed_agents.stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.agent.policy.version(), "default-2")
        self.assertIn('DIRECT_WINE="allow"', self.paths.managed_policy.read_text())
        self.assertIn('CHANNEL="qa"', self.paths.managed_update.read_text())
        self.assertIn('REQUIRED_EDR="falcon-sensor"', self.paths.managed_security.read_text())
        for path in (self.paths.managed_update, self.paths.managed_security):
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.agent.policy.update_channel(), "qa")
        self.apply(policy(3))
        self.assertFalse(self.paths.managed_update.exists())
        self.assertFalse(self.paths.managed_security.exists())
        self.assertFalse(self.paths.managed_agents.exists())
        self.assertIn('DIRECT_WINE="deny"', self.paths.managed_policy.read_text())
        self.apply(policy(4, updates__channel="stable"))
        self.agent.unenroll()
        self.assertFalse(self.paths.managed_update.exists())

    def test_the_status_report_names_the_policy_channel(self):
        (self.paths.root / "etc/boswas/update.conf").write_text('CHANNEL="dev"\n')
        self.agent.refresh_inventory(force=True)
        self.agent.sync()
        status = [d for k, d in self.cp.sent if k == "status"]
        self.assertEqual(status[-1]["update"]["channel"], "dev", "update.conf without a policy channel")
        self.apply(policy(2, updates__channel="stable"))
        self.agent.refresh_inventory(force=True)
        self.agent.sync()
        status = [d for k, d in self.cp.sent if k == "status"]
        self.assertEqual(status[-1]["update"]["channel"], "stable")

    def test_root_units_apply_the_settings_outside_the_agent(self):
        self.agent.is_root = True
        self.apply(policy(2, updates__channel="qa"))
        started = [c for c in self.run_calls if c[:2] == ["systemctl", "start"]]
        self.assertIn(["systemctl", "start", "--no-block", "boswas-apt-sources.service"], started)
        self.assertIn(["systemctl", "start", "--no-block", "boswas-wine-policy.service"], started)
        self.run_calls.clear()
        self.agent.sync()
        self.assertEqual([c for c in self.run_calls if c[:2] == ["systemctl", "start"]], [], "only when it changed")
        self.agent.is_root = False
        self.apply(policy(3))
        self.assertEqual([c for c in self.run_calls if c[:2] == ["systemctl", "start"]], [],
                         "not as an unprivileged test agent")
        self.assertEqual(daemon.POLICY_UNITS, ("boswas-apt-sources.service", "boswas-wine-policy.service",
                                               "boswas-update-resume.service"))

    def test_the_longest_pause_of_updates_reaches_the_device_and_ends_a_pause(self):
        self.agent.is_root = True
        self.apply(policy(2, security={"required_edr": None, "max_update_pause_days": 7}))
        text = self.paths.managed_security.read_text()
        self.assertIn('MAX_UPDATE_PAUSE_DAYS="7"\n', text)
        self.assertEqual(self.paths.managed_security.stat().st_mode & 0o777, 0o644)
        # boswas-sysops' unit looks at once whether a pause is still allowed.
        self.assertIn(["systemctl", "start", "--no-block", "boswas-update-resume.service"],
                      [c for c in self.run_calls if c[:2] == ["systemctl", "start"]])
        self.apply(policy(3, security={"required_edr": None, "max_update_pause_days": 0}))
        self.assertIn('MAX_UPDATE_PAUSE_DAYS="0"\n', self.paths.managed_security.read_text())
        self.apply(policy(4, security={"required_edr": None}))
        self.assertNotIn("MAX_UPDATE_PAUSE_DAYS", self.paths.managed_security.read_text())
        self.apply(policy(5))
        self.assertFalse(self.paths.managed_security.exists(), "no limit of the organisation's any more")


if __name__ == "__main__":
    unittest.main()
