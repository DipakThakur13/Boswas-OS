"""The list of recently used files (boswas_fluent.recent): what an application adds to it, the form GLib reads,
what is never added, and that a list of another form, of another owner or behind a link is left as it is."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from unittest import mock

import support  # noqa: F401

from boswas_fluent import recent

BOOKMARK = "{http://www.freedesktop.org/standards/desktop-bookmarks}"
MIME = "{http://www.freedesktop.org/standards/shared-mime-info}"
# What Settings > Privacy & security > Activity history leaves when it clears the list (userfiles.EMPTY_RECENT).
CLEARED = ('<?xml version="1.0" encoding="UTF-8"?>\n<xbel version="1.0"\n'
           '      xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks"\n'
           '      xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info"\n></xbel>\n')
NOW = 1798545600.0          # 2026-12-29 12:00:00 UTC


def glib_entry(uri: str, when: str, program: str = "evince") -> str:
    """One entry exactly as GLib's GBookmarkFile writes it."""
    uri = uri.replace("&", "&amp;")
    return (f'  <bookmark href="{uri}" added="2026-01-01T00:00:00.000000Z" modified="{when}" visited="{when}">\n'
            '    <info>\n      <metadata owner="http://freedesktop.org">\n'
            '        <mime:mime-type type="application/pdf"/>\n        <bookmark:applications>\n'
            f'          <bookmark:application name="Document Viewer" exec="&apos;{program} %u&apos;" '
            f'modified="{when}" count="3"/>\n'
            '        </bookmark:applications>\n      </metadata>\n    </info>\n  </bookmark>\n')


def glib_list(*entries: str) -> str:
    return CLEARED[:-len("</xbel>\n")] + "\n" + "".join(entries) + "</xbel>\n"


class Case(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name) / "home"
        (self.home / "Documents").mkdir(parents=True)
        self.list = self.home / ".local" / "share" / recent.LIST_NAME
        # The tests' files are under the temporary folder, where an application's files are not remembered.
        patch = mock.patch.object(recent.tempfile, "gettempdir", return_value="/nonexistent/tmp")
        patch.start()
        self.addCleanup(patch.stop)

    def file(self, name: str, text: str = "x") -> Path:
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def note(self, path, **more) -> bool:
        options = {"app_name": "Text Editor", "program": "boswas-text-editor", "now": NOW, "list_file": self.list,
                   "wanted": True}
        options.update(more)
        return recent.note(path, **options)

    def entries(self) -> list[dict]:
        """The list as an XML parser reads it: it has to be well formed, with its names declared."""
        root = ElementTree.parse(self.list).getroot()
        self.assertEqual(root.tag, "xbel")
        found = []
        for bookmark in root:
            self.assertEqual(bookmark.tag, "bookmark")
            application = bookmark.find(f"info/metadata/{BOOKMARK}applications/{BOOKMARK}application")
            found.append({"href": bookmark.get("href"), "added": bookmark.get("added"),
                          "visited": bookmark.get("visited"), "modified": bookmark.get("modified"),
                          "mime": bookmark.find(f"info/metadata/{MIME}mime-type").get("type"),
                          "app": application.get("name"), "exec": application.get("exec"),
                          "count": application.get("count")})
        return found


class NoteTest(Case):
    def test_the_first_file_makes_the_list_as_glib_writes_it(self):
        report = self.file("Documents/Annual report 2026.txt")
        self.assertTrue(self.note(report))
        self.assertEqual(stat.S_IMODE(self.list.stat().st_mode), 0o600)
        text = self.list.read_text()
        self.assertTrue(text.startswith(CLEARED[:CLEARED.index("></xbel>") + 1] + "\n  <bookmark href="), text[:400])
        self.assertTrue(text.endswith("  </bookmark>\n</xbel>\n"))
        (entry,) = self.entries()
        self.assertEqual(entry, {
            "href": "file://" + str(report).replace(" ", "%20"), "added": "2026-12-29T12:00:00.000000Z",
            "visited": "2026-12-29T12:00:00.000000Z", "modified": "2026-12-29T12:00:00.000000Z",
            "mime": "text/plain", "app": "Text Editor", "exec": "'boswas-text-editor %u'", "count": "1"})

    def test_names_that_xml_and_addresses_have_to_escape(self):
        odd = self.file("Documents/notes & <ideas> \"today\" 100% naïve's.md")
        self.assertTrue(self.note(odd, app_name="Notes & more"))
        (entry,) = self.entries()
        self.assertEqual(entry["app"], "Notes & more")
        self.assertEqual(entry["href"], recent.file_uri(str(odd)))
        self.assertIn("notes%20&%20%3Cideas%3E%20%22today%22%20100%25%20na%C3%AFve's.md", entry["href"])
        self.assertIn("&amp;%20%3Cideas", self.list.read_text())          # the ampersand is left to XML, as GLib does

    def test_a_file_opened_again_moves_to_the_end_and_keeps_when_it_was_added(self):
        first, second = self.file("Documents/a.txt"), self.file("Documents/b.txt")
        self.assertTrue(self.note(first, now=NOW))
        self.assertTrue(self.note(second, now=NOW + 60))
        self.assertTrue(self.note(first, now=NOW + 120))
        entries = self.entries()
        self.assertEqual([entry["href"].rsplit("/", 1)[1] for entry in entries], ["b.txt", "a.txt"])
        self.assertEqual((entries[1]["added"], entries[1]["visited"], entries[1]["count"]),
                         ("2026-12-29T12:00:00.000000Z", "2026-12-29T12:02:00.000000Z", "2"))

    def test_entries_of_other_programs_stay_byte_for_byte(self):
        mine = self.file("Documents/mine.txt")
        theirs = glib_entry("file:///home/person/Documents/report%20&%20more.pdf", "2026-12-28T09:00:00.000000Z")
        other = glib_entry("file://" + str(mine), "2026-12-01T00:00:00.000000Z")
        self.list.parent.mkdir(parents=True)
        self.list.write_text(glib_list(theirs, other))
        self.assertTrue(self.note(mine))
        text = self.list.read_text()
        self.assertIn(theirs, text)
        self.assertEqual(text.count("<bookmark "), 2)                       # its own earlier entry was taken out
        entries = self.entries()
        self.assertEqual(entries[1]["added"], "2026-01-01T00:00:00.000000Z")
        self.assertEqual(entries[1]["count"], "1")                          # another application's count is not ours

    def test_the_list_settings_cleared_is_written_into(self):
        self.list.parent.mkdir(parents=True)
        self.list.write_text(CLEARED)
        self.assertTrue(self.note(self.file("Documents/a.txt")))
        self.assertEqual(len(self.entries()), 1)

    def test_the_oldest_go_when_the_list_is_full(self):
        self.list.parent.mkdir(parents=True)
        many = [glib_entry(f"file:///home/person/f{n:03}.pdf", f"2026-11-{1 + n % 28:02}T00:00:{n % 60:02}.000000Z")
                for n in range(recent.MAX_ITEMS + 5)]
        self.list.write_text(glib_list(*many))
        self.assertTrue(self.note(self.file("Documents/new.txt")))
        entries = self.entries()
        self.assertEqual(len(entries), recent.MAX_ITEMS)
        self.assertEqual(entries[-1]["href"].rsplit("/", 1)[1], "new.txt")
        kept = {entry["visited"] for entry in entries[:-1]}
        dropped = sorted(f"2026-11-{1 + n % 28:02}T00:00:{n % 60:02}.000000Z" for n in range(recent.MAX_ITEMS + 5))[:6]
        self.assertFalse(kept & set(dropped[:5]))

    def test_the_type_is_the_applications_or_the_names(self):
        self.assertTrue(self.note(self.file("Pictures/beach.jpg"), mime="image/jpeg"))
        self.assertTrue(self.note(self.file("Documents/unknown.zzzz"), now=NOW + 1))
        self.assertTrue(self.note(self.file("Documents/report.pdf"), mime="not a type", now=NOW + 2))
        self.assertEqual([entry["mime"] for entry in self.entries()],
                         ["image/jpeg", "application/octet-stream", "application/pdf"])


class NeverTest(Case):
    def assert_untouched(self, before: bytes | None) -> None:
        if before is None:
            self.assertFalse(self.list.exists())
        else:
            self.assertEqual(self.list.read_bytes(), before)

    def test_what_is_not_a_file_to_find_again(self):
        self.file(".config/app/settings.json")
        self.file("Documents/.hidden.txt")
        self.file(".local/share/Trash/files/old.txt")
        for path in (self.home / "Documents", self.home / ".config/app/settings.json",
                     self.home / "Documents/.hidden.txt", self.home / ".local/share/Trash/files/old.txt",
                     self.home / "Documents/missing.txt", "relative.txt", "", "/dev/null", "/proc/self/status",
                     str(self.home / "Documents/a\nb.txt"), "/" + "a" * 5000):
            self.assertFalse(self.note(path), path)
        self.assert_untouched(None)
        with mock.patch.object(recent.tempfile, "gettempdir", return_value=str(self.home / "scratch")):
            self.assertFalse(self.note(self.file("scratch/work.txt")))
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.home / "run")}):
            self.assertFalse(self.note(self.file("run/boswas/note.txt")))
        self.assert_untouched(None)

    def test_names_of_the_application_that_are_none(self):
        path = self.file("Documents/a.txt")
        for options in ({"app_name": ""}, {"app_name": "a\nb"}, {"app_name": "<b>"}, {"program": ""},
                        {"program": "sh -c x"}, {"program": "/usr/bin/x"}, {"program": "a'b"}):
            self.assertFalse(self.note(path, **options), options)
        self.assert_untouched(None)

    def test_the_person_turned_it_off(self):
        path = self.file("Documents/a.txt")
        self.assertFalse(self.note(path, wanted=False))
        self.assert_untouched(None)
        system, user = self.home / "system.toml", self.home / ".config" / "boswas"
        user.mkdir(parents=True)
        system.write_text("[start]\nrecent_files = true\n")
        self.assertTrue(recent.enabled((system,), user))
        (user / "compositor.toml").write_text("[start]\nrecent_files = false\n")
        self.assertFalse(recent.enabled((system,), user))
        (user / "compositor.toml").write_text('[start]\nrecent_files = "no"\n')      # no switch: what the system says
        self.assertTrue(recent.enabled((system,), user))
        (user / "compositor.toml").write_text("not toml [")
        self.assertTrue(recent.enabled((system,), user))
        self.assertTrue(recent.enabled((self.home / "none.toml",), self.home / "nowhere"))

    def test_a_list_in_another_form_is_left_as_it_is(self):
        path = self.file("Documents/a.txt")
        self.list.parent.mkdir(parents=True)
        entry = glib_entry("file:///home/person/a.pdf", "2026-12-28T09:00:00.000000Z")
        for other in (
                "<xbel version='1.0'><bookmark href='file:///a'/></xbel>\n",                  # no names declared
                glib_list(entry).replace("<xbel", "<!-- mine --><xbel"),
                glib_list(entry).replace("</xbel>", "<!-- end --></xbel>"),
                glib_list(entry).replace("<?xml", '<!DOCTYPE xbel [<!ENTITY a "aaaa">]><?xml'),
                glib_list("  <folder><title>Old</title>\n" + entry + "  </folder>\n"),
                glib_list(entry + "  <title><![CDATA[a < b]]></title>\n"),
                glib_list(entry + "  something else\n"),
                glib_list(entry.replace("    <info>", "    <bookmark href='file:///inner'/>\n    <info>")),
                glib_list(entry) + "<xbel></xbel>\n",
                glib_list(entry)[:-len("</xbel>\n")],                                          # cut off
                "not a list at all\n"):
            self.list.write_text(other)
            self.assertFalse(self.note(path), other[:80])
            self.assert_untouched(other.encode())
        self.list.write_bytes(b"\xff\xfe not utf-8")
        self.assertFalse(self.note(path))
        self.assert_untouched(b"\xff\xfe not utf-8")

    def test_never_through_a_link_and_never_a_list_that_is_too_large(self):
        path = self.file("Documents/a.txt")
        elsewhere = self.file("elsewhere.xbel", CLEARED)
        self.list.parent.mkdir(parents=True)
        self.list.symlink_to(elsewhere)
        self.assertFalse(self.note(path))
        self.assertEqual(elsewhere.read_text(), CLEARED)
        self.assertTrue(self.list.is_symlink())
        self.list.unlink()
        self.list.mkdir()
        self.assertFalse(self.note(path))
        self.list.rmdir()
        with mock.patch.object(recent, "MAX_BYTES", 200):
            self.list.write_text(CLEARED)
            self.assertFalse(self.note(path))                     # the list with the new entry would be too large
            self.assert_untouched(CLEARED.encode())
        self.assertEqual(sorted(item.name for item in self.list.parent.iterdir()), [recent.LIST_NAME],
                         "no temporary file is left behind")

    def test_a_list_that_changes_while_it_is_written_is_read_again(self):
        path = self.file("Documents/a.txt")
        self.list.parent.mkdir(parents=True)
        self.list.write_text(CLEARED)
        theirs = glib_entry("file:///home/person/theirs.pdf", "2026-12-29T11:00:00.000000Z")
        real, calls = recent._unchanged, []

        def another_program_writes(target, state):
            calls.append(state)
            if len(calls) == 1:
                self.list.write_text(glib_list(theirs))
            return real(target, state)

        with mock.patch.object(recent, "_unchanged", another_program_writes):
            self.assertTrue(self.note(path))
        self.assertEqual(len(calls), 2)
        self.assertEqual([entry["href"].rsplit("/", 1)[1] for entry in self.entries()], ["theirs.pdf", "a.txt"])

    def test_a_folder_that_cannot_be_written_is_no_error(self):
        path = self.file("Documents/a.txt")
        if os.geteuid() == 0:
            self.skipTest("root may write everywhere")
        self.list.parent.mkdir(parents=True)
        self.list.parent.chmod(0o500)
        self.addCleanup(self.list.parent.chmod, 0o700)
        self.assertFalse(self.note(path))

    def test_note_never_raises(self):
        with mock.patch.object(recent, "_note", side_effect=RuntimeError("anything")):
            self.assertFalse(recent.note("/home/person/a.txt", app_name="A", program="a"))
            self.assertEqual(recent.note_many(["/home/person/a.txt"], app_name="A", program="a"), 0)


class ManyTest(Case):
    def many(self, paths, **more) -> int:
        options = {"app_name": "Photos", "program": "boswas-photos", "now": NOW, "list_file": self.list,
                   "wanted": True}
        options.update(more)
        return recent.note_many(paths, **options)

    def test_what_a_command_line_named_goes_on_the_list_in_one_writing(self):
        first, second = self.file("Pictures/a.jpg"), self.file("Pictures/b.png")
        named = [str(first), "https://example.org/c.jpg", str(self.home / "Pictures"), str(second), "",
                 str(self.home / "Pictures/missing.jpg"), str(first)]
        with mock.patch.object(recent, "_replace", wraps=recent._replace) as replaced:
            self.assertEqual(self.many(named), 2)
        self.assertEqual(replaced.call_count, 1)
        entries = self.entries()
        self.assertEqual([entry["href"].rsplit("/", 1)[1] for entry in entries], ["b.png", "a.jpg"])
        self.assertEqual([entry["mime"] for entry in entries], ["image/png", "image/jpeg"])
        self.assertLess(entries[0]["visited"], entries[1]["visited"])        # the last one named is the newest
        self.assertEqual(self.many(named), 2)
        self.assertEqual([entry["count"] for entry in self.entries()], ["2", "2"])

    def test_no_more_than_the_limit_and_nothing_without_a_file(self):
        files = [str(self.file(f"Pictures/{n:02}.jpg")) for n in range(15)]
        self.assertEqual(self.many(files), 10)
        self.assertEqual(len(self.entries()), 10)
        self.assertEqual(self.many(files, limit=0), 0)
        self.assertEqual(self.many([]), 0)
        self.assertEqual(self.many(["https://example.org/a.jpg", str(self.home)]), 0)
        self.assertEqual(self.many(None), 0)
        self.assertEqual(self.many(files, wanted=False), 0)
        self.assertEqual(len(self.entries()), 10)

    def test_a_relative_name_is_a_file_of_the_folder_the_program_works_in(self):
        self.file("Pictures/here.jpg")
        before = os.getcwd()
        os.chdir(self.home / "Pictures")
        self.addCleanup(os.chdir, before)
        self.assertEqual(self.many(["here.jpg"]), 1)
        self.assertTrue(self.entries()[0]["href"].endswith("/Pictures/here.jpg"))


class PlaceTest(unittest.TestCase):
    def test_the_list_is_in_the_persons_data_folder(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": "/data/person"}):
            self.assertEqual(recent.list_path(), Path("/data/person/recently-used.xbel"))
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": "relative", "HOME": "/home/person"}):
            self.assertEqual(recent.list_path(), Path("/home/person/.local/share/recently-used.xbel"))


if __name__ == "__main__":
    unittest.main()
