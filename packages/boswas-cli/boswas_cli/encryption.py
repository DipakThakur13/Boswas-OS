"""Device encryption, the TPM and Secure Boot, as `boswas status` reports them.

What the checks read (all world-readable, none of it secret):

  /var/lib/boswas/disk/state.json         boswas-sysops, written as root at every boot and after every change:
                                          the protectors of the encrypted system disk (TPM with its PCRs,
                                          the recovery key's ID, passphrases), the policy, and what the
                                          initramfs recorded about the last unlock
  /var/lib/boswas/agent/recovery-key-escrow.json
                                          the device agent: which recovery key the Control Plane holds
  /var/lib/boswas/agent/managed-security.conf
                                          the device agent, from the signed Control Plane policy:
                                          REQUIRE_SECURE_BOOT="yes" makes the Secure Boot check fail
                                          (not warn) on an installed system with Secure Boot off

Each file is used only when root owns it and nobody else may write it (a test root may own it too).

  tpm              PASS  a TPM 2.0 unlocks the system disk (a TPM protector)
                   WARN  a TPM 2.0 that is not used for the disk, a protector the TPM refused at the last
                         start, or no TPM 2.0 at all
  disk-encryption  PASS  the root file system is on LUKS2; the detail names the protectors and where the
                         recovery key is escrowed
                   WARN  LUKS1, no recovery key, or a managed device whose recovery key is not escrowed
                   FAIL  not encrypted
  secure-boot      PASS  enabled; WARN off (FAIL when a signed policy requires it on an installed system)

Unmanaged devices keep Secure Boot at WARN: a device someone set up themselves may run a kernel or module
they signed with no key enrolled, and a failing posture check would only tell them what they chose.
"""

from __future__ import annotations

import json
import os
import re
import stat

from . import system

DISK_STATE = "/var/lib/boswas/disk/state.json"
ESCROW_STATE = "/var/lib/boswas/agent/recovery-key-escrow.json"
MANAGED_SECURITY = "/var/lib/boswas/agent/managed-security.conf"
AGENT_STATUS = "/var/lib/boswas/agent/status.json"
STATE_SCHEMA = "boswas-disk-encryption-state/1"
ESCROW_SCHEMA = "boswas-recovery-key-escrow-state/1"
_KEY_ID = re.compile(r"^[0-9a-f]{32}$")
_DM_HEX = re.compile(r"^CRYPT-LUKS2-([0-9a-f]{32})-")
SETTINGS = "Settings > Privacy & security > Device encryption"


def trusted(path: str) -> bool:
    """A regular file owned by root (or by the test's user) that nobody else may write."""
    try:
        st = system.sysroot_path(path).lstat()
    except OSError:
        return False
    owners = {0} | ({os.geteuid()} if "BOSWAS_SYSROOT" in os.environ else set())
    return stat.S_ISREG(st.st_mode) and st.st_uid in owners and not st.st_mode & 0o022


def _json(path: str, schema: str) -> dict | None:
    if not trusted(path):
        return None
    try:
        doc = json.loads(system.read_text(path) or "")
    except ValueError:
        return None
    return doc if isinstance(doc, dict) and doc.get("schema") == schema else None


def disk_state(root_dm_uuid: str | None = None) -> dict | None:
    """The disk encryption state, if it describes the volume '/' is on (when that is known)."""
    doc = _json(DISK_STATE, STATE_SCHEMA)
    if doc is None:
        return None
    m = _DM_HEX.match(root_dm_uuid or "")
    volume = doc.get("volume") if isinstance(doc.get("volume"), dict) else {}
    if m and isinstance(volume.get("uuid"), str) and volume["uuid"].replace("-", "") != m.group(1):
        return None                      # written for another disk: stale
    return doc


def escrow_state() -> dict | None:
    return _json(ESCROW_STATE, ESCROW_SCHEMA)


def secure_boot_required() -> bool:
    if not trusted(MANAGED_SECURITY):
        return False
    return system.load_env(MANAGED_SECURITY).get("REQUIRE_SECURE_BOOT") == "yes"


def managed() -> bool:
    try:
        doc = json.loads(system.read_text(AGENT_STATUS) or "")
    except ValueError:
        return False
    return isinstance(doc, dict) and doc.get("enrollment") == "enrolled"


def _protectors(state: dict | None) -> dict:
    found = state.get("protectors") if state else None
    return found if isinstance(found, dict) else {}


def _pcrs(protector: dict) -> str:
    pcrs = protector.get("pcrs") if isinstance(protector, dict) else None
    if not isinstance(pcrs, list) or not all(isinstance(p, int) for p in pcrs):
        return "PCR ?"
    return "PCR " + ", ".join(str(p) for p in pcrs)


def recovery_key(state: dict | None) -> dict | None:
    key = _protectors(state).get("recovery_key")
    if isinstance(key, dict) and isinstance(key.get("key_id"), str) and _KEY_ID.fullmatch(key["key_id"]):
        return key
    return None


def escrowed(state: dict | None) -> dict | None:
    """The escrow record of the current recovery key, if the Control Plane holds it."""
    key, escrow = recovery_key(state), escrow_state()
    if key and escrow and escrow.get("key_id") == key["key_id"] and escrow.get("state") == "escrowed":
        return escrow
    return None


def tpm_check(check_type, PASS, WARN, INFO, root_dm_uuid: str | None):
    major = system.read_text("/sys/class/tpm/tpm0/tpm_version_major")
    if major and major != "2":
        return check_type("tpm", "security", "TPM", WARN, f"TPM {major}.x present; TPM 2.0 required")
    if not major:
        return check_type("tpm", "security", "TPM", WARN, "no TPM detected")
    if system.is_live_session():
        return check_type("tpm", "security", "TPM", INFO, "TPM 2.0 present (live session: nothing to unlock)",
                          scored=False)
    state = disk_state(root_dm_uuid)
    tpms = _protectors(state).get("tpm") or []
    if not tpms:
        pending = state is not None and state.get("provisioning") == "pending"
        detail = ("TPM 2.0 present; it is set up to unlock the disk at the next start" if pending else
                  f"TPM 2.0 present but not used to unlock the system disk ({SETTINGS})")
        return check_type("tpm", "security", "TPM", WARN, detail)
    last = (state.get("last_boot") or {}).get("tpm") if isinstance(state.get("last_boot"), dict) else None
    if last in ("refused", "error", "absent"):
        return check_type("tpm", "security", "TPM", WARN,
                          f"TPM protector ({_pcrs(tpms[0])}), but at the last start the TPM did not unlock the "
                          f"disk and its recovery key was needed; seal the protector again ({SETTINGS})")
    return check_type("tpm", "security", "TPM", PASS,
                      f"TPM 2.0 unlocks the system disk ({_pcrs(tpms[0])}, {tpms[0].get('pcr_bank') or 'sha256'})")


def describe_protectors(state: dict | None) -> str:
    """'TPM (PCR 7), recovery key 1A2B3C4D (escrowed 2026-12-06), 1 passphrase'"""
    p = _protectors(state)
    parts = []
    for t in p.get("tpm") or []:
        parts.append(f"TPM ({_pcrs(t)})")
    key = recovery_key(state)
    if key:
        escrow = escrowed(state)
        where = f"escrowed {str(escrow.get('escrowed_at', ''))[:10]}" if escrow else "not escrowed"
        parts.append(f"recovery key {key['key_id'][:8].upper()} ({where})")
    passphrases = p.get("passphrases")
    if isinstance(passphrases, int) and passphrases:
        parts.append(f"{passphrases} passphrase{'s' if passphrases > 1 else ''}")
    return ", ".join(parts)


def luks2_result(check_type, PASS, WARN, root_dm_uuid: str | None):
    """The disk-encryption check for a root file system on LUKS2."""
    title = "Disk encryption"
    state = disk_state(root_dm_uuid)
    if state is None or not _protectors(state):
        return check_type("disk-encryption", "security", title, PASS,
                          "root filesystem on LUKS2; protectors not recorded yet")
    detail = f"root filesystem on LUKS2; protectors: {describe_protectors(state) or 'none recorded'}"
    if recovery_key(state) is None:
        return check_type("disk-encryption", "security", title, WARN,
                          detail + f"; no recovery key: create one in {SETTINGS}")
    if managed() and escrowed(state) is None:
        return check_type("disk-encryption", "security", title, WARN,
                          detail + "; the recovery key is not escrowed to the Control Plane yet")
    return check_type("disk-encryption", "security", title, PASS, detail)


def secure_boot_check(check_type, PASS, WARN, FAIL, UNKNOWN, data: bytes | None, uefi: bool):
    title = "Secure Boot"
    required = secure_boot_required()
    enforce = required and not system.is_live_session()
    missing = FAIL if enforce else WARN
    because = "; required by the organization's policy" if required else ""
    if not uefi:
        return check_type("secure-boot", "security", title, missing,
                          "legacy BIOS boot; Boswas OS is UEFI-first" + because)
    if not data or len(data) < 5:
        return check_type("secure-boot", "security", title, FAIL if enforce else UNKNOWN,
                          "SecureBoot EFI variable not readable" + because)
    if data[4] == 1:
        return check_type("secure-boot", "security", title, PASS, "enabled" + because)
    if enforce:
        return check_type("secure-boot", "security", title, FAIL,
                          "disabled in firmware, but the organization's policy requires Secure Boot")
    return check_type("secure-boot", "security", title, WARN, "disabled in firmware (required for production)")
