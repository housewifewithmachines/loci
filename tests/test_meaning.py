"""Search by meaning: what is found, what never goes to a model, and that off is off."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest

import numpy
from PIL import Image

from loci.config import load_config
from loci.meaning import PIECE, pieces, wait_until_done
from loci.models import ModelService, Unavailable, from_config
from helpers import Installation
from model_world import FakeModel


API = "/api/v1"


class MeaningTests(unittest.TestCase):
    def setUp(self):
        self.model = FakeModel()
        self.addCleanup(self.model.close)
        self.installation = Installation(exclude=["Secret"], models=[{"id": "fake", "label": "Trial model", "address": self.model.address}, {"id": "other", "label": "Text", "protocol": "openai", "address": self.model.address, "model": "m"}])
        self.addCleanup(self.installation.close)
        self.root = self.installation.root
        (self.root / "Noor").mkdir()
        (self.root / "animal.txt").write_text("Our puppy wags all day.")
        (self.root / "garden.md").write_text("# Plan\n\nDig first, then the frog comes by itself.")
        (self.root / "Noor/money.txt").write_text("The invoice is twenty euro.")
        (self.root / "Secret/puppy.txt").write_text("The secret puppy barks.")
        Image.new("RGB", (80, 60), (20, 160, 30)).save(self.root / "IMG_1.jpg")
        Image.new("RGB", (80, 60), (190, 20, 20)).save(self.root / "IMG_2.jpg")
        self.meaning = self.installation.application.meaning
        self.installation.finished_index("puppy", 1)

    def ask(self, method, path, body=None, **more):
        return self.installation.json(method, f"{API}/{path}", body, **more)

    def on(self, model="fake"):
        status, state = self.ask("POST", "meaning", {"action": "on", "id": model})
        self.assertEqual(status, 200)
        wait_until_done(self.meaning)
        return state

    def find(self, text, **more):
        return [(entry["path"], entry["by"]) for entry in self.ask("GET", f"search?q={text}", **more)[1]["entries"]]

    def test_it_finds_other_words_and_pictures_and_says_why(self):
        self.assertEqual(self.find("dog barks"), [])
        self.on()
        self.assertEqual(self.find("dog barks"), [("animal.txt", "meaning")])
        self.assertEqual(self.find("waterlily pond"), [("garden.md", "meaning")])
        self.assertEqual(self.find("green forest"), [("IMG_1.jpg", "meaning")])
        self.assertEqual(self.find("frog")[0], ("garden.md", "words"))
        found = self.ask("GET", "search?q=dog barks")[1]["entries"][0]
        self.assertEqual((found["sure"], found["snippet"]), (True, [["Our puppy wags all day.", False]]))
        self.assertEqual(self.find("astronomy in the winter"), [])

    def test_nothing_is_sent_before_it_is_on_nor_after_it_is_off(self):
        self.find("dog barks")
        self.assertEqual(self.model.asked, [])
        self.on()
        self.ask("POST", "meaning", {"action": "off"})
        self.model.asked.clear()
        (self.root / "new.txt").write_text("Another puppy.")
        self.installation.finished_index("new", 1)
        self.assertEqual(self.find("dog barks"), [])
        time.sleep(.2)
        self.assertEqual(self.model.asked, [])

    def test_what_is_excluded_never_goes_to_the_model(self):
        self.on()
        self.assertNotIn("secret", json.dumps(self.model.asked).lower())
        pictures = [item for kind, items in self.model.asked if kind == "image" for item in items]
        self.assertEqual(len(pictures), 2)
        self.assertNotIn(b"Exif", base64.b64decode(pictures[0]))

    def test_off_can_also_throw_away_what_was_made(self):
        self.on()
        state = self.ask("POST", "meaning", {"action": "off"})[1]
        self.assertGreater(state["pieces"], 0)
        state = self.ask("POST", "meaning", {"action": "off", "delete": True})[1]
        self.assertEqual((state["active"], state["pieces"], state["done"]), (None, 0, 0))
        self.assertEqual(self.ask("GET", "index")[1]["model"], None)

    def many(self, count=60):
        """Photos with a day, one a little less green than the other."""
        (self.root / "Albums").mkdir()
        self.model.shades = True
        for number in range(count):
            Image.new("RGB", (8, 8), (number * 2, 200, number)).save(self.root / f"Albums/IMG_20260714_1200{number:02}.png")
        self.installation.finished_index("img", count + 2)
        self.on()

    def walk(self, **more):
        found, start = [], 0
        while start is not None:
            status, page = self.installation.json("POST", f"{API}/ask/search", {"q": "green forest", "kind": "photos", "limit": 7, "offset": start, **more})
            self.assertEqual(status, 200)
            found += [entry["path"] for entry in page["entries"]]
            start = page["next"]
        return found, page

    def test_everything_that_was_found_can_be_walked_through_in_order(self):
        """The owner, 14 December: not cut off at 400, but on and on, the best first."""
        self.many()
        found, page = self.walk()
        self.assertEqual((len(found), len(set(found))), (page["counts"]["photos"],) * 2)
        self.assertGreater(len(found), 7)
        self.assertEqual(found, sorted(found))  # the greenest first, without a jump from page to page
        self.assertTrue(page["further"])
        further, page = self.walk(further=True)
        self.assertEqual((further[:len(found)], page["further"]), (found, False))
        self.assertGreater(len(further), len(found))

    def test_a_small_folder_is_not_searched_for_in_the_order_of_everything(self):
        """One photo that fits far less well than sixty others, but it is the only one of its folder."""
        self.many()
        (self.root / "Small").mkdir()
        Image.new("RGB", (8, 8), (119, 200, 60)).save(self.root / "Small/IMG_20260715_120000.png")
        (self.root / "Small 2").mkdir()
        Image.new("RGB", (8, 8), (0, 200, 60)).save(self.root / "Small 2/IMG_20260716_120000.png")
        self.installation.finished_index("img", 64)
        self.meaning.state = "building"
        wait_until_done(self.meaning)
        asked = []
        reader = self.installation.application.index.reader
        reader.set_trace_callback(asked.append)
        page = self.installation.json("POST", f"{API}/ask/search", {"q": "green forest", "root": "test", "path": "Small"})[1]
        reader.set_trace_callback(None)
        self.assertEqual([entry["path"] for entry in page["entries"]], ["Small/IMG_20260715_120000.png"])
        looked_up = [question for question in asked if "pieces.passage" in question]
        self.assertTrue(looked_up)
        self.assertLess(max(question.split("pieces.id IN (")[1].split(")")[0].count(",") for question in looked_up), 3)
        (plan,) = [question for question in asked if question.startswith("SELECT pieces.id FROM entries")]
        self.assertIn("SEARCH pieces USING", " ".join(row["detail"] for row in reader.execute("EXPLAIN QUERY PLAN " + plan)))

    def test_the_first_look_has_some_of_every_kind_and_counts_all(self):
        self.many()
        (self.root / "green forest.txt").write_text("grass")
        self.installation.finished_index("grass", 1)
        page = self.installation.json("POST", f"{API}/ask/search", {"q": "green forest", "overview": True})[1]
        shown = [entry["sort"] for entry in page["entries"]]
        self.assertEqual((shown.count("photos"), shown.count("documents"), page["next"]), (12, 1, None))
        self.assertGreater(page["counts"]["photos"], 12)
        self.assertNotIn("entry", page["entries"][0])

    def test_walking_on_does_not_ask_the_model_again_and_forgets_after_a_choice(self):
        self.many(20)
        self.walk()
        self.model.asked.clear()
        self.installation.json("POST", f"{API}/ask/search", {"q": "green forest", "kind": "photos", "offset": 7})
        self.assertEqual(self.model.asked, [])
        self.installation.application.rankings.forget()
        self.installation.json("POST", f"{API}/ask/search", {"q": "green forest", "kind": "photos", "offset": 7})
        self.assertNotEqual(self.model.asked, [])

    def test_a_file_that_changes_or_goes(self):
        self.on()
        (self.root / "animal.txt").write_text("Now it is about the pond with a waterlily.")
        (self.root / "garden.md").unlink()
        self.installation.finished_index("waterlily", 1)
        self.meaning.state = "building"
        wait_until_done(self.meaning)
        self.assertEqual(self.find("dog barks"), [])
        self.assertEqual(self.find("frog dig"), [("animal.txt", "meaning")])

    def test_another_model_begins_again(self):
        self.on()
        self.on("other")
        self.assertEqual(self.find("dog barks"), [("animal.txt", "meaning")])
        self.assertEqual(self.find("green forest"), [])  # this one reads no pictures
        self.on()

    def state(self, expected):
        """Waits until the reader is in this state, and stays there for a moment."""
        self.meaning.wake.set()
        end = time.monotonic() + 5
        while self.meaning.state != expected and time.monotonic() < end:
            time.sleep(.02)
        self.assertEqual((self.meaning.state, self.meaning.thread.is_alive()), (expected, True))

    def new_file(self, name, text, word):
        (self.root / name).write_text(text)
        self.installation.finished_index(word, 1)

    def test_a_model_that_changed_gets_nothing_until_the_owner_says_so(self):
        """Whoever answers at this address now is not the one the owner chose."""
        self.on()
        self.model.name = "fake-2"
        self.model.asked.clear()
        kept = self.ask("GET", "meaning")[1]["pieces"]
        self.new_file("new.txt", "A rose by the fire.", "rose")
        self.state("changed")
        self.assertEqual(self.find("dog barks"), [])  # its numbers cannot be compared with the old ones
        self.assertNotIn("rose", json.dumps(self.model.asked))
        self.assertEqual(self.ask("GET", "meaning")[1]["pieces"], kept)
        self.model.name = "fake-1"  # the old one is back: nothing was lost
        self.state("ready")
        self.assertEqual(self.find("dog barks"), [("animal.txt", "meaning")])
        self.model.name = "fake-2"
        self.on()
        self.assertEqual((self.meaning.active["name"], self.find("dog barks")), ("fake-2", [("animal.txt", "meaning")]))

    def test_an_answer_that_is_not_right_breaks_nothing(self):
        """The reader goes on when the model is well again, and nothing strange was kept."""
        for name, twist in (("too short", lambda made: [vector and vector[:-1] for vector in made]), ("too long", lambda made: [vector and [*vector, 1.0] for vector in made]),
                            ("words", lambda made: [["a"] * len(vector) for vector in made]), ("not a number", lambda made: [[float("nan")] * len(vector) for vector in made]), ("nested", lambda made: [[[1.0]] * len(vector) for vector in made])):
            with self.subTest(name):
                self.model.twist = None
                self.on()
                self.state("ready")
                before = self.ask("GET", "meaning")[1]["pieces"]
                self.model.twist = twist
                self.new_file("new.txt", f"A rose by the fire, {name}.", "rose")
                self.state("unavailable")
                self.assertEqual(self.find("frog"), [("garden.md", "words")])
                self.assertLessEqual(self.ask("GET", "meaning")[1]["pieces"], before)
                self.model.twist = None
                self.state("ready")
                self.assertIn(("new.txt", "meaning"), self.find("blaze red"))

    def test_numbers_of_another_length_in_the_index_do_not_spoil_the_rest(self):
        self.on()
        index = self.installation.application.index
        with index.lock:
            index.writer.execute("INSERT INTO pieces(entry, passage, vector) SELECT entry, 'x', x'01020304' FROM pieces LIMIT 1")
        self.assertEqual(self.find("dog barks"), [("animal.txt", "meaning")])

    def test_an_error_nobody_thought_of_does_not_end_the_reader(self):
        self.on()
        usual = self.meaning._text
        self.meaning._text = lambda *_: 1 / 0
        self.new_file("new.txt", "A rose by the fire.", "rose")
        self.state("unavailable")
        self.meaning._text = usual
        self.state("ready")

    def test_a_model_that_fails_leaves_search_by_words(self):
        self.model.broken = True
        self.assertEqual(self.ask("POST", "meaning", {"action": "on", "id": "fake"})[1]["error"], "model_unavailable")
        self.assertIsNone(self.meaning.active)
        self.model.broken = False
        self.on()
        self.model.broken = True
        self.assertEqual(self.find("frog"), [("garden.md", "words")])
        self.assertFalse(self.ask("GET", "meaning")[1]["services"][0]["reachable"])

    def test_a_person_finds_only_what_is_theirs(self):
        self.on()
        application = self.installation.application
        identifier = application.accounts.save({"name": "Noor", "scopes": [{"root": "test", "folder": "Noor"}]}, application.fs)
        desk = application.desk(application.accounts.user(identifier))
        places = [(scope, scope.folder) for scope in desk.scopes]
        find = lambda text: [row["path"] for row in application.finder.search(text, places=places, show_hidden=False, limit=50)]
        self.assertEqual((find("dog barks"), find("bill pay")), ([], ["Noor/money.txt"]))
        self.assertEqual(application.finder.search("dog barks", places=[], show_hidden=False, limit=50), [])

    def test_filters_count_for_both(self):
        self.on()
        self.assertEqual(self.find("green forest type:photo"), [("IMG_1.jpg", "meaning")])
        self.assertEqual(self.find("green forest before:2001"), [])

    def test_more_like_this_and_copies_are_one_result(self):
        (self.root / "Albums").mkdir()
        for name in ("Albums/IMG_1.jpg", "IMG_3.jpg"):
            Image.new("RGB", (80, 60), (20, 160, 30)).save(self.root / name)
        self.installation.finished_index("img", 4)
        self.on()
        found = self.ask("GET", "search?q=green forest")[1]["entries"]
        self.assertEqual([entry["copies"] for entry in found], [3])
        alike = lambda path: self.installation.json("POST", f"{API}/ask/alike", {"root": "test", "path": path})
        self.assertEqual([entry["path"] for entry in alike("animal.txt")[1]["entries"]].count("animal.txt"), 0)
        self.assertNotIn("IMG_3.jpg", [entry["path"] for entry in alike("IMG_1.jpg")[1]["entries"]])
        (self.root / "loose.txt").write_text("new")
        self.assertEqual(alike("loose.txt")[1]["error"], "not_known")

    def test_a_folder_that_is_closed_while_the_model_reads(self):
        os.utime(self.root / "Noor/money.txt", (1, 1))  # the newest goes first, so this one is last in the list
        self.installation.finished_index("invoice", 1)
        application, usual = self.installation.application, self.meaning._text

        def text(service, row, active):
            if application.reading.level("test", "Noor") != "none":
                application.reading.choose("test", "Noor", "none")
                application.index.forget_closed("test", "Noor")
            return usual(service, row, active)

        self.meaning._text = text
        self.on()
        sent = json.dumps(self.model.asked)
        self.assertIn("puppy", sent)
        self.assertNotIn("twenty euro", sent)  # its text; "invoice" itself is also one of the everyday questions

    def test_code_is_found_by_words_and_saved_pages_come_last(self):
        (self.root / "app.js").write_text("// puppy wags")
        (self.root / "page.html").write_text("<p>A saved puppy.</p>")
        os.utime(self.root / "animal.txt", (1, 1))
        self.installation.finished_index("puppy", 3)
        order, usual = [], self.meaning._text
        self.meaning._text = lambda service, row, active: order.append(row["path"]) or usual(service, row, active)
        self.on()
        self.assertNotIn("app.js", order)
        self.assertEqual(order[-1], "page.html")
        self.assertIn(("app.js", "words"), self.find("puppy"))

    def test_looking_up_results_does_not_walk_through_all_files(self):
        self.on()
        asked = []
        reader = self.installation.application.index.reader
        reader.set_trace_callback(asked.append)
        self.assertTrue(self.find("dog barks"))
        reader.set_trace_callback(None)
        looked_up = [question for question in asked if "pieces.passage" in question]
        self.assertTrue(looked_up)
        for question in looked_up:
            plan = [row["detail"] for row in reader.execute("EXPLAIN QUERY PLAN " + question) if "pieces" in row["detail"] or "entries" in row["detail"]]
            self.assertIn("SEARCH pieces USING INTEGER PRIMARY KEY", plan[0])

    def restarted(self):
        from loci.app import Application
        self.installation.application = Application(load_config(self.installation.config_path))
        self.meaning = self.installation.application.meaning

    def test_an_index_of_before_is_brought_up_to_date_and_nothing_is_read_again(self):
        self.on()
        database = self.installation.application.index.path

        def known():
            application = self.installation.application
            places = [(scope, scope.folder) for scope in application.desk(application.accounts.owner()).scopes]
            return [row["path"] for row in application.finder.search("dog barks", places=places, show_hidden=False, limit=9)], application.meaning.overview()["pieces"]

        before = known()
        self.assertEqual(before[0], ["animal.txt"])
        self.installation.application.close()
        with sqlite3.connect(database) as old:  # as version 6 kept it: one byte for each number
            for identifier, vector in old.execute("SELECT id, vector FROM pieces").fetchall():
                numbers = numpy.clip(numpy.round(numpy.frombuffer(vector, dtype="<i2").astype(float) * 400 / 32767), -127, 127).astype(numpy.int8)
                old.execute("UPDATE pieces SET vector=? WHERE id=?", (numbers.tobytes(), identifier))
            old.execute("PRAGMA user_version=6")
        old.close()
        self.model.asked.clear()
        self.restarted()
        wait_until_done(self.meaning)
        self.assertEqual(known(), before)
        self.assertEqual([kind for kind, _ in self.model.asked if kind != "question"], [])

    def test_an_older_loci_does_not_throw_a_newer_index_away(self):
        database = self.installation.application.index.path
        self.installation.application.close()
        with sqlite3.connect(database) as newer:
            newer.execute("PRAGMA user_version=99")
        newer.close()
        with self.assertRaises(ValueError):
            self.restarted()
        with sqlite3.connect(database) as newer:
            self.assertGreater(newer.execute("SELECT count(*) FROM entries").fetchone()[0], 0)
            newer.execute("PRAGMA user_version=7")
        newer.close()
        self.restarted()

    def test_it_goes_on_after_a_restart(self):
        self.on()
        from loci.app import Application
        self.model.asked.clear()
        self.installation.application.close()
        self.installation.application = Application(load_config(self.installation.config_path))
        meaning = self.installation.application.meaning
        wait_until_done(meaning)
        self.assertEqual((meaning.active["id"], [kind for kind, _ in self.model.asked if kind != "question"]), ("fake", []))

    def test_the_index_is_in_memory_before_the_first_question(self):
        self.assertIsNone(self.meaning.matrix)  # off: nothing is read and nothing is asked
        self.on()
        from loci.app import Application
        self.installation.application.close()
        self.installation.application = Application(load_config(self.installation.config_path))
        meaning = self.installation.application.meaning
        wait_until_done(meaning)
        self.assertFalse(meaning.cold)
        self.assertGreater(len(meaning.ids), 0)
        meaning.forget_numbers()  # a folder was closed: what was kept goes, and comes back without anyone asking
        deadline = time.monotonic() + 10
        while meaning.cold or meaning.ids is None:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.02)


class PieceTests(unittest.TestCase):
    def test_nothing_is_lost_and_nothing_too_long(self):
        for text in ("", "short", "a " * 5000, "x" * 5000, "\n\n".join(f"Paragraph {number}. " + "word " * (number % 90) for number in range(120))):
            with self.subTest(text=text[:12]):
                parts = pieces("name", text)
                self.assertLessEqual(max(map(len, parts), default=0), PIECE + 2)
                joined = " ".join(parts)
                self.assertEqual([word for word in set(text.split()) if len(word) < 100 and word not in joined], [])


class ServiceTests(unittest.TestCase):
    def test_where_a_model_runs(self):
        for address, where in (("unix:/run/x", "machine"), ("http://127.0.0.1:1", "machine"), ("http://localhost:1", "machine"), ("http://[::1]:1", "machine"), ("http://192.168.1.4:1", "network"), ("http://100.64.0.9:1", "network"),  # made up
                               ("http://box.tail.ts.net:1", "network"), ("https://api.example.com", "external"), ("https://8.8.8.8", "external"), ("https://localhost.example.com", "external")):
            with self.subTest(address=address):
                self.assertEqual(ModelService("x", "X", "loci", address).where, where)

    def test_a_key_goes_along_and_is_read_again_every_time(self):
        model = FakeModel()
        self.addCleanup(model.close)
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder) / "key"
            service = ModelService("x", "X", "openai", model.address, "m", key_file=str(key))
            with self.assertRaises(Unavailable):
                service.vectors("text", ["a"])  # no file, no question
            for value in ("first-one", "second-one"):
                key.write_text(value + "\n")
                service.vectors("text", ["a"])
                self.assertEqual(model.headers[-1].get("Authorization"), f"Bearer {value}")
            key.write_text("two\nlines")
            with self.assertRaises(Unavailable):
                service.vectors("text", ["a"])
        self.assertNotIn("Authorization", ModelService("y", "Y", "loci", model.address)._key())

    def test_a_configuration_that_cannot_be_right(self):
        good = {"id": "a", "label": "A", "address": "http://127.0.0.1:1"}
        self.assertEqual(list(from_config([good])), ["a"])
        for address in ("https://192.168.1.4:1", "http://100.64.0.9:1", "http://box.tail.ts.net:1", "unix:/run/x", "https://api.example.com"):
            self.assertEqual(list(from_config([{**good, "address": address}])), ["a"])
        for wrong in ({}, [good, good], [{**good, "id": "A b"}], [{**good, "label": ""}], [{**good, "protocol": "x"}], [{**good, "protocol": "openai"}], [{**good, "address": "ftp://x"}], [{**good, "address": "http://example.com"}], [{**good, "address": "http://192.168.1.4:1"}], [{**good, "address": "http://box.local:1"}], [{**good, "key_file": "key"}],
                      [{**good, "address": "http://user@127.0.0.1"}], [5]):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                from_config(wrong)


if __name__ == "__main__":
    unittest.main()
