"""switch-user: a second sign-in screen only in front of the caller's own locked session."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sysops_fixtures import Harness  # noqa: E402

from boswas_sysops import cli, switchuser  # noqa: E402
from boswas_sysops.protocol import SysopsError  # noqa: E402
from boswas_sysops.runner import Completed  # noqa: E402

LOCKED_SESSION = "Id=3\nUser=1000\nSeat=seat0\nClass=user\nType=wayland\nRemote=no\nActive=yes\nLockedHint=yes\nState=active\n"


class SwitchUserTest(unittest.TestCase):
    def harness(self, session: str = LOCKED_SESSION, active: str = "3", states=("active", "inactive"),
                uid: int = 1000) -> Harness:
        h = Harness(cancellable=False, uid=uid)
        h.runner.on(("show-seat", "seat0"), Completed(0, active + "\n", ""))
        h.runner.on(("show-session",), Completed(0, session, ""))
        for slot, state in enumerate(states, start=1):
            h.runner.on(("show", f"boswas-switch-greeter@{slot}.service"), Completed(0, state + "\n", ""))
        return h

    def run_op(self, h: Harness, args=()):
        return cli.main(["switch-user", *args], ctx=h.ctx, euid=0, environ={"PKEXEC_UID": str(h.ctx.uid)}, stdin=False)

    def test_a_locked_session_gets_a_sign_in_screen_on_a_free_slot(self):
        h = self.harness()
        self.assertEqual(self.run_op(h), 0)
        result = h.kinds("result")[0]
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["data"], {"slot": 2, "session": "3"}, "slot 1 is in use")
        commands = h.runner.commands()
        self.assertIn(["/usr/bin/loginctl", "show-seat", "seat0", "--property=ActiveSession", "--value"], commands)
        self.assertIn("--property=LockedHint", commands[1])
        self.assertEqual(commands[1][:3], ["/usr/bin/loginctl", "show-session", "3"])
        self.assertEqual(commands[-1], ["/usr/bin/systemctl", "start", "--no-block", "boswas-switch-greeter@2.service"])

    def test_an_unlocked_session_gets_nothing(self):
        for change, why in (("LockedHint=yes", "LockedHint=no"), ("User=1000", "User=1001"), ("Remote=no", "Remote=yes"),
                            ("Type=wayland", "Type=tty"), ("Class=user", "Class=greeter"), ("Active=yes", "Active=no"),
                            ("Seat=seat0", "Seat=seat1")):
            h = self.harness(session=LOCKED_SESSION.replace(change, why))
            self.assertEqual(self.run_op(h), 2, why)
            self.assertEqual(h.kinds("result")[0]["code"], "NOT_ALLOWED", why)
            self.assertFalse(any("start" in c for c in h.runner.commands()), f"{why}: nothing is started")
        # LockedHint missing altogether (an older logind): refused.
        h = self.harness(session=LOCKED_SESSION.replace("LockedHint=yes\n", ""))
        self.assertEqual(self.run_op(h), 2)

    def test_no_session_in_front_or_a_strange_id_gets_nothing(self):
        for active in ("", "3; rm -rf /", "../1", "x" * 65):
            h = self.harness(active=active)
            self.assertEqual(self.run_op(h), 2, active)
            self.assertEqual(len(h.runner.commands()), 1, "nothing after the seat")
        h = self.harness()
        h.runner.handlers.insert(0, (("show-session",), Completed(1, "", "Failed")))
        self.assertEqual(self.run_op(h), 2)

    def test_four_sign_in_screens_at_most_and_a_failed_slot_is_reset(self):
        h = self.harness(states=("active", "activating", "active", "deactivating"))
        self.assertEqual(self.run_op(h), 3)
        self.assertEqual(h.kinds("result")[0]["code"], "LOCKED")
        h = self.harness(states=("failed",))
        self.assertEqual(self.run_op(h), 0)
        self.assertEqual(h.runner.commands()[-2:], [["/usr/bin/systemctl", "reset-failed", "boswas-switch-greeter@1.service"],
                                                    ["/usr/bin/systemctl", "start", "--no-block",
                                                     "boswas-switch-greeter@1.service"]])

    def test_arguments_are_refused(self):
        h = self.harness()
        self.assertEqual(self.run_op(h, ["--now"]), 2)
        self.assertEqual(h.kinds("result")[0]["code"], "INVALID_ARGUMENT")

    def test_properties_are_read_strictly(self):
        parsed = switchuser._properties("User=1000\nLockedHint=yes\nLockedHint=no\nEvil\nOther=1\n")
        self.assertEqual(parsed, {"User": "1000", "LockedHint": "yes"})
        with self.assertRaises(SysopsError):
            switchuser.check_front(parsed, None)


if __name__ == "__main__":
    unittest.main()
