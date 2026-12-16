"""Simple, loss-guarded OpenDocument text editing."""

from __future__ import annotations

from io import BytesIO
import itertools
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
import lzma

from .errors import AppError
from .model import block, inline, validate_document
from .xml_parts import MOST_PART, member, parse_xml


NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "fo": "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
    "xlink": "http://www.w3.org/1999/xlink",
    "manifest": "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0",
}
for prefix, uri in NS.items():
    ET.register_namespace(prefix, uri)
UNSUPPORTED = {
    "table", "table-row", "table-cell", "frame", "image", "binary-data", "object", "note", "annotation",
    "change-start", "change-end", "change", "changed-region", "section", "table-of-content", "illustration-index",
    "bookmark", "bookmark-start", "bookmark-end", "reference-mark", "reference-mark-start", "reference-mark-end",
    "date", "time", "page-number", "page-count", "sender-firstname", "sender-lastname", "database-display",
}


def qn(prefix: str, name: str) -> str:
    return f"{{{NS[prefix]}}}{name}"


def _package(content: bytes) -> tuple[zipfile.ZipFile, bytes]:
    try:
        archive = zipfile.ZipFile(BytesIO(content))
        if len(archive.infolist()) > 2048 or sum(info.file_size for info in archive.infolist()) > 128 * 1024 * 1024:
            raise AppError(415, "invalid_odt", "The ODT package is too large or has too many parts.")
        if member(archive, "mimetype", 64) != b"application/vnd.oasis.opendocument.text":
            raise AppError(415, "invalid_odt", "This is not an unencrypted ODT text document.")
        info = archive.getinfo("content.xml")
        if info.file_size > 16 * 1024 * 1024 or info.compress_size and info.file_size / info.compress_size > 500:
            raise AppError(413, "too_large", "The content of the ODT document is too large.")
        data = archive.read("content.xml")
        if len(data) > 16 * 1024 * 1024:
            raise AppError(413, "too_large", "The content of the ODT document is too large.")
        return archive, data
    except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError, zlib.error, lzma.LZMAError, OSError, EOFError):
        raise AppError(415, "invalid_odt", "This is not a readable, unencrypted ODT package.") from None


def _style_maps(root: ET.Element) -> tuple[dict[str, dict], dict[str, bool], bool]:
    marks_by_style = {}
    list_types = {}
    unsupported = False
    for style in root.findall(".//style:style", NS):
        name = style.get(qn("style", "name"), "")
        properties = style.find("style:text-properties", NS)
        marks = {}
        if any(child.tag != qn("style", "text-properties") for child in style):
            unsupported = True
        if properties is not None:
            for attribute, value in properties.attrib.items():
                if attribute == qn("fo", "font-weight"):
                    marks["bold"] = value in {"bold", "700", "800", "900"}
                elif attribute == qn("fo", "font-style"):
                    marks["italic"] = value == "italic"
                elif attribute == qn("style", "text-underline-style"):
                    marks["underline"] = value not in {"none", ""}
                elif attribute == qn("style", "text-line-through-style"):
                    marks["strike"] = value not in {"none", ""}
                elif attribute in {
                    qn("style", "text-underline-width"), qn("style", "text-underline-color"),
                    qn("style", "text-line-through-width"), qn("style", "text-line-through-color"),
                }:
                    pass
                else:
                    unsupported = True
        marks_by_style[name] = marks
    for list_style in root.findall(".//text:list-style", NS):
        name = list_style.get(qn("style", "name"), "")
        level = list_style.find("text:list-level-style-number", NS)
        bullet = list_style.find("text:list-level-style-bullet", NS)
        list_types[name] = level is not None
        if level is None and bullet is None:
            unsupported = True
    return marks_by_style, list_types, unsupported


def _mixed_text(element: ET.Element, marks: dict, marks_by_style: dict) -> tuple[list[dict], bool]:
    result = []
    unsupported = False

    def add(text: str | None, current: dict) -> None:
        if text:
            result.append(inline(text, **current))

    add(element.text, marks)
    for child in element:
        current = dict(marks)
        if child.tag == qn("text", "span"):
            current.update(marks_by_style.get(child.get(qn("text", "style-name"), ""), {}))
            children, child_unsupported = _mixed_text(child, current, marks_by_style)
            result.extend(children)
            unsupported = unsupported or child_unsupported
        elif child.tag == qn("text", "a"):
            href = child.get(qn("xlink", "href"), "")
            current["href"] = href
            children, child_unsupported = _mixed_text(child, current, marks_by_style)
            result.extend(children)
            unsupported = unsupported or child_unsupported
        elif child.tag == qn("text", "s"):
            try:
                count = int(child.get(qn("text", "c"), "1"))
            except ValueError:
                count = 1
                unsupported = True
            if not 1 <= count <= 10000:
                unsupported = True
                count = 1
            add(" " * count, current)
        elif child.tag == qn("text", "tab"):
            add("\t", current)
        elif child.tag == qn("text", "line-break"):
            add("\n", current)
        else:
            unsupported = True
        add(child.tail, marks)
    return result, unsupported


def read_odt(content: bytes) -> tuple[dict, str | None]:
    archive, data = _package(content)
    archive.close()
    try:
        root = parse_xml(data)
    except ET.ParseError:
        raise AppError(415, "invalid_odt", "The main XML of this ODT document is not valid.") from None
    text = root.find(".//office:text", NS)
    if text is None:
        raise AppError(415, "invalid_odt", "The ODT document has no text part.")
    marks_by_style, list_types, unsupported = _style_maps(root)
    unsupported = unsupported or any(element.tag.rsplit("}", 1)[-1] in UNSUPPORTED for element in root.iter())
    blocks = []
    for element in text:
        if element.tag in {qn("text", "p"), qn("text", "h")}:
            style_name = element.get(qn("text", "style-name"), "")
            marks = marks_by_style.get(style_name, {})
            children, child_unsupported = _mixed_text(element, marks, marks_by_style)
            unsupported = unsupported or child_unsupported
            if not children:
                children = [{"text": ""}]
            if element.tag == qn("text", "h"):
                try:
                    level = int(element.get(qn("text", "outline-level"), "1"))
                except ValueError:
                    level = 1
                    unsupported = True
                if not 1 <= level <= 6:
                    unsupported = True
                    level = 1
                blocks.append(block("heading", children, level=level))
            else:
                blocks.append(block(children=children))
        elif element.tag == qn("text", "list"):
            ordered = list_types.get(element.get(qn("text", "style-name"), ""), False)
            for item in element.findall("text:list-item", NS):
                paragraphs = item.findall("text:p", NS)
                if len(paragraphs) != 1 or len(item) != 1:
                    unsupported = True
                    continue
                children, child_unsupported = _mixed_text(paragraphs[0], {}, marks_by_style)
                unsupported = unsupported or child_unsupported
                blocks.append(block("item", children or [{"text": ""}], ordered=ordered))
        elif element.tag == qn("text", "sequence-decls"):
            unsupported = True
        else:
            unsupported = True
    document = {"schema": 1, "blocks": blocks or [block()]}
    validate_document(document)
    reason = "This ODT document has style or parts that the editor keeps safe by opening it read-only." if unsupported else None
    return document, reason


def _mark_styles(root: ET.Element) -> dict[tuple, str]:
    automatic = root.find("office:automatic-styles", NS)
    if automatic is None:
        automatic = ET.Element(qn("office", "automatic-styles"))
        root.insert(0, automatic)
    styles = {}
    for existing in list(automatic):
        if existing.get(qn("style", "name"), "").startswith("Loci-"):
            automatic.remove(existing)
    for marks in itertools.product((False, True), repeat=4):
        if not any(marks):
            continue
        keys = ("bold", "italic", "underline", "strike")
        name = "Loci-" + "-".join(key for key, enabled in zip(keys, marks) if enabled)
        style = ET.SubElement(automatic, qn("style", "style"), {
            qn("style", "name"): name,
            qn("style", "family"): "text",
        })
        properties = ET.SubElement(style, qn("style", "text-properties"))
        if marks[0]:
            properties.set(qn("fo", "font-weight"), "bold")
        if marks[1]:
            properties.set(qn("fo", "font-style"), "italic")
        if marks[2]:
            properties.set(qn("style", "text-underline-style"), "solid")
            properties.set(qn("style", "text-underline-width"), "auto")
            properties.set(qn("style", "text-underline-color"), "font-color")
        if marks[3]:
            properties.set(qn("style", "text-line-through-style"), "solid")
        styles[tuple(marks)] = name
    for name, ordered in (("Loci-unordered", False), ("Loci-ordered", True)):
        list_style = ET.SubElement(automatic, qn("text", "list-style"), {qn("style", "name"): name})
        if ordered:
            level = ET.SubElement(list_style, qn("text", "list-level-style-number"), {qn("text", "level"): "1"})
            level.set(qn("style", "num-format"), "1")
            level.set(qn("style", "num-suffix"), ".")
        else:
            level = ET.SubElement(list_style, qn("text", "list-level-style-bullet"), {qn("text", "level"): "1"})
            level.set(qn("text", "bullet-char"), "•")
    return styles


def _append_text(element: ET.Element, parts: list[dict], styles: dict[tuple, str]) -> None:
    """Write text and inline spans without markup from user content."""
    def write_content(parent: ET.Element, text: str) -> None:
        def literal(value: str) -> None:
            if not value:
                return
            if len(parent):
                parent[-1].tail = (parent[-1].tail or "") + value
            else:
                parent.text = (parent.text or "") + value

        for token in re.split(r"(\n|\t| {2,})", text.replace("\r\n", "\n").replace("\r", "\n")):
            if token == "\n":
                ET.SubElement(parent, qn("text", "line-break"))
            elif token == "\t":
                ET.SubElement(parent, qn("text", "tab"))
            elif token.startswith("  "):
                ET.SubElement(parent, qn("text", "s"), {qn("text", "c"): str(len(token))})
            else:
                literal(token)

    for part in parts:
        if part.get("code"):
            raise AppError(400, "unsupported_formatting", "Code style cannot be kept in ODT.")
        keys = ("bold", "italic", "underline", "strike")
        marks = tuple(bool(part.get(key)) for key in keys)
        if part.get("href"):
            container = ET.Element(qn("text", "a"), {qn("xlink", "href"): part["href"], qn("xlink", "type"): "simple"})
            target = ET.SubElement(container, qn("text", "span"))
        elif any(marks):
            container = target = ET.Element(qn("text", "span"))
        else:
            container = target = None
        if target is not None and any(marks):
            target.set(qn("text", "style-name"), styles[marks])
        if container is None:
            write_content(element, part["text"])
        else:
            write_content(target, part["text"])
            element.append(container)


def _office_text(root: ET.Element, document: dict) -> None:
    text = root.find(".//office:text", NS)
    if text is None:
        raise AppError(415, "invalid_odt", "The ODT document has no text part.")
    for child in list(text):
        text.remove(child)
    styles = _mark_styles(root)
    index = 0
    while index < len(document["blocks"]):
        current = document["blocks"][index]
        kind = current["type"]
        if kind == "item":
            ordered = current["ordered"]
            list_element = ET.SubElement(text, qn("text", "list"), {
                qn("text", "style-name"): "Loci-ordered" if ordered else "Loci-unordered"
            })
            while index < len(document["blocks"]) and document["blocks"][index]["type"] == "item" and document["blocks"][index]["ordered"] == ordered:
                item = ET.SubElement(list_element, qn("text", "list-item"))
                paragraph = ET.SubElement(item, qn("text", "p"))
                _append_text(paragraph, document["blocks"][index]["children"], styles)
                index += 1
            continue
        if kind == "heading":
            element = ET.SubElement(text, qn("text", "h"), {qn("text", "outline-level"): str(current["level"])})
        elif kind == "paragraph":
            element = ET.SubElement(text, qn("text", "p"))
        else:
            raise AppError(400, "unsupported_formatting", "Quotes and code blocks cannot be kept in ODT.")
        _append_text(element, current["children"], styles)
        index += 1


def _content_root() -> ET.Element:
    return ET.Element(qn("office", "document-content"), {
        qn("office", "version"): "1.4",
    })


def new_odt(document: dict) -> bytes:
    validate_document(document)
    root = _content_root()
    ET.SubElement(root, qn("office", "body"))
    body = root.find("office:body", NS)
    ET.SubElement(body, qn("office", "text"))
    _office_text(root, document)
    content_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    manifest = ET.Element(qn("manifest", "manifest"), {qn("manifest", "version"): "1.4"})
    ET.SubElement(manifest, qn("manifest", "file-entry"), {
        qn("manifest", "full-path"): "/", qn("manifest", "media-type"): "application/vnd.oasis.opendocument.text",
    })
    ET.SubElement(manifest, qn("manifest", "file-entry"), {
        qn("manifest", "full-path"): "content.xml", qn("manifest", "media-type"): "text/xml",
    })
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
        archive.writestr("content.xml", content_xml, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr("META-INF/manifest.xml", ET.tostring(manifest, encoding="utf-8", xml_declaration=True), compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def write_odt(original: bytes, document: dict) -> bytes:
    validate_document(document)
    _, reason = read_odt(original)
    if reason:
        raise AppError(409, "complex_document", reason)
    archive, data = _package(original)
    try:
        root = parse_xml(data)
        _office_text(root, document)
        content_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        output = BytesIO()
        with zipfile.ZipFile(output, "w") as target:
            for info in archive.infolist():
                target.writestr(info, content_xml if info.filename == "content.xml" else member(archive, info.filename, MOST_PART))
        return output.getvalue()
    except ET.ParseError:
        raise AppError(415, "invalid_odt", "The document package contains XML that is not valid.") from None
    finally:
        archive.close()
