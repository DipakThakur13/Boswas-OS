#!/usr/bin/python3 -B
"""Pictures of the real desktop without a display: the compositor and the shell of this checkout on the
headless back end, the applications of this checkout in it, driven by injected keys.

    tests/desktop/screens.py OUTPUT_DIR [--size 1600x1000] [--scheme dark|light] [--scenes NAME,...] [--list]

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
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "packages" / "boswas-cli"))
from boswas_cli import agentdesk  # noqa: E402  (the control socket and the key codes of `boswas desktop`)

PYTHON_PATH = ("packages/boswas-apps", "desktop/ui/qt", "packages/boswas-control-center",
               "packages/boswas-compat-manager", "packages/boswas-cli", "packages/boswas-device-agent",
               "packages/boswas-compat", "packages/boswas-android")
LAUNCHERS = ("packages/boswas-apps/bin", "packages/boswas-control-center/bin", "packages/boswas-compat-manager/bin")
ENTRIES = ("packages/boswas-apps/data", "packages/boswas-control-center/data", "packages/boswas-compat-manager/data")
CONFIG = """[policy]
privileged_protocols = "all"
lock_idle_max_seconds = 0
[lock]
idle_seconds = 0
command = ["{shell}", "--lock"]
[shell]
command = ["{shell}"]
[xwayland]
enabled = false
[keyboard]
layout = "us"
[appearance]
scheme = "{scheme}"
"""
SCHEME = '[appearance]\nscheme = "{scheme}"\n'


class Desk:
    """One headless desktop: a session bus, the compositor, its shell, and the programs started in it."""

    def __init__(self, root: Path, size: str, scheme: str, *, fake_services: bool = False) -> None:
        self.root, self.size, self.scheme, self.fake = root, size, scheme, fake_services
        self.width, self.height = agentdesk.parse_size(size)
        self.processes: list[subprocess.Popen] = []
        self.state: dict = {}
        self.env: dict[str, str] = {}

    def start(self) -> None:
        root = self.root
        for name in ("run", "home/.config/boswas", "home/Documents", "home/Pictures", "share/applications", "bin"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "run").chmod(0o700)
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
        (root / "compositor.toml").write_text(CONFIG.format(shell=binaries["boswas-shell"], scheme=self.scheme))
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
        for folder in LAUNCHERS:
            for launcher in sorted((REPO / folder).iterdir()):
                match = re.search(r"^from (\S+) import main\b", launcher.read_text(encoding="utf-8"), re.MULTILINE)
                if match:
                    wrapper = bin_dir / launcher.name
                    wrapper.write_text("#!/bin/sh\nexec python3 -B -c 'import sys; sys.argv[0] = \"%s\"; "
                                       "from %s import main; sys.exit(main())' \"$@\"\n"
                                       % (launcher.name, match.group(1)))
                    wrapper.chmod(0o755)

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

    def park_pointer(self) -> None:
        agentdesk.send(self.state, {"cmd": "pointer", "x": self.width - 3, "y": self.height // 3})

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


SCENES = {
    "desktop": scene_desktop, "start": scene_start, "start-search": scene_start_search,
    "docs-home": scene_docs_home, "docs-article": scene_docs_article, "docs-search": scene_docs_search,
    "terminal-panes": scene_terminal_panes, "text-editor": scene_text_editor, "files": scene_files,
    "settings-home": scene_settings_home, "settings-installed-app": scene_settings_installed_app,
    "notifications": scene_notifications, "quick-settings": scene_quick_settings,
}
FAKE_SERVICES = ("quick-settings",)                 # scenes that only make sense with the simulated services


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pictures of the Boswas desktop on the headless compositor.")
    parser.add_argument("output", nargs="?", help="the folder the PNG files are written to")
    parser.add_argument("--size", default="1600x1000")
    parser.add_argument("--scheme", choices=("dark", "light"), default="dark")
    parser.add_argument("--scenes", default="", help="names separated by commas (default: all)")
    parser.add_argument("--list", action="store_true", help="print the scenes and exit")
    args = parser.parse_args(argv)
    if args.list:
        for name, scene in SCENES.items():
            print(f"{name:<24}{scene.__doc__}")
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
    failed = []
    for fake in (False, True):
        chosen = [name for name in names if (name in FAKE_SERVICES) == fake]
        if not chosen:
            continue
        root = Path(tempfile.mkdtemp(prefix="boswas-screens-", dir=base))
        desk = Desk(root, args.size, args.scheme, fake_services=fake)
        try:
            desk.start()
            for name in chosen:
                try:
                    SCENES[name](desk)
                    suffix = "-simulated-services" if fake else ""
                    desk.shot(output / f"{name}{suffix}-{args.scheme}.png")
                    print(f"{name}: {len(desk.windows())} window(s)")
                except agentdesk.DesktopError as exc:
                    failed.append(name)
                    print(f"{name}: FAILED: {exc}")
                desk.keys("escape", wait=0.5)
                desk.keys("escape", wait=0.5)
                desk.close_windows()
        finally:
            desk.stop()
            shutil.rmtree(root, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
