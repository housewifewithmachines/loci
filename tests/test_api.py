from __future__ import annotations

import base64
from io import BytesIO
import socket
import time
import unittest
from unittest import mock
import zipfile

from helpers import Installation, TEST_PROOF, printer


class ApiTests(unittest.TestCase):
    authenticated = False

    def setUp(self):
        self.installation = Installation(authenticated=self.authenticated)
        self.installation.root.joinpath("note.txt").write_text("hello world")
        self.installation.root.joinpath("page.html").write_text("<script>alert(1)</script>")

    def tearDown(self):
        self.installation.close()

    def test_emptying_erases_what_was_agreed_to_and_nothing_else(self):
        throw = lambda name: ((self.installation.root / name).write_text(name), self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": name}]}))
        look = lambda: self.installation.json("GET", "/api/v1/trash")[1]
        throw("a.txt")
        asked = look()
        throw("b.txt")  # on another device, while the question is on the screen
        self.assertEqual(self.installation.json("POST", "/api/v1/empty-trash", {"agreement": asked["agreement"]})[0], 409)
        self.assertEqual(self.installation.json("POST", "/api/v1/restore", {"id": asked["entries"][0]["id"]})[0], 200)
        self.assertEqual(look()["goes"], asked["goes"])  # as many as were agreed to, and not the same ones
        self.assertEqual(self.installation.json("POST", "/api/v1/empty-trash", {"agreement": asked["agreement"]})[0], 409)
        self.assertEqual([entry["original_path"] for entry in look()["entries"]], ["b.txt"])
        self.assertEqual(self.installation.json("POST", "/api/v1/empty-trash", {"agreement": look()["agreement"]})[1]["removed"], 1)

    def test_the_trash_tells_the_whole_number_also_when_it_shows_less(self):
        from unittest import mock
        for name in ("a.txt", "b.txt", "c.txt"):
            (self.installation.root / name).write_text(name)
        self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": name} for name in ("a.txt", "b.txt", "c.txt")]})
        with mock.patch("loci.app.SHOWN_TRASH", 2):
            answer = self.installation.json("GET", "/api/v1/trash")[1]
        self.assertEqual((len(answer["entries"]), answer["total"]), (2, 3))

    def test_health_reads_metadata_and_roots(self):
        status, body = self.installation.json("GET", "/health", authenticated=False)
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["roots"], 1)

    def test_bootstrap_and_listing(self):
        status, bootstrap = self.installation.json("GET", "/api/v1/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(bootstrap["roots"][0]["id"], "test")
        status, listing = self.installation.json("GET", "/api/v1/list?root=test&path=")
        self.assertEqual(status, 200)
        self.assertIn("note.txt", [entry["name"] for entry in listing["entries"]])

    def test_host_allowlist(self):
        status, _ = self.installation.json("GET", "/api/v1/bootstrap", headers={"Host": "untrusted.example"})
        self.assertEqual(status, 421)

    def test_csrf_header_and_origin_are_required(self):
        status, _ = self.installation.json("POST", "/api/v1/folders", {"root": "test", "path": "", "name": "new"}, headers={"X-Loci-Request": ""})
        self.assertEqual(status, 403)
        status, _ = self.installation.json("POST", "/api/v1/folders", {"root": "test", "path": "", "name": "new"}, headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)

    def test_listing_is_paginated(self):
        for index in range(205):
            self.installation.root.joinpath(f"extra-{index:03}.txt").write_text("x")
        status, page = self.installation.json("GET", "/api/v1/list?root=test&path=&limit=200")
        self.assertEqual(status, 200)
        self.assertEqual(len(page["entries"]), 200)
        self.assertEqual(page["total"], 207)
        self.assertTrue(page["has_more"])
        status, second = self.installation.json("GET", "/api/v1/list?root=test&path=&limit=200&offset=200")
        self.assertEqual(len(second["entries"]), 7)
        self.assertFalse(second["has_more"])

    def test_folder_zip_contains_files_and_empty_directories(self):
        folder = self.installation.root / "bundle"
        folder.mkdir()
        (folder / "empty").mkdir()
        (folder / "note.txt").write_text("zipped")
        status, headers, content = self.installation.request("GET", "/api/v1/folder.zip?root=test&path=bundle")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/zip")
        with zipfile.ZipFile(BytesIO(content)) as archive:
            self.assertEqual(archive.read("bundle/note.txt"), b"zipped")
            self.assertIn("bundle/empty/", archive.namelist())

    def test_several_things_come_as_one_zip(self):
        root = self.installation.root
        for name, text in (("a/report.txt", "first"), ("b/Report.txt", "second"), ("bundle/deep/note.txt", "deep")):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        choose = lambda *paths: self.installation.json("POST", "/api/v1/selection", {"items": [{"root": "test", "path": path} for path in paths]})
        status, chosen = choose("a/report.txt", "b/Report.txt", "bundle")
        self.assertEqual(status, 200)
        status, headers, content = self.installation.request("GET", f"/api/v1/selection.zip?ticket={chosen['ticket']}")
        self.assertEqual((status, headers["Content-Type"]), (200, "application/zip"))
        with zipfile.ZipFile(BytesIO(content)) as archive:
            self.assertEqual({name: archive.read(name) for name in archive.namelist() if not name.endswith("/")},
                             {"report.txt": b"first", "Report (2).txt": b"second", "bundle/deep/note.txt": b"deep"})
        self.assertEqual([choose(*paths)[0] for paths in ((), ("gone.txt",), ("../outside",))], [400, 404, 400])
        self.assertEqual(self.installation.json("GET", "/api/v1/selection.zip?ticket=made-up")[0], 404)
        application = self.installation.application
        application.selections = {key: (*kept[:2], time.time() - 1) for key, kept in application.selections.items()}
        self.assertEqual(self.installation.json("GET", f"/api/v1/selection.zip?ticket={chosen['ticket']}")[0], 404)

    @printer
    def test_a_pdf_waits_to_be_fetched_when_asked(self):
        self.installation.root.joinpath("table.csv").write_text("Name,Phase\nAlpha,Build\n")
        ask = lambda: self.installation.json("POST", "/api/v1/ask/source-pdf", {"root": "test", "path": "table.csv"}, headers={"X-Loci-Keep": "1"})
        ticket = ask()[1]["ticket"]
        status, headers, content = self.installation.request("GET", f"/api/v1/made.pdf?ticket={ticket}")
        self.assertEqual((status, headers["Content-Type"], content[:5]), (200, "application/pdf", b"%PDF-"))
        self.assertEqual(self.installation.json("GET", "/api/v1/made.pdf?ticket=made-up")[0], 404)
        self.assertEqual(self.installation.request("GET", f"/api/v1/made.pdf?ticket={ticket}")[0], 404)  # fetched once
        with mock.patch("loci.app.MADE_BYTES", 1):
            self.assertEqual(ask()[0], 413)  # what is larger than all that may wait is not kept

    def test_recent_records_opening_but_not_thumbnails(self):
        self.installation.json("GET", "/api/v1/document?root=test&path=note.txt")
        self.installation.request("GET", "/api/v1/thumbnail?root=test&path=note.txt")
        _, recent = self.installation.json("GET", "/api/v1/activity")
        actions = [entry["name"] for entry in recent["entries"]]
        self.assertEqual(actions.count("note.txt"), 1)

    @printer
    def test_a_file_and_an_unsaved_document_become_a_pdf(self):
        self.installation.root.joinpath("table.csv").write_text("Name,Phase\nAlpha,Build\n")
        status, headers, content = self.installation.request("GET", "/api/v1/source-pdf?root=test&path=table.csv&theme=lavender")
        self.assertEqual((status, headers["Content-Type"], content[:4]), (200, "application/pdf", b"%PDF"))
        document = {"schema": 1, "blocks": [{"type": "paragraph", "children": [{"text": "Not saved yet"}]}]}
        status, headers, content = self.installation.request("POST", "/api/v1/document/pdf", {"name": "Letter.md", "document": document})
        self.assertEqual((status, content[:4]), (200, b"%PDF"))
        self.assertIn('filename="Letter.pdf"', headers["Content-Disposition"])
        self.assertEqual(self.installation.json("GET", "/api/v1/source-pdf?root=test&path=table.csv&theme=nope")[0], 400)

    def test_folder_and_document_creation(self):
        status, folder = self.installation.json("POST", "/api/v1/folders", {"root": "test", "path": "", "name": "Documents"})
        self.assertEqual(status, 201)
        self.assertTrue(self.installation.root.joinpath("Documents").is_dir())
        for extension in ("txt", "md", "docx", "odt"):
            with self.subTest(extension=extension):
                status, result = self.installation.json("POST", "/api/v1/documents", {"root": "test", "path": "Documents", "name": f"new.{extension}"})
                self.assertEqual(status, 201)
                status, document = self.installation.json("GET", f"/api/v1/document?root=test&path=Documents/new.{extension}")
                self.assertEqual(status, 200)
                self.assertTrue(document["writable"])

    def test_save_and_conflict_do_not_overwrite(self):
        status, document = self.installation.json("GET", "/api/v1/document?root=test&path=note.txt")
        self.assertEqual(status, 200)
        document["document"]["blocks"][0]["children"][0]["text"] = "new text"
        status, saved = self.installation.json("PUT", "/api/v1/document", {"root": "test", "path": "note.txt", "expected_hash": document["sha256"], "document": document["document"]})
        self.assertEqual(status, 200)
        self.assertEqual(self.installation.root.joinpath("note.txt").read_text(), "new text")
        document["document"]["blocks"][0]["children"][0]["text"] = "conflicting text"
        status, conflict = self.installation.json("PUT", "/api/v1/document", {"root": "test", "path": "note.txt", "expected_hash": document["sha256"], "document": document["document"]})
        self.assertEqual(status, 409)
        self.assertEqual(self.installation.root.joinpath("note.txt").read_text(), "new text")
        self.assertIn("current_hash", conflict)

    def test_upload_and_range_download(self):
        status, _ = self.installation.json("POST", "/api/v1/upload?root=test&path=&name=upload.bin", b"0123456789")
        self.assertEqual(status, 201)
        status, headers, content = self.installation.request("GET", "/api/v1/download?root=test&path=upload.bin", headers={"Range": "bytes=2-5"})
        self.assertEqual(status, 206)
        self.assertEqual(content, b"2345")
        self.assertEqual(headers["Content-Range"], "bytes 2-5/10")

    def test_active_html_is_never_inline_preview(self):
        status, headers, content = self.installation.request("GET", "/api/v1/preview?root=test&path=page.html")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/octet-stream")
        self.assertTrue(headers["Content-Disposition"].startswith("attachment"))
        self.assertIn("nosniff", headers["X-Content-Type-Options"])

    def test_path_traversal_is_refused_by_api(self):
        status, _ = self.installation.json("GET", "/api/v1/download?root=test&path=../config.json")
        self.assertEqual(status, 400)
        status, _ = self.installation.json("POST", "/api/v1/upload?root=test&path=&name=..%2Fescape", b"no")
        self.assertEqual(status, 400)
        self.assertFalse(self.installation.base.joinpath("escape").exists())

    def test_oversized_json_is_refused_before_reading(self):
        status, _ = self.installation.json("PUT", "/api/v1/settings", {"theme": "x" * 20_000})
        self.assertEqual(status, 413)

    def test_settings_round_trip(self):
        status, settings = self.installation.json("PUT", "/api/v1/settings", {"theme": "dark", "accent": "coral"})
        self.assertEqual(status, 200)
        self.assertEqual(settings["theme"], "dark")
        status, settings = self.installation.json("PUT", "/api/v1/settings", {"accent": "lavender"})
        self.assertEqual(status, 200)
        self.assertEqual(settings["accent"], "lavender")
        status, _ = self.installation.json("PUT", "/api/v1/settings", {"unknown": True})
        self.assertEqual(status, 400)

    def test_favorites_are_hydrated(self):
        status, _ = self.installation.json("POST", "/api/v1/favorite", {"root": "test", "path": "note.txt", "enabled": True})
        self.assertEqual(status, 200)
        status, result = self.installation.json("GET", "/api/v1/favorites")
        self.assertEqual(result["entries"][0]["name"], "note.txt")
        self.assertEqual(result["entries"][0]["kind"], "file")

    def test_share_download_expiry_and_limit(self):
        status, share = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1, "max_downloads": 1})
        self.assertEqual(status, 201)
        token = share["token"]
        status, shared = self.installation.json("GET", f"/s/{token}/info", authenticated=False)
        self.assertEqual(status, 200)
        self.assertEqual(shared["name"], "note.txt")
        status, _, content = self.installation.request("GET", f"/s/{token}/download", authenticated=False)
        self.assertEqual(status, 200)
        self.assertEqual(content, b"hello world")
        status, _ = self.installation.json("GET", f"/s/{token}/download", authenticated=False)
        self.assertEqual(status, 410)
        self.installation.application.store.connection.execute("UPDATE shares SET expires=?", (time.time() - 1,))
        status, _ = self.installation.json("GET", f"/s/{token}/info", authenticated=False)
        self.assertEqual(status, 404)

    def test_password_share_uses_basic_auth_not_query_parameters(self):
        status, share = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1, "password": "synthetic-password"})
        token = share["token"]
        status, _, page = self.installation.request("GET", f"/s/{token}", authenticated=False)
        self.assertEqual((status, b"note.txt" in page), (200, False))  # our own page, that tells nothing
        status, headers, _ = self.installation.request("GET", f"/s/{token}/download", authenticated=False)
        self.assertEqual(status, 401)
        self.assertIn("WWW-Authenticate", headers)
        credentials = base64.b64encode(b"share:synthetic-password").decode()
        status, shared = self.installation.json("GET", f"/s/{token}/info", headers={"Authorization": f"Basic {credentials}"}, authenticated=False)
        self.assertEqual(status, 200)
        self.assertEqual(shared["name"], "note.txt")

    def test_the_page_of_a_link_asks_for_the_password_itself(self):
        make = lambda: self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1, "password": "synthetic-password"})[1]["token"]
        link, other, fetch = make(), make(), {"X-Loci-Request": "fetch"}
        status, headers, _ = self.installation.request("GET", f"/s/{link}/info", headers=fetch, authenticated=False)
        self.assertEqual((status, "WWW-Authenticate" in headers), (401, False))  # no grey window of the browser
        enter = lambda word, to=link, extra=fetch: self.installation.request("POST", f"/s/{to}/open", {"password": word}, headers=extra, authenticated=False)
        self.assertEqual((enter("wrong")[0], enter(None)[0]), (403, 401))
        status, headers, _ = enter("synthetic-password")
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"]
        for part in (f"Path=/s/{link};", "Secure", "HttpOnly", "SameSite=Strict"):
            self.assertIn(part, cookie)
        held = {"Cookie": cookie.split(";")[0]}
        self.assertEqual(self.installation.request("GET", f"/s/{link}/download", headers=held, authenticated=False)[2], b"hello world")
        self.assertEqual(self.installation.request("GET", f"/s/{other}/download", headers=held, authenticated=False)[0], 401)  # only this link
        self.installation.application.store.connection.execute("UPDATE shares SET disabled=1")
        self.assertEqual(self.installation.request("GET", f"/s/{link}/download", headers=held, authenticated=False)[0], 404)

    def test_guessing_on_the_page_closes_the_link_as_well(self):
        token = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1, "password": "synthetic-password"})[1]["token"]
        enter = lambda word: self.installation.request("POST", f"/s/{token}/open", {"password": word}, headers={"X-Loci-Request": "fetch"}, authenticated=False)[0]
        self.assertEqual([enter("wrong") for _ in range(10)], [403] * 10)
        self.assertEqual(enter("synthetic-password"), 429)

    def test_share_revocation(self):
        _, share = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1})
        status, _ = self.installation.json("POST", "/api/v1/shares/revoke", {"token": self.installation.json("GET", "/api/v1/shares")[1]["entries"][0]["token"]})
        self.assertEqual(status, 200)
        status, _ = self.installation.json("GET", f"/s/{share['token']}/info", authenticated=False)
        self.assertEqual(status, 404)

    def test_wrong_passwords_close_a_link_for_a_while(self):
        _, share = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1, "password": "synthetic-password"})
        def attempt(word):
            credentials = base64.b64encode(f"x:{word}".encode()).decode()
            return self.installation.json("GET", f"/s/{share['token']}/info", headers={"Authorization": f"Basic {credentials}"}, authenticated=False)[0]
        self.assertEqual([attempt("wrong") for _ in range(10)], [401] * 10)
        self.assertEqual(attempt("synthetic-password"), 429)

    def test_a_resumed_or_inspected_download_counts_once(self):
        _, share = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1, "max_downloads": 2})
        address = f"/s/{share['token']}/download"
        self.installation.request("HEAD", address, authenticated=False)
        self.installation.request("GET", address, headers={"Range": "bytes=0-"}, authenticated=False)
        self.installation.request("GET", address, headers={"Range": "bytes=4-"}, authenticated=False)
        self.assertEqual(self.installation.json("GET", "/api/v1/shares")[1]["entries"][0]["downloads"], 1)

    def test_leaving_out_the_first_byte_is_not_a_way_around_the_limit(self):
        _, share = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1, "max_downloads": 2})
        address = f"/s/{share['token']}/download"
        self.installation.application.sharing.counted.clear()
        for _ in range(2):
            self.assertEqual(self.installation.request("GET", address, headers={"Range": "bytes=1-"}, authenticated=False)[0], 206)
            self.installation.application.sharing.counted.clear()
        self.assertEqual(self.installation.request("GET", address, headers={"Range": "bytes=1-"}, authenticated=False)[0], 410)

    def test_a_link_never_moves_to_another_file_with_the_same_name(self):
        _, share = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1})
        self.installation.json("POST", "/api/v1/trash", {"items": [{"root": "test", "path": "note.txt"}]})
        self.installation.root.joinpath("note.txt").write_text("something private")
        self.assertEqual(self.installation.request("GET", f"/s/{share['token']}/download", authenticated=False)[0], 404)

    def test_the_database_does_not_hold_the_link(self):
        _, share = self.installation.json("POST", "/api/v1/shares", {"root": "test", "path": "note.txt", "hours": 1})
        stored = self.installation.application.store.rows("SELECT * FROM shares")[0]
        self.assertNotIn(share["token"], [str(value) for value in stored])
        self.assertEqual(self.installation.request("GET", f"/s/{stored['token']}/info", authenticated=False)[0], 404)

    def test_a_refused_upload_does_not_spoil_the_next_request(self):
        """Two requests on one connection, as a proxy sends them: the body of the first may not be read as the second."""
        proof = f"X-Proxy-Proof: {TEST_PROOF}\r\n" if self.authenticated else ""
        host = f"127.0.0.1:{self.installation.port}"
        head = f"Host: {host}\r\n{proof}X-Loci-Request: fetch\r\nOrigin: http://{host}\r\n"
        body = b"GET /health HTTP/1.1\r\nHost: evil\r\n\r\n" + b"x" * 1000
        for size, connection in ((len(body), None), (900_000, b"close")):
            with self.subTest(size=size), socket.create_connection(("127.0.0.1", self.installation.port), timeout=5) as raw:
                raw.sendall(f"POST /api/v1/upload?root=test&path=&name=note.txt/bad HTTP/1.1\r\n{head}Content-Length: {size}\r\n\r\n".encode() + body)
                if connection is None:
                    raw.sendall(f"GET /health HTTP/1.1\r\n{head}Connection: close\r\n\r\n".encode())
                else:
                    raw.shutdown(socket.SHUT_WR)
                answer = b""
                while chunk := raw.recv(65536):
                    answer += chunk
                self.assertEqual(answer.count(b"HTTP/1.1 400"), 1)
                self.assertNotIn(b"421", answer)
                self.assertEqual(answer.count(b'"ok":true'), 1 if connection is None else 0)

    def test_unchanged_files_are_not_sent_again(self):
        _, headers, _ = self.installation.request("GET", "/api/v1/download?root=test&path=note.txt")
        status, _, content = self.installation.request("GET", "/api/v1/download?root=test&path=note.txt", headers={"If-None-Match": headers["ETag"]})
        self.assertEqual((status, content), (304, b""))

    def test_a_pdf_may_be_shown_in_the_page_and_other_content_may_not_run(self):
        self.installation.root.joinpath("paper.pdf").write_bytes(b"%PDF-1.4 synthetic")
        _, headers, _ = self.installation.request("GET", "/api/v1/preview?root=test&path=paper.pdf")
        self.assertEqual(headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertNotIn("sandbox", headers["Content-Security-Policy"])
        _, headers, _ = self.installation.request("GET", "/api/v1/preview?root=test&path=note.txt")
        self.assertIn("sandbox", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")

    def test_a_star_shows_in_the_folder_and_follows_a_rename(self):
        self.installation.json("POST", "/api/v1/favorite", {"root": "test", "path": "note.txt", "enabled": True})
        self.installation.json("POST", "/api/v1/rename", {"root": "test", "path": "note.txt", "name": "other.txt"})
        _, listing = self.installation.json("GET", "/api/v1/list?root=test&path=")
        self.assertEqual({entry["name"]: entry["favorite"] for entry in listing["entries"]}, {"other.txt": True, "page.html": False})

    def test_the_index_can_be_read_about_and_cleared(self):
        self.installation.finished_index("hello", 1)
        _, overview = self.installation.json("GET", "/api/v1/index")
        self.assertEqual((overview["roots"][0]["items"], overview["roots"][0]["failed"], overview["paused"]), (2, 0, False))
        _, overview = self.installation.json("POST", "/api/v1/index", {"action": "clear"})
        self.assertEqual((overview["roots"][0]["items"], overview["paused"]), (0, True))
        _, found = self.installation.json("GET", "/api/v1/search?q=hello")
        self.assertEqual((found["entries"], found["index"]), ([], "off"))
        self.assertTrue(self.installation.root.joinpath("note.txt").exists())
        self.installation.json("POST", "/api/v1/index", {"action": "rebuild"})
        self.installation.finished_index("hello", 1)

    def test_security_headers_and_no_mixed_content(self):
        _, headers, _ = self.installation.request("GET", "/")
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")


class AuthenticatedApiTests(ApiTests):
    authenticated = True

    def test_missing_and_wrong_proxy_proof_are_refused(self):
        status, _ = self.installation.json("GET", "/api/v1/bootstrap", authenticated=False)
        self.assertEqual(status, 403)
        status, _ = self.installation.json("GET", "/api/v1/bootstrap", headers={"X-Proxy-Proof": "wrong"})
        self.assertEqual(status, 403)
        status, _ = self.installation.json("GET", "/api/v1/bootstrap")
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
