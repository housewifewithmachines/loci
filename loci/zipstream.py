"""Bounded, streamed ZIP downloads without a temporary archive on disk."""

from __future__ import annotations

import os
from pathlib import Path
import time
from typing import Callable
import zipfile

from .errors import AppError
from .fs import internal
from .system import is_link, open_plain


COMPRESSED = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".mp3", ".mp4", ".zip", ".docx", ".odt", ".pdf", ".gz", ".xz"}


class ChunkedWriter:
    """A buffered unseekable file object that writes HTTP/1.1 chunks."""

    def __init__(self, raw):
        self.raw = raw
        self.buffer = bytearray()
        self.position = 0
        self.finished = False

    def writable(self):
        return True

    def seekable(self):
        return False

    def tell(self):
        return self.position

    def write(self, data):
        self.buffer.extend(data)
        self.position += len(data)
        if len(self.buffer) >= 1024 * 1024:
            self.flush()
        return len(data)

    def flush(self):
        if self.buffer:
            self.raw.write(f"{len(self.buffer):X}\r\n".encode("ascii"))
            self.raw.write(self.buffer)
            self.raw.write(b"\r\n")
            self.buffer.clear()

    def finish(self):
        if not self.finished:
            self.flush()
            self.raw.write(b"0\r\n\r\n")
            self.finished = True


class ZipDownload:
    """Files and folders with the name each gets in the ZIP. Two of the same name both stay: the second gets a number."""

    def __init__(self, sources: list[tuple[Path, str]], hides: Callable[[Path], bool] = lambda _path: False):
        """`hides` tells of a path whether it does not exist for who asks; then it is not in the ZIP either."""
        self.hides = hides
        self.members = []
        self.directories = []
        self.total = 0
        taken: set[str] = set()
        for source, name in sources:
            name = name.replace("/", "_").lstrip(".") or "Loci"  # the label of a place is free text, and no path
            name = self._free(name, source.is_dir(), taken)
            if source.is_dir():
                self._folder(source, name)
            else:
                self._add(source, name)

    @staticmethod
    def _free(name: str, folder: bool, taken: set[str]) -> str:
        stem, dot, extension = (name, "", "") if folder else name.rpartition(".") if name.rfind(".") > 0 else (name, "", "")
        number, free = 1, name
        while free.casefold() in taken:
            number += 1
            free = f"{stem} ({number}){dot}{extension}"
        taken.add(free.casefold())
        return free

    def _folder(self, folder: Path, base: str) -> None:
        self.directories.append(f"{base}/".replace("\\", "_"))
        for directory, dirnames, filenames in os.walk(folder, followlinks=False):
            current = Path(directory)
            dirnames[:] = [name for name in dirnames if not internal(name) and not self.hides(current / name)]
            for name in dirnames:
                if is_link(current / name):
                    raise AppError(409, "symlink", "A folder with symbolic links is not zipped.")
                self.directories.append(f"{base}/{(current / name).relative_to(folder).as_posix()}/".replace("\\", "_"))
            for name in filenames:
                if not internal(name) and not self.hides(current / name):
                    self._add(current / name, f"{base}/{(current / name).relative_to(folder).as_posix()}")

    def _add(self, source: Path, name: str) -> None:
        if is_link(source) or not source.is_file():
            raise AppError(409, "special_file", "This folder contains something that is not an ordinary file and is not zipped.")
        if len(self.members) >= 5000:
            raise AppError(413, "too_many_files", "A ZIP download can contain at most 5,000 files.")
        info = source.stat()
        self.total += info.st_size
        if self.total > 8 * 1024**3:
            raise AppError(413, "too_large", "A ZIP download can contain at most 8 GiB.")
        name = name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")  # a name that is no UTF-8 gets a sign where it is not
        self.members.append((source, name.replace("\\", "_"), info))  # on Windows that sign divides folders, and could climb out of this one

    def write(self, raw) -> None:
        writer = ChunkedWriter(raw)
        with zipfile.ZipFile(writer, "w", allowZip64=True) as archive:
            for name in self.directories:
                archive.writestr(name, b"")
            for source, name, info in self.members:
                entry = zipfile.ZipInfo(name, time.localtime(info.st_mtime)[:6])
                entry.file_size = info.st_size
                entry.external_attr = 0o100600 << 16
                entry.compress_type = zipfile.ZIP_STORED if source.suffix.lower() in COMPRESSED else zipfile.ZIP_DEFLATED
                with open_plain(source) as content, archive.open(entry, "w") as target:
                    while chunk := content.read(1024 * 1024):
                        target.write(chunk)
        writer.finish()
