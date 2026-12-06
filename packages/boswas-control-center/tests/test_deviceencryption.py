"""Privacy & security > Device encryption: reading the state, the rows, notices, commands, the page and backup.

The helper's side (boswas-sysops) is faked with its JSON Lines; the files the page reads are written into the
fake root as boswas-sysops and the device agent write them.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures as fx  # noqa: E402

from boswas_control_center import commands, jobs  # noqa: E402
from boswas_control_center import deviceencryption as de  # noqa: E402

# The toolkit's stand-in org.freedesktop.Notifications (wire protocol, no QtDBus type annotations, strict).
STAND_IN = Path(fx.PACKAGE).parents[1] / "desktop" / "ui" / "qt" / "tests" / "notification_service.py"
KEY = "123456-234567-345678-456789-567890-678901-789012-890123"
KEY_ID = "8a947c795012831ba81fd50a4ca82d66"
SECRET = "Installer passphrase 2026"


def write_state(root: Path, *, tpm=True, key=True, passphrases=0, last="unlocked", local=True, provisioning="none",
                tpm_version="2"):
    state = {"schema": de.STATE_SCHEMA, "encrypted": True,
             "volume": {"uuid": "7fb393ae-a5f2-4477-ae6e-51cfc5940bd2", "mapping": "nvme0n1p3_crypt"},
             "protectors": {"tpm": [{"slot": 2, "pcrs": [7], "pcr_bank": "sha256"}] if tpm else [],
                            "recovery_key": {"key_id": KEY_ID, "short_id": KEY_ID[:8].upper(),
                                             "created_at": "2026-12-06T15:10:34Z", "slot": 1} if key else None,
                            "passphrases": passphrases, "other": 0},
             "local_copy": local, "provisioning": provisioning, "last_boot": {"tpm": last},
             "policy": {"pcrs": [7]}}
    fx.write(root / de.STATE.lstrip("/"), json.dumps(state))
    if tpm_version:
        fx.write(root / de.TPM_VERSION.lstrip("/"), tpm_version + "\n")


def write_escrow(root: Path, key_id=KEY_ID):
    fx.write(root / de.ESCROW.lstrip("/"), json.dumps({"schema": de.ESCROW_SCHEMA, "key_id": key_id,
                                                       "state": "escrowed", "escrowed_at": "2026-12-06T16:00:00Z"}))
    fx.write(root / de.AGENT_STATUS.lstrip("/"), json.dumps({"enrollment": "enrolled"}))


class LogicTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_unknown_and_not_encrypted(self):
        enc = de.read(str(self.root))
        self.assertFalse(enc.known)
        self.assertEqual(de.headline(enc)[0], "note")
        self.assertEqual(de.rows(enc), [])
        self.assertFalse(any(de.actions(enc).values()))
        fx.write(self.root / de.STATE.lstrip("/"), json.dumps({"schema": de.STATE_SCHEMA, "encrypted": False}))
        self.assertEqual(de.headline(de.read(str(self.root)))[0], "problem")

    def test_tpm_protector_and_escrow(self):
        write_state(self.root, passphrases=1)
        enc = de.read(str(self.root))
        self.assertEqual((enc.tpm_pcrs, enc.short_id, enc.passphrases, enc.escrowed), ((7,), "8A947C79", 1, False))
        self.assertEqual(de.headline(enc)[:2], ("ok", "Device encryption is on"))
        titles = [r.title for r in de.rows(enc)]
        self.assertEqual(titles, ["TPM protector", "Recovery key 8A947C79", "Passphrase"])
        self.assertIn("Back it up", de.rows(enc)[1].detail)
        self.assertEqual(de.actions(enc), {"enroll": False, "reseal": True, "backup": True, "rotate": True})
        write_escrow(self.root)
        enc = de.read(str(self.root))
        self.assertTrue(enc.escrowed and enc.managed)
        self.assertIn("Escrowed with your organisation's Control Plane on 2026-12-06", de.rows(enc)[1].detail)
        write_escrow(self.root, key_id="ff" * 16)                    # the Control Plane holds an older key
        enc = de.read(str(self.root))
        self.assertFalse(enc.escrowed)
        self.assertEqual(de.rows(enc)[1].state, "note")

    def test_tpm_off_refused_rotation_and_secure_boot(self):
        write_state(self.root, tpm=False, passphrases=1)
        enc = de.read(str(self.root))
        self.assertEqual(de.actions(enc)["enroll"], True)
        self.assertEqual(de.rows(enc)[0].state, "problem")
        write_state(self.root, last="refused")
        fx.write(self.root / de.ROTATION.lstrip("/"), json.dumps({"key_id": KEY_ID}))
        fx.write(self.root / de.MANAGED.lstrip("/"), 'REQUIRED_EDR=""\nREQUIRE_SECURE_BOOT="yes"\n')
        fx.write(self.root / de.SECURE_BOOT_VAR.lstrip("/"), b"\x06\x00\x00\x00\x00")
        enc = de.read(str(self.root))
        titles = [r.title for r in de.rows(enc)]
        self.assertIn("Last start", titles)
        self.assertIn("Replacement requested", titles)
        self.assertIn("Secure Boot", titles)
        notices = de.notices(enc)
        self.assertEqual([(n.key, n.critical) for n in notices], [("secure-boot", True), ("tpm-refused", False)])
        os.chmod(self.root / de.MANAGED.lstrip("/"), 0o666)           # anyone may write it: no requirement
        self.assertNotIn("secure-boot", [n.key for n in de.notices(de.read(str(self.root)))])

    def test_untrusted_state_is_ignored(self):
        write_state(self.root)
        os.chmod(self.root / de.STATE.lstrip("/"), 0o666)
        self.assertFalse(de.read(str(self.root)).known)

    def test_words_and_typed_keys(self):
        self.assertEqual(de.words("tpm-enroll", key_on_stdin=True, remove_passphrase=True),
                         ("tpm-enroll", "--remove-passphrase", "--key-on-stdin"))
        self.assertEqual(de.words("recovery-key-rotate"), ("recovery-key-rotate",))
        for bad in (lambda: de.words("recovery-key-show"), lambda: de.words("tpm-reseal", remove_passphrase=True)):
            with self.assertRaises(ValueError):
                bad()
        self.assertIsNone(de.typed_key_problem(SECRET))
        for bad in ("", "a\nb", "x" * 2000):
            self.assertIsNotNone(de.typed_key_problem(bad))
        outcome = jobs.Outcome(False, "NOT_ALLOWED", "This needs the disk's passphrase", data={"reason": "key-required"})
        self.assertTrue(de.needs_key(outcome))
        self.assertIn("Nothing was changed", de.outcome_text(jobs.Outcome(False, "NOT_ALLOWED", "x",
                                                                         data={"reason": "key-wrong"})))

    def test_removable_drives_and_the_backup_file(self):
        fx.write(self.root / "proc/self/mountinfo",
                 "40 30 8:17 / /media/alice/KEYS rw,nosuid - vfat /dev/sdb1 rw\n"
                 "41 30 8:2 / /media/alice/INTERNAL rw - ext4 /dev/sda2 rw\n"
                 "42 30 8:33 / /media/bob/OTHER rw - vfat /dev/sdc1 rw\n")
        for disk, removable in (("sdb", "1"), ("sda", "0"), ("sdc", "1")):
            fx.write(self.root / f"sys/devices/pci/{disk}/removable", removable + "\n")
            fx.write(self.root / f"sys/devices/pci/{disk}/{disk}{'1' if disk != 'sda' else '2'}/partition", "1\n")
        block = self.root / "sys/class/block"
        block.mkdir(parents=True)
        for name, disk in (("sdb1", "sdb"), ("sda2", "sda"), ("sdc1", "sdc")):
            os.symlink(self.root / f"sys/devices/pci/{disk}/{name}", block / name)
        self.assertEqual(de.removable_mounts(str(self.root), "alice"), [("KEYS", "/media/alice/KEYS")])
        drive = self.root / "drive"
        drive.mkdir()
        path = de.save_backup(str(drive), KEY, KEY_ID, "laptop-17", "2026-12-06T15:10:34Z")
        self.assertEqual(Path(path).name, "Boswas recovery key 8A947C79.txt")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        text = Path(path).read_text()
        self.assertIn(KEY, text)
        self.assertIn("Recovery key ID: 8A947C79", text)
        with self.assertRaises(FileExistsError):
            de.save_backup(str(drive), KEY, KEY_ID, "laptop-17")
        os.symlink(drive, self.root / "link")
        with self.assertRaises(OSError):
            de.save_backup(str(self.root / "link"), KEY, KEY_ID, "laptop-17")
        with self.assertRaises(ValueError):
            de.backup_text("not a key", KEY_ID, "x")


class CommandsTest(unittest.TestCase):
    def test_disk_operations_and_secrets(self):
        self.assertEqual(commands.sysops_argv("tpm-status", "--check-tpm")[2:], ["tpm-status", "--check-tpm"])
        commands.sysops_argv("tpm-enroll", "--remove-passphrase", "--key-on-stdin")
        commands.sysops_argv("recovery-key-show")
        for bad in (("recovery-key-show", "--key-on-stdin"), ("tpm-reseal", "--remove-passphrase"),
                    ("tpm-enroll", "--key-on-stdin", "--key-on-stdin"), ("tpm-status", "/dev/sda")):
            with self.assertRaises(ValueError, msg=bad):
                commands.sysops_argv(*bad)
        self.assertNotIn("recovery-key-show", commands.SECRET_OPERATIONS)
        self.assertNotIn("tpm-status", commands.SECRET_OPERATIONS)


try:
    from PySide6.QtWidgets import QApplication  # noqa: F401
    PYSIDE = True
except ImportError:
    PYSIDE = False

if PYSIDE:
    from test_pages_ui import SCHEME, SHOTS, PageCase

    from boswas_fluent import testing
else:
    PageCase = unittest.TestCase
    SHOTS = SCHEME = None


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class DevicePageTest(PageCase):
    def shot(self, widget, name: str, size=(1100, 900)) -> None:
        if SHOTS:
            testing.set_scheme(SCHEME)
            widget.resize(*size)
            self.settle(widget)
            testing.grab(widget, Path(SHOTS) / f"device-encryption-{name}-{SCHEME}.png")

    def script(self, words, ok=True, code="OK", message="Done.", data=None):
        self.cmd.streams[tuple(commands.sysops_argv(*words))] = (
            fx.sysops_lines(words[0], ok, code, message, data), 0 if ok else 1)

    def open_page(self):
        w = self.window("device-encryption")
        section = self.section(w, "device-encryption", "device-encryption")
        self.settle(w)
        return w, section

    def test_the_page_reads_files_and_runs_nothing_privileged(self):
        write_state(self.rig.root, passphrases=0)
        write_escrow(self.rig.root)
        w, section = self.open_page()
        self.assertEqual(self.cmd.privileged(), [], "showing the page runs nothing privileged")
        self.assertEqual(section.state.short_id, "8A947C79")
        self.assertFalse(section.backup_button.isHidden())
        self.assertTrue(section.enroll_button.isHidden())
        self.shot(w, "on")

    def test_turn_on_asks_for_the_passphrase_when_there_is_no_stored_key(self):
        write_state(self.rig.root, tpm=False, key=False, passphrases=1, local=False, last="")
        w, section = self.open_page()
        self.shot(w, "off")
        self.assertFalse(section.enroll_button.isHidden())
        self.script(("tpm-enroll",), ok=False, code="NOT_ALLOWED", message="This needs the disk's passphrase.",
                    data={"reason": "key-required"})
        self.script(("tpm-enroll", "--key-on-stdin"), message="The TPM now unlocks this device's disk.",
                    data={"key_id": KEY_ID, "recovery_key_created": False})
        typed = []

        def dialog_exec(dialog):
            if hasattr(dialog, "key"):
                dialog.key.setText(SECRET)
                dialog.submit()
                typed.append(dialog.value)
                return dialog.Result.PRIMARY
            return dialog.Result.PRIMARY
        from boswas_fluent import ContentDialog
        original = ContentDialog.exec
        ContentDialog.exec = dialog_exec
        self.addCleanup(setattr, ContentDialog, "exec", original)
        section.enroll()
        self.settle(w)
        self.assertEqual(self.cmd.streamed, [commands.sysops_argv("tpm-enroll"),
                                             commands.sysops_argv("tpm-enroll", "--key-on-stdin")])
        self.assertEqual(self.cmd.secrets, [(commands.sysops_argv("tpm-enroll", "--key-on-stdin"), SECRET.encode())])
        for command in self.cmd.streamed + self.cmd.ran:
            self.assertFalse(any(SECRET in arg for arg in command), command)
        self.assertIn("The TPM now unlocks", section.notice.message())

    def test_backup_shows_the_key_once_and_saves_it(self):
        write_state(self.rig.root)
        w, section = self.open_page()
        self.script(("recovery-key-show",), message="The recovery key of this device's disk.",
                    data={"key_id": KEY_ID, "short_id": "8A947C79", "recovery_key": KEY,
                          "created_at": "2026-12-06T15:10:34Z"})
        from boswas_control_center.ui.settings import deviceencryption as page
        opened = []
        original = page.BackupDialog.open

        def keep(dialog):
            opened.append(dialog)
            original(dialog)
        page.BackupDialog.open = keep
        self.addCleanup(setattr, page.BackupDialog, "open", original)
        section.backup()
        self.settle(w)
        self.assertEqual(len(opened), 1)
        dialog = opened[0]
        self.assertEqual(dialog.key_label.text(), KEY[:28] + "\n" + KEY[28:])
        self.assertEqual(self.cmd.secrets, [])
        self.shot(w, "backup")
        dialog.forget()
        self.assertEqual(dialog.key_label.text(), "")


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class NoticesTest(unittest.TestCase):
    def test_hints_and_entry(self):
        from boswas_control_center.ui import securitynotices as sn
        critical = sn.hints(de.Notice("secure-boot", "Secure Boot is off", "x", critical=True))
        self.assertEqual(critical["desktop-entry"], "com.boswas.DeviceEncryption")
        self.assertIs(critical["resident"], True)
        self.assertNotIn("resident", sn.hints(de.Notice("tpm-refused", "s", "b")))
        entry = Path(fx.PACKAGE) / "data" / f"{sn.DESKTOP_ENTRY}.desktop"
        self.assertTrue(entry.is_file())
        self.assertEqual(de.DESKTOP_ENTRY, f"/usr/share/applications/{sn.DESKTOP_ENTRY}.desktop")
        autostart = (Path(fx.PACKAGE) / "autostart" / "com.boswas.SecurityNotices.desktop").read_text()
        self.assertIn("Exec=boswas-control-center --security-notices\n", autostart)

    def test_nothing_to_say_ends_at_once(self):
        from boswas_control_center.ui import securitynotices as sn
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(sn.main(tmp), 0)

    @unittest.skipUnless(shutil.which("dbus-daemon"), "dbus-daemon is not installed")
    def test_notices_reach_a_strict_notification_service_and_a_click_opens_the_page(self):
        """The notice after a start with the recovery key (and the Secure Boot one), on a private bus, against
        the toolkit's stand-in service: no QtDBus type annotations in its introspection (as the desktop's zbus
        service) and only Notify(susssasa{sv}i) is accepted. With Debian's QtDBus 6.8 the old call never
        arrived ("No such method ... QDBusRawType<0x617b73767d>")."""
        from PySide6.QtCore import QCoreApplication, QTimer
        from PySide6.QtDBus import QDBusConnection

        from boswas_control_center.ui import securitynotices as sn
        app = QCoreApplication.instance() or QCoreApplication(["test"])
        bus_dir = tempfile.TemporaryDirectory(prefix="cc-bus-", dir="/tmp")
        self.addCleanup(bus_dir.cleanup)
        tmp = Path(bus_dir.name)
        daemon = subprocess.Popen([shutil.which("dbus-daemon"), "--session", "--nofork", "--print-address=1",
                                   f"--address=unix:path={tmp}/bus"], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(daemon.wait, 10)
        self.addCleanup(daemon.terminate)
        self.addCleanup(daemon.stdout.close)
        address = daemon.stdout.readline().strip()
        log = tmp / "service.log"
        service = subprocess.Popen([sys.executable, "-I", "-B", str(STAND_IN), str(log)], stdin=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True,
                                   env=dict(os.environ, DBUS_SESSION_BUS_ADDRESS=address))
        self.addCleanup(service.wait, 10)
        self.addCleanup(service.terminate)
        self.addCleanup(service.stdin.close)

        def calls(kind="Notify"):
            try:
                return [entry for entry in map(json.loads, log.read_text().splitlines()) if entry["call"] == kind]
            except OSError:
                return []

        deadline = time.monotonic() + 15
        while not calls("ready") and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(calls("ready"))
        name = f"cc-notices-{os.getpid()}"
        bus = QDBusConnection.connectToBus(address, name)
        self.addCleanup(QDBusConnection.disconnectFromBus, name)
        root = tmp / "root"
        write_state(root, last="refused")
        fx.write(root / de.MANAGED.lstrip("/"), 'REQUIRED_EDR=""\nREQUIRE_SECURE_BOOT="yes"\n')
        fx.write(root / de.SECURE_BOOT_VAR.lstrip("/"), b"\x06\x00\x00\x00\x00")
        started: list[list[str]] = []

        class Runner:
            def start(self, argv):
                started.append(list(argv))

        def click_when_shown():
            shown = calls()
            if len(shown) < 2:
                QTimer.singleShot(50, click_when_shown)
                return
            service.stdin.write(f"action {shown[-1]['id']} default\n")
            service.stdin.flush()

        QTimer.singleShot(50, click_when_shown)
        QTimer.singleShot(20000, app.quit)                     # never hang the suite
        self.assertEqual([notice.key for notice in de.notices(de.read(str(root)))], ["secure-boot", "tpm-refused"])
        self.assertEqual(sn.main(str(root), Runner(), bus=bus), 0)
        shown = calls()
        self.assertEqual([call["signature"] for call in shown], ["susssasa{sv}i"] * 2)
        self.assertEqual(calls("refused"), [])
        self.assertEqual(len({call["summary"] for call in shown}), 2)
        for call in shown:
            self.assertEqual((call["app"], call["replaces"], call["icon"], call["actions"]),
                             (sn.APP_NAME, 0, sn.ICON, ["default", "Open Device encryption"]))
            self.assertEqual(call["hints"]["desktop-entry"], ["s", sn.DESKTOP_ENTRY])
        critical = [call for call in shown if "resident" in call["hints"]]
        self.assertEqual(len(critical), 1)
        self.assertEqual((critical[0]["hints"]["urgency"], critical[0]["hints"]["resident"], critical[0]["timeout"]),
                         (["y", 2], ["b", True], 0))
        normal = [call for call in shown if "resident" not in call["hints"]][0]
        self.assertEqual((normal["hints"]["urgency"], normal["timeout"]), (["y", 1], -1))
        self.assertEqual(started, [commands.argv("gio", "launch", de.DESKTOP_ENTRY)])


if __name__ == "__main__":
    unittest.main()
