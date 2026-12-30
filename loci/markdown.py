"""Markdown as a tree of blocks, and back, without changing what nobody touched.

Every piece of a file becomes a block that remembers its own source text. On saving, a block that is the same as before
is written exactly as it was; only changed and new blocks are written out again. What the editor has no form for (a
table, HTML, a nested or task list, footnotes) is a `raw` block: shown and edited as the source it is.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import re
import time

from .errors import AppError
from .model import block, inline, validate_document
from .text_documents import as_found, bounded, decode


HEADING = re.compile(r"(#{1,6})[ \t]++(.*)")
ITEM = re.compile(r"(?:([-+*])|(\d{1,9})[.)])[ \t]+(.*)")
FENCE = re.compile(r"(`{3,})([^`]*)")
RULE = re.compile(r"[ \t]*+([-*_])(?:[ \t]*+\1){2,}+[ \t]*+")
SPECIAL_START = re.compile(r"[ \t]*(?:#{1,6}[ \t]|[-+*][ \t]|\d{1,9}[.)][ \t]|>|```|~~~)")
# Anything in running text that this editor has no button for.
UNKNOWN = re.compile(r"<[A-Za-z/!?]|!\[|\]\[|``|\]\([^)\s]*+\s|\]\((?!https?:|mailto:)|^\[[^\]]+\]:|^[ \t]*+\|?[ \t]*+:?-{2,}+:?[ \t]*+\||\[\^|^={2,}[ \t]*$|^-{2,}[ \t]*$|^ {4}|^\t", re.MULTILINE | re.IGNORECASE)
TASK = re.compile(r"\[[ xX]\]([ \t]|$)")
TOKEN = re.compile(
    r"\[([^\]\n]{0,1000})\]\(([^)\s]{1,2048})\)|\*\*(?=\S)([^\n]+?)(?<=\S)\*\*|(?<!\w)__(?=\S)([^\n]+?)(?<=\S)__(?!\w)|~~([^\n]+?)~~"
    r"|`([^`\n]+)`|\*(?=\S)([^*\n]+?)(?<=\S)\*|(?<!\w)_(?=\S)([^_\n]+?)(?<=\S)_(?!\w)"
)
MARKS = {3: "bold", 4: "bold", 5: "strike", 6: "code", 7: "italic", 8: "italic"}
ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
# Escaped characters travel through the parser as characters that no file contains.
PRIVATE = 0xF0000
# More in one go is shown as it is. The patterns above look again from every sign, so their work grows with the square of the length;
# and a file that was made to be slow gets this many seconds and no more.
LONGEST, SECONDS = 16_384, 5.0


@dataclass
class Piece:
    block: dict
    source: str
    after: str  # what stands between this piece and the next


def _inline(text: str, marks: dict, depth: int) -> list[dict]:
    if depth > 4:
        return [inline(text, **marks)]
    result, cursor = [], 0
    for match in TOKEN.finditer(text):
        if match.start() > cursor:
            result.append(inline(text[cursor:match.start()], **marks))
        cursor = match.end()
        if match.group(1) is not None:
            result += _inline(match.group(1), {**marks, "href": _plain(match.group(2))}, depth + 1)
            continue
        group = match.lastindex
        if MARKS[group] == "code":
            result.append(inline(_source(match.group(group)), **marks, code=True))
        else:
            result += _inline(match.group(group), {**marks, MARKS[group]: True}, depth + 1)
    if cursor < len(text) or not result:
        result.append(inline(text[cursor:], **marks))
    return result


def _unknown(text: str) -> bool:
    """Whether running text holds something without a button, outside code and not counting escaped characters."""
    if len(text) > LONGEST:
        return True
    return bool(UNKNOWN.search(re.sub(r"`[^`\n]+`", "x", ESCAPED.sub("x", text))))


def _plain(text: str) -> str:
    return "".join(chr(ord(char) - PRIVATE) if PRIVATE <= ord(char) < PRIVATE + 128 else char for char in text)


def _source(text: str) -> str:
    """Inside code a backslash is a backslash."""
    return "".join("\\" + chr(ord(char) - PRIVATE) if PRIVATE <= ord(char) < PRIVATE + 128 else char for char in text)


def parse_inline(text: str) -> list[dict]:
    if len(text) > LONGEST:
        return [inline(text)]
    parts = _inline(ESCAPED.sub(lambda match: chr(PRIVATE + ord(match.group(1))), text), {}, 0)
    return _merge([{**part, "text": _plain(part["text"])} for part in parts])


def _merge(parts: list[dict]) -> list[dict]:
    """Neighbours with the same marks are one fragment; empty fragments are none."""
    result = []
    for part in parts:
        if not part["text"]:
            continue
        if result and {**result[-1], "text": ""} == {**part, "text": ""}:
            result[-1] = {**part, "text": result[-1]["text"] + part["text"]}
        else:
            result.append(dict(part))
    return result or [inline("")]


def _raw(lines: list[str]) -> dict:
    return block("raw", [inline("\n".join(lines))])


def _group(lines: list[str]) -> list[tuple[dict, str]]:
    """Lines without an empty line between them, as blocks with their source."""
    text = "\n".join(lines)
    if all(line.startswith(">") for line in lines):
        inner = [re.sub(r"^> ?", "", line) for line in lines]
        if any(SPECIAL_START.match(line) or not line for line in inner) or _unknown("\n".join(inner)):
            return [(_raw(lines), text)]
        return [(block("quote", parse_inline("\n".join(inner))), text)]
    first = next((index for index, line in enumerate(lines) if ITEM.fullmatch(line) and not RULE.fullmatch(line)), None)
    if first:
        return _group(lines[:first]) + _group(lines[first:])
    if first == 0:
        items = [ITEM.fullmatch(line) for line in lines]
        numbers = [int(match.group(2)) for match in items if match and match.group(2)]
        plain = all(items) and not any(TASK.match(match.group(3)) or SPECIAL_START.match(match.group(3)) or _unknown(match.group(3)) for match in items)
        if not plain or numbers and numbers not in (list(range(1, len(items) + 1)), [1] * len(items)):
            return [(_raw(lines), text)]
        return [(block("item", parse_inline(match.group(3)), ordered=match.group(2) is not None), line) for match, line in zip(items, lines)]
    if _unknown(text) or any(SPECIAL_START.match(line) or RULE.fullmatch(line) for line in lines):
        return [(_raw(lines), text)]
    return [(block(children=parse_inline(text)), text)]


def _pieces(text: str, seconds: float = SECONDS) -> list[Piece]:
    lines, until = text.split("\n"), time.monotonic() + seconds
    found: list[tuple[dict, str, int, int]] = []  # block, source, first line, line after the last
    index = 0

    def add(blocks: list[tuple[dict, str]], start: int) -> None:
        for current, source in blocks:
            end = start + source.count("\n") + 1
            found.append((current, source, start, end))
            start = end

    if lines[0] == "---" and "---" in lines[1:]:
        index = lines.index("---", 1) + 1
        add([(_raw(lines[:index]), "\n".join(lines[:index]))], 0)
    while index < len(lines):
        start, line = index, lines[index]
        if not line.strip():
            index += 1
            continue
        if time.monotonic() > until:
            add([(_raw(lines[start:]), "\n".join(lines[start:]))], start)
            break
        fence, heading = FENCE.fullmatch(line), HEADING.fullmatch(line)
        if fence:
            closing = re.compile(rf"`{{{len(fence.group(1))},}}[ \t]*")
            end = next((number for number in range(index + 1, len(lines)) if closing.fullmatch(lines[number])), None)
            index = len(lines) if end is None else end + 1
            source, language = lines[start:index], fence.group(2).strip()
            known = end is not None and len(language) <= 40
            add([(block("code", [inline("\n".join(source[1:-1]), code=True)], language=language) if known else _raw(source), "\n".join(source))], start)
        elif heading and not _unknown(title := heading.group(2).rstrip(" \t")):
            index += 1
            add([(block("heading", parse_inline(title), level=len(heading.group(1))), line)], start)
        else:
            index += 1
            while index < len(lines) and lines[index].strip() and not FENCE.fullmatch(lines[index]) and not HEADING.fullmatch(lines[index]):
                index += 1
            add(_group(lines[start:index]), start)
    pieces = []
    for number, (current, source, _, end) in enumerate(found):
        following = found[number + 1][2] if number + 1 < len(found) else None
        pieces.append(Piece(current, source, "\n" + "".join(f"{line}\n" for line in lines[end:following]) if following is not None else ""))
    return pieces


def markdown_to_document(content: bytes, seconds: float = SECONDS) -> dict:
    bounded(content)
    return validate_document({"schema": 1, "blocks": [piece.block for piece in _pieces(decode(content), seconds)] or [block()]})


def _write_inline(part: dict, careful: bool) -> str:
    text = part["text"]
    if part.get("underline"):
        raise AppError(400, "unsupported_formatting", "Markdown has no underline; use DOCX or ODT for that.")
    if part.get("code"):
        longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
        text = f"`{text}`" if not longest else f"{'`' * (longest + 1)} {text} {'`' * (longest + 1)}"
    elif careful or _unknown(text):
        text = re.sub(r"([\\`*_~\[\]<!|^])", r"\\\1", text)
    # A mark may not touch a space on its inside: `** word**` is not bold.
    inner = text.strip(" \n")
    before, after = text[:len(text) - len(text.lstrip(" \n"))], text[len(text.rstrip(" \n")):] if inner else ""
    for mark, sign in (("strike", "~~"), ("italic", "_"), ("bold", "**")):
        if part.get(mark) and inner:
            inner = f"{sign}{inner}{sign}"
    if part.get("href"):
        inner = f"[{inner}]({part['href'].replace('(', '%28').replace(')', '%29').replace(' ', '%20')})"
    return f"{before}{inner}{after}"


def _running(children: list[dict]) -> str:
    """Fragments side by side. Backslashes only when the plain form would be read back as something else."""
    parts = _merge(children)
    text = "".join(_write_inline(part, False) for part in parts)
    return text if parse_inline(text) == parts else "".join(_write_inline(part, True) for part in parts)


def _write(current: dict, number: int) -> str:
    kind, plain = current["type"], "".join(part["text"] for part in current["children"])
    if kind == "raw":
        return plain
    if kind == "code":
        longest = max((len(run) for run in re.findall(r"`+", plain)), default=0)
        fence = "`" * max(3, longest + 1)
        return f"{fence}{current.get('language', '')}\n{plain}\n{fence}"
    text = _running(current["children"])
    if kind == "heading":
        return f"{'#' * current['level']} {text}".replace("\n", " ")
    if kind == "item":
        return (f"{number}. " if current["ordered"] else "- ") + text.strip("\n").replace("\n", " ")
    # An empty line inside a paragraph or quote would end it; four spaces in front would make it code.
    lines = [_as_text(line.lstrip()) for line in text.split("\n") if line.strip()]
    return "\n".join(f"> {line}" if kind == "quote" else line for line in lines)


def _as_text(line: str) -> str:
    """A line that would start a list, a heading or a rule gets a backslash in the right place."""
    if number := re.match(r"(\d+)([.)][ \t])", line):
        return f"{number.group(1)}\\{line[number.end(1):]}"
    return f"\\{line}" if SPECIAL_START.match(line) or RULE.fullmatch(line) or re.fullmatch(r"=+[ \t]*", line) else line


def _key(current: dict) -> str:
    return json.dumps({**current, "children": _merge(current["children"])}, sort_keys=True)


MOST_COMPARED = 4_000_000  # pairs of blocks; comparing many alike blocks costs both numbers multiplied


def document_to_markdown(document: dict, original: bytes | None = None) -> bytes:
    validate_document(document)
    text = decode(original) if original is not None else ""
    old, new = _pieces(text), document["blocks"]
    same = {}  # place in the new document -> the piece it was
    before, after = [_key(piece.block) for piece in old], [_key(current) for current in new]
    head = next((step for step, (one, other) in enumerate(zip(before, after)) if one != other), min(len(before), len(after)))
    tail = next((step for step, (one, other) in enumerate(zip(reversed(before[head:]), reversed(after[head:]))) if one != other), min(len(before), len(after)) - head)
    same |= {step: step for step in range(head)} | {len(after) - 1 - step: len(before) - 1 - step for step in range(tail)}
    middle = before[head:len(before) - tail], after[head:len(after) - tail]
    if len(middle[0]) * len(middle[1]) <= MOST_COMPARED:  # what changed in between is compared; a huge middle is written anew
        for start, place, size in SequenceMatcher(None, *middle, autojunk=False).get_matching_blocks():
            same |= {head + place + step: head + start + step for step in range(size)}
    if original is not None and (len(same) == len(new) == len(old) or not old and _key(new[0]) == _key(block()) and len(new) == 1):
        return original
    written, number, previous = [], 0, None
    for place, current in enumerate(new):
        ordered = current["type"] == "item" and current["ordered"]
        number = number + 1 if ordered else 0
        source = old[same[place]].source if place in same else _write(current, number)
        if ordered and place in same and not source.startswith("1"):
            source = re.sub(r"^\d+", str(number), source)  # an item before this one came or went
        if not source.strip():
            continue  # an empty paragraph has no form in Markdown
        if previous is not None:
            before = new[previous]
            if previous in same and place in same and same[place] == same[previous] + 1:
                written.append(old[same[previous]].after)
            else:
                both = before["type"] == current["type"] == "item" and before["ordered"] == current["ordered"]
                written.append("\n" if both else "\n\n")
        written.append(source)
        previous = place
    lead = text[:len(text) - len(text.lstrip())].rpartition("\n")
    tail = text[len(text.rstrip()):] if text.strip() else "\n"
    lead = lead[0] + lead[1] if old else ""
    if old and len(new) - 1 in same and same[len(new) - 1] == len(old) - 1:
        tail = text[text.rindex(old[-1].source) + len(old[-1].source):]
    return as_found(lead + "".join(written) + tail, original)
