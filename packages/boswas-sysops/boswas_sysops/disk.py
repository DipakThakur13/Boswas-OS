"""Device encryption: TPM 2.0 unlock of the encrypted root volume, recovery keys, and the state others read.

Like BitLocker, the LUKS2 volume that holds the root file system has these protectors (keyslots):

  TPM        a random key sealed by the TPM 2.0 to the Secure Boot state (PCR 7, and PCR 4, 9 or 14 when
             the policy asks for them), bound with clevis (clevis-tpm2, clevis-luks; Debian 13 has clevis
             20). At boot the initramfs asks the TPM for it (boswas-security's local-top script); a TPM
             that refuses (Secure Boot or firmware changed, disk moved) leaves the boot screen asking for
             the recovery key
  recovery   a 48-digit recovery key (recoverykey.py) in its own keyslot, with a LUKS2 token of type
             "boswas-recovery" holding its key ID; the boot screen shows the ID's first 8 digits
  passphrase the passphrase typed in the installer; removed once the other two work (policy
             INSTALLER_PASSPHRASE="remove", the default) or kept as a second way to start the device

Operations (cli.py; polkit actions in data/com.boswas.sysops.policy):

    tpm-status [--check-tpm]       read-only: encryption, protectors, TPM, policy, the last boot; with
                                   --check-tpm the TPM is asked to unseal its key now (nothing changes)
    tpm-enroll [--remove-passphrase] [--key-on-stdin]
                                   turn TPM unlock on: a recovery key when there is none, then the TPM
                                   protector, both verified before anything is removed
    tpm-reseal [--key-on-stdin]    seal the TPM protector again to the current Secure Boot state (after
                                   a firmware or Secure Boot change made the boot ask for the recovery
                                   key): the new binding is verified before the old one is removed
    recovery-key-rotate [--key-on-stdin]
                                   a new recovery key replaces the old one (after it was shown, typed at
                                   boot or retrieved from the Control Plane); the device agent escrows
                                   the new key
    recovery-key-show              the recovery key, for an administrator to write down, print or save to
                                   removable media; every time after a fresh authentication

Key material: an operation that changes protectors needs a key that opens the volume. It uses the
device's own copy of the recovery key (KEY_FILE, root only, on the encrypted root file system itself,
like BitLocker's recovery password protector that administrators can display), or, with --key-on-stdin,
the passphrase or recovery key the administrator typed, as the first line of standard input. Keys go to
cryptsetup and clevis only through pipes (runner.KEYED): never an argument, the environment, a message,
the sysops log or a temporary file. Only recovery-key-show returns a key, in its result.

Every change keeps at least one verified way into the volume: a new protector is added and verified
(cryptsetup --test-passphrase against its keyslot; for the TPM protector the TPM unseals it first)
before an old one is removed.

STATE_FILE (0644) is what unprivileged programs read (boswas status, Control Center, the device agent):
the protectors, the recovery key's ID, the policy and the last boot's TPM result, never a key.
"""

from __future__ import annotations

import base64
import binascii
import fcntl
import json
import os
import re
import stat
import time
from dataclasses import dataclass, field

from . import conffile, recoverykey
from .context import Context
from .protocol import SysopsError
from .runner import KEY_FD_TOKEN, argv

STATE_DIR = "/var/lib/boswas/disk"
STATE_FILE = "/var/lib/boswas/disk/state.json"
PRIVATE_DIR = "/var/lib/boswas/disk/private"
KEY_FILE = "/var/lib/boswas/disk/private/recovery-key.json"
PROVISION_FILE = "/var/lib/boswas/disk/provision-pending"
UNLOCK_RECORD = "/run/boswas-disk/unlock"
LOCK_FILE = "/run/lock/boswas-disk-encryption.lock"
LOCAL_POLICY = "/etc/boswas/disk-encryption.conf"
MANAGED_POLICY = "/var/lib/boswas/agent/managed-security.conf"
TPM_SYSFS = "/sys/class/tpm/tpm0"
TPM_DEVICE = "/dev/tpmrm0"

STATE_SCHEMA = "boswas-disk-encryption-state/1"
KEY_SCHEMA = "boswas-recovery-key/1"
TOKEN_TYPE = "boswas-recovery"
CLEVIS_TOKEN = "clevis"
PCR_BANK = "sha256"
DEFAULT_PCRS = (7,)
OPTIONAL_PCRS = (4, 9, 14)
MAX_KEYSLOTS = 32
MAX_TOKENS = 32
# High-entropy keys (the recovery key, the TPM's random key) need no slow key derivation; clevis uses the
# same setting for its keyslots. Passphrases people chose keep cryptsetup's default (Argon2id).
FAST_PBKDF = ("--pbkdf", "pbkdf2", "--pbkdf-force-iterations", "1000")

DUMP_TIMEOUT = 60.0
TEST_TIMEOUT = 120.0
CHANGE_TIMEOUT = 300.0
TPM_TIMEOUT = 120.0

TIME = "%Y-%m-%dT%H:%M:%SZ"
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MAPPING_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,126}$")
DEVICE_RE = re.compile(r"^/dev/[A-Za-z0-9][A-Za-z0-9_./+-]{0,126}$")
_DM_UUID_RE = re.compile(r"^CRYPT-LUKS([12])-([0-9a-f]{32})-(.+)$")

MSG_KEY_REQUIRED = ("This needs the disk's passphrase or recovery key: the device has no stored copy of its "
                    "recovery key.")
MSG_KEY_WRONG = "That passphrase or recovery key does not unlock this device's disk."


# --- what the volume looks like -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Volume:
    device: str          # the LUKS block device, e.g. /dev/nvme0n1p3
    uuid: str            # the LUKS UUID
    mapping: str         # its device-mapper name, e.g. nvme0n1p3_crypt
    version: int = 2


@dataclass
class Protectors:
    keyslots: list[int] = field(default_factory=list)
    tpm: list[dict] = field(default_factory=list)          # {"slot", "token", "pin", "pcrs", "pcr_bank"}
    recovery: list[dict] = field(default_factory=list)     # {"slot", "token", "key_id", "created_at"}
    passphrases: list[int] = field(default_factory=list)   # keyslots no token refers to
    other: list[int] = field(default_factory=list)         # keyslots of other tokens (FIDO2, ...)

    def free_slot(self) -> int:
        for slot in range(MAX_KEYSLOTS):
            if slot not in self.keyslots:
                return slot
        raise SysopsError("FAILED", "The disk has no free keyslot for another protector.")


def stamp(now: float | None = None) -> str:
    return time.strftime(TIME, time.gmtime(time.time() if now is None else now))


def _dm_uuid(dm_uuid: str) -> tuple[int, str, str] | None:
    m = _DM_UUID_RE.fullmatch(dm_uuid or "")
    if not m:
        return None
    h = m.group(2)
    return int(m.group(1)), f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}", m.group(3)


def _root_devdir(root) -> str | None:
    for line in (root.read("/proc/self/mountinfo") or "").splitlines():
        fields = line.split()
        if len(fields) > 4 and fields[4] == "/" and re.fullmatch(r"\d+:\d+", fields[2]):
            return f"/sys/dev/block/{fields[2]}"
    return None


def _find_crypt(root, devdir: str, depth: int = 0) -> tuple[str, str] | None:
    """(sysfs directory, dm uuid) of the dm-crypt device under devdir (LVM on LUKS and the like)."""
    if depth > 8:
        return None
    dm_uuid = (root.read(f"{devdir}/dm/uuid", 4096) or "").strip()
    if dm_uuid.startswith("CRYPT-"):
        return devdir, dm_uuid
    for name in root.listdir(f"{devdir}/slaves"):
        found = _find_crypt(root, f"{devdir}/slaves/{name}", depth + 1)
        if found:
            return found
    return None


def find_root_volume(root) -> Volume | None:
    """The LUKS volume that holds '/', from /proc/self/mountinfo and sysfs; None when '/' is not on LUKS."""
    devdir = _root_devdir(root)
    if devdir is None:
        return None
    found = _find_crypt(root, devdir)
    if found is None:
        return None
    cryptdir, dm_uuid = found
    parsed = _dm_uuid(dm_uuid)
    if parsed is None:
        return None
    version, uuid, _suffix = parsed
    mapping = (root.read(f"{cryptdir}/dm/name", 4096) or "").strip()
    backing = root.listdir(f"{cryptdir}/slaves")
    if len(backing) != 1 or not MAPPING_RE.fullmatch(mapping):
        return None
    device = f"/dev/{backing[0]}"
    if not DEVICE_RE.fullmatch(device):
        return None
    return Volume(device, uuid, mapping, version)


def tpm_info(root) -> dict:
    """{"present": bool, "version": "2.0" | "1.2" | None, "device": bool}"""
    major = (root.read(f"{TPM_SYSFS}/tpm_version_major", 64) or "").strip()
    version = {"2": "2.0", "1": "1.2"}.get(major)
    return {"present": version is not None, "version": version, "device": root.exists(TPM_DEVICE)}


def _b64url_json(text: str) -> dict | None:
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        doc = json.loads(raw.decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError, TypeError):
        return None
    return doc if isinstance(doc, dict) else None


def _slots(value) -> list[int]:
    out = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, str) and item.isdigit() and int(item) < MAX_KEYSLOTS:
            out.append(int(item))
    return out


def _pcr_list(value) -> list[int]:
    if isinstance(value, list):
        items = [str(v) for v in value]
    elif isinstance(value, str):
        items = [v for v in re.split(r"[,\s]+", value) if v]
    else:
        return []
    return sorted({int(v) for v in items if v.isdigit() and int(v) < 24})


def parse_protectors(metadata: dict) -> Protectors:
    """The protectors of a volume from its LUKS2 JSON metadata (cryptsetup luksDump --dump-json-metadata)."""
    p = Protectors()
    keyslots = metadata.get("keyslots") if isinstance(metadata, dict) else None
    p.keyslots = sorted(int(k) for k in (keyslots or {}) if isinstance(k, str) and k.isdigit())
    claimed: set[int] = set()
    tokens = metadata.get("tokens") if isinstance(metadata, dict) else None
    for token_id, token in sorted((tokens or {}).items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 99):
        if not isinstance(token, dict) or not token_id.isdigit():
            continue
        slots = [s for s in _slots(token.get("keyslots")) if s in p.keyslots]
        kind = token.get("type")
        if kind == CLEVIS_TOKEN:
            header = _b64url_json(((token.get("jwe") or {}).get("protected")) or "") or {}
            clevis = header.get("clevis") if isinstance(header.get("clevis"), dict) else {}
            pin = clevis.get("pin")
            config = clevis.get(pin) if isinstance(pin, str) and isinstance(clevis.get(pin), dict) else {}
            for slot in slots:
                p.tpm.append({"slot": slot, "token": int(token_id), "pin": pin if isinstance(pin, str) else None,
                              "pcrs": _pcr_list(config.get("pcr_ids")),
                              "pcr_bank": config.get("pcr_bank") if isinstance(config.get("pcr_bank"), str) else None})
        elif kind == TOKEN_TYPE:
            key_id = token.get("key_id")
            created = token.get("created")
            for slot in slots:
                p.recovery.append({"slot": slot, "token": int(token_id),
                                   "key_id": key_id if isinstance(key_id, str) and
                                   recoverykey.KEY_ID_RE.fullmatch(key_id) else None,
                                   "created_at": created if isinstance(created, str) and len(created) <= 32 else None})
        else:
            p.other.extend(slots)
        claimed.update(slots)
    # Only TPM protectors made with clevis' tpm2 pin count as TPM protectors.
    non_tpm = [t for t in p.tpm if t["pin"] != "tpm2"]
    p.tpm = [t for t in p.tpm if t["pin"] == "tpm2"]
    p.other.extend(t["slot"] for t in non_tpm)
    p.passphrases = [s for s in p.keyslots if s not in claimed]
    p.other = sorted(set(p.other))
    return p


def free_token(metadata: dict) -> int:
    used = {int(k) for k in (metadata.get("tokens") or {}) if isinstance(k, str) and k.isdigit()}
    for token in range(MAX_TOKENS):
        if token not in used:
            return token
    raise SysopsError("FAILED", "The disk has no free token for the recovery key's ID.")


# --- policy ---------------------------------------------------------------------------------------------------

def _trusted_file(root, path: str) -> bool:
    """A regular file owned by root (or by the test's user) that nobody else may write."""
    try:
        st = os.lstat(root(path))
    except OSError:
        return False
    owners = {0, os.geteuid()}
    return stat.S_ISREG(st.st_mode) and st.st_uid in owners and not st.st_mode & 0o022


def parse_pcrs(text: str | None) -> tuple[int, ...] | None:
    """PCRs from "7 14" or "7,4"; None when invalid. PCR 7 is always included."""
    if text is None:
        return None
    items = [v for v in re.split(r"[,\s]+", text.strip()) if v]
    if not items or not all(v.isdigit() for v in items):
        return None
    pcrs = {int(v) for v in items}
    if 7 not in pcrs or not pcrs <= set(DEFAULT_PCRS + OPTIONAL_PCRS):
        return None
    return tuple(sorted(pcrs))


def load_policy(root) -> dict:
    """The device's disk encryption policy: LOCAL_POLICY, then what a signed Control Plane policy sets.

    Invalid values fall back to the defaults (PCR 7, TPM protector on, installer passphrase removed);
    the result names where each value came from.
    """
    local = conffile.parse(root.read(LOCAL_POLICY, 65536)) if _trusted_file(root, LOCAL_POLICY) else {}
    managed = conffile.parse(root.read(MANAGED_POLICY, 65536)) if _trusted_file(root, MANAGED_POLICY) else {}
    pcrs, source = DEFAULT_PCRS, "default"
    for values, name in ((local, LOCAL_POLICY), (managed, "Control Plane policy")):
        if values.get("TPM_PCRS"):
            parsed = parse_pcrs(values["TPM_PCRS"])
            if parsed is not None:
                pcrs, source = parsed, name
    protector = local.get("TPM_PROTECTOR", "auto")
    passphrase = local.get("INSTALLER_PASSPHRASE", "remove")
    return {"tpm_protector": protector if protector in ("auto", "off") else "auto",
            "pcrs": list(pcrs), "pcr_bank": PCR_BANK, "pcrs_source": source,
            "installer_passphrase": passphrase if passphrase in ("remove", "keep") else "remove",
            "require_secure_boot": managed.get("REQUIRE_SECURE_BOOT") == "yes"}


def clevis_config(pcrs) -> str:
    return json.dumps({"pcr_bank": PCR_BANK, "pcr_ids": ",".join(str(p) for p in sorted(pcrs))},
                      separators=(",", ":"), sort_keys=True)


# --- the device's copy of its recovery key ----------------------------------------------------------------------

def _ensure_private_dir(root) -> None:
    for path, mode in ((STATE_DIR, 0o755), (PRIVATE_DIR, 0o700)):
        target = root(path)
        if not os.path.isdir(target):
            os.makedirs(target, mode=mode, exist_ok=True)
        st = os.lstat(target)
        if not stat.S_ISDIR(st.st_mode):
            raise SysopsError("FAILED", f"{path} is not a directory.")
        os.chmod(target, mode)


def load_local_key(root, volume: Volume) -> dict | None:
    """The stored recovery key record for this volume, or None (missing, damaged, other volume, unsafe file)."""
    path = root(KEY_FILE)
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077 or st.st_uid not in (0, os.geteuid()):
        return None
    try:
        doc = json.loads(root.read(KEY_FILE, 4096) or "")
    except ValueError:
        return None
    if not isinstance(doc, dict) or doc.get("schema") != KEY_SCHEMA or doc.get("volume_uuid") != volume.uuid:
        return None
    if not recoverykey.is_valid(doc.get("recovery_key")) or \
            not recoverykey.KEY_ID_RE.fullmatch(str(doc.get("key_id", ""))):
        return None
    return doc


def save_local_key(root, volume: Volume, key: str, key_id: str, created_at: str) -> None:
    _ensure_private_dir(root)
    record = {"schema": KEY_SCHEMA, "volume_uuid": volume.uuid, "key_id": key_id, "created_at": created_at,
              "recovery_key": key}
    root.write_file(KEY_FILE, json.dumps(record, sort_keys=True) + "\n", 0o600)


# --- commands ---------------------------------------------------------------------------------------------------

def read_metadata(ctx: Context, volume: Volume) -> dict:
    result = ctx.runner.run(argv("cryptsetup", "luksDump", "--dump-json-metadata", volume.device),
                            timeout=DUMP_TIMEOUT)
    if result.code != 0:
        raise SysopsError("FAILED", f"The encrypted volume {volume.device} could not be read.",
                          {"detail": " ".join(result.stderr.split())[:300]})
    try:
        doc = json.loads(result.stdout)
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or not isinstance(doc.get("keyslots"), dict):
        raise SysopsError("FAILED", f"{volume.device} is not a LUKS2 volume.")
    return doc


def opens(ctx: Context, volume: Volume, key: bytes, slot: int | None = None) -> bool:
    """Whether key unlocks the volume (or that keyslot): cryptsetup checks it against the keyslots, no mapping."""
    args = ["open", "--test-passphrase"]
    if slot is not None:
        args.append(f"--key-slot={slot}")
    args += ["--key-file=-", volume.device]
    return ctx.runner.run(argv("cryptsetup", *args), timeout=TEST_TIMEOUT, secret=key).code == 0


def tpm_unseal(ctx: Context, volume: Volume, slot: int) -> str:
    """'ok' when the TPM releases the key of a TPM keyslot and that key opens the slot; 'refused' when the TPM
    says no (PCRs changed, other TPM); 'error' otherwise. The key itself never leaves this function."""
    result = ctx.runner.run(argv("clevis", "luks", "pass", "-d", volume.device, "-s", str(slot)), timeout=TPM_TIMEOUT)
    if result.code != 0 or not result.stdout:
        text = result.stderr.lower()
        # TPM_RC_POLICY_FAIL (0x99d with a policy session): the PCRs no longer have the sealed values.
        return "refused" if ("policy check failed" in text or "0x99d" in text) else "error"
    key = result.stdout.encode("utf-8")
    return "ok" if opens(ctx, volume, key, slot) else "error"


def add_recovery_key(ctx: Context, volume: Volume, existing: bytes) -> dict:
    """A new recovery key in a new keyslot with its token, verified. Returns {key, key_id, slot, token, created}."""
    metadata = read_metadata(ctx, volume)
    slot = parse_protectors(metadata).free_slot()
    token = free_token(metadata)
    key, key_id, created = recoverykey.generate(), recoverykey.new_key_id(), stamp()
    added = ctx.runner.run(argv("cryptsetup", "luksAddKey", "--batch-mode", *FAST_PBKDF, f"--key-slot={slot}",
                                "--key-file=-", volume.device, KEY_FD_TOKEN),
                           timeout=CHANGE_TIMEOUT, secret=existing, keys=(key.encode("ascii"),))
    if added.code != 0:
        raise SysopsError("FAILED", "The recovery key could not be added to the disk.",
                          {"detail": " ".join(added.stderr.split())[:300]})
    doc = {"type": TOKEN_TYPE, "keyslots": [str(slot)], "key_id": key_id, "created": created}
    imported = ctx.runner.run(argv("cryptsetup", "token", "import", "--json-file=-", f"--token-id={token}",
                                   volume.device),
                              timeout=CHANGE_TIMEOUT, secret=json.dumps(doc, sort_keys=True).encode("ascii"))
    if imported.code != 0 or not opens(ctx, volume, key.encode("ascii"), slot):
        kill_slot(ctx, volume, slot, existing)
        raise SysopsError("FAILED", "The new recovery key could not be verified; the disk is unchanged.")
    return {"key": key, "key_id": key_id, "slot": slot, "token": token, "created": created}


def kill_slot(ctx: Context, volume: Volume, slot: int, remaining: bytes) -> bool:
    """Remove a keyslot; cryptsetup first checks that ``remaining`` opens one of the others."""
    result = ctx.runner.run(argv("cryptsetup", "luksKillSlot", "--key-file=-", volume.device, str(slot)),
                            timeout=CHANGE_TIMEOUT, secret=remaining)
    return result.code == 0


def remove_token(ctx: Context, volume: Volume, token: int) -> bool:
    result = ctx.runner.run(argv("cryptsetup", "token", "remove", f"--token-id={token}", volume.device),
                            timeout=CHANGE_TIMEOUT)
    return result.code == 0


def bind_tpm(ctx: Context, volume: Volume, existing: bytes, pcrs) -> int:
    """A new TPM keyslot sealed to the current values of ``pcrs``; returns the slot once the TPM unsealed it."""
    before = parse_protectors(read_metadata(ctx, volume))
    result = ctx.runner.run(argv("clevis", "luks", "bind", "-y", "-k", "-", "-d", volume.device, "tpm2",
                                 clevis_config(pcrs)), timeout=TPM_TIMEOUT, secret=existing)
    after = parse_protectors(read_metadata(ctx, volume))
    new = [t for t in after.tpm if t["slot"] not in {b["slot"] for b in before.tpm}]
    if result.code != 0 or len(new) != 1:
        detail = " ".join(result.stderr.split())[:300]
        reason = "tpm-unavailable" if "tpm" in detail.lower() and "device" in detail.lower() else "bind-failed"
        raise SysopsError("FAILED", "The TPM protector could not be added.", {"detail": detail, "reason": reason})
    slot = new[0]["slot"]
    check = tpm_unseal(ctx, volume, slot)
    if check != "ok":
        unbind_tpm(ctx, volume, slot)
        raise SysopsError("FAILED", "The TPM did not release the key it was just given; the disk is unchanged.",
                          {"tpm": check})
    return slot


def unbind_tpm(ctx: Context, volume: Volume, slot: int) -> bool:
    result = ctx.runner.run(argv("clevis", "luks", "unbind", "-d", volume.device, "-s", str(slot), "-f"),
                            timeout=TPM_TIMEOUT)
    return result.code == 0


# --- state for unprivileged readers -------------------------------------------------------------------------------

def read_unlock_record(root) -> dict:
    """What the initramfs recorded about this boot's unlock (boswas-security's local-top script)."""
    values = conffile.parse(root.read(UNLOCK_RECORD, 4096)) if root.is_file(UNLOCK_RECORD) else {}
    tpm = values.get("TPM")
    return {"tpm": tpm if tpm in ("unlocked", "refused", "error", "absent", "none") else None,
            "mapping": values.get("MAPPING") if MAPPING_RE.fullmatch(values.get("MAPPING", "")) else None,
            "at": values.get("AT") if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", values.get("AT", "")) else None}


def describe(root, volume: Volume | None, protectors: Protectors | None, *, tpm_check: str | None = None,
             now: float | None = None) -> dict:
    """The public state document (no secrets)."""
    tpm = tpm_info(root)
    doc: dict = {"schema": STATE_SCHEMA, "updated_at": stamp(now), "encrypted": volume is not None,
                 "tpm": tpm, "policy": load_policy(root), "last_boot": read_unlock_record(root),
                 "provisioning": "pending" if root.is_file(PROVISION_FILE) else "none"}
    if volume is None:
        doc.update(volume=None, protectors=None, local_copy=False)
        return doc
    doc["volume"] = {"uuid": volume.uuid, "device": volume.device, "mapping": volume.mapping,
                     "luks_version": volume.version}
    record = load_local_key(root, volume)
    if protectors is None:
        doc.update(protectors=None, local_copy=record is not None)
        return doc
    recovery = protectors.recovery
    current = next((r for r in recovery if record and r["key_id"] == record["key_id"]), None) or \
        (recovery[-1] if recovery else None)
    doc["protectors"] = {
        "tpm": [{"slot": t["slot"], "pcrs": t["pcrs"], "pcr_bank": t["pcr_bank"]} for t in protectors.tpm],
        "recovery_key": None if current is None else {
            "slot": current["slot"], "key_id": current["key_id"], "created_at": current["created_at"],
            "short_id": recoverykey.short_id(current["key_id"]) if current["key_id"] else None},
        "recovery_keys": len(recovery),
        "passphrases": len(protectors.passphrases),
        "other": len(protectors.other)}
    doc["local_copy"] = bool(record and current and record["key_id"] == current["key_id"])
    if tpm_check is not None:
        doc["tpm_check"] = {"result": tpm_check, "at": stamp(now)}
    return doc


def write_state(root, doc: dict) -> None:
    os.makedirs(root(STATE_DIR), mode=0o755, exist_ok=True)
    root.write_file(STATE_FILE, json.dumps(doc, sort_keys=True, indent=1) + "\n", 0o644)


# --- locking and key material ------------------------------------------------------------------------------------

class VolumeLock:
    """One change of protectors at a time (Control Center, the boot service, an agent-requested rotation)."""

    def __init__(self, root):
        self.path = root(LOCK_FILE)
        self.fd = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), mode=0o755, exist_ok=True)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.fd)
            self.fd = None
            raise SysopsError("LOCKED", "Another change to device encryption is running. Try again in a moment.")
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def root_volume(ctx: Context) -> Volume:
    volume = find_root_volume(ctx.root)
    if volume is None:
        raise SysopsError("UNSUPPORTED", "The system disk of this device is not encrypted with LUKS.",
                          {"reason": "not-encrypted"})
    if volume.version != 2:
        raise SysopsError("UNSUPPORTED", "The system disk uses LUKS1; TPM unlock and recovery keys need LUKS2.",
                          {"reason": "luks1"})
    return volume


def typed_key(ctx: Context) -> bytes | None:
    """The passphrase or recovery key on standard input (--key-on-stdin); a recovery key in its dashed form."""
    secret = ctx.secret() if callable(ctx.secret) else None
    if not secret:
        return None
    try:
        text = secret.decode("utf-8")
    except UnicodeDecodeError:
        return secret
    normal = recoverykey.normalize(text)
    return normal.encode("ascii") if normal else secret


def existing_key(ctx: Context, volume: Volume, key_on_stdin: bool) -> tuple[bytes, dict | None]:
    """(a key that opens the volume, the local recovery key record when that is the key)."""
    record = load_local_key(ctx.root, volume)
    if key_on_stdin:
        typed = typed_key(ctx)
        if typed is None:
            raise SysopsError("INVALID_ARGUMENT", "Type the disk's passphrase or recovery key.",
                              {"reason": "key-required"})
        if not opens(ctx, volume, typed):
            raise SysopsError("NOT_ALLOWED", MSG_KEY_WRONG, {"reason": "key-wrong"})
        return typed, None
    if record is not None:
        key = record["recovery_key"].encode("ascii")
        if opens(ctx, volume, key):
            return key, record
    raise SysopsError("NOT_ALLOWED", MSG_KEY_REQUIRED, {"reason": "key-required"})


def _options(args: list[str], allowed: set[str]) -> set[str]:
    seen = set()
    for arg in args:
        if arg not in allowed or arg in seen:
            raise SysopsError("INVALID_ARGUMENT", f"Unknown or repeated option {str(arg)[:40]!r}.",
                              {"options": sorted(allowed)})
        seen.add(arg)
    return seen


# --- the steps the operations and the boot service share ----------------------------------------------------------

def ensure_recovery_key(ctx: Context, volume: Volume, existing: bytes) -> tuple[dict, bool]:
    """(the current recovery key record, whether it was created now). An existing recovery keyslot without a
    usable local copy is kept (its key is with the user or in escrow) and nothing new is created."""
    protectors = parse_protectors(read_metadata(ctx, volume))
    record = load_local_key(ctx.root, volume)
    if protectors.recovery:
        current = next((r for r in protectors.recovery if record and r["key_id"] == record["key_id"]),
                       protectors.recovery[-1])
        return {"key_id": current["key_id"], "slot": current["slot"], "created_at": current["created_at"]}, False
    new = add_recovery_key(ctx, volume, existing)
    try:
        save_local_key(ctx.root, volume, new["key"], new["key_id"], new["created"])
    except OSError:
        # Without a copy nobody could show the key: take it out again, the disk stays as it was.
        remove_token(ctx, volume, new["token"])
        kill_slot(ctx, volume, new["slot"], existing)
        raise SysopsError("FAILED", "The recovery key could not be stored; the disk is unchanged.")
    return {"key_id": new["key_id"], "slot": new["slot"], "created_at": new["created"]}, True


def ensure_tpm(ctx: Context, volume: Volume, existing: bytes, pcrs) -> tuple[int, bool]:
    """(the TPM keyslot sealed to ``pcrs``, whether it is new). An existing protector for the same PCRs that the
    TPM still opens is kept; one for other PCRs, or one the TPM refuses, is replaced (new first)."""
    protectors = parse_protectors(read_metadata(ctx, volume))
    wanted = sorted(pcrs)
    for t in protectors.tpm:
        if t["pcrs"] == wanted and t["pcr_bank"] == PCR_BANK and tpm_unseal(ctx, volume, t["slot"]) == "ok":
            for other in protectors.tpm:
                if other["slot"] != t["slot"]:
                    unbind_tpm(ctx, volume, other["slot"])
            return t["slot"], False
    slot = bind_tpm(ctx, volume, existing, wanted)
    for old in protectors.tpm:
        unbind_tpm(ctx, volume, old["slot"])
    return slot, True


def remove_passphrases(ctx: Context, volume: Volume, recovery_key: bytes) -> int:
    """Remove the keyslots no token refers to (passphrases), once the recovery key and a TPM protector work."""
    protectors = parse_protectors(read_metadata(ctx, volume))
    if not protectors.tpm or not protectors.recovery or not opens(ctx, volume, recovery_key):
        return 0
    removed = 0
    for slot in protectors.passphrases:
        if kill_slot(ctx, volume, slot, recovery_key):
            removed += 1
    return removed


def rotate(ctx: Context, volume: Volume, existing: bytes) -> dict:
    """A new recovery key replaces the current one(s); the new one is stored before the old ones are removed."""
    old = parse_protectors(read_metadata(ctx, volume)).recovery
    new = add_recovery_key(ctx, volume, existing)
    try:
        save_local_key(ctx.root, volume, new["key"], new["key_id"], new["created"])
    except OSError:
        remove_token(ctx, volume, new["token"])
        kill_slot(ctx, volume, new["slot"], existing)
        raise SysopsError("FAILED", "The new recovery key could not be stored; the old one still works.")
    new_key = new["key"].encode("ascii")
    for item in old:
        kill_slot(ctx, volume, item["slot"], new_key)
        remove_token(ctx, volume, item["token"])
    previous = [o["key_id"] for o in old if o["key_id"]]
    return {"key_id": new["key_id"], "short_id": recoverykey.short_id(new["key_id"]), "slot": new["slot"],
            "created_at": new["created"], "previous_key_ids": previous}


def refresh_state(ctx: Context, volume: Volume | None = None, tpm_check: str | None = None) -> dict:
    volume = volume if volume is not None else find_root_volume(ctx.root)
    protectors = None
    if volume is not None and volume.version == 2:
        try:
            protectors = parse_protectors(read_metadata(ctx, volume))
        except SysopsError:
            protectors = None
    doc = describe(ctx.root, volume, protectors, tpm_check=tpm_check)
    try:
        write_state(ctx.root, doc)
    except OSError:
        pass
    return doc


# --- operations ----------------------------------------------------------------------------------------------------

def status(ctx: Context, args: list[str]) -> tuple[str, dict]:
    options = _options(args, {"--check-tpm"})
    volume = find_root_volume(ctx.root)
    check = None
    if volume is not None and volume.version == 2 and "--check-tpm" in options:
        protectors = parse_protectors(read_metadata(ctx, volume))
        if not protectors.tpm:
            check = "no-protector"
        elif not tpm_info(ctx.root)["device"]:
            check = "no-tpm"
        else:
            results = [tpm_unseal(ctx, volume, t["slot"]) for t in protectors.tpm]
            check = "ok" if "ok" in results else ("refused" if "refused" in results else "error")
    doc = refresh_state(ctx, volume, check)
    if volume is None:
        return "The system disk is not encrypted.", doc
    tpm = (doc.get("protectors") or {}).get("tpm")
    return ("The system disk is encrypted and unlocked by the TPM." if tpm else
            "The system disk is encrypted; the TPM does not unlock it."), doc


def enroll(ctx: Context, args: list[str]) -> tuple[str, dict]:
    options = _options(args, {"--remove-passphrase", "--key-on-stdin"})
    volume = root_volume(ctx)
    tpm = tpm_info(ctx.root)
    if tpm["version"] != "2.0" or not tpm["device"]:
        raise SysopsError("UNSUPPORTED", "This device has no TPM 2.0 that the system can use.",
                          {"reason": "no-tpm"})
    policy = load_policy(ctx.root)
    with VolumeLock(ctx.root):
        existing, _record = existing_key(ctx, volume, "--key-on-stdin" in options)
        ctx.emit.progress("init", 10, "Adding the recovery key")
        recovery, created = ensure_recovery_key(ctx, volume, existing)
        ctx.emit.progress("init", 50, "Sealing the disk key to the TPM")
        slot, _new = ensure_tpm(ctx, volume, existing, policy["pcrs"])
        removed = 0
        if "--remove-passphrase" in options:
            record = load_local_key(ctx.root, volume)
            if record is None:
                raise SysopsError("FAILED", "TPM unlock is on, but the passphrase was kept: the device has no "
                                            "stored copy of the recovery key to check first.",
                                  {"tpm_slot": slot, "key_id": recovery["key_id"]})
            removed = remove_passphrases(ctx, volume, record["recovery_key"].encode("ascii"))
        doc = refresh_state(ctx, volume, "ok")
    message = "The TPM now unlocks this device's disk."
    if created:
        message += " A new recovery key was created: back it up now."
    return message, {"key_id": recovery["key_id"], "short_id": recoverykey.short_id(recovery["key_id"])
                     if recovery["key_id"] else None, "recovery_key_created": created, "tpm_slot": slot,
                     "pcrs": policy["pcrs"], "passphrases_removed": removed, "state": doc}


def reseal(ctx: Context, args: list[str]) -> tuple[str, dict]:
    options = _options(args, {"--key-on-stdin"})
    volume = root_volume(ctx)
    tpm = tpm_info(ctx.root)
    if tpm["version"] != "2.0" or not tpm["device"]:
        raise SysopsError("UNSUPPORTED", "This device has no TPM 2.0 that the system can use.",
                          {"reason": "no-tpm"})
    policy = load_policy(ctx.root)
    with VolumeLock(ctx.root):
        existing, _record = existing_key(ctx, volume, "--key-on-stdin" in options)
        old = parse_protectors(read_metadata(ctx, volume)).tpm
        slot = bind_tpm(ctx, volume, existing, policy["pcrs"])
        for item in old:
            unbind_tpm(ctx, volume, item["slot"])
        doc = refresh_state(ctx, volume, "ok")
    return ("The TPM protector was sealed again to the current Secure Boot state; the next start needs no "
            "recovery key."), {"tpm_slot": slot, "pcrs": policy["pcrs"], "replaced": len(old), "state": doc}


def rotate_key(ctx: Context, args: list[str]) -> tuple[str, dict]:
    options = _options(args, {"--key-on-stdin"})
    volume = root_volume(ctx)
    with VolumeLock(ctx.root):
        existing, _record = existing_key(ctx, volume, "--key-on-stdin" in options)
        result = rotate(ctx, volume, existing)
        result["state"] = refresh_state(ctx, volume)
    return (f"A new recovery key (ID {result['short_id']}) replaced the old one. Back it up; the old key no "
            "longer unlocks the disk."), result


def show_key(ctx: Context, args: list[str]) -> tuple[str, dict]:
    _options(args, set())
    volume = root_volume(ctx)
    record = load_local_key(ctx.root, volume)
    if record is None:
        raise SysopsError("NOT_FOUND", "This device has no stored copy of its recovery key. Create a new one "
                                       "(Rotate) to back it up.", {"reason": "no-local-copy"})
    protectors = parse_protectors(read_metadata(ctx, volume))
    if record["key_id"] not in {r["key_id"] for r in protectors.recovery} or \
            not opens(ctx, volume, record["recovery_key"].encode("ascii")):
        raise SysopsError("NOT_FOUND", "The stored recovery key no longer unlocks the disk. Create a new one "
                                       "(Rotate).", {"reason": "stale-local-copy"})
    return "The recovery key of this device's disk.", {
        "key_id": record["key_id"], "short_id": recoverykey.short_id(record["key_id"]),
        "volume_uuid": volume.uuid, "created_at": record["created_at"], "recovery_key": record["recovery_key"]}
