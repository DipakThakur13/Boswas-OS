"""Text in the conversation: as it stands, laid out as an answer, and blocks of code with Copy and Run.

    Prose        text from outside as plain text, as high as it is
    Styled       the lines of an answer (``markup.lines``): headings, lists, tables, strong and code
    CodeBlock    a block of code; where it is a command, Run, and below it the small terminal it runs in
    AnswerText   a whole answer, as it comes: ``Styled`` and ``CodeBlock``s one under the other

The model's words go into a document letter by letter with ``insertText``, never as HTML or Markdown: nothing in
them can become a link, a picture or anything else than text.
"""

from __future__ import annotations

import math

import boswas_fluent as fluent
from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import (QFont, QFontMetrics, QGuiApplication, QPainter, QTextBlockFormat, QTextCharFormat,
                           QTextCursor, QTextFrameFormat, QTextLength, QTextOption, QTextTableFormat)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget

from ..terminal.view import default_font_family
from . import jobs, markup

GAP = 10                                # between the paragraphs of an answer
STEP = 22                               # how far a list stands in, at the normal text size
DRAW_MS = 40                            # while an answer comes, it is laid out this often at most


def mono_font():
    """The family of Terminal at the size of the text around it."""
    font = fluent.font("body")
    font.setFamilies([default_font_family()])
    return font


class Prose(QTextBrowser):
    """Text from outside (the model's words, a tool's result, the engine's messages) as plain text.

    It is never given anything but plain text, so nothing in it is markup and nothing is a link. It can be
    selected with the pointer and the keyboard and read by a screen reader as a text; it wraps anywhere (a path
    or a line of JSON has no spaces to break at) and is as high as its text, so the page scrolls, not the text.
    ``style``: a step of the type ramp, or ``mono``.
    """

    def __init__(self, text: str = "", name: str = "", parent: QWidget | None = None, *, style: str = "body") -> None:
        super().__init__(parent)
        self._style = style
        self.setProperty("fluentArticle", True)             # the toolkit's look for text without a box of its own
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setReadOnly(True)
        self.setAcceptRichText(False)
        self.setUndoRedoEnabled(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                     | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.document().setDocumentMargin(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if style != "body":
            self.setFont(self._own_font())
        if name:
            self.setAccessibleName(name)
        self.set_text(text)

    def _own_font(self):
        return mono_font() if self._style == "mono" else fluent.font(self._style)

    def text(self) -> str:
        return self.toPlainText()

    def set_text(self, text: str) -> None:
        self.setPlainText(text)
        self._fit()

    def fluent_text_size_changed(self) -> None:
        """The text size changed while the window is open: the step of the type ramp at the new size. (Given
        so that Qt keeps it when the application is styled again, and to the viewport too.)"""
        if self._style != "body":
            fluent.set_font(self, self._own_font())

    def _fit(self) -> None:
        document = self.document()
        document.setTextWidth(max(1, self.viewport().width()))
        height = math.ceil(document.size().height()) + 2 * self.frameWidth()
        height = max(height, QFontMetrics(self.font()).lineSpacing())
        if height != self.height() or self.minimumHeight() != height:
            self.setFixedHeight(height)
        # As high as its text: nothing to scroll. (Qt counts what can be scrolled when the box is resized, and
        # not again when it is given its height here while it is being shown: a box that was laid out anew
        # while its page was not open, as after a change of the text size, could then be moved by the keyboard
        # by the lines it had been too low for.)
        if self.verticalScrollBar().maximum():
            self.verticalScrollBar().setRange(0, 0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()

    def wheelEvent(self, event) -> None:
        event.ignore()                                      # the page scrolls: the text has nothing to scroll


class Styled(Prose):
    """The text of an answer laid out (``markup.lines``). What is not one of the few marks stands as written."""

    def __init__(self, piece: markup.Text, name: str = "", parent: QWidget | None = None) -> None:
        self.piece = markup.Text("")
        super().__init__("", name, parent)
        self.show_piece(piece)
        fluent.manager().changed.connect(self._theme_changed)

    def show_piece(self, piece: markup.Text) -> None:
        self.piece = piece
        self._draw()

    def _theme_changed(self, *_theme) -> None:
        self._draw()                                        # the ground of code and the sizes are the theme's

    def fluent_text_size_changed(self) -> None:
        self._draw()

    @staticmethod
    def _letters(kind: str, heading: int = 0) -> QTextCharFormat:
        letters = QTextCharFormat()
        if heading:
            letters.setFont(fluent.font("subtitle" if heading <= 2 else "body-large"))
        if heading or kind == "strong":
            letters.setFontWeight(QFont.Weight.DemiBold)
        if kind == "code":
            if not heading:
                letters.setFont(mono_font())
            letters.setBackground(fluent.qcolor("fill-subtle-pressed"))
        return letters

    def _put(self, cursor: QTextCursor, runs, heading: int = 0, strong: bool = False) -> None:
        for run in runs:
            cursor.insertText(run.text, self._letters(run.kind or ("strong" if strong else ""), heading))

    def _draw(self) -> None:
        self.document().clear()
        self.document().setDefaultFont(self.font())
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        fresh, gap, previous = True, False, ""
        for line in markup.lines(self.piece.text):
            if line.kind == "blank":
                gap = True
                continue
            if line.kind == "table":
                self._table(cursor, line.rows, 0 if fresh else GAP)
                fresh, gap, previous = True, True, "table"  # the block Qt keeps after a table is the next line's
                continue
            block = QTextBlockFormat()
            block.setTopMargin(0 if not previous else GAP if gap or "heading" in (line.kind, previous)
                               else 4 if line.kind in ("bullet", "number") else 0)
            mark = ""
            if line.kind in ("bullet", "number"):
                # The mark hangs before the text, which stands in under itself.
                step = fluent.scaled(STEP)
                block.setLeftMargin(step * (line.level + 1))
                block.setTextIndent(-step)
                block.setTabPositions([QTextOption.Tab(step, QTextOption.TabType.LeftTab)])
                mark = ("\u2022" if line.kind == "bullet" else line.mark) + "\t"
            if fresh:
                cursor.setBlockFormat(block)
                fresh = False
            else:
                cursor.insertBlock(block, QTextCharFormat())
            if mark:
                cursor.insertText(mark, QTextCharFormat())
            self._put(cursor, line.runs, line.level if line.kind == "heading" else 0)
            gap, previous = False, line.kind
        if previous == "table":                             # nothing follows: that block takes no room to speak of
            last = QTextBlockFormat()
            last.setLineHeight(1, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
            cursor.setBlockFormat(last)
        cursor.endEditBlock()
        self._fit()

    def _table(self, cursor: QTextCursor, rows, top: int) -> None:
        form = QTextTableFormat()
        form.setCellPadding(6)
        form.setCellSpacing(0)
        form.setBorder(1)
        form.setBorderCollapse(True)
        form.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
        form.setBorderBrush(fluent.qcolor("stroke-control"))
        form.setTopMargin(top)
        form.setHeaderRowCount(1)
        form.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
        table = cursor.insertTable(len(rows), len(rows[0]), form)
        for y, row in enumerate(rows):
            for x, cell in enumerate(row):
                self._put(table.cellAt(y, x).firstCursorPosition(), cell, strong=y == 0)
        cursor.movePosition(QTextCursor.MoveOperation.End)


class CodeBlock(QWidget):
    """A block of code: what language it is, Copy, and the code letter by letter.

    ``offer()``, once the block is whole, adds Run where the block is a command (``jobs.job``), or says why it is
    not offered. Run is the person's to press; the window then puts a small terminal below the code (``dock``).
    """

    run = Signal(object)                # the block itself: the person pressed Run

    def __init__(self, piece: markup.Code, about: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.piece = piece
        self.job = jobs.Job()
        self.terminal: QWidget | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        self.box = _CodeBox(self)
        body = QVBoxLayout(self.box)
        body.setContentsMargins(12, 4, 4, 12)
        body.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(4)
        self.language = fluent.Label("", "caption", self.box, tone="secondary", wrap=True)
        self.language.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.copy_button = fluent.Button("Copy", self.box, icon="edit-copy-symbolic", subtle=True)
        self.copy_button.setAccessibleName("Copy this code")
        self.copy_button.clicked.connect(self._copy)
        self.run_button = fluent.Button("Run", self.box, icon="media-playback-start-symbolic")
        self.run_button.setToolTip("Run this in a small terminal here, as you")
        self.run_button.clicked.connect(lambda: self.run.emit(self))
        self.run_button.hide()
        head.addWidget(self.language, 1)
        head.addWidget(self.copy_button)
        head.addWidget(self.run_button)
        body.addLayout(head)
        self.code = Prose("", "Code", self.box, style="mono")
        body.addWidget(self.code)
        self.note = fluent.Label("", "caption", self.box, tone="secondary", wrap=True)
        self.note.hide()
        body.addWidget(self.note)
        outer.addWidget(self.box)
        self._about = about
        self.show_piece(piece)

    def show_piece(self, piece: markup.Code) -> None:
        self.piece = piece
        self.code.set_text(piece.text)
        self.language.setText(self._about or piece.language or "code")

    def offer(self) -> None:
        """The answer is there: Run where this is a command that is whole and shows all of itself."""
        self.job = jobs.job(self.piece.text, self.piece.language) if self.piece.closed else jobs.Job()
        self.run_button.setVisible(bool(self.job))
        self.run_button.setAccessibleName(f"Run {jobs.title(self.job.command)}" if self.job else "Run")
        self.note.setText(self.job.why)
        self.note.setVisible(bool(self.job.why))

    def dock(self, terminal: QWidget) -> None:
        """The small terminal of this block, below it."""
        terminal.setParent(self)
        self.terminal = terminal
        self.layout().addWidget(terminal)
        terminal.show()

    def undock(self) -> None:
        self.terminal = None

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.piece.text)


class _CodeBox(QFrame):
    """The ground of a block of code."""

    def paintEvent(self, _event) -> None:
        fluent.paint.rounded_rect(QPainter(self), self.rect(), fluent.theme().radius("card"), "fill-subtle-hover",
                                  "stroke-surface")


class AnswerText(QWidget):
    """An answer as it comes. ``text()`` is what the model wrote, letter by letter, whatever is shown of it."""

    run = Signal(object)                # a CodeBlock: the person pressed Run

    def __init__(self, name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._raw = ""
        self._name = name
        self._parts: list[QWidget] = []
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(GAP)
        self.setAccessibleName(name)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DRAW_MS)
        self._timer.timeout.connect(self._draw)

    def text(self) -> str:
        return self._raw

    def set_text(self, text: str) -> None:
        self._raw = text
        self._draw()

    def add_text(self, text: str) -> None:
        self._raw += text
        if not self._timer.isActive():
            self._timer.start()

    def parts(self) -> list[QWidget]:
        return list(self._parts)

    def codes(self) -> list[CodeBlock]:
        return [part for part in self._parts if isinstance(part, CodeBlock)]

    def finish(self) -> None:
        """Nothing more comes: what can be run is offered."""
        if self._timer.isActive():
            self._draw()
        for block in self.codes():
            block.offer()

    def _draw(self) -> None:
        """Lay out what there is now. What stands already is left alone: only the end of an answer grows."""
        self._timer.stop()
        wanted = markup.pieces(self._raw)
        for index, piece in enumerate(wanted):
            part = self._parts[index] if index < len(self._parts) else None
            if part is not None and type(part.piece) is type(piece):
                if part.piece != piece:
                    part.show_piece(piece)
                continue
            made = CodeBlock(piece, parent=self) if isinstance(piece, markup.Code) else Styled(piece, self._name, self)
            if isinstance(made, CodeBlock):
                made.run.connect(self.run)
            if part is not None:
                self._drop(part)
                self._parts[index] = made
            else:
                self._parts.append(made)
            self._column.insertWidget(index, made)
        for part in self._parts[len(wanted):]:
            self._drop(part)
        del self._parts[len(wanted):]

    def _drop(self, part: QWidget) -> None:
        part.hide()
        self._column.removeWidget(part)
        part.deleteLater()
