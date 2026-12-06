"""The dialogs that set up 802.1X ("enterprise") sign-in and VPNs, and the saving of their profiles.

EnterpriseDialog   how a Wi-Fi or wired network signs the person in: PEAP or TTLS (with MSCHAPv2, GTC, PAP,
                   ...) with a user name and password, or TLS with a certificate and key; how the network's
                   certificate is checked (the system's authorities, a file, the saved one kept when editing,
                   or not at all, with a warning); the domain the certificate must be for (required with the
                   system's authorities); an anonymous identity; whether the password is
                   remembered (by NetworkManager) or asked each time (by the desktop's secret agent).
VpnDialog          a VPN typed in by hand: OpenConnect (AnyConnect, GlobalProtect, ...), L2TP/IPsec with a
                   pre-shared key, Cisco IPsec (vpnc), OpenVPN with a user name and password.
ProfileSaver       sends a profile to the services bridge (profile-save) and calls back with its answer.

The profiles are built by nmprofiles; certificate files are named by path and read by the bridge.
Passwords stay in their boxes until Save and are emptied when the dialog closes.
"""

from __future__ import annotations

import itertools

import boswas_fluent as fluent
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLineEdit, QWidget

from ... import nmprofiles as nmp
from ... import servicebridge as sb
from .. import bridgeclient

_requests = itertools.count(1)
SAVE_SECONDS = 130.0           # NetworkManager may wait for polkit's password dialog


def _line(parent: QWidget, name: str, text: str = "", placeholder: str = "") -> QLineEdit:
    field = QLineEdit(text, parent)
    field.setAccessibleName(name)
    field.setPlaceholderText(placeholder)
    field.setMinimumWidth(260)
    return field


def _password(parent: QWidget, name: str, placeholder: str = "") -> fluent.PasswordBox:
    box = fluent.PasswordBox(parent, placeholder=placeholder or name)
    box.setAccessibleName(name)
    box.setMaxLength(nmp.MAX_TEXT)
    return box


def _combo(parent: QWidget, name: str, items: dict, current: str) -> QComboBox:
    combo = QComboBox(parent)
    combo.setAccessibleName(name)
    for key, label in items.items():
        combo.addItem(label, key)
    index = combo.findData(current)
    combo.setCurrentIndex(max(index, 0))
    return combo


class _FileRow(QWidget):
    """A certificate file: its path and Browse…"""

    def __init__(self, parent: QWidget, name: str, path: str, choose):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.field = _line(self, name, path, "No file chosen")
        self.field.setReadOnly(True)
        self.button = fluent.Button("Browse…", self)
        self.button.setAccessibleName(f"Choose the file: {name}")
        self.button.clicked.connect(self._browse)
        layout.addWidget(self.field, 1)
        layout.addWidget(self.button)
        self.choose = choose

    def _browse(self) -> None:
        path = self.choose() if self.choose is not None else None
        if path:
            self.field.setText(path)

    def path(self) -> str:
        return self.field.text()


class _Form(fluent.ContentDialog):
    """A dialog with a form, a line for what is wrong, and Save enabled only when nothing is."""

    def __init__(self, parent: QWidget, title: str, text: str):
        super().__init__(parent, title, text, primary="Save", close="Cancel")
        self.form_holder = QWidget(self)
        self.form = QFormLayout(self.form_holder)
        self.form.setContentsMargins(0, 4, 0, 4)
        self.form.setVerticalSpacing(8)
        self.form.setHorizontalSpacing(16)
        self.content_layout.addWidget(self.form_holder)
        self.problem = fluent.Label("", "caption", self, tone="danger", wrap=True)
        self.problem.setMinimumHeight(2 * self.problem.fontMetrics().lineSpacing())
        self.content_layout.addWidget(self.problem)

    def row(self, label: str, widget: QWidget) -> QWidget:
        self.form.addRow(fluent.Label(label, "body", self.form_holder), widget)
        return widget

    def show_row(self, widget: QWidget, visible: bool) -> None:
        widget.setVisible(visible)
        label = self.form.labelForField(widget)
        if label is not None:
            label.setVisible(visible)

    def done(self, result) -> None:
        # The owner reads the values when `finished` is emitted (inside done); then the boxes are emptied.
        super().done(result)
        for box in self.findChildren(fluent.PasswordBox):
            box.clear()


class EnterpriseDialog(_Form):
    """802.1X settings of a Wi-Fi network (``ssid``) or a wired connection."""

    def __init__(self, parent: QWidget, title: str, eap: nmp.Eap | None = None, *, choose=None, wifi: bool = True):
        eap = eap or nmp.Eap()
        super().__init__(parent, title, "How this network signs you in (802.1X). Your organisation's IT "
                         "department has these details." if wifi else
                         "Wired networks in many offices sign devices in (802.1X). Your IT department has these "
                         "details.")
        self.editing = eap.editing
        self.method = self.row("Sign-in method", _combo(self, "Sign-in method", nmp.EAP_METHODS, eap.method))
        self.inner = self.row("Inside the tunnel", QComboBox(self))
        self.inner.setAccessibleName("Inside the tunnel")
        self.identity = self.row("User name", _line(self, "User name", eap.identity, "you@example.com"))
        self.password = self.row("Password", _password(self, "Password",
                                                        "Leave empty to keep the saved one" if eap.editing else ""))
        self.client_cert = self.row("Your certificate", _FileRow(self, "Your certificate", eap.client_cert, choose))
        self.private_key = self.row("Private key", _FileRow(self, "Private key", eap.private_key, choose))
        self.key_password = self.row("Key password", _password(self, "Private key password"))
        self.remember = QCheckBox("Remember my password", self)
        self.remember.setChecked(eap.remember)
        self.row("", self.remember)
        self.anonymous = self.row("Anonymous identity", _line(self, "Anonymous identity", eap.anonymous,
                                                               "Optional, such as anonymous@example.com"))
        # An edited profile's certificate cannot be read back: it is kept unless another choice is made.
        choices = {"keep": nmp.CA_KEEP, **nmp.CA_CHOICES} if eap.ca == "keep" else nmp.CA_CHOICES
        self.ca = self.row("CA certificate", _combo(self, "CA certificate", choices, eap.ca))
        self.ca_file = self.row("CA certificate file", _FileRow(self, "CA certificate file", eap.ca_file, choose))
        self.domain = self.row("Domain", _line(self, "Domain", eap.domain, "radius.example.com"))
        self.domain.setToolTip("The name in the network's certificate, or the domain it ends with. Your "
                               "organisation's IT department has it. Required with the system certificates.")
        self.warning = fluent.InfoBar("warning", parent=self, closable=False)
        self.warning.show_message("warning", "Without checking the certificate, anybody nearby who names a network "
                                  "the same can read your password.")
        self.content_layout.insertWidget(self.content_layout.count() - 1, self.warning)
        self._fill_inner(eap.inner)
        for widget in (self.method, self.inner, self.ca):
            widget.currentIndexChanged.connect(self._sync)
        for widget in (self.identity, self.password, self.anonymous, self.domain, self.key_password,
                       self.client_cert.field, self.private_key.field, self.ca_file.field):
            widget.textChanged.connect(self._sync)
        self.remember.toggled.connect(self._sync)
        self._sync()

    def _fill_inner(self, current: str) -> None:
        method = self.method.currentData()
        self.inner.blockSignals(True)
        self.inner.clear()
        for key in nmp.INNER_METHODS.get(method, ()):
            self.inner.addItem(nmp.INNER_LABELS[key], key)
        self.inner.setCurrentIndex(max(self.inner.findData(current), 0))
        self.inner.blockSignals(False)

    def eap(self) -> nmp.Eap:
        return nmp.Eap(method=self.method.currentData(), inner=self.inner.currentData() or "mschapv2",
                       identity=self.identity.text(), password=self.password.text(), remember=self.remember.isChecked(),
                       anonymous=self.anonymous.text().strip(), ca=self.ca.currentData(), ca_file=self.ca_file.path(),
                       domain=self.domain.text().strip(), client_cert=self.client_cert.path(),
                       private_key=self.private_key.path(), key_password=self.key_password.text(),
                       editing=self.editing)

    def _sync(self, *_args) -> None:
        method = self.method.currentData()
        if self.inner.count() != len(nmp.INNER_METHODS.get(method, ())) or \
                (self.inner.count() and self.inner.itemData(0) not in nmp.INNER_METHODS.get(method, ())):
            self._fill_inner(self.inner.currentData() or "mschapv2")
        tls = method == "tls"
        for widget in (self.client_cert, self.private_key, self.key_password):
            self.show_row(widget, tls)
        for widget in (self.inner, self.password):
            self.show_row(widget, not tls)
        self.remember.setText("Remember the key password" if tls else "Remember my password")
        self.show_row(self.ca_file, self.ca.currentData() == "file")
        self.show_row(self.domain, self.ca.currentData() != "none")
        self.warning.setVisible(self.ca.currentData() == "none")
        problem = nmp.eap_problem(self.eap())
        self.problem.setText(problem)
        self.primary_button.setEnabled(not problem)


class VpnDialog(_Form):
    """A VPN typed in by hand (or one of these, to edit)."""

    def __init__(self, parent: QWidget, vpn: nmp.Vpn | None = None, *, choose=None):
        vpn = vpn or nmp.Vpn()
        super().__init__(parent, "Edit VPN connection" if vpn.editing else "Add a VPN connection",
                         "The details come from your organisation or VPN provider. When the VPN asks for a password "
                         "or a code, the desktop asks you as it connects.")
        self.vpn = vpn
        self.kind = self.row("VPN type", _combo(self, "VPN type", nmp.VPN_LABELS, vpn.kind))
        self.kind.setEnabled(not vpn.editing)
        self.name = self.row("Connection name", _line(self, "Connection name", vpn.name, "Work VPN"))
        self.gateway = self.row("Server", _line(self, "Server name or address", vpn.gateway, "vpn.example.com"))
        self.protocol = self.row("Server type", _combo(self, "Server type", nmp.OPENCONNECT_PROTOCOLS, vpn.protocol))
        self.user = self.row("User name", _line(self, "User name", vpn.user))
        self.password = self.row("Password", _password(self, "Password",
                                                        "Leave empty to keep the saved one" if vpn.editing else ""))
        self.remember = QCheckBox("Remember my password", self)
        self.remember.setChecked(vpn.remember)
        self.row("", self.remember)
        self.group = self.row("Group name", _line(self, "Group name", vpn.group))
        self.group_password = self.row("Group password", _password(self, "Group password"))
        self.psk = self.row("Pre-shared key", _password(self, "Pre-shared key",
                                                         "Leave empty to keep the saved one" if vpn.editing else ""))
        self.ca_file = self.row("CA certificate", _FileRow(self, "CA certificate", vpn.ca_file, choose))
        self.kind.currentIndexChanged.connect(self._sync)
        self.protocol.currentIndexChanged.connect(self._sync)
        for widget in (self.name, self.gateway, self.user, self.password, self.group, self.group_password, self.psk,
                       self.ca_file.field):
            widget.textChanged.connect(self._sync)
        self.remember.toggled.connect(self._sync)
        self._sync()

    def value(self) -> nmp.Vpn:
        return nmp.Vpn(kind=self.kind.currentData(), name=self.name.text(), gateway=self.gateway.text(),
                       user=self.user.text(), password=self.password.text(), remember=self.remember.isChecked(),
                       protocol=self.protocol.currentData(), group=self.group.text(),
                       group_password=self.group_password.text(), psk=self.psk.text(), ca_file=self.ca_file.path(),
                       editing=self.vpn.editing, data=dict(self.vpn.data))

    def _sync(self, *_args) -> None:
        kind = self.kind.currentData()
        openconnect = kind == "openconnect"
        self.show_row(self.protocol, openconnect)
        for widget in (self.password, self.remember):
            self.show_row(widget, not openconnect)
        for widget in (self.group, self.group_password):
            self.show_row(widget, kind == "vpnc")
        self.show_row(self.psk, kind == "l2tp")
        self.show_row(self.ca_file, kind == "openvpn")
        problem = nmp.vpn_problem(self.value())
        self.problem.setText(problem)
        self.primary_button.setEnabled(not problem)


class ProfileSaver:
    """Saves profiles through the window's services bridge and calls back with (ok, uuid, message)."""

    def __init__(self, widget: QWidget, bridge=None):
        self.widget = widget
        self.bridge = bridge
        self.pending: dict[int, object] = {}
        self._connected = False

    def _bridge(self):
        if self.bridge is None:
            self.bridge = bridgeclient.for_widget(self.widget)
        if not self._connected:
            self.bridge.profile_saved.connect(self._saved)
            self._connected = True
        return self.bridge

    def save(self, profile: dict, done, uuid: str | None = None) -> bool:
        """Sends the profile; False (and nothing sent) when the bridge is not running or refuses its shape."""
        bridge = self._bridge()
        request = next(_requests)
        fields = {"request": request, "profile": profile}
        if uuid:
            fields["uuid"] = uuid
        try:
            command = sb.command("profile-save", **fields)
            sb.encode(command)
        except ValueError as exc:
            done(False, "", str(exc))
            return False
        if bridge.status() != sb.RUNNING:
            bridge.start()
        if not bridge.send(command):
            done(False, "", "The settings service is not running.")
            return False
        self.pending[request] = done
        return True

    def _saved(self, answer) -> None:
        done = self.pending.pop(getattr(answer, "request", -1), None)
        if done is not None:
            done(answer.ok, answer.uuid, answer.message)
