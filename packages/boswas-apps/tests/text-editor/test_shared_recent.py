"""What the Text Editor opens goes on the list of recently used files that applications share, which Start shows
(boswas_fluent.recent): a file opened or saved under a name, not a file under the temporary folder, and nothing
when the person turned recently opened files off."""

import os
import unittest
from unittest import mock

from boswas_fluent import recent, testing
from test_ui import EditorTestCase


class SharedRecentTest(EditorTestCase):
    def setUp(self) -> None:
        super().setUp()
        # The tests' own files are under the temporary folder, whose files are never remembered: here the
        # temporary folder is said to be elsewhere, and the list is a file of this test.
        self.list = self.tmp / "data" / recent.LIST_NAME
        for patch in (mock.patch.object(recent.tempfile, "gettempdir", return_value="/nonexistent/tmp"),
                      mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp / "data")}),
                      mock.patch.object(recent, "enabled", lambda *_args: self.wanted)):
            patch.start()
            self.addCleanup(patch.stop)
        self.wanted = True

    def listed(self) -> list[str]:
        self.assertTrue(testing.wait_until(lambda: not self.context.worker.pending(), 10))
        testing.process(5)
        if not self.list.exists():
            return []
        return [line.split('href="', 1)[1].split('"', 1)[0].rsplit("/", 1)[1]
                for line in self.list.read_text().splitlines() if "<bookmark href=" in line]

    def test_a_file_that_was_opened_is_on_the_shared_list(self):
        self.open(self.file("notes.txt", "one\n"))
        self.assertEqual(self.listed(), ["notes.txt"])
        text = self.list.read_text()
        self.assertIn('<bookmark:application name="Text Editor" exec="&apos;boswas-text-editor %u&apos;"', text)
        self.assertIn('<mime:mime-type type="text/plain"/>', text)
        self.open(self.file("plan.md", "# Plan\n"))
        self.assertEqual(self.listed(), ["notes.txt", "plan.md"])                 # the one opened last is last

    def test_nothing_is_listed_when_the_person_turned_it_off(self):
        self.wanted = False
        self.open(self.file("notes.txt", "one\n"))
        self.assertEqual(self.listed(), [])
        self.assertFalse(self.list.exists())

    def test_a_file_under_the_temporary_folder_is_not_listed(self):
        with mock.patch.object(recent.tempfile, "gettempdir", return_value=str(self.tmp)):
            self.open(self.file("scratch.txt", "one\n"))
            self.assertEqual(self.listed(), [])


if __name__ == "__main__":
    unittest.main()
