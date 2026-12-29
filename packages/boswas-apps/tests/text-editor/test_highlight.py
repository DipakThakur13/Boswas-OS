"""Syntax highlighting: its colours in every theme, the highlighter on a document, and the editor around it.

Offscreen. ``marks`` reads the colours back from the layout of a block, one
for each UTF-16 unit of its text, so that a test can say "this word is drawn
as a keyword" whichever way the colours got there.
"""

from __future__ import annotations

import random
import re
import time
import unittest
from pathlib import Path

from boswas_fluent import testing  # selects the offscreen platform: before any other Qt import

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QFont, QGuiApplication, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QPlainTextEdit  # noqa: E402

import boswas_fluent as fluent  # noqa: E402
from boswas_fluent import tokens  # noqa: E402
from boswas_apps.text_editor import session, settings, syntax  # noqa: E402
from boswas_apps.text_editor.ui import highlighter, printing  # noqa: E402
from test_ui import EditorTestCase  # noqa: E402

C_TEXT = "int a = 1;\nint b = 2;\nint c = 3;\nint d = 4;\nint e = 5;\nint f = 6;"


def current_styles() -> dict[str, tuple]:
    """What each kind looks like in the theme of the application: (colour, bold, italic, underlined)."""
    manager = fluent.manager()
    return {kind: tuple(style) for kind, style in highlighter.palette(manager.theme, manager.high_contrast).items()}


def marks(block) -> list:
    """How each UTF-16 unit of a block is drawn: None, or (colour, bold, italic, underlined)."""
    row: list = [None] * (block.length() - 1)
    for item in block.layout().formats():
        drawn = item.format
        mark = (drawn.foreground().color().name().upper(), drawn.fontWeight() >= QFont.Weight.Bold.value,
                drawn.fontItalic(), drawn.fontUnderline())
        row[item.start:item.start + item.length] = [mark] * item.length
    return row


def all_marks(document) -> list[list]:
    rows = []
    block = document.firstBlock()
    while block.isValid():
        rows.append(marks(block))
        block = block.next()
    return rows


def expected_marks(key: str, text: str) -> tuple[list[list], list[tuple]]:
    """What the lexer says about ``text``, as ``all_marks`` would show it, and the states its lines end in."""
    styles = current_styles()
    lexer = syntax.by_key(key).lexer
    stack = lexer.root
    rows, stacks = [], []
    for line in text.split("\n"):
        spans, stack = lexer.lex(line[:highlighter.MAX_LINE], stack)
        starts = [0]
        for character in line:
            starts.append(starts[-1] + (2 if character > "\uffff" else 1))
        row: list = [None] * starts[-1]
        for start, length, kind in spans:
            row[starts[start]:starts[start + length]] = [styles[kind]] * (starts[start + length] - starts[start])
        rows.append(row)
        stacks.append(stack)
    return rows, stacks


def text_forms(data) -> dict[str, bytes]:
    """What a copy holds in each of its forms made of text. (The OpenDocument form is a packed file that
    carries the time it was made: two copies of the same text differ in it.)"""
    return {form: bytes(data.data(form)) for form in data.formats() if form.startswith("text/")}


def kinds_drawn(block) -> list:
    """The kinds a block is drawn as, one for each unit; where two kinds look alike, the first of them."""
    names = {}
    for kind, style in current_styles().items():
        names.setdefault(style, kind)
    return [names[mark] if mark is not None else None for mark in marks(block)]


class PaletteTest(unittest.TestCase):
    def themes(self):
        """Every look the toolkit offers: both schemes in every accent colour, and the contrast themes."""
        for scheme in tokens.SCHEMES:
            for accent in tokens.ACCENTS:
                yield tokens.Theme(scheme, accent=accent)
        for name in tokens.CONTRAST_THEMES:
            yield tokens.Theme(contrast=name)

    def test_every_kind_has_a_colour_from_the_theme(self):
        self.assertEqual(set(highlighter.COLOURS), set(syntax.KINDS))
        for theme in self.themes():
            styles = highlighter.palette(theme)
            self.assertEqual(set(styles), set(syntax.KINDS))
            for kind, style in styles.items():
                self.assertRegex(style.colour, r"^#[0-9A-F]{6}$", (theme, kind))
        for names in highlighter.COLOURS.values():
            self.assertEqual(len(names), 3)
            for name in names:
                self.assertNotIn("#", name)                         # a name of the theme, never a value

    def test_every_colour_is_readable_on_the_page_in_every_scheme(self):
        for theme in self.themes():
            page = theme.color(highlighter.BACKGROUND)
            for strict in (False, True):
                wanted = 7.0 if theme.contrast or strict else 4.5
                self.assertEqual(highlighter.required_contrast(theme, strict), wanted)
                for kind, style in highlighter.palette(theme, strict).items():
                    self.assertGreaterEqual(tokens.contrast(style.colour, page), wanted,
                                            f"{theme!r}{' (high contrast)' if strict else ''}: {kind} "
                                            f"{style.colour} on {page}")
        self.assertEqual((tokens.TEXT_CONTRAST, tokens.CONTRAST_TEXT), (4.5, 7.0))

    def test_the_high_contrast_preset_asks_for_more(self):
        theme = tokens.Theme("light")
        page = theme.color(highlighter.BACKGROUND)
        usual, strict = highlighter.palette(theme), highlighter.palette(theme, True)
        moved = [kind for kind in syntax.KINDS if usual[kind].colour != strict[kind].colour]
        self.assertTrue(moved)
        for kind in moved:                                           # towards the text colour, and no further
            self.assertLess(tokens.contrast(usual[kind].colour, page), 7.0, kind)
            self.assertLess(tokens.contrast(strict[kind].colour, page), 8.0, kind)

    def test_a_contrast_theme_keeps_to_its_own_colours(self):
        for name in tokens.CONTRAST_THEMES:
            theme = tokens.Theme(contrast=name)
            system = {theme.system_colour(key) for key in tokens.CONTRAST_KEYS}
            styles = highlighter.palette(theme)
            for kind, style in styles.items():
                self.assertIn(style.colour, system, (name, kind))
            # What shares the text colour is told apart by weight or slant.
            text = theme.color("text")
            looks = [tuple(style) for kind, style in styles.items() if style.colour == text]
            self.assertGreater(len(set(looks)), 2, name)
            self.assertTrue(styles[syntax.KEYWORD].bold and styles[syntax.COMMENT].italic, name)

    def test_weight_and_slant(self):
        styles = highlighter.palette(tokens.Theme("dark"))
        self.assertEqual({kind for kind, style in styles.items() if style.bold}, {syntax.HEADING, syntax.STRONG})
        self.assertEqual({kind for kind, style in styles.items() if style.italic},
                         {syntax.COMMENT, syntax.EMPHASIS})
        self.assertEqual({kind for kind, style in styles.items() if style.underlined}, {syntax.LINK})
        self.assertEqual(styles[syntax.STRONG].colour, tokens.Theme("dark").color("text"))

    def test_readable(self):
        self.assertEqual(highlighter.readable("#FFFFFF", "#000000", "#FFFFFF", 7.0), "#FFFFFF")
        grey = highlighter.readable("#555555", "#000000", "#FFFFFF", 7.0)
        self.assertGreaterEqual(tokens.contrast(grey, "#000000"), 7.0)
        self.assertLess(tokens.contrast(tokens.blend(grey, "#555555", 0.2), "#000000"), 7.0)   # and no further
        self.assertEqual(highlighter.readable("#101010", "#000000", "#202020", 7.0), "#202020")    # nothing better


class HighlighterTestCase(testing.FluentTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.edit = self.keep(QPlainTextEdit())
        self.document = self.edit.document()
        self.colours = highlighter.SyntaxHighlighter(self.edit)
        self.colours.attach(self.document)

    def patch(self, name: str, value) -> None:
        self.addCleanup(setattr, highlighter, name, getattr(highlighter, name))
        setattr(highlighter, name, value)

    def fill(self, key: str, text: str) -> None:
        self.colours.set_language(syntax.by_key(key))
        self.edit.setPlainText(text)
        self.colours.finish()

    def insert(self, position: int, text: str) -> None:
        cursor = QTextCursor(self.document)
        cursor.setPosition(position)
        cursor.insertText(text)

    def kinds(self, line: int) -> list:
        return kinds_drawn(self.document.findBlockByNumber(line))

    def assert_as_the_lexer_says(self, key: str) -> None:
        text = self.document.toRawText().replace("\u2029", "\n")
        rows, stacks = expected_marks(key, text)
        self.assertEqual(all_marks(self.document), rows)
        self.assertEqual(len(stacks), self.document.blockCount())
        for number, stack in enumerate(stacks):                      # and every line ends in the right state
            self.assertEqual(self.colours.stack(number), stack, number)


class HighlighterTest(HighlighterTestCase):
    def test_the_kinds_are_drawn_in_the_colours_of_the_palette(self):
        self.fill("python", 'def area(side):  # square\n    return "x" * 2\n')
        styles = current_styles()
        first = marks(self.document.findBlockByNumber(0))
        self.assertEqual(first[0:3], [styles[syntax.KEYWORD]] * 3)
        self.assertIsNone(first[3])
        self.assertEqual(first[4:8], [styles[syntax.FUNCTION]] * 4)
        self.assertEqual(first[17:], [styles[syntax.COMMENT]] * 8)
        self.assertTrue(first[17][2])                               # comments are slanted
        self.assertEqual(self.kinds(1)[4:10], [syntax.KEYWORD] * 6)
        self.assertEqual(self.kinds(1)[11:14], [syntax.STRING] * 3)
        self.assertEqual(self.kinds(1)[17], syntax.NUMBER)
        self.assert_as_the_lexer_says("python")
        self.assertEqual(self.colours.stack(0), ("root",))
        self.assertEqual(self.colours.language().key, "python")

    def test_a_comment_opened_in_the_middle_of_a_file_reaches_as_far_as_it_goes(self):
        self.fill("c", C_TEXT)
        self.assertEqual(self.kinds(4)[:3], [syntax.TYPE] * 3)
        self.insert(self.document.findBlockByNumber(2).position(), "/* ")
        self.assertFalse(self.colours.pending())                    # a short file is done within the keystroke
        for line in (2, 3, 4, 5):
            self.assertEqual(set(self.kinds(line)), {syntax.COMMENT}, line)
        self.assertEqual(self.kinds(1)[:3], [syntax.TYPE] * 3)
        self.assert_as_the_lexer_says("c")
        self.insert(self.document.findBlockByNumber(4).position(), "*/ ")
        self.assertEqual(self.kinds(4)[:2], [syntax.COMMENT] * 2)
        self.assertEqual(self.kinds(4)[3:6], [syntax.TYPE] * 3)
        self.assertEqual(self.kinds(5)[:3], [syntax.TYPE] * 3)
        self.assertEqual(set(self.kinds(3)), {syntax.COMMENT})
        self.assert_as_the_lexer_says("c")
        cursor = QTextCursor(self.document.findBlockByNumber(2))     # and taken away again
        cursor.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, 3)
        cursor.removeSelectedText()
        self.assertEqual(self.kinds(3)[:3], [syntax.TYPE] * 3)
        self.assert_as_the_lexer_says("c")

    def test_typing_key_by_key(self):
        self.fill("python", "a = 1\nb = 2\nc = 3\nd = 4")
        position = self.document.findBlockByNumber(1).position()
        for offset, character in enumerate('"""'):
            self.insert(position + offset, character)
        self.assertEqual(set(self.kinds(2)), {syntax.STRING})
        self.assertEqual(set(self.kinds(3)), {syntax.STRING})
        position = self.document.findBlockByNumber(2).position()
        for offset, character in enumerate('"""'):
            self.insert(position + offset, character)
        self.assertEqual(self.kinds(3), [None, None, None, None, syntax.NUMBER])
        self.insert(self.document.findBlockByNumber(3).position(), "\n\n")
        self.assert_as_the_lexer_says("python")
        self.document.undo()
        self.document.undo()
        self.assert_as_the_lexer_says("python")
        self.assertEqual(set(self.kinds(3)), {syntax.STRING})

    def test_here_documents_and_fences_while_typing(self):
        self.fill("shell", "echo one\necho it's\necho three\nEOF\necho five")
        self.assertEqual(set(self.kinds(4)), {syntax.STRING})        # the quote of line 2 is still open
        self.insert(self.document.findBlockByNumber(0).position(), "cat <<EOF\n")
        self.assertEqual(set(self.kinds(2)), {syntax.STRING})        # now a line of the here-document
        self.assertEqual(self.kinds(5)[:4], [syntax.FUNCTION] * 4)
        self.assert_as_the_lexer_says("shell")
        self.fill("markdown", "text\n```\n# no heading\n```\n# heading")
        self.assertEqual(set(self.kinds(2)), {syntax.STRING})
        self.assertEqual(set(self.kinds(4)), {syntax.HEADING})
        self.assertTrue(marks(self.document.findBlockByNumber(4))[0][1])     # bold
        cursor = QTextCursor(self.document.findBlockByNumber(1))
        cursor.select(QTextCursor.SelectionType.LineUnderCursor)
        cursor.removeSelectedText()
        self.assertEqual(set(self.kinds(2)), {syntax.HEADING})
        self.assertEqual(set(self.kinds(4)), {syntax.STRING})
        self.assert_as_the_lexer_says("markdown")

    def test_what_does_not_fit_into_the_keystroke_is_done_in_slices(self):
        self.patch("BURST", -1.0)
        self.patch("SLICE", -1.0)
        text = "\n".join(f"int value_{number} = {number}; // note" for number in range(300))
        self.colours.set_language(syntax.by_key("c"))
        self.edit.setPlainText(text)
        self.assertTrue(self.colours.pending())
        self.assertEqual(set(self.kinds(299)), {None})
        turns = 0
        while self.colours.pending():
            testing.process()
            turns += 1
            self.assertLess(turns, 10000)
            if turns == 5:                                           # it does not all happen in one turn
                self.assertLess(sum(1 for row in all_marks(self.document) if any(row)), 290)
        self.assertGreater(turns, 5)
        self.assert_as_the_lexer_says("c")
        self.assertFalse(self.colours._timer.isActive())
        # Opening a comment at the top is the whole file: the keystroke does its own line, the rest follows.
        self.insert(0, "/*")
        self.assertTrue(self.colours.pending())
        self.assertEqual(self.kinds(0)[:2], [syntax.COMMENT] * 2)
        self.assertEqual(self.kinds(200)[:3], [syntax.TYPE] * 3)     # not yet
        self.assertTrue(testing.wait_until(lambda: not self.colours.pending(), 30))
        self.assertEqual(self.kinds(200)[:3], [syntax.COMMENT] * 3)  # to the end: nothing closes it
        self.assert_as_the_lexer_says("c")

    def test_typing_above_the_blocks_that_wait_does_not_start_them_over(self):
        self.patch("BURST", 60.0)                                    # every edit of this test is done at once
        self.fill("c", "\n".join(f"int value_{number} = {number}; // note" for number in range(300)))
        self.patch("SLICE", -1.0)                                    # one block at a time
        testing.set_scheme("light")                                  # every block is to be done again...
        while self.colours._first < 150:
            self.colours._work()                                     # ...and half of them have been
        self.assertEqual((self.colours._first, self.colours._last), (150, 299))
        self.insert(3, "x")                                          # typing in the first line
        self.assertEqual((self.colours._first, self.colours._last), (150, 299))
        self.insert(0, "// one\n// two\n")                           # two lines above: the same blocks wait
        self.assertEqual((self.colours._first, self.colours._last), (152, 301))
        cursor = QTextCursor(self.document)
        cursor.movePosition(QTextCursor.MoveOperation.Down, QTextCursor.MoveMode.KeepAnchor, 5)
        cursor.removeSelectedText()                                  # five lines less
        self.assertEqual((self.colours._first, self.colours._last), (147, 296))
        self.insert(self.document.characterCount() - 1, "\nint last;")  # a line below them: they are one more
        self.assertEqual((self.colours._first, self.colours._last), (147, 297))
        self.insert(self.document.findBlockByNumber(200).position(), "\n")  # and a line among them
        self.assertEqual((self.colours._first, self.colours._last), (147, 298))
        light = current_styles()[syntax.TYPE]
        self.assertEqual(marks(self.document.findBlockByNumber(100))[0], light)
        self.assertNotEqual(marks(self.document.findBlockByNumber(250))[0], light)     # still in the old colours
        self.colours.finish()
        self.assertEqual(marks(self.document.findBlockByNumber(250))[0], light)
        self.assert_as_the_lexer_says("c")

    def test_edits_while_colours_are_still_coming(self):
        # Whatever is typed, pasted, cut and undone while blocks wait: once the work is done every block is
        # drawn as the lexer reads the text from its top, and ends in the state the lexer ends its line in.
        self.patch("BURST", -1.0)
        self.patch("SLICE", -1.0)
        pieces = {
            "c": ["/*", "*/", "\n", "int x;\n", '"', "// note\n", "x = 'a';", "\n\n\n"],
            "python": ['"""', "'''", "\n", "def f():\n", "# note\n", "x = 'a'", '"', "\n\n"],
            "shell": ["cat <<EOF\n", "EOF\n", "'", '"', "\n", "echo $(date)\n", "# note\n", "$((", "))"],
            "markdown": ["```\n", "~~~\n", "# title\n", "*a*", "\n", "<!--", "-->", "text `code`\n"],
            "html": ["<script>", "</script>", "<style>", "</style>", "<!--", "-->", "\n", "<p class='a'>", "`", "/*"],
            "yaml": ["key: |\n", "  text\n", "other: 1\n", "\n", "- a: >\n", "    more\n", "# note\n"],
        }
        chooser = random.Random(20261229)
        for key, texts in pieces.items():
            self.colours.set_language(syntax.by_key(key))
            self.edit.setPlainText("".join(chooser.choice(texts) for _ in range(60)))
            for step in range(150):
                size = self.document.characterCount() - 1
                action = chooser.randrange(10)
                cursor = QTextCursor(self.document)
                cursor.setPosition(chooser.randrange(size + 1))
                if action < 5:
                    cursor.insertText(chooser.choice(texts))
                elif action < 7 and size:
                    cursor.setPosition(min(size, cursor.position() + chooser.randrange(1, 40)),
                                       QTextCursor.MoveMode.KeepAnchor)
                    cursor.removeSelectedText()
                elif action == 7:
                    cursor.insertText("".join(chooser.choice(texts) for _ in range(30)))      # a paste
                elif action == 8:
                    self.document.undo()
                else:
                    self.document.redo()
                for _ in range(chooser.randrange(4)):                # a little of the waiting work, or none
                    self.colours._work()
                if step % 50 == 49:
                    self.colours.finish()
                    self.assert_as_the_lexer_says(key)
            self.colours.finish()
            self.assert_as_the_lexer_says(key)

    def test_characters_beyond_the_basic_plane(self):
        text = 'x = "\U0001f600" + len("\U0001f600\U0001f600")  # \U0001f600 done'
        self.fill("python", text)
        kinds = self.kinds(0)
        self.assertEqual(len(kinds), len(text.encode("utf-16-le")) // 2)
        self.assertEqual(kinds[4:8], [syntax.STRING] * 4)            # the quotes and the two units between them
        self.assertIsNone(kinds[8])
        self.assertEqual(kinds[11:14], [syntax.FUNCTION] * 3)
        self.assertEqual(kinds[15:21], [syntax.STRING] * 6)
        start = len(text[:text.index("#")].encode("utf-16-le")) // 2
        self.assertEqual(kinds[start - 1], None)
        self.assertEqual(set(kinds[start:]), {syntax.COMMENT})
        self.assert_as_the_lexer_says("python")

    def test_a_line_of_200000_characters(self):
        long_line = 'char *s = "' + '\\"' * 100_000
        started = time.monotonic()
        self.fill("c", "int a; /* c */\n" + long_line + "\nint b;")
        self.insert(self.document.findBlockByNumber(1).position() + len(long_line), " x")
        self.colours.finish()
        self.assertLess(time.monotonic() - started, 20.0)
        drawn = marks(self.document.findBlockByNumber(1))
        self.assertEqual(len(drawn), len(long_line) + 2)
        self.assertEqual(drawn[10], current_styles()[syntax.STRING])
        self.assertEqual(drawn[highlighter.MAX_LINE - 2], drawn[10])
        self.assertEqual(set(drawn[highlighter.MAX_LINE:]), {None})  # only the start of such a line is read
        self.assertEqual(self.kinds(2)[:3], [syntax.TYPE] * 3)

    def copied(self) -> dict[str, bytes]:
        """Everything a copy of the whole text puts on the clipboard, in each of its forms."""
        self.edit.selectAll()
        return text_forms(self.edit.createMimeDataFromSelection())

    def test_the_document_itself_is_never_touched(self):
        text = 'import os\n\n"""doc\nstring"""\nprint(os.name)  # done\n'
        self.edit.setPlainText(text)
        self.insert(0, "# first\n")
        self.insert(0, "# second\n")
        self.document.undo()
        self.document.setModified(False)
        plain_copy = self.copied()
        self.assertGreaterEqual(set(plain_copy), {"text/plain", "text/html"})
        seen = []
        for signal in (self.document.contentsChange, self.document.contentsChanged,
                       self.document.modificationChanged, self.document.undoAvailable,
                       self.document.redoAvailable, self.document.blockCountChanged, self.edit.textChanged,
                       self.edit.modificationChanged, self.edit.undoAvailable):
            signal.connect(lambda *arguments, name=str(signal): seen.append(name))

        def state() -> tuple:
            return (self.document.revision(), self.document.isModified(), self.document.availableUndoSteps(),
                    self.document.availableRedoSteps(), self.document.toRawText(), self.document.toHtml(),
                    self.document.blockCount(), self.document.characterCount())
        before = state()
        self.colours.set_language(syntax.by_key("python"))
        self.colours.finish()
        self.assertEqual(self.kinds(1)[:6], [syntax.KEYWORD] * 6)
        testing.set_scheme("light")                                  # the colours of another theme
        self.colours.finish()
        self.assertEqual(marks(self.document.findBlockByNumber(1))[0], current_styles()[syntax.KEYWORD])
        self.colours.set_language(syntax.by_key("markdown"))         # another language
        self.colours.finish()
        self.colours.set_language(None)                              # none
        self.colours.finish()
        self.assertEqual(all_marks(self.document), [[None] * len(line) for line in ("# first\n" + text).split("\n")])
        self.colours.set_language(syntax.by_key("python"))
        testing.process(20)                                          # and the work done from the event loop
        self.assertFalse(self.colours.pending())
        self.assertEqual(self.kinds(1)[:6], [syntax.KEYWORD] * 6)
        self.assertEqual(seen, [])
        self.assertEqual(state(), before)
        # What is copied is what was copied before there were colours, byte for byte and in every form: the
        # colours are not part of the document, and neither are the states of its lines.
        self.assertEqual(self.copied(), plain_copy)
        self.assertEqual(plain_copy["text/plain"].decode("utf-8"), "# first\n" + text)
        self.assertNotIn(b"-qt-user-state", plain_copy["text/html"])
        block = self.document.firstBlock()
        while block.isValid():
            self.assertEqual(block.userState(), -1)
            self.assertIsNone(block.userData())
            block = block.next()
        self.document.redo()                                         # the step that was undone is still there
        self.assertTrue(self.document.toPlainText().startswith("# second\n# first\n"))

    def test_attaching_to_a_text_changes_nothing_but_its_revision(self):
        other = self.keep(QPlainTextEdit())
        document = other.document()
        other.setPlainText("x = 1\n")
        cursor = QTextCursor(document)
        cursor.insertText("# one\n")
        cursor.insertText("# two\n")
        document.undo()
        document.setModified(False)
        seen = []
        for signal in (document.contentsChange, document.contentsChanged, document.modificationChanged,
                       document.undoAvailable, document.redoAvailable, other.textChanged):
            signal.connect(lambda *arguments, name=str(signal): seen.append(name))
        before = (document.isModified(), document.availableUndoSteps(), document.availableRedoSteps(),
                  document.toRawText())
        revision = document.revision()
        colours = highlighter.SyntaxHighlighter(other)
        colours.set_language(syntax.by_key("python"))
        colours.attach(document)
        testing.process(20)
        self.assertFalse(colours.pending())
        self.assertEqual(kinds_drawn(document.firstBlock())[:5], [syntax.COMMENT] * 5)
        self.assertEqual(seen, [])
        self.assertEqual((document.isModified(), document.availableUndoSteps(), document.availableRedoSteps(),
                          document.toRawText()), before)
        self.assertEqual(document.revision(), revision + 1)          # what is left of Qt's own first pass
        colours.attach(document)                                     # again: nothing at all
        self.assertEqual(document.revision(), revision + 1)

    def test_a_change_of_theme_changes_the_colours(self):
        self.fill("python", "import os  # note")
        dark = current_styles()
        self.assertEqual(marks(self.document.firstBlock())[0], dark[syntax.KEYWORD])
        testing.set_scheme("light")
        testing.process(20)
        self.assertFalse(self.colours.pending())
        light = current_styles()
        self.assertNotEqual(light[syntax.KEYWORD], dark[syntax.KEYWORD])
        self.assertEqual(marks(self.document.firstBlock())[0], light[syntax.KEYWORD])
        self.assert_as_the_lexer_says("python")
        self.colours.follow_theme()                                  # the same theme again: nothing to do
        self.assertFalse(self.colours.pending())

    def test_contrast_themes_and_the_high_contrast_preset_are_followed(self):
        self.fill("python", "import os  # note")
        manager = fluent.manager()
        directory = fluent.appearance.user_dir()
        directory.mkdir(parents=True, exist_ok=True)
        record = fluent.appearance.preset_record_path()
        try:
            (directory / "compositor.toml").write_text('[accessibility]\ncontrast_theme = "dune"\n', encoding="utf-8")
            manager.reload()                                         # as the watcher does when the file changes
            self.assertEqual(manager.theme.contrast, "dune")
            testing.process(20)
            dune = highlighter.palette(tokens.Theme(contrast="dune"))
            drawn = marks(self.document.firstBlock())
            self.assertEqual(drawn[0], tuple(dune[syntax.KEYWORD]))
            self.assertEqual(drawn[0][0], manager.theme.system_colour("text"))
            self.assertTrue(drawn[0][1])                             # bold, where the colour is the text's
            self.assertEqual(drawn[-1], tuple(dune[syntax.COMMENT]))
            (directory / "compositor.toml").unlink()
            manager.reload()
            testing.set_scheme("light")
            self.colours.finish()
            self.assertIsNone(manager.theme.contrast)
            self.assertEqual(marks(self.document.firstBlock())[-1],
                             tuple(highlighter.palette(manager.theme, False)[syntax.COMMENT]))
            record.write_text("[Preset]\nCurrent=carbon\n", encoding="utf-8")
            manager.reload()                                         # the theme is the same: no signal is owed
            self.assertTrue(manager.high_contrast)
            self.colours.follow_theme()                              # the window asks when it becomes active
            self.colours.finish()
            page = manager.theme.color(highlighter.BACKGROUND)
            for mark in marks(self.document.firstBlock()):
                if mark is not None:
                    self.assertGreaterEqual(tokens.contrast(mark[0], page), 7.0)
            self.assertEqual(marks(self.document.firstBlock())[-1],
                             tuple(highlighter.palette(manager.theme, True)[syntax.COMMENT]))
        finally:
            for path in (directory / "compositor.toml", record):
                path.unlink(missing_ok=True)
            manager.reload()
        self.assertFalse(manager.high_contrast)
        self.colours.follow_theme()
        self.colours.finish()
        self.assertEqual(marks(self.document.firstBlock())[-1], current_styles()[syntax.COMMENT])

    def test_more_states_than_can_be_told_apart(self):
        self.patch("MAX_STACKS", 4)
        text = "\n".join(f"cat <<END{number}\nbody\nEND{number}\necho {number}" for number in range(30))
        self.fill("shell", text)
        self.assertLessEqual(set(self.colours._states), {0, 1, 2, 3})
        self.assertEqual(self.kinds(1), [syntax.STRING] * 4)         # the first here-documents are followed
        self.assertEqual(self.kinds(119)[:4], [syntax.FUNCTION] * 4)

    def test_it_rests_when_there_is_nothing_to_do(self):
        self.fill("c", C_TEXT)
        testing.process(5)
        self.assertFalse(self.colours._timer.isActive())
        self.insert(3, "x")                                          # a keystroke: its line, and no more
        self.assertFalse(self.colours.pending())
        testing.process(5)
        self.assertFalse(self.colours._timer.isActive())             # no timer runs while nobody types
        self.colours.set_language(None)
        testing.process(20)
        self.assertFalse(self.colours._timer.isActive())
        self.insert(3, "y")
        testing.process(5)
        self.assertFalse(self.colours._timer.isActive())

    def test_states_that_were_lost_are_found_again(self):
        self.fill("c", C_TEXT.replace("int c", "/* int c"))
        self.colours._states = self.colours._states[:2]              # as if the count of lines had been missed
        self.insert(self.document.findBlockByNumber(1).position(), "/")
        self.colours.finish()
        self.assert_as_the_lexer_says("c")
        self.colours._states = self.colours._states + [0, 0, 0]
        self.colours._later(0, 0)
        self.colours.finish()
        self.assert_as_the_lexer_says("c")

    def test_detached_it_does_nothing(self):
        self.fill("c", C_TEXT)
        self.colours.detach()
        self.assertIsNone(self.colours.document())
        self.assertFalse(self.colours.pending())
        self.assertEqual(set(self.kinds(0)), {None})
        self.insert(0, "/* ")
        testing.process(5)
        self.assertEqual(set(self.kinds(1)), {None})
        self.colours.detach()                                        # twice is harmless
        self.colours.finish()


class EditorHighlightTest(EditorTestCase):
    PYTHON = '#!/usr/bin/env python3\n"""A tool."""\nimport os\n\n\ndef main():\n    print(os.name)  # done\n'

    def patch(self, name: str, value) -> None:
        self.addCleanup(setattr, highlighter, name, getattr(highlighter, name))
        setattr(highlighter, name, value)

    def settle(self, window=None) -> None:
        """Wait until every file is in and every colour is on."""
        window = window or self.window
        self.wait(window)
        ok = testing.wait_until(lambda: not any(tab.highlighter.pending() or tab._attach_timer.isActive()
                                                for tab in window.all_tabs()), 30)
        self.assertTrue(ok, "the colours did not come")
        testing.process(5)

    def kinds(self, line: int, tab=None) -> list:
        return kinds_drawn((tab or self.tab).area.document().findBlockByNumber(line))

    def coloured(self, tab=None) -> bool:
        return any(any(row) for row in all_marks((tab or self.tab).area.document()))

    def language_shown(self, window=None) -> str:
        return (window or self.window).status.language_button.text()

    def choose(self, label: str, window=None) -> None:
        menu = (window or self.window).status.language_menu()
        next(action for action in menu.actions() if action.text() == label).trigger()
        testing.process(5)

    # --- which language ---
    def test_the_name_of_a_file_tells_its_language(self):
        self.assertEqual(self.language_shown(), "Plain text")
        self.open(self.file("tool.py", self.PYTHON))
        self.settle()
        self.assertEqual(self.language_shown(), "Python")
        self.assertEqual(self.tab.language.key, "python")
        self.assertEqual(self.kinds(2)[:6], [syntax.KEYWORD] * 6)
        self.assertEqual(set(self.kinds(1)), {syntax.STRING})
        self.assertEqual(self.kinds(5)[4:8], [syntax.FUNCTION] * 4)
        self.assertFalse(self.tab.is_modified())
        self.open(self.file("notes.txt", "def not_python():\n"))
        self.settle()
        self.assertEqual(self.language_shown(), "Plain text")
        self.assertFalse(self.coloured())
        self.assertIsNone(self.tab.language)
        self.open(self.file("unit.service", "[Unit]\nDescription=Backup\n"))
        self.settle()
        self.assertEqual(self.language_shown(), "INI")
        self.assertEqual(set(self.kinds(0)), {syntax.HEADING})
        self.window.tab_bar.setCurrentIndex(0)                       # the bar follows the tab
        self.assertEqual(self.language_shown(), "Python")
        self.trigger("new_tab")
        self.assertEqual(self.language_shown(), "Plain text")

    def test_the_first_line_tells_when_the_name_does_not(self):
        self.open(self.file("backup", "#!/bin/sh\n# nightly\necho done\n"))
        self.settle()
        self.assertEqual(self.language_shown(), "Shell")
        self.assertEqual(set(self.kinds(1)), {syntax.COMMENT})
        self.open(self.file("words", "# not a script\n"))
        self.settle()
        self.assertEqual(self.language_shown(), "Plain text")

    def test_a_new_tab_is_plain_text_until_it_is_saved(self):
        self.type("#!/bin/sh\necho hello")
        self.settle()
        self.assertEqual(self.language_shown(), "Plain text")        # nothing is guessed from what is typed
        self.assertFalse(self.coloured())
        self.answers["save_file"] = str(self.docs / "hello")
        self.trigger("save")
        self.settle()
        self.assertEqual(self.language_shown(), "Shell")             # by its first line, now that it is a file
        self.assertEqual(self.kinds(1)[:4], [syntax.FUNCTION] * 4)
        self.assertFalse(self.tab.is_modified())
        self.answers["save_file"] = str(self.docs / "hello.md")
        self.trigger("save_as")
        self.settle()
        self.assertEqual(self.language_shown(), "Markdown")
        self.assertFalse(self.tab.is_modified())
        self.assertEqual(Path(self.docs / "hello.md").read_text(), "#!/bin/sh\necho hello")

    def test_a_language_chosen_in_the_status_bar(self):
        path = self.file("data.txt", '{"name": "x", "count": 3}\n')
        self.open(path)
        self.settle()
        menu = self.window.status.language_menu()
        labels = [action.text() for action in menu.actions() if not action.isSeparator()]
        self.assertEqual(labels, ["Automatic", "Plain text"] + [language.name for language in syntax.languages()])
        self.assertEqual([action.text() for action in menu.actions() if action.isChecked()], ["Automatic"])
        self.choose("JSON")
        self.settle()
        self.assertEqual(self.language_shown(), "JSON")
        self.assertEqual(self.kinds(0)[1:7], [syntax.PROPERTY] * 6)
        self.assertEqual(self.kinds(0)[-2], syntax.NUMBER)
        self.assertEqual([action.text() for action in self.window.status.language_menu().actions()
                          if action.isChecked()], ["JSON"])
        # Choosing a language says how to look at the file; the file is as it was.
        self.assertFalse(self.tab.is_modified())
        self.assertEqual(self.window.windowTitle(), "data.txt - Text Editor")
        self.assertFalse(self.window.tab_bar.is_marked_modified(0))
        self.assertFalse(self.tab.area.document().isUndoAvailable())
        self.choose("Plain text")
        self.settle()
        self.assertEqual((self.language_shown(), self.coloured()), ("Plain text", False))
        self.choose("Python")
        self.settle()
        self.assertEqual(self.language_shown(), "Python")
        self.assertEqual(self.kinds(0)[1:7], [syntax.STRING] * 6)
        self.choose("Automatic")
        self.settle()
        self.assertEqual((self.language_shown(), self.coloured()), ("Plain text", False))
        self.assertFalse(self.tab.is_modified())
        self.assertEqual(Path(path).read_text(), '{"name": "x", "count": 3}\n')

    def test_plain_text_can_be_chosen_for_a_program_and_the_choice_stays_with_the_tab(self):
        self.open(self.file("tool.py", self.PYTHON))
        self.settle()
        self.choose("Plain text")
        self.settle()
        self.assertEqual((self.language_shown(), self.coloured()), ("Plain text", False))
        self.type("x")
        self.trigger("save")
        self.settle()
        self.assertEqual((self.language_shown(), self.coloured()), ("Plain text", False))     # not asked again
        self.choose("Automatic")
        self.settle()
        self.assertEqual((self.language_shown(), self.coloured()), ("Python", True))
        # A language chosen for an empty tab is not meant for the file that is opened into it.
        self.trigger("new_tab")
        self.choose("SQL")
        self.assertEqual(self.language_shown(), "SQL")
        self.open(self.file("list.md", "# title\n"))
        self.settle()
        self.assertEqual(self.language_shown(), "Markdown")
        self.assertEqual(set(self.kinds(0)), {syntax.HEADING})

    # --- the switch ---
    def test_the_switch_in_the_view_menu(self):
        self.open(self.file("tool.py", self.PYTHON))
        self.settle()
        action = self.window.actions_by_name["syntax_highlighting"]
        self.assertTrue(action.isCheckable() and action.isChecked())
        self.assertIn(action, self.window.view_menu.actions())
        self.assertTrue(self.coloured())
        self.trigger("syntax_highlighting")
        self.settle()
        self.assertFalse(action.isChecked())
        self.assertFalse(self.coloured())
        self.assertEqual(self.language_shown(), "Python")            # still the language of the file
        self.assertFalse(self.tab.is_modified())
        self.context.worker.wait(5)
        self.assertIs(settings.load(self.context.config_dir)["syntax_highlighting"], False)
        self.open(self.file("other.sh", "echo hi\n"))                # a file opened while it is off
        self.settle()
        self.assertFalse(self.coloured())
        page = self.window.settings_page                             # the same switch on the settings page
        self.window.show_settings()
        self.assertFalse(page.controls["syntax_highlighting"].isChecked())
        testing.click(page.controls["syntax_highlighting"])
        self.window.hide_settings()
        self.settle()
        self.assertTrue(action.isChecked())
        for tab in self.window.all_tabs():
            self.assertTrue(self.coloured(tab), tab.name())
            self.assertFalse(tab.is_modified())
        self.assertEqual(self.kinds(0)[:4], [syntax.FUNCTION] * 4)
        self.context.worker.wait(5)
        again = self.new_context()
        self.assertIs(again.settings["syntax_highlighting"], True)
        again.shutdown()

    # --- long texts ---
    def test_a_long_text_is_not_highlighted_and_the_status_bar_says_so(self):
        self.patch("MAX_CHARACTERS", 400)
        text = "".join(f"value_{number} = {number}  # note\n" for number in range(40))
        self.assertGreater(len(text), 800)
        self.open(self.file("long.py", text))
        self.settle()
        button = self.window.status.language_button
        self.assertEqual(button.text(), "Python (not highlighted)")
        self.assertEqual(button.toolTip(), "Language. Texts of more than 400 characters are not highlighted.")
        self.assertEqual(button.accessibleDescription(), "Texts of more than 400 characters are not highlighted.")
        self.assertEqual(button.accessibleName(), "Language")
        self.assertFalse(self.coloured())
        self.assertTrue(self.tab.too_large())
        notes = [label.text() for label in self.window.settings_page.findChildren(fluent.Label)]
        self.assertTrue(any("2,000,000 characters are not highlighted" in note for note in notes))
        self.assertIsNone(self.tab.highlighter.document())           # it went in without the highlighter
        self.assertFalse(self.tab.is_modified())
        cursor = self.tab.area.textCursor()                          # cut it down: the colours come
        cursor.setPosition(300)
        cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self.settle()
        self.assertEqual(button.text(), "Python")
        self.assertEqual((button.toolTip(), button.accessibleDescription()), ("Language", ""))
        self.assertTrue(self.coloured())
        self.assertEqual(self.kinds(0)[-6:], [syntax.COMMENT] * 6)
        self.tab.area.moveCursor(QTextCursor.MoveOperation.End)      # and grow it again: they go
        self.tab.area.insertPlainText("x = 1\n" * 40)
        self.settle()
        self.assertEqual(button.text(), "Python (not highlighted)")
        self.assertFalse(self.coloured())
        self.tab.area.document().undo()
        self.settle()
        self.assertEqual(button.text(), "Python")
        self.assertTrue(self.coloured())
        self.choose("Plain text")                                    # nothing to say about plain text
        self.tab.area.insertPlainText("x = 1\n" * 40)
        self.settle()
        self.assertEqual(button.text(), "Plain text")

    def test_the_limit_is_two_million_characters(self):
        self.assertEqual(highlighter.MAX_CHARACTERS, 2_000_000)
        line = "result = compute(alpha, 'beta', 12345)  # a comment that says little\n"
        path = self.file("large.py", line * (highlighter.MAX_CHARACTERS // len(line) + 1))
        started = time.monotonic()
        self.open(path)
        self.settle()
        self.assertLess(time.monotonic() - started, 20.0)
        self.assertEqual(self.language_shown(), "Python (not highlighted)")
        self.assertIsNone(self.tab.highlighter.document())
        self.assertFalse(self.coloured())
        self.tab.area.moveCursor(QTextCursor.MoveOperation.End)
        started = time.monotonic()
        for _ in range(20):
            testing.type_text(self.tab.area, "x")
        self.assertLess(time.monotonic() - started, 2.0)

    def test_a_text_at_the_limit_does_not_hold_up_the_window(self):
        line = "result = compute(alpha, 'beta', 12345)  # a comment that says little\n"
        count = (highlighter.MAX_CHARACTERS - 1000) // len(line)
        path = self.file("big.py", line * count)
        gaps: list[float] = []
        last = [time.monotonic()]
        self.window.open_paths([path])
        tab = self.tab
        waited = time.monotonic()
        while tab.loading or tab.highlighter.pending() or self.window.worker.pending():
            testing.process()
            now = time.monotonic()
            gaps.append(now - last[0])
            last[0] = now
            self.assertLess(now - waited, 120)
        self.assertLess(max(gaps), 1.0, f"the window was held up for {max(gaps):.2f} s")
        self.assertGreater(len(gaps), 20)
        self.assertEqual(self.language_shown(), "Python")
        self.assertEqual(self.kinds(count - 1)[:6], [None] * 6)
        self.assertEqual(self.kinds(count - 1)[-8:], [syntax.COMMENT] * 8)
        self.assertFalse(tab.is_modified())
        # A triple quote at the very top turns the whole file into a string: the keystrokes stay quick.
        tab.area.moveCursor(QTextCursor.MoveOperation.Start)
        started = time.monotonic()
        for character in '"""':
            testing.type_text(tab.area, character)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(self.kinds(0)[:3], [syntax.STRING] * 3)
        self.assertTrue(tab.highlighter.pending())
        self.settle()
        self.assertEqual(set(self.kinds(count - 1)), {syntax.STRING})

    # --- the file stays as it is ---
    def test_highlighting_never_marks_or_changes_a_file(self):
        path = self.file("tool.py", self.PYTHON)
        self.open(path)
        self.settle()
        tab = self.tab
        document = tab.area.document()

        def untouched() -> None:
            self.settle()
            self.assertFalse(tab.is_modified())
            self.assertEqual(self.window.windowTitle(), "tool.py - Text Editor")
            self.assertFalse(self.window.tab_bar.is_marked_modified(0))
            self.assertEqual((document.availableUndoSteps(), document.availableRedoSteps()), (0, 0))
            self.assertEqual(tab.text(), self.PYTHON)
        untouched()
        self.assertTrue(self.coloured())
        testing.set_scheme("light")
        untouched()
        self.choose("Shell")
        untouched()
        self.choose("Automatic")
        untouched()
        self.trigger("syntax_highlighting")
        untouched()
        self.trigger("syntax_highlighting")
        untouched()
        self.assertTrue(self.coloured())
        self.assertIsNone(self.window.session_states()[0].text)     # the session has nothing to keep of it
        self.assertEqual(self.asked, [])
        self.window.close_tab(0)                                     # closes without a question
        testing.process(10)
        self.assertEqual(self.asked, [])
        self.assertEqual(Path(path).read_text(), self.PYTHON)

    def test_what_is_saved_is_the_text(self):
        self.open(self.file("tool.py", self.PYTHON))
        self.settle()
        self.tab.area.moveCursor(QTextCursor.MoveOperation.End)
        self.type("# end\n")
        target = str(self.docs / "copy.py")
        self.answers["save_file"] = target
        self.trigger("save_as")
        self.settle()
        self.assertEqual(Path(target).read_bytes(), (self.PYTHON + "# end\n").encode("utf-8"))
        self.assertFalse(self.tab.is_modified())
        self.assertEqual(self.kinds(7), [syntax.COMMENT] * 5)

    def test_a_save_that_ends_while_colours_are_still_coming_leaves_no_mark(self):
        self.patch("BURST", -1.0)
        self.patch("SLICE", -1.0)
        path = self.file("many.py", "".join(f"value_{number} = {number}  # note\n" for number in range(4000)))
        self.window.open_paths([path])
        self.wait()
        tab = self.tab
        self.assertTrue(tab.highlighter.pending())
        testing.type_text(tab.area, '"')                             # a quote at the top: more to do, and a change
        self.assertTrue(tab.is_modified())
        self.window.actions_by_name["save"].trigger()                # the file is being written...
        self.assertTrue(tab.saving)
        tab._attach_highlighter()                                    # (this waits for the save, and has nothing to do)
        for _ in range(50):
            tab.highlighter._work()                                  # ...while colours are put on
        self.assertTrue(tab.highlighter.pending())
        self.wait()
        self.assertFalse(tab.is_modified())                          # the save knew its text was the current one
        self.assertFalse(self.window.tab_bar.is_marked_modified(0))
        self.assertTrue(tab.highlighter.pending())
        tab.highlighter.finish()
        self.assertEqual(self.kinds(3999)[-6:], [syntax.COMMENT] * 6)
        self.assertFalse(tab.is_modified())
        self.assertEqual(Path(path).read_text()[:12], '"value_0 = 0')

    def test_a_text_that_went_in_without_colours_gets_them_when_no_save_is_under_way(self):
        self.context.settings["syntax_highlighting"] = False
        self.context.settings_changed()
        self.open(self.file("tool.py", self.PYTHON))
        self.settle()
        tab = self.tab
        self.assertIsNone(tab.highlighter.document())
        self.type("#")
        tab.saving = True                                            # as if the file were being written
        self.context.settings["syntax_highlighting"] = True
        self.context.settings_changed()
        testing.process(20)
        self.assertIsNone(tab.highlighter.document())                # not now
        self.assertFalse(self.coloured())
        tab.saving = False
        self.trigger("save")                                         # the end of a save asks again
        self.settle()
        self.assertIsNotNone(tab.highlighter.document())
        self.assertTrue(self.coloured())
        self.assertFalse(tab.is_modified())
        self.assertEqual(tab.area.document().availableUndoSteps(), 1)

    def test_copying_carries_no_colours(self):
        self.open(self.file("tool.py", self.PYTHON))
        self.settle()
        self.trigger("select_all")
        self.trigger("copy")
        clipboard = QGuiApplication.clipboard()
        self.assertEqual(clipboard.text(), self.PYTHON)
        coloured = text_forms(clipboard.mimeData())
        self.assertGreaterEqual(set(coloured), {"text/plain", "text/html"})
        html = clipboard.mimeData().html().lower()
        for kind in (syntax.KEYWORD, syntax.STRING, syntax.COMMENT, syntax.FUNCTION):
            self.assertNotIn(current_styles()[kind][0].lower(), html)
        self.assertNotIn("-qt-user-state", html)
        self.trigger("syntax_highlighting")                          # the same copy without the colours
        self.settle()
        self.assertFalse(self.coloured())
        self.trigger("copy")
        self.assertEqual(text_forms(clipboard.mimeData()), coloured)

    @unittest.skipUnless(printing.AVAILABLE, "QtPrintSupport is not installed")
    def test_printing_carries_no_colours(self):
        self.open(self.file("tool.py", self.PYTHON))
        self.settle()
        drawn = []
        original = printing.QTextLayout

        class Recorder(original):                                    # what the print job lays out, line by line
            def __init__(self, text, *arguments):
                super().__init__(text, *arguments)
                drawn.append((text, self))
        printing.QTextLayout = Recorder
        try:
            printer = printing.QPrinter(printing.QPrinter.PrinterMode.ScreenResolution)
            printer.setOutputFormat(printing.QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(self.tmp / "out.pdf"))
            self.window.print_tab(self.tab, printer)
            self.assertTrue(testing.wait_until(lambda: self.window._print_job is None, 30))
        finally:
            printing.QTextLayout = original
        self.assertEqual([text for text, _layout in drawn], self.PYTHON.split("\n"))
        for _text, layout in drawn:
            self.assertEqual(layout.formats(), [])
        self.assertTrue((self.tmp / "out.pdf").read_bytes().startswith(b"%PDF"))
        self.assertFalse(self.tab.is_modified())
        self.assertTrue(self.coloured())

    # --- the session ---
    def test_the_session_keeps_the_language_chosen_for_a_tab(self):
        first = self.file("notes.txt", "select 1;\n")
        second = self.file("tool.py", self.PYTHON)
        self.open(first, second)
        self.settle()
        self.choose("Plain text")                                    # tool.py as plain text
        self.window.tab_bar.setCurrentIndex(0)
        self.choose("SQL")                                           # notes.txt as SQL
        self.trigger("new_tab")
        self.type('{"draft": true}')
        self.choose("JSON")                                          # an unsaved tab as JSON
        self.trigger("new_tab")
        self.type("left alone")
        self.settle()
        states = self.window.session_states()
        self.assertEqual([state.language for state in states], ["sql", syntax.PLAIN, "json", ""])
        self.window._session_timer.stop()                            # choosing was enough to have it written
        self.window.save_session_soon()
        self.wait()
        self.assertEqual([state.language for state in session.load(self.context.state_dir)[0]],
                         ["sql", syntax.PLAIN, "json", ""])
        self.window.close()
        testing.process(10)
        context = self.new_context()
        window = self.new_window(context, restore=True)
        try:
            self.settle(window)
            tabs = window.all_tabs()
            self.assertEqual([tab.name() for tab in tabs], ["notes.txt", "tool.py", "Untitled", "Untitled 2"])
            self.assertEqual([tab.language_choice for tab in tabs], ["sql", syntax.PLAIN, "json", ""])
            self.assertEqual([tab.language.key if tab.language else None for tab in tabs],
                             ["sql", None, "json", None])
            self.assertEqual([self.coloured(tab) for tab in tabs], [True, False, True, False])
            self.assertEqual(self.kinds(0, tabs[0])[:6], [syntax.KEYWORD] * 6)
            self.assertEqual(self.kinds(0, tabs[2])[1:8], [syntax.PROPERTY] * 7)
            self.assertEqual([tab.is_modified() for tab in tabs], [False, False, True, True])
            window.tab_bar.setCurrentIndex(2)
            self.assertEqual(self.language_shown(window), "JSON")
            self.assertEqual([action.text() for action in window.status.language_menu().actions()
                              if action.isChecked()], ["JSON"])
        finally:
            self.discard(window)
            context.shutdown()

    # --- the controls ---
    def test_the_language_can_be_reached_and_read_without_a_pointer(self):
        status = self.window.status
        button = status.language_button
        self.assertEqual((button.accessibleName(), button.toolTip()), ("Language", "Language"))
        self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.TabFocus)
        self.assertTrue(button.isEnabled())
        status.encoding_button.setFocus()
        self.assertIs(testing.press_tab(), button)                   # after the encoding, in the order of the bar
        self.assertGreater(button.x(), status.encoding_button.x())
        opened = []
        original = fluent.MenuFlyout.exec_at                         # the menu would wait for a choice
        fluent.MenuFlyout.exec_at = lambda menu, anchor, placement="bottom": opened.append(
            [action.text() for action in menu.actions()][:2])
        try:
            testing.key(button, Qt.Key.Key_Space)                    # the key that presses a button
        finally:
            fluent.MenuFlyout.exec_at = original
        self.assertEqual(opened, [["Automatic", "Plain text"]])
        action = self.window.actions_by_name["syntax_highlighting"]
        self.assertEqual(action.text(), "Syntax highlighting")
        self.assertEqual([entry.text() for entry in self.window.view_menu.actions()][-1], "Syntax highlighting")
        switch = self.window.settings_page.controls["syntax_highlighting"]
        self.assertIsInstance(switch, fluent.ToggleSwitch)
        self.assertNotEqual(switch.focusPolicy(), Qt.FocusPolicy.NoFocus)
        path = self.file("long.txt", "line of text\n" * 300000)      # while a file loads, the bar waits
        self.window.open_paths([path])
        self.assertFalse(button.isEnabled())
        testing.click(self.tab.cancel_button)
        self.wait()
        self.assertTrue(button.isEnabled())

    def test_the_page_behind_the_text_is_what_the_colours_are_checked_against(self):
        self.assertEqual(highlighter.BACKGROUND, "layer")
        for scheme in ("dark", "light"):
            for glass in (False, True):
                testing.set_scheme(scheme)
                testing.set_glass(glass)
                image = self.window.grab().toImage()
                self.assertEqual(image.pixelColor(450, 300).name(), fluent.qcolor(highlighter.BACKGROUND).name(),
                                 (scheme, glass))

    def on_screen(self) -> set[str]:
        """The colours of the text as the window draws it (enlarged, so that letters have pixels of their own)."""
        image = self.window.grab().toImage()
        return {image.pixelColor(x, y).name().upper() for x in range(0, 700, 2) for y in range(90, 500, 2)}

    def test_the_theme_changes_while_a_file_is_open(self):
        self.open(self.file("tool.py", "import os\n"))
        for _ in range(30):
            self.window.step_zoom(1)
        self.settle()
        dark = marks(self.tab.area.document().firstBlock())[0]
        self.assertEqual(dark, current_styles()[syntax.KEYWORD])
        self.assertIn(dark[0], self.on_screen())
        page = self.window.settings_page                             # the App theme of the settings page
        page.controls["theme"].setCurrentIndex(page.controls["theme"].findData("light"))
        self.settle()
        light = marks(self.tab.area.document().firstBlock())[0]
        self.assertNotEqual(light, dark)
        self.assertEqual(light, current_styles()[syntax.KEYWORD])
        self.assertGreaterEqual(tokens.contrast(light[0], fluent.theme().color(highlighter.BACKGROUND)), 4.5)
        drawn = self.on_screen()                                     # and that is what is on the screen
        self.assertIn(light[0], drawn)
        self.assertNotIn(dark[0], drawn)
        # Selected text is drawn as every selection is: in the colour that is readable on the selection.
        self.trigger("select_all")
        selected = self.on_screen()
        self.assertNotIn(light[0], selected)
        self.assertIn(fluent.qcolor("on-accent").name().upper(), selected)
        self.assertFalse(self.tab.is_modified())

    def test_no_colour_is_written_in_the_sources(self):
        package = Path(highlighter.__file__).resolve().parents[1]
        pattern = re.compile(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b|rgba?\(|QColor\(\s*\d|Qt\.GlobalColor")
        for name in ("syntax.py", "languages.py", "ui/highlighter.py", "ui/statusbar.py", "ui/editor.py"):
            for number, line in enumerate((package / name).read_text(encoding="utf-8").splitlines(), start=1):
                self.assertIsNone(pattern.search(line), f"{name}:{number}: {line.strip()}")
        source = (package / "ui" / "highlighter.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("QColor("), 1)                # the one place a format gets its colour
        self.assertIn("QColor(style.colour)", source)


if __name__ == "__main__":
    unittest.main()
