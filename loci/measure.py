"""How well does search by meaning find things back? Measured on the owner's own files: `python3 -m loci measure`.

Nobody has to think of questions. People name the folder of their photos after what is on them, so the name is the
question, and the photos in it are the right answer. The name itself does not help: only the meaning is asked. The same
for documents, with the name of the file. Not every name says what is on a picture ("Phone", "Summer"), so the numbers are
low, and they are not a mark. They are there to compare: before and after a change, or one model with another.

It works on a copy of the index, changes nothing, and prints and keeps numbers only: no name, no question, no path."""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import random
import re
import sqlite3
import statistics
import tempfile
import time

from .app import Application
from .config import load_config
from .query import Query


FEWEST, MOST_QUESTIONS, SCREEN = 5, 250, 12  # photos in a folder before it counts; questions of each sort; results on a first screen
WORD = re.compile(r"[^\W\d_]{3,}")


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


def questions(reader: sqlite3.Connection) -> tuple[list[tuple[str, set[bytes]]], list[tuple[str, set[int]]]]:
    """(words, the right answers) for photos and for documents. A photo is known by its numbers, because a copy of it in
    another folder is just as right."""
    folders: dict[tuple[str, str], list[bytes]] = {}
    for root, path, vector in reader.execute("SELECT entries.root, entries.path, pieces.vector FROM taken JOIN entries ON entries.id=taken.entry JOIN pieces ON pieces.entry=entries.id WHERE taken.day<>''"):
        folders.setdefault((root, path.rpartition("/")[0]), []).append(vector)
    photos: dict[str, set[bytes]] = {}
    for (_, folder), vectors in folders.items():
        words = words_of(folder.rpartition("/")[2])
        if words and len(vectors) >= FEWEST:
            photos.setdefault(words, set()).update(vectors)
    documents: dict[str, set[int]] = {}
    for entry, name in reader.execute("SELECT DISTINCT entries.id, entries.name FROM pieces JOIN entries ON entries.id=pieces.entry WHERE pieces.passage<>''"):
        words = words_of(Path(name).stem)
        if words.count(" ") >= 1:  # one word is too little to know a document by
            documents.setdefault(words, set()).add(entry)
    draw = random.Random(1)  # the same questions every time, as long as the files are the same
    pick = lambda found: draw.sample(sorted(found.items()), min(len(found), MOST_QUESTIONS))  # noqa: E731
    return pick(photos), pick(documents)


def _summary(places: list[int | None], share: list[float], seconds: list[float]) -> dict:
    """`places`: where the first right answer stood, from 1; None when it was not found."""
    asked = len(places) or 1
    return {
        "questions": len(places), "first": round(sum(place == 1 for place in places) / asked, 3), "first_five": round(sum(place is not None and place <= 5 for place in places) / asked, 3),
        "first_screen": round(sum(place is not None and place <= SCREEN for place in places) / asked, 3), "right_on_first_screen": round(statistics.fmean(share), 3) if share else 0,
        "found_at_all": round(sum(place is not None for place in places) / asked, 3),
        "seconds_median": round(statistics.median(seconds), 3) if seconds else 0, "seconds_most": round(max(seconds), 3) if seconds else 0,
    }


def measured(application: Application) -> dict:
    meaning, reader = application.meaning, application.index.reader
    desk = application.desk(application.accounts.owner())
    places = [(scope, scope.folder) for scope in desk.scopes]
    vectors = {}
    result = {"model": meaning.active["name"], "files": reader.execute("SELECT count(*) FROM meaning WHERE state='done'").fetchone()[0]}
    closed = 0
    for sort, asked in zip(("photos", "documents"), questions(reader)):
        where, share, seconds = [], [], []
        for words, right in asked:
            started = time.perf_counter()
            found = meaning.search(words, Query(), places, False)
            seconds.append(time.perf_counter() - started)
            rows = (found[0] if sort == "photos" else found[2]) if found else []
            closed += sum(application.reading.level(row["root"], row["path"].rpartition("/")[0]) != "all" for row in rows)
            good = []
            for row in rows:
                if sort == "documents":
                    good.append(row["entry"] in right)
                    continue
                if row["entry"] not in vectors:
                    vectors[row["entry"]] = reader.execute("SELECT vector FROM pieces WHERE entry=? LIMIT 1", (row["entry"],)).fetchone()[0]
                good.append(vectors[row["entry"]] in right)
            where.append(good.index(True) + 1 if True in good else None)
            share.append(sum(good[:SCREEN]) / min(SCREEN, len(right)))
        result[sort] = _summary(where, share, seconds)
    result["from_closed_folders"] = closed  # has to be 0
    return result


def compared(now: dict, before: dict) -> list[str]:
    lines = []
    for sort in ("photos", "documents"):
        lines.append(f"{sort}: {now[sort]['questions']} questions")
        for key, label in (("first", "right answer first"), ("first_five", "in the first five"), ("first_screen", f"in the first {SCREEN}"), ("right_on_first_screen", f"share of the first {SCREEN} that is right"),
                           ("found_at_all", "found at all"), ("seconds_median", "seconds, usually"), ("seconds_most", "seconds, at most")):
            then = before.get(sort, {}).get(key)
            lines.append(f"  {label:<38}{now[sort][key]:>7.3f}" + (f"   was {then:.3f}" if then is not None else ""))
    lines.append(f"from folders that are closed: {now['from_closed_folders']} (has to be 0)")
    return lines


def main(arguments: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="python -m loci measure", description="How well search by meaning finds your own photos and documents back. Prints numbers only.")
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
        finally:
            application.close()
    before = json.loads(chosen.compare.read_text(encoding="utf-8")) if chosen.compare else {}
    print("\n".join(compared(result, before)))
    if chosen.keep:
        chosen.keep.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
