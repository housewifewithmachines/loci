from __future__ import annotations

from contextlib import closing
from io import BytesIO
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

from loci import workspace
from loci.errors import AppError, Conflict
from loci.fs import validate_relative
from loci.store import MIGRATIONS, SCHEMA, Store
from loci.workspace import STALE_SECONDS
from helpers import Installation


def item(path, root="test"):
    return {"root": root, "path": path}


class Case(unittest.TestCase):
    options = {}

    def setUp(self):
        self.installation = Installation(**self.options)
        self.root = self.installation.root
        self.fs = self.installation.application.fs
        self.store = self.installation.application.store
        self.operations = self.installation.application.operations

    def tearDown(self):
        self.installation.close()

    def upload(self, name, content, conflict="fail", folder=""):
        return self.operations.upload("test", folder, name, BytesIO(content), len(content), conflict)

    def visible(self):
        """Every file under the root that belongs to the user."""
        return sorted(path.relative_to(self.root).as_posix() for path in self.root.rglob("*") if ".loci" not in path.parts)


class PathTests(Case):
    def test_traversal_and_absolute_paths_are_refused(self):
        for path in ("../outside", "/etc/passwd", "a/../../b", "a//../b", ".loci/trash", "a/.loci-save-x"):
            with self.subTest(path=path), self.assertRaises(AppError):
                validate_relative(path)
        self.assertEqual(validate_relative(""), "")

    def test_symlink_cannot_escape_root(self):
        outside = self.installation.base / "outside.txt"
        outside.write_text("do not read")
        (self.root / "link.txt").symlink_to(outside)
        with self.assertRaises(AppError):
            self.fs.read_bytes("test", "link.txt", 100)

    def test_folders_come_first_in_every_order(self):
        (self.root / "zz-folder").mkdir()
        (self.root / "a.txt").write_text("aa")
        for sort in ("name", "modified", "size"):
            for direction in ("asc", "desc"):
                with self.subTest(sort=sort, direction=direction):
                    listing = self.fs.list("test", "", sort=sort, direction=direction)
                    self.assertEqual([entry["name"] for entry in listing["entries"]], ["zz-folder", "a.txt"])

    def test_the_workspace_is_never_listed(self):
        (self.root / "a.txt").write_text("x")
        self.operations.trash([item("a.txt")])
        self.assertTrue((self.root / ".loci").is_dir())
        self.assertEqual(self.fs.list("test", "", show_hidden=True)["entries"], [])
        self.assertEqual(self.fs.folders("test", "", show_hidden=True)["folders"], [])


class UploadTests(Case):
    def test_short_upload_never_replaces_existing_file(self):
        (self.root / "note.txt").write_text("original")
        with self.assertRaises(AppError):
            self.operations.upload("test", "", "note.txt", BytesIO(b"short"), 10, "replace")
        self.assertEqual((self.root / "note.txt").read_text(), "original")
        self.assertEqual(list((self.root / ".loci" / "incoming").iterdir()), [])

    def test_the_three_choices_for_a_name_that_exists(self):
        (self.root / "note.txt").write_text("original")
        with self.assertRaises(Conflict):
            self.upload("note.txt", b"new")
        self.assertEqual(self.upload("note.txt", b"both", "keep")["path"], "note (2).txt")
        self.assertEqual(self.upload("note.txt", b"third", "keep")["path"], "note (3).txt")
        self.upload("note.txt", b"new", "replace")
        self.assertEqual((self.root / "note.txt").read_text(), "new")
        version = self.store.versions("test", "note.txt")[0]
        self.assertEqual((self.store.objects / self.store.version("test", "note.txt", version["id"])["object"]).read_text(), "original")

    def test_a_slow_upload_does_not_hold_up_other_work(self):
        started, go_on = threading.Event(), threading.Event()

        class Slow:
            def read(self, size):
                started.set()
                go_on.wait(5)
                return b"x" * size

        thread = threading.Thread(target=lambda: self.operations.upload("test", "", "slow.bin", Slow(), 10, "fail"))
        thread.start()
        started.wait(5)
        done = threading.Thread(target=lambda: self.operations.mkdir("test", "", "meanwhile"))
        done.start()
        done.join(2)
        self.assertFalse(done.is_alive())
        go_on.set()
        thread.join(5)
        self.assertEqual(self.visible(), ["meanwhile", "slow.bin"])

    def test_two_uploads_of_one_name_at_the_same_time_lose_nothing(self):
        threads = [threading.Thread(target=self.upload, args=("a.txt", str(number).encode(), "keep")) for number in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(path.read_text() for path in self.root.glob("a*.txt")), [str(number) for number in range(8)])

    def test_new_files_have_the_usual_permissions(self):
        self.upload("a.txt", b"x")
        (self.root / "by-hand.txt").write_text("x")
        self.assertEqual((self.root / "a.txt").stat().st_mode, (self.root / "by-hand.txt").stat().st_mode)


class MoveTests(Case):
    def setUp(self):
        super().setUp()
        (self.root / "from" / "child").mkdir(parents=True)
        (self.root / "to").mkdir()
        (self.root / "from" / "a.txt").write_text("a")

    def move(self, *paths, to="to", copy=False, keep_both=False):
        return self.operations.transfer([item(path) for path in paths], "test", to, copy=copy, keep_both=keep_both)

    def test_move_into_itself_is_refused(self):
        with self.assertRaises(AppError):
            self.move("from", to="from/child")
        with self.assertRaises(AppError):
            self.move("from", to="from/child", copy=True)

    def test_a_conflict_is_found_before_anything_moves(self):
        (self.root / "b.txt").write_text("b")
        (self.root / "to" / "b.txt").write_text("already here")
        with self.assertRaises(Conflict):
            self.move("from/a.txt", "b.txt")
        self.assertTrue((self.root / "from" / "a.txt").exists())
        self.assertEqual(self.move("from/a.txt", "b.txt", keep_both=True)["entries"][1]["path"], "to/b (2).txt")
        self.assertEqual((self.root / "to" / "b.txt").read_text(), "already here")

    def test_a_name_that_appears_at_the_last_moment_is_not_replaced(self):
        (self.root / "to" / "a.txt").write_text("already here")
        with mock.patch("loci.operations.os.path.lexists", return_value=False), self.assertRaises(Conflict):
            self.move("from/a.txt")
        self.assertEqual((self.root / "to" / "a.txt").read_text(), "already here")
        with self.assertRaises(Conflict):
            self.operations.rename("test", "from/a.txt", "child")
        self.assertEqual((self.root / "from" / "a.txt").read_text(), "a")

    def test_a_copy_beside_the_original_gets_a_number(self):
        self.assertEqual(self.move("from/a.txt", to="from", copy=True)["entries"][0]["path"], "from/a (2).txt")
        self.assertEqual(self.move("from", to="", copy=True)["entries"][0]["path"], "from (2)")

    def test_copy_preserves_rather_than_follows_nested_symlink(self):
        outside = self.installation.base / "outside.txt"
        outside.write_text("outside")
        (self.root / "from" / "link").symlink_to(outside)
        self.move("from", copy=True)
        self.assertTrue((self.root / "to" / "from" / "link").is_symlink())
        with self.assertRaises(AppError):
            self.fs.read_bytes("test", "to/from/link", 100)

    def test_versions_stars_and_links_follow_a_folder(self):
        self.upload("a.txt", b"second", "replace", "from")
        self.store.favorite("owner", "test", "from/a.txt", True)
        self.store.create_share("owner", "test", "from/a.txt", 9e9, None, None)
        self.move("from")
        self.assertEqual(len(self.store.versions("test", "to/from/a.txt")), 1)
        self.assertEqual([row["path"] for row in self.store.favorites("owner") + self.store.shares("owner")], ["to/from/a.txt"] * 2)

    def test_another_folder_that_starts_the_same_is_left_alone(self):
        (self.root / "from-2").mkdir()
        self.store.favorite("owner", "test", "from-2/b", True)
        self.operations.rename("test", "from", "elsewhere")
        self.assertEqual(self.store.favorites("owner")[0]["path"], "from-2/b")


@unittest.skipUnless(os.path.isdir("/dev/shm") and os.stat("/dev/shm").st_dev != os.stat(tempfile.gettempdir()).st_dev, "needs a second filesystem")
class AcrossDisksTests(unittest.TestCase):
    """Two roots on two filesystems: a move is a checked copy, and the original goes last."""

    def setUp(self):
        self.other = tempfile.TemporaryDirectory(prefix="loci-other-", dir="/dev/shm")
        self.installation = Installation(more_roots={"other": Path(self.other.name)})
        folder = self.installation.root / "folder" / "nested"
        folder.mkdir(parents=True)
        (folder / "a.txt").write_text("content")
        os.utime(folder / "a.txt", (1, 1))
        self.operations = self.installation.application.operations

    def tearDown(self):
        self.installation.close()
        self.other.cleanup()

    def test_move_and_back(self):
        result = self.operations.transfer([item("folder")], "other", "", copy=False, keep_both=False)
        moved = Path(self.other.name, "folder", "nested", "a.txt")
        self.assertEqual((moved.read_text(), moved.stat().st_mtime), ("content", 1))
        self.assertFalse((self.installation.root / "folder").exists())
        self.operations.undo(result["undo"])
        self.assertEqual((self.installation.root / "folder" / "nested" / "a.txt").read_text(), "content")
        self.assertFalse(moved.exists())

    def test_a_copy_that_differs_leaves_the_original(self):
        with mock.patch.object(workspace, "same_content", return_value=False), self.assertRaises(OSError):
            self.operations.transfer([item("folder")], "other", "", copy=False, keep_both=False)
        self.assertTrue((self.installation.root / "folder" / "nested" / "a.txt").exists())
        self.assertEqual([path for path in Path(self.other.name).rglob("*") if path.is_file()], [])

    def test_half_a_copy_from_before_a_power_cut_is_cleared_away(self):
        with mock.patch.object(workspace, "same_content", side_effect=KeyboardInterrupt), mock.patch.object(workspace, "remove_item"), self.assertRaises(KeyboardInterrupt):
            self.operations.transfer([item("folder")], "other", "", copy=False, keep_both=False)
        self.assertEqual(len([path for path in Path(self.other.name).iterdir() if path.name.startswith(".loci-save-")]), 1)
        self.operations.recover()
        self.assertEqual([path for path in Path(self.other.name).iterdir() if path.name != ".loci"], [])
        self.assertTrue((self.installation.root / "folder" / "nested" / "a.txt").exists())


class TrashTests(Case):
    def setUp(self):
        super().setUp()
        (self.root / "folder" / "nested").mkdir(parents=True)
        (self.root / "folder" / "nested" / "note.txt").write_text("safe")
        (self.root / "note.txt").write_text("keep me")

    def test_trash_and_restore(self):
        before = (self.root / "note.txt").stat()
        self.operations.trash([item("note.txt"), item("folder")])
        self.assertEqual(self.visible(), [])
        for entry in self.store.trash():
            self.operations.restore_trash(entry["id"])
        self.assertEqual(self.visible(), ["folder", "folder/nested", "folder/nested/note.txt", "note.txt"])
        after = (self.root / "note.txt").stat()
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))
        self.assertEqual(self.store.trash(), [])

    def test_the_trash_is_readable_without_loci(self):
        identifier = self.operations.trash([item("folder/nested/note.txt")])["entries"][0]
        place = self.root / ".loci" / "trash" / identifier
        self.assertEqual((place / "note.txt").read_text(), "safe")
        self.assertEqual((place / ".loci-origin").read_text().strip(), "folder/nested/note.txt")

    def test_restore_makes_the_folder_again_and_never_replaces(self):
        identifier = self.operations.trash([item("folder/nested/note.txt")])["entries"][0]
        self.operations.trash([item("folder")])
        self.operations.restore_trash(identifier)
        self.assertEqual((self.root / "folder" / "nested" / "note.txt").read_text(), "safe")
        identifier = self.operations.trash([item("note.txt")])["entries"][0]
        (self.root / "note.txt").write_text("newer")
        with self.assertRaises(Conflict):
            self.operations.restore_trash(identifier)
        self.assertEqual((self.root / "note.txt").read_text(), "newer")
        self.assertEqual(len(self.store.trash()), 2)

    def test_permanent_delete_takes_the_versions_along(self):
        self.upload("note.txt", b"second", "replace")
        identifier = self.operations.trash([item("note.txt")])["entries"][0]
        self.assertEqual(len(list(self.store.objects.iterdir())), 1)
        self.operations.delete_trash(identifier)
        self.assertEqual((self.store.trash(), list(self.store.objects.iterdir())), ([], []))
        with self.assertRaises(AppError):
            self.operations.restore_trash(identifier)

    def test_putting_back_where_something_else_lies_leaves_its_reading_choice_alone(self):
        (self.root / "Box").mkdir()
        self.store.set_reading("test", "Box", "all")
        self.operations.trash([{"root": "test", "path": "Box"}])
        (self.root / "Box").mkdir()
        self.store.set_reading("test", "Box", "none")  # another folder, and closed
        with self.assertRaises(Conflict):
            self.operations.restore_trash(self.store.trash()[0]["id"])
        self.assertEqual([row["level"] for row in self.store.rows("SELECT level FROM reading WHERE root='test' AND path='Box'")], ["none"])

    def test_how_it_was_this_morning_outlives_an_afternoon_of_saving(self):
        """Saving goes by itself every few seconds of writing: twenty versions were two minutes, and the text from before was gone."""
        from unittest import mock
        now = 1_800_000_000.0
        def keep(name, moment):
            with mock.patch("loci.store.time.time", return_value=moment):
                (self.store.objects / name).write_text(name)
                self.store.add_version("test", "diary.txt", name, 1, name)
        keep("last week", now - 7 * 86400)
        keep("this morning", now - 6 * 3600)
        for number in range(300):
            keep(f"autosave {number}", now + number * 5)
        kept = [version["sha256"] for version in self.store.versions("test", "diary.txt")]
        self.assertEqual(kept[:20], [f"autosave {number}" for number in range(299, 279, -1)])
        self.assertTrue({"last week", "this morning", "autosave 0"} <= set(kept), kept[20:])
        self.assertLess(len(kept), 26)
        self.assertEqual(sorted(path.name for path in self.store.objects.iterdir() if path.name in kept or path.name.startswith("autosave")), sorted(kept))

    def test_empty_trash(self):
        self.operations.trash([item("note.txt"), item("folder")])
        self.assertEqual(self.operations.empty_trash(), 2)
        self.assertEqual(list((self.root / ".loci" / "trash").iterdir()), [])

    def test_after_a_power_cut(self):
        """The row was written, the move was not: the file is still there and the trash does not pretend otherwise."""
        self.store.add_trash("a" * 32, "test", "note.txt", False, 7, "note.txt")
        self.fs.workspace(self.fs.root("test")).new_trash("a" * 32, "note.txt")
        kept = self.operations.trash([item("folder")])["entries"]
        half = self.fs.workspace(self.fs.root("test")).new_incoming()
        half.write_text("half an upload")
        os.utime(half, (1, 1))
        recent = self.fs.workspace(self.fs.root("test")).new_incoming()
        recent.write_text("still busy")
        self.assertGreater(STALE_SECONDS, 60)
        self.operations.recover()
        self.assertEqual([entry["id"] for entry in self.store.trash()], kept)
        self.assertEqual((half.exists(), recent.exists()), (False, True))
        self.assertEqual((self.root / "note.txt").read_text(), "keep me")


class UndoTests(Case):
    def setUp(self):
        super().setUp()
        (self.root / "to").mkdir()
        for name in ("a.txt", "b.txt"):
            (self.root / name).write_text(name)
        self.before = self.visible()

    def test_every_action_can_be_taken_back(self):
        actions = {
            "rename": lambda: self.operations.rename("test", "a.txt", "c.txt"),
            "move": lambda: self.operations.transfer([item("a.txt"), item("b.txt")], "test", "to", copy=False, keep_both=False),
            "copy": lambda: self.operations.transfer([item("a.txt")], "test", "to", copy=True, keep_both=False),
            "trash": lambda: self.operations.trash([item("a.txt"), item("to")]),
            "upload": lambda: self.upload("new.txt", b"x"),
            "mkdir": lambda: self.operations.mkdir("test", "", "new"),
            "create": lambda: self.operations.create_document("test", "", "new.md"),
        }
        for name, action in actions.items():
            with self.subTest(action=name):
                identifier = action()["undo"]
                self.assertNotEqual(self.visible(), self.before)
                self.assertEqual(self.operations.undo(identifier)["action"], name)
                self.assertEqual(self.visible(), self.before)
                with self.assertRaises(AppError):
                    self.operations.undo(identifier)

    def test_undo_never_replaces_and_can_be_finished_later(self):
        result = self.operations.transfer([item("a.txt"), item("b.txt")], "test", "to", copy=False, keep_both=False)
        (self.root / "a.txt").write_text("newer")
        with self.assertRaises(Conflict):
            self.operations.undo(result["undo"])
        self.assertEqual(((self.root / "a.txt").read_text(), (self.root / "b.txt").read_text()), ("newer", "b.txt"))
        (self.root / "a.txt").unlink()
        self.operations.undo(result["undo"])
        self.assertEqual(self.visible(), self.before)


class ReadOnlyTests(Case):
    options = {"writable": False}

    def test_every_write_is_refused_and_leaves_no_trace(self):
        (self.root / "a.txt").write_text("x")
        for name, action in {
            "mkdir": lambda: self.operations.mkdir("test", "", "no"),
            "upload": lambda: self.upload("no.txt", b"x"),
            "rename": lambda: self.operations.rename("test", "a.txt", "b.txt"),
            "trash": lambda: self.operations.trash([item("a.txt")]),
            "copy": lambda: self.operations.transfer([item("a.txt")], "test", "", copy=True, keep_both=True),
            "create": lambda: self.operations.create_document("test", "", "no.md"),
        }.items():
            with self.subTest(action=name), self.assertRaises(AppError) as caught:
                action()
            self.assertEqual(caught.exception.status, 403)
        self.assertEqual(os.listdir(self.root), ["a.txt"])


class StoreTests(Case):
    def test_corrupt_settings_refuse_further_writes(self):
        self.store.connection.execute("INSERT INTO settings(user, key, value) VALUES ('owner', 'theme', 'not-json')")
        with self.assertRaises(RuntimeError):
            self.store.update_settings("owner", {"theme": "dark"})
        self.assertEqual(self.store.rows("SELECT value FROM settings")[0]["value"], "not-json")

    def test_a_database_of_version_one_is_taken_along(self):
        with tempfile.TemporaryDirectory(prefix="loci-old-") as folder:
            with closing(sqlite3.connect(Path(folder, "loci.db"))) as old:
                old.executescript(f"{MIGRATIONS[0]}PRAGMA user_version=1;")
                old.execute("INSERT INTO settings VALUES ('accent', '\"lavender\"')")
                old.execute("INSERT INTO favorites VALUES ('test', 'a', 1)")
                old.execute("INSERT INTO trash VALUES ('x', 'test', 'a', 1, 'trash-x', 0, 1, 'a')")
                old.execute("INSERT INTO shares VALUES ('an-old-link', 'test', 'a', 1, 9e9, 0, NULL, NULL, 0)")
                old.commit()
            store = Store(Path(folder))
            try:
                self.assertEqual((store.settings("owner"), len(store.favorites("owner")), store.trash()), ({"accent": "lavender"}, 1, []))
                self.assertEqual(store.shared("an-old-link")["path"], "a")
                self.assertEqual(store.rows("SELECT object FROM trash_v1")[0]["object"], "trash-x")
                self.assertEqual(store.rows("PRAGMA user_version")[0][0], SCHEMA)
                with closing(sqlite3.connect(Path(folder, "loci-schema-1.db"))) as kept:
                    self.assertEqual((kept.execute("PRAGMA user_version").fetchone()[0], kept.execute("SELECT token FROM shares").fetchone()[0]), (1, "an-old-link"))
            finally:
                store.close()

    def test_a_newer_database_is_refused(self):
        with tempfile.TemporaryDirectory(prefix="loci-new-") as folder:
            with closing(sqlite3.connect(Path(folder, "loci.db"))) as new:
                new.execute(f"PRAGMA user_version={SCHEMA + 1}")
            with self.assertRaises(RuntimeError):
                Store(Path(folder))


if __name__ == "__main__":
    unittest.main()
