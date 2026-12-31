"""The small terminal of the conversation: a command the person chose to run, or a shell, where they are talking.

    JobPane       Terminal's own pane (``boswas_apps.terminal.pane``) for one program in a page that scrolls
    JobTerminal   the card around it: what runs, how it ended, Stop, Run again, and its output for Boswas AI

It is a real terminal: a program can ask (sudo for the password, apt for a yes), and the keys go to it. It runs as
the person, in their home folder, with the look they gave Terminal. Only a press of theirs starts it, and a command
that does what its text may not say (``boswas_cli.assistant.cautions``) is asked about first, with the words of the
notice and the command as it would run. Nothing of what it prints reaches the model unless the person hands it over.
"""

from __future__ import annotations

import signal

import boswas_fluent as fluent
from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from ..terminal import grid
from ..terminal.pane import TerminalPane, signal_name
from . import jobs
from .prose import Prose

ROWS, ROWS_LARGE = 12, 26               # while a program runs; one that has ended takes the lines it printed
ROWS_LEAST = 2


class JobPane(TerminalPane):
    """One program in a terminal inside a page. What differs from a tab of Terminal: it is not started again by
    Enter, the wheel moves the page unless the terminal has the keyboard, and while a program runs its keys are
    the program's (Ctrl+W does not close the window), with Ctrl+Shift+L as the way out."""

    done = Signal(int, int)             # the exit code, the signal that ended it (or 0)
    leave = Signal()                    # the keyboard goes back to the conversation

    def __init__(self, store, command: str = "", *, session_factory=None, parent: QWidget | None = None) -> None:
        super().__init__(store, "", command=jobs.argv(command) if command else None,
                         session_factory=session_factory, parent=parent)
        self.said = command
        self.active = True
        self.view.installEventFilter(self)
        self.view.setAccessibleDescription("The screen of the terminal. Ctrl+Shift+L goes back to the message box.")

    def start(self) -> None:
        if self.said:                   # as a terminal shows it: the command, then what it prints
            self.view.write_text(f"$ {self.said}\n")
        super().start()
        if self.state == "failed":
            self.done.emit(127, 0)

    def accessible_name(self) -> str:
        return f"Terminal: {jobs.title(self.said)}" if self.said else "Terminal"

    def _send(self, data: bytes) -> None:
        if self.state == "running" and self.session is not None:
            self.session.write(data)

    def interrupt(self) -> None:
        """Ctrl+C."""
        self._send(b"\x03")

    def hang_up(self) -> None:
        """Close the terminal under the program, as closing a window of Terminal does."""
        if self.state != "running" or self.session is None:
            return
        self._pump(everything=True)
        self.session.close()
        self._over(0, int(getattr(signal, "SIGHUP", 1)))

    def _finished(self, status: int, number: int) -> None:
        self._pump(everything=True)
        if self.session is not None:
            self.session.close()
        self._over(status, number)

    def _over(self, status: int, number: int) -> None:
        self.state = "ended"
        self.exit_status = status
        self.view.feed(b"\x1b[?1049l\x1b[?25l")         # the ordinary screen, and no cursor: nothing takes keys
        term = self.view.term
        below = len(term.history) + term.y - (self.used_lines() - 1)
        if below > 0:                                   # up to the last line: an empty one below it takes no room
            self.view.feed(f"\x1b[{below}A".encode())
        self.changed.emit()
        self.done.emit(status, number)

    def printed(self) -> str:
        """What is on the terminal and above it, without the command's own line."""
        term, last = self.view.term, self.used_lines() - 1
        text = grid.selection_text(term, grid.Selection((0, 0), (last, term.cols - 1)))
        return text.removeprefix(f"$ {self.said}").lstrip("\n") if self.said else text

    def used_lines(self) -> int:
        term = self.view.term
        last = term.total_lines() - 1
        while last > 0 and not term.line_text(last):
            last -= 1
        return last + 1

    # --- in a page ---
    def eventFilter(self, watched, event) -> bool:
        if watched is not self.view:
            return super().eventFilter(watched, event)
        kind = event.type()
        if kind == QEvent.Type.ShortcutOverride and self.state == "running":
            event.accept()                                  # the program's key, not the window's shortcut
            return True
        if kind == QEvent.Type.Wheel and not (self.view.hasFocus() and self._scrolls()):
            event.ignore()
            return True
        return kind == QEvent.Type.KeyPress and self._own_key(event)

    def _scrolls(self) -> bool:
        term = self.view.term
        return self.state == "running" or term.total_lines() > term.rows

    def _own_key(self, event) -> bool:
        modifiers, key = Qt.KeyboardModifier, event.key()
        held = event.modifiers() & ~modifiers.KeypadModifier
        if held == modifiers.ControlModifier | modifiers.ShiftModifier:
            slot = {Qt.Key.Key_C: self.view.copy, Qt.Key.Key_V: self.view.paste, Qt.Key.Key_A: self.view.select_all,
                    Qt.Key.Key_F: self.show_find, Qt.Key.Key_L: self.leave.emit}.get(key)
            if slot is not None:
                slot()
                return True
        if self.state == "running":
            return False
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):     # nothing runs: Tab goes on through the window
            self.focusNextPrevChild(key == Qt.Key.Key_Tab and not held & modifiers.ShiftModifier)
            return True
        if key == Qt.Key.Key_Escape:
            self.leave.emit()
            return True
        return False

    def _clipboard_denied(self) -> None:
        if not self._told_clipboard:
            self._told_clipboard = True
            self.info.show_message("info", "The program tried to put text on the clipboard. That is turned off in "
                                           "Terminal's settings.")

    def _menu(self, position, link: str) -> None:
        menu, view = fluent.MenuFlyout(self), self.view
        if link:
            menu.add_item("Open link", lambda: self.open_link(link), icon="document-open-symbolic")
            menu.add_item("Copy link address", lambda: self._copy_text(link), icon="edit-copy-symbolic")
            menu.addSeparator()
        menu.add_item("Copy", view.copy, icon="edit-copy-symbolic", shortcut="Ctrl+Shift+C",
                      enabled=view.has_selection())
        menu.add_item("Paste", view.paste, icon="edit-paste-symbolic", shortcut="Ctrl+Shift+V",
                      enabled=self.state == "running")
        menu.add_item("Select all", view.select_all, shortcut="Ctrl+Shift+A")
        menu.addSeparator()
        menu.add_item("Find", self.show_find, icon="edit-find-symbolic", shortcut="Ctrl+Shift+F")
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.context_menu = menu
        menu.popup(position)


class JobTerminal(fluent.Card):
    """A small terminal in the conversation. ``command`` empty: the person's shell.

    ``notices``: what the command does that its text may not say. With any, nothing runs before Run anyway.
    """

    ended = Signal(object)              # itself: the program has ended
    handed = Signal(object)             # jobs.Output, for the next message
    closed = Signal(object)             # itself: the person closed it
    leave = Signal()

    def __init__(self, store, command: str = "", notices: tuple[str, ...] = (), *, session_factory=None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=12, spacing=8)
        self.store, self.command, self.notices = store, command, tuple(notices)
        self._factory = session_factory
        self.pane: JobPane | None = None
        self.state = "new"              # new, asking, running, ended
        self.succeeded = False
        self.how = ""                   # how it ended, in words
        self._large = self._stopping = False
        head = QHBoxLayout()
        head.setSpacing(8)
        self.symbol = fluent.StatusIcon("neutral", 16, self)
        self.word = fluent.Label("Terminal", "body-strong", self, wrap=True)
        self.word.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.size_button = fluent.IconButton("view-fullscreen-symbolic", "Larger terminal", self)
        self.size_button.clicked.connect(self._resize)
        self.close_button = fluent.IconButton("window-close-symbolic", "Close this terminal", self)
        self.close_button.clicked.connect(self._close)
        head.addWidget(self.symbol)
        head.addWidget(self.word, 1)
        head.addWidget(self.size_button)
        head.addWidget(self.close_button)
        self.add_layout(head)

        self.warning = QWidget(self)
        warning = QVBoxLayout(self.warning)
        warning.setContentsMargins(0, 0, 0, 0)
        warning.setSpacing(8)
        self.what = Prose(command, "The command", self.warning, style="mono")
        self.why = Prose("\n".join(self.notices), "What it does", self.warning)
        self.cancel_button = fluent.Button("Don\u2019t run", self.warning)
        self.anyway_button = fluent.Button("Run anyway", self.warning)
        self.cancel_button.clicked.connect(self._close)
        self.anyway_button.clicked.connect(self.run)
        answers = QHBoxLayout()
        answers.setSpacing(8)
        answers.addWidget(self.cancel_button)
        answers.addWidget(self.anyway_button)
        answers.addStretch(1)
        warning.addWidget(self.what)
        warning.addWidget(self.why)
        warning.addLayout(answers)
        self.warning.hide()
        self.add(self.warning)

        self.place = QVBoxLayout()
        self.add_layout(self.place)
        self.stop_button = fluent.Button("Stop", self, icon="process-stop-symbolic")
        self.stop_button.clicked.connect(self.stop)
        self.again_button = fluent.Button("Run again", self, icon="view-refresh-symbolic")
        self.again_button.clicked.connect(self.begin)
        self.ask_button = fluent.Button("Ask about this", self, icon="boswas-assistant")
        self.ask_button.setToolTip("Put this output into your next message to Boswas AI")
        self.ask_button.clicked.connect(self._hand_over)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        for button in (self.stop_button, self.again_button, self.ask_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        self.add_layout(buttons)
        self.hint = self.add(fluent.Label("Ctrl+Shift+L goes back to the message box.", "caption", self,
                                          tone="secondary", wrap=True))
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(0)
        self._settle.timeout.connect(self._fit)
        self._show("neutral", "Terminal")

    # --- running ---
    def begin(self) -> None:
        """The person pressed Run: ask first where there is something to say about the command."""
        if self.running():
            return
        if not self.notices:
            self.run()
            return
        self._drop_pane()
        self.state = "asking"
        self.warning.show()
        self._show("warning", "Read this before it runs")
        self.cancel_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def run(self) -> None:
        if self.running():
            return
        self.warning.hide()
        self._drop_pane()
        self.pane = JobPane(self.store, self.command, session_factory=self._factory, parent=self)
        self.pane.done.connect(self._done)
        self.pane.leave.connect(self.leave)
        self.pane.view.zoom_changed.connect(lambda _zoom: self._settle.start())
        self.pane.view.grid_resized.connect(lambda _cols, _rows: self.state == "ended" and self._settle.start())
        self.pane.changed.connect(self._settle.start)
        self.place.addWidget(self.pane)
        self.state, self.succeeded, self.how, self._stopping = "running", False, "", False
        self.stop_button.setText("Stop")
        self._show("busy" if self.command else "neutral", "Running" if self.command else "Terminal")
        self._fit()
        self.pane.show()
        self.pane.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def running(self) -> bool:
        return self.state == "running"

    def busy(self) -> str:
        """What closing this would end: the command, or what runs in the shell; "" for a shell that waits."""
        if not self.running() or self.pane is None:
            return ""
        return jobs.title(self.command) if self.command else self.pane.is_busy() or ""

    def stop(self) -> None:
        """Ctrl+C; a program that goes on after it is ended with its terminal at the second press."""
        if not self.running() or self.pane is None:
            return
        if self._stopping:
            self.pane.hang_up()
            return
        self._stopping = True
        self.stop_button.setText("End it now")
        self.pane.interrupt()

    def _done(self, status: int, number: int) -> None:
        failed = self.pane is not None and self.pane.launch is None
        self.state = "ended"
        self.succeeded = status == 0 and not number
        if failed:
            kind, word, self.how = "danger", "Could not be started", "it could not be started"
        elif self.succeeded:
            kind, word, self.how = "success", "Done" if self.command else "Ended", "exit code 0"
        elif self._stopping:
            kind, word, self.how = "neutral", "Stopped", "stopped by the person"
        elif number:
            kind, word = "danger", f"Ended by {signal_name(number)}"
            self.how = f"ended by {signal_name(number)}"
        else:
            kind, word, self.how = "danger", f"Ended with exit code {status}", f"exit code {status}"
        self._show(kind, word)
        self._settle.start()
        self.ended.emit(self)

    def shutdown(self) -> None:
        """The conversation or the window goes: hang up on the program. Nothing is left running."""
        self._settle.stop()
        if self.pane is not None:
            self.pane.shutdown()
        self.state = "ended"

    def _drop_pane(self) -> None:
        pane, self.pane = self.pane, None
        if pane is not None:
            pane.shutdown()
            pane.hide()
            self.place.removeWidget(pane)
            pane.deleteLater()

    def _close(self) -> None:
        self.closed.emit(self)

    # --- its output ---
    def output(self) -> jobs.Output:
        text = self.pane.printed() if self.pane is not None else ""
        return jobs.Output(self.command, text, self.how if self.state == "ended" else "it still runs")

    def _hand_over(self) -> None:
        self.handed.emit(self.output())

    # --- how it looks ---
    def _show(self, kind: str, word: str) -> None:
        self.symbol.set_kind(kind)
        self.word.setText(word)
        shown = self.pane is not None
        self.size_button.setVisible(shown)
        self.ask_button.setVisible(shown)
        self.stop_button.setVisible(self.running() and bool(self.command))
        self.again_button.setVisible(self.state == "ended" and shown)
        self.hint.setVisible(self.running())
        self.setAccessibleName(f"Terminal: {jobs.title(self.command)}. {word}." if self.command else word)

    def _resize(self) -> None:
        self._large = not self._large
        self.size_button.setToolTip("Smaller terminal" if self._large else "Larger terminal")
        self.size_button.setAccessibleName(self.size_button.toolTip())
        self.size_button.set_icon("view-restore-symbolic" if self._large else "view-fullscreen-symbolic")
        self._fit()

    def _fit(self) -> None:
        """As many rows as it needs: a fixed number while a program draws on it, its lines when it has ended."""
        if self.pane is None:
            return
        rows = ROWS_LARGE if self._large else ROWS
        if self.state == "ended":
            rows = max(ROWS_LEAST, min(rows, self.pane.used_lines()))
        height = self.pane.view.size_for(self.pane.view.term.cols, rows).height()
        if self.pane.view.minimumHeight() != height or self.pane.view.maximumHeight() != height:
            self.pane.view.setFixedHeight(height)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._settle.start()                                # the screen's scale is known now
