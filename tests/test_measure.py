"""The measurement of search by meaning: what it asks, what it keeps, and that it touches nothing."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from types import SimpleNamespace
import unittest
from unittest import mock

from PIL import Image

from loci import measure
from loci.app import Application
from loci.query import parse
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
        (root / "Green forest notes.txt").write_text("Remember to call Annabel on Monday.")  # called after a thing, and not about it
        (root / "Secret/Secret puppy.txt").write_text("He barks too.")
        (root / "Aardappelen.md").write_text("De aardappelen zijn vandaag geoogst.")  # a word that is also the name
        (root / "Saved dog article.html").write_text("<html><body><p>The dog wags and barks at the postman.</p></body></html>")
        (root / "Longword.txt").write_text("Kept as it came: " + "x" * 250 + ".")
        (root / "Fire.txt").write_text("Call the bank about the loan.")  # its name is what it fits, for the model that read it so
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
        self.assertEqual(sorted(words for words, _ in documents), ["Green forest notes", "Our puppy"])
        self.assertEqual([measure.words_of(name) for name in ("[2026] 07-10", "🌍 2024 - Sea & sun", "IMG_1", "'til grandma's house")], ["", "Sea & sun", "", "'til grandma's house"])

    def test_it_counts_and_compares_and_tells_no_names(self):
        kept = self.installation.base / "result.json"
        said = self.run_it("--keep", str(kept))
        result = json.loads(kept.read_text())
        self.assertEqual((result["photos"]["questions"], result["from_closed_folders"], result["model"]), (3, 0, "fake-1"))
        self.assertGreater(result["photos"]["height_right"], 1)
        self.assertGreaterEqual(result["photos"]["first_five"], .6)
        self.assertEqual((result["nothing"]["questions"], result["nothing"]["skipped"]), (len(measure.NOTHING), 0))
        self.assertTrue(0 <= result["nothing"]["with_a_text"] <= 1)
        for part in (result["photos"]["seen"], result["documents"]["seen"], result["words_inside"]):
            self.assertTrue({"questions", "mrr", "ndcg10", "rcap5", "rcap12", "leading_right"} <= set(part))
            self.assertTrue(all(0 <= value <= 1 for key, value in part.items() if key != "questions"))
        # This search has no tails of its own (meaning.py of 873ef99): measure says nothing about them, rather than a guess.
        self.assertFalse({"picture_tail", "text_tail", "word_bonus"} & set(result))
        said += self.run_it("--compare", str(kept))
        self.assertIn("was", said)
        self.assertNotIn("for a question about anything", said)
        for name in ("forest", "fire", "Phone", "puppy", "IMG", "Annabel", "Remember", "Monday"):
            self.assertNotIn(name, said + kept.read_text())

    def test_a_name_is_no_answer(self):
        """The model read each text with the name of its file; asked for that name, it would find the file by the name. So
        the files asked about are read again without it, on the copy. And a folder found by its name is no photo."""
        result = json.loads(self.run_and_keep())
        self.assertEqual(result["documents"]["first"], .5)  # "Our puppy" is about a dog; "Green forest notes" are not about a forest
        self.assertEqual(result["documents"]["seen"]["mrr"], .5)
        # "Phone" says nothing about red photos: a text comes first, then the photos (.5); its folder, first on the screen,
        # counted as right before. "Green forest" and "Red fire" find their photos first (1 each). "Fire.txt" is read again
        # without its name (two questions' files and it: three pieces): with its name it fits "Red fire" and leads.
        self.assertEqual((result["photos"]["seen"]["mrr"], result["photos"]["seen"]["rcap5"]), (.833, 1))
        self.assertEqual(result["documents"]["reread"], 3)
        self.assertEqual(result["photos"]["seen"]["questions"], 3)

    def test_what_is_shown_for_a_question_about_nothing(self):
        with mock.patch.object(measure, "NOTHING", [("dog barks", "zebra"), ("puppy wags", "okapi")]):
            nothing = json.loads(self.run_and_keep())["nothing"]
        self.assertEqual((nothing["questions"], nothing["with_a_text"], nothing["texts_long"], nothing["present"]), (2, 1, 0, 0))
        self.assertGreaterEqual(nothing["texts_most"], 1)

    def test_a_question_about_nothing_is_not_asked_when_the_archive_has_it(self):
        """Round 4: 'trombone' or 'curling' may be just what the owner keeps notes about; then what meaning shows may be
        right, and was counted as wrong. A question whose subject words stand anywhere in the archive is left out."""
        with mock.patch.object(measure, "NOTHING", [("dog barks", "zebra"), ("puppy wags", "postman"), ("a frog by the pond", "okapi wombat Annabel")]):
            nothing = json.loads(self.run_and_keep())["nothing"]
        self.assertEqual((nothing["questions"], nothing["present"]), (1, 2))  # "postman" is in a saved page, "Annabel" in notes

    def test_names_are_matched_by_whole_words_and_photos_have_a_budget_of_their_own(self):
        """Round 4: "the" of "Letter to the council" was found inside "Other", "Thesis" and "Netherlands", and their pieces
        took the budget, so the short letter was "too long to read again"; and what the documents had used was gone for
        the photos' questions, which were then dropped without a word."""
        root = self.installation.root
        (root / "Letter to the council.txt").write_text("Please mend the lamp in our street.")
        # "the" as a whole word in three more names: four in all, more than COMMON here, so it singles out none of them
        for name in ("Other things", "Thesis draft", "Netherlands trip", "In the garden", "By the sea", "Over the hill"):
            (root / f"{name}.txt").write_text("\n\n".join(f"Part {number}: " + "a quiet day with tea and a book. " * 33 for number in range(4)))
        self.installation.finished_index("lamp", 1)
        self.meaning.state = "building"
        wait_until_done(self.meaning)
        with mock.patch.object(measure, "REREAD", 3), mock.patch.object(measure, "REREAD_PHOTOS", 1), mock.patch.object(measure, "COMMON", 3):
            result = json.loads(self.run_and_keep())
        documents = result["documents"]
        self.assertEqual((documents["asked"], documents["questions"], documents["not_read_again"], documents["crowded"]), (9, 3, 6, 0))
        self.assertEqual((result["photos"]["seen"]["questions"], result["photos"]["seen"]["crowded"]), (3, 0))

    def test_a_chat_takes_no_place_among_documents_by_meaning(self):
        """A chat about the question is another kind on the screen; by meaning alone it took the first place before the
        right document, and it kept its name in its numbers. (It still sets the bar of what is shown, as on the screen.)"""
        (self.installation.root / "WhatsApp puppy chat.txt").write_text("".join(f"14-12-2026 15:2{minute} - Noor: our puppy wags and barks\n" for minute in range(5)))
        self.installation.finished_index("Noor", 1)
        self.meaning.state = "building"
        wait_until_done(self.meaning)
        result = json.loads(self.run_and_keep())
        self.assertEqual((result["documents"]["questions"], result["documents"]["first"]), (2, .5))
        self.assertEqual(result["documents"]["reread"], 4)  # and its name, which holds "puppy", is read away too

    def test_a_text_that_opens_with_its_name_is_read_without_it(self):
        """A title above the text ("# Red rose garden") is the name again: read without it by meaning, and as seen (where
        the words of the title are found) the question is skipped."""
        (self.installation.root / "Red rose garden.md").write_text("# Red rose garden\n\nCall the bank about the loan.")
        self.installation.finished_index("loan", 2)
        self.meaning.state = "building"
        wait_until_done(self.meaning)
        result = json.loads(self.run_and_keep())["documents"]
        self.assertEqual(result["opened_with_name"], 1)
        self.assertEqual((result["questions"], result["first"]), (3, round(1 / 3, 3)))  # read with its title it fitted "red rose" and came first
        self.assertEqual((result["seen"]["questions"], result["seen"]["skipped"]), (2, 1))

    def test_a_document_is_not_chosen_first_for_its_name(self):
        """Application._leading puts a document first when it is called as asked; asked by the name of an album, a document
        of the same name would then decide what comes first. As seen, no name is known."""
        rows = [{"root": "r", "path": "Albums/IMG_1.jpg", "sort": "photos", "score": 5.0, "lead": 5.0, "by": "meaning", "entry": 1},
                {"root": "r", "path": "Red fire drill.txt", "sort": "documents", "score": 3.0, "lead": 3.0, "by": "meaning", "entry": 2}]
        index = SimpleNamespace(parsed=parse, _match=None)
        application = SimpleNamespace(finder=SimpleNamespace(ranked=lambda *_, **__: rows), index=index, _leading=Application._leading,
                                      reading=SimpleNamespace(level=lambda *_: "all"))
        asked = [("Red fire", {1})]
        seen, _ = measure._seen(application, [], frozenset(), "photos", asked, lambda row, right: row["entry"] in right, without_names=True)
        self.assertEqual((seen["leading_right"], seen["mrr"]), (1, 1))
        typed, _ = measure._seen(application, [], frozenset(), "photos", asked, lambda row, right: row["entry"] in right, without_names=False)
        self.assertEqual(typed["leading_right"], 0)  # as it would be with the name known

    def test_a_rare_word_inside_a_file(self):
        """Found by its letters for sure; what is measured is where it stands, among photos and texts that fit somewhat."""
        inside = json.loads(self.run_and_keep())["words_inside"]
        self.assertGreaterEqual(inside["questions"], 1)
        self.assertEqual((inside["mrr"], inside["leading_right"]), (1, 1))

    def test_the_kind_first_is_one_that_is_there(self):
        """Documents found by their words only, and no photo: documents lead the screen, whatever _leading would choose
        between two kinds. And photos do not lead a result without any photo."""
        notes = [{"root": "test", "path": "Notes/a.txt", "sort": "documents", "by": "words", "entry": 1}]
        pictures = [{"root": "test", "path": "Downloads/b.png", "sort": "images", "by": "meaning", "entry": 2}]
        folder = [{"root": "test", "path": "Notes", "sort": "folders", "by": "words", "entry": 3}]  # always first on the screen
        application = SimpleNamespace(index=SimpleNamespace(parsed=parse), reading=SimpleNamespace(level=lambda *_: "all"))
        right = lambda row, right: row["entry"] in right  # noqa: E731
        for rows, sort, chosen, first in ((notes, "documents", "photos", 1), (notes, "photos", "photos", 0),
                                          ([*notes, *pictures], "photos", "photos", 0), ([*notes, *pictures], "documents", "photos", 1), (pictures, "photos", "photos", 0),
                                          ([*folder, *notes], "documents", "photos", 1)):
            with self.subTest(sorts=[row["sort"] for row in rows], sort=sort):
                application.finder = SimpleNamespace(ranked=lambda *_, rows=rows, **__: rows)
                application._leading = lambda *_, chosen=chosen: chosen
                result, _ = measure._seen(application, [], frozenset(), sort, [("words", {1})], right, without_names=False)
                self.assertEqual(result["leading_right"], first)

    def test_files_the_model_has_not_read_yet_are_said(self):
        """The copy reads nothing: what the model has not read yet is left out of every number, and that has to show."""
        kept = self.installation.base / "result.json"
        self.assertEqual(json.loads(self.run_and_keep())["unread"], 0)
        with mock.patch.object(self.meaning, "_round", lambda active: False):  # the model is still busy elsewhere
            (self.installation.root / "Later.txt").write_text("Written after the model was done.")
            Image.new("RGB", (80, 60), (20, 160, 30)).save(self.installation.root / "IMG_later.png")  # a picture is read too
            self.installation.finished_index("written", 1)
            self.installation.finished_index("IMG_later", 1)
            said = self.run_it("--keep", str(kept))
        self.assertEqual(json.loads(kept.read_text())["unread"], 2)
        self.assertIn("NOT READ YET by the model: 2 files", said)

    def test_a_rare_word_stands_in_no_name(self):
        """A word in the name and in the text of its file would be found by the name, and measure nothing."""
        application = self.installation.application
        places = [(scope, scope.folder) for scope in application.desk(application.accounts.owner()).scopes]
        found = measure.rare_words(application, places)
        self.assertGreaterEqual(len(found), 2)
        self.assertNotIn("aardappelen", [word for word, _ in found])
        self.assertIn("vandaag", [word for word, _ in found])

    def test_a_common_word_costs_no_search_and_few_words_are_tried(self):
        application = self.installation.application
        places = [(scope, scope.folder) for scope in application.desk(application.accounts.owner()).scopes]
        searched = mock.Mock(side_effect=application.index.search)
        with mock.patch.object(application.index, "search", searched), mock.patch.object(measure, "CANDIDATES", 2):
            measure.rare_words(application, places)
        self.assertLessEqual(searched.call_count, 2 * 2)

    def test_only_documents_are_asked_about(self):
        """A saved web page is another kind on the screen (and left out by default): as a right answer it could only be
        missed."""
        _, documents = measure.questions(self.installation.application.index.reader)
        self.assertNotIn("Saved dog article", [words for words, _ in documents])
        self.assertTrue(self.installation.application.index.reader.execute(
            "SELECT 1 FROM pieces JOIN entries ON entries.id=pieces.entry WHERE entries.name='Saved dog article.html'").fetchone())

    def test_a_model_that_gives_nothing_usable_when_reading_again_gives_no_numbers(self):
        """An answer of zeros has no direction: it cannot be kept, and the question it belongs to would keep its name."""
        kept = self.installation.base / "result.json"
        real = measure.Asked.vectors

        def zeros(asked, kind, items, *more, **named):
            made = real(asked, kind, items, *more, **named)
            return [[0.0] * len(vector) for vector in made] if kind == "text" else made

        with mock.patch.object(measure.Asked, "vectors", zeros), redirect_stderr(io.StringIO()) as told, self.assertRaises(SystemExit):
            self.run_it("--keep", str(kept))
        self.assertIn("did not answer", told.getvalue())
        self.assertFalse(kept.exists())

    def test_a_sort_without_questions_is_said_and_not_a_crash(self):
        everything = measure.questions
        with mock.patch.object(measure, "questions", lambda reader: (everything(reader)[0], [])):
            said = self.run_it()
        self.assertIn("documents: no questions", said)
        self.assertIn("photos: 3 questions", said)

    def test_it_says_when_the_model_does_not_answer(self):
        kept = self.installation.base / "result.json"
        for broken in ("down", "another"):
            with self.subTest(broken):
                self.model.broken, self.model.name = broken == "down", "fake-2" if broken == "another" else "fake-1"
                with redirect_stderr(io.StringIO()) as told, self.assertRaises(SystemExit):
                    self.run_it("--keep", str(kept))
                self.assertIn("model", told.getvalue())
                self.assertFalse(kept.exists())

    def test_a_model_that_stops_answering_halfway_gives_no_numbers(self):
        kept = self.installation.base / "result.json"
        real = measure.Asked.vectors

        def failing(asked, kind, items, *more, **named):
            if kind == "question" and asked.asked > 3:
                self.model.broken = True
            return real(asked, kind, items, *more, **named)

        with mock.patch.object(measure.Asked, "vectors", failing), redirect_stderr(io.StringIO()) as told, self.assertRaises(SystemExit):
            self.run_it("--keep", str(kept))
        self.assertIn("did not answer", told.getvalue())
        self.assertFalse(kept.exists())

    def test_a_model_swapped_halfway_gives_no_numbers(self):
        """Checked at the start only, the numbers mixed two models without a word."""
        kept = self.installation.base / "result.json"
        real = measure.Asked.vectors

        def swapping(asked, kind, items, *more, **named):
            if kind == "question" and asked.asked > 3:
                self.model.name = "fake-2"
            return real(asked, kind, items, *more, **named)

        with mock.patch.object(measure.Asked, "vectors", swapping), redirect_stderr(io.StringIO()) as told, self.assertRaises(SystemExit):
            self.run_it("--keep", str(kept))
        self.assertIn("another model", told.getvalue())
        self.assertFalse(kept.exists())

    def test_the_kinds_someone_switched_off_are_left_out(self):
        self.installation.application.store.update_settings(self.installation.application.accounts.owner().id, {"find_documents": False})
        result = json.loads(self.run_and_keep())
        self.assertEqual(result["words_inside"]["mrr"], 0)  # the browser would not show documents

    def run_and_keep(self):
        kept = self.installation.base / "result.json"
        self.run_it("--keep", str(kept))
        return kept.read_text()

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


class StrangeNamesTests(unittest.TestCase):
    """The owner's archive has names of one to hundreds of characters, in every script, with every sign. No name may end
    the measurement: what one name makes impossible to ask is skipped and counted, and the rest is measured."""

    def setUp(self):
        self.model = FakeModel()
        self.addCleanup(self.model.close)
        self.installation = Installation(models=[{"id": "fake", "label": "Trial", "address": self.model.address}])
        self.addCleanup(self.installation.close)
        root = self.installation.root
        long = " ".join(["forest"] * 30) + " green"  # a name of more than 200 characters, of words
        names = ["Day One", "Bob Ann Kim", long, "\"quoted\" dog's \"puppy", "-dog OR puppy NEAR", "AND NOT", "日本語の 犬 ノート", "Ümlaut Straße grass",
                 "🌲🌲 green 🌲 forest", "a b c d e", "puppy*", "x" * 3 + " " + "wags" * 50, "red^fire (rose)", "النار الحمراء", "Ελληνικά δάσος"]
        for number, name in enumerate(names):
            (root / f"{name[:240]}.txt").write_text(f"Note {number}: the dog wags.")
        for folder in ("Fun Day", long[:240], "🔥 red fire 🔥", "火 red"):
            (root / folder).mkdir()
            for number in range(6):
                Image.new("RGB", (80, 60), (190 + number, 20, 20)).save(root / folder / f"IMG_20260714_12000{number}.png")
        self.installation.finished_index("wags", len(names))
        meaning = self.installation.application.meaning
        meaning.switch_on("fake")
        wait_until_done(meaning)

    def test_no_name_ends_the_measurement(self):
        kept = self.installation.base / "result.json"
        with redirect_stdout(io.StringIO()) as said:
            measure.main(["--config", str(self.installation.config_path), "--keep", str(kept)])
        result = json.loads(kept.read_text())
        self.assertGreaterEqual(result["too_long"], 2)  # the long document and the long album
        # "Day One" and "Bob Ann Kim" are asked: words of three letters are looked for inside files too (index.search).
        self.assertEqual(result["documents"]["questions"] + result["documents"]["skipped"], result["documents"]["asked"])
        self.assertGreaterEqual(result["documents"]["seen"]["questions"], 9)
        self.assertEqual(result["photos"]["questions"], 2)  # "Fun Day" and "red fire"; "火 red" says too little
        self.assertIn("not asked", said.getvalue())
        self.assertEqual(measure._inside("Day One"), "Day One")  # three letters are not too short to look for inside a file

    def test_a_question_longer_than_the_search_box_takes_is_skipped(self):
        application = self.installation.application
        places = [(scope, scope.folder) for scope in application.desk(application.accounts.owner()).scopes]
        asked = [("forest " * 30, {1}), ("dog wags", {2})]
        seen, _ = measure._seen(application, places, frozenset(), "documents", asked, lambda row, right: row["entry"] in right, without_names=True)
        self.assertEqual((seen["questions"], seen["skipped"]), (1, 1))

    def test_one_question_that_breaks_the_search_is_skipped(self):
        application = self.installation.application
        places = [(scope, scope.folder) for scope in application.desk(application.accounts.owner()).scopes]
        real = application.finder.ranked

        def fragile(words, **named):
            if "dog" in words:
                raise RuntimeError("a search that cannot take this name")
            return real(words, **named)

        asked = [("dog wags", {1}), ("green forest", {2})]
        with mock.patch.object(application.finder, "ranked", fragile):
            seen, _ = measure._seen(application, places, frozenset(), "documents", asked, lambda row, right: row["entry"] in right, without_names=False)
        self.assertEqual((seen["questions"], seen["skipped"]), (1, 1))


class OpeningTests(unittest.TestCase):
    def test_a_title_that_repeats_the_name_is_the_name(self):
        self.assertEqual(measure._opening("# Green forest notes Remember", "Green forest notes"), len("# Green forest notes"))
        self.assertEqual(measure._opening("2024-03-01 Notulen teamoverleg: wij", "2024-03 Notulen teamoverleg"), len("2024-03-01 Notulen teamoverleg"))
        self.assertEqual(measure._opening("Remember Green forest notes", "Green forest notes"), 0)
        self.assertEqual(measure._opening("GRÖSSE straße x", "Grösse Strasse"), len("GRÖSSE straße"))  # alike for the index, so alike here
        self.assertEqual(measure._opening("Größe Straße x", "grösse straße"), len("Größe Straße"))
        self.assertEqual(measure._opening("anything", "2024"), 0)


if __name__ == "__main__":
    unittest.main()
