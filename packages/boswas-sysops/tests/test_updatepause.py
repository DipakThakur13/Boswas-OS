"""Pausing automatic updates: the two operations, the pause file, the organisation's limit, and the unit that ends
a pause by itself (updatepause.py). Everything runs on the harness's temporary root; days are passed in."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sysops_fixtures import Harness  # noqa: E402

from boswas_sysops import audit, cli, updatepause as up  # noqa: E402
from boswas_sysops.protocol import SysopsError  # noqa: E402

PACKAGE = Path(__file__).resolve().parents[1]
REPO = PACKAGE.parents[1]
TODAY = date(2026, 12, 29)
ENV = {"PKEXEC_UID": "1000"}


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


class Case(unittest.TestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.close)

    def pause(self, offset: int, today: date = TODAY, h: Harness | None = None) -> tuple[str, dict]:
        return up.pause((h or self.h).ctx, [day(offset).isoformat()], today)

    def text(self) -> str | None:
        return self.h.root.read(up.PAUSE_FILE)

    def managed(self, text: str, mode: int = 0o644) -> None:
        self.h.write(up.MANAGED_POLICY, text, mode)

    def refused(self, code: str, *args, today: date = TODAY) -> SysopsError:
        with self.assertRaises(SysopsError) as raised:
            up.pause(self.h.ctx, list(args), today)
        self.assertEqual(raised.exception.code, code, raised.exception.message)
        return raised.exception


class PauseFileTest(Case):
    def test_what_is_written(self):
        message, data = self.pause(14)
        self.assertEqual(self.text(), up.HEADER + 'Boswas::Update-Pause::Until "2027-01-12";\n'
                         'Boswas::Update-Pause::Since "2026-12-29";\nBoswas::Update-Pause::By "1000";\n'
                         'APT::Periodic::Unattended-Upgrade "0";\n')
        self.assertEqual(data, {"paused": True, "max_days": 35, "until": "2027-01-12", "since": "2026-12-29",
                                "by": 1000})
        self.assertIn("paused until 12 January 2027", message)
        self.assertIn("still install updates in Settings", message)
        st = os.stat(self.h.path(up.PAUSE_FILE))
        self.assertEqual(st.st_mode & 0o777, 0o644, "readable by everyone: Settings shows the pause without a password")
        self.assertEqual(os.listdir(self.h.path("/etc/apt/apt.conf.d")), ["99boswas-update-pause"],
                         "no temporary file is left for APT to read")
        self.assertEqual(self.h.runner.calls, [], "no program is started")
        self.assertEqual(up.read(self.h.root), ("paused", up.Pause(TODAY, day(14), 1000)))

    def test_the_file_is_read_after_what_turns_the_automatic_run_on(self):
        # APT reads apt.conf.d in the order of the names: the pause has to come after Boswas' own settings and
        # after the files of Debian's packages that set APT::Periodic (20auto-upgrades, 50unattended-upgrades).
        shipped = sorted(p.name for p in (REPO / "security" / "hardening" / "apt.conf.d").iterdir())
        self.assertEqual(shipped, ["21boswas-periodic", "52boswas-unattended-upgrades"])
        name = os.path.basename(up.PAUSE_FILE)
        for other in shipped + ["20auto-upgrades", "50unattended-upgrades", "70debconf"]:
            self.assertGreater(name, other)
        self.assertRegex(name, r"\A[A-Za-z0-9_-]+\Z", "APT reads only names of these characters (no extension)")
        periodic = (REPO / "security" / "hardening" / "apt.conf.d" / "21boswas-periodic").read_text(encoding="utf-8")
        self.assertIn('APT::Periodic::Unattended-Upgrade "1";', periodic)
        self.assertIn('APT::Periodic::Update-Package-Lists "1";', periodic)
        self.assertNotIn("Update-Package-Lists", up.render(up.Pause(TODAY, day(7), 0)),
                         "the lists are still refreshed: Settings shows what is waiting")

    @unittest.skipUnless(os.access("/usr/bin/apt-config", os.X_OK), "APT is not installed here")
    def test_apt_itself_reads_the_pause(self):
        """The real apt-config, on the shipped files and the pause file in a folder of their own."""
        with tempfile.TemporaryDirectory() as tmp:
            parts = Path(tmp) / "apt.conf.d"
            shutil.copytree(REPO / "security" / "hardening" / "apt.conf.d", parts)
            conf = Path(tmp) / "apt.conf"
            conf.write_text(f'Dir::Etc::Parts "{parts}";\nDir::Etc::Main "{tmp}/none";\n', encoding="utf-8")

            def ask() -> dict:
                out = subprocess.run(["/usr/bin/apt-config", "shell", "UU", "APT::Periodic::Unattended-Upgrade", "PL",
                                      "APT::Periodic::Update-Package-Lists", "UNTIL", up.UNTIL],
                                     env={"APT_CONFIG": str(conf), "PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                                     capture_output=True, text=True, timeout=60, check=True).stdout
                return dict(re.findall(r"^([A-Z]+)='([^']*)'$", out, re.M))

            self.assertEqual(ask(), {"UU": "1", "PL": "1"})
            self.pause(7)
            shutil.copy(self.h.path(up.PAUSE_FILE), parts / os.path.basename(up.PAUSE_FILE))
            self.assertEqual(ask(), {"UU": "0", "PL": "1", "UNTIL": "2027-01-05"},
                             "the periodic run is off, the lists are still refreshed, APT accepts Boswas' keys")

    def test_parse_accepts_only_what_is_written(self):
        good = up.render(up.Pause(TODAY, day(7), 1000))
        self.assertEqual(up.parse(good), up.Pause(TODAY, day(7), 1000))
        self.assertEqual(up.parse(good.replace(up.HEADER, "// another comment of a later version\n\n")),
                         up.Pause(TODAY, day(7), 1000), "comments are free to change")
        setting = 'Boswas::Update-Pause::Until "2027-01-05";\n'
        for bad in ("", good[:-1], good.replace(setting, ""), good + setting, good.replace('"0";', '"1";'),
                    good.replace("2027-01-05", "2027-02-30"), good.replace("2027-01-05", "soon"),
                    good.replace("2027-01-05", "2027-1-5"), good.replace('"1000"', '"alice"'),
                    good + 'APT::Get::AllowUnauthenticated "1";\n', good + 'Dir::Etc "x";\n',
                    good.replace("\n", "\r\n"), good + "#clear APT::Periodic;\n", good.replace(";\n", "\n"),
                    good + "/* a comment that never ends\n", good + " \n", "x" * 5000, None, b"bytes",
                    good.replace('Since "2026-12-29"', 'Since "2026-12-29" '), good + good):
            self.assertIsNone(up.parse(bad), repr(bad)[:80])

    def test_a_file_that_is_not_roots_own_plain_file_is_not_relied_on(self):
        self.pause(7)
        path = self.h.path(up.PAUSE_FILE)
        os.chmod(path, 0o666)
        self.assertEqual(up.read(self.h.root), ("unreliable", None), "others may write it")
        os.chmod(path, 0o644)
        self.assertEqual(up.read(self.h.root)[0], "paused")
        elsewhere = self.h.write("/tmp/elsewhere", up.render(up.Pause(TODAY, day(7), 1000)))
        os.unlink(path)
        os.symlink(elsewhere, path)
        self.assertEqual(up.read(self.h.root), ("unreliable", None), "a link, even to a good file")
        os.unlink(path)
        os.symlink("/nowhere", path)
        self.assertEqual(up.read(self.h.root), ("unreliable", None), "a link to nothing")
        os.unlink(path)
        self.assertEqual(up.read(self.h.root), ("none", None))
        self.h.write(up.PAUSE_FILE, b"\xff\xfe not utf-8\n")
        self.assertEqual(up.read(self.h.root), ("unreliable", None))


class OperationTest(Case):
    def test_one_to_thirty_five_days(self):
        for offset in (1, 7, 14, 21, 28, 35):
            h = Harness()
            self.addCleanup(h.close)
            _message, data = self.pause(offset, h=h)
            self.assertEqual(data["until"], day(offset).isoformat())

    def test_nonsense_is_refused_and_nothing_is_written(self):
        for args in ([], ["2027-01-05", "2027-01-06"], ["tomorrow"], ["7"], ["2027-13-01"], ["2027-02-30"],
                     ["2027-1-5"], ["2027-01-05 "], ["--until=2027-01-05"], [""], ["2027-01-05\n"], [None],
                     ["٢٠٢٧-٠١-٠٥"], ["2027-01-05T00:00"]):
            self.refused("INVALID_ARGUMENT", *args)
        past = self.refused("INVALID_ARGUMENT", "2026-12-28")
        self.assertIn("not after today", past.message)
        self.assertIn("not after today", self.refused("INVALID_ARGUMENT", TODAY.isoformat()).message)
        late = self.refused("INVALID_ARGUMENT", day(36).isoformat())
        self.assertIn("at most 35 days, until 2 February 2027", late.message)
        self.assertEqual(late.data, {"max_days": 35, "latest": "2027-02-02"})
        self.refused("INVALID_ARGUMENT", "2028-01-01")
        self.refused("INVALID_ARGUMENT", "9999-12-31")
        self.assertIsNone(self.text())
        self.assertEqual(self.h.runner.calls, [])

    def test_a_new_day_replaces_the_old_one_and_the_pause_counts_from_its_beginning(self):
        self.pause(7)
        later = day(5)                                   # five days into the pause
        _message, data = up.pause(self.h.ctx, [day(28).isoformat()], later)
        self.assertEqual((data["since"], data["until"]), ("2026-12-29", day(28).isoformat()))
        _message, data = up.pause(self.h.ctx, [day(35).isoformat()], later)
        self.assertEqual(data["until"], day(35).isoformat(), "up to 35 days from the day it began")
        with self.assertRaises(SysopsError) as raised:
            up.pause(self.h.ctx, [day(36).isoformat()], later)
        self.assertEqual(raised.exception.code, "INVALID_ARGUMENT")
        self.assertEqual(raised.exception.data["latest"], day(35).isoformat())
        self.assertIn(day(35).isoformat(), self.text(), "a refused request changes nothing")
        # Once it is over, a new pause begins on its own day.
        after = day(40)
        _message, data = up.pause(self.h.ctx, [(after + timedelta(days=7)).isoformat()], after)
        self.assertEqual(data["since"], after.isoformat())

    def test_resume(self):
        self.assertEqual(up.resume(self.h.ctx, []), ("Automatic updates were not paused.",
                                                     {"paused": False, "was_paused": False, "max_days": 35}))
        self.pause(7)
        message, data = up.resume(self.h.ctx, [])
        self.assertEqual((message, data["was_paused"]), ("Automatic updates are on again.", True))
        self.assertIsNone(self.text())
        with self.assertRaises(SysopsError) as raised:
            up.resume(self.h.ctx, ["now"])
        self.assertEqual(raised.exception.code, "INVALID_ARGUMENT")
        # Whatever is there goes: a file that is not ours, and a link (the link, not what it points to).
        self.h.write(up.PAUSE_FILE, 'APT::Periodic::Unattended-Upgrade "0";\n')
        self.assertTrue(up.resume(self.h.ctx, [])[1]["was_paused"])
        target = self.h.write("/etc/apt/apt.conf.d/50unattended-upgrades", "// Debian's\n")
        os.symlink(target, self.h.path(up.PAUSE_FILE))
        self.assertTrue(up.resume(self.h.ctx, [])[1]["was_paused"])
        self.assertTrue(os.path.exists(target))
        self.assertFalse(os.path.lexists(self.h.path(up.PAUSE_FILE)))

    def test_a_pause_is_never_written_through_a_link(self):
        target = self.h.write("/etc/apt/apt.conf.d/50unattended-upgrades", "// Debian's\n")
        os.symlink(target, self.h.path(up.PAUSE_FILE))
        self.pause(7)
        self.assertEqual(Path(target).read_text(encoding="utf-8"), "// Debian's\n")
        self.assertFalse(os.path.islink(self.h.path(up.PAUSE_FILE)))
        self.assertEqual(up.read(self.h.root)[0], "paused")

    def test_through_the_helper_with_the_protocol_and_the_log(self):
        until = (date.today() + timedelta(days=7)).isoformat()
        code = cli.main(["update-pause", until], ctx=self.h.ctx, euid=0, environ=ENV, stdin=False)
        events = self.h.events()
        self.assertEqual(code, 0, events)
        self.assertEqual(events[0], {"type": "start", "schema": "boswas-sysops/1", "operation": "update-pause",
                                     "cancellable": False})
        self.assertEqual((events[-1]["ok"], events[-1]["data"]["until"]), (True, until))
        h = Harness()
        self.addCleanup(h.close)
        self.assertEqual(cli.main(["update-pause", "2001-01-01"], ctx=h.ctx, euid=0, environ=ENV, stdin=False), 2)
        self.assertEqual(h.events()[-1]["code"], "INVALID_ARGUMENT")
        other = Harness()
        self.addCleanup(other.close)
        self.assertEqual(cli.main(["update-resume"], ctx=other.ctx, euid=0, environ=ENV, stdin=False), 0)
        log = self.h.root.read(audit.LOG_FILE)
        self.assertRegex(log, rf'uid=1000 op=update-pause args=\["{until}"\] code=OK\n\Z')
        for name in ("update-pause", "update-resume"):
            operation = cli.OPERATIONS[name]
            self.assertEqual((operation.cancellable, operation.read_only), (False, False), name)

    def test_an_ai_agent_may_not_pause_and_may_resume(self):
        policy = self.h.write("/etc/boswas/agents.conf", 'AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        until = (date.today() + timedelta(days=7)).isoformat()
        code = cli.main(["update-pause", until], ctx=self.h.ctx, euid=0, environ=ENV, stdin=False, agent=True,
                        agents_policy=policy)
        result = self.h.events()[-1]
        self.assertEqual((code, result["code"]), (2, "NOT_ALLOWED"))
        self.assertIn("holds security updates back", result["message"])
        self.assertIn("update-resume", result["message"])
        self.assertIsNone(self.text(), "nothing was written")
        self.assertRegex(self.h.root.read(audit.LOG_FILE), r"uid=1000 by=agent op=update-pause args=\[\] "
                                                            r"code=NOT_ALLOWED\n\Z")
        # A plan cannot hold it either.
        h = Harness()
        self.addCleanup(h.close)
        code = cli.main(["plan-approve", "update-pause", until], ctx=h.ctx, euid=0, environ=ENV, stdin=False,
                        agent=True, agents_policy=policy)
        self.assertNotEqual(code, 0)
        self.assertFalse(h.events()[-1]["ok"])
        # Turning updates on again makes the device safer: an agent may ask (with the administrator's password).
        h = Harness()
        self.addCleanup(h.close)
        self.pause(7, h=h)
        code = cli.main(["update-resume"], ctx=h.ctx, euid=0, environ=ENV, stdin=False, agent=True,
                        agents_policy=policy)
        self.assertEqual((code, h.events()[-1]["data"]["was_paused"]), (0, True))
        self.assertRegex(h.root.read(audit.LOG_FILE), r"by=agent op=update-resume args=\[\] code=OK\n\Z")


class OrganisationTest(Case):
    def test_no_policy_file_or_no_setting_is_no_limit(self):
        self.assertEqual(up.limit(self.h.root), (35, ""))
        self.managed('REQUIRED_EDR=""\nREQUIRE_SECURE_BOOT="no"\n')
        self.assertEqual(up.limit(self.h.root), (35, ""))

    def test_the_limit_shortens(self):
        self.managed('REQUIRED_EDR=""\nMAX_UPDATE_PAUSE_DAYS="7"\n')
        days, why = up.limit(self.h.root)
        self.assertEqual((days, why), (7, "Your organisation allows pausing updates for at most 7 days."))
        self.assertEqual(self.pause(7)[1]["max_days"], 7)
        refused = self.refused("NOT_ALLOWED", day(8).isoformat())
        self.assertIn("at most 7 days. That is until 5 January 2027 at the latest", refused.message)
        self.assertEqual(refused.data, {"max_days": 7, "latest": "2027-01-05"})
        self.managed('MAX_UPDATE_PAUSE_DAYS="1"\n')
        self.assertEqual(up.limit(self.h.root)[1], "Your organisation allows pausing updates for at most 1 day.")

    def test_zero_forbids(self):
        self.managed('MAX_UPDATE_PAUSE_DAYS="0"\n')
        refused = self.refused("NOT_ALLOWED", day(1).isoformat())
        self.assertEqual(refused.message, "Your organisation does not allow pausing updates on this device.")
        self.assertIsNone(self.text())
        self.assertEqual(up.resume(self.h.ctx, [])[1], {"paused": False, "was_paused": False, "max_days": 0},
                         "resuming is always possible")

    def test_a_policy_that_cannot_be_relied_on_allows_no_pause(self):
        for value in ("many", "-1", "36", "7 days", "007", "", "3.5"):
            self.managed(f'MAX_UPDATE_PAUSE_DAYS="{value}"\n')
            self.assertEqual(up.limit(self.h.root)[0], 0, value)
            self.refused("NOT_ALLOWED", day(1).isoformat())
        self.managed('MAX_UPDATE_PAUSE_DAYS="35"\n', 0o666)
        days, why = up.limit(self.h.root)
        self.assertEqual(days, 0, "others may write the file")
        self.assertIn("cannot be relied on", why)
        os.unlink(self.h.path(up.MANAGED_POLICY))
        os.symlink(self.h.write("/tmp/policy", 'MAX_UPDATE_PAUSE_DAYS="35"\n'), self.h.path(up.MANAGED_POLICY))
        self.assertEqual(up.limit(self.h.root)[0], 0, "a link")
        self.assertIsNone(self.text())

    def test_a_limit_set_after_the_pause_began_ends_it_earlier(self):
        self.pause(28)
        pause = up.read(self.h.root)[1]
        self.assertEqual(up.over(pause, day(10), 35), "")
        self.managed('MAX_UPDATE_PAUSE_DAYS="7"\n')
        self.assertEqual(up.ends(pause, 7), day(7))
        self.assertEqual(up.over(pause, day(6), 7), "")
        self.assertEqual(up.over(pause, day(7), 7), "the organisation's policy allows 7 days")
        self.managed('MAX_UPDATE_PAUSE_DAYS="0"\n')
        self.assertEqual(up.over(pause, day(1), 0), "the organisation's policy does not allow a pause")
        message, data = up.expire(self.h.root, day(1))
        self.assertTrue(data["removed"])
        self.assertIsNone(self.text())


class ResumeByItselfTest(Case):
    """boswas-update-resume.service: /usr/libexec/boswas/update-resume."""

    def run_unit(self, today: date, *argv: str, euid: int = 0) -> tuple[int, dict]:
        out = io.StringIO()
        code = up.main(list(argv), root=self.h.root, euid=euid, stdout=out, today=today)
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([e["type"] for e in events if e["type"] == "result"], ["result"])
        return code, events[-1]

    def test_nothing_paused(self):
        code, result = self.run_unit(TODAY)
        self.assertEqual((code, result["message"], result["data"]), (0, "Automatic updates are not paused.",
                                                                     {"removed": False}))
        self.assertIsNone(self.h.root.read(audit.LOG_FILE), "no line in the log for a day nothing was paused")

    def test_a_pause_holds_until_its_day_and_ends_on_it(self):
        self.pause(7)
        for offset in (0, 1, 6):
            code, result = self.run_unit(day(offset))
            self.assertEqual((code, result["data"]), (0, {"removed": False, "until": "2027-01-05"}), offset)
            self.assertIn("stay paused until 5 January 2027", result["message"])
        self.assertIsNotNone(self.text())
        code, result = self.run_unit(day(7))
        self.assertEqual((code, result["data"]), (0, {"removed": True, "reason": "its day has come",
                                                      "until": "2027-01-05"}))
        self.assertIn("automatic updates are on again", result["message"])
        self.assertIsNone(self.text())
        self.assertRegex(self.h.root.read(audit.LOG_FILE),
                         r'uid=- op=update-resume-due args=\["its day has come"\] code=OK\n\Z')
        self.assertEqual(self.run_unit(day(8))[1]["data"], {"removed": False})

    def test_a_day_missed_while_the_device_was_off_is_made_up_for(self):
        self.pause(7)
        code, result = self.run_unit(day(60))
        self.assertTrue(result["data"]["removed"])
        self.assertIsNone(self.text())

    def test_what_cannot_be_relied_on_is_removed(self):
        good = up.render(up.Pause(TODAY, day(7), 1000))
        cases = {
            "no date": good.replace('Boswas::Update-Pause::Until "2027-01-05";\n', ""),
            "a date that is none": good.replace("2027-01-05", "2027-01-32"),
            "not the switch": good.replace('"0";', '"1";'),
            "something else as well": good + 'APT::Get::AllowUnauthenticated "true";\n',
            "empty": "",
            "not text": b"\x00\x01\x02",
        }
        for name, text in cases.items():
            self.h.write(up.PAUSE_FILE, text)
            code, result = self.run_unit(TODAY)
            self.assertEqual((code, result["data"]), (0, {"removed": True, "reason": "unreliable"}), name)
            self.assertFalse(os.path.lexists(self.h.path(up.PAUSE_FILE)), name)
        self.h.write(up.PAUSE_FILE, good, 0o666)
        self.assertTrue(self.run_unit(TODAY)[1]["data"]["removed"], "a file others may write")
        os.symlink("/etc/passwd", self.h.path(up.PAUSE_FILE))
        self.assertTrue(self.run_unit(TODAY)[1]["data"]["removed"], "a link")
        self.assertFalse(os.path.lexists(self.h.path(up.PAUSE_FILE)))

    def test_further_away_than_the_maximum_or_begun_in_the_future_is_over(self):
        def write(since: int, until: int) -> None:
            self.h.write(up.PAUSE_FILE, up.render(up.Pause(day(since), day(until), 1000)))

        write(0, 36)
        self.assertEqual(self.run_unit(TODAY)[1]["data"]["reason"], "it is not a pause of 1 to 35 days")
        write(0, 3650)
        self.assertTrue(self.run_unit(TODAY)[1]["data"]["removed"], "ten years")
        write(5, 5)
        self.assertTrue(self.run_unit(TODAY)[1]["data"]["removed"], "no day at all")
        write(7, 3)
        self.assertTrue(self.run_unit(TODAY)[1]["data"]["removed"], "ends before it begins")
        # The clock was set back after the pause was made: from "today" the end would be further away than
        # any pause may be.
        write(30, 60)
        self.assertEqual(self.run_unit(TODAY)[1]["data"]["reason"],
                         "it begins in the future (the clock of this device was changed)")
        write(1, 8)                                                   # a clock that is a day behind is not that
        self.assertFalse(self.run_unit(TODAY)[1]["data"]["removed"])
        for since, until in ((-10, 20), (0, 35), (-34, 1)):
            write(since, until)
            self.assertFalse(self.run_unit(TODAY)[1]["data"]["removed"], (since, until))
            self.assertLessEqual((up.read(self.h.root)[1].until - TODAY).days, up.MAX_DAYS)

    def test_the_organisations_limit_ends_a_pause(self):
        self.pause(28)
        self.managed('MAX_UPDATE_PAUSE_DAYS="7"\n')
        self.assertEqual(self.run_unit(day(6))[1]["data"], {"removed": False, "until": "2027-01-05"})
        self.assertEqual(self.run_unit(day(7))[1]["data"]["reason"], "the organisation's policy allows 7 days")
        self.h.write(up.PAUSE_FILE, up.render(up.Pause(TODAY, day(28), 1000)))
        self.managed("not a policy at all", 0o666)
        self.assertTrue(self.run_unit(TODAY)[1]["data"]["removed"], "a policy that cannot be relied on allows none")

    def test_only_root_and_no_arguments(self):
        self.pause(7)
        for argv, euid in (((), 1000), (("--force",), 0), (("2027-01-01",), 0)):
            code, result = self.run_unit(day(60), *argv, euid=euid)
            self.assertEqual((code, result["code"]), (2, "INVALID_ARGUMENT"))
        self.assertIsNotNone(self.text())

    def test_a_file_that_cannot_be_removed_is_a_failure_that_is_logged(self):
        os.makedirs(self.h.path(up.PAUSE_FILE))
        code, result = self.run_unit(TODAY)
        self.assertEqual((code, result["code"]), (1, "FAILED"))
        self.assertIn("could not be removed", result["message"])
        self.assertIn("code=FAILED", self.h.root.read(audit.LOG_FILE))


class UnitFilesTest(unittest.TestCase):
    """The service and the timer as shipped, and how the package installs them."""

    @staticmethod
    def unit(name: str) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        section = ""
        for line in (PACKAGE / "systemd" / name).read_text(encoding="utf-8").splitlines():
            if line.startswith("["):
                section = line.strip("[]")
            elif "=" in line and not line.startswith("#"):
                key, _, value = line.partition("=")
                found.setdefault(f"{section}.{key}", []).append(value)
        return found

    def test_the_timer_runs_daily_and_makes_up_for_a_missed_day(self):
        timer = self.unit("boswas-update-resume.timer")
        self.assertEqual(timer["Timer.OnCalendar"], ["daily"])
        self.assertEqual(timer["Timer.Persistent"], ["true"])
        self.assertEqual(timer["Timer.Unit"], ["boswas-update-resume.service"])
        self.assertEqual(timer["Install.WantedBy"], ["timers.target"])
        self.assertNotIn("Timer.RandomizedDelaySec", timer, "before APT's morning run, not some time that day")
        self.assertEqual(timer["Unit.Before"], ["apt-daily.timer apt-daily-upgrade.timer"])

    def test_the_service_runs_at_every_start_before_apt_and_is_confined(self):
        service = self.unit("boswas-update-resume.service")
        self.assertEqual(service["Service.ExecStart"], ["/usr/libexec/boswas/update-resume"])
        self.assertEqual(service["Service.Type"], ["oneshot"])
        self.assertEqual(service["Install.WantedBy"], ["multi-user.target"], "at every start of the device")
        self.assertEqual(service["Unit.Before"], ["apt-daily.service apt-daily-upgrade.service"])
        # Only while there is something at the pause file's place (a link to nothing counts).
        self.assertEqual(service["Unit.ConditionPathExists"], [f"|{up.PAUSE_FILE}"])
        self.assertEqual(service["Unit.ConditionPathIsSymbolicLink"], [f"|{up.PAUSE_FILE}"])
        self.assertEqual(service["Service.ProtectSystem"], ["strict"])
        self.assertEqual(service["Service.ReadWritePaths"], [f"-{os.path.dirname(up.PAUSE_FILE)} -{audit.LOG_DIR}"])
        for key in ("NoNewPrivileges", "ProtectHome", "PrivateTmp", "PrivateDevices", "PrivateNetwork",
                    "ProtectKernelTunables", "ProtectKernelModules", "ProtectControlGroups", "RestrictNamespaces",
                    "RestrictRealtime", "LockPersonality", "MemoryDenyWriteExecute", "RestrictSUIDSGID"):
            self.assertEqual(service[f"Service.{key}"], ["yes"], key)
        for key in service:
            self.assertNotIn(key, ("Service.User", "Service.CapabilityBoundingSet"),
                             "root, with what the log's owner and group need")

    def test_the_package_installs_and_enables_them(self):
        rules = (PACKAGE / "debian" / "rules").read_text(encoding="utf-8")
        self.assertIn("install -D -m 0755 bin/update-resume $(PKG)/usr/libexec/boswas/update-resume", rules)
        for name in ("boswas-update-resume.service", "boswas-update-resume.timer"):
            self.assertIn(f"install -D -m 0644 systemd/{name} $(UNITS)/{name}", rules)
        # The timer is started when the package is installed; no service is.
        self.assertIn("\tdh_installsystemd boswas-update-resume.timer\n", rules)
        self.assertRegex(rules, r"dh_installsystemd --no-start --no-stop-on-upgrade [^\n]*\\\n"
                                r"\t\tboswas-recovery-key-rotate.service boswas-update-resume.service\n")
        script = (PACKAGE / "bin" / "update-resume").read_text(encoding="utf-8")
        self.assertTrue(script.startswith("#!/usr/bin/python3 -IB\n"))
        self.assertIn("from boswas_sysops.updatepause import main", script)

    def test_the_unit_as_a_program(self):
        """The module's main() as the unit runs it, in a process of its own: not root here, so it refuses."""
        if os.geteuid() == 0:
            self.skipTest("as root it would look at this machine's /etc/apt")
        done = subprocess.run([sys.executable, "-IB", "-c",
                               f"import sys; sys.path.insert(0, {str(PACKAGE)!r}); "
                               "from boswas_sysops.updatepause import main; sys.exit(main([]))"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 2)
        self.assertEqual(json.loads(done.stdout.splitlines()[-1])["code"], "INVALID_ARGUMENT")


if __name__ == "__main__":
    unittest.main()
