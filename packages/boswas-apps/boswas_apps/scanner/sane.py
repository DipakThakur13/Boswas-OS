"""Scanners through SANE's scanimage (standard library only): the list, a scanner's choices, a scan.

    scanimage -f FORMAT                  the scanners (device, vendor, model, type per line)
    scanimage -d DEVICE -A               the device's options; read here: --source, --mode, --resolution
    scanimage -d DEVICE --format=png -p --mode M --resolution R [--source S] -o FILE
    scanimage -d DEVICE --format=png -p ... --batch=DIR/page-%04d.png    every sheet of the feeder

Every argument list is fixed; a value of a choice (source, mode) is only ever
one the device itself listed, the resolution one it accepts, the device name
one scanimage listed, and output goes to a private folder this program made
(mode 0700). scanimage runs without a shell, in its own process group, with
stdin from /dev/null; it is stopped (SIGTERM, then SIGKILL) when the user
cancels. What scanimage prints is parsed with limits and never shown
unfiltered.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field

SCANIMAGE = "/usr/bin/scanimage"
LIST_FORMAT = "%d\t%v\t%m\t%t%n"
LIST_TIMEOUT = 40.0
OPTIONS_TIMEOUT = 40.0
SCAN_TIMEOUT = 15 * 60.0
MAX_OUTPUT = 1024 * 1024
MAX_SCANNERS = 64
MAX_CHOICES = 64
MAX_PAGES = 500
DEVICE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@%=+,;\[\] ()-]{0,254}$")
CHOICE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.,()/+-]{0,63}$")
RESOLUTION_LIMITS = (50, 1200)          # what this program offers, whatever the device can
PREVIEW_RESOLUTION = 75
FEEDER_WORDS = ("adf", "feeder", "automatic document", "duplex")
_OPTION_LINE = re.compile(r"^\s+--(source|mode|resolution)(?:\[=\(.*?\)\])?\s+(\S.*?)\s+\[([^\]]*)\]\s*$")
_PROGRESS = re.compile(r"Progress:\s*([0-9]{1,3}(?:\.[0-9]+)?)%")


class ScanError(Exception):
    """A message for the user."""


def clean(value: object, limit: int = 120) -> str:
    text = "".join(ch if ch.isprintable() else " " for ch in str(value))
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


@dataclass(frozen=True)
class Scanner:
    device: str
    vendor: str
    model: str
    kind: str

    @property
    def title(self) -> str:
        if not self.vendor or self.model.casefold().startswith(self.vendor.casefold()):
            return self.model or self.device
        return clean(f"{self.vendor} {self.model}")


def valid_device(device: object) -> bool:
    return isinstance(device, str) and bool(DEVICE_RE.fullmatch(device)) and not device.startswith("-")


def parse_scanners(text: str) -> list[Scanner]:
    found: list[Scanner] = []
    seen: set[str] = set()
    for line in (text or "").splitlines()[:MAX_SCANNERS * 2]:
        fields = line.split("\t")
        if len(fields) != 4 or not valid_device(fields[0]) or fields[0] in seen:
            continue
        seen.add(fields[0])
        found.append(Scanner(fields[0], clean(fields[1], 60), clean(fields[2], 100), clean(fields[3], 60)))
        if len(found) >= MAX_SCANNERS:
            break
    return found


@dataclass(frozen=True)
class Options:
    """What one scanner offers: its sources, colour modes and resolutions, with the defaults it reports."""
    sources: tuple[str, ...] = ()
    modes: tuple[str, ...] = ()
    resolutions: tuple[int, ...] = ()                 # a list the device gave, or steps picked from its range
    resolution_range: tuple[int, int] | None = None   # (low, high) when the device takes any value in a range
    default_source: str = ""
    default_mode: str = ""
    default_resolution: int = 0

    def accepts_resolution(self, value: int) -> bool:
        if not RESOLUTION_LIMITS[0] <= value <= RESOLUTION_LIMITS[1]:
            return False
        if self.resolution_range is not None:
            return self.resolution_range[0] <= value <= self.resolution_range[1]
        return value in self.resolutions

    def feeder_sources(self) -> tuple[str, ...]:
        return tuple(s for s in self.sources if any(word in s.casefold() for word in FEEDER_WORDS))


COMMON_RESOLUTIONS = (75, 100, 150, 200, 300, 600, 1200)


def _choices(text: str) -> tuple[str, ...]:
    values = []
    for value in text.split("|")[:MAX_CHOICES]:
        value = value.strip()
        if CHOICE_RE.fullmatch(value) and value not in values:
            values.append(value)
    return tuple(values)


def parse_options(text: str) -> Options:
    """The --source, --mode and --resolution lines of `scanimage -A` (other options are not offered)."""
    sources: tuple[str, ...] = ()
    modes: tuple[str, ...] = ()
    resolutions: tuple[int, ...] = ()
    span: tuple[int, int] | None = None
    defaults = {"source": "", "mode": "", "resolution": ""}
    for line in (text or "").splitlines()[:4000]:
        match = _OPTION_LINE.match(line)
        if match is None:
            continue
        name, values, default = match.groups()
        if "[inactive]" in line:
            continue
        if name == "resolution":
            ranged = re.fullmatch(r"([0-9]{1,5})\.\.([0-9]{1,5})dpi(?: \(in steps of [0-9]{1,5}\))?", values)
            if ranged:
                low, high = int(ranged.group(1)), int(ranged.group(2))
                if low <= high:
                    span = (low, high)
                    resolutions = tuple(r for r in COMMON_RESOLUTIONS if low <= r <= high
                                        and RESOLUTION_LIMITS[0] <= r <= RESOLUTION_LIMITS[1])
            else:
                listed = []
                for value in values.removesuffix("dpi").split("|")[:MAX_CHOICES]:
                    value = value.strip().removesuffix("dpi")
                    if value.isdigit() and RESOLUTION_LIMITS[0] <= int(value) <= RESOLUTION_LIMITS[1]:
                        listed.append(int(value))
                resolutions = tuple(sorted(set(listed)))
        elif name == "source":
            sources = _choices(values)
        else:
            modes = _choices(values)
        defaults[name] = default.strip()
    default_resolution = int(defaults["resolution"]) if defaults["resolution"].isdigit() else 0
    if resolutions and default_resolution not in resolutions:
        default_resolution = 300 if 300 in resolutions else resolutions[len(resolutions) // 2]
    return Options(sources, modes, resolutions, span,
                   defaults["source"] if defaults["source"] in sources else (sources[0] if sources else ""),
                   defaults["mode"] if defaults["mode"] in modes else (modes[0] if modes else ""),
                   default_resolution)


def mode_label(mode: str) -> str:
    """A device's colour mode in plain words."""
    lowered = mode.casefold()
    if lowered in ("color", "colour", "24bit color") or "color" in lowered:
        return "Colour"
    if lowered in ("gray", "grey", "grayscale") or "gray" in lowered or "grey" in lowered:
        return "Greyscale"
    if lowered in ("lineart", "binary", "black & white", "halftone") or "line" in lowered:
        return "Black and white"
    return mode


def source_label(source: str) -> str:
    lowered = source.casefold()
    if "duplex" in lowered:
        return "Feeder (both sides)"
    if any(word in lowered for word in FEEDER_WORDS):
        return "Feeder"
    if "flatbed" in lowered or "platen" in lowered:
        return "Flatbed"
    return source


# --- argument lists ------------------------------------------------------------------------------------------

def list_argv() -> list[str]:
    return [SCANIMAGE, "-f", LIST_FORMAT]


def options_argv(device: str) -> list[str]:
    if not valid_device(device):
        raise ScanError("That scanner cannot be used.")
    return [SCANIMAGE, "-d", device, "-A"]


@dataclass(frozen=True)
class Request:
    device: str
    source: str = ""
    mode: str = ""
    resolution: int = 300
    preview: bool = False


def preview_resolution(options: Options) -> int:
    """A quick, coarse resolution for the preview: 75 dpi, or the nearest the device offers above it."""
    if options.resolution_range is not None:
        return min(max(PREVIEW_RESOLUTION, options.resolution_range[0], RESOLUTION_LIMITS[0]),
                   options.resolution_range[1])
    above = [r for r in options.resolutions if r >= PREVIEW_RESOLUTION]
    return min(above) if above else (max(options.resolutions) if options.resolutions else PREVIEW_RESOLUTION)


def scan_argv(request: Request, options: Options, target: str, batch: bool = False) -> list[str]:
    """The argument list of one scan (one page to ``target``, or every sheet of the feeder into the folder
    ``target`` with batch=True), after checking every value against what the device offered."""
    if not valid_device(request.device):
        raise ScanError("That scanner cannot be used.")
    if not os.path.isabs(target) or "\n" in target or "\0" in target:
        raise ScanError("The scan has no place to go.")
    command = [SCANIMAGE, "-d", request.device, "--format=png", "-p"]
    if request.mode:
        if request.mode not in options.modes:
            raise ScanError(f"This scanner has no colour mode {request.mode!r}.")
        command += ["--mode", request.mode]
    resolution = preview_resolution(options) if request.preview else request.resolution
    if options.resolutions or options.resolution_range:
        if not options.accepts_resolution(resolution):
            raise ScanError(f"This scanner does not scan at {resolution} dpi.")
        command += ["--resolution", str(resolution)]
    if request.source:
        if request.source not in options.sources:
            raise ScanError(f"This scanner has no source {request.source!r}.")
        command += ["--source", request.source]
    if batch:
        command.append(f"--batch={os.path.join(target, 'page-%04d.png')}")
    else:
        command += ["-o", target]
    return command


# --- running scanimage ---------------------------------------------------------------------------------------

def _environ(environ=None) -> dict:
    env = dict(os.environ if environ is None else environ)
    env["LC_ALL"] = "C"
    env.pop("LANGUAGE", None)
    return env


def run_query(command: list[str], timeout: float, environ=None) -> str:
    """Run a query of scanimage (the list, the options) and return what it printed; ScanError on failure."""
    if not command or command[0] != SCANIMAGE or not os.access(SCANIMAGE, os.X_OK):
        raise ScanError("Scanning support (the package sane-utils) is not installed.")
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                                env=_environ(environ), check=False, close_fds=True)
    except subprocess.TimeoutExpired:
        raise ScanError("The scanner did not answer in time.") from None
    except OSError as exc:
        raise ScanError(f"scanimage could not be started ({exc.strerror or exc}).") from None
    output = result.stdout[:MAX_OUTPUT].decode("utf-8", errors="replace")
    if result.returncode != 0:
        detail = clean(result.stderr[:MAX_OUTPUT].decode("utf-8", errors="replace"), 300)
        raise ScanError(friendly(detail) or f"scanimage ended with exit code {result.returncode}.")
    if command[-1] == "-A":
        output += "\n" + result.stderr[:MAX_OUTPUT].decode("utf-8", errors="replace")
    return output


def friendly(detail: str) -> str:
    """What scanimage said, in words people use."""
    lowered = detail.casefold()
    if "document feeder out of documents" in lowered or "no more documents" in lowered:
        return "The document feeder is empty. Put the pages in the feeder and scan again."
    if "device busy" in lowered:
        return "The scanner is busy. Wait until it is free, then scan again."
    if "invalid argument" in lowered and "open" in lowered:
        return "The scanner cannot be opened. Check that it is switched on and connected."
    if "jammed" in lowered:
        return "Paper is jammed in the scanner."
    if "cover open" in lowered:
        return "The scanner's cover is open."
    return detail


@dataclass
class Job:
    """One scan running in its own process: progress (0..100), cancel(), wait()."""
    command: list[str]
    environ: dict | None = None
    progress: float = 0.0
    cancelled: bool = False
    _proc: subprocess.Popen | None = field(default=None, repr=False)
    _errors: list[str] = field(default_factory=list, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def start(self) -> None:
        if not self.command or self.command[0] != SCANIMAGE or not os.access(SCANIMAGE, os.X_OK):
            raise ScanError("Scanning support (the package sane-utils) is not installed.")
        try:
            self._proc = subprocess.Popen(self.command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.PIPE, env=_environ(self.environ), close_fds=True,
                                          start_new_session=True)
        except OSError as exc:
            raise ScanError(f"scanimage could not be started ({exc.strerror or exc}).") from None

    def wait(self, timeout: float = SCAN_TIMEOUT) -> int:
        """Read the progress until scanimage ends (blocking: on a worker thread); returns its exit code."""
        proc = self._proc
        if proc is None:
            raise ScanError("The scan did not start.")
        deadline = time.monotonic() + timeout
        buffer = b""
        while True:
            chunk = proc.stderr.read1(4096) if hasattr(proc.stderr, "read1") else proc.stderr.read(4096)
            if not chunk:
                break
            buffer = (buffer + chunk)[-65536:]
            *lines, buffer = re.split(rb"[\r\n]", buffer)
            for raw in lines:
                self._line(raw.decode("utf-8", errors="replace"))
            if time.monotonic() > deadline:
                self.cancel()
                break
        if buffer:
            self._line(buffer.decode("utf-8", errors="replace"))
        try:
            code = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._signal(signal.SIGKILL)
            code = proc.wait()
        proc.stderr.close()
        return code

    def _line(self, line: str) -> None:
        match = _PROGRESS.search(line)
        if match:
            self.progress = min(100.0, float(match.group(1)))
        elif line.strip() and len(self._errors) < 20:
            self._errors.append(clean(line, 300))

    def error(self) -> str:
        """The last thing scanimage said that was not progress, in words people use."""
        lines = [line for line in self._errors if not line.startswith(("Scanning", "scanimage: rounded"))]
        return friendly(lines[-1]) if lines else ""

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
        self._signal(signal.SIGTERM)

        def kill_later() -> None:
            time.sleep(5)
            self._signal(signal.SIGKILL)

        threading.Thread(target=kill_later, daemon=True).start()

    def _signal(self, number: int) -> None:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, number)
            except (ProcessLookupError, PermissionError):
                pass


class WorkFolder:
    """A private folder for the pages scanned in this window (mode 0700), removed when the window closes."""

    def __init__(self, environ=None) -> None:
        environ = os.environ if environ is None else environ
        runtime = environ.get("XDG_RUNTIME_DIR") or ""
        base = runtime if runtime.startswith("/") and os.path.isdir(runtime) else None
        self.path = tempfile.mkdtemp(prefix="boswas-scanner-", dir=base)
        os.chmod(self.path, 0o700)

    def new_file(self) -> str:
        return os.path.join(self.path, f"scan-{secrets.token_hex(6)}.png")

    def new_folder(self) -> str:
        folder = os.path.join(self.path, f"batch-{secrets.token_hex(6)}")
        os.mkdir(folder, 0o700)
        return folder

    def remove(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


def batch_pages(folder: str) -> list[str]:
    """The pages a feeder scan wrote, in order (page-0001.png, ...)."""
    try:
        names = sorted(n for n in os.listdir(folder) if re.fullmatch(r"page-[0-9]{4}\.png", n))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names[:MAX_PAGES] if os.path.getsize(os.path.join(folder, n)) > 0]


# --- where scans are saved -----------------------------------------------------------------------------------

def pictures_dir(home: str, user_dirs: str | None) -> str:
    """The Pictures folder of ``user-dirs.dirs`` (XDG_PICTURES_DIR), else home/Pictures."""
    for line in (user_dirs or "").splitlines():
        line = line.strip()
        if line.startswith("XDG_PICTURES_DIR="):
            value = line[len("XDG_PICTURES_DIR="):].strip().strip('"')
            path = os.path.join(home, value[len("$HOME/"):]) if value.startswith("$HOME/") else value
            if os.path.isabs(path) and os.path.normpath(path) != os.path.normpath(home) and ".." not in value:
                return path
    return os.path.join(home, "Pictures")


def default_folder(environ=None) -> str:
    """Scans in the Pictures folder, as Windows keeps them (Pictures/Scans)."""
    environ = os.environ if environ is None else environ
    home = environ.get("HOME") or os.path.expanduser("~")
    config = environ.get("XDG_CONFIG_HOME") or ""
    user_dirs_path = os.path.join(config if config.startswith("/") else os.path.join(home, ".config"),
                                  "user-dirs.dirs")
    try:
        with open(user_dirs_path, "rb") as handle:
            data = handle.read(64 * 1024 + 1)
        text = data.decode("utf-8") if len(data) <= 64 * 1024 else None
    except (OSError, UnicodeDecodeError):
        text = None
    return os.path.join(pictures_dir(home, text), "Scans")


def file_name(folder: str, stamp: str, extension: str, page: int | None = None) -> str:
    """A free name in ``folder``: "Scan 2026-12-06 101500.pdf", "... (2).pdf", or "... page 3.png"."""
    base = f"Scan {stamp}" + (f" page {page}" if page is not None else "")
    name, number = f"{base}.{extension}", 2
    while os.path.lexists(os.path.join(folder, name)) and number < 1000:
        name, number = f"{base} ({number}).{extension}", number + 1
    return os.path.join(folder, name)
