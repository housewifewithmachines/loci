"""What sort of thing a file is, and leaving a sort out of a search."""

from __future__ import annotations

import json
import unittest

from chat_world import CLAUDE
from loci.index import VERSION
from helpers import Installation


class KindTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        root = self.installation.root
        (root / "dragons").mkdir()
        (root / "dragons.md").write_text("About dragons.")
        (root / "dragons.html").write_text("<p>dragons</p>")
        (root / "export dragons.json").write_text(json.dumps([CLAUDE]))
        (root / "dragons-settings.json").write_text(json.dumps({"name": "dragons", "mapping": {"a": 1}, "messages": []}))
        (root / "WhatsApp dragons.txt").write_text("".join(f"14-12-2026 15:2{minute} - Noor: dragons are real\n" for minute in range(5)))
        (root / "list dragons.txt").write_text("14-12-2026 dragons: three\n")
        self.installation.finished_index("dragons", 7)

    def find(self, **more):
        answer = self.installation.json("GET", "/api/v1/search?q=dragons" + "".join(f"&{key}={value}" for key, value in more.items()))[1]["entries"]
        return {entry["path"]: entry["sort"] for entry in answer}

    def test_every_file_has_a_sort(self):
        self.assertEqual(self.find(), {
            "dragons": "folders", "dragons.md": "documents", "dragons.html": "web", "export dragons.json": "chats",
            "dragons-settings.json": "web", "WhatsApp dragons.txt": "chats", "list dragons.txt": "documents"})

    def test_a_sort_can_be_left_out(self):
        everything = self.find()
        for kind in set(everything.values()):
            with self.subTest(kind=kind):
                self.assertEqual(self.find(without=kind), {path: sort for path, sort in everything.items() if sort != kind})
        self.assertEqual(set(self.find(without="chats,web,folders").values()), {"documents"})
        self.assertEqual(self.find(without="nonsense'); DROP TABLE entries; --"), everything)

    def test_an_index_of_before_gets_to_know_its_chats_without_reading_again(self):
        index = self.installation.application.index
        with index.lock:
            self.assertEqual(index.writer.execute("PRAGMA user_version").fetchone()[0], VERSION)
            index.writer.execute("DELETE FROM chats")
            before = index.writer.execute("SELECT max(rowid) FROM words").fetchone()[0]
        index._round(index.config.roots["test"])
        self.assertEqual(self.find()["export dragons.json"], "chats")
        with index.lock:
            self.assertEqual(index.writer.execute("SELECT max(rowid) FROM words").fetchone()[0], before)

    def test_the_order_of_the_sidebar_is_kept(self):
        order = {"order": ["test"], "hidden": []}
        self.assertEqual(self.installation.json("PUT", "/api/v1/settings", {"places": order, "find_chats": False})[0], 200)
        settings = self.installation.json("GET", "/api/v1/bootstrap")[1]["settings"]
        self.assertEqual((settings["places"], settings["find_chats"]), (order, False))
        for wrong in ({"order": "test", "hidden": []}, {"order": []}, {"order": [1], "hidden": []}, []):
            self.assertEqual(self.installation.json("PUT", "/api/v1/settings", {"places": wrong})[0], 400)


if __name__ == "__main__":
    unittest.main()
