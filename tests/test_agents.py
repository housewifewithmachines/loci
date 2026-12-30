"""Agents: what they can reach, and a log that tells everything and cannot be bent."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import socket
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from loci import agent as tool, ledger as ledger_module
from loci.agents import API
from loci.errors import AppError
from loci.ledger import Ledger, WrongPassword
from helpers import Installation


PASSWORD = "the log has its own sentence"
NEWS = "# News\nline two\nthe dragon sleeps\nline four\n"


def cheap(case):
    patch = mock.patch.object(ledger_module, "COST", 2**4)
    patch.start()
    case.addCleanup(patch.stop)


@unittest.skipUnless(hasattr(os, "O_DIRECTORY"), "the ledger syncs its folder, which Windows cannot open")
class LedgerTests(unittest.TestCase):
    def setUp(self):
        cheap(self)
        folder = tempfile.TemporaryDirectory(prefix="loci-log-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "log"
        self.ledger = Ledger(self.folder)
        self.ledger.create(PASSWORD)

    def filled(self, count=6):
        for number in range(count):
            self.ledger.add({"who": "a" if number % 2 else "b", "text": f"secret {number}"})
        return next(self.folder.glob("*.jsonl"))

    def read(self, ledger=None, **options):
        ledger = ledger or self.ledger
        return ledger.read(ledger.unlock(PASSWORD), **options)

    def test_it_reads_back_only_with_the_password(self):
        path = self.filled()
        self.assertEqual([event["n"] for event in self.read()["entries"]], [6, 5, 4, 3, 2, 1])
        self.assertEqual([event["text"] for event in self.read(who="a")["entries"]], ["secret 5", "secret 3", "secret 1"])
        self.assertEqual([event["n"] for event in self.read(words="SECRET 2")["entries"]], [3])
        first = self.read(limit=4)
        self.assertEqual([event["n"] for event in self.read(below=first["next"])["entries"]], [2, 1])
        with self.assertRaises(WrongPassword):
            self.ledger.unlock(PASSWORD + "!")
        everything = b"".join(file.read_bytes() for file in self.folder.iterdir())
        self.assertNotIn(b"secret", everything)
        self.assertEqual([oct(file.stat().st_mode & 0o777) for file in (path, self.ledger.key_file)], ["0o600"] * 2)

    def test_it_goes_on_after_a_restart(self):
        self.filled(3)
        again = Ledger(self.folder)
        self.assertEqual((again.number, again.head), (self.ledger.number, self.ledger.head))
        again.add({"text": "further"})
        self.assertIsNone(again.check()["broken"])
        with self.assertRaises(FileExistsError):
            again.create("another password altogether")

    def test_every_way_to_bend_it_shows(self):
        path = self.filled()
        whole, noted = path.read_bytes(), f"{self.ledger.number}:{self.ledger.head}"
        lines = whole.splitlines(keepends=True)
        other = Ledger(self.folder.with_name("other"))
        other.create(PASSWORD)
        other.add({"text": "innocent"})
        strange = next(other.folder.glob("*.jsonl")).read_bytes()
        ways = {
            "removed": lines[:2] + lines[3:], "swapped": [lines[0], lines[2], lines[1], *lines[3:]], "changed": [lines[0], lines[1].replace(b'"sealed":"', b'"sealed":"A'), *lines[2:]],
            "time changed": [lines[0], lines[1].replace(b'"at":"20', b'"at":"19'), *lines[2:]], "added": [*lines[:3], strange, *lines[3:]], "cut off": lines[:4], "emptied": [], "doubled": [*lines, lines[-1]],
        }
        for name, changed in ways.items():
            with self.subTest(name=name):
                path.write_bytes(b"".join(changed))
                self.assertIsNotNone(self.ledger.check()["broken"])  # the witness that is running
                command = [sys.executable, "-m", "loci.witness", "--folder", str(self.folder), "check", "--head", noted]
                result = subprocess.run(command, capture_output=True, text=True, env=dict(os.environ))  # later, with the noted head
                self.assertEqual((result.returncode, "BROKEN" in result.stdout), (1, True))
        path.write_bytes(whole)
        self.assertIsNone(self.ledger.check()["broken"])

    def test_a_chain_made_again_does_not_fit_what_was_noted(self):
        """Someone with the whole machine can make a new log. The number and hash that were kept elsewhere tell."""
        self.filled()
        noted = f"{self.ledger.number}:{self.ledger.head}"
        next(self.folder.glob("*.jsonl")).unlink()
        forged = Ledger(self.folder)
        for number in range(6):
            forged.add({"text": f"tidy {number}"})
        self.assertIsNone(forged.check()["broken"])
        result = subprocess.run([sys.executable, "-m", "loci.witness", "--folder", str(self.folder), "check", "--head", noted], capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(result.returncode, 1)

    def test_half_a_line_from_a_power_cut(self):
        path = self.filled(3)
        with path.open("ab") as handle:
            handle.write(b'{"n":4,"at":"2026')
        again = Ledger(self.folder)
        again.add({"text": "after the power cut"})
        self.assertIsNone(again.check()["broken"])
        found = self.read(again)["entries"]
        self.assertEqual((found[0]["text"], found[1].get("unreadable"), found[2]["text"]), ("after the power cut", True, "secret 2"))

    def test_a_clock_that_goes_back(self):
        self.filled(2)
        with mock.patch.object(ledger_module, "datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) - timedelta(days=70)
            self.ledger.add({"text": "earlier"})
        self.assertIsNone(Ledger(self.folder).check()["broken"])


@unittest.skipUnless(hasattr(socket, "AF_UNIX"), "the log of agents speaks to its witness over a Unix socket")
class AgentCase(unittest.TestCase):
    def setUp(self):
        cheap(self)
        self.installation = Installation(authenticated=True, log_password=PASSWORD)
        self.addCleanup(self.installation.close)
        self.root = self.installation.root
        for path in ("Work/Folder", "Secret"):
            (self.root / path).mkdir(parents=True)
        (self.root / "Work/news.md").write_text(NEWS)
        (self.root / "Work/Folder/picture.png").write_bytes(b"\x89PNG\x00\xff")
        (self.root / "Secret/diary.txt").write_text("the dragon is awake")
        self.identifier, self.key = self.installation.agent("Robin", ("Work", True))
        self.place = self.ask("places")[1]["places"][0]["place"]

    def ask(self, question, body=None, *, key=None, method=None, why=None, **parameters):
        headers = {"Authorization": f"Bearer {key or self.key}", **({"X-Loci-Why": why} if why else {})}
        return self.installation.json(method or "POST", f"{API}{question}", parameters if body is None else body, headers=headers, authenticated=False)

    def log(self, **options):
        return self.installation.application.audit.ask("read", reader="test", password=PASSWORD, **options)["entries"]


class ReachTests(AgentCase):
    def test_a_key_opens_one_door_and_only_that_one(self):
        for key in ("loci_unknown", "x", self.key + "a"):
            self.assertEqual(self.ask("places", key=key)[0], 401)
        self.assertEqual(self.installation.json("GET", f"{API}places")[0], 401)  # the login of a person
        headers = {"Authorization": f"Bearer {self.key}"}
        for path in ("bootstrap", "users", "log", "list?root=test&path=", "activity"):
            with self.subTest(path=path):
                self.assertEqual(self.installation.json("GET", f"/api/v1/{path}", headers=headers, authenticated=False)[0], 403)
        self.installation.application.store.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.assertNotIn(self.key.encode(), b"".join(file.read_bytes() for file in self.installation.data.glob("loci.db*")))

    def test_nothing_outside_the_scope(self):
        for place, path in (("test", "Secret/diary.txt"), (self.place, "../Secret/diary.txt"), (self.place, "Work/news.md"), (self.place, "/etc/passwd")):
            for question in ("read", "file", "list"):
                with self.subTest(question=question, path=path):
                    self.assertIn(self.ask(question, place=place, path=path)[0], {400, 404})
            for question, more in (("write", {"text": "x"}), ("trash", {}), ("rename", {"name": "x"}), ("move", {"to": ""})):
                with self.subTest(question=question, path=path):
                    self.assertIn(self.ask(question, {"place": place, "path": path, **more})[0], {400, 404})
        self.installation.finished_index("dragon", 2)
        self.assertEqual([item["path"] for item in self.ask("search", q="dragon")[1]["entries"]], ["news.md"])
        self.assertEqual(self.ask("search", q="secret")[1]["entries"], [])

    def test_what_is_kept_out_of_search_does_not_exist(self):
        reading = self.installation.application.reading
        reading.choose("test", "Work/Folder", "none")
        self.assertEqual([item["path"] for item in self.ask("list", place=self.place, path="")[1]["entries"]], ["news.md"])
        for question, body in (("list", {"path": "Folder"}), ("read", {"path": "Folder/picture.png"}), ("file", {"path": "Folder/picture.png"}), ("trash", {"path": "Folder"}), ("write", {"path": "Folder/x.md", "text": "x"})):
            with self.subTest(question=question):
                self.assertEqual(self.ask(question, {"place": self.place, **body})[0], 404)
        reading.choose("test", "Work", "none")
        self.assertEqual(self.ask("places")[1]["places"], [])

    def test_an_end_date_a_switch_and_a_new_key(self):
        store = self.installation.application.store
        store.connection.execute("UPDATE users SET expires=? WHERE id=?", (time.time() - 1, self.identifier))
        self.assertEqual(self.ask("places")[0], 401)
        store.connection.execute("UPDATE users SET expires=?, disabled=1 WHERE id=?", (time.time() + 60, self.identifier))
        self.assertEqual(self.ask("places")[0], 401)
        self.assertEqual([event["refused"] for event in self.log() if event.get("ask") == "enter"], ["switched_off", "expired"])
        store.connection.execute("UPDATE users SET disabled=0 WHERE id=?", (self.identifier,))
        status, answer = self.installation.json("POST", "/api/v1/users/key", {"id": self.identifier})
        self.assertEqual((status, self.ask("places")[0], self.ask("places", key=answer["key"])[0]), (200, 401, 200))

    def test_what_the_administrator_arranges(self):
        scopes = [{"root": "test", "folder": "Work", "writable": False}]
        for body in ({"expires": time.time() - 5}, {"expires": time.time() + 400 * 86400}, {}, {"expires": time.time() + 60, "admin": True}, {"expires": time.time() + 60, "sharing": True}):
            with self.subTest(body=body):
                self.assertEqual(self.installation.json("PUT", "/api/v1/users", {"name": "Kim", "agent": True, "scopes": scopes, **body})[0], 400)
        status, made = self.installation.json("PUT", "/api/v1/users", {"name": "Kim", "agent": True, "scopes": scopes, "expires": time.time() + 60})
        self.assertEqual(status, 200)
        self.assertFalse(self.ask("places", key=made["key"])[1]["places"][0]["writable"])
        place = self.ask("places", key=made["key"])[1]["places"][0]["place"]
        self.assertEqual(self.ask("write", {"place": place, "path": "x.md", "text": "x"}, key=made["key"])[0], 403)
        self.assertEqual(self.installation.json("POST", "/api/v1/users/remove", {"id": made["id"]})[0], 200)
        self.assertEqual(self.ask("places", key=made["key"])[0], 401)
        self.assertEqual([event["action"] for event in self.log() if event["kind"] == "rights" and event.get("phase") != "before"][:2], ["remove", "add"])


class HonestTests(AgentCase):
    def test_the_log_tells_what_was_seen(self):
        self.installation.finished_index("dragon", 2)
        self.ask("list", place=self.place, path="", why="tidying")
        self.ask("search", q="dragon")
        _, read = self.ask("read", place=self.place, path="news.md", lines=2, **{"from": 2})
        raw = self.installation.request("POST", f"{API}file", {"place": self.place, "path": "Folder/picture.png"}, headers={"Authorization": f"Bearer {self.key}"}, authenticated=False)
        self.assertEqual((raw[0], raw[2], raw[1]["X-Loci-Log"].isdigit()), (200, b"\x89PNG\x00\xff", True))
        self.ask("read", place=self.place, path="Folder/picture.png")
        self.ask("read", place="test", path="Secret/diary.txt")
        self.assertEqual((read["text"], read["from"], read["to"], read["lines"]), ("line two\nthe dragon sleeps\n", 2, 3, 4))
        outside, unreadable, picture, piece, search, listing = self.log()[1:7]
        self.assertEqual((listing["who"], listing["name"], listing["why"], listing["given"]["names"]), (self.identifier, "Robin", "tidying", ["Folder", "news.md"]))
        self.assertEqual(search["given"]["found"][0]["file"], ["test", "Work/news.md"])
        self.assertIn("the dragon sleeps", search["given"]["found"][0]["passage"])
        self.assertEqual((piece["given"]["file"], piece["given"]["lines"], piece["given"]["sha256"]), (["test", "Work/news.md"], [2, 3], hashlib.sha256(NEWS.encode()).hexdigest()))
        self.assertEqual(picture["given"]["bytes"], 6)
        self.assertEqual((unreadable["refused"], outside["refused"], outside["asked"]["path"]), ("no_text", "unknown_root", "Secret/diary.txt"))

    def test_a_change_is_announced_and_told(self):
        _, made = self.ask("write", {"place": self.place, "path": "new.md", "text": "one"})
        self.assertEqual(self.ask("write", {"place": self.place, "path": "new.md", "text": "two"})[0], 409)
        self.assertEqual(self.ask("write", {"place": self.place, "path": "new.md", "text": "two", "expected": made["sha256"]})[0], 200)
        self.assertEqual(self.ask("write", {"place": self.place, "path": "new.md", "text": "three", "expected": made["sha256"]})[0], 409)
        self.assertEqual((self.root / "Work/new.md").read_text(), "two")
        self.assertEqual(len(self.installation.application.store.versions("test", "Work/new.md")), 1)
        self.ask("folder", {"place": self.place, "path": "Folder/New"})
        self.ask("move", {"place": self.place, "path": "new.md", "to": "Folder/New"})
        self.ask("rename", {"place": self.place, "path": "Folder/New/new.md", "name": "old.md"})
        self.assertTrue((self.root / "Work/Folder/New/old.md").exists())
        self.assertEqual(self.ask("trash", {"place": self.place, "path": "Folder/New"})[0], 200)
        events = [(event["ask"], event.get("phase"), event.get("refused")) for event in reversed(self.log()) if event["kind"] == "agent" and event["ask"] != "places"]
        self.assertEqual(events, [
            ("write", "before", None), ("write", "after", None), ("write", "before", None), ("write", "after", "conflict"), ("write", "before", None), ("write", "after", None),
            ("write", "before", None), ("write", "after", "conflict"), ("folder", "before", None), ("folder", "after", None), ("move", "before", None), ("move", "after", None),
            ("rename", "before", None), ("rename", "after", None), ("trash", "before", None), ("trash", "after", None)])
        self.assertEqual(self.installation.json("GET", "/api/v1/trash")[1]["entries"][0]["original_path"], "Work/Folder/New")

    def test_without_a_log_nothing_is_given_and_nothing_changes(self):
        self.installation.stop_witness()
        before = sorted(str(path) for path in self.root.rglob("*"))
        for answer in (self.ask("places"), self.ask("read", place=self.place, path="news.md"), self.ask("trash", {"place": self.place, "path": "news.md"}), self.ask("write", {"place": self.place, "path": "x.md", "text": "x"})):
            self.assertEqual((answer[0], answer[1]["error"]), (503, "log_unavailable"))
            self.assertNotIn("dragon", json.dumps(answer[1]))
        self.assertEqual(sorted(str(path) for path in self.root.rglob("*")), before)
        self.assertEqual(self.installation.json("GET", "/api/v1/list?root=test&path=")[0], 200)  # a person goes on
        self.installation.start_witness()
        self.assertEqual(self.ask("places")[0], 200)

    def test_a_full_disk_is_no_log_either(self):
        with mock.patch.object(Ledger, "add", side_effect=OSError(28, "no space")):
            self.assertEqual(self.ask("read", place=self.place, path="news.md")[0], 503)

    def test_reading_it_asks_for_the_password_and_is_written_down(self):
        read = lambda password, **more: self.installation.json("POST", "/api/v1/log/read", {"password": password, **more})
        self.assertEqual(read("wrong")[0], 403)
        status, found = read(PASSWORD, who=self.identifier)
        self.assertEqual((status, found["chain"]["broken"], {event["who"] for event in found["entries"]}), (200, None, {self.identifier}))
        self.assertEqual([event["action"] for event in self.log() if event["kind"] == "log"][:3], ["read", "read", "refused"])
        for _ in range(4):
            read("wrong")
        self.assertEqual(read(PASSWORD)[0], 429)
        self.assertEqual(self.installation.json("POST", "/api/v1/log/create", {"password": "a new one, to take it over"})[0], 409)
        self.assertEqual(self.installation.json("GET", "/api/v1/log", authenticated=False)[0], 403)

    def test_the_witness_knows_no_question_that_takes_away(self):
        audit = self.installation.application.audit
        for question in ("delete", "clear", "write", "prune", "key", "unlock"):
            with self.subTest(question=question), self.assertRaises(AppError):
                audit.ask(question)
        number = audit.tell({"n": 1, "at": "1999-01-01", "unreadable": True, "text": "x"})
        told = next(event for event in self.log() if event.get("text") == "x")
        self.assertEqual((told["n"], told["at"][:2], "unreadable" in told), (number, "20", False))

    def test_the_head_can_be_noted_elsewhere(self):
        command = [sys.executable, "-m", "loci.witness", "--socket", str(self.installation.base / "witness.sock"), "head"]
        noted = subprocess.run(command, capture_output=True, text=True, check=True, env=dict(os.environ)).stdout.strip()
        self.ask("places")
        check = [sys.executable, "-m", "loci.witness", "--folder", str(self.installation.ledger), "check", "--head", noted]
        self.assertEqual(subprocess.run(check, capture_output=True, env=dict(os.environ)).returncode, 0)

    def test_the_program_of_the_witness_stands_alone(self):
        """install-witness.sh takes three files; an import of anything else would break it there and not here."""
        with tempfile.TemporaryDirectory(prefix="loci-alone-") as folder:
            package = Path(folder, "loci")
            package.mkdir()
            for name in ("__init__", "ledger", "witness"):
                (package / f"{name}.py").write_bytes((Path(tool.__file__).parent / f"{name}.py").read_bytes())
            result = subprocess.run([sys.executable, "-P", "-m", "loci.witness", "--folder", f"{folder}/log", "check"], capture_output=True, text=True, env={"PYTHONPATH": folder, "PATH": "/usr/bin"})
            self.assertIn("There is no log here", result.stdout)

    def test_many_at_the_same_time_keep_the_chain(self):
        workers = [threading.Thread(target=lambda: [self.ask("places") for _ in range(5)]) for _ in range(6)]
        [worker.start() for worker in workers]
        [worker.join() for worker in workers]
        chain = self.installation.application.audit.ask("read", reader="t", password=PASSWORD)["chain"]
        self.assertEqual((chain["broken"], chain["lines"]), (None, 32))


class ToolTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.key_file = self.installation.base / "agent.key"
        self.key_file.write_text(self.key + "\n")
        self.key_file.chmod(0o600)
        self.environment = {**os.environ, "LOCI_URL": f"http://127.0.0.1:{self.installation.port}", "LOCI_KEY_FILE": str(self.key_file)}

    def run_tool(self, *arguments, text=None):
        return subprocess.run([sys.executable, tool.__file__, *arguments], input=text, capture_output=True, text=True, env=self.environment)

    def test_the_command_line(self):
        self.assertIn("Work\tread and write", self.run_tool("places").stdout)
        self.assertEqual(self.run_tool("list", f"{self.place}:").stdout, "Folder/\nnews.md\n")
        self.assertEqual(self.run_tool("read", f"{self.place}:news.md", "--from", "3", "--lines", "1", "--why", "looking").stdout, "the dragon sleeps\n")
        self.installation.finished_index("dragon", 2)
        self.assertIn("news.md\n    ", self.run_tool("search", "dragon").stdout)
        self.assertEqual(self.run_tool("write", f"{self.place}:Folder/letter.md", text="Hi é\n").returncode, 0)
        self.assertEqual((self.root / "Work/Folder/letter.md").read_text(), "Hi é\n")
        refused = self.run_tool("read", f"{self.place}:../Secret/diary.txt")
        self.assertEqual((refused.returncode, refused.stdout), (1, ""))
        self.key_file.chmod(0o644)
        self.assertIn("chmod 600", self.run_tool("places").stderr)

    def test_the_key_only_travels_safely(self):
        with self.assertRaises(tool.Problem):
            tool.Loci("http://files.example.net", "x")

    def test_mcp(self):
        messages = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
                    {"id": 3, "method": "tools/call", "params": {"name": "read", "arguments": {"place": self.place, "path": "news.md", "why": "reading"}}},
                    {"id": 4, "method": "tools/call", "params": {"name": "write", "arguments": {"place": self.place, "path": "mcp.md", "text": "via mcp"}}},
                    {"id": 5, "method": "tools/call", "params": {"name": "read", "arguments": {"place": "test", "path": "Secret/diary.txt"}}}, {"id": 6, "method": "nonsense"}]
        result = self.run_tool("mcp", text="".join(json.dumps({"jsonrpc": "2.0", **message}) + "\n" for message in messages))
        answers = {reply["id"]: reply for reply in map(json.loads, result.stdout.splitlines())}
        self.assertEqual(sorted(answers), [1, 2, 3, 4, 5, 6])
        self.assertEqual({item["name"] for item in answers[2]["result"]["tools"]}, set(tool.TOOLS))
        self.assertIn("the dragon sleeps", answers[3]["result"]["content"][0]["text"])
        self.assertEqual((self.root / "Work/mcp.md").read_text(), "via mcp")
        self.assertTrue(answers[5]["result"]["isError"])
        self.assertIn("error", answers[6])
        self.assertIn("reading", [event.get("why") for event in self.log()])


if __name__ == "__main__":
    unittest.main()
