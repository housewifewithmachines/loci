"""The service around a model: a question does not wait behind files that are being read."""

from __future__ import annotations

import threading
import unittest

import numpy

from loci.model_service import STEP, Model


class Slow:
    def __init__(self):
        self.order, self.first, self.go_on = [], threading.Event(), threading.Event()

    def encode_document(self, items, **_):
        self.order.append("text")
        self.first.set()
        self.go_on.wait(10)
        return numpy.ones((len(items), 3))

    def encode_query(self, items, **_):
        self.order.append("question")
        return numpy.ones((len(items), 3))


class TurnTests(unittest.TestCase):
    def test_a_question_goes_between_two_steps(self):
        model = Model.__new__(Model)
        model.model, model.turn, model.busy, model.questions = Slow(), threading.Condition(), False, 0
        made = []
        reading = threading.Thread(target=lambda: made.append(model.vectors("text", ["x"] * (STEP * 4))))
        asking = threading.Thread(target=lambda: made.append(model.vectors("question", ["y"])))
        reading.start()
        self.assertTrue(model.model.first.wait(10))
        asking.start()
        with model.turn:
            self.assertTrue(model.turn.wait_for(lambda: model.questions == 1, 10) or model.questions == 1)
        model.model.go_on.set()
        reading.join(10)
        asking.join(10)
        self.assertEqual(model.model.order, ["text", "question", "text", "text", "text"])
        self.assertEqual(sorted(len(vectors) for vectors in made), [1, STEP * 4])


if __name__ == "__main__":
    unittest.main()
