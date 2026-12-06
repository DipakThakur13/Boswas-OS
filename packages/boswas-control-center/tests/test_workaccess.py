"""Accounts > Access work or school: reading the domain, the validators, the commands, and the page in a window.

The realm output below is what realm 0.17 printed for a Samba AD domain in
the development container. The page runs on the fakes of cc_fixtures: the
tests check what is shown, that opening the page runs nothing privileged,
the exact boswas-sysops operations of Connect, Check, Apply and Disconnect,
and that the password reaches the helper only as the secret of realm-join
(its standard input), never a command line or the page.

Pictures for people to look at: BOSWAS_TEST_SHOTS=DIR [BOSWAS_TEST_SCHEME=light].
Run: QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests -p test_workaccess.py
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures as fx  # noqa: E402

from boswas_control_center import commands, jobs  # noqa: E402
from boswas_control_center import workaccess as wa  # noqa: E402
from boswas_control_center.commands import EXECUTABLES as E  # noqa: E402

LIST_JOINED = """boswas.test
  type: kerberos
  realm-name: BOSWAS.TEST
  domain-name: boswas.test
  configured: kerberos-member
  server-software: active-directory
  client-software: sssd
  required-package: sssd-tools
  required-package: sssd
  required-package: libnss-sss
  required-package: libpam-sss
  required-package: adcli
  required-package: samba-common-bin
  login-formats: %U@boswas.test
  login-policy: allow-realm-logins
"""
LIST_LISTED = LIST_JOINED.replace("login-policy: allow-realm-logins",
                                  "login-policy: allow-permitted-logins\n  permitted-logins: bob@boswas.test\n"
                                  "  permitted-groups: Boswas Users")
PASSWORD = "Lab-Admin-Pass-2026!"


class ReadingTest(unittest.TestCase):
    def test_realm_list(self):
        domains = wa.parse_realms(LIST_LISTED + "\nnot-joined.test\n  type: kerberos\n  configured: no\n")
        self.assertEqual(len(domains), 2)
        joined = domains[0]
        self.assertTrue(joined.configured)
        self.assertEqual((joined.domain, joined.realm, joined.software_name), ("boswas.test", "BOSWAS.TEST",
                                                                                "Active Directory"))
        self.assertEqual(joined.login_policy, "listed")
        self.assertEqual(joined.permitted_users, ("bob@boswas.test",))
        self.assertEqual(joined.permitted_groups, ("Boswas Users",))
        self.assertFalse(domains[1].configured)
        self.assertEqual(wa.parse_realms("evil;name\n  configured: kerberos-member\n"), [], "not a domain name")
        self.assertEqual(wa.parse_realms(LIST_JOINED.replace("allow-realm-logins", "deny-any-login"))[0].login_policy,
                         "none")

    def test_domain_file_is_never_evaluated(self):
        facts = wa.parse_domain_file('# comment\nDOMAIN="boswas.test"\nJOINED="2026-12-06T13:01:41Z"\n'
                                     'EVIL="$(reboot)"\nbad line\nREALM=unquoted\n')
        self.assertEqual(facts, {"DOMAIN": "boswas.test", "JOINED": "2026-12-06T13:01:41Z", "EVIL": "$(reboot)"})
        self.assertEqual(wa.readable_time("2026-12-06T13:01:41Z"), "6 December 2026, 13:01 (UTC)")
        self.assertEqual(wa.readable_time("yesterday"), "yesterday")

    def test_read_state(self):
        rig = fx.Rig(Path(self._tmp()))
        self.assertEqual(wa.read_state(rig.commands, str(rig.root)), wa.WorkState(True))
        rig.commands.outputs[(E["realm"], "list")] = fx.completed(LIST_JOINED)
        fx.write(rig.root / "var/lib/boswas/identity/domain.conf", 'DOMAIN="boswas.test"\nJOINED="2026-12-06T13:01:41Z"\n')
        state = wa.read_state(rig.commands, str(rig.root))
        self.assertTrue(state.joined)
        self.assertEqual(state.joined_at, "2026-12-06T13:01:41Z")
        rig.commands.outputs[(E["realm"], "list")] = fx.completed("", 1, "Couldn't connect to realm service")
        self.assertIn("realm service", wa.read_state(rig.commands, str(rig.root)).problem)
        rig.commands.installed.discard(E["realm"])
        self.assertFalse(wa.read_state(rig.commands, str(rig.root)).available)

    def _tmp(self) -> str:
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return tmp.name

    def test_status_rows(self):
        status = wa.status_from({"joined": True, "domain": "boswas.test", "reachable": True, "sssd_active": True,
                                 "online": True, "cache_updated": "2026-12-06T13:04:54Z"}, "fine")
        self.assertEqual([r[0] for r in status.rows], ["ok", "ok", "note"])
        offline = wa.status_from({"joined": True, "domain": "boswas.test", "reachable": False, "sssd_active": True,
                                  "online": False}, "")
        self.assertEqual([r[1] for r in offline.rows], ["The domain does not answer",
                                                         "The sign-in service works without the network"])
        stopped = wa.status_from({"joined": True, "domain": "x.test", "reachable": True, "sssd_active": False}, "")
        self.assertIn("not running", stopped.rows[1][1])
        self.assertEqual(wa.status_from({"joined": False}, "").rows, [])


class TypingTest(unittest.TestCase):
    def test_fields(self):
        self.assertEqual(wa.domain_problem(" Corp.Example.com "), "")
        for bad in ("", "corp", "corp..example.com", "-x.example.com", "corp example.com"):
            self.assertTrue(wa.domain_problem(bad), bad)
        self.assertEqual(wa.user_problem("admin@corp.example.com"), "")
        self.assertTrue(wa.user_problem("domain admin"))
        self.assertTrue(wa.password_problem(""))
        self.assertTrue(wa.password_problem("x" * 1025))
        self.assertEqual(wa.ou_problem(""), "")
        self.assertEqual(wa.ou_problem("OU=Laptops,DC=corp,DC=example,DC=com"), "")
        self.assertTrue(wa.ou_problem("Laptops"))
        self.assertTrue(wa.computer_problem("much-too-long-name"))
        self.assertEqual(wa.split_names("alice, Bob;\nbob ,, carol"), ["alice", "Bob", "carol"])
        self.assertEqual(wa.names_problem(["alice"], ["Laptop Users"]), "")
        self.assertTrue(wa.names_problem([], []))
        self.assertIn("no spaces", wa.names_problem(["al ice"], []))

    def test_operation_words_are_what_the_helper_takes(self):
        self.assertEqual(wa.join_words("BOSWAS.test", "admin", "OU=L,DC=b,DC=t", "lap1"),
                         ("realm-join", "boswas.test", "admin", "--computer-ou=OU=L,DC=b,DC=t", "--computer-name=lap1"))
        self.assertEqual(wa.permit_words("boswas.test", "listed", ["alice"], ["Boswas Users"]),
                         ("realm-permit", "boswas.test", "listed", "user:alice", "group:Boswas Users"))
        self.assertEqual(wa.permit_words("boswas.test", "none", ["x"], []), ("realm-permit", "boswas.test", "none"))
        for words in (wa.join_words("boswas.test", "admin", "OU=L,DC=b,DC=t", "lap1"),
                      wa.permit_words("boswas.test", "listed", ["alice"], ["Boswas Users"]),
                      ("realm-discover", "boswas.test"), ("realm-status",), ("realm-leave", "boswas.test")):
            self.assertEqual(commands.sysops_argv(*words)[:3], [E["pkexec"], commands.SYSOPS, words[0]])

    def test_outcome_text_drops_the_download_hint(self):
        outcome = jobs.Outcome(False, "NETWORK", "The domain could not be reached. A download failed. Check the network "
                                                  "connection, then try again.")
        self.assertEqual(wa.outcome_text(outcome), "The domain could not be reached.")


class CommandsTest(unittest.TestCase):
    def test_realm_is_only_listed(self):
        self.assertEqual(commands.argv("realm", "list"), ["/usr/sbin/realm", "list"])
        for bad in (("realm", "join", "x.test"), ("realm", "permit", "--all"), ("realm",), ("realm", "list", "-v")):
            with self.assertRaises(ValueError, msg=bad):
                commands.argv(*bad)
        with self.assertRaises(ValueError):
            commands._check(["/usr/sbin/realm", "leave", "boswas.test"])

    def test_the_helpers_realm_operations_are_validated(self):
        for bad in (("realm-join", "boswas.test"), ("realm-join", "boswas.test", "ad min"),
                    ("realm-join", "boswas.test", "admin", "--password=x"),
                    ("realm-join", "boswas.test", "admin", "--computer-name=a", "--computer-name=b"),
                    ("realm-join", "boswas.test", "admin", "--computer-ou=nonsense"), ("realm-join", "-x", "admin"),
                    ("realm-discover",), ("realm-discover", "a.test", "b.test"), ("realm-status", "x"),
                    ("realm-leave", "boswas.test", "--remove"), ("realm-permit", "boswas.test"),
                    ("realm-permit", "boswas.test", "all", "user:x"), ("realm-permit", "boswas.test", "listed"),
                    ("realm-permit", "boswas.test", "listed", "alice"), ("realm-something", "x.test")):
            with self.assertRaises(ValueError, msg=bad):
                commands.sysops_argv(*bad)

    def test_only_realm_join_gets_a_secret(self):
        runner = commands.CommandRunner({})
        handle = commands.StreamHandle()
        for command, secret in ((commands.sysops_argv("apt-refresh"), b"pw"),
                                (commands.sysops_argv("realm-leave", "boswas.test"), b"pw"),
                                (commands.sysops_argv("realm-join", "boswas.test", "admin"), b"two\nlines"),
                                (commands.sysops_argv("realm-join", "boswas.test", "admin"), b""),
                                (commands.sysops_argv("realm-join", "boswas.test", "admin"), "text")):
            with self.assertRaises(ValueError, msg=command):
                runner.stream(command, lambda _line: None, handle, 5, secret=secret)

    def test_the_secret_is_not_part_of_the_job_description(self):
        spec = jobs.JobSpec(jobs.SYSOPS, ("realm-join", "boswas.test", "admin"), "Joining", "work", secret=PASSWORD)
        self.assertNotIn(PASSWORD, repr(spec))
        self.assertEqual(spec, jobs.JobSpec(jobs.SYSOPS, ("realm-join", "boswas.test", "admin"), "Joining", "work"))


try:
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication
    PYSIDE = True
except ImportError:
    PYSIDE = False

if PYSIDE:
    from test_pages_ui import SCHEME, SHOTS, PageCase

    from boswas_fluent import testing
else:                                        # PySide6 is not a build dependency: skip the widget tests
    PageCase = unittest.TestCase
    SHOTS = SCHEME = None


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class WorkPageTest(PageCase):
    def shot(self, window, name: str) -> None:
        if SHOTS:
            testing.set_scheme(SCHEME)
            window.resize(1100, 820)
            self.settle(window)
            testing.grab(window, Path(SHOTS) / f"work-{name}-{SCHEME}.png")

    def script(self, words, ok=True, code="OK", message="Done.", data=None):
        self.cmd.streams[tuple(commands.sysops_argv(*words))] = (
            fx.sysops_lines(words[0], ok, code, message, data, progress=(("inspect", None, False),)), 0 if ok else 1)

    def join_dialog(self, shot: str = ""):
        w = self.window("work")
        section = self.section(w, "work", "work-or-school-account")
        if shot:
            self.shot(w, shot)
        self.assertFalse(section.add_card.isHidden())
        self.assertTrue(section.account.isHidden())
        self.assertEqual(self.cmd.privileged(), [], "showing the page runs nothing privileged")
        self.assertIn([E["realm"], "list"], self.cmd.ran)
        section.connect_button.click()
        self.settle(w)
        dialog = section.dialog
        self.assertIsNotNone(dialog)
        return w, section, dialog

    @staticmethod
    def fill(dialog, domain="boswas.test", user="Administrator", password=PASSWORD, ou="", computer=""):
        dialog.domain.setText(domain)
        dialog.user.setText(user)
        dialog.password.setText(password)
        dialog.ou.setText(ou)
        dialog.computer.setText(computer)

    def test_not_connected_and_connect(self):
        w, section, dialog = self.join_dialog("not-connected")
        self.fill(dialog, domain="not a domain")
        dialog.primary_button.click()
        self.assertIn("DNS name", dialog.problem.message())
        self.assertEqual(self.cmd.streamed, [])
        self.fill(dialog, computer="lap1", ou="OU=Laptops,DC=boswas,DC=test")
        self.assertTrue(dialog.problem.isHidden(), "a corrected field takes the old complaint away")
        self.shot(w, "connect-dialog")
        self.script(("realm-discover", "boswas.test"), message="Found the Active Directory domain boswas.test.",
                    data={"supported": True, "missing_packages": [], "server_software": "active-directory"})
        join = ("realm-join", "boswas.test", "Administrator", "--computer-ou=OU=Laptops,DC=boswas,DC=test",
                "--computer-name=lap1")
        self.script(join, message="This device joined boswas.test. People with an account there can now sign in to "
                                  "it.", data={"domain": "boswas.test"})

        def joined_now(handle, emit):
            self.cmd.outputs[(E["realm"], "list")] = fx.completed(LIST_JOINED)
            for line in fx.sysops_lines("realm-join", message="This device joined boswas.test.",
                                        data={"domain": "boswas.test"}):
                emit(line)
            return 0
        self.cmd.streams[tuple(commands.sysops_argv(*join))] = joined_now
        dialog.primary_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.streamed, [commands.sysops_argv("realm-discover", "boswas.test"),
                                             commands.sysops_argv(*join)])
        self.assertEqual(self.cmd.secrets, [(commands.sysops_argv(*join), PASSWORD.encode())])
        for command in self.cmd.streamed + self.cmd.ran:
            self.assertFalse(any(PASSWORD in arg for arg in command), command)
        self.assertIsNone(section.dialog, "the dialog closes once the device joined")
        self.assertFalse(section.account.isHidden())
        self.assertEqual(section.account.title(), "Connected to boswas.test")
        self.assertIn("This device joined boswas.test", section.notice.message())

    def test_a_wrong_password_keeps_the_dialog_open(self):
        w, section, dialog = self.join_dialog()
        self.fill(dialog, password="wrong-password")
        self.script(("realm-discover", "boswas.test"), data={"supported": True, "missing_packages": []})
        self.script(("realm-join", "boswas.test", "Administrator"), ok=False, code="FAILED",
                    message="The user name or the password is not correct.", data={"reason": "credentials"})
        dialog.primary_button.click()
        self.settle(w)
        self.assertIs(section.dialog, dialog)
        self.assertEqual(dialog.problem.message(), "The user name or the password is not correct.")
        self.assertEqual(dialog.password.text(), "", "the wrong password is not kept")
        self.assertNotIn("wrong-password", dialog.problem.message() + section.notice.message())
        self.shot(w, "wrong-password")

    def assert_password_not_kept(self, w, password: str) -> None:
        """Nothing the window keeps after the operations holds the password: the finished operation's description,
        its outcome, or its completion callback (Try Again)."""
        last = w.jobs.last
        self.assertIsNotNone(last)
        spec, outcome, on_done = last
        self.assertEqual(spec.secret, "")
        self.assertNotIn(password, repr(outcome))
        cells = [cell.cell_contents for cell in (getattr(on_done, "__closure__", None) or ())]
        self.assertFalse(any(isinstance(value, str) and password in value for value in cells), cells)

    def test_the_password_is_not_kept_after_the_join(self):
        """Security review, round 8 (identity note): JobController.last kept realm-join's password until the next
        operation, and the discovery's callback (kept for Try Again) held it too."""
        w, section, dialog = self.join_dialog()
        self.fill(dialog, password="wrong-password")
        self.script(("realm-discover", "boswas.test"), data={"supported": True, "missing_packages": []})
        self.script(("realm-join", "boswas.test", "Administrator"), ok=False, code="NETWORK",
                    message="The domain could not be reached.", data={"reason": "unreachable"})
        dialog.primary_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.secrets[-1][1], b"wrong-password", "the join itself got the password")
        self.assertEqual(w.jobs.last[0].words[0], "realm-join")
        self.assertFalse(w.jobs.last[1].retryable, "no Try Again without the password: the dialog asks again")
        self.assert_password_not_kept(w, "wrong-password")

    def test_the_discovery_does_not_hold_the_password(self):
        w, section, dialog = self.join_dialog()
        self.fill(dialog, password="kept-nowhere-1")
        self.script(("realm-discover", "boswas.test"), ok=False, code="NETWORK", message="No domain answered.",
                    data={"reason": "unreachable"})
        dialog.primary_button.click()
        self.settle(w)
        self.assertEqual(w.jobs.last[0].words[0], "realm-discover")
        self.assert_password_not_kept(w, "kept-nowhere-1")

    def test_missing_software_is_installed_first(self):
        w, section, dialog = self.join_dialog()
        self.fill(dialog, domain="ipa.example.org", user="admin")
        self.script(("realm-discover", "ipa.example.org"), message="Found the FreeIPA domain ipa.example.org. To join "
                    "it, this device first needs: freeipa-client.",
                    data={"supported": True, "missing_packages": ["freeipa-client", "bad name;x"]})
        dialog.primary_button.click()
        self.settle(w)
        self.assertIn("freeipa-client", dialog.problem.message())
        self.assertTrue(dialog.install_button.isVisibleTo(dialog))
        self.script(("apt-install", "freeipa-client"))
        dialog.install_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.streamed[-1], commands.sysops_argv("apt-install", "freeipa-client"))
        self.assertIn("Select Join", dialog.problem.message())
        self.assertEqual(self.cmd.secrets, [])

    def test_connected(self):
        self.cmd.outputs[(E["realm"], "list")] = fx.completed(LIST_LISTED)
        fx.write(self.rig.root / "var/lib/boswas/identity/domain.conf",
                 'DOMAIN="boswas.test"\nJOINED="2026-12-06T13:01:41Z"\n')
        w = self.window("work")
        section = self.section(w, "work", "work-or-school-account")
        self.assertTrue(section.add_card.isHidden())
        self.assertEqual(section.account.title(), "Connected to boswas.test")
        self.assertIn("Active Directory domain BOSWAS.TEST · joined 6 December 2026", section.account.header.description())
        self.assertEqual(section.mode.currentData(), "listed")
        self.assertEqual(section.users.text(), "bob")
        self.assertEqual(section.groups.text(), "Boswas Users")
        self.assertEqual(self.cmd.privileged(), [])

        self.script(("realm-status",), message="This device belongs to boswas.test, and the domain answers.",
                    data={"joined": True, "domain": "boswas.test", "reachable": True, "sssd_active": True,
                          "online": True, "cache_updated": "2026-12-06T13:04:54Z"})
        section.check_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.streamed, [commands.sysops_argv("realm-status")])
        self.assertEqual(len(section.status.rows), 3)
        self.shot(w, "connected")

        section.users.setText("alice, carol")
        self.script(("realm-permit", "boswas.test", "listed", "user:alice", "user:carol", "group:Boswas Users"))
        section.apply_button.click()
        self.settle(w)
        self.assertEqual(self.questions[-1][0], "Change who can sign in?")
        self.assertEqual(self.cmd.streamed[-1], commands.sysops_argv("realm-permit", "boswas.test", "listed",
                                                                     "user:alice", "user:carol",
                                                                     "group:Boswas Users"))
        section.mode.setCurrentIndex(section.mode.findData("all"))
        self.assertTrue(section.names.isHidden())
        self.script(("realm-permit", "boswas.test", "all"))
        section.apply_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.streamed[-1], commands.sysops_argv("realm-permit", "boswas.test", "all"))

        self.answer = False
        section.disconnect_button.click()
        self.settle(w)
        self.assertEqual(self.questions[-1][0], "Disconnect from boswas.test?")
        self.assertNotIn(commands.sysops_argv("realm-leave", "boswas.test"), self.cmd.streamed)
        self.answer = True
        self.script(("realm-leave", "boswas.test"), message="This device left boswas.test.")
        section.disconnect_button.click()
        self.settle(w)
        self.assertEqual(self.cmd.streamed[-1], commands.sysops_argv("realm-leave", "boswas.test"))
        self.assertEqual(self.cmd.secrets, [])

    def test_without_realmd(self):
        self.cmd.installed.discard(E["realm"])
        w = self.window("work")
        section = self.section(w, "work", "work-or-school-account")
        self.assertFalse(section.unavailable.isHidden())
        self.assertTrue(section.add_card.isHidden())
        self.assertIn("Microsoft Entra Domain Services", section.help.description())


if __name__ == "__main__":
    unittest.main()
