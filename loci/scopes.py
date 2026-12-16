"""What one person can reach: a storage root, or a folder in it, seen as if it were a whole storage place."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .config import Root


@dataclass(frozen=True, kw_only=True)
class Scope(Root):
    """A root of its own. Outside it nothing exists; only `place` knows where it lies in the storage."""
    storage: Root
    folder: str = ""
    hidden: Callable[[str], bool] | None = None  # for an agent: what may not be read does not exist at all

    def place(self, clean: str) -> tuple[str, str]:
        """Where something is in the storage. Everything Loci remembers about files is kept under this address."""
        return self.storage.id, "/".join(part for part in (self.folder, clean) if part)

    def mirrored(self, clean: str) -> bool:
        return any(clean == item or clean.startswith(f"{item}/") for item in self.mirror)

    def hides(self, clean: str) -> bool:
        return bool(clean) and (self.hidden is not None and self.hidden(clean) or bool(self.storage.secret) and self.storage.keeps_secret(self.place(clean)[1]))

    def allows(self, clean: str) -> bool:
        """Whether something may change here."""
        return self.writable and not self.mirrored(clean)

    def inside(self, full: str) -> str | None:
        """The path within this scope, or None for what lies outside it. The folder of the scope itself is ''."""
        if not self.folder or full == self.folder:
            return full if not self.folder else ""
        return full[len(self.folder) + 1:] if full.startswith(f"{self.folder}/") else None


def whole(root: Root) -> Scope:
    return Scope(id=root.id, label=root.label, path=root.path, writable=root.writable, index_content=root.index_content, exclude=root.exclude, mirror=root.mirror, collections=root.collections, secret=root.secret, indexed=root.indexed, traceless=root.traceless, storage=root)


def part(root: Root, folder: str, *, identifier: str, label: str, writable: bool) -> Scope:
    """A scope never gives more than its root: read-only stays read-only, and what is not indexed stays so."""
    below = f"{folder}/" if folder else ""

    def within(items: frozenset[str]) -> bool:
        return any(folder == item or folder.startswith(f"{item}/") for item in items)

    def inner(items: frozenset[str]) -> frozenset[str]:
        return frozenset(item[len(below):] for item in items if item.startswith(below))

    return Scope(
        id=identifier, label=label, path=root.path / folder, writable=root.writable and writable and not within(root.mirror), index_content=root.index_content and not within(root.exclude),
        exclude=inner(root.exclude), mirror=inner(root.mirror), secret=root.secret, indexed=root.indexed, traceless=root.traceless, storage=root, folder=folder,
        collections=tuple((name, place[len(below):]) for name, place in root.collections if place.startswith(below)))
