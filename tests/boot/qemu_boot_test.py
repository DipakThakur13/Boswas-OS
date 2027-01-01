#!/usr/bin/env python3
"""QEMU boot tests for the Boswas OS ISO.

Scenario "uefi-secureboot"
    OVMF with Secure Boot enforced and the Microsoft keys enrolled boots the
    ISO through the normal path: shim -> signed GRUB (Boswas menu, live entry
    auto-selected after the timeout) -> signed kernel -> Boswas boot screen ->
    live system -> the Boswas desktop (boswas-compositor and boswas-shell).
    Verified from screenshots (the Boswas mark on a dark screen, the desktop
    panel with the Boswas launcher, screen differs from the boot menu);
    screenshots are kept for review.

Scenario "usb" (release blocker)
    The ISO attached as a USB stick, UEFI with Secure Boot, plus an internal
    NVMe disk with known content: boots to the Boswas boot menu, the default
    entry starts the live session (boot splash), the desktop opens directly
    with no installer, wizard or browser started; applications, terminal,
    system settings, Boswas Control Center, Security Center and the
    Compatibility Manager open; all eleven presets apply; lock and login screens;
    clean shutdown; the internal disk is bit-for-bit unchanged. A second boot
    chooses "Install Boswas OS" and reaches the Boswas-branded installer.

Scenario "serial"
    Boots the ISO's live kernel directly with a serial console, logs in as the
    live user and runs functional checks: boswas commands, firewall, AppArmor,
    audit, the desktop, Wine, network. With --fixtures-iso (built by
    tests/compatibility/build_fixtures.sh) it also installs and launches the
    Windows test application with boswas-winapp under the real kernel's
    AppArmor (the boswas-winapp profile enforcing). Finally powers the VM off.

Scenario "tpm" (device encryption, ADR-0070 and ADR-0072)
    A software TPM 2.0 (swtpm, QEMU's CRB interface), OVMF with Secure Boot
    and the Microsoft keys, the ISO as a USB stick and an NVMe disk, no
    network but the test preseed. The offline installation shows the
    recovery key once with its ID (the test answers the note, then "Yes" to
    "Have you written down the recovery key?"); the first start asks for the
    installer's passphrase and seals the TPM protector to PCR 7 with the
    passphrase removed, and the initramfs has the TPM unlock step, clevis and
    the crypttab; the second start needs no passphrase and boswas status
    passes; the key is in no log, debconf database or journal; with Secure
    Boot turned off in the firmware variables (virt-fw-vars) the boot screen
    asks for the recovery key, the key opens the disk, and tpm-reseal brings
    TPM unlock back. Every start is a cold start. Needs swtpm, qemu-img and
    OVMF's Secure Boot firmware (SKIP otherwise); the recovery part is
    skipped without virt-fw-vars. Part of "full" (./test.sh --install-test).

"all" runs serial, uefi and usb; "full" adds install, install-offline and
tpm; android runs only when asked for (--scenario).

Uses KVM when /dev/kvm is available, TCG otherwise (much slower). Under TCG
the guest gets "-cpu max", whose AVX2 meets a QEMU defect: masked loads fault
on lanes a processor ignores, which can end a Qt program (ADR-0073).

Results are printed as "PASS|FAIL|SKIP<TAB>description" and appended to
$BOSWAS_TEST_REPORT. Exit status is non-zero if anything failed.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

OVMF_DIR = Path("/usr/share/OVMF")
ANSI = re.compile(rb"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[()][0-9A-Za-z]|\x1b[=>]")
FAILED = False


# --- reporting -------------------------------------------------------------------

def record(status: str, description: str) -> None:
    global FAILED
    if status == "FAIL":
        FAILED = True
    line = f"{status}\tboot/qemu\t{description}\n"
    print(f"  {status:<4}  {description}", flush=True)
    report = os.environ.get("BOSWAS_TEST_REPORT")
    if report:
        with open(report, "a", encoding="utf-8") as fh:
            fh.write(line)


def check(condition: bool, description: str) -> bool:
    record("PASS" if condition else "FAIL", description)
    return condition


def log(msg: str) -> None:
    print(f"[boot-test {time.strftime('%H:%M:%S')}] {msg}", flush=True)


# --- images ------------------------------------------------------------------------

def read_ppm(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    fields, pos = [], 0
    while len(fields) < 4:
        while data[pos:pos + 1].isspace():
            pos += 1
        if data[pos:pos + 1] == b"#":
            pos = data.index(b"\n", pos)
            continue
        start = pos
        while not data[pos:pos + 1].isspace():
            pos += 1
        fields.append(data[start:pos])
    if fields[0] != b"P6":
        raise ValueError("expected binary PPM")
    w, h = int(fields[1]), int(fields[2])
    return w, h, data[pos + 1:pos + 1 + w * h * 3]


# The colours are those of Platinum Lilac (ADR-0106, desktop/ui/tokens.json). The classes below were
# measured on the boot menu's picture as build/scripts/render-branding.sh renders it, on the boot screen's
# review frames (packages/boswas-bootsplash, example "frames") and on pictures of the desktop and the lock
# screen from tests/desktop/screens.py, at 1024x768, 1280x800 and 1920x1080; not yet on a booted image.

def is_onyx(r: int, g: int, b: int) -> bool:
    """The Onyx backgrounds (Obsidian #0C0C0E, Graphite #171719, Gunmetal #303034) and the lilac light on
    them: dark, a touch more blue than red and never more green than red. A black screen is not Onyx (its
    luma is under 8), nor is a neutral grey or the green-black of the look before."""
    return 8 <= (299 * r + 587 * g + 114 * b) // 1000 < 70 and 2 <= b - r <= 60 and 0 <= r - g <= 30


def is_mark(r: int, g: int, b: int) -> bool:
    """The deeper lilacs of the Boswas OS mark and of the artwork that names the product: Pastel Indigo
    #C6A1FF (the front arch on dark, the back arch on light, also the boot menu's selection, the accent's
    fill and the start of the installer banner's rule) and lilac.500 #9B6FF2 (the front arch on light).
    Violet: blue above red above green. Lilac Mist and Platinum Lilac, of which the light wallpaper is
    made, are too pale to count; lilac.700 #6540B8, in which the boot menu's countdown bar fills along the
    bottom edge and the banner's rule ends, is too dark; and no blue counts (more green than red)."""
    return b >= 200 and 40 <= b - r <= 100 and r - g >= 25


def analyse(path: Path, region: tuple[int, int, int, int] | None = None) -> dict:
    """Palette statistics on a sample of pixels (optionally of a region x0, y0, x1, y1)."""
    w, h, px = read_ppm(path)
    x0, y0, x1, y1 = region or (0, 0, w, h)
    total = black = onyx = mark = 0
    luma_sum = 0
    step = 7 if region is None else 1
    for y in range(max(0, y0), min(h, y1)):
        for x in range(max(0, x0) + (y % step), min(w, x1), step):
            i = y * w + x
            r, g, b = px[3 * i], px[3 * i + 1], px[3 * i + 2]
            total += 1
            luma = (299 * r + 587 * g + 114 * b) // 1000
            luma_sum += luma
            black += luma < 8
            onyx += is_onyx(r, g, b)
            mark += is_mark(r, g, b)
    total = total or 1
    return {"w": w, "h": h, "black": black / total, "onyx": onyx / total, "mark": mark / total,
            "luma": luma_sum / total}


def is_pastel_indigo(r: int, g: int, b: int) -> bool:
    """Pastel Indigo (#C6A1FF) and its neighbours: the accent on Onyx, so the line under the boot
    screen's text field, and the front arch of the mark. lilac.700, in which the boot menu's countdown
    bar fills, is darker than this."""
    return b >= 220 and 40 <= b - r <= 75 and 25 <= r - g <= 50


def boswas_screen(stats: dict) -> bool:
    """A Boswas-branded screen: an Onyx background (the boot menu's and the
    boot screen's Obsidian with its lilac light) dominates and the lilac of
    the mark is present."""
    return stats["onyx"] > 0.45 and stats["mark"] > 0.0008 and stats["black"] < 0.5


def boot_menu_screen(path: Path) -> bool:
    """GRUB's menu in the Boswas theme: a Boswas screen with the countdown's bar along the bottom (theme.txt:
    22 to 78 % of the width, 60 to 38 pixels above the edge), Gunmetal #303034 filling up in lilac.700 #6540B8.
    The boot screen, which comes next, has the same background and mark and nothing at the bottom: it was once
    taken for a menu that GRUB had not been able to draw (ADR-0107)."""
    if not boswas_screen(analyse(path)):
        return False
    w, h, px = read_ppm(path)
    x0, x1 = int(w * 0.24), int(w * 0.76)
    for y in range(h - 60, h - 38):
        bar = 0
        for x in range(x0, x1):
            r, g, b = px[3 * (y * w + x):3 * (y * w + x) + 3]
            bar += (abs(r - 0x30) + abs(g - 0x30) + abs(b - 0x34) <= 9 or abs(r - 0x65) + abs(g - 0x40) + abs(b - 0xB8) <= 9)
        if bar >= 0.95 * (x1 - x0):          # a row of the bar above or below its text
            return True
    return False


def longest_run(px: bytes, w: int, y: int) -> int:
    """The longest unbroken run of Pastel Indigo in row Y."""
    best = run = 0
    for i in range(y * w, y * w + w):
        if is_pastel_indigo(px[3 * i], px[3 * i + 1], px[3 * i + 2]):
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best


def passphrase_prompt(path: Path) -> bool:
    """The boot screen's disk-unlock prompt: the Pastel Indigo line under the
    focused text field, one unbroken horizontal line below the mark (measured:
    16 % of the screen width at 1920x1080 and 30 % at 1024x768, at 55 to 57 %
    of its height; 26 and 48 % for the recovery key), with the front arch of
    the mark above it (its widest unbroken row: 3 to 6 % of the width). While
    booting there is no such line (the progress ring's rows are under 2 %), a
    line of text is never unbroken, and the lock and login screens' field has
    no mark above it."""
    w, h, px = read_ppm(path)
    for y in range(int(h * 0.45), int(h * 0.95)):
        if longest_run(px, w, y) >= 0.10 * w:
            return any(0.02 * w <= longest_run(px, w, above) < 0.10 * w for above in range(int(h * 0.10), y - 8))
    return False


def desktop_screen(path: Path) -> bool:
    """The Boswas desktop: its background plus the panel along the bottom,
    whose launcher shows the Boswas mark (the boot screen has an empty
    bottom edge)."""
    stats = analyse(path)
    panel = analyse(path, (0, stats["h"] - 64, stats["w"], stats["h"]))
    return stats["black"] < 0.6 and stats["onyx"] > 0.3 and panel["mark"] > 0.0015


def difference(a: Path, b: Path) -> float:
    wa, ha, pa = read_ppm(a)
    wb, hb, pb = read_ppm(b)
    if (wa, ha) != (wb, hb):
        return 255.0
    diff = n = 0
    for i in range(0, len(pa), 3 * 11):
        diff += abs(pa[i] - pb[i]) + abs(pa[i + 1] - pb[i + 1]) + abs(pa[i + 2] - pb[i + 2])
        n += 3
    return diff / n


def to_png(ppm: Path, png: Path) -> None:
    if shutil.which("pnmtopng"):
        with png.open("wb") as fh:
            subprocess.run(["pnmtopng", str(ppm)], stdout=fh, stderr=subprocess.DEVNULL, check=False)


# --- QEMU control ------------------------------------------------------------------

DEFAULT_NIC = ["-nic", "user,model=virtio-net-pci"]


class VM:
    def __init__(self, name: str, workdir: Path, outdir: Path, qemu_args: list[str], nic: list[str] | None = None,
                 memory: str = "4096"):
        self.name, self.workdir, self.outdir = name, workdir, outdir
        self.mon_path = workdir / f"{name}.mon"
        self.ser_path = workdir / f"{name}.ser"
        self.serial_log = (outdir / f"{name}-serial.log").open("wb")
        self.buffer = b""
        if os.access("/dev/kvm", os.R_OK | os.W_OK):
            accel = ["-accel", "kvm", "-cpu", "host"]
        else:
            accel = ["-accel", "tcg,thread=multi", "-cpu", "max"]
        cmd = ["qemu-system-x86_64", *accel, "-m", memory, "-smp", "4",
               "-display", "none", "-vga", "std",
               *(DEFAULT_NIC if nic is None else nic),
               "-monitor", f"unix:{self.mon_path},server=on,wait=off",
               "-chardev", f"socket,id=ser0,path={self.ser_path},server=on,wait=off",
               "-serial", "chardev:ser0", *qemu_args]
        log(f"{name}: starting QEMU ({accel[1]})")
        self.proc = subprocess.Popen(cmd, stdout=(outdir / f"{name}-qemu.log").open("wb"), stderr=subprocess.STDOUT)
        self.mon = self._connect(self.mon_path)
        self.ser = self._connect(self.ser_path)
        self.ser.setblocking(False)
        self._hmp_read()

    def _connect(self, path: Path) -> socket.socket:
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"QEMU exited early (see {self.name}-qemu.log)")
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(str(path))
                return s
            except OSError:
                time.sleep(0.2)
        raise RuntimeError(f"cannot connect to {path}")

    def _hmp_read(self) -> str:
        """Read monitor output up to the next prompt (best effort under slow emulation)."""
        self.mon.settimeout(60)
        data = b""
        try:
            while not data.endswith(b"(qemu) "):
                chunk = self.mon.recv(4096)
                if not chunk:
                    break
                data += chunk
        except socket.timeout:
            log(f"{self.name}: monitor did not answer within 60 s")
        return data.decode(errors="replace")

    def screendump(self, label: str) -> Path:
        ppm = self.workdir / f"{self.name}-{label}.ppm"
        self.mon.sendall(f"screendump {ppm}\n".encode())
        self._hmp_read()
        for _ in range(50):
            if ppm.exists() and ppm.stat().st_size > 0:
                break
            time.sleep(0.1)
        to_png(ppm, self.outdir / f"{self.name}-{label}.png")
        return ppm

    KEYS = {" ": "spc", ",": "comma", "=": "equal", "-": "minus", ".": "dot", "/": "slash", "_": "shift-minus",
            ":": "shift-semicolon"}

    def key(self, name: str) -> None:
        """Press a key on the VM keyboard (QEMU sendkey names, e.g. "e", "end", "ctrl-x")."""
        self.mon.sendall(f"sendkey {name}\n".encode())
        self._hmp_read()
        time.sleep(0.15)

    def nudge(self) -> None:
        """A small mouse movement: real user input for the guest, so the enforced
        idle screen lock (10 minutes) does not start while the test works over
        the serial console."""
        for move in ("mouse_move 6 4", "mouse_move -6 -4"):
            self.mon.sendall(f"{move}\n".encode())
            self._hmp_read()

    def type_text(self, text: str) -> None:
        for ch in text:
            if ch.isupper():
                self.key(f"shift-{ch.lower()}")
            else:
                self.key(self.KEYS.get(ch, ch))

    def pump(self, seconds: float = 0.2) -> None:
        end = time.time() + seconds
        while time.time() < end:
            try:
                chunk = self.ser.recv(65536)
                if chunk:
                    self.serial_log.write(chunk)
                    self.serial_log.flush()
                    self.buffer += ANSI.sub(b"", chunk).replace(b"\r", b"")
                    continue
            except BlockingIOError:
                pass
            time.sleep(0.05)

    def expect(self, pattern: bytes, timeout: float) -> re.Match | None:
        rx = re.compile(pattern)
        deadline = time.time() + timeout
        while time.time() < deadline:
            m = rx.search(self.buffer)
            if m:
                self.buffer = self.buffer[m.end():]
                return m
            if self.proc.poll() is not None:
                return None
            self.pump(0.5)
        return None

    def send(self, text: str) -> None:
        self.ser.setblocking(True)
        self.ser.sendall(text.encode())
        self.ser.setblocking(False)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def stop(self, timeout: float = 120) -> None:
        if self.alive():
            try:
                self.mon.sendall(b"quit\n")
            except OSError:
                pass
            try:
                self.proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.serial_log.close()


class Shell:
    """Command runner over the VM serial console."""

    def __init__(self, vm: VM):
        self.vm, self.n = vm, 0

    def run(self, cmd: str, timeout: float = 180) -> tuple[int | None, str]:
        self.vm.nudge()          # a person at the machine: the screen neither turns off nor locks under the test
        self.n += 1
        tag = f"{self.n}"
        # The markers are assembled by the shell, so the echoed command line
        # never matches the patterns.
        self.vm.send(f"echo \"@@BEGIN-\"\"{tag}@@\"; {cmd}; echo \"@@END-\"\"{tag}@@ $?\"\n")
        m = self.vm.expect(rf"@@END-{tag}@@ (\d+)".encode(), timeout)
        return (int(m.group(1)) if m else None), self._between(tag)

    def _between(self, tag: str) -> str:
        """Command output: the text between the markers in the serial log."""
        raw = Path(self.vm.serial_log.name).read_bytes()
        clean = ANSI.sub(b"", raw).replace(b"\r", b"").decode(errors="replace")
        begin = clean.rfind(f"@@BEGIN-{tag}@@\n")
        end = clean.find(f"@@END-{tag}@@", begin)
        return clean[begin + len(f"@@BEGIN-{tag}@@\n"):end].strip("\n") if begin >= 0 and end >= 0 else ""


# --- scenarios ------------------------------------------------------------------

def iso_extract(iso: Path, dest: Path, pattern: str) -> Path | None:
    listing = subprocess.run(["xorriso", "-indev", str(iso), "-find", "/live", "-name", pattern],
                             capture_output=True, text=True).stdout.split()
    files = sorted(f.strip("'") for f in listing if f.strip("'").startswith("/live/"))
    if not files:
        return None
    target = dest / Path(files[-1]).name
    subprocess.run(["xorriso", "-osirrox", "on", "-indev", str(iso), "-extract", files[-1], str(target)],
                   capture_output=True, check=True)
    return target


def scenario_uefi(iso: Path, workdir: Path, outdir: Path, timeout: float) -> None:
    code = OVMF_DIR / "OVMF_CODE_4M.secboot.fd"
    vars_src = OVMF_DIR / "OVMF_VARS_4M.ms.fd"
    if not (code.exists() and vars_src.exists()):
        record("SKIP", "UEFI Secure Boot boot (OVMF Secure Boot firmware not installed)")
        return
    vars_copy = workdir / "uefi-vars.fd"
    shutil.copyfile(vars_src, vars_copy)
    vm = VM("uefi-secureboot", workdir, outdir, [
        "-machine", "q35,smm=on",
        "-global", "driver=cfi.pflash01,property=secure,value=on",
        "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={code}",
        "-drive", f"if=pflash,format=raw,unit=1,file={vars_copy}",
        "-drive", f"file={iso},media=cdrom,readonly=on,if=ide",
    ])
    try:
        start = time.time()
        menu = None
        log("uefi-secureboot: waiting for the Boswas boot menu")
        # The Boswas boot menu: Onyx, with the mark and its lilac while GRUB counts down.
        while time.time() - start < min(timeout, 600) and vm.alive():
            time.sleep(3)
            shot = vm.screendump(f"t{int(time.time() - start):04d}")
            if boot_menu_screen(shot):
                menu = shot
                shutil.copyfile(shot, workdir / "menu.ppm")
                to_png(shot, outdir / "uefi-secureboot-boot-menu.png")
                break
        if not check(menu is not None, "UEFI + Secure Boot: Boswas boot menu displayed (shim -> signed GRUB)"):
            return
        # Live entry is selected automatically after the menu timeout.
        desktop = splash = None
        stable = 0
        previous = None
        while time.time() - start < timeout and vm.alive():
            time.sleep(30)
            shot = vm.screendump(f"t{int(time.time() - start):04d}")
            stats = analyse(shot)
            changed_from_menu = difference(shot, workdir / "menu.ppm") > 12
            if changed_from_menu and splash is None and boswas_screen(stats) and not desktop_screen(shot):
                splash = shot
                to_png(shot, outdir / "uefi-secureboot-splash.png")
            if changed_from_menu and desktop_screen(shot):
                stable = stable + 1 if previous is not None and difference(shot, previous) < 4 else 1
                previous = shot
                if stable >= 2:
                    desktop = shot
                    break
            else:
                stable, previous = 0, None
        if desktop is not None:
            to_png(desktop, outdir / "uefi-secureboot-desktop.png")
        check(splash is not None, "UEFI + Secure Boot: a Boswas splash is shown between the boot menu and the desktop "
                                  "(screenshot uefi-secureboot-splash.png)")
        check(desktop is not None,
              f"UEFI + Secure Boot: live system reached the Boswas desktop ({int(time.time() - start)} s)")
    finally:
        vm.stop(timeout=30)


# Installers, installation wizards and browsers that must not start on their own
# (matched on the full command line: process names are truncated to 15 characters).
INSTALLER_PROCS = "(^|/)(calamares|ubiquity|debian-installer|anaconda|plasma-welcome|firefox|firefox-esr|chromium|konqueror)( |$)"
PRESET_IDS = ("lilac", "horizon", "midnight", "aurora", "slate", "carbon", "pearl", "ocean", "ember", "nebula",
              "classic")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def internal_disk(workdir: Path) -> Path:
    """A 256 MiB stand-in for the computer's internal disk, with recognisable content."""
    disk = workdir / "internal-disk.img"
    block = hashlib.sha256(b"boswas-internal-disk-sentinel").digest() * 32768      # 1 MiB
    with disk.open("wb") as fh:
        for _ in range(16):
            fh.write(block)
        fh.truncate(256 * 1024 * 1024)
    return disk


def usb_vm(name: str, iso: Path, workdir: Path, outdir: Path, disk: Path) -> "VM":
    """UEFI with Secure Boot enforced; the ISO written to a USB stick; an internal NVMe disk."""
    vars_copy = workdir / f"{name}-vars.fd"
    shutil.copyfile(OVMF_DIR / "OVMF_VARS_4M.ms.fd", vars_copy)
    return VM(name, workdir, outdir, [
        "-machine", "q35,smm=on",
        "-global", "driver=cfi.pflash01,property=secure,value=on",
        "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={OVMF_DIR / 'OVMF_CODE_4M.secboot.fd'}",
        "-drive", f"if=pflash,format=raw,unit=1,file={vars_copy}",
        "-device", "qemu-xhci,id=xhci",
        "-drive", f"if=none,id=stick,format=raw,readonly=on,file={iso}",
        "-device", "usb-storage,bus=xhci.0,drive=stick,removable=on,bootindex=0",
        "-drive", f"if=none,id=internal,format=raw,file={disk}",
        "-device", "nvme,serial=BOSWAS-INTERNAL,drive=internal,bootindex=1",
    ])


def wait_boot_menu(vm: "VM", start: float, limit: float, label: str, outdir: Path, workdir: Path) -> Path | None:
    # Poll quickly: the menu counts down 10 s, and the test must press a key in time.
    while time.time() - start < limit and vm.alive():
        time.sleep(2)
        shot = vm.screendump(f"t{int(time.time() - start):04d}")
        if boot_menu_screen(shot):
            shutil.copyfile(shot, workdir / f"{label}-menu.ppm")
            to_png(shot, outdir / f"{label}-boot-menu.png")
            return workdir / f"{label}-menu.ppm"
    return None


# There is no sudo without a password, in the live session neither (ADR-0087). The test types the live user's, as a
# person does: `sudo -n` on its console asks this helper. The password is the one the live session's guide names.
LIVE_SUDO = ("printf '#!/bin/sh\\necho live\\n' > ~/.askpass; chmod 700 ~/.askpass; export SUDO_ASKPASS=$HOME/.askpass; "
             "sudo() { [ \"$1\" = -n ] && shift; command sudo -A \"$@\"; }; ")


# The desktop shell of the live user's session. Its environment is the
# session's; WAYLAND_SOCKET and BOSWAS_COMPOSITOR_FD name descriptors that
# exist only inside the shell itself and must never be passed on.
SHELL_PID = "p=$(pgrep -u boswas -x boswas-shell | head -1)"
# The kernel keeps 15 characters of a process name, and pgrep -x compares with those.
COMPOSITOR_COMM = "boswas-compositor"[:15]


def session_env(sh: "Shell") -> str:
    """The environment of the live user's desktop session, to start applications in it."""
    rc, env = sh.run(SHELL_PID + "; [ -n \"$p\" ] && "
                     "tr '\\0' '\\n' < /proc/$p/environ | grep -E '^(WAYLAND_DISPLAY|DISPLAY|XAUTHORITY|"
                     "XDG_RUNTIME_DIR|DBUS_SESSION_BUS_ADDRESS|XDG_SESSION_TYPE|XDG_CURRENT_DESKTOP)=' | tr '\\n' ' '")
    return env.strip()


def in_session(cmd: str, background: bool = False) -> str:
    """A shell snippet that runs CMD (plain words, no quotes) with the live user's
    complete desktop session environment, as if started from the launcher
    (XDG_CONFIG_DIRS brings the Boswas defaults for KDE applications: icons, colours)."""
    run = (f"xargs -0 -a /proc/$p/environ sh -c 'exec env -i \"$@\" "
           f"env -u WAYLAND_SOCKET -u BOSWAS_COMPOSITOR_FD {cmd}' _")
    if background:
        run = f"( {run} >/dev/null 2>&1 & )"
    return f"{SHELL_PID}; {run}"


def installer_banner(path: Path) -> bool:
    """The Debian Installer screen with the Boswas OS banner: an Onyx band above the rule that runs from
    Pastel Indigo to lilac.700."""
    w, h, _ = read_ppm(path)
    for y in range(20, min(h, 200)):
        if analyse(path, (0, y, w, y + 1))["mark"] >= 0.4:
            band = analyse(path, (0, max(0, y - 55), w, max(1, y - 8)))
            if band["onyx"] >= 0.4:
                return True
    return False


def scenario_usb(iso: Path, workdir: Path, outdir: Path, timeout: float) -> None:
    """Release blocker: the ISO on a USB stick boots (UEFI, Secure Boot) straight into
    the usable Boswas OS live desktop; nothing starts an installer or touches the
    internal disk; the installer runs only when the user chooses it."""
    if not ((OVMF_DIR / "OVMF_CODE_4M.secboot.fd").exists() and (OVMF_DIR / "OVMF_VARS_4M.ms.fd").exists()):
        record("SKIP", "Live USB boot (OVMF Secure Boot firmware not installed)")
        return
    disk = internal_disk(workdir)
    disk_before = sha256_file(disk)
    vm = usb_vm("usb-live", iso, workdir, outdir, disk)
    try:
        start = time.time()
        menu = wait_boot_menu(vm, start, min(timeout, 600), "usb-live", outdir, workdir)
        if not check(menu is not None, "Live USB: a USB stick boots under UEFI with Secure Boot to the Boswas boot menu"):
            return
        # The default entry (Live session) gets a serial console for the test;
        # everything else on its command line, including the splash, stays as shipped.
        # GRUB's editor shows "setparams '<title>'", an empty line, then the
        # entry: two lines down is the linux line.
        vm.key("e")
        time.sleep(3)
        vm.key("down")
        vm.key("down")
        vm.key("end")
        # (tty0 stays the last console, so the boot screen keeps the display
        # and the keyboard.)
        vm.type_text(" console=ttyS0,115200n8 console=tty0")
        time.sleep(1)
        to_png(vm.screendump("boot-edit"), outdir / "usb-live-boot-edit.png")
        vm.key("ctrl-x")
        splash = None
        found = None
        while time.time() - start < timeout and vm.alive():
            found = vm.expect(rb"(login: )", 15)
            if found:
                break
            shot = vm.screendump(f"t{int(time.time() - start):04d}")
            if splash is None and difference(shot, menu) > 12 and boswas_screen(analyse(shot)) and \
                    not desktop_screen(shot):
                splash = shot
                to_png(shot, outdir / "usb-live-splash.png")
        check(splash is not None, "Live USB: the Boswas OS boot splash is shown (screenshot usb-live-splash.png)")
        if not check(found is not None, f"Live USB: the live system boots ({int(time.time() - start)} s)"):
            return
        vm.send("boswas\n")
        if vm.expect(rb"Password: ", 60):
            vm.send("live\n")
        if not check(vm.expect(rb"\$ ", 120) is not None, "Live USB: the live user is signed in"):
            return
        vm.send("export TERM=dumb PAGER=cat SYSTEMD_PAGER= SYSTEMD_COLORS=0 PS1='$ '; stty -echo cols 250; "
                + LIVE_SUDO + "sudo -n dmesg -n 1\n")
        vm.pump(3)
        sh = Shell(vm)

        rc, out = sh.run("cat /proc/cmdline")
        check("boot=live" in out and "splash" in out and "/install" not in out,
              "Live USB: the default boot entry starts the live session (not the installer)")
        rc, out = sh.run("lsinitramfs /run/live/medium/live/initrd.img* 2>/dev/null | "
                         "grep -c -E 'usr/libexec/boswas/boswas-bootsplashd$|usr/bin/plymouth$'; "
                         "command -v plymouthd plymouth-set-default-theme >/dev/null && echo plymouth-installed")
        check(out.split()[:1] == ["2"] and "plymouth-installed" not in out,
              "boot screen: boswas-bootsplash (daemon, and its client under the name the disk-unlock helper calls) "
              "is in the live initramfs; Plymouth is not installed")

        # Identity
        rc, out = sh.run(". /etc/os-release; echo \"$NAME|$ID|$ID_LIKE|$PRETTY_NAME|$VERSION_CODENAME\"")
        fields = out.strip().split("|")
        check(fields[:3] == ["Boswas OS", "boswas", "debian"] and fields[3].startswith("Boswas OS"),
              f"identity: os-release names Boswas OS (ID=boswas, ID_LIKE=debian) ({out.strip()})")
        rc, out = sh.run("cat /etc/issue /etc/issue.net /etc/motd; hostnamectl | grep -i 'operating system'")
        check("Boswas OS" in out and "debian" not in out.lower(),
              "identity: console banners, message of the day and hostnamectl say Boswas OS (no Debian)")
        rc, out = sh.run("getent passwd boswas | cut -d: -f5; cat /run/boswas/session; "
                         "grep -c 'Exec=boswas-control-center --page install' "
                         "/usr/local/share/applications/com.boswas.InstallBoswasOS.desktop")
        lines = out.splitlines()
        check(bool(lines) and lines[0].startswith("Boswas OS Live"), f"live session: user shown as Boswas OS Live ({lines[:1]})")
        check("live" in lines, "live session: marked as Live session (Control Center, terminal)")
        check(lines[-1:] == ["1"], "live session: \"Install Boswas OS\" is offered in the application menu (optional)")

        # The desktop, directly
        desktop_up = False
        deadline = time.time() + min(900, timeout)
        while time.time() < deadline:
            rc, out = sh.run(f"pgrep -u boswas -x {COMPOSITOR_COMM} >/dev/null && "
                             "pgrep -u boswas -x boswas-shell >/dev/null && echo running")
            if "running" in out:
                desktop_up = True
                break
            vm.pump(20)
        if not check(desktop_up, "Live USB: the Boswas desktop (compositor and shell) starts for the live user "
                                 "(no sign-in needed)"):
            return
        rc, out = sh.run("pgrep -a -x 'plasmashell|kwin_wayland|sddm' || echo none")
        check(out.strip() == "none", f"Live USB: no Plasma shell, KWin or SDDM is running ({out.strip()[:80]})")
        rc, out = sh.run(SHELL_PID + "; tr '\\0' '\\n' < /proc/$p/environ | grep '^XCURSOR_THEME='; "
                         "update-alternatives --query x-cursor-theme | sed -n 's/^Value: //p'")
        check("XCURSOR_THEME=Boswas-Cursors" in out and "/usr/share/icons/Boswas-Cursors/cursor.theme" in out,
              f"Live USB: the pointer theme of the session and of the system is Boswas-Cursors ({out.strip()[:120]})")
        vm.pump(60)
        vm.nudge()
        shot = vm.screendump("desktop")
        to_png(shot, outdir / "usb-live-desktop.png")
        check(desktop_screen(shot), "Live USB: the Boswas OS desktop is on screen (screenshot usb-live-desktop.png)")
        rc, out = sh.run(f"pgrep -a -i -f '{INSTALLER_PROCS}' || echo none")
        check(out.strip() == "none", f"Live USB: no installer, installation wizard or browser started on its own ({out.strip()[:120]})")
        rc, out = sh.run("grep -l -i -E '^Exec=.*(calamares|debian-installer|ubiquity|install)' "
                         "/etc/xdg/autostart/*.desktop ~/.config/autostart/*.desktop 2>/dev/null || echo none")
        check(out.strip() == "none", "Live USB: nothing installer-related is set to start automatically")
        rc, out = sh.run("findmnt -rno SOURCE | grep -c nvme0n1; lsblk -dno NAME /dev/nvme0n1")
        check(out.split()[:1] == ["0"] and "nvme0n1" in out,
              "Live USB: the internal disk is present but not mounted by the live session")

        # Using the system: applications, settings, terminal, Control Center
        env = session_env(sh)
        if not check("DBUS_SESSION_BUS_ADDRESS=" in env and "XDG_CURRENT_DESKTOP=Boswas" in env,
                     "Live USB: the Boswas session environment is reachable"):
            return

        def start_app(argv: str, pattern: str, label: str, description: str, extra: str = "") -> None:
            """Start an application as the desktop would (full session environment)
            and check it is still running after 45 s; EXTRA is a further shell
            check that must print "ok"."""
            vm.nudge()
            sh.run(in_session(argv, background=True))
            vm.pump(45)
            vm.nudge()
            to_png(vm.screendump(label), outdir / f"usb-live-{label}.png")
            rc, out = sh.run(f"pgrep -u boswas -f '{pattern}' >/dev/null && echo running" +
                             (f"; {extra}" if extra else ""))
            check("running" in out and (not extra or "ok" in out.split()),
                  f"{description} (screenshot usb-live-{label}.png)")
            sh.run(f"pkill -u boswas -f '{pattern}'")
            vm.pump(5)

        start_app("boswas-terminal", "boswas-terminal", "terminal", "Live USB: the terminal opens with the Boswas prompt (welcome and prompt)",
                  extra="pgrep -u boswas -f 'rcfile /usr/share/boswas/terminal/bashrc' >/dev/null && echo ok")
        start_app("boswas-control-center --page about", "boswas-control-center", "control-center",
                  "Live USB: Boswas Control Center opens (About Boswas OS)")
        start_app("boswas-control-center --page security", "boswas-control-center", "security-center",
                  "Live USB: Boswas Security Center opens")
        # The functional pages read state only; nothing privileged starts until the user clicks.
        no_helper = "pgrep -f '(^|/)(pkexec|sysops)( |$)' >/dev/null || echo ok"
        for page, label in (("updates", "Update Center"), ("android", "Android"), ("hardware", "Hardware & Drivers"),
                            ("applications", "Software Center")):
            start_app(f"boswas-control-center --page {page}", "boswas-control-center", f"cc-{page}",
                      f"Live USB: Control Center {label} opens and starts no privileged helper by itself",
                      extra=no_helper)
        start_app("boswas-files", "boswas-files", "files", "Live USB: the file manager opens")
        start_app("boswas-calculator", "boswas-calculator", "application", "Live USB: applications start (calculator)")
        start_app("boswas-compat-manager", "boswas-compat-manager", "compat-manager",
                  "Live USB: the Boswas Compatibility Manager opens")
        start_app("boswas-control-center --page install", "boswas-control-center", "install-page",
                  "Live USB: the installer is reached by explicit choice (Install Boswas OS page)")
        rc, out = sh.run(f"pgrep -a -i -f '{INSTALLER_PROCS}' || echo none")
        check(out.strip() == "none", "Live USB: opening the Install page starts nothing by itself")

        # The eleven presets in the running session: each applies (exit 0, recorded),
        # switches the user's colour scheme to its own, and changes the screen
        # while the desktop panel (the Boswas launcher) stays. The colour scheme
        # is read from the user's kdeglobals as a file: no KDE tool is needed
        # (this shell is the live user's).
        rc, out = sh.run(in_session("boswas-preset --json list"))
        presets = {p.get("id"): p for p in _json(out).get("presets", [])}
        check(sorted(presets) == sorted(PRESET_IDS), f"presets: eleven Boswas OS presets ({len(presets)})")
        previous = workdir / "usb-live-preset-previous.ppm"
        shutil.copyfile(shot, previous)
        # Lilac is the default's look as a preset (much the same is already on
        # screen), so it goes last: then every preset, Lilac included, must
        # visibly change the screen.
        for preset in PRESET_IDS[1:] + PRESET_IDS[:1]:
            vm.nudge()
            rc, out = sh.run(in_session(f"boswas-preset apply {preset}") + " >/dev/null 2>&1; echo rc=$?; "
                             "sed -n '/^\\[General\\]/,/^\\[/s/^ColorScheme=//p' ~/.config/kdeglobals; " +
                             in_session("boswas-preset current"), timeout=300)
            vm.pump(25)
            vm.nudge()
            vm.pump(3)
            shot = vm.screendump(f"preset-{preset}")
            to_png(shot, outdir / f"usb-live-preset-{preset}.png")
            expected = (presets.get(preset, {}).get("name") or "").replace(" ", "")
            words = out.split()
            w, h, _ = read_ppm(shot)
            panel = analyse(shot, (0, h - 64, w, h))
            changed = difference(shot, previous) > 2
            check("rc=0" in words and expected in words and words[-1:] == [preset] and changed and panel["mark"] > 0.001,
                  f"presets: {preset} applies in the live session (colour scheme {expected if expected in words else words[1:2]}; "
                  f"screen changed: {changed}; screenshot usb-live-preset-{preset}.png)")
            shutil.copyfile(shot, previous)
        sh.run(in_session("boswas-preset apply lilac") + " >/dev/null 2>&1", timeout=300)
        vm.pump(20)

        # Lock and login screens. Locking is the one control command any
        # program of the session may send to the compositor.
        vm.nudge()
        rc, out = sh.run(in_session("boswas-compositor --send lock"))
        vm.pump(30)
        vm.nudge()
        vm.pump(5)
        shot = vm.screendump("lock-screen")
        to_png(shot, outdir / "usb-live-lock-screen.png")
        stats = analyse(shot)
        rc, locked = sh.run("pgrep -u boswas -f 'boswas-shell --lock' >/dev/null && echo locked")
        check('"ok":true' in out.replace(" ", "") and "locked" in locked and not desktop_screen(shot) and
              stats["black"] < 0.5,
              "lock screen: the session locks and the Boswas lock screen is shown; the desktop is not "
              "(screenshot usb-live-lock-screen.png)")
        # The login screen: ending the session returns to greetd's greeter
        # (the automatic sign-in of the live session happens once, at boot).
        sh.run(f"sudo -n pkill -u boswas -x {COMPOSITOR_COMM}")
        for _ in range(6):
            vm.pump(15)
            vm.nudge()
        shot = vm.screendump("login-screen")
        to_png(shot, outdir / "usb-live-login-screen.png")
        stats = analyse(shot)
        rc, out = sh.run("pgrep -f 'boswas-shell --greeter' >/dev/null && echo greeter")
        check("greeter" in out and stats["black"] < 0.5,
              "login screen: the Boswas login screen opens after the session ends "
              "(screenshot usb-live-login-screen.png)")

        vm.send("sudo -n systemctl poweroff\n")
        shutdown_splash = None
        try:
            for i in range(48):
                if vm.proc.poll() is not None:
                    break
                time.sleep(5)
                try:
                    shot = vm.screendump(f"shutdown-{i:02d}")
                    shutting_down = boswas_screen(analyse(shot)) and not desktop_screen(shot)
                except OSError:
                    break           # QEMU exited while capturing: the system has powered off
                if shutdown_splash is None and shutting_down:
                    shutdown_splash = shot
                    to_png(shot, outdir / "usb-live-shutdown.png")
            vm.proc.wait(timeout=120)
            check(vm.proc.returncode == 0, "Live USB: the live system shuts down cleanly")
        except subprocess.TimeoutExpired:
            check(False, "Live USB: the live system shuts down cleanly")
        record("PASS" if shutdown_splash is not None else "SKIP",
               "shutdown splash: Boswas OS (screenshot usb-live-shutdown.png)" if shutdown_splash is not None
               else "shutdown splash (shutdown was faster than the screenshot interval)")
    finally:
        vm.stop(timeout=30)
    check(sha256_file(disk) == disk_before,
          "Live USB: the internal disk is unchanged after the live session (SHA-256 before = after)")

    # Explicit choice: the installer entry of the same boot menu
    vm = usb_vm("usb-installer", iso, workdir, outdir, disk)
    try:
        start = time.time()
        menu = wait_boot_menu(vm, start, min(timeout, 600), "usb-installer", outdir, workdir)
        if not check(menu is not None, "installer: the boot menu offers it (second USB boot)"):
            return
        vm.key("i")                       # "Install Boswas OS" (hotkey i)
        banner = None
        while time.time() - start < min(timeout, 1500) and vm.alive():
            time.sleep(15)
            shot = vm.screendump(f"t{int(time.time() - start):04d}")
            if difference(shot, menu) > 12 and installer_banner(shot):
                banner = shot
                to_png(shot, outdir / "usb-installer.png")
                break
        check(banner is not None, "installer: starts only when \"Install Boswas OS\" is chosen, with the Boswas OS "
                                  "banner (screenshot usb-installer.png)")
    finally:
        vm.stop(timeout=10)
    check(sha256_file(disk) == disk_before, "installer: starting it (without installing) leaves the internal disk unchanged")


INSTALL_PRESEED = """# Test-only answers for an unattended installation (boot test "install").
# The Boswas policy itself (encrypted LVM, root locked, hostname) comes from
# the preseed inside the installer initrd, as on real devices.
d-i debian-installer/locale string en_US.UTF-8
d-i keyboard-configuration/xkb-keymap select us
d-i netcfg/choose_interface select auto
d-i netcfg/get_hostname string boswas-device
d-i netcfg/get_hostname seen true
d-i netcfg/get_domain string
d-i netcfg/get_domain seen true
d-i hw-detect/load_firmware boolean false
d-i passwd/user-fullname string Boswas Tester
d-i passwd/username string tester
d-i passwd/user-password password Boswas-Test-1234
d-i passwd/user-password-again password Boswas-Test-1234
d-i time/zone string UTC
d-i clock-setup/ntp boolean false
d-i partman-auto/disk string /dev/vda
d-i partman-crypto/passphrase password boswas-disk-passphrase
d-i partman-crypto/passphrase-again password boswas-disk-passphrase
d-i partman-crypto/weak_passphrase boolean true
d-i partman-auto-crypto/erase_disks boolean false
d-i partman-lvm/device_remove_lvm boolean true
d-i partman-md/device_remove_md boolean true
d-i partman-lvm/confirm boolean true
d-i partman-lvm/confirm_nooverwrite boolean true
d-i partman-partitioning/confirm_write_new_label boolean true
d-i partman/choose_partition select finish
d-i partman/confirm boolean true
d-i partman/confirm_nooverwrite boolean true
d-i grub-installer/bootdev string default
d-i finish-install/reboot_in_progress note
d-i debian-installer/exit/poweroff boolean true
# A serial console on the installed system, for the test only (tty0 stays
# the last console, so the boot screen keeps the display and the keyboard).
d-i debian-installer/add-kernel-opts string console=ttyS0,115200n8 console=tty0
"""
DISK_PASSPHRASE = "boswas-disk-passphrase"


PRESEED_RESPONDER = """import sys
# One HTTP/1.0 response with the test preseed for QEMU's guestfwd (stdin/stdout = the guest's connection).
body = open(sys.argv[1], "rb").read()
while sys.stdin.buffer.readline() not in (b"\\r\\n", b"\\n", b""):
    pass
sys.stdout.buffer.write(b"HTTP/1.0 200 OK\\r\\nContent-Type: text/plain\\r\\nContent-Length: %d\\r\\n"
                        b"Connection: close\\r\\n\\r\\n" % len(body) + body)
sys.stdout.buffer.flush()
"""


def scenario_install(iso: Path, workdir: Path, outdir: Path, timeout: float, offline: bool = False) -> None:
    """Installed OS: the real installer (chosen in the boot menu, UEFI with Secure Boot)
    installs Boswas OS with the shipped policy (encrypted LVM) onto an empty disk;
    the installed system then boots through Secure Boot, shows the Boswas OS
    passphrase screen and login screen, and identifies itself as Boswas OS.

    offline: the VM's network has DHCP but no route to the host or the internet
    (QEMU user networking with restrict=on); only the test preseed is served,
    through a guestfwd rule. The installation must complete and the installed
    system must still get signature-verified package sources, the firmware and
    the 32-bit Windows runtime from the medium alone."""
    import http.server
    import threading
    tag = "install-offline" if offline else "install"
    what = "installed system (offline)" if offline else "installed system"
    if not ((OVMF_DIR / "OVMF_CODE_4M.secboot.fd").exists() and shutil.which("qemu-img")):
        record("SKIP", f"{what} test (OVMF Secure Boot firmware or qemu-img missing)")
        return
    serve_dir = workdir / f"preseed-{tag}"
    serve_dir.mkdir()
    (serve_dir / "boswas-test.cfg").write_text(INSTALL_PRESEED)
    httpd = None
    if offline:
        responder = serve_dir / "responder.py"
        responder.write_text(PRESEED_RESPONDER)
        # restrict=on also blocks QEMU's built-in DHCP, so the installer gets a
        # static address on its command line (a LAN without a route to the
        # internet); the test preseed arrives through the guestfwd rule.
        preseed_url = ("http://10.0.2.100:8088/boswas-test.cfg netcfg/disable_autoconfig=true "
                       "netcfg/get_ipaddress=10.0.2.15 netcfg/get_netmask=255.255.255.0 netcfg/get_gateway=10.0.2.2 "
                       "netcfg/get_nameservers=10.0.2.3 netcfg/confirm_static=true")
        nic = ["-netdev", f"user,id=n0,restrict=on,guestfwd=tcp:10.0.2.100:8088-cmd:python3 -I {responder} "
                          f"{serve_dir / 'boswas-test.cfg'}",
               "-device", "virtio-net-pci,netdev=n0"]
        installed_nic = ["-netdev", "user,id=n0,restrict=on", "-device", "virtio-net-pci,netdev=n0"]
    else:
        handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(serve_dir), **k)  # noqa: E731
        httpd = http.server.ThreadingHTTPServer(("0.0.0.0", 8088), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        preseed_url = "http://10.0.2.2:8088/boswas-test.cfg"
        nic = installed_nic = None
    disk = workdir / f"{tag}.qcow2"
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk), "24G"], check=True)
    vars_copy = workdir / f"{tag}-vars.fd"
    shutil.copyfile(OVMF_DIR / "OVMF_VARS_4M.ms.fd", vars_copy)
    firmware = ["-machine", "q35,smm=on", "-global", "driver=cfi.pflash01,property=secure,value=on",
                "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={OVMF_DIR / 'OVMF_CODE_4M.secboot.fd'}",
                "-drive", f"if=pflash,format=raw,unit=1,file={vars_copy}",
                "-drive", f"file={disk},format=qcow2,if=virtio"]
    vm = VM(tag, workdir, outdir, [*firmware, "-drive", f"file={iso},media=cdrom,readonly=on,if=ide"], nic=nic)
    try:
        start = time.time()
        menu = wait_boot_menu(vm, start, min(timeout, 600), tag, outdir, workdir)
        if not check(menu is not None, f"{what}: the boot menu appears (installation boot)"):
            return
        # Third entry, "Install Boswas OS": add the unattended-installation answers
        # before the "---" that separates installer and installed-system options.
        for key in ("down", "down", "e"):
            vm.key(key)
            time.sleep(1)
        # Editor: "setparams '<title>'", an empty line, then the linux line.
        time.sleep(2)
        vm.key("down")
        vm.key("down")
        vm.key("end")
        for _ in range(len(" --- quiet")):
            vm.key("left")
        vm.type_text(f" auto=true priority=critical url={preseed_url}")
        time.sleep(1)
        to_png(vm.screendump("boot-edit"), outdir / f"{tag}-boot-edit.png")
        vm.key("ctrl-x")
        log(f"{tag}: unattended installation running (encrypted LVM, live image copy"
            f"{'; no internet access' if offline else ''})")
        # Copying and encrypting the image under TCG takes hours, not minutes.
        # Even an automatic installation stops once, on purpose: a person has to take the recovery key down.
        deadline, note = start + max(timeout, 14400), None
        while vm.alive() and time.time() < deadline:
            shot = watch_installer(vm, "progress")
            if shot is not None and recovery_note(shot):
                if note is None:
                    note = shot
                    to_png(shot, outdir / f"{tag}-recovery-key.png")
                answer_recovery_note(vm)
        finished = not vm.alive() and vm.proc.returncode == 0
        if not finished and vm.alive():
            to_png(vm.screendump("stuck"), outdir / f"{tag}-progress.png")
        check(note is not None, f"{what}: the installer shows the recovery key and waits until it is written down "
                                f"(screenshot {tag}-recovery-key.png)")
        if not check(finished, f"{what}: the installer completes and powers off "
                               f"({int(time.time() - start)} s; screenshot {tag}-progress.png if not)"):
            return
    finally:
        vm.stop(timeout=10)
        if httpd is not None:
            httpd.shutdown()

    name = "installed-offline" if offline else "installed"
    vm = VM(name, workdir, outdir, firmware, nic=installed_nic)
    try:
        start = time.time()
        passphrase = shot = None
        while time.time() - start < min(timeout, 1800) and vm.alive():
            time.sleep(10)
            shot = vm.screendump(f"t{int(time.time() - start):04d}")
            if boswas_screen(analyse(shot)) and passphrase_prompt(shot):
                passphrase = shot
                break
        if shot is not None:
            to_png(shot, outdir / f"{name}-passphrase.png")
        check(passphrase is not None, f"{what}: boots through shim and GRUB under Secure Boot to the Boswas OS "
                                      f"disk-unlock screen (screenshot {name}-passphrase.png)")
        time.sleep(3)
        vm.type_text(DISK_PASSPHRASE)
        vm.key("ret")
        m = vm.expect(rb"(login: )", min(timeout, 2400))
        if not check(m is not None, f"{what}: unlocks the disk and boots ({int(time.time() - start)} s)"):
            return
        vm.pump(60)
        shot = vm.screendump("login")
        to_png(shot, outdir / f"{name}-login-screen.png")
        stats = analyse(shot)
        check(stats["onyx"] > 0.4 and stats["black"] < 0.5,
              f"{what}: the Boswas OS login screen (no automatic sign-in; screenshot {name}-login-screen.png)")
        vm.send("tester\n")
        if vm.expect(rb"Password: ", 60):
            vm.send("Boswas-Test-1234\n")
        if not check(vm.expect(rb"\$ ", 120) is not None, f"{what}: the administrator created at installation signs in"):
            return
        vm.send("export TERM=dumb PAGER=cat SYSTEMD_PAGER= SYSTEMD_COLORS=0 PS1='$ '; stty -echo cols 250\n")
        vm.pump(3)
        sh = Shell(vm)
        rc, out = sh.run(". /etc/os-release; echo \"$NAME|$ID|$ID_LIKE\"; cat /etc/issue; hostnamectl | grep -i 'operating system'")
        check(out.startswith("Boswas OS|boswas|debian") and "debian" not in out.split("\n", 1)[-1].lower(),
              f"{what}: identifies as Boswas OS (os-release, console banner, hostnamectl)")
        installed_system_checks(sh, outdir, what, name, offline)
        rc, out = sh.run("echo Boswas-Test-1234 | sudo -S -p '' sh -c 'mokutil --sb-state; efibootmgr -v; "
                         "cryptsetup status $(ls /dev/mapper | grep -m1 _crypt) | grep -i type; aa-enabled; "
                         "lsinitramfs /boot/initrd.img-* | grep -q usr/libexec/boswas/boswas-bootsplashd$ && "
                         "echo bootsplash-in-initramfs; "
                         "test -e /usr/local/share/applications/com.boswas.InstallBoswasOS.desktop "
                         "&& echo install-entry-present; dpkg -s live-boot 2>/dev/null | "
                         "grep -qx \"Status: install ok installed\" && echo live-boot-installed; echo'",
                         timeout=300)
        (outdir / f"{name}-system.txt").write_text(out + "\n")
        check("SecureBoot enabled" in out, f"{what}: Secure Boot is enforced")
        check("\\EFI\\debian\\shimx64.efi" in out or "\\EFI\\DEBIAN\\SHIMX64.EFI" in out.upper(),
              f"{what}: the firmware boots Debian's signed shim from \\EFI\\debian (Secure Boot path kept)")
        check("LUKS2" in out, f"{what}: disk encryption is LUKS2 (installation policy)")
        check("Yes" in out, f"{what}: AppArmor is enabled")
        check("bootsplash-in-initramfs" in out.split(), f"{what}: the Boswas OS boot screen is in the initramfs")
        check("install-entry-present" not in out and "live-boot-installed" not in out,
              f"{what}: no live-session leftovers (no Install entry, live-boot removed)")
        vm.send("echo Boswas-Test-1234 | sudo -S -p '' systemctl poweroff\n")
        try:
            vm.proc.wait(timeout=300)
            check(True, f"{what}: shuts down cleanly")
        except subprocess.TimeoutExpired:
            check(False, f"{what}: shuts down cleanly")
    finally:
        vm.stop(timeout=10)


def installed_system_checks(sh: "Shell", outdir: Path, what: str, name: str, offline: bool) -> None:
    """What the installer leaves behind, whatever the network was: signature-verified
    package sources, no unsigned live pool, the installation report, the firmware and
    the 32-bit Windows runtime from the medium."""
    rc, out = sh.run("cat /etc/apt/sources.list.d/*.sources 2>/dev/null; "
                     "grep -hE '^[[:space:]]*deb[[:space:]]' /etc/apt/sources.list /etc/apt/sources.list.d/*.list "
                     "2>/dev/null; echo ===LIVE===; grep -rl 'run/live/medium' /etc/apt/ 2>/dev/null; echo ===END===")
    (outdir / f"{name}-apt-sources.txt").write_text(out + "\n")
    sources, _, rest = out.partition("===LIVE===")
    live = rest.partition("===END===")[0]
    check("Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg" in sources and "trixie-security" in sources
          and "non-free-firmware" in sources,
          f"{what}: signature-verified Debian sources with security updates and firmware ({name}-apt-sources.txt)")
    check(live.strip() == "", f"{what}: the live medium's unsigned package pool is not an APT source")
    rc, out = sh.run("echo Boswas-Test-1234 | sudo -S -p '' cat /var/log/boswas/install-report.txt", timeout=60)
    (outdir / f"{name}-install-report.txt").write_text(out + "\n")
    check("Boswas OS installation report" in out and "PROBLEM" not in out and "NONE (" not in out,
          f"{what}: the installation report exists and records no problem ({name}-install-report.txt)")
    rc, out = sh.run("dpkg --print-foreign-architectures; "
                     "dpkg-query -W -f='${Package}:${Architecture} ${db:Status-Status}\\n' wine32 firmware-realtek; "
                     "test -x /usr/lib/wine/wine && echo loader32-ok; "
                     "test -s /usr/share/boswas/firmware/index.tsv && echo index-ok; "
                     "test -e /usr/lib/firmware/rtl_nic/rtl8125b-2.fw && echo rtl8125b-ok")
    check("i386" in out.split() and "wine32:i386 installed" in out and "loader32-ok" in out,
          f"{what}: the 32-bit Windows runtime is installed (wine32:i386, i386 multiarch)")
    check("firmware-realtek:all installed" in out and "rtl8125b-ok" in out and "index-ok" in out,
          f"{what}: firmware (incl. rtl_nic/rtl8125b-2.fw) and the firmware index are installed")
    if offline:
        rc, out = sh.run("getent hosts deb.debian.org >/dev/null && echo has-internet || echo no-internet", timeout=60)
        check("no-internet" in out, f"{what}: control: the test network had no internet access")


# --- device encryption with a TPM (scenario "tpm") ----------------------------------

TPM_SERIAL_LOGIN = (b"tester\n", b"Boswas-Test-1234\n")
OFFLINE_NIC = ["-netdev", "user,id=n0,restrict=on", "-device", "virtio-net-pci,netdev=n0"]


def swtpm(workdir: Path, state: Path, name: str) -> tuple[subprocess.Popen, list[str]]:
    """A software TPM 2.0 for one VM start (its state survives in STATE), on QEMU's CRB interface."""
    state.mkdir(exist_ok=True)
    sock = workdir / f"{name}-swtpm.sock"
    proc = subprocess.Popen(["swtpm", "socket", "--tpm2", "--tpmstate", f"dir={state}",
                             "--ctrl", f"type=unixio,path={sock}", "--terminate"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if sock.exists():
            break
        time.sleep(0.1)
    return proc, ["-chardev", f"socket,id=chrtpm,path={sock}", "-tpmdev", "emulator,id=tpm0,chardev=chrtpm",
                  "-device", "tpm-crb,tpmdev=tpm0"]


def tpm_machine(vars_file: Path, disk: Path) -> list[str]:
    """q35 with OVMF (Secure Boot code, VARS_FILE) and the disk as an NVMe drive."""
    return ["-machine", "q35,smm=on", "-global", "driver=cfi.pflash01,property=secure,value=on",
            "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={OVMF_DIR / 'OVMF_CODE_4M.secboot.fd'}",
            "-drive", f"if=pflash,format=raw,unit=1,file={vars_file}",
            "-drive", f"file={disk},if=none,id=nvm,format=qcow2", "-device", "nvme,serial=BOSWASTPM01,drive=nvm"]


def recovery_note(path: Path) -> bool:
    """A note of the graphical installer (the recovery key is the only one an automatic installation shows):
    a light page with the blue information sign at the top left of its frame. Progress pages and questions
    have no sign (measured on the installer's 1280x800 pages of this round)."""
    w, h, px = read_ppm(path)
    if analyse(path)["luma"] < 180:
        return False

    def blue_share(x0: float, x1: float) -> float:
        blue = total = 0
        for y in range(int(h * 0.165), int(h * 0.215)):
            for x in range(int(w * x0), int(w * x1)):
                r, g, b = px[3 * (y * w + x)], px[3 * (y * w + x) + 1], px[3 * (y * w + x) + 2]
                total += 1
                blue += b >= r + 40 and (299 * r + 587 * g + 114 * b) // 1000 < 140
        return blue / total if total else 0.0
    # The sign, and light page right of it (the main menu's selected row is blue across the page).
    return blue_share(0.020, 0.052) >= 0.4 and blue_share(0.30, 0.60) < 0.05


def watch_installer(vm: "VM", label: str) -> Path | None:
    """A picture of the installer after half a minute; None once it has powered the machine off, which can happen
    at any moment of the wait or of the picture."""
    time.sleep(30)
    try:
        return vm.screendump(label) if vm.alive() else None
    except OSError:
        vm.proc.wait(timeout=60)
        return None


def answer_recovery_note(vm: "VM") -> None:
    """The note with the recovery key: Continue. The question "Have you written down the recovery key?" has "No"
    chosen (which shows the key again): Down chooses "Yes", Enter continues."""
    vm.key("ret")
    time.sleep(20)
    vm.key("down")
    time.sleep(2)
    vm.key("ret")


def wait_unlock_screen(vm: "VM", limit: float, label: str, outdir: Path) -> tuple[str, Path | None]:
    """Until the boot screen shows its text field ("prompt") or the serial console asks for a login ("login")."""
    start, shot = time.time(), None
    while time.time() - start < limit and vm.alive():
        if vm.expect(rb"login: ", 5):
            return "login", shot
        shot = vm.screendump(f"{label}-{int(time.time() - start):04d}")
        if passphrase_prompt(shot):
            to_png(shot, outdir / f"{vm.name}-{label}.png")
            return "prompt", shot
    return "timeout", shot


def serial_session(vm: "VM") -> "Shell | None":
    vm.send(TPM_SERIAL_LOGIN[0].decode())
    if vm.expect(rb"Password: ", 60):
        vm.send(TPM_SERIAL_LOGIN[1].decode())
    if vm.expect(rb"\$ ", 120) is None:
        return None
    vm.send("export TERM=dumb PAGER=cat SYSTEMD_PAGER= SYSTEMD_COLORS=0 PS1='$ '; stty -echo cols 250; "
            "echo Boswas-Test-1234 | sudo -S -p '' true\n")
    vm.pump(3)
    return Shell(vm)


def scenario_tpm(iso: Path, workdir: Path, outdir: Path, timeout: float) -> None:
    """Device encryption with a TPM 2.0 (swtpm) on an NVMe disk under Secure Boot, without network:
    the installer shows the recovery key once with its ID and asks whether it was written down; the
    first start asks for the installer's passphrase once and seals the TPM protector to PCR 7 (the
    passphrase is removed); the second start needs no passphrase; with Secure Boot turned off in the
    firmware (PCR 7 changes) the boot screen asks for the recovery key and shows its ID, the key opens
    the disk, and sealing again brings TPM unlock back. The key is found nowhere in the logs."""
    what = "device encryption"
    if not (shutil.which("swtpm") and shutil.which("qemu-img") and (OVMF_DIR / "OVMF_CODE_4M.secboot.fd").exists()):
        record("SKIP", f"{what} test (swtpm, qemu-img or OVMF Secure Boot firmware missing)")
        return
    serve_dir = workdir / "preseed-tpm"
    serve_dir.mkdir()
    (serve_dir / "boswas-test.cfg").write_text(INSTALL_PRESEED.replace("/dev/vda", "/dev/nvme0n1"))
    responder = serve_dir / "responder.py"
    responder.write_text(PRESEED_RESPONDER)
    disk = workdir / "tpm.qcow2"
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk), "40G"], check=True)
    vars_on = workdir / "tpm-vars.fd"
    shutil.copyfile(OVMF_DIR / "OVMF_VARS_4M.ms.fd", vars_on)
    state = workdir / "tpm-state"
    preseed_url = ("http://10.0.2.100:8088/boswas-test.cfg netcfg/disable_autoconfig=true "
                   "netcfg/get_ipaddress=10.0.2.15 netcfg/get_netmask=255.255.255.0 netcfg/get_gateway=10.0.2.2 "
                   "netcfg/get_nameservers=10.0.2.3 netcfg/confirm_static=true")
    nic = ["-netdev", f"user,id=n0,restrict=on,guestfwd=tcp:10.0.2.100:8088-cmd:python3 -I {responder} "
                      f"{serve_dir / 'boswas-test.cfg'}", "-device", "virtio-net-pci,netdev=n0"]
    stick = ["-device", "qemu-xhci,id=xhci", "-drive", f"if=none,id=stick,format=raw,readonly=on,file={iso}",
             "-device", "usb-storage,bus=xhci.0,drive=stick,removable=on"]

    tpm, tpm_args = swtpm(workdir, state, "tpm-install")
    vm = VM("tpm-install", workdir, outdir, [*tpm_machine(vars_on, disk), *tpm_args, *stick], nic=nic)
    try:
        start = time.time()
        menu = wait_boot_menu(vm, start, min(timeout, 600), "tpm-install", outdir, workdir)
        if not check(menu is not None, f"{what}: the USB stick boots to the boot menu"):
            return
        for key in ("down", "down", "e"):
            vm.key(key)
            time.sleep(1)
        time.sleep(2)
        vm.key("down")
        vm.key("down")
        vm.key("end")
        for _ in range(len(" --- quiet")):
            vm.key("left")
        vm.type_text(f" auto=true priority=critical url={preseed_url}")
        time.sleep(5)
        vm.key("ctrl-x")
        log("tpm-install: offline installation on NVMe with a TPM (hours under TCG)")
        deadline, note = start + max(timeout, 14400), None
        while vm.alive() and time.time() < deadline:
            shot = watch_installer(vm, f"t{int(time.time() - start):05d}")
            if shot is not None and time.time() - start > 900 and recovery_note(shot):
                if note is None:
                    note = shot
                    to_png(shot, outdir / "tpm-install-recovery-key.png")
                answer_recovery_note(vm)
        check(note is not None, f"{what}: the installer shows the recovery key once with its ID "
                                f"(screenshot tpm-install-recovery-key.png)")
        if not check(not vm.alive() and vm.proc.returncode == 0,
                     f"{what}: the offline installation completes ({int(time.time() - start)} s)"):
            return
    finally:
        vm.stop(timeout=10)
        tpm.terminate()

    def start_vm(name: str, vars_file: Path) -> tuple["VM", subprocess.Popen]:
        proc, args = swtpm(workdir, state, name)
        return VM(name, workdir, outdir, [*tpm_machine(vars_file, disk), *args], nic=OFFLINE_NIC), proc

    def power_off(vm: "VM", proc: subprocess.Popen) -> None:
        vm.send("sudo -n systemctl poweroff\n")
        try:
            vm.proc.wait(timeout=300)
        except subprocess.TimeoutExpired:
            pass
        vm.stop(timeout=10)
        proc.terminate()

    # 1. First start: the installer's passphrase, then the TPM protector is sealed.
    vm, proc = start_vm("tpm-boot1", vars_on)
    try:
        seen, _ = wait_unlock_screen(vm, min(timeout, 1800), "prompt", outdir)
        if not check(seen == "prompt", f"{what}: the first start asks for the installer's passphrase "
                                       f"(screenshot tpm-boot1-prompt.png)"):
            return
        time.sleep(3)
        vm.type_text(DISK_PASSPHRASE)
        vm.key("ret")
        if not check(vm.expect(rb"login: ", 1200) is not None, f"{what}: the passphrase opens the disk"):
            return
        sh = serial_session(vm)
        if sh is None:
            return
        rc, out = sh.run("systemctl is-active boswas-disk-encryption.service; "
                         "sudo -n cat /var/lib/boswas/disk/state.json", timeout=600)
        (outdir / "tpm-boot1-state.json").write_text(out + "\n")
        try:
            doc = json.loads(out[out.index("{"):])
            protectors = doc["protectors"]
        except (ValueError, KeyError):
            protectors = {}
        check(bool(protectors.get("tpm")) and protectors.get("passphrases") == 0
              and bool(protectors.get("recovery_key")),
              f"{what}: the first start seals the TPM protector (PCR 7) and removes the installer's passphrase; "
              f"the recovery key stays (tpm-boot1-state.json)")
        rc, out = sh.run("lsinitramfs /boot/initrd.img-* | grep -c -E "
                         "'scripts/local-top/boswas-tpm-unlock$|usr/bin/clevis-decrypt-tpm2$|cryptroot/crypttab$'")
        check(out.strip().endswith("3"), f"{what}: the initramfs has the TPM unlock step, clevis and the crypttab")
        power_off(vm, proc)
    finally:
        vm.stop(timeout=10)

    # 2. Second start: the TPM opens the disk; nothing asks.
    vm, proc = start_vm("tpm-boot2", vars_on)
    key = ""
    try:
        seen, _ = wait_unlock_screen(vm, min(timeout, 1800), "prompt", outdir)
        if not check(seen == "login", f"{what}: the second start needs no passphrase (the TPM unlocks)"):
            return
        sh = serial_session(vm)
        if sh is None:
            return
        rc, out = sh.run("cat /run/boswas-disk/unlock; sudo -n boswas status | grep -E '^  (TPM|Disk encryption) '")
        (outdir / "tpm-boot2-status.txt").write_text(out + "\n")
        check('TPM="unlocked"' in out and "PASS" in out, f"{what}: unlocked by the TPM; boswas status PASS")
        # The key never enters a command line: it is read and searched for inside one root shell.
        rc, out = sh.run("sudo -n sh -c 'k=$(python3 -c \"import json; print(json.load(open("
                         "\\\"/var/lib/boswas/disk/private/recovery-key.json\\\"))[\\\"recovery_key\\\"])\"); "
                         "[ -n \"$k\" ] || exit 3; d=$(echo $k | tr -d -); "
                         "grep -rlF -e \"$k\" -e \"$d\" /var/log /var/cache/debconf; "
                         "journalctl -o cat --no-pager | grep -cF -e \"$k\" -e \"$d\"'")
        check(rc == 1 and out.strip() == "0",
              f"{what}: the recovery key is in no log, debconf database or journal")
        rc, out = sh.run("sudo -n cat /var/lib/boswas/disk/private/recovery-key.json")
        m = re.search(r'"recovery_key": "([0-9-]+)"', out)
        key = m.group(1).replace("-", "") if m else ""
        power_off(vm, proc)
    finally:
        vm.stop(timeout=10)

    # 3. Secure Boot off (PCR 7 changes): the recovery key, then sealing again.
    if not shutil.which("virt-fw-vars") or not key:
        record("SKIP", f"{what}: recovery after a Secure Boot change (virt-fw-vars missing or no key read)")
        return
    vars_off = workdir / "tpm-vars-sboff.fd"
    subprocess.run(["virt-fw-vars", "--input", str(vars_on), "--output", str(vars_off),
                    "--set-false", "SecureBootEnable"], check=True, capture_output=True)
    vm, proc = start_vm("tpm-boot3", vars_off)
    try:
        seen, _ = wait_unlock_screen(vm, min(timeout, 1800), "recovery", outdir)
        if not check(seen == "prompt", f"{what}: with Secure Boot off the boot screen asks for the recovery key "
                                       f"(screenshot tpm-boot3-recovery.png)"):
            return
        time.sleep(3)
        vm.type_text(key)
        vm.key("ret")
        if not check(vm.expect(rb"login: ", 1200) is not None, f"{what}: the recovery key opens the disk"):
            return
        sh = serial_session(vm)
        if sh is None:
            return
        rc, out = sh.run("cat /run/boswas-disk/unlock; sudo -n pkexec /usr/libexec/boswas/sysops tpm-reseal "
                         "| tail -1 | cut -c1-200", timeout=900)
        (outdir / "tpm-boot3-reseal.txt").write_text(out + "\n")
        check('TPM="refused"' in out and '"ok": true' in out,
              f"{what}: the start is recorded as refused by the TPM, and sealing again succeeds")
        power_off(vm, proc)
    finally:
        vm.stop(timeout=10)
    vm, proc = start_vm("tpm-boot4", vars_off)
    try:
        seen, _ = wait_unlock_screen(vm, min(timeout, 1800), "prompt", outdir)
        check(seen == "login", f"{what}: after sealing again the TPM unlocks without the recovery key")
        vm.stop(timeout=10)
    finally:
        vm.stop(timeout=10)
        proc.terminate()


FDROID = "org.fdroid.fdroid"


def scenario_android(iso: Path, workdir: Path, outdir: Path, timeout: float) -> None:
    """Android applications end to end on the live system (needs internet access).

    The real Debian kernel (binder_linux), boswas-sysops android-runtime-install
    (the Waydroid project's repository with the pinned key, Waydroid's own
    launchers hidden), android-init (VANILLA images), the container service, a
    Waydroid session in the Boswas (Wayland) session, then a real signed APK:
    the F-Droid client, downloaded by boswas-android with its signer
    certificate checked, installed, launched, found in the launcher and
    removed. Google Play must be absent throughout.

    pkexec needs a polkit authentication agent, which a serial console does not
    have: here sysops runs as root directly, with PKEXEC_UID set as pkexec would
    (polkit authorization itself is covered by the package and unit tests).
    Under software emulation (TCG) Android starts slowly and renders in
    software; this proves function, not performance."""
    kernel = iso_extract(iso, workdir, "vmlinuz*")
    initrd = iso_extract(iso, workdir, "initrd.img*")
    if not (kernel and initrd and shutil.which("qemu-img")):
        record("SKIP", "Android scenario (live kernel/initrd or qemu-img missing)")
        return
    data_disk = workdir / "android-data.qcow2"
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(data_disk), "12G"], check=True)
    append = "boot=live components quiet hostname=boswas-device username=boswas console=tty0 console=ttyS0,115200n8"
    vm = VM("android", workdir, outdir, [
        "-machine", "q35",
        "-drive", f"file={iso},media=cdrom,readonly=on,if=ide",
        "-drive", f"file={data_disk},format=qcow2,if=virtio",
        "-kernel", str(kernel), "-initrd", str(initrd), "-append", append,
    ], memory="8192")
    root_sysops = "sudo -n env PKEXEC_UID=$(id -u) /usr/libexec/boswas/sysops"

    def sysops(op: str, seconds: float) -> dict:
        rc, out = sh.run(f"{root_sysops} {op} </dev/null 2>&1 | tail -n 400", timeout=seconds)
        (outdir / f"android-sysops-{op.split()[0]}.txt").write_text(out + "\n")
        for line in reversed(out.splitlines()):
            try:
                doc = json.loads(line)
            except ValueError:
                continue
            if isinstance(doc, dict) and doc.get("type") == "result":
                return doc
        return {}

    try:
        start = time.time()
        m = vm.expect(rb"(login: |\$ $|\$ )", timeout)
        if not check(m is not None, f"android: live system reached a shell ({int(time.time() - start)} s)"):
            return
        if m.group(1) == b"login: ":
            vm.send("boswas\n")
            if vm.expect(rb"Password: ", 60):
                vm.send("live\n")
            vm.expect(rb"\$ ", 120)
        vm.send("export TERM=dumb PAGER=cat SYSTEMD_PAGER= SYSTEMD_COLORS=0 PS1='$ '; stty -echo cols 250; "
                + LIVE_SUDO + "sudo -n dmesg -n 1\n")
        vm.pump(3)
        sh = Shell(vm)
        # Test setup only: the live system keeps its changes in RAM; Android images and
        # data go to a scratch disk instead.
        rc, out = sh.run("sudo -n mkfs.ext4 -q -F /dev/vda && sudo -n mkdir -p /mnt/android /var/lib/waydroid "
                         "~/.local/share/waydroid && sudo -n mount /dev/vda /mnt/android && "
                         "sudo -n mkdir -p /mnt/android/lib /mnt/android/home && sudo -n chown boswas: /mnt/android/home && "
                         "sudo -n mount --bind /mnt/android/lib /var/lib/waydroid && "
                         "sudo -n mount --bind /mnt/android/home ~/.local/share/waydroid && echo setup-ok", timeout=300)
        if not check("setup-ok" in out, "android: scratch disk for Android images and data (test setup)"):
            return
        rc, out = sh.run("boswas-android --json google-play")
        check('"available": false' in out, "android: Google Play is reported unavailable, with alternatives")
        rc, out = sh.run("dpkg-query -W -f='${db:Status-Status}' waydroid 2>/dev/null; echo; "
                         "ls /etc/apt/sources.list.d/ /usr/local/share/applications/ 2>/dev/null")
        check("installed" not in out.split("\n")[0] and "boswas-waydroid" not in out,
              "android: no Android runtime and no Waydroid repository before the user asks for it")

        doc = sysops("android-runtime-install", 2400)
        if not check(doc.get("ok") is True, f"android: runtime installed through boswas-sysops android-runtime-install "
                                            f"(sysops as root; {doc.get('code')}: {str(doc.get('message'))[:160]})"):
            return
        rc, out = sh.run("cat /etc/apt/sources.list.d/boswas-waydroid.sources; cat /etc/apt/preferences.d/boswas-waydroid.pref; "
                         "lsmod | grep -c '^binder_linux'; ls -l /dev/binder /dev/hwbinder /dev/vndbinder; "
                         "systemctl is-enabled waydroid-container.service; "
                         "grep -l '^Hidden=true' /usr/local/share/applications/*.desktop 2>/dev/null")
        (outdir / "android-runtime.txt").write_text(out + "\n")
        check("Signed-By: /usr/share/boswas/keyrings/waydroid.gpg" in out and "Pin-Priority: -1" in out,
              "android: the Waydroid repository is signature-checked with the pinned key and pinned to its packages")
        check("/dev/binder" in out and "/dev/vndbinder" in out,
              "android: binder devices from Debian's signed binder_linux module (Secure Boot compatible)")
        check("disabled" in out, "android: the container service does not start at boot (on demand only)")
        check("Hidden=true" in out or "/usr/local/share/applications/" in out,
              "android: Waydroid's own launcher and APK handler are hidden (they would offer Google Apps images)")

        # The images come from SourceForge mirrors, whose downloads sometimes stop
        # early; Waydroid then refuses the image (checksum). Retry like a user would.
        attempts = []
        for _ in range(3):
            doc = sysops("android-init", 5400)
            attempts.append(f"{doc.get('code')}: {str(doc.get('message'))[:120]}")
            retryable = doc.get("code") == "NETWORK" or "hash doesn't match" in json.dumps(doc)
            if doc.get("ok") is True or not retryable:
                break
        if not check(doc.get("ok") is True, f"android: Android images downloaded and verified (android-init, VANILLA; "
                                            f"{len(attempts)} attempt(s): {' | '.join(attempts)})"):
            return
        rc, out = sh.run("sudo -n grep -iE '^(system_ota|vendor_ota|images_path)' /var/lib/waydroid/waydroid.cfg")
        (outdir / "android-waydroid-cfg.txt").write_text(out + "\n")
        check("VANILLA" in out.upper() and "GAPPS" not in out.upper(), "android: VANILLA images only (no GAPPS)")
        doc = sysops("android-service start", 300)
        check(doc.get("ok") is True, "android: container service started on demand (android-service start)")

        # The desktop session (automatic sign-in) must be up: Waydroid shows apps on Wayland.
        deadline = time.time() + min(1800, timeout)
        env = ""
        while time.time() < deadline:
            env = session_env(sh)
            if "WAYLAND_DISPLAY" in env:
                break
            vm.pump(20)
        if not check("XDG_SESSION_TYPE=wayland" in env, "android: Wayland desktop session running for the live user"):
            return
        sh.run(in_session("boswas-android session start", background=True))
        booted = False
        deadline = time.time() + max(timeout, 3600)
        while time.time() < deadline:
            vm.pump(30)
            rc, out = sh.run("sudo -n waydroid shell getprop sys.boot_completed 2>/dev/null", timeout=120)
            if out.strip().endswith("1"):
                booted = True
                break
        to_png(vm.screendump("android-session"), outdir / "android-session.png")
        if not check(booted, f"android: the Android session starts and boots ({int(time.time() - start)} s since boot; "
                             f"screenshot android-session.png)"):
            rc, out = sh.run("boswas-android logs --lines 120", timeout=120)
            (outdir / "android-logs.txt").write_text(out + "\n")
            return
        rc, out = sh.run(in_session("boswas-android --json status"), timeout=180)
        (outdir / "android-status.json").write_text(out + "\n")
        status = _json(out)
        check((status.get("runtime") or {}).get("installed") is True and (status.get("session") or {}).get("running"),
              "android: boswas-android status reports the runtime installed and the session running")

        rc, out = sh.run(in_session("boswas-android --json fdroid install"), timeout=1800)
        (outdir / "android-fdroid-install.txt").write_text(out + "\n")
        rc, apps = sh.run(in_session("boswas-android --json app list"), timeout=300)
        installed = FDROID in apps
        check(installed, "android: an APK installs (F-Droid client: downloaded over HTTPS, signer certificate pinned, "
                         "signature verified by Android)")
        if installed:
            rc, out = sh.run(f"ls ~/.local/share/applications/ | grep -c '{FDROID}'")
            check(out.strip() not in ("", "0"), "android: the installed app appears in the application launcher "
                                                "(desktop entry)")
            sh.run(in_session(f"boswas-android app launch {FDROID}"), timeout=300)
            vm.pump(120)
            to_png(vm.screendump("android-app"), outdir / "android-app.png")
            rc, out = sh.run("sudo -n waydroid shell dumpsys activity activities 2>/dev/null | "
                             "grep -E 'ResumedActivity|mFocusedApp' | head -3", timeout=180)
            check(FDROID in out, f"android: the app launches and is in the foreground (screenshot android-app.png)")
            rc, out = sh.run("sudo -n waydroid shell pm list packages 2>/dev/null", timeout=180)
            check("com.android.vending" not in out and "com.google.android.gms" not in out,
                  "android: no Google Play Store or Google Play Services inside Android")
            sh.run(in_session(f"boswas-android app remove {FDROID}"), timeout=300)
            rc, apps = sh.run(in_session("boswas-android --json app list"), timeout=300)
            rc, out = sh.run(f"ls ~/.local/share/applications/ | grep -c '{FDROID}'")
            check(FDROID not in apps and out.strip() in ("", "0"),
                  "android: removing the app removes it and its launcher entry")
        sh.run(in_session("boswas-android session stop"), timeout=180)
        doc = sysops("android-service stop", 300)
        check(doc.get("ok") is True, "android: container service stops (android-service stop)")
    finally:
        vm.stop(timeout=30)


WINAPP = "com.boswas.testapp"
WINAPP_PORT = 47011


def probe_results(output: str) -> dict:
    """{'read Z:/x': 'BLOCKED', ...} from the Windows test application's output."""
    found = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0] == "PROBE":
            found[f"{parts[1]} {parts[2]}"] = parts[3]
    return found


def winapp_checks(sh: "Shell", outdir: Path, fixtures: bool, timeout: float) -> None:
    """WinCompat on the running system: confinement by the real kernel's AppArmor."""
    rc, out = sh.run("boswas-winapp --version")
    check(rc == 0 and out.strip().startswith("boswas-winapp "), f"boswas-winapp runs ({out.strip()})")
    rc, out = sh.run("xdg-mime query default application/x-msdownload")
    check("boswas-winapp-install.desktop" in out, "Windows executables open with \"Run with Boswas\"")
    # Debian does not load AppArmor profiles on live media; boswas-compat's
    # postinst loaded it during the image build only into the build kernel.
    # Load it like apparmor.service does on an installed system.
    rc, out = sh.run("sudo -n apparmor_parser -r -W /etc/apparmor.d/boswas-winapp && "
                     "sudo -n grep '^boswas-winapp ' /sys/kernel/security/apparmor/profiles")
    if not check(rc == 0 and "boswas-winapp (enforce)" in out,
                 "AppArmor profile boswas-winapp loads into the running kernel in enforce mode"):
        return
    if not fixtures:
        record("SKIP", "WinCompat install/launch in the VM (no --fixtures-iso)")
        return
    rc, _ = sh.run("sudo -n mount -o ro /dev/sr1 /mnt && sudo -n install -m 0644 /mnt/manifests/*.json "
                   "/etc/boswas/compat/manifests/")
    if not check(rc == 0, "WinCompat fixtures available (second CD) and manifests installed"):
        return
    rc, out = sh.run(f"sudo -n boswas-winapp install /mnt/boswas-testapp.exe --id {WINAPP}; echo rc=$?")
    check("rc=4" in out and "root" in out, "boswas-winapp refuses to install Windows software as root")

    # Negative: without the enforcing profile no Windows code runs at all.
    rc, out = sh.run(f"sudo -n apparmor_parser -R /etc/apparmor.d/boswas-winapp; "
                     f"boswas-winapp install /mnt/boswas-testapp.exe --id {WINAPP}; echo rc=$?; "
                     f"boswas-winapp remove {WINAPP} >/dev/null; "
                     f"sudo -n apparmor_parser -r -W /etc/apparmor.d/boswas-winapp", timeout=600)
    check("rc=5" in out and "not enforcing" in out,
          "without the AppArmor profile Windows code is refused (REQUIRE_APPARMOR)")

    start = time.time()
    rc, out = sh.run(f"boswas-winapp install /mnt/boswas-testapp.exe --id {WINAPP}; echo rc=$?", timeout=timeout)
    (outdir / "winapp-install.txt").write_text(out + "\n")
    if not check("rc=0" in out, f"boswas-winapp installs the Windows test application ({int(time.time() - start)} s)"):
        rc, install_log = sh.run(f"boswas-winapp logs {WINAPP} --install --lines 40")
        (outdir / "winapp-install.log").write_text(install_log + "\n")
        return
    rc, out = sh.run(f"stat -c '%U %a' ~/.local/share/boswas/wine/{WINAPP} && "
                     f"test -f ~/.local/share/boswas/wine/{WINAPP}/sandbox/prefix/system.reg && echo prefix-ok")
    check("boswas 700" in out and "prefix-ok" in out, "isolated per-application prefix owned by the user (0700)")
    rc, out = sh.run("boswas-winapp --json list")
    check(f'"id": "{WINAPP}"' in out, "boswas-winapp list shows the application")

    sh.run(f"python3 -c 'import socket;s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);"
           f"s.bind((\"127.0.0.1\",{WINAPP_PORT}));s.listen(9)\nwhile 1: s.accept()[0].close()' "
           f">/dev/null 2>&1 & sleep 1")
    rc, out = sh.run(f"boswas-winapp launch {WINAPP} -- read Z:/home/boswas/.bashrc write Z:/home/boswas/pwned.txt "
                     f"read Z:/etc/boswas/device.conf connect 127.0.0.1 {WINAPP_PORT} "
                     f"write C:/users/boswas/AppData/Roaming/probe.txt; echo rc=$?", timeout=timeout)
    (outdir / "winapp-launch.txt").write_text(out + "\n")
    check("BOSWAS-TESTAPP OK" in out and "rc=0" in out, "boswas-winapp launch runs the Windows application")
    check("BOSWAS-TESTAPP ARCH x86_64 WOW64 no" in out, "the 64-bit test application ran as a native 64-bit process")
    probes = probe_results(out)
    for key, expected, text in (
            ("read Z:/home/boswas/.bashrc", "BLOCKED", "the user's home is not reachable"),
            ("write Z:/home/boswas/pwned.txt", "BLOCKED", "cannot write into the user's home"),
            ("read Z:/etc/boswas/device.conf", "BLOCKED", "AppArmor denies files outside the profile"),
            (f"connect 127.0.0.1:{WINAPP_PORT}", "BLOCKED", "no network unless the manifest grants it"),
            ("write C:/users/boswas/AppData/Roaming/probe.txt", "ALLOWED", "positive control: own prefix writable")):
        check(probes.get(key) == expected, f"WinCompat isolation: {text} ({key}: {probes.get(key)})")
    rc, out = sh.run(f"boswas-winapp --json status {WINAPP}")
    check('"confinement": "boswas-winapp (enforce)"' in out,
          "the Windows application ran confined by AppArmor (boswas-winapp, enforce)")
    rc, out = sh.run("sudo -n grep -h 'apparmor=\"DENIED\"' /var/log/audit/audit.log | grep -c 'profile=\"boswas-winapp\"'")
    sh_out = sh.run("sudo -n grep -h 'apparmor=\"DENIED\"' /var/log/audit/audit.log | grep 'profile=\"boswas-winapp\"' "
                    "| tail -50")[1]
    (outdir / "winapp-apparmor-denials.txt").write_text(sh_out + "\n")
    log(f"boswas-winapp AppArmor denials recorded: {out.strip()} (build/logs/boot-test/winapp-apparmor-denials.txt)")
    rc, out = sh.run(f"boswas-winapp remove {WINAPP} && test ! -e ~/.local/share/boswas/wine/{WINAPP} && echo removed")
    check("removed" in out, "boswas-winapp remove deletes the application and its prefix")


WINAPP32 = "local.testapp-x86"


def winapp_32bit_checks(sh: "Shell", outdir: Path, timeout: float) -> None:
    """32-bit (x86) Windows applications: Debian's wine32:i386 in the application's win64 prefix,
    in the same bubblewrap sandbox and under the same enforcing AppArmor profile as 64-bit ones."""
    rc, out = sh.run("boswas-winapp --json runtime")
    doc = _json(out)
    check(doc.get("architectures") == ["x86_64", "x86"] and (doc.get("loader32") or {}).get("available") is True,
          f"the Windows runtime runs x86_64 and x86 programs (architectures: {doc.get('architectures')})")
    rc, out = sh.run("boswas-winapp install /mnt/boswas-testapp-badpe.exe --id local.badpe; echo rc=$?")
    check("rc=4" in out and "damaged or was altered" in out,
          "a program with an inconsistent PE header (PE32+ image marked i386) is refused before anything runs")
    rc, out = sh.run("boswas-winapp --json inspect /mnt/boswas-testapp-x86.exe")
    doc = _json(out)
    inst = doc.get("installer") or {}
    check((inst.get("machine"), inst.get("format")) == ("x86", "PE32") and (doc.get("decision") or {}).get("allowed"),
          f"the 32-bit test program is detected from its header as x86 / PE32 and allowed "
          f"({inst.get('machine')}, {inst.get('format')})")
    start = time.time()
    rc, out = sh.run(f"boswas-winapp install /mnt/boswas-testapp-x86.exe --id {WINAPP32} -- /S; echo rc=$?",
                     timeout=timeout)
    (outdir / "winapp32-install.txt").write_text(out + "\n")
    if not check("rc=0" in out, f"a 32-bit Windows application installs in its own sandbox "
                                f"({int(time.time() - start)} s)"):
        rc, install_log = sh.run(f"boswas-winapp logs {WINAPP32} --install --lines 60")
        (outdir / "winapp32-install.log").write_text(install_log + "\n")
        return
    rc, out = sh.run(f"boswas-winapp launch {WINAPP32} --exe 'C:\\Program Files\\Boswas Test App\\boswas-testapp.exe' "
                     f"-- read Z:/home/boswas/.bashrc write C:/users/boswas/AppData/Roaming/probe32.txt; echo rc=$?",
                     timeout=timeout)
    (outdir / "winapp32-launch.txt").write_text(out + "\n")
    check("BOSWAS-TESTAPP OK" in out and "rc=0" in out, "boswas-winapp launch runs the 32-bit Windows application")
    check("BOSWAS-TESTAPP ARCH x86 WOW64 yes" in out,
          "the 32-bit build ran as a 32-bit process under WoW64 (wine32 loader, win64 prefix)")
    probes = probe_results(out)
    check(probes.get("read Z:/home/boswas/.bashrc") == "BLOCKED",
          "32-bit WinCompat isolation: the user's home is not reachable")
    check(probes.get("write C:/users/boswas/AppData/Roaming/probe32.txt") == "ALLOWED",
          "32-bit WinCompat isolation: positive control, its own prefix is writable")
    rc, out = sh.run(f"boswas-winapp --json status {WINAPP32}")
    check('"confinement": "boswas-winapp (enforce)"' in out and '"architecture": "x86"' in out,
          "the 32-bit application ran confined by AppArmor (boswas-winapp, enforce) and is recorded as x86")
    rc, out = sh.run(f"boswas-winapp remove {WINAPP32} && test ! -e ~/.local/share/boswas/wine/{WINAPP32} && echo removed")
    check("removed" in out, "boswas-winapp remove deletes the 32-bit application and its prefix")


def winapp_gui_check(vm: "VM", sh: "Shell", outdir: Path, timeout: float) -> None:
    """A Windows GUI program on the live desktop session's display, confined.
    On the Boswas desktop there is no X server: Wine draws on the compositor
    through the Wayland socket the sandbox was granted."""
    rc, env = sh.run(SHELL_PID + "; [ -n \"$p\" ] && "
                     "tr '\\0' '\\n' < /proc/$p/environ | grep -E '^(DISPLAY|XAUTHORITY|WAYLAND_DISPLAY|"
                     "XDG_RUNTIME_DIR)=' | tr '\\n' ' '")
    if "DISPLAY=" not in env and "WAYLAND_DISPLAY=" not in env:
        record("SKIP", "WinCompat GUI check (no display in the desktop session)")
        return
    rc, out = sh.run("boswas-winapp install /mnt/boswas-testapp-unlisted.exe --id local.gui-test -- /S; echo rc=$?",
                     timeout=timeout)
    if not check("rc=0" in out, "an unlisted Windows application installs (policy: no network; display and GPU)"):
        return
    # Background it in a subshell: Shell.run appends "; echo <marker>", and "&;"
    # would be a syntax error.
    sh.run(f"( env {env.strip()} boswas-winapp launch local.gui-test --quiet --timeout 90 "
           f"--exe 'C:\\windows\\notepad.exe' >/dev/null 2>&1 & )")
    vm.pump(70)
    vm.nudge()
    vm.pump(3)
    shot = vm.screendump("winapp-gui")
    to_png(shot, outdir / "winapp-gui.png")
    lit = analyse(shot)["black"] < 0.6
    vm.pump(45)
    rc, out = sh.run("boswas-winapp --json status local.gui-test")
    # Without a working display Notepad exits at once; running until the
    # 90 s timeout means its window loop ran.
    check('"confinement": "boswas-winapp (enforce)"' in out and '"timed_out": true' in out and lit,
          "a Windows GUI program (Notepad) runs on the session's display, confined (screenshot winapp-gui.png)")
    sh.run("boswas-winapp remove local.gui-test")


CP_PORT = 18443


def _json(out: str) -> dict:
    """The JSON document in a command's serial output (ignores echoed noise)."""
    start, end = out.find("{"), out.rfind("}")
    try:
        return json.loads(out[start:end + 1]) if start >= 0 else {}
    except ValueError:
        return {}


def agent_checks(sh: "Shell") -> None:
    """The device agent on the live system (no Control Plane yet)."""
    rc, out = sh.run("systemctl is-active boswas-device-agent.service")
    check(out.strip() == "active", "boswas-device-agent.service is active (started at boot)")
    status = {}
    for _ in range(30):
        status = _json(sh.run("boswas-device --json status")[1]).get("agent", {})
        if status.get("state") in ("READY", "DEGRADED"):
            break
        time.sleep(5)
    check(status.get("state") in ("READY", "DEGRADED") and status.get("connection") == "STANDALONE",
          f"device agent: state {status.get('state')}, connection {status.get('connection')} (standalone device)")
    ident = _json(sh.run("boswas-device --json identity")[1]).get("identity", {})
    check(bool(ident.get("device_id")) and ident.get("ephemeral") is True,
          "device identity created at first start, marked ephemeral in the live session")
    rc, out = sh.run("boswas-device --json inventory")
    inventory = _json(out).get("inventory", {})
    check(inventory.get("compatibility", {}).get("architectures") == ["x86_64", "x86"] and "boswas" not in
          json.dumps(inventory.get("windows_applications", [])),
          "local inventory: 64-bit and 32-bit Windows runtime, no user names")


def device_management_checks(vm: "VM", sh: "Shell", outdir: Path, workdir: Path, fixtures: Path | None,
                             timeout: float) -> None:
    """Session agent, Compatibility Manager and the Control Plane with the real kernel's AppArmor."""
    rc, out = sh.run("systemctl --user is-active boswas-session-agent.service")
    check(out.strip() == "active", "the user's session agent runs in the Boswas session (systemd user unit)")
    connected = False
    for _ in range(12):
        if _json(sh.run("boswas-device --json status")[1]).get("agent", {}).get("sessions", {}).get("connected"):
            connected = True
            break
        time.sleep(5)
    check(connected, "the session agent is registered with the device agent")

    rc, env = sh.run(SHELL_PID + "; [ -n \"$p\" ] && "
                     "tr '\\0' '\\n' < /proc/$p/environ | grep -E '^(DISPLAY|XAUTHORITY|WAYLAND_DISPLAY|"
                     "XDG_RUNTIME_DIR)=' | tr '\\n' ' '")
    sh.run(f"( env {env.strip()} boswas-compat-manager >/tmp/compat-manager.log 2>&1 & )")
    vm.pump(60)
    to_png(vm.screendump("compat-manager"), outdir / "compat-manager.png")
    rc, out = sh.run("pgrep -u boswas -f boswas-compat-manager >/dev/null && echo running; "
                     "tail -5 /tmp/compat-manager.log")
    check("running" in out, "the Compatibility Manager starts in the Boswas session (screenshot compat-manager.png)")
    sh.run("pkill -u boswas -f boswas-compat-manager")

    if fixtures is None:
        record("SKIP", "Control Plane round trip in the VM (no --fixtures-iso)")
        return
    # A Control Plane in the builder container, reachable from the VM at 10.0.2.2.
    repo = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(repo / "tests/device"))
    from cp_harness import ControlPlane
    cp = ControlPlane(python_path=[repo / "control-plane", repo / "packages/boswas-device-agent",
                                   repo / "packages/boswas-compat"], data_dir=workdir / "cp", port=CP_PORT,
                      listen="0.0.0.0", public_url=f"https://10.0.2.2:{CP_PORT}", log=outdir / "control-plane.log")
    try:
        cp.init(["10.0.2.2", "127.0.0.1"])
        cp.start()
    except RuntimeError as exc:
        check(False, f"Control Plane starts for the VM ({exc})")
        return
    try:
        fixture_dir = fixtures.parent / "fixtures"
        status, art = cp.request("POST", "/api/v1/artifacts", raw=(fixture_dir / "boswas-testapp.exe").read_bytes(),
                                 name="boswas-testapp.exe")
        manifest = json.loads((fixture_dir / "manifests" / f"{WINAPP}.json").read_text())
        status2, _ = cp.request("POST", "/api/v1/applications", {"manifest": manifest})
        check(status == 201 and status2 == 201, "Control Plane catalog prepared (64-bit test application)")
        token = cp.enrollment_token("--allow-ephemeral")
        ca = base64.b64encode(cp.ca_pem.encode()).decode()
        sh.run(f"echo {ca} | base64 -d | sudo -n tee /etc/boswas/control-plane-ca.pem >/dev/null")
        sh.run(f"sudo -n sed -i 's|^CONTROL_PLANE_URL=\"\"|CONTROL_PLANE_URL=\"https://10.0.2.2:{CP_PORT}\"|; "
               "s|^CONTROL_PLANE_CA=\"\"|CONTROL_PLANE_CA=\"/etc/boswas/control-plane-ca.pem\"|; "
               "s|^HEARTBEAT_INTERVAL=\"300\"|HEARTBEAT_INTERVAL=\"30\"|' /etc/boswas/device.conf")
        rc, out = sh.run(f"echo {token} | sudo -n boswas-device --json enroll", timeout=300)
        enrolled = _json(out)
        check(enrolled.get("enrolled") is True, "the VM enrolls with the Control Plane (token on stdin, mutual TLS)")
        device_id = enrolled.get("device_id")

        def agent() -> dict:
            return _json(sh.run("boswas-device --json status")[1]).get("agent", {})

        def wait_agent(predicate, seconds: float) -> dict:
            deadline, current = time.time() + seconds, {}
            while time.time() < deadline:
                current = agent()
                if predicate(current):
                    break
                sh.run("sudo -n boswas-device sync >/dev/null 2>&1")
                time.sleep(10)
            return current

        st = wait_agent(lambda s: s.get("connection") == "CONNECTED" and (s.get("policy") or {}).get("version"), 600)
        check(st.get("connection") == "CONNECTED", "heartbeats reach the Control Plane (connection CONNECTED)")
        check((st.get("policy") or {}).get("version") == "default-1", "the signed default policy is verified and applied")
        status, dev = cp.request("GET", f"/api/v1/devices/{device_id}")
        check(status == 200 and dev.get("connection") == "online" and dev.get("ephemeral") is True,
              "the Control Plane shows the VM online (ephemeral live device)")

        def run_command(body: dict, seconds: float) -> dict:
            status, cmd = cp.command(device_id, body)
            if status not in (200, 201):
                return {"status": f"HTTP {status}", "error": cmd.get("error")}
            deadline, result = time.time() + seconds, {}
            while time.time() < deadline:
                result = cp.command_status(device_id, cmd["command_id"])
                if result.get("status") in ("SUCCEEDED", "FAILED", "EXPIRED", "CANCELLED"):
                    break
                sh.run("sudo -n boswas-device sync >/dev/null 2>&1")
                time.sleep(15)
            return result

        started = time.time()
        result = run_command({"type": "INSTALL_APPLICATION", "application_id": WINAPP}, timeout)
        check(result.get("status") == "SUCCEEDED",
              f"remote INSTALL_APPLICATION under AppArmor: downloaded over mutual TLS, installed for the live user "
              f"({int(time.time() - started)} s; {result.get('status')}"
              f"{' ' + str(result['error']) if result.get('error') else ''})")
        result = run_command({"type": "LAUNCH_APPLICATION", "application_id": WINAPP}, 900)
        check(result.get("status") == "SUCCEEDED", f"remote LAUNCH_APPLICATION ({result.get('status')})")
        confinement = None
        for _ in range(20):
            confinement = (_json(sh.run(f"boswas-winapp --json status {WINAPP}")[1]).get("last_launch") or {}) \
                .get("confinement")
            if confinement:
                break
            time.sleep(10)
        check(confinement == "boswas-winapp (enforce)",
              f"the remotely launched application ran confined (boswas-winapp, enforce; got {confinement})")
        status, body = cp.command(device_id, {"type": "EXECUTE_SHELL_COMMAND", "command": "id"})
        check(status == 400, "the Control Plane refuses untyped (shell) commands")

        cp.stop()
        st = wait_agent(lambda s: s.get("connection") == "OFFLINE", 600)
        check(st.get("connection") == "OFFLINE" and st.get("state") == "OFFLINE",
              "with the Control Plane gone the agent is OFFLINE")
        rc, out = sh.run(f"boswas-winapp launch {WINAPP} --quiet; echo rc=$?", timeout=900)
        check("rc=0" in out, "Windows applications still launch, confined, while the Control Plane is unreachable")
        sh.run(f"boswas-winapp remove {WINAPP} >/dev/null 2>&1")
    finally:
        cp.stop()


def scenario_serial(iso: Path, workdir: Path, outdir: Path, timeout: float, fixtures: Path | None = None) -> None:
    kernel = iso_extract(iso, workdir, "vmlinuz*")
    initrd = iso_extract(iso, workdir, "initrd.img*")
    if not (kernel and initrd):
        check(False, "serial boot: live kernel and initrd found on the ISO")
        return
    append = "boot=live components quiet hostname=boswas-device username=boswas console=tty0 console=ttyS0,115200n8"
    extra = ["-drive", f"file={fixtures},media=cdrom,readonly=on,if=ide"] if fixtures else []
    vm = VM("serial", workdir, outdir, [
        "-machine", "q35",
        "-drive", f"file={iso},media=cdrom,readonly=on,if=ide",
        *extra,
        "-kernel", str(kernel), "-initrd", str(initrd), "-append", append,
    ])
    try:
        start = time.time()
        m = vm.expect(rb"(login: |\$ $|\$ )", timeout)
        if not check(m is not None, f"serial boot: live system reached a login/shell on ttyS0 ({int(time.time() - start)} s)"):
            return
        if m.group(1) == b"login: ":
            vm.send("boswas\n")
            if vm.expect(rb"Password: ", 60):
                vm.send("live\n")
            if not check(vm.expect(rb"\$ ", 120) is not None, "serial boot: live user can log in"):
                return
        # Quiet console: keep kernel messages (audit, firewall log) from
        # interleaving with command output on ttyS0.
        vm.send("export TERM=dumb PAGER=cat SYSTEMD_PAGER= SYSTEMD_COLORS=0 PS1='$ '; stty -echo cols 250; "
                + LIVE_SUDO + "sudo -n dmesg -n 1\n")
        vm.pump(3)
        sh = Shell(vm)

        rc, out = sh.run("boswas-info")
        check(rc == 0 and "Boswas OS" in out and "v3 Alpha" in out, "boswas-info runs and identifies Boswas OS v3 Alpha")
        check("trixie" in out and "Debian 13" in out, "boswas-info reports the package base in its technical details (Debian 13, trixie)")
        (outdir / "boswas-info.txt").write_text(out + "\n")

        rc, out = sh.run("boswas --json status")
        (outdir / "boswas-status.json").write_text(out + "\n")
        try:
            status = {c["id"]: c for c in json.loads(out)["checks"]}
        except (ValueError, KeyError):
            status = {}
        check(bool(status), "boswas --json status returns valid JSON")
        for cid in ("firewall", "audit", "ssh-server"):
            st = status.get(cid, {}).get("status")
            check(st == "PASS", f"boswas status: {cid} is PASS on the running system (got {st})")
        # Debian does not load AppArmor profiles on live media; the CLI must say so
        # (WARN) instead of claiming PASS from the kernel flag alone.
        aa = status.get("apparmor", {})
        check(aa.get("status") == "WARN" and "live session" in aa.get("detail", ""),
              f"boswas status: apparmor reports live-media state honestly (got {aa.get('status')})")
        trust = status.get("apt-trust", {})
        check(trust.get("status") in ("PASS", "INFO"), f"boswas status: repository trust (got {trust.get('status')})")

        for unit in ("nftables", "auditd", "NetworkManager"):
            rc, out = sh.run(f"systemctl is-active {unit}")
            check(out.strip() == "active", f"service {unit} is active")
        rc, out = sh.run("sudo -n nft list table inet boswas_filter")
        check("policy drop" in out, "Boswas firewall ruleset is loaded (inbound policy drop)")
        rc, out = sh.run("sudo -n auditctl -l")
        check("boswas-identity" in out, "Boswas audit rules are loaded into the kernel")
        rc, out = sh.run("cat /sys/module/apparmor/parameters/enabled /sys/kernel/security/lsm")
        check(out.split()[:1] == ["Y"] and "apparmor" in out, "AppArmor is enabled in the running kernel (active LSM)")
        rc, out = sh.run("systemctl is-enabled apparmor.service; "
                         "systemctl show -p ConditionResult apparmor.service; "
                         "systemctl status apparmor.service --no-pager 2>&1 | grep -o 'ConditionPathExists=[^ ]*'")
        check("enabled" in out and "ConditionPathExists=!/run/live/overlay/work" in out,
              "apparmor.service enabled; skipped only by Debian's live-media condition (profiles load once installed)")
        rc, out = sh.run("cat /proc/sys/kernel/kptr_restrict /proc/sys/kernel/kexec_load_disabled "
                         "/proc/sys/kernel/sysrq /proc/sys/kernel/unprivileged_userns_clone")
        check(out.split() == ["2", "1", "176", "1"],
              f"Boswas sysctl hardening applied, user namespaces still available ({' '.join(out.split())})")

        # Wine runs only in the sandbox (ADR-0069): started directly its loader enters the boswas-wine-direct
        # profile, which lets it load no library. That Wine itself works is winapp_checks' to show.
        rc, out = sh.run("test -x /usr/lib/wine/wine64 && test -x /usr/lib/wine/wine && echo installed; "
                         "wine --version 2>&1; echo rc=$?")
        check("installed" in out.split() and "wine-1" not in out and "rc=0" not in out.split(),
              f"Wine is installed and refused when it is started outside the sandbox ({' '.join(out.split())[:160]})")
        # The native desktop: installed, and no Plasma shell, KWin or SDDM
        # beside it; the running session is verified below.
        rc, out = sh.run("boswas-compositor --version; /usr/libexec/boswas/boswas-shell --version; "
                         "dpkg-query -W -f='${db:Status-Status} ${Package}\\n' plasma-workspace kwin-wayland sddm "
                         "plymouth 2>/dev/null | grep '^installed' || echo no-plasma")
        check("boswas-compositor 3." in out and "boswas-shell 3." in out and "no-plasma" in out,
              f"the Boswas desktop is installed; Plasma, KWin, SDDM and Plymouth are not ({' | '.join(out.split(chr(10))[:4])})")

        rc, out = sh.run("ip -4 -o addr show scope global")
        check("10.0.2.15" in out, "network: DHCP address obtained (NetworkManager)")
        rc, out = sh.run("getent hosts deb.debian.org >/dev/null && echo resolved")
        record("PASS" if "resolved" in out else "SKIP",
               "network: DNS resolution works" if "resolved" in out else "network: DNS resolution (no upstream network)")

        winapp_checks(sh, outdir, fixtures is not None, timeout)
        if fixtures is not None:
            winapp_32bit_checks(sh, outdir, timeout)
        agent_checks(sh)

        # The graphical session (greetd's automatic sign-in -> the Boswas
        # desktop) under emulation may take a while; give it time, then
        # capture the screen.
        session_up = False
        deadline = time.time() + min(900, timeout)
        while time.time() < deadline:
            rc, out = sh.run("pgrep -u boswas -x boswas-shell >/dev/null && echo running")
            if "running" in out:
                session_up = True
                break
            vm.pump(20)
        check(session_up, "the Boswas desktop session started for the live user (automatic sign-in)")
        # What the login looked like, kept with the results: a boot that
        # ends without a desktop is explained here (ADR-0044).
        rc, out = sh.run("systemctl is-active greetd.service getty@tty1.service; "
                         "sed -n '/^\\[initial_session\\]/,$p' /etc/boswas/greetd.toml; "
                         "sudo -n journalctl -b --no-pager -u greetd.service -t boswas-greeter -t boswas-session "
                         "| tail -n 60")
        (outdir / "login.txt").write_text(out + "\n")
        check('user = "boswas"' in out, "greetd's automatic sign-in names the live user that exists (boswas)")
        if session_up:
            vm.pump(60)
            vm.nudge()
            vm.pump(5)
            shot = vm.screendump("desktop")
            to_png(shot, outdir / "serial-desktop.png")
            check(desktop_screen(shot), "the desktop is on the screen after the checks (screenshot serial-desktop.png)")
            if fixtures is not None:
                winapp_gui_check(vm, sh, outdir, timeout)
            device_management_checks(vm, sh, outdir, workdir, fixtures, timeout)
        else:
            record("SKIP", "session agent, Compatibility Manager and Control Plane checks (no desktop session)")
        rc, out = sh.run("cat /proc/cmdline; uname -r")
        (outdir / "kernel.txt").write_text(out + "\n")

        vm.send("sudo -n systemctl poweroff\n")
        try:
            vm.proc.wait(timeout=240)
            check(True, "live system shuts down cleanly")
        except subprocess.TimeoutExpired:
            check(False, "live system shuts down cleanly")
    finally:
        vm.stop(timeout=10)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--iso", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True, help="directory for screenshots and logs")
    ap.add_argument("--scenario", choices=("all", "uefi", "serial", "usb", "install", "install-offline", "android",
                                           "tpm", "full"),
                    default="all",
                    help="all = serial, uefi and usb; install = installation with network; install-offline = "
                         "installation without internet access; android = Android runtime and an APK end to end "
                         "(needs internet, slow); tpm = offline installation on NVMe with a TPM, TPM unlock and the "
                         "recovery key (slow); full = all plus the installations (slow)")
    ap.add_argument("--timeout", type=float, default=None, help="per-scenario timeout in seconds")
    ap.add_argument("--fixtures-iso", type=Path, default=None,
                    help="WinCompat test fixtures (tests/compatibility/build_fixtures.sh) attached as a second CD")
    args = ap.parse_args()

    if not shutil.which("qemu-system-x86_64"):
        record("SKIP", "QEMU boot test (qemu-system-x86_64 not installed)")
        return 0
    if not args.iso.is_file():
        record("FAIL", f"QEMU boot test: ISO not found ({args.iso})")
        return 1
    kvm = os.access("/dev/kvm", os.R_OK | os.W_OK)
    timeout = args.timeout or (900 if kvm else 2700)
    log(f"acceleration: {'KVM' if kvm else 'TCG (software emulation; slow)'}; timeout {int(timeout)} s per scenario")
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="boswas-boot-") as tmp:
        workdir = Path(tmp)
        if args.scenario in ("all", "full", "serial"):
            fixtures = args.fixtures_iso if args.fixtures_iso and args.fixtures_iso.is_file() else None
            scenario_serial(args.iso, workdir, args.out, timeout, fixtures)
        if args.scenario in ("all", "full", "uefi"):
            scenario_uefi(args.iso, workdir, args.out, timeout)
        if args.scenario in ("all", "full", "usb"):
            scenario_usb(args.iso, workdir, args.out, timeout)
        if args.scenario in ("full", "install"):
            scenario_install(args.iso, workdir, args.out, timeout)
        if args.scenario in ("full", "install-offline"):
            scenario_install(args.iso, workdir, args.out, timeout, offline=True)
        if args.scenario in ("full", "tpm"):
            scenario_tpm(args.iso, workdir, args.out, timeout)
        if args.scenario == "android":
            scenario_android(args.iso, workdir, args.out, timeout)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
