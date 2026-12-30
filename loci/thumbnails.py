"""Small, upright pictures for the grid, made once and kept in the state folder."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
from pathlib import Path
import queue
import socket
import subprocess
import sys
import threading

from . import features
from .errors import AppError
from .system import LINUX, child, open_plain


EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".tif", ".tiff", ".bmp"}
# What the helper is asked for. `edge`: the longest side, for a picture that is seen whole; `least`: but its shortest side not
# under this, or a long screenshot is a thread. `short`: the shortest side, for one that fills a card and is cut off there
# (a tall screenshot of 320 high is 144 wide, and blown up to a card nobody can read it); `top`: cut off below, not around the middle.
SIZES = {
    "small": {"edge": 320}, "card": {"short": 560}, "gallery": {"short": 900, "top": True},
    "large": {"edge": 1600}, "page": {"edge": 1600, "least": 1080},
}
SECONDS = 20
KEEP_BYTES = 2 * 1024**3
LARGEST = 256 * 1024**2  # of a picture that goes to a helper as a whole
BEGINNING = 1024**2  # enough for what a camera writes about a photo
NOT_SHUT_OFF = 3  # what the helper ends with when it would not be safe to go on


class Helper:
    """One helper process, started when needed and replaced when it dies or takes too long."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.process = self.line = None

    def ask(self, source: Path, request: dict, most: int = LARGEST) -> bytes:
        """The answer of the helper about this picture, or nothing when it gave none. `most`: as much of it as it may need."""
        try:
            picture = open_plain(source)  # opened here, because the helper can open nothing itself
        except OSError:
            return b""
        with picture:
            try:
                if answer := self._hand_over(picture, request) if LINUX else self._send_along(picture, request, most):
                    return answer
            except OSError:  # too late, or gone
                pass
        if self.process is not None and self.process.poll() == NOT_SHUT_OFF and not Helper.warned:
            Helper.warned = True
            logging.warning("No thumbnails: this system cannot shut a process off from the files (Landlock, Linux 5.13 or later)")
        self.close()
        return b""

    warned = False

    def _start(self, **more) -> None:
        self.process = subprocess.Popen([sys.executable, "-P", "-m", "loci.thumbnailer", str(self.folder)], stderr=subprocess.DEVNULL, **more, **child())

    def _hand_over(self, picture, request: dict) -> bytes:
        if self.process is None or self.process.poll() is not None:
            self.close()
            self.line, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            self.line.settimeout(SECONDS)
            with theirs:
                self._start(stdin=theirs, stdout=subprocess.DEVNULL)
        socket.send_fds(self.line, [json.dumps(request).encode()], [picture.fileno()])
        return self.line.recv(64)

    def _send_along(self, picture, request: dict, most: int) -> bytes:
        """On Windows an opened file cannot be handed on, and a Mac has no line like the one above. There the helper gets the picture itself."""
        content = picture.read(most + 1)
        if len(content) > most and most == LARGEST:
            return b"no"
        if self.process is None or self.process.poll() is not None:
            self.close()
            self._start(stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        late = threading.Timer(SECONDS, self.process.kill)
        late.start()
        try:
            self.process.stdin.write(json.dumps({**request, "size": len(content)}).encode() + b"\n" + content)
            self.process.stdin.flush()
            return self.process.stdout.readline().rstrip(b"\n")
        finally:
            late.cancel()

    def close(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            for end in (self.process.stdin, self.process.stdout):
                if end is not None:
                    with contextlib.suppress(OSError):
                        end.close()
            self.process = None
        if self.line is not None:
            self.line.close()
            self.line = None


class Thumbnails:
    def __init__(self, data_dir: Path, helpers: int = 2):
        self.folder = data_dir / "thumbnails"
        self.folder.mkdir(exist_ok=True, mode=0o700)
        self.available = features.ready("thumbnails")
        self.all_helpers = [Helper(self.folder) for _ in range(helpers)]
        self.helpers = queue.Queue()
        for helper in self.all_helpers:
            self.helpers.put(helper)
        self.made = 0

    def get(self, source: Path, size: object) -> Path:
        """The thumbnail of this exact file: another time or size of the source is another thumbnail."""
        shape = SIZES.get(size if isinstance(size, str) else "", SIZES["small"])
        kind = str(shape["edge"]) if shape.keys() == {"edge"} else json.dumps(shape)
        if not self.available or source.suffix.lower() not in EXTENSIONS:
            raise AppError(404, "no_thumbnail", "No thumbnail can be made of this file.")
        info = source.stat()
        name = hashlib.sha256(f"{source}\0{info.st_mtime_ns}\0{info.st_size}\0{kind}".encode("utf-8", "surrogateescape")).hexdigest()
        target, refused = self.folder / f"{name}.webp", self.folder / f"{name}.no"
        if target.exists():
            os.utime(target)
            return target
        if not refused.exists():
            helper = self.helpers.get()
            try:
                if not target.exists() and helper.ask(source, {"target": target.name, **shape}) == b"no":
                    refused.touch()  # it looked, and it cannot be done; no answer at all says nothing about the picture
            finally:
                self.helpers.put(helper)
            self.made += 1
            if self.made % 500 == 0:
                self.trim()
        if not target.exists():
            raise AppError(404, "no_thumbnail", "No thumbnail can be made of this file.")
        return target

    def day(self, source: Path) -> str:
        """The day the camera noted in a photo, or nothing. It stands at the beginning of the file."""
        if not self.available:
            return ""
        helper = self.helpers.get()
        try:
            return helper.ask(source, {"day": True}, BEGINNING).removeprefix(b"day ").decode("ascii", "replace") if source.is_file() else ""
        finally:
            self.helpers.put(helper)

    def trim(self) -> None:
        """Keep the cache within its size; what was not looked at for longest goes first."""
        files = []
        with os.scandir(self.folder) as entries:
            for entry in entries:
                try:
                    info = entry.stat()
                except FileNotFoundError:
                    continue  # another helper was just finishing this one: it has its own name now
                files.append((info.st_mtime, info.st_size, entry.path))
        total = 0
        for _, size, path in sorted(files, reverse=True):
            total += size
            if total > KEEP_BYTES:
                Path(path).unlink(missing_ok=True)
        logging.info("Thumbnail cache checked")

    def close(self) -> None:
        """Wait until a helper is free, so a picture that is being made is finished and not left behind."""
        for _ in self.all_helpers:
            try:
                self.helpers.get(timeout=SECONDS + 5).close()
            except queue.Empty:
                logging.error("A thumbnail helper did not finish")
