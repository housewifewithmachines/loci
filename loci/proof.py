"""Store the proxy proof digest from stdin without exposing the proof itself."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from .system import NO_FOLLOW
import re
import sys
import uuid


SHA256 = re.compile(r"[0-9a-f]{64}")


def store(path: Path, text: str) -> None:
    digest = text.strip().lower()
    if not SHA256.fullmatch(digest):
        raise ValueError("no SHA-256 digest on stdin")
    if path.is_symlink():
        raise ValueError("proof file cannot be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.new")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NO_FOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as handle:
            handle.write(digest + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(prog="loci.proof", description="Read the SHA-256 of the proof of your proxy from standard input, and store it in a file.")
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("command", choices=["store"])
    arguments = parser.parse_args()
    try:
        store(arguments.file, sys.stdin.read(200))
    except (OSError, ValueError) as error:
        print(f"loci.proof: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
