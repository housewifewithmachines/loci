from __future__ import annotations

from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
import unittest

from PIL import Image

import loci
from loci.system import WINDOWS
from loci import thumbnails
from helpers import Installation


class ThumbnailTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation()
        self.photo = self.installation.root / "photo.jpg"
        exif = Image.Exif()
        exif[0x0112] = 6  # turn a quarter to the right
        exif.get_ifd(0x8825)[1] = "N"
        Image.new("RGB", (1200, 800), "red").save(self.photo, exif=exif)

    def tearDown(self):
        self.installation.close()

    def thumbnail(self, name, extra=""):
        return self.installation.request("GET", f"/api/v1/thumbnail?root=test&path={name}{extra}")

    @unittest.skipIf(WINDOWS, "Windows has no Landlock; SECURITY.md says so")
    def test_the_process_that_opens_pictures_can_open_nothing_else(self):
        """It gets the picture itself; the folders around it, and writing anywhere but among the thumbnails, are shut."""
        cache, diary = self.installation.application.thumbnails.folder, self.installation.root / "diary.txt"
        diary.write_text("mine")
        tried = f"""
import os
from pathlib import Path
from loci.confine import confined
assert confined(Path({str(cache)!r}))
def refused(what):
    try:
        what()
    except PermissionError:
        return True
    return False
Path({str(cache / "own")!r}).write_text("x")
import email.mime.audio  # Python itself can still be read
print([refused(what) for what in (lambda: open({str(diary)!r}), lambda: os.listdir({str(diary.parent)!r}), lambda: os.unlink({str(diary)!r}), lambda: open({str(diary.parent / "new")!r}, "w"),
       lambda: os.truncate({str(diary)!r}, 0), lambda: open("/etc/passwd"))])
"""
        said = subprocess.run([sys.executable, "-P", "-c", tried], capture_output=True, text=True, env={"PATH": "/usr/bin", "PYTHONPATH": str(Path(loci.__file__).parent.parent)})
        self.assertEqual((said.stdout.strip(), said.stderr), (str([True] * 6), ""))
        self.assertEqual(diary.read_text(), "mine")

    def test_a_helper_that_is_gone_is_replaced(self):
        self.assertEqual(self.thumbnail("photo.jpg")[0], 200)
        for helper in self.installation.application.thumbnails.all_helpers:
            if helper.process:
                helper.process.kill()
                helper.process.wait()
        self.assertEqual(self.thumbnail("photo.jpg", "&size=large")[0], 200)

    def test_the_cache_is_checked_while_a_picture_is_being_finished(self):
        """A file that goes between looking in the folder and looking at the file: it was only given its own name."""
        cache = self.installation.application.thumbnails
        (cache.folder / "done.webp").write_bytes(b"x")
        (cache.folder / "being-made.part").symlink_to(cache.folder / "gone")  # listed, and not there
        cache.trim()
        self.assertTrue((cache.folder / "done.webp").exists())

    def test_small_upright_and_without_the_place(self):
        status, headers, content = self.thumbnail("photo.jpg")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/webp"))
        with Image.open(BytesIO(content)) as image:
            self.assertEqual(image.size, (213, 320))
            self.assertEqual(len(image.getexif()), 0)
        with Image.open(BytesIO(self.thumbnail("photo.jpg", "&size=large")[2])) as image:
            self.assertEqual(image.size, (800, 1200))

    def test_a_card_is_filled_by_a_tall_screenshot_too(self):
        """Nothing on the pictures could be read; of a tall one 144 pixels were left, blown up to the card."""
        for size, wanted in (((1080, 2400), (560, 1120)), ((2400, 1080), (1120, 560)), ((1200, 800), (840, 560)), ((300, 900), (300, 600)), ((40, 40), (40, 40))):
            with self.subTest(size=size):
                Image.new("RGB", size, "green").save(self.photo)
                with Image.open(BytesIO(self.thumbnail("photo.jpg", "&size=card")[2])) as image:
                    self.assertEqual(image.size, wanted)

    def test_a_long_screenshot_can_be_read_when_it_is_opened(self):
        for size, kind, wanted in (((1080, 14000), "page", (926, 12000)), ((1080, 2400), "page", (1080, 2400)), ((4000, 3000), "page", (1600, 1200)), ((300, 6000), "page", (300, 6000)), ((1080, 14000), "gallery", (900, 1800))):
            with self.subTest(size=size, kind=kind):
                Image.new("RGB", size, "green").save(self.photo)
                with Image.open(BytesIO(self.thumbnail("photo.jpg", f"&size={kind}")[2])) as image:
                    self.assertEqual(image.size, wanted)

    def test_the_gallery_shows_the_top(self):
        picture = Image.new("RGB", (500, 3000), "blue")
        picture.paste("red", (0, 0, 500, 900))
        picture.save(self.photo)
        for kind, first in (("gallery", "red"), ("card", "blue")):
            with Image.open(BytesIO(self.thumbnail("photo.jpg", f"&size={kind}")[2])) as image:
                red, _, blue = image.convert("RGB").getpixel((250, 20))
                self.assertEqual("red" if red > blue else "blue", first, kind)

    def test_a_size_nobody_knows_is_the_small_one(self):
        self.assertEqual(self.thumbnail("photo.jpg", "&size=enormous")[2], self.thumbnail("photo.jpg")[2])

    def test_made_once_and_again_after_a_change(self):
        first = self.thumbnail("photo.jpg")[2]
        self.installation.application.thumbnails.close()  # no helper left: only the cache can answer
        self.assertEqual(self.thumbnail("photo.jpg")[2], first)
        for helper in self.installation.application.thumbnails.all_helpers:
            self.installation.application.thumbnails.helpers.put(helper)
        Image.new("RGB", (100, 100), "blue").save(self.photo)
        self.assertNotEqual(self.thumbnail("photo.jpg")[2], first)

    def test_a_broken_image_is_an_answer_not_a_crash(self):
        (self.installation.root / "broken.png").write_bytes(b"\x89PNG\r\n\x1a\n" + os.urandom(500))
        self.assertEqual(self.thumbnail("broken.png")[0], 404)
        self.assertEqual(self.thumbnail("photo.jpg")[0], 200)

    def test_a_helper_that_dies_is_replaced(self):
        self.assertEqual(self.thumbnail("photo.jpg")[0], 200)
        for helper in list(self.installation.application.thumbnails.helpers.queue):
            if helper.process:
                helper.process.kill()
                helper.process.wait()
        self.assertEqual(self.thumbnail("photo.jpg", "&size=large")[0], 200)

    def test_the_cache_stays_within_its_size(self):
        self.thumbnail("photo.jpg")
        self.thumbnail("photo.jpg", "&size=large")
        cache = self.installation.application.thumbnails
        old, thumbnails.KEEP_BYTES = thumbnails.KEEP_BYTES, 0
        try:
            cache.trim()
        finally:
            thumbnails.KEEP_BYTES = old
        self.assertEqual(list(cache.folder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
