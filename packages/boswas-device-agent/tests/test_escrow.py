"""Disk recovery key escrow on the device: the cryptography, the document, the files and the sync step.

Run: python3 -B -m unittest discover -s tests

The cryptography runs the real openssl. The end-to-end round trip (real agent and Control Plane over
mutual TLS, retrieval and rotation) is in the Control Plane's integration test.
"""

from __future__ import annotations

import base64
import json
import os
import stat
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agent_testlib  # noqa: E402,F401  (sets up the import paths)

from boswas_agent import escrow, policydoc, privacy  # noqa: E402
from boswas_agent.diskescrow import RecoveryKeyEscrow  # noqa: E402
from boswas_agent.errors import ControlPlaneRejected, PrivacyViolation  # noqa: E402
from boswas_agent.paths import AgentPaths  # noqa: E402

KEY = "123456-234567-345678-456789-567890-678901-789012-890123"
KEY_ID = "8a947c795012831ba81fd50a4ca82d66"
VOLUME = "7fb393ae-a5f2-4477-ae6e-51cfc5940bd2"
DEVICE = str(uuid.uuid4())


class CryptoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.private = Path(cls.tmp.name) / "escrow.key"
        cls.public = escrow.generate_key(cls.private)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_key_file_is_private_and_rsa_3072(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.private).st_mode), 0o600)
        self.assertEqual(escrow.check_public_key(self.public), self.public)
        self.assertRegex(escrow.key_id(self.public), r"^[0-9a-f]{32}$")

    def test_round_trip_is_bound_to_device_volume_and_key(self):
        context = escrow.label(DEVICE, VOLUME, KEY_ID)
        ciphertext = escrow.encrypt(KEY.encode(), self.public, context)
        self.assertEqual(len(ciphertext), escrow.CIPHERTEXT_BYTES)
        self.assertNotIn(KEY.encode(), ciphertext)
        self.assertEqual(escrow.decrypt(ciphertext, self.private, context), KEY.encode())
        self.assertNotEqual(escrow.encrypt(KEY.encode(), self.public, context), ciphertext, "randomised padding")
        for other in (escrow.label(str(uuid.uuid4()), VOLUME, KEY_ID), escrow.label(DEVICE, VOLUME, "0" * 32),
                      escrow.label(DEVICE, "00000000-0000-4000-8000-000000000000", KEY_ID)):
            with self.assertRaises(escrow.EscrowError):
                escrow.decrypt(ciphertext, self.private, other)
        tampered = bytes([ciphertext[0] ^ 1]) + ciphertext[1:]
        with self.assertRaises(escrow.EscrowError):
            escrow.decrypt(tampered, self.private, context)

    def test_other_keys_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            ec = Path(tmp) / "ec.key"
            agent_testlib.openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out",
                                  str(ec))
            ec_pub = agent_testlib.openssl("pkey", "-in", str(ec), "-pubout").decode()
            small = Path(tmp) / "small.key"
            agent_testlib.openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out",
                                  str(small))
            small_pub = agent_testlib.openssl("pkey", "-in", str(small), "-pubout").decode()
        for bad in (ec_pub, small_pub, "not a key", None, "-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----"):
            with self.assertRaises(escrow.EscrowError):
                escrow.check_public_key(bad)

    def test_document(self):
        doc = escrow.document(DEVICE, VOLUME, KEY_ID, "2026-12-06T15:10:34Z", KEY, self.public)
        self.assertEqual(escrow.validate_document(doc), [])
        self.assertEqual(privacy.check(doc), doc)
        self.assertNotIn(KEY, json.dumps(doc))
        self.assertEqual(doc["escrow_key_id"], escrow.key_id(self.public))
        plain = escrow.decrypt(escrow.ciphertext_of(doc), self.private, escrow.label(DEVICE, VOLUME, KEY_ID))
        self.assertEqual(plain.decode(), KEY)
        with self.assertRaises(escrow.EscrowError):
            escrow.document(DEVICE, VOLUME, KEY_ID, None, "not a key", self.public)
        for change, problem in (({"algorithm": "RSA1_5"}, "algorithm"), ({"key_id": "XYZ"}, "key_id"),
                                ({"volume_uuid": "x"}, "volume_uuid"), ({"ciphertext": "AAAA"}, "ciphertext"),
                                ({"created_at": "yesterday"}, "created_at"), ({"extra": 1}, "fields")):
            problems = escrow.validate_document({**doc, **change})
            self.assertTrue(any(problem in p for p in problems), (change, problems))
        with self.assertRaises(PrivacyViolation):
            privacy.check({**doc, "recovery_key": KEY})


class FakeClient:
    def __init__(self, public_pem: str | None):
        self.public_pem = public_pem
        self.uploads: list[dict] = []
        self.fail_upload = False

    def escrow_key(self):
        if self.public_pem is None:
            raise ControlPlaneRejected("no escrow key", code="ESCROW_NOT_CONFIGURED", status=404)
        return {"algorithm": escrow.ALGORITHM, "key_id": escrow.key_id(self.public_pem),
                "public_key_pem": self.public_pem}

    def escrow_recovery_key(self, document):
        if self.fail_upload:
            raise ControlPlaneRejected("refused", code="INVALID_DOCUMENT", status=400)
        self.uploads.append(document)
        return {"key_id": document["key_id"], "escrowed_at": "2026-12-06T16:00:00Z"}


class StepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keydir = tempfile.TemporaryDirectory()
        cls.private = Path(cls.keydir.name) / "escrow.key"
        cls.public = escrow.generate_key(cls.private)

    @classmethod
    def tearDownClass(cls):
        cls.keydir.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = AgentPaths(root=Path(self.tmp.name))
        self.paths.state_dir.mkdir(parents=True)
        self.started: list[list[str]] = []
        self.now = 1_000_000.0

        def run(argv, **_kw):
            self.started.append(list(argv))

            class Done:
                returncode, stdout, stderr = 0, "", ""
            return Done()
        self.escrow = RecoveryKeyEscrow(self.paths, run=run, clock=lambda: self.now, is_root=True)
        self.disk(KEY_ID, KEY)

    def disk(self, key_id: str, key: str | None, mode: int = 0o600):
        state = {"schema": "boswas-disk-encryption-state/1", "volume": {"uuid": VOLUME},
                 "protectors": {"recovery_key": {"key_id": key_id, "created_at": "2026-12-06T15:10:34Z"}}}
        self.paths.disk_state.parent.mkdir(parents=True, exist_ok=True)
        self.paths.disk_state.write_text(json.dumps(state))
        os.chmod(self.paths.disk_state, 0o644)
        record = self.paths.recovery_key_record
        record.parent.mkdir(parents=True, exist_ok=True)
        if key is None:
            record.unlink(missing_ok=True)
            return
        record.write_text(json.dumps({"schema": "boswas-recovery-key/1", "volume_uuid": VOLUME, "key_id": key_id,
                                      "created_at": "2026-12-06T15:10:34Z", "recovery_key": key}))
        os.chmod(record, mode)

    def test_escrows_once_without_writing_the_key_anywhere(self):
        client = FakeClient(self.public)
        state = self.escrow.step(client, DEVICE, "https://cp.example:8443")
        self.assertEqual((state["state"], state["key_id"]), ("escrowed", KEY_ID))
        self.assertEqual(len(client.uploads), 1)
        doc = client.uploads[0]
        plain = escrow.decrypt(escrow.ciphertext_of(doc), self.private, escrow.label(DEVICE, VOLUME, KEY_ID))
        self.assertEqual(plain.decode(), KEY)
        self.assertEqual(stat.S_IMODE(os.stat(self.paths.escrow_state).st_mode), 0o644)
        for path in Path(self.tmp.name, "var/lib/boswas/agent").rglob("*"):
            if path.is_file():
                self.assertNotIn(KEY, path.read_text(errors="replace"), path)
        self.escrow.step(client, DEVICE, "https://cp.example:8443")
        self.assertEqual(len(client.uploads), 1, "the same key is not sent again")
        self.escrow.step(client, DEVICE, "https://other.example:8443")
        self.assertEqual(len(client.uploads), 2, "another Control Plane gets it too")

    def test_a_new_key_is_escrowed_and_a_retrieved_one_rotated(self):
        client = FakeClient(self.public)
        self.escrow.step(client, DEVICE, "https://cp")
        # The Control Plane says an administrator retrieved the key: the device asks root to replace it.
        self.escrow.step(client, DEVICE, "https://cp", rotation=KEY_ID)
        request = json.loads(self.paths.rotation_request.read_text())
        self.assertEqual((request["schema"], request["key_id"]), (escrow.ROTATION_SCHEMA, KEY_ID))
        self.assertEqual(self.started, [["systemctl", "start", "--no-block", "boswas-recovery-key-rotate.service"]])
        self.escrow.step(client, DEVICE, "https://cp", rotation=KEY_ID)
        self.assertEqual(len(self.started), 1, "asked once")
        # boswas-sysops replaced it: the new key is escrowed, the request goes.
        self.disk("ff" * 16, "999999-888888-777777-666666-555555-444444-333333-222222")
        state = self.escrow.step(client, DEVICE, "https://cp", rotation=KEY_ID)
        self.assertEqual(state["key_id"], "ff" * 16)
        self.assertFalse(self.paths.rotation_request.exists())
        self.assertEqual([d["key_id"] for d in client.uploads], [KEY_ID, "ff" * 16])
        # A rotation for a key that is not the disk's is ignored.
        self.escrow.step(client, DEVICE, "https://cp", rotation="ab" * 16)
        self.assertFalse(self.paths.rotation_request.exists())

    def test_no_escrow_key_no_stored_key_and_unsafe_files(self):
        state = self.escrow.step(FakeClient(None), DEVICE, "https://cp")
        self.assertEqual(state["state"], "unavailable")
        state = self.escrow.step(FakeClient(self.public), DEVICE, "https://cp")
        self.assertEqual(state["state"], "unavailable", "retried later, not on every heartbeat")
        self.now += 7 * 3600
        self.assertEqual(self.escrow.step(FakeClient(self.public), DEVICE, "https://cp")["state"], "escrowed")
        for mode in (0o644, 0o640):
            os.unlink(self.paths.escrow_state)
            self.disk(KEY_ID, KEY, mode=mode)
            self.now += 2 * 3600
            self.assertEqual(self.escrow.step(FakeClient(self.public), DEVICE, "https://cp")["state"],
                             "no-local-copy", "a key file others may read is not used")
        self.disk(KEY_ID, None)
        self.now += 2 * 3600
        self.assertEqual(self.escrow.step(FakeClient(self.public), DEVICE, "https://cp")["state"], "no-local-copy")
        self.escrow.forget()
        self.assertFalse(self.paths.escrow_state.exists())

    def test_a_refused_upload_is_retried_later(self):
        client = FakeClient(self.public)
        client.fail_upload = True
        with self.assertRaises(ControlPlaneRejected):
            self.escrow.step(client, DEVICE, "https://cp")
        client.fail_upload = False
        self.assertIsNone(self.escrow.step(client, DEVICE, "https://cp"))
        self.now += 3601
        self.assertEqual(self.escrow.step(client, DEVICE, "https://cp")["state"], "escrowed")


class PolicySettingsTests(unittest.TestCase):
    def policy(self, security):
        doc = policydoc.default_policy(sequence=2)
        doc["security"] = security
        return doc

    def test_secure_boot_and_tpm_pcrs(self):
        doc = self.policy({"required_edr": None, "require_secure_boot": True, "tpm_pcrs": [14, 7]})
        self.assertEqual(policydoc.validate_policy(doc), [])
        text = policydoc.render_security_conf(doc)
        self.assertIn('REQUIRE_SECURE_BOOT="yes"\n', text)
        self.assertIn('TPM_PCRS="7 14"\n', text)
        plain = policydoc.render_security_conf(self.policy({"required_edr": None}))
        self.assertIn('REQUIRE_SECURE_BOOT="no"\n', plain)
        self.assertNotIn("TPM_PCRS", plain)
        for bad in ({"required_edr": None, "require_secure_boot": "yes"}, {"required_edr": None, "tpm_pcrs": [4]},
                    {"required_edr": None, "tpm_pcrs": [7, 7]}, {"required_edr": None, "tpm_pcrs": [7, 8]},
                    {"required_edr": None, "tpm_pcrs": [7, True]}, {"required_edr": None, "tpm_pcrs": "7"}):
            self.assertTrue(policydoc.validate_policy(self.policy(bad)), bad)


if __name__ == "__main__":
    unittest.main()
