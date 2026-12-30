"""The `.loci` folder of a storage root: unfinished uploads and the trash, on the same disk as the files.

Because it is the same disk, trash and restore are renames: instant for a video of any size, and never a half copy.
Everything in it is an ordinary file, so the trash stays readable without Loci:

    .loci/incoming/<id>             an upload or copy that is not finished yet
    .loci/trash/<id>/<name>         the file or folder itself, unchanged
    .loci/trash/<id>/.loci-origin   where it came from, as text
"""

from __future__ import annotations

import errno
import os
from pathlib import Path
import shutil
import stat
import time
from typing import Callable
import uuid

from . import beneath
from .atomic import rename_noreplace, sync_directory
from .errors import AppError
from .system import WINDOWS, hide, same_place


FOLDER = ".loci"
SAVE_PREFIX = ".loci-save-"  # of what is not finished yet
ORIGIN = ".loci-origin"
STALE_SECONDS = 24 * 3600


class Workspace:
    def __init__(self, root: Path):
        self.root = root
        self.folder = root / FOLDER
        self.incoming = self.folder / "incoming"
        self.trash = self.folder / "trash"

    def _ensure(self, directory: Path) -> Path:
        for part in (self.folder, directory):
            try:
                with beneath.safe(part) as made:
                    made.mkdir(mode=0o700)
                if part == self.folder:
                    hide(part)
            except FileExistsError:
                if not stat.S_ISDIR(part.lstat().st_mode) or part == self.folder and not same_place(part.parent, (FOLDER,)):
                    raise NotADirectoryError(errno.ENOTDIR, "the workspace is not a folder", str(part)) from None
            ours(part)
        return directory

    def new_incoming(self) -> Path:
        return self._ensure(self.incoming) / uuid.uuid4().hex

    def new_trash(self, identifier: str, origin: str) -> Path:
        """The folder that will hold one trashed item; the caller moves the item into it."""
        place = self._ensure(self.trash) / identifier
        with beneath.safe(place) as made:
            made.mkdir(mode=0o700)
        with beneath.safe(place / ORIGIN) as made:
            made.write_text(origin + "\n", encoding="utf-8")
        return place

    def trashed(self, identifier: str, name: str) -> Path:
        return self.trash / identifier / name

    def drop_trash(self, identifier: str) -> None:
        """Remove the folder of one trash item, with whatever is still in it. Gone already is fine."""
        if os.path.lexists(self.trash / identifier):
            remove_tree(self.trash / identifier)

    def sweep(self) -> int:
        """Remove uploads that never finished and are older than a day. Returns how many. Only in a workspace that is Loci's
        own, and through its folder as checked: a `.loci` that someone else made, or a link put there, is never swept."""
        removed = 0
        try:
            ours(self.folder)
            ours(self.incoming)
            entries = list(os.scandir(self.incoming))
        except FileNotFoundError:
            return 0
        for entry in entries:
            if time.time() - entry.stat(follow_symlinks=False).st_mtime < STALE_SECONDS:
                continue
            if entry.is_dir(follow_symlinks=False):
                remove_tree(Path(entry.path))
            else:
                with beneath.safe(Path(entry.path)) as through:
                    through.unlink()
            removed += 1
        return removed


def ours(folder: Path) -> None:
    """A folder of the workspace is Loci's own: a real folder, of the account Loci runs as, that nobody else may enter. One
    that someone else on this machine made first is not taken for it; everything Loci writes in it would otherwise be theirs
    to point elsewhere."""
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise NotADirectoryError(errno.ENOTDIR, "the workspace is not a folder", str(folder))
    if not WINDOWS and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise PermissionError(errno.EPERM, "the workspace is not Loci's own (someone else's, or open to others)", str(folder))


def same_content(left: Path, right: Path) -> bool:
    """Compare two files byte by byte, or two folders entry by entry. A link is compared as a link and never followed, and
    what is neither file nor folder (a pipe) is never opened: opening one waits for ever."""
    if left.is_symlink() or right.is_symlink():
        return left.is_symlink() and right.is_symlink() and os.readlink(left) == os.readlink(right)
    kinds = stat.S_IFMT(left.lstat().st_mode), stat.S_IFMT(right.lstat().st_mode)
    if kinds[0] != kinds[1]:
        return False
    if stat.S_ISDIR(kinds[0]):
        names = sorted(os.listdir(left))
        return names == sorted(os.listdir(right)) and all(same_content(left / name, right / name) for name in names)
    if not stat.S_ISREG(kinds[0]):
        return True  # of the same kind; there is nothing in it to compare
    with left.open("rb") as first, right.open("rb") as second:
        while True:
            block = first.read(1024 * 1024)
            if block != second.read(1024 * 1024):
                return False
            if not block:
                return True


def copy_item(source: Path, target: Path, hides: Callable[[Path], bool] | None = None) -> None:
    """Copy a file or folder with its times; links are copied as links and never followed. What is hidden from who asks stays behind."""
    if source.is_dir() and not source.is_symlink():
        if WINDOWS and any(os.path.isjunction(os.path.join(directory, name)) for directory, folders, _ in os.walk(source) for name in folders):
            raise AppError(409, "symlink", "This folder contains a link to another place, and is not copied.")  # it would be followed
        with beneath.safe(target) as into:  # written into the folder as it was checked
            shutil.copytree(source, into, symlinks=True, ignore=(lambda folder, names: [name for name in names if hides(Path(folder, name))]) if hides else None)
    else:
        with beneath.safe(target) as into:
            shutil.copy2(source, into, follow_symlinks=False)


def remove_item(path: Path) -> None:
    with beneath.safe(path) as through:  # removed in the folder as it was checked, never through a link put there since
        _remove_item(through)


def _remove_item(path: Path) -> None:
    if path.is_dir() and not path.is_symlink() and not _junction(path):
        remove_tree(path)
    elif _junction(path):
        os.rmdir(path)
    else:
        path.unlink()


def _junction(path: Path | os.DirEntry) -> bool:
    return WINDOWS and (path.is_junction() if hasattr(path, "is_junction") else os.path.isjunction(path))


def remove_tree(path: Path) -> None:
    """A folder with all that is in it, and nothing that a link or a junction in it points to: those go as themselves, first."""
    with beneath.safe(path) as through:
        _remove_tree(through)


def _remove_tree(path: Path) -> None:
    if WINDOWS:
        folders = [path]
        while folders:
            with os.scandir(folders.pop()) as children:
                for child in children:
                    if _junction(child):
                        os.rmdir(child.path)  # takes away the junction, and leaves what it points to
                    elif child.is_dir(follow_symlinks=False):
                        folders.append(Path(child.path))
    shutil.rmtree(path)


class BothThere(OSError):
    """A move across disks made its copy, and could not remove all of the original: nothing is lost, and both are there."""

    def __init__(self, source: Path, target: Path):
        super().__init__(errno.EIO, "the copy is made, and the original could not be removed completely", str(source))
        self.source, self.target = source, target


def beside(target: Path) -> Path:
    """A hidden name next to where something will be. Only there it is sure to be on the same disk: a folder in a root can be another one."""
    return target.parent / f"{SAVE_PREFIX}{uuid.uuid4().hex}"


def move_item(source: Path, target: Path) -> None:
    """Move without replacing. Across disks: copy to a place beside the target, compare every byte, give it its name, and only then remove."""
    try:
        rename_noreplace(source, target)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        staging = beside(target)
        try:
            copy_item(source, staging)
            if not same_content(source, staging):
                raise OSError(errno.EIO, "the copy differs from the original", str(source)) from None
            rename_noreplace(staging, target)
        finally:
            if os.path.lexists(staging):
                remove_item(staging)
        sync_directory(target.parent)
        try:
            remove_item(source)
        except OSError as error:
            # The original may be half gone now: the whole, compared copy is then the only complete one, and stays.
            # Whoever moved it hears that both are there (BothThere), and gives the copy the rules of the original.
            raise BothThere(source, target) from error
    sync_directory(target.parent)
