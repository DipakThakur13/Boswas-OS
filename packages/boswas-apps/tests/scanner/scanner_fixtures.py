"""A stand-in scanimage for the Scanner tests: two scanners, their options, pages as PNG files.

``install(directory)`` writes it as an executable script and returns its path. It records every argument
list in $FAKE_SCANIMAGE_LOG (one JSON list per line). $FAKE_SCANIMAGE_PAGES sets how many sheets the
feeder holds (default 3); $FAKE_SCANIMAGE_FAIL makes a scan fail with that message; $FAKE_SCANIMAGE_SLOW
makes a scan take that many seconds (for Cancel).
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

SCRIPT = r'''
import json, os, struct, sys, time, zlib
args = sys.argv[1:]
log = os.environ.get("FAKE_SCANIMAGE_LOG")
if log:
    with open(log, "a") as handle:
        handle.write(json.dumps(args) + "\n")

def png(width, height, shade):
    raw = b"".join(b"\x00" + bytes([shade, 255 - shade, (shade * 3) % 256]) * width for _ in range(height))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

if args[:1] == ["-f"]:
    sys.stdout.write("airscan:e0:Office MFP\tOffice\tMFP M426\teSCL network scanner\n"
                     "epson2:libusb:001:004\tEpson\tPerfection V39\tflatbed scanner\n")
    sys.exit(0)
if "-A" in args:
    device = args[args.index("-d") + 1]
    if device.startswith("airscan"):
        sys.stdout.write("All options specific to device `%s':\n  Standard:\n"
                         "    --resolution 75|150|300|600dpi [300]\n        Sets the resolution.\n"
                         "    --mode Color|Gray [Color]\n        Selects the scan mode.\n"
                         "    --source Flatbed|ADF|ADF Duplex [Flatbed]\n        Selects the source.\n" % device)
    else:
        sys.stdout.write("  Scan Mode:\n    --mode Lineart|Gray|Color [Lineart]\n"
                         "    --resolution 50..1200dpi (in steps of 1) [400]\n")
    sys.exit(0)
fail = os.environ.get("FAKE_SCANIMAGE_FAIL")
if fail:
    sys.stderr.write("scanimage: sane_start: %s\n" % fail)
    sys.exit(7)
resolution = int(args[args.index("--resolution") + 1]) if "--resolution" in args else 300
side = max(8, resolution // 10)
slow = float(os.environ.get("FAKE_SCANIMAGE_SLOW") or 0)
for step in range(0, 101, 25):
    sys.stderr.write("Progress: %d.0%%\r" % step)
    sys.stderr.flush()
    time.sleep(slow / 4)
batch = [a for a in args if a.startswith("--batch=")]
if batch:
    pattern = batch[0][len("--batch="):]
    for number in range(1, int(os.environ.get("FAKE_SCANIMAGE_PAGES") or 3) + 1):
        with open(pattern % number, "wb") as handle:
            handle.write(png(side, int(side * 1.4), 40 * number % 256))
    sys.stderr.write("scanimage: sane_start: Document feeder out of documents\n")
    sys.exit(0)
with open(args[args.index("-o") + 1], "wb") as handle:
    handle.write(png(side, int(side * 1.4), 90))
sys.exit(0)
'''


def install(directory: Path) -> str:
    path = Path(directory) / "scanimage"
    path.write_text(f"#!{sys.executable}\n" + SCRIPT, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def calls(log: Path) -> list[list[str]]:
    import json
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


def environ_for(directory: Path, **extra: str) -> dict:
    env = dict(os.environ)
    env.update({"HOME": str(directory / "home"), "FAKE_SCANIMAGE_LOG": str(directory / "calls.log")})
    env.update(extra)
    (directory / "home").mkdir(exist_ok=True)
    return env
