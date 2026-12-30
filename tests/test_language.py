"""Every text has a translation, and no translation is left without a text."""

from __future__ import annotations

import ast
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

from helpers import printer
from loci.errors import AppError, Conflict
from loci.language import LANGUAGES, MONTHS, catalogue, say
from loci.typeset import print_pdf


PACKAGE = Path(__file__).resolve().parent.parent / "loci"
STATIC = PACKAGE / "static"
# Names, keys and words that are the same everywhere.
SAME = {"Loci", "Markdown", "Word", "OpenDocument", "Compact", "Esc", "Enter", "Delete", "Backspace", "Quick Look", "PDF", "Document", "Link", "JPEG", "PNG", "WebP", "English", "Nederlands", "Model",
        "Ctrl A", "Ctrl K", "Ctrl S", "Ctrl Z", "item", "items", "byte", "bytes", "kB", "0 items", "Recent", "Details", "1 / 2 / 3", "N", "F2", "In {0}", "{0} {1}", "{0} × {1} px{2}"}
# For agents and for someone at a terminal, who read English.
ENGLISH = {"A request has a few fields, not this many.", "Of this folder you may know the names, and not what is in the files.", "This key does not open anything (any more).", "There is no text in this file that Loci can read. Ask for `file` to get it as it is."}


def template(text: str) -> str:
    """The key of t`…`: every ${…} becomes a number. What stands in there may have braces of its own."""
    result, count, place = "", 0, 0
    while place < len(text):
        if text.startswith("${", place):
            depth, place = 1, place + 2
            while depth:
                depth += {"{": 1, "}": -1}.get(text[place], 0)
                place += 1
            result += f"{{{count}}}"
            count += 1
        else:
            result += text[place]
            place += 1
    return result


def end_of_template(source: str, start: int) -> int:
    depth, place = 0, start
    while source[place] != "`" or depth:
        if source.startswith("${", place):
            depth, place = depth + 1, place + 1
        elif source[place] == "}" and depth:
            depth -= 1
        place += 1
    return place


def script_texts() -> set[str]:
    found = set()
    for file in STATIC.glob("*.js"):
        source = file.read_text()
        found |= {text.replace("\\n", "\n").replace("\\'", "'") for text in re.findall(r"(?<![\w.$])t\('((?:[^'\\]|\\.)*)'\)", source)}
        for match in re.finditer(r"(?<![\w.$])t`", source):
            found.add(template(source[match.end():end_of_template(source, match.end())]))
    return found


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found, self.inside = set(), ""

    def handle_starttag(self, tag, attributes):
        self.inside = tag
        self.found |= {value for name, value in attributes if name in {"aria-label", "title", "placeholder", "alt"} and value}

    def handle_data(self, text):
        if self.inside not in {"script", "style"} and re.search(r"[A-Za-z]{2}", text):
            self.found.add(text.strip())


def page_texts() -> set[str]:
    page = Page()
    for file in STATIC.glob("*.html"):
        page.feed(file.read_text())
    return page.found


def server_texts() -> set[str]:
    """Every sentence that reaches a person: the messages of errors, and the reasons and problems that are kept in tables."""
    found = set()
    for file in PACKAGE.glob("*.py"):
        if file.name in {"agent.py", "features.py", "witness.py"}:
            continue
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in {"AppError", "Conflict", "Throttle"}:
                for argument in node.args:
                    assert not isinstance(argument, ast.JoinedStr), f"{file.name}:{node.lineno}: give values apart, so the sentence can be translated"
                    if isinstance(argument, ast.Constant) and isinstance(argument.value, str) and " " in argument.value:
                        found.add(argument.value)
    return found - ENGLISH


class LanguageTests(unittest.TestCase):
    def test_every_text_is_translated_and_every_translation_used(self):
        texts = script_texts() | page_texts() | server_texts()
        self.assertGreater(len(texts), 600)
        for language in LANGUAGES[1:]:
            known = catalogue(language)
            with self.subTest(language=language):
                self.assertEqual(sorted(texts - set(known) - SAME), [])
                source = "".join(file.read_text() for file in PACKAGE.glob("*.py"))
                self.assertEqual(sorted(text for text in set(known) - texts if text not in MONTHS and f'"{text}"' not in source and f"'{text}'" not in source), [])
                for text, translated in known.items():
                    self.assertEqual(sorted(re.findall(r"\{\w+\}", text)), sorted(re.findall(r"\{\w+\}", translated)), text)

    def test_no_dutch_is_left_in_the_code(self):
        # Common Dutch words: a detector for Dutch that crept into the code (only the translation in lang/ may be Dutch).
        dutch = re.compile(r"\b(het|een|niet|voor|deze|wordt|geen|jouw|maar|naar|kies|bestand|bestanden)\b", re.I)
        for file in [*PACKAGE.glob("*.py"), *STATIC.glob("*.js"), *STATIC.glob("*.html")]:
            for number, line in enumerate(file.read_text().splitlines(), 1):
                if dutch.search(line) and file.name != "query.py":  # its filters are words that people type
                    self.fail(f"{file.name}:{number}: {line.strip()[:100]}")

    def test_an_error_with_values(self):
        error = Conflict("‘{name}’ already exists at the destination.", name="a{b}.txt")
        self.assertEqual((error.message, error.template, error.values), ("‘a{b}.txt’ already exists at the destination.", "‘{name}’ already exists at the destination.", {"name": "a{b}.txt"}))
        self.assertEqual(AppError(400, "x", "A {brace} as it is").message, "A {brace} as it is")

    @printer
    def test_a_pdf_in_dutch(self):
        self.assertEqual(say("March", "nl"), "maart")
        self.assertNotEqual(*(print_pdf(b"# A", name="A", extension=".md", modified=1e9, language=language)[-2000:] for language in ("en", "nl")))


if __name__ == "__main__":
    unittest.main()
