"""Fuzz-style tests of the agent's parsers of untrusted input.

Run: python3 -B -m unittest discover -s tests

Seeded random and mutated input (the same on every run) for what reaches a
device from outside: signed policy documents and their envelopes, command
documents from the Control Plane, the privacy allowlists that check every
outgoing message, device.conf. A parser may only accept or refuse with its
documented error; anything else (a crash, another exception) fails.
"""

from __future__ import annotations

import base64
import copy
import json
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agent_testlib  # noqa: E402,F401  (import paths)

from boswas_agent import commands, config, models, policydoc, privacy  # noqa: E402
from boswas_agent.errors import CommandExpired, PolicyVerificationError, PrivacyViolation, UnsupportedCommand  # noqa: E402

DEVICE = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
ODD = ["", " ", "\x00", "‮", "é", "😀", "x" * 5000, "../../etc", "%s", "{}", "[]", "null", "-1"]


def junk(rng: random.Random, depth: int = 0):
    """A random JSON-like value."""
    kind = rng.randrange(8 if depth < 3 else 5)
    if kind == 0:
        return None
    if kind == 1:
        return rng.choice([True, False])
    if kind == 2:
        return rng.choice([0, 1, -1, 2 ** 31, 2 ** 63, -(2 ** 63), 10 ** 30, rng.randrange(-10 ** 6, 10 ** 6)])
    if kind == 3:
        return rng.choice([0.5, -1e308, float("inf"), float("nan")])
    if kind == 4:
        return rng.choice(ODD)
    if kind == 5:
        return [junk(rng, depth + 1) for _ in range(rng.randrange(4))]
    return {rng.choice(ODD + ["schema", "type", "id"]): junk(rng, depth + 1) for _ in range(rng.randrange(4))}


def mutate(rng: random.Random, doc):
    """The document with one to three changes somewhere in its tree."""
    doc = copy.deepcopy(doc)
    for _ in range(rng.randrange(1, 4)):
        node = doc
        path = []
        while isinstance(node, (dict, list)) and node and rng.random() < 0.7:
            key = rng.choice(list(node)) if isinstance(node, dict) else rng.randrange(len(node))
            path.append((node, key))
            node = node[key]
        if not path:
            return junk(rng)
        parent, key = path[-1]
        action = rng.randrange(4)
        if action == 0 and isinstance(parent, dict):
            del parent[key]
        elif action == 1 and isinstance(parent, dict):
            parent[rng.choice(ODD)] = junk(rng)
        else:
            parent[key] = junk(rng)
    return doc


class PolicyFuzz(unittest.TestCase):
    def test_validation_never_crashes_and_mutations_are_mostly_refused(self):
        base = policydoc.default_policy()
        base["security"] = {"required_edr": "wazuh-agent"}
        base["updates"]["channel"] = "qa"
        self.assertEqual(policydoc.validate_policy(base), [])
        refused = 0
        for seed in range(3000):
            rng = random.Random(seed)
            doc = mutate(rng, base) if seed % 4 else junk(rng)
            problems = policydoc.validate_policy(doc)
            self.assertIsInstance(problems, list)
            self.assertTrue(all(isinstance(p, str) for p in problems))
            refused += bool(problems)
            if not problems:
                # Whatever is accepted renders to files that parse back as intended.
                policydoc.render_compat_policy(doc)
                policydoc.render_update_conf(doc)
                policydoc.render_security_conf(doc)
                self.assertTrue(doc["compat"]["require_apparmor"])
        self.assertGreater(refused, 2000)

    def test_envelopes_are_verified_or_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / "key"
            pub = policydoc.generate_signing_key(key)
            envelope = policydoc.make_envelope(policydoc.default_policy(), key, pub)
            self.assertEqual(policydoc.open_envelope(envelope, pub)["name"], "default")
            for seed in range(120):
                rng = random.Random(seed)
                bad = copy.deepcopy(envelope)
                field = rng.choice(["document", "signature", "key_id", "schema", "algorithm", None])
                if field is None:
                    bad = mutate(rng, bad)
                elif field in ("document", "signature"):
                    raw = bytearray(base64.b64decode(bad[field]))
                    raw[rng.randrange(len(raw))] ^= 1 << rng.randrange(8)
                    bad[field] = base64.b64encode(bytes(raw)).decode()
                else:
                    bad[field] = junk(rng)
                with self.assertRaises(PolicyVerificationError, msg=f"seed {seed}"):
                    policydoc.open_envelope(bad, pub)


class CommandFuzz(unittest.TestCase):
    def test_commands_are_parsed_or_refused(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        base = {"schema": commands.COMMAND_SCHEMA, "command_id": "0b6f7a52-1c1e-4c71-9a9e-2d3b8f1e6a10",
                "device_id": DEVICE, "type": "INSTALL_APPLICATION",
                "payload": {"application_id": "com.example.app", "manifest": {"id": "com.example.app"},
                            "installer": {"sha256": "a" * 64, "size": 10, "file_name": "setup.exe"}},
                "created_at": commands.format_time(now - timedelta(minutes=5)),
                "expires_at": commands.format_time(now + timedelta(hours=1)), "created_by": "operator:admin"}
        for seed in range(3000):
            rng = random.Random(seed)
            doc = mutate(rng, base) if seed % 5 else junk(rng)
            if isinstance(doc, dict) and rng.random() < 0.3:
                doc["type"] = rng.choice([t.value for t in commands.CommandType] + ["EXECUTE_SHELL_COMMAND", "RUN"])
            try:
                command = commands.parse_command(doc, device_id=DEVICE, now=now)
            except (UnsupportedCommand, CommandExpired):
                continue
            # Accepted: a known type for this device, never a command line.
            self.assertIn(command.type, list(commands.CommandType))
            self.assertNotIn("shell", json.dumps(command.to_dict()).lower().replace("boswas-shell", ""))


class PrivacyFuzz(unittest.TestCase):
    def test_outgoing_messages_are_checked_without_crashing(self):
        hb = models.Heartbeat(device_id=DEVICE, agent_version="3.0", state="READY", policy_version=None,
                              inventory_revision=1, pending_results=0, sent_at="2026-12-06T00:00:00Z").to_dict()
        renewal = {"schema": "boswas-certificate-renewal/1", "device_id": DEVICE,
                   "csr_pem": "-----BEGIN CERTIFICATE REQUEST-----\nx\n-----END CERTIFICATE REQUEST-----\n"}
        compliance = {"schema": "boswas-compliance-report/1", "device_id": DEVICE, "policy_version": None,
                      "summary": {"state": "COMPLIANT", "pass": 1, "warn": 0, "fail": 0, "unknown": 0},
                      "checks": [{"id": "edr", "status": "PASS", "scored": True}], "assessed_at": "x", "basis": "x"}
        for base in (hb, renewal, compliance):
            privacy.check(base)
        refused = 0
        for seed in range(3000):
            rng = random.Random(seed)
            doc = mutate(rng, rng.choice([hb, renewal, compliance]))
            try:
                privacy.check(doc)
            except PrivacyViolation:
                refused += 1
        self.assertGreater(refused, 1500)


class DeviceConfFuzz(unittest.TestCase):
    def test_device_conf_text_never_crashes(self):
        keys = ["CONTROL_PLANE_URL", "CONTROL_PLANE_CA", "TELEMETRY_POLICY", "INVENTORY_POLICY", "HEARTBEAT_INTERVAL",
                "AGENT_ENABLED", "LOG_LEVEL", "UPDATE_POLICY", "export X", "1BAD", ""]
        for seed in range(2000):
            rng = random.Random(seed)
            lines = []
            for _ in range(rng.randrange(8)):
                value = rng.choice(ODD + ["\"unterminated", "'q'", "$(id)", "`id`", "https://cp:8443", "yes", "300"])
                lines.append(f"{rng.choice(keys)}={value}" if rng.random() < 0.8 else rng.choice(ODD))
            values = config.parse("\n".join(lines))
            self.assertTrue(all(isinstance(k, str) and isinstance(v, str) for k, v in values.items()))
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "device.conf"
                path.write_text("\n".join(lines))
                conf = config.AgentConfig.load(path)
                self.assertIsInstance(conf.valid, bool)


if __name__ == "__main__":
    unittest.main()
