"""Signed checkpoints of the audit trail (tamper evidence).

The events table is a hash chain (store.py): each event stores the SHA-256
of its predecessor's hash and its own content. A chain alone shows edits and
deletions in the middle, but someone with write access to the database can
recompute it, and removing the newest events leaves a valid, shorter chain.
Checkpoints close that gap:

  * every CHECKPOINT_EVERY_EVENTS events, or hourly when there are new events,
    the Control Plane signs {sequence, time, event count, last event ID,
    chain head hash, hash of the previous checkpoint} with its own Ed25519
    audit key (keys/audit-signing.key, separate from the policy key);
  * each checkpoint is kept in the database, appended to
    DATA_DIR/audit/checkpoints.jsonl and written to the journal as one line
    "AUDIT_CHECKPOINT <json>", so a SIEM or log server holds copies the
    Control Plane host cannot change afterwards;
  * `boswas-cp audit verify` checks the chain, every checkpoint's signature
    and linkage, and that the chain still has exactly the events each
    checkpoint covered with the same head hash. Given an external copy of the
    checkpoints (--checkpoints, from the SIEM) and the public key
    (--public-key), it also detects deleted checkpoints and a database rolled
    back or rewritten with the key.

What it cannot detect: events changed or removed after the newest
checkpoint that an external copy holds (at most one interval), and anything
done by someone who holds the audit key and every copy of the checkpoints.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from boswas_agent import policydoc
from boswas_agent.errors import PolicyVerificationError

from .store import GENESIS, Store, event_hash

log = logging.getLogger("boswas-control-plane")

CHECKPOINT_SCHEMA = "boswas-audit-checkpoint/1"
ENVELOPE_SCHEMA = "boswas-signed-audit-checkpoint/1"
TIME = "%Y-%m-%dT%H:%M:%SZ"
MAX_LINE = 64 * 1024


class AuditError(Exception):
    pass


def canonical(doc: dict) -> bytes:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def envelope_digest(envelope: dict) -> str:
    return hashlib.sha256(canonical(envelope)).hexdigest()


def open_checkpoint(envelope: object, public_pem: str) -> dict:
    """The verified checkpoint document of an envelope; AuditError otherwise."""
    if not isinstance(envelope, dict) or set(envelope) != {"schema", "algorithm", "key_id", "document", "signature"}:
        raise AuditError("not a signed checkpoint")
    if envelope["schema"] != ENVELOPE_SCHEMA or envelope["algorithm"] != "ed25519":
        raise AuditError("unsupported checkpoint format")
    try:
        if envelope["key_id"] != policydoc.key_id(public_pem):
            raise AuditError("signed with another key")
        data = base64.b64decode(envelope["document"], validate=True)
        signature = base64.b64decode(envelope["signature"], validate=True)
        if not policydoc.verify(data, signature, public_pem):
            raise AuditError("the signature does not verify")
        doc = json.loads(data.decode("ascii"))
    except (binascii.Error, ValueError, TypeError, UnicodeDecodeError, PolicyVerificationError) as exc:
        raise AuditError(f"damaged checkpoint ({type(exc).__name__})") from exc
    if not isinstance(doc, dict) or doc.get("schema") != CHECKPOINT_SCHEMA or canonical(doc) != data:
        raise AuditError("not a checkpoint document")
    for key, kind in (("sequence", int), ("event_count", int), ("last_event_id", int), ("head_hash", str),
                      ("previous", str), ("created_at", str)):
        if not isinstance(doc.get(key), kind) or isinstance(doc.get(key), bool):
            raise AuditError(f"checkpoint field {key} is missing or of the wrong type")
    return doc


class AuditLog:
    def __init__(self, store: Store, key_path: Path, public_path: Path, *, export_path: Path | None = None,
                 every_events: int = 100, interval_seconds: int = 3600, clock=None):
        self.store = store
        self.key_path, self.public_path = Path(key_path), Path(public_path)
        self.export_path = Path(export_path) if export_path else None
        self.every_events, self.interval_seconds = every_events, interval_seconds
        self.clock = clock

    # --- keys ---------------------------------------------------------------------------
    def ensure_key(self) -> None:
        """Create the audit key if missing (installations from before checkpoints get one now)."""
        if self.public_path.is_file() and self.key_path.is_file():
            return
        self.key_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        public = policydoc.generate_signing_key(self.key_path)
        self.public_path.write_text(public)
        os.chmod(self.public_path, 0o644)

    def public_key(self) -> str:
        return self.public_path.read_text()

    # --- creating checkpoints -------------------------------------------------------------
    def now(self) -> datetime:
        seconds = self.clock() if self.clock else datetime.now(timezone.utc).timestamp()
        return datetime.fromtimestamp(seconds, timezone.utc).replace(microsecond=0)

    def last(self) -> dict | None:
        return self.store.one("SELECT * FROM audit_checkpoints ORDER BY sequence DESC LIMIT 1")

    def due(self) -> bool:
        head = self.store.one("SELECT COUNT(*) AS n, MAX(id) AS last FROM events")
        if not head["n"]:
            return False
        last = self.last()
        if last is None:
            return True
        new_events = head["n"] - last["event_count"]
        if head["last"] == last["last_event_id"] or new_events <= 0:
            return False
        age = (self.now() - datetime.strptime(last["created_at"], TIME).replace(tzinfo=timezone.utc)).total_seconds()
        return new_events >= self.every_events or age >= self.interval_seconds

    def checkpoint(self, *, force: bool = False) -> dict | None:
        """Sign the current head of the chain (None: nothing new to sign)."""
        self.ensure_key()
        with self.store.transaction() as conn:
            last = conn.execute("SELECT * FROM audit_checkpoints ORDER BY sequence DESC LIMIT 1").fetchone()
            head = conn.execute("SELECT id, hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
            count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            if head is None or (last is not None and last["last_event_id"] == head["id"] and not force):
                return None
            doc = {"schema": CHECKPOINT_SCHEMA, "sequence": (last["sequence"] + 1) if last else 1,
                   "created_at": self.now().strftime(TIME), "event_count": count, "last_event_id": head["id"],
                   "head_hash": head["hash"],
                   "previous": envelope_digest(json.loads(last["envelope"])) if last else GENESIS}
            data = canonical(doc)
            public = self.public_key()
            envelope = {"schema": ENVELOPE_SCHEMA, "algorithm": "ed25519", "key_id": policydoc.key_id(public),
                        "document": base64.b64encode(data).decode("ascii"),
                        "signature": base64.b64encode(policydoc.sign(data, self.key_path)).decode("ascii")}
            conn.execute("INSERT INTO audit_checkpoints (sequence, created_at, event_count, last_event_id, head_hash, "
                         "envelope) VALUES (?,?,?,?,?,?)", (doc["sequence"], doc["created_at"], count, head["id"],
                                                            head["hash"], json.dumps(envelope, sort_keys=True)))
        line = json.dumps(envelope, sort_keys=True, separators=(",", ":"))
        if self.export_path is not None:
            self.export_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.export_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            with os.fdopen(fd, "a", encoding="ascii") as fh:
                fh.write(line + "\n")
        # One journal line per checkpoint: the copy an external SIEM keeps.
        log.info("AUDIT_CHECKPOINT %s", line)
        return {"envelope": envelope, **doc}

    def maybe_checkpoint(self) -> dict | None:
        return self.checkpoint() if self.due() else None

    def envelopes(self) -> list[dict]:
        return [json.loads(r["envelope"]) for r in
                self.store.query("SELECT envelope FROM audit_checkpoints ORDER BY sequence")]

    # --- verification ----------------------------------------------------------------------
    def verify(self, *, public_pem: str | None = None, external: list[dict] | None = None) -> dict:
        """The chain, every checkpoint, and an external copy of the checkpoints if given."""
        public_pem = public_pem or (self.public_key() if self.public_path.is_file() else None)
        problems: list[str] = []
        # 1. the hash chain, remembering each event's position and hash
        prev, count, first_broken = GENESIS, 0, None
        position: dict[int, tuple[int, str]] = {}
        for row in self.store.connection().execute("SELECT * FROM events ORDER BY id"):
            row = dict(row)
            if first_broken is None and (row["prev_hash"] != prev or row["hash"] != event_hash(prev, row)):
                first_broken = row["id"]
            prev, count = row["hash"], count + 1
            position[row["id"]] = (count, row["hash"])
        if first_broken is not None:
            problems.append(f"the hash chain is broken at event {first_broken} (an event was edited, removed or "
                            "reordered)")
        # 2. the checkpoints in the database, and an external copy
        stored = self.envelopes()
        sources = [("database", stored)]
        if external is not None:
            unique: list[dict] = []
            for envelope in external:                 # the same line collected twice is one checkpoint
                if envelope not in unique:
                    unique.append(envelope)
            external = unique
            sources.append(("external copy", external))
        verified: dict[int, dict] = {}
        for label, envelopes in sources:
            previous, expected = GENESIS, 1
            for envelope in envelopes:
                try:
                    if public_pem is None:
                        raise AuditError("no audit public key")
                    doc = open_checkpoint(envelope, public_pem)
                except AuditError as exc:
                    problems.append(f"{label}: checkpoint {expected}: {exc}")
                    break
                if doc["sequence"] != expected or doc["previous"] != previous:
                    problems.append(f"{label}: checkpoint {doc['sequence']} does not follow checkpoint {expected - 1} "
                                    "(a checkpoint is missing or out of order)")
                previous, expected = envelope_digest(envelope), doc["sequence"] + 1
                seen = verified.get(doc["sequence"])
                if seen is not None and canonical(seen) != canonical(doc):
                    problems.append(f"checkpoint {doc['sequence']} differs between the database and the external copy")
                verified.setdefault(doc["sequence"], doc)
        if external is not None and len(external) > len(stored):
            problems.append(f"the database holds {len(stored)} checkpoints, the external copy {len(external)} "
                            "(checkpoints were deleted or the database was rolled back)")
        # 3. the chain must still contain what each checkpoint signed
        for sequence in sorted(verified):
            doc = verified[sequence]
            at = position.get(doc["last_event_id"])
            if at is None:
                problems.append(f"checkpoint {sequence}: event {doc['last_event_id']} is gone (events were removed)")
            elif at != (doc["event_count"], doc["head_hash"]):
                problems.append(f"checkpoint {sequence}: the chain up to event {doc['last_event_id']} no longer matches "
                                "what was signed (events were edited, removed or the chain was recomputed)")
        newest = verified[max(verified)] if verified else None
        warnings = []
        if count and not verified:
            warnings.append("no signed checkpoint covers the trail yet (the Control Plane signs one within a minute "
                            "of running; if it has run, the checkpoints may have been deleted: compare with an "
                            "external copy)")
        return {"valid": not problems, "events": count, "first_invalid_event": first_broken,
                "checkpoints": len(verified), "problems": problems[:50], "warnings": warnings,
                "last_checkpoint": {k: newest[k] for k in ("sequence", "created_at", "event_count", "last_event_id")}
                if newest else None,
                "uncovered_events": count - newest["event_count"] if newest else count}


def read_checkpoint_file(path: Path) -> list[dict]:
    """Checkpoints exported to a file or collected from the journal ('AUDIT_CHECKPOINT {...}' lines)."""
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if len(line) > MAX_LINE:
                raise AuditError("line too long in the checkpoint file")
            text = line.strip()
            if "AUDIT_CHECKPOINT " in text:
                text = text.split("AUDIT_CHECKPOINT ", 1)[1]
            if not text.startswith("{"):
                continue
            try:
                out.append(json.loads(text))
            except ValueError as exc:
                raise AuditError("a line of the checkpoint file is not JSON") from exc
    return out
