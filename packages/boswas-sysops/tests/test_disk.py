"""Device encryption: recovery keys, protectors, the operations and the root service.

A small simulation of a LUKS2 volume and a TPM stands behind the fake runner: it answers luksDump with
JSON metadata, checks keys given on standard input against its keyslots, adds and removes keyslots and
tokens, and seals TPM keys to a "PCR 7" value the tests can change. The real cryptsetup, clevis and a
software TPM are exercised by the lab run described in the device encryption report; these tests pin the
logic, the order of the steps and the rules about key material.
"""

from __future__ import annotations

import base64
import io
import json
import os
import stat
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sysops_fixtures import FakeRunner, Harness  # noqa: E402

from boswas_sysops import audit, cli, disk, diskservice, recoverykey, runner  # noqa: E402
from boswas_sysops.protocol import Emitter, SysopsError  # noqa: E402
from boswas_sysops.runner import Completed  # noqa: E402

UUID = "7fb393ae-a5f2-4477-ae6e-51cfc5940bd2"
DEVICE = "/dev/nvme0n1p3"
MAPPING = "nvme0n1p3_crypt"
PASSPHRASE = b"Installer passphrase 2026"
CRYPTSETUP = runner.EXECUTABLES["cryptsetup"]
CLEVIS = runner.EXECUTABLES["clevis"]


def b64url(doc: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(doc).encode()).decode().rstrip("=")


class LuksSim(FakeRunner):
    """A LUKS2 volume (keyslots with their keys, tokens) and a TPM whose PCR 7 the tests can change."""

    def __init__(self, cancel=None):
        super().__init__(cancel)
        self.slots: dict[int, bytes] = {0: PASSPHRASE}
        self.tokens: dict[int, dict] = {}
        self.pcr7 = "boot-A"
        self.sealed: dict[int, tuple[str, bytes]] = {}      # slot -> (PCR 7 value at sealing, key)
        self.counter = 0
        self.tpm_works = True

    def metadata(self) -> dict:
        return {"keyslots": {str(s): {"type": "luks2"} for s in self.slots},
                "tokens": {str(t): doc for t, doc in self.tokens.items()}, "segments": {}, "digests": {},
                "config": {}}

    def _opens(self, key: bytes, slot: int | None = None) -> bool:
        if slot is not None:
            return self.slots.get(slot) == key
        return key in self.slots.values()

    def _free(self) -> int:
        return min(s for s in range(32) if s not in self.slots)

    def run(self, command, timeout=60.0, *, secret=None, keys=()):
        super().run(command, timeout, secret=secret, keys=keys)
        args = command[1:]
        if command[0] == CRYPTSETUP:
            option = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in args if a.startswith("--") and "=" in a}
            if args[:2] == ["luksDump", "--dump-json-metadata"]:
                return Completed(0, json.dumps(self.metadata()), "")
            if args[:2] == ["open", "--test-passphrase"]:
                slot = int(option["--key-slot"]) if "--key-slot" in option else None
                return Completed(0 if self._opens(secret, slot) else 2, "", "No key available with this passphrase.")
            if args[0] == "luksAddKey":
                slot = int(option["--key-slot"])
                if not self._opens(secret) or slot in self.slots:
                    return Completed(2, "", "No key available with this passphrase.")
                self.slots[slot] = keys[0]
                return Completed(0, "", "")
            if args[0] == "luksKillSlot":
                slot = int(args[-1])
                if not any(k == secret for s, k in self.slots.items() if s != slot):
                    return Completed(2, "", "No key available with this passphrase.")
                del self.slots[slot]
                self.sealed.pop(slot, None)
                return Completed(0, "", "")
            if args[:2] == ["token", "import"]:
                token = int(option["--token-id"])
                self.tokens[token] = json.loads(secret)
                return Completed(0, "", "")
            if args[:2] == ["token", "remove"]:
                self.tokens.pop(int(option["--token-id"]), None)
                return Completed(0, "", "")
        if command[0] == CLEVIS:
            if args[:2] == ["luks", "bind"]:
                if not self.tpm_works:
                    return Completed(1, "", "A TPM2 device with the in-kernel resource manager is needed!")
                if not self._opens(secret):
                    return Completed(1, "", "Invalid key")
                config = json.loads(args[-1])
                slot = self._free()
                self.counter += 1
                key = f"tpm-key-{self.counter}".encode()
                self.slots[slot] = key
                self.sealed[slot] = (self.pcr7, key)
                token = min(t for t in range(32) if t not in self.tokens)
                header = {"alg": "dir", "enc": "A256GCM", "clevis": {"pin": "tpm2", "tpm2": {
                    "hash": "sha256", "key": "ecc", "pcr_bank": config["pcr_bank"], "pcr_ids": config["pcr_ids"]}}}
                self.tokens[token] = {"type": "clevis", "keyslots": [str(slot)], "jwe": {"protected": b64url(header)}}
                return Completed(0, "", "")
            if args[:2] == ["luks", "pass"]:
                slot = int(args[args.index("-s") + 1])
                if slot not in self.sealed:
                    return Completed(1, "", "No clevis binding")
                value, key = self.sealed[slot]
                if value != self.pcr7:
                    return Completed(1, "", "ERROR: Esys_Unseal(0x99D) - tpm:session(1):a policy check failed")
                return Completed(0, key.decode(), "")
            if args[:2] == ["luks", "unbind"]:
                slot = int(args[args.index("-s") + 1])
                self.slots.pop(slot, None)
                self.sealed.pop(slot, None)
                for token, doc in list(self.tokens.items()):
                    if doc.get("keyslots") == [str(slot)]:
                        del self.tokens[token]
                return Completed(0, "", "")
        return Completed(0, "", "")


class DiskHarness(Harness):
    def __init__(self, *, tpm: bool = True, uid: int = 1000):
        super().__init__(cancellable=False, uid=uid)
        self.runner = LuksSim(self.cancel)
        self.ctx.runner = self.runner
        # '/' on LVM on LUKS: 253:1 (the LV) -> dm-0 (the LUKS mapping) -> nvme0n1p3
        self.write("/proc/self/mountinfo", "26 1 253:1 / / rw,relatime shared:1 - ext4 /dev/mapper/vg-root rw\n")
        self.write("/sys/dev/block/253:1/dm/uuid", "LVM-abc\n")
        self.write("/sys/dev/block/253:1/slaves/dm-0/dm/uuid", f"CRYPT-LUKS2-{UUID.replace('-', '')}-{MAPPING}\n")
        self.write("/sys/dev/block/253:1/slaves/dm-0/dm/name", MAPPING + "\n")
        os.makedirs(self.path("/sys/dev/block/253:1/slaves/dm-0/slaves/nvme0n1p3"))
        if tpm:
            self.write(f"{disk.TPM_SYSFS}/tpm_version_major", "2\n")
            self.write(disk.TPM_DEVICE, "")

    def secret(self, value: bytes | None):
        self.ctx.secret = (lambda: value) if value is not None else None

    def all_text(self) -> str:
        """Every argument of every command, every emitted event and every file the helper wrote."""
        parts = [" ".join(c) for _k, c in self.runner.calls] + [self.buffer.getvalue()]
        for directory, _dirs, files in os.walk(self.tmp.name):
            for name in files:
                path = os.path.join(directory, name)
                if path.endswith("recovery-key.json"):
                    continue
                with open(path, "rb") as handle:
                    parts.append(handle.read().decode("utf-8", "replace"))
        return "\n".join(parts)


class RecoveryKeyTest(unittest.TestCase):
    def test_format_and_randomness(self):
        keys = {recoverykey.generate() for _ in range(200)}
        self.assertEqual(len(keys), 200)
        for key in keys:
            self.assertRegex(key, r"^\d{6}(-\d{6}){7}$")
            self.assertTrue(recoverykey.is_valid(key))
        digits = "".join(k.replace("-", "") for k in keys)
        # every digit appears; none dominates (a broken generator would skew this)
        counts = [digits.count(str(d)) for d in range(10)]
        self.assertGreater(min(counts), len(digits) / 10 * 0.8)

    def test_normalize(self):
        key = "123456-234567-345678-456789-567890-678901-789012-890123"
        self.assertEqual(recoverykey.normalize(key), key)
        self.assertEqual(recoverykey.normalize(key.replace("-", "")), key)
        self.assertEqual(recoverykey.normalize(key.replace("-", " ")), key)
        self.assertEqual(recoverykey.normalize("  " + key.replace("-", ".") + "\n"), key)
        for bad in ("", "12345-234567", key + "1", key.replace("1", "a"), "٣" * 48, None, "1" * 300):
            self.assertIsNone(recoverykey.normalize(bad), bad)

    def test_key_ids(self):
        key_id = recoverykey.new_key_id()
        self.assertRegex(key_id, r"^[0-9a-f]{32}$")
        self.assertEqual(recoverykey.short_id(key_id), key_id[:8].upper())
        with self.assertRaises(ValueError):
            recoverykey.short_id("XYZ")


class VolumeDiscoveryTest(unittest.TestCase):
    def test_lvm_on_luks(self):
        h = DiskHarness()
        self.addCleanup(h.close)
        volume = disk.find_root_volume(h.root)
        self.assertEqual(volume, disk.Volume(DEVICE, UUID, MAPPING, 2))

    def test_not_encrypted_or_luks1(self):
        h = DiskHarness()
        self.addCleanup(h.close)
        h.write("/sys/dev/block/253:1/slaves/dm-0/dm/uuid", "LVM-xyz\n")
        self.assertIsNone(disk.find_root_volume(h.root))
        h.write("/sys/dev/block/253:1/slaves/dm-0/dm/uuid", f"CRYPT-LUKS1-{UUID.replace('-', '')}-{MAPPING}\n")
        self.assertEqual(disk.find_root_volume(h.root).version, 1)
        with self.assertRaises(SysopsError) as raised:
            disk.root_volume(h.ctx)
        self.assertEqual(raised.exception.data["reason"], "luks1")

    def test_hostile_names_are_refused(self):
        h = DiskHarness()
        self.addCleanup(h.close)
        h.write("/sys/dev/block/253:1/slaves/dm-0/dm/name", "bad name;rm\n")
        self.assertIsNone(disk.find_root_volume(h.root))


class ProtectorsTest(unittest.TestCase):
    def test_parse_real_metadata(self):
        header = {"alg": "dir", "clevis": {"pin": "tpm2", "tpm2": {"hash": "sha256", "key": "ecc",
                                                                   "pcr_bank": "sha256", "pcr_ids": "7,14"}}}
        meta = {"keyslots": {"0": {}, "1": {}, "2": {}, "3": {}},
                "tokens": {"0": {"type": "clevis", "keyslots": ["1"], "jwe": {"protected": b64url(header)}},
                           "1": {"type": "boswas-recovery", "keyslots": ["2"], "key_id": "ab" * 16,
                                 "created": "2026-12-06T15:00:00Z"},
                           "2": {"type": "systemd-fido2", "keyslots": ["3"]},
                           "3": {"type": "boswas-recovery", "keyslots": ["9"], "key_id": "cd" * 16}}}
        p = disk.parse_protectors(meta)
        self.assertEqual(p.keyslots, [0, 1, 2, 3])
        self.assertEqual(p.tpm, [{"slot": 1, "token": 0, "pin": "tpm2", "pcrs": [7, 14], "pcr_bank": "sha256"}])
        self.assertEqual([r["slot"] for r in p.recovery], [2])          # a token for a missing slot is ignored
        self.assertEqual(p.passphrases, [0])
        self.assertEqual(p.other, [3])
        self.assertEqual(p.free_slot(), 4)

    def test_clevis_tang_is_not_a_tpm_protector(self):
        header = {"clevis": {"pin": "tang", "tang": {"url": "http://tang"}}}
        meta = {"keyslots": {"0": {}, "1": {}},
                "tokens": {"0": {"type": "clevis", "keyslots": ["1"], "jwe": {"protected": b64url(header)}}}}
        p = disk.parse_protectors(meta)
        self.assertEqual(p.tpm, [])
        self.assertEqual(p.other, [1])

    def test_damaged_metadata(self):
        p = disk.parse_protectors({"keyslots": {"0": {}}, "tokens": {"0": {"type": "clevis", "keyslots": "1",
                                                                           "jwe": {"protected": "!!!"}}}})
        self.assertEqual(p.passphrases, [0])
        self.assertEqual(p.tpm, [])


class PolicyTest(unittest.TestCase):
    def test_defaults_local_and_managed(self):
        h = DiskHarness()
        self.addCleanup(h.close)
        self.assertEqual(disk.load_policy(h.root)["pcrs"], [7])
        h.write(disk.LOCAL_POLICY, 'TPM_PCRS="7 14"\nINSTALLER_PASSPHRASE="keep"\nTPM_PROTECTOR="off"\n')
        policy = disk.load_policy(h.root)
        self.assertEqual((policy["pcrs"], policy["installer_passphrase"], policy["tpm_protector"]),
                         ([7, 14], "keep", "off"))
        h.write(disk.MANAGED_POLICY, 'TPM_PCRS="7,4"\nREQUIRE_SECURE_BOOT="yes"\n')
        policy = disk.load_policy(h.root)
        self.assertEqual((policy["pcrs"], policy["pcrs_source"], policy["require_secure_boot"]),
                         ([4, 7], "Control Plane policy", True))

    def test_invalid_values_and_unsafe_files(self):
        h = DiskHarness()
        self.addCleanup(h.close)
        for bad in ("14", "7 8", "7 x", "", "7 23"):
            self.assertIsNone(disk.parse_pcrs(bad) if bad else disk.parse_pcrs(" "), bad)
        h.write(disk.LOCAL_POLICY, 'TPM_PCRS="7 14"\n', mode=0o666)        # anyone may write it: ignored
        self.assertEqual(disk.load_policy(h.root)["pcrs"], [7])


class OperationsTest(unittest.TestCase):
    def setUp(self):
        self.h = DiskHarness()
        self.addCleanup(self.h.close)

    def install(self):
        self.h.secret(PASSPHRASE)
        _msg, data = diskservice.installer_setup(self.h.ctx, [])
        self.h.secret(None)
        return data

    def local_key(self) -> str:
        return disk.load_local_key(self.h.root, disk.find_root_volume(self.h.root))["recovery_key"]

    def assert_no_key_leaked(self, *keys):
        text = self.h.all_text()
        for key in keys:
            self.assertNotIn(key if isinstance(key, str) else key.decode(), text)

    def test_installation_then_first_boot(self):
        data = self.install()
        self.assertTrue(data["created"])
        key = self.local_key()
        self.assertTrue(recoverykey.is_valid(key))
        self.assertIn(key.encode(), self.h.runner.slots.values())
        self.assertTrue(self.h.root.is_file(disk.PROVISION_FILE))
        mode = stat.S_IMODE(os.stat(self.h.path(disk.KEY_FILE)).st_mode)
        self.assertEqual((mode, stat.S_IMODE(os.stat(self.h.path(disk.PRIVATE_DIR)).st_mode)), (0o600, 0o700))
        # the installer's passphrase is still there until the TPM protector works
        self.assertIn(PASSPHRASE, self.h.runner.slots.values())
        _msg, result = diskservice.boot(self.h.ctx, [])
        self.assertEqual(result["provisioning"]["tpm"], "sealed")
        self.assertEqual(result["provisioning"]["passphrases_removed"], 1)
        self.assertNotIn(PASSPHRASE, self.h.runner.slots.values())
        self.assertFalse(self.h.root.is_file(disk.PROVISION_FILE))
        state = json.loads(Path(self.h.path(disk.STATE_FILE)).read_text())
        self.assertEqual(state["protectors"]["tpm"][0]["pcrs"], [7])
        self.assertEqual(state["protectors"]["recovery_key"]["short_id"], data["short_id"])
        self.assertEqual(state["protectors"]["passphrases"], 0)
        self.assertTrue(state["local_copy"])
        self.assertEqual(stat.S_IMODE(os.stat(self.h.path(disk.STATE_FILE)).st_mode), 0o644)
        self.assert_no_key_leaked(key, PASSPHRASE)
        # keys only ever travelled as secrets or key pipes
        for _kind, command in self.h.runner.calls:
            self.assertFalse(any(key in a or PASSPHRASE.decode() in a for a in command), command)

    def test_installer_passphrase_kept_by_policy_or_without_tpm(self):
        self.h.write(disk.LOCAL_POLICY, 'INSTALLER_PASSPHRASE="keep"\n')
        self.install()
        diskservice.boot(self.h.ctx, [])
        self.assertIn(PASSPHRASE, self.h.runner.slots.values())
        self.assertTrue(self.h.runner.sealed)
        h = DiskHarness(tpm=False)
        self.addCleanup(h.close)
        h.secret(PASSPHRASE)
        diskservice.installer_setup(h.ctx, [])
        _msg, result = diskservice.boot(h.ctx, [])
        self.assertEqual(result["provisioning"]["tpm"], "no-tpm")
        self.assertIn(PASSPHRASE, h.runner.slots.values())
        self.assertFalse(h.root.is_file(disk.PROVISION_FILE))

    def test_first_boot_retries_then_gives_up(self):
        self.install()
        self.h.runner.tpm_works = False
        for expected in ("retry", "retry", "failed"):
            _msg, result = diskservice.boot(self.h.ctx, [])
            self.assertEqual(result["provisioning"]["tpm"], expected)
        self.assertIn(PASSPHRASE, self.h.runner.slots.values())          # never removed without a TPM protector
        self.assertFalse(self.h.root.is_file(disk.PROVISION_FILE))

    def test_wrong_installer_passphrase(self):
        self.h.secret(b"not it")
        with self.assertRaises(SysopsError) as raised:
            diskservice.installer_setup(self.h.ctx, [])
        self.assertEqual(raised.exception.code, "NOT_ALLOWED")
        self.assertEqual(list(self.h.runner.slots), [0])

    def test_enroll_needs_a_key_without_a_stored_copy(self):
        with self.assertRaises(SysopsError) as raised:
            disk.enroll(self.h.ctx, [])
        self.assertEqual(raised.exception.data["reason"], "key-required")
        self.h.secret(b"wrong")
        with self.assertRaises(SysopsError) as raised:
            disk.enroll(self.h.ctx, ["--key-on-stdin"])
        self.assertEqual(raised.exception.data["reason"], "key-wrong")
        self.h.secret(PASSPHRASE)
        _msg, data = disk.enroll(self.h.ctx, ["--key-on-stdin"])
        self.assertTrue(data["recovery_key_created"])
        self.assertEqual(data["passphrases_removed"], 0)
        self.assertIn(PASSPHRASE, self.h.runner.slots.values())         # kept unless asked
        self.assertEqual(len(self.h.runner.sealed), 1)
        self.assert_no_key_leaked(self.local_key(), PASSPHRASE)

    def test_enroll_can_remove_the_passphrase(self):
        self.h.secret(PASSPHRASE)
        _msg, data = disk.enroll(self.h.ctx, ["--key-on-stdin", "--remove-passphrase"])
        self.assertEqual(data["passphrases_removed"], 1)
        self.assertNotIn(PASSPHRASE, self.h.runner.slots.values())

    def test_enroll_without_tpm_and_bad_options(self):
        h = DiskHarness(tpm=False)
        self.addCleanup(h.close)
        with self.assertRaises(SysopsError) as raised:
            disk.enroll(h.ctx, [])
        self.assertEqual(raised.exception.code, "UNSUPPORTED")
        for args in (["--bogus"], ["--key-on-stdin", "--key-on-stdin"]):
            with self.assertRaises(SysopsError) as raised:
                disk.enroll(self.h.ctx, args)
            self.assertEqual(raised.exception.code, "INVALID_ARGUMENT")

    def test_tpm_refusal_reseal_and_status(self):
        self.install()
        diskservice.boot(self.h.ctx, [])
        _msg, state = disk.status(self.h.ctx, ["--check-tpm"])
        self.assertEqual(state["tpm_check"]["result"], "ok")
        self.h.runner.pcr7 = "boot-B (Secure Boot keys changed)"
        _msg, state = disk.status(self.h.ctx, ["--check-tpm"])
        self.assertEqual(state["tpm_check"]["result"], "refused")
        old = set(self.h.runner.sealed)
        _msg, data = disk.reseal(self.h.ctx, [])
        self.assertEqual(data["replaced"], 1)
        self.assertNotEqual(set(self.h.runner.sealed), old)
        self.assertEqual(len(self.h.runner.sealed), 1)
        _msg, state = disk.status(self.h.ctx, ["--check-tpm"])
        self.assertEqual(state["tpm_check"]["result"], "ok")

    def test_reseal_failure_keeps_the_old_protector(self):
        self.install()
        diskservice.boot(self.h.ctx, [])
        before = dict(self.h.runner.slots)
        self.h.runner.tpm_works = False
        with self.assertRaises(SysopsError):
            disk.reseal(self.h.ctx, [])
        self.assertEqual(self.h.runner.slots, before)

    def test_rotation(self):
        self.install()
        diskservice.boot(self.h.ctx, [])
        old_key = self.local_key()
        old_id = json.loads(Path(self.h.path(disk.STATE_FILE)).read_text())["protectors"]["recovery_key"]["key_id"]
        _msg, data = disk.rotate_key(self.h.ctx, [])
        new_key = self.local_key()
        self.assertNotEqual(old_key, new_key)
        self.assertEqual(data["previous_key_ids"], [old_id])
        self.assertNotIn(old_key.encode(), self.h.runner.slots.values())
        self.assertIn(new_key.encode(), self.h.runner.slots.values())
        self.assertEqual(len([t for t in self.h.runner.tokens.values() if t["type"] == "boswas-recovery"]), 1)
        self.assert_no_key_leaked(old_key, new_key)

    def test_rotation_requested_by_the_agent(self):
        self.install()
        diskservice.boot(self.h.ctx, [])
        state = json.loads(Path(self.h.path(disk.STATE_FILE)).read_text())
        key_id = state["protectors"]["recovery_key"]["key_id"]
        with self.assertRaises(SysopsError):
            diskservice.rotate_requested(self.h.ctx, [])                   # no request
        request = {"schema": diskservice.ROTATION_SCHEMA, "key_id": key_id, "requested_at": "2026-12-06T16:00:00Z"}
        self.h.write(diskservice.ROTATION_REQUEST, json.dumps(request), mode=0o666)
        with self.assertRaises(SysopsError):
            diskservice.rotate_requested(self.h.ctx, [])                   # a file anyone may write: ignored
        self.h.write(diskservice.ROTATION_REQUEST, json.dumps(request), mode=0o644)
        _msg, data = diskservice.rotate_requested(self.h.ctx, [])
        self.assertTrue(data["rotated"])
        _msg, data = diskservice.rotate_requested(self.h.ctx, [])
        self.assertFalse(data["rotated"])

    def test_show_key(self):
        with self.assertRaises(SysopsError) as raised:
            disk.show_key(self.h.ctx, [])
        self.assertEqual(raised.exception.code, "NOT_FOUND")
        data = self.install()
        _msg, shown = disk.show_key(self.h.ctx, [])
        self.assertEqual(shown["recovery_key"], self.local_key())
        self.assertEqual(shown["key_id"], data["key_id"])
        # a stored copy that no longer opens the volume is not shown
        slot = next(s for s, k in self.h.runner.slots.items() if k == self.local_key().encode())
        self.h.runner.slots[slot] = b"changed elsewhere"
        with self.assertRaises(SysopsError) as raised:
            disk.show_key(self.h.ctx, [])
        self.assertEqual(raised.exception.data["reason"], "stale-local-copy")

    def test_a_damaged_or_unsafe_key_file_is_not_used(self):
        self.install()
        volume = disk.find_root_volume(self.h.root)
        os.chmod(self.h.path(disk.KEY_FILE), 0o644)
        self.assertIsNone(disk.load_local_key(self.h.root, volume))
        os.chmod(self.h.path(disk.KEY_FILE), 0o600)
        other = disk.Volume(DEVICE, "00000000-0000-4000-8000-000000000000", MAPPING)
        self.assertIsNone(disk.load_local_key(self.h.root, other))

    def test_lock(self):
        with disk.VolumeLock(self.h.root):
            with self.assertRaises(SysopsError) as raised:
                with disk.VolumeLock(self.h.root):
                    pass
            self.assertEqual(raised.exception.code, "LOCKED")


class EntryPointTest(unittest.TestCase):
    def test_show_through_the_cli_never_logs_the_key(self):
        h = DiskHarness()
        self.addCleanup(h.close)
        h.secret(PASSPHRASE)
        diskservice.installer_setup(h.ctx, [])
        h.ctx.emit = Emitter(h.buffer)
        h.ctx.secret = None
        code = cli.main(["recovery-key-show"], ctx=h.ctx, euid=0, environ={"PKEXEC_UID": "1000"})
        self.assertEqual(code, 0)
        key = disk.load_local_key(h.root, disk.find_root_volume(h.root))["recovery_key"]
        result = [json.loads(line) for line in h.buffer.getvalue().splitlines()][-1]
        self.assertEqual(result["data"]["recovery_key"], key)
        log = Path(h.path(audit.LOG_FILE)).read_text()
        self.assertIn("op=recovery-key-show", log)
        self.assertNotIn(key, log)
        self.assertNotIn(PASSPHRASE.decode(), log)

    def test_service_main(self):
        h = DiskHarness()
        self.addCleanup(h.close)
        h.ctx.emit = Emitter(io.StringIO())
        self.assertEqual(diskservice.main(["boot"], ctx=h.ctx, euid=1000), 2)
        h.ctx.emit = Emitter(io.StringIO())
        self.assertEqual(diskservice.main(["nonsense"], ctx=h.ctx, euid=0), 2)
        h.ctx.emit = Emitter(io.StringIO())
        self.assertEqual(diskservice.main(["boot"], ctx=h.ctx, euid=0), 0)
        self.assertIn("op=disk-encryption-boot", Path(h.path(audit.LOG_FILE)).read_text())


class UnitTest(unittest.TestCase):
    def test_a_missing_state_or_log_folder_does_not_stop_the_units(self):
        """Boot test on the live image: systemd refused to start boswas-disk-encryption.service
        (226/NAMESPACE) because /var/log/boswas did not exist. Every ReadWritePaths= entry the
        system may not have yet is optional ("-")."""
        units = Path(__file__).resolve().parents[1] / "systemd"
        for name in ("boswas-disk-encryption.service", "boswas-recovery-key-rotate.service"):
            lines = [line.split("=", 1)[1].split() for line in (units / name).read_text().splitlines()
                     if line.startswith("ReadWritePaths=")]
            self.assertTrue(lines, name)
            for path in (p for words in lines for p in words):
                self.assertTrue(path == "/run" or path.startswith("-/"), f"{name}: {path}")


class RunnerKeyTest(unittest.TestCase):
    def test_which_commands_get_key_material(self):
        dump = [CRYPTSETUP, "luksDump", "--dump-json-metadata", DEVICE]
        test = [CRYPTSETUP, "open", "--test-passphrase", "--key-file=-", DEVICE]
        self.assertEqual(runner._stdin(test, b"k"), {"input": b"k"})       # exactly as given: no line break added
        for command in (dump, [CLEVIS, "luks", "pass", "-d", DEVICE, "-s", "1"], ["/usr/bin/apt-get", "update"]):
            with self.assertRaises(ValueError):
                runner._stdin(command, b"k")
        for bad in (b"", b"two\nlines", b"nul\0", b"x" * 5000, "text"):
            with self.assertRaises(ValueError):
                runner._stdin(test, bad)

    def test_key_pipes(self):
        add = [CRYPTSETUP, "luksAddKey", "--key-file=-", DEVICE, runner.KEY_FD_TOKEN]
        command, pass_fds, opened = runner._key_pipes(add, (b"new key",))
        try:
            self.assertEqual(command[-1], f"/dev/fd/{pass_fds[0]}")
            self.assertEqual(os.read(pass_fds[0], 100), b"new key")
            self.assertEqual(os.read(pass_fds[0], 100), b"")              # then the end of the input
        finally:
            for fd in opened:
                os.close(fd)
        with self.assertRaises(ValueError):
            runner._key_pipes([CRYPTSETUP, "open", "--test-passphrase", runner.KEY_FD_TOKEN], (b"k",))
        with self.assertRaises(ValueError):
            runner._key_pipes(add, ())
        with self.assertRaises(ValueError):
            runner._key_pipes(add, (b"a", b"b"))


if __name__ == "__main__":
    unittest.main()
