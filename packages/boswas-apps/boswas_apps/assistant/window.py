"""The window of Boswas AI: the model's status, what the assistant may do, the conversation, what it was told.

Above every page lie two lines that are always there: the model (not set up, starting, running, stopped, failed,
offline, with the one thing to do about it) and the access the person chose for AI agents (with its end, if it
has one, and the way to Settings, where it is changed). The pages:

  Conversation       the person's messages and the assistant's answers as they come, and between them a receipt
                     for every tool the model called: the call as the engine words it and what came of it in the
                     connector's own words. A change to the system waits in its receipt until the person allows it,
                     each time; then the desktop asks for the administrator's password. Stop ends the answer.
  What it may do     the access in words, and every tool with whether the assistant is offered it now
  What it was told   the instructions and the tools exactly as they are sent to the model, and the conversation
                     as the model has it

Everything the model writes and everything a tool returns is shown as plain text. Nothing here waits on the GUI
thread: the engine runs on a ``fluent.Worker`` and reports through queued signals.
"""

from __future__ import annotations

import math
import os

import boswas_fluent as fluent
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QProcess, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QTextCursor, QTextOption
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QPlainTextEdit, QScrollArea, QSizePolicy, QTextBrowser,
                               QVBoxLayout, QWidget)

from . import APP_ID, DISPLAY_NAME, engine

TALK, MAY, TOLD, NEW = "conversation", "may", "told", "new"
CONTENT_MAX_WIDTH = 900
PREVIEW_LINES, PREVIEW_CHARS = 6, 600       # of a tool's result, what a receipt shows until "Show all"
COMPOSER_LINES = 3
COMPOSER_BOX = 22                       # the frame and the room around the lines of the message box


def start_detached(argv: list[str]) -> bool:
    """Start Terminal or Settings (a fixed argument list of ``engine``) and leave it running. Whether it could
    be started."""
    started = QProcess.startDetached(argv[0], argv[1:])
    return bool(started[0] if isinstance(started, tuple) else started)


# --- text from outside ----------------------------------------------------------------------------------------

class Prose(QTextBrowser):
    """Text from outside (the model's words, a tool's result, the engine's messages) as plain text.

    It is never given anything but plain text, so nothing in it is markup and nothing is a link. It can be
    selected with the pointer and the keyboard and read by a screen reader as a text; it wraps anywhere (a path
    or a line of JSON has no spaces to break at) and is as high as its text, so the page scrolls, not the text.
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
            self.setFont(fluent.font(style))
        if name:
            self.setAccessibleName(name)
        self.set_text(text)

    def text(self) -> str:
        return self.toPlainText()

    def set_text(self, text: str) -> None:
        self.setPlainText(text)
        self._fit()

    def add_text(self, text: str) -> None:
        """Append ``text`` as it arrives."""
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self._fit()

    def fluent_text_size_changed(self) -> None:
        """The text size changed while the window is open: the step of the type ramp at the new size. (Given
        so that Qt keeps it when the application is styled again, and to the viewport too.)"""
        if self._style != "body":
            fluent.set_font(self, fluent.font(self._style))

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


class Composer(QPlainTextEdit):
    """Where the person types: Enter sends, Shift+Enter starts a new line, Escape stops the answer."""

    sent = Signal()
    stopped = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText("Ask Boswas AI")
        self.setAccessibleName("Message to Boswas AI")
        self.setAccessibleDescription("Enter sends, Shift+Enter starts a new line, Escape stops the answer.")
        self.setTabChangesFocus(True)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self._fit()

    def message(self) -> str:
        return self.toPlainText().strip()

    def _fit(self) -> None:
        # Three lines of the text as large as it is now, and the box around them. (The box as a number: the
        # frame is 1 px wide until the style sheet is applied and 7 px after it, and with the frame of the
        # moment the box was 12 px higher from the first change of the scheme or the text size on than in a
        # window that was just opened.)
        self.setFixedHeight(COMPOSER_LINES * QFontMetrics(self.font()).lineSpacing() + COMPOSER_BOX)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.insertPlainText("\n")
            else:
                self.sent.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.stopped.emit()
            event.accept()
            return
        super().keyPressEvent(event)


# --- the conversation's blocks ----------------------------------------------------------------------------------

class Question(fluent.Card):
    """What the person asked."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=12, spacing=2)
        self.who = self.add(fluent.Label("You", "caption", self, tone="secondary"))
        self.prose = self.add(Prose(text, "Your message", self))
        self.setAccessibleName("You")


class Reply(QWidget):
    """What the assistant wrote, as it comes."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 0, 12, 0)
        column.setSpacing(2)
        self.who = fluent.Label(DISPLAY_NAME, "caption", self, tone="secondary")
        self.prose = Prose("", "Boswas AI's answer", self)
        column.addWidget(self.who)
        column.addWidget(self.prose)
        self.setAccessibleName(DISPLAY_NAME)


class Working(QWidget):
    """The line that says the assistant is at work."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(8)
        self.ring = fluent.ProgressRing(self, size=16)
        self.label = fluent.Label("", "caption", self, tone="secondary", wrap=True)
        row.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.label, 1)
        self.set_text("Boswas AI is working\u2026 Escape stops it.")

    def set_text(self, text: str) -> None:
        self.label.setText(text)
        self.setAccessibleName(text)


class Notice(fluent.Card):
    """Something the window or the engine says about the conversation: a notice on a command, an answer that was
    stopped, a model that did not answer. A symbol, a title and, as plain text, the words."""

    def __init__(self, kind: str, title: str, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=12, spacing=4)
        self.kind = kind
        head = QHBoxLayout()
        head.setSpacing(8)
        self.symbol = fluent.StatusIcon(kind, 16, self)
        self.title = fluent.Label(title, "body-strong", self, wrap=True)
        head.addWidget(self.symbol, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.title, 1)
        self.add_layout(head)
        self.prose = self.add(Prose(text, title, self))
        self.prose.setVisible(bool(text))
        self.setAccessibleName(title)

    def words(self) -> str:
        return self.prose.text()


class Receipt(fluent.Card):
    """One tool call: what was called, and what came of it. See ``engine.receipt``.

    A change to the system first waits here (``ask``): the receipt shows what would run and two buttons, and
    ``decided`` tells the answer. There is no button that allows more than this one call.
    """

    decided = Signal(bool)

    def __init__(self, call: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=12, spacing=4)
        self.call: dict = {}
        self.asking = False
        self._whole = ""
        self._open = False
        head = QHBoxLayout()
        head.setSpacing(8)
        self.symbol = fluent.StatusIcon("busy", 16, self)
        self.word = fluent.Label("", "body-strong", self, wrap=True)
        head.addWidget(self.symbol, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.word, 1)
        self.add_layout(head)
        self.line = self.add(Prose("", "The call", self))
        self.about = self.add(fluent.Label("", "caption", self, tone="secondary", wrap=True))
        self.plan = self.add(Prose("", "What it would do", self))
        self.outcome = self.add(Prose("", "What came of it", self))
        self.more = fluent.Button("Show all", self, subtle=True)
        self.more.clicked.connect(self._toggle)
        self.deny = fluent.Button("Don\u2019t allow", self)
        self.allow = fluent.Button("Allow", self)
        self.deny.clicked.connect(lambda: self._decide(False))
        self.allow.clicked.connect(lambda: self._decide(True))
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.more)
        buttons.addWidget(self.deny)
        buttons.addWidget(self.allow)
        buttons.addStretch(1)
        self.add_layout(buttons)
        self.update_call(call)

    def kind(self) -> str:
        return "asking" if self.asking else self.call.get("kind") or "running"

    def update_call(self, call: dict) -> None:
        """Show the call as it is now (the engine tells of it before it runs and when it has ended)."""
        self.call = {**self.call, **call}
        if self.call.get("kind") != "running":
            self.asking = False
        shown = engine.receipt({**self.call, "kind": self.kind()})
        self.symbol.set_kind(shown["symbol"])
        self.word.setText(shown["word"])
        self.line.set_text(shown["line"])
        about = engine.ASKING if self.asking else shown["about"]
        self.about.setText(about)
        self.about.setVisible(bool(about))
        plan = engine.plan_text(self.call) if self.call.get("level") == "admin" else ""
        self.plan.set_text(plan)
        self.plan.setVisible(bool(plan))
        self._whole = shown["text"]
        self._show_outcome()
        self.deny.setVisible(self.asking)
        self.allow.setVisible(self.asking)
        self.setAccessibleName(f"Tool call: {shown['line']}. {shown['word']}.")

    def ask(self, shown: str) -> None:
        """Wait for the person's answer to this change."""
        self.asking = True
        self.update_call({"shown": shown})

    def words(self) -> str:
        """The whole outcome, whatever the receipt shows of it now."""
        return self._whole

    def _decide(self, allowed: bool) -> None:
        if not self.asking:
            return
        self.asking = False
        self.update_call({})
        self.decided.emit(allowed)

    def _show_outcome(self) -> None:
        text = self._whole.rstrip()
        lines = text.split("\n")
        long = len(lines) > PREVIEW_LINES or len(text) > PREVIEW_CHARS
        if long and not self._open:
            text = "\n".join(lines[:PREVIEW_LINES])[:PREVIEW_CHARS].rstrip() + "\n\u2026"
        self.outcome.set_text(text)
        self.outcome.setVisible(bool(text))
        self.more.setVisible(long)
        self.more.setText("Show less" if self._open else f"Show all ({len(self._whole):,} characters)")

    def _toggle(self) -> None:
        self._open = not self._open
        self._show_outcome()


class Setup(fluent.Card):
    """What stands in the conversation while Boswas AI cannot answer: what is missing and what to do about it."""

    def __init__(self, title: str, text: str, parent: QWidget | None = None, *, buttons: tuple = ()) -> None:
        super().__init__(parent, padding=20, spacing=8)
        self.title = self.add(fluent.Label(title, "subtitle", self, wrap=True))
        self.prose = self.add(Prose(text, title, self))
        self.buttons: dict[str, fluent.Button] = {}
        if buttons:
            row = QHBoxLayout()
            row.setSpacing(8)
            for position, (key, label, slot) in enumerate(buttons):
                button = fluent.Button(label, self, accent=position == 0)
                button.clicked.connect(slot)
                self.buttons[key] = button
                row.addWidget(button)
            row.addStretch(1)
            self.add_layout(row)
        self.setAccessibleName(title)


class Thread(QScrollArea):
    """The conversation: its blocks one under the other. It stays at its end while blocks are added, unless
    the person has scrolled up to read."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Conversation")
        self.setAccessibleDescription("Page Up and Page Down scroll; Tab goes from message to message.")
        holder = QWidget(self)
        outer = QHBoxLayout(holder)
        outer.setContentsMargins(0, 0, 12, 0)
        self.column = QWidget(holder)
        self.column.setMaximumWidth(CONTENT_MAX_WIDTH)
        self.column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.column, 1)
        outer.addStretch(0)
        self.body = QVBoxLayout(self.column)
        self.body.setContentsMargins(0, 0, 0, 8)
        self.body.setSpacing(12)
        self.body.addStretch(1)
        self.setWidget(holder)
        self._follow, self._reading = True, False
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(self._range_changed)
        bar.valueChanged.connect(self._moved)

    def blocks(self) -> list[QWidget]:
        return [self.body.itemAt(index).widget() for index in range(self.body.count() - 1)]

    def add(self, block: QWidget) -> QWidget:
        block.setParent(self.column)
        self.body.insertWidget(self.body.count() - 1, block)
        return block

    def remove(self, block: QWidget) -> None:
        # Hidden first and never without a parent: a block that was added a moment ago is still due to be
        # shown by its layout, and would be shown as a window of its own.
        block.hide()
        self.body.removeWidget(block)
        block.deleteLater()

    def clear(self) -> None:
        for block in self.blocks():
            self.remove(block)
        self.follow(True)

    def follow(self, follow: bool) -> None:
        """Stay at the end as the conversation grows (True), or show what is there from its top (False: what
        stands in an empty conversation is read from its first line)."""
        self._reading = not follow
        self._follow = follow
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum() if follow else 0)

    def _moved(self, value: int) -> None:
        if not self._reading:
            self._follow = value >= self.verticalScrollBar().maximum() - 4

    def _range_changed(self, _minimum: int, maximum: int) -> None:
        if self._follow:
            self.verticalScrollBar().setValue(maximum)


# --- what is always there ---------------------------------------------------------------------------------------

class StatusRow(QWidget):
    """One line of the status: a symbol, a title, what there is to say, and the one thing to do about it."""

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._name = name
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.symbol = fluent.StatusIcon("busy", 16, self)
        row.addWidget(self.symbol, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.title = fluent.Label("", "body-strong", self, wrap=True)
        self.detail = Prose("", f"{name}: details", self, style="caption")
        text.addWidget(self.title)
        text.addWidget(self.detail)
        row.addLayout(text, 1)
        self.button = fluent.Button("", self)
        self.button.hide()
        row.addWidget(self.button, 0, Qt.AlignmentFlag.AlignTop)

    def show_status(self, kind: str, title: str, detail: str = "", label: str = "") -> None:
        self.symbol.set_kind(kind)
        self.title.setText(title)
        self.detail.set_text(detail)
        self.detail.setVisible(bool(detail))
        self.button.setText(label)
        self.button.setVisible(bool(label))
        self.setAccessibleName(f"{self._name}: {title}")
        self.setAccessibleDescription(detail)


class StatusStrip(QWidget):
    """The model and the access, above every page."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 16, 0, 0)
        self.card = fluent.Card(self, padding=12, spacing=8)
        self.model = self.card.add(StatusRow("Model", self.card))
        self.card.add(fluent.Separator(Qt.Orientation.Horizontal, self.card))
        self.access = self.card.add(StatusRow("Access", self.card))
        outer.addWidget(self.card)
        self.setAccessibleName("Status")


class ToolCard(fluent.Card):
    """One tool: its name, whether the assistant is offered it now and why, and what the model is told it does."""

    def __init__(self, tool: engine.Tool, parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=12, spacing=2)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.symbol = fluent.StatusIcon("neutral", 16, self)
        self.name = fluent.Label(tool.name, "body-strong", self, wrap=True)
        head.addWidget(self.symbol, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.name, 1)
        self.add_layout(head)
        self.why = self.add(fluent.Label("", "body", self, wrap=True))
        self.description = self.add(Prose(tool.description, f"What {tool.name} does", self, style="caption"))
        self.show_tool(tool)

    def show_tool(self, tool: engine.Tool) -> None:
        self.offered = tool.offered
        self.symbol.set_kind("success" if tool.offered else "neutral")
        self.why.setText(tool.why)
        self.setAccessibleName(f"{tool.name}: {tool.why}")


class MayPage(QScrollArea):
    """What the assistant may do: the access in words, then tool by tool."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget(self)
        outer = QHBoxLayout(holder)
        outer.setContentsMargins(32, 8, 32, 24)
        self.column = QWidget(holder)
        self.column.setMaximumWidth(CONTENT_MAX_WIDTH)
        self.column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.column, 1)
        outer.addStretch(0)
        self.body = QVBoxLayout(self.column)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(8)
        self.body.addWidget(fluent.Label("What it may do", "subtitle", self.column, wrap=True))
        self.summary = fluent.Card(self.column, padding=16, spacing=4)
        self.title = self.summary.add(fluent.Label("", "body-strong", self.summary, wrap=True))
        self.sentence = self.summary.add(Prose("", "What the access means", self.summary))
        self.lines = self.summary.add(Prose("", "The end of the choice and the device's policy", self.summary))
        self.summary.add(fluent.Label(
            "Boswas AI works with the access you chose for AI agents and cannot change it. You change it in "
            "Settings, at Privacy & security > AI agents. A change to the system always needs your answer here and "
            "the administrator's password in the desktop's own dialog, which names what will run; nothing is "
            "allowed for more than one call.", "caption", self.summary, tone="secondary", wrap=True))
        self.settings_button = fluent.Button("Open AI agents in Settings", self.summary)
        row = QHBoxLayout()
        row.addWidget(self.settings_button)
        row.addStretch(1)
        self.summary.add_layout(row)
        self.body.addWidget(self.summary)
        self.heading = fluent.Label("Tool by tool", "body-strong", self.column)
        self.heading.setContentsMargins(0, 12, 0, 0)
        self.body.addWidget(self.heading)
        self.tools: dict[str, ToolCard] = {}
        self.body.addStretch(1)
        self.setWidget(holder)
        self.setAccessibleName("What Boswas AI may do")

    def show_allowance(self, allowance: engine.Allowance) -> None:
        self.title.setText(allowance.title)
        self.sentence.set_text(allowance.sentence)
        self.lines.set_text("\n".join(allowance.lines))
        self.lines.setVisible(bool(allowance.lines))
        for tool in allowance.tools:
            if tool.name in self.tools:
                self.tools[tool.name].show_tool(tool)
            else:
                self.tools[tool.name] = ToolCard(tool, self.column)
                self.body.insertWidget(self.body.count() - 1, self.tools[tool.name])


class ToldPage(QWidget):
    """What the assistant is told: the context that is sent, as text."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        column = QVBoxLayout(self)
        column.setContentsMargins(32, 8, 32, 24)
        column.setSpacing(8)
        column.addWidget(fluent.Label("What it was told", "subtitle", self, wrap=True))
        column.addWidget(fluent.Label(
            "This is what the model is sent with your next message: its instructions, the tools it is offered, and "
            "the conversation so far. It goes to the model on this computer and nowhere else.", "body", self,
            tone="secondary", wrap=True))
        self.view = QPlainTextEdit(self)
        self.view.setReadOnly(True)
        self.view.setTabChangesFocus(True)
        self.view.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.view.setAccessibleName("What Boswas AI is told")
        column.addWidget(self.view, 1)

    def show_text(self, text: str) -> None:
        if text != self.view.toPlainText():
            self.view.setPlainText(text)


# --- the window -----------------------------------------------------------------------------------------------

class Bridge(QObject):
    """What the engine tells from its worker threads, delivered on the window's thread."""

    text = Signal(int, object)                  # the conversation's number, text of the answer as it comes
    call = Signal(int, object)                  # a tool call, before and after it
    approval = Signal(int, object)              # a change waits for the person's answer
    model = Signal(object)                      # the model's status changed


class _Listener:
    """What one conversation tells (``engine.Conversation``), with the conversation's number."""

    def __init__(self, bridge: Bridge, number: int) -> None:
        self.bridge, self.number = bridge, number

    def _tell(self, signal, payload) -> None:
        try:
            signal.emit(self.number, payload)
        except RuntimeError:                    # the window is gone
            pass

    def text(self, text: str) -> None:
        self._tell(self.bridge.text, text)

    def call(self, call: dict) -> None:
        self._tell(self.bridge.call, call)

    def approval(self, call: dict) -> None:
        self._tell(self.bridge.approval, call)


class AssistantWindow(fluent.FluentWindow):
    """Boswas AI. ``arguments``: ``--port N`` and ``--model NAME`` of the start (``engine.options``).

    For tests: ``connector`` (the connector the assistant works through; otherwise the device's own, as Boswas
    AI) and ``starter`` (what starts Terminal and Settings).
    """

    WATCH_MS = 2000                             # how often the access and the model are looked at again

    def __init__(self, arguments: list[str] | None = None, *, connector=None, starter=None) -> None:
        super().__init__(APP_ID, DISPLAY_NAME, navigation={"header": False}, icon="boswas-assistant",
                         size=(1100, 760), minimum_size=(560, 480))
        try:
            self.port, self.wanted = engine.options(list(arguments or []))
        except ValueError:
            self.port, self.wanted = engine.DEFAULT_PORT, None
        self._given_connector = connector
        self.starter = starter if starter is not None else start_detached
        self.worker = fluent.Worker(self)
        self.bridge = Bridge(self)
        self.loaded = None                      # the engine (engine.load), once it is there
        self.connector = None
        self.model: engine.Model | None = None
        self.conversation: engine.Conversation | None = None
        self.allowance: engine.Allowance | None = None
        self.status = engine.Status()
        self.missing = ""                       # why the engine cannot be used, when it cannot
        self.number = 1                         # of the conversation: what an older one still tells is not shown
        self.busy = False
        self.stopping = False
        self._renew = False
        self._connect_again = False
        self._told_again = False
        self._closing = False
        self._intro: QWidget | None = None
        self._intro_kind = ""
        self._reply: Reply | None = None
        self._working: Working | None = None
        self._receipts: dict[int, Receipt] = {}
        self._asking: Receipt | None = None

        nav = self.navigation
        self.strip = StatusStrip()
        nav.add_banner(self.strip)
        nav.add_page(TALK, "Conversation", self._talk_page(), icon="boswas-assistant",
                     tooltip="Ask Boswas AI, and see what it did")
        self.may = MayPage()
        nav.add_page(MAY, "What it may do", self.may, icon="changes-allow-symbolic",
                     tooltip="The access you chose for AI agents, tool by tool")
        self.told = ToldPage()
        nav.add_page(TOLD, "What it was told", self.told, icon="eye-open-symbolic",
                     tooltip="The instructions, the tools and the conversation as they are sent to the model")
        nav.add_action(NEW, "New conversation", icon="document-new-symbolic")
        nav.item_invoked.connect(self._invoked)
        nav.current_changed.connect(self._page_changed)

        self.strip.model.button.clicked.connect(self._model_action)
        self.strip.access.button.clicked.connect(self.open_settings)
        self.may.settings_button.clicked.connect(self.open_settings)
        self.composer.sent.connect(self.send)
        self.composer.stopped.connect(self.stop)
        self.send_button.clicked.connect(self.send)
        self.stop_button.clicked.connect(self.stop)
        self.bridge.text.connect(self._text)
        self.bridge.call.connect(self._call)
        self.bridge.approval.connect(self._approval)
        self.bridge.model.connect(self._model_changed)

        self.add_shortcut("new", self.new_conversation)
        self.add_shortcut("Ctrl+L", self.focus_composer)
        self.add_shortcut("preferences", self.open_settings)
        self.add_shortcut("close", self.close)
        self.add_shortcut("quit", self.close)

        self.watch = QTimer(self)
        self.watch.setInterval(self.WATCH_MS)
        self.watch.timeout.connect(self._look)
        QCoreApplication.instance().aboutToQuit.connect(self._shut_down)

        self.strip.access.show_status("busy", "Reading what AI agents may do\u2026")
        self._show_model(self.status)
        self._sync()
        self.composer.setFocus()
        self.worker.submit(self._boot, on_done=self._booted, on_error=self._boot_failed, key="boot")

    # --- the pages ---

    def _talk_page(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(32, 8, 32, 16)
        column.setSpacing(8)
        self.thread = Thread(page)
        column.addWidget(self.thread, 1)
        self.message = fluent.InfoBar("info", parent=page)
        self.message.hide()
        column.addWidget(self.message)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.composer = Composer(page)
        row.addWidget(self.composer, 1)
        buttons = QVBoxLayout()
        buttons.setSpacing(0)
        self.send_button = fluent.Button("Send", page, icon="document-send-symbolic", accent=True)
        self.send_button.setToolTip("Send the message (Enter)")
        self.stop_button = fluent.Button("Stop", page, icon="process-stop-symbolic")
        self.stop_button.setToolTip("Stop the answer and the tool that runs (Escape)")
        self.stop_button.hide()
        buttons.addWidget(self.send_button)
        buttons.addWidget(self.stop_button)
        buttons.addStretch(1)
        row.addLayout(buttons)
        column.addLayout(row)
        self.footnote = fluent.Label(engine.ON_THIS_COMPUTER, "caption", page, tone="secondary", wrap=True)
        column.addWidget(self.footnote)
        page.setAccessibleName("Conversation")
        return page

    # --- starting ---

    def _boot(self):
        """On a worker: the engine, the connector, the model's server and the first conversation."""
        loaded = engine.load()
        connector = self._given_connector
        if connector is None:
            # As `boswas ai chat` makes it: in this program, with a model on this device.
            connector = loaded.mcp.Connector(dict(os.environ), local=DISPLAY_NAME)
        model = engine.Model(loaded, connector.environ, self.port, self.wanted, on_change=self._model_told)
        conversation = engine.Conversation(loaded, connector, model, _Listener(self.bridge, self.number))
        return loaded, connector, model, conversation, engine.allowance(loaded, connector)

    def _booted(self, made) -> None:
        self.loaded, self.connector, self.model, self.conversation, allowance = made
        if self._closing:
            return
        self._show_allowance(allowance)
        self.connect_model()
        self.watch.start()
        self._refresh_told()

    def _boot_failed(self, error: Exception) -> None:
        self.missing = str(error) if isinstance(error, engine.Missing) else (
            f"Boswas AI could not start ({type(error).__name__}).")
        self.strip.model.show_status("danger", "Boswas AI cannot run here", self.missing)
        self.strip.access.show_status("neutral", "AI agent access: not read", "", "Open Settings")
        self.may.title.setText("AI agent access: not read")
        self.may.sentence.set_text(self.missing)
        self.told.show_text(self.missing + "\n")
        self._show_intro()
        self._sync()

    def _model_told(self, status: engine.Status) -> None:
        try:
            self.bridge.model.emit(status)
        except RuntimeError:                    # the window is gone
            pass

    # --- the model ---

    def connect_model(self) -> None:
        """Find the model's server or start one, as `boswas ai chat` does when it begins."""
        if self.model is None or self._closing:
            return
        started = self.worker.submit(self.model.connect, on_done=self._connected, on_error=self._model_failed,
                                     key="model")
        self._connect_again = started is None       # one is still ending (it was stopped): once it has, again

    def _connected(self, _status=None) -> None:
        if self._connect_again:
            self.connect_model()

    def stop_model(self) -> None:
        """Stop the server this window started (and the answer that needs it)."""
        if self.model is None:
            return
        self.stop()
        self.worker.submit(self.model.stop, on_error=self._model_failed)

    def _model_failed(self, error: Exception) -> None:
        self._model_changed(engine.Status(engine.FAILED, detail=f"Boswas AI could not look after the model's "
                                                                 f"server ({type(error).__name__})."))
        self._connected()

    def _model_action(self) -> None:
        action = engine.model_words(self.status, self.port)["action"]
        if action == "terminal":
            self.open_terminal()
        elif action == "start":
            self.connect_model()
        elif action == "stop":
            self.stop_model()

    def _model_changed(self, status: engine.Status) -> None:
        self.status = status
        self._show_model(status)
        self._show_intro()
        if status.state == engine.READY:
            self.message.hide()                     # "cannot answer yet" no longer holds
        self._sync()

    def _show_model(self, status: engine.Status) -> None:
        if self.missing:
            return
        words = engine.model_words(status, self.port)
        self.strip.model.show_status(words["kind"], words["title"], words["detail"], words["label"])

    def model_state(self) -> str:
        return "missing" if self.missing else self.status.state

    # --- the access ---

    def _look(self) -> None:
        if self.loaded is None or self._closing:
            return
        self.worker.submit(self._looked_at, on_done=self._show_allowance, key="watch")

    def _looked_at(self) -> engine.Allowance:
        self.model.look()
        return engine.allowance(self.loaded, self.connector)

    def _show_allowance(self, allowance: engine.Allowance) -> None:
        if allowance == self.allowance:
            return
        self.allowance = allowance
        kind = "warning" if allowance.lines and not allowance.lines[0].startswith("Until") else (
            "neutral" if allowance.level == "off" else "info")
        self.strip.access.show_status(kind, allowance.title, " ".join(allowance.lines), "Open Settings")
        self.strip.access.button.setToolTip("Privacy & security > AI agents: choose what AI agents may do")
        self.strip.access.button.setAccessibleName("Open AI agents in Settings")
        self.may.show_allowance(allowance)
        self._refresh_told()

    def open_settings(self) -> None:
        """Settings at Privacy & security > AI agents: the access is changed there, never here."""
        if not self.starter(list(engine.SETTINGS)):
            self.say("warning", "Settings could not be opened. It may not be installed on this device.")

    def open_terminal(self) -> None:
        """Terminal, with nothing typed: what is run there is the person's to run."""
        if not self.starter(list(engine.TERMINAL)):
            self.say("warning", "Terminal could not be opened. It may not be installed on this device.")

    def say(self, severity: str, text: str) -> None:
        self.message.show_message(severity, text)

    # --- what was told ---

    def _page_changed(self, key: str) -> None:
        if key == TOLD:
            self._refresh_told()

    def _refresh_told(self) -> None:
        if self.conversation is None or self.busy or self._closing:
            return
        conversation = self.conversation
        started = self.worker.submit(lambda: engine.context_text(conversation.context()), on_done=self._told,
                                     key="told")
        self._told_again = started is None          # one is being read: what changed since is read after it

    def _told(self, text: str) -> None:
        self.told.show_text(text)
        if self._told_again:
            self._refresh_told()

    # --- the conversation ---

    def _invoked(self, key: str) -> None:
        if key == NEW:
            self.new_conversation()

    def focus_composer(self) -> None:
        self.navigation.set_current(TALK)
        self.composer.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def can_send(self) -> bool:
        return (self.conversation is not None and not self.busy and self.status.state == engine.READY
                and not self.worker.busy("answer"))

    def send(self) -> None:
        """Send what is typed."""
        text = self.composer.message()
        if not text or self.busy:
            return
        if not self.can_send():
            self.say("info", "Boswas AI cannot answer yet: " + (
                self.missing or engine.model_words(self.status, self.port)["title"].rstrip("\u2026") + "."))
            return
        self.message.hide()
        self.navigation.set_current(TALK)
        self._drop_intro()
        self.thread.follow(True)
        self.composer.clear()
        self.thread.add(Question(text))
        self._reply, self._receipts, self._asking = None, {}, None
        self._working = self.thread.add(Working())
        self.busy, self.stopping = True, False
        self._sync()
        self.conversation.begin()
        self.worker.submit(self.conversation.ask, text, on_done=self._answered, on_error=self._failed, key="answer")

    def stop(self) -> None:
        """Stop the answer: the request to the model and the tool that runs. What is shown afterwards is what
        happened."""
        if not self.busy or self.stopping or self.conversation is None:
            return
        self.stopping = True
        if self._working is not None:
            self._working.set_text("Stopping\u2026")
        self._sync()
        self.conversation.stop()

    def new_conversation(self) -> None:
        """Forget this conversation and start another. One that is being answered is stopped first."""
        if self.busy:
            self._renew = True
            self.stop()
            return
        self._renew = False
        self.number += 1
        if self.conversation is not None:
            previous = self.conversation
            self.conversation = engine.Conversation(self.loaded, self.connector, self.model,
                                                    _Listener(self.bridge, self.number), previous.assistant.parser)
        self.thread.clear()
        self._intro, self._intro_kind = None, ""
        self._reply, self._working, self._receipts, self._asking = None, None, {}, None
        self.message.hide()
        self._show_intro()
        self._refresh_told()
        self.focus_composer()

    def _text(self, number: int, text: str) -> None:
        if number != self.number or not self.busy:
            return
        if self._reply is None:
            self._reply = Reply()
            self._place(self._reply)
        self._reply.prose.add_text(text)

    def _call(self, number: int, call: dict) -> None:
        if number != self.number:
            return
        receipt = self._receipts.get(call["number"])
        if receipt is None:
            receipt = self._receipts[call["number"]] = Receipt(call)
            receipt.decided.connect(self._decided)
            self._place(receipt)
            self._reply = None                  # what the model writes next stands below the receipt
        else:
            receipt.update_call(call)
        if receipt is self._asking and receipt.kind() != "asking":
            self._asking = None
            self._sync()

    def _approval(self, number: int, call: dict) -> None:
        if number != self.number or not self._receipts:
            if number == self.number and self.conversation is not None:
                self.conversation.decide(False)             # nothing to show the question in: not allowed
            return
        receipt = self._receipts[max(self._receipts)]
        self._asking = receipt
        receipt.ask(call.get("shown") or "")
        if self._working is not None:
            self._working.set_text("Boswas AI waits for your answer above.")
        self.thread.follow(True)                # the question is the end of the conversation: bring it into view
        receipt.deny.setFocus(Qt.FocusReason.OtherFocusReason)
        self._sync()

    def _decided(self, allowed: bool) -> None:
        self._asking = None
        if self._working is not None and not self.stopping:
            self._working.set_text("Boswas AI is working\u2026 The desktop asks for the administrator's password."
                                   if allowed else "Boswas AI is working\u2026 Escape stops it.")
        if self.conversation is not None:
            self.conversation.decide(allowed)
        self.composer.setFocus()
        self._sync()

    def _place(self, block: QWidget) -> None:
        """Add a block of the answer above the line that says the assistant is at work."""
        self.thread.add(block)
        if self._working is not None:
            self.thread.body.removeWidget(self._working)
            self.thread.body.insertWidget(self.thread.body.count() - 1, self._working)

    def _answered(self, answer: engine.Answer) -> None:
        if self._ended():
            return
        if answer.said:
            if self._reply is None:
                self._reply = Reply()
                self.thread.add(self._reply)
            self._reply.prose.set_text(answer.said)         # the model's words; the notice stands on its own
        elif self._reply is not None:
            self.thread.remove(self._reply)
        if not answer.said:
            self.thread.add(Notice("neutral", "Boswas AI gave no answer."))
        if answer.note:
            title, _, body = answer.note.strip().partition("\n")
            self.thread.add(Notice("warning", title, body))
        self._idle()

    def _failed(self, error: Exception) -> None:
        if self._ended():
            return
        forgotten = "Boswas AI will not remember this question."
        if self.loaded is not None and isinstance(error, self.loaded.assistant.Stopped):
            self.thread.add(Notice("neutral", "Stopped", f"{forgotten} What the receipts above say has happened."
                                   if self._receipts else forgotten))
        elif self.loaded is not None and isinstance(error, self.loaded.ai.AIError):
            self.thread.add(Notice("danger", "The model did not answer", f"{error}\n{forgotten}"))
            self._look()
        else:
            self.thread.add(Notice("danger", "Boswas AI failed",
                                   f"Something went wrong inside Boswas AI ({type(error).__name__}). {forgotten}"))
        self._idle()

    def _ended(self) -> bool:
        """The answer's task has ended. True when nothing of it is to be shown (the conversation it belonged to
        is gone, or the window closes)."""
        self.busy = False
        if self._working is not None:
            self.thread.remove(self._working)
            self._working = None
        for receipt in self._receipts.values():             # every call the engine began it also ended: not here
            if receipt.kind() in ("running", "asking"):
                receipt.update_call({"kind": "unknown", "text": "Nothing more is known about this call here. "
                                     "Settings > Privacy & security > AI agents shows the record of it."})
        self._asking = None
        if self._closing:
            return True
        if self._renew:
            self.stopping = False
            self.new_conversation()
            self._sync()
            return True
        return False

    def _idle(self) -> None:
        self.stopping = False
        self._reply = None
        self._sync()
        self._refresh_told()

    # --- what the window shows in between ---

    def _show_intro(self) -> None:
        """What stands in an empty conversation: how to begin, or why Boswas AI cannot answer."""
        if self.thread.blocks() and self._intro is None:
            return
        kind = "missing" if self.missing else engine.NOTHING if self.status.state == engine.NOTHING else "ask"
        key = kind + "\n" + self.status.detail + "\n".join(self.status.steps)
        if key == self._intro_kind and self._intro is not None:
            return
        self._drop_intro()
        if kind == "missing":
            intro = Setup("Boswas AI cannot run here", self.missing)
        elif kind == engine.NOTHING:
            steps = "\n".join(self.status.steps)
            intro = Setup("Set up Boswas AI in Terminal",
                          f"{self.status.detail}\n\nRun these in Terminal, one after the other. Boswas AI never "
                          f"downloads or builds anything by itself.\n\n{steps}\n\nThen choose Check again.",
                          buttons=(("terminal", "Open Terminal", self.open_terminal),
                                   ("check", "Check again", self.connect_model)))
        else:
            intro = fluent.EmptyState(
                "Ask Boswas AI", "It answers on this computer. What it may look at or do here is what you chose "
                "for AI agents; every tool it uses shows up in the conversation with what came of it.",
                "boswas-assistant")
        self._intro, self._intro_kind = self.thread.add(intro), key
        self.thread.follow(False)

    def _drop_intro(self) -> None:
        if self._intro is not None:
            self.thread.remove(self._intro)
        self._intro, self._intro_kind = None, ""

    def _sync(self) -> None:
        """Buttons and the message box as the state has them."""
        self.send_button.setVisible(not self.busy)
        self.stop_button.setVisible(self.busy)
        self.stop_button.setEnabled(self.busy and not self.stopping)
        self.send_button.setEnabled(self.can_send())
        self.composer.setPlaceholderText("Ask Boswas AI" if self.can_send() or self.busy else
                                         "Boswas AI cannot answer yet: see above")

    # --- keys and closing ---

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and event.modifiers() == Qt.KeyboardModifier.NoModifier and self.busy:
            self.stop()
            event.accept()
            return
        super().keyPressEvent(event)

    def _shut_down(self) -> None:
        """End everything this window started: the answer and its tool, then the model's server. Nothing is
        left running."""
        if self._closing:
            return
        self._closing = True
        self.watch.stop()
        if self.conversation is not None:
            self.conversation.stop()
        if self.model is not None:
            self.model.shutdown()
        self.worker.shutdown(5000)

    def closeEvent(self, event) -> None:
        self._shut_down()
        super().closeEvent(event)
