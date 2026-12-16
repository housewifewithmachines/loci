"""People and agents: who they are, how they come in, and which places are theirs.

Nobody ever types a password for someone else. A new person, and someone who forgot, gets an invitation: a link that works
once, with which they choose their own. The owner gets the first one at the command line (`python -m loci invite`).
"""

from __future__ import annotations

import base64
from contextlib import contextmanager
from dataclasses import dataclass, replace
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
import unicodedata
import uuid

from .config import Config
from .errors import AppError, Conflict
from .fs import Filesystem, validate_relative
from .reading import NONE, Reading
from .scopes import Scope, part, whole
from .store import OWNER, Store, fingerprint
from .traceless import present
from .throttle import Throttle


SESSION_SECONDS = 30 * 24 * 3600  # from logging in, however much it is used
INVITE_SECONDS = 7 * 24 * 3600
SEEN_SECONDS = 600  # a session is marked as used at most this often
SHORTEST, LONGEST = 12, 256
COST, BLOCK = 2**17, 8  # scrypt, 128 MB for one attempt
MAX_SCOPES = 50
KEY_START = "loci_"  # so a key that ends up in the wrong place can be found
LONGEST_LIFE = 366 * 24 * 3600


LOCAL = "l."  # the beginning of the value of a login made on this machine itself (see _session)

@dataclass(frozen=True)
class User:
    id: str
    name: str
    admin: bool
    sharing: bool
    session: str = ""  # the one this request came in with; for an agent the fingerprint of its key
    agent: bool = False


def _login(name: str) -> str:
    """The form in which names are compared: 'Élise' and 'élise' are one person."""
    return unicodedata.normalize("NFKC", name).casefold()


def valid_name(name: object) -> str:
    if not isinstance(name, str) or not name.strip() or len(name) > 60 or not name.isprintable():
        raise AppError(400, "invalid_name", "Choose a name of at most 60 characters.")
    name = " ".join(unicodedata.normalize("NFC", name).split())
    if len(_login(name)) > 200:  # some signs become many when they are compared; then logging in would never find it
        raise AppError(400, "invalid_name", "Choose a name of at most 60 characters.")
    return name


def _device(agent: str) -> str:
    """'Chrome on Android': enough to recognise your own telephone in a list."""
    browser = next((name for mark, name in (("Edg", "Edge"), ("OPR/", "Opera"), ("Firefox", "Firefox"), ("Chrome", "Chrome"), ("Safari", "Safari")) if mark in agent), "A browser")
    system = next((name for mark, name in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux")) if mark in agent), "")
    return f"{browser} on {system}" if system else browser


class Accounts:
    def __init__(self, config: Config, store: Store, reading: Reading):
        self.config = config
        self.store = store
        self.reading = reading
        self.throttle = Throttle(5, 60, "login_throttled", "Too many attempts. Wait a minute and try again.")
        self.hashing, self.waiting = threading.BoundedSemaphore(2), threading.BoundedSemaphore(8)

    # ---- passwords -----------------------------------------------------------------------------------------------

    @contextmanager
    def _turn(self):
        """Two at a time: hashing is made to be heavy, and a flood of attempts may not take the machine with it."""
        busy = AppError(429, "busy", "It is a little busy at the door. Try again in a moment.", {"Retry-After": "10"})
        if not self.waiting.acquire(blocking=False):  # whoever waits holds a place that someone who is in already could use
            raise busy
        try:
            if not self.hashing.acquire(timeout=10):
                raise busy
        finally:
            self.waiting.release()
        try:
            yield
        finally:
            self.hashing.release()

    def _digest(self, secret: str, salt: bytes) -> bytes:
        with self._turn():
            return hashlib.scrypt(unicodedata.normalize("NFC", secret).encode("utf-8"), salt=salt, n=COST, r=BLOCK, p=1, maxmem=256 * COST * BLOCK, dklen=32)

    def _seal(self, secret: object, name: str) -> str:
        if not isinstance(secret, str) or not SHORTEST <= len(secret) <= LONGEST:
            raise AppError(400, "invalid_password", "Choose a password of at least 12 characters. A sentence is fine.")
        if _login(secret) == _login(name) or len(set(secret)) < 5:
            raise AppError(400, "invalid_password", "This password is too easy to guess.")
        salt = secrets.token_bytes(16)
        return base64.b64encode(salt + self._digest(secret, salt)).decode("ascii")

    def _fits(self, secret: object, sealed: str | None) -> bool:
        """Takes as long for a name that does not exist, so the time does not tell which names do."""
        stored = base64.b64decode(sealed) if sealed else bytes(48)
        usable = isinstance(secret, str) and len(secret) <= LONGEST
        return hmac.compare_digest(self._digest(secret if usable else "", stored[:16]), stored[16:]) and usable and bool(sealed)

    # ---- coming in -----------------------------------------------------------------------------------------------

    def sign_in(self, name: object, secret: object, agent: str, local: bool = False) -> str:
        """Returns the value for the cookie; only its hash is kept."""
        login = _login(name)[:200] if isinstance(name, str) else ""
        self.throttle.take(f"login {login}")  # apart from other counts: a name of someone's choosing never fills those
        found = self.store.rows("SELECT id, password FROM users WHERE login=? AND disabled=0 AND agent=0", (login,)) if login else []
        if not self._fits(secret, found[0]["password"] if found else None):
            raise AppError(403, "wrong_login", "This name and this password do not belong together.")
        self.throttle.clear(f"login {login}")
        return self._session(found[0]["id"], agent, local)

    def _session(self, user: str, agent: str, local: bool = False) -> str:
        """`local`: made on this machine itself over http. Its value says so (LOCAL), and cannot lose that without being another
        value: such a login always needs the key its page keeps (Application._second_key), whatever a request says it is."""
        value, now = (LOCAL if local else "") + secrets.token_urlsafe(32), time.time()
        with self.store.transaction() as connection:
            connection.execute("DELETE FROM sessions WHERE created<?", (now - SESSION_SECONDS,))
            connection.execute("INSERT INTO sessions(id, user, created, seen, device) VALUES (?, ?, ?, ?, ?)", (fingerprint(value), user, now, now, _device(agent)))
        return value

    def present(self, value: str | None) -> User | None:
        """Who this cookie belongs to, if the session and the person are still welcome."""
        if not value or len(value) > 100:
            return None
        session, now = fingerprint(value), time.time()
        found = self.store.rows("SELECT users.*, sessions.seen FROM sessions JOIN users ON users.id=sessions.user WHERE sessions.id=? AND users.disabled=0 AND sessions.created>?",
                                (session, now - SESSION_SECONDS))
        if not found:
            return None
        if now - found[0]["seen"] > SEEN_SECONDS:
            with self.store.transaction() as connection:
                connection.execute("UPDATE sessions SET seen=? WHERE id=?", (now, session))
        return self._user(found[0], session)

    @staticmethod
    def _user(row: sqlite3.Row, session: str = "") -> User:
        return User(row["id"], row["name"], bool(row["admin"]), bool(row["sharing"]), session, bool(row["agent"]))

    def user(self, identifier: str) -> User | None:
        found = self.store.rows("SELECT * FROM users WHERE id=? AND disabled=0", (identifier,))
        return self._user(found[0]) if found else None

    def owner(self) -> User:
        """The one person of an installation where a proxy does the login."""
        return self.user(OWNER)

    # ---- invitations ---------------------------------------------------------------------------------------------

    def invite(self, identifier: str) -> str:
        """A code that works once. The current password keeps working until it is used."""
        code = secrets.token_urlsafe(24)
        with self.store.transaction() as connection:
            changed = connection.execute("UPDATE users SET invite=?, invite_expires=? WHERE id=? AND agent=0", (fingerprint(code), time.time() + INVITE_SECONDS, identifier))
            if changed.rowcount != 1:
                raise AppError(404, "not_found", "This user does not exist.")
        return code

    def invited(self, code: object) -> sqlite3.Row:
        found = self.store.rows("SELECT * FROM users WHERE invite=? AND invite_expires>? AND disabled=0", (fingerprint(code), time.time())) if isinstance(code, str) and code else []
        if not found:
            raise AppError(404, "invite_gone", "This invitation has been used or has expired. Ask for a new one.")
        return found[0]

    def accept(self, code: object, name: object, secret: object, agent: str, local: bool = False) -> str:
        """Choose a password (and the owner also a name). Every earlier session ends."""
        row = self.invited(code)
        chosen = row["name"] or valid_name(name)
        sealed = self._seal(secret, chosen)
        with self.store.transaction() as connection:
            self._free(connection, chosen, row["id"])
            used = connection.execute("UPDATE users SET name=?, login=?, password=?, invite=NULL, invite_expires=NULL WHERE id=? AND invite=?",
                                      (chosen, _login(chosen), sealed, row["id"], row["invite"]))
            if used.rowcount != 1:
                raise AppError(404, "invite_gone", "This invitation has been used or has expired. Ask for a new one.")
            connection.execute("DELETE FROM sessions WHERE user=?", (row["id"],))
        return self._session(row["id"], agent, local)

    @staticmethod
    def _free(connection: sqlite3.Connection, name: str, identifier: str) -> None:
        if connection.execute("SELECT 1 FROM users WHERE login=? AND id<>?", (_login(name), identifier)).fetchone():
            raise Conflict("There is already someone with this name.")

    # ---- agents --------------------------------------------------------------------------------------------------

    def new_key(self, identifier: object) -> str:
        """The key of an agent. It is shown once; the one before it stops working."""
        key = KEY_START + secrets.token_urlsafe(32)
        with self.store.transaction() as connection:
            if connection.execute("UPDATE users SET access_key=? WHERE id=? AND agent=1", (fingerprint(key), identifier if isinstance(identifier, str) else "")).rowcount != 1:
                raise AppError(404, "not_found", "This agent does not exist.")
        return key

    def agent(self, key: str) -> tuple[User | None, str]:
        """Who has this key, and why it is refused ('' when it is not). An unknown key belongs to nobody."""
        found = self.store.rows("SELECT * FROM users WHERE access_key=? AND agent=1", (fingerprint(key),)) if key.startswith(KEY_START) and len(key) < 100 else []
        if not found:
            return None, "unknown_key"
        user = self._user(found[0], fingerprint(key))
        return user, "switched_off" if found[0]["disabled"] else "expired" if not found[0]["expires"] or found[0]["expires"] <= time.time() else ""

    # ---- your own account ----------------------------------------------------------------------------------------

    def change_password(self, user: User, current: object, new: object, agent: str = "", local: bool = False) -> str:
        """Every session ends, also this one: whoever had a copy of its cookie is out. This device gets a new one at once."""
        key = f"change {user.id}"
        self.throttle.take(key)
        if not self._fits(current, self.store.rows("SELECT password FROM users WHERE id=?", (user.id,))[0]["password"]):
            raise AppError(403, "wrong_password", "Your current password is not right.")
        self.throttle.clear(key)
        sealed = self._seal(new, user.name)
        with self.store.transaction() as connection:
            connection.execute("UPDATE users SET password=?, invite=NULL, invite_expires=NULL WHERE id=?", (sealed, user.id))
            connection.execute("DELETE FROM sessions WHERE user=?", (user.id,))
        return self._session(user.id, agent, local)

    def sessions(self, user: User) -> list[dict]:
        return [{**dict(row), "current": row["id"] == user.session} for row in self.store.rows(
            "SELECT id, created, seen, device FROM sessions WHERE user=? AND created>? ORDER BY seen DESC", (user.id, time.time() - SESSION_SECONDS))]

    def end_session(self, user: User, session: object) -> None:
        with self.store.transaction() as connection:
            connection.execute("DELETE FROM sessions WHERE user=? AND id=?", (user.id, session if isinstance(session, str) else ""))

    # ---- places --------------------------------------------------------------------------------------------------

    def scopes(self, user: User) -> list[Scope]:
        """An administrator has everything; anyone else has what was given."""
        if user.admin:  # a traceless root: the owner only, and only while it is there
            return [whole(root) for root in self.config.roots.values() if not root.traceless or (user.id == OWNER and present(root))]
        found = [part(self.config.roots[row["root"]], row["folder"], identifier=row["id"], label=row["label"], writable=bool(row["writable"]))
                 for row in self.store.rows("SELECT * FROM scopes WHERE user=? ORDER BY rowid", (user.id,))
                 if row["root"] in self.config.roots and not self.config.roots[row["root"]].traceless]
        if not user.agent:
            return found
        return [replace(scope, hidden=lambda clean, scope=scope: self.reading.level(*scope.place(clean)) == NONE)
                for scope in found if self.reading.level(*scope.place("")) != NONE]

    def claimed(self) -> list[tuple[str, str]]:
        """Folders that are someone's scope. Moving one would leave its name free for something that person may not see."""
        return [(row["root"], row["folder"]) for row in self.store.rows("SELECT DISTINCT root, folder FROM scopes WHERE folder<>''")]

    # ---- for the administrator -----------------------------------------------------------------------------------

    def everyone(self) -> list[dict]:
        seen = {row["user"]: row["seen"] for row in self.store.rows("SELECT user, max(seen) AS seen FROM sessions GROUP BY user")}
        scopes: dict[str, list] = {}
        for row in self.store.rows("SELECT * FROM scopes ORDER BY rowid"):
            root = self.config.roots.get(row["root"])
            scopes.setdefault(row["user"], []).append({
                "id": row["id"], "root": row["root"], "folder": row["folder"], "label": row["label"], "writable": bool(row["writable"]),
                "exists": bool(root) and (root.path / row["folder"]).is_dir()})
        return [{
            "id": row["id"], "name": row["name"], "agent": bool(row["agent"]), "expires": row["expires"], "owner": row["id"] == OWNER, "admin": bool(row["admin"]), "sharing": bool(row["sharing"]), "disabled": bool(row["disabled"]),
            "ready": bool(row["access_key"] if row["agent"] else row["password"]), "invited": bool(row["invite"]) and row["invite_expires"] > time.time(), "seen": seen.get(row["id"]), "scopes": scopes.get(row["id"], []),
        } for row in self.store.rows("SELECT * FROM users ORDER BY created")]

    def save(self, body: dict, fs: Filesystem) -> str:
        """Add someone, or change who they are and where they may go. Takes effect at their next request."""
        identifier, name = body.get("id"), valid_name(body.get("name"))
        flags = [body.get(key, False) for key in ("admin", "sharing", "disabled")]
        if not all(isinstance(flag, bool) for flag in flags):
            raise AppError(400, "invalid_setting", "A switch is either on or off.")
        if identifier == OWNER and (not flags[0] or flags[2]):
            raise AppError(409, "owner", "The owner stays an administrator, or nobody could get in any more.")
        agent, expires = body.get("agent") is True, None
        if agent:
            expires = body.get("expires")
            if type(expires) not in {int, float} or not time.time() < expires <= time.time() + LONGEST_LIFE:
                raise AppError(400, "invalid_expiry", "Choose until when this agent may come in, at most a year.")
            if flags[0] or flags[1]:
                raise AppError(400, "invalid_setting", "An agent is never an administrator and shares no links.")
        with fs.lock:  # the same one that renaming a folder takes: between looking and writing it down, the folder stays what it is
            scopes = self._chosen(body.get("scopes", []), fs)
            with self.store.transaction() as connection:
                self._free(connection, name, identifier or "")
                if identifier is None:
                    identifier = uuid.uuid4().hex
                    connection.execute("INSERT INTO users(id, name, login, admin, sharing, disabled, created, agent, expires) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (identifier, name, _login(name), *flags, time.time(), int(agent), expires))
                elif connection.execute("UPDATE users SET name=?, login=?, admin=?, sharing=?, disabled=?, expires=? WHERE id=? AND agent=?", (name, _login(name), *flags, expires, identifier, int(agent))).rowcount != 1:
                    raise AppError(404, "not_found", "This user does not exist.")
                if flags[2]:
                    connection.execute("DELETE FROM sessions WHERE user=?", (identifier,))
                # A scope that stays keeps its identifier, and with it the addresses and the undo of that person.
                known = {(row["root"], row["folder"]): row["id"] for row in connection.execute("SELECT * FROM scopes WHERE user=?", (identifier,))}
                connection.execute("DELETE FROM scopes WHERE user=?", (identifier,))
                connection.executemany("INSERT INTO scopes(id, user, root, folder, label, writable) VALUES (?, ?, ?, ?, ?, ?)", [
                    (known.get((root, folder)) or f"s{secrets.token_hex(6)}", identifier, root, folder, label, writable) for root, folder, label, writable in scopes])
        return identifier

    @staticmethod
    def _chosen(items: object, fs: Filesystem) -> list[tuple[str, str, str, bool]]:
        if not isinstance(items, list) or len(items) > MAX_SCOPES or not all(isinstance(item, dict) for item in items):
            raise AppError(400, "invalid_scope", "Choose at most 50 folders.")
        chosen = {}
        for item in items:
            root, folder, path = fs.path(item.get("root"), validate_relative(item.get("folder", "")))
            if not path.is_dir():
                raise AppError(400, "invalid_scope", "Only a folder can be someone’s place.")
            label = item.get("label") or path.name if folder else root.label
            chosen[root.storage.id, folder] = (root.storage.id, folder, valid_name(label), item.get("writable") is True)
        return list(chosen.values())

    def is_agent(self, identifier: object) -> bool:
        return bool(self.store.rows("SELECT 1 FROM users WHERE id=? AND agent=1", (identifier if isinstance(identifier, str) else "",)))

    def remove(self, identifier: object) -> None:
        """The person goes, with their links, stars and settings. Their files stay: those are files in a folder."""
        if identifier == OWNER:
            raise AppError(409, "owner", "The owner cannot leave.")
        with self.store.transaction() as connection:
            if connection.execute("DELETE FROM users WHERE id=?", (identifier if isinstance(identifier, str) else "",)).rowcount != 1:
                raise AppError(404, "not_found", "This user does not exist.")
            for table in ("sessions", "scopes", "settings", "favorites", "activity", "journal", "shares"):
                connection.execute(f"DELETE FROM {table} WHERE user=?", (identifier,))
