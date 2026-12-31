"""TerminalTab: the content of one tab: one terminal, or several in panes.

A tab starts with one pane (``TerminalPane``). Splitting a pane puts a new
one to its right or below it and gives each half of the room. The panes of
a tab form a tree of splitters, as in Windows Terminal: a split has two
sides, and each side is a pane or another split. Closing a pane gives its
room to the other side of its split. Every pane is a terminal of its own,
with its own program on its own pseudo-terminal; closing a pane hangs up on
its program exactly as closing a tab does (``TerminalPane.shutdown``).

One pane is the current one: the pane the keyboard goes to, the one the
commands of the window act on (copy, paste, find, zoom) and the one the tab
takes its title and its colours from. It follows the keyboard focus (a
click into a pane, Alt with an arrow key) and is the pane that is framed
while the tab has more than one.

The lines between panes are the handles of the splitters, one pixel wide
(Qt gives so thin a handle a wider strip to take hold of): they are dragged
with the pointer and moved from the keyboard with ``move_border``. A line
is drawn half-way between the background and the text colour of the current
terminal, so it shows on every colour scheme, dark or light, under every
theme (on the Boswas schemes with at least 3:1, in the contrast themes too).
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QSplitter, QVBoxLayout, QWidget
from shiboken6 import isValid

import boswas_fluent as fluent

from .pane import FRAME, SessionFactory, TerminalPane

RIGHT, DOWN = Qt.Orientation.Horizontal, Qt.Orientation.Vertical      # where the new pane of a split goes
DIRECTIONS = ("left", "right", "up", "down")
HANDLE = 1                       # logical pixels of the line between two panes
SPLIT_COLS, SPLIT_ROWS = 10, 3   # the smallest terminal a split may leave on each side
TOO_SMALL = "This pane is too small to be split."
RESIZE_PARTS = 20                # a step of ``move_border`` is this part of the split (5 %, as Windows Terminal's)


class TerminalTab(QWidget):
    changed = Signal()                   # its title, marks, colours, panes or current pane changed
    close_requested = Signal()           # the program of the last pane ended: the tab should go (nothing to ask)
    pane_close_asked = Signal(object)    # the user wants this pane closed (the window asks when a program runs)
    settings_requested = Signal()

    def __init__(self, store, profile_id: str, *, directory: str = "", fallback_directory: str = "",
                 command: list[str] | None = None, title: str = "", session_factory: SessionFactory | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.session_factory = session_factory
        self.active = False              # the tab is the one on screen
        self._closed = False
        self._changing = False           # the tree is being rebuilt: the focus that moves meanwhile means nothing
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.root = self._splitter(RIGHT)
        layout.addWidget(self.root)
        self._current = self._pane(profile_id, directory=directory, fallback_directory=fallback_directory,
                                   command=command, title=title)
        self._recent: list[TerminalPane] = [self._current]      # every pane, in the order they were current
        self.root.addWidget(self._current)
        self._place()
        QApplication.instance().focusChanged.connect(self._focus_changed)

    # --- the panes ---
    def _splitter(self, orientation: Qt.Orientation) -> QSplitter:
        splitter = QSplitter(orientation, self)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(HANDLE)
        return splitter

    def _pane(self, profile_id: str, **options) -> TerminalPane:
        pane = TerminalPane(self.store, profile_id, session_factory=self.session_factory, parent=self, **options)
        pane.changed.connect(self._pane_changed)
        # Not from inside the signal of the session that just ended.
        pane.close_requested.connect(lambda p=pane: QTimer.singleShot(0, lambda: self._ended(p)))
        pane.close_asked.connect(lambda p=pane: self.pane_close_asked.emit(p))
        pane.split_requested.connect(lambda orientation, p=pane: self.split(orientation, p))
        pane.settings_requested.connect(self.settings_requested)
        pane.set_active(self.active)
        return pane

    def _pane_changed(self) -> None:
        self.update()                    # the lines between the panes have the colours of the current one
        self.changed.emit()

    def panes(self) -> list[TerminalPane]:
        """The panes in reading order: left before right and top before bottom, split by split."""
        return self._below(self.root)

    def _below(self, node: QWidget) -> list[TerminalPane]:
        if isinstance(node, TerminalPane):
            return [node]
        found: list[TerminalPane] = []
        if isinstance(node, QSplitter):
            for index in range(node.count()):
                found += self._below(node.widget(index))
        return found

    def current_pane(self) -> TerminalPane:
        return self._current

    def _set_current(self, pane: TerminalPane) -> None:
        if pane is self._current:
            return
        self._current = pane
        self._recent.remove(pane)
        self._recent.append(pane)
        self._place()
        self.changed.emit()

    def _place(self) -> None:
        """Tell every pane where it is and which one is the current one."""
        panes = self.panes()
        for number, pane in enumerate(panes, 1):
            pane.set_place(number, len(panes), pane is self._current)
        self.update()

    def _focus_changed(self, _old: QWidget | None, new: QWidget | None) -> None:
        if self._closed or self._changing or new is None:
            return
        pane = self._pane_of(new)
        if pane is not None:
            self._set_current(pane)

    def _pane_of(self, widget: QWidget | None) -> TerminalPane | None:
        """The pane of this tab that ``widget`` is in, if it is in one."""
        while widget is not None and widget is not self:
            if isinstance(widget, TerminalPane):
                return widget if widget in self._recent else None
            widget = widget.parentWidget()
        return None

    def focus_current(self) -> None:
        """Give the keyboard to the current pane."""
        self._current.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _focus_inside(self) -> QWidget | None:
        """The widget of this tab that has the keyboard, or gets it when the window does."""
        widget = self.window().focusWidget()
        return widget if widget is not None and self.isAncestorOf(widget) else None

    # --- splitting ---
    def can_split(self, orientation: Qt.Orientation, pane: TerminalPane | None = None) -> bool:
        """Whether ``pane`` (the current one) has room for two terminals of the smallest size."""
        pane = pane or self._current
        if not pane.isVisible():
            return True                              # not laid out yet: there is nothing to measure
        least = pane.view.size_for(SPLIT_COLS, SPLIT_ROWS)
        if orientation == RIGHT:
            return pane.width() >= 2 * (least.width() + 2 * FRAME) + HANDLE
        return pane.height() >= 2 * (least.height() + 2 * FRAME) + HANDLE

    def split(self, orientation: Qt.Orientation, pane: TerminalPane | None = None) -> TerminalPane | None:
        """Put a new pane to the right of ``pane`` (``RIGHT``) or below it (``DOWN``); without one, of the
        current pane. Each gets half of the room.

        The new pane is a terminal of its own with the profile of the pane it comes from. It starts where
        that pane's program is now, as a new tab starts in the directory of the current tab (where the
        terminal cannot know that: where the pane was started), has its text size and gets the keyboard.
        Returns it, or None when the pane is too small to be halved.
        """
        origin = pane or self._current
        if self._closed or origin not in self._recent:
            return None
        if not self.can_split(orientation, origin):
            origin.info.set_action(None)
            origin.info.show_message("info", TOO_SMALL)
            return None
        if origin.info.isVisible() and origin.info.message() == TOO_SMALL:
            origin.info.dismiss()                    # it has the room now
        new = self._pane(origin.profile_id, directory=origin.current_directory() or origin.directory,
                         fallback_directory=origin.fallback_directory, title=origin.fixed_title)
        new.view.set_zoom(origin.view.zoom())
        focused = self._focus_inside() is not None
        self._changing = True
        try:
            parent = origin.parentWidget()
            if parent.count() == 1:                  # the only pane of the tab: the root takes the second
                parent.setOrientation(orientation)
                parent.addWidget(new)
                self._halve(parent)
            else:                                    # one side of a split: a split of its own takes its place
                sizes = parent.sizes()
                inner = self._splitter(orientation)
                parent.replaceWidget(parent.indexOf(origin), inner)
                inner.addWidget(origin)
                inner.addWidget(new)
                parent.setSizes(sizes)
                self._halve(inner)
                origin.show()
            new.show()
            self._recent.append(new)
            self._current = new
            self._place()
        finally:
            self._changing = False
        if focused or self.isVisible():
            self.focus_current()
        self.changed.emit()
        return new

    @staticmethod
    def _halve(splitter: QSplitter) -> None:
        total = sum(splitter.sizes())
        splitter.setSizes([total // 2, total - total // 2] if total > 1 else [1, 1])

    # --- closing ---
    def close_pane(self, pane: TerminalPane) -> bool:
        """Take ``pane`` out of the tab and hang up on its program. The other side of its split takes the
        room, and the keyboard if the pane had it. The last pane is not closed here: it goes with its tab.
        True when the pane was closed."""
        if self._closed or pane not in self._recent or len(self._recent) < 2:
            return False
        focus = self._focus_inside()
        self._changing = True
        try:
            splitter = pane.parentWidget()
            other = splitter.widget(1 - splitter.indexOf(pane))
            pane.shutdown()
            self._recent.remove(pane)
            if pane is self._current:
                inside = self._below(other)
                self._current = next(each for each in reversed(self._recent) if each in inside)
                self._recent.remove(self._current)
                self._recent.append(self._current)
            pane.setParent(None)
            pane.deleteLater()
            self._join(splitter, other)
            self._place()
        finally:
            self._changing = False
        if focus is not None:
            kept = isValid(focus) and self._pane_of(focus) is not None and focus.isVisible()
            if kept:
                focus.setFocus(Qt.FocusReason.OtherFocusReason)
            else:
                self.focus_current()
        self.changed.emit()
        return True

    def _join(self, splitter: QSplitter, only: QWidget) -> None:
        """``splitter`` has lost one side: what is left of it takes its place in the tree."""
        if splitter is self.root:
            if isinstance(only, QSplitter):          # the other side was a split: it is the root now
                layout = self.layout()
                layout.removeWidget(splitter)
                layout.addWidget(only)
                self.root = only
                splitter.setParent(None)
                splitter.deleteLater()
                only.show()
            return
        parent = splitter.parentWidget()
        sizes = parent.sizes()
        parent.replaceWidget(parent.indexOf(splitter), only)
        parent.setSizes(sizes)
        splitter.setParent(None)
        splitter.deleteLater()
        only.show()

    def _ended(self, pane: TerminalPane) -> None:
        """The program of ``pane`` ended and its profile closes it then."""
        if self._closed or pane not in self._recent:
            return
        if len(self._recent) == 1:
            self.close_requested.emit()
        else:
            self.close_pane(pane)

    def shutdown(self) -> None:
        """The tab is going away: hang up on the program of every pane."""
        if self._closed:
            return
        self._closed = True
        try:
            QApplication.instance().focusChanged.disconnect(self._focus_changed)
        except (AttributeError, RuntimeError, TypeError):
            pass
        for pane in self.panes():
            pane.shutdown()

    # --- from pane to pane ---
    def _box(self, pane: TerminalPane) -> QRect:
        return QRect(pane.mapTo(self, QPoint(0, 0)), pane.size())

    def neighbour(self, direction: str, pane: TerminalPane | None = None) -> TerminalPane | None:
        """The pane next to ``pane`` (the current one) on its ``left`` or ``right``, ``up`` or ``down``: the
        nearest one that lies beside it; of several equally near, the one that was the current one last."""
        origin = pane or self._current
        box = self._box(origin)
        best, best_key = None, None
        for other in self.panes():
            if other is origin:
                continue
            rect = self._box(other)
            if direction in ("left", "right"):
                gap = box.left() - rect.left() - rect.width() if direction == "left" else \
                    rect.left() - box.left() - box.width()
                shared = min(box.bottom(), rect.bottom()) - max(box.top(), rect.top())
            else:
                gap = box.top() - rect.top() - rect.height() if direction == "up" else \
                    rect.top() - box.top() - box.height()
                shared = min(box.right(), rect.right()) - max(box.left(), rect.left())
            if gap < 0 or shared < 0:
                continue
            key = (gap, -self._recent.index(other))
            if best_key is None or key < best_key:
                best, best_key = other, key
        return best

    def focus_neighbour(self, direction: str) -> bool:
        """Make the pane in a direction the current one and give it the keyboard; False when there is none."""
        target = self.neighbour(direction)
        if target is None:
            return False
        self._set_current(target)
        self.focus_current()
        return True

    def border(self, direction: str, pane: TerminalPane | None = None) -> QSplitter | None:
        """The split whose line is moved to resize ``pane`` (the current one) ``left`` or ``right``, ``up`` or
        ``down``: the nearest split around the pane whose sides lie in that direction (side by side for left
        and right), as in Windows Terminal. None when the pane is in no such split."""
        orientation = RIGHT if direction in ("left", "right") else DOWN
        splitter = (pane or self._current).parentWidget()
        while isinstance(splitter, QSplitter) and (splitter.orientation() != orientation or splitter.count() < 2):
            splitter = splitter.parentWidget()
        return splitter if isinstance(splitter, QSplitter) else None

    def move_border(self, direction: str, pane: TerminalPane | None = None) -> bool:
        """Resize ``pane`` (the current one): move the line of ``border(direction)`` that way by a twentieth
        of the split, as far as both sides keep their smallest size. False when there is no such line or it
        cannot move further."""
        splitter = self.border(direction, pane)
        if splitter is None:
            return False
        sizes = splitter.sizes()
        total = sum(sizes)
        step = max(1, total // RESIZE_PARTS)
        first = sizes[0] + (-step if direction in ("left", "up") else step)
        first = max(0, min(first, total))
        splitter.setSizes([first, total - first])          # Qt keeps each side at its smallest size or above
        return splitter.sizes() != sizes

    # --- what the window shows of the tab ---
    def title(self) -> str:
        return self._current.title()

    def set_fixed_title(self, title: str) -> None:
        """A title for the tab that its programs cannot change ('' gives the tab its own back). Every pane
        keeps it, so the tab is called the same whichever pane is the current one."""
        for pane in self.panes():
            pane.set_fixed_title(title)

    @property
    def indicator(self) -> str:
        """What happened in the tab while it was not shown: "bell" before "activity", "" for nothing."""
        marks = {pane.indicator for pane in self._recent}
        return "bell" if "bell" in marks else "activity" if "activity" in marks else ""

    def set_active(self, active: bool) -> None:
        self.active = active
        for pane in self.panes():
            pane.set_active(active)

    def busy(self) -> list[str]:
        """The programs that run in the foreground of its terminals (not the shells themselves)."""
        return [name for name in (pane.is_busy() for pane in self.panes()) if name]

    def line_colour(self) -> QColor:
        """The colour of the lines between the panes (see the module text)."""
        view = self._current.view
        return QColor(fluent.blend(view.background().name(), view.foreground().name(), 0.5))

    def paintEvent(self, _event) -> None:
        if len(self._recent) > 1:
            # What shows through the handles of the splitters: the lines between the panes.
            QPainter(self).fillRect(self.rect(), self.line_colour())
