"""When a photo was taken. That is what makes it a photo, rather than a picture from a website, a scan or a drawing.

In the order of what is most sure: the day in the folders ("2026-07-10 Beach", "2026/07/10", "[2026] 07-10"), the day in the name of the file as telephones
write it, the camera's own note in the photo, and the year an album is called after. Never the date of the file: that is
the day of the last copy."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import re
from typing import Callable


FOLDER = re.compile(r"(?:^|/)[^\w/]{0,3}((?:19|20)\d\d)\]?([ _./-])(0[1-9]|1[0-2])(?:[ _.-]|(?<=/..)/)(0[1-9]|[12]\d|3[01])(?=$|[^\d.-])")  # only where a name begins
NAME = re.compile(r"(?<!\d)((?:19[89]|20\d)\d)([-_.]?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])(?!\d)")
ALBUM = re.compile(r"^\W*((?:19|20)\d\d)(?= - |$)|'(\d\d)$")
CAMERA = {".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".png", ".avif"}
ORIGINAL, DIGITIZED, CHANGED, DETAILS = 0x9003, 0x9004, 0x0132, 0x8769


def _day(year: str, month: str, day: str) -> str | None:
    try:
        found = date(int(year), int(month), int(day))
    except ValueError:
        return None
    return found.isoformat() if 1900 <= found.year and found <= date.today() else None


def from_address(path: str) -> str | None:
    """A day, when the address tells one."""
    folder, _, name = path.rpartition("/")
    for match in reversed(list(FOLDER.finditer(folder))):
        if folder[match.end():match.end() + 1] not in {"", "/"} and folder.count("/", match.end()) > 1:
            continue  # far below a folder with a date and a name ("2026-07-10 old disk") lies a back-up, more often than photos of that day
        if day := _day(match[1], match[3], match[4]):
            return day
    match = NAME.search(name)
    return _day(match[1], match[3], match[4]) if match else None


def from_camera(source) -> str:
    """The camera's own note in an opened picture. Only called by the process that opens pictures (thumbnailer.py)."""
    from PIL import Image

    try:
        with Image.open(source) as image:
            notes = image.getexif()
            details = notes.get_ifd(DETAILS)
        for value in (details.get(ORIGINAL), details.get(DIGITIZED), notes.get(CHANGED)):
            match = re.match(r"(\d{4})\D(\d\d)\D(\d\d)", str(value or ""))
            if match and (day := _day(*match.groups())) and day > "1980-01-01":
                return day
    except Exception:  # a damaged picture has no day; nothing of it is needed here
        pass
    return ""


def from_album(path: str) -> str | None:
    """Only a year: "2017 - Mountains", "Garden '21"."""
    folders = path.split("/")[:-1]
    for place, folder in reversed(list(enumerate(folders))):
        if re.fullmatch(r"\d\d", folder) and place and re.fullmatch(r"\d{4}", folders[place - 1]):
            return None  # "uploads/2026/07" is how a website keeps its pictures
        if match := ALBUM.search(folder):
            year = int(match[1] or f"20{match[2]}")
            if 1900 <= year <= datetime.now().year:
                return str(year)
    return None


def taken(path: str, full: Path, extension: str, camera: Callable[[Path], str]) -> str:
    """A day, a year, or nothing. `camera` asks the photo itself."""
    return from_address(path) or (camera(full) if extension in CAMERA else "") or from_album(path) or ""
