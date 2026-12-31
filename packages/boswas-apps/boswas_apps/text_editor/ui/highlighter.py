"""Syntax highlighting: the colours of the kinds of text, and the highlighter that puts them on a document.

``palette(theme)`` is the one place that says which colour a kind of text
has. It names colours of the theme (roles, and shades of the token
palette as the terminal's scheme does) and never a value of its own; each is
moved towards the text colour as far as it takes to keep 4.5:1 against the
page of the editor, and 7:1 in a contrast theme and with the high-contrast
preset, which promise that for all text. A contrast theme has few colours
by design: there the kinds share its system colours and are told apart by
weight and slant as well.

``SyntaxHighlighter`` is a QSyntaxHighlighter. The colours are formats of
the text layout, not of the document: nothing of them is saved, copied,
printed or undone, and the document is not marked as changed. Three things
are done differently from a plain QSyntaxHighlighter, for the sake of the
window and of the file:

- **Work is done in slices.** Qt asks for the blocks an edit touched. What
  follows from them (open a comment at the top of a file and every line
  below changes) and what of a large paste does not fit into ``BURST`` is
  left for later and done ``SLICE`` by ``SLICE`` from the event loop, so
  typing and scrolling go on meanwhile.
- **The state of a line is kept here, not in the block.** Qt would have it
  in the user state of the block and go on to the next block whenever it
  changes; but a block's user state is written into the HTML of a copy
  (``-qt-user-state``), so text copied from a highlighted file would not be
  what it was before. The states are a list beside the document, kept in
  step with its lines, and going on to the next block is done here.
- **Qt's ``rehighlight`` is not used.** Qt's own passes over a document
  open an edit block on it: its revision goes up and it reports a change of
  its contents, which would leave a file "modified" after it was saved.
  The passes here set the formats of each layout directly. The pass Qt
  makes after ``setDocument`` cannot be prevented, so ``attach`` runs it at
  once, with the highlighter doing nothing and the document reporting
  nothing; what is left of it is that the revision of the document goes up
  by one. The editor attaches while a document is still empty wherever it
  can, and otherwise when no save is under way.
"""

from __future__ import annotations

import time
from bisect import bisect_left
from typing import NamedTuple

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextBlock, QTextCharFormat, QTextDocument, QTextLayout

import boswas_fluent as fluent
from boswas_fluent import tokens

from .. import syntax

MAX_CHARACTERS = 2_000_000      # a longer text is not highlighted (one this long takes about a second in all)
MAX_LINE = 20_000               # characters of a line that are read; what follows them keeps the text colour
BURST = 0.012                   # seconds an edit may spend on colours before the rest is left for later
SLICE = 0.008                   # seconds of that later work before the window gets its turn again
MAX_STACKS = 4096               # different states at the ends of lines that are told apart in one document

BACKGROUND = "layer"            # what a tab paints behind its text (EditorTab.paintEvent)
# The colour of each kind as a name for Theme.color: in the dark scheme, in the light one, in a contrast theme.
COLOURS = {
    syntax.COMMENT: ("text-muted", "text-muted", "text-muted"),
    syntax.KEYWORD: ("lilac.300", "lilac.700", "text"),
    syntax.STRING: ("green.300", "green.700", "info-text"),
    syntax.NUMBER: ("sun.400", "sun.800", "accent-text"),
    syntax.TYPE: ("mint.300", "mint.700", "accent-text"),
    syntax.FUNCTION: ("azure.300", "azure.700", "text"),
    syntax.VARIABLE: ("coral.300", "coral.700", "text"),
    syntax.PROPERTY: ("sky.300", "sky.700", "info-text"),
    syntax.TAG: ("coral.300", "coral.700", "text"),
    syntax.META: ("orchid.300", "orchid.700", "text-muted"),
    syntax.HEADING: ("azure.300", "azure.700", "text"),
    syntax.EMPHASIS: ("text", "text", "text"),
    syntax.STRONG: ("text", "text", "text"),
    syntax.LINK: ("info-text", "info-text", "info-text"),
    syntax.INSERTED: ("success-text", "success-text", "success-text"),
    syntax.DELETED: ("danger-text", "danger-text", "danger-text"),
    syntax.CHANGED: ("info-text", "info-text", "info-text"),
}
BOLD = frozenset({syntax.HEADING, syntax.STRONG})
ITALIC = frozenset({syntax.COMMENT, syntax.EMPHASIS})
UNDERLINED = frozenset({syntax.LINK})
# What a contrast theme draws in its text colour is set apart by weight or slant.
CONTRAST_BOLD = frozenset({syntax.KEYWORD, syntax.TAG, syntax.HEADING, syntax.STRONG})
CONTRAST_ITALIC = frozenset({syntax.COMMENT, syntax.EMPHASIS, syntax.TYPE, syntax.VARIABLE})


class Style(NamedTuple):
    colour: str                 # #RRGGBB
    bold: bool
    italic: bool
    underlined: bool


def required_contrast(theme: tokens.Theme, strict: bool = False) -> float:
    """The contrast every kind of text keeps against the page: 7:1 in a contrast theme and where ``strict``
    (the high-contrast preset) asks for it, 4.5:1 otherwise."""
    return tokens.CONTRAST_TEXT if theme.contrast or strict else tokens.TEXT_CONTRAST


def readable(colour: str, background: str, text: str, ratio: float) -> str:
    """``colour``, moved towards ``text`` just far enough to have ``ratio`` against ``background``."""
    if tokens.contrast(colour, background) >= ratio:
        return colour
    for step in range(1, round(1 / tokens.CONTRAST_STEP) + 1):
        candidate = tokens.blend(colour, text, step * tokens.CONTRAST_STEP)
        if tokens.contrast(candidate, background) >= ratio:
            return candidate
    return text


def palette(theme: tokens.Theme, strict: bool = False) -> dict[str, Style]:
    """How each kind of text is drawn in ``theme``. ``strict`` asks for 7:1 where the theme itself does not."""
    column = 2 if theme.contrast else 0 if theme.is_dark else 1
    background, text = theme.color(BACKGROUND), theme.color("text")
    ratio = required_contrast(theme, strict)
    bold = CONTRAST_BOLD if theme.contrast else BOLD
    italic = CONTRAST_ITALIC if theme.contrast else ITALIC
    return {kind: Style(readable(theme.color(names[column]), background, text, ratio), kind in bold,
                        kind in italic, kind in UNDERLINED)
            for kind, names in COLOURS.items()}


def _units(text: str, spans: list) -> list:
    """``spans`` of a Python string as positions in UTF-16, where a character beyond U+FFFF counts twice."""
    wide = [index for index, character in enumerate(text) if character > "\uffff"]
    converted = []
    for start, length, kind in spans:
        first = start + bisect_left(wide, start)
        last = start + length + bisect_left(wide, start + length)
        converted.append((first, last - first, kind))
    return converted


class SyntaxHighlighter(QSyntaxHighlighter):
    """Colours a document by a language of ``syntax``; see the module text for how it differs from Qt's own.

    ``attach`` and ``detach`` choose the document, ``set_language`` the language (None: no colours). The state
    of a line is the number of the stack of lexer states it ends in (-1: not read yet).
    """

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lexer: syntax.Lexer | None = None
        self._formats: dict[str, QTextCharFormat] = {}
        self._stacks: list[tuple] = []
        self._numbers: dict[tuple, int] = {}
        self._states: list[int] = []         # of every block of the document
        self._first = self._last = -1        # the blocks still to do: first to last, then on while states change
        self._burst: float | None = None     # when the edit being answered began
        self._next = -1                      # the block after an edit whose line now ends in another state
        self._edit_end = 0                   # the last block of the edit Qt is asking about
        self._skip = False                   # the rest of that edit is left for later
        self._idle = False                   # attached, and Qt is making the pass that cannot be prevented
        self._look: tuple = ()               # the theme the formats were made for
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._work)
        self.follow_theme()
        fluent.manager().changed.connect(self.follow_theme)

    # --- what the editor asks for ---
    def attach(self, document: QTextDocument) -> None:
        """Follow ``document``. Its text, its undo steps and whether it counts as changed stay as they are,
        and it reports nothing; its revision goes up by one (see the module text)."""
        if self.document() is document:
            return
        self.detach()
        document.contentsChange.connect(self._before_change)     # before Qt's own answer to a change
        self._idle = True
        blocked = document.blockSignals(True)
        try:
            self.setDocument(document)
            self.rehighlight()               # Qt would do this a moment later; now it finds nothing to do
        finally:
            document.blockSignals(blocked)
            self._idle = False
        document.contentsChange.connect(self._after_change)      # and after it
        self._states = [-1] * document.blockCount()
        if self._lexer is not None:
            self._all()

    def detach(self) -> None:
        """Stop following the document. Meant for an empty document: Qt takes the colours off every block of
        it at once, and here too the revision goes up by one."""
        document = self.document()
        if document is None:
            return
        document.contentsChange.disconnect(self._before_change)
        document.contentsChange.disconnect(self._after_change)
        self._first = self._last = self._next = -1
        self._states = []
        self._timer.stop()
        self._burst = None
        blocked = document.blockSignals(True)
        try:
            self.setDocument(None)
        finally:
            document.blockSignals(blocked)

    def language(self) -> syntax.Language | None:
        return self._lexer.language if self._lexer is not None else None

    def set_language(self, language: syntax.Language | None) -> None:
        """Colour the text as ``language`` from now on; None takes the colours off."""
        lexer = language.lexer if language is not None else None
        if lexer is self._lexer:
            return
        self._lexer = lexer
        self._stacks = [lexer.root] if lexer is not None else []
        self._numbers = {lexer.root: 0} if lexer is not None else {}
        self._all()

    def follow_theme(self, _theme: object = None) -> None:
        """Take the colours of the theme as it is now, if they are not the ones in use. The theme manager says
        when the theme changed; that the high-contrast preset was chosen it does not always say (only when
        that turned glass off), so the window asks here whenever it becomes the active one."""
        manager = fluent.manager()
        look = (manager.theme, manager.high_contrast)
        if look == self._look:
            return
        self._look = look
        formats = {}
        for kind, style in palette(*look).items():
            text = QTextCharFormat()
            text.setForeground(QColor(style.colour))
            if style.bold:
                text.setFontWeight(QFont.Weight.Bold)
            if style.italic:
                text.setFontItalic(True)
            if style.underlined:
                text.setFontUnderline(True)
            formats[kind] = text
        self._formats = formats
        document = self.document()
        if self._lexer is not None and document is not None:
            self._later(0, document.blockCount() - 1)        # every block again; their states are what they were

    def pending(self) -> bool:
        """Whether blocks are still waiting for their colours."""
        return self._first >= 0

    def finish(self) -> None:
        """Do all the work that is left now (tests)."""
        while self._first >= 0 and self.document() is not None:
            self._slice(float("inf"))

    def stack(self, number: int) -> tuple | None:
        """The lexer states the line of block ``number`` ends in; None while it has not been read (tests)."""
        state = self._states[number]
        return self._stacks[state] if state >= 0 else None

    # --- the work ---
    def _all(self) -> None:
        """Every block is to be done again, from the first: what was known of their states is void."""
        document = self.document()
        if document is not None:
            self._states = [-1] * document.blockCount()
            self._later(0, document.blockCount() - 1)

    def _later(self, first: int, last: int) -> None:
        self._first = first if self._first < 0 else min(self._first, first)
        self._last = max(self._last, last)
        if not self._timer.isActive():
            self._timer.start()

    def _before_change(self, position: int, _removed: int, added: int) -> None:
        # The text changed from ``position`` on. Lines put in or taken out there move the states of the lines
        # below with them; the line that now ends the changed part stands where the one that ended it stood,
        # so that its old state is the one the line after it was read with.
        document = self.document()
        states = self._states
        grown = document.blockCount() - len(states)
        block = document.findBlock(position)
        first = block.blockNumber() if block.isValid() else max(document.blockCount() - 1, 0)
        if grown > 0:
            states[first:first] = [-1] * grown
        elif grown < 0:
            del states[first:first - grown]
        block = document.findBlock(position + added + 1)             # as far as Qt goes, at the most
        self._edit_end = block.blockNumber() if block.isValid() else document.blockCount() - 1
        if len(states) != document.blockCount():         # cannot be; rather all again than a wrong colour
            self._all()
        elif self._first >= 0:
            # The blocks that wait are the same blocks after the change: below it they move with its lines.
            if self._edit_end - grown < self._first:     # the change lies wholly above them
                self._first += grown
                self._last += grown
            elif first <= self._last:                    # it reaches into them
                self._first = min(self._first, first)
                self._last += max(grown, 0)
        self._next = -1
        self._skip = False

    def _after_change(self, _position: int, _removed: int, _added: int) -> None:
        # Qt has asked for the blocks of the change. If the last of them now ends in another state, the blocks
        # after it are read again, for as long as that goes on and the keystroke may take.
        number, self._next = self._next, -1
        if number < 0 or self._lexer is None:
            return
        deadline = (self._burst if self._burst is not None else time.monotonic()) + BURST
        block = self.document().findBlockByNumber(number)
        while block.isValid():
            if time.monotonic() > deadline:
                self._later(number, number)
                break
            if not self._apply(block, number):
                break
            block = block.next()
            number += 1

    def _number(self, stack: tuple) -> int:
        number = self._numbers.get(stack)
        if number is None:
            if len(self._stacks) >= MAX_STACKS:
                return 0                     # too many to tell apart: the next line starts afresh
            number = self._numbers[stack] = len(self._stacks)
            self._stacks.append(stack)
        return number

    def _read(self, text: str, state: int) -> tuple[list, int]:
        """What to colour in a line that follows a line in ``state``, and the state it ends in."""
        stacks = self._stacks
        if len(text) > MAX_LINE:
            text = text[:MAX_LINE]
        spans, stack = self._lexer.lex(text, stacks[state] if 0 <= state < len(stacks) else stacks[0])
        if not text.isascii() and max(text) > "\uffff":
            spans = _units(text, spans)
        return spans, self._number(stack)

    def highlightBlock(self, text: str) -> None:
        # Called by Qt for each block of an edit, in their order.
        if self._lexer is None or self._idle or self._skip:
            return
        number = self.currentBlock().blockNumber()
        now = time.monotonic()
        if self._burst is None:
            self._burst = now
            if not self._timer.isActive():
                self._timer.start()          # the event loop ends the burst
        elif now - self._burst > BURST:
            # This block and the rest of the edit come with the next slices; Qt takes their old colours off.
            self._later(number, max(number, self._edit_end))
            self._next = -1
            self._skip = True
            return
        states = self._states
        if number >= len(states):            # cannot be (see _before_change); rather all again than a wrong colour
            self._all()
            return
        spans, state = self._read(text, states[number - 1] if number else 0)
        formats = self._formats
        for start, length, kind in spans:
            self.setFormat(start, length, formats[kind])
        self._next = number + 1 if state != states[number] else -1
        states[number] = state

    def _work(self) -> None:
        self._burst = None
        if self._first < 0 or self.document() is None:
            self._timer.stop()
            return
        self._slice(time.monotonic() + SLICE)

    def _slice(self, deadline: float) -> None:
        """Do the blocks that wait until ``deadline``; at least one."""
        document = self.document()
        if len(self._states) != document.blockCount():
            self._all()
        first, last = self._first, min(self._last, document.blockCount() - 1)
        self._first = self._last = -1
        block = document.findBlockByNumber(first)
        if not block.isValid():
            self._timer.stop()
            return
        number, start, stop = first, block.position(), block.position()
        changed = False
        try:
            while block.isValid() and (number <= last or changed):
                if number > first and time.monotonic() >= deadline:
                    self._later(number, max(last, number))
                    break
                changed = self._apply(block, number)
                stop = block.position() + block.length()
                block = block.next()
                number += 1
        finally:
            # One notice for the whole slice: the layout draws these blocks again. No signal of the document.
            document.markContentsDirty(start, stop - start)
        if self._first < 0:
            self._timer.stop()

    def _apply(self, block: QTextBlock, number: int) -> bool:
        """Colour one block; True when its line ends in another state than before, so that the next block is
        to be done as well."""
        layout = block.layout()
        if self._lexer is None:
            layout.clearFormats()
            return False
        states = self._states
        spans, state = self._read(block.text(), states[number - 1] if number else 0)
        formats = self._formats
        ranges = []
        for start, length, kind in spans:
            item = QTextLayout.FormatRange()
            item.start, item.length, item.format = start, length, formats[kind]
            ranges.append(item)
        layout.setFormats(ranges)
        changed = state != states[number]
        states[number] = state
        return changed
