"""The application: who may do what, and which action belongs to which address."""

from __future__ import annotations

import contextlib
import base64
from collections import Counter, OrderedDict
from dataclasses import dataclass, replace
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
from pathlib import Path
import threading
import time
from typing import Callable
from urllib.parse import parse_qs, quote, urlsplit

from . import features, version
from .accounts import Accounts, LOCAL, SESSION_SECONDS, User, valid_name
from .agents import API as AGENT_API, Agents, _bounded
from .audit import Audit
from .chats import Chats
from .config import Config, proof_matches
from .errors import AppError
from .figures import figures
from .fs import IMAGE_EXTENSIONS, Filesystem, join, validate_relative
from .index import SearchIndex, folded
from .kinds import KINDS, kind_of
from .language import LANGUAGES
from .markdown import document_to_markdown
from .meaning import Finder, Meaning
from .model import validate_document
from .operations import Operations, agreement
from .reading import LEVELS, NONE, Reading
from .references import References
from .sharing import SHARE_ID, Sharing
from .store import CHOICES, OWNER, Store, fingerprint
from .text_documents import document_to_text
from .thumbnails import Thumbnails
from .typeset import EXTENSIONS as PRINTABLE, print_pdf
from .web import FileResponse, Handler, Parameters, Response, StreamResponse, disposition, download_type, json_response
from .zipstream import ZipDownload
from . import traceless


STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "__Host-loci"
LOCAL_COOKIE, LOOPBACK = "loci-here", {"127.0.0.1", "localhost", "::1"}
NAMING = {"root", "path", "q", "name", "place"}  # parameters that tell something about files; never in an address
PLAIN_TEXT = {".jsonl", ".txt", ".md", ".markdown", ".csv", ".json", ".yaml", ".yml", ".log", ".py", ".css"}
ACTIVE_CONTENT = {".html", ".htm", ".xhtml", ".svg", ".xml", ".js", ".mjs"}
MARKDOWN = {".md", ".markdown"}
SHOWN_TRASH = 5000  # as many as can go in at once (operations.MAX_SELECTION); `total` says how many there really are
MAX_PRINT = 64 * 1024**2
SELECTION_SECONDS = 600
MOST_SELECTIONS = 10  # of one person at the same time
MADE_BYTES = 128 * 1024**2  # of PDFs that wait to be fetched
RECENT_ACTIONS = {"open", "save_document", "create_document", "upload", "rename", "restore", "restore_version", "share", "move", "copy"}
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/woff2", ".woff2")


def _static_files() -> dict[str, Path]:
    """Address -> file. Nothing outside this table can be asked for."""
    at_the_root = {"favicon.svg", "manifest.webmanifest", "sw.js"}
    return {f"/{file.name}" if file.name in at_the_root else f"/static/{file.relative_to(STATIC).as_posix()}": file
            for file in STATIC.rglob("*") if file.is_file()}


@dataclass(frozen=True)
class Desk:
    """One person at work: what they can reach, and what they can do with it. Made anew for every request, so a change
    in someone's rights counts at once."""
    user: User
    fs: Filesystem
    operations: Operations

    @property
    def scopes(self) -> list:
        return list(self.fs.roots.values())


EACH_KIND = 12  # of every kind, where the kinds stand side by side


class Rankings:
    """The whole order of the last few questions, so that walking on through the results does not ask everything again and
    nothing jumps in between. Only for the one who asked, and only for a little while."""

    KEPT, SECONDS = 8, 600

    def __init__(self):
        self.lock = threading.Lock()
        self.known: OrderedDict[tuple, tuple[float, list[dict]]] = OrderedDict()
        self.epoch = 0

    def get(self, key: tuple, walking: bool, make) -> list[dict]:
        with self.lock:
            made, rows = self.known.get(key, (0, None))
        if walking and rows is not None and time.monotonic() - made < self.SECONDS:
            return rows
        epoch = self.epoch
        rows = make()
        with self.lock:
            if epoch != self.epoch:  # forgotten while it was being made: then this list is not kept either
                return rows
            self.known[key] = time.monotonic(), rows
            self.known.move_to_end(key)
            while len(self.known) > self.KEPT:
                self.known.popitem(last=False)
        return rows

    def forget(self) -> None:
        with self.lock:
            self.known.clear()
            self.epoch += 1



# What may be asked of a traceless root (traceless.py): looking, nothing that leaves something behind.
LOOKING = frozenset({("GET", "/api/v1/bootstrap"), ("GET", "/api/v1/preview"), ("GET", "/api/v1/download"),
                     *(f"/api/v1/ask/{name}" for name in ("list", "folders", "document", "search"))})

class Application:
    def __init__(self, config: Config, *, still: bool = False):
        """`still`: nothing is read or kept up to date in the background, for measuring."""
        self.config = config
        self.store = Store(config.data_dir)
        newly = self._traceless_from_before(config)
        self.names = {root.id: root.label for root in config.roots.values()}
        for root, name in (self.store.system("names") or {}).items():
            if root in config.roots:
                config.roots[root] = replace(config.roots[root], label=name)
        self.reading = Reading(config, self.store)
        self.accounts = Accounts(config, self.store, self.reading)
        self.fs = Filesystem(config, self.accounts.claimed)
        self.operations = Operations(self.fs, self.store, reading=self.reading)
        self.operations.recover()
        self.thumbnails = Thumbnails(config.cache_dir or config.data_dir)
        self.selections: dict[str, tuple[str, list, float]] = {}
        self.made: dict[str, tuple[str, Response, float]] = {}
        self.lock_selections = threading.Lock()
        self.sharing = Sharing(self.store, self.shared_file, STATIC / "share.html")
        self.index = SearchIndex(config, self.reading, paused=still or self.store.index_paused(), camera=self.thumbnails.day, scrub=tuple(newly))

        self.store.on_gone.append(self.index.forget_path)
        self.meaning = Meaning(config.models, self.store, self.index, self.fs, self.thumbnails, available=features.ready("meaning"))
        self.finder = Finder(self.index, self.meaning)
        self.rankings = Rankings()
        traceless.on_release(self.rankings.forget)  # a list made with it stays in memory otherwise
        self.audit = Audit(config.witness if features.ready("agents") else None)
        self.agents = Agents(self.audit, self.index, self.finder, config.limits)
        self.chats = Chats()
        self.references = References(config.data_dir / "reference.key")
        if newly:
            self.references.renew()  # addresses of it from before it became traceless are worth nothing now
        now = sorted(root.id for root in config.roots.values() if root.traceless)
        if now != sorted(self.store.system("traceless") or []):  # written last: a start that stops before this does it all again
            self.store.set_system("traceless", now)
        self.static = _static_files()
        traceless.on_release(self.references.forget_fleeting)
        traceless.on_release(self._forget_made)  # a PDF made while a traceless place was open is not given after it
        self.routes = self._routes()
        self.questions = self._questions()
        self.door = self._door() if config.own_login else {}

    def close(self) -> None:
        self.meaning.close()
        self.index.close()
        self.thumbnails.close()
        self.store.close()

    # ---- access --------------------------------------------------------------------------------------------------

    def dispatch(self, method: str, path: str, query: Parameters, handler: Handler) -> Response | FileResponse | StreamResponse:
        traceless.looking.set(False)  # a thread answers more than one request on a connection: never left over from the last
        traceless.decoded.set(None)
        reading = method in {"GET", "HEAD"}
        if path == "/health" and reading:
            return self.health(query)
        if path in {"/", "/index.html"} and reading:
            return self.static_file(STATIC / "index.html", handler)
        if path in self.static and reading:
            return self.static_file(self.static[path], handler)  # the application itself holds nothing of anyone
        if path.startswith("/s/"):
            return self.sharing.answer(method, path, handler)
        address = ("GET" if reading else method, path)
        if address in self.door:
            self._same_origin(handler)
            return self.door[address](handler)
        if path.startswith(AGENT_API):
            return self.agents.answer(self.desk(self._agent(handler)), method, path, query, handler)
        desk = self.desk(self._who(handler))
        if not reading:
            self._same_origin(handler)
        if NAMING & query.values.keys():
            raise AppError(400, "name_in_address", "Names do not belong in an address. Send them in the body of the request.")
        if not reading and (question := self.questions.get(path)):
            action, query = question, Parameters.of(handler.json_body())
        else:
            action = self.routes.get(address)
        if not action:
            raise AppError(404, "not_found", "This page or action does not exist.")
        traceless.looking.set(address in LOOKING or path in LOOKING)  # each request has its own thread, and so its own value
        result = action(desk, query, handler)
        return result if isinstance(result, (Response, FileResponse, StreamResponse)) else json_response(result)

    def _here(self, handler: Handler) -> bool:
        """On this machine itself, over plain http: the only place where the login cookie is not enough on its own."""
        return not self.config.socket and handler.host_name() in LOOPBACK

    def _cookie(self, handler: Handler, value: str = "", seconds: int = 0) -> tuple[str, str]:
        """The name of the login cookie and the line that sets it. On this machine itself there is no https, and not every browser
        keeps a Secure cookie there; everywhere else it has to be one."""
        here = self._here(handler)
        name = LOCAL_COOKIE if here else COOKIE
        return name, f"{name}={value}; Path=/; Max-Age={seconds};{'' if here else ' Secure;'} HttpOnly; SameSite=Strict"

    def _who(self, handler: Handler) -> User:
        if self.config.own_login:
            value = handler.cookie(self._cookie(handler)[0])
            user = self.accounts.present(value)
            # The key is asked for a login made here, whatever Host this request names, and for any login that comes in here.
            if not user or (value.startswith(LOCAL) or self._here(handler)) and not self._second_key(handler, value):
                raise AppError(401, "login", "Log in to go on.")
            return user
        if not proof_matches(self.config, handler.one_header(self.config.proof_header)):
            raise AppError(403, "authentication", "You are not logged in (any more). Load the page again.")
        return self.accounts.owner()

    def _agent(self, handler: Handler) -> User:
        """By its key and nothing else. That key opens no other door, and no cookie opens this one."""
        kind, _, key = (handler.one_header("Authorization") or "").partition(" ")
        user, reason = self.accounts.agent(key.strip()) if kind == "Bearer" else (None, "")
        if user and not reason:
            return user
        if user and self._worth_telling():  # a key that no longer opens anything, used over and over, does not fill the log either
            self.audit.tell({"kind": "agent", "who": user.id, "name": user.name, "key": user.session[:8], "ask": "enter", "refused": reason})
        elif not user and self._worth_telling():  # a key nobody has (any more): its fingerprint, never the key itself
            self.audit.tell({"kind": "agent", "who": None, "name": "", "key": fingerprint(key.strip())[:8] if key.strip() else "", "ask": "enter", "refused": "unknown_key"})
        raise AppError(401, "key", "This key does not open anything (any more).", {"WWW-Authenticate": 'Bearer realm="Loci"'})

    def _worth_telling(self) -> bool:
        """Unknown keys are written down, but a flood of them does not fill the log: at most sixty a minute."""
        now = time.monotonic()
        with self.lock_selections:
            self.unknown = [moment for moment in getattr(self, "unknown", []) if now - moment < 60][-60:]
            if len(self.unknown) >= 60:
                return False
            self.unknown.append(now)
            return True

    def desk(self, user: User) -> Desk:
        fs = self.fs.seen_by(self.accounts.scopes(user))
        return Desk(user, fs, Operations(fs, self.store, user.id, self.reading))

    def shared_file(self, user_id: str, storage_id: str, full: str) -> Path:
        user = self.accounts.user(user_id)
        if not user or not user.sharing:
            raise AppError(404, "not_found", "This share link has expired or was revoked.")
        fs = self.desk(user).fs
        root, clean = fs.find(storage_id, full)
        return fs.path(root.id, clean, allow_root=False)[2]

    @staticmethod
    def _same_origin(handler: Handler) -> None:
        """A page of another site can make a browser send a form, but not this header, and not our own Origin."""
        if handler.one_header("X-Loci-Request") != "fetch":
            raise AppError(403, "csrf", "This request lacks the security header.")
        if urlsplit(handler.one_header("Origin") or "").netloc.lower() != handler.site().lower():
            raise AppError(403, "origin", "The origin of this request is not allowed.")

    def health(self, query: Parameters) -> Response:
        """Reads what the application cannot do without: every storage root and the metadata."""
        for root in self.config.roots.values():
            if root.traceless:  # there or not, nobody learns it here
                continue
            if not root.path.is_dir() or not os.access(root.path, os.R_OK | os.X_OK):
                return json_response({"ok": False, "reason": "root_unavailable"}, 503)
        try:
            self.store.trash_count()
        except Exception:
            return json_response({"ok": False, "reason": "metadata_unavailable"}, 503)
        asked = query.text("ask")
        shown = {"proof": hmac.new(self.config.start_key.encode(), asked.encode("utf-8", "replace"), hashlib.sha256).hexdigest()} if asked and self.config.start_key else {}
        return json_response({"ok": True, "version": version(), "roots": sum(not root.traceless for root in self.config.roots.values()), **shown})

    def static_file(self, file: Path, handler: Handler) -> Response:
        body = file.read_bytes()
        tag = f'"{version()}-{file.stat().st_mtime_ns:x}"'
        headers = {"Cache-Control": "no-cache", "ETag": tag}
        if handler.headers.get("If-None-Match") == tag:
            return Response(304, b"", headers=headers)
        kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if kind.startswith("text/") or file.suffix == ".svg":
            kind += "; charset=utf-8"
        return Response(200, body, kind, headers)

    # ---- routes --------------------------------------------------------------------------------------------------

    def _door(self) -> dict[tuple[str, str], Callable]:
        """What someone may ask before they are known."""
        def login(handler: Handler) -> Response:
            body = handler.json_body(8 * 1024)
            return self._enter(handler, self.accounts.sign_in(body.get("name"), body.get("password"), handler.headers.get("User-Agent") or "", local=self._here(handler)))

        def welcome(handler: Handler) -> Response:
            body = handler.json_body(8 * 1024)
            if "password" not in body:
                return json_response({"name": self.accounts.invited(body.get("code"))["name"]})
            return self._enter(handler, self.accounts.accept(body.get("code"), body.get("name"), body["password"], handler.headers.get("User-Agent") or "", local=self._here(handler)))

        return {("POST", "/api/v1/login"): login, ("POST", "/api/v1/welcome"): welcome}

    def _enter(self, handler: Handler, value: str) -> Response:
        """The server decides how long a session lasts; the cookie goes at the same time. On this machine itself the page also
        gets its second key (see _second_key)."""
        keys = {"keys": {"api": self.references.local(value, "api"), "media": self.references.local(value, "media")}} if value.startswith(LOCAL) else {}
        return json_response({"ok": True, **keys}, headers={"Set-Cookie": self._cookie(handler, value, SESSION_SECONDS)[1]})

    def _second_key(self, handler: Handler, value: str | None) -> bool:
        """A browser gives a cookie of 127.0.0.1 to every port of 127.0.0.1, and so to a website that someone else on this machine
        runs there. What a page keeps for itself is kept per port. So here a login is the cookie and a key the page keeps:
        in a header for what the page asks, and in the address of what the browser fetches by itself (a picture, a download)."""
        if not value:
            return False
        if hmac.compare_digest((handler.one_header("X-Loci-Key") or "").encode(), self.references.local(value, "api").encode()):
            return True
        if handler.command in {"GET", "HEAD"}:
            asked = parse_qs(urlsplit(handler.path).query).get("k", [""])
            return len(asked) == 1 and hmac.compare_digest(asked[0].encode(), self.references.local(value, "media").encode())
        return False

    def _questions(self) -> dict[str, Callable]:
        """Asked with POST, because they name files; they change nothing."""
        return {f"/api/v1/ask/{name}": action for name, action in {
            "list": self.list_folder, "folders": self.list_folders, "search": self.search, "document": self.open_document, "versions": self.versions, "chat": self.chat, "alike": self.alike, "reading": self.administrator(self.reading_below), "source-pdf": self.kept(self.source_pdf)}.items()}

    def _routes(self) -> dict[tuple[str, str], Callable]:
        table = {
            "GET bootstrap": self.bootstrap,
            "GET thumbnail": self.thumbnail,
            "GET preview": self.preview,
            "GET download": self.download,
            "GET folder.zip": self.folder_zip,
            "POST selection": self.choose_selection,
            "GET selection.zip": self.selection_zip,
            "GET version": self.download_version,
            "GET favorites": lambda desk, *_: {"entries": self.hydrate(desk, self.store.favorites(desk.user.id))},
            "GET activity": self.recent,
            "GET trash": lambda desk, *_: self.trash_list(desk),
            "GET shares": lambda desk, *_: {"entries": self.hydrate(desk, self.store.shares(desk.user.id))},
            "GET index": lambda desk, *_: self._reading(desk),
            "PUT settings": lambda desk, _, handler: self.store.update_settings(desk.user.id, handler.json_body(16 * 1024)),
            "PUT document": self.changing(lambda desk, body: desk.operations.save_document(body)),
            "POST document/pdf": self.kept(self.document_pdf),
            "GET made.pdf": self.made_pdf,
            "POST upload": self.upload,
            "POST folders": self.changing(lambda desk, body: desk.operations.mkdir(body.get("root"), body.get("path", ""), body.get("name")), 201),
            "POST documents": self.changing(lambda desk, body: desk.operations.create_document(body.get("root"), body.get("path", ""), body.get("name")), 201),
            "POST rename": self.changing(lambda desk, body: desk.operations.rename(body.get("root"), body.get("path"), body.get("name"))),
            "POST move": self.changing(lambda desk, body: self.transfer(desk, body, copy=False)),
            "POST copy": self.changing(lambda desk, body: self.transfer(desk, body, copy=True)),
            "POST trash": self.changing(lambda desk, body: desk.operations.trash(body.get("items"))),
            "POST restore": self.changing(lambda desk, body: desk.operations.restore_trash(body.get("id"))),
            "POST delete-trash": self.changing(lambda desk, body: desk.operations.delete_trash(body.get("id"))),
            "POST empty-trash": self.changing(lambda desk, body: {"removed": desk.operations.empty_trash(body.get("agreement"))}),
            "POST undo": self.changing(lambda desk, body: desk.operations.undo(body.get("id"))),
            "POST versions/restore": self.changing(lambda desk, body: desk.operations.restore_version(
                body.get("root"), body.get("path"), body.get("id"), body.get("expected_hash"))),
            "POST favorite": self.favorite,
            "POST shares": self.create_share,
            "POST shares/revoke": self.revoke_share,
            "POST index": self.administrator(self.control_index),  # rebuilding: the owner only (control_index)
            "POST reading": self.administrator(self.choose_reading),  # opening up: the owner only (choose_reading)
            "POST name": self.administrator(self.name_place),
            "GET meaning": self.administrator(lambda *_: self.meaning.overview()),
            "POST meaning": self.administrator(self.control_meaning),
            "GET users": self.administrator(lambda *_: {"entries": self.accounts.everyone()}),
            "PUT users": self.administrator(self.save_user),
            "POST users/key": self.administrator(self.new_key),
            "POST users/remove": self.administrator(self.remove_user),
            "GET log": self.administrator(lambda *_: self.audit.status()),
            "POST log/create": self.owner(self.create_log),
            "POST log/read": self.administrator(self.read_log),
        }
        if self.config.own_login:
            table |= {
                "POST logout": self.logout,
                "POST password": self.change_password,
                "GET sessions": lambda desk, *_: {"entries": self.accounts.sessions(desk.user)},
                "POST sessions/end": self.end_session,
                "POST users/invite": self.administrator(lambda desk, _query, handler: {"code": self.accounts.invite(self.not_the_owner(desk, handler.json_body().get("id")))}),
            }
        return {(method, f"/api/v1/{name}"): action for method, name in map(str.split, table) for action in [table[f"{method} {name}"]]}

    @staticmethod
    def administrator(action: Callable) -> Callable:
        def run(desk: Desk, query: Parameters, handler: Handler):
            if not desk.user.admin:
                raise AppError(403, "administrator", "Only the administrator can do this.")
            return action(desk, query, handler)
        return run

    @staticmethod
    def trash_list(desk) -> dict:
        """`total`: how many there are, also when fewer are given. `goes`: how many of them emptying
        erases, and `agreement`: which ones, to send along with the yes."""
        trashed, goes = desk.operations.trashed(), desk.operations.erasable()
        return {"entries": trashed[:SHOWN_TRASH], "total": len(trashed), "goes": len(goes), "agreement": agreement(goes)}

    @staticmethod
    def owner(action: Callable) -> Callable:
        """What decides about the whole installation, or about the owner: an administrator is someone the owner trusts, not the owner."""
        def run(desk: Desk, query: Parameters, handler: Handler):
            if desk.user.id != OWNER:
                raise AppError(403, "owner", "Only the owner can do this.")
            return action(desk, query, handler)
        return run

    @staticmethod
    def not_the_owner(desk: Desk, identifier: object) -> object:
        """The owner’s name, password and way in are changed by the owner, and by nobody else."""
        if identifier == OWNER and desk.user.id != OWNER:
            raise AppError(403, "owner", "Only the owner can do this.")
        return identifier

    def changing(self, action: Callable, status: int = 200) -> Callable:
        """An action on files: afterwards the search index looks again."""
        def run(desk: Desk, _, handler: Handler):
            try:
                return json_response(action(desk, handler.json_body()) or {"ok": True}, status)
            finally:
                self.index.request()
                self.meaning.closed = None  # a copy of something closed may have come into an open folder
        return run

    # ---- people --------------------------------------------------------------------------------------------------

    def logout(self, desk: Desk, _, handler: Handler) -> Response:
        handler.json_body()
        self.accounts.end_session(desk.user, desk.user.session)
        return json_response({"ok": True}, headers={"Set-Cookie": self._cookie(handler)[1]})

    def change_password(self, desk: Desk, _, handler: Handler) -> dict:
        body = handler.json_body(8 * 1024)
        return self._enter(handler, self.accounts.change_password(desk.user, body.get("current"), body.get("password"), handler.headers.get("User-Agent") or "", local=self._here(handler)))

    def end_session(self, desk: Desk, _, handler: Handler) -> dict:
        self.accounts.end_session(desk.user, handler.json_body().get("id"))
        return {"ok": True}

    def _traceless_from_before(self, config) -> list[str]:
        """Before anything reads them: what is remembered of a traceless place goes, every start. The first time a place is
        traceless, also its undo steps and every thumbnail (their names cannot be told apart without reading the place).
        A move that was half done there, or earlier versions and thrown-away files, stop the start (Store.forget_root)."""
        known = set(self.store.system("traceless") or [])
        newly = []
        for root in config.roots.values():
            if not root.traceless:
                continue
            if json.dumps(root.id) in json.dumps(self.store.system("moving")):
                raise RuntimeError(f"A move into or out of {root.id} was not finished. Take it back out of the traceless places, start Loci once, and make it traceless again.")
            scopes = [row["id"] for row in self.store.rows("SELECT id FROM scopes WHERE root=?", (root.id,))]  # before forget_root takes them
            self.store.forget_root(root.id)
            names = self.store.system("names") or {}
            if root.id in names:  # a name given to it in Loci: the one in the configuration counts
                self.store.set_system("names", {key: value for key, value in names.items() if key != root.id})
            if root.id not in known or scopes:
                self.store.forget_journal_of(root.id, scopes, {place.id for place in config.roots.values() if not place.traceless}, stale=True)
                self.store.checkpoint()  # also what was deleted before, without overwriting, leaves the file
                pictures = (config.cache_dir or config.data_dir) / "thumbnails"
                for picture in pictures.rglob("*") if pictures.is_dir() else ():
                    if picture.is_file():
                        picture.unlink(missing_ok=True)
                newly.append(root.id)
        return newly

    def _forget_made(self) -> None:
        with self.lock_selections:
            self.made = {}

    def _not_traceless(self, places: object) -> None:
        """A traceless place is the owner's, to look at (traceless.py): it is nobody's scope and nothing is made of it. Any
        mention of its id, in whatever shape the request has, is refused before anything is written down."""
        hidden = {root.id for root in self.config.roots.values() if root.traceless}

        known = set(self.config.roots)

        def mentions(value: object, as_root: bool = True, named: bool = False) -> bool:
            """Its id as a root, or as a bare value where a root could be meant; a folder or a label of that name is fine.
            A root that does not exist at all is refused here too, in the same words: so nobody tells the two apart."""
            if isinstance(value, str):
                return as_root and (value in hidden or (named and value not in known))
            if isinstance(value, dict):
                return any(mentions(item, key == "root", key == "root") if isinstance(item, str) else mentions(item) for key, item in value.items())
            return isinstance(value, list | tuple) and any(mentions(item) for item in value)
        if mentions(places):
            raise AppError(404, "unknown_root", "This storage place does not exist.")

    def save_user(self, desk: Desk, _, handler: Handler) -> dict:
        """A new person gets an invitation at once, and a new agent its key. The answer is the only place where those are shown."""
        body = handler.json_body()
        if body.get("agent") is True:
            return self._save_agent(desk, body)
        if not self.config.own_login:
            raise AppError(409, "proxy_login", "On this installation something else does the login, for one person. Adding people takes Loci’s own login.")
        if body.get("id") == desk.user.id and (body.get("admin") is not True or body.get("disabled") is True):
            raise AppError(409, "yourself", "You cannot lock yourself out.")
        identifier = self.accounts.save({**body, "id": self.not_the_owner(desk, body.get("id"))}, desk.fs)
        self.rankings.forget()
        return {"id": identifier, "code": None if body.get("id") else self.accounts.invite(identifier)}

    def _save_agent(self, desk: Desk, body: dict) -> dict:
        """What is arranged about an agent is in the log too, before it counts."""
        if body.get("id") is not None and not isinstance(body.get("id"), str):
            raise AppError(400, "invalid_parameter", "This user does not exist.")
        scopes = body.get("scopes", [])
        if not isinstance(scopes, list) or len(scopes) > 50 or not all(
                isinstance(item, dict) and isinstance(item.get("root"), str) and isinstance(item.get("folder", ""), str)
                and set(item) <= {"root", "folder", "label", "writable"} and isinstance(item.get("label", ""), str)
                and isinstance(item.get("writable", False), bool) for item in scopes):
            raise AppError(400, "invalid_scope", "Choose at most 50 folders.")  # a shape that is not a scope is not written down either
        self._not_traceless(scopes)  # before the log: it would keep the name of such a folder for good
        event = _bounded({"kind": "rights", "by": desk.user.name or "owner", "who": body.get("id"), "name": body.get("name"), "expires": body.get("expires"), "disabled": body.get("disabled", False),
                 "scopes": body.get("scopes", [])})
        event["action"] = "change" if body.get("id") else "add"
        self.audit.tell({**event, "phase": "before"})  # in the log before it counts; what follows says whether it did
        with self._refused(event):
            identifier = self.accounts.save(body, desk.fs)
        self.audit.tell({**event, "who": identifier})
        self.rankings.forget()  # what someone may see changed: a list made before does not count any more
        return {"id": identifier, "key": None if body.get("id") else self.accounts.new_key(identifier)}

    @contextlib.contextmanager
    def _refused(self, event: dict):
        """What was written down before it counted, and then did not happen, is written down as refused."""
        try:
            yield
        except AppError as error:
            self.audit.tell({**event, "refused": error.code})
            raise
        except Exception:
            self.audit.tell({**event, "refused": "internal"})
            raise

    def new_key(self, desk: Desk, _, handler: Handler) -> dict:
        identifier = handler.json_body().get("id")
        event = _bounded({"kind": "rights", "action": "new key", "by": desk.user.name or "owner", "who": identifier})
        self.audit.tell({**event, "phase": "before"})  # in the log before it counts; what follows says whether it did
        with self._refused(event):
            key = self.accounts.new_key(identifier)
        self.audit.tell(event)
        return {"key": key}

    def create_log(self, _, __, handler: Handler) -> dict:
        body = handler.json_body(8 * 1024)
        self.audit.ask("create", **{"password": body.get("password")})
        return self.audit.status()

    def read_log(self, desk: Desk, _, handler: Handler) -> dict:
        body = handler.json_body(8 * 1024)
        answer = self.audit.ask("read", reader=desk.user.name or "owner", **{key: body.get(key) for key in ("password", "below", "limit", "who", "words")})
        return {key: answer[key] for key in ("entries", "next", "chain")}

    def remove_user(self, desk: Desk, _, handler: Handler) -> dict:
        identifier = handler.json_body().get("id")
        if identifier == desk.user.id:
            raise AppError(409, "yourself", "You cannot remove yourself.")
        event = _bounded({"kind": "rights", "action": "remove", "by": desk.user.name or "owner", "who": identifier})
        if self.accounts.is_agent(identifier):
            self.audit.tell({**event, "phase": "before"})  # in the log before it counts; what follows says whether it did
            with self._refused(event):
                self.accounts.remove(identifier)
            self.audit.tell(event)
        else:
            self.accounts.remove(identifier)
        self.rankings.forget()
        return {"ok": True}

    # ---- reading -------------------------------------------------------------------------------------------------

    def bootstrap(self, desk: Desk, *_) -> dict:
        return {
            "version": version(), "roots": [{"id": scope.id, "label": scope.label, "writable": scope.writable, "traceless": scope.traceless} for scope in desk.scopes],
            "collections": [{"label": name, "root": scope.id, "path": folder} for scope in desk.scopes for name, folder in scope.collections],
            "settings": self.store.settings(desk.user.id), "alike": bool(self.meaning.active), "trash": len(desk.operations.trashed()),
            "links": [{"label": label, "path": place} for label, place in self.config.links] if desk.user.admin else [],
            "user": {"name": desk.user.name, "admin": desk.user.admin, "sharing": desk.user.sharing, "account": self.config.own_login}, "features": features.overview(), "agents": self.audit.path is not None, "printable": sorted(PRINTABLE) if features.ready("pdf-print") else [],
        }

    def list_folder(self, desk: Desk, query: Parameters, _) -> dict:
        generation = self.references.generation
        result = desk.fs.list(
            query.text("root"), query.text("path", ""), show_hidden=query.flag("show_hidden"),
            sort=query.text("sort", "name"), direction=query.text("direction", "asc"),
            offset=query.number("offset", 0, 100_000_000), limit=query.number("limit", 200, 500),
        )
        if desk.fs.root(query.text("root")).traceless:  # nothing to star; addresses with a key that is forgotten on letting go
            entries = [{**entry, "traceless": True, "ref": self.references.make(entry["root"], entry["path"], fleeting=True)} for entry in result["entries"]]
            if self.references.generation != generation:  # read or sealed across a new mount: not these names, not these keys
                raise AppError(409, "changed", "This place changed while it was being read. Try again.")
            return {**result, "entries": entries}
        return {**result, "entries": self._starred(desk, result["entries"])}

    def list_folders(self, desk: Desk, query: Parameters, _) -> dict:
        """Only the folders in one place, for choosing a destination."""
        generation = self.references.generation
        found = desk.fs.folders(query.text("root"), query.text("path", ""), show_hidden=query.flag("show_hidden"))
        if desk.fs.root(query.text("root")).traceless and self.references.generation != generation:
            raise AppError(409, "changed", "This place changed while it was being read. Try again.")
        return found

    def search(self, desk: Desk, query: Parameters, _) -> dict:
        chosen, folder = query.text("root"), validate_relative(query.text("path", ""))
        scopes = [desk.fs.root(chosen)] if chosen else desk.scopes
        text, hidden, further, kind = query.text("q"), query.flag("show_hidden"), query.flag("further"), query.text("kind")
        offset, limit = query.number("offset", 0, 100_000_000), min(query.number("limit", 200, 500), self.config.limits["search_results"])  # of one page
        left_out = frozenset((query.text("without") or "").split(",")) & frozenset(KINDS)
        places = [(scope, scope.place(folder)[1]) for scope in scopes]
        walking = bool(offset or kind)  # a further page of a list, or of one kind: the browser arranges nothing by it
        rows = self.rankings.get((desk.user.id, text, chosen, folder, hidden, left_out, further), walking,
                                 lambda: self.finder.ranked(text, places=places, show_hidden=hidden, left_out=left_out, further=further))
        counts = Counter(row["sort"] for row in rows)
        first = None if walking else self._leading(self._within(desk, rows), self.index.parsed(text))
        if query.flag("overview") and len(counts) > 1:  # the best of each kind, side by side
            seen, page, end = Counter(), [], len(rows)
            for row in rows:
                seen[row["sort"]] += 1
                if seen[row["sort"]] <= EACH_KIND:
                    page.append(row)
        else:
            rows = [row for row in rows if row["sort"] == kind] if kind else rows
            page, end = rows[offset:offset + limit], offset + limit
        found = self.finder.explained(text, places, page)
        states = [self.index.status(scope.storage.id) for scope in scopes]
        worst = next((state for state in ("off", "error", "waiting", "building", "limited") if state in states), "ready")
        entries = [entry for entry in self.hydrate(desk, found) if entry["kind"] != "missing"]
        return {
            "entries": entries, "index": worst, "first": first, "counts": counts, "next": end if end < len(rows) else None,
            "further": bool(self.meaning.active and counts["photos"] and not further),
        }

    @staticmethod
    def _within(desk: Desk, rows: list[dict]) -> list[dict]:
        """The rows with the path as this person sees it (as `hydrate` shows them): the names of folders above their place
        are not theirs to learn, also not from which kind comes first."""
        seen = []
        for row in rows:
            try:
                seen.append({**row, "path": desk.fs.find(row["root"], row["path"])[1]})
            except AppError:
                continue
        return seen

    @staticmethod
    def _leading(entries: list[dict], query) -> str:
        """Was this a question for a photo or for a document? With a time: a photo. A document that is called so is meant,
        and so is one that holds a rare word that names no album; else what fits better."""
        if query.period and any(entry["sort"] == "photos" for entry in entries):
            return "photos"
        called = [folded(word) for word in query.plain]
        documents = [entry for entry in entries if entry["sort"] == "documents"]
        if any(all(word in folded(entry["path"].rpartition("/")[2]) for word in called) for entry in documents):
            return "documents"
        # A word that stands inside a text has no fit (height), so any photo would beat it. So one word, in no more texts than
        # the overview shows of a kind, and in the address of nothing else that was found (the name of an album, as "Lisbon",
        # with a booking for Lisbon among the texts), means the texts. All three conditions are needed: tests/bench.py --heavy
        # loses the photos of an album, or of an everyday question, without one of them. Words under three letters are looked
        # for in names only, so they do not count as a second word. A quoted phrase is as many words as it has.
        inside = [word for phrase in called for word in phrase.split() if len(word) >= 3]
        found = sum(entry.get("by") == "words" for entry in documents)
        if len(inside) == 1 and 0 < found <= EACH_KIND and not any(inside[0] in folded(entry["path"]) for entry in entries if entry["sort"] != "documents"):
            return "documents"
        photos = max((entry.get("height", 0) for entry in entries if entry["sort"] == "photos"), default=0)
        return "documents" if photos < max((entry.get("height", 0) for entry in documents), default=0) else "photos"

    def _named(self, query: Parameters) -> tuple[str | None, str | None]:
        """Root and path: from the body of a question, or out of the reference in an address."""
        reference = query.text("ref")
        if reference is None:
            return query.text("root"), query.text("path")
        generation = self.references.generation
        root, path, fleeting = self.references.read_how(reference)
        if fleeting:
            traceless.decoded.set(generation)
        place = self.config.roots.get(root)
        if place is not None and place.traceless and not fleeting:  # its addresses are only ever made with the fleeting key
            raise AppError(404, "not_found", "The file or folder was not found.")
        return root, path

    def alike(self, desk: Desk, query: Parameters, _) -> dict:
        """Photos that look like this one, or documents about the same."""
        root, clean, _ = self._file(desk, query)
        found = self.meaning.alike(*desk.fs.root(root).place(clean), [(scope, scope.folder) for scope in desk.scopes])
        return {"entries": [entry for entry in self.hydrate(desk, found) if entry["kind"] != "missing"]}

    def _file(self, desk: Desk, query: Parameters) -> tuple[str, str, Path]:
        root, clean, source = desk.fs.path(*self._named(query), allow_root=False)
        if not source.is_file():
            raise AppError(400, "not_file", "This is not a file.")
        return root.id, clean, source

    def open_document(self, desk: Desk, query: Parameters, handler: Handler) -> dict:
        generation = self.references.generation
        result = desk.operations.load_document(query.text("root"), query.text("path"))
        desk.operations.note("open", result["root"], result["path"])
        fleeting = desk.fs.root(result["root"]).traceless  # an address of it is worth nothing once it is let go of
        ref = self.references.make(result["root"], result["path"], fleeting=fleeting)
        if fleeting and self.references.generation != generation:  # after sealing: read and sealed with the same key, or not at all
            raise AppError(409, "changed", "This place changed while it was being read. Try again.")
        return {**result, "ref": ref, **({"traceless": True} if fleeting else {})}

    def chat(self, desk: Desk, query: Parameters, _) -> dict:
        """The conversations in an export, or one of them."""
        root, clean, source = self._file(desk, query)
        if query.text("number") is None:
            found = self.chats.overview(source)
            desk.operations.note("open", root, clean)
            return {"conversations": found}
        result = self.chats.conversation(source, query.number("number", 0, 1_000_000), query.number("offset", 0, 10_000_000))
        self._find_pictures(desk, root, clean, result["messages"])
        return result

    def _find_pictures(self, desk: Desk, root: str, clean: str, messages: list[dict]) -> None:
        found = self._pictures_beside(desk, root, clean, {name for item in messages for name in item.get("pictures", ())})
        for item in messages:
            if "pictures" in item:
                item["pictures"] = [self.references.make(root, found[name]) if name in found else None for name in item["pictures"]]

    @staticmethod
    def _pictures_beside(desk: Desk, root: str, clean: str, wanted: set[str]) -> dict[str, str]:
        """An export names its pictures by the beginning of a file name; they lie beside it, or in a folder there."""
        parent, found = clean.rpartition("/")[0], {}
        if not wanted:
            return found
        wanted = set(sorted(wanted)[:500])  # more pictures in one chat than anyone looks at
        for folder in [parent, *(join(parent, name) for name in desk.fs.folders(root, parent)["folders"][:200])]:
            try:
                place = desk.fs.path(root, folder)[2]
                names = [name for name in os.listdir(place) if not desk.fs.hidden(place / name)]
            except (AppError, OSError):
                continue
            for name in names[:20_000]:
                if Path(name).suffix.lower() not in IMAGE_EXTENSIONS:
                    continue
                for start in [start for start in wanted if start and name.startswith(start)]:
                    found[start] = join(folder, name)
                    wanted.discard(start)
            if not wanted:
                break
        return found

    def thumbnail(self, desk: Desk, query: Parameters, _) -> FileResponse:
        _, _, source = self._file(desk, query)
        picture = self.thumbnails.get(source, query.text("size", "small"))
        # The address carries the time of the file, so a changed photo has another address.
        return FileResponse(picture, "thumbnail.webp", True, "image/webp", "private, max-age=2592000, immutable")

    def preview(self, desk: Desk, query: Parameters, handler: Handler) -> FileResponse:
        root, clean, source = self._file(desk, query)
        if (place := desk.fs.root(root)).traceless:
            return self._traceless(place, source, inline=True)
        extension = source.suffix.lower()
        if handler.command == "GET" and not handler.headers.get("Range"):
            desk.operations.note("open", root, clean)
        kind = "text/plain; charset=utf-8" if extension in PLAIN_TEXT else mimetypes.guess_type(source.name)[0]
        if extension in ACTIVE_CONTENT or (kind or "").split(";")[0].endswith(("html", "xml", "script")) or mimetypes.guess_type(source.name)[1]:
            return FileResponse(source, source.name, plain=True)
        return FileResponse(source, source.name, kind is not None, kind or "application/octet-stream", plain=True)

    def download(self, desk: Desk, query: Parameters, _) -> FileResponse:
        root, _, source = self._file(desk, query)
        if (place := desk.fs.root(root)).traceless:
            return self._traceless(place, source, inline=False)
        return FileResponse(source, source.name, content_type=download_type(source.name), plain=True)

    def _traceless(self, root, source: Path, *, inline: bool) -> FileResponse:
        """No browser or phone keeps a copy, and the sending stops as soon as Loci lets go of the place."""
        kind = "text/plain; charset=utf-8" if source.suffix.lower() in PLAIN_TEXT else mimetypes.guess_type(source.name)[0]
        active = source.suffix.lower() in ACTIVE_CONTENT or (kind or "").split(";")[0].endswith(("html", "xml", "script")) or mimetypes.guess_type(source.name)[1]
        shown = inline and kind is not None and not active
        began = traceless.current(root.storage)  # the mount it is sent from; another one there is not this file
        generation = self.references.generation  # read once: the check and the sending compare with the same one
        if (decoded := traceless.decoded.get()) is not None and decoded != generation:
            raise AppError(404, "not_found", "The file or folder was not found.")  # its address belonged to the mount before
        return FileResponse(source, source.name, shown, (kind if shown else download_type(source.name)) or "application/octet-stream", cache="no-store", plain=True,
                            still=lambda: traceless.present(root.storage) and traceless.current(root.storage) == began and self.references.generation == generation)

    def download_version(self, desk: Desk, query: Parameters, _) -> FileResponse:
        root, clean, source = desk.fs.path(*self._named(query), allow_root=False)
        row = self.store.version(*root.place(clean), query.text("id"))
        return FileResponse(self.store.objects / row["object"], source.name, content_type=download_type(source.name))

    def versions(self, desk: Desk, query: Parameters, _) -> dict:
        root, clean, _ = desk.fs.path(query.text("root"), query.text("path"), allow_root=False)
        return {"entries": self.store.versions(*root.place(clean))}

    def folder_zip(self, desk: Desk, query: Parameters, _) -> StreamResponse:
        root, clean, source = desk.fs.path(*self._named(query))
        name = source.name if clean else root.label
        if not source.is_dir():
            raise AppError(400, "not_folder", "Only a folder can be downloaded as a ZIP.")
        return StreamResponse(ZipDownload([(source, name)], desk.fs.hidden).write, f"{name}.zip", "application/zip")

    def choose_selection(self, desk: Desk, _, handler: Handler) -> dict:
        """A browser downloads from an address, and names do not belong there: what was chosen waits here for a moment."""
        items = handler.json_body().get("items")
        self._zipped(desk, items)  # what cannot be done is said now, and not by a broken download
        ticket, now = secrets.token_urlsafe(24), time.time()
        items = [{"root": item["root"], "path": item["path"]} for item in items]
        with self.lock_selections:
            self.selections = {key: kept for key, kept in self.selections.items() if kept[2] > now}
            mine = [key for key, kept in self.selections.items() if kept[0] == desk.user.id]
            for key in mine[:max(0, len(mine) - MOST_SELECTIONS + 1)]:  # the oldest of the same person
                del self.selections[key]
            self.selections[ticket] = desk.user.id, items, now + SELECTION_SECONDS
        return {"ticket": ticket}

    def selection_zip(self, desk: Desk, query: Parameters, _) -> StreamResponse:
        with self.lock_selections:
            owner, items, until = self.selections.get(query.text("ticket") or "", (None, None, 0))
        if owner != desk.user.id or until <= time.time():
            raise AppError(404, "not_found", "This download is no longer ready. Choose the files again.")
        return StreamResponse(self._zipped(desk, items).write, time.strftime("Loci %Y-%m-%d %H.%M.zip"), "application/zip")

    @staticmethod
    def _zipped(desk: Desk, items: object) -> ZipDownload:
        return ZipDownload([(source, source.name) for _, _, source in desk.operations.selection(items)], desk.fs.hidden)

    def _reading(self, desk: Desk) -> dict:
        """What reads the files of this person: the index, and a model when there is one."""
        active = self.meaning.active
        service = self.meaning.services[active["id"]] if active else None
        return {**self.index.overview(desk.scopes), "model": {"label": service.label, "where": service.where, "kinds": active["kinds"]} if service else None}

    def recent(self, desk: Desk, *_) -> dict:
        rows = [{"root": row["root"], "path": row["path"], "touched": row["created"]} for row in self.store.recent(desk.user.id, RECENT_ACTIONS)]
        # What lies in a folder that is closed is not brought up here either, also not after it was opened.
        rows = [row for row in rows if self.reading.level(row["root"], row["path"]) != NONE]
        return {"entries": [entry for entry in self.hydrate(desk, rows) if entry["kind"] != "missing"]}

    def hydrate(self, desk: Desk, rows: list[dict]) -> list[dict]:
        """Rows with the storage address of a file, completed with what it is now, as this person sees it.

        What lies outside their scopes is left out. A file that is gone is kept as `missing`."""
        entries, (chats, photos) = [], self.index.among(rows)
        for row in rows:
            try:
                root, clean = desk.fs.find(row["root"], row["path"])
            except AppError:
                continue
            try:
                entry = {**{key: value for key, value in row.items() if key != "entry"}, **desk.fs.metadata(root, clean, desk.fs.path(root.id, clean, allow_root=False)[2])}
                entries.append({**entry, "sort": kind_of({**entry, "root": row["root"], "path": row["path"]}, chats, photos)})
            except AppError:
                if root.hides(clean):  # secret since: not even its name
                    continue
                entries.append({**row, "root": root.id, "path": clean, "name": Path(clean).name, "kind": "missing", "readable": False})
        return self._starred(desk, entries)

    def _starred(self, desk: Desk, entries: list[dict]) -> list[dict]:
        stars = {(row["root"], row["path"]) for row in self.store.favorites(desk.user.id)}
        return [{**entry, "favorite": desk.fs.root(entry["root"]).place(entry["path"]) in stars, "ref": self.references.make(entry["root"], entry["path"]), **self._reads(desk, entry)} for entry in entries]

    def _reads(self, desk: Desk, entry: dict) -> dict:
        """For the owner, what Loci reads of a folder."""
        return {"reads": self.reading.level(*desk.fs.root(entry["root"]).place(entry["path"]))} if desk.user.admin and entry["kind"] == "folder" else {}

    # ---- exports -------------------------------------------------------------------------------------------------

    def _printer(self, theme: object, language: object) -> dict[str, str]:
        if not features.ready("pdf-print"):
            raise AppError(501, "not_installed", "Making PDFs is not switched on in this installation.")
        if theme not in CHOICES["accent"]:
            raise AppError(400, "invalid_theme", "This colour theme does not exist.")
        if language not in LANGUAGES:
            raise AppError(400, "invalid_setting", "A setting has a value that is not valid.")
        return {"theme": theme, "language": language}

    def source_pdf(self, desk: Desk, query: Parameters, _) -> Response:
        """A file as it is on disk. Word and OpenDocument go through the tree of the editor."""
        look = self._printer(query.text("theme", "saffron"), query.text("language", "en"))
        root, clean, source = self._file(desk, query)
        extension = source.suffix.lower()
        if query.text("number") is not None:  # one conversation out of an export
            title, messages = self.chats.printable(source, query.number("number", 0, 1_000_000), look["language"])
            found = self._pictures_beside(desk, root, clean, {name for item in messages for name in item["pictures"]})
            pictures = figures(desk.fs, root, "", "".join(f"![]({quote(path)})" for path in found.values()))
            return self._pdf(re.sub(r"[/\\\x00-\x1f]", " ", title)[:100], print_pdf(chat=messages, pictures={name: pictures[quote(path)] for name, path in found.items() if quote(path) in pictures},
                                                                                                  name=title, source=source.name, modified=source.stat().st_mtime, **look))
        if extension not in PRINTABLE:
            raise AppError(415, "not_printable", "No PDF can be made of this kind of file.")
        options = {"name": source.stem, "extension": extension, "modified": source.stat().st_mtime, **look}
        if extension in {".docx", ".odt"}:
            return self._pdf(source.stem, print_pdf(document=desk.operations.load_document(root, clean)["document"], **options))
        content = desk.fs.read_bytes(root, clean, MAX_PRINT)
        if extension in MARKDOWN:
            options["pictures"] = figures(desk.fs, root, clean, content.decode("utf-8", "replace"))
        return self._pdf(source.stem, print_pdf(content, **options))

    def document_pdf(self, desk: Desk, _, handler: Handler) -> Response:
        """What is in the editor now, saved or not."""
        body = handler.json_body()
        look, name = self._printer(body.get("theme", "saffron"), body.get("language", "en")), body.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 255 or not name.isprintable():
            raise AppError(400, "invalid_title", "The title of the document is not valid.")
        stem, extension = os.path.splitext(name)
        if body.get("root") is not None:
            desk.fs.root(body.get("root"))  # unknown to whoever may not see it; for the owner a traceless place is refused there
        document, extension = validate_document(body.get("document")), extension.lower()
        options = {"name": stem, "extension": extension, "modified": time.time(), **look}
        if extension in MARKDOWN:
            content = document_to_markdown(document)
            if body.get("root"):  # it has a place, so there may be pictures beside it
                options["pictures"] = figures(desk.fs, body["root"], validate_relative(body.get("path", "")), content.decode("utf-8"))
            return self._pdf(stem, print_pdf(content, **options))
        if extension in PRINTABLE - {".docx", ".odt"}:
            return self._pdf(stem, print_pdf(document_to_text(document), **options))
        return self._pdf(stem, print_pdf(document=document, **options))

    def kept(self, action: Callable) -> Callable:
        """What was made waits here for a moment, when asked: a phone can fetch from an address, but not save what a page holds."""
        def run(desk: Desk, query: Parameters, handler: Handler):
            made = action(desk, query, handler)
            if handler.one_header("X-Loci-Keep") is None:
                return made
            if len(made.body) > MADE_BYTES:
                raise AppError(413, "too_large", "The file is too large to open here.")
            ticket, now = secrets.token_urlsafe(24), time.time()
            with self.lock_selections:
                self.made = {key: kept for key, kept in self.made.items() if kept[2] > now}
                # With the places this person had: when those change, what was made from them is not given any more.
                self.made[ticket] = (desk.user.id, self._places_of(desk)), made, now + SELECTION_SECONDS
                while len(self.made) > 1 and sum(len(kept[1].body) for kept in self.made.values()) > MADE_BYTES:
                    del self.made[next(iter(self.made))]
            return {"ticket": ticket}
        return run

    def made_pdf(self, desk: Desk, query: Parameters, _) -> Response:
        with self.lock_selections:
            owner, made, until = self.made.pop(query.text("ticket") or "", (None, None, 0))  # fetched once
        if owner != (desk.user.id, self._places_of(desk)) or until <= time.time():
            raise AppError(404, "not_found", "This download is no longer ready. Make it again.")
        return made

    @staticmethod
    def _places_of(desk: Desk) -> tuple:
        return tuple(sorted((root.storage.id, root.folder, root.writable) for root in desk.fs.roots.values()))

    @staticmethod
    def _pdf(name: str, content: bytes) -> Response:
        return Response(200, content, "application/pdf", {"Content-Disposition": disposition("attachment", f"{name}.pdf")})

    # ---- changing ------------------------------------------------------------------------------------------------

    def upload(self, desk: Desk, query: Parameters, handler: Handler) -> Response:
        length = handler.content_length(self.config.limits["upload_bytes"])
        # A film over a slow line takes long, but not for ever: an hour, and a second for every megabyte. Who sends a byte now and then
        # holds a place at the door for no longer than that.
        handler.deadline = time.monotonic() + 3600 + length / 1024**2
        place = self._upload_place(handler)
        result = desk.operations.upload(place.text("root"), place.text("path", ""), place.text("name"), handler.rfile, length, query.text("conflict", "fail"))
        self.index.request()
        return json_response(result, 201)

    @staticmethod
    def _upload_place(handler: Handler) -> Parameters:
        """The body is the file itself, so where it goes stands in a header: JSON in base64, because names are not ASCII."""
        try:
            value = json.loads(base64.b64decode(handler.one_header("X-Loci-Place") or "", validate=True))
        except ValueError:
            value = None
        if not isinstance(value, dict):
            raise AppError(400, "invalid_path", "The path is not valid.")
        return Parameters.of(value)

    def transfer(self, desk: Desk, body: dict, *, copy: bool) -> dict:
        conflict = body.get("conflict", "fail")
        if conflict not in {"fail", "keep"}:
            raise AppError(400, "invalid_choice", "Choose keeping both, or cancel.")
        return desk.operations.transfer(body.get("items"), body.get("root"), body.get("destination", ""), copy=copy, keep_both=conflict == "keep")

    def favorite(self, desk: Desk, _, handler: Handler) -> dict:
        body = handler.json_body()
        if body.get("enabled") is True:  # a star only on what is there and may be seen: otherwise starring tells which names are hidden
            desk.fs.path(body.get("root"), body.get("path"), allow_root=False)
        place = desk.fs.root(body.get("root")).place(validate_relative(body.get("path"), allow_root=False))
        self.store.favorite(desk.user.id, *place, body.get("enabled") is True)
        return {"ok": True}

    def create_share(self, desk: Desk, _, handler: Handler) -> Response:
        if not desk.user.sharing:
            raise AppError(403, "no_sharing", "Sharing is not switched on for you. Ask the administrator.")
        body = handler.json_body()
        root, clean, source = desk.fs.path(body.get("root"), body.get("path"), allow_root=False)
        if not source.is_file():
            raise AppError(400, "not_file", "Only files can get a share link.")
        hours, maximum, password = body.get("hours", 168), body.get("max_downloads"), body.get("password")
        if type(hours) is not int or not 1 <= hours <= 8760:
            raise AppError(400, "invalid_expiry", "Choose a validity from one hour to one year.")
        if maximum is not None and (type(maximum) is not int or not 1 <= maximum <= 10000):
            raise AppError(400, "invalid_limit", "The download limit has to be between 1 and 10,000.")
        if password is not None and (not isinstance(password, str) or not 8 <= len(password) <= 256):
            raise AppError(400, "invalid_password", "A share password has 8 to 256 characters.")
        share = self.store.create_share(desk.user.id, *root.place(clean), time.time() + hours * 3600, maximum, password)
        desk.operations.note("share", root.id, clean)
        return json_response(share, 201)

    def revoke_share(self, desk: Desk, _, handler: Handler) -> dict:
        share_id = handler.json_body().get("token")
        if not isinstance(share_id, str) or not SHARE_ID.fullmatch(share_id):
            raise AppError(404, "not_found", "This share link does not exist.")
        self.store.revoke_share(desk.user.id, share_id)
        return {"ok": True}

    def reading_below(self, desk: Desk, query: Parameters, _) -> dict:
        """The folders in one place with what Loci reads of them; without a root, the storage places themselves."""
        if query.text("root") is None:
            return {"folders": [{**self._choice(root.id, ""), "name": root.label} for root in self.config.roots.values() if not root.traceless]}
        found = desk.fs.folders(query.text("root"), query.text("path", ""), show_hidden=False)
        return {"folders": [{**self._choice(found["root"], join(found["path"], name)), "name": name} for name in found["folders"]]}

    def _choice(self, root: str, path: str) -> dict:
        level = self.reading.level(root, path)
        return {"root": root, "path": path, "level": level, "above": self.reading.inherited(root, path), "fixed": self.reading.fixed(root, path),
                "except": [{"path": choice.path, "level": choice.level} for choice in self.reading.below(root, path) if choice.level != level]}

    def choose_reading(self, desk: Desk, _, handler: Handler) -> dict:
        body = handler.json_body(16 * 1024)
        root, clean, path = desk.fs.path(body.get("root"), body.get("path", ""))
        if not path.is_dir():
            raise AppError(400, "not_folder", "This is not a folder.")
        level = body.get("level")
        if level in LEVELS and LEVELS.index(level) > LEVELS.index(self.reading.level(*root.place(clean))):
            self.not_the_owner(desk, OWNER)  # closing anyone with the right may; opening up what the owner closed, only the owner
        with self.index.lock:  # no search in between that still finds what was just closed
            self.reading.choose(root.id, clean, body.get("level"))
            self.index.forget_closed(root.id, clean)
        self.meaning.reconsider()
        self.rankings.forget()
        self.index.request()
        return self._choice(root.id, clean)

    def name_place(self, desk: Desk, _, handler: Handler) -> dict:
        """What a storage place is called in Loci. The folder itself keeps its name; without a name, the one of the configuration is back."""
        body = handler.json_body(8 * 1024)
        root, name = desk.fs.root(body.get("root")).storage, body.get("name")
        label = valid_name(name) if name else self.names[root.id]
        self.store.set_system("names", {**(self.store.system("names") or {}), root.id: label})
        self.config.roots[root.id] = replace(self.config.roots[root.id], label=label)
        return {"root": root.id, "label": label}

    def control_meaning(self, desk: Desk, _, handler: Handler) -> dict:
        body = handler.json_body(8 * 1024)
        if body.get("action") == "on":
            self.not_the_owner(desk, OWNER)  # whether files may go to a model is the owner’s choice; switching off anyone may
            self.rankings.forget()  # another model makes other lists
            self.meaning.switch_on(body.get("id"))
        elif body.get("action") == "off":
            self.meaning.switch_off(delete=body.get("delete") is True)
            self.rankings.forget()  # a list of results made with it would still show its passages
        else:
            raise AppError(400, "invalid_action", "Search by meaning can be switched on or off.")
        return self.meaning.overview()

    def control_index(self, desk: Desk, _, handler: Handler) -> dict:
        """Delete the index and keep it off, or build it again."""
        action = handler.json_body().get("action")
        if action not in {"clear", "rebuild"}:
            raise AppError(400, "invalid_action", "The index can be erased or built again.")
        if action == "rebuild":
            self.not_the_owner(desk, OWNER)  # erasing anyone with the right may; reading everything again is the owner's choice
        self.store.pause_index(action == "clear")
        self.index.clear() if action == "clear" else self.index.rebuild()
        self.meaning.forget_numbers()  # what it kept in memory of the index goes as well
        self.rankings.forget()  # and so do the lists of results it made
        return self._reading(desk)
