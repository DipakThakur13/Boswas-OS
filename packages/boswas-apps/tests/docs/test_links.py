"""What a link of the guide may open, the page it is drawn as, and the command line: no Qt."""

from __future__ import annotations

import io
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from boswas_apps.docs import __main__ as cli
from boswas_apps.docs import guide, links, render

APPS = Path(__file__).resolve().parents[2]
PACKAGE = APPS / "boswas_apps" / "docs"
LOOK = render.Look(text="#111111", secondary="#222222", link="#333333", key_fill="#444444", note_fill="#555555",
                   line="#666666", family="Inter", mono="Hack", size=14)


class LinkTest(unittest.TestCase):
    def test_the_three_kinds(self):
        self.assertEqual(links.parse("topic:files"), links.Link("topic", chapter="files"))
        self.assertEqual(links.parse("topic:files#copying-and-moving"),
                         links.Link("topic", chapter="files", anchor="copying-and-moving"))
        self.assertEqual(links.parse("#keys"), links.Link("topic", anchor="keys"))
        self.assertEqual(links.parse("settings:display"), links.Link("settings", page="display"))
        self.assertEqual(links.parse("settings:users/your-account"),
                         links.Link("settings", page="users", section="your-account"))
        self.assertEqual(links.parse("app:com.boswas.Files"), links.Link("app", app="com.boswas.Files"))

    def test_nothing_else_is_a_link(self):
        for wrong in ("https://example.com/", "http://example.com", "file:///etc/passwd", "javascript:alert(1)",
                      "mailto:a@b.example", "man:boswas-files", "app:firefox-esr", "app:com.boswas.Files --help",
                      "app:../../bin/sh", "app:", "settings:", "settings:Display", "settings:display;reboot",
                      "settings:display/", "settings:a/b/c", "settings:--help", "topic:", "topic:Files",
                      "topic:files#", "topic:files#A", "topic:files/../x", "#", "#Top", "files", "", " topic:files",
                      "topic:files ", "topic:" + "a" * 41, "topic:files#" + "a" * 65, "x" * 121, None, 7, b"topic:x"):
            with self.assertRaises(links.LinkError, msg=repr(wrong)):
                links.parse(wrong)

    def test_what_is_started_is_an_argument_list_from_the_table(self):
        self.assertEqual(links.command(links.parse("settings:display")),
                         ["/usr/bin/boswas-control-center", "--page", "display"])
        self.assertEqual(links.command(links.parse("settings:users/your-account")),
                         ["/usr/bin/boswas-control-center", "--page", "users", "--section", "your-account"])
        self.assertEqual(links.command(links.parse("app:com.boswas.Files")), ["/usr/bin/boswas-files"])
        with self.assertRaises(links.LinkError):
            links.command(links.parse("topic:files"))
        for app, (name, program) in links.APPLICATIONS.items():
            self.assertEqual(links.command(links.Link("app", app=app)), [program])
            self.assertEqual(links.describe(links.Link("app", app=app)), name)
        self.assertEqual(links.describe(links.parse("settings:display")), "Settings")

    def test_the_package_starts_nothing_any_other_way(self):
        # One place starts programs (window.start_detached, from links.command); nothing imports a shell.
        for path in sorted(PACKAGE.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            for banned in ("os.system", "subprocess", "shell=True", "os.popen", "eval(", "exec(", "xdg-open",
                           "open_url", "QDesktopServices", "http://", "https://"):
                self.assertNotIn(banned, source, f"{path.name}: {banned}")
            starts = len(re.findall(r"startDetached", source))
            self.assertEqual(starts, 1 if path.name == "window.py" else 0, path.name)


class RenderTest(unittest.TestCase):
    def chapter(self, body: str) -> guide.Chapter:
        head = ("id: sample\ntitle: Sample\ngroup: Help\nicon: help-browser\nsummary: A <b>sample</b> & more.\n---\n")
        return guide.parse_chapter(head + body, "sample.md", 1, "sample")

    def test_the_text_of_the_guide_is_escaped(self):
        html = render.chapter_html(self.chapter(
            "A <script>alert(1)</script> & `<i>code</i>` and **<u>strong</u>**.\n\n## Head <img>\n\n"
            "- item <b>\n\n| a<br> | b |\n|---|---|\n| `x<y` | [w<i>](topic:sample) |\n\n> Note: note <hr>\n"))
        for tag in ("<script", "<i>", "<u>", "<img", "<br", "<hr", "<b>sample"):
            self.assertNotIn(tag, html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; ", html)
        self.assertIn('<p class="lead">A &lt;b&gt;sample&lt;/b&gt; &amp; more.</p>', html)
        self.assertIn('<h2><a name="head-img"></a>Head &lt;img&gt;</h2>', html)
        self.assertIn('<a href="topic:sample">w&lt;i&gt;</a>', html)

    def test_the_blocks_as_html(self):
        html = render.chapter_html(self.chapter(
            "Text with `Ctrl+C keys`.\n\n## Part\n\n### Smaller\n\n1. one\n2. two\n\n- a\n\n"
            "| K | V |\n|---|---|\n| k | v |\n\n> Tip: do this\n"))
        self.assertIn('<span class="key">&nbsp;Ctrl+C&nbsp;keys&nbsp;</span>', html)
        self.assertIn('<h3><a name="smaller"></a>Smaller</h3>', html)
        self.assertIn("<ol><li>one</li><li>two</li></ol>", html)
        self.assertIn("<ul><li>a</li></ul>", html)
        self.assertIn("<tr><th>K</th><th>V</th></tr><tr><td>k</td><td>v</td></tr>", html)
        self.assertIn('<span class="label">Tip:</span> do this', html)
        self.assertTrue(html.startswith("<html><body>") and html.endswith("</body></html>"))

    def test_a_target_cannot_leave_its_attribute(self):
        spans = (guide.Span("link", "words", 'topic:x" onclick="y'),)
        self.assertEqual(render.spans_html(spans), '<a href="topic:x&quot; onclick=&quot;y">words</a>')

    def test_the_style_takes_its_colours_and_sizes_from_the_look(self):
        sheet = render.stylesheet(LOOK)
        for colour in ("#111111", "#222222", "#333333", "#444444", "#555555", "#666666"):
            self.assertIn(colour, sheet)
        self.assertEqual(set(re.findall(r"#[0-9A-Fa-f]{6}", sheet)),
                         {"#111111", "#222222", "#333333", "#444444", "#555555", "#666666"})
        self.assertIn("font-size: 14px", sheet)
        larger = render.stylesheet(render.Look(**{**LOOK.__dict__, "size": 28}))
        self.assertIn("font-size: 28px", larger)
        self.assertIn("h2 { font-size: 41px", larger)

    def test_the_package_has_no_colour_of_its_own(self):
        for path in sorted(PACKAGE.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b|rgba?\(", source), path.name)


class CommandLineTest(unittest.TestCase):
    def run_main(self, *words: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["boswas-docs", *words])
        return code, out.getvalue(), err.getvalue()

    def test_list_print_and_search_need_no_desktop(self):
        code, out, err = self.run_main("--list")
        self.assertEqual((code, err), (0, ""))
        rows = [line.split("\t") for line in out.splitlines()]
        self.assertEqual([row[0] for row in rows], [chapter.id for chapter in guide.load().chapters])
        self.assertIn(["files", "Files"], rows)
        code, out, err = self.run_main("--print", "files")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("FILES\n"))
        self.assertIn("Copying and moving\n==================\n", out)
        self.assertLessEqual(max(len(line) for line in out.splitlines()), 78)
        self.assertEqual(self.run_main("--print", "com.boswas.Files")[1], out, "by the application's desktop entry")
        code, out, _err = self.run_main("--search", "wifi", "password")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0].split("\t"), ["network#wi-fi", "Network, VPN and Bluetooth › Wi-Fi"])

    def test_what_is_not_there_is_said_with_a_status(self):
        code, out, err = self.run_main("--print", "nowhere")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no chapter 'nowhere'", err)
        self.assertEqual(self.run_main("--search", "xyzzyqq")[:2], (1, ""))

    def test_a_wrong_command_line_is_refused(self):
        for words in (("--print",), ("--print", "a", "b"), ("--print", "--list"), ("--list", "x"), ("--search",),
                      ("--search", "--x"), ("--topic",), ("--topic", "a", "b"), ("--frobnicate",), ("a", "b"),
                      ("--topic", "--list")):
            code, out, err = self.run_main(*words)
            self.assertEqual((code, out), (2, ""), words)
            self.assertIn("Usage: boswas-docs", err)

    def test_help_and_version(self):
        code, out, _err = self.run_main("--help")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Usage: boswas-docs [TOPIC]"))
        self.assertLessEqual(max(len(line) for line in out.splitlines()), 80)
        self.assertEqual(self.run_main("--version")[:2], (0, "boswas-docs 1.0\n"))
        self.assertEqual(self.run_main("--new-window", "--version")[0], 0)

    def test_the_launcher_and_the_desktop_entry(self):
        launcher = (APPS / "bin" / "boswas-docs").read_text(encoding="utf-8")
        self.assertTrue(launcher.startswith("#!/usr/bin/python3 -IB\n"))
        self.assertIn("from boswas_apps.docs.__main__ import main", launcher)
        entry = (APPS / "data" / "docs" / "com.boswas.Docs.desktop").read_text(encoding="utf-8")
        for line in ("Name=Boswas Docs", "Exec=boswas-docs %u", "Icon=boswas-docs", "StartupWMClass=com.boswas.Docs",
                     "Categories=Utility;Documentation;Qt;"):
            self.assertIn(line + "\n", entry)
        manual = (APPS / "man" / "boswas-docs.1").read_text(encoding="utf-8")
        for option in ("list", "print", "search", "topic", "new\\-window", "version", "help"):
            self.assertIn("\\-\\-" + option, manual)


if __name__ == "__main__":
    unittest.main()
