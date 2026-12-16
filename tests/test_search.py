from __future__ import annotations

from datetime import datetime
import os
from unittest import mock
import unittest

from loci import extract
from loci.docx import new_docx
from loci.errors import AppError
from loci.model import block, inline
from loci.odt import new_odt
from loci.query import parse
from helpers import Installation, small_pdf


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation(exclude=["Private/Deep"])
        self.root = self.installation.root
        self.write("Naïve note.md", "The rainbow is visible.\nMade on sunday.")
        self.write("Garden/contract.txt", "The placement is included in the price.")
        self.write("Private/Deep/secret.txt", "rainbow in the secret")
        self.write(".hidden/rainbow.txt", "x")
        document = {"schema": 1, "blocks": [block(children=[inline("Secret projectcodeword")])]}
        (self.root / "word.docx").write_bytes(new_docx(document))
        (self.root / "open.odt").write_bytes(new_odt(document))
        (self.root / "paper.pdf").write_bytes(small_pdf("Secret projectcodeword"))
        (self.root / "photo.jpg").write_bytes(b"not really")
        self.index = self.installation.finished_index("codeword", 2)

    def tearDown(self):
        self.installation.close()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        return target

    def names(self, text, *, folder="", **options):
        scope = self.installation.application.fs.root("test")
        return [entry["path"] for entry in self.index.search(text, places=[(scope, folder)], **options)]

    def test_names_text_folders_and_parts_of_words(self):
        self.assertEqual(self.names("rainbow"), ["Naïve note.md"])
        self.assertEqual(self.names("garden contract"), ["Garden/contract.txt"])
        self.assertEqual(self.names("placement price"), ["Garden/contract.txt"])
        self.assertEqual(self.names("ainbo"), ["Naïve note.md"])
        self.assertEqual(self.names('"is included"'), ["Garden/contract.txt"])
        self.assertEqual(self.names("placement rainbow"), [])

    def test_capitals_and_accents_do_not_matter(self):
        for text in ("RAINBOW", "naive note", "NAÏVE NOTE", "naïve"):
            with self.subTest(text=text):
                self.assertIn("Naïve note.md", self.names(text))

    def test_office_and_pdf_text(self):
        expected = {"word.docx", "open.odt"} | ({"paper.pdf"} if extract.supported(".pdf") else set())
        self.assertEqual(set(self.names("projectcodeword")), expected)

    def test_a_result_shows_why_it_was_found(self):
        pieces = self.index.search("rainbow")[0]["snippet"]
        self.assertEqual([text for text, match in pieces if match], ["rainbow"])
        self.assertIn("visible", "".join(text for text, _ in pieces))

    def test_an_excluded_folder_never_appears(self):
        for text in ("secret", "Deep", "type:txt"):
            with self.subTest(text=text):
                self.assertFalse([path for path in self.names(text, show_hidden=True) if path.startswith("Private/Deep")])
        self.assertIn("Private", self.names("Private"))

    def test_an_excluded_folder_cannot_lose_its_exclusion(self):
        operations = self.installation.application.operations
        for folder in ("Private", "Private/Deep"):
            item = [{"root": "test", "path": folder}]
            for action in (lambda: operations.rename("test", folder, "Open"), lambda: operations.trash(item),
                           lambda: operations.transfer(item, "test", "Garden", copy=False, keep_both=False),
                           lambda: operations.transfer(item, "test", "Garden", copy=True, keep_both=False)):
                with self.subTest(folder=folder), self.assertRaises(AppError) as caught:
                    action()
                self.assertEqual(caught.exception.code, "excluded")

    def test_a_link_is_not_a_way_around_the_exclusion(self):
        (self.root / "shortcut").symlink_to(self.root / "Private" / "Deep")
        self.installation.finished_index()
        self.assertEqual(self.names("secret"), self.names("secret projectcodeword"))

    def test_hidden_files_only_on_request(self):
        self.assertEqual(len(self.names("rainbow", show_hidden=True)), 2)

    def test_a_place_and_filters(self):
        self.assertEqual(self.names("contract", folder="Garden"), ["Garden/contract.txt"])
        self.assertEqual(self.names("rainbow", folder="Garden"), [])
        self.assertEqual(self.names("type:photo"), ["photo.jpg"])
        self.assertEqual(sorted(self.names("type:folder")), ["Garden", "Private"])
        os.utime(self.root / "photo.jpg", (datetime(2020, 6, 1).timestamp(),) * 2)
        self.installation.finished_index()
        self.assertEqual(self.names("before:2021"), ["photo.jpg"])
        self.assertEqual(self.names("after:2019 before:2020-07"), ["photo.jpg"])
        self.assertNotIn("photo.jpg", self.names("after:2020"))

    def test_short_words_look_at_the_name(self):
        self.write("ab.txt", "x")
        self.installation.finished_index()
        self.assertEqual(self.names("ab"), ["ab.txt"])
        self.assertEqual(self.names("on sunday"), [])

    def test_text_that_looks_like_a_command_is_only_text(self):
        for text in ('"', 'a" OR "b', "name:x*", "NEAR(a b)", "rainbow' OR 1=1 --", "(((", "^abc", "%", "___"):
            with self.subTest(text=text):
                self.names(text)
        with self.assertRaises(AppError):
            self.names("  ")
        with self.assertRaises(AppError):
            self.names("before:yesterday")

    def test_only_what_changed_is_read_again(self):
        with mock.patch("loci.index.text_of", side_effect=extract.text_of) as reading:
            self.installation.finished_index()
            self.assertEqual(reading.call_count, 0)
            self.write("Garden/contract.txt", "Now there is a waterfall here.")
            (self.root / "Naïve note.md").unlink()
            self.installation.finished_index("waterfall", 1)
            self.assertEqual(reading.call_count, 1)
        self.assertEqual((self.names("placement"), self.names("rainbow")), ([], []))

    def test_a_file_that_cannot_be_read_is_counted_not_hidden(self):
        (self.root / "broken.docx").write_bytes(b"not a document")
        self.installation.finished_index("broken", 1)
        overview = self.index.overview()["roots"][0]
        self.assertEqual((overview["failed"], overview["excluded"]), (1, ["Private/Deep"]))

    def test_indexing_changes_no_file(self):
        def state():
            return {str(path): (path.stat().st_mtime_ns, path.stat().st_ctime_ns) for path in self.root.rglob("*")}
        before = state()
        self.index.rebuild()
        self.installation.finished_index("rainbow", 1)
        self.assertEqual(state(), before)

    def test_a_damaged_index_is_built_again(self):
        path = self.index.path
        self.index.close()
        path.write_bytes(b"this is not a database, and longer than one page header " * 100)
        application = self.installation.application
        application.index = self.index = type(self.index)(self.installation.config, application.reading)
        self.installation.finished_index("rainbow", 1)


class QueryTests(unittest.TestCase):
    def test_periods(self):
        query = parse("after:2023 before:2025-03 beach")
        self.assertEqual((query.after, query.before, query.words), (datetime(2024, 1, 1).timestamp(), datetime(2025, 3, 1).timestamp(), ["beach"]))
        self.assertEqual(parse("after:2024-12").after, datetime(2025, 1, 1).timestamp())
        with self.assertRaises(AppError):
            parse("before:2025-13")

    def test_the_dutch_operators(self):
        """Loci also accepts its search operators in Dutch (soort, voor, na; foto, map): user-language input, kept on purpose."""
        query = parse("na:2023 voor:2025-03 beach")
        self.assertEqual((query.after, query.before, query.words), (datetime(2024, 1, 1).timestamp(), datetime(2025, 3, 1).timestamp(), ["beach"]))
        self.assertEqual(parse("soort:foto").extensions, parse("type:photo").extensions)
        self.assertTrue(parse("soort:map").folders_only)

    def test_an_extension_is_a_type(self):
        self.assertEqual(parse("type:pdf").extensions, {".pdf"})
        self.assertEqual(parse("https://example.net").words, ["https://example.net"])


if __name__ == "__main__":
    unittest.main()
