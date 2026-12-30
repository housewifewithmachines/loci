# Third-party notices

The source of Loci, and the package for Ubuntu and Debian, contain no code, fonts, icons or images of others.

Used when present, not included: [Pillow](https://github.com/python-pillow/Pillow) (MIT-CMU) for thumbnails, and [Poppler](https://poppler.freedesktop.org/)'s `pdftotext` (GPL), run as a separate program, for text in PDF files. For printing: [PyGObject](https://gitlab.gnome.org/GNOME/pygobject) with Pango (LGPL), [pycairo](https://github.com/pygobject/pycairo) (LGPL/MPL), [markdown-it-py](https://github.com/executablebooks/markdown-it-py) (MIT), [Pygments](https://pygments.org) (BSD), and whichever fonts the system has (designed for Linux Libertine and Biolinum; OFL). The checks use [Ruff](https://github.com/astral-sh/ruff) (MIT), Node.js (MIT) and a headless Chromium (BSD).

The downloads for Windows and the Mac do carry what they need, unchanged, each with its own licence inside:

| Part | Licence |
|---|---|
| [Python](https://www.python.org) (on the Mac from [python-build-standalone](https://github.com/astral-sh/python-build-standalone)) | PSF, and the licences of the libraries it is built with |
| [NumPy](https://numpy.org) | BSD-3-Clause, with parts under 0BSD, MIT, Zlib and CC0 |
| [Pillow](https://github.com/python-pillow/Pillow) | MIT-CMU |
| [cryptography](https://github.com/pyca/cryptography) | Apache-2.0 or BSD-3-Clause |
| [cffi](https://github.com/python-cffi/cffi) | MIT-0 |
| [pycparser](https://github.com/eliben/pycparser) | BSD-3-Clause |
| [pypdfium2](https://github.com/pypdfium2-team/pypdfium2), with PDFium for the text in PDF files | BSD-3-Clause, Apache-2.0, and the licences of PDFium |

`packaging/windows/runtime.txt` and `packaging/mac/runtime-*.txt` name every file, its version and its checksum.
