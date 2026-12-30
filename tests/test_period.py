"""A year in a question is a time, and still also just text."""

from __future__ import annotations

import os
import time
import unittest

from PIL import Image

from loci.meaning import wait_until_done
from loci.query import Period, parse
from helpers import Installation
from model_world import FakeModel


class ParsingTests(unittest.TestCase):
    def test_what_is_a_time(self):
        for text, period, plain in (
            ("beach 2026", Period(2026), ["beach"]), ("2026 beach", Period(2026), ["beach"]),
            ("birthday June 2024", Period(2024, 6), ["birthday"]), ("beach june 2024", Period(2024, 6), ["beach"]),
            ("birthday juni 2024", Period(2024, 6), ["birthday"]),  # a Dutch month name: user-language input Loci accepts
            ("2024", None, ["2024"]), ("June 2024", None, ["June", "2024"]), ("route 2080", None, ["route", "2080"]),
            ("2023 or 2024", None, ["2023", "or", "2024"]), ("beach 20260", None, ["beach", "20260"]), ('"beach 2026"', None, ["beach 2026"]),
        ):
            with self.subTest(text=text):
                query = parse(text)
                self.assertEqual((query.period, query.plain), (period, plain))
                self.assertEqual(query.words, [word.strip('"') for word in ([text] if text.startswith('"') else text.split())])


class PeriodTests(unittest.TestCase):
    def setUp(self):
        model = FakeModel()
        self.addCleanup(model.close)
        self.installation = Installation(models=[{"id": "fake", "label": "Trial model", "address": model.address}])
        self.addCleanup(self.installation.close)
        root, now = self.installation.root, time.time()
        for place, (path, moment) in enumerate((("2024/[2024] 06-14/a.jpg", now), ("2025/[2025] 06-14/b.jpg", now), ("loose/garden c.jpg", now), ("loose/garden d.jpg", now))):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            notes = Image.Exif()
            if "garden" in path:  # the camera's own note
                notes[0x0132] = "2024:06:20 10:00:00" if path.endswith("c.jpg") else "2021:01:02 10:00:00"
            Image.new("RGB", (80 + place, 60), (20, 160, 30)).save(root / path, exif=notes)
            os.utime(root / path, (moment, moment))
        (root / "green plan.md").write_text("What we wanted in 2024: a green roof.")
        self.installation.finished_index("jpg", 4)
        self.installation.json("POST", "/api/v1/meaning", {"action": "on", "id": "fake"})
        wait_until_done(self.installation.application.meaning)

    def find(self, text):
        return [entry["path"] for entry in self.installation.json("GET", f"/api/v1/search?q={text}")[1]["entries"]]

    def test_the_time_goes_first_and_the_text_is_not_lost(self):
        found = self.find("green 2024")
        self.assertIn("green plan.md", found)  # the year only stands in the text
        leading = lambda text: self.installation.json("GET", f"/api/v1/search?q={text}")[1]["first"]  # noqa: E731
        self.assertEqual((leading("green 2024"), leading("green plan")), ("photos", "documents"))
        self.assertIn("2024/[2024] 06-14/a.jpg", found[:2])  # the other green ones are copies of this one
        self.assertNotIn("2025/[2025] 06-14/b.jpg", found[:2])
        # Without a day in the address, the camera tells; the moment of the file itself is only that of the last copy.
        self.assertEqual(self.find("garden 2024")[0], "loose/garden c.jpg")
        self.assertEqual(self.find("garden June 2024")[0], "loose/garden c.jpg")
        self.assertNotIn("loose/garden d.jpg", self.find("garden May 2024"))

    def test_a_storage_place_gets_another_name(self):
        status, answer = self.installation.json("POST", "/api/v1/name", {"root": "test", "name": " My  house "})
        self.assertEqual((status, answer["label"]), (200, "My house"))
        self.assertEqual(self.installation.json("GET", "/api/v1/bootstrap")[1]["roots"][0]["label"], "My house")
        self.assertTrue(self.installation.root.is_dir())
        self.assertEqual(self.installation.json("POST", "/api/v1/name", {"root": "test", "name": "x" * 61})[0], 400)
        self.assertEqual(self.installation.json("POST", "/api/v1/name", {"root": "test", "name": ""})[1]["label"], "Test files")


if __name__ == "__main__":
    unittest.main()
