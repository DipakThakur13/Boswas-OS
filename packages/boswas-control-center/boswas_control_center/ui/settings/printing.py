"""Bluetooth & devices > Printers & scanners: the printers and scanners of this computer, as in Windows 11.

Page "printers":
  Printers   "Add a printer": the printers found on the network and on USB
             (driverless ones at once; "Search" asks CUPS's backends through
             cups-pk-helper, which asks for an administrator), or one typed
             by its address; driverless printing first, else a driver chosen
             from CUPS's list (suggestions for the printer's make and model,
             and a search of all drivers); a name. Adding asks cups-pk-helper
             (administrator): the printer is added, enabled, accepts jobs and
             is never shared.
             Each printer: its state, connection and queue; "Open queue"
             lists the documents (lpq) and cancels one (cups-pk-helper:
             one's own documents without a question, other people's with an
             administrator's password); "Set as default" (the user's own
             default, lpoptions -d); "Print a test page" (CUPS's own page);
             "Remove" (cups-pk-helper, administrator).
             Printers found on the network that were not added are listed
             with "Add" (they print without being added, too: CUPS makes a
             queue for them while they are used).
             Without CUPS: "Install printing support" (the image has it;
             this is for systems where it was removed).
  Scanners   the scanners SANE finds (scanimage -L through sane-airscan and
             SANE's own backends), and "Open Scanner" (boswas-scanner).
             Barcode scanners need nothing: they type like a keyboard.

Reading happens on a worker thread when the page is shown, again every few
seconds while it is visible; nothing is changed without a click.
"""

from __future__ import annotations

import boswas_fluent as fluent
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QScrollArea, QVBoxLayout, QWidget)

from ... import commands, jobs, peripherals, printing, probes
from ...errors import CommandFailed, CommandUnavailable, Failed, user_message
from ..jobs import JobPanel
from . import context
from .system import READ_TIMEOUT, ToolSection, tool_failure
from .widgets import Busy, RowList, ask, window_of

PRINT_TIMEOUT = 60.0
ADMIN_TIMEOUT = 200.0           # cups-pk-helper waits for polkit's question, then for CUPS (a driverless printer
DEVICES_TIMEOUT = 130.0         # is asked for its capabilities when it is added)
DRIVERS_TIMEOUT = 90.0
SCAN_LIST_TIMEOUT = 40.0        # scanimage -L waits for network scanners to answer
CUPS_WEB = "http://localhost:631/"


def _admin_call(runner, method: str, *values) -> str:
    """One cups-pk-helper call; returns "" or raises Failed with the service's own words."""
    command = commands.cups_admin_argv(method, *values)
    result = runner.run(command, DEVICES_TIMEOUT if method == "DevicesGet" else ADMIN_TIMEOUT)
    if result.code != 0:
        detail = " ".join((result.stderr or result.stdout or "").split())
        lowered = detail.casefold()
        if "not authorized" in lowered or "notauthorized" in lowered or "dismissed" in lowered:
            raise Failed("An administrator did not allow this change.")
        if "serviceunknown" in lowered or "was not provided by any .service" in lowered:
            raise Failed("Printer administration is not available (the package cups-pk-helper is not installed).")
        raise Failed(f"The printing service refused ({detail[:240] or f'exit code {result.code}'}).")
    if method == "DevicesGet":
        return result.stdout
    error = printing.busctl_error(result.stdout)
    if error:
        raise Failed(f"CUPS refused: {error}")
    return ""


def add_printer(runner, name: str, uri: str, driver: str, description: str) -> None:
    """Add a printer through cups-pk-helper and make it usable: enabled, accepting jobs, not shared."""
    _admin_call(runner, "PrinterAdd", name, uri, driver, description[:commands.CUPS_INFO_MAX], "")
    _admin_call(runner, "PrinterSetEnabled", name, True)
    _admin_call(runner, "PrinterSetAcceptJobs", name, True, "")
    _admin_call(runner, "PrinterSetShared", name, False)


class AddPrinterDialog(fluent.ContentDialog):
    """Choose a printer (found, searched for, or by its address), its driver and its name; then Add."""

    submitted = Signal(str, str, str, str)          # name, device URI, driver, description

    def __init__(self, section: "PrintersSection"):
        super().__init__(section, "Add a printer", "Printers that support driverless printing need no driver. "
                         "Adding a printer needs an administrator's password.", primary="Add", close="Cancel")
        self.section = section
        self.candidates: list[tuple[str, str, bool, str]] = []        # (title, uri, driverless, model)
        self.drivers: list[printing.Driver] | None = None
        self.busy_now = False
        self.found = QListWidget(self)
        self.found.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.found.setMinimumHeight(120)
        self.found.setAccessibleName("Printers found")
        self.found.itemSelectionChanged.connect(self._selected)
        self.search_button = fluent.Button("Search USB and network", self, icon=fluent.icon("system-search-symbolic"))
        self.search_button.setAccessibleName("Search for printers on USB and the network (administrator)")
        self.search_button.clicked.connect(self.search)
        self.searching = Busy("Searching…", self)
        self.address = QLineEdit(self)
        self.address.setPlaceholderText("IP address or host name")
        self.address.setMinimumWidth(180)
        self.address.setAccessibleName("Printer address")
        self.protocol = QComboBox(self)
        for key, label in printing.ADDRESS_PROTOCOLS.items():
            self.protocol.addItem(label, key)
        self.protocol.setAccessibleName("How to connect")
        self.protocol.setToolTip("Driverless for most printers; Raw, port 9100 for label printers (Zebra and others) "
                                 "and network print servers")
        self.protocol.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.address_button = fluent.Button("Use this address", self)
        self.address_button.clicked.connect(self.use_address)
        self.driverless_label = fluent.Label("This printer prints without a driver (driverless printing).", "body",
                                             self, tone="secondary", wrap=True)
        self.choose_driver = fluent.HyperlinkButton("Choose a driver instead", self)
        self.choose_driver.clicked.connect(lambda: self._show_drivers(True))
        self.driver_search = fluent.SearchBox(self, placeholder="Search drivers, for example Brother HL-L2350DW")
        self.driver_search.textChanged.connect(self._fill_drivers)
        self.driver_list = QListWidget(self)
        self.driver_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.driver_list.setMinimumHeight(120)
        self.driver_list.setAccessibleName("Drivers")
        self.driver_list.itemSelectionChanged.connect(self._sync)
        self.drivers_busy = Busy("Reading the drivers…", self)
        self.name_box = QLineEdit(self)
        self.name_box.setAccessibleName("Printer name")
        self.name_box.setMaxLength(100)
        self.name_box.textChanged.connect(self._sync)
        self.problem = fluent.InfoBar("error", parent=self, closable=False)
        self.problem.hide()
        self.busy = Busy("Adding the printer…", self)
        # The choices scroll inside the dialog when the window is too low for all of them.
        body = QWidget(self)
        form = QVBoxLayout(body)
        form.setContentsMargins(0, 0, 4, 0)
        form.setSpacing(8)
        address_row = QHBoxLayout()
        address_row.setSpacing(8)
        address_row.addWidget(self.address, 1)
        address_row.addWidget(self.protocol)
        protocol_row = QHBoxLayout()
        protocol_row.addWidget(self.address_button)
        protocol_row.addStretch(1)
        search_row = QHBoxLayout()
        search_row.addWidget(self.search_button)
        search_row.addWidget(self.searching)
        search_row.addStretch(1)
        for item in (fluent.Label("Printers found", "body-strong", body), self.found, search_row,
                     fluent.Label("Or add a printer by its address", "body-strong", body), address_row,
                     protocol_row,
                     fluent.Label("Driver", "body-strong", body), self.driverless_label, self.choose_driver,
                     self.driver_search, self.driver_list, self.drivers_busy,
                     fluent.Label("Name", "body-strong", body), self.name_box):
            if isinstance(item, QHBoxLayout):
                form.addLayout(item)
            else:
                form.addWidget(item)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        scroll.setMinimumHeight(220)
        self.scroll = scroll
        for widget in (scroll, self.problem, self.busy):
            self.content_layout.addWidget(widget)
        self.primary_button.clicked.disconnect()
        self.primary_button.clicked.connect(self.submit)
        self.drivers_shown = False
        self._show_drivers(False)
        self.search_button.setEnabled(section.can_administer())
        if not section.can_administer():
            self.search_button.setToolTip("Printer administration is not available (cups-pk-helper).")
        for dest in section.destinations:
            if not dest.added and printing.valid_device_uri(dest.device_uri):
                self.add_candidate(printing.display_name(dest.name), dest.device_uri, dest.driverless,
                                   printing.display_name(dest.name), f"{dest.connection or 'Network'} · driverless")
        self._sync()

    # --- the list of printers ---
    def add_candidate(self, title: str, uri: str, driverless: bool, model: str, detail: str = "") -> None:
        if any(candidate[1] == uri for candidate in self.candidates) or not printing.valid_device_uri(uri):
            return
        self.candidates.append((title, uri, driverless, model))
        item = QListWidgetItem(f"{title}  ·  {detail}" if detail else title)
        item.setData(Qt.ItemDataRole.UserRole, len(self.candidates) - 1)
        item.setToolTip(uri.split("?", 1)[0])           # never the serial number of a USB device
        self.found.addItem(item)

    def candidate(self) -> tuple[str, str, bool, str] | None:
        items = self.found.selectedItems()
        if not items:
            return None
        return self.candidates[int(items[0].data(Qt.ItemDataRole.UserRole))]

    def select_uri(self, uri: str) -> None:
        for row in range(self.found.count()):
            item = self.found.item(row)
            if self.candidates[int(item.data(Qt.ItemDataRole.UserRole))][1] == uri:
                self.found.setCurrentItem(item)
                return

    def search(self) -> None:
        if self.busy_now:
            return
        self.searching.set_busy(True)
        self.search_button.setEnabled(False)
        runner = self.section.runner

        def work():
            return printing.parse_devices(_admin_call(runner, "DevicesGet"))

        def done(devices) -> None:
            self.searching.set_busy(False)
            self.search_button.setEnabled(True)
            for device in devices:
                kind = "driverless" if device.driverless else "needs a driver"
                self.add_candidate(device.title or device.info or "Printer", device.uri, device.driverless,
                                   device.title or device.make_model, f"{device.connection or 'Printer'} · {kind}")
            if not devices:
                self.show_problem("No other printer was found. Check that it is switched on and connected, or "
                                  "add it by its address.")

        def failed(exc) -> None:
            self.searching.set_busy(False)
            self.search_button.setEnabled(True)
            self.show_problem(user_message(exc) if not isinstance(exc, ValueError) else str(exc))

        fluent.run_in_thread(work, done, failed)

    def use_address(self) -> None:
        try:
            uri = printing.address_uri(self.address.text(), self.protocol.currentData())
        except ValueError as exc:
            self.show_problem(str(exc))
            return
        self.problem.hide()
        host = self.address.text().strip()
        driverless = self.protocol.currentData() == "ipp"
        self.add_candidate(host, uri, driverless, host, "by address · " + ("driverless" if driverless else
                                                                         "needs a driver"))
        self.select_uri(uri)

    def _selected(self) -> None:
        chosen = self.candidate()
        if chosen is not None:
            title, _uri, driverless, model = chosen
            taken = [dest.name for dest in self.section.destinations if dest.added]
            self.name_box.setText(printing.suggest_name(model or title, taken))
            self._show_drivers(not driverless)
            if self.drivers_shown:
                self.driver_search.setText("")
                self._fill_drivers("")
        self._sync()

    # --- drivers ---
    def _show_drivers(self, show: bool) -> None:
        chosen = self.candidate()
        driverless = chosen is not None and chosen[2]
        self.drivers_shown = show or (chosen is not None and not driverless)
        self.driverless_label.setVisible(chosen is not None and driverless and not self.drivers_shown)
        self.choose_driver.setVisible(chosen is not None and driverless and not self.drivers_shown)
        for widget in (self.driver_search, self.driver_list):
            widget.setVisible(self.drivers_shown)
        if self.drivers_shown and self.drivers is None:
            self._load_drivers()
        elif self.drivers_shown:
            self._fill_drivers(self.driver_search.text())
        self._sync()

    def _load_drivers(self) -> None:
        if not self.section.runner.available(commands.EXECUTABLES["lpinfo"]):
            self.drivers = []
            self.show_problem("The list of drivers is not available (lpinfo, package cups-client).")
            return
        self.drivers_busy.set_busy(True)
        runner = self.section.runner

        def work():
            result = runner.run(commands.argv("lpinfo", "-m"), DRIVERS_TIMEOUT)
            if result.code != 0:
                raise tool_failure("Reading the drivers", result)
            return printing.parse_drivers(result.stdout)

        def done(drivers) -> None:
            self.drivers = drivers
            self.drivers_busy.set_busy(False)
            self._fill_drivers(self.driver_search.text())

        def failed(exc) -> None:
            self.drivers = []
            self.drivers_busy.set_busy(False)
            self.show_problem(user_message(exc))

        fluent.run_in_thread(work, done, failed)

    def _fill_drivers(self, query: str) -> None:
        self.driver_list.clear()
        if not self.drivers:
            self._sync()
            return
        chosen = self.candidate()
        if query.strip():
            shown = printing.search_drivers(self.drivers, query)
        else:
            model = chosen[3] if chosen is not None else ""
            shown = printing.rank_drivers(self.drivers, model, driverless=bool(chosen and chosen[2]))
            if not shown:
                shown = printing.search_drivers(self.drivers, model.split(" ", 1)[0] if model else "", 60)
        for driver in shown:
            item = QListWidgetItem(driver.description)
            item.setData(Qt.ItemDataRole.UserRole, driver.name)
            item.setToolTip(driver.name)
            self.driver_list.addItem(item)
        if self.driver_list.count():
            self.driver_list.setCurrentRow(0)
        self._sync()

    def driver(self) -> str:
        chosen = self.candidate()
        if chosen is not None and chosen[2] and not self.drivers_shown:
            return printing.EVERYWHERE
        items = self.driver_list.selectedItems()
        return str(items[0].data(Qt.ItemDataRole.UserRole)) if items else ""

    def driver_description(self) -> str:
        items = self.driver_list.selectedItems()
        return items[0].text() if items and self.drivers_shown else ""

    # --- adding ---
    def _sync(self) -> None:
        ready = (self.candidate() is not None and bool(self.driver())
                 and printing.valid_printer_name(self.name_box.text().strip()))
        self.primary_button.setEnabled(ready and not self.busy_now)

    def show_problem(self, text: str) -> None:
        self.problem.show_message("error", text)

    def submit(self) -> None:
        chosen = self.candidate()
        name = self.name_box.text().strip()
        if chosen is None:
            self.show_problem("Choose a printer.")
            return
        if not printing.valid_printer_name(name):
            self.show_problem("A printer name has letters, digits and . _ @ + - only, without spaces.")
            return
        if any(dest.name.casefold() == name.casefold() and dest.added for dest in self.section.destinations):
            self.show_problem(f"A printer named {name} exists already. Choose another name.")
            return
        driver = self.driver()
        if not driver:
            self.show_problem("Choose a driver.")
            return
        description = printing.clean(chosen[3] or chosen[0], commands.CUPS_INFO_MAX)
        self.submitted.emit(name, chosen[1], driver, description)

    def set_busy(self, busy: bool) -> None:
        self.busy_now = busy
        self.busy.set_busy(busy)
        if busy:
            self.problem.hide()
        for widget in (self.found, self.search_button, self.address, self.protocol, self.address_button,
                       self.driver_list, self.driver_search, self.name_box):
            widget.setEnabled(not busy)
        self._sync()

    def fail(self, text: str) -> None:
        self.set_busy(False)
        self.show_problem(text)


class QueueDialog(fluent.ContentDialog):
    """The documents waiting on one printer, each with Cancel."""

    def __init__(self, section: "PrintersSection", printer: str):
        super().__init__(section, f"{printing.display_name(printer)}: print queue", "", primary=None, close="Close")
        self.section, self.printer = section, printer
        # The dialog is placed once, before the queue is read: the list has its room from the start and scrolls.
        holder = QWidget(self)
        rows = QVBoxLayout(holder)
        rows.setContentsMargins(0, 0, 4, 0)
        self.list = RowList(holder)
        self.empty = fluent.Label("No documents are waiting.", "body", holder, tone="secondary")
        rows.addWidget(self.list)
        rows.addWidget(self.empty)
        rows.addStretch(1)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(holder)
        scroll.setMinimumHeight(260)
        self.problem = fluent.InfoBar("error", parent=self, closable=False)
        self.problem.hide()
        self.busy = Busy("Reading the queue…", self)
        for widget in (self.busy, scroll, self.problem):
            self.content_layout.addWidget(widget)
        self.jobs: list[printing.Job] = []
        self.refresh()

    def refresh(self) -> None:
        self.busy.set_busy(True)
        runner, printer = self.section.runner, self.printer

        def work():
            result = runner.run(commands.lpq_argv(printer), READ_TIMEOUT)
            if result.code != 0:
                raise tool_failure("Reading the print queue", result)
            return printing.parse_queue(result.stdout, printer)

        fluent.run_in_thread(work, self.show_jobs, lambda exc: self._failed(user_message(exc)))

    def _failed(self, text: str) -> None:
        self.busy.set_busy(False)
        self.problem.show_message("error", text)

    def show_jobs(self, found: list) -> None:
        self.busy.set_busy(False)
        self.jobs = found
        by_id = {job.id: job for job in found}

        def create(job_id: int) -> fluent.SettingsCard:
            button = fluent.Button("Cancel", self.list)
            button.clicked.connect(lambda _c=False, j=job_id: self.cancel(j))
            return fluent.SettingsCard("", "", fluent.icon("document-print-symbolic"), button, self.list)

        def update(job_id: int, card: fluent.SettingsCard) -> None:
            job = by_id[job_id]
            card.set_title(job.title if job.own_visible else "A document of another person")
            state = "Printing" if job.rank == "active" else f"Waiting ({job.rank})"
            owner = job.owner if job.own_visible else "another person"
            card.set_description(f"{state} · {owner} · {printing.size_text(job.size)} · job {job.id}")
            card.control().setAccessibleName(f"Cancel {card.title()}")

        self.list.sync([job.id for job in found], create, update)
        self.empty.setVisible(not found)

    def cancel(self, job_id: int) -> None:
        runner = self.section.runner
        self.problem.hide()

        def work():
            _admin_call(runner, "JobCancelPurge", job_id, False)

        fluent.run_in_thread(work, lambda _r: self.refresh(), lambda exc: self._failed(user_message(exc)))


class PrintersSection(ToolSection):
    page = "printers"
    title = "Printers"
    order = 10
    keywords = ("printer", "printers", "print", "test page", "default printer", "cups", "install printer",
                "add printer", "add a printer", "print queue", "cancel printing", "label printer", "zebra",
                "driver", "driverless", "airprint", "ipp everywhere", "network printer", "usb printer")

    def __init__(self, parent: QWidget | None = None, *, runner=None, root: str | None = None):
        super().__init__(parent)
        self.runner = runner or context.runner()
        self.root = context.root if root is None else root
        self.add_button = fluent.Button("Add device", self, accent=True)
        self.add_button.setAccessibleName("Add a printer")
        self.add_button.clicked.connect(self.open_add_dialog)
        self.add_card = self.add(fluent.SettingsCard(
            "Add a printer", "Printers on your network and on USB that support driverless printing need no "
            "driver; others are added with a driver.", fluent.icon("printer", "document-print-symbolic"),
            self.add_button, self))
        self.install_button = fluent.Button("Install Printing Support…", self, accent=True)
        self.install_button.setAccessibleName("Install printing support")
        self.install_button.clicked.connect(self.install)
        self.missing = self.add(fluent.SettingsCard(
            "Printing support is not installed", "Boswas OS prints through CUPS. Installing it adds the package "
            "cups from Debian's signed repositories.", fluent.icon("document-print-symbolic"), self.install_button,
            self))
        self.panel_holder = self.add(QWidget(self))
        self.panel_holder.hide()
        self.list = self.add(RowList(self))
        self.empty = self.add(fluent.SettingsCard(
            "No printer has been added", "Add a printer above. A driverless printer on your network also prints "
            "without being added: choose it in an application's print dialog.",
            fluent.icon("document-print-symbolic"), None, self))
        self.found_title = self.add(fluent.Label("Found on your network and USB", "body-strong", self))
        self.found = self.add(RowList(self))
        self.web_button = fluent.Button("Open", self)
        self.web_button.setAccessibleName("Open CUPS's printer settings in the browser")
        self.web_button.clicked.connect(lambda: fluent.open_url(CUPS_WEB))
        self.web = self.add(fluent.SettingsCard(
            "More printer settings", f"Paper, quality and other options of each printer in CUPS's own pages "
            f"({CUPS_WEB})", fluent.icon("globe-symbolic"), self.web_button, self))
        for widget in (self.add_card, self.missing, self.list, self.empty, self.found_title, self.found, self.web):
            widget.hide()
        self.destinations: list[printing.Destination] = []
        self.printers: dict[str, peripherals.Printer] = {}
        self.installed: bool | None = None
        self.panel: JobPanel | None = None
        self.queues: dict[str, int] = {}
        self.dialog: AddPrinterDialog | None = None
        self.queue_dialog: QueueDialog | None = None

    def can_administer(self) -> bool:
        return (probes.Root(self.root).exists(printing.CUPS_PK_HELPER_SERVICE)
                and self.runner.available(commands.EXECUTABLES["busctl"]))

    def activate(self) -> None:
        window = window_of(self)
        if window is not None and self.panel is None:
            self.panel = JobPanel(self.page, window.jobs, self.panel_holder)
            layout = QVBoxLayout(self.panel_holder)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(self.panel)
            self.panel_holder.show()
            window.jobs.changed.connect(self._jobs_changed)
        super().activate()

    def deactivate(self) -> None:
        for dialog in (self.dialog, self.queue_dialog):
            if dialog is not None:
                dialog.reject()
        super().deactivate()

    # --- reading ---
    def read(self):
        installed = peripherals.cups_installed(probes.Root(self.root))
        if not installed:
            return False, [], {}, ""
        if not self.runner.available(commands.EXECUTABLES["lpstat"]):
            return True, [], {}, "lpstat (package cups-client) is not installed"
        listed = self.runner.run(commands.argv("lpstat", "-l", "-e"), READ_TIMEOUT)
        status = self.runner.run(commands.argv("lpstat", "-p", "-d"), READ_TIMEOUT)
        problem = ""
        if listed.code != 0 and status.code != 0:
            problem = " ".join((status.stderr or listed.stderr or "").split())[:200] or "lpstat failed."
        destinations = printing.parse_destinations(listed.stdout) if listed.code == 0 else []
        added = [dest.name for dest in destinations if dest.added]
        printers = {p.name: p for p in peripherals.parse_printers(status.stdout if status.code == 0 else "", added)}
        if listed.code != 0:                    # an older lpstat: what -p -d knows, as added printers
            destinations = [printing.Destination(name, "permanent", "", "") for name in printers]
        queues: dict[str, int] = {}
        if self.runner.available(commands.EXECUTABLES["lpq"]):
            for name in [dest.name for dest in destinations if dest.added][:20]:
                result = self.runner.run(commands.lpq_argv(name), READ_TIMEOUT)
                if result.code == 0:
                    queues[name] = len(printing.parse_queue(result.stdout, name))
        return True, destinations, {"printers": printers, "queues": queues}, problem

    def show_state(self, state) -> None:
        installed, destinations, extra, problem = state
        self.installed, self.destinations = installed, destinations
        self.printers = extra.get("printers", {}) if extra else {}
        self.queues = extra.get("queues", {}) if extra else {}
        self.missing.setVisible(not installed)
        self.add_card.setVisible(bool(installed))
        self.web.setVisible(bool(installed))
        added = [dest for dest in destinations if dest.added]
        others = [dest for dest in destinations if not dest.added]
        self.list.sync([dest.name for dest in added], self._printer_row, self._update_printer_row)
        self.found.sync([dest.name for dest in others], self._found_row, self._update_found_row)
        self.found_title.setVisible(bool(others))
        self.empty.setVisible(bool(installed) and not added)
        if problem:
            self.show_notice(f"The printing service did not answer ({problem}). It may still be starting.",
                             "warning")
        else:
            self.show_notice("")
        self._jobs_changed()

    def _destination(self, name: str) -> printing.Destination | None:
        return next((dest for dest in self.destinations if dest.name == name), None)

    # --- rows ---
    def _printer_row(self, name: str) -> fluent.SettingsExpander:
        row = fluent.SettingsExpander(printing.display_name(name), "", fluent.icon("printer",
                                                                                   "document-print-symbolic"),
                                      None, self.list)
        row.queue_button = fluent.Button("Open queue", row)
        row.queue_button.clicked.connect(lambda _c=False, n=name: self.open_queue(n))
        row.default_button = fluent.Button("Set as default", row)
        row.default_button.clicked.connect(lambda _c=False, n=name: self.set_default(n))
        row.test_button = fluent.Button("Print a test page", row)
        row.test_button.clicked.connect(lambda _c=False, n=name: self.test_page(n))
        row.remove_button = fluent.Button("Remove", row)
        row.remove_button.clicked.connect(lambda _c=False, n=name: self.remove(n))
        row.queue_row = row.add_row("Print queue", "", row.queue_button)
        row.default_row = row.add_row("Default printer", "Applications choose it first", row.default_button)
        row.test_row = row.add_row("Test page", "CUPS's test page, to check the printer", row.test_button)
        row.remove_row = row.add_row("Remove this printer", "An administrator's password is needed",
                                     row.remove_button)
        return row

    def _update_printer_row(self, name: str, row: fluent.SettingsExpander) -> None:
        printer = self.printers.get(name) or peripherals.Printer(name, "Ready", True)
        dest = self._destination(name)
        queued = self.queues.get(name, 0)
        parts = [printer.state]
        if printer.default:
            parts.append("Default printer")
        if dest is not None and dest.connection:
            parts.append(dest.connection)
        if queued:
            parts.append(f"{queued} document{'s' if queued != 1 else ''} waiting")
        row.header.set_description(" · ".join(parts))
        row.queue_row.set_description(f"{queued} document{'s' if queued != 1 else ''} waiting" if queued
                                      else "No documents are waiting")
        can_print = printer.enabled and self.runner.available(commands.EXECUTABLES["lp"])
        row.test_button.setEnabled(can_print and not self.busy)
        row.test_button.setToolTip("" if printer.enabled else "This printer is stopped; start it again in the "
                                                              "printer settings in the browser.")
        row.default_button.setEnabled(not printer.default and not self.busy and
                                      self.runner.available(commands.EXECUTABLES["lpoptions"]))
        row.default_row.set_description("This is your default printer" if printer.default
                                        else "Applications choose it first")
        row.queue_button.setEnabled(self.runner.available(commands.EXECUTABLES["lpq"]))
        row.remove_button.setEnabled(not self.busy and self.can_administer())
        for button, what in ((row.queue_button, "Open the queue of"), (row.default_button, "Set as default:"),
                             (row.test_button, "Print a test page on"), (row.remove_button, "Remove")):
            button.setAccessibleName(f"{what} {printing.display_name(name)}")

    def _found_row(self, name: str) -> fluent.SettingsCard:
        button = fluent.Button("Add", self.found)
        button.clicked.connect(lambda _c=False, n=name: self.open_add_dialog(n))
        return fluent.SettingsCard(printing.display_name(name), "", fluent.icon("printer", "document-print-symbolic"),
                                   button, self.found)

    def _update_found_row(self, name: str, card: fluent.SettingsCard) -> None:
        dest = self._destination(name)
        connection = dest.connection if dest is not None else ""
        card.set_description(" · ".join(part for part in (connection or "Network", "Driverless",
                                                          "Prints without being added") if part))
        card.control().setEnabled(not self.busy and self.can_administer())
        card.control().setAccessibleName(f"Add {printing.display_name(name)}")

    def set_enabled(self, enabled: bool) -> None:
        for name in self.list.keys():
            row = self.list.row(name)
            if row is not None:
                self._update_printer_row(name, row)
        for name in self.found.keys():
            card = self.found.row(name)
            if card is not None:
                self._update_found_row(name, card)
        self._jobs_changed()

    def _jobs_changed(self) -> None:
        window = window_of(self)
        admin = self.runner.available(commands.EXECUTABLES[commands.ADMIN_TOOL])
        busy = window is not None and window.jobs.busy()
        why = (window.jobs.busy_reason() if busy else "") or ("" if admin else commands.NO_ADMIN) or \
            ("" if window is not None else "Not available here.")
        self.install_button.setEnabled(not why and not self.busy)
        self.install_button.setToolTip(why or "Installs the package cups (administrator password)")
        self.add_button.setEnabled(not self.busy and self.can_administer())
        self.add_button.setToolTip("" if self.can_administer() else
                                   "Printer administration is not available (the package cups-pk-helper).")

    # --- actions ---
    def install(self) -> None:
        window = window_of(self)
        if window is None or not ask(self, "Install printing support?",
                                     "The package cups (the printing system CUPS) and what it needs are installed "
                                     "from Debian's signed repositories, without the network printer browser "
                                     "cups-browsed, which Boswas OS leaves out. You are asked for an administrator "
                                     "password.", "Install"):
            return
        window.jobs.start(jobs.JobSpec(jobs.SYSOPS, peripherals.PRINTING_INSTALL,
                                       "Installing printing support", self.page), lambda _o: self.reload())

    def open_add_dialog(self, name: str = "") -> None:
        if self.dialog is not None or not self.can_administer():
            return
        dialog = AddPrinterDialog(self)
        self.dialog = dialog
        dialog.submitted.connect(self._add_submitted)
        dialog.finished.connect(self._add_closed)
        dest = self._destination(name) if name else None
        if dest is not None:
            dialog.select_uri(dest.device_uri)
        dialog.open()

    def _add_closed(self, _result) -> None:
        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            dialog.deleteLater()

    def _add_submitted(self, name: str, uri: str, driver: str, description: str) -> None:
        dialog = self.dialog
        if dialog is None:
            return
        dialog.set_busy(True)

        def work():
            add_printer(self.runner, name, uri, driver, description)

        def done(_result) -> None:
            if self.dialog is not None:
                self.dialog.done(fluent.ContentDialog.Result.PRIMARY)
            self.show_notice(f"{printing.display_name(name)} was added.", "success")
            self.reload()

        def failed(exc) -> None:
            if self.dialog is not None:
                self.dialog.fail(user_message(exc))
            self.reload()

        fluent.run_in_thread(work, done, failed)

    def open_queue(self, name: str) -> None:
        if self.queue_dialog is not None:
            return
        dialog = QueueDialog(self, name)
        self.queue_dialog = dialog

        def closed(_result) -> None:
            self.queue_dialog = None
            dialog.deleteLater()
            self.reload()

        dialog.finished.connect(closed)
        dialog.open()

    def set_default(self, name: str) -> None:
        def apply() -> None:
            result = self.runner.run(commands.lpoptions_default_argv(name), READ_TIMEOUT)
            if result.code != 0:
                raise tool_failure("Setting the default printer", result)

        self.change(apply, f"{printing.display_name(name)} is your default printer.")

    def test_page(self, name: str) -> None:
        if not ask(self, f"Print a test page on {printing.display_name(name)}?",
                   "CUPS's test page is sent to this printer.", "Print"):
            return

        def apply() -> None:
            result = self.runner.run(commands.lp_test_page_argv(name), PRINT_TIMEOUT)
            if result.code != 0:
                raise tool_failure("Printing the test page", result)

        self.change(apply, f"The test page was sent to {printing.display_name(name)}.")

    def remove(self, name: str) -> None:
        if not ask(self, f"Remove {printing.display_name(name)}?",
                   "The printer is removed from this computer for everyone, with the documents waiting on it. You "
                   "are asked for an administrator's password.", "Remove"):
            return
        self.change(lambda: _admin_call(self.runner, "PrinterDelete", name),
                    f"{printing.display_name(name)} was removed.")


class ScannersSection(ToolSection):
    page = "printers"
    title = "Scanners"
    order = 20
    keywords = ("scanner", "scan", "scanners", "document scanner", "flatbed", "feeder", "escl", "airscan", "wsd",
                "sane", "barcode scanner")

    def __init__(self, parent: QWidget | None = None, *, runner=None):
        super().__init__(parent)
        self.runner = runner or context.runner()
        self.open_button = fluent.Button("Open Scanner", self)
        self.open_button.clicked.connect(self.open_scanner)
        self.app = self.add(fluent.SettingsCard(
            "Scanner", "Scan documents and pictures to PDF, PNG or JPEG, from the glass or the document feeder.",
            fluent.icon("boswas-scanner", "scanner"), self.open_button, self))
        self.list = self.add(RowList(self))
        self.again_button = fluent.Button("Search again", self)
        self.again_button.clicked.connect(self.reload)
        self.empty = self.add(fluent.SettingsCard(
            "No scanner was found", "Scanners on your network that support driverless scanning (eSCL, WSD) and "
            "most USB scanners appear by themselves. Switch the scanner on, then search again.",
            fluent.icon("boswas-scanner", "scanner"), self.again_button, self))
        self.empty.hide()
        self.add(fluent.Label("Barcode scanners need no setup: they type what they read, like a keyboard.",
                              "caption", self, tone="secondary", wrap=True))
        self.scanners: list[printing.Scanner] = []

    def activate(self) -> None:
        """Read once: looking for scanners takes seconds (network scanners are asked), so it is not repeated."""
        if self.active:
            return
        self.active = True
        self.reload()

    def read(self):
        if not self.runner.available(commands.EXECUTABLES["scanimage"]):
            return None
        result = self.runner.run(commands.argv("scanimage", "-f", printing.SCANNER_FORMAT), SCAN_LIST_TIMEOUT)
        return printing.parse_scanners(result.stdout) if result.code == 0 else []

    def show_state(self, scanners) -> None:
        self.open_button.setEnabled(self.runner.available(commands.EXECUTABLES["boswas-scanner"]))
        if scanners is None:
            self.list.sync([], None, None)
            self.empty.setVisible(True)
            self.empty.set_description("Scanning support (the package sane-utils) is not installed.")
            return
        self.scanners = scanners
        by_device = {scanner.device: scanner for scanner in scanners}
        self.list.sync(list(by_device), lambda device: fluent.SettingsCard(
            "", "", fluent.icon("boswas-scanner", "scanner"), None, self.list),
            lambda device, card: (card.set_title(by_device[device].title),
                                  card.set_description(" · ".join(part for part in (
                                      by_device[device].connection, by_device[device].kind) if part))))
        self.empty.setVisible(not scanners)

    def open_scanner(self) -> None:
        try:
            self.runner.start(commands.argv("boswas-scanner"))
        except (CommandFailed, CommandUnavailable, ValueError) as exc:
            self.show_error(f"Scanner could not be opened. {user_message(exc)}")


SECTIONS = (PrintersSection, ScannersSection)
