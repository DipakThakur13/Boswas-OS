#!/usr/bin/python3 -B
"""What a frame of the desktop costs, measured without a display: the compositor and the shell of this checkout
on the headless back end (which draws with pixman, in software), driven through the control socket, with their
own per-frame statistics switched on.

    tools/frame_cost.py [--build DIR] [--sizes 1920x1080,3840x2160] [--refresh 120] [--rounds 3]
                        [--budget-ms 8.33] [--markdown FILE] [--keep DIR]

For each size it starts a desktop of its own (a session bus, `boswas-compositor --backend headless
--headless-refresh HZ`, the shell started by it), runs a fixed set of actions `--rounds` times and reads the
lines the two programs log:

    boswas_compositor::stats=trace   frame OUTPUT busy_us=... interval_us=... drawn=...
    boswas_shell::stats=debug        draw ROLE WxH paint_us=... total_us=... damage=...

and prints, per action, for the compositor's frames and the shell's drawings: how many, the median, the 95th
and 99th percentile and the worst in milliseconds, how many were over the budget (8.33 ms is one refresh at
120 Hz), the share of the output a compositor frame drew, and how many frames came more than one and a half
refreshes after the one before while frames were being drawn (late frames).

What this measures and what it does not. The numbers are the processor time of drawing in software on the
machine this runs on: they say whether the code draws only what changed and what a frame costs without a
graphics chip. They are not frame times of a graphics chip (where the compositor draws with OpenGL ES and live
blur runs), not what a monitor showed (the headless back end has no vertical blank: a timer stands in for it),
and on a shared machine the single worst frame is often the scheduler, so the percentiles are the figures to
read. `--check` makes the result a test: it fails when an action's median is over the budget or when an action
that should draw a part of the screen draws all of it (see CHECKS below), which is how a change that brings
back whole-screen redraws or a per-frame cost is caught on any machine, slow ones included.

Run it as an ordinary user (not root), with release builds: `cargo build --release --locked -p
boswas-compositor -p boswas-shell` (`--build` names the folder that holds them, default
`packages/boswas-desktop/target/release`). It needs `dbus-daemon`, and PySide6 for the window it opens (the
actions on windows are left out without it). Everything it writes is under a temporary folder.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "packages" / "boswas-cli"))
from boswas_cli import agentdesk  # noqa: E402  (the control socket and the key codes of `boswas desktop`)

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
scheme = "dark"
[accessibility]
on_screen_keyboard = {osk}
"""

WINDOW = """
import sys
from PySide6.QtWidgets import QApplication, QLabel
app = QApplication(sys.argv)
label = QLabel("frame cost")
label.resize(900, 600)
label.show()
sys.exit(app.exec())
"""

FRAME = re.compile(r"frame (\S+) busy_us=(\d+) interval_us=(\d+) drawn=([0-9.]+)")
DRAW = re.compile(r"draw (\w+)(?:\(\d+\))? (\d+)x(\d+) paint_us=(\d+) total_us=(\d+) damage=(\S+)")

# What `--check` holds an action to. "part": no frame of the compositor may draw more than this share of the
# output once the action's first two frames are past (a flyout that opens is drawn once; after that a frame
# changes its opacity and its place only where it stands). "shell_part": the same for the shell's drawings of
# the named surface, as a share of that surface.
CHECKS = {
    "hover on the taskbar": {"part": 0.10, "shell_part": ("Taskbar", 0.25)},
    "hover in Start": {"part": 0.45},
    "Start opened and closed": {"part": 0.75},
    "a toast": {"part": 0.25},
    "a selection band dragged on the desktop": {"part": 0.30, "shell_part": ("Wallpaper", 0.25)},
    "a window dragged": {"part": 0.60},
    "typing on the on-screen keyboard": {"part": 0.50, "shell_part": ("Keyboard", 0.25)},
}


class Desk:
    """One headless desktop with the statistics on."""

    def __init__(self, root: Path, build: Path, size: str, refresh: int, osk: bool) -> None:
        self.root, self.build, self.size, self.refresh, self.osk = root, build, size, refresh, osk
        self.width, self.height = agentdesk.parse_size(size)
        self.processes: list[subprocess.Popen] = []
        self.state: dict = {}
        self.env: dict[str, str] = {}
        self.log = root / "desktop.log"

    def start(self) -> None:
        root = self.root
        for name in ("run", "home/.config/boswas"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "run").chmod(0o700)
        shell, compositor = self.build / "boswas-shell", self.build / "boswas-compositor"
        for program in (shell, compositor):
            if not os.access(program, os.X_OK):
                raise SystemExit(f"frame_cost.py: {program} is not built (cargo build --release --locked)")
        (root / "compositor.toml").write_text(CONFIG.format(shell=shell, osk="true" if self.osk else "false"))
        bus_config = root / "bus.conf"
        bus_config.write_text(f"""<busconfig><type>session</type><listen>unix:path={root}/run/bus</listen>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/>
<allow own="*"/></policy></busconfig>""")
        self.processes.append(subprocess.Popen(["dbus-daemon", f"--config-file={bus_config}", "--nofork"],
                                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                               stderr=subprocess.DEVNULL))
        self.env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(root / "home"), "LANG": "C.UTF-8",
            "XDG_RUNTIME_DIR": str(root / "run"), "XDG_CURRENT_DESKTOP": "Boswas",
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={root}/run/bus",
            "BOSWAS_SERVICES_SYSTEM_BUS": f"unix:path={root}/no-system-bus", "BOSWAS_SHELL_FAKE_SERVICES": "1",
            "BOSWAS_LOG": "warn,boswas_compositor::stats=trace,boswas_shell::stats=debug",
            "NO_COLOR": "1",
        }
        name = "boswas-frame-cost"
        log = open(self.log, "ab")
        compositor_process = subprocess.Popen(
            [str(compositor), "--backend", "headless", "--headless-size", self.size, "--headless-refresh",
             str(self.refresh), "--socket", name, "--config", str(root / "compositor.toml"), "--test-input"],
            env=self.env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        log.close()
        self.processes.append(compositor_process)
        self.state = {"control": str(root / "run" / f"boswas-{name}.sock"), "display": name}
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and compositor_process.poll() is None:
            try:
                agentdesk.send(self.state, {"cmd": "version"}, timeout=2)
                break
            except agentdesk.DesktopError:
                time.sleep(0.2)
        else:
            raise SystemExit(f"frame_cost.py: the compositor did not answer; see {self.log}")
        self.env["WAYLAND_DISPLAY"] = name
        time.sleep(4.0)                             # the shell draws its first frames and prepares its flyouts

    def send(self, **request) -> object:
        return agentdesk.send(self.state, request)

    def tap(self, modifier: str = "super") -> None:
        code = agentdesk.MODIFIERS[modifier]
        for pressed in (True, False):
            self.send(cmd="key", keycode=code, pressed=pressed)

    def keys(self, combo: str) -> None:
        for code, pressed in agentdesk.key_events(combo):
            self.send(cmd="key", keycode=code, pressed=pressed)

    def move(self, points: list[tuple[float, float]], seconds: float) -> None:
        """The pointer along `points`, a step per refresh, as a hand would move it."""
        steps = max(2, int(seconds * self.refresh))
        started = time.monotonic()
        for step in range(steps):
            at = step / (steps - 1) * (len(points) - 1)
            index = min(int(at), len(points) - 2)
            part = at - index
            (x0, y0), (x1, y1) = points[index], points[index + 1]
            self.send(cmd="pointer", x=x0 + (x1 - x0) * part, y=y0 + (y1 - y0) * part)
            wait = started + (step + 1) / self.refresh - time.monotonic()
            if wait > 0:
                time.sleep(wait)

    def click(self, x: float, y: float) -> None:
        self.send(cmd="pointer", x=x, y=y)
        for pressed in (True, False):
            self.send(cmd="button", button=agentdesk.BUTTONS["left"], pressed=pressed)

    def notify(self, summary: str) -> None:
        subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path",
                        "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.Notify",
                        "frame-cost", "0", "", summary, "A notification to measure a toast with.", "[]", "{}",
                        "3000"], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    def window(self) -> subprocess.Popen | None:
        env = {**self.env, "QT_QPA_PLATFORM": "wayland", "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            process = subprocess.Popen([sys.executable, "-B", "-c", WINDOW], env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            return None
        self.processes.append(process)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and process.poll() is None:
            if self.send(cmd="windows"):
                return process
            time.sleep(0.2)
        return None

    def mark(self) -> int:
        return self.log.stat().st_size if self.log.exists() else 0

    def read(self, start: int) -> str:
        with open(self.log, "rb") as log:
            log.seek(start)
            return log.read().decode("utf-8", "replace")

    def stop(self) -> None:
        try:
            agentdesk.send(self.state, {"cmd": "quit"}, timeout=2)
        except agentdesk.DesktopError:
            pass
        for process in reversed(self.processes):
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except OSError:
                    process.terminate()
                try:
                    process.wait(3)
                except subprocess.TimeoutExpired:
                    process.kill()
        self.processes.clear()


# --- the actions: each returns when the desktop is still again ------------------------------------------------

def start_open_close(desk: Desk) -> None:
    for _ in range(2):
        desk.tap()
        time.sleep(0.7)
        desk.tap()
        time.sleep(0.6)


def start_hover(desk: Desk) -> None:
    desk.tap()
    time.sleep(0.8)
    w, h = desk.width, desk.height
    # Across the pinned applications and down the page, as the grid lies in the middle of the screen.
    desk.move([(w * 0.36, h * 0.30), (w * 0.64, h * 0.30), (w * 0.64, h * 0.40), (w * 0.36, h * 0.40),
               (w * 0.36, h * 0.62), (w * 0.64, h * 0.62)], 2.5)
    time.sleep(0.4)
    desk.tap()
    time.sleep(0.6)


def taskbar_hover(desk: Desk) -> None:
    w, h = desk.width, desk.height
    y = h - 24
    desk.move([(w * 0.30, y), (w * 0.70, y), (w * 0.30, y), (w * 0.70, y)], 2.5)
    desk.send(cmd="pointer", x=w - 3, y=h // 3)
    time.sleep(0.5)


def quick_settings(desk: Desk) -> None:
    for _ in range(2):
        desk.keys("super+a")
        time.sleep(0.7)
        desk.keys("super+a")
        time.sleep(0.6)


def notification_centre(desk: Desk) -> None:
    for _ in range(2):
        desk.keys("super+n")
        time.sleep(0.7)
        desk.keys("super+n")
        time.sleep(0.6)


def toast(desk: Desk) -> None:
    desk.notify("Measured")
    time.sleep(4.2)                                 # in, three seconds, out


def task_view(desk: Desk) -> None:
    for _ in range(2):
        desk.keys("super+tab")
        time.sleep(0.8)
        desk.keys("super+tab")
        time.sleep(0.7)


def window_minimize(desk: Desk) -> None:
    shown = desk.send(cmd="windows") or []
    if not shown:
        return
    for _ in range(3):
        desk.send(cmd="toggle-minimize", window=shown[0]["id"])
        time.sleep(0.6)
        desk.send(cmd="toggle-minimize", window=shown[0]["id"])
        time.sleep(0.6)


def window_drag(desk: Desk) -> None:
    shown = desk.send(cmd="windows") or []
    if not shown:
        return
    # The title bar is the 32 pixels above the window's content.
    x, y = shown[0].get("x", 200) + shown[0].get("width", 600) / 3, shown[0].get("y", 100) - 16
    desk.send(cmd="pointer", x=x, y=y)
    desk.send(cmd="button", button=agentdesk.BUTTONS["left"], pressed=True)
    desk.move([(x, y), (x + 300, y + 120), (x - 100, y + 200), (x, y)], 2.0)
    desk.send(cmd="button", button=agentdesk.BUTTONS["left"], pressed=False)
    time.sleep(0.4)


def desktop_band(desk: Desk) -> None:
    # A selection band dragged over the empty desktop, at the left where no window stands.
    w, h = desk.width, desk.height
    x, y = w * 0.06, h * 0.30
    desk.send(cmd="pointer", x=x, y=y)
    desk.send(cmd="button", button=agentdesk.BUTTONS["left"], pressed=True)
    desk.move([(x, y), (x + w * 0.10, y + h * 0.25), (x + w * 0.02, y + h * 0.40), (x, y)], 2.0)
    desk.send(cmd="button", button=agentdesk.BUTTONS["left"], pressed=False)
    desk.send(cmd="pointer", x=w - 3, y=h // 3)
    time.sleep(0.4)


def osk_typing(desk: Desk) -> None:
    # The keyboard is the lower part of the screen; its letter rows are the middle ones.
    w, h = desk.width, desk.height
    board = min(h * 0.42, 420.0)
    top = h - board
    for index in range(24):
        x = w * (0.16 + 0.03 * (index % 20))
        y = top + board * (0.30 if index % 2 else 0.50)
        desk.click(x, y)
        time.sleep(0.09)
    time.sleep(0.5)


ACTIONS = [
    ("Start opened and closed", start_open_close, False),
    ("hover in Start", start_hover, False),
    ("hover on the taskbar", taskbar_hover, False),
    ("quick settings opened and closed", quick_settings, False),
    ("the notification centre opened and closed", notification_centre, False),
    ("a toast", toast, False),
    ("a selection band dragged on the desktop", desktop_band, False),
    ("Task View opened and closed", task_view, True),
    ("a window minimised and brought back", window_minimize, True),
    ("a window dragged", window_drag, True),
]


def percentile(values: list[float], share: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(share * (len(ordered) - 1))))]


def summary(values: list[float], budget: float) -> dict:
    return {"count": len(values), "median": statistics.median(values) if values else 0.0,
            "p95": percentile(values, 0.95), "p99": percentile(values, 0.99), "worst": max(values, default=0.0),
            "over": sum(1 for value in values if value > budget)}


def parse(text: str, refresh: int, budget: float) -> dict:
    frames, shares, intervals = [], [], []
    drawings: dict[str, list[tuple[float, float]]] = {}
    for line in text.splitlines():
        found = FRAME.search(line)
        if found:
            frames.append(int(found.group(2)) / 1000)
            intervals.append(int(found.group(3)) / 1000)
            shares.append(float(found.group(4)))
            continue
        found = DRAW.search(line)
        if found:
            role, width, height = found.group(1), int(found.group(2)), int(found.group(3))
            damage = re.match(r"(\d+)x(\d+)", found.group(6))
            share = int(damage.group(1)) * int(damage.group(2)) / max(1, width * height) if damage else 0.0
            drawings.setdefault(role, []).append((int(found.group(5)) / 1000, share))
    period = 1000 / refresh
    # A frame is late when it came more than one and a half refreshes after the one before while frames were
    # being drawn one after another (the one before came within three refreshes of its own predecessor).
    late = sum(1 for index in range(1, len(intervals))
               if intervals[index] > 1.5 * period and intervals[index] < 6 * period and intervals[index - 1] < 3 * period)
    shell = [cost for costs in drawings.values() for cost, _ in costs]
    return {"compositor": summary(frames, budget), "shell": summary(shell, budget), "late": late,
            "drawn": statistics.mean(shares) if shares else 0.0, "shares": shares, "drawings": drawings}


def check(name: str, result: dict, budget: float) -> list[str]:
    problems = []
    for who in ("compositor", "shell"):
        if result[who]["count"] and result[who]["median"] > budget:
            problems.append(f"{name}: the {who}'s median frame costs {result[who]['median']:.1f} ms, over {budget:.2f}")
    rule = CHECKS.get(name, {})
    if "part" in rule and len(result["shares"]) > 6:
        # The share of the screen a usual frame of the action draws: the median, so that the one frame that
        # shows a new surface whole does not decide.
        usual = statistics.median(result["shares"])
        if usual > rule["part"]:
            problems.append(f"{name}: a usual frame of the compositor draws {usual:.0%} of the screen, "
                            f"more than {rule['part']:.0%}")
    if "shell_part" in rule:
        role, most = rule["shell_part"]
        parts = [share for _, share in result["drawings"].get(role, []) if share > 0]
        if len(parts) > 6 and statistics.median(parts) > most:
            problems.append(f"{name}: a usual drawing of the shell's {role} sends {statistics.median(parts):.0%} "
                            f"of it, more than {most:.0%}")
    return problems


def measure(build: Path, size: str, refresh: int, rounds: int, budget: float, keep: Path | None) -> list[tuple[str, dict]]:
    results = []
    base = Path("/dev/shm") if os.access("/dev/shm", os.W_OK) else Path(tempfile.gettempdir())
    for osk in (False, True):
        root = Path(tempfile.mkdtemp(prefix="boswas-frame-cost-", dir=base))
        desk = Desk(root, build, size, refresh, osk)
        try:
            desk.start()
            desk.send(cmd="pointer", x=desk.width - 3, y=desk.height // 3)
            time.sleep(0.5)
            if osk:
                actions = [("typing on the on-screen keyboard", osk_typing, False)]
            else:
                actions = list(ACTIONS)
            window = None
            for name, action, needs_window in actions:
                if needs_window and window is None:
                    window = desk.window()
                    time.sleep(1.5)
                    if window is None:
                        print(f"  ({name}: left out, no window could be opened)", file=sys.stderr)
                        continue
                action(desk)                        # once unmeasured: the first opening prepares pictures
                time.sleep(0.5)
                start = desk.mark()
                for _ in range(rounds):
                    action(desk)
                time.sleep(0.3)
                results.append((name, parse(desk.read(start), refresh, budget)))
        finally:
            desk.stop()
            if keep is not None:
                keep.mkdir(parents=True, exist_ok=True)
                shutil.copy(desk.log, keep / f"desktop-{size}-{refresh}{'-osk' if osk else ''}.log")
            shutil.rmtree(root, ignore_errors=True)
    return results


def row(name: str, result: dict) -> str:
    def cell(part: dict) -> str:
        if not part["count"]:
            return "none"
        return (f"{part['count']}: {part['median']:.1f} / {part['p95']:.1f} / {part['p99']:.1f} / "
                f"{part['worst']:.1f}; {part['over']} over")
    return (f"| {name} | {cell(result['compositor'])} | {result['drawn']:.0%} | {result['late']} | "
            f"{cell(result['shell'])} |")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--build", type=Path, default=HERE.parent / "target" / "release")
    parser.add_argument("--sizes", default="1920x1080,3840x2160")
    parser.add_argument("--refresh", type=int, default=120)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--budget-ms", type=float, default=None, help="default: one refresh")
    parser.add_argument("--markdown", type=Path, help="also write the tables to this file")
    parser.add_argument("--keep", type=Path, help="keep the logs in this folder")
    parser.add_argument("--check", action="store_true", help="exit 1 when an action breaks its rule (see CHECKS)")
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        print("frame_cost.py: run it as an ordinary user, not as root", file=sys.stderr)
        return 2
    budget = args.budget_ms if args.budget_ms is not None else 1000 / args.refresh
    lines, problems = [], []
    for size in args.sizes.split(","):
        results = measure(args.build, size, args.refresh, args.rounds, budget, args.keep)
        lines.append(f"\n{size} at {args.refresh} Hz, budget {budget:.2f} ms. Frames and drawings: count: median / "
                     "95th / 99th percentile / worst in ms; how many over the budget.\n")
        lines.append("| Action | Compositor's frames | Screen drawn per frame | Late frames | Shell's drawings |")
        lines.append("|---|---|---|---|---|")
        for name, result in results:
            lines.append(row(name, result))
            problems.extend(f"{size}: {problem}" for problem in check(name, result, budget))
    text = "\n".join(lines)
    print(text)
    if args.markdown:
        args.markdown.write_text(text + "\n", encoding="utf-8")
    for problem in problems:
        print(f"frame_cost.py: {problem}", file=sys.stderr)
    return 1 if args.check and problems else 0


if __name__ == "__main__":
    sys.exit(main())
