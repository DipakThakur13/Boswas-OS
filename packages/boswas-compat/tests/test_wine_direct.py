"""Direct Wine is denied outside the boswas-winapp sandbox unless policy allows it.

Run: python3 -B -m unittest discover -s tests   (in packages/boswas-compat)

What runs everywhere: the DIRECT_WINE policy key, the helper's decisions and
the exact apparmor_parser calls, refusal of non-root callers (also as the
unprivileged user nobody), the Wine version read without running Wine, and
the profile itself (what it attaches to, that it grants nothing, that the
sandbox's profile inherits instead of transitioning, and that it compiles).

The enforcement itself needs a kernel with AppArmor and root: with
BOSWAS_WINE_DIRECT_LIVE=1 on such a machine (the QEMU image test) the
profile is loaded and an unprivileged user's direct start of the Wine loader
must fail.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve()
PKG = HERE.parents[1]
REPO = HERE.parents[3]
sys.path.insert(0, str(PKG))

from boswas_compat import ops, paths, sandbox, winedirect  # noqa: E402
from boswas_compat.policy import Grants, Policy  # noqa: E402

PROFILE = REPO / "security/apparmor/boswas-wine-direct"
WINAPP_PROFILE = REPO / "compatibility/policies/apparmor/boswas-winapp"
UNIT = PKG / "systemd/boswas-wine-policy.service"
LOADERS = ("/usr/lib/wine/wine", "/usr/lib/wine/wine64", "/usr/lib/wine/wineserver32", "/usr/lib/wine/wineserver64")


class FakeRoot(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        env = mock.patch.dict(os.environ, {"BOSWAS_SYSROOT": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.write(paths.WINE_DIRECT_PROFILE_FILE, PROFILE.read_text())
        self.write("/sys/module/apparmor/parameters/enabled", "Y\n")
        self.policy("")

    def write(self, rel, text):
        path = self.root / rel.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def policy(self, extra, managed=None):
        self.write(paths.POLICY_FILE, 'REQUIRE_APPARMOR="yes"\n' + extra)
        if managed is not None:
            self.write(paths.MANAGED_POLICY_FILE, 'REQUIRE_APPARMOR="yes"\n' + managed)

    def loaded(self, mode="enforce"):
        self.write("/sys/kernel/security/apparmor/profiles",
                   f"boswas-winapp (enforce)\nboswas-wine-direct ({mode})\n" if mode else "boswas-winapp (enforce)\n")


class PolicyTests(FakeRoot):
    def test_direct_wine_is_denied_unless_allowed(self):
        self.assertFalse(Policy.load().direct_wine, "missing key: denied")
        self.policy('DIRECT_WINE="allow"\n')
        self.assertTrue(Policy.load().direct_wine)
        self.assertEqual(Policy.load().to_dict()["direct_wine"], "allow")
        self.policy('DIRECT_WINE="yes please"\n')
        policy = Policy.load()
        self.assertFalse(policy.direct_wine, "an invalid value is the restrictive one")
        self.assertTrue(any("DIRECT_WINE" in p for p in policy.problems))
        # A managed (Control Plane) policy decides instead of the local file.
        self.policy('DIRECT_WINE="allow"\n', managed='DIRECT_WINE="deny"\n')
        self.assertFalse(Policy.load().direct_wine)


class HelperTests(FakeRoot):
    def run_helper(self, *args, euid=0):
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            return subprocess.CompletedProcess(argv, 0, "", "")
        out = io.StringIO()
        with mock.patch.object(os, "geteuid", return_value=euid), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = winedirect.main(list(args), run=run)
        return code, calls, out.getvalue()

    def test_denied_by_default_loads_the_profile(self):
        code, calls, out = self.run_helper()
        self.assertEqual(code, 0, out)
        self.assertEqual(calls[0][0], ["/usr/sbin/apparmor_parser", "--replace", "--skip-cache",
                                       "/usr/share/boswas/compat/apparmor/boswas-wine-direct"])
        self.assertEqual(calls[0][1]["env"]["PATH"], "/usr/sbin:/usr/bin:/sbin:/bin")
        self.assertIn("direct Wine is denied", out)
        self.loaded()
        self.assertEqual(self.run_helper()[1][0][0][1], "--replace", "loaded again: the file may have changed")

    def test_allowed_by_policy_unloads_the_profile(self):
        self.policy('DIRECT_WINE="allow"\n')
        self.loaded()
        code, calls, out = self.run_helper()
        self.assertEqual(code, 0)
        self.assertEqual(calls[0][0], ["/usr/sbin/apparmor_parser", "--remove",
                                       "/usr/share/boswas/compat/apparmor/boswas-wine-direct"])
        self.loaded(None)
        code, calls, out = self.run_helper()
        self.assertEqual((code, calls), (0, []))
        self.assertIn("nothing to do", out)

    def test_without_apparmor_nothing_is_run(self):
        self.write("/sys/module/apparmor/parameters/enabled", "N\n")
        self.assertEqual(self.run_helper()[1], [])
        self.assertEqual(winedirect.action(winedirect.State(False, True, None, False)), "none", "no profile file")

    def test_check_and_refusals(self):
        code, calls, out = self.run_helper("--check", euid=1000)
        self.assertEqual((code, calls), (0, []))
        self.assertEqual(out.strip(), "DIRECT_WINE=deny apparmor=yes profile=not loaded action=load")
        code, calls, out = self.run_helper(euid=1000)
        self.assertEqual((code, calls), (4, []))
        self.assertEqual(self.run_helper("--force")[0], 2)

    def test_a_failing_apparmor_parser_is_reported(self):
        def run(argv, **kw):
            return subprocess.CompletedProcess(argv, 1, "", "AppArmor parser error")
        err = io.StringIO()
        with mock.patch.object(os, "geteuid", return_value=0), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(winedirect.main([], run=run), 1)
        self.assertIn("apparmor_parser failed", err.getvalue())

    @unittest.skipUnless(os.geteuid() == 0 and shutil.which("setpriv"), "needs root to drop to nobody")
    def test_the_installed_helper_refuses_an_unprivileged_user(self):
        program = PKG / "bin/boswas-wine-policy"
        with tempfile.TemporaryDirectory() as tmp:
            # The installed program reads the module from /usr/lib/boswas/python; point it here.
            copy = Path(tmp) / "boswas-wine-policy"
            copy.write_text(program.read_text().replace('"/usr/lib/boswas/python"', repr(str(Path(tmp) / "py"))))
            shutil.copytree(PKG / "boswas_compat", Path(tmp) / "py/boswas_compat")
            for path in [Path(tmp), *Path(tmp).rglob("*")]:
                path.chmod(0o755 if path.is_dir() or path == copy else 0o644)
            proc = subprocess.run(["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
                                   sys.executable, "-IB", str(copy)], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 4, proc.stderr)
        self.assertIn("must run as root", proc.stderr)


class WineVersionTests(FakeRoot):
    def test_the_version_comes_from_the_package_database_not_from_running_wine(self):
        marker = self.root / "executed"
        loader = self.write("/usr/lib/wine/wine64", f"#!/bin/sh\ntouch {marker}\necho wine-9.0\n")
        loader.chmod(0o755)
        self.write(paths.DPKG_STATUS, "Package: wine\nStatus: install ok installed\nVersion: 10.0~repack-6\n\n"
                                      "Package: wine64\nStatus: install ok installed\nArchitecture: amd64\n"
                                      "Version: 10.0~repack-6+b1\nDescription: Windows API\n x\n")
        ctx = mock.Mock()
        self.assertEqual(ops.wine_version(ctx), "wine-10.0 (Debian 10.0~repack-6+b1)")
        self.assertFalse(marker.exists(), "Wine was not run outside the sandbox")
        self.write(paths.DPKG_STATUS, "Package: wine64\nStatus: deinstall ok config-files\nVersion: 10.0-1\n")
        self.assertIsNone(ops.wine_version(ctx))


class ProfileTests(unittest.TestCase):
    def rules(self) -> list[str]:
        text = PROFILE.read_text()
        header = re.search(r"(?m)^profile .* \{$", text)
        body = text[header.end():].rsplit("}", 1)[0]
        return [line.strip() for line in body.splitlines() if line.strip() and not line.strip().startswith("#")]

    def test_the_profile_attaches_to_the_wine_loaders_and_grants_nothing(self):
        header = re.search(r"^profile (\S+) (\S+) \{$", PROFILE.read_text(), re.M)
        self.assertEqual(header.group(1), "boswas-wine-direct")
        names = re.fullmatch(r"/usr/lib/wine/\{(.*)\}", header.group(2)).group(1).split(",")
        self.assertEqual(sorted(f"/usr/lib/wine/{n}" for n in names), sorted(LOADERS))
        self.assertEqual(self.rules(), ["/dev/null rw,", "/dev/tty rw,", "/dev/pts/[0-9]* rw,"])
        text = "\n".join(self.rules())
        self.assertNotRegex(text, r"\bx\b|ix|px|ux|cx|include|capability|network|/usr/lib|/lib/|\bm\b")
        self.assertNotIn("flags=", PROFILE.read_text().split("{", 1)[0], "enforce mode, no complain or unconfined")

    def test_the_sandbox_profile_inherits_so_sandboxed_wine_never_enters_it(self):
        text = WINAPP_PROFILE.read_text()
        for loader in ("/usr/lib/wine/wine64", "/usr/lib/wine/wine", "/usr/lib/wine/wineserver64"):
            self.assertRegex(text, rf"(?m)^\s*{re.escape(loader)} mrix,$")
        self.assertRegex(text, rf"(?m)^profile boswas-winapp {re.escape(paths.RUNNER)} ")

    def test_the_sandbox_profile_attaches_only_where_the_runner_exists_inside_the_sandbox(self):
        """Security review, round 8 (office-release finding 2): the profile attached to the installed runner, so
        anyone could run /usr/lib/boswas/compat/winapp-exec on the host, enter boswas-winapp and start Wine with
        "ix", past boswas-wine-direct and past the sandbox. Now it attaches only to a path that bubblewrap
        creates inside the sandbox, and the installed file is not there."""
        header = re.search(r"(?m)^profile boswas-winapp (\S+) flags=\(attach_disconnected\) \{$",
                           WINAPP_PROFILE.read_text())
        self.assertIsNotNone(header)
        attachment = header.group(1)
        self.assertEqual(attachment, paths.RUNNER)
        self.assertNotEqual(attachment, paths.RUNNER_FILE)
        # On the host the attachment path lies below /run, which only root can write, in a directory nothing on
        # the host creates; the package installs the runner elsewhere and nothing below /run.
        self.assertEqual(attachment, "/run/boswas-winapp/winapp-exec")
        rules = (PKG / "debian/rules").read_text()
        self.assertIn(f"$(PKG){paths.RUNNER_FILE}", rules)
        self.assertNotIn("$(PKG)/run", rules)
        self.assertNotIn(paths.RUNNER_FILE + " ", WINAPP_PROFILE.read_text().split("{", 1)[1],
                         "no rule of the profile names the installed runner")
        # The sandbox binds the installed runner read-only at the attachment path and starts it there.
        session = sandbox.HostSession(uid=4242, username="u", home=Path("/home/u"))
        argv = sandbox.build_command(app_id="com.example.app", appdir=Path("/home/u/app"), session=session,
                                     grants=Grants(), runtime=sandbox.Runtime(),
                                     command=["/usr/lib/wine/wine64", "app.exe"])
        binds = [argv[i:i + 3] for i, a in enumerate(argv) if a in ("--bind", "--ro-bind", "--dev-bind")]
        self.assertIn(["--ro-bind", paths.RUNNER_FILE, paths.RUNNER], binds)
        self.assertEqual(argv[argv.index("--") + 1:], [paths.RUNNER, "/usr/lib/wine/wine64", "app.exe"])

    def test_the_runner_started_on_the_host_refuses(self):
        """Unconfined (as it is on the host now), the runner starts nothing: REQUIRE_APPARMOR."""
        runner = REPO / "compatibility/runners/winapp-exec"
        proc = subprocess.run(["sh", str(runner), "/bin/echo", "started"], capture_output=True, text=True,
                              check=False, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(proc.returncode, 77, proc.stderr)
        self.assertNotIn("started", proc.stdout)
        self.assertIn("refused", proc.stderr)

    def test_the_profiles_say_what_they_do_not_guard(self):
        text = PROFILE.read_text()
        for words in ("not a", "security boundary", "dynamic loader", "user namespaces", "copied"):
            self.assertIn(words, text)

    def test_the_unit_runs_the_helper_before_logins_with_one_capability(self):
        unit = UNIT.read_text()
        for line in ("Type=oneshot", "ExecStart=/usr/lib/boswas/compat/boswas-wine-policy", "After=apparmor.service",
                     "Before=systemd-user-sessions.service cron.service atd.service",
                     "CapabilityBoundingSet=CAP_MAC_ADMIN", "NoNewPrivileges=yes", "PrivateNetwork=yes",
                     "WantedBy=multi-user.target"):
            self.assertIn(line + "\n", unit)
        rules = (PKG / "debian/rules").read_text()
        self.assertIn("$(SHARE)/apparmor/boswas-wine-direct", rules)
        self.assertNotIn("etc/apparmor.d/boswas-wine-direct", rules, "not loaded by apparmor.service at boot")
        prerm = (PKG / "debian/boswas-compat.prerm").read_text()
        # By name, found on dpkg's PATH (lintian: command-with-path-in-maintainer-script).
        self.assertIn('\tapparmor_parser --remove "$profile" || true', prerm)
        self.assertIn("command -v apparmor_parser", prerm)

    def test_logins_cron_and_at_always_wait_for_the_policy(self):
        """Security review, round 8: the ordering was only Before= in this unit (no effect if it is not in the same
        start-up transaction) and cron, whose @reboot jobs run users' programs, was not ordered after it.
        Drop-ins pull it in and order those units after it; Wants=, so a failure does not lock everyone out."""
        drop_in = (PKG / "systemd/boswas-wine-policy-order.conf").read_text()
        lines = [line for line in drop_in.splitlines() if line and not line.startswith("#")]
        self.assertEqual(lines, ["[Unit]", "Wants=boswas-wine-policy.service", "After=boswas-wine-policy.service"])
        rules = (PKG / "debian/rules").read_text()
        self.assertIn("for unit in systemd-user-sessions cron atd; do", rules)
        self.assertIn("install -D -m 0644 systemd/boswas-wine-policy-order.conf \\\n"
                      "\t\t\t$(PKG)/usr/lib/systemd/system/$$unit.service.d/boswas-wine-policy.conf", rules)

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze is not installed")
    def test_the_unit_files_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("boswas-wine-policy.service",):
                shutil.copy(PKG / "systemd" / name, Path(tmp) / name)
            proc = subprocess.run(["systemd-analyze", "verify", "--man=no", str(Path(tmp) / UNIT.name)],
                                  capture_output=True, text=True, check=False)
        problems = [line for line in proc.stderr.splitlines()
                    if UNIT.name in line and "boswas-wine-policy is not executable" not in line
                    and "Command /usr/lib/boswas/compat/boswas-wine-policy" not in line]
        self.assertEqual(problems, [])

    @unittest.skipUnless(shutil.which("apparmor_parser") and Path("/etc/apparmor.d/tunables/global").is_file(),
                         "apparmor_parser and the AppArmor base files are not installed")
    def test_the_profiles_compile(self):
        args = ["apparmor_parser", "-Q", "-K", "-T", "--base", "/etc/apparmor.d"]
        features = Path("/usr/share/apparmor-features/features")
        if features.is_file():
            args += ["--features-file", str(features)]
        for profile in (PROFILE, WINAPP_PROFILE):
            proc = subprocess.run(args + [str(profile)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, f"{profile.name}: {proc.stderr}")


@unittest.skipUnless(os.environ.get("BOSWAS_WINE_DIRECT_LIVE") == "1" and os.geteuid() == 0
                     and Path("/sys/kernel/security/apparmor/profiles").exists()
                     and Path("/usr/lib/wine/wine64").exists(),
                     "live check: set BOSWAS_WINE_DIRECT_LIVE=1 as root on a machine with AppArmor and Wine")
class LiveEnforcementTests(unittest.TestCase):
    def test_an_unprivileged_user_cannot_start_wine_directly(self):
        subprocess.run(["apparmor_parser", "--replace", "--skip-cache", str(PROFILE)], check=True)
        proc = subprocess.run(["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
                               "/usr/lib/wine/wine64", "--version"], capture_output=True, text=True, check=False,
                              env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("wine-", proc.stdout)
        self.assertRegex(proc.stderr, r"Permission denied|cannot open shared object")


if __name__ == "__main__":
    unittest.main()
