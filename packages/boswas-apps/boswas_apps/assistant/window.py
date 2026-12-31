"""The window of Boswas AI: chats on the left, the conversation in the middle, the message box below it.

Above every page is one slim bar that is always there: the model, and the access the person chose for AI agents.
Each is a button that shows what there is to say about it (what is wrong, how to stop or start the model, where
the access is changed); what is wrong shows itself. The pane:

  New chat           another conversation; those of this window stand below it, by their first message
  What it may do     the access in words, and every tool with whether the assistant is offered it now
  What it was told   the instructions and the tools exactly as they are sent to the model, and the conversation
                     as the model has it

In a conversation stand the person's messages, the answers as they come, and between them a receipt for every tool
the model called: the call as the engine words it and what came of it in the connector's own words. A change to
the system waits in its receipt until the person allows it, each time; then the desktop asks for the
administrator's password. Stop ends the answer.

A command in an answer has a Run button, and so has each step of the setup: the person presses it, and the command
runs in a small terminal right there (``smallterm``). The assistant cannot press it, and it learns what a command
printed only when the person puts the output into a message.

Everything the model writes and everything a tool returns is shown as text (``prose``). Nothing here waits on the
GUI thread: the engine runs on a ``fluent.Worker`` and reports through queued signals.
"""

from __future__ import annotations

import os

import boswas_fluent as fluent
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QProcess, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QGuiApplication, QPainter, QTextOption
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..terminal.app import SettingsStore
from . import APP_ID, DISPLAY_NAME, engine, jobs, markup
from .prose import AnswerText, CodeBlock, Prose
from .smallterm import JobTerminal

MAY, TOLD, NEW = "may", "told", "new"
CONTENT_MAX_WIDTH = 760                     # a line of text that is comfortable to read
PREVIEW_LINES, PREVIEW_CHARS = 6, 600       # of a tool's result, what a receipt shows until "Show all"
COMPOSER_LINES = 8                          # the message box grows with its text up to this many lines
TITLE_CHARS = 40                            # of a first message, what names its chat
SUGGESTIONS = ("Is my firewall on?", "How much space is left on my disk?", "How do I install a program?")
WORKING = "Boswas AI is working\u2026 Escape stops it."
# The model's state in a word or two, for the bar. (Running: the model's name.)
SHORT = {engine.CHECKING: "Looking\u2026", engine.NOTHING: "Not set up", engine.STARTING: "Starting\u2026",
         engine.LOADING: "Loading\u2026", engine.STOPPED: "Stopped", engine.FAILED: "Not started",
         engine.TAKEN: "In use", engine.OFFLINE: "Offline"}
FINE = (engine.CHECKING, engine.NOTHING, engine.STARTING, engine.LOADING, engine.READY)     # nothing to point at


def start_detached(argv: list[str]) -> bool:
    """Start Settings (a fixed argument list of ``engine``) and leave it running. Whether it could be
    started."""
    started = QProcess.startDetached(argv[0], argv[1:])
    return bool(started[0] if isinstance(started, tuple) else started)


class Column(QWidget):
    """What stands in the middle of the window, no wider than text is comfortable to read at its size."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.fluent_text_size_changed()

    def fluent_text_size_changed(self) -> None:
        self.setMaximumWidth(fluent.scaled(CONTENT_MAX_WIDTH))

    def centre(self, margins: tuple[int, int, int, int], parent: QWidget | None = None) -> QWidget:
        """A widget with this one in its middle."""
        holder = QWidget(parent)
        row = QHBoxLayout(holder)
        row.setContentsMargins(*margins)
        row.setSpacing(0)
        row.addStretch(0)
        row.addWidget(self, 1)
        row.addStretch(0)
        return holder


# --- the message box ------------------------------------------------------------------------------------------

class Composer(QPlainTextEdit):
    """Where the person types: Enter sends, Shift+Enter starts a new line, Escape stops the answer. As high as
    its text, up to COMPOSER_LINES."""

    sent = Signal()
    stopped = Signal()
    focused = Signal()                          # it has got or lost the keyboard

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("fluentBare", True)                # the box around it is ComposerBox's
        self.setProperty("fluentFocusRing", False)          # which shows the focus too
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setPlaceholderText("Ask Boswas AI")
        self.setAccessibleName("Message to Boswas AI")
        self.setAccessibleDescription("Enter sends, Shift+Enter starts a new line, Escape stops the answer.")
        self.setTabChangesFocus(True)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.textChanged.connect(self._fit)
        self._fit()

    def message(self) -> str:
        return self.toPlainText().strip()

    def _fit(self) -> None:
        lines = max(1, round(self.document().size().height()))      # of a plain text box: lines, wrapped ones too
        shown = min(lines, COMPOSER_LINES)
        policy = Qt.ScrollBarPolicy
        self.setVerticalScrollBarPolicy(policy.ScrollBarAsNeeded if lines > shown else policy.ScrollBarAlwaysOff)
        height = shown * QFontMetrics(self.font()).lineSpacing() + 2 * round(self.document().documentMargin()) + 2
        if height != self.minimumHeight() or height != self.maximumHeight():
            self.setFixedHeight(height)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.focused.emit()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.focused.emit()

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


class ComposerBox(QFrame):
    """The box around the message: the output that goes with it, the text, a terminal, and Send or Stop."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.output: jobs.Output | None = None
        column = QVBoxLayout(self)
        column.setContentsMargins(14, 10, 10, 8)
        column.setSpacing(4)
        self.attached = QWidget(self)
        row = QHBoxLayout(self.attached)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(fluent.IconWidget("utilities-log-viewer-symbolic", 16, self.attached))
        self.attached_label = fluent.Label("", "caption", self.attached, tone="secondary", elide=True)
        self.attached_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row.addWidget(self.attached_label, 1)
        self.detach_button = fluent.IconButton("window-close-symbolic", "Do not send this output", self.attached)
        self.detach_button.clicked.connect(lambda: self.attach(None))
        row.addWidget(self.detach_button)
        self.attached.hide()
        column.addWidget(self.attached)
        self.composer = Composer(self)
        self.composer.focused.connect(self.update)
        column.addWidget(self.composer)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.terminal_button = fluent.IconButton(fluent.icon("boswas-terminal", "utilities-terminal"),
                                                 "Open a terminal in this chat", self, icon_size=20)
        self.send_button = fluent.IconButton(fluent.icon("go-up-symbolic", color="on-accent"),
                                             "Send the message (Enter)", self)
        self.send_button.setAccessibleName("Send")
        self.stop_button = fluent.IconButton(fluent.icon("media-playback-stop-symbolic", color="on-accent"),
                                             "Stop the answer and the tool that runs (Escape)", self)
        self.stop_button.setAccessibleName("Stop")
        for button in (self.send_button, self.stop_button):
            button.setProperty("accent", True)
            button.setProperty("fluentRound", True)
        self.stop_button.hide()
        row.addWidget(self.terminal_button)
        row.addStretch(1)
        row.addWidget(self.send_button)
        row.addWidget(self.stop_button)
        column.addLayout(row)
        QWidget.setTabOrder(self.composer, self.send_button)
        QWidget.setTabOrder(self.send_button, self.stop_button)
        QWidget.setTabOrder(self.stop_button, self.terminal_button)

    def attach(self, output: jobs.Output | None) -> None:
        """The output of a terminal goes with the next message (or, with None, does not)."""
        self.output = output
        self.attached_label.setText(output.label() if output is not None else "")
        self.attached.setVisible(output is not None)

    def mousePressEvent(self, event) -> None:
        self.composer.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        focus = self.composer.hasFocus()
        # The outline of the box that has the keyboard: the accent as ink (a line has to stand out on the page).
        fluent.paint.rounded_rect(QPainter(self), self.rect(), 20, "card",
                                  "accent-text" if focus else "stroke-strong", 2 if focus else 1)


# --- the conversation's blocks ----------------------------------------------------------------------------------

class Question(QWidget):
    """What the person asked: a bubble at the right, as wide as its words need and no wider than most of the
    column."""

    SHARE = 0.8

    def __init__(self, text: str, handed: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 8, 0, 0)
        row.addStretch(1)
        self.bubble = Bubble(self)
        column = QVBoxLayout(self.bubble)
        column.setContentsMargins(16, 10, 16, 10)
        column.setSpacing(4)
        self.prose = Prose(text, "Your message", self.bubble)
        self.prose.setVisible(bool(text))
        column.addWidget(self.prose)
        self.handed = fluent.Label(handed, "caption", self.bubble, tone="secondary", wrap=True)
        self.handed.setVisible(bool(handed))
        column.addWidget(self.handed)
        row.addWidget(self.bubble)
        self.setAccessibleName("You")

    def _fit(self) -> None:
        most = max(1, round(self.width() * self.SHARE))
        metrics = QFontMetrics(self.prose.font())
        words = max((metrics.horizontalAdvance(line) for line in self.prose.text().split("\n")), default=0)
        if self.handed.text():
            words = max(words, QFontMetrics(self.handed.font()).horizontalAdvance(self.handed.text()))
        self.bubble.setFixedWidth(min(most, words + 32 + 6))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()

    def fluent_text_size_changed(self) -> None:
        self._fit()


class Bubble(QFrame):
    def paintEvent(self, _event) -> None:
        # What the person wrote lies on the soft selection (Platinum Lilac on Light, a lilac tint on Onyx), which
        # the toolkit holds readable under the text colours (ADR-0106).
        fluent.paint.rounded_rect(QPainter(self), self.rect(), 18, "accent-soft")


class Reply(QWidget):
    """What the assistant wrote, as it comes, without a box around it. ``first``: of an answer, under its name."""

    run = Signal(object)                        # a CodeBlock: the person pressed Run

    def __init__(self, first: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.mark = fluent.IconWidget("boswas-assistant", 24, self)
        self.who = fluent.Label(DISPLAY_NAME, "body-strong", self)
        head.addWidget(self.mark)
        head.addWidget(self.who, 1)
        self.mark.setVisible(first)
        self.who.setVisible(first)
        column.addLayout(head)
        self.prose = AnswerText("Boswas AI's answer", self)
        self.prose.run.connect(self.run)
        column.addWidget(self.prose)
        self.copy_button = fluent.IconButton("edit-copy-symbolic", "Copy this answer", self)
        self.copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.prose.text()))
        self.copy_button.hide()
        column.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.setAccessibleName(DISPLAY_NAME)

    def finish(self) -> None:
        """The answer has ended: it can be copied, and its commands can be run."""
        self.prose.finish()
        self.copy_button.show()


class Working(QWidget):
    """The line that says the assistant is at work."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 0, 4, 0)
        row.setSpacing(12)
        self.ring = fluent.ProgressRing(self, size=16)
        self.label = fluent.Label("", "caption", self, tone="secondary", wrap=True)
        row.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.label, 1)
        self.set_text(WORKING)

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
    """What stands in the conversation while Boswas AI cannot answer: what is missing and what to do about it.
    ``steps``: commands to run one after the other, each with its own Run."""

    run = Signal(object)                        # a CodeBlock

    def __init__(self, title: str, text: str, parent: QWidget | None = None, *, steps: tuple[str, ...] = (),
                 buttons: tuple = ()) -> None:
        super().__init__(parent, padding=20, spacing=12)
        self.title = self.add(fluent.Label(title, "subtitle", self, wrap=True))
        self.prose = self.add(Prose(text, title, self))
        self.steps: list[CodeBlock] = []
        for number, text_of_step in enumerate(steps, 1):
            command, about = jobs.step(text_of_step)
            block = self.add(CodeBlock(markup.Code(command, "bash"), f"Step {number}" + (f": {about}" if about else ""),
                                       self))
            block.offer()
            block.run.connect(self.run)
            self.steps.append(block)
        self.buttons: dict[str, fluent.Button] = {}
        if buttons:
            row = QHBoxLayout()
            row.setSpacing(8)
            for key, label, slot in buttons:
                button = fluent.Button(label, self)
                button.clicked.connect(slot)
                self.buttons[key] = button
                row.addWidget(button)
            row.addStretch(1)
            self.add_layout(row)
        self.setAccessibleName(title)


class Welcome(QWidget):
    """An empty chat: the mark, a word, and questions to begin with."""

    chosen = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 48, 0, 16)
        column.setSpacing(12)
        middle = Qt.AlignmentFlag.AlignHCenter
        self.mark = fluent.IconWidget("boswas-assistant", 72, self)
        self.title = fluent.Label("What can I do for you?", "title", self, wrap=True)
        self.text = fluent.Label(
            "I answer on this computer. What I may look at or do here is what you chose for AI agents, and every tool "
            "I use shows up in the chat with what came of it.", "body", self, tone="secondary", wrap=True)
        self.title.setAlignment(middle)
        self.text.setAlignment(middle)
        column.addWidget(self.mark, 0, middle)
        column.addWidget(self.title)
        column.addWidget(self.text)
        column.addSpacing(8)
        self.suggestions = []
        for question in SUGGESTIONS:
            button = fluent.Button(question, self)
            button.clicked.connect(lambda _checked=False, text=question: self.chosen.emit(text))
            column.addWidget(button, 0, middle)
            self.suggestions.append(button)
        self.setAccessibleName(self.title.text())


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
        self.column = Column()
        self.body = QVBoxLayout(self.column)
        self.body.setContentsMargins(0, 8, 0, 16)
        self.body.setSpacing(16)
        self.body.addStretch(1)
        self.setWidget(self.column.centre((32, 0, 32, 0), self))
        self._follow, self._reading = True, False
        self._order = QTimer(self)
        self._order.setSingleShot(True)
        self._order.setInterval(0)
        self._order.timeout.connect(self.order)
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(self._range_changed)
        bar.valueChanged.connect(self._moved)

    def blocks(self) -> list[QWidget]:
        return [self.body.itemAt(index).widget() for index in range(self.body.count() - 1)]

    def add(self, block: QWidget, *, first: bool = False) -> QWidget:
        block.setParent(self.column)
        self.body.insertWidget(0 if first else self.body.count() - 1, block)
        self._order.start()
        return block

    def remove(self, block: QWidget) -> None:
        # Hidden first and never without a parent: a block that was added a moment ago is still due to be
        # shown by its layout, and would be shown as a window of its own.
        block.hide()
        self.body.removeWidget(block)
        block.deleteLater()

    def order(self) -> None:
        """Tab goes through the conversation as it is read, whenever its parts were made."""
        previous: QWidget = self
        for block in self.blocks():
            for part in (block, *block.findChildren(QWidget)):
                if part.focusPolicy() & Qt.FocusPolicy.TabFocus and part.focusProxy() is None:
                    QWidget.setTabOrder(previous, part)
                    previous = part

    def terminals(self) -> list[JobTerminal]:
        return self.column.findChildren(JobTerminal)

    def follow(self, follow: bool) -> None:
        """Stay at the end as the conversation grows (True), or show what is there from its top (False: what
        stands in an empty conversation is read from its first line)."""
        self._reading = not follow
        self._follow = follow
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum() if follow else 0)

    def reveal(self, block: QWidget) -> None:
        """Bring a block into view, once it has been laid out."""
        QTimer.singleShot(0, block, lambda: self.ensureWidgetVisible(block, 0, 16))

    def _moved(self, value: int) -> None:
        if not self._reading:
            self._follow = value >= self.verticalScrollBar().maximum() - 4

    def _range_changed(self, _minimum: int, maximum: int) -> None:
        if self._follow:
            self.verticalScrollBar().setValue(maximum)


class Chat:
    """One conversation of the window: its blocks, the engine's side of it, and what of an answer is open."""

    def __init__(self, number: int, thread: Thread, conversation: engine.Conversation | None = None) -> None:
        self.number, self.key, self.thread, self.conversation = number, f"chat-{number}", thread, conversation
        self.title = ""
        self.intro: QWidget | None = None       # what stands in it while nothing was asked
        self.intro_kind = ""
        self.first = True                       # the next Reply is the first of its answer
        self.reply: Reply | None = None
        self.working: Working | None = None
        self.receipts: dict[int, Receipt] = {}
        self.asking: Receipt | None = None

    def empty(self) -> bool:
        return not self.thread.terminals() and all(block is self.intro for block in self.thread.blocks())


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


class Chip(fluent.Button):
    """A button of the bar. Its words are cut with an ellipsis where the bar has no room for them, and are then
    whole in its tool tip."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("", parent, icon="pan-down-symbolic", subtle=True)
        self._words = ""
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)     # the arrow stands after the words
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def words(self) -> str:
        return self._words

    def set_words(self, words: str) -> None:
        self._words = words
        self.updateGeometry()
        self._cut()

    def _around(self) -> int:
        """What the button needs beside its words."""
        return super().sizeHint().width() - self.fontMetrics().horizontalAdvance(self.text())

    def _cut(self) -> None:
        room = self.width() - self._around()
        shown = self.fontMetrics().elidedText(self._words, Qt.TextElideMode.ElideRight, max(0, room))
        if shown != self.text():
            self.setText(shown)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(self._around() + self.fontMetrics().horizontalAdvance(self._words) + 1, hint.height())

    def minimumSizeHint(self) -> QSize:
        return QSize(min(self.sizeHint().width(), fluent.scaled(88)), super().sizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._cut()


class StatusStrip(QWidget):
    """The bar above every page: the model and the access, each a button that shows what there is to say. What
    is wrong is shown without being asked for, until it is right again."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)
        outer.setSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(0)
        self.card = fluent.Card(self, padding=12, spacing=12)
        self.model, self.access = StatusRow("Model", self.card), StatusRow("Access", self.card)
        self.model_mark, self.model_chip = fluent.StatusIcon("busy", 16, self), Chip(self)
        self.access_mark, self.access_chip = fluent.StatusIcon("busy", 16, self), Chip(self)
        self._by_itself: set[StatusRow] = set()             # rows that opened themselves
        for row, mark, chip in ((self.model, self.model_mark, self.model_chip),
                                (self.access, self.access_mark, self.access_chip)):
            self.card.add(row)
            row.hide()
            bar.addWidget(mark)
            bar.addWidget(chip)
            bar.addSpacing(12)
            chip.clicked.connect(lambda _checked=False, which=row: self.show_row(which, which.isHidden()))
        bar.addStretch(1)
        self.delete_button = fluent.IconButton("user-trash-symbolic", "Delete this chat", self)
        bar.addWidget(self.delete_button)
        outer.addLayout(bar)
        outer.addWidget(self.card)
        self.card.hide()
        self.setAccessibleName("Status")

    def show_row(self, row: StatusRow, shown: bool, *, by_itself: bool = False) -> None:
        self._by_itself.discard(row)
        if shown and by_itself:
            self._by_itself.add(row)
        row.setVisible(shown)
        self.card.setVisible(not self.model.isHidden() or not self.access.isHidden())
        self._describe()

    def tell(self, row: StatusRow, short: str, kind: str, title: str, detail: str = "", label: str = "", *,
             wrong: bool = False) -> None:
        """What is so now: ``short`` for the bar, the rest for its row. ``wrong``: the row shows itself."""
        mark, chip = (self.model_mark, self.model_chip) if row is self.model else (self.access_mark, self.access_chip)
        mark.set_kind(kind)
        chip.set_words(short)
        chip.setToolTip(title)
        row.show_status(kind, title, detail, label)
        if wrong and row.isHidden():
            self.show_row(row, True, by_itself=True)
        elif not wrong and row in self._by_itself:
            self.show_row(row, False)
        self._describe()

    def _describe(self) -> None:
        for row, chip in ((self.model, self.model_chip), (self.access, self.access_chip)):
            chip.setAccessibleName(f"{row.accessibleName()}. {'Show' if row.isHidden() else 'Hide'} details")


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
        self.column = Column()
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
        self.setWidget(self.column.centre((32, 8, 32, 24), self))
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


class PaneHead(QWidget):
    """The mark and the name at the top of the pane."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 4, 12, 12)
        row.setSpacing(10)
        row.addWidget(fluent.IconWidget("boswas-assistant", 28, self))
        row.addWidget(fluent.Label(DISPLAY_NAME, "subtitle", self, elide=True), 1)


class AssistantWindow(fluent.FluentWindow):
    """Boswas AI. ``arguments``: ``--port N`` and ``--model NAME`` of the start (``engine.options``).

    For tests: ``connector`` (the connector the assistant works through; otherwise the device's own, as Boswas
    AI), ``starter`` (what starts Settings) and ``session_factory`` (what runs a small terminal's program).
    """

    WATCH_MS = 2000                             # how often the access and the model are looked at again

    def __init__(self, arguments: list[str] | None = None, *, connector=None, starter=None,
                 session_factory=None) -> None:
        super().__init__(APP_ID, DISPLAY_NAME, navigation={"header": False, "pane_width": 260},
                         icon="boswas-assistant", size=(1100, 760), minimum_size=(560, 480))
        try:
            self.port, self.wanted = engine.options(list(arguments or []))
        except ValueError:
            self.port, self.wanted = engine.DEFAULT_PORT, None
        self._given_connector = connector
        self.starter = starter if starter is not None else start_detached
        self.session_factory = session_factory
        self.worker = fluent.Worker(self)
        self.bridge = Bridge(self)
        self.loaded = None                      # the engine (engine.load), once it is there
        self.connector = None
        self.model: engine.Model | None = None
        self.allowance: engine.Allowance | None = None
        self.status = engine.Status()
        self.missing = ""                       # why the engine cannot be used, when it cannot
        self.chats: dict[int, Chat] = {}        # by number; an engine's event for a number not here is not shown
        self.chat: Chat | None = None           # the one that is shown (or was, under another page)
        self.answering: Chat | None = None      # the one being answered: one at a time
        self.stopping = False
        self._numbers = 0
        self._store: SettingsStore | None = None
        self._renew = False
        self._connect_again = False
        self._told_again = False
        self._closing = False

        nav = self.navigation
        nav.set_pane_header(PaneHead())
        self.strip = StatusStrip()
        nav.add_banner(self.strip)
        nav.add_action(NEW, "New chat", icon="document-edit-symbolic", footer=False,
                       tooltip="Start another conversation (Ctrl+N)")
        nav.add_section("Chats")
        self.talk = self._talk_page()
        self._add_chat()
        QWidget.setTabOrder(self.strip.delete_button, self.thread)      # above the message box, and before it
        QWidget.setTabOrder(self.thread, self.composer)
        self.may = MayPage()
        nav.add_page(MAY, "What it may do", self.may, icon="changes-allow-symbolic", footer=True,
                     tooltip="The access you chose for AI agents, tool by tool")
        self.told = ToldPage()
        nav.add_page(TOLD, "What it was told", self.told, icon="eye-open-symbolic", footer=True,
                     tooltip="The instructions, the tools and the conversation as they are sent to the model")
        nav.item_invoked.connect(self._invoked)
        nav.current_changed.connect(self._page_changed)

        self.strip.model.button.clicked.connect(self._model_action)
        self.strip.access.button.clicked.connect(self.open_settings)
        self.strip.delete_button.clicked.connect(self.delete_chat)
        self.may.settings_button.clicked.connect(self.open_settings)
        self.composer.sent.connect(self.send)
        self.composer.stopped.connect(self.stop)
        self.send_button.clicked.connect(self.send)
        self.stop_button.clicked.connect(self.stop)
        self.terminal_button.clicked.connect(self.open_terminal)
        self.message.action_triggered.connect(self._show_question)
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

        self.strip.tell(self.strip.access, "Access\u2026", "busy", "Reading what AI agents may do\u2026")
        self._show_model(self.status)
        self._sync()
        self.composer.setFocus()
        self.worker.submit(self._boot, on_done=self._booted, on_error=self._boot_failed, key="boot")

    # --- what is shown and asked now ---

    @property
    def busy(self) -> bool:
        return self.answering is not None

    @property
    def number(self) -> int:
        return self.chat.number

    @property
    def thread(self) -> Thread:
        return self.chat.thread

    @property
    def conversation(self):
        return self.chat.conversation

    # --- the pages ---

    def _talk_page(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 12)
        column.setSpacing(8)
        self.threads = QStackedWidget(page)
        column.addWidget(self.threads, 1)
        below = Column()
        rows = QVBoxLayout(below)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        self.message = fluent.InfoBar("info", parent=below)
        self.message.hide()
        rows.addWidget(self.message)
        self.box = ComposerBox(below)
        self.composer, self.send_button = self.box.composer, self.box.send_button
        self.stop_button, self.terminal_button = self.box.stop_button, self.box.terminal_button
        rows.addWidget(self.box)
        self.footnote = fluent.Label(engine.ON_THIS_COMPUTER, "caption", below, tone="secondary", wrap=True)
        self.footnote.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        rows.addWidget(self.footnote)
        column.addWidget(below.centre((32, 0, 32, 0), page))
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
        conversation = engine.Conversation(loaded, connector, model, _Listener(self.bridge, 1))
        return loaded, connector, model, conversation, engine.allowance(loaded, connector)

    def _booted(self, made) -> None:
        self.loaded, self.connector, self.model, conversation, allowance = made
        if self._closing:
            return
        self._parser = conversation.assistant.parser        # made once: every chat asks for the same calls
        for chat in self.chats.values():
            chat.conversation = conversation if chat.number == 1 else self._converse(chat.number)
        self._show_allowance(allowance)
        self.connect_model()
        self.watch.start()
        self._refresh_told()

    def _boot_failed(self, error: Exception) -> None:
        self.missing = str(error) if isinstance(error, engine.Missing) else (
            f"Boswas AI could not start ({type(error).__name__}).")
        self.strip.tell(self.strip.model, "Cannot run", "danger", "Boswas AI cannot run here", self.missing)
        self.strip.tell(self.strip.access, "Access: not read", "neutral", "AI agent access: not read", "",
                        "Open Settings")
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
        if action == "setup":
            self.show_setup()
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
        short = SHORT.get(status.state) or words["title"].removesuffix(" is running")
        self.strip.tell(self.strip.model, short, words["kind"], words["title"], words["detail"], words["label"],
                        wrong=status.state not in FINE)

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
        self.strip.tell(self.strip.access, allowance.title.replace("AI agent access", "Access"), kind,
                        allowance.title, " ".join(allowance.lines), "Open Settings", wrong=kind == "warning")
        self.strip.access.button.setToolTip("Privacy & security > AI agents: choose what AI agents may do")
        self.strip.access.button.setAccessibleName("Open AI agents in Settings")
        self.may.show_allowance(allowance)
        self._refresh_told()

    def open_settings(self) -> None:
        """Settings at Privacy & security > AI agents: the access is changed there, never here."""
        if not self.starter(list(engine.SETTINGS)):
            self.say("warning", "Settings could not be opened. It may not be installed on this device.")

    def say(self, severity: str, text: str, action: str | None = None) -> None:
        self.message.set_action(action)
        self.message.show_message(severity, text)

    # --- small terminals ---

    def _terminal(self, command: str = "", notices: tuple[str, ...] = ()) -> JobTerminal:
        if self._store is None:
            self._store = SettingsStore(parent=self)        # the look the person gave Terminal
        terminal = JobTerminal(self._store, command, notices, session_factory=self.session_factory)
        terminal.closed.connect(self._close_terminal)
        terminal.ended.connect(self._terminal_ended)
        terminal.handed.connect(self._hand_over)
        terminal.leave.connect(self.focus_composer)
        return terminal

    def run_block(self, block: CodeBlock) -> None:
        """The person pressed Run on a command: it runs in a small terminal below it, as it is shown."""
        if not block.job or self._closing:
            return
        if block.terminal is None:
            command = block.job.command
            notices = self.loaded.assistant.cautions(command) if self.loaded is not None else ()
            block.dock(self._terminal(command, tuple(notices)))
        block.terminal.begin()
        self.thread.order()
        self.thread.reveal(block.terminal)

    def open_terminal(self) -> None:
        """A small terminal with the person's shell, at the end of the chat."""
        self._show_chat(self.chat)
        terminal = self.thread.add(self._terminal())
        self.thread.follow(True)
        terminal.begin()
        self.thread.order()
        self.thread.reveal(terminal)

    def show_setup(self) -> None:
        """What to run to set Boswas AI up: the chat with its steps, at the first one."""
        self._show_chat(self.chat)
        self._show_intro()
        steps = getattr(self.chat.intro, "steps", None)
        if not steps:                                       # this chat has begun: another one says it
            self.new_conversation()
            steps = getattr(self.chat.intro, "steps", None)
        if steps:
            self.thread.reveal(steps[0])
            steps[0].run_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def _terminal_ended(self, terminal: JobTerminal) -> None:
        if self._closing:
            return
        if self.status.state == engine.NOTHING and terminal.succeeded:
            self.connect_model()                            # a step of the setup, perhaps: look again
        self._show_intro()

    def _close_terminal(self, terminal: JobTerminal) -> None:
        busy = terminal.busy()
        if busy and not self.ask("Close this terminal?", f"\u201c{busy}\u201d is still running in it and will be "
                                 "ended.", "Close terminal", "Cancel"):
            return
        terminal.shutdown()
        block = terminal.parentWidget()
        if isinstance(block, CodeBlock):
            block.undock()
            block.run_button.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.composer.setFocus()
        terminal.hide()
        block.layout().removeWidget(terminal)
        terminal.setParent(None)                            # not one of the chat's any more
        terminal.deleteLater()
        self._show_intro()

    def _hand_over(self, output: jobs.Output) -> None:
        """The output of a terminal goes with the next message: the person reads and sends it."""
        self.box.attach(output)
        self.focus_composer()

    def _running(self, chat: Chat | None = None) -> list[str]:
        """What runs in the small terminals of a chat, or of all."""
        chats = [chat] if chat is not None else list(self.chats.values())
        return [busy for each in chats for terminal in each.thread.terminals() if (busy := terminal.busy())]

    # --- what was told ---

    def _page_changed(self, key: str) -> None:
        for chat in self.chats.values():
            if chat.key == key:
                self._switch(chat)
        self.strip.delete_button.setVisible(key == self.chat.key)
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

    # --- the chats ---

    def _converse(self, number: int):
        """The engine's side of another conversation; None while there is no engine."""
        if self.loaded is None:
            return None
        return engine.Conversation(self.loaded, self.connector, self.model, _Listener(self.bridge, number),
                                   self._parser)

    def _add_chat(self) -> Chat:
        self._numbers += 1
        thread = Thread()
        chat = self.chats[self._numbers] = Chat(self._numbers, thread, self._converse(self._numbers))
        self.threads.addWidget(thread)
        if self.chat is None:
            self.chat = chat
        self.navigation.add_page(chat.key, "New chat", self.talk, icon="text-x-generic-symbolic",
                                 tooltip="Kept only until the window closes")
        return chat

    def _switch(self, chat: Chat) -> None:
        """Show this chat on the page the chats share."""
        self.chat = chat
        self.threads.setCurrentWidget(chat.thread)
        self.navigation.set_item_badge(chat.key, None)
        self.message.hide()
        self._show_intro()
        self._sync()
        self._tell_waiting()

    def _show_chat(self, chat: Chat) -> None:
        self.navigation.set_current(chat.key)

    def _tell_waiting(self) -> None:
        """A change waits for an answer in a chat that is not shown, or while the person types into a small
        terminal (a password, perhaps): it is told, and the keyboard is not taken away."""
        waiting = self.answering
        if waiting is None or waiting.asking is None:
            return
        if waiting is not self.chat:
            self.navigation.set_item_badge(waiting.key, "1")
            self.say("warning", "Boswas AI waits for your answer in another chat.", "Show")
        elif self._in_terminal():
            self.say("warning", "Boswas AI waits for your answer.", "Show")

    def _in_terminal(self) -> bool:
        focus = self.focusWidget()
        return any(terminal.running() and terminal.isAncestorOf(focus) for terminal in self.thread.terminals()
                   ) if focus is not None else False

    def _show_question(self) -> None:
        """The message bar's button: the chat in which a change waits for an answer."""
        chat = self.answering
        if chat is not None and chat.asking is not None:
            self._show_chat(chat)
            chat.thread.reveal(chat.asking)
            chat.asking.deny.setFocus(Qt.FocusReason.OtherFocusReason)

    def new_conversation(self) -> None:
        """Another chat; the ones before it stay in the pane. One that is being answered is stopped first."""
        if self.busy:
            self._renew = True
            self.stop()
            return
        self._renew = False
        chat = self.chat if self.chat.empty() else next((chat for chat in self.chats.values() if chat.empty()), None)
        self._show_chat(chat if chat is not None else self._add_chat())
        self.message.hide()
        self._show_intro()
        self._refresh_told()
        self.focus_composer()

    def delete_chat(self) -> None:
        """Forget the chat that is shown: its words, and what its small terminals still run."""
        chat = self.chat
        if chat is self.answering:
            return
        running = self._running(chat)
        if running and not self.ask("Delete this chat?", self._still_running(running), "Delete", "Cancel"):
            return
        others = [other for other in self.chats.values() if other is not chat]
        self._show_chat(others[-1] if others else self._add_chat())
        for terminal in chat.thread.terminals():
            terminal.shutdown()
        del self.chats[chat.number]
        self.navigation.remove_item(chat.key)
        self.threads.removeWidget(chat.thread)
        chat.thread.hide()
        chat.thread.deleteLater()
        self._refresh_told()
        self.focus_composer()

    @staticmethod
    def _still_running(running: list[str]) -> str:
        names = ", ".join(f"\u201c{name}\u201d" for name in running[:4])
        return f"Still running in its terminals, and ended with it: {names}."

    # --- the conversation ---

    def _invoked(self, key: str) -> None:
        if key == NEW:
            self.new_conversation()

    def focus_composer(self) -> None:
        self._show_chat(self.chat)
        self.composer.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def can_send(self) -> bool:
        return (self.conversation is not None and not self.busy and self.status.state == engine.READY
                and not self.worker.busy("answer"))

    def suggest(self, text: str) -> None:
        """One of the questions of an empty chat was pressed."""
        self.composer.setPlainText(text)
        self.composer.setFocus()
        self.send()

    def send(self) -> None:
        """Send what is typed, with the output that was put to it."""
        text, output = self.composer.message(), self.box.output
        if not (text or output) or self.busy:
            return
        if not self.can_send():
            self.say("info", "Boswas AI cannot answer yet: " + (
                self.missing or engine.model_words(self.status, self.port)["title"].rstrip("\u2026") + "."))
            return
        self.message.hide()
        self._show_chat(self.chat)
        self._drop_intro()
        chat = self.chat
        chat.thread.follow(True)
        self.composer.clear()
        self.box.attach(None)
        if output is None:
            question = text
        else:
            text = text or jobs.EMPTY_QUESTION
            question = engine.with_output(self.loaded, text, output)
        chat.thread.add(Question(text, f"With the {output.label()[0].lower()}{output.label()[1:]}" if output else ""))
        if not chat.title:
            line = " ".join(text.split())
            chat.title = line if len(line) <= TITLE_CHARS else line[:TITLE_CHARS - 1].rstrip() + "\u2026"
            self.navigation.set_item_text(chat.key, chat.title)
        chat.first, chat.reply, chat.receipts, chat.asking = True, None, {}, None
        chat.working = chat.thread.add(Working())
        self.answering, self.stopping = chat, False
        self._sync()
        chat.conversation.begin()
        self.worker.submit(chat.conversation.ask, question, on_done=self._answered, on_error=self._failed,
                           key="answer")

    def stop(self) -> None:
        """Stop the answer: the request to the model and the tool that runs. What is shown afterwards is what
        happened."""
        chat = self.answering
        if chat is None or self.stopping or chat.conversation is None:
            return
        self.stopping = True
        if chat.working is not None:
            chat.working.set_text("Stopping\u2026")
        self._sync()
        chat.conversation.stop()

    def _say_more(self, chat: Chat) -> Reply:
        """The block the model's next words go to."""
        if chat.reply is None:
            chat.reply = Reply(chat.first)
            chat.first = False
            chat.reply.run.connect(self.run_block)
            self._place(chat, chat.reply)
        return chat.reply

    def _text(self, number: int, text: str) -> None:
        chat = self.chats.get(number)
        if chat is None or chat is not self.answering:
            return
        self._say_more(chat).prose.add_text(text)

    def _call(self, number: int, call: dict) -> None:
        chat = self.chats.get(number)
        if chat is None:
            return
        receipt = chat.receipts.get(call["number"])
        if receipt is None:
            receipt = chat.receipts[call["number"]] = Receipt(call)
            receipt.decided.connect(self._decided)
            self._place(chat, receipt)
            chat.reply = None                   # what the model writes next stands below the receipt
        else:
            receipt.update_call(call)
        if receipt is chat.asking and receipt.kind() != "asking":
            chat.asking = None
            self._sync()

    def _approval(self, number: int, call: dict) -> None:
        chat = self.chats.get(number)
        if chat is None or not chat.receipts:
            if chat is not None and chat.conversation is not None:
                chat.conversation.decide(False)             # nothing to show the question in: not allowed
            return
        receipt = chat.receipts[max(chat.receipts)]
        chat.asking = receipt
        receipt.ask(call.get("shown") or "")
        if chat.working is not None:
            chat.working.set_text("Boswas AI waits for your answer above.")
        if chat is self.chat and not self._in_terminal():
            chat.thread.follow(True)            # the question is the end of the conversation: bring it into view
            receipt.deny.setFocus(Qt.FocusReason.OtherFocusReason)
        self._tell_waiting()
        self._sync()

    def _decided(self, allowed: bool) -> None:
        chat = self.answering
        if chat is None:
            return
        chat.asking = None
        self.message.hide()
        if chat.working is not None and not self.stopping:
            chat.working.set_text("Boswas AI is working\u2026 The desktop asks for the administrator's password."
                                  if allowed else WORKING)
        if chat.conversation is not None:
            chat.conversation.decide(allowed)
        self.composer.setFocus()
        self._sync()

    @staticmethod
    def _place(chat: Chat, block: QWidget) -> None:
        """Add a block of the answer above the line that says the assistant is at work."""
        chat.thread.add(block)
        if chat.working is not None:
            chat.thread.body.removeWidget(chat.working)
            chat.thread.body.insertWidget(chat.thread.body.count() - 1, chat.working)

    def _answered(self, answer: engine.Answer) -> None:
        chat = self._ended()
        if chat is None:
            return
        if answer.said:
            self._say_more(chat).prose.set_text(answer.said)    # the model's words; the notice stands on its own
        else:
            if chat.reply is not None:
                chat.thread.remove(chat.reply)
            chat.thread.add(Notice("neutral", "Boswas AI gave no answer."))
        if answer.note:
            title, _, body = answer.note.strip().partition("\n")
            chat.thread.add(Notice("warning", title, body))
        self._idle(chat)

    def _failed(self, error: Exception) -> None:
        chat = self._ended()
        if chat is None:
            return
        forgotten = "Boswas AI will not remember this question."
        if self.loaded is not None and isinstance(error, self.loaded.assistant.Stopped):
            chat.thread.add(Notice("neutral", "Stopped", f"{forgotten} What the receipts above say has happened."
                                   if chat.receipts else forgotten))
        elif self.loaded is not None and isinstance(error, self.loaded.ai.AIError):
            chat.thread.add(Notice("danger", "The model did not answer", f"{error}\n{forgotten}"))
            self._look()
        else:
            chat.thread.add(Notice("danger", "Boswas AI failed",
                                   f"Something went wrong inside Boswas AI ({type(error).__name__}). {forgotten}"))
        self._idle(chat)

    def _ended(self) -> Chat | None:
        """The answer's task has ended: the chat it was for; None when nothing of it is to be shown (the window
        closes)."""
        chat, self.answering = self.answering, None
        if chat is None:
            return None
        if chat.working is not None:
            chat.thread.remove(chat.working)
            chat.working = None
        for receipt in chat.receipts.values():              # every call the engine began it also ended: not here
            if receipt.kind() in ("running", "asking"):
                receipt.update_call({"kind": "unknown", "text": "Nothing more is known about this call here. "
                                     "Settings > Privacy & security > AI agents shows the record of it."})
        chat.asking = None
        self.navigation.set_item_badge(chat.key, None)
        return None if self._closing else chat

    def _idle(self, chat: Chat) -> None:
        self.stopping = False
        chat.reply = None
        for block in chat.thread.blocks():
            if isinstance(block, Reply):
                block.finish()
        chat.thread.order()
        self._sync()
        self._refresh_told()
        if self._renew:                                     # New chat was pressed while it was answered
            self.new_conversation()

    # --- what the window shows in between ---

    def _show_intro(self) -> None:
        """What stands in an empty chat: how to begin, or why Boswas AI cannot answer."""
        chat = self.chat
        if chat.intro is None and any(not isinstance(block, JobTerminal) for block in chat.thread.blocks()):
            return
        kind = "missing" if self.missing else engine.NOTHING if self.status.state == engine.NOTHING else "ask"
        key = kind + "\n" + self.status.detail + "\n".join(self.status.steps) if kind != "ask" else kind
        if key == chat.intro_kind and chat.intro is not None:
            return
        if chat.intro is not None and not self.missing and self.status.state == engine.CHECKING:
            return                                          # it is being looked for: what is so is said next
        if self._works(chat.intro):
            return                                          # a step runs in it: again when that has ended
        self._drop_intro()
        if kind == "missing":
            intro = Setup("Boswas AI cannot run here", self.missing)
        elif kind == engine.NOTHING:
            intro = Setup("Set up Boswas AI",
                          f"{self.status.detail}\n\nRun these steps, one after the other. Each runs here, in a small "
                          "terminal, when you press Run. Boswas AI never downloads or builds anything by itself.",
                          steps=self.status.steps, buttons=(("check", "Check again", self.connect_model),))
            intro.run.connect(self.run_block)
        else:
            intro = Welcome()
            intro.chosen.connect(self.suggest)
        chat.intro, chat.intro_kind = chat.thread.add(intro, first=True), key
        if not chat.thread.terminals():
            chat.thread.follow(False)

    @staticmethod
    def _works(intro: QWidget | None) -> bool:
        return intro is not None and any(terminal.running() for terminal in intro.findChildren(JobTerminal))

    def _drop_intro(self) -> None:
        chat = self.chat
        if chat.intro is not None and not self._works(chat.intro):      # (what runs in it stays, with it)
            for terminal in chat.intro.findChildren(JobTerminal):
                terminal.shutdown()
            chat.thread.remove(chat.intro)
        chat.intro, chat.intro_kind = None, ""

    def _sync(self) -> None:
        """Buttons and the message box as the state has them."""
        self.send_button.setVisible(not self.busy)
        self.stop_button.setVisible(self.busy)
        self.stop_button.setEnabled(self.busy and not self.stopping)
        self.send_button.setEnabled(self.can_send())
        self.strip.delete_button.setEnabled(self.chat is not self.answering)
        self.composer.setPlaceholderText(
            "Boswas AI is answering in another chat" if self.busy and self.answering is not self.chat else
            "Ask Boswas AI" if self.can_send() or self.busy else "Boswas AI cannot answer yet")

    # --- keys and closing ---

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and event.modifiers() == Qt.KeyboardModifier.NoModifier and self.busy:
            self.stop()
            event.accept()
            return
        super().keyPressEvent(event)

    def _shut_down(self) -> None:
        """End everything this window started: the answer and its tool, the small terminals, then the model's
        server. Nothing is left running."""
        if self._closing:
            return
        self._closing = True
        self.watch.stop()
        if self.answering is not None and self.answering.conversation is not None:
            self.answering.conversation.stop()
        for chat in self.chats.values():
            for terminal in chat.thread.terminals():
                terminal.shutdown()
        if self.model is not None:
            self.model.shutdown()
        self.worker.shutdown(5000)

    def closeEvent(self, event) -> None:
        running = [] if self._closing else self._running()
        if running and not self.ask("Close Boswas AI?", self._still_running(running), "Close", "Cancel"):
            event.ignore()
            return
        self._shut_down()
        super().closeEvent(event)
