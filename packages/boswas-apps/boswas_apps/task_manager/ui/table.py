"""The tables of Task Manager: a tree model that is updated in place, its view, heat-map cells and header.

``TreeModel.set_rows`` takes the rows as they should be now and changes
the model by the difference: rows that are gone are removed, new ones
inserted, moved ones moved (as a layout change that carries selection,
current row and expanded rows along), and ``dataChanged`` is emitted only
for rows whose ``sig`` differs. The model is never reset, so the view
keeps its scroll position and selection from tick to tick. Sorting
happens here too, in Python on the rows' own values, not in a proxy model
that would ask for every cell on every tick.
"""

from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QAbstractItemModel, QEvent, QModelIndex, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QKeySequence, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHeaderView, QStyle, QStyledItemDelegate,
                               QStyleOptionViewItem, QToolTip, QTreeView, QWidget)

import boswas_fluent as fluent
from boswas_fluent import paint

HEAT_ROLE = Qt.ItemDataRole.UserRole + 20
METRIC_ROLE = Qt.ItemDataRole.UserRole + 21
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
_RANGE_THRESHOLD = 24            # more changed cells than this in one update: one dataChanged for everything
HEADER_HEIGHT = 48               # at the normal text size, as ROW_HEIGHT and the widths of the columns:
ROW_HEIGHT = 34                  # header_lines(), row_height() and fluent.scaled() give them at the current one
_ROW_FLAGS = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
_HEADER_FLAGS = Qt.ItemFlag.ItemIsEnabled
_NO_FLAGS = Qt.ItemFlag.NoItemFlags
_LEFT_INT, _RIGHT_INT = int(LEFT), int(RIGHT)
_SELECTED = QStyle.StateFlag.State_Selected.value
_HOVERED = QStyle.StateFlag.State_MouseOver.value
_HEAT_STEPS = 48


QT_COLUMN_WIDTH = 100          # QHeaderView's default section size at the normal text size


def row_height() -> int:
    return fluent.grown(ROW_HEIGHT)


def header_lines() -> tuple[int, int, int]:
    """The heights of a header's figure, of its title and of the header: 20, 18 and HEADER_HEIGHT px, and higher
    with the text."""
    figure, title = fluent.grown(20, "body-strong"), fluent.grown(18, "caption")
    return figure, title, HEADER_HEIGHT + figure - 20 + title - 18


class Column:
    """One column: how a row shows in it and how rows are ordered by it. ``width`` is the width it starts
    with at the normal text size; the view makes it wider in proportion to the text size."""

    def __init__(self, key: str, title: str, text: Callable[["Row"], str],
                 sort: Callable[["Row"], object] | None = None, *, right: bool = False, width: int = 100,
                 heat: Callable[["Row"], float | None] | None = None,
                 icon: Callable[["Row"], QIcon | None] | None = None, descending_first: bool = False,
                 tooltip: bool = False, least: int = 0) -> None:
        self.key, self.title, self.text = key, title, text
        self.sort = sort or (lambda row: text(row).casefold())
        self.right, self.width, self.heat, self.icon = right, width, heat, icon
        self.descending_first = descending_first      # numbers: the first click on the header shows the largest
        self.tooltip = tooltip                        # its cells always show their whole text as a tool tip (the
        #                                               cells of the others only where the column cuts them)
        self.least = least                            # where it takes the spare width: what it keeps at least
        #                                               (0: its heading), before the table scrolls sideways


class Row:
    """A row to show: ``key`` identifies it between updates, ``sig`` changes when what it shows changes."""
    __slots__ = ("key", "data", "sig", "children", "section", "header", "sort_for", "sort_value")

    def __init__(self, key: str, data: object, sig: object, children: list["Row"] | None = None,
                 section: int = 0, header: bool = False) -> None:
        self.key, self.data, self.sig, self.children = key, data, sig, children
        self.section, self.header = section, header
        self.sort_for: object = None          # the column ``sort_value`` was worked out for
        self.sort_value: object = None


class _Node:
    __slots__ = ("id", "row", "parent", "children", "texts", "position")

    def __init__(self, node_id: int, row: Row | None, parent: "_Node | None", columns: int) -> None:
        self.id, self.row, self.parent = node_id, row, parent
        self.children: list[_Node] = []
        self.texts: list[str | None] = [None] * columns
        self.position = 0


class TreeModel(QAbstractItemModel):
    sort_changed = Signal(str, bool)
    metric_changed = Signal(int)               # the section whose figure above the title changed

    def __init__(self, columns: list[Column], parent=None) -> None:
        super().__init__(parent)
        self.columns = list(columns)
        self._root = _Node(0, None, None, 0)
        self._nodes: dict[int, _Node] = {}
        self._by_key: dict[str, _Node] = {}
        self._next_id = 1
        self._rows: list[Row] = []
        self._sort_column = 0
        self._descending = False
        self._metrics: dict[str, str] = {}
        self._header_font = None
        self.updates = 0                 # how many times set_rows changed nothing structural (for tests)
        self.resets = 0                  # never incremented: the model is not reset

    # --- columns ---
    def set_columns(self, columns: list[Column]) -> None:
        """Replace the columns (the rows stay). The sort column is kept by key when it is still there."""
        key = self.columns[self._sort_column].key if self.columns else ""
        self.beginResetModel()
        self.columns = list(columns)
        self._sort_column = next((i for i, column in enumerate(columns) if column.key == key), 0)
        self._root.children.clear()
        self._nodes.clear()
        self._by_key.clear()
        self.endResetModel()
        self.set_rows(self._rows)

    def column_index(self, key: str) -> int:
        return next((i for i, column in enumerate(self.columns) if column.key == key), -1)

    def set_metric(self, key: str, text: str) -> None:
        """The figure shown above a column's title (the total of the column)."""
        if self._metrics.get(key) != text:
            self._metrics[key] = text
            section = self.column_index(key)
            if section >= 0:
                self.metric_changed.emit(section)

    # --- sorting ---
    def sort_key(self) -> tuple[str, bool]:
        return self.columns[self._sort_column].key, self._descending

    def set_sort(self, key: str, descending: bool) -> None:
        column = self.column_index(key)
        if column >= 0 and (column, descending) != (self._sort_column, self._descending):
            self._sort_column, self._descending = column, descending
            self.set_rows(self._rows)
            self.sort_changed.emit(key, descending)

    def sort(self, column: int, order=Qt.SortOrder.AscendingOrder) -> None:
        if 0 <= column < len(self.columns):
            self.set_sort(self.columns[column].key, order == Qt.SortOrder.DescendingOrder)

    def _ordered(self, rows: list[Row]) -> list[Row]:
        column = self.columns[self._sort_column]
        keyed, without = [], []
        for row in rows:
            if row.header:
                continue
            if row.sort_for is column:           # a row object that is shown again keeps its key
                value = row.sort_value
            else:
                value = row.sort_value = column.sort(row)
                row.sort_for = column
            (without if value is None else keyed).append((value, row))
        try:
            keyed.sort(key=lambda pair: pair[0], reverse=self._descending)
        except TypeError:                       # values of different kinds: order by their text
            keyed.sort(key=lambda pair: str(pair[0]), reverse=self._descending)
        ordered = [row for _value, row in keyed] + [row for _value, row in without]
        headers = [row for row in rows if row.header]
        if headers or any(row.section for row in rows):
            ordered.sort(key=lambda row: row.section)            # stable: the order inside a section stays
            for header in headers:
                position = next((i for i, row in enumerate(ordered) if row.section >= header.section), len(ordered))
                ordered.insert(position, header)
        return ordered

    # --- the update ---
    def rows(self) -> list[Row]:
        return self._rows

    def set_rows(self, rows: list[Row]) -> None:
        self._rows = rows
        changed: list[_Node] = []
        reorders: list[tuple[_Node, list[_Node]]] = []
        self._sync(self._root, rows, changed, reorders)
        if reorders:
            self.layoutAboutToBeChanged.emit()
            before = self.persistentIndexList()
            for parent, wanted in reorders:
                parent.children[:] = wanted
                for position, node in enumerate(wanted):
                    node.position = position
            after = []
            for index in before:
                node = self._nodes.get(index.internalId())
                after.append(self.createIndex(node.position, index.column(), node.id) if node is not None
                             else QModelIndex())
            self.changePersistentIndexList(before, after)
            self.layoutChanged.emit()
        else:
            self.updates += 1
        if changed:
            # Only cells that were shown before and show something else now are announced, one by one:
            # the view then repaints those cells and nothing else. (A range of cells makes it repaint
            # everything it shows.)
            cells: list[tuple[_Node, int]] = []
            columns = self.columns
            for node in changed:
                row, texts = node.row, node.texts
                for column, old in enumerate(texts):
                    if old is None:
                        continue
                    text = "" if row.header and column else columns[column].text(row)
                    if text != old:
                        texts[column] = text
                        cells.append((node, column))
            if len(cells) > _RANGE_THRESHOLD:
                first, last = self._root.children[0], self._root.children[-1]
                self.dataChanged.emit(self.createIndex(0, 0, first.id),
                                      self.createIndex(last.position, len(columns) - 1, last.id))
                for parent_id in {node.parent.id for node, _column in cells if node.parent is not self._root}:
                    siblings = self._nodes[parent_id].children
                    self.dataChanged.emit(self.createIndex(0, 0, siblings[0].id),
                                          self.createIndex(len(siblings) - 1, len(columns) - 1, siblings[-1].id))
            else:
                for node, column in cells:
                    index = self.createIndex(node.position, column, node.id)
                    self.dataChanged.emit(index, index)

    def _index_of(self, node: _Node) -> QModelIndex:
        return QModelIndex() if node is self._root else self.createIndex(node.position, 0, node.id)

    def _make(self, row: Row, parent: _Node) -> _Node:
        node = _Node(self._next_id, row, parent, len(self.columns))
        self._next_id += 1
        self._nodes[node.id] = node
        self._by_key[row.key] = node
        if row.children:
            for position, child_row in enumerate(self._ordered(row.children)):
                child = self._make(child_row, node)
                child.position = position
                node.children.append(child)
        return node

    def _forget(self, node: _Node) -> None:
        for child in node.children:
            self._forget(child)
        self._nodes.pop(node.id, None)
        if self._by_key.get(node.row.key) is node:
            del self._by_key[node.row.key]

    def _sync(self, parent: _Node, rows: list[Row], changed: list[_Node], reorders: list) -> None:
        ordered = self._ordered(rows) if rows else []
        children = parent.children
        wanted_keys = {row.key for row in ordered}
        if len(wanted_keys) != len(ordered):                    # two rows with one key: keep the first
            seen: set[str] = set()
            ordered = [row for row in ordered if not (row.key in seen or seen.add(row.key))]
        if any(node.row.key not in wanted_keys for node in children):
            last = len(children) - 1
            while last >= 0:
                if children[last].row.key in wanted_keys:
                    last -= 1
                    continue
                first = last
                while first > 0 and children[first - 1].row.key not in wanted_keys:
                    first -= 1
                self.beginRemoveRows(self._index_of(parent), first, last)
                for node in children[first:last + 1]:
                    self._forget(node)
                del children[first:last + 1]
                for position in range(first, len(children)):
                    children[position].position = position
                self.endRemoveRows()
                last = first - 1
        existing = {node.row.key: node for node in children}
        fresh = [row for row in ordered if row.key not in existing]
        made: set[int] = set()
        if fresh:
            start = len(children)
            self.beginInsertRows(self._index_of(parent), start, start + len(fresh) - 1)
            for row in fresh:
                node = self._make(row, parent)
                node.position = len(children)
                children.append(node)
                existing[row.key] = node
                made.add(node.id)
            self.endInsertRows()
        wanted = []
        for row in ordered:
            node = existing[row.key]
            wanted.append(node)
            if node.id in made:
                continue
            old = node.row
            if old is row:                       # the same object as at the last update: nothing to do
                continue
            node.row = row
            if old.sig != row.sig:
                changed.append(node)
            if row.children or node.children:
                self._sync(node, row.children or [], changed, reorders)
        if wanted != children:
            reorders.append((parent, wanted))

    # --- QAbstractItemModel ---
    # The view calls these four for every row whenever rows were moved, so each asks the index as
    # little as it can. An invalid index has the ID 0, which is no node: that is the root.
    def index(self, row: int, column: int, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        node = self._nodes.get(parent.internalId(), self._root)
        children = node.children
        if not 0 <= row < len(children) or not 0 <= column < len(self.columns):
            return QModelIndex()
        return self.createIndex(row, column, children[row].id)

    def parent(self, index: QModelIndex = QModelIndex()) -> QModelIndex:
        node = self._nodes.get(index.internalId())
        if node is None:
            return QModelIndex()
        parent = node.parent
        if parent is self._root or parent is None:
            return QModelIndex()
        return self.createIndex(parent.position, 0, parent.id)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        node = self._nodes.get(parent.internalId(), self._root)
        if not node.children or (node is not self._root and parent.column() > 0):
            return 0
        return len(node.children)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self.columns)

    def hasChildren(self, parent: QModelIndex = QModelIndex()) -> bool:
        node = self._nodes.get(parent.internalId(), self._root)
        return bool(node.children) and (node is self._root or parent.column() == 0)

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        node = self._nodes.get(index.internalId())
        if node is None:
            return _NO_FLAGS
        return _HEADER_FLAGS if node.row.header else _ROW_FLAGS

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        node = self._nodes.get(index.internalId())
        if node is None:
            return None
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            text = node.texts[column]
            if text is None:
                if node.row.header and column:
                    text = ""
                else:
                    text = self.columns[column].text(node.row)
                node.texts[column] = text
            return text
        if role == HEAT_ROLE:
            heat = self.columns[column].heat
            return None if heat is None or node.row.header else heat(node.row)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return _RIGHT_INT if self.columns[column].right else _LEFT_INT
        if role == Qt.ItemDataRole.DecorationRole:
            icon = self.columns[column].icon
            return None if icon is None or node.row.header else icon(node.row)
        if role == Qt.ItemDataRole.FontRole:
            return fluent.font("body-strong") if node.row.header else None
        if role == Qt.ItemDataRole.ToolTipRole:
            # The whole text of the cell. The view shows it where the cell is cut (TableView.viewportEvent),
            # and always in a column made for long texts.
            return self.data(index, Qt.ItemDataRole.DisplayRole) or None
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return f"{self.columns[column].title}: {self.data(index, Qt.ItemDataRole.DisplayRole)}"
        return None

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or not 0 <= section < len(self.columns):
            return None
        column = self.columns[section]
        if role == Qt.ItemDataRole.DisplayRole:
            return column.title
        if role == METRIC_ROLE:
            return self._metrics.get(column.key)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(RIGHT if column.right else LEFT)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            metric = self._metrics.get(column.key)
            return f"{column.title}, {metric}" if metric else column.title
        return None

    # --- for the delegate: the same answers as data(), without going through Qt ---
    def node_at(self, index: QModelIndex) -> _Node | None:
        return self._nodes.get(index.internalId())

    def cell_text(self, node: _Node, column: int) -> str:
        text = node.texts[column]
        if text is None:
            text = "" if node.row.header and column else self.columns[column].text(node.row)
            node.texts[column] = text
        return text

    # --- finding rows ---
    def row_at(self, index: QModelIndex) -> Row | None:
        node = self._nodes.get(index.internalId()) if index.isValid() else None
        return node.row if node is not None else None

    def index_of_key(self, key: str) -> QModelIndex:
        node = self._by_key.get(key)
        return QModelIndex() if node is None else self.createIndex(node.position, 0, node.id)

    def top_rows(self) -> list[Row]:
        """The top-level rows in the order they are shown."""
        return [node.row for node in self._root.children]

    def child_rows(self, key: str) -> list[Row]:
        node = self._by_key.get(key)
        return [child.row for child in node.children] if node is not None else []

    def text(self, key: str, column_key: str) -> str:
        """What the cell of row ``key`` in column ``column_key`` shows ("" when there is no such cell)."""
        index = self.index_of_key(key)
        column = self.column_index(column_key)
        if not index.isValid() or column < 0:
            return ""
        return self.data(index.siblingAtColumn(column), Qt.ItemDataRole.DisplayRole) or ""


# --- painting --------------------------------------------------------------------------------------------

def heat_colour(level: float) -> QColor:
    """The fill of a heat-map cell: the accent colour, the more opaque the higher ``level`` (0..1)."""
    level = max(0.0, min(1.0, level))
    colour = fluent.qcolor("accent")
    colour.setAlphaF(0.07 + 0.45 * level ** 0.6)
    return colour


class RowDelegate(QStyledItemDelegate):
    """Gives the rows their height. The cells are painted by ``TableView.drawRow``."""

    def sizeHint(self, option, index) -> QSize:
        return QSize(40, row_height())


class MetricHeader(QHeaderView):
    """A header whose sections may show a figure above the title (the total of a resource column)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setSectionsClickable(True)
        self.setHighlightSections(False)
        self.setDefaultAlignment(LEFT)
        self.setMinimumSectionSize(fluent.scaled(56))
        self.fluent_text_size_changed()
        self.setSectionsMovable(False)
        self.setAccessibleName("Columns")

    def fluent_text_size_changed(self) -> None:
        """The height of the two lines: at first, and when the text size changes while the window is open (the
        view gives the columns their widths then, and their least width with them)."""
        self.setFixedHeight(header_lines()[2])

    def _texts(self, logical: int) -> tuple[str, str]:
        model = self.model()
        return (model.headerData(logical, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole) or "",
                model.headerData(logical, Qt.Orientation.Horizontal, METRIC_ROLE) or "")

    def viewportEvent(self, event) -> bool:
        # A column the person made narrower than its heading cuts it: the heading whole is its tool tip then.
        if event.type() == QEvent.Type.ToolTip and self.model() is not None:
            logical = self.logicalIndexAt(event.pos())
            title, figure = self._texts(logical) if logical >= 0 else ("", "")
            room = self.sectionSize(logical) - 16 if logical >= 0 else 0
            if (QFontMetrics(fluent.font("caption")).horizontalAdvance(title) > room
                    or QFontMetrics(fluent.font("body-strong")).horizontalAdvance(figure) > room):
                QToolTip.showText(event.globalPos(), f"{title}: {figure}" if figure else title, self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().viewportEvent(event)

    def paintSection(self, painter: QPainter, rect: QRect, logical: int) -> None:
        model = self.model()
        if model is None or not rect.isValid():
            return
        painter.save()
        painter.setClipRect(rect)
        title, metric = self._texts(logical)
        figure_line, title_line, _height = header_lines()
        align = model.headerData(logical, Qt.Orientation.Horizontal, Qt.ItemDataRole.TextAlignmentRole)
        right = bool(int(align or 0) & int(Qt.AlignmentFlag.AlignRight))
        flags = (Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
        box = QRectF(rect).adjusted(8, 0, -8, 0)
        painter.fillRect(QRect(rect.left(), rect.bottom(), rect.width(), 1), fluent.qcolor("stroke-divider"))
        if logical != self.logicalIndex(self.count() - 1):
            painter.fillRect(QRect(rect.right(), rect.top() + 10, 1, rect.height() - 20),
                             fluent.qcolor("stroke-divider"))
        sorted_here = self.isSortIndicatorShown() and self.sortIndicatorSection() == logical
        if metric:
            paint.elided(painter, QRectF(box.left(), rect.top() + 6, box.width(), figure_line), metric,
                         fluent.font("body-strong"), "text", flags)
        paint.elided(painter, QRectF(box.left(), rect.bottom() - 4 - title_line, box.width(), title_line), title,
                     fluent.font("caption"), "text" if sorted_here else "text-secondary", flags)
        if sorted_here:
            glyph = "chevron-down" if self.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder else "chevron-up"
            paint.glyph(painter, QRectF(rect.center().x() - 6, rect.top() + 1, 12, 8), glyph, "text-secondary", 8)
        painter.restore()

    def sizeHint(self) -> QSize:
        return QSize(240, header_lines()[2])

    def sectionSizeFromContents(self, logical: int) -> QSize:
        return QSize(fluent.scaled(72), header_lines()[2])       # the columns have the widths the pages give them


class TableView(QTreeView):
    """The view of a TreeModel: one selected row, sorting by header, type-to-find, a context menu signal."""

    context_requested = Signal(QPoint)           # global position; the row is the current one
    delete_pressed = Signal()
    row_activated = Signal()

    def __init__(self, model: TreeModel, parent: QWidget | None = None, *, tree: bool = False,
                 find_column: str | None = None, stretch: str | None = None) -> None:
        super().__init__(parent)
        self._model = model
        self._find_column = find_column
        self._stretch = stretch                 # the key of the column that takes the spare width (None: the last)
        self._typed = ""
        self._typed_at = 0.0
        self._tree = tree
        self._hover_id = 0
        self._theme = None
        self._holding = False                   # _hold_stretch is changing the header
        self._hold_later = QTimer(self)         # ... and is called once the header is through with its own work
        self._hold_later.setSingleShot(True)
        self._hold_later.setInterval(0)
        self._hold_later.timeout.connect(self._hold_stretch)
        self._widths_for = fluent.theme().text_scale        # the text size the columns have their widths for
        self._row_height = row_height()                     # ... and the rows their height
        self.setHeader(MetricHeader(self))
        self.setItemDelegate(RowDelegate(self))
        self.setModel(model)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setUniformRowHeights(True)
        self.setAllColumnsShowFocus(True)
        self.setRootIsDecorated(tree)
        self.setItemsExpandable(tree)
        self.setIndentation(20 if tree else 0)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        header = self.header()
        header.setSectionsClickable(True)        # sorting is done by the model, not by QTreeView
        header.setSortIndicatorShown(True)
        header.sectionClicked.connect(self._header_clicked)
        model.sort_changed.connect(lambda _key, _descending: self._show_sort())
        model.metric_changed.connect(header.updateSection)
        model.modelReset.connect(self._apply_widths)
        model.rowsInserted.connect(self._span_headers)
        # Not at once: the header says this while it resizes its sections, and a resize mode changed then is lost.
        header.sectionResized.connect(self._section_resized)
        self._apply_widths()
        self._show_sort()

    def set_stretch(self, key: str | None) -> None:
        self._stretch = key
        self._apply_widths()

    def fluent_text_size_changed(self) -> None:
        """The text size changed while the window is open: a column that has the width it started with takes
        the one of the new size, as in a window opened now; one the person made wider or narrower keeps its
        share of it."""
        before, self._widths_for = self._widths_for, fluent.theme().text_scale
        stretch = self._model.column_index(self._stretch) if self._stretch else -1
        header = self.header()
        widths = [header.sectionSize(section) for section in range(header.count())]
        least = header.minimumSectionSize()                 # of the text size before: no column was narrower
        header.setMinimumSectionSize(fluent.scaled(56))     # after the widths were read: it changes them
        for section, column in enumerate(self._model.columns):
            if section == stretch:
                continue
            wanted = fluent.scaled(column.width)
            started = {max(least, round(column.width * before / 100))}
            if column.width == QT_COLUMN_WIDTH:
                # A column of Qt's own default width the toolkit has resized already, as it does in every
                # table: it has the default of the new text size (not less than the least width was).
                started |= {header.defaultSectionSize(), max(least, header.defaultSectionSize())}
            if widths[section] not in started:              # the person's width: it keeps its share
                wanted = round(widths[section] * self._widths_for / before)
            self.setColumnWidth(section, wanted)
        self._hold_stretch()
        # The rows are higher or lower now: the row at the top stays the one the person had scrolled to.
        bar = self.verticalScrollBar()
        rows, self._row_height = bar.value() / self._row_height, row_height()
        if rows:                                            # once the rows have been laid out again
            QTimer.singleShot(0, self, lambda: bar.setValue(round(rows * self._row_height)))

    def _apply_widths(self) -> None:
        header = self.header()
        self._widths_for = fluent.theme().text_scale
        stretch = self._model.column_index(self._stretch) if self._stretch else -1
        header.setStretchLastSection(stretch < 0)
        for section, column in enumerate(self._model.columns):
            header.setSectionResizeMode(section, QHeaderView.ResizeMode.Stretch if section == stretch
                                        else QHeaderView.ResizeMode.Interactive)
            if section != stretch:
                self.setColumnWidth(section, fluent.scaled(column.width))      # wider with larger text
        self._hold_stretch()
        self._span_headers(QModelIndex(), 0, self._model.rowCount() - 1)
        self._show_sort()

    def _hold_stretch(self) -> None:
        """The column that takes the spare width gives way to the others, but never further than its heading
        needs, and by no more than the width it starts with at the normal text size (with larger text, where
        every other column is wider, the names would be the ones to go). Where the window leaves it less, it
        keeps that width and the table scrolls sideways."""
        header = self.header()
        section = self._model.column_index(self._stretch) if self._stretch else -1
        if self._holding or section < 0:
            return                             # (a last column that takes the spare width keeps its own)
        column = self._model.columns[section]
        least = max(header.minimumSectionSize(), fluent.scaled(column.least),
                    fluent.scaled(column.width) - column.width,
                    QFontMetrics(fluent.font("caption")).horizontalAdvance(column.title) + 20)
        others = sum(header.sectionSize(other) for other in range(header.count()) if other != section)
        squeezed = self.viewport().width() - others < least
        mode = QHeaderView.ResizeMode.Interactive if squeezed else QHeaderView.ResizeMode.Stretch
        self._holding = True
        try:
            if header.sectionResizeMode(section) != mode:
                header.setSectionResizeMode(section, mode)
            if squeezed and header.sectionSize(section) != least:
                header.resizeSection(section, least)
            elif not squeezed and header.length() < self.viewport().width():
                header.resizeSections()                # the column stretches again: it takes the spare width
        finally:
            self._holding = False

    def _section_resized(self, _section: int, _old: int, _new: int) -> None:
        self._hold_later.start()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._hold_stretch()

    def _span_headers(self, parent: QModelIndex, first: int, last: int) -> None:
        if parent.isValid():
            return
        for row in range(first, last + 1):
            found = self._model.row_at(self._model.index(row, 0))
            if found is not None and found.header:
                self.setFirstColumnSpanned(row, QModelIndex(), True)

    def _show_sort(self) -> None:
        key, descending = self._model.sort_key()
        self.header().setSortIndicator(self._model.column_index(key), Qt.SortOrder.DescendingOrder if descending
                                       else Qt.SortOrder.AscendingOrder)

    def _header_clicked(self, section: int) -> None:
        column = self._model.columns[section]
        key, descending = self._model.sort_key()
        self._model.set_sort(column.key, (not descending) if key == column.key else column.descending_first)
        self._show_sort()

    # --- painting ---
    #
    # A table that changes every second repaints many rows. Drawn by QTreeView, every cell of a row goes
    # through the style sheet and asks the model several questions; drawn here, a row is a few fills and
    # one text per cell. The look is the one the toolkit gives tree rows: the same token colours, the
    # same selection mark and chevrons.

    def _prepare(self) -> None:
        self._theme = fluent.theme()
        self._text_colour = fluent.qcolor("text")
        self._layer = fluent.qcolor("fill-subtle-hover")
        self._soft = fluent.qcolor("accent-soft")
        self._accent = fluent.qcolor("accent-text")            # the pill of the selected row
        self._radius = self._theme.radius("control")
        self._cell_radius = max(2, self._theme.radius("control") - 2)       # heat cells: inside the row's pill
        self._font = fluent.font("body")
        self._strong = fluent.font("body-strong")
        self._metrics = QFontMetrics(self._font)
        self._strong_metrics = QFontMetrics(self._strong)
        self._heat = [heat_colour(step / (_HEAT_STEPS - 1)) for step in range(_HEAT_STEPS)]

    def drawRow(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        if self._theme is not fluent.theme():
            self._prepare()
        model = self._model
        node = model.node_at(index)
        if node is None:
            return
        row = node.row
        header = self.header()
        top, height = option.rect.top(), option.rect.height()
        first = header.sectionViewportPosition(0)
        full = QRect(first, top, header.length(), height)
        selected = not row.header and self.selectionModel().isSelected(index)
        # one pill per row under the pointer or selected, as the toolkit's trees draw it: the soft selection,
        # and the hover layer under the pointer
        if selected:
            paint.rounded_rect(painter, QRectF(full).adjusted(2, 1, -2, -1), self._radius, self._soft)
        if node.id == self._hover_id and not row.header:
            paint.rounded_rect(painter, QRectF(full).adjusted(2, 1, -2, -1), self._radius, self._layer)
        indent = 0
        if self._tree:
            depth = 1
            parent = node.parent
            while parent is not None and parent.row is not None:
                depth += 1
                parent = parent.parent
            indent = depth * self.indentation()
            if node.children:
                glyph = "chevron-down" if self.isExpanded(index) else "chevron-right"
                paint.glyph(painter, QRect(first + indent - self.indentation(), top, self.indentation(), height),
                            glyph, "text-secondary", 12)
        painter.setPen(self._text_colour)
        if row.header:
            painter.setFont(self._strong)
            left = first + indent + 8
            width = full.right() - 8 - left
            painter.drawText(QRect(left, top, width, height), _LEFT_INT,
                             self._strong_metrics.elidedText(model.cell_text(node, 0), Qt.TextElideMode.ElideRight, width))
            return
        painter.setFont(self._font)
        metrics = self._metrics
        heat = self._heat
        for number, column in enumerate(model.columns):
            width = header.sectionSize(number)
            if width <= 0:
                continue
            left = header.sectionViewportPosition(number)
            if column.heat is not None:
                level = column.heat(row)
                if level is not None:
                    step = int(max(0.0, min(1.0, level)) * (_HEAT_STEPS - 1) + 0.5)
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(heat[step])
                    painter.drawRoundedRect(QRectF(left + 2, top + 2, width - 4, height - 4), self._cell_radius,
                                            self._cell_radius)
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                    painter.setPen(self._text_colour)
            right = left + width - 8
            left += 8
            if number == 0:
                left += indent
                if column.icon is not None:
                    icon = column.icon(row)
                    if icon is not None and not icon.isNull():
                        icon.paint(painter, QRect(left, top + (height - 16) // 2, 16, 16))
                        left += 24
            text = model.cell_text(node, number)
            if text and right - left > 4:
                painter.drawText(QRect(left, top, right - left, height), _RIGHT_INT if column.right else _LEFT_INT,
                                 metrics.elidedText(text, Qt.TextElideMode.ElideRight, right - left))
        if selected:
            paint.rounded_rect(painter, QRectF(first, top + height / 2 - 8, 3, 16), 1.5, self._accent)

    def drawBranches(self, painter: QPainter, rect: QRect, index: QModelIndex) -> None:
        pass                                   # drawRow draws the chevrons

    def _cell_room(self, index: QModelIndex) -> int:
        """The width the text of a cell has, as drawRow lays the row out."""
        node = self._model.node_at(index)
        header = self.header()
        if node is None:
            return 0
        indent = 0
        if self._tree:
            parent = node.parent
            indent = self.indentation()
            while parent is not None and parent.row is not None:
                indent += self.indentation()
                parent = parent.parent
        if node.row.header:
            return header.length() - 17 - indent
        column = self._model.columns[index.column()]
        room = header.sectionSize(index.column()) - 16
        if index.column() == 0:
            room -= indent
            icon = column.icon(node.row) if column.icon is not None else None
            if icon is not None and not icon.isNull():
                room -= 24
        return room

    def is_cut(self, index: QModelIndex) -> bool:
        """Whether the cell at ``index`` shows less than its whole text (its column is too narrow for it)."""
        node = self._model.node_at(index)
        if node is None:
            return False
        if self._theme is not fluent.theme():
            self._prepare()
        column = 0 if node.row.header else index.column()
        metrics = self._strong_metrics if node.row.header else self._metrics
        return metrics.horizontalAdvance(self._model.cell_text(node, column)) > self._cell_room(index)

    def viewportEvent(self, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.ToolTip:
            # A cell says its whole text as a tool tip where it is cut, and always in a column of long texts
            # (command lines): not where the tool tip would only repeat what the cell shows.
            index = self.indexAt(event.pos())
            node = self._model.node_at(index)
            text = index.data(Qt.ItemDataRole.ToolTipRole) if node is not None else None
            if not text or (not self.is_cut(index) and not (
                    self._model.columns[index.column()].tooltip and not node.row.header)):
                QToolTip.hideText()
                event.ignore()
            else:
                QToolTip.showText(event.globalPos(), text, self.viewport(), self.visualRect(index))
            return True
        if kind in (QEvent.Type.HoverMove, QEvent.Type.HoverEnter, QEvent.Type.HoverLeave, QEvent.Type.Leave):
            node = None
            if kind in (QEvent.Type.HoverMove, QEvent.Type.HoverEnter):
                node = self._model.node_at(self.indexAt(event.position().toPoint()))
            hover = node.id if node is not None else 0
            if hover != self._hover_id:
                self._hover_id = hover
                self.viewport().update()
        return super().viewportEvent(event)

    # --- rows ---
    def current_row(self) -> Row | None:
        row = self._model.row_at(self.currentIndex())
        return None if row is None or row.header else row

    def select_key(self, key: str) -> bool:
        index = self._model.index_of_key(key)
        if not index.isValid():
            return False
        parent = index.parent()
        while parent.isValid():
            self.expand(parent)
            parent = parent.parent()
        self.setCurrentIndex(index)
        self.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
        return True

    def rowsAboutToBeRemoved(self, parent: QModelIndex, start: int, end: int) -> None:
        # Qt would move the selection to a neighbour of a row that goes away; "End task" must never
        # find another process selected than the one the user chose.
        current = self.currentIndex()
        while current.isValid():
            if current.parent() == parent and start <= current.row() <= end:
                self.selectionModel().clear()
                self.setCurrentIndex(QModelIndex())
                break
            current = current.parent()
        super().rowsAboutToBeRemoved(parent, start, end)

    def keyboardSearch(self, search: str) -> None:
        """Typing selects the next row whose name starts with what was typed in the last second."""
        now = time.monotonic()
        self._typed = (self._typed + search if now - self._typed_at < 1.0 else search)
        self._typed_at = now
        wanted = self._typed.casefold()
        column = self._model.column_index(self._find_column) if self._find_column else 0
        start = self.currentIndex()
        index = start if start.isValid() and len(self._typed) > 1 else self.indexBelow(start) if start.isValid() \
            else self._model.index(0, 0)
        first_pass = True
        steps = 0
        while steps < 100000:
            if not index.isValid():
                if not first_pass:
                    return
                first_pass = False
                index = self._model.index(0, 0)
                if not index.isValid():
                    return
            row = self._model.row_at(index)
            if row is not None and not row.header:
                text = self._model.data(index.siblingAtColumn(max(column, 0)), Qt.ItemDataRole.DisplayRole) or ""
                if text.casefold().startswith(wanted):
                    self.setCurrentIndex(index.siblingAtColumn(0))
                    self.scrollTo(index)
                    return
            if not first_pass and start.isValid() and index == start.siblingAtColumn(index.column()):
                return
            index = self.indexBelow(index)
            steps += 1

    def keyPressEvent(self, event) -> None:
        if event.matches(QKeySequence.StandardKey.Delete):
            self.delete_pressed.emit()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.current_row() is not None:
            index = self.currentIndex()
            if self._model.hasChildren(index.siblingAtColumn(0)):
                self.setExpanded(index.siblingAtColumn(0), not self.isExpanded(index.siblingAtColumn(0)))
            else:
                self.row_activated.emit()
            return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and not self._model.hasChildren(index.siblingAtColumn(0)):
            row = self._model.row_at(index)
            if row is not None and not row.header:
                self.row_activated.emit()
                return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:
        if event.reason() == event.Reason.Mouse:
            index = self.indexAt(event.pos())
            if index.isValid():
                self.setCurrentIndex(index.siblingAtColumn(0))
            position = event.globalPos()
        else:
            rect = self.visualRect(self.currentIndex())
            position = self.viewport().mapToGlobal(rect.bottomLeft() + QPoint(24, 0))
        if self.current_row() is not None:
            self.context_requested.emit(position)

    def elided_width(self, text: str) -> int:
        return QFontMetrics(self.font()).horizontalAdvance(text)
