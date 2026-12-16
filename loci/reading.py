"""What Loci may read, chosen by the owner, folder by folder.

There are three levels: `all` (names, text and pictures, also by a model when there is one), `names`, and `none` (the index
does not know it exists; one finds it by walking there). A choice holds for everything below it, until another choice is
made deeper down: so one switches on a whole tree and takes one branch out, or the other way around.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import threading

from .config import Config
from .errors import AppError
from .store import Store
from .system import walk


NONE, NAMES, ALL = LEVELS = ("none", "names", "all")
# Folders people give such a name often hold what they would rather keep to themselves. They are only pointed out.
# User-language data, kept on purpose: the same words in several languages (English, Dutch, German, Spanish).
TELLING = ("private", "privé", "prive", "privat", "privado", "personal", "persoonlijk", "secret", "geheim", "vault", "kluis", "passwords", "wachtwoorden", "passwörter", "keys", "sleutels",
           "medical", "medisch", "health", "gezondheid", "therapy", "therapie", "diary", "dagboek", "tagebuch", "journal", "testament", "last will", "nabestaanden", "divorce", "scheiding")


@dataclass(frozen=True)
class Choice:
    root: str
    path: str
    level: str


class Reading:
    def __init__(self, config: Config, store: Store):
        self.config, self.store = config, store
        self.lock = threading.Lock()
        self.reload()
        store.on_relocate = self.reload  # a choice goes along with the folder it was made for

    def reload(self) -> None:
        rules: dict[str, dict[str, str]] = {root: {} for root in self.config.roots}
        for row in self.store.rows("SELECT root, path, level FROM reading"):
            if row["root"] in rules:
                rules[row["root"]][row["path"]] = row["level"]
        self.rules = rules

    def fixed(self, root: str, path: str) -> bool:
        """Kept out by the configuration: nobody can switch that on here."""
        configured = self.config.roots.get(root)
        if configured is None:  # a place that is no longer in the configuration
            return True
        return not configured.indexed or bool(configured.secret) and configured.keeps_secret(path) or any(path == item or path.startswith(f"{item}/") for item in configured.exclude)

    def level(self, root: str, path: str) -> str:
        if self.fixed(root, path):
            return NONE
        rules = self.rules[root]
        while path not in rules:
            if not path:
                return ALL if self.config.roots[root].index_content else NAMES
            path = path.rpartition("/")[0]
        return rules[path]

    def inherited(self, root: str, path: str) -> str:
        """What would hold here without a choice of its own."""
        if not path:
            return ALL if self.config.roots[root].index_content else NAMES
        return self.level(root, path.rpartition("/")[0])

    def below(self, root: str, path: str) -> list[Choice]:
        """The other choices deeper down."""
        start = f"{path}/" if path else ""
        return [Choice(root, item, level) for item, level in sorted(self.rules[root].items()) if item and item != path and item.startswith(start)]

    def enters(self, root: str, path: str, level: str) -> bool:
        """Whether there is anything to find in this folder, or deeper."""
        return level != NONE or not self.fixed(root, path) and any(choice.level != NONE for choice in self.below(root, path))

    def choose(self, root: str, path: str, level: object) -> None:
        if level not in LEVELS:
            raise AppError(400, "invalid_setting", "A setting has a value that is not valid.")
        if self.fixed(root, path):
            raise AppError(409, "fixed", "The configuration of this installation keeps this folder out.")
        with self.lock:
            # The same as what is above it is no choice: it would only stay behind when that one changes.
            self.store.set_reading(root, path, None if level == self.inherited(root, path) else level)
            self.reload()

    def closed_sizes(self) -> dict[int, list[str]]:
        """Size -> files in folders that are closed. A copy of one of them elsewhere is as closed as the original."""
        found: dict[int, list[str]] = {}
        for root in self.config.roots.values():
            if root.traceless:  # looked at only while it is there, and never by a thread of its own
                continue
            closed = [*root.exclude, *(path for path, level in self.rules[root.id].items() if level == NONE)]
            for start in closed:
                if (root.path / start).is_file():  # one file can be kept out as well
                    found.setdefault((root.path / start).stat().st_size, []).append(str(root.path / start))
                for folder, _, names in walk(root.path / start):
                    inside = Path(os.path.relpath(folder, root.path)).as_posix()
                    if self.level(root.id, "" if inside == "." else inside) != NONE:
                        continue
                    for name in names:
                        file = os.path.join(folder, name)
                        try:
                            size = os.lstat(file).st_size
                        except OSError:
                            continue
                        if size:
                            found.setdefault(size, []).append(file)
        return found
