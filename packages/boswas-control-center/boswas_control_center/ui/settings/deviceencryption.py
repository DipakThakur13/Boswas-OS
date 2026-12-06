"""Privacy & security > Device encryption: the encrypted system disk, its TPM protector and its recovery key.

Page "device-encryption", section "Device encryption" (like Windows' Device encryption and Manage BitLocker):

  first card      encrypted or not, and whether the TPM unlocks the disk at start-up
  rows            the TPM protector and its PCRs; the recovery key's ID and where it is backed up (escrowed with
                  the organisation's Control Plane, or to be backed up by the user); a passphrase that also
                  starts the device; a last start that needed the recovery key; a replacement the IT department
                  asked for; Secure Boot that the organisation requires but is off
  buttons         Turn on TPM unlock… (sysops tpm-enroll), Seal again… (tpm-reseal, after a firmware or Secure
                  Boot change), Back up recovery key… (recovery-key-show: an administrator every time; the key is
                  shown once in a dialog that can save it to a USB drive) and Replace recovery key…
                  (recovery-key-rotate, then the backup dialog)

The state comes from world-readable files root writes (deviceencryption.read), on a worker thread. A change
needs a key that opens the disk: boswas-sysops uses the device's stored copy of the recovery key; without one
it answers "key-required" and this page asks for the passphrase or the recovery key (KeyDialog), which goes
to the helper's standard input through the job's secret: never a command line, a message or a log. The
recovery key the backup dialog shows is never put on the clipboard; its box is emptied when the dialog closes.
"""

from __future__ import annotations

import socket

import boswas_fluent as fluent
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QVBoxLayout, QWidget

from ... import commands, jobs
from ... import deviceencryption as de
from . import context
from .accounts import FormDialog
from .system import ToolSection
from .widgets import ask, step_card, window_of

KEYWORDS = ("encryption", "device encryption", "tpm", "recovery key", "back up recovery key",
            "luks", "disk", "secure boot", "escrow", "seal", "pcr")


class KeyDialog(FormDialog):
    """The disk's passphrase or recovery key, for a change when the device has no stored copy of its key."""

    def __init__(self, parent: QWidget, action: str):
        super().__init__(parent, "Type the disk's passphrase or recovery key",
                         f"To {action}, this device needs a key that unlocks its disk: the passphrase chosen at the "
                         "installation, or the 48-digit recovery key. It goes to the system helper only.", "Continue")
        self.key = self.add_field("Passphrase or recovery key", fluent.PasswordBox(self))
        self.key.setMaxLength(de.MAX_TYPED)
        self.finish_layout()
        self.value = ""

    def submit(self) -> None:
        text = self.key.text()
        problem = de.typed_key_problem(text)
        if problem:
            self.fail(problem, self.key)
            return
        self.value = text
        self.key.clear()
        self.done(fluent.ContentDialog.Result.PRIMARY)


class BackupDialog(fluent.ContentDialog):
    """The recovery key, shown once: to write down, or to save to a USB drive."""

    def __init__(self, parent: QWidget, key: str, key_id: str, created: str, *, root: str = "/"):
        super().__init__(parent, f"Recovery key {key_id[:8].upper()}",
                         "Write it down, or save it to a USB drive, and keep it away from this device. The device "
                         "asks for it at start-up when the TPM does not unlock the disk; check that the ID it shows "
                         "is the one above. Anyone who has it can unlock the disk.", primary=None, close="Done")
        self._key, self._key_id, self._created, self.root = key, key_id, created, root
        # Four groups a line: the 55 characters do not fit the dialog's width in one.
        self.key_label = fluent.Label(f"{key[:28]}\n{key[28:]}", "subtitle", self)
        self.key_label.setAccessibleName("Recovery key")
        self.key_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.content_layout.addWidget(self.key_label)
        self.drives = QComboBox(self)
        self.drives.setAccessibleName("USB drive")
        self.save = fluent.Button("Save to the drive", self)
        self.save.clicked.connect(self.save_to_drive)
        row = QHBoxLayout()
        row.addWidget(self.drives, 1)
        row.addWidget(self.save)
        self.content_layout.addLayout(row)
        self.result_bar = fluent.InfoBar("info", parent=self, closable=False)
        self.result_bar.hide()
        self.content_layout.addWidget(self.result_bar)
        self.refresh_drives()
        self.finished.connect(lambda _result: self.forget())

    def refresh_drives(self) -> None:
        self.drives.clear()
        for label, path in de.removable_mounts(self.root):
            self.drives.addItem(label, path)
        none = self.drives.count() == 0
        if none:
            self.drives.addItem("Insert a USB drive to save the key", "")
        self.drives.setEnabled(not none)
        self.save.setEnabled(not none)

    def save_to_drive(self) -> None:
        directory = self.drives.currentData()
        if not directory or not self._key:
            self.refresh_drives()
            return
        try:
            path = de.save_backup(directory, self._key, self._key_id, socket.gethostname(), self._created)
        except FileExistsError:
            self.result_bar.show_message("warning", "That drive already has this recovery key.")
        except (OSError, ValueError):
            self.result_bar.show_message("error", "The key could not be saved to that drive.")
        else:
            self.result_bar.show_message("success", f"Saved as “{path.rsplit('/', 1)[-1]}”. Keep the drive away "
                                                    "from this device.")
        self.result_bar.show()

    def forget(self) -> None:
        self._key = ""
        self.key_label.setText("")


class DeviceEncryptionSection(ToolSection):
    page = "device-encryption"
    title = "Device encryption"
    order = 10
    keywords = KEYWORDS

    def __init__(self, parent: QWidget | None = None, *, root: str | None = None, runner=None):
        super().__init__(parent)
        self.root = context.root if root is None else root
        self.runner = runner or context.runner()
        self.head_box = self.add(QWidget(self))
        self.head_layout = QVBoxLayout(self.head_box)
        self.head_layout.setContentsMargins(0, 0, 0, 0)
        self.head = step_card("note", "Device encryption", "", self.head_box)
        self.head_layout.addWidget(self.head)
        self.rows_box = self.add(QWidget(self))
        self.rows_layout = QVBoxLayout(self.rows_box)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        buttons = self.add(QWidget(self))
        layout = QHBoxLayout(buttons)
        layout.setContentsMargins(0, 4, 0, 0)
        self.enroll_button = fluent.Button("Turn on TPM unlock…", buttons, accent=True)
        self.reseal_button = fluent.Button("Seal again…", buttons)
        self.backup_button = fluent.Button("Back up recovery key…", buttons)
        self.rotate_button = fluent.Button("Replace recovery key…", buttons)
        for button, slot in ((self.enroll_button, self.enroll), (self.reseal_button, self.reseal),
                             (self.backup_button, self.backup), (self.rotate_button, self.rotate)):
            button.clicked.connect(slot)
            layout.addWidget(button)
        layout.addStretch(1)
        self.state = de.Encryption()

    def read(self):
        return de.read(self.root)

    def show_state(self, state: de.Encryption) -> None:
        self.state = state
        kind, title, detail = de.headline(state)
        self.head.deleteLater()
        self.head = step_card(kind, title, detail, self.head_box)
        self.head_layout.addWidget(self.head)
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for row in de.rows(state):
            self.rows_layout.addWidget(step_card(row.state, row.title, row.detail, self.rows_box))
        offered = de.actions(state)
        for name, button in (("enroll", self.enroll_button), ("reseal", self.reseal_button),
                             ("backup", self.backup_button), ("rotate", self.rotate_button)):
            button.setVisible(offered[name])
        self.set_enabled(True)

    def set_enabled(self, enabled: bool) -> None:
        window = window_of(self)
        busy = window is not None and window.jobs.busy()
        admin = self.runner.available(commands.EXECUTABLES[commands.ADMIN_TOOL])
        why = (window.jobs.busy_reason() if busy else "") or ("" if admin else commands.NO_ADMIN)
        for button in (self.enroll_button, self.reseal_button, self.backup_button, self.rotate_button):
            button.setEnabled(enabled and not why)
            button.setToolTip(why)

    # --- changes -----------------------------------------------------------------------------------
    def _run(self, operation: str, title: str, action: str, *, remove_passphrase: bool = False,
             key: str | None = None, then=None) -> None:
        window = window_of(self)
        if window is None:
            return
        spec = jobs.JobSpec(jobs.SYSOPS, de.words(operation, key_on_stdin=key is not None,
                                                  remove_passphrase=remove_passphrase),
                            title, self.page, secret=key or "")

        def done(outcome: jobs.Outcome) -> None:
            if de.needs_key(outcome) and key is None:
                dialog = KeyDialog(self, action)
                if dialog.exec() == fluent.ContentDialog.Result.PRIMARY and dialog.value:
                    typed, dialog.value = dialog.value, ""
                    self._run(operation, title, action, remove_passphrase=remove_passphrase, key=typed, then=then)
                return
            if outcome.ok:
                self.show_notice(outcome.message, "success")
                if then is not None:
                    then(outcome)
            elif not outcome.auth_denied:
                self.show_error(de.outcome_text(outcome))
            self.reload()

        self.clear_error()
        if not window.jobs.start(spec, done):
            self.show_error(window.jobs.busy_reason() or "Another operation is running.")

    def enroll(self) -> None:
        dialog = fluent.ContentDialog(self, "Turn on TPM unlock?",
                                      "The TPM of this device will unlock its disk at start-up, as long as the "
                                      "start-up is the same (Secure Boot state and keys). A recovery key is created "
                                      "if the disk has none: back it up afterwards. You are asked for an "
                                      "administrator password.", primary="Turn on", close="Cancel")
        remove = QCheckBox("Remove the disk's passphrase: the TPM and the recovery key start the device", dialog)
        dialog.content_layout.addWidget(remove)
        if dialog.exec() != fluent.ContentDialog.Result.PRIMARY:
            return
        self._run("tpm-enroll", "Turning on TPM unlock", "turn on TPM unlock",
                  remove_passphrase=remove.isChecked(), then=self._offer_backup)

    def reseal(self) -> None:
        if not ask(self, "Seal the TPM protector again?",
                   "Do this after a firmware update or a change to Secure Boot made the device ask for its recovery "
                   "key: the TPM then unlocks the disk again at the next start. Only do it if you made that change. "
                   "You are asked for an administrator password.", "Seal again"):
            return
        self._run("tpm-reseal", "Sealing the TPM protector again", "seal the TPM protector again")

    def rotate(self) -> None:
        if not ask(self, "Replace the recovery key?",
                   "A new recovery key replaces the current one, which stops working. Back up the new key "
                   "afterwards; a device your organisation manages also sends it to the Control Plane. You are "
                   "asked for an administrator password.", "Replace"):
            return
        self._run("recovery-key-rotate", "Replacing the recovery key", "replace the recovery key",
                  then=self._offer_backup)

    def _offer_backup(self, outcome: jobs.Outcome) -> None:
        data = outcome.data if isinstance(outcome.data, dict) else {}
        if data.get("recovery_key_created") is False:
            return
        if ask(self, "Back up the recovery key now?", "Write it down or save it to a USB drive before you need it.",
               "Back up"):
            self.backup()

    def backup(self) -> None:
        window = window_of(self)
        if window is None:
            return

        def shown(outcome: jobs.Outcome) -> None:
            data = outcome.data if isinstance(outcome.data, dict) else {}
            key = data.pop("recovery_key", "") if outcome.ok else ""
            if not outcome.ok:
                if not outcome.auth_denied:
                    self.show_error(de.outcome_text(outcome))
                return
            if not de.KEY_RE.fullmatch(key or "") or not de.KEY_ID_RE.fullmatch(str(data.get("key_id", ""))):
                self.show_error("The system helper did not return a recovery key.")
                return
            dialog = BackupDialog(self, key, data["key_id"], str(data.get("created_at") or ""), root=self.root)
            key = ""
            dialog.open()

        self.clear_error()
        if not window.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("recovery-key-show",), "Showing the recovery key",
                                              self.page), shown):
            self.show_error(window.jobs.busy_reason() or "Another operation is running.")


SECTIONS = (DeviceEncryptionSection,)
