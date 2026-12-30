"""What Loci may read: a tree on, a branch off, and what is closed is forgotten at once."""

from __future__ import annotations

import json
import time
import unittest

from loci.meaning import wait_until_done
from helpers import Installation
from model_world import FakeModel


API = "/api/v1"


class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.model = FakeModel()
        self.addCleanup(self.model.close)
        self.installation = Installation(exclude=["Fixed"], models=[{"id": "fake", "label": "P", "address": self.model.address}])
        self.addCleanup(self.installation.close)
        self.root = self.installation.root
        for path in ("Work/Client", "Vault/Open", "Fixed"):
            (self.root / path).mkdir(parents=True, exist_ok=True)
            (self.root / path / "letter.txt").write_text(f"A puppy in {path}.")
        (self.root / "Vault/letter.txt").write_text("A secret puppy.")
        self.index = self.installation.finished_index("puppy", 3)

    def choose(self, path, level):
        status, answer = self.installation.json("POST", f"{API}/reading", {"root": "test", "path": path, "level": level})
        self.assertEqual(status, 200, answer)
        return answer

    def below(self, path=None):
        body = {} if path is None else {"root": "test", "path": path}
        return {item["name"]: item for item in self.installation.json("POST", f"{API}/ask/reading", body)[1]["folders"]}

    def find(self, text):
        return sorted(entry["path"] for entry in self.installation.json("GET", f"{API}/search?q={text}")[1]["entries"])

    def settle(self):
        self.installation.finished_index()
        if self.installation.application.meaning.active:
            self.installation.application.meaning.state = "building"
            wait_until_done(self.installation.application.meaning)

    def test_a_choice_holds_below_until_another(self):
        self.choose("Vault", "none")
        self.assertEqual(self.find("puppy"), ["Work/Client/letter.txt"])  # at once, without a round
        self.choose("Vault/Open", "all")
        self.settle()
        self.assertEqual(self.find("puppy"), ["Vault/Open/letter.txt", "Work/Client/letter.txt"])
        self.assertNotIn("Vault/letter.txt", self.find("letter"))
        self.assertEqual((self.below("")["Vault"]["level"], self.below("")["Vault"]["except"]), ("none", [{"path": "Vault/Open", "level": "all"}]))
        self.assertEqual(self.below()["Test files"]["except"], [{"path": "Vault", "level": "none"}])  # what is open again inside it is no exception here

    def test_the_same_as_above_is_no_choice(self):
        self.choose("Work", "names")
        self.choose("Work/Client", "all")
        self.assertEqual(self.choose("Work/Client", "names")["above"], "names")
        self.choose("Work", "all")
        self.assertEqual(self.below()["Test files"]["except"], [])

    def test_what_looks_private_is_pointed_out_until_it_is_closed(self):
        for path in ("Work/Private/Diary", "Work/private keys", "Diary"):
            (self.root / path).mkdir(parents=True)
        self.settle()
        telling = lambda: self.installation.json("GET", "/api/v1/meaning")[1]["telling"]
        self.assertEqual(sorted(telling()), ["Test files › Diary", "Test files › Vault", "Test files › Work › Private"])
        self.choose("Vault", "none")
        self.choose("Work/Private", "names")
        self.assertEqual(telling(), ["Test files › Diary"])

    def test_what_is_closed_does_not_come_up_in_recent(self):
        recent = lambda: [entry["path"] for entry in self.installation.json("GET", "/api/v1/activity")[1]["entries"]]
        for path in ("Vault/letter.txt", "Work/Client/letter.txt"):
            self.installation.json("POST", "/api/v1/ask/document", {"root": "test", "path": path})
        self.assertEqual(sorted(recent()), ["Vault/letter.txt", "Work/Client/letter.txt"])
        self.choose("Vault", "none")
        self.assertEqual(recent(), ["Work/Client/letter.txt"])

    def test_only_the_names(self):
        self.choose("", "names")
        self.choose("Work", "all")
        self.assertEqual([path for path in self.find("puppy") if not path.startswith("Work/")], [])  # at once; the open folder may be read already
        self.settle()
        self.assertEqual((self.find("puppy"), self.find("letter")), (["Work/Client/letter.txt"], ["Vault/Open/letter.txt", "Vault/letter.txt", "Work/Client/letter.txt"]))
        self.assertNotIn(b"secret", b"".join(file.read_bytes() for file in self.installation.data.glob("search.db*")) if self.compact() else b"")

    def compact(self):
        self.index.writer.execute("VACUUM")
        self.index.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return True

    def test_a_model_gets_only_what_is_chosen_and_forgets_what_is_closed(self):
        (self.root / "Work/copy.txt").write_text("A secret puppy.")
        self.choose("Vault", "none")
        self.settle()
        meaning = self.installation.application.meaning
        meaning.switch_on("fake")
        wait_until_done(meaning)
        asked = json.dumps(self.model.asked)
        self.assertIn("Work/Client", asked)
        self.assertNotIn("secret", asked)  # nor the copy of it that lies elsewhere
        self.choose("Work", "names")
        self.assertEqual(self.index.reader.execute("SELECT count(*) FROM pieces").fetchone()[0], 0)
        self.choose("Vault", "all")
        self.settle()
        self.assertIn("secret", json.dumps(self.model.asked))

    def test_a_choice_goes_along_with_its_folder(self):
        self.choose("Vault", "none")
        self.assertEqual(self.installation.json("POST", f"{API}/rename", {"root": "test", "path": "Vault", "name": "Safe"})[0], 200)
        self.assertEqual(self.below("")["Safe"]["level"], "none")
        self.settle()
        self.assertEqual(self.find("secret"), [])

    def test_what_cannot_be_chosen(self):
        ask = lambda **body: self.installation.json("POST", f"{API}/reading", {"root": "test", **body})
        self.assertEqual(ask(path="Fixed", level="all")[1]["error"], "fixed")
        self.assertEqual((ask(path="Work", level="some")[0], ask(path="Work/Client/letter.txt", level="all")[0], ask(path="../x", level="all")[0]), (400, 400, 400))
        self.assertTrue(self.below("")["Fixed"]["fixed"])

    def test_walking_there_always_works(self):
        self.choose("Vault", "none")
        listing = self.installation.json("GET", f"{API}/list?root=test&path=")[1]["entries"]
        self.assertEqual({entry["name"]: entry["reads"] for entry in listing}, {"Fixed": "none", "Vault": "none", "Work": "all"})
        self.assertEqual(self.installation.request("GET", f"{API}/download?root=test&path=Vault/letter.txt")[2], b"A secret puppy.")

    def test_it_is_kept(self):
        self.choose("Vault", "none")
        reading = self.installation.application.reading
        reading.rules = {"test": {}}
        reading.reload()
        self.assertEqual((reading.level("test", "Vault/Open/x"), reading.level("test", "Work")), ("none", "all"))

    def test_a_large_archive_is_walked_quickly(self):
        for number in range(1500):
            (self.root / f"Many/{number % 40}/{number}").mkdir(parents=True)
        for number in range(60):
            self.installation.application.reading.store.set_reading("test", f"Many/{number % 40}/{number}", "names")
        self.installation.application.reading.reload()
        started = time.perf_counter()
        self.assertGreater(len(list(self.index._walk(self.installation.config.roots["test"]))), 1500)
        self.assertLess(time.perf_counter() - started, 1)


if __name__ == "__main__":
    unittest.main()
