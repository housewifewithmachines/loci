"""When a photo was taken, and what is no photo at all."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from PIL import Image

from loci.taken import from_camera, taken


class TakenTests(unittest.TestCase):
    def test_what_the_address_tells(self):
        nowhere = Path("/nowhere")
        for path, day in {
            "Photos/2026/[2026] 07-10/20260711_113751.jpg": "2026-07-10",
            "WhatsApp/IMG-20240506-WA0001.jpg": "2024-05-06",
            "Screenshot_20260723_120000_Browser.jpg": "2026-07-23",
            "PXL_20251224_180000123.jpg": "2025-12-24",
            "loose/2019-08-03 garden.jpg": "2019-08-03",
            "2019-08-03 Beach/a.jpg": "2019-08-03", "Photos/2019/08/03/a.jpg": "2019-08-03", "Photos/2019/2019_08_03/a.jpg": "2019-08-03", "2019.08.03/more/a.jpg": "2019-08-03",
            "uploads/2026/07/10-small.jpg": "", "back-up of 2026-07-10/a.jpg": "", "2019/13/03/a.jpg": "",
            "[2026-07-10] old disk/site/img/sea.jpg": "", "2026-07-10/phone/best/two/a.jpg": "2026-07-10", "2026-07-10 Beach/phone/a.jpg": "2026-07-10",
            "Albums/🌍 2017 - Mountains/DSC_0042.jpg": "2017",
            "Albums/❤️ Garden '21/best.jpg": "2021",
            # A copy of a website is from no time, whatever its folder is called.
            "Study/website back-up (from laptop 2026-11-18)/uploads/2026/07/sea.jpg": "",
            "Scans/IM-0001-0042.jpg": "", "number 12026071099.jpg": "", "20261399.jpg": "",
        }.items():
            with self.subTest(path=path):
                self.assertEqual(taken(path, nowhere, ".jpg", lambda _path: ""), day)

    def ask(self, path):
        with open(path, "rb") as source:
            return from_camera(source)

    def test_what_the_camera_tells(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "DSC_1.jpg"
            notes = Image.Exif()
            notes[0x0132] = "2019:08:04 00:00:00"
            notes[0x8769] = {0x9003: "2018:07:06 12:00:00"}  # written this way, also Pillow 10 keeps it
            Image.new("RGB", (9, 9)).save(path, exif=notes)
            self.assertEqual(taken("x/DSC_1.jpg", path, ".jpg", self.ask), "2018-07-06")
            (Path(folder) / "broken.jpg").write_bytes(b"no")
            self.assertEqual(taken("x/broken.jpg", Path(folder) / "broken.jpg", ".jpg", self.ask), "")


if __name__ == "__main__":
    unittest.main()
