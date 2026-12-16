"""HTTP: reading requests, sending answers and files, and the two kinds of server. It knows nothing about files or routes."""

from __future__ import annotations

from dataclasses import dataclass, field
from email.utils import formatdate, parsedate_to_datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import mimetypes
import logging
import os
from pathlib import Path
import re
import socket
import socketserver
from socketserver import ThreadingMixIn
import threading
import time
from typing import Callable
from urllib.parse import parse_qs, quote, urlsplit

from .config import Config
from .system import WINDOWS, open_plain
from .errors import AppError, Conflict
from . import traceless


CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
    "font-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
# User content shown inside the page: no scripts, no requests, no forms.
INLINE_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'"
# A browser's own PDF viewer does not run in a sandbox. Scripts in a PDF have no access to the page around it.
PDF_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; object-src 'self'; frame-ancestors 'self'", "X-Frame-Options": "SAMEORIGIN"}
DRAIN_BYTES = 256 * 1024


@dataclass
class Response:
    status: int = 200
    body: bytes = b""
    content_type: str = "application/json; charset=utf-8"
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class FileResponse:
    path: Path
    name: str
    inline: bool = False
    content_type: str = "application/octet-stream"
    cache: str = "private, no-cache"
    plain: bool = False  # a file in a storage place: opened as what was checked
    still: Callable[[], bool] | None = None  # asked between the pieces: False stops the sending (traceless.py)


@dataclass
class StreamResponse:
    """A download whose length is not known in advance; `write` receives the raw connection."""
    write: Callable
    name: str
    content_type: str


def host_name_of(host: str) -> str:
    found = HOST.fullmatch(host)
    return (found[1] or found[2]).lower() if found else ""


def download_type(name: str) -> str:
    """The type of a download, from its name: a phone that hears only "octet-stream" names a PDF `.bin`, whatever the name says.
    It goes as an attachment with nosniff, so it is saved, never shown; what could run in a page stays octet-stream all the same."""
    kind, coding = mimetypes.guess_type(name)
    if not kind or coding or kind.split(";")[0].endswith(("html", "xml", "script")):
        return "application/octet-stream"
    return kind


def etag(info: os.stat_result) -> str:
    return '"' + hashlib.sha256(f"{info.st_ino}-{info.st_size}-{info.st_mtime_ns}".encode()).hexdigest()[:32] + '"'


def requested_part(value: str | None, condition: str | None, size: int, tag: str, modified: float) -> tuple[int, int]:
    """The requested part as [start, end). Without a usable Range header that is the whole file."""
    if not value or not size or (condition and condition != tag and not _same_moment(condition, modified)):
        return 0, size
    match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", value.strip())
    if not match or not any(match.groups()):
        return 0, size  # several ranges, or another unit: the whole file is a valid answer
    first, last = match.groups()
    start = int(first) if first else max(0, size - int(last))
    end = min(int(last) + 1, size) if first and last else size
    if start >= end:
        raise AppError(416, "range", "This range of bytes lies outside the file.", {"Content-Range": f"bytes */{size}"})
    return start, end


def json_response(value: object, status: int = 200, headers: dict[str, str] | None = None) -> Response:
    # A name on disk that is no UTF-8 is carried as an escape, and goes back to the same bytes when it is asked for again.
    return Response(status, json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8", "backslashreplace"), headers=headers or {})


def disposition(kind: str, name: str) -> str:
    """The name twice: plain for old clients, and in full for the rest."""
    plain = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:120] or "download"
    return f"{kind}; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='', errors='surrogateescape')}"


class Parameters:
    """What a question asks for, from the address or from the body. A parameter that occurs twice is refused."""

    @classmethod
    def of(cls, body: dict) -> Parameters:
        """The same from JSON: text, numbers and switches; null is the same as leaving it out."""
        result = cls("")
        for key, value in body.items():
            if value is None:
                continue
            if not isinstance(value, (str, int)):
                raise AppError(400, "invalid_parameter", "The content of the request is not valid JSON.")
            result.values[key] = [str(int(value)) if not isinstance(value, str) else value]
        return result

    def __init__(self, text: str):
        try:
            self.values = parse_qs(text, keep_blank_values=True, max_num_fields=50)
        except ValueError:
            raise AppError(400, "invalid_parameter", "The request has too many parts.") from None

    def text(self, key: str, default: str | None = None) -> str | None:
        found = self.values.get(key)
        if found is None:
            return default
        if len(found) != 1:
            raise AppError(400, "invalid_parameter", "‘{key}’ may occur only once.", key=key)
        return found[0]

    def number(self, key: str, default: int, maximum: int) -> int:
        value = self.text(key)
        if value is None:
            return default
        if not (value.isascii() and value.isdigit()) or len(value) > 9 or int(value) > maximum:
            raise AppError(400, "invalid_parameter", "‘{key}’ has to be a number up to {maximum}.", key=key, maximum=maximum)
        return int(value)

    def flag(self, key: str) -> bool:
        value = self.text(key, "0")
        if value not in {"0", "1"}:
            raise AppError(400, "invalid_parameter", "‘{key}’ is on (1) or off (0).", key=key)
        return value == "1"


class Handler(BaseHTTPRequestHandler):
    server_version = "Loci"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    config: Config
    dispatch: Callable

    def setup(self):
        super().setup()
        self.connection.settimeout(PATIENCE)
        self.deadline = time.monotonic() + PATIENCE
        self.rfile = io.BufferedReader(_Punctual(self))

    def handle_one_request(self):
        self.deadline = time.monotonic() + HEADERS  # the request line and headers are small: who needs longer is not sending them
        self.sender = None
        try:
            super().handle_one_request()
        finally:
            if self.sender is not None:
                self.server.leave(self.sender)
                self.sender = None

    def _counted(self) -> bool:
        """Behind a proxy (a socket, or a connection from this machine itself): the sender is the address the proxy added last to
        X-Forwarded-For (what came before, the sender may have written itself). Someone on this machine can write that header
        too; they can also reach the machine in other ways, and SECURITY.md says so."""
        forwarded = [part.strip() for value in self.headers.get_all("X-Forwarded-For") or () for part in value.split(",") if part.strip()]
        sender = forwarded[-1][:64] if forwarded else str(self.client_address[0])
        if not self.server.enter(sender):
            return False
        self.sender = sender
        return True

    def parse_request(self) -> bool:
        understood = super().parse_request()
        if understood and _behind_a_proxy(self.client_address) and not self._counted():
            self.close_connection = True
            self.send_error(503)
            return False
        if understood and self.headers.defects:
            # A header that cannot be read as one ("Content-Length : 5") may be read as one by whatever stands in front of Loci:
            # then the two would disagree about where this request ends. Nothing is answered on that, and the line is closed.
            self.close_connection = True
            self.send_error(400)
            return False
        self.deadline = time.monotonic() + PATIENCE  # for the body and the answer together, and not for every byte again
        return understood

    def _drained(self, body) -> bool:
        """What was sent and not read is waited for briefly, or the line is closed: a body that never comes holds no place."""
        self.deadline = min(self.deadline, time.monotonic() + 2)
        try:
            return body.drained()
        except OSError:
            return False

    # ---- the request ---------------------------------------------------------------------------------------------

    def one_header(self, name: str) -> str | None:
        values = self.headers.get_all(name)
        if values is None:
            return None
        if len(values) != 1:
            raise AppError(400, "duplicate_header", "A security header occurs more than once.")
        return values[0]

    def cookie(self, name: str) -> str | None:
        for part in ";".join(self.headers.get_all("Cookie") or ()).split(";"):
            key, _, value = part.strip().partition("=")
            if key == name:
                return value
        return None

    def content_length(self, maximum: int) -> int:
        if self.headers.get_all("Transfer-Encoding"):  # any, also an empty one before a real one
            raise AppError(400, "chunked", "Chunked requests are not supported.")
        value = self.one_header("Content-Length")
        if value is None or not (value.isascii() and value.isdigit()) or len(value) > 20:
            raise AppError(411, "length_required", "The size of the request is missing or not valid.")
        if int(value) > maximum:
            raise AppError(413, "too_large", "The request is larger than allowed.")
        return int(value)

    def json_body(self, maximum: int | None = None) -> dict:
        length = self.content_length(maximum or self.config.limits["json_bytes"])
        if self.headers.get_content_type() != "application/json":
            raise AppError(415, "json_required", "This action expects JSON.")
        try:
            value = json.loads(self.rfile.read(length), parse_constant=_no_number, parse_float=_finite)
        except (ValueError, RecursionError):
            raise AppError(400, "invalid_json", "The content of the request is not valid JSON.") from None
        if not isinstance(value, dict):
            raise AppError(400, "invalid_json", "The content of the request has to be an object.")
        return value

    def site(self) -> str:
        """The address the browser asked for. A proxy that speaks to a Unix socket may have no name to call it by and say
        "localhost" (Tailscale does); it then tells the address in X-Forwarded-Host. Only a proxy can reach that socket,
        so only there is it believed."""
        host = self.one_header("Host") or ""
        if host == "localhost" and self.config.socket:
            return self.one_header("X-Forwarded-Host") or ""
        return host

    def host_name(self) -> str:
        """The name in Host, read in one way for every question about it: a name, an IPv4 or [IPv6] address, an optional port,
        and nothing else (`127.0.0.1:1@x` is no host). What does not fit is ''."""
        return host_name_of(self.site())

    def _check_host(self) -> None:
        host, name = self.site().lower(), self.host_name()
        if not name or not {host, name} & self.config.allowed_hosts:
            raise AppError(421, "host", "This host name is not allowed.")

    # ---- the answer ----------------------------------------------------------------------------------------------

    def do_GET(self):
        self.started = False
        # The body of a refused request is still on its way. Unless it is read or the connection ends, the next request
        # on this connection would start in the middle of it.
        lengths = self.headers.get_all("Content-Length") or []
        if self.headers.get_all("Transfer-Encoding") or len(lengths) > 1 or lengths and not (lengths[0].isascii() and lengths[0].isdigit() and len(lengths[0]) <= 20):
            # Where this request ends is not certain, so what follows on this connection is not read as another one.
            self.close_connection, self.rfile = True, _Counted(self.rfile, None)
            self._problem(AppError(400, "chunked", "Chunked requests are not supported.", {"Connection": "close"}))
            return
        body = _Counted(self.rfile, lengths[0] if lengths else None)
        self.rfile = body
        try:
            self._answer()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        finally:
            self.rfile = body.raw
            if not self._drained(body):
                self.close_connection = True

    do_HEAD = do_POST = do_PUT = do_DELETE = do_GET

    def _answer(self) -> None:
        try:
            self._check_host()
            target = urlsplit(self.path)
            self._send(self.dispatch(self.command, target.path, Parameters(target.query), self))
        except Conflict as error:
            self._problem(error, current_hash=error.current_hash, **getattr(error, "more", {}))
        except AppError as error:
            self._problem(error, **getattr(error, "more", {}))
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            raise
        except Exception as error:
            logging.error("Unhandled request error (%s)", type(error).__name__)
            if os.environ.get("LOCI_DEBUG") == "yes":
                logging.exception("Details")
            self._problem(AppError(500, "internal", "Something unexpected went wrong. Nothing was overwritten."))

    def _problem(self, error: AppError, **extra) -> None:
        if self.started:
            # Half an answer is already sent; ending the connection tells the browser that it is incomplete.
            self.close_connection = True
            return
        if error.values:
            extra |= {"template": error.template, "values": error.values}
        self._send(json_response({"error": error.code, "message": error.message, **extra}, error.status, error.headers))

    def _send(self, response: Response | FileResponse | StreamResponse) -> None:
        if isinstance(response, FileResponse):
            self._send_file(response)
        elif isinstance(response, StreamResponse):
            self._send_stream(response)
        else:
            self._head(response.status, {"Content-Type": response.content_type, "Content-Length": str(len(response.body)), **response.headers})
            if self.command != "HEAD":
                self.wfile.write(response.body)

    def _head(self, status: int, headers: dict[str, str]) -> None:
        self.started = True
        self.send_response(status)
        # What is not said to be keepable is not kept: after logging out, the back button shows nothing.
        for key, value in {"Cache-Control": "no-store", **SECURITY_HEADERS, **headers}.items():
            self.send_header(key, value)
        if not self._drained(self.rfile):
            self.send_header("Connection", "close")
        self.end_headers()

    def _send_stream(self, response: StreamResponse) -> None:
        self.close_connection = True
        self._head(200, {
            "Content-Type": response.content_type, "Content-Disposition": disposition("attachment", response.name),
            "Transfer-Encoding": "chunked", "Connection": "close",
        })
        if self.command != "HEAD":
            response.write(self.wfile)

    def _send_file(self, response: FileResponse) -> None:
        with (open_plain(response.path) if response.plain else response.path.open("rb")) as handle:
            info = os.fstat(handle.fileno())
            tag = etag(info)
            headers = {
                "Content-Type": response.content_type, "Accept-Ranges": "bytes", "ETag": tag, "Cache-Control": response.cache,
                "Last-Modified": formatdate(info.st_mtime, usegmt=True),
                "Content-Disposition": disposition("inline" if response.inline else "attachment", response.name),
            }
            if response.inline:
                headers |= PDF_HEADERS if response.content_type == "application/pdf" else {"Content-Security-Policy": INLINE_CSP}
            if self.headers.get("If-None-Match") == tag:
                self._head(304, {key: headers[key] for key in ("ETag", "Cache-Control")})
                return
            start, end = self._range(info.st_size, tag, info.st_mtime)
            partial = (start, end) != (0, info.st_size)
            if partial:
                headers["Content-Range"] = f"bytes {start}-{end - 1}/{info.st_size}"
            self._head(206 if partial else 200, {**headers, "Content-Length": str(end - start)})
            if self.command == "HEAD":
                return
            handle.seek(start)
            remaining = end - start
            piece = 256 * 1024 if response.still else 1024 * 1024  # a traceless place: asked more often whether it is still there
            if response.still:
                traceless.sending(self.connection)
            try:
                self._send_pieces(response, handle, remaining, piece)
            finally:
                if response.still:
                    traceless.sent(self.connection)

    def _send_pieces(self, response: FileResponse, handle, remaining: int, piece: int) -> None:
        while remaining:
            if response.still and not response.still():
                self.close_connection = True  # let go of: what was sent stays a part
                return
            chunk = handle.read(min(piece, remaining))
            if not chunk:
                self.close_connection = True  # the file became shorter while it was being sent
                return
            self.wfile.write(chunk)
            remaining -= len(chunk)

    def _range(self, size: int, tag: str, modified: float) -> tuple[int, int]:
        return requested_part(self.one_header("Range"), self.one_header("If-Range"), size, tag, modified)

    def log_message(self, format_string, *args) -> None:
        """Method and status only: an address contains names of files and words that were searched for."""
        logging.info("HTTP %s %s", self.command, args[1] if len(args) > 1 else "")


def _same_moment(text: str, modified: float) -> bool:
    try:
        return int(parsedate_to_datetime(text).timestamp()) == int(modified)
    except (TypeError, ValueError):
        return False


def _no_number(name: str):
    raise ValueError(f"{name} is no number")  # NaN and Infinity: Python reads them, a browser does not, and they would end up in the log


def _finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):  # 1e999 is read as infinity
        raise ValueError(f"{text} is too large")
    return number


class _Punctual(io.RawIOBase):
    """Reads from the connection until the deadline of the request. A byte now and then does not keep a place occupied for ever."""

    def __init__(self, handler):
        self.handler = handler

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        left = min(PATIENCE, self.handler.deadline - time.monotonic())
        if left <= 0:
            raise TimeoutError
        self.handler.connection.settimeout(left)
        try:
            return self.handler.connection.recv_into(buffer)
        finally:
            self.handler.connection.settimeout(PATIENCE)  # what goes out has its own time


class _Counted:
    """The request body, with a count of what was not read yet."""

    def __init__(self, raw, length: str | None):
        self.raw = raw
        self.left = int(length) if length and length.isascii() and length.isdigit() else 0

    def read(self, size: int) -> bytes:
        data = self.raw.read(min(size, self.left))
        self.left -= len(data)
        return data

    def drained(self) -> bool:
        """Read a small remainder away; a large one is not worth waiting for."""
        while 0 < self.left <= DRAIN_BYTES:
            if not self.read(self.left):
                return False
        return self.left == 0


PATIENCE, HEADERS, SLOTS, PER_SENDER = 60, 10, 128, 32
HOST = re.compile(r"\[([0-9A-Fa-f:.]+)\](?::\d{1,5})?|([A-Za-z0-9.-]+)(?::\d{1,5})?")  # seconds for a request; connections (the example unit allows 160 tasks)


def _behind_a_proxy(client_address) -> bool:
    """A socket, or a connection from this machine: a proxy such as Caddy or Tailscale, which speaks for many senders."""
    return client_address[0] == "local" or str(client_address[0]) in {"127.0.0.1", "::1"} or str(client_address[0]).startswith("127.")


class _Limited:
    """At most so many connections at the same time. The next one waits for a moment and is then refused."""

    daemon_threads = True
    request_queue_size = 64

    def __init__(self, address, handler, bind_and_activate=True):
        self.slots = threading.BoundedSemaphore(SLOTS)
        self.senders, self.senders_lock = {}, threading.Lock()
        super().__init__(address, handler, bind_and_activate)

    def enter(self, sender: str) -> bool:
        """One sender holds at most PER_SENDER places: who keeps many busy, keeps only those, and not the door for the rest."""
        with self.senders_lock:
            if self.senders.get(sender, 0) >= PER_SENDER:
                return False
            self.senders[sender] = self.senders.get(sender, 0) + 1
            return True

    def leave(self, sender: str) -> None:
        with self.senders_lock:
            left = self.senders.get(sender, 1) - 1
            if left > 0:
                self.senders[sender] = left
            else:
                self.senders.pop(sender, None)

    def process_request(self, request, client_address):
        # A direct connection is counted by its address at once. Behind the proxy of a socket every connection comes from
        # the proxy: there the sender is known only from its headers (Handler.parse_request).
        sender = None if _behind_a_proxy(client_address) else str(client_address[0])
        if sender is not None and not self.enter(sender):
            self.shutdown_request(request)
            return
        if not self.slots.acquire(blocking=False):  # never waits: the door keeps opening for the others
            if sender is not None:
                self.leave(sender)
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            if sender is not None:
                self.leave(sender)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()
            if not _behind_a_proxy(client_address):
                self.leave(str(client_address[0]))

    def handle_error(self, request, client_address):
        logging.error("A connection ended unexpectedly")


class TcpServer(_Limited, ThreadingHTTPServer):
    allow_reuse_address = not WINDOWS  # there it would let another program take the same address


class UnixServer(_Limited, ThreadingMixIn, getattr(socketserver, "UnixStreamServer", socketserver.TCPServer)):  # Windows has none
    def get_request(self):
        connection, _ = super().get_request()
        return connection, ("local", 0)


def _from_systemd(config: Config):
    """The address systemd holds for Loci (loci.socket), when it gave one, and it is the configured one. Then a restart never
    leaves the port free for someone else on this machine to take."""
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        return None
    for name in ("LISTEN_PID", "LISTEN_FDS", "LISTEN_FDNAMES"):
        os.environ.pop(name, None)
    given = socket.socket(fileno=3)
    try:
        address = given.getsockname()
    except OSError:
        given.detach()
        return None
    if given.family != socket.AF_INET or address[:2] != (config.host, config.port):
        given.detach()
        logging.error("The address systemd gave is not the one in the configuration; Loci listens on its own")
        return None
    os.set_inheritable(3, False)
    return given


def create_server(config: Config, dispatch: Callable):
    handler = type("LociHandler", (Handler,), {"config": config, "dispatch": staticmethod(dispatch)})
    if not config.socket:
        given = _from_systemd(config)
        if given is None:
            return TcpServer((config.host, config.port), handler)
        server = TcpServer((config.host, config.port), handler, bind_and_activate=False)
        server.socket.close()
        server.socket, server.server_address = given, given.getsockname()[:2]
        server.server_name, server.server_port = config.host, config.port
        return server
    if config.socket.exists() or config.socket.is_symlink():
        if not config.socket.is_socket():
            raise RuntimeError("The configured socket path exists and is not a socket")
        config.socket.unlink()
    config.socket.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    server = UnixServer(str(config.socket), handler)
    os.chmod(config.socket, config.socket_mode)
    return server
