"""Scanned pages to files (QtGui, no widgets): PNG, JPEG, and PDF with one page per scan.

A page is a PNG that scanimage wrote into the window's private folder,
read with a size limit (MAX_PIXELS) and its resolution. Files are written
atomically: a temporary file in the target folder, then a rename; an
existing file is never replaced (the names come from sane.file_name).
A PDF page has the paper size of the scan: pixels divided by the
resolution, so that it prints at its real size.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass

from PySide6.QtCore import QMarginsF, QRectF, QSizeF
from PySide6.QtGui import QImage, QImageReader, QPageLayout, QPageSize, QPainter, QPdfWriter

MAX_PIXELS = 200_000_000                   # 1200 dpi on A4 in colour is about 140 megapixels
FORMATS = ("pdf", "png", "jpeg")
EXTENSIONS = {"pdf": "pdf", "png": "png", "jpeg": "jpg"}
JPEG_QUALITY = 90


class OutputError(Exception):
    """A message for the user."""


@dataclass(frozen=True)
class Page:
    path: str                              # the PNG in the private folder
    resolution: int                        # dots per inch it was scanned at
    width: int
    height: int


def read_page(path: str, resolution: int) -> Page:
    """The size of a scanned page, checked before it is decoded (OutputError for a damaged or huge picture)."""
    reader = QImageReader(path)
    reader.setDecideFormatFromContent(True)
    size = reader.size()
    if not size.isValid() or size.width() <= 0 or size.height() <= 0:
        raise OutputError("The scanner sent a picture that cannot be read.")
    if size.width() * size.height() > MAX_PIXELS:
        raise OutputError("The scan is too large. Choose a lower resolution.")
    return Page(path, max(1, int(resolution)), size.width(), size.height())


def load(page: Page) -> QImage:
    reader = QImageReader(page.path)
    reader.setDecideFormatFromContent(True)
    reader.setAllocationLimit(max(256, MAX_PIXELS * 4 // (1024 * 1024)))
    image = reader.read()
    if image.isNull():
        raise OutputError(f"The scanned page could not be read ({reader.errorString()}).")
    return image


def _temporary(target: str) -> str:
    folder, name = os.path.split(target)
    return os.path.join(folder, f".{name}.{secrets.token_hex(6)}.part")


def _finish(temporary: str, target: str) -> None:
    try:
        if os.path.lexists(target):
            raise OutputError(f"{os.path.basename(target)} exists already.")
        os.link(temporary, target)              # never replaces a file that appeared meanwhile
    except OSError as exc:
        raise OutputError(f"{os.path.basename(target)} could not be saved ({exc.strerror or exc}).") from None
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass


def save_image(page: Page, target: str, kind: str) -> str:
    """One page as a PNG or JPEG picture, with its resolution recorded in the file."""
    if kind not in ("png", "jpeg"):
        raise OutputError("Choose PNG or JPEG.")
    image = load(page)
    dots_per_metre = round(page.resolution / 0.0254)
    image.setDotsPerMeterX(dots_per_metre)
    image.setDotsPerMeterY(dots_per_metre)
    temporary = _temporary(target)
    if kind == "jpeg" and image.hasAlphaChannel():
        image = image.convertToFormat(QImage.Format.Format_RGB32)
    if not image.save(temporary, "PNG" if kind == "png" else "JPG", -1 if kind == "png" else JPEG_QUALITY):
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise OutputError(f"{os.path.basename(target)} could not be written.")
    _finish(temporary, target)
    return target


def save_pdf(pages: list[Page], target: str, title: str = "Scan") -> str:
    """Every page in one PDF, each at the paper size it was scanned at."""
    if not pages:
        raise OutputError("There is no page to save.")
    temporary = _temporary(target)
    writer = QPdfWriter(temporary)
    writer.setTitle(title)
    writer.setCreator("Boswas Scanner")
    writer.setResolution(max(page.resolution for page in pages))
    painter: QPainter | None = None
    try:
        for index, page in enumerate(pages):
            size = QPageSize(QSizeF(page.width / page.resolution * 72.0, page.height / page.resolution * 72.0),
                             QPageSize.Unit.Point, "", QPageSize.SizeMatchPolicy.ExactMatch)
            layout = QPageLayout(size, QPageLayout.Orientation.Portrait, QMarginsF(0, 0, 0, 0))
            if index == 0:
                writer.setPageLayout(layout)
                painter = QPainter(writer)
                if not painter.isActive():
                    raise OutputError(f"{os.path.basename(target)} could not be written.")
            else:
                writer.setPageLayout(layout)
                writer.newPage()
            image = load(page)
            painter.drawImage(QRectF(0, 0, writer.width(), writer.height()), image)
    except OutputError:
        if painter is not None:
            painter.end()
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    painter.end()
    _finish(temporary, target)
    return target
