"""The process that opens images: `python -m loci.thumbnailer <folder of the thumbnails>`.

An image is the one thing here that a large, complicated decoder has to read. It happens in a process of its own, with a
ceiling on memory, and shut off from the files: it gets one opened picture at a time and can open nothing itself. So a
broken or hostile picture can take down this helper, and reach nothing else. In, over the socket on its standard input:
{"target", "edge"} or {"day"} with the opened picture; out: "ok" or "no", or the day it was taken.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import socket
import sys

from .confine import confined
from .system import LINUX, modest
from .taken import from_camera


MEMORY = 1536 * 1024**2
MAX_PIXELS = 200_000_000
NOT_SHUT_OFF = 3  # this machine cannot do it: then no strange picture is opened at all


def make(source, target: str, edge: int) -> None:
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with Image.open(source, formats=("JPEG", "PNG", "WEBP", "GIF", "TIFF", "BMP", "MPO")) as image:
        image.draft("RGB", (edge * 2, edge * 2))
        upright = ImageOps.exif_transpose(image)
        upright.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        if upright.mode not in {"RGB", "RGBA"}:
            upright = upright.convert("RGBA" if "transparency" in upright.info or upright.mode in {"LA", "PA"} else "RGB")
        temporary = f"{target}.{os.getpid()}.new"
        # Without metadata: a thumbnail does not carry the place where a photo was taken.
        made = io.BytesIO()
        upright.save(made, "WEBP", quality=82, method=4)
        with open(temporary, "wb") as written:  # only written: this process may not read what lies among the thumbnails
            written.write(made.getvalue())
        os.replace(temporary, target)


def _answer(source, folder: Path, request: dict) -> bytes:
    if "day" in request:
        return b"day " + from_camera(source).encode("ascii")
    try:
        make(source, str(folder / request["target"]), request["edge"])
        return b"ok"
    except Exception:  # whatever a decoder raises on a strange file: there is no thumbnail, and the caller shows an icon
        return b"no"


def main() -> int:
    modest(MEMORY)
    from PIL import Image
    Image.init()  # every decoder is loaded now; later there is no way to
    folder = Path(sys.argv[1])
    if not LINUX:
        while line := sys.stdin.buffer.readline():
            request = json.loads(line)
            answer = _answer(io.BytesIO(sys.stdin.buffer.read(request["size"])), folder, request)
            sys.stdout.buffer.write(answer + b"\n")
            sys.stdout.buffer.flush()
        return 0
    if not confined(folder):
        return NOT_SHUT_OFF
    asked = socket.socket(fileno=0)
    while True:
        content, handles, _, _ = socket.recv_fds(asked, 65536, 1)
        if not content or not handles:
            return 0
        with os.fdopen(handles[0], "rb") as source:
            answer = _answer(source, folder, json.loads(content))
        asked.send(answer)


if __name__ == "__main__":
    sys.exit(main())
