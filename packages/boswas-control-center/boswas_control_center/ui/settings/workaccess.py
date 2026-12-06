"""Accounts > Access work or school: this device's work or school domain, as Windows' Access work or school has it.

Page "work", section "Work or school account":

  not connected   "Add a work or school account" with Connect…, which opens the connect dialog
  connected       "Connected to DOMAIN", opened like Windows' account entry, with its rows:
                  Connection        Check (sysops realm-status: read-only, no password) lists whether the
                                    domain answers, whether the sign-in service is online and when it last
                                    updated from the domain
                  Who can sign in   everyone in the domain, only the users and groups listed, or nobody of
                                    it; Apply runs sysops realm-permit (administrator)
                  Disconnect        after a question, sysops realm-leave (administrator)
  always          what can be joined: Active Directory (also Samba AD and Microsoft Entra Domain Services) and
                  FreeIPA, and why Microsoft Entra ID accounts reach the device through Entra Domain Services

The connect dialog asks for the domain, an account that may join devices, its password and, optionally,
the organisational unit and the computer name. Join first finds the domain (sysops realm-discover,
read-only): what it is, and the software this device still needs, which Install adds (sysops apt-install).
Then sysops realm-join runs with the password written to the helper's standard input; polkit asks for an
administrator of this device before the helper starts. The password is in the dialog's box and in the
operation's JobSpec only: never on a command line, in a message or in a log.

Reading (`realm list`, unprivileged, and /var/lib/boswas/identity/domain.conf) runs on a worker thread when
the page is shown; nothing changes without a click, and administrator operations first ask a question.
"""

from __future__ import annotations

import boswas_fluent as fluent
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QLineEdit, QVBoxLayout, QWidget

from ... import commands, jobs
from ... import workaccess as wa
from ..jobs import JobPanel
from . import context
from .accounts import FormDialog
from .system import ToolSection
from .widgets import ask, step_card, window_of

ICON = "network-workgroup"
SECTION_KEYWORDS = ("work", "school", "domain", "active directory", "entra", "azure", "freeipa", "kerberos",
                    "join", "connect", "disconnect", "sso", "single sign-on", "who can sign in", "sign in",
                    "organisational unit", "realm", "ldap")


class ConnectDialog(FormDialog):
    """The domain, the account that joins the device, its password; optionally the organisational unit and name.

    ``submitted(domain, user, password, ou, computer)`` is emitted when every field is fine. The owner
    answers with ``fail(text, field)``, ``offer_install(packages)`` or closes the dialog.
    """

    submitted = Signal(str, str, str, str, str)
    install_requested = Signal(list)

    def __init__(self, parent: QWidget):
        super().__init__(parent, "Connect to a work or school domain",
                         "Type your organisation's domain and an account that may join devices to it. You are then "
                         "asked for the password of an administrator of this device.", "Join")
        self.domain = self.add_field("Domain", QLineEdit(self))
        self.domain.setPlaceholderText("corp.example.com")
        self.user = self.add_field("Account that joins this device", QLineEdit(self))
        self.user.setPlaceholderText("admin or admin@corp.example.com")
        self.password = self.add_field("Password of that account", fluent.PasswordBox(self))
        self.password.setMaxLength(wa.MAX_PASSWORD_BYTES)
        self.ou = self.add_field("Organisational unit (optional)", QLineEdit(self))
        self.ou.setPlaceholderText("OU=Laptops,DC=corp,DC=example,DC=com")
        self.computer = self.add_field("Computer name in the domain (optional)", QLineEdit(self))
        self.computer.setPlaceholderText("Up to 15 letters, digits and hyphens")
        self.computer.setMaxLength(15)
        self.missing: list[str] = []
        for field in (self.domain, self.user, self.password, self.ou, self.computer):
            field.textChanged.connect(self._edited)
        self.finish_layout()
        self.install_button = self.problem.set_action("Install")
        if self.install_button is not None:
            self.install_button.clicked.connect(lambda: self.install_requested.emit(list(self.missing)))
        self._show_install(False)

    def submit(self) -> None:
        if self.busy_now:
            return
        domain, user = self.domain.text().strip().lower(), self.user.text().strip()
        password, ou, computer = self.password.text(), self.ou.text().strip(), self.computer.text().strip()
        for problem, field in ((wa.domain_problem(domain), self.domain), (wa.user_problem(user), self.user),
                               (wa.password_problem(password), self.password), (wa.ou_problem(ou), self.ou),
                               (wa.computer_problem(computer), self.computer)):
            if problem:
                self.fail(problem, field)
                return
        self.missing = []
        self._show_install(False)
        self.set_busy(True, f"Looking for {domain}…")
        self.submitted.emit(domain, user, password, ou, computer)

    def _edited(self, _text: str = "") -> None:
        """A field was changed: what was wrong with the last attempt no longer stands (Install stays for the domain)."""
        if not self.busy_now and not self.missing:
            self.problem.hide()

    def offer_install(self, packages: list[str], text: str) -> None:
        """The domain needs software this device does not have: say so, with Install."""
        self.missing = list(packages)
        self.fail(text, self.domain)
        self._show_install(True)

    def _show_install(self, shown: bool) -> None:
        if self.install_button is not None:
            self.install_button.setVisible(shown)


class WorkAccountSection(ToolSection):
    page = "work"
    title = "Work or school account"
    order = 10
    keywords = SECTION_KEYWORDS

    def __init__(self, parent: QWidget | None = None, *, runner=None, root: str | None = None):
        super().__init__(parent)
        self.runner = runner or context.runner()
        self.root = context.root if root is None else root
        self.state: wa.WorkState | None = None
        self.status: wa.Status | None = None
        self.dialog: ConnectDialog | None = None
        self.panel: JobPanel | None = None

        self.connect_button = fluent.Button("Connect…", self, accent=True)
        self.connect_button.setAccessibleName("Connect to a work or school domain")
        self.connect_button.clicked.connect(self.connect_domain)
        self.add_card = self.add(fluent.SettingsCard(
            "Add a work or school account", "Sign in to this device with an account of your organisation's "
            "domain, and use its web sites and file shares without signing in again.", fluent.icon(ICON),
            self.connect_button, self))

        self.account = self.add(fluent.SettingsExpander("Connected to the domain", "", fluent.icon(ICON), None, self,
                                                        expanded=True))
        self.check_button = fluent.Button("Check", self.account)
        self.check_button.setAccessibleName("Check the connection to the domain")
        self.check_button.clicked.connect(self.check)
        self.connection_row = self.account.add_row(
            "Connection", "Whether the domain answers and the sign-in service is online", self.check_button)
        self.status_box = QWidget(self.account.content)
        self.status_layout = QVBoxLayout(self.status_box)
        self.status_layout.setContentsMargins(0, 0, 0, 0)
        self.status_layout.setSpacing(0)
        self.account.add_widget(self.status_box)

        self.mode = QComboBox(self.account)
        for mode in wa.MODES:
            self.mode.addItem(wa.MODE_LABELS[mode], mode)
        self.mode.setAccessibleName("Who can sign in")
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.permit_row = self.account.add_row("Who can sign in", "", self.mode)
        self.names = QWidget(self.account.content)
        names = QVBoxLayout(self.names)
        names.setContentsMargins(16, 8, 16, 12)
        names.setSpacing(4)
        self.users = QLineEdit(self.names)
        self.users.setPlaceholderText("alice, bob")
        self.users.setAccessibleName("Users who may sign in")
        self.groups = QLineEdit(self.names)
        self.groups.setPlaceholderText("Laptop Users")
        self.groups.setAccessibleName("Groups whose members may sign in")
        for label, field in (("Users (separated by commas)", self.users),
                             ("Groups (separated by commas)", self.groups)):
            caption = fluent.Label(label, "body", self.names)
            caption.setBuddy(field)
            names.addWidget(caption)
            names.addWidget(field)
        self.account.add_widget(self.names)
        self.apply_button = fluent.Button("Apply", self.account)
        self.apply_button.setAccessibleName("Apply who can sign in")
        self.apply_button.clicked.connect(self.apply_permit)
        self.apply_row = self.account.add_row("", "Changing who can sign in needs an administrator of this device.",
                                              self.apply_button)
        self.disconnect_button = fluent.Button("Disconnect…", self.account)
        self.disconnect_button.setAccessibleName("Disconnect from the domain")
        self.disconnect_button.clicked.connect(self.disconnect_domain)
        self.disconnect_row = self.account.add_row(
            "Disconnect from the domain", "Accounts of the domain can then no longer sign in to this device; "
            "their files stay on it.", self.disconnect_button)

        self.unavailable = self.add(fluent.SettingsCard("Not available on this device", wa.NOT_INSTALLED,
                                                        fluent.icon("dialog-information-symbolic"), None, self))
        self.panel_holder = self.add(QWidget(self))
        self.panel_holder.hide()
        self.help = self.add(fluent.SettingsCard("About work and school accounts", wa.HELP_TEXT,
                                                 fluent.icon("help-about-symbolic"), None, self))
        for widget in (self.add_card, self.account, self.unavailable, self.names):
            widget.hide()

    # --- state ---
    def activate(self) -> None:
        window = window_of(self)
        if window is not None and self.panel is None:
            self.panel = JobPanel(self.page, window.jobs, self.panel_holder)
            layout = QVBoxLayout(self.panel_holder)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(self.panel)
            self.panel_holder.show()
            window.jobs.changed.connect(self._enable)
        super().activate()

    def read(self) -> wa.WorkState:
        return wa.read_state(self.runner, self.root)

    def show_state(self, state: wa.WorkState) -> None:
        changed = self.state is None or self.state.domain != state.domain
        self.state = state
        joined = state.joined
        self.unavailable.setVisible(not state.available)
        self.add_card.setVisible(state.available and not joined and not state.problem)
        self.account.setVisible(joined)
        self.show_notice(f"realmd did not answer ({state.problem}). It may still be starting." if state.problem
                         else "", "warning")
        if joined:
            domain = state.domain
            self.account.set_title(f"Connected to {domain.domain}")
            since = f" · joined {wa.readable_time(state.joined_at)}" if state.joined_at else ""
            self.account.header.set_description(f"{domain.software_name} domain {domain.realm or domain.domain.upper()}"
                                                f"{since}")
            self.permit_row.set_description(self._policy_text(domain))
            if changed:
                self._fill_permit(domain)
                self._show_status(None)
        self._enable()

    def _policy_text(self, domain: wa.Domain) -> str:
        if domain.login_policy == "none":
            return "Nobody from the domain; only the accounts of this device."
        if domain.login_policy == "listed":
            listed = [wa.short_name(n, domain.domain) for n in domain.permitted_users] + list(domain.permitted_groups)
            return "Only " + (", ".join(listed[:6]) + (" and others" if len(listed) > 6 else "") if listed
                              else "the users and groups listed")
        return "Everyone in the domain."

    def _fill_permit(self, domain: wa.Domain) -> None:
        mode = domain.login_policy or "all"
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(max(0, self.mode.findData(mode)))
        self.mode.blockSignals(False)
        self.users.setText(", ".join(wa.short_name(n, domain.domain) for n in domain.permitted_users))
        self.groups.setText(", ".join(wa.short_name(n, domain.domain) for n in domain.permitted_groups))
        self._mode_changed()

    def _mode_changed(self, _index: int = 0) -> None:
        self.names.setVisible(self.mode.currentData() == "listed")

    def _enable(self) -> None:
        window = window_of(self)
        admin = self.runner.available(commands.EXECUTABLES[commands.ADMIN_TOOL])
        busy = window is not None and window.jobs.busy()
        why = (window.jobs.busy_reason() if busy else "") or ("" if admin else commands.NO_ADMIN) or \
            ("" if window is not None else "Not available here.")
        for button in (self.connect_button, self.check_button, self.apply_button, self.disconnect_button):
            button.setEnabled(not why and not self.busy)
            button.setToolTip(why)
        if self.dialog is not None and not self.dialog.busy_now:
            self.dialog.primary_button.setEnabled(not busy)

    def set_enabled(self, enabled: bool) -> None:
        self._enable()

    # --- connection status ---
    def _show_status(self, status: wa.Status | None) -> None:
        self.status = status
        while self.status_layout.count():
            item = self.status_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for state, title, detail in (status.rows if status else []):
            card = step_card(state, title, detail, self.status_box)
            self.status_layout.addWidget(card)
        self.status_box.setVisible(bool(status and status.rows))

    def check(self) -> None:
        window = window_of(self)
        if window is None:
            return

        def done(outcome: jobs.Outcome) -> None:
            if outcome.ok:
                self._show_status(wa.status_from(outcome.data, outcome.message))
                self.show_notice(outcome.message, "success" if outcome.data.get("reachable") else "warning")
            else:
                self.show_error(wa.outcome_text(outcome))

        window.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("realm-status",), "Checking the connection to the domain",
                                       self.page), done)

    # --- who can sign in ---
    def apply_permit(self) -> None:
        window = window_of(self)
        if window is None or self.state is None or not self.state.joined:
            return
        domain = self.state.domain.domain
        mode = self.mode.currentData()
        users, groups = (wa.split_names(self.users.text()), wa.split_names(self.groups.text())) if mode == "listed" \
            else ([], [])
        if mode == "listed":
            problem = wa.names_problem(users, groups)
            if problem:
                self.show_error(problem)
                return
        summary = {"all": f"Every user of {domain} will be able to sign in to this device.",
                   "none": f"No user of {domain} will be able to sign in to this device; its own accounts still "
                           "can.",
                   "listed": f"Only these users and members of these groups of {domain} will be able to sign in: "
                             f"{', '.join(users + groups)}."}[mode]
        if not ask(self, "Change who can sign in?", f"{summary} You are asked for an administrator password.",
                   "Apply"):
            return
        self.clear_error()
        window.jobs.start(jobs.JobSpec(jobs.SYSOPS, wa.permit_words(domain, mode, users, groups),
                                       "Changing who can sign in", self.page), self._after)

    # --- disconnect ---
    def disconnect_domain(self) -> None:
        window = window_of(self)
        if window is None or self.state is None or not self.state.joined:
            return
        domain = self.state.domain.domain
        if not ask(self, f"Disconnect from {domain}?",
                   "Accounts of the domain can no longer sign in to this device, also those signed in on it now "
                   "once they sign out. Their files stay on the device. The device's account stays in the domain "
                   "until its administrator deletes it. You are asked for an administrator password.",
                   "Disconnect"):
            return
        self.clear_error()
        window.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("realm-leave", domain), f"Disconnecting from {domain}",
                                       self.page), self._after)

    def _after(self, outcome: jobs.Outcome) -> None:
        if outcome.ok:
            self.show_notice(outcome.message, "success")
        elif not outcome.auth_denied:
            self.show_error(wa.outcome_text(outcome))
        self.reload()

    # --- connect ---
    def connect_domain(self) -> None:
        if window_of(self) is None or self.dialog is not None:
            return
        dialog = ConnectDialog(self)
        dialog.submitted.connect(self._find_then_join)
        dialog.install_requested.connect(self._install_missing)

        def closed(_result=None) -> None:
            if self.dialog is dialog:
                self.dialog = None
            dialog.deleteLater()

        dialog.finished.connect(closed)
        self.dialog = dialog
        dialog.open()

    def _find_then_join(self, domain: str, user: str, _password: str, ou: str, computer: str) -> None:
        window, dialog = window_of(self), self.dialog
        if window is None or dialog is None:
            return

        def found(outcome: jobs.Outcome) -> None:
            if self.dialog is not dialog:
                return
            data = outcome.data
            if not outcome.ok:
                dialog.fail(wa.outcome_text(outcome), dialog.domain)
            elif not data.get("supported", False):
                dialog.fail(outcome.message, dialog.domain)
            elif data.get("missing_packages"):
                dialog.offer_install([p for p in data["missing_packages"] if commands.valid_package(p)],
                                     outcome.message + " Install it, then join again.")
            else:
                # Read from the dialog's box only now: this callback is kept with the finished discovery (its
                # Try Again), so it must not hold the password itself.
                secret = dialog.password.text()
                problem = wa.password_problem(secret)
                if problem:
                    dialog.fail(problem, dialog.password)
                    return
                dialog.set_busy(True, f"Joining {domain}…")
                spec = jobs.JobSpec(jobs.SYSOPS, wa.join_words(domain, user, ou, computer), f"Joining {domain}",
                                    self.page, secret=secret)
                if not window.jobs.start(spec, joined):
                    dialog.fail(window.jobs.busy_reason() or "Another operation is running.")

        def joined(outcome: jobs.Outcome) -> None:
            if self.dialog is not dialog:
                return
            if outcome.ok:
                dialog.done(fluent.ContentDialog.Result.PRIMARY)
                self.show_notice(outcome.message, "success")
                self.reload()
                return
            reason = outcome.data.get("reason", "")
            if reason == "credentials":
                dialog.password.clear()
            dialog.fail(wa.outcome_text(outcome), {"credentials": dialog.password, "permission": dialog.user,
                                                   "unreachable": dialog.domain}.get(reason))

        if not window.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("realm-discover", domain), f"Looking for {domain}",
                                              self.page), found):
            dialog.fail(window.jobs.busy_reason() or "Another operation is running.")

    def _install_missing(self, packages: list[str]) -> None:
        window, dialog = window_of(self), self.dialog
        names = [p for p in packages if commands.valid_package(p)][:commands.MAX_PACKAGES]
        if window is None or dialog is None or not names:
            return
        dialog.set_busy(True, "Installing…")

        def installed(outcome: jobs.Outcome) -> None:
            if self.dialog is not dialog:
                return
            if outcome.ok:
                dialog.set_busy(False)
                dialog.missing = []
                dialog._show_install(False)
                dialog.problem.show_message("info", "Installed. Select Join to continue.")
            else:
                dialog.fail(wa.outcome_text(outcome))

        if not window.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("apt-install", *names),
                                              "Installing the software for the domain", self.page), installed):
            dialog.fail(window.jobs.busy_reason() or "Another operation is running.")


SECTIONS = (WorkAccountSection,)
