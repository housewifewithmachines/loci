"""A made-up archive to look at: photos that are drawn, documents that say something, and dates over several years."""

from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

from loci.docx import new_docx
from loci.errors import AppError
from loci.model import block, inline
from loci.odt import new_odt
from loci.typeset import print_pdf


SKIES = [((72, 54, 83), (240, 190, 170)), ((31, 60, 82), (190, 220, 235)), ((120, 60, 50), (250, 200, 130)), ((40, 80, 70), (220, 230, 190)), ((60, 60, 90), (200, 190, 225))]


def photo(path: Path, seed: int, size=(1600, 1200)) -> None:
    """Hills under a sky, different every time."""
    chance = random.Random(seed)
    top, bottom = SKIES[seed % len(SKIES)]
    width, height = size
    sky = Image.new("RGB", (1, height))
    for row in range(height):
        sky.putpixel((0, row), tuple(round(a + (b - a) * min(1, row / height * 1.5)) for a, b in zip(top, bottom)))
    image = sky.resize(size)
    draw = ImageDraw.Draw(image)
    radius, x, y = height // 14, chance.randint(width // 5, width * 4 // 5), chance.randint(height // 5, height // 2)
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(255, 240, 210))
    for layer in range(4):
        base, shade = height * (.5 + layer * .12), .75 - layer * .17
        points = [(0, height)]
        level = base
        for step in range(0, width + 80, 80):
            level += chance.uniform(-1, 1) * height * .035
            points.append((step, level))
        draw.polygon([*points, (width, height)], fill=tuple(int(channel * shade) for channel in top))
    image.filter(ImageFilter.GaussianBlur(1.2)).save(path, quality=88)


def document(title: str, *paragraphs: str) -> dict:
    return {"schema": 1, "blocks": [block("heading", [inline(title)], level=1), *[block(children=[inline(text)]) for text in paragraphs]]}


def build(root: Path, photos: int = 14) -> None:
    for folder in ("Paperwork/2025", "Photos/Summer 2023", "Photos/Garden", "House", "Recipes", "Recordings"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    for number in range(photos):
        photo(root / "Photos/Summer 2023" / f"IMG_2023071{number % 10}_{number:02}.jpg", number, (1200, 1600) if number % 4 == 3 else (1600, 1200))
    photo(root / "View.jpg", 2)
    photo(root / "Photos/Garden/Spring.jpg", 3)
    write = lambda path, text: (root / path).write_text(text, encoding="utf-8")
    write("Groceries.md", "# Groceries\n\n- bread\n- apples\n- **coffee**, the good one\n")
    write("House/Garden plan.md", "# Garden plan\n\nThe pond goes on the left, next to the terrace.\n\nPlacing it is included in the price.\n")
    write("House/Wifi.txt", "The password hangs on the fridge.\n")
    write("Paperwork/2025/expenses.csv", "Month,Amount\njanuary,120\nfebruary,95\n")
    (root / "Letter to the council.docx").write_bytes(new_docx(document("Letter to the council", "Dear Sir or Madam,", "I hereby apply for a permit to place a pond in the back garden.")))
    (root / "Story.odt").write_bytes(new_odt(document("The house on the dike", "Once there was a house with a lamp that never went out.")))
    try:
        (root / "Pond quote.pdf").write_bytes(print_pdf(document=document("Pond quote", "Placing the pond is included.", "Valid until 1 March."), name="Pond quote"))
    except AppError:  # printing is an add-on (docs/FEATURES.md); the rest of the archive does without
        print("No PDF in this archive: the packages for printing are not installed.")
    (root / "Recordings/Talk with the gardener.m4a").write_bytes(b"\0" * 4_300_000)
    (root / "Recipes/Apple pie.md").write_text("# Apple pie\n\nGrandma's pie, with cinnamon.\n")
    for index, path in enumerate(sorted(root.rglob("*"))):
        moment = datetime(2023 + index % 4, 1 + index % 11, 1 + index % 27, 14, index % 60).timestamp()
        os.utime(path, (moment, moment))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: demo_world.py <empty folder>")
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        raise SystemExit("The folder is not empty")
    build(target)
