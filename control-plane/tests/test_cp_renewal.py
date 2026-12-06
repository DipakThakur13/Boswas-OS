"""Device certificate renewal without enrolling again (Control Plane side).

Run: python3 -m unittest discover -s tests   (needs the openssl command)

A device renews over its mutual-TLS connection with a CSR for a new key; the
Control Plane issues the new certificate, records CERTIFICATE_RENEWED in the
audit trail and keeps the old certificate valid only until the device first
uses the new one. Expired or retired devices, reused keys and documents for
another device are refused. The schema migration keeps existing data.
"""

import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cp_testlib import ADMIN, ControlPlaneCase, csr, enrollment_request  # noqa: E402

from boswas_cp import store as store_module  # noqa: E402
from boswas_cp.pki import certificate_der, fingerprint_der, fingerprint_pem  # noqa: E402
from boswas_cp.service import ServiceError  # noqa: E402
from boswas_cp.store import Store  # noqa: E402


def code_of(fn):
    try:
        fn()
    except ServiceError as exc:
        return exc.code
    return None


class RenewalTests(ControlPlaneCase):
    def setUp(self):
        super().setUp()
        self.req, self.res = self.enroll()
        self.device_id = self.res["device_id"]
        self.cert = certificate_der(self.res["certificate_pem"])
        self.keys = self.tmp / "renewal-keys"
        self.keys.mkdir()

    def renewal(self, device_id=None, csr_pem=None, **extra):
        doc = {"schema": "boswas-certificate-renewal/1", "device_id": device_id or self.device_id,
               "csr_pem": csr_pem or csr(self.device_id, self.keys)}
        doc.update(extra)
        return doc

    def renew(self, presented=None, **kw):
        presented = presented or self.cert
        device = self.cp.device_for_certificate(presented, self.device_id)
        return self.cp.renew_certificate(device, presented, self.renewal(**kw))

    def test_renewal_issues_a_new_certificate_and_records_it(self):
        self.clock[0] += 250 * 86400                      # two thirds of the year have passed
        result = self.renew()
        new = certificate_der(result["certificate_pem"])
        self.assertNotEqual(new, self.cert)
        row = self.device(self.device_id)
        self.assertEqual(row["certificate_fingerprint"], fingerprint_pem(result["certificate_pem"]))
        self.assertEqual(row["previous_certificate_fingerprint"], fingerprint_pem(self.res["certificate_pem"]))
        self.assertEqual(row["certificate_expires_at"], result["expires_at"])
        self.assertGreater(row["certificate_expires_at"], "2027-")
        subject = subprocess.run(["openssl", "x509", "-noout", "-subject", "-nameopt", "RFC2253"],
                                 input=result["certificate_pem"], capture_output=True, text=True, check=True).stdout
        self.assertIn(f"CN={self.device_id}", subject)
        events = self.events("CERTIFICATE_RENEWED")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["actor"], f"device:{self.device_id}")
        self.assertEqual(events[0]["detail"]["certificate"], row["certificate_fingerprint"][:16])
        self.assertTrue(self.cp.verify_events()["valid"])
        self.assertEqual(self.cp.get_device(self.device_id)["certificate_renewed_at"], self.cp.stamp())

    def test_the_old_certificate_works_until_the_new_one_is_used(self):
        result = self.renew()
        new = certificate_der(result["certificate_pem"])
        self.assertEqual(self.cp.device_for_certificate(self.cert, self.device_id)["device_id"], self.device_id)
        # A renewal lost on the way: the device asks again with its old certificate.
        again = self.renew()
        newer = certificate_der(again["certificate_pem"])
        self.assertEqual(code_of(lambda: self.cp.device_for_certificate(new, self.device_id)), "CERTIFICATE_REVOKED")
        self.assertEqual(self.cp.device_for_certificate(newer, self.device_id)["device_id"], self.device_id)
        # The first request with the new certificate ends the old one.
        self.assertEqual(code_of(lambda: self.cp.device_for_certificate(self.cert, self.device_id)),
                         "CERTIFICATE_REVOKED")
        self.assertIsNone(self.device(self.device_id)["previous_certificate_fingerprint"])
        self.assertEqual(self.cp.device_by_fingerprint(fingerprint_pem(self.res["certificate_pem"])), None)

    def test_a_renewal_needs_a_new_key(self):
        same_key = subprocess.run(["openssl", "req", "-new", "-key", str(self.tmp / f"{self.device_id}.key"),
                                   "-subj", "/CN=x"], capture_output=True, text=True, check=True).stdout
        self.assertEqual(code_of(lambda: self.renew(csr_pem=same_key)), "KEY_REUSED")
        self.assertEqual(code_of(lambda: self.renew(csr_pem="not a csr")), "INVALID_CSR")
        self.assertEqual(self.events("CERTIFICATE_RENEWED"), [])

    def test_the_same_key_in_another_encoding_is_still_the_same_key(self):
        """The check compares the keys, not their text: a compressed EC point or explicit curve parameters are the
        same key (security review, round 8: identity finding 8)."""
        key = self.tmp / f"{self.device_id}.key"
        for form in (["-conv_form", "compressed"], ["-param_enc", "explicit"],
                     ["-conv_form", "compressed", "-param_enc", "explicit"]):
            with self.subTest(form=form):
                other = self.tmp / "same-key-other-encoding.key"
                subprocess.run(["openssl", "ec", "-in", str(key), *form, "-out", str(other)], check=True,
                               capture_output=True)
                request = subprocess.run(["openssl", "req", "-new", "-key", str(other), "-subj", "/CN=x"],
                                         capture_output=True, text=True, check=True).stdout
                self.assertEqual(code_of(lambda: self.renew(csr_pem=request)), "KEY_REUSED")
        self.assertEqual(self.events("CERTIFICATE_RENEWED"), [])
        self.renew()                                       # a new key still renews
        self.assertEqual(len(self.events("CERTIFICATE_RENEWED")), 1)

    def test_expired_retired_and_foreign_requests_are_refused(self):
        self.assertEqual(code_of(lambda: self.renew(device_id=str(uuid.uuid4()))), "DEVICE_MISMATCH")
        self.assertEqual(code_of(lambda: self.renew(extra_field="x")), "PRIVACY_VIOLATION")
        self.assertEqual(code_of(lambda: self.renew(schema="boswas-enrollment-request/1")), "INVALID_DOCUMENT")
        saved = self.clock[0]
        expires = self.cp.parse(self.device(self.device_id)["certificate_expires_at"])
        self.clock[0] = expires.timestamp() + 86400        # the certificate has expired
        self.assertEqual(code_of(lambda: self.renew()), "CERTIFICATE_EXPIRED")
        self.clock[0] = saved
        self.cp.retire_device(ADMIN, self.device_id)
        self.assertEqual(code_of(lambda: self.renew()), "DEVICE_RETIRED")

    def renewal_racing(self, presented, meanwhile):
        """A renewal that passed the certificate check, with ``meanwhile`` run before its registry update (in the
        window of the openssl calls, as two request threads of the server can interleave)."""
        device = self.cp.device_for_certificate(presented, self.device_id)
        original = self.cp.pki.csr_reuses_key

        def interleave(*args, **kwargs):
            meanwhile()
            return original(*args, **kwargs)
        self.cp.pki.csr_reuses_key = interleave
        try:
            return code_of(lambda: self.cp.renew_certificate(device, presented, self.renewal()))
        finally:
            self.cp.pki.csr_reuses_key = original

    def test_a_renewal_in_flight_cannot_undo_a_re_enrollment(self):
        """A thief holding the device's key and certificate keeps renewing; the administrator re-enrolls the real
        device to end the stolen certificate. A renewal that was already past the certificate check must not
        replace the re-enrolled certificate (security review, round 8: identity finding 1)."""
        stolen, real = self.cert, {}

        def re_enroll():
            result = self.cp.enroll(enrollment_request(self.token(device_id=self.device_id), self.tmp,
                                                       device_id=self.device_id))
            real["der"] = certificate_der(result["certificate_pem"])
        self.assertEqual(self.renewal_racing(stolen, re_enroll), "CERTIFICATE_REVOKED")
        self.assertEqual(self.cp.device_for_certificate(real["der"], self.device_id)["device_id"], self.device_id,
                         "the re-enrolled device keeps working")
        self.assertEqual(code_of(lambda: self.cp.device_for_certificate(stolen, self.device_id)), "CERTIFICATE_REVOKED")
        row = self.device(self.device_id)
        self.assertEqual(row["certificate_fingerprint"], fingerprint_der(real["der"]))
        self.assertIsNone(row["previous_certificate_fingerprint"])
        self.assertEqual(self.events("CERTIFICATE_RENEWED"), [])
        refused = [e for e in self.events("SECURITY_EVENT") if e["detail"].get("action") == "certificate renewal refused"]
        self.assertEqual(len(refused), 1)
        self.assertEqual(refused[0]["detail"]["presented"], fingerprint_der(stolen)[:16])
        self.assertTrue(self.cp.verify_events()["valid"])

    def test_a_renewal_in_flight_cannot_revive_a_certificate_the_device_replaced(self):
        """The old certificate ends when the device first uses its new one; a renewal with the old certificate that
        was already past the check must not bring it back as the hand-over certificate."""
        new = certificate_der(self.renew()["certificate_pem"])

        def device_uses_new():
            self.cp.device_for_certificate(new, self.device_id)
        self.assertEqual(self.renewal_racing(self.cert, device_uses_new), "CERTIFICATE_REVOKED")
        self.assertEqual(self.cp.device_for_certificate(new, self.device_id)["device_id"], self.device_id)
        self.assertEqual(code_of(lambda: self.cp.device_for_certificate(self.cert, self.device_id)),
                         "CERTIFICATE_REVOKED")
        self.assertEqual(self.device(self.device_id)["certificate_fingerprint"], fingerprint_der(new))
        self.assertEqual(len(self.events("CERTIFICATE_RENEWED")), 1)

    def test_a_retired_device_cannot_renew_in_flight(self):
        self.assertEqual(self.renewal_racing(self.cert, lambda: self.cp.retire_device(ADMIN, self.device_id)),
                         "DEVICE_RETIRED")
        self.assertEqual(self.events("CERTIFICATE_RENEWED"), [])

    def test_enrolling_again_ends_a_pending_hand_over(self):
        self.renew()
        req = enrollment_request(self.token(device_id=self.device_id), self.tmp, device_id=self.device_id)
        self.cp.enroll(req)
        row = self.device(self.device_id)
        self.assertIsNone(row["previous_certificate_fingerprint"])
        self.assertIsNone(row["certificate_renewed_at"])
        self.assertEqual(code_of(lambda: self.cp.device_for_certificate(self.cert, self.device_id)),
                         "CERTIFICATE_REVOKED")


class MigrationTests(unittest.TestCase):
    def test_a_schema_1_database_is_upgraded_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cp.db"
            conn = sqlite3.connect(path)
            conn.executescript(store_module.MIGRATIONS[1] + "PRAGMA user_version = 1;")
            conn.execute("INSERT INTO devices (device_id, policy_name, status, certificate_fingerprint, enrolled_at, "
                         "updated_at) VALUES ('d', 'default', 'active', 'f', 't', 't')")
            conn.commit()
            conn.close()
            store = Store(path)
            try:
                row = store.one("SELECT * FROM devices WHERE device_id = 'd'")
                self.assertEqual(row["certificate_fingerprint"], "f")
                self.assertIn("previous_certificate_fingerprint", row)
                self.assertEqual(store.one("PRAGMA user_version")["user_version"], store_module.SCHEMA_VERSION)
                self.assertEqual(store.query("SELECT * FROM audit_checkpoints"), [])
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
