"""The first start on someone's own computer, from the first question until they are logged in, in a real browser."""

from __future__ import annotations

import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.request

from cdp import Browser
from loci import desktop
from loci.config import load_config
from loci.errors import AppError
from loci.setup import Places, Setup, make_config, serve


ARTIFACTS = Path(__file__).resolve().parent / "artifacts"
PACKAGE = Path(__file__).resolve().parent.parent


class SetupCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name) / "home"
        # Downloads is found only through user-dirs.dirs: without it Loci would look for ~/Download.
        for name in ("Documents", "Pictures", "Downloads", "Work/Client", ".hidden"):
            (self.home / name).mkdir(parents=True)
        (self.home / "Documents/letter.txt").write_text("About the pond in the garden.")
        (self.home / ".config").mkdir()
        (self.home / ".config/user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/Documents"\nXDG_PICTURES_DIR="$HOME/Pictures"\nXDG_DOWNLOAD_DIR="$HOME/Downloads"\nXDG_MUSIC_DIR="$HOME/"\n')
        self.places = Places(self.home)
        self.running = None
        self.setup = Setup(self.places, self.start)
        self.server, self.address = serve(self.setup)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def start(self):
        """What systemd does on a real computer."""
        environment = {key: value for key, value in os.environ.items() if key not in {"LOCI_CONFIG", "LOCI_ALLOW_INSECURE"}} | {"PYTHONPATH": str(PACKAGE)}
        self.running = subprocess.Popen([sys.executable, "-m", "loci", "--config", str(self.places.config)], env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.running.wait)
        self.addCleanup(self.running.terminate)

    def ask(self, name, body=None, key=None, host=None):
        request = urllib.request.Request(f"{self.address.split('/#')[0]}/setup/{name}", json.dumps(body or {}).encode(), {"Content-Type": "application/json", "X-Loci-Setup": self.setup.key if key is None else key})
        if host:
            request.add_header("Host", host)
        try:
            with urllib.request.urlopen(request) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)


class QuestionTests(SetupCase):
    def test_it_offers_what_the_desktop_knows_and_never_the_whole_home(self):
        self.assertEqual([folder["name"] for folder in self.ask("begin")[1]["folders"]], ["Documents", "Pictures", "Downloads"])
        self.assertEqual(self.ask("folders")[1]["folders"], ["Documents", "Downloads", "Pictures", "Work"])

    def test_only_the_page_that_was_opened_gets_an_answer(self):
        for key in ("", "made-up"):
            self.assertEqual([self.ask(name, key=key)[0] for name in ("begin", "folders", "finish")], [403] * 3)
        self.assertEqual(self.ask("begin", host="elsewhere.example")[0], 421)  # a site that points its own name at this machine

    def test_folders_that_cannot_be(self):
        for paths in ([], ["relative"], [str(self.home)], ["/"], [str(self.home / "gone")], [str(self.home / "Work"), str(self.home / "Work/Client")], [str(self.home / ".local/share")]):
            with self.subTest(paths=paths), self.assertRaises(AppError):
                (self.home / ".local/share").mkdir(parents=True, exist_ok=True)
                make_config([{"path": path} for path in paths], self.places, 8340)

    def test_two_folders_of_the_same_name_and_what_may_be_done(self):
        (self.home / "Work/Documents").mkdir()
        made = make_config([{"path": str(self.home / "Documents"), "writable": True, "read": True}, {"path": str(self.home / "Work/Documents")}], self.places, 8340)
        self.assertEqual([(root["id"], root["writable"], root["index_content"]) for root in made["roots"]], [("documents", True, True), ("documents-2", False, False)])

    def test_what_does_not_start_leaves_nothing_behind(self):
        def broken():
            raise AppError(503, "not_started", "Loci could not be started: {reason}", reason="no")
        self.setup.start = broken
        body = {"folders": [{"path": str(self.home / "Documents")}]}
        self.assertEqual(self.ask("finish", body)[0], 503)
        self.assertFalse(self.places.config.exists())
        self.setup.start = self.start
        self.assertEqual(self.ask("finish", body)[0], 200)
        self.assertEqual(self.places.config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.ask("finish", body)[0], 409)  # once


class MacTests(unittest.TestCase):
    """As far as this can be looked at without a Mac."""

    def test_what_the_system_is_told_to_keep_running(self):
        with tempfile.TemporaryDirectory() as place, mock.patch("loci.setup.MAC", True), mock.patch("loci.setup.WINDOWS", False):
            places = Places(Path(place))
            self.assertEqual(places.config, Path(place) / "Library/Application Support/Loci/settings/config.json")
            told = plistlib.loads(plistlib.dumps(desktop.agent(places, "/Applications/Loci.app/Contents/Resources/python/bin/python3")))
            self.assertEqual(told["ProgramArguments"][1:], ["-P", "-m", "loci", "--config", str(places.config)])
            self.assertTrue((Path(told["EnvironmentVariables"]["PYTHONPATH"]) / "loci/__main__.py").is_file())
            self.assertEqual((told["RunAtLoad"], told["Umask"]), (True, 0o077))


class WalkTests(SetupCase):
    def test_from_the_first_question_until_logged_in(self):
        browser = Browser()
        self.addCleanup(browser.close)
        browser.viewport(1100, 820, False)
        browser.navigate(self.address)
        browser.wait("document.querySelectorAll('#folders li').length === 3")
        browser.screenshot(ARTIFACTS / "setup-1.png")
        following = "document.querySelector('#next').click()"
        browser.evaluate(following)
        browser.evaluate("document.querySelector('#more').click()")
        browser.wait("document.querySelectorAll('#walk-list li').length === 4")
        browser.evaluate("[...document.querySelectorAll('#walk-list button')].at(-1).click()")
        browser.wait("document.querySelector('#walk-place').textContent.endsWith('/Work')")
        browser.evaluate("document.querySelector('#walk-choose').click()")
        browser.wait("document.querySelectorAll('#folders li').length === 4")
        browser.screenshot(ARTIFACTS / "setup-2.png")
        browser.evaluate(following)
        browser.screenshot(ARTIFACTS / "setup-3.png")
        browser.evaluate(following)
        browser.wait("document.querySelectorAll('#summary li').length === 3")
        browser.screenshot(ARTIFACTS / "setup-4.png")
        browser.evaluate(following)
        browser.wait("document.querySelector('#door-dialog')?.open && !document.querySelector('#door-name').readOnly")
        browser.screenshot(ARTIFACTS / "setup-5.png")
        browser.evaluate("""(() => { const set = (selector, value) => { const box = document.querySelector(selector); box.value = value; box.dispatchEvent(new Event('input', {bubbles: true})); };
            set('#door-name', 'Trial'); document.querySelectorAll('#door-dialog input[type=password]').forEach(box => { box.value = 'a long trial sentence'; }); document.querySelector('#door-dialog form').requestSubmit(); })()""")
        browser.wait("!document.querySelector('#door-dialog').open && document.querySelectorAll('.file-card').length === 3")
        browser.screenshot(ARTIFACTS / "setup-6.png")
        browser.navigate(browser.evaluate("location.origin") + "/")  # and the login stays
        browser.wait("document.querySelectorAll('.file-card').length === 3")
        self.assertEqual([root.label for root in load_config(self.places.config).roots.values()], ["Documents", "Pictures", "Work"])


if __name__ == "__main__":
    unittest.main()
