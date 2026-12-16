"""A made-up archive for pictures of Loci (tests/showcase.py). From a normal distance a credible home archive; look
closely and the housewife has been here. Not a joke in every file: most of it is ordinary. Nobody ever said any of this."""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sys

from demo_world import document, photo
from loci.docx import new_docx
from loci.typeset import print_pdf


EVENING = Path(__file__).parent / "assets" / "that-evening.jpg"  # one shoe, outside a bar; made for this demo by the licensor


def build(root: Path) -> None:
    folders = ("Paperwork/2025", "Paperwork/receipts", "Photos/Summer 2023", "Photos/Garden", "Photos/The night I lost a shoe", "Recipes",
               "definitely_not_infrastructure", "family_jewels", "manuals_i_will_never_read", "things_i_was_told_not_to_touch", "Important")
    for folder in folders:
        (root / folder).mkdir(parents=True, exist_ok=True)
    write = lambda path, text: (root / path).write_text(text, encoding="utf-8")  # noqa: E731
    for number in range(12):
        photo(root / "Photos/Summer 2023" / f"IMG_2023071{number % 10}_{number:02}.jpg", number, (1200, 1600) if number % 4 == 3 else (1600, 1200))
    photo(root / "Photos/Garden/Spring.jpg", 3)
    shutil.copyfile(EVENING, root / "Photos/The night I lost a shoe/IMG_20230812_2347.jpg")
    photo(root / "View.jpg", 2)
    write("README.md", "# Read me\n\nIf you're reading this, semantic search failed.\n")
    write("Groceries.md", "# Groceries\n\n- bread\n- apples\n- **coffee**, the good one\n- a new left shoe\n")
    write("Important/Important.txt", "Buy more tea.\n")
    write("Recipes/Apple pie.md", "# Apple pie\n\nGrandma's pie, with cinnamon. Do not tell anyone how much butter.\n")
    write("family_jewels/Grandma's ring.md", "# Grandma's ring\n\nIn the blue box, in the drawer that sticks.\n")
    write("Paperwork/2025/expenses.csv", "Month,Amount\njanuary,120\nfebruary,95\nmarch,310\n")
    write("Paperwork/receipts/Bar, 12 August 2023.txt", "2 x wine\n1 x water (ignored)\n1 x taxi, partly\n")
    write("definitely_not_infrastructure/rack.md", "# Notes\n\nThe green light means it is fine. The amber light means it is thinking. There is no red light. There is no red light.\n")
    write("things_i_was_told_not_to_touch/fuse box.md", "# Fuse box\n\nThird from the left is the kitchen. Ask before testing that again.\n")
    (root / "manuals_i_will_never_read/Dishwasher.pdf").write_bytes(print_pdf(document=document("Dishwasher", "Read all instructions before first use.", "You did not."), name="Dishwasher"))
    (root / "where_the_fuck_is_it.pdf").write_bytes(print_pdf(document=document("Where is it", "A list of everything that was somewhere else.", "1. The left shoe."), name="where_the_fuck_is_it"))
    (root / "this_is_the_final_version_FINAL-3.docx").write_bytes(new_docx(document("Final", "This is the last change.", "This is really the last change.")))
    chat = {"title": "Where is my shoe", "messages": [
        {"role": "user", "content": "Where is my left shoe."},
        {"role": "assistant", "content": "I can't see your house. When did you last have both?"},
        {"role": "user", "content": "Outside a bar. 2023."},
        {"role": "assistant", "content": "Then it is probably not in the house."},
        {"role": "user", "content": "Helpful."},
        {"role": "assistant", "content": "You could search your photos for it."}]}
    write("Where is my shoe.json", json.dumps(chat, indent=1))
    for index, path in enumerate(sorted(root.rglob("*"))):
        moment = datetime(2023 + index % 4, 1 + index % 11, 1 + index % 27, 14, index % 60).timestamp()
        os.utime(path, (moment, moment))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: lore_world.py <empty folder>")
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        raise SystemExit("The folder is not empty")
    build(target)
