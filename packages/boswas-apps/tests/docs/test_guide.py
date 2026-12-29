"""The guide of Boswas Docs without Qt: the format of a chapter and its errors, the chapters that ship (every
link, icon and application checked against the rest of the tree), the search, plain text."""

from __future__ import annotations

import random
import re
import sys
import tempfile
import unittest
from pathlib import Path

from boswas_apps.docs import guide, links

APPS = Path(__file__).resolve().parents[2]
REPO = APPS.parents[1]
CONTROL_CENTER = REPO / "packages" / "boswas-control-center"
ICONS = REPO / "desktop" / "icons" / "Boswas-Prism" / "scalable"

HEAD = ("id: sample\ntitle: Sample\ngroup: Applications\nicon: system-file-manager\n"
        "summary: A sample chapter.\nkeywords: sample, example\n---\n")


def chapter(body: str, head: str = HEAD) -> guide.Chapter:
    return guide.parse_chapter(head + body, "sample.md", 1, "sample")


class FormatTest(unittest.TestCase):
    def test_text_is_spans_of_four_kinds(self):
        spans = guide.parse_spans("Press `Ctrl+C`, **then** see [the desktop](topic:desktop#taskbar).")
        self.assertEqual([(span.kind, span.text, span.target) for span in spans], [
            ("text", "Press ", ""), ("code", "Ctrl+C", ""), ("text", ", ", ""), ("strong", "then", ""),
            ("text", " see ", ""), ("link", "the desktop", "topic:desktop#taskbar"), ("text", ".", "")])
        # A backslash takes a marker as the character it is; in code nothing is a marker.
        self.assertEqual(guide.plain_spans(guide.parse_spans(r"2 \* 3, a \[b\], c \| d, e \\ f, \`g")),
                         r"2 * 3, a [b], c | d, e \ f, `g")
        self.assertEqual(guide.parse_spans("`a*b[c]|d`")[0], guide.Span("code", "a*b[c]|d"))
        self.assertEqual(guide.parse_spans(r"[a \] b](topic:x)")[0], guide.Span("link", "a ] b", "topic:x"))

    def test_what_is_not_closed_or_not_in_the_format_is_an_error(self):
        for wrong in ("a * b", "**open", "`open", "[words](", "[words]", "[](topic:x)", "[w](a b)", "** **", "``",
                      "**a `b`**", "**[a](topic:b)**"):
            with self.assertRaises(guide.GuideError, msg=wrong):
                guide.parse_spans(wrong, "x.md", 3)
        try:
            guide.parse_spans("`open", "x.md", 3)
        except guide.GuideError as error:
            self.assertEqual((error.source, error.line), ("x.md", 3))
            self.assertTrue(str(error).startswith("x.md:3: "))

    def test_the_blocks_of_a_chapter(self):
        parsed = chapter("An opening\nparagraph.\n\n## Copying and moving\n\n1. Select.\n2. Press `Ctrl+C`\n"
                         "  and go on.\n\n- one\n- two\n  more\n\n### A part\n\n| Keys | Do |\n|---|---|\n"
                         "| `a\\|b` | x \\| y |\n| `c|d` | z |\n\n> Tip: Short\n> and sweet.\n")
        kinds = [block.kind for block in parsed.blocks]
        self.assertEqual(kinds, ["paragraph", "heading", "steps", "list", "heading", "table", "note"])
        self.assertEqual(guide.plain_spans(parsed.blocks[0].spans), "An opening paragraph.")
        self.assertEqual((parsed.blocks[1].level, parsed.blocks[1].anchor), (2, "copying-and-moving"))
        self.assertEqual([guide.plain_spans(item) for item in parsed.blocks[2].items],
                         ["Select.", "Press Ctrl+C and go on."])
        self.assertEqual([guide.plain_spans(item) for item in parsed.blocks[3].items], ["one", "two more"])
        table = [[guide.plain_spans(cell) for cell in row] for row in parsed.blocks[5].rows]
        self.assertEqual(table, [["Keys", "Do"], ["a\\|b", "x | y"], ["c|d", "z"]])
        self.assertEqual((parsed.blocks[6].label, guide.plain_spans(parsed.blocks[6].spans)),
                         ("Tip", "Short and sweet."))
        self.assertEqual(parsed.sections(), [(2, "copying-and-moving", "Copying and moving"), (3, "a-part", "A part")])
        self.assertEqual(parsed.sections(deepest=2), [(2, "copying-and-moving", "Copying and moving")])
        self.assertEqual(parsed.keywords, ("sample", "example"))

    def test_a_body_that_strays_from_the_format_is_refused_with_its_line(self):
        cases = {
            "# Title\n": "heading", "#### Deep\n": "heading", "##NoSpace\n": "heading",
            "## Same\n\ntext\n\n## Same\n": "used twice", "## [a](topic:b)\n": "no link",
            "## " + "x" * 70 + "\n": "64",
            "text\t\n": "tab", "text \n": "end of the line", " indented\n": "begins with a space",
            "1. one\n3. three\n": "in order", "2. two\n": "in order", "- one\ntext\n": "inside a list",
            "| a | b |\n| c | d |\n": "second row", "| a | b |\n|---|---|\n": "at least one row",
            "| a | b |\n|---|---|\n| c |\n": "as many cells", "| a | b\n|---|---|\n| c | d |\n": "ends with |",
            "| a |\n|---|\n| b |\ntext\n": "ends a table",
            "> text\n": "begins", "> Warning: no\n": "begins", ">no space\n": "'> text'",
            "text\n- item\n": "separates a paragraph", "text\n## Head\n": "separates a paragraph",
            "": "no text",
        }
        for body, expected in cases.items():
            with self.assertRaises(guide.GuideError, msg=repr(body)) as caught:
                chapter(body)
            self.assertIn(expected, str(caught.exception), repr(body))
        with self.assertRaises(guide.GuideError) as caught:
            chapter("fine\n\nalso fine\n\n**broken\n")
        self.assertEqual(caught.exception.line, HEAD.count("\n") + 5, "the line in the file, the head counted")

    def test_the_head_is_checked(self):
        body = "text\n"
        for head, expected in {
            HEAD.replace("id: sample", "id: other"): "not the file's ID",
            HEAD.replace("group: Applications", "group: Misc"): "not one of",
            HEAD.replace("icon: system-file-manager", "icon: ../x"): "icon",
            HEAD.replace("summary: A sample chapter.\n", ""): "lacks summary",
            HEAD.replace("title: Sample", "title: " + "x" * 61): "60",
            HEAD.replace("---\n", ""): "then a line ---",
            HEAD.replace("keywords:", "colour:"): "key: value",
            HEAD.replace("title: Sample\n", "title: Sample\ntitle: Twice\n"): "each once",
            HEAD.replace("title: Sample", "title:Sample"): "key: value",
            HEAD.replace("---\n", "apps: com.boswas.Files#nowhere\n---\n"): "does not have",
            HEAD.replace("---\n", "apps: not an id\n---\n"): "DESKTOP-ID",
        }.items():
            with self.assertRaises(guide.GuideError, msg=head) as caught:
                chapter(body, head)
            self.assertIn(expected, str(caught.exception))
        for raw in (HEAD + "text\r\n", HEAD + "te\x00xt\n"):
            with self.assertRaises(guide.GuideError):
                guide.parse_chapter(raw, "sample.md", 1, "sample")
        with_apps = chapter("## Part\n\ntext\n", HEAD.replace("---\n", "apps: com.boswas.A, com.boswas.B#part\n---\n"))
        self.assertEqual(with_apps.apps, (("com.boswas.A", ""), ("com.boswas.B", "part")))

    def test_nothing_but_a_guide_error_comes_out_of_any_text(self):
        pieces = ["## ", "### ", "- ", "1. ", "2. ", "| ", " |", "|---|", "> ", "> Note: ", "**", "*", "`", "[", "](",
                  ")", "\\", "topic:x", "word", " ", "  ", "\n", "\n\n", "#", "é", "\u200b", "---", "id: x"]
        rng = random.Random(1101)
        for _ in range(3000):
            text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 30)))
            try:
                guide.parse_chapter(HEAD + text, "fuzz.md", 1, "sample")
            except guide.GuideError:
                pass

    def test_a_folder_of_chapters_is_read_in_order_and_strictly(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            first = HEAD.replace("id: sample", "id: beta").replace("group: Applications", "group: Help")
            (folder / "02-beta.md").write_text(first + "text\n", encoding="utf-8")
            (folder / "09-alpha.md").write_text(HEAD.replace("id: sample", "id: alpha") + "text\n", encoding="utf-8")
            (folder / "01-gamma.md").write_text(HEAD.replace("id: sample", "id: gamma") + "text\n", encoding="utf-8")
            loaded = guide.load(folder)
            self.assertEqual([c.id for c in loaded.chapters], ["gamma", "alpha", "beta"], "by group, then number")
            self.assertEqual([(group, [c.id for c in chapters]) for group, chapters in loaded.groups()],
                             [("Applications", ["gamma", "alpha"]), ("Help", ["beta"])])
            (folder / "notes.txt").write_text("x", encoding="utf-8")
            with self.assertRaises(guide.GuideError):
                guide.load(folder)
            (folder / "notes.txt").unlink()
            (folder / "03-link.md").symlink_to(folder / "02-beta.md")
            with self.assertRaises(guide.GuideError):
                guide.load(folder)
            (folder / "03-link.md").unlink()
            (folder / "03-big.md").write_text(HEAD.replace("id: sample", "id: big") + "x" * guide.MAX_FILE,
                                              encoding="utf-8")
            with self.assertRaises(guide.GuideError):
                guide.load(folder)
            (folder / "03-big.md").write_bytes(b"\xff\xfe not utf-8")
            with self.assertRaises(guide.GuideError):
                guide.load(folder)
        with tempfile.TemporaryDirectory() as empty, self.assertRaises(guide.GuideError):
            guide.load(empty)


class ShippedGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guide = guide.load()

    def test_every_chapter_is_complete(self):
        self.assertGreaterEqual(len(self.guide), 30)
        for chapter_ in self.guide.chapters:
            self.assertTrue(chapter_.keywords, chapter_.id)
            self.assertTrue(chapter_.summary.endswith("."), chapter_.id)
            self.assertLessEqual(len(chapter_.title), 32, f"{chapter_.id}: the title has to fit the pane")
            self.assertTrue(any(block.kind == "heading" for block in chapter_.blocks), chapter_.id)
        self.assertEqual([group for group, _chapters in self.guide.groups()], list(guide.GROUPS),
                         "every group has a chapter")
        for wanted in ("welcome", "desktop", "start", "windows", "shortcuts", "files", "settings", "security",
                       "troubleshooting", "not-yet", "about"):
            self.assertTrue(self.guide.has(wanted), wanted)

    def test_every_link_leads_somewhere(self):
        count = 0
        for chapter_ in self.guide.chapters:
            for target in chapter_.targets():
                link = links.parse(target)                          # raises for anything the guide may not open
                count += 1
                if link.kind == "topic":
                    place = (link.chapter or chapter_.id) + ("#" + link.anchor if link.anchor else "")
                    self.assertIsNotNone(self.guide.place(place), f"{chapter_.id}: {target}")
        self.assertGreater(count, 120)

    @unittest.skipUnless((CONTROL_CENTER / "boswas_control_center" / "catalog.py").is_file(),
                         "Boswas Control Center is not in this tree")
    def test_every_settings_link_names_a_page_settings_has(self):
        sys.path.insert(0, str(CONTROL_CENTER))
        try:
            from boswas_control_center import catalog
        finally:
            sys.path.remove(str(CONTROL_CENTER))
        pages = set(catalog.PAGE_KEYS)
        linked = set()
        for chapter_ in self.guide.chapters:
            for target in chapter_.targets():
                link = links.parse(target)
                if link.kind == "settings":
                    self.assertIn(link.page, pages, f"{chapter_.id}: {target}")
                    self.assertEqual(link.section, "", "sections are not linked: their names may change")
                    linked.add(link.page)
        self.assertGreater(len(linked), 60, "the guide leads to most pages of Settings")

    def test_every_application_of_the_package_has_its_chapter(self):
        applications = self.guide.applications()
        entries = sorted(path.name[:-len(".desktop")] for path in (APPS / "data").glob("*/*.desktop"))
        self.assertIn("com.boswas.Docs", entries)
        for entry in entries:
            if entry == "com.boswas.Reminders":                     # a service of the session, no window
                continue
            self.assertIn(entry, applications, f"{entry} has no chapter (apps: in a chapter's head)")
            self.assertEqual(self.guide.place(entry), applications[entry])
            self.assertEqual(self.guide.place(entry + ".desktop"), applications[entry])
        for app in applications:
            self.assertTrue(app == "com.boswas.Docs" or app in links.APPLICATIONS, app)

    def test_the_programs_the_guide_starts_are_shipped_in_this_tree(self):
        shipped = {path.name for path in (APPS / "bin").iterdir()}
        for extra in ("boswas-control-center", "boswas-compat-manager"):
            shipped |= {path.name for path in (REPO / "packages" / extra / "bin").glob("*")}
        for app, (name, program) in links.APPLICATIONS.items():
            self.assertTrue(name)
            self.assertRegex(program, r"^/usr/bin/boswas-[a-z-]+$", app)
            self.assertIn(Path(program).name, shipped, app)

    @unittest.skipUnless(ICONS.is_dir(), "the icon pack is not in this tree")
    def test_every_chapter_icon_is_in_the_icon_pack(self):
        names = {path.stem for path in ICONS.glob("*/*.svg")}
        for chapter_ in self.guide.chapters:
            self.assertIn(chapter_.icon, names, chapter_.id)
        self.assertIn("boswas-docs", names)

    def test_the_text_is_plain_printable_english(self):
        for path in sorted(guide.GUIDE_DIR.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            odd = sorted({char for char in text if char != "\n" and not (" " <= char <= "~")
                          and char not in "…“”’–"})
            self.assertEqual(odd, [], f"{path.name}: characters outside the guide's set")
            self.assertLessEqual(max(len(line) for line in text.split("\n")[8:] if not line.startswith("|")), 120,
                                 f"{path.name}: a line of text longer than 120 characters")

    def test_places(self):
        place = self.guide.place
        self.assertEqual(place("files"), ("files", ""))
        self.assertEqual(place("files#copying-and-moving"), ("files", "copying-and-moving"))
        self.assertEqual(place("com.boswas.Camera"), ("pictures", "camera"))
        self.assertEqual(place(" com.boswas.Files.desktop "), ("files", ""))
        for wrong in ("", "nowhere", "files#nowhere", "../etc/passwd", "com.example.Other", "files#", "#x"):
            self.assertIsNone(place(wrong) if wrong != "files#" else None, wrong)
        self.assertEqual(place("files#"), ("files", ""))


class SearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guide = guide.load()

    def first(self, query: str) -> tuple[str, str]:
        hits = self.guide.search(query)
        self.assertTrue(hits, query)
        return hits[0].chapter, hits[0].anchor

    def test_what_people_ask_for_is_found_where_it_is(self):
        for query, chapter_ in {
            "wifi password": "network", "wi-fi": "network", "screenshot": "clipboard", "printer": "devices",
            "recovery key": "security", "zip": "files", "uninstall": "apps", "dark mode": "personalization",
            "bluetooth headphones": "network", "alarm": "time", "pdf": "documents", "second monitor": "windows",
            "shortcuts": "shortcuts", "end task": "task-manager", "screen reader": "accessibility",
            "change password": "accounts", "windows program": "windows-apps", "telemetry": "privacy",
            "agent": "ai-agents", "black screen": "troubleshooting", "live usb": "install",
        }.items():
            self.assertEqual(self.first(query)[0], chapter_, query)
        self.assertEqual(self.first("copying moving"), ("files", "copying-and-moving"))
        self.assertEqual(self.first("snap")[0], "windows")

    def test_every_word_has_to_occur_and_a_word_matches_the_start_of_a_word(self):
        self.assertEqual(self.guide.search("wifi xyzzyqq"), [])
        self.assertEqual(self.guide.search(""), [])
        self.assertEqual(self.guide.search("   ...  "), [])
        self.assertEqual(self.first("screensh")[0], "clipboard")
        self.assertEqual(self.first("SCREENSHOT")[0], "clipboard")
        self.assertTrue(all("clipboard" in hit.snippet.casefold() or hit.chapter == "clipboard"
                            for hit in self.guide.search("clipboard")[:3]))

    def test_a_hit_says_where_it_is_and_shows_a_line_of_it(self):
        hit = self.guide.search("filmstrip")[0]
        self.assertEqual((hit.chapter, hit.anchor), ("pictures", "photos"))
        self.assertEqual(hit.title, "Photos and Camera" + guide.SEPARATOR + "Photos")
        self.assertIn("filmstrip", hit.snippet.casefold())
        self.assertLessEqual(len(hit.snippet), 160)
        chapter_hit = self.guide.search("files")[0]
        self.assertEqual((chapter_hit.chapter, chapter_hit.anchor, chapter_hit.title), ("files", "", "Files"))

    def test_a_long_or_odd_query_is_bounded(self):
        self.assertLessEqual(len(self.guide.search("a")), 40)
        self.assertEqual(len(self.guide.search("the", limit=5)), 5)
        self.assertEqual(self.guide.search("x" * 5000), [])
        self.guide.search(" ".join(f"word{n}" for n in range(500)))
        self.guide.search("\x00\ud800 [](*`|\\")


class PlainTextTest(unittest.TestCase):
    def test_a_chapter_as_text(self):
        parsed = chapter("Open it with `Super+E`, or see [the desktop](topic:desktop).\n\n## Copying\n\n"
                         "1. Select the files.\n2. Press `Ctrl+C`.\n\n- A **move** is quick.\n\n"
                         "| Keys | What they do |\n|---|---|\n| `Ctrl+L` | Type a path |\n\n> Tip: Undo with `Ctrl+Z`.\n")
        text = guide.plain(parsed, 60)
        self.assertTrue(text.startswith("SAMPLE\n\nA sample chapter.\n\n"))
        self.assertIn("Open it with Super+E, or see the desktop.\n", text)
        self.assertIn("\nCopying\n=======\n", text)
        long_heading = chapter("## " + "A heading of several words " * 2 + "end\n\ntext\n")
        self.assertIn("\nA heading of several words A heading of\nseveral words end\n" + "=" * 39 + "\n",
                      guide.plain(long_heading, 40))
        self.assertIn("\n 1. Select the files.\n 2. Press Ctrl+C.\n", text)
        self.assertIn("\n  - A move is quick.\n", text)
        self.assertIn("\nKeys    What they do\n", text)
        self.assertIn("\nCtrl+L  Type a path\n", text)
        self.assertIn("\n  Tip: Undo with Ctrl+Z.\n", text)
        self.assertTrue(text.endswith("\n") and not text.endswith("\n\n"))

    def test_every_chapter_prints_within_the_width_and_without_markup(self):
        loaded = guide.load()
        for chapter_ in loaded.chapters:
            for width in (40, 78, 100):
                text = guide.plain(chapter_, width)
                longest = max(text.split("\n"), key=len)
                # A word (a long key combination, a path) is never broken; nothing else exceeds the width.
                self.assertTrue(len(longest) <= width or " " not in longest.strip()
                                or max(len(word) for word in longest.split()) > width // 3, (chapter_.id, longest))
            self.assertIsNone(re.search(r"\*\*|\]\(|topic:|settings:[a-z]", guide.plain(chapter_)), chapter_.id)


if __name__ == "__main__":
    unittest.main()
