"""Texts in the language of a person, from the same files as the interface. English is in the code.

Messages to a browser go out in English and are translated there. This is for what is made here: a PDF.
"""

from __future__ import annotations

from functools import cache
import json
from pathlib import Path


FOLDER = Path(__file__).resolve().parent / "static" / "lang"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
LANGUAGES = ("en", *sorted(file.stem for file in FOLDER.glob("*.js")))


@cache
def catalogue(language: str) -> dict[str, str]:
    if language == "en" or language not in LANGUAGES:
        return {}
    text = (FOLDER / f"{language}.js").read_text(encoding="utf-8")
    start = text.index("export default ") + len("export default ")
    return json.loads(text[start:text.rindex(";")])


def say(text: str, language: str) -> str:
    return catalogue(language).get(text, text)
