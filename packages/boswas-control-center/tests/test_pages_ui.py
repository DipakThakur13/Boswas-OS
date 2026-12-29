"""Widget tests of the pages added with the categories (Qt offscreen platform, real Backend on the fakes).

Each page is shown in a whole window on the fake root, fake programs and the
fake services bridge (cc_fixtures). The tests check what is shown, that
nothing changes before a click and a confirmation, and the exact command
(or file change) each action makes: renaming the device, the
troubleshooters, advanced start-up, storage cleanup, printers, cameras,
USB, VPN connections and network adapters, fonts, installed apps, optional
features, app permissions, the update history and options, Diagnostics &
feedback, and Home's recommended settings.

Run: QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures as fx  # noqa: E402

SHOTS = os.environ.get("BOSWAS_TEST_SHOTS")
SCHEME = "light" if os.environ.get("BOSWAS_TEST_SCHEME") == "light" else "dark"

try:
    from PySide6.QtCore import QCoreApplication, QEvent, Qt, qInstallMessageHandler
    from PySide6.QtWidgets import QApplication
    PYSIDE = True
except ImportError:                       # PySide6 is not a build dependency: skip the widget tests
    PYSIDE = False

if PYSIDE:
    from boswas_fluent import testing
    from boswas_fluent.worker import shared_worker

    from boswas_control_center import commands
    from boswas_control_center import compositorconfig as cc
    from boswas_control_center import servicebridge as sb
    from boswas_control_center import webicon
    from boswas_control_center.commands import EXECUTABLES as E
    from boswas_control_center.ui import bridgeclient
    from boswas_control_center.ui.main_window import MainWindow
    from boswas_control_center.ui.settings import context

    fx.use_fake_bridge()
    APP = QApplication.instance() or QApplication(["test"])

    def _quiet_offscreen(_mode, _context, message):
        if "This plugin does not support" not in message and "boswas-os-mark.svg" not in message:
            sys.stderr.write(message + "\n")

    qInstallMessageHandler(_quiet_offscreen)


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class PageCase(unittest.TestCase):
    def setUp(self):
        self.errors: list[str] = []
        self._excepthook = sys.excepthook
        sys.excepthook = lambda *exc: self.errors.append("".join(traceback.format_exception(*exc)))
        self.tmp = tempfile.TemporaryDirectory()
        self.rig = fx.Rig(Path(self.tmp.name))
        self.addCleanup(fx.use_rig_for_settings(self.rig))
        self.cmd = self.rig.commands
        self.home = Path(self.rig.environ["HOME"])
        self.windows: list = []
        self.questions: list[tuple[str, str, str]] = []
        self.answer = True
        self.chosen: str | None = None

    def tearDown(self):
        for window in self.windows:
            window.jobs.current = None
            window.close()
            window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.processEvents()
        sys.excepthook = self._excepthook
        self.tmp.cleanup()
        if self.errors:
            self.fail("exceptions in Qt callbacks:\n" + "\n".join(self.errors))

    def window(self, page: str | None = None):
        window = MainWindow(self.rig.backend, initial_page=page)
        window.ask = self._ask
        window.choose_file = lambda title, filters: self.chosen
        self.windows.append(window)
        self.settle(window)
        return window

    def _ask(self, title: str, text: str, confirm: str) -> bool:
        self.questions.append((title, text, confirm))
        return self.answer

    @staticmethod
    def settle(window) -> None:
        for _ in range(4):
            window.runner.wait(15)
            shared_worker().wait(15)
            QCoreApplication.processEvents()

    def section(self, window, key: str, name: str):
        window.show_page(key)
        self.settle(window)
        found = window.page(key).section(name)
        self.assertIsNotNone(found, name)
        return found

    def ran(self, program: str) -> list[list[str]]:
        return self.cmd.ran_program(program)


class DeviceNameTest(PageCase):
    def test_rename_after_checking_the_name(self):
        self.cmd.outputs[tuple(commands.hostnamectl_argv("alice-pc"))] = fx.completed()
        w = self.window()
        section = self.section(w, "about", "device-name")
        self.assertEqual(section.card.title(), "alice-laptop")
        section.rename_device()
        dialog = section.dialog
        self.assertEqual(dialog.edit.text(), "alice-laptop")
        self.assertFalse(dialog.primary_button.isEnabled())                 # unchanged
        dialog.edit.setText("Alice PC")
        self.assertFalse(dialog.primary_button.isEnabled())
        self.assertIn("Alice-PC", dialog.problem.text())                    # a suggestion
        dialog.edit.setText("-bad")
        self.assertIn("hyphen", dialog.problem.text())
        dialog.edit.setText("alice-pc")
        self.assertTrue(dialog.primary_button.isEnabled())
        self.assertEqual(self.ran("hostnamectl"), [])
        dialog.primary_button.click()
        self.settle(w)
        self.assertEqual(self.ran("hostnamectl"), [[E["hostnamectl"], "--static", "set-hostname", "alice-pc"]])
        self.assertIn("now called alice-pc", section.notice.message())

    def test_a_refusal_is_said(self):
        self.cmd.outputs[tuple(commands.hostnamectl_argv("pc2"))] = fx.completed("", 1, "Access denied")
        w = self.window()
        section = self.section(w, "about", "device-name")
        section.set_name("pc2")
        self.settle(w)
        self.assertIn("not allowed", section.error.message())
        section.set_name("bad name")
        self.assertEqual(len(self.ran("hostnamectl")), 1)                  # never run with an invalid name


class TroubleshootTest(PageCase):
    def setUp(self):
        super().setUp()
        saved = (context.resolve, context.fetch)
        self.contacted: list[str] = []
        context.resolve = lambda host: self.contacted.append(host) or ["151.101.2.132"]
        context.fetch = lambda url: self.contacted.append(url) or 200

        def restore():
            context.resolve, context.fetch = saved
        self.addCleanup(restore)

    def test_nothing_runs_until_asked(self):
        w = self.window()
        section = self.section(w, "troubleshoot", "troubleshooters")
        self.assertEqual(self.contacted, [])
        self.assertEqual(self.ran("systemctl"), [])
        self.assertIn("deb.debian.org", section.checks["internet"].header.description())
        self.assertTrue(section.checks["internet"].busy.isHidden())

    def test_internet(self):
        from boswas_control_center import netinfo
        w = self.window()
        section = self.section(w, "troubleshoot", "troubleshooters")
        item = netinfo.Interface("wlp2s0", "Wi-Fi", "", True, ("192.168.1.5/24",), (), "192.168.1.1")
        section.details_reader = lambda: netinfo.Details((item,), ("192.168.1.1",))
        section.run("internet")
        self.settle(w)
        report = section.checks["internet"].report
        self.assertTrue(report.ok, report)
        self.assertEqual(self.contacted, ["deb.debian.org", "https://deb.debian.org/"])
        self.assertTrue(section.checks["internet"].is_expanded())
        context.fetch = lambda url: (_ for _ in ()).throw(OSError("timed out"))
        section.run("internet")
        self.settle(w)
        self.assertEqual(section.checks["internet"].report.headline, "Secure websites cannot be reached")

    def test_sound_bluetooth_and_display(self):
        w = self.window()
        section = self.section(w, "troubleshoot", "troubleshooters")
        bridge = bridgeclient.for_widget(section)
        speakers = sb.AudioDevice(1, "Speakers", 0.0, False, True)
        bridge.set_state(sb.AUDIO, sb.AudioState(True, speakers, None, (speakers,)))
        section.run("sound")
        self.settle(w)
        self.assertEqual(section.checks["sound"].report.headline, "The volume is at zero")
        bridge.set_state(sb.BLUETOOTH, sb.BluetoothState(True, False))
        section.run("bluetooth")
        self.settle(w)
        self.assertEqual(section.checks["bluetooth"].report.headline, "Bluetooth is turned off")
        self.assertEqual(self.ran("systemctl"), [[E["systemctl"], "is-active", "bluetooth.service"]])

        class Compositor:
            class control:
                @staticmethod
                def outputs():
                    return [cc.Output("eDP-1", True, mode=cc.Mode(2560, 1600, 165000))]

        section.compositor = Compositor()
        section.run("display")
        self.settle(w)
        self.assertTrue(section.checks["display"].report.ok)
        self.assertEqual(self.cmd.changes(), [])


class RecoveryTest(PageCase):
    def test_firmware_settings_only_where_supported(self):
        w = self.window()
        section = self.section(w, "recovery", "advanced-start-up")
        self.assertFalse(section.firmware.isHidden())
        self.assertTrue(section.menu.isHidden())                          # logind: "na"
        self.assertTrue(section.none.isHidden())
        self.answer = False
        section.firmware_button.click()
        self.settle(w)
        self.assertEqual(self.questions[-1][2], "Restart Now")
        self.assertNotIn([E["systemctl"], "reboot", "--firmware-setup"], self.ran("systemctl"))
        self.answer = True
        self.cmd.outputs[(E["systemctl"], "reboot", "--firmware-setup")] = fx.completed()
        section.firmware_button.click()
        self.settle(w)
        self.assertIn([E["systemctl"], "reboot", "--firmware-setup"], self.ran("systemctl"))

    def test_nothing_offered_without_support(self):
        for question in fx.LOGIND:
            self.cmd.outputs[tuple(commands.logind_argv(question))] = fx.completed('{"type":"s","data":["na"]}')
        w = self.window()
        section = self.section(w, "recovery", "advanced-start-up")
        self.assertTrue(section.firmware.isHidden())
        self.assertFalse(section.none.isHidden())


class CleanupTest(PageCase):
    def test_only_what_is_ticked_is_cleared_after_a_question(self):
        w = self.window()
        section = self.section(w, "storage", "cleanup-recommendations")
        self.assertEqual([item.name for _c, _b, item in section.cache_list.rows], ["mozilla", "pip"])
        self.assertFalse(any(box.isChecked() for _c, box, _i in section.cache_list.rows))     # nothing preselected
        self.assertFalse(section.cache_button.isEnabled())
        section.cache_list.rows[1][1].setChecked(True)
        self.assertTrue(section.cache_button.isEnabled())
        self.answer = False
        section.cache_button.click()
        self.assertTrue((self.home / ".cache/pip").exists())
        self.answer = True
        section.cache_button.click()
        self.settle(w)
        self.assertIn("pip (117.2 KiB)", self.questions[-1][1])
        self.assertFalse((self.home / ".cache/pip").exists())
        self.assertTrue((self.home / ".cache/mozilla").exists())
        self.assertEqual(self.cmd.privileged(), [])

    def test_trash_and_downloads(self):
        w = self.window()
        section = self.section(w, "storage", "cleanup-recommendations")
        self.assertIn("1 item", section.trash.description())
        section.trash_button.click()
        self.settle(w)
        self.assertIn("cannot be undone", self.questions[-1][1])
        self.assertEqual(os.listdir(self.home / ".local/share/Trash/files"), [])
        self.assertEqual([item.name for _c, _b, item in section.downloads_list.rows], ["installer-2025.iso"])
        section.downloads_list.rows[0][1].setChecked(True)
        section.downloads_button.click()
        self.settle(w)
        self.assertTrue((self.home / ".local/share/Trash/files/installer-2025.iso").exists())
        self.assertTrue((self.home / "Downloads/today.pdf").exists())
        self.assertIn("1 item", section.trash.description())


class PrintersTest(PageCase):
    def admin(self, method, *values, answer=""):
        """The canned answer of one cups-pk-helper call."""
        text = answer if method == "DevicesGet" else json.dumps({"type": "s", "data": [answer]})
        self.cmd.outputs[tuple(commands.cups_admin_argv(method, *values))] = fx.completed(text)

    def test_printers_found_printers_and_a_test_page(self):
        w = self.window()
        section = self.section(w, "printers", "printers")
        self.assertTrue(section.missing.isHidden())
        self.assertEqual(section.list.keys(), ["Office_Laser", "Home_Inkjet"])
        office, home = section.list.row("Office_Laser"), section.list.row("Home_Inkjet")
        self.assertEqual(office.title(), "Office Laser")
        self.assertEqual(office.header.description(), "Stopped · Default printer · Network")
        self.assertFalse(office.test_button.isEnabled())
        self.assertFalse(office.default_button.isEnabled(), "it is the default already")
        self.assertEqual(home.header.description(), "Ready · Network · 2 documents waiting")
        self.assertEqual(section.found.keys(), ["HP_LaserJet_M404", "Brother_MFC_L2710"])
        self.assertEqual(section.found.row("Brother_MFC_L2710").description(),
                         "USB · Driverless · Prints without being added")
        home.test_button.click()
        self.settle(w)
        self.assertEqual(self.questions[-1][0], "Print a test page on Home Inkjet?")
        self.assertEqual(self.ran("lp"), [[E["lp"], "-d", "Home_Inkjet", "/usr/share/cups/data/testprint"]])
        self.assertIn([E["lpq"], "-P", "Home_Inkjet"], self.ran("lpq"))

    def test_set_default_and_remove(self):
        self.cmd.outputs[tuple(commands.lpoptions_default_argv("Home_Inkjet"))] = fx.completed("copies=1\n")
        self.admin("PrinterDelete", "Home_Inkjet")
        w = self.window()
        section = self.section(w, "printers", "printers")
        home = section.list.row("Home_Inkjet")
        home.default_button.click()
        self.settle(w)
        self.assertEqual(self.ran("lpoptions"), [[E["lpoptions"], "-d", "Home_Inkjet"]])
        self.assertIn("is your default printer", section.notice.message())
        home.remove_button.click()
        self.settle(w)
        self.assertEqual(self.questions[-1][0], "Remove Home Inkjet?")
        self.assertIn(commands.cups_admin_argv("PrinterDelete", "Home_Inkjet"), self.cmd.ran)

    def test_the_queue_and_cancelling_a_document(self):
        self.admin("JobCancelPurge", 12, False)
        w = self.window()
        section = self.section(w, "printers", "printers")
        section.list.row("Home_Inkjet").queue_button.click()
        self.settle(w)
        dialog = section.queue_dialog
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog.list.keys(), [12, 13])
        self.assertEqual(dialog.list.row(12).title(), "Quarterly report.pdf")
        self.assertEqual(dialog.list.row(12).description(), "Printing · alice · 121 KB · job 12")
        self.assertEqual(dialog.list.row(13).title(), "A document of another person")
        dialog.list.row(12).control().click()
        self.settle(w)
        self.assertIn(commands.cups_admin_argv("JobCancelPurge", 12, False), self.cmd.ran)
        dialog.reject()
        self.settle(w)
        self.assertIsNone(section.queue_dialog)

    def test_add_a_driverless_printer_found_on_the_network(self):
        for method, values in (("PrinterAdd", ("HP_LaserJet_M404", "ipps://HP%20LaserJet%20M404._ipps._tcp.local/",
                                                "everywhere", "HP LaserJet M404", "")),
                               ("PrinterSetEnabled", ("HP_LaserJet_M404", True)),
                               ("PrinterSetAcceptJobs", ("HP_LaserJet_M404", True, "")),
                               ("PrinterSetShared", ("HP_LaserJet_M404", False))):
            self.admin(method, *values)
        w = self.window()
        section = self.section(w, "printers", "printers")
        section.found.row("HP_LaserJet_M404").control().click()
        self.settle(w)
        dialog = section.dialog
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog.candidate()[1], "ipps://HP%20LaserJet%20M404._ipps._tcp.local/")
        self.assertEqual(dialog.name_box.text(), "HP_LaserJet_M404")
        self.assertEqual(dialog.driver(), "everywhere")
        self.assertFalse(dialog.driverless_label.isHidden())
        self.assertTrue(dialog.driver_list.isHidden())
        self.assertTrue(dialog.primary_button.isEnabled())
        dialog.primary_button.click()
        self.settle(w)
        busctl = [c for c in self.cmd.ran if c[0] == E["busctl"]]
        self.assertEqual([c[9] for c in busctl], ["PrinterAdd", "PrinterSetEnabled", "PrinterSetAcceptJobs",
                                                 "PrinterSetShared"])
        self.assertEqual(busctl[0][11:], ["HP_LaserJet_M404", "ipps://HP%20LaserJet%20M404._ipps._tcp.local/",
                                          "everywhere", "HP LaserJet M404", ""])
        self.assertEqual(busctl[-1][11:], ["HP_LaserJet_M404", "false"], "never shared")
        self.assertIsNone(section.dialog)
        self.assertIn("HP LaserJet M404 was added", section.notice.message())

    def test_search_usb_and_add_with_a_driver(self):
        self.admin("DevicesGet", answer=fx.DEVICES_GET)
        uri = "usb://Brother/HL-L2350DW%20series?serial=E78123"
        for method, values in (("PrinterAdd", ("Brother_HL-L2350DW_series", uri,
                                                "brlaser:0/cups/model/brlaser/br2350.ppd",
                                                "Brother HL-L2350DW series", "")),
                               ("PrinterSetEnabled", ("Brother_HL-L2350DW_series", True)),
                               ("PrinterSetAcceptJobs", ("Brother_HL-L2350DW_series", True, "")),
                               ("PrinterSetShared", ("Brother_HL-L2350DW_series", False))):
            self.admin(method, *values)
        w = self.window()
        section = self.section(w, "printers", "printers")
        section.add_button.click()
        self.settle(w)
        dialog = section.dialog
        self.assertEqual([c[1] for c in dialog.candidates], ["ipps://HP%20LaserJet%20M404._ipps._tcp.local/",
                                                             "dnssd://Brother%20MFC-L2710%20(USB)._ipp._tcp.local/"])
        dialog.search_button.click()
        self.settle(w)
        self.assertIn(commands.cups_admin_argv("DevicesGet"), self.cmd.ran)
        uris = [c[1] for c in dialog.candidates]
        self.assertIn(uri, uris)
        self.assertIn("dnssd://Zebra%20ZD421._pdl-datastream._tcp.local/", uris)
        self.assertNotIn("socket", uris)
        self.assertNotIn("cups-pdf:/", uris)
        dialog.select_uri(uri)
        self.settle(w)
        self.assertEqual(self.ran("lpinfo"), [[E["lpinfo"], "-m"]])
        self.assertFalse(dialog.driver_list.isHidden(), "a USB printer without IPP needs a driver")
        shown = [dialog.driver_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(dialog.driver_list.count())]
        self.assertEqual(shown[:2], ["brlaser:0/cups/model/brlaser/br2350.ppd",
                                     "gutenprint.5.3://brother-hl-l2350dw/expert"])
        self.assertNotIn("everywhere", shown)
        self.assertEqual(dialog.name_box.text(), "Brother_HL-L2350DW_series")
        tooltip = dialog.found.selectedItems()[0].toolTip()
        self.assertNotIn("serial", tooltip, "no serial number is shown")
        dialog.primary_button.click()
        self.settle(w)
        self.assertIn(commands.cups_admin_argv("PrinterAdd", "Brother_HL-L2350DW_series", uri,
                                               "brlaser:0/cups/model/brlaser/br2350.ppd",
                                               "Brother HL-L2350DW series", ""), self.cmd.ran)

    def test_add_a_label_printer_by_address_and_a_refusal(self):
        self.admin("PrinterAdd", "192.168.1.77", "socket://192.168.1.77:9100", "drv:///sample.drv/zebra.ppd",
                   "192.168.1.77", "", answer="client-error-not-possible")
        w = self.window()
        section = self.section(w, "printers", "printers")
        section.add_button.click()
        self.settle(w)
        dialog = section.dialog
        dialog.address.setText("192.168.1.77; reboot")
        dialog.address_button.click()
        self.assertFalse(dialog.problem.isHidden())
        self.assertEqual(len(dialog.candidates), 2)
        dialog.address.setText("192.168.1.77")
        dialog.protocol.setCurrentIndex(dialog.protocol.findData("socket"))
        dialog.address_button.click()
        self.settle(w)
        self.assertEqual(dialog.candidate()[1], "socket://192.168.1.77:9100")
        dialog.driver_search.setText("zebra zpl")
        self.settle(w)
        self.assertEqual(dialog.driver(), "drv:///sample.drv/zebra.ppd")
        self.assertEqual(dialog.name_box.text(), "192.168.1.77")
        dialog.primary_button.click()
        self.settle(w)
        self.assertIsNotNone(section.dialog, "the dialog stays open after a refusal")
        self.assertIn("client-error-not-possible", dialog.problem.message())
        dialog.name_box.setText("bad name")
        self.assertFalse(dialog.primary_button.isEnabled())

    def test_without_cups_pk_helper_nothing_is_administered(self):
        os.unlink(self.rig.root / "usr/share/dbus-1/system-services/org.opensuse.CupsPkHelper.Mechanism.service")
        w = self.window()
        section = self.section(w, "printers", "printers")
        self.assertFalse(section.add_button.isEnabled())
        self.assertFalse(section.list.row("Home_Inkjet").remove_button.isEnabled())
        section.open_add_dialog()
        self.assertIsNone(section.dialog)

    def test_install_printing_support_without_cups(self):
        os.unlink(self.rig.root / "usr/sbin/cupsd")
        w = self.window()
        section = self.section(w, "printers", "printers")
        self.assertFalse(section.missing.isHidden())
        self.assertTrue(section.web.isHidden())
        self.assertTrue(section.add_card.isHidden())
        self.assertEqual(self.ran("lpstat"), [])
        section.install_button.click()
        self.settle(w)
        self.assertIn("cups", self.questions[-1][1])
        self.assertEqual(self.cmd.streamed, [commands.sysops_argv("apt-install", "--no-recommends", "cups")],
                         "cups-daemon recommends cups-browsed, which policy excludes")

    def test_scanners(self):
        w = self.window()
        section = self.section(w, "printers", "scanners")
        self.assertEqual(section.list.keys(), ["airscan:e0:HP LaserJet MFP M426fdw", "epson2:libusb:001:004"])
        self.assertEqual(section.list.row("epson2:libusb:001:004").title(), "Epson Perfection V39")
        self.assertEqual(section.list.row("airscan:e0:HP LaserJet MFP M426fdw").description(),
                         "Network · eSCL network scanner")
        section.open_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.started, [[E["boswas-scanner"]]])
        runs = len(self.ran("scanimage"))
        section.reload()
        self.settle(w)
        self.assertEqual(len(self.ran("scanimage")), runs + 1)


class SecurityKeysTest(PageCase):
    def test_readers_tokens_and_a_module(self):
        w = self.window()
        section = self.section(w, "security-keys", "readers-and-tokens")
        self.assertEqual([section.readers.row(k).title() for k in section.readers.keys()],
                         ["Feitian ePass2003 00 00", "Generic Smart Card Reader 01 00"])
        self.assertEqual(section.readers.row(1).description(), "Empty · PIN pad")
        tokens = [section.tokens.row(k) for k in section.tokens.keys()]
        self.assertEqual([(t.title(), t.description()) for t in tokens],
                         [("ePass2003 (User PIN)", "EnterSafe · PKCS#15 · OpenSC smartcard framework")])
        self.assertNotIn("2B2C3D4E5F", " ".join(t.description() for t in tokens), "no serial number")
        modules = self.section(w, "security-keys", "token-makers-modules")
        library = self.rig.root / "opt" / "vendor" / "libtoken.so"
        self.chosen = str(library)
        modules.register_button.click()
        self.settle(w)
        self.assertIn("must be installed in the system", modules.error.message(),
                      "a library inside the test's folder is not below /usr/lib or /opt")
        self.assertFalse((self.home / ".config/pkcs11").exists())


class WebAppsTest(PageCase):
    def test_install_open_and_uninstall(self):
        w = self.window()
        section = self.section(w, "web-apps", "web-apps")
        self.assertEqual(section.list.keys(), [])
        self.assertFalse(section.empty.isHidden())
        self.assertEqual(section.suggested.keys()[:3], ["outlook", "teams", "word"])
        # The website publishes its icon in its manifest (ADR-0074); a stand-in answers for it.
        icon = webicon._png_rgba(64, 64, [bytes((70, 71, 200, 255)) * 64] * 64)
        self.rig.websites.update({
            "https://teams.microsoft.com/": ("https://teams.microsoft.com/", "text/html",
                                             b'<link rel="manifest" href="/manifest.json">'),
            "https://teams.microsoft.com/manifest.json": ("https://teams.microsoft.com/manifest.json",
                                                          "application/json",
                                                          b'{"icons": [{"src": "/i/64.png", "sizes": "64x64"}]}'),
            "https://teams.microsoft.com/i/64.png": ("https://teams.microsoft.com/i/64.png", "image/png", icon),
        })
        section.suggested.row("teams").control().click()
        self.settle(w)
        entry = self.home / ".local/share/applications/com.boswas.WebApp.teams-web.desktop"
        self.assertTrue(entry.is_file())
        kept = self.home / ".local/share/boswas/web-app-icons/teams-web.png"
        self.assertEqual(kept.read_bytes(), icon)
        self.assertEqual(self.rig.web_requests, ["https://teams.microsoft.com/",
                                                 "https://teams.microsoft.com/manifest.json",
                                                 "https://teams.microsoft.com/i/64.png"])
        text = entry.read_text(encoding="utf-8")
        self.assertIn(f"Icon={kept}\n", text)
        self.assertIn('Exec=/usr/bin/chromium "--app=https://teams.microsoft.com/"', text)
        self.assertIn("StartupWMClass=chrome-teams.microsoft.com__-Default", text)
        self.assertTrue((self.home / ".local/share/boswas/web-apps/teams-web").is_dir())
        section.reload()
        self.settle(w)
        self.assertEqual(section.list.keys(), ["teams-web"])
        shown = section.list.row("teams-web").icon_widget
        self.assertFalse(shown.icon().isNull())
        self.assertEqual(shown.icon().pixmap(16, 16).toImage().pixelColor(8, 8).name(), "#4647c8",
                         "the website's icon, not the Boswas one")
        self.assertEqual(section.suggested.row("teams").control().text(), "Installed")
        self.assertFalse(section.suggested.row("teams").control().isEnabled())
        section.list.row("teams-web").open_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.started, [[E["gio"], "launch", str(entry)]])
        section.name_box.setText("Intranet")
        section.url_box.setText("http://intranet.example.com")
        section.install_button.click()
        self.settle(w)
        self.assertIn("https", section.error.message())
        section.list.row("teams-web").remove_button.click()
        self.settle(w)
        self.assertEqual(self.questions[-1][0], "Uninstall Teams (web)?")
        self.assertFalse(entry.exists())
        self.assertFalse((self.home / ".local/share/boswas/web-apps/teams-web").exists())
        self.assertFalse(kept.exists())

    def test_offline_the_boswas_icon(self):
        w = self.window()
        section = self.section(w, "web-apps", "web-apps")
        section.suggested.row("gmail").control().click()
        self.settle(w)
        entry = self.home / ".local/share/applications/com.boswas.WebApp.gmail.desktop"
        self.assertIn("Icon=boswas-web-app\n", entry.read_text(encoding="utf-8"))
        self.assertEqual(self.rig.web_requests, ["https://mail.google.com/", "https://mail.google.com/favicon.ico",
                                                 "https://icons.duckduckgo.com/ip3/mail.google.com.ico"])
        section.reload()
        self.settle(w)
        self.assertFalse(section.list.row("gmail").icon_widget.icon().isNull())

    def test_without_chromium(self):
        os.unlink(self.rig.root / "usr/bin/chromium")
        w = self.window()
        section = self.section(w, "web-apps", "web-apps")
        self.assertIn("Chromium", section.notice.message())
        self.assertFalse(section.install_button.isEnabled())
        self.assertFalse(section.suggested.row("outlook").control().isEnabled())


class DevicesTest(PageCase):
    def test_cameras_and_usb(self):
        w = self.window()
        cameras = self.section(w, "cameras", "connected-cameras")
        self.assertEqual(cameras.list.keys(), ["video0"])
        self.assertEqual(cameras.list.row("video0").title(), "Integrated Camera: Integrated C")
        page = w.page("cameras")
        self.assertEqual([t.program.id for t in page.programs.tiles], ["camera"])
        page.programs.tile("camera").click()
        self.settle(w)
        self.assertEqual(self.cmd.started, [[E["boswas-camera"]]])
        usb = self.section(w, "usb", "usb-devices")
        self.assertEqual([usb.list.row(k).title() for k in usb.list.keys()], ["USB Keyboard"])
        self.assertNotIn("SECRET", usb.list.row(usb.list.keys()[0]).description())


class UsbDriveTest(PageCase):
    def setUp(self):
        super().setUp()
        fx.add_usb_stick(self.rig.root)
        self.steps = [commands.udisksctl_argv("unmount", "/dev/sdb1"), commands.udisksctl_argv("power-off", "/dev/sdb")]

    def test_open_in_files_and_eject(self):
        w = self.window()
        usb = self.section(w, "usb", "usb-devices")
        self.assertEqual([usb.list.row(k).title() for k in usb.list.keys()], ["USB Keyboard", "Ultra Fit"])
        keyboard, stick = (usb.list.row(k) for k in usb.list.keys())
        self.assertFalse(keyboard.eject_button.isVisibleTo(usb) or keyboard.open_button.isVisibleTo(usb))
        self.assertTrue(stick.eject_button.isEnabled() and stick.open_button.isEnabled())
        self.assertIn("/media/alice/USB STICK", stick.description())
        self.assertNotIn("SECRET", stick.description())
        self.assertEqual(self.ran("udisksctl"), [], "showing the page changes nothing")
        if SHOTS:
            testing.grab(w, Path(SHOTS) / f"usb-eject-{SCHEME}.png")
        stick.open_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.started[-1], [E["boswas-files"], "/media/alice/USB STICK"])
        for command in self.steps:
            self.cmd.outputs[tuple(command)] = fx.completed()
        stick.eject_button.click()
        self.settle(w)
        self.assertEqual(self.ran("udisksctl"), self.steps, "unmount, then power off, as Files does")
        self.assertEqual(usb.notice.message(), "Ultra Fit can be removed now.")

    def test_a_drive_in_use_and_one_the_system_uses(self):
        self.cmd.outputs[tuple(self.steps[0])] = fx.completed("", 1, "Error unmounting /dev/sdb1: "
                                                                    "GDBus.Error:org.freedesktop.UDisks2.Error."
                                                                    "DeviceBusy: target is busy")
        w = self.window()
        usb = self.section(w, "usb", "usb-devices")
        usb.list.row("1-4").eject_button.click()
        self.settle(w)
        self.assertEqual(self.ran("udisksctl"), self.steps[:1], "no power-off after a failed unmount")
        self.assertIn("is in use", usb.error.message())
        (self.rig.root / "proc/self/mountinfo").write_text(
            "85 22 8:17 / /run/live/medium ro shared:45 - iso9660 /dev/sdb1 ro\n")
        usb.reload()
        self.settle(w)
        stick = usb.list.row("1-4")
        self.assertFalse(stick.eject_button.isEnabled())
        self.assertIn("in use by the system", stick.description())
        usb.eject("1-4")
        self.settle(w)
        self.assertEqual(len(self.ran("udisksctl")), 1, "the boot medium is never ejected")


class NetworkTest(PageCase):
    def test_vpn_connections(self):
        w = self.window()
        section = self.section(w, "vpn", "vpn-connections")
        self.assertEqual(section.list.keys(), [fx.WG_UUID, fx.VPN_UUID])
        office = section.list.row(fx.VPN_UUID)
        self.assertEqual(office.description(), "VPN · Not connected")
        office.connect_button.click()
        self.settle(w)
        self.assertIn([E["nmcli"], "-t", "connection", "up", "uuid", fx.VPN_UUID], self.ran("nmcli"))
        self.assertFalse(section.error.isHidden())                          # no canned answer: it failed, said so
        self.cmd.outputs[tuple(commands.nmcli_change_argv("connection", "up", "uuid", fx.VPN_UUID))] = \
            fx.completed("", 4, "Error: Connection activation failed: Secrets were required, but not provided.")
        office.connect_button.click()
        self.settle(w)
        self.assertIn("answer the prompt", section.error.message())    # the desktop asks for VPN secrets
        self.answer = False
        section.list.row(fx.WG_UUID).remove_button.click()
        self.settle(w)
        self.assertNotIn("delete", [word for c in self.ran("nmcli") for word in c])

    def test_import_by_content(self):
        w = self.window()
        section = self.section(w, "vpn", "vpn-connections")
        wg = Path(self.tmp.name) / "wg-office.conf"
        wg.write_text("[Interface]\nPrivateKey = abc=\n[Peer]\nPublicKey = def=\n")
        self.chosen = str(wg)
        self.cmd.outputs[tuple(commands.nmcli_change_argv("connection", "import", "type", "wireguard", "file",
                                                          str(wg)))] = fx.completed("Connection added.\n")
        section.file_button.click()                                     # Add VPN types one in; this imports
        self.settle(w)
        self.assertEqual(self.questions[-1][0], "Add this WireGuard connection?")
        self.assertEqual([c for c in self.ran("nmcli") if "import" in c],
                         [commands.nmcli_change_argv("connection", "import", "type", "wireguard", "file", str(wg))])
        self.assertIn("was added", section.notice.message())
        other = Path(self.tmp.name) / "notes.txt"
        other.write_text("hello\n")
        section.import_file(str(other))
        self.assertIn("not a WireGuard or OpenVPN", section.error.message())

    def test_adapters(self):
        w = self.window()
        section = self.section(w, "advanced-network", "network-adapters")
        self.assertEqual(section.list.keys(), ["enp3s0", "wlp2s0"])
        wifi = section.list.row("wlp2s0")
        self.assertIn("Received 1.4 GiB", wifi.usage_row.description())
        self.assertEqual(wifi.mac_row.description(), "Shown only when you ask")
        wifi.mac_button.click()
        self.assertEqual(wifi.mac_row.description(), "a0:b1:c2:d3:e4:f5")
        self.assertFalse(section.list.row("enp3s0").switch.isEnabled())     # no cable: nothing to enable
        self.answer = False
        wifi.switch.click()
        self.settle(w)
        self.assertEqual(self.cmd.changes(), [])
        self.answer = True
        wifi.switch.click()
        self.settle(w)
        self.assertEqual(self.cmd.changes(), [[E["nmcli"], "-t", "device", "disconnect", "wlp2s0"]])


class EthernetTest(PageCase):
    def setUp(self):
        super().setUp()
        self.cmd.outputs.update(fx.wired_outputs())
        self.modify = lambda *words: tuple(commands.nmcli_change_argv("connection", "modify", "uuid", fx.WIRED_UUID,
                                                                      *words))
        self.up = tuple(commands.nmcli_change_argv("connection", "up", "uuid", fx.WIRED_UUID))

    def test_shows_the_settings_and_properties(self):
        w = self.window()
        section = self.section(w, "ethernet", "wired-connection")
        self.assertEqual(section.list.keys(), ["enp3s0"])
        adapter = section.list.row("enp3s0")
        self.assertEqual(adapter.heading.text(), "enp3s0 · Wired connection 1")
        self.assertEqual(adapter.ip.description(), "Automatic (DHCP)")
        self.assertEqual(adapter.dns.description(), "Automatic (DHCP)")
        self.assertFalse(adapter.metered_switch.isChecked())
        rows = {row.title(): row.description() for row in adapter.properties.cards() if not row.isHidden()}
        self.assertEqual(rows, {"Link speed": "1 Gb/s", "IPv4 address": "192.168.1.23/24", "IPv4 gateway": "192.168.1.1",
                                "IPv6 address": "fe80::5054:ff:fe12:3456/64", "DNS servers": "192.168.1.1",
                                "Physical address (MAC)": "52:54:00:12:34:56"})
        self.assertEqual(self.cmd.changes(), [], "showing the page changes nothing")
        adapter.copy_button.click()
        self.assertIn("Physical address (MAC): 52:54:00:12:34:56", QApplication.clipboard().text())

    def test_manual_ip_address_and_dns(self):
        w = self.window()
        section = self.section(w, "ethernet", "wired-connection")
        adapter = section.list.row("enp3s0")
        manual = self.modify("ipv4.method", "manual", "ipv4.addresses", "192.168.1.50/24", "ipv4.gateway",
                             "192.168.1.1", "ipv4.dns", "192.168.1.1", "ipv4.ignore-auto-dns", "yes", "ipv6.dns", "",
                             "ipv6.ignore-auto-dns", "yes")
        self.cmd.outputs[manual] = fx.completed()
        self.cmd.outputs[self.up] = fx.completed("Connection successfully activated\n")
        adapter.ip_button.click()
        dialog = section.dialog
        self.assertIsNotNone(dialog)
        self.assertFalse(dialog.form_holder.isEnabled(), "Automatic: nothing to type")
        dialog.mode.setCurrentIndex(1)
        self.assertFalse(dialog.primary_button.isEnabled())
        dialog.address.setText("192.168.1.50")
        dialog.prefix.setText("24")
        dialog.gateway.setText("10.0.0.1")
        self.assertIn("same network", dialog.problem.text())
        dialog.gateway.setText("192.168.1.1")
        self.assertIn("at least one DNS server", dialog.problem.text())
        dialog.dns1.setText("192.168.1.1")
        self.assertTrue(dialog.primary_button.isEnabled())
        if SHOTS:
            testing.grab(w, Path(SHOTS) / f"ethernet-ip-dialog-{SCHEME}.png")
        dialog.primary_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.changes(), [list(manual), list(self.up)], "modify, then apply to the active one")
        self.assertIn("The connection was started again", section.notice.message())

    def test_dns_servers_and_metered(self):
        w = self.window()
        section = self.section(w, "ethernet", "wired-connection")
        adapter = section.list.row("enp3s0")
        dns = self.modify("ipv4.dns", "1.1.1.1", "ipv4.ignore-auto-dns", "yes", "ipv6.dns", "2606:4700:4700::1111",
                          "ipv6.ignore-auto-dns", "yes")
        for command in (dns, self.modify("connection.metered", "yes"), self.up):
            self.cmd.outputs[command] = fx.completed()
        adapter.dns_button.click()
        dialog = section.dialog
        self.assertTrue(dialog.mode.model().item(0).isEnabled(), "with DHCP the network's servers can be used")
        dialog.mode.setCurrentIndex(1)
        dialog.fields[0].setText("1.1.1.1")
        dialog.fields[1].setText("not-an-address")
        self.assertFalse(dialog.primary_button.isEnabled())
        self.assertIn("not an IPv4 or IPv6", dialog.problem.text())
        dialog.fields[1].setText("2606:4700:4700::1111")
        dialog.primary_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.changes(), [list(dns), list(self.up)])
        adapter.metered_switch.click()
        self.settle(w)
        self.assertEqual(self.cmd.changes()[-2:], [list(self.modify("connection.metered", "yes")), list(self.up)])
        section.edit_dns("enp3s0")
        section.dialog.close_button.click()                                   # Cancel changes nothing
        self.settle(w)
        self.assertEqual(len(self.cmd.changes()), 4)

    def test_a_refusal_is_said_and_a_profile_that_is_not_active_is_not_started(self):
        self.cmd.outputs.update(fx.wired_outputs())
        devices = (E["nmcli"], "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device")
        self.cmd.outputs[devices] = fx.completed("enp3s0:ethernet:unavailable:--\n")
        connections = (E["nmcli"], "-t", "-f", "NAME,UUID,TYPE,DEVICE,ACTIVE", "connection", "show")
        self.cmd.outputs[connections] = fx.completed(f"Wired connection 1:{fx.WIRED_UUID}:802-3-ethernet::no\n")
        metered = self.modify("connection.metered", "yes")
        self.cmd.outputs[metered] = fx.completed("", 4, "Error: Insufficient privileges.")
        w = self.window()
        section = self.section(w, "ethernet", "wired-connection")
        section.list.row("enp3s0").metered_switch.click()
        self.settle(w)
        self.assertEqual(self.cmd.changes(), [list(metered)], "not active: nothing to start again")
        self.assertIn("Insufficient privileges", section.error.message())
        self.cmd.outputs[metered] = fx.completed()
        section.list.row("enp3s0").metered_switch.click()
        self.settle(w)
        self.assertIn("used when the connection starts", section.notice.message())

    def test_without_a_profile_or_nmcli(self):
        connections = (E["nmcli"], "-t", "-f", "NAME,UUID,TYPE,DEVICE,ACTIVE", "connection", "show")
        self.cmd.outputs[connections] = fx.completed("")
        w = self.window()
        section = self.section(w, "ethernet", "wired-connection")
        adapter = section.list.row("enp3s0")
        self.assertFalse(adapter.missing.isHidden())
        self.assertTrue(adapter.ip.isHidden())
        self.cmd.installed.discard(E["nmcli"])
        section.reload()
        self.settle(w)
        self.assertIn("nmcli is not installed", section.notice.message())


class BrightnessOnDisplayTest(PageCase):
    def test_display_shows_the_brightness_and_power_still_does(self):
        w = self.window()
        bridge = bridgeclient.for_widget(w)
        bridge.set_state(sb.BRIGHTNESS, sb.BrightnessState(0.6))
        section = self.section(w, "display", "brightness")
        self.settle(w)
        self.assertEqual(w.current_page(), "display")
        self.assertTrue(section.isVisibleTo(w))
        self.assertEqual(section.value.text(), "60 %")
        section.slider.setValue(40)
        self.assertEqual(bridgeclient.for_widget(section).commands("set-brightness")[-1]["level"], 0.4)
        if SHOTS:
            testing.grab(w, Path(SHOTS) / f"display-brightness-{SCHEME}.png")
        power = self.section(w, "power", "brightness")
        self.assertIsNot(power, section, "each page has its own section on the same bridge")
        w.handle_arguments(["--page", "power", "--section", "brightness"])
        self.settle(w)
        self.assertEqual(w.current_page(), "power")
        first = w.search("brightness")[0]
        self.assertEqual((first.page, first.section), ("display", "brightness"), "search lands on Display")


class FontsTest(PageCase):
    def test_list_preview_install_and_remove(self):
        w = self.window()
        section = self.section(w, "fonts", "fonts")
        self.assertEqual([section.list.item(i).text() for i in range(section.list.count())],
                         ["Hack", "Handwriting Demo", "Inter", "Liberation Serif", "Noto Sans"])
        section.search.setText("inter")
        self.assertEqual(section.list.count(), 1)
        self.assertEqual(section.preview_card.title_label.text(), "Inter")
        self.assertTrue(section.remove_button.isHidden())                   # a font of the system
        section.size.setCurrentIndex(0)
        self.assertEqual(section.sample.font().pointSize(), 12)
        section.search.setText("handwriting")
        self.assertFalse(section.remove_button.isHidden())
        font = Path(self.tmp.name) / "Nice Font.otf"
        font.write_bytes(b"OTTO" + b"\x00" * 300)
        self.chosen = str(font)
        section.install_button.click()
        self.settle(w)
        installed = self.home / ".local/share/fonts/Nice Font.otf"
        self.assertTrue(installed.exists())
        cache = [E["fc-cache"], "-f", str(self.home / ".local/share/fonts")]
        self.assertIn(cache, self.ran("fc-cache"))
        section.search.setText("handwriting")
        section.remove_button.click()
        self.settle(w)
        self.assertEqual(self.questions[-1][2], "Uninstall")
        self.assertFalse((self.home / ".local/share/fonts/HandwritingDemo.ttf").exists())


class AppsTest(PageCase):
    def test_installed_apps(self):
        w = self.window()
        section = self.section(w, "installed-apps", "installed-apps")
        rows = {section.list.row(key).title(): section.list.row(key) for key in section.list.keys()}
        self.assertIn("Debian package · kate · 24.12.3-1 · 8.8 MiB", rows["Kate"].description())
        self.assertTrue(rows["Boswas Control Center"].action.isHidden())       # a part of Boswas OS
        self.assertEqual(rows["Example Notepad"].action.text(), "Manage")
        section.source.setCurrentIndex(section.source.findData("windows"))
        section.populate()
        self.assertEqual({section.list.row(k).title() for k in section.list.keys()},
                         {"Example Notepad", "Example Paint"})
        section.source.setCurrentIndex(0)
        section.populate()
        rows["Kate"].action.click()
        self.settle(w)
        self.assertEqual(self.questions[-1][0], "Uninstall Kate?")
        self.assertEqual(self.cmd.streamed, [commands.sysops_argv("apt-remove", "kate")])
        rows["Example Notepad"].action.click()
        self.settle(w)
        self.assertEqual(self.cmd.started[-1], [E["boswas-compat-manager"]])

    # --- Start's "Uninstall": --page installed-apps --app ID ---
    def asked_for(self, w, *arguments):
        """Another start hands over ``arguments``; the Installed apps section once it has settled."""
        w.handle_arguments(list(arguments))
        self.settle(w)
        testing.process(300)
        self.assertEqual(w.current_page(), "installed-apps")
        return w.page("installed-apps").section("installed-apps")

    @staticmethod
    def marked(section) -> list[str]:
        return [section.list.row(key).title() for key in section.list.keys() if section.list.row(key).marked()]

    def in_view(self, w, widget) -> bool:
        viewport = w.page("installed-apps").scroll.viewport()
        top = widget.mapTo(viewport, widget.rect().topLeft()).y()
        return 0 <= top and top + widget.height() <= viewport.height()

    def test_start_uninstall_goes_to_the_application_and_uninstalls_nothing(self):
        w = self.window()
        w.resize(1100, 520)                    # a short window: the list does not fit
        w.show()
        section = self.asked_for(w, "--page", "installed-apps", "--app", "org.kde.kate")
        kate = section.list.row("debian:org.kde.kate")
        self.assertEqual(self.marked(section), ["Kate"])                    # selected: this row and no other
        self.assertEqual(kate.row_state(), "hover")                         # drawn as the selected row of a list
        self.assertTrue(self.in_view(w, kate))                              # scrolled into view
        self.assertGreater(w.page("installed-apps").scroll.verticalScrollBar().value(), 0)
        self.assertTrue(kate.action.isVisible())                            # its Uninstall is there to press
        self.assertEqual(kate.action.text(), "Uninstall")
        self.assertIs(QApplication.focusWidget(), kate.action)              # and has the keyboard
        self.assertTrue(section.notice.isHidden())
        # Nothing was asked, nothing ran: the person decides.
        self.assertEqual(self.questions, [])
        self.assertEqual(self.cmd.streamed, [])
        self.assertEqual(self.cmd.changes(), [])
        self.answer = False
        kate.action.click()
        self.settle(w)
        self.assertEqual(self.questions[-1][0], "Uninstall Kate?")
        self.assertEqual(self.cmd.streamed, [])                             # Cancel: still nothing
        self.answer = True
        kate.action.click()
        self.settle(w)
        self.assertEqual(self.cmd.streamed, [commands.sysops_argv("apt-remove", "kate")])

    def test_start_uninstall_finds_each_kind_of_application(self):
        w = self.window()
        w.show()
        # A Windows application, by its menu entry: its row, with Manage (the Compatibility Manager).
        section = self.asked_for(w, "--app", "boswas-winapp-com.example.notepad")
        notepad = section.list.row("windows:com.example.notepad")
        self.assertEqual(self.marked(section), ["Example Notepad"])
        self.assertEqual(notepad.action.text(), "Manage")
        self.assertIs(QApplication.focusWidget(), notepad.action)
        # Asking for another one moves the mark; the id may carry ".desktop".
        section = self.asked_for(w, "--page=installed-apps", "--app=org.kde.dolphin.desktop")
        self.assertEqual(self.marked(section), ["Dolphin"])
        self.assertIs(QApplication.focusWidget(), section.list.row("debian:org.kde.dolphin").action)
        # A search and a filter that hide the application are cleared for it.
        section.search.setText("notepad")
        section.source.setCurrentIndex(section.source.findData("windows"))
        section.populate()
        self.assertNotIn("debian:org.kde.kate", section.list.keys())
        section = self.asked_for(w, "--page", "installed-apps", "--app", "org.kde.kate")
        self.assertEqual((section.search.text(), section.source.currentData()), ("", "all"))
        self.assertEqual(self.marked(section), ["Kate"])
        self.assertTrue(self.in_view(w, section.list.row("debian:org.kde.kate")))
        # A search that still shows it stays as it is.
        section.search.setText("kat")
        section = self.asked_for(w, "--app", "org.kde.kate")
        self.assertEqual(section.search.text(), "kat")
        self.assertEqual(section.list.keys(), ["debian:org.kde.kate"])
        self.assertEqual(self.marked(section), ["Kate"])
        # Leaving the page lets go of the mark.
        w.show_page("display")
        self.settle(w)
        w.show_page("installed-apps")
        self.settle(w)
        self.assertEqual(self.marked(section), [])
        self.assertEqual(self.questions, [])
        self.assertEqual(self.cmd.streamed, [])

    def test_start_uninstall_of_what_cannot_be_uninstalled_says_so(self):
        w = self.window()
        w.resize(1100, 520)
        w.show()
        # A part of the system: its row is shown and marked, there is no Uninstall, and the page says why.
        section = self.asked_for(w, "--page", "installed-apps", "--app", "com.boswas.ControlCenter")
        own = section.list.row("debian:com.boswas.ControlCenter")
        self.assertEqual(self.marked(section), ["Boswas Control Center"])
        self.assertTrue(own.action.isHidden())
        self.assertFalse(section.notice.isHidden())
        self.assertEqual(section.notice.message(),
                         "Boswas Control Center cannot be uninstalled here: a part of Boswas OS.")
        self.assertEqual(section.notice.severity(), "info")
        self.assertIn("A part of Boswas OS.", own.description())
        self.assertTrue(own.state_label.isVisible())                        # and the row, where its button would be
        self.assertEqual(own.state_label.text(), "Cannot be uninstalled")
        self.assertIs(QApplication.focusWidget(), own)                      # the keyboard is on the row itself
        self.assertTrue(self.in_view(w, own))
        self.assertTrue(self.in_view(w, section.notice))                    # the message is in view with it
        # An entry outside the package manager, at the end of the list: scrolled to, with its reason.
        section = self.asked_for(w, "--app", "kde4-oldapp")
        old = section.list.row("other:kde4-oldapp")
        self.assertEqual(self.marked(section), ["Old App"])
        self.assertTrue(self.in_view(w, old))
        self.assertEqual(section.notice.message(),
                         "Old App cannot be uninstalled here: installed outside the package manager.")
        self.assertFalse(own.marked())
        self.assertTrue(own.state_label.isHidden())                         # only the row that was asked for says so
        self.assertEqual(own.focusPolicy(), Qt.FocusPolicy.NoFocus)         # only the marked row takes the keyboard
        # An application that can be uninstalled: the notice goes.
        section = self.asked_for(w, "--app", "org.kde.kate")
        self.assertTrue(section.notice.isHidden())
        self.assertTrue(section.list.row("debian:org.kde.kate").state_label.isHidden())
        self.assertEqual(self.questions, [])
        self.assertEqual(self.cmd.streamed, [])

    def test_start_uninstall_of_an_unknown_application_says_so(self):
        w = self.window()
        w.resize(1100, 520)
        w.show()
        section = self.asked_for(w, "--page", "installed-apps", "--app", "org.kde.kate")
        self.assertEqual(self.marked(section), ["Kate"])
        # No such application (uninstalled meanwhile, or never there): said on the page, nothing marked.
        section = self.asked_for(w, "--page", "installed-apps", "--app", "org.example.Gone")
        self.assertEqual(self.marked(section), [])
        self.assertFalse(section.notice.isHidden())
        self.assertEqual(section.notice.severity(), "warning")
        self.assertIn("No installed app has the id “org.example.Gone”", section.notice.message())
        self.assertTrue(self.in_view(w, section.notice))
        # A hidden entry is not an installed app of the list either.
        section = self.asked_for(w, "--app", "hidden")
        self.assertIn("“hidden”", section.notice.message())
        # What is not an id at all never reaches the page: the arguments are ignored as a whole.
        w.show_page("display")
        self.settle(w)
        for arguments in (["--page", "installed-apps", "--app", "../../etc/passwd"], ["--app", "a b"], ["--app"],
                          ["--page", "display", "--app", "org.kde.kate"]):
            w.handle_arguments(arguments)
            self.settle(w)
            self.assertIn(w.current_page(), ("display", "installed-apps"), arguments)
            self.assertEqual(self.marked(section), [], arguments)
            self.assertIsNone(section.wanted, arguments)
        # Nor does anything else that is handed to the window or the section directly.
        for value in ("../../etc/passwd", "a b", "", "x" * 300, "a\nb", None):
            w.show_installed_app(value)
            self.settle(w)
            self.assertIsNone(section.wanted, repr(value))
            self.assertTrue(section.notice.isHidden(), repr(value))
        self.assertEqual(self.questions, [])
        self.assertEqual(self.cmd.streamed, [])

    def test_start_uninstall_reads_the_list_again_and_works_at_the_first_start(self):
        # The first start of the program: the window opens at the application.
        w = MainWindow(self.rig.backend, initial_app="org.kde.kate")
        w.ask = self._ask
        self.windows.append(w)
        w.show()
        self.settle(w)
        testing.process(300)
        self.assertEqual(w.current_page(), "installed-apps")
        section = w.page("installed-apps").section("installed-apps")
        self.assertEqual(self.marked(section), ["Kate"])
        self.assertIs(QApplication.focusWidget(), section.list.row("debian:org.kde.kate").action)
        self.assertEqual(w.history, [])                                     # Back leads to the category, as ever
        # An application for another page is none: the page wins.
        other = MainWindow(self.rig.backend, initial_page="display", initial_app="org.kde.kate")
        self.windows.append(other)
        self.settle(other)
        self.assertEqual(other.current_page(), "display")
        # An application installed after the list was read is found: the list is read again first.
        fx.write(Path(self.tmp.name) / "usr/share/applications/org.example.New.desktop",
                 fx.DESKTOP + "Name=New Tool\nExec=kate\n")
        self.assertIsNone(section.list.row("other:org.example.New"))
        section = self.asked_for(w, "--page", "installed-apps", "--app", "org.example.New")
        self.assertEqual(self.marked(section), ["New Tool"])
        self.assertEqual(section.notice.message(),
                         "New Tool cannot be uninstalled here: installed outside the package manager.")
        self.assertEqual(self.questions, [])
        self.assertEqual(self.cmd.streamed, [])

    def test_optional_features(self):
        w = self.window()
        section = self.section(w, "optional-features", "optional-features")
        keys = section.list.keys()
        self.assertIn("firefox-de", keys)                                   # de_DE is generated on this device
        self.assertEqual(section.list.row("7zip").action.text(), "Remove")
        self.assertEqual(section.list.row("7zip").state_label.text(), "Installed")
        printing = section.list.row("printing")
        self.assertEqual(printing.action.text(), "Install")
        self.answer = False
        printing.action.click()
        self.assertEqual(self.cmd.streamed, [])
        self.answer = True
        printing.action.click()
        self.settle(w)
        self.assertEqual(self.cmd.streamed, [commands.sysops_argv("apt-install", "--no-recommends", "cups")])


class PrivacyTest(PageCase):
    def test_app_permissions(self):
        w = self.window()
        section = self.section(w, "app-permissions", "app-permissions")
        self.assertEqual(section.list.keys(), ["org.example.Draw", "org.example.Maps", "org.example.Meet"])
        meet = section.list.row("org.example.Meet")
        self.assertEqual(meet.header.description(), "2 permissions, 2 allowed")
        camera = next(row for row in meet.rows if row.title() == "Camera")
        self.assertEqual(camera.description(), "Allowed")
        camera.control().click()
        self.settle(w)
        self.assertEqual(self.questions[-1][0], "Revoke camera for org.example.Meet?")
        self.assertEqual(self.cmd.changes(), [[E["flatpak"], "permission-remove", "devices", "camera",
                                               "org.example.Meet"]])
        self.assertIn("not sandboxed", section.native.description())

    def test_diagnostics(self):
        page = self.window(page="privacy").page("privacy")
        self.assertIn("sends no diagnostic data", page.diagnostics_text.text())
        self.assertFalse(page.statement.is_open())
        self.assertIn("Never on any device", page.statement_text.text())


class UpdatesTest(PageCase):
    def test_history_and_options(self):
        w = self.window()
        history = self.section(w, "update-history", "update-history")
        self.assertEqual(len(history.list.keys()), 3)
        self.assertIn("1 by automatic security updates", history.summary.description())
        first = history.list.row(history.list.keys()[0])
        self.assertEqual(first.header.title(), "Updated 2 packages")
        self.assertIn("libssl3t64", " ".join(card.description() for card in first.cards()))
        options = self.section(w, "update-options", "automatic-updates")
        values = options.values()
        self.assertEqual(values["Automatic security updates"], "On (unattended-upgrades)")
        self.assertIn("Download updates in advance", values)
        updates = w.page("updates")
        self.assertEqual(updates.subpages.visible_keys(), ["update-history", "update-options"])


if PYSIDE:
    import test_settings_display as shared                # the compositor stand-in of the display tests

    class RecommendedTest(testing.FluentTestCase):
        def test_dark_mode_and_night_light_apply_at_once(self):
            from boswas_control_center.ui.home import RecommendedSection
            compositor = shared.FakeCompositor(shared.HEADLESS)
            settings = cc.Settings(dict(os.environ), system_files=(str(self.tmp / "a.toml"), str(self.tmp / "b.toml")),
                                   control=compositor)
            compositor.attach(settings)
            section = self.keep(RecommendedSection(config=settings))
            self.show(section, 600, 400)
            section.activate()
            shared.settle(section)
            self.assertTrue(section.dark.isChecked())                     # dark is the default
            testing.click(section.dark)
            shared.settle(section)
            self.assertEqual(settings.snapshot().get("appearance", "scheme"), "light")
            testing.click(section.night)
            shared.settle(section)
            self.assertTrue(settings.snapshot().get("night_light", "enabled"))
            section.deactivate()


if __name__ == "__main__":
    unittest.main()
