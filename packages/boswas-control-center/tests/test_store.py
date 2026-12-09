"""Regression tests of the Boswas Software Center ("Boswas Store") found by running it on Debian 13.

Covers: the lists keep readable widths in a narrow window (the detail cards go below them) and stand beside
the cards in a wide one; Debian package search shows the package searched for first; the Flatpak search says
why it cannot search (no remote; no catalogue on the device, which flatpak downloads only while online)
instead of "no match"; Install from File does not keep the message about the previous file; Control Center's
own entries are not listed as applications to open.

Run: QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests
"""

from __future__ import annotations

import configparser
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures as fx  # noqa: E402

from boswas_control_center import software  # noqa: E402
from boswas_control_center import viewmodel as vm  # noqa: E402

try:
    import PySide6  # noqa: F401
    PYSIDE = True
except ImportError:
    PYSIDE = False

if PYSIDE:
    from boswas_control_center.commands import EXECUTABLES as E
    from test_functional_ui import FunctionalCase, pump
else:                                      # the widget tests skip themselves; the class must still exist
    FunctionalCase = unittest.TestCase

DATA = Path(__file__).resolve().parents[1] / "data"


class SearchRankTest(unittest.TestCase):
    """apt-cache prints its matches in no useful order; the package searched for must come first."""

    @staticmethod
    def apt_lines(names):
        return "".join(f"{name} - summary of {name}\n" for name in names)

    def test_exact_name_first_even_after_the_limit(self):
        names = [f"lib{i:03d}-vlc-plugin" for i in range(80)] + ["python3-vlc", "vlc-bin", "vlc"]
        hits = software.parse_apt_search(self.apt_lines(names), term="vlc")
        self.assertEqual(len(hits), software.SEARCH_LIMIT)
        self.assertEqual([name for name, _summary in hits[:3]], ["vlc", "vlc-bin", "python3-vlc"])

    def test_order_by_kind_then_length(self):
        names = ["gimp-help-en", "libgimp3.0-0t64", "gimp", "gimp-data", "xgimp"]
        self.assertEqual([h[0] for h in software.parse_apt_search(self.apt_lines(names), term="gimp")],
                         ["gimp", "gimp-data", "gimp-help-en", "xgimp", "libgimp3.0-0t64"])

    def test_words_and_duplicates(self):
        text = self.apt_lines(["python3-foo", "python3", "python3", "foo-python3"])
        self.assertEqual([h[0] for h in software.parse_apt_search(text, term="python3 foo")],
                         ["python3", "python3-foo", "foo-python3"])
        self.assertEqual([h[0] for h in software.parse_apt_search("bogus name - x\n", term="x")], [])

    def test_without_a_term_the_lines_keep_a_stable_order(self):
        self.assertEqual([h[0] for h in software.parse_apt_search(self.apt_lines(["b", "aa", "a"]))],
                         ["a", "b", "aa"])


class DescriptionTest(unittest.TestCase):
    """apt-cache show wraps descriptions at about 72 characters; the card showed every one of those breaks."""

    SHOW = ("Package: vlc\nVersion: 3.0.24\nDescription: multimedia player and streamer\n"
            " VLC is the VideoLAN project's media player.\n It plays MPEG, MPEG-2, MPEG-4,\n DivX and more.\n .\n"
            " Features:\n   - streaming\n   - transcoding\n .\n VLC can also be used as a server.\n")

    def test_wrapped_lines_are_joined_and_paragraphs_kept(self):
        text = software.parse_apt_show(self.SHOW)["Description"]
        self.assertEqual(text, "VLC is the VideoLAN project's media player. It plays MPEG, MPEG-2, MPEG-4, DivX and "
                               "more.\n\nFeatures:\n- streaming\n- transcoding\n\nVLC can also be used as a server.")
        self.assertEqual(software.parse_apt_show(self.SHOW)["Summary"], "multimedia player and streamer")

    def test_controls_are_removed(self):
        text = software.parse_apt_show("Package: x\nDescription: s\n evil\x1b[31m text\n")["Description"]
        self.assertEqual(text, "evil text")


class OwnEntriesTest(unittest.TestCase):
    def test_every_entry_that_opens_control_center_is_own(self):
        for path in DATA.glob("*.desktop"):
            parser = configparser.ConfigParser(interpolation=None)
            parser.read(path, encoding="utf-8")
            if parser.get("Desktop Entry", "Exec", fallback="").split()[:1] == ["boswas-control-center"]:
                self.assertIn(path.stem, vm.OWN_DESKTOP_IDS, f"{path.name} opens Control Center")

    def test_device_encryption_is_not_an_application_of_the_software_center(self):
        entries = [vm.DesktopEntry("com.boswas.DeviceEncryption", "/usr/share/applications/x.desktop",
                                   "Device encryption"),
                   vm.DesktopEntry("com.boswas.Files", "/usr/share/applications/y.desktop", "Files")]
        groups = vm.application_groups(entries, [])
        self.assertEqual([item.name for item in groups[vm.BOSWAS]], ["Files"])


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class NarrowWindowTest(FunctionalCase):
    """The coordinator's picture: in an 800-pixel window the lists were about 100 pixels wide ("F…")."""

    def sized(self, width: int):
        window = self.window()
        page = self.show(window, "applications")
        window.resize(width, 760)
        window.show()
        pump(lambda: False, 0.3)
        return window, page

    def test_narrow_window_puts_the_cards_below_and_the_lists_stay_wide(self):
        for width in (800, 900, 1000):
            window, page = self.sized(width)
            page.show_tab("installed")
            pump(lambda: False, 0.2)
            self.assertGreaterEqual(page.list.width(), 300, f"installed list at {width}")
            self.assertGreaterEqual(page.detail.geometry().top(), page.list.parentWidget().geometry().bottom())
            page.show_tab("linux")
            pump(lambda: False, 0.2)
            tab = page.linux_tab
            self.assertGreaterEqual(tab.results.width(), 300, f"package results at {width}")
            self.assertGreaterEqual(tab.detail.geometry().top(), tab.results.geometry().bottom())
            window.hide()

    def test_cards_stand_beside_the_lists_when_both_fit(self):
        # The offscreen screen is 800 pixels wide, so a window cannot be made wider here: the split itself is.
        from PySide6.QtWidgets import QListWidget, QWidget

        from boswas_control_center.ui.listdetail import ListDetail
        view, card = QListWidget(), QWidget()
        split = ListDetail(view, card, 300)
        self.addCleanup(split.deleteLater)
        self.assertEqual(split.threshold(), ListDetail.LIST_MIN + ListDetail.SPACING + 300)
        split.resize(780, 400)
        split.show()
        pump(lambda: False, 0.2)
        self.assertFalse(split.stacked)
        self.assertEqual(card.width(), 300)
        self.assertGreaterEqual(view.width(), ListDetail.LIST_MIN)
        self.assertGreater(card.geometry().left(), view.geometry().right())
        split.resize(600, 600)
        pump(lambda: False, 0.2)
        self.assertTrue(split.stacked)
        self.assertEqual(card.width(), view.width())
        self.assertGreater(card.geometry().top(), view.geometry().bottom())
        split.resize(780, 400)
        pump(lambda: False, 0.2)
        self.assertFalse(split.stacked)
        self.assertEqual(card.width(), 300)

    def test_the_pages_use_the_split(self):
        window, page = self.sized(1400)
        for tab, split, detail in (("installed", page.split, page.detail),
                                   ("linux", page.linux_tab.split, page.linux_tab.detail)):
            page.show_tab(tab)
            pump(lambda: False, 0.2)
            self.assertIs(split.detail, detail)
            self.assertEqual(split.stacked, split.width() < split.threshold())


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class FlatpakSearchTest(FunctionalCase):
    SEARCH = (E["flatpak"], "search", "--columns=application,name,description,version,remotes", "gimp") \
        if PYSIDE else ()

    def flatpak_tab(self):
        window = self.window()
        page = self.show(window, "applications")
        page.show_tab("flatpak")
        self.settle(window)
        return window, page.flatpak_tab

    def test_enter_without_a_remote_says_so_and_runs_nothing(self):
        self.cmd.outputs[(E["flatpak"], "remotes", "--system", "--columns=name,url,options")] = fx.completed("")
        window, tab = self.flatpak_tab()
        self.assertFalse(tab.search_button.isEnabled())
        tab.search.setText("gimp")
        tab.search.returnPressed.emit()
        self.settle(window)
        self.assertNotIn(list(self.SEARCH), self.cmd.ran)
        self.assertIn("No Flatpak remote is enabled", tab.message.text.text())

    def test_no_match_without_a_catalogue_says_why(self):
        self.cmd.outputs[self.SEARCH] = fx.completed("No matches found\n")
        window, tab = self.flatpak_tab()
        tab.search.setText("gimp")
        tab.search_button.click()
        self.settle(window)
        self.assertIn("is not on this device yet", tab.message.text.text())
        self.assertIn("flathub", tab.message.text.text())
        self.assertEqual(tab.found.count(), 0)

    def test_no_match_with_a_catalogue_is_no_match(self):
        catalogue = Path(self.rig.root) / "var/lib/flatpak/appstream/flathub/x86_64/active/appstream.xml.gz"
        catalogue.parent.mkdir(parents=True)
        catalogue.write_bytes(b"\x1f\x8b")
        self.cmd.outputs[self.SEARCH] = fx.completed("No matches found\n")
        window, tab = self.flatpak_tab()
        tab.search.setText("gimp")
        tab.search_button.click()
        self.settle(window)
        self.assertEqual(tab.message.text.text(), "No Flatpak application matches.")

    def test_results_are_shown(self):
        window, tab = self.flatpak_tab()
        tab.search.setText("vlc")
        tab.search_button.click()
        self.settle(window)
        self.assertEqual(tab.found.count(), 1)
        self.assertTrue(tab.message.isHidden())


class AuthorizationTest(unittest.TestCase):
    """pkexec did not start the helper: the page says why instead of "cancelled or denied"."""

    @staticmethod
    def outcome(line: str, code: int):
        from boswas_control_center import jobs
        state = jobs.JobState()
        state.feed(jobs.parse_line(line))
        return jobs.outcome(state, code)

    def test_reasons(self):
        cases = (("Error executing command as another user: No authentication agent found.", 127,
                  "authentication agent is not running"),
                 ("Error getting authority: Error initializing authority: Could not connect: No such file or "
                  "directory", 127, "polkit"),
                 ("Error executing command as another user: Not authorized", 127, "not allowed to do this"),
                 ("Error executing command as another user: Request dismissed", 126, "cancelled"))
        for line, code, words in cases:
            outcome = self.outcome(line, code)
            self.assertTrue(outcome.auth_denied, line)
            self.assertIn(words, outcome.message, line)
            self.assertIn("Nothing was changed", outcome.message)


class FailureTextTest(unittest.TestCase):
    """Seen on Debian 13 with no network: "A download failed. Check the network connection and try again. A
    download failed. Check the network connection, then try again." and APT's progress lines as details."""

    APT_TAIL = ("Reading package lists...\nBuilding dependency tree...\nIgn:1 http://deb.debian.org/debian trixie/main "
                "amd64 libgpm2 amd64 1.20.7-11+b2\nIgn:3 http://deb.debian.org/debian trixie/main amd64 sl amd64 "
                "5.02-1+b1\nErr:3 http://deb.debian.org/debian trixie/main amd64 sl amd64 5.02-1+b1\n  Could not "
                "connect to 127.0.0.1:3142 (127.0.0.1). - connect (111: Connection refused)\nE: Failed to fetch "
                "http://deb.debian.org/debian/pool/main/s/sl/sl_5.02-1%2bb1_amd64.deb  Could not connect")

    @staticmethod
    def outcome(code: str, message: str, detail: str = ""):
        from boswas_control_center import jobs
        state = jobs.JobState()
        for line in fx.sysops_lines("apt-install", ok=False, code=code, message=message,
                                    data={"detail": detail} if detail else None):
            state.feed(jobs.parse_line(line))
        return jobs.outcome(state, 5)

    def test_the_helpers_advice_is_not_repeated(self):
        for code, message in (("NETWORK", "A download failed. Check the network connection and try again."),
                              ("LOCKED", "Another package manager is running (apt 812). Wait until it has "
                                         "finished, then try again."),
                              ("DISK_SPACE", "There is not enough free disk space for this change. Free up space "
                                             "and try again.")):
            self.assertEqual(self.outcome(code, message).message, message, code)

    def test_a_message_without_advice_gets_it(self):
        from boswas_control_center import jobs
        self.assertEqual(self.outcome("NETWORK", "No network.").message, f"No network. {jobs.CODE_HINTS['NETWORK']}")

    def test_details_leave_out_apt_progress(self):
        detail = self.outcome("NETWORK", "A download failed.", self.APT_TAIL).detail
        self.assertNotIn("Ign:", detail)
        self.assertNotIn("Reading package lists", detail)
        self.assertIn("Err:3", detail)
        self.assertIn("E: Failed to fetch", detail)


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class AdministratorToolTest(FunctionalCase):
    def test_without_pkexec_install_says_so_before_it_is_clicked(self):
        self.cmd.installed.discard(E["pkexec"])
        window = self.window()
        page = self.show(window, "applications")
        tab = page.linux_tab
        page.show_tab("linux")
        tab.search.setText("vlc")
        tab.search_button.click()
        self.settle(window)
        tab.results.setCurrentRow(0)
        self.settle(window)
        self.assertFalse(tab.install_button.isEnabled())
        self.assertIn("pkexec", tab.install_button.toolTip())


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class InstallFromFileTest(FunctionalCase):
    def test_a_new_file_clears_what_was_said_about_the_previous_one(self):
        window = self.window()
        page = self.show(window, "applications")
        tab = page.file_tab
        text = Path(self.tmp.name) / "notes.txt"
        text.write_text("hello")
        tab.open_file(str(text))
        self.assertTrue(tab.message.isVisibleTo(tab))
        deb = Path(self.tmp.name) / "tool.deb"
        deb.write_bytes(b"!<arch>\ndebian-binary   1342943816  0     0     100644  4         `\n2.0\n")
        self.answer = False                    # the person cancels the question about the package
        tab.open_file(str(deb))
        self.settle(window)
        self.assertEqual(self.questions[-1][0], "Install a package from a file?")
        self.assertFalse(tab.message.isVisibleTo(tab))


if __name__ == "__main__":
    unittest.main()
