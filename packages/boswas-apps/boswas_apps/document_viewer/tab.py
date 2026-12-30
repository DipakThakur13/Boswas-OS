"""One open document: its page view and sidebar, the find bar, and the states around loading.

A tab is in one of four states: asking for the password, showing an error,
showing the document, or (briefly) nothing. Search runs on a thread of its
own over the text of the pages; results arrive page by page, so the first
hit shows at once in a long document and typing never waits.

Highlights and notes (``annotations``): once the document is shown, its
file is read a second time, on a thread and within limits, for the
annotations it holds. Until that is done, and when it fails, the document
is read as before and nothing can be added. Every change (add, change a
note, remove, undo, redo) makes the bytes of the file with the change
after them, and the document is shown from those bytes, so what is on the
screen is what a save writes. Nothing is written by the tab itself.
"""

from __future__ import annotations

import os
import threading

from PySide6.QtCore import QFileSystemWatcher, QObject, QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget

import boswas_fluent as fluent

from . import annotations, textsearch
from .document import NEEDS_PASSWORD, READY, WRONG_PASSWORD, PdfDocument
from .render import Renderer
from .sidebar import Sidebar
from .view import PdfView

_SEARCH_DELAY_MS = 220
_BATCH_PAGES = 16
SIDE_PANE = 250               # the width the side pane starts with (its row of tabs may need more)


class _Searcher(QObject):
    """Finds a pattern in the pages of a document on a thread; hits are delivered in page order."""

    found = Signal(int, list, int)          # generation, hits, pages done
    finished = Signal(int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.generation = 0
        self._thread: threading.Thread | None = None

    def start(self, document: PdfDocument, pattern) -> int:
        self.generation += 1
        generation = self.generation
        self._thread = threading.Thread(target=self._run, args=(document, pattern, generation),
                                        name="pdf-search", daemon=True)
        self._thread.start()
        return generation

    def cancel(self) -> None:
        self.generation += 1

    def wait(self, timeout: float = 5.0) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)

    def _run(self, document: PdfDocument, pattern, generation: int) -> None:
        batch: list = []
        try:
            for page in range(document.page_count):
                if generation != self.generation:
                    return
                batch.extend(textsearch.find_in_page(pattern, document.text(page), page))
                if (page + 1) % _BATCH_PAGES == 0:
                    self.found.emit(generation, batch, page + 1)
                    batch = []
            if generation == self.generation:
                self.found.emit(generation, batch, document.page_count)
                self.finished.emit(generation)
        except RuntimeError:                # the tab was closed under the thread
            return


class _NotesReader(QObject):
    """Reads the annotations of a file on a thread; ``finished`` arrives on the GUI thread."""

    finished = Signal(int, object)          # generation; an annotations.Source or an annotations.Problem

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.generation = 0

    def start(self, path: str, password: str, pages: int) -> int:
        self.generation += 1
        threading.Thread(target=self._run, args=(path, password, pages, self.generation), name="pdf-notes-wait",
                         daemon=True).start()
        return self.generation

    def cancel(self) -> None:
        """What is being read is not wanted any more (its result is dropped when it comes)."""
        self.generation += 1

    def _run(self, path: str, password: str, pages: int, generation: int) -> None:
        try:
            # The time limit is kept twice: by the reading itself, and by ``bounded``, which stops it a little
            # later if it does not stop by itself.
            seconds = annotations.READ_SECONDS
            result = annotations.bounded(annotations.read_file, seconds * 1.1 + 0.2, path, password, pages, seconds)
        except annotations.Problem as problem:
            result = problem
        try:
            self.finished.emit(generation, result)
        except RuntimeError:                # the tab was closed meanwhile
            return


class FindBar(QWidget):
    query_changed = Signal()
    next_requested = Signal()
    previous_requested = Signal()
    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.box = fluent.SearchBox(placeholder="Find in document")
        self.box.setFixedWidth(280)
        self.case = QToolButton()
        self.case.setText("Aa")
        self.case.setCheckable(True)
        self.case.setToolTip("Match upper and lower case")
        self.case.setAccessibleName("Match case")
        self.words = QToolButton()
        self.words.setText("“ab”")
        self.words.setCheckable(True)
        self.words.setToolTip("Whole words only")
        self.words.setAccessibleName("Whole words")
        self.previous = fluent.IconButton("go-up", "Previous match (Shift+F3)")
        self.next = fluent.IconButton("go-down", "Next match (F3)")
        self.count = fluent.Label("", "caption", tone="secondary")
        self.count.setMinimumWidth(96)
        self.notice = fluent.Label("", "caption", tone="secondary")
        self.close_button = fluent.IconButton(fluent.glyph_icon("close"), "Close the find bar (Esc)", icon_size=12)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(6)
        for widget in (self.box, self.case, self.words, self.previous, self.next, self.count, self.notice):
            row.addWidget(widget)
        row.addStretch(1)
        row.addWidget(self.close_button)
        self.box.textChanged.connect(lambda _text: self.query_changed.emit())
        self.case.toggled.connect(lambda _on: self.query_changed.emit())
        self.words.toggled.connect(lambda _on: self.query_changed.emit())
        self.box.query_submitted.connect(lambda _text: self.next_requested.emit())
        self.next.clicked.connect(self.next_requested)
        self.previous.clicked.connect(self.previous_requested)
        self.close_button.clicked.connect(self.closed)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.closed.emit()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.previous_requested.emit()
            return
        super().keyPressEvent(event)


class DocumentTab(QWidget):
    changed = Signal()                       # title, state or anything the command bar shows
    status = Signal(str)                     # text for the status line (a link under the pointer)
    web_link = Signal(str)
    changed_on_disk = Signal()
    context_requested = Signal(QPoint)
    problem = Signal(str)                    # something with highlights and notes did not work: text to show

    def __init__(self, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = os.path.abspath(path)
        self.document = PdfDocument(self.path, self)
        self.renderer: Renderer | None = None
        self.state = ""
        self.hits: list = []
        self._hits_by_page: dict[int, list[int]] = {}
        self._rects: dict[int, list] = {}
        self.current_hit = -1
        self.searching = False
        self._pending_first = False
        self._query = ""
        self._searcher = _Searcher(self)
        self._searcher.found.connect(self._found)
        self._searcher.finished.connect(self._search_finished)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(_SEARCH_DELAY_MS)
        self._search_timer.timeout.connect(self._start_search)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._file_event)
        self._watcher.directoryChanged.connect(self._file_event)
        self._disk_timer = QTimer(self)
        self._disk_timer.setSingleShot(True)
        self._disk_timer.setInterval(600)
        self._disk_timer.timeout.connect(self._check_disk)
        self._signature: tuple | None = None
        self._opened: tuple | None = None                # the file as it was when it was opened or saved from here
        # Highlights and notes: None until the file has been read for them, and when it could not be.
        self.notes: annotations.Changes | None = None
        self.notes_reading = False
        self.notes_text = ""                             # why nothing can be added here; empty: it can
        self.current_note = -1                           # the key of the highlight or note that is selected
        self.author = ""                                 # the person's name for new ones, if they agreed to it
        self.palette: tuple = ()                         # the marker pens as (name, colour), for the list
        self.save_confirmed = False                      # the person said once that this file may be written
        self._quotes: dict[int, str] = {}
        self._reader = _NotesReader(self)
        self._reader.finished.connect(self._notes_read)

        self.view = PdfView()
        self.sidebar = Sidebar()
        self.find_bar = FindBar()
        self.find_bar.hide()
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.view)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([SIDE_PANE, 900])
        self._pane_moved = False                 # whether the person has given the side pane a width
        self.splitter.splitterMoved.connect(self._pane_was_moved)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self.find_bar)
        content_layout.addWidget(self.splitter, 1)

        self.password_box = fluent.PasswordBox(placeholder="Password")
        self.password_box.setFixedWidth(280)
        self.unlock_button = fluent.Button("Open", accent=True)
        self.password_title = fluent.Label("This document is protected", "subtitle")
        self.password_text = fluent.Label("Enter its password to open it.", "body", tone="secondary")
        self.password_error = fluent.Label("", "caption", tone="danger")
        self.fluent_text_size_changed()
        password_page = QWidget()
        password_layout = QVBoxLayout(password_page)
        password_layout.setSpacing(12)
        password_layout.addStretch(2)
        icon = fluent.IconWidget(fluent.icon("system-lock-screen", "dialog-password"), 40)
        for widget in (icon, self.password_title, self.password_text, self.password_box, self.password_error,
                       self.unlock_button):
            password_layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
        password_layout.addStretch(3)
        self.unlock_button.clicked.connect(self._unlock)
        self.password_box.returnPressed.connect(self._unlock)

        self.error_page = fluent.EmptyState("This document cannot be opened", "", "dialog-error", "Try again")
        self.error_page.action_triggered.connect(self.reload)

        self.stack = QStackedWidget()
        for page in (content, password_page, self.error_page):
            self.stack.addWidget(page)
        self._content, self._password_page = content, password_page
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)

        self.view.link_hovered.connect(self.status)
        self.view.web_link_clicked.connect(self.web_link)
        self.view.page_changed.connect(self.sidebar.set_current_page)
        self.view.page_changed.connect(lambda _page: self.changed.emit())
        self.view.zoom_changed.connect(lambda _zoom, _mode: self.changed.emit())
        self.view.selection_changed.connect(self.changed)
        self.view.jumped.connect(self.changed)
        self.view.context_requested.connect(self.context_requested)
        self.view.mark_at = self._note_at
        self.view.mark_clicked.connect(self.select_note)
        self.view.mark_hovered.connect(self._note_hovered)
        self.sidebar.notes_model.quote = self.quote
        self.sidebar.note_requested.connect(lambda key: self.select_note(key, show=True))
        self.sidebar.page_requested.connect(self._sidebar_page)
        self.sidebar.result_requested.connect(self.go_to_hit)
        self.find_bar.query_changed.connect(self._query_edited)
        self.find_bar.next_requested.connect(self.find_next)
        self.find_bar.previous_requested.connect(self.find_previous)
        self.find_bar.closed.connect(self.close_find)

    # --- loading ---
    def title(self) -> str:
        return os.path.basename(self.path)

    def is_ready(self) -> bool:
        return self.state == READY

    def load(self, password: str | None = None, view_state: dict | None = None) -> str:
        """Open the file and show it, the password page or the error page; returns the state."""
        self._stop_work()
        self.state = self.document.load(password)
        if self.state == READY:
            self.renderer = Renderer(self.document.qt, self)
            self.view.set_document(self.document, self.renderer)
            self.sidebar.set_document(self.document, self.renderer)
            if view_state:
                self.view.restore_view(view_state)
            self.stack.setCurrentWidget(self._content)
            self.view.setFocus()
        elif self.state in (NEEDS_PASSWORD, WRONG_PASSWORD):
            self.password_error.setText("That password is not correct. Try again." if self.state == WRONG_PASSWORD
                                        else "")
            self.password_box.clear()
            self.stack.setCurrentWidget(self._password_page)
            self.password_box.setFocus()
        else:
            self.error_page.set_title(f"“{self.title()}” cannot be opened")
            self.error_page.set_text(self.document.error_text)
            self.stack.setCurrentWidget(self.error_page)
        self._watch()
        self._read_notes()
        self.changed.emit()
        return self.state

    def _unlock(self) -> None:
        password = self.password_box.password()
        if password:
            self.load(password)

    def reload(self) -> None:
        """Read the file again and show the same place in it."""
        state = self.view.view_state() if self.is_ready() else None
        password = self.document.password or None
        query = self._query
        self.load(password, state)
        if query and self.is_ready():
            self._start_search()

    def _stop_work(self) -> None:
        self._reader.cancel()
        self._searcher.cancel()
        self._searcher.wait()
        self._clear_hits()
        self.view.set_document(None, None)
        self.sidebar.set_document(None, None)
        if self.renderer is not None:
            self.renderer.stop()
            self.renderer.deleteLater()
            self.renderer = None

    def shutdown(self) -> None:
        """Stop the threads and close the file (the tab is being closed)."""
        self._search_timer.stop()
        self._disk_timer.stop()
        self._stop_work()
        self.document.close()

    # --- the file on disk ---
    def _stat(self) -> tuple | None:
        try:
            info = os.stat(self.path)
        except OSError:
            return None
        return info.st_mtime_ns, info.st_size, info.st_ino

    def _watch(self) -> None:
        self._signature = self._opened = self._stat()
        watched = self._watcher.files() + self._watcher.directories()
        if watched:
            self._watcher.removePaths(watched)
        paths = [path for path in (self.path, os.path.dirname(self.path)) if os.path.exists(path)]
        if paths:
            self._watcher.addPaths(paths)

    def _file_event(self, _path: str) -> None:
        self._disk_timer.start()                   # programs write in several steps: wait until it is quiet

    def _check_disk(self) -> None:
        signature = self._stat()
        if signature is not None and signature != self._signature:
            self._signature = signature
            if self.path not in self._watcher.files():
                self._watcher.addPath(self.path)       # a replaced file is a new file to watch
            self.changed_on_disk.emit()

    def own_write(self) -> None:
        """The file was just written by this window: it is the file this tab shows, not a change by another
        program."""
        self._watch()

    def changed_since_read(self) -> bool:
        """Whether the file on disk is not the one that was opened (or last saved from here) any more."""
        return self._stat() != self._opened

    # --- sidebar ---
    def _sidebar_page(self, page: int, y: float) -> None:
        self.view.go_to_page(page, y or None, record=True)
        self.changed.emit()

    # --- highlights and notes ---
    def _read_notes(self) -> None:
        self.notes, self.current_note, self.notes_text, self.save_confirmed = None, -1, "", False
        self._quotes.clear()
        self.notes_reading = False
        if self.state != READY:
            self._show_notes()
            return
        if not annotations.AVAILABLE:
            self.notes_text = annotations.MISSING
        else:
            self.notes_reading = True
            self._reader.start(self.path, self.document.password, self.document.page_count)
        self._show_notes()

    def _notes_read(self, generation: int, result: object) -> None:
        if generation != self._reader.generation or self.state != READY:
            return
        self.notes_reading = False
        if isinstance(result, annotations.Problem):
            self.notes_text = str(result)
        elif self.changed_since_read():
            self.notes_text = "The file changed while it was read. Reload it to add highlights and notes."
        else:
            result.match_sizes(self.document.sizes)
            self.notes = annotations.Changes(result)
            self.notes_text = result.refusal
        self._show_notes()
        self.changed.emit()

    def _show_notes(self) -> None:
        """Bring the Notes list of the sidebar in line with what the tab knows."""
        self.sidebar.notes_model.palette = self.palette
        if self.notes is None:
            self.sidebar.set_notes([], "", "Reading the document’s highlights and notes…" if self.notes_reading
                                   else self.notes_text or "Open a document to see its highlights and notes.")
            return
        state = self.notes_text
        if self.notes.source.truncated and not state:
            state = f"Only the first {annotations.MAX_LISTED:,} are listed."
        self.sidebar.set_notes(self.notes.items, state, state or
                               "No highlights or notes yet. Select text and choose Highlight, or choose Add note.")
        self.sidebar.select_note(self.current_note)

    def can_annotate(self, page: int | None = None) -> bool:
        """Whether highlights and notes can be added to the document (on ``page``, if one is given)."""
        if self.notes is None or self.notes.source.refusal:
            return False
        return page is None or self.notes.source.can_annotate(page)

    def is_changed(self) -> bool:
        """Whether the document holds highlights or notes that are not in its file."""
        return self.notes is not None and self.notes.changed

    def note(self, key: int | None = None):
        """The highlight or note with ``key`` (by default: the selected one), or None."""
        if self.notes is None:
            return None
        return self.notes.get(self.current_note if key is None else key)

    def _note_at(self, page: int, x: float, y: float):
        return self.notes.at(page, x, y, 2.0 / max(self.view.zoom, 0.1)) if self.notes is not None else None

    def describe(self, item) -> str:
        """One line about a highlight or note: what it is and what it says."""
        text = " ".join(item.text.split())
        return f"{item.title(self.palette)}: {text}" if text else item.title(self.palette)

    def _note_hovered(self, item) -> None:
        self.status.emit(self.describe(item) if item is not None else "")

    def quote(self, item) -> str:
        """The text of the page under a highlight, on one line (kept once it has been looked up)."""
        found = self._quotes.get(item.key)
        if found is None:
            found = ""
            if self.state == READY and item.placed:
                pieces = []
                for x, y, width, height in item.rects[:12]:
                    middle = y + height / 2
                    selection = self.document.qt.getSelection(item.page, QPointF(x + 0.5, middle),
                                                              QPointF(x + width - 0.5, middle))
                    if selection.isValid():
                        pieces.append(selection.text())
                found = annotations.clean(" ".join(pieces), 300)
            if len(self._quotes) > 20_000:
                self._quotes.clear()
            self._quotes[item.key] = found
        return found

    def select_note(self, key: int, show: bool = False) -> None:
        """Make the highlight or note with ``key`` the selected one (-1: none); ``show`` scrolls to it."""
        item = self.notes.get(key) if self.notes is not None else None
        self.current_note = item.key if item is not None else -1
        self.view.set_current_mark(item.page, list(item.rects)) if item is not None and item.placed \
            else self.view.set_current_mark(-1, None)
        self.sidebar.select_note(self.current_note)
        if item is not None and show:
            self.view.history.push(self.view.position())
            if item.placed:
                self.view.show_rects(item.page, [item.bounds()])
            else:
                self.view.go_to_page(item.page)
        if item is not None:
            self.status.emit(self.describe(item))
        self.changed.emit()

    def highlight_target(self) -> tuple[int, list, str] | None:
        """What Highlight would mark now: the selected text, or else the search match that is the current one
        (which is how text is chosen from the keyboard). Page, rectangles, the text; None when there is neither."""
        page, rects = self.view.selection()
        if page >= 0 and rects:
            return page, rects, self.view.selected_text()
        hit = self.view.current_hit()
        if hit is not None and 0 <= self.current_hit < len(self.hits):
            return hit[0], list(hit[1]), self.hits[self.current_hit].text
        return None

    def add_highlight(self, colour: tuple, text: str = "") -> bool:
        """Highlight ``highlight_target`` in ``colour`` (red, green, blue from 0 to 1), with ``text`` as its note."""
        target = self.highlight_target()
        if target is None or self.notes is None:
            return False
        page, rects, words = target
        if not self.can_annotate(page):
            self.problem.emit(self.notes_text or f"Page {self.document.label(page)} is laid out in a way that "
                              "Document Viewer cannot write highlights and notes for.")
            return False
        try:
            item = annotations.highlight(self.notes.next_key(), page, rects, colour, text, self.author)
        except ValueError:
            return False
        self.notes.add(item)
        self._quotes[item.key] = annotations.clean(words, 300)
        if not self._changed({page}):
            return False
        self.view.clear_selection()
        self.select_note(item.key)
        return True

    def add_note(self, page: int, x: float, y: float, colour: tuple, text: str) -> bool:
        """Put a note of its own on ``page``, its icon at ``x``, ``y`` (points from the top left of the page)."""
        if self.notes is None or not annotations.clean(text, lines=True):
            return False
        if not self.can_annotate(page):
            self.problem.emit(self.notes_text or f"Page {self.document.label(page)} is laid out in a way that "
                              "Document Viewer cannot write highlights and notes for.")
            return False
        width, height = self.document.sizes[page]
        size = annotations.NOTE_SIZE
        x, y = max(0.0, min(x, width - size)), max(0.0, min(y, height - size))
        # Not exactly on top of one that is there: a second note from the keyboard would hide the first.
        notes = [item.rects[0] for item in self.notes.items
                 if item.page == page and item.kind == annotations.NOTE and item.placed]
        for _ in range(40):
            if not any(abs(rect[0] - x) < 4 and abs(rect[1] - y) < 4 for rect in notes):
                break
            y = y + size + 4 if y + 2 * size + 4 <= height else 0.0
        item = annotations.note(self.notes.next_key(), page, x, y, colour, text, self.author)
        self.notes.add(item)
        if not self._changed({page}):
            return False
        self.select_note(item.key)
        return True

    def set_note_text(self, key: int, text: str) -> bool:
        item = self.note(key)
        if item is None or not self.notes.set_text(key, text):
            return False
        return self._changed({item.page})

    def remove_note(self, key: int) -> bool:
        item = self.note(key)
        if item is None or not self.notes.remove(key):
            return False
        if key == self.current_note:
            self.select_note(-1)
        return self._changed({item.page})

    def undo(self) -> bool:
        return self._step(self.notes.undo, self.notes.redo) if self.notes is not None else False

    def redo(self) -> bool:
        return self._step(self.notes.redo, self.notes.undo) if self.notes is not None else False

    def _step(self, move, back) -> bool:
        before = list(self.notes.items)
        if not move():
            return False
        if self._changed(self.notes.touched(before), undo=False):
            return True
        back()                                           # it could not be shown: the list stays with the pages
        self._show_notes()
        self.changed.emit()
        return False

    def _changed(self, pages: set[int], undo: bool = True) -> bool:
        """Show the document with its highlights and notes as they are now. False when that cannot be done:
        the last change is then taken back (``undo``), the document shown as before, and the reason said."""
        try:
            data = self.notes.data()
            failure = ""
        except annotations.Problem as problem:
            data, failure = None, str(problem)
        if data is not None:
            searching = self.searching
            self._searcher.cancel()
            self._searcher.wait()
            self.sidebar.remember_outline()
            if self.renderer is not None:
                self.renderer.stop()
                self.renderer.deleteLater()
            shown = self.document.show_bytes(data)
            self.renderer = Renderer(self.document.qt, self)
            self.view.refresh(self.renderer, pages if shown else None)
            self.sidebar.refresh(self.renderer, pages if shown else None)
            if searching:
                self._start_search()
            if not shown:
                failure = "Document Viewer could not show the document with this change, so it was not made."
        if failure:
            if undo:
                self.notes.drop_last()
            self._show_notes()
            self.problem.emit(failure)
            self.changed.emit()
            return False
        if self.notes.get(self.current_note) is None:
            self.current_note = -1
        self._show_notes()
        self.select_note(self.current_note)
        return True

    def saved(self, items: list) -> None:
        """The file of this tab now holds ``items``: it was written from here."""
        if self.notes is not None:
            self.notes.mark_saved(items)
        self.own_write()
        self.changed.emit()

    def _pane_was_moved(self, _position: int = 0, _index: int = 0) -> None:
        self._pane_moved = True

    def fluent_text_size_changed(self) -> None:
        """Room for a line under the password box, with or without a message in it: at first, and when the text
        size changes while the window is open. Then the side pane is also as wide as in a window opened now (as
        wide as it starts, or as its row of tabs needs), unless the person has given it a width."""
        self.password_error.setMinimumHeight(self.password_error.fontMetrics().height() + 2)
        if hasattr(self, "splitter") and not self._pane_moved and not self.sidebar.isHidden():
            total = sum(self.splitter.sizes())
            self.splitter.setSizes([SIDE_PANE, max(1, total - SIDE_PANE)])

    # --- search ---
    def open_find(self) -> None:
        if not self.is_ready():
            return
        self.find_bar.show()
        selected = self.view.selected_text().strip()
        if selected and "\n" not in selected and len(selected) <= 200:
            self.find_bar.box.setText(selected)
        self.find_bar.box.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.find_bar.box.selectAll()

    def close_find(self) -> None:
        self.find_bar.hide()
        self._searcher.cancel()
        self._search_timer.stop()
        self._clear_hits()
        self._query = ""
        self.find_bar.count.setText("")
        self.find_bar.notice.setText("")
        self.sidebar.set_results([], "")
        self.view.setFocus()

    def search_for(self, text: str) -> None:
        """Search for ``text`` now (the selection, from the context menu)."""
        if not self.is_ready():
            return
        self.find_bar.show()
        self.find_bar.box.setText(text)
        self._search_timer.stop()
        self._start_search()
        self.sidebar.show_tab("results")

    def _query_edited(self) -> None:
        self._search_timer.start()

    def _clear_hits(self) -> None:
        self.hits = []
        self._hits_by_page = {}
        self._rects = {}
        self.current_hit = -1
        self.searching = False
        self.view.set_hit_source(None)
        self.view.set_current_hit(-1, None)

    def _start_search(self) -> None:
        if not self.is_ready():
            return
        self._searcher.cancel()
        self._clear_hits()
        self._query = self.find_bar.box.query()
        pattern = textsearch.compile_query(self._query, self.find_bar.case.isChecked(), self.find_bar.words.isChecked())
        self.find_bar.notice.setText("")
        if pattern is None:
            self.find_bar.count.setText("")
            self.sidebar.set_results([], "")
            return
        self.searching = True
        self._pending_first = True
        self.find_bar.count.setText("Searching…")
        self.sidebar.set_results([], self._query, searching=True)
        self.view.set_hit_source(self._page_hit_rects)
        self._searcher.start(self.document, pattern)

    def _found(self, generation: int, hits: list, _pages_done: int) -> None:
        if generation != self._searcher.generation:
            return
        base = len(self.hits)
        self.hits.extend(hits)
        for offset, hit in enumerate(hits):
            self._hits_by_page.setdefault(hit.page, []).append(base + offset)
        self.sidebar.add_results(hits, self._query, True)
        if self._pending_first and self.hits and self.hits[-1].page >= self.view.current_page():
            self._pending_first = False
            self._select_hit(textsearch.first_at_or_after(self.hits, self.view.current_page()))
        self._update_count()
        if hits:
            self.view.viewport().update()

    def _search_finished(self, generation: int) -> None:
        if generation != self._searcher.generation:
            return
        self.searching = False
        if self._pending_first and self.hits:
            self._pending_first = False
            self._select_hit(textsearch.first_at_or_after(self.hits, self.view.current_page()))
        self.sidebar.add_results([], self._query, False)
        self._update_count()

    def _update_count(self) -> None:
        if not self.hits:
            self.find_bar.count.setText("Searching…" if self.searching else "No matches")
        elif self.current_hit >= 0:
            more = "+" if self.searching else ""
            self.find_bar.count.setText(f"{self.current_hit + 1:,} of {len(self.hits):,}{more}")
        else:
            self.find_bar.count.setText(f"{len(self.hits):,} matches")

    def _hit_rects(self, index: int) -> list:
        rects = self._rects.get(index)
        if rects is None:
            hit = self.hits[index]
            rects = self.document.rects_at(hit.page, hit.start, hit.length)
            if len(self._rects) > 20_000:
                self._rects.clear()
            self._rects[index] = rects
        return rects

    def _page_hit_rects(self, page: int) -> list:
        return [self._hit_rects(index) for index in self._hits_by_page.get(page, ()) if index != self.current_hit]

    def _select_hit(self, index: int) -> None:
        if not 0 <= index < len(self.hits):
            return
        self.current_hit = index
        hit = self.hits[index]
        rects = self._hit_rects(index)
        self.view.set_current_hit(hit.page, rects)
        self.view.show_rects(hit.page, rects)
        self.sidebar.select_result(index)
        self._update_count()

    def go_to_hit(self, index: int) -> None:
        self.find_bar.notice.setText("")
        self._select_hit(index)

    def find_next(self, forward: bool = True) -> None:
        if not self.is_ready():
            return
        if not self.find_bar.isVisible() or not self.find_bar.box.query():
            self.open_find()
            return
        if self._search_timer.isActive() or self.find_bar.box.query() != self._query:
            self._search_timer.stop()
            self._start_search()
            return
        index, wrapped = textsearch.step(len(self.hits), self.current_hit, forward)
        if index < 0:
            return
        if wrapped and self.searching:
            return                                   # more hits are still coming: do not wrap yet
        self.find_bar.notice.setText(("Continued from the top" if forward else "Continued from the bottom")
                                     if wrapped else "")
        self._select_hit(index)

    def find_previous(self) -> None:
        self.find_next(forward=False)
