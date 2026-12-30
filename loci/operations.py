"""Everything that changes user data: editing with versions, moving, the trash, and undo."""

from __future__ import annotations

import contextlib
import errno
import logging
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import uuid
from typing import Callable

from . import beneath
from .atomic import sync_directory
from .docx import new_docx, read_docx, write_docx
from .errors import AppError, Conflict
from .fs import TEXT_EXTENSIONS, Filesystem, file_hash, join, serialized, validate_name, validate_relative
from .markdown import document_to_markdown, markdown_to_document
from .model import empty_document
from .odt import new_odt, read_odt, write_odt
from .scopes import Scope
from .reading import LEVELS, Reading
from .store import OWNER, Store
from .system import WINDOWS, is_link, open_plain
from .text_documents import document_to_text, text_to_document
from .workspace import BothThere, FOLDER, ORIGIN, SAVE_PREFIX, beside, copy_item, move_item, remove_item, same_content


FORMATS = dict.fromkeys(TEXT_EXTENSIONS, "txt") | {".md": "markdown", ".markdown": "markdown", ".docx": "docx", ".odt": "odt"}
NEW_DOCUMENTS = {".txt", ".md", ".docx", ".odt"}

MAX_SELECTION = 5000  # as many as one ZIP holds; "choose everything" in a full photo folder has to fit


def _which(path: Path) -> list[int]:
    info = path.lstat()
    return [info.st_dev, info.st_ino]


def _chosen(path: Path) -> list[int]:
    """Which file was chosen, also when its name was given to a new file at once: a disk may hand the freed number
    to the next file (overlay and tmpfs do so at once), but not its ctime. On Windows ctime is not to be trusted here."""
    info = path.lstat()
    return [info.st_dev, info.st_ino, 0 if WINDOWS else info.st_ctime_ns]


def agreement(rows: list[dict]) -> str:
    """Which things these are, in one word: another number of things is another one, and so are other things of the same number."""
    return hashlib.sha256("\n".join(sorted(row["id"] for row in rows)).encode()).hexdigest()


def _in_trash(identifier: str) -> str:
    """Where the versions of something in the trash are kept. No request can name this place."""
    return f"{FOLDER}/trash/{identifier}"


class Operations:
    """The actions of one person (`user`) within what they can reach (`fs`)."""

    def __init__(self, fs: Filesystem, store: Store, user: str = OWNER, reading: Reading | None = None):
        self.fs = fs
        self.store = store
        self.user = user
        self.reading = reading
        # One lock for both layers: a save and a rename of the same file never interleave.
        self.lock = fs.lock

    def note(self, action: str, root_id: str, clean: str) -> None:
        if self.fs.root(root_id).traceless:  # nothing of it is remembered, also not that it was opened
            return
        self.store.activity(self.user, action, *self.fs.root(root_id).place(clean))

    def load_document(self, root_id: object, relative: object) -> dict:
        root, clean, path = self.fs.path(root_id, relative, allow_root=False)
        kind = FORMATS.get(path.suffix.lower())
        if not kind:
            raise AppError(415, "not_editable", "This kind of file has no editor.")
        content = self.fs.read_bytes(root.id, clean, self.fs.config.limits["document_bytes"])
        try:
            if kind == "txt":
                document, reason = text_to_document(content), None
            elif kind == "markdown":
                document, reason = markdown_to_document(content), None
            elif kind == "docx":
                document, reason = read_docx(content)
            else:
                document, reason = read_odt(content)
        except RecursionError:
            raise AppError(415, "too_deep", "This document is built in a way that cannot be opened here.") from None
        return {
            "root": root.id,
            "path": clean,
            "name": path.name,
            "format": kind,
            "document": document,
            "sha256": hashlib.sha256(content).hexdigest(),  # of what is given here, and not of what may be there a moment later
            "modified": path.stat().st_mtime,
            "writable": root.allows(clean) and reason is None,
            "read_only_reason": reason or (None if root.allows(clean) else "This storage place is read-only."),
        }

    def serialize(self, kind: str, document: dict, original: bytes | None = None) -> bytes:
        if kind == "txt":
            return document_to_text(document, original)
        if kind == "markdown":
            return document_to_markdown(document, original)
        if kind == "docx":
            return write_docx(original, document) if original is not None else new_docx(document)
        if kind == "odt":
            return write_odt(original, document) if original is not None else new_odt(document)
        raise AppError(400, "invalid_format", "This kind of document is not supported.")

    @serialized
    def create_document(self, root_id: object, parent: object, name: object) -> dict:
        clean_name = str(name)
        extension = PurePosixPath(clean_name).suffix.lower()
        if extension not in NEW_DOCUMENTS:
            raise AppError(400, "invalid_format", "Choose a file name that ends in .txt, .md, .docx or .odt.")
        content = self.serialize(FORMATS[extension], empty_document())
        metadata = self.fs.new_file(root_id, parent, name, content)
        self.note("create_document", metadata["root"], metadata["path"])
        return {**metadata, "undo": self._record("create", [{"root": metadata["root"], "new": metadata["path"]}])}

    @serialized
    def save_document(self, payload: dict) -> dict:
        root_id = payload.get("root")
        relative = payload.get("path")
        expected = payload.get("expected_hash")
        if not isinstance(expected, str) or len(expected) != 64:
            raise AppError(400, "missing_hash", "The version check is missing; nothing was saved.")
        root, clean, path = self.fs.path(root_id, relative, allow_root=False)
        self.fs.writable(root, clean)
        kind = FORMATS.get(path.suffix.lower())
        if not kind:
            raise AppError(415, "not_editable", "This kind of file has no editor.")
        original = self.fs.read_bytes(root.id, clean, self.fs.config.limits["document_bytes"])
        if file_hash(path) != expected:
            raise Conflict("The file was changed elsewhere. Your version did not overwrite it.", file_hash(path))
        if kind == "docx":
            _, reason = read_docx(original)
        elif kind == "odt":
            _, reason = read_odt(original)
        else:
            reason = None
        if reason:
            raise AppError(409, "complex_document", reason)
        content = self.serialize(kind, payload.get("document"), original)
        if len(content) > self.fs.config.limits["document_bytes"]:
            raise AppError(413, "too_large", "The edited document is too large.")
        self._keep_version(root, clean, path)
        new_hash = self._save(root, path, content, expected)
        self.note("save_document", root.id, clean)
        return {"sha256": new_hash, "modified": path.stat().st_mtime, "size": len(content)}

    @serialized
    def write_text(self, root_id: object, relative: object, text: object, expected: object) -> dict:
        """Plain text as it is given. Nothing is replaced without the hash of what was there, and that stays as a version."""
        if not isinstance(text, str) or "\x00" in text:
            raise AppError(400, "invalid_text", "No text was given.")
        content = text.encode("utf-8", "replace")
        if len(content) > self.fs.config.limits["document_bytes"]:
            raise AppError(413, "too_large", "This text is too large.")
        clean = validate_relative(relative, allow_root=False)
        parent, _, name = clean.rpartition("/")
        if PurePosixPath(name).suffix.lower() not in TEXT_EXTENSIONS:
            raise AppError(415, "not_editable", "Only a text file can be written this way.")
        if expected is None:
            made = self.fs.new_file(root_id, parent, name, content)
            self.note("create_document", made["root"], made["path"])
            undo = self._record("create", [{"root": made["root"], "new": made["path"]}])
            return {"path": made["path"], "sha256": hashlib.sha256(content).hexdigest(), "new": True, "undo": undo}
        root, clean, path = self.fs.path(root_id, clean, allow_root=False)
        self.fs.writable(root, clean)
        if not path.is_file():
            raise AppError(400, "not_file", "This is not a file.")
        if file_hash(path) != expected:
            raise Conflict("The file was changed elsewhere. Your version did not overwrite it.", file_hash(path))
        self._keep_version(root, clean, path)
        new_hash = self._save(root, path, content, expected)
        self.note("save_document", root.id, clean)
        return {"path": clean, "sha256": new_hash, "new": False, "undo": None}

    def _keep_version(self, root: Scope, clean: str, path: Path, ready: dict | None = None) -> None:
        """Put the current content in the version store before something replaces it. `ready`: a copy made before, without the
        lock; it is used when the file is still the one that was copied, and otherwise thrown away."""
        if ready is not None and ready.pop("same") != _identity(os.lstat(path)):
            Path(ready.pop("path")).unlink(missing_ok=True)
            ready = None
        made = ready or self._copy_out(path)
        made.pop("same", None)
        self.store.add_version(*root.place(clean), made["digest"], made["size"], made["name"])
        made.clear()  # it belongs to the store now

    def _copy_out(self, path: Path) -> dict:
        """The content of a file in the version store, streamed, with what it was when it was copied."""
        object_name, object_path = self.store.new_object()
        digest, size = hashlib.sha256(), 0
        try:
            with open_plain(path) as source, object_path.open("xb") as target:
                same = _identity(os.fstat(source.fileno()))
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                target.flush()
                os.fsync(target.fileno())
        except BaseException:
            object_path.unlink(missing_ok=True)
            raise
        return {"name": object_name, "path": str(object_path), "digest": digest.hexdigest(), "size": size, "same": same}

    @serialized
    def restore_version(self, root_id: object, relative: object, version_id: object, expected_hash: object) -> dict:
        root, clean, path = self.fs.path(root_id, relative, allow_root=False)
        self.fs.writable(root, clean)
        if not isinstance(version_id, str) or not isinstance(expected_hash, str):
            raise AppError(400, "invalid_version", "Choose a valid version.")
        version = self.store.version(*root.place(clean), version_id)
        if version["size"] > self.fs.config.limits["document_bytes"]:
            raise AppError(413, "too_large", "This version is too large to restore.")
        source = self.store.objects / version["object"]
        if source.stat().st_size != version["size"]:
            raise AppError(409, "corrupt_version", "The kept version is damaged; nothing was replaced.")
        content = source.read_bytes()
        if hashlib.sha256(content).hexdigest() != version["sha256"] or len(content) != version["size"]:
            raise AppError(409, "corrupt_version", "The kept version is damaged; nothing was replaced.")
        if file_hash(path) != expected_hash:
            raise Conflict("The file has changed in the meantime; nothing was restored.", file_hash(path))
        self._keep_version(root, clean, path)
        new_hash = self._save(root, path, content, expected_hash)
        self.note("restore_version", root.id, clean)
        return {"sha256": new_hash}

    # ---- files ---------------------------------------------------------------------------------------------------

    def upload(self, root_id: object, parent: object, name: object, source, length: int, on_conflict: object) -> dict:
        """Receive first, then give the file its name. `on_conflict`: fail, keep (both), or replace (keeps a version)."""
        if on_conflict not in {"fail", "keep", "replace"}:
            raise AppError(400, "invalid_choice", "Choose replacing, keeping both, or cancel.")
        clean_name = validate_name(name)
        root, _, _ = self.fs.folder(root_id, parent)
        received = self.fs.receive(root, source, length)
        ready = None
        try:
            if on_conflict == "replace":  # what was there becomes a version; a large file is copied without holding everyone else up
                with contextlib.suppress(AppError, OSError):
                    _, _, directory = self.fs.folder(root_id, parent)
                    if (directory / clean_name).is_file() and not (directory / clean_name).is_symlink():
                        ready = self._copy_out(directory / clean_name)
            with self.lock:
                root, clean_parent, directory = self.fs.folder(root_id, parent)
                target = directory / clean_name
                self.fs.can_be_called(root, join(clean_parent, clean_name))
                if on_conflict == "replace" and os.path.lexists(target):
                    self.fs.writable(root, join(clean_parent, clean_name))
                    return self._replace(root, join(clean_parent, clean_name), target, received, ready)
                target = self.fs.place(received, root, directory, clean_name, keep_both=on_conflict == "keep")
                clean = join(clean_parent, target.name)
                self.note("upload", root.id, clean)
                undo = self._record("upload", [{"root": root.id, "new": clean}])
                return {**self.fs.metadata(root, clean, target), "undo": undo}
        finally:
            received.unlink(missing_ok=True)
            if ready and "path" in ready:  # not used after all
                Path(ready["path"]).unlink(missing_ok=True)

    def _replace(self, root: Scope, clean: str, target: Path, received: Path, ready: dict | None = None) -> dict:
        """The old content becomes a version before the new file takes its place."""
        if target.is_symlink() or not target.is_file():
            raise Conflict("The destination is not an ordinary file.")
        self._keep_version(root, clean, target, ready)
        shutil.copymode(target, received)
        try:
            with beneath.safe(received) as given, beneath.safe(target) as there:
                os.replace(given, there)
        except OSError as error:
            if error.errno != errno.EXDEV:
                raise
            near = beside(target)  # this folder is on another disk than the root it is in
            try:
                copy_item(received, near)
                if not same_content(received, near):
                    raise OSError(errno.EIO, "the copy differs from the original", str(target)) from None
                with beneath.safe(near) as given, beneath.safe(target) as there:
                    os.replace(given, there)
            finally:
                near.unlink(missing_ok=True)
        sync_directory(target.parent)
        self.note("upload", root.id, clean)
        return {**self.fs.metadata(root, clean, target), "undo": None}

    @serialized
    def mkdir(self, root_id: object, parent: object, name: object) -> dict:
        metadata = self.fs.mkdir(root_id, parent, name)
        self.note("mkdir", metadata["root"], metadata["path"])
        return {**metadata, "undo": self._record("mkdir", [{"root": metadata["root"], "new": metadata["path"]}])}

    @serialized
    def rename(self, root_id: object, relative: object, name: object) -> dict:
        with self._begun():
            root, old, new = self.fs.rename(root_id, relative, name, lambda root, old, new: self.store.intend(root.place(old), root.place(new)))
        if old == new:
            return {"root": root.id, "path": new, "undo": None}
        self.store.relocate(*root.place(old), *root.place(new))
        self.note("rename", root.id, new)
        undo = self._record("rename", [{"root": root.id, "old": old, "new_root": root.id, "new": new}])
        return {"root": root.id, "path": new, "undo": undo}

    def transfer(self, items: object, root_id: object, destination: object, *, copy: bool, keep_both: bool) -> dict:
        """Move or copy a selection into one folder. Everything is checked before the first item changes."""
        selection = self.selection(items)
        seen, chosen = [_chosen(source) for _, _, source in selection], {source for _, _, source in selection}
        root, clean_parent, directory = self.fs.folder(root_id, destination)
        coming: set[str] = set()
        for source_root, clean, source in selection:
            if not keep_both and source.name.casefold() in coming:
                raise Conflict("‘{name}’ is chosen more than once. They cannot have the same name in one folder.", name=source.name)
            coming.add(source.name.casefold())
            if not chosen.isdisjoint(source.parents):
                raise AppError(409, "chosen_twice", "‘{name}’ lies in a folder that is chosen as well.", name=source.name)
            self.fs.keeps_exclusion(source_root, clean, moving=not copy)
            self.stays_closed(source_root, clean, source.is_dir(), root, clean_parent, copy=copy)
            if not copy:
                self.fs.writable(source_root, clean)
                self.fs.keeps_scopes(source_root, clean)
            if source.is_dir() and (source == directory or source in directory.parents):
                raise AppError(409, "inside_itself", "A folder cannot be put inside itself.")
            if not keep_both and os.path.lexists(directory / source.name) and source.parent != directory:
                raise Conflict("‘{name}’ already exists at the destination.", name=source.name)
        done, entries = [], []
        try:
            for (source_root, clean, source), which in zip(selection, seen):
                if source.parent == directory and not copy:
                    continue
                if copy:
                    if _chosen(source) != which:  # what is copied is what was chosen
                        raise Conflict("‘{name}’ is another file now than when you chose it; it stays where it is.", name=source.name)
                    target, identity = self._copy(root, directory, source, keep_both, lambda source_root=source_root, clean=clean, source=source: self.stays_closed(source_root, clean, source.is_dir(), root, clean_parent, copy=True))
                    new = join(clean_parent, target.name)
                else:
                    with self.lock:  # until what Loci remembers of it has gone along as well
                        self.fs.path(root.id, clean_parent)
                        self.fs.path(source_root.id, clean, allow_root=False)
                        if _chosen(source) != which:
                            raise Conflict("‘{name}’ is another file now than when you chose it; it stays where it is.", name=source.name)
                        target = self._move(source_root, clean, root, clean_parent, directory, source, keep_both)
                        new, identity = join(clean_parent, target.name), _which(target)
                        self.store.relocate(*source_root.place(clean), *root.place(new))
                self.note("copy" if copy else "move", root.id, new)
                # Which file it is, taken while nobody could put another in its place.
                done.append({"root": source_root.id, "old": clean, "new_root": root.id, "new": new, "is": identity} if not copy else {"root": root.id, "new": new, "is": identity})
                entries.append({"root": root.id, "path": new})
        except BaseException as error:
            # Also when a later item fails: what did happen can be undone, and the answer says how.
            if done:
                raise _with_undo(error, self._record("copy" if copy else "move", done)) from error
            raise
        return {"entries": entries, "undo": self._record("copy" if copy else "move", done) if done else None}

    def stays_closed(self, source_root: Scope, clean: str, is_dir: bool, root: Scope, parent: str, *, copy: bool) -> None:
        """What may not be read where it is, is not made readable by putting it somewhere else. A move takes the choices inside a
        folder along; a copy does not, so for a copy those count as well."""
        if self.reading is None or not source_root.storage.indexed:  # a place that is not indexed at all is about work, not about privacy
            return
        storage, full = source_root.place(clean)
        levels = [self.reading.level(storage, full if is_dir else full.rpartition("/")[0])]
        if is_dir and copy:
            levels += [choice.level for choice in self.reading.below(storage, full)]
        if LEVELS.index(self.reading.level(*root.place(parent))) > min(map(LEVELS.index, levels)):
            raise AppError(409, "closed", "This comes from a folder that is read less, or not at all. Change that choice first, or put it in a folder that is just as closed.")

    def _move(self, source_root: Scope, clean: str, root: Scope, parent: str, directory: Path, source: Path, keep_both: bool) -> Path:
        with self.lock:
            self.fs.keeps_scopes(source_root, clean)  # again, now that nothing can change in between
            self.fs.keeps_exclusion(source_root, clean)
            self.stays_closed(source_root, clean, source.is_dir(), root, parent, copy=False)
            with self._begun():
                return self.fs.place(source, root, directory, source.name, keep_both=keep_both, before=lambda target: self._before_move(source_root, clean, root, join(parent, target.name)))

    def _copy(self, root: Scope, directory: Path, source: Path, keep_both: bool, still: Callable[[], None] = lambda: None) -> tuple[Path, tuple]:
        """Copy to the workspace without the lock, so a large folder never blocks a save; then give it its name."""
        staged = self.fs.workspace(root).new_incoming()
        try:
            copy_item(source, staged, self.fs.hidden)
            with self.lock:
                still()  # a copy can take long: a folder may have been closed in the meantime
                # A copy beside its original is asked for on purpose: it always gets a number.
                target = self.fs.place(staged, root, directory, source.name, keep_both=keep_both or source.parent == directory)
                return target, _which(target)
        except (shutil.SpecialFileError, shutil.Error):
            raise AppError(409, "special_file", "This folder contains something that is not an ordinary file; nothing was copied.") from None
        finally:
            if os.path.lexists(staged):
                remove_item(staged)

    def _record(self, action: str, steps: list[dict]) -> str:
        """With which file it was: undoing is about that one, and not about whatever has its name by then."""
        for step in steps:
            if "is" in step:
                continue
            with contextlib.suppress(AppError, OSError):
                step["is"] = _which(self.fs.path(step.get("new_root", step["root"]), step["new"], allow_root=False)[2])
        return self.store.record(self.user, action, steps)

    def _same(self, step: dict, item: Path) -> None:
        if not step.get("is") or step["is"] != _which(item):  # not known which file it was: then nothing is done to it
            raise Conflict("‘{name}’ is another file now than the one this is about; nothing was undone.", name=item.name)

    def _save(self, root: Scope, path: Path, content: bytes, expected: str) -> str:
        """Saving puts a new file in the place of the old one. For who wants to undo a move of it, it is still the same."""
        before = _which(path)
        saved = self.fs.atomic_write(root, path, content, expected_hash=expected)
        self.store.follow(before, _which(path))
        return saved

    def selection(self, items: object) -> list[tuple[Scope, str, Path]]:
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_SELECTION:
            raise AppError(400, "invalid_selection", "Choose one to 5,000 items.")
        if not all(isinstance(item, dict) for item in items):
            raise AppError(400, "invalid_selection", "The selection is not valid.")
        return [self.fs.path(item.get("root"), item.get("path"), allow_root=False) for item in items]

    # ---- trash ---------------------------------------------------------------------------------------------------

    @serialized
    def trash(self, items: object) -> dict:
        """Move a selection to the trash of its own root."""
        selection = self.selection(items)
        chosen = {source for _, _, source in selection}
        for root, clean, source in selection:
            self.fs.writable(root, clean)
            self.fs.keeps_exclusion(root, clean)
            self.fs.keeps_scopes(root, clean)
            if not source.is_dir() and not source.is_file():
                raise AppError(409, "special_file", "Only ordinary files and folders go to the trash.")
            if not chosen.isdisjoint(source.parents):
                raise AppError(409, "chosen_twice", "‘{name}’ lies in a folder that is chosen as well.", name=source.name)
        identifiers = []
        def record():
            return self.store.record(self.user, "trash", [{"trash": identifier} for identifier in identifiers]) if identifiers else None

        try:
            for root, clean, source in selection:
                identifiers.append(self._trash_one(root, clean, source))
        except BaseException as error:
            undo = record()
            if undo:
                raise _with_undo(error, undo) from error
            raise
        return {"entries": identifiers, "undo": record()}

    def _trash_one(self, root: Scope, clean: str, source: Path) -> str:
        identifier = uuid.uuid4().hex
        is_dir = source.is_dir()
        size = 0 if is_dir else source.stat().st_size
        workspace = self.fs.workspace(root)
        place = workspace.new_trash(identifier, root.place(clean)[1])
        # Registered before the move: after a power cut, `recover` sees on disk which of the two happened.
        self.store.add_trash(identifier, *root.place(clean), is_dir, size, source.name)
        self.store.close_shares(*root.place(clean))  # first: a link that still works may never lead to the next file of this name
        try:
            move_item(source, place / source.name)
        except OSError:
            if source.name.casefold() != ORIGIN and os.path.lexists(place / source.name):
                # It reached the trash, and only a step after that failed: then the trash is where it is, and stays so.
                self.store.move_versions(*root.place(clean), _in_trash(identifier))
                if os.path.lexists(source):  # and what stayed behind keeps what was chosen about reading it
                    self.store.copy_reading(root.place(clean)[0], _in_trash(identifier), root.place(clean)[1])
                self._choices_moved()
                raise
            self.store.remove_trash(identifier)
            workspace.drop_trash(identifier)
            raise
        self.store.move_versions(*root.place(clean), _in_trash(identifier))
        self._choices_moved()
        self.note("trash", root.id, clean)
        return identifier

    def trashed(self) -> list[dict]:
        """What is in the trash of the places this person can reach, whoever put it there."""
        rows = []
        for row in self.store.trash(limit=-1):
            try:
                root, clean = self.fs.find(row["root"], row["original_path"])
            except AppError:
                continue
            if root.hides(clean):
                continue
            rows.append({**row, "root": root.id, "original_path": clean})
        return rows

    def _trashed(self, trash_id: object) -> tuple[sqlite3.Row, Scope, str]:
        row = self.store.trash_entry(trash_id)
        root, clean = self.fs.find(row["root"], row["original_path"])
        if root.hides(clean):
            raise AppError(404, "not_found", "The file or folder was not found.")
        return row, root, validate_relative(clean, allow_root=False)

    @serialized
    def restore_trash(self, trash_id: object) -> dict:
        row, root, clean = self._trashed(trash_id)
        self.fs.writable(root, clean)
        self.fs.path(root.id, "")
        workspace = self.fs.workspace(root)
        item = workspace.trashed(row["id"], row["name"])
        if not os.path.lexists(item):
            raise AppError(409, "missing_object", "What was in the trash is missing on the disk; nothing was changed.")
        target = self._restorable_target(root, clean)
        if os.path.lexists(target):  # before anything is noted: what lies there now keeps its own choice about being read
            raise Conflict("There is already something in the original place.")
        try:
            # What was chosen about reading it is at its place before it is: a copy across disks is visible while it is made.
            self.store.copy_reading(row["root"], _in_trash(row["id"]), root.place(clean)[1])
            self._choices_moved()
            move_item(item, target)
        except BothThere:
            # Put back whole, and the copy in the trash not removed completely: what was chosen about reading it goes along now.
            self.store.copy_reading(row["root"], _in_trash(row["id"]), root.place(clean)[1])
            self._choices_moved()
            raise AppError(409, "both_there", "The copy is made, but the original could not be removed completely. Both are there now; nothing is lost.") from None
        except FileExistsError:
            raise Conflict("There is already something in the original place.") from None
        self.store.move_versions(row["root"], _in_trash(row["id"]), root.place(clean)[1])
        self._choices_moved()
        self.store.remove_trash(row["id"])
        workspace.drop_trash(row["id"])
        self.note("restore", root.id, clean)
        return {"root": root.id, "path": clean}

    def _restorable_target(self, root: Scope, clean: str) -> Path:
        """The original place, with the folders towards it made again when they are gone."""
        current = root.path
        parts = PurePosixPath(clean).parts
        for part in parts[:-1]:
            current = current / part
            if is_link(current):
                raise AppError(409, "symlink", "The way back contains a symbolic link.")
            if not current.exists():
                with beneath.safe(current) as made:
                    made.mkdir()
                self._choices_back(root, current.relative_to(root.path).as_posix())
            elif not current.is_dir():
                raise Conflict("Where the original folder was, there is now a file.")
        return current / parts[-1]

    @serialized
    def delete_trash(self, trash_id: object) -> None:
        """Remove one trash item for good, with the versions Loci kept of it."""
        row, root, clean = self._trashed(trash_id)
        self.fs.writable(root, clean)
        workspace = self.fs.workspace(root)
        if not (workspace.trash / row["id"]).is_dir():
            raise AppError(409, "missing_object", "What was in the trash is missing; its entry stays, so it can be looked into.")
        # First what Loci knows, then the disk: a power cut in between leaves a folder without a row, which harms nothing,
        # and never a row without its folder, which would look like something that was put back.
        self.store.remove_trash(row["id"])
        self.store.forget(row["root"], _in_trash(row["id"]))
        self._choices_moved()
        if not os.path.lexists(root.path / clean):
            self.store.forget(*root.place(clean))
        workspace.drop_trash(row["id"])
        self.note("delete_trash", root.id, clean)

    def erasable(self) -> list[dict]:
        return [row for row in self.trashed() if self.fs.root(row["root"]).allows(row["original_path"])]

    def empty_trash(self, agreed: object = None) -> int:
        """Remove everything in the trash of every writable root. Returns how many items went. `agreed`: what the person said yes
        to (`agreement`); when it holds something else by now, nothing goes and the question has to be asked again."""
        rows = self.erasable()
        if agreed is not None and agreed != agreement(rows):
            raise AppError(409, "trash_changed", "The trash changed while you were asked. Nothing was erased; look again.")
        for row in rows:
            self.delete_trash(row["id"])
        return len(rows)

    # ---- undo and recovery ---------------------------------------------------------------------------------------

    @serialized
    def undo(self, identifier: object) -> dict:
        """Take back one recorded action. Nothing is overwritten: a place that is taken again stops the undo."""
        record = self.store.undoable(self.user, identifier)
        steps = record["steps"]
        for index in reversed(range(len(steps))):
            step = steps[index]
            if "trash" in step:
                self.restore_trash(step["trash"])
            elif "old" in step:
                new_root, _, item = self.fs.path(step["new_root"], step["new"], allow_root=False)
                self._same(step, item)
                old_root = self.fs.root(step["root"])
                self.fs.writable(new_root, step["new"])
                self.fs.writable(old_root, step["old"])
                self.fs.keeps_scopes(new_root, step["new"])
                self.fs.keeps_exclusion(new_root, step["new"])  # the rules may have changed since
                self.stays_closed(new_root, step["new"], item.is_dir(), old_root, _parent(step["old"]), copy=False)
                self.fs.path(old_root.id, "")
                target = self._restorable_target(old_root, step["old"])
                self.fs.can_be_called(old_root, step["old"])
                self.store.intend(new_root.place(step["new"]), old_root.place(step["old"]))
                try:
                    with self._begun():
                        move_item(item, target)
                except FileExistsError:
                    raise Conflict("There is something else in the old place now; nothing was overwritten.") from None
                self.store.relocate(*new_root.place(step["new"]), *old_root.place(step["old"]))
            else:
                root, clean, item = self.fs.path(step["root"], step["new"], allow_root=False)
                self._same(step, item)
                self.fs.writable(root, clean)
                self.fs.keeps_scopes(root, clean)
                self.fs.keeps_exclusion(root, clean)  # the rules may have changed since it was made
                self._trash_one(root, clean, item)
            # Step by step, so an undo that stops halfway can be repeated for the rest.
            self.store.undo_progress(record["id"], steps[:index])
        return {"action": record["action"], "count": len(steps)}

    def recover(self) -> None:
        """After a restart: finish what was begun, drop trash rows whose move never happened, and unfinished uploads older than a day."""
        self._finish_move(starting=True)
        for root in self.fs.roots.values():
            if root.writable:
                try:
                    self.fs.workspace(root).sweep()
                except (PermissionError, NotADirectoryError) as error:  # someone else's .loci: left as it is, and told
                    logging.error("A workspace is not Loci's own and is not swept (%s)", type(error).__name__)
        for row in reversed(self.store.trash(limit=-1)):  # the oldest first
            root = self.fs.roots.get(row["root"])
            if root and os.path.lexists(self.fs.workspace(root).trashed(row["id"], row["name"])):
                # It is in the trash, and perhaps the power went before its versions were there too.
                self.store.move_versions(row["root"], row["original_path"], _in_trash(row["id"]), before=row["deleted"])
                if not os.path.lexists(root.path / row["original_path"]):  # and its choices about reading, unless something new has its name
                    self.store.move_reading(row["root"], row["original_path"], _in_trash(row["id"]))
                    self._choices_moved()
                continue
            if root and not os.path.lexists(self.fs.workspace(root).trashed(row["id"], row["name"])) \
                    and os.path.lexists(root.path / row["original_path"]):
                # Never thrown away, or put back already; in the second case its versions may still be on their way.
                self.store.move_versions(row["root"], _in_trash(row["id"]), row["original_path"])
                self.store.remove_trash(row["id"])
                self.fs.workspace(root).drop_trash(row["id"])

    @contextlib.contextmanager
    def _begun(self):
        """What did not happen after all is not finished after a restart either."""
        try:
            yield
        except BothThere as both:
            # Copied whole, and the original not removed completely: nothing is lost. The copy gets the rules of the
            # original (what was closed stays closed), and the person hears what happened.
            with contextlib.suppress(Exception):
                begun = self.store.system("moving")
                if begun:
                    (old_root, old), (new_root, new) = begun
                    self.store.copy_reading(old_root, old, new, new_root)
                    self._choices_moved()
                self.store.intend(None, None)
            raise AppError(409, "both_there", "The copy is made, but the original could not be removed completely. Both are there now; nothing is lost.") from both
        except Exception:
            # Did it happen on the disk after all, and only a step after that failed? Then what Loci knows goes along now.
            with contextlib.suppress(Exception):
                self._finish_move()
            raise

    def _before_move(self, source_root: Scope, clean: str, root: Scope, new: str) -> None:
        """Written down before anything is on the disk: where it goes (after a power cut the move is finished), and what was chosen
        about reading it, already at the new place: a copy across disks is visible before the original is gone."""
        self.store.intend(source_root.place(clean), root.place(new))
        self.store.copy_reading(*source_root.place(clean), root.place(new)[1], root.place(new)[0])
        self._choices_moved()

    def _choices_back(self, root: Scope, clean: str) -> None:
        """A folder made again on the way back gets what was chosen about reading it, from the trash where that folder lies."""
        storage, full = root.place(clean)
        for row in self.store.rows("SELECT id FROM trash WHERE root=? AND original_path=?", (storage, full)):
            self.store.copy_reading(storage, _in_trash(row["id"]), full)
        self._choices_moved()

    def _choices_moved(self) -> None:
        """What was chosen about reading a folder goes along into the trash and out of it, and goes when it is gone for good."""
        if self.reading is not None:
            self.reading.reload()

    def _finish_move(self, *, starting: bool = False) -> None:
        """The disk was done and the database was not: then what Loci knows of the file goes after it now. `starting`: also
        clear away half copies; while Loci runs, one could belong to another move that is still busy."""
        begun = self.store.system("moving")
        if not begun:
            return
        (old_root, old), (new_root, new) = begun
        roots = self.fs.config.roots  # the places of the storage: that is what the marker names, whoever does the move
        if old_root in roots and new_root in roots and os.path.lexists(roots[new_root].path / new) and not os.path.lexists(roots[old_root].path / old):
            self.store.relocate(old_root, old, new_root, new)
        if starting and new_root in roots and roots[new_root].writable:  # and half a copy that lies beside where it was going
            with contextlib.suppress(OSError):
                for half in list((roots[new_root].path / new).parent.iterdir()):
                    if half.name.startswith(SAVE_PREFIX):
                        remove_item(half)
        self.store.intend(None, None)


def _identity(status: os.stat_result) -> tuple:
    """Whether a file is still the same one, without reading it again."""
    # On Windows a file that is open gives another ctime to fstat than to lstat; there the other four say it already.
    return status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, 0 if WINDOWS else status.st_ctime_ns


def _parent(clean: str) -> str:
    """The folder something lies in; '' at the top. A name may begin or end with a dot."""
    parent = PurePosixPath(clean).parent.as_posix()
    return "" if parent == "." else parent


def _with_undo(error: BaseException, undo: str) -> BaseException:
    """The error of a selection that stopped halfway, with the way to take back the half that happened."""
    if not isinstance(error, Exception):
        return error  # stopping, not failing
    if not isinstance(error, AppError):
        error = AppError(500, "internal", "Something unexpected went wrong. Nothing was overwritten.")
    error.more = {"undo": undo}
    return error
