"""Applying the theme to a Qt application and keeping it in step with the desktop.

``apply(app)`` gives an application the Boswas look: the Fusion style as a
neutral base, a palette, the generated style sheet, the interface font and
the icon theme, all from the tokens. It then follows the desktop: when the
``[appearance]`` or ``[accessibility]`` table of the user's desktop
configuration changes (see ``appearance.py``), the scheme, the accent
colour, the text size and the scroll bars are applied again to every open
window and ``manager().changed`` is emitted.

``manager()`` is the one ``ThemeManager`` of the process; ``theme()`` its
current ``Theme``. Widgets that paint themselves ask ``theme()`` each time
they paint, so they need no code for a scheme change.

A change of the text size (Accessibility > Text size) also reaches what an
open window took from the theme once, when it was built: a font of the type
ramp, a height or a width from ``grown`` and ``scaled``. Before ``changed``
is emitted, every widget that defines ``fluent_text_size_changed()`` is
called, children before their parents (``polish.follow_text_size``); the
toolkit's widgets do, and an application's widget that fixed a size around
text does the same.

The manager also decides whether windows are drawn with Boswas glass
(``glass.py``): on while the desktop's transparency effects are on, unless a
high-contrast preset is applied, the token file has no glass, or the
application turned it off with ``set_glass(False)``.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QFileSystemWatcher, QObject, QPointF, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QPalette
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QToolTip, QWidget

from . import appearance, assets, qss
from .tokens import SCHEMES, Theme, TokenError, default_tokens

ICON_THEMES = {"dark": "Boswas-Prism", "light": "Boswas-Prism-Light"}
FALLBACK_ICON_THEMES = {"dark": "breeze-dark", "light": "breeze"}
_WEIGHTS = (100, 200, 300, 400, 500, 600, 700, 800, 900)
# Where QStyleSheetStyle keeps the font a widget had when it was polished (see ``set_font``).
_STYLED_FONT = "_q_styleSheetWidgetFont"


def qcolor(name: str, theme: Theme | None = None) -> QColor:
    """A token colour or translucent layer (any name ``Theme.rgba`` accepts) as a QColor."""
    rgb, alpha = (theme or current_theme()).rgba(name)
    colour = QColor(rgb)
    if alpha < 1:
        colour.setAlphaF(alpha)
    return colour


def build_palette(theme: Theme) -> QPalette:
    """The application palette of ``theme`` (what unstyled and third-party widgets draw with)."""
    palette = QPalette()
    roles = QPalette.ColorRole
    normal = {
        roles.Window: "background", roles.WindowText: "text", roles.Base: "surface",
        roles.AlternateBase: "surface-raised", roles.Text: "text", roles.Button: "surface",
        roles.ButtonText: "text", roles.BrightText: "on-accent", roles.Highlight: "accent",
        roles.HighlightedText: "on-accent", roles.Link: "accent-text", roles.LinkVisited: "accent-text-strong",
        roles.ToolTipBase: "tooltip", roles.ToolTipText: "text", roles.PlaceholderText: "text-muted",
        roles.Light: "surface-hover", roles.Midlight: "surface-raised", roles.Mid: "border",
        roles.Dark: "chrome", roles.Shadow: "black",
    }
    if hasattr(roles, "Accent"):                      # Qt 6.6 and later
        normal[roles.Accent] = "accent"
    for role, name in normal.items():
        palette.setColor(role, QColor(theme.color(name)))
    disabled_text = QColor(theme.over("text-disabled", "background"))
    for role in (roles.WindowText, roles.Text, roles.ButtonText, roles.PlaceholderText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, disabled_text)
    palette.setColor(QPalette.ColorGroup.Disabled, roles.Highlight, QColor(theme.over("accent-disabled")))
    palette.setColor(QPalette.ColorGroup.Disabled, roles.HighlightedText, disabled_text)
    return palette


def build_font(theme: Theme, style: str = "body") -> QFont:
    """The font of one step of the type ramp (pixel sizes: logical pixels, scaled by Qt on dense screens)."""
    step = theme.type(style)
    font = QFont()
    font.setFamilies(list(theme.families))
    font.setPixelSize(step.size)
    font.setWeight(QFont.Weight(min(_WEIGHTS, key=lambda weight: abs(weight - step.weight))))
    return font


class ThemeManager(QObject):
    """The theme of this process. Use ``manager()``; do not create a second one."""

    changed = Signal(object)          # the new Theme, after it has been applied to the application

    def __init__(self) -> None:
        super().__init__()
        self._forced_scheme: str | None = None
        self._forced_reduced: bool | None = None
        self._forced_glass: bool | None = None
        self._appearance = appearance.read_appearance()
        self._theme = Theme(self._appearance.scheme, accent=self._appearance.accent,
                            text_scale=self._appearance.text_scale, contrast=self._appearance.contrast or None)
        self._scrollbars = self._appearance.always_show_scrollbars
        self._glass = self._wants_glass()
        self._wallpaper = self._appearance.wallpaper
        self._high_contrast = self._appearance.high_contrast
        self._app: QApplication | None = None
        self._watcher: QFileSystemWatcher | None = None
        self._debounce: QTimer | None = None
        self._polisher: QObject | None = None
        self._text_changed = False        # the type ramp changed and open widgets have not been told yet

    # --- state ---
    @property
    def theme(self) -> Theme:
        return self._theme

    @property
    def scheme(self) -> str:
        return self._theme.scheme

    @property
    def follows_desktop(self) -> bool:
        """False after ``set_scheme("dark" or "light")``; True again after ``set_scheme(None)``."""
        return self._forced_scheme is None

    @property
    def reduced_motion(self) -> bool:
        if self._forced_reduced is not None:
            return self._forced_reduced
        return self._appearance.reduced_motion

    @property
    def always_show_scrollbars(self) -> bool:
        """Accessibility > Visual effects: full scroll bars instead of thin lines that widen under the pointer."""
        return self._scrollbars

    @property
    def glass(self) -> bool:
        """Whether windows are drawn with Boswas glass (see the module text)."""
        return self._glass

    @property
    def wallpaper(self) -> str:
        """The desktop's picture (``[appearance] wallpaper``); "" for the default background."""
        return self._wallpaper

    @property
    def high_contrast(self) -> bool:
        """Whether the user's desktop preset is a high-contrast one."""
        return self._appearance.high_contrast

    def _wants_glass(self) -> bool:
        if self._forced_glass is not None:
            return self._forced_glass and self._theme.has_glass
        look = self._appearance
        return look.transparency and not look.high_contrast and self._theme.has_glass

    @property
    def applied(self) -> bool:
        """True once ``apply`` has styled the running QApplication."""
        return self._app is not None and self._app is QApplication.instance()

    def font_family(self) -> str:
        """The first family of the token list that is installed (the last one if none is)."""
        installed = set(QFontDatabase.families())
        for family in self._theme.families:
            if family in installed:
                return family
        return self._theme.families[-1]

    # --- changes ---
    def set_scheme(self, scheme: str | None) -> None:
        """Use ``scheme`` (``"dark"`` or ``"light"``) whatever the desktop says; ``None`` follows the desktop."""
        if scheme is not None and scheme not in SCHEMES:
            raise TokenError(f"unknown scheme {scheme!r}")
        self._forced_scheme = scheme
        self._update()

    def set_reduced_motion(self, reduced: bool | None) -> None:
        """Turn animations off (True) or on (False) whatever the desktop says; ``None`` follows the desktop."""
        self._forced_reduced = reduced

    def set_glass(self, glass: bool | None) -> None:
        """Draw windows with Boswas glass (True) or opaque (False) whatever the desktop says; ``None`` follows
        the desktop. True still needs a token file with glass."""
        self._forced_glass = glass
        self._update()

    def reload(self) -> None:
        """Read the desktop's appearance again and apply it if it changed."""
        self._appearance = appearance.read_appearance()
        self._update()
        self._rewatch()

    def _update(self) -> None:
        scheme = self._forced_scheme or self._appearance.scheme
        tokens = default_tokens()
        accent, text_scale = self._appearance.accent, self._appearance.text_scale
        contrast = self._appearance.contrast or None
        scrollbars = self._appearance.always_show_scrollbars
        if contrast:
            # A contrast theme decides the scheme (its icons) too.
            scheme = str(tokens.get("contrast", {}).get(contrast, {}).get("scheme", scheme))
        if (scheme != self._theme.scheme or tokens is not self._theme.tokens or accent != self._theme.accent
                or text_scale != self._theme.text_scale or contrast != self._theme.contrast):
            if text_scale != self._theme.text_scale or tokens is not self._theme.tokens:
                self._text_changed = True
            self._theme = Theme(scheme, tokens, accent=accent, text_scale=text_scale, contrast=contrast)
        elif (scrollbars == self._scrollbars and self._wants_glass() == self._glass
              and self._appearance.wallpaper == self._wallpaper
              and self._appearance.high_contrast == self._high_contrast):
            return
        self._scrollbars = scrollbars
        self._glass = self._wants_glass()
        self._wallpaper = self._appearance.wallpaper
        # The high-contrast preset changes what applications draw (their own colours, held to 7:1) even where
        # glass was off already: they are told of it as of any other change (ADR-0102).
        self._high_contrast = self._appearance.high_contrast
        if self.applied:
            self._restyle()
        self.changed.emit(self._theme)

    # --- the application ---
    def apply(self, app: QApplication, watch: bool = True) -> None:
        first = self._app is not app
        self._app = app
        if first:
            _add_icon_search_paths()
            from .polish import Polisher
            self._polisher = Polisher(app)       # sets the style: Fusion, under the Polisher's proxy
            app.aboutToQuit.connect(self._shutdown)
            from .glass import backdrop
            backdrop().notifier.changed.connect(self._repaint)
        self._restyle()
        if watch and self._watcher is None:
            self._watcher = QFileSystemWatcher(self)
            self._debounce = QTimer(self)
            self._debounce.setSingleShot(True)
            self._debounce.setInterval(60)
            self._debounce.timeout.connect(self.reload)
            self._watcher.directoryChanged.connect(lambda _path: self._debounce.start())
            self._watcher.fileChanged.connect(lambda _path: self._debounce.start())
            self._rewatch()

    def _restyle(self) -> None:
        app, theme = self._app, self._theme
        if app is None:
            return
        app.setPalette(build_palette(theme))
        QToolTip.setPalette(build_palette(theme))
        app.setFont(build_font(theme, "body"))
        app.setStyleSheet(qss.build(theme, str(assets.ensure(theme)), always_show_scrollbars=self._scrollbars,
                                    glass=self._glass))
        QIcon.setThemeName(ICON_THEMES[theme.scheme])
        QIcon.setFallbackThemeName(FALLBACK_ICON_THEMES[theme.scheme])
        from . import icons
        icons.clear_cache()
        if self._text_changed:
            # The application's font and the style sheet follow the text size by themselves. What a widget
            # took from the theme once (a font of the ramp, a height from grown()) it is asked to take again.
            self._text_changed = False
            from .polish import follow_text_size
            follow_text_size(app)
        for widget in app.allWidgets():
            # QWidget.update explicitly: on item views PySide6 6.8 resolves
            # widget.update() to QAbstractItemView.update(QModelIndex).
            QWidget.update(widget)

    def _repaint(self) -> None:
        """A picture behind the glass is ready: every window paints again."""
        if self._app is not None:
            for window in self._app.topLevelWidgets():
                if window.isVisible():
                    QWidget.update(window)

    def _rewatch(self) -> None:
        if self._watcher is None:
            return
        directory = appearance.user_dir()
        wanted = [directory / "appearance.toml", directory / "compositor.toml", appearance.preset_record_path()]
        # Watch the directory to see files being created or replaced; until it exists, its parent.
        wanted.append(directory if os.path.isdir(directory) else appearance.config_home())
        watched = set(self._watcher.files()) | set(self._watcher.directories())
        present = {str(path) for path in wanted if os.path.exists(path)}
        if watched - present:
            self._watcher.removePaths(sorted(watched - present))
        if present - watched:
            self._watcher.addPaths(sorted(present - watched))

    def _shutdown(self) -> None:
        if self._watcher is not None:
            self._watcher.deleteLater()
            self._watcher = None
        if self._polisher is not None:
            self._polisher.remove()
            self._polisher = None
        self._app = None


def _add_icon_search_paths() -> None:
    paths = list(QIcon.themeSearchPaths())
    wanted = []
    checkout = Path(__file__).resolve().parents[3] / "icons"
    if os.path.isfile(checkout / "Boswas-Prism" / "index.theme"):
        wanted.append(str(checkout))
    data_home = os.environ.get("XDG_DATA_HOME") or ""
    wanted.append(str((Path(data_home) if data_home.startswith("/") else Path.home() / ".local/share") / "icons"))
    for directory in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if directory.startswith("/"):
            wanted.append(str(Path(directory) / "icons"))
    for path in wanted:
        if path not in paths:
            paths.append(path)
    QIcon.setThemeSearchPaths(paths)


_manager: ThemeManager | None = None


def manager() -> ThemeManager:
    """The theme manager of this process (created on first use)."""
    global _manager
    if _manager is None:
        _manager = ThemeManager()
    return _manager


def current_theme() -> Theme:
    """The theme in use now."""
    return manager().theme


theme = current_theme            # public name: fluent.theme()


def apply(app: QApplication | None = None, *, scheme: str | None = None, watch: bool = True) -> ThemeManager:
    """Style ``app`` (default: the running QApplication) and follow the desktop's scheme.

    ``scheme`` fixes the scheme instead of following the desktop. ``watch=False``
    does not watch the configuration files (tests that switch by hand).
    Calling it again is harmless.
    """
    app = app or QApplication.instance()
    if app is None:
        raise RuntimeError("fluent.apply() needs a QApplication")
    themes = manager()
    if scheme is not None:
        themes.set_scheme(scheme)
    themes.apply(app, watch)
    return themes


def ensure_applied() -> None:
    """Apply the theme if a QApplication exists and has not been styled yet (windows call this)."""
    app = QApplication.instance()
    if app is not None and not manager().applied:
        manager().apply(app)


def font(style: str = "body") -> QFont:
    """The font of a step of the type ramp: caption, body, body-strong, body-large, subtitle, title, title-large."""
    return build_font(current_theme(), style)


def set_font(widget: QWidget, font: QFont) -> None:
    """Give ``widget`` a font that it keeps: ``widget.setFont(font)``, also for a widget that was shown before.

    Under the application's style sheet Qt notes the font a widget has when it is first shown, and puts
    that font back whenever the application is styled again (the scheme, the accent, the text size
    changed). A font set later with ``QWidget.setFont`` alone is therefore gone at the next such change;
    here Qt's note is rewritten too. Before a widget is shown, ``setFont`` is enough.

    A text box, a list or a scroll area that was shown does not pass its font on to its viewport any more
    (the box draws with its own font, so it looks right; what measures with the viewport's does not): the
    viewport gets it here.
    """
    widget.setFont(font)
    if widget.property(_STYLED_FONT) is not None:
        widget.setProperty(_STYLED_FONT, font)
    if isinstance(widget, QAbstractScrollArea):
        widget.viewport().setFont(font)


def grown(pixels: int, style: str = "body") -> int:
    """``pixels``, plus what a line of ``style`` text is higher than at the normal text size.

    For the height of a row or a control that is fixed and holds a line of text: with Accessibility > Text
    size at 100 % it is ``pixels``; at 200 %, where a line of body text is 17 px higher, 17 px more. The
    text is not cut at the top and bottom, and the room around it stays what the design gave it.

    The value is for the text size of now. A widget that keeps it (``setFixedHeight(grown(40))``) sets it
    again in ``fluent_text_size_changed()``, which the manager calls when the text size changes while the
    widget is open; so does one that keeps a width from ``scaled``.
    """
    theme = current_theme()
    if theme.text_scale == 100:
        return pixels
    normal = QFontMetrics(build_font(Theme(theme.scheme, theme.tokens), style)).height()
    return pixels + max(0, QFontMetrics(build_font(theme, style)).height() - normal)


def scaled(pixels: int) -> int:
    """``pixels`` in proportion to Accessibility > Text size: 100 stays 100 at 100 % and is 150 at 150 %.

    For a width that is fixed and holds text: a column of a table, a label beside a slider.
    """
    return round(pixels * current_theme().text_scale / 100)


def duration(name: str = "normal") -> int:
    """A motion duration in milliseconds (fast, normal, slow); 0 when the desktop asks for reduced motion."""
    themes = manager()
    return 0 if themes.reduced_motion else themes.theme.duration(name)


def easing(name: str = "decelerate") -> QEasingCurve:
    """A token easing curve (decelerate, accelerate, standard) for Qt animations."""
    x1, y1, x2, y2 = current_theme().curve(name)
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1.0, 1.0))
    return curve


def repolish(widget: QWidget) -> None:
    """Make the style sheet look at ``widget`` again after one of its dynamic properties changed."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    QWidget.update(widget)          # not widget.update(): item views shadow it (see _restyle)
