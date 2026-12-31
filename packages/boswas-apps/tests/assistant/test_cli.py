"""The command line of boswas-assistant, the pieces every application has, and what its source may not do."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import support
from support import PYSIDE

from boswas_apps.assistant import APP_ID, DISPLAY_NAME, PROGRAM, VERSION, jobs
from boswas_apps.assistant import __main__ as cli
from boswas_apps.docs import guide, links

APPS = support.APPS
PACKAGE = APPS / "boswas_apps" / "assistant"
SOURCES = sorted(PACKAGE.glob("*.py"))


class CommandLineTest(unittest.TestCase):
    def run_main(self, *words: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main([PROGRAM, *words])
        return code, out.getvalue(), err.getvalue()

    def test_help_and_version(self):
        for option in ("--help", "-h"):
            code, out, err = self.run_main(option)
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(out.startswith("Usage: boswas-assistant [--model NAME] [--port N]"))
            self.assertLessEqual(max(len(line) for line in out.splitlines()), 80)
        self.assertEqual(self.run_main("--version"), (0, f"boswas-assistant {VERSION}\n", ""))
        self.assertEqual((APP_ID, DISPLAY_NAME, PROGRAM), ("com.boswas.Assistant", "Boswas AI", "boswas-assistant"))

    def test_a_wrong_command_line_is_refused_with_status_2(self):
        for words in (("--frobnicate",), ("--port",), ("--port", "80"), ("--port", "x"), ("--model",),
                      ("--model", "../x"), ("a question",), ("--port", "9001", "more")):
            code, out, err = self.run_main(*words)
            self.assertEqual((code, out), (2, ""), words)
            self.assertTrue(err.startswith("boswas-assistant: "), err)
            self.assertIn("Usage: boswas-assistant", err)

    def test_new_window_is_accepted(self):
        self.assertEqual(self.run_main("--new-window", "--version"), (0, f"boswas-assistant {VERSION}\n", ""))
        self.assertEqual(self.run_main("--version", "--new-window")[0], 0)
        self.assertEqual(self.run_main("--new-window", "--frobnicate")[0], 2)

    @unittest.skipUnless(PYSIDE, "PySide6 is not installed")
    def test_a_start_goes_to_the_one_window(self):
        import boswas_fluent as fluent
        with mock.patch.object(fluent, "run", return_value=0) as run:
            self.assertEqual(self.run_main("--new-window", "--port", "9001", "--model=qwen3-4b"), (0, "", ""))
        (app_id, factory), options = run.call_args
        self.assertEqual(app_id, "com.boswas.Assistant")
        self.assertEqual(factory.__name__, "AssistantWindow")
        self.assertEqual(options["argv"], ["boswas-assistant", "--port", "9001", "--model=qwen3-4b"])
        self.assertEqual((options["display_name"], options["icon"]), ("Boswas AI", "boswas-assistant"))
        self.assertNotIn("multiple_windows", options, "one window: a later start brings it forward")
        self.assertNotIn("single_instance", options)
        self.assertNotIn("allow_root", options)

    @unittest.skipUnless(PYSIDE, "PySide6 is not installed")
    def test_it_does_not_run_as_root(self):
        with mock.patch.object(os, "geteuid", return_value=0):
            code, out, err = self.run_main()
        self.assertEqual((code, out), (4, ""))
        self.assertIn("never as root", err)

    def test_the_launcher_the_desktop_entry_and_the_manual(self):
        launcher = APPS / "bin" / "boswas-assistant"
        text = launcher.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/usr/bin/python3 -IB\n"))
        self.assertIn('sys.path.insert(0, "/usr/lib/boswas/python")', text)
        self.assertIn("from boswas_apps.assistant.__main__ import main", text)
        # The package gives the launcher its mode, not the checkout: the package build stages every source
        # file as 0644 (build/scripts/build-packages.sh), so the file's own mode says nothing there.
        rules = (APPS / "debian" / "rules").read_text(encoding="utf-8")
        self.assertIn('for program in bin/*; do \\\n\t\tinstall -m 0755 "$$program" $(PKG)/usr/bin/; \\\n', rules)
        entry = (APPS / "data" / "assistant" / "com.boswas.Assistant.desktop").read_text(encoding="utf-8")
        for line in ("Name=Boswas AI", "Exec=boswas-assistant", "Icon=boswas-assistant", "Terminal=false",
                     "StartupWMClass=com.boswas.Assistant", "Categories=Utility;Qt;"):
            self.assertIn(line + "\n", entry)
        self.assertNotIn("NewWindow", entry, "one window: no action for another")
        manual = (APPS / "man" / "boswas-assistant.1").read_text(encoding="utf-8")
        for option in ("model", "port", "new\\-window", "version", "help"):
            self.assertIn("\\-\\-" + option, manual)
        for said in ("kept in memory only", "nothing of it is written to a disk", "127.0.0.1", "never downloads or",
                     "4 when run as root"):
            self.assertIn(said, manual)
        control = (APPS / "debian" / "control").read_text(encoding="utf-8")
        self.assertIn("boswas-cli (>= ", control, "the engine is a dependency")
        self.assertIn("Boswas AI", control)
        icon = support.REPO / "desktop" / "icons" / "Boswas-Prism" / "scalable" / "apps" / "boswas-assistant.svg"
        self.assertTrue(icon.is_file())

    @unittest.skipUnless(shutil.which("groff"), "groff is not installed")
    def test_the_manual_page_is_clean(self):
        done = subprocess.run(["groff", "-man", "-ww", "-z", "-Tutf8", str(APPS / "man" / "boswas-assistant.1")],
                              capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_f1_and_the_guide(self):
        loaded = guide.load()
        place = loaded.place(APP_ID)
        self.assertEqual(place, ("ai-agents", "boswas-ai"), "F1 in the window opens this place of the guide")
        self.assertIn("the-window", loaded.chapter("ai-agents").anchors())
        self.assertEqual(links.APPLICATIONS[APP_ID], ("Boswas AI", "/usr/bin/boswas-assistant"))
        text = guide.plain(loaded.chapter("ai-agents"))
        self.assertNotIn("no window of its own", text)
        self.assertNotIn("no window of its own", guide.plain(loaded.chapter("not-yet")))
        for said in ("Allow", "Ran to its end", "Still runs", "kept only until you close the window"):
            self.assertIn(said, text)


class SourcesTest(unittest.TestCase):
    """What the package's own code may not do, read from its source."""

    def sources(self) -> dict[str, str]:
        return {path.name: path.read_text(encoding="utf-8") for path in SOURCES}

    def test_it_has_no_colour_and_no_size_of_its_own(self):
        for name, source in self.sources().items():
            self.assertIsNone(re.search(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b|rgba?\(|QColor\(", source), name)
            for banned in ("setStyleSheet", "setPointSize", "setPixelSize", "QFont(", "QPropertyAnimation",
                           "QVariantAnimation"):
                self.assertNotIn(banned, source, f"{name}: {banned}")

    def test_programs_are_started_from_fixed_argument_lists_and_never_through_a_shell(self):
        sources = self.sources()
        for name, source in sources.items():
            for banned in ("shell=True", "os.system", "os.popen", "eval(", "exec(", "xdg-open", "open_url",
                           "QDesktopServices", "https://", "/bin/sh"):
                self.assertNotIn(banned, source, f"{name}: {banned}")
            self.assertEqual(len(re.findall(r"subprocess\.Popen\(", source)), 1 if name == "engine.py" else 0, name)
            self.assertEqual(len(re.findall(r"startDetached\(", source)), 1 if name == "window.py" else 0, name)
            self.assertEqual(len(re.findall(r"subprocess\.(?:run|call|check_\w+)\(", source)), 0, name)
        # What the two places start: the server through the engine's own start_server, and a fixed list. A small
        # terminal starts a command as one argument of bash's, and one place in the window makes one with a
        # command: what follows the press of a block's own Run.
        self.assertEqual([name for name, source in sources.items() if "/bin/bash" in source], ["jobs.py"])
        self.assertEqual(jobs.argv("a; b"), ["/bin/bash", "-c", "a; b"])
        window = sources["window.py"]
        self.assertEqual(len(re.findall(r"JobTerminal\(self", window)), 1)
        self.assertEqual(re.findall(r"self\._terminal\(([^)]*)\)", window), ["command, tuple(notices", ""])
        self.assertEqual(set(re.findall(r"([\w.]+)\.connect\(self\.run_block\)", window)),
                         {"chat.reply.run", "intro.run"}, "nothing but a block's Run button leads there")
        self.assertIn("assistant.start_server(self.environ, self.wanted, self.port, popen=self._popen",
                      sources["engine.py"])
        self.assertEqual(len(re.findall(r"self\.starter\(", sources["window.py"])), 1)
        self.assertIn("self.starter(list(engine.SETTINGS))", sources["window.py"])
        self.assertEqual(re.findall(r'"http://[^"]*"', sources["engine.py"]), ['"http://{HOST}:{port}/v1"'],
                         "the one address it asks: this computer")

    def test_text_from_outside_is_never_markup(self):
        sources = self.sources()
        for name, source in sources.items():
            for banned in ("setHtml", "insertHtml", "setMarkdown", "insertMarkdown", "Qt.RichText", ".TextFormat",
                           "setAnchor", "insertImage", "setOpenLinks(True)", "setOpenExternalLinks(True)",
                           "LinksAccessible", "setTextFormat", "QLabel("):
                self.assertNotIn(banned, source, f"{name}: {banned}")
        self.assertIn("self.setOpenLinks(False)", sources["prose.py"])
        self.assertIn("self.setAcceptRichText(False)", sources["prose.py"])

    def test_the_window_never_changes_the_access_and_writes_nothing(self):
        for name, source in self.sources().items():
            source = source.replace("view.write_text(", "")         # the terminal's own screen, not a file
            for banned in ("agents.choose", ".choose(", "allow_logs", "cancel_plan", "write_text", "write_bytes",
                           "json.dump(", "QSettings", "pickle", "sqlite", "always allow", "Always allow"):
                self.assertNotIn(banned, source, f"{name}: {banned}")
            for opened in re.findall(r"\bopen\(([^)]*)\)", source):
                self.assertTrue(opened.rstrip().endswith('"rb"'), f"{name}: open({opened}) writes")

    def test_the_engine_is_used_not_copied(self):
        source = self.sources()["engine.py"]
        self.assertIn("from boswas_cli import agents, ai, assistant, mcp", source)
        self.assertIn("engine.assistant.Assistant(", source)
        for copied in ("chat/completions", "/usr/bin/pkexec", "agent-sysops", "journalctl", "llama-server\""):
            self.assertNotIn(copied, source, f"{copied}: that is the engine's to know")
        for name in ("window.py", "prose.py", "markup.py"):
            self.assertNotIn("import boswas_cli", self.sources()[name])
            self.assertNotIn("from boswas_cli", self.sources()[name], "the window reaches the engine through engine.py")


if __name__ == "__main__":
    unittest.main()
