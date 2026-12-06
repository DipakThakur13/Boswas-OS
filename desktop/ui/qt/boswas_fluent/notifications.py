"""Calls to org.freedesktop.Notifications with exactly the types of the specification (QtDBus only).

``Notify`` is ``susssasa{sv}i`` -> ``u``: an unsigned ``replaces_id`` and a
dictionary of variants for the hints. A notification service written with
zbus (boswas-services, the desktop's own) or GLib refuses any other
signature. PySide cannot send that by itself:

* ``QDBusMessage`` and ``QDBusAbstractInterface.call`` turn a Python number
  into ``i``, never ``u``, and an empty list into ``av``;
* ``QDBusArgument << number`` picks the 16-bit ``q``;
* ``QMetaObject.invokeMethod`` on a ``QDBusInterface`` types every argument
  from the interface's meta-object, but QtDBus (6.8, Debian 13, and later
  versions too) builds that meta-object from the service's introspection
  data and maps ``a{sv}`` to ``QVariantMap`` only when the data carries
  QtDBus's own type annotation, which other services do not write. Without
  it the hints are an unusable ``QDBusRawType<0x617b73767d>`` and the call
  fails with "No such method".

So the meta-object comes from us: QtDBus keeps one meta-object per
connection and interface name, made the first time the interface is
introspected on that connection. ``proxy()`` uses a connection of its own
(``CONNECTION``, or a connection a test hands in), first introspects a
private object that declares the interface with the right Qt types
(``_Declaration``, exported on our own connection for that moment only),
and only then creates the interface of the real service, which reuses that
meta-object. It checks that the meta-object it got has the typed ``Notify``
and refuses to call otherwise, so a call is either exactly
``susssasa{sv}i`` or not made at all. Every call blocks for at most
``TIMEOUT_MS``; signals (``ActionInvoked``, ``NotificationClosed``) are best
subscribed on ``proxy.connection()``, the connection the calls go out on.
"""

from __future__ import annotations

import os

SERVICE = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
INTERFACE = "org.freedesktop.Notifications"
SIGNATURE = "susssasa{sv}i"
CONNECTION = "boswas-fluent-notifications"
TIMEOUT_MS = 3000
NOTIFY = "Notify(QString,uint,QString,QString,QString,QStringList,QVariantMap,int)"
CLOSE = "CloseNotification(uint)"
_DECLARATION_PATH = "/org/boswas/Fluent/NotificationTypes"
_MAX_TEXT = {"app_name": 200, "icon": 200, "summary": 500, "body": 4000}
_MAX_ACTIONS = 16


class NotificationError(Exception):
    """A notification was not shown; the text says why."""


def _bus_reachable() -> bool:
    """Whether a session bus can be reached without Qt starting one of its own (an address, or a runtime dir)."""
    from .desktop import runtime_dir
    return bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS")) or runtime_dir() is not None


def session_connection():
    """This process's connection for notifications (a connection of its own to the session bus), or None."""
    try:
        from PySide6.QtDBus import QDBusConnection
    except ImportError:
        return None
    if not _bus_reachable():
        return None
    bus = QDBusConnection.connectToBus(QDBusConnection.BusType.SessionBus, CONNECTION)
    return bus if bus.isConnected() else None


def _declaration_class():
    from PySide6.QtCore import ClassInfo, QObject, Signal, Slot

    @ClassInfo({"D-Bus Interface": INTERFACE})
    class _Declaration(QObject):
        """The interface with its Qt types; never called (it is exported only while it is introspected)."""

        ActionInvoked = Signal("uint", str)
        NotificationClosed = Signal("uint", "uint")

        @Slot(str, "uint", str, str, str, "QStringList", "QVariantMap", int, result="uint")
        def Notify(self, *_arguments):          # noqa: N802 (the D-Bus name)
            return 0

        @Slot("uint")
        def CloseNotification(self, _identifier):       # noqa: N802
            return None

    return _Declaration


def _has_typed_notify(interface) -> bool:
    meta = interface.metaObject()
    return meta.indexOfMethod(NOTIFY) >= 0 and meta.indexOfMethod(CLOSE) >= 0


def _declare(bus) -> None:
    """Make QtDBus's meta-object for INTERFACE on ``bus`` the typed one. Once it is, this costs nothing more
    than the local lookup; when the connection had made an untyped one before, NotificationError."""
    from PySide6.QtDBus import QDBusConnection, QDBusInterface
    declaration = _declaration_class()()
    options = QDBusConnection.RegisterOption.ExportAllSlots | QDBusConnection.RegisterOption.ExportAllSignals
    if not bus.registerObject(_DECLARATION_PATH, declaration, options):
        raise NotificationError("the notification types could not be declared on this connection")
    try:
        local = QDBusInterface(bus.baseService(), _DECLARATION_PATH, INTERFACE, bus)
        typed = local.isValid() and _has_typed_notify(local)
    finally:
        bus.unregisterObject(_DECLARATION_PATH)
    if not typed:
        raise NotificationError("QtDBus did not take the notification types")


def proxy(bus=None, parent=None):
    """The interface of the notification service with typed methods, on ``bus`` (default:
    ``session_connection()``). Raises NotificationError when there is no bus or the types cannot be had."""
    from PySide6.QtDBus import QDBusInterface
    if bus is None:
        bus = session_connection()
    if bus is None or not bus.isConnected():
        raise NotificationError("there is no session bus")
    _declare(bus)
    interface = QDBusInterface(SERVICE, PATH, INTERFACE, bus, parent)
    if not _has_typed_notify(interface):
        # The connection knew the interface before (untyped): calling would send the wrong types.
        interface.deleteLater()
        raise NotificationError("this connection has an untyped notification interface")
    interface.setTimeout(TIMEOUT_MS)
    return interface


def urgency_byte(level: int):
    """The urgency (0 low, 1 normal, 2 critical) as a D-Bus byte for the ``urgency`` hint, or None when this
    PySide cannot build one (a one-character string selects QDBusArgument's byte operator)."""
    from PySide6.QtDBus import QDBusArgument
    argument = QDBusArgument()
    try:
        argument << chr(max(0, min(2, int(level))))
    except (TypeError, ValueError, OverflowError):
        return None
    return argument if argument.currentSignature() == "y" else None


def _text(value: object, limit: int) -> str:
    return value[:limit] if isinstance(value, str) else ""


def notify(interface, *, app_name: str, summary: str, body: str = "", icon: str = "", replaces_id: int = 0,
           actions: list[str] | tuple[str, ...] = (), hints: dict | None = None, timeout_ms: int = -1) -> int:
    """Show a notification through ``interface`` (from ``proxy``); returns the ID the service gave it.

    ``actions`` alternates keys and labels. ``hints`` values: str, bool, int (sent as ``i``) or a QDBusArgument
    (``urgency_byte``). ``timeout_ms``: -1 the service decides, 0 never expires. Raises NotificationError.
    """
    from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, QMetaObject, Qt
    actions = [str(item)[:200] for item in list(actions)[:2 * _MAX_ACTIONS]]
    if len(actions) % 2:
        raise NotificationError("actions are pairs of a key and a label")
    try:
        replaces = max(0, min(0xFFFFFFFF, int(replaces_id)))
        timeout = max(-1, min(0x7FFFFFFF, int(timeout_ms)))
        result = QMetaObject.invokeMethod(
            interface, "Notify", Qt.ConnectionType.DirectConnection, Q_RETURN_ARG("uint"),
            Q_ARG(str, _text(app_name, _MAX_TEXT["app_name"])), Q_ARG("uint", replaces),
            Q_ARG(str, _text(icon, _MAX_TEXT["icon"])), Q_ARG(str, _text(summary, _MAX_TEXT["summary"])),
            Q_ARG(str, _text(body, _MAX_TEXT["body"])), Q_ARG("QStringList", actions),
            Q_ARG("QVariantMap", dict(hints or {})), Q_ARG(int, timeout))
    except (RuntimeError, TypeError, ValueError, OverflowError) as exc:
        raise NotificationError(str(exc) or "the call could not be made") from None
    if isinstance(result, bool) or not isinstance(result, int) or result <= 0:
        raise NotificationError(interface.lastError().message() or "the notification service did not answer")
    return int(result)


def close(interface, identifier: int) -> None:
    """Take a notification away (nothing happens when it is gone already or the call fails)."""
    from PySide6.QtCore import Q_ARG, QMetaObject, Qt
    if not isinstance(identifier, int) or not 0 < identifier <= 0xFFFFFFFF:
        return
    try:
        QMetaObject.invokeMethod(interface, "CloseNotification", Qt.ConnectionType.DirectConnection,
                                 Q_ARG("uint", identifier))
    except (RuntimeError, TypeError, ValueError):
        pass
