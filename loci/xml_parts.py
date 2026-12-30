"""XML out of an office document, with a ceiling on how much it can become. A few megabytes of tiny elements are a gigabyte of objects."""

from __future__ import annotations

import xml.etree.ElementTree as ET  # noqa: N817
from xml.parsers import expat

from .errors import AppError


MOST_ELEMENTS = 300_000
MOST_XML, MOST_PART = 16 * 1024**2, 128 * 1024**2  # bytes of one part, unpacked: XML, and anything else (a picture); the same as a whole package may hold, so what opens can be saved


def member(archive, name: str, most: int) -> bytes:
    """One part of a package, looked at before it is unpacked: a few kilobytes can say they are a hundred megabytes."""
    info = archive.getinfo(name)
    if info.file_size > most or info.compress_size and info.file_size / info.compress_size > 500:
        raise AppError(413, "too_large", "This document has too many parts to open here.")
    with archive.open(info) as part:
        data = part.read(most + 1)
    if len(data) > most:  # it said less than it was
        raise AppError(413, "too_large", "This document has too many parts to open here.")
    return data


def parse_xml(data: bytes | str) -> ET.Element:
    if data.count(b"<" if isinstance(data, bytes) else "<") > 2 * MOST_ELEMENTS:  # every element has at least one, and most have two
        raise AppError(413, "too_large", "This document has too many parts to open here.")
    raw = data if isinstance(data, bytes) else data.encode("utf-8", "surrogateescape")
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        # A DOCTYPE with entities makes a few bytes into many; an office document never has one.
        raise AppError(415, "complex_document", "This document has parts that Loci does not open.")
    if data.count(b"=" if isinstance(data, bytes) else "=") > 4 * MOST_ELEMENTS:  # and every attribute one: one element can carry millions
        raise AppError(413, "too_large", "This document has too many parts to open here.")
    if isinstance(data, bytes):
        try:  # office documents are UTF-8; in another encoding the checks above see other bytes than the parser reads
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise AppError(415, "complex_document", "This document has parts that Loci does not open.") from None
    # And by the parser itself, whatever the bytes looked like: at the first DTD it stops, before an entity is declared.
    first = expat.ParserCreate()
    first.StartDoctypeDeclHandler = _no_dtd
    first.EntityDeclHandler = _no_dtd
    try:
        first.Parse(data, True)
    except expat.ExpatError:
        pass  # what is not well-formed, the real parser says so in its own words
    return ET.fromstring(data)


def _no_dtd(*_):
    raise AppError(415, "complex_document", "This document has parts that Loci does not open.")
