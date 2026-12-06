"""A stand-in org.freedesktop.Notifications for tests, run as a program on a private session bus.

    python3 notification_service.py LOG

It speaks the D-Bus wire protocol itself (no Qt, no D-Bus library), so it behaves like the desktop's own
notification service (boswas-services, zbus) and not like a QtDBus peer:

* its introspection data is the plain freedesktop interface, without QtDBus type annotations (QtDBus of Qt
  6.8 maps ``a{sv}`` to QVariantMap only through such an annotation);
* a Notify call whose signature is not exactly ``susssasa{sv}i`` is refused with
  org.freedesktop.DBus.Error.InvalidArgs, as zbus refuses it (replaces_id sent as ``i`` instead of ``u``);
* the reply is a ``u``, the signals are ``ActionInvoked(us)`` and ``NotificationClosed(uu)``.

Every call it receives is written to LOG as a line of JSON (``call``, ``signature``, the arguments, the hints
as ``[signature, value]``). Commands on standard input: ``action ID KEY`` (ActionInvoked, then
NotificationClosed with reason 2), ``close ID REASON``, ``quit``. A ``{"call": "ready"}`` line is written
once the name is owned.
"""

from __future__ import annotations

import json
import os
import select
import socket
import struct
import sys

NAME = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
INTERFACE = NAME
NOTIFY_SIGNATURE = "susssasa{sv}i"
INTROSPECTION = """<!DOCTYPE node PUBLIC "-//freedesktop//DTD D-BUS Object Introspection 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/introspect.dtd">
<node>
  <interface name="org.freedesktop.Notifications">
    <method name="Notify">
      <arg name="app_name" type="s" direction="in"/>
      <arg name="replaces_id" type="u" direction="in"/>
      <arg name="app_icon" type="s" direction="in"/>
      <arg name="summary" type="s" direction="in"/>
      <arg name="body" type="s" direction="in"/>
      <arg name="actions" type="as" direction="in"/>
      <arg name="hints" type="a{sv}" direction="in"/>
      <arg name="expire_timeout" type="i" direction="in"/>
      <arg type="u" direction="out"/>
    </method>
    <method name="CloseNotification">
      <arg name="id" type="u" direction="in"/>
    </method>
    <method name="GetCapabilities">
      <arg type="as" direction="out"/>
    </method>
    <method name="GetServerInformation">
      <arg type="s" direction="out"/>
      <arg type="s" direction="out"/>
      <arg type="s" direction="out"/>
      <arg type="s" direction="out"/>
    </method>
    <signal name="NotificationClosed">
      <arg name="id" type="u"/>
      <arg name="reason" type="u"/>
    </signal>
    <signal name="ActionInvoked">
      <arg name="id" type="u"/>
      <arg name="action_key" type="s"/>
    </signal>
  </interface>
  <interface name="org.freedesktop.DBus.Introspectable">
    <method name="Introspect">
      <arg type="s" direction="out"/>
    </method>
  </interface>
  <interface name="org.freedesktop.DBus.Peer">
    <method name="Ping"/>
  </interface>
</node>
"""

_ALIGN = {"y": 1, "b": 4, "n": 2, "q": 2, "i": 4, "u": 4, "x": 8, "t": 8, "d": 8, "h": 4, "s": 4, "o": 4,
          "g": 1, "v": 1, "a": 4, "(": 8, "{": 8}
_FIXED = {"y": "B", "b": "I", "n": "h", "q": "H", "i": "i", "u": "I", "x": "q", "t": "Q", "d": "d", "h": "I"}
METHOD_CALL, METHOD_RETURN, ERROR, SIGNAL = 1, 2, 3, 4


def _complete(signature: str, start: int = 0) -> int:
    """The end of the single complete type that begins at ``start``."""
    code = signature[start]
    if code == "a":
        return _complete(signature, start + 1)
    if code in "({":
        close = ")" if code == "(" else "}"
        index = start + 1
        while signature[index] != close:
            index = _complete(signature, index)
        return index + 1
    return start + 1


def split(signature: str) -> list[str]:
    types, index = [], 0
    while index < len(signature):
        end = _complete(signature, index)
        types.append(signature[index:end])
        index = end
    return types


class Writer:
    def __init__(self, base: int = 0) -> None:
        self.data = bytearray()
        self.base = base             # where this buffer starts in the message (alignment is message-relative)

    def align(self, size: int) -> None:
        while (self.base + len(self.data)) % size:
            self.data.append(0)

    def write(self, kind: str, value) -> None:
        code = kind[0]
        self.align(_ALIGN[code])
        if code in _FIXED:
            self.data += struct.pack("<" + _FIXED[code], int(value) if code != "d" else float(value))
        elif code in "so":
            raw = value.encode("utf-8")
            self.data += struct.pack("<I", len(raw)) + raw + b"\0"
        elif code == "g":
            raw = value.encode("ascii")
            self.data += struct.pack("<B", len(raw)) + raw + b"\0"
        elif code == "v":
            inner, item = value
            self.write("g", inner)
            self.write(inner, item)
        elif code == "a":
            element = kind[1:]
            self.data += b"\0\0\0\0"
            length_at = len(self.data) - 4
            self.align(_ALIGN[element[0]])
            start = len(self.data)
            items = value.items() if element[0] == "{" else value
            for item in items:
                self.write(element, item)
            self.data[length_at:length_at + 4] = struct.pack("<I", len(self.data) - start)
        elif code in "({":
            for part, item in zip(split(kind[1:-1]), value):
                self.write(part, item)
        else:
            raise ValueError(f"cannot write {kind}")


class Reader:
    def __init__(self, data: bytes, base: int = 0) -> None:
        self.data, self.offset, self.base = data, 0, base

    def align(self, size: int) -> None:
        self.offset += (-(self.base + self.offset)) % size

    def read(self, kind: str):
        code = kind[0]
        self.align(_ALIGN[code])
        if code in _FIXED:
            fmt = "<" + _FIXED[code]
            (value,) = struct.unpack_from(fmt, self.data, self.offset)
            self.offset += struct.calcsize(fmt)
            return bool(value) if code == "b" else value
        if code in "so":
            (length,) = struct.unpack_from("<I", self.data, self.offset)
            value = self.data[self.offset + 4:self.offset + 4 + length].decode("utf-8")
            self.offset += 4 + length + 1
            return value
        if code == "g":
            length = self.data[self.offset]
            value = self.data[self.offset + 1:self.offset + 1 + length].decode("ascii")
            self.offset += 1 + length + 1
            return value
        if code == "v":
            inner = self.read("g")
            return [inner, self.read(inner)]
        if code == "a":
            (length,) = struct.unpack_from("<I", self.data, self.offset)
            self.offset += 4
            element = kind[1:]
            self.align(_ALIGN[element[0]])
            end = self.offset + length
            items = []
            while self.offset < end:
                items.append(self.read(element))
            return dict(items) if element[0] == "{" else items
        if code in "({":
            return [self.read(part) for part in split(kind[1:-1])]
        raise ValueError(f"cannot read {kind}")


class Bus:
    def __init__(self, address: str) -> None:
        path = None
        for part in address.split(";")[0].split(":", 1)[1].split(","):
            key, _, value = part.partition("=")
            if key == "path":
                path = value
        if path is None:
            raise SystemExit(f"unsupported bus address {address}")
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.connect(path)
        self.socket.sendall(b"\0AUTH EXTERNAL " + str(os.getuid()).encode().hex().encode() + b"\r\n")
        if not self._line().startswith(b"OK"):
            raise SystemExit("the bus refused the authentication")
        self.socket.sendall(b"BEGIN\r\n")
        self.serial = 0
        self.buffer = b""
        self.unique = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello")[0]

    def _line(self) -> bytes:
        line = b""
        while not line.endswith(b"\r\n"):
            chunk = self.socket.recv(1)
            if not chunk:
                raise SystemExit("the bus closed the connection")
            line += chunk
        return line

    def send(self, kind: int, fields: dict[int, tuple[str, object]], signature: str = "", body: list = (),
             flags: int = 0) -> int:
        self.serial += 1
        content = Writer()
        for part, value in zip(split(signature), body):
            content.write(part, value)
        if signature:
            fields = {**fields, 8: ("g", signature)}
        header = Writer()
        header.write("y", ord("l"))
        header.write("y", kind)
        header.write("y", flags)
        header.write("y", 1)
        header.write("u", len(content.data))
        header.write("u", self.serial)
        header.write("a(yv)", [(code, value) for code, value in fields.items()])
        header.align(8)
        self.socket.sendall(bytes(header.data) + bytes(content.data))
        return self.serial

    def _lengths(self) -> tuple[int, int] | None:
        """(header length, body length) of the first message when all of it has been received."""
        if len(self.buffer) < 16:
            return None
        body_length, = struct.unpack_from("<I", self.buffer, 4)
        fields_length, = struct.unpack_from("<I", self.buffer, 12)
        header_length = 16 + fields_length + (-(16 + fields_length)) % 8
        return (header_length, body_length) if len(self.buffer) >= header_length + body_length else None

    def pending(self) -> bool:
        return self._lengths() is not None

    def receive(self) -> dict | None:
        """One message, or None when the bus closed the connection."""
        while True:
            lengths = self._lengths()
            if lengths is not None:
                header_length, body_length = lengths
                raw, self.buffer = self.buffer[:header_length + body_length], self.buffer[header_length + body_length:]
                return self._parse(raw, header_length)
            chunk = self.socket.recv(65536)
            if not chunk:
                return None
            self.buffer += chunk

    @staticmethod
    def _parse(raw: bytes, header_length: int) -> dict:
        if raw[0:1] != b"l":
            raise SystemExit("big-endian messages are not supported")
        reader = Reader(raw)
        reader.offset = 12
        fields = dict(reader.read("a(yv)"))
        message = {"type": raw[1], "serial": struct.unpack_from("<I", raw, 8)[0],
                   "fields": {code: value[1] for code, value in fields.items()}}
        signature = message["fields"].get(8, "")
        body = Reader(raw[header_length:])
        message["signature"] = signature
        message["body"] = [body.read(part) for part in split(signature)]
        return message

    def call(self, destination: str, path: str, interface: str, member: str, signature: str = "",
             body: list = ()) -> list:
        serial = self.send(METHOD_CALL, {1: ("o", path), 2: ("s", interface), 3: ("s", member),
                                         6: ("s", destination)}, signature, body)
        while True:
            message = self.receive()
            if message is None:
                raise SystemExit("the bus closed the connection")
            if message["type"] in (METHOD_RETURN, ERROR) and message["fields"].get(5) == serial:
                if message["type"] == ERROR:
                    raise SystemExit(f"{member}: {message['fields'].get(4)} {message['body']}")
                return message["body"]

    def reply(self, call: dict, signature: str = "", body: list = ()) -> None:
        self.send(METHOD_RETURN, {5: ("u", call["serial"]), 6: ("s", call["fields"][7])}, signature, body)

    def error(self, call: dict, name: str, text: str) -> None:
        self.send(ERROR, {4: ("s", name), 5: ("u", call["serial"]), 6: ("s", call["fields"][7])}, "s", [text])

    def signal(self, member: str, signature: str, body: list) -> None:
        self.send(SIGNAL, {1: ("o", PATH), 2: ("s", INTERFACE), 3: ("s", member)}, signature, body)


def main() -> int:
    log_path = sys.argv[1]

    def log(entry: dict) -> None:
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")

    bus = Bus(os.environ["DBUS_SESSION_BUS_ADDRESS"])
    owned = bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                     "su", [NAME, 4])
    if owned != [1]:
        return 4
    log({"call": "ready"})
    count = 0
    stdin = sys.stdin.fileno()
    while True:
        readable = [bus.socket] if bus.pending() else select.select([bus.socket, stdin], [], [])[0]
        if stdin in readable:
            words = sys.stdin.readline().split()
            if not words or words[0] == "quit":
                return 0
            if words[0] == "action":
                bus.signal("ActionInvoked", "us", [int(words[1]), words[2]])
                bus.signal("NotificationClosed", "uu", [int(words[1]), 2])
            elif words[0] == "close":
                bus.signal("NotificationClosed", "uu", [int(words[1]), int(words[2])])
            continue
        message = bus.receive()
        if message is None:
            return 0
        if message["type"] != METHOD_CALL or 7 not in message["fields"]:
            continue
        path, interface, member = (message["fields"].get(code) for code in (1, 2, 3))
        signature = message["signature"]
        if member == "Introspect" and interface in (None, "org.freedesktop.DBus.Introspectable"):
            text = INTROSPECTION if path == PATH else (
                '<node><node name="org"/></node>' if path == "/" else "<node/>")
            bus.reply(message, "s", [text])
            continue
        if member == "Ping":
            bus.reply(message)
            continue
        if path != PATH or interface not in (None, INTERFACE):
            bus.error(message, "org.freedesktop.DBus.Error.UnknownMethod", f"no {interface}.{member} at {path}")
            continue
        if member == "Notify":
            if signature != NOTIFY_SIGNATURE:
                log({"call": "refused", "member": member, "signature": signature})
                bus.error(message, "org.freedesktop.DBus.Error.InvalidArgs",
                          f"Notify takes {NOTIFY_SIGNATURE}, not {signature}")
                continue
            app, replaces, icon, summary, body, actions, hints, timeout = message["body"]
            count += 1
            identifier = replaces or count
            log({"call": "Notify", "signature": signature, "id": identifier, "app": app, "replaces": replaces,
                 "icon": icon, "summary": summary, "body": body, "actions": actions, "hints": hints,
                 "timeout": timeout})
            bus.reply(message, "u", [identifier])
        elif member == "CloseNotification" and signature == "u":
            log({"call": "CloseNotification", "signature": signature, "id": message["body"][0]})
            bus.reply(message)
            bus.signal("NotificationClosed", "uu", [message["body"][0], 3])
        elif member == "GetCapabilities":
            bus.reply(message, "as", [["actions", "body", "persistence"]])
        elif member == "GetServerInformation":
            bus.reply(message, "ssss", ["stand-in", "Boswas", "1", "1.2"])
        else:
            log({"call": "refused", "member": member, "signature": signature})
            bus.error(message, "org.freedesktop.DBus.Error.InvalidArgs", f"{member} does not take {signature}")


if __name__ == "__main__":
    sys.exit(main())
