"""A traceless place (traceless.py): there only while mounted, for the owner, to look at; Loci keeps nothing of it."""

import http.client
import os
import shutil
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from helpers import Installation

from loci import traceless
from loci.accounts import User
from loci.app import Application
from loci.config import load_config
from loci.errors import AppError
from loci.web import FileResponse, Parameters

HIDDEN_NAME = "zz-secret-name-7d1"  # a name that must not end up anywhere in Loci's own files


class TracelessTests(unittest.TestCase):
    def setUp(self):
        self.mounted = mock.patch.object(traceless, "_mount", return_value="7")
        self.mounted.start()
        self.addCleanup(mock.patch.stopall)
        self.addCleanup(traceless._released.clear)
        self.addCleanup(traceless._seen.clear)
        self.folder = Path(tempfile.mkdtemp(prefix="loci-window-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        (self.folder / f"{HIDDEN_NAME}.txt").write_text(f"the text of {HIDDEN_NAME}")
        (self.folder / f"{HIDDEN_NAME} folder").mkdir()
        self.installation = Installation(traceless_roots={"window": self.folder})
        self.addCleanup(self.installation.close)
        (self.installation.root / "kept.txt").write_text("elsewhere")

    def closed_and_opened_again(self, number="8"):
        """The window closes (the watcher sees nothing mounted) and opens again with another mount."""
        with mock.patch.object(traceless, "_mount", return_value=None):
            traceless._observe(self.installation.config.roots["window"])  # what the watcher does every second
        self.assertNotIn("window", traceless._released)
        return mock.patch.object(traceless, "_mount", return_value=number)

    def roots(self):
        return {root["id"]: root for root in self.installation.json("GET", "/api/v1/bootstrap")[1]["roots"]}

    def ask(self, name, body):
        return self.installation.json("POST", f"/api/v1/ask/{name}", body)

    def test_the_configuration_makes_it_read_only_and_unindexed(self):
        root = self.installation.config.roots["window"]
        self.assertEqual((root.traceless, root.writable, root.index_content, root.indexed, root.collections), (True, False, False, False, ()))

    def test_only_while_mounted(self):
        self.assertTrue(self.roots()["window"]["traceless"])
        self.assertEqual(self.ask("list", {"root": "window", "path": ""})[0], 200)
        with mock.patch.object(traceless, "_mount", return_value=None):
            self.assertNotIn("window", self.roots())
            self.assertEqual(self.ask("list", {"root": "window", "path": ""})[0], 404)
            self.assertEqual(self.installation.request("GET", f"/api/v1/download?root=window&path={HIDDEN_NAME}.txt")[0], 404)
        self.assertIn("window", self.roots())

    def test_a_signal_lets_go_until_it_is_mounted_again(self):
        traceless.release(self.installation.config.roots.values())
        self.assertNotIn("window", self.roots())
        self.assertEqual(self.ask("list", {"root": "window", "path": ""})[0], 404)
        with mock.patch.object(traceless, "_mount", return_value="8"):  # another mount, but it was never seen gone: still hidden
            self.assertNotIn("window", self.roots())
        with self.closed_and_opened_again():
            self.assertIn("window", self.roots())

    def test_a_folder_on_the_same_disk_is_not_mounted(self):
        self.mounted.stop()
        self.assertFalse(traceless.mounted(self.folder))
        self.assertNotIn("window", self.roots())

    def test_looking_works_and_nobody_keeps_a_copy(self):
        status, listed = self.ask("list", {"root": "window", "path": ""})
        self.assertEqual(status, 200)
        self.assertTrue(all(entry["traceless"] for entry in listed["entries"]))
        for kind in ("preview", "download"):
            status, headers, content = self.installation.request("GET", f"/api/v1/{kind}?root=window&path={HIDDEN_NAME}.txt")
            self.assertEqual((status, headers["Cache-Control"], content), (200, "no-store", f"the text of {HIDDEN_NAME}".encode()))

    def test_whatever_would_leave_a_trace_is_refused(self):
        name = f"{HIDDEN_NAME}.txt"
        for method, path, body in (
            ("POST", "/api/v1/favorite", {"root": "window", "path": name, "enabled": True}),
            ("POST", "/api/v1/shares", {"root": "window", "path": name}),
            ("POST", "/api/v1/copy", {"items": [{"root": "window", "path": name}], "root": "test", "path": ""}),
            ("POST", "/api/v1/reading", {"root": "window", "path": "", "level": "none"}),
            ("POST", "/api/v1/selection", {"items": [{"root": "window", "path": name}]}),
            ("POST", "/api/v1/ask/chat", {"root": "window", "path": name}),
            ("POST", "/api/v1/ask/alike", {"root": "window", "path": name}),
            ("POST", "/api/v1/upload", None),
        ):
            with self.subTest(path=path):
                self.assertIn(self.installation.json(method, path, body)[0], (400, 403, 404, 415))
        self.assertEqual(self.installation.request("GET", f"/api/v1/thumbnail?root=window&path={name}")[0], 403)
        self.assertEqual(self.installation.request("GET", f"/api/v1/folder.zip?root=window&path={HIDDEN_NAME} folder")[0], 403)
        self.assertFalse((self.installation.root / name).exists())

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_after_a_session_nothing_of_it_is_in_lokis_own_files(self):
        self.ask("list", {"root": "window", "path": ""})
        self.ask("list", {"root": "window", "path": f"{HIDDEN_NAME} folder"})
        self.installation.request("GET", f"/api/v1/preview?root=window&path={HIDDEN_NAME}.txt")
        self.installation.request("GET", f"/api/v1/download?root=window&path={HIDDEN_NAME}.txt")
        self.ask("document", {"root": "window", "path": f"{HIDDEN_NAME}.txt"})
        self.installation.json("POST", "/api/v1/favorite", {"root": "window", "path": f"{HIDDEN_NAME}.txt", "enabled": True})
        self.installation.finished_index()
        self.assertEqual(self.installation.json("GET", "/api/v1/activity")[1]["entries"], [])
        self.assertEqual(self.ask("search", {"q": HIDDEN_NAME})[1]["entries"], [])
        data = self.installation.config.data_dir
        found = [path.name for path in data.rglob("*") if path.is_file() and HIDDEN_NAME.encode() in path.read_bytes()]
        self.assertEqual(found, [])
        with sqlite3.connect(data / "loci.db") as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM activity").fetchone()[0], 0)

    def test_only_the_owner_has_it(self):
        accounts = self.installation.application.accounts
        roots = lambda user: [scope.id for scope in accounts.scopes(user)]  # noqa: E731
        owner = User(id="owner", name="owner", admin=True, sharing=True)
        self.assertIn("window", roots(owner))
        self.assertNotIn("window", roots(replace(owner, id="someone")))
        with mock.patch.object(traceless, "_mount", return_value=None):
            self.assertNotIn("window", roots(owner))

    def test_a_download_stops_when_it_is_let_go_of(self):
        big = self.folder / "big.bin"
        big.write_bytes(b"x" * (3 * 1024 * 1024))
        answers = iter([True])  # still there for the first piece, let go of before the second
        routes = self.installation.application.routes
        with mock.patch.dict(routes, {("GET", "/api/v1/download"): lambda *_: FileResponse(big, "big.bin", plain=True, still=lambda: next(answers, False))}):
            with self.assertRaises(http.client.IncompleteRead) as stopped:
                self.installation.request("GET", "/api/v1/download?root=window&path=big.bin")
        self.assertEqual((len(stopped.exception.partial), stopped.exception.expected), (256 * 1024, 3 * 1024 * 1024 - 256 * 1024))

    def test_the_screen_gets_addresses_that_die_with_the_place(self):
        """What the screen uses to look (not an address the tests make up), and worth nothing once let go of."""
        entries = {entry["name"]: entry for entry in self.ask("list", {"root": "window", "path": ""})[1]["entries"]}
        ref = entries[f"{HIDDEN_NAME}.txt"]["ref"]
        for kind in ("preview", "download"):
            self.assertEqual(self.installation.request("GET", f"/api/v1/{kind}?ref={ref}", literal=True)[0], 200)
        traceless.release(self.installation.config.roots.values())
        with self.closed_and_opened_again():  # there again, but the old address is not
            self.assertIn("window", self.roots())
            self.assertEqual(self.installation.request("GET", f"/api/v1/download?ref={ref}", literal=True)[0], 404)

    def test_a_reused_mount_number_does_not_keep_it_hidden(self):
        """The kernel gives mount numbers out again; once the watcher saw nothing there, the same number is a new mount."""
        traceless.release(self.installation.config.roots.values())
        self.assertNotIn("window", self.roots())
        with mock.patch.object(traceless, "_mount", return_value=None):
            traceless._observe(self.installation.config.roots["window"])
        self.assertIn("window", self.roots())  # "7" again, now a new mount

    def test_no_agent_scope_and_no_pdf_and_nothing_in_the_log(self):
        application = self.installation.application
        with mock.patch.object(application.audit, "tell") as told:
            with self.assertRaises(Exception) as refused:
                application._save_agent(None, {"name": "Kim", "agent": True, "scopes": [{"root": "window", "folder": f"{HIDDEN_NAME} folder"}]})
        self.assertEqual(getattr(refused.exception, "status", None), 404)  # as if it did not exist
        told.assert_not_called()
        status, _ = self.installation.json("POST", "/api/v1/document/pdf", {"name": "a.md", "root": "window", "path": f"{HIDDEN_NAME}.txt", "document": {"type": "doc", "content": []}})
        self.assertIn(status, (403, 501))  # 501: no PDFs on Windows at all

    def test_letting_go_closes_a_sending_that_waits_for_a_slow_client(self):
        import socket
        one, other = socket.socketpair()
        self.addCleanup(one.close)
        self.addCleanup(other.close)
        traceless.sending(one)
        traceless.release(self.installation.config.roots.values())
        with self.assertRaises(OSError):
            one.sendall(b"x" * 1024)  # shut down under the sending
        traceless.sent(one)

    @unittest.skipUnless(hasattr(__import__("signal"), "SIGUSR1"), "no SIGUSR1 on Windows")
    def test_sigusr1_does_not_stop_loci_without_a_traceless_place(self):
        import signal
        previous = signal.getsignal(signal.SIGUSR1)
        self.addCleanup(signal.signal, signal.SIGUSR1, previous)
        traceless.listen([])
        self.assertNotEqual(signal.getsignal(signal.SIGUSR1), signal.SIG_DFL)

    def test_every_request_starts_without_looking(self):
        """A thread answers more than one request on a connection; what the last one might do is never left over."""
        traceless.looking.set(True)
        self.installation.application.dispatch("GET", "/health", Parameters.of({}), None)
        self.assertFalse(traceless.looking.get())

    def test_an_opened_document_has_an_address_that_dies_with_the_place(self):
        status, opened = self.ask("document", {"root": "window", "path": f"{HIDDEN_NAME}.txt"})
        self.assertEqual(status, 200)
        traceless.release(self.installation.config.roots.values())
        with self.closed_and_opened_again():
            self.assertEqual(self.installation.request("GET", f"/api/v1/download?ref={opened['ref']}", literal=True)[0], 404)

    def test_the_reading_choices_do_not_list_it(self):
        status, answer = self.ask("reading", {})
        self.assertEqual(status, 200)
        self.assertNotIn("window", [folder.get("root") for folder in answer["folders"]])
        self.assertNotIn("Window", [folder["name"] for folder in answer["folders"]])

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_what_was_remembered_before_it_became_traceless_goes_at_the_start(self):
        store = self.installation.application.store
        store.favorite("owner", "window", f"{HIDDEN_NAME}.txt", True)
        store.set_reading("window", f"{HIDDEN_NAME} folder", "none")
        again = Application(self.installation.config)
        self.addCleanup(again.close)
        with sqlite3.connect(self.installation.config.data_dir / "loci.db") as connection:
            left = sum(connection.execute(f"SELECT count(*) FROM {table} WHERE root='window'").fetchone()[0] for table in ("favorites", "reading", "shares", "scopes"))
        self.assertEqual(left, 0)

    def test_an_agent_scope_in_any_shape_is_refused_before_the_log(self):
        application = self.installation.application
        for scopes in ([{"root": "window"}], {"root": "window"}, [["window", ""]], [{"place": {"root": "window"}}]):
            with self.subTest(scopes=scopes), mock.patch.object(application.audit, "tell") as told:
                with self.assertRaises(AppError):
                    application._save_agent(None, {"name": "Kim", "agent": True, "scopes": scopes})
                told.assert_not_called()

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_versions_or_trash_stop_the_start_instead_of_being_wiped(self):
        with sqlite3.connect(self.installation.config.data_dir / "loci.db") as connection:
            columns = [row[1] for row in connection.execute("PRAGMA table_info(versions)")]
            values = {"root": "window", "path": "a.txt", "object": "", "created": 0, "size": 1, "id": "v1", "digest": "x", "name": "a.txt"}
            connection.execute(f"INSERT INTO versions({','.join(columns)}) VALUES ({','.join('?' * len(columns))})", [values.get(column, 0) for column in columns])
        with self.assertRaises(RuntimeError) as stopped:
            Application(self.installation.config)
        self.assertIn("versions: 1", str(stopped.exception))
        with sqlite3.connect(self.installation.config.data_dir / "loci.db") as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM versions WHERE root='window'").fetchone()[0], 1)

    def test_nobody_learns_that_it_exists(self):
        status, health = self.installation.json("GET", "/health")
        self.assertEqual((status, health["roots"]), (200, 1))
        with mock.patch.object(traceless, "_mount", return_value=None):  # closed, and its folder cannot be read
            self.assertEqual(self.installation.json("GET", "/health")[0], 200)

    def test_an_address_made_with_the_lasting_key_is_refused(self):
        lasting = self.installation.application.references.make("window", f"{HIDDEN_NAME}.txt")
        self.assertEqual(self.installation.request("GET", f"/api/v1/download?ref={lasting}", literal=True)[0], 404)

    def test_a_folder_named_like_it_elsewhere_can_be_given(self):
        self.installation.application._not_traceless([{"root": "test", "folder": "window", "label": "window"}])

    def test_unknown_and_traceless_roots_are_refused_alike_and_before_the_log(self):
        application = self.installation.application
        answers = []
        for root in ("window", "nothing-here"):
            with mock.patch.object(application.audit, "tell") as told, self.assertRaises(AppError) as refused:
                application._save_agent(None, {"name": "Kim", "agent": True, "scopes": [{"root": root, "folder": ""}]})
            told.assert_not_called()
            answers.append((refused.exception.status, str(refused.exception)))
        self.assertEqual(answers[0], answers[1])

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_the_first_time_it_is_traceless_its_undo_steps_and_thumbnails_go(self):
        store = self.installation.application.store
        with store.transaction() as connection:
            connection.execute("INSERT INTO journal(id, created, action, steps, user) VALUES ('j1', 0, 'move', ?, 'owner')", ('[{"root": "window", "path": "a"}]',))
        store.set_system("traceless", [])
        pictures = self.installation.config.data_dir / "thumbnails"
        pictures.mkdir(exist_ok=True)
        (pictures / "x.webp").write_bytes(b"old")
        again = Application(self.installation.config)
        self.addCleanup(again.close)
        with sqlite3.connect(self.installation.config.data_dir / "loci.db") as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM journal WHERE id='j1'").fetchone()[0], 0)
        self.assertFalse((pictures / "x.webp").exists())
        self.assertEqual(again.store.system("traceless"), ["window"])

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_a_half_done_move_there_stops_the_start(self):
        self.installation.application.store.set_system("moving", [{"root": "window", "path": "a"}, {"root": "test", "path": "a"}])
        with self.assertRaises(RuntimeError):
            Application(self.installation.config)

    def test_a_scope_of_another_shape_is_refused_before_the_log(self):
        application = self.installation.application
        for scopes in ("window", {"window": ""}, [["window"]], [{"root": ["window"]}], [{"root": "test", "folder": ["window"]}]):
            with self.subTest(scopes=scopes), mock.patch.object(application.audit, "tell") as told, self.assertRaises(AppError) as refused:
                application._save_agent(None, {"name": "Kim", "agent": True, "scopes": scopes})
            self.assertEqual(refused.exception.status, 400)
            told.assert_not_called()

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_traceless_again_after_a_while_without_is_new_again(self):
        store = self.installation.application.store
        self.assertEqual(store.system("traceless"), ["window"])
        store.set_system("traceless", [])  # as if it was an ordinary place in between
        with store.transaction() as connection:
            connection.execute("INSERT INTO journal(id, created, action, steps, user) VALUES ('j2', 0, 'copy', ?, 'owner')", ('[{"root": "window", "path": "b"}]',))
        index = self.installation.application.index
        with index.lock:
            index.writer.execute("INSERT INTO entries(root, path, name, extension, is_dir, size, modified, text_state, seen, reads) VALUES ('window', ?, ?, '.txt', 0, 1, 0, 'none', 0, 0)",
                                 (f"{HIDDEN_NAME}.txt", f"{HIDDEN_NAME}.txt"))
        again = Application(self.installation.config)
        self.addCleanup(again.close)
        with sqlite3.connect(self.installation.config.data_dir / "loci.db") as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM journal WHERE id='j2'").fetchone()[0], 0)
        search = next(path for path in (self.installation.config.cache_dir or self.installation.config.data_dir).rglob("search.db"))
        with sqlite3.connect(search) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM entries WHERE root='window'").fetchone()[0], 0)
        self.assertNotIn(HIDDEN_NAME.encode(), search.read_bytes())

    def test_without_sigusr1_loci_still_starts(self):
        with mock.patch("loci.traceless.signal", spec=["signal", "SIG_DFL"]) as without:
            traceless.listen(self.installation.config.roots.values())  # as on Windows: no SIGUSR1 at all
        without.signal.assert_not_called()

    def test_a_new_mount_without_a_signal_makes_old_addresses_worthless(self):
        entries = {entry["name"]: entry for entry in self.ask("list", {"root": "window", "path": ""})[1]["entries"]}
        ref = entries[f"{HIDDEN_NAME}.txt"]["ref"]
        with mock.patch.object(traceless, "_mount", return_value=None):
            self.assertNotIn("window", self.roots())  # closed without SIGUSR1
        with mock.patch.object(traceless, "_mount", return_value="9"):
            self.assertIn("window", self.roots())
            self.assertEqual(self.installation.request("GET", f"/api/v1/download?ref={ref}", literal=True)[0], 404)

    def test_the_watcher_sees_a_remount_with_the_same_number(self):
        """Closed and opened again between two requests, with the number the kernel gave out again: the addresses die."""
        root = self.installation.config.roots["window"]
        entries = {entry["name"]: entry for entry in self.ask("list", {"root": "window", "path": ""})[1]["entries"]}
        ref = entries[f"{HIDDEN_NAME}.txt"]["ref"]
        with mock.patch.object(traceless, "_mount", return_value=None):
            traceless._observe(root)  # the watcher, during the second the window was closed
        self.assertEqual(self.installation.request("GET", f"/api/v1/download?ref={ref}", literal=True)[0], 404)  # "7" again

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_a_scoped_journal_and_a_given_name_go_too(self):
        store = self.installation.application.store
        store.set_system("traceless", [])
        store.set_system("names", {"window": f"{HIDDEN_NAME} place"})
        with store.transaction() as connection:
            connection.execute("INSERT INTO scopes(id, user, root, folder, label, writable) VALUES ('s-old', 'kim', 'window', '', 'x', 0)")
            connection.execute("INSERT INTO journal(id, created, action, steps, user) VALUES ('j3', 0, 'move', ?, 'kim')", ('[{"root": "s-old", "path": "b"}]',))
        again = Application(self.installation.config)
        self.addCleanup(again.close)
        with sqlite3.connect(self.installation.config.data_dir / "loci.db") as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM journal WHERE id='j3'").fetchone()[0], 0)
        self.assertNotIn("window", again.store.system("names") or {})
        self.assertNotIn(HIDDEN_NAME.encode(), (self.installation.config.data_dir / "loci.db").read_bytes())

    def test_an_address_read_just_before_the_key_changed_does_not_get_the_file(self):
        application = self.installation.application
        traceless.looking.set(True)
        self.addCleanup(traceless.looking.set, False)
        self.addCleanup(traceless.decoded.set, None)
        root = application.desk(application.accounts.user("owner")).fs.root("window")
        traceless.decoded.set(application.references.generation)
        application.references.forget_fleeting()  # the swap, between reading the address and sending the file
        with self.assertRaises(AppError):
            application._traceless(root, self.folder / f"{HIDDEN_NAME}.txt", inline=False)

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_undo_steps_of_a_scope_taken_away_earlier_go_too(self):
        store = self.installation.application.store
        store.set_system("traceless", [])
        with store.transaction() as connection:
            connection.execute("INSERT INTO journal(id, created, action, steps, user) VALUES ('j4', 0, 'move', ?, 'kim')", ('[{"root": "s-gone", "path": "c"}]',))
            connection.execute("INSERT INTO journal(id, created, action, steps, user) VALUES ('j5', 0, 'move', ?, 'owner')", ('[{"root": "test", "path": "d"}]',))
        again = Application(self.installation.config)
        self.addCleanup(again.close)
        with sqlite3.connect(self.installation.config.data_dir / "loci.db") as connection:
            self.assertEqual({row[0] for row in connection.execute("SELECT id FROM journal WHERE id IN ('j4', 'j5')")}, {"j5"})

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_a_move_into_it_and_old_lasting_addresses_go_too(self):
        store = self.installation.application.store
        old = self.installation.application.references.make("test", "kept.txt")
        store.set_system("traceless", [])
        with store.transaction() as connection:
            connection.execute("INSERT INTO journal(id, created, action, steps, user) VALUES ('j6', 0, 'move', ?, 'owner')",
                               ('[{"root": "test", "old": "a", "new_root": "window", "new": "b"}]',))
            connection.execute("INSERT INTO journal(id, created, action, steps, user) VALUES ('j7', 0, 'rename', ?, 'owner')",
                               ('[{"root": "test", "old": "window", "new_root": "test", "new": "x"}]',))
        again = Application(self.installation.config)
        self.addCleanup(again.close)
        with sqlite3.connect(self.installation.config.data_dir / "loci.db") as connection:
            self.assertEqual({row[0] for row in connection.execute("SELECT id FROM journal WHERE id IN ('j6', 'j7')")}, {"j7"})  # a folder named like it is fine
        with self.assertRaises(AppError):
            again.references.read(old)

    @unittest.skipIf(os.name == "nt", "Windows keeps the files of a running installation locked; a second one cannot open them")
    def test_a_first_start_that_stops_early_is_done_again(self):
        from loci.references import References
        store = self.installation.application.store
        store.set_system("traceless", [])
        with mock.patch.object(References, "renew", side_effect=OSError("disk full")), self.assertRaises(OSError):
            Application(self.installation.config)
        self.assertEqual(store.system("traceless"), [])  # not marked: the next start renews the key after all
        again = Application(self.installation.config)
        self.addCleanup(again.close)
        self.assertEqual(again.store.system("traceless"), ["window"])

    def test_load_config_keeps_traceless_from_a_file(self):
        config = load_config(self.installation.config_path)
        self.assertTrue(config.roots["window"].traceless)


if __name__ == "__main__":
    unittest.main()
