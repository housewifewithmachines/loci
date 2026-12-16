"""The pictures a Markdown file points at, read from beside it and through the same gate as everything else."""

from __future__ import annotations

import base64
import posixpath
import re
from urllib.parse import unquote

from .errors import AppError
from .fs import Filesystem


LABEL, TARGET = 1_000, 2_000  # characters; more is no picture
LOOKS = 20_000  # at how many places that look like one
PRINTED = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MOST, LARGEST, TOGETHER = 60, 20 * 1024**2, 64 * 1024**2


def references(text: str):
    """What stands between the brackets of ![label](target "title"). Looked for step by step and never far: a regular expression
    can be made to look at the same line again for every sign in it."""
    place, looks = text.find("!["), 0
    while place >= 0 and (looks := looks + 1) <= LOOKS:
        middle = text.find("](", place + 2, place + 2 + LABEL)
        if middle >= 0 and "\n" not in (label := text[place + 2:middle]) and "]" not in label:
            end = text.find(")", middle + 2, middle + 2 + TARGET)
            inside = text[middle + 2:end].strip() if end >= 0 else ""
            if inside and "\n" not in inside and (target := inside.lstrip("<").split(">")[0].split(None, 1)):
                yield target[0]
        place = text.find("![", place + 2)


def figures(fs: Filesystem, root: str, clean: str, text: str) -> dict[str, str]:
    """Reference -> content in base64. What is elsewhere, too large or gone is left out; its description is printed instead."""
    found, size = {}, 0
    for reference in dict.fromkeys(references(text)):
        if len(found) >= MOST or re.match(r"[a-z][a-z0-9+.-]*:", reference, re.I) or reference.startswith("/"):
            continue
        place = posixpath.normpath(posixpath.join(posixpath.dirname(clean), unquote(reference)))
        if posixpath.splitext(place)[1].lower() not in PRINTED:
            continue
        try:
            content = fs.read_bytes(root, place, min(LARGEST, TOGETHER - size))
        except AppError:
            continue
        size += len(content)
        found[reference] = base64.b64encode(content).decode("ascii")
    return found
