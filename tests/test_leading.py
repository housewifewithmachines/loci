"""Which kind comes first on the screen (Application._leading): photos or documents."""

from __future__ import annotations

import json
import unittest
from urllib.parse import quote

from helpers import Installation
from loci.app import Application
from loci.query import parse


def photo(path: str, height: float) -> dict:
    return {"root": "r", "path": path, "sort": "photos", "by": "meaning", "height": height}


def document(path: str, by: str = "words", height: float | None = None) -> dict:
    return {"root": "r", "path": path, "sort": "documents", "by": by, **({} if height is None else {"height": height})}


def leading(rows: list[dict], text: str) -> str:
    return Application._leading(rows, parse(text))


class LeadingTests(unittest.TestCase):
    # Photos that fit somewhat, in folders that say nothing about the question: what any word finds on an archive of photos.
    CAMERA = [photo(f"Camera/IMG_{place}.jpg", 4.5 - place / 10) for place in range(12)]

    def test_a_rare_word_inside_a_document_leads(self):
        """The owner: "taxatierapport" showed twelve photos above the one right document. Found by its letters, it had no
        fit (height) at all, and any photo has one."""
        rows = [document("Huis/scan 2019.pdf"), *self.CAMERA]
        self.assertEqual(leading(rows, "taxatierapport"), "documents")
        self.assertEqual(leading([*self.CAMERA, document("Huis/scan 2019.pdf")], "taxatierapport"), "documents")  # wherever it stands

    def test_photos_under_a_folder_with_the_word_keep_leading(self):
        """An album's name in a text too ("Texel", and a booking for Texel): the photos are as likely meant, and lead as before."""
        rows = [document("Mail/booking.txt"), photo("Foto's/2024-05 Texel/IMG_1.jpg", 4.0), *self.CAMERA]
        self.assertEqual(leading(rows, "texel"), "photos")
        self.assertEqual(leading([document("Mail/groepsapp.txt"), photo("Foto's/Verjaardagstaart/IMG_1.jpg", 3.0)], "verjaardag"), "photos")  # part of a word too
        folder = {"root": "r", "path": "Foto's/2024-05 Texel", "sort": "folders", "by": "words"}
        self.assertEqual(leading([document("Mail/booking.txt"), folder, *self.CAMERA], "texel"), "photos")  # or the folder itself was found

    def test_a_photo_called_so_keeps_leading(self):
        """A photo whose own name is what was typed is an album of one: photos lead, as before."""
        rows = [photo("Camera/strand 2024.jpg", 2.0), document("Notes/walk.txt"), document("Notes/trip.txt"), *self.CAMERA]
        self.assertEqual(leading(rows, "strand"), "photos")
        self.assertEqual(leading(rows, "duinen"), "documents")  # the same photos, a word in none of their names

    def test_a_picture_chat_or_page_called_so_keeps_leading_too(self):
        """A picture without a day is sorted "images", an export "chats", a saved page "web": called so, it is an album of one
        as much as a photo, and the dated photos that fit lead as before."""
        notes = [document("Notes/notities.txt"), *self.CAMERA]
        for path, sort in (("Downloads/strand.png", "images"), ("Export/strand.txt", "chats"), ("Saved/strand.html", "web")):
            with self.subTest(sort=sort):
                self.assertEqual(leading([*notes, {"root": "r", "path": path, "sort": sort, "by": "words"}], "strand"), "photos")
        self.assertEqual(leading(notes, "strand"), "documents")

    def test_a_short_word_is_no_second_word(self):
        """Words under three letters are looked for in names only, and `measure` leaves them out: "De brief" says what
        "brief" says, on the screen and in the measurement alike."""
        rows = [document("Post/scan.pdf"), *self.CAMERA]
        self.assertEqual([leading(rows, text) for text in ("brief", "De brief", "de BRIEF")], ["documents"] * 3)
        self.assertEqual(leading(rows, "de tv"), "photos")  # nothing left that is looked for inside texts

    def test_a_common_word_or_several_words_say_less(self):
        """Bench: "birthday" stands in 28 notes, and "our new house" in two long texts; the photos were meant both times."""
        many = [document(f"Notes/note {number}.md") for number in range(13)]
        self.assertEqual(leading([*many, *self.CAMERA], "birthday"), "photos")
        self.assertEqual(leading([*many[:12], *self.CAMERA], "birthday"), "documents")  # as many as the overview shows of a kind
        self.assertEqual(leading([document("Manual.md"), document("Diary.md"), *self.CAMERA], "our new house"), "photos")

    def test_a_quoted_phrase_is_its_words(self):
        """Quotes ask for the words as they stand together; they do not make one word of them."""
        rows = [document("Manual.md"), document("Diary.md"), *self.CAMERA]
        self.assertEqual([leading(rows, text) for text in ('"our new house"', "our new house")], ["photos", "photos"])
        self.assertEqual([leading(rows, text) for text in ('"taxatierapport"', '"de brief"')], ["documents", "documents"])

    def test_without_a_word_found_what_fits_better_leads(self):
        self.assertEqual(leading([document("notes.txt", "meaning", 3.0), *self.CAMERA], "a walk in the woods"), "photos")
        self.assertEqual(leading([document("notes.txt", "meaning", 5.0), *self.CAMERA], "a walk in the woods"), "documents")
        # A document found by its words and by its meaning is compared on its fit, under an album as before.
        rows = [document("Mail/booking.txt", height=3.0), photo("Texel/IMG_1.jpg", 4.0)]
        self.assertEqual(leading(rows, "texel"), "photos")
        self.assertEqual(leading([document("Mail/booking.txt", height=5.0), photo("Texel/IMG_1.jpg", 4.0)], "texel"), "documents")

    def test_the_rules_that_were_there_stay(self):
        self.assertEqual(leading([document("Huis/taxatierapport.pdf", "meaning", 1.0), photo("Taxatie/IMG_1.jpg", 4.0)], "taxatie"), "documents")  # called so, before any album
        self.assertEqual(leading([document("plan.txt"), *self.CAMERA], "plan 2024"), "photos")  # a time: photos
        self.assertEqual(leading(self.CAMERA, "taxatierapport"), "photos")  # no document at all


class ThroughTheServerTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)

    def first(self, text, **more):
        address = f"search?q={quote(text)}" + "".join(f"&{name}={value}" for name, value in more.items())
        status, _, content = self.installation.request("GET", f"/api/v1/{address}")
        self.assertEqual(status, 200)
        return json.loads(content)["first"]

    def test_an_undated_picture_is_sorted_so_and_named_counts(self):
        """As the index sorts it: no day in the folder, the name or the picture (no EXIF) gives "images", not "photos"."""
        root = self.installation.root
        (root / "Downloads").mkdir()
        (root / "Downloads" / "strand.png").write_bytes(bytes.fromhex("89504e470d0a1a0a"))
        (root / "Notes").mkdir()
        (root / "Notes" / "notities.txt").write_text("Zwemmen bij het strand.")
        (root / "Notes" / "kade.txt").write_text("Zwemmen bij de kade.")
        self.installation.finished_index("zwemmen", 2)
        status, _, content = self.installation.request("GET", "/api/v1/search?q=strand")
        self.assertEqual(sorted((entry["path"], entry["sort"]) for entry in json.loads(content)["entries"]), [("Downloads/strand.png", "images"), ("Notes/notities.txt", "documents")])
        self.assertEqual(self.first("strand"), "photos")
        self.assertEqual(self.first("kade"), "documents")

    def test_a_further_page_does_not_work_out_what_leads(self):
        (self.installation.root / "kade.txt").write_text("Zwemmen bij de kade.")
        self.installation.finished_index("kade", 1)
        self.assertEqual(self.first("kade"), "documents")
        self.assertIsNone(self.first("kade", kind="documents"))
        self.assertIsNone(self.first("kade", offset=1))


if __name__ == "__main__":
    unittest.main()
