"""Boswas Store (storefront.py, ui/store_window.py): its collections, the AI agents' set-up, downloads.

Run: QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures as fx  # noqa: E402

from boswas_control_center import storefront  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "packages" / "boswas-sysops"))

try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    QT = True
except ImportError:
    QT = False


class Collections(unittest.TestCase):
    def test_every_item_is_well_formed_and_unique(self):
        ids = [item.id for c in storefront.COLLECTIONS for item in c.items]
        self.assertEqual(len(ids), len(set(ids)), "an item is in one collection")
        self.assertEqual([c.key for c in storefront.COLLECTIONS], ["ai", "developer", "security", "students",
                                                                    "everyday"])
        for item in storefront.ITEMS.values():
            with self.subTest(item=item.id):
                self.assertTrue(item.name and item.description)
                if item.kind == storefront.DEBIAN:
                    self.assertRegex(item.package, storefront.PACKAGE_RE)
                    self.assertFalse(item.command)
                else:
                    self.assertEqual(item.kind, storefront.AGENT)
                    self.assertEqual(item.command[:2], ("bash", "-lc"))
                    self.assertTrue(item.connect or item.connect_note, "says how to connect it to Boswas OS")

    def test_the_debian_packages_are_allowed_by_the_privileged_helper(self):
        from boswas_sysops import policy
        for item in storefront.ITEMS.values():
            if item.kind == storefront.DEBIAN:
                self.assertFalse(policy.excluded(item.package), item.package)

    def test_the_debian_packages_are_in_debian_13(self):
        # Checked against Debian 13's index (dists/trixie/main/binary-amd64/Packages) when the collections were
        # written; a name that is not in Debian fails here when the index is available.
        index = os.environ.get("BOSWAS_DEBIAN_PACKAGES")
        if not index:
            self.skipTest("set BOSWAS_DEBIAN_PACKAGES to a file of Debian 13 package names, one per line")
        names = set(Path(index).read_text(encoding="utf-8").split())
        missing = [i.package for i in storefront.ITEMS.values() if i.kind == storefront.DEBIAN and i.package not in names]
        self.assertEqual(missing, [])

    def test_agents_install_as_the_person_in_a_terminal_and_never_as_root(self):
        import subprocess
        for item in storefront.ITEMS.values():
            if item.kind != storefront.AGENT:
                continue
            words = storefront.terminal_words(item)
            self.assertEqual(words[:3], ["--", "bash", "-lc"])
            for word in ("sudo", "pkexec", "su -", "/usr/lib/node_modules"):
                self.assertNotIn(word, words[3])
            self.assertIn(item.command[-1], words[3], "the person sees the command that runs")
            self.assertIn("read -r -p", words[3], "the window stays open to read the result")
            scripts = [words[3]] + ([storefront.connect_words(item)[3]] if item.connect else [])
            for script in scripts:
                checked = subprocess.run(["bash", "-n", "-c", script], capture_output=True, text=True)
                self.assertEqual(checked.returncode, 0, checked.stderr)
        npm = [i for i in storefront.ITEMS.values() if "npm install" in " ".join(i.command)]
        self.assertTrue(npm)
        for item in npm:
            self.assertIn('--prefix "$HOME/.local"', item.command[-1], "into the home folder, never system-wide")
        self.assertIn("claude mcp add boswas -- boswas mcp", storefront.connect_words(storefront.ITEMS["claude-code"])[3])
        with self.assertRaises(ValueError):
            storefront.terminal_words(storefront.ITEMS["git"])
        with self.assertRaises(ValueError):
            storefront.connect_words(storefront.ITEMS["codex"])

    def test_search_and_download_names(self):
        self.assertEqual(storefront.search_url(""), "https://duckduckgo.com/")
        self.assertEqual(storefront.search_url("  vs   code  "), "https://duckduckgo.com/?q=vs+code")
        self.assertEqual(storefront.safe_download_name("../../.bashrc"), "bashrc")
        self.assertEqual(storefront.safe_download_name("a\x00b/c.deb"), "c.deb")
        self.assertEqual(storefront.safe_download_name("..."), "download")
        self.assertEqual(storefront.downloads_dir({"HOME": "/home/asha"}), "/home/asha/Downloads/Boswas Store")


@unittest.skipUnless(QT, "PySide6 is not installed")
class StoreWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        fx.use_fake_bridge()

    def setUp(self):
        from boswas_control_center.ui import store_window as sw
        from boswas_control_center import commands
        self.sw = sw
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rig = fx.Rig(Path(self.tmp.name))
        self.addCleanup(fx.use_rig_for_settings(self.rig))
        self.E = commands.EXECUTABLES
        self.rig.commands.outputs[(self.E["boswas"], "agents")] = fx.completed(
            "Read: AI agents may look at this device's state (status, hardware, applications); nothing is started "
            "or changed.\n")
        self.rig.commands.outputs[(self.E["boswas"], "agents", "interact")] = fx.completed(
            "Interact: AI agents may look at this device's state, start applications and open Settings; nothing "
            "changes the system.\n")
        self.rig.commands.outputs[(self.E["boswas"], "agents", "admin")] = fx.completed(
            "Admin: AI agents may also ask to change the system.\n")
        self.questions = []
        self.window = sw.StoreWindow(self.rig.backend, environ=self.rig.environ)
        self.window.ask = lambda title, text, confirm: self.questions.append((title, text, confirm)) or True
        self.settle()

    def settle(self):
        from boswas_fluent.worker import shared_worker
        for _ in range(4):
            self.window.runner.wait(15)
            shared_worker().wait(15)
            QCoreApplication.processEvents()

    def tearDown(self):
        self.window.jobs.current = None
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.processEvents()

    def test_an_application_of_its_own(self):
        self.assertEqual(self.sw.APP_ID, "com.boswas.SoftwareCenter")
        self.assertNotEqual(self.sw.APP_ID, "com.boswas.ControlCenter")
        self.assertEqual(self.window.windowTitle().split(" — ")[-1] if " — " in self.window.windowTitle()
                         else self.window.windowTitle(), "Boswas Store")
        for key in self.sw.PLACES:
            self.window.show_page(key)
            self.assertIs(self.window.page(key), self.window.page(key))
        # Settings stay in Control Center.
        self.window.show_page("updates")
        self.settle()
        self.assertEqual(self.rig.commands.started[-1], [self.E["boswas-control-center"], "--page", "updates"])

    def test_discover_installs_from_debian_and_agents_in_the_terminal(self):
        page = self.window.page("discover")
        self.assertEqual(set(page.sections), {c.key for c in storefront.COLLECTIONS})
        self.assertIn([self.E["boswas"], "agents"], self.rig.commands.ran)
        self.assertTrue(page.access_buttons["read"].isChecked())
        started = []
        self.window.jobs.start = lambda spec, on_done=None: started.append(spec) or True
        page.install(storefront.ITEMS["nmap"])
        self.assertEqual(started[0].words, ("apt-install", "nmap"))
        self.assertIn("Debian's signed repositories", self.questions[-1][1])
        page.install(storefront.ITEMS["claude-code"])
        terminal = self.rig.commands.started[-1]
        self.assertEqual(terminal[:4], [self.E["boswas-terminal"], "--", "bash", "-lc"])
        self.assertIn("https://claude.ai/install.sh", terminal[4])
        page.set_access("admin")
        self.settle()
        self.assertEqual(self.rig.commands.ran[-1], [self.E["boswas"], "agents", "admin"])
        self.assertTrue(page.access_buttons["admin"].isChecked())
        page.filter("wire shark")
        self.assertFalse(page.rows["nmap"][0].isVisibleTo(page))

    def test_discover_offers_the_four_levels(self):
        page = self.window.page("discover")
        self.assertEqual(list(page.access_buttons), ["off", "read", "interact", "admin"])
        # Opening something is not reading: Read no longer says it, Interact does.
        self.assertNotIn("open", page.access_buttons["read"].toolTip())
        self.assertNotIn("log", page.access_buttons["read"].toolTip())
        self.assertIn("open Settings", page.access_buttons["interact"].toolTip())
        page.set_access("interact")
        self.settle()
        self.assertEqual(self.rig.commands.ran[-1], [self.E["boswas"], "agents", "interact"])
        self.assertEqual([level for level, button in page.access_buttons.items() if button.isChecked()], ["interact"])
        self.assertTrue(page.access_label.text().startswith("Interact:"))

    def test_connecting_claude_code_runs_its_own_command_in_the_terminal(self):
        page = self.window.page("discover")
        page.connect_agent(storefront.ITEMS["claude-code"])
        terminal = self.rig.commands.started[-1]
        self.assertEqual(terminal[0], self.E["boswas-terminal"])
        self.assertIn("claude mcp add boswas -- boswas mcp", terminal[4])

    def test_a_download_can_be_deleted_only_in_its_folder(self):
        from boswas_control_center import userfiles
        folder = Path(userfiles.store_downloads(self.rig.environ))
        (folder / "old.AppImage").write_bytes(b"x")
        userfiles.remove_store_download(self.rig.environ, str(folder / "old.AppImage"))
        self.assertFalse((folder / "old.AppImage").exists())
        outside = Path(self.rig.environ["HOME"]) / ".bashrc"
        outside.write_text("keep", encoding="utf-8")
        with self.assertRaises(userfiles.UserFileError):
            userfiles.remove_store_download(self.rig.environ, str(outside))
        (folder / "link").symlink_to(outside)
        with self.assertRaises(userfiles.UserFileError):
            userfiles.remove_store_download(self.rig.environ, str(folder / "link"))
        self.assertTrue(outside.exists())

    def test_a_download_is_installed_with_the_matching_tool(self):
        folder = Path(storefront.downloads_dir(self.rig.environ))
        folder.mkdir(parents=True)
        (folder / "tool.deb").write_bytes(b"!<arch>\n")
        downloads = self.window.page("downloads")
        downloads.refresh()
        self.assertEqual(downloads.list.count(), 1)
        opened = []
        apps = self.window.page("applications")
        apps.file_tab.open_file = opened.append
        downloads.install()
        self.assertEqual(opened, [str(folder / "tool.deb")])
        self.assertIs(apps.tabs.currentWidget(), apps.file_tab)

    def test_without_webengine_the_web_page_says_so(self):
        web = self.window.page("web")
        if self.sw.WEBENGINE:
            self.skipTest("Qt WebEngine is installed here")
        self.assertIsNone(web.view)
        self.assertFalse(web.address.isEnabled())


@unittest.skipUnless(QT, "PySide6 is not installed")
class AgentsSettingsTest(unittest.TestCase):
    """Control Center > Privacy & security > AI agents."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from boswas_control_center import commands
        from boswas_control_center.ui.settings import agents
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rig = fx.Rig(Path(self.tmp.name))
        self.addCleanup(fx.use_rig_for_settings(self.rig))
        self.E = commands.EXECUTABLES
        self.rig.commands.outputs[(self.E["boswas"], "agents")] = fx.completed("Off: AI agents get nothing from this "
                                                                               "device.\n")
        self.rig.commands.outputs[(self.E["boswas"], "agents", "read")] = fx.completed("Read: ...\n")
        self.rig.commands.outputs[(self.E["boswas"], "agents", "interact")] = fx.completed("Interact: ...\n")
        self.rig.commands.outputs[(self.E["boswas"], "agents", "off")] = fx.completed("Off: ...\n")
        self.logs_asked = (self.E["boswas"], "--json", "agents", "logs")
        self.rig.commands.outputs[self.logs_asked] = fx.completed(self.logs_answer(False))
        self.rig.commands.outputs[(self.E["boswas"], "agents", "logs", "on")] = fx.completed("Your log is given ...\n")
        self.rig.commands.outputs[(self.E["boswas"], "agents", "logs", "off")] = fx.completed("Your log is not ...\n")
        self.calls = Path(self.tmp.name) / "agent-calls.jsonl"
        self.section = agents.AgentsSection(calls_path=str(self.calls))
        self.addCleanup(self.section.deleteLater)

    def settle(self):
        from boswas_fluent.worker import shared_worker
        for _ in range(6):
            shared_worker().wait(20)
            QCoreApplication.processEvents()

    @staticmethod
    def logs_answer(allowed: bool, level: str = "off") -> str:
        """What `boswas --json agents logs` prints: "logs" is the person's choice as stored, "access" what holds
        now (there the log is not given while agents are off)."""
        import json
        return json.dumps({"schema": "boswas-cli/1", "command": "agents", "generated_at": "2026-12-29T10:00:00Z",
                           "logs": allowed, "access": {"level": level, "chosen": level, "allowed_by_policy": "admin",
                                                       "root_commands": False,
                                                       "logs": allowed and level != "off"}}) + "\n"

    def log_changes(self) -> list[list[str]]:
        """The `boswas agents logs on|off` that ran (reading what was allowed is not one)."""
        return [c for c in self.rig.commands.ran if c[:3] == [self.E["boswas"], "agents", "logs"]]

    def test_the_level_is_shown_and_chosen_as_the_person(self):
        from boswas_control_center.ui import settings
        self.assertIn(type(self.section), settings.sections_for("ai-agents"))
        self.section.activate()
        self.settle()
        self.assertEqual(self.section.level.currentData(), "off")
        self.section.level.setCurrentIndex(self.section.level.findData("read"))
        self.section._level_chosen(self.section.level.currentIndex())
        self.settle()
        self.assertIn([self.E["boswas"], "agents", "read"], self.rig.commands.ran)
        self.assertFalse(any(c[0] == self.E["pkexec"] for c in self.rig.commands.ran), "never as root")
        self.section.open_store()
        self.assertEqual(self.rig.commands.started[-1], [self.E["boswas-store"], "--page", "discover"])
        self.section.deactivate()

    def test_interact_is_offered_between_read_and_admin(self):
        levels = [self.section.level.itemData(i) for i in range(self.section.level.count())]
        self.assertEqual(levels, ["off", "read", "interact", "admin"])
        self.section.activate()
        self.settle()
        self.assertTrue(self.section.stop_card.isHidden(), "nothing to stop while agents are off")
        self.rig.commands.outputs[(self.E["boswas"], "agents")] = fx.completed(
            "Interact: AI agents may look at this device's state, start applications and open Settings; nothing "
            "changes the system.\nYour log: not given to AI agents.\n")
        self.section.level.setCurrentIndex(self.section.level.findData("interact"))
        self.section._level_chosen(self.section.level.currentIndex())
        self.settle()
        self.assertIn([self.E["boswas"], "agents", "interact"], self.rig.commands.ran)
        self.assertEqual(self.section.current, "interact")
        self.assertEqual(self.section.level.currentData(), "interact")
        self.assertTrue(self.section.access.description().startswith("Interact:"))
        self.assertFalse(self.section.stop_card.isHidden(), "the kill switch is offered at every level but off")
        self.assertFalse(any(c[0] == self.E["pkexec"] for c in self.rig.commands.ran), "never as root")
        self.section.deactivate()

    def test_why_the_level_is_not_the_one_chosen_is_said(self):
        # A choice the policy does not allow goes back to what it allows; a policy file that cannot be relied
        # on allows nothing. `boswas agents` says so in lines of their own, and the page shows them.
        self.rig.commands.outputs[(self.E["boswas"], "agents")] = fx.completed(
            "Read: AI agents may look at this device's state (status, hardware, applications); nothing is started or "
            "changed.\nUntil 2026-12-29 18:26; then off.\nYou chose interact; this device's policy allows at most "
            "read.\nThe device's policy is not followed as written: /etc/boswas/agents.conf is missing, so AI agents "
            "may read and nothing more.\nYour log: not given to AI agents (boswas agents logs preview shows what "
            "would be given; boswas agents logs on allows it).\nConnect an agent: claude mcp add boswas -- boswas "
            "mcp (Claude Code).\n")
        self.section.activate()
        self.settle()
        told = self.section.access.description()
        self.assertTrue(told.startswith("Read: AI agents may look"))
        for line in ("Until 2026-12-29 18:26; then off.", "You chose interact; this device's policy allows at most read.",
                     "The device's policy is not followed as written: /etc/boswas/agents.conf is missing"):
            self.assertIn(line, told)
        self.assertNotIn("Connect an agent", told)
        self.assertNotIn("Your log:", told, "the switch below says that")
        self.assertEqual(self.section.level.currentData(), "read", "the level that holds, not the one chosen")
        self.section.deactivate()

    def test_the_log_is_given_only_after_a_consent_of_its_own(self):
        said = self.section.logs_card.description()
        for words in ("agent's vendor", "credentials left out", "boswas agents logs preview"):
            self.assertIn(words, said)
        self.assertFalse(self.section.logs.isEnabled(), "no position is offered before it was read")
        self.section.activate()
        self.settle()
        self.assertIn(list(self.logs_asked), self.rig.commands.ran)
        self.assertTrue(self.section.logs.isEnabled())
        self.assertFalse(self.section.logs.isChecked())
        self.assertEqual(self.log_changes(), [], "showing the page allows nothing")
        self.rig.commands.outputs[self.logs_asked] = fx.completed(self.logs_answer(True))
        self.section.logs.click()
        self.settle()
        self.assertEqual(self.log_changes(), [[self.E["boswas"], "agents", "logs", "on"]])
        self.assertTrue(self.section.logs.isChecked(), "the choice is kept while agents are off")
        self.assertEqual(self.section.level.currentData(), "off", "the level is another choice")
        self.rig.commands.outputs[self.logs_asked] = fx.completed(self.logs_answer(False))
        self.section.logs.click()
        self.settle()
        self.assertEqual(self.log_changes()[1:], [[self.E["boswas"], "agents", "logs", "off"]])
        self.assertFalse(self.section.logs.isChecked())
        self.assertFalse(any(c[0] == self.E["pkexec"] for c in self.rig.commands.ran), "never as root")
        self.section.deactivate()

    def test_a_refused_change_of_the_log_is_said_and_the_switch_shows_what_holds(self):
        self.rig.commands.outputs[(self.E["boswas"], "agents", "logs", "on")] = fx.completed(
            "", 2, "boswas agents logs: on, off or preview")
        self.section.activate()
        self.settle()
        self.section.logs.click()
        self.settle()
        self.assertEqual(self.log_changes(), [[self.E["boswas"], "agents", "logs", "on"]])
        self.assertIn("on, off or preview", self.section.error.message())
        self.assertFalse(self.section.logs.isChecked())
        self.section.deactivate()

    def test_an_answer_about_the_log_that_cannot_be_relied_on_is_said(self):
        from boswas_control_center.ui.settings import agents
        self.assertIs(agents.log_given(self.logs_answer(True, "read")), True)
        self.assertIs(agents.log_given(self.logs_answer(True, "off")), True, "as stored, not as it holds now")
        self.assertIs(agents.log_given(self.logs_answer(False, "admin")), False)
        for bad in ("", "not json", "[]", "{}", '{"logs": "on"}', '{"logs": 1}', '{"logs": null}',
                    '{"access": {"logs": true}}'):
            with self.assertRaises(ValueError, msg=bad):
                agents.log_given(bad)
        # A boswas-cli from before the log had a consent of its own does not know `logs`.
        self.rig.commands.outputs[self.logs_asked] = fx.completed("", 2, "argument level: invalid choice: 'logs'")
        self.section.activate()
        self.settle()
        self.assertIn("invalid choice: 'logs'", self.section.error.message())
        self.assertFalse(self.section.logs.isEnabled(), "a switch that was not read is not offered")
        self.section.deactivate()
        self.rig.commands.outputs[self.logs_asked] = fx.completed('{"logs": "yes"}\n')
        self.section.activate()
        self.settle()
        self.assertIn("did not say whether your log is given", self.section.error.message())
        self.assertFalse(self.section.logs.isEnabled())
        self.assertEqual(self.log_changes(), [])
        self.section.deactivate()

    def test_what_agents_asked_for_is_listed_newest_first_and_they_can_be_stopped(self):
        import json
        from boswas_control_center.ui.settings import agents
        self.rig.commands.outputs[(self.E["boswas"], "agents")] = fx.completed("Admin: AI agents may also ask ...\n")
        lines = [{"at": "2026-12-09T10:00:00+00:00", "tool": "system_info", "arguments": {}, "outcome": "ok"},
                 {"at": "2026-12-09T10:01:00+00:00", "tool": "admin_operation",
                  "arguments": {"operation": "apt-install", "arguments": ["htop"]}, "outcome": "ok"},
                 {"at": "2026-12-09T10:02:00+00:00", "tool": "run_root_command",
                  "arguments": {"argv": ["rm", "-f", "/x"], "reason": "test"}, "outcome": "refused: not authorised",
                  "client": "claude-code 2.1 via claude"}]
        self.calls.write_text("not json\n" + "".join(json.dumps(c) + "\n" for c in lines), encoding="utf-8")
        self.section.activate()
        self.settle()
        shown = self.section.calls.text().splitlines()
        self.assertEqual(len(shown), 3)
        self.assertIn("As root: rm -f /x", shown[0])
        self.assertIn("refused", shown[0])
        self.assertTrue(shown[0].endswith("— refused: not authorised  (claude-code 2.1 via claude)"), shown[0])
        self.assertIn("Admin: apt-install htop", shown[1])
        self.assertTrue(shown[1].endswith("— ok"), "a record from before clients were named reads as it did")
        self.assertFalse(self.section.stop_card.isHidden(), "the kill switch is offered while agents have access")
        self.section.turn_off()
        self.settle()
        self.assertIn([self.E["boswas"], "agents", "off"], self.rig.commands.ran)
        self.assertFalse(any(c[0] == self.E["pkexec"] for c in self.rig.commands.ran), "never as root")
        self.section.deactivate()
        self.assertEqual(agents.recent_calls(str(self.calls) + ".missing"), [])
        self.assertEqual(len(agents.recent_calls(str(self.calls), limit=2)), 2)

    def test_a_row_says_who_asked_where_the_record_has_it(self):
        from boswas_control_center.ui.settings import agents
        call = {"at": "2026-12-09T10:02:00+00:00", "tool": "open_settings", "arguments": {"page": "display"},
                "outcome": "ok"}
        plain = agents.describe(call)
        self.assertTrue(plain.endswith("Opened Settings: display  — ok"), plain)
        self.assertEqual(agents.describe({**call, "client": "claude-code 2.1 via claude"}),
                         plain + "  (claude-code 2.1 via claude)")
        for nobody in ("", "  \n ", None):
            self.assertEqual(agents.describe({**call, "client": nobody}), plain)
        # The name is the agent's own word: it stays on its line, after the outcome, and is cut to size.
        forged = agents.describe({**call, "client": "x\n09 Dec 10:03  Admin: apt-install y  — ok " + "z" * 500})
        self.assertNotIn("\n", forged)
        self.assertTrue(forged.startswith(plain + "  (x 09 Dec"), forged)
        self.assertEqual(len(forged), len(plain) + len("  ()") + 120)


if __name__ == "__main__":
    unittest.main()
