"""Device certificate renewal on the device: the credential store and the agent.

Run: python3 -B -m unittest discover -s tests

The store makes a new key for a renewal, installs only a certificate for
that key and this device, and completes or undoes a renewal that a crash
interrupted at any step. The agent renews once two thirds of the lifetime
have passed, retries an hour after a failure, and stops talking to the
Control Plane once the certificate has expired (enrolling again is needed).
"""

from __future__ import annotations

import os
import sys
import unittest
from datetime import timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_testlib import FakeControlPlane, TestCA, openssl  # noqa: E402
from test_service import AgentCase  # noqa: E402

from boswas_agent import daemon  # noqa: E402
from boswas_agent.commands import parse_time  # noqa: E402
from boswas_agent.credentials import FileCredentialStore  # noqa: E402
from boswas_agent.errors import ControlPlaneRejected, CredentialError  # noqa: E402
from boswas_agent.models import ConnectionState  # noqa: E402

DEVICE = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"


class RenewingControlPlane(FakeControlPlane):
    def __init__(self, *args):
        super().__init__(*args)
        self.renewals = []

    def renew_certificate(self, csr_pem):
        self._check()
        self.renewals.append(csr_pem)
        return {"certificate_pem": self.ca.sign(csr_pem, subject=f"/O=Boswas OS device/CN={self.device_id}"),
                "expires_at": "later"}


class CredentialStoreTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.ca = TestCA(self.root / "ca")
        self.store = FileCredentialStore(self.root / "agent/credentials")
        cert = self.ca.sign(self.store.create_csr(DEVICE), subject=f"/O=Boswas OS device/CN={DEVICE}")
        self.store.store_certificate(cert, DEVICE)
        self.first = (self.store.key.read_bytes(), self.store.cert.read_bytes())

    def renewed(self, device=DEVICE) -> str:
        return self.ca.sign(self.store.create_renewal_csr(DEVICE), subject=f"/O=Boswas OS device/CN={device}")

    def assert_pair(self):
        """Key and certificate belong together (what TLS will load)."""
        self.assertEqual(openssl("x509", "-in", str(self.store.cert), "-noout", "-pubkey").strip(),
                         openssl("pkey", "-in", str(self.store.key), "-pubout").strip())

    def test_renewal_replaces_key_and_certificate(self):
        before = self.store.certificate_fingerprint()
        self.store.store_renewed_certificate(self.renewed(), DEVICE)
        self.assertNotEqual(self.store.key.read_bytes(), self.first[0], "a new key")
        self.assertNotEqual(self.store.certificate_fingerprint(), before)
        self.assertEqual(self.store.key.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.store.renew_key.exists() or self.store.renewed_cert.exists())
        self.assert_pair()
        self.assertIsNone(self.store.recover())

    def test_a_wrong_certificate_changes_nothing(self):
        for device, cert in ((DEVICE, self.ca.sign(self.store.create_csr(DEVICE),
                                                   subject=f"/O=Boswas OS device/CN={DEVICE}")),
                             ("00000000-0000-4000-8000-000000000000", None)):
            pem = cert if cert else self.renewed(device)
            if cert:
                self.store.create_renewal_csr(DEVICE)       # the issued certificate is for another key
            with self.assertRaises(CredentialError):
                self.store.store_renewed_certificate(pem, DEVICE)
            self.assertEqual((self.store.key.read_bytes(), self.store.cert.read_bytes()), self.first)
        with self.assertRaises(CredentialError):
            FileCredentialStore(self.root / "empty").store_renewed_certificate("x", DEVICE)

    def test_a_crash_after_writing_the_certificate_is_completed(self):
        pem = self.renewed()
        self.store.renewed_cert.write_text(pem)              # step 1 done, key not yet replaced
        self.assertEqual(self.store.recover(), "completed an interrupted certificate renewal")
        self.assertNotEqual(self.store.key.read_bytes(), self.first[0])
        self.assert_pair()
        self.assertFalse(self.store.renew_key.exists() or self.store.renewed_cert.exists())

    def test_a_crash_after_replacing_the_key_is_completed(self):
        pem = self.renewed()
        self.store.renewed_cert.write_text(pem)
        os.replace(self.store.renew_key, self.store.key)       # step 2 done, certificate not yet replaced
        self.assertEqual(self.store.recover(), "completed an interrupted certificate renewal")
        self.assert_pair()

    def test_an_unusable_leftover_is_discarded(self):
        self.store.renewed_cert.write_text("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
        self.assertEqual(self.store.recover(), "discarded an unusable renewed certificate")
        self.assertEqual((self.store.key.read_bytes(), self.store.cert.read_bytes()), self.first)

    def test_validity_dates(self):
        not_before, not_after = self.store.certificate_validity()
        self.assertEqual(not_before.tzinfo, timezone.utc)
        self.assertEqual(round((not_after - not_before).total_seconds() / 86400), 1)
        self.store.clear()
        self.assertIsNone(self.store.certificate_validity())


class AgentRenewalTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.cp = RenewingControlPlane(self.ca, self.policy_key, self.policy_pub)
        self.agent = self.make_agent()
        self.enroll()
        self.cp.device_id = self.agent.device_id
        status = self.agent.certificate_status()
        self.renew_after = parse_time(status["renew_after"]).timestamp()
        self.expires = parse_time(status["expires_at"]).timestamp()

    def test_renewal_waits_until_two_thirds_of_the_lifetime(self):
        not_before = parse_time(self.agent.certificate_status()["not_before"]).timestamp()
        self.assertAlmostEqual((self.renew_after - not_before) / (self.expires - not_before), 2 / 3, places=3)
        self.clock[0] = self.renew_after - 60
        self.agent.sync()
        self.assertEqual(self.cp.renewals, [])
        self.clock[0] = self.renew_after + 60
        before = self.agent.credentials.certificate_fingerprint()
        self.agent.sync()
        self.assertEqual(len(self.cp.renewals), 1)
        self.assertNotEqual(self.agent.credentials.certificate_fingerprint(), before)
        self.assertIn("CERTIFICATE_RENEWED", {e["type"] for e in self.agent.events.recent(20)})
        self.assertIn("BEGIN CERTIFICATE REQUEST", self.cp.renewals[0])
        self.assertEqual(self.agent.status()["certificate"]["state"], "renewal-due",
                         "the fake clock stays at the old due date")

    def test_a_refused_renewal_is_retried_an_hour_later(self):
        self.clock[0] = self.renew_after + 60
        renew = self.cp.renew_certificate
        self.cp.renew_certificate = lambda csr: (_ for _ in ()).throw(
            ControlPlaneRejected("no", code="CERTIFICATE_EXPIRED", status=403))
        self.agent.sync()
        self.assertTrue(any("renewal refused (CERTIFICATE_EXPIRED)" in e["detail"] for e in self.agent.events.recent(20)))
        self.assertEqual(self.agent.connection_state(), ConnectionState.CONNECTED, "the heartbeat itself worked")
        self.cp.renew_certificate = renew
        self.agent.sync()
        self.assertEqual(self.cp.renewals, [], "not again within the hour")
        self.clock[0] += daemon.RENEW_RETRY_SECONDS + 1
        self.agent.sync()
        self.assertEqual(len(self.cp.renewals), 1)
        self.assertFalse(self.agent.credentials.renew_key.exists())

    def test_an_expired_certificate_stops_synchronisation(self):
        self.clock[0] = self.expires + 1
        heartbeats = len(self.cp.heartbeats)
        self.agent.sync()
        self.assertEqual(len(self.cp.heartbeats), heartbeats, "nothing is sent with an expired certificate")
        self.assertEqual(self.agent.connection_state(), ConnectionState.REVOKED)
        self.assertFalse(self.agent.should_sync())
        self.assertIn("enroll the device again", self.agent.status()["last_error"])
        self.assertEqual(self.agent.status()["certificate"]["state"], "expired")
        self.agent.enroll("t" * 32)
        self.assertTrue(self.agent.should_sync())


if __name__ == "__main__":
    unittest.main()
