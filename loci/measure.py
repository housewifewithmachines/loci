"""How well does search find things back? Measured on the owner's own files: `python3 -m loci measure`.

Nobody has to think of questions. People name the folder of their photos after what is on them, so the name is the
question, and the photos in it are the right answer; the same for documents, with the name of the file. Not every name
says what is on a picture ("Phone", "Summer"), so the numbers are low, and they are not a mark. They are there to
compare: before and after a change, or one model with another.

A name that is the question finds its answer by its letters, and then it measures nothing. So every number here is made
so that the name cannot help, and each says what it can show:

- photos, by meaning: the album's name asked of the model, which only ever saw the pixels. How well the model links
  words to pictures. Not: how the photos stand among the rest.
- documents, by meaning: the file's name asked of the model. The model read every text with its name above it, so the
  files that are asked about are read once more without it, on the copy (`reread`, at most REREAD pieces); and so are
  the texts (chats and saved pages too) whose name holds a word of a question as a whole word, or their name would help
  them instead; a word in more than COMMON names singles out none and is left out of that. How well the model finds a
  text by what it is about, among the documents (a chat or a saved page is another kind on the screen, and takes no
  place here; but the bar of what is shown, NEAR_BEST of the best fit, is set by the best piece of the kinds and files
  the question can return (visible files, kinds switched off left out), as on the screen). Not: texts too long to be read again within REREAD, or questions with too many other files named alike;
  those are left out and counted apart.
- photos and documents, as seen: the same questions, both ways of searching together (Finder.ranked), on the screen as
  the browser arranges it (with several kinds only the few of each it shows: the rest is behind "All N"), without the kinds the owner switched off, after the texts above were read again. The search
  by words looks only inside files (no names, no folders, no words under three letters, which only match names), and
  the kind that comes first is chosen as if no file had a name; "first" is the kind of photos and documents that stands
  first on the screen, so a result of one kind is led by that kind. How the order and the first kind (Application._leading)
  serve a question about what something is. Not: how well a name that is typed is found; that is a matter of letters,
  and it always works.
- a rare word inside: a word of six letters or more that stands in at most RARE documents and in no name or folder. It
  is found by its letters for sure; what it shows is where those files stand among photos and texts that merely fit,
  and whether documents come first. Not: anything about the model. At most CANDIDATES words are tried.
- a question about nothing you have (NOTHING, made up): how many texts and pictures without a day search by meaning
  shows, and how many of those texts are long. A question whose subject words stand anywhere in the archive is not
  asked (counted): then something shown may be right. Not: how often that hides a right answer.
- MRR, nDCG@10, and capped recall at 5 and 12: the right ones among the first k, divided by min(k, how many are right)
  (not recall, which divides by how many are right: an album of 300 would score at most 5/300).
- how well the right answers fit, by meaning (the median height, in standard deviations above a question about anything):
  on EmbeddingGemma 2, which the order of search was tuned on (tests/bench.py), it lies around 4. A model far from that
  is not served well by the fixed numbers in meaning.py; this is where that shows.

The model has to answer before anything is counted, and be the one that read the files. One that stops answering on
the way gives no numbers at all, rather than zeros that look like a result. Files it has not read yet are counted and
said first: the numbers are about the rest, and change once it has read them. A sort without questions says so. No name
ends it: a name longer than the search box takes, a question with nothing left to look for, or one the search cannot
take for any other reason, is skipped and counted, and the rest is measured. A text that opens with its own name (a
title) is read again without it, and left out of "as seen", where the title would find it by its letters.

It works on a copy of the index, changes nothing, and prints and keeps numbers only: no name, no question, no path."""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
import math
from pathlib import Path
import random
import re
import sqlite3
import statistics
import tempfile
import time

from .app import Application
from .config import load_config
from .index import folded
from .kinds import sort_of
from . import meaning as searching
from .models import Unavailable
from .query import Query


FEWEST, MOST_QUESTIONS, SCREEN = 5, 250, 12  # photos in a folder before it counts; questions of each sort; results on a first screen
REREAD = 3000  # pieces read once more without the name of their file: a few minutes for a model on a CPU
REREAD_PHOTOS = 1000  # the same, for texts named like an album that is asked about: a budget of their own
COMMON = 25  # a word in more names than this singles out no file: those names are not read again for it
RARE, LONG, LONGEST = 3, 6, 40  # a rare word stands in at most so many files, and has from LONG to LONGEST letters
CANDIDATES = 3000  # words tried as a rare word at most: on an archive where nothing is rare, the search would never end
WORD = re.compile(r"[^\W\d_]{3,}")
LETTERS = re.compile(r"[^\W\d_]+")
# What the search box took (query.parse) until 17/12; it takes more now (query.LONGEST), but questions stay as they were,
# so that the numbers of a measurement before and after can be compared.
TYPED = 200
# What the first screen holds of each kind when there are several, and in which order; as static/app.js kinds() shows it.
ON_SCREEN = {"folders": 2, "photos": 12, "documents": 8}
AFTER = ("chats", "web")
# The kinds the browser leaves out of a search unless someone switches them on (static/settings.js, find_*).
SWITCHED_OFF = {"web"}
KINDS = ("photos", "images", "documents", "chats", "web", "folders")
# User-language data: questions about things hardly anyone keeps files about, in English and Dutch, each with the words
# that say what it is about. What search by meaning shows for them is what it shows for a question about nothing, on
# this archive; unless the archive has one of those words somewhere (a name or a text): then the question is not asked.
NOTHING = [("the mating dance of the blue-footed booby", "booby"), ("regels van onderwaterhockey", "onderwaterhockey"), ("Byzantine tax law in the ninth century", "Byzantine"),
           ("vleesetende planten kweken op Mars", "vleesetende"), ("tuning a theremin", "theremin"), ("Mongoolse keelzang", "keelzang"),
           ("competitive cheese rolling", "cheese"), ("de roep van de kwak", "kwak"), ("how to shoe a camel", "camel"), ("ijsbeeldhouwen in Harbin", "ijsbeeldhouwen Harbin"),
           ("glassblowing in Murano", "glassblowing Murano"), ("Tibetaanse zandmandala", "zandmandala mandala"), ("underwater basket weaving", "basket"),
           ("de mestkever en zijn mestbal", "mestkever mestbal"), ("the rules of curling", "curling"), ("trombone", "trombone"), ("kameelpaard", "kameelpaard giraffe"),
           ("origami", "origami")]
LONG_FILE = 40  # pieces: a file this long is counted apart, because its best piece is the best of many


def screen(rows: list[dict], first: str) -> list[dict]:
    """The results as someone sees them. One kind: the list, page after page. Several kinds: folders, then the kind that
    leads, the other, and the rest, each a few, and nothing more: the browser hides the rest behind "All N" (app.js
    kinds()), so a right answer there is not on the screen, and the list can be shorter than five or twelve."""
    kinds = {row["sort"] for row in rows}
    if len(kinds) < 2:
        return rows
    kinds = ("photos", "documents", "images")
    order = ["folders", *((first,) if first in kinds else ()), *(kind for kind in kinds if kind != first), *AFTER]
    return [row for kind in order for row in [row for row in rows if row["sort"] == kind][:ON_SCREEN.get(kind, 6)]]


def ahead(shown: list[dict]) -> str | None:
    """Photos or documents: whichever of the two a person sees first, None when neither is there. The kind _leading
    chooses only counts when it is in the result: a kind alone leads (on the screen there is nothing to arrange then),
    and a kind that is not there leads nothing."""
    return next((row["sort"] for row in shown if row["sort"] in ("photos", "documents")), None)


def marks(good: list[bool], right: int) -> dict:
    """MRR, nDCG@10 and capped recall at 5 and 12 of one list. `good`: which places hold a right answer; `right`: how many
    there are. Capped recall at k (R_cap@k, as in BEIR) is the right ones in the first k divided by min(k, right): not
    recall, which divides by `right` and would give an album of three hundred photos at most 5/300; for one right answer
    it is whether it stands in the first k. Before round 4 the keys were recall5 and recall12, with the same numbers."""
    first = good.index(True) + 1 if True in good else None
    ideal = sum(1 / math.log2(place + 2) for place in range(min(right, 10)))
    return {"mrr": 1 / first if first else 0.0, "ndcg10": sum(1 / math.log2(place + 2) for place, hit in enumerate(good[:10]) if hit) / ideal if ideal else 0.0,
            "rcap5": sum(good[:5]) / min(right, 5) if right else 0.0, "rcap12": sum(good[:12]) / min(right, 12) if right else 0.0}


def averaged(many: list[dict]) -> dict:
    return {key: round(statistics.fmean(item[key] for item in many), 3) for key in many[0]} if many else {}


def words_of(name: str) -> str:
    """The words of a name, without the numbers, dates and signs around them. Nothing for what is only a sign, as IMG."""
    found = WORD.findall(name)
    if not any(len(word) > 3 for word in found) and len(found) < 2:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s'’&-]|[\d_]+", " ", name)).strip(" -&")


def _copied(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    reading, writing = sqlite3.connect(f"file:{source}?mode=ro", uri=True), sqlite3.connect(target)
    try:
        reading.backup(writing)
    finally:
        reading.close()
        writing.close()


def _hidden(path: str) -> bool:
    return any(part.startswith(".") for part in path.split("/"))


def questions(reader: sqlite3.Connection) -> tuple[list[tuple[str, set[bytes]]], list[tuple[str, set[int]]]]:
    """(words, the right answers) for photos and for documents. A photo is known by its numbers, because a copy of it in
    another folder is just as right. Nothing from hidden folders: a search does not show those."""
    folders: dict[tuple[str, str], list[bytes]] = {}
    for root, path, vector in reader.execute("SELECT entries.root, entries.path, pieces.vector FROM taken JOIN entries ON entries.id=taken.entry JOIN pieces ON pieces.entry=entries.id WHERE taken.day<>''"):
        if not _hidden(path):
            folders.setdefault((root, path.rpartition("/")[0]), []).append(vector)
    photos: dict[str, set[bytes]] = {}
    for (_, folder), vectors in folders.items():
        words = words_of(folder.rpartition("/")[2])
        if words and len(vectors) >= FEWEST:
            photos.setdefault(words, set()).update(vectors)
    documents: dict[str, set[int]] = {}
    for entry, name, path in _documents(reader):
        words = words_of(Path(name).stem)
        if words.count(" ") >= 1 and not _hidden(path):  # one word is too little to know a document by
            documents.setdefault(words, set()).add(entry)
    draw = random.Random(1)  # the same questions every time, as long as the files are the same
    pick = lambda found: draw.sample(sorted(found.items()), min(len(found), MOST_QUESTIONS))  # noqa: E731
    return pick(photos), pick(documents)


def _documents(reader: sqlite3.Connection) -> list[tuple[int, str, str]]:
    """(entry, name, path) of the texts the model read that are documents on the screen: no saved web page, no chat."""
    rows = reader.execute("SELECT entries.id, entries.name, entries.path, entries.extension, EXISTS (SELECT 1 FROM chats WHERE chats.entry=entries.id AND chat=1) AS chat "
                          "FROM entries WHERE entries.id IN (SELECT entry FROM pieces WHERE passage<>'') ORDER BY entries.id")
    return [(row[0], row[1], row[2]) for row in rows if sort_of(row[3], False, bool(row[4]), False) == "documents"]


def rare_words(application: Application, places) -> list[tuple[str, set[int]]]:
    """(a word, the documents that hold it) for words that stand in a few documents only, and in no name or folder. One
    document at a time, and first a count that stops at RARE + 1, so a common word costs next to nothing."""
    reader, index = application.index.reader, application.index
    documents = [(entry, path) for entry, _, path in _documents(reader) if not _hidden(path)]
    draw, found, asked = random.Random(2), {}, set()
    for entry, _ in draw.sample(documents, len(documents)):
        if len(found) >= MOST_QUESTIONS or len(asked) >= CANDIDATES:
            break
        text = reader.execute("SELECT group_concat(passage, ' ') FROM pieces WHERE entry=?", (entry,)).fetchone()[0] or ""
        for word in list(dict.fromkeys(word.lower() for word in WORD.findall(text) if LONG <= len(word) <= LONGEST))[:20]:
            if word in asked or len(asked) >= CANDIDATES:
                continue
            asked.add(word)
            try:  # a word the search cannot take is no candidate; it never ends the measurement
                several = reader.execute("SELECT count(*) FROM (SELECT 1 FROM words WHERE words MATCH ? LIMIT ?)", (f'"{word}"', RARE + 1)).fetchone()[0]
                if not 0 < several <= RARE:
                    continue
                anywhere = index.search(word, places=places, show_hidden=False, limit=RARE + 1, around=False)
                undo = _by_text_only(application)
                try:
                    inside = index.search(word, places=places, show_hidden=False, limit=RARE + 1, around=False)
                finally:
                    undo()
            except Exception:
                continue
            hits = {hit["entry"] for hit in anywhere}
            if (0 < len(anywhere) <= RARE and entry in hits and all(hit["sort"] == "documents" for hit in anywhere) and {hit["entry"] for hit in inside} == hits
                    and not any(folded(word) in folded(hit["path"]) for hit in anywhere)):  # in no name and no folder
                found[word] = hits
                break
    return sorted(found.items())


def _summary(places: list[int | None], share: list[float], seconds: list[float]) -> dict:
    """`places`: where the first right answer stood, from 1; None when it was not found."""
    asked = len(places) or 1
    return {
        "questions": len(places), "first": round(sum(place == 1 for place in places) / asked, 3), "first_five": round(sum(place is not None and place <= 5 for place in places) / asked, 3),
        "first_screen": round(sum(place is not None and place <= SCREEN for place in places) / asked, 3), "right_on_first_screen": round(statistics.fmean(share), 3) if share else 0,
        "found_at_all": round(sum(place is not None for place in places) / asked, 3),
        "seconds_median": round(statistics.median(seconds), 3) if seconds else 0, "seconds_most": round(max(seconds), 3) if seconds else 0,
    }


def _by_text_only(application: Application):
    """Search by words as if the name and the folder were not known: only the text inside a file counts."""
    index = application.index

    def match(words, places):
        return " AND ".join('{content} : "' + word.replace('"', '""') + '"' for word in words)

    index._match = match
    return lambda: delattr(index, "_match")


def _inside(words: str) -> str:
    """The question without the words under three letters: those are looked for in names only."""
    return " ".join(word for word in words.split() if len(word) >= 3)


def _opening(passage: str, name: str) -> int:
    """How many characters at the start of a text repeat its name ("# Green forest notes" above the notes), or 0. That
    is the name all the same, and it would find the text for the name."""
    wanted = [folded(word) for word in LETTERS.findall(name)]  # numbers (a date before the name) do not count, on either side
    found = list(LETTERS.finditer(passage[:4 * len(name) + 40]))
    if not wanted or [folded(match.group()) for match in found[:len(wanted)]] != wanted:
        return 0
    return found[len(wanted) - 1].end()


class Asked:
    """The model service, counting how often it was asked and how often it did not answer; another model that answers at
    the address on the way (`name` is the one that read the files) does not answer."""

    def __init__(self, service, name: str):
        self.service, self.name, self.asked, self.failed, self.other = service, name, 0, 0, False

    def __getattr__(self, name):
        return getattr(self.service, name)

    def vectors(self, kind, items, *more, **named):
        self.asked += 1
        try:
            if self.service.about()["name"] != self.name:
                self.other = True
                raise Unavailable("another model")
            made = self.service.vectors(kind, items, *more, **named)
        except Unavailable:
            self.failed += 1
            raise
        self.failed += any(vector is None for vector in made)
        return made


class Silent(Exception):
    """The model did not answer, or another one did."""


def _answering(application: Application) -> tuple[Asked, str]:
    meaning = application.meaning
    active = meaning.active
    service = meaning.services.get(active["id"])
    if service is None:
        raise Silent("the model that read the files is no longer in the configuration")
    try:
        name = service.about()["name"]
        answer = service.vectors("question", ["hello"], 30, size=meaning._size(active))
    except Unavailable:
        raise Silent("the model does not answer") from None
    if name != active["name"]:
        raise Silent("another model answers at that address than the one that read the files")
    if meaning.state == "changed" or not answer or answer[0] is None:
        raise Silent("the model does not answer")
    asked = Asked(service, name)
    meaning.services = {**meaning.services, active["id"]: asked}
    return asked, name


def _switched_off(application: Application) -> frozenset[str]:
    settings = application.store.settings(application.accounts.owner().id)
    return frozenset(kind for kind in KINDS if not settings.get(f"find_{kind}", kind not in SWITCHED_OFF))


def _measurable(words: str, right: set, opened: set) -> bool:
    """Can this be asked at all: something left to type, and no right answer that opens with its own name (that would be
    found by the name after all), and not longer than TYPED. What the search refuses is skipped where it is refused."""
    return bool(words.strip()) and len(words) <= TYPED and not right & opened


def _seen(application: Application, places, left_out, sort: str, asked, is_right, *, without_names: bool, opened: frozenset = frozenset()) -> tuple[dict, int]:
    """What a person sees for these questions: both ways of searching together, arranged on the screen as the browser
    does. `without_names`: words only inside files, and no file is chosen first for its name. And how many results came
    by meaning from folders that are not read. A question that cannot be asked, or that the search cannot take, is
    skipped and counted; the others go on."""
    lists, leading, closed, skipped = [], [], 0, 0
    undo = _by_text_only(application) if without_names else (lambda: None)
    try:
        for words, right in asked:
            words = _inside(words) if without_names else words
            if not _measurable(words, right, opened):
                skipped += 1
                continue
            try:
                rows = application.finder.ranked(words, places=places, show_hidden=False, left_out=left_out)
                # The file's own name goes; a folder's name is what the browser shows of it, and an album to _leading.
                nameless = [{**row, "path": row["path"].rpartition("/")[0] + "/"} if row["sort"] != "folders" else row for row in rows] if without_names else rows
                first = application._leading(nameless, application.index.parsed(words))
                shown = screen(rows, first)
                good = [is_right(row, right) for row in shown]
                shut = sum(row["by"] == "meaning" and application.reading.level(row["root"], row["path"].rpartition("/")[0]) != "all" for row in rows)
            except Unavailable:
                raise
            except Exception:  # whatever one name does to the search (signs, a script, a length) costs that question only
                skipped += 1
                continue
            leading.append(ahead(shown) == sort)  # nothing at all is not the right kind first
            lists.append(marks(good, max(len(right), sum(good))))  # copies of one photo each count
            closed += shut
    finally:
        undo()
    if not lists:
        return {"questions": 0, "skipped": skipped}, closed
    return {"questions": len(lists), "skipped": skipped, **averaged(lists), "leading_right": round(sum(leading) / len(leading), 3)}, closed


def _by_meaning(application: Application, places, left_out, sort: str, asked, is_right) -> tuple[dict, int]:
    """Only the model: Meaning.search, photos or texts, without the kinds the owner switched off (as seen does). For
    documents, only documents: a chat or a saved page is another kind on the screen, and would take places before the
    right document. The bar of what is shown (NEAR_BEST) is set by the best piece of what this question can return:
    visible photos and documents, not switched-off chats or saved pages."""
    meaning, where, share, seconds, heights, closed, skipped = application.meaning, [], [], [], [], 0, 0
    left_out = left_out | {"chats", "web"} if sort == "documents" else left_out
    meaning.search("warming up", Query(left_out=left_out), places, False)  # the first search loads the index: not a question's time
    for words, right in asked:
        try:
            started = time.perf_counter()
            found = meaning.search(words, Query(left_out=left_out), places, False)
            took = time.perf_counter() - started
            rows = (found[0] if sort == "photos" else found[2]) if found else []
            shut = sum(application.reading.level(row["root"], row["path"].rpartition("/")[0]) != "all" for row in rows)
            good = [is_right(row, right) for row in rows]
        except Unavailable:
            raise
        except Exception:  # as in _seen: one question, not the whole measurement
            skipped += 1
            continue
        seconds.append(took)
        closed += shut
        where.append(good.index(True) + 1 if True in good else None)
        share.append(sum(good[:SCREEN]) / min(SCREEN, len(right)))
        heights += [rows[good.index(True)]["height"]] if True in good else []
    # Of the right answers that were found at all: those that fit too little to be shown are not in it.
    return {**_summary(where, share, seconds), "skipped": skipped, "height_right": round(statistics.median(heights), 2) if heights else None}, closed


def _nothing(application: Application, places, left_out) -> dict:
    """What search by meaning shows for questions about nothing in particular (NOTHING): every text and picture without a
    day it shows is unexpected, and wrong unless the archive holds the subject in other words. A question whose own
    words stand anywhere in the archive (a name or a text, found by the search by words) is not asked, and counted. How
    many are shown, and how many of the texts are long files. It grows with the size of the archive: a fixed FAINT lets
    through a fixed share of the wrong ones. Photos are left out: they are always shown, the best first, and are judged
    by how they stand (PICTURE_DROP), not by FAINT. What the search by words adds is not counted: for these questions
    there is none (that is how they are chosen)."""
    meaning, index = application.meaning, application.index
    texts, pictures, long, skipped, present = [], [], 0, 0, 0
    for words, about in NOTHING:
        try:
            if any(index.search(word, places=places, show_hidden=True, limit=1, around=False) for word in about.split()):
                present += 1
                continue
            found = meaning.search(words, Query(left_out=left_out), places, False)
        except Unavailable:
            raise
        except Exception:
            skipped += 1
            continue
        shown = found[2] if found else []
        texts.append(len(shown))
        pictures.append(len(found[1]) if found else 0)
        for row in shown:
            long += index.reader.execute("SELECT count(*) FROM pieces WHERE entry=?", (row["entry"],)).fetchone()[0] > LONG_FILE
    if not texts:
        return {"questions": 0, "skipped": skipped, "present": present}
    return {"questions": len(texts), "skipped": skipped, "present": present, "with_a_text": round(sum(count > 0 for count in texts) / len(texts), 3), "texts_median": statistics.median(texts),
            "texts_most": max(texts), "texts_long": round(long / max(sum(texts), 1), 3), "pictures_median": statistics.median(pictures), "pictures_most": max(pictures)}


def _texts(reader: sqlite3.Connection) -> dict[int, str]:
    """The stem of the name of every text the model read: documents, chats and saved pages alike."""
    return {row[0]: Path(row[1]).stem for row in reader.execute("SELECT id, name FROM entries WHERE id IN (SELECT entry FROM pieces WHERE passage<>'')")}


def _reread(application: Application, documents: list[tuple[str, set[int]]], photos: list[tuple[str, set[bytes]]]) -> tuple[list, list, dict, frozenset]:
    """Read texts once more without their name, on the copy: the files that are asked about, and every text (a chat and
    a saved page too) whose name holds a word of the question as a whole word, so that no name helps an answer or
    another file. A word in more than COMMON names is left out of that: it singles out no file ("the", "notes"). A text
    that opens with its own name (a title above it) is read without that opening too. Documents within REREAD pieces,
    the photos' questions within REREAD_PHOTOS of their own. The questions that can be measured, documents and photos;
    what was read and why questions were left out (counted); and the files that opened with their name."""
    from .meaning import packed

    meaning, index = application.meaning, application.index
    active = meaning.active
    service, done, opened, bare = meaning.services[active["id"]], set(), set(), set()
    stems = _texts(index.reader)
    named: dict[str, set[int]] = {}
    for entry, stem in stems.items():
        for word in {folded(word) for word in LETTERS.findall(stem)}:
            named.setdefault(word, set()).add(entry)
    counted = {"reread": 0, "too_long": 0, "crowded": 0, "photos_crowded": 0}

    def others(words: str) -> set[int]:
        found = set()
        for word in {folded(word) for word in WORD.findall(words)}:
            if len(named.get(word, ())) <= COMMON:
                found |= named.get(word, set())
        return found

    def pieces_of(entries: set[int]) -> list[dict]:
        entries = sorted(entries - done)
        return [dict(row) for start in range(0, len(entries), 500) for row in index.reader.execute(
            f"SELECT id, entry, passage FROM pieces WHERE entry IN ({','.join('?' * len(entries[start:start + 500]))}) AND passage<>'' ORDER BY id", entries[start:start + 500]).fetchall()]

    def again(rows: list[dict]) -> None:
        first = set()
        for row in rows:
            if row["entry"] not in first:  # the first piece of each file is where a title stands
                first.add(row["entry"])
                cut = _opening(row["passage"], stems.get(row["entry"], ""))
                if cut:
                    opened.add(row["entry"])
                    row["passage"] = row["passage"][cut:].strip(" \t\n.:-–—#*=_|")
        bare.update(row["entry"] for row in rows if not row["passage"])  # nothing but its name: it cannot be asked about
        rows = [row for row in rows if row["passage"]]
        made = []
        for start in range(0, len(rows), 16):
            some = rows[start:start + 16]
            made += zip(some, service.vectors("text", [row["passage"] for row in some], size=meaning._size(active)))
        changed = [(numbers, row["id"]) for row, vector in made if vector is not None and (numbers := packed(vector))]
        if len(changed) < len(rows):  # a piece the model gave nothing for would keep its name: no number rather than a wrong one
            raise Unavailable("answer")
        with index.lock, index.writer:
            index.writer.executemany("UPDATE pieces SET vector=? WHERE id=?", changed)
        counted["reread"] += len(rows)

    kept_documents, used = [], 0
    for words, right in documents:
        own = pieces_of(right)
        if used + len(own) > REREAD:
            counted["too_long"] += 1  # the right answer alone does not fit in what is left
            continue
        rest = pieces_of(others(words) - right)
        if used + len(own) + len(rest) > REREAD:
            counted["crowded"] += 1  # too many other files carry a word of it in their name
            continue
        again(own + rest)
        used += len(own) + len(rest)
        done.update(row["entry"] for row in own + rest)
        kept_documents.append((words, right))
    kept_photos, used = [], 0
    for words, right in photos:
        rest = pieces_of(others(words))
        if used + len(rest) > REREAD_PHOTOS:
            counted["photos_crowded"] += 1
            continue
        again(rest)
        used += len(rest)
        done.update(row["entry"] for row in rest)
        kept_photos.append((words, right))
    meaning.forget_numbers()
    counted["bare"] = sum(bool(right & bare) for _, right in kept_documents)
    return [(words, right) for words, right in kept_documents if not right & bare], kept_photos, counted, frozenset(opened)


def measured(application: Application) -> dict:
    reader = application.index.reader
    asked, name = _answering(application)
    desk = application.desk(application.accounts.owner())
    places = [(scope, scope.folder) for scope in desk.scopes]
    left_out = _switched_off(application)
    vectors = {}

    def vector(entry: int) -> bytes | None:
        if entry not in vectors:
            found = reader.execute("SELECT vector FROM pieces WHERE entry=? LIMIT 1", (entry,)).fetchone()
            vectors[entry] = found[0] if found else None
        return vectors[entry]

    photo = lambda row, right: row["sort"] == "photos" and vector(row["entry"]) in right  # noqa: E731
    document = lambda row, right: row["entry"] in right  # noqa: E731
    result = {"model": name, "files": reader.execute("SELECT count(*) FROM meaning WHERE state='done'").fetchone()[0], "unread": unread(application)}
    photos, documents = questions(reader)
    result["too_long"] = sum(len(words) > TYPED for words, _ in (*photos, *documents))  # names no one can type as a question
    photos, documents = [(words, right) for words, right in photos if len(words) <= TYPED], [(words, right) for words, right in documents if len(words) <= TYPED]
    try:
        result.update(_all(application, places, left_out, photos, documents, photo, document))
        # Also on a Loci from before (round 3: one floor for word matches, set by the pictures; round 5: each kind its own).
        if hasattr(application.meaning, "tails"):
            tails = application.meaning.tails()
            result["picture_tail"], result["text_tail"] = (None if tails.get(kind) is None else round(tails[kind], 2) for kind in ("photos", "documents"))
            result["word_bonus"] = None if result["text_tail"] is None else round(result["text_tail"] + searching.ABOVE, 2)
        elif hasattr(application.meaning, "picture_tail"):
            tail = application.meaning.picture_tail()
            result["picture_tail"] = None if tail is None else round(tail, 2)
            result["word_bonus"] = searching.WORDS if tail is None else round(max(searching.WORDS, tail + searching.ABOVE_PICTURES), 2)
    except Unavailable:
        asked.failed += 1
    if asked.other:
        raise Silent("another model answered on the way than the one that read the files; these would be no numbers")
    if asked.failed:
        raise Silent(f"the model did not answer {asked.failed} of {asked.asked} times; these would be no numbers")
    return result


def unread(application: Application) -> int:
    """The files the model is to read and has not read yet (the copy is paused and reads nothing): what is measured is
    about the others. The same files Meaning._round would read next."""
    meaning = application.meaning
    wanted = meaning._texts_sql()
    if "image" in meaning.active["kinds"]:
        wanted = f"({wanted} OR {meaning._pictures_sql()})"
    return application.index.reader.execute(
        "SELECT count(*) FROM entries LEFT JOIN meaning ON meaning.entry=entries.id "
        f"WHERE meaning.entry IS NULL AND entries.reads=1 AND entries.is_dir=0 AND {wanted}").fetchone()[0]


def _all(application: Application, places, left_out, photos, documents, photo, document) -> dict:
    result, closed = {}, 0
    result["nothing"] = _nothing(application, places, left_out)  # before any text is read again: the index as it is
    result["photos"], counted = _by_meaning(application, places, left_out, "photos", photos, photo)  # pictures: no name to take away
    result["photos"]["asked"] = len(photos)
    closed += counted
    result["words_inside"], counted = _seen(application, places, left_out, "documents", rare_words(application, places), document, without_names=False)
    closed += counted
    # From here on the copy has texts read without their names: those asked about, and those whose name holds a word asked.
    kept_documents, seen_photos, read, opened = _reread(application, documents, photos)
    result["photos"]["seen"], counted = _seen(application, places, left_out, "photos", seen_photos, photo, without_names=True)
    result["photos"]["seen"]["crowded"] = read["photos_crowded"]
    closed += counted
    result["documents"], counted = _by_meaning(application, places, left_out, "documents", kept_documents, document)
    result["documents"]["asked"], result["documents"]["not_read_again"] = len(documents), read["too_long"]
    result["documents"]["crowded"], result["documents"]["bare"] = read["crowded"], read["bare"]
    closed += counted
    result["documents"]["reread"], result["documents"]["opened_with_name"] = read["reread"], len(opened)
    # A text that opens with its own name is found by those words of its text: as seen, that would be the name again.
    result["documents"]["seen"], counted = _seen(application, places, left_out, "documents", kept_documents, document, without_names=True, opened=opened)
    result["from_closed_folders"] = closed + counted  # has to be 0
    return result


def compared(now: dict, before: dict) -> list[str]:
    lines = [f"model: answered and the one that read the files; {now['files']} files read"]
    if now.get("unread"):  # a result kept before this was counted has no number for it
        lines.append(f"NOT READ YET by the model: {now['unread']} files; these numbers leave them out. Measure again when it is done.")
    if now.get("too_long"):
        lines.append(f"names longer than one can type ({TYPED} characters), not asked: {now['too_long']}")

    def line(label: str, value, then, indent: int = 2) -> None:
        lines.append(f"{' ' * indent}{label:<{40 - indent}}{value:>7.3f}" + (f"   was {then:.3f}" if isinstance(then, (int, float)) else ""))

    seen = (("mrr", "MRR"), ("ndcg10", "nDCG@10"), ("rcap5", "capped recall@5"), ("rcap12", "capped recall@12"))
    for sort, title in (("photos", "photos, the name of the album"), ("documents", "documents, the name of the file, read without it")):
        part, earlier = now[sort], before.get(sort, {})
        if not part.get("asked", part.get("questions")):
            lines.append(f"{sort}: no questions ({title})")
            continue
        lines.append(f"{sort}: {part['questions']} questions ({title})")
        if sort == "documents":
            lines.append(f"  {'pieces read again without the name':<38}{part['reread']:>7}")
            lines.append(f"  {'too long to read again, not asked':<38}{part.get('not_read_again', 0):>7}")
            lines.append(f"  {'other names alike too many, not asked':<38}{part.get('crowded', 0):>7}")
            lines.append(f"  {'only a title, not asked':<38}{part.get('bare', 0):>7}")
            lines.append(f"  {'texts that open with their own name':<38}{part.get('opened_with_name', 0):>7}")
        if part.get("skipped"):
            lines.append(f"  {'skipped: the search could not take them':<38}{part['skipped']:>7}")
        if not part["questions"]:
            continue
        lines.append("  by meaning alone:")
        for key, label in (("first", "right answer first"), ("first_five", "in the first five"), ("first_screen", f"in the first {SCREEN}"), ("right_on_first_screen", f"capped recall@{SCREEN}"),
                           ("found_at_all", "found at all"), ("seconds_median", "seconds, usually"), ("seconds_most", "seconds, at most")):
            line(label, part[key], earlier.get(key), 4)
        if part.get("height_right") is not None:
            line("fit of a right answer (about 4)", part["height_right"], earlier.get("height_right"), 4)
        if part["seen"].get("crowded"):
            lines.append(f"  as seen, other names alike too many to read again, not asked: {part['seen']['crowded']}")
        if part["seen"].get("skipped"):
            lines.append(f"  as seen, skipped (nothing left to type, or the text opens with its name): {part['seen']['skipped']}")
        if not part["seen"].get("questions"):
            lines.append("  as seen: no questions left")
            continue
        lines.append(f"  as seen, words and meaning together, no name known: {part['seen']['questions']} questions")
        for key, label in (*seen, ("leading_right", f"{sort} first on the screen")):
            line(label, part["seen"][key], earlier.get("seen", {}).get(key), 4)
    inside, earlier = now["words_inside"], before.get("words_inside", {})
    if inside.get("skipped"):
        lines.append(f"a rare word inside a document, skipped: {inside['skipped']}")
    if not inside.get("questions"):
        lines.append("a rare word inside a document: no questions")
    else:
        lines.append(f"a rare word inside a document: {inside['questions']} questions (found by its letters; where does it stand)")
        for key, label in (*seen, ("leading_right", "documents first on the screen")):
            line(label, inside[key], earlier.get(key), 4)
    nothing, earlier = now.get("nothing", {}), before.get("nothing", {})
    if nothing.get("present"):
        lines.append(f"a question about nothing you have: not asked, the archive has its words: {nothing['present']}")
    if nothing.get("skipped"):
        lines.append(f"a question about nothing you have, skipped: {nothing['skipped']}")
    if nothing.get("questions"):
        lines.append(f"a question about nothing you have: {nothing['questions']} made-up questions (what meaning shows is unexpected, and wrong unless you have it in other words)")
        for key, label in (("with_a_text", "share that shows a text"), ("texts_median", "texts shown, usually"), ("texts_most", "texts shown, at most"),
                           ("texts_long", f"share of those of over {LONG_FILE} pieces"), ("pictures_median", "pictures without a day, usually"), ("pictures_most", "pictures without a day, at most")):
            line(label, nothing[key], earlier.get(key), 4)
    if now.get("picture_tail") is not None:
        line("best photo for a question about anything", now["picture_tail"], before.get("picture_tail"), 0)
    if now.get("text_tail") is not None:
        line("best document for a question about anything", now["text_tail"], before.get("text_tail"), 0)
    if now.get("word_bonus") is not None:  # round 3 and 4: over every kind; from round 5: among the documents only
        line("so a document found by words counts", now["word_bonus"], before.get("word_bonus"), 0)
    lines.append(f"from folders that are closed: {now['from_closed_folders']} (has to be 0)")
    return lines


def main(arguments: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="python -m loci measure", description="How well search finds your own photos and documents back. Prints numbers only.")
    parser.add_argument("--config", type=Path, help="Path to the JSON configuration; otherwise LOCI_CONFIG")
    parser.add_argument("--compare", type=Path, help="A result that was kept before")
    parser.add_argument("--keep", type=Path, help="Where to keep this result")
    chosen = parser.parse_args(arguments)
    config = load_config(chosen.config)
    cache = config.cache_dir or config.data_dir
    with tempfile.TemporaryDirectory(prefix="measure-", dir=cache) as folder:
        state, index = Path(folder) / "state", Path(folder) / "cache"
        _copied(config.data_dir / "loci.db", state / "loci.db")
        _copied(cache / "search.db", index / "search.db")
        with sqlite3.connect(state / "loci.db") as copy:
            for table in ("journal", "trash"):  # Loci tidies both up when it starts; that is for the real one to do
                copy.execute(f"DELETE FROM {table}")
        copy.close()
        application = Application(replace(config, data_dir=state, cache_dir=index, witness=None, roots={name: replace(root, writable=False) for name, root in config.roots.items()}), still=True)
        try:
            if not application.meaning.active:
                parser.error("search by meaning is off; there is nothing to measure")
            result = measured(application)
        except Silent as silent:
            parser.error(str(silent))
        finally:
            application.close()
    before = json.loads(chosen.compare.read_text(encoding="utf-8")) if chosen.compare else {}
    print("\n".join(compared(result, before)))
    if chosen.keep:
        chosen.keep.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
