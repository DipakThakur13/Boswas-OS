"""The status bar: position, size, zoom, line ending, encoding and language of the current tab."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QToolButton, QWidget

import boswas_fluent as fluent

from .. import codec, syntax
from . import highlighter

LANGUAGE_TIP = "Language"
PLAIN_TEXT = "Plain text"
AUTOMATIC = "Automatic"                    # the language the name of the file tells, or its first line


CHOICE_HEIGHT, CHOICE_PADDING = 24, 6        # a choice of the status bar: its height, the room beside its text
UNLIMITED = 16777215                         # QWIDGETSIZE_MAX


class _Choice(QToolButton):
    """A cell of the status bar that opens a menu."""

    def __init__(self, tooltip: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.fluent_text_size_changed()

    def fluent_text_size_changed(self) -> None:
        """The font and the height of the cell: at first, and when the text size changes under the open window."""
        fluent.set_font(self, fluent.font("caption"))
        # 24 px in the 32 px bar, more with larger text. The style sheet's least size for a tool button is 32 px
        # and wins over a fixed height: the property tells it the size meant (qss.py), which also takes the
        # button's padding away, so the room beside the text is added in sizeHint.
        height = fluent.grown(CHOICE_HEIGHT, "caption")
        small = height < 32
        if small:
            self.setFixedHeight(height)
        else:           # from 32 px on an ordinary tool button, as high as the style makes it around its text
            self.setMinimumHeight(0)
            self.setMaximumHeight(UNLIMITED)
        if self.property("fluentSize") != (height if small else None):
            self.setProperty("fluentSize", height if small else None)
            fluent.repolish(self)                           # the style sheet looks at the property

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(hint.width() + 2 * CHOICE_PADDING, hint.height())


class StatusBar(QWidget):
    """``Ln 3, Col 7 | 120 characters``, and at the right the zoom, the line ending, the encoding and the
    language.

    The four at the right are buttons: ``zoom_chosen(percent or step)``,
    ``line_ending_chosen(kind)``, ``encoding_chosen(key)``, ``reopen_chosen(key)``,
    ``language_chosen(choice)``.
    """

    zoom_step = Signal(int)                 # +1, -1 or 0 (back to 100 %)
    line_ending_chosen = Signal(str)
    encoding_chosen = Signal(str)
    reopen_chosen = Signal(str)
    language_chosen = Signal(str)           # "" (as the file tells), syntax.PLAIN or the key of a language

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.fluent_text_size_changed()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 8, 0)
        layout.setSpacing(16)
        self.position_label = fluent.Label("Ln 1, Col 1", "caption", self, tone="secondary")
        self.count_label = fluent.Label("0 characters", "caption", self, tone="secondary")
        self.zoom_button = _Choice("Zoom", self)
        self.line_ending_button = _Choice("Line ending", self)
        self.encoding_button = _Choice("Encoding", self)
        self.language_button = _Choice(LANGUAGE_TIP, self)
        layout.addWidget(self.position_label)
        layout.addWidget(self.count_label)
        layout.addStretch(1)
        for button in (self.zoom_button, self.line_ending_button, self.encoding_button, self.language_button):
            layout.addWidget(button)
        self.zoom_button.clicked.connect(lambda: self.zoom_menu().exec_at(self.zoom_button, "top"))
        self.line_ending_button.clicked.connect(
            lambda: self.line_ending_menu().exec_at(self.line_ending_button, "top"))
        self.encoding_button.clicked.connect(lambda: self.encoding_menu().exec_at(self.encoding_button, "top"))
        self.language_button.clicked.connect(lambda: self.language_menu().exec_at(self.language_button, "top"))
        self._line_ending = codec.LF
        self._encoding = codec.UTF8
        self._can_reopen = False
        self._language: tuple | None = None
        self.set_language(None, "")
        self.setAccessibleName("Status")

    def fluent_text_size_changed(self) -> None:
        self.setFixedHeight(fluent.grown(32, "caption"))

    def set_position(self, line: int, column: int) -> None:
        self.position_label.setText(f"Ln {line}, Col {column}")

    def set_counts(self, characters: int, selected: int) -> None:
        if selected:
            self.count_label.setText(f"{selected:,} of {characters:,} characters")
        else:
            self.count_label.setText("1 character" if characters == 1 else f"{characters:,} characters")

    def set_zoom(self, percent: int) -> None:
        self.zoom_button.setText(f"{percent}%")

    def set_file_state(self, line_ending: str, encoding: codec.Encoding, *, can_reopen: bool,
                       enabled: bool = True) -> None:
        self._line_ending, self._encoding, self._can_reopen = line_ending, encoding, can_reopen
        self.line_ending_button.setText(codec.LINE_ENDING_LABELS[line_ending])
        self.encoding_button.setText(encoding.label)
        for button in (self.line_ending_button, self.encoding_button):
            button.setEnabled(enabled)

    def set_language(self, language: syntax.Language | None, choice: str, *, too_large: bool = False,
                     enabled: bool = True) -> None:
        """Show the language of the text; ``choice`` is what was chosen for it (as ``language_chosen`` says it).
        ``too_large``: the text is in ``language`` and too long to be coloured, which the bar says."""
        shown = (language, choice, too_large, enabled, highlighter.MAX_CHARACTERS)
        if shown == self._language:
            return                           # asked with every move of the cursor: nothing new to announce
        self._language = shown
        button = self.language_button
        name = language.name if language is not None else PLAIN_TEXT
        note = (f"Texts of more than {highlighter.MAX_CHARACTERS:,} characters are not highlighted."
                if language is not None and too_large else "")
        button.setText(f"{name} (not highlighted)" if note else name)
        button.setToolTip(f"{LANGUAGE_TIP}. {note}" if note else LANGUAGE_TIP)
        button.setAccessibleDescription(note)
        button.setEnabled(enabled)

    # --- menus (built when opened; tests read them) ---
    def zoom_menu(self) -> fluent.MenuFlyout:
        menu = fluent.MenuFlyout(self)
        menu.add_item("Zoom in", lambda: self.zoom_step.emit(1), shortcut="Ctrl++")
        menu.add_item("Zoom out", lambda: self.zoom_step.emit(-1), shortcut="Ctrl+-")
        menu.add_item("Restore default zoom", lambda: self.zoom_step.emit(0), shortcut="Ctrl+0")
        return menu

    def line_ending_menu(self) -> fluent.MenuFlyout:
        menu = fluent.MenuFlyout(self)
        for kind, label in codec.LINE_ENDING_LABELS.items():
            menu.add_item(label, lambda k=kind: self.line_ending_chosen.emit(k), checkable=True,
                          checked=kind == self._line_ending)
        return menu

    def encoding_menu(self) -> fluent.MenuFlyout:
        menu = fluent.MenuFlyout(self)
        choices = list(codec.CHOICES)
        if self._encoding not in choices:
            choices.append(self._encoding)
        save = menu.add_submenu("Save with encoding")
        for encoding in choices:
            save.add_item(encoding.label, lambda e=encoding: self.encoding_chosen.emit(e.key), checkable=True,
                          checked=encoding == self._encoding)
        reopen = menu.add_submenu("Reopen with encoding")
        reopen.setEnabled(self._can_reopen)
        for encoding in codec.CHOICES:
            reopen.add_item(encoding.label, lambda e=encoding: self.reopen_chosen.emit(e.key))
        return menu

    def language_menu(self) -> fluent.MenuFlyout:
        menu = fluent.MenuFlyout(self)
        choice = self._language[1]
        menu.add_item(AUTOMATIC, lambda: self.language_chosen.emit(""), checkable=True, checked=choice == "")
        menu.add_item(PLAIN_TEXT, lambda: self.language_chosen.emit(syntax.PLAIN), checkable=True,
                      checked=choice == syntax.PLAIN)
        menu.addSeparator()
        for language in syntax.languages():
            menu.add_item(language.name, lambda key=language.key: self.language_chosen.emit(key), checkable=True,
                          checked=choice == language.key)
        return menu

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(0, 0, self.width(), 1, fluent.qcolor("stroke-divider"))
