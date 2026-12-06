"""Bluetooth & devices > Security keys & smart cards: card readers, smart cards and USB signing tokens.

Page "security-keys":
  Readers and tokens   the card readers PC/SC sees and whether a card or token
                       is in each (opensc-tool --list-readers), and the tokens
                       every registered PKCS#11 module sees (p11-kit
                       list-modules): label, maker and model, never a serial
                       number. Read again every few seconds while the page is
                       shown, so a token that is plugged in appears.
  Token makers' modules  modules registered for this user from Control
                       Center (~/.config/pkcs11/modules), each with Remove,
                       and "Register a module…" for a token whose maker ships
                       its own PKCS#11 library (Watchdata ProxKey, Longmai
                       mToken and others) once its Linux driver is installed;
                       the library must be a protected system file
                       (securitykeys.check_module_path).

Where the certificates are used: Firefox ESR loads every module through
p11-kit (Boswas sets its SecurityDevices policy), so signing websites (tax
filing, company registries, banks) see the token; LibreOffice signs
documents and PDFs with the certificates of Firefox's store (File > Digital
Signatures); Thunderbird signs mail after the module is loaded in its
settings.
"""

from __future__ import annotations

import boswas_fluent as fluent
from PySide6.QtWidgets import QWidget

from ... import commands, securitykeys, userfiles
from ...errors import Failed
from . import context
from .system import READ_TIMEOUT, FilesSection, ToolSection
from .widgets import RowList, ask, window_of

HELP = ("Firefox ESR uses the certificates on your smart card or token for signing websites, such as tax filing "
        "and company registries: open the website and choose your certificate when it asks. LibreOffice signs "
        "documents and PDFs with them (File > Digital Signatures), through Firefox's certificate store. Feitian "
        "ePass2003 tokens, PIV cards and most smart cards work as they are; for other tokens install the "
        "maker's Linux driver, then register its module below if it does not appear.")


class SecurityKeysSection(ToolSection):
    page = "security-keys"
    title = "Readers and tokens"
    order = 10
    keywords = ("smart card", "smartcard", "token", "usb token", "dsc", "digital signature", "signing",
                "pkcs11", "pkcs#11", "card reader", "epass2003", "proxkey", "mtoken", "certificate", "piv",
                "yubikey", "security key")

    def __init__(self, parent: QWidget | None = None, *, runner=None):
        super().__init__(parent)
        self.runner = runner or context.runner()
        self.add(fluent.Label(HELP, "body", self, tone="secondary", wrap=True))
        self.readers_title = self.add(fluent.Label("Card readers", "body-strong", self))
        self.readers = self.add(RowList(self))
        self.no_readers = self.add(fluent.SettingsCard(
            "No card reader or token is connected", "Plug in your USB token or card reader; it appears here.",
            fluent.icon("dialog-password-symbolic"), None, self))
        self.tokens_title = self.add(fluent.Label("Tokens and cards", "body-strong", self))
        self.tokens = self.add(RowList(self))
        self.no_tokens = self.add(fluent.SettingsCard(
            "No token or card is readable", "", fluent.icon("security-high-symbolic"), None, self))
        for widget in (self.readers, self.no_readers, self.tokens, self.no_tokens):
            widget.hide()
        self.state: tuple = ([], [], "")

    def read(self):
        readers, reason = [], ""
        if self.runner.available(commands.EXECUTABLES["opensc-tool"]):
            result = self.runner.run(commands.argv("opensc-tool", "--list-readers"), READ_TIMEOUT)
            readers = securitykeys.parse_readers(result.stdout)
            if not readers:
                reason = securitykeys.no_readers_reason(result.stdout + result.stderr, result.code)
        else:
            reason = "Smart card support (the package opensc) is not installed."
        modules = []
        if self.runner.available(commands.EXECUTABLES["p11-kit"]):
            result = self.runner.run(commands.argv("p11-kit", "list-modules"), READ_TIMEOUT)
            if result.code == 0:
                modules = securitykeys.parse_modules(result.stdout)
        return readers, modules, reason

    def show_state(self, state) -> None:
        readers, modules, reason = state
        self.state = state
        by_index = {reader.index: reader for reader in readers}
        self.readers.sync(list(by_index), lambda _i: fluent.SettingsCard("", "", fluent.icon(
            "dialog-password-symbolic"), None, self.readers), lambda index, card: (
            card.set_title(by_index[index].name),
            card.set_description(("A card or token is in it" if by_index[index].card else "Empty")
                                 + (" · PIN pad" if by_index[index].pin_pad else ""))))
        self.no_readers.setVisible(not readers)
        self.no_readers.set_description(reason or "Plug in your USB token or card reader; it appears here.")
        tokens = [(module, token) for module in modules for token in module.tokens]
        keys = [f"{module.name}/{index}" for index, (module, _token) in enumerate(tokens)]
        by_key = dict(zip(keys, tokens))

        def update(key: str, card: fluent.SettingsCard) -> None:
            module, token = by_key[key]
            card.set_title(token.title)
            card.set_description(" · ".join(part for part in (token.manufacturer, token.model,
                                                              module.description or module.name) if part))

        self.tokens.sync(keys, lambda _k: fluent.SettingsCard("", "", fluent.icon("security-high-symbolic"), None,
                                                              self.tokens), update)
        self.no_tokens.setVisible(not tokens)
        names = ", ".join(module.description or module.name for module in modules)
        self.no_tokens.set_description(f"Modules that look for them: {names}." if names else
                                       "No PKCS#11 module is registered (the package opensc-pkcs11).")


class TokenModulesSection(FilesSection):
    page = "security-keys"
    title = "Token makers' modules"
    order = 20
    keywords = ("pkcs11 module", "token driver", "register module", "proxkey", "mtoken", "watchdata", "vendor")

    def __init__(self, parent: QWidget | None = None, *, environ=None):
        super().__init__(parent, environ=environ)
        self.register_button = fluent.Button("Register a module…", self)
        self.register_button.setAccessibleName("Register a token maker's PKCS#11 module")
        self.register_button.clicked.connect(self.choose)
        self.add(fluent.SettingsCard(
            "Register a module for your account", "For a token whose maker's driver is installed but does not "
            "appear above: choose its PKCS#11 library (a .so file below /usr/lib or /opt).",
            fluent.icon("application-x-sharedlib", "dialog-password-symbolic"), self.register_button, self))
        self.list = self.add(RowList(self))
        self.modules: list[tuple[str, str]] = []

    def watched(self) -> list[str]:
        try:
            return [userfiles.pkcs11_user_dir(self.environ)]
        except userfiles.UserFileError:
            return []

    def activate(self) -> None:
        super().activate()
        self._poll.stop()

    def read(self):
        return userfiles.list_pkcs11_modules(self.environ)

    def show_state(self, modules) -> None:
        self.modules = modules
        by_name = dict(modules)

        def create(name: str) -> fluent.SettingsCard:
            button = fluent.Button("Remove", self.list)
            button.clicked.connect(lambda _c=False, n=name: self.remove(n))
            return fluent.SettingsCard(name, "", fluent.icon("application-x-sharedlib"), button, self.list)

        def update(name: str, card: fluent.SettingsCard) -> None:
            card.set_description(by_name[name])
            card.control().setEnabled(not self.busy)
            card.control().setAccessibleName(f"Remove the module {name}")

        self.list.sync(list(by_name), create, update)

    def set_enabled(self, enabled: bool) -> None:
        self.register_button.setEnabled(enabled)
        if self.modules:
            self.show_state(self.modules)

    def choose(self) -> None:
        window = window_of(self)
        if window is None:
            return
        path = window.choose_file("Choose the token maker's PKCS#11 library", "PKCS#11 libraries (*.so *.so.*)")
        if path:
            self.register(path)

    def register(self, path: str) -> None:
        environ = self.environ

        def apply() -> None:
            try:
                userfiles.register_pkcs11_module(environ, path)
            except userfiles.UserFileError as exc:
                raise Failed(str(exc)) from None

        self.change(apply, "The module was registered. Restart Firefox and LibreOffice to use the token.")

    def remove(self, name: str) -> None:
        if not ask(self, f"Remove the module {name}?", "Programs no longer see the tokens it drives after they "
                   "are restarted. The token maker's driver stays installed.", "Remove"):
            return
        environ = self.environ

        def apply() -> None:
            try:
                userfiles.unregister_pkcs11_module(environ, name)
            except userfiles.UserFileError as exc:
                raise Failed(str(exc)) from None

        self.change(apply, f"The module {name} was removed.")


SECTIONS = (SecurityKeysSection, TokenModulesSection)
