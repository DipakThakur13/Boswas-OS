"""FluentWindow: the base of an application window."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QByteArray, QSettings, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import QMainWindow, QWidget

from .. import desktop, glass, icons
from ..shortcuts import add_shortcut
from ..theming import ensure_applied
from . import dialogs
from .navigation import NavigationView


class FluentWindow(QMainWindow):
    """The main window of an application.

    * The background is Boswas glass's backdrop (the desktop background,
      blurred and tinted; ``glass.py``) while glass is on, else the Mica tint
      of the theme; ``backdrop=False`` keeps it the tint always (a window whose
      content covers it anyway). The frame and title bar come from the
      compositor, so there is no title bar here.
    * ``app_id`` (the desktop file name without ``.desktop``) is set on the
      application if it has none yet, so the compositor shows the right icon.
    * ``navigation=True`` (or ``navigation={...}`` with NavigationView options)
      makes a NavigationView the central widget: ``window.navigation``.
      Otherwise give the content with ``set_content``.
    * Size and maximised state are remembered between runs in
      ``$XDG_STATE_HOME/<app_id>/window.ini`` (only for a window that has an
      ``app_id`` and was shown).
    * ``ask`` and ``tell`` show a ContentDialog inside the window.
    * F1 opens Boswas Docs, the guide to the system, at ``help_topic()``: the
      chapter about this application. Only an F1 that no widget of the window
      took for itself gets here (a terminal keeps it for the program in it),
      and a window with its own ``"help"`` shortcut keeps that.
    """

    def __init__(self, app_id: str = "", title: str = "", parent: QWidget | None = None, *,
                 navigation: bool | dict = False, icon: QIcon | str | None = None,
                 size: tuple[int, int] = (1100, 720), minimum_size: tuple[int, int] = (480, 360),
                 remember_geometry: bool = True, backdrop: bool = True) -> None:
        super().__init__(parent)
        ensure_applied()
        self.backdrop = backdrop
        self.app_id = desktop.check_app_id(app_id) if app_id else ""
        self._remember = bool(remember_geometry and self.app_id)
        self._restored = False
        self._was_shown = False
        self.setObjectName("fluentWindow")
        if self.app_id and not QGuiApplication.desktopFileName():
            QGuiApplication.setDesktopFileName(self.app_id)
        if title:
            self.setWindowTitle(title)
        qicon = icons.icon(icon) if isinstance(icon, str) else icon
        if qicon is None and self.app_id:
            qicon = icons.icon(self.app_id)
        if qicon is not None and not qicon.isNull():
            self.setWindowIcon(qicon)
        self.setMinimumSize(*minimum_size)
        self.resize(*size)
        self.navigation: NavigationView | None = None
        if navigation:
            options = navigation if isinstance(navigation, dict) else {}
            self.navigation = NavigationView(self, **options)
            self.setCentralWidget(self.navigation)

    def set_content(self, widget: QWidget) -> QWidget:
        """Make ``widget`` the content of a window without navigation; returns it."""
        self.setCentralWidget(widget)
        return widget

    def add_shortcut(self, keys: str | QKeySequence | QKeySequence.StandardKey,
                     slot: Callable[[], None]) -> list[QShortcut]:
        """A window shortcut: a standard name (``"find"``, ``"refresh"``, ``"quit"``) or a key sequence."""
        return add_shortcut(self, keys, slot)

    def help_topic(self) -> str:
        """What F1 shows in Boswas Docs: this application's ID (the guide knows its chapter); "" for no help."""
        return self.app_id

    def show_help(self) -> bool:
        """Open the guide at ``help_topic()``; where it cannot be opened, say so. True when it was opened."""
        topic = self.help_topic()
        if not topic:
            return False
        if desktop.open_help(topic):
            return True
        self.tell("Help", "Boswas Docs, the guide to Boswas OS, could not be opened. It may not be installed on "
                          "this device.")
        return False

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F1 and event.modifiers() == Qt.KeyboardModifier.NoModifier \
                and self.help_topic():
            self.show_help()
            event.accept()
            return
        super().keyPressEvent(event)

    def ask(self, title: str, text: str, confirm: str = "OK", cancel: str = "Cancel", *,
            default: str = "cancel") -> bool:
        """A yes-or-no question in a ContentDialog; True when the user confirmed."""
        return dialogs.ask(self, title, text, confirm, cancel, default=default)

    def tell(self, title: str, text: str, close: str = "OK") -> None:
        """A message in a ContentDialog with one button."""
        dialogs.message(self, title, text, close)

    # --- geometry ---
    def _settings(self) -> QSettings | None:
        if not self._remember:
            return None
        try:
            path = desktop.state_dir(self.app_id) / "window.ini"
        except OSError:
            return None
        return QSettings(str(path), QSettings.Format.IniFormat)

    def restore_geometry(self) -> bool:
        """Apply the remembered size and state (called by the first show); True if there was one."""
        settings = self._settings()
        if settings is None:
            return False
        data = settings.value("window/geometry")
        return isinstance(data, QByteArray) and not data.isEmpty() and self.restoreGeometry(data)

    def save_geometry(self) -> None:
        settings = self._settings()
        if settings is not None:
            settings.setValue("window/geometry", self.saveGeometry())
            settings.sync()

    def showEvent(self, event) -> None:
        if not self._restored:
            self._restored = True
            self.restore_geometry()
        self._was_shown = True
        super().showEvent(event)

    def closeEvent(self, event) -> None:
        super().closeEvent(event)
        if event.isAccepted() and self._was_shown:
            self.save_geometry()

    def paintEvent(self, event) -> None:
        if self.backdrop and glass.enabled():
            glass.paint_backdrop(QPainter(self), self, event.rect())
