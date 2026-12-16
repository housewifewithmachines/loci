"""No name of a file, and no word that was searched for, in any address."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from loci.errors import AppError
from loci.references import References
from loci.system import WINDOWS
from helpers import Installation


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loci-key-")
        self.addCleanup(folder.cleanup)
        self.key = Path(folder.name) / "reference.key"
        self.references = References(self.key)

    def test_there_and_back(self):
        for root, path in (("test", ""), ("s1", "Photos/naïve.jpg"), ("test", "x" * 4000), ("test", b"\xff\xfe.txt".decode("utf-8", "surrogateescape"))):
            with self.subTest(path=path[:20]):
                reference = self.references.make(root, path)
                self.assertEqual(self.references.read(reference), (root, path))
                self.assertEqual(References(self.key).make(root, path), reference)
        if not WINDOWS:  # there the folder of the person decides who may read
            self.assertEqual(oct(self.key.stat().st_mode & 0o777), "0o600")

    def test_nothing_can_be_made_or_changed_from_outside(self):
        reference = self.references.make("test", "a/b.txt")
        other = References(self.key.with_name("other.key"))
        changed = [reference[:place] + ("A" if reference[place] != "A" else "B") + reference[place + 1:] for place in range(len(reference) - 1)]
        for wrong in (*changed, "", "A", "é", "=" * 9, "A" * 20_000, other.make("test", "a/b.txt"), None, 5):
            with self.assertRaises(AppError):
                self.references.read(wrong)

    def test_two_files_have_nothing_in_common(self):
        one, two = self.references.make("test", "folder/secret-1"), self.references.make("test", "folder/secret-2")
        self.assertLess(sum(a == b for a, b in zip(one, two)), 10)


class AddressTests(unittest.TestCase):
    def test_a_name_in_an_address_is_refused(self):
        installation = Installation()
        try:
            (installation.root / "a.txt").write_text("a")
            for path in ("list?root=test&path=", "ask/list?root=test", "download?root=test&path=a.txt", "search?q=word", "upload?root=test&path=&name=x"):
                for method in ("GET", "POST"):
                    with self.subTest(path=path, method=method):
                        self.assertEqual(installation.request(method, f"/api/v1/{path}", {} if method == "POST" else None, literal=True)[0], 400)
        finally:
            installation.close()


if __name__ == "__main__":
    unittest.main()
