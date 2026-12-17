"""The order of texts found by meaning: the height says which are shown, the fit (less the usual fit) in which order."""

from __future__ import annotations

from types import SimpleNamespace
import unittest

import numpy

from loci.meaning import FAINT, SCALE, SURE, Finder, Meaning, texts_in_order
from loci.errors import AppError
from loci.query import Period, Query, parse


def order(heights, scores, usual, texts=None) -> list[int]:
    heights, scores, usual = (numpy.asarray(values, dtype=numpy.float32) for values in (heights, scores, usual))
    texts = numpy.ones(len(heights), dtype=bool) if texts is None else numpy.asarray(texts)
    return texts_in_order(heights, scores, usual, texts, FAINT, float(heights.max())).tolist()


class TextOrderTests(unittest.TestCase):
    def test_texts_go_by_their_fit_less_the_usual_fit(self):
        """Three texts that the height, the cosine and the fit less the usual fit each put in another order. A text that
        fits every question (a year report) does not come first for fitting this one a little better than the others."""
        heights = [5.0, 3.0, 4.0]  # by height: 0, 2, 1
        scores = [.70, .60, .50]  # by cosine: 0, 1, 2
        usual = [.45, .25, .20]  # less the usual: .25, .35, .30
        self.assertEqual(order(heights, scores, usual), [1, 2, 0])

    def test_the_height_still_says_which_are_shown(self):
        """A text that fits much better than usual, but in a piece that fits every question about as well (a low height),
        is not shown: the bar is the height (FAINT), as before."""
        self.assertEqual(order([5.0, FAINT - .1], [.60, .90], [.40, .10]), [0])
        self.assertEqual(order([FAINT + .5, FAINT - .1], [.60, .90], [.40, .10]), [0])  # also where half the best is lower

    def test_a_text_six_tenths_as_high_as_the_best_text_is_shown(self):
        """NEAR_BEST .6: .7 left out right texts; .6 keeps them without the long lists of .5."""
        self.assertEqual(order([6.0, 3.7, 3.5], [.6, .5, .45], [.2, .2, .2]), [0, 1])

    def test_only_texts_are_given(self):
        """Pictures have an order of their own; the best of them still sets the bar, as before."""
        self.assertEqual(order([10.0, 6.0, 4.0], [.9, .6, .5], [.1, .2, .2], texts=[False, True, True]), [1])

    def test_no_texts_no_bar(self):
        self.assertEqual(order([10.0], [.9], [.1], texts=[False]), [])


class SearchTests(unittest.TestCase):
    def test_search_by_meaning_gives_the_texts_in_that_order(self):
        """Meaning.search itself: three texts, one question; what it hands on is the order of the fit less the usual fit."""
        found = [[0.70, 0.714], [0.60, 0.80], [0.50, 0.866]]
        meaning = Meaning.__new__(Meaning)
        meaning.active, meaning.state = {"id": "m", "name": "model", "size": 2}, "ready"
        meaning.services = {"m": SimpleNamespace(vectors=lambda *_, **__: [[1.0, 0.0]])}
        meaning._anchors = lambda *_: numpy.zeros((1, 2), dtype=numpy.float32)
        usual = numpy.array([[.45, .05], [.25, .1167], [.20, .075]], dtype=numpy.float32)  # heights about 3.9, 3.0, 4.0
        matrix = numpy.round(numpy.asarray(found) * SCALE).astype("<i2")
        meaning._numbers = lambda _: (numpy.array([11, 12, 13]), matrix, usual, numpy.zeros(3, dtype=bool))
        meaning._within = lambda *_: None
        meaning._best = lambda ids, matrix, heights, order, *_, **__: [int(ids[place]) for place in order]
        self.assertEqual(meaning.search("money owed", Query(), [("scope", "")], False), [[], [], [12, 13, 11]])

    def test_an_article_does_not_turn_one_word_into_a_sentence(self):
        """The same rule as measure: words under three letters do not make one word a multi-word question, so 'de brief'
        uses FAINT_WORD (3.0) and not FAINT (2.4)."""
        for words, shown in (("de brief", []), ("mooie brief", [11])):
            with self.subTest(words=words):
                meaning = Meaning.__new__(Meaning)
                meaning.active, meaning.state = {"id": "m", "name": "model", "size": 2}, "ready"
                meaning.services = {"m": SimpleNamespace(vectors=lambda *_, **__: [[1.0, 0.0]])}
                meaning._anchors = lambda *_: numpy.zeros((1, 2), dtype=numpy.float32)
                ordinary = numpy.array([[0.0, .05]], dtype=numpy.float32)
                matrix = numpy.round(numpy.asarray([[.14, 0.0]], dtype=numpy.float32) * SCALE).astype("<i2")
                meaning._numbers = lambda _: (numpy.array([11]), matrix, ordinary, numpy.zeros(1, dtype=bool))
                meaning._within = lambda *_: None
                meaning._best = lambda ids, matrix, heights, order, *_, **__: [int(ids[place]) for place in order]
                self.assertEqual(meaning.search(words, Query(), [("scope", "")], False), [[], [], shown])

    def test_photos_and_texts_each_have_their_own_spread_floor(self):
        """A floor per kind, as live: on a photo-heavy archive a shared floor lowers the text floor and lets documents
        overtake photos (photos first .664 -> .639 on the real archive)."""
        meaning = Meaning.__new__(Meaning)
        meaning.active, meaning.state = {"id": "m", "name": "model", "size": 2}, "ready"
        meaning.services = {"m": SimpleNamespace(vectors=lambda *_, **__: [[1.0, 0.0]])}
        meaning._anchors = lambda *_: numpy.zeros((1, 2), dtype=numpy.float32)
        ordinary = numpy.array([[0.0, .01], [0.0, .01], [0.0, .10], [0.0, .10]], dtype=numpy.float32)
        matrix = numpy.round(numpy.asarray([[.5, 0.0]] * 4, dtype=numpy.float32) * SCALE).astype("<i2")
        meaning._numbers = lambda _: (numpy.array([11, 12, 13, 14]), matrix, ordinary, numpy.array([True, True, False, False]))
        meaning._within = lambda *_: None
        seen = []
        meaning._best = lambda ids, matrix, heights, *_, **__: seen.append(heights.copy()) or []
        self.assertEqual(meaning.search("money owed", Query(), [("scope", "")], False), [[], [], []])
        heights = seen[-1]
        self.assertAlmostEqual(float(heights[0]), .5 / .01, delta=.01)  # per kind: not .5 / (.85 * shared median .055)
        self.assertAlmostEqual(float(heights[2]), .5 / .10, delta=.01)


class WithinTests(unittest.TestCase):
    """The bar must be set only by pieces the question can return: its places, visible files, kinds and filters."""

    class FakeIndex:
        def __init__(self, rows):
            self.config = SimpleNamespace(roots={"r": object()})
            self.rows, self.seen = rows, []
            self.lock = __import__("contextlib").nullcontext()

        def conditions(self, query, places, show_hidden):
            self.seen.append((query, places, show_hidden))
            return ["1=1"], []

        @property
        def reader(self):
            return SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchall=lambda: self.rows))

    def meaning(self, rows):
        meaning = Meaning.__new__(Meaning)
        meaning.index, meaning.hidden = self.FakeIndex(rows), numpy.array([False, True])
        return meaning

    def test_owner_sees_hidden_mask_in_the_fast_path(self):
        scope = SimpleNamespace(storage=SimpleNamespace(id="r"), folder="", hidden=None)
        places, ids = [(scope, "")], numpy.array([11, 12])
        meaning = self.meaning([{"id": 12}])  # SQL would give [False, True]; the hidden mask gives [True, False]
        self.assertEqual(meaning._within(ids, places, False, Query()).tolist(), [True, False])
        self.assertIsNone(meaning._within(ids, places, True, Query()))

    def test_switched_off_kinds_and_filters_reach_the_conditions(self):
        scope = SimpleNamespace(storage=SimpleNamespace(id="r"), folder="", hidden=None)
        places, ids = [(scope, "")], numpy.array([11, 12])
        for query in (Query(left_out=frozenset({"web"})), Query(extensions={".docx"}), Query(before=1.0), Query(period=Period(2026))):
            with self.subTest(query=query):
                meaning = self.meaning([{"id": 11}])
                self.assertEqual(meaning._within(ids, places, True, query).tolist(), [True, False])
                self.assertEqual(meaning.index.seen[0][0], query)


class BestTests(unittest.TestCase):
    def test_height_and_sure_are_the_best_of_all_pieces_of_a_file(self):
        """A long document keeps the first piece in the order but reports the greatest height (and sure) of all its pieces,
        so the kind that leads and the 'by meaning' badge do not depend on which piece came first in the new order."""
        meaning = Meaning.__new__(Meaning)
        rows = [
            {"piece": 11, "entry": 7, "root": "r", "path": "long.txt", "passage": "first piece", "extension": ".txt", "day": None, "chat": 0},
            {"piece": 12, "entry": 7, "root": "r", "path": "long.txt", "passage": "second piece", "extension": ".txt", "day": None, "chat": 0},
        ]
        meaning._rows = lambda identifiers, *_: [row for row in rows if row["piece"] in identifiers]
        ids = numpy.array([11, 12])
        heights = numpy.array([SURE - .1, SURE + 1.0], dtype=numpy.float32)
        found = meaning._best(ids, numpy.zeros((2, 2)), heights, numpy.array([0, 1]), Query(), [], False)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["passage"], "first piece")
        self.assertAlmostEqual(found[0]["height"], float(heights[1]))
        self.assertTrue(found[0]["sure"])


class Words:
    def parsed(self, text):
        return parse(text)

    def search(self, *_, **__):
        return []


class FinderOrderTests(unittest.TestCase):
    def ranked(self, texts: list[dict]) -> list[str]:
        meaning = SimpleNamespace(active={"id": "m"}, search=lambda *_: [[], [], texts])
        return [row["path"] for row in Finder(Words(), meaning).ranked("money owed", places=[("scope", "")], show_hidden=False)]

    @staticmethod
    def text(path: str, height: float, sure: bool) -> dict:
        return {"root": "r", "path": path, "passage": "some words", "sure": sure, "height": height, "entry": hash(path), "sort": "documents"}

    def test_the_texts_keep_the_order_of_meaning(self):
        """Within their kind, texts with the same doubt keep the order of the fit less the usual fit."""
        texts = [self.text("better.txt", 3.0, False), self.text("third.txt", 2.5, False), self.text("other.txt", 2.0, False)]
        self.assertEqual(self.ranked(texts), ["better.txt", "third.txt", "other.txt"])

    def test_an_unsure_text_does_not_outweigh_an_exact_word_hit(self):
        """A text that is merely plausible keeps its own half doubt; another sure text somewhere in the kind does not
        lift it above the document that literally holds the typed word."""
        class OneWord(Words):
            def search(self, *_, **__):
                return [{"root": "r", "path": "word.txt", "entry": 123, "sort": "documents"}]

        texts = [self.text("maybe.txt", 3.0, False), self.text("other.txt", 2.5, False), self.text("sure.txt", 4.0, True)]
        meaning = SimpleNamespace(active={"id": "m"}, search=lambda *_: [[], [], texts])
        ranked = [row["path"] for row in Finder(OneWord(), meaning).ranked("money owed", places=[("scope", "")], show_hidden=False)]
        self.assertEqual(ranked[0], "word.txt")


class FinalCheckTests(unittest.TestCase):
    """The scoped final check on the candidate (17/12): what it found, each first red."""

    def test_a_photo_kind_takes_the_doubt_of_its_best_photo(self):
        """A sure photo lower in the kind does not lift an unsure best photo above a sure document (as the live code)."""
        photo = lambda path, height, sure: {"root": "r", "path": path, "passage": "", "sure": sure, "height": height, "entry": hash(path), "sort": "photos"}
        photos = [photo("a.jpg", 3.0, False), photo("b.jpg", 2.9, False), photo("c.jpg", 3.5, True)]
        doc = {"root": "r", "path": "doc.txt", "passage": "words", "sure": True, "height": 3.4, "entry": 9, "sort": "documents"}
        meaning = SimpleNamespace(active={"id": "m"}, search=lambda *_: [photos, [], [doc]])
        ranked = [row["path"] for row in Finder(Words(), meaning).ranked("a long question about it", places=[("scope", "")], show_hidden=False)]
        self.assertEqual(ranked[0], "doc.txt")

    def test_more_like_this_when_the_pieces_are_gone(self):
        """The pieces vanish between reading the file's vector and building the matrix: an answer, not a 500."""
        import threading
        meaning = Meaning.__new__(Meaning)
        meaning.active = {"id": "m", "name": "model", "size": 2}
        meaning.services = {"m": SimpleNamespace()}
        meaning._anchors = lambda *_: numpy.zeros((1, 2), dtype=numpy.float32)
        meaning._numbers = lambda _: (None, None, None, None)
        vector = numpy.array([100, 200], dtype="<i2").tobytes()
        meaning.index = SimpleNamespace(lock=threading.Lock(), reader=SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: {"vector": vector})))
        with self.assertRaises(AppError):
            meaning.alike("r", "file.txt", [("scope", "")])


if __name__ == "__main__":
    unittest.main()
