# What you can install, and why

Loci comes in three layers. Take the first and stop there, or add what you like; later is fine too. An add-on whose packages are missing is simply not there: no button, no error. `python3 -m loci features` says what is on and how to turn on the rest.

This page is written by `python3 -m loci features --document`.

## Core

Always there. Needs Python 3.12 and nothing else.

| Part | What you get |
|---|---|
| **Files** | Browsing, moving, uploading, favourites, trash, undo. |
| **Search** | Finding by name, folder and the text of plain, Word and OpenDocument files. |
| **Editor** | Writing text, Markdown, Word and OpenDocument, with versions. |
| **Sharing** | Links that expire, with a password and a limit. |

## Add-ons

Each one switches itself on when its packages are installed.

### Thumbnails

Small, upright pictures in the grid, so a phone does not have to load every photo in full.

**Without it:** Photos show at full size in the grid, which is slow in a folder with many photos.

```sh
sudo apt install python3-pil
```

Or with pip: `pip install "loci[thumbnails]"` (Pillow).

### Search inside PDF

The text of PDF files in the search index.

**Without it:** PDF files are found by name only.

```sh
sudo apt install poppler-utils util-linux
```

### Beautiful PDF

Any Markdown, document, sheet, code file, log or photo as a well-set PDF.

**Without it:** There is no PDF button.

```sh
sudo apt install python3-gi-cairo gir1.2-pango-1.0 python3-markdown-it python3-pygments python3-pil fonts-linuxlibertine fonts-noto-mono fonts-noto-color-emoji
```

Or with pip: `pip install "loci[pdf-print]"` (PyGObject, pycairo, markdown-it-py, Pygments, Pillow).

## Intelligent

Off until you turn it on yourself. Loci does not come with a model, and sends nothing anywhere by itself.

### Agents, with an honest log

A way in for AI agents: their own key, only the folders you choose, an end date, and a log of everything they saw and did that they can neither change nor read.

**Without it:** Agents have no way in.

```sh
sudo apt install python3-cryptography
```

Or with pip: `pip install "loci[agents]"` (cryptography).

### Search by meaning

Documents and photos found by what they are about, with a model you run and choose yourself. See `docs/MODELS.md`.

**Without it:** Search looks at names and words.

```sh
sudo apt install python3-numpy
```

Or with pip: `pip install "loci[meaning]"` (numpy).

## Everything at once

```sh
sudo apt install python3-pil poppler-utils util-linux python3-gi-cairo gir1.2-pango-1.0 python3-markdown-it python3-pygments fonts-linuxlibertine fonts-noto-mono fonts-noto-color-emoji python3-cryptography python3-numpy
```

