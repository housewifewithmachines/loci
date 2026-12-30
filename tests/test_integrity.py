from __future__ import annotations

import unittest

from loci.errors import AppError
from helpers import Installation


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation()
        self.target = self.installation.root.joinpath("note.txt")
        self.target.write_text("original")

    def tearDown(self):
        self.installation.close()

    def test_corrupt_version_is_not_restored(self):
        operations = self.installation.application.operations
        original = operations.load_document("test", "note.txt")
        original["document"]["blocks"][0]["children"][0]["text"] = "changed"
        saved = operations.save_document({"root": "test", "path": "note.txt", "expected_hash": original["sha256"], "document": original["document"]})
        version = self.installation.application.store.versions("test", "note.txt")[0]
        path = self.installation.application.store.objects / self.installation.application.store.version("test", "note.txt", version["id"])["object"]
        path.write_text("corrupt")
        with self.assertRaises(AppError):
            operations.restore_version("test", "note.txt", version["id"], saved["sha256"])
        self.assertEqual(self.target.read_text(), "changed")


if __name__ == "__main__":
    unittest.main()
