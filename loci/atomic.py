"""Moves that never replace anything: the kernel refuses when the target name exists."""

from __future__ import annotations

import ctypes
import errno
import os
from pathlib import Path

from . import beneath
from .system import WINDOWS


AT_FDCWD = -100
RENAME_NOREPLACE, RENAME_EXCL = 1, 4
_libc = None if WINDOWS else ctypes.CDLL(None, use_errno=True)


def rename_noreplace(source: Path, target: Path) -> None:
    """Rename within one filesystem. Raises FileExistsError when `target` exists, OSError(EXDEV) across filesystems. Both
    through their folders as checked (beneath.safe)."""
    with beneath.safe(Path(source)) as from_here, beneath.safe(Path(target)) as to_there:
        _rename_noreplace(from_here, to_there)


def _rename_noreplace(source: Path, target: Path) -> None:
    if WINDOWS:  # there a rename refuses a name that exists by itself
        os.rename(source, target)
        return
    if hasattr(_libc, "renameat2"):
        result = _libc.renameat2(AT_FDCWD, os.fsencode(source), AT_FDCWD, os.fsencode(target), RENAME_NOREPLACE)
        if result == 0:
            return
        code = ctypes.get_errno()
        if code not in {errno.EINVAL, errno.ENOSYS}:
            raise OSError(code, os.strerror(code), str(source), None, str(target))
    if hasattr(_libc, "renamex_np"):  # the same on a Mac
        if _libc.renamex_np(os.fsencode(source), os.fsencode(target), RENAME_EXCL) == 0:
            return
        code = ctypes.get_errno()
        if code not in {errno.EINVAL, errno.ENOTSUP}:
            raise OSError(code, os.strerror(code), str(source), None, str(target))
    # The filesystem does not know the flag. A hard link refuses an existing name just as well, for files.
    if source.is_dir():
        if os.path.lexists(target):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(target))
        os.rename(source, target)
        return
    os.link(source, target, follow_symlinks=False)
    os.unlink(source)


def sync_directory(directory: Path) -> None:
    """Make a rename in this directory survive a power cut."""
    if WINDOWS:  # a folder cannot be opened there, and NTFS keeps a journal of its own
        return
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def numbered(name: str, number: int) -> str:
    """`photo.jpg` becomes `photo (2).jpg`; a leading dot is part of the name, not an extension."""
    stem, dot, extension = name.rpartition(".")
    if not stem or not dot:
        return f"{name} ({number})"
    return f"{stem} ({number}).{extension}"
