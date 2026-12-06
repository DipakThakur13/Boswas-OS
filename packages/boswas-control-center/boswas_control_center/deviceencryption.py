"""Privacy & security > Device encryption: what the page and the desktop's notices know (no Qt).

Everything here reads world-readable files that root writes; nothing needs privileges:

  /var/lib/boswas/disk/state.json                  boswas-sysops: the protectors of the encrypted system disk
                                                   (TPM with its PCRs, the recovery key's ID, passphrases), the
                                                   policy, what the initramfs recorded about the last unlock
  /var/lib/boswas/agent/recovery-key-escrow.json   the device agent: which recovery key the Control Plane holds
  /var/lib/boswas/agent/recovery-key-rotation.json the Control Plane asked to replace a key it handed out
  /var/lib/boswas/agent/managed-security.conf      the signed policy: REQUIRE_SECURE_BOOT
  /var/lib/boswas/agent/status.json                whether the device is enrolled

Changes go to boswas-sysops through polkit (the page's jobs): tpm-enroll, tpm-reseal, recovery-key-rotate
(each with --key-on-stdin when the device has no stored copy of its recovery key: the passphrase or key the
administrator types goes to the helper's standard input) and recovery-key-show, which asks for an
administrator every time. The key it returns is shown once in a dialog and can be saved to a removable
drive (save_backup); it is never put on the clipboard, in a log or in a file elsewhere.
"""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass

from . import userfiles
from . import viewmodel as vm

STATE = "/var/lib/boswas/disk/state.json"
ESCROW = "/var/lib/boswas/agent/recovery-key-escrow.json"
ROTATION = "/var/lib/boswas/agent/recovery-key-rotation.json"
MANAGED = "/var/lib/boswas/agent/managed-security.conf"
AGENT_STATUS = "/var/lib/boswas/agent/status.json"
SECURE_BOOT_VAR = "/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
TPM_VERSION = "/sys/class/tpm/tpm0/tpm_version_major"
STATE_SCHEMA = "boswas-disk-encryption-state/1"
ESCROW_SCHEMA = "boswas-recovery-key-escrow-state/1"
DESKTOP_ENTRY = "/usr/share/applications/com.boswas.DeviceEncryption.desktop"
KEY_RE = re.compile(r"^[0-9]{6}(?:-[0-9]{6}){7}$")
KEY_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_TYPED = 1024
SETTINGS = "Settings > Privacy & security > Device encryption"


@dataclass(frozen=True)
class Encryption:
    known: bool = False                     # the state file was there and readable
    encrypted: bool = False
    tpm_version: str | None = None          # "2.0", "1.2" or None
    tpm_pcrs: tuple[int, ...] = ()          # empty: no TPM protector
    key_id: str = ""                        # the current recovery key's ID (32 hex), "" without one
    key_created: str = ""
    passphrases: int = 0
    local_copy: bool = False
    provisioning: bool = False              # the first boot after the installation has not sealed the TPM yet
    last_boot_tpm: str = ""                 # unlocked | refused | error | absent | "" (no TPM protector, unknown)
    escrow_state: str = ""                  # escrowed | unavailable | no-local-copy | ""
    escrowed_at: str = ""
    managed: bool = False
    rotation_requested: bool = False
    secure_boot: bool | None = None         # None: not readable or not UEFI
    secure_boot_required: bool = False
    policy_pcrs: tuple[int, ...] = (7,)

    @property
    def short_id(self) -> str:
        return self.key_id[:8].upper()

    @property
    def tpm_protector(self) -> bool:
        return bool(self.tpm_pcrs)

    @property
    def escrowed(self) -> bool:
        return self.escrow_state == "escrowed"


def _trusted(path: str) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_uid in (0, os.geteuid()) and not st.st_mode & 0o022


def _json(root: str, path: str) -> dict | None:
    full = os.path.join(root, path.lstrip("/"))
    if not _trusted(full):
        return None
    try:
        with open(full, encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _env(root: str, path: str) -> dict[str, str]:
    full = os.path.join(root, path.lstrip("/"))
    if not _trusted(full):
        return {}
    values = {}
    try:
        with open(full, encoding="utf-8") as handle:
            for line in handle:
                key, sep, value = line.strip().partition("=")
                if sep and re.fullmatch(r"[A-Z_]+", key):
                    values[key] = value.strip().strip('"')
    except OSError:
        return {}
    return values


def _pcrs(value) -> tuple[int, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(sorted(p for p in value if isinstance(p, int) and not isinstance(p, bool) and 0 <= p < 24))


def read(root: str = "/") -> Encryption:
    state = _json(root, STATE)
    out: dict = {}
    try:
        with open(os.path.join(root, TPM_VERSION.lstrip("/")), encoding="ascii") as handle:
            major = handle.read(8).strip()
        out["tpm_version"] = {"2": "2.0", "1": "1.2"}.get(major)
    except OSError:
        pass
    try:
        with open(os.path.join(root, SECURE_BOOT_VAR.lstrip("/")), "rb") as handle:
            data = handle.read(8)
        out["secure_boot"] = len(data) >= 5 and data[4] == 1
    except OSError:
        pass
    managed = _env(root, MANAGED)
    out["secure_boot_required"] = managed.get("REQUIRE_SECURE_BOOT") == "yes"
    agent = _json(root, AGENT_STATUS) or {}
    out["managed"] = agent.get("enrollment") == "enrolled"
    if state is not None and state.get("schema") == STATE_SCHEMA:
        out["known"] = True
        out["encrypted"] = state.get("encrypted") is True
        protectors = state.get("protectors") if isinstance(state.get("protectors"), dict) else {}
        tpms = [t for t in protectors.get("tpm") or [] if isinstance(t, dict)]
        out["tpm_pcrs"] = (_pcrs(tpms[0].get("pcrs")) or (7,)) if tpms else ()
        key = protectors.get("recovery_key") if isinstance(protectors.get("recovery_key"), dict) else {}
        if KEY_ID_RE.fullmatch(str(key.get("key_id", ""))):
            out["key_id"] = key["key_id"]
            out["key_created"] = str(key.get("created_at") or "")[:20]
        passphrases = protectors.get("passphrases")
        out["passphrases"] = passphrases if isinstance(passphrases, int) and not isinstance(passphrases, bool) else 0
        out["local_copy"] = state.get("local_copy") is True
        out["provisioning"] = state.get("provisioning") == "pending"
        last = state.get("last_boot") if isinstance(state.get("last_boot"), dict) else {}
        if last.get("tpm") in ("unlocked", "refused", "error", "absent"):
            out["last_boot_tpm"] = last["tpm"]
        policy = state.get("policy") if isinstance(state.get("policy"), dict) else {}
        out["policy_pcrs"] = _pcrs(policy.get("pcrs")) or (7,)
    escrow = _json(root, ESCROW)
    if escrow is not None and escrow.get("schema") == ESCROW_SCHEMA and out.get("key_id") and \
            escrow.get("key_id") == out["key_id"]:
        out["escrow_state"] = str(escrow.get("state") or "")
        out["escrowed_at"] = str(escrow.get("escrowed_at") or "")[:20]
    rotation = _json(root, ROTATION)
    out["rotation_requested"] = bool(rotation and out.get("key_id") and rotation.get("key_id") == out["key_id"])
    return Encryption(**out)


# --- what the page shows -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Row:
    state: str          # ok | problem | note
    title: str
    detail: str = ""


def _pcr_text(pcrs) -> str:
    return "PCR " + ", ".join(str(p) for p in pcrs)


def headline(enc: Encryption) -> tuple[str, str, str]:
    """(state, title, detail) of the page's first card."""
    if not enc.known:
        return ("note", "Device encryption state is not known yet",
                "It is recorded when the device starts (boswas-disk-encryption.service).")
    if not enc.encrypted:
        return ("problem", "The system disk is not encrypted",
                "Anyone with the disk can read its files. Reinstall Boswas OS with the installer's encrypted "
                "partitioning to encrypt it.")
    if enc.tpm_protector:
        return ("ok", "Device encryption is on",
                "The disk is encrypted and the TPM unlocks it when the device starts. Without the TPM, only the "
                "recovery key unlocks it.")
    return ("note", "Device encryption is on; the TPM does not unlock the disk",
            "Every start asks for the disk's passphrase." + (" Turn on TPM unlock so the device starts without it."
                                                             if enc.tpm_version == "2.0" else ""))


def rows(enc: Encryption) -> list[Row]:
    if not enc.known or not enc.encrypted:
        return []
    out = []
    if enc.tpm_protector:
        out.append(Row("ok", "TPM protector", f"The TPM 2.0 releases the disk's key while the start-up measures as "
                                              f"it did when the key was sealed ({_pcr_text(enc.tpm_pcrs)})."))
    elif enc.provisioning:
        out.append(Row("note", "TPM protector", "Set up at the next start: from then on the TPM unlocks the disk."))
    elif enc.tpm_version == "2.0":
        out.append(Row("problem", "TPM protector", "Off. The TPM 2.0 of this device could unlock the disk."))
    else:
        out.append(Row("note", "TPM protector", "This device has no TPM 2.0; the passphrase starts it."))
    if enc.key_id:
        where = (f"Escrowed with your organisation's Control Plane on {vm.one_line(enc.escrowed_at[:10], 20)}."
                 if enc.escrowed else
                 "Not escrowed yet: your organisation's Control Plane receives it at the next check-in."
                 if enc.managed else
                 "Back it up: write it down, print it or save it to a USB drive, and keep it away from the device.")
        out.append(Row("ok" if enc.escrowed or not enc.managed else "note",
                       f"Recovery key {enc.short_id}", where))
    else:
        out.append(Row("problem", "Recovery key", "None. If the TPM refuses or the passphrase is forgotten, the "
                                                  "disk cannot be unlocked: create one (Replace recovery key)."))
    if enc.passphrases:
        out.append(Row("note", "Passphrase", "A passphrase also starts the device." if enc.passphrases == 1 else
                       f"{enc.passphrases} passphrases also start the device."))
    if enc.last_boot_tpm in ("refused", "error", "absent") and enc.tpm_protector:
        out.append(Row("problem", "Last start", "The TPM did not unlock the disk and the recovery key or passphrase "
                                                "was needed. If the firmware was updated or Secure Boot changed, "
                                                "seal the TPM protector again; if not, ask your IT department."))
    if enc.rotation_requested:
        out.append(Row("note", "Replacement requested", "Your IT department retrieved this recovery key; the device "
                                                        "replaces it with a new one by itself."))
    if enc.secure_boot_required and enc.secure_boot is not True:
        out.append(Row("problem", "Secure Boot", "Off, but your organisation requires it: this device is reported "
                                                 "as non-compliant. Turn it on in the firmware settings."))
    return out


def actions(enc: Encryption) -> dict[str, bool]:
    """Which buttons the page offers."""
    on = enc.known and enc.encrypted
    return {"enroll": on and enc.tpm_version == "2.0" and not enc.tpm_protector and not enc.provisioning,
            "reseal": on and enc.tpm_version == "2.0" and enc.tpm_protector,
            "backup": on and bool(enc.key_id) and enc.local_copy,
            "rotate": on}


# --- the desktop's notices -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Notice:
    key: str
    summary: str
    body: str
    critical: bool = False


def notices(enc: Encryption) -> list[Notice]:
    out = []
    if enc.secure_boot_required and enc.secure_boot is False:
        out.append(Notice("secure-boot", "Secure Boot is off",
                          "Your organisation requires Secure Boot: this device is reported as non-compliant until "
                          "it is turned on in the firmware settings.", critical=True))
    if enc.known and enc.tpm_protector and enc.last_boot_tpm in ("refused", "error", "absent"):
        out.append(Notice("tpm-refused", "This device started with its recovery key",
                          "The TPM did not unlock the disk. If you updated the firmware or changed Secure Boot, seal "
                          f"the TPM protector again in {SETTINGS}; if not, tell your IT department."))
    return out


# --- operations ------------------------------------------------------------------------------------

def words(operation: str, *, key_on_stdin: bool = False, remove_passphrase: bool = False) -> tuple[str, ...]:
    """The sysops words of a change of the page."""
    if operation not in ("tpm-enroll", "tpm-reseal", "recovery-key-rotate"):
        raise ValueError(f"{operation} is not a change of the device encryption page")
    out = [operation]
    if remove_passphrase:
        if operation != "tpm-enroll":
            raise ValueError("only tpm-enroll removes a passphrase")
        out.append("--remove-passphrase")
    if key_on_stdin:
        out.append("--key-on-stdin")
    return tuple(out)


def typed_key_problem(text: str) -> str | None:
    if not text:
        return "Type the disk's passphrase or its recovery key."
    if "\n" in text or "\0" in text or len(text.encode("utf-8")) > MAX_TYPED:
        return "That is not a passphrase or recovery key of this disk."
    return None


def needs_key(outcome) -> bool:
    """The helper answered that it needs the passphrase or recovery key typed (no stored copy)."""
    return not outcome.ok and isinstance(outcome.data, dict) and outcome.data.get("reason") == "key-required"


def outcome_text(outcome) -> str:
    if isinstance(outcome.data, dict) and outcome.data.get("reason") == "key-wrong":
        return "That passphrase or recovery key does not unlock this device's disk. Nothing was changed."
    return outcome.message or "The change did not work. Nothing was changed."


# --- backing the key up ----------------------------------------------------------------------------

def removable_mounts(root: str = "/", user: str | None = None) -> list[tuple[str, str]]:
    """(label, path) of the removable drives mounted for this user (/media/USER/..., /run/media/USER/...)."""
    user = user or os.environ.get("USER") or ""
    if not re.fullmatch(r"[a-z_][a-z0-9_.@-]{0,63}", user):
        return []
    found = []
    try:
        with open(os.path.join(root, "proc/self/mountinfo"), encoding="utf-8", errors="replace") as handle:
            lines = handle.read(1024 * 1024).splitlines()
    except OSError:
        return []
    for line in lines:
        fields = line.split()
        if len(fields) < 10 or " - " not in line:
            continue
        mount = fields[4].replace("\\040", " ")
        source = line.split(" - ", 1)[1].split()[1]
        if not any(mount.startswith(prefix) for prefix in (f"/media/{user}/", f"/run/media/{user}/")):
            continue
        name = os.path.basename(source)
        if not source.startswith("/dev/") or not re.fullmatch(r"[a-z0-9]+", name):
            continue
        sysfs = os.path.realpath(os.path.join(root, "sys/class/block", name))
        parent = os.path.dirname(sysfs) if os.path.exists(os.path.join(sysfs, "partition")) else sysfs
        try:
            with open(os.path.join(parent, "removable"), encoding="ascii") as handle:
                removable = handle.read(4).strip() == "1"
        except OSError:
            removable = False
        if removable or "/usb" in sysfs:
            found.append((os.path.basename(mount.rstrip("/")) or mount, mount))
    return found


def backup_text(key: str, key_id: str, device: str, created: str = "") -> str:
    if not KEY_RE.fullmatch(key or "") or not KEY_ID_RE.fullmatch(key_id or ""):
        raise ValueError("not a recovery key")
    device = vm.one_line(device or "this device", 64)
    return ("Boswas OS device encryption recovery key\n\n"
            f"Device: {device}\n"
            f"Recovery key ID: {key_id[:8].upper()} (full ID {key_id})\n"
            + (f"Created: {vm.one_line(created, 20)}\n" if created else "") +
            f"\nRecovery key:\n\n    {key}\n\n"
            "The device asks for this key at start-up when its TPM does not unlock the disk (after a firmware "
            "update, a change to Secure Boot, or with the disk in another computer). Check that the ID the "
            "start-up screen shows is the one above, then type the 48 digits.\n"
            "Anyone who has this key can unlock the disk: keep it away from the device.\n")


def save_backup(directory: str, key: str, key_id: str, device: str, created: str = "") -> str:
    """Write the backup file into a removable drive's folder; refuses to replace or follow anything."""
    text = backup_text(key, key_id, device, created)
    return userfiles.save_recovery_key(directory, f"Boswas recovery key {key_id[:8].upper()}.txt", text)

