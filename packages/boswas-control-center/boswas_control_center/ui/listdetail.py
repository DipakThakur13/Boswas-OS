"""A list with the details of its selected row: side by side when there is room, the details below otherwise.

The Software Center's Installed and Linux Packages tabs show a list and a detail card of a fixed width. Side by
side in a narrow window (a small screen, 200 % scale, a window snapped to half the screen) the list got what was
left, about 100 pixels, and every name read "F…". ListDetail keeps at least LIST_MIN pixels for the list: when
the list and the card do not both fit, the card goes below the list and takes its full width, as the pages of
Settings do in a narrow window, and selecting a row scrolls the page to the card.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QBoxLayout, QScrollArea, QWidget

QWIDGETSIZE_MAX = (1 << 24) - 1


class ListDetail(QWidget):
    LIST_MIN = 340              # the list never gets less than this beside the card
    SPACING = 14

    def __init__(self, view: QWidget, detail: QWidget, detail_width: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.view, self.detail, self.detail_width = view, detail, detail_width
        view.setParent(self)
        detail.setParent(self)
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(self.SPACING)
        self.box.addWidget(view, 1)
        self.box.addWidget(detail, 0, Qt.AlignmentFlag.AlignTop)
        self.stacked: bool | None = None
        self.arrange(False)

    def threshold(self) -> int:
        """The narrowest width at which the list and the card stand side by side."""
        return self.LIST_MIN + self.SPACING + self.detail_width

    def arrange(self, stacked: bool) -> None:
        if stacked == self.stacked:
            return
        self.stacked = stacked
        if stacked:
            self.box.setDirection(QBoxLayout.Direction.TopToBottom)
            self.detail.setMinimumWidth(0)
            self.detail.setMaximumWidth(QWIDGETSIZE_MAX)
            self.box.setAlignment(self.detail, Qt.AlignmentFlag(0))
        else:
            self.box.setDirection(QBoxLayout.Direction.LeftToRight)
            self.detail.setFixedWidth(self.detail_width)
            self.box.setAlignment(self.detail, Qt.AlignmentFlag.AlignTop)

    def reveal_detail(self) -> None:
        """Below the list the card may be out of sight: scroll the page so that it can be seen."""
        if not self.stacked or not self.detail.isVisible():
            return
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None and parent.widget() is not None and parent.widget().isAncestorOf(self.detail):
            parent.ensureWidgetVisible(self.detail, 0, 16)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.arrange(self.width() < self.threshold())
