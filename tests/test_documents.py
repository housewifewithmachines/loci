from __future__ import annotations

from io import BytesIO
import unittest
import xml.etree.ElementTree as ET
import zipfile

from loci.docx import new_docx, read_docx, write_docx
from loci.errors import AppError
from loci.model import block, inline, validate_document
from loci.odt import new_odt, read_odt, write_odt
from loci.markdown import document_to_markdown, markdown_to_document
from loci.text_documents import document_to_text, text_to_document


def rich_document():
    return {"schema": 1, "blocks": [
        block("heading", [inline("A title", bold=True)], level=1),
        block(children=[inline("Plain "), inline("bold", bold=True), inline(" and "), inline("italic", italic=True)]),
        block(children=[inline("underlined", underline=True), inline(" and struck", strike=True)]),
        block("item", [inline("First")], ordered=False),
        block("item", [inline("One")], ordered=True),
    ]}


class TextTests(unittest.TestCase):
    def test_utf8_text_round_trip(self):
        source = "Naïve line\n\nwith Unicode 🌿\n".encode()
        self.assertEqual(document_to_text(text_to_document(source)), source)

    def test_text_rejects_silent_formatting_loss(self):
        document = {"schema": 1, "blocks": [block(children=[inline("bold", bold=True)])]}
        with self.assertRaises(AppError):
            document_to_text(document)

    def test_binary_and_unknown_encoding_are_refused(self):
        with self.assertRaises(AppError):
            text_to_document(b"abc\x00def")
        with self.assertRaises(AppError):
            text_to_document(b"\xff\xfe")

    def test_markdown_rich_round_trip(self):
        source = b"# Title\n\nText with **bold**, _italic_, ~~struck~~ and [link](https://example.com).\n\n> Quote\n\n- one\n- two\n\n1. first\n\n```py\nprint('x')\n```\n"
        document = markdown_to_document(source)
        rendered = document_to_markdown(document).decode()
        self.assertIn("# Title", rendered)
        self.assertIn("**bold**", rendered)
        self.assertIn("_italic_", rendered)
        self.assertIn("[link](https://example.com)", rendered)
        self.assertIn("```py\nprint('x')\n```", rendered)
        reparsed = markdown_to_document(rendered.encode())
        self.assertEqual(document_to_markdown(reparsed), rendered.encode())

    def test_unsafe_link_never_becomes_a_link(self):
        document = markdown_to_document(b"[click](javascript:alert(1))")
        self.assertEqual((document["blocks"][0]["type"], document["blocks"][0]["children"]), ("raw", [inline("[click](javascript:alert(1))")]))

    def test_escaped_markdown_does_not_accumulate_backslashes(self):
        document = markdown_to_document(b"Literally \\*not bold\\* and \\_no italic\\_ and \\\\backslash")
        first = document_to_markdown(document)
        second = document_to_markdown(markdown_to_document(first))
        self.assertEqual(second, first)
        self.assertEqual(markdown_to_document(first)["blocks"][0]["children"][0]["text"], document["blocks"][0]["children"][0]["text"])

    def test_code_fence_and_literal_block_marker_round_trip(self):
        source = b"```txt\nThree ``` backticks stay put\n```\n"
        document = markdown_to_document(source)
        rendered = document_to_markdown(document)
        self.assertEqual(markdown_to_document(rendered)["blocks"][0]["children"][0]["text"], "Three ``` backticks stay put")
        literal = {"schema": 1, "blocks": [block(children=[inline("# no heading")])]}
        rendered = document_to_markdown(literal)
        self.assertEqual(markdown_to_document(rendered)["blocks"][0]["type"], "paragraph")
        self.assertEqual(markdown_to_document(rendered)["blocks"][0]["children"][0]["text"], "# no heading")

    def test_underline_does_not_turn_into_unsupported_html(self):
        with self.assertRaises(AppError):
            document_to_markdown(rich_document())


class DocxTests(unittest.TestCase):
    def test_new_docx_round_trip_with_basic_formatting(self):
        document = rich_document()
        package = new_docx(document)
        parsed, reason = read_docx(package)
        self.assertIsNone(reason)
        self.assertEqual(parsed["blocks"][0]["type"], "heading")
        self.assertTrue(parsed["blocks"][1]["children"][1]["bold"])
        self.assertTrue(parsed["blocks"][2]["children"][0]["underline"])
        self.assertFalse(parsed["blocks"][3]["ordered"])
        self.assertTrue(parsed["blocks"][4]["ordered"])

    def test_existing_docx_can_be_saved_twice_without_losing_list_type(self):
        original = new_docx(rich_document())
        changed = rich_document()
        changed["blocks"][1]["children"][0]["text"] = "Changed "
        first = write_docx(original, changed)
        second = write_docx(first, changed)
        parsed, reason = read_docx(second)
        self.assertIsNone(reason)
        self.assertEqual(parsed["blocks"][1]["children"][0]["text"], "Changed ")
        self.assertTrue(parsed["blocks"][4]["ordered"])

    def test_docx_with_table_is_read_only_and_cannot_be_saved(self):
        original = new_docx(rich_document())
        source = zipfile.ZipFile(BytesIO(original))
        root = ET.fromstring(source.read("word/document.xml"))
        namespace = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        body = root.find(f"{{{namespace}}}body")
        body.insert(0, ET.Element(f"{{{namespace}}}tbl"))
        output = BytesIO()
        with zipfile.ZipFile(output, "w") as target:
            for info in source.infolist():
                target.writestr(info, ET.tostring(root) if info.filename == "word/document.xml" else source.read(info))
        complex_package = output.getvalue()
        _, reason = read_docx(complex_package)
        self.assertIsNotNone(reason)
        with self.assertRaises(AppError):
            write_docx(complex_package, rich_document())

    def test_invalid_docx_is_refused(self):
        with self.assertRaises(AppError):
            read_docx(b"not a zip")


class OdtTests(unittest.TestCase):
    def test_new_odt_round_trip_with_basic_formatting(self):
        document = rich_document()
        package = new_odt(document)
        parsed, reason = read_odt(package)
        self.assertIsNone(reason)
        self.assertEqual(parsed["blocks"][0]["type"], "heading")
        self.assertTrue(parsed["blocks"][1]["children"][1]["bold"])
        self.assertTrue(parsed["blocks"][2]["children"][0]["underline"])
        self.assertFalse(parsed["blocks"][3]["ordered"])
        self.assertTrue(parsed["blocks"][4]["ordered"])

    def test_existing_odt_can_be_saved_twice(self):
        original = new_odt(rich_document())
        changed = rich_document()
        changed["blocks"][1]["children"][0]["text"] = "Changed "
        first = write_odt(original, changed)
        second = write_odt(first, changed)
        parsed, reason = read_odt(second)
        self.assertIsNone(reason)
        self.assertEqual(parsed["blocks"][1]["children"][0]["text"], "Changed ")

    def test_links_round_trip_without_active_javascript(self):
        document = {"schema": 1, "blocks": [block(children=[inline("site", href="https://example.com")])]}
        parsed, reason = read_odt(new_odt(document))
        self.assertIsNone(reason)
        self.assertEqual(parsed["blocks"][0]["children"][0]["href"], "https://example.com")
        with self.assertRaises(AppError):
            validate_document({"schema": 1, "blocks": [block(children=[inline("bad", href="javascript:alert(1)")])]})

    def test_invalid_odt_is_refused(self):
        with self.assertRaises(AppError):
            read_odt(b"not a zip")


if __name__ == "__main__":
    unittest.main()
