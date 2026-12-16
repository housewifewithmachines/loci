"""Folders that do not exist in Loci, for anyone."""

from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
import unittest
import zipfile

from helpers import Installation
from loci.config import load_config


class SecretTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.archive = self.installation.base / "archive"
        for place in ("Vault/key.txt", "Work/Deep/Keys/pin.txt", "Work/Deep/plan.txt", "Other/keys.txt", "Open/note.txt"):
            (self.archive / place).parent.mkdir(parents=True, exist_ok=True)
            (self.archive / place).write_text("a dragon")
        told = json.loads(self.installation.config_path.read_text())
        told["roots"].append({"id": "archive", "label": "Archive", "path": str(self.archive), "writable": False, "secret": ["vault", "**/KEYS", "Not/There"], "indexed": False})
        self.installation.config_path.write_text(json.dumps(told))
        # Started again with it, as an administrator would.
        self.installation.restart()

    def ask(self, kind, path="", method="GET"):
        return self.installation.json(method, f"/api/v1/{kind}?root=archive&path={path}")

    def test_it_is_not_shown_and_not_opened(self):
        self.assertEqual({entry["name"] for entry in self.ask("list")[1]["entries"]}, {"Open", "Other", "Work"})
        self.assertEqual([entry["name"] for entry in self.ask("list", "Work/Deep")[1]["entries"]], ["plan.txt"])
        self.assertNotIn("Vault", json.dumps(self.ask("folders")[1]))
        for path in ("Vault", "Vault/key.txt", "Work/Deep/Keys", "Work/Deep/Keys/pin.txt"):
            for kind in ("list", "folders", "document", "download", "preview", "thumbnail", "folder.zip", "versions"):
                with self.subTest(path=path, kind=kind):
                    self.assertEqual(self.ask(kind, path)[0], 404)

    def test_it_does_not_come_along_in_a_zip_or_a_copy(self):
        status, _, content = self.installation.request("GET", "/api/v1/folder.zip?root=archive&path=")
        self.assertEqual(status, 200)
        names = zipfile.ZipFile(BytesIO(content)).namelist()
        self.assertTrue(any(name.endswith("plan.txt") for name in names))
        self.assertFalse([name for name in names if "vault" in name.lower() or "/keys/" in name.lower()])
        chosen = self.installation.json("POST", "/api/v1/selection", {"items": [{"root": "archive", "path": "Work"}]})[1]["ticket"]
        names = zipfile.ZipFile(BytesIO(self.installation.request("GET", f"/api/v1/selection.zip?ticket={chosen}")[2])).namelist()
        self.assertFalse([name for name in names if "/keys/" in name.lower()])
        self.assertEqual(self.installation.json("POST", "/api/v1/copy", {"items": [{"root": "archive", "path": "Work"}], "root": "test", "destination": ""})[0], 200)
        copied = sorted(path.relative_to(self.installation.root).as_posix() for path in self.installation.root.rglob("*.txt"))
        self.assertEqual(copied, ["Work/Deep/plan.txt"])

    def test_the_index_does_not_look(self):
        self.installation.root.joinpath("own.txt").write_text("a dragon")
        self.installation.finished_index("dragon", 1)
        self.assertEqual([entry["path"] for entry in self.installation.json("GET", "/api/v1/search?q=dragon")[1]["entries"]], ["own.txt"])
        self.assertEqual(self.installation.json("GET", "/api/v1/search?q=plan")[1]["entries"], [])

    def test_what_cannot_be_a_rule(self):
        for wrong in ("../x", "/etc", "**/a/b", "a*", "", "**/"):
            told = json.loads(self.installation.config_path.read_text())
            told["roots"][1]["secret"] = [wrong]
            path = Path(self.installation.temporary.name) / "other.json"
            path.write_text(json.dumps(told))
            with self.subTest(rule=wrong), self.assertRaises(ValueError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
