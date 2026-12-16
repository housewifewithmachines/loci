"""Loci: a local-first file manager and document editor."""

from functools import cache
from pathlib import Path


__version__ = "0.2.0"


@cache
def version() -> str:
    """The release, and the commit it was installed from when the installer wrote that down."""
    build = Path(__file__).with_name("BUILD")
    return f"{__version__}+{build.read_text(encoding='ascii').strip()}" if build.is_file() else __version__
