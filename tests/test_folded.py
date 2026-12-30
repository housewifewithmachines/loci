"""A disk that takes `private` and `Private` for the same folder. bin/check-folded makes one; LOCI_FOLDED says where it is."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib.parse import quote

from helpers import Installation
from loci.config import load_config


FOLDED = os.environ.get("LOCI_FOLDED")


@unittest.skipUnless(FOLDED, "needs a disk that does not tell capitals apart")
class FoldedTests(unittest.TestCase):
    def setUp(self):
        place = Path(tempfile.mkdtemp(dir=FOLDED))
        self.addCleanup(shutil.rmtree, place)
        self.root = place
        for name in ("Fianc\u00e9/deep/letter.txt", "Album/photo.txt", "Open/note.txt"):
            (place / name).parent.mkdir(parents=True, exist_ok=True)
            (place / name).write_text("dragon")
        self.assertTrue((place / "ALBUM").exists(), "this disk does tell them apart")
        self.installation = Installation(more_roots={"disk": place})
        self.addCleanup(self.installation.close)

    def status(self, path, kind="document"):
        return self.installation.json("GET", f"/api/v1/{kind}?root=disk&path={quote(path)}")[0]

    def test_only_the_real_name_opens(self):
        for path in ("Open/note.txt", "Fianc\u00e9/deep/letter.txt"):
            self.assertEqual(self.status(path), 200)
        for path in ("open/note.txt", "OPEN/NOTE.TXT", "Open/Note.txt", "fianc\u00e9/deep/letter.txt", "FIANC\u00c9/deep/letter.txt", "Fiance\u0301/deep/letter.txt", "Fianc\u00e9/DEEP/letter.txt"):
            with self.subTest(path=path):
                self.assertEqual(self.status(path), 404)

    def test_a_rule_holds_however_it_was_typed(self):
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][1] |= {"exclude": ["FIANC\u00c9/Deep"], "mirror": ["album"]}
        self.installation.config_path.write_text(json.dumps(told))
        root = load_config(self.installation.config_path).roots["disk"]
        self.assertEqual((root.exclude, root.mirror), (frozenset({"Fianc\u00e9/deep"}), frozenset({"Album"})))

    def test_nothing_changes_by_another_spelling(self):
        for path in ("album/photo.txt", "ALBUM/photo.txt"):
            self.assertEqual(self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "disk", "path": path}]})[0], 404)
        self.assertTrue((self.root / "Album/photo.txt").exists())


if __name__ == "__main__":
    unittest.main()
