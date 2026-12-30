"""Behind a proxy that speaks to a Unix socket: which address is believed."""

from __future__ import annotations

import http.client
import json
import socket
import unittest

from helpers import Installation


class Connection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=10)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(self.path)


class SocketTests(unittest.TestCase):
    def start(self, **listen) -> Installation:
        installation = Installation(more={"allowed_hosts": ["files.example:8443"], **listen})
        self.addCleanup(installation.close)
        return installation

    def ask(self, connection, headers, method="GET", path="/api/v1/bootstrap", body=None):
        self.addCleanup(connection.close)
        connection.request(method, path, body=body, headers=headers)
        answer = connection.getresponse()
        answer.read()
        return answer.status

    def test_the_address_the_proxy_tells(self):
        import tempfile
        folder = tempfile.TemporaryDirectory(prefix="loci-sock-")
        self.addCleanup(folder.cleanup)
        path = f"{folder.name}/web.sock"
        self.start(listen={"socket": path, "socket_mode": "0600"})
        for expected, headers in (
            (200, {"Host": "files.example:8443"}),
            (200, {"Host": "localhost", "X-Forwarded-Host": "files.example:8443"}),
            (421, {"Host": "localhost"}),
            (421, {"Host": "localhost", "X-Forwarded-Host": "other.example"}),
            (421, {"Host": "other.example", "X-Forwarded-Host": "files.example:8443"}),
        ):
            with self.subTest(headers=headers):
                self.assertEqual(self.ask(Connection(path), headers), expected)
        change = {"Host": "localhost", "X-Forwarded-Host": "files.example:8443", "Content-Type": "application/json", "X-Loci-Request": "fetch"}
        body = json.dumps({"root": "test", "parent": "", "name": "new"})
        self.assertEqual(self.ask(Connection(path), {**change, "Origin": "https://other.example"}, "POST", "/api/v1/folder", body), 403)
        self.assertNotEqual(self.ask(Connection(path), {**change, "Origin": "https://files.example:8443"}, "POST", "/api/v1/folder", body), 403)

    def test_without_a_unix_socket_it_is_not_believed(self):
        installation = self.start()
        connection = http.client.HTTPConnection("127.0.0.1", installation.port, timeout=10)
        self.assertEqual(self.ask(connection, {"Host": "localhost", "X-Forwarded-Host": "files.example:8443"}), 421)


if __name__ == "__main__":
    unittest.main()
