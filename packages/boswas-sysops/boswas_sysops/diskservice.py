"""/usr/libexec/boswas/disk-encryption: device encryption steps that run as root without a person (no pkexec).

    disk-encryption boot              boswas-disk-encryption.service, every boot: finishes the set-up the
                                      installer began (PROVISION_FILE: seal a TPM protector to this boot's
                                      Secure Boot state with the stored recovery key, then remove the
                                      installer's passphrase when the policy says so), and writes the state
                                      file with what the initramfs recorded about this boot's unlock
    disk-encryption rotate-requested  boswas-recovery-key-rotate.service, started by the device agent after
                                      the Control Plane said an administrator retrieved the escrowed key:
                                      rotates the recovery key named in the agent's request, if it is still
                                      the current one
    disk-encryption installer-setup   the installer (preseed late_command, in the installed system): the
                                      passphrase the person typed during partitioning is the first line of
                                      standard input; adds the recovery key and its stored copy and leaves
                                      PROVISION_FILE for the first boot. Prints the key's ID, never the key

The installer seals nothing to the TPM itself: the installer's own boot (from the installation medium)
measures other values into the PCRs than the installed system's boots. The first boot is unlocked with
the installer's passphrase once; from the second boot on the TPM unlocks the disk.

Results go to standard output as the same JSON Lines as boswas-sysops (the journal for the units), and
each run is a line in /var/log/boswas/sysops.log.
"""

from __future__ import annotations

import json
import os
import stat
import sys

from . import audit, disk, recoverykey
from .context import CancelRequest, Context, stdin_secret
from .protocol import EXIT_CODES, Emitter, SysopsError
from .rootfs import Root
from .runner import SAFE_ENV, Runner

ROTATION_REQUEST = "/var/lib/boswas/agent/recovery-key-rotation.json"
ROTATION_SCHEMA = "boswas-recovery-key-rotation-request/1"
MAX_PROVISION_ATTEMPTS = 3


def _provision_attempts(root) -> int:
    text = (root.read(disk.PROVISION_FILE, 256) or "").strip()
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key == "ATTEMPTS" and value.isdigit():
            return int(value)
    return 0


def provision(ctx: Context, volume: disk.Volume) -> dict:
    """The first boot's half of the installation: TPM protector, then the installer passphrase goes."""
    root = ctx.root
    policy = disk.load_policy(root)
    tpm = disk.tpm_info(root)
    record = disk.load_local_key(root, volume)
    outcome: dict = {"tpm": "skipped", "passphrases_removed": 0}
    if record is None:
        root.remove_file(disk.PROVISION_FILE)
        outcome["tpm"] = "no-recovery-key"
        return outcome
    key = record["recovery_key"].encode("ascii")
    if policy["tpm_protector"] == "off" or tpm["version"] != "2.0" or not tpm["device"]:
        # Without a TPM the installer's passphrase stays the way to start the device.
        root.remove_file(disk.PROVISION_FILE)
        outcome["tpm"] = "off" if policy["tpm_protector"] == "off" else "no-tpm"
        return outcome
    attempts = _provision_attempts(root) + 1
    try:
        slot, _new = disk.ensure_tpm(ctx, volume, key, policy["pcrs"])
    except SysopsError as exc:
        if attempts >= MAX_PROVISION_ATTEMPTS:
            root.remove_file(disk.PROVISION_FILE)
            outcome["tpm"] = "failed"
        else:
            root.write_file(disk.PROVISION_FILE, f"ATTEMPTS={attempts}\n", 0o600)
            outcome["tpm"] = "retry"
        outcome["error"] = exc.message
        return outcome
    outcome.update(tpm="sealed", tpm_slot=slot, pcrs=policy["pcrs"])
    if policy["installer_passphrase"] == "remove":
        outcome["passphrases_removed"] = disk.remove_passphrases(ctx, volume, key)
    root.remove_file(disk.PROVISION_FILE)
    return outcome


def boot(ctx: Context, _args: list[str]) -> tuple[str, dict]:
    volume = disk.find_root_volume(ctx.root)
    result: dict = {}
    if volume is not None and volume.version == 2 and ctx.root.is_file(disk.PROVISION_FILE):
        with disk.VolumeLock(ctx.root):
            result["provisioning"] = provision(ctx, volume)
    result["state"] = disk.refresh_state(ctx, volume)
    return "Device encryption state recorded.", result


def _rotation_request(root) -> dict | None:
    path = root(ROTATION_REQUEST)
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_uid not in (0, os.geteuid()) or st.st_mode & 0o022:
        return None
    try:
        doc = json.loads(root.read(ROTATION_REQUEST, 4096) or "")
    except ValueError:
        return None
    if not isinstance(doc, dict) or doc.get("schema") != ROTATION_SCHEMA or \
            not recoverykey.KEY_ID_RE.fullmatch(str(doc.get("key_id", ""))):
        return None
    return doc


def rotate_requested(ctx: Context, _args: list[str]) -> tuple[str, dict]:
    request = _rotation_request(ctx.root)
    if request is None:
        raise SysopsError("NOT_FOUND", "No valid rotation request from the device agent.")
    volume = disk.root_volume(ctx)
    current = disk.parse_protectors(disk.read_metadata(ctx, volume)).recovery
    if request["key_id"] not in {r["key_id"] for r in current}:
        return "The requested recovery key was already replaced.", {"rotated": False,
                                                                    "state": disk.refresh_state(ctx, volume)}
    with disk.VolumeLock(ctx.root):
        key, _record = disk.existing_key(ctx, volume, False)
        result = disk.rotate(ctx, volume, key)
        result["state"] = disk.refresh_state(ctx, volume)
    result["rotated"] = True
    return f"Recovery key {recoverykey.short_id(request['key_id'])} was replaced by {result['short_id']}.", result


def installer_setup(ctx: Context, _args: list[str]) -> tuple[str, dict]:
    volume = disk.root_volume(ctx)
    passphrase = ctx.secret() if callable(ctx.secret) else None
    if not passphrase:
        raise SysopsError("INVALID_ARGUMENT", "The installer's disk passphrase is expected on standard input.")
    if not disk.opens(ctx, volume, passphrase):
        raise SysopsError("NOT_ALLOWED", disk.MSG_KEY_WRONG, {"reason": "key-wrong"})
    with disk.VolumeLock(ctx.root):
        recovery, created = disk.ensure_recovery_key(ctx, volume, passphrase)
        ctx.root.write_file(disk.PROVISION_FILE, "ATTEMPTS=0\n", 0o600)
        state = disk.refresh_state(ctx, volume)
    return "The recovery key was added; the TPM protector follows at the first start.", {
        "key_id": recovery["key_id"], "short_id": recoverykey.short_id(recovery["key_id"]),
        "created": created, "state": state}


COMMANDS = {"boot": boot, "rotate-requested": rotate_requested, "installer-setup": installer_setup}


def main(argv: list[str] | None = None, *, ctx: Context | None = None, euid: int | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    euid = os.geteuid() if euid is None else euid
    emitter = ctx.emit if ctx is not None else Emitter(sys.stdout)
    if euid != 0:
        emitter.result(False, "INVALID_ARGUMENT", "disk-encryption runs only as root (systemd or the installer).")
        return EXIT_CODES["INVALID_ARGUMENT"]
    if ctx is None:
        os.environ.clear()
        os.environ.update(SAFE_ENV)
        os.umask(0o022)
        ctx = Context(Root("/"), Runner(), emitter, CancelRequest(), 0, os.uname().release,
                      secret=stdin_secret(sys.stdin.buffer))
    name = argv[0] if argv else ""
    if name not in COMMANDS or len(argv) != 1:
        emitter.result(False, "INVALID_ARGUMENT", "Usage: disk-encryption boot|rotate-requested|installer-setup",
                       {"commands": sorted(COMMANDS)})
        return EXIT_CODES["INVALID_ARGUMENT"]
    emitter.start(f"disk-encryption-{name}", False)
    code = "FAILED"
    try:
        message, data = COMMANDS[name](ctx, [])
        code = "OK"
        emitter.result(True, "OK", message, data)
    except SysopsError as exc:
        code = exc.code
        emitter.result(False, exc.code, exc.message, exc.data)
    except Exception as exc:          # never a traceback with key material in it on the journal
        emitter.result(False, "FAILED", f"Unexpected error in disk-encryption ({type(exc).__name__}).")
    finally:
        audit.record(ctx.root, 0, f"disk-encryption-{name}", [], code)
    return EXIT_CODES[code]
