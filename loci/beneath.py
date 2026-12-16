"""Writing in a folder as it was checked, and not in whatever has its name a moment later.

`Filesystem.path` checks every folder on the way to a file. Between that check and the write, someone else on the machine
who may write in the folder could swap one of them for a link; a write by name would then follow it out of the storage
place. Here the folder a change happens in is opened from the storage place itself, by the kernel, without following one
link and without leaving it (Linux 5.6, openat2 with RESOLVE_BENEATH and RESOLVE_NO_SYMLINKS). The change then goes through
that open folder (/proc/self/fd/<n>/<name>), whatever its name is by then. Elsewhere, or outside a storage place, the path
is used as it is (SECURITY.md).
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
from pathlib import Path
import struct
import threading

from .errors import AppError
from .system import LINUX

OPENAT2 = 437  # the same number on x86_64 and arm64
BENEATH, NO_SYMLINKS, NO_MAGICLINKS = 0x08, 0x04, 0x02
_anchors: list[Path] = []
_lock = threading.Lock()
_libc = ctypes.CDLL(None, use_errno=True) if LINUX else None
_works = LINUX and os.path.isdir("/proc/self/fd")


def anchor(paths) -> None:
    """The storage places: everything written inside one is written through a folder opened from it."""
    with _lock:
        _anchors[:] = sorted({Path(path) for path in paths}, key=lambda path: -len(path.parts))


def _anchor_of(path: Path) -> Path | None:
    return next((place for place in _anchors if place == path.parent or place in path.parents), None)


def _open_beneath(place: Path, inside: str) -> int:
    start = os.open(place, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        how = struct.pack("=QQQ", os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC, 0, BENEATH | NO_SYMLINKS | NO_MAGICLINKS)
        found = _libc.syscall(OPENAT2, start, os.fsencode(inside or "."), ctypes.create_string_buffer(how, len(how)), len(how))
        if found < 0:
            code = ctypes.get_errno()
            if code == errno.ELOOP or code == errno.EXDEV:  # a folder on the way became a link, or leads out of the place
                raise AppError(409, "symlink", "Symbolic links are not opened, for safety.")
            raise OSError(code, os.strerror(code), str(place / inside))
        return found
    finally:
        os.close(start)


@contextlib.contextmanager
def safe(path: Path):
    """The path to use for a change of `path`: through its folder, opened as checked. Kept open for the `with` only."""
    path = Path(path)
    place = _anchor_of(path) if _works else None
    if place is None:
        yield path
        return
    try:
        folder = _open_beneath(place, path.parent.relative_to(place).as_posix())
    except OSError as error:
        if error.errno == errno.ENOSYS:  # a kernel before 5.6: as it was
            yield path
            return
        raise
    try:
        yield Path(f"/proc/self/fd/{folder}") / path.name
    finally:
        os.close(folder)
