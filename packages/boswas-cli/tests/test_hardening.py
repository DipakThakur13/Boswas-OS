"""The benchmark's checks and the EDR check of `boswas status`.

Run: python3 -B -m unittest discover -s tests

System state comes from a fake root (BOSWAS_SYSROOT); systemctl is stubbed.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
sys.path.insert(0, str(HERE.parents[1]))

from boswas_cli import checks, edr, hardening, main, system  # noqa: E402

BASELINE_SYSCTL = (REPO / "security/hardening/sysctl.d/60-boswas-hardening.conf").read_text()
BASELINE_PWQUALITY = (REPO / "security/hardening/pwquality.conf.d/50-boswas.conf").read_text()
BASELINE_SSHD = (REPO / "security/hardening/sshd_config.d/50-boswas.conf").read_text()
DEBIAN_SSHD_CONFIG = """\
# Debian's sshd_config (abridged)
Include /etc/ssh/sshd_config.d/*.conf
KbdInteractiveAuthentication no
UsePAM yes
X11Forwarding yes
PrintMotd no
Subsystem sftp /usr/lib/openssh/sftp-server
"""


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        env = mock.patch.dict(os.environ, {"BOSWAS_SYSROOT": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.active: set[str] = set()
        patcher = mock.patch.object(system, "run", side_effect=self.fake_run)
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.root / "run/systemd/system").mkdir(parents=True)

    def fake_run(self, cmd, timeout=10.0):
        if cmd[:2] == ["systemctl", "is-active"]:
            return (0, "active") if cmd[2] in self.active else (3, "inactive")
        return 127, ""

    def write(self, path, text, mode=0o644):
        p = self.root / path.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        os.chmod(p, mode)
        return p


class KernelTests(Base):
    def proc(self, values):
        for key, value in values.items():
            self.write("/proc/sys/" + key.replace(".", "/"), f"{value}\n")

    def test_baseline_values_pass_and_differences_warn(self):
        self.write(hardening.BASELINE_SYSCTL, BASELINE_SYSCTL)
        wanted = hardening.baseline_sysctl()
        self.assertEqual(wanted, hardening.DEFAULT_SYSCTL, "the built-in copy matches the shipped baseline")
        self.assertNotIn("fs.suid_dumpable", wanted, "that is the core-dumps check")
        self.proc(wanted)
        self.assertEqual(hardening.kernel_hardening().status, "PASS")
        self.proc({"kernel.kptr_restrict": "0", "kernel.sysrq": "1"})
        result = hardening.kernel_hardening()
        self.assertEqual(result.status, "WARN")
        self.assertIn("kernel.kptr_restrict=0 (baseline 2)", result.detail)
        self.assertIn("2 of 25 differ", result.detail)

    def test_unreadable_parameters_are_unknown(self):
        self.assertEqual(hardening.kernel_hardening().status, "UNKNOWN")


class PasswordTests(Base):
    def setUp(self):
        super().setUp()
        self.write("/etc/security/pwquality.conf", "# minlen = 8\n")
        self.write("/etc/security/pwquality.conf.d/50-boswas.conf", BASELINE_PWQUALITY)
        self.write("/etc/pam.d/common-password", "password requisite pam_pwquality.so retry=3\n"
                                                  "password [success=1 default=ignore] pam_unix.so obscure yescrypt\n")

    def test_the_baseline_passes(self):
        result = hardening.password_policy()
        self.assertEqual(result.status, "PASS", result.detail)
        self.assertIn("at least 12 characters, 2 classes", result.detail)

    def test_weaker_settings_warn(self):
        self.write("/etc/security/pwquality.conf.d/90-local.conf", "minlen = 8\n")
        self.assertIn("minimum length 8", hardening.password_policy().detail, "a later file overrides")
        self.write("/etc/security/pwquality.conf.d/50-boswas.conf", "minlen = 14\nminclass = 3\n")
        os.unlink(self.root / "etc/security/pwquality.conf.d/90-local.conf")
        self.assertEqual(hardening.password_policy().detail, "not enforced for root")
        self.write("/etc/pam.d/common-password", "# password requisite pam_pwquality.so\npassword pam_unix.so\n")
        self.assertIn("pam_pwquality is not in common-password", hardening.password_policy().detail)

    def test_no_libpwquality_warns(self):
        for path in ("etc/security/pwquality.conf", "etc/security/pwquality.conf.d/50-boswas.conf"):
            os.unlink(self.root / path)
        self.assertEqual(hardening.password_policy().status, "WARN")


class SshTests(Base):
    def test_no_server_passes(self):
        self.assertEqual(hardening.ssh_hardening().detail, "no SSH server installed")

    def test_debian_defaults_with_the_boswas_drop_in(self):
        self.write("/usr/sbin/sshd", "")
        self.write("/etc/ssh/sshd_config", DEBIAN_SSHD_CONFIG)
        self.assertEqual(hardening.ssh_hardening().status, "FAIL", "Debian alone allows password logins")
        self.write("/etc/ssh/sshd_config.d/50-boswas.conf", BASELINE_SSHD)
        result = hardening.ssh_hardening()
        self.assertEqual(result.status, "PASS", result.detail)
        self.assertIn("at most 3 tries", result.detail)

    def test_first_value_wins_and_match_blocks_end_the_global_part(self):
        self.write("/usr/sbin/sshd", "")
        self.write("/etc/ssh/sshd_config.d/10-first.conf", "PermitRootLogin yes\n")
        self.write("/etc/ssh/sshd_config.d/50-boswas.conf", BASELINE_SSHD)
        self.write("/etc/ssh/sshd_config", DEBIAN_SSHD_CONFIG + "Match User backup\n PasswordAuthentication yes\n")
        result = hardening.ssh_hardening()
        self.assertEqual((result.status, result.detail), ("FAIL", "allows permitrootlogin=yes"))
        os.unlink(self.root / "etc/ssh/sshd_config.d/10-first.conf")
        self.write("/etc/ssh/sshd_config.d/60-local.conf", "MaxAuthTries 6\n")
        self.assertEqual(hardening.ssh_hardening().status, "PASS", "the Boswas value came first")
        self.write("/etc/ssh/sshd_config.d/40-local.conf", "MaxAuthTries 6\n")
        self.assertEqual(hardening.ssh_hardening().detail, "MaxAuthTries 6")


class CoreTimeTests(Base):
    def test_core_dumps(self):
        self.write("/proc/sys/fs/suid_dumpable", "0\n")
        self.assertEqual(hardening.core_dumps().status, "PASS")
        self.write("/proc/sys/fs/suid_dumpable", "2\n")
        self.assertEqual(hardening.core_dumps().status, "WARN")

    def test_time_sync(self):
        self.assertEqual(hardening.time_sync().status, "WARN")
        self.active.add("systemd-timesyncd.service")
        self.assertEqual(hardening.time_sync().detail, "systemd-timesyncd.service active")
        os.rmdir(self.root / "run/systemd/system")
        self.assertEqual(hardening.time_sync().status, "UNKNOWN")


class WineDirectTests(Base):
    def test_states(self):
        result = hardening.wine_direct()
        self.assertEqual((result.status, result.scored), ("INFO", False))
        self.write("/usr/lib/wine/wine64", "")
        with mock.patch.object(system, "is_root", return_value=False):
            self.assertEqual(hardening.wine_direct().status, "UNKNOWN")
        with mock.patch.object(system, "is_root", return_value=True):
            self.assertEqual(hardening.wine_direct().status, "WARN", "profile not loaded")
            self.write("/sys/kernel/security/apparmor/profiles", "boswas-wine-direct (enforce)\n")
            self.assertEqual(hardening.wine_direct().status, "PASS")
            # What PASS guards and what it does not (security review, round 8: office-release finding 2).
            detail = hardening.wine_direct().detail
            for words in ("casual use", "not a determined user", "dynamic loader (ld.so)", "user namespace"):
                self.assertIn(words, detail)
            # The sandbox runner's path on the host would let anyone start Wine under boswas-winapp.
            self.write("/run/boswas-winapp/winapp-exec", "#!/bin/sh\n")
            self.assertEqual(hardening.wine_direct().status, "WARN")
            self.assertIn("/run/boswas-winapp exists outside the sandbox", hardening.wine_direct().detail)
            os.remove(self.root / "run/boswas-winapp/winapp-exec")
            os.rmdir(self.root / "run/boswas-winapp")
            self.write("/sys/kernel/security/apparmor/profiles", "boswas-wine-direct (complain)\n")
            self.assertEqual(hardening.wine_direct().status, "WARN")
        self.write("/etc/boswas/compat/policy.conf", 'DIRECT_WINE="allow"\n')
        self.assertIn("allowed by policy", hardening.wine_direct().detail)
        self.write("/var/lib/boswas/compat/policy.conf", 'DIRECT_WINE="deny"\n')
        with mock.patch.object(system, "is_root", return_value=True):
            self.assertEqual(hardening.wine_direct().status, "WARN", "the managed policy decides: denied, "
                                                                     "but the profile is in complain mode")


class EdrTests(Base):
    def require(self, name, managed=False, mode=0o644):
        path = edr.MANAGED if managed else edr.LOCAL
        self.write(path, f'REQUIRED_EDR="{name}"\n', mode)

    def test_nothing_required(self):
        self.write(edr.LOCAL, (HERE.parents[1] / "edr.conf").read_text())
        result = edr.check()
        self.assertEqual((result.status, result.scored), ("INFO", False))
        self.write("/usr/lib/systemd/system/mdatp.service", "")
        self.active.add("mdatp.service")
        self.assertIn("Microsoft Defender for Endpoint running", edr.check().detail)

    def test_a_required_agent_must_be_installed_and_running(self):
        self.require("wazuh-agent")
        result = edr.check()
        self.assertEqual(result.status, "FAIL")
        self.assertIn("wazuh-agent.service is not installed", result.detail)
        self.write("/usr/lib/systemd/system/wazuh-agent.service", "")
        self.assertIn("is inactive", edr.check().detail)
        self.active.add("wazuh-agent.service")
        result = edr.check()
        self.assertEqual(result.status, "PASS")
        self.assertIn(f"Wazuh agent running (wazuh-agent.service; required by {edr.LOCAL})", result.detail)

    def test_any_systemd_service_and_invalid_names(self):
        self.require("acme-edr")
        self.write("/etc/systemd/system/acme-edr.service", "")
        self.active.add("acme-edr.service")
        self.assertEqual(edr.check().status, "PASS")
        self.require("acme edr; rm -rf /")
        self.assertEqual(edr.check().detail, f"invalid REQUIRED_EDR in {edr.LOCAL}")

    def test_the_signed_policy_decides_on_a_managed_device(self):
        self.require("")
        self.require("falcon-sensor", managed=True)
        result = edr.check()
        self.assertEqual(result.status, "FAIL")
        self.assertIn("CrowdStrike Falcon sensor is required (Control Plane policy)", result.detail)
        self.require("falcon-sensor", managed=True, mode=0o666)
        self.assertIn("not a root-owned file", edr.check().detail, "a writable file is not trusted")

    def test_a_missing_required_agent_makes_the_device_non_compliant(self):
        self.require("mdatp")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main.main(["--json", "security", "status"])
        doc = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(doc["compliance"]["state"], "NON_COMPLIANT")
        self.assertIn("edr", {c["id"] for c in doc["checks"]})

    def test_every_new_check_is_reported_to_the_control_plane(self):
        sys.path.insert(0, str(REPO / "packages/boswas-device-agent"))
        sys.path.insert(0, str(REPO / "packages/boswas-compat"))
        from boswas_agent.models import SECURITY_CHECK_IDS
        ids = {fn().id for fn in checks.SECURITY_CHECKS}
        self.assertEqual(ids, set(SECURITY_CHECK_IDS))


if __name__ == "__main__":
    unittest.main()
