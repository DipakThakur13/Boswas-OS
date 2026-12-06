"""Fuzz-style tests of the configuration parsers behind `boswas status`.

Run: python3 -B -m unittest discover -s tests

Seeded random file contents (the same on every run) for the files the
checks read: KEY="value" files (release, update, EDR and policy files),
sshd configuration with includes, pwquality, sysctl. Every check must
return a result, never raise, whatever the files hold.
"""

import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))

from boswas_cli import checks, edr, hardening, system  # noqa: E402

ODD = ["", " ", "\"", "'", "\\", "#", "=", "$(id)", "\x00", "‮", "é", "yes", "no", "0", "-1", "12", "x" * 2000,
       "mdatp", "wazuh-agent", "a b", "../x", "*", "Match", "Include", "\t"]


class FuzzCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        env = mock.patch.dict(os.environ, {"BOSWAS_SYSROOT": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        patcher = mock.patch.object(system, "run", side_effect=lambda cmd, timeout=10.0: (3, "inactive"))
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.root / "run/systemd/system").mkdir(parents=True)

    def write(self, rel, data):
        p = self.root / rel.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8", errors="replace"))
        return p

    def text(self, rng, keys):
        lines = []
        for _ in range(rng.randrange(8)):
            if rng.random() < 0.7:
                sep = rng.choice(["=", " = ", " ", "\t", "=\""])
                lines.append(f"{rng.choice(keys)}{sep}{' '.join(rng.choice(ODD) for _ in range(rng.randrange(3)))}")
            else:
                lines.append(rng.choice(ODD))
        data = "\n".join(lines).encode("utf-8", errors="replace")
        if rng.random() < 0.15:
            data += bytes(rng.randrange(256) for _ in range(rng.randrange(40)))
        return data

    def test_every_check_survives_any_file(self):
        files = {
            "/etc/boswas/edr.conf": ["REQUIRED_EDR"],
            "/var/lib/boswas/agent/managed-security.conf": ["REQUIRED_EDR"],
            "/etc/security/pwquality.conf": ["minlen", "minclass", "enforce_for_root", "dictcheck"],
            "/etc/security/pwquality.conf.d/50-x.conf": ["minlen", "minclass", "enforce_for_root"],
            "/etc/pam.d/common-password": ["password", "auth"],
            "/etc/ssh/sshd_config": ["Include", "PermitRootLogin", "PasswordAuthentication", "MaxAuthTries",
                                     "Match", "X11Forwarding", "KbdInteractiveAuthentication"],
            "/etc/ssh/sshd_config.d/10-x.conf": ["Include", "PermitRootLogin", "MaxAuthTries", "PermitEmptyPasswords"],
            "/usr/lib/sysctl.d/60-boswas-hardening.conf": ["kernel.kptr_restrict", "fs.suid_dumpable", "-x.y", "a..b"],
            "/etc/boswas/compat/policy.conf": ["DIRECT_WINE", "REQUIRE_APPARMOR"],
            "/sys/kernel/security/apparmor/profiles": ["boswas-wine-direct", "boswas-winapp"],
            "/proc/sys/fs/suid_dumpable": [""],
            "/proc/sys/kernel/kptr_restrict": [""],
            "/usr/lib/boswas/release": ["BOSWAS_VERSION", "BOSWAS_CHANNEL"],
        }
        self.write("/usr/sbin/sshd", "")
        self.write("/usr/lib/wine/wine64", "")
        for seed in range(400):
            rng = random.Random(seed)
            for path, keys in files.items():
                if rng.random() < 0.8:
                    self.write(path, self.text(rng, keys))
                else:
                    (self.root / path.lstrip("/")).unlink(missing_ok=True)
            if rng.random() < 0.3:                       # an include that points at itself
                self.write("/etc/ssh/sshd_config.d/20-loop.conf", "Include /etc/ssh/sshd_config.d/*.conf\n")
            with mock.patch.object(system, "is_root", return_value=rng.random() < 0.5):
                for fn in checks.SECURITY_CHECKS:
                    result = fn()
                    self.assertIn(result.status, ("PASS", "WARN", "FAIL", "INFO", "UNKNOWN"), f"seed {seed} {fn}")
                    self.assertIsInstance(result.detail, str)
            name, _source = edr.required()
            self.assertTrue(name is None or isinstance(name, str))
            self.assertTrue(set(hardening.sshd_settings()) == set(hardening.SSHD_DEFAULTS))

    def test_parse_env_never_evaluates_or_crashes(self):
        for seed in range(2000):
            rng = random.Random(seed)
            values = system.parse_env(self.text(rng, ["KEY", "A_B", "1X", "export K", ""]).decode("utf-8", "replace"))
            for key, value in values.items():
                self.assertRegex(key, r"^[A-Za-z_][A-Za-z0-9_]*$")
                self.assertIsInstance(value, str)


if __name__ == "__main__":
    unittest.main()
