"""Escrowed disk recovery keys: upload, listing, audited admin-only retrieval, rotation, roles, migration.

Run: python3 -B -m unittest discover -s tests

The device side is the real agent code (boswas_agent.escrow builds the documents with openssl); the
round trip over mutual TLS with the real agent is in test_cp_integration.
"""

from __future__ import annotations

import io
import json
import sqlite3
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cp_testlib import ADMIN, OPERATOR, ControlPlaneCase  # noqa: E402

from boswas_agent import escrow as fmt  # noqa: E402
from boswas_cp import store as store_module  # noqa: E402
from boswas_cp.api import OPERATOR as OPERATOR_PORT, DEVICE as DEVICE_PORT, Api, Request  # noqa: E402
from boswas_cp.auth import CompositeAuthenticator, LocalTokenAuthenticator, Principal  # noqa: E402
from boswas_cp.oidc import Sessions  # noqa: E402
from boswas_cp.pki import certificate_der  # noqa: E402
from boswas_cp.service import ControlPlane, ServiceError  # noqa: E402
from boswas_cp.store import Store  # noqa: E402

KEY_1 = "123456-234567-345678-456789-567890-678901-789012-890123"
KEY_2 = "999999-888888-777777-666666-555555-444444-333333-222222"
ID_1 = "8a947c795012831ba81fd50a4ca82d66"
ID_2 = "4d52acf3d00d1e5ab2c3d4e5f6a7b8c9"
VOLUME = "7fb393ae-a5f2-4477-ae6e-51cfc5940bd2"
REASON = "Ticket 4711: the TPM refused after a firmware update; user called the helpdesk"


class RecoveryKeyCase(ControlPlaneCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.keydir = tempfile.TemporaryDirectory()
        cls.private = Path(cls.keydir.name) / "credstore" / "boswas-cp.recovery-escrow-key"
        cls.private.parent.mkdir(mode=0o700)
        cls.public = fmt.generate_key(cls.private)

    @classmethod
    def tearDownClass(cls):
        cls.keydir.cleanup()

    def setUp(self):
        super().setUp()
        self.pki.escrow_pub.write_text(self.public)
        self.cp.recovery.private_path = self.private
        _req, res = self.enroll()
        self.device_id = res["device_id"]
        self.cert = certificate_der(res["certificate_pem"])

    def doc(self, key=KEY_1, key_id=ID_1, device_id=None, public=None):
        return fmt.document(device_id or self.device_id, VOLUME, key_id, "2026-12-06T15:10:34Z", key,
                            public or self.public)

    def row(self):
        return self.cp.get_device_row(self.device_id)

    def all_event_text(self) -> str:
        return json.dumps(self.cp.events(limit=1000))


class EscrowTests(RecoveryKeyCase):
    def test_a_device_escrows_only_ciphertext(self):
        info = self.cp.recovery.escrow_key_for_device(self.row())
        self.assertEqual((info["algorithm"], info["key_id"]), (fmt.ALGORITHM, fmt.key_id(self.public)))
        doc = self.doc()
        result = self.cp.recovery.escrow(self.row(), doc)
        self.assertEqual(result["key_id"], ID_1)
        stored = self.store.one("SELECT * FROM recovery_keys")
        self.assertEqual(stored["ciphertext"], doc["ciphertext"])
        dump = "\n".join(Store(self.tmp / "data/control-plane.db").connection().iterdump())
        self.assertNotIn(KEY_1, dump, "the database never holds the key itself")
        events = self.events("RECOVERY_KEY_ESCROWED")
        self.assertEqual(events[0]["detail"]["key_id"], ID_1[:8].upper())
        self.assertNotIn(doc["ciphertext"][:40], self.all_event_text())
        listed = self.cp.recovery.list(device_id=self.device_id)
        self.assertEqual([(k["short_id"], k["state"]) for k in listed], [(ID_1[:8].upper(), "active")])
        self.assertNotIn("ciphertext", listed[0])
        self.assertEqual(len(self.cp.recovery.list(key_id=ID_1[:8].upper())), 1, "found by the ID shown at boot")
        self.assertEqual(self.cp.recovery.list(key_id="deadbeef"), [])
        # Sending the same key again (agent state lost) replaces the ciphertext; no second row.
        self.cp.recovery.escrow(self.row(), self.doc())
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM recovery_keys")["n"], 1)

    def test_bad_documents_are_refused(self):
        other_tmp = self.tmp / "other.key"
        other_public = fmt.generate_key(other_tmp)
        cases = [
            (self.doc(device_id=str(uuid.uuid4())), "DEVICE_MISMATCH"),
            ({**self.doc(), "recovery_key": KEY_1}, "PRIVACY_VIOLATION"),
            ({**self.doc(), "algorithm": "RSA1_5"}, "PRIVACY_VIOLATION"),
            ({**self.doc(), "ciphertext": "AAAA"}, "INVALID_DOCUMENT"),
            (self.doc(public=other_public), "ESCROW_KEY_CHANGED"),
            ({**self.doc(), "escrow_key_id": fmt.key_id(self.public),
              "ciphertext": self.doc(public=other_public)["ciphertext"]}, "INVALID_CIPHERTEXT"),
            ({**self.doc(), "key_id": ID_2}, "INVALID_CIPHERTEXT"),           # the label binds the key ID
        ]
        for doc, code in cases:
            with self.assertRaises(ServiceError) as raised:
                self.cp.recovery.escrow(self.row(), doc)
            self.assertEqual(raised.exception.code, code)
        self.assertEqual(self.cp.recovery.list(), [])

    def test_without_an_escrow_key(self):
        self.pki.escrow_pub.unlink()
        with self.assertRaises(ServiceError) as raised:
            self.cp.recovery.escrow_key_for_device(self.row())
        self.assertEqual((raised.exception.status, raised.exception.code), (404, "ESCROW_NOT_CONFIGURED"))


class RetrievalTests(RecoveryKeyCase):
    def setUp(self):
        super().setUp()
        self.cp.recovery.escrow(self.row(), self.doc())

    def test_admin_retrieval_is_audited_then_the_device_rotates(self):
        with self.assertRaises(ServiceError) as raised:
            self.cp.recovery.reveal(OPERATOR, self.device_id, ID_1, {"reason": REASON})
        self.assertEqual(raised.exception.code, "FORBIDDEN")
        for body in ({}, {"reason": "short"}, {"reason": 5}, {"reason": REASON, "x": 1}, {"reason": "x" * 501}):
            with self.assertRaises(ServiceError) as raised:
                self.cp.recovery.reveal(ADMIN, self.device_id, ID_1, body)
            self.assertIn(raised.exception.code, ("INVALID_REQUEST", "REASON_REQUIRED"))
        self.assertEqual(self.events("RECOVERY_KEY_RETRIEVED"), [])
        result = self.cp.recovery.reveal(ADMIN, self.device_id, ID_1, {"reason": REASON})
        self.assertEqual((result["recovery_key"], result["rotation"]), (KEY_1, "requested"))
        event = self.events("RECOVERY_KEY_RETRIEVED")[0]
        self.assertEqual(event["actor"], "operator:admin")
        self.assertEqual(event["detail"]["why"], REASON)
        self.assertEqual(event["detail"]["key_id"], ID_1[:8].upper())
        self.assertNotIn(KEY_1, self.all_event_text())
        # The next heartbeat answer names the key; the device rotates it and escrows the new one.
        answer = self.cp.heartbeat(self.row(), self.heartbeat(self.device_id))
        self.assertEqual(answer["recovery_key_rotation"]["key_id"], ID_1)
        self.cp.recovery.escrow(self.row(), self.doc(KEY_2, ID_2))
        self.assertNotIn("recovery_key_rotation", self.cp.heartbeat(self.row(), self.heartbeat(self.device_id)))
        states = {k["key_id"]: k["state"] for k in self.cp.recovery.list(device_id=self.device_id)}
        self.assertEqual(states, {ID_1: "superseded", ID_2: "active"})
        rotated = self.events("RECOVERY_KEY_ROTATED")[0]["detail"]
        self.assertEqual((rotated["previous"], rotated["after_retrieval"]), (ID_1[:8].upper(), True))
        # The old key cannot come back, and it can still be read (for a disk restored from a backup).
        with self.assertRaises(ServiceError) as raised:
            self.cp.recovery.escrow(self.row(), self.doc())
        self.assertEqual(raised.exception.code, "KEY_SUPERSEDED")
        again = self.cp.recovery.reveal(ADMIN, self.device_id, ID_1, {"reason": REASON})
        self.assertEqual(again["rotation"], "already replaced")
        self.assertTrue(self.cp.verify_events()["valid"], "every step is in the hash chain")

    def test_without_the_private_key_nothing_is_released(self):
        self.cp.recovery.private_path = self.tmp / "missing"
        with self.assertRaises(ServiceError) as raised:
            self.cp.recovery.reveal(ADMIN, self.device_id, ID_1, {"reason": REASON})
        self.assertEqual((raised.exception.status, raised.exception.code), (503, "ESCROW_KEY_UNAVAILABLE"))
        self.assertEqual(self.events("RECOVERY_KEY_RETRIEVED"), [])
        self.assertIn("retrieval failed", json.dumps(self.events("SECURITY_EVENT")))
        self.assertEqual(self.cp.recovery.list()[0]["retrieved_count"], 0)

    def test_unknown_key(self):
        with self.assertRaises(ServiceError) as raised:
            self.cp.recovery.reveal(ADMIN, self.device_id, ID_2, {"reason": REASON})
        self.assertEqual(raised.exception.status, 404)


class ApiTests(RecoveryKeyCase):
    def setUp(self):
        super().setUp()
        self.sessions = Sessions()
        self.api = Api(self.cp, CompositeAuthenticator(LocalTokenAuthenticator(self.store), self.sessions))
        self.tokens = {role: self.cp.add_operator("test", f"{role}1", role)["token"]
                       for role in ("viewer", "operator", "admin")}

    def call(self, method, path, body=None, *, token=None, listener=OPERATOR_PORT, certificate=None):
        data = json.dumps(body).encode() if body is not None else b""
        headers = {"content-type": "application/json"}
        if token:
            headers["authorization"] = f"Bearer {token}"
        req = Request(method, path, {}, headers, "127.0.0.1", certificate, io.BytesIO(data).read,
                      len(data) if body is not None else None, listener)
        response, actor = self.api.dispatch(req)
        return response.status, (json.loads(response.body) if response.body else None), response.headers, actor

    def test_routes_and_roles(self):
        D = f"/api/v1/devices/{self.device_id}"
        status, doc, *_ = self.call("GET", f"{D}/recovery-key-escrow", listener=DEVICE_PORT, certificate=self.cert)
        self.assertEqual((status, doc["key_id"]), (200, fmt.key_id(self.public)))
        status, doc, *_ = self.call("POST", f"{D}/recovery-keys", self.doc(), listener=DEVICE_PORT,
                                    certificate=self.cert)
        self.assertEqual((status, doc["key_id"]), (201, ID_1))
        self.assertEqual(self.call("GET", f"{D}/recovery-keys", token=self.tokens["viewer"])[0], 200)
        status, doc, *_ = self.call("GET", "/api/v1/recovery-keys", token=self.tokens["viewer"])
        self.assertEqual((status, doc["retrieval"], len(doc["recovery_keys"])), (200, True, 1))
        retrieve = f"{D}/recovery-keys/{ID_1}/retrieve"
        for role in ("viewer", "operator"):
            self.assertEqual(self.call("POST", retrieve, {"reason": REASON}, token=self.tokens[role])[0], 403)
        self.assertEqual(self.call("POST", retrieve, {"reason": REASON})[0], 401)
        self.assertEqual(self.call("POST", retrieve, {"reason": REASON}, token=self.tokens["admin"],
                                   listener=DEVICE_PORT)[0], 404, "never on the device port")
        status, doc, headers, actor = self.call("POST", retrieve, {"reason": REASON}, token=self.tokens["admin"])
        self.assertEqual((status, doc["recovery_key"], headers.get("Cache-Control")), (200, KEY_1, "no-store"))
        self.assertEqual(actor, "operator:admin1")
        # A single sign-on administrator works the same way, with the session's name in the audit trail.
        token, _session = self.sessions.issue("oidc:alice@corp.example", "admin", "sub-alice", 8)
        status, doc, *_ = self.call("POST", retrieve, {"reason": REASON}, token=token)
        self.assertEqual(status, 200)
        actors = [e["actor"] for e in self.events("RECOVERY_KEY_RETRIEVED")]
        self.assertEqual(actors, ["oidc:alice@corp.example", "operator:admin1"])
        sso_viewer, _ = self.sessions.issue("oidc:bob@corp.example", "operator", "sub-bob", 8)
        self.assertEqual(self.call("POST", retrieve, {"reason": REASON}, token=sso_viewer)[0], 403)
        # Another device's certificate cannot read the escrow key path of this one.
        _req, other = self.enroll()
        other_cert = certificate_der(other["certificate_pem"])
        self.assertEqual(self.call("POST", f"{D}/recovery-keys", self.doc(), listener=DEVICE_PORT,
                                   certificate=other_cert)[0], 403)


class MigrationTests(ControlPlaneCase):
    def test_schema_2_databases_get_the_recovery_keys_table(self):
        path = self.tmp / "old.db"
        conn = sqlite3.connect(path)
        conn.executescript(store_module.MIGRATIONS[1] + store_module.MIGRATIONS[2] + "PRAGMA user_version = 2;")
        conn.execute("INSERT INTO devices (device_id, policy_name, status, certificate_fingerprint, enrolled_at, "
                     "updated_at) VALUES ('6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b', 'default', 'active', 'ab', 'x', 'x')")
        conn.commit()
        conn.close()
        store = Store(path)
        self.addCleanup(store.close)
        self.assertEqual(store.one("PRAGMA user_version")["user_version"], 3)
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM devices")["n"], 1)
        self.assertEqual(store.query("SELECT * FROM recovery_keys"), [])
        cp = ControlPlane(store, self.pki, public_url="https://127.0.0.1:8443", artifacts_dir=self.tmp / "a")
        self.assertEqual(cp.recovery.list(), [])
        self.assertIsNone(cp.recovery.rotation_request("6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"))
        with self.assertRaises(sqlite3.IntegrityError):
            store.execute("INSERT INTO recovery_keys (device_id, key_id, volume_uuid, escrow_key_id, algorithm, "
                          "ciphertext, escrowed_at, state) VALUES ('6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b', 'x', 'v', "
                          "'e', 'a', 'c', 't', 'active')")


if __name__ == "__main__":
    unittest.main()
