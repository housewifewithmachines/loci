"""Where Windows reads a name differently, a rule about a folder has to hold all the same."""

from __future__ import annotations

import os
import subprocess
import unittest

from helpers import Installation
from loci.config import load_config
from loci.system import WINDOWS, strange_name


class NameTests(unittest.TestCase):
    def test_names_that_would_be_something_else(self):
        for name in ("a:b", "note.txt:hidden", "CON", "con.txt", "NUL", "nul .txt", "COM1", "lpt9.log", "COM\u00b9", "end.", "end ", "a\\b", "what?", "a*", 'a"b', "a|b", "<a>"):
            with self.subTest(name=name):
                self.assertTrue(strange_name(name, windows=True))
                self.assertFalse(strange_name(name, windows=False))
        for name in ("note.txt", "Console.txt", "com10", "a.b.c", ".hidden", "café – (2).jpg", "nullify.md"):
            self.assertFalse(strange_name(name, windows=True), name)


@unittest.skipUnless(WINDOWS, "only on Windows itself")
class OtherRoadTests(unittest.TestCase):
    """The same folder has many names there. Loci knows one."""

    def setUp(self):
        self.installation = Installation(exclude=["private FOLDER"], mirror=["Album"])
        self.addCleanup(self.installation.close)
        self.root = self.installation.root
        (self.root / "Private Folder").mkdir(exist_ok=True)
        os.rename(self.root / "Private Folder", self.root / "step")
        os.rename(self.root / "step", self.root / "Private Folder")
        for place in ("Private Folder/secret.txt", "Album/photo.txt", "Open/note.txt"):
            (self.root / place).parent.mkdir(exist_ok=True)
            (self.root / place).write_text("dragon")

    def status(self, path, kind="document"):
        return self.installation.json("GET", f"/api/v1/{kind}?root=test&path={path}")[0]

    def test_only_the_real_name_opens(self):
        self.assertEqual(self.status("Open/note.txt"), 200)
        short = subprocess.run(["cmd", "/c", "for %I in (.) do @echo %~sI"], cwd=self.root / "Private Folder", capture_output=True, text=True).stdout.strip().rpartition("\\")[2]
        for path in ("open/note.txt", "OPEN/NOTE.TXT", "Open/note.txt.", "Open/note.txt%20", "Open/note.txt::$DATA", "Open%5Cnote.txt", "Open/..%5CAlbum%5Cphoto.txt", "Open./note.txt", f"{short}/secret.txt"):
            with self.subTest(path=path):
                self.assertIn(self.status(path), {400, 404})

    def test_what_another_program_keeps_cannot_be_changed_by_another_spelling(self):
        for path in ("Album/photo.txt", "album/photo.txt", "ALBUM/photo.txt"):
            with self.subTest(path=path):
                self.assertIn(self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": path}]})[0], {400, 403, 404})
        self.assertTrue((self.root / "Album/photo.txt").exists())

    def test_a_junction_is_not_followed(self):
        outside = self.installation.base / "outside"
        outside.mkdir()
        (outside / "elsewhere.txt").write_text("dragon")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.root / "Door"), str(outside)], check=True, capture_output=True)
        self.assertEqual(self.status("Door/elsewhere.txt"), 409)
        self.assertEqual(self.status("Door", "list"), 409)
        self.assertNotIn("Door", [entry["name"] for entry in self.installation.json("GET", "/api/v1/folders?root=test&path=")[1].get("folders", []) if isinstance(entry, dict)])
        kinds = {entry["name"]: entry["kind"] for entry in self.installation.json("GET", "/api/v1/list?root=test&path=")[1]["entries"]}
        self.assertEqual(kinds["Door"], "link")
        self.assertEqual(self.installation.request("GET", "/api/v1/folder.zip?root=test&path=")[0], 409)
        os.rename(self.root / "Door", self.root / "Open" / "Door")  # deeper in what is copied
        self.assertEqual(self.installation.json("POST", "/api/v1/copy", {"items": [{"root": "test", "path": "Open"}], "root": "test", "destination": "Album"})[0] in {403, 409}, True)
        (self.root / "Elders").mkdir()
        self.assertEqual(self.installation.json("POST", "/api/v1/copy", {"items": [{"root": "test", "path": "Open"}], "root": "test", "destination": "Elders"})[0], 409)
        self.assertEqual(list((self.root / "Elders").iterdir()), [])
        self.assertEqual(self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "Open"}]})[0], 200)
        trashed = self.installation.json("GET", "/api/v1/trash")[1]["entries"][0]["id"]
        self.assertEqual(self.installation.json("POST", "/api/v1/delete-trash", {"id": trashed})[0], 200)
        self.assertTrue((outside / "elsewhere.txt").exists())  # erasing for good takes the link, and not what it points to

    def test_a_rule_holds_however_it_was_typed(self):
        configuration = load_config(self.installation.config_path)  # it says "private FOLDER"
        self.assertEqual(configuration.roots["test"].exclude, frozenset({"Private Folder"}))

    def test_a_copy_of_what_is_closed_stays_closed(self):
        (self.root / "Private Folder/deep").mkdir()
        (self.root / "Private Folder/deep/same.txt").write_text("a closed dragon")
        (self.root / "Open/copy.txt").write_text("a closed dragon")
        self.installation.json("POST", "/api/v1/reading", {"root": "test", "path": "Private Folder", "level": "none"})
        closed = self.installation.application.reading.closed_sizes()
        self.assertIn("same.txt", [os.path.basename(file) for files in closed.values() for file in files])

    def test_a_new_name_that_windows_would_bend(self):
        for name in ("aux.md", "a:b.md", "end..md."):
            self.assertEqual(self.installation.json("POST", "/api/v1/documents", {"root": "test", "path": "", "name": name})[0], 400, name)
        self.assertEqual(self.installation.json("POST", "/api/v1/rename", {"root": "test", "path": "Open/note.txt", "name": "NOTE.txt"})[0], 200)  # only the capitals

    def test_the_folder_of_loci_is_hidden(self):
        self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "Open/note.txt"}]})
        self.assertTrue((self.root / ".loci").stat().st_file_attributes & 2)
        self.assertIn(self.status(".LOCI", "list"), {400, 404})


if __name__ == "__main__":
    unittest.main()
