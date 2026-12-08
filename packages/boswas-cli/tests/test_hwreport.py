"""`boswas hwreport`: the hardware certification report, read from stand-in /sys and /proc trees.

The trees imitate a laptop (Intel GPU with an eDP panel and an external
monitor, NVMe and USB disks, Intel Wi-Fi with missing firmware, Realtek
Ethernet, Bluetooth, SOF audio, a UVC camera, a Goodix fingerprint reader,
a battery, deep sleep, a keyboard backlight) and a virtual machine.
"""

import io
import json
import os
import stat
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_boswas_cli import CliTestCase, fake_run  # noqa: E402

from boswas_cli import hwreport, main, system  # noqa: E402

SERIALS = ("PF3XYZ12", "L1HF0ABC", "S6EUNX0R123456", "BAT-SN-998877", "a8:6d:aa:01:02:03", "MONSN0042",
           "4c4c4544-0042-3510-8051-b2c04f565a32")

KERNEL_LOG = """\
[    3.120000] iwlwifi 0000:00:14.3: Direct firmware load for iwlwifi-so-a0-gf-a0-89.ucode failed with error -2
[    3.130000] iwlwifi 0000:00:14.3: Direct firmware load for iwl-debug-yoyo.bin failed with error -2
[    4.000000] r8169 0000:03:00.0: firmware: failed to load rtl_nic/rtl8125b-2.fw (-2)
[    4.100000] r8169 0000:03:00.0: firmware: failed to load ../../etc/shadow (-2)
"""

PCI_IDS = """\
# stand-in pci.ids
8086  Intel Corporation
\t46a6  Alder Lake-P GT2 [Iris Xe Graphics]
\t51f0  Alder Lake-P PCH CNVi WiFi
\t51c8  Alder Lake PCH-P High Definition Audio Controller
10ec  Realtek Semiconductor Co., Ltd.
\t8125  RTL8125 2.5GbE Controller
1af4  Red Hat, Inc.
\t1050  Virtio 1.0 GPU
C 00  Unclassified device
"""

COMPOSITOR_LOG = "/dev/dri/card1: drawing with OpenGL ES\n"


def edid(name: str, serial_text: str, width=1920, height=1080, clock_10khz=14850, h_blank=280, v_blank=45,
         range_hz=None, serial_number=0) -> bytes:
    """A base EDID block: PNP "BOE", a detailed timing, a name and a serial string."""
    data = bytearray(128)
    data[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    word = ((ord("B") - 64) << 10) | ((ord("O") - 64) << 5) | (ord("E") - 64)
    data[8], data[9] = word >> 8, word & 0xFF
    data[10], data[11] = 0x34, 0x12
    data[12:16] = serial_number.to_bytes(4, "little")
    data[17] = 31  # 2021
    data[21], data[22] = 31, 17
    t = bytearray(18)
    t[0], t[1] = clock_10khz & 0xFF, clock_10khz >> 8
    t[2], t[3], t[4] = width & 0xFF, h_blank & 0xFF, ((width >> 8) << 4) | (h_blank >> 8)
    t[5], t[6], t[7] = height & 0xFF, v_blank & 0xFF, ((height >> 8) << 4) | (v_blank >> 8)
    data[54:72] = t

    def text(tag, value):
        block = bytearray(18)
        block[3] = tag
        payload = value.encode()[:13] + b"\n"
        block[5:5 + len(payload)] = payload
        return block

    data[72:90] = text(0xFC, name)
    data[90:108] = text(0xFF, serial_text)
    if range_hz:
        block = bytearray(18)
        block[3], block[5], block[6] = 0xFD, range_hz[0], range_hz[1]
        data[108:126] = block
    return bytes(data)


class HwReportCase(CliTestCase):
    def link(self, path, target):
        p = self.fs.root / path.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, p)

    def pci_device(self, path, vendor, device, driver, cls="0x030000"):
        self.fs.write(f"{path}/vendor", f"0x{vendor}\n")
        self.fs.write(f"{path}/device", f"0x{device}\n")
        self.fs.write(f"{path}/class", f"{cls}\n")
        self.link(f"{path}/subsystem", "../../../bus/pci")
        if driver:
            self.link(f"{path}/driver", f"../../../bus/pci/drivers/{driver}")

    def usb_device(self, path, vendor, product, manufacturer=None, name=None, driver=None, interface=None):
        self.fs.write(f"{path}/idVendor", f"{vendor}\n")
        self.fs.write(f"{path}/idProduct", f"{product}\n")
        if manufacturer:
            self.fs.write(f"{path}/manufacturer", manufacturer + "\n")
        if name:
            self.fs.write(f"{path}/product", name + "\n")
        if interface:
            iface = f"{path}/{interface}"
            self.link(f"{iface}/subsystem", "../../../../bus/usb")
            if driver:
                self.link(f"{iface}/driver", f"../../../../bus/usb/drivers/{driver}")
            return iface
        return path

    def laptop(self):
        fs = self.fs
        dmi = "/sys/class/dmi/id"
        for key, value in {"sys_vendor": "LENOVO", "product_name": "21CB0058GE", "product_version":
                           "ThinkPad X1 Carbon Gen 10", "product_family": "ThinkPad X1 Carbon Gen 10",
                           "board_vendor": "LENOVO", "board_name": "21CB0058GE", "chassis_type": "10",
                           "bios_vendor": "LENOVO", "bios_version": "N3AET75W (1.40 )", "bios_date": "03/14/2024",
                           "product_serial": "PF3XYZ12", "board_serial": "L1HF0ABC",
                           "product_uuid": "4c4c4544-0042-3510-8051-b2c04f565a32"}.items():
            fs.write(f"{dmi}/{key}", value + "\n")
        fs.write("/proc/cpuinfo", "".join(
            f"processor\t: {i}\nvendor_id\t: GenuineIntel\nmodel name\t: 12th Gen Intel(R) Core(TM) i7-1260P\n"
            f"microcode\t: 0x432\nphysical id\t: 0\ncore id\t\t: {i // 2}\nflags\t\t: fpu vmx aes avx2 sha_ni\n\n"
            for i in range(4)))
        fs.write("/proc/meminfo", "MemTotal:       16123456 kB\nMemFree:  100 kB\nSwapTotal:      17000000 kB\n")
        # UEFI, Secure Boot on, TPM 2.0 on CRB
        fs.write("/sys/firmware/efi/fw_platform_size", "64\n")
        fs.write(f"/sys/firmware/efi/efivars/SecureBoot-{hwreport.EFI_GLOBAL}", b"\x06\x00\x00\x00\x01")
        fs.write(f"/sys/firmware/efi/efivars/SetupMode-{hwreport.EFI_GLOBAL}", b"\x06\x00\x00\x00\x00")
        fs.write("/sys/class/tpm/tpm0/tpm_version_major", "2\n")
        self.link("/sys/class/tpm/tpm0/device/driver", "../../../bus/platform/drivers/tpm_crb")
        fs.write("/dev/tpmrm0", "")
        fs.write("/usr/share/misc/pci.ids", PCI_IDS)
        # GPU: Intel i915 with two connectors and a render node
        self.pci_device("/sys/class/drm/card1/device", "8086", "46a6", "i915")
        fs.write("/sys/class/drm/card1/device/boot_vga", "1\n")
        fs.write("/sys/module/i915/version", "\n")
        fs.mkdir("/sys/class/drm/renderD128")
        fs.write("/sys/class/drm/card1-eDP-1/status", "connected\n")
        fs.write("/sys/class/drm/card1-eDP-1/modes", "2880x1800\n1920x1200\n")
        fs.write("/sys/class/drm/card1-eDP-1/edid", edid("Panel", "MONSN0042", 2880, 1800, 50069, 160, 30,
                                                          serial_number=4242))
        fs.write("/sys/class/drm/card1-DP-1/status", "connected\n")
        fs.write("/sys/class/drm/card1-DP-1/modes", "2560x1440\n")
        fs.write("/sys/class/drm/card1-DP-1/edid", edid("Q27G2", "XYZ", 2560, 1440, 59200, 160, 62, (48, 165)))
        fs.write("/sys/class/drm/card1-HDMI-A-1/status", "disconnected\n")
        # Storage: NVMe (with a serial) and a USB stick; loop and dm devices are left out
        self.link("/sys/block/nvme0n1", "../devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1")
        fs.write("/sys/devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1/size", "1000215216\n")
        fs.write("/sys/devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1/queue/rotational", "0\n")
        fs.write("/sys/devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1/removable", "0\n")
        fs.write("/sys/devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1/device/model",
                 "SAMSUNG MZVL2512HCJQ-00BL7\n")
        fs.write("/sys/devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1/device/firmware_rev", "GXA7801Q\n")
        fs.write("/sys/devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1/device/serial", "S6EUNX0R123456\n")
        self.link("/sys/block/sda", "../devices/pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host0/block/sda")
        fs.write("/sys/devices/pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host0/block/sda/size", "60063744\n")
        fs.write("/sys/devices/pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host0/block/sda/removable", "1\n")
        fs.write("/sys/devices/pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host0/block/sda/device/model", "Ultra\n")
        fs.mkdir("/sys/block/loop0")
        fs.mkdir("/sys/block/dm-0")
        # Network: Intel Wi-Fi, Realtek Ethernet, loopback and a bridge
        wifi = "/sys/class/net/wlp0s20f3"
        self.pci_device(f"{wifi}/device", "8086", "51f0", "iwlwifi", "0x028000")
        fs.mkdir(f"{wifi}/wireless")
        fs.write(f"{wifi}/type", "1\n")
        fs.write(f"{wifi}/operstate", "up\n")
        fs.write(f"{wifi}/address", "a8:6d:aa:01:02:03\n")
        eth = "/sys/class/net/enp3s0"
        self.pci_device(f"{eth}/device", "10ec", "8125", "r8169", "0x020000")
        fs.write(f"{eth}/type", "1\n")
        fs.write(f"{eth}/operstate", "down\n")
        fs.write("/sys/class/net/lo/type", "772\n")
        fs.write("/sys/class/net/docker0/type", "1\n")
        # Bluetooth over USB, and the radio switches
        hci = self.usb_device("/sys/bus/usb/devices/3-10", "8087", "0033", "Intel Corp.", "AX211 Bluetooth",
                              "btusb", "3-10:1.0")
        self.link("/sys/class/bluetooth/hci0/device", os.path.relpath(
            self.fs.root / hci.lstrip("/"), self.fs.root / "sys/class/bluetooth/hci0"))
        fs.write("/sys/class/rfkill/rfkill0/type", "wlan\n")
        fs.write("/sys/class/rfkill/rfkill0/name", "phy0\n")
        fs.write("/sys/class/rfkill/rfkill0/soft", "0\n")
        fs.write("/sys/class/rfkill/rfkill0/hard", "0\n")
        fs.write("/sys/class/rfkill/rfkill1/type", "bluetooth\n")
        fs.write("/sys/class/rfkill/rfkill1/soft", "1\n")
        fs.write("/sys/class/rfkill/rfkill1/hard", "0\n")
        # Audio on SOF, a UVC camera, a Goodix fingerprint reader
        self.pci_device("/sys/class/sound/card0/device", "8086", "51c8", "sof-audio-pci-intel-tgl", "0x040100")
        fs.write("/sys/class/sound/card0/id", "sofhdadsp\n")
        cam = self.usb_device("/sys/bus/usb/devices/3-6", "04f2", "b6ea", "Chicony", "Integrated Camera",
                              "uvcvideo", "3-6:1.0")
        fs.write("/sys/class/video4linux/video0/name", "Integrated Camera: Integrated C\n")
        self.link("/sys/class/video4linux/video0/device", os.path.relpath(
            self.fs.root / cam.lstrip("/"), self.fs.root / "sys/class/video4linux/video0"))
        self.usb_device("/sys/bus/usb/devices/3-9", "27c6", "6594")
        # Battery at 85 % health, mains, a mouse battery that is not the computer's
        bat = "/sys/class/power_supply/BAT0"
        for key, value in {"type": "Battery", "status": "Discharging", "capacity": "77", "energy_full": "48450000",
                           "energy_full_design": "57000000", "cycle_count": "212", "technology": "Li-poly",
                           "manufacturer": "SMP", "model_name": "5B10W13975", "serial_number": "BAT-SN-998877",
                           "scope": "System"}.items():
            fs.write(f"{bat}/{key}", value + "\n")
        fs.write("/sys/class/power_supply/AC/type", "Mains\n")
        fs.write("/sys/class/power_supply/AC/online", "0\n")
        fs.write("/sys/class/power_supply/hidpp_battery_0/type", "Battery\n")
        fs.write("/sys/class/power_supply/hidpp_battery_0/scope", "Device\n")
        fs.write("/sys/power/state", "freeze mem disk\n")
        fs.write("/sys/power/mem_sleep", "s2idle [deep]\n")
        fs.write("/sys/class/leds/tpacpi::kbd_backlight/max_brightness", "2\n")
        fs.write("/proc/bus/input/devices",
                 'I: Bus=0019\nN: Name="Lid Switch"\nH: Handlers=event0\n\n'
                 'I: Bus=0011\nN: Name="AT Translated Set 2 keyboard"\nH: Handlers=sysrq kbd event3 leds\n\n'
                 'I: Bus=0018\nN: Name="SYNA8017:00 06CB:CEB2 Touchpad"\nH: Handlers=mouse1 event8\n\n')
        fs.write(hwreport.FIRMWARE_INDEX, "iwlwifi-so-a0-gf-a0-89.ucode\tfirmware-iwlwifi\n"
                 "rtl_nic/rtl8125b-2.fw\tfirmware-realtek\n")
        fs.write("/usr/lib/firmware/rtl_nic/rtl8125b-2.fw", b"\x00")  # installed after the boot

    def run_table(self, extra=None):
        table = {
            ("journalctl", "-k", "-b", "0", "-o", "cat", "--no-pager", "-q"): (0, KERNEL_LOG),
            ("journalctl", "-b", "0", "-t", "boswas-session", "-o", "cat", "--no-pager", "-q", "-g",
             "drawing with"): (0, COMPOSITOR_LOG),
            ("ethtool", "-i", "wlp0s20f3"): (0, "driver: iwlwifi\nversion: 6.12\n"
                                                "firmware-version: 89.202a2f7b.0 so-a0-gf-a0-89.uc\n"),
            ("ethtool", "-i", "enp3s0"): (0, "driver: r8169\nfirmware-version: \n"),
        }
        table.update(extra or {})

        def run(cmd, timeout=10.0):
            return table[tuple(cmd)] if tuple(cmd) in table else fake_run(cmd, timeout)
        patcher = mock.patch.object(system, "run", side_effect=run)
        patcher.start()
        self.addCleanup(patcher.stop)


class LaptopReportTest(HwReportCase):
    def setUp(self):
        super().setUp()
        self.laptop()
        self.run_table()
        self.report = hwreport.collect()

    def test_computer_cpu_memory_and_firmware(self):
        r = self.report
        self.assertEqual(r["schema"], "boswas-hwreport/1")
        self.assertEqual((r["system"]["vendor"], r["system"]["chassis"]), ("LENOVO", "notebook"))
        self.assertEqual(r["system"]["firmware"]["version"], "N3AET75W (1.40 )")
        self.assertEqual((r["cpu"]["threads"], r["cpu"]["cores"], r["cpu"]["virtualization"]), (4, 2, "VT-x"))
        self.assertEqual(r["memory"]["total_gib"], 15.4)
        fw = r["firmware"]
        self.assertEqual((fw["boot_mode"], fw["uefi_bits"], fw["secure_boot"], fw["setup_mode"]),
                         ("UEFI", 64, True, False))
        self.assertEqual(fw["tpm"], {"present": True, "version": "2.0", "driver": "tpm_crb",
                                     "resource_manager": True})

    def test_graphics_displays_and_the_renderer(self):
        gpu, = self.report["graphics"]["gpus"]
        self.assertEqual((gpu["id"], gpu["driver"], gpu["boot_vga"]), ("8086:46a6", "i915", True))
        self.assertIn("Iris Xe", gpu["name"])
        self.assertEqual(self.report["graphics"]["compositor"]["renderer"], "gles")
        displays = {d["connector"]: d for d in self.report["displays"]}
        self.assertFalse(displays["HDMI-A-1"]["connected"])
        panel = displays["eDP-1"]
        self.assertTrue(panel["internal"])
        self.assertEqual(panel["edid"]["manufacturer"], "BOE")
        self.assertEqual(panel["edid"]["name"], "Panel")
        self.assertEqual(panel["edid"]["preferred"], {"width": 2880, "height": 1800, "refresh_hz": 90.0})
        self.assertEqual(panel["edid"]["size_mm"], [310, 170])
        monitor = displays["DP-1"]
        self.assertFalse(monitor["internal"])
        self.assertEqual(monitor["edid"]["preferred"]["refresh_hz"], 144.9)
        self.assertEqual(monitor["edid"]["refresh_range_hz"], [48, 165])

    def test_the_compositor_reports_the_modes_in_use_inside_a_session(self):
        answer = {"id": 1, "ok": True, "data": [
            {"name": "DP-1", "mode": {"width": 2560, "height": 1440, "refresh": 143998}, "scale": 1.25,
             "adaptive_sync": "off", "modes": [{"width": 2560, "height": 1440, "refresh": 164956},
                                               {"width": 2560, "height": 1440, "refresh": 59951}]},
            {"name": "HDMI-A-1", "enabled": False}]}
        self.run_table({("boswas-compositor", "--send", "outputs"): (0, json.dumps(answer))})
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/run/user/1000", "WAYLAND_DISPLAY": "wayland-1"}):
            displays = {d["connector"]: d for d in hwreport.collect()["displays"]}
        self.assertEqual(displays["DP-1"]["compositor"], {"mode": "2560x1440", "refresh_hz": 144.0,
                                                          "max_refresh_hz": 164.96, "scale": 1.25,
                                                          "adaptive_sync": "off"})
        self.assertNotIn("compositor", displays["eDP-1"])
        self.assertIn("in use 2560x1440 at 144.0 Hz",
                      hwreport.to_markdown({**self.report, "displays": list(displays.values())}))

    def test_the_running_compositor_says_what_it_draws_with(self):
        """Inside a session the compositor's version answer names the renderer: the journal is not read.
        Outside one (or from a compositor that does not say) the journal still is."""
        journal = ("journalctl", "-b", "0", "-t", "boswas-session", "-o", "cat", "--no-pager", "-q", "-g",
                   "drawing with")
        session = {"XDG_RUNTIME_DIR": "/run/user/1000", "WAYLAND_DISPLAY": "wayland-1"}
        for answer, expected in (({"name": "boswas-compositor", "renderer": "pixman"}, ("pixman", "compositor")),
                                 ({"name": "boswas-compositor", "renderer": "gles"}, ("gles", "compositor")),
                                 ({"name": "boswas-compositor"}, ("gles", "journal")),
                                 ({"name": "boswas-compositor", "renderer": "vulkan; rm"}, ("gles", "journal"))):
            calls = []
            self.run_table({("boswas-compositor", "--send", "version"): (0, json.dumps({"id": 1, "ok": True,
                                                                                         "data": answer}))})
            run = system.run.side_effect
            with mock.patch.object(system, "run", side_effect=lambda cmd, timeout=10.0: calls.append(tuple(cmd))
                                   or run(cmd, timeout)), mock.patch.dict(os.environ, session):
                compositor = hwreport.collect()["graphics"]["compositor"]
            self.assertEqual((compositor["renderer"], compositor["source"]), expected, answer)
            self.assertEqual(journal in calls, expected[1] == "journal", answer)
        with mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": ""}):
            self.assertEqual(hwreport.collect()["graphics"]["compositor"]["source"], "journal")

    def test_storage_network_and_radios(self):
        disks = {d["name"]: d for d in self.report["storage"]}
        self.assertEqual(sorted(disks), ["nvme0n1", "sda"])
        self.assertEqual((disks["nvme0n1"]["transport"], disks["nvme0n1"]["firmware"], disks["nvme0n1"]["size_gb"]),
                         ("NVMe", "GXA7801Q", 512.1))
        self.assertEqual((disks["sda"]["transport"], disks["sda"]["removable"]), ("USB", True))
        nics = {n["interface"]: n for n in self.report["network"]}
        self.assertEqual(sorted(nics), ["enp3s0", "wlp0s20f3"])  # no loopback, no bridge
        self.assertEqual((nics["wlp0s20f3"]["type"], nics["wlp0s20f3"]["driver"]), ("wifi", "iwlwifi"))
        self.assertEqual(nics["wlp0s20f3"]["firmware"], "89.202a2f7b.0 so-a0-gf-a0-89.uc")
        self.assertIsNone(nics["enp3s0"]["firmware"])
        self.assertEqual(nics["enp3s0"]["name"], "Realtek Semiconductor Co., Ltd. RTL8125 2.5GbE Controller")
        bt = self.report["bluetooth"]
        self.assertEqual(bt["controllers"][0]["driver"], "btusb")
        self.assertEqual(bt["controllers"][0]["id"], "8087:0033")
        self.assertEqual([s["soft_blocked"] for s in bt["rfkill"]], [False, True])

    def test_audio_camera_fingerprint_battery_power_and_input(self):
        r = self.report
        self.assertEqual(r["audio"]["stack"], "SOF")
        self.assertEqual(r["camera"][0]["driver"], "uvcvideo")
        self.assertEqual(r["fingerprint"], [{"id": "27c6:6594", "name": "Goodix"}])
        bat, = r["battery"]["batteries"]
        self.assertEqual((bat["health_percent"], bat["design_wh"], bat["cycle_count"]), (85.0, 57.0, 212))
        self.assertIs(r["battery"]["ac_online"], False)
        p = r["power"]
        self.assertTrue(p["deep_sleep"] and p["suspend"] and p["lid_switch"] and p["hibernate_possible"])
        self.assertEqual(p["mem_sleep_default"], "deep")
        self.assertEqual(r["input"]["keyboard_backlight"], [{"name": "tpacpi::kbd_backlight", "max_brightness": 2}])
        kinds = {d["kind"] for d in r["input"]["devices"]}
        self.assertTrue({"lid", "keys", "touchpad"} <= kinds)

    def test_missing_firmware_is_named_with_its_package(self):
        missing = {m["file"]: m for m in self.report["firmware_files"]["missing"]}
        # The debug-only file and a path that climbs out of the firmware folder are left out.
        self.assertEqual(sorted(missing), ["iwlwifi-so-a0-gf-a0-89.ucode", "rtl_nic/rtl8125b-2.fw"])
        self.assertEqual(missing["iwlwifi-so-a0-gf-a0-89.ucode"]["package"], "firmware-iwlwifi")
        self.assertTrue(missing["rtl_nic/rtl8125b-2.fw"]["present_now"])
        texts = [f["text"] for f in self.report["findings"]]
        self.assertTrue(any("iwlwifi-so-a0-gf-a0-89.ucode (package firmware-iwlwifi)" in t for t in texts), texts)
        self.assertFalse(any("rtl8125b" in t for t in texts), texts)  # installed since: not a blocker any more
        self.assertTrue(any("fingerprint" in t.lower() for t in texts), texts)

    def test_no_serial_numbers_or_addresses_by_default(self):
        text = json.dumps(self.report) + hwreport.to_markdown(self.report) + hwreport.to_html(self.report)
        for secret in SERIALS:
            self.assertNotIn(secret, text)
        self.assertNotIn("4242", json.dumps(self.report["displays"]))
        self.assertNotIn("hostname", json.dumps(self.report))

    def test_serials_only_on_request(self):
        report = hwreport.collect(include_serials=True)
        text = json.dumps(report)
        for secret in ("PF3XYZ12", "S6EUNX0R123456", "BAT-SN-998877", "a8:6d:aa:01:02:03", "MONSN0042"):
            self.assertIn(secret, text)
        self.assertTrue(report["serials_included"])
        self.assertIn("Serial numbers are included", hwreport.to_markdown(report))

    def test_markdown_and_html_name_the_model_and_findings(self):
        md = hwreport.to_markdown(self.report)
        self.assertTrue(md.startswith("# Hardware report: LENOVO 21CB0058GE"))
        self.assertIn("| Desktop draws with | OpenGL ES |", md)
        self.assertIn("## Manual checks", md)
        self.assertIn("| Keyboard backlight | not checked |", md)
        page = hwreport.to_html(self.report)
        self.assertIn("<title>Hardware report: LENOVO 21CB0058GE</title>", page)
        self.assertIn("firmware-iwlwifi", page)


class OtherComputersTest(HwReportCase):
    def test_a_virtual_machine_in_bios_mode_without_tpm(self):
        self.fs.write("/usr/share/misc/pci.ids", PCI_IDS)
        self.pci_device("/sys/class/drm/card0/device", "1af4", "1050", "virtio-pci")
        self.fs.write("/proc/cpuinfo", "processor\t: 0\nmodel name\t: QEMU Virtual CPU\nflags\t\t: fpu hypervisor\n")
        self.fs.write("/sys/power/state", "freeze mem\n")
        self.pci_device("/sys/devices/pci0000:00/0000:00:04.0", "1af4", "1041", "virtio-pci", "0x020000")
        self.link("/sys/devices/pci0000:00/0000:00:04.0/virtio0/subsystem", "../../../../bus/virtio")
        self.link("/sys/devices/pci0000:00/0000:00:04.0/virtio0/driver", "../../../../bus/virtio/drivers/virtio_net")
        self.fs.write("/sys/devices/pci0000:00/0000:00:04.0/virtio0/net/enp0s4/type", "1\n")
        self.link("/sys/class/net/enp0s4", "../../devices/pci0000:00/0000:00:04.0/virtio0/net/enp0s4")
        self.link("/sys/devices/pci0000:00/0000:00:04.0/virtio0/net/enp0s4/device", "../../../virtio0")
        self.run_table({("journalctl", "-b", "0", "-t", "boswas-session", "-o", "cat", "--no-pager", "-q", "-g",
                         "drawing with"): (0, "/dev/dri/card0: drawing with pixman (software)\n")})
        r = hwreport.collect()
        self.assertEqual(r["firmware"]["boot_mode"], "BIOS")
        self.assertTrue(r["cpu"]["hypervisor"])
        self.assertEqual(r["graphics"]["gpus"][0]["name"], "Red Hat, Inc. Virtio 1.0 GPU")
        self.assertEqual(r["graphics"]["compositor"]["renderer"], "pixman")
        nic, = r["network"]
        self.assertEqual((nic["bus"], nic["id"], nic["driver"], nic["type"]), ("virtio", "1af4:1041", "virtio_net",
                                                                               "ethernet"))
        levels = {(f["area"], f["level"]) for f in r["findings"]}
        self.assertIn(("firmware", "blocker"), levels)  # legacy BIOS
        self.assertIn(("graphics", "warning"), levels)  # pixman
        self.assertIn("No TPM found", " ".join(f["text"] for f in r["findings"]))

    def test_firmware_framebuffer_only_and_unreadable_kernel_log(self):
        self.link("/sys/class/drm/card0/device/driver", "../../../bus/platform/drivers/simpledrm")
        self.run_table({("journalctl", "-k", "-b", "0", "-o", "cat", "--no-pager", "-q"): (1, "")})
        r = hwreport.collect()
        self.assertTrue(r["graphics"]["gpus"][0]["firmware_framebuffer_only"])
        self.assertEqual(r["firmware_files"]["source"], "unavailable")
        texts = " ".join(f["text"] for f in r["findings"])
        self.assertIn("No graphics driver is loaded", texts)
        self.assertIn("run as root", texts)

    def test_untrusted_strings_are_cleaned_and_escaped(self):
        self.fs.write("/sys/class/dmi/id/sys_vendor", "<script>alert(1)</script>\x1b[31m|x\n")
        self.fs.write("/sys/class/dmi/id/product_name", "A" * 500 + "\n")
        self.run_table()
        r = hwreport.collect()
        self.assertNotIn("\x1b", r["system"]["vendor"])
        self.assertEqual(len(r["system"]["product"]), hwreport.MAX_TEXT)
        self.assertNotIn("<script>", hwreport.to_html(r))
        self.assertNotIn("<script>", hwreport.to_markdown(r))
        self.assertIn("\\|x", hwreport.to_markdown(r))


class OutputTest(HwReportCase):
    def setUp(self):
        super().setUp()
        self.laptop()
        self.run_table()

    def test_files_are_new_private_and_never_follow_links(self):
        out = self.fs.root / "out"
        paths = hwreport.write_files(hwreport.collect(), str(out))
        self.assertEqual([p.suffix for p in paths], [".json", ".md", ".html"])
        self.assertTrue(paths[0].name.startswith("boswas-hwreport-lenovo-21cb0058ge-"))
        for p in paths:
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        self.assertEqual(json.loads(paths[0].read_text())["schema"], "boswas-hwreport/1")
        with self.assertRaises(FileExistsError):
            hwreport._write_new(paths[1], "again")
        victim = self.fs.root / "victim"
        victim.write_text("keep")
        os.symlink(victim, out / "link.md")
        with self.assertRaises(OSError):
            hwreport._write_new(out / "link.md", "x")
        self.assertEqual(victim.read_text(), "keep")

    def _owners_handed(self, run):
        """Runs run() with os.fchown recorded instead of done: {inode: (uid, gid)}."""
        handed = {}

        def record(fd, uid, gid):
            handed[os.fstat(fd).st_ino] = (uid, gid)
        with mock.patch.object(hwreport.os, "geteuid", return_value=0), \
                mock.patch.object(hwreport.os, "fchown", side_effect=record):
            result = run()
        return result, handed

    def test_under_sudo_the_report_belongs_to_the_person(self):
        # `sudo boswas hwreport -o ~/boswas-report` on a Dell G15 5520 made the
        # directory and the files root's, 0700 and 0600: the person who ran it
        # could neither open the report nor write beside it.
        home = self.fs.root / "home"
        home.mkdir()
        out = home / "boswas-report" / "g15"
        with mock.patch.dict(os.environ, {"SUDO_UID": "1000", "SUDO_GID": "1000"}):
            paths, handed = self._owners_handed(lambda: hwreport.write_files(hwreport.collect(), str(out)))
        for p in paths + [out, out.parent]:
            self.assertEqual(handed.get(os.stat(p).st_ino), (1000, 1000), p)
        self.assertNotIn(os.stat(home).st_ino, handed)          # was already there: keeps its owner
        self.assertEqual(stat.S_IMODE(os.stat(out).st_mode), 0o700)

    def test_an_existing_directory_keeps_its_owner(self):
        out = self.fs.root / "stick"
        out.mkdir()
        with mock.patch.dict(os.environ, {"SUDO_UID": "1000", "SUDO_GID": "1000"}):
            paths, handed = self._owners_handed(lambda: hwreport.write_files(hwreport.collect(), str(out)))
        self.assertNotIn(os.stat(out).st_ino, handed)
        self.assertEqual({handed[os.stat(p).st_ino] for p in paths}, {(1000, 1000)})

    def test_without_sudo_nothing_is_handed_over(self):
        out = self.fs.root / "mine"
        env = {k: v for k, v in os.environ.items() if k not in ("SUDO_UID", "SUDO_GID")}
        with mock.patch.dict(os.environ, env, clear=True):
            _, handed = self._owners_handed(lambda: hwreport.write_files(hwreport.collect(), str(out)))
        self.assertEqual(handed, {})
        with mock.patch.dict(os.environ, {"SUDO_UID": "0", "SUDO_GID": "0"}):
            _, handed = self._owners_handed(lambda: hwreport.write_files(hwreport.collect(), str(out / "again")))
        self.assertEqual(handed, {})                              # sudo from root: root keeps it

    def test_a_file_system_without_owners_still_gets_the_report(self):
        out = self.fs.root / "fat"
        with mock.patch.dict(os.environ, {"SUDO_UID": "1000", "SUDO_GID": "1000"}), \
                mock.patch.object(hwreport.os, "geteuid", return_value=0), \
                mock.patch.object(hwreport.os, "fchown", side_effect=PermissionError(1, "Operation not permitted")):
            paths = hwreport.write_files(hwreport.collect(), str(out))
        self.assertEqual([p.exists() for p in paths], [True, True, True])

    def test_a_link_in_place_of_the_directory_is_refused(self):
        target = self.fs.root / "elsewhere"
        target.mkdir()
        os.symlink(target, self.fs.root / "linked")
        with self.assertRaises(OSError):
            hwreport.write_files(hwreport.collect(), str(self.fs.root / "linked"))
        self.assertEqual(list(target.iterdir()), [])

    def test_cli_json_markdown_and_output_dir(self):
        code, out, _ = self.run_cli("hwreport", "--json")
        doc = json.loads(out)
        self.assertEqual((code, doc["command"], doc["report"]["schema"]), (0, "hwreport", "boswas-hwreport/1"))
        code, out, _ = self.run_cli("hwreport")
        self.assertEqual(code, 0)
        self.assertIn("## Findings", out)
        code, out, _ = self.run_cli("hwreport", "--output", str(self.fs.root / "reports"))
        self.assertEqual(code, 0)
        self.assertIn("Hardware report written:", out)
        self.assertEqual(len(list((self.fs.root / "reports").iterdir())), 3)

    def test_checklist_needs_a_terminal(self):
        with mock.patch.object(sys, "stdin", io.StringIO("y\n")):
            code, _, err = self.run_cli("hwreport", "--checklist")
        self.assertEqual(code, main.EXIT_USAGE)
        self.assertIn("needs a terminal", err)

    def test_checklist_answers_are_recorded(self):
        answers = iter(["y", "maybe", "n", "brightness keys do nothing", "s"] + ["y"] * 20)
        said = []
        manual = hwreport.ask_checklist(lambda prompt: next(answers), said.append)
        self.assertEqual(manual["keyboard-backlight"], {"result": "works"})
        self.assertEqual(manual["fn-brightness"], {"result": "fails", "note": "brightness keys do nothing"})
        self.assertEqual(manual["fn-volume"], {"result": "skipped"})
        self.assertIn("Please answer y, n or s.", said)
        r = hwreport.collect(manual=manual)
        rows = {m["id"]: m for m in r["manual"]}
        self.assertEqual(rows["fn-brightness"]["result"], "fails")
        self.assertIn("| Brightness keys | fails: brightness keys do nothing |", hwreport.to_markdown(r))


if __name__ == "__main__":
    unittest.main()
