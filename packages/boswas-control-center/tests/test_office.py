"""Printers, scanners, smart cards and web apps without Qt: parsing, checks, fixed forms and the user's files.

RealCupsTest runs the same reading code against a real CUPS scheduler when
BOSWAS_TEST_CUPS_SERVER names its socket (a test cupsd with a printer that
writes to a file); it is skipped otherwise.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures as fx  # noqa: E402,F401  (import path)

from boswas_control_center import commands, printing, securitykeys, userfiles, webapps  # noqa: E402

E = commands.EXECUTABLES


class PrintingParsersTest(unittest.TestCase):
    def test_destinations(self):
        found = printing.parse_destinations(fx.LPSTAT_LE + "x" * 3000 + " network none ipp://a/\n")
        self.assertEqual([(d.name, d.kind) for d in found],
                         [("Office_Laser", "permanent"), ("Home_Inkjet", "permanent"), ("HP_LaserJet_M404", "network"),
                          ("Brother_MFC_L2710", "network")])
        self.assertEqual(found[0].connection, "Network")
        self.assertFalse(found[0].driverless, "a raw socket printer needs its driver")
        self.assertTrue(found[2].driverless)
        self.assertEqual(found[3].connection, "USB", "ipp-usb's printers are on USB")
        self.assertEqual(printing.parse_destinations("A temporary ipp://localhost/printers/A ipp://x/ipp/print\n")[0]
                         .kind, "temporary")

    def test_queue(self):
        jobs = printing.parse_queue(fx.LPQ_HOME, "Home_Inkjet")
        self.assertEqual([(j.id, j.owner, j.title, j.size, j.rank) for j in jobs],
                         [(12, "alice", "Quarterly report.pdf", 123904, "active"), (13, "unknown", "unknown", 1024,
                                                                                    "1st")])
        self.assertFalse(jobs[1].own_visible)
        self.assertEqual(printing.queue_state(fx.LPQ_HOME), "Printing")
        self.assertEqual(printing.queue_state(fx.LPQ_EMPTY), "Paused")
        self.assertEqual(printing.parse_queue(fx.LPQ_EMPTY, "Office_Laser"), [])
        weird = "1st     bob     7       name\twith\x1b[31m escape          99 bytes\n"
        self.assertEqual(printing.parse_queue(weird, "P")[0].title, "name with escape")
        self.assertEqual(printing.size_text(123904), "121 KB")

    def test_drivers_and_ranking(self):
        drivers = printing.parse_drivers(fx.LPINFO_M)
        self.assertNotIn("-bad", [d.name for d in drivers])
        self.assertTrue(drivers[0].driverless)
        best = printing.rank_drivers(drivers, "Brother HL-L2350DW series")
        self.assertEqual([d.name for d in best], ["brlaser:0/cups/model/brlaser/br2350.ppd",
                                                  "gutenprint.5.3://brother-hl-l2350dw/expert"])
        self.assertEqual(printing.rank_drivers(drivers, "Brother HL-L2350DW", driverless=True)[0].name, "everywhere")
        self.assertEqual(printing.rank_drivers(drivers, "Brother"), [], "the make alone matches nothing")
        self.assertEqual([d.name for d in printing.search_drivers(drivers, "zebra epl")],
                         ["drv:///sample.drv/zebraep2.ppd"])
        for bad in ("../x.ppd", "-m", "a b", "x" * 600, "drv:///x;rm"):
            self.assertEqual(printing.valid_driver(bad), bad == "drv:///x;rm", bad)

    def test_devices_of_cups_pk_helper(self):
        devices = printing.parse_devices(fx.DEVICES_GET)
        self.assertEqual([d.uri for d in devices], ["usb://Brother/HL-L2350DW%20series?serial=E78123",
                                                    "dnssd://Zebra%20ZD421._pdl-datastream._tcp.local/"])
        self.assertEqual(devices[0].title, "Brother HL-L2350DW series")
        self.assertEqual(devices[0].connection, "USB")
        self.assertFalse(devices[0].driverless)
        self.assertTrue(devices[1].driverless)
        with self.assertRaises(ValueError):
            printing.parse_devices(json.dumps({"type": "sa{ss}", "data": ["not-authorized", {}]}))
        with self.assertRaises(ValueError):
            printing.parse_devices("not json")
        self.assertEqual(printing.busctl_error('{"type":"s","data":[""]}'), "")
        self.assertEqual(printing.busctl_error('{"type":"s","data":["Printer name already exists"]}'),
                         "Printer name already exists")

    def test_names_uris_and_addresses(self):
        self.assertEqual(printing.suggest_name("HP LaserJet M404n"), "HP_LaserJet_M404n")
        self.assertEqual(printing.suggest_name("HP LaserJet M404n", ["hp_laserjet_m404n"]), "HP_LaserJet_M404n_2")
        self.assertEqual(printing.suggest_name("  ##  "), "Printer")
        self.assertEqual(printing.display_name("Office_Laser"), "Office Laser")
        for uri in ("usb://Brother/HL?serial=1", "ipp://192.168.1.4/ipp/print", "socket://p:9100",
                    "dnssd://A%20B._ipp._tcp.local/", "lpd://h/queue", "ipps://[fe80::1]/ipp/print"):
            self.assertTrue(printing.valid_device_uri(uri), uri)
        for uri in ("file:///etc/shadow", "smb://x/y", "ipp://", "ipp://a b/", "-x://a", "ipp:/x", "",
                    "socket://x\n", "http://p/", "cups-pdf:/", "ipp://a/" + "x" * 1100):
            self.assertFalse(printing.valid_device_uri(uri), uri)
        self.assertEqual(printing.address_uri("192.168.1.40", "ipp"), "ipp://192.168.1.40/ipp/print")
        self.assertEqual(printing.address_uri("Printer.Local", "socket"), "socket://printer.local:9100")
        self.assertEqual(printing.address_uri("fe80::1", "ipp"), "ipp://[fe80::1]/ipp/print")
        for bad in ("", "224.0.0.251", "a b", "host;reboot", "x" * 300, "http://h/"):
            with self.assertRaises(ValueError, msg=bad):
                printing.address_uri(bad, "ipp")
        with self.assertRaises(ValueError):
            printing.address_uri("1.2.3.4", "smb")

    def test_scanners(self):
        found = printing.parse_scanners(fx.SCANIMAGE_LIST + "bad\tline\n-x:y\ta\tb\tc\n")
        self.assertEqual([s.device for s in found], ["airscan:e0:HP LaserJet MFP M426fdw", "epson2:libusb:001:004"])
        self.assertEqual([s.connection for s in found], ["Network", "USB"])


class CupsFormsTest(unittest.TestCase):
    def test_reading_forms(self):
        self.assertEqual(commands.argv("lpstat", "-l", "-e"), [E["lpstat"], "-l", "-e"])
        self.assertEqual(commands.argv("lpinfo", "-m"), [E["lpinfo"], "-m"])
        self.assertEqual(commands.lpq_argv("Office_Laser"), [E["lpq"], "-P", "Office_Laser"])
        self.assertEqual(commands.lpoptions_default_argv("Office_Laser"), [E["lpoptions"], "-d", "Office_Laser"])
        self.assertEqual(commands.argv("scanimage", "-f", printing.SCANNER_FORMAT)[1:], ["-f", "%d\t%v\t%m\t%t%n"])
        for bad in (("lpinfo", "-v"), ("lpinfo", "-m", "--include-schemes", "x"), ("lpq", "-P", "x"),
                    ("lpoptions", "-d", "x"), ("scanimage", "-L"), ("scanimage", "--device", "x"),
                    ("opensc-tool", "--send-apdu", "00"), ("p11-kit", "server", "x"), ("boswas-scanner", "x"),
                    ("lpstat", "-W", "all")):
            with self.assertRaises(ValueError, msg=bad):
                commands.argv(*bad)
        for bad in ("-o", "a b", "x/y", ""):
            for builder in (commands.lpq_argv, commands.lpoptions_default_argv):
                with self.assertRaises(ValueError, msg=bad):
                    builder(bad)
        for command in ([E["lpq"], "-P", "a", "-a"], [E["lpq"], "-a"], [E["lpoptions"], "-p", "x", "-o", "a=b"],
                        [E["lpoptions"], "-x", "a"], [E["lpinfo"], "-v"], [E["scanimage"], "-d", "x", "-o", "/f"],
                        [E["p11-kit"], "list-modules", "-v"], [E["boswas-scanner"], "--x"]):
            with self.assertRaises(ValueError, msg=command):
                commands._check(command)
        for command in (commands.lpq_argv("P"), commands.lpoptions_default_argv("P"), commands.argv("lpinfo", "-m"),
                        commands.argv("p11-kit", "list-modules"), commands.argv("opensc-tool", "--list-readers")):
            commands._check(command)

    def test_cups_pk_helper_forms(self):
        add = commands.cups_admin_argv("PrinterAdd", "P1", "ipp://h/ipp/print", "everywhere", "HP M404", "")
        self.assertEqual(add, [E["busctl"], "--system", "--json=short", "--timeout=180", "--", "call",
                               "org.opensuse.CupsPkHelper.Mechanism", "/", "org.opensuse.CupsPkHelper.Mechanism",
                               "PrinterAdd", "sssss", "P1", "ipp://h/ipp/print", "everywhere", "HP M404", ""])
        self.assertEqual(commands.cups_admin_argv("PrinterSetShared", "P1", False)[-3:], ["sb", "P1", "false"])
        self.assertEqual(commands.cups_admin_argv("JobCancelPurge", 12, False)[-3:], ["ib", "12", "false"])
        devices = commands.cups_admin_argv("DevicesGet")
        self.assertEqual(devices[9:14], ["DevicesGet", "iiasas", "15", "0", "0"])
        self.assertIn("snmp", devices)
        for bad in (("PrinterAdd", "P 1", "ipp://h/", "everywhere", "", ""),
                    ("PrinterAdd", "P1", "file:///etc/passwd", "everywhere", "", ""),
                    ("PrinterAdd", "P1", "ipp://h/", "../../etc/x", "", ""),
                    ("PrinterAdd", "P1", "ipp://h/", "everywhere", "x\n", ""),
                    ("PrinterAdd", "P1", "ipp://h/", "everywhere", "-o", ""),
                    ("PrinterSetShared", "P1", True), ("PrinterSetEnabled", "P1", "true"),
                    ("PrinterSetAcceptJobs", "P1", True, "because"), ("JobCancelPurge", 12, True),
                    ("JobCancelPurge", True, False), ("JobCancelPurge", 0, False), ("ServerSetSettings",),
                    ("FilePut", "/etc/cups/cupsd.conf", "/tmp/x"), ("PrinterDelete", "a;b"), ("DevicesGet", 5)):
            with self.assertRaises(ValueError, msg=bad):
                commands.cups_admin_argv(*bad)
        commands._check(add)
        commands._check(devices)
        tampered = [add[:10] + ["sssss", "P1", "file:///etc/passwd", "everywhere", "", ""],
                    add[:9] + ["FilePut", "ss", "/etc/cups/cupsd.conf", "/tmp/x"],
                    add[:3] + ["--timeout=999"] + add[4:], devices[:-1] + ["usb"],
                    commands.cups_admin_argv("PrinterSetShared", "P1", False)[:-1] + ["true"]]
        for command in tampered:
            with self.assertRaises(ValueError, msg=command):
                commands._check(command)


class SecurityKeysParsersTest(unittest.TestCase):
    def test_readers_and_modules(self):
        readers = securitykeys.parse_readers(fx.OPENSC_READERS)
        self.assertEqual([(r.index, r.name, r.card, r.pin_pad) for r in readers],
                         [(0, "Feitian ePass2003 00 00", True, False), (1, "Generic Smart Card Reader 01 00", False,
                                                                        True)])
        self.assertEqual(securitykeys.parse_readers("No smart card readers found.\n"), [])
        modules = securitykeys.parse_modules(fx.P11_MODULES)
        self.assertEqual([m.name for m in modules], ["opensc-pkcs11"], "p11-kit's trust module is no key")
        self.assertEqual(modules[0].tokens, (securitykeys.Token("ePass2003 (User PIN)", "EnterSafe", "PKCS#15"),))
        self.assertNotIn("2B2C3D4E5F", repr(modules))
        self.assertEqual(securitykeys.no_readers_reason("Failed to establish context: Service not available", 1),
                         "The smart card service (pcscd) is not running.")
        self.assertEqual(securitykeys.no_readers_reason("No smart card readers found.", 0), "")

    def test_module_paths(self):
        def fake(uid=0, mode=0o100755, link=False):
            def call(path):
                if link and not path.endswith("/"):
                    return SimpleNamespace(st_uid=uid, st_mode=stat.S_IFLNK | 0o777)
                return SimpleNamespace(st_uid=uid, st_mode=mode if path.endswith(".so") else 0o40755)
            return call

        same = lambda path: path                            # noqa: E731 (no links: the path is its own target)
        good = "/opt/WatchData/ProxKey/lib/libwdpkcs_SignatureP11.so"
        self.assertEqual(securitykeys.check_module_path(good, lstat=fake(), stat_follow=fake(), realpath=same), good)
        self.assertEqual(securitykeys.module_name_for(good), "libwdpkcs_signaturep11")
        for bad, why in (("relative/lib.so", "a file ending"), ("/home/a/lib.so", "installed in the system"),
                         ("/usr/lib/../../home/a/x.so", "a file ending"), ("/usr/lib/x.txt", "a file ending")):
            with self.assertRaises(ValueError, msg=bad) as caught:
                securitykeys.check_module_path(bad, lstat=fake(), stat_follow=fake(), realpath=same)
            self.assertIn(why, str(caught.exception))
        with self.assertRaises(ValueError):
            securitykeys.check_module_path(good, lstat=fake(), stat_follow=fake(uid=1000), realpath=same)
        with self.assertRaises(ValueError):
            securitykeys.check_module_path(good, lstat=fake(), stat_follow=fake(mode=0o100777), realpath=same)
        self.assertEqual(securitykeys.module_file_text(good).splitlines()[-1], f"module: {good}")


    def test_a_linked_module_is_registered_by_its_resolved_path(self):
        """Security review, round 8 (office-release finding 3): the file and folders checked were the link's
        target's, but the module file named the link, which someone else could re-point later if its folder is
        theirs to write (here: a world-writable vendor folder below /opt)."""
        library = "/usr/lib/x86_64-linux-gnu/vendor/libtoken.so.1"
        link = "/opt/vendor/lib/libtoken.so"

        def lstat(path):
            if path == link:
                return SimpleNamespace(st_uid=1000, st_mode=stat.S_IFLNK | 0o777)
            return SimpleNamespace(st_uid=0, st_mode=0o100755 if path == library else 0o40755)

        def stat_follow(path):
            if path == "/opt/vendor/lib":
                return SimpleNamespace(st_uid=0, st_mode=0o40777)        # writable by everyone, no sticky bit
            return SimpleNamespace(st_uid=0, st_mode=0o100755 if path in (library, link) else 0o40755)

        resolved = securitykeys.check_module_path(link, lstat=lstat, stat_follow=stat_follow,
                                                  realpath=lambda path: library if path == link else path)
        self.assertEqual(resolved, library)
        self.assertEqual(securitykeys.module_file_text(resolved).splitlines()[-1], f"module: {library}")
        self.assertNotIn(link, securitykeys.module_file_text(resolved))
        # A link that leads out of the system's library folders, or to something that is not a plain file.
        for target in ("/home/u/evil.so", "/tmp/x.so", "/usr/lib/../../home/u/x.so"):
            with self.assertRaises(ValueError, msg=target):
                securitykeys.check_module_path(link, lstat=lstat, stat_follow=stat_follow,
                                               realpath=lambda path, t=target: t if path == link else path)


class WebAppsTest(unittest.TestCase):
    def test_addresses_and_names(self):
        self.assertEqual(webapps.check_url("teams.microsoft.com"), "https://teams.microsoft.com/")
        self.assertEqual(webapps.check_url("https://Outlook.Office.com/mail/?x=1"),
                         "https://outlook.office.com/mail/?x=1")
        for bad in ("http://example.com", "https://user:pw@example.com", "https://192.168.1.1/", "https://localhost/",
                    'https://example.com/"$(reboot)', "https://example.com/a b", "https://exa`mple.com",
                    "ftp://example.com", "https://example.com:8443/", "", "https://" + "a" * 600 + ".com",
                    "https://ex\\ample.com", "javascript:alert(1)"):
            with self.assertRaises(ValueError, msg=bad):
                webapps.check_url(bad)
        self.assertEqual(webapps.check_name("  Zoho   Mail "), "Zoho Mail")
        self.assertEqual(webapps.check_name("x\ny"), "x y")
        for bad in ("", "a" * 61, "a=b", "[Desktop]"):
            with self.assertRaises(ValueError, msg=bad):
                webapps.check_name(bad)
        self.assertEqual(webapps.make_id("Zoho Mail"), "zoho-mail")
        self.assertEqual(webapps.make_id("Zoho Mail", ["zoho-mail"]), "zoho-mail-2")
        self.assertEqual(webapps.make_id("!!!"), "web-app")

    def test_entry(self):
        text = webapps.desktop_entry("outlook", "Outlook (web)", "https://outlook.office.com/mail/",
                                     "/home/alice/.local/share/boswas/web-apps/outlook")
        self.assertIn('Exec=/usr/bin/chromium "--app=https://outlook.office.com/mail/" '
                      '"--user-data-dir=/home/alice/.local/share/boswas/web-apps/outlook" '
                      '"--class=com.boswas.WebApp.outlook" --no-first-run --no-default-browser-check', text)
        self.assertIn("StartupWMClass=chrome-outlook.office.com__mail_-Default", text)
        self.assertIn("Icon=boswas-web-app", text)
        app = webapps.parse_entry("outlook", text)
        self.assertEqual((app.name, app.url, app.entry), ("Outlook (web)", "https://outlook.office.com/mail/",
                                                          "com.boswas.WebApp.outlook.desktop"))
        self.assertIsNone(webapps.parse_entry("outlook", text.replace("X-Boswas-WebApp=true", "")))
        percent = webapps.exec_line("a", "https://example.com/a%20b", "/h/p")
        self.assertIn('"--app=https://example.com/a%%20b"', percent)
        with self.assertRaises(ValueError):
            webapps.exec_line("a", "https://example.com/", '/h/"p')
        self.assertEqual(webapps.id_of_entry("com.boswas.WebApp.zoho-mail.desktop"), "zoho-mail")
        self.assertEqual(webapps.id_of_entry("com.boswas.WebApp.../x.desktop"), "")
        self.assertEqual(webapps.window_class("https://web.example.com/"), "chrome-web.example.com__-Default")


class UserFilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.environ = {"HOME": str(self.home)}

    def test_web_apps(self):
        app = userfiles.install_web_app(self.environ, "zoho-mail", "Zoho Mail", "mail.zoho.com")
        entry = self.home / ".local/share/applications/com.boswas.WebApp.zoho-mail.desktop"
        profile = self.home / ".local/share/boswas/web-apps/zoho-mail"
        self.assertEqual(app.url, "https://mail.zoho.com/")
        self.assertEqual(stat.S_IMODE(entry.stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(profile.stat().st_mode), 0o700)
        (profile / "Default").mkdir()
        (profile / "Default" / "Cookies").write_text("x")
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "keep").write_text("keep")
        (profile / "link").symlink_to(outside)
        self.assertEqual([a.id for a in userfiles.list_web_apps(self.environ)], ["zoho-mail"])
        with self.assertRaises(userfiles.UserFileError):
            userfiles.install_web_app(self.environ, "zoho-mail", "Zoho Mail", "mail.zoho.com")
        (self.home / ".local/share/applications/com.boswas.WebApp.other.desktop").write_text("[Desktop Entry]\n")
        self.assertEqual(len(userfiles.list_web_apps(self.environ)), 1, "only entries Control Center wrote")
        userfiles.remove_web_app(self.environ, "zoho-mail")
        self.assertFalse(entry.exists())
        self.assertFalse(profile.exists())
        self.assertTrue((outside / "keep").exists(), "a link inside the profile is not followed")
        with self.assertRaises(userfiles.UserFileError):
            userfiles.remove_web_app(self.environ, "../x")
        with self.assertRaises(userfiles.UserFileError):
            userfiles.install_web_app(self.environ, "x", "X", "http://example.com")

    def test_web_apps_refuse_a_linked_folder(self):
        target = Path(self.tmp.name) / "elsewhere"
        target.mkdir()
        (self.home / ".local/share").mkdir(parents=True)
        (self.home / ".local/share/applications").symlink_to(target)
        with self.assertRaises(userfiles.UserFileError):
            userfiles.install_web_app(self.environ, "a", "A", "https://a.example.com/")
        self.assertEqual(os.listdir(target), [])

    def test_pkcs11_modules(self):
        library = next((p for p in ("/usr/lib/x86_64-linux-gnu/libc.so.6", "/usr/lib64/libc.so.6",
                                    "/usr/lib/libc.so.6") if os.path.exists(p) and os.stat(p).st_uid == 0), None)
        if library is None:
            self.skipTest("no root-owned library below /usr/lib to register")
        name = userfiles.register_pkcs11_module(self.environ, library)
        self.assertEqual(name, "libc")
        module = self.home / ".config/pkcs11/modules/libc.module"
        self.assertIn(f"module: {library}", module.read_text())
        self.assertEqual(userfiles.list_pkcs11_modules(self.environ), [("libc", library)])
        with self.assertRaises(userfiles.UserFileError):
            userfiles.register_pkcs11_module(self.environ, library)
        (self.home / ".config/pkcs11/modules/system.module").write_text("module: x.so\n")
        with self.assertRaises(userfiles.UserFileError):
            userfiles.unregister_pkcs11_module(self.environ, "system")
        userfiles.unregister_pkcs11_module(self.environ, "libc")
        self.assertFalse(module.exists())
        with self.assertRaises(userfiles.UserFileError):
            userfiles.register_pkcs11_module(self.environ, str(self.home / "evil.so"))


@unittest.skipUnless(os.environ.get("BOSWAS_TEST_CUPS_SERVER") and os.path.exists(E["lpstat"]),
                     "set BOSWAS_TEST_CUPS_SERVER to the socket of a test cupsd")
class RealCupsTest(unittest.TestCase):
    """The reading code against a real scheduler (printers added by the test's setup with lpadmin)."""

    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        environ = dict(os.environ, HOME=self.home.name, CUPS_SERVER=os.environ["BOSWAS_TEST_CUPS_SERVER"])
        self.runner = commands.CommandRunner(environ)

    def run_ok(self, command):
        result = self.runner.run(command, 60)
        self.assertEqual(result.code, 0, result.stderr)
        return result.stdout

    def test_read_print_queue_and_default(self):
        destinations = printing.parse_destinations(self.run_ok(commands.argv("lpstat", "-l", "-e")))
        added = [d for d in destinations if d.added]
        self.assertTrue(added, "the test cupsd has a printer")
        name = added[0].name
        drivers = printing.parse_drivers(self.run_ok(commands.argv("lpinfo", "-m")))
        self.assertIn("drv:///sample.drv/zebra.ppd", [d.name for d in drivers], "CUPS's own Zebra ZPL driver")
        self.run_ok(commands.lp_test_page_argv(name))
        jobs = printing.parse_queue(self.run_ok(commands.lpq_argv(name)), name)
        self.assertIsInstance(jobs, list)
        self.run_ok(commands.lpoptions_default_argv(name))
        self.assertIn(f"Default {name}", (Path(self.home.name) / ".cups/lpoptions").read_text())


if __name__ == "__main__":
    unittest.main()
