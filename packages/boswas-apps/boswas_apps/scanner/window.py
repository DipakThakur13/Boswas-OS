"""The window of Scanner, laid out like Windows Scan: the preview on the left, the choices on the right.

Choices: the scanner, its source (flatbed, feeder, both sides), the file type
(PDF, PNG, JPEG), the colour mode, the resolution and the folder. Preview
scans the glass quickly at a coarse resolution. Scan saves a picture at once
(PNG, JPEG: one file per page), or adds the pages to the document (PDF: scan
more pages, then Save PDF). Everything slow runs on a worker thread; Cancel
stops scanimage.
"""

from __future__ import annotations

import datetime as dt
import os

import boswas_fluent as fluent
from boswas_fluent import paint
from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QIcon, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QProgressBar, QSizePolicy, QVBoxLayout, QWidget)

from . import APP_ID, DISPLAY_NAME, output, sane

VERSION = "1.0"
PANEL_WIDTH = 344
THUMB = 96
POLL_MS = 120
FILE_TYPES = (("pdf", "PDF document"), ("png", "PNG picture"), ("jpeg", "JPEG picture"))


class GlassCard(QWidget):
    """A card of glass (with glass off, the opaque card) with the card radius; its content is laid out inside."""

    def paintEvent(self, _event) -> None:
        paint.glass(QPainter(self), QRectF(self.rect()), "card", radius=fluent.theme().radius("card"))


class Preview(QLabel):
    """The preview: the last preview or page, scaled to fit with round corners and a soft shadow, or the scanner
    icon and a hint while there is none."""

    MARGIN = 24
    ICON = 48

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(320, 320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Preview")
        self.image: QImage | None = None
        self._page: QPixmap | None = None
        self.hint = "Put a document on the scanner's glass and choose Preview, or choose Scan."
        self.setText(self.hint)
        self.setWordWrap(True)

    def show_image(self, image: QImage | None) -> None:
        self.image = image
        self._fit()

    def page_pixmap(self) -> QPixmap | None:
        """What is shown of the page, scaled to fit (None while the hint is shown)."""
        return self._page

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        if self.image is None or self.image.isNull():
            self._page = None
            self.setText(self.hint)
            self.update()
            return
        ratio = self.devicePixelRatioF()
        room = 2 * self.MARGIN
        size = QSize(max(1, int((self.width() - room) * ratio)), max(1, int((self.height() - room) * ratio)))
        pixmap = QPixmap.fromImage(self.image.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
        pixmap.setDevicePixelRatio(ratio)
        self._page = pixmap
        self.setText("")
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._page is not None:
            ratio = self._page.devicePixelRatio()
            width, height = self._page.width() / ratio, self._page.height() / ratio
            box = QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)
            radius = fluent.theme().radius("control")
            paint.shadow(painter, box, radius, "tooltip")
            clip = QPainterPath()
            clip.addRoundedRect(box, radius, radius)
            painter.save()
            painter.setClipPath(clip)
            painter.drawPixmap(box, self._page, QRectF(self._page.rect()))
            painter.restore()
            paint.rounded_rect(painter, box, radius, None, "stroke-surface")
            return
        metrics = QFontMetrics(fluent.font("body"))
        text_width = min(self.width() - 2 * self.MARGIN, 360)
        flags = int(Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap)
        text = metrics.boundingRect(0, 0, text_width, 1000, flags, self.hint)
        total = self.ICON + 16 + text.height()
        top = (self.height() - total) / 2
        icon_box = QRectF((self.width() - self.ICON) / 2, top, self.ICON, self.ICON)
        fluent.icon("boswas-scanner", "scanner").paint(painter, icon_box.toRect())
        painter.setFont(fluent.font("body"))
        painter.setPen(fluent.qcolor("text-secondary"))
        painter.drawText(QRectF((self.width() - text_width) / 2, icon_box.bottom() + 16, text_width, text.height()),
                         flags, self.hint)


def rounded_thumbnail(image: QImage, side: int = THUMB) -> QPixmap:
    """A page reduced to fit ``side`` pixels, with round corners (the control radius)."""
    small = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    pixmap = QPixmap(small.size())
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    radius = fluent.theme().radius("control")
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(pixmap.rect()), radius, radius)
    painter.setClipPath(clip)
    painter.drawImage(0, 0, small)
    painter.end()
    return pixmap


class ScannerWindow(fluent.FluentWindow):
    """Scanner. What reaches outside (scanimage's path, the environment, the folder chooser, opening a folder) is
    an attribute tests replace."""

    def __init__(self, arguments: list[str] | None = None, *, environ=None) -> None:
        super().__init__(APP_ID, DISPLAY_NAME, icon="boswas-scanner", size=(1080, 720), minimum_size=(760, 540))
        self.environ = dict(os.environ if environ is None else environ)
        self.worker = fluent.Worker(self, max_threads=2)
        self.open_path = fluent.open_path
        self.choose_folder = self._choose_folder
        self.work = sane.WorkFolder(self.environ)
        self.scanners: list[sane.Scanner] = []
        self.options: dict[str, sane.Options] = {}
        self.pages: list[output.Page] = []
        self.job: sane.Job | None = None
        self.busy_text = ""
        self.folder = sane.default_folder(self.environ)
        self.last_saved = ""
        self._build()
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._show_progress)
        self.refresh()

    # --- layout ---
    def _combo(self, name: str) -> QComboBox:
        box = QComboBox(self)
        box.setAccessibleName(name)
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(12)
        return box

    def _build(self) -> None:
        body = QWidget(self)
        row = QHBoxLayout(body)
        row.setContentsMargins(16, 12, 16, 16)
        row.setSpacing(16)
        left = GlassCard(body)
        left.setObjectName("scannerStage")
        stage = QVBoxLayout(left)
        stage.setContentsMargins(8, 8, 8, 8)
        stage.setSpacing(8)
        self.preview = Preview(left)
        stage.addWidget(self.preview, 1)
        self.strip = QListWidget(left)
        self.strip.setViewMode(QListWidget.ViewMode.IconMode)
        self.strip.setFlow(QListWidget.Flow.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setIconSize(QSize(THUMB, THUMB))
        self.strip.setFixedHeight(THUMB + 44)
        self.strip.setAccessibleName("Scanned pages")
        self.strip.currentRowChanged.connect(self._page_chosen)
        self.strip.hide()
        stage.addWidget(self.strip)
        row.addWidget(left, 1)

        panel = self.panel = GlassCard(body)
        self.fluent_text_size_changed()
        side = QVBoxLayout(panel)
        side.setContentsMargins(20, 16, 20, 20)
        side.setSpacing(6)

        def field(label: str, widget: QWidget) -> QWidget:
            caption = fluent.Label(label, "body", panel)
            caption.setBuddy(widget)
            side.addWidget(caption)
            side.addWidget(widget)
            return widget

        scanner_row = QWidget(panel)
        scanner_line = QHBoxLayout(scanner_row)
        scanner_line.setContentsMargins(0, 0, 0, 0)
        scanner_line.setSpacing(6)
        self.scanner_box = self._combo("Scanner")
        self.scanner_box.currentIndexChanged.connect(lambda _i: self._scanner_chosen())
        self.refresh_button = fluent.IconButton(fluent.icon("view-refresh-symbolic"), "Look for scanners again",
                                                scanner_row)
        self.refresh_button.clicked.connect(self.refresh)
        scanner_line.addWidget(self.scanner_box, 1)
        scanner_line.addWidget(self.refresh_button)
        field("Scanner", scanner_row)
        self.scanner_box.setAccessibleName("Scanner")
        self.source_box = field("Source", self._combo("Source"))
        self.type_box = field("File type", self._combo("File type"))
        for key, label in FILE_TYPES:
            self.type_box.addItem(label, key)
        self.type_box.currentIndexChanged.connect(lambda _i: self._sync())
        self.mode_box = field("Colour mode", self._combo("Colour mode"))
        self.resolution_box = field("Resolution (DPI)", self._combo("Resolution"))
        folder_row = QWidget(panel)
        folder_line = QHBoxLayout(folder_row)
        folder_line.setContentsMargins(0, 0, 0, 0)
        self.folder_label = fluent.Label("", "caption", folder_row, tone="secondary", wrap=True)
        self.folder_button = fluent.HyperlinkButton("Change", folder_row)
        self.folder_button.setAccessibleName("Change the folder scans are saved in")
        self.folder_button.clicked.connect(self.change_folder)
        folder_line.addWidget(self.folder_label, 1)
        folder_line.addWidget(self.folder_button)
        field("Save file to", folder_row)
        side.addSpacing(8)
        buttons = QWidget(panel)
        line = QHBoxLayout(buttons)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        self.preview_button = fluent.Button("Preview", buttons)
        self.preview_button.clicked.connect(self.start_preview)
        self.scan_button = fluent.Button("Scan", buttons, accent=True)
        self.scan_button.clicked.connect(self.start_scan)
        line.addWidget(self.preview_button, 1)
        line.addWidget(self.scan_button, 1)
        side.addWidget(buttons)
        self.document = QWidget(panel)
        doc = QVBoxLayout(self.document)
        doc.setContentsMargins(0, 4, 0, 0)
        doc.setSpacing(6)
        self.pages_label = fluent.Label("", "caption", self.document, tone="secondary")
        doc_buttons = QHBoxLayout()
        self.save_button = fluent.Button("Save PDF", self.document, accent=True)
        self.save_button.clicked.connect(self.save_document)
        self.clear_button = fluent.Button("Discard pages", self.document)
        self.clear_button.clicked.connect(self.discard_pages)
        doc_buttons.addWidget(self.save_button, 1)
        doc_buttons.addWidget(self.clear_button, 1)
        doc.addWidget(self.pages_label)
        doc.addLayout(doc_buttons)
        side.addWidget(self.document)
        self.progress = QProgressBar(panel)
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Scan progress")
        self.progress_label = fluent.Label("", "caption", panel, tone="secondary")
        self.cancel_button = fluent.Button("Cancel", panel)
        self.cancel_button.clicked.connect(self.cancel)
        for widget in (self.progress, self.progress_label, self.cancel_button):
            side.addWidget(widget)
            widget.hide()
        self.notice = fluent.InfoBar("info", parent=panel)
        self.notice.hide()
        self.notice_action = self.notice.set_action("Open folder")
        self.notice_action.clicked.connect(self.open_folder)
        side.addWidget(self.notice)
        side.addStretch(1)
        row.addWidget(panel)
        self.set_content(body)
        self.add_shortcut("Ctrl+Return", self.start_scan)
        self._show_folder()

    def fluent_text_size_changed(self) -> None:
        """The width of the panel: at first, and when the text size changes while the window is open."""
        # Its choices are text: wider with Accessibility > Text size, up to half as wide again.
        self.panel.setFixedWidth(min(fluent.scaled(PANEL_WIDTH), PANEL_WIDTH * 3 // 2))

    # --- reading the scanners ---
    def refresh(self) -> None:
        if self.job is not None:
            return
        self._busy("Looking for scanners…")
        environ = self.environ

        def work():
            return sane.parse_scanners(sane.run_query(sane.list_argv(), sane.LIST_TIMEOUT, environ))

        self.worker.submit(work, on_done=self._scanners_found, on_error=self._failed)

    def _scanners_found(self, scanners: list) -> None:
        self._idle()
        self.scanners = scanners
        chosen = self.scanner_box.currentData()
        self.scanner_box.blockSignals(True)
        self.scanner_box.clear()
        for scanner in scanners:
            self.scanner_box.addItem(scanner.title, scanner.device)
            self.scanner_box.setItemData(self.scanner_box.count() - 1, scanner.kind, Qt.ItemDataRole.ToolTipRole)
        index = self.scanner_box.findData(chosen)
        self.scanner_box.setCurrentIndex(index if index >= 0 else 0)
        self.scanner_box.blockSignals(False)
        if not scanners:
            self.say("warning", "No scanner was found. Switch the scanner on and connect it, then look again.",
                     folder=False)
        else:
            self.notice.hide()
        self._scanner_chosen()

    def _scanner_chosen(self) -> None:
        device = self.scanner_box.currentData()
        if not device:
            self._fill_choices(None)
            return
        if device in self.options:
            self._fill_choices(self.options[device])
            return
        self._busy("Reading the scanner's options…")
        environ = self.environ

        def work():
            return sane.parse_options(sane.run_query(sane.options_argv(device), sane.OPTIONS_TIMEOUT, environ))

        def done(options) -> None:
            self.options[device] = options
            self._idle()
            if self.scanner_box.currentData() == device:
                self._fill_choices(options)

        self.worker.submit(work, on_done=done, on_error=self._failed)

    def _fill_choices(self, options: sane.Options | None) -> None:
        for box in (self.source_box, self.mode_box, self.resolution_box):
            box.clear()
        if options is not None:
            for source in options.sources:
                self.source_box.addItem(sane.source_label(source), source)
            for mode in options.modes:
                self.mode_box.addItem(sane.mode_label(mode), mode)
            for resolution in options.resolutions:
                self.resolution_box.addItem(str(resolution), resolution)
            for box, value in ((self.source_box, options.default_source), (self.mode_box, options.default_mode),
                               (self.resolution_box, 300 if options.accepts_resolution(300)
                                else options.default_resolution)):
                index = box.findData(value)
                if index >= 0:
                    box.setCurrentIndex(index)
            colour = next((i for i in range(self.mode_box.count())
                           if sane.mode_label(self.mode_box.itemData(i)) == "Colour"), -1)
            if colour >= 0:
                self.mode_box.setCurrentIndex(colour)
        for box in (self.source_box, self.mode_box, self.resolution_box):
            box.setEnabled(box.count() > 1)
        self._sync()

    # --- scanning ---
    def request(self, preview: bool = False) -> sane.Request:
        return sane.Request(self.scanner_box.currentData() or "", self.source_box.currentData() or "",
                            self.mode_box.currentData() or "", int(self.resolution_box.currentData() or 300), preview)

    def start_preview(self) -> None:
        self._start(preview=True)

    def start_scan(self) -> None:
        self._start(preview=False)

    def _start(self, preview: bool) -> None:
        device = self.scanner_box.currentData()
        options = self.options.get(device or "")
        if self.job is not None or options is None:
            return
        request = self.request(preview)
        feeder = bool(request.source) and request.source in options.feeder_sources()
        batch = feeder and not preview
        try:
            target = self.work.new_folder() if batch else self.work.new_file()
            command = sane.scan_argv(request, options, target, batch=batch)
            job = sane.Job(command, self.environ)
            job.start()
        except (sane.ScanError, OSError) as exc:
            self.say("error", str(exc), folder=False)
            return
        self.job = job
        self._busy("Previewing…" if preview else "Scanning…", progress=True)
        resolution = sane.preview_resolution(options) if preview else request.resolution

        def work():
            code = job.wait()
            if job.cancelled:
                return None
            paths = sane.batch_pages(target) if batch else ([target] if os.path.exists(target) and
                                                            os.path.getsize(target) > 0 else [])
            if not paths:
                message = job.error() or (f"scanimage ended with exit code {code}." if code else
                                          "The scanner sent nothing.")
                raise sane.ScanError(message)
            return [output.read_page(path, resolution) for path in paths]

        def done(pages) -> None:
            self.job = None
            self._idle()
            if pages is None:
                self.say("info", "The scan was cancelled.", folder=False)
                return
            self._scanned(pages, preview)

        def failed(exc) -> None:
            self.job = None
            self._failed(exc)

        self.worker.submit(work, on_done=done, on_error=failed)

    def _scanned(self, pages: list, preview: bool) -> None:
        if preview:
            self.preview.show_image(self._image(pages[0]))
            self.notice.hide()
            return
        kind = self.type_box.currentData()
        if kind == "pdf":
            self.pages.extend(pages)
            for page in pages:
                self._add_thumbnail(page)
            self.preview.show_image(self._image(pages[-1]))
            self.say("info", f"{len(pages)} page{'s' if len(pages) != 1 else ''} scanned. Scan more pages, or "
                             "save the PDF.", folder=False)
            self._sync()
            return
        self.preview.show_image(self._image(pages[-1]))
        self._save_pictures(pages, kind)

    def _image(self, page: output.Page) -> QImage | None:
        try:
            return output.load(page)
        except output.OutputError as exc:
            self.say("error", str(exc), folder=False)
            return None

    def _add_thumbnail(self, page: output.Page) -> None:
        image = self._image(page)
        icon = QIcon(rounded_thumbnail(image)) if image else QIcon()
        item = QListWidgetItem(icon, f"Page {self.strip.count() + 1}")
        self.strip.addItem(item)
        self.strip.show()

    def _page_chosen(self, row: int) -> None:
        if 0 <= row < len(self.pages):
            self.preview.show_image(self._image(self.pages[row]))

    def _stamp(self) -> str:
        return dt.datetime.now().strftime("%Y-%m-%d %H%M%S")

    def _save_pictures(self, pages: list, kind: str) -> None:
        folder, stamp = self.folder, self._stamp()
        self._busy("Saving…")

        def work():
            os.makedirs(folder, mode=0o755, exist_ok=True)
            saved = []
            for number, page in enumerate(pages, 1):
                target = sane.file_name(folder, stamp, output.EXTENSIONS[kind], number if len(pages) > 1 else None)
                saved.append(output.save_image(page, target, kind))
            return saved

        self.worker.submit(work, on_done=self._saved, on_error=self._failed)

    def save_document(self) -> None:
        if not self.pages or self.job is not None:
            return
        folder, pages, stamp = self.folder, list(self.pages), self._stamp()
        self._busy("Saving the PDF…")

        def work():
            os.makedirs(folder, mode=0o755, exist_ok=True)
            return [output.save_pdf(pages, sane.file_name(folder, stamp, "pdf"), f"Scan {stamp}")]

        def done(saved) -> None:
            self._saved(saved)
            self.discard_pages(ask=False)

        self.worker.submit(work, on_done=done, on_error=self._failed)

    def _saved(self, saved: list) -> None:
        self._idle()
        self.last_saved = saved[-1] if saved else ""
        names = ", ".join(os.path.basename(path) for path in saved[:3]) + ("…" if len(saved) > 3 else "")
        self.say("success", f"Saved {names} in {self.folder}.")

    def discard_pages(self, ask: bool = True) -> None:
        if ask and self.pages and not self.ask("Discard the scanned pages?",
                                               "They have not been saved.", "Discard"):
            return
        self.pages.clear()
        self.strip.clear()
        self.strip.hide()
        self._sync()

    def cancel(self) -> None:
        if self.job is not None:
            self.job.cancel()
            self.progress_label.setText("Stopping…")

    # --- the folder ---
    def _choose_folder(self) -> str:
        return QFileDialog.getExistingDirectory(self, "Save scans in", self.folder)

    def change_folder(self) -> None:
        folder = self.choose_folder()
        if folder and os.path.isabs(folder):
            self.folder = folder
            self._show_folder()

    def _show_folder(self) -> None:
        home = self.environ.get("HOME") or ""
        shown = "~" + self.folder[len(home):] if home and self.folder.startswith(home + "/") else self.folder
        self.folder_label.setText(shown)
        self.folder_label.setToolTip(self.folder)

    def open_folder(self) -> None:
        if os.path.isdir(self.folder):
            self.open_path(self.folder)

    # --- state ---
    def say(self, severity: str, text: str, *, folder: bool = True) -> None:
        """A notice beside the choices; with ``folder``, its button opens the folder of the scans."""
        self.notice.show_message(severity, text)
        self.notice_action.setVisible(folder)

    def _busy(self, text: str, progress: bool = False) -> None:
        self.busy_text = text
        self.progress_label.setText(text)
        self.progress_label.show()
        self.progress.setVisible(progress)
        self.progress.setValue(0)
        self.cancel_button.setVisible(progress)
        if progress:
            self._timer.start()
        self._sync()

    def _idle(self) -> None:
        self.busy_text = ""
        self._timer.stop()
        for widget in (self.progress, self.progress_label, self.cancel_button):
            widget.hide()
        self._sync()

    def _show_progress(self) -> None:
        if self.job is not None:
            self.progress.setValue(int(self.job.progress))
            self.progress_label.setText(f"{self.busy_text} {int(self.job.progress)} %")

    def _failed(self, exc: Exception) -> None:
        self._idle()
        if isinstance(exc, (sane.ScanError, output.OutputError)):
            self.say("error", str(exc), folder=False)
        elif isinstance(exc, OSError):
            self.say("error", f"The scan could not be saved ({exc.strerror or exc}).", folder=False)
        else:
            self.say("error", f"Unexpected error ({type(exc).__name__}).", folder=False)

    def _sync(self) -> None:
        idle = not self.busy_text and self.job is None
        ready = idle and bool(self.scanner_box.currentData()) and (self.scanner_box.currentData() in self.options)
        self.preview_button.setEnabled(ready)
        self.scan_button.setEnabled(ready)
        self.refresh_button.setEnabled(idle)
        self.scanner_box.setEnabled(idle and self.scanner_box.count() > 0)
        pdf = self.type_box.currentData() == "pdf"
        self.document.setVisible(pdf and bool(self.pages))
        self.pages_label.setText(f"{len(self.pages)} page{'s' if len(self.pages) != 1 else ''} in this PDF")
        self.save_button.setEnabled(idle and bool(self.pages))
        self.save_button.setText(f"Save PDF ({len(self.pages)})" if self.pages else "Save PDF")
        self.scan_button.setText("Scan more" if pdf and self.pages else "Scan")
        self.type_box.setEnabled(idle and not self.pages)

    def closeEvent(self, event) -> None:
        if self.pages and not self.ask("Close Scanner?", f"{len(self.pages)} scanned page"
                                       f"{'s are' if len(self.pages) != 1 else ' is'} not saved.", "Close"):
            event.ignore()
            return
        if self.job is not None:
            self.job.cancel()
        self.worker.shutdown()
        self.work.remove()
        super().closeEvent(event)
