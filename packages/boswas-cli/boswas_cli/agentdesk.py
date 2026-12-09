"""`boswas desktop`: a private, invisible desktop that an AI agent can see and use (ADR-0095).

    boswas desktop start [--size WxH]     a headless Boswas compositor of its own (no screen, no shell)
    boswas desktop run -- PROGRAM...      start a program in it
    boswas desktop screenshot [FILE]      a PNG of it
    boswas desktop windows                its windows (id, title, application, place and size)
    boswas desktop tree [--window ID]     the accessibility tree of the programs started in it: each element's
                                          role, name, states, actions and place on the private screen
    boswas desktop press PATH             do an element's first action (a button's press), by its path in the tree
    boswas desktop click X Y [--right] [--double]
    boswas desktop type TEXT              type text (US keyboard layout)
    boswas desktop key COMBO              one key, with modifiers: ctrl+s, Return, alt+F4
    boswas desktop stop

What it is: `boswas-compositor --backend headless` with a configuration of its own that trusts its clients
(`[policy] privileged_protocols = "all"`) and accepts input injection (`--test-input`), the way the test suites
run it. Only the programs started in it are on its screen; the person's own desktop is another compositor, which
none of this reaches. Its control socket is the person's (0600). Programs started in it get no X display (an X-only
program fails rather than open on the person's screen); a file chooser that a program asks the desktop portal
for may still open on the person's screen (the portal belongs to their session).

The accessibility tree is AT-SPI's (python3-gi, gir1.2-atspi-2.0). Its bus is the session's, shared with the
person's own programs: only applications whose process is one this desktop started (or a child of one) are read.
"""

from __future__ import annotations

import json
import os
import secrets
import signal
import socket
import subprocess
import time

COMPOSITOR = "/usr/bin/boswas-compositor"
CONFIG = """# The private desktop of `boswas desktop` (ADR-0095): its programs may use every protocol, as in the tests.
[policy]
privileged_protocols = "all"

[keyboard]
layout = "us"
"""
START_TIMEOUT = 10.0
REPLY_TIMEOUT = 10.0
MAX_NODES = 2000
TEXT_ROLES = ("text", "entry", "terminal", "paragraph", "document text")
BUTTONS = {"left": 272, "right": 273, "middle": 274}

# Evdev key codes (US layout): what `type` and `key` send.
KEYS = {
    **{c: code for c, code in zip("qwertyuiop", range(16, 26))},
    **{c: code for c, code in zip("asdfghjkl", range(30, 39))},
    **{c: code for c, code in zip("zxcvbnm", range(44, 51))},
    **{str(d): 1 + d for d in range(1, 10)}, "0": 11,
    "-": 12, "=": 13, "[": 26, "]": 27, ";": 39, "'": 40, "`": 41, "\\": 43, ",": 51, ".": 52, "/": 53, " ": 57,
    "\n": 28, "\t": 15,
    "escape": 1, "backspace": 14, "tab": 15, "return": 28, "enter": 28, "space": 57, "delete": 111,
    "home": 102, "end": 107, "pageup": 104, "pagedown": 109, "up": 103, "down": 108, "left": 105, "right": 106,
    "insert": 110, **{f"f{n}": 58 + n for n in range(1, 11)}, "f11": 87, "f12": 88,
}
SHIFTED = dict(zip('!@#$%^&*()_+{}:"~|<>?', "1234567890-=[];'`\\,./"))
MODIFIERS = {"shift": 42, "ctrl": 29, "control": 29, "alt": 56, "super": 125, "meta": 125}


class DesktopError(Exception):
    pass


# --- where it is -------------------------------------------------------------------------------------

def state_dir(environ) -> str:
    runtime = environ.get("XDG_RUNTIME_DIR") or ""
    if not os.path.isabs(runtime):
        raise DesktopError("XDG_RUNTIME_DIR is not set: start it from a session.")
    return os.path.join(runtime, "boswas", "agent-desktop")


def _state_file(environ) -> str:
    return os.path.join(state_dir(environ), "state.json")


def load(environ) -> dict:
    try:
        with open(_state_file(environ), encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        raise DesktopError("No agent desktop runs: boswas desktop start") from None
    if not _alive(state.get("pid")):
        _forget(environ)
        raise DesktopError("The agent desktop has stopped: boswas desktop start")
    return state


def _save(environ, state: dict) -> None:
    path = _state_file(environ)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(state, handle)
    os.replace(path + ".tmp", path)


def _forget(environ) -> None:
    try:
        os.unlink(_state_file(environ))
    except OSError:
        pass


def _alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# --- the control socket ------------------------------------------------------------------------------

def send(state: dict, request: dict, timeout: float = REPLY_TIMEOUT) -> object:
    """One request to the private compositor; its data, or DesktopError with its error."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        try:
            conn.connect(state["control"])
            conn.sendall((json.dumps({**request, "id": 1}) + "\n").encode("utf-8"))
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
                if len(data) > 4 * 1024 * 1024:
                    raise DesktopError("The compositor's answer is too long.")
        except OSError as exc:
            raise DesktopError(f"The agent desktop does not answer ({exc}).") from None
    try:
        reply = json.loads(data)
    except ValueError:
        raise DesktopError("The agent desktop's answer is not JSON.") from None
    if not reply.get("ok"):
        raise DesktopError(f"The agent desktop refused: {reply.get('error')}")
    return reply.get("data")


# --- start, run, stop --------------------------------------------------------------------------------

def parse_size(text: str) -> tuple[int, int]:
    try:
        width, height = (int(v) for v in text.lower().split("x"))
    except ValueError:
        raise DesktopError("The size is WIDTHxHEIGHT, for example 1280x800.") from None
    if not (320 <= width <= 7680 and 240 <= height <= 4320):
        raise DesktopError("The size is from 320x240 to 7680x4320.")
    return width, height


def start(environ, size: str = "1280x800", *, popen=subprocess.Popen, wait=START_TIMEOUT) -> dict:
    width, height = parse_size(size)
    directory = state_dir(environ)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    try:
        state = load(environ)
        return {**state, "already": True}
    except DesktopError:
        pass
    if not os.access(COMPOSITOR, os.X_OK):
        raise DesktopError("boswas-compositor is not installed.")
    config = os.path.join(directory, "compositor.toml")
    with open(config, "w", encoding="utf-8") as handle:
        handle.write(CONFIG)
    name = f"boswas-agent-{secrets.token_hex(3)}"          # a new name: a stopped one may leave its lock
    control = os.path.join(environ["XDG_RUNTIME_DIR"], f"boswas-{name}.sock")
    env = {k: v for k, v in environ.items() if k not in ("WAYLAND_DISPLAY", "DISPLAY", "WAYLAND_SOCKET")}
    log = open(os.path.join(directory, "compositor.log"), "ab")
    try:
        proc = popen([COMPOSITOR, "--backend", "headless", "--headless-size", f"{width}x{height}", "--socket", name,
                      "--config", config, "--no-shell", "--test-input"], env=env, stdin=subprocess.DEVNULL,
                     stdout=log, stderr=log, start_new_session=True)
    finally:
        log.close()
    state = {"pid": proc.pid, "display": name, "control": control, "width": width, "height": height,
             "programs": []}
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if os.path.exists(control):
            try:
                send(state, {"cmd": "version"}, timeout=2)
                _save(environ, state)
                return state
            except DesktopError:
                pass
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    _terminate(proc.pid)
    raise DesktopError(f"The agent desktop did not start; see {os.path.join(directory, 'compositor.log')}.")


def program_env(environ, state: dict) -> dict:
    env = {k: v for k, v in environ.items() if k not in ("DISPLAY", "WAYLAND_SOCKET", "XAUTHORITY")}
    env.update({"WAYLAND_DISPLAY": state["display"], "QT_QPA_PLATFORM": "wayland", "GDK_BACKEND": "wayland",
                "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1", "GTK_A11Y": "atspi", "BOSWAS_AGENT_DESKTOP": "1"})
    return env


def run(environ, command: list[str], *, popen=subprocess.Popen) -> int:
    if not command:
        raise DesktopError("Name the program to start after --.")
    state = load(environ)
    log = open(os.path.join(state_dir(environ), "programs.log"), "ab")
    try:
        proc = popen(command, env=program_env(environ, state), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                     start_new_session=True)
    except OSError as exc:
        raise DesktopError(f"{command[0]} could not be started: {exc.strerror}") from None
    finally:
        log.close()
    state["programs"] = [p for p in state.get("programs", []) if _alive(p)] + [proc.pid]
    _save(environ, state)
    return proc.pid


def stop(environ) -> bool:
    try:
        state = load(environ)
    except DesktopError:
        return False
    for pid in state.get("programs", []):
        _terminate(pid)
    try:
        send(state, {"cmd": "quit"}, timeout=2)
    except DesktopError:
        pass
    _terminate(state["pid"])
    _forget(environ)
    return True


def _terminate(pid: int) -> None:
    for sig, pause in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 0)):
        if not _alive(pid):
            return
        try:
            os.killpg(pid, sig)
        except OSError:
            try:
                os.kill(pid, sig)
            except OSError:
                return
        end = time.monotonic() + pause
        while time.monotonic() < end and _alive(pid):
            time.sleep(0.05)


# --- looking ------------------------------------------------------------------------------------------

def screenshot(environ, path: str | None = None) -> dict:
    state = load(environ)
    if path is None:
        path = os.path.join(state_dir(environ), f"screenshot-{int(time.time() * 1000)}.png")
    path = os.path.abspath(path)
    return send(state, {"cmd": "screenshot", "path": path})


def windows(environ) -> list[dict]:
    keep = ("id", "title", "app_id", "x", "y", "width", "height", "active", "minimized", "maximized")
    return [{k: w.get(k) for k in keep} for w in send(load(environ), {"cmd": "windows"}) or []]


def descendants(pids: list[int], proc: str = "/proc") -> set[int]:
    """The processes started in the desktop and all their children."""
    children: dict[int, list[int]] = {}
    for name in os.listdir(proc):
        if not name.isdigit():
            continue
        try:
            with open(os.path.join(proc, name, "stat"), encoding="utf-8") as handle:
                text = handle.read()
            parent = int(text[text.rindex(")") + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        children.setdefault(parent, []).append(int(name))
    found, todo = set(), list(pids)
    while todo:
        pid = todo.pop()
        if pid in found:
            continue
        found.add(pid)
        todo += children.get(pid, [])
    return found


def _atspi():
    try:
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
    except (ImportError, ValueError):
        raise DesktopError("Reading applications needs python3-gi and gir1.2-atspi-2.0.") from None
    return Atspi


def _applications(environ, state: dict):
    Atspi = _atspi()
    mine = descendants([p for p in state.get("programs", []) if _alive(p)])
    desktop = Atspi.get_desktop(0)
    apps = []
    for index in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(index)
        try:
            if app is not None and app.get_process_id() in mine:
                apps.append(app)
        except Exception:                                  # noqa: BLE001 - an application that went away
            continue
    return Atspi, apps


def _window_offsets(environ, state: dict) -> list[dict]:
    try:
        return windows(environ)
    except DesktopError:
        return []


def tree(environ, window: int | None = None) -> list[dict]:
    """The applications' elements, each with a path (indices from the application down), its role, name,
    states, actions and the middle of its box on the private screen (`x`, `y`)."""
    state = load(environ)
    Atspi, apps = _applications(environ, state)
    shown = _window_offsets(environ, state)
    nodes: list[dict] = []
    for app_index, app in enumerate(apps):
        frames = [app.get_child_at_index(i) for i in range(app.get_child_count())]
        for frame_index, frame in enumerate(frames):
            if frame is None:
                continue
            place = _match_window(frame.get_name() or "", shown)
            if window is not None and (place is None or place["id"] != window):
                continue
            _walk(Atspi, frame, f"{app_index}.{frame_index}", place, nodes, frame)
    return nodes


def _match_window(title: str, shown: list[dict]) -> dict | None:
    for w in shown:
        if w.get("title") == title:
            return w
    return shown[0] if len(shown) == 1 else None


def _walk(Atspi, node, path: str, window: dict | None, nodes: list, frame) -> None:
    if node is None or len(nodes) >= MAX_NODES:
        return
    try:
        role, name = node.get_role_name(), node.get_name() or ""
        states = node.get_state_set()
        if not states.contains(Atspi.StateType.SHOWING):
            return
        flags = [word for word, value in (("focused", Atspi.StateType.FOCUSED), ("checked", Atspi.StateType.CHECKED),
                                          ("selected", Atspi.StateType.SELECTED)) if states.contains(value)]
        if not states.contains(Atspi.StateType.ENABLED):
            flags.append("disabled")
        box = node.get_extents(Atspi.CoordType.WINDOW)
        actions = []
        try:
            action = node.get_action_iface()
            if action is not None:
                actions = [action.get_action_name(i) for i in range(action.get_n_actions())]
        except Exception:                                  # noqa: BLE001
            actions = []
        text = ""
        if role in TEXT_ROLES:                             # never a password field's
            try:
                iface = node.get_text_iface()
                text = iface.get_text(0, min(iface.get_character_count(), 2000)) if iface else ""
            except Exception:                              # noqa: BLE001
                text = ""
    except Exception:                                      # noqa: BLE001 - an element that went away
        return
    if name or actions or text or role in ("frame", "dialog"):
        entry = {"path": path, "role": role, "name": name[:300]}
        if text:
            entry["text"] = text
        if flags:
            entry["states"] = flags
        if actions:
            entry["actions"] = actions
        if window is not None and box.width > 0 and box.height > 0:
            frame_box = frame.get_extents(Atspi.CoordType.WINDOW)
            top = max(0, window["height"] - frame_box.height)          # the title bar above the content
            entry["x"] = window["x"] + box.x + box.width // 2
            entry["y"] = window["y"] + top + box.y + box.height // 2
        nodes.append(entry)
    for index in range(min(node.get_child_count(), 500)):
        _walk(Atspi, node.get_child_at_index(index), f"{path}.{index}", window, nodes, frame)


def _element(environ, path: str):
    state = load(environ)
    Atspi, apps = _applications(environ, state)
    try:
        indices = [int(p) for p in path.split(".")]
    except ValueError:
        raise DesktopError("A path is the numbers of `boswas desktop tree`, for example 0.0.3.7.") from None
    if not indices or indices[0] >= len(apps):
        raise DesktopError(f"No element {path}.")
    node = apps[indices[0]]
    for index in indices[1:]:
        if node is None or index >= node.get_child_count():
            raise DesktopError(f"No element {path}.")
        node = node.get_child_at_index(index)
    if node is None:
        raise DesktopError(f"No element {path}.")
    return node


def press(environ, path: str) -> str:
    node = _element(environ, path)
    action = node.get_action_iface()
    if action is None or action.get_n_actions() == 0:
        raise DesktopError(f"{node.get_role_name()} {node.get_name()!r} has no action; click it instead.")
    name = action.get_action_name(0)
    if not action.do_action(0):
        raise DesktopError(f"{name} on {node.get_name()!r} did not happen.")
    return f"{name}: {node.get_role_name()} {node.get_name()!r}"


# --- acting -------------------------------------------------------------------------------------------

def click(environ, x: float, y: float, button: str = "left", double: bool = False) -> None:
    state = load(environ)
    if not (0 <= x < state["width"] and 0 <= y < state["height"]):
        raise DesktopError(f"({x}, {y}) is outside the {state['width']}x{state['height']} desktop.")
    send(state, {"cmd": "pointer", "x": x, "y": y})
    for _ in range(2 if double else 1):
        send(state, {"cmd": "button", "button": BUTTONS[button], "pressed": True})
        send(state, {"cmd": "button", "button": BUTTONS[button], "pressed": False})


def key_events(combo: str) -> list[tuple[int, bool]]:
    """`ctrl+shift+t`, `Return`, `alt+F4` as (key code, pressed) events."""
    parts = [p for p in combo.split("+") if p] if combo != "+" else ["+"]
    if not parts:
        raise DesktopError("Name a key.")
    *mods, last = parts
    codes = []
    for mod in mods:
        if mod.lower() not in MODIFIERS:
            raise DesktopError(f"{mod} is not a modifier (shift, ctrl, alt, super).")
        codes.append(MODIFIERS[mod.lower()])
    key = last if len(last) == 1 else last.lower()
    if len(key) == 1 and key.isupper():
        codes.append(MODIFIERS["shift"])
        key = key.lower()
    elif key in SHIFTED:
        codes.append(MODIFIERS["shift"])
        key = SHIFTED[key]
    if key not in KEYS:
        raise DesktopError(f"{last} is not a key Boswas knows.")
    codes.append(KEYS[key])
    return [(c, True) for c in codes] + [(c, False) for c in reversed(codes)]


def text_events(text: str) -> list[tuple[int, bool]]:
    events = []
    for char in text:
        if char not in KEYS and char.lower() not in KEYS and char not in SHIFTED:
            raise DesktopError(f"{char!r} cannot be typed with the US layout; set the text another way.")
        events += key_events(char if char not in ("\n", "\t", " ") else {"\n": "return", "\t": "tab",
                                                                         " ": "space"}[char])
    return events


def send_keys(environ, events: list[tuple[int, bool]]) -> None:
    state = load(environ)
    for code, pressed in events:
        send(state, {"cmd": "key", "keycode": code, "pressed": pressed})
