"""Boswas Update: automatic updates, pending updates, check and install now; then Update history and Advanced
options as cards (their sections are in ui/settings/updates.py).

Pending updates are simulated by APT as the desktop user from the package
lists already on the device (an APT simulation, read-only). Checking
for updates (boswas-sysops apt-refresh) and installing them (apt-upgrade,
which never removes packages) are administrator operations: each starts only
after a click and a confirmation, and polkit asks for authorization.

Pause updates: automatic updates held back for one to five weeks (boswas-sysops
update-pause with the day they resume), and Resume updates (update-resume).
The page shows the pause from the helper's world-readable file
(updatepause.py), so looking needs no password; the pause ends by itself on
its day (boswas-update-resume.timer). Checking and installing by hand stay
possible while paused, and the question before installing says so. Where an
organisation's policy shortens the longest pause or forbids pausing, the
choices follow it and the card says so.
"""

from __future__ import annotations

import boswas_fluent as fluent
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QHeaderView, QPushButton, QTreeWidget, QTreeWidgetItem

from .. import commands, jobs, updatepause
from .. import viewmodel as vm
from .base import Page
from .common import SP, Card, ChoiceBox, InfoGrid, SummaryCard, icon, muted_label, plain_label
from .jobs import JobPanel

MAX_ROWS = 500
PAUSE_TEXT = ("Hold automatic updates back for a while, for a journey or a presentation. Until the day you choose "
              "this device installs no updates by itself, security updates included; you can still install them "
              "here. Automatic updates resume by themselves on that day.")


def plan_text(plan, error: str | None, loading: bool) -> str:
    if plan is None:
        if error:
            return f"Pending updates could not be determined: {vm.one_line(error, 300)}"
        return "Looking for pending updates…" if loading else "Pending updates are not known yet."
    count = len(plan.upgrades)
    if not count:
        return ("No updates are pending in the package lists on this device. Choose Check for Updates to download "
                "the latest lists.")
    security = plan.security_count
    text = f"{count} update{'s' if count != 1 else ''} pending"
    if security:
        text += f", {security} of them security update{'s' if security != 1 else ''}"
    new = sum(1 for u in plan.upgrades if u.new_install)
    if new:
        text += f"; {new} new package{'s' if new != 1 else ''} will be installed as dependencies"
    if plan.held_back:
        text += f"; {plan.held_back} kept back (they would remove other packages)"
    return text + "."


QT_COLUMN_WIDTH = 100          # QHeaderView's default section size at the normal text size


class UpdatesPage(Page):
    data_keys = ("updates", "agent_config", "live", "upgradable", "programs")

    def _hold_headings(self) -> None:
        """No column of the list narrower than its heading: "New version" did not fit Qt's 100 px."""
        header = self.tree.header()
        header.setMinimumSectionSize(-1)                    # Qt's own least width, as when the list is built
        header.setMinimumSectionSize(max(header.sectionSizeHint(index) for index in range(4)))

    def fluent_text_size_changed(self) -> None:
        """The text size changed while the page is open: the headings of the list need another width, and the
        columns nobody gave one have Qt's width for a column at the new size (or the heading's, if that is
        more), as in a window opened now."""
        if not hasattr(self, "tree"):
            return                                          # not built yet
        header = self.tree.header()
        before, self._columns_for = self._columns_for, fluent.theme().text_scale
        least, held = header.minimumSectionSize(), header.defaultSectionSize()
        widths = {column: header.sectionSize(column) for column in (1, 2)}
        self._hold_headings()
        # Qt's width for a column, as the toolkit scales it with the text size. The headings' least width of the
        # size before held it up where the text became smaller: given again, now that they need less.
        default = QT_COLUMN_WIDTH * self._columns_for // 100
        header.setDefaultSectionSize(default)
        # What a column nobody gave a width had: Qt's of the size before, or what the toolkit made of that.
        untouched = {max(least, QT_COLUMN_WIDTH * before // 100), max(least, default), held, default}
        for column, width in widths.items():
            if width in untouched:
                header.resizeSection(column, max(header.minimumSectionSize(), default))

    def build(self) -> None:
        jobs_ = self.window_.jobs
        self.summary = SummaryCard(self.content)
        self.check_button = QPushButton("Check for Updates", self.summary)
        self.check_button.setIcon(icon("view-refresh", fallback=SP.SP_BrowserReload))
        self.check_button.setAccessibleDescription("Downloads the latest package lists (administrator rights)")
        self.check_button.clicked.connect(self.check)
        self.install_button = QPushButton("Install Updates…", self.summary)
        self.install_button.setIcon(icon("system-software-update", "download", fallback=SP.SP_ArrowDown))
        self.install_button.setAccessibleDescription("Installs the pending updates (administrator rights)")
        self.install_button.clicked.connect(self.install)
        self.summary.actions.addWidget(self.check_button)
        self.summary.actions.addWidget(self.install_button)
        self.body.addWidget(self.summary)
        self.panel = JobPanel(self.info.key, jobs_, self.content)
        self.body.addWidget(self.panel)

        self.pause_card = Card("Pause updates", self.content)
        self.pause_text = plain_label(PAUSE_TEXT, wrap=True, parent=self.pause_card)
        self.pause_limit = muted_label("", parent=self.pause_card)
        self.pause_length = ChoiceBox(self.pause_card)
        self.pause_length.setAccessibleName("Pause updates for")
        self.pause_length.currentIndexChanged.connect(self._pause_chosen)
        self.pause_until = plain_label("", wrap=True, parent=self.pause_card)
        self.pause_button = QPushButton("Pause Updates…", self.pause_card)
        self.pause_button.setAccessibleDescription("Holds automatic updates back until the day shown "
                                                   "(administrator rights)")
        self.pause_button.clicked.connect(self.pause)
        self.resume_button = QPushButton("Resume Updates…", self.pause_card)
        self.resume_button.setAccessibleDescription("Ends the pause now (administrator rights)")
        self.resume_button.clicked.connect(self.resume)
        pause_row = QHBoxLayout()
        pause_row.setSpacing(8)
        pause_row.addWidget(self.pause_length)
        pause_row.addWidget(self.pause_button)
        pause_row.addWidget(self.resume_button)
        pause_row.addStretch(1)
        self.pause_card.addWidget(self.pause_text)
        self.pause_card.addWidget(self.pause_until)
        self.pause_card.addLayout(pause_row)
        self.pause_card.addWidget(self.pause_limit)
        self.body.addWidget(self.pause_card)
        self.add_subpages("More options")

        self.pending = Card("Pending updates", self.content)
        self.pending_text = plain_label("", wrap=True, parent=self.pending)
        self.tree = QTreeWidget(self.pending)
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Package", "Installed", "New version", "Type"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tree.setAccessibleName("Pending updates")
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self._columns_for = fluent.theme().text_scale       # the text size the columns have their widths for
        self._hold_headings()
        self.tree.setMinimumHeight(160)
        self.pending.addWidget(self.pending_text)
        self.pending.addWidget(self.tree)
        self.body.addWidget(self.pending)

        self.details = Card("Details", self.content)
        self.grid = InfoGrid(self.details)
        self.details.addWidget(self.grid)
        self.body.addWidget(self.details)
        self.log_card = Card("Recent automatic updates", self.content)
        self.log = plain_label("", wrap=True, selectable=True, parent=self.log_card)
        self.log_note = muted_label("", parent=self.log_card)
        self.log_card.addWidget(self.log)
        self.log_card.addWidget(self.log_note)
        self.body.addWidget(self.log_card)
        jobs_.changed.connect(self._buttons)

    # --- data ---
    def plan(self):
        return self.store.value("upgradable")

    def pause_state(self) -> updatepause.State:
        """The pause as the backend read it (not paused, and nothing to choose, until it has)."""
        doc = self.store.value("updates")
        pause = doc.get("pause") if isinstance(doc, dict) else None
        try:
            return updatepause.State(**pause) if isinstance(pause, dict) else updatepause.State(max_days=0)
        except TypeError:
            return updatepause.State(max_days=0)

    def _render_pause(self) -> None:
        state = self.pause_state()
        known = isinstance(self.store.value("updates"), dict)
        chosen = self.pause_length.currentText()
        self.pause_length.blockSignals(True)
        self.pause_length.clear()
        for label, day in updatepause.choices(0 if state.paused else state.max_days):
            self.pause_length.addItem(label, day)
        index = self.pause_length.findText(chosen)
        self.pause_length.setCurrentIndex(index if index >= 0 else 0)
        self.pause_length.blockSignals(False)
        can_pause = known and not state.paused and self.pause_length.count() > 0
        self.pause_length.setVisible(can_pause)
        self.pause_button.setVisible(can_pause)
        self.resume_button.setVisible(state.paused)
        if state.paused:
            day = vm.pause_day(state.until)
            text = (f"Automatic updates are paused until {day}." if day and not state.over else
                    "Automatic updates are paused. " + vm.UPDATES_PAUSE_OVER)
            by = vm.pause_by(state.to_dict())
            self.pause_text.setText(text + (f" {by}." if by else ""))
        else:
            self.pause_text.setText(PAUSE_TEXT)
        self.pause_limit.setText(state.limit)
        self.pause_limit.setVisible(bool(state.limit))
        self._pause_chosen()

    def _pause_chosen(self, _index: int = 0) -> None:
        day = vm.pause_day(self.pause_length.currentData())
        shown = bool(day) and not self.pause_length.isHidden()
        self.pause_until.setText(f"Updates would resume on {day}." if shown else "")
        self.pause_until.setVisible(shown)

    def render(self) -> None:
        result = self.store.get("updates")
        if result is None:
            self.summary.set_summary(vm.Summary(vm.CHECKING, "Reading the update settings…", ""))
        else:
            settings = vm.device_settings(self.store.value("agent_config"))
            view = vm.updates_view(result.value if result.ok else None, settings.get("UPDATE_POLICY"),
                                   self.store.value("live") is True)
            self.summary.set_summary(view.summary)
            self.grid.set_rows(view.rows)
            self.log.setText("\n".join(view.log_lines))
            self.log.setVisible(bool(view.log_lines))
            self.log_note.setText(view.log_note)
            self.log_note.setVisible(bool(view.log_note))
        plan = self.plan()
        self.pending_text.setText(plan_text(plan, self.store.error("upgradable"), self.store.loading("upgradable")))
        self.tree.clear()
        for upgrade in (plan.upgrades if plan is not None else ())[:MAX_ROWS]:
            item = QTreeWidgetItem([upgrade.name, upgrade.old or "Not installed", upgrade.new,
                                    "Security" if upgrade.security else ("New dependency" if upgrade.new_install
                                                                         else "Update")])
            item.setToolTip(2, upgrade.origins)
            self.tree.addTopLevelItem(item)
        self.tree.setVisible(plan is not None and bool(plan.upgrades))
        self._render_pause()
        self._buttons()

    def _buttons(self) -> None:
        jobs_ = self.window_.jobs
        busy = jobs_.busy()
        available = (self.store.value("programs") or {}).get("admin", True)
        plan = self.plan()
        self.check_button.setEnabled(not busy and available)
        self.install_button.setEnabled(not busy and available and plan is not None and bool(plan.upgrades))
        reason = jobs_.busy_reason() if busy else ("" if available else
                                                   commands.NO_ADMIN)
        self.check_button.setToolTip(reason or "Download the latest package lists")
        if not reason and (plan is None or not plan.upgrades):
            self.install_button.setToolTip("There are no pending updates to install.")
        else:
            self.install_button.setToolTip(reason or "Install the pending updates")
        self.pause_length.setEnabled(not busy and available)
        self.pause_button.setEnabled(not busy and available and self.pause_length.count() > 0)
        self.resume_button.setEnabled(not busy and available)
        self.pause_button.setToolTip(reason or "Hold automatic updates back until the day shown")
        self.resume_button.setToolTip(reason or "Let automatic updates install again now")

    # --- actions ---
    def check(self) -> None:
        if not self.window_.ask("Check for updates?",
                                "Boswas OS downloads the latest package lists from its signed repositories. Nothing "
                                "is installed. You are asked for an administrator password.", "Check Now"):
            return
        self.window_.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("apt-refresh",), "Checking for updates", self.info.key),
                                self._job_done)

    def install(self) -> None:
        plan = self.plan()
        if plan is None or not plan.upgrades:
            return
        count = len(plan.upgrades)
        text = (f"{count} package{'s are' if count != 1 else ' is'} updated"
                + (f", including {plan.security_count} security update{'s' if plan.security_count != 1 else ''}"
                   if plan.security_count else "") + ". Packages are only upgraded or added, never removed. "
                "You are asked for an administrator password.")
        if self.store.value("live") is True:
            text += " In this live session the updates are lost when you shut down."
        pause = self.pause_state()
        if pause.paused:
            day = vm.pause_day(pause.until)
            text += (f" Automatic updates are paused until {day}" if day and not pause.over else
                     " Automatic updates are paused") + ": installing now does not end the pause."
        if not self.window_.ask("Install updates?", text, "Install Updates"):
            return
        self.window_.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("apt-upgrade",), "Installing updates", self.info.key),
                                self._job_done)

    def pause(self) -> None:
        day = self.pause_length.currentData()
        shown = vm.pause_day(day)
        if self.pause_state().paused or not shown:
            return
        if not self.window_.ask(f"Pause updates until {shown}?",
                                "Until that day this device installs no updates by itself, security updates "
                                "included. You can still check for updates and install them on this page, and "
                                "resume at any time. Automatic updates resume by themselves on that day. You are "
                                "asked for an administrator password.", "Pause Updates"):
            return
        self.window_.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("update-pause", day), "Pausing updates", self.info.key),
                                self._job_done)

    def resume(self) -> None:
        if not self.pause_state().paused:
            return
        if not self.window_.ask("Resume automatic updates?",
                                "This device installs security updates by itself again, from its next daily run. "
                                "You are asked for an administrator password.", "Resume Updates"):
            return
        self.window_.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("update-resume",), "Resuming updates", self.info.key),
                                self._job_done)

    def _job_done(self, outcome: jobs.Outcome) -> None:
        self.store.request("upgradable", force=True)
        self.store.request("updates", force=True)
