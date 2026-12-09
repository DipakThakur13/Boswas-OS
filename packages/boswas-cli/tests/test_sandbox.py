"""boswas sandbox (ADR-0091): what the sandbox lets in, snapshots and undo."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boswas_cli import main, sandbox  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name)) / "home"
        self.project = self.home / "work" / "app"
        self.project.mkdir(parents=True)
        (self.project / "main.py").write_text("print('v1')\n")
        self.environ = {"HOME": str(self.home)}


class ArgvTest(Case):
    def argv(self, **kw):
        return sandbox.bwrap_argv(self.environ, str(self.project), ["claude"], **kw)

    def test_the_system_is_read_only_and_only_the_project_is_writable(self):
        argv = self.argv(exists=lambda p: False)
        self.assertEqual(argv[0], sandbox.BWRAP)
        self.assertEqual(argv[argv.index("--ro-bind") + 1:argv.index("--ro-bind") + 3], ["/", "/"])
        binds = [argv[i + 1] for i, a in enumerate(argv) if a == "--bind"]
        self.assertEqual(binds, [str(self.project)])
        tmpfs = [argv[i + 1] for i, a in enumerate(argv) if a == "--tmpfs"]
        self.assertEqual(set(tmpfs), {"/tmp", "/var/tmp", "/run/user", "/run/dbus", str(self.home)})
        self.assertLess(argv.index(str(self.home)), argv.index("--bind"), "home hidden before the project is bound")
        self.assertEqual(argv[-2:], ["--", "claude"])
        self.assertIn("--die-with-parent", argv)
        self.assertNotIn("--unshare-net", argv)
        for name in ("DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "SSH_AUTH_SOCK"):
            self.assertEqual(argv[argv.index(name) - 1], "--unsetenv")
        self.assertIn("--unshare-net", self.argv(network=False, exists=lambda p: False))

    def test_the_agents_settings_are_kept_when_they_exist(self):
        present = {str(self.home / ".claude"), str(self.home / ".local/bin"), "/srv/data"}
        argv = self.argv(keep=("/srv/data", "/nowhere"), exists=lambda p: p in present)
        pairs = [(argv[i], argv[i + 1]) for i, a in enumerate(argv) if a in ("--bind", "--ro-bind")]
        self.assertIn(("--bind", str(self.home / ".claude")), pairs)
        self.assertIn(("--ro-bind", str(self.home / ".local/bin")), pairs)
        self.assertIn(("--bind", "/srv/data"), pairs)
        self.assertNotIn(("--bind", "/nowhere"), pairs)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.bwrap_argv(self.environ, str(self.project), [])

    def test_which_projects(self):
        self.assertEqual(sandbox.check_project(self.environ, str(self.project)), str(self.project))
        for bad in (str(self.home), "/etc", str(self.home / "missing")):
            with self.assertRaises(sandbox.SandboxError, msg=bad):
                sandbox.check_project(self.environ, bad)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.check_project(self.environ, str(self.home / ".local"))  # would hold the snapshots
        (self.home / ".local").mkdir()
        with self.assertRaises(sandbox.SandboxError):
            sandbox.check_project(self.environ, str(self.home / ".local"))


class SnapshotTest(Case):
    def test_undo_puts_the_project_back_and_can_itself_be_undone(self):
        first = sandbox.take(self.environ, str(self.project), "before")
        (self.project / "main.py").write_text("print('v2')\n")
        (self.project / "new").mkdir()
        (self.project / "new" / "x").write_text("x")
        inode = self.project.stat().st_ino
        restored, before = sandbox.undo(self.environ, str(self.project))
        self.assertEqual(restored, first)
        self.assertEqual(sorted(os.listdir(self.project)), ["main.py"])
        self.assertEqual((self.project / "main.py").read_text(), "print('v1')\n")
        self.assertEqual(self.project.stat().st_ino, inode, "the same folder: shells inside it keep working")
        sandbox.undo(self.environ, str(self.project), before)
        self.assertEqual((self.project / "main.py").read_text(), "print('v2')\n")
        self.assertEqual((self.project / "new" / "x").read_text(), "x")
        self.assertEqual([n for n in os.listdir(self.project.parent) if "boswas-undo" in n], [])
        store = Path(sandbox.state_dir(self.environ))
        self.assertEqual(store.stat().st_mode & 0o777, 0o700)

    def test_a_failed_copy_leaves_the_project_as_it_was(self):
        sandbox.take(self.environ, str(self.project), "before")
        (self.project / "main.py").write_text("print('v2')\n")

        def failing(argv, **kw):
            subprocess.run(argv, **kw)                     # copies, then reports a failure
            return subprocess.CompletedProcess(argv, 1, "", "disk full")
        with self.assertRaises(sandbox.SandboxError):
            sandbox.undo(self.environ, str(self.project), run=failing)
        self.assertEqual(sorted(os.listdir(self.project)), ["main.py"])
        self.assertEqual((self.project / "main.py").read_text(), "print('v2')\n")
        self.assertEqual([n for n in os.listdir(self.project.parent) if "boswas-undo" in n], [])
        self.assertEqual(len(sandbox.snapshots(self.environ, str(self.project))), 1, "no snapshot for a failure")

    def test_limits_and_pruning(self):
        with self.assertRaises(sandbox.SandboxError):
            sandbox.take(self.environ, str(self.project), "big", limit=4)
        self.assertEqual(sandbox.snapshots(self.environ), [])
        with self.assertRaises(sandbox.SandboxError):
            sandbox.undo(self.environ, str(self.project))
        for i in range(sandbox.KEEP_SNAPSHOTS + 3):
            sandbox.take(self.environ, str(self.project), f"run {i}")
        found = sandbox.snapshots(self.environ, str(self.project))
        self.assertEqual(len(found), sandbox.KEEP_SNAPSHOTS)
        self.assertEqual(found[0]["reason"], f"run {sandbox.KEEP_SNAPSHOTS + 2}")
        with self.assertRaises(sandbox.SandboxError):
            sandbox.undo(self.environ, str(self.project), "no-such-id")


@unittest.skipUnless(os.access(sandbox.BWRAP, os.X_OK), "bubblewrap is not installed")
class RealRunTest(Case):
    def test_a_real_run(self):
        probe = subprocess.run([sandbox.BWRAP, "--ro-bind", "/", "/", "true"], capture_output=True)
        if probe.returncode != 0:
            self.skipTest("unprivileged user namespaces are not available here")
        script = ("echo v2 > main.py; touch /etc/boswas-sandbox-test 2>/dev/null && echo SYSTEM-WRITABLE; "
                  "ls -A \"$HOME\" | tr '\\n' ' '; echo; echo \"bus=$DBUS_SESSION_BUS_ADDRESS\"; "
                  "echo \"in=$BOSWAS_SANDBOX\"")
        environ = {**os.environ, **self.environ, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1/bus"}
        with mock.patch.dict(os.environ, environ, clear=True):
            code, ident = sandbox.run(os.environ, str(self.project), ["sh", "-c", "{ " + script + "; } > out.txt"])
        self.assertEqual(code, 0)
        text = (self.project / "out.txt").read_text()
        self.assertNotIn("SYSTEM-WRITABLE", text)
        self.assertEqual(text.splitlines()[0].split(), ["work"], "only the way to the project in the home folder")
        self.assertIn("bus=\n", text)
        self.assertIn(f"in={self.project}", text)
        self.assertEqual((self.project / "main.py").read_text(), "v2\n")
        self.assertIsNotNone(ident)
        sandbox.undo(self.environ, str(self.project))
        self.assertEqual((self.project / "main.py").read_text(), "print('v1')\n")


class CommandLineTest(Case):
    def boswas(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.environ), redirect_stdout(out), redirect_stderr(err):
            code = main.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_list_undo_and_refusals(self):
        code, out, _ = self.boswas("sandbox", "list", "--project", str(self.project))
        self.assertEqual(code, 0)
        self.assertIn("No snapshots", out)
        sandbox.take(self.environ, str(self.project), "before claude")
        code, out, _ = self.boswas("sandbox", "list", "--json", "--project", str(self.project))
        self.assertIn('"reason": "before claude"', out)
        code, out, _ = self.boswas("sandbox", "undo", "--project", str(self.project))
        self.assertEqual(code, 0)
        self.assertIn("is back as it was", out)
        code, _out, err = self.boswas("sandbox", "run", "--project", str(self.home), "--", "true")
        self.assertEqual(code, main.EXIT_USAGE)
        self.assertIn("inside your home folder", err)


if __name__ == "__main__":
    unittest.main()
