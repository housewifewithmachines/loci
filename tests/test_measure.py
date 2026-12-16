"""The measurement of search by meaning: what it asks, what it keeps, and that it touches nothing."""

from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
import unittest

from PIL import Image

from loci import measure
from loci.meaning import wait_until_done
from helpers import Installation
from model_world import FakeModel


class MeasureTests(unittest.TestCase):
    def setUp(self):
        self.model = FakeModel()
        self.addCleanup(self.model.close)
        self.installation = Installation(exclude=["Secret"], models=[{"id": "fake", "label": "Trial", "address": self.model.address}])
        self.addCleanup(self.installation.close)
        root = self.installation.root
        for folder, colour in (("2026 07 - Green forest", (20, 160, 30)), ("Red fire", (190, 20, 20)), ("Phone", (190, 20, 25))):
            (root / folder).mkdir()
            for number in range(6):
                Image.new("RGB", (80, 60), (colour[0] + number, colour[1], colour[2] + 10 * number)).save(root / folder / f"IMG_20260714_12000{number}.png")
        (root / "Our puppy.txt").write_text("He wags and barks.")
        (root / "Secret/Secret puppy.txt").write_text("He barks too.")
        self.installation.finished_index("wags", 1)
        self.meaning = self.installation.application.meaning
        self.meaning.switch_on("fake")
        wait_until_done(self.meaning)

    def run_it(self, *more):
        with redirect_stdout(io.StringIO()) as said:
            measure.main(["--config", str(self.installation.config_path), *more])
        return said.getvalue()

    def test_the_names_of_folders_are_the_questions(self):
        photos, documents = measure.questions(self.installation.application.index.reader)
        self.assertEqual(sorted(words for words, _ in photos), ["Green forest", "Phone", "Red fire"])
        self.assertEqual([words for words, _ in documents], ["Our puppy"])
        self.assertEqual([measure.words_of(name) for name in ("[2026] 07-10", "🌍 2024 - Sea & sun", "IMG_1", "'til grandma's house")], ["", "Sea & sun", "", "'til grandma's house"])

    def test_it_counts_and_compares_and_tells_no_names(self):
        kept = self.installation.base / "result.json"
        said = self.run_it("--keep", str(kept))
        result = json.loads(kept.read_text())
        self.assertEqual((result["photos"]["questions"], result["documents"]["first"], result["from_closed_folders"]), (3, 1, 0))
        self.assertGreaterEqual(result["photos"]["first_five"], .6)
        said += self.run_it("--compare", str(kept))
        self.assertIn("was", said)
        for name in ("forest", "fire", "Phone", "puppy", "IMG"):
            self.assertNotIn(name, said + kept.read_text())

    def test_it_leaves_everything_as_it_was(self):
        database = self.installation.data / "search.db"
        count = lambda: self.installation.application.index.reader.execute("SELECT count(*), max(id) FROM pieces").fetchone()[:]
        before = count(), sorted(path.name for path in self.installation.data.iterdir())
        self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "Our puppy.txt"}]})
        (self.installation.root / "Our puppy.txt").write_text("Back after a long absence.")
        self.installation.finished_index("absence", 1)
        self.meaning.state = "building"
        wait_until_done(self.meaning)
        files = lambda: sorted((str(path), path.stat().st_mtime_ns) for path in self.installation.root.rglob("*"))
        before, earlier = (count(), before[1]), files()
        self.run_it()
        self.assertEqual(files(), earlier)
        self.assertTrue(database.exists())
        self.assertEqual((count(), sorted(path.name for path in self.installation.data.iterdir())), before)


if __name__ == "__main__":
    unittest.main()
