"""`boswas hwreport`: the hardware certification report of this computer.

Everything is read from /sys, /proc and a few read-only tools, so the report
works offline, from the Live USB and on an installed system. It never prints
personal data: no host name, user names, network names or addresses, and no
serial numbers, MAC addresses or UUIDs unless --include-serials is given.

The report is the input to the certification test plan
(docs/deployment/certification.md). Automatic findings point at what needs a
closer look; the manual checklist covers what software cannot see (keyboard
backlight and function keys, the lid, the speakers, the camera picture).
"""

from __future__ import annotations

import html
import json
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, checks, identity, system

SCHEMA = "boswas-hwreport/1"
FIRMWARE_INDEX = "/usr/share/boswas/firmware/index.tsv"
FIRMWARE_DIRS = ("/usr/lib/firmware", "/lib/firmware")
PCI_IDS = ("/usr/share/misc/pci.ids", "/usr/share/hwdata/pci.ids")
EFI_GLOBAL = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
# USB vendors whose devices with a vendor-specific interface are fingerprint
# readers on laptops (Synaptics, Goodix, Elan, Validity, AuthenTec, UPEK,
# Egis, FocalTech).
FINGERPRINT_VENDORS = {"06cb": "Synaptics", "27c6": "Goodix", "04f3": "Elan", "138a": "Validity",
                       "08ff": "AuthenTec", "147e": "UPEK", "1c7a": "Egis", "2808": "FocalTech"}
FIRMWARE_MESSAGE = re.compile(r"^(?P<driver>\S+?):? (?P<device>\S+?): (?:firmware: failed to load (?P<a>\S+)"
                              r"|Direct firmware load for (?P<b>\S+) failed)")
TIMESTAMP = re.compile(r"^\[\s*\d+(?:\.\d+)?\]\s*")
FIRMWARE_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+/-]{0,200}$")
RENDERER_LINE = re.compile(r"(?P<device>/dev/dri/\S+): drawing with (?P<renderer>OpenGL ES|pixman \(software\))")
PRINTABLE = re.compile(r"[^\x20-\x7e]")
MAX_TEXT = 200

# What software cannot see: asked with --checklist, otherwise listed as not checked.
CHECKLIST = (
    ("keyboard-backlight", "Keyboard backlight", "Does the keyboard backlight key turn the light on, change its "
     "level and turn it off?"),
    ("fn-brightness", "Brightness keys", "Do the screen brightness keys change the brightness and show the "
     "on-screen indicator?"),
    ("fn-volume", "Volume keys", "Do the volume up, down and mute keys work and show the on-screen indicator?"),
    ("fn-mic-mute", "Microphone mute key", "Does the microphone mute key mute the microphone, and does its light "
     "follow?"),
    ("fn-wireless", "Airplane mode key", "Does the airplane mode (wireless) key turn Wi-Fi and Bluetooth off "
     "and on again?"),
    ("fn-other", "Other function keys", "Do the remaining function keys (display switch, media, calculator, "
     "lock) do what their symbols show?"),
    ("touchpad", "Touchpad", "Do tap to click, two-finger scrolling and three-finger gestures work?"),
    ("lid", "Lid", "Does closing the lid put the computer to sleep, and does opening it wake it to the lock "
     "screen?"),
    ("speakers", "Speakers and headphones", "Does sound come out of the speakers, and does it move to "
     "headphones when they are plugged in?"),
    ("microphone", "Microphone", "Does the built-in microphone record (Sound settings shows the input level)?"),
    ("camera", "Camera", "Does the camera show a picture, and does its privacy light come on?"),
    ("external-display", "External display", "Does an external monitor on each video port (HDMI, USB-C) show "
     "the desktop at its full resolution?"),
)


def _clean(value: object, limit: int = MAX_TEXT) -> str | None:
    """Printable ASCII only, trimmed: firmware and devices write what they like."""
    if value is None:
        return None
    text = PRINTABLE.sub("", str(value)).strip()
    return text[:limit] or None


def _read(path: str) -> str | None:
    return _clean(system.read_text(path))


def _listdir(path: str) -> list[str]:
    try:
        return sorted(os.listdir(system.sysroot_path(path)))
    except OSError:
        return []


def _exists(path: str) -> bool:
    return system.sysroot_path(path).exists()


def _link_name(path: str) -> str | None:
    """The last component of a sysfs link (a driver's or a subsystem's name)."""
    try:
        return _clean(os.path.basename(os.readlink(system.sysroot_path(path))))
    except OSError:
        return None


def _link_target(path: str) -> str:
    try:
        return os.readlink(system.sysroot_path(path))
    except OSError:
        return ""


def _int(text: str | None, base: int = 10) -> int | None:
    try:
        return int(text, base) if text is not None else None
    except ValueError:
        return None


def _hex4(text: str | None) -> str | None:
    value = _int(text, 16) if text else None
    return f"{value:04x}" if value is not None else None


# --- PCI names ------------------------------------------------------------------

class PciNames:
    """Vendor and device names from pci.ids, read once and only for what is asked."""

    def __init__(self):
        self._loaded = False
        self._vendors: dict[str, str] = {}
        self._devices: dict[tuple[str, str], str] = {}

    def _load(self):
        self._loaded = True
        for path in PCI_IDS:
            text = system.read_text(path)
            if not text:
                continue
            vendor = None
            for line in text.splitlines():
                if not line or line.startswith("#"):
                    continue
                if line.startswith("C "):
                    break  # device classes follow the vendors
                if not line.startswith("\t"):
                    vendor = line[:4].lower()
                    self._vendors[vendor] = line[4:].strip()
                elif vendor and not line.startswith("\t\t"):
                    self._devices[(vendor, line[1:5].lower())] = line[5:].strip()
            return

    def name(self, vendor: str | None, device: str | None) -> str | None:
        if not vendor:
            return None
        if not self._loaded:
            self._load()
        v = self._vendors.get(vendor)
        d = self._devices.get((vendor, device or ""))
        return _clean(" ".join(x for x in (v, d) if x)) if (v or d) else None


def _pci(devdir: str, names: PciNames) -> dict:
    vendor, device = _hex4(_read(f"{devdir}/vendor")), _hex4(_read(f"{devdir}/device"))
    return {"bus": "pci", "id": f"{vendor}:{device}" if vendor and device else None,
            "name": names.name(vendor, device)}


def _usb_parent(devdir: str) -> str | None:
    """The USB device directory (with idVendor) of a device or one of its interfaces."""
    for candidate in (devdir, f"{devdir}/.."):
        if _exists(f"{candidate}/idVendor"):
            return candidate
    return None


def _bus_info(devdir: str, names: PciNames) -> dict:
    subsystem = _link_name(f"{devdir}/subsystem")
    if subsystem == "pci" or _exists(f"{devdir}/vendor") and _exists(f"{devdir}/class"):
        return _pci(devdir, names)
    if subsystem == "virtio" and _exists(f"{devdir}/../vendor"):
        # A virtio device (virtio_net, virtio_blk) sits below its PCI function.
        return {**_pci(f"{devdir}/..", names), "bus": "virtio"}
    usb = _usb_parent(devdir)
    if subsystem in ("usb", None) and usb:
        vendor, product = _read(f"{usb}/idVendor"), _read(f"{usb}/idProduct")
        name = " ".join(x for x in (_read(f"{usb}/manufacturer"), _read(f"{usb}/product")) if x)
        return {"bus": "usb", "id": f"{vendor}:{product}" if vendor and product else None, "name": name or None}
    return {"bus": subsystem, "id": None, "name": None}


# --- sections -------------------------------------------------------------------------

def system_section(include_serials: bool) -> dict:
    dmi = "/sys/class/dmi/id"
    chassis = _int(_read(f"{dmi}/chassis_type"))
    result = {
        "vendor": _read(f"{dmi}/sys_vendor"),
        "product": _read(f"{dmi}/product_name"),
        "version": _read(f"{dmi}/product_version"),
        "family": _read(f"{dmi}/product_family"),
        "board": " ".join(x for x in (_read(f"{dmi}/board_vendor"), _read(f"{dmi}/board_name")) if x) or None,
        "chassis": {3: "desktop", 4: "desktop", 6: "desktop", 7: "tower", 8: "portable", 9: "laptop",
                    10: "notebook", 13: "all-in-one", 14: "sub-notebook", 30: "tablet", 31: "convertible",
                    32: "detachable", 35: "mini PC", 36: "stick PC"}.get(chassis or 0, "other" if chassis else None),
        "firmware": {"vendor": _read(f"{dmi}/bios_vendor"), "version": _read(f"{dmi}/bios_version"),
                     "date": _read(f"{dmi}/bios_date")},
    }
    if include_serials:
        result["serials"] = {name: _read(f"{dmi}/{name}") for name in
                             ("product_serial", "board_serial", "chassis_serial", "product_uuid")}
    return result


def cpu_section() -> dict:
    model = vendor = microcode = None
    flags: set[str] = set()
    threads = 0
    cores: set[tuple[str, str]] = set()
    physical = core = "0"
    for line in (system.read_text("/proc/cpuinfo") or "").splitlines():
        key, _, value = (part.strip() for part in line.partition(":"))
        if key == "processor":
            threads += 1
        elif key == "model name" and model is None:
            model = _clean(value)
        elif key == "vendor_id" and vendor is None:
            vendor = _clean(value)
        elif key == "microcode" and microcode is None:
            microcode = _clean(value)
        elif key == "flags" and not flags:
            flags = set(value.split())
        elif key == "physical id":
            physical = value
        elif key == "core id":
            core = value
            cores.add((physical, core))
    return {"model": model, "vendor": vendor, "threads": threads or None, "cores": len(cores) or None,
            "microcode": microcode,
            "virtualization": "VT-x" if "vmx" in flags else "AMD-V" if "svm" in flags else None,
            "features": sorted(flags & {"aes", "avx2", "avx512f", "sha_ni", "x86-64-v3"}),
            "hypervisor": "hypervisor" in flags}


def memory_section() -> dict:
    values = {}
    for line in (system.read_text("/proc/meminfo") or "").splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "SwapTotal") and rest.split():
            values[key] = _int(rest.split()[0])
    gib = lambda kib: round(kib / 1024 / 1024, 1) if kib is not None else None  # noqa: E731
    return {"total_gib": gib(values.get("MemTotal")), "swap_gib": gib(values.get("SwapTotal"))}


def _efi_byte(name: str) -> int | None:
    data = system.read_bytes(f"/sys/firmware/efi/efivars/{name}-{EFI_GLOBAL}")
    return data[4] if data and len(data) >= 5 else None


def firmware_section() -> dict:
    uefi = system.boot_mode() == "UEFI"
    secure_boot = _efi_byte("SecureBoot") if uefi else None
    setup_mode = _efi_byte("SetupMode") if uefi else None
    tpm = "/sys/class/tpm/tpm0"
    version = _read(f"{tpm}/tpm_version_major")
    return {
        "boot_mode": "UEFI" if uefi else "BIOS",
        "uefi_bits": _int(_read("/sys/firmware/efi/fw_platform_size")) if uefi else None,
        "secure_boot": None if secure_boot is None else bool(secure_boot),
        "setup_mode": None if setup_mode is None else bool(setup_mode),
        "tpm": {
            "present": _exists(tpm),
            "version": f"{version}.0" if version else None,
            "driver": _link_name(f"{tpm}/device/driver"),
            "resource_manager": _exists("/dev/tpmrm0"),
        },
    }


def _renderer_from_log() -> dict:
    """What the compositor draws with, from its messages of this boot
    ("/dev/dri/card0: drawing with OpenGL ES")."""
    code, out = system.run(["journalctl", "-b", "0", "-t", "boswas-session", "-o", "cat", "--no-pager", "-q",
                            "-g", "drawing with"], timeout=20)
    found = {}
    if code == 0:
        for line in out.splitlines():
            match = RENDERER_LINE.search(line)
            if match:
                found[_clean(match.group("device"))] = ("gles" if match.group("renderer") == "OpenGL ES"
                                                        else "pixman")
    if not found:
        return {"renderer": None, "devices": {}, "source": "journal" if code == 0 else "unavailable"}
    renderers = set(found.values())
    return {"renderer": renderers.pop() if len(renderers) == 1 else "mixed", "devices": found, "source": "journal"}


def _compositor(command: str):
    """The data of the running compositor's answer to ``command`` (its control socket answers
    {"id": 1, "ok": true, "data": ...}); None outside a session or on any other answer."""
    if not os.environ.get("XDG_RUNTIME_DIR") or not os.environ.get("WAYLAND_DISPLAY"):
        return None
    code, out = system.run(["boswas-compositor", "--send", command], timeout=10)
    if code != 0 or not out:
        return None
    try:
        doc = json.loads(out)
    except ValueError:
        return None
    return doc.get("data") if isinstance(doc, dict) and doc.get("ok") is True else None


def _compositor_outputs() -> list[dict] | None:
    doc = _compositor("outputs")
    return [o for o in doc if isinstance(o, dict)] if isinstance(doc, list) else None


def _renderer() -> dict:
    """What the desktop draws with: the running compositor says it ("renderer" in its version answer);
    outside a session, or from a compositor that does not say, its messages of this boot."""
    version = _compositor("version")
    renderer = version.get("renderer") if isinstance(version, dict) else None
    if renderer in ("gles", "pixman"):
        return {"renderer": renderer, "devices": {}, "source": "compositor"}
    return _renderer_from_log()


def graphics_section(names: PciNames) -> dict:
    gpus = []
    for card in _listdir("/sys/class/drm"):
        if not re.fullmatch(r"card\d+", card):
            continue
        dev = f"/sys/class/drm/{card}/device"
        driver = _link_name(f"{dev}/driver")
        bus = _bus_info(dev, names)
        gpus.append({
            "card": card, **bus, "driver": driver,
            "driver_version": _read(f"/sys/module/{driver}/version") if driver else None,
            "boot_vga": _read(f"{dev}/boot_vga") == "1",
            "firmware_framebuffer_only": driver in ("simpledrm", "simple-framebuffer", "efifb", "vesafb"),
        })
    renderer = _renderer()
    return {"gpus": gpus, "render_nodes": len([n for n in _listdir("/sys/class/drm") if n.startswith("renderD")]),
            "compositor": renderer}


def parse_edid(data: bytes | None, include_serials: bool) -> dict | None:
    """Monitor name, size and preferred mode from the base EDID block."""
    if not data or len(data) < 128 or data[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return None
    word = (data[8] << 8) | data[9]
    pnp = "".join(chr(((word >> shift) & 0x1F) + 64) for shift in (10, 5, 0))
    result: dict = {"manufacturer": pnp if pnp.isalpha() else None,
                    "product_code": f"{data[11]:02x}{data[10]:02x}",
                    "year": 1990 + data[17] if data[17] else None,
                    "size_mm": [data[21] * 10, data[22] * 10] if data[21] and data[22] else None,
                    "name": None, "preferred": None, "refresh_range_hz": None,
                    "extensions": data[126]}
    for offset in (54, 72, 90, 108):
        block = data[offset:offset + 18]
        clock = block[0] | (block[1] << 8)
        if clock:
            h_active = block[2] | ((block[4] & 0xF0) << 4)
            h_blank = block[3] | ((block[4] & 0x0F) << 8)
            v_active = block[5] | ((block[7] & 0xF0) << 4)
            v_blank = block[6] | ((block[7] & 0x0F) << 8)
            total = (h_active + h_blank) * (v_active + v_blank)
            if result["preferred"] is None and total:
                result["preferred"] = {"width": h_active, "height": v_active,
                                       "refresh_hz": round(clock * 10000 / total, 2)}
            continue
        tag = block[3]
        text = block[5:18].split(b"\n")[0].decode("ascii", "replace")
        if tag == 0xFC:
            result["name"] = _clean(text)
        elif tag == 0xFF and include_serials:
            result["serial"] = _clean(text)
        elif tag == 0xFD:
            result["refresh_range_hz"] = [block[5], block[6]]
    if include_serials:
        number = int.from_bytes(data[12:16], "little")
        result["serial_number"] = number or None
    return result


def displays_section(include_serials: bool) -> list[dict]:
    outputs = {o.get("name"): o for o in (_compositor_outputs() or [])}
    displays = []
    for name in _listdir("/sys/class/drm"):
        match = re.fullmatch(r"card\d+-(.+)", name)
        if not match or name.startswith("card") is False:
            continue
        base = f"/sys/class/drm/{name}"
        if not _exists(f"{base}/status"):
            continue
        connector = match.group(1)
        connected = _read(f"{base}/status") == "connected"
        entry = {"connector": connector,
                 "internal": bool(re.match(r"(eDP|LVDS|DSI)", connector)),
                 "connected": connected}
        if connected:
            modes = (system.read_text(f"{base}/modes") or "").split()
            entry["modes"] = len(modes)
            entry["largest_mode"] = _clean(modes[0]) if modes else None
            entry["edid"] = parse_edid(system.read_bytes(f"{base}/edid"), include_serials)
            live = outputs.get(connector)
            if live:
                current = live.get("mode") or {}
                refreshes = [m.get("refresh") for m in live.get("modes", []) if isinstance(m, dict)]
                hz = lambda mhz: round(mhz / 1000, 2) if isinstance(mhz, (int, float)) else None  # noqa: E731
                entry["compositor"] = {
                    "mode": f"{current.get('width')}x{current.get('height')}" if current else None,
                    "refresh_hz": hz(current.get("refresh")),
                    "max_refresh_hz": max((hz(r) for r in refreshes if hz(r)), default=None),
                    "scale": live.get("scale"),
                    "adaptive_sync": live.get("adaptive_sync"),
                }
        displays.append(entry)
    return displays


def storage_section(include_serials: bool) -> list[dict]:
    disks = []
    for name in _listdir("/sys/block"):
        if re.match(r"(loop|ram|zram|dm-|md|sr|fd|nbd)", name):
            continue
        base = f"/sys/block/{name}"
        target = _link_target(base)
        if name.startswith("nvme"):
            transport = "NVMe"
        elif name.startswith("mmcblk"):
            transport = "eMMC/SD"
        elif "/usb" in target:
            transport = "USB"
        elif "/ata" in target:
            transport = "SATA"
        elif name.startswith("vd") or "/virtio" in target:
            transport = "virtio"
        else:
            transport = None
        sectors = _int(_read(f"{base}/size"))
        entry = {
            "name": name, "transport": transport,
            "model": _read(f"{base}/device/model"),
            "firmware": _read(f"{base}/device/firmware_rev") or _read(f"{base}/device/rev"),
            "size_gb": round(sectors * 512 / 1e9, 1) if sectors else None,
            "rotational": _read(f"{base}/queue/rotational") == "1",
            "removable": _read(f"{base}/removable") == "1",
            "driver": _link_name(f"{base}/device/driver") or _link_name(f"{base}/device/device/driver"),
        }
        if include_serials:
            entry["serial"] = _read(f"{base}/device/serial")
        disks.append(entry)
    return disks


def _ethtool_firmware(iface: str) -> str | None:
    code, out = system.run(["ethtool", "-i", iface], timeout=5)
    if code != 0:
        return None
    for line in out.splitlines():
        if line.startswith("firmware-version:"):
            value = _clean(line.split(":", 1)[1])
            return value if value and value.lower() != "n/a" else None
    return None


def network_section(names: PciNames, include_serials: bool) -> list[dict]:
    adapters = []
    for iface in _listdir("/sys/class/net"):
        base = f"/sys/class/net/{iface}"
        if not _exists(f"{base}/device"):
            continue  # loopback, bridges, tunnels, containers
        wireless = _exists(f"{base}/wireless") or _exists(f"{base}/phy80211")
        kind = "wifi" if wireless else ("ethernet" if _read(f"{base}/type") == "1" else "other")
        dev = f"{base}/device"
        entry = {"interface": iface if re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", iface) else None,
                 "type": kind, **_bus_info(dev, names), "driver": _link_name(f"{dev}/driver"),
                 "firmware": _ethtool_firmware(iface) if re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", iface) else None,
                 "link": _read(f"{base}/operstate")}
        if include_serials:
            entry["mac"] = _read(f"{base}/address")
        adapters.append(entry)
    return adapters


def bluetooth_section(names: PciNames) -> dict:
    controllers = []
    for hci in _listdir("/sys/class/bluetooth"):
        if not re.fullmatch(r"hci\d+", hci):
            continue
        dev = f"/sys/class/bluetooth/{hci}/device"
        controllers.append({"controller": hci, **_bus_info(dev, names), "driver": _link_name(f"{dev}/driver")})
    switches = []
    for rf in _listdir("/sys/class/rfkill"):
        base = f"/sys/class/rfkill/{rf}"
        switches.append({"type": _read(f"{base}/type"), "name": _read(f"{base}/name"),
                         "soft_blocked": _read(f"{base}/soft") == "1", "hard_blocked": _read(f"{base}/hard") == "1"})
    return {"controllers": controllers, "rfkill": switches}


def audio_section(names: PciNames) -> dict:
    cards = []
    for card in _listdir("/sys/class/sound"):
        if not re.fullmatch(r"card\d+", card):
            continue
        dev = f"/sys/class/sound/{card}/device"
        driver = _link_name(f"{dev}/driver")
        cards.append({"card": card, "label": _read(f"/sys/class/sound/{card}/id"), **_bus_info(dev, names),
                      "driver": driver})
    drivers = " ".join(c["driver"] or "" for c in cards)
    if "sof" in drivers:
        stack = "SOF"
    elif "snd_hda_intel" in drivers or "snd-hda-intel" in drivers:
        stack = "HDA"
    elif cards:
        stack = "other"
    else:
        stack = None
    return {"cards": cards, "stack": stack}


def camera_section(names: PciNames) -> list[dict]:
    cameras = []
    for video in _listdir("/sys/class/video4linux"):
        base = f"/sys/class/video4linux/{video}"
        dev = f"{base}/device"
        cameras.append({"node": video, "label": _read(f"{base}/name"), **_bus_info(dev, names),
                        "driver": _link_name(f"{dev}/driver")})
    # MIPI cameras on an Intel IPU need libcamera support rather than a UVC driver.
    for dev in _listdir("/sys/bus/pci/devices"):
        driver = _link_name(f"/sys/bus/pci/devices/{dev}/driver")
        if driver and driver.startswith(("intel-ipu", "intel_ipu")):
            cameras.append({"node": None, "label": "Intel IPU (MIPI camera)", "bus": "pci", "id": None, "name": None,
                            "driver": driver})
    return cameras


def usb_devices() -> list[dict]:
    devices = []
    for dev in _listdir("/sys/bus/usb/devices"):
        base = f"/sys/bus/usb/devices/{dev}"
        vendor = _read(f"{base}/idVendor")
        if not vendor:
            continue
        devices.append({"id": f"{vendor}:{_read(f'{base}/idProduct') or ''}",
                        "name": " ".join(x for x in (_read(f"{base}/manufacturer"), _read(f"{base}/product")) if x)
                        or None, "path": dev})
    return devices


def fingerprint_section(usb: list[dict]) -> list[dict]:
    """USB fingerprint readers: named so, or from a vendor whose USB devices on
    laptops are fingerprint readers (Elan's only in its 0c.. product range,
    as Elan also makes touch screens)."""
    readers = []
    for device in usb:
        vendor, _, product = device["id"].partition(":")
        named = "finger" in (device["name"] or "").lower()
        known = vendor in FINGERPRINT_VENDORS and (vendor != "04f3" or product.startswith("0c"))
        if named or known:
            readers.append({"id": device["id"], "name": device["name"] or FINGERPRINT_VENDORS.get(vendor)})
    return readers


def battery_section(include_serials: bool) -> dict:
    batteries, ac = [], None
    for supply in _listdir("/sys/class/power_supply"):
        base = f"/sys/class/power_supply/{supply}"
        kind = _read(f"{base}/type")
        if kind == "Mains":
            ac = _read(f"{base}/online") == "1"
        if kind != "Battery" or _read(f"{base}/scope") == "Device":
            continue  # a mouse's or a pen's battery
        full = _int(_read(f"{base}/energy_full")) or _int(_read(f"{base}/charge_full"))
        design = _int(_read(f"{base}/energy_full_design")) or _int(_read(f"{base}/charge_full_design"))
        entry = {"name": supply, "status": _read(f"{base}/status"), "capacity_percent": _int(_read(f"{base}/capacity")),
                 "health_percent": round(full * 100 / design, 1) if full and design else None,
                 "design_wh": round(design / 1e6, 1) if design and _exists(f"{base}/energy_full_design") else None,
                 "cycle_count": _int(_read(f"{base}/cycle_count")), "technology": _read(f"{base}/technology"),
                 "manufacturer": _read(f"{base}/manufacturer"), "model": _read(f"{base}/model_name")}
        if include_serials:
            entry["serial"] = _read(f"{base}/serial_number")
        batteries.append(entry)
    return {"batteries": batteries, "ac_online": ac}


def power_section(memory: dict) -> dict:
    states = (system.read_text("/sys/power/state") or "").split()
    mem_sleep = (system.read_text("/sys/power/mem_sleep") or "").split()
    selected = next((m.strip("[]") for m in mem_sleep if m.startswith("[")), None)
    swap, ram = memory.get("swap_gib"), memory.get("total_gib")
    return {
        "states": states,
        "mem_sleep": [m.strip("[]") for m in mem_sleep],
        "mem_sleep_default": selected,
        "suspend": "mem" in states or "freeze" in states,
        "deep_sleep": "deep" in [m.strip("[]") for m in mem_sleep],
        "hibernate_possible": "disk" in states and bool(swap and ram and swap >= ram),
        "lid_switch": any("Lid Switch" in (d.get("name") or "") for d in input_devices()),
    }


def input_devices() -> list[dict]:
    devices, name = [], None
    for line in (system.read_text("/proc/bus/input/devices") or "").splitlines():
        if line.startswith("N: Name="):
            name = _clean(line[len("N: Name="):].strip().strip('"'))
        elif line.startswith("H: Handlers=") and name:
            handlers = line[len("H: Handlers="):].split()
            lowered = name.lower()
            if "touchpad" in lowered or "trackpad" in lowered:
                kind = "touchpad"
            elif "touchscreen" in lowered:
                kind = "touchscreen"
            elif "pen" in lowered or "stylus" in lowered:
                kind = "pen"
            elif "lid switch" in lowered:
                kind = "lid"
            elif "kbd" in handlers or "keyboard" in lowered:
                kind = "keys"
            elif "mouse" in " ".join(handlers):
                kind = "pointer"
            else:
                kind = "other"
            devices.append({"name": name, "kind": kind})
            name = None
    return devices


def keyboard_backlight() -> list[dict]:
    lights = []
    for led in _listdir("/sys/class/leds"):
        if "kbd_backlight" in led:
            lights.append({"name": _clean(led), "max_brightness": _int(_read(f"/sys/class/leds/{led}/max_brightness"))})
    return lights


def _kernel_log() -> tuple[str, str]:
    code, out = system.run(["journalctl", "-k", "-b", "0", "-o", "cat", "--no-pager", "-q"], timeout=30)
    if code == 0 and out:
        return out, "journal"
    code, out = system.run(["dmesg", "--notime"], timeout=30)
    if code == 0 and out:
        return out, "dmesg"
    return "", "unavailable"


def firmware_files_section() -> dict:
    """Firmware files the drivers asked for and did not find in this boot,
    and the Debian package that ships each (the image's firmware index)."""
    text, source = _kernel_log()
    missing: dict[str, dict] = {}
    for raw in text.splitlines():
        match = FIRMWARE_MESSAGE.match(TIMESTAMP.sub("", raw.strip()))
        if not match:
            continue
        name = match.group("a") or match.group("b")
        if name in missing or not FIRMWARE_FILE.fullmatch(name) or ".." in name or name == "iwl-debug-yoyo.bin":
            continue
        missing[name] = {"file": name, "driver": _clean(match.group("driver")), "package": None,
                         "present_now": any(_exists(f"{d}/{name}") for d in FIRMWARE_DIRS)}
    if missing:
        for line in (system.read_text(FIRMWARE_INDEX) or "").splitlines():
            path, _, package = line.partition("\t")
            if path in missing and missing[path]["package"] is None:
                missing[path]["package"] = _clean(package)
    return {"source": source, "missing": list(missing.values())}


def _findings(report: dict) -> list[dict]:
    """What needs a closer look before the model can be certified."""
    out = []

    def add(level, area, text):
        out.append({"level": level, "area": area, "text": text})

    fw = report["firmware"]
    if fw["boot_mode"] != "UEFI":
        add("blocker", "firmware", "Started in legacy BIOS mode: certification needs UEFI with Secure Boot.")
    elif fw["secure_boot"] is False:
        add("warning", "firmware", "Secure Boot is off. Turn it on in the firmware settings and test again.")
    if not fw["tpm"]["present"]:
        add("warning", "firmware", "No TPM found: device encryption falls back to the passphrase and recovery key.")
    elif fw["tpm"]["version"] and not fw["tpm"]["version"].startswith("2"):
        add("warning", "firmware", f"TPM {fw['tpm']['version']}: TPM unlock needs TPM 2.0.")
    gpus = report["graphics"]["gpus"]
    if not gpus:
        add("blocker", "graphics", "No graphics device was found.")
    elif all(g["firmware_framebuffer_only"] for g in gpus):
        add("blocker", "graphics", "No graphics driver is loaded (firmware framebuffer only).")
    for gpu in gpus:
        if gpu["driver"] is None and not gpu["firmware_framebuffer_only"]:
            add("blocker", "graphics", f"{gpu['name'] or gpu['id']}: no driver is bound.")
    renderer = report["graphics"]["compositor"]["renderer"]
    if renderer == "pixman":
        add("warning", "graphics", "The desktop draws in software (pixman), not with OpenGL ES: check the GPU driver.")
    for nic in report["network"]:
        if nic["driver"] is None:
            add("blocker", "network", f"{nic['type']} adapter {nic['id'] or ''} has no driver.")
    if not any(n["type"] == "wifi" for n in report["network"]) and report["system"].get("chassis") in (
            "laptop", "notebook", "portable", "convertible", "detachable", "sub-notebook"):
        add("blocker", "network", "No Wi-Fi adapter is working on this portable computer.")
    for item in report["firmware_files"]["missing"]:
        if not item["present_now"]:
            pkg = f" (package {item['package']})" if item["package"] else " (no Debian package ships it)"
            add("blocker", "firmware files", f"{item['driver']} could not load {item['file']}{pkg}.")
    if report["firmware_files"]["source"] == "unavailable":
        add("info", "firmware files", "The kernel messages could not be read: run as root (sudo boswas hwreport) "
            "to check for missing firmware.")
    if report["audio"]["stack"] is None:
        add("warning", "audio", "No sound card was found.")
    for camera in report["camera"]:
        if (camera["driver"] or "").startswith(("intel-ipu", "intel_ipu")):
            add("warning", "camera", "MIPI camera on an Intel IPU: needs libcamera support, which is not certified.")
    for reader in report["fingerprint"]:
        add("info", "fingerprint", f"Fingerprint reader {reader['id']} found: Boswas OS does not support "
            "fingerprint sign-in (fprintd is not part of the image).")
    power = report["power"]
    if not power["suspend"]:
        add("blocker", "power", "The kernel offers no suspend state.")
    elif power["mem_sleep"] and not power["deep_sleep"]:
        add("info", "power", "Only s2idle (Modern Standby) sleep: measure the battery drain while asleep.")
    for battery in report["battery"]["batteries"]:
        if battery["health_percent"] is not None and battery["health_percent"] < 70:
            add("warning", "battery", f"{battery['name']} holds {battery['health_percent']} % of its design "
                "capacity: battery life results will be low.")
    for check in report["posture"]["checks"]:
        if check["status"] == checks.FAIL:
            add("warning", "posture", f"{check['title']}: {check['detail']}")
    return out


def collect(include_serials: bool = False, manual: dict | None = None) -> dict:
    names = PciNames()
    ident = identity.os_identity()
    memory = memory_section()
    usb = usb_devices()
    results = checks.run_checks()
    report = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "tool": f"boswas {__version__}",
        "serials_included": include_serials,
        "os": {"name": ident["name"], "version": ident["version"], "build": ident["build"]["id"],
               "kernel": ident["kernel"], "live_session": ident["live_session"]},
        "system": system_section(include_serials),
        "cpu": cpu_section(),
        "memory": memory,
        "firmware": firmware_section(),
        "graphics": graphics_section(names),
        "displays": displays_section(include_serials),
        "storage": storage_section(include_serials),
        "network": network_section(names, include_serials),
        "bluetooth": bluetooth_section(names),
        "audio": audio_section(names),
        "camera": camera_section(names),
        "fingerprint": fingerprint_section(usb),
        "battery": battery_section(include_serials),
        "power": power_section(memory),
        "input": {"devices": input_devices(), "keyboard_backlight": keyboard_backlight()},
        "usb": [{"id": d["id"], "name": d["name"]} for d in usb],
        "firmware_files": firmware_files_section(),
        "posture": {"compliance": checks.compliance(results), "checks": [c.to_dict() for c in results]},
        "manual": [{"id": cid, "title": title, "question": question,
                    "result": (manual or {}).get(cid, {}).get("result", "not checked"),
                    "note": (manual or {}).get(cid, {}).get("note")}
                   for cid, title, question in CHECKLIST],
    }
    report["findings"] = _findings(report)
    return report


# --- the manual checklist --------------------------------------------------------------

def ask_checklist(ask, say) -> dict:
    """Ask every checklist question: y(es), n(o) or s(kip); a "no" asks for a
    short note. ask(prompt) returns the answer, say(text) prints."""
    answers = {}
    say("Manual checks: answer y (works), n (does not work) or s (skip).")
    for cid, title, question in CHECKLIST:
        while True:
            reply = (ask(f"{title}: {question} [y/n/s] ") or "").strip().lower()
            if reply in ("y", "yes", "n", "no", "s", "skip", ""):
                break
            say("Please answer y, n or s.")
        if reply in ("y", "yes"):
            answers[cid] = {"result": "works"}
        elif reply in ("n", "no"):
            note = _clean(ask("What happens? (one line, optional) "), 300)
            answers[cid] = {"result": "fails", "note": note}
        else:
            answers[cid] = {"result": "skipped"}
    return answers


# --- output -----------------------------------------------------------------------------

def _fmt(value) -> str:
    if value is None or value == [] or value == {}:
        return "unknown"
    if value is True:
        return "yes"
    if value is False:
        return "no"
    if isinstance(value, list):
        return ", ".join(_fmt(v) for v in value)
    return str(value)


def _rows(report: dict) -> list[tuple[str, list[tuple[str, str]]]]:
    """The report as titled sections of (label, value) rows, for Markdown and HTML."""
    s, cpu, mem, fw = report["system"], report["cpu"], report["memory"], report["firmware"]
    sections = [
        ("Computer", [("Model", _model(report)), ("Version", _fmt(s["version"])),
                      ("Family", _fmt(s["family"])), ("Type", _fmt(s["chassis"])), ("Board", _fmt(s["board"])),
                      ("Firmware", f"{_fmt(s['firmware']['vendor'])} {_fmt(s['firmware']['version'])} "
                                   f"({_fmt(s['firmware']['date'])})")]
         + [(f"Serial: {k}", _fmt(v)) for k, v in (s.get("serials") or {}).items()]),
        ("Boswas OS", [("Version", _fmt(report["os"]["version"])), ("Build", _fmt(report["os"]["build"])),
                       ("Kernel", _fmt(report["os"]["kernel"])),
                       ("Session", "Live USB" if report["os"]["live_session"] else "installed")]),
        ("Processor and memory", [("CPU", _fmt(cpu["model"])),
                                  ("Cores / threads", f"{_fmt(cpu['cores'])} / {_fmt(cpu['threads'])}"),
                                  ("Virtualization", _fmt(cpu["virtualization"])),
                                  ("Running in a virtual machine", _fmt(cpu["hypervisor"])),
                                  ("Memory", f"{_fmt(mem['total_gib'])} GiB"),
                                  ("Swap", f"{_fmt(mem['swap_gib'])} GiB")]),
        ("Firmware, Secure Boot and TPM", [("Boot mode", fw["boot_mode"] + (f" ({fw['uefi_bits']}-bit)"
                                                                           if fw["uefi_bits"] else "")),
                                           ("Secure Boot", _fmt(fw["secure_boot"])),
                                           ("Setup mode", _fmt(fw["setup_mode"])),
                                           ("TPM", f"{_fmt(fw['tpm']['version'])} via {_fmt(fw['tpm']['driver'])}"
                                            if fw["tpm"]["present"] else "not found")]),
    ]
    g = report["graphics"]
    rows = [(f"GPU {x['card']}", f"{_fmt(x['name'] or x['id'])} [{_fmt(x['id'])}], driver {_fmt(x['driver'])}"
             + (f" {x['driver_version']}" if x["driver_version"] else "")
             + (" (boot display)" if x["boot_vga"] else ""))
            for x in g["gpus"]]
    comp = g["compositor"]
    rows.append(("Desktop draws with", {"gles": "OpenGL ES", "pixman": "pixman (software)", "mixed": "mixed"}
                 .get(comp["renderer"], f"unknown (compositor log: {comp['source']})")))
    for d in report["displays"]:
        if not d["connected"]:
            continue
        edid = d.get("edid") or {}
        pref = edid.get("preferred") or {}
        live = d.get("compositor") or {}
        text = (f"{_fmt(edid.get('manufacturer'))} {_fmt(edid.get('name'))}, "
                f"{pref.get('width', '?')}x{pref.get('height', '?')} at {_fmt(pref.get('refresh_hz'))} Hz")
        if edid.get("refresh_range_hz"):
            text += f", range {edid['refresh_range_hz'][0]}-{edid['refresh_range_hz'][1]} Hz"
        if live:
            text += (f"; in use {_fmt(live.get('mode'))} at {_fmt(live.get('refresh_hz'))} Hz, "
                     f"scale {_fmt(live.get('scale'))}")
        rows.append((f"Display {d['connector']}" + (" (built in)" if d["internal"] else ""), text))
    sections.append(("Graphics and displays", rows))
    sections.append(("Storage", [(d["name"], f"{_fmt(d['transport'])} {_fmt(d['model'])}, {_fmt(d['size_gb'])} GB, "
                                  f"firmware {_fmt(d['firmware'])}" + (", removable" if d["removable"] else "")
                                  + (f", serial {d['serial']}" if d.get("serial") else ""))
                                 for d in report["storage"]]))
    net = [(f"{n['type']} {_fmt(n['interface'])}", f"{_fmt(n['name'] or n['id'])} [{_fmt(n['id'])}], driver "
            f"{_fmt(n['driver'])}, firmware {_fmt(n['firmware'])}, link {_fmt(n['link'])}"
            + (f", MAC {n['mac']}" if n.get("mac") else "")) for n in report["network"]]
    bt = report["bluetooth"]
    net += [(f"Bluetooth {c['controller']}",
             f"{_fmt(c['name'] or c['id'])} [{_fmt(c['id'])}], driver {_fmt(c['driver'])}")
            for c in bt["controllers"]]
    net += [(f"Radio switch {r['type']}", f"{'blocked' if r['soft_blocked'] or r['hard_blocked'] else 'on'}"
             + (" (hardware switch)" if r["hard_blocked"] else "")) for r in bt["rfkill"]]
    sections.append(("Network and Bluetooth", net))
    av = [(f"Sound {c['card']}", f"{_fmt(c['label'])}: {_fmt(c['name'] or c['id'])}, driver {_fmt(c['driver'])}")
          for c in report["audio"]["cards"]]
    av.append(("Sound stack", _fmt(report["audio"]["stack"])))
    av += [(f"Camera {_fmt(c['node'])}", f"{_fmt(c['label'])} [{_fmt(c['id'])}], driver {_fmt(c['driver'])}")
           for c in report["camera"]]
    av += [("Fingerprint reader", f"{_fmt(f['name'])} [{f['id']}]") for f in report["fingerprint"]]
    sections.append(("Sound, camera, fingerprint", av))
    p, b = report["power"], report["battery"]
    pw = [(b_["name"], f"{_fmt(b_['status'])}, {_fmt(b_['capacity_percent'])} % charged, health "
           f"{_fmt(b_['health_percent'])} %, design {_fmt(b_['design_wh'])} Wh, {_fmt(b_['cycle_count'])} cycles, "
           f"{_fmt(b_['manufacturer'])} {_fmt(b_['model'])}") for b_ in b["batteries"]]
    pw += [("Mains power", _fmt(b["ac_online"])), ("Sleep states", _fmt(p["states"])),
           ("Suspend to RAM", f"{_fmt(p['mem_sleep'])} (default {_fmt(p['mem_sleep_default'])})"),
           ("Hibernation possible", _fmt(p["hibernate_possible"])), ("Lid switch", _fmt(p["lid_switch"])),
           ("Keyboard backlight", ", ".join(k["name"] for k in report["input"]["keyboard_backlight"]) or "none"),
           ("Touchpad", _fmt(any(d["kind"] == "touchpad" for d in report["input"]["devices"]))),
           ("Touchscreen", _fmt(any(d["kind"] == "touchscreen" for d in report["input"]["devices"])))]
    sections.append(("Power and input", pw))
    fwf = report["firmware_files"]
    sections.append(("Missing firmware files", [(m["file"], f"{_fmt(m['driver'])}, package {_fmt(m['package'])}"
                                                 + (", present now" if m["present_now"] else ""))
                                                for m in fwf["missing"]]
                     or [("Result", "none reported" if fwf["source"] != "unavailable"
                          else "unknown: run as root to read the kernel messages")]))
    posture = report["posture"]
    sections.append(("Posture checks (" + posture["compliance"]["state"] + ")",
                     [(c["title"], f"{c['status']}: {c['detail']}") for c in posture["checks"]]))
    sections.append(("Manual checks", [(m["title"], m["result"] + (f": {m['note']}" if m.get("note") else ""))
                                       for m in report["manual"]]))
    return sections


def _model(report: dict) -> str:
    s = report["system"]
    return " ".join(x for x in (s["vendor"], s["product"]) if x) or "unknown computer"


def _md_cell(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("<", "&lt;")


def to_markdown(report: dict) -> str:
    s = report["system"]
    lines = [f"# Hardware report: {_md_cell(_model(report))}", "",
             f"Generated {report['generated_at']} by {report['tool']} ({report['schema']}). "
             + ("Serial numbers are included." if report["serials_included"] else "No serial numbers or addresses."),
             "", "## Findings", ""]
    if report["findings"]:
        lines += [f"- **{f['level']}** ({f['area']}): {_md_cell(f['text'])}" for f in report["findings"]]
    else:
        lines.append("- none")
    for title, rows in _rows(report):
        lines += ["", f"## {title}", "", "| | |", "|---|---|"]
        lines += [f"| {_md_cell(k)} | {_md_cell(v)} |" for k, v in rows] or ["| | none |"]
    return "\n".join(lines) + "\n"


def to_html(report: dict) -> str:
    e = html.escape
    s = report["system"]
    title = f"Hardware report: {_model(report)}"
    parts = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             f"<title>{e(title)}</title>",
             "<style>body{font-family:sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;line-height:1.4}"
             "table{border-collapse:collapse;width:100%}td{border-bottom:1px solid;padding:.25rem .5rem;"
             "vertical-align:top}td:first-child{width:30%;font-weight:600}</style></head><body>",
             f"<h1>{e(title)}</h1>",
             f"<p>Generated {e(report['generated_at'])} by {e(report['tool'])} ({e(report['schema'])}). "
             + ("Serial numbers are included." if report["serials_included"] else "No serial numbers or addresses.")
             + "</p>", "<h2>Findings</h2><ul>"]
    parts += [f"<li><strong>{e(f['level'])}</strong> ({e(f['area'])}): {e(f['text'])}</li>"
              for f in report["findings"]] or ["<li>none</li>"]
    parts.append("</ul>")
    for heading, rows in _rows(report):
        parts.append(f"<h2>{e(heading)}</h2><table>")
        parts += [f"<tr><td>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in rows] or ["<tr><td></td><td>none</td></tr>"]
        parts.append("</table>")
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def _slug(report: dict) -> str:
    s = report["system"]
    text = "-".join(x for x in (s["vendor"], s["product"]) if x) or "computer"
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "computer"


def _invoking_user() -> tuple[int, int] | None:
    """The person who ran `sudo boswas hwreport`: the uid and gid sudo puts in
    SUDO_UID and SUDO_GID. None unless this runs as root through sudo."""
    if os.geteuid() != 0:
        return None
    try:
        uid, gid = int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"])
    except (KeyError, ValueError):
        return None
    return (uid, gid) if uid > 0 and gid >= 0 else None


def _hand_over(fd: int, owner: tuple[int, int] | None) -> None:
    """Give what fd names to owner. A file system without owners (a FAT
    stick: the mount decides) refuses it; the report is written all the same."""
    if owner is None:
        return
    try:
        os.fchown(fd, *owner)
    except OSError:
        pass


def _write_new(path: Path | str, text: str, dir_fd: int | None = None,
               owner: tuple[int, int] | None = None) -> None:
    """Create the file; never overwrite, never follow a link (O_EXCL|O_NOFOLLOW)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600,
                 dir_fd=dir_fd)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        _hand_over(handle.fileno(), owner)
        handle.write(text)


def _missing_dirs(directory: Path) -> list[str]:
    """The components of directory that do not exist yet, outermost first."""
    missing = []
    path = Path(os.path.abspath(directory))
    while not os.path.lexists(path) and path != path.parent:
        missing.append(path.name)
        path = path.parent
    return missing[::-1]


def write_files(report: dict, outdir: str) -> list[Path]:
    """Writes the report's three files into outdir. Run through sudo, the
    files and the directories this made belong to the person who ran sudo,
    not to root, so they can open the report and write beside it; a
    directory that was already there keeps its owner."""
    directory = Path(outdir)
    owner = _invoking_user()
    created = _missing_dirs(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = os.lstat(directory)
    if not stat.S_ISDIR(info.st_mode):
        raise OSError(f"{directory} is not a directory")
    stamp = report["generated_at"].replace(":", "").replace("-", "")
    base = directory / f"boswas-hwreport-{_slug(report)}-{stamp}"
    paths = [base.with_suffix(".json"), base.with_suffix(".md"), base.with_suffix(".html")]
    texts = [json.dumps(report, indent=2) + "\n", to_markdown(report), to_html(report)]
    dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        for path, text in zip(paths, texts):
            _write_new(path.name, text, dir_fd=dfd, owner=owner)
    finally:
        os.close(dfd)
    if owner is not None and created:
        # Down from the first directory that was already there, one component
        # at a time and never through a link, after the files are written.
        top = Path(os.path.abspath(directory))
        for _ in created:
            top = top.parent
        fd = os.open(top, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            for name in created:
                inner = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
                os.close(fd)
                fd = inner
                _hand_over(fd, owner)
        finally:
            os.close(fd)
    return paths
