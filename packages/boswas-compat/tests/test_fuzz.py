"""Fuzz-style tests of WinCompat's parsers of untrusted input: policy files
and compatibility manifests (catalogs and the Control Plane's managed layer).

Run: python3 -B -m unittest discover -s tests

Seeded random and mutated input (the same on every run). A policy file of
any content yields a policy that is never more permissive than its valid
values say (an invalid value falls back to the restrictive one); a manifest
is accepted or refused with ManifestError, nothing else.
"""

from __future__ import annotations

import copy
import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
REPO = HERE.parents[3]

from boswas_compat import envfile, manifest, paths  # noqa: E402
from boswas_compat.errors import ManifestError  # noqa: E402
from boswas_compat.policy import Policy  # noqa: E402

ODD = ["", " ", "\"", "'", "\\", "#", "=", "$(id)", "`id`", "\x00", "‮", "é", "yes", "no", "allow", "deny",
       "approved", "blocked", "x" * 3000, "com.example.app", "../../etc/passwd", "-1", "99999999999999999999"]
KEYS = ["ALLOWED_STATUSES", "UNLISTED_APPS", "UNLISTED_NETWORK", "UNLISTED_DEVICES", "UNLISTED_FOLDERS",
        "REQUIRE_APPARMOR", "MAX_INSTALLER_MB", "WINETRICKS_ALLOWED", "BLOCKED_APPLICATIONS", "ALLOWED_APPLICATIONS",
        "DIRECT_WINE", "export", "1KEY", ""]


def junk(rng: random.Random, depth: int = 0):
    kind = rng.randrange(7 if depth < 3 else 4)
    if kind == 0:
        return None
    if kind == 1:
        return rng.choice([True, False, 0, -1, 2 ** 64, 0.5])
    if kind == 2:
        return rng.choice(ODD)
    if kind == 3:
        return rng.randrange(-5, 5)
    if kind == 4:
        return [junk(rng, depth + 1) for _ in range(rng.randrange(4))]
    return {rng.choice(ODD + ["id", "sandbox", "installer"]): junk(rng, depth + 1) for _ in range(rng.randrange(4))}


class PolicyFileFuzz(unittest.TestCase):
    def test_any_policy_file_gives_a_policy_that_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.conf"
            for seed in range(3000):
                rng = random.Random(seed)
                lines = []
                for _ in range(rng.randrange(10)):
                    if rng.random() < 0.8:
                        value = " ".join(rng.choice(ODD) for _ in range(rng.randrange(3)))
                        quote = rng.choice(['"', "'", ""])
                        lines.append(f"{rng.choice(KEYS)}={quote}{value}{quote}")
                    else:
                        lines.append(rng.choice(ODD))
                data = "\n".join(lines).encode("utf-8", errors="replace")
                if rng.random() < 0.2:
                    data += bytes(rng.randrange(256) for _ in range(rng.randrange(64)))
                path.write_bytes(data)
                values = envfile.parse(data.decode("utf-8", errors="replace"))
                policy = Policy.load(path)
                self.assertTrue(policy.require_apparmor or values.get("REQUIRE_APPARMOR", "").strip().lower() == "no",
                                f"seed {seed}: AppArmor is required unless the file says exactly no")
                self.assertTrue(not policy.direct_wine or values.get("DIRECT_WINE", "").strip().lower() == "allow",
                                f"seed {seed}: direct Wine only with DIRECT_WINE=allow")
                self.assertTrue(not policy.unlisted_apps or values.get("UNLISTED_APPS", "").strip().lower() == "allow")
                self.assertNotIn("blocked", policy.allowed_statuses)
                self.assertGreaterEqual(policy.max_installer_bytes, 0)
                json.dumps(policy.to_dict())

    def test_a_managed_file_with_any_content_is_used_or_refused(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"BOSWAS_SYSROOT": tmp}):
            managed = paths.system_path(paths.MANAGED_POLICY_FILE)
            managed.parent.mkdir(parents=True)
            for seed in range(300):
                rng = random.Random(seed)
                managed.write_text("\n".join(f"{rng.choice(KEYS)}={rng.choice(ODD)}" for _ in range(5)))
                os.chmod(managed, rng.choice([0o644, 0o666, 0o600, 0o620]))
                policy = Policy.load()
                self.assertTrue(policy.managed)
                if os.stat(managed).st_mode & 0o022:
                    self.assertTrue(policy.problems, "a writable managed file is not trusted")
                    self.assertFalse(policy.direct_wine or policy.unlisted_apps)


class ManifestFuzz(unittest.TestCase):
    def test_manifests_are_accepted_or_refused_with_a_manifest_error(self):
        base = json.loads((REPO / "compatibility/manifests/examples/example.application.json").read_text())
        manifest.from_document(base)
        accepted = 0
        for seed in range(3000):
            rng = random.Random(seed)
            doc = copy.deepcopy(base)
            for _ in range(rng.randrange(1, 4)):
                if isinstance(doc, dict) and doc and rng.random() < 0.8:
                    key = rng.choice(list(doc))
                    if isinstance(doc[key], dict) and doc[key] and rng.random() < 0.5:
                        sub = rng.choice(list(doc[key]))
                        doc[key][sub] = junk(rng)
                    elif rng.random() < 0.3:
                        del doc[key]
                    else:
                        doc[key] = junk(rng)
                else:
                    doc = junk(rng)
            try:
                parsed = manifest.from_document(doc)
            except ManifestError:
                continue
            accepted += 1
            self.assertTrue(manifest.valid_id(parsed.id))
        self.assertGreater(accepted, 0)


if __name__ == "__main__":
    unittest.main()
