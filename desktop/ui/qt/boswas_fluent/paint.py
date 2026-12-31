"""Painting helpers for widgets that draw themselves, in token colours.

Every function takes colours by token name (``"card"``, ``"stroke-surface"``,
``"fill-control-hover"``: anything ``Theme.rgba`` accepts) and looks them up
in the current theme when it paints, so a widget built on them follows a
scheme change with a plain ``update()``.

``glass`` (and ``card``, which uses it) draws Boswas glass while it is on
(``glass.py``) and the opaque surface otherwise, so a widget painted with
it needs no code of its own for either look.
"""

from __future__ import annotations

import math
from collections import OrderedDict

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap)

from . import icons
from .theming import current_theme, qcolor

STATUS_KINDS = ("info", "success", "warning", "danger", "attention", "neutral", "busy")
_STATUS_COLOURS = {"info": "info", "success": "success", "warning": "warning", "danger": "danger",
                   "attention": "danger", "neutral": "text-muted", "busy": "accent-text"}
_ALIASES = {"error": "danger", "critical": "danger", "ok": "success"}


def status_kind(kind: str) -> str:
    """Normalise a status name: ``error`` and ``critical`` are ``danger``, ``ok`` is ``success``."""
    kind = _ALIASES.get(kind, kind)
    return kind if kind in STATUS_KINDS else "info"


def status_colour(kind: str) -> str:
    """The token colour name of a status kind."""
    return _STATUS_COLOURS[status_kind(kind)]


def rounded_rect(painter: QPainter, rect: QRect | QRectF, radius: float, fill: str | QColor | None = None,
                 stroke: str | QColor | None = None, width: float = 1.0) -> None:
    """A rounded rectangle whose outline lies inside ``rect``, on whole pixels."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    box = QRectF(rect)
    if stroke is not None:
        half = width / 2
        box = box.adjusted(half, half, -half, -half)
        painter.setPen(QPen(qcolor(stroke) if isinstance(stroke, str) else stroke, width))
    else:
        painter.setPen(Qt.PenStyle.NoPen)
    if fill is not None:
        painter.setBrush(qcolor(fill) if isinstance(fill, str) else fill)
    else:
        painter.setBrush(Qt.BrushStyle.NoBrush)
    radius = max(0.0, min(radius, box.width() / 2, box.height() / 2))
    painter.drawRoundedRect(box, radius, radius)
    painter.restore()


def card(painter: QPainter, rect: QRect | QRectF, *, fill: str = "card", stroke: str | None = "stroke-surface",
         radius: float | None = None, state: str = "rest") -> None:
    """The surface of a card: filled, with the one-pixel surface outline and the card radius. A card of the
    card colour is glass while Boswas glass is on (``glass``); ``state`` adds the hover or pressed layer."""
    radius = current_theme().radius("card") if radius is None else radius
    if fill == "card" and stroke == "stroke-surface":
        glass(painter, rect, "card", state=state, radius=radius)
        return
    rounded_rect(painter, rect, radius, fill, stroke)
    if state in _STATE_LAYERS:
        rounded_rect(painter, rect, radius, _STATE_LAYERS[state])


GLASS_KINDS = ("card", "pane", "flyout")
_SOLID = {"card": "card", "pane": None, "flyout": "flyout"}
_STATE_LAYERS = {"hover": "fill-subtle-hover", "pressed": "fill-subtle-pressed"}
_GLOW_HEIGHT = 36.0          # logical pixels below the top edge that the inner glow reaches at most
_HIGHLIGHT_DEPTH = 10.0      # how far down the sides the top highlight runs before it is the plain edge
# Glass surfaces (and, with glass off, the opaque surfaces they replace) are drawn once per size, state and
# theme into a pixmap and copied from then on (a copy costs a tenth of drawing them, a hundredth when only a part
# is repainted); this many bytes of them are kept.
GLASS_CACHE_BYTES = 24 << 20
# Bytes of transparent rows kept above and below the surface in each cached pixmap, which is drawn from the rows
# in between. Qt's AVX2 SourceOver blend (qdrawhelper_avx2.cpp, BLEND_SOURCE_OVER_ARGB32_AVX2) reads up to seven
# pixels before the first and after the last pixel of every row with masked loads. A processor never faults on
# the masked-out part, but QEMU's emulation without KVM (TCG, 7.2 to at least 10.0) loads all 32 bytes of a
# VPMASKMOVD and faults when they reach an unmapped page; malloc puts a large pixmap at the start of a mapping
# of its own, so drawing it from its first row ended Files with SIGSEGV on the installation image under QEMU.
# With these rows every read stays inside the pixmap's buffer.
GLASS_PAD_BYTES = 32
_glass_cache: OrderedDict[tuple, tuple[QPixmap, int]] = OrderedDict()
_glass_cache_bytes = 0
glass_renders = 0            # surfaces drawn into the cache (tests)


def glass(painter: QPainter, rect: QRect | QRectF, kind: str = "card", *, state: str = "rest",
          radius: float | None = None, outline: bool = True, fill: bool = True) -> None:
    """A surface of Boswas glass, or with glass off the opaque surface it replaces.

    ``kind``: ``card`` (cards and rows; opaque: the card colour), ``pane`` (a navigation pane or side bar;
    opaque: nothing, the window's own colour) or ``flyout`` (opaque: the flyout colour; under glass draw the
    backdrop first, ``glass.paint_backdrop``, for acrylic). ``state`` ``hover`` or ``pressed`` adds the grey
    state layer of the scheme (``fill-subtle-hover``/``-pressed``) and, on glass, a brighter top edge.
    Glass is the kind's tint at its token opacity, a white inner glow below the top edge and a hairline that
    is the white highlight at the top and a soft shadow at the bottom (``outline``; ``fill=False`` draws only
    the hairline).
    """
    from . import glass as _glass
    theme = current_theme()
    if radius is None:
        radius = 0.0 if kind == "pane" else float(theme.radius("flyout" if kind == "flyout" else "card"))
    on = _glass.enabled()
    draw = _glass_direct if on else _solid_direct
    box = QRectF(rect)
    if box.isEmpty():
        return
    width, height = round(box.width()), round(box.height())
    if abs(box.width() - width) > 0.01 or abs(box.height() - height) > 0.01 or width * height > 4_000_000:
        draw(painter, box, kind, state, radius, outline, fill, theme)
        return
    device = painter.device()
    ratio = round(device.devicePixelRatioF(), 3) if device is not None else 1.0
    key = (on, kind, state, width, height, round(radius, 2), outline, fill, ratio, theme.scheme, theme.accent,
           id(theme.tokens))
    cached = _glass_cache.get(key)
    if cached is None:
        cached = _glass_pixmap(key, QRectF(0, 0, width, height), draw, kind, state, radius, outline, fill, theme,
                               ratio)
    else:
        _glass_cache.move_to_end(key)
    pixmap, pad = cached
    rows = pixmap.height() - 2 * pad
    scale = pixmap.devicePixelRatio()
    painter.drawPixmap(QRectF(box.left(), box.top(), pixmap.width() / scale, rows / scale), pixmap,
                       QRectF(0, pad, pixmap.width(), rows))


def _solid_direct(painter: QPainter, box: QRectF, kind: str, state: str, radius: float, outline: bool, fill: bool,
                  theme) -> None:
    """The opaque surface that glass replaces: the kind's colour, the surface outline, the state layer."""
    layer = _STATE_LAYERS.get(state)
    solid = _SOLID.get(kind, "card") if fill else None
    if solid is not None or (outline and not fill):
        rounded_rect(painter, box, radius, solid, "stroke-surface" if outline else None)
    if layer is not None and fill:
        rounded_rect(painter, box, radius, layer)


def glass_pad_rows(device_width: int) -> int:
    """The transparent rows above and below a cached surface ``device_width`` pixels wide (GLASS_PAD_BYTES)."""
    return max(1, math.ceil(GLASS_PAD_BYTES / (4 * max(1, device_width))))


def _glass_pixmap(key: tuple, box: QRectF, draw, kind: str, state: str, radius: float, outline: bool, fill: bool,
                  theme, ratio: float) -> tuple[QPixmap, int]:
    global _glass_cache_bytes, glass_renders
    device_width, device_height = max(1, round(box.width() * ratio)), max(1, round(box.height() * ratio))
    pad = glass_pad_rows(device_width)
    pixmap = QPixmap(device_width, device_height + 2 * pad)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    canvas = QPainter(pixmap)
    canvas.translate(0, pad / ratio)
    draw(canvas, box, kind, state, radius, outline, fill, theme)
    canvas.end()
    glass_renders += 1
    size = pixmap.width() * pixmap.height() * 4
    _glass_cache[key] = (pixmap, pad)
    _glass_cache_bytes += size
    while _glass_cache_bytes > GLASS_CACHE_BYTES and len(_glass_cache) > 1:
        _old, (dropped, _pad) = _glass_cache.popitem(last=False)
        _glass_cache_bytes -= dropped.width() * dropped.height() * 4
    return pixmap, pad


def clear_glass_cache() -> None:
    """Forget the drawn glass surfaces (tests; a theme change makes new ones anyway)."""
    global _glass_cache_bytes
    _glass_cache.clear()
    _glass_cache_bytes = 0


def _glass_direct(painter: QPainter, box: QRectF, kind: str, state: str, radius: float, outline: bool, fill: bool,
                  theme) -> None:
    layer = _STATE_LAYERS.get(state)
    radius = max(0.0, min(radius, box.width() / 2, box.height() / 2))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    path = QPainterPath()
    path.addRoundedRect(box, radius, radius)
    if fill:
        painter.fillPath(path, qcolor(f"glass-{kind if kind in GLASS_KINDS else 'card'}", theme))
    if layer is not None and fill:
        painter.fillPath(path, qcolor(layer, theme))
    glow_colour = qcolor("glass-glow", theme)
    if fill and kind != "pane" and glow_colour.alpha() > 0:
        glow = QLinearGradient(box.topLeft(), box.topLeft() + QPointF(0, min(box.height() * 0.6, _GLOW_HEIGHT)))
        glow.setColorAt(0, glow_colour)
        glow_colour.setAlpha(0)
        glow.setColorAt(1, glow_colour)
        painter.fillPath(path, QBrush(glow))
    if outline:
        top = qcolor("glass-highlight-hover" if state in _STATE_LAYERS else "glass-highlight", theme)
        edge = QLinearGradient(box.topLeft(), box.bottomLeft())
        edge.setColorAt(0, top)
        edge.setColorAt(min(0.45, _HIGHLIGHT_DEPTH / max(box.height(), 1.0)), qcolor("stroke-surface", theme))
        edge.setColorAt(1, qcolor("glass-shadow", theme))
        painter.setPen(QPen(QBrush(edge), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        inner = max(0.0, radius - 0.5)
        painter.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), inner, inner)
    painter.restore()


def shadow(painter: QPainter, rect: QRect | QRectF, radius: float, elevation: str = "flyout") -> None:
    """A soft shadow around ``rect`` (drawn outside it), from an elevation token."""
    blur, offset, alpha = current_theme().elevation(elevation)
    if blur <= 0 or alpha <= 0:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    steps = max(4, min(int(blur), 24))
    base = QRectF(rect).translated(0, offset / 2)
    tint = qcolor("smoke")
    for step in range(steps):
        spread = (step + 0.5) * blur / steps / 2
        # A falling curve: most of the darkness sits close to the edge.
        strength = alpha * (1 - step / steps) ** 2 / steps * 2.2
        colour = QColor(tint)
        colour.setAlphaF(max(0.0, min(1.0, strength)))
        painter.setPen(QPen(colour, blur / steps / 2 + 1))
        painter.drawRoundedRect(base.adjusted(-spread, -spread, spread, spread), radius + spread, radius + spread)
    painter.restore()


def glyph(painter: QPainter, rect: QRect | QRectF, name: str, color: str = "text-secondary", size: int = 12,
          enabled: bool = True) -> None:
    """One of the toolkit's glyphs (chevron-down, close, check, more, ...) centred in ``rect``."""
    box = QRectF(rect)
    target = QRect(round(box.center().x() - size / 2), round(box.center().y() - size / 2), size, size)
    mode = QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled
    icons.glyph_icon(name, color).paint(painter, target, Qt.AlignmentFlag.AlignCenter, mode)


def status_badge(painter: QPainter, rect: QRect | QRectF, kind: str) -> None:
    """A status symbol with its own shape: i (info), check (success), triangle (warning), x (danger),
    ! (attention), dash (neutral), open ring (busy). No state is told by colour alone."""
    kind = status_kind(kind)
    theme = current_theme()
    box = QRectF(rect)
    side = min(box.width(), box.height())
    box = QRectF(box.center().x() - side / 2, box.center().y() - side / 2, side, side)
    tint = qcolor(_STATUS_COLOURS[kind], theme)
    mark = qcolor("surface" if kind == "neutral" else ("on-accent" if kind == "busy" else "on-status"), theme)

    def point(x: float, y: float) -> QPointF:
        return QPointF(box.left() + x * side, box.top() + y * side)

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    line = QPen(mark, max(1.4, side * 0.11), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    if kind == "busy":
        painter.setPen(QPen(tint, max(1.5, side * 0.11), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(box.adjusted(side * 0.12, side * 0.12, -side * 0.12, -side * 0.12), 90 * 16, -270 * 16)
    elif kind == "warning":
        path = QPainterPath(point(0.5, 0.08))
        path.lineTo(point(0.96, 0.9))
        path.lineTo(point(0.04, 0.9))
        path.closeSubpath()
        painter.setPen(QPen(tint, max(1.0, side * 0.08), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(tint)
        painter.drawPath(path)
        painter.setPen(line)
        painter.drawLine(point(0.5, 0.4), point(0.5, 0.6))
        painter.drawPoint(point(0.5, 0.76))
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        painter.drawEllipse(box.adjusted(side * 0.02, side * 0.02, -side * 0.02, -side * 0.02))
        painter.setPen(line)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "success":
            path = QPainterPath(point(0.29, 0.52))
            path.lineTo(point(0.44, 0.66))
            path.lineTo(point(0.72, 0.36))
            painter.drawPath(path)
        elif kind == "attention":
            painter.drawLine(point(0.5, 0.27), point(0.5, 0.55))
            painter.drawPoint(point(0.5, 0.73))
        elif kind == "danger":
            painter.drawLine(point(0.35, 0.35), point(0.65, 0.65))
            painter.drawLine(point(0.65, 0.35), point(0.35, 0.65))
        elif kind == "info":
            painter.drawPoint(point(0.5, 0.28))
            painter.drawLine(point(0.5, 0.46), point(0.5, 0.73))
        else:
            painter.drawLine(point(0.33, 0.5), point(0.67, 0.5))
    painter.restore()


def elided(painter: QPainter, rect: QRect | QRectF, text: str, font: QFont, color: str | QColor,
           flags: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter) -> None:
    """One line of plain text, cut with an ellipsis when it does not fit."""
    painter.save()
    painter.setFont(font)
    painter.setPen(qcolor(color) if isinstance(color, str) else color)
    box = QRectF(rect)
    painter.drawText(box, int(flags), QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight,
                                                                    math.floor(box.width())))
    painter.restore()
