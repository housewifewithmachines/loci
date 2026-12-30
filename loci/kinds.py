"""What sort of thing a file is for someone who searches: a photo, a document, a chat, a web page or code, or a folder.

All but the chats follow from the extension. An export of a chat is JSON like so much else, so it is known by its shape."""

from __future__ import annotations

from pathlib import Path
import re

from .fs import AUDIO_EXTENSIONS, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
from .system import open_plain


KINDS = ("photos", "images", "documents", "chats", "web", "folders")
IMAGES = {*IMAGE_EXTENSIONS, *VIDEO_EXTENSIONS, ".heic", ".heif", ".bmp", ".tif", ".tiff", ".dng"}  # a photo when it is known when it was taken (taken.py)
MAYBE_CHAT = (".json", ".jsonl", ".txt")
WEB = {".css", ".htm", ".html", ".ini", ".js", ".json", ".jsonl", ".jsx", ".log", ".map", ".php", ".py", ".scss", ".sh", ".sql", ".toml", ".ts", ".tsx", ".xml", ".yaml", ".yml"}
START = 64 * 1024
SHAPES = [re.compile(shape, re.DOTALL) for shape in (
    # Bounded: an unbounded `.*` looks to the end again from every place where the beginning fits.
    rb'"mapping"\s*:\s*\{.{0,4096}?"(message|fragments|children)"\s*:', rb'"chat_messages"\s*:', rb'"contentChunks"\s*:',
    rb'"conversations?"\s*:.{0,8192}?"responses"\s*:', rb'"sessionId"\s*:.{0,4096}?"message"\s*:',
    rb'^\s*[\[{].{0,2000}"messages"\s*:\s*\[\s*\{[^{}]{0,400}"role"\s*:',
)]
# WhatsApp's own export: "14-12-2026 15:24 - Name: text" or "[14-12-2026, 15:24:01] Name: text".
SPOKEN = re.compile(rb"^\W{0,6}\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4},? \d{1,2}:\d{2}(:\d{2})?( [AP]M)?\]?( -)? [^:\n]{1,60}: ", re.MULTILINE)


def is_chat(path: Path, extension: str) -> bool:
    try:
        with open_plain(path) as file:  # as what the walk saw: not a link put there since, and not a pipe that never answers
            start = file.read(START)
    except OSError:
        return False
    return len(SPOKEN.findall(start)) >= 3 if extension == ".txt" else any(shape.search(start) for shape in SHAPES)


def sort_of(extension: str, folder: bool, chat: bool, dated: bool) -> str:
    if folder:
        return "folders"
    if chat:
        return "chats"
    if extension in IMAGES:
        return "photos" if dated else "images"
    return "web" if extension in WEB else "documents"


def kind_of(entry: dict, chats: set, photos: set) -> str:
    place = entry["root"], entry["path"]
    return sort_of(entry.get("extension", ""), entry.get("kind") == "folder", place in chats, place in photos)


def condition(left_out: frozenset[str]) -> str:
    """Leaves kinds out of a question to the index. Only fixed words go into it."""
    chat = "entries.id IN (SELECT entry FROM chats WHERE chat=1)"
    dated = "entries.id IN (SELECT entry FROM taken WHERE day<>'')"
    images, web, sound = (f"entries.extension IN ({','.join(repr(extension) for extension in sorted(some))})" for some in (IMAGES, WEB, AUDIO_EXTENSIONS))
    rules = {
        "folders": "entries.is_dir=0", "photos": f"NOT ({images} AND {dated})", "images": f"(NOT {images} OR {dated})",
        "chats": f"NOT {chat}", "web": f"(NOT {web} OR {chat})",
        "documents": f"(entries.is_dir=1 OR {images} OR {web} OR {sound} OR {chat})",
    }
    return " AND ".join(rules[kind] for kind in KINDS if kind in left_out)
