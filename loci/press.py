"""The printing press: sets text, lists, tables, code and pictures on A4 pages, with Pango and Cairo.

The page is designed as a page of a book. Everything stands on one grid of lines of `UNIT` points, so text keeps the same
beat whatever comes between. The column for reading is narrow enough to read; the wide margin beside it holds what helps
to find the way (numbers of sections, the language of code), and what needs the room (tables, long code) may use it.

It knows paper and nothing about file formats; `manuscript.py` reads a file and tells the press what to set. Both run in
a process of their own (`typeset.py`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
from io import BytesIO
import math
import re

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402 - the versions have to be chosen first


# The first of a row is what the page is designed for; the others are what a system may have instead.
SERIF = "Linux Libertine O, Libertinus Serif, Gentium Book Basic, Noto Serif, serif"
DISPLAY = "Linux Libertine Display O, Libertinus Serif Display, Linux Libertine O, Gentium Book Basic, Noto Serif, serif"
SANS = "Linux Biolinum O, Libertinus Sans, Lato, Noto Sans, sans"
MONO = "JetBrains Mono, Noto Sans Mono, DejaVu Sans Mono, monospace"
INK, MUTED, LINE, PAPER = "#1f2a26", "#66726b", "#d5dbd4", "#f6f7f3"
# deep colour for titles, bright colour for accents, tint for surfaces
THEMES = {
    "saffron": ("#173b33", "#d99a2b", "#faf3e3"), "coral": ("#6b362b", "#d9795a", "#fbefe9"), "sage": ("#3a4a2f", "#8ba65c", "#f1f5e8"),
    "blue": ("#1f3c52", "#4c8fbf", "#eaf2f8"), "lavender": ("#46305a", "#9a6fc0", "#f4eef9"), "graphite": ("#2b3034", "#9c8a67", "#f3f1ec"),
    "signature": ("#5e1f2a", "#e0566b", "#fbeef0"),  # on paper: the wine of the night, the neon as ink
}
A4 = (595.28, 841.89)
UNIT = 14.5              # the beat: one line of text
TOP, LINES = 74.0, 47    # where the grid starts, and how many lines a page has
OUTER, COLUMN = 66.0, 136.0  # the left edge of the paper's text area, and of the column for reading
RIGHT = 66.0
BODY = 11.8
BALLOON_PAD, BALLOON_SIDE, BALLOON_ROUND = 8.0, 14.0, 13.0
ANNOUNCED = 8            # lines that stay with the title or the sentence that announces them
BOOK_FIGURES, TABLE_FIGURES = "onum=1,pnum=1", "lnum=1,tnum=1"
NUMBERED = re.compile(r"(\d+(?:\.\d+)*|[A-Z])[.):]?\s+(?=\S)")


def colour(value: str) -> tuple[float, float, float]:
    return tuple(int(value[place:place + 2], 16) / 255 for place in (1, 3, 5))


@dataclass
class Rich:
    """Text with marks: Pango markup, and the places of links as byte offsets in the plain text."""
    markup: str = ""
    plain: str = ""
    links: list[tuple[int, int, str]] = field(default_factory=list)

    def add(self, text: str, opening: str = "", closing: str = "") -> None:
        # Characters that XML does not allow would make Pango refuse the whole paragraph.
        text = "".join(char if char in "\n\t" or ord(char) >= 32 else "�" for char in text)
        self.markup += opening + escape(text, quote=False) + closing
        self.plain += text

    @property
    def length(self) -> int:
        return len(self.plain.encode("utf-8"))


def rich(text: str) -> Rich:
    result = Rich()
    result.add(text)
    return result


@dataclass(frozen=True)
class Line:
    glyphs: object
    offset: float
    width: float
    layout: object  # a line is only valid while its layout exists


class Press:
    def __init__(self, title: str, theme: str = "saffron", *, landscape: bool = False, narrow: bool = True, contents: list | None = None, planned: list | None = None):
        """`narrow` keeps a column for reading; data and code use the whole width.

        `planned` are the `balloons` of an earlier run: what lies behind a text has to be drawn before it, and how high it
        becomes is only known afterwards."""
        self.deep, self.bright, self.tint = THEMES[theme]
        self.width, self.height = reversed(A4) if landscape else A4
        self.lines_on_page = int((self.height - TOP - 72) // UNIT) if landscape else LINES
        self.title = title
        self.result = BytesIO()
        self.surface = cairo.PDFSurface(self.result, self.width, self.height)
        self.surface.set_metadata(cairo.PDFMetadata.TITLE, title)
        self.surface.set_metadata(cairo.PDFMetadata.CREATOR, "Loci")
        self.context = cairo.Context(self.surface)
        self.page = 1
        self.y = TOP
        self.column = COLUMN if narrow else OUTER
        self.left, self.right = self.column, self.width - RIGHT
        self.headings: list[tuple[int, str, int]] = []
        self.contents = contents
        self.parents: list[tuple[int, int]] = [(0, cairo.PDF_OUTLINE_ROOT)]
        self.bars: list[float] = []  # the quotes we are in, as x positions
        self.section = ""
        self.bare = False  # a cover has no footer
        self.balloon: dict | None = None  # the one we are writing in
        self.balloons: list[tuple[float, float, bool, bool]] = []  # each piece: top, bottom, is it the first, is it the last
        self.planned = planned or []
        self.ink, self.white = 0.0, -1.0  # where the last thing ended, and where the white after it does
        self.announced = (0, 0.0)  # where a title or a colon ended; what follows there begins on that page

    # ---- pages and the grid --------------------------------------------------------------------------------------

    @property
    def bottom(self) -> float:
        return TOP + self.lines_on_page * UNIT - (BALLOON_PAD if self.balloon else 0)

    @property
    def room(self) -> float:
        return self.bottom - self.y + .01

    def finish(self) -> bytes:
        if self.y > TOP and not self.bare and not self.balloons and self.room >= UNIT:
            self._box(self.column, self.snapped(self.y) + 6, 5, 5, self.bright)  # the sign that this is the end
        self._footer()
        self.surface.finish()
        return self.result.getvalue()

    def new_page(self) -> None:
        if self.balloon:
            self._end_piece(last=False)
        self._footer()
        self.context.show_page()
        self.page += 1
        self.y = TOP
        self.bare = False
        if self.balloon:
            self._begin_piece(first=False)

    def need(self, height: float) -> None:
        if height > self.room and self.y > TOP:
            self.new_page()

    def announce(self) -> None:
        self.announced = (self.page, self.y)

    def whole(self, height: float, least: float) -> None:
        """Room for all of something small or the beginning of something large. What was announced is rather divided than moved."""
        page, y = self.announced
        follows = page == self.page and self.y - y < UNIT
        self.need(height if height < .34 * (self.bottom - TOP) and not follows else min(height, least))

    @staticmethod
    def snapped(y: float) -> float:
        return TOP + math.ceil((y - TOP) / UNIT - .02) * UNIT

    def space(self, lines: float, *, snap: bool = False) -> None:
        """White between two things, in lines; at the top of a page there is none. `snap` returns to the grid."""
        if self.y <= TOP or self.balloon and self.y <= self.balloon["start"]:
            return
        if self.y != self.white:
            self.ink = self.y
        target = self.y + lines * UNIT
        target = min(self.snapped(target) if snap else target, self.bottom)
        for x in self.bars:
            self._box(x, self.y, 1.6, target - self.y, self.bright)
        self.y = self.white = target

    def _footer(self) -> None:
        if self.bare:
            return
        y = self.height - 44
        self._show(self.layout(str(self.page), SANS, 9.5, 60, shade=self.deep, bold=True), OUTER, y)
        words = f"<span letter_spacing='300'>{escape(self.title)}</span>" + (f"<span foreground='{self.bright}'>  /  </span>{escape(self.section)}" if self.section and self.section != self.title else "")
        self._show(self.layout(words, SANS, 9, self.right - COLUMN, shade=MUTED, ellipsis=True, figures=BOOK_FIGURES), COLUMN, y + .4)

    # ---- drawing -------------------------------------------------------------------------------------------------

    def _box(self, x: float, y: float, width: float, height: float, fill: str, radius: float = 0) -> None:
        self.context.set_source_rgb(*colour(fill))
        self.context.new_path()
        if radius:
            for corner_x, corner_y, start in ((x + width - radius, y + radius, -90), (x + width - radius, y + height - radius, 0), (x + radius, y + height - radius, 90), (x + radius, y + radius, 180)):
                self.context.arc(corner_x, corner_y, radius, math.radians(start), math.radians(start + 90))
            self.context.close_path()
        else:
            self.context.rectangle(x, y, width, height)
        self.context.fill()

    def layout(self, markup: str, family: str, size: float, width: float, *, shade: str = INK, bold: bool = False, italic: bool = False,
               align=Pango.Alignment.LEFT, ellipsis: bool = False, hanging: float = 0, figures: str = TABLE_FIGURES):
        layout = PangoCairo.create_layout(self.context)
        description = Pango.FontDescription()
        description.set_family(family)
        description.set_absolute_size(size * Pango.SCALE)
        if bold:
            description.set_weight(Pango.Weight.SEMIBOLD if family is SANS else Pango.Weight.BOLD)
        if italic:
            description.set_style(Pango.Style.ITALIC)
        layout.set_font_description(description)
        layout.set_width(int(max(width, 8) * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_alignment(align)
        if hanging:
            layout.set_indent(int(-hanging * Pango.SCALE))
        if ellipsis:
            layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_markup(f'<span foreground="{shade}" font_features="{figures}">{markup}</span>', -1)
        return layout

    def _show(self, layout, x: float, y: float) -> None:
        self.context.move_to(x, y)
        PangoCairo.show_layout(self.context, layout)

    @staticmethod
    def lines(layout) -> list[Line]:
        result, walker = [], layout.get_iter()
        while True:
            _, logical = walker.get_line_extents()
            result.append(Line(walker.get_line_readonly(), logical.x / Pango.SCALE, logical.width / Pango.SCALE, layout))
            if not walker.next_line():
                return result

    def balanced(self, layout) -> list[Line]:
        """The lines of a title, about equally long."""
        lines, full = self.lines(layout), layout.get_width()
        if len(lines) > 1:
            layout.set_wrap(Pango.WrapMode.WORD)
            if max(line.width for line in self.lines(layout)) * Pango.SCALE > full:  # one word wider than the column
                layout.set_wrap(Pango.WrapMode.WORD_CHAR)
                return self.lines(layout)
            most, low, high = len(self.lines(layout)), full // 3, full
            while high - low > 2 * Pango.SCALE:
                middle = (low + high) // 2
                layout.set_width(middle)
                tried = self.lines(layout)
                fits = len(tried) <= most and max(line.width for line in tried) * Pango.SCALE <= middle
                low, high = (low, middle) if fits else (middle, high)
            layout.set_width(high)
            lines = self.lines(layout)
        return lines

    def paragraph_lines(self, layout) -> list[Line]:
        """The lines of a paragraph. One short word alone on the last line gets company from the line above."""
        lines, full = self.lines(layout), layout.get_width()
        if len(lines) > 1 and lines[-1].width < .13 * full / Pango.SCALE:
            for share in (.98, .96, .94, .92):
                layout.set_width(int(full * share))
                tighter = self.lines(layout)
                if len(tighter) == len(lines) and tighter[-1].width >= .18 * full / Pango.SCALE:
                    return tighter
            layout.set_width(full)
            lines = self.lines(layout)
        return lines

    def _line(self, line: Line, x: float, baseline: float, links: list, leading: float) -> None:
        """One line on its baseline, and the links that stand in it."""
        glyphs = line.glyphs
        self.context.move_to(x + line.offset, baseline)
        PangoCairo.show_layout_line(self.context, glyphs)
        for start, end, address in links:
            if end <= glyphs.start_index or start >= glyphs.start_index + glyphs.length:
                continue
            first = glyphs.index_to_x(max(start, glyphs.start_index), False) / Pango.SCALE
            last = glyphs.index_to_x(min(end, glyphs.start_index + glyphs.length), False) / Pango.SCALE
            target = address.replace("\\", "\\\\").replace("'", "\\'")
            self.context.tag_begin("Link", f"rect=[{x + line.offset + min(first, last):.2f} {baseline - .75 * leading:.2f} {abs(last - first):.2f} {leading:.2f}] uri='{target}'")
            self.context.tag_end("Link")

    def flow(self, lines: list[Line], x: float, links: list | None = None, *, leading: float = UNIT) -> None:
        """Lines over as many pages as they need, each exactly one `leading` further, and never one alone at the top or bottom."""
        index = 0
        while index < len(lines):
            fitting = min(len(lines) - index, int(self.room // leading))
            left = len(lines) - index - fitting
            if left:
                if left == 1 and fitting > 2:
                    fitting -= 1
                if fitting < min(2, len(lines)) and self.y > TOP:
                    self.new_page()
                    continue
                fitting = max(fitting, 1)
            for bar in self.bars:
                self._box(bar, self.y, 1.6, fitting * leading, self.bright)
            for line in lines[index:index + fitting]:
                self._line(line, x, self.y + .74 * leading, links or [], leading)
                self.y += leading
            index += fitting
            if index < len(lines):
                self.new_page()

    # ---- the opening ---------------------------------------------------------------------------------------------

    def masthead(self, title: str, details: str) -> None:
        """The title. A long document gets a cover with its contents; a short one starts at once."""
        if self.contents:
            self._cover(title, details)
            return
        if self.column > OUTER:
            self._box(OUTER, TOP + 3, self.column - OUTER - 18, 3, self.bright)
        else:
            self._box(OUTER, TOP - 14, 52, 3, self.bright)
        size = 34 if len(title) < 32 else 28 if len(title) < 70 else 22
        leading = UNIT * (2.5 if size > 30 else 2 if size > 24 else 2)
        for line in self.balanced(self.layout(self._whole(title), DISPLAY, size, self.right - self.left, shade=self.deep, figures=BOOK_FIGURES)):
            self._line(line, self.left, self.y + .72 * leading - 4, [], leading)
            self.y += leading
        self._details(details, self.left, MUTED)
        self.y = self.snapped(self.y + 1.5 * UNIT)

    @staticmethod
    def _whole(title: str) -> str:
        """A title does not break at a hyphen."""
        return escape(re.sub(r"(?<=\w)-(?=\w)", "\u2011", title))

    def _details(self, details: str, x: float, shade: str) -> None:
        if details:
            self._line(self.lines(self.layout(f"<span letter_spacing='250'>{escape(details)}</span>", SANS, 9.5, self.right - x, shade=shade, ellipsis=True, figures=BOOK_FIGURES))[0], x, self.y + 10.5, [], UNIT)
            self.y += UNIT

    def _cover(self, title: str, details: str) -> None:
        size = 44 if len(title) < 40 else 36 if len(title) < 80 else 28
        leading = size * 1.12
        lines = self.balanced(self.layout(self._whole(title), DISPLAY, size, self.right - self.left, shade="#ffffff", figures=BOOK_FIGURES))
        height = self.snapped(max(19 * UNIT, 8 * UNIT + len(lines) * leading)) + UNIT
        self._box(0, 0, self.width, height, self.deep)
        self._box(0, height, self.width, 5, self.bright)
        self.y = height - 4 * UNIT - len(lines) * leading
        for line in lines:
            self._line(line, self.left, self.y + .76 * leading, [], leading)
            self.y += leading
        self.y += 6
        self._details(details, self.left, self._mixed(self.deep, "#ffffff", .68))
        self.bare = True
        self.y = self.snapped(height + 2.5 * UNIT)
        lowest = min(item[0] for item in self.contents)
        for place, (level, text, page) in enumerate(self.contents):
            main = level == lowest
            if main and place:
                self.y += UNIT / 2
            self.need(UNIT * (2 if main else 1))
            number, words = self._numbered(text)
            face = {"family": SERIF, "size": BODY + 1} if main else {"family": SANS, "size": 10}
            shade = self.deep if main else MUTED
            baseline = self.y + .74 * UNIT
            if number:
                self._line(self.lines(self.layout(escape(number), SANS, 10, 60, shade=self.bright if main else MUTED, bold=main))[0], OUTER, baseline, [], UNIT)
            entry = self.lines(self.layout(escape(words), width=self.right - self.left - 46, shade=shade, ellipsis=True, figures=BOOK_FIGURES, **face))[0]
            self._line(entry, self.left, baseline, [], UNIT)
            self._line(self.lines(self.layout(str(page), SANS, 10, 40, shade=shade, align=Pango.Alignment.RIGHT, figures=TABLE_FIGURES))[0], self.right - 40, baseline, [], UNIT)
            self.context.tag_begin("Link", f"rect=[{OUTER:.2f} {self.y:.2f} {self.right - OUTER:.2f} {UNIT:.2f}] page={page} pos=[0 0]")
            self.context.tag_end("Link")
            self.y += UNIT
        self.new_page()

    @staticmethod
    def _mixed(first: str, second: str, share: float) -> str:
        return "#" + "".join(f"{round((a * (1 - share) + b * share) * 255):02x}" for a, b in zip(colour(first), colour(second)))

    def _numbered(self, text: str) -> tuple[str, str]:
        match = NUMBERED.match(text) if self.column > OUTER else None
        return (match.group(1), text[match.end():]) if match else ("", text)

    # ---- what a manuscript asks for ------------------------------------------------------------------------------

    def lead(self, text: Rich) -> None:
        """The first paragraph, when it is short enough to be the way in."""
        self.flow(self.paragraph_lines(self.layout(text.markup, SERIF, 14.6, self.right - self.left, shade=self.deep, figures=BOOK_FIGURES)), self.left, text.links, leading=1.35 * UNIT)
        self.space(.9, snap=True)

    def heading(self, text: Rich, level: int, *, keep: int = 0) -> None:
        """`keep` is how many lines of what follows have to be on the same page, when more than usual."""
        level = min(level, 4)
        family, size, leading, before, after, usual = {
            1: (DISPLAY, 25, 2, 3, .5, 5), 2: (SERIF, 19, 1.5, 2, .5, 4), 3: (SERIF, 14.2, 1.2, 1.2, .2, 3), 4: (SANS, 11.4, 1, .8, .1, 3)}[level]
        number, words = self._numbered(text.plain)
        links, markup = text.links, text.markup
        if number and markup.startswith(escape(text.plain[:len(text.plain) - len(words)], quote=False)):
            cut = len(text.plain) - len(words)
            markup, links = markup[len(escape(text.plain[:cut], quote=False)):], [(start - cut, end - cut, address) for start, end, address in links]
        else:
            number = ""
        lines = self.balanced(self.layout(markup, family, size, self.right - self.left, shade=self.deep, bold=level > 1, figures=BOOK_FIGURES))
        self.space(before, snap=True)
        self.need((len(lines) * leading + after + max(usual, keep)) * UNIT)
        if level < 3 and not self.bars and self.left == self.column and self.y > TOP:
            self._box(OUTER, self.y - .7 * UNIT, self.right - OUTER, .5, LINE)
            self._box(OUTER, self.y - .7 * UNIT - .5, 34, 1.5, self.bright)
        if not self.balloon:  # a title within a message is no chapter
            self._register(text.plain, level)
        if number:
            # On the same baseline, in the margin: the eye finds section 4.2 without reading.
            mark = self.lines(self.layout(escape(number), SANS, {1: 17, 2: 15}.get(level, 11), self.column - OUTER, shade=self.bright, bold=True))[0]
            self._line(mark, OUTER, self.y + .74 * leading * UNIT, [], UNIT)
        self.flow(lines, self.left, links, leading=leading * UNIT)
        self.y = self.y + after * UNIT if level > 2 else self.snapped(self.y + after * UNIT - 1)
        self.announce()

    def _register(self, text: str, level: int) -> None:
        """For the contents, the foot of the page, and the bookmarks of the reader."""
        self.headings.append((level, text, self.page))
        if level < 3:
            self.section = text
        while self.parents[-1][0] >= level:
            self.parents.pop()
        self.parents.append((level, self.surface.add_outline(self.parents[-1][1], text[:200] or "-", f"page={self.page} pos=[0 {max(0, self.y - 16):.1f}]", cairo.PDF_OUTLINE_FLAG_OPEN if level < 3 else 0)))

    def paragraph(self, text: Rich, *, shade: str = INK, after: float = .5, italic: bool = False) -> None:
        lines = self.paragraph_lines(self.layout(text.markup, SERIF, BODY, self.right - self.left, shade=shade, italic=italic, figures=BOOK_FIGURES))
        announces = text.plain.rstrip().endswith(":")
        if announces and len(lines) < 5:
            self.need((len(lines) + after + ANNOUNCED) * UNIT)
        self.flow(lines, self.left, text.links)
        self.space(after)
        if announces:
            self.announce()

    def note(self, text: str) -> None:
        """Small print below something."""
        self.flow(self.lines(self.layout(escape(text), SANS, 9.5, self.right - self.left, shade=MUTED, figures=BOOK_FIGURES)), self.left)
        self.space(.5, snap=True)

    def marker(self, mark: str | bool) -> None:
        """The sign in front of a list item; True and False are the box of a task."""
        self.need(2 * UNIT)  # `flow` moves a text that has less, and the sign would stay behind alone
        x, baseline = self.left, self.y + .74 * UNIT
        if isinstance(mark, bool):
            self._box(x - 15, baseline - 8, 8.6, 8.6, self.bright if mark else MUTED, 1.8)
            if mark:
                self.context.set_source_rgb(1, 1, 1)
                self.context.set_line_width(1.2)
                self.context.move_to(x - 13, baseline - 3.7)
                self.context.line_to(x - 11.4, baseline - 1.8)
                self.context.line_to(x - 8.4, baseline - 6)
                self.context.stroke()
            else:
                self._box(x - 14.3, baseline - 7.3, 7.2, 7.2, "#ffffff", 1.3)
        elif mark == "•":
            self.context.set_source_rgb(*colour(self.bright))
            self.context.new_path()  # an arc would draw a line from where the last text ended
            self.context.arc(x - 10, baseline - 3.4, 1.7, 0, 2 * math.pi)
            self.context.fill()
        else:
            line = self.lines(self.layout(escape(mark), SANS, 10.5, 60, shade=self.deep, bold=True, align=Pango.Alignment.RIGHT))[0]
            self._line(line, x - 66, baseline, [], UNIT)

    def rule(self) -> None:
        self.space(1, snap=True)
        self.need(2 * UNIT)
        for step in (-13, 0, 13):
            self.context.set_source_rgb(*colour(self.bright))
            self.context.new_path()
            self.context.arc((self.left + self.right) / 2 + step, self.y + 4, 1.4, 0, 2 * math.pi)
            self.context.fill()
        self.y += UNIT
        self.space(.5, snap=True)

    def code(self, lines: list[str], *, numbers: bool = False, size: float = 8.5, label: str = "") -> None:
        """Lines of markup in a fixed-width letter, on a panel. A long line continues a little further in."""
        leading, pad = UNIT * .86 if size > 8 else UNIT * .78, 9.0
        longest = max((len(re.sub(r"<[^>]*>", "", line)) for line in lines[:400]), default=0)
        # Code that does not fit the column takes the margin as well.
        wide = self.left == self.column and longest * size * .6 > self.right - self.left - 2 * pad
        left = OUTER if wide else self.left
        gutter = 8 + 4.6 * len(str(len(lines))) if numbers else 0
        x, width = left + pad + gutter, self.right - left - 2 * pad - gutter
        pending = []
        for number, markup in enumerate(lines, 1):
            for place, line in enumerate(self.lines(self.layout(markup or " ", MONO, size, width, hanging=14))):
                pending.append((line, number if numbers and not place else 0))
        total = len(pending) * leading + 2 * pad
        self.whole(total, min(4, len(pending)) * leading + 2 * pad)
        if label and not wide and self.left == self.column > OUTER:
            self._line(self.lines(self.layout(escape(label), SANS, 9, self.column - OUTER - 10, shade=MUTED, ellipsis=True))[0], OUTER, self.y + pad + .74 * leading, [], UNIT)
        while pending:
            fitting = min(len(pending), max(1, int((self.room - 2 * pad) // leading)))
            if 0 < len(pending) - fitting < 2 and fitting > 3:
                fitting -= 1
            height = fitting * leading + 2 * pad
            self._box(left, self.y, self.right - left, height, "#ffffff" if self.balloon else PAPER, 5)
            baseline = self.y + pad + .74 * leading
            for line, number in pending[:fitting]:
                if number:
                    self._line(self.lines(self.layout(str(number), MONO, size - 1.4, gutter - 8, shade="#a9b3ac", align=Pango.Alignment.RIGHT))[0], left + pad - 2, baseline, [], leading)
                self._line(line, x, baseline, [], leading)
                baseline += leading
            self.y += height
            pending = pending[fitting:]
            if pending:
                self.new_page()
        self.space(.5, snap=True)

    # ---- a conversation ------------------------------------------------------------------------------------------

    def day(self, text: str) -> None:
        """A new day in a conversation: in the middle, with a line on both sides."""
        self.space(1.5, snap=True)
        self.need(7 * UNIT)
        line = self.lines(self.layout(escape(text), SERIF, 12.4, self.right - self.left, shade=self.deep, italic=True, align=Pango.Alignment.CENTER, figures=BOOK_FIGURES))[0]
        side = (self.right - self.left - line.width) / 2 - 14
        for x in (self.left, self.right - side):
            self._box(x, self.y + .52 * UNIT, side, .5, LINE)
        self._line(line, self.left, self.y + .74 * UNIT, [], UNIT)
        self.headings.append((3, text, self.page))
        self.surface.add_outline(cairo.PDF_OUTLINE_ROOT, text, f"page={self.page} pos=[0 {max(0, self.y - 16):.1f}]", 0)
        self.section = text
        self.y += UNIT
        self.space(1, snap=True)

    def wish(self, markup: str) -> float:
        """How wide a text would be on lines of its own."""
        return max(line.width for line in self.lines(self.layout(markup, SERIF, BODY, 4000, figures=BOOK_FIGURES)))

    def open_balloon(self, name: str, time: str, *, own: bool, width: float, named: bool) -> None:
        """From here on everything is set in a balloon: on the right for the person, on the left for the one who answered."""
        self.need((5 if named else 4) * UNIT)
        full = self.right - self.left
        width = min(max(width + 2 * BALLOON_SIDE, 64), full * (.76 if own else .88))
        left = self.right - width if own else self.left
        if named:
            words = f"<b>{escape(name)}</b>" + (f"<span foreground='{MUTED}'>  {escape(time)}</span>" if time else "")
            label = self.lines(self.layout(words, SANS, 9.5, full, shade=self.deep, ellipsis=True, align=Pango.Alignment.RIGHT if own else Pango.Alignment.LEFT))[0]
            self._line(label, self.left - (BALLOON_SIDE if own else -BALLOON_SIDE), self.y + .66 * UNIT, [], UNIT)
            self.y += UNIT
        self.balloon = {"before": (self.left, self.right, self.column), "x": left, "width": width, "own": own, "start": 0.0}
        self.left, self.right, self.column = left + BALLOON_SIDE, left + width - BALLOON_SIDE, -1.0
        self._begin_piece(first=True)

    def close_balloon(self) -> None:
        if self.y == self.white:
            self.y = self.ink  # the white after the last paragraph is not part of it
        self._end_piece(last=True)
        self.left, self.right, self.column = self.balloon["before"]
        self.balloon = None
        self.white = -1.0

    def _begin_piece(self, *, first: bool) -> None:
        top, number = self.y, len(self.balloons)
        self.balloon["top"], self.balloon["first"] = top, first
        if number < len(self.planned):
            _, bottom, _, last = self.planned[number]
            own, x, width = self.balloon["own"], self.balloon["x"], self.balloon["width"]
            fill = self.tint if own else PAPER
            self._box(x, top, width, bottom - top, fill, min(BALLOON_ROUND, (bottom - top) / 2))
            # Where it goes on over the page it is cut straight, and the corner nearest to the one who speaks is sharp.
            if not first:
                self._box(x, top, width, min(BALLOON_ROUND, bottom - top), fill)
            if not last:
                self._box(x, bottom - BALLOON_ROUND, width, BALLOON_ROUND, fill)
            else:
                self._box(x + width - BALLOON_ROUND if own else x, bottom - BALLOON_ROUND, BALLOON_ROUND, BALLOON_ROUND, fill, 2)
        self.y = top + BALLOON_PAD
        self.balloon["start"] = self.y + .01

    def _end_piece(self, *, last: bool) -> None:
        self.y += BALLOON_PAD
        self.balloons.append((self.balloon["top"], self.y, self.balloon["first"], last))

    # ---- tables --------------------------------------------------------------------------------------------------

    def table(self, rows: list[list[Rich]], aligns: list[str] | None = None, *, head: bool = True) -> None:
        """Three rules and white, as a printed table. The head comes back on every page; columns get the width their text asks for."""
        count = max(len(row) for row in rows)
        rows = [row + [Rich()] * (count - len(row)) for row in rows]
        size = 10.6 if count < 6 else 9.4 if count < 9 else 7.8
        leading, pad, gap = size * 1.27, 4.4, 14.0 if count < 6 else 9.0
        natural, least = self._measure(rows, size, gap, head)
        column = self.right - self.left
        # A table that is comfortable in the column stays there; otherwise it takes the margin as well.
        left = OUTER if sum(natural) > column and self.left == self.column and not self.bars else self.left
        total = self.right - left
        widths = self._columns(natural, least, total)
        if aligns and len(aligns) == count and aligns[-1] == "right" and sum(natural) < total:
            # Figures stay near each other; a last column at the far edge would be read against nothing.
            extra = min((total - sum(natural)) / count, 36)
            widths = [width + extra for width in natural]
            total = sum(widths)
        ways = {"center": Pango.Alignment.CENTER, "right": Pango.Alignment.RIGHT}
        # A first column of short names is how a reader finds the row.
        names = count > 1 and sum(len(row[0].plain) for row in rows[1:] or rows) / max(1, len(rows) - 1) < 34

        def cells(row: list[Rich], is_head: bool) -> list[list[Line]]:
            result = []
            for place, (cell, width) in enumerate(zip(row, widths)):
                align = ways.get(aligns[place] if aligns and place < len(aligns) else "", Pango.Alignment.LEFT)
                last = place == count - 1
                layout = self.layout(cell.markup, SANS, size, width - (0 if last else gap), shade=self.deep if is_head or (names and place == 0) else INK, bold=is_head or (names and place == 0), align=align)
                result.append(self.lines(layout) if cell.plain else [])
            return result

        def height_of(lines: list[list[Line]]) -> float:
            return max(1, *(len(column_lines) for column_lines in lines)) * leading + 2 * pad

        def draw(row: list[Rich], lines: list[list[Line]], *, last: bool) -> None:
            """A row, over more pages when it is taller than what is left and too tall to move."""
            while True:
                height = height_of(lines)
                if height > self.room and height <= .4 * (self.bottom - TOP):
                    again()
                fitting = max(1, int((self.room - 2 * pad) // leading))
                shown = [column_lines[:fitting] for column_lines in lines]
                x = left
                for column_lines, width, cell in zip(shown, widths, row):
                    for number, line in enumerate(column_lines):
                        self._line(line, x, self.y + pad + (number + .76) * leading, cell.links, leading)
                    x += width
                self.y += height_of(shown)
                lines = [column_lines[fitting:] for column_lines in lines]
                if not any(lines):
                    break
                again()
            self._box(left, self.y, total, .9 if last else .4, self.deep if last else LINE)

        def top() -> None:
            self._box(left, self.y, total, .9, self.deep)
            if head:
                lines = cells(rows[0], True)
                x = left
                for column_lines, width, cell in zip(lines, widths, rows[0]):
                    for number, line in enumerate(column_lines):
                        self._line(line, x, self.y + pad + (number + .76) * leading, cell.links, leading)
                    x += width
                self.y += height_of(lines)
                self._box(left, self.y, total, .6, self.bright)

        def again() -> None:
            self._box(left, self.y, total, .4, LINE)
            self.new_page()
            top()

        body = [(row, cells(row, False)) for row in rows[1 if head else 0:]] if len(rows) < 60 else None
        if body is not None:
            whole = sum(height_of(lines) for _, lines in body) + 2 * leading
            self.whole(whole, 7 * leading)
        else:
            self.need(7 * leading)
        self.y += 2
        top()
        remaining = rows[1 if head else 0:]
        for number, row in enumerate(remaining):
            if number and number == len(remaining) - 2:
                # The last row does not go to the next page alone.
                both = sum(height_of(body[place][1] if body is not None else cells(remaining[place], False)) for place in (number, number + 1))
                if self.room < both < .4 * (self.bottom - TOP):
                    again()
            draw(row, body[number][1] if body is not None else cells(row, False), last=number == len(remaining) - 1)
        self.space(.9, snap=True)

    def _measure(self, rows: list[list[Rich]], size: float, gap: float, head: bool) -> tuple[list[float], list[float]]:
        """For every column the width on one line, and the width of its longest word."""
        count = len(rows[0])
        natural, least = [0.0] * count, [0.0] * count
        for number, row in enumerate(rows[:200]):
            for place, cell in enumerate(row):
                layout = self.layout(cell.markup, SANS, size, 4000, bold=(head and not number) or place == 0)
                natural[place] = max(natural[place], layout.get_extents()[1].width / Pango.SCALE + gap + 1)
                layout.set_width(1)
                layout.set_wrap(Pango.WrapMode.WORD)
                least[place] = max(least[place], min(layout.get_extents()[1].width / Pango.SCALE + gap + 1, 170.0))
        return natural, least

    @staticmethod
    def _columns(natural: list[float], least: list[float], total: float) -> list[float]:
        if sum(natural) <= total:
            # The white goes to the last column, so the names and what is said about them stay together.
            spare = total - sum(natural)
            return [width + min(spare / len(natural), 24) for width in natural[:-1]] + [natural[-1] + spare - sum(min(spare / len(natural), 24) for _ in natural[:-1])]
        if sum(least) >= total:
            return [width * total / sum(least) for width in least]
        # The square root keeps one very long column from taking everything. Nobody gets more than it can use.
        wish = [width - low for width, low in zip(natural, least)]
        widths, spare = list(least), total - sum(least)
        for _ in range(6):
            open_places = [place for place in range(len(wish)) if widths[place] < natural[place] - .5]
            weight = sum(wish[place] ** .5 for place in open_places)
            if spare < .5 or not weight:
                break
            for place in open_places:
                extra = min(spare * wish[place] ** .5 / weight, natural[place] - widths[place])
                widths[place] += extra
            spare = total - sum(widths)
        widths[-1] += max(0, total - sum(widths))
        return widths

    # ---- pictures ------------------------------------------------------------------------------------------------

    def picture(self, image: cairo.ImageSurface, caption: str = "") -> None:
        """As large as the page allows, and never larger than it is sharp. A wide one takes the margin as well."""
        width, height = image.get_width(), image.get_height()
        left = OUTER if self.left == self.column and width * .5 > self.right - self.left else self.left
        below = UNIT * (2 if caption else .5)
        scale = min((self.right - left) / width, (.62 * (self.bottom - TOP) if caption else self.bottom - TOP - below) / height, .75)
        self.need(height * scale + below)
        self.context.save()
        self.context.translate(left, self.y)
        self.context.scale(scale, scale)
        self.context.set_source_surface(image)
        self.context.paint()
        self.context.restore()
        self.y = min(self.y + height * scale, self.bottom)
        self.space(.4)
        if caption:
            self.note(caption)
        else:
            self.space(.5, snap=True)
