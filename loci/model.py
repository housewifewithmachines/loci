"""The shared, safe document tree used by every editor format."""

from __future__ import annotations

from urllib.parse import urlparse

from .errors import AppError


# `raw` is Markdown source that the editor shows and edits as it is.
BLOCK_TYPES = {"paragraph", "heading", "quote", "code", "item", "raw"}
INLINE_MARKS = {"bold", "italic", "underline", "strike", "code"}
COLOR_MARKS = {"accent", "muted", "keyword", "string", "comment", "number", "error", "warning", "info"}
MAX_TEXT = 2_000_000
MOST_BLOCKS = 20_000


def empty_document() -> dict:
    return {"schema": 1, "blocks": [{"type": "paragraph", "children": [{"text": ""}]}]}


def plain_text(document: dict) -> str:
    validate_document(document)
    lines = []
    for block in document["blocks"]:
        lines.append("".join(inline["text"] for inline in block["children"]))
    return "\n".join(lines)


def validate_document(document: object) -> dict:
    if not isinstance(document, dict) or document.get("schema") != 1 or set(document) != {"schema", "blocks"}:
        raise AppError(400, "invalid_document", "The structure of this document is not supported.")
    blocks = document["blocks"]
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= MOST_BLOCKS:
        raise AppError(400, "invalid_document", "The document is empty or too large.")
    total = 0
    for block in blocks:
        if not isinstance(block, dict):
            raise AppError(400, "invalid_document", "A paragraph is not valid.")
        allowed = {"type", "children", "level", "ordered", "language"}
        if set(block) - allowed or block.get("type") not in BLOCK_TYPES:
            raise AppError(400, "invalid_document", "A paragraph has an unknown type.")
        if block["type"] == "heading" and (isinstance(block.get("level"), bool) or block.get("level") not in range(1, 7)):
            raise AppError(400, "invalid_document", "A heading has a level that is not valid.")
        if block["type"] == "item" and not isinstance(block.get("ordered"), bool):
            raise AppError(400, "invalid_document", "A list item lacks its kind of list.")
        if block["type"] == "code" and not isinstance(block.get("language", ""), str):
            raise AppError(400, "invalid_document", "A code block is not valid.")
        children = block.get("children")
        if not isinstance(children, list) or not 1 <= len(children) <= 10000:
            raise AppError(400, "invalid_document", "A paragraph has content that is not valid.")
        for inline in children:
            if not isinstance(inline, dict) or "text" not in inline:
                raise AppError(400, "invalid_document", "A piece of text is not valid.")
            if set(inline) - INLINE_MARKS - {"text", "href", "color"}:
                raise AppError(400, "invalid_document", "A piece of text has unknown style.")
            text = inline["text"]
            if not isinstance(text, str) or "\x00" in text:
                raise AppError(400, "invalid_document", "Text has to be readable Unicode without null bytes.")
            total += len(text)
            if total > MAX_TEXT:
                raise AppError(413, "too_large", "The document is too large for the editor.")
            for mark in INLINE_MARKS:
                if mark in inline and not isinstance(inline[mark], bool):
                    raise AppError(400, "invalid_document", "Style is either on or off.")
            if "color" in inline and inline["color"] not in COLOR_MARKS:
                raise AppError(400, "invalid_document", "A piece of text has an unknown colour.")
            if "href" in inline:
                href = inline["href"]
                if not isinstance(href, str) or len(href) > 2048 or any(ord(c) < 32 for c in href):
                    raise AppError(400, "invalid_link", "This link is not valid.")
                if urlparse(href).scheme.lower() not in {"http", "https", "mailto"}:
                    raise AppError(400, "invalid_link", "Only http, https and mailto links are allowed.")
    return document


def inline(text: str, **marks) -> dict:
    """A text fragment with the marks that are on; `href` and `color` keep their value."""
    result = {"text": text}
    result.update({key: value for key, value in marks.items() if value})
    return result


def block(kind: str = "paragraph", children: list[dict] | None = None, **properties) -> dict:
    result = {"type": kind, "children": children or [{"text": ""}]}
    result.update(properties)
    return result
