"""`boswas status`: the tpm, disk-encryption and secure-boot checks with device encryption and its policy."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_boswas_cli import CliTestCase  # noqa: E402

from boswas_cli import checks, encryption  # noqa: E402

UUID = "7fb393ae-a5f2-4477-ae6e-51cfc5940bd2"
KEY_ID = "8a947c795012831ba81fd50a4ca82d66"


def state(*, tpm=True, recovery=True, passphrases=0, last=None, provisioning="none", uuid=UUID):
    return {"schema": "boswas-disk-encryption-state/1", "encrypted": True,
            "volume": {"uuid": uuid, "device": "/dev/nvme0n1p3", "mapping": "nvme0n1p3_crypt", "luks_version": 2},
            "protectors": {"tpm": [{"slot": 2, "pcrs": [7], "pcr_bank": "sha256"}] if tpm else [],
                           "recovery_key": {"slot": 1, "key_id": KEY_ID, "short_id": KEY_ID[:8].upper(),
                                            "created_at": "2026-12-06T15:10:34Z"} if recovery else None,
                           "recovery_keys": 1 if recovery else 0, "passphrases": passphrases, "other": 0},
            "last_boot": {"tpm": last, "mapping": "nvme0n1p3_crypt", "at": None}, "provisioning": provisioning,
            "local_copy": recovery}


class EncryptionChecksTest(CliTestCase):
    def setUp(self):
        super().setUp()
        self.fs.write("/proc/self/mountinfo", "25 1 253:2 / / rw,relatime shared:1 - ext4 /dev/mapper/vg-root rw\n")
        self.fs.write("/sys/dev/block/253:2/dm/uuid", "LVM-abcdef\n")
        self.fs.write("/sys/dev/block/253:2/slaves/dm-0/dm/uuid",
                      f"CRYPT-LUKS2-{UUID.replace('-', '')}-nvme0n1p3_crypt\n")
        self.fs.write("/sys/class/tpm/tpm0/tpm_version_major", "2\n")

    def write_state(self, doc, mode=0o644):
        os.chmod(self.fs.write(encryption.DISK_STATE, json.dumps(doc)), mode)

    def enrolled(self, escrowed_key=KEY_ID):
        self.fs.write(encryption.AGENT_STATUS, json.dumps({"enrollment": "enrolled"}))
        if escrowed_key:
            os.chmod(self.fs.write(encryption.ESCROW_STATE, json.dumps(
                {"schema": "boswas-recovery-key-escrow-state/1", "key_id": escrowed_key, "state": "escrowed",
                 "escrowed_at": "2026-12-06T16:00:00Z"})), 0o644)

    def test_tpm_passes_only_when_it_unlocks_the_disk(self):
        result = checks.tpm()
        self.assertEqual(result.status, checks.WARN)
        self.assertIn("not used", result.detail)
        self.write_state(state())
        result = checks.tpm()
        self.assertEqual((result.status, result.detail), (checks.PASS, "TPM 2.0 unlocks the system disk (PCR 7, sha256)"))
        self.write_state(state(tpm=False))
        self.assertEqual(checks.tpm().status, checks.WARN)
        self.write_state(state(tpm=False, provisioning="pending"))
        self.assertIn("next start", checks.tpm().detail)

    def test_tpm_that_refused_at_the_last_start_warns(self):
        self.write_state(state(last="refused"))
        result = checks.tpm()
        self.assertEqual(result.status, checks.WARN)
        self.assertIn("recovery key was needed", result.detail)
        self.write_state(state(last="unlocked"))
        self.assertEqual(checks.tpm().status, checks.PASS)

    def test_no_tpm_or_tpm_1_2_or_live_session(self):
        self.write_state(state())
        self.fs.write("/sys/class/tpm/tpm0/tpm_version_major", "1\n")
        self.assertEqual(checks.tpm().status, checks.WARN)
        os.unlink(self.fs.root / "sys/class/tpm/tpm0/tpm_version_major")
        self.assertEqual(checks.tpm().detail, "no TPM detected")
        self.fs.write("/sys/class/tpm/tpm0/tpm_version_major", "2\n")
        self.fs.mkdir("/run/live")
        result = checks.tpm()
        self.assertEqual((result.status, result.scored), (checks.INFO, False))

    def test_a_state_file_of_another_disk_or_that_anyone_may_write_is_ignored(self):
        self.write_state(state(uuid="00000000-0000-4000-8000-000000000000"))
        self.assertEqual(checks.tpm().status, checks.WARN)
        self.write_state(state(), mode=0o666)
        self.assertEqual(checks.tpm().status, checks.WARN)
        self.write_state(state(), mode=0o644)
        self.assertEqual(checks.tpm().status, checks.PASS)

    def test_disk_encryption_names_the_protectors(self):
        result = checks.disk_encryption()
        self.assertEqual(result.status, checks.PASS)
        self.assertIn("not recorded", result.detail)
        self.write_state(state(passphrases=1))
        result = checks.disk_encryption()
        self.assertEqual(result.status, checks.PASS)
        self.assertEqual(result.detail, "root filesystem on LUKS2; protectors: TPM (PCR 7), recovery key 8A947C79 "
                                        "(not escrowed), 1 passphrase")
        self.write_state(state(recovery=False, passphrases=1))
        result = checks.disk_encryption()
        self.assertEqual(result.status, checks.WARN)
        self.assertIn("no recovery key", result.detail)

    def test_a_managed_device_must_escrow_its_recovery_key(self):
        self.write_state(state())
        self.enrolled(escrowed_key=None)
        result = checks.disk_encryption()
        self.assertEqual(result.status, checks.WARN)
        self.assertIn("not escrowed to the Control Plane", result.detail)
        self.enrolled(escrowed_key="ff" * 16)                     # an older key: not the current one
        self.assertEqual(checks.disk_encryption().status, checks.WARN)
        self.enrolled()
        result = checks.disk_encryption()
        self.assertEqual(result.status, checks.PASS)
        self.assertIn("recovery key 8A947C79 (escrowed 2026-12-06)", result.detail)

    def test_secure_boot_required_by_policy_fails_when_off(self):
        self.fs.mkdir("/sys/firmware/efi")
        self.fs.write(checks.SECURE_BOOT_VAR, b"\x06\x00\x00\x00\x00")
        self.assertEqual(checks.secure_boot().status, checks.WARN)          # unmanaged: as before
        os.chmod(self.fs.write(encryption.MANAGED_SECURITY, 'REQUIRED_EDR=""\nREQUIRE_SECURE_BOOT="yes"\n'), 0o644)
        result = checks.secure_boot()
        self.assertEqual(result.status, checks.FAIL)
        self.assertIn("policy requires Secure Boot", result.detail)
        self.fs.write(checks.SECURE_BOOT_VAR, b"\x06\x00\x00\x00\x01")
        self.assertEqual(checks.secure_boot().status, checks.PASS)
        self.fs.write(checks.SECURE_BOOT_VAR, b"\x06")                      # unreadable: fail closed
        self.assertEqual(checks.secure_boot().status, checks.FAIL)
        import shutil
        shutil.rmtree(self.fs.root / "sys/firmware/efi")
        self.assertEqual(checks.secure_boot().status, checks.FAIL)          # legacy BIOS
        self.fs.mkdir("/run/live")
        self.assertEqual(checks.secure_boot().status, checks.WARN)          # not installed: no failure
        self.assertEqual(checks.compliance([checks.secure_boot()])["state"], "COMPLIANT_WITH_WARNINGS")

    def test_a_policy_file_anyone_may_write_requires_nothing(self):
        self.fs.mkdir("/sys/firmware/efi")
        self.fs.write(checks.SECURE_BOOT_VAR, b"\x06\x00\x00\x00\x00")
        os.chmod(self.fs.write(encryption.MANAGED_SECURITY, 'REQUIRE_SECURE_BOOT="yes"\n'), 0o666)
        self.assertEqual(checks.secure_boot().status, checks.WARN)


if __name__ == "__main__":
    unittest.main()
