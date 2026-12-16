"""A folder that another program keeps: everything can be seen and copied, nothing changes, whoever asks and however."""

from __future__ import annotations

import unittest

from loci.store import OWNER
from helpers import Installation


API = "/api/v1"


class MirrorTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation(mirror=["Photos/Immich"])
        self.addCleanup(self.installation.close)
        self.root = self.installation.root
        (self.root / "Photos/Immich/2024").mkdir()
        (self.root / "Photos/Immich/2024/note.md").write_text("# a\n")
        (self.root / "Photos/own.md").write_text("# b\n")

    def ask(self, method, path, body=None):
        return self.installation.json(method, f"{API}/{path}", body)

    def state(self):
        return sorted((str(path), path.read_bytes() if path.is_file() else b"") for path in self.root.rglob("*") if ".loci" not in path.parts)

    def test_every_change_is_refused(self):
        inside, own = {"root": "test", "path": "Photos/Immich/2024/note.md"}, {"root": "test", "path": "Photos/own.md"}
        opened = self.ask("GET", "document?root=test&path=Photos/Immich/2024/note.md")[1]
        self.assertFalse(opened["writable"])
        before = self.state()
        for method, path, body in (
            ("PUT", "document", {**inside, "expected_hash": opened["sha256"], "document": opened["document"]}), ("POST", "rename", {**inside, "name": "x.md"}), ("POST", "trash", {"items": [inside]}),
            ("POST", "move", {"items": [inside], "root": "test", "destination": ""}), ("POST", "move", {"items": [own], "root": "test", "destination": "Photos/Immich"}),
            ("POST", "copy", {"items": [own], "root": "test", "destination": "Photos/Immich/2024"}), ("POST", "folders", {"root": "test", "path": "Photos/Immich", "name": "x"}),
            ("POST", "documents", {"root": "test", "path": "Photos/Immich", "name": "x.md"}), ("POST", "rename", {"root": "test", "path": "Photos/Immich", "name": "x"}),
            ("POST", "trash", {"items": [{"root": "test", "path": "Photos/Immich"}]}), ("POST", "versions/restore", {**inside, "id": "x", "expected_hash": opened["sha256"]}),
            # The folder around it would take it along.
            ("POST", "rename", {"root": "test", "path": "Photos", "name": "x"}), ("POST", "trash", {"items": [{"root": "test", "path": "Photos"}]}),
        ):
            with self.subTest(path=path, body=str(body)[:60]):
                status, answer = self.ask(method, path, body)
                self.assertEqual((status in {403, 409}, answer["error"]), (True, "mirror"))
        self.assertEqual(self.installation.json("POST", f"{API}/upload?root=test&path=Photos/Immich&name=x.txt", b"x")[1]["error"], "mirror")
        self.assertEqual(self.state(), before)

    def test_looking_and_copying_out(self):
        listing = self.ask("GET", "list?root=test&path=Photos")[1]
        self.assertEqual([(entry["name"], entry["writable"]) for entry in listing["entries"]], [("Immich", False), ("own.md", True)])
        self.assertEqual(self.ask("GET", "list?root=test&path=Photos/Immich")[1]["root"]["mirror"], True)
        self.assertFalse(self.ask("GET", "folders?root=test&path=Photos/Immich")[1]["writable"])
        self.assertEqual(self.ask("POST", "copy", {"items": [{"root": "test", "path": "Photos/Immich/2024"}], "root": "test", "destination": ""})[0], 200)
        self.assertEqual(self.ask("POST", "rename", {"root": "test", "path": "2024/note.md", "name": "mine.md"})[0], 200)

    def test_a_scope_in_it_or_around_it_is_bound_too(self):
        accounts, application = self.installation.application.accounts, self.installation.application
        for folder, path in (("Photos/Immich/2024", "note.md"), ("Photos", "Immich/2024/note.md")):
            with self.subTest(folder=folder):
                identifier = accounts.save({"name": folder, "scopes": [{"root": "test", "folder": folder, "writable": True}]}, application.fs)
                desk = application.desk(accounts.user(identifier))
                self.assertFalse(desk.scopes[0].allows(path))
        self.assertTrue(application.desk(accounts.user(OWNER)).scopes[0].allows("Photos/own.md"))


if __name__ == "__main__":
    unittest.main()
