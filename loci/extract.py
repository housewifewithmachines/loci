"""Text from files, for the search index. Reading only; a file that cannot be read is reported, never guessed at."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import zipfile
import zlib
import lzma
import sys
import tempfile

from . import features
from .docx import read_docx
from .errors import AppError
from .fs import TEXT_EXTENSIONS
from .model import plain_text
from .odt import read_odt
from .system import LINUX, child, modest, open_plain, read_plain


MAX_TEXT_FILE = 2 * 1024**2
MAX_DOCUMENT = 64 * 1024**2
MAX_CHARACTERS = 400_000
PDF_SECONDS = 20
PDFTOTEXT, PRLIMIT = shutil.which("pdftotext"), shutil.which("prlimit")


class Unreadable(Exception):
    """This file should have text, but it could not be read."""


def supported(extension: str) -> bool:
    return extension in TEXT_EXTENSIONS or extension in {".docx", ".odt"} or (extension == ".pdf" and features.ready("pdf-text"))


def _pdf(source: bytes | Path) -> str:
    """The text layer of a PDF, from a separate process with a ceiling on memory and time. It gets the content, and never a name
    that it would look up again itself."""
    if not LINUX:
        command, more = [sys.executable, "-P", "-m", "loci.extract"], child()
    else:
        command, more = [PRLIMIT, f"--as={1024**3}", f"--cpu={PDF_SECONDS}", sys.executable, "-P", "-m", "loci.jail", None,
                         PDFTOTEXT, "-q", "-enc", "UTF-8", "-l", "300", "-", "-"], child()  # shut off, like the helper for pictures
    try:
        with tempfile.TemporaryFile() as said, tempfile.TemporaryDirectory(prefix="loci-pdf-") as scratch:
            command = [scratch if part is None else part for part in command]  # on disk: a small PDF can be very much text, and only the beginning is kept
            if isinstance(source, bytes):
                result = subprocess.run(command, input=source, stdout=said, stderr=subprocess.DEVNULL, timeout=PDF_SECONDS * 2, **more)
            else:
                with open_plain(source) as handle:
                    result = subprocess.run(command, stdin=handle, stdout=said, stderr=subprocess.DEVNULL, timeout=PDF_SECONDS * 2, **more)
            said.seek(0)
            text = said.read(MAX_CHARACTERS * 4)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unreadable from error
    if result.returncode:
        raise Unreadable
    return text.decode("utf-8", errors="replace")


def text_of(path: Path, extension: str, size: int, content: bytes | None = None) -> str | None:
    """The searchable text of one file, or None when the file is too large to index. With `content`: of these bytes, already read."""
    if size > (MAX_TEXT_FILE if extension in TEXT_EXTENSIONS else MAX_DOCUMENT):
        return None
    try:
        if extension == ".pdf":
            text = _pdf(path if content is None else content)
        elif extension == ".docx":
            text = plain_text(read_docx(read_plain(path) if content is None else content)[0])
        elif extension == ".odt":
            text = plain_text(read_odt(read_plain(path) if content is None else content)[0])
        else:
            raw = read_plain(path) if content is None else content
            if b"\x00" in raw:
                raise Unreadable
            text = raw.decode("utf-8")
    except (OSError, ValueError, RecursionError, AppError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error, lzma.LZMAError) as error:  # one bad file never ends a round
        raise Unreadable from error
    return " ".join(text[:MAX_CHARACTERS].split())


def main() -> int:
    """`python -m loci.extract < pdf`: what pdftotext does on Linux, for the others."""
    modest(1024**3)
    import pypdfium2

    document = pypdfium2.PdfDocument(sys.stdin.buffer.read(MAX_DOCUMENT + 1))
    for number in range(min(len(document), 300)):
        sys.stdout.buffer.write(document[number].get_textpage().get_text_bounded().encode("utf-8", "replace") + b"\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
