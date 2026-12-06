"""Fuzz-style tests of the Control Plane's API and audit inputs.

Run: python3 -m unittest discover -s tests   (needs the openssl command)

Seeded random and mutated request bodies (the same on every run) go through
the real request dispatcher on the device routes (as an enrolled device:
heartbeat, reports, events, results, certificate renewal), enrollment, and
the operator routes (as an administrator). Every request must end in a
deliberate answer: 2xx or a 4xx with an error code, never an internal error
(500); the audit trail stays intact. Checkpoint files of any content are read
or refused with AuditError.
"""

import copy
import io
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cp_testlib import ADMIN, ControlPlaneCase, inventory_doc  # noqa: E402

from boswas_agent import models  # noqa: E402
from boswas_cp import audit  # noqa: E402
from boswas_cp.api import DEVICE, OPERATOR, Api, Request  # noqa: E402
from boswas_cp.auth import LocalTokenAuthenticator  # noqa: E402
from boswas_cp.pki import certificate_der  # noqa: E402

ODD = ["", " ", "\x00", "‮", "é", "x" * 3000, "../../etc", "null", "-1", "EXECUTE_SHELL_COMMAND",
       "com.example.app", "default", "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"]


def junk(rng, depth=0):
    kind = rng.randrange(8 if depth < 3 else 5)
    if kind == 0:
        return None
    if kind == 1:
        return rng.choice([True, False])
    if kind == 2:
        return rng.choice([0, 1, -1, 2 ** 31, 2 ** 64, 10 ** 30, 3600])
    if kind == 3:
        return rng.choice([0.5, 1e308, -0.0])
    if kind == 4:
        return rng.choice(ODD)
    if kind == 5:
        return [junk(rng, depth + 1) for _ in range(rng.randrange(4))]
    return {rng.choice(ODD + ["schema", "type", "status", "device_id"]): junk(rng, depth + 1)
            for _ in range(rng.randrange(4))}


def mutate(rng, doc):
    doc = copy.deepcopy(doc)
    for _ in range(rng.randrange(1, 4)):
        node, path = doc, []
        while isinstance(node, (dict, list)) and node and rng.random() < 0.7:
            key = rng.choice(list(node)) if isinstance(node, dict) else rng.randrange(len(node))
            path.append((node, key))
            node = node[key]
        if not path:
            return junk(rng)
        parent, key = path[-1]
        if isinstance(parent, dict) and rng.random() < 0.3:
            del parent[key]
        else:
            parent[key] = junk(rng)
    return doc


class ApiFuzz(ControlPlaneCase):
    def setUp(self):
        super().setUp()
        self.api = Api(self.cp, LocalTokenAuthenticator(self.store))
        self.admin_token = self.cp.add_operator("test", "admin", "admin")["token"]
        req, res = self.enroll()
        self.device_id = res["device_id"]
        self.cert = certificate_der(res["certificate_pem"])

    def call(self, method, path, body, listener, certificate=None, token=None, raw=None):
        data = raw if raw is not None else json.dumps(body).encode()
        headers = {"content-type": "application/json"}
        if token:
            headers["authorization"] = f"Bearer {token}"
        req = Request(method, path, {}, headers, "127.0.0.1", certificate, io.BytesIO(data).read, len(data), listener)
        response, _actor = self.api.dispatch(req)
        return response

    def assert_deliberate(self, response, what):
        self.assertNotEqual(response.status, 500, f"{what}: {response.body[:300]!r}")
        if response.status >= 400:
            self.assertIn("code", json.loads(response.body)["error"], what)

    def test_device_routes_answer_any_body_deliberately(self):
        D = f"/api/v1/devices/{self.device_id}"
        heartbeat = models.Heartbeat(device_id=self.device_id, agent_version="3.0", state="READY",
                                     policy_version=None, inventory_revision=1, pending_results=0,
                                     sent_at="2026-12-06T00:00:00Z").to_dict()
        bodies = [
            ("POST", f"{D}/heartbeat", heartbeat),
            ("PUT", f"{D}/inventory", inventory_doc(self.device_id)),
            ("POST", f"{D}/events", {"schema": "boswas-device-event/1", "device_id": self.device_id, "events": [
                {"type": "SECURITY_EVENT", "occurred_at": "2026-12-06T00:00:00Z", "source": "local", "detail": "x"}]}),
            ("POST", f"{D}/compliance", {"schema": "boswas-compliance-report/1", "device_id": self.device_id,
                                         "policy_version": None, "summary": {"state": "COMPLIANT", "pass": 1, "warn": 0,
                                                                             "fail": 0, "unknown": 0},
                                         "checks": [{"id": "edr", "status": "PASS", "scored": True}],
                                         "assessed_at": "2026-12-06T00:00:00Z", "basis": "x"}),
            ("POST", f"{D}/certificate", {"schema": "boswas-certificate-renewal/1", "device_id": self.device_id,
                                          "csr_pem": "-----BEGIN CERTIFICATE REQUEST-----\nAAAA\n-----END CERTIFICATE REQUEST-----\n"}),
            ("POST", f"{D}/commands/0b6f7a52-1c1e-4c71-9a9e-2d3b8f1e6a10/ack", {"status": "ACKNOWLEDGED"}),
        ]
        for seed in range(1000):
            rng = random.Random(seed)
            method, path, base = rng.choice(bodies)
            body = mutate(rng, base) if seed % 6 else junk(rng)
            response = self.call(method, path, body, DEVICE, certificate=self.cert)
            self.assert_deliberate(response, f"seed {seed} {path}")
        for seed in range(200):
            rng = random.Random(seed)
            raw = bytes(rng.randrange(256) for _ in range(rng.randrange(200)))
            self.assert_deliberate(self.call("POST", f"{D}/heartbeat", None, DEVICE, self.cert, raw=raw), f"raw {seed}")
        self.assertTrue(self.cp.verify_events()["valid"])

    def test_enrollment_and_operator_routes_answer_any_body_deliberately(self):
        policy = {"name": "fuzz", "description": "", "compat": {
            "allowed_statuses": ["approved"], "unlisted_apps": "deny", "unlisted_network": False,
            "unlisted_devices": [], "unlisted_folders": [], "require_apparmor": True, "max_installer_mb": 10,
            "blocked_applications": [], "allowed_applications": None},
            "agent": {"heartbeat_seconds": 300, "inventory_seconds": 3600, "allowed_commands": ["REFRESH_INVENTORY"]},
            "updates": {"agent_updates": "manual", "channel": "qa"}, "security": {"required_edr": "mdatp"}}
        routes = [
            ("POST", "/api/v1/enroll", {"schema": "boswas-enrollment-request/1", "device_id": self.device_id,
                                        "enrollment_token": "bet_x_y", "csr_pem": "x"}, DEVICE, None),
            ("POST", "/api/v1/policies", policy, OPERATOR, self.admin_token),
            ("POST", f"/api/v1/devices/{self.device_id}/commands", {"type": "REFRESH_INVENTORY"}, OPERATOR, self.admin_token),
            ("PATCH", f"/api/v1/devices/{self.device_id}", {"name": "Laptop", "profile": "eng"}, OPERATOR, self.admin_token),
            ("POST", "/api/v1/enrollment-tokens", {"ttl_hours": 1, "max_uses": 1}, OPERATOR, self.admin_token),
        ]
        for seed in range(800):
            rng = random.Random(seed)
            method, path, base, listener, token = rng.choice(routes)
            body = mutate(rng, base) if seed % 6 else junk(rng)
            self.assert_deliberate(self.call(method, path, body, listener, token=token), f"seed {seed} {path}")
        self.assertTrue(self.cp.verify_events()["valid"])


class CheckpointFileFuzz(unittest.TestCase):
    def test_checkpoint_files_are_read_or_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            pub_key = Path(tmp) / "k"
            from boswas_agent import policydoc
            pub = policydoc.generate_signing_key(pub_key)
            path = Path(tmp) / "checkpoints.jsonl"
            for seed in range(1500):
                rng = random.Random(seed)
                lines = []
                for _ in range(rng.randrange(6)):
                    choice = rng.randrange(4)
                    if choice == 0:
                        lines.append("AUDIT_CHECKPOINT " + json.dumps(junk(rng)))
                    elif choice == 1:
                        lines.append(json.dumps({"schema": audit.ENVELOPE_SCHEMA, "algorithm": "ed25519",
                                                 "key_id": junk(rng), "document": junk(rng), "signature": junk(rng)}))
                    elif choice == 2:
                        lines.append(rng.choice(ODD))
                    else:
                        lines.append("{" + rng.choice(ODD))
                path.write_text("\n".join(lines))
                try:
                    envelopes = audit.read_checkpoint_file(path)
                except audit.AuditError:
                    continue
                for envelope in envelopes:
                    with self.assertRaises(audit.AuditError, msg=f"seed {seed}"):
                        audit.open_checkpoint(envelope, pub)


if __name__ == "__main__":
    unittest.main()
