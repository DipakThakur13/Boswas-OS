"""boswas-control-center --security-notices: the desktop's device encryption and Secure Boot notices.

Started at sign-in (/etc/xdg/autostart/com.boswas.SecurityNotices.desktop). It reads the device encryption
state (deviceencryption.read: world-readable files root writes) and shows, through
org.freedesktop.Notifications:

  Secure Boot is off       when the organisation's signed policy requires it (REQUIRE_SECURE_BOOT): urgency
                           critical and resident, so it stays until it is dismissed, and it comes back at every
                           sign-in while Secure Boot stays off; the device is non-compliant meanwhile
  started with the key     the TPM did not unlock the disk at this start: seal it again if the firmware or
                           Secure Boot was changed, else tell the IT department

A click opens Privacy & security > Device encryption (gio launch of its desktop entry, the one program it
starts). With nothing to say it ends at once; otherwise it waits for a click for at most WAIT_MS.

The Notify call is made as the reminders' notifier does: through a QDBusInterface with typed arguments, so
the unsigned ID and the urgency byte have the types the service expects.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, SLOT, QCoreApplication, QMetaObject, QObject, Qt, QTimer, Slot
from PySide6.QtDBus import QDBusArgument, QDBusConnection, QDBusInterface

from .. import commands
from .. import deviceencryption as de
from ..errors import CommandFailed, CommandUnavailable

SERVICE = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
INTERFACE = "org.freedesktop.Notifications"
APP_NAME = "Boswas Security"
ICON = "security-high-symbolic"
DESKTOP_ENTRY = "com.boswas.DeviceEncryption"
WAIT_MS = 30 * 60 * 1000
TIMEOUT_MS = 3000


def urgency_byte(critical: bool) -> QDBusArgument | None:
    argument = QDBusArgument()
    try:
        argument << chr(2 if critical else 1)
    except (TypeError, ValueError, OverflowError):
        return None
    return argument if argument.currentSignature() == "y" else None


def hints(notice: de.Notice) -> dict[str, object]:
    out: dict[str, object] = {"desktop-entry": DESKTOP_ENTRY}
    urgency = urgency_byte(notice.critical)
    if urgency is not None:
        out["urgency"] = urgency
    if notice.critical:
        out["resident"] = True
    return out


def show(interface: QDBusInterface, notice: de.Notice) -> int:
    try:
        result = QMetaObject.invokeMethod(
            interface, "Notify", Qt.ConnectionType.DirectConnection, Q_RETURN_ARG("uint"),
            Q_ARG(str, APP_NAME), Q_ARG("uint", 0), Q_ARG(str, ICON), Q_ARG(str, notice.summary),
            Q_ARG(str, notice.body), Q_ARG("QStringList", ["default", "Open Device encryption"]),
            Q_ARG("QVariantMap", hints(notice)), Q_ARG(int, 0 if notice.critical else -1))
    except (RuntimeError, TypeError, ValueError):
        return 0
    return int(result) if isinstance(result, int) and not isinstance(result, bool) and result > 0 else 0


class Clicks(QObject):
    """A click on one of the notices opens the Device encryption page, then the helper ends."""

    def __init__(self, shown: set[int], runner, app) -> None:
        super().__init__()
        self.shown, self.runner, self.app = shown, runner, app

    @Slot("uint", str)
    def _on_action(self, identifier: int, _action: str) -> None:
        if identifier not in self.shown:
            return
        try:
            self.runner.start(commands.argv("gio", "launch", de.DESKTOP_ENTRY))
        except (CommandFailed, CommandUnavailable, ValueError):
            pass
        self.app.quit()


def main(root: str = "/", runner=None) -> int:
    items = de.notices(de.read(root))
    if not items:
        return 0
    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return 0
    interface = QDBusInterface(SERVICE, PATH, INTERFACE, bus)
    if not interface.isValid():
        return 0
    interface.setTimeout(TIMEOUT_MS)
    shown = {show(interface, notice) for notice in items} - {0}
    if not shown:
        return 0
    clicks = Clicks(shown, runner or commands.CommandRunner(), app)
    bus.connect(SERVICE, PATH, INTERFACE, "ActionInvoked", clicks, SLOT("_on_action(uint,QString)"))
    QTimer.singleShot(WAIT_MS, app.quit)
    app.exec()
    return 0
