"""Plain text, with the line endings and byte order mark of the file it came from."""

from __future__ import annotations

from .errors import AppError
from .model import MAX_TEXT, MOST_BLOCKS, block, inline, validate_document


BOM = b"\xef\xbb\xbf"


def windows_lines(content: bytes) -> bool:
    """Every line ends with CR LF. A file with both kinds is left as it is."""
    return b"\r\n" in content and content.count(b"\r\n") == content.count(b"\n")


def decode(content: bytes) -> str:
    """Text with `\\n` between lines. `as_found` gives the bytes their original form back."""
    if b"\x00" in content:
        raise AppError(415, "binary", "This file contains binary characters and cannot be opened as text.")
    try:
        text = content.decode("utf-8-sig")
        return text.replace("\r\n", "\n") if windows_lines(content) else text
    except UnicodeDecodeError:
        raise AppError(415, "encoding", "The text is not valid UTF-8. Convert it to UTF-8 first.") from None


def as_found(text: str, original: bytes | None) -> bytes:
    content = text.encode("utf-8")
    if original is None:
        return content
    if windows_lines(original):
        content = content.replace(b"\n", b"\r\n")
    return BOM + content if original.startswith(BOM) else content


def text_to_document(content: bytes) -> dict:
    bounded(content)
    return {"schema": 1, "blocks": [block(children=[inline(line)]) for line in decode(content).split("\n")]}


def bounded(content: bytes) -> None:
    """Every line becomes a paragraph of its own. Eight megabytes of nothing but line ends would be gigabytes of them."""
    if content.count(b"\n") >= MOST_BLOCKS:  # the same number as for saving: what opens here can be saved here
        raise AppError(413, "too_large", "This text has too many lines to open here.")
    if len(content) > MAX_TEXT * 4 or len(content.decode("utf-8", "replace")) > MAX_TEXT:  # and the same length
        raise AppError(413, "too_large", "The file is too large to open here.")


def document_to_text(document: dict, original: bytes | None = None) -> bytes:
    validate_document(document)
    lines = []
    for current in document["blocks"]:
        if current["type"] in {"code", "raw"} or any(set(part) - {"text"} for part in current["children"]):
            raise AppError(400, "formatting_not_supported", "Plain text cannot keep style.")
        lines.append("".join(part["text"] for part in current["children"]))
    return as_found("\n".join(lines), original)
