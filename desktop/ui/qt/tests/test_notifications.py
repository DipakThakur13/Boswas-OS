"""notifications.py: Notify with exactly ``susssasa{sv}i``, on a private bus, against a strict service.

The service is ``notification_service.py``: it speaks the wire protocol itself, publishes the plain
freedesktop introspection data (as the desktop's zbus service does, without QtDBus's type annotations) and
refuses any other signature. With such a service, QtDBus (Qt 6.8, Debian 13) cannot type the hints of a
QDBusInterface call, and QDBusMessage sends replaces_id as ``i``: the old calls of the toolkit, the Clock's
reminders and the security notices never arrived. Run this suite with Debian's PySide6 (6.8.2.1) as well as
a newer one.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import support

if support.PYSIDE:
    from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, QCoreApplication, QMetaObject, Qt
    from PySide6.QtDBus import QDBusConnection, QDBusInterface

    from boswas_fluent import notifications

HERE = Path(__file__).resolve().parent
STAND_IN = HERE / "notification_service.py"
DAEMON = shutil.which("dbus-daemon")


class PrivateBus:
    """A session bus of its own (dbus-daemon) with the stand-in notification service on it."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="bf-bus-", dir="/tmp")      # short socket paths
        self.tmp = Path(self._tmp.name)
        self.processes: list[subprocess.Popen] = []
        self.daemon = self._start([DAEMON, "--session", "--nofork", "--print-address=1",
                                   f"--address=unix:path={self.tmp}/bus"], stdout=subprocess.PIPE)
        self.address = self.daemon.stdout.readline().strip()
        if not self.address.startswith("unix:"):
            raise RuntimeError(f"dbus-daemon did not start: {self.address!r}")
        self.env = dict(os.environ, DBUS_SESSION_BUS_ADDRESS=self.address)
        self.log = self.tmp / "service.log"
        self.service: subprocess.Popen | None = None

    def _start(self, argv: list[str], **kwargs) -> subprocess.Popen:
        process = subprocess.Popen(argv, text=True, stderr=subprocess.DEVNULL, **kwargs)
        self.processes.append(process)
        return process

    def start_service(self) -> None:
        self.service = self._start([sys.executable, "-I", "-B", str(STAND_IN), str(self.log)],
                                   stdin=subprocess.PIPE, env=self.env)
        if not wait_for(lambda: self.calls("ready")):
            raise RuntimeError("the stand-in notification service did not start")

    def tell(self, command: str) -> None:
        self.service.stdin.write(command + "\n")
        self.service.stdin.flush()

    def calls(self, kind: str = "Notify") -> list[dict]:
        try:
            lines = self.log.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [entry for entry in map(json.loads, lines) if entry["call"] == kind]

    def close(self) -> None:
        for process in reversed(self.processes):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    stream.close()
        self._tmp.cleanup()


def wait_for(condition, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return bool(condition())


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
@unittest.skipUnless(DAEMON, "dbus-daemon is not installed")
class NotifyTypesTest(unittest.TestCase):
    def setUp(self):
        self.app = QCoreApplication.instance() or QCoreApplication(["test"])
        self.bus_process = PrivateBus()
        self.addCleanup(self.bus_process.close)
        self.bus_process.start_service()
        self.names: list[str] = []

    def tearDown(self):
        for name in self.names:
            QDBusConnection.disconnectFromBus(name)

    def connection(self) -> "QDBusConnection":
        name = f"test-{os.getpid()}-{id(self)}-{len(self.names)}"
        bus = QDBusConnection.connectToBus(self.bus_process.address, name)
        self.names.append(name)
        self.assertTrue(bus.isConnected())
        return bus

    def test_notify_sends_exactly_the_specification_types(self):
        bus = self.connection()
        interface = notifications.proxy(bus)
        self.assertEqual(interface.connection().name(), bus.name())
        hints = {"desktop-entry": "com.boswas.Example", "urgency": notifications.urgency_byte(2), "resident": True,
                 "x": 12}
        identifier = notifications.notify(interface, app_name="Example", summary="Copy finished",
                                          body="3 files &lt;b&gt;", icon="folder", actions=["default", "Open"],
                                          hints=hints, timeout_ms=0)
        self.assertGreater(identifier, 0)
        call = self.bus_process.calls()[-1]
        self.assertEqual(call["signature"], notifications.SIGNATURE)
        self.assertEqual((call["app"], call["replaces"], call["icon"], call["summary"], call["body"], call["actions"],
                          call["timeout"]),
                         ("Example", 0, "folder", "Copy finished", "3 files &lt;b&gt;", ["default", "Open"], 0))
        self.assertEqual(call["hints"], {"desktop-entry": ["s", "com.boswas.Example"], "urgency": ["y", 2],
                                         "resident": ["b", True], "x": ["i", 12]})
        # replaces_id is an unsigned number on the wire, also above 2**31.
        again = notifications.notify(interface, app_name="Example", summary="Updated", replaces_id=identifier)
        self.assertEqual((again, self.bus_process.calls()[-1]["replaces"]), (identifier, identifier))
        big = notifications.notify(interface, app_name="Example", summary="Big", replaces_id=0xFFFFFFF0)
        self.assertEqual((big, self.bus_process.calls()[-1]["replaces"]), (0xFFFFFFF0, 0xFFFFFFF0))
        # No action list, no hints: still "as" and "a{sv}", never "av".
        notifications.notify(interface, app_name="", summary="Plain")
        self.assertEqual(self.bus_process.calls()[-1]["signature"], notifications.SIGNATURE)
        self.assertEqual(self.bus_process.calls("refused"), [])
        notifications.close(interface, identifier)
        self.assertTrue(wait_for(lambda: self.bus_process.calls("CloseNotification")))
        self.assertEqual(self.bus_process.calls("CloseNotification")[0]["id"], identifier)

    def test_signals_arrive_on_the_proxy_connection(self):
        from PySide6.QtCore import SLOT, QObject, Slot

        class Receiver(QObject):
            def __init__(self):
                super().__init__()
                self.seen: list[tuple] = []

            @Slot("uint", str)
            def action(self, identifier, key):
                self.seen.append(("action", int(identifier), key))

            @Slot("uint", "uint")
            def closed(self, identifier, reason):
                self.seen.append(("closed", int(identifier), int(reason)))

        bus = self.connection()
        interface = notifications.proxy(bus)
        receiver = Receiver()
        connection = interface.connection()
        self.assertTrue(connection.connect(notifications.SERVICE, notifications.PATH, notifications.INTERFACE,
                                           "ActionInvoked", receiver, SLOT("action(uint,QString)")))
        self.assertTrue(connection.connect(notifications.SERVICE, notifications.PATH, notifications.INTERFACE,
                                           "NotificationClosed", receiver, SLOT("closed(uint,uint)")))
        identifier = notifications.notify(interface, app_name="Example", summary="Click me",
                                          actions=["default", "Open"])
        self.bus_process.tell(f"action {identifier} default")
        deadline = time.monotonic() + 10
        while len(receiver.seen) < 2 and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(receiver.seen, [("action", identifier, "default"), ("closed", identifier, 2)])

    def test_the_untyped_interface_is_what_qtdbus_makes_by_itself(self):
        """Why the module exists: an interface made from the service's own introspection data cannot be
        called with a QVariantMap, and a QDBusMessage sends "i" (and "av" for an empty list)."""
        bus = self.connection()
        plain = QDBusInterface(notifications.SERVICE, notifications.PATH, notifications.INTERFACE, bus)
        self.assertTrue(plain.isValid())
        if plain.metaObject().indexOfMethod(notifications.NOTIFY) < 0:
            with self.assertRaises(RuntimeError):
                QMetaObject.invokeMethod(plain, "Notify", Qt.ConnectionType.DirectConnection, Q_RETURN_ARG("uint"),
                                         Q_ARG(str, "a"), Q_ARG("uint", 0), Q_ARG(str, ""), Q_ARG(str, "s"),
                                         Q_ARG(str, ""), Q_ARG("QStringList", []), Q_ARG("QVariantMap", {}),
                                         Q_ARG(int, -1))
            # The connection now knows the interface without types: the module refuses to call through it.
            with self.assertRaises(notifications.NotificationError):
                notifications.proxy(bus)
        from PySide6.QtDBus import QDBus
        reply = plain.callWithArgumentList(QDBus.CallMode.Block, "Notify", ["a", 0, "", "s", "", ["x"], {}, -1])
        self.assertEqual(reply.errorName(), "org.freedesktop.DBus.Error.InvalidArgs")
        self.assertEqual(self.bus_process.calls(), [])
        self.assertTrue(self.bus_process.calls("refused"))

    def test_without_a_service_the_call_fails_quickly_and_says_why(self):
        bus = self.connection()
        interface = notifications.proxy(bus)
        self.bus_process.tell("quit")
        self.bus_process.service.wait(10)
        began = time.monotonic()
        with self.assertRaises(notifications.NotificationError) as raised:
            notifications.notify(interface, app_name="Example", summary="Nobody")
        self.assertLess(time.monotonic() - began, notifications.TIMEOUT_MS / 1000 + 1)
        self.assertTrue(str(raised.exception))

    def test_bad_actions_and_no_bus(self):
        interface = notifications.proxy(self.connection())
        with self.assertRaises(notifications.NotificationError):
            notifications.notify(interface, app_name="Example", summary="odd", actions=["only-a-key"])
        self.assertEqual(self.bus_process.calls(), [])
        self.assertEqual(notifications.urgency_byte(9).currentSignature(), "y")
        notifications.close(interface, 0)               # nothing happens
        notifications.close(interface, -5)
        self.assertEqual(self.bus_process.calls("CloseNotification"), [])


@unittest.skipUnless(support.PYSIDE, support.SKIP_QT)
@unittest.skipUnless(DAEMON, "dbus-daemon is not installed")
class ToolkitNotifyTest(unittest.TestCase):
    """fluent.notify in a process of its own, against the strict service on a private bus."""

    def test_notify_reaches_a_strict_notification_service(self):
        bus = PrivateBus()
        self.addCleanup(bus.close)
        bus.start_service()
        script = bus.tmp / "notify_check.py"
        script.write_text(NOTIFY_CHECK.replace("@QT_DIR@", str(support.QT_DIR)))
        environment = dict(bus.env, QT_QPA_PLATFORM="offscreen")
        done = subprocess.run([sys.executable, "-B", str(script)], capture_output=True, text=True, timeout=60,
                              env=environment)
        self.assertIn("ID 1", done.stdout, done.stdout + done.stderr)
        call = bus.calls()[-1]
        self.assertEqual((call["signature"], call["app"], call["replaces"], call["icon"], call["summary"],
                          call["body"], call["actions"], call["hints"], call["timeout"]),
                         (notifications.SIGNATURE, "Example", 0, "folder", "Copy finished", "3 files &lt;b&gt;", [],
                          {"desktop-entry": ["s", "com.boswas.Example"]}, 3000))


NOTIFY_CHECK = r'''
import sys

sys.path.insert(0, "@QT_DIR@")
from PySide6.QtWidgets import QApplication

import boswas_fluent as fluent

app = QApplication(["check"])
app.setApplicationDisplayName("Example")
app.setDesktopFileName("com.boswas.Example")
print("ID", fluent.notify("Copy finished", "3 files <b>", icon="folder", timeout_ms=3000), flush=True)
'''


if __name__ == "__main__":
    unittest.main()
