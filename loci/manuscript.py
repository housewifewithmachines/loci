"""Reads a file and tells the press what to set: Markdown, documents, tables, code, logs and pictures."""

from __future__ import annotations

import base64
import csv
from datetime import datetime
from io import BytesIO, StringIO
import json
import re

import cairo
from markdown_it import MarkdownIt
from pygments.lexers import get_lexer_by_name, get_lexer_for_filename
from pygments.token import Comment, Keyword, Name, Number, Operator, String
from pygments.util import ClassNotFound

from .language import MONTHS, say
from .press import ANNOUNCED, MONO, MUTED, OUTER, Press, Rich, rich


SYNTAX = ((Comment, "#7a877f", "italic"), (Keyword, "#7a3f8f", "bold"), (String, "#3f7a4b", ""), (Number, "#a8622a", ""), (Name.Function, "#2a5f9e", ""),
          (Name.Class, "#2a5f9e", "bold"), (Name.Tag, "#2a5f9e", ""), (Name.Attribute, "#8a5a1d", ""), (Name.Decorator, "#8a5a1d", ""), (Operator.Word, "#7a3f8f", "bold"))
# Log levels to colour; FOUT and LET OP are the Dutch words for error and warning that logs may contain (user-language data).
LEVELS = ((re.compile(r"\b(ERROR|CRITICAL|FATAL|FAILED|FOUT)\b", re.I), "#b0392f"), (re.compile(r"\b(WARN(ING)?|LET OP)\b", re.I), "#a8622a"), (re.compile(r"\b(DEBUG|TRACE)\b", re.I), MUTED))


def without_markup(html: str) -> str:
    """The text of a piece of HTML, in one pass: a pattern for tags looks to the end again for every `<` that is not closed."""
    kept, place = [], 0
    while (start := html.find("<", place)) >= 0:
        kept.append(html[place:start])
        if html.startswith("<!--", start):
            end = html.find("-->", start + 4)
            place = len(html) if end < 0 else end + 3
        else:
            end = html.find(">", start + 1)
            if end < 0:
                kept.append(html[start:])
                place = len(html)
                break
            place = end + 1
    kept.append(html[place:])
    return "".join(kept)


OUTSIDE = re.compile(r"(https?|mailto):", re.I)
SHORTENED = re.compile(r"(?<!\w)['‘](?=(?:s|t|n|m|k|\d\d)\b(?!['’]))")  # an elision (’s, ’t, ’n: Dutch user text such as ’s avonds) or a year (’26)
MARKS = {"strong": "b", "em": "i", "s": "s"}
CODE_MARK = f'<span font_family="{MONO}" size="80%" font_features="lnum=1,onum=0,pnum=0">'
CONTENTS_FROM = 6
INDENT = 18.0


def highlighted(text: str, lexer) -> list[str]:
    """Lines of markup, coloured per word."""
    lines = [""]
    for kind, value in lexer.get_tokens(text):
        look = next(((shade, style) for parent, shade, style in SYNTAX if kind in parent), None)
        for number, part in enumerate(value.split("\n")):
            if number:
                lines.append("")
            if part:
                piece = rich(part.expandtabs(4)).markup
                if look:
                    extra = {"bold": ' weight="bold"', "italic": ' style="italic"', "": ""}[look[1]]
                    piece = f'<span foreground="{look[0]}"{extra}>{piece}</span>'
                lines[-1] += piece
    return lines[:-1] if len(lines) > 1 and not lines[-1] else lines


def plain_lines(text: str) -> list[str]:
    return [rich(line.expandtabs(4)).markup for line in text.rstrip("\n").split("\n")]


# ---- Markdown --------------------------------------------------------------------------------------------------------

def reader() -> MarkdownIt:
    """Curled quotes, as in print. Nothing else is replaced: two hyphens may be part of a command."""
    return MarkdownIt("commonmark", {"html": True, "typographer": True, "quotes": "“”‘’"}).enable(["table", "strikethrough", "smartquotes"])


def inline(token, deep: str) -> Rich:
    """The words of a paragraph. Only an address that leads somewhere from a PDF is underlined."""
    result, opened = Rich(), []
    for child in token.children or []:
        kind = child.type
        if kind == "text":
            # An address keeps figures of one height; in words they have the shape of the letters around them.
            result.add(SHORTENED.sub("’", child.content), *(('<span font_features="lnum=1,onum=0">', "</span>") if "://" in child.content else ()))
        elif kind in {"softbreak", "hardbreak"}:
            result.add(" " if kind == "softbreak" else "\n")
        elif kind == "code_inline":
            result.add(child.content, CODE_MARK, "</span>")
        elif kind == "link_open":
            address = child.attrGet("href") or ""
            opened.append((result.length, address))
            result.markup += f'<span foreground="{deep}"' + (' underline="single" underline_color="#c3ccc6">' if OUTSIDE.match(address) else ">")
        elif kind == "link_close":
            start, address = opened.pop()
            result.markup += "</span>"
            if OUTSIDE.match(address):
                result.links.append((start, result.length, address))
        elif kind == "image":
            result.add(f"[{child.content or 'afbeelding'}]", f'<span foreground="{MUTED}" style="italic">', "</span>")
        elif kind == "html_inline":
            if re.fullmatch(r"<br\s*/?>", child.content, re.I):
                result.add("\n")
        elif name := MARKS.get(kind.rsplit("_", 1)[0]):
            result.markup += f"<{name}>" if child.nesting == 1 else f"</{name}>"
    return result


class MarkdownSetter:
    def __init__(self, press: Press, pictures: dict[str, str]):
        self.press = press
        self.pictures = pictures
        self.opening = True  # nothing was set yet: a short first paragraph is the way in
        self.quotes: list[float] = []
        self.lists: list[dict] = []

    def set(self, text: str) -> None:
        self.tokens = reader().parse(text)
        self.place = 0
        while self.place < len(self.tokens):
            self.block()

    def block(self) -> None:
        press, token = self.press, self.tokens[self.place]
        self.place += 1
        kind = token.type
        if kind == "heading_open":
            follows = self.tokens[self.place + 2].type if self.place + 2 < len(self.tokens) else ""
            press.heading(inline(self.tokens[self.place], press.deep), int(token.tag[1]), keep=ANNOUNCED if follows in {"table_open", "fence"} else 0)
            self.place += 2
        elif kind == "paragraph_open":
            self.paragraph(self.tokens[self.place], tight=token.hidden)
            self.place += 2
        elif kind in {"bullet_list_open", "ordered_list_open"}:
            self.lists.append({"number": int(token.attrGet("start") or 1) if kind.startswith("ordered") else None})
            press.left += INDENT
        elif kind in {"bullet_list_close", "ordered_list_close"}:
            self.lists.pop()
            press.left -= INDENT
            if not self.lists and not any(follow.type == "blockquote_close" for follow in self.tokens[self.place:self.place + 1]):
                press.space(.5)
        elif kind == "list_item_open":
            self.item()
        elif kind == "blockquote_open":
            # In the column the bar hangs in the margin, so the words stay in line with the text around them.
            hangs = press.left == press.column and press.column > OUTER
            press.bars.append(press.left - 14 if hangs else press.left)
            self.quotes.append(0 if hangs else 14)
            press.left += self.quotes[-1]
        elif kind == "blockquote_close":
            press.left -= self.quotes.pop()
            press.bars.pop()
            press.space(.5)
        elif kind in {"fence", "code_block"}:
            language = token.info.split()[0] if token.info.strip() else ""
            press.code(self.source(token.content, language), label=language)
        elif kind == "hr":
            press.rule()
        elif kind == "table_open":
            self.table()
        elif kind == "html_block":
            visible = without_markup(token.content).strip()
            if visible:
                press.paragraph(rich(visible), shade=MUTED)

    def item(self) -> None:
        current = self.lists[-1]
        mark: str | bool = "•"
        if current["number"] is not None:
            mark = f"{current['number']}."
            current["number"] += 1
        # `- [ ]` is a task: the box is drawn and the characters go.
        follow = next((token for token in self.tokens[self.place:self.place + 2] if token.type == "inline"), None)
        if follow and follow.children and (task := re.match(r"\[([ xX])\]\s+", follow.children[0].content)):
            mark = task.group(1) != " "
            follow.children[0].content = follow.children[0].content[task.end():]
        self.press.marker(mark)

    def paragraph(self, token, *, tight: bool) -> None:
        shown = [child for child in token.children or [] if child.type == "image" and self.pictures.get(child.attrGet("src") or "")]
        if shown and all(child.type in {"image", "softbreak"} or not child.content.strip() for child in token.children):
            for child in shown:
                self.figure(child)
            return
        text = inline(token, self.press.deep)
        if not text.plain.strip():
            return
        opening, self.opening = self.opening and not self.lists and not self.press.bars, False
        if opening and 12 <= len(text.plain) <= 420:
            self.press.lead(text)
            return
        after = .5
        if self.press.bars:
            # The bar ends with the text, not with the white below it.
            after = .5 if self.tokens[self.place + 2].type != "blockquote_close" else 0
        elif self.lists and tight:
            # Short items follow each other like lines; long ones need a little air to be told apart.
            after = 0 if len(text.plain) < 78 else .25
        self.press.paragraph(text, after=after)

    def figure(self, token) -> None:
        self.opening = False
        try:
            image = picture(base64.b64decode(self.pictures[token.attrGet("src")]))
        except (OSError, ValueError):
            self.press.note(token.content or "This picture cannot be read.")
            return
        self.press.space(0, snap=True)
        self.press.picture(image, token.content)

    def source(self, text: str, language: str) -> list[str]:
        try:
            return highlighted(text.rstrip("\n"), get_lexer_by_name(language)) if language else plain_lines(text)
        except ClassNotFound:
            return plain_lines(text)

    def table(self) -> None:
        rows, aligns = [], []
        while (part := self.tokens[self.place]).type != "table_close":
            self.place += 1
            if part.type == "tr_open":
                rows.append([])
            elif part.type in {"th_open", "td_open"}:
                if part.type == "th_open":
                    aligns.append((part.attrGet("style") or "").removeprefix("text-align:"))
                rows[-1].append(inline(self.tokens[self.place], self.press.deep))
        self.place += 1
        # In a list a table uses the column again.
        self.press.space(.25)
        left, self.press.left = self.press.left, self.press.left if self.press.bars or self.press.balloon else self.press.column
        self.press.table(rows, aligns)
        self.press.left = left


def front_matter(text: str) -> tuple[list[list[str]], str]:
    """The block of settings some Markdown starts with, as pairs, and the text after it."""
    match = re.match(r"---\n(.*?)\n---[ \t]*\n", text, re.S)
    if not match:
        return [], text
    pairs = [line.split(":", 1) for line in match.group(1).split("\n") if re.match(r"\s*[\w-]+:\s*\S", line)]
    return [[name.strip(), value.strip().strip("\"'")] for name, value in pairs], text[match.end():]


def set_markdown(press: Press, text: str, name: str, details: str, pictures: dict[str, str]) -> None:
    pairs, body = front_matter(text)
    # The first title of the text is the title of the paper.
    title = re.match(r"\s*#[ \t]+(.+?)[ \t]*#*[ \t]*(?:\n|$)", body)
    if title:
        parsed = reader().parseInline(title.group(1))[0]
        press.masthead(inline(parsed, press.deep).plain, details)
        body = body[title.end():]
    else:
        press.masthead(name, details)
    if pairs:
        press.table([[rich(key), rich(value)] for key, value in pairs], head=False)
    MarkdownSetter(press, pictures).set(body)


# ---- a conversation --------------------------------------------------------------------------------------------------

def set_chat(press: Press, messages: list[dict], name: str, source: str, pictures: dict[str, str]) -> None:
    """`messages` as chats.py prepares them for paper: who, name, day, time, text, and what hangs on it."""
    press.masthead(name, source)
    day, speaker = None, None
    for item in messages:
        if item["day"] and item["day"] != day:
            day, speaker = item["day"], None
            press.day(day)
        own, text = item["who"] == "person", item["text"]
        shown = [image for image in (_picture_or_none(pictures.get(key)) for key in item["pictures"]) if image]
        small = " · ".join(item["things"])
        # As wide as the words ask for; a table, code or picture gets all the room there is.
        roomy = bool(re.search(r"^\s*(\||```|~~~|[-*+] |\d+[.)] |#)", text, re.M)) or bool(shown)
        width = 4000 if roomy else max(press.wish(rich(line).markup) for line in (text or small or "-").split("\n")) + 6
        press.space(.35 if speaker == item["who"] else 1.1)
        press.open_balloon(item["name"], "  ·  ".join(filter(None, (item["model"], item["time"]))), own=own, width=width, named=speaker != item["who"] or bool(item["model"]))
        if item["title"]:
            title = Rich()
            title.add(item["title"], "<b>", "</b>")
            press.paragraph(title, shade=press.deep)
        if text:
            setter = MarkdownSetter(press, {})
            setter.opening = False
            setter.set(text)
        for image in shown:
            press.picture(image)
        if small:
            press.note(small)
        press.close_balloon()
        speaker = item["who"]


def _picture_or_none(content: str | None) -> cairo.ImageSurface | None:
    try:
        return picture(base64.b64decode(content)) if content else None
    except (OSError, ValueError):
        return None


# ---- the other kinds -------------------------------------------------------------------------------------------------

def set_document(press: Press, document: dict, name: str, details: str) -> None:
    """The tree of blocks of the editor (model.py)."""
    blocks = list(document["blocks"])
    plain = lambda current: "".join(part["text"] for part in current["children"])
    if blocks[0]["type"] == "heading" and blocks[0]["level"] == 1:
        press.masthead(plain(blocks.pop(0)), details)
    else:
        press.masthead(name, details)
    number = 0
    for current in blocks:
        text = Rich()
        for part in current["children"]:
            opening = "".join(f"<{tag}>" for mark, tag in (("bold", "b"), ("italic", "i"), ("underline", "u"), ("strike", "s")) if part.get(mark))
            start = text.length
            if part.get("code"):
                text.add(part["text"], CODE_MARK, "</span>")
            else:
                text.add(part["text"], opening, "".join(f"</{tag[1:-1]}>" for tag in reversed(re.findall(r"<\w>", opening))))
            if part.get("href"):
                text.links.append((start, text.length, part["href"]))
        kind = current["type"]
        number = number + 1 if kind == "item" and current["ordered"] else 0
        if kind == "heading":
            press.heading(text, current["level"])
        elif kind in {"code", "raw"}:
            press.code(plain_lines(plain(current)))
        elif kind == "item":
            press.left += INDENT
            press.marker(f"{number}." if number else "•")
            press.paragraph(text, after=0 if len(text.plain) < 78 else .25)
            press.left -= INDENT
        elif kind == "quote":
            press.bars.append(press.left - 14)
            press.paragraph(text, after=0)
            press.bars.pop()
            press.space(.75)
        elif text.plain.strip():
            press.paragraph(text)
        else:
            press.space(.5)


def read_rows(text: str, extension: str) -> list[list[str]]:
    delimiter = "\t"
    if extension != ".tsv":
        try:
            delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ";" if text[:2000].count(";") > text[:2000].count(",") else ","
    return [row for row in csv.reader(StringIO(text), delimiter=delimiter) if any(cell.strip() for cell in row)]


def set_rows(press: Press, rows: list[list[str]], language: str) -> None:
    """A sheet as a table; with very many columns every row becomes a card."""
    number = re.compile(r"\s*[-+€$]?\s*[\d.,]+\s*%?\s*")
    if len(rows[0]) <= 14:
        values = [[row[place] for row in rows[1:] if place < len(row) and row[place].strip()] for place in range(len(rows[0]))]
        aligns = ["right" if column and all(number.fullmatch(value) for value in column) else "" for column in values]
        press.table([[rich(cell) for cell in row] for row in rows], aligns)
        return
    for count, row in enumerate(rows[1:], 1):
        press.heading(rich(f"{say('Row', language)} {count}"), 3)
        press.table([[rich(say("Column", language)), rich(say("Value", language))], *[[rich(head), rich(value)] for head, value in zip(rows[0], row) if value.strip()]])


def picture(content: bytes) -> cairo.ImageSurface:
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 200_000_000
    with Image.open(BytesIO(content)) as image:
        image.draft("RGB", (2400, 2400))
        upright = ImageOps.exif_transpose(image)
        upright.thumbnail((2400, 2400))
        data = BytesIO()
        upright.convert("RGBA").save(data, "PNG")
    data.seek(0)
    return cairo.ImageSurface.create_from_png(data)


def compose(press: Press, *, content: bytes, pictures: dict[str, str], document: dict | None, extension: str, name: str, modified: float | None, language: str, source: str, chat: list[dict] | None) -> None:
    moment = datetime.fromtimestamp(modified) if modified else None
    details = "  ·  ".join(part for part in (source or f"{name}{extension}", moment and f"{moment.day} {say(MONTHS[moment.month - 1], language)} {moment.year}") if part)
    if chat is not None:
        set_chat(press, chat, name, details, pictures)
        return
    if document is not None:
        set_document(press, document, name, details)
        return
    if extension in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        press.picture(picture(content))
        press.note(details)
        return
    text = content.decode("utf-8-sig").replace("\r\n", "\n")
    if extension in {".md", ".markdown"}:
        set_markdown(press, text, name, details, pictures)
        return
    press.masthead(name, details)
    if extension in {".csv", ".tsv"}:
        rows = read_rows(text, extension)
        if rows:
            set_rows(press, rows, language)
        return
    if extension == ".txt":
        for paragraph in re.split(r"\n{2,}", text.strip("\n")):
            press.paragraph(rich(paragraph))
        return
    if extension == ".log":
        lines = [(line, next((shade for pattern, shade in LEVELS if pattern.search(line)), None)) for line in text.rstrip("\n").split("\n")]
        press.code([f'<span foreground="{shade}">{rich(line).markup}</span>' if shade else rich(line).markup for line, shade in lines], size=7.4)
        return
    if extension == ".json":
        try:
            text = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        except ValueError:
            pass  # printed as it is
    try:
        lines = highlighted(text.rstrip("\n"), get_lexer_for_filename(f"x{extension}"))
    except ClassNotFound:
        lines = plain_lines(text)
    press.code(lines, numbers=True, size=7.8)


def wide(content: bytes, extension: str) -> bool:
    """A sheet with many columns is printed across the paper."""
    if extension not in {".csv", ".tsv"}:
        return False
    rows = read_rows(content.decode("utf-8-sig"), extension)
    return bool(rows) and 6 < len(rows[0]) <= 14


def typeset(*, content: bytes = b"", document: dict | None = None, extension: str = "", name: str, modified: float | None = None, theme: str = "saffron",
            pictures: dict[str, str] | None = None, language: str = "en", source: str = "", chat: list[dict] | None = None) -> bytes:
    options = {"content": content, "document": document, "extension": extension, "name": name, "modified": modified, "pictures": pictures or {}, "language": language, "source": source, "chat": chat}
    paper = {"landscape": wide(content, extension), "narrow": document is not None or extension in {".md", ".markdown", ".txt"}}
    press = Press(name, theme, **paper)
    compose(press, **options)
    chapters = [item for item in press.headings if item[0] <= 3]
    chapters = [item for item in chapters if item[0] <= min(level for level, _, _ in chapters) + 1]
    if len(chapters) < CONTENTS_FROM or press.page < 5 or len(chapters) > 80:
        if press.balloons:
            press = Press(name, theme, **paper, planned=press.balloons)
            compose(press, **options)
        return press.finish()
    # Set again with a table of contents; first measure how many pages that takes itself.
    trial = Press(name, theme, **paper, contents=chapters)
    compose(trial, **options)
    shift = trial.headings[0][2] - press.headings[0][2] if trial.headings else 1
    final = Press(name, theme, **paper, planned=trial.balloons, contents=[(level, text, page + shift) for level, text, page in
              ((item[0], item[1], item[2] - shift) for item in trial.headings if item[0] in {level for level, _, _ in chapters})])
    compose(final, **options)
    return final.finish()
