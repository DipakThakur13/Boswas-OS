"""Highlights and notes in the window of Document Viewer: made, listed, saved, and asked about (Qt offscreen).

The questions before a file is written are answered through the window's hooks, and once each by pressing the
buttons of the real dialogs. Files are written only in the temporary directory of each test. Skipped where
pypdf (python3-pypdf) is not installed, except the test of exactly that.
"""

from __future__ import annotations

import os
import stat
import threading
import unittest
from pathlib import Path
from unittest import mock

import pdfgen
import test_annotations
import test_ui
from pdfgen import make_pdf

from boswas_apps.document_viewer import annotations as an

if pdfgen.PYSIDE:
    import boswas_fluent as fluent
    from boswas_fluent import testing
    from PySide6.QtCore import QEvent, QPointF, Qt, QTimer
    from PySide6.QtGui import (QColor, QContextMenuEvent, QFont, QKeySequence, QMouseEvent, QPageSize, QPainter,
                               QPdfWriter)
    from PySide6.QtWidgets import QApplication, QTabBar, QToolTip

    from boswas_apps.document_viewer import render
    from boswas_apps.document_viewer.document import READY
    from boswas_apps.document_viewer.window import marker_colour

SHOTS = test_ui.SHOTS
OTHERS = [
    (0, "/Subtype /Highlight /Rect [72 600 300 612] /QuadPoints [72 612 300 612 72 600 300 600] /C [0 1 0] "
        "/Contents (Check this figure) /T (Bob Example) /M (D:20261201093000+01'00')"),
    (1, "/Subtype /Text /Rect [400 700 420 720] /Contents (A note from another program) /T (Carol) /F 28"),
    (1, "/Subtype /Underline /Rect [72 600 300 612] /QuadPoints [72 612 300 612 72 600 300 600] /C [1 0 0] "
        "/Contents (Underlined elsewhere)"),
    (2, "/Subtype /FreeText /Rect [100 100 300 140] /Contents (Typed on the page) /DA (/Helv 12 Tf 0 g)"),
]


@unittest.skipUnless(pdfgen.PYSIDE and pdfgen.PYPDF, "PySide6 or pypdf is not installed")
class NotesCase(test_ui.WindowCase):
    def opened(self, *paths, password: str = ""):
        """A window with ``paths`` open and read for their highlights and notes; the window and its last tab."""
        window = self.window(*paths)
        for tab in window.tabs:
            if password and tab.state != READY:
                tab.load(password)
            self.noted(tab)
        return window, window.current_tab()

    def noted(self, tab) -> None:
        self.assertTrue(testing.wait_until(lambda: not tab.notes_reading, 30))
        testing.process(10)

    def select(self, tab, page: int, words: str) -> None:
        """Select ``words`` on ``page`` as dragging over them does."""
        start = tab.document.text(page).index(words)
        tab.view.go_to_page(page)
        tab.view._select_range(page, start, start + len(words))
        self.assertEqual(tab.view.selected_text(), words)

    def saved(self, window) -> None:
        self.assertTrue(window.worker.wait(30))
        testing.process(20)

    def texts(self, tab) -> list[tuple]:
        return [(item.page, item.title(tab.palette), item.text) for item in tab.notes.items]

    def page_image(self, tab, page: int, scale: float = 2.0):
        width, height = tab.document.sizes[page]
        return render.render(tab.document.qt, render.Request("test", page, round(width * scale), round(height * scale)))

    def tinted(self, image, rect: tuple, colour: tuple, scale: float = 2.0) -> float:
        """The share of the pixels inside ``rect`` (points) that have the colour of a marker on white paper."""
        wanted = QColor.fromRgbF(*colour)
        x0, y0 = round(rect[0] * scale) + 1, round(rect[1] * scale) + 1
        x1, y1 = round((rect[0] + rect[2]) * scale) - 1, round((rect[1] + rect[3]) * scale) - 1
        hits = total = 0
        for y in range(y0, y1, 2):
            for x in range(x0, x1, 2):
                found = image.pixelColor(x, y)
                total += 1
                hits += (abs(found.red() - wanted.red()) < 12 and abs(found.green() - wanted.green()) < 12
                         and abs(found.blue() - wanted.blue()) < 12)
        return hits / max(1, total)

    def press(self, tab, page: int, x: float, y: float, double: bool = False) -> None:
        port = tab.view.viewport()
        testing.click(port, self.view_point(tab, page, x, y))
        if double:
            position = self.view_point(tab, page, x, y)
            for kind in (QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease):
                QApplication.sendEvent(port, QMouseEvent(kind, QPointF(position), QPointF(port.mapToGlobal(position)),
                                                         Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton
                                                         if kind == QEvent.Type.MouseButtonDblClick
                                                         else Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))


class HighlightAndNoteTest(NotesCase):
    def test_highlight_shows_lists_saves_and_is_there_after_reloading(self):
        window, tab = self.opened(self.report)
        before = self.report.read_bytes()
        self.assertTrue(tab.can_annotate())
        self.assertFalse(window.highlight_action.isEnabled())                       # nothing is selected yet
        self.assertIn("Select text first", window.highlight_action.toolTip())
        self.select(tab, 0, "quick brown")
        self.assertTrue(window.highlight_action.isEnabled())
        self.assertEqual(self.tinted(self.page_image(tab, 0), (169, 63, 63, 11), marker_colour("yellow")), 0.0)
        window.highlight_action.trigger()
        self.assertEqual(self.texts(tab), [(0, "Yellow highlight", "")])
        self.assertFalse(tab.view.has_selection())
        # It is changed, and says so: a star in the title, a dot on the tab, Save enabled.
        self.assertTrue(tab.is_changed())
        self.assertEqual(window.windowTitle(), "*Annual report.pdf – Document Viewer")
        dot = window.tab_bar.tabButton(0, QTabBar.ButtonPosition.LeftSide)
        self.assertEqual(dot.accessibleName(), "Unsaved changes")
        self.assertTrue(window.save_action.isEnabled())
        self.assertIn("Not saved yet", window.status_label.text())
        self.assertEqual(self.report.read_bytes(), before)                           # and nothing was written
        # The page shows it before it is saved: Qt PDF draws it from the bytes the document is shown from.
        item = tab.notes.items[0]
        self.assertEqual(item.rects, ((169.0, 63.0, 63.0, 11.0),))
        self.assertGreater(self.tinted(self.page_image(tab, 0), item.rects[0], marker_colour("yellow")), 0.5)
        self.assertEqual(tab.current_note, item.key)                                 # ringed in the view
        self.assertEqual(tab.view._current_mark, (0, [item.rects[0]]))
        # The list: page, the colour in a word, the text that is marked.
        model = tab.sidebar.notes_model
        self.assertEqual(model.rowCount(), 1)
        self.assertRegex(model.index(0).data(),
                         r"^Page 1 · Yellow highlight\n“quick brown”\n\d{4}-\d\d-\d\d \d\d:\d\d$")
        self.assertRegex(model.index(0).data(Qt.ItemDataRole.AccessibleTextRole),
                         r"^Page 1, yellow highlight\. “quick brown”\. \d{4}-")
        # Save: the first time it asks, naming what is written and where.
        window.ask_first_save = lambda tab: self.asked.append(("first save", tab.notes.summary())) or "save"
        self.assertEqual(window.save_action.shortcut().toString(), "Ctrl+S")
        window.save_action.trigger()
        self.saved(window)
        self.assertEqual(self.asked, [("first save", "1 highlight added")])
        self.assertEqual((window.banner.severity(), window.banner.message()), ("success", "Saved Annual report.pdf."))
        self.assertFalse(tab.is_changed())
        self.assertEqual(window.windowTitle(), "Annual report.pdf – Document Viewer")
        self.assertIsNone(window.tab_bar.tabButton(0, QTabBar.ButtonPosition.LeftSide))
        self.assertFalse(window.save_action.isEnabled())
        written = self.report.read_bytes()
        self.assertTrue(written.startswith(before) and len(written) > len(before))
        self.assertEqual(os.listdir(self.report.parent).count("Annual report.pdf"), 1)
        self.assertEqual([name for name in os.listdir(self.report.parent) if name.endswith(".tmp")], [])
        testing.process(900)                                                         # the watcher's quiet time
        self.assertFalse(window.banner.message().startswith("This document has changed"))    # its own write
        # Reload the file as any program would find it: the highlight is in it and on the page.
        tab.reload()
        self.noted(tab)
        self.assertEqual(self.texts(tab), [(0, "Yellow highlight", "")])
        self.assertFalse(tab.is_changed())
        self.assertIsNone(tab.document.shown_bytes())                                # shown from the file itself
        image = self.page_image(tab, 0)
        self.assertGreater(self.tinted(image, (169, 63, 63, 11), marker_colour("yellow")), 0.5)
        self.assertEqual(self.tinted(image, (169, 95, 63, 11), marker_colour("yellow")), 0.0)   # two lines below
        self.assertEqual(image.pixelColor(20, 20).name(), "#ffffff")
        if SHOTS:
            tab.select_note(-1)
            tab.view.set_zoom(1.25)
            self.sharp(tab, 0)
            testing.process(300)
            self.shot(window, "highlight-saved-reloaded")
            image.save(str(Path(SHOTS) / "page-highlight-saved-reloaded.png"))
        # A second save does not ask again.
        self.select(tab, 0, "lazy dog")
        window.colour_actions["green"].trigger()
        window.highlight_action.trigger()
        window.ask_first_save = lambda tab: self.asked.append(("first save", "again")) or "save"
        window.save_action.trigger()
        self.saved(window)
        self.assertEqual(self.asked[-1], ("first save", "again"))                    # read anew: asked anew
        self.assertEqual(window.store.highlight_colour, "green")
        self.assertEqual([item.title(tab.palette) for item in an.Changes(an.read(self.report.read_bytes())).items],
                         ["Yellow highlight", "Green highlight"])

    def test_save_asks_once_for_a_document_and_cancel_writes_nothing(self):
        window, tab = self.opened(self.report)
        before = self.report.read_bytes()
        self.select(tab, 0, "quick brown")
        window.highlight_action.trigger()
        window.save_action.trigger()                                                 # the question is answered "cancel"
        self.assertEqual(self.asked, [("first save", "Annual report.pdf")])
        self.assertFalse(window.worker.pending())
        self.assertEqual(self.report.read_bytes(), before)
        self.assertTrue(tab.is_changed())
        window.ask_first_save = lambda tab: self.asked.append(("first save", "yes")) or "save"
        window.save_action.trigger()
        self.saved(window)
        self.select(tab, 1, "lazy dog")
        window.highlight_action.trigger()
        window.save_action.trigger()
        self.saved(window)
        self.assertEqual(self.asked.count(("first save", "yes")), 1)                 # the second save went straight in
        self.assertFalse(tab.is_changed())
        self.assertEqual(self.report.read_bytes().count(b"%%EOF"), before.count(b"%%EOF") + 1)   # one update, not two
        back = an.read(self.report.read_bytes(), "", 12)
        self.assertEqual([(item.page, item.kind) for item in back.annotations], [(0, an.HIGHLIGHT), (1, an.HIGHLIGHT)])
        window.save_action.trigger()                                                 # nothing to save: disabled, no-op
        window.save()
        self.assertIn("nothing to save", window.status_label.text())

    def test_save_a_copy_writes_elsewhere_and_leaves_the_file(self):
        window, tab = self.opened(self.report)
        before = self.report.read_bytes()
        self.select(tab, 2, "quick brown")
        window.highlight_action.trigger()
        target = self.tmp / "out" / "copy.pdf"
        target.parent.mkdir()
        window.choose_save = lambda _suggestion: str(target)
        window.save_copy_action.trigger()
        self.saved(window)
        self.assertEqual(window.banner.message(), f"Saved a copy as {target}.")
        self.assertEqual(self.report.read_bytes(), before)
        self.assertEqual(os.listdir(target.parent), ["copy.pdf"])
        self.assertEqual([(item.page, item.kind) for item in an.read(target.read_bytes()).annotations],
                         [(2, an.HIGHLIGHT)])
        self.assertTrue(tab.is_changed())                                            # the document itself is not saved
        self.assertEqual(self.asked, [])
        # "Save a copy" offered by the first question does the same.
        window.ask_first_save = lambda tab: "copy"
        second = self.tmp / "out" / "second.pdf"
        window.choose_save = lambda _suggestion: str(second)
        window.save_action.trigger()
        self.saved(window)
        self.assertTrue(second.is_file())
        self.assertEqual(self.report.read_bytes(), before)

    def test_notes_of_their_own_and_on_highlights_changed_removed_undone(self):
        window, tab = self.opened(self.report)
        answers = iter(["Ask finance about this line.", "A note of its own\nwith two lines", "   ", None,
                        "Changed afterwards"])
        window.ask_note = lambda title, text, editable, detail="": (self.asked.append((title, text, editable))
                                                                    or next(answers))
        # Selected text and "Add note": the text is highlighted and carries the note.
        self.select(tab, 0, "quick brown")
        window.note_action.trigger()
        self.assertEqual(self.texts(tab), [(0, "Yellow highlight", "Ask finance about this line.")])
        # Nothing selected: a note of its own, in the colour that is chosen, near the top of what is in view.
        tab.select_note(-1)
        window.colour_actions["blue"].trigger()
        self.assertEqual(window.note_action.shortcut().toString(), "Ctrl+Alt+M")
        window.note_action.trigger()
        note = tab.notes.items[0]
        self.assertEqual((note.page, note.title(tab.palette), note.text),
                         (0, "Blue note", "A note of its own\nwith two lines"))
        self.assertTrue(0 < note.rects[0][0] < 60 and 0 < note.rects[0][1] < 60)
        self.assertEqual(self.asked[-1], ("Note on page 1", "", True))
        # An empty note and a note that was cancelled are not added.
        window.note_action.trigger()
        self.assertIn("empty note", window.status_label.text())
        window.note_action.trigger()
        self.assertEqual(len(tab.notes.items), 2)
        # A second note from the keyboard does not land on the first.
        window.ask_note = lambda *_args: "Below the first"
        window.note_action.trigger()
        placed = sorted(item.rects[0][1] for item in tab.notes.items if item.kind == an.NOTE)
        self.assertGreater(placed[1] - placed[0], an.NOTE_SIZE)
        # Open a note and change it; a double click on its icon opens it too.
        window.ask_note = lambda title, text, editable, detail="": (self.asked.append((title, text, editable))
                                                                    or "Changed afterwards")
        tab.select_note(note.key)
        self.assertTrue(window.open_note_action.isEnabled())
        window.open_note_action.trigger()
        self.assertEqual(self.asked[-1], ("Note", "A note of its own\nwith two lines", True))
        self.assertEqual(tab.note(note.key).text, "Changed afterwards")
        window.ask_note = lambda title, text, editable, detail="": self.asked.append((title, text, editable)) and None
        x, y = note.rects[0][0] + 9, note.rects[0][1] + 9
        tab.select_note(-1)
        self.press(tab, 0, x, y, double=True)
        self.assertEqual(self.asked[-1], ("Note", "Changed afterwards", True))
        self.assertEqual(tab.current_note, note.key)
        # Remove with Delete, bring back with Ctrl+Z, take away again with Ctrl+Y.
        self.assertEqual(window.remove_note_action.shortcut().toString(), "Del")
        self.assertEqual([key.toString() for key in window.redo_action.shortcuts()], ["Ctrl+Y", "Ctrl+Shift+Z"])
        window.remove_note_action.trigger()
        self.assertIsNone(tab.note(note.key))
        self.assertEqual(tab.current_note, -1)
        self.assertIn("Ctrl+Z brings it back", window.status_label.text())
        self.assertFalse(window.remove_note_action.isEnabled())
        window.undo_action.trigger()
        self.assertEqual(tab.note(note.key).text, "Changed afterwards")
        window.undo_action.trigger()                                                 # the change of its text
        self.assertEqual(tab.note(note.key).text, "A note of its own\nwith two lines")
        window.redo_action.trigger()
        window.redo_action.trigger()
        self.assertIsNone(tab.note(note.key))
        self.assertFalse(window.redo_action.isEnabled())
        while window.undo_action.isEnabled():
            window.undo_action.trigger()
        self.assertEqual(tab.notes.items, [])
        self.assertFalse(tab.is_changed())                                           # all undone: as the file is
        self.assertEqual(window.windowTitle(), "Annual report.pdf – Document Viewer")
        image = self.page_image(tab, 0)
        self.assertEqual(self.tinted(image, (169, 63, 63, 11), marker_colour("yellow")), 0.0)

    def test_the_rest_of_the_window_stays_as_it_was_after_a_change(self):
        window, tab = self.opened(self.report)
        sidebar = tab.sidebar
        sidebar.show_tab("outline")
        model = sidebar.outline.model()
        sidebar.outline.setExpanded(model.index(1, 0), True)                         # "Results", with two entries
        tab.view.set_zoom(1.5)
        tab.view.go_to_page(4)
        tab.open_find()
        tab.find_bar.box.setText("line 30:")
        self.searched(tab)
        hits = len(tab.hits)
        self.select(tab, tab.view.current_page(), "quick brown")
        page = tab.view.current_page()
        place = tab.view.view_state()
        window.highlight_action.trigger()
        self.assertEqual(tab.notes.items[0].page, page)
        self.assertEqual(tab.view.view_state(), place)                               # no jump, the same zoom
        self.assertEqual((len(tab.hits), tab.find_bar.box.text()), (hits, "line 30:"))
        model = sidebar.outline.model()
        self.assertTrue(sidebar.outline.isExpanded(model.index(1, 0)))               # the outline is open as it was
        self.assertEqual(model.index(1, 0).data(), "Results")
        self.assertEqual(tab.document.links(0)[0].page, 9)                           # links still lead somewhere
        self.sharp(tab)
        self.assertTrue(testing.wait_until(lambda: page not in sidebar.thumbnail_model.stale, 10))
        # While the document is printed nothing is changed: the pages on their way to the printer stay as they are.
        window._print_job = object()
        try:
            window._sync()
            self.assertFalse(window.undo_action.isEnabled())
            self.assertIn("printed", window.note_action.toolTip())
            window.undo()
            window.remove_note(tab, tab.notes.items[0].key)
            self.assertEqual(len(tab.notes.items), 1)
            self.assertIn("when printing has finished", window.status_label.text())
        finally:
            window._print_job = None
        window._sync()
        self.assertTrue(window.undo_action.isEnabled())

    def test_a_change_that_cannot_be_shown_is_not_made(self):
        window, tab = self.opened(self.report)
        self.select(tab, 0, "quick brown")
        window.highlight_action.trigger()
        self.assertEqual(window.note_action.text(), "Add note to the highlight")      # it is selected, and has none
        self.assertEqual(window.note_action.toolTip(), "Add note to the highlight (Ctrl+Alt+M)")
        shown = tab.document.shown_bytes()
        real = tab.document._swap
        with mock.patch.object(tab.document, "_swap", side_effect=lambda data: data is shown and real(data)):
            self.select(tab, 0, "lazy dog")
            window.highlight_action.trigger()                                        # Qt PDF "does not open" the result
            self.assertEqual(window.banner.severity(), "warning")
            self.assertIn("could not show the document with this change", window.banner.message())
            self.assertEqual(len(tab.notes.items), 1)
            self.assertIs(tab.document.shown_bytes(), shown)                         # shown as before
            window.undo_action.trigger()                                             # nor can the step back be shown
            self.assertEqual(len(tab.notes.items), 1)
            self.assertEqual(tab.sidebar.notes_model.rowCount(), 1)
        self.sharp(tab, 0)
        window.undo_action.trigger()
        self.assertEqual(tab.notes.items, [])
        self.assertFalse(tab.is_changed())

    def test_a_note_goes_where_the_context_menu_was_opened(self):
        window, tab = self.opened(self.report)
        self.sharp(tab, 0)
        port = tab.view.viewport()
        position = self.view_point(tab, 0, 400, 300)
        seen = []
        tab.context_requested.disconnect()
        tab.context_requested.connect(lambda _global: seen.append(tab.view.context_point))
        QApplication.sendEvent(port, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, position,
                                                       port.mapToGlobal(position)))
        page, x, y = seen[0]
        self.assertEqual(page, 0)
        self.assertAlmostEqual(x, 400, delta=2)
        self.assertAlmostEqual(y, 300, delta=2)
        window._context_place = seen[0]                                              # what the window's menu keeps
        window.ask_note = lambda *_args: "Right here"
        window.note_action.trigger()
        note = tab.notes.items[0]
        self.assertAlmostEqual(note.rects[0][0], 400, delta=2)
        self.assertAlmostEqual(note.rects[0][1], 300, delta=2)
        self.assertIsNone(window._context_place)
        # A press on it selects it; the menu then offers what can be done with it.
        self.press(tab, 0, 0, 0)
        tab.select_note(-1)
        self.press(tab, 0, note.rects[0][0] + 9, note.rects[0][1] + 9)
        self.assertEqual(tab.current_note, note.key)
        self.assertEqual(window.status_label.text(), "Yellow note: Right here")
        menu = window.build_context_menu()
        enabled = {action.text(): action.isEnabled() for action in menu.actions() if action.text()}
        self.assertTrue(enabled["Open note"] and enabled["Remove highlight or note"] and enabled["Add note"])
        menu.close()
        self.press(tab, 0, 300, 600)                                                 # beside everything: none selected
        self.assertEqual(tab.current_note, -1)
        self.assertIsNone(tab.view._current_mark)

    def test_annotations_of_other_programs_are_shown_and_listed(self):
        path = make_pdf(self.tmp / "Reviewed.pdf", 3, annotations=OTHERS)
        window, tab = self.opened(path)
        self.assertEqual(self.texts(tab), [(0, "Green highlight", "Check this figure"),
                                           (1, "Note", "A note from another program"),
                                           (1, "Underline", "Underlined elsewhere"),
                                           (2, "Text box", "Typed on the page")])
        self.assertFalse(tab.is_changed())
        model = tab.sidebar.notes_model
        self.assertRegex(model.index(0).data(),
                         r"^Page 1 · Green highlight\n“.*”\nCheck this figure\nBob Example, 2026-12-01 \d\d:\d\d$")
        self.assertEqual(model.index(0).data(Qt.ItemDataRole.ToolTipRole), model.index(0).data())
        self.assertEqual(model.index(3).data(Qt.ItemDataRole.AccessibleTextRole),
                         "Typed on the page. Page 3, text box. Cannot be changed here.")
        # Qt PDF draws them: the highlight another program left is on the page (it has no appearance of its own).
        self.assertGreater(self.tinted(self.page_image(tab, 0), (72, 230, 228, 12), (0.0, 1.0, 0.0)), 0.5)
        # Read-only where the kind is not ours: it can be opened to read, not changed, not removed.
        tab.sidebar.show_tab("notes")
        underline = tab.notes.items[2]
        tab.sidebar.notes.clicked.emit(model.index(2))
        self.assertEqual((tab.current_note, tab.view.current_page()), (underline.key, 1))
        self.assertTrue(window.back_action.isEnabled())                              # a jump: Back returns
        self.assertFalse(tab.sidebar.remove_note.isEnabled())
        self.assertFalse(window.remove_note_action.isEnabled())
        self.assertEqual(window.open_note_action.text(), "Show note")
        testing.click(tab.sidebar.open_note)
        self.assertEqual(self.asked[-1], ("note", "Note", "Underlined elsewhere"))
        window.remove_note_action.trigger()
        window.remove_note(tab, underline.key)
        self.assertEqual(len(tab.notes.items), 4)
        # Ours in kind, whoever made it: the other program's note can be changed and its highlight removed.
        window.ask_note = lambda *_args: "Changed here"
        tab.sidebar.notes.setCurrentIndex(model.index(1))
        testing.click(tab.sidebar.open_note)
        self.assertEqual(tab.notes.items[1].text, "Changed here")
        tab.sidebar.notes.setCurrentIndex(tab.sidebar.notes_model.index(0))
        self.assertTrue(tab.sidebar.remove_note.isEnabled())
        testing.click(tab.sidebar.remove_note)
        self.assertEqual([item.label for item in tab.notes.items], ["Note", "Underline", "Text box"])
        self.assertEqual(tab.notes.summary(), "1 note changed, 1 highlight removed")
        self.assertEqual(self.tinted(self.page_image(tab, 0), (72, 230, 228, 12), (0.0, 1.0, 0.0)), 0.0)
        window.ask_first_save = lambda tab: "save"
        window.save_action.trigger()
        self.saved(window)
        back = an.read(path.read_bytes(), "", 3)
        self.assertEqual([(item.label, item.text, item.author) for item in back.annotations],
                         [("Note", "Changed here", "Carol"), ("Underline", "Underlined elsewhere", ""),
                          ("Text box", "Typed on the page", "")])

    def test_text_from_a_file_is_shown_as_plain_text(self):
        markup = '<h1>Big</h1><img src="file:///etc/passwd"><a href="https://example.org">x</a>'
        path = make_pdf(self.tmp / "Markup.pdf", 1, annotations=[
            (0, f"/Subtype /Text /Rect [100 700 120 720] /Contents ({markup}) /T (<b>Eve</b>)")])
        window, tab = self.opened(path)
        item = tab.notes.items[0]
        self.assertEqual((item.text, item.author), (markup, "<b>Eve</b>"))
        model = tab.sidebar.notes_model
        self.assertEqual(model.index(0).data(), f"Page 1 · Note\n{markup}\n<b>Eve</b>")
        # The tool tip is the row's text as it is; the toolkit shows every tool tip as plain text, so a note
        # that looks like markup is read, not laid out.
        tip = model.index(0).data(Qt.ItemDataRole.ToolTipRole)
        self.assertEqual(tip, model.index(0).data())
        QToolTip.showText(window.mapToGlobal(window.rect().center()), f"{markup}\nsecond line", window)
        shown = testing.tool_tip()
        self.assertEqual((shown.textFormat(), shown.text()), (Qt.TextFormat.PlainText, f"{markup}\nsecond line"))
        QToolTip.hideText()
        tab.select_note(item.key)
        self.assertEqual(window.status_label.text(), f"Note: {markup}")
        self.assertEqual(window.status_label.textFormat(), Qt.TextFormat.PlainText)
        seen = []

        def look() -> None:
            dialog = next(dialog for dialog in window.findChildren(fluent.ContentDialog) if dialog.is_open())
            try:
                seen.append((dialog.note_box.toPlainText(), dialog.text_label.text(), dialog.text_label.textFormat()))
            finally:
                dialog.reject()

        QTimer.singleShot(60, look)
        window._ask_note("Note", item.text, True, f"{item.title()} on page 1, {item.author}")
        self.assertEqual(seen, [(markup, "Note on page 1, <b>Eve</b>", Qt.TextFormat.PlainText)])
        tab.problem.emit(f"About {markup}")
        self.assertEqual(window.banner.message(), f"About {markup}")

    def test_the_list_and_the_commands_work_from_the_keyboard(self):
        window, tab = self.opened(make_pdf(self.tmp / "Reviewed.pdf", 3, annotations=OTHERS))
        # Text is chosen from the keyboard by finding it: Highlight marks the match that is the current one.
        self.assertEqual(window.highlight_action.shortcut().toString(), "Ctrl+Alt+H")
        window.find_action.trigger()
        testing.type_text(tab.find_bar.box, "page 2 line 7:")
        self.searched(tab)
        self.assertTrue(window.highlight_action.isEnabled())
        window.highlight_action.trigger()
        mark = tab.note()
        self.assertEqual((mark.page, tab.quote(mark)), (1, "Page 2 line 7:"))
        window.escape_action.trigger()                                               # the find bar
        # The list is a list: arrow keys move, Enter goes there, F2 opens the note, Delete removes.
        sidebar = tab.sidebar
        sidebar.show_tab("notes")
        self.assertEqual(sidebar.notes.accessibleName(), "Highlights and notes")
        self.assertIn("F2", sidebar.notes.accessibleDescription())
        sidebar.notes.setFocus()
        sidebar.notes.setCurrentIndex(sidebar.notes_model.index(0))
        testing.key(sidebar.notes, Qt.Key.Key_Return)
        self.assertEqual((tab.current_note, tab.view.current_page()), (tab.notes.items[0].key, 0))
        testing.key(sidebar.notes, Qt.Key.Key_Down)                                  # another program's note on page 2
        testing.key(sidebar.notes, Qt.Key.Key_Down)                                  # then the new highlight below it
        testing.key(sidebar.notes, Qt.Key.Key_Return)
        self.assertEqual((tab.current_note, tab.view.current_page()), (mark.key, 1))
        testing.key(sidebar.notes, Qt.Key.Key_F2)
        self.assertEqual(self.asked[-1][:2], ("note", "Note"))
        testing.key(sidebar.notes, Qt.Key.Key_Delete)
        self.assertIsNone(tab.note(mark.key))
        self.assertEqual(len(tab.notes.items), 4)
        self.assertEqual(sidebar.notes.currentIndex().data(), "Page 2 · Underline\nUnderlined elsewhere")   # the next
        testing.key(sidebar.notes, Qt.Key.Key_Delete)                                # an underline: not ours, stays
        testing.key(sidebar.notes, Qt.Key.Key_End)
        testing.key(sidebar.notes, Qt.Key.Key_Delete)                                # nor a text box
        self.assertEqual(len(tab.notes.items), 4)
        self.assertEqual(sidebar.notes.currentIndex().row(), 3)
        # Every command has a name, and the ones with a Windows convention have its key.
        keys = {action.text(): action.shortcut().toString() for action in window.actions()}
        self.assertEqual({name: keys[name] for name in ("Save", "Save a copy", "Undo", "Redo", "Highlight")},
                         {"Save": "Ctrl+S", "Save a copy": "Ctrl+Shift+S", "Undo": "Ctrl+Z", "Redo": "Ctrl+Y",
                          "Highlight": "Ctrl+Alt+H"})
        for button in (window.highlight_button, window.note_button, sidebar.open_note, sidebar.remove_note):
            self.assertTrue(button.accessibleName() or button.text(), button)
            self.assertTrue(button.toolTip())
        self.assertEqual([action.text() for action in window.colour_menu.actions()],
                         ["Yellow", "Green", "Blue", "Pink"])
        self.assertTrue(all(not action.icon().isNull() for action in window.colour_menu.actions()))
        for sequence in ("Ctrl+Alt+H", "Ctrl+Alt+M", "Ctrl+Z", "Ctrl+Y", "Ctrl+Shift+S", "Del"):
            owners = [action for action in window.actions() if QKeySequence(sequence) in action.shortcuts()]
            self.assertEqual(len(owners), 1, sequence)

    def test_the_name_goes_into_a_file_only_after_the_person_said_so(self):
        window, tab = self.opened(self.report)
        self.assertFalse(window.sign_action.isChecked())                             # off unless turned on
        self.assertFalse(window.store.sign_notes)
        self.select(tab, 0, "quick brown")
        window.highlight_action.trigger()
        window.sign_action.trigger()
        self.assertTrue(window.store.sign_notes)
        self.assertIn("Ada Lovelace", window.status_label.text())
        window.ask_note = lambda *_args: "signed"
        tab.select_note(-1)
        window.note_action.trigger()
        self.assertEqual(sorted(item.author for item in tab.notes.items), ["", "Ada Lovelace"])
        self.assertIn("Ada Lovelace, ", tab.sidebar.notes_model.index(0).data())
        data = tab.notes.data()
        self.assertEqual(data.count(b"/T (Ada Lovelace)"), 1)
        window.sign_action.trigger()
        self.select(tab, 1, "lazy dog")
        window.highlight_action.trigger()
        self.assertEqual(tab.notes.data().count(b"/T "), 1)
        window.close()
        again, _tab = self.opened(self.report)
        self.assertFalse(again.sign_action.isChecked())

    def test_a_file_that_qt_wrote_with_its_own_fonts(self):
        """A PDF from another producer than the tests' own: Qt's PDF writer, with an embedded font and
        compressed streams. Text in it is found, highlighted, saved and there again."""
        path = self.tmp / "Printed.pdf"
        writer = QPdfWriter(str(path))
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setResolution(72)
        painter = QPainter(writer)
        painter.setFont(QFont(QApplication.font().family(), 14))
        for line, words in enumerate(("Minutes of the meeting", "The budget was approved as proposed.",
                                      "Next meeting in March.")):
            painter.drawText(72, 100 + 28 * line, words)
        writer.newPage()
        painter.drawText(72, 100, "Second page")
        painter.end()
        before = path.read_bytes()
        window, tab = self.opened(path)
        if tab.notes is None or "budget was approved" not in tab.document.text(0):
            self.skipTest(f"this Qt writes a PDF that is not read here for its text or notes: {tab.notes_text}")
        self.select(tab, 0, "budget was approved")
        _page, rects = tab.view.selection()
        window.ask_note = lambda *_args: "Who approved it?"
        window.note_action.trigger()
        self.assertEqual(len(tab.notes.items[0].rects), 1)                           # a rectangle per letter came in
        self.assertGreater(self.tinted(self.page_image(tab, 0), rects[0], marker_colour("yellow")), 0.3)
        window.ask_first_save = lambda tab: "save"
        window.save_action.trigger()
        self.saved(window)
        self.assertEqual(window.banner.severity(), "success")
        self.assertTrue(path.read_bytes().startswith(before))
        tab.reload()
        self.noted(tab)
        self.assertEqual(self.texts(tab), [(0, "Yellow highlight", "Who approved it?")])
        self.assertEqual(tab.quote(tab.notes.items[0]), "budget was approved")
        self.assertEqual(tab.document.text(1).strip(), "Second page")
        self.assertGreater(self.tinted(self.page_image(tab, 0), rects[0], marker_colour("yellow")), 0.3)

    def test_highlights_land_on_the_text_of_turned_and_cropped_pages(self):
        for rotate, crop in ((90, None), (180, (50, 100, 500, 800)), (270, None)):
            path = make_pdf(self.tmp / f"turned-{rotate}.pdf", 2, rotate=rotate, crop=crop)
            window, tab = self.opened(path)
            self.select(tab, 0, "quick brown")
            _page, rects = tab.view.selection()
            window.highlight_action.trigger()
            window.ask_note = lambda *_args: "upright"
            tab.select_note(-1)
            window.note_action.trigger()
            image = self.page_image(tab, 0)
            self.assertGreater(self.tinted(image, rects[0], marker_colour("yellow")), 0.5, rotate)
            note = next(item for item in tab.notes.items if item.kind == an.NOTE)
            # The icon stands upright where it was put: its sheet is coloured, its top left corner is not.
            x, y = note.rects[0][0], note.rects[0][1]
            self.assertGreater(self.tinted(image, (x + 3, y + 3, 6, 2), marker_colour("yellow")), 0.5, rotate)
            target = self.tmp / f"turned-{rotate}-copy.pdf"
            window.choose_save = lambda _suggestion, target=target: str(target)
            window.save_copy_action.trigger()
            self.saved(window)
            back = an.read(target.read_bytes(), "", 2)
            self.assertEqual(sorted(tuple(round(value) for value in item.rects[0]) for item in back.annotations),
                             sorted(tuple(round(value) for value in item.rects[0]) for item in tab.notes.items))
            window.close()


class AskingTest(NotesCase):
    def changed(self, *paths):
        window, _tab = self.opened(*paths)
        for tab in window.tabs:
            window.tab_bar.setCurrentIndex(window.tabs.index(tab))
            self.select(tab, 0, "quick brown")
            window.highlight_action.trigger()
            self.assertTrue(tab.is_changed())
        return window

    def test_closing_a_tab_asks_save_do_not_save_or_cancel(self):
        other = make_pdf(self.tmp / "Other.pdf", 3)
        window = self.changed(self.report, other)
        before = self.report.read_bytes()
        answers = iter(["cancel", "discard", "save"])
        window.ask_close = lambda tabs: self.asked.append(("close", [tab.title() for tab in tabs])) or next(answers)
        window.tab_bar.tabCloseRequested.emit(0)
        self.assertEqual(self.asked, [("close", ["Annual report.pdf"])])
        self.assertEqual(len(window.tabs), 2)                                        # cancel: still open, still changed
        self.assertEqual(window.tab_bar.currentIndex(), 0)
        window.close_action.trigger()
        self.assertEqual([tab.title() for tab in window.tabs], ["Other.pdf"])        # do not save: gone, file untouched
        self.assertEqual(self.report.read_bytes(), before)
        before = other.read_bytes()
        window.close_action.trigger()                                                # save: written, then closed
        self.saved(window)
        self.assertEqual(window.tabs, [])
        self.assertEqual(len(self.asked), 3)                                         # the question named the file
        self.assertTrue(other.read_bytes().startswith(before) and len(other.read_bytes()) > len(before))
        unchanged, _tab = self.opened(self.report)
        unchanged.close_action.trigger()                                             # nothing to ask about
        self.assertEqual(unchanged.tabs, [])
        self.assertEqual(len(self.asked), 3)

    def test_closing_the_window_asks_once_for_all_its_documents(self):
        second, third = make_pdf(self.tmp / "Second.pdf", 2), make_pdf(self.tmp / "Third.pdf", 2)
        window = self.changed(self.report, second)
        window.open_document(str(third))                                             # open, and not changed
        originals = {path: path.read_bytes() for path in (self.report, second, third)}
        answers = iter(["cancel", "save"])
        window.ask_close = lambda tabs: self.asked.append(("close", [tab.title() for tab in tabs])) or next(answers)
        window.close()
        self.assertTrue(window.isVisible())
        self.assertEqual(self.asked, [("close", ["Annual report.pdf", "Second.pdf"])])   # one question, both named
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)
        window.close()
        self.assertTrue(testing.wait_until(lambda: not window.isVisible(), 30))
        self.assertEqual(len(self.asked), 2)
        for path in (self.report, second):
            self.assertEqual(len(an.read(path.read_bytes()).annotations), 1, path.name)
        self.assertEqual(third.read_bytes(), originals[third])
        # "Do not save" closes at once and writes nothing.
        discarded = self.changed(third)
        discarded.close()
        self.assertFalse(discarded.isVisible())
        self.assertEqual(third.read_bytes(), originals[third])

    def test_a_file_that_changed_on_disk_is_not_overwritten_without_a_question(self):
        window = self.changed(self.report)
        tab = window.current_tab()
        newer = make_pdf(self.tmp / "newer.pdf", 20)
        os.replace(newer, self.report)                                               # another program saved over it
        on_disk = self.report.read_bytes()
        self.assertTrue(testing.wait_until(lambda: window.banner.isVisible(), 10))
        self.assertIn("Reloading it loses your highlights", window.banner.message())
        window.ask_first_save = lambda tab: self.fail("the first question, although the file changed")
        window.save_action.trigger()
        self.assertEqual(self.asked, [("changed", "Annual report.pdf")])             # answered "cancel"
        self.assertEqual(self.report.read_bytes(), on_disk)
        target = self.tmp / "mine.pdf"
        window.ask_changed = lambda tab: "copy"
        window.choose_save = lambda _suggestion: str(target)
        window.save_action.trigger()
        self.saved(window)
        self.assertEqual(self.report.read_bytes(), on_disk)
        self.assertEqual(len(an.read(target.read_bytes(), "", 12).annotations), 1)   # my twelve pages, highlighted
        window.ask_changed = lambda tab: "overwrite"
        window.save_action.trigger()
        self.saved(window)
        self.assertEqual(self.report.read_bytes(), target.read_bytes())
        self.assertFalse(tab.is_changed())
        # Reload with something unsaved asks; without, it does not.
        self.select(tab, 0, "lazy dog")
        window.highlight_action.trigger()
        window._reload(tab)
        self.assertEqual(self.asked[-1], ("reload", "Annual report.pdf"))
        self.assertTrue(tab.is_changed())
        window.ask_reload = lambda tab: True
        window._reload(tab)
        self.noted(tab)
        self.assertFalse(tab.is_changed())
        self.assertEqual(len(tab.notes.items), 1)

    def test_a_signed_document_is_saved_only_as_a_copy(self):
        signed = make_pdf(self.tmp / "Contract.pdf", 2, signed=True)
        before = signed.read_bytes()
        window = self.changed(signed)
        tab = window.current_tab()
        window.ask_first_save = lambda tab: self.fail("a signed file was about to be written")
        window.save_action.trigger()
        self.assertEqual(self.asked, [("signed", "Contract.pdf")])                   # answered "cancel"
        target = self.tmp / "Contract with notes.pdf"
        window.ask_signed = lambda tab: "copy"
        window.choose_save = lambda _suggestion: str(target)
        window.save_action.trigger()
        self.saved(window)
        self.assertEqual(signed.read_bytes(), before)
        self.assertTrue(target.read_bytes().startswith(before))                      # the signed bytes are all there
        self.assertTrue(tab.is_changed())

    def test_a_protected_document(self):
        limited = make_pdf(self.tmp / "Limited.pdf", 2, password="s3cret", owner="the-author",
                           permissions=pdfgen.NO_ANNOTATING)
        window, tab = self.opened(limited, password="s3cret")
        self.assertFalse(tab.can_annotate())
        self.select(tab, 0, "quick brown")
        for action in (window.highlight_action, window.note_action):
            self.assertFalse(action.isEnabled())
            self.assertIn("does not allow", action.toolTip())
        self.assertIn("does not allow", tab.sidebar.no_notes.text())
        window.highlight()                                                           # by its key all the same
        self.assertFalse(tab.is_changed())
        window.close()
        allowed = make_pdf(self.tmp / "Allowed.pdf", 2, password="s3cret", owner="the-author")
        before = allowed.read_bytes()
        window, tab = self.opened(allowed, password="s3cret")
        self.select(tab, 0, "quick brown")
        window.ask_note = lambda *_args: "The launch code"
        window.note_action.trigger()
        self.assertGreater(self.tinted(self.page_image(tab, 0), (169, 63, 63, 11), marker_colour("yellow")), 0.5)
        window.ask_first_save = lambda tab: "save"
        window.save_action.trigger()
        self.saved(window)
        self.assertEqual(window.banner.severity(), "success")
        written = allowed.read_bytes()
        self.assertNotIn(b"launch code", written[len(before):])                      # what was added is encrypted too
        with self.assertRaises(an.Problem):
            an.read(written, "", 2)
        window.close()
        again, tab = self.opened(allowed, password="s3cret")
        self.assertEqual(self.texts(tab), [(0, "Yellow highlight", "The launch code")])

    def test_a_save_that_fails_leaves_the_file_and_says_why(self):
        window = self.changed(self.report)
        tab = window.current_tab()
        before = self.report.read_bytes()
        window.ask_first_save = lambda tab: "save"
        with mock.patch.object(an, "verify", side_effect=an.Problem("check", "It was not what was meant.")):
            window.save_action.trigger()
            self.saved(window)
        self.assertEqual((window.banner.severity(), window.banner.title()), ("error", "Not saved"))
        self.assertIn("It was not what was meant.", window.banner.message())
        self.assertIn("still in the tab", window.banner.message())
        self.assertNotIn("Traceback", window.banner.message())
        self.assertEqual(self.report.read_bytes(), before)
        self.assertEqual(sorted(os.listdir(self.report.parent)), sorted(set(os.listdir(self.report.parent))))
        self.assertEqual([name for name in os.listdir(self.report.parent) if name.endswith(".tmp")], [])
        self.assertTrue(tab.is_changed())
        # Through a link nothing is written: the file it leads to is not the one that was chosen.
        real = make_pdf(self.tmp / "real.pdf", 2)
        link = self.tmp / "link.pdf"
        link.symlink_to(real)
        linked = self.changed(link)
        linked.ask_first_save = lambda tab: "save"
        linked.save_action.trigger()
        self.saved(linked)
        self.assertEqual(linked.banner.severity(), "error")
        self.assertIn("is a link", linked.banner.message())
        self.assertTrue(link.is_symlink())
        self.assertEqual(real.read_bytes(), make_pdf(self.tmp / "same.pdf", 2).read_bytes())
        # The mode of the file is kept.
        os.chmod(self.report, 0o640)
        tab._watch()
        window.save_action.trigger()
        self.saved(window)
        self.assertEqual(window.banner.severity(), "success")
        self.assertEqual(stat.S_IMODE(os.stat(self.report).st_mode), 0o640)

    def test_the_real_dialogs(self):
        window = self.changed(self.report)
        tab = window.current_tab()

        failures: list[BaseException] = []

        def answer(button: str, check=None) -> None:
            def press() -> None:
                dialog = next(dialog for dialog in window.findChildren(fluent.ContentDialog) if dialog.is_open())
                try:
                    if check is not None:
                        check(dialog)
                    getattr(dialog, button).click()
                except BaseException as error:              # the dialog must close, or the test never ends
                    failures.append(error)
                    dialog.reject()
            QTimer.singleShot(60, press)

        def first(dialog) -> None:
            self.assertIn("1 highlight added will be written into Annual report.pdf", dialog.text_label.text())
            self.assertIn(str(self.tmp), dialog.text_label.text())
            self.assertEqual([dialog.primary_button.text(), dialog.secondary_button.text(), dialog.close_button.text()],
                             ["Save", "Save a copy", "Cancel"])

        answer("close_button", first)
        self.assertEqual(window._ask_first_save(tab), "cancel")
        answer("secondary_button")
        self.assertEqual(window._ask_first_save(tab), "copy")
        answer("primary_button", lambda dialog: self.assertEqual(
            (dialog.title_label.text(), dialog.secondary_button.text()),
            ("Save changes to Annual report.pdf?", "Don’t save")))
        self.assertEqual(window._ask_close([tab]), "save")
        answer("secondary_button", lambda dialog: self.assertIn("Annual report.pdf: 1 highlight added",
                                                               dialog.text_label.text()))
        self.assertEqual(window._ask_close([tab, tab]), "discard")
        answer("primary_button", lambda dialog: self.assertIs(dialog.default_button(), dialog.close_button))
        self.assertEqual(window._ask_changed(tab), "overwrite")
        answer("primary_button", lambda dialog: self.assertIsNone(dialog.secondary_button))
        self.assertEqual(window._ask_signed(tab), "copy")
        answer("close_button")
        self.assertFalse(window._ask_reload(tab))

        def write(dialog) -> None:
            self.assertEqual(dialog.note_box.accessibleName(), "Note")
            self.assertFalse(dialog.note_box.isReadOnly())
            self.shot(window, "note-dialog")
            dialog.note_box.setPlainText("Typed into the box")

        answer("primary_button", write)
        self.assertEqual(window._ask_note("Note on page 1", "", True), "Typed into the box")
        answer("close_button", lambda dialog: dialog.note_box.setPlainText("thrown away"))
        self.assertIsNone(window._ask_note("Note", "before", True))

        def read_only(dialog) -> None:
            self.assertTrue(dialog.note_box.isReadOnly())
            self.assertIsNone(dialog.primary_button)
            self.assertEqual(dialog.close_button.text(), "Close")

        answer("close_button", read_only)
        self.assertIsNone(window._ask_note("Note", "Somebody else's", False, "It cannot be changed here."))
        self.assertEqual(failures, [])


class WithoutTest(NotesCase):
    def test_nothing_is_written_before_a_save(self):
        folder = self.tmp / "docs"
        folder.mkdir()
        path = make_pdf(folder / "Plain.pdf", 3, annotations=OTHERS[:2])
        before = path.read_bytes()
        mark = an.signature(str(path))
        window, tab = self.opened(path)
        window.ask_note = lambda *_args: "A note"
        self.select(tab, 0, "quick brown")
        window.highlight_action.trigger()
        tab.select_note(-1)
        window.note_action.trigger()
        window.remove_note(tab, tab.notes.items[-1].key)
        window.undo_action.trigger()
        window.redo_action.trigger()
        tab.sidebar.show_tab("notes")
        testing.process(900)
        self.assertEqual(os.listdir(folder), ["Plain.pdf"])
        self.assertEqual((path.read_bytes(), an.signature(str(path))), (before, mark))
        window.close()                                                               # answered "do not save"
        self.assertEqual((os.listdir(folder), path.read_bytes()), (["Plain.pdf"], before))

    def test_the_window_does_not_wait_for_the_notes_to_be_read(self):
        release = threading.Event()
        real = an.read_file

        def slow(*arguments):
            release.wait(30)
            return real(*arguments)

        with mock.patch.object(an, "read_file", slow):
            window = self.window(self.report)
            tab = window.current_tab()
            try:
                self.assertEqual(tab.state, READY)                                   # shown, and can be read
                self.assertTrue(tab.notes_reading)
                self.assertEqual(window.page_total.text(), "/ 12")
                window.next_action.trigger()
                self.assertEqual(tab.view.current_page(), 1)
                tab.view._select_range(1, 19, 30)
                for action in (window.highlight_action, window.note_action):
                    self.assertFalse(action.isEnabled())
                    self.assertIn("still being read", action.toolTip())
                self.assertIn("Reading the document", tab.sidebar.no_notes.text())
                window.highlight()
                self.assertIsNone(tab.notes)
            finally:
                release.set()
            self.noted(tab)
        self.assertTrue(tab.can_annotate())
        self.assertTrue(window.highlight_action.isEnabled())
        # A tab that is closed while its file is read: the result comes to nothing.
        with mock.patch.object(an, "read_file", slow):
            release.clear()
            other = window.open_document(str(make_pdf(self.tmp / "Other.pdf", 2)))
            self.assertTrue(other.notes_reading)
            window.close_tab(window.tabs.index(other))
            release.set()
            testing.process(200)
        self.assertEqual([tab.title() for tab in window.tabs], ["Annual report.pdf"])

    def test_a_document_that_cannot_be_read_for_notes_is_still_read(self):
        # The index of this file points at itself: Qt PDF shows the document, the second reading does not end
        # by itself and is ended.
        data = self.report.read_bytes()
        start = int(data[data.rindex(b"startxref") + 10:].split()[0])
        looped = self.tmp / "Looped.pdf"
        looped.write_bytes(data.replace(b"trailer\n<< ", b"trailer\n<< /Prev %d " % start))
        with mock.patch.object(an, "READ_SECONDS", 0.3):
            window = self.window(looped)
            tab = window.current_tab()
            self.assertEqual(tab.state, READY)
            self.assertEqual(window.page_total.text(), "/ 12")
            self.noted(tab)
        if tab.notes is None:                                                        # this pypdf does not end by itself
            self.assertIn("took too long", tab.notes_text)
            self.assertFalse(window.highlight_action.isEnabled())
            self.assertIn("took too long", window.note_action.toolTip())
            self.assertIn("took too long", tab.sidebar.no_notes.text())
        window.next_action.trigger()
        self.assertEqual(tab.view.current_page(), 1)                                 # and is read all the same
        junk = self.tmp / "Odd.pdf"
        junk.write_bytes(data[:data.rindex(b"xref\n")] + b"xref\n0 1\n0000000000 65535 f \ntrailer\n<< >>\n"
                         b"startxref\n5\n%%EOF\n")
        tab = window.open_document(str(junk))
        self.noted(tab)
        if tab.state == READY and tab.notes is None:
            self.assertTrue(tab.notes_text)
            self.assertFalse(window.note_action.isEnabled())

    def test_a_document_larger_than_the_limit_is_read_and_not_annotated(self):
        with mock.patch.object(an, "MAX_BYTES", 2000):
            window, tab = self.opened(self.report)
        self.assertEqual(tab.state, READY)
        self.assertIsNone(tab.notes)
        self.assertIn("up to", tab.notes_text)
        self.assertFalse(window.note_action.isEnabled())
        self.assertIn("up to", window.note_action.toolTip())


@unittest.skipUnless(pdfgen.PYSIDE, "PySide6 is not installed")
class WithoutPypdfTest(test_ui.WindowCase):
    def test_what_qt_pdf_draws_of_a_file_s_annotations(self):
        """The pages come from Qt PDF with their annotations. It draws what has an appearance (a stamp), makes
        one for a highlight without, and draws neither form fields nor the borders of links: what the manual
        page says."""
        content = b"1 0 0 rg 0 0 228 20 re f"
        form = (b"<< /Type /XObject /Subtype /Form /BBox [0 0 228 20] /Length %d >>\nstream\n" % len(content)
                + content + b"\nendstream")
        path = self.tmp / "Kinds.pdf"
        path.write_bytes(test_annotations.one_page(b"/Annots [4 0 R 6 0 R 7 0 R 8 0 R]", (
            b"<< /Type /Annot /Subtype /Stamp /Rect [72 700 300 720] /AP << /N 5 0 R >> >>", form,
            b"<< /Type /Annot /Subtype /Highlight /Rect [72 600 300 620] /C [0 1 0] "
            b"/QuadPoints [72 620 300 620 72 600 300 600] >>",
            b"<< /Type /Annot /Subtype /Widget /FT /Tx /T (name) /V (Typed) /Rect [72 500 300 520] /AP << /N 5 0 R >> >>",
            b"<< /Type /Annot /Subtype /Link /Rect [72 400 300 420] /Border [0 0 3] /C [0 0 1] /Dest [3 0 R /Fit] >>")))
        window = self.window(path)
        tab = window.current_tab()
        self.assertEqual(tab.state, READY)
        image = render.render(tab.document.qt, render.Request("test", 0, 595, 842))
        colours = [image.pixelColor(150, 842 - y).name() for y in (710, 610, 510, 410)]
        self.assertEqual(colours, ["#ff0000", "#00ff00", "#ffffff", "#ffffff"])
        self.assertEqual(image.pixelColor(72, 842 - 410).name(), "#ffffff")           # nor a line around the link

    def test_without_pypdf_the_viewer_reads_and_says_what_to_install(self):
        with mock.patch.object(an, "AVAILABLE", False):
            window = self.window(self.report)
            tab = window.current_tab()
            testing.process(50)
            self.assertEqual(tab.state, READY)
            self.assertFalse(tab.notes_reading)
            self.assertIsNone(tab.notes)
            tab.view._select_range(0, 19, 30)
            for action in (window.highlight_action, window.note_action, window.undo_action, window.redo_action,
                           window.remove_note_action, window.save_action):
                self.assertFalse(action.isEnabled(), action.text())
            for action in (window.highlight_action, window.note_action):
                self.assertIn("python3-pypdf", action.toolTip())
                self.assertIn("not installed", action.toolTip())
            self.assertIn("python3-pypdf", window.highlight_button.toolTip())
            self.assertIn("python3-pypdf", tab.sidebar.no_notes.text())
            window.highlight()
            window.add_note()
            self.assertFalse(tab.is_changed())
            # Everything else is as it was: reading, copying, a copy of the file.
            window.copy_action.trigger()
            self.assertEqual(QApplication.clipboard().text(), "quick brown")
            target = self.tmp / "copy.pdf"
            window.choose_save = lambda _suggestion: str(target)
            window.save_copy_action.trigger()
            self.assertTrue(window.worker.wait(10))
            self.assertEqual(target.read_bytes(), self.report.read_bytes())
            with self.assertRaises(an.Problem) as caught:
                an.read(self.report.read_bytes())
            self.assertEqual((caught.exception.kind, str(caught.exception)), ("missing", an.MISSING))
            tab.sidebar.show_tab("notes")
            self.shot(window, "without-pypdf")
            window.close()
            self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
