"""journal-read and install-file (ADR-0090): what each accepts, refuses and does."""

from __future__ import annotations

import hashlib
import os
import stat
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sysops_fixtures import Harness  # noqa: E402

from boswas_sysops import files  # noqa: E402
from boswas_sysops.protocol import SysopsError  # noqa: E402
from boswas_sysops.runner import Completed  # noqa: E402


class JournalReadTest(unittest.TestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)

    def test_options_become_journalctl_arguments_and_nothing_else(self):
        self.h.runner.on(("--no-pager",), Completed(0, "a\nb\n", ""))
        message, data = files.journal_read(self.h.ctx, ["--unit=greetd.service", "--since=-2h", "--priority=err",
                                                        "--lines=50", "--boot"])
        command = self.h.runner.commands()[-1]
        self.assertEqual(command, ["/usr/bin/journalctl", "--no-pager", "--quiet", "--output=short-iso",
                                   "--unit=greetd.service", "--since=-2h", "--priority=err", "--boot", "--lines=50"])
        self.assertEqual(data, {"lines": ["a", "b"], "truncated": False})
        self.assertIn("2 lines", message)
        files.journal_read(self.h.ctx, [])
        self.assertEqual(self.h.runner.commands()[-1][-1], "--lines=200")

    def test_anything_else_is_refused(self):
        for bad in (["--unit=a b"], ["--unit=-x"], ["--since=1; rm"], ["--priority=loud"], ["--lines=0"],
                    ["--lines=2001"], ["--output=json"], ["-f"], ["--unit=a", "--unit=b"], ["--since=--all"]):
            with self.assertRaises(SysopsError, msg=bad) as ctx:
                files.journal_read(self.h.ctx, bad)
            self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")
        self.assertEqual(self.h.runner.commands(), [])

    def test_a_long_journal_keeps_its_newest_lines(self):
        text = "".join(f"line {i:06d}\n" for i in range(40000))
        self.h.runner.on(("--no-pager",), Completed(0, text, ""))
        _message, data = files.journal_read(self.h.ctx, [])
        self.assertTrue(data["truncated"])
        self.assertEqual(data["lines"][-1], "line 039999")
        self.assertTrue(data["lines"][0].startswith("line "), "no cut line at the start")
        self.assertLessEqual(len("\n".join(data["lines"])), files.MAX_TEXT)

    def test_a_failure_is_reported(self):
        self.h.runner.on(("--no-pager",), Completed(1, "", "No journal files were found."))
        with self.assertRaises(SysopsError) as ctx:
            files.journal_read(self.h.ctx, [])
        self.assertEqual(ctx.exception.code, "FAILED")


class InstallFileTest(unittest.TestCase):
    def setUp(self):
        self.h = Harness(uid=os.getuid())
        self.addCleanup(self.h.close)
        os.makedirs(self.h.path("/etc/myapp"))
        os.makedirs(self.h.path("/home/me"))
        self.source = "/home/me/myapp.conf"
        self.h.write(self.source, "setting = 1\n", 0o600)

    def install(self, *args):
        return files.install_file(self.h.ctx, list(args))

    def test_a_new_file_is_installed_with_its_mode(self):
        message, data = self.install(self.source, "/etc/myapp/myapp.conf")
        target = Path(self.h.path("/etc/myapp/myapp.conf"))
        self.assertEqual(target.read_text(), "setting = 1\n")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
        self.assertEqual(data["sha256"], hashlib.sha256(b"setting = 1\n").hexdigest())
        self.assertIsNone(data["replaced_sha256"])
        self.assertIn("Installed /etc/myapp/myapp.conf", message)
        self.assertIn(f"restore-file {data['undo']}", message)
        self.install(self.source, "/etc/myapp/run", "--mode=0755")
        self.assertEqual(stat.S_IMODE(os.stat(self.h.path("/etc/myapp/run")).st_mode), 0o755)
        self.assertEqual([n for n in os.listdir(self.h.path("/etc/myapp")) if "tmp" in n], [])

    def test_a_replaced_file_is_kept_so_the_change_can_be_undone(self):
        self.h.write("/etc/myapp/myapp.conf", "old\n", 0o640)
        _message, data = self.install(self.source, "/etc/myapp/myapp.conf")
        self.assertEqual(data["replaced_sha256"], hashlib.sha256(b"old\n").hexdigest())
        kept = Path(self.h.path(f"{files.BACKUP_DIR}/{data['undo']}/previous"))
        self.assertEqual(kept.read_text(), "old\n")
        self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.h.path(files.BACKUP_DIR)).st_mode), 0o700)
        target = Path(self.h.path("/etc/myapp/myapp.conf"))
        # Undo: the old file with its mode, then undo the undo.
        message, undone = files.restore_file(self.h.ctx, [data["undo"]])
        self.assertEqual(target.read_text(), "old\n")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
        self.assertIn("back as it was", message)
        files.restore_file(self.h.ctx, [undone["undo"]])
        self.assertEqual(target.read_text(), "setting = 1\n")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)

    def test_undo_of_a_new_file_removes_it_and_a_changed_file_is_not_put_back(self):
        _message, data = self.install(self.source, "/etc/myapp/new.conf")
        target = Path(self.h.path("/etc/myapp/new.conf"))
        _message, undone = files.restore_file(self.h.ctx, [data["undo"]])
        self.assertFalse(target.exists())
        files.restore_file(self.h.ctx, [undone["undo"]])
        self.assertEqual(target.read_text(), "setting = 1\n")
        _message, again = self.install(self.source, "/etc/myapp/new.conf")
        target.write_text("edited by hand\n")
        with self.assertRaises(SysopsError) as ctx:
            files.restore_file(self.h.ctx, [again["undo"]])
        self.assertEqual(ctx.exception.code, "NOT_ALLOWED")
        self.assertEqual(target.read_text(), "edited by hand\n")
        for bad in ([], ["../x"], ["20261209T000000Z-000000000-zzzz"], [data["undo"], "x"]):
            with self.assertRaises(SysopsError, msg=bad) as ctx:
                files.restore_file(self.h.ctx, bad)
            self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT", bad)
        with self.assertRaises(SysopsError) as ctx:
            files.restore_file(self.h.ctx, ["20261209T000000Z-000000000-abcd"])
        self.assertEqual(ctx.exception.code, "NOT_FOUND")

    def test_a_record_naming_a_denied_place_is_refused(self):
        import json
        _message, data = self.install(self.source, "/etc/myapp/x")
        record = Path(self.h.path(f"{files.BACKUP_DIR}/{data['undo']}/change.json"))
        meta = json.loads(record.read_text())
        record.write_text(json.dumps({**meta, "destination": "/etc/shadow"}))
        with self.assertRaises(SysopsError) as ctx:
            files.restore_file(self.h.ctx, [data["undo"]])
        self.assertEqual(ctx.exception.code, "NOT_ALLOWED")

    def test_where_it_may_not_go(self):
        for destination in ("/etc/shadow", "/etc/sudoers", "/etc/sudoers.d/agent", "/etc/polkit-1/rules.d/x.rules",
                            "/etc/pam.d/login", "/etc/apt/sources.list.d/x.list", "/etc/boswas/agents.conf",
                            "/etc/ssh/sshd_config", "/etc/ld.so.preload", "/etc/profile.d/x.sh", "/usr/bin/ls",
                            "/root/.bashrc", "/var/lib/x", "/home/me/x"):
            with self.assertRaises(SysopsError, msg=destination) as ctx:
                self.install(self.source, destination)
            self.assertEqual(ctx.exception.code, "NOT_ALLOWED", destination)
        for bad in (["relative", "/etc/myapp/x"], [self.source, "/etc/myapp/../shadow"], [self.source, "/etc/myapp/"],
                    [self.source], [self.source, "/etc/myapp/x", "/etc/myapp/y"],
                    [self.source, "/etc/myapp/x", "--mode=4755"], [self.source, "/etc/myapp/x", "--mode=0666"]):
            with self.assertRaises(SysopsError, msg=bad) as ctx:
                self.install(*bad)
            self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT", bad)

    def test_links_and_missing_directories_are_refused(self):
        os.symlink(self.h.path("/home/me"), self.h.path("/etc/linked"))
        with self.assertRaises(SysopsError) as ctx:
            self.install(self.source, "/etc/linked/x")
        self.assertEqual(ctx.exception.code, "NOT_ALLOWED")
        os.symlink("/etc/shadow", self.h.path("/etc/myapp/link"))
        with self.assertRaises(SysopsError) as ctx:
            self.install(self.source, "/etc/myapp/link")
        self.assertEqual(ctx.exception.code, "NOT_ALLOWED")
        with self.assertRaises(SysopsError) as ctx:
            self.install(self.source, "/etc/nowhere/x")
        self.assertEqual(ctx.exception.code, "NOT_FOUND")
        os.symlink(self.h.path(self.source), self.h.path("/home/me/link.conf"))
        with self.assertRaises(SysopsError) as ctx:
            self.install("/home/me/link.conf", "/etc/myapp/x")
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT", "the source is not followed through a link")

    def test_the_source_is_a_regular_file_of_the_person_and_not_too_big(self):
        with self.assertRaises(SysopsError) as ctx:
            self.install("/home/me", "/etc/myapp/x")
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")
        with self.assertRaises(SysopsError) as ctx:
            self.install("/home/me/missing", "/etc/myapp/x")
        self.assertEqual(ctx.exception.code, "NOT_FOUND")
        other = Harness(uid=os.getuid() + 1)
        self.addCleanup(other.close)
        os.makedirs(other.path("/etc/myapp"))
        source = other.write("/home/me/a", "x")
        if os.geteuid() == 0:
            os.chown(source, 4242, 4242)          # as root: hand the file to another user (root's own are allowed)
        with self.assertRaises(SysopsError) as ctx:
            files.install_file(other.ctx, ["/home/me/a", "/etc/myapp/a"])
        self.assertEqual(ctx.exception.code, "NOT_ALLOWED", "another user's file")
        with open(self.h.path("/home/me/big"), "wb") as handle:
            handle.truncate(files.MAX_FILE + 1)
        with self.assertRaises(SysopsError) as ctx:
            self.install("/home/me/big", "/etc/myapp/big")
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")
        self.assertFalse(os.path.exists(self.h.path("/etc/myapp/big")))


if __name__ == "__main__":
    unittest.main()
