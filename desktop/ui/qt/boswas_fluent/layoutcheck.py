"""Does a window's layout hold? Text that does not fit, widgets that overlap, controls out of reach.

    from boswas_fluent import layoutcheck, testing

    class FitTest(layoutcheck.FitTests, NotesCase):          # three tests: 100, 150 and 200 % text
        fit_sizes = (layoutcheck.SMALLEST, (1100, 720))      # the smallest screen; the size the window starts at

        def fit_window(self):
            return self.open_notes()                         # built and shown, with something in it

    # or by hand:
    testing.set_text_scale(200)                              # before the window is built
    window = self.show(NotesWindow([]), *layoutcheck.SMALLEST)
    self.assertEqual([str(finding) for finding in layoutcheck.check(window)], [])

``check(window)`` looks at a top-level widget that is shown and laid out, as
it is now, and returns ``Finding``s: ``kind`` (one of ``KINDS``), ``widget``
(the path of the widget in its window: the class of the window, then the
classes and names of the named ancestors and of the widget, ``path()``) and
``detail`` (what is wrong, in logical pixels). ``finding.key`` is ``"kind:
widget"``, without the measurements: what a test compares with its list of
known findings. Nothing is changed, and no screen is needed (Qt's offscreen
platform will do). ``survey`` checks a window in several sizes, schemes and
states and compares with a list of known findings (``Known``); ``FitTests``
makes three tests of that, one per text size.

The promise the checks belong to (docs/experience/README.md): a monitor's
scale is never so large that less than 1024 by 720 logical pixels are left
(``SMALLEST``), and Accessibility > Text size goes up to 225 %.

What is looked at is every widget of the window that is not hidden and not
a window of its own (menus, flyouts and tool tips are not checked).
``tolerance`` (2 logical pixels unless said otherwise) is what a
measurement may be off by before it counts: fonts are hinted a little
differently from machine to machine.

**text**: text that does not fit the widget that shows it.

* A ``QLabel`` with text (not a picture). Without word wrap: its size hint
  (the text in its font, its margin and indent) is wider or higher than the
  label. With word wrap: it is narrower than its longest word
  (``minimumSizeHint``) or lower than the wrapped text needs
  (``heightForWidth`` of its width).
* A ``QPushButton``, ``QCheckBox`` or ``QRadioButton`` with text: the text
  in the widget's font (and the icon beside it) is wider than the rectangle
  the style gives the content (``SE_PushButtonContents``,
  ``SE_CheckBoxContents``, ``SE_RadioButtonContents``), or the font
  (ascent and descent) is higher than it. Measured, not taken from the size
  hint: a style sheet's ``min-width`` or ``min-height`` enlarges the hint
  of a button whose text fits a smaller one.
* A ``QToolButton`` that shows text: the same, against the button without
  the frame the style puts around a tool button's content
  (``sizeFromContents`` of ``CT_ToolButton``). A button that shows only an
  icon is not text, and a button of another class paints itself: see
  "painted".
* A ``QComboBox`` that is not editable: the current choice is wider than
  its field (``SC_ComboBoxEditField``).
* A tab of a ``QTabBar`` whose text is wider than ``SE_TabBarTabText``, and
  a section of a horizontal ``QHeaderView`` whose text is wider than
  ``SE_HeaderLabel``: Qt cuts them with an ellipsis. A header class that
  paints its sections itself is left to "painted".

**painted**: text a widget paints itself (``paintEvent``, an item
delegate), seen by rendering the window once (``painted=True``) while
``QPainter.drawText`` and ``QFontMetrics.elidedText`` are watched (both are
put back before ``check`` returns). Only text painted from Python is seen;
what Qt's own delegates and widgets paint is not. Two findings:

* ``Window > Widget > "the text"``: the text was drawn into a rectangle
  that is narrower than it and neither wraps nor may leave the rectangle
  ("is cut"), or ``elidedText`` had to shorten it ("is cut with an
  ellipsis"). For a delegate the widget is the view.
* ``Window > Widget``: texts were drawn into rectangles lower than their
  font (ascent and descent), which cuts the letters at the top and bottom;
  one finding per widget, with the number of texts and the worst of them.

Text drawn without a rectangle (``drawText(x, y, text)``) cannot be judged.

**Deliberate elision.** Cutting text with an ellipsis is accepted where the
whole text is offered another way, and only there:

* the tool tip holds the whole text: the widget's (a label's, a tab's
  ``tabToolTip``, a header section's ``ToolTipRole``); for painted text the
  tool tip of the widget that paints or, in an item view, the
  ``ToolTipRole`` of the item at that place. ``fluent.Label(elide=True)``
  is the toolkit's eliding label: it sets that tool tip while it is cut;
* or the widget that paints (or the view whose viewport it is) has the
  dynamic property ``fluentElides`` (``ELIDES``) set to True: its rows show
  data (file names, titles) that no width can always hold, and the whole
  text is shown somewhere else (say where, beside the ``setProperty``). A
  rectangle too low for its font is a finding there too.

**overlap**: two visible children of one widget whose rectangles overlap
by more than the tolerance in both directions. Not counted: a child that
covers its parent entirely (a layer under or over the others: the click
target of a row, ``RowButton``; the smoke behind a dialog), the keyboard
focus ring, scroll bars (thin ones lie over the content), size grips and
rubber bands, the children of a combo box, spin box, tab bar or header, and
a widget with the dynamic property ``fluentFloats`` (``FLOATS``) set to
True (a badge on the corner of an icon, controls laid over a picture).

**outside**: what cannot be seen or clicked because it lies beyond the
visible part of one of its ancestors by more than the tolerance: beyond the
edge of the window, or of a container that is too small.

* A control that is enabled (buttons, check boxes, switches, combo boxes,
  text boxes, spin boxes, sliders, item views) by its whole rectangle; a
  label with a picture likewise; a label with text by the rectangle of the
  text (a label is often wider than what it says). The parts of another
  control (the text box of a spin box, the buttons of a tab bar) are not
  looked at on their own.
* Inside a scroll area what lies beyond the viewport is in reach in a
  direction the area can scroll (the scroll bar of that direction is not
  ``ScrollBarAlwaysOff``), and a finding in a direction it cannot.
* A ``QScrollArea`` whose content is wider (higher) than its viewport while
  it does not scroll sideways (up and down): the end of a page is cut, even
  if no control or label lies there.

**minimum**: the window cannot be as small as ``SMALLEST``: its
``minimumSize`` or its ``minimumSizeHint`` (what its layout needs) is
larger, so it does not fit the smallest screen the desktop promises, or its
content is cut there.

What this cannot see: text that Qt's own item delegates draw (the cells of
a plain table or tree), pictures and icons that are cut, colours
(``tests/test_contrast`` has those), and anything that is not shown at the
moment of the check (other pages of a stack, closed expanders, dialogs and
menus that are not open).
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Callable, Iterable, Iterator

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QFontMetrics, QFontMetricsF, QPainter
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractScrollArea, QAbstractSlider,
                               QAbstractSpinBox, QCheckBox, QComboBox, QHeaderView, QLabel, QLayout, QLineEdit,
                               QPlainTextEdit,
                               QPushButton, QRadioButton, QRubberBand, QScrollArea, QScrollBar, QSizeGrip, QStyle,
                               QStyleOptionButton, QStyleOptionComboBox, QStyleOptionHeader, QStyleOptionTab,
                               QStyleOptionToolButton, QTabBar, QTextEdit,
                               QToolButton, QWidget)

SMALLEST = (1024, 720)             # the smallest room a screen has for a window, in logical pixels
TEXT_SCALES = (100, 150, 200)      # Accessibility > Text size, percent: what the layout tests run at
TOLERANCE = 2
KINDS = ("text", "painted", "overlap", "outside", "minimum")
ELIDES = "fluentElides"            # dynamic property: this widget cuts the text of its rows on purpose
FLOATS = "fluentFloats"            # dynamic property: this widget lies over its siblings on purpose
_NAME_LENGTH = 48
_CONTROLS = (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox, QAbstractSlider, QTextEdit, QPlainTextEdit,
             QAbstractItemView)
_COMPOSITES = (QComboBox, QAbstractSpinBox, QTabBar, QHeaderView)       # their children are their own business


@dataclass(frozen=True, order=True)
class Finding:
    """One thing that is wrong with a layout."""

    kind: str          # one of KINDS
    widget: str        # where: the path of the widget in its window
    detail: str        # what, with the measurements

    @property
    def key(self) -> str:
        """The finding without its measurements: ``"kind: widget"``."""
        return f"{self.kind}: {self.widget}"

    def __str__(self) -> str:
        return f"{self.kind}: {self.widget}: {self.detail}"


# --- naming a widget ----------------------------------------------------------------------------------------

def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= _NAME_LENGTH else text[:_NAME_LENGTH - 1] + "…"


def _own_text(widget: QWidget) -> str:
    if isinstance(widget, (QLabel, QAbstractButton)):
        return widget.text()
    if isinstance(widget, QComboBox):
        return widget.currentText()
    return ""


def _name(widget: QWidget, own: bool) -> str:
    """What a person would call the widget: its accessible name, its text, or its object name."""
    name = widget.accessibleName() or (_own_text(widget) if own else "")
    if not name:
        name = widget.objectName()
        if name.startswith("qt_"):                  # Qt's own parts (qt_scrollarea_viewport): no name of ours
            name = ""
    return _short(name)


def _layout_widgets(layout: QLayout) -> Iterator[QWidget]:
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is not None:
            yield item.widget()
        elif item.layout() is not None:
            yield from _layout_widgets(item.layout())


def _number(widget: QWidget) -> int:
    """Which of the children of its class ``widget`` is in its parent, from 1.

    In the order of the parent's layout where it has one (the order of the children changes when one of
    them is raised, as the pages of a stack are), else in the order they were made.
    """
    parent = widget.parentWidget()
    if parent is None:
        return 1
    ordered = list(_layout_widgets(parent.layout())) if parent.layout() is not None else []
    ordered += [child for child in parent.children() if isinstance(child, QWidget) and child not in ordered]
    same = [child for child in ordered if type(child) is type(widget)]
    return same.index(widget) + 1 if widget in same else 1


def path(widget: QWidget, window: QWidget | None = None) -> str:
    """The path of ``widget`` in its window: ``Window > Class "name" > Class "name"``.

    The class of the window, every ancestor that has a name (its accessible name, else its object name)
    and the widget itself, by its accessible name, its text or its object name. A widget without any of
    them gets its number among the children of its class in its parent (``QScrollArea #2``; ``#1`` also
    when it is the only one, so that a sibling made later does not rename it).
    """
    window = window or widget.window()
    parts: list[str] = []
    current: QWidget | None = widget
    while current is not None and current is not window:
        own = current is widget
        name = _name(current, own)
        label = type(current).__name__
        if name:
            parts.append(f'{label} "{name}"')
        elif own:
            parts.append(f"{label} #{_number(current)}")
        current = current.parentWidget()
    parts.append(type(window).__name__)
    return " > ".join(reversed(parts))


# --- which widgets ----------------------------------------------------------------------------------------

def _shown(window: QWidget) -> list[QWidget]:
    """The widgets of ``window`` that are visible in it, the window first, parents before children."""
    found = [window]
    for widget in found:                      # grows while it is read: breadth first, hidden branches left out
        for child in widget.children():
            if isinstance(child, QWidget) and not child.isWindow() and not child.isHidden():
                found.append(child)
    return found


def _inside_composite(widget: QWidget, window: QWidget) -> bool:
    parent = widget.parentWidget()
    while parent is not None and parent is not window:
        if isinstance(parent, _COMPOSITES):
            return True
        parent = parent.parentWidget()
    return False


def _tip_holds(tip: object, text: str) -> bool:
    return bool(text.strip()) and isinstance(tip, str) and " ".join(text.split()) in " ".join(tip.split())


def _elides(widget: QWidget | None) -> bool:
    return widget is not None and widget.property(ELIDES) is True


# --- text ---------------------------------------------------------------------------------------------------

def _need(what: str, need: int, room: int) -> str:
    return f"{what} needs {need} px and has {room} px"


def _label_problems(label: QLabel, tolerance: int) -> list[str]:
    if not label.text().strip() or _has_picture(label):
        return []
    problems = []
    if label.wordWrap():
        need_width = label.minimumSizeHint().width()
        need_height = label.heightForWidth(label.width())
        if need_width > label.width() + tolerance:
            problems.append(_need("the longest word", need_width, label.width()))
        if need_height > label.height() + tolerance:
            problems.append(_need("the wrapped text", need_height, label.height()) + " of height")
    else:
        hint = label.sizeHint()
        if hint.width() > label.width() + tolerance and not _tip_holds(label.toolTip(), label.text()):
            problems.append(_need("the text", hint.width(), label.width()))
        if hint.height() > label.height() + tolerance:
            problems.append(_need("the text", hint.height(), label.height()) + " of height")
    return problems


def _content_problems(widget: QWidget, text: str, room: QRect, icon_width: int, tolerance: int) -> list[str]:
    metrics = widget.fontMetrics()
    size = metrics.size(int(Qt.TextFlag.TextShowMnemonic), text)
    need_width = size.width() + icon_width
    problems = []
    if need_width > room.width() + tolerance:
        problems.append(_need("the text", need_width, room.width()))
    if size.height() > room.height() + tolerance:
        problems.append(_need("the text", size.height(), room.height()) + " of height")
    return problems


def _button_problems(button: QAbstractButton, tolerance: int) -> list[str]:
    text = button.text()
    style = button.style()
    icon_width = 0 if button.icon().isNull() else button.iconSize().width() + 4
    if isinstance(button, QPushButton):
        if not text.strip():
            return []
        option = QStyleOptionButton()
        button.initStyleOption(option)
        room = style.subElementRect(QStyle.SubElement.SE_PushButtonContents, option, button)
        if button.menu() is not None:
            icon_width += style.pixelMetric(QStyle.PixelMetric.PM_MenuButtonIndicator, option, button)
        return _content_problems(button, text, room, icon_width, tolerance)
    if isinstance(button, (QCheckBox, QRadioButton)):
        if not text.strip():
            return []
        option = QStyleOptionButton()
        button.initStyleOption(option)
        element = (QStyle.SubElement.SE_CheckBoxContents if isinstance(button, QCheckBox)
                   else QStyle.SubElement.SE_RadioButtonContents)
        return _content_problems(button, text, style.subElementRect(element, option, button), icon_width, tolerance)
    if isinstance(button, QToolButton):
        option = QStyleOptionToolButton()
        button.initStyleOption(option)
        shown = option.toolButtonStyle
        if not text.strip() or shown == Qt.ToolButtonStyle.ToolButtonIconOnly:
            return []
        # The frame the style puts around the content of a tool button: what it adds to content that is
        # larger than any minimum of the style sheet.
        large = QSize(4000, 4000)
        frame = style.sizeFromContents(QStyle.ContentsType.CT_ToolButton, option, large, button) - large
        room = QRect(0, 0, button.width() - frame.width(), button.height() - frame.height())
        if option.features & QStyleOptionToolButton.ToolButtonFeature.MenuButtonPopup:
            room.setWidth(room.width() - style.pixelMetric(QStyle.PixelMetric.PM_MenuButtonIndicator, option, button))
        if shown == Qt.ToolButtonStyle.ToolButtonTextOnly or button.icon().isNull():
            icon_width = 0
        elif shown == Qt.ToolButtonStyle.ToolButtonTextUnderIcon:
            icon_width = 0
            room.setHeight(room.height() - button.iconSize().height() - 4)
        return _content_problems(button, text, room, icon_width, tolerance)
    return []                 # a button that paints itself: see "painted"


def _combo_problems(combo: QComboBox, tolerance: int) -> list[str]:
    text = combo.currentText()
    if combo.isEditable() or not text.strip():
        return []
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    room = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                        QStyle.SubControl.SC_ComboBoxEditField, combo)
    icon_width = 0 if combo.itemIcon(combo.currentIndex()).isNull() else combo.iconSize().width() + 4
    need = combo.fontMetrics().horizontalAdvance(text) + icon_width
    if need > room.width() + tolerance:
        return [_need(f'the choice "{_short(text)}"', need, room.width())]
    return []


def _tab_problems(bar: QTabBar, tolerance: int) -> list[str]:
    problems = []
    metrics = bar.fontMetrics()
    for index in range(bar.count()):
        text = bar.tabText(index)
        if not bar.isTabVisible(index) or not text.strip() or _tip_holds(bar.tabToolTip(index), text):
            continue
        option = QStyleOptionTab()
        bar.initStyleOption(option, index)
        option.text = text                    # the option holds the text as Qt cut it for this width
        room = bar.style().subElementRect(QStyle.SubElement.SE_TabBarTabText, option, bar).width()
        need = metrics.size(int(Qt.TextFlag.TextShowMnemonic), text).width()
        if need > room + tolerance:
            problems.append(_need(f'the tab "{_short(text)}"', need, room))
    return problems


def _header_problems(header: QHeaderView, tolerance: int) -> list[str]:
    model = header.model()
    if model is None or header.orientation() != Qt.Orientation.Horizontal:
        return []
    if type(header).paintSection is not QHeaderView.paintSection:
        return []                             # it paints its sections itself: see "painted"
    problems = []
    metrics = header.fontMetrics()
    for section in range(header.count()):
        if header.isSectionHidden(section):
            continue
        text = model.headerData(section, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole)
        if not isinstance(text, str) or not text.strip():
            continue
        if _tip_holds(model.headerData(section, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole), text):
            continue
        option = QStyleOptionHeader()
        header.initStyleOption(option)
        option.section, option.text = section, text
        option.rect = QRect(0, 0, header.sectionSize(section), header.height())
        if header.isSortIndicatorShown() and header.sortIndicatorSection() == section:
            option.sortIndicator = QStyleOptionHeader.SortIndicator.SortDown
        room = header.style().subElementRect(QStyle.SubElement.SE_HeaderLabel, option, header).width()
        need = metrics.horizontalAdvance(text)
        if need > room + tolerance:
            problems.append(_need(f'the column "{_short(text)}"', need, room))
    return problems


def _text_findings(widgets: Iterable[QWidget], window: QWidget, tolerance: int) -> list[Finding]:
    findings = []
    for widget in widgets:
        if isinstance(widget, QTabBar):
            problems = _tab_problems(widget, tolerance)
        elif isinstance(widget, QHeaderView):
            problems = _header_problems(widget, tolerance)
        elif _inside_composite(widget, window):
            continue
        elif isinstance(widget, QLabel):
            problems = _label_problems(widget, tolerance)
        elif isinstance(widget, QAbstractButton):
            problems = _button_problems(widget, tolerance)
        elif isinstance(widget, QComboBox):
            problems = _combo_problems(widget, tolerance)
        else:
            continue
        where = path(widget, window) if problems else ""
        findings += [Finding("text", where, problem) for problem in problems]
    return findings


# --- overlap ------------------------------------------------------------------------------------------------

def _is_layer(widget: QWidget) -> bool:
    """Whether a child may lie over or under its siblings (see the module text)."""
    if isinstance(widget, (QScrollBar, QSizeGrip, QRubberBand)) or widget.objectName() == "fluentFocusRing":
        return True
    if widget.property(FLOATS) is True:
        return True
    parent = widget.parentWidget()
    return parent is not None and widget.geometry().contains(parent.rect())


def _overlap_findings(widgets: Iterable[QWidget], window: QWidget, tolerance: int) -> list[Finding]:
    families: dict[QWidget, list[QWidget]] = {}
    for widget in widgets:
        parent = widget.parentWidget()
        if widget is window or parent is None or _is_layer(widget) or widget.geometry().isEmpty():
            continue
        families.setdefault(parent, []).append(widget)
    findings = []
    for parent, children in families.items():
        if isinstance(parent, _COMPOSITES):
            continue
        for index, first in enumerate(children):
            for second in children[index + 1:]:
                common = first.geometry().intersected(second.geometry())
                if common.width() > tolerance and common.height() > tolerance:
                    findings.append(Finding("overlap", path(first, window),
                                            f"overlaps {path(second, parent)} by {common.width()} x "
                                            f"{common.height()} px"))
    return findings


# --- outside ------------------------------------------------------------------------------------------------

def _has_picture(label: QLabel) -> bool:
    picture = label.pixmap()
    return picture is not None and not picture.isNull()


def _content_rect(widget: QWidget) -> QRect | None:
    """The part of ``widget`` that has to be in reach, in its own coordinates; None if it is not content."""
    if isinstance(widget, QScrollBar):
        return None
    if isinstance(widget, QLabel):
        if _has_picture(widget):
            return widget.rect()
        if not widget.text().strip():
            return None
        # The text itself, not the label: a label is often wider than what it says.
        size = widget.sizeHint().boundedTo(widget.size())
        if widget.wordWrap():
            size.setHeight(min(widget.height(), max(widget.heightForWidth(widget.width()), 0)))
        return QStyle.alignedRect(widget.layoutDirection(), widget.alignment(), size, widget.rect())
    if isinstance(widget, _CONTROLS) and widget.isEnabled():
        return widget.rect()
    return None


def _viewport_of(widget: QWidget) -> QAbstractScrollArea | None:
    area = widget.parentWidget()
    return area if isinstance(area, QAbstractScrollArea) and area.viewport() is widget else None


def _scrolls(area: QAbstractScrollArea, orientation: Qt.Orientation) -> bool:
    policy = (area.horizontalScrollBarPolicy() if orientation == Qt.Orientation.Horizontal
              else area.verticalScrollBarPolicy())
    return policy != Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def _outside_problem(widget: QWidget, rect: QRect, window: QWidget, tolerance: int) -> str:
    child = widget
    while child is not window:
        parent = child.parentWidget()
        if parent is None:
            break
        rect = rect.translated(child.pos())
        room = parent.rect()
        area = _viewport_of(parent)
        if area is not None:                    # what can be scrolled into view is in reach
            if _scrolls(area, Qt.Orientation.Horizontal):
                rect.setWidth(min(rect.width(), room.width()))
                rect.moveLeft(max(room.left(), min(rect.left(), room.right() + 1 - rect.width())))
            if _scrolls(area, Qt.Orientation.Vertical):
                rect.setHeight(min(rect.height(), room.height()))
                rect.moveTop(max(room.top(), min(rect.top(), room.bottom() + 1 - rect.height())))
        beyond = ((room.left() - rect.left(), "left edge"), (room.top() - rect.top(), "top"),
                  (rect.right() - room.right(), "right edge"), (rect.bottom() - room.bottom(), "bottom"))
        sides = [f"{amount} px beyond the {side}" for amount, side in beyond if amount > tolerance]
        if sides:
            amount = "wholly" if not rect.intersects(room) else "partly"
            clipper = "a scroll area that does not scroll that way" if area is not None else "its container"
            return f"{amount} outside {path(area or parent, window)} ({clipper}): {', '.join(sides)}"
        child = parent
    return ""


def _outside_findings(widgets: Iterable[QWidget], window: QWidget, tolerance: int) -> list[Finding]:
    findings = []
    for widget in widgets:
        if widget is window or _inside_composite(widget, window):
            continue
        rect = _content_rect(widget)
        problem = _outside_problem(widget, rect, window, tolerance) if rect is not None else ""
        if problem:
            findings.append(Finding("outside", path(widget, window), problem))
        if isinstance(widget, QScrollArea) and widget.widget() is not None and widget.widget().isVisibleTo(window):
            # A page that is wider than its scroll area, which shows no way to move it: its right end is cut.
            extra = widget.widget().width() - widget.viewport().width()
            if extra > tolerance and not _scrolls(widget, Qt.Orientation.Horizontal):
                findings.append(Finding("outside", path(widget, window),
                                        f"its content is {extra} px wider than the scroll area, which does not "
                                        "scroll sideways"))
            extra = widget.widget().height() - widget.viewport().height()
            if extra > tolerance and not _scrolls(widget, Qt.Orientation.Vertical):
                findings.append(Finding("outside", path(widget, window),
                                        f"its content is {extra} px higher than the scroll area, which does not "
                                        "scroll up and down"))
    return findings


# --- minimum ------------------------------------------------------------------------------------------------

def _minimum_findings(window: QWidget, smallest: tuple[int, int], tolerance: int) -> list[Finding]:
    findings = []
    for what, size in (("minimumSize", window.minimumSize()), ("minimumSizeHint", window.minimumSizeHint())):
        if not size.isValid():
            continue
        if size.width() > smallest[0] + tolerance or size.height() > smallest[1] + tolerance:
            findings.append(Finding("minimum", path(window, window),
                                    f"{what} is {size.width()} x {size.height()} px: larger than "
                                    f"{smallest[0]} x {smallest[1]}"))
    return findings


# --- painted text -------------------------------------------------------------------------------------------

@dataclass
class _Painted:
    device: object
    rect: QRectF
    flags: int
    text: str
    full: str            # the text before elidedText shortened it ("" when it did not)
    height: float        # ascent and descent of the painter's font
    width: float         # of the text in the painter's font


@contextmanager
def _watch_painting() -> Iterator[list[_Painted]]:
    """Record the text that Python code paints into a rectangle while the block runs."""
    seen: list[_Painted] = []
    shortened: dict[str, str] = {}
    draw_text, elided_text = QPainter.drawText, QFontMetrics.elidedText

    def watching_elided(metrics, text, mode, width, *rest):
        result = elided_text(metrics, text, mode, width, *rest)
        if result != text:
            shortened[result] = text
        return result

    def watching_draw(painter, *arguments):
        try:
            rect = flags = text = None
            if len(arguments) >= 3 and isinstance(arguments[0], (QRect, QRectF)) and isinstance(arguments[2], str):
                rect, flags, text = QRectF(arguments[0]), int(arguments[1]), arguments[2]
            elif len(arguments) >= 6 and isinstance(arguments[5], str):
                rect, flags, text = QRectF(*arguments[:4]), int(arguments[4]), arguments[5]
            if text is not None and text.strip():
                metrics = QFontMetricsF(painter.font())
                seen.append(_Painted(painter.device(), rect, flags, text, shortened.get(text, ""),
                                     metrics.height(), metrics.size(flags & int(Qt.TextFlag.TextShowMnemonic
                                                                                | Qt.TextFlag.TextSingleLine),
                                                                    text).width()))
        except Exception:                 # never let the watching break the painting
            pass
        return draw_text(painter, *arguments)

    QPainter.drawText, QFontMetrics.elidedText = watching_draw, watching_elided
    try:
        yield seen
    finally:
        QPainter.drawText, QFontMetrics.elidedText = draw_text, elided_text


def _painted_findings(window: QWidget, tolerance: int) -> list[Finding]:
    with _watch_painting() as seen:
        window.grab()
    narrow: dict[str, Finding] = {}
    low: dict[str, list[tuple[float, _Painted]]] = {}
    for item in seen:
        device = item.device
        if not isinstance(device, QWidget) or device.window() is not window:
            continue
        view = device.parentWidget()
        if not (isinstance(view, QAbstractItemView) and view.viewport() is device):
            view = None
        owner = view or device
        full = item.full or item.text
        leaves = item.flags & int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextDontClip)
        cut = not item.full and not leaves and item.width > item.rect.width() + tolerance
        if item.full or cut:
            tip = owner.toolTip()
            if view is not None:
                index = view.indexAt(item.rect.center().toPoint())
                tip = index.data(Qt.ItemDataRole.ToolTipRole) if index.isValid() else tip
            if not (_elides(owner) or _elides(device) or _tip_holds(tip, full)):
                where = f'{path(owner, window)} > "{_short(full)}"'
                narrow.setdefault(where, Finding(
                    "painted", where, "is cut with an ellipsis" if item.full else
                    f"is cut: {_need('the text', round(item.width), round(item.rect.width()))}"))
        missing = item.height - item.rect.height()
        if missing > tolerance and not item.flags & int(Qt.TextFlag.TextDontClip):
            low.setdefault(path(owner, window), []).append((missing, item))
    findings = list(narrow.values())
    for where, items in low.items():
        _missing, worst = max(items, key=lambda entry: entry[0])
        texts = {item.text for _missing, item in items}
        findings.append(Finding("painted", where,
                                f"{len(texts)} {'text is' if len(texts) == 1 else 'texts are'} cut at the top and "
                                f"bottom: \"{_short(worst.text)}\" in a font {round(worst.height)} px high has "
                                f"{round(worst.rect.height())} px"))
    return findings


# --- the check ----------------------------------------------------------------------------------------------

def check(window: QWidget, *, smallest: tuple[int, int] = SMALLEST, tolerance: int = TOLERANCE,
          painted: bool = True, kinds: Iterable[str] = KINDS) -> list[Finding]:
    """What is wrong with the layout of ``window`` as it is shown now (see the module text); sorted."""
    if not window.isVisible():
        raise ValueError("the window is not shown: show it and let Qt lay it out first")
    kinds = tuple(kinds)
    unknown = [kind for kind in kinds if kind not in KINDS]
    if unknown:
        raise ValueError(f"unknown kind of finding: {unknown[0]!r}")
    widgets = _shown(window)
    findings: list[Finding] = []
    if "text" in kinds:
        findings += _text_findings(widgets, window, tolerance)
    if "painted" in kinds and painted:
        findings += _painted_findings(window, tolerance)
    if "overlap" in kinds:
        findings += _overlap_findings(widgets, window, tolerance)
    if "outside" in kinds:
        findings += _outside_findings(widgets, window, tolerance)
    if "minimum" in kinds:
        findings += _minimum_findings(window, smallest, tolerance)
    return sorted(set(findings))


# --- for the tests of an application ----------------------------------------------------------------------

class Known:
    """The findings a test knows about and leaves for now, each with the text sizes it shows at and why.

        KNOWN = {
            'text: NotesWindow > QPushButton "Synchronise now"': ((200,), "the tool bar has a fixed height"),
        }

    A key is a ``Finding.key``; ``*`` and ``?`` stand for any text (``fnmatch``), for findings that are one
    thing seen many times (the rows of one list). ``new`` gives the findings that are not in the list, and
    ``stale`` the entries that were not found any more, so that the list says what is wrong now, no more
    and no less.
    """

    def __init__(self, entries: dict[str, tuple[Iterable[int], str]] | None = None) -> None:
        self.entries = {pattern: (tuple(scales), reason) for pattern, (scales, reason) in (entries or {}).items()}
        self._matched: set[tuple[str, int]] = set()

    def new(self, findings: Iterable[Finding], scale: int) -> list[Finding]:
        """The findings at the text size ``scale`` that the list does not have."""
        unknown = []
        for finding in findings:
            matches = [pattern for pattern, (scales, _reason) in self.entries.items()
                       if scale in scales and (finding.key == pattern or fnmatchcase(finding.key, pattern))]
            self._matched.update((pattern, scale) for pattern in matches)
            if not matches:
                unknown.append(finding)
        return unknown

    def stale(self, scale: int) -> list[str]:
        """The entries for the text size ``scale`` that no finding given to ``new`` matched."""
        return [pattern for pattern, (scales, _reason) in self.entries.items()
                if scale in scales and (pattern, scale) not in self._matched]


def survey(window: QWidget, scale: int, known: Known | None = None, *,
           sizes: Iterable[tuple[int, int] | None] = (SMALLEST, None), schemes: Iterable[str] = ("dark", "light"),
           states: dict[str, Callable[[], object]] | None = None, settle: Callable[[], object] | None = None,
           tolerance: int = TOLERANCE, last: bool = True) -> list[str]:
    """Check a shown window in every size, scheme and state; what is wrong, as lines (none: the layout holds).

    ``scale`` is the text size the window was built at (``testing.set_text_scale`` before it is made: a
    person sets it before the application starts). ``sizes``: None is the size the window has now, its
    default. ``states`` names what to look at, each with a function that shows it (a page, a tab); without
    it the window is checked as it is. ``settle()`` is called after every change, to let the window finish
    what it started. A line is a finding that ``known`` does not have, with the condition it was found in,
    or an entry of ``known`` that was not found at this text size any more (``last=False`` leaves those
    out: for all but the last of several windows that are surveyed with one ``known``).

    With the environment variable ``BOSWAS_LAYOUT_REPORT`` naming a file, every finding (known or not) is
    appended to it, one line each: the list to read when a layout is being repaired.
    """
    from . import testing, theming

    known = known or Known()
    default = (window.width(), window.height())
    reduced, scheme_before = theming.manager()._forced_reduced, theming.manager().scheme
    theming.manager().set_reduced_motion(True)            # nothing is measured in the middle of an animation
    lines: list[str] = []
    report = os.environ.get("BOSWAS_LAYOUT_REPORT")
    try:
        for scheme in schemes:
            testing.set_scheme(scheme)
            for size in sizes:
                width, height = size or default
                window.resize(width, height)
                for state, show in (states or {"": lambda: None}).items():
                    show()
                    testing.process()
                    if settle is not None:
                        settle()
                        testing.process()
                    where = f"{scale} % {scheme} {window.width()}x{window.height()}" + (f" {state}" if state else "")
                    findings = check(window, tolerance=tolerance)
                    if report:
                        with open(report, "a", encoding="utf-8") as handle:
                            handle.writelines(f"[{where}] {finding}\n" for finding in findings)
                    lines += [f"[{where}] {finding}" for finding in known.new(findings, scale)]
    finally:
        theming.manager().set_reduced_motion(reduced)
        testing.set_scheme(scheme_before)
    if last:
        lines += [f"[{scale} %] not found any more, take it out of the known findings: {pattern}"
                  for pattern in known.stale(scale)]
    return lines


class FitTests:
    """Three tests for a ``TestCase`` (list this class before it): the window at every text size.

        class FitTest(layoutcheck.FitTests, NotesCase):
            fit_sizes = (layoutcheck.SMALLEST, (1100, 720))      # the smallest screen; the size it starts at
            fit_known = {}                                       # see Known

            def fit_window(self):
                return self.open_notes()                         # built and shown, with something in it

            def fit_states(self, window):                        # optional: what to look at, and how to show it
                return {key: lambda key=key: window.navigation.set_current(key) for key in ("notes", "settings")}

    Each test sets the text size (``TEXT_SCALES``), builds the window with ``fit_window`` and fails with
    the lines of ``survey``: the window in every size of ``fit_sizes``, in the dark and the light scheme,
    in every state of ``fit_states``. ``fit_settle(window)`` is called after every change.
    """

    fit_sizes: tuple[tuple[int, int], ...] = (SMALLEST,)
    fit_schemes: tuple[str, ...] = ("dark", "light")
    fit_known: dict[str, tuple[Iterable[int], str]] = {}

    def fit_window(self) -> QWidget:
        raise NotImplementedError

    def fit_states(self, window: QWidget) -> dict[str, Callable[[], object]]:
        return {}

    def fit_settle(self, window: QWidget) -> None:
        pass

    def fit(self, scale: int) -> None:
        from . import testing

        self.addCleanup(testing.set_text_scale, 100)
        testing.set_text_scale(scale)
        window = self.fit_window()
        lines = survey(window, scale, Known(self.fit_known), sizes=self.fit_sizes, schemes=self.fit_schemes,
                       states=self.fit_states(window), settle=lambda: self.fit_settle(window))
        if lines:
            self.fail(f"the layout does not hold at {scale} % text:\n" + "\n".join(lines))

    def test_layout_at_100_percent_text(self) -> None:
        self.fit(100)

    def test_layout_at_150_percent_text(self) -> None:
        self.fit(150)

    def test_layout_at_200_percent_text(self) -> None:
        self.fit(200)


__all__ = ["ELIDES", "FLOATS", "Finding", "FitTests", "KINDS", "Known", "SMALLEST", "TEXT_SCALES", "TOLERANCE",
           "check", "path", "survey"]

