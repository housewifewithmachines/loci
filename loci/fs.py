"""Bounded filesystem access beneath explicitly configured roots."""

from __future__ import annotations

import copy
import hashlib
import contextlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import threading
from typing import BinaryIO, Callable, Iterable

from . import beneath
from .atomic import numbered, rename_noreplace, sync_directory
from .config import Config, plainly
from .errors import AppError, Conflict
from .scopes import Scope, whole
from .system import is_link, open_plain, read_plain, same_place, strange_name
from .workspace import FOLDER, ORIGIN, SAVE_PREFIX, Workspace, move_item
from .traceless import check, present


NATURAL = re.compile(r"(\d+)")
TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".csv", ".json", ".yaml", ".yml", ".toml", ".ini", ".xml", ".log", ".py", ".js", ".css", ".html", ".sh", ".tsv", ".sql"}
DOCUMENT_EXTENSIONS = TEXT_EXTENSIONS | {".docx", ".odt"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif"}
AUDIO_EXTENSIONS = {".mp3", ".ogg", ".wav", ".flac", ".m4a"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mkv", ".mov"}


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open_plain(path) as handle:  # not a link, and not a pipe that would hold every change of everyone
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def natural_key(value: str) -> tuple:
    return tuple(int(part) if part.isdigit() else part.casefold() for part in NATURAL.split(value))


def validate_name(name: object) -> str:
    if not isinstance(name, str) or not name or len(name.encode("utf-8", "surrogateescape")) > 255:
        raise AppError(400, "invalid_name", "The name is empty or too long.")
    if internal(name):
        raise AppError(400, "invalid_name", "Loci uses this name itself.")
    if name in {".", ".."} or "/" in name or "\x00" in name or "\\" in name:
        raise AppError(400, "invalid_name", "This name contains a character that is not allowed.")
    if strange_name(name):
        raise AppError(400, "invalid_name", "Windows cannot use this name.")
    if name != name.strip() or any(ord(char) < 32 for char in name):
        raise AppError(400, "invalid_name", "The name may not begin or end with a space or contain control characters.")
    return name


def validate_relative(path: object, *, allow_root: bool = True) -> str:
    if not isinstance(path, str) or len(path.encode("utf-8", "surrogateescape")) > 4096 or "\x00" in path:
        raise AppError(400, "invalid_path", "The path is not valid.")
    if path == "" and allow_root:
        return ""
    pure = PurePosixPath(path)
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        raise AppError(400, "invalid_path", "The path may not leave the chosen folder.")
    for part in pure.parts:
        validate_name(part)
    normalized = pure.as_posix()
    if normalized == ".":
        if allow_root:
            return ""
        raise AppError(400, "invalid_path", "Choose a file or folder.")
    return normalized


def join(parent: str, name: str) -> str:
    return f"{parent}/{name}" if parent else name


def internal(name: str) -> bool:
    """Names Loci uses for itself; they are never listed, opened, indexed or zipped."""
    name = name.casefold()  # on a disk that does not tell capitals apart, `.LOCI` is the same folder
    return name in {FOLDER, ORIGIN} or name.startswith(SAVE_PREFIX)


def serialized(function):
    """Serialize mutations within this process; expected hashes guard other writers."""
    def wrapped(self, *args, **kwargs):
        with self.lock:
            return function(self, *args, **kwargs)
    return wrapped


class Filesystem:
    """Every path of every request passes `path`. What someone may reach is decided by `roots`, and nowhere else."""

    def __init__(self, config: Config, claimed: Callable[[], Iterable[tuple[str, str]]] = tuple):
        self.config = config
        self.claimed = claimed
        self.roots = {root.id: whole(root) for root in config.roots.values()}
        self.lock = threading.RLock()
        self.workspaces = {root.id: Workspace(root.path) for root in config.roots.values()}
        beneath.anchor(root.path for root in config.roots.values())  # every change inside goes through a folder opened from here

    def seen_by(self, scopes: Iterable[Scope]) -> Filesystem:
        """The same files, the same lock, and only these places."""
        narrowed = copy.copy(self)
        narrowed.roots = {scope.id: scope for scope in scopes}
        return narrowed

    def workspace(self, root: Scope) -> Workspace:
        return self.workspaces[root.storage.id]

    def root(self, root_id: object) -> Scope:
        if not isinstance(root_id, str) or root_id not in self.roots:
            raise AppError(404, "unknown_root", "This storage place does not exist.")
        scope = self.roots[root_id]
        if scope.traceless:
            if not present(scope.storage):
                raise AppError(404, "unknown_root", "This storage place does not exist.")
            check(scope)
        return scope

    def find(self, storage_id: str, full: str) -> tuple[Scope, str]:
        """The way back: something Loci remembers, as this person sees it. Where scopes overlap, the closest one."""
        found = [(scope, clean) for scope in self.roots.values() if scope.storage.id == storage_id and (clean := scope.inside(full))]
        if not found:
            raise AppError(404, "not_found", "The file or folder was not found.")
        return max(found, key=lambda item: len(item[0].folder))

    def path(self, root_id: object, relative: object, *, must_exist: bool = True, allow_root: bool = True) -> tuple[Scope, str, Path]:
        root = self.root(root_id)
        clean = validate_relative(relative, allow_root=allow_root)
        if root.hides(clean):
            raise AppError(404, "not_found", "The file or folder was not found.")
        # The way to a scope is checked as well: someone may have put a link there since.
        current = root.storage.path
        parts = PurePosixPath(root.place(clean)[1]).parts
        for index, part in enumerate(parts):
            current = current / part
            try:
                info = current.lstat()
            except FileNotFoundError:
                if must_exist or index != len(parts) - 1:
                    raise AppError(404, "not_found", "The file or folder was not found.") from None
                break
            if is_link(current, info):
                raise AppError(409, "symlink", "Symbolic links are not opened, for safety.")
            if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
                raise AppError(404, "not_found", "The folder above it was not found.")
        if not same_place(root.storage.path, parts):
            raise AppError(404, "not_found", "The file or folder was not found.")
        return root, clean, current

    def hidden(self, full: Path) -> bool:
        """The same question for a path on disk, for who walks through a folder."""
        return any(root.hides(full.relative_to(root.path).as_posix()) for root in self.roots.values() if root.path in full.parents)

    def writable(self, root: Scope, clean: str) -> None:
        if not root.writable:
            raise AppError(403, "read_only", "This storage place is read-only.")
        if root.mirrored(clean):
            raise AppError(403, "mirror", "Another program keeps this folder. You can look and copy here, not change.")

    def keeps_exclusion(self, root: Scope, clean: str, *, moving: bool = True) -> None:
        """An exclusion names a path. Moving or copying that folder would quietly bring it into the index."""
        storage, full = root.place(clean)
        if any(secret.startswith(f"{plainly(full)}/") for secret in root.storage.secret) or moving and self._holds_secret(root, full):  # a copy leaves it behind by itself
            raise AppError(409, "excluded", "This folder contains something that has to stay in its place.")
        if any(excluded == clean or excluded.startswith(f"{clean}/") for excluded in root.exclude):
            raise AppError(409, "excluded", "This folder is (or contains) one that is kept out of search. Change that setting first.")

    @staticmethod
    def _holds_secret(root: Scope, full: str) -> bool:
        """A rule for a name wherever it lies (`**/Name`): whether a folder has one like that somewhere inside."""
        names = {secret[3:] for secret in root.storage.secret if secret.startswith("**/")}
        start = root.storage.path / full
        if not names or not start.is_dir() or start.is_symlink():
            return False
        folders = [start]
        while folders:
            with contextlib.suppress(OSError), os.scandir(folders.pop()) as children:
                for child in children:
                    if plainly(child.name) in names:
                        return True
                    if child.is_dir(follow_symlinks=False):
                        folders.append(Path(child.path))
        return False

    def keeps_scopes(self, root: Scope, clean: str) -> None:
        """Neither does a folder go along that another program keeps. And the folder of someone's scope stays where it is, or another folder could take that name and become theirs."""
        if any(item.startswith(f"{clean}/") for item in root.mirror):
            raise AppError(409, "mirror", "This folder contains one that another program keeps. It has to stay in its place.")
        storage, full = root.place(clean)
        if any(place == storage and (folder == full or folder.startswith(f"{full}/")) for place, folder in self.claimed()):
            raise AppError(409, "in_use", "This folder is (or contains) someone’s place. Change that person first.")
        here = Path(os.path.realpath(root.storage.path / full))
        if any(other is not root.storage and (here == other.path or here in other.path.parents) for other in self.config.roots.values()):
            raise AppError(409, "in_use", "This folder is (or contains) a storage place of its own.")

    def metadata(self, root: Scope, relative: str, path: Path) -> dict:
        try:
            info = path.lstat()
        except FileNotFoundError:
            raise AppError(404, "not_found", "The file or folder was not found.") from None
        if is_link(path, info):
            kind = "link"
        elif stat.S_ISDIR(info.st_mode):
            kind = "folder"
        elif stat.S_ISREG(info.st_mode):
            kind = "file"
        else:
            kind = "other"
        suffix = path.suffix.lower()
        return {
            "root": root.id,
            "path": relative,
            "name": path.name if relative else root.label,
            "kind": kind,
            "extension": suffix,
            "size": info.st_size if kind == "file" else None,
            "modified": info.st_mtime,
            "hidden": path.name.startswith("."),
            "editable": kind == "file" and suffix in DOCUMENT_EXTENSIONS,
            "preview": self.preview_kind(suffix, kind),
            "readable": kind in {"file", "folder"},
            "writable": root.allows(relative),
        }

    @staticmethod
    def preview_kind(extension: str, kind: str) -> str | None:
        if kind != "file":
            return None
        if extension in IMAGE_EXTENSIONS:
            return "image"
        if extension in AUDIO_EXTENSIONS:
            return "audio"
        if extension in VIDEO_EXTENSIONS:
            return "video"
        if extension == ".pdf":
            return "pdf"
        if extension in TEXT_EXTENSIONS or extension == ".jsonl":
            return "text"
        return None

    def list(self, root_id: object, relative: object, *, show_hidden: bool = False, sort: str = "name", direction: str = "asc", offset: int = 0, limit: int = 200) -> dict:
        root, clean, directory = self.path(root_id, relative)
        if not directory.is_dir():
            raise AppError(400, "not_folder", "This is not a folder.")
        names = []
        try:
            with os.scandir(directory) as children:
                for child in children:
                    if internal(child.name) or root.hides(join(clean, child.name)) or (not show_hidden and child.name.startswith(".")):
                        continue
                    try:
                        names.append((not child.is_dir(follow_symlinks=False), natural_key(child.name), child.name, child.path))
                    except OSError:
                        continue
        except PermissionError:
            raise AppError(403, "permission", "This folder cannot be read.") from None
        if sort == "name" and direction in {"asc", "desc"}:
            # The order is known from the names alone: only what is shown is looked at, however full the folder is.
            names.sort(key=lambda item: item[1], reverse=direction == "desc")
            names.sort(key=lambda item: item[0])
            total, names = len(names), names[offset:offset + limit]
        entries = []
        for _, _, name, full in names:
            try:
                entries.append(self.metadata(root, join(clean, name), Path(full)))
            except AppError:
                continue  # removed by someone else while this folder was being read
        order = {
            "name": lambda item: (natural_key(item["name"]),),
            "modified": lambda item: (item["modified"], natural_key(item["name"])),
            "size": lambda item: (item["size"] or 0, natural_key(item["name"])),
        }.get(sort)
        if order is None or direction not in {"asc", "desc"}:
            raise AppError(400, "invalid_order", "This order does not exist.")
        # The second sort is stable: folders first, and within each group the chosen order.
        entries.sort(key=order, reverse=direction == "desc")
        entries.sort(key=lambda item: item["kind"] != "folder")
        breadcrumbs = [{"name": root.label, "path": ""}]
        cursor = []
        for part in PurePosixPath(clean).parts if clean else ():
            cursor.append(part)
            breadcrumbs.append({"name": part, "path": "/".join(cursor)})
        if sort != "name":
            total, entries = len(entries), entries[offset:offset + limit]
        return {"root": {"id": root.id, "label": root.label, "writable": root.allows(clean), "mirror": root.writable and root.mirrored(clean)}, "path": clean, "breadcrumbs": breadcrumbs, "entries": entries, "total": total, "offset": offset, "limit": limit, "has_more": offset + len(entries) < total}

    def folders(self, root_id: object, relative: object, *, show_hidden: bool = False) -> dict:
        root, clean, directory = self.path(root_id, relative)
        try:
            with os.scandir(directory) as children:
                names = [child.name for child in children if not internal(child.name) and not root.hides(join(clean, child.name))
                         and (show_hidden or not child.name.startswith(".")) and child.is_dir(follow_symlinks=False) and not child.is_junction()]
        except NotADirectoryError:
            raise AppError(400, "not_folder", "This is not a folder.") from None
        except PermissionError:
            raise AppError(403, "permission", "This folder cannot be read.") from None
        return {"root": root.id, "path": clean, "writable": root.allows(clean), "folders": sorted(names, key=natural_key)}

    @serialized
    def mkdir(self, root_id: object, parent: object, name: object) -> dict:
        root, clean, directory = self.folder(root_id, parent)
        child_name = validate_name(name)
        self.can_be_called(root, join(clean, child_name))
        target = directory / child_name
        try:
            with beneath.safe(target) as made:
                made.mkdir()
        except FileExistsError:
            raise Conflict("There is already something with this name.") from None
        return self.metadata(root, join(clean, child_name), target)

    @serialized
    def new_file(self, root_id: object, parent: object, name: object, content: bytes = b"") -> dict:
        root, clean, directory = self.folder(root_id, parent)
        child_name = validate_name(name)
        self.can_be_called(root, join(clean, child_name))
        target = directory / child_name
        try:
            with beneath.safe(target) as made:
                handle = made.open("xb")
        except FileExistsError:
            raise Conflict("There is already something with this name.") from None
        try:
            with handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            with beneath.safe(target) as made:
                made.unlink(missing_ok=True)  # made by this call, and not finished: no half file under that name
            raise
        return self.metadata(root, join(clean, child_name), target)

    def folder(self, root_id: object, relative: object) -> tuple[Scope, str, Path]:
        """A folder in which something new may be placed."""
        root, clean, directory = self.path(root_id, relative)
        self.writable(root, clean)
        if not directory.is_dir():
            raise AppError(409, "not_folder", "The destination is not a folder.")
        return root, clean, directory

    def receive(self, root: Scope, source: BinaryIO, length: int) -> Path:
        """Stream an upload to the workspace. Holds no lock: a slow phone never blocks anyone else."""
        if length < 0 or length > self.config.limits["upload_bytes"]:
            raise AppError(413, "too_large", "The file is larger than the upload limit.")
        temporary = self.workspace(root).new_incoming()
        remaining = length
        try:
            with beneath.safe(temporary) as made, made.open("xb") as handle:
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise AppError(400, "short_upload", "The upload was not complete; nothing was replaced.")
                    handle.write(chunk)
                    remaining -= len(chunk)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            with beneath.safe(temporary) as made:
                made.unlink(missing_ok=True)
            raise
        return temporary

    def place(self, item: Path, root: Scope, directory: Path, name: str, *, keep_both: bool = False, before: Callable[[Path], None] = lambda _target: None) -> Path:
        """Give a finished item its name. An existing name is a conflict, or gets a number with `keep_both`. `before` hears the name that will be tried."""
        for number in range(1, 1000):
            target = directory / (name if number == 1 else numbered(name, number))
            self.can_be_called(root, target.relative_to(root.path).as_posix())
            before(target)
            try:
                move_item(item, target)
                return target
            except FileExistsError:
                if not keep_both:
                    raise Conflict("‘{name}’ already exists at the destination.", name=name) from None
        raise Conflict("There are too many files with this name.")

    @staticmethod
    def can_be_called(root: Scope, clean: str) -> None:
        """Something new may not get a name that is there to be hidden: nobody would see it again, or that it took the place of another."""
        if root.hides(clean):
            # The same answer as for a name that is taken: otherwise asking would tell which names are hidden.
            raise Conflict("There is already something with this name.")

    def read_bytes(self, root_id: object, relative: object, maximum: int) -> bytes:
        _, _, path = self.path(root_id, relative, allow_root=False)
        if not path.is_file():
            raise AppError(400, "not_file", "This is not a file.")
        if path.stat().st_size > maximum:
            raise AppError(413, "too_large", "The file is too large to open here.")
        try:
            return read_plain(path)
        except OSError:
            raise AppError(409, "changed", "This file changed while it was opened. Try again.") from None

    @serialized
    def atomic_write(self, root: Scope, path: Path, content: bytes, *, expected_hash: str) -> str:
        """Replace the content of an existing file when nobody changed it since `expected_hash`."""
        self.writable(root, path.relative_to(root.path).as_posix())
        if not path.is_file():
            raise AppError(400, "not_file", "This is not an ordinary file.")
        actual = file_hash(path)
        if actual != expected_hash:
            raise Conflict("The file was changed elsewhere. Your version did not overwrite it.", actual)
        with beneath.safe(path) as through:  # the temporary file and the replace in the folder as it was checked
            descriptor, temporary_name = tempfile.mkstemp(prefix=SAVE_PREFIX, dir=through.parent)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                shutil.copymode(through, temporary_name)
                os.replace(temporary_name, through)
                sync_directory(through.parent)
            finally:
                Path(temporary_name).unlink(missing_ok=True)
        return file_hash(path)

    @serialized
    def rename(self, root_id: object, relative: object, new_name: object, before: Callable[[Scope, str, str], None] = lambda *_: None) -> tuple[Scope, str, str]:
        """Returns the root with the old and the new path."""
        root, clean, source = self.path(root_id, relative, allow_root=False)
        self.writable(root, clean)
        name = validate_name(new_name)
        if name == source.name:
            return root, clean, clean
        self.keeps_exclusion(root, clean)
        self.keeps_scopes(root, clean)
        new = str(PurePosixPath(clean).with_name(name))
        self.can_be_called(root, new)
        before(root, clean, new)
        try:
            rename_noreplace(source, source.with_name(name))
        except FileExistsError:
            raise Conflict("There is already something with this name.") from None
        sync_directory(source.parent)
        return root, clean, new
