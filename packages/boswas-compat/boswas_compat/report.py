"""boswas-compat-report: test Windows installers on this computer and write a compatibility report.

For each installer (an .exe or .msi the person tests, e.g. their top 20
applications), in order:

  1. inspect   boswas-winapp --json inspect INSTALLER: type, architecture,
               catalog match and the device policy's decision (nothing runs)
  2. install   boswas-winapp --json install INSTALLER --id local.compat-report-NAME-XXXX
               into a fresh sandbox of its own (a new prefix, never shared);
               silent switches unless --interactive
  3. drivers   the prefix is searched for kernel drivers (.sys files) the
               installer brought: Wine cannot load kernel drivers, so what
               needs one (anti-cheat, copy protection, VPN and USB dongle
               drivers, some printer and scanner tools) will not work
  4. launch    boswas-winapp --json launch ID in a private desktop: a headless
               Boswas compositor started for this test only (its own run
               directory, a screen of 1920x1080), so the application's
               window can be seen and pictured without touching the person's
               session; the private compositor trusts its own clients, which
               it may because nothing else can reach it
  5. window    the private compositor's window list is read until a window
               appears (--wait seconds), then a screenshot of its screen is
               written next to the report
  6. clean up  the application is stopped and removed (--keep keeps it)

Each installer gives one row: installed? starts? window? the window's title,
the screenshot, kernel drivers found, the time each step took, and notes. The
rows are written to report.json and report.html in the output folder (rows of
earlier runs in the same folder are kept, so the 20 applications can be
tested one by one). Nothing is sent anywhere: the person reads the report or
hands it over.

What Wine cannot do, and the report therefore cannot make work: kernel-mode
drivers, Windows services that need the real Windows kernel, DRM and
anti-cheat systems that refuse Wine, Microsoft Office's activation and
Teams' desktop client, and hardware vendors' Windows-only drivers (the
Linux device must be supported by Linux itself).

Every program is started from a fixed argument list, without a shell; the
installer path and the application name are checked first. Run it as the
desktop user, not as root.

What the tested application can write is not trusted: the prefix's .sys
files are opened without following links or blocking (a FIFO or a link is
skipped), the compositor writes the screenshot into the private run
directory (0700), and every file of the report folder is created under a
new random name (O_EXCL, O_NOFOLLOW) and renamed into place, so a link left
in the folder is replaced, never written through.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

WINAPP = "/usr/bin/boswas-winapp"
COMPOSITOR = "/usr/bin/boswas-compositor"
SCREEN = "1920x1080"
INSTALL_TIMEOUT = 1800.0
WAIT_WINDOW = 90.0
COMMAND_TIMEOUT = 120.0
MAX_OUTPUT = 4 * 1024 * 1024
REPORT_JSON = "report.json"
REPORT_HTML = "report.html"
INSTALLER_SUFFIXES = (".exe", ".msi")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._+()-]{0,79}$")
# Wine's own drivers carry one of these markers in their PE file: they are not the application's.
WINE_MARKERS = (b"Wine builtin DLL", b"Wine placeholder DLL")
MAX_DRIVER_SCAN = 20000
MAX_SCREENSHOT = 64 * 1024 * 1024
COMPOSITOR_CONFIG = """# A private Boswas compositor for boswas-compat-report: headless, trusting its own clients
[policy]
privileged_protocols = "all"
lock_idle_max_seconds = 0
[lock]
idle_seconds = 0
[power]
screen_off_seconds = 0
"""


class ReportError(Exception):
    """A message for the person running the report."""


@dataclass
class Row:
    installer: str
    name: str
    sha256: str = ""
    kind: str = ""
    architecture: str = ""
    allowed: bool | None = None
    installed: bool = False
    started: bool = False
    window: bool = False
    window_titles: list[str] = field(default_factory=list)
    screenshot: str = ""
    kernel_drivers: list[str] = field(default_factory=list)
    app_id: str = ""
    seconds: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    tested_at: str = ""

    @property
    def verdict(self) -> str:
        if self.allowed is False:
            return "refused by policy"
        if not self.installed:
            return "does not install"
        if self.kernel_drivers:
            return "needs a kernel driver"
        if self.window:
            return "works (window shown)"
        if self.started:
            return "starts, no window"
        return "does not start"


def clean(value: object, limit: int = 300) -> str:
    text = "".join(ch if ch.isprintable() else " " for ch in str(value))
    return " ".join(text.split())[:limit]


def app_name(path: Path, given: str | None = None) -> str:
    """The name of the application: the one given, else the installer's file name without version noise."""
    name = given or path.stem
    if not given:
        noise = re.compile(r"[ _.-]*(setup|installer|install|x64|x86|win64|win32|amd64|v?\d+(\.\d+)*)$", re.I)
        while True:
            shorter = noise.sub("", name)
            if shorter == name or not shorter:
                break
            name = shorter
    name = clean(re.sub(r"[^A-Za-z0-9 ._+()-]+", " ", name), 80).strip(" .-") or "Application"
    if not NAME_RE.fullmatch(name):
        raise ReportError(f"{given!r} cannot be used as a name.")
    return name


def app_id_for(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:32] or "app"
    return f"local.compat-report-{slug}-{secrets.token_hex(2)}"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- boswas-winapp --------------------------------------------------------------------------------------------

class WinApp:
    """boswas-winapp with --json, one fixed argument list per step (the path can be replaced by tests)."""

    def __init__(self, program: str | None = None, environ: dict | None = None):
        self.program = program or WINAPP
        self.environ = dict(os.environ if environ is None else environ)

    def run(self, words: list[str], timeout: float = COMMAND_TIMEOUT, environ: dict | None = None) -> tuple[int, dict]:
        if not os.access(self.program, os.X_OK):
            raise ReportError("boswas-winapp is not installed (package boswas-compat).")
        try:
            result = subprocess.run([self.program, "--json", *words], stdin=subprocess.DEVNULL, capture_output=True,
                                    timeout=timeout, env=environ or self.environ, check=False, close_fds=True)
        except subprocess.TimeoutExpired:
            return 124, {"error": f"boswas-winapp {words[0]} did not finish within {int(timeout)} seconds"}
        text = result.stdout[:MAX_OUTPUT].decode("utf-8", errors="replace")
        try:
            document = json.loads(text) if text.strip() else {}
        except ValueError:
            document = {}
        if not isinstance(document, dict):
            document = {}
        if result.returncode != 0 and "error" not in document:
            detail = clean(result.stderr[:MAX_OUTPUT].decode("utf-8", errors="replace"))
            document["error"] = detail or f"exit code {result.returncode}"
        return result.returncode, document

    def start(self, words: list[str], environ: dict) -> subprocess.Popen:
        return subprocess.Popen([self.program, "--json", *words], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=environ, close_fds=True, start_new_session=True)


def error_text(document: dict) -> str:
    error = document.get("error")
    if isinstance(error, dict):
        error = error.get("message") or error.get("code")
    return clean(error or document.get("message") or "")


# --- the private compositor ----------------------------------------------------------------------------------

class PrivateDesktop:
    """A headless Boswas compositor for one test: its own run directory (0700), Wayland socket and control socket."""

    def __init__(self, program: str = COMPOSITOR, size: str = SCREEN):
        self.program, self.size = program, size
        self.run_dir = tempfile.mkdtemp(prefix="boswas-compat-report-")
        os.chmod(self.run_dir, 0o700)
        self.proc: subprocess.Popen | None = None
        self.wayland = ""
        self.control = ""
        self._socket: socket.socket | None = None
        self._file = None
        self._next = 0

    def start(self, timeout: float = 30.0) -> None:
        if not os.access(self.program, os.X_OK):
            raise ReportError("The Boswas compositor is not installed (package boswas-desktop).")
        config = os.path.join(self.run_dir, "compositor.toml")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write(COMPOSITOR_CONFIG)
        environ = {key: value for key, value in os.environ.items()
                   if key not in ("WAYLAND_DISPLAY", "DISPLAY", "WAYLAND_SOCKET")}
        environ["XDG_RUNTIME_DIR"] = self.run_dir
        log = open(os.path.join(self.run_dir, "compositor.log"), "wb")
        try:
            self.proc = subprocess.Popen([self.program, "--backend", "headless", "--headless-size", self.size,
                                          "--config", config, "--no-shell", "--print-env"], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=log, env=environ, close_fds=True,
                                         start_new_session=True)
        finally:
            log.close()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not (self.wayland and self.control):
            line = self.proc.stdout.readline().decode("utf-8", errors="replace").strip()
            if not line:
                if self.proc.poll() is not None:
                    break
                continue
            key, _sep, value = line.partition("=")
            if key == "WAYLAND_DISPLAY" and re.fullmatch(r"wayland-[A-Za-z0-9._-]{1,32}", value):
                self.wayland = value
            elif key == "BOSWAS_COMPOSITOR_SOCKET" and value.startswith(self.run_dir + "/"):
                self.control = value
        if not (self.wayland and self.control):
            self.stop()
            raise ReportError("The private desktop for the test did not start.")
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._socket.settimeout(20)
        self._socket.connect(self.control)
        self._file = self._socket.makefile("rw", encoding="utf-8")

    def environ(self, base: dict) -> dict:
        """The environment for a program shown on this desktop."""
        environ = {key: value for key, value in base.items() if key not in ("DISPLAY", "WAYLAND_SOCKET")}
        environ.update({"XDG_RUNTIME_DIR": self.run_dir, "WAYLAND_DISPLAY": self.wayland})
        return environ

    def call(self, command: str, **values) -> dict:
        self._next += 1
        self._file.write(json.dumps({"id": self._next, "cmd": command, **values}) + "\n")
        self._file.flush()
        while True:
            line = self._file.readline()
            if not line:
                raise ReportError("The private desktop stopped.")
            answer = json.loads(line)
            if answer.get("id") == self._next:
                return answer

    def windows(self) -> list[dict]:
        answer = self.call("windows")
        data = answer.get("data") if answer.get("ok") else None
        return [w for w in data if isinstance(w, dict)] if isinstance(data, list) else []

    def screenshot(self, path: str) -> bool:
        """A picture of the screen at ``path``. The compositor writes it into the private run directory (0700,
        which nothing in the test's sandbox can reach); it is then copied to ``path`` without following a link
        there (create_exclusive)."""
        self._next_shot = getattr(self, "_next_shot", 0) + 1
        private = os.path.join(self.run_dir, f"screenshot-{self._next_shot}.png")
        answer = self.call("screenshot", path=private)
        if not answer.get("ok"):
            return False
        try:
            fd = os.open(private, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError:
            return False
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SCREENSHOT:
                return False
            data = b""
            while len(data) <= MAX_SCREENSHOT:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                data += chunk
        finally:
            os.close(fd)
            try:
                os.unlink(private)
            except OSError:
                pass
        try:
            create_exclusive(Path(path), data)
        except OSError:
            return False
        return True

    def stop(self) -> None:
        for closing in (self._file, self._socket):
            try:
                if closing is not None:
                    closing.close()
            except OSError:
                pass
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.proc is not None and self.proc.stdout is not None:
            self.proc.stdout.close()
        shutil.rmtree(self.run_dir, ignore_errors=True)


# --- kernel drivers in a prefix ------------------------------------------------------------------------------

def kernel_drivers(prefix: str) -> list[str]:
    """The .sys files below drive_c that are not Wine's own (paths relative to drive_c)."""
    root = os.path.join(prefix, "drive_c")
    found: list[str] = []
    scanned = 0
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(folder, d))]
        for name in files:
            scanned += 1
            if scanned > MAX_DRIVER_SCAN:
                return found
            if not name.casefold().endswith(".sys"):
                continue
            path = os.path.join(folder, name)
            # The application under test made these files: never follow a link, never wait on a FIFO or a
            # device, read only regular files.
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOCTTY)
            except OSError:
                continue
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    continue
                head = os.read(fd, 4096)
            except OSError:
                continue
            finally:
                os.close(fd)
            if head[:2] == b"MZ" and not any(marker in head for marker in WINE_MARKERS):
                found.append(os.path.relpath(path, root))
    return sorted(found)[:50]


# --- one installer ---------------------------------------------------------------------------------------------

def check_installer(path: str) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.is_file() or candidate.suffix.casefold() not in INSTALLER_SUFFIXES:
        raise ReportError(f"{path}: not an installer (.exe or .msi) that exists.")
    return candidate.resolve()


def test_installer(installer: Path, out: Path, winapp: WinApp, *, name: str | None = None, wait: float = WAIT_WINDOW,
                   interactive: bool = False, keep: bool = False, desktop_factory=PrivateDesktop,
                   install_timeout: float = INSTALL_TIMEOUT, say=lambda text: None) -> Row:
    row = Row(installer.name, app_name(installer, name), tested_at=dt.datetime.now().isoformat(timespec="seconds"))
    row.sha256 = sha256(installer)
    row.app_id = app_id_for(row.name)

    def timed(step: str, started: float) -> None:
        row.seconds[step] = round(time.monotonic() - started, 1)

    say(f"{row.name}: inspecting {installer.name}")
    started = time.monotonic()
    code, doc = winapp.run(["inspect", str(installer), "--id", row.app_id, "--name", row.name])
    timed("inspect", started)
    info = doc.get("installer") if isinstance(doc.get("installer"), dict) else {}
    arch = doc.get("architecture") if isinstance(doc.get("architecture"), dict) else {}
    decision = doc.get("decision") if isinstance(doc.get("decision"), dict) else {}
    row.kind = clean(info.get("kind", ""), 40)
    row.architecture = clean(arch.get("detected") or "not determined", 40)
    row.allowed = bool(decision.get("allowed")) if decision else None
    if code not in (0,) and not decision:
        row.notes.append(f"Inspecting failed: {error_text(doc)}")
        return row
    if row.allowed is False:
        row.notes.append(f"Refused: {clean(decision.get('message') or error_text(doc))}")
        return row

    say(f"{row.name}: installing into a fresh sandbox ({row.app_id})")
    started = time.monotonic()
    words = ["install", str(installer), "--id", row.app_id, "--name", row.name, "--timeout", str(int(install_timeout))]
    if interactive:
        words.append("--interactive")
    code, doc = winapp.run(words, timeout=install_timeout + 60)
    timed("install", started)
    row.installed = code == 0
    if not row.installed:
        row.notes.append(f"Installation failed: {error_text(doc)}")
        _remove(winapp, row, keep)
        return row
    application = doc.get("application") if isinstance(doc.get("application"), dict) else {}
    if not application.get("launch"):
        candidates = application.get("launch_candidates") or []
        row.notes.append("No program to start was found" + (f" (candidates: {', '.join(map(clean, candidates[:5]))})"
                                                              if candidates else ""))
    code, status = winapp.run(["status", row.app_id])
    prefix = ((status.get("paths") or {}).get("prefix") if isinstance(status.get("paths"), dict) else "") or ""
    if prefix and os.path.isdir(prefix):
        row.kernel_drivers = kernel_drivers(prefix)
        if row.kernel_drivers:
            row.notes.append("The installer brought kernel drivers, which Wine cannot load: "
                             + ", ".join(row.kernel_drivers[:5]))

    say(f"{row.name}: starting it on a private desktop and waiting for a window (up to {int(wait)} s)")
    desktop = desktop_factory()
    started = time.monotonic()
    process = None
    try:
        desktop.start()
        process = winapp.start(["launch", row.app_id, "--quiet", "--timeout", str(int(wait + 60))],
                               desktop.environ(winapp.environ))
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            windows = desktop.windows()
            if windows:
                row.window = True
                row.window_titles = [clean(w.get("title") or w.get("app_id") or "untitled", 120) for w in windows][:5]
                time.sleep(3)                           # let the window draw itself
                shot = out / f"{re.sub(r'[^A-Za-z0-9._-]+', '-', row.name)}-{row.sha256[:8]}.png"
                if desktop.screenshot(str(shot)):
                    row.screenshot = shot.name
                break
            if process.poll() is not None:
                break
            time.sleep(0.5)
        row.started = row.window or process.poll() is None or process.returncode == 0
        if process.poll() is not None and not row.window:
            row.notes.append(f"The program ended (exit code {process.returncode}) without showing a window.")
        elif not row.window:
            row.notes.append(f"No window appeared within {int(wait)} seconds.")
    except ReportError as exc:
        row.notes.append(str(exc))
    finally:
        timed("launch", started)
        winapp.run(["stop", row.app_id], timeout=60)
        if process is not None:
            _end(process)
        desktop.stop()
    _remove(winapp, row, keep)
    return row


def _end(process: subprocess.Popen) -> None:
    """Wait for the launch to end after `boswas-winapp stop`; end its process group if it does not."""
    for number, wait in ((None, 10), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        if number is not None:
            try:
                os.killpg(process.pid, number)
            except (ProcessLookupError, PermissionError):
                pass
        try:
            process.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


def _remove(winapp: WinApp, row: Row, keep: bool) -> None:
    if keep:
        row.notes.append(f"Kept installed as {row.app_id}.")
        return
    code, doc = winapp.run(["remove", row.app_id], timeout=300)
    if code != 0 and row.installed:
        row.notes.append(f"Removing the test sandbox failed: {error_text(doc)}")


# --- the report ------------------------------------------------------------------------------------------------

def load_rows(out: Path) -> list[dict]:
    path = out / REPORT_JSON
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = document.get("rows") if isinstance(document, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def write_report(out: Path, rows: list[dict], about: dict) -> None:
    document = {"format": "boswas-compat-report/1", "about": about, "rows": rows}
    _atomic(out / REPORT_JSON, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    _atomic(out / REPORT_HTML, render_html(rows, about))


def _atomic(path: Path, text: str) -> None:
    create_exclusive(path, text.encode("utf-8"))


def create_exclusive(path: Path, data: bytes) -> None:
    """Write ``path`` (0644) through a new file of a random name, created with O_EXCL and O_NOFOLLOW, then
    renamed over ``path``: a link at either name is never followed (rename replaces the link itself)."""
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def render_html(rows: list[dict], about: dict) -> str:
    """A self-contained page: no script, no remote resource; every value escaped."""
    e = html.escape
    head = ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<title>Windows application compatibility report</title>"
            "<style>body{font-family:Inter,system-ui,sans-serif;margin:24px}table{border-collapse:collapse;width:100%}"
            "th,td{border-bottom:1px solid;padding:8px;text-align:left;vertical-align:top}"
            "img{max-width:320px;border:1px solid}.yes{font-weight:600}</style></head><body>")
    parts = [head, "<h1>Windows application compatibility report</h1>",
             f"<p>{e(str(about.get('system', '')))} &middot; {e(str(about.get('wine', '')))} &middot; "
             f"updated {e(str(about.get('updated', '')))}</p>",
             "<table><tr><th>Application</th><th>Result</th><th>Installed</th><th>Starts</th><th>Window</th>"
             "<th>Screenshot</th><th>Notes</th></tr>"]
    for row in rows:
        verdict = Row(**{k: v for k, v in row.items() if k in Row.__dataclass_fields__}).verdict
        shot = (f"<a href=\"{e(row['screenshot'])}\"><img src=\"{e(row['screenshot'])}\" alt=\"Screenshot of "
                f"{e(row.get('name', ''))}\"></a>") if row.get("screenshot") else ""
        notes = "<br>".join(e(str(n)) for n in row.get("notes", []))
        titles = ", ".join(e(str(t)) for t in row.get("window_titles", []))
        parts.append(
            f"<tr><td><b>{e(row.get('name', ''))}</b><br><small>{e(row.get('installer', ''))}<br>"
            f"{e(row.get('kind', ''))} {e(row.get('architecture', ''))}<br>SHA-256 {e(row.get('sha256', '')[:16])}…"
            f"<br>{e(row.get('tested_at', ''))}</small></td><td>{e(verdict)}</td>"
            f"<td class=\"yes\">{'yes' if row.get('installed') else 'no'}</td>"
            f"<td class=\"yes\">{'yes' if row.get('started') else 'no'}</td>"
            f"<td class=\"yes\">{'yes' if row.get('window') else 'no'}{('<br><small>' + titles + '</small>') if titles else ''}"
            f"</td><td>{shot}</td><td>{notes}</td></tr>")
    parts.append("</table><h2>What Wine cannot run</h2><p>Kernel-mode drivers (.sys), Windows services that need the "
                 "Windows kernel, anti-cheat and DRM systems that refuse Wine, and hardware makers' Windows-only "
                 "drivers. Microsoft 365 and Teams are used on the web instead (Control Center &gt; Apps &gt; Web "
                 "apps).</p></body></html>\n")
    return "".join(parts)


def about_system(winapp: WinApp) -> dict:
    code, runtime = winapp.run(["runtime"], timeout=60)
    wine = (runtime.get("wine") or {}) if isinstance(runtime.get("wine"), dict) else {}
    system = ""
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if line.startswith("PRETTY_NAME="):
                system = clean(line.split("=", 1)[1].strip('"'), 80)
    except OSError:
        pass
    return {"system": system or "unknown system", "wine": f"Wine {clean(wine.get('version') or 'unknown', 40)}",
            "updated": dt.datetime.now().isoformat(timespec="seconds")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="boswas-compat-report",
        description="Install each Windows installer into a fresh sandbox, start it on a private desktop, wait for "
                    "a window, take a screenshot, and write report.json and report.html.")
    parser.add_argument("installers", nargs="*", help="installer files (.exe, .msi)")
    parser.add_argument("--list", help="a text file with one installer per line (optionally: path<TAB>name)")
    parser.add_argument("--out", default="compat-report", help="the folder of the report (default: compat-report)")
    parser.add_argument("--name", help="the application's name (one installer only)")
    parser.add_argument("--wait", type=float, default=WAIT_WINDOW, help="seconds to wait for a window (default 90)")
    parser.add_argument("--install-timeout", type=float, default=INSTALL_TIMEOUT,
                        help="seconds an installer may take (default 1800)")
    parser.add_argument("--interactive", action="store_true", help="show the installers' own dialogs")
    parser.add_argument("--keep", action="store_true", help="keep the applications installed after the test")
    parser.add_argument("--json", action="store_true", help="print the rows of this run as JSON")
    args = parser.parse_args(argv)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        sys.stderr.write("boswas-compat-report: run it as the desktop user, never as root\n")
        return 4
    jobs: list[tuple[str, str | None]] = [(path, args.name if len(args.installers) == 1 else None)
                                         for path in args.installers]
    if args.list:
        try:
            for line in Path(args.list).read_text(encoding="utf-8").splitlines()[:200]:
                if line.strip() and not line.lstrip().startswith("#"):
                    path, _tab, name = line.partition("\t")
                    jobs.append((path.strip(), name.strip() or None))
        except OSError as exc:
            sys.stderr.write(f"boswas-compat-report: {args.list}: {exc.strerror or exc}\n")
            return 2
    if not jobs:
        parser.print_usage(sys.stderr)
        return 2
    out = Path(args.out).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    winapp = WinApp()
    rows = load_rows(out)
    done: list[dict] = []
    status = 0
    for path, name in jobs:
        try:
            row = asdict(test_installer(check_installer(path), out, winapp, name=name, wait=args.wait,
                                        interactive=args.interactive, keep=args.keep,
                                        desktop_factory=lambda: PrivateDesktop(),
                                        install_timeout=args.install_timeout,
                                        say=lambda text: sys.stderr.write(text + "\n")))
        except ReportError as exc:
            sys.stderr.write(f"boswas-compat-report: {exc}\n")
            status = 1
            continue
        rows = [r for r in rows if r.get("sha256") != row["sha256"]] + [row]
        done.append(row)
        write_report(out, rows, about_system(winapp))
        sys.stderr.write(f"{row['name']}: {Row(**row).verdict}\n")
    if args.json:
        sys.stdout.write(json.dumps(done, indent=2) + "\n")
    sys.stderr.write(f"Report: {out / REPORT_HTML}\n")
    return status
