"""The Performance page: a list of resources with little graphs, and the page of the selected one."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QBoxLayout, QFrame, QHBoxLayout, QListWidget, QListWidgetItem,
                               QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate, QToolTip, QVBoxLayout, QWidget)

import boswas_fluent as fluent
from boswas_fluent import paint

from .. import history
from ..history import PerfItem
from ..sampler import Sample
from .graph import CompositionBar, CoreGrid, GraphWidget, Legend, paint_mini
from .pages import Page

KEY_ROLE = Qt.ItemDataRole.UserRole
_LEFT = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
_ELIDE = Qt.TextElideMode.ElideRight
# The list of resources at the normal text size: its width, how much of that holds text (it grows with the text
# size; the little graph beside it does not), and the height of a row with a name and two lines of figures.
_LIST_WIDTH = 252
_LIST_TEXT = 146
_ROW_HEIGHT = 68
_FIGURES_GAP = 32            # between the figures and the facts beside them


def _list_width() -> int:
    return _LIST_WIDTH - _LIST_TEXT + fluent.scaled(_LIST_TEXT)


def _list_lines() -> tuple[int, int, int]:
    """The heights of a row's name, of a line of its figures and of the row itself: higher with the text."""
    name, line = fluent.grown(20), fluent.grown(16, "caption")
    return name, line, _ROW_HEIGHT + name - 20 + 2 * (line - 16)


def _row_tip(item: PerfItem) -> str:
    """A row of the list whole, as its tool tip: a long name or figure is cut in the row. A device's name is
    text from outside; the toolkit shows every tool tip as text, never as markup."""
    return "\n".join([item.title, *item.summary[:2]])


class _ListDelegate(QStyledItemDelegate):
    """A row of the resource list: the little graph, the name, one or two lines of figures."""

    def __init__(self, page: "PerformancePage") -> None:
        super().__init__(page)
        self._page = page
        self._theme = None

    def _prepare(self) -> None:
        self._theme = fluent.theme()
        self._body, self._caption = fluent.font("body"), fluent.font("caption")
        self._body_metrics, self._caption_metrics = QFontMetrics(self._body), QFontMetrics(self._caption)
        self._text, self._secondary = fluent.qcolor("text"), fluent.qcolor("text-secondary")
        self._name_line, self._line, self._row = _list_lines()

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        return QSize(_list_width() - 24, _list_lines()[2])

    @staticmethod
    def _boxes(cell: QRect) -> tuple[QRectF, QRectF, int, int]:
        """A row's rectangle, that of its graph, and where its text begins and how wide it may be."""
        rect = QRectF(cell).adjusted(4, 2, -4, -2)
        graph_box = QRectF(rect.left() + 12, rect.top() + 10, 68, rect.height() - 20)
        text_left = int(graph_box.right()) + 12
        return rect, graph_box, text_left, int(rect.right()) - text_left - 6

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        item = self._page.window.history.item(index.data(KEY_ROLE) or "")
        rect, graph_box, text_left, width = self._boxes(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        radius = fluent.theme().radius("control")
        if selected:
            paint.rounded_rect(painter, rect, radius, "accent-soft")
        if hovered:
            paint.rounded_rect(painter, rect, radius, "fill-subtle-hover")
        if selected:
            paint.rounded_rect(painter, QRectF(rect.left(), rect.center().y() - 8, 3, 16), 1.5, "accent-text")
        if item is None:
            return
        paint_mini(painter, graph_box, item.graphs[0] if item.graphs else None, item.kind)
        if self._theme is not fluent.theme():
            self._prepare()
        painter.setFont(self._body)
        painter.setPen(self._text)
        painter.drawText(QRect(text_left, int(rect.top()) + 7, width, self._name_line), _LEFT,
                         self._body_metrics.elidedText(item.title, _ELIDE, width))
        painter.setFont(self._caption)
        painter.setPen(self._secondary)
        y = int(rect.top()) + 7 + self._name_line
        for line in item.summary[:2]:
            painter.drawText(QRect(text_left, y, width, self._line), _LEFT,
                             self._caption_metrics.elidedText(line, _ELIDE, width))
            y += self._line

    def helpEvent(self, event, view, option, index: QModelIndex) -> bool:
        """The tool tip of a row (its name and figures whole) is shown only where the row cuts one of them."""
        if event.type() == QEvent.Type.ToolTip:
            item = self._page.window.history.item(index.data(KEY_ROLE) or "")
            if self._theme is not fluent.theme():
                self._prepare()
            width = self._boxes(option.rect)[3]
            if item is None or (self._body_metrics.horizontalAdvance(item.title) <= width and all(
                    self._caption_metrics.horizontalAdvance(line) <= width for line in item.summary[:2])):
                QToolTip.hideText()
                return True
        return super().helpEvent(event, view, option, index)


class _Pairs(QWidget):
    """Label and value pairs, painted in a grid.

    ``big``: a small label above a larger value, at most ``columns`` cells per
    row (the figures under the graph); a row has as many cells as fit whole,
    so on a narrow page the figures take more rows instead of being cut.
    Otherwise label and value side by side, one pair per line (the facts
    beside them): the labels are never cut, a value that is longer than the
    room beside its label is, and shows whole as the tool tip of its line.
    The values change every second, so the widget paints the text itself
    instead of keeping a QLabel per value: nothing is laid out again when a
    number changes (only when one becomes wider than any was before).
    """

    def __init__(self, big: bool, columns: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._big, self._columns = big, columns
        self._pairs: list[tuple[str, str]] = []
        self._measured: tuple | None = None        # what the widths below were measured for: the labels, the theme
        self._label_width = 0                      # facts: the column of the labels; figures: the widest cell
        self._value_width = 0                      # facts: the widest value
        self._fit = columns                        # figures: the cells of a row at the current width
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Figures" if big else "Facts")
        if not big:
            # The values are data (the model of a graphics card, the folders a disk is mounted at): no width
            # always holds them. A line that is cut shows whole as its tool tip (event) and is in the
            # accessible description.
            self.setProperty("fluentElides", True)

    def set_pairs(self, pairs: list[tuple[str, str]]) -> None:
        if pairs == self._pairs:
            return
        before = self.sizeHint(), self.minimumSizeHint()
        self._pairs = list(pairs)
        self.setAccessibleDescription("; ".join(f"{label.rstrip(':')} {value}" for label, value in pairs))
        self._measure()
        if before != (self.sizeHint(), self.minimumSizeHint()):
            self.updateGeometry()
        self.update()

    def value(self, label: str) -> str:
        return next((value for name, value in self._pairs if name == label), "")

    def fluent_text_size_changed(self) -> None:
        """The text size changed while the window is open: other widths and heights, known before the page
        arranges the figures and the facts again."""
        self._measure()
        self.updateGeometry()

    # --- measures ---
    def _fonts(self):
        if self._big:
            return fluent.font("caption"), fluent.font("body-large")
        return fluent.font("body"), fluent.font("body")

    def _lines(self) -> tuple[int, int, int]:
        """The heights of a label, of a value and of a row: 18, 24 and 48 px (figures) or 22 px (facts) at the
        normal text size, and higher with the text."""
        if self._big:
            label, value = fluent.grown(18, "caption"), fluent.grown(24, "body-large")
            return label, value, label + value + 6
        row = fluent.grown(22)
        return row, row, row

    def _measure(self) -> None:
        """How wide the labels and the values are. A width only grows while the same labels are shown, so that a
        figure that changes every second does not move the others about."""
        key = (tuple(label for label, _value in self._pairs), fluent.theme())
        if key != self._measured:
            self._measured, self._label_width, self._value_width = key, 0, 0
        if not self._pairs:
            return
        small, large = (QFontMetrics(font) for font in self._fonts())
        labels = max(small.horizontalAdvance(label) for label, _value in self._pairs)
        values = max(large.horizontalAdvance(value) for _label, value in self._pairs)
        if self._big:
            self._label_width = max(self._label_width, max(labels, values) + 12)
        else:
            self._label_width = max(self._label_width, labels + 12)
            self._value_width = max(self._value_width, values + 4)       # (a text that just fits is still cut)
        self._fit_columns()

    def _fit_columns(self) -> None:
        self._fit = max(1, min(self._columns, self._room() // max(1, self._label_width))) if self._big else 1

    def _room(self) -> int:
        """The width the figures are fitted into: the widget's, less the scroll bar of its page while that is
        not shown. Fewer figures in a row make the page higher, a higher page may need the scroll bar, and
        the scroll bar takes the width of a figure away: counted from the start, the number of figures in a
        row depends on the width of the page alone, and the page cannot go back and forth between the two."""
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is None or area.verticalScrollBar().isVisibleTo(area):
            return self.width()
        return self.width() - area.verticalScrollBar().sizeHint().width()

    def needed_width(self) -> int:
        """The width at which nothing is cut and the figures have all their columns."""
        return self._columns * self._label_width if self._big else self._label_width + self._value_width

    def _rows(self) -> int:
        return -(-len(self._pairs) // self._fit) if self._big else len(self._pairs)

    def sizeHint(self) -> QSize:
        return QSize(260 if self._big else 240, self._rows() * self._lines()[2])

    def minimumSizeHint(self) -> QSize:
        # One cell of the figures; the labels of the facts and a few figures of a value beside them.
        least = self._label_width if self._big else self._label_width + min(self._value_width, fluent.scaled(48))
        return QSize(max(180, least), self.sizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        fit = self._fit
        self._fit_columns()
        if fit != self._fit:
            self.updateGeometry()

    def paintEvent(self, _event) -> None:
        if not self._pairs:
            return
        if self._measured is None or self._measured[1] is not fluent.theme():
            self._measure()                         # another text size: other widths, other heights
            self.updateGeometry()
        painter = QPainter(self)
        secondary, text = fluent.qcolor("text-secondary"), fluent.qcolor("text")
        label_line, value_line, row = self._lines()
        if self._big:
            small, large = self._fonts()
            small_metrics, large_metrics = QFontMetrics(small), QFontMetrics(large)
            cell = self.width() // self._fit
            for index, (label, value) in enumerate(self._pairs):
                left, top = index % self._fit * cell, index // self._fit * row
                width = cell - 12
                painter.setFont(small)
                painter.setPen(secondary)
                painter.drawText(QRect(left, top, width, label_line), _LEFT,
                                 small_metrics.elidedText(label, _ELIDE, width))
                painter.setFont(large)
                painter.setPen(text)
                painter.drawText(QRect(left, top + label_line, width, value_line), _LEFT,
                                 large_metrics.elidedText(value, _ELIDE, width))
            return
        body = fluent.font("body")
        metrics = QFontMetrics(body)
        painter.setFont(body)
        label_width = self._label_width
        for index, (label, value) in enumerate(self._pairs):
            top = index * row
            painter.setPen(secondary)
            painter.drawText(QRect(0, top, label_width - 8, row), _LEFT,
                             metrics.elidedText(label, _ELIDE, label_width - 8))
            painter.setPen(text)
            width = self.width() - label_width
            painter.drawText(QRect(label_width, top, width, row), _LEFT, metrics.elidedText(value, _ELIDE, width))

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip and not self._big:
            index = event.pos().y() // self._lines()[2]       # a value that is cut off shows whole as a tool tip
            if 0 <= index < len(self._pairs):
                QToolTip.showText(event.globalPos(), f"{self._pairs[index][0]} {self._pairs[index][1]}", self)
                return True
        return super().event(event)


class _GraphBlock(QWidget):
    """One graph with what stands around it: what it measures, the top of the scale, the time span."""

    def __init__(self, tall: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        top = QHBoxLayout()
        self.title = fluent.Label("", "caption", tone="secondary")
        self.top_label = fluent.Label("", "caption", tone="secondary")
        top.addWidget(self.title, 1)
        top.addWidget(self.top_label)
        layout.addLayout(top)
        self.graph = GraphWidget(minimum_height=150 if tall else 70)
        layout.addWidget(self.graph, 3 if tall else 1)
        bottom = QHBoxLayout()
        self.span = fluent.Label("", "caption", tone="secondary")
        self.zero = fluent.Label("0", "caption", tone="secondary")
        bottom.addWidget(self.span, 1)
        bottom.addWidget(self.zero)
        layout.addLayout(bottom)


class PerformancePage(Page):
    key = "performance"
    searchable = False

    def __init__(self, window) -> None:
        super().__init__(window)
        self.wanted_key = "cpu"                # what the user chose; shown when the system has it
        self.current_key = "cpu"
        outer = QHBoxLayout(self)
        outer.setContentsMargins(20, 0, 20, 16)
        outer.setSpacing(16)
        self.list = QListWidget()
        self.list.setAccessibleName("Resources")
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setFixedWidth(_list_width())
        self.list.setItemDelegate(_ListDelegate(self))
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMouseTracking(True)
        self.list.currentItemChanged.connect(self._selected)
        outer.addWidget(self.list)

        panel = QWidget()
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(8)
        head = QHBoxLayout()
        self.title = fluent.Label("", "subtitle")
        self.heading = fluent.Label("", "body", tone="secondary", elide=True)      # the model of the device
        self.heading.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.heading.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.title)
        head.addWidget(self.heading, 1)
        column.addLayout(head)
        self.cpu_view = fluent.SegmentedControl()
        self.cpu_view.add_item("overall", "Overall utilisation")
        self.cpu_view.add_item("cores", "Logical processors")
        self.cpu_view.set_current(window.settings.cpu_view)
        self.cpu_view.current_changed.connect(self._cpu_view_changed)
        column.addWidget(self.cpu_view, 0, Qt.AlignmentFlag.AlignLeft)
        self.blocks = [_GraphBlock(True), _GraphBlock(False)]
        column.addWidget(self.blocks[0], 3)
        self.cores = CoreGrid()
        column.addWidget(self.cores, 3)
        self.legend = Legend()
        column.addWidget(self.legend)
        column.addWidget(self.blocks[1], 1)
        self.composition_title = fluent.Label("Memory composition", "caption", tone="secondary")
        self.composition = CompositionBar()
        self.composition_legend = Legend()
        column.addWidget(self.composition_title)
        column.addWidget(self.composition)
        column.addWidget(self.composition_legend)
        self.note = fluent.InfoBar("info", closable=False)
        column.addWidget(self.note)
        figures = self._figures = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        figures.setSpacing(_FIGURES_GAP)
        self.stats = _Pairs(True, 3)
        self.info = _Pairs(False, 1)
        figures.addWidget(self.stats, 3, Qt.AlignmentFlag.AlignTop)
        figures.addWidget(self.info, 2, Qt.AlignmentFlag.AlignTop)
        column.addSpacing(4)
        column.addLayout(figures)
        column.addStretch(0)
        scroll = self._scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        scroll.setAccessibleName("Resource")
        outer.addWidget(scroll, 1)
        self.empty = fluent.EmptyState("Collecting the first sample", "The graphs appear in a moment.",
                                       "utilities-system-monitor")
        self.sync()

    def parts(self) -> frozenset[str]:
        return frozenset({"cpu", "memory", "disks", "net", "gpu", "battery"})

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange_figures()

    def fluent_text_size_changed(self) -> None:
        """What the page took from the text size: the width of the list, the size of its rows, and whether
        the figures and the facts fit beside each other."""
        self.list.setFixedWidth(_list_width())
        for row in range(self.list.count()):
            self.list.item(row).setSizeHint(QSize(_list_width() - 24, _list_lines()[2]))
        self._arrange_figures()

    def _arrange_figures(self) -> None:
        """The figures and the facts beside each other, each at least as wide as it needs; under each other where
        the page is too narrow for both whole (a small window, large text), so that neither is shortened. Room
        for the scroll bar is always kept: the arrangement depends on the width alone."""
        margins = self._scroll.widget().layout().contentsMargins()
        room = (self._scroll.width() - self._scroll.verticalScrollBar().sizeHint().width()
                - margins.left() - margins.right())
        needs = self.stats.needed_width(), self.info.needed_width()
        beside = sum(needs) + _FIGURES_GAP <= room
        for widget, need in zip((self.stats, self.info), needs):
            widget.setMinimumWidth(need if beside else 0)
        if beside != (self._figures.direction() == QBoxLayout.Direction.LeftToRight):
            self._figures.setDirection(QBoxLayout.Direction.LeftToRight if beside else QBoxLayout.Direction.TopToBottom)
            self._figures.setSpacing(_FIGURES_GAP if beside else 12)

    def _cpu_view_changed(self, key: str) -> None:
        self.window.settings.cpu_view = key
        self.window.save_settings()
        self.sync()

    def _selected(self, current: QListWidgetItem | None, _previous) -> None:
        if current is not None:
            self.wanted_key = self.current_key = current.data(KEY_ROLE)
            self.sync()

    def select(self, key: str) -> bool:
        for row in range(self.list.count()):
            if self.list.item(row).data(KEY_ROLE) == key:
                self.list.setCurrentRow(row)
                return True
        return False

    def keys(self) -> list[str]:
        return [self.list.item(row).data(KEY_ROLE) for row in range(self.list.count())]

    def apply(self, sample: Sample) -> None:
        self.sync()                           # the window has put the sample into the history already

    def activated(self) -> None:
        self.sync()

    def settings_changed(self) -> None:
        self.cpu_view.set_current(self.window.settings.cpu_view)
        self.sync()

    def span_text(self) -> str:
        interval = self.window.settings.interval()
        if interval is None:
            return "Paused"
        seconds = history.LENGTH * interval
        return f"{seconds:g} seconds" if seconds < 120 else f"{seconds / 60:g} minutes"

    def sync(self) -> None:
        """Bring the list and the page of the selected resource up to date with the history."""
        items = self.window.history.items()
        keys = [item.key for item in items]
        if keys != self.keys():
            blocked = self.list.blockSignals(True)
            self.list.clear()
            for item in items:
                entry = QListWidgetItem(item.title)
                entry.setData(KEY_ROLE, item.key)
                entry.setSizeHint(QSize(_list_width() - 24, _list_lines()[2]))
                self.list.addItem(entry)
            self.list.blockSignals(blocked)
            self.current_key = self.wanted_key if self.wanted_key in keys else (keys[0] if keys else "")
            if self.current_key in keys:
                blocked = self.list.blockSignals(True)
                self.list.setCurrentRow(keys.index(self.current_key))
                self.list.blockSignals(blocked)
        for row, item in enumerate(items):
            entry = self.list.item(row)
            if entry.text() != item.title:               # (a disk that got another number)
                entry.setText(item.title)
            if entry.toolTip() != _row_tip(item):        # shown where the row cuts a line (the delegate)
                entry.setToolTip(_row_tip(item))
        self.list.viewport().update()
        self.show_item(self.window.history.item(self.current_key))

    def show_item(self, item: PerfItem | None) -> None:
        if item is None:
            self.title.setText("")
            self.heading.setText("")
            for widget in (*self.blocks, self.cores, self.legend, self.cpu_view, self.composition_title,
                           self.composition, self.composition_legend, self.note):
                widget.hide()
            self.stats.set_pairs([])
            self.info.set_pairs([])
            self._arrange_figures()
            return
        interval = self.window.settings.interval() or 1.0
        self.title.setText(item.title)
        self.heading.setText(item.heading)
        self.heading.setToolTip(item.heading)
        is_cpu = item.kind == "cpu"
        show_cores = is_cpu and self.window.settings.cpu_view == "cores" and bool(item.core_values)
        self.cpu_view.setVisible(is_cpu and len(item.core_values) > 1)
        self.cores.setVisible(show_cores)
        if show_cores:
            self.cores.set_cores(item.cores, item.core_values)
        for number, block in enumerate(self.blocks):
            graph = item.graphs[number] if number < len(item.graphs) else None
            visible = graph is not None and not (show_cores and number == 0)
            block.setVisible(visible)
            if graph is None:
                continue
            block.title.setText(graph.title)
            block.top_label.setText(graph.top_label())
            block.span.setText(self.span_text())
            block.graph.set_graph(graph, item.kind, interval)
        paired = next((graph for graph in item.graphs if len(graph.series) > 1), None)
        self.legend.setVisible(paired is not None)
        if paired is not None:
            self.legend.set_entries(item.kind, [(series.name, "dashed" if series.dashed else "line", 1.0)
                                                for series in paired.series])
        has_bar = bool(item.composition)
        for widget in (self.composition_title, self.composition, self.composition_legend):
            widget.setVisible(has_bar)
        if has_bar:
            self.composition.set_segments(item.composition)
            self.composition_legend.set_entries("memory", [
                (label, "fill", alpha) for (label, _size), alpha in zip(item.composition, CompositionBar.ALPHAS)])
        self.note.setVisible(bool(item.note))
        if item.note:
            self.note.set_message(item.note)
        self.stats.set_pairs(item.stats)
        self.info.set_pairs(item.info)
        self._arrange_figures()
