"""boswas-compat-report: one row per installer, with a stand-in boswas-winapp and a stand-in private desktop, and
with the real boswas-winapp on a Windows program built with mingw-w64 (when the cross compiler is installed).

Run: python3 -m unittest discover -s tests
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[1]))

from test_boswas_compat import COMPAT  # noqa: E402

from boswas_compat import report  # noqa: E402

FAKE_WINAPP = r'''
import json, os, sys
args = sys.argv[1:]
assert args[0] == "--json", args
command = args[1]
state = os.environ["FAKE_STATE"]
mode = os.environ.get("FAKE_MODE", "ok")
with open(os.path.join(state, "calls.log"), "a") as log:
    log.write(json.dumps(args) + "\n")
def out(doc, code=0):
    sys.stdout.write(json.dumps(doc))
    sys.exit(code)
if command == "inspect":
    allowed = mode != "refused"
    out({"installer": {"file": os.path.basename(args[2]), "kind": "inno"}, "architecture": {"detected": "x86_64"},
         "decision": {"allowed": allowed, "message": "" if allowed else "unlisted applications are not allowed"}},
        0 if allowed else 3)
if command == "install":
    if mode == "install-fails":
        out({"error": {"code": "FAILED", "message": "the installer exited with code 2"}}, 1)
    prefix = os.path.join(state, "prefix")
    os.makedirs(os.path.join(prefix, "drive_c/windows/system32/drivers"), exist_ok=True)
    with open(os.path.join(prefix, "drive_c/windows/system32/drivers/mountmgr.sys"), "wb") as f:
        f.write(b"MZ" + b"\0" * 62 + b"Wine builtin DLL")
    if mode == "driver":
        os.makedirs(os.path.join(prefix, "drive_c/Program Files/Guard"), exist_ok=True)
        with open(os.path.join(prefix, "drive_c/Program Files/Guard/guard.sys"), "wb") as f:
            f.write(b"MZ" + b"\0" * 200)
    out({"application": {"id": args[4], "name": args[6], "launch": "C:\\Program Files\\App\\app.exe"}})
if command == "status":
    out({"application": {"id": args[2]}, "paths": {"prefix": os.path.join(state, "prefix")}})
if command == "launch":
    assert os.environ.get("WAYLAND_DISPLAY") == "wayland-test", os.environ.get("WAYLAND_DISPLAY")
    if mode == "crash":
        sys.exit(5)
    if mode != "no-window":
        open(os.path.join(state, "window"), "w").close()
    import time
    time.sleep(4)
    sys.exit(0)
if command in ("stop", "remove"):
    out({"application": args[2]})
if command == "runtime":
    out({"wine": {"available": True, "version": "wine-10.0"}})
out({"error": "unknown command"}, 2)
'''


class FakeDesktop:
    """The private desktop: a window appears once the stand-in launch made its marker file."""

    instances = []

    def __init__(self, state: Path):
        self.state = state
        self.started = self.stopped = False
        FakeDesktop.instances.append(self)

    def start(self):
        self.started = True

    def environ(self, base):
        return dict(base, WAYLAND_DISPLAY="wayland-test", XDG_RUNTIME_DIR=str(self.state))

    def windows(self):
        if (self.state / "window").exists():
            return [{"id": 1, "app_id": "app.exe", "title": "Accounts 2026 \x1b[31m– Main"}]
        return []

    def screenshot(self, path):
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n")
        return True

    def stop(self):
        self.stopped = True


class ReportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.out = self.tmp / "report"
        self.out.mkdir()
        program = self.tmp / "boswas-winapp"
        program.write_text(f"#!{sys.executable}\n" + FAKE_WINAPP, encoding="utf-8")
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
        self.program = str(program)
        self.installer = self.tmp / "TallyPrime_Setup_5.1.exe"
        self.installer.write_bytes(b"MZ" + b"\0" * 1000)
        FakeDesktop.instances.clear()

    def run_kit(self, mode="ok", **options):
        winapp = report.WinApp(self.program, dict(os.environ, FAKE_STATE=str(self.state), FAKE_MODE=mode))
        return report.test_installer(self.installer, self.out, winapp, desktop_factory=lambda: FakeDesktop(self.state),
                                     wait=options.pop("wait", 10), **options)

    def calls(self):
        return [json.loads(line) for line in (self.state / "calls.log").read_text().splitlines()]

    def test_a_working_application(self):
        row = self.run_kit()
        self.assertEqual(row.name, "TallyPrime")
        self.assertTrue(row.app_id.startswith("local.compat-report-tallyprime-"))
        self.assertTrue(row.installed and row.started and row.window)
        self.assertEqual(row.window_titles, ["Accounts 2026 [31m– Main"])
        self.assertTrue((self.out / row.screenshot).is_file())
        self.assertEqual(row.kernel_drivers, [], "Wine's own drivers are not the application's")
        self.assertEqual(row.verdict, "works (window shown)")
        self.assertEqual([c[1] for c in self.calls()], ["inspect", "install", "status", "launch", "stop", "remove"])
        install = self.calls()[1]
        self.assertEqual(install[2:7], [str(self.installer), "--id", row.app_id, "--name", "TallyPrime"])
        self.assertNotIn("--interactive", install)
        self.assertTrue(FakeDesktop.instances[0].stopped)
        report.write_report(self.out, [report.asdict(row)], {"system": "Boswas OS", "wine": "Wine 10.0",
                                                             "updated": "now"})
        page = (self.out / "report.html").read_text()
        self.assertIn("works (window shown)", page)
        self.assertNotIn("<script", page)
        self.assertNotIn("\x1b", page)
        self.assertEqual(report.load_rows(self.out)[0]["name"], "TallyPrime")

    def test_refused_failed_driver_no_window_and_crash(self):
        row = self.run_kit("refused")
        self.assertEqual(row.verdict, "refused by policy")
        self.assertIn("unlisted applications are not allowed", row.notes[0])
        self.assertEqual([c[1] for c in self.calls()], ["inspect"], "nothing is installed")
        row = self.run_kit("install-fails")
        self.assertEqual(row.verdict, "does not install")
        self.assertIn("the installer exited with code 2", row.notes[0])
        row = self.run_kit("driver")
        self.assertEqual(row.kernel_drivers, ["Program Files/Guard/guard.sys"])
        self.assertEqual(row.verdict, "needs a kernel driver")
        shutil.rmtree(self.state / "prefix")
        (self.state / "window").unlink()
        row = self.run_kit("no-window", wait=2)
        self.assertFalse(row.window)
        self.assertEqual(row.verdict, "starts, no window")
        self.assertIn("No window appeared", row.notes[-1])
        row = self.run_kit("crash", wait=5)
        self.assertEqual(row.verdict, "does not start")
        self.assertIn("exit code 5", row.notes[-1])
        row = self.run_kit("ok", keep=True, interactive=True)
        self.assertIn("--interactive", [c for c in self.calls() if c[1] == "install"][-1])
        self.assertNotEqual(self.calls()[-1][1], "remove")
        self.assertIn("Kept installed", row.notes[-1])

    def test_names_and_installers(self):
        self.assertEqual(report.app_name(Path("Zoom_Installer-x64.exe")), "Zoom")
        self.assertEqual(report.app_name(Path("setup.exe")), "setup", "a name that is only noise stays")
        self.assertEqual(report.app_name(Path("setup.exe"), "Busy Accounting"), "Busy Accounting")
        with self.assertRaises(report.ReportError):
            report.app_name(Path("a.exe"), "$(reboot)")
        with self.assertRaises(report.ReportError):
            report.check_installer(str(self.tmp / "missing.exe"))
        (self.tmp / "notes.txt").write_text("x")
        with self.assertRaises(report.ReportError):
            report.check_installer(str(self.tmp / "notes.txt"))

    def test_the_command_line(self):
        environ = dict(os.environ, FAKE_STATE=str(self.state))
        listing = self.tmp / "apps.txt"
        listing.write_text(f"# my top applications\n{self.installer}\tTally\n{self.tmp / 'missing.exe'}\n")
        code = None
        old = report.WINAPP, report.PrivateDesktop
        try:
            report.WINAPP = self.program
            report.PrivateDesktop = lambda: FakeDesktop(self.state)
            if os.geteuid() == 0:
                self.assertEqual(report.main(["--list", str(listing)]), 4, "never as root")
                return
            os.environ.update(environ)
            code = report.main(["--list", str(listing), "--out", str(self.out), "--wait", "5"])
        finally:
            report.WINAPP, report.PrivateDesktop = old
        self.assertEqual(code, 1, "one installer could not be tested")
        rows = json.loads((self.out / "report.json").read_text())["rows"]
        self.assertEqual([r["name"] for r in rows], ["Tally"])


class UntrustedFilesTest(unittest.TestCase):
    """Security review, round 8 (office-release finding 4): what the application under test can write."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_a_fifo_or_a_link_named_sys_is_skipped(self):
        drivers = self.tmp / "prefix/drive_c/windows/system32/drivers"
        drivers.mkdir(parents=True)
        (drivers / "real.sys").write_bytes(b"MZ" + b"\0" * 100)
        os.mkfifo(drivers / "hang.sys")                       # a raw syscall from the Windows program
        outside = self.tmp / "private-user-file"
        outside.write_bytes(b"MZ user data")
        (drivers / "link.sys").symlink_to(outside)
        found: list = []
        worker = threading.Thread(target=lambda: found.append(report.kernel_drivers(str(self.tmp / "prefix"))),
                                  daemon=True)
        worker.start()
        worker.join(10)
        self.assertFalse(worker.is_alive(), "the report hung on a FIFO")
        self.assertEqual(found, [["windows/system32/drivers/real.sys"]])

    def test_the_screenshot_is_taken_in_private_and_copied_without_following_links(self):
        desktop = report.PrivateDesktop("/nonexistent-compositor")
        self.addCleanup(lambda: shutil.rmtree(desktop.run_dir, ignore_errors=True))
        asked = []

        def call(command, **values):
            asked.append(values["path"])
            Path(values["path"]).write_bytes(b"\x89PNG\r\n\x1a\npicture")
            return {"ok": True}
        desktop.call = call
        out = self.tmp / "report"
        out.mkdir()
        victim = self.tmp / "victim"
        victim.write_bytes(b"precious")
        shot = out / "App-12345678.png"
        shot.symlink_to(victim)                             # left in a folder the sandbox could write
        self.assertTrue(desktop.screenshot(str(shot)))
        self.assertEqual(os.path.dirname(asked[0]), desktop.run_dir, "the compositor writes only in private")
        self.assertEqual(stat.S_IMODE(os.stat(desktop.run_dir).st_mode), 0o700)
        self.assertEqual(victim.read_bytes(), b"precious", "the link was not written through")
        self.assertFalse(shot.is_symlink())
        self.assertEqual(shot.read_bytes(), b"\x89PNG\r\n\x1a\npicture")
        self.assertEqual(stat.S_IMODE(shot.stat().st_mode), 0o644)
        self.assertEqual(os.listdir(desktop.run_dir), [], "the private copy is removed")
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["App-12345678.png"], "no temporary file is left")

    def test_report_files_replace_links_instead_of_writing_through_them(self):
        out = self.tmp / "report"
        out.mkdir()
        victim = self.tmp / "victim"
        victim.write_text("precious")
        (out / report.REPORT_JSON).symlink_to(victim)
        report.write_report(out, [], {"system": "Boswas OS", "wine": "Wine 10", "updated": "now"})
        self.assertEqual(victim.read_text(), "precious")
        self.assertFalse((out / report.REPORT_JSON).is_symlink())
        self.assertEqual(json.loads((out / report.REPORT_JSON).read_text())["rows"], [])


@unittest.skipUnless(os.environ.get("BOSWAS_TEST_COMPOSITOR") and shutil.which("foot"),
                     "set BOSWAS_TEST_COMPOSITOR to a boswas-compositor binary (and install foot)")
class RealPrivateDesktopTest(unittest.TestCase):
    """The private desktop with the real compositor on its headless backend, and a real Wayland program (foot)."""

    def test_a_window_is_seen_and_pictured(self):
        desktop = report.PrivateDesktop(os.environ["BOSWAS_TEST_COMPOSITOR"], "1280x800")
        self.addCleanup(desktop.stop)
        desktop.start()
        self.assertTrue(os.stat(desktop.run_dir).st_mode & 0o777 == 0o700)
        program = subprocess.Popen(["foot", "-T", "Accounts 2026", "sh", "-c", "echo Hello; sleep 30"],
                                   env=desktop.environ(dict(os.environ)), stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(program.wait)
        self.addCleanup(program.kill)
        windows = []
        for _ in range(60):
            windows = desktop.windows()
            if windows:
                break
            time.sleep(0.25)
        self.assertTrue(windows, "no window appeared")
        self.assertIn("Accounts 2026", [w.get("title") for w in windows])
        shot = Path(desktop.run_dir).parent / f"{Path(desktop.run_dir).name}.png"
        self.addCleanup(lambda: shot.unlink(missing_ok=True))
        time.sleep(1)
        self.assertTrue(desktop.screenshot(str(shot)))
        self.assertEqual(shot.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        keep = os.environ.get("BOSWAS_TEST_SHOTS")
        if keep:
            shutil.copy(shot, Path(keep) / "compat-report-private-desktop.png")


@unittest.skipUnless(shutil.which("x86_64-w64-mingw32-gcc"), "mingw-w64 is not installed")
class RealWinAppTest(unittest.TestCase):
    """The real boswas-winapp CLI on a tiny Windows program: inspected as x86_64; this computer has no Wine, so the
    installation is refused and the row says why."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        source = self.tmp / "hello.c"
        source.write_text('#include <windows.h>\nint WINAPI WinMain(HINSTANCE a, HINSTANCE b, LPSTR c, int d) '
                          '{ MessageBoxA(NULL, "Hello from Boswas", "Hello", MB_OK); return 0; }\n')
        self.exe = self.tmp / "Hello-Setup.exe"
        subprocess.run(["x86_64-w64-mingw32-gcc", "-mwindows", "-o", str(self.exe), str(source)], check=True,
                       timeout=120)
        root = self.tmp / "root"
        share = root / "usr/share/boswas/compat"
        share.mkdir(parents=True)
        shutil.copy(COMPAT / "wine/runtime.conf", share / "runtime.conf")
        shutil.copy(COMPAT / "installers/types.json", share / "installers.json")
        shutil.copy(COMPAT / "prefixes/defaults.reg", share / "prefix-defaults.reg")
        (share / "manifests").mkdir()
        (root / "etc/boswas/compat/manifests").mkdir(parents=True)
        (root / "etc/boswas/compat/policy.conf").write_text((COMPAT / "policies/policy.conf").read_text())
        (self.tmp / "home").mkdir()
        wrapper = self.tmp / "boswas-winapp"
        wrapper.write_text(f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {str(HERE.parents[1])!r})\n"
                           "from boswas_compat.cli import main\nsys.exit(main())\n")
        wrapper.chmod(0o755)
        self.winapp = report.WinApp(str(wrapper), dict(os.environ, BOSWAS_SYSROOT=str(root),
                                                       BOSWAS_WINAPP_HOME=str(self.tmp / "home")))

    def test_inspected_then_refused_without_wine(self):
        out = self.tmp / "out"
        out.mkdir()
        row = report.test_installer(self.exe, out, self.winapp, desktop_factory=lambda: FakeDesktop(self.tmp),
                                    wait=1)
        self.assertEqual(row.architecture, "x86_64")
        self.assertEqual(row.name, "Hello")
        self.assertFalse(row.installed)
        self.assertEqual(row.verdict, "does not install")
        self.assertTrue(row.notes and "Installation failed" in row.notes[0], row.notes)


if __name__ == "__main__":
    unittest.main()
