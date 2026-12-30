"""Dashboard page: application counts, runtime and device health, recent activity."""

from __future__ import annotations

import boswas_fluent as fluent
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QScrollArea, QSizePolicy,
                               QSpacerItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import viewmodel as vm
from .common import dot_label, muted_label, plain_label, set_dot, status_dot

PAGE_MARGINS = (32, 0, 32, 24)


class _Count(fluent.Card):
    """A large number with a caption; clicking it opens the matching filter."""

    def __init__(self, caption: str, filter_key: str, parent: QWidget | None = None):
        super().__init__(parent, padding=12, spacing=0)
        self.filter_key = filter_key
        self.value = fluent.Button("–", self, subtle=True)
        self.value.setCursor(Qt.CursorShape.PointingHandCursor)
        self.value.setAccessibleName(caption)
        self.caption = muted_label(caption, wrap=False)
        self.caption.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        # The least height the style sheet gives a button is for body text, and it replaces any minimum set on
        # the button itself: the row keeps the height of the number, so that a page short of room (large text
        # on a small screen) does not cut it at the top and bottom.
        number = self._number = QHBoxLayout()
        self._strut = QSpacerItem(0, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        number.addItem(self._strut)
        number.addWidget(self.value)
        self.add_layout(number)
        self.add(self.caption)
        self.fluent_text_size_changed()

    def fluent_text_size_changed(self) -> None:
        """The large type of the number and the height of its row: at first, and when the text size changes
        while the window is open."""
        fluent.set_font(self.value, fluent.font("title"))
        self._strut.changeSize(0, QFontMetrics(fluent.font("title")).height() + 2, QSizePolicy.Policy.Fixed,
                               QSizePolicy.Policy.Minimum)
        self._number.invalidate()


class _ActivityList(QTreeWidget):
    """Recent activity. The list scrolls by itself and takes the room the page has left: it asks for no more than
    its least height (its headings and a row at least), so that the page scrolls only when even that does not fit."""

    def sizeHint(self) -> QSize:
        least = max(self.minimumSizeHint().height(), self.header().sizeHint().height() + fluent.grown(32))
        return QSize(super().sizeHint().width(), least)


class DashboardPage(QWidget):
    """Emits filter_requested(key) when a count is clicked."""

    filter_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        # The page scrolls up and down where it is higher than the window (large text on a small screen):
        # squeezed into the window instead, its numbers and values were cut at the top and bottom.
        area = QScrollArea(self)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)           # no stop of its own for the Tab key
        content = QWidget(area)
        area.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(area)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(*PAGE_MARGINS)
        layout.setSpacing(12)
        self.supported = muted_label(f"Supported: {vm.SUPPORTED_ARCHITECTURE}")
        layout.addWidget(self.supported)

        counts = QHBoxLayout()
        counts.setSpacing(8)
        self.counts = {"installed": _Count("Installed", "installed"), "running": _Count("Running", "running"),
                       "attention": _Count("Need attention", "repair"), "updates": _Count("Updates", "updates")}
        for key, widget in self.counts.items():
            target = "all" if key == "installed" else widget.filter_key
            widget.value.clicked.connect(lambda _checked=False, k=target: self.filter_requested.emit(k))
            counts.addWidget(widget)
        layout.addLayout(counts)

        self.status_values: dict[str, tuple] = {}
        health = QHBoxLayout()
        health.setSpacing(8)
        health.addWidget(self._status_card("Windows compatibility runtime", (
            ("wine", "Wine"), ("apparmor", "AppArmor"), ("bubblewrap", "Bubblewrap"))))
        health.addWidget(self._status_card("Device management", (
            ("agent", "Device Agent"), ("control_plane", "Control Plane"), ("policy", "Policy"))))
        layout.addLayout(health)

        activity = fluent.Card(self, title="Recent activity")
        self.activity = _ActivityList(activity)
        self.activity.setColumnCount(2)
        self.activity.setHeaderLabels(["When", "Activity"])
        self.activity.setRootIsDecorated(False)
        self.activity.setUniformRowHeights(True)
        self.activity.setFrameShape(QFrame.Shape.NoFrame)
        self.activity.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.activity.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.activity.setColumnWidth(0, fluent.scaled(160))
        self._when_for = fluent.theme().text_scale          # the text size the column of the times has its width for
        self.no_activity = muted_label("No recent activity.")
        activity.add(self.activity, 1)
        activity.add(self.no_activity)
        layout.addWidget(activity, 1)
        self.set_activity([])

    def _status_card(self, title: str, rows: tuple[tuple[str, str], ...]) -> fluent.Card:
        card = fluent.Card(self, title=title)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        for index, (key, label) in enumerate(rows):
            grid.addWidget(muted_label(label, wrap=False), index, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(self._status_field(key), index, 1)
        card.add_layout(grid)
        card.body.addStretch(1)
        return card

    def _status_field(self, key: str) -> QWidget:
        field = QWidget(self)
        row = QHBoxLayout(field)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        dot = dot_label("neutral", field)
        value = plain_label("Checking…", wrap=True, selectable=True, parent=field)
        row.addWidget(dot)
        row.addWidget(value, 1)
        self.status_values[key] = (dot, value)
        return field

    def fluent_text_size_changed(self) -> None:
        """The column of the times is as wide as its text size makes it, unless the person gave it a width."""
        before, self._when_for = self._when_for, fluent.theme().text_scale
        if self.activity.columnWidth(0) == round(160 * before / 100):
            self.activity.setColumnWidth(0, fluent.scaled(160))

    def set_summary(self, summary: vm.DashboardSummary) -> None:
        for key in self.counts:
            self.counts[key].value.setText(str(getattr(summary, key)))

    def set_status_rows(self, rows: list[vm.StatusRow]) -> None:
        for row in rows:
            if row.key in self.status_values:
                dot, value = self.status_values[row.key]
                set_dot(dot, row.level)
                value.setText(row.value)

    def status_text(self, key: str) -> str:
        return self.status_values[key][1].text()

    def set_activity(self, items: list[vm.ActivityItem]) -> None:
        self.activity.clear()
        for item in items:
            entry = QTreeWidgetItem([item.when, item.text])
            if item.remote:
                entry.setIcon(1, status_dot("active"))
            self.activity.addTopLevelItem(entry)
        self.activity.setVisible(bool(items))
        self.no_activity.setVisible(not items)

    def activity_texts(self) -> list[str]:
        return [self.activity.topLevelItem(i).text(1) for i in range(self.activity.topLevelItemCount())]
