"""boswas desktop (ADR-0095): the agent's private desktop, its keys, and whose applications are read."""

from __future__ import annotations

import io
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boswas_cli import agentdesk, main  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.environ = {"XDG_RUNTIME_DIR": str(self.root), "HOME": str(self.root), "WAYLAND_DISPLAY": "wayland-0",
                        "DISPLAY": ":0", "PATH": "/usr/bin"}


class KeysTest(unittest.TestCase):
    def test_a_combination_presses_modifiers_first_and_releases_them_last(self):
        self.assertEqual(agentdesk.key_events("ctrl+s"), [(29, True), (31, True), (31, False), (29, False)])
        self.assertEqual(agentdesk.key_events("alt+F4"), [(56, True), (62, True), (62, False), (56, False)])
        self.assertEqual(agentdesk.key_events("Return"), [(28, True), (28, False)])

    def test_capitals_and_symbols_are_typed_with_shift(self):
        self.assertEqual(agentdesk.key_events("A"), [(42, True), (30, True), (30, False), (42, False)])
        self.assertEqual(agentdesk.key_events("*"), [(42, True), (9, True), (9, False), (42, False)])

    def test_text_becomes_presses_and_releases(self):
        events = agentdesk.text_events("Hi 1\n")
        self.assertEqual([c for c, down in events if down], [42, 35, 23, 57, 2, 28])
        self.assertEqual(sum(1 for _, down in events if down), sum(1 for _, down in events if not down))

    def test_what_a_us_keyboard_cannot_type_is_refused(self):
        for bad in ("hyper+a", "ctrl+", "F13"):
            with self.assertRaises(agentdesk.DesktopError):
                agentdesk.key_events(bad)
        with self.assertRaises(agentdesk.DesktopError):
            agentdesk.text_events("café")


class SizeTest(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(agentdesk.parse_size("1280x800"), (1280, 800))
        for bad in ("big", "100x100", "9000x9000", "1280"):
            with self.assertRaises(agentdesk.DesktopError):
                agentdesk.parse_size(bad)


class ProcessesTest(Case):
    def _proc(self, table):
        for pid, parent in table.items():
            (self.root / "proc" / str(pid)).mkdir(parents=True)
            (self.root / "proc" / str(pid) / "stat").write_text(f"{pid} (a (b) c) S {parent} 1 1\n")
        (self.root / "proc" / "self").mkdir()
        return str(self.root / "proc")

    def test_only_the_started_programs_and_their_children_are_read(self):
        proc = self._proc({10: 1, 11: 10, 12: 11, 20: 1, 21: 20})
        self.assertEqual(agentdesk.descendants([10], proc), {10, 11, 12})
        self.assertEqual(agentdesk.descendants([], proc), set())


class StartTest(Case):
    def test_programs_get_the_private_display_and_never_the_persons(self):
        state = {"display": "boswas-agent-abc123"}
        env = agentdesk.program_env(self.environ, state)
        self.assertEqual(env["WAYLAND_DISPLAY"], "boswas-agent-abc123")
        self.assertNotIn("DISPLAY", env)
        self.assertEqual(env["QT_LINUX_ACCESSIBILITY_ALWAYS_ON"], "1")

    def test_the_compositor_runs_headless_trusting_only_its_own_clients_in_a_private_folder(self):
        seen = {}
        compositor = self.root / "boswas-compositor"     # the package build has no compositor installed
        compositor.write_text("#!/bin/sh\n", encoding="utf-8")
        compositor.chmod(0o755)

        class Dead:
            pid = 999_999_999

            def poll(self):
                return 1

        def popen(argv, env, **_):
            seen["argv"], seen["env"] = argv, env
            return Dead()

        with mock.patch.object(agentdesk, "COMPOSITOR", str(compositor)), self.assertRaises(agentdesk.DesktopError):
            agentdesk.start(self.environ, "800x600", popen=popen, wait=0.5)
        argv = seen["argv"]
        self.assertEqual(argv[:3], [str(compositor), "--backend", "headless"])
        for flag in ("--no-shell", "--test-input", "--config"):
            self.assertIn(flag, argv)
        self.assertTrue(argv[argv.index("--socket") + 1].startswith("boswas-agent-"))
        self.assertNotIn("WAYLAND_DISPLAY", seen["env"])
        folder = Path(agentdesk.state_dir(self.environ))
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertIn('privileged_protocols = "all"', (folder / "compositor.toml").read_text())
        self.assertFalse((folder / "state.json").exists())

    def test_without_a_session_nothing_starts(self):
        with self.assertRaises(agentdesk.DesktopError):
            agentdesk.state_dir({})

    def test_nothing_is_done_without_a_running_desktop(self):
        for call in (lambda: agentdesk.windows(self.environ), lambda: agentdesk.click(self.environ, 1, 1),
                     lambda: agentdesk.run(self.environ, ["true"])):
            with self.assertRaises(agentdesk.DesktopError):
                call()
        self.assertFalse(agentdesk.stop(self.environ))


class FakeCompositor(Case):
    """A control socket that answers like the compositor and remembers what it was sent."""

    def setUp(self):
        super().setUp()
        self.sent = []
        path = str(self.root / "control.sock")
        server = socket.socket(socket.AF_UNIX)
        server.bind(path)
        server.listen(16)
        self.addCleanup(server.close)

        def serve():
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                with conn:
                    request = json.loads(conn.makefile().readline())
                    self.sent.append(request)
                    data = [{"id": 1, "title": "T", "app_id": "a", "x": 0, "y": 0, "width": 9, "height": 9,
                             "extra": "x"}] if request["cmd"] == "windows" else None
                    conn.sendall((json.dumps({"id": request["id"], "ok": True, "data": data}) + "\n").encode())

        threading.Thread(target=serve, daemon=True).start()
        folder = Path(agentdesk.state_dir(self.environ))
        folder.mkdir(parents=True)
        (folder / "state.json").write_text(json.dumps({"pid": os.getpid(), "display": "boswas-agent-x",
                                                       "control": path, "width": 800, "height": 600,
                                                       "programs": []}))

    def test_a_click_moves_the_pointer_then_presses_and_releases(self):
        agentdesk.click(self.environ, 10, 20)
        self.assertEqual([r["cmd"] for r in self.sent], ["pointer", "button", "button"])
        self.assertEqual((self.sent[0]["x"], self.sent[0]["y"]), (10, 20))
        self.assertEqual([r["pressed"] for r in self.sent[1:]], [True, False])

    def test_a_click_off_the_desktop_is_refused(self):
        with self.assertRaises(agentdesk.DesktopError):
            agentdesk.click(self.environ, 800, 10)
        self.assertEqual(self.sent, [])

    def test_windows_keeps_only_what_an_agent_needs(self):
        self.assertNotIn("extra", agentdesk.windows(self.environ)[0])

    def test_the_command_line(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.dict(os.environ, self.environ, clear=True):
            code = main.main(["desktop", "key", "ctrl+a"])
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual([r["keycode"] for r in self.sent], [29, 30, 30, 29])


if __name__ == "__main__":
    unittest.main()
