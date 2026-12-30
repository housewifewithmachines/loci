"""The way in for agents: a few plain questions, each written down before it is answered.

An agent has a key, a scope and an end date. It passes the same `fs.py` as everyone; what lies outside its scope does not
exist. The order is the guarantee: what is about to be given goes to the log first, and a change is announced in the log
before it happens. When the log does not answer, neither does Loci.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import logging
import itertools
import io
from typing import Callable

from .audit import Audit
from .errors import AppError
from .extract import Unreadable, supported, text_of
from .fs import TEXT_EXTENSIONS, validate_relative
from .index import SearchIndex
from .reading import ALL
from .meaning import Finder
from .web import Handler, Parameters, Response, disposition, json_response


API = "/api/agent/v1/"
MAX_FILE = 64 * 1024**2
MAX_LINES, MAX_CHARACTERS = 2000, 200_000
MAX_WHY = 500
MOST_FIELDS = 40  # in one request; the log keeps up to 50


@dataclass
class Given:
    """An answer, and what the log says was in it."""
    answer: dict | Response
    seen: dict = field(default_factory=dict)


class Agents:
    def __init__(self, audit: Audit, index: SearchIndex, finder: Finder, limits: dict[str, int]):
        self.audit = audit
        self.index = index
        self.finder = finder
        self.limits = limits
        self.questions: dict[str, Callable] = {"places": self.places, "list": self.list, "search": self.search, "read": self.read, "file": self.file}
        self.changes: dict[str, Callable] = {"write": self.write, "folder": self.folder, "move": self.move, "rename": self.rename, "trash": self.trash}

    def answer(self, desk, method: str, path: str, query: Parameters, handler: Handler) -> Response:
        name = path.removeprefix(API)
        event = {"kind": "agent", "who": desk.user.id, "name": desk.user.name, "key": desk.user.session[:8], "ask": name[:40]}
        if why := (handler.one_header("X-Loci-Why") or ""):
            event["why"] = why[:MAX_WHY]
        try:
            if query.values:
                raise AppError(400, "name_in_address", "Names do not belong in an address. Send them in the body of the request.")
            body = handler.json_body() if method == "POST" and (name in self.questions or name in self.changes) else {}
            if len(body) > MOST_FIELDS:  # what is not in the log, is not asked either
                raise AppError(400, "invalid_parameter", "A request has a few fields, not this many.")
            if method == "POST" and name in self.questions:
                asked = body
                event["asked"] = _bounded(asked)
                given = self.questions[name](desk, Parameters.of(asked))
            elif method == "POST" and name in self.changes:
                # What is written is in the file and its versions; the log has its size and hash.
                event["asked"] = _bounded({key: value if key != "text" else _measure(value) for key, value in body.items()})
                self.audit.tell({**event, "phase": "before"})
                event["phase"] = "after"
                given = self.changes[name](desk, body)
                self.index.request()
            else:
                raise AppError(404, "not_found", "This question does not exist. Ask for: " + ", ".join([*self.questions, *self.changes]))
        except AppError as error:
            self.audit.tell({**event, "refused": error.code})
            raise
        except Exception:
            self.audit.tell({**event, "refused": "internal"})
            raise
        try:
            number = self.audit.tell({**event, "given": given.seen})
        except AppError:
            if "phase" not in event:
                raise  # a question is not answered when it cannot be written down
            # A change that happened is not hidden because the line after it could not be written: the line before it says
            # what was going to happen. The answer goes out, and it is said that the log missed the rest.
            logging.error("The log of agents could not write what a change did")
            number = "missing"
        response = given.answer if isinstance(given.answer, Response) else json_response(given.answer)
        response.headers["X-Loci-Log"] = str(number)
        return response

    # ---- questions -----------------------------------------------------------------------------------------------

    def places(self, desk, _) -> Given:
        places = [{"place": scope.id, "label": scope.label, "writable": scope.writable} for scope in desk.scopes]
        return Given({"places": places}, {"places": [place["label"] for place in places]})

    def list(self, desk, query: Parameters) -> Given:
        found = desk.fs.list(query.text("place"), query.text("path", ""), show_hidden=query.flag("hidden"), offset=query.number("offset", 0, 100_000_000), limit=query.number("limit", 200, 500))
        entries = [{"path": item["path"], "kind": item["kind"], "size": item["size"], "modified": item["modified"]} for item in found["entries"]]
        return Given({"path": found["path"], "entries": entries, "total": found["total"], "more": found["has_more"]},
                     {"in": desk.fs.root(query.text("place")).place(found["path"]), "names": [item["name"] for item in found["entries"]]})

    def search(self, desk, query: Parameters) -> Given:
        chosen, folder = query.text("place"), validate_relative(query.text("path", ""))
        scopes = [desk.fs.root(chosen)] if chosen else desk.scopes
        rows = self.finder.search(query.text("q"), places=[(scope, scope.place(folder)[1]) for scope in scopes], show_hidden=query.flag("hidden"), limit=query.number("limit", 50, self.limits["search_results"]))
        entries, seen = [], []
        for row in rows:
            try:
                scope, clean = desk.fs.find(row["root"], row["path"])
                desk.fs.path(scope.id, clean)  # the index may be a little behind
            except AppError:
                continue
            passage = "".join(text for text, _ in row["snippet"] or [])
            entries.append({"place": scope.id, "path": clean, "passage": passage or None, "by": row["by"]})
            seen.append({"file": [row["root"], row["path"]], "passage": passage} if passage else {"file": [row["root"], row["path"]]})
        return Given({"entries": entries, "index": sorted({self.index.status(scope.storage.id) for scope in scopes})}, {"found": seen})

    def _may_know(self, root, clean: str) -> None:
        """Of a folder with "names only" an agent gets what the index gets: the names."""
        if self.index.reading.level(*root.place(clean)) != ALL:
            raise AppError(403, "names_only", "Of this folder you may know the names, and not what is in the files.")

    def read(self, desk, query: Parameters) -> Given:
        """Lines of text, also from Word, OpenDocument and PDF. Read once, so what is logged is what is given."""
        root, clean, path = desk.fs.path(query.text("place"), query.text("path"), allow_root=False)
        self._may_know(root, clean)
        content = desk.fs.read_bytes(root.id, clean, MAX_FILE)
        extension = path.suffix.lower()
        try:
            text = content.decode("utf-8") if extension in TEXT_EXTENSIONS or not supported(extension) else text_of(path, extension, len(content), content)
        except (UnicodeDecodeError, Unreadable):
            text = None
        if text is None:
            raise AppError(415, "no_text", "There is no text in this file that Loci can read. Ask for `file` to get it as it is.")
        start, count = max(1, query.number("from", 1, 100_000_000)), max(1, query.number("lines", MAX_LINES, MAX_LINES))
        piece, size, total = [], 0, text.count("\n") + (not text.endswith("\n") and bool(text))
        # Line by line, and only the asked ones are kept: millions of short lines are no list of millions of strings.
        for line in itertools.islice(io.StringIO(text, newline=""), start - 1, start - 1 + count):
            if size + len(line) > MAX_CHARACTERS and piece:
                break
            piece.append(line[:MAX_CHARACTERS])
            size += len(line)
        given, end = "".join(piece), start + len(piece) - 1
        whole = hashlib.sha256(content).hexdigest()
        return Given({"path": clean, "text": given, "from": start, "to": end, "lines": total, "sha256": whole},
                     {"file": root.place(clean), "sha256": whole, "lines": [start, end], "of": total, "piece": _measure(given)})

    def file(self, desk, query: Parameters) -> Given:
        root, clean, path = desk.fs.path(query.text("place"), query.text("path"), allow_root=False)
        self._may_know(root, clean)
        content = desk.fs.read_bytes(root.id, clean, MAX_FILE)
        return Given(Response(200, content, "application/octet-stream", {"Content-Disposition": disposition("attachment", path.name)}),
                     {"file": root.place(clean), "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)})

    # ---- changes -------------------------------------------------------------------------------------------------

    def write(self, desk, body: dict) -> Given:
        """A new file without `expected`; an existing one only with the hash of what was read, and its old content stays as a version."""
        root, clean, _ = desk.fs.path(body.get("place"), body.get("path"), must_exist=False, allow_root=False)
        self._may_know(root, clean)
        result = desk.operations.write_text(body.get("place"), body.get("path"), body.get("text"), body.get("expected"))
        return Given(result, {"file": desk.fs.root(body.get("place")).place(result["path"]), "sha256": result["sha256"], "new": result["new"]})

    def folder(self, desk, body: dict) -> Given:
        parent, _, name = validate_relative(body.get("path"), allow_root=False).rpartition("/")
        made = desk.operations.mkdir(body.get("place"), parent, name)
        return Given({"path": made["path"], "undo": made["undo"]}, {"folder": desk.fs.root(made["root"]).place(made["path"])})

    def move(self, desk, body: dict) -> Given:
        root, clean, _ = desk.fs.path(body.get("place"), body.get("path"), allow_root=False)
        self._may_know(root, clean)  # or it could be read in its new place
        done = desk.operations.transfer([{"root": body.get("place"), "path": body.get("path")}], body.get("to_place", body.get("place")), body.get("to", ""), copy=False, keep_both=False)
        places = [{"place": item["root"], "path": item["path"]} for item in done["entries"]]
        return Given({"entries": places, "undo": done["undo"]}, {"now": [desk.fs.root(item["root"]).place(item["path"]) for item in done["entries"]]})

    def rename(self, desk, body: dict) -> Given:
        done = desk.operations.rename(body.get("place"), body.get("path"), body.get("name"))
        return Given({"path": done["path"], "undo": done["undo"]}, {"now": desk.fs.root(done["root"]).place(done["path"])})

    def trash(self, desk, body: dict) -> Given:
        """To the trash, from which a person can take it back. An agent removes nothing for good."""
        done = desk.operations.trash([{"root": body.get("place"), "path": body.get("path")}])
        return Given({"undo": done["undo"]}, {"trash": done["entries"]})


def _measure(text: object) -> dict:
    content = text.encode("utf-8", "replace") if isinstance(text, str) else b""
    return {"characters": len(text) if isinstance(text, str) else 0, "sha256": hashlib.sha256(content).hexdigest()}


WHOLE = {"place", "path", "to", "to_place", "name", "destination", "q"}  # what names a file is kept whole: a path is at most 4096 bytes


def _bounded(value: object, depth: int = 0, key: str = "") -> object:
    """What an agent sent, as the log keeps it: the log holds what was asked, not whatever was sent along with it."""
    if isinstance(value, str):
        return value[:8192] if depth == 1 and key in WHOLE else value[:1000]
    if isinstance(value, dict) and depth < 4:
        return {str(key)[:100]: _bounded(item, depth + 1, str(key)) for key, item in list(value.items())[:50]}
    if isinstance(value, list) and depth < 4:
        return [_bounded(item, depth + 1) for item in value[:100]]
    return value if isinstance(value, (bool, int, float)) or value is None else "…"
