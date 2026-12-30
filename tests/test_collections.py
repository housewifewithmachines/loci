"""A collection: a folder to search in with one tap, such as the albums of a photo library."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from loci.config import _collections
from loci.scopes import part, whole
from helpers import Installation


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation(collections={"Immich": "Photos/Albums"})
        self.addCleanup(self.installation.close)
        root = self.installation.root
        (root / "Photos/Albums/Summer").mkdir()
        (root / "Photos/Albums/Summer/beach.txt").write_text("A day at the sea.")
        (root / "Photos/beach too.txt").write_text("Not in an album.")
        (root / "Photos/Albums 2").mkdir()
        (root / "Photos/Albums 2/beach.txt").write_text("A folder that only looks like it.")
        self.installation.finished_index("beach", 3)

    def ask(self, path, body=None):
        return self.installation.json("POST" if body is not None else "GET", f"/api/v1/{path}", body)[1]

    def test_it_is_told_and_searching_stays_in_it(self):
        (collection,) = self.ask("bootstrap")["collections"]
        self.assertEqual(collection, {"label": "Immich", "root": "test", "path": "Photos/Albums"})
        found = self.ask("ask/search", {"q": "beach", "root": collection["root"], "path": collection["path"]})
        self.assertEqual([entry["path"] for entry in found["entries"]], ["Photos/Albums/Summer/beach.txt"])

    def test_it_begins_with_the_words_and_not_with_every_file_of_the_folder(self):
        """With tens of thousands of files in one folder: sixteen seconds the wrong way around, a tenth of a second this way."""
        asked, reader = [], self.installation.application.index.reader
        reader.set_trace_callback(asked.append)
        self.ask("ask/search", {"q": "beach", "root": "test", "path": "Photos/Albums"})
        reader.set_trace_callback(None)
        (question,) = [question for question in asked if "bm25" in question]
        self.assertIn("words", next(row["detail"] for row in reader.execute("EXPLAIN QUERY PLAN " + question)))

    def test_someone_sees_it_only_when_it_is_theirs(self):
        root = self.installation.config.roots["test"]
        scope = lambda folder: part(root, folder, identifier="s1", label="S", writable=True).collections
        self.assertEqual(whole(root).collections, (("Immich", "Photos/Albums"),))
        self.assertEqual((scope("Photos"), scope("Photos/Albums/Summer"), scope("Photos/Alb"), scope("Other")), ((("Immich", "Albums"),), (), (), ()))

    def test_a_folder_that_cannot_be_right_stops_the_start(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a").mkdir()
            self.assertEqual(_collections({"A": "a"}, Path(folder)), (("A", "a"),))
            for wrong in ([], {"A": "b"}, {"A": "../a"}, {"A": "/a"}, {"": "a"}, {"A": 1}, {f"A{number}": "a" for number in range(9)}):
                with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                    _collections(wrong, Path(folder))


if __name__ == "__main__":
    unittest.main()
