"""Escrowed disk recovery keys, like Entra ID's BitLocker keys.

A device sends its disk's recovery key encrypted to this Control Plane's escrow key
(boswas_agent/escrow.py: RSA-OAEP-SHA-256, the OAEP label binding it to device, volume and key ID).
The Control Plane stores only the ciphertext, the key's ID and the volume's UUID. The escrow key:

  DATA_DIR/keys/recovery-escrow.pub     the public key devices encrypt to (0644)
  /etc/credstore/boswas-cp.recovery-escrow-key
                                        the private key: root only. The service receives it through
                                        systemd's ImportCredential= in $CREDENTIALS_DIRECTORY, or reads
                                        ESCROW_PRIVATE_KEY_FILE without systemd. Without it, devices still
                                        escrow (encryption needs the public key only) but nobody can
                                        retrieve a key on this server: the key can be kept offline and
                                        brought to a separate host for `boswas-cp recovery-key show`.

Retrieval is for administrators only (local tokens and single sign-on alike), with a reason of at least
10 characters. Every retrieval is an audit event in the hash chain (who, when, which key, why) before the
key leaves the server, and asks the device to replace the key: the next heartbeat answer names it, the
device rotates it and escrows the new one, which supersedes the retrieved key (RECOVERY_KEY_ROTATED).
Audit events never contain a key or a ciphertext. Retrieved keys are answered with Cache-Control: no-store.

Decrypting server-side was chosen over decrypting in the administrator's browser: single sign-on
administrators would otherwise each need the escrow private key, a lost browser key would lose every
escrowed key, and the audit event could not be tied to the moment the key was released.
"""

from __future__ import annotations

import re
from pathlib import Path

from boswas_agent import escrow as fmt
from boswas_agent.models import EventType

REASON_MIN, REASON_MAX = 10, 500
SHORT_ID_RE = re.compile(r"^[0-9a-fA-F]{8}$")
KEY_ID_RE = re.compile(r"^[0-9a-f]{32}$")
CREDENTIAL = "boswas-cp.recovery-escrow-key"


class RecoveryKeys:
    def __init__(self, cp, public_path: Path, private_path: Path | None):
        self.cp = cp
        self.public_path = Path(public_path)
        self.private_path = Path(private_path) if private_path else None

    # --- the escrow key -------------------------------------------------------------------------------
    def public_key(self) -> str | None:
        try:
            return self.public_path.read_text(encoding="ascii")
        except OSError:
            return None

    def can_decrypt(self) -> bool:
        return self.private_path is not None and self.private_path.is_file()

    def escrow_key_for_device(self, device: dict) -> dict:
        from .service import ServiceError
        public = self.public_key()
        if public is None:
            raise ServiceError("ESCROW_NOT_CONFIGURED", "this Control Plane does not escrow recovery keys "
                                                        "(boswas-cp escrow init)", status=404)
        return {"algorithm": fmt.ALGORITHM, "key_id": fmt.key_id(public), "public_key_pem": public}

    # --- devices ----------------------------------------------------------------------------------
    def escrow(self, device: dict, doc: object) -> dict:
        from .service import bad, conflict
        doc = self.cp._check(doc, fmt.DOC_SCHEMA, device)
        problems = fmt.validate_document(doc)
        if problems:
            raise bad("INVALID_DOCUMENT", problems[0], problems)
        public = self.escrow_key_for_device(device)
        if doc["escrow_key_id"] != public["key_id"]:
            raise conflict("ESCROW_KEY_CHANGED", "encrypted to another escrow key; fetch the current one")
        device_id, key_id = device["device_id"], doc["key_id"]
        context = fmt.label(device_id, doc["volume_uuid"], key_id)
        if self.can_decrypt():
            # Refuse what no administrator could use later; the plaintext is dropped at once.
            try:
                plain = fmt.decrypt(fmt.ciphertext_of(doc), self.private_path, context)
            except fmt.EscrowError:
                raise bad("INVALID_CIPHERTEXT", "the ciphertext does not decrypt for this device and key") from None
            valid = fmt.RECOVERY_KEY_RE.fullmatch(plain.decode("ascii", errors="replace")) is not None
            plain = None
            if not valid:
                raise bad("INVALID_CIPHERTEXT", "the ciphertext is not a recovery key")
        now = self.cp.stamp()
        actor = f"device:{device_id}"
        with self.cp.store.transaction() as conn:
            row = conn.execute("SELECT * FROM recovery_keys WHERE device_id = ? AND key_id = ?",
                               (device_id, key_id)).fetchone()
            if row is not None and row["state"] == "superseded":
                raise conflict("KEY_SUPERSEDED", "this recovery key was replaced by a newer one")
            if row is None:
                conn.execute("INSERT INTO recovery_keys (device_id, key_id, volume_uuid, escrow_key_id, algorithm, "
                             "ciphertext, created_at, escrowed_at, state) VALUES (?,?,?,?,?,?,?,?, 'active')",
                             (device_id, key_id, doc["volume_uuid"], doc["escrow_key_id"], doc["algorithm"],
                              doc["ciphertext"], doc["created_at"], now))
            else:
                conn.execute("UPDATE recovery_keys SET volume_uuid = ?, escrow_key_id = ?, algorithm = ?, "
                             "ciphertext = ?, created_at = ?, escrowed_at = ? WHERE id = ?",
                             (doc["volume_uuid"], doc["escrow_key_id"], doc["algorithm"], doc["ciphertext"],
                              doc["created_at"], now, row["id"]))
            older = [dict(r) for r in conn.execute(
                "SELECT * FROM recovery_keys WHERE device_id = ? AND volume_uuid = ? AND key_id != ? "
                "AND state = 'active'", (device_id, doc["volume_uuid"], key_id))]
            for old in older:
                conn.execute("UPDATE recovery_keys SET state = 'superseded', superseded_at = ?, "
                             "rotation_requested_at = NULL WHERE id = ?", (now, old["id"]))
            self.cp.record(EventType.RECOVERY_KEY_ESCROWED, actor=actor, device_id=device_id,
                           detail={"key_id": key_id[:8].upper(), "volume": doc["volume_uuid"],
                                   "escrow_key": doc["escrow_key_id"][:16], "again": row is not None})
            for old in older:
                self.cp.record(EventType.RECOVERY_KEY_ROTATED, actor=actor, device_id=device_id,
                               detail={"previous": old["key_id"][:8].upper(), "key_id": key_id[:8].upper(),
                                       "after_retrieval": old["rotation_requested_at"] is not None})
        return {"key_id": key_id, "escrowed_at": now}

    def rotation_request(self, device_id: str) -> dict | None:
        """The retrieved key the device should replace, for its heartbeat answer."""
        row = self.cp.store.one("SELECT key_id, rotation_requested_at FROM recovery_keys WHERE device_id = ? AND "
                                "state = 'active' AND rotation_requested_at IS NOT NULL ORDER BY "
                                "rotation_requested_at LIMIT 1", (device_id,))
        return {"key_id": row["key_id"], "requested_at": row["rotation_requested_at"]} if row else None

    # --- operators ----------------------------------------------------------------------------------
    @staticmethod
    def _view(row: dict) -> dict:
        out = {k: row.get(k) for k in ("device_id", "key_id", "volume_uuid", "escrow_key_id", "algorithm",
                                       "created_at", "escrowed_at", "state", "superseded_at", "retrieved_count",
                                       "last_retrieved_at", "last_retrieved_by", "rotation_requested_at")}
        out["short_id"] = row["key_id"][:8].upper()
        if "device_name" in row:
            out["device_name"] = row["device_name"]
        return out

    def list(self, *, device_id: str | None = None, key_id: str | None = None, state: str | None = None,
             limit: int = 100) -> list[dict]:
        from .service import bad
        sql = ("SELECT r.*, d.name AS device_name FROM recovery_keys r JOIN devices d ON d.device_id = r.device_id "
               "WHERE 1=1")
        params: list = []
        if device_id:
            sql += " AND r.device_id = ?"
            params.append(device_id)
        if key_id:
            text = key_id.strip().lower()
            if not (SHORT_ID_RE.fullmatch(text) or KEY_ID_RE.fullmatch(text)):
                raise bad("INVALID_KEY_ID", "a recovery key ID is 8 (as shown at boot) or 32 hex digits")
            sql += " AND r.key_id LIKE ?"
            params.append(text + "%")
        if state:
            sql += " AND r.state = ?"
            params.append(state)
        sql += " ORDER BY r.escrowed_at DESC, r.id DESC LIMIT ?"
        params.append(max(1, min(limit, 1000)))
        return [self._view(r) for r in self.cp.store.query(sql, tuple(params))]

    def reveal(self, principal, device_id: str, key_id: str, body: object) -> dict:
        """An administrator retrieves a key: audited first, then released; the device is asked to rotate it."""
        from .service import ServiceError, bad, forbidden, not_found
        if principal.role != "admin":
            raise forbidden("FORBIDDEN", "only administrators retrieve recovery keys")
        if not isinstance(body, dict) or set(body) != {"reason"} or not isinstance(body["reason"], str):
            raise bad("INVALID_REQUEST", "send {\"reason\": \"why the key is needed\"}")
        reason = " ".join(body["reason"].split())
        if not REASON_MIN <= len(reason) <= REASON_MAX or not reason.isprintable():
            raise bad("REASON_REQUIRED", f"give the reason in {REASON_MIN} to {REASON_MAX} characters "
                                         "(for example the ticket number and who asked)")
        row = self.cp.store.one("SELECT * FROM recovery_keys WHERE device_id = ? AND key_id = ?", (device_id, key_id))
        if row is None:
            raise not_found("recovery key")
        if not self.can_decrypt():
            self.cp.record(EventType.SECURITY_EVENT, actor=principal.actor, device_id=device_id,
                           detail={"action": "recovery key retrieval failed", "key_id": key_id[:8].upper(),
                                   "reason": "escrow private key not available on this server"})
            raise ServiceError("ESCROW_KEY_UNAVAILABLE", "the escrow private key is not available on this server",
                               status=503)
        try:
            plain = fmt.decrypt(fmt.ciphertext_of(row), self.private_path,
                                fmt.label(device_id, row["volume_uuid"], key_id)).decode("ascii")
        except (fmt.EscrowError, UnicodeDecodeError, ValueError):
            self.cp.record(EventType.SECURITY_EVENT, actor=principal.actor, device_id=device_id,
                           detail={"action": "recovery key retrieval failed", "key_id": key_id[:8].upper(),
                                   "reason": "the stored ciphertext does not decrypt"})
            raise ServiceError("ESCROW_DECRYPT_FAILED", "the stored recovery key does not decrypt", status=500)
        if not fmt.RECOVERY_KEY_RE.fullmatch(plain):
            raise ServiceError("ESCROW_DECRYPT_FAILED", "the stored recovery key is damaged", status=500)
        now = self.cp.stamp()
        rotate = row["state"] == "active"
        with self.cp.store.transaction() as conn:
            conn.execute("UPDATE recovery_keys SET retrieved_count = retrieved_count + 1, last_retrieved_at = ?, "
                         "last_retrieved_by = ?, rotation_requested_at = CASE WHEN state = 'active' THEN "
                         "COALESCE(rotation_requested_at, ?) ELSE rotation_requested_at END WHERE id = ?",
                         (now, principal.actor, now, row["id"]))
            self.cp.record(EventType.RECOVERY_KEY_RETRIEVED, actor=principal.actor, device_id=device_id,
                           detail={"key_id": key_id[:8].upper(), "volume": row["volume_uuid"], "why": reason,
                                   "rotation": "requested" if rotate else "already replaced"})
        return {"device_id": device_id, "key_id": key_id, "short_id": key_id[:8].upper(),
                "volume_uuid": row["volume_uuid"], "retrieved_at": now, "recovery_key": plain,
                "rotation": "requested" if rotate else "already replaced"}
