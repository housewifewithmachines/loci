"""What Loci can do, in three layers, and what each part needs.

Core always works, with nothing but Python. Add-ons switch themselves on when their packages are there and are absent when
not: no button, no error. Intelligent parts are off until the owner connects a model and turns them on. This table is the
one source: the application, the interface, `python -m loci features` and docs/FEATURES.md all come from it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
import importlib.util
import shutil

from .system import LINUX, WINDOWS


@dataclass(frozen=True)
class Feature:
    id: str
    layer: str
    title: str
    gives: str
    without: str
    modules: dict[str, str] = field(default_factory=dict)  # module -> the Python package that brings it
    programs: tuple[str, ...] = ()
    apt: tuple[str, ...] = ()
    pip: tuple[str, ...] = ()
    built: bool = True

    def missing(self) -> list[str]:
        return [name for name in self.modules if not _importable(name)] + [name for name in self.programs if not shutil.which(name)]

    def ready(self) -> bool:
        return self.built and not self.missing() and not (WINDOWS and self.id == "agents")  # their log needs a kind of line Windows does not have


@cache
def _importable(name: str) -> bool:
    """Whether a module is installed, without loading it into this process."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


FEATURES = (
    Feature("files", "core", "Files", "Browsing, moving, uploading, favourites, trash, undo.", "—"),
    Feature("search", "core", "Search", "Finding by name, folder and the text of plain, Word and OpenDocument files.", "—"),
    Feature("editor", "core", "Editor", "Writing text, Markdown, Word and OpenDocument, with versions.", "—"),
    Feature("sharing", "core", "Sharing", "Links that expire, with a password and a limit.", "—"),
    Feature("thumbnails", "addon", "Thumbnails", "Small, upright pictures in the grid, so a phone does not have to load every photo in full.",
            "Photos show at full size in the grid, which is slow in a folder with many photos.", {"PIL": "Pillow"}, apt=("python3-pil",), pip=("Pillow",)),
    Feature("pdf-text", "addon", "Search inside PDF", "The text of PDF files in the search index.",
            "PDF files are found by name only.", **({"modules": {"pypdfium2": "pypdfium2"}} if not LINUX else {"programs": ("pdftotext", "prlimit")}), apt=("poppler-utils", "util-linux")),
    Feature("pdf-print", "addon", "Beautiful PDF", "Any Markdown, document, sheet, code file, log or photo as a well-set PDF.",
            "There is no PDF button.", {"gi": "PyGObject", "cairo": "pycairo", "markdown_it": "markdown-it-py", "pygments": "Pygments", "PIL": "Pillow"},
            apt=("python3-gi-cairo", "gir1.2-pango-1.0", "python3-markdown-it", "python3-pygments", "python3-pil", "fonts-linuxlibertine", "fonts-noto-mono", "fonts-noto-color-emoji"),
            pip=("PyGObject", "pycairo", "markdown-it-py", "Pygments", "Pillow")),
    Feature("agents", "intelligent", "Agents, with an honest log", "A way in for AI agents: their own key, only the folders you choose, an end date, and a log of everything they saw and did "
            "that they can neither change nor read.", "Agents have no way in.", {"cryptography": "cryptography"}, apt=("python3-cryptography",), pip=("cryptography",)),
    Feature("meaning", "intelligent", "Search by meaning", "Documents and photos found by what they are about, with a model you run and choose yourself. See `docs/MODELS.md`.",
            "Search looks at names and words.", {"numpy": "numpy"}, apt=("python3-numpy",), pip=("numpy",)),
)
LAYERS = {"core": "Core", "addon": "Add-ons", "intelligent": "Intelligent"}


def ready(name: str) -> bool:
    return next(feature for feature in FEATURES if feature.id == name).ready()


def overview() -> list[dict]:
    return [{"id": item.id, "layer": item.layer, "ready": item.ready(), "built": item.built, "missing": item.missing()} for item in FEATURES]


def report() -> str:
    """For a person at a terminal: what is on, what is not, and the one command that turns on the rest."""
    lines = []
    for layer, title in LAYERS.items():
        lines.append(f"\n{title}")
        for item in (item for item in FEATURES if item.layer == layer):
            state = "on" if item.ready() else "not in this version" if not item.built else f"off, needs {', '.join(item.missing())}"
            lines.append(f"  {item.title:<20} {state}")
    wanted = [item for item in FEATURES if item.built and item.missing()]
    if wanted:
        lines.append("\nTo turn on what is off (Debian, Ubuntu):\n  sudo apt install " + " ".join(dict.fromkeys(name for item in wanted for name in item.apt)))
        lines.append("Then restart Loci. Nothing has to be configured, and leaving a package out breaks nothing.")
    return "\n".join(lines).strip()


def document() -> str:
    """docs/FEATURES.md."""
    parts = ["# What you can install, and why\n",
             "Loci comes in three layers. Take the first and stop there, or add what you like; later is fine too. An add-on whose packages are missing is simply not there: "
             "no button, no error. `python3 -m loci features` says what is on and how to turn on the rest.\n",
             "This page is written by `python3 -m loci features --document`.\n"]
    explain = {"core": "Always there. Needs Python 3.12 and nothing else.", "addon": "Each one switches itself on when its packages are installed.",
               "intelligent": "Off until you turn it on yourself. Loci does not come with a model, and sends nothing anywhere by itself."}
    for layer, title in LAYERS.items():
        parts.append(f"## {title}\n\n{explain[layer]}\n")
        if layer == "core":
            parts.append("| Part | What you get |\n|---|---|\n" + "\n".join(f"| **{item.title}** | {item.gives} |" for item in FEATURES if item.layer == layer) + "\n")
            continue
        for item in (item for item in FEATURES if item.layer == layer):
            parts.append(f"### {item.title}{'' if item.built else ' (not in this version yet)'}\n\n{item.gives}\n\n**Without it:** {item.without}\n")
            if item.apt:
                parts.append(f"```sh\nsudo apt install {' '.join(item.apt)}\n```\n")
            if item.pip:
                parts.append(f"Or with pip: `pip install \"loci[{item.id}]\"` ({', '.join(item.pip)}).\n")
    every = dict.fromkeys(name for item in FEATURES for name in item.apt)
    parts.append(f"## Everything at once\n\n```sh\nsudo apt install {' '.join(every)}\n```\n")
    return "\n".join(parts)
