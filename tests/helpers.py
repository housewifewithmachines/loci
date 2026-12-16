"""Synthetic temporary installations shared by the tests."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from urllib.parse import parse_qsl, urlencode

from loci import features
from loci.app import Application
from loci.config import load_config
from loci.ledger import Ledger
from loci.web import create_server
from loci.witness import Keeper, listen, serve


TEST_PROOF = "synthetic-proof-not-a-credential"
printer = unittest.skipUnless(features.ready("pdf-print"), "there is nothing here that makes a PDF")


def small_pdf(text: str) -> bytes:
    """One page with one line, made by hand."""
    line = f"BT /F1 18 Tf 50 700 Td ({text}) Tj ET".encode("ascii")
    parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>", b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
             b"<</Length %d>>stream\n%s\nendstream" % (len(line), line), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    content, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(content))
        content += b"%d 0 obj%s endobj\n" % (number, part)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return content + b"xref\n0 %d\n0000000000 65535 f \n%strailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(parts) + 1, table, len(parts) + 1, len(content))


class Installation:
    def __init__(self, *, authenticated=False, own_login=False, log_password=None, models=None, more=None, writable=True, exclude=(), mirror=(), collections=None, more_roots=None, traceless_roots=None, upload_bytes=1024 * 1024):
        self.temporary = tempfile.TemporaryDirectory(prefix="loci-test-")
        self.base = Path(self.temporary.name).resolve()
        self.root = self.base / "root"
        self.root.mkdir()
        for folder in (*exclude, *mirror, *(collections or {}).values()):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        self.data = self.base / "data"
        self.config_path = self.base / "config.json"
        self.ledger = self.base / "log"
        self.listener = None
        if log_password is not None:
            self.start_witness()
        self.config_path.write_text(json.dumps({
            "schema": 1,
            "data_dir": str(self.data),
            "allowed_hosts": ["127.0.0.1"],
            "access": "own" if own_login else {"sha256": hashlib.sha256(TEST_PROOF.encode()).hexdigest()} if authenticated else "open",
            "listen": {"host": "127.0.0.1", "port": 0},
            **({"audit": {"socket": str(self.base / "witness.sock")}} if log_password is not None else {}),
            "models": models or [],
            **(more or {}),
            "limits": {"upload_bytes": upload_bytes, "document_bytes": 2 * 1024 * 1024, "json_bytes": 1024 * 1024, "search_results": 50},
            "roots": [{"id": "test", "label": "Test files", "path": str(self.root), "writable": writable, "index_content": True, "exclude": list(exclude), "mirror": list(mirror), "collections": collections or {}}, *[
                {"id": name, "label": name.capitalize(), "path": str(path), "writable": True, "index_content": True} for name, path in (more_roots or {}).items()],
                *[{"id": name, "label": name.capitalize(), "path": str(path), "writable": True, "index_content": True, "traceless": True} for name, path in (traceless_roots or {}).items()]],
        }))
        self.previous_insecure = os.environ.get("LOCI_ALLOW_INSECURE")
        os.environ["LOCI_ALLOW_INSECURE"] = "yes"
        self.config = load_config(self.config_path)
        self.application = Application(self.config)
        self.server = create_server(self.config, self.application.dispatch)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        self.thread.start()
        if log_password:
            self.application.audit.ask("create", password=log_password)

    def start_witness(self):
        self.listener = listen(self.base / "witness.sock")
        threading.Thread(target=serve, args=(self.listener, Keeper(Ledger(self.ledger))), daemon=True).start()

    def stop_witness(self):
        if self.listener:
            self.listener.shutdown(socket.SHUT_RDWR)
            self.listener.close()
            self.listener = None

    def restart(self):
        """With what the configuration says now."""
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        self.application.close()
        self.config = load_config(self.config_path)
        self.application = Application(self.config)
        self.server = create_server(self.config, self.application.dispatch)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        self.thread.start()

    def close(self):
        self.stop_witness()
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        self.application.close()
        if self.previous_insecure is None:
            os.environ.pop("LOCI_ALLOW_INSECURE", None)
        else:
            os.environ["LOCI_ALLOW_INSECURE"] = self.previous_insecure
        self.temporary.cleanup()

    def request(self, method, path, body=None, *, headers=None, authenticated=True, literal=False):
        if not literal:
            method, path, body, headers = self._without_names(method, path, body, dict(headers or {}))
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        request_headers = {"Accept": "application/json", **(headers or {})}
        cookie = request_headers.get("Cookie", "")
        if not literal and cookie.startswith("loci-here=") and "X-Loci-Key" not in request_headers:
            # the key that the page keeps next to its cookie (Application._second_key), as the client sends it
            request_headers["X-Loci-Key"] = self.application.references.local(cookie.partition("=")[2].split(";")[0], "api")
        if authenticated and self.config.proof_sha256:
            request_headers.setdefault(self.config.proof_header, TEST_PROOF)
        if method in {"POST", "PUT", "DELETE"}:
            request_headers.setdefault("X-Loci-Request", "fetch")
            request_headers.setdefault("Origin", f"http://127.0.0.1:{self.port}")
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            request_headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            body = body.encode()
        if body is not None:
            request_headers.setdefault("Content-Type", "application/octet-stream")
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        content = response.read()
        result = (response.status, dict(response.getheaders()), content)
        connection.close()
        return result

    def person(self, name, *scopes, **flags):
        """Someone with an account, and the cookie with which they are logged in. A scope is (folder, writable)."""
        accounts = self.application.accounts
        body = {"name": name, "sharing": True, **flags, "scopes": [{"root": "test", "folder": folder, "writable": writable} for folder, writable in scopes]}
        identifier = accounts.save(body, self.application.fs)
        value = accounts.accept(accounts.invite(identifier), None, f"a long sentence of {name}", "Firefox Linux")
        return identifier, {"Cookie": f"loci-here={value}"}

    def agent(self, name, *scopes, days=30):
        """An agent with a key. A scope is (folder, writable)."""
        accounts = self.application.accounts
        identifier = accounts.save({"name": name, "agent": True, "expires": time.time() + days * 86400,
                                    "scopes": [{"root": "test", "folder": folder, "writable": writable} for folder, writable in scopes]}, self.application.fs)
        return identifier, accounts.new_key(identifier)

    def _without_names(self, method, path, body, headers):
        """A test may write `GET list?root=test&path=a`; this makes of it what the browser sends."""
        address, _, text = path.partition("?")
        name = address.removeprefix("/api/v1/")
        values = dict(parse_qsl(text, keep_blank_values=True))
        if name in {"list", "folders", "search", "document", "versions", "source-pdf"} and method in {"GET", "HEAD"}:
            return "POST", f"/api/v1/ask/{name}", values, headers
        if name == "upload" and "root" in values:
            place = {key: values.pop(key) for key in ("root", "path", "name") if key in values}
            headers = {**headers, "X-Loci-Place": base64.b64encode(json.dumps(place).encode()).decode()}
            path = f"{address}?{urlencode(values)}"
        elif name in {"thumbnail", "preview", "download", "folder.zip", "version"} and "root" in values:
            root = values.pop("root")
            place = self.application.config.roots.get(root)
            reference = self.application.references.make(root, values.pop("path", ""), fleeting=bool(place and place.traceless))
            path = f"{address}?{urlencode({'ref': reference, **values})}"
        return method, path, body, headers

    def json(self, method, path, body=None, **kwargs):
        status, headers, content = self.request(method, path, body, **kwargs)
        return status, json.loads(content) if content else {}

    def finished_index(self, words="", count=0, seconds=10):
        """Ask for a round and wait until it has finished, and (with `words`) until that many files are found."""
        index = self.application.index
        before = {key: report["finished"] for key, report in index.reports.items()}
        index.request()
        deadline = time.time() + seconds
        while time.time() < deadline:
            done = all(report["finished"] and report["finished"] != before[key] for key, report in index.reports.items())
            if done and (not words or len(index.search(words)) >= count):
                return index
            time.sleep(.02)
        raise AssertionError("the index did not finish")
