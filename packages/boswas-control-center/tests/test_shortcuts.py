"""Keyboard shortcuts: Settings' copy of the compositor's rules (shortcuts.py) and the page that edits them.

The rules are checked against the compositor itself where its sources are
next to this package: the same actions in the same order (the conflict rule
depends on it), the same key names, and the same defaults as the shipped
compositor.toml. The page (ui/settings/shortcuts.py) runs offscreen against
real files in a temporary home with a model compositor that records keys.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures  # noqa: E402,F401  (import paths)
import test_settings_display as shared  # noqa: E402
import test_settings_taskbar as base  # noqa: E402

from boswas_control_center import compositorconfig as cc  # noqa: E402
from boswas_control_center import shortcuts as sc  # noqa: E402

DESKTOP = Path(__file__).resolve().parents[2] / "boswas-desktop"
RUST = DESKTOP / "crates" / "boswas-compositor" / "src" / "shortcuts.rs"
SHIPPED = DESKTOP / "config" / "compositor.toml"


class RulesTest(unittest.TestCase):
    def test_combinations_are_read_in_any_case_and_written_one_way(self):
        for text, written in (("super+e", "Super+E"), ("win + shift + s", "Super+Shift+S"),
                              ("Shift+Super+S", "Super+Shift+S"), ("control+alt+del", "Ctrl+Alt+Delete"),
                              ("Ctrl+Shift+Escape", "Ctrl+Shift+Esc"), ("Super+Ctrl+Return", "Super+Ctrl+Enter"),
                              ("Super+.", "Super+Period"), ("Super+KP_Add", "Super+KeypadPlus"), ("PrtSc", "Print"),
                              ("Alt+f4", "Alt+F4"), ("Super+page_up", "Super+PageUp")):
            self.assertEqual(sc.parse(text).text, written, text)
            self.assertEqual(sc.parse(written), sc.parse(text))
        for bad in ("", "Super+", "Super+Hyper+E", "Super+Super+E", "Super+F25", "Super+F01", "Super+Shift",
                    "Ctrl+é", "Super+E+F", 5, None, "Super+" * 40):
            with self.assertRaises(ValueError, msg=repr(bad)):
                sc.parse(bad)
        self.assertEqual(sc.parse("Super+Period").label, "Super+.")
        self.assertEqual(sc.parse("Super+KeypadPlus").label, "Super+Num Plus")
        self.assertEqual(sc.parse("Super+Plus").label, "Super+Plus", "not Super++")

    def test_what_can_never_be_a_shortcut(self):
        for text, refused in (("Super+5", True), ("Super+Shift+9", True), ("Alt+Tab", True), ("Alt+Shift+Tab", True),
                              ("Ctrl+Alt+F1", True), ("Ctrl+Alt+Shift+F12", True), ("Q", True), ("Shift+Q", True),
                              ("Esc", True), ("Super+Ctrl+5", False), ("Super+Alt+Tab", False),
                              ("Super+Ctrl+Alt+F1", False), ("Shift+F12", False), ("Pause", False), ("Ctrl+Q", False)):
            self.assertEqual(sc.unusable(sc.parse(text)) is not None, refused, text)

    def test_the_defaults_are_usable_and_each_belongs_to_one_action(self):
        seen = set()
        for action in sc.ACTIONS:
            self.assertTrue(1 <= len(action.defaults) <= sc.MAX_COMBOS, action.id)
            self.assertIn(action.group, sc.GROUPS)
            for text in action.defaults:
                combo = sc.parse(text)
                self.assertEqual(combo.text, text, "defaults are written in the canonical form")
                self.assertIsNone(sc.unusable(combo), text)
                self.assertNotIn(text, seen)
                seen.add(text)
        self.assertEqual([a.id for a in sc.ACTIONS if a.reserved], ["lock", "security_options"])
        self.assertEqual(sc.resolve({}), {a.id: list(a.defaults) for a in sc.ACTIONS})

    def test_the_on_screen_keyboard_has_a_shortcut_of_its_own(self):
        action = sc.BY_ID["on_screen_keyboard"]
        self.assertEqual((action.defaults, action.group, action.reserved), (("Super+Ctrl+O",), sc.ACCESSIBILITY, False))
        self.assertIn("On-screen keyboard", action.label)
        # No other action has the combination, and the keys beside it stay free for applications.
        owners = [other.id for other in sc.ACTIONS if "Super+Ctrl+O" in other.defaults]
        self.assertEqual(owners, ["on_screen_keyboard"])
        for near in ("Super+O", "Ctrl+O"):
            self.assertFalse(any(near in other.defaults for other in sc.ACTIONS), near)

    def test_conflicts_go_to_the_more_specific_file(self):
        everything = {a.id: list(a.defaults) for a in sc.ACTIONS}
        shipped = {a.id: 1 for a in sc.ACTIONS}
        mine = dict(everything, files=["Super+D"])
        used = sc.resolve(mine, dict(shipped, files=3))
        self.assertEqual(used["files"], ["Super+D"])
        self.assertEqual(used["show_desktop"], [], "Super+D moved")
        self.assertEqual(sc.resolve(mine, dict(shipped, files=1, show_desktop=2))["show_desktop"], ["Super+D"])
        # Between equals, the action earlier in the table.
        both = sc.resolve({"files": ["Super+J"], "search": ["Super+J"]})
        self.assertEqual((both["search"], both["files"]), (["Super+J"], []))
        # The reserved ones cannot move or be taken.
        locked = sc.resolve({"lock": ["Super+K"], "widgets": ["Super+L"]}, {"widgets": 3})
        self.assertEqual((locked["lock"], locked["widgets"]), (["Super+L"], []))

    def test_check_and_tidy_follow_the_compositor(self):
        self.assertEqual(sc.check("files", "super+f"), ["Super+F"])
        self.assertEqual(sc.check("files", []), [])
        self.assertEqual(sc.check("files", ["Super+F", "super+f"]), ["Super+F"])
        for bad in (["Q"], ["Super+3"], ["Super+A"] * 5 + ["Super+B"], 3):
            with self.assertRaises(ValueError):
                sc.check("files", bad)
        with self.assertRaises(ValueError):
            sc.check("lock", ["Super+K"])
        self.assertEqual(sc.check("lock", ["Super+L"]), ["Super+L"])
        with self.assertRaises(ValueError):
            sc.check("launch_rockets", ["Super+Q"])
        self.assertEqual(sc.tidy("files", ["Super+F", "nonsense", "Q", "Alt+Tab"]), ["Super+F"])
        self.assertEqual(sc.tidy("files", "Super+F"), ["Super+F"])
        self.assertEqual(sc.tidy("lock", ["Super+K"]), ["Super+L"])
        self.assertTrue(sc.accepts("Super+F") and sc.accepts([]) and not sc.accepts(3) and not sc.accepts([3]))

    def test_an_assignment_writes_both_actions(self):
        used = sc.resolve({})
        self.assertEqual(sc.assignment(used, "files", sc.parse("Super+D")), {"files": ["Super+D"], "show_desktop": []})
        self.assertEqual(sc.assignment(used, "emoji", sc.parse("Super+Period")), {"emoji": ["Super+Period"]})
        self.assertEqual(sc.assignment(used, "files", sc.parse("Super+Semicolon")),
                         {"files": ["Super+Semicolon"], "emoji": ["Super+Period"]}, "Emoji keeps its other key")
        for action, keys in (("files", "Super+L"), ("files", "Super+4"), ("lock", "Super+K"), ("files", "Q")):
            with self.assertRaises(ValueError, msg=f"{action} {keys}"):
                sc.assignment(used, action, sc.parse(keys))


@unittest.skipUnless(RUST.is_file() and SHIPPED.is_file(), "the compositor's sources are not in this tree")
class SameAsTheCompositorTest(unittest.TestCase):
    def test_the_same_actions_in_the_same_order_with_the_same_defaults(self):
        source = RUST.read_text(encoding="utf-8")
        table = source[source.index("pub const TABLE"):source.index("/// The index of an action")]
        ids = re.findall(r'(?:entry\(\s*|id: )"([a-z_]+)"', table)
        self.assertEqual(ids, [a.id for a in sc.ACTIONS])
        shipped = tomllib.loads(SHIPPED.read_text(encoding="utf-8"))["shortcuts"]
        self.assertEqual(set(shipped), {a.id for a in sc.ACTIONS})
        for action in sc.ACTIONS:
            self.assertEqual(shipped[action.id], list(action.defaults), action.id)

    def test_the_same_key_names(self):
        source = RUST.read_text(encoding="utf-8")
        block = source[source.index("const NAMED_KEYS"):source.index("/// The keysym a key is matched by")]
        rust = re.findall(r'\("([A-Za-z]+)", keysyms::', block)
        self.assertEqual(rust, [name for name, _aliases in sc.NAMED_KEYS])


class SchemaTest(unittest.TestCase):
    def test_the_settings_files_know_the_shortcuts_and_the_x11_scaling(self):
        self.assertEqual(cc.check_value("shortcuts", "files", "Super+F"), ["Super+F"])
        with self.assertRaises(cc.InvalidValue):
            cc.check_value("shortcuts", "files", ["Super+L", "Q"])
        with self.assertRaises(cc.InvalidValue):
            cc.check_value("shortcuts", "nonsense", ["Super+F"])
        self.assertEqual(cc.check_value("xwayland", "scaling", "enlarge"), "enlarge")
        with self.assertRaises(cc.InvalidValue):
            cc.check_value("xwayland", "scaling", "blurry")
        self.assertEqual(cc.defaults()["xwayland"]["scaling"], "native")
        text = cc.serialize({"shortcuts": {"files": ["Super+F"], "widgets": []}, "xwayland": {"scaling": "enlarge"}})
        self.assertEqual(tomllib.loads(text), {"xwayland": {"scaling": "enlarge"},
                                               "shortcuts": {"files": ["Super+F"], "widgets": []}})
        # An unknown action makes the file unreadable for the compositor, and so for Settings.
        self.assertIn("unknown key shortcuts.launch", cc._schema_problem({"shortcuts": {"launch": "Super+Q"}}))
        self.assertIn("wrong kind", cc._schema_problem({"shortcuts": {"files": 3}}))
        self.assertEqual(cc._schema_problem({"shortcuts": {"files": "Super+F"}}), "")


if shared.HAVE_QT:
    from boswas_fluent import testing
    from PySide6.QtCore import Qt

    from boswas_control_center.ui.settings import shortcuts as page

    class Recording(shared.FakeCompositor):
        """The model compositor, which records the keys it was told to (``capture-keys``)."""

        def __init__(self, answers: list[dict]) -> None:
            super().__init__(shared.HEADLESS)
            self.answers = list(answers)
            self.asked = 0

        def request(self, command: str, **arguments) -> object:
            self._check()
            if command != "capture-keys":
                raise cc.ControlError("failed", "unknown command")
            self.asked += 1
            assert 1 <= arguments.get("seconds", 0) <= 30
            return self.answers.pop(0) if self.answers else {"cancelled": True, "why": "no keys were pressed"}

    class QtKeysTest(unittest.TestCase):
        def test_qt_keys_name_the_same_keys(self):
            K, M = Qt.Key, Qt.KeyboardModifier
            meta_shift = M.MetaModifier | M.ShiftModifier
            for key, mods, text in ((K.Key_E, M.MetaModifier, "Super+E"), (K.Key_S, meta_shift, "Super+Shift+S"),
                                    (K.Key_Exclam, meta_shift, "Super+Shift+1"),
                                    (K.Key_Plus, meta_shift, "Super+Shift+Equal"),
                                    (K.Key_Plus, M.MetaModifier | M.KeypadModifier, "Super+KeypadPlus"),
                                    (K.Key_Return, M.ControlModifier | M.MetaModifier, "Super+Ctrl+Enter"),
                                    (K.Key_Enter, M.ControlModifier | M.MetaModifier | M.KeypadModifier,
                                     "Super+Ctrl+KeypadEnter"),
                                    (K.Key_Backtab, M.AltModifier | M.ShiftModifier, "Alt+Shift+Tab"),
                                    (K.Key_F11, M.NoModifier, "F11"), (K.Key_Period, M.MetaModifier, "Super+Period"),
                                    (K.Key_Print, M.ShiftModifier, "Shift+Print")):
                self.assertEqual(page.combo_from_qt(key, mods).text, text, text)
            self.assertIsNone(page.combo_from_qt(K.Key_Meta, M.MetaModifier), "a modifier on its own")
            self.assertIsNone(page.combo_from_qt(K.Key_Eacute, M.MetaModifier), "not a key a shortcut can use")

    class ShortcutsPageTest(base.DesktopCase):
        def open_page(self, answers: list[dict]):
            self.compositor = Recording(answers)
            self.settings = shared.make_settings(self.compositor)
            return self.open(page.KeyboardShortcutsSection(config=self.settings), height=900)

        def record(self, section, action_id: str):
            card, row = section.items[action_id]
            testing.click(row.change)
            testing.wait_until(lambda: section.dialog is not None and not section.dialog.listening, 5.0)
            return section.dialog

        def test_every_action_is_listed_with_its_keys(self):
            section = self.open_page([])
            self.assertEqual(set(section.items), {a.id for a in sc.ACTIONS})
            card, row = section.items["files"]
            self.assertEqual(row.keys.text(), "Super+E")
            self.assertEqual(section.items["emoji"][1].keys.text(), "Super+. or Super+;")
            self.assertEqual(section.items["zoom_in"][1].keys.text(), "Super+Plus or Super+= (and 2 more)")
            self.assertTrue(row.reset.isHidden(), "nothing to reset")
            lock_card, lock = section.items["lock"]
            self.assertTrue(lock.change.isHidden(), "Super+L cannot be changed")
            self.assertFalse(section.reset_all.isEnabled())
            self.pictures(section, "keyboard-shortcuts")

        def test_recorded_keys_move_from_the_action_that_had_them(self):
            section = self.open_page([{"keys": "Super+D", "unusable": None}])
            dialog = self.record(section, "files")
            self.assertEqual(dialog.keys.text(), "Super+D")
            self.assertIn("Show the desktop", dialog.problem.message())
            self.assertTrue(dialog.primary_button.isEnabled())
            keep = os.environ.get("BOSWAS_TEST_GRABS")
            for scheme in ("dark", "light"):
                testing.set_scheme(scheme)
                testing.process(20)
                path = testing.grab(dialog.window(), self.tmp / f"record-dialog-{scheme}.png")
                if keep:
                    shutil.copy(path, os.path.join(keep, path.name))
            testing.set_scheme("dark")
            testing.click(dialog.primary_button)
            shared.settle(section)
            self.assertEqual(self.written(), {"shortcuts": {"files": ["Super+D"], "show_desktop": []}})
            self.assertGreaterEqual(self.compositor.reloads, 1)
            card, row = section.items["files"]
            self.assertEqual(row.keys.text(), "Super+D")
            self.assertFalse(row.reset.isHidden())
            show_card, show = section.items["show_desktop"]
            self.assertEqual(show.keys.text(), "None")
            self.assertIn("Open Files", show_card.description_label.text())
            # Reset gives Show desktop its key back, and Files loses it.
            testing.click(show.reset)
            shared.settle(section)
            self.assertEqual(self.written(), {"shortcuts": {"files": []}})
            self.assertEqual(section.items["show_desktop"][1].keys.text(), "Super+D")
            testing.click(section.reset_all)
            shared.settle(section)
            self.assertNotIn("shortcuts", self.written())

        def test_keys_that_cannot_be_a_shortcut_are_refused_with_the_reason(self):
            section = self.open_page([{"keys": "Super+3", "unusable": "taskbar"}, {"keys": "Super+L", "unusable": None},
                                      {"keys": "Super+J", "unusable": None}])
            dialog = self.record(section, "files")
            self.assertFalse(dialog.primary_button.isEnabled(), "Super+3 opens the taskbar's apps")
            testing.click(dialog.record_again)
            testing.wait_until(lambda: not dialog.listening, 5.0)
            self.assertFalse(dialog.primary_button.isEnabled(), "Super+L is the lock's")
            testing.click(dialog.record_again)
            testing.wait_until(lambda: not dialog.listening, 5.0)
            self.assertTrue(dialog.primary_button.isEnabled())
            testing.click(dialog.primary_button)
            shared.settle(section)
            self.assertEqual(self.written(), {"shortcuts": {"files": ["Super+J"]}})
            self.assertEqual(self.compositor.asked, 3)

        def test_without_a_desktop_the_dialog_reads_the_keys_itself(self):
            section = self.open_page([])
            self.compositor.running = False
            card, row = section.items["terminal"]
            testing.click(row.change)
            dialog = section.dialog
            testing.wait_until(lambda: dialog.local, 5.0)
            testing.key(dialog.keys, Qt.Key.Key_K, Qt.KeyboardModifier.MetaModifier | Qt.KeyboardModifier.AltModifier)
            self.assertEqual(dialog.keys.text(), "Super+Alt+K")
            testing.click(dialog.primary_button)
            shared.settle(section)
            self.assertEqual(self.written(), {"shortcuts": {"terminal": ["Super+Alt+K"]}})


if __name__ == "__main__":
    unittest.main()
