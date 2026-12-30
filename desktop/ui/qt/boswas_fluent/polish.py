"""What a style sheet cannot do for standard widgets: popups with round corners, row heights, the focus ring.

``Polisher`` is installed once by ``fluent.apply``. It is an event filter
on every widget of the application, and looks at these events only:

* **Polish** (a widget is about to be shown for the first time): menus,
  combo box popups and tool tips get a translucent window so the 8 px
  corners of the style sheet are really round; item views lay their rows
  out again, because Qt measures rows before the style sheet is known;
  tables get the Fluent row height and a header that does not turn bold;
  trees get ``TreeItemDelegate`` (one selection pill per row); spin boxes
  get the text inset of a text box.
* **KeyPress** of a navigation key and **MouseButtonPress**: they decide
  whether the focus ring is shown. As in WinUI, the ring follows keyboard
  focus only; a click never draws it.
* **Resize** (and Polish) of an icon-only tool button: its corners become half its height, so icon
  buttons are circles (``round_icon_button``).
* **Wheel** over a combo box, or over a spin box or slider without the
  keyboard focus: as in WinUI, the wheel scrolls the page under the pointer
  and never changes the value (``scrolls_page``). Qt changes the value and
  reports it as the user's choice, so scrolling a settings page over
  "Refresh rate" switched a 120 Hz screen to 60 Hz (Dell G15 5520,
  3.0~alpha1). The list of an open combo box still scrolls (it is a
  widget of its own).

While Boswas glass is on (``glass.py``), ``GlassPainter`` paints under the
style sheet: menus, combo box lists and tool tips are acrylic glass (the
backdrop of their window under the flyout tint, an inner glow; the style
sheet draws their outline with its white top edge on it), and a dialog that
is a window of its own (``QDialog``: message boxes, file dialogs) shows the
backdrop like a FluentWindow.

``FocusRing`` is the ring itself: one small transparent widget, moved
around the widget (or the row, or the tab) that has the keyboard focus.
It is 2 px in the ``focus`` token colour with a 1 px inner line in the
page colour, so it is visible on every surface of both schemes. Text
boxes show focus with their accent underline instead and get no ring.

The filter is put on each widget by the application's style (``PolishingStyle``,
Fusion under a proxy), whose ``polish`` Qt calls for every widget while it
handles the widget's Polish event (the Polish work is done there too), and
not on the application: an application event
filter written in Python also sees the objects that are not widgets, and
PySide6 6.8 crashes when it meets one of Qt Quick's for the first time
inside such a filter (making the Python wrapper sets a property, whose
event comes back into the filter for the same half-made wrapper). Every
page with a web view (Qt WebEngine draws through Qt Quick) crashed as
soon as the view took the focus: the Boswas Store's Web page.

A widget can say where its ring goes by defining
``fluent_focus_rect() -> (host_widget, QRect)``; setting the dynamic
property ``fluentFocusRing`` to False turns the ring off for it.

**A tool tip is text.** Qt lays a tool tip out as markup when it looks
like markup, and most tool tips of an application hold text that came from
outside it: a file's name, a process's command line, the title a program
gave its terminal tab, a track, an event, a note in a document. Such a
text could make itself a heading, or name a picture for Qt to load. So the
tip's label is given the plain text format when it is polished, which is
before Qt gives it its text: every tool tip of an application on the
toolkit shows its text as it is, with its line breaks, whoever set it and
through whichever call (``setToolTip``, an item's ``ToolTipRole``,
``QToolTip.showText``). No tool tip of the toolkit or of the applications
uses markup, and none may escape its text for the tip: the escapes would
be shown. (``fluent.Label`` shows its text as it is for the same reason.)

**A change of the text size under open windows** (Accessibility > Text
size, ``follow_text_size``): the application's font and the style sheet
follow by themselves, tables are polished again (their rows and the
columns nobody gave a width take the new size, in both directions), and a
plain text box counts the lines it shows again (its scroll bar). What a
widget took from the theme once, when it was built, it takes again in
``fluent_text_size_changed()``: the theme manager calls that method of every
widget that defines it, children before their parents, once for each
change. No widget is connected to anything for it, so nothing is left behind
when a widget is destroyed, and a widget without the method costs a look
into a table of classes. When all were told, the widgets that are not shown
(the pages of a stack that are not the current one) are laid out, which Qt
does by itself only for those that are shown: a page asks for the room of
the new size before it is opened again, and a scroll area in it gives what
it scrolls the height of the new size.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QLinearGradient, QPainter, QPainterPath, QPen, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import (QAbstractItemView, QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication,
                               QComboBox, QDateTimeEdit, QDialog, QLabel, QLayout, QLineEdit, QMenu,
                               QPlainTextEdit, QProxyStyle, QPushButton, QScrollArea, QScrollBar, QStyle, QStyledItemDelegate,
                               QStyleOptionViewItem, QTabBar, QTableView, QTextEdit, QToolButton, QTreeView, QWidget)
from shiboken6 import isValid

from . import theming as _theme

RING_WIDTH = 2           # logical pixels of the ring; one more for the inner line
_OUTSET = RING_WIDTH + 1
_NAVIGATION_KEYS = frozenset({
    Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right,
    Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Space, Qt.Key.Key_F6,
})
_TEXT_INPUTS = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)
_TABLE_ROW_HEIGHT_UNITS = 9          # 36 px rows, as in a WinUI list
_SPIN_TEXT_INSET = 8                 # with the editor's own 2 px: the 10 px inset of a text box
TEXT_SIZE_HOOK = "fluent_text_size_changed"
# What a class of widgets does when the text size changes, looked up once per class: (it defines the hook,
# it is an item view, it is a plain text box).
_follows: dict[type, tuple[bool, bool, bool]] = {}


class FocusRing(QWidget):
    """The keyboard focus visual. One instance per application, owned by the Polisher."""

    def __init__(self) -> None:
        super().__init__(None)
        self.setObjectName("fluentFocusRing")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.target: QWidget | None = None
        self._watched: list[QObject] = []
        self._sync = QTimer(self)
        self._sync.setSingleShot(True)
        self._sync.setInterval(0)
        self._sync.timeout.connect(self.place)
        self.hide()

    def attach(self, target: QWidget | None) -> None:
        """Show the ring around ``target`` (or hide it when the widget takes none)."""
        self.detach()
        if target is None or not wants_ring(target):
            return
        self.target = target
        self._watch(target)
        if isinstance(target, QAbstractScrollArea):
            self._watch(target.viewport())
        target.destroyed.connect(self._target_destroyed)
        self.place()

    def _watch(self, obj: QObject) -> None:
        obj.installEventFilter(self)
        self._watched.append(obj)

    def detach(self) -> None:
        for obj in self._watched:
            try:
                obj.removeEventFilter(self)
            except RuntimeError:              # already deleted
                pass
        self._watched.clear()
        if self.target is not None:
            try:
                self.target.destroyed.disconnect(self._target_destroyed)
            except (RuntimeError, TypeError):
                pass
        self.target = None
        self._sync.stop()
        self.hide()
        self.setParent(None)

    def _target_destroyed(self, _obj: QObject | None = None) -> None:
        self._watched.clear()
        self.target = None
        self.hide()
        self.setParent(None)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.Paint, QEvent.Type.Move, QEvent.Type.Resize):
            self._sync.start()
        elif kind == QEvent.Type.Hide and obj is self.target:
            self.hide()
        elif kind == QEvent.Type.Show and obj is self.target:
            self._sync.start()
        return False

    def place(self) -> None:
        """Put the ring where the target is now."""
        target = self.target
        if target is None:
            return
        try:
            host, rect = focus_rect(target)
        except RuntimeError:                  # the widget was deleted under us
            self._target_destroyed()
            return
        if host is None or not target.isVisible() or rect.isEmpty():
            self.hide()
            return
        geometry = rect.adjusted(-_OUTSET, -_OUTSET, _OUTSET, _OUTSET).intersected(host.rect())
        if self.parentWidget() is not host:
            self.setParent(host)
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        if not self.isVisible():
            self.show()
            self.raise_()

    def paintEvent(self, _event) -> None:
        theme = _theme.current_theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        half = RING_WIDTH / 2
        outer = QRectF(self.rect()).adjusted(half, half, -half, -half)
        # Around a pill (a push button, NEW ERA) the ring is a pill too.
        pill = isinstance(self.target, QPushButton)
        radius = outer.height() / 2 if pill else theme.radius("control") + 2
        painter.setPen(QPen(_theme.qcolor("focus", theme), RING_WIDTH))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(outer, radius, radius)
        inner = QRectF(self.rect()).adjusted(RING_WIDTH + 0.5, RING_WIDTH + 0.5, -RING_WIDTH - 0.5, -RING_WIDTH - 0.5)
        painter.setPen(QPen(_theme.qcolor("background", theme), 1))
        painter.drawRoundedRect(inner, max(radius - RING_WIDTH, 1), max(radius - RING_WIDTH, 1))


def wants_ring(widget: QWidget) -> bool:
    """Whether the keyboard focus of ``widget`` is shown with the ring."""
    if widget.isWindow() or widget.property("fluentFocusRing") is False:
        return False
    if isinstance(widget, _TEXT_INPUTS) or (isinstance(widget, QComboBox) and widget.isEditable()):
        return False
    if isinstance(widget, QAbstractScrollArea) and not isinstance(widget, QAbstractItemView):
        return False
    window = widget.window()
    if window is not None and window.windowType() in (Qt.WindowType.Popup, Qt.WindowType.ToolTip):
        return False
    return True


def focus_rect(widget: QWidget) -> tuple[QWidget | None, QRect]:
    """Where the ring of ``widget`` goes: the widget that hosts the ring and a rectangle in its coordinates."""
    custom = getattr(widget, "fluent_focus_rect", None)
    if callable(custom):
        return custom()
    if isinstance(widget, QAbstractItemView):
        index = widget.currentIndex()
        if index.isValid():
            if widget.selectionBehavior() == QAbstractItemView.SelectionBehavior.SelectRows:
                rect = QRect()
                model = widget.model()
                for column in range(model.columnCount(index.parent())):
                    rect = rect.united(widget.visualRect(index.siblingAtColumn(column)))
            else:
                rect = widget.visualRect(index)
            if not rect.isEmpty():
                return widget.viewport(), rect.adjusted(_OUTSET, _OUTSET, -_OUTSET, -_OUTSET)
        return widget.viewport(), widget.viewport().rect().adjusted(_OUTSET, _OUTSET, -_OUTSET, -_OUTSET)
    if isinstance(widget, QTabBar) and widget.currentIndex() >= 0:
        return widget, widget.tabRect(widget.currentIndex()).adjusted(_OUTSET, _OUTSET, -_OUTSET, -_OUTSET)
    return widget.parentWidget(), widget.geometry()


class GlassPainter(QObject):
    """Paints acrylic glass under popups and the backdrop under dialog windows, while glass is on.

    It filters the Paint event of the widgets ``polish_widget`` gave it and paints before the widget
    paints itself (the style sheet then draws the outline and the items on top).
    """

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Paint and isinstance(obj, QWidget):
            from . import glass
            if glass.enabled():
                kind = obj.property("_fluentGlass")
                if kind == "popup":
                    paint_popup_glass(obj)
                elif kind == "window":
                    painter = QPainter(obj)
                    glass.paint_backdrop(painter, obj, event.rect())
        return False


def popup_frame(widget: QWidget) -> tuple[QRectF, float]:
    """The rounded outline the style sheet draws for a popup: (rectangle, radius)."""
    theme = _theme.current_theme()
    if widget.inherits("QTipLabel"):
        return QRectF(widget.rect()), float(theme.radius("tooltip"))
    if widget.inherits("QComboBoxPrivateContainer"):
        view = widget.findChild(QAbstractItemView)
        if view is not None:
            return QRectF(view.geometry()), float(theme.radius("flyout"))
    return QRectF(widget.rect()), float(theme.radius("flyout"))


def paint_popup_glass(widget: QWidget) -> None:
    """Acrylic glass inside the outline of a popup: its window's backdrop, the flyout tint, an inner glow."""
    from . import glass
    box, radius = popup_frame(widget)
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    painter.setClipPath(path)
    if not glass.paint_backdrop(painter, widget, box):
        painter.fillRect(box, _theme.qcolor("flyout"))
    painter.fillRect(box, _theme.qcolor("glass-flyout"))
    glow = QLinearGradient(box.topLeft(), box.topLeft() + QPointF(0, min(box.height(), 32.0)))
    colour = _theme.qcolor("glass-glow")
    glow.setColorAt(0, colour)
    colour.setAlpha(0)
    glow.setColorAt(1, colour)
    painter.fillRect(box, glow)
    painter.end()


def scrolls_page(widget: QObject) -> bool:
    """Whether the wheel over ``widget`` goes to the page instead of changing its value (see the module text).

    Combo boxes never take the wheel; spin boxes and sliders only while they have the keyboard focus (a click
    or Tab first). Scroll bars, item views and everything else keep their own wheel.
    """
    if isinstance(widget, QComboBox):
        return True
    if isinstance(widget, QAbstractSlider) and not isinstance(widget, QScrollBar):
        return not widget.hasFocus()
    if isinstance(widget, QAbstractSpinBox):
        return not widget.hasFocus()
    return False


def page_under(widget: QWidget) -> QAbstractScrollArea | None:
    """The nearest scrolling page that holds ``widget``, if any."""
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QAbstractScrollArea):
            return parent
        if parent.isWindow():
            return None
        parent = parent.parentWidget()
    return None


def pass_wheel_to_page(widget: QWidget, event: QWheelEvent) -> None:
    """Give the page that holds ``widget`` the wheel event that arrived at ``widget`` (nothing, without one)."""
    page = page_under(widget)
    if page is None:
        return
    viewport = page.viewport()
    position = QPointF(viewport.mapFromGlobal(event.globalPosition().toPoint()))
    forwarded = QWheelEvent(position, event.globalPosition(), event.pixelDelta(), event.angleDelta(),
                            event.buttons(), event.modifiers(), event.phase(), event.inverted(), event.source(),
                            event.pointingDevice())
    QApplication.sendEvent(viewport, forwarded)


def round_icon_button(button: QToolButton) -> None:
    """An icon-only tool button is round (NEW ERA: icon buttons are circles): its corners are half its height.

    A style sheet cannot say "half of the widget's own size", so the button gets the property ``fluentRadius``
    (half its height, 8 to 32) when it is polished and when its size changes, and the application style sheet
    rounds each radius (qss.ROUND_ICON_BUTTONS). Buttons that show text keep the control radius.
    """
    if button.text() and button.toolButtonStyle() != Qt.ToolButtonStyle.ToolButtonIconOnly:
        return
    from .qss import ROUND_RADII
    radius = min(max(min(button.width(), button.height()) // 2, ROUND_RADII.start), ROUND_RADII.stop - 1)
    if button.property("fluentRadius") == str(radius):
        return
    button.setProperty("fluentRadius", str(radius))
    style = button.style()
    style.unpolish(button)
    style.polish(button)
    button.update()


class PolishingStyle(QProxyStyle):
    """Fusion, which also gives every widget it polishes to the Polisher (see the module text)."""

    def __init__(self, polisher: "Polisher") -> None:
        super().__init__("Fusion")
        self.polisher: Polisher | None = polisher

    def polish(self, target):
        result = super().polish(target)
        if isinstance(target, QWidget) and self.polisher is not None:
            self.polisher.adopt(target)
        return result


class Polisher(QObject):
    """The event filter of every widget described in the module text."""

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self._app = app
        self.keyboard = False             # the last input that moved focus came from the keyboard
        self.glass = GlassPainter(self)
        self.ring = FocusRing()
        self._deferred = QTimer(self)
        self._deferred.setSingleShot(True)
        self._deferred.setInterval(0)
        self._deferred.timeout.connect(self._show_ring)
        self.style = PolishingStyle(self)   # setting it polishes the widgets that exist already
        app.setStyle(self.style)
        app.focusChanged.connect(self._focus_changed)

    def adopt(self, widget: QWidget) -> None:
        """Polish ``widget`` and filter its events (the style calls this for every widget it polishes).

        Qt polishes a widget while it handles the widget's Polish event, after the event filters: this
        is the Polish of the module text. It may come again (a new style sheet): every step is idempotent.
        """
        widget.installEventFilter(self)   # installing it again changes nothing
        polish_widget(widget)
        if isinstance(widget, QToolButton):
            round_icon_button(widget)
        glass_kind = widget.property("_fluentGlass")
        if glass_kind and not widget.property("_fluentGlassFilter"):
            widget.setProperty("_fluentGlassFilter", True)
            widget.installEventFilter(self.glass)

    def remove(self) -> None:
        self.style.polisher = None
        try:
            for widget in self._app.allWidgets():
                widget.removeEventFilter(self)
            self._app.focusChanged.disconnect(self._focus_changed)
        except (RuntimeError, TypeError):
            pass
        self.ring.detach()
        self.ring.deleteLater()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.Resize and isinstance(obj, QToolButton):
            round_icon_button(obj)
        elif kind == QEvent.Type.KeyPress:
            if event.key() in _NAVIGATION_KEYS and not self.keyboard:
                self.keyboard = True
                self._deferred.start()
        elif kind == QEvent.Type.MouseButtonPress:
            if self.keyboard:
                self.keyboard = False
                self.ring.detach()
        elif kind == QEvent.Type.Wheel and isinstance(obj, QWidget) and scrolls_page(obj):
            pass_wheel_to_page(obj, event)
            return True
        return False

    def _focus_changed(self, _old: QWidget | None, new: QWidget | None) -> None:
        if self.keyboard and new is not None:
            self.ring.attach(new)
        else:
            self.ring.detach()

    def _show_ring(self) -> None:
        widget = QApplication.focusWidget()
        if self.keyboard and widget is not None and self.ring.target is not widget:
            self.ring.attach(widget)


def follow_text_size(app: QApplication) -> int:
    """Tell the widgets of ``app`` that the text size changed; returns how many were told.

    Every widget that defines ``fluent_text_size_changed()`` is called once, the children of a widget
    before the widget itself, so that one which measures its children (a bar that fits its buttons, a
    dialog that places its card) finds them at the new size. The theme is the new one already, and so
    are the application's font and style sheet; ``ThemeManager.changed`` is emitted afterwards. A method
    that raises is reported (``sys.excepthook``) and the other widgets still follow. No widget has been
    laid out again when its method is called (one that measures a layout says ``layout().activate()``
    first); the widgets that are not shown are laid out when all have been told.
    """
    told = 0
    for top in app.topLevelWidgets():
        if top.parentWidget() is not None:
            continue                          # a dialog or a popup of a window: reached through its parent
        family = top.findChildren(QWidget)    # parents before their children
        family.reverse()
        family.append(top)
        unseen = []
        for widget in family:
            kind = type(widget)
            follows = _follows.get(kind)
            if follows is None:
                follows = _follows[kind] = (callable(getattr(kind, TEXT_SIZE_HOOK, None)),
                                            issubclass(kind, QAbstractItemView), issubclass(kind, QPlainTextEdit))
            if not widget.isVisible():
                unseen.append(widget)
            if follows[1]:
                # Its rows and columns once more: when the style sheet was set, the view was polished
                # while its headers still had the font of the old size, which held their sections up.
                polish_widget(widget)
            elif follows[2]:
                # Qt lays the text out in the new font and leaves the scroll bar as it was: it counts the
                # lines that fit, and with larger text the last lines could not be scrolled to until the
                # box was resized. A resize to the size it has makes Qt count again (the place stays).
                view = widget.viewport()
                QApplication.sendEvent(view, QResizeEvent(view.size(), view.size()))
            if not follows[0]:
                continue
            try:
                getattr(widget, TEXT_SIZE_HOOK)()
                told += 1
            except Exception:                 # one widget's mistake does not keep the others at the old size
                sys.excepthook(*sys.exc_info())
        # Qt lays a visible widget out again by itself. One that is not shown (the page of a stack that is
        # not the current one) it leaves until it is shown, and the layouts nested in it went on saying the
        # sizes of the old text size: the page asked for that room, and its stack with it. They are laid
        # out here, as Qt does it for the others, and after every widget was told: a label keeps the size
        # it asked for at its first measure (QLabel counts its least width in, and does not measure again
        # when that changes), so one measured before its row gave it the least width of the new size kept
        # the width of the old one.
        for widget in unseen:
            if isValid(widget) and not widget.isVisible():
                layout = widget.layout()
                if isinstance(layout, QLayout):
                    layout.invalidate()
                    layout.activate()
                if isinstance(widget, QScrollArea):
                    # It gives the widget it scrolls the height that widget asks for when it is told that the
                    # layout changed, which Qt tells only what is shown: the cards of a settings page that
                    # was not open shared the height they had needed at the smaller text size.
                    QApplication.sendEvent(widget, QEvent(QEvent.Type.LayoutRequest))
    return told


def polish_widget(widget: QWidget) -> None:
    """The adjustments of a standard widget (see the module text). It is called again whenever the
    application is styled again: every step leaves a widget that has it already as it is."""
    if isinstance(widget, QMenu) or widget.inherits("QComboBoxPrivateContainer") or widget.inherits("QTipLabel"):
        if widget.inherits("QTipLabel") and isinstance(widget, QLabel):
            # A tool tip is text, never markup (see the module text). Qt polishes the tip before it gives
            # it its text, and keeps the format for every text the same tip shows afterwards.
            widget.setTextFormat(Qt.TextFormat.PlainText)
        _round_popup(widget)
        if widget.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground) and widget.property("_fluentGlass") is None:
            widget.setProperty("_fluentGlass", "popup")
    elif isinstance(widget, QDialog) and widget.isWindow() and widget.property("_fluentGlass") is None:
        widget.setProperty("_fluentGlass", "window")
    elif isinstance(widget, QAbstractSpinBox):
        # The style sheet cannot inset the text of a spin box (see qss.py); the editor's text margin can.
        editor = widget.findChild(QLineEdit, "qt_spinbox_lineedit")
        popup = isinstance(widget, QDateTimeEdit) and widget.calendarPopup()
        if editor is not None and not popup and editor.textMargins().left() == 0:
            editor.setTextMargins(_SPIN_TEXT_INSET, 0, 0, 0)
    elif isinstance(widget, QAbstractItemView):
        widget.scheduleDelayedItemsLayout()
        scale = _theme.current_theme().text_scale
        columns = (widget.horizontalHeader() if isinstance(widget, QTableView)
                   else widget.header() if isinstance(widget, QTreeView) else None)
        if columns is not None:
            # Qt's 100 px for a column that nobody gave a width are for text of the normal size: with
            # Accessibility > Text size the headings ("New version") and the cells need that much more.
            # The width follows a later change of the text size too, up and down: it is scaled from the
            # size it was last scaled for (a column the program or the person gave a width keeps it).
            scaled_for = columns.property("_fluentTextScale") or 100
            if scale != scaled_for:
                columns.setProperty("_fluentTextScale", scale)
                columns.setDefaultSectionSize(columns.defaultSectionSize() * scale // scaled_for)
        if isinstance(widget, QTableView):
            rows = widget.verticalHeader()
            height = _theme.grown(_theme.current_theme().spacing(_TABLE_ROW_HEIGHT_UNITS))
            # Higher when it is too low for a line of text; lower again only from a height given here.
            current = rows.defaultSectionSize()
            if current < height or (current != height and current == rows.property("_fluentRowHeight")):
                rows.setDefaultSectionSize(height)
                rows.setProperty("_fluentRowHeight", rows.defaultSectionSize())      # the header may hold it up
            # Qt draws the header of a selected column bold; in a Fluent table the header stays quiet.
            widget.horizontalHeader().setHighlightSections(False)
        elif isinstance(widget, QTreeView) and _is_plain(widget, ("QTreeView", "QTreeWidget")):
            delegate = widget.itemDelegate()
            if delegate is not None and delegate.metaObject().className() == "QStyledItemDelegate":
                widget.setItemDelegate(TreeItemDelegate(widget))


def _is_plain(widget: QWidget, classes: tuple[str, ...]) -> bool:
    """Whether the nearest Qt class of ``widget`` is one of ``classes`` (not a private subclass of Qt's own)."""
    meta = widget.metaObject()
    while meta is not None and not meta.className().startswith("Q"):
        meta = meta.superClass()
    return meta is not None and meta.className() in classes


class TreeItemDelegate(QStyledItemDelegate):
    """Paints the selection of a tree row so that the accent pill appears once, at the start of the row.

    Qt draws a selected tree row in two steps: the indentation area (which
    the style sheet gives the fill and the pill), then every cell. A style
    sheet cannot tell the two apart, so the cells would repeat the pill.
    This delegate fills the selected cells itself and lets the style draw
    text and icon as for an unselected row. Polisher installs it on every
    QTreeView that still has Qt's default delegate.
    """

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        cell = QStyleOptionViewItem(option)
        if cell.state & QStyle.StateFlag.State_Selected:
            theme = _theme.current_theme()
            radius = theme.radius("control")
            last = cell.viewItemPosition in (QStyleOptionViewItem.ViewItemPosition.End,
                                             QStyleOptionViewItem.ViewItemPosition.OnlyOne)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_theme.qcolor("fill-subtle-hover", theme))
            box = QRectF(cell.rect)
            if last:
                painter.setClipRect(box)
                painter.drawRoundedRect(box.adjusted(-radius, 0, 0, 0), radius, radius)
            else:
                painter.drawRect(box)
            painter.restore()
        cell.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
        super().paint(painter, cell, index)


def _round_popup(widget: QWidget) -> None:
    if widget.property("_fluentPopup"):
        return
    widget.setProperty("_fluentPopup", True)
    if widget.testAttribute(Qt.WidgetAttribute.WA_WState_Created) and widget.windowHandle() is not None:
        return        # the native window exists already and has no alpha channel: keep it square
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    if not widget.inherits("QTipLabel"):
        widget.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        widget.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
