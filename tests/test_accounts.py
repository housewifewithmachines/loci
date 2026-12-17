"""People: coming in, staying out, and never seeing past your own places."""

from __future__ import annotations

from pathlib import Path
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

from loci.web import host_name_of
import unittest
from unittest import mock
from urllib.parse import quote

from loci import accounts as accounts_module, features
from loci.accounts import Accounts
from loci.store import OWNER, Store
from helpers import Installation


API = "/api/v1"
SENTENCE = "a long sentence of nobody"


class AccountCase(unittest.TestCase):
    def setUp(self):
        cheap = mock.patch.object(accounts_module, "COST", 2**4)
        cheap.start()
        self.addCleanup(cheap.stop)
        self.installation = Installation(own_login=True)
        self.addCleanup(self.installation.close)
        self.root, self.accounts = self.installation.root, self.installation.application.accounts

    def ask(self, method, path, body=None, *, who=None):
        return self.installation.json(method, f"{API}/{path}", body, headers=dict(who or {}))

    def owner(self):
        status, headers, _ = self.installation.request("POST", f"{API}/welcome", {"code": self.accounts.invite(OWNER), "name": "Keeper", "password": SENTENCE})
        self.assertEqual(status, 200)
        return {"Cookie": headers["Set-Cookie"].split(";")[0]}

    def login(self, name, secret):
        return self.installation.request("POST", f"{API}/login", {"name": name, "password": secret})


class DoorTests(AccountCase):
    def test_nothing_without_a_login(self):
        for method, path in [*self.installation.application.routes, *(("POST", path) for path in self.installation.application.questions)]:
            with self.subTest(path=path):
                self.assertEqual(self.installation.json(method, path, {} if method != "GET" else None)[0], 401)
        self.assertEqual(self.installation.request("GET", "/")[0], 200)
        self.assertEqual(self.ask("GET", "bootstrap", who={"Cookie": "loci-here=guess"})[0], 401)
        # The header of a proxy means nothing here.
        self.assertEqual(self.ask("GET", "bootstrap", who={"X-Proxy-Proof": "anything"})[0], 401)

    def test_the_first_invitation_and_after_that_the_password(self):
        code = self.accounts.invite(OWNER)
        self.assertEqual(self.ask("POST", "welcome", {"code": code}), (200, {"name": ""}))
        self.assertEqual(self.ask("POST", "welcome", {"code": code, "name": "Élise", "password": "short"})[0], 400)
        self.assertEqual(self.ask("POST", "welcome", {"code": code, "name": "Élise", "password": "aaaaaaaaaaaaaaaa"})[0], 400)
        status, headers, _ = self.installation.request("POST", f"{API}/welcome", {"code": code, "name": "Élise", "password": SENTENCE})
        self.assertEqual(status, 200)
        for part in ("loci-here=", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(part, headers["Set-Cookie"])
        self.assertEqual(self.ask("POST", "welcome", {"code": code, "name": "Mallory", "password": SENTENCE})[0], 404)
        self.assertEqual(self.login("élise", SENTENCE)[0], 200)
        self.assertEqual(self.login("Élise", SENTENCE + "!")[0], 403)
        self.assertEqual(self.login("", "")[0], 403)
        self.assertEqual(self.login({"a": 1}, ["x"])[0], 403)

    def test_only_this_machine_itself_may_do_without_https(self):
        application = self.installation.application
        line = lambda host: application._cookie(SimpleNamespace(site=lambda: host, host_name=lambda: host_name_of(host)), "x", 60)[1]
        for host in ("127.0.0.1:8340", "localhost:8340", "[::1]:8340"):
            self.assertEqual(line(host), "loci-here=x; Path=/; Max-Age=60; HttpOnly; SameSite=Strict")
        for host in ("files.example.net", "files.example.net:8443", "127.0.0.1.example.net", "localhost.example.net", "192.168.1.2:8340", ""):
            self.assertEqual(line(host), "__Host-loci=x; Path=/; Max-Age=60; Secure; HttpOnly; SameSite=Strict")

    def test_someone_who_is_switched_off_stays_out(self):
        boss = self.owner()
        identifier, visitor = self.installation.person("Guest")
        code = self.accounts.invite(identifier)
        self.assertEqual(self.ask("PUT", "users", {"id": identifier, "name": "Guest", "disabled": True}, who=boss)[0], 200)
        self.assertEqual(self.ask("GET", "bootstrap", who=visitor)[0], 401)
        self.assertEqual(self.login("Guest", "a long sentence of Guest")[0], 403)
        self.assertEqual(self.ask("POST", "welcome", {"code": code})[0], 404)

    def test_an_invitation_expires(self):
        code = self.accounts.invite(OWNER)
        with mock.patch.object(accounts_module.time, "time", return_value=time.time() + accounts_module.INVITE_SECONDS + 1):
            self.assertEqual(self.ask("POST", "welcome", {"code": code, "name": "Late", "password": SENTENCE})[0], 404)

    def test_the_command_makes_a_working_invitation_while_loci_runs(self):
        result = subprocess.run([sys.executable, "-m", "loci", "invite", "--config", str(self.installation.config_path)], capture_output=True, text=True, check=True,
                                cwd=Path(accounts_module.__file__).parent.parent, env=dict(os.environ))
        code = result.stdout.strip().rsplit("=", 1)[1]
        self.assertEqual(self.ask("POST", "welcome", {"code": code, "name": "Owner", "password": SENTENCE})[0], 200)

    def test_guessing_is_slow_and_answers_tell_nothing(self):
        self.owner()
        known, unknown = self.login("Keeper", "wrong"), self.login("Nobody", "wrong")
        self.assertEqual((known[0], known[2]), (unknown[0], unknown[2]))
        for _ in range(4):
            self.login("Keeper", "wrong")
        self.assertEqual(self.login("Keeper", SENTENCE)[0], 429)
        self.assertEqual(self.login("Nobody", "wrong")[0], 403)

    def test_another_site_cannot_log_someone_in(self):
        self.owner()
        body = {"name": "Keeper", "password": SENTENCE}
        self.assertEqual(self.installation.request("POST", f"{API}/login", body, headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.installation.request("POST", f"{API}/login", body, headers={"X-Loci-Request": "form"})[0], 403)

    def test_nothing_secret_is_kept_readable(self):
        who = self.owner()
        code = self.accounts.invite(OWNER)
        self.installation.application.store.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        kept = b"".join(file.read_bytes() for file in self.installation.data.glob("loci.db*"))
        for text in (SENTENCE, code, who["Cookie"].split("=")[1]):
            self.assertNotIn(text.encode(), kept)


class SessionTests(AccountCase):
    def test_logging_out_devices_and_a_new_password(self):
        first = self.owner()
        second = {"Cookie": self.login("keeper", SENTENCE)[1]["Set-Cookie"].split(";")[0]}
        devices = self.ask("GET", "sessions", who=first)[1]["entries"]
        self.assertEqual([item["current"] for item in devices].count(True), 1)
        self.assertEqual(self.ask("POST", "password", {"current": "wrong", "password": SENTENCE * 2}, who=first)[0], 403)
        status, headers, _ = self.installation.request("POST", f"{API}/password", {"current": SENTENCE, "password": SENTENCE * 2}, headers=first)
        self.assertEqual(status, 200)
        # Every session ends, also the one that changed it: whoever had a copy of that cookie is out. This device has a new one.
        old, first = first, {"Cookie": headers["Set-Cookie"].split(";")[0]}
        self.assertEqual([self.ask("GET", "bootstrap", who=who)[0] for who in (first, old, second)], [200, 401, 401])
        third = {"Cookie": self.login("keeper", SENTENCE * 2)[1]["Set-Cookie"].split(";")[0]}
        other = next(item for item in self.ask("GET", "sessions", who=first)[1]["entries"] if not item["current"])
        self.ask("POST", "sessions/end", {"id": other["id"]}, who=first)
        self.assertEqual(self.ask("GET", "bootstrap", who=third)[0], 401)
        self.assertEqual(self.ask("POST", "logout", {}, who=first)[0], 200)
        self.assertEqual(self.ask("GET", "bootstrap", who=first)[0], 401)

    def test_nobody_ends_the_session_of_another(self):
        owner = self.owner()
        _, visitor = self.installation.person("Guest")
        theirs = self.ask("GET", "sessions", who=owner)[1]["entries"][0]["id"]
        self.ask("POST", "sessions/end", {"id": theirs}, who=visitor)
        self.assertEqual(self.ask("GET", "bootstrap", who=owner)[0], 200)

    def test_a_session_ends_after_thirty_days_also_when_it_is_used_every_day(self):
        """The owner, 14 December: logins simply end every thirty days."""
        who, start, day = self.owner(), time.time(), 24 * 3600
        for days in range(1, 30):
            with mock.patch.object(accounts_module.time, "time", return_value=start + days * day):
                self.assertEqual(self.ask("GET", "bootstrap", who=who)[0], 200)
        with mock.patch.object(accounts_module.time, "time", return_value=time.time() + accounts_module.SESSION_SECONDS + 1):
            self.assertEqual(self.ask("GET", "bootstrap", who=who)[0], 401)


class ScopeTests(AccountCase):
    """`Family/Secret/Noor` is the place of Noor; everything around it has to stay unknown to her."""

    def setUp(self):
        super().setUp()
        for path in ("Family/Secret/Noor/Drawings", "Family/Secret/Iris", "Work"):
            (self.root / path).mkdir(parents=True)
        self.mine = self.root / "Family/Secret/Noor"
        (self.mine / "story.md").write_bytes(b"# A dragon\n")
        (self.mine / "Drawings/sun.txt").write_text("yellow")
        (self.root / "Family/Secret/Iris/diary.txt").write_text("dragon of someone else")
        (self.root / "Work/contract.txt").write_text("dragon in the contract")
        self.boss = self.owner()
        self.identifier, self.noor = self.installation.person("Noor", ("Family/Secret/Noor", True))
        self.place = self.ask("GET", "bootstrap", who=self.noor)[1]["roots"][0]["id"]

    def test_the_scope_is_the_whole_world(self):
        known = self.ask("GET", "bootstrap", who=self.noor)[1]
        self.assertEqual([(root["label"], root["writable"]) for root in known["roots"]], [("Noor", True)])
        listing = self.ask("GET", f"list?root={self.place}&path=", who=self.noor)[1]
        self.assertEqual([entry["name"] for entry in listing["entries"]], ["Drawings", "story.md"])
        self.assertNotIn("Secret", json.dumps([known, listing]))

    def test_no_address_leads_out(self):
        readers = ("list", "folders", "document", "source-pdf", "thumbnail", "preview", "download", "folder.zip", "versions", "version")
        for root, path in (("test", ""), ("test", "Work/contract.txt"), (self.place, "../Iris/diary.txt"), (self.place, "/etc/passwd"), (self.place, "Family/Secret/Noor/story.md"),
                           (self.place, "Drawings/../../Iris")):
            for reader in readers:
                with self.subTest(reader=reader, root=root, path=path):
                    self.assertIn(self.ask("GET", f"{reader}?root={root}&path={quote(path)}&id=x", who=self.noor)[0], {400, 404} if reader != "source-pdf" or features.ready("pdf-print") else {501})
        self.assertEqual(self.ask("GET", "search?q=dragon&root=test", who=self.noor)[0], 404)

    def test_nothing_can_be_put_or_taken_outside(self):
        inside, outside = {"root": self.place, "path": "story.md"}, {"root": "test", "path": "Work/contract.txt"}
        for path, body in (("move", {"items": [inside], "root": "test", "destination": "Work"}), ("copy", {"items": [outside], "root": self.place, "destination": ""}),
                           ("copy", {"items": [{"root": self.place, "path": "../Iris/diary.txt"}], "root": self.place, "destination": ""}), ("trash", {"items": [outside]}),
                           ("rename", {**outside, "name": "x.txt"}), ("shares", outside), ("folders", {"root": "test", "path": "", "name": "x"})):
            with self.subTest(path=path):
                self.assertIn(self.ask("POST", path, body, who=self.noor)[0], {400, 404})
        self.assertTrue((self.root / "Work/contract.txt").exists() and (self.mine / "story.md").exists())

    def test_a_zip_of_a_selection_is_for_the_one_who_chose(self):
        self.assertIn(self.ask("POST", "selection", {"items": [{"root": self.place, "path": "story.md"}, {"root": "test", "path": "Work/contract.txt"}]}, who=self.noor)[0], {400, 404})
        status, chosen = self.ask("POST", "selection", {"items": [{"root": "test", "path": "Work/contract.txt"}]}, who=self.boss)
        self.assertEqual(status, 200)
        self.assertEqual(self.ask("GET", f"selection.zip?ticket={chosen['ticket']}", who=self.noor)[0], 404)

    def test_search_finds_only_what_is_theirs_and_does_not_tell_where_it_lies(self):
        self.installation.finished_index("dragon", 3)
        find = lambda text, who: sorted(entry["path"] for entry in self.ask("GET", f"search?q={quote(text)}", who=who)[1]["entries"])
        self.assertEqual(len(find("dragon", self.boss)), 3)
        self.assertEqual(find("dragon", self.noor), ["story.md"])
        for word in ("secret", "SECRET", "ecret", "Family", "Family/Secret", "Secret/Noor/Drawings"):
            with self.subTest(word=word):
                self.assertEqual(find(word, self.noor), [])
        self.assertEqual(find("drawings", self.noor), ["Drawings", "Drawings/sun.txt"])
        overview = self.ask("GET", "index", who=self.noor)[1]
        self.assertEqual([(root["label"], root["items"]) for root in overview["roots"]], [("Noor", 3)])

    def test_which_kind_comes_first_does_not_tell_where_it_lies(self):
        """Noor writes a note with a word, and has a photo found by meaning: "first" said "photos" when the word stood in a
        folder above her place (the album rule read the whole storage path), and "documents" when it stood nowhere."""
        (self.mine / "probe.txt").write_text("secret lantern")
        self.installation.finished_index("lantern", 1)
        finder = self.installation.application.finder
        real = finder.ranked

        def ranked(text, **named):  # and a photo by meaning, as the model would add it
            return [*real(text, **named), {"root": "test", "path": "Family/Secret/Noor/beach.jpg", "by": "meaning", "sort": "photos", "height": 4.0, "sure": True, "entry": 0}]

        with mock.patch.object(finder, "ranked", ranked):
            first = {word: self.ask("GET", f"search?q={word}", who=self.noor)[1]["first"] for word in ("lantern", "secret")}
        self.assertEqual(first, {"lantern": "documents", "secret": "documents"})

    def test_stars_recent_settings_and_links_are_personal(self):
        story = {"root": self.place, "path": "story.md"}
        self.ask("POST", "favorite", {**story, "enabled": True}, who=self.noor)
        self.ask("GET", "document?root=test&path=Work/contract.txt", who=self.boss)
        self.ask("PUT", "settings", {"accent": "lavender"}, who=self.noor)
        link = self.ask("POST", "shares", story, who=self.noor)[1]["token"]
        self.assertEqual([self.ask("GET", page, who=self.boss)[1]["entries"] for page in ("favorites", "shares")], [[], []])
        self.assertNotIn("contract", json.dumps(self.ask("GET", "activity", who=self.noor)[1]))
        self.assertEqual(self.ask("GET", "bootstrap", who=self.boss)[1]["settings"], {})
        mine = self.ask("GET", "shares", who=self.noor)[1]["entries"][0]
        self.assertEqual((mine["root"], mine["path"], mine["favorite"]), (self.place, "story.md", True))
        self.ask("POST", "shares/revoke", {"token": mine["token"]}, who=self.boss)
        self.assertEqual(self.installation.request("GET", f"/s/{link}/download")[2], b"# A dragon\n")

    def test_a_link_reaches_no_further_than_its_maker(self):
        make = lambda: self.ask("POST", "shares", {"root": self.place, "path": "story.md"}, who=self.noor)[1]["token"]
        works = lambda link: self.installation.request("GET", f"/s/{link}/download")[0]
        link = make()
        self.assertEqual(works(link), 200)
        for change in ({"sharing": False}, {"disabled": True}, {"scopes": []}):
            with self.subTest(change=change):
                body = {"id": self.identifier, "name": "Noor", "sharing": True, "scopes": [{"root": "test", "folder": "Family/Secret/Noor", "writable": True}]}
                self.assertEqual(self.ask("PUT", "users", {**body, **change}, who=self.boss)[0], 200)
                self.assertEqual(works(link), 404)
                self.ask("PUT", "users", body, who=self.boss)
                self.assertEqual(works(link), 200)
        self.ask("POST", "users/remove", {"id": self.identifier}, who=self.boss)
        self.assertEqual((works(link), self.ask("GET", "bootstrap", who=self.noor)[0]), (404, 401))
        self.assertTrue((self.mine / "story.md").exists())

    def test_the_trash_and_undo_of_another(self):
        away = self.ask("POST", "trash", {"items": [{"root": "test", "path": "Work/contract.txt"}]}, who=self.boss)[1]
        self.assertEqual(self.ask("GET", "trash", who=self.noor)[1]["entries"], [])
        for path, body in (("restore", {"id": away["entries"][0]}), ("delete-trash", {"id": away["entries"][0]}), ("undo", {"id": away["undo"]})):
            with self.subTest(path=path):
                self.assertEqual(self.ask("POST", path, body, who=self.noor)[0], 404)
        self.assertEqual(self.ask("POST", "empty-trash", {}, who=self.noor)[1]["removed"], 0)
        self.assertEqual(self.ask("POST", "undo", {"id": away["undo"]}, who=self.boss)[0], 200)
        mine = self.ask("POST", "trash", {"items": [{"root": self.place, "path": "Drawings/sun.txt"}]}, who=self.noor)[1]
        self.assertEqual(self.ask("GET", "trash", who=self.noor)[1]["entries"][0]["original_path"], "Drawings/sun.txt")
        self.assertEqual(self.ask("GET", "trash", who=self.boss)[1]["entries"][0]["original_path"], "Family/Secret/Noor/Drawings/sun.txt")
        self.assertEqual(self.ask("POST", "restore", {"id": mine["entries"][0]}, who=self.noor)[0], 200)
        self.assertEqual((self.mine / "Drawings/sun.txt").read_text(), "yellow")
        self.assertFalse((self.mine / ".loci").exists())

    def test_undo_belongs_to_who_did_it(self):
        """Also for a file that both can reach."""
        done = self.ask("POST", "rename", {"root": "test", "path": "Family/Secret/Noor/story.md", "name": "book.md"}, who=self.boss)[1]
        self.assertEqual(self.ask("POST", "undo", {"id": done["undo"]}, who=self.noor)[0], 404)
        self.assertTrue((self.mine / "book.md").exists())

    def test_read_only_changes_nothing(self):
        _, reader = self.installation.person("Reader", ("Family/Secret/Noor", False))
        place = self.ask("GET", "bootstrap", who=reader)[1]["roots"][0]["id"]
        story = {"root": place, "path": "story.md"}
        opened = self.ask("GET", f"document?root={place}&path=story.md", who=reader)[1]
        self.assertFalse(opened["writable"])
        thrown = self.ask("POST", "trash", {"items": [{"root": self.place, "path": "Drawings/sun.txt"}]}, who=self.noor)[1]["entries"][0]
        before = sorted(str(path) for path in self.root.rglob("*"))
        for method, path, body in (("PUT", "document", {**story, "expected_hash": opened["sha256"], "document": opened["document"]}), ("POST", "rename", {**story, "name": "x.md"}),
                                   ("POST", "trash", {"items": [story]}), ("POST", "move", {"items": [story], "root": place, "destination": "Drawings"}),
                                   ("POST", "copy", {"items": [story], "root": place, "destination": "Drawings"}), ("POST", "folders", {"root": place, "path": "", "name": "x"}),
                                   ("POST", "documents", {"root": place, "path": "", "name": "x.md"}), ("POST", "restore", {"id": thrown}), ("POST", "delete-trash", {"id": thrown}),
                                   ("POST", "versions/restore", {**story, "id": "x", "expected_hash": opened["sha256"]})):
            with self.subTest(path=path):
                self.assertEqual(self.ask(method, path, body, who=reader)[0], 403)
        self.assertEqual(self.installation.request("POST", f"{API}/upload?root={place}&path=&name=x.txt", b"x", headers=dict(reader))[0], 403)
        self.assertEqual(self.ask("POST", "empty-trash", {}, who=reader)[1]["removed"], 0)
        self.assertEqual(sorted(str(path) for path in self.root.rglob("*")), before)
        self.assertEqual(self.installation.application.store.rows("SELECT count(*) AS n FROM versions")[0]["n"], 0)

    def test_the_folder_of_a_scope_stays_where_it_is(self):
        for path in ("Family", "Family/Secret", "Family/Secret/Noor"):
            item = {"root": "test", "path": path}
            with self.subTest(path=path):
                self.assertEqual(self.ask("POST", "rename", {**item, "name": "Other"}, who=self.boss)[1]["error"], "in_use")
                self.assertEqual(self.ask("POST", "move", {"items": [item], "root": "test", "destination": "Work"}, who=self.boss)[1]["error"], "in_use")
                self.assertEqual(self.ask("POST", "trash", {"items": [item]}, who=self.boss)[1]["error"], "in_use")
        self.assertEqual(self.ask("POST", "rename", {"root": "test", "path": "Family/Secret/Iris", "name": "Sister"}, who=self.boss)[0], 200)

    def test_a_link_on_the_way_to_a_scope_is_not_followed(self):
        (self.root / "Family").rename(self.root / "Elsewhere")
        (self.root / "Family").symlink_to(self.root / "Elsewhere")
        self.assertEqual(self.ask("GET", f"list?root={self.place}&path=", who=self.noor)[0], 409)
        self.assertEqual(self.ask("GET", f"download?root={self.place}&path=story.md", who=self.noor)[0], 409)

    def test_overlapping_places_and_an_excluded_one(self):
        _, who = self.installation.person("Grandma", ("Family", False), ("Family/Secret/Noor", True))
        places = {root["label"]: root["id"] for root in self.ask("GET", "bootstrap", who=who)[1]["roots"]}
        self.assertEqual(self.ask("POST", "folders", {"root": places["Noor"], "path": "", "name": "New"}, who=who)[0], 201)
        self.assertEqual(self.ask("POST", "folders", {"root": places["Family"], "path": "", "name": "New"}, who=who)[0], 403)
        self.installation.finished_index("dragon", 3)
        found = self.ask("GET", "search?q=dragon", who=who)[1]["entries"]
        self.assertEqual(sorted((entry["root"], entry["path"]) for entry in found), sorted([(places["Noor"], "story.md"), (places["Family"], "Secret/Iris/diary.txt")]))


class AdministratorTests(AccountCase):
    def test_only_an_administrator_manages(self):
        self.owner()
        identifier, visitor = self.installation.person("Guest")
        for method, path, body in (("GET", "users", None), ("PUT", "users", {"id": identifier, "name": "Guest", "admin": True}), ("POST", "users/invite", {"id": OWNER}),
                                   ("POST", "users/remove", {"id": OWNER}), ("POST", "index", {"action": "clear"})):
            with self.subTest(path=path):
                self.assertEqual(self.ask(method, path, body, who=visitor)[0], 403)

    def test_making_changing_and_losing_a_person(self):
        boss = self.owner()
        (self.root / "Photos").mkdir()
        status, made = self.ask("PUT", "users", {"name": "Noor", "sharing": False, "scopes": [{"root": "test", "folder": "Photos", "writable": False}]}, who=boss)
        self.assertEqual(status, 200)
        self.assertEqual(self.ask("POST", "welcome", {"code": made["code"]})[1], {"name": "Noor"})
        self.assertEqual(self.login("Noor", "")[0], 403)
        self.assertEqual(self.ask("POST", "welcome", {"code": made["code"], "name": "Keeper", "password": SENTENCE})[0], 200)
        person = next(item for item in self.ask("GET", "users", who=boss)[1]["entries"] if item["id"] == made["id"])
        self.assertEqual((person["name"], person["ready"], person["invited"], person["scopes"][0]["label"], person["scopes"][0]["exists"]), ("Noor", True, False, "Photos", True))
        for body in ({"name": "KEEPER"}, {"name": ""}, {"name": "X", "scopes": [{"root": "test", "folder": "../.."}]}, {"name": "X", "scopes": [{"root": "test", "folder": "Nothing"}]}, {"name": "X", "scopes": "all"}):
            with self.subTest(body=body):
                self.assertIn(self.ask("PUT", "users", body, who=boss)[0], {400, 404, 409})
        for body in ({"admin": False}, {"admin": True, "disabled": True}):
            self.assertEqual(self.ask("PUT", "users", {"id": OWNER, "name": "Keeper", **body}, who=boss)[0], 409)
        self.assertEqual(self.ask("POST", "users/remove", {"id": OWNER}, who=boss)[0], 409)
        again = self.ask("POST", "users/invite", {"id": made["id"]}, who=boss)[1]["code"]
        self.assertEqual(self.login("Noor", SENTENCE)[0], 200)
        self.assertEqual(self.ask("POST", "welcome", {"code": again, "password": SENTENCE * 2})[0], 200)
        self.assertEqual([self.login("Noor", secret)[0] for secret in (SENTENCE, SENTENCE * 2)], [403, 200])

    def test_a_proxy_login_is_the_owner_and_has_no_accounts(self):
        other = Installation(authenticated=True)
        self.addCleanup(other.close)
        known = other.json("GET", f"{API}/bootstrap")[1]
        self.assertEqual(known["user"], {"name": "", "admin": True, "sharing": True, "account": False})
        self.assertEqual(other.json("GET", f"{API}/sessions")[0], 404)
        self.assertEqual(other.json("PUT", f"{API}/users", {"name": "Guest"})[1]["error"], "proxy_login")
        self.assertEqual(other.json("POST", f"{API}/login", {"name": "", "password": ""})[0], 404)


class HashingTests(unittest.TestCase):
    def test_the_real_cost(self):
        installation = Installation(own_login=True)
        try:
            store: Store = installation.application.store
            accounts: Accounts = installation.application.accounts
            accounts.accept(accounts.invite(OWNER), "Keeper", SENTENCE, "")
            started = time.perf_counter()
            accounts.sign_in("Keeper", SENTENCE, "")
            self.assertGreater(time.perf_counter() - started, .05)
            self.assertEqual(len(store.rows("SELECT password FROM users")), 1)
        finally:
            installation.close()


if __name__ == "__main__":
    unittest.main()
