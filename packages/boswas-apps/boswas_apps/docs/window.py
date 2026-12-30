"""The window of Boswas Docs: the chapters in the navigation pane, an article with its sections, search results.

The pane lists Home and the chapters by group. A chapter is an article: the text in a card, and beside it, where
the window is wide enough, the sections of the page to jump to. The search box above the chapters searches the
whole guide as you type; Enter opens the first place found. A link in an article shows another place of the
guide, or opens the page of Settings or the application it names (``links.py`` says what may be opened).

Nothing here goes online, and nothing typed or read is kept.
"""

from __future__ import annotations

from functools import partial

import boswas_fluent as fluent
from PySide6.QtCore import QPoint, QProcess, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QFontInfo, QTextCursor
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QScrollArea, QSizePolicy,
                               QTextBrowser, QVBoxLayout, QWidget)

from . import APP_ID, DISPLAY_NAME, links, render
from .guide import Chapter, Guide, Hit, load

HOME, SEARCH, ABOUT = "home", "search", "about"
CONTENT_MAX_WIDTH = 1000
ARTICLE_MAX_WIDTH = 860
OUTLINE_WIDTH = 220
OUTLINE_FROM = 760              # the width of an article page from which its sections are listed beside it
ZOOM_STEPS = (80, 90, 100, 110, 125, 150, 175, 200)
MAX_RESULTS = 40


def start_detached(argv: list[str]) -> bool:
    """Start a program of ``links.command`` and leave it running. Whether it could be started."""
    started = QProcess.startDetached(argv[0], argv[1:])
    return bool(started[0] if isinstance(started, tuple) else started)


def look(zoom: int = 100) -> render.Look:
    """The theme's colours and type for an article that lies on a card."""
    theme = fluent.theme()
    body = QFontInfo(fluent.font("body")).pixelSize() or theme.type("body").size
    return render.Look(text=theme.color("text"), secondary=theme.color("text-secondary"),
                       link=theme.color("accent-text"), key_fill=theme.over("fill-control", "card"),
                       note_fill=theme.over("fill-control", "card"), line=theme.over("stroke-divider", "card"),
                       family=fluent.manager().font_family(), mono="Hack", size=max(8, round(body * zoom / 100)))


class ArticleView(QTextBrowser):
    """One chapter as rich text. A click on a link (or Enter on it) emits ``link_activated`` with its target;
    the view itself goes nowhere."""

    link_activated = Signal(str)

    def __init__(self, chapter: Chapter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.chapter = chapter
        self.zoom = 100
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setProperty("fluentArticle", True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.setAccessibleName(chapter.title)
        self.setAccessibleDescription("Tab goes from link to link, Enter opens one.")
        self.document().setDocumentMargin(4)
        self._place = 0                             # the character at the top of the view: where the reader is
        self._laid_out_for = None                   # the theme the text stands in (None: being laid out again)
        self.anchorClicked.connect(self._clicked)
        self.highlighted.connect(self._hovered)
        self.verticalScrollBar().valueChanged.connect(self._moved)
        fluent.manager().changed.connect(self.restyle)
        self.restyle()

    def _moved(self, _value: int) -> None:
        # Where the reader is, noted while the text stands still. When the look changes (the text size, while
        # the window is open), Qt lays the text out again before restyle() hears of it, and the scroll bar
        # no longer says which line that was.
        if self._laid_out_for is fluent.theme():
            self._place = self.cursorForPosition(QPoint(0, 0)).position()

    def restyle(self, _theme=None) -> None:
        """Draw the chapter again in the theme's colours and text size (the place read is kept)."""
        self._laid_out_for = None
        self.document().setDefaultStyleSheet(render.stylesheet(look(self.zoom)))
        self.setHtml(render.chapter_html(self.chapter))
        QTimer.singleShot(0, self, self._return)    # when the text has been laid out again (never after the view)

    def _return(self) -> None:
        """Scroll back to the line the reader was at."""
        document = self.document()
        cursor = QTextCursor(document)
        cursor.setPosition(min(self._place, max(document.characterCount() - 1, 0)))
        document.size()                             # Qt lays a long text out in steps: all of it, now
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + self.cursorRect(cursor).top() if self._place else 0)
        self._laid_out_for = fluent.theme()

    def set_zoom(self, percent: int) -> None:
        if percent != self.zoom:
            self.zoom = percent
            self.restyle()

    def _clicked(self, url: QUrl) -> None:
        self.link_activated.emit(url.toString())

    def _hovered(self, url: QUrl) -> None:
        target = url.toString()
        tip = ""
        if target:
            try:
                link = links.parse(target)
            except links.LinkError:
                link = None
            if link is not None and link.kind != "topic":
                tip = "Opens " + links.describe(link)
        self.setToolTip(tip)


class ArticlePage(QWidget):
    """An article in a card and, beside it, the sections of the page."""

    def __init__(self, chapter: Chapter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.chapter = chapter
        self.setAccessibleName(chapter.title)
        row = QHBoxLayout(self)
        row.setContentsMargins(32, 0, 32, 24)
        row.setSpacing(24)
        self.card = fluent.Card(self, padding=20)
        self.card.setMaximumWidth(ARTICLE_MAX_WIDTH)
        self.card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.view = ArticleView(chapter, self.card)
        self.card.add(self.view)
        row.addWidget(self.card, 1)

        self.outline_box = QWidget(self)
        self.outline_box.setFixedWidth(OUTLINE_WIDTH)
        side = QVBoxLayout(self.outline_box)
        side.setContentsMargins(0, 4, 0, 0)
        side.setSpacing(8)
        side.addWidget(fluent.Label("On this page", "body-strong", self.outline_box))
        self.outline = QListWidget(self.outline_box)
        self.outline.setFrameShape(QFrame.Shape.NoFrame)
        self.outline.setAccessibleName("Sections of this page")
        self.outline.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.outline.setTextElideMode(Qt.TextElideMode.ElideRight)
        for _level, anchor, title in chapter.sections(deepest=2):
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, anchor)
            item.setToolTip(title)
            self.outline.addItem(item)
        self.outline.itemClicked.connect(self._jump)
        self.outline.itemActivated.connect(self._jump)
        side.addWidget(self.outline, 1)
        row.addWidget(self.outline_box)
        row.addStretch(0)
        self._has_sections = self.outline.count() > 1
        self.outline_box.setVisible(False)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.outline_box.setVisible(self._has_sections and self.width() >= OUTLINE_FROM)

    def _jump(self, item: QListWidgetItem) -> None:
        self.go_to(item.data(Qt.ItemDataRole.UserRole))

    def go_to(self, anchor: str) -> None:
        """Scroll to a section (to the top without one), now and once more when the text has been laid out at
        its size (a page that was just built is not yet)."""
        self._scroll(anchor)
        if anchor:
            QTimer.singleShot(0, self, partial(self._scroll, anchor))       # never after the page is gone

    def _scroll(self, anchor: str) -> None:
        if anchor:
            self.view.scrollToAnchor(anchor)
        else:
            self.view.verticalScrollBar().setValue(0)


class CardList(QWidget):
    """A scrolling column of cards and headings, as wide as a settings page."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget(self.scroll)
        self.content = QWidget(holder)
        self.content.setMaximumWidth(CONTENT_MAX_WIDTH)
        self.content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.content, 1)
        row.addStretch(0)
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(32, 0, 32, 24)
        holder_layout.addLayout(row)
        holder_layout.addStretch(1)
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(4)
        self.scroll.setWidget(holder)
        outer.addWidget(self.scroll)

    def clear(self) -> None:
        while self.body.count():
            widget = self.body.takeAt(0).widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def add_heading(self, text: str, first: bool = False) -> None:
        label = fluent.Label(text, "body-strong", self.content)
        label.setContentsMargins(0, 4 if first else 20, 0, 4)
        self.body.addWidget(label)

    def add_text(self, text: str) -> fluent.Label:
        label = fluent.Label(text, "body", self.content, tone="secondary", wrap=True)
        label.setContentsMargins(0, 0, 0, 8)
        self.body.addWidget(label)
        return label

    def add_card(self, title: str, description: str, icon: str, on_click) -> fluent.SettingsCard:
        card = fluent.SettingsCard(title, description, icon, None, self.content, clickable=True)
        card.clicked.connect(on_click)
        self.body.addWidget(card)
        return card


class DocsWindow(fluent.FluentWindow):
    """The guide. ``arguments``: at most one place to open (``guide.Guide.place`` says what names one)."""

    def __init__(self, arguments: list[str] | None = None, *, guide: Guide | None = None, starter=None) -> None:
        super().__init__(APP_ID, DISPLAY_NAME, navigation={"search": True, "back_button": True}, icon="boswas-docs",
                         size=(1180, 760), minimum_size=(560, 440))
        self.guide = guide if guide is not None else load()
        self.starter = starter if starter is not None else start_detached
        self.zoom = 100
        self.cards: dict[str, fluent.SettingsCard] = {}
        self.result_cards: list[fluent.SettingsCard] = []
        self.hits: list[Hit] = []
        self._before_search = HOME
        nav = self.navigation
        nav.set_search_filters_items(False)
        nav.search_box.setPlaceholderText("Search the guide")
        nav.search_box.setAccessibleName("Search the guide")

        nav.add_page(HOME, "Home", self._home(), icon="go-home-symbolic", heading="Welcome to Boswas OS",
                     tooltip="Every chapter of the guide")
        for group, chapters in self.guide.groups():
            nav.add_section(group)
            for chapter in chapters:
                nav.add_page(chapter.id, chapter.title, icon=chapter.icon, factory=partial(self._article, chapter),
                             keywords=chapter.keywords, tooltip=chapter.summary)
        self.results = CardList()
        nav.add_page(SEARCH, "Search results", self.results, icon="system-search-symbolic")
        nav.set_item_visible(SEARCH, False)
        self.status = nav.add_banner(fluent.InfoBar("info"))
        self.status.hide()

        nav.search_changed.connect(self._search)
        nav.search_submitted.connect(self._open_first)
        self.add_shortcut("find", nav.focus_search)
        self.add_shortcut("back", nav.go_back)
        self.add_shortcut("zoom_in", partial(self.step_zoom, 1))
        self.add_shortcut("zoom_out", partial(self.step_zoom, -1))
        self.add_shortcut("zoom_reset", partial(self.set_zoom, 100))
        self.add_shortcut("help", self.show_about)
        self.add_shortcut("close", self.close)
        self.add_shortcut("quit", self.close)
        self.handle_arguments(list(arguments or []))

    # --- pages ---

    def _home(self) -> CardList:
        page = CardList()
        page.add_text("How to use Boswas OS, chapter by chapter. Type in the search box to find a word anywhere in "
                      "the guide, or press F1 in a Boswas application to open the chapter about it.")
        for position, (group, chapters) in enumerate(self.guide.groups()):
            page.add_heading(group, first=position == 0)
            for chapter in chapters:
                self.cards[chapter.id] = page.add_card(chapter.title, chapter.summary, chapter.icon,
                                                       partial(self.show_place, chapter.id, ""))
        self.home = page
        return page

    def _article(self, chapter: Chapter) -> ArticlePage:
        page = ArticlePage(chapter)
        page.view.set_zoom(self.zoom)
        page.view.link_activated.connect(partial(self.activate, chapter=chapter.id))
        return page

    def article(self, chapter_id: str) -> ArticlePage:
        """The page of a chapter (built when first asked for)."""
        return self.navigation.page(chapter_id)

    # --- going to a place ---

    def handle_arguments(self, arguments: list[str]) -> None:
        """Open the place a start of the program names: the first argument, if any."""
        words = [word for word in arguments if word and not word.startswith("-")]
        if not words:
            return
        place = self.guide.place(words[0])
        if place is None:
            self.status.show_message("warning", f"The guide has no chapter \u201c{words[0][:80]}\u201d.")
            self.navigation.set_current(HOME)
            return
        self.show_place(*place)

    def show_place(self, chapter_id: str, anchor: str = "") -> None:
        """Show a chapter, scrolled to a section."""
        self.status.hide()
        if self.navigation.search_box.text():
            self.navigation.search_box.clear()
        self.navigation.set_current(chapter_id)
        page = self.article(chapter_id)
        page.go_to(anchor)
        page.view.setFocus()

    def show_about(self) -> None:
        if self.guide.has(ABOUT):
            self.show_place(ABOUT)

    def activate(self, target: str, chapter: str = "") -> None:
        """Do what a link of the guide asks: show a place, or open a page of Settings or an application."""
        try:
            link = links.parse(target)
        except links.LinkError:
            self.status.show_message("error", "This link of the guide cannot be opened.")
            return
        if link.kind == "topic":
            place = self.guide.place(f"{link.chapter or chapter}#{link.anchor}" if link.anchor
                                     else link.chapter or chapter)
            if place is None:
                self.status.show_message("error", "The guide has no such place.")
            else:
                self.show_place(*place)
            return
        name = links.describe(link)
        if self.starter(links.command(link)):
            self.status.hide()
        else:
            self.status.show_message("warning", f"{name} could not be opened. It may not be installed on this "
                                                "device.")

    # --- search ---

    def _search(self, text: str) -> None:
        nav = self.navigation
        query = text.strip()
        if not query:
            if nav.current() == SEARCH:
                nav.set_current(self._before_search if self._before_search in nav.keys() else HOME)
            return
        if nav.current() != SEARCH:
            self._before_search = nav.current() or HOME
        self.hits = self.guide.search(query, MAX_RESULTS)
        self.results.clear()
        self.result_cards = []
        if self.hits:
            count = len(self.hits)
            self.results.add_text(f"{count} place{'s' if count != 1 else ''} found. Enter opens the first.")
            for hit in self.hits:
                icon = self.guide.chapter(hit.chapter).icon
                self.result_cards.append(self.results.add_card(hit.title, hit.snippet, icon,
                                                               partial(self.show_place, hit.chapter, hit.anchor)))
        else:
            self.results.body.addWidget(fluent.EmptyState(
                f"Nothing found for \u201c{query[:60]}\u201d", "Try fewer words, or another word for the same thing.",
                "system-search-symbolic", None, self.results.content))
        nav.set_title(f"Search results for \u201c{query[:60]}\u201d")
        if nav.current() != SEARCH:
            nav.set_item_visible(SEARCH, True)
            nav.set_current(SEARCH)
            nav.set_item_visible(SEARCH, False)
        nav.search_box.setFocus()

    def _open_first(self, _text: str = "") -> None:
        if self.navigation.current() == SEARCH and self.hits:
            self.show_place(self.hits[0].chapter, self.hits[0].anchor)

    # --- text size ---

    def set_zoom(self, percent: int) -> None:
        self.zoom = min(max(percent, ZOOM_STEPS[0]), ZOOM_STEPS[-1])
        nav = self.navigation
        for key in nav.keys():
            if self.guide.has(key) and nav._entry(key).widget is not None:      # the articles that were built
                nav.page(key).view.set_zoom(self.zoom)

    def step_zoom(self, direction: int) -> None:
        nearest = min(range(len(ZOOM_STEPS)), key=lambda index: abs(ZOOM_STEPS[index] - self.zoom))
        self.set_zoom(ZOOM_STEPS[min(max(nearest + direction, 0), len(ZOOM_STEPS) - 1)])
