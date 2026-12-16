"""Printing, seen from the application: a process of its own that gets a file and gives back a PDF.

`python -m loci.typeset` is that process: one line of JSON and then the bytes of the file on standard input, the PDF on
standard output. Text layout, fonts and images are large libraries; here they have a ceiling on memory and time.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

from .errors import AppError
from .confine import confined
from .system import LINUX, child, modest


MEMORY, SECONDS = 2 * 1024**3, 60
NOT_SHUT_OFF = 3
EXTENSIONS = {".txt", ".md", ".markdown", ".docx", ".odt", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".xml", ".html", ".css", ".js",
              ".py", ".sh", ".sql", ".log", ".jpg", ".jpeg", ".png", ".webp", ".gif"}


def print_pdf(content: bytes = b"", **options) -> bytes:
    """`options`: name, source (where it came from, when that is another name), extension, modified, theme, language, and `document` for the block tree of the editor."""
    try:
        with tempfile.TemporaryDirectory(prefix="loci-print-") as scratch:  # the only place where that process can write
            result = subprocess.run(
                [sys.executable, "-P", "-m", "loci.typeset", scratch], input=json.dumps(options).encode() + b"\n" + content, capture_output=True, timeout=SECONDS,
                **child(HOME="/nonexistent"),
            )
    except subprocess.TimeoutExpired:
        raise AppError(413, "too_large", "This file is too large to make a PDF of.") from None
    if result.returncode or not result.stdout.startswith(b"%PDF"):
        raise AppError(415, "not_printable", "No PDF can be made of this file.")
    return result.stdout


def main() -> int:
    modest(MEMORY)
    options, content = json.loads(sys.stdin.buffer.readline()), sys.stdin.buffer.read()
    from .manuscript import typeset

    # Pictures out of a document are opened here as well. The fonts of the system, and nothing else of this machine.
    if LINUX and not confined(Path(sys.argv[1]), "/etc/fonts", "/var/cache/fontconfig"):
        return NOT_SHUT_OFF
    sys.stdout.buffer.write(typeset(content=content, **options))
    return 0


if __name__ == "__main__":
    sys.exit(main())
