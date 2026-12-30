"""Boswas Update > Pause updates: the pause file as the page reads it, the view, and the page in a whole window.

The helper (boswas-sysops update-pause, update-resume) is a stand-in: the tests check the exact command the
page asks for, that nothing is asked for before a click and a confirmation, and what the page shows from the
pause file and the organisation's limit on the fake root. The pause file texts are the helper's own format
(packages/boswas-sysops/boswas_sysops/updatepause.py), compared with it where that package is in the tree.

Run: QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests
"""

from __future__ import annotations

import os
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures as fx  # noqa: E402
import test_functional_ui as functional  # noqa: E402

from boswas_control_center import commands, probes, updatepause as up  # noqa: E402
from boswas_control_center import viewmodel as vm  # noqa: E402

TODAY = date(2026, 12, 29)                 # a Tuesday
SYSOPS = Path(__file__).resolve().parents[2] / "boswas-sysops"


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def pause_text(until: date, since: date = TODAY, uid: int = 1000) -> str:
    return ("// Boswas OS: automatic updates are paused until the day below (Settings > Boswas Update).\n"
            f'Boswas::Update-Pause::Until "{until.isoformat()}";\nBoswas::Update-Pause::Since "{since.isoformat()}";\n'
            f'Boswas::Update-Pause::By "{uid}";\nAPT::Periodic::Unattended-Upgrade "0";\n')


class PauseFileTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = probes.Root(self.tmp.name)
        fx.write(Path(self.root("/etc/passwd")), "root:x:0:0:root:/root:/bin/bash\nalice:x:1000:1000:Alice:/home/alice:"
                                                 "/bin/bash\n")

    def write(self, path: str, text: str, mode: int = 0o644) -> None:
        target = fx.write(Path(self.root(path)), text)
        os.chmod(target, mode)

    def test_not_paused(self):
        self.assertEqual(up.read(self.root, TODAY), up.State(paused=False, max_days=35))
        self.assertEqual(up.read(self.root, TODAY).to_dict(), {"paused": False, "until": "", "since": "", "by": "",
                                                               "over": False, "max_days": 35, "limit": ""})

    def test_paused_until_a_day_by_a_person(self):
        self.write(up.PAUSE_FILE, pause_text(day(14)))
        state = up.read(self.root, TODAY)
        self.assertEqual(state, up.State(paused=True, until="2027-01-12", since="2026-12-29", by="alice", over=False,
                                         max_days=35))
        self.assertEqual(up.day_text(state.until), "Tuesday 12 January 2027")
        self.assertFalse(up.read(self.root, day(13)).over)
        self.assertTrue(up.read(self.root, day(14)).over, "its day has come: the unit removes it at its next run")
        self.write(up.PAUSE_FILE, pause_text(day(14), uid=4711))
        self.assertEqual(up.read(self.root, TODAY).by, "user 4711")

    @unittest.skipUnless((SYSOPS / "boswas_sysops" / "updatepause.py").is_file(), "boswas-sysops is not in this tree")
    def test_the_helpers_own_file_is_what_the_page_reads(self):
        sys.path.insert(0, str(SYSOPS))
        try:
            from boswas_sysops import updatepause as helper
        finally:
            sys.path.remove(str(SYSOPS))
        written = helper.render(helper.Pause(TODAY, day(21), 1000))
        self.assertEqual(up.parse(written), (TODAY, day(21), 1000))
        self.assertEqual((up.PAUSE_FILE, up.MANAGED_POLICY, up.LIMIT_KEY, up.MAX_DAYS),
                         (helper.PAUSE_FILE, helper.MANAGED_POLICY, helper.LIMIT_KEY, helper.MAX_DAYS))
        self.assertEqual(up.parse(pause_text(day(21))), up.parse(written))

    def test_a_file_that_is_no_pause_file_is_a_pause_without_a_day_never_not_paused(self):
        good = pause_text(day(7))
        for text in ("", 'APT::Periodic::Unattended-Upgrade "0";\n', good.replace("2027-01-05", "2027-01-32"),
                     good + 'APT::Get::AllowUnauthenticated "true";\n', good.replace('"0";', '"1";'), good + good,
                     good.replace('By "1000"', 'By "alice"')):
            self.write(up.PAUSE_FILE, text)
            state = up.read(self.root, TODAY)
            self.assertEqual((state.paused, state.until, state.over), (True, "", True), text[:60])
        self.write(up.PAUSE_FILE, good, 0o666)
        self.assertEqual(up.read(self.root, TODAY).until, "", "a file others may write is not relied on")
        os.unlink(self.root(up.PAUSE_FILE))
        os.symlink("/nowhere", self.root(up.PAUSE_FILE))
        self.assertTrue(up.read(self.root, TODAY).paused, "a link is there until the unit removes it")
        # Longer than any pause, or begun in the future: over, and no day is promised.
        for since, until in ((0, 36), (0, 3650), (5, 5), (7, 3), (30, 60)):
            self.write_new(pause_text(day(until), day(since)))
            state = up.read(self.root, TODAY)
            self.assertEqual((state.paused, state.until, state.over), (True, "", True), (since, until))

    def write_new(self, text: str) -> None:
        path = self.root(up.PAUSE_FILE)
        if os.path.lexists(path):
            os.unlink(path)
        self.write(up.PAUSE_FILE, text)

    def test_the_organisations_limit(self):
        self.assertEqual(up.limit(self.root), (35, ""))
        self.write(up.MANAGED_POLICY, 'REQUIRED_EDR=""\nREQUIRE_SECURE_BOOT="no"\n')
        self.assertEqual(up.limit(self.root), (35, ""))
        self.write(up.MANAGED_POLICY, 'REQUIRED_EDR=""\nMAX_UPDATE_PAUSE_DAYS="7"\n')
        self.assertEqual(up.limit(self.root), (7, "Your organisation allows pausing updates for at most 7 days."))
        self.write(up.MANAGED_POLICY, 'MAX_UPDATE_PAUSE_DAYS="0"\n')
        self.assertEqual(up.limit(self.root), (0, "Your organisation does not allow pausing updates on this device."))
        for value in ("many", "36", "-1", "", "7 days"):
            self.write(up.MANAGED_POLICY, f'MAX_UPDATE_PAUSE_DAYS="{value}"\n')
            self.assertEqual(up.limit(self.root)[0], 0, value)
        self.write(up.MANAGED_POLICY, 'MAX_UPDATE_PAUSE_DAYS="35"\n', 0o666)
        self.assertEqual(up.limit(self.root)[0], 0, "a policy file others may write allows no pause")
        # A limit that came after the pause began ends it earlier, and the page says that day.
        self.write(up.MANAGED_POLICY, 'MAX_UPDATE_PAUSE_DAYS="7"\n', 0o644)
        self.write(up.PAUSE_FILE, pause_text(day(28)))
        state = up.read(self.root, day(2))
        self.assertEqual((state.until, state.over, state.max_days), ("2027-01-05", False, 7))
        self.assertTrue(up.read(self.root, day(7)).over)
        self.write(up.MANAGED_POLICY, 'MAX_UPDATE_PAUSE_DAYS="0"\n')
        self.assertTrue(up.read(self.root, day(1)).over)

    def test_what_may_be_chosen(self):
        self.assertEqual(up.choices(35, TODAY), [("1 week", "2027-01-05"), ("2 weeks", "2027-01-12"),
                                                 ("3 weeks", "2027-01-19"), ("4 weeks", "2027-01-26"),
                                                 ("5 weeks", "2027-02-02")])
        self.assertEqual(up.choices(14, TODAY), [("1 week", "2027-01-05"), ("2 weeks", "2027-01-12")])
        self.assertEqual(up.choices(10, TODAY), [("1 week", "2027-01-05"), ("10 days", "2027-01-08")])
        self.assertEqual(up.choices(3, TODAY), [("3 days", "2027-01-01")])
        self.assertEqual(up.choices(1, TODAY), [("1 day", "2026-12-30")])
        self.assertEqual(up.choices(0, TODAY), [])
        for label, until in up.choices(35, TODAY):
            self.assertTrue(up.valid_argument(until), label)
            self.assertEqual(commands.sysops_argv("update-pause", until)[2:], ["update-pause", until])
        for bad in ("", "7", "2027-02-30", "2027-1-5", None, 7, "2027-01-05\n", " 2027-01-05"):
            self.assertFalse(up.valid_argument(bad), repr(bad))


class ViewTest(unittest.TestCase):
    DOC = {"periodic": {"Unattended-Upgrade": "0", "Update-Package-Lists": "1"}, "source": "apt-config",
           "stamps": {}, "log": {"readable": True, "lines": []}, "channel": "stable", "repository": ""}

    def view(self, **pause) -> vm.UpdatesView:
        return vm.updates_view({**self.DOC, "pause": up.State(**pause).to_dict()})

    def test_paused_is_a_warning_with_the_day_never_on_and_never_plain_off(self):
        view = self.view(paused=True, until="2027-01-12", since="2026-12-29", by="alice")
        self.assertEqual((view.summary.state, view.summary.headline),
                         (vm.WARNING, "Automatic updates are paused until Tuesday 12 January 2027"))
        self.assertEqual(view.summary.detail, vm.UPDATES_PAUSED)
        self.assertIn("resume by themselves on that day", view.summary.detail)
        rows = dict(view.rows)
        self.assertEqual(rows["Automatic security updates"], "Paused until Tuesday 12 January 2027")
        self.assertEqual(rows["Paused"], "by alice on Tuesday 29 December 2026")
        self.assertEqual(rows["Package lists refreshed"], "Every day")

    def test_a_pause_that_is_over_or_has_no_day_says_when_it_goes(self):
        for pause in ({"paused": True, "over": True}, {"paused": True, "until": "2027-01-12", "over": True},
                      {"paused": True, "until": "soon"}):
            view = self.view(**pause)
            self.assertEqual((view.summary.state, view.summary.headline), (vm.WARNING, "Automatic updates are paused"))
            self.assertEqual(view.summary.detail, vm.UPDATES_PAUSE_OVER)
            self.assertEqual(dict(view.rows)["Automatic security updates"], "Paused")

    def test_not_paused_is_as_before_and_the_limit_is_a_row(self):
        on = vm.updates_view({**self.DOC, "periodic": {"Unattended-Upgrade": "1"}, "pause": up.State().to_dict()})
        self.assertEqual(on.summary.headline, "Automatic security updates are on")
        self.assertNotIn("Pausing updates", dict(on.rows))
        self.assertNotIn("Paused", dict(on.rows))
        limited = self.view(max_days=7, limit="Your organisation allows pausing updates for at most 7 days.")
        self.assertEqual(limited.summary.headline, "Automatic security updates are off")
        self.assertEqual(dict(limited.rows)["Pausing updates"],
                         "Your organisation allows pausing updates for at most 7 days.")
        self.assertEqual(vm.updates_view(self.DOC).summary.headline, "Automatic security updates are off",
                         "a document from before the pause was read")
        for odd in (None, "paused", {"paused": "yes"}, {"paused": True, "until": 5, "by": ["x"]}):
            vm.updates_view({**self.DOC, "pause": odd})                # never raises
        self.assertEqual(vm.pause_day("2027-02-30"), "")
        self.assertEqual(vm.pause_by({"paused": True, "since": "2026-12-29"}), "Paused on Tuesday 29 December 2026")


if functional.PYSIDE:
    from PySide6.QtCore import QCoreApplication


class PausePageTest(functional.FunctionalCase):
    """The card on Boswas Update, in the whole window, on the fake root."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(up, "today", lambda: TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        fx.write(self.rig.root / "etc/passwd", "alice:x:1000:1000:Alice:/home/alice:/bin/bash\n")

    def page(self):
        self.w = self.window()
        return self.show(self.w, "updates")

    def reread(self, page) -> None:
        self.w.store.request("updates", force=True)
        self.settle(self.w)
        QCoreApplication.processEvents()

    def test_not_paused_offers_one_to_five_weeks_and_names_the_day(self):
        page = self.page()
        self.assertEqual([page.pause_length.itemText(i) for i in range(page.pause_length.count())],
                         ["1 week", "2 weeks", "3 weeks", "4 weeks", "5 weeks"])
        self.assertEqual(page.pause_until.text(), "Updates would resume on Tuesday 5 January 2027.")
        page.pause_length.setCurrentIndex(4)
        self.assertEqual(page.pause_until.text(), "Updates would resume on Tuesday 2 February 2027.")
        self.assertFalse(page.pause_button.isHidden())
        self.assertTrue(page.pause_button.isEnabled())
        self.assertTrue(page.resume_button.isHidden())
        self.assertTrue(page.pause_limit.isHidden())
        self.assertIn("security updates included", page.pause_text.text())
        self.assertEqual(self.cmd.streamed, [], "nothing is asked of the helper before a click")
        self.assertEqual(self.questions, [])

    def test_pausing_asks_first_and_names_the_day_and_what_it_means(self):
        page = self.page()
        page.pause_length.setCurrentIndex(1)
        self.answer = False
        page.pause_button.click()
        self.settle(self.w)
        self.assertEqual(self.cmd.streamed, [])
        title, text, confirm = self.questions[-1]
        self.assertEqual((title, confirm), ("Pause updates until Tuesday 12 January 2027?", "Pause Updates"))
        for words in ("security updates included", "resume by themselves on that day", "administrator password",
                      "still check for updates and install them"):
            self.assertIn(words, text)
        self.answer = True
        self.script(("update-pause", "2027-01-12"), fx.sysops_lines(
            "update-pause", message="Automatic updates are paused until 12 January 2027.", progress=()))
        fx.write(self.rig.root / up.PAUSE_FILE.lstrip("/"), pause_text(day(14)))      # what the helper would write
        page.pause_button.click()
        self.settle(self.w)
        self.assertEqual(self.cmd.streamed, [["/usr/bin/pkexec", "/usr/libexec/boswas/sysops", "update-pause",
                                              "2027-01-12"]])
        self.assertEqual(page.panel.result.level, "ok")
        self.assertEqual(page.panel.result.text.text(), "Automatic updates are paused until 12 January 2027.")
        # The page read the helper's file again: paused, with the day, who and since when; resume in place of pause.
        self.assertEqual(page.summary.headline.text(), "Automatic updates are paused until Tuesday 12 January 2027")
        self.assertEqual(page.pause_text.text(), "Automatic updates are paused until Tuesday 12 January 2027. "
                                                 "Paused by alice on Tuesday 29 December 2026.")
        self.assertTrue(page.pause_button.isHidden())
        self.assertTrue(page.pause_length.isHidden())
        self.assertTrue(page.pause_until.isHidden())
        self.assertFalse(page.resume_button.isHidden())
        self.assertEqual(page.grid.value("Automatic security updates"), "Paused until Tuesday 12 January 2027")

    def test_paused_shows_without_a_password_and_resume_asks_first(self):
        fx.write(self.rig.root / up.PAUSE_FILE.lstrip("/"), pause_text(day(7)))
        page = self.page()
        self.assertEqual(self.cmd.streamed, [], "looking needs no helper and no password")
        self.assertEqual(page.summary.headline.text(), "Automatic updates are paused until Tuesday 5 January 2027")
        self.assertIn("Paused by alice", page.pause_text.text())
        self.assertFalse(page.resume_button.isHidden())
        self.answer = False
        page.resume_button.click()
        self.settle(self.w)
        self.assertEqual(self.cmd.streamed, [])
        self.assertEqual(self.questions[-1][0], "Resume automatic updates?")
        self.answer = True
        self.script(("update-resume",), fx.sysops_lines("update-resume", message="Automatic updates are on again.",
                                                         progress=()))
        os.unlink(self.rig.root / up.PAUSE_FILE.lstrip("/"))
        page.resume_button.click()
        self.settle(self.w)
        self.assertEqual(self.cmd.streamed, [commands.sysops_argv("update-resume")])
        self.assertEqual(page.panel.result.text.text(), "Automatic updates are on again.")
        self.assertTrue(page.resume_button.isHidden())
        self.assertFalse(page.pause_button.isHidden())
        self.assertNotIn("paused", page.summary.headline.text())

    def test_checking_and_installing_stay_possible_and_say_that_updates_are_paused(self):
        fx.write(self.rig.root / up.PAUSE_FILE.lstrip("/"), pause_text(day(7)))
        page = self.page()
        self.assertTrue(page.check_button.isEnabled())
        self.assertTrue(page.install_button.isEnabled())
        self.assertIn("install them below at any time", page.summary.detail.text())
        self.script(("apt-upgrade",), fx.sysops_lines("apt-upgrade", message="Updates installed."))
        page.install_button.click()
        self.settle(self.w)
        self.assertIn("Automatic updates are paused until Tuesday 5 January 2027: installing now does not end the "
                      "pause.", self.questions[-1][1])
        self.assertEqual(self.cmd.streamed, [commands.sysops_argv("apt-upgrade")])
        self.assertFalse(page.resume_button.isHidden(), "still paused afterwards")

    def test_a_refusal_of_the_helper_is_shown_and_nothing_is_claimed(self):
        page = self.page()
        self.script(("update-pause", "2027-01-05"), fx.sysops_lines(
            "update-pause", ok=False, code="NOT_ALLOWED", progress=(),
            message="Your organisation does not allow pausing updates on this device."), 2)
        page.pause_button.click()
        self.settle(self.w)
        self.assertEqual(page.panel.result.level, "error")
        self.assertIn("does not allow pausing updates", page.panel.result.text.text())
        self.assertNotIn("paused", page.summary.headline.text())
        self.assertFalse(page.pause_button.isHidden())

    def test_the_organisations_limit_shortens_the_choices_or_takes_them_away(self):
        policy = self.rig.root / up.MANAGED_POLICY.lstrip("/")
        fx.write(policy, 'REQUIRED_EDR=""\nMAX_UPDATE_PAUSE_DAYS="10"\n')
        page = self.page()
        self.assertEqual([page.pause_length.itemText(i) for i in range(page.pause_length.count())],
                         ["1 week", "10 days"])
        self.assertEqual(page.pause_limit.text(), "Your organisation allows pausing updates for at most 10 days.")
        self.assertFalse(page.pause_limit.isHidden())
        self.assertEqual(page.grid.value("Pausing updates"), page.pause_limit.text())
        fx.write(policy, 'MAX_UPDATE_PAUSE_DAYS="0"\n')
        self.reread(page)
        self.assertEqual(page.pause_length.count(), 0)
        self.assertTrue(page.pause_button.isHidden())
        self.assertTrue(page.pause_length.isHidden())
        self.assertEqual(page.pause_limit.text(), "Your organisation does not allow pausing updates on this device.")
        page.pause()                                                   # asked for anyway: nothing happens
        self.assertEqual((self.cmd.streamed, self.questions), ([], []))

    def test_a_pause_file_that_cannot_be_read_is_shown_as_a_pause_that_can_be_ended(self):
        fx.write(self.rig.root / up.PAUSE_FILE.lstrip("/"), 'APT::Periodic::Unattended-Upgrade "0";\n')
        page = self.page()
        self.assertEqual(page.summary.headline.text(), "Automatic updates are paused")
        self.assertIn("ends it at its next start, or within a day", page.pause_text.text())
        self.assertFalse(page.resume_button.isHidden())
        self.assertTrue(page.pause_button.isHidden())

    def test_no_pausing_while_another_operation_runs(self):
        page = self.page()
        self.blocking(("apt-refresh",))
        page.check_button.click()
        self.assertTrue(functional.pump(lambda: self.w.jobs.busy()))
        self.assertFalse(page.pause_button.isEnabled())
        self.assertFalse(page.pause_length.isEnabled())
        self.assertIn("Another operation is running", page.pause_button.toolTip())

    def test_the_card_holds_at_every_text_size_in_each_of_its_states(self):
        """Paused with the day and who, a pause that is over, and the organisation's limit: the smallest window,
        up to 200 % text (the state the fake system starts in is looked at with every other page, test_fit.py)."""
        from boswas_fluent import layoutcheck, testing
        self.addCleanup(testing.set_text_scale, 100)
        pause, policy = self.rig.root / up.PAUSE_FILE.lstrip("/"), self.rig.root / up.MANAGED_POLICY.lstrip("/")
        for scale in (100, 150, 200):
            testing.set_text_scale(scale)
            window = self.window()
            window.show()
            page = self.show(window, "updates")

            def state(pause_file: str | None, limit: str | None):
                def show() -> None:
                    for path, text in ((pause, pause_file), (policy, limit)):
                        if path.exists():
                            path.unlink()
                        if text is not None:
                            fx.write(path, text)
                    window.show_page("updates")
                    window.store.request("updates", force=True)
                return show

            states = {"paused": state(pause_text(day(35)), None),
                      "paused, limited": state(pause_text(day(28)), 'MAX_UPDATE_PAUSE_DAYS="10"\n'),
                      "over": state('APT::Periodic::Unattended-Upgrade "0";\n', None),
                      "forbidden": state(None, 'MAX_UPDATE_PAUSE_DAYS="0"\n'),
                      "limited": state(None, 'MAX_UPDATE_PAUSE_DAYS="10"\n')}
            lines = layoutcheck.survey(window, scale, sizes=(layoutcheck.SMALLEST, (1100, 720)), schemes=("dark",),
                                       states=states, settle=lambda: self.settle(window))
            self.assertEqual(lines, [], f"Boswas Update does not hold at {scale} % text")
            self.assertEqual(page.pause_limit.text(), "Your organisation allows pausing updates for at most 10 days.")
            self.windows.remove(window)
            window.jobs.current = None
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, functional.QEvent.Type.DeferredDelete)

    def test_search_finds_the_setting_and_home_says_paused(self):
        from boswas_control_center import catalog
        found = [s for s in catalog.SETTINGS if s.title == "Pause updates"]
        self.assertEqual([(s.page, s.section) for s in found], [("updates", "")])
        for query in ("pause updates", "resume updates", "postpone updates"):
            self.assertTrue(any(query in " ".join((s.title, *s.keywords)).casefold() for s in found), query)
        fx.write(self.rig.root / up.PAUSE_FILE.lstrip("/"), pause_text(day(7)))
        w = self.window()
        home = self.show(w, "home")
        self.assertTrue(home.hero.updates.description().startswith("Automatic updates are paused until Tuesday 5 "
                                                                   "January 2027"))


if __name__ == "__main__":
    unittest.main()
