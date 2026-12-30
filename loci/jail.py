"""`python -m loci.jail <folder> <program> [arguments]`: start a program shut off from the files of this machine (Linux, Landlock).

It may read the system and write in <folder>, and nothing else; the rules go along into the program it becomes. Used for
pdftotext, which reads PDFs that anyone with a place in Loci can put there. When the machine cannot shut it off, nothing runs.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys

from .confine import confined

NOT_SHUT_OFF = 3


def main() -> int:
    if len(sys.argv) < 3:
        return 2
    if not confined(Path(sys.argv[1]), "/etc/fonts", "/var/cache/fontconfig"):
        return NOT_SHUT_OFF
    os.execv(sys.argv[2], sys.argv[2:])
    return 1  # not reached


if __name__ == "__main__":
    sys.exit(main())
