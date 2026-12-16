"""What someone typed, as words to find and limits to respect. Ordinary text needs no special form."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import re

from .errors import AppError
from .fs import AUDIO_EXTENSIONS, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
from .kinds import IMAGES


DOCUMENTS = {".txt", ".md", ".markdown", ".docx", ".odt", ".pdf", ".doc", ".rtf"}
# User-language data: the words people may type after type: (English and Dutch, the languages of the interface).
TYPES = {
    "foto": IMAGE_EXTENSIONS, "afbeelding": IMAGE_EXTENSIONS, "picture": IMAGE_EXTENSIONS, "image": IMAGE_EXTENSIONS, "photo": IMAGE_EXTENSIONS,
    "audio": AUDIO_EXTENSIONS, "geluid": AUDIO_EXTENSIONS, "opname": AUDIO_EXTENSIONS,
    "video": VIDEO_EXTENSIONS, "film": VIDEO_EXTENSIONS,
    "document": DOCUMENTS, "doc": DOCUMENTS,
}
FOLDERS = {"map", "folder"}  # "map" is Dutch for folder: user-language input
PART = re.compile(r'"([^"]*)"|(\S+)')
YEAR = re.compile(r"(19[89]|20\d)\d")
# User-language data: month names people may type before a year, in Dutch and English.
MONTHS = {name: number for names in (
    ("januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"),
    ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"),
) for number, name in enumerate(names, 1)}
# Search operators, in English (type, before, after) and in Dutch (soort, voor, na): user-language input, kept on purpose.
FILTER = re.compile(r"(type|soort|voor|before|na|after):(.+)", re.IGNORECASE)


@dataclass(frozen=True)
class Period:
    year: int
    month: int | None = None

    @property
    def day(self) -> str:
        """The days of photos in this time, as a pattern."""
        return f"{self.year}-{self.month:02}-%" if self.month else f"{self.year}%"

    def condition(self, path: str = "entries.path") -> tuple[str, list]:
        """A photo is from when it was taken. Another file is from the time that its address tells, and otherwise from when
        it was last changed. `path`: the part of the address that counts; for someone with one folder, only what lies inside it."""
        images = f"entries.extension IN ({','.join(repr(extension) for extension in sorted(IMAGES))})"
        other, values = self._of_a_file()
        other = other.replace("entries.path", path)
        return f"(CASE WHEN {images} THEN entries.id IN (SELECT entry FROM taken WHERE day LIKE ?) ELSE {other} END)", [self.day, *values]

    def _of_a_file(self) -> tuple[str, list]:
        first, last = (datetime(self.year, self.month or 1, 1), datetime(self.year + (self.month or 12) // 12, (self.month or 12) % 12 + 1, 1))
        year, changed = f"%{self.year}%", "entries.modified >= ? AND entries.modified < ?"
        moments = [int(first.timestamp() * 1e9), int(last.timestamp() * 1e9)]
        dateless = "(entries.path NOT GLOB '*20[0-9][0-9]*' AND entries.path NOT GLOB '*19[89][0-9]*')"
        if self.month is None:
            return f"(entries.path LIKE ? OR ({dateless} AND {changed}))", [year, *moments]
        told = [f"%{self.year}{self.month:02}%", f"%{self.year}_{self.month:02}%", f"%{self.year}__{self.month:02}-%"]
        return f"(entries.path LIKE ? OR entries.path LIKE ? OR entries.path LIKE ? OR ((entries.path LIKE ? OR {dateless}) AND {changed}))", [*told, year, *moments]


@dataclass
class Query:
    words: list[str] = field(default_factory=list)
    extensions: set[str] | None = None
    folders_only: bool = False
    before: float | None = None
    after: float | None = None
    # "beach 2026", "birthday june 2024": the time that is meant, and the words that are left for what is meant.
    period: Period | None = None
    left_out: frozenset[str] = frozenset()  # kinds (kinds.py) that are not asked for
    plain: list[str] = field(default_factory=list)

    @property
    def filtered(self) -> bool:
        return self.folders_only or self.extensions is not None or self.before is not None or self.after is not None


def _moment(value: str, *, end: bool) -> float:
    """`2025`, `2025-03` or `2025-03-14`. `after:` a period means after its end."""
    if not re.fullmatch(r"\d{4}(-\d{1,2}){0,2}", value):
        raise AppError(400, "invalid_search", "Write a date as 2025, 2025-03 or 2025-03-14.")
    numbers = [int(part) for part in value.split("-")]
    try:
        year, month, day = (numbers + [1, 1])[:3]
        start = datetime(year, month, day)
        if not end:
            return start.timestamp()
        if len(numbers) == 1:
            return datetime(year + 1, 1, 1).timestamp()
        if len(numbers) == 2:
            return datetime(year + month // 12, month % 12 + 1, 1).timestamp()
        return start.timestamp() + 86400
    except (ValueError, OverflowError):
        raise AppError(400, "invalid_search", "That date does not exist.") from None


def parse(text: object) -> Query:
    if not isinstance(text, str) or not text.strip() or len(text) > 200 or "\x00" in text:
        raise AppError(400, "invalid_search", "Type at most 200 characters to search for.")
    query = Query()
    for quoted, word in PART.findall(text):
        match = FILTER.fullmatch(word) if word else None
        if not match:
            if quoted or word:
                query.words.append(quoted or word)
            continue
        name, value = match.group(1).lower(), match.group(2).lower()
        if name in {"voor", "before"}:
            query.before = _moment(value, end=False)
        elif name in {"na", "after"}:
            query.after = _moment(value, end=True)
        elif value in FOLDERS:
            query.folders_only = True
        else:
            query.extensions = TYPES.get(value, {f".{value.lstrip('.')}"})
    if not query.words and not query.filtered:
        raise AppError(400, "invalid_search", "Type something to search for.")
    _find_period(query)
    return query


def _find_period(query: Query) -> None:
    query.plain = list(query.words)
    places = [place for place, word in enumerate(query.words) if YEAR.fullmatch(word) and int(word) <= datetime.now().year + 1]
    if len(places) != 1:
        return
    place = places[0]
    month = MONTHS.get(query.words[place - 1].lower()) if place else None
    rest = query.words[:place - 1 if month else place] + query.words[place + 1:]
    if rest:  # a year on its own is searched for as it stands
        query.period, query.plain = Period(int(query.words[place]), month), rest
