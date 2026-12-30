"""Icons and pictures of the Files window.

``symbolic(name)`` gives a one-colour action icon in the text colour of the
current scheme. Boswas Prism is asked first (through the toolkit). The
pack has few action icons, so the system icon theme (Breeze on Boswas OS)
is asked next; those icons come in their own fixed colour, and
``_TintEngine`` repaints them in the text colour each time they are drawn,
so they follow light and dark like the Prism ones.

``draw_rounded`` and ``rounded`` give pictures (thumbnails, the preview of
the details pane) the round corners of every other surface.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QIcon, QIconEngine, QImage, QPainter, QPixmap, QTransform

import boswas_fluent as fluent

_cache: dict[tuple, QIcon] = {}


class _TintEngine(QIconEngine):
    """Paints an icon of the system theme in the text colour. An engine written in Python belongs to Qt alone:
    its icon is made with ``fluent.icons.engine_icon`` and its clone is kept with ``keep_for_qt`` (both say why)."""

    def __init__(self, base: QIcon) -> None:
        super().__init__()
        self._base = base

    def clone(self) -> "_TintEngine":
        return fluent.icons.keep_for_qt(_TintEngine(self._base))

    def _render(self, size: QSize, mode: QIcon.Mode) -> QPixmap:
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        if not size.isEmpty():
            painter = QPainter(image)
            self._base.paint(painter, QRect(QPoint(0, 0), size))
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(image.rect(), fluent.qcolor("text-disabled" if mode == QIcon.Mode.Disabled else "text"))
            painter.end()
        return QPixmap.fromImage(image)

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        return self._render(size, mode)

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        ratio = painter.device().devicePixelRatioF() if painter.device() is not None else 1.0
        side = min(rect.width(), rect.height())
        pixmap = self._render(QSize(round(side * ratio), round(side * ratio)), mode)
        target = QRect(rect.x() + (rect.width() - side) // 2, rect.y() + (rect.height() - side) // 2, side, side)
        painter.drawPixmap(target, pixmap)


def path_of(name: str):
    """``fluent.icon_path`` that answers None when an icon directory cannot be read."""
    try:
        return fluent.icon_path(name)
    except OSError:
        return None


def symbolic(name: str, *fallbacks: str) -> QIcon:
    """The symbolic icon ``name`` (or the first fallback that exists), in the text colour. Empty when none exists."""
    key = (name, fallbacks)
    cached = _cache.get(key)
    if cached is not None:
        return cached
    result = QIcon()
    for candidate in (name, *fallbacks):
        full = candidate if candidate.endswith("-symbolic") else candidate + "-symbolic"
        if path_of(full) is not None:
            result = named(full)
            break
        if QIcon.hasThemeIcon(full):
            result = fluent.icons.engine_icon(_TintEngine(QIcon.fromTheme(full)))
            break
    _cache[key] = result
    return result


def named(name: str, *fallbacks: str) -> QIcon:
    """A coloured icon (a folder, a drive, an application) from Boswas Prism or the system theme."""
    try:
        return fluent.icon(name, *fallbacks)
    except OSError:                     # a directory of the icon search path that cannot be read
        return QIcon()


def app_icon(name: str) -> QIcon:
    """The icon of an application from its desktop entry: a theme name or an absolute path of an image."""
    key = ("app", name)
    cached = _cache.get(key)
    if cached is not None:
        return cached
    result = QIcon()
    if name.startswith("/"):
        pixmap = QPixmap(name) if len(name) < 4096 else QPixmap()
        if not pixmap.isNull():
            result = QIcon(pixmap)
    elif name:
        try:
            result = fluent.icon(name, symbolic=False)
        except OSError:
            result = QIcon()
    if result.isNull():
        result = named("application-x-executable")
    _cache[key] = result
    return result


def draw_rounded(painter: QPainter, target: QRect | QRectF, pixmap: QPixmap, radius: float) -> None:
    """``pixmap`` scaled into ``target`` with round corners. It is drawn as a textured brush, not clipped, so the
    corners are smooth; the radius is at most a quarter of the shorter side, so small pictures stay pictures."""
    box = QRectF(target)
    if pixmap.isNull() or box.isEmpty():
        return
    radius = max(0.0, min(radius, box.width() / 4, box.height() / 4))
    brush = QBrush(pixmap)
    brush.setTransform(QTransform(box.width() / pixmap.width(), 0, 0, box.height() / pixmap.height(),
                                  box.left(), box.top()))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(brush)
    painter.drawRoundedRect(box, radius, radius)
    painter.restore()


def rounded(pixmap: QPixmap, radius: float) -> QPixmap:
    """A copy of ``pixmap`` with round corners (transparent outside them)."""
    if pixmap.isNull():
        return pixmap
    out = QPixmap(pixmap.size())
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    draw_rounded(painter, QRectF(0, 0, pixmap.width(), pixmap.height()), pixmap, radius)
    painter.end()
    out.setDevicePixelRatio(pixmap.devicePixelRatio())
    return out
