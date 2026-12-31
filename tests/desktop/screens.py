#!/usr/bin/python3 -B
"""Pictures of the real desktop without a display: the compositor and the shell of this checkout on the
headless back end, the applications of this checkout in it, driven by injected keys.

    tests/desktop/screens.py OUTPUT_DIR [--size 1600x1000] [--scheme dark|light] [--scenes NAME,...]
                             [--config FILE] [--list]

What runs is the real thing: `boswas-compositor --backend headless` (drawing with pixman, as in a virtual
machine), `boswas-shell` started by it, a session bus of its own, and the Boswas applications from the source
tree. What does not: a graphics chip (no live blur), the system services (quick settings would show them as not
available, so the scene `quick-settings` runs a second desktop with the shell's simulated services,
BOSWAS_SHELL_FAKE_SERVICES, and its picture's name says so), and the installed paths (an application here is
started by a wrapper that puts the tree on PYTHONPATH). A picture taken here shows the layout and the drawing; it
is no evidence of a device.

Run it as an ordinary user: the applications refuse to run as root. It needs the debug or release build of
`packages/boswas-desktop` (`cargo build --locked -p boswas-compositor -p boswas-shell`), `dbus-daemon`, PySide6
and the fonts of the image. Everything it writes is under a temporary folder (in /dev/shm where that is a
tmpfs) and OUTPUT_DIR. `tests/desktop/README.md` says what each scene shows.

`--config FILE` adds the tables of a TOML file to the compositor's configuration of every scene (for example
`[taskbar]` with `auto_hide = true`); a scene that needs settings of its own names them in `SCENE_CONFIG` and
gets a desktop of its own.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "packages" / "boswas-cli"))
from boswas_cli import agentdesk  # noqa: E402  (the control socket and the key codes of `boswas desktop`)

PYTHON_PATH = ("packages/boswas-apps", "desktop/ui/qt", "packages/boswas-control-center",
               "packages/boswas-compat-manager", "packages/boswas-cli", "packages/boswas-device-agent",
               "packages/boswas-compat", "packages/boswas-android")
LAUNCHERS = ("packages/boswas-apps/bin", "packages/boswas-control-center/bin", "packages/boswas-compat-manager/bin",
             "packages/boswas-cli/bin")              # `boswas` too, for what is typed into Terminal
ENTRIES = ("packages/boswas-apps/data", "packages/boswas-control-center/data", "packages/boswas-compat-manager/data")
CONFIG = """[policy]
privileged_protocols = "all"
lock_idle_max_seconds = 0
[lock]
idle_seconds = 0
command = ["{shell}", "--lock"]
[shell]
command = [{command}]
[xwayland]
enabled = false
[keyboard]
layout = "us"
[appearance]
scheme = "{scheme}"
"""
SCHEME = '[appearance]\nscheme = "{scheme}"\n'


_WALLPAPERS: dict[tuple[str, str], Path] = {}       # the default pictures made in this run, by size and variant


class Desk:
    """One headless desktop: a session bus, the compositor, its shell, and the programs started in it."""

    def __init__(self, root: Path, size: str, scheme: str, *, fake_services: bool = False, config: str = "",
                 greeter: bool = False) -> None:
        self.root, self.size, self.scheme, self.fake = root, size, scheme, fake_services
        self.config = config                         # more tables for the compositor's configuration (TOML)
        self.greeter = greeter                       # the shell as the login screen (`boswas-shell --greeter`)
        self.rest: tuple[float, float] | None = None  # where a scene wants the pointer in its picture
        self.width, self.height = agentdesk.parse_size(size)
        self.forget: list[Path] = []                 # what a scene put into the home and the next must not see
        self.processes: list[subprocess.Popen] = []
        self.state: dict = {}
        self.env: dict[str, str] = {}

    def start(self) -> None:
        root = self.root
        for name in ("run", "home/.config/boswas", "home/Documents", "home/Pictures", "share/applications", "bin"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "run").chmod(0o700)
        # Ubuntu's bash tells a member of the group sudo how to use it, in every new shell, until this file or
        # the one sudo writes is there; a terminal of a scene shows what was typed into it and nothing before.
        (root / "home/.hushlogin").touch()
        build = REPO / "packages" / "boswas-desktop" / "target"
        binaries = {}
        for program in ("boswas-compositor", "boswas-shell"):
            found = [path for path in (build / "release" / program, build / "debug" / program,
                                       Path("/usr/bin") / program) if os.access(path, os.X_OK)]
            if not found:
                raise SystemExit(f"screens.py: {program} is not built: cargo build --locked -p {program}")
            binaries[program] = str(found[0])
        self._entries_and_wrappers()
        (root / "home/.config/boswas/appearance.toml").write_text(SCHEME.format(scheme=self.scheme))
        command = json.dumps(binaries["boswas-shell"]) + (', "--greeter"' if self.greeter else "")
        (root / "compositor.toml").write_text(CONFIG.format(shell=binaries["boswas-shell"], command=command,
                                                            scheme=self.scheme) + self.config)
        bus_config = root / "bus.conf"
        bus_config.write_text(f"""<busconfig><type>session</type><listen>unix:path={root}/run/bus</listen>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/>
<allow own="*"/></policy></busconfig>""")
        bus = subprocess.Popen(["dbus-daemon", f"--config-file={bus_config}", "--nofork"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.processes.append(bus)
        keep = {key: value for key, value in os.environ.items() if key in ("LANG", "LC_ALL", "TZ")}
        self.env = {
            **keep, "PATH": f"{root}/bin:/usr/local/bin:/usr/bin:/bin", "HOME": str(root / "home"),
            "XDG_RUNTIME_DIR": str(root / "run"), "XDG_DATA_DIRS": f"{root}/share:/usr/local/share:/usr/share",
            "XDG_CURRENT_DESKTOP": "Boswas", "DBUS_SESSION_BUS_ADDRESS": f"unix:path={root}/run/bus",
            "BOSWAS_SERVICES_SYSTEM_BUS": f"unix:path={root}/no-system-bus", "BOSWAS_LOG": "warn",
            "PYTHONPATH": ":".join(str(REPO / part) for part in PYTHON_PATH), "PYTHONDONTWRITEBYTECODE": "1",
            # The toolkit of the tree looks for the icons of the tree first: here they are the installed ones.
        }
        if self.fake:
            self.env["BOSWAS_SHELL_FAKE_SERVICES"] = "1"
        name = "boswas-screens"
        log = open(root / "compositor.log", "ab")
        compositor = subprocess.Popen(
            [binaries["boswas-compositor"], "--backend", "headless", "--headless-size", self.size, "--socket", name,
             "--config", str(root / "compositor.toml"), "--test-input"],
            env=self.env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        log.close()
        self.processes.append(compositor)
        self.state = {"control": str(root / "run" / f"boswas-{name}.sock"), "display": name}
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if compositor.poll() is not None:
                break
            try:
                agentdesk.send(self.state, {"cmd": "version"}, timeout=2)
                break
            except agentdesk.DesktopError:
                time.sleep(0.2)
        else:
            raise SystemExit(f"screens.py: the compositor did not answer; see {root}/compositor.log")
        if compositor.poll() is not None:
            raise SystemExit(f"screens.py: the compositor ended; see {root}/compositor.log")
        self.env["WAYLAND_DISPLAY"] = name
        self.env["QT_QPA_PLATFORM"] = "wayland"
        time.sleep(3.0)                             # the shell draws its first frames and prepares its flyouts

    def _entries_and_wrappers(self) -> None:
        """The desktop entries of the tree where Start looks, the icon themes, and a program per launcher that
        runs the module of the tree (the launchers themselves look only at the installed path)."""
        share, bin_dir = self.root / "share", self.root / "bin"
        for folder in ENTRIES:
            for entry in (REPO / folder).rglob("*.desktop"):
                if "autostart" not in entry.parts and entry.name != "com.boswas.Reminders.desktop":
                    shutil.copy(entry, share / "applications" / entry.name)
        if not (share / "icons").exists():
            # As the package installs them: the light theme gets its coloured icons from the dark one there.
            stage = self.root / "stage"
            subprocess.run(["sh", str(REPO / "desktop" / "icons" / "install.sh"), str(stage), "prism"], check=True,
                           stdout=subprocess.DEVNULL)
            (share / "icons").symlink_to(stage / "usr" / "share" / "icons")
        self._default_wallpaper()
        for folder in LAUNCHERS:
            for launcher in sorted((REPO / folder).iterdir()):
                match = re.search(r"^from (\S+) import main\b", launcher.read_text(encoding="utf-8"), re.MULTILINE)
                if match:
                    wrapper = bin_dir / launcher.name
                    wrapper.write_text("#!/bin/sh\nexec python3 -B -c 'import sys; sys.argv[0] = \"%s\"; "
                                       "from %s import main; sys.exit(main())' \"$@\"\n"
                                       % (launcher.name, match.group(1)))
                    wrapper.chmod(0o755)

    def _default_wallpaper(self) -> None:
        """The default look's two pictures where the shell looks for the system's default wallpaper
        (`wallpapers/Boswas/contents/images{,_dark}/3840x2160.png` under a directory of XDG_DATA_DIRS, as
        desktop/presets/install.sh installs them), so that a scene shows the real default look and not the
        glows the shell draws where the picture is missing. Computed with the presets' own tool, once per run
        and at the size of the scene (the name stays the installed one; the tool takes about nine seconds for
        the installed size)."""
        presets = REPO / "desktop" / "presets"
        for variant, folder in (("dark", "images_dark"), ("light", "images")):
            target = self.root / "share" / "wallpapers" / "Boswas" / "contents" / folder / "3840x2160.png"
            if target.exists():
                continue
            made = _WALLPAPERS.get((self.size, variant))
            if made is None:
                made = Path(tempfile.mkdtemp(prefix="boswas-screens-wallpaper-")) / f"{variant}.png"
                subprocess.run([sys.executable, "-B", str(presets / "tools" / "lilac_wallpaper.py"), "--presets",
                                str(presets / "presets.json"), "--variant", variant, "--size", self.size, "-o",
                                str(made)], check=True, stdout=subprocess.DEVNULL)
                _WALLPAPERS[(self.size, variant)] = made
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(made, target)

    # --- acting ---

    def run(self, *command: str, wait: float = 5.0) -> subprocess.Popen:
        log = open(self.root / "programs.log", "ab")
        process = subprocess.Popen(list(command), env=self.env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   start_new_session=True, cwd=self.env["HOME"])
        log.close()
        self.processes.append(process)
        time.sleep(wait)
        return process

    def keys(self, combo: str, wait: float = 0.8) -> None:
        for code, pressed in agentdesk.key_events(combo):
            agentdesk.send(self.state, {"cmd": "key", "keycode": code, "pressed": pressed})
        time.sleep(wait)

    def tap(self, modifier: str, wait: float = 1.2) -> None:
        code = agentdesk.MODIFIERS[modifier]
        for pressed in (True, False):
            agentdesk.send(self.state, {"cmd": "key", "keycode": code, "pressed": pressed})
        time.sleep(wait)

    def type(self, text: str, wait: float = 0.8) -> None:
        for code, pressed in agentdesk.text_events(text):
            agentdesk.send(self.state, {"cmd": "key", "keycode": code, "pressed": pressed})
        time.sleep(wait)

    def click(self, x: float, y: float, wait: float = 0.8) -> None:
        agentdesk.send(self.state, {"cmd": "pointer", "x": x, "y": y})
        for pressed in (True, False):
            agentdesk.send(self.state, {"cmd": "button", "button": agentdesk.BUTTONS["left"], "pressed": pressed})
        time.sleep(wait)

    def drag(self, button: str, start: tuple[float, float], end: tuple[float, float]) -> None:
        """Hold Super and drag with a button of the pointer: the left one moves the window under it, the right
        one changes its size."""
        steps = 10
        agentdesk.send(self.state, {"cmd": "pointer", "x": start[0], "y": start[1]})
        agentdesk.send(self.state, {"cmd": "key", "keycode": agentdesk.MODIFIERS["super"], "pressed": True})
        agentdesk.send(self.state, {"cmd": "button", "button": agentdesk.BUTTONS[button], "pressed": True})
        for step in range(1, steps + 1):
            time.sleep(0.05)
            agentdesk.send(self.state, {"cmd": "pointer", "x": start[0] + (end[0] - start[0]) * step / steps,
                                        "y": start[1] + (end[1] - start[1]) * step / steps})
        agentdesk.send(self.state, {"cmd": "button", "button": agentdesk.BUTTONS[button], "pressed": False})
        agentdesk.send(self.state, {"cmd": "key", "keycode": agentdesk.MODIFIERS["super"], "pressed": False})
        time.sleep(0.6)

    def active_window(self) -> dict:
        for window in self.windows():
            if window["active"]:
                return window
        raise agentdesk.DesktopError("no window is active")

    def park_pointer(self) -> None:
        x, y = self.rest or (self.width - 3, self.height // 3)
        agentdesk.send(self.state, {"cmd": "pointer", "x": x, "y": y})

    def windows(self) -> list[dict]:
        return agentdesk.send(self.state, {"cmd": "windows"}) or []

    def close_windows(self) -> None:
        for process in self.processes[2:]:
            _end(process)
        del self.processes[2:]
        time.sleep(0.8)

    def shot(self, path: Path) -> None:
        self.park_pointer()
        time.sleep(0.4)
        agentdesk.send(self.state, {"cmd": "screenshot", "path": str(path)})

    def stop(self) -> None:
        try:
            agentdesk.send(self.state, {"cmd": "quit"}, timeout=2)
        except agentdesk.DesktopError:
            pass
        for process in reversed(self.processes):
            _end(process)
        self.processes.clear()


def _end(process: subprocess.Popen) -> None:
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except OSError:
            process.terminate()
        try:
            process.wait(3)
        except subprocess.TimeoutExpired:
            process.kill()


# --- the scenes: each leaves the desktop as the picture should show it ---------------------------------------

def scene_desktop(desk: Desk) -> None:
    """The desktop of a new account: the background, the Trash, the taskbar with its pins."""


def scene_start(desk: Desk) -> None:
    """Start, opened with the Super key: the pins of a new account, Boswas Docs among them."""
    desk.tap("super", wait=1.8)


def scene_start_search(desk: Desk) -> None:
    """Start's search finding Boswas Docs by a word of its keywords."""
    desk.tap("super", wait=1.5)
    desk.type("help", wait=1.5)


def scene_start_recent_files(desk: Desk) -> None:
    """Start with recently opened files under Recommended, from the list applications share."""
    home = Path(desk.env["HOME"])
    now = datetime.now(timezone.utc)
    files = (("Documents/Reports/Annual report 2026.pdf", timedelta(minutes=4)),
             ("Pictures/Holiday in Goa.jpg", timedelta(hours=2)),
             ("Documents/Budget 2027.ods", timedelta(hours=26)),
             ("Downloads/boswas-os-3.0-release-notes.txt", timedelta(days=3)),
             ("Music/Morning raga.flac", timedelta(days=5)),
             ("Documents/Minutes of the planning meeting of the whole department in December.odt",
              timedelta(days=40)))
    entries = []
    for name, ago in files:
        path = home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"sample\n")
        when = (now - ago).strftime("%Y-%m-%dT%H:%M:%SZ")
        href = "file://" + "".join(c if c.isalnum() or c in "/-._~" else "".join(f"%{b:02X}" for b in c.encode())
                                   for c in str(path))
        entries.append(f'  <bookmark href="{href}" added="{when}" modified="{when}" visited="{when}">\n    <info>\n'
                       '      <metadata owner="http://freedesktop.org">\n        <bookmark:applications>\n'
                       f'          <bookmark:application name="screens.py" exec="&apos;true %u&apos;" '
                       f'modified="{when}" count="1"/>\n        </bookmark:applications>\n'
                       '      </metadata>\n    </info>\n  </bookmark>\n')
        desk.forget.append(path)
    listing = home / ".local/share/recently-used.xbel"
    listing.parent.mkdir(parents=True, exist_ok=True)
    listing.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<xbel version="1.0"\n'
                       '      xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks"\n'
                       '      xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info"\n>\n'
                       + "".join(entries) + "</xbel>\n", encoding="utf-8")
    listing.chmod(0o600)
    desk.forget.append(listing)
    time.sleep(1.0)                                 # the shell sees the list change and reads it
    desk.tap("super", wait=1.8)


def scene_docs_home(desk: Desk) -> None:
    """Boswas Docs: the first page, every chapter by group."""
    desk.run("boswas-docs", wait=6)


def scene_docs_article(desk: Desk) -> None:
    """Boswas Docs: a chapter with its sections beside it and links into Settings."""
    desk.run("boswas-docs", "windows", wait=6)


def scene_docs_search(desk: Desk) -> None:
    """Boswas Docs: a search over the whole guide."""
    desk.run("boswas-docs", wait=6)
    desk.keys("ctrl+f")
    desk.type("wifi password", wait=1.5)


def scene_terminal_panes(desk: Desk) -> None:
    """Terminal: one tab split into three panes, each with its own shell (ADR-0102)."""
    desk.run("boswas-terminal", wait=6)
    desk.type("echo left pane\n")
    desk.keys("alt+shift+=", wait=2)
    desk.type("ls /usr\n")
    desk.keys("alt+shift+-", wait=2)
    desk.type("uname -sr\n", wait=1.2)


def scene_text_editor(desk: Desk) -> None:
    """Text Editor with syntax highlighting on a Python file (ADR-0102)."""
    sample = Path(desk.env["HOME"]) / "Documents" / "report.py"
    sample.write_text('"""Monthly report: totals per department."""\n\nimport csv\nfrom pathlib import Path\n\n'
                      'RATE = 0.18  # tax\n\n\ndef totals(path: Path) -> dict[str, float]:\n'
                      '    """Sum the amounts of each department."""\n    result: dict[str, float] = {}\n'
                      '    with path.open(newline="") as handle:\n        for row in csv.DictReader(handle):\n'
                      '            name = row["department"]\n'
                      '            result[name] = result.get(name, 0.0) + float(row["amount"])\n'
                      '    return {name: round(value * (1 + RATE), 2) for name, value in result.items()}\n\n\n'
                      'if __name__ == "__main__":\n    for name, value in sorted(totals(Path("sales.csv")).items()):\n'
                      '        print(f"{name:<20} {value:>12,.2f}")\n')
    desk.run("boswas-text-editor", str(sample), wait=6)


def scene_files(desk: Desk) -> None:
    """Files in the home folder."""
    desk.run("boswas-files", wait=6)


def scene_settings_home(desk: Desk) -> None:
    """Settings: the Home page."""
    desk.run("boswas-control-center", wait=8)


def scene_settings_installed_app(desk: Desk) -> None:
    """Settings opened by Start's Uninstall at one application (ADR-0102): its row marked, nothing removed."""
    desk.run("boswas-control-center", "--page", "installed-apps", "--app", "com.boswas.Docs", wait=9)


def scene_settings_proxy(desk: Desk) -> None:
    """Settings > Network & internet > Proxy (ADR-0103): the person's own proxy, off as it starts."""
    desk.run("boswas-control-center", "--page", "proxy", wait=9)


def scene_settings_updates(desk: Desk) -> None:
    """Settings > Boswas Update (ADR-0103): the card that pauses updates. No package system answers in the
    scene's home, so the page says what it could not read."""
    desk.run("boswas-control-center", "--page", "updates", wait=9)


def scene_settings_input_methods(desk: Desk) -> None:
    """Settings > Bluetooth & devices > Keyboard at "Input methods" (ADR-0103), with the input method named
    as the image names it: the switch, off as shipped, the person's list and the key that switches. Where
    fcitx5 is not installed the page says that the device has no input method."""
    desk.run("boswas-control-center", "--page", "keyboard", "--section", "input-methods", wait=9)


def scene_settings_colours(desk: Desk) -> None:
    """Settings > Personalization > Colours: Onyx or Light, the accent colour, transparency."""
    desk.run("boswas-control-center", "--page", "colours", wait=9)


def scene_settings_taskbar(desk: Desk) -> None:
    """Settings > Personalization > Taskbar: what the taskbar shows, where it is, whether it hides."""
    desk.run("boswas-control-center", "--page", "taskbar", wait=9)


def scene_settings_ai_agents(desk: Desk) -> None:
    """Settings > Privacy & security > AI agents. Settings asks the installed `boswas` (/usr/bin/boswas) what
    agents may do; a checkout has none there, and the page says that the connector is not installed."""
    desk.run("boswas-control-center", "--page", "ai-agents", wait=9)


def scene_store(desk: Desk) -> None:
    """Boswas Store: Discover, with the collections it installs from. The card of the AI agents asks the
    installed `boswas` as Settings does, and says so where it is not there."""
    desk.run("boswas-store", wait=9)


TOOLS_LIST = ("printf '%s\\n' '{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":"
              "{\"protocolVersion\":\"2025-06-18\"}}' '{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"tools/list\"}'"
              " | boswas mcp | jq -r '.result.tools[]?.name'\n")


def scene_terminal_agents(desk: Desk) -> None:
    """Terminal: `boswas agents read` (the person's own choice, kept in the scene's home), then the tools the
    Agent Connector offers at that level, asked for as an agent asks. The machine has no device policy
    (/etc/boswas/agents.conf), and the answer says so. Only where jq is installed."""
    if not shutil.which("jq"):
        raise Skip("jq is not installed here")
    desk.forget.append(Path(desk.env["HOME"]) / ".config/boswas/agents.json")
    desk.run("boswas-terminal", wait=6)
    desk.type("boswas agents read\n", wait=3)
    desk.type(TOOLS_LIST, wait=4)


def scene_terminal_build(desk: Desk) -> None:
    """Terminal in the checkout: the first lines of `./build.sh --help`."""
    desk.run("boswas-terminal", wait=6)
    desk.type(f"cd {REPO}\n", wait=1)
    desk.type("./build.sh --help | head -n 16\n", wait=2.5)


def small_window(desk: Desk, x: float, y: float, width: float, height: float) -> dict:
    """Make the active window small and put it at a place, the way a person does it from anywhere on a window:
    Super and the right button for the size, Super and the left button for the place. A window does not get
    smaller than its application lets it; what it got is returned."""
    window = desk.active_window()
    corner = (window["x"] + window["width"] - 30, window["y"] + window["height"] - 30)
    desk.drag("right", corner, (window["x"] + width - 30, window["y"] + height - 30))
    window = desk.active_window()
    desk.drag("left", (window["x"] + 200, window["y"] + 100), (x + 200, y + 100))
    return desk.active_window()


def scene_window_frames(desk: Desk) -> None:
    """Window frames: Text Editor behind and not active, Terminal in front and active, both made small and
    moved with Super and the pointer's buttons, and the pointer on Terminal's close button. The two are
    within 900 by 420 pixels from 200, 120."""
    desk.run("boswas-text-editor", wait=6)
    small_window(desk, 240, 160, 510, 290)
    desk.run("boswas-terminal", wait=6)
    front = small_window(desk, 560, 220, 510, 290)
    desk.rest = (front["x"] + front["width"] - 23, front["y"] + 16)


def scene_assistant(desk: Desk) -> None:
    """Boswas AI's window on a computer where no model is installed: what to run, and nothing started."""
    desk.run("boswas-assistant", wait=7)


def scene_notifications(desk: Desk) -> None:
    """The notification centre holding three notifications."""
    code = ("import boswas_fluent as fluent; from PySide6.QtCore import QCoreApplication; a = QCoreApplication([]);"
            "[fluent.notify(s, b, app_name=n, timeout_ms=0) for n, s, b in ("
            "('Calendar', 'Team meeting in 15 minutes', 'Room 2, 11:00 to 11:45'),"
            "('Files', 'Copied 248 files', 'To Backup on USB drive'),"
            "('Boswas Update', 'Updates were installed', '12 packages, 2 of them security updates'))]")
    desk.run("python3", "-B", "-c", code, wait=3)
    time.sleep(7)                                   # the banners leave
    desk.keys("super+n", wait=1.8)


def scene_quick_settings(desk: Desk) -> None:
    """Quick settings (with the shell's simulated system services: this is not a device's state)."""
    desk.keys("super+a", wait=1.8)


class Skip(Exception):
    """A scene cannot be shown here (a program it is about is not installed); the reason is the message."""


FCITX5 = "/usr/bin/fcitx5"
FCITX5_PROFILE = """[Groups/0]
# Group Name
Name=Default
# Layout
Default Layout=us
# Default Input Method
DefaultIM={method}

[Groups/0/Items/0]
# Name
Name=keyboard-us
# Layout
Layout=

[Groups/0/Items/1]
# Name
Name={method}
# Layout
Layout=

[GroupOrder]
0=Default

"""


def input_method(desk: Desk, method: str, table: str) -> None:
    """Turn the input method on as Settings does (the person's list in fcitx5's file, then the switch in their
    own settings file and a reload), with ``method`` as the one in use from the first key."""
    if not os.access(FCITX5, os.X_OK) or not Path("/usr/share/m17n", table).is_file():
        raise Skip("fcitx5 with m17n's tables is not installed here")
    home = Path(desk.env["HOME"])
    settings = home / ".config/fcitx5"
    settings.mkdir(parents=True, exist_ok=True)
    own = home / ".config/boswas/compositor.toml"

    def switch(enabled: str) -> None:
        own.write_text(f'[input_method]\nenabled = {enabled}\n[keyboard]\nlayout = "us"\n', encoding="utf-8")
        agentdesk.send(desk.state, {"cmd": "reload-config"})
        time.sleep(2.0)
    # Off first: fcitx5 writes its own list when it ends, and reads the file only when it starts.
    switch("false")
    (settings / "profile").write_text(FCITX5_PROFILE.format(method=method), encoding="utf-8")
    (settings / "config").write_text("[Behavior]\nActiveByDefault=True\n", encoding="utf-8")
    # Boswas' defaults for fcitx5's own surfaces, which the package installs in /etc/xdg/fcitx5/conf: here as
    # the person's files, where fcitx5 reads them the same way.
    (settings / "conf").mkdir(exist_ok=True)
    for name in ("classicui.conf", "keyboard.conf"):
        shutil.copy(REPO / "packages/boswas-desktop/session/input-method" / name, settings / "conf" / name)
    switch("true")
    # What Text Editor keeps of a window that was closed with text in it is not for the next scene.
    desk.forget += [own, settings / "profile", settings / "config",
                    home / ".local/state/com.boswas.TextEditor/session.json"]
    state = agentdesk.send(desk.state, {"cmd": "input-method"})
    if not state.get("running"):
        raise agentdesk.DesktopError(f"the input method does not run: {state}")
    time.sleep(1.5)


def scene_input_method(desk: Desk) -> None:
    """The input method (fcitx5 with m17n's Hindi table "itrans"): "namaste duniya" typed into Text Editor
    arrives as Hindi, and the taskbar shows the method in use. Only where fcitx5 is installed."""
    input_method(desk, "m17n_hi_itrans", "hi-itrans.mim")
    desk.run("boswas-text-editor", wait=6)
    desk.type("namaste duniya ", wait=1.5)


def scene_input_method_candidates(desk: Desk) -> None:
    """The input method's candidate window (m17n's Vietnamese Han table): the choices for "nam" under the
    text cursor of Text Editor. Only where fcitx5 is installed."""
    input_method(desk, "m17n_vi_han", "vi-han.mim")
    desk.run("boswas-text-editor", wait=6)
    desk.type("nam", wait=1.5)


def keyboard_key(desk: Desk, row: int, units: float, width: float = 1.0) -> tuple[float, float]:
    """The middle of a key of the on-screen keyboard: in ``row`` (0 at the top), ``units`` letter keys from the
    left end of its row, ``width`` letter keys wide (the rows of crates/boswas-shell/src/osk.rs: 15.5 letter
    keys wide, five rows, 8 pixels around them and 6 between them, at most 1440 pixels wide)."""
    output = agentdesk.send(desk.state, {"cmd": "outputs"})[0]
    usable = output["usable"]
    # The keyboard begins under what is left to the windows, and under a taskbar that stands on it.
    top = usable["y"] + usable["height"] + (48 if usable["y"] == 0 else 0)
    height = desk.height - top
    if height < 100:
        raise agentdesk.DesktopError(f"the on-screen keyboard is not there: {usable}")
    board = min(desk.width, 1440)
    unit = (board - 16 + 6) / 15.5
    row_height = (height - 16 + 6) / 5
    return ((desk.width - board) // 2 + 8 + (units + width / 2) * unit - 3, top + 8 + (row + 0.5) * row_height - 3)


def keyboard_type(desk: Desk, text: str) -> None:
    """Type on the on-screen keyboard with the pointer: letters of the American layout and spaces, a capital
    with its Shift key first (one click holds it for the next key)."""
    rows = ("qwertyuiop", "asdfghjkl", "zxcvbnm")
    starts = (1.5, 1.75, 2.5)
    for letter in text:
        if letter == " ":
            desk.click(*keyboard_key(desk, 4, 3.75, 6.5), wait=0.25)
            continue
        if letter.isupper():
            desk.click(*keyboard_key(desk, 3, 0, 1.5), wait=0.25)
        row = next(index for index, keys in enumerate(rows) if letter.lower() in keys)
        desk.click(*keyboard_key(desk, row + 1, starts[row] + rows[row].index(letter.lower())), wait=0.25)


def scene_on_screen_keyboard(desk: Desk) -> None:
    """The on-screen keyboard (Accessibility > Keyboard) with a maximised Text Editor: the window ends above
    the taskbar, which stands on the keyboard. "Hello from the screen" is typed on it with the pointer, then
    Shift is clicked once: it waits for the next key, and the keys show their capitals."""
    desk.run("boswas-text-editor", wait=6)
    desk.keys("super+up", wait=1.5)
    keyboard_type(desk, "Hello from the screen")
    desk.click(*keyboard_key(desk, 3, 0, 1.5), wait=0.6)
    desk.forget.append(Path(desk.env["HOME"]) / ".local/state/com.boswas.TextEditor/session.json")


def scene_on_screen_keyboard_top(desk: Desk) -> None:
    """The on-screen keyboard with the taskbar at the top: the keyboard is at the bottom edge, a maximised
    Text Editor between the two, and the second view (Fn) shows the function keys."""
    desk.run("boswas-text-editor", wait=6)
    desk.keys("super+up", wait=1.5)
    keyboard_type(desk, "Function keys")
    desk.click(*keyboard_key(desk, 2, 0, 1.75), wait=0.3)
    desk.click(*keyboard_key(desk, 2, 0, 1.75), wait=0.6)
    desk.forget.append(Path(desk.env["HOME"]) / ".local/state/com.boswas.TextEditor/session.json")


def lock_key(desk: Desk, row: int, units: float, width: float = 1.0) -> tuple[float, float]:
    """The middle of a key of the lock screen's on-screen keyboard, which is along the bottom of the screen at
    the height of crates/boswas-shell/src/osk.rs `height` (at the normal text size) and laid out as the
    desktop's (``keyboard_key``)."""
    row_height = min(max(desk.height * 0.065, 44), 56)
    height = round(min(5 * row_height + 4 * 6 + 16, desk.height * 0.45))
    board = min(desk.width, 1440)
    unit = (board - 16 + 6) / 15.5
    return ((desk.width - board) // 2 + 8 + (units + width / 2) * unit - 3,
            desk.height - height + 8 + (row + 0.5) * (height - 16 + 6) / 5 - 3)


def scene_lock_keyboard(desk: Desk) -> None:
    """The lock screen with its on-screen keyboard (ADR-0104): the session is locked with the lock screen of
    the tree, a click wakes it, the button at the lower right of the sign-in view shows the keyboard, and four
    keys of a password are typed on it with the pointer. The keys do not show which ones."""
    agentdesk.send(desk.state, {"cmd": "lock"})
    time.sleep(2.5)
    desk.click(desk.width / 2, desk.height / 3, wait=1.0)
    desk.click(desk.width - 28 - 18, desk.height - 56 + 18, wait=1.0)
    for units in (10.5, 1.75, 2.75, 2.75):               # p, a, s, s
        desk.click(*lock_key(desk, 1 if units == 10.5 else 2, units), wait=0.3)


def scene_lock(desk: Desk) -> None:
    """The lock screen as it comes up: the clock and the date over the background. The session is locked
    with the lock screen of the tree; nothing is typed and nothing is unlocked."""
    agentdesk.send(desk.state, {"cmd": "lock"})
    time.sleep(3.0)


def scene_sign_in(desk: Desk) -> None:
    """The login screen: the compositor with the shell as `--greeter`, as greetd starts the two on a device.
    A click wakes it from the clock to the sign-in view, which lists the people of this machine
    (/etc/passwd). No greetd answers here, so nobody can sign in, and nothing is typed."""
    time.sleep(1.0)
    desk.click(desk.width / 2, desk.height / 3, wait=1.5)


def scene_taskbar_top(desk: Desk) -> None:
    """The desktop with the taskbar at the top edge: the icons begin under it."""


def scene_taskbar_top_start(desk: Desk) -> None:
    """The taskbar at the top: Start opens under it."""
    desk.tap("super", wait=1.8)


def scene_taskbar_top_window(desk: Desk) -> None:
    """The taskbar at the top: a maximised window (Files) takes what is under it."""
    desk.run("boswas-files", wait=6)
    desk.keys("super+up", wait=1.5)


def scene_taskbar_top_task_view(desk: Desk) -> None:
    """The taskbar at the top: Task View (Super+Tab) lays the windows out under it, the desktops at the bottom."""
    desk.run("boswas-files", wait=6)
    desk.keys("super+tab", wait=2)


def scene_taskbar_top_notifications(desk: Desk) -> None:
    """The taskbar at the top: the notification centre and the calendar hang under the clock."""
    scene_notifications(desk)


def scene_taskbar_top_menu(desk: Desk) -> None:
    """The taskbar at the top: Start's quick-link menu (Super+X) opens downwards."""
    desk.keys("super+x", wait=1.5)


SCENES = {
    "desktop": scene_desktop, "start": scene_start, "start-search": scene_start_search,
    "start-recent-files": scene_start_recent_files,
    "docs-home": scene_docs_home, "docs-article": scene_docs_article, "docs-search": scene_docs_search,
    "terminal-panes": scene_terminal_panes, "text-editor": scene_text_editor, "files": scene_files,
    "settings-home": scene_settings_home, "settings-installed-app": scene_settings_installed_app,
    "settings-proxy": scene_settings_proxy, "settings-updates": scene_settings_updates,
    "settings-input-methods": scene_settings_input_methods,
    "settings-colours": scene_settings_colours, "settings-taskbar": scene_settings_taskbar,
    "settings-ai-agents": scene_settings_ai_agents, "store": scene_store,
    "terminal-agents": scene_terminal_agents, "terminal-build": scene_terminal_build,
    "window-frames": scene_window_frames,
    "assistant": scene_assistant,
    "notifications": scene_notifications, "quick-settings": scene_quick_settings,
    "taskbar-top": scene_taskbar_top, "taskbar-top-start": scene_taskbar_top_start,
    "taskbar-top-window": scene_taskbar_top_window, "taskbar-top-task-view": scene_taskbar_top_task_view,
    "taskbar-top-notifications": scene_taskbar_top_notifications, "taskbar-top-menu": scene_taskbar_top_menu,
    "input-method": scene_input_method, "input-method-candidates": scene_input_method_candidates,
    "on-screen-keyboard": scene_on_screen_keyboard, "on-screen-keyboard-top": scene_on_screen_keyboard_top,
    "lock-keyboard": scene_lock_keyboard, "lock": scene_lock, "sign-in": scene_sign_in,
}
FAKE_SERVICES = ("quick-settings",)                 # scenes that only make sense with the simulated services
GREETER = ("sign-in",)                              # scenes of the login screen: the shell runs as `--greeter`
# Scenes with settings of their own (TOML, tables the compositor's configuration gets): each kind of desktop is
# started once for the scenes that share it.
TASKBAR_TOP = '[taskbar]\nposition = "top"\n'
SCENE_CONFIG: dict[str, str] = {name: TASKBAR_TOP for name in (
    "taskbar-top", "taskbar-top-start", "taskbar-top-window", "taskbar-top-task-view", "taskbar-top-notifications",
    "taskbar-top-menu")}
# The input method as the image starts it (the command of packages/boswas-desktop/config/compositor.toml), not
# turned on: the scene turns it on as a person does (the scene of Settings leaves it off).
INPUT_METHOD = tomllib.loads((REPO / "packages/boswas-desktop/config/compositor.toml").read_text(encoding="utf-8"))
SCENE_CONFIG.update({name: "[input_method]\ncommand = " + json.dumps(INPUT_METHOD["input_method"]["command"]) + "\n"
                     for name in ("input-method", "input-method-candidates", "settings-input-methods")})
# The on-screen keyboard as someone has it who turned it on in Settings: there from sign-in on.
ON_SCREEN_KEYBOARD = "[accessibility]\non_screen_keyboard = true\n"
SCENE_CONFIG["on-screen-keyboard"] = ON_SCREEN_KEYBOARD
SCENE_CONFIG["on-screen-keyboard-top"] = ON_SCREEN_KEYBOARD + TASKBAR_TOP
# A desktop of its own, with nothing more set: the scene leaves the session locked.
SCENE_CONFIG["lock-keyboard"] = "# locked at the end\n"
SCENE_CONFIG["lock"] = "# locked at the end, at the clock\n"
OWN_TABLES = ("policy", "lock", "shell", "xwayland", "keyboard", "appearance")     # what CONFIG sets itself


def merged_config(*texts: str) -> str:
    """The tables of several TOML texts as one text to put after CONFIG; a later text's keys win."""
    tables: dict[str, dict] = {}
    for text in texts:
        for table, keys in tomllib.loads(text).items():
            if table in OWN_TABLES or not isinstance(keys, dict):
                raise SystemExit(f"screens.py: [{table}] cannot be set here: screens.py writes it itself, "
                                 "or it is not a table")
            tables.setdefault(table, {}).update(keys)

    def value(item) -> str:
        if isinstance(item, bool):
            return "true" if item else "false"
        if isinstance(item, (int, float)):
            return repr(item)
        if isinstance(item, str):
            return json.dumps(item)                 # a JSON string is a TOML basic string
        if isinstance(item, list):
            return "[" + ", ".join(value(part) for part in item) + "]"
        raise SystemExit(f"screens.py: a value of this kind cannot be passed on: {item!r}")

    return "".join(f"[{table}]\n" + "".join(f"{key} = {value(item)}\n" for key, item in keys.items())
                   for table, keys in tables.items())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pictures of the Boswas desktop on the headless compositor.")
    parser.add_argument("output", nargs="?", help="the folder the PNG files are written to")
    parser.add_argument("--size", default="1600x1000")
    parser.add_argument("--scheme", choices=("dark", "light"), default="dark")
    parser.add_argument("--scenes", default="", help="names separated by commas (default: all)")
    parser.add_argument("--config", default="", metavar="FILE",
                        help="a TOML file whose tables are added to the compositor's configuration")
    parser.add_argument("--list", action="store_true", help="print the scenes and exit")
    args = parser.parse_args(argv)
    if args.list:
        for name, scene in SCENES.items():
            print(f"{name:<28}{scene.__doc__}")
        return 0
    if not args.output:
        parser.error("name the folder for the pictures")
    if os.geteuid() == 0:
        sys.stderr.write("screens.py: run it as an ordinary user: the applications refuse to run as root.\n")
        return 2
    names = [name for name in args.scenes.split(",") if name] or list(SCENES)
    unknown = [name for name in names if name not in SCENES]
    if unknown:
        parser.error("no such scene: " + ", ".join(unknown))
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    base = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
    try:
        extra = Path(args.config).read_text(encoding="utf-8") if args.config else ""
        merged_config(extra)
    except (OSError, ValueError) as exc:
        parser.error(f"--config: {exc}")
    # One desktop for each kind the chosen scenes need: the plain one first, in the order asked for.
    kinds: dict[tuple[bool, bool, str], list[str]] = {}
    for name in names:
        kinds.setdefault((name in FAKE_SERVICES, name in GREETER, SCENE_CONFIG.get(name, "")), []).append(name)
    failed = []
    for (fake, greeter, own), chosen in sorted(kinds.items(), key=lambda kind: kind[0]):
        root = Path(tempfile.mkdtemp(prefix="boswas-screens-", dir=base))
        desk = Desk(root, args.size, args.scheme, fake_services=fake, config=merged_config(extra, own),
                    greeter=greeter)
        try:
            desk.start()
            for name in chosen:
                try:
                    SCENES[name](desk)
                    suffix = "-simulated-services" if fake else ""
                    desk.shot(output / f"{name}{suffix}-{args.scheme}.png")
                    print(f"{name}: {len(desk.windows())} window(s)")
                except Skip as reason:
                    print(f"{name}: skipped: {reason}")
                except agentdesk.DesktopError as exc:
                    failed.append(name)
                    print(f"{name}: FAILED: {exc}")
                desk.rest = None
                desk.keys("escape", wait=0.5)
                desk.keys("escape", wait=0.5)
                desk.close_windows()
                for path in desk.forget:
                    path.unlink(missing_ok=True)
                desk.forget.clear()
        finally:
            desk.stop()
            shutil.rmtree(root, ignore_errors=True)
    for made in _WALLPAPERS.values():               # the default pictures computed for this run
        shutil.rmtree(made.parent, ignore_errors=True)
    _WALLPAPERS.clear()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
