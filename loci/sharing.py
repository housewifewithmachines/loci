"""Share links: the only files Loci gives to someone who is not logged in."""

from __future__ import annotations

import base64
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Callable

from .errors import AppError
from .store import Store, fingerprint
from .throttle import Throttle
from .web import FileResponse, Handler, Response, download_type, etag, json_response, requested_part


SHARE_ID = re.compile(r"[A-Za-z0-9_-]{40,64}")
ADDRESS = re.compile(r"/s/([A-Za-z0-9_-]{40,64})(/info|/download|/open)?/?")
COOKIE, PASS_SECONDS = "__Secure-loci-share", 3600
PASSES_PER_LINK, MOST_PASSES = 50, 10_000
RESUME_SECONDS = 3600


class Sharing:
    def __init__(self, store: Store, locate: Callable[[str, str, str], Path], page: Path):
        """`locate` finds the file as the maker of the link sees it now: a link never reaches further than its maker."""
        self.store = store
        self.locate = locate
        self.page = page
        self.throttle = Throttle(10, 900, "share_throttled", "Too many wrong attempts. Try this link again in fifteen minutes.")
        self.counted: dict[str, tuple[float, int]] = {}  # link -> when a download was counted, and how many bytes may still be fetched for it
        self.passes: dict[str, tuple[str, float]] = {}  # fingerprint of what a browser got for the right password -> link, until when
        self.lock = threading.Lock()

    def answer(self, method: str, path: str, handler: Handler) -> Response | FileResponse:
        match = ADDRESS.fullmatch(path)
        if method not in {"GET", "HEAD"} and not (method == "POST" and match and match[2] == "/open"):
            raise AppError(405, "method", "A share link can only be read.", {"Allow": "GET, HEAD"})
        if not match:
            raise AppError(404, "not_found", "This share link does not exist.")
        share_id, part = match.groups()
        if part == "/open":
            return self._enter(share_id, method, handler)
        if part is None:  # the page tells nothing; it asks for the rest, and for the password when there is one
            return Response(200, self.page.read_bytes(), "text/html; charset=utf-8", {"Cache-Control": "no-cache"})
        # With If-Range the whole file may be the answer, whatever was asked: then it counts as the whole file.
        # Through one_header: two of them are refused here, before anything is counted, and not only when it is sent.
        asked_range, if_range = (handler.one_header("Range"), handler.one_header("If-Range")) if part == "/download" else (None, None)
        wanted = asked_range or "" if part == "/download" and method == "GET" and not if_range else ""
        share = self._open(share_id, handler, resuming=self._resumes(share_id, wanted))
        source = self.locate(share["user"], share["root"], share["path"])
        if not source.is_file():
            raise AppError(404, "not_found", "This file is no longer there.")
        if part == "/download":
            info = source.stat()
            # Counted only when something is sent: not for a part that does not exist, nor for "you have it already".
            try:  # what will be sent, worked out the same way as when it is sent
                sent = requested_part(asked_range, if_range, info.st_size, etag(info), info.st_mtime)
            except AppError:
                sent = None  # 416: nothing goes out
            if method == "GET" and sent is not None and handler.headers.get("If-None-Match") != etag(info):
                self._count(share_id, wanted, info.st_size)
            return FileResponse(source, source.name, content_type=download_type(source.name), cache="private, no-store", plain=True)
        info = source.stat()
        return json_response({"name": source.name, "size": info.st_size, "modified": info.st_mtime, "expires": share["expires"]})

    @staticmethod
    def _part(wanted: str, size: int) -> int:
        """How many bytes the answer to this Range has. What is not one clear part is answered with the whole file."""
        match = re.fullmatch(r"bytes=(\d{1,18})-(\d{0,18})", wanted)
        return max(0, min(int(match[2] or size), size - 1) - int(match[1]) + 1) if match else size

    def _allowance(self, share_id: str, wanted: str) -> tuple[float, int] | None:
        """What may still be fetched for a download that was counted, when this can be a later part of it. Ask with the lock held."""
        moment, left = self.counted.get(share_id, (0.0, 0))
        match = re.fullmatch(r"bytes=(\d{1,18})-(\d{0,18})", wanted)
        return (moment, left) if match and int(match[1]) and left > 0 and time.time() - moment < RESUME_SECONDS else None

    def _resumes(self, share_id: str, wanted: str) -> bool:
        with self.lock:
            return self._allowance(share_id, wanted) is not None

    def _count(self, share_id: str, wanted: str, size: int) -> None:
        """Every counted download gives twice the file in bytes. So a film can be wound back, and leaving out the first byte, or
        asking for many parts at once, is no way around the limit."""
        length = self._part(wanted, size)
        with self.lock:
            allowance = self._allowance(share_id, wanted)
            if allowance and length <= allowance[1]:
                self.counted[share_id] = allowance[0], allowance[1] - length
                return
            self.store.register_download(share_id)
            now = time.time()
            self.counted = {key: kept for key, kept in self.counted.items() if now - kept[0] < RESUME_SECONDS}
            self.counted[share_id] = now, 2 * size - length  # a film is watched in pieces, back and forth: at most twice the file per count

    def _enter(self, share_id: str, method: str, handler: Handler) -> Response:
        """The right password gives this browser an hour for this link, and nothing else."""
        if method != "POST" or handler.one_header("X-Loci-Request") != "fetch":
            raise AppError(405, "method", "A share link can only be read.", {"Allow": "GET, HEAD"})
        given = handler.json_body(4096).get("password")
        self.store.shared(share_id, passed=True)  # a link that does not exist is not remembered
        self.throttle.take(share_id)  # counted before it is judged; the right one takes the count away
        self.store.shared(share_id, given if isinstance(given, str) else None)
        self.throttle.clear(share_id)
        value, now = secrets.token_urlsafe(32), time.time()
        with self.lock:
            self.passes = {key: kept for key, kept in self.passes.items() if kept[1] > now}
            # As many as browsers can sensibly use: who asks again and again only pushes out their own oldest ones.
            mine = [key for key, kept in self.passes.items() if kept[0] == share_id]
            for key in mine[:max(0, len(mine) - PASSES_PER_LINK + 1)]:
                del self.passes[key]
            while len(self.passes) >= MOST_PASSES:
                del self.passes[next(iter(self.passes))]
            self.passes[fingerprint(value)] = share_id, now + PASS_SECONDS
        return json_response({"ok": True}, headers={"Set-Cookie": f"{COOKIE}={value}; Path=/s/{share_id}; Max-Age={PASS_SECONDS}; Secure; HttpOnly; SameSite=Strict"})

    def _passed(self, share_id: str, handler: Handler) -> bool:
        with self.lock:
            link, until = self.passes.get(fingerprint(handler.cookie(COOKIE) or ""), ("", 0))
        return link == share_id and until > time.time()

    def _open(self, share_id: str, handler: Handler, resuming: bool = False):
        """Ten wrong passwords close a link for fifteen minutes."""
        if self._passed(share_id, handler):
            return self.store.shared(share_id, passed=True, resuming=resuming)
        supplied = self._supplied(handler)
        if supplied is None:
            self.throttle.check(share_id)
        else:
            self.throttle.take(share_id)  # counted before it is judged, so that many at the same moment are not many free guesses
        try:
            shared = self.store.shared(share_id, supplied, resuming=resuming)
        except AppError as error:
            if error.status == 404 and supplied is not None:
                self.throttle.clear(share_id)  # a link that does not exist is not something to guess at, and fills nothing
            if error.status in {401, 403} and handler.one_header("X-Loci-Request") == "fetch":
                raise AppError(401, error.code, error.message) from None  # our own page asks, and not the browser
            if error.status in {401, 403}:
                # 401 for both, so the browser asks again instead of keeping a wrong password.
                raise AppError(401, error.code, error.message, {"WWW-Authenticate": 'Basic realm="Loci", charset="UTF-8"'}) from None
            raise
        if supplied is not None:
            self.throttle.clear(share_id)
        return shared

    @staticmethod
    def _supplied(handler: Handler) -> str | None:
        """The password from Basic authentication; the user name is not looked at."""
        header = handler.one_header("Authorization") or ""
        if not header.startswith("Basic "):
            return None
        try:
            return base64.b64decode(header[6:], validate=True).decode("utf-8").split(":", 1)[1]
        except (ValueError, IndexError):
            return None
