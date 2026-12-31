"""The sidebar of a document: page thumbnails, the outline, the list of search results, and the list of the
document's highlights and notes."""

from __future__ import annotations


from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QImage, QPainter, QPen, QTransform
from PySide6.QtPdf import QPdfBookmarkModel
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QListView, QStackedWidget, QStyle, QStyledItemDelegate,
                               QTreeView, QVBoxLayout, QWidget)

import boswas_fluent as fluent

from . import annotations
from .document import PdfDocument
from .render import Renderer, Request

TABS = ("thumbnails", "outline", "results", "notes")
THUMB_WIDTH = 132
_LABEL_HEIGHT = 24            # the page number under a thumbnail at the normal text size


def _label_height() -> int:
    """The room for the page number: grows with Accessibility > Text size."""
    return fluent.grown(_LABEL_HEIGHT)
_PADDING = 10
MAX_THUMBNAILS = 300                   # images kept; the list itself has a row for every page


class ThumbnailModel(QAbstractListModel):
    """One row per page. Images are rendered when a row is first painted and kept for the rows around it."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.document: PdfDocument | None = None
        self.renderer: Renderer | None = None
        self.images: dict[int, QImage] = {}
        self.asked: set[int] = set()
        self.stale: set[int] = set()                     # shown, and asked for again: the page looks different now
        self.epoch = 0
        self.current = 0
        self.ratio = 1.0
        self.cell = QSize(THUMB_WIDTH + 2 * _PADDING, 200)

    def set_document(self, document: PdfDocument | None, renderer: Renderer | None, ratio: float) -> None:
        self.beginResetModel()
        if self.renderer is not None:
            try:
                self.renderer.rendered.disconnect(self._rendered)
            except (RuntimeError, TypeError):
                pass
        self.document, self.renderer, self.ratio = document, renderer, ratio
        self.images.clear()
        self.asked.clear()
        self.stale.clear()
        self.epoch += 1
        self.current = 0
        self._measure()
        if renderer is not None:
            renderer.rendered.connect(self._rendered)
        self.endResetModel()

    def _measure(self) -> None:
        """The room of one page: its picture, as high as the first page makes it, and its number under it."""
        if self.document is not None and self.document.sizes:
            width, height = self.document.sizes[0]
            tallest = min(2.0, max(0.5, height / width)) if width else 1.4
            self.cell = QSize(THUMB_WIDTH + 2 * _PADDING, round(THUMB_WIDTH * tallest) + _label_height() + 2 * _PADDING)

    def remeasure(self) -> None:
        """The text size changed: the page number needs another height. The pictures stay as they are."""
        self.layoutAboutToBeChanged.emit()
        self._measure()
        self.layoutChanged.emit()

    def refresh(self, renderer: Renderer | None, pages=None) -> None:
        """``pages`` (None: all) look different now and are rendered by ``renderer``: their pictures stay until
        the new ones are there."""
        if renderer is not self.renderer:
            if self.renderer is not None:
                try:
                    self.renderer.rendered.disconnect(self._rendered)
                except (RuntimeError, TypeError):
                    pass
            self.renderer = renderer
            if renderer is not None:
                renderer.rendered.connect(self._rendered)
        self.epoch += 1
        self.asked.clear()
        changed = sorted(self.images) if pages is None else [page for page in pages if page in self.images]
        self.stale.update(changed)
        for page in changed:
            index = self.index(page)
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.DecorationRole])

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() or self.document is None else self.document.page_count

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self.document is None:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self.document.label(index.row())
        if role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole):
            return f"Page {self.document.label(index.row())}"
        if role == Qt.ItemDataRole.SizeHintRole:
            return self.cell
        return None

    def thumb_size(self, page: int) -> QSize:
        width, height = self.document.sizes[page]
        room = self.cell.height() - _label_height() - 2 * _PADDING
        scale = min(THUMB_WIDTH / width, room / height) if width and height else 1.0
        return QSize(max(1, round(width * scale)), max(1, round(height * scale)))

    def image(self, page: int) -> QImage | None:
        """The thumbnail of ``page`` if it is there; else it is asked for and None is returned."""
        found = self.images.get(page)
        if (found is None or page in self.stale) and self.renderer is not None and page not in self.asked:
            size = self.thumb_size(page)
            self.asked.add(page)
            self.renderer.request(Request("thumb", page, max(1, round(size.width() * self.ratio)),
                                          max(1, round(size.height() * self.ratio)), 0, None, self.epoch),
                                  100 + abs(page - self.current))
        return found

    def _rendered(self, request: Request, image: QImage) -> None:
        if request.kind != "thumb" or self.document is None or not 0 <= request.page < self.document.page_count \
                or request.tag != self.epoch:
            return
        self.asked.discard(request.page)
        if image.isNull():
            return
        self.stale.discard(request.page)
        if len(self.images) >= MAX_THUMBNAILS:
            for page in sorted(self.images, key=lambda number: -abs(number - request.page))[:MAX_THUMBNAILS // 4]:
                del self.images[page]
        self.images[request.page] = image
        index = self.index(request.page)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.DecorationRole])

    def set_current(self, page: int) -> None:
        if page == self.current:
            return
        old, self.current = self.current, page
        for row in (old, page):
            if 0 <= row < self.rowCount():
                index = self.index(row)
                self.dataChanged.emit(index, index, [Qt.ItemDataRole.DecorationRole])


class _ThumbnailDelegate(QStyledItemDelegate):
    def sizeHint(self, _option, index: QModelIndex) -> QSize:
        return index.model().cell

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        model: ThumbnailModel = index.model()
        page = index.row()
        cell = QRect(option.rect)
        painter.save()
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if hovered or page == model.current:
            fluent.paint.rounded_rect(painter, cell.adjusted(2, 2, -2, -2), fluent.theme().radius("control"),
                                      "fill-subtle-hover")
        size = model.thumb_size(page)
        room = cell.height() - _label_height() - 2 * _PADDING
        target = QRectF(cell.left() + (cell.width() - size.width()) // 2,
                        cell.top() + _PADDING + (room - size.height()) // 2, size.width(), size.height())
        # The page as a small card: paper, the picture of the page as its brush (smooth round corners, which a
        # clip would not give), a hairline; the current page has a ring in the accent colour around it.
        radius = min(float(fluent.theme().radius("control")), target.width() / 8, target.height() / 8)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fluent.qcolor("white"))
        painter.drawRoundedRect(target, radius, radius)
        image = model.image(page)
        if image is not None and not image.isNull():
            brush = QBrush(image)
            brush.setTransform(QTransform(target.width() / image.width(), 0, 0, target.height() / image.height(),
                                          target.left(), target.top()))
            painter.setBrush(brush)
            painter.drawRoundedRect(target, radius, radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if page == model.current:
            painter.setPen(QPen(fluent.qcolor("accent-text"), 2))
            painter.drawRoundedRect(target.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)
        else:
            painter.setPen(QPen(fluent.qcolor("stroke-surface"), 1))
            painter.drawRoundedRect(target.adjusted(-0.5, -0.5, 0.5, 0.5), radius + 0.5, radius + 0.5)
        label = QRect(cell.left(), cell.bottom() - _label_height() - _PADDING // 2, cell.width(), _label_height())
        fluent.paint.elided(painter, label, str(index.data() or ""), fluent.font("caption"),
                            "text" if page == model.current else "text-secondary", Qt.AlignmentFlag.AlignCenter)
        painter.restore()


class ResultsModel(QAbstractListModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.hits: list = []
        self.labels = lambda page: str(page + 1)

    def set_hits(self, hits: list) -> None:
        self.beginResetModel()
        self.hits = hits
        self.endResetModel()

    def append(self, hits: list) -> None:
        if not hits:
            return
        self.beginInsertRows(QModelIndex(), len(self.hits), len(self.hits) + len(hits) - 1)
        self.hits.extend(hits)
        self.endInsertRows()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.hits)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.hits):
            return None
        hit = self.hits[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            # The match has to be in sight in a narrow list: only a few words lead up to it.
            before = hit.before if len(hit.before) <= 14 else "…" + hit.before[-13:].lstrip()
            return f"{self.labels(hit.page)}:  {before}{hit.text}{hit.after}"
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"Page {self.labels(hit.page)}\n{hit.line()}"
        return None


NOTE_ROLE = Qt.ItemDataRole.UserRole + 1       # the key of the highlight or note of a row


class NotesModel(QAbstractListModel):
    """The highlights, notes and other annotations of a document, one row each, in reading order.

    A row says the page, what it is with its colour in a word (so that the colour is never the only thing that
    tells two rows apart), the text that is highlighted, the note, and who wrote it when, if the file says so.
    ``quote`` gives the text under a highlight; it is asked only for the rows that are looked at.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.items: list = []
        self.labels = lambda page: str(page + 1)
        self.quote = lambda item: ""
        self.palette: tuple = ()                # the marker pens: (name, colour)

    def set_items(self, items: list) -> None:
        self.beginResetModel()
        self.items = list(items)
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.items)

    def row_of(self, key: int) -> int:
        return next((row for row, item in enumerate(self.items) if item.key == key), -1)

    def lines(self, item) -> list[tuple[str, str]]:
        """What a row shows, as (part, text): ``head`` always; ``quote`` for a highlight; ``note`` and ``by``
        when there is something to say."""
        lines = [("head", f"Page {self.labels(item.page)} · {item.title(self.palette)}")]
        if item.kind == annotations.HIGHLIGHT:
            quote = self.quote(item)
            lines.append(("quote", f"“{quote}”" if quote else "No text under it"))
        if item.text:
            lines.append(("note", " ".join(item.text.split())))
        by = ", ".join(part for part in (item.author, item.modified) if part)
        if by:
            lines.append(("by", by))
        return lines

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.items):
            return None
        item = self.items[index.row()]
        if role == NOTE_ROLE:
            return item.key
        if role == Qt.ItemDataRole.DisplayRole:
            return "\n".join(text for _part, text in self.lines(item))
        if role == Qt.ItemDataRole.ToolTipRole:
            lines = [text for _part, text in self.lines(item)]
            if item.text:
                lines[2 if item.kind == annotations.HIGHLIGHT else 1] = item.text[:600]
            return "\n".join(lines)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            # For a screen reader the note itself comes first: it is what the row is about.
            parts = dict(self.lines(item))
            said = [parts.get("note", ""), f"Page {self.labels(item.page)}, {item.title(self.palette).lower()}",
                    parts.get("quote", ""), parts.get("by", "")]
            if not item.editable:
                said.append("Cannot be changed here")
            return ". ".join(part.rstrip(" .") for part in said if part) + "."
        return None


class _NoteDelegate(QStyledItemDelegate):
    """A row of the notes list: a small line with page and kind, the highlighted text, the note, who and when."""

    _MARGIN, _SWATCH = 10, 10

    @staticmethod
    def _fonts() -> dict:
        return {"head": fluent.font("caption"), "quote": fluent.font("body"), "note": fluent.font("body-strong"),
                "by": fluent.font("caption")}

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        model: NotesModel = index.model()
        fonts = self._fonts()
        height = sum(QFontMetrics(fonts[part]).height() + 2 for part, _text in model.lines(model.items[index.row()]))
        return QSize(120, height + 2 * self._MARGIN)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        model: NotesModel = index.model()
        item = model.items[index.row()]
        cell = QRectF(option.rect).adjusted(2, 2, -2, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        if selected:
            fluent.paint.rounded_rect(painter, cell, fluent.theme().radius("control"), "accent-soft")
        if hovered:
            fluent.paint.rounded_rect(painter, cell, fluent.theme().radius("control"), "fill-subtle-hover")
        if selected:
            fluent.paint.rounded_rect(painter, QRectF(cell.left(), cell.center().y() - 8, 3, 16), 1.5, "accent-text")
        fonts = self._fonts()
        left = cell.left() + self._MARGIN
        top = cell.top() + self._MARGIN - 2
        for part, text in model.lines(item):
            height = QFontMetrics(fonts[part]).height() + 2
            x = left
            if part == "head" and item.colour is not None:
                # The colour as a dot beside its name.
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(fluent.qcolor("stroke-strong"), 1))
                painter.setBrush(QColor.fromRgbF(*item.colour))
                painter.drawEllipse(QRectF(x, top + (height - self._SWATCH) / 2, self._SWATCH, self._SWATCH))
                x += self._SWATCH + 6
            fluent.paint.elided(painter, QRectF(x, top, cell.right() - self._MARGIN / 2 - x, height), text,
                                fonts[part], "text" if part in ("quote", "note") else "text-secondary")
            top += height
        painter.restore()


class _NotesList(QListView):
    """The list of highlights and notes. Enter goes to the row (the view's own ``activated``); F2 opens its
    note and Delete removes it."""

    open_pressed = Signal()
    remove_pressed = Signal()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F2:
            self.open_pressed.emit()
        elif event.key() == Qt.Key.Key_Delete:
            self.remove_pressed.emit()
        else:
            super().keyPressEvent(event)


class Sidebar(QWidget):
    page_requested = Signal(int, float)        # page, points from the top of it
    result_requested = Signal(int)             # index of a search hit
    note_requested = Signal(int)               # the key of a highlight or note to go to
    note_opened = Signal(int)                  # ... whose note is to be read or changed
    note_removed = Signal(int)                 # ... that is to be removed
    tab_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(200)
        self._expanded: list[tuple] = []
        self.pivot = fluent.Pivot()
        self.pivot.add_item("thumbnails", "Pages")
        self.pivot.add_item("outline", "Outline")
        self.pivot.add_item("results", "Results")
        self.pivot.add_item("notes", "Notes")
        self._hold_tabs()
        self.thumbnails = QListView()
        self.thumbnail_model = ThumbnailModel(self)
        self.thumbnails.setModel(self.thumbnail_model)
        self.thumbnails.setItemDelegate(_ThumbnailDelegate(self.thumbnails))
        self.thumbnails.setUniformItemSizes(True)              # only the rows on screen are laid out and painted
        self.thumbnails.setViewMode(QListView.ViewMode.ListMode)
        self.thumbnails.setFrameShape(QFrame.Shape.NoFrame)
        self.thumbnails.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.thumbnails.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.thumbnails.verticalScrollBar().setSingleStep(40)
        self.thumbnails.setMouseTracking(True)
        self.thumbnails.setAccessibleName("Page thumbnails")
        self.thumbnails.clicked.connect(lambda index: self.page_requested.emit(index.row(), 0.0))
        self.thumbnails.activated.connect(lambda index: self.page_requested.emit(index.row(), 0.0))

        self.outline = QTreeView()
        self.outline.setHeaderHidden(True)
        self.outline.setFrameShape(QFrame.Shape.NoFrame)
        self.outline.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.outline.setAccessibleName("Outline")
        self.outline.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.outline.clicked.connect(self._outline_clicked)
        self.outline.activated.connect(self._outline_clicked)
        self.no_outline = fluent.Label("This document has no outline.", "body", tone="secondary", wrap=True)
        self.no_outline.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.no_outline.setContentsMargins(12, 24, 12, 0)
        self.outline_stack = QStackedWidget()
        self.outline_stack.addWidget(self.outline)
        self.outline_stack.addWidget(self.no_outline)

        self.results = QListView()
        self.results_model = ResultsModel(self)
        self.results.setModel(self.results_model)
        self.results.setFrameShape(QFrame.Shape.NoFrame)
        self.results.setUniformItemSizes(True)
        self.results.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setAccessibleName("Search results")
        self.results.clicked.connect(lambda index: self.result_requested.emit(index.row()))
        self.results.activated.connect(lambda index: self.result_requested.emit(index.row()))
        self.no_results = fluent.Label("Search the document with Ctrl+F; every match is listed here.", "body",
                                       tone="secondary", wrap=True)
        self.no_results.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.no_results.setContentsMargins(12, 24, 12, 0)
        self.results_stack = QStackedWidget()
        self.results_stack.addWidget(self.results)
        self.results_stack.addWidget(self.no_results)
        self.results_stack.setCurrentWidget(self.no_results)

        self.notes = _NotesList()
        self.notes_model = NotesModel(self)
        self.notes.setModel(self.notes_model)
        self.notes.setItemDelegate(_NoteDelegate(self.notes))
        self.notes.setFrameShape(QFrame.Shape.NoFrame)
        self.notes.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.notes.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.notes.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.notes.setMouseTracking(True)
        self.notes.setAccessibleName("Highlights and notes")
        self.notes.setAccessibleDescription("Enter goes to one, F2 opens its note, Delete removes it.")
        # A row is cut where the pane is narrow. Its whole text is in its tool tip, and "Open note" shows a
        # whole note, of any length.
        self.notes.setProperty("fluentElides", True)
        self.notes.clicked.connect(self._note_chosen)
        self.notes.activated.connect(self._note_chosen)
        self.notes.selectionModel().currentChanged.connect(lambda _now, _before: self._sync_notes())
        self.notes.open_pressed.connect(lambda: self._emit_for_current(self.note_opened))
        self.notes.remove_pressed.connect(lambda: self._emit_for_current(self.note_removed))
        self.open_note = fluent.Button("Open note")
        self.open_note.setToolTip("Read the note, and change it where it can be changed (F2)")
        self.remove_note = fluent.Button("Remove")
        self.remove_note.setToolTip("Remove the highlight or note (Delete)")
        self.open_note.clicked.connect(lambda: self._emit_for_current(self.note_opened))
        self.remove_note.clicked.connect(lambda: self._emit_for_current(self.note_removed))
        # One above the other: side by side the two do not fit the pane at large text.
        self.notes_buttons = QWidget()
        buttons = QVBoxLayout(self.notes_buttons)
        buttons.setContentsMargins(4, 6, 8, 8)
        buttons.setSpacing(6)
        buttons.addWidget(self.open_note)
        buttons.addWidget(self.remove_note)
        self.notes_state = fluent.Label("", "caption", tone="secondary", wrap=True)
        self.notes_state.setContentsMargins(12, 4, 12, 4)
        self.notes_state.hide()
        self.no_notes = fluent.Label("", "body", tone="secondary", wrap=True)
        self.no_notes.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.no_notes.setContentsMargins(12, 24, 12, 0)
        self.notes_stack = QStackedWidget()
        self.notes_stack.addWidget(self.notes)
        self.notes_stack.addWidget(self.no_notes)
        self.notes_page = QWidget()
        notes_layout = QVBoxLayout(self.notes_page)
        notes_layout.setContentsMargins(0, 0, 0, 0)
        notes_layout.setSpacing(0)
        notes_layout.addWidget(self.notes_state)
        notes_layout.addWidget(self.notes_stack, 1)
        notes_layout.addWidget(self.notes_buttons)
        self.set_notes([], "")

        self.stack = QStackedWidget()
        for widget in (self.thumbnails, self.outline_stack, self.results_stack, self.notes_page):
            self.stack.addWidget(widget)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.pivot)
        layout.addWidget(self.stack, 1)
        self.pivot.current_changed.connect(self._tab)

    def _tab(self, key: str) -> None:
        self.stack.setCurrentIndex(TABS.index(key))
        self.tab_changed.emit(key)

    def _hold_tabs(self) -> None:
        # The pane is at least as wide as its row of tabs: four words, which grow with the text size. Narrower,
        # the words would be drawn over each other.
        self.setMinimumWidth(max(200, self.pivot.sizeHint().width() + 8))

    def fluent_text_size_changed(self) -> None:
        """The text size changed while the pane is open: its row of tabs needs another width, and the page
        number under a thumbnail another height."""
        self._hold_tabs()
        self.thumbnail_model.remeasure()

    def show_tab(self, key: str) -> None:
        if key in TABS:
            self.pivot.set_current(key)

    def set_document(self, document: PdfDocument | None, renderer: Renderer | None) -> None:
        self.thumbnail_model.set_document(document, renderer, self.devicePixelRatioF())
        self.results_model.labels = document.label if document is not None else (lambda page: str(page + 1))
        self.notes_model.labels = self.results_model.labels
        self.set_results([], "")
        self._expanded = []
        if document is not None:
            self.outline.setModel(document.bookmarks())
            self.outline_stack.setCurrentWidget(self.outline if document.has_outline() else self.no_outline)
            self.outline.expandToDepth(0)
        else:
            self.outline.setModel(None)
            self.outline_stack.setCurrentWidget(self.no_outline)

    def set_current_page(self, page: int) -> None:
        self.thumbnail_model.set_current(page)
        if self.thumbnails.isVisible():
            self.thumbnails.scrollTo(self.thumbnail_model.index(page), QAbstractItemView.ScrollHint.EnsureVisible)

    def _outline_clicked(self, index: QModelIndex) -> None:
        page = index.data(QPdfBookmarkModel.Role.Page.value)
        location = index.data(QPdfBookmarkModel.Role.Location.value)
        if isinstance(page, int) and page >= 0:
            self.page_requested.emit(page, float(location.y()) if location is not None else 0.0)

    def set_results(self, hits: list, query: str, searching: bool = False) -> None:
        self.results_model.set_hits(list(hits))
        self._results_state(query, searching)

    def add_results(self, hits: list, query: str, searching: bool) -> None:
        self.results_model.append(hits)
        self._results_state(query, searching)

    def _results_state(self, query: str, searching: bool) -> None:
        if self.results_model.hits:
            self.results_stack.setCurrentWidget(self.results)
            return
        if not query:
            self.no_results.setText("Search the document with Ctrl+F; every match is listed here.")
        elif searching:
            self.no_results.setText("Searching…")
        else:
            self.no_results.setText(f"Nothing found for “{query}”.")
        self.results_stack.setCurrentWidget(self.no_results)

    def select_result(self, row: int) -> None:
        if 0 <= row < self.results_model.rowCount():
            index = self.results_model.index(row)
            self.results.setCurrentIndex(index)
            self.results.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)

    # --- pictures and outline after the pages changed their look ---
    def refresh(self, renderer: Renderer | None, pages=None) -> None:
        """The document is shown with other annotations: new thumbnails of ``pages``, and the outline open as
        far as it was (Qt PDF builds its model again whenever the document is opened)."""
        self.thumbnail_model.refresh(renderer, pages)
        model = self.outline.model()
        if model is not None and self._expanded:
            for path in self._expanded:
                index = QModelIndex()
                for row in path:
                    index = model.index(row, 0, index)
                    if not index.isValid():
                        break
                else:
                    self.outline.setExpanded(index, True)
        self._expanded = []

    def remember_outline(self) -> None:
        """Note which entries of the outline are open, before the document is opened again (``refresh``)."""
        self._expanded = []
        model = self.outline.model()
        if model is None:
            return
        waiting = [((row,), model.index(row, 0)) for row in range(min(model.rowCount(QModelIndex()), 500))]
        while waiting and len(self._expanded) < 500:
            path, index = waiting.pop()
            if self.outline.isExpanded(index):
                self._expanded.append(path)
                waiting.extend(((*path, row), model.index(row, 0, index))
                               for row in range(min(model.rowCount(index), 500)))
        self._expanded.sort()

    # --- highlights and notes ---
    def set_notes(self, items: list, state: str, empty: str = "") -> None:
        """Show ``items`` in the Notes list, keeping the row that is selected. ``state`` is said above the list
        (why nothing can be changed, for example), ``empty`` in place of a list without rows."""
        current = self.current_note()
        self.notes_model.set_items(items)
        self.notes_state.setText(state)
        self.notes_state.setVisible(bool(state) and bool(items))
        self.no_notes.setText(empty or state)
        self.notes_stack.setCurrentWidget(self.notes if items else self.no_notes)
        self.select_note(current)
        self._sync_notes()

    def current_note(self) -> int:
        """The key of the row that is selected, or -1."""
        index = self.notes.currentIndex()
        key = index.data(NOTE_ROLE) if index.isValid() else None
        return key if isinstance(key, int) else -1

    def select_note(self, key: int) -> None:
        row = self.notes_model.row_of(key)
        if row < 0:
            self.notes.setCurrentIndex(QModelIndex())
            self.notes.clearSelection()
        elif row != self.notes.currentIndex().row():
            index = self.notes_model.index(row)
            self.notes.setCurrentIndex(index)
            self.notes.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)
        self._sync_notes()

    def _sync_notes(self) -> None:
        key = self.current_note()
        item = next((item for item in self.notes_model.items if item.key == key), None)
        self.open_note.setEnabled(item is not None)
        self.remove_note.setEnabled(item is not None and item.editable)
        self.notes_buttons.setVisible(bool(self.notes_model.items))

    def _note_chosen(self, index: QModelIndex) -> None:
        key = index.data(NOTE_ROLE)
        if isinstance(key, int):
            self.note_requested.emit(key)

    def _emit_for_current(self, signal) -> None:
        key = self.current_note()
        if key >= 0:
            signal.emit(key)
