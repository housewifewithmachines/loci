from __future__ import annotations

import random
import unittest

from loci.errors import AppError
from loci.markdown import document_to_markdown, markdown_to_document
from loci.model import block, inline


EVERYTHING = """---
title: trial
---

# Title with `code` #

A paragraph with **bold**, _italic_, *also italic*, ~~gone~~ and [a link](https://example.com/a_b).
Second line, with snake_case_names and 3 * 4 * 5 and a \\*star\\*.


* asterisk
* another one

1. one
2. two
3. three

- outside
  - inside

- [ ] to do
- [x] done

| a | b |
|---|---|
| 1 | 2 |

> A quote
> over two lines

> - list in a quote

<details>html</details>

![picture](x.png)

```py
print("x")  # **no** formatting
```

Heading with a rule
-------------------

Text directly
- followed by a list
continued on the line

***

    indented code

[^1]: footnote

End"""


def types(text):
    return [current["type"] for current in markdown_to_document(text.encode())["blocks"]]


def change(text, place, value):
    document = markdown_to_document(text.encode())
    document["blocks"][place] = {**document["blocks"][place], "children": [inline(value)]}
    return document_to_markdown(document, text.encode()).decode()


class MarkdownTests(unittest.TestCase):
    def test_nothing_changes_by_itself(self):
        for text in (EVERYTHING, EVERYTHING + "\n", "\n\n" + EVERYTHING + "\n\n\n", EVERYTHING.replace("\n", "\r\n"), "﻿" + EVERYTHING, "", "\n", "x", "```\nnot closed"):
            with self.subTest(text=text[:20]):
                content = text.encode()
                self.assertEqual(document_to_markdown(markdown_to_document(content), content), content)

    def test_one_change_is_one_change(self):
        """Whatever block changes, every line outside it is still there, byte for byte."""
        document = markdown_to_document(EVERYTHING.encode())
        for place, current in enumerate(document["blocks"]):
            if current.get("ordered"):
                continue  # the items after it get another number
            with self.subTest(place=place, type=current["type"]):
                blocks = [dict(item) for item in document["blocks"]]
                blocks[place] = block(children=[inline("NEW")])
                result = document_to_markdown({"schema": 1, "blocks": blocks}, EVERYTHING.encode()).decode()
                left, right = result.split("NEW")
                self.assertTrue(EVERYTHING.startswith(left.rstrip("\n")) and EVERYTHING.endswith(right.lstrip("\n")), result)

    def test_ordinary_lists_can_be_edited(self):
        self.assertEqual(types("# Groceries\n\n- bread\n- apples\n- **coffee**, the good one\n"), ["heading", "item", "item", "item"])
        self.assertEqual(types("1. one\n2. two\n3. three"), ["item"] * 3)
        self.assertEqual(change("- bread\n- apples\n\nDone\n", 1, "pears"), "- bread\n- pears\n\nDone\n")

    def test_numbers_follow_the_list(self):
        text = b"1. one\n2. two\n3. *three*\n"
        document = markdown_to_document(text)
        self.assertEqual(document_to_markdown({**document, "blocks": document["blocks"][1:]}, text), b"1. two\n2. *three*\n")
        ones = b"1. one\n1. two\n"
        self.assertEqual(document_to_markdown({"schema": 1, "blocks": [*markdown_to_document(ones)["blocks"], block(children=[inline("x")])]}, ones), ones + b"\nx\n")

    def test_what_the_editor_does_not_know_is_shown_as_source(self):
        for text in ("- a\n  - b", "- [ ] to do", "| a | b |\n|---|---|", "<b>x</b>", "![x](y.png)", "3. three\n4. four", "a\n===", "***", "[^1]: note", "[x](y 'title')", "[x](NOTE.md)", "[x](javascript:alert(1))", "- a\nfurther"):
            with self.subTest(text=text):
                document = markdown_to_document(text.encode())
                self.assertEqual([current["type"] for current in document["blocks"]], ["raw"])
                self.assertEqual(document["blocks"][0]["children"][0]["text"], text)
        self.assertEqual(change("# Heading\n\n- [ ] to do\n", 1, "- [x] to do"), "# Heading\n\n- [x] to do\n")

    def test_marks(self):
        parts = markdown_to_document(b"a **b _c_** `d*e*` [f](https://x.example) g_h_i 2 * 3 * 4")["blocks"][0]["children"]
        self.assertEqual(parts, [inline("a "), inline("b ", bold=True), inline("c", bold=True, italic=True), inline(" "), inline("d*e*", code=True),
                                 inline(" "), inline("f", href="https://x.example"), inline(" g_h_i 2 * 3 * 4")])

    def test_text_that_looks_like_markdown_stays_text(self):
        for text in ("- no list", "# no heading", "1. no list", "> no quote", "*no* bold", "a_b_c", "[none](https://link.example)", "<b>", "`x`", "\\", "a\\*b", "---", "![x](y)", "a | b", "+ plus", "2 * 3 * 4", "***", "__x__", "```", "^x", "&amp;"):
            with self.subTest(text=text):
                written = document_to_markdown({"schema": 1, "blocks": [block(children=[inline(text)])]})
                self.assertEqual(markdown_to_document(written)["blocks"], [block(children=[inline(text)])], written)

    def test_random_documents_come_back_the_same(self):
        chance = random.Random(7)
        words = ["house", "garden", "a_name", "3*4", "[x]", "**", "`", "\\", "é", "1.", "-", "#", "long sentence with words", "<", "~~"]

        def fragment():
            marks = {name: True for name in ("bold", "italic", "strike") if chance.random() < .2}
            text = " ".join(chance.choice(words) for _ in range(chance.randint(1, 4)))
            return inline(f"w{text}w", **marks)

        for number in range(400):
            blocks = []
            for _ in range(chance.randint(1, 6)):
                kind = chance.choice(["paragraph", "heading", "quote", "item", "code"])
                options = {"heading": {"level": chance.randint(1, 6)}, "item": {"ordered": chance.random() < .5}, "code": {"language": "py"}}.get(kind, {})
                children = [inline("x = `1`\n\n# no heading", code=True)] if kind == "code" else [item for pair in zip([fragment() for _ in range(3)], [inline(" ")] * 3) for item in pair][:-1]
                blocks.append(block(kind, children, **options))
            with self.subTest(number=number):
                written = document_to_markdown({"schema": 1, "blocks": blocks})
                again = markdown_to_document(written)
                self.assertEqual([current["type"] for current in again["blocks"]], [current["type"] for current in blocks], written.decode())
                plain = lambda items: ["".join(part["text"] for part in current["children"]) for current in items]
                self.assertEqual(plain(again["blocks"]), plain(blocks), written.decode())

    def test_underline_has_no_form(self):
        with self.assertRaises(AppError):
            document_to_markdown({"schema": 1, "blocks": [block(children=[inline("x", underline=True)])]})


if __name__ == "__main__":
    unittest.main()
