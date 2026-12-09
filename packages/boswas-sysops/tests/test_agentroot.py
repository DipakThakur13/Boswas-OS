"""agent-root: a command as root for an AI agent, after the administrator allowed it (ADR-0078)."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boswas_sysops import agentroot  # noqa: E402


class AgentRootTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.policy = self.base / "agents.conf"
        self.ran: list[list[str]] = []

    def root(self, path: str) -> str:
        return str(self.base / path.lstrip("/"))

    def runner(self, argv):
        self.ran.append(argv)
        return {"exit": 0, "stdout": "done\n", "stderr": "", "truncated": False, "seconds": 0.0}

    def main(self, argv, euid=0, environ=None, exists=lambda path, mode: path in ("/usr/bin/apt-get", "/usr/sbin/ufw")):
        out = io.StringIO()
        code = agentroot.main(argv, euid=euid, environ={"PKEXEC_UID": "1000"} if environ is None else environ,
                              stdout=out, policy_path=str(self.policy), root=self.root, runner=self.runner,
                              exists=exists)
        return code, out.getvalue()

    def log(self) -> str:
        path = self.base / "var/log/boswas/sysops.log"
        return path.read_text() if path.exists() else ""

    def test_only_as_root_through_pkexec(self):
        self.assertEqual(self.main(["--", "apt-get", "update"], euid=1000)[0], agentroot.EXIT_NOT_ROOT)
        self.assertEqual(self.main(["--", "apt-get", "update"], environ={})[0], agentroot.EXIT_NOT_ROOT)
        self.assertEqual(self.ran, [])

    def test_a_command_runs_by_its_full_path_and_is_recorded(self):
        code, out = self.main(["--", "apt-get", "install", "-y", "htop"])
        self.assertEqual(code, 0)
        self.assertEqual(self.ran, [["/usr/bin/apt-get", "install", "-y", "htop"]], "found in the fixed path")
        self.assertEqual(json.loads(out)["stdout"], "done\n")
        line = self.log()
        self.assertIn("uid=1000 op=agent-root", line)
        self.assertIn('["apt-get", "install", "-y", "htop"]', line)
        self.assertIn("code=EXIT_0", line)

    def test_refusals_are_recorded_and_run_nothing(self):
        self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        self.assertEqual(self.main(["--", "ufw", "disable"])[0], agentroot.EXIT_DENIED)
        self.policy.write_text('AGENTS="read"\nROOT_COMMANDS="allow"\n')
        self.assertEqual(self.main(["--", "ufw", "disable"])[0], agentroot.EXIT_DENIED, "read-only agents")
        self.policy.write_text('ROOT_COMMANDS="perhaps"\n')
        self.assertEqual(self.main(["--", "ufw", "disable"])[0], agentroot.EXIT_DENIED, "unknown is deny")
        self.policy.unlink()
        self.assertEqual(self.main(["--", "nosuchtool"])[0], agentroot.EXIT_USAGE)
        self.assertEqual(self.main(["--", "./ufw"])[0], agentroot.EXIT_USAGE, "relative paths are not searched")
        self.assertEqual(self.main(["--"])[0], agentroot.EXIT_USAGE)
        self.assertEqual(self.main(["--", "ufw", "a\0b"])[0], agentroot.EXIT_USAGE)
        self.assertEqual(self.main(["--", "ufw"] + ["x"] * 70)[0], agentroot.EXIT_USAGE)
        self.assertEqual(self.ran, [])
        log = self.log()
        for code in ("DENIED_BY_POLICY", "NOT_FOUND", "INVALID"):
            self.assertIn(f"code={code}", log)

    def test_an_unreadable_policy_denies(self):
        self.policy.mkdir()
        self.assertFalse(agentroot.policy_allows(str(self.policy)))

    def test_the_organisations_policy_can_only_make_it_stricter(self):
        # ADR-0089: managed-agents.conf from the signed Control Plane policy, checked again as root.
        from boswas_sysops import agentpolicy
        managed = self.base / "managed-agents.conf"
        self.assertTrue(agentpolicy.policy_allows(str(self.policy), str(managed)))
        managed.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        self.assertFalse(agentpolicy.policy_allows(str(self.policy), str(managed)))
        self.assertTrue(agentpolicy.agents_may_change(str(self.policy), str(managed)))
        managed.write_text('AGENTS="read"\n')
        self.assertFalse(agentpolicy.agents_may_change(str(self.policy), str(managed)))
        managed.write_text('AGENTS="allow"\n')
        self.policy.write_text('AGENTS="read"\n')
        self.assertFalse(agentpolicy.agents_may_change(str(self.policy), str(managed)), "never looser")
        self.assertTrue(agentroot.policy_allows(str(self.base / "missing.conf")), "as shipped: allowed")

    def test_the_command_runs_with_nothing_of_the_callers(self):
        # A real run (as whoever runs the tests): no shell, stdin empty, the fixed environment, in /.
        with tempfile.TemporaryDirectory() as here:
            os.environ["BOSWAS_SECRET_OF_THE_CALLER"] = "x"
            try:
                result = agentroot.run([sys.executable, "-c",
                                        "import os, sys; print(os.getcwd(), sorted(os.environ), repr(sys.stdin.read()))"])
            finally:
                del os.environ["BOSWAS_SECRET_OF_THE_CALLER"]
        self.assertEqual(result["exit"], 0)
        cwd, rest = result["stdout"].split(" ", 1)
        self.assertEqual(cwd, "/")
        self.assertNotIn("BOSWAS_SECRET_OF_THE_CALLER", rest)
        self.assertIn("'PATH'", rest)
        self.assertTrue(rest.strip().endswith("''"), "standard input is empty")
        slow = agentroot.run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.5)
        self.assertEqual(slow["exit"], 124, "stopped at its time limit")


if __name__ == "__main__":
    unittest.main()
