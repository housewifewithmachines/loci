"""Versioned application metadata with serialized access and no file contents."""

from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import hmac
import json
import math
from pathlib import Path
import secrets
import sqlite3
import threading
import time
import uuid

from .errors import AppError
from .kinds import KINDS


SCHEMA = 6
OWNER = "owner"  # the first person; everything from before there were several is theirs
KEPT_VERSIONS = 20  # the newest; further back one of every hour (KEPT_HOURS) and of every day (KEPT_DAYS)
KEPT_HOURS, KEPT_DAYS = 48, 90
KEPT_ACTIVITY = 500
KEPT_JOURNAL = 200
HASH_ROUNDS = 600_000
MIGRATIONS = (
    """
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE favorites (root TEXT NOT NULL, path TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(root, path));
    CREATE TABLE versions (
        id TEXT PRIMARY KEY, root TEXT NOT NULL, path TEXT NOT NULL, created REAL NOT NULL,
        sha256 TEXT NOT NULL, size INTEGER NOT NULL, object TEXT NOT NULL
    );
    CREATE INDEX versions_path ON versions(root, path, created DESC);
    CREATE TABLE shares (
        token TEXT PRIMARY KEY, root TEXT NOT NULL, path TEXT NOT NULL, created REAL NOT NULL,
        expires REAL NOT NULL, downloads INTEGER NOT NULL DEFAULT 0, max_downloads INTEGER,
        password_hash TEXT, disabled INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE trash (
        id TEXT PRIMARY KEY, root TEXT NOT NULL, original_path TEXT NOT NULL, deleted REAL NOT NULL,
        object TEXT NOT NULL, is_dir INTEGER NOT NULL, size INTEGER NOT NULL, name TEXT NOT NULL
    );
    CREATE TABLE activity (
        id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, action TEXT NOT NULL,
        root TEXT NOT NULL, path TEXT NOT NULL
    );
    """,
    # 2: the trash lives beside the files (workspace.py), so a row no longer names a stored object. The old table stays
    # under another name: its objects are zip files in the state folder, and a person decides about them.
    """
    ALTER TABLE trash RENAME TO trash_v1;
    CREATE TABLE trash (
        id TEXT PRIMARY KEY, root TEXT NOT NULL, original_path TEXT NOT NULL, deleted REAL NOT NULL,
        is_dir INTEGER NOT NULL, size INTEGER NOT NULL, name TEXT NOT NULL
    );
    CREATE TABLE journal (id TEXT PRIMARY KEY, created REAL NOT NULL, action TEXT NOT NULL, steps TEXT NOT NULL);
    CREATE INDEX journal_created ON journal(created);
    """,
    # 3: a share link is kept as its SHA-256, like a password: whoever reads this database cannot use the links in it.
    "UPDATE shares SET token = fingerprint(token);",
    # 4: several people. What belongs to a person carries their id; a setting of the installation has none.
    """
    CREATE TABLE users (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, login TEXT NOT NULL UNIQUE, admin INTEGER NOT NULL, sharing INTEGER NOT NULL,
        disabled INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, password TEXT, invite TEXT, invite_expires REAL
    );
    INSERT INTO users(id, name, login, admin, sharing, created) VALUES ('owner', '', '', 1, 1, unixepoch());
    CREATE TABLE scopes (
        id TEXT PRIMARY KEY, user TEXT NOT NULL, root TEXT NOT NULL, folder TEXT NOT NULL, label TEXT NOT NULL, writable INTEGER NOT NULL
    );
    CREATE INDEX scopes_user ON scopes(user);
    CREATE TABLE sessions (id TEXT PRIMARY KEY, user TEXT NOT NULL, created REAL NOT NULL, seen REAL NOT NULL, device TEXT NOT NULL);
    CREATE INDEX sessions_user ON sessions(user);
    ALTER TABLE settings RENAME TO settings_v3;
    CREATE TABLE settings (user TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(user, key));
    INSERT INTO settings SELECT CASE key WHEN 'index_paused' THEN '' ELSE 'owner' END, key, value FROM settings_v3;
    DROP TABLE settings_v3;
    ALTER TABLE favorites RENAME TO favorites_v3;
    CREATE TABLE favorites (user TEXT NOT NULL, root TEXT NOT NULL, path TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(user, root, path));
    INSERT INTO favorites SELECT 'owner', root, path, created FROM favorites_v3;
    DROP TABLE favorites_v3;
    ALTER TABLE activity ADD COLUMN user TEXT NOT NULL DEFAULT 'owner';
    ALTER TABLE journal ADD COLUMN user TEXT NOT NULL DEFAULT 'owner';
    ALTER TABLE shares ADD COLUMN user TEXT NOT NULL DEFAULT 'owner';
    CREATE INDEX activity_user ON activity(user, id);
    """,
    # 5: agents are users with a key and an end date, and without a password.
    """
    ALTER TABLE users ADD COLUMN agent INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE users ADD COLUMN access_key TEXT;
    ALTER TABLE users ADD COLUMN expires REAL;
    CREATE UNIQUE INDEX users_key ON users(access_key) WHERE access_key IS NOT NULL;
    """,
    # 6: what Loci may read, folder by folder (reading.py).
    "CREATE TABLE reading (root TEXT NOT NULL, path TEXT NOT NULL, level TEXT NOT NULL, PRIMARY KEY(root, path));",
)
SWITCHES = {"show_hidden", "inspector", "autosave", *(f"find_{kind}" for kind in KINDS)}
CHOICES = {
    "theme": {"system", "light", "dark"},
    "density": {"comfortable", "compact"},
    "view": {"grid", "list", "gallery"},
    "sort": {"name", "modified", "size"},
    "direction": {"asc", "desc"},
    "language": {"auto", "en", "nl"},
    "accent": {"saffron", "coral", "sage", "blue", "lavender", "graphite", "signature"},
}
WITHIN = "root=? AND (path=? OR (path>=? AND path<?))"


def fingerprint(share_id: str) -> str:
    return hashlib.sha256(share_id.encode("utf-8")).hexdigest()


def within(root: str, path: str) -> tuple[str, str, str, str]:
    """Values for `WITHIN`: the item itself and everything in it ('0' is the character after '/')."""
    return root, path, f"{path}/", f"{path}0"


def _too_many(versions: list, now: float) -> list:
    """The versions that may go, of a list with the newest first. Saving happens by itself while someone writes, so the last
    twenty can be the work of two minutes. The first one of every hour and of every day stays as well: how it was before."""
    first = {}
    for version in versions:  # from new to old: what is written last under a key is the first of that hour or day
        age, moment = now - version["created"], time.localtime(version["created"])
        if age < KEPT_HOURS * 3600:
            first["hour", *moment[:4]] = version["id"]
        if age < KEPT_DAYS * 86400:
            first["day", *moment[:3]] = version["id"]
    keep = set(first.values())
    return [version for version in versions[KEPT_VERSIONS:] if version["id"] not in keep]


class Store:
    def __init__(self, data_dir: Path):
        self.on_relocate = lambda: None
        self.on_gone: list = []  # who wants to hear at once that nothing lies at a path any more (the search index)
        self.objects = data_dir / "objects"
        self.objects.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.path = data_dir / "loci.db"
        self.connection = sqlite3.connect(self.path, timeout=10, check_same_thread=False, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.create_function("fingerprint", 1, fingerprint, deterministic=True)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA busy_timeout=10000")
        try:
            self._migrate()
        except BaseException:
            self.connection.close()
            raise

    def _migrate(self) -> None:
        version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA:
            raise RuntimeError("The Loci database uses a newer unsupported schema")
        if 0 < version < SCHEMA:
            self._keep_copy(version)
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            self.connection.executescript(f"BEGIN IMMEDIATE;{script}PRAGMA user_version={number};COMMIT;")

    def _keep_copy(self, version: int) -> None:
        """An earlier version of Loci cannot read what comes next. With this copy there is a way back."""
        copy = self.path.with_name(f"loci-schema-{version}.db")
        if copy.exists():
            return
        unfinished = copy.with_suffix(".new")
        unfinished.unlink(missing_ok=True)
        target = sqlite3.connect(unfinished)
        try:
            self.connection.backup(target)
        finally:
            target.close()
        unfinished.chmod(0o600)
        unfinished.replace(copy)

    def close(self) -> None:
        with self.lock:
            self.connection.close()

    def rows(self, statement: str, values: tuple = ()) -> list[sqlite3.Row]:
        """Reads take the lock too: one connection serves all request threads."""
        with self.lock:
            return self.connection.execute(statement, values).fetchall()

    @contextmanager
    def transaction(self):
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
            else:
                self.connection.execute("COMMIT")

    # ---- recent --------------------------------------------------------------------------------------------------

    def activity(self, user: str, action: str, root: str, path: str) -> None:
        with self.transaction() as connection:
            connection.execute("INSERT INTO activity(user, created, action, root, path) VALUES (?, ?, ?, ?, ?)", (user, time.time(), action, root, path))
            connection.execute("DELETE FROM activity WHERE user=? AND id <= (SELECT id FROM activity WHERE user=? ORDER BY id DESC LIMIT 1 OFFSET ?)", (user, user, KEPT_ACTIVITY))

    def recent(self, user: str, actions: set[str], limit: int = 100) -> list[dict]:
        """The last time each file was touched, newest first."""
        marks = ",".join("?" * len(actions))
        return [dict(row) for row in self.rows(
            f"SELECT max(created) AS created, root, path FROM activity WHERE user=? AND action IN ({marks}) GROUP BY root, path ORDER BY created DESC LIMIT ?",
            (user, *sorted(actions), limit),
        )]

    # ---- settings ------------------------------------------------------------------------------------------------

    def settings(self, user: str) -> dict:
        try:
            return {row["key"]: json.loads(row["value"]) for row in self.rows("SELECT key, value FROM settings WHERE user=?", (user,))}
        except ValueError:
            raise RuntimeError("The settings table contains invalid JSON") from None

    def update_settings(self, user: str, updates: dict) -> dict:
        for key, value in updates.items():
            if key in SWITCHES:
                if not isinstance(value, bool):
                    raise AppError(400, "invalid_setting", "A switch is either on or off.")
            elif key == "places":  # the order of the storage places in the sidebar, and those that are not in it
                if not isinstance(value, dict) or set(value) != {"order", "hidden"} or not all(
                        isinstance(some, list) and len(some) <= 200 and all(isinstance(place, str) and len(place) <= 80 for place in some) for some in value.values()):
                    raise AppError(400, "invalid_setting", "A setting has a value that is not valid.")
            elif key not in CHOICES:
                raise AppError(400, "invalid_setting", "One of the settings is unknown.")
            elif not isinstance(value, str) or value not in CHOICES[key]:
                raise AppError(400, "invalid_setting", "A setting has a value that is not valid.")
        self.settings(user)  # unreadable settings are not written over
        self._write_settings(user, updates)
        return self.settings(user)

    def _write_settings(self, user: str, updates: dict) -> None:
        with self.transaction() as connection:
            connection.executemany(
                "INSERT INTO settings(user, key, value) VALUES (?, ?, ?) ON CONFLICT(user, key) DO UPDATE SET value=excluded.value",
                [(user, key, json.dumps(value)) for key, value in updates.items()],
            )

    def system(self, key: str) -> object:
        """A setting of the installation, or None."""
        return self.settings("").get(key)

    def set_system(self, key: str, value: object) -> None:
        self._write_settings("", {key: value})

    def index_paused(self) -> bool:
        return self.settings("").get("index_paused", False)

    def pause_index(self, paused: bool) -> None:
        self._write_settings("", {"index_paused": paused})

    # ---- favorites -----------------------------------------------------------------------------------------------

    def favorite(self, user: str, root: str, path: str, enabled: bool) -> None:
        with self.transaction() as connection:
            if enabled:
                connection.execute("INSERT OR IGNORE INTO favorites(user, root, path, created) VALUES (?, ?, ?, ?)", (user, root, path, time.time()))
            else:
                connection.execute("DELETE FROM favorites WHERE user=? AND root=? AND path=?", (user, root, path))

    def favorites(self, user: str) -> list[dict]:
        return [dict(row) for row in self.rows("SELECT root, path, created FROM favorites WHERE user=? ORDER BY created DESC", (user,))]

    # ---- versions ------------------------------------------------------------------------------------------------

    def new_object(self) -> tuple[str, Path]:
        """A fresh name in the version store."""
        name = f"version-{uuid.uuid4().hex}"
        return name, self.objects / name

    def add_version(self, root: str, path: str, sha256: str, size: int, object_name: str) -> None:
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO versions(id, root, path, created, sha256, size, object) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (uuid.uuid4().hex, root, path, time.time(), sha256, size, object_name),
            )
            old = _too_many(connection.execute("SELECT id, object, created FROM versions WHERE root=? AND path=? ORDER BY created DESC", (root, path)).fetchall(), time.time())
            connection.executemany("DELETE FROM versions WHERE id=?", [(row["id"],) for row in old])
        for row in old:
            (self.objects / row["object"]).unlink(missing_ok=True)

    def versions(self, root: str, path: str) -> list[dict]:
        return [dict(row) for row in self.rows(
            "SELECT id, created, sha256, size FROM versions WHERE root=? AND path=? ORDER BY created DESC", (root, path)
        )]

    def version(self, root: str, path: str, version_id: str) -> sqlite3.Row:
        found = self.rows("SELECT object, sha256, size FROM versions WHERE id=? AND root=? AND path=?", (version_id, root, path))
        if not found:
            raise AppError(404, "not_found", "This version no longer exists.")
        return found[0]

    # ---- files that move or go -----------------------------------------------------------------------------------

    def relocate(self, root: str, old: str, new_root: str, new: str) -> None:
        """Favorites, versions and share links follow a file or folder to its new place."""
        with self.transaction() as connection:
            for table in ("favorites", "versions", "shares", "reading"):
                connection.execute(
                    f"UPDATE OR REPLACE {table} SET root=?, path=? || substr(path, ?) WHERE {WITHIN}",
                    (new_root, new, len(old) + 1, *within(root, old)),
                )
            if new_root == root:  # and what was thrown away from inside it goes back to where that folder is now
                connection.execute("UPDATE trash SET original_path=? || substr(original_path, ?) WHERE root=? AND (original_path=? OR (original_path>=? AND original_path<?))",
                                   (new, len(old) + 1, *within(root, old)))
            connection.execute("DELETE FROM settings WHERE user='' AND key='moving'")
        self.on_relocate()
        self.gone(root, old)

    def intend(self, old: tuple[str, str] | None, new: tuple[str, str] | None) -> None:
        """Written down before something gets another place on the disk, and taken away together with the change here (relocate)."""
        self.set_system("moving", [old, new] if old else None)

    def move_versions(self, root: str, old: str, new: str, before: float = math.inf) -> None:
        """Earlier versions go into the trash with their file, and out of it again. They would otherwise belong to whatever gets its name next."""
        with self.transaction() as connection:
            connection.execute(f"UPDATE versions SET path=? || substr(path, ?) WHERE {WITHIN} AND created<?", (new, len(old) + 1, *within(root, old), before))
            if before == math.inf:  # and the choices about reading it, or they would belong to what gets its name next
                self._move_reading(connection, root, old, new)
        if before == math.inf:
            self.gone(root, old)

    def gone(self, root: str, path: str) -> None:
        for listener in self.on_gone:
            listener(root, path)

    def copy_reading(self, root: str, old: str, new: str, new_root: str | None = None) -> None:
        with self.transaction() as connection:
            connection.execute(f"INSERT OR REPLACE INTO reading(root, path, level) SELECT ?, ? || substr(path, ?), level FROM reading WHERE {WITHIN}",
                               (new_root or root, new, len(old) + 1, *within(root, old)))

    def move_reading(self, root: str, old: str, new: str) -> None:
        with self.transaction() as connection:
            self._move_reading(connection, root, old, new)

    @staticmethod
    def _move_reading(connection, root: str, old: str, new: str) -> None:
        connection.execute(f"UPDATE OR REPLACE reading SET path=? || substr(path, ?) WHERE {WITHIN}", (new, len(old) + 1, *within(root, old)))

    def forget_versions(self, root: str, path: str, before: float) -> None:
        """What was kept of a file that is gone, when another has its name now."""
        with self.transaction() as connection:
            objects = [row["object"] for row in connection.execute(f"SELECT object FROM versions WHERE {WITHIN} AND created<?", (*within(root, path), before))]
            connection.execute(f"DELETE FROM versions WHERE {WITHIN} AND created<?", (*within(root, path), before))
        for name in objects:
            (self.objects / name).unlink(missing_ok=True)

    def set_reading(self, root: str, path: str, level: str | None) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM reading WHERE root=? AND path=?", (root, path))
            if level:
                connection.execute("INSERT INTO reading(root, path, level) VALUES (?, ?, ?)", (root, path, level))

    KEPT_FOR_PEOPLE = ("versions", "trash", "trash_v1")  # earlier contents and thrown-away files: never wiped on their own

    def forget_root(self, root: str) -> int:
        """What is remembered of a storage place that became traceless: stars, share links, choices, scopes, recent files.
        Earlier versions and the trash are the only copy of something; when there are any, Loci does not start, and says
        how many, so that whoever made the place traceless decides (and keeps a copy first). Returns how many rows went."""
        with self.lock:
            self.connection.execute("PRAGMA secure_delete=ON")  # what is deleted is overwritten, not only let go of
        with self.transaction() as connection:
            tables = [row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
                      if "root" in {column["name"] for column in connection.execute(f"PRAGMA table_info({row['name']})")}]
            kept = {table: connection.execute(f"SELECT count(*) FROM {table} WHERE root=?", (root,)).fetchone()[0] for table in tables if table in self.KEPT_FOR_PEOPLE}
            if any(kept.values()):
                raise RuntimeError(f"The storage place {root} is traceless, but Loci still keeps earlier versions or thrown-away files of it "
                                   f"({', '.join(f'{table}: {count}' for table, count in kept.items() if count)}). Take it back out of the "
                                   "traceless places, restore or erase those, and make it traceless again.")
            gone = sum(connection.execute(f"DELETE FROM {table} WHERE root=?", (root,)).rowcount for table in tables)
        if gone:
            with self.lock:  # out of the log of writes too, and not only at the next checkpoint
                self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return gone

    def checkpoint(self) -> None:
        """What was deleted goes out of the file and the log of writes too, now and not at some later moment."""
        with self.lock:
            self.connection.execute("PRAGMA secure_delete=ON")
            self.connection.execute("VACUUM")
            self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def forget_journal_of(self, root: str, scopes: list[str] = (), known: set[str] = frozenset(), *, stale: bool = False) -> int:
        """Undo steps that name a storage place, a scope of someone in it, or a place that exists no more (a scope taken
        away earlier may have lain in it): only for one that became traceless; its names stay in no history."""
        def places(value: object):
            if isinstance(value, dict):
                for key, item in value.items():
                    if (key == "root" or key.endswith("_root")) and isinstance(item, str):  # root, new_root, ...
                        yield item
                    else:
                        yield from places(item)
            elif isinstance(value, list):
                for item in value:
                    yield from places(item)
        with self.transaction() as connection:
            still = known | {row["id"] for row in connection.execute("SELECT id FROM scopes")}
            gone = {root, *scopes}
            doomed = []
            for row in connection.execute("SELECT id, steps FROM journal"):
                try:
                    named = set(places(json.loads(row["steps"])))
                except ValueError:
                    named = set()
                if named & gone or (stale and named - still):
                    doomed.append((row["id"],))
            connection.executemany("DELETE FROM journal WHERE id=?", doomed)
            return len(doomed)

    def forget(self, root: str, path: str) -> None:
        """The file is gone for good: so are its versions, its star, its share links and what was chosen about reading it."""
        with self.transaction() as connection:
            objects = [row["object"] for row in connection.execute(f"SELECT object FROM versions WHERE {WITHIN}", within(root, path))]
            for table in ("versions", "favorites", "shares", "reading"):
                connection.execute(f"DELETE FROM {table} WHERE {WITHIN}", within(root, path))
        for name in objects:
            (self.objects / name).unlink(missing_ok=True)

    # ---- undo ----------------------------------------------------------------------------------------------------

    def record(self, user: str, action: str, steps: list[dict]) -> str:
        """Remember how to take an action back.

        Roots and paths are those of this person's scopes. A step is {"trash": id}, {"root", "old", "new_root", "new"} for a move, or {"root", "new"} for something new.
        """
        identifier = uuid.uuid4().hex
        with self.transaction() as connection:
            connection.execute("INSERT INTO journal(id, user, created, action, steps) VALUES (?, ?, ?, ?, ?)",
                               (identifier, user, time.time(), action, json.dumps(steps, ensure_ascii=False)))
            connection.execute("DELETE FROM journal WHERE id IN (SELECT id FROM journal WHERE user=? ORDER BY created DESC LIMIT -1 OFFSET ?)", (user, KEPT_JOURNAL))
        return identifier

    def follow(self, before: list[int], now: list[int]) -> None:
        """What can be undone about a file goes on when the file was saved, and so became another one on the disk."""
        with self.transaction() as connection:
            connection.execute("UPDATE journal SET steps=replace(steps, ?, ?)", (f'"is": {json.dumps(before)}', f'"is": {json.dumps(now)}'))

    def undoable(self, user: str, identifier: object) -> dict:
        found = self.rows("SELECT id, action, steps FROM journal WHERE id=? AND user=?", (identifier, user)) if isinstance(identifier, str) else []
        if not found:
            raise AppError(404, "not_found", "This can no longer be undone.")
        return {"id": found[0]["id"], "action": found[0]["action"], "steps": json.loads(found[0]["steps"])}

    def undo_progress(self, identifier: str, remaining: list[dict]) -> None:
        with self.transaction() as connection:
            if remaining:
                connection.execute("UPDATE journal SET steps=? WHERE id=?", (json.dumps(remaining, ensure_ascii=False), identifier))
            else:
                connection.execute("DELETE FROM journal WHERE id=?", (identifier,))

    # ---- trash ---------------------------------------------------------------------------------------------------

    def add_trash(self, identifier: str, root: str, original_path: str, is_dir: bool, size: int, name: str) -> None:
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO trash(id, root, original_path, deleted, is_dir, size, name) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (identifier, root, original_path, time.time(), int(is_dir), size, name),
            )

    def trash(self, limit: int = 500) -> list[dict]:
        """Newest first; a negative limit gives everything."""
        return [{**dict(row), "is_dir": bool(row["is_dir"])} for row in self.rows("SELECT * FROM trash ORDER BY deleted DESC LIMIT ?", (limit,))]

    def trash_count(self) -> int:
        return self.rows("SELECT count(*) AS count FROM trash")[0]["count"]

    def trash_entry(self, trash_id: object) -> sqlite3.Row:
        found = self.rows("SELECT * FROM trash WHERE id=?", (trash_id,)) if isinstance(trash_id, str) else []
        if not found:
            raise AppError(404, "not_found", "This item is no longer in the trash.")
        return found[0]

    def remove_trash(self, trash_id: str) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM trash WHERE id=?", (trash_id,))

    # ---- share links ---------------------------------------------------------------------------------------------

    def create_share(self, user: str, root: str, path: str, expires: float, max_downloads: int | None, password: str | None) -> dict:
        share_id = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
        password_hash = None
        if password:
            salt = secrets.token_bytes(16)
            password_hash = base64.b64encode(salt + self._digest(password, salt)).decode("ascii")
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO shares(token, user, root, path, created, expires, max_downloads, password_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (fingerprint(share_id), user, root, path, time.time(), expires, max_downloads, password_hash),
            )
        # The only moment at which the link itself is known.
        return {"token": share_id, "expires": expires, "max_downloads": max_downloads, "password": bool(password)}

    @staticmethod
    def _digest(password: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, HASH_ROUNDS)

    def shares(self, user: str) -> list[dict]:
        rows = self.rows(
            "SELECT token, root, path, created, expires, downloads, max_downloads, password_hash IS NOT NULL AS password "
            "FROM shares WHERE user=? AND disabled=0 AND expires>? ORDER BY created DESC", (user, time.time())
        )
        return [{**dict(row), "password": bool(row["password"])} for row in rows]

    def shared(self, share_id: str, password: str | None = None, *, passed: bool = False, resuming: bool = False) -> sqlite3.Row:
        """`passed`: the password was given before, and only the rest is looked at. `resuming`: the last download that was allowed goes on."""
        found = self.rows("SELECT * FROM shares WHERE token=?", (fingerprint(share_id),))
        if not found or found[0]["disabled"] or found[0]["expires"] <= time.time():
            raise AppError(404, "not_found", "This share link has expired or was revoked.")
        row = found[0]
        if row["max_downloads"] is not None and row["downloads"] >= row["max_downloads"] and not resuming:
            raise AppError(410, "share_exhausted", "This share link has reached its download limit.")
        if row["password_hash"] and not passed:
            if not password or len(password) > 256:
                raise AppError(401, "password_required", "Enter the password of this share link.")
            stored = base64.b64decode(row["password_hash"], validate=True)
            if not hmac.compare_digest(self._digest(password, stored[:16]), stored[16:]):
                raise AppError(403, "wrong_password", "That password is not right.")
        return row

    def register_download(self, share_id: str) -> None:
        with self.transaction() as connection:
            cursor = connection.execute(
                "UPDATE shares SET downloads=downloads+1 WHERE token=? AND disabled=0 AND expires>? "
                "AND (max_downloads IS NULL OR downloads<max_downloads)", (fingerprint(share_id), time.time())
            )
            if cursor.rowcount != 1:
                raise AppError(410, "share_exhausted", "This share link has expired or has reached its download limit.")

    def revoke_share(self, user: str, key: str) -> None:
        """`key` is the fingerprint, as `shares` gives it."""
        with self.transaction() as connection:
            connection.execute("UPDATE shares SET disabled=1 WHERE token=? AND user=?", (key, user))

    def close_shares(self, root: str, path: str) -> None:
        """The file goes away. A link to it may not come alive again for another file that later gets this name."""
        with self.transaction() as connection:
            connection.execute(f"UPDATE shares SET disabled=1 WHERE {WITHIN}", within(root, path))
