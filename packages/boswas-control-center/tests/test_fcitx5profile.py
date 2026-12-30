"""fcitx5's profile as Settings reads and writes it, and the list of what can be added (no Qt)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures  # noqa: E402,F401  (import paths)

from boswas_control_center import commands, fcitx5profile as fp  # noqa: E402

# The file as fcitx5 5.1 writes it (taken from a run of the real program).
WRITTEN = """[Groups/0]
# Group Name
Name=Default
# Layout
Default Layout=us
# Default Input Method
DefaultIM=m17n_hi_itrans

[Groups/0/Items/0]
# Name
Name=keyboard-us
# Layout
Layout=

[Groups/0/Items/1]
# Name
Name=m17n_hi_itrans
# Layout
Layout=

[GroupOrder]
0=Default

"""

# A profile somebody else wrote: two groups (the second is the one in use), a key and a section fcitx5 5.1 does
# not have, an input method that is not installed here, an item out of order, a comment and a Windows line end.
FOREIGN = """# edited by hand
[Groups/0]
Name=Work
Default Layout=de
DefaultIM=keyboard-de
Colour=blue

[Groups/0/Items/0]
Name=keyboard-de
Layout=

[Groups/1/Items/1]
Name=mozc
Layout=
Mode=hiragana

[Groups/1]
Name="At home"
Default Layout=us
DefaultIM=mozc

[Groups/1/Items/0]
Name=keyboard-us
Layout=\r

[Groups/1/Items/2]
Name=m17n_ta_tamil99
Layout=in-tam

[GroupOrder]
0="At home"
1=Work

[Future/Thing]
Key=value with = signs
"""

HI_ITRANS = """;; hi-itrans.mim -- (input-method hi fake) in a comment does not count
(input-method hi itrans)

(description "Hindi input method by ITRANS and Harvard-Kyoto
transliteration systems.
You can use all the standard ITRANS key sequences.")

(title "क")
"""


def table(language: str, name: str, extra: str = "", version: str = "") -> str:
    return f"(input-method {language} {name}{version})\n(description \"{language} {name} table. More.\")\n{extra}\n"


class ProfileTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.environ = {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / "config")}
        self.file = self.home / "config" / "fcitx5" / "profile"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def put(self, text: str) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(text, encoding="utf-8")

    def test_fcitx5s_own_file_is_read_and_written_back_the_same(self):
        profile = fp.parse(WRITTEN)
        self.assertEqual(profile.methods(), ["keyboard-us", "m17n_hi_itrans"])
        group = profile.current()
        self.assertEqual((group.name, group.layout, group.default), ("Default", "us", "m17n_hi_itrans"))
        self.assertEqual(fp.serialize(profile), WRITTEN, "byte for byte what fcitx5 wrote")
        self.assertEqual(fp.group_call(profile), ("Default", "us", [("keyboard-us", ""), ("m17n_hi_itrans", "")]))

    def test_no_file_is_an_empty_list_and_the_first_change_makes_fcitx5s_first_group(self):
        profile = fp.read(self.environ)
        self.assertEqual((profile.methods(), profile.current()), ([], None))
        changed = fp.with_methods(profile, ["m17n_hi_itrans"], "keyboard-in-eng")
        self.assertEqual(changed.methods(), ["keyboard-in-eng", "m17n_hi_itrans"], "the keyboard comes first")
        group = changed.current()
        self.assertEqual((group.name, group.layout, group.default), ("Default", "in", "m17n_hi_itrans"))
        path = fp.write(self.environ, changed)
        self.assertEqual(path, str(self.file))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        text = self.file.read_text(encoding="utf-8")
        self.assertEqual(text, WRITTEN.replace("Default Layout=us", "Default Layout=in")
                         .replace("keyboard-us", "keyboard-in-eng"), "exactly the form fcitx5 writes")
        self.assertEqual(fp.read(self.environ), changed)

    def test_a_foreign_profile_is_read_leniently_and_nothing_of_it_is_lost(self):
        profile = fp.parse(FOREIGN)
        self.assertEqual([group.name for group in profile.groups], ["Work", '"At home"'])
        self.assertEqual(profile.current().name, '"At home"', "the first of [GroupOrder] is the one in use")
        self.assertEqual(profile.methods(), ["keyboard-us", "mozc", "m17n_ta_tamil99"], "by item number")
        # Add Hindi after the keyboard and drop Tamil; the rest stays as it was.
        changed = fp.with_methods(profile, ["keyboard-us", "m17n_hi_itrans", "mozc"])
        self.assertEqual(changed.methods(), ["keyboard-us", "m17n_hi_itrans", "mozc"])
        self.assertEqual(changed.current().default, "mozc", "what the switching key goes to stays")
        text = fp.serialize(changed)
        again = fp.parse(text)
        self.assertEqual(again, changed)
        work = again.groups[0]
        self.assertEqual((work.name, work.layout, work.default, work.more), ("Work", "de", "keyboard-de",
                                                                             (("Colour", "blue"),)))
        self.assertEqual(work.items, (fp.Item("keyboard-de"),), "the other group is untouched")
        mozc = next(item for item in again.current().items if item.name == "mozc")
        self.assertEqual(mozc.more, (("Mode", "hiragana"),), "a key this module does not know is kept")
        self.assertEqual(again.other, (("Future/Thing", (("Key", "value with = signs"),)),), "and so is a section")
        self.assertEqual(again.order, ('"At home"', "Work"))
        self.assertIn('Name="At home"\n', text, "the name is written as it was read")
        # An entry that is not installed here stays in the list, and is said to be missing.
        self.assertFalse(fp.describe("mozc", []).installed)
        # The group's name as fcitx5 means it, for the call over D-Bus.
        self.assertEqual(fp.group_call(changed)[0], "At home")
        self.assertEqual(commands.fcitx5_argv(*fp.group_call(changed))[11:14], ["At home", "us", "3"])
        # Removing the input method the key goes to: the next one takes its place.
        without = fp.with_methods(changed, ["keyboard-us", "m17n_hi_itrans"])
        self.assertEqual(without.current().default, "m17n_hi_itrans")
        only = fp.with_methods(changed, [])
        self.assertEqual((only.methods(), only.current().default), (["keyboard-us"], "keyboard-us"))

    def test_hostile_and_broken_files(self):
        # Not a profile at all: read as an empty list (fcitx5 would start anew too), never an error.
        for text in ("", "\n\n", "just words", "[Groups/0]\n", "[Groups/x]\nName=A\n", "[Groups/0/Items/0]\nName=a\n",
                     "Name=before any section\n[GroupOrder]\n0=Nowhere\n", "[[[[\n]]]]\n=\n==\n[Groups/99999999]\n",
                     "[Groups/0]\nName\n", "\ufeff[Groups/0]\nName=\n"):
            profile = fp.parse(text)
            self.assertEqual(profile.methods(), [], repr(text))
            self.assertIsNone(profile.current(), repr(text))
        # Names that are not input methods never reach a command line, however they got into the file.
        for bad in ("--help", "a b", "a;b", "$(reboot)", "", "x" * 200, "naïve", "a\tb", "-x"):
            profile = fp.parse(f"[Groups/0]\nName=Default\n[Groups/0/Items/0]\nName={bad}\nLayout=\n")
            if profile.methods():
                with self.assertRaises(fp.ProfileError, msg=bad):
                    fp.group_call(profile)
            with self.assertRaises(fp.ProfileError, msg=bad):
                fp.with_methods(fp.Profile(), ["keyboard-us", bad])
        hostile_group = fp.parse("[Groups/0]\nName=\"a\\nb\"\n[Groups/0/Items/0]\nName=keyboard-us\nLayout=\n")
        self.assertEqual(fp.unquote(hostile_group.current().name), "a\nb")
        with self.assertRaises(fp.ProfileError):
            fp.group_call(hostile_group)
        bad_layout = fp.parse("[Groups/0]\nName=D\nDefault Layout=us; rm\n[Groups/0/Items/0]\nName=keyboard-us\n")
        with self.assertRaises(fp.ProfileError):
            fp.group_call(bad_layout)
        with self.assertRaises(fp.ProfileError):
            fp.group_call(fp.Profile())
        with self.assertRaises(fp.ProfileError):
            fp.with_methods(fp.Profile(), [f"m17n_x_{n}" for n in range(fp.MAX_METHODS + 1)])
        # Many sections and long lines are read without harm.
        many = "".join(f"[Groups/0/Items/{n}]\nName=m17n_x_{n}\nLayout=\n" for n in range(3000))
        self.assertLessEqual(len(fp.parse("[Groups/0]\nName=D\n" + many).methods()), 3000)

    def test_a_huge_file_a_binary_file_a_folder_and_a_link_are_left_alone(self):
        self.put("[Groups/0]\nName=Default\n" + "#" * (fp.MAX_BYTES + 10))
        with self.assertRaises(fp.ProfileError) as raised:
            fp.read(self.environ)
        self.assertIn("larger than 256 KiB", str(raised.exception))
        self.assertIn("left as it is", str(raised.exception))
        for data in (b"\xff\xfe\x00\x01binary", b"[Groups/0]\nName=Default\x00\n"):
            self.file.write_bytes(data)
            with self.assertRaises(fp.ProfileError) as raised:
                fp.read(self.environ)
            self.assertIn("is not text", str(raised.exception))
        self.file.unlink()
        self.file.mkdir()
        with self.assertRaises(fp.ProfileError):
            fp.read(self.environ)
        with self.assertRaises(fp.ProfileError):
            fp.write(self.environ, fp.parse(WRITTEN))
        self.file.rmdir()
        # A link: what it points to is read (reading follows it as fcitx5 does), and nothing is written
        # through it.
        target = self.home / "elsewhere"
        target.write_text(WRITTEN, encoding="utf-8")
        self.file.symlink_to(target)
        self.assertEqual(fp.read(self.environ).methods(), ["keyboard-us", "m17n_hi_itrans"])
        with self.assertRaises(fp.ProfileError) as raised:
            fp.write(self.environ, fp.with_methods(fp.read(self.environ), ["keyboard-us"]))
        self.assertIn("symbolic link", str(raised.exception))
        self.assertEqual(target.read_text(encoding="utf-8"), WRITTEN, "the file behind the link is as it was")
        self.assertTrue(self.file.is_symlink())
        # A link in place of the folder: the same.
        self.file.unlink()
        self.file.parent.rmdir()
        other = self.home / "other-folder"
        other.mkdir()
        self.file.parent.symlink_to(other)
        with self.assertRaises(fp.ProfileError) as raised:
            fp.write(self.environ, fp.parse(WRITTEN))
        self.assertIn("symbolic link", str(raised.exception))
        self.assertEqual(list(other.iterdir()), [])

    def test_the_key_that_switches_is_read_from_fcitx5s_own_settings(self):
        self.assertEqual(fp.trigger_keys(self.environ), ["Ctrl+Space"], "fcitx5's default")
        settings = self.file.with_name("config")
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text("[Hotkey]\nEnumerateWithTriggerKeys=True\n\n[Hotkey/TriggerKeys]\n0=Control+space\n"
                            "1=Zenkaku_Hankaku\n2=Hangul\n\n[Hotkey/AltTriggerKeys]\n0=Shift_L\n", encoding="utf-8")
        self.assertEqual(fp.trigger_keys(self.environ), ["Ctrl+Space"], "the Japanese and Korean keys are left out")
        settings.write_text("[Hotkey/TriggerKeys]\n0=Control+Shift+space\n1=Super+grave\n", encoding="utf-8")
        self.assertEqual(fp.trigger_keys(self.environ), ["Ctrl+Shift+Space", "Super+`"])
        settings.write_text("[Hotkey/TriggerKeys]\n0=Hangul\n", encoding="utf-8")
        self.assertEqual(fp.trigger_keys(self.environ), ["Hangul"], "the only key there is, is shown")
        settings.write_bytes(b"\xff\xff")
        self.assertEqual(fp.trigger_keys(self.environ), ["Ctrl+Space"], "a file that cannot be read: the default")
        self.assertEqual(fp.key_label("Control+Alt+Shift+u"), "Ctrl+Alt+Shift+U")

    def test_names(self):
        self.assertEqual(fp.keyboard_name("us"), "keyboard-us")
        self.assertEqual(fp.keyboard_name("in", "eng"), "keyboard-in-eng")
        self.assertEqual(fp.keyboard_name("de; rm -rf", "x y"), "keyboard-us", "never anything but a layout's name")
        self.assertTrue(fp.is_keyboard("keyboard-fr-bepo") and not fp.is_keyboard("m17n_fr_azerty"))
        self.assertEqual(fp.language_names("hi"), ("हिन्दी", "Hindi"))
        self.assertEqual(fp.language_names("zh_CN"), ("中文", "Chinese"))
        self.assertEqual(fp.language_names("xx"), ("xx", "xx"))
        self.assertEqual(fp.language_heading("ta"), "தமிழ் · Tamil")
        self.assertEqual(fp.language_heading("en"), "English")
        self.assertEqual(fp.language_heading("*"), "Several languages")
        self.assertEqual(fp.unquote('"a \\"b\\" \\\\ c"'), 'a "b" \\ c')
        self.assertEqual(fp.unquote("plain"), "plain")


class InstalledTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.m17n = self.root / "m17n"
        self.engines = self.root / "inputmethod"
        self.m17n.mkdir()
        self.engines.mkdir()
        self.rules = self.root / "default"
        # fcitx5-m17n's rules: some tables off, one of them on again for one language.
        self.rules.write_text("# Default\nhi:*:2\nks:*:2\nhi:inscript:1\nzh:pinyin:100:Pinyin Symbol\n"
                              "# Disabled with -1\nzh:py:-1:Pinyin\n*:kbd:-1:Keyboard\nja:anthy:-1:Anthy\nbroken\n"
                              "x:y:notanumber\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def names(self) -> list[str]:
        return [engine.name for engine in fp.installed(str(self.m17n), str(self.rules), str(self.engines))]

    def test_the_tables_fcitx5_offers_are_listed_by_language(self):
        (self.m17n / "hi-itrans.mim").write_text(HI_ITRANS, encoding="utf-8")
        (self.m17n / "ta-tamil99.mim").write_text(table("ta", "tamil99", version=' (version "1.6.0")'))
        (self.m17n / "zh-py.mim").write_text(table("zh", "py"))                          # turned off by the rules
        (self.m17n / "zh-pinyin.mim").write_text(table("zh", "pinyin"))
        (self.m17n / "ks-kbd.mim").write_text(table("ks", "kbd"))                        # on: the specific rule wins
        (self.m17n / "fr-kbd.mim").write_text(table("fr", "kbd"))                        # off: the general rule
        (self.m17n / "en-ispell.mim").write_text(table("en", "ispell", "(module (libmimx-ispell init fini))"))
        (self.m17n / "zh-py-b5.mim").write_text(table("zh", "py-b5", "(variable (candidates-charset nil big5))"))
        (self.m17n / "vi-han.mim").write_text(table("vi", "han", "(variable (candidates-charset nil utf-8))"))
        (self.m17n / "zh-util.mim").write_text(table("t", "nil"))                        # a helper, not a method
        (self.m17n / "unicode.mim").write_text(table("t", "unicode"))
        (self.m17n / "global.mim").write_text("(variable (candidates-group-size 10))\n")  # no input method in it
        (self.m17n / "notes.txt").write_text(table("xx", "notatable"))
        (self.m17n / "bad.mim").write_bytes(b"\xff\xfe(input-method \x00")
        self.assertEqual(self.names(), ["m17n_zh_pinyin", "m17n_hi_itrans", "m17n_ks_kbd", "m17n_ta_tamil99",
                                        "m17n_vi_han", "m17n_t_unicode"],
                         "by the language's English name; what is for no one language comes last")
        engines = {engine.name: engine for engine in fp.installed(str(self.m17n), str(self.rules), str(self.engines))}
        hindi = engines["m17n_hi_itrans"]
        self.assertEqual((hindi.label, hindi.language), ("ITRANS (by sound)", "hi"))
        self.assertEqual(hindi.description, "Hindi input method by ITRANS and Harvard-Kyoto transliteration systems.")
        self.assertEqual(engines["m17n_t_unicode"].language, "*")
        self.assertEqual(engines["m17n_ta_tamil99"].label, "Tamil 99")
        # Found by the language in either name, by the table and by fcitx5's own name.
        for words, found in ((["hindi"], True), (["हिन्दी"], True), (["itrans"], True), (["m17n_hi"], True),
                             (["sound", "hindi"], True), (["tamil"], False), ([], True)):
            self.assertEqual(hindi.matches(words), found, words)

    def test_engines_of_other_packages_are_listed_when_they_are_installed(self):
        self.assertEqual(self.names(), [], "nothing installed: nothing to add")
        (self.engines / "pinyin.conf").write_text("[InputMethod]\nName=Pinyin\nName[zh_CN]=拼音\nIcon=fcitx-pinyin\n"
                                                  "Label=拼\nLangCode=zh_CN\nAddon=pinyin\nConfigurable=True\n")
        (self.engines / "mozc.conf").write_text("[InputMethod]\nName=Mozc\nLangCode=ja\nAddon=mozc\n")
        (self.engines / "hangul.conf").write_text("[InputMethod]\nName=Hangul\nLangCode=ko\nAddon=hangul\n")
        (self.engines / "keyboard-us.conf").write_text("[InputMethod]\nName=Keyboard\n")   # layouts are not offered
        (self.engines / "bad name.conf").write_text("[InputMethod]\nName=Bad\n")
        (self.engines / "odd.conf").write_text("no sections\n")
        engines = fp.installed(str(self.m17n), str(self.rules), str(self.engines))
        self.assertEqual([(engine.name, engine.label, engine.language) for engine in engines],
                         [("pinyin", "Pinyin", "zh"), ("mozc", "Mozc", "ja"), ("hangul", "Hangul", "ko"),
                          ("odd", "odd", "*")])
        self.assertEqual(fp.describe("pinyin", engines).label, "Pinyin")
        self.assertEqual(fp.describe("keyboard-de", engines).label, "Keyboard")
        missing = fp.describe("anthy\x1b[31m", engines)
        self.assertEqual((missing.label, missing.installed), ("anthy[31m", False))

    def test_folders_that_are_not_there_give_an_empty_list(self):
        self.assertEqual(fp.installed("/nonexistent/m17n", "/nonexistent/default", "/nonexistent/inputmethod"), [])

    @unittest.skipUnless(os.path.isdir(fp.M17N_DIR) and os.path.isfile(fp.M17N_RULES),
                         "m17n's tables and fcitx5-m17n are not installed")
    def test_the_tables_installed_here(self):
        engines = {engine.name: engine for engine in fp.installed()}
        self.assertIn("m17n_hi_itrans", engines)
        self.assertEqual(fp.language_heading(engines["m17n_hi_itrans"].language), "हिन्दी · Hindi")
        for off in ("m17n_zh_py", "m17n_ja_anthy", "m17n_ko_romaja", "m17n_t_nil", "m17n_en_ispell"):
            self.assertNotIn(off, engines, "fcitx5 does not offer it")
        unnamed = sorted({e.language for e in engines.values() if e.language != "*" and e.language not in fp.LANGUAGES})
        self.assertEqual(unnamed, [], "every language of the installed tables has its names")


class CommandTest(unittest.TestCase):
    def test_the_list_is_handed_over_without_starting_fcitx5(self):
        command = commands.fcitx5_argv("Default", "us", [("keyboard-us", ""), ("m17n_hi_itrans", "")])
        self.assertEqual(command, ["/usr/bin/busctl", "--user", "--auto-start=no", "--timeout=5", "--", "call",
                                   "org.fcitx.Fcitx5", "/controller", "org.fcitx.Fcitx.Controller1",
                                   "SetInputMethodGroupInfo", "ssa(ss)", "Default", "us", "2", "keyboard-us", "",
                                   "m17n_hi_itrans", ""])
        commands._check(command)
        self.assertIn("--auto-start=no", command, "the call must not start fcitx5 through D-Bus activation")
        for bad in (("", "us", [("keyboard-us", "")]), ("D\n", "us", [("keyboard-us", "")]),
                    ("D", "us;x", [("keyboard-us", "")]), ("D", "us", []), ("D", "us", [("--help", "")]),
                    ("D", "us", [("a b", "")]), ("D", "us", [("keyboard-us", "u s")]), ("D", "us", [("keyboard-us",)]),
                    ("D", "us", [("x", "")] * 33), ("D", "us", [(1, "")]), (None, "us", [("x", "")])):
            with self.assertRaises(ValueError, msg=bad):
                commands.fcitx5_argv(*bad)
        # The runner checks the command again: no other call on the session bus, no other method, no other
        # service, never with auto-start.
        for changed in (command[:9] + ["Exit"], command[:9] + ["SetConfig"] + command[10:],
                        [w for w in command if w != "--auto-start=no"], command + ["extra"],
                        command[:6] + ["org.freedesktop.systemd1"] + command[7:],
                        ["/usr/bin/busctl", "--user", "call", "org.fcitx.Fcitx5", "/controller",
                         "org.fcitx.Fcitx.Controller1", "Exit"],
                        ["/usr/bin/busctl", "--user", "tree"], command[:13] + ["1", "--help", ""]):
            with self.assertRaises(ValueError, msg=changed):
                commands._check(changed)


if __name__ == "__main__":
    unittest.main()
