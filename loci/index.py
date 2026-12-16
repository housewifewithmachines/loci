"""A rebuildable index of names and text, kept up to date in the background.

It reads the storage roots and writes only its own database. A round compares size and time with what is known, so only
new and changed files are opened. Everything here can be deleted: the next round builds it again.
"""

from __future__ import annotations

from dataclasses import replace
import logging
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Callable
import unicodedata

from .config import Config, Root
from .extract import Unreadable, supported, text_of
from .fs import internal
from .kinds import IMAGES, MAYBE_CHAT, condition as without, is_chat, sort_of
from .query import Query, parse
from .reading import ALL, NAMES, NONE, Reading
from .scopes import Scope, whole
from .taken import from_address, taken


VERSION = 7
ROUND_SECONDS = 600
BATCH = 200
MAX_ENTRIES = 2_000_000
SHORTEST_WORD = 3  # the trigram index cannot look up anything shorter
SCHEMA = f"""
CREATE TABLE entries (
    id INTEGER PRIMARY KEY, root TEXT NOT NULL, path TEXT NOT NULL, name TEXT NOT NULL, extension TEXT NOT NULL,
    is_dir INTEGER NOT NULL, size INTEGER NOT NULL, modified INTEGER NOT NULL, text_state TEXT NOT NULL,
    seen INTEGER NOT NULL, reads INTEGER NOT NULL, UNIQUE(root, path)
);
CREATE INDEX entries_seen ON entries(root, seen);
CREATE VIRTUAL TABLE words USING fts5(name, folder, content, tokenize='trigram remove_diacritics 1');
-- Search by meaning (meaning.py). A file without a row in `meaning` was not read by the model yet.
CREATE TABLE meaning (entry INTEGER PRIMARY KEY, state TEXT NOT NULL);
CREATE TABLE pieces (id INTEGER PRIMARY KEY AUTOINCREMENT, entry INTEGER NOT NULL, passage TEXT NOT NULL, vector BLOB NOT NULL);
CREATE INDEX pieces_entry ON pieces(entry);
PRAGMA user_version={VERSION};
"""
# Added to what is there, so nothing has to be read again: which files that could be an exported chat are one (kinds.py),
# and when a photo was taken (taken.py).
ADDED = ("CREATE TABLE IF NOT EXISTS chats (entry INTEGER PRIMARY KEY, chat INTEGER NOT NULL)",
         "CREATE TABLE IF NOT EXISTS taken (entry INTEGER PRIMARY KEY, day TEXT NOT NULL)")


def _finer_numbers(writer: sqlite3.Connection) -> None:
    """From 6 to 7: the numbers of a piece took one byte each, and take two. What was lost does not come back by this, but
    nothing has to be read again."""
    table = [round((byte - 256 if byte > 127 else byte) * 32767 / 400).to_bytes(2, "little", signed=True) for byte in range(256)]
    last = 0
    while rows := writer.execute("SELECT id, vector FROM pieces WHERE id>? ORDER BY id LIMIT 5000", (last,)).fetchall():
        writer.executemany("UPDATE pieces SET vector=? WHERE id=?", [(b"".join([table[byte] for byte in row["vector"]]), row["id"]) for row in rows])
        last = rows[-1]["id"]


# How an index of before becomes one of now. Without a step for it, it is made again, and then the model reads everything again.
STEPS = {6: _finer_numbers}


def folded(text: str) -> str:
    """Without capitals and accents, at least as loosely as the index compares."""
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))


class SearchIndex:
    def __init__(self, config: Config, reading: Reading, *, paused: bool = False, camera: Callable[[Path], str] = lambda _path: "", scrub: tuple[str, ...] = ()):
        self.config, self.reading = config, reading
        self.path = (config.cache_dir or config.data_dir) / "search.db"
        self.reports = {root.id: {"state": "waiting", "finished": None} for root in config.roots.values()}
        self.paused = paused
        self.camera = camera  # asks the helper that opens pictures for the day in one
        self.stopping = False
        self.generation = time.time_ns()
        self.wake = threading.Event()
        self.lock = threading.RLock()
        self.requested, self.damaged = 0, False
        self._open()
        for root in config.roots.values():  # traceless: what is still here of it goes as a whole and out of the file, before the thread can touch it
            # Before the thread, so nothing takes the rows away first. The first time a place is traceless always (rows
            # deleted earlier may still lie in free pages); after that only when something of it is there.
            if root.traceless:
                try:
                    if root.id not in scrub and not self._has(root.id):
                        continue
                    self.forget_root(root.id)
                except sqlite3.DatabaseError as error:  # a damaged index is made again (without anything of it), not a reason to stop
                    if not self._maybe_damaged(error):
                        raise
                    self._remake()
        for root in config.roots.values():  # what was closed since the last time (also by a choice that a stop interrupted) goes before anyone can ask
            if not root.traceless:
                self.forget_closed(root.id, "")
        self.thread = threading.Thread(target=self._work, name="loci-index", daemon=True)
        self.wake.set()
        self.thread.start()

    def _connect(self) -> tuple[sqlite3.Connection, int]:
        connection = sqlite3.connect(self.path, timeout=10, check_same_thread=False, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            return connection, connection.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.DatabaseError:
            connection.close()
            raise

    def _open(self) -> None:
        """One connection writes, one reads: a long round never blocks a search. An unknown or damaged file is rebuilt."""
        self.writer = None
        try:
            self.writer, known = self._connect()
        except sqlite3.DatabaseError:
            known = None
        if known is not None and known > VERSION:
            self.writer.close()
            raise ValueError("the search index is of a newer Loci; start that one, or delete search.db to have it made again")
        while known in STEPS:
            self.writer.execute("BEGIN IMMEDIATE")
            try:
                STEPS[known](self.writer)
                self.writer.execute(f"PRAGMA user_version={known + 1}")
                self.writer.execute("COMMIT")
            except BaseException:
                self.writer.execute("ROLLBACK")
                raise
            known += 1
            logging.info("The search index was brought up to version %d", known)
        if known != VERSION:
            if self.writer:
                self.writer.close()
            for suffix in ("", "-wal", "-shm"):
                Path(f"{self.path}{suffix}").unlink(missing_ok=True)
            self.writer, _ = self._connect()
            self.writer.executescript(f"BEGIN;{SCHEMA}COMMIT;")
        for table in ADDED:
            self.writer.execute(table)
        self.reader, _ = self._connect()

    def close(self) -> None:
        self.stopping = True
        self.wake.set()
        self.thread.join()
        self.writer.close()
        self.reader.close()

    def request(self) -> None:
        """Something changed: start a round soon."""
        self.requested += 1  # and who keeps a list of files knows it is old now
        self.wake.set()

    # ---- rounds --------------------------------------------------------------------------------------------------

    def _work(self) -> None:
        while not self.stopping:
            self.wake.wait(timeout=ROUND_SECONDS)
            self.wake.clear()
            if self.damaged:
                self._remake()
            for root in self.config.roots.values():
                if self.stopping or self.paused:
                    break
                try:
                    self._round(root)
                except Exception as error:  # whatever it was, the next round is tried again: without this thread nothing is found any more
                    if isinstance(error, sqlite3.DatabaseError):
                        self._maybe_damaged(error)
                    self.reports[root.id] = {**self.reports[root.id], "state": "error"}
                    logging.error("Index round failed (%s)", type(error).__name__)

    def _walk(self, root: Root):
        """Every file and folder to index, as (path, name, is_dir, stat, full path, level). What may not be read is not entered."""
        if not root.indexed:
            return
        folders = [("", root.path, self.reading.level(root.id, ""))]
        while folders:
            parent, directory, around = folders.pop()
            try:
                children = list(os.scandir(directory))
            except OSError:
                if not parent:
                    raise
                continue
            for child in children:
                path = f"{parent}/{child.name}" if parent else child.name
                if internal(child.name) or child.is_symlink() or child.is_junction():
                    continue
                try:
                    is_dir = child.is_dir(follow_symlinks=False)
                    info = child.stat(follow_symlinks=False)
                    path.encode("utf-8")
                except (OSError, UnicodeEncodeError):
                    continue
                # A choice is made for a folder; what the configuration keeps out can also be one file.
                level = self.reading.level(root.id, path) if is_dir or self.reading.fixed(root.id, path) else around
                if is_dir:
                    if self.reading.enters(root.id, path, level):
                        folders.append((path, child.path, level))
                elif not child.is_file(follow_symlinks=False):
                    continue
                if level != NONE:
                    yield path, child.name, is_dir, info, child.path, level

    def _round(self, root: Root) -> None:
        first = self.reports[root.id]["finished"] is None
        self.reports[root.id]["state"] = "building" if first else "refreshing"
        self.generation += 1
        seen, count = self.generation, 0
        known = {row["path"]: (row["id"], row["size"], row["modified"], row["text_state"], row["reads"]) for row in self.writer.execute(
            "SELECT id, path, size, modified, text_state, reads FROM entries WHERE root=?", (root.id,))}
        touched = []
        for path, name, is_dir, info, full, level in self._walk(root):
            if self.stopping or self.paused:
                return
            count += 1
            if count > MAX_ENTRIES:
                break
            extension = "" if is_dir else os.path.splitext(name)[1].lower()
            reads = level == ALL
            wants_text = reads and not is_dir and supported(extension)
            size, modified = (0 if is_dir else info.st_size), info.st_mtime_ns
            old = known.get(path)
            if old and old[1:3] == (size, modified) and (old[3] != "none") == wants_text and bool(old[4]) == reads:
                touched.append((seen, old[0]))
            else:
                self._write(old[0] if old else None, root.id, path, name, extension, is_dir, size, modified, wants_text, full, seen, reads)
            if len(touched) >= BATCH:
                self._touch(touched)
        self._touch(touched)
        complete = count <= MAX_ENTRIES
        if complete:
            self._forget("root=? AND seen<>?", (root.id, seen))
        self._learn(root)
        self.reports[root.id] = {"state": "ready" if complete else "limited", "finished": time.time()}

    def _learn(self, root: Root) -> None:
        """What is known of a file once, and not on every question: is it a chat, and when was it taken."""
        self._fill(root, "chats", "chat", MAYBE_CHAT, lambda path, full, extension: int(is_chat(full, extension)))
        # The address tells most of it at once; only for the rest the photos themselves are opened.
        self._fill(root, "taken", "day", tuple(IMAGES), lambda path, full, extension: from_address(path))
        self._fill(root, "taken", "day", tuple(IMAGES), lambda path, full, extension: taken(path, full, extension, self.camera))

    def _fill(self, root: Root, table: str, column: str, extensions: tuple, known) -> None:
        new = self.writer.execute(f"SELECT id, path, extension FROM entries WHERE root=? AND reads=1 AND is_dir=0 AND extension IN ({','.join('?' * len(extensions))}) "
                                  f"AND id NOT IN (SELECT entry FROM {table})", (root.id, *extensions)).fetchall()
        for start in range(0, len(new), BATCH):
            if self.stopping or self.paused:
                return
            found = [(row["id"], value, row["id"]) for row in new[start:start + BATCH]
                     if self._readable(root.id, row["path"]) and (value := known(row["path"], root.path / row["path"], row["extension"])) is not None]
            with self.lock:  # and again when it is written down: the folder may have been closed while the files were looked at
                found = [item for item in found if self._readable(root.id, next(row["path"] for row in new[start:start + BATCH] if row["id"] == item[0]))]
                self.writer.execute("BEGIN IMMEDIATE")
                self.writer.executemany(f"INSERT OR REPLACE INTO {table}(entry, {column}) SELECT ?, ? WHERE EXISTS (SELECT 1 FROM entries WHERE id=? AND reads=1)", found)
                self.writer.execute("COMMIT")

    def _readable(self, root_id: str, path: str) -> bool:
        return not self.paused and self.reading.level(root_id, path.rpartition("/")[0]) == ALL

    def among(self, rows: list[dict]) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
        """Which of these storage addresses are an exported chat, and which a photo with a day."""
        asked = ("SELECT 1 FROM chats JOIN entries ON entries.id=chats.entry WHERE chat=1 AND root=? AND path=?", tuple(MAYBE_CHAT)), (
            "SELECT 1 FROM taken JOIN entries ON entries.id=taken.entry WHERE day<>'' AND root=? AND path=?", tuple(IMAGES))
        with self.lock:
            chats, photos = ({(row["root"], row["path"]) for row in rows if row["path"].lower().endswith(extensions) and self.reader.execute(question, (row["root"], row["path"])).fetchone()}
                             for question, extensions in asked)
        return chats, photos

    def _touch(self, touched: list[tuple[int, int]]) -> None:
        with self.lock:
            self.writer.execute("BEGIN IMMEDIATE")
            self.writer.executemany("UPDATE entries SET seen=? WHERE id=?", touched)
            self.writer.execute("COMMIT")
        touched.clear()

    def _write(self, identifier, root_id, path, name, extension, is_dir, size, modified, wants_text, full, seen, reads) -> None:
        state, content = "none", ""
        if wants_text:
            try:
                content = text_of(Path(full), extension, size)
                state = "read" if content is not None else "skipped"
            except (Unreadable, MemoryError):  # one file that is too much does not end the index
                state = "failed"
        folder = path.rpartition("/")[0]
        with self.lock:
            # Reading took a while. If the owner erased the index or closed this folder meanwhile, that choice wins.
            level = self.reading.level(root_id, folder)
            if self.paused or self.stopping or level == NONE or self.reading.fixed(root_id, path):
                return
            if level == NAMES:
                state, content, reads = "none", "", False
            self.writer.execute("BEGIN IMMEDIATE")
            try:
                if identifier is None:
                    identifier = self.writer.execute(
                        "INSERT INTO entries(root, path, name, extension, is_dir, size, modified, text_state, seen, reads) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (root_id, path, name, extension, int(is_dir), size, modified, state, seen, int(reads)),
                    ).lastrowid
                else:
                    self.writer.execute("UPDATE entries SET size=?, modified=?, is_dir=?, extension=?, text_state=?, seen=?, reads=? WHERE id=?",
                                        (size, modified, int(is_dir), extension, state, seen, int(reads), identifier))
                    for table, key in (("words", "rowid"), ("pieces", "entry"), ("meaning", "entry"), ("chats", "entry"), ("taken", "entry")):
                        self.writer.execute(f"DELETE FROM {table} WHERE {key}=?", (identifier,))
                self.writer.execute("INSERT INTO words(rowid, name, folder, content) VALUES (?,?,?,?)", (identifier, name, folder, content or ""))
                self.writer.execute("COMMIT")
            except BaseException:
                self.writer.execute("ROLLBACK")
                raise

    def _forget(self, where: str, values: tuple) -> None:
        with self.lock:
            self.writer.execute("BEGIN IMMEDIATE")
            try:
                for table, key in (("words", "rowid"), ("pieces", "entry"), ("meaning", "entry"), ("chats", "entry"), ("taken", "entry")):
                    self.writer.execute(f"DELETE FROM {table} WHERE {key} IN (SELECT id FROM entries WHERE {where})", values)
                self.writer.execute(f"DELETE FROM entries WHERE {where}", values)
                self.writer.execute("COMMIT")
            except sqlite3.DatabaseError as error:
                if self.writer.in_transaction:
                    self.writer.execute("ROLLBACK")
                if not self._maybe_damaged(error) or where != "1=1":
                    raise

    def _maybe_damaged(self, error: sqlite3.DatabaseError) -> bool:
        """A file that is damaged somewhere further on is noticed only when it is read there. Then it is made again,
        as at the start: it holds nothing that cannot be read again from the files themselves."""
        if not any(sign in str(error) for sign in ("malformed", "not a database", "corrupt")):
            return False
        # Made again by the thread of the rounds, between two rounds: that thread also reads outside the lock, and a
        # connection closed under it would bring the whole process down.
        self.damaged = True
        self.request()
        return True

    def _remake(self) -> None:
        with self.lock:
            logging.error("The search index was damaged; it is made again")
            for connection in (self.writer, self.reader):
                connection.close()
            for suffix in ("", "-wal", "-shm"):
                Path(f"{self.path}{suffix}").unlink(missing_ok=True)
            self._open()
            for report in self.reports.values():
                report.update(state="waiting", finished=None)
            self.damaged = False

    def _has(self, root_id: str) -> bool:
        with self.lock:
            return self.writer.execute("SELECT 1 FROM entries WHERE root=? LIMIT 1", (root_id,)).fetchone() is not None

    def forget_root(self, root_id: str) -> None:
        """Everything found in a storage place, and then out of the file too: merged away, rewritten, the log of writes
        emptied (for a place that became traceless; it may take a while on a large index)."""
        self._forget("root=?", (root_id,))
        with self.lock:
            self.writer.execute("INSERT INTO words(words) VALUES('optimize')")
            self.writer.execute("VACUUM")
            self.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def forget_path(self, root_id: str, path: str) -> None:
        """Nothing lies here any more: what was found here goes now, before another file gets the name and its old words."""
        self._forget("root=? AND (path=? OR (path>=? AND path<?))", (root_id, path, f"{path}/", f"{path}0"))

    def forget_closed(self, root_id: str, path: str) -> None:
        """After a choice of the owner: what may not be known or read any more goes now, not at the next round."""
        condition, values = ("path=? OR path>=? AND path<?", (path, f"{path}/", f"{path}0")) if path else ("1=1", ())
        with self.lock:  # all of it at once: nothing is written in between that escapes it
            self._forget_closed(root_id, condition, values)

    def _forget_closed(self, root_id: str, condition: str, values: tuple) -> None:
        with self.lock:
            rows = self.writer.execute(f"SELECT id, path, is_dir, reads FROM entries WHERE root=? AND ({condition})", (root_id, *values)).fetchall()
        levels: dict[str, str] = {}
        gone, unread = [], []
        for row in rows:
            folder = row["path"] if row["is_dir"] else row["path"].rpartition("/")[0]
            level = levels.setdefault(folder, self.reading.level(root_id, folder))
            if level == NONE or self.reading.fixed(root_id, row["path"]):
                gone.append((row["id"],))
            elif level == NAMES and row["reads"]:
                unread.append((row["id"],))
        with self.lock:
            self.writer.execute("BEGIN IMMEDIATE")
            for table, key in (("words", "rowid"), ("pieces", "entry"), ("meaning", "entry"), ("chats", "entry"), ("taken", "entry"), ("entries", "id")):
                self.writer.executemany(f"DELETE FROM {table} WHERE {key}=?", gone)
            self.writer.executemany("UPDATE words SET content='' WHERE rowid=?", unread)
            for table in ("pieces", "meaning", "chats", "taken"):
                self.writer.executemany(f"DELETE FROM {table} WHERE entry=?", unread)
            self.writer.executemany("UPDATE entries SET text_state='none', reads=0 WHERE id=?", unread)
            self.writer.execute("COMMIT")

    # ---- control -------------------------------------------------------------------------------------------------

    def rebuild(self) -> None:
        """Forget everything and start again."""
        self._forget("1=1", ())
        for report in self.reports.values():
            report.update(state="waiting", finished=None)
        self.paused = False
        self.request()

    def clear(self) -> None:
        """Delete all derived data and stay off until the owner turns it on again."""
        self.paused = True
        with self.lock:
            self._forget("1=1", ())
            self.writer.execute("VACUUM")
            self.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for report in self.reports.values():
            report.update(state="off", finished=None)

    def status(self, root_id: str) -> str:
        return "off" if self.paused else self.reports[root_id]["state"]

    def overview(self, scopes: list[Scope] | None = None) -> dict:
        """What is read and what is kept, for the privacy page."""
        roots = []
        for root in self._everything() if scopes is None else scopes:
            condition, values = self._place(root, root.folder, show_hidden=True)
            with self.lock:
                counts = {row["text_state"]: row["count"] for row in self.reader.execute(
                    f"SELECT text_state, count(*) AS count FROM entries WHERE {condition} GROUP BY text_state", values)}
            by_state = {state: counts.get(state, 0) for state in ("none", "read", "skipped", "failed")}
            roots.append({
                "id": root.id, "label": root.label, "state": self.status(root.storage.id), "finished": self.reports[root.storage.id]["finished"],
                "level": self.reading.level(*root.place("")), "reads_text": self.reading.level(*root.place("")) == ALL, "excluded": self._left_out(root), "items": sum(by_state.values()),
                "text": by_state["read"], "skipped": by_state["skipped"], "failed": by_state["failed"],
            })
        size = sum(file.stat().st_size for suffix in ("", "-wal") if (file := Path(f"{self.path}{suffix}")).exists())
        return {"roots": roots, "bytes": size, "paused": self.paused}

    # ---- search --------------------------------------------------------------------------------------------------

    def _left_out(self, scope: Scope) -> list[str]:
        """The closed folders within this place."""
        places = {*scope.storage.exclude, *(choice.path for choice in self.reading.below(scope.storage.id, scope.folder) if choice.level == NONE)}
        return sorted(clean for place in places if (clean := scope.inside(place)))

    def _everything(self) -> list[Scope]:
        return [whole(root) for root in self.config.roots.values()]

    def search(self, text: object | Query, *, places: list[tuple[Scope, str]] | None = None, show_hidden: bool = False, limit: int = 200, around: bool = True) -> list[dict]:
        """Files in which every word occurs, in the name, the folder or the text. Names weigh most. `around`: with the words
        around the match; for a long list that is work for nothing, and `around_matches` does it for the part that is shown.

        `places` are scopes, each with the folder (an address in the storage) to look in. The answer has storage addresses too.
        """
        query = text if isinstance(text, Query) else replace(parse(text), period=None)
        if places is None:
            places = [(scope, scope.folder) for scope in self._everything()]
        if not places:
            return []
        long_words = self._long(query)
        conditions, values = self.conditions(query, places, show_hidden)
        for word in query.words:
            if len(word) < SHORTEST_WORD:
                conditions.append("instr(lower(entries.name), lower(?)) > 0")
                values.append(word)
        columns = "entries.root, entries.path, entries.name, entries.is_dir, entries.size, entries.modified, entries.id, entries.extension, "
        columns += "EXISTS (SELECT 1 FROM chats WHERE chats.entry=entries.id AND chat=1) AS chat, (SELECT day FROM taken WHERE taken.entry=entries.id) AS day"
        if long_words:
            match = self._match(long_words, places)
            snippet = "snippet(words, 2, char(2), char(3), '…', 64)" if around else "''"
            statement = (
                f"SELECT {columns}, {snippet} AS snippet, bm25(words, 10.0, 3.0, 1.0) AS score "
                "FROM words CROSS JOIN entries ON entries.id = words.rowid WHERE words MATCH ?"
                + "".join(f" AND {condition}" for condition in conditions) + " ORDER BY score, entries.modified DESC LIMIT ?"
            )
            values = [match, *values, limit]
        else:
            statement = f"SELECT {columns}, '' AS snippet FROM entries WHERE {' AND '.join(conditions)} ORDER BY entries.modified DESC LIMIT ?"
            values = [*values, limit]
        with self.lock:
            try:
                rows = self.reader.execute(statement, values).fetchall()
            except sqlite3.DatabaseError as error:
                self._maybe_damaged(error)
                raise
        return [self._result(row) for row in rows]

    @staticmethod
    def _long(query: Query) -> list[str]:
        return [word for word in query.words if len(word) >= SHORTEST_WORD]

    @staticmethod
    def _match(words: list[str], places: list[tuple[Scope, str]]) -> str:
        """The folder column holds the full address. A word that stands above a scope would match everything in it, and so
        tell what those folders are called; such a word is only looked for in names and text."""
        above = [folded(scope.folder) for scope, _ in places if scope.folder]
        telling = {word for word in words if above and ("/" in word or any(folded(word) in folder for folder in above))}
        return " AND ".join(("{name content} : " if word in telling else "") + '"' + word.replace('"', '""') + '"' for word in words)

    def around_matches(self, query: Query, places: list[tuple[Scope, str]], identifiers: list[int]) -> dict[int, list]:
        """The words around the match, for these files."""
        words, found = self._long(query), {}
        for start in range(0, len(identifiers) if words and places else 0, 500):
            some = identifiers[start:start + 500]
            with self.lock:
                rows = self.reader.execute(
                    f"SELECT rowid, snippet(words, 2, char(2), char(3), '…', 64) AS snippet FROM words WHERE words MATCH ? AND rowid IN ({','.join('?' * len(some))})",
                    (self._match(words, places), *some)).fetchall()
            found.update({row["rowid"]: around for row in rows if (around := self._around(row["snippet"]))})
        return found

    @staticmethod
    def _place(scope: Scope, folder: str, show_hidden: bool) -> tuple[str, list]:
        """One place as a condition. Hidden is what is hidden within the scope; how it lies in the storage does not count."""
        condition, values = "entries.root = ?", [scope.storage.id]
        if folder:
            condition += " AND entries.path >= ? AND entries.path < ?"
            values += [f"{folder}/", f"{folder}0"]
        if not show_hidden:
            condition += " AND instr('/' || substr(entries.path, ?), '/.') = 0"
            values.append(len(scope.folder) + 2 if scope.folder else 1)
        return condition, values

    @staticmethod
    def parsed(text: object) -> Query:
        return parse(text)

    def conditions(self, query: Query, places: list[tuple[Scope, str]], show_hidden: bool) -> tuple[list[str], list]:
        parts = [self._place(scope, folder, show_hidden) for scope, folder in places]
        if query.period is not None:
            # The time an address tells is read from the part inside each place: the names of folders above it are not someone's to learn.
            for number, (scope, _) in enumerate(places):
                condition, some = query.period.condition(f"substr(entries.path, {len(scope.folder) + 2})" if scope.folder else "entries.path")
                parts[number] = f"{parts[number][0]} AND {condition}", [*parts[number][1], *some]
        conditions = ["(" + " OR ".join(f"({condition})" for condition, _ in parts) + ")"]
        values = [value for _, some in parts for value in some]
        if query.folders_only:
            conditions.append("entries.is_dir = 1")
        if query.extensions is not None:
            conditions.append(f"entries.extension IN ({','.join('?' * len(query.extensions))})")
            values += sorted(query.extensions)
        if query.before is not None:
            conditions.append("entries.modified < ?")
            values.append(int(query.before * 1e9))
        if query.after is not None:
            conditions.append("entries.modified >= ?")
            values.append(int(query.after * 1e9))
        if query.left_out:
            conditions.append(without(query.left_out))
        return conditions, values

    @staticmethod
    def _result(row: sqlite3.Row) -> dict:
        return {"root": row["root"], "path": row["path"], "snippet": SearchIndex._around(row["snippet"]), "entry": row["id"], "sort": sort_of(row["extension"], bool(row["is_dir"]), bool(row["chat"]), bool(row["day"]))}

    @staticmethod
    def _around(snippet: str) -> list | None:
        """A list of [text, is_match], so a client can mark the words without reading markup."""
        pieces = []
        if "\x02" in snippet:
            for index, part in enumerate(snippet.replace("\x03", "\x02").split("\x02")):
                if part:
                    pieces.append([part, index % 2 == 1])
        return pieces or None
