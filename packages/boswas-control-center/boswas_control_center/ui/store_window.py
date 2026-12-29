"""Boswas Store: the app store of Boswas OS, an application of its own (storefront.py says what it offers).

Its own window, process and taskbar button (desktop entry com.boswas.SoftwareCenter, `boswas-store`), separate from
Control Center, which keeps the settings. It reuses Control Center's software pages and their jobs:

  Discover    the collections (developers, AI agents, students, security, everyday) and the AI agents' set-up:
              install an agent with its maker's installer in Boswas Terminal, connect it to Boswas OS, and choose
              what agents may do on this device (`boswas agents off|read|interact|admin`)
  Apps        installed applications; Linux packages, Flatpak, AppImage, a file (Control Center's Software page)
  Android     Android apps through Waydroid (Control Center's Android page)
  Web         a browser (Qt WebEngine, private: nothing is kept after the Store closes) that starts at DuckDuckGo;
              what it downloads is saved in ~/Downloads/Boswas Store and offered for installation
  Downloads   those files, each installed with the tool that matches its content (the "Install from File" routing)

Opening the Store again does not start a second one (the toolkit's single instance, by its own app id).
"""

from __future__ import annotations

import os

import boswas_fluent as fluent
from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import catalog, jobs, storefront, userfiles
from ..errors import user_message
from .android_page import AndroidPage
from .applications import ApplicationsPage
from .common import Card, MessageBanner, icon, mark_icon, muted_label, plain_label, title_label
from .jobs import JobController
from .store import Store
from .worker import Runner

try:                                  # python3-pyside6.qtwebenginewidgets (Debian 13); optional
    from PySide6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEngineProfile, QWebEnginePage
    from PySide6.QtWebEngineWidgets import QWebEngineView
    WEBENGINE = True
except ImportError:                   # pragma: no cover - depends on the system
    WEBENGINE = False

APP_NAME = "Boswas Store"
APP_ID = "com.boswas.SoftwareCenter"   # the entry keeps the Software Center's id: pins carry over
DESKTOP_ID = APP_ID
PLACES = ("discover", "applications", "android", "web", "downloads")
COLUMNS = 3                            # app tiles to a row on Discover
LEVELS = (("off", "Off: agents get nothing from this device"),
          ("read", "Read: state, hardware and apps; nothing is started or changed"),
          ("interact", "Interact: also start apps and open Settings; nothing changes the system"),
          ("admin", "Admin: also changes, each with the administrator's password"))


def store_icon():
    themed = icon("boswas-store", "boswas-software-center", "system-software-install")
    return themed if not themed.isNull() else mark_icon()


class _Scroll(QScrollArea):
    """A page of cards that scrolls, at most a comfortable width."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget(self)
        self.body = QVBoxLayout(holder)
        self.body.setContentsMargins(32, 8, 32, 28)
        self.body.setSpacing(16)
        self.setWidget(holder)


class DiscoverPage(_Scroll):
    """The collections, and the AI agents' set-up."""

    def __init__(self, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.window_ = window
        self.setAccessibleName("Discover")
        self.message = MessageBanner(self)
        self.body.addWidget(self.message)
        hero = Card(parent=self)
        hero.layout_.addWidget(title_label("Apps for every kind of work", parent=hero))
        hero.layout_.addWidget(muted_label("Debian's signed packages, Flatpak, AppImage, Android and Windows "
                                           "programs, the AI agents developers use, and the web: all installed "
                                           "the safe way for each.", parent=hero))
        row = QHBoxLayout()
        self.search = fluent.SearchBox(hero)
        self.search.setPlaceholderText("Find in the collections, or search the web for an app")
        self.search.setAccessibleName("Find an app")
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.search_web)
        row.addWidget(self.search, 1)
        web = QPushButton("Search the Web", hero)
        web.clicked.connect(self.search_web)
        row.addWidget(web)
        hero.layout_.addLayout(row)
        self.body.addWidget(hero)
        self.rows: dict[str, tuple[QWidget, storefront.Item]] = {}
        self.sections: dict[str, Card] = {}
        for collection in storefront.COLLECTIONS:
            self.body.addWidget(self._collection(collection))
        self.body.addStretch(1)
        self.refresh_access()

    # --- building ---
    def _collection(self, collection: storefront.Collection) -> Card:
        """A collection: its title and description, then its apps as rounded tiles, three to a row."""
        card = Card(parent=self)
        card.setAccessibleName(collection.title)
        card.layout_.addWidget(title_label(collection.title, parent=card))
        card.layout_.addWidget(muted_label(collection.description, parent=card))
        if collection.key == "ai":
            card.layout_.addWidget(self._access_row(card))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for index, item in enumerate(collection.items):
            tile = self._tile(item, card)
            grid.addWidget(tile, index // COLUMNS, index % COLUMNS)
            self.rows[item.id] = (tile, item)
        for column in range(COLUMNS):
            grid.setColumnStretch(column, 1)
        card.layout_.addLayout(grid)
        self.sections[collection.key] = card
        return card

    def _tile(self, item: storefront.Item, parent: QWidget) -> QWidget:
        """One app: its icon (or its initials on a coloured circle), name, what it is, and Install."""
        tile = Card(parent=parent, margins=14, spacing=8)
        tile.setAccessibleName(item.name)
        top = QHBoxLayout()
        top.setSpacing(12)
        themed = next((name for name in item.icons if fluent.has_icon(name)), None)
        if themed is not None:
            badge = QLabel(tile)
            badge.setPixmap(icon(themed).pixmap(QSize(40, 40)))
        else:
            badge = fluent.Avatar(item.name, tile, size=40)
        top.addWidget(badge)
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addWidget(plain_label(item.name, parent=tile))
        kind = "AI agent · runs in Boswas Terminal" if item.kind == storefront.AGENT else f"Debian · {item.package}"
        names.addWidget(muted_label(kind, parent=tile))
        top.addLayout(names, 1)
        tile.layout_.addLayout(top)
        description = muted_label(item.description, parent=tile)
        description.setMinimumHeight(36)
        tile.layout_.addWidget(description)
        buttons = QHBoxLayout()
        install = QPushButton("Install" if item.kind == storefront.DEBIAN else "Get", tile)
        install.setAccessibleName(f"Install {item.name}")
        install.clicked.connect(lambda _c=False, i=item: self.install(i))
        buttons.addWidget(install)
        if item.connect:
            connect = QPushButton("Connect", tile)
            connect.setAccessibleName(f"Connect {item.name} to Boswas OS")
            connect.setToolTip(" ".join(item.connect))
            connect.clicked.connect(lambda _c=False, i=item: self.connect_agent(i))
            buttons.addWidget(connect)
        elif item.connect_note:
            tile.setToolTip(item.connect_note)
        buttons.addStretch(1)
        tile.layout_.addLayout(buttons)
        return tile

    def _access_row(self, parent: QWidget) -> QWidget:
        row = QWidget(parent)
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 4, 0, 4)
        line.addWidget(plain_label("What agents may do on this device", parent=row), 1)
        self.access_buttons: dict[str, QPushButton] = {}
        for level, tip in LEVELS:
            button = QPushButton(level.capitalize(), row)
            button.setCheckable(True)
            button.setToolTip(tip)
            button.setAccessibleName(f"Agents: {level}")
            button.clicked.connect(lambda _c=False, lv=level: self.set_access(lv))
            self.access_buttons[level] = button
            line.addWidget(button)
        holder = QWidget(parent)
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(row)
        self.access_label = muted_label("", parent=holder)
        column.addWidget(self.access_label)
        return holder

    # --- the collections ---
    def filter(self, text: str) -> None:
        words = text.lower().split()
        for row, item in self.rows.values():
            haystack = f"{item.name} {item.description} {item.package}".lower()
            row.setVisible(all(word in haystack for word in words))

    def search_web(self) -> None:
        self.window_.show_page("web")
        self.window_.page("web").open(storefront.search_url(f"{self.search.text()} linux app".strip()))

    def install(self, item: storefront.Item) -> None:
        if item.kind == storefront.DEBIAN:
            if not self.window_.ask(f"Install {item.name}?", f"{item.name} ({item.package}) and the packages it needs "
                                    "are installed from Debian's signed repositories. You are asked for an "
                                    "administrator password.", "Install"):
                return
            self.window_.jobs.start(jobs.JobSpec(jobs.SYSOPS, ("apt-install", item.package), f"Installing {item.name}",
                                                 "applications"),
                                    lambda _o: self.window_.store.request("desktop_apps", force=True))
            return
        if not self.window_.ask(f"Install {item.name}?", f"{item.description}\n\nBoswas Terminal opens and runs its "
                                f"maker's installer as you (never as root):\n\n{item.command[-1]}", "Open Terminal"):
            return
        if not self.window_.in_terminal(storefront.terminal_words(item)):
            return
        note = f" Then connect it: {item.connect_note}" if item.connect_note else \
            " When it has finished, click Connect to let it work with Boswas OS." if item.connect else ""
        self.message.show_message("info", f"{item.name} is being installed in Boswas Terminal.{note}")

    def connect_agent(self, item: storefront.Item) -> None:
        """In Boswas Terminal, in plain view: the agent's own command that adds the Boswas Agent Connector."""
        if self.window_.in_terminal(storefront.connect_words(item)):
            self.message.show_message("info", f"Boswas Terminal connects {item.name} to Boswas OS. It asks you before "
                                              "it changes anything; choose below what agents may do here.")

    # --- what agents may do ---
    def refresh_access(self) -> None:
        self.window_.runner.submit(self.window_.backend.agents_access, key="agents",
                                   on_done=lambda text: self._show_access(True, text),
                                   on_error=lambda exc: self._show_access(False, self.window_.error_text(exc)))

    def set_access(self, level: str) -> None:
        self.window_.runner.submit(self.window_.backend.agents_access, level, key="agents",
                                   on_done=lambda text: self._show_access(True, text),
                                   on_error=lambda exc: self._show_access(False, self.window_.error_text(exc)))

    def _show_access(self, ok: bool, text: str) -> None:
        first = text.strip().splitlines()[0] if text.strip() else ""
        level = first.split(":", 1)[0].strip().lower() if ok else ""
        for name, button in self.access_buttons.items():
            button.setChecked(name == level)
        self.access_label.setText(first if ok else "The Boswas Agent Connector is not available.")


class BrowserPage(QWidget):
    """A private browser for finding apps; its downloads go to the Store's folder and are offered for installation."""

    downloaded = Signal(str)

    def __init__(self, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.window_ = window
        self.setAccessibleName("Web")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 16)
        bar = QHBoxLayout()
        self.back = QPushButton("Back", self)
        self.forward = QPushButton("Forward", self)
        self.reload = QPushButton("Reload", self)
        self.address = fluent.SearchBox(self)
        self.address.setPlaceholderText("Search with DuckDuckGo or type an address")
        self.address.setAccessibleName("Address or search")
        self.address.returnPressed.connect(lambda: self.open(self.address.text()))
        for widget in (self.back, self.forward, self.reload):
            bar.addWidget(widget)
        bar.addWidget(self.address, 1)
        layout.addLayout(bar)
        self.status = muted_label("", parent=self)
        layout.addWidget(self.status)
        self.view = None
        if WEBENGINE:
            # The view first: Qt deletes children in the order they were made, and the page (the view's
            # child) must go before its profile ("Release of profile requested but WebEnginePage still
            # not deleted", and a crash on closing).
            self.view = QWebEngineView(self)
            self.profile = QWebEngineProfile(self)          # off the record: nothing is kept on disk
            self.profile.downloadRequested.connect(self._download_requested)
            self.view.setPage(QWebEnginePage(self.profile, self.view))
            self.back.clicked.connect(self.view.back)
            self.forward.clicked.connect(self.view.forward)
            self.reload.clicked.connect(self.view.reload)
            self.view.urlChanged.connect(lambda url: self.address.setText(url.toString()))
            layout.addWidget(self.view, 1)
            self.view.setUrl(QUrl(storefront.SEARCH_HOME))
        else:
            for widget in (self.back, self.forward, self.reload, self.address):
                widget.setEnabled(False)
            note = Card(parent=self)
            note.layout_.addWidget(plain_label("The Store's browser needs Qt WebEngine "
                                               "(python3-pyside6.qtwebenginewidgets).", parent=note))
            note.layout_.addWidget(muted_label("Until it is installed, search in your browser and open what you "
                                               "download from Downloads here.", parent=note))
            layout.addWidget(note)
            layout.addStretch(1)

    def open(self, text: str) -> None:
        text = text.strip()
        url = text if text.startswith("https://") else storefront.search_url(text)
        if self.view is not None:
            self.view.setUrl(QUrl(url))
        else:
            fluent.open_url(url)

    def _download_requested(self, download) -> None:          # pragma: no cover - needs WebEngine
        url = download.url()
        if url.scheme() != "https":
            download.cancel()
            self.status.setText(f"Not downloaded: {url.toString()} is not a secure (https) address.")
            return
        try:
            folder = userfiles.store_downloads(self.window_.environ)
        except userfiles.UserFileError as exc:
            download.cancel()
            self.status.setText(str(exc))
            return
        download.setDownloadDirectory(folder)
        download.setDownloadFileName(storefront.safe_download_name(download.downloadFileName()))
        download.accept()
        name = download.downloadFileName()
        self.status.setText(f"Downloading {name}…")

        def finished():
            if download.state() == QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
                path = os.path.join(download.downloadDirectory(), download.downloadFileName())
                self.status.setText(f"Downloaded {name}. It is in Downloads, ready to install.")
                self.downloaded.emit(path)
            elif download.state() in (QWebEngineDownloadRequest.DownloadState.DownloadCancelled,
                                      QWebEngineDownloadRequest.DownloadState.DownloadInterrupted):
                self.status.setText(f"{name} was not downloaded ({download.interruptReasonString()}).")
        download.isFinishedChanged.connect(finished)


class DownloadsPage(_Scroll):
    """The files in ~/Downloads/Boswas Store, installed with the tool that matches their content."""

    def __init__(self, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.window_ = window
        self.setAccessibleName("Downloads")
        self.message = MessageBanner(self)
        self.body.addWidget(self.message)
        card = Card(parent=self)
        card.layout_.addWidget(plain_label("What the Store's browser downloaded. Installing uses the right tool for "
                                           "each file: a Debian package after a warning (its origin is not "
                                           "verified), a Windows program in its own sandbox, an Android app after "
                                           "it is checked, an AppImage in your Applications folder.", wrap=True,
                                           parent=card))
        self.list = QListWidget(card)
        self.list.setAccessibleName("Downloaded files")
        self.list.setMinimumHeight(240)
        self.list.itemSelectionChanged.connect(self._selected)
        self.list.itemActivated.connect(lambda _i: self.install())
        card.layout_.addWidget(self.list)
        buttons = QHBoxLayout()
        self.install_button = QPushButton("Install", card)
        self.install_button.clicked.connect(self.install)
        self.add_button = QPushButton("Add a File…", card)
        self.add_button.clicked.connect(self.add_file)
        self.remove_button = QPushButton("Delete", card)
        self.remove_button.clicked.connect(self.remove)
        for button in (self.install_button, self.add_button, self.remove_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        card.layout_.addLayout(buttons)
        self.body.addWidget(card)
        self.body.addStretch(1)
        self.refresh()

    def folder(self) -> str:
        return storefront.downloads_dir(self.window_.environ)

    def refresh(self) -> None:
        self.list.clear()
        try:
            entries = [e for e in os.scandir(self.folder()) if e.is_file(follow_symlinks=False)]
        except OSError:
            entries = []
        for entry in sorted(entries, key=lambda e: e.stat(follow_symlinks=False).st_mtime, reverse=True):
            size = entry.stat(follow_symlinks=False).st_size
            item = QListWidgetItem(f"{entry.name}    {size / 1_048_576:.1f} MB")
            item.setData(Qt.ItemDataRole.UserRole, entry.path)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)
        self._selected()

    def _selected(self) -> None:
        chosen = self.list.currentItem() is not None
        self.install_button.setEnabled(chosen)
        self.remove_button.setEnabled(chosen)

    def path(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def install(self) -> None:
        path = self.path()
        if path:
            self.window_.install_file(path)

    def add_file(self) -> None:
        path = self.window_.choose_file("Choose a file to install", "All files (*)")
        if path:
            self.window_.install_file(path)

    def remove(self) -> None:
        path = self.path()
        if not path or not self.window_.ask("Delete this download?", os.path.basename(path), "Delete"):
            return
        try:
            userfiles.remove_store_download(self.window_.environ, path)
        except userfiles.UserFileError as exc:
            self.message.show_message("error", str(exc))
        self.refresh()


class StoreWindow(fluent.FluentWindow):
    def __init__(self, backend, *, runner: Runner | None = None, initial_page: str | None = None, environ=None,
                 parent: QWidget | None = None):
        super().__init__(APP_ID, APP_NAME, parent, navigation={"search": False, "compact_below": 860},
                         icon=store_icon(), size=(1180, 760), minimum_size=(640, 480))
        self.backend = backend
        self.environ = os.environ if environ is None else environ
        self.runner = runner or Runner(self)
        self.store = Store(backend, self.runner, self)
        self.jobs = JobController(self)
        self.ask = self._ask
        self.choose_file = self._choose_file
        self.pages: dict[str, QWidget] = {}
        self.live = None
        self.closed = False
        nav = self.navigation
        self.message = MessageBanner(self)
        self.message_holder = QWidget(self)
        holder = QVBoxLayout(self.message_holder)
        holder.setContentsMargins(24, 0, 24, 0)
        holder.addWidget(self.message)
        self.message_holder.hide()
        nav.add_banner(self.message_holder)
        for key, title, icons, heading in (
                ("discover", "Discover", ("go-home-symbolic", "boswas-store"), "Discover"),
                ("applications", "Apps", ("view-app-grid-symbolic", "boswas-software-center"), "Apps"),
                ("android", "Android", ("phone-symbolic", "boswas-android"), "Android apps"),
                ("web", "Web", ("web-browser-symbolic", "web-browser"), "Find apps on the web"),
                ("downloads", "Downloads", ("folder-download-symbolic", "folder-download"), "Downloads")):
            nav.add_page(key, title, factory=lambda k=key: self.page(k), icon=icon(*icons), heading=heading,
                         footer=key == "downloads")
        self.add_shortcut("quit", self.close)
        self.show_page(initial_page if initial_page in PLACES else "discover")

    # --- places ---
    def page(self, key: str) -> QWidget:
        widget = self.pages.get(key)
        if widget is None:
            if key == "discover":
                widget = DiscoverPage(self)
            elif key in ("applications", "android"):
                cls = ApplicationsPage if key == "applications" else AndroidPage
                widget = cls(catalog.BY_KEY[key], self)
            elif key == "web":
                widget = BrowserPage(self)
                widget.downloaded.connect(self._downloaded)
            elif key == "downloads":
                widget = DownloadsPage(self)
            else:
                raise ValueError(f"unknown place {key!r}")
            self.pages[key] = widget
        return widget

    def show_page(self, key: str, _section=None) -> None:
        if key in PLACES:
            self.page(key)
            self.navigation.set_current(key)
            page = self.pages[key]
            if hasattr(page, "activate"):
                page.activate()
            return
        # Settings (updates, default apps, ...) stay in Control Center.
        self.runner.submit(self.backend.open_settings_page, key, on_done=lambda _r: None,
                           on_error=lambda exc: self.show_error(f"Control Center could not be opened. "
                                                                f"{self.error_text(exc)}"))

    def install_file(self, path: str) -> None:
        """Install a file with the tool that matches its content ("Install from File" of the Apps page)."""
        apps = self.page("applications")
        self.show_page("applications")
        apps.show_tab("file")
        apps.file_tab.open_file(path)

    def _downloaded(self, path: str) -> None:
        if "downloads" in self.pages:
            self.pages["downloads"].refresh()
        if self.ask("Install what you downloaded?", f"{os.path.basename(path)} is in Downloads. Boswas OS checks "
                    "what it is and installs it with the matching tool.", "Install"):
            self.install_file(path)

    # --- what the pages need from a window ---
    @staticmethod
    def error_text(exc: Exception) -> str:
        return user_message(exc)

    def show_status(self, text: str) -> None:
        self.message.show_message("info", text)
        self.message_holder.show()

    def show_error(self, text: str) -> None:
        self.message.show_message("error", text)
        self.message_holder.show()

    def open_program(self, program) -> None:
        self.runner.submit(self.backend.open_program, program, key=f"open:{program.id}", on_done=lambda _r: None,
                           on_error=lambda exc: self.show_error(f"{program.title} could not be opened. "
                                                                f"{self.error_text(exc)}"))

    def in_terminal(self, words: list[str]) -> bool:
        """Boswas Terminal running a visible script as the user (an agent's installer or its connection)."""
        try:
            self.backend.open_in_terminal(words)
        except Exception as exc:        # noqa: BLE001 - shown to the user
            self.show_error(f"Boswas Terminal could not be opened. {self.error_text(exc)}")
            return False
        return True

    def _choose_file(self, title: str, filters: str) -> str | None:
        path, _selected = QFileDialog.getOpenFileName(self, title, storefront.downloads_dir(self.environ), filters)
        return path or None

    def _ask(self, title: str, text: str, confirm: str) -> bool:
        return fluent.ask(self, title, text, confirm, "Cancel", default="cancel")

    def handle_arguments(self, arguments: list[str]) -> None:
        for index, value in enumerate(arguments):
            if value == "--page" and index + 1 < len(arguments) and arguments[index + 1] in PLACES:
                self.show_page(arguments[index + 1])

    def shutdown(self) -> None:
        if self.closed:
            return
        self.closed = True
        for page in self.pages.values():
            if hasattr(page, "deactivate"):
                page.deactivate()
        self.jobs.stop_for_close()
        self.runner.shutdown()

    def closeEvent(self, event) -> None:
        if self.jobs.busy() and not self.jobs.current.state.cancellable:
            self.show_status(f"{self.jobs.current.spec.title} cannot be interrupted safely; close the Store when it "
                             "has finished.")
            event.ignore()
            return
        self.shutdown()
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    import sys

    from ..app import running_as_root
    from ..backend import Backend
    argv = list(sys.argv if argv is None else argv)
    if running_as_root():
        sys.stderr.write("boswas-store: runs as the desktop user, never as root\n")
        return 77
    windows: list = []

    def open_window(arguments: list[str]):
        page = None
        if "--page" in arguments and arguments.index("--page") + 1 < len(arguments):
            page = arguments[arguments.index("--page") + 1]
        window = StoreWindow(Backend(), initial_page=page)
        windows.append(window)
        return window

    try:
        code = fluent.run(DESKTOP_ID, open_window, argv=argv, display_name=APP_NAME, icon="boswas-store")
    finally:
        for window in windows:
            window.shutdown()
    if any(window.runner.running() for window in windows):
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    return code
