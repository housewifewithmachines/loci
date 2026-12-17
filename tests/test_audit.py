"""What the readers of the security audit found, each done as they described it."""

from __future__ import annotations

import contextlib
import email.message
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zipfile

from test_agents import AgentCase
from helpers import Installation
from loci import thumbnailer
from loci.docx import read_docx
from loci.errors import AppError, Conflict
from loci.system import WINDOWS
from loci.web import Parameters
from loci.figures import figures
from loci.ledger import Ledger
from loci.setup import Places, Setup, serve
from loci.system import LINUX


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class WizardTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name)
        self.setup = Setup(Places(self.home), lambda: None)
        self.server, self.address = serve(self.setup)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_it_gives_its_own_pages_and_no_other_file(self):
        own = self.home / "diary.txt"
        own.write_text("mine")
        port = self.server.server_address[1]
        for path in (f"/static/{own}", f"/static//{own}", "/static//etc/passwd", "/static/../setup.py", "/static/%2e%2e/setup.py", "/static/", "/static"):
            with self.subTest(path=path), socket.create_connection(("127.0.0.1", port)) as line:
                line.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode())
                answer = b""
                while piece := line.recv(65536):
                    answer += piece
                self.assertEqual(answer.split()[1], b"404")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/setup.js") as answer:
            self.assertEqual((answer.status, answer.headers["Content-Type"]), (200, "text/javascript"))

    @unittest.skipUnless(LINUX, "what other people on the same machine can see")
    def test_the_key_is_not_where_others_can_read_it(self):
        seen = []
        from loci import setup
        with mock.patch.object(setup, "WINDOW", ("/bin/true",)), mock.patch.object(setup.subprocess, "Popen", lambda command, **more: seen.append(command)), \
                mock.patch.object(setup.subprocess, "run", lambda command, **more: (seen.append(command), mock.Mock(returncode=0))[1]):
            setup.show(self.address)
        with mock.patch.object(setup, "WINDOW", ()), mock.patch.object(setup.shutil, "which", lambda name: f"/usr/bin/{name}"), \
                mock.patch.object(setup.subprocess, "run", lambda command, **more: seen.append(command)), mock.patch.object(setup.Path, "home", lambda: self.home):
            setup.show(self.address)
        self.assertGreaterEqual(len(seen), 2)
        self.assertNotIn(self.setup.key, json.dumps(seen))
        page = next(self.home.glob("*.html"))
        self.assertEqual(page.stat().st_mode & 0o777, 0o600)
        self.assertIn(self.setup.key, page.read_text())


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    def link(self, name, content, **more):
        (self.root / name).write_bytes(content)
        return self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": name, "hours": 1, **more})[1]["token"]

    def part(self, token, wanted):
        return self.installation.request("GET", f"/s/{token}/download", headers={"Range": wanted}, authenticated=False)[0]

    def test_the_limit_of_a_link_also_counts_what_is_fetched_in_parts(self):
        token = self.link("film.bin", b"x" * 100_000, max_downloads=2)
        self.assertEqual(self.part(token, "bytes=0-0"), 206)
        answers = [self.part(token, "bytes=1-") for _ in range(12)]
        self.assertLessEqual(answers.count(206), 5)
        self.assertEqual(answers[-1], 410)

    def test_a_film_can_still_be_watched_in_pieces(self):
        token = self.link("film.bin", b"x" * 100_000, max_downloads=1)
        self.assertEqual([self.part(token, f"bytes={start}-{start + 9_999}") for start in range(0, 100_000, 10_000)], [206] * 10)
        self.assertEqual(self.part(token, "bytes=50000-"), 206)  # and wound back once

    def test_a_body_that_is_announced_otherwise_does_not_become_the_next_request(self):
        for extra in ("Transfer-Encoding: chunked", "Content-Length: 5\r\nContent-Length: 60"):
            with self.subTest(extra=extra), socket.create_connection(("127.0.0.1", self.installation.port)) as line:
                line.settimeout(3)
                inner = f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{self.installation.port}\r\n\r\n"
                line.sendall(f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{self.installation.port}\r\n{extra}\r\n\r\n{inner}".encode())
                answer = b""
                try:
                    while piece := line.recv(65536):
                        answer += piece
                except TimeoutError:
                    pass
                self.assertEqual((answer.count(b"HTTP/1.1 "), answer.split()[1]), (1, b"400"))

    def test_a_large_version_is_refused_before_it_is_read(self):
        (self.root / "big.txt").write_bytes(b"x" * 1000)
        store = self.installation.application.store
        operations = self.installation.application.desk(self.installation.application.accounts.owner()).operations
        with operations.lock:
            operations._keep_version(*operations.fs.path("test", "big.txt"))
        version = self.installation.json("GET", "/api/v1/versions?root=test&path=big.txt")[1]["entries"][0]["id"]
        store.connection.execute("UPDATE versions SET size=?", (3 * 1024**3,))
        with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("it was read")):
            answer = self.installation.json("POST", "/api/v1/versions/restore", {"root": "test", "path": "big.txt", "id": version, "expected_hash": hashlib.sha256(b"x" * 1000).hexdigest()})
        self.assertEqual(answer[0], 413)

    def test_a_name_from_elsewhere_does_not_climb_out_of_a_zip(self):
        (self.root / "Folder").mkdir()
        (self.root / "Folder" / "..\\..\\start.bat").write_text("x")
        names = zipfile.ZipFile(io.BytesIO(self.installation.request("GET", "/api/v1/folder.zip?root=test&path=Folder")[2])).namelist()
        self.assertFalse([name for name in names if "\\" in name])

    def test_whatever_is_a_page_is_only_given_as_a_download(self):
        for name in ("a.shtml", "a.xht", "a.svgz", "a.xsl", "a.mathml"):
            (self.root / name).write_text("<b>x</b>")
            _, headers, _ = self.installation.request("GET", f"/api/v1/preview?root=test&path={name}")
            with self.subTest(name=name):
                self.assertTrue(headers["Content-Disposition"].startswith("attachment"), headers["Content-Type"])


class SelectionTests(unittest.TestCase):
    def test_two_of_one_name_are_refused_before_anything_moves(self):
        installation = Installation()
        self.addCleanup(installation.close)
        root = installation.root
        for name in ("a/x.txt", "b/X.txt", "c/keep.txt"):
            (root / name).parent.mkdir()
            (root / name).write_text(name)
        for action in ("move", "copy"):
            items = [{"root": "test", "path": path} for path in ("a/x.txt", "b/X.txt")]
            self.assertEqual(installation.json("POST", f"/api/v1/{action}", {"items": items, "root": "test", "destination": "c"})[0], 409)
            self.assertEqual(installation.json("POST", f"/api/v1/{action}", {"items": [{"root": "test", "path": "a"}, items[0]], "root": "test", "destination": "c"})[0], 409)
            self.assertTrue((root / "a/x.txt").exists() and (root / "b/X.txt").exists())
            self.assertEqual([path.name for path in (root / "c").iterdir()], ["keep.txt"])
        self.assertEqual(installation.json("POST", "/api/v1/move", {"items": items, "root": "test", "destination": "c", "conflict": "keep"})[0], 200)
        self.assertEqual(len(list((root / "c").iterdir())), 3)


class HeavyTests(unittest.TestCase):
    def test_a_text_full_of_half_pictures_costs_no_time(self):
        for text in ("![" * 300_000, "![a](" * 100_000, "![a](<" * 100_000, "![a](b " * 100_000):
            start = time.monotonic()
            figures(mock.Mock(read_bytes=mock.Mock(side_effect=AppError(404, "x", "x"))), "test", "a.md", text)
            self.assertLess(time.monotonic() - start, 2, text[:8])

    def test_a_small_document_of_a_million_parts_is_refused(self):
        parts = b"".join(b'<w:p w:x="%s"/>' % os.urandom(3).hex().encode() for _ in range(700_000))
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", b'<w:document xmlns:w="' + W.encode() + b'"><w:body>' + parts + b"</w:body></w:document>")
            archive.writestr("[Content_Types].xml", "<Types/>")
        with self.assertRaises(AppError) as caught:
            read_docx(content.getvalue())
        self.assertIn(caught.exception.status, {413, 415, 422})

    def test_one_file_that_is_too_much_does_not_end_the_index(self):
        installation = Installation()
        self.addCleanup(installation.close)
        from loci import index
        (installation.root / "good.txt").write_text("a dragon")
        (installation.root / "bad.txt").write_text("a dragon")
        real = index.text_of
        with mock.patch.object(index, "text_of", lambda path, *more: (_ for _ in ()).throw(MemoryError()) if str(path).endswith("bad.txt") else real(path, *more)):
            installation.finished_index("dragon", 1)
        self.assertTrue(installation.application.index.thread.is_alive())

    def test_the_day_of_a_photo_is_asked_of_the_helper(self):
        """SECURITY.md: no decoder in the process that holds everything."""
        from PIL import Image
        installation = Installation()
        self.addCleanup(installation.close)
        notes = Image.Exif()
        notes[0x0132] = "2021:05:06 10:00:00"
        Image.new("RGB", (40, 40)).save(installation.root / "beach.jpg", exif=notes)
        with mock.patch("PIL.Image.open", side_effect=AssertionError("opened here")):
            installation.finished_index("beach", 1)
        installation.application.index.request()
        deadline = time.monotonic() + 10
        days = lambda: [row[0] for row in installation.application.index.reader.execute("SELECT day FROM taken")]  # noqa: E731
        while time.monotonic() < deadline and "2021-05-06" not in days():
            time.sleep(.1)
        self.assertIn("2021-05-06", days())

    @unittest.skipUnless(LINUX, "Landlock")
    def test_a_helper_that_cannot_be_shut_off_does_not_start(self):
        with tempfile.TemporaryDirectory() as place, mock.patch.object(thumbnailer, "confined", lambda _folder: False), mock.patch.object(thumbnailer, "modest"), \
                mock.patch.object(sys, "argv", ["thumbnailer", place]), mock.patch.object(thumbnailer.socket, "socket", side_effect=AssertionError("it went on")):
            self.assertNotEqual(thumbnailer.main(), 0)


@unittest.skipUnless(hasattr(socket, "AF_UNIX"), "the log of agents speaks to its witness over a Unix socket")
class AgentTests(unittest.TestCase):
    def test_of_a_folder_with_names_only_an_agent_gets_names(self):
        installation = Installation(own_login=True, log_password="a long sentence for the log")
        self.addCleanup(installation.close)
        (installation.root / "Team/Private").mkdir(parents=True)
        (installation.root / "Team/Private/contract.md").write_text("only for us")
        (installation.root / "Team/open.md").write_text("for all")
        application = installation.application
        key = installation.agent("Helper", ("Team", True))[1]
        ask = lambda name, body: installation.json("POST", f"/api/agent/v1/{name}", body, headers={"Authorization": f"Bearer {key}"}, authenticated=False)  # noqa: E731
        place = ask("places", {})[1]["places"][0]["place"]
        application.reading.choose("test", "Team/Private", "names")
        self.assertEqual(ask("read", {"place": place, "path": "open.md"})[0], 200)
        self.assertIn("contract.md", json.dumps(ask("list", {"place": place, "path": "Private"})[1]))
        for name, more in (("read", {}), ("file", {}), ("write", {"text": "x", "expected": hashlib.sha256(b"only for us").hexdigest()})):
            with self.subTest(name=name):
                self.assertEqual(ask(name, {"place": place, "path": "Private/contract.md", **more})[0], 403)
        self.assertEqual(ask("move", {"place": place, "path": "Private/contract.md", "to": ""})[0], 403)  # or it could be read there
        self.assertEqual((installation.root / "Team/Private/contract.md").read_text(), "only for us")


class OthersTests(unittest.TestCase):
    def test_what_others_have_does_not_change_what_i_find(self):
        """The mark that a file has to reach came from the best file of everyone."""
        from model_world import FakeModel
        from loci.meaning import wait_until_done
        model = FakeModel()
        self.addCleanup(model.close)
        with tempfile.TemporaryDirectory() as elsewhere:
            installation = Installation(models=[{"id": "fake", "label": "Trial", "address": model.address}], more_roots={"other": Path(elsewhere)})
            self.addCleanup(installation.close)
            (installation.root / "mine.txt").write_text("Our puppy wags all day.")
            (installation.root / "bill.txt").write_text("The invoice is twenty euro.")
            installation.finished_index("puppy", 1)
            installation.json("POST", "/api/v1/meaning", {"action": "on", "id": "fake"})
            meaning = installation.application.meaning
            wait_until_done(meaning)
            from loci.query import parse
            scope = installation.application.fs.roots["test"]

            def mine():
                return [[(hit["path"], round(hit["height"], 3)) for hit in group] for group in meaning.search("dog", parse("dog"), [(scope, "")], False)]

            before, seen = mine(), []
            real = meaning._within
            with mock.patch.object(meaning, "_within", lambda *asked: seen.append(real(*asked)) or seen[-1]):
                (Path(elsewhere) / "theirs.txt").write_text("dog dog dog")
                installation.application.index.request()
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and not installation.json("GET", "/api/v1/search?q=theirs")[1]["entries"]:
                    time.sleep(.1)
                wait_until_done(meaning)
                self.assertEqual(mine(), before)
            self.assertIsNotNone(seen[-1])  # what others have was not looked at

    def test_a_hidden_file_does_not_set_the_bar_of_what_i_find(self):
        """A dot-named text that fits better raised the bar (NEAR_BEST of the best) and then was not shown itself."""
        from model_world import FakeModel
        from loci.meaning import wait_until_done
        from loci.query import parse
        model = FakeModel()
        self.addCleanup(model.close)
        installation = Installation(models=[{"id": "fake", "label": "Trial", "address": model.address}], own_login=True)
        self.addCleanup(installation.close)
        (installation.root / "Noor/.old").mkdir(parents=True)
        (installation.root / "Noor/mixed.txt").write_text("The dog and the bill.")
        (installation.root / "Noor/.old/dog.txt").write_text("dog puppy wags barks")
        installation.finished_index("bill", 1)
        application = installation.application
        application.meaning.switch_on("fake")
        wait_until_done(application.meaning)
        identifier = application.accounts.save({"name": "Noor", "scopes": [{"root": "test", "folder": "Noor"}]}, application.fs)
        places = [(scope, scope.folder) for scope in application.desk(application.accounts.user(identifier)).scopes]
        found = lambda hidden: [hit["path"] for group in application.meaning.search("dog", parse("dog"), places, hidden) for hit in group]  # noqa: E731
        self.assertEqual((found(False), found(True)), (["Noor/mixed.txt"], ["Noor/.old/dog.txt"]))

    def test_a_folder_keeps_its_name_while_it_is_given_to_someone(self):
        installation = Installation(own_login=True)
        self.addCleanup(installation.close)
        (installation.root / "A/x").mkdir(parents=True)
        application = installation.application
        filesystem, accounts = application.fs, application.accounts
        real, tried = accounts._chosen, []

        def slow(items, fs):
            found = real(items, fs)
            renaming = threading.Thread(target=lambda: tried.append(self._rename(application)))
            renaming.start()
            renaming.join(.5)  # it has to wait until the place is written down
            self.assertEqual(tried, [])
            self.addCleanup(renaming.join)
            return found

        with mock.patch.object(accounts, "_chosen", slow):
            accounts.save({"name": "B", "scopes": [{"root": "test", "folder": "A/x"}]}, filesystem)
        deadline = time.monotonic() + 5
        while not tried and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertEqual(tried, [409])
        self.assertTrue((installation.root / "A/x").is_dir())

    @staticmethod
    def _rename(application):
        try:
            application.desk(application.accounts.owner()).operations.rename("test", "A/x", "y")
            return 200
        except AppError as error:
            return error.status


@unittest.skipUnless(hasattr(os, "O_DIRECTORY"), "the ledger syncs its folder, which Windows cannot open")
class LogTests(unittest.TestCase):
    def test_a_disk_that_fails_at_the_last_moment_does_not_look_like_tampering(self):
        with tempfile.TemporaryDirectory() as place:
            ledger = Ledger(Path(place) / "log")
            ledger.create("a long sentence for the log")
            ledger.add({"a": 1})
            real, calls = os.fsync, []

            def failing(descriptor):
                calls.append(descriptor)
                if len(calls) == 1:
                    raise OSError(28, "No space left on device")
                return real(descriptor)

            with mock.patch("os.fsync", failing), self.assertRaises(OSError):
                ledger.add({"a": 2})
            ledger.add({"a": 3})
            self.assertIsNone(ledger.check().get("broken"))


class SecondReadingTests(unittest.TestCase):
    """Found when the repairs of the first reading were read."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    def test_the_limit_of_a_link_counts_what_is_sent_and_not_what_is_asked(self):
        (self.root / "film.bin").write_bytes(b"x" * 50_000)
        token = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "film.bin", "hours": 1, "max_downloads": 1})[1]["token"]
        fetch = lambda **headers: self.installation.request("GET", f"/s/{token}/download", headers={key.replace("_", "-"): value for key, value in headers.items()}, authenticated=False)  # noqa: E731
        self.assertEqual(fetch()[0], 200)
        whole = [answer for _ in range(8) if len(answer := fetch(Range="bytes=1-1", If_Range="0")[2]) >= 50_000]
        self.assertEqual(len(whole), 0)

    def test_many_parts_at_once_stay_within_the_allowance(self):
        sharing = self.installation.application.sharing
        (self.root / "film.bin").write_bytes(b"x" * 1000)
        token = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "film.bin", "hours": 1, "max_downloads": 1})[1]["token"]
        sharing._count(token, "", 1000)
        refused, begin = [], threading.Barrier(8)

        def fetch():
            begin.wait()
            try:
                sharing._count(token, "bytes=1-", 1000)
            except AppError:
                refused.append(1)

        threads = [threading.Thread(target=fetch) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(refused), 7)
        self.assertGreaterEqual(sharing.counted[token][1], 0)

    def test_a_length_that_is_no_number_ends_the_connection(self):
        for length in ("+5", "-1", "0x10", "5 5", "\u0665", ""):
            with self.subTest(length=length), socket.create_connection(("127.0.0.1", self.installation.port)) as line:
                line.settimeout(3)
                inner = f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{self.installation.port}\r\n\r\n"
                line.sendall(f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{self.installation.port}\r\nContent-Length: {length}\r\n\r\n{inner}".encode())
                answer = b""
                try:
                    while piece := line.recv(65536):
                        answer += piece
                except TimeoutError:
                    pass
                self.assertEqual(answer.count(b"HTTP/1.1 "), 1)

    def test_guessing_at_links_that_do_not_exist_is_not_remembered(self):
        throttle = self.installation.application.sharing.throttle
        for number in range(30):
            self.installation.request("POST", f"/s/{number:043d}/open", {"password": "x"}, headers={"X-Loci-Request": "fetch"}, authenticated=False)
        self.assertEqual(len(throttle.stamps), 0)

    def test_a_flood_of_names_stays_within_bounds(self):
        from loci.throttle import MOST, Throttle
        throttle = Throttle(3, 60, "x", "x")
        start = time.monotonic()
        for number in range(3 * MOST):
            with contextlib.suppress(AppError):  # when it is full of names that are held back, a new one waits
                throttle.take(str(number))
        self.assertLess(time.monotonic() - start, 3)
        self.assertLessEqual(len(throttle.stamps), MOST + 1)

    def test_a_text_of_nothing_but_lines_is_refused_before_it_is_built(self):
        (self.root / "a.txt").write_bytes(b"\n" * 1_500_000)
        (self.root / "a.md").write_bytes(b"\n" * 1_500_000)
        for name in ("a.txt", "a.md"):
            self.assertEqual(self.installation.json("GET", f"/api/v1/document?root=test&path={name}")[0], 413)

    def test_markdown_made_to_be_slow(self):
        from loci.markdown import markdown_to_document
        for text in ("](http://" * 100_000, "**a " * 50_000, "_a " * 50_000, "# " + " " * 100_000 + "x", "~~a " * 50_000):
            start = time.monotonic()
            markdown_to_document(text.encode())
            self.assertLess(time.monotonic() - start, 7, text[:8])

    def test_a_document_as_deep_as_a_well_does_not_end_the_index(self):
        from loci.odt import new_odt
        from loci.model import block, inline
        old = zipfile.ZipFile(io.BytesIO(new_odt({"schema": 1, "blocks": [block(children=[inline("XX")])]})))
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            for item in old.infolist():
                data = old.read(item)
                if item.filename == "content.xml":
                    data = data.replace(b"XX", b"<text:span>" * 3000 + b"X" + b"</text:span>" * 3000)
                archive.writestr(item, data)
        (self.root / "deep.odt").write_bytes(content.getvalue())
        (self.root / "good.txt").write_text("a dragon")
        self.installation.finished_index("dragon", 1)
        self.assertTrue(self.installation.application.index.thread.is_alive())
        self.assertEqual(self.installation.json("GET", "/api/v1/document?root=test&path=deep.odt")[0], 415)

    def test_what_lies_in_the_trash_of_a_secret_folder_is_secret_as_well(self):
        (self.root / "Work/Closed").mkdir(parents=True)
        (self.root / "Work/Closed/letter.txt").write_text("x")
        self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "Work/Closed/letter.txt"}]})
        identifier = self.installation.json("GET", "/api/v1/trash")[1]["entries"][0]["id"]
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0]["secret"] = ["Work/Closed"]
        self.installation.config_path.write_text(json.dumps(told))
        self.installation.restart()
        self.assertEqual(self.installation.json("GET", "/api/v1/trash")[1]["entries"], [])
        self.assertEqual(self.installation.json("POST", "/api/v1/restore", {"id": identifier})[0], 404)

    def test_a_secret_holds_for_both_ways_to_write_an_accent(self):
        from loci.config import load_config
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0]["secret"] = ["Fianc\u00e9", "**/Caf\u0065\u0301"]
        self.installation.config_path.write_text(json.dumps(told))
        root = load_config(self.installation.config_path).roots["test"]
        self.assertTrue(root.keeps_secret("Fiance\u0301/x") and root.keeps_secret("FIANC\u00c9") and root.keeps_secret("a/caf\u00e9/b"))
        told["roots"][0]["secret"] = ["a\\b"]
        self.installation.config_path.write_text(json.dumps(told))
        with self.assertRaises(ValueError):
            load_config(self.installation.config_path)

    def test_a_folder_that_was_just_given_to_someone_is_not_moved_away(self):
        (self.root / "A/x").mkdir(parents=True)
        (self.root / "B").mkdir()
        operations = self.installation.application.desk(self.installation.application.accounts.owner()).operations
        real, given = operations.fs.claimed, []
        operations.fs.claimed = lambda: [("test", "A/x")] if given else (given.append(1), real())[1]  # given between looking and moving
        with self.assertRaises(AppError):
            operations.transfer([{"root": "test", "path": "A/x"}], "test", "B", copy=False, keep_both=False)
        self.assertTrue((self.root / "A/x").is_dir())

    def test_someone_else_at_this_address_is_not_taken_for_loci(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from loci import setup, version

        class Pretender(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"ok": True, "version": version(), "roots": 1, "proof": "0" * 64}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Pretender)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        address = f"http://127.0.0.1:{server.server_address[1]}"
        self.assertFalse(setup.answers(address, "a key only this person can read", .5))
        self.assertFalse(setup.answers(address, "", .5))  # without a key nothing is taken for Loci

    def test_a_configuration_without_a_key_gets_one(self):
        from loci import setup
        with tempfile.TemporaryDirectory() as home:
            places = Places(Path(home))
            places.config.parent.mkdir(parents=True)
            places.config.write_text(json.dumps({"schema": 1, "listen": {"port": 1}}))
            with mock.patch.object(setup, "Places", lambda: places), mock.patch.object(setup, "answers", return_value=True), mock.patch.object(setup, "show"):
                setup.main([])
            self.assertGreater(len(json.loads(places.config.read_text())["start_key"]), 30)
            if not WINDOWS:  # there rights are no mode bits
                self.assertEqual(places.config.stat().st_mode & 0o777, 0o600)


class LeftBehindTests(unittest.TestCase):
    """What was thrown away, closed or switched off, and was still there."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    def save(self, path, text):
        data = self.installation.json("GET", f"/api/v1/document?root=test&path={path}")[1]
        return self.installation.json("PUT", "/api/v1/document", {"root": "test", "path": path, "expected_hash": data["sha256"], "document": {"schema": 1, "blocks": [{"type": "paragraph", "children": [{"text": text}]}]}})

    def versions(self, path):
        return self.installation.json("GET", f"/api/v1/versions?root=test&path={path}")[1].get("entries", [])

    def test_versions_go_with_their_file_and_not_to_the_next_of_that_name(self):
        (self.root / "Folder").mkdir()
        (self.root / "Folder/letter.txt").write_text("the old secret")
        self.assertEqual(self.save("Folder/letter.txt", "newer")[0], 200)
        self.assertEqual(len(self.versions("Folder/letter.txt")), 1)
        thrown = self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "Folder"}]})[1]
        (self.root / "Folder").mkdir()
        (self.root / "Folder/letter.txt").write_text("someone else's")
        self.assertEqual(self.versions("Folder/letter.txt"), [])
        (self.root / "Folder/letter.txt").unlink()
        (self.root / "Folder").rmdir()
        self.assertEqual(self.installation.json("POST", "/api/v1/undo", {"id": thrown["undo"]})[0], 200)
        self.assertEqual(len(self.versions("Folder/letter.txt")), 1)  # and they come back with it
        identifier = self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "Folder"}]})[1]["entries"][0]
        (self.root / "Folder").mkdir()
        (self.root / "Folder/letter.txt").write_text("someone else's")
        self.assertEqual(self.save("Folder/letter.txt", "mine")[0], 200)
        self.assertEqual(self.installation.json("POST", "/api/v1/delete-trash", {"id": identifier})[0], 200)
        self.assertEqual(len(self.versions("Folder/letter.txt")), 1)
        kept = [path.read_bytes() for path in self.installation.application.store.objects.iterdir()]
        self.assertEqual(kept, [b"someone else's"])

    def test_one_file_can_be_secret_or_kept_out_and_then_is_not_read(self):
        for name in ("passwords.txt", "Folder/passwords.txt", "out.txt", "open.txt"):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text("dragon " + name)
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0] |= {"secret": ["**/passwords.txt"], "exclude": ["out.txt"]}
        self.installation.config_path.write_text(json.dumps(told))
        self.installation.restart()
        self.installation.finished_index("dragon", 1)
        rows = self.installation.application.index.reader.execute("SELECT path FROM entries WHERE is_dir=0").fetchall()
        self.assertEqual([row["path"] for row in rows], ["open.txt"])

    def test_what_was_closed_in_the_configuration_is_gone_before_the_first_question(self):
        from loci.index import SearchIndex
        (self.root / "a.txt").write_text("dragon")
        self.installation.finished_index("dragon", 1)
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0]["indexed"] = False
        self.installation.config_path.write_text(json.dumps(told))
        with mock.patch.object(SearchIndex, "_work", lambda _self: None):  # the rounds have not begun
            self.installation.restart()
            self.assertEqual(self.installation.json("GET", "/api/v1/search?q=dragon")[1]["entries"], [])

    def test_after_switching_off_the_next_piece_does_not_go(self):
        from loci.meaning import Meaning
        sent = []
        active = {"size": 3}
        meaning = mock.Mock(active=active)
        meaning.index.reader.execute.return_value.fetchone.return_value = {"content": "words " * 20_000}
        meaning.index.lock = threading.Lock()

        def vectors(_kind, items, size=None):
            sent.append(len(items))
            meaning.active = None  # the owner switches it off while this one is on its way
            return [[1.0, 0.0, 0.0]] * len(items)

        self.assertEqual(Meaning._text(meaning, mock.Mock(vectors=vectors), {"id": 1, "name": "a"}, active), [])
        self.assertEqual(len(sent), 1)

    def test_a_number_without_end_is_no_answer(self):
        from loci.models import _direction
        self.assertTrue(_direction([1, 0.5], 2))
        for number in (10**400, float("inf"), float("nan"), True, "1", None):
            self.assertFalse(_direction([number, 1.0], 2))


class RightFileTests(unittest.TestCase):
    """Moving, undoing and throwing away are about a file, and not about a name that another file can get."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root
        for folder in ("Here", "There"):
            (self.root / folder).mkdir()
        (self.root / "Here/a.txt").write_text("mine")
        self.operations = self.installation.application.desk(self.installation.application.accounts.owner()).operations

    def move(self):
        return self.operations.transfer([{"root": "test", "path": "Here/a.txt"}], "test", "There", copy=False, keep_both=False)

    def replace(self, path, text="another"):
        (self.root / path).rename(self.root / f"{path}.old")
        (self.root / path).write_text(text)

    def test_a_file_that_took_the_name_in_between_is_not_moved(self):
        real = self.operations.fs.folder

        def folder(*arguments):
            found = real(*arguments)
            self.replace("Here/a.txt")  # someone else, just after it was looked at
            return found

        with mock.patch.object(self.operations.fs, "folder", folder), self.assertRaises(AppError):
            self.move()
        self.assertEqual((self.root / "Here/a.txt").read_text(), "another")
        self.assertEqual(list((self.root / "There").iterdir()), [])

    def test_undo_leaves_another_file_alone(self):
        undo = self.move()["undo"]
        self.replace("There/a.txt")
        with self.assertRaises(AppError):
            self.operations.undo(undo)
        self.assertEqual((self.root / "There/a.txt").read_text(), "another")
        made = self.operations.mkdir("test", "", "New")["undo"]
        self.replace_folder("New")
        with self.assertRaises(AppError):
            self.operations.undo(made)
        self.assertTrue((self.root / "New/keep.txt").exists())

    def replace_folder(self, name):
        (self.root / name).rename(self.root / f"{name} old")
        (self.root / name).mkdir()
        (self.root / name / "keep.txt").write_text("x")

    def test_a_move_can_be_undone_after_it_was_edited_here(self):
        undo = self.move()["undo"]
        data = self.operations.load_document("test", "There/a.txt")
        self.operations.save_document({"root": "test", "path": "There/a.txt", "expected_hash": data["sha256"], "document": {"schema": 1, "blocks": [{"type": "paragraph", "children": [{"text": "better"}]}]}})
        self.operations.undo(undo)
        self.assertEqual((self.root / "Here/a.txt").read_text(), "better")

    def test_a_power_cut_after_throwing_away_gives_nobody_the_next_file(self):
        token = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "Here/a.txt", "hours": 1})[1]["token"]
        data = self.operations.load_document("test", "Here/a.txt")
        self.operations.save_document({"root": "test", "path": "Here/a.txt", "expected_hash": data["sha256"], "document": {"schema": 1, "blocks": [{"type": "paragraph", "children": [{"text": "second"}]}]}})
        with mock.patch.object(self.operations.store, "move_versions", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.operations.trash([{"root": "test", "path": "Here/a.txt"}])
        (self.root / "Here/a.txt").write_text("the next one")
        self.installation.restart()
        self.assertEqual(self.installation.json("GET", f"/s/{token}/info", authenticated=False)[0], 404)
        self.assertEqual(self.installation.json("GET", "/api/v1/versions?root=test&path=Here/a.txt")[1]["entries"], [])

    def test_the_label_of_a_place_is_no_path_in_a_zip(self):
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0]["label"] = "../../elsewhere"
        self.installation.config_path.write_text(json.dumps(told))
        self.installation.restart()
        names = zipfile.ZipFile(io.BytesIO(self.installation.request("GET", "/api/v1/folder.zip?root=test&path=")[2])).namelist()
        self.assertFalse([name for name in names if ".." in name.split("/")])


class ThirdReadingTests(unittest.TestCase):
    """Where two parts of Loci thought differently about the same thing, and what a power cut left half done."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    def configure(self, **more):
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0] |= more
        self.installation.config_path.write_text(json.dumps(told))
        self.installation.restart()

    @property
    def operations(self):
        return self.installation.application.desk(self.installation.application.accounts.owner()).operations

    def test_nothing_new_gets_a_secret_name_and_nothing_secret_is_replaced(self):
        (self.root / "id_rsa").write_text("the real one")
        (self.root / "kept.txt").write_text("of another program")
        (self.root / "a.txt").write_text("a")
        self.configure(secret=["**/id_rsa"], mirror=["kept.txt"])
        for name in ("id_rsa", "kept.txt"):
            answer = self.installation.request("POST", f"/api/v1/upload?root=test&path=&name={name}&conflict=replace", b"mine", headers={"Content-Type": "application/octet-stream"})
            self.assertIn(answer[0], {403, 409})
        self.assertEqual((self.root / "id_rsa").read_text(), "the real one")
        self.assertEqual((self.root / "kept.txt").read_text(), "of another program")
        (self.root / "id_rsa").unlink()
        self.assertEqual(self.installation.json("POST", "/api/v1/folders", {"root": "test", "path": "", "name": "id_rsa"})[0], 409)
        self.assertEqual(self.installation.json("POST", "/api/v1/rename", {"root": "test", "path": "a.txt", "name": "id_rsa"})[0], 409)

    def test_a_folder_above_a_secret_one_stays_where_it_is(self):
        (self.root / "Work/Private").mkdir(parents=True)
        (self.root / "Work/Private/x.txt").write_text("x")
        (self.root / "Else").mkdir()
        self.configure(secret=["Work/Private"])
        self.assertEqual(self.installation.json("POST", "/api/v1/rename", {"root": "test", "path": "Work", "name": "Old"})[0], 409)
        self.assertEqual(self.installation.json("POST", "/api/v1/move", {"items": [{"root": "test", "path": "Work"}], "root": "test", "destination": "Else"})[0], 409)
        self.assertEqual(self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "Work"}]})[0], 409)
        self.assertTrue((self.root / "Work/Private/x.txt").exists())

    def test_a_range_from_the_end_is_only_a_range(self):
        (self.root / "a.bin").write_bytes(b"0123456789")
        token = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "a.bin", "hours": 1})[1]["token"]
        status, _, content = self.installation.request("GET", f"/s/{token}/download", headers={"Range": "bytes=-3"}, authenticated=False)
        self.assertEqual((status, content), (206, b"789"))

    def test_the_key_of_an_agent_goes_to_this_machine_or_over_https(self):
        from loci.agent import Loci, Problem
        for address in ("https://loci.example", "http://127.0.0.1:8340", "http://localhost", "http://[::1]:1"):
            Loci(address, "k")
        for address in ("http://127.0.0.1.loci.example", "http://localhost.example", "http://localhost@evil.example", "http://loci.example", "ftp://localhost", "https://"):
            with self.subTest(address=address), self.assertRaises(Problem):
                Loci(address, "k")

    def test_a_great_many_pictures_cost_neither_time_nor_memory(self):
        for text in ("![" * 8_000_000, "".join(f"![](a{number})" for number in range(600_000))):
            start, looked = time.monotonic(), []
            figures(mock.Mock(read_bytes=lambda *_: looked.append(1) or (_ for _ in ()).throw(AppError(404, "x", "x"))), "test", "a.md", text)
            self.assertLess(time.monotonic() - start, 1.5)
            self.assertLessEqual(len(looked), 20_000)

    def test_what_opens_in_the_editor_can_be_saved_there(self):
        from loci.model import MOST_BLOCKS
        (self.root / "long.txt").write_text("\n".join(f"line {number}" for number in range(MOST_BLOCKS)))
        (self.root / "longer.txt").write_text("\n" * MOST_BLOCKS)
        data = self.installation.json("GET", "/api/v1/document?root=test&path=long.txt")[1]
        answer = self.operations.save_document({"root": "test", "path": "long.txt", "expected_hash": data["sha256"], "document": data["document"]})
        self.assertEqual(answer["sha256"], data["sha256"])
        self.assertEqual(self.installation.json("GET", "/api/v1/document?root=test&path=longer.txt")[0], 413)

    def test_no_answer_of_the_helper_is_not_remembered_as_a_no(self):
        from PIL import Image
        Image.new("RGB", (50, 50)).save(self.root / "a.png")
        thumbnails = self.installation.application.thumbnails
        with mock.patch.object(type(thumbnails.all_helpers[0]), "ask", lambda *_: b""):
            self.assertEqual(self.installation.request("GET", "/api/v1/thumbnail?root=test&path=a.png")[0], 404)
        self.assertEqual(self.installation.request("GET", "/api/v1/thumbnail?root=test&path=a.png")[0], 200)

    def test_a_folder_that_begins_with_a_number_can_be_chosen(self):
        from loci.config import ROOT_ID
        from loci.setup import make_config
        with tempfile.TemporaryDirectory() as home:
            names = ("2024", "3D prints", "_old", "\u65e5\u672c")
            for name in names:
                (Path(home) / name).mkdir()
            made = make_config([{"path": str(Path(home) / name)} for name in names], Places(Path(home)), 8340)
            self.assertTrue(all(ROOT_ID.match(root["id"]) for root in made["roots"]), made["roots"])

    def test_one_person_keeps_only_a_few_selections_waiting(self):
        (self.root / "a.txt").write_text("a")
        for _ in range(30):
            status, chosen = self.installation.json("POST", "/api/v1/selection", {"items": [{"root": "test", "path": "a.txt", "pad": "x" * 100_000}]})
        self.assertEqual(status, 200)
        self.assertLess(len(json.dumps(list(self.installation.application.selections.values()))), 5000)
        self.assertEqual(self.installation.request("GET", f"/api/v1/selection.zip?ticket={chosen['ticket']}")[0], 200)

    def test_a_rename_that_the_database_did_not_hear_of_is_finished_after_a_restart(self):
        (self.root / "Folder").mkdir()
        (self.root / "Folder/a.txt").write_text("one")
        data = self.operations.load_document("test", "Folder/a.txt")
        self.operations.save_document({"root": "test", "path": "Folder/a.txt", "expected_hash": data["sha256"], "document": {"schema": 1, "blocks": [{"type": "paragraph", "children": [{"text": "two"}]}]}})
        self.installation.application.reading.choose("test", "Folder", "none")
        operations = self.operations
        with mock.patch.object(operations.store, "relocate", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            operations.rename("test", "Folder", "New")
        self.assertTrue((self.root / "New").is_dir())
        self.installation.restart()
        self.assertEqual(len(self.installation.json("GET", "/api/v1/versions?root=test&path=New/a.txt")[1]["entries"]), 1)
        self.assertEqual(self.installation.application.reading.level("test", "New"), "none")
        # And one that did not happen is not finished.
        (self.root / "New/a.txt").rename(self.root / "gone.txt")
        with self.assertRaises(AppError):
            self.operations.rename("test", "New", "gone.txt")
        self.assertIsNone(self.installation.application.store.system("moving"))

    def test_what_was_put_back_has_its_versions_also_after_a_power_cut(self):
        (self.root / "a.txt").write_text("one")
        data = self.operations.load_document("test", "a.txt")
        self.operations.save_document({"root": "test", "path": "a.txt", "expected_hash": data["sha256"], "document": {"schema": 1, "blocks": [{"type": "paragraph", "children": [{"text": "two"}]}]}})
        operations = self.operations
        identifier = operations.trash([{"root": "test", "path": "a.txt"}])["entries"][0]
        with mock.patch.object(operations.store, "move_versions", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            operations.restore_trash(identifier)
        self.installation.restart()
        self.assertEqual(len(self.installation.json("GET", "/api/v1/versions?root=test&path=a.txt")[1]["entries"]), 1)

    def test_the_editor_gets_the_hash_of_what_it_was_given(self):
        from loci import operations as module
        (self.root / "a.txt").write_text("mine")
        real = module.text_to_document

        def slowly(content):
            (self.root / "a.txt").write_text("of someone else")  # saved while this one was being read
            return real(content)

        with mock.patch.object(module, "text_to_document", slowly):
            data = self.operations.load_document("test", "a.txt")
        self.assertEqual(data["sha256"], hashlib.sha256(b"mine").hexdigest())

    @unittest.skipUnless(os.path.isdir("/dev/shm") and os.stat("/dev/shm").st_dev != os.stat(tempfile.gettempdir()).st_dev, "needs a second disk")
    def test_the_last_step_of_a_move_is_made_on_the_disk_of_the_target(self):
        from loci.workspace import move_item
        with tempfile.TemporaryDirectory(dir="/dev/shm") as other:
            (self.root / "a.txt").write_text("a")
            target = Path(other) / "a.txt"
            move_item(self.root / "a.txt", target) if move_item.__code__.co_argcount == 2 else move_item(self.root / "a.txt", target, self.root / ".loci-step")
            self.assertEqual((target.read_text(), os.listdir(other)), ("a", ["a.txt"]))

    def test_a_flood_at_the_door_is_refused_and_does_not_wait_inside(self):
        installation = Installation(own_login=True)
        self.addCleanup(installation.close)
        accounts, release = installation.application.accounts, threading.Event()
        with mock.patch.object(hashlib, "scrypt", lambda *_, **__: (release.wait(8), b"x" * 32)[1]):
            answers = []
            threads = [threading.Thread(target=lambda number=number: answers.append(self.status_of(accounts, f"n{number}"))) for number in range(40)]
            for thread in threads:
                thread.start()
            time.sleep(1)
            waiting = sum(thread.is_alive() for thread in threads)
            release.set()
            for thread in threads:
                thread.join()
        self.assertLessEqual(waiting, 10)
        self.assertGreaterEqual(answers.count(429), 30)

    @staticmethod
    def status_of(accounts, name):
        try:
            accounts.sign_in(name, "x", "")
        except AppError as error:
            return error.status

    def test_a_byte_now_and_then_does_not_keep_a_place(self):
        from loci import web
        with mock.patch.object(web, "PATIENCE", 1.5, create=True), mock.patch.object(web, "HEADERS", 1.5, create=True), socket.create_connection(("127.0.0.1", self.installation.port)) as line:
            line.settimeout(10)
            start = time.monotonic()
            try:
                for sign in "GET /health HTTP/1.1 and so on and on and on":
                    line.sendall(sign.encode())
                    time.sleep(.2)
                    line.setblocking(False)
                    with contextlib.suppress(BlockingIOError):
                        if line.recv(1) == b"":
                            break
                    line.setblocking(True)
            except OSError:
                pass
            self.assertLess(time.monotonic() - start, 4)

    @unittest.skipUnless(LINUX, "Landlock")
    def test_the_process_that_prints_can_reach_nothing_else(self):
        from loci import features
        if not features.ready("pdf-print"):
            self.skipTest("nothing that prints")
        diary = self.root / "diary.txt"
        diary.write_text("mine")
        with tempfile.TemporaryDirectory() as scratch:
            script = f"""
import sys, io
sys.argv = ["typeset", {scratch!r}]
from loci import typeset, manuscript
def tried(**_):
    try:
        open({str(diary)!r}); return b"%PDF reached"
    except PermissionError:
        return b"shut off"
manuscript.typeset = tried
sys.stdin = io.TextIOWrapper(io.BytesIO(b"{{}}\\n"))
typeset.main()
"""
            said = subprocess.run([sys.executable, "-c", script], capture_output=True, env={"PATH": "/usr/bin", "PYTHONPATH": str(Path(thumbnailer.__file__).parent.parent)})
        self.assertEqual(said.stdout, b"shut off", said.stderr.decode()[-500:])


class FourthReadingTests(unittest.TestCase):
    """What someone with more than nothing, but not everything, could do; and one file by two roads."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    def test_an_administrator_is_not_the_owner(self):
        from loci.store import OWNER
        self.installation = Installation(own_login=True)
        self.addCleanup(self.installation.close)
        _, admin = self.installation.person("Admin", ("", True), admin=True)
        tried = (("POST", "/api/v1/users/invite", {"id": OWNER}),
                 ("PUT", "/api/v1/users", {"id": OWNER, "name": "taken over", "admin": True, "sharing": True, "disabled": False}),
                 ("POST", "/api/v1/log/create", {"password": "a long password only the administrator knows"}))
        for method, path, body in tried:
            with self.subTest(path=path):
                self.assertEqual(self.installation.json(method, path, body, headers=admin)[0], 403)
        meaning = self.installation.json("GET", "/api/v1/meaning", headers=admin)[1]
        for model in meaning.get("models", meaning.get("entries", [])) or [{"id": "any"}]:
            self.assertEqual(self.installation.json("POST", "/api/v1/meaning", {"action": "on", "id": model.get("id")}, headers=admin)[0], 403)
        owner = self.installation.application.accounts.owner()
        self.assertNotEqual(owner.name, "taken over")

    def test_a_place_inside_another_place_is_refused(self):
        # Its rules (secret, excluded, closed, someone's place) would not hold by the other way in; so it is not allowed at all.
        (self.root / "team").mkdir()
        told = json.loads(self.installation.config_path.read_text())
        told["roots"].append({**told["roots"][0], "id": "team", "label": "Team", "path": str(self.root / "team")})
        from loci.config import load_config
        self.installation.config_path.write_text(json.dumps(told))
        with self.assertRaises(ValueError):
            load_config(self.installation.config_path)
        told["roots"].pop()
        self.installation.config_path.write_text(json.dumps(told))

    def test_a_workspace_in_other_capitals_is_not_taken_for_it(self):
        from loci.fs import internal
        self.assertTrue(internal(".LOCI") and internal(".Loci-Save-x"))
        self.assertEqual(self.installation.json("POST", "/api/v1/folders", {"root": "test", "path": "", "name": ".LOCI"})[0], 400)

    @unittest.skipUnless(LINUX, "/proc")
    def test_a_folder_that_became_a_link_after_the_check_is_not_followed(self):
        from loci.system import open_plain
        (self.root / "folder").mkdir()
        (self.root / "folder/a.txt").write_text("mine")
        (self.root / "elsewhere").mkdir()
        (self.root / "elsewhere/a.txt").write_text("not for you")
        (self.root / "folder").rename(self.root / "folder-old")
        (self.root / "folder").symlink_to(self.root / "elsewhere")
        with self.assertRaises(PermissionError):
            open_plain(self.root / "folder/a.txt")
        with open_plain(self.root / "folder-old/a.txt") as handle:
            self.assertEqual(handle.read(), b"mine")

    def test_what_the_index_read_while_it_was_erased_is_not_written(self):
        index = self.installation.application.index
        (self.root / "a.txt").write_text("dragon")
        from loci import index as module
        real = module.text_of

        def slowly(*arguments):
            index.clear()  # the owner erases while this file is being read
            return real(*arguments)

        with mock.patch.object(module, "text_of", slowly):
            with contextlib.suppress(Exception):
                index.paused = False
                index._round(self.installation.config.roots["test"])
        self.assertEqual(index.writer.execute("SELECT count(*) FROM words WHERE content LIKE '%dragon%'").fetchone()[0], 0)

    def test_recent_files_survive_a_place_that_is_gone(self):
        reading = self.installation.application.reading
        self.assertTrue(reading.fixed("gone", "a.txt"))

    def test_a_damaged_index_is_made_again(self):
        index = self.installation.application.index
        error = sqlite3.DatabaseError("database disk image is malformed")
        self.assertTrue(index._maybe_damaged(error))
        deadline = time.monotonic() + 10
        while index.damaged and time.monotonic() < deadline:  # made again by the thread of the rounds, not here
            time.sleep(.05)
        self.assertFalse(index.damaged)
        self.assertEqual(index.writer.execute("SELECT count(*) FROM entries").fetchone()[0], 0)
        self.assertFalse(index._maybe_damaged(sqlite3.DatabaseError("something else")))

    def test_a_full_folder_looks_only_at_what_it_shows(self):
        for number in range(300):
            (self.root / f"f{number:03}.txt").write_text("x")
        fs = self.installation.application.fs
        with mock.patch.object(type(fs), "metadata", autospec=True, side_effect=type(fs).metadata) as looked:
            listed = fs.list("test", "", limit=20)
        self.assertEqual((listed["total"], len(listed["entries"]), looked.call_count), (300, 20, 20))
        self.assertEqual(listed["entries"][0]["name"], "f000.txt")

    def test_the_old_version_of_a_large_file_is_copied_without_holding_everyone_up(self):
        (self.root / "big.bin").write_bytes(b"old" * 1000)
        operations = self.installation.application.desk(self.installation.application.accounts.owner()).operations
        held = []
        real = type(operations)._copy_out

        def copying(this, path):
            free = threading.Thread(target=lambda: held.append(this.lock.acquire(timeout=1) and this.lock.release() is None))
            free.start()
            free.join()
            return real(this, path)

        with mock.patch.object(type(operations), "_copy_out", copying):
            status, _ = self.installation.json("POST", "/api/v1/upload?root=test&path=&name=big.bin&conflict=replace", b"new", headers={"Content-Type": "application/octet-stream"})
        self.assertEqual((status < 300, held), (True, [True]))
        self.assertEqual((self.root / "big.bin").read_bytes(), b"new")
        self.assertEqual(len(self.installation.json("GET", "/api/v1/versions?root=test&path=big.bin")[1]["entries"]), 1)


class FifthReadingTests(unittest.TestCase):
    """What leaves a closed place by being put somewhere else; and work that grows faster than what it is given."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    def configure(self, **more):
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0] |= more
        self.installation.config_path.write_text(json.dumps(told))
        self.installation.restart()

    def move(self, path, destination, copy=False):
        return self.installation.json("POST", "/api/v1/copy" if copy else "/api/v1/move", {"items": [{"root": "test", "path": path}], "root": "test", "destination": destination})[0]

    def test_nothing_leaves_a_folder_that_is_kept_out_of_search_by_moving(self):
        for path in ("Private", "Public"):
            (self.root / path).mkdir()
        (self.root / "Private/note.txt").write_text("x")
        self.configure(exclude=["Private"])
        self.assertEqual((self.move("Private/note.txt", "Public"), self.move("Private/note.txt", "Public", copy=True)), (409, 409))
        self.assertFalse((self.root / "Public/note.txt").exists())

    def test_nothing_leaves_a_closed_folder_by_moving_but_it_may_go_to_one_as_closed(self):
        for path in ("Closed/Sub", "Open", "Also closed"):
            (self.root / path).mkdir(parents=True)
        (self.root / "Closed/doc.txt").write_text("x")
        for path in ("Closed", "Also closed"):
            self.installation.json("POST", "/api/v1/reading", {"root": "test", "path": path, "level": "none"})
        self.assertEqual((self.move("Closed/doc.txt", "Open"), self.move("Closed/Sub", "Open"), self.move("Closed/doc.txt", "Open", copy=True)), (409, 409, 409))
        self.assertEqual(self.move("Closed/doc.txt", "Also closed"), 200)

    def test_a_folder_with_a_secret_name_somewhere_inside_stays(self):
        (self.root / "a/b/private").mkdir(parents=True)
        (self.root / "a/b/private/x.txt").write_text("x")
        (self.root / "Else").mkdir()
        self.configure(secret=["**/private"])
        self.assertEqual(self.move("a", "Else"), 409)
        self.assertEqual(self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "a"}]})[0], 409)
        self.assertEqual(self.move("a", "Else", copy=True), 200)  # a copy leaves it behind
        self.assertFalse((self.root / "Else/a/b/private").exists())

    def test_an_undo_without_knowing_the_file_does_nothing(self):
        (self.root / "a.txt").write_text("a")
        (self.root / "Folder").mkdir()
        operations = self.installation.application.desk(self.installation.application.accounts.owner()).operations
        with mock.patch("loci.operations._which", side_effect=lambda path: None):
            undo = operations.transfer([{"root": "test", "path": "a.txt"}], "test", "Folder", copy=False, keep_both=False)["undo"]
        with self.assertRaises(AppError):
            operations.undo(undo)
        self.assertTrue((self.root / "Folder/a.txt").exists())

    def test_a_cache_inside_a_place_by_way_of_dots_is_refused(self):
        told = json.loads(self.installation.config_path.read_text())
        told["cache_dir"] = f"{self.root.parent}/elsewhere/../{self.root.name}/cache"  # no root among its parents, as written
        self.installation.config_path.write_text(json.dumps(told))
        from loci.config import load_config
        with self.assertRaises(ValueError):
            load_config(self.installation.config_path)

    def test_one_element_with_millions_of_attributes_is_refused(self):
        from loci.xml_parts import parse_xml
        with self.assertRaises(AppError):
            parse_xml(b"<a " + b" ".join(b"a%d='1'" % number for number in range(1_300_000)) + b"/>")

    def test_a_small_package_that_says_it_is_huge_is_not_unpacked(self):
        from loci.odt import read_odt
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("mimetype", b"x" * 100_000_000)
            archive.writestr("content.xml", b"<office:document-content/>")
        import tracemalloc
        tracemalloc.start()
        try:
            with self.assertRaises(AppError):
                read_odt(packed.getvalue())
            self.assertLess(tracemalloc.get_traced_memory()[1], 20_000_000)
        finally:
            tracemalloc.stop()

    def test_html_that_never_closes_costs_one_pass(self):
        try:
            from loci.manuscript import without_markup
        except ImportError:
            self.skipTest("nothing that prints here")
        self.assertEqual(without_markup("a<b>c<!-- d -->e<f"), "ace<f")
        start = time.monotonic()
        without_markup("<!--" * 200_000)
        without_markup("<div " + "<" * 1_000_000)
        self.assertLess(time.monotonic() - start, 1)

    def test_a_json_that_looks_like_a_chat_everywhere_is_quick(self):
        from loci.kinds import is_chat
        for text in (b'"mapping":{' * 6000, b'"conversations":' * 4000, b'"sessionId":' * 5000):
            (self.root / "x.json").write_bytes(text)
            start = time.monotonic()
            is_chat(self.root / "x.json", ".json")
            self.assertLess(time.monotonic() - start, 1)

    def test_searching_by_meaning_that_was_switched_off_meanwhile_gives_nothing(self):
        meaning = self.installation.application.meaning
        active = {"id": "m", "name": "m", "kinds": ["text"]}
        meaning.active = active

        def answer(*_, **__):
            meaning.active = None  # the owner switched it off while the model thought
            return [[1.0, 0.0]]

        service = mock.Mock(vectors=answer)
        with mock.patch.dict(meaning.services, {"m": service}), mock.patch.object(type(meaning), "_anchors", lambda *_: None), \
                mock.patch.object(type(meaning), "_numbers", side_effect=AssertionError("it went on")), mock.patch.object(type(meaning), "_size", lambda *_: 2):
            self.assertEqual(meaning.search("dragon", mock.Mock(period=None), [], False), [])

    @unittest.skipUnless(sys.platform == "win32", "junctions")
    def test_emptying_the_trash_leaves_what_a_junction_points_to(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: (outside / "keep.txt").unlink(missing_ok=True) or outside.rmdir())
        (outside / "keep.txt").write_text("mine")
        (self.root / "victim").mkdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.root / "victim/link"), str(outside)], check=True, capture_output=True)
        identifier = self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "victim"}]})[1]["entries"][0]
        self.installation.json("POST", "/api/v1/delete-trash", {"id": identifier})
        self.assertEqual((outside / "keep.txt").read_text(), "mine")


class FifthReadingAgentTests(AgentCase):
    def test_what_an_agent_reads_is_what_is_logged(self):
        (self.root / "Work/many.txt").write_text("x\n" * 3_000_000)
        start = time.monotonic()
        status, answer = self.ask("read", place=self.place, path="many.txt", **{"from": 2_999_990})
        self.assertEqual((status, answer["lines"], answer["text"]), (200, 3_000_000, "x\n" * 11))
        self.assertLess(time.monotonic() - start, 3)

    def test_the_text_of_a_document_comes_from_the_bytes_that_were_hashed(self):
        from loci import extract
        seen = []
        real = extract.text_of
        with mock.patch("loci.agents.text_of", lambda *arguments: seen.append(len(arguments)) or real(*arguments)):
            (self.root / "Work/a.txt.docx").write_bytes(b"PK broken")
            self.ask("read", place=self.place, path="a.txt.docx")
        self.assertEqual(seen, [4])


class SixthReadingTests(unittest.TestCase):
    """Smaller things the same model found when it looked again."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    def configure(self, **more):
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0] |= more
        self.installation.config_path.write_text(json.dumps(told))
        self.installation.restart()

    def test_a_chat_title_is_short_and_tool_talk_goes_in_one_pass(self):
        from loci.chats import conversation, message, without_tool_talk
        made = conversation("t" * 1_000_000, [message("person", "hello")])
        self.assertLessEqual(len(made["title"]), 200)
        self.assertEqual(without_tool_talk("a<command-x>b</command-x>c<system-reminder>d"), "ac<system-reminder>d")
        start = time.monotonic()
        without_tool_talk("<command-a>" * 200_000)
        self.assertLess(time.monotonic() - start, 1)

    def test_reading_a_chat_does_not_hold_the_others_up(self):
        chats = self.installation.application.chats
        (self.root / "a.json").write_text('{"messages": []}')
        held = []
        with mock.patch.object(type(chats), "_run", staticmethod(lambda *_: held.append(chats.lock.locked()) or [b""])):
            chats._read(self.root / "a.json")
        self.assertEqual(held, [False])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "pipes")
    def test_a_pipe_in_the_place_of_a_chat_is_no_chat_and_does_not_wait(self):
        from loci.kinds import is_chat
        os.mkfifo(self.root / "a.json")
        start = time.monotonic()
        self.assertFalse(is_chat(self.root / "a.json", ".json"))
        self.assertLess(time.monotonic() - start, 1)

    def test_a_part_that_says_it_is_small_and_is_not_is_refused(self):
        from loci.xml_parts import member
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("big", b"x" * 2_000_000)
        with zipfile.ZipFile(packed) as archive, self.assertRaises(AppError):
            member(archive, "big", 1_000_000)

    def test_trashing_a_folder_together_with_something_in_it_is_refused_as_a_whole(self):
        (self.root / "A").mkdir()
        (self.root / "A/B.txt").write_text("b")
        status, _ = self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "A"}, {"root": "test", "path": "A/B.txt"}]})
        self.assertEqual(status, 409)
        self.assertTrue((self.root / "A/B.txt").exists())

    def test_the_folder_of_a_name_with_dots(self):
        from loci.operations import _parent
        self.assertEqual([_parent(path) for path in (".x/a", "a/b./c", "c", ".c")], [".x", "a/b.", "", ""])

    def test_a_star_on_what_became_secret_shows_not_even_its_name(self):
        (self.root / "Private").mkdir()
        (self.root / "Private/diary.txt").write_text("x")
        self.installation.json("POST", "/api/v1/favorite", {"root": "test", "path": "Private/diary.txt", "enabled": True})
        self.configure(secret=["Private"])
        self.assertNotIn("diary", json.dumps(self.installation.json("GET", "/api/v1/favorites")[1]))

    def test_opening_a_link_again_and_again_keeps_few_passes(self):
        (self.root / "a.txt").write_text("a")
        token = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "a.txt", "hours": 1})[1]["token"]
        for _ in range(80):
            self.installation.request("POST", f"/s/{token}/open", {}, authenticated=False)
        self.assertLessEqual(len(self.installation.application.sharing.passes), 50)

    def test_what_the_model_made_of_a_folder_that_was_closed_meanwhile_is_not_kept(self):
        meaning, index = self.installation.application.meaning, self.installation.application.index
        (self.root / "Folder").mkdir()
        (self.root / "Folder/a.txt").write_text("the dragon sleeps")
        self.installation.finished_index("dragon", 1)
        row = index.reader.execute("SELECT id, root, path, modified FROM entries WHERE name='a.txt'").fetchone()
        active = {"id": "m", "name": "m", "kinds": ["text"]}
        meaning.active = active
        self.installation.json("POST", "/api/v1/reading", {"root": "test", "path": "Folder", "level": "names"})
        meaning._keep(active, row, [("the dragon", [1.0, 0.0])])
        self.assertEqual(index.reader.execute("SELECT count(*) FROM pieces").fetchone()[0], 0)

    def test_every_question_to_the_model_asks_first_who_it_is(self):
        from loci.meaning import Changed
        meaning = self.installation.application.meaning
        active = {"id": "m", "name": "m", "kinds": ["text"]}
        meaning.active = active
        names = iter(["m", "other"])
        service = mock.Mock(about=lambda: {"name": next(names)}, vectors=lambda kind, parts, size=None: [[1.0, 0.0]] * len(parts))
        index = mock.Mock(lock=threading.Lock(), paused=False, reading=mock.Mock(level=lambda *_: "all"),
                          reader=mock.Mock(execute=lambda *_: mock.Mock(fetchone=lambda: {"content": "words " * 20_000, "root": "r", "path": "a.txt"})))
        with mock.patch.object(meaning, "index", index), \
                mock.patch.object(type(meaning), "_size", lambda *_: 2), self.assertRaises(Changed):
            meaning._text(service, {"id": 1, "name": "a.txt"}, active)

    def test_a_year_in_a_folder_above_someone_s_place_is_not_theirs_to_learn(self):
        installation = Installation(own_login=True)
        self.addCleanup(installation.close)
        (installation.root / "2025/Mine").mkdir(parents=True)
        (installation.root / "2025/Mine/memo.txt").write_text("groceries")
        _, person = installation.person("Guest", ("2025/Mine", False))
        installation.finished_index("groceries", 1)
        place = installation.json("GET", "/api/v1/bootstrap", headers=person)[1]["roots"][0]["id"]
        found = installation.json("POST", "/api/v1/ask/search", {"q": "groceries 2025", "root": place}, headers=person)[1]
        self.assertNotIn("memo", json.dumps(found))


class SeventhReadingTests(unittest.TestCase):
    """Choices that stay behind, answers that charge too early, and work that costs more than what is given."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    def configure(self, **more):
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0] |= more
        self.installation.config_path.write_text(json.dumps(told))
        self.installation.restart()

    def test_the_first_start_proves_itself_with_its_own_key(self):
        from loci.setup import Places, Setup
        with tempfile.TemporaryDirectory() as home:
            setup = Setup(Places(Path(home)), lambda: None)
            said = json.loads(setup.dispatch("GET", "/health", Parameters.of({"ask": "abc"}), None).body)
        self.assertEqual(said["proof"], hmac.new(setup.key.encode(), b"abc", "sha256").hexdigest())

    def test_a_choice_about_reading_goes_into_the_trash_with_its_folder(self):
        (self.root / "P/F").mkdir(parents=True)
        for path, level in (("P", "none"), ("P/F", "all")):
            self.installation.json("POST", "/api/v1/reading", {"root": "test", "path": path, "level": level})
        identifier = self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "P/F"}]})[1]["entries"][0]
        reading = self.installation.application.reading
        self.assertEqual(reading.level("test", "P/F"), "none")  # a new F would not be open
        self.installation.application.operations.restore_trash(identifier)
        self.assertEqual(reading.level("test", "P/F"), "all")
        identifier = self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "P/F"}]})[1]["entries"][0]
        self.installation.json("POST", "/api/v1/delete-trash", {"id": identifier})
        self.assertNotIn("P/F", reading.rules["test"])

    def test_taking_back_a_new_folder_keeps_to_rules_made_since(self):
        undo = self.installation.json("POST", "/api/v1/folders", {"root": "test", "path": "", "name": "A"})[1]["undo"]
        (self.root / "A/Private").mkdir()
        self.configure(exclude=["A/Private"])
        self.assertEqual(self.installation.json("POST", "/api/v1/undo", {"id": undo})[0], 409)
        self.assertTrue((self.root / "A/Private").is_dir())

    def raw(self, data):
        with socket.create_connection(("127.0.0.1", self.installation.port), timeout=10) as line:
            line.sendall(data)
            start, answer = time.monotonic(), b""
            with contextlib.suppress(OSError):
                while chunk := line.recv(65536):
                    answer += chunk
                    if b"\r\n\r\n" in answer and time.monotonic() - start > .2:
                        break
            return answer, time.monotonic() - start

    def test_a_header_that_cannot_be_read_ends_the_conversation(self):
        answer, _ = self.raw(b"POST /api/v1/login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length : 5\r\n\r\nGET /")
        self.assertTrue(answer.startswith(b"HTTP/1.0 400") or answer.startswith(b"HTTP/1.1 400"), answer[:60])

    def test_a_body_that_never_comes_holds_no_place(self):
        answer, seconds = self.raw(b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 1\r\n\r\n")
        self.assertIn(b"200", answer[:20])
        self.assertLess(seconds, 5)

    def test_no_number_that_is_no_number(self):
        status = self.installation.request("POST", "/api/v1/ask/list", b'{"root": "test", "path": "", "limit": NaN}', headers={"Content-Type": "application/json"})[0]
        self.assertEqual(status, 400)

    def test_a_flood_of_names_never_sets_free_a_name_that_is_held_back(self):
        from loci.throttle import MOST, Throttle
        throttle = Throttle(3, 60, "x", "x")
        for _ in range(3):
            throttle.take("victim")
        for number in range(MOST + 10):
            with contextlib.suppress(AppError):
                throttle.take(str(number))
        with self.assertRaises(AppError):
            throttle.take("victim")

    def test_a_part_that_does_not_exist_is_not_a_download(self):
        (self.root / "a.bin").write_bytes(b"0123456789")
        token = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "a.bin", "hours": 1, "max_downloads": 1})[1]["token"]
        for _ in range(3):
            self.installation.request("GET", f"/s/{token}/download", headers={"Range": "bytes=50-60"}, authenticated=False)
        self.assertEqual(self.installation.request("GET", f"/s/{token}/download", authenticated=False)[0], 200)

    def test_saving_many_alike_blocks_is_quick(self):
        (self.root / "a.md").write_text("a\n\n" * 9_000)
        data = self.installation.json("GET", "/api/v1/document?root=test&path=a.md")[1]
        operations = self.installation.application.desk(self.installation.application.accounts.owner()).operations
        start = time.monotonic()
        operations.save_document({"root": "test", "path": "a.md", "expected_hash": data["sha256"], "document": data["document"]})
        self.assertLess(time.monotonic() - start, 5)

    @unittest.skipUnless(LINUX, "names as bytes")
    def test_a_name_that_is_no_utf8_does_not_break_its_folder(self):
        (self.root / "folder").mkdir()
        open(os.path.join(os.fsencode(self.root / "folder"), b"caf\xe9.txt"), "wb").close()
        status, listed = self.installation.json("GET", "/api/v1/list?root=test&path=folder")
        self.assertEqual((status, len(listed["entries"])), (200, 1))

    def test_a_model_cannot_choose_an_endless_answer(self):
        from loci.models import _direction
        self.assertFalse(_direction([0.5] * 100_000, None))
        self.assertTrue(_direction([0.5] * 1024, None))

    def test_a_move_that_stops_halfway_says_how_to_take_back_the_half(self):
        for name in ("a.txt", "b.txt"):
            (self.root / name).write_text(name)
        (self.root / "Q").mkdir()
        operations = self.installation.application.desk(self.installation.application.accounts.owner()).operations
        real = type(operations)._move
        calls = []

        def second_fails(this, *arguments):
            calls.append(1)
            if len(calls) == 2:
                raise Conflict("taken")
            return real(this, *arguments)

        with mock.patch.object(type(operations), "_move", second_fails), self.assertRaises(Conflict) as caught:
            operations.transfer([{"root": "test", "path": "a.txt"}, {"root": "test", "path": "b.txt"}], "test", "Q", copy=False, keep_both=False)
        self.assertTrue(caught.exception.more["undo"])


class SeventhReadingAgentTests(AgentCase):
    def test_what_an_agent_sends_along_is_not_all_kept(self):
        self.ask("places", {"junk": "A" * 1_000_000})
        self.assertLess(len(json.dumps(self.log())), 50_000)

    def test_a_key_that_opens_nothing_is_written_down_without_itself(self):
        self.assertEqual(self.ask("places", key="loci_not_a_key")[0], 401)
        refused = [event for event in self.log() if event.get("refused") == "unknown_key"]
        self.assertEqual(len(refused), 1)
        self.assertNotIn("loci_not_a_key", json.dumps(refused))


class EighthReadingTests(unittest.TestCase):
    """What a crash halfway leaves, and what a document can make of a few bytes."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    @property
    def operations(self):
        return self.installation.application.desk(self.installation.application.accounts.owner()).operations

    @unittest.skipUnless(LINUX, "names as bytes")
    def test_a_name_that_is_no_utf8_can_be_opened_and_zipped(self):
        (self.root / "folder").mkdir()
        with open(os.path.join(os.fsencode(self.root / "folder"), b"caf\xe9.txt"), "wb") as handle:
            handle.write(b"x")
        entry = self.installation.json("GET", "/api/v1/list?root=test&path=folder")[1]["entries"][0]
        self.assertEqual(self.installation.json("GET", "/api/v1/list?root=test&path=folder")[0], 200)
        self.assertTrue(entry["name"].startswith("caf"))
        status, _, content = self.installation.request("GET", "/api/v1/folder.zip?root=test&path=folder")
        self.assertEqual(status, 200)
        self.assertEqual(len([name for name in zipfile.ZipFile(io.BytesIO(content)).namelist() if not name.endswith("/")]), 1)

    def test_an_office_document_with_entities_is_not_expanded(self):
        from loci.xml_parts import parse_xml
        with self.assertRaises(AppError):
            parse_xml(b'<!DOCTYPE d [<!ENTITY a "' + b"A" * 1000 + b'">]><d>&a;&a;</d>')
        self.assertEqual(parse_xml(b"<d><!-- a note --><e/></d>").tag, "d")

    def test_a_pdf_that_is_endless_text_gives_only_the_beginning(self):
        from loci import extract
        endless = mock.Mock(returncode=0)

        def run(command, *, stdout, **_):
            stdout.write(b"words " * 2_000_000)
            return endless

        with mock.patch.object(extract.subprocess, "run", run):
            self.assertLessEqual(len(extract._pdf(b"%PDF")), extract.MAX_CHARACTERS * 4)

    @unittest.skipUnless(LINUX, "Landlock")
    def test_the_helper_cannot_read_the_other_thumbnails(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "other.webp").write_bytes(b"someone else's")
            script = f"""
import os, sys
from pathlib import Path
from loci.confine import confined
if not confined(Path({folder!r})):
    print("not shut off"); sys.exit()
try:
    open({folder!r} + "/other.webp", "rb").read(); print("read")
except PermissionError:
    print("refused")
with open({folder!r} + "/new.webp.1.new", "wb") as made:
    made.write(b"x")
os.replace({folder!r} + "/new.webp.1.new", {folder!r} + "/new.webp")
print("written")
"""
            said = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env={"PATH": "/usr/bin", "PYTHONPATH": str(Path(thumbnailer.__file__).parent.parent)})
        if "not shut off" in said.stdout:
            self.skipTest("no Landlock here")
        self.assertEqual(said.stdout.split(), ["refused", "written"], said.stderr[-400:])

    def test_a_name_that_grows_when_compared_is_refused(self):
        from loci.accounts import valid_name
        with self.assertRaises(AppError):
            valid_name("\ufdfa" * 12)

    def test_wrong_logins_under_a_chosen_name_do_not_block_a_password_change(self):
        installation = Installation(own_login=True)
        self.addCleanup(installation.close)
        accounts = installation.application.accounts
        for _ in range(6):
            with contextlib.suppress(AppError):
                accounts.sign_in("change owner", "x", "")
        self.assertNotIn("change owner", accounts.throttle.stamps)

    def test_two_ranges_are_refused_before_anything_is_counted(self):
        (self.root / "a.bin").write_bytes(b"0123456789")
        token = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "a.bin", "hours": 1, "max_downloads": 1})[1]["token"]
        with socket.create_connection(("127.0.0.1", self.installation.port), timeout=10) as line:
            line.sendall(f"GET /s/{token}/download HTTP/1.1\r\nHost: 127.0.0.1\r\nRange: bytes=0-0\r\nRange: bytes=0-0\r\nConnection: close\r\n\r\n".encode())
            self.assertIn(b" 400 ", line.recv(100))
        self.assertEqual(self.installation.request("GET", f"/s/{token}/download", authenticated=False)[0], 200)

    def test_no_number_that_grows_out_of_bounds(self):
        status = self.installation.request("POST", "/api/v1/ask/list", b'{"root": "test", "path": "", "x": 1e999}', headers={"Content-Type": "application/json"})[0]
        self.assertEqual(status, 400)

    def test_erasing_the_index_forgets_the_lists_of_results(self):
        rankings = self.installation.application.rankings
        rankings.known["x"] = (time.monotonic(), [])
        self.installation.json("POST", "/api/v1/index", {"action": "clear"})
        self.assertEqual(rankings.known, {})

    def test_what_reached_the_trash_stays_there_when_a_step_after_fails(self):
        (self.root / "a.txt").write_text("only copy")
        from loci import workspace
        real = workspace.move_item

        def then_fails(source, target):
            real(source, target)
            raise OSError("the folder could not be written down")

        with mock.patch("loci.operations.move_item", then_fails), self.assertRaises((OSError, AppError)):
            self.operations.trash([{"root": "test", "path": "a.txt"}])
        self.assertEqual(len(self.installation.json("GET", "/api/v1/trash")[1]["entries"]), 1)

    def test_a_rename_that_happened_before_a_step_failed_takes_what_loci_knows_along(self):
        (self.root / "a.txt").write_text("one")
        data = self.operations.load_document("test", "a.txt")
        self.operations.save_document({"root": "test", "path": "a.txt", "expected_hash": data["sha256"], "document": {"schema": 1, "blocks": [{"type": "paragraph", "children": [{"text": "two"}]}]}})
        from loci import fs as module
        real = module.rename_noreplace

        def then_fails(source, target):
            real(source, target)
            raise OSError("the folder could not be written down")

        with mock.patch.object(module, "rename_noreplace", then_fails), self.assertRaises((OSError, AppError)):
            self.operations.rename("test", "a.txt", "b.txt")
        self.assertEqual(len(self.installation.json("GET", "/api/v1/versions?root=test&path=b.txt")[1]["entries"]), 1)

    def test_a_new_file_that_could_not_be_written_leaves_nothing(self):
        fs = self.installation.application.fs
        with mock.patch.object(os, "fsync", side_effect=OSError("full")), self.assertRaises(OSError):
            fs.new_file("test", "", "new.txt", b"text")
        self.assertFalse((self.root / "new.txt").exists())

    def test_a_selection_that_stops_on_any_error_says_how_to_take_back_the_half(self):
        for name in ("a.txt", "b.txt"):
            (self.root / name).write_text(name)
        operations = self.operations
        real = type(operations)._trash_one
        calls = []

        def second_fails(this, *arguments):
            calls.append(1)
            if len(calls) == 2:
                raise FileExistsError("taken")
            return real(this, *arguments)

        with mock.patch.object(type(operations), "_trash_one", second_fails), self.assertRaises(AppError) as caught:
            operations.trash([{"root": "test", "path": "a.txt"}, {"root": "test", "path": "b.txt"}])
        self.assertTrue(caught.exception.more["undo"])


def small_docx(body: bytes, *, stored: bool = False) -> bytes:
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        archive.writestr("word/document.xml", b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + body + b"</w:body></w:document>")
    return made.getvalue()


class NinthReadingTests(unittest.TestCase):
    """Where an earlier repair was right in one place and not in the place next to it."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    @property
    def operations(self):
        return self.installation.application.desk(self.installation.application.accounts.owner()).operations

    def test_what_was_thrown_away_goes_back_to_where_its_folder_is_now(self):
        (self.root / "a").mkdir()
        (self.root / "a/x.txt").write_text("x")
        identifier = self.operations.trash([{"root": "test", "path": "a/x.txt"}])["entries"][0]
        self.operations.rename("test", "a", "b")
        (self.root / "a").mkdir()
        self.operations.restore_trash(identifier)
        self.assertEqual((os.listdir(self.root / "a"), os.listdir(self.root / "b")), ([], ["x.txt"]))

    def test_facts_are_not_kept_of_a_folder_that_was_closed_meanwhile(self):
        index = self.installation.application.index
        (self.root / "Folder").mkdir()
        (self.root / "Folder/chat.json").write_text('{"chat_messages": []}')
        self.installation.finished_index("chat", 1)
        index.writer.execute("DELETE FROM chats")
        self.installation.json("POST", "/api/v1/reading", {"root": "test", "path": "Folder", "level": "names"})
        index.writer.execute("UPDATE entries SET reads=1 WHERE name='chat.json'")  # as it was when the round looked
        index._fill(self.installation.config.roots["test"], "chats", "chat", (".json",), lambda *_: 1)
        self.assertEqual(index.writer.execute("SELECT count(*) FROM chats").fetchone()[0], 0)

    def test_guessing_at_links_that_do_not_exist_fills_nothing(self):
        sharing = self.installation.application.sharing
        for number in range(30):
            self.installation.request("GET", f"/s/{'x' * 40}{number:04}/info", headers={"Authorization": "Basic YTpi"}, authenticated=False)
        self.assertEqual(len(sharing.throttle.stamps), 0)

    def test_a_part_from_the_end_that_is_empty_is_not_a_download(self):
        (self.root / "a.bin").write_bytes(b"0123456789")
        token = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "a.bin", "hours": 1, "max_downloads": 1})[1]["token"]
        for _ in range(3):
            self.assertEqual(self.installation.request("GET", f"/s/{token}/download", headers={"Range": "bytes=-0"}, authenticated=False)[0], 416)
        self.assertEqual(self.installation.request("GET", f"/s/{token}/download", authenticated=False)[0], 200)

    def test_a_heading_with_a_strange_number_is_just_a_paragraph(self):
        from loci.docx import read_docx
        document, _ = read_docx(small_docx(b'<w:p><w:pPr><w:pStyle w:val="heading\xc2\xb2"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'))
        self.assertNotEqual(document["blocks"][0]["type"], "heading")

    def test_a_damaged_package_is_unreadable_and_ends_no_round(self):
        from loci.extract import Unreadable, text_of
        packed = bytearray(small_docx(b"<w:p><w:r><w:t>" + b"words " * 2000 + b"</w:t></w:r></w:p>"))
        start = packed.index(b"word/document.xml") + 40
        packed[start:start + 40] = b"\xff" * 40
        (self.root / "a.docx").write_bytes(bytes(packed))
        with self.assertRaises(Unreadable):
            text_of(self.root / "a.docx", ".docx", len(packed))

    def test_an_agent_sends_only_a_few_fields(self):
        from loci.agents import MOST_FIELDS
        self.assertLessEqual(MOST_FIELDS, 50)  # the log keeps fifty: what is asked is always in it

    def test_a_service_of_the_other_protocol_has_to_have_the_model(self):
        from loci.models import ModelService, Unavailable
        from model_world import FakeModel
        model = FakeModel()
        self.addCleanup(model.close)
        self.assertEqual(ModelService("x", "X", "openai", model.address, "m").about()["name"], "m")
        with self.assertRaises(Unavailable):
            ModelService("x", "X", "openai", model.address, "another").about()

    def test_the_name_of_the_marker_in_the_trash_is_no_name_for_a_file(self):
        self.assertEqual(self.installation.json("POST", "/api/v1/folders", {"root": "test", "path": "", "name": ".loci-origin"})[0], 400)

    def test_what_opens_as_a_document_can_be_saved_as_one(self):
        from loci.xml_parts import MOST_PART
        self.assertGreaterEqual(MOST_PART, 128 * 1024**2)


class TenthReadingTests(unittest.TestCase):
    """The last of the readings that were asked for: half done work after a power cut, and what is kept too long."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    @property
    def operations(self):
        return self.installation.application.desk(self.installation.application.accounts.owner()).operations

    def test_what_was_found_at_a_path_goes_when_its_file_goes(self):
        (self.root / "a.txt").write_text("alpha")
        self.installation.finished_index("alpha", 1)
        self.operations.rename("test", "a.txt", "b.txt")
        index = self.installation.application.index
        self.assertEqual(index.writer.execute("SELECT count(*) FROM entries WHERE path='a.txt'").fetchone()[0], 0)

    def test_a_hidden_name_answers_as_a_taken_one(self):
        told = json.loads(self.installation.config_path.read_text())
        told["roots"][0]["secret"] = ["**/Private"]
        self.installation.config_path.write_text(json.dumps(told))
        self.installation.restart()
        (self.root / "Taken").mkdir()
        answers = [self.installation.json("POST", "/api/v1/folders", {"root": "test", "path": "", "name": name})[1].get("error") for name in ("Private", "Taken")]
        self.assertEqual(answers[0], answers[1])

    def test_an_empty_transfer_encoding_before_a_real_one_is_refused(self):
        with socket.create_connection(("127.0.0.1", self.installation.port), timeout=10) as line:
            line.sendall(b"POST /api/v1/login HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding:\r\nTransfer-Encoding: chunked\r\nContent-Length: 5\r\n\r\n0\r\n\r\n")
            self.assertIn(b" 400 ", line.recv(100))

    def test_the_settings_of_loci_are_no_place_to_choose(self):
        from loci.setup import Places, make_config
        with tempfile.TemporaryDirectory() as home:
            places = Places(Path(home))
            places.config.parent.mkdir(parents=True)
            with self.assertRaises(AppError):
                make_config([{"path": str(places.config.parent)}], places, 8340)

    def test_many_lists_in_a_word_document_cost_little(self):
        from loci.docx import _app_numbering
        from loci.xml_parts import parse_xml
        xml = b'<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' + b"".join(
            b'<w:abstractNum w:abstractNumId="%d"/>' % number for number in range(40_000)) + b"".join(
            b'<w:num w:numId="%d"><w:abstractNumId w:val="%d"/></w:num>' % (number, number) for number in range(40_000)) + b"</w:numbering>"
        start = time.monotonic()
        _app_numbering(parse_xml(xml))
        self.assertLess(time.monotonic() - start, 2)

    def test_a_chat_line_as_large_as_an_export_is_not_taken_in(self):
        from loci import chats
        with mock.patch.object(chats, "MOST_LINE", 10), self.assertRaises(AppError):
            chats._parsed(b'{"a": "' + b"x" * 100 + b'"}')

    def test_a_pdf_that_was_kept_is_given_once_and_only_with_the_same_places(self):
        (self.root / "table.csv").write_text("a,b\n1,2\n")
        from loci import features
        if not features.ready("pdf-print"):
            self.skipTest("nothing that prints")
        ask = lambda: self.installation.json("POST", "/api/v1/ask/source-pdf", {"root": "test", "path": "table.csv"}, headers={"X-Loci-Keep": "1"})[1]["ticket"]
        ticket = ask()
        with mock.patch.object(type(self.installation.application), "_places_of", staticmethod(lambda desk: ("other",))):
            self.assertEqual(self.installation.request("GET", f"/api/v1/made.pdf?ticket={ticket}")[0], 404)

    def test_an_open_text_can_be_saved(self):
        (self.root / "long.txt").write_text("x" * 3_000_000)
        self.assertEqual(self.installation.json("GET", "/api/v1/document?root=test&path=long.txt")[0], 413)

    def test_a_move_across_disks_that_cannot_remove_the_original_leaves_no_copy(self):
        from loci import workspace
        with tempfile.TemporaryDirectory(dir="/dev/shm") if os.path.isdir("/dev/shm") else tempfile.TemporaryDirectory() as other:
            (self.root / "a.txt").write_text("a")
            target = Path(other) / "a.txt"
            real = workspace.remove_item
            with mock.patch.object(workspace, "remove_item", side_effect=lambda path: (_ for _ in ()).throw(OSError("read-only")) if path == self.root / "a.txt" else real(path)), \
                    mock.patch.object(workspace, "rename_noreplace", side_effect=lambda source, goal: (_ for _ in ()).throw(OSError(18, "cross")) if source == self.root / "a.txt" else os.rename(source, goal)), \
                    self.assertRaises(workspace.BothThere):
                workspace.move_item(self.root / "a.txt", target)
            self.assertEqual((target.read_text(), (self.root / "a.txt").exists()), ("a", True))  # nothing lost: the whole copy stays

    def test_a_trash_entry_whose_folder_went_before_a_power_cut_does_not_stop_the_start(self):
        (self.root / "a.txt").write_text("a")
        identifier = self.operations.trash([{"root": "test", "path": "a.txt"}])["entries"][0]
        (self.root / "a.txt").write_text("new")
        self.installation.application.fs.workspace(self.installation.application.fs.roots["test"]).drop_trash(identifier)
        self.installation.restart()  # the row is still there, the folder is not
        self.assertEqual(self.installation.json("GET", "/api/v1/list?root=test&path=")[0], 200)

    def test_the_page_that_opens_loci_never_has_the_name_of_a_page_of_someone_s_own(self):
        from loci import setup
        with tempfile.TemporaryDirectory() as home, mock.patch.object(Path, "home", lambda: Path(home)):
            own = Path(home) / "Open Loci.html"
            own.write_text("mine")
            setup.unseen("http://127.0.0.1:1/#key=x")
            setup.forget_doorway()
            self.assertEqual(own.read_text(), "mine")
            self.assertEqual(os.listdir(home), ["Open Loci.html"])

    def test_a_copy_of_what_was_replaced_since_it_was_chosen_is_refused(self):
        (self.root / "a.txt").write_text("chosen")
        (self.root / "Q").mkdir()
        operations = self.operations
        real = operations.fs.folder

        def then_replaced(*arguments):  # just after the files were chosen and looked at
            (self.root / "a.txt").unlink()
            (self.root / "a.txt").write_text("someone else's")
            return real(*arguments)

        with mock.patch.object(operations.fs, "folder", then_replaced), self.assertRaises(Conflict):
            operations.transfer([{"root": "test", "path": "a.txt"}], "test", "Q", copy=True, keep_both=False)

    def test_a_folder_made_again_on_the_way_back_is_as_closed_as_it_was(self):
        (self.root / "A").mkdir()
        (self.root / "A/f.txt").write_text("f")
        self.installation.json("POST", "/api/v1/reading", {"root": "test", "path": "A", "level": "none"})
        file_id = self.operations.trash([{"root": "test", "path": "A/f.txt"}])["entries"][0]
        self.operations.trash([{"root": "test", "path": "A"}])
        self.operations.restore_trash(file_id)
        self.assertEqual(self.installation.application.reading.level("test", "A"), "none")


class LoginOnThisMachineTests(unittest.TestCase):
    """A browser gives a cookie of 127.0.0.1 to every port of 127.0.0.1. Someone else on the machine with a website there gets it."""

    def setUp(self):
        self.installation = Installation(own_login=True)
        self.addCleanup(self.installation.close)

    def test_the_cookie_alone_opens_nothing_here(self):
        _, person = self.installation.person("Guest", ("", False))
        (self.installation.root / "a.txt").write_text("a")
        self.assertEqual(self.installation.json("GET", "/api/v1/bootstrap", headers=person)[0], 200)  # with the key, as the page sends it
        self.assertEqual(self.installation.json("GET", "/api/v1/bootstrap", headers=person, literal=True)[0], 401)  # the cookie only
        value = person["Cookie"].partition("=")[2]
        media = self.installation.application.references.local(value, "media")
        place = self.installation.json("GET", "/api/v1/bootstrap", headers=person)[1]["roots"][0]["id"]
        reference = self.installation.application.references.make(place, "a.txt")
        self.assertEqual(self.installation.request("GET", f"/api/v1/download?ref={reference}&k={media}", headers=person, literal=True)[0], 200)
        self.assertEqual(self.installation.request("GET", f"/api/v1/download?ref={reference}", headers=person, literal=True)[0], 401)
        # The key for addresses is not the key for questions, and a GET-key does not open a POST.
        self.assertEqual(self.installation.json("POST", "/api/v1/ask/list", {"root": "test", "path": ""}, headers={**person, "X-Loci-Key": media}, literal=True)[0], 401)

    def test_logging_in_here_gives_the_page_its_key(self):
        accounts = self.installation.application.accounts
        identifier = accounts.save({"name": "Guest", "sharing": False, "scopes": [{"root": "test", "folder": "", "writable": False}]}, self.installation.application.fs)
        accounts.accept(accounts.invite(identifier), None, "a long sentence of Guest", "")
        status, _, content = self.installation.request("POST", "/api/v1/login", {"name": "Guest", "password": "a long sentence of Guest"})
        self.assertEqual((status, sorted(json.loads(content)["keys"])), (200, ["api", "media"]))


class OpusReadingTests(unittest.TestCase):
    """What another reader found in the repairs of the ten before."""

    def setUp(self):
        self.installation = Installation(own_login=True)
        self.addCleanup(self.installation.close)
        self.root = self.installation.root

    def test_a_dtd_in_another_encoding_is_refused_too(self):
        from loci.xml_parts import parse_xml
        for data in ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE d [<!ENTITY a "A">]><d>&a;</d>'.encode("utf-16"),
                     '<?xml version="1.0" encoding="UTF-16"?><d/>'.encode("utf-16")):
            with self.assertRaises(AppError):
                parse_xml(data)

    def test_an_administrator_closes_but_does_not_open(self):
        (self.root / "Diary").mkdir()
        owner = self.installation.application.desk(self.installation.application.accounts.owner())
        self.installation.application.reading.choose(*owner.fs.root("test").place("Diary"), "none")
        _, admin = self.installation.person("Admin", ("", True), admin=True)
        place = self.installation.json("GET", "/api/v1/bootstrap", headers=admin)[1]["roots"][0]["id"]
        self.assertEqual(self.installation.json("POST", "/api/v1/reading", {"root": place, "path": "Diary", "level": "all"}, headers=admin)[0], 403)
        self.assertEqual(self.installation.json("POST", "/api/v1/index", {"action": "rebuild"}, headers=admin)[0], 403)
        self.assertEqual(self.installation.json("POST", "/api/v1/index", {"action": "clear"}, headers=admin)[0], 200)

    def test_a_star_goes_only_on_what_is_there_and_may_be_seen(self):
        _, person = self.installation.person("Guest", ("", True))
        place = self.installation.json("GET", "/api/v1/bootstrap", headers=person)[1]["roots"][0]["id"]
        self.assertEqual(self.installation.json("POST", "/api/v1/favorite", {"root": place, "path": "Vault", "enabled": True}, headers=person)[0], 404)

    def test_the_log_of_agents_keeps_a_long_path_whole(self):
        from loci.agents import _bounded
        path = "./" * 1000 + "contract.md"
        self.assertEqual(_bounded({"path": path, "junk": "x" * 5000})["path"], path)

    @unittest.skipUnless(LINUX, "Landlock")
    def test_pdftotext_is_shut_off_like_the_helper_for_pictures(self):
        with tempfile.TemporaryDirectory() as scratch:
            secret = Path(scratch) / "secret.txt"
            secret.write_text("mine")
            with tempfile.TemporaryDirectory() as jail:
                said = subprocess.run([sys.executable, "-P", "-m", "loci.jail", jail, "/usr/bin/cat", str(secret)], capture_output=True,
                                      env={"PATH": "/usr/bin", "PYTHONPATH": str(Path(thumbnailer.__file__).parent.parent)})
        if said.returncode == 3:
            self.skipTest("no Landlock here")
        self.assertNotEqual(said.stdout, b"mine")


class DownloadTypeTests(unittest.TestCase):
    def test_a_pdf_is_downloaded_as_a_pdf_and_a_page_never_as_a_page(self):
        installation = Installation()
        self.addCleanup(installation.close)
        for name, content in (("letter.pdf", b"%PDF-1.4"), ("page.html", b"<script>alert(1)</script>")):
            (installation.root / name).write_bytes(content)
        _, headers, _ = installation.request("GET", "/api/v1/download?root=test&path=letter.pdf")
        self.assertEqual((headers["Content-Type"], headers["Content-Disposition"].split(";")[0]), ("application/pdf", "attachment"))
        _, headers, _ = installation.request("GET", "/api/v1/download?root=test&path=page.html")
        self.assertEqual(headers["Content-Type"], "application/octet-stream")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")


class PerSenderTests(unittest.TestCase):
    """One sender holds at most a part of the places; the rest stays open for others."""

    def test_one_sender_cannot_take_every_place(self):
        from loci import web
        installation = Installation()
        self.addCleanup(installation.close)
        lines = []
        self.addCleanup(lambda: [line.close() for line in lines])
        slow = (f"POST /api/v1/login HTTP/1.1\r\nHost: 127.0.0.1:{installation.port}\r\nX-Forwarded-For: 203.0.113.9\r\n"
                "Content-Type: application/json\r\nContent-Length: 50\r\n\r\n").encode()  # and the body never comes
        for _ in range(web.PER_SENDER + 8):
            line = socket.create_connection(("127.0.0.1", installation.port), timeout=5)
            line.sendall(slow)
            lines.append(line)
        time.sleep(1)
        server = installation.server
        self.assertEqual(server.senders.get("203.0.113.9"), web.PER_SENDER)
        # Another sender behind the same proxy still gets in.
        status = installation.request("GET", "/health", headers={"X-Forwarded-For": "203.0.113.10"})[0]
        self.assertEqual(status, 200)

    def test_behind_a_socket_the_sender_is_what_the_proxy_added_last(self):
        from loci import web
        server = mock.Mock(senders={}, senders_lock=threading.Lock())
        server.enter = lambda sender: web._Limited.enter(server, sender)
        handler = mock.Mock(server=server, headers=email.message.Message())
        handler.headers["X-Forwarded-For"] = "1.2.3.4, 203.0.113.7"
        for _ in range(web.PER_SENDER):
            self.assertTrue(web.Handler._counted(handler))
        self.assertFalse(web.Handler._counted(handler))
        self.assertEqual(server.senders, {"203.0.113.7": web.PER_SENDER})


class SecondOpusReadingTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation(own_login=True)
        self.addCleanup(self.installation.close)

    def test_a_host_with_more_in_it_is_no_host(self):
        _, person = self.installation.person("Guest", ("", False))
        value = person["Cookie"].partition("=")[2]
        for host in ("127.0.0.1:1@x", "127.0.0.1 x", "127.0.0.1/x"):
            status = self.installation.request("GET", "/api/v1/bootstrap", headers={"Host": host, "Cookie": f"__Host-loci={value}"}, literal=True)[0]
            self.assertIn(status, {400, 421}, host)

    def test_a_login_made_here_needs_its_key_whatever_host_a_request_names(self):
        told = json.loads(self.installation.config_path.read_text())
        told["allowed_hosts"] = [*told.get("allowed_hosts", []), "files.example"]
        self.installation.config_path.write_text(json.dumps(told))
        self.installation.restart()
        accounts = self.installation.application.accounts
        identifier = accounts.save({"name": "Guest", "sharing": False, "scopes": [{"root": "test", "folder": "", "writable": False}]}, self.installation.application.fs)
        accounts.accept(accounts.invite(identifier), None, "a long sentence of Guest", "")
        _, headers, _ = self.installation.request("POST", "/api/v1/login", {"name": "Guest", "password": "a long sentence of Guest"})  # here, over http
        value = headers["Set-Cookie"].split(";")[0].partition("=")[2]
        from loci.accounts import LOCAL
        self.assertTrue(value.startswith(LOCAL))
        status = self.installation.request("GET", "/api/v1/bootstrap", headers={"Host": "files.example", "Cookie": f"__Host-loci={value}"}, literal=True)[0]
        self.assertEqual(status, 401)

    @unittest.skipUnless(LINUX, "Landlock and seccomp")
    def test_a_shut_off_helper_makes_no_connection_and_sends_no_signal(self):
        with tempfile.TemporaryDirectory() as jail:
            script = f"""
import os, socket, sys
sys.path.insert(0, {str(Path(thumbnailer.__file__).parent.parent)!r})
from pathlib import Path
from loci.confine import confined
parent = os.getppid()
if not confined(Path({jail!r})):
    print("not shut off"); raise SystemExit
for act in (lambda: socket.socket(socket.AF_UNIX), lambda: socket.create_connection(("127.0.0.1", 1), timeout=1), lambda: os.kill(parent, 0)):
    try:
        act(); print("done")
    except OSError:
        print("refused")
"""
            said = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, cwd=str(Path(thumbnailer.__file__).parent.parent))
        if "not shut off" in said.stdout:
            self.skipTest("cannot shut off here")
        self.assertEqual(said.stdout.split(), ["refused"] * 3, said.stderr[-300:])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "pipes")
    def test_comparing_never_opens_a_pipe(self):
        from loci.workspace import same_content
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            for place in (one, two):
                os.mkfifo(Path(place) / "pipe")
            start = time.monotonic()
            self.assertTrue(same_content(Path(one), Path(two)))
            self.assertLess(time.monotonic() - start, 1)


class ThirdOpusReadingTests(unittest.TestCase):
    @unittest.skipUnless(LINUX, "seccomp")
    def test_a_shut_off_helper_makes_no_socket_through_io_uring_either(self):
        with tempfile.TemporaryDirectory() as jail:
            script = f"""
import ctypes, sys
sys.path.insert(0, {str(Path(thumbnailer.__file__).parent.parent)!r})
from pathlib import Path
from loci.confine import confined
if not confined(Path({jail!r})):
    print("not shut off"); raise SystemExit
libc = ctypes.CDLL(None, use_errno=True)
print("refused" if libc.syscall(425, 4, ctypes.create_string_buffer(120)) < 0 else "made")
"""
            said = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True)
        if "not shut off" in said.stdout:
            self.skipTest("cannot shut off here")
        self.assertEqual(said.stdout.split(), ["refused"], said.stderr[-300:])

    def test_what_is_chosen_about_reading_is_at_the_new_place_before_the_copy_is(self):
        installation = Installation()
        self.addCleanup(installation.close)
        root = installation.root
        for path in ("Public/Old", "Other"):
            (root / path).mkdir(parents=True)
        (root / "Public/Old/a.txt").write_text("closed")
        installation.json("POST", "/api/v1/reading", {"root": "test", "path": "Public/Old", "level": "none"})
        operations = installation.application.desk(installation.application.accounts.owner()).operations
        reading, seen = installation.application.reading, []
        from loci import workspace as module
        real = module.rename_noreplace

        def looking(source, target):
            seen.append(reading.level("test", "Other/Public/Old"))  # at the moment it becomes visible there
            return real(source, target)

        with mock.patch.object(module, "rename_noreplace", looking):
            operations.transfer([{"root": "test", "path": "Public"}], "test", "Other", copy=False, keep_both=False)
        self.assertEqual(seen, ["none"])
        self.assertEqual(reading.level("test", "Other/Public/Old"), "none")


class WritingThroughOpenedFoldersTests(unittest.TestCase):
    """A folder swapped for a link between the check and the write: the write does not follow it out of the place."""

    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root
        self.outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: ([path.unlink() for path in self.outside.iterdir()], self.outside.rmdir()))
        (self.root / "Folder").mkdir()
        (self.root / "Folder/a.txt").write_text("a")

    def swapped_after_the_check(self):
        """Filesystem.path checks, and then someone puts a link in the place of Folder."""
        from loci.fs import Filesystem
        real = Filesystem.path

        def checked_then_swapped(this, *arguments, **options):
            found = real(this, *arguments, **options)
            if (self.root / "Folder").is_dir() and not (self.root / "Folder").is_symlink():
                (self.root / "Folder").rename(self.root / "Folder-old")
                (self.root / "Folder").symlink_to(self.outside)
            return found
        return mock.patch.object(Filesystem, "path", checked_then_swapped)

    def put_back(self):
        (self.root / "Folder").unlink()
        (self.root / "Folder-old").rename(self.root / "Folder")

    @unittest.skipUnless(LINUX, "openat2")
    def test_nothing_is_made_beside_the_place(self):
        for method, path, body in (("POST", "/api/v1/folders", {"root": "test", "path": "Folder", "name": "new"}),
                                   ("POST", "/api/v1/rename", {"root": "test", "path": "Folder/a.txt", "name": "b.txt"})):
            with self.subTest(path=path), self.swapped_after_the_check():
                status = self.installation.json(method, path, body)[0]
            self.assertIn(status, {404, 409})
            self.assertEqual(list(self.outside.iterdir()), [])
            self.put_back()

    @unittest.skipUnless(LINUX, "openat2")
    def test_a_save_does_not_follow_a_swapped_folder(self):
        operations = self.installation.application.desk(self.installation.application.accounts.owner()).operations
        data = operations.load_document("test", "Folder/a.txt")
        with self.swapped_after_the_check(), self.assertRaises(AppError):
            operations.save_document({"root": "test", "path": "Folder/a.txt", "expected_hash": data["sha256"], "document": data["document"]})
        self.assertEqual(list(self.outside.iterdir()), [])
        self.put_back()



class HeldPortTests(unittest.TestCase):
    @unittest.skipUnless(LINUX, "systemd")
    def test_loci_takes_the_address_systemd_holds_and_nothing_else(self):
        held = socket.socket()
        held.bind(("127.0.0.1", 0))
        held.listen()
        port = held.getsockname()[1]
        script = f"""
import os, sys
sys.path.insert(0, {str(Path(thumbnailer.__file__).parent.parent)!r})
os.dup2(int(sys.argv[2]), 3)  # as systemd hands it over
os.environ["LISTEN_PID"], os.environ["LISTEN_FDS"] = str(os.getpid()), "1"
from types import SimpleNamespace
from loci import web
config = SimpleNamespace(socket=None, host="127.0.0.1", port=int(sys.argv[1]))
server = web.create_server(config, lambda *_: None)
print(server.socket.fileno(), server.server_address[1])
"""
        for asked, expected in ((port, f"3 {port}"), (port + 1, None)):
            said = subprocess.run([sys.executable, "-I", "-c", script, str(asked), str(held.fileno())], capture_output=True, text=True, pass_fds=(held.fileno(),))
            if expected:
                self.assertEqual(said.stdout.strip(), expected, said.stderr[-300:])
            else:  # not the configured address: it is not taken over, and Loci binds by itself
                self.assertNotEqual(said.stdout.split()[:1], ["3"], said.stderr[-300:])
        held.close()

    def test_the_port_of_the_installation_goes_to_systemd(self):
        from loci.setup import Places, hold_the_port
        with tempfile.TemporaryDirectory() as home:
            places = Places(Path(home))
            places.config.parent.mkdir(parents=True)
            places.config.write_text(json.dumps({"listen": {"port": 8345}}))
            hold_the_port(places)
            made = places.settings / "systemd" / "user" / "loci.socket.d" / "port.conf"
            self.assertEqual(made.read_text(), "[Socket]\nListenStream=\nListenStream=127.0.0.1:8345\n")



class FourthOpusReadingTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        self.root = self.installation.root
        self.outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.outside, ignore_errors=True))

    @unittest.skipIf(WINDOWS, "links and modes")
    def test_a_workspace_that_is_a_link_is_never_swept(self):
        old = self.outside / "old.txt"
        old.write_text("someone's")
        os.utime(old, (1, 1))
        (self.root / ".loci").symlink_to(self.outside)
        workspace = self.installation.application.fs.workspace(self.installation.application.fs.roots["test"])
        with self.assertRaises(OSError):
            workspace.sweep()
        self.assertTrue(old.exists())

    @unittest.skipIf(WINDOWS, "modes")
    def test_a_workspace_open_to_others_is_not_taken(self):
        (self.root / ".loci").mkdir(mode=0o777)
        os.chmod(self.root / ".loci", 0o777)
        status = self.installation.request("POST", "/api/v1/upload?root=test&path=&name=a.txt", b"a", headers={"Content-Type": "application/octet-stream"})[0]
        self.assertNotIn(status, {200, 201})
        self.assertFalse((self.root / "a.txt").exists())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "pipes")
    def test_a_hash_never_waits_on_a_pipe(self):
        from loci.fs import file_hash
        os.mkfifo(self.root / "pipe")
        start = time.monotonic()
        with self.assertRaises(OSError):
            file_hash(self.root / "pipe")
        self.assertLess(time.monotonic() - start, 1)

    @unittest.skipUnless(LINUX, "seccomp")
    def test_no_socketpair_and_no_signal_through_a_file(self):
        with tempfile.TemporaryDirectory() as jail:
            script = f"""
import fcntl, os, socket, sys
sys.path.insert(0, {str(Path(thumbnailer.__file__).parent.parent)!r})
from pathlib import Path
from loci.confine import confined
if not confined(Path({jail!r})):
    print("not shut off"); raise SystemExit
r, w = os.pipe()
for act in (lambda: socket.socketpair(), lambda: fcntl.fcntl(r, 8, 1), lambda: fcntl.fcntl(r, 10, 9), lambda: fcntl.ioctl(r, 0x8901, bytes(4))):
    try:
        act(); print("done")
    except OSError:
        print("refused")
fcntl.fcntl(r, fcntl.F_GETFL); print("ordinary")
"""
            said = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True)
        if "not shut off" in said.stdout:
            self.skipTest("cannot shut off here")
        self.assertEqual(said.stdout.split(), ["refused"] * 4 + ["ordinary"], said.stderr[-300:])


if __name__ == "__main__":
    unittest.main()
