"""Printing, and the promise that leaving an add-on out breaks nothing."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tomllib
import unittest
from unittest import mock

from loci import features
from loci.errors import AppError
from loci.figures import figures
from loci.typeset import print_pdf
from demo_world import photo
from helpers import Installation, printer


PROJECT = Path(__file__).resolve().parent.parent
EVERYTHING = """---
status: ongoing
---
# Everything 🌿

A **bold** and _italic_ word, `code`, ~~gone~~ and a [link](https://example.com/a'path). ⛔ ⭐ naïve — ‘yes’ € 中文

> A quote
>
> - with a list

1. first
   - inside
     - deeper
2. second

- [ ] open task
- [x] done task

| Name | Amount |
|:-----|-------:|
| long {long} | 1 |

```python
def hello(): return "<world>"
```

<!-- invisible -->
***
Line<br>two &amp; more
"""


def text_of(content: bytes) -> str:
    return subprocess.run(["pdftotext", "-layout", "-", "-"], input=content, capture_output=True, check=True).stdout.decode()


def pages(content: bytes) -> int:
    return int(re.search(rb"Pages:\s+(\d+)", subprocess.run(["pdfinfo", "-"], input=content, capture_output=True, check=True).stdout).group(1))


@printer
class PrintTests(unittest.TestCase):
    def test_markdown_keeps_every_word_and_no_signs(self):
        text = " ".join(text_of(print_pdf(EVERYTHING.replace("{long}", "words " * 40).encode(), name="Everything", extension=".md")).split())
        for word in ("Everything", "ongoing", "bold", "italic", "link", "naïve — ‘yes’ €", "deeper", "open task", "Amount", 'return "<world>"', "two & more"):
            with self.subTest(word=word):
                self.assertIn(word, text)
        for sign in ("**", "~~", "invisible", "- [", "|:--", "<br>", "example.com"):
            with self.subTest(sign=sign):
                self.assertNotIn(sign, text)

    def test_a_long_table_repeats_its_head_and_loses_no_row(self):
        rows = "\n".join(f"| row{number} | {'texts ' * (number % 30)} |" for number in range(150))
        content = print_pdf(f"| Column | Contents |\n|---|---|\n{rows}".encode(), name="Table", extension=".md")
        text = text_of(content)
        self.assertEqual([number for number in range(150) if not re.search(rf"row{number}\b", text)], [])
        self.assertEqual(text.count("Column"), pages(content))

    def test_a_list_sign_stays_with_its_text(self):
        for before in range(28, 48):
            body = "lines\n\n" * before + "\n".join(f"{number}. {'words ' * 40}" for number in range(1, 9))
            for sheet in text_of(print_pdf(body.encode(), name="List", extension=".md")).split("\f"):
                with self.subTest(before=before):
                    self.assertNotRegex(sheet, r"(?m)^\s*\d\.\s*$")

    def test_signs_of_a_printer_and_code_as_it_is(self):
        # ’s avonds is a Dutch elision the typesetter knows: user-language text, kept on purpose.
        text = text_of(print_pdf(b"She said \"yes\" in '26 and 'no', that's all. In Dutch: 's avonds.\n\nRun `x --y \"z\"` with --flag.\n", name="Signs", extension=".md"))
        for expected in ("“yes”", "’26 and ‘no’", "that’s", "’s avonds", 'x --y "z"', "--flag"):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)

    def test_what_a_colon_announces_is_on_the_same_page(self):
        for before in range(28, 44):
            for announcement in ("This is the table:", "### This is the table", "## This is the table"):
                rows = "\n".join(f"| one | {'pair ' * 30} |" for _ in range(5))
                body = "lines\n\n" * before + f"{announcement}\n\n| Head | Contents |\n|---|---|\n{rows}"
                sheets = text_of(print_pdf(body.encode(), name="T", extension=".md")).split("\f")
                with self.subTest(before=before, announcement=announcement):
                    self.assertIn("Contents", next(sheet for sheet in sheets if "This is the table\n" in sheet or "table:" in sheet))

    def test_a_title_breaks_between_words(self):
        for title in ("CLAUDE.md and a few more words added for a second line", "A production-grade norm for everything that is built here", "W" * 90):
            with self.subTest(title=title[:12]):
                words = text_of(print_pdf(f"# {title}\n\ntext".encode(), name="T", extension=".md")).replace("\u2011", "-").split()
                self.assertTrue(set(title.split()) <= set(words) or title[0] == "W")

    def test_no_row_goes_to_the_next_page_alone(self):
        for count in range(20, 46):
            rows = "\n".join(f"| row{number} | texts |" for number in range(count))
            sheets = text_of(print_pdf(f"| Head | Contents |\n|---|---|\n{rows}".encode(), name="T", extension=".md")).strip("\f").split("\f")
            with self.subTest(count=count):
                self.assertTrue(len(sheets) == 1 or len(re.findall(r"row\d+", sheets[-1])) > 1)

    def test_pictures_beside_a_markdown_file_and_none_from_elsewhere(self):
        installation = Installation(own_login=True)
        try:
            (installation.root / "Noor/Photos").mkdir(parents=True)
            photo(installation.root / "Noor/Photos/sun.jpg", 1, (640, 480))
            photo(installation.root / "secret.jpg", 2, (640, 480))
            (installation.root / "Noor/story.md").write_text("# V\n\n![The sun](Photos/sun.jpg)\n\n![Secret](../secret.jpg)\n\n![Far](https://example.com/x.jpg)\n\n![Gone](gone.png)\n")
            application = installation.application
            accounts = application.accounts
            identifier = accounts.save({"name": "Noor", "scopes": [{"root": "test", "folder": "Noor"}]}, application.fs)
            desk = application.desk(accounts.user(identifier))
            text = (installation.root / "Noor/story.md").read_text()
            found = figures(desk.fs, desk.scopes[0].id, "story.md", text)
            self.assertEqual(list(found), ["Photos/sun.jpg"])
            content = print_pdf(text.encode(), name="V", extension=".md", pictures=found)
            listed = subprocess.run(["pdfimages", "-list", "-"], input=content, capture_output=True, check=True).stdout.decode().splitlines()[2:]
            self.assertEqual(len([line for line in listed if " 640 " in line and " image " in line]), 1)
            for words in ("The sun", "Secret", "Far", "Gone"):
                self.assertIn(words, text_of(content))
            self.assertIn("V", text_of(print_pdf(b"# V\n\n![x](a.png)", name="V", extension=".md", pictures={"a.png": "bm90IGEgcGljdHVyZQ=="})))
        finally:
            installation.close()

    def test_one_cell_larger_than_a_page(self):
        words = " ".join(f"w{number}" for number in range(3000))
        text = text_of(print_pdf(f"| a | b |\n|---|---|\n| x | {words} |".encode(), name="Cell", extension=".md"))
        self.assertEqual(len(set(re.findall(r"\bw\d+\b", text))), 3000)

    def test_a_long_text_has_contents_that_point_to_the_right_page(self):
        body = "".join(f"\n## Chapter {number}\n\n{'A sentence of words. ' * 300}\n" for number in range(9))
        content = print_pdf(f"# Book\n{body}".encode(), name="Book", extension=".md")
        sheets = text_of(content).split("\f")
        for number, page in re.findall(r"Chapter (\d)\s+(\d+)", sheets[0]):
            self.assertIn(f"Chapter {number}", sheets[int(page) - 1])
        self.assertEqual(len(re.findall(r"Chapter \d\s+\d+", sheets[0])), 9)

    def test_other_kinds(self):
        wide = ",".join(f"column{number}" for number in range(20)) + "\n" + ",".join(f"value{number}" for number in range(20))
        for extension, content, expected in ((".csv", "Name;Price\nBread;2,50\n", "Bread"), (".csv", wide, "value19"), (".json", '{"a":{"b":"é"}}', '"b": "é"'), (".yaml", "a: b # note", "note"),
                                             (".log", "ERROR broken\nINFO fine", "broken"), (".txt", "One\n\nTwo", "Two"), (".json", "{broken", "{broken"), (".md", "", "Trial"), (".csv", "", "Trial")):
            with self.subTest(extension=extension, content=content[:10]):
                self.assertIn(expected, text_of(print_pdf(content.encode(), name="Trial", extension=extension)))

    def test_broken_input_is_an_answer(self):
        for extension, content in ((".md", b"\xff\xfe"), (".jpg", b"not a photo")):
            with self.subTest(extension=extension), self.assertRaises(AppError):
                print_pdf(content, name="x", extension=extension)


class FeatureTests(unittest.TestCase):
    def test_everything_works_with_the_core_alone(self):
        """No add-on installed: the files, the editor and search are there, and what is missing says so."""
        with mock.patch.object(features.Feature, "missing", lambda feature: [*feature.modules, *feature.programs]):
            installation = Installation()
            try:
                (installation.root / "note.md").write_text("# Rainbow")
                (installation.root / "paper.pdf").write_bytes(b"%PDF-1.4")
                (installation.root / "photo.jpg").write_bytes(b"x")
                _, known = installation.json("GET", "/api/v1/bootstrap")
                self.assertEqual([item["id"] for item in known["features"] if item["ready"]], ["files", "search", "editor", "sharing"])
                self.assertEqual(known["printable"], [])
                self.assertEqual(len(installation.json("GET", "/api/v1/list?root=test&path=")[1]["entries"]), 3)
                self.assertEqual(installation.json("GET", "/api/v1/thumbnail?root=test&path=photo.jpg")[0], 404)
                self.assertEqual(installation.json("GET", "/api/v1/source-pdf?root=test&path=note.md")[0], 501)
                installation.finished_index("rainbow", 1)
                self.assertEqual(installation.application.index.overview()["roots"][0]["failed"], 0)
            finally:
                installation.close()

    def test_the_core_imports_nothing_that_may_be_absent(self):
        absent = sorted({module for feature in features.FEATURES for module in feature.modules})
        script = f"import sys\nfor name in {absent!r}: sys.modules[name] = None\nimport loci.app, loci.__main__"
        subprocess.run([sys.executable, "-c", script], check=True, cwd=PROJECT)

    def test_the_page_and_the_extras_follow_the_table(self):
        self.assertEqual((PROJECT / "docs" / "FEATURES.md").read_text().strip(), features.document().strip())
        extras = tomllib.loads((PROJECT / "pyproject.toml").read_text())["project"]["optional-dependencies"]
        for feature in features.FEATURES:
            if feature.pip:
                self.assertEqual(extras[feature.id], list(feature.pip))
        self.assertEqual(set(extras["all"]), {name for feature in features.FEATURES for name in feature.pip})


if __name__ == "__main__":
    unittest.main()
