"""Apps > Web apps: websites installed as applications of their own (webapps.py), run by Chromium.

Page "web-apps":
  Web apps   the web apps the user installed, each with Open (its desktop
             entry through `gio launch`) and Uninstall (the entry and the
             web app's own data: cookies, sign-in, cache); "Install a web
             app" with a name and an https address; suggestions (Outlook,
             Teams, Word, Excel, PowerPoint and OneDrive on the web, Gmail,
             Google Docs and Meet, Zoho), each installed only when the user
             clicks Install. Each web app gets its own window, its own entry in
             Start and on the taskbar, and its own sign-in. Camera, microphone
             and screen sharing in meetings go through the desktop's portal,
             which asks first. Installing asks the website for the icon it
             publishes (webicon.py), which Start, the taskbar and this list
             show; without one the web app has the Boswas web-app icon.

Without Chromium (/usr/bin/chromium) the page says so and installs nothing.
"""

from __future__ import annotations

import os

import boswas_fluent as fluent
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QWidget

from ... import commands, userfiles, webapps, webicon
from ...errors import CommandFailed, CommandUnavailable, Failed, user_message
from . import context
from .system import FilesSection
from .widgets import RowList, ask


def app_icon(app: webapps.WebApp) -> QIcon:
    """The icon the website published, kept when the web app was installed; else the Boswas web-app icon."""
    if app.icon != webapps.ICON and os.path.isfile(app.icon):
        icon = QIcon(app.icon)
        if not icon.isNull():
            return icon
    return fluent.icon(webapps.ICON, "web-browser")


def find_icon(url: str):
    """webicon.find_icon(), and None for anything it did not foresee: a web app is never refused for its icon."""
    try:
        return webicon.find_icon(url)
    except Exception:                  # noqa: BLE001 - the icon is a nicety; the installation goes on without it
        return None


class WebAppsSection(FilesSection):
    page = "web-apps"
    title = "Web apps"
    order = 10
    keywords = ("web app", "web apps", "pwa", "website as app", "microsoft 365", "office 365", "outlook", "teams",
                "word online", "excel online", "powerpoint online", "onedrive", "google workspace", "gmail",
                "google docs", "google meet", "zoho", "chromium", "install website")

    def __init__(self, parent: QWidget | None = None, *, environ=None, runner=None, root: str | None = None):
        super().__init__(parent, environ=environ)
        self.runner = runner or context.runner()
        self.root = context.root if root is None else root
        self.installed_title = self.add(fluent.Label("Installed", "body-strong", self))
        self.list = self.add(RowList(self, applications=True))
        self.empty = self.add(fluent.SettingsCard(
            "No web app is installed", "Install one of the suggestions below, or any secure website.",
            fluent.icon("boswas-web-app", "web-browser"), None, self))
        self.add(fluent.Label("Install a web app", "body-strong", self))
        form = QWidget(self)
        row = QHBoxLayout(form)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.name_box = QLineEdit(form)
        self.name_box.setPlaceholderText("Name")
        self.name_box.setAccessibleName("Web app name")
        self.name_box.setMaxLength(webapps.NAME_MAX)
        self.url_box = QLineEdit(form)
        self.url_box.setPlaceholderText("https://intranet.example.com")
        self.url_box.setAccessibleName("Web app address")
        self.url_box.setMaxLength(webapps.URL_MAX)
        self.install_button = fluent.Button("Install", form, accent=True)
        self.install_button.setAccessibleName("Install this website as a web app")
        self.install_button.clicked.connect(self.install_typed)
        self.url_box.returnPressed.connect(self.install_typed)
        row.addWidget(self.name_box, 2)
        row.addWidget(self.url_box, 3)
        row.addWidget(self.install_button)
        self.add(form)
        self.add(fluent.Label("Suggested", "body-strong", self))
        self.suggested = self.add(RowList(self, applications=True))
        self.add(fluent.Label("Each web app has its own window and its own sign-in. Meetings ask before they use "
                              "the camera, the microphone or the screen.", "caption", self, tone="secondary",
                              wrap=True))
        self.apps: list[webapps.WebApp] = []

    def watched(self) -> list[str]:
        try:
            return [os.path.join(userfiles.data_dir(self.environ), "applications")]
        except userfiles.UserFileError:
            return []

    def activate(self) -> None:
        super().activate()
        self._poll.stop()

    def chromium(self) -> bool:
        return os.path.exists(os.path.join(self.root, webapps.CHROMIUM.lstrip("/")))

    def read(self):
        return userfiles.list_web_apps(self.environ), self.chromium()

    def show_state(self, state) -> None:
        apps, chromium = state
        self.apps = apps
        by_id = {app.id: app for app in apps}

        def create(app_id: str) -> fluent.SettingsCard:
            card = fluent.SettingsCard("", "", fluent.icon("boswas-web-app", "web-browser"), None, self.list)
            card.open_button = fluent.Button("Open", card)
            card.open_button.clicked.connect(lambda _c=False, i=app_id: self.open_app(i))
            card.remove_button = fluent.Button("Uninstall", card)
            card.remove_button.clicked.connect(lambda _c=False, i=app_id: self.uninstall(i))
            card.set_control(card.remove_button)
            card.add_control(card.open_button)
            return card

        def update(app_id: str, card: fluent.SettingsCard) -> None:
            app = by_id[app_id]
            if getattr(card, "icon_source", None) != app.icon:
                card.icon_source = app.icon
                card.set_icon(app_icon(app))
            card.set_title(app.name)
            card.set_description(app.url)
            card.open_button.setAccessibleName(f"Open {app.name}")
            card.remove_button.setAccessibleName(f"Uninstall {app.name}")
            card.open_button.setEnabled(not self.busy and chromium)
            card.remove_button.setEnabled(not self.busy)

        self.list.sync(list(by_id), create, update)
        self.empty.setVisible(not apps)
        installed_urls = {app.url for app in apps}

        def create_suggestion(key: str) -> fluent.SettingsCard:
            button = fluent.Button("Install", self.suggested)
            button.clicked.connect(lambda _c=False, k=key: self.install_suggestion(k))
            return fluent.SettingsCard("", "", fluent.icon("boswas-web-app", "web-browser"), button, self.suggested)

        def update_suggestion(key: str, card: fluent.SettingsCard) -> None:
            suggestion = webapps.BY_ID[key]
            card.set_title(suggestion.name)
            card.set_description(f"{suggestion.group} · {suggestion.description}")
            done = suggestion.url in installed_urls
            card.control().setText("Installed" if done else "Install")
            card.control().setEnabled(not done and chromium and not self.busy)
            card.control().setAccessibleName(f"Install {suggestion.name}")

        self.suggested.sync([s.id for s in webapps.SUGGESTIONS], create_suggestion, update_suggestion)
        self.install_button.setEnabled(chromium and not self.busy)
        if not chromium:
            self.show_notice("Web apps run in Chromium, which is not installed on this device.", "warning")
        else:
            self.show_notice("")

    def set_enabled(self, enabled: bool) -> None:
        self.install_button.setEnabled(enabled and self.chromium())

    # --- changes ---
    def _install(self, name: str, url: str) -> None:
        environ = self.environ
        taken = [app.id for app in self.apps]

        def apply() -> None:
            try:
                clean_name = webapps.check_name(name)
                clean_url = webapps.check_url(url)
            except ValueError as exc:
                raise Failed(str(exc)) from None
            if any(app.url == clean_url for app in userfiles.list_web_apps(environ)):
                raise Failed(f"{clean_url} is installed already.")
            icon = find_icon(clean_url)            # this runs on the worker thread: the page stays usable
            try:
                userfiles.install_web_app(environ, webapps.make_id(clean_name, taken), clean_name, clean_url, icon)
            except userfiles.UserFileError as exc:
                raise Failed(str(exc)) from None

        self.change(apply, f"{name.strip()} was installed. It is in Start.")

    def install_typed(self) -> None:
        name, url = self.name_box.text(), self.url_box.text()
        if not name.strip() and url.strip():
            try:
                name = webapps.check_url(url).split("/")[2]
            except ValueError as exc:
                self.show_error(str(exc))
                return
        self._install(name, url)
        self.name_box.clear()
        self.url_box.clear()

    def install_suggestion(self, key: str) -> None:
        suggestion = webapps.BY_ID.get(key)
        if suggestion is not None:
            self._install(suggestion.name, suggestion.url)

    def open_app(self, app_id: str) -> None:
        app = next((a for a in self.apps if a.id == app_id), None)
        if app is None:
            return
        entry = os.path.join(userfiles.data_dir(self.environ), "applications", app.entry)
        try:
            self.runner.start(commands.argv("gio", "launch", entry))
        except (CommandFailed, CommandUnavailable, ValueError) as exc:
            self.show_error(f"{app.name} could not be opened. {user_message(exc)}")

    def uninstall(self, app_id: str) -> None:
        app = next((a for a in self.apps if a.id == app_id), None)
        if app is None or not ask(self, f"Uninstall {app.name}?", "The web app is removed from Start, and what it "
                                  "kept on this device (sign-in, cookies, offline data) is deleted. Close it first.",
                                  "Uninstall"):
            return
        environ = self.environ

        def apply() -> None:
            try:
                userfiles.remove_web_app(environ, app_id)
            except userfiles.UserFileError as exc:
                raise Failed(str(exc)) from None

        self.change(apply, f"{app.name} was uninstalled.")


SECTIONS = (WebAppsSection,)
