"""The Mouse, Touchpad and Keyboard sections, offscreen, on real settings files in a temporary home."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures  # noqa: E402,F401  (import paths)
import test_settings_display as shared  # noqa: E402
from test_xkb import SAMPLE  # noqa: E402

from boswas_control_center import commands  # noqa: E402
from boswas_control_center import compositorconfig as cc  # noqa: E402
from boswas_control_center import fcitx5profile as fp  # noqa: E402
from boswas_control_center import xkb  # noqa: E402
from boswas_control_center.errors import CommandFailed  # noqa: E402

try:
    from boswas_fluent import testing
    from PySide6.QtCore import Qt
    HAVE_QT = True
except ImportError:
    HAVE_QT = False

# /proc/bus/input/devices of a laptop with a touch screen, a pen and a USB mouse (shortened to the lines read).
DEVICES = """\
I: Bus=0011 Vendor=0001 Product=0001 Version=ab83
N: Name="AT Translated Set 2 keyboard"
H: Handlers=sysrq kbd event3 leds
B: PROP=0
B: EV=120013
B: KEY=402000000 3803078f800d001 feffffdfffefffff fffffffffffffffe

I: Bus=0018 Vendor=06cb Product=cd41 Version=0100
N: Name="SYNA2B31:00 06CB:CD41 Touchpad"
H: Handlers=mouse1 event6
B: PROP=5
B: EV=1b
B: KEY=e520 10000 0 0 0 0
B: ABS=2e0800000000003

I: Bus=0018 Vendor=04f3 Product=2a3b Version=0100
N: Name="ELAN Touchscreen"
H: Handlers=event8
B: PROP=2
B: EV=1b
B: KEY=e520 0 0 0 0 0
B: ABS=3273800000000003

I: Bus=0003 Vendor=056a Product=0374 Version=0110
N: Name="Wacom Intuos S Pen"
H: Handlers=mouse3 event11
B: PROP=1
B: EV=1f
B: KEY=1c63 0 70033 0 0 0 0 0 0 0 0
B: ABS=1000003000003

I: Bus=0003 Vendor=046d Product=c077 Version=0111
N: Name="Logitech USB Optical Mouse"
H: Handlers=mouse2 event9
B: PROP=0
B: EV=17
B: KEY=ff0000 0 0 0 0
B: REL=903
"""


if HAVE_QT:
    from boswas_control_center.ui.settings import input as sections

    class InputCase(testing.FluentTestCase):
        def setUp(self) -> None:
            super().setUp()
            self.user = Path(os.environ["XDG_CONFIG_HOME"], "boswas", "compositor.toml")
            self.compositor = shared.FakeCompositor(shared.HEADLESS)
            self.settings = shared.make_settings(self.compositor)
            self.devices = self.tmp / "devices"
            self.devices.write_text(DEVICES)

        def write(self, text: str) -> None:
            self.user.parent.mkdir(parents=True, exist_ok=True)
            self.user.write_text(text)

        def open(self, section, height: int = 700):
            self.show(section, 900, height)
            section.activate()
            shared.settle(section)
            return section

        def get(self, table: str, key: str):
            return cc.Settings(dict(os.environ)).snapshot().get(table, key)

    class TouchpadDetectionTest(unittest.TestCase):
        def test_only_the_touchpad_is_a_touchpad(self):
            self.assertEqual(sections.touchpads(DEVICES), ["SYNA2B31:00 06CB:CD41 Touchpad"])
            self.assertEqual(sections.touchpads(DEVICES.replace("B: PROP=5", "B: PROP=7")), [])     # a touch screen
            self.assertEqual(sections.touchpads(""), [])

        def test_odd_text_is_skipped(self):
            hostile = ("N: Name=\"\x1b[31mPad\x00\"\nB: KEY=e520 10000 0 0 0 0\nB: PROP=zz\n\n"
                       "B: KEY=not hex at all\n\nN: Name=\nB: KEY=e520 10000 0 0 0 0\n\n"
                       "garbage\n\n" + "B: KEY=" + "ffffffffffffffff " * 500 + "\n")
            # (the last block has every bit set, the pen's too: not a touchpad)
            self.assertEqual(sections.touchpads(hostile), ["[31mPad", "Touchpad"])

        def test_an_unreadable_list_is_unknown(self):
            self.assertIsNone(sections.read_touchpads("/nonexistent/devices"))

    class EnvironmentRunner:
        """Records the commands that pass the pointer size on; the programs exist or not as a test says."""

        def __init__(self, installed=("systemctl", "dbus-update-activation-environment"), failing=()):
            self.installed = {commands.EXECUTABLES[name] for name in installed}
            self.failing = {commands.EXECUTABLES[name] for name in failing}
            self.ran = []

        def available(self, path):
            return path in self.installed

        def run(self, command, timeout):
            commands._check(command)
            assert timeout > 0
            self.ran.append(command)
            if command[0] in self.failing:
                raise CommandFailed(command[0], "no user manager")
            return commands.Completed(0, "", "")

    class MouseTest(InputCase):
        def test_shows_and_changes_the_pointer_settings(self):
            self.write("[pointer]\naccel_speed = 0.4\naccel_profile = \"flat\"\nleft_handed = true\n"
                       "natural_scroll = true\ncursor_size = 40\n")
            runner = EnvironmentRunner()
            section = self.open(sections.MouseSection(config=self.settings, runner=runner))
            self.assertEqual(section.speed.value(), 4)
            self.assertFalse(section.precision.isChecked())
            self.assertEqual((section.primary.currentText(), section.scroll.currentText(), section.size.currentText()),
                             ("Right", "Wheel down scrolls up", "Custom (40)"))
            testing.click(section.precision)
            shared.choose(section.primary, False)
            shared.choose(section.scroll, False)
            shared.choose(section.size, 48)
            section.speed.setFocus()
            for _ in range(7):
                testing.key(section.speed, Qt.Key.Key_Left)
            shared.settle(section)
            self.assertEqual([self.get("pointer", key) for key in ("accel_profile", "left_handed", "natural_scroll",
                                                                    "cursor_size", "accel_speed")],
                             ["adaptive", False, False, 48, -0.3])
            self.assertEqual([section.size.itemText(i) for i in range(section.size.count())],
                             ["Small (24)", "Medium (32)", "Large (48)", "Extra large (64)"])
            self.assertFalse(section.notice.isVisible())
            self.assertGreaterEqual(self.compositor.reloads, 2)
            self.assertEqual(runner.ran, [["/usr/bin/systemctl", "--user", "set-environment", "XCURSOR_SIZE=48"],
                                          ["/usr/bin/dbus-update-activation-environment", "XCURSOR_SIZE=48"]],
                             "the size, and only after the size changed, reaches what starts programs later")
            self.assertIn("open ones keep theirs", section.size.parent().description())
            testing.grab(section, self.tmp / "mouse.png")

        def test_the_pointer_size_alone_and_its_environment(self):
            runner = EnvironmentRunner(installed=("systemctl",))
            section = self.open(sections.PointerSection(config=self.settings, runner=runner))
            shared.choose(section.size, 64)
            shared.settle(section)
            self.assertEqual(self.get("pointer", "cursor_size"), 64)
            self.assertEqual(runner.ran, [["/usr/bin/systemctl", "--user", "set-environment", "XCURSOR_SIZE=64"]],
                             "without dbus-update-activation-environment the user manager alone")
            failing = EnvironmentRunner(failing=("systemctl",))
            self.assertEqual(sections.publish_cursor_size(failing, 32),
                             [["/usr/bin/dbus-update-activation-environment", "XCURSOR_SIZE=32"]])
            self.assertEqual(len(failing.ran), 2, "a failure is not an error of the setting")
            for odd in (8, 97, True, "48", None):
                self.assertEqual(sections.publish_cursor_size(EnvironmentRunner(), odd), [], odd)

        def test_a_file_the_desktop_rejects_is_told_and_repaired_by_a_change(self):
            self.write("[pointer]\nleft_handed = true\nwheel = 3\n")
            section = self.open(sections.MouseSection(config=self.settings))
            self.assertEqual(section.primary.currentText(), "Left")                 # the file is not in use
            self.assertEqual(section.notice.severity(), "warning")
            self.assertIn("unknown key pointer.wheel", section.notice.message())
            shared.choose(section.primary, True)
            shared.settle(section)
            self.assertIn("compositor.toml.bak", section.notice.message())
            self.assertTrue(self.get("pointer", "left_handed"))
            self.assertEqual(section.primary.currentText(), "Right")

    class TouchpadTest(InputCase):
        def test_switches_and_scrolling(self):
            section = self.open(sections.TouchpadSection(config=self.settings, devices_file=str(self.devices)))
            self.assertFalse(section.absent.isVisible())
            self.assertTrue(section.tap.isChecked() and section.typing.isChecked() and section.gestures.isChecked())
            self.assertEqual(section.scroll.currentText(), "Content follows your fingers")
            for switch in (section.tap, section.typing, section.gestures):
                testing.click(switch)
            shared.choose(section.scroll, False)
            section.speed.setFocus()
            testing.key(section.speed, Qt.Key.Key_End)
            shared.settle(section)
            self.assertEqual([self.get("touchpad", key) for key in ("tap_to_click", "disable_while_typing", "gestures",
                                                                     "natural_scroll", "accel_speed")],
                             [False, False, False, False, 1.0])
            self.assertFalse(section.tap.isChecked() or section.gestures.isChecked())

        def test_without_a_touchpad_the_section_says_so(self):
            self.devices.write_text(DEVICES.replace("B: PROP=5", "B: PROP=7"))
            section = self.open(sections.TouchpadSection(config=self.settings, devices_file=str(self.devices)))
            self.assertTrue(section.absent.isVisible())
            self.assertIn("No touchpad was found", section.absent.message())
            testing.click(section.tap)                                               # the settings still work
            shared.settle(section)
            self.assertFalse(self.get("touchpad", "tap_to_click"))
            unknown = self.open(sections.TouchpadSection(config=self.settings, devices_file="/nonexistent"))
            self.assertFalse(unknown.absent.isVisible())

    class KeyboardTest(InputCase):
        def keyboard(self, text: str = "", catalog: xkb.Catalog | None = None):
            if text:
                self.write(text)
            return self.open(sections.KeyboardSection(config=self.settings, catalog=catalog or xkb.parse(SAMPLE)), 900)

        def titles(self, section) -> list[str]:
            return [card.title() for card in section.layouts.cards()]

        def layout(self) -> tuple[str, str]:
            return self.get("keyboard", "layout"), self.get("keyboard", "variant")

        def test_layouts_are_listed_by_name(self):
            section = self.keyboard("[keyboard]\nlayout = \"us,de,in,zz\"\nvariant = \",neo,eng,odd\"\n")
            self.assertEqual(self.titles(section), ["English (US)", "German (Neo 2)", "English (India, with rupee)",
                                                    "zz (odd)"])
            self.assertEqual([card.description() for card in section.layouts.cards()],
                             ["us", "de (neo)", "in (eng)", "zz (odd)"])
            self.assertFalse(section.add_button.isEnabled())
            self.assertIn("4 layouts are the most", section.layouts.header.description())
            rows = section.layout_rows
            self.assertFalse(rows[0].up.isEnabled() or rows[3].down.isEnabled())
            self.assertTrue(rows[0].down.isEnabled() and rows[3].up.isEnabled() and rows[1].remove.isEnabled())
            self.assertEqual(rows[1].remove.toolTip(), "Remove German (Neo 2)")
            testing.grab(section, self.tmp / "keyboard.png")

        def test_reorder_and_remove_down_to_one(self):
            section = self.keyboard("[keyboard]\nlayout = \"us,de,in\"\nvariant = \",neo,\"\n")
            testing.click(section.layout_rows[1].up)
            shared.settle(section)
            self.assertEqual(self.layout(), ("de,us,in", "neo,,"))
            self.assertEqual(self.titles(section), ["German (Neo 2)", "English (US)", "Indian"])
            testing.click(section.layout_rows[0].down)
            testing.click(section.layout_rows[1].down)
            shared.settle(section)
            self.assertEqual(self.layout(), ("us,in,de", ",,neo"))
            testing.click(section.layout_rows[0].remove)
            shared.settle(section)
            testing.click(section.layout_rows[1].remove)
            shared.settle(section)
            self.assertEqual(self.layout(), ("in", ""))
            self.assertEqual(self.titles(section), ["Indian"])
            only = section.layout_rows[0]
            self.assertFalse(only.remove.isEnabled() or only.up.isEnabled() or only.down.isEnabled())
            testing.click(only.remove)                                               # at least one stays
            shared.settle(section)
            self.assertEqual(self.layout(), ("in", ""))

        def test_add_a_layout_from_the_searchable_dialog(self):
            section = self.keyboard()
            self.assertEqual(self.titles(section), ["English (US)"])
            testing.click(section.add_button)
            self.assertIsNotNone(section.add_dialog)
            names = [section.add_list.item(i).text() for i in range(section.add_list.count())]
            self.assertEqual(len(names), 12)                                         # everything but the one in use
            self.assertNotIn("English (US)", names)
            self.assertFalse(section.add_dialog.primary_button.isEnabled())
            testing.type_text(section.add_search, "german")
            self.assertEqual([section.add_list.item(i).text() for i in range(section.add_list.count())],
                             ["German", "German (Neo 2)", "German (no dead keys)"])
            testing.grab(section, self.tmp / "add-layout.png")
            testing.click(section.add_list.viewport(),
                          section.add_list.visualItemRect(section.add_list.item(1)).center())
            self.assertTrue(section.add_dialog.primary_button.isEnabled())
            testing.click(section.add_dialog.primary_button)
            shared.settle(section)
            self.assertIsNone(section.add_dialog)
            self.assertEqual(self.layout(), ("us,de", ",neo"))
            self.assertEqual(self.titles(section), ["English (US)", "German (Neo 2)"])
            # Search, then Enter takes the first match; Cancel adds nothing.
            testing.click(section.add_button)
            testing.type_text(section.add_search, "hindi")
            testing.key(section.add_search, Qt.Key.Key_Return)
            shared.settle(section)
            self.assertEqual(self.layout(), ("us,de,in", ",neo,hin-kagapa"))
            testing.click(section.add_button)
            testing.type_text(section.add_search, "klingon")
            self.assertTrue(section.add_empty.isVisible())
            self.assertFalse(section.add_dialog.primary_button.isEnabled())
            testing.key(section.add_search, Qt.Key.Key_Return)                       # nothing to add
            self.assertIsNotNone(section.add_dialog)
            testing.click(section.add_dialog.close_button)
            shared.settle(section)
            self.assertEqual(self.layout(), ("us,de,in", ",neo,hin-kagapa"))

        def test_no_more_than_four_layouts(self):
            section = self.keyboard("[keyboard]\nlayout = \"us,de,in\"\n")
            self.assertTrue(section.add_button.isEnabled())
            section.add_layout(("fr", "bepo"))
            shared.settle(section)
            self.assertEqual(self.layout(), ("us,de,in,fr", ",,,bepo"))
            self.assertFalse(section.add_button.isEnabled())
            section.add_layout(("custom", ""))
            section.open_add_dialog()
            shared.settle(section)
            self.assertIsNone(section.add_dialog)
            self.assertEqual(self.layout(), ("us,de,in,fr", ",,,bepo"))
            five = self.keyboard("[keyboard]\nlayout = \"us,de,in,fr,custom\"\n")     # written by hand
            self.assertIn("not in use", five.layouts.cards()[4].description())
            self.assertNotIn("not in use", five.layouts.cards()[3].description())

        def test_the_second_switching_shortcut_keeps_other_options(self):
            section = self.keyboard("[keyboard]\noptions = \"caps:escape,grp:caps_toggle\"\n")
            self.assertEqual([section.switch.itemText(i) for i in range(section.switch.count())],
                             ["No second shortcut", "Right Alt (while pressed)", "Alt+Shift", "Caps Lock"])
            self.assertEqual(section.switch.currentText(), "Caps Lock")
            shared.choose(section.switch, "grp:alt_shift_toggle")
            shared.settle(section)
            self.assertEqual(self.get("keyboard", "options"), "caps:escape,grp:alt_shift_toggle")
            shared.choose(section.switch, "")
            shared.settle(section)
            self.assertEqual(self.get("keyboard", "options"), "caps:escape")
            self.assertEqual(section.switch.currentText(), "No second shortcut")

        def test_repeat_and_num_lock(self):
            section = self.keyboard()
            self.assertEqual((section.delay_value.text(), section.rate_value.text()), ("400 ms", "30 / s"))
            section.delay.setFocus()
            for _ in range(3):
                testing.key(section.delay, Qt.Key.Key_Left)
            section.rate.setFocus()
            for _ in range(10):
                testing.key(section.rate, Qt.Key.Key_Right)
            self.assertEqual((section.delay_value.text(), section.rate_value.text()), ("250 ms", "40 / s"))
            testing.click(section.numlock)
            shared.settle(section)
            self.assertEqual([self.get("keyboard", key) for key in ("repeat_delay", "repeat_rate", "numlock")],
                             [250, 40, True])
            testing.type_text(section.try_box, "aaa")                                # typing here changes nothing
            self.assertEqual(section.try_box.text(), "aaa")

        def test_without_the_xkb_list(self):
            section = self.keyboard("[keyboard]\nlayout = \"us,de\"\n", xkb.load("/nonexistent/evdev.lst"))
            self.assertTrue(section.problem.isVisible())
            self.assertIn("cannot be read", section.problem.message())
            self.assertEqual(self.titles(section), ["us", "de"])
            self.assertFalse(section.add_button.isEnabled())
            testing.click(section.layout_rows[1].up)                                 # the list can still be ordered
            shared.settle(section)
            self.assertEqual(self.layout(), ("de,us", ""))

        @unittest.skipUnless(Path(xkb.RULES_FILE).exists(), "xkb-data is not installed")
        def test_the_installed_layout_list_is_loaded_off_the_gui_thread(self):
            self.write("[keyboard]\nlayout = \"us,de\"\nvariant = \",neo\"\n")
            section = self.open(sections.KeyboardSection(config=self.settings))
            self.assertEqual(self.titles(section), ["English (US)", "German (Neo 2)"])
            self.assertGreater(section.switch.count(), 20)

    class ContractTest(testing.FluentTestCase):
        def test_sections_follow_the_contract(self):
            self.assertEqual([(cls.title, cls.page) for cls in sections.SECTIONS],
                             [("Mouse", "mouse"), ("Mouse pointer", "mouse-pointer"), ("Touchpad", "touchpad"),
                              ("Keyboard", "keyboard"), ("Input methods", "keyboard")])
            for cls in sections.SECTIONS:
                self.assertTrue(isinstance(cls.order, int) and cls.keywords)
                section = self.keep(cls())
                self.assertIsInstance(section.config, cc.Settings)
                section.deactivate()


if HAVE_QT:
    def engine(name: str, label: str, language: str, description: str = "") -> fp.Engine:
        own, english = fp.language_names(language)
        return fp.Engine(name, label, language, description, search=" ".join((name, label, own, english)).lower())

    # What a device with fcitx5, m17n's tables and one more engine has to add.
    ENGINES = (engine("pinyin", "Pinyin", "zh"),
               engine("m17n_hi_inscript", "InScript", "hi", "Hindi input method for inscript layout."),
               engine("m17n_hi_itrans", "ITRANS (by sound)", "hi", "Hindi input method by ITRANS."),
               engine("m17n_ta_tamil99", "Tamil 99", "ta", "Tamil input method for tamil99 layout."),
               engine("m17n_t_unicode", "Unicode by number", "*"))
    FOREIGN_PROFILE = ("[Groups/0]\nName=Work\nDefault Layout=de\nDefaultIM=keyboard-de\n\n[Groups/0/Items/0]\n"
                       "Name=keyboard-de\nLayout=\n\n[Groups/1]\nName=Home\nDefault Layout=us\nDefaultIM=mozc\n\n"
                       "[Groups/1/Items/0]\nName=keyboard-us\nLayout=\n\n[Groups/1/Items/1]\nName=mozc\nLayout=\n"
                       "Mode=hiragana\n\n[Groups/1/Items/2]\nName=m17n_ta_tamil99\nLayout=\n\n[GroupOrder]\n0=Home\n"
                       "1=Work\n\n[Future/Thing]\nKey=kept\n")

    class Typing(shared.FakeCompositor):
        """The model compositor, answering ``input-method`` like the real one: the input method runs when the
        person turned it on and there is a program for it."""

        def __init__(self, available: bool = True, problem: str | None = None) -> None:
            super().__init__(shared.HEADLESS)
            self.available, self.problem = available, problem

        def request(self, command: str, **arguments) -> object:
            self._check()
            if command != "input-method":
                raise cc.ControlError("failed", "unknown command")
            enabled = bool(self.settings.snapshot().get("input_method", "enabled"))
            return {"available": self.available, "enabled": enabled,
                    "running": enabled and self.available and self.problem is None, "problem": self.problem}

    class Fcitx:
        """The command runner as the running fcitx5 answers it: it takes the list it accepts and writes its
        own profile, as the real one does."""

        def __init__(self, profile: Path, installed: bool = True, fails: bool = False, refuses=()) -> None:
            self.profile, self.installed, self.fails, self.refuses = profile, installed, fails, refuses
            self.ran: list[list[str]] = []

        def available(self, path: str) -> bool:
            return self.installed and path == commands.EXECUTABLES["busctl"]

        def run(self, command, timeout):
            commands._check(command)
            assert timeout > 0
            self.ran.append(list(command))
            if self.fails:
                return commands.Completed(1, "", "Call failed: The name is not activatable")
            group, layout, words = command[11], command[12], command[14:]
            items = tuple(fp.Item(name, item_layout) for name, item_layout in zip(words[0::2], words[1::2])
                          if name not in self.refuses)
            others = [item.name for item in items if not fp.is_keyboard(item.name)]
            written = fp.Profile((fp.Group(group, layout, others[0] if others else items[0].name, items),), (group,))
            self.profile.parent.mkdir(parents=True, exist_ok=True)
            self.profile.write_text("# written by fcitx5\n" + fp.serialize(written), encoding="utf-8")
            return commands.Completed(0, "", "")

    class InputMethodsTest(InputCase):
        def setUp(self) -> None:
            super().setUp()
            self.profile = Path(os.environ["XDG_CONFIG_HOME"], "fcitx5", "profile")
            self.compositor = Typing()
            self.settings = shared.make_settings(self.compositor)
            self.fcitx = Fcitx(self.profile)

        def methods(self, text: str = "", height: int = 640, **keywords):
            if text:
                self.write(text)
            section = sections.InputMethodsSection(config=self.settings, runner=self.fcitx, environ=dict(os.environ),
                                                   engines=keywords.pop("engines", ENGINES),
                                                   catalog=xkb.parse(SAMPLE), **keywords)
            return self.open(section, height)

        def settle(self, section) -> None:
            shared.settle(section)
            testing.wait_until(lambda: not section.writing, 5)
            shared.settle(section)

        def titles(self, section) -> list[str]:
            return [card.title() for card in section.methods.cards()]

        def put_profile(self, text: str) -> None:
            self.profile.parent.mkdir(parents=True, exist_ok=True)
            self.profile.write_text(text, encoding="utf-8")

        def pictures(self, section, name: str) -> None:
            keep = os.environ.get("BOSWAS_TEST_GRABS")
            section.resize(900, section.sizeHint().height())
            testing.process(20)
            for scheme in ("dark", "light"):
                testing.set_scheme(scheme)
                path = testing.grab(section, self.tmp / f"{name}-{scheme}.png")
                if keep:
                    os.makedirs(keep, exist_ok=True)
                    shutil.copy(path, os.path.join(keep, path.name))
            testing.set_scheme("dark")

        def test_off_as_shipped_and_the_switch_starts_and_stops_it(self):
            section = self.methods()
            self.assertFalse(section.enabled.isChecked(), "off until the person asks for it")
            self.assertTrue(section.absent.isHidden() and section.state_bar.isHidden())
            self.assertEqual(self.titles(section), ["Keyboard (English (US))"])
            self.assertEqual(section.methods.header.description(), "Add one to type in another language")
            self.assertEqual(section.keys.text(), "Ctrl+Space")
            self.assertIn("not given the keys of password fields, of the lock screen or of the sign-in screen",
                          section.reads.text())
            self.assertTrue(section.reads.isVisible())
            testing.click(section.enabled)
            self.settle(section)
            self.assertEqual(cc._parse(self.user.read_bytes())[0], {"input_method": {"enabled": True}})
            self.assertGreaterEqual(self.compositor.reloads, 1, "the compositor starts it at once")
            self.assertTrue(section.enabled.isChecked() and section.state_bar.isHidden())
            self.assertFalse(self.profile.exists(), "the switch alone writes no list")
            testing.click(section.enabled)
            self.settle(section)
            self.assertFalse(self.get("input_method", "enabled"))
            self.assertNotIn("command", self.user.read_text(), "the program is never the person's to name")

        def test_a_device_without_an_input_method_says_so_and_offers_nothing(self):
            self.compositor = Typing(available=False)
            self.settings = shared.make_settings(self.compositor)
            section = self.methods("[input_method]\nenabled = true\n")
            self.assertTrue(section.absent.isVisible())
            self.assertIn("This device has no input method", section.absent.message())
            for widget in (section.switch_card, section.methods, section.keys_card, section.reads, section.add_button):
                self.assertFalse(widget.isVisible(), "no control that would do nothing")
            section.add_method("m17n_hi_itrans")                 # nothing to click; and nothing happens
            self.settle(section)
            self.assertFalse(self.profile.exists())
            self.pictures(section, "input-methods-none")

        def test_the_list_is_written_in_fcitx5s_form_while_it_does_not_run(self):
            section = self.methods()
            testing.click(section.add_button)
            testing.process(20)
            dialog = section.add_dialog
            self.assertIsNotNone(dialog)
            shown = [section.add_list.item(i).text() for i in range(section.add_list.count())]
            self.assertEqual(shown, ["中文 · Chinese", "    Pinyin", "हिन्दी · Hindi", "    InScript",
                                     "    ITRANS (by sound)", "தமிழ் · Tamil", "    Tamil 99", "Several languages",
                                     "    Unicode by number"], "by language, each with its own name and the English one")
            self.assertFalse(dialog.primary_button.isEnabled(), "a heading cannot be added")
            testing.type_text(section.add_search, "hindi sound")
            testing.process(20)
            shown = [section.add_list.item(i).text() for i in range(section.add_list.count())]
            self.assertEqual(shown, ["हिन्दी · Hindi", "    ITRANS (by sound)"])
            self.assertTrue(dialog.primary_button.isEnabled())
            testing.click(dialog.primary_button)
            self.settle(section)
            self.assertEqual(self.titles(section), ["Keyboard (English (US))", "हिन्दी · Hindi: ITRANS (by sound)"])
            self.assertEqual(self.fcitx.ran, [], "fcitx5 does not run: nothing is asked of it")
            text = self.profile.read_text(encoding="utf-8")
            self.assertEqual(text, "[Groups/0]\n# Group Name\nName=Default\n# Layout\nDefault Layout=us\n"
                             "# Default Input Method\nDefaultIM=m17n_hi_itrans\n\n[Groups/0/Items/0]\n# Name\n"
                             "Name=keyboard-us\n# Layout\nLayout=\n\n[Groups/0/Items/1]\n# Name\n"
                             "Name=m17n_hi_itrans\n# Layout\nLayout=\n\n[GroupOrder]\n0=Default\n\n")
            self.assertEqual(os.stat(self.profile).st_mode & 0o777, 0o600)
            self.assertEqual(section.methods.header.description(), "Turn input methods on to use them")
            # A second one, then order and removal; the keyboard stays first and stays.
            section.add_method("m17n_ta_tamil99")
            self.settle(section)
            rows = section.method_rows
            self.assertFalse(rows[0].up.isEnabled() or rows[0].down.isEnabled() or rows[0].remove.isEnabled())
            self.assertFalse(rows[1].up.isEnabled(), "nothing goes above the keyboard")
            self.assertTrue(rows[1].down.isEnabled() and rows[2].up.isEnabled() and rows[2].remove.isEnabled())
            testing.click(rows[2].up)
            self.settle(section)
            self.assertEqual(fp.read(dict(os.environ)).methods(), ["keyboard-us", "m17n_ta_tamil99", "m17n_hi_itrans"])
            self.assertEqual(fp.read(dict(os.environ)).current().default, "m17n_hi_itrans", "the one in use stays")
            testing.click(section.method_rows[2].remove)
            self.settle(section)
            self.assertEqual(fp.read(dict(os.environ)).methods(), ["keyboard-us", "m17n_ta_tamil99"])
            self.assertEqual(self.titles(section), ["Keyboard (English (US))", "தமிழ் · Tamil: Tamil 99"])
            self.assertEqual(self.fcitx.ran, [])
            self.pictures(section, "input-methods")

        def test_the_running_input_method_is_handed_the_list_and_writes_its_own_file(self):
            section = self.methods("[input_method]\nenabled = true\n[keyboard]\nlayout = \"in,us\"\n"
                                   "variant = \"eng,\"\n")
            self.assertTrue(section.enabled.isChecked())
            section.add_method("m17n_hi_itrans")
            self.settle(section)
            self.assertEqual(self.fcitx.ran, [commands.fcitx5_argv(
                "Default", "in", [("keyboard-in-eng", ""), ("m17n_hi_itrans", "")])], "the first layout of the session")
            self.assertIn("--auto-start=no", self.fcitx.ran[0])
            self.assertTrue(self.profile.read_text().startswith("# written by fcitx5\n"), "Settings did not write it")
            self.assertEqual(self.titles(section), ["Keyboard (English (India, with rupee))",
                                                    "हिन्दी · Hindi: ITRANS (by sound)"])
            self.assertEqual(section.methods.header.description(),
                             "The first is plain typing; the key below switches to the others")
            self.assertTrue(section.notice.isHidden(), section.notice.message())
            # What fcitx5 does not accept is not in the list afterwards, and the person is told.
            self.fcitx.refuses = ("m17n_ta_tamil99",)
            section.add_method("m17n_ta_tamil99")
            self.settle(section)
            self.assertIn("did not accept m17n_ta_tamil99", section.notice.message())
            self.assertEqual(len(self.titles(section)), 2)
            # It does not answer: nothing is written behind its back (it would write its own list over it).
            self.fcitx.refuses, self.fcitx.fails = (), True
            before = self.profile.read_text()
            section.add_method("pinyin")
            self.settle(section)
            self.assertIn("did not take the list", section.notice.message())
            self.assertEqual(self.profile.read_text(), before)
            self.assertEqual(len(self.titles(section)), 2, "the list shows what is in use")
            self.fcitx.fails, self.fcitx.installed = False, False
            section.add_method("pinyin")
            self.settle(section)
            self.assertIn("busctl is not installed", section.notice.message())
            self.assertEqual(self.profile.read_text(), before)

        def test_a_profile_somebody_else_wrote_is_shown_and_kept(self):
            self.put_profile(FOREIGN_PROFILE)
            section = self.methods()
            self.assertEqual(self.titles(section), ["Keyboard (English (US))", "mozc", "தமிழ் · Tamil: Tamil 99"])
            self.assertEqual(section.methods.cards()[1].description(),
                             "Not installed on this device; it is kept in your list")
            testing.click(section.method_rows[2].remove)
            self.settle(section)
            again = fp.read(dict(os.environ))
            self.assertEqual(again.methods(), ["keyboard-us", "mozc"])
            self.assertEqual([group.name for group in again.groups], ["Work", "Home"], "the other group is kept")
            self.assertEqual(again.groups[0].items, (fp.Item("keyboard-de"),))
            self.assertEqual(again.current().items[1].more, (("Mode", "hiragana"),))
            self.assertEqual(again.other, (("Future/Thing", (("Key", "kept"),)),))
            self.assertEqual(again.order, ("Home", "Work"))

        def test_a_file_that_cannot_be_a_profile_is_left_alone(self):
            self.put_profile("[Groups/0]\nName=Default\n" + "#" * (fp.MAX_BYTES + 1))
            before = self.profile.stat().st_size
            section = self.methods()
            self.assertIn("larger than 256 KiB", section.state_bar.message())
            self.assertFalse(section.add_button.isEnabled())
            self.assertEqual(self.titles(section), [])
            section.add_method("m17n_hi_itrans")
            section.set_methods(["keyboard-us"])
            self.settle(section)
            self.assertEqual(self.profile.stat().st_size, before, "not replaced")
            # A link: shown, and not written through.
            self.profile.unlink()
            target = self.tmp / "elsewhere"
            target.write_text(FOREIGN_PROFILE, encoding="utf-8")
            self.profile.symlink_to(target)
            section.refresh()
            self.settle(section)
            self.assertEqual(len(self.titles(section)), 3)
            section.remove_method(2)
            self.settle(section)
            self.assertIn("symbolic link", section.notice.message())
            self.assertEqual(target.read_text(encoding="utf-8"), FOREIGN_PROFILE)
            self.assertEqual(len(self.titles(section)), 3, "the list shows what is in the file")

        def test_turned_on_but_not_running_says_why(self):
            self.compositor = Typing(problem="it ended 3 times in a row right after it started")
            self.settings = shared.make_settings(self.compositor)
            section = self.methods("[input_method]\nenabled = true\n")
            self.assertTrue(section.enabled.isChecked())
            self.assertIn("turned on but does not run (it ended 3 times in a row right after it started)",
                          section.state_bar.message())
            self.assertIn("Turn it off and on", section.state_bar.message())
            # Without a desktop (a text console, another session): the settings wait.
            self.compositor.running = False
            section.refresh()
            self.settle(section)
            self.assertIn("apply the next time you sign in", section.state_bar.message())

        def test_no_engine_installed_leaves_nothing_to_add(self):
            section = self.methods(engines=())
            self.assertFalse(section.add_button.isEnabled())
            self.assertEqual(section.methods.header.description(), "No input method is installed on this device")
            section.open_add_dialog()
            self.assertIsNone(section.add_dialog)

        def test_search_and_the_deep_link_find_the_section(self):
            from boswas_control_center import catalog
            from boswas_control_center.ui import settings
            self.assertEqual(settings.section_id(sections.InputMethodsSection), "input-methods")
            self.assertIn(sections.InputMethodsSection, settings.sections_for("keyboard"))
            titles = {s.title: (s.page, s.section) for s in catalog.SETTINGS}
            self.assertEqual(titles["Input methods"], ("keyboard", "input-methods"))
            entries = catalog.entries(settings.search_entries())
            for query in ("input method", "type hindi", "ime", "fcitx", "chinese", "tamil", "type in another language",
                          "transliteration"):
                found = [e for e in entries if e.page == "keyboard" and
                         all(word in " ".join((e.title, *e.keywords)).casefold() for word in query.split())]
                self.assertTrue(found, query)


SESSION = Path(__file__).resolve().parents[2] / "boswas-desktop" / "session" / "boswas-session"


@unittest.skipUnless(SESSION.is_file() and shutil.which("sh") and shutil.which("awk"),
                     "the session script of this checkout, sh and awk are needed")
class SessionPointerSizeTest(unittest.TestCase):
    """boswas-session sets XCURSOR_SIZE from the key Settings writes (its cursor_size function, run by sh)."""

    def size(self, *files: Path) -> str:
        text = SESSION.read_text(encoding="utf-8")
        function = text[text.index("# BEGIN cursor_size"):text.index("# END cursor_size")]
        result = subprocess.run(["sh", "-c", function + '\ncursor_size "$@"', "sh", *map(str, files)],
                                capture_output=True, text=True, timeout=30, check=True)
        return result.stdout.strip()

    def test_the_session_reads_what_settings_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config")}
            defaults = home / "defaults.toml"
            defaults.write_text("[pointer]\ncursor_theme = \"Boswas-Cursors\"\ncursor_size = 24\n")
            system = home / "system.toml"
            user = home / "config" / "boswas" / "compositor.toml"
            settings = cc.Settings(env, system_files=(str(defaults), str(system)), control=cc.Control({}))
            self.assertEqual(self.size(defaults, system, user), "24")
            settings.update({("pointer", "cursor_size"): 48})
            self.assertEqual(self.size(defaults, system, user), "48")
            system.write_text("# administrator\n[ pointer ]\ncursor_size = 32 # bigger for everyone\n")
            self.assertEqual(self.size(defaults, system, user), "48", "the user's file is read last")
            settings.update({("pointer", "cursor_size"): None})
            self.assertEqual(self.size(defaults, system, user), "32")
            user.write_text("pointer.cursor_size = 500\n[keyboard]\ncursor_size = 80\n")
            self.assertEqual(self.size(defaults, system, user), "96", "clamped as the compositor clamps it")
            user.write_text("[pointer]\ncursor_size = 1.5\n" + "#" * 300000)
            self.assertEqual(self.size(defaults, system, user), "32", "a file the compositor ignores is skipped")
            self.assertEqual(self.size(home / "missing.toml"), "24")

    def test_the_script_exports_it(self):
        text = SESSION.read_text(encoding="utf-8")
        self.assertIn('XCURSOR_SIZE=$(cursor_size /usr/share/boswas/compositor/compositor.toml '
                      '/etc/boswas/compositor.toml \\\n\t"$user_config/boswas/compositor.toml")\nexport XCURSOR_SIZE',
                      text)
        self.assertNotIn("XCURSOR_SIZE:-24", text)


if __name__ == "__main__":
    unittest.main()
