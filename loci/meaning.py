"""Search by meaning: finds what words alone do not, with a model that the owner chose and switched on.

Everything made here stands in the search index and can be thrown away with it. Only what the index may read goes to the
model: an excluded folder, or a root of which only names are kept, never does. While it is off, nothing is sent at all.
"""

from __future__ import annotations

from dataclasses import replace
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
import time

from .errors import AppError
from .fs import Filesystem, file_hash
from .index import SearchIndex, folded
from .kinds import sort_of
from .models import ModelService, Unavailable
from .query import Query
from .reading import ALL, TELLING
from .scopes import Scope
from .store import Store
from .thumbnails import EXTENSIONS as PICTURES, Thumbnails


PIECE, OVERLAP, MOST_PIECES = 1200, 150, 300  # characters, and how many pieces of one file
BATCH_FILES, BATCH_PIECES = 256, 16
WAIT_SECONDS = 60
# What people write. Program code, styles and tables of data stay findable by their words: there are many of them in a saved
# web page or a project, they would take most of the time, and they come up for questions that are not about them.
WRITTEN, SAVED_PAGES = (".docx", ".markdown", ".md", ".odt", ".pdf", ".txt"), (".htm", ".html")
CLOSED_SECONDS = 600  # how long the list of closed files is trusted
# A text is shown when it fits at least this part as well (in height) as the best piece that the question can return (the
# pieces in the places, kinds and filters it asks for). Lowering shows more texts of every kind and never fewer: the set is
# monotone in NEAR_BEST, and FAINT is only the floor while NEAR_BEST * best < FAINT: for multi-word questions (FAINT 2.4)
# that is while the best piece is under 4.0 at .6 and under 4.8 at .5; for one-word questions (FAINT_WORD 3.0) 5.0 and
# 6.0. Above it, a lower NEAR_BEST also lets texts under FAINT through. The owner's archive table quoted in Herstelronde 1
# (.7 -> .6: documents as seen MRR .566 -> .577, nDCG .610 -> .628; rare word MRR .641 -> .719; nothing usually 1,
# at most 24 -> 26) was taken with the per-kind units (again the units now) but before the doubt/filter repairs; it is
# not from this exact scorer and the regie has to measure .6/.7 again. With this code the bench gives the same numbers at
# .6 and .7 (world 168/100: MRR .840/.935; heavy 183/115: MRR .714/.793 at .6, .713/.793 at .7), and the public sets at
# .6 are in VERSLAG.md, Herstelronde 2. Lower, the lists grow long.
NEAR_BEST = .6
MOST = 20_000  # of one list: nobody walks that far, and it keeps one question from taking all memory
ALIKE = 60
# How far apart the questions lie for one piece, at the least: this part of what is usual for all pieces. A piece that fits
# every question about as well would otherwise stand out by next to nothing.
LEAST_SPREAD = .85
# Photos go in the order of how well they fit, as it is; the photo that fits best sets how far down it still makes sense,
# and then how far someone can look further. Counted in how far the photos lie apart for this question, so that it holds
# for any model. Weighing photos against other questions, as is done for texts, spoiled their order.
PICTURE_DROP, PICTURE_REACH = 2.3, 5.5
# How much better than another question this one has to fit, in standard deviations: to be shown, and to be shown without
# doubt. One word says little, so it has to fit better. Measured with EmbeddingGemma 2 on Dutch and English documents.
FAINT, FAINT_WORD, SURE = 2.4, 3.0, 3.3
PASSAGE = 320
SCALE, COARSE = 32767, 400


class Changed(Exception):
    """Another model answers at this address than the one the owner chose."""


def packed(vector: list) -> bytes | None:
    """A direction in two bytes for each number. In one byte, two of the best twelve photos were others than with the whole
    numbers; in two it is as good as the same, for any model, without measuring how large its numbers are."""
    import numpy

    numbers = numpy.asarray(vector, dtype=numpy.float32)
    length = float(numpy.linalg.norm(numbers))
    if numbers.ndim != 1 or not numpy.isfinite(length) or length <= 0:
        return None
    return numpy.round(numbers / length * SCALE).astype("<i2").tobytes()


def coarse(numbers) -> bytes:
    """The same photo, also when the model was a hair's breadth off the second time."""
    import numpy

    return numpy.round(numbers.astype(numpy.float32) * (COARSE / SCALE)).astype(numpy.int16).tobytes()


def pieces(name: str, text: str) -> list[str]:
    """A text in parts of about a screen, cut between paragraphs where that is possible. Each carries the name of the file."""
    found, current = [], ""
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        while paragraph:
            room = PIECE - len(current)
            if len(paragraph) <= room:
                current = f"{current}\n\n{paragraph}" if current else paragraph
                break
            if current and (len(current) > PIECE // 3 or len(paragraph) <= PIECE):
                found.append(current)
                current = ""
                continue
            cut = paragraph.rfind(" ", PIECE // 2, room) if room > PIECE // 2 else -1
            cut = cut if cut > 0 else max(room, 1)
            found.append(f"{current}\n\n{paragraph[:cut]}".strip())
            current, paragraph = "", paragraph[max(cut - OVERLAP, 1):].strip() if len(paragraph) - cut > OVERLAP else paragraph[cut:].strip()
        if len(found) >= MOST_PIECES:
            return found[:MOST_PIECES]
    return [*found, current][:MOST_PIECES] if current else found


def texts_in_order(heights, scores, usual, texts, faint: float, best: float):
    """The places of the texts to show, the best first. The height (how much better than any question, in how far those lie
    apart) says which are shown; the order is the fit less how well the piece fits any question, not divided. Divided (the
    height), right texts came lower: public sets (VERSLAG.md, Herstelronde 1, NEAR_BEST .6), nDCG@10 SciFact-NL .646 -> .713,
    ArguAna .330 -> .406 (texts by meaning alone, the same ones shown). Cosine alone was better there (.731, .444); the fit less the
    usual was kept because on the bench a text about everything (a year report, a diary) comes before the right one with
    cosine alone: MRR control .930 -> .918, and .935 with this (about one question of 100). So the public sets slightly favour
    cosine and the bench slightly this; real archives must show whether the trade-off holds. `best`: the height of the best
    piece of any kind, as before (measured with the best text instead: no better)."""
    import numpy

    some = numpy.flatnonzero(texts & (heights >= max(faint, NEAR_BEST * best)))
    return some[numpy.argsort(usual[some] - scores[some], kind="stable")]


class Meaning:
    def __init__(self, services: dict[str, ModelService], store: Store, index: SearchIndex, fs: Filesystem, thumbnails: Thumbnails, *, available: bool):
        self.services = services if available else {}
        self.store, self.index, self.fs, self.thumbnails = store, index, fs, thumbnails
        self.state = "off"
        self.stopping = False
        self.wake = threading.Event()
        self.matrix = None
        self.ids = None
        self.pictured = None  # which pieces are a photo
        self.hidden = None  # which pieces lie under a hidden folder
        self.ordinary = None  # for every piece, how well questions about anything at all fit it: middle and spread
        self.anchors = None
        self.cold = True  # the index is not in memory yet
        self.closed: tuple[float, dict[int, list[str]]] | None = None
        self.matrix_lock = threading.Lock()
        chosen = store.system("meaning")
        self.active = chosen if chosen and chosen.get("id") in self.services else None
        self.thread = threading.Thread(target=self._work, name="loci-meaning", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.stopping = True
        self.wake.set()
        self.thread.join()

    # ---- the owner decides ---------------------------------------------------------------------------------------

    def overview(self) -> dict:
        """For the settings: what there is to choose, what it would read, and how far it is."""
        with self.index.lock:
            rows = self.index.reader.execute(
                f"SELECT root, count(*) FILTER (WHERE {self._texts_sql()}) AS texts, count(*) FILTER (WHERE reads=1 AND {self._pictures_sql()}) AS pictures FROM entries GROUP BY root").fetchall()
            done = {row["state"]: row["n"] for row in self.index.reader.execute("SELECT state, count(*) AS n FROM meaning GROUP BY state")}
            telling = self.index.reader.execute(f"SELECT root, path FROM entries WHERE is_dir=1 AND lower(name) IN ({','.join('?' * len(TELLING))}) ORDER BY length(path), path LIMIT 500", TELLING).fetchall()
            size = self.index.reader.execute("SELECT coalesce(sum(length(vector) + length(passage)), 0), count(*) FROM pieces").fetchone()
        counted = {row["root"]: row for row in rows}
        services = []
        for service in self.services.values():
            try:
                about = service.about()
            except Unavailable:
                about = None
            services.append({"id": service.id, "label": service.label, "where": service.where, "address": urls_host(service), "reachable": about is not None, "kinds": about["kinds"] if about else []})
        return {
            "services": services, "active": self.active and self.active["id"], "kinds": self.active["kinds"] if self.active else [], "state": self.state if self.active else "off",
            "folders": [{"label": root.label, "texts": counted[root.id]["texts"], "pictures": counted[root.id]["pictures"]}
                        for root in self.fs.config.roots.values() if root.id in counted and (counted[root.id]["texts"] or counted[root.id]["pictures"])],
            "telling": self._telling(telling), "done": done.get("done", 0), "failed": done.get("failed", 0), "pieces": size[1], "bytes": size[0],
        }

    def _telling(self, rows: list[sqlite3.Row]) -> list[str]:
        """Folders that would be read and whose name says that the owner may not want that; the highest of each branch."""
        found: list[tuple[str, str]] = []
        for row in rows:
            if self.index.reading.level(row["root"], row["path"]) == ALL and not any(row["root"] == root and row["path"].startswith(f"{path}/") for root, path in found):
                found.append((row["root"], row["path"]))
        return [f"{self.fs.config.roots[root].label} › {path.replace('/', ' › ')}" for root, path in found if root in self.fs.config.roots]

    def switch_on(self, identifier: object) -> None:
        service = self.services.get(identifier) if isinstance(identifier, str) else None
        if not service:
            raise AppError(404, "not_found", "This model does not exist.")
        try:
            about = service.about()
            hello = service.vectors("question", ["hello"], 60)[0]
            if not hello:
                raise Unavailable("answer")
        except Unavailable:
            raise AppError(503, "model_unavailable", "This model does not answer. Nothing was changed.") from None
        earlier = self.store.system("meaning_made_by")
        if earlier and earlier != [service.id, about["name"]]:
            self._delete()  # numbers of two models cannot be compared
        self.store.set_system("meaning_made_by", [service.id, about["name"]])
        self.active = {"id": service.id, **about, "size": len(hello)}
        self.store.set_system("meaning", self.active)
        self.state = "building"
        self.wake.set()

    def switch_off(self, *, delete: bool) -> None:
        """From this moment nothing goes to the model any more."""
        self.active = None
        self.store.set_system("meaning", None)
        if delete:
            self._delete()
            self.store.set_system("meaning_made_by", None)

    def _delete(self) -> None:
        with self.index.lock:
            self.index.writer.execute("BEGIN IMMEDIATE")
            self.index.writer.execute("DELETE FROM pieces")
            self.index.writer.execute("DELETE FROM meaning")
            self.index.writer.execute("COMMIT")
            self.index.writer.execute("VACUUM")
            self.index.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with self.matrix_lock:
            self.matrix = self.ids = self.ordinary = self.pictured = self.hidden = None

    def _size(self, active: dict) -> int | None:
        """How many numbers this model gives. A choice from before this was kept has it in what was made."""
        if "size" not in active:
            with self.index.lock:
                row = self.index.reader.execute("SELECT length(vector) / 2 AS size FROM pieces ORDER BY id LIMIT 1").fetchone()
            if not row:
                return None
            active["size"] = row["size"]
        return active["size"]

    # ---- reading -------------------------------------------------------------------------------------------------

    @staticmethod
    def _texts_sql() -> str:
        return f"(text_state='read' AND extension IN ({','.join(repr(extension) for extension in WRITTEN + SAVED_PAGES)}))"

    @staticmethod
    def _pictures_sql() -> str:
        return f"extension IN ({','.join(repr(extension) for extension in sorted(PICTURES))})"

    def _work(self) -> None:
        while not self.stopping:
            self.wake.clear()
            active, busy = self.active, False
            if active and not self.index.paused:
                try:
                    self._warm(active)
                    busy = self._round(active)
                    self.state = "building" if busy else "ready"
                except Unavailable:
                    self.state = "unavailable"
                except Changed:
                    self.state = "changed"
                except Exception as error:  # whatever it is, the next round tries again; a reader that ends would say nothing
                    self.state = "unavailable"
                    logging.error("Reading for meaning failed (%s)", type(error).__name__)
            if not busy:
                self.wake.wait(timeout=WAIT_SECONDS)

    def _warm(self, active: dict) -> None:
        """The index in memory before anyone asks. Otherwise the first question after a start waits until all of it has been
        read from the disk, and that is the question somebody notices."""
        if self.cold:
            self.cold = False
            try:
                self._numbers(self._anchors(self.services[active["id"]], active))
            except BaseException:
                self.cold = True
                raise

    def _round(self, active: dict) -> bool:
        """The next files that were not read yet, the newest first and saved web pages last. False when there are none."""
        service = self.services[active["id"]]
        if service.about()["name"] != active["name"]:
            raise Changed  # it gets nothing: only the owner says which model may read everything
        wanted = self._texts_sql()
        if "image" in active["kinds"]:
            wanted = f"({wanted} OR {self._pictures_sql()})"
        with self.index.lock:
            rows = self.index.reader.execute(
                "SELECT entries.id, entries.root, entries.path, entries.name, entries.extension, entries.modified, entries.text_state FROM entries LEFT JOIN meaning ON meaning.entry=entries.id "
                f"WHERE meaning.entry IS NULL AND entries.reads=1 AND entries.is_dir=0 AND {wanted} ORDER BY extension IN ({','.join(repr(extension) for extension in SAVED_PAGES)}), entries.modified DESC LIMIT ?", (BATCH_FILES,)).fetchall()
        for row in rows:
            if self.stopping or self.active is not active or self.index.paused:
                return False
            if service.about()["name"] != active["name"]:  # asked again for every file: another model may have taken that address
                raise Changed
            with self.index.lock:  # the list is long: the file may have changed, or its folder may have been closed
                if not self.index.reader.execute("SELECT 1 FROM entries WHERE id=? AND modified=? AND reads=1", (row["id"], row["modified"])).fetchone():
                    continue
            made = [] if self._forbidden(row) else self._text(service, row, active) if row["text_state"] == "read" else self._picture(service, row, active)
            self._keep(active, row, made)
        return bool(rows)

    def _forbidden(self, row: sqlite3.Row) -> bool:
        """A copy of something that lies in a closed folder is as closed as the original. Only files of exactly the same
        size are compared."""
        if self.closed is None or time.monotonic() - self.closed[0] > CLOSED_SECONDS or self.closed[2] != self.index.requested:
            # Made again after every change of files: a copy may have come into a closed folder, by a person or an agent.
            self.closed = time.monotonic(), self.index.reading.closed_sizes(), self.index.requested
        try:
            path = self.fs.path(row["root"], row["path"], allow_root=False)[2]
            alike = self.closed[1].get(path.stat().st_size)
            if not alike:
                return False
            own = file_hash(path)
            return any(os.path.isfile(other) and file_hash(Path(other)) == own for other in alike)
        except (AppError, OSError):
            return True

    def reconsider(self) -> None:
        """The owner chose differently: what was passed over may be welcome now, and the other way around."""
        self.closed = None
        with self.index.lock:
            self.index.writer.execute("DELETE FROM meaning WHERE state='failed'")
        self.state = "building" if self.active else "off"
        self.wake.set()

    def _text(self, service: ModelService, row: sqlite3.Row, active: dict) -> list[tuple[str, list]]:
        with self.index.lock:
            found = self.index.reader.execute("SELECT content FROM words WHERE rowid=?", (row["id"],)).fetchone()
        parts, made = pieces(row["name"], found["content"] if found else ""), []
        for start in range(0, len(parts), BATCH_PIECES):
            some = parts[start:start + BATCH_PIECES]
            if self.active is not active:
                return []
            self._same_model(service, active)  # before every question: another model may have taken that address
            if not self._still_open(row):  # the folder may have been closed while the first pieces were being read
                return []
            made += zip(some, service.vectors("text", [f"{row['name']}\n{part}" for part in some], size=self._size(active)))
        return [(part, vector) for part, vector in made if vector]

    def _picture(self, service: ModelService, row: sqlite3.Row, active: dict) -> list[tuple[str, list]]:
        try:
            source = self.fs.path(row["root"], row["path"], allow_root=False)[2]
            small = self.thumbnails.get(source, "large").read_bytes()
        except (AppError, OSError):
            return []
        if self.active is not active:
            return []
        self._same_model(service, active)
        if not self._still_open(row):
            return []
        vector = service.vectors("image", [small], size=self._size(active))[0]
        return [("", vector)] if vector else []

    def _keep(self, active: dict, row: sqlite3.Row, made: list[tuple[str, list]]) -> None:
        values = [(row["id"], passage, numbers) for passage, vector in made if (numbers := packed(vector))]
        with self.index.lock:
            if self.active is not active:
                return
            self.index.writer.execute("BEGIN IMMEDIATE")
            try:
                # The model took a while: the folder may have been closed, or set to names only, in the meantime.
                still = self.index.writer.execute("SELECT root, path FROM entries WHERE id=? AND modified=? AND reads=1", (row["id"], row["modified"])).fetchone()
                if still and not self.index.paused and self.index.reading.level(still["root"], still["path"].rpartition("/")[0]) == ALL:
                    self.index.writer.executemany("INSERT INTO pieces(entry, passage, vector) VALUES (?, ?, ?)", values)
                    self.index.writer.execute("INSERT OR REPLACE INTO meaning(entry, state) VALUES (?, ?)", (row["id"], "done" if values else "failed"))
                self.index.writer.execute("COMMIT")
            except BaseException:
                self.index.writer.execute("ROLLBACK")
                raise

    # ---- searching -----------------------------------------------------------------------------------------------

    def _anchors(self, service: ModelService, active: dict):
        """Questions about anything at all, as numbers; made once for every model.

        anchors.txt mixes English and Dutch on purpose (user-language data): people search in both languages, and the
        everyday questions should be everyday in either. A line that begins with # is a comment."""
        import numpy

        name = active["name"]
        if self.anchors is None or self.anchors[0] != name:
            questions = (Path(__file__).with_name("anchors.txt")).read_text(encoding="utf-8").split("\n")
            found = service.vectors("question", [question for question in questions if question and not question.startswith("#")], 60, size=self._size(active))
            if not all(found):
                raise Unavailable("answer")
            made = numpy.asarray(found, dtype=numpy.float32)
            self.anchors = name, made / numpy.linalg.norm(made, axis=1, keepdims=True) / SCALE
        return self.anchors[1]

    @staticmethod
    def _usual(block, anchors):
        import numpy

        fits = block.astype(numpy.float32) @ anchors.T
        return numpy.stack([fits.mean(axis=1), fits.std(axis=1)], axis=1)

    def forget_numbers(self) -> None:
        with self.matrix_lock:
            self.matrix = self.ids = self.ordinary = self.pictured = self.hidden = None
            self.cold = True
        self.wake.set()

    def _still_open(self, row) -> bool:
        with self.index.lock:
            found = self.index.reader.execute("SELECT root, path FROM entries WHERE id=? AND reads=1", (row["id"],)).fetchone()
        return bool(found) and not self.index.paused and self.index.reading.level(found["root"], found["path"].rpartition("/")[0]) == ALL

    @staticmethod
    def _same_model(service: ModelService, active: dict) -> None:
        if service.about()["name"] != active["name"]:
            raise Changed  # it gets nothing: only the owner says which model may read everything

    def _numbers(self, anchors):
        """All pieces as one block in memory. New ones are added to it; what is gone makes it reload, so the bar is only
        set by pieces of files that are still there."""
        import numpy

        with self.matrix_lock:
            last = int(self.ids[-1]) if self.ids is not None and len(self.ids) else 0
            with self.index.lock:
                count = self.index.reader.execute("SELECT count(*) FROM pieces JOIN entries ON entries.id=pieces.entry WHERE length(pieces.vector)=?", (anchors.shape[1] * 2,)).fetchone()[0]
                rows = self.index.reader.execute(
                    "SELECT pieces.id, pieces.vector, passage='' AS picture, entries.path AS path FROM pieces JOIN entries ON entries.id=pieces.entry "
                    "WHERE pieces.id>? AND length(pieces.vector)=? ORDER BY pieces.id", (last, anchors.shape[1] * 2)).fetchall()
                if self.ids is not None and (len(self.ids) + len(rows) != count or len(self.ids) + len(rows) > 1.2 * count + 1000):
                    self.matrix = self.ids = self.ordinary = self.pictured = self.hidden = None
                    rows = self.index.reader.execute(
                        "SELECT pieces.id, pieces.vector, passage='' AS picture, entries.path AS path FROM pieces JOIN entries ON entries.id=pieces.entry "
                        "WHERE length(pieces.vector)=? ORDER BY pieces.id", (anchors.shape[1] * 2,)).fetchall()
            if rows:
                ids = numpy.fromiter((row["id"] for row in rows), dtype=numpy.int64, count=len(rows))
                block = numpy.frombuffer(b"".join(row["vector"] for row in rows), dtype="<i2").reshape(len(rows), -1)
                usual = numpy.concatenate([self._usual(block[start:start + 20_000], anchors) for start in range(0, len(block), 20_000)])
                self.ordinary = usual if self.ordinary is None else numpy.concatenate([self.ordinary, usual])
                pictured = numpy.fromiter((bool(row["picture"]) for row in rows), dtype=bool, count=len(rows))
                self.pictured = pictured if self.pictured is None else numpy.concatenate([self.pictured, pictured])
                hidden = numpy.fromiter((any(part.startswith(".") for part in row["path"].split("/")) for row in rows), dtype=bool, count=len(rows))
                self.hidden = hidden if self.hidden is None else numpy.concatenate([self.hidden, hidden])
                self.ids = ids if self.ids is None else numpy.concatenate([self.ids, ids])
                self.matrix = block if self.matrix is None else numpy.concatenate([self.matrix, block])
            return self.ids, self.matrix, self.ordinary, self.pictured

    def search(self, words: str, query, places: list[tuple[Scope, str]], show_hidden: bool, further: bool = False) -> list[list[dict]]:
        """Photos and texts, each in their own order: the best piece of each file, with `sure`. Nothing when it is off or the
        model does not answer in time. `further`: also the photos that fit less well, after the others."""
        import numpy

        active = self.active
        if not active or not words or self.state == "changed":
            return []
        try:
            service = self.services[active["id"]]
            question, anchors = service.vectors("question", [words], 8, size=self._size(active))[0], self._anchors(service, active)
        except Unavailable:
            return []
        if self.active is not active:  # switched off while the model was thinking
            return []
        ids, matrix, ordinary, pictured = self._numbers(anchors)
        if question is None or ids is None or matrix.shape[1] != len(question):
            return []
        asked = numpy.asarray(question, dtype=numpy.float32)
        asked /= max(float(numpy.linalg.norm(asked)), 1e-9) * SCALE
        scores = numpy.concatenate([matrix[start:start + 20_000].astype(numpy.float32) @ asked for start in range(0, len(ids), 20_000)])
        # How much better than any other question would. Otherwise a text about everything turns up everywhere.
        # A floor per kind, as live: the shared floor lowered the text floor on a photo-heavy archive and let documents
        # overtake photos (photos first on the real archive .664 -> .639).
        spread = ordinary[:, 1].copy()
        for sort in (pictured, ~pictured):
            if sort.any():
                spread[sort] = numpy.maximum(spread[sort], max(LEAST_SPREAD * float(numpy.median(spread[sort])), 1e-6))
        heights = (scores - ordinary[:, 0]) / spread
        # Same word rule as the browser/measure's meaningful words: articles do not make one word a sentence.
        faint = FAINT if len([word for word in words.split() if len(word) >= 3]) > 1 else FAINT_WORD
        here = self._within(ids, places, show_hidden, query)
        if here is None:
            here = numpy.ones(len(ids), dtype=bool)
        elif not here.any():
            return []
        some = numpy.flatnonzero(pictured & here)
        # The reach of the photos over all photos in these places, before the time asked for narrows them (as before):
        # a period with few photos would otherwise shrink it and drop a right photo of that time.
        spread_over = some
        if query.period:
            wide = self._within(ids, places, show_hidden, replace(query, period=None))
            spread_over = numpy.flatnonzero(pictured & (numpy.ones(len(ids), dtype=bool) if wide is None else wide))
        apart = max(float(scores[spread_over].std()), 1e-6) if len(spread_over) > 1 else 1.0
        if query.period:  # first the photos of that time, and then the best of those
            with self.index.lock:
                then = self.index.reader.execute("SELECT pieces.id FROM taken CROSS JOIN pieces ON pieces.entry=taken.entry WHERE taken.day LIKE ?", (query.period.day,)).fetchall()
            some = some[numpy.isin(ids[some], [row["id"] for row in then])]
        if len(some):
            some = some[scores[some] >= scores[some].max() - PICTURE_REACH * apart]
            some = some[numpy.argsort(-scores[some], kind="stable")]
        # A photo someone took, and any other picture (from a website, a scan, a drawing): the second never pushes away the first.
        pictures = [self._best(ids, matrix, heights, order, query, places, show_hidden, scores, dated, (PICTURE_REACH if further else PICTURE_DROP) * apart) for order, dated in ((some, True), (some[heights[some] >= faint], False))]
        some = texts_in_order(heights, scores, ordinary[:, 0], ~pictured & here, faint, float(heights[here].max()))
        if self.active is not active:  # switched off while it was counting
            return []
        return [*pictures, self._best(ids, matrix, heights, some, query, places, show_hidden)]

    def _within(self, ids, places: list[tuple[Scope, str]], show_hidden: bool, query=None):
        """Which pieces this question can return: in these folders, in the kinds and filters it asks for, visible when
        hidden files are not shown. None when that is everything in memory (the owner asks for everything and shows
        hidden); a hidden mask serves the owner without hidden files. Otherwise the same conditions as `_rows`, so what
        is filtered out cannot set the bar or cut the photos."""
        import numpy

        query = Query() if query is None else query
        if {scope.storage.id for scope, folder in places if not folder and scope.hidden is None} == set(self.index.config.roots) and not query.left_out and query.period is None and not query.filtered:
            if show_hidden:
                return None
            hidden = getattr(self, "hidden", None)
            if hidden is not None and len(hidden) == len(ids):
                return ~hidden
        conditions, values = self.index.conditions(query, places, show_hidden)
        with self.index.lock:
            rows = self.index.reader.execute(f"SELECT pieces.id FROM entries CROSS JOIN pieces ON pieces.entry=entries.id WHERE {' AND '.join(conditions)}", values).fetchall()
        return numpy.isin(ids, numpy.fromiter((row["id"] for row in rows), dtype=numpy.int64, count=len(rows)))

    def _best(self, ids, matrix, heights, order, query, places, show_hidden: bool, scores=None, dated: bool = False, drop: float = 0) -> list[dict]:
        """The first of these pieces that may be shown, one for each file. With `scores` (pictures) it ends where the
        fit drops. There is no least: whoever looks for a photo sees at a glance that it is not there, and not that it was kept back."""
        found: dict[int, dict] = {}
        copies: dict[bytes, dict] = {}
        best = None
        for start in range(0, len(order), 2000):
            some = order[start:start + 2000]
            allowed = {row["piece"]: row for row in self._rows([int(ids[place]) for place in some], query, places, show_hidden)}
            for place in some:
                row = allowed.get(int(ids[place]))
                if not row or (scores is not None and bool(row["day"]) != dated):
                    continue
                if row["entry"] in found:
                    # The file keeps the first passage in the order, but height and sure are the best of all its pieces:
                    # they say how well the file fits, also for the kind that leads on the screen.
                    hit = found[row["entry"]]
                    if heights[place] > hit["height"]:
                        hit["height"] = float(heights[place])
                        hit["sure"] = bool(heights[place] >= SURE)
                    continue
                if scores is not None:
                    best = float(scores[place]) if best is None else best
                    if scores[place] < best - drop:
                        return list(found.values())
                hit = {"root": row["root"], "path": row["path"], "passage": row["passage"], "sure": bool(heights[place] >= SURE), "height": float(heights[place]), "entry": row["entry"],
                       "sort": sort_of(row["extension"], False, bool(row["chat"]), bool(row["day"]))}
                if row["passage"] or not self._copy(copies, coarse(matrix[place]), hit):
                    found[row["entry"]] = hit
                if len(found) >= MOST:
                    return list(found.values())
        return list(found.values())

    def _copy(self, copies: dict[bytes, dict], numbers: bytes, hit: dict) -> bool:
        """The same photo in several places is one result: shown where it belongs, not where a mirror has a copy of it."""
        known = copies.setdefault(numbers, hit)
        if known is hit:
            return False
        roots = self.fs.config.roots
        mirrored = [any(item["path"].startswith(f"{folder}/") for folder in roots[item["root"]].mirror) for item in (known, hit)]
        # Not in a mirror wins; otherwise the first by name, so the copy shown does not hang on the order in which a disk
        # lists its folders (ext4 and NTFS differ).
        # (The file asked about in alike() has no entry here, and it always stays the one.)
        by_name = "entry" in known and mirrored[0] == mirrored[1] and (hit["root"], hit["path"]) < (known["root"], known["path"])
        if mirrored == [True, False] or by_name:
            known.update({key: hit[key] for key in ("root", "path", "entry", "sort") if key in hit})
        known["copies"] = known.get("copies", 1) + 1
        return True

    def alike(self, root: str, path: str, places: list[tuple[Scope, str]]) -> list[dict]:
        """What lies nearest to a file that was read before; nothing goes to the model for it."""
        import numpy

        active = self.active
        with self.index.lock:
            own = self.index.reader.execute("SELECT pieces.vector FROM pieces JOIN entries ON entries.id=pieces.entry WHERE entries.root=? AND entries.path=? ORDER BY pieces.id LIMIT 1", (root, path)).fetchone()
        if not active or not own:
            raise AppError(404, "not_known", "Loci has not read this file for its meaning yet.")
        try:
            ids, matrix, _, _ = self._numbers(self._anchors(self.services[active["id"]], active))
        except Unavailable:
            raise AppError(503, "model_unavailable", "The model does not answer now. Try again in a moment.") from None
        mine = numpy.frombuffer(own["vector"], dtype="<i2")
        if ids is None or matrix is None or matrix.shape[1] != len(mine):  # gone while this was asked (switched off, remade)
            raise AppError(404, "not_known", "Loci has not read this file for its meaning yet.")
        near = numpy.concatenate([matrix[start:start + 20_000].astype(numpy.float32) @ (mine / SCALE).astype(numpy.float32) for start in range(0, len(ids), 20_000)])
        order = numpy.argsort(-near, kind="stable")[:2000]
        allowed = {row["piece"]: row for row in self._rows([int(ids[place]) for place in order], Query(), places, False)}
        found, copies = {}, {coarse(mine): {"root": root, "path": path}}
        for place in order:
            row = allowed.get(int(ids[place]))
            if row and row["entry"] not in found and (row["root"], row["path"]) != (root, path):
                hit = {"root": row["root"], "path": row["path"]}
                if not self._copy(copies, coarse(matrix[place]), hit):
                    found[row["entry"]] = hit
            if len(found) >= ALIKE:
                break
        return [{"root": hit["root"], "path": hit["path"]} for hit in found.values()]

    def _rows(self, identifiers: list[int], query, places, show_hidden: bool) -> list[sqlite3.Row]:
        """Those that may be shown: within the places of this person, and within the filters of the question."""
        conditions, values = self.index.conditions(query, places, show_hidden)
        found = []
        # CROSS JOIN: begin with the few pieces that were asked for. Left to choose, SQLite walks through all files first.
        for start in range(0, len(identifiers), 500):
            some = identifiers[start:start + 500]
            with self.index.lock:
                found += self.index.reader.execute(
                    f"SELECT pieces.id AS piece, pieces.entry, pieces.passage, entries.root, entries.path, entries.extension, taken.day, "
                    f"EXISTS (SELECT 1 FROM chats WHERE chats.entry=entries.id AND chat=1) AS chat FROM pieces CROSS JOIN entries ON entries.id=pieces.entry LEFT JOIN taken ON taken.entry=entries.id "
                    f"WHERE pieces.id IN ({','.join('?' * len(some))}) AND {' AND '.join(conditions)}", (*some, *values)).fetchall()
        return found


def urls_host(service: ModelService) -> str:
    return service.address.removeprefix("https://").removeprefix("http://")


class Finder:
    """One question, two ways of looking. What holds the words comes with what means the same, and each result says why."""

    def __init__(self, index: SearchIndex, meaning: Meaning):
        self.index, self.meaning = index, meaning

    def search(self, text: object, *, places: list[tuple[Scope, str]], show_hidden: bool, limit: int, left_out: frozenset[str] = frozenset()) -> list[dict]:
        return self.explained(text, places, self.ranked(text, places=places, show_hidden=show_hidden, left_out=left_out)[:limit])

    def explained(self, text: object, places: list[tuple[Scope, str]], rows: list[dict]) -> list[dict]:
        """These rows with the words around the match."""
        query = self.index.parsed(text)
        wanted = [row["entry"] for row in rows if row["by"] == "words"]
        around = self.index.around_matches(replace(query, words=query.plain), places, wanted) if query.period else {}
        around = {**around, **self.index.around_matches(query, places, [entry for entry in wanted if entry not in around])}
        return [{**row, "snippet": around.get(row["entry"])} if row["by"] == "words" else row for row in rows]

    def ranked(self, text: object, *, places: list[tuple[Scope, str]], show_hidden: bool, left_out: frozenset[str] = frozenset(), further: bool = False) -> list[dict]:
        """Everything that was found, the best first."""
        query = self.index.parsed(text)
        query.left_out = left_out
        ways = [self.index.search(replace(query, period=None), places=places, show_hidden=show_hidden, limit=MOST, around=False)]
        if query.period:  # "beach 2026": also what is called beach and is from that time
            ways.insert(0, self.index.search(replace(query, words=query.plain), places=places, show_hidden=show_hidden, limit=MOST, around=False))
        weight, known = {}, {}
        for rows in ways:
            for place, row in enumerate(rows):
                key = row["root"], row["path"]
                # Found twice by its words is not twice as good. And a word somewhere in a long text says less than a name.
                named = all(folded(word) in folded(row["path"].rpartition("/")[2]) for word in query.plain)  # the name: folders above are not someone's to weigh
                weight[key] = max(weight.get(key, 0), (1 if named else .95) / (20 + place))
                known.setdefault(key, {**row, "by": "words"})
        asked = [(" ".join(query.plain), query, 1.0)]
        if query.period:  # and a year can just as well be part of the text
            asked.append((" ".join(query.words), replace(query, period=None), .5))
        pictures = False
        for words, limits, counts in asked if self.meaning.active and places else []:
            found = self.meaning.search(words, limits, places, show_hidden, further)  # photos, other pictures, texts
            if pictures:  # there are photos from that time: those of another time are not what was asked for
                found = found[2:]
            for rows in found:  # a photo and a text cannot be compared, their places can
                # Texts keep their own doubt per row (the order is by fit less the usual fit, sure is by height); a
                # picture kind keeps the doubt of its best picture, as before: a sure picture lower down does not lift it.
                if rows and rows[0]["passage"]:
                    doubt = None
                else:
                    doubt = 1 if rows and rows[0]["sure"] else .5
                for place, row in enumerate(rows):
                    key = row["root"], row["path"]
                    weight[key] = weight.get(key, 0) + counts * (doubt or (1 if row["sure"] else .5)) / (20 + place)
                    if key in known:
                        known[key]["height"] = row["height"]
                    else:
                        passage = " ".join(row["passage"].split())
                        known[key] = {"root": row["root"], "path": row["path"], "snippet": [[passage[:PASSAGE] + ("…" if len(passage) > PASSAGE else ""), False]] if passage else None,
                                      "by": "meaning", "sure": row["sure"], "copies": row.get("copies", 1), "height": row["height"], "entry": row["entry"], "sort": row["sort"]}
            pictures = pictures or any(found[:1])
        return sorted(known.values(), key=lambda row: -weight[row["root"], row["path"]])


def wait_until_done(meaning: Meaning, seconds: float = 30) -> None:
    """For tests and measurements."""
    deadline = time.monotonic() + seconds
    meaning.wake.set()
    while meaning.state != "ready" and time.monotonic() < deadline:
        time.sleep(.02)
