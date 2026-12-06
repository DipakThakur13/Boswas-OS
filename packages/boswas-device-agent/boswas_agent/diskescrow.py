"""The device agent's part of disk recovery key escrow (escrow.py has the format and the cryptography).

At every synchronisation with the Control Plane, after the heartbeat:

  1. Rotation: when the heartbeat answer names a recovery key an administrator retrieved
     (``recovery_key_rotation``) and it is still the disk's current key, the agent writes
     /var/lib/boswas/agent/recovery-key-rotation.json and starts boswas-recovery-key-rotate.service (root,
     boswas-sysops), which replaces the key. The request file goes once the disk has another key.
  2. Escrow: when the disk's current recovery key (boswas-sysops' state.json) is not yet held by this
     Control Plane, the agent reads the key from boswas-sysops' root-only record (CAP_DAC_READ_SEARCH),
     fetches the escrow public key over mutual TLS, encrypts the key to it and uploads the ciphertext.
     /var/lib/boswas/agent/recovery-key-escrow.json then says which key the Control Plane holds (no key);
     `boswas status` and Control Center read it.

Failures are retried later (an hour; six hours while the Control Plane has no escrow key) and never stop
the synchronisation. Nothing here logs a key.
"""

from __future__ import annotations

import logging
import subprocess
import time

from . import escrow, privacy
from .commands import format_time, utc_now
from .errors import ConnectivityError, ControlPlaneRejected
from .storage import read_json, remove_file, write_json

log = logging.getLogger("boswas-device-agent")

ROTATE_UNIT = "boswas-recovery-key-rotate.service"
RETRY_SECONDS = 3600
UNAVAILABLE_RETRY_SECONDS = 6 * 3600


class RecoveryKeyEscrow:
    def __init__(self, paths, *, run=subprocess.run, clock=time.time, is_root: bool = True):
        self.paths, self._run, self.clock, self.is_root = paths, run, clock, is_root
        self.next_attempt = 0.0

    # --- state ------------------------------------------------------------------------------------
    def state(self) -> dict | None:
        doc = read_json(self.paths.escrow_state)
        return doc if isinstance(doc, dict) and doc.get("schema") == escrow.STATE_SCHEMA else None

    def _save(self, **fields) -> dict:
        doc = {"schema": escrow.STATE_SCHEMA, "updated_at": format_time(utc_now()), **fields}
        write_json(self.paths.escrow_state, doc, 0o644)
        return doc

    def summary(self) -> dict | None:
        state = self.state()
        if state is None:
            return None
        return {k: state.get(k) for k in ("state", "key_id", "escrowed_at", "control_plane")}

    def forget(self) -> None:
        """The device left its Control Plane: it holds nothing of this device any more."""
        remove_file(self.paths.escrow_state)
        remove_file(self.paths.rotation_request)

    # --- rotation -----------------------------------------------------------------------------------
    def _request_rotation(self, key_id: str) -> None:
        current = read_json(self.paths.rotation_request)
        if isinstance(current, dict) and current.get("key_id") == key_id:
            return
        write_json(self.paths.rotation_request, {"schema": escrow.ROTATION_SCHEMA, "key_id": key_id,
                                                 "requested_at": format_time(utc_now()),
                                                 "reason": "retrieved-from-control-plane"}, 0o644)
        log.info("the Control Plane asked to replace recovery key %s", key_id[:8].upper())
        if not self.is_root:
            return
        try:
            proc = self._run(["systemctl", "start", "--no-block", ROTATE_UNIT], capture_output=True, text=True,
                             timeout=60, check=False)
            if proc.returncode != 0:
                log.warning("%s could not be started: %s", ROTATE_UNIT, (proc.stderr or "").strip()[:200])
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("%s could not be started: %s", ROTATE_UNIT, exc)

    def rotation(self, disk: dict | None, requested: str | None) -> None:
        if disk is not None and requested and requested == disk["key_id"]:
            self._request_rotation(requested)
            return
        pending = read_json(self.paths.rotation_request)
        if isinstance(pending, dict) and (disk is None or pending.get("key_id") != disk["key_id"]):
            remove_file(self.paths.rotation_request)          # done: the disk has another key now

    # --- escrow ----------------------------------------------------------------------------------------
    def step(self, client, device_id: str, control_plane: str, rotation: str | None = None) -> dict | None:
        disk = escrow.read_disk_state(self.paths.disk_state)
        self.rotation(disk, rotation)
        if disk is None:
            return None
        state = self.state()
        if state and state.get("state") == "escrowed" and state.get("key_id") == disk["key_id"] and \
                state.get("volume_uuid") == disk["volume_uuid"] and state.get("control_plane") == control_plane:
            return state
        if self.clock() < self.next_attempt:
            return state
        key = escrow.read_key_record(self.paths.recovery_key_record, disk["volume_uuid"], disk["key_id"])
        if key is None:
            # The device has no stored copy (an older installation): replacing the key in Control Center
            # creates one, which is then escrowed.
            self.next_attempt = self.clock() + RETRY_SECONDS
            return self._save(state="no-local-copy", key_id=disk["key_id"], volume_uuid=disk["volume_uuid"],
                              control_plane=control_plane)
        try:
            info = client.escrow_key()
            public_pem = escrow.check_public_key(info["public_key_pem"])
            if info.get("key_id") != escrow.key_id(public_pem) or info.get("algorithm") != escrow.ALGORITHM:
                raise escrow.EscrowError("the Control Plane's escrow key does not match its ID",
                                         code="ESCROW_KEY_INVALID")
            document = escrow.document(device_id, disk["volume_uuid"], disk["key_id"], disk["created_at"], key,
                                       public_pem)
        except ControlPlaneRejected as exc:
            if exc.status == 404:
                self.next_attempt = self.clock() + UNAVAILABLE_RETRY_SECONDS
                return self._save(state="unavailable", key_id=disk["key_id"], volume_uuid=disk["volume_uuid"],
                                  control_plane=control_plane)
            raise
        finally:
            key = None
        privacy.check(document)
        try:
            result = client.escrow_recovery_key(document)
        except (ConnectivityError, ControlPlaneRejected):
            self.next_attempt = self.clock() + RETRY_SECONDS
            raise
        self.next_attempt = 0.0
        log.info("recovery key %s escrowed with the Control Plane", disk["key_id"][:8].upper())
        return self._save(state="escrowed", key_id=disk["key_id"], volume_uuid=disk["volume_uuid"],
                          escrow_key_id=document["escrow_key_id"], escrowed_at=result["escrowed_at"],
                          control_plane=control_plane)
