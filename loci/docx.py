"""Simple, loss-guarded WordprocessingML editing using only the standard library."""

from __future__ import annotations

import lzma
import contextlib
from copy import deepcopy
from io import BytesIO
import xml.etree.ElementTree as ET
import zipfile
import zlib

from .errors import AppError
from .model import block, inline, validate_document
from .xml_parts import MOST_PART, MOST_XML, member, parse_xml


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
XML = "http://www.w3.org/XML/1998/namespace"
NS = {"w": W}
for prefix, uri in (("w", W), ("r", R)):
    ET.register_namespace(prefix, uri)

UNSUPPORTED = {
    "tbl", "drawing", "pict", "object", "txbxContent", "hyperlink", "fldSimple", "instrText",
    "footnoteReference", "endnoteReference", "commentReference", "ins", "del", "moveFrom", "moveTo",
    "sdt", "altChunk", "bookmarkStart", "bookmarkEnd", "smartTag", "customXml", "subDoc", "oMath", "oMathPara",
}
RUN_PROPERTIES = {"b", "bCs", "i", "iCs", "u", "strike", "dstrike"}


def qn(name: str) -> str:
    return f"{{{W}}}{name}"


def _bool(element: ET.Element | None) -> bool:
    return element is not None and element.get(qn("val"), "true").lower() not in {"0", "false", "off", "none"}


def _number(text: str) -> int:
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else 0


def _read_package(content: bytes, member: str) -> tuple[zipfile.ZipFile, bytes]:
    try:
        archive = zipfile.ZipFile(BytesIO(content))
        infos = archive.infolist()
        if len(infos) > 2048:
            raise AppError(415, "complex_document", "The document package has too many parts.")
        if sum(info.file_size for info in infos) > 128 * 1024 * 1024:
            raise AppError(413, "too_large", "The unpacked document is too large.")
        info = archive.getinfo(member)
        if info.file_size > 16 * 1024 * 1024 or info.compress_size and info.file_size / info.compress_size > 500:
            raise AppError(413, "too_large", "The XML part of the document is too large or compressed too strongly.")
        with archive.open(info) as handle:
            data = handle.read(16 * 1024 * 1024 + 1)
        if len(data) > 16 * 1024 * 1024:
            raise AppError(413, "too_large", "The XML part of the document is too large.")
        return archive, data
    except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError, zlib.error, lzma.LZMAError, OSError, EOFError):
        raise AppError(415, "invalid_docx", "This is not a readable, unencrypted DOCX package.") from None


def _run_to_inline(run: ET.Element) -> tuple[list[dict], bool]:
    properties = run.find("w:rPr", NS)
    unsupported = False
    marks = {}
    if properties is not None:
        for child in properties:
            name = child.tag.rsplit("}", 1)[-1]
            if name not in RUN_PROPERTIES:
                unsupported = True
        marks = {
            "bold": _bool(properties.find("w:b", NS)),
            "italic": _bool(properties.find("w:i", NS)),
            "underline": _bool(properties.find("w:u", NS)),
            "strike": _bool(properties.find("w:strike", NS)) or _bool(properties.find("w:dstrike", NS)),
        }
    pieces = []
    for child in run:
        name = child.tag.rsplit("}", 1)[-1]
        if name == "rPr":
            continue
        if name == "t":
            pieces.append(child.text or "")
        elif name == "tab":
            pieces.append("\t")
        elif name in {"br", "cr"}:
            pieces.append("\n")
        elif name == "noBreakHyphen":
            pieces.append("‑")
        elif name == "softHyphen":
            pieces.append("­")
        else:
            unsupported = True
    return [inline("".join(pieces), **marks)], unsupported


def _number_formats(archive: zipfile.ZipFile) -> dict[str, str]:
    """Map list IDs to their number format without trusting external content."""
    if "word/numbering.xml" not in archive.namelist():
        return {}
    try:
        root = parse_xml(member(archive, "word/numbering.xml", 4 * 1024 * 1024))
    except (ET.ParseError, AppError, zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError, OSError, EOFError):
        return {}  # the numbers of a list are a nicety: without them the text is still there
    abstracts = {}
    for abstract in root.findall("w:abstractNum", NS):
        abstract_id = abstract.get(qn("abstractNumId"), "")
        level = abstract.find("w:lvl", NS)
        fmt = level.find("w:numFmt", NS) if level is not None else None
        abstracts[abstract_id] = fmt.get(qn("val"), "") if fmt is not None else ""
    result = {}
    for number in root.findall("w:num", NS):
        abstract = number.find("w:abstractNumId", NS)
        result[number.get(qn("numId"), "")] = abstracts.get(abstract.get(qn("val"), "") if abstract is not None else "", "")
    return result


def read_docx(content: bytes) -> tuple[dict, str | None]:
    archive, data = _read_package(content, "word/document.xml")
    number_formats = _number_formats(archive)
    archive.close()
    try:
        root = parse_xml(data)
    except ET.ParseError:
        raise AppError(415, "invalid_docx", "The main XML of this Word document is not valid.") from None
    body = root.find("w:body", NS)
    if body is None:
        raise AppError(415, "invalid_docx", "The Word document has no document text.")
    unsupported = any(element.tag.rsplit("}", 1)[-1] in UNSUPPORTED for element in root.iter())
    blocks = []
    for child in body:
        kind = child.tag.rsplit("}", 1)[-1]
        if kind == "sectPr":
            continue
        if kind != "p":
            unsupported = True
            continue
        properties = child.find("w:pPr", NS)
        style = None
        numbered = False
        ordered = False
        if properties is not None:
            allowed = {"pStyle", "numPr"}
            if any(element.tag.rsplit("}", 1)[-1] not in allowed for element in properties):
                unsupported = True
            style_element = properties.find("w:pStyle", NS)
            style = style_element.get(qn("val")) if style_element is not None else None
            numbering = properties.find("w:numPr", NS)
            if numbering is not None:
                numbered = True
                level = numbering.find("w:ilvl", NS)
                number = numbering.find("w:numId", NS)
                if level is not None and level.get(qn("val"), "0") != "0":
                    unsupported = True
                if number is None:
                    unsupported = True
                else:
                    number_id = number.get(qn("val"), "")
                    number_format = number_formats.get(number_id)
                    if number_format not in {"bullet", "decimal"}:
                        unsupported = True
                    ordered = number_format == "decimal"
        children = []
        for element in child:
            name = element.tag.rsplit("}", 1)[-1]
            if name == "pPr":
                continue
            if name != "r":
                unsupported = True
                continue
            parsed, run_unsupported = _run_to_inline(element)
            children.extend(parsed)
            unsupported = unsupported or run_unsupported
        if not children:
            children = [{"text": ""}]
        if numbered:
            if style not in {None, "Normal", "ListParagraph"}:
                unsupported = True
            blocks.append(block("item", children, ordered=ordered))
        elif style and style not in {"Normal", "DefaultParagraphFont"}:
            if style.lower().startswith("heading") and style[7:] in {"1", "2", "3", "4", "5", "6"}:
                blocks.append(block("heading", children, level=int(style[7:])))
            else:
                unsupported = True
                blocks.append(block(children=children))
        else:
            blocks.append(block(children=children))
    document = {"schema": 1, "blocks": blocks or [block()]}
    validate_document(document)
    reason = "This Word document has style or parts that the editor keeps safe by opening it read-only." if unsupported else None
    return document, reason


def _run(part: dict) -> ET.Element:
    run = ET.Element(qn("r"))
    properties = ET.SubElement(run, qn("rPr"))
    for key, tag in (("bold", "b"), ("italic", "i"), ("strike", "strike")):
        if part.get(key):
            ET.SubElement(properties, qn(tag))
    if part.get("underline"):
        ET.SubElement(properties, qn("u"), {qn("val"): "single"})
    if part.get("href") or part.get("code"):
        raise AppError(400, "unsupported_formatting", "Links and code style cannot be kept in this Word document.")
    if not len(properties):
        run.remove(properties)
    text = part["text"]
    pieces = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for index, piece in enumerate(pieces):
        if index:
            ET.SubElement(run, qn("br"))
        tabs = piece.split("\t")
        for tab_index, tab in enumerate(tabs):
            if tab_index:
                ET.SubElement(run, qn("tab"))
            node = ET.SubElement(run, qn("t"))
            if tab.startswith(" ") or tab.endswith(" ") or "  " in tab:
                node.set(f"{{{XML}}}space", "preserve")
            node.text = tab
    return run


def _paragraph(current: dict, number_ids: tuple[int, int]) -> ET.Element:
    paragraph = ET.Element(qn("p"))
    kind = current["type"]
    if kind in {"heading", "item"}:
        properties = ET.SubElement(paragraph, qn("pPr"))
        if kind == "heading":
            ET.SubElement(properties, qn("pStyle"), {qn("val"): f"Heading{current['level']}"})
        else:
            ET.SubElement(properties, qn("pStyle"), {qn("val"): "ListParagraph"})
            numbering = ET.SubElement(properties, qn("numPr"))
            ET.SubElement(numbering, qn("ilvl"), {qn("val"): "0"})
            ET.SubElement(numbering, qn("numId"), {qn("val"): str(number_ids[1 if current["ordered"] else 0])})
    elif kind in {"quote", "code", "raw"}:
        raise AppError(400, "unsupported_formatting", "Quotes and code blocks cannot be kept in DOCX.")
    for part in current["children"]:
        paragraph.append(_run(part))
    return paragraph


def _app_numbering(root: ET.Element) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """Find the two list definitions owned by this editor so saves stay bounded."""
    found = {}
    abstracts = {}  # looked up once: per list again would cost lists times definitions
    for item in root.findall("w:abstractNum", NS):
        abstracts.setdefault(item.get(qn("abstractNumId")), item)
    for number in root.findall("w:num", NS):
        reference = number.find("w:abstractNumId", NS)
        if reference is None:
            continue
        abstract_id = reference.get(qn("val"), "")
        abstract = abstracts.get(abstract_id)
        if abstract is None:
            continue
        marker = abstract.find("w:nsid", NS)
        level = abstract.find("w:lvl", NS)
        fmt = level.find("w:numFmt", NS) if level is not None else None
        if marker is not None and marker.get(qn("val")) == "42454646" and fmt is not None:
            kind = "ordered" if fmt.get(qn("val")) == "decimal" else "bullet" if fmt.get(qn("val")) == "bullet" else None
            if kind:
                with contextlib.suppress(TypeError, ValueError):  # a number that is no number makes no list, and no error
                    found[kind] = (int(abstract_id), int(number.get(qn("numId"))))
    if set(found) == {"ordered", "bullet"}:
        return (found["bullet"][0], found["ordered"][0]), (found["bullet"][1], found["ordered"][1])
    return None


def _numbering(abstract_ids: tuple[int, int], number_ids: tuple[int, int]) -> bytes:
    root = ET.Element(qn("numbering"))
    for abstract_id, number_id, ordered in zip(abstract_ids, number_ids, (False, True)):
        abstract = ET.SubElement(root, qn("abstractNum"), {qn("abstractNumId"): str(abstract_id)})
        ET.SubElement(abstract, qn("nsid"), {qn("val"): "42454646"})
        level = ET.SubElement(abstract, qn("lvl"), {qn("ilvl"): "0"})
        ET.SubElement(level, qn("numFmt"), {qn("val"): "decimal" if ordered else "bullet"})
        ET.SubElement(level, qn("lvlText"), {qn("val"): "%1." if ordered else "•"})
        number = ET.SubElement(root, qn("num"), {qn("numId"): str(number_id)})
        ET.SubElement(number, qn("abstractNumId"), {qn("val"): str(abstract_id)})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _new_document_xml(document: dict, number_ids: tuple[int, int]) -> bytes:
    root = ET.Element(qn("document"))
    body = ET.SubElement(root, qn("body"))
    for current in document["blocks"]:
        body.append(_paragraph(current, number_ids))
    section = ET.SubElement(body, qn("sectPr"))
    ET.SubElement(section, qn("pgSz"), {qn("w"): "11906", qn("h"): "16838"})
    ET.SubElement(section, qn("pgMar"), {qn("top"): "1440", qn("right"): "1440", qn("bottom"): "1440", qn("left"): "1440"})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def new_docx(document: dict) -> bytes:
    validate_document(document)
    number_ids = (1, 2)
    document_xml = _new_document_xml(document, number_ids)
    styles = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="{W}"><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style><w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/></w:style>{''.join(f'<w:style w:type="paragraph" w:styleId="Heading{level}"><w:name w:val="heading {level}"/><w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="{level - 1}"/></w:pPr></w:style>' for level in range(1, 7))}</w:styles>'''.encode()
    content_types = f'''<?xml version="1.0" encoding="UTF-8"?><Types xmlns="{CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/></Types>'''.encode()
    package_rels = f'''<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PR}"><Relationship Id="rId1" Type="{R}/officeDocument" Target="word/document.xml"/></Relationships>'''.encode()
    document_rels = f'''<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PR}"><Relationship Id="rId1" Type="{R}/styles" Target="styles.xml"/><Relationship Id="rId2" Type="{R}/numbering" Target="numbering.xml"/></Relationships>'''.encode()
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", package_rels)
        archive.writestr("word/document.xml", document_xml)
        archive.writestr("word/styles.xml", styles)
        archive.writestr("word/numbering.xml", _numbering(number_ids, number_ids))
        archive.writestr("word/_rels/document.xml.rels", document_rels)
    return output.getvalue()


def write_docx(original: bytes, document: dict) -> bytes:
    """Replace only the main document XML; reject formats the tree cannot carry."""
    validate_document(document)
    _, reason = read_docx(original)
    if reason:
        raise AppError(409, "complex_document", reason)
    archive, data = _read_package(original, "word/document.xml")
    try:
        root = parse_xml(data)
        body = root.find("w:body", NS)
        section = body.find("w:sectPr", NS)
        section_copy = deepcopy(section) if section is not None else None
        for child in list(body):
            body.remove(child)
        numbering_present = "word/numbering.xml" in archive.namelist()
        if numbering_present:
            numbering_root = parse_xml(member(archive, "word/numbering.xml", MOST_XML))
            existing = _app_numbering(numbering_root)
            if existing:
                abstract_pair, number_pair = existing
            else:
                abstract_ids = [_number(e.get(qn("abstractNumId"), "0")) for e in numbering_root.findall("w:abstractNum", NS)]
                old_number_ids = [_number(e.get(qn("numId"), "0")) for e in numbering_root.findall("w:num", NS)]
                next_abstract = max(abstract_ids, default=0) + 1
                next_number = max(old_number_ids, default=0) + 1
                abstract_pair = (next_abstract, next_abstract + 1)
                number_pair = (next_number, next_number + 1)
                addition = parse_xml(_numbering(abstract_pair, number_pair))
                for element in addition:
                    if element.tag == qn("abstractNum"):
                        first_num = numbering_root.find("w:num", NS)
                        numbering_root.insert(list(numbering_root).index(first_num) if first_num is not None else len(numbering_root), element)
                    else:
                        numbering_root.append(element)
            numbering_xml = ET.tostring(numbering_root, encoding="utf-8", xml_declaration=True)
        else:
            abstract_pair = number_pair = (1, 2)
            numbering_xml = _numbering(abstract_pair, number_pair)
        for current in document["blocks"]:
            body.append(_paragraph(current, number_pair))
        if section_copy is not None:
            body.append(section_copy)
        document_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        replacements = {"word/document.xml": document_xml, "word/numbering.xml": numbering_xml}
        if not numbering_present:
            rels_name = "word/_rels/document.xml.rels"
            rels_root = parse_xml(member(archive, rels_name, MOST_XML)) if rels_name in archive.namelist() else ET.Element(f"{{{PR}}}Relationships")
            used_ids = {element.get("Id", "") for element in rels_root}
            relationship_id = "rIdLociNumbering"
            if relationship_id in used_ids:
                raise AppError(409, "complex_document", "The numbering relation of this document is already in use.")
            ET.SubElement(rels_root, f"{{{PR}}}Relationship", {
                "Id": relationship_id,
                "Type": f"{R}/numbering",
                "Target": "numbering.xml",
            })
            replacements[rels_name] = ET.tostring(rels_root, encoding="utf-8", xml_declaration=True)
            types_root = parse_xml(member(archive, "[Content_Types].xml", MOST_XML))
            ET.SubElement(types_root, f"{{{CT}}}Override", {
                "PartName": "/word/numbering.xml",
                "ContentType": "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml",
            })
            replacements["[Content_Types].xml"] = ET.tostring(types_root, encoding="utf-8", xml_declaration=True)
        output = BytesIO()
        with zipfile.ZipFile(output, "w") as target:
            for info in archive.infolist():
                if info.filename not in replacements:
                    target.writestr(info, member(archive, info.filename, MOST_PART))
            for name, payload in replacements.items():
                target.writestr(name, payload)
        return output.getvalue()
    except ET.ParseError:
        raise AppError(415, "invalid_docx", "The document package contains XML that is not valid.") from None
    finally:
        archive.close()
