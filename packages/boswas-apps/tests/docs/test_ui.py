"""The window of Boswas Docs, driven offscreen: chapters, sections, links, search, text size, the two schemes.
Set BOSWAS_TEST_SHOTS to a folder to keep screenshots."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

try:
    import boswas_fluent as fluent
    from boswas_fluent import testing
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtGui import QFontMetrics
    PYSIDE = True
except ImportError:                     # the suite runs without PySide6 too
    PYSIDE = False

if PYSIDE:
    from boswas_apps.docs import guide as guide_module
    from boswas_apps.docs import links, window
    from boswas_apps.docs.window import DocsWindow
    BASE = testing.FluentTestCase
else:
    BASE = unittest.TestCase

SHOTS = os.environ.get("BOSWAS_TEST_SHOTS")


def contrast(first: str, second: str) -> float:
    def luminance(colour: str) -> float:
        parts = [int(colour[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [part / 12.92 if part <= 0.03928 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


@unittest.skipUnless(PYSIDE, "PySide6 is not installed")
class WindowTest(BASE):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guide = guide_module.load()

    def window(self, *arguments: str, width: int = 1180, height: int = 760) -> "DocsWindow":
        self.started: list[list[str]] = []
        self.can_start = True

        def starter(argv):
            self.started.append(list(argv))
            return self.can_start
        made = DocsWindow(list(arguments), guide=self.guide, starter=starter)
        self.show(made, width, height)
        testing.process()
        return made

    def shot(self, made, name: str) -> None:
        if SHOTS:
            testing.grab(made, Path(SHOTS) / f"docs-{name}.png")

    def message(self, made) -> tuple[str, str]:
        return (made.status.severity(), made.status.message()) if made.status.isVisible() else ("", "")

    # --- the pane and the pages ---

    def test_every_chapter_is_in_the_pane_and_on_the_first_page(self):
        made = self.window()
        nav = made.navigation
        self.assertEqual(nav.current(), window.HOME)
        self.assertEqual(nav.title(), "Welcome to Boswas OS")
        chapters = [chapter.id for chapter in self.guide.chapters]
        self.assertEqual([key for key in nav.keys() if key not in (window.HOME, window.SEARCH)], chapters)
        self.assertFalse(nav.is_item_visible(window.SEARCH))
        self.assertEqual(sorted(made.cards), sorted(chapters))
        self.assertEqual(nav.search_box.placeholderText(), "Search the guide")
        self.assertEqual(made.windowTitle(), "Boswas Docs")
        self.shot(made, "home")
        made.cards["files"].click()
        testing.process()
        self.assertEqual((nav.current(), nav.title()), ("files", "Files"))
        self.assertIs(made.focusWidget(), made.article("files").view)
        self.shot(made, "files")

    def test_no_title_is_cut_off_in_the_pane(self):
        made = self.window()
        nav = made.navigation
        metrics = QFontMetrics(nav.list.font())
        room = nav.list.viewport().width() - 60              # the icon, its margins and the row's inset
        for chapter in self.guide.chapters:
            self.assertLessEqual(metrics.horizontalAdvance(chapter.title), room, chapter.title)

    def test_an_article_shows_the_chapter_and_its_sections(self):
        made = self.window("windows")
        page = made.article("windows")
        text = page.view.toPlainText()
        chapter = self.guide.chapter("windows")
        self.assertTrue(text.startswith(chapter.summary))
        for _level, _anchor, title in chapter.sections():
            self.assertIn(title, text)
        self.assertNotIn("**", text)
        self.assertNotIn("](", text)
        outline = [page.outline.item(row).text() for row in range(page.outline.count())]
        self.assertEqual(outline, [title for _level, _anchor, title in chapter.sections(deepest=2)])
        self.assertTrue(page.outline_box.isVisible(), "beside the article in a wide window")
        self.assertEqual(page.view.accessibleName(), "Windows and desktops")
        self.assertEqual(page.outline.accessibleName(), "Sections of this page")
        # A section of the list scrolls the article there.
        last = page.outline.item(page.outline.count() - 1)
        self.assertEqual(page.view.verticalScrollBar().value(), 0)
        page.outline.itemClicked.emit(last)
        testing.process()
        self.assertGreater(page.view.verticalScrollBar().value(), 0)
        page.go_to("")
        self.assertEqual(page.view.verticalScrollBar().value(), 0)

    def test_in_a_narrow_window_the_sections_make_room_for_the_text(self):
        made = self.window("files", width=700, height=560)
        page = made.article("files")
        self.assertFalse(page.outline_box.isVisible())
        self.assertGreater(page.view.width(), 250)
        made.resize(1400, 800)
        testing.process()
        self.assertTrue(page.outline_box.isVisible())
        self.assertLessEqual(page.card.width(), window.ARTICLE_MAX_WIDTH, "lines stay short enough to read")

    # --- starting at a place ---

    def test_a_start_names_a_chapter_a_section_or_an_application(self):
        made = self.window("files#copying-and-moving")
        testing.process()
        self.assertEqual(made.navigation.current(), "files")
        self.assertGreater(made.article("files").view.verticalScrollBar().value(), 0)
        made.handle_arguments(["com.boswas.Camera"])            # what F1 in Camera passes
        testing.process()
        self.assertEqual(made.navigation.current(), "pictures")
        made.handle_arguments(["--new-window"])                 # no place named: stays
        self.assertEqual(made.navigation.current(), "pictures")
        made.handle_arguments(["no-such-chapter"])
        self.assertEqual(made.navigation.current(), window.HOME)
        self.assertEqual(self.message(made), ("warning", "The guide has no chapter “no-such-chapter”."))
        made.show_place("files")
        self.assertEqual(self.message(made), ("", ""), "a message goes when the next place is shown")

    def test_back_goes_to_the_chapter_shown_before(self):
        made = self.window()
        nav = made.navigation
        self.assertFalse(nav.back_button.isEnabled())
        made.show_place("files")
        made.show_place("terminal")
        self.assertTrue(nav.back_button.isEnabled())
        nav.back_button.click()
        self.assertEqual(nav.current(), "files")
        nav.go_back()
        self.assertEqual(nav.current(), window.HOME)

    # --- links ---

    def test_a_link_shows_a_place_or_opens_what_it_names(self):
        made = self.window("welcome")
        view = made.article("welcome").view
        view.anchorClicked.emit(QUrl("topic:start"))
        self.assertEqual(made.navigation.current(), "start")
        made.article("start").view.anchorClicked.emit(QUrl("settings:start"))
        self.assertEqual(self.started, [["/usr/bin/boswas-control-center", "--page", "start"]])
        self.assertEqual(made.navigation.current(), "start", "the guide stays where it is")
        made.activate("app:com.boswas.Files")
        self.assertEqual(self.started[-1], ["/usr/bin/boswas-files"])
        self.assertEqual(self.message(made), ("", ""))
        # A link within the chapter.
        made.show_place("files")
        made.article("files").view.anchorClicked.emit(QUrl("#keys"))
        testing.process()
        self.assertEqual(made.navigation.current(), "files")
        self.assertGreater(made.article("files").view.verticalScrollBar().value(), 0)

    def test_what_cannot_be_opened_is_said(self):
        made = self.window("files")
        self.can_start = False
        made.activate("settings:display")
        self.assertEqual(self.message(made),
                         ("warning", "Settings could not be opened. It may not be installed on this device."))
        made.activate("app:com.boswas.Camera")
        self.assertIn("Camera could not be opened.", self.message(made)[1])
        started = len(self.started)
        for wrong in ("https://example.com/", "file:///etc/passwd", "app:firefox-esr", "settings:--help", "x"):
            made.activate(wrong)
            self.assertEqual(self.message(made), ("error", "This link of the guide cannot be opened."), wrong)
        made.activate("topic:nowhere")
        self.assertEqual(self.message(made), ("error", "The guide has no such place."))
        made.activate("topic:files#nowhere")
        self.assertEqual(self.message(made), ("error", "The guide has no such place."))
        self.assertEqual(len(self.started), started, "nothing was started for any of them")

    def test_every_link_of_every_article_is_one_the_window_can_follow(self):
        made = self.window()
        for chapter in self.guide.chapters:
            html = made.article(chapter.id).view.toHtml()
            for target in chapter.targets():
                self.assertIn(f'href="{target}"', html, chapter.id)
                made.activate(target, chapter=chapter.id)
                self.assertNotEqual(self.message(made)[0], "error", f"{chapter.id}: {target}")
        self.assertTrue(all(argv[0].startswith("/usr/bin/boswas-") for argv in self.started))

    def test_a_link_that_leaves_the_guide_says_so(self):
        made = self.window("files")
        view = made.article("files").view
        view.highlighted.emit(QUrl("settings:default-apps"))
        self.assertEqual(view.toolTip(), "Opens Settings")
        view.highlighted.emit(QUrl("app:com.boswas.Photos"))
        self.assertEqual(view.toolTip(), "Opens Photos")
        view.highlighted.emit(QUrl("topic:desktop"))
        self.assertEqual(view.toolTip(), "")
        view.highlighted.emit(QUrl(""))
        self.assertEqual(view.toolTip(), "")
        self.assertFalse(view.openLinks())
        self.assertFalse(view.openExternalLinks())

    # --- search ---

    def test_typing_searches_the_whole_guide(self):
        made = self.window("files")
        nav = made.navigation
        testing.type_text(nav.search_box, "wifi password")
        testing.process()
        self.assertEqual(nav.current(), window.SEARCH)
        self.assertEqual(nav.title(), "Search results for “wifi password”")
        self.assertEqual(made.hits[0].chapter, "network")
        self.assertEqual(len(made.result_cards), len(made.hits))
        self.assertIs(made.focusWidget(), nav.search_box, "typing goes on")
        self.shot(made, "search")
        made.result_cards[0].click()
        testing.process()
        self.assertEqual(nav.current(), "network")
        self.assertEqual(nav.search_box.text(), "")
        self.assertGreater(made.article("network").view.verticalScrollBar().maximum(), 0)

    def test_enter_opens_the_first_place_and_clearing_goes_back(self):
        made = self.window("terminal")
        nav = made.navigation
        nav.search_box.setText("recovery key")
        testing.process()
        nav.search_submitted.emit("recovery key")
        testing.process()
        self.assertEqual(nav.current(), "security")
        nav.search_box.setText("zip")
        testing.process()
        self.assertEqual(nav.current(), window.SEARCH)
        nav.search_box.setText("")
        testing.process()
        self.assertEqual(nav.current(), "security", "back where the search began")
        self.assertFalse(nav.is_item_visible(window.SEARCH))

    def test_nothing_found_is_said(self):
        made = self.window()
        made.navigation.search_box.setText("xyzzyqq <b>")
        testing.process()
        self.assertEqual(made.hits, [])
        self.assertEqual(made.result_cards, [])
        states = made.results.findChildren(fluent.EmptyState)
        self.assertEqual(len(states), 1)
        made.navigation.search_submitted.emit("xyzzyqq")        # Enter with nothing found does nothing
        self.assertEqual(made.navigation.current(), window.SEARCH)
        made.navigation.search_box.setText("printer")           # the next search replaces the page
        testing.process()
        self.assertTrue(made.result_cards)
        self.assertLessEqual(len(made.result_cards), window.MAX_RESULTS)

    # --- the look ---

    def test_the_text_grows_and_shrinks_within_bounds(self):
        made = self.window("files")
        view = made.article("files").view
        base = window.look().size
        self.assertIn(f"font-size: {base}px", view.document().defaultStyleSheet())
        made.step_zoom(1)
        self.assertEqual(made.zoom, 110)
        self.assertIn(f"font-size: {round(base * 1.1)}px", view.document().defaultStyleSheet())
        for _ in range(20):
            made.step_zoom(1)
        self.assertEqual(made.zoom, 200)
        for _ in range(20):
            made.step_zoom(-1)
        self.assertEqual(made.zoom, 80)
        made.set_zoom(100)
        self.assertIn(f"font-size: {base}px", view.document().defaultStyleSheet())
        made.set_zoom(125)
        made.show_place("terminal")
        self.assertEqual(made.article("terminal").view.zoom, 125, "an article built later has the size too")

    def test_the_article_follows_the_scheme_and_keeps_its_contrast(self):
        made = self.window("shortcuts")
        view = made.article("shortcuts").view
        seen = {}
        for scheme in ("dark", "light"):
            testing.set_scheme(scheme)
            testing.process()
            look = window.look()
            seen[scheme] = look
            sheet = view.document().defaultStyleSheet()
            self.assertIn(f"color: {look.text}", sheet, scheme)
            card = fluent.theme().color("card")
            self.assertGreaterEqual(contrast(look.text, card), 7.0, scheme)
            self.assertGreaterEqual(contrast(look.secondary, card), 4.5, scheme)
            self.assertGreaterEqual(contrast(look.link, card), 4.5, scheme)
            self.assertGreaterEqual(contrast(look.text, look.key_fill), 4.5, scheme)
            self.assertGreaterEqual(contrast(look.text, look.note_fill), 4.5, scheme)
            self.shot(made, f"shortcuts-{scheme}")
        self.assertNotEqual(seen["dark"].text, seen["light"].text)

    def test_keys(self):
        made = self.window("files")
        nav = made.navigation
        testing.key(made, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        testing.process()
        self.assertIs(made.focusWidget(), nav.search_box)
        made.show_about()
        self.assertEqual(nav.current(), window.ABOUT)
        self.assertFalse(made.article("files").view.textInteractionFlags()
                         & Qt.TextInteractionFlag.TextEditable)

    def test_start_detached_reports_a_program_that_is_not_there(self):
        self.assertFalse(window.start_detached([str(self.tmp / "no-such-program")]))
        self.assertEqual(links.command(links.parse("app:com.boswas.Clock")), ["/usr/bin/boswas-clock"])


if __name__ == "__main__":
    unittest.main()
