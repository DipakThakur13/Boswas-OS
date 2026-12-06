"""Signed audit-trail checkpoints and `boswas-cp audit verify`.

Run: python3 -m unittest discover -s tests   (needs the openssl command)

Every tampering an attacker with write access to the database could try is
made directly on the SQLite file: an edited event, an edited event with the
whole chain recomputed, removed newest events, reordered events, a deleted
checkpoint, a forged checkpoint, and a database rewritten and re-signed with
the audit key itself (caught by the external copy of the checkpoints).
"""

import contextlib
import io
import json
import logging
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cp_testlib import ADMIN, ControlPlaneCase  # noqa: E402

from boswas_agent import policydoc  # noqa: E402
from boswas_cp import audit, cli  # noqa: E402
from boswas_cp.store import GENESIS, event_hash  # noqa: E402


class AuditCase(ControlPlaneCase):
    def setUp(self):
        super().setUp()
        self.cp.audit.every_events = 5
        self.db = self.tmp / "data/control-plane.db"

    def add_events(self, n: int) -> None:
        for i in range(n):
            self.cp.record("SECURITY_EVENT", actor="operator:admin", detail={"action": f"test {i}"})

    def sql(self, statement: str, params=()) -> None:
        """Change the database behind the Control Plane's back."""
        self.store.close()
        conn = sqlite3.connect(self.db)
        conn.execute(statement, params)
        conn.commit()
        conn.close()

    def rechain(self) -> None:
        """What an attacker without the key does after an edit: recompute every hash."""
        self.store.close()
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        prev = GENESIS
        for row in [dict(r) for r in conn.execute("SELECT * FROM events ORDER BY id")]:
            new = event_hash(prev, row)
            conn.execute("UPDATE events SET prev_hash = ?, hash = ? WHERE id = ?", (prev, new, row["id"]))
            prev = new
        conn.commit()
        conn.close()

    def verify(self, **kw) -> dict:
        return self.cp.verify_events(**kw)


class CheckpointTests(AuditCase):
    def test_checkpoints_every_n_events_and_hourly(self):
        self.assertIn("no signed checkpoint", self.verify()["warnings"][0])
        self.assertEqual(self.cp.sweep()["checkpoint"], 1, "the first sweep anchors the trail at once")
        self.assertEqual(self.verify()["warnings"], [])
        self.assertIsNone(self.cp.sweep()["checkpoint"], "nothing new")
        self.add_events(4)
        self.assertIsNone(self.cp.sweep()["checkpoint"], "four new events, within the hour")
        self.assertEqual(self.verify()["uncovered_events"], 4)
        self.add_events(1)
        self.assertEqual(self.cp.sweep()["checkpoint"], 2, "five new events")
        self.add_events(1)
        self.assertIsNone(self.cp.sweep()["checkpoint"])
        self.clock[0] += 3601
        self.assertEqual(self.cp.sweep()["checkpoint"], 3, "hourly while there are new events")
        result = self.verify()
        self.assertTrue(result["valid"], result["problems"])
        self.assertEqual((result["checkpoints"], result["uncovered_events"]), (3, 0))
        self.assertEqual(result["last_checkpoint"]["event_count"], result["events"])

    def test_a_checkpoint_is_signed_exported_and_written_to_the_journal(self):
        self.add_events(5)
        with self.assertLogs("boswas-control-plane", logging.INFO) as logs:
            made = self.cp.audit.checkpoint()
        line = [m for m in logs.output if "AUDIT_CHECKPOINT " in m][0]
        envelope = json.loads(line.split("AUDIT_CHECKPOINT ", 1)[1])
        self.assertEqual(envelope, made["envelope"])
        doc = audit.open_checkpoint(envelope, self.pki.audit_pub.read_text())
        self.assertEqual((doc["sequence"], doc["previous"], doc["event_count"]), (1, GENESIS, 6))
        export = self.tmp / "data/audit/checkpoints.jsonl"
        self.assertEqual(export.stat().st_mode & 0o777, 0o600)
        self.assertEqual(audit.read_checkpoint_file(export), [envelope])
        self.assertEqual(self.pki.audit_key.stat().st_mode & 0o777, 0o600)
        self.assertNotEqual(self.pki.audit_pub.read_text(), self.pki.policy_public_key(), "a key of its own")
        with self.assertRaises(audit.AuditError):
            audit.open_checkpoint(envelope, self.pki.policy_public_key())

    def test_an_installation_without_an_audit_key_gets_one(self):
        self.pki.audit_key.unlink()
        self.pki.audit_pub.unlink()
        self.add_events(1)
        self.assertIsNotNone(self.cp.audit.checkpoint())
        self.assertTrue(self.pki.audit_pub.is_file())


class TamperTests(AuditCase):
    def setUp(self):
        super().setUp()
        self.add_events(9)
        self.cp.audit.checkpoint()
        self.add_events(5)
        self.cp.audit.checkpoint()
        self.external = self.cp.audit.envelopes()
        self.assertTrue(self.verify(external=self.external)["valid"])

    def test_an_edited_event_breaks_the_chain(self):
        self.sql("UPDATE events SET detail = ? WHERE id = 3", (json.dumps({"action": "nothing happened"}),))
        result = self.verify()
        self.assertFalse(result["valid"])
        self.assertEqual(result["first_invalid_event"], 3)

    def test_an_edit_with_the_chain_recomputed_is_caught_by_the_checkpoints(self):
        self.sql("UPDATE events SET actor = 'operator:nobody' WHERE id = 4")
        self.rechain()
        result = self.verify()
        self.assertIsNone(result["first_invalid_event"], "the chain itself looks intact")
        self.assertFalse(result["valid"])
        self.assertTrue(any("no longer matches what was signed" in p for p in result["problems"]), result)

    def test_removed_newest_events_are_caught(self):
        last = self.store.one("SELECT MAX(id) AS n FROM events")["n"]
        self.sql("DELETE FROM events WHERE id > ?", (last - 3,))
        result = self.verify()
        self.assertIsNone(result["first_invalid_event"], "a shorter chain is still a valid chain")
        self.assertFalse(result["valid"])
        self.assertTrue(any(f"event {last} is gone" in p for p in result["problems"]), result)

    def test_reordered_events_break_the_chain(self):
        self.sql("UPDATE events SET id = -1 WHERE id = 5")
        self.sql("UPDATE events SET id = 5 WHERE id = 6")
        self.sql("UPDATE events SET id = 6 WHERE id = -1")
        result = self.verify()
        self.assertFalse(result["valid"])
        self.assertEqual(result["first_invalid_event"], 5)

    def test_a_deleted_newest_checkpoint_is_caught_by_the_external_copy(self):
        self.sql("DELETE FROM audit_checkpoints WHERE sequence = 2")
        self.assertTrue(self.verify()["valid"], "without an external copy the database alone looks complete")
        result = self.verify(external=self.external)
        self.assertFalse(result["valid"])
        self.assertTrue(any("checkpoints were deleted" in p for p in result["problems"]), result)

    def test_a_deleted_older_checkpoint_breaks_the_sequence(self):
        self.sql("DELETE FROM audit_checkpoints WHERE sequence = 1")
        result = self.verify()
        self.assertFalse(result["valid"])
        self.assertTrue(any("a checkpoint is missing or out of order" in p for p in result["problems"]), result)

    def test_a_forged_checkpoint_is_caught(self):
        other = self.tmp / "other.key"
        other_pub = policydoc.generate_signing_key(other)
        row = self.store.one("SELECT envelope FROM audit_checkpoints WHERE sequence = 2")
        envelope = json.loads(row["envelope"])
        doc = json.loads(__import__("base64").b64decode(envelope["document"]))
        doc["event_count"] -= 1
        data = audit.canonical(doc)
        import base64
        forged = {**envelope, "document": base64.b64encode(data).decode(),
                  "signature": base64.b64encode(policydoc.sign(data, other)).decode()}
        self.sql("UPDATE audit_checkpoints SET envelope = ? WHERE sequence = 2", (json.dumps(forged),))
        result = self.verify()
        self.assertFalse(result["valid"])
        self.assertTrue(any("signature does not verify" in p for p in result["problems"]), result)
        self.assertFalse(self.verify(public_pem=other_pub)["valid"], "the key ID does not match either")

    def test_a_rewrite_resigned_with_the_key_is_caught_by_the_external_copy(self):
        # An attacker with the key: edits, recomputes the chain, drops and re-signs the checkpoints.
        self.sql("UPDATE events SET actor = 'operator:nobody' WHERE id = 2")
        self.rechain()
        self.sql("DELETE FROM audit_checkpoints")
        self.cp.audit.checkpoint()
        self.assertTrue(self.verify()["valid"], "everything on the server agrees with itself")
        result = self.verify(external=self.external)
        self.assertFalse(result["valid"])
        self.assertTrue(any("differs between the database and the external copy" in p or "deleted" in p
                            for p in result["problems"]), result)

    def test_journal_lines_are_an_external_copy(self):
        journal = self.tmp / "journal.txt"
        journal.write_text("".join(f"Dec 06 12:00:00 cp boswas-cp[1]: INFO: AUDIT_CHECKPOINT "
                                   f"{json.dumps(e, separators=(',', ':'))}\nDec 06 12:00:01 cp other: noise\n"
                                   for e in self.external + self.external[:1]))
        envelopes = audit.read_checkpoint_file(journal)
        self.assertTrue(self.verify(external=envelopes)["valid"], "duplicate lines are one checkpoint")
        bad = self.tmp / "bad.txt"
        bad.write_text("AUDIT_CHECKPOINT {not json\n")
        with self.assertRaises(audit.AuditError):
            audit.read_checkpoint_file(bad)


class CliTests(AuditCase):
    def run_cli(self, *argv):
        conf = self.tmp / "cp.conf"
        conf.write_text(f'DATA_DIR="{self.tmp / "data"}"\nPUBLIC_URL="https://127.0.0.1:8443"\n'
                        'CHECKPOINT_EVERY_EVENTS="5"\n')
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.dict(os.environ, {}, clear=False):
            code = cli.main(["--config", str(conf), *argv])
        return code, out.getvalue()

    def test_audit_commands(self):
        self.add_events(6)
        self.store.close()
        code, out = self.run_cli("audit", "checkpoint")
        self.assertEqual((code, out.strip()), (0, "checkpoint 1 signed (7 events)"))
        code, out = self.run_cli("audit", "verify")
        self.assertEqual(code, 0, out)
        self.assertIn("intact: 7 events, 1 signed checkpoint(s)", out)
        export = self.tmp / "exported.jsonl"
        self.assertEqual(self.run_cli("audit", "export", "--output", str(export))[0], 0)
        pub = self.tmp / "audit.pub"
        code, out = self.run_cli("audit", "public-key")
        pub.write_text(out)
        self.assertIn("BEGIN PUBLIC KEY", out)
        code, out = self.run_cli("audit", "verify", "--checkpoints", str(export), "--public-key", str(pub), "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["valid"])
        self.sql("DELETE FROM events WHERE id = (SELECT MAX(id) FROM events)")
        code, out = self.run_cli("audit", "verify", "--checkpoints", str(export), "--public-key", str(pub))
        self.assertEqual(code, 1)
        self.assertIn("TAMPERED", out)
        self.assertEqual(self.run_cli("events", "verify")[0], 1, "events verify is the same check")


if __name__ == "__main__":
    unittest.main()
