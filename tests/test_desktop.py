"""The window for a Linux desktop, in a real web view on a screen nobody sees, against a made-up Loci with a login."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest


PROGRAM = Path(__file__).resolve().parent.parent / "desktop" / "loci-window"
# Opens the window, lets it run until `done` says so, and tells what it saw. The certificate is made up, so only here it is let through.
DRIVER = """
import importlib.machinery, importlib.util, json, sys
loader = importlib.machinery.SourceFileLoader("window", sys.argv[1])
window = importlib.util.module_from_spec(importlib.util.spec_from_loader("window", loader)); loader.exec_module(window)
from gi.repository import GLib, Gtk, WebKit2
address, trust = sys.argv[2], sys.argv[3] == "trust"
if trust:
    WebKit2.WebsiteDataManager.new_ephemeral = (lambda make: lambda: (lambda made: (made.set_tls_errors_policy(WebKit2.TLSErrorsPolicy.IGNORE), made)[1])(make()))(WebKit2.WebsiteDataManager.new_ephemeral)
outside = []
window.Gtk.show_uri_on_window = lambda _window, uri, _time: outside.append(uri)
app = Gtk.Application(application_id="org.loci.Test")
def start(app):
    made = window.Window(app, address, "Is the box on?")
    made.present()
    def done():
        print(json.dumps({"shown": made.stack.get_visible_child_name(), "title": made.get_title(), "line": made.line.get_text(), "small": made.small.get_text(), "at": made.view.get_uri(), "outside": outside}))
        app.quit()
    GLib.timeout_add(int(sys.argv[4]), done)
app.connect("activate", start)
app.run([])
"""


class Stub(BaseHTTPRequestHandler):
    def do_GET(self):
        cookie = self.headers.get("Cookie") or ""
        self.server.seen.append((self.path, cookie))
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        if self.server.give and not cookie:
            self.send_header("Set-Cookie", "__Host-loci=made-up; Path=/; Max-Age=3600; Secure; HttpOnly; SameSite=Strict")
        self.end_headers()
        self.wfile.write(b"<title>Demo - Loci</title><script>location.href='https://elsewhere.example/'</script>")

    def log_message(self, *_):
        pass


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name)
        made = [str(self.home / name) for name in ("key.pem", "cert.pem")]
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2", "-subj", "/CN=127.0.0.1",
                        "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", made[0], "-out", made[1]], check=True, capture_output=True)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        self.server.seen, self.server.give = [], True
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(made[1], made[0])
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"https://127.0.0.1:{self.server.server_address[1]}"
        self.kept = self.home / "state" / "loci" / "window.json"

    def window(self, address, trust=True, milliseconds=3000):
        environment = {key: value for key, value in os.environ.items() if key not in {"WAYLAND_DISPLAY", "DISPLAY"}}
        environment |= {"HOME": str(self.home), "XDG_STATE_HOME": str(self.home / "state"), "XDG_CONFIG_HOME": str(self.home / "config"), "GDK_BACKEND": "x11", "LANGUAGE": "en", "NO_AT_BRIDGE": "1"}
        done = subprocess.run(["xvfb-run", "-a", "dbus-run-session", "--", sys.executable, "-c", DRIVER, str(PROGRAM), address, "trust" if trust else "", str(milliseconds)],
                              env=environment, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return json.loads(done.stdout.splitlines()[-1])

    def test_the_login_is_kept_and_nothing_else(self):
        seen = self.window(self.address)
        self.assertEqual((seen["shown"], seen["title"]), ("loci", "Demo - Loci"))
        self.assertEqual(seen["outside"], [])  # a page cannot open the browser by itself, only someone who clicks
        self.assertEqual(json.loads(self.kept.read_text()), {"address": self.address, "value": "made-up"})
        self.assertEqual(self.kept.stat().st_mode & 0o777, 0o600)
        self.server.seen.clear()
        self.window(self.address)
        self.assertEqual(self.server.seen[0], ("/", "__Host-loci=made-up"))

    def test_the_proof_goes_only_to_the_address_it_came_from(self):
        self.window(self.address)
        self.kept.write_text(json.dumps({"address": "https://other.example", "value": "of-another"}))
        self.server.seen.clear()
        self.server.give = False
        self.window(self.address)
        self.assertEqual(self.server.seen[0], ("/", ""))

    def test_a_wrong_certificate_shows_nothing(self):
        seen = self.window(self.address, trust=False)
        self.assertEqual((seen["shown"], seen["line"], self.server.seen), ("waiting", "The connection is not safe", []))

    def test_no_answer_says_so_and_gives_the_hint(self):
        seen = self.window("https://127.0.0.1:8399")
        self.assertEqual((seen["shown"], seen["line"]), ("waiting", "Loci does not answer yet"))
        self.assertIn("Is the box on?", seen["small"])

    def test_what_counts_as_an_address(self):
        code = "import importlib.machinery, importlib.util, json, sys; loader = importlib.machinery.SourceFileLoader('window', sys.argv[1]); m = importlib.util.module_from_spec(importlib.util.spec_from_loader('window', loader)); loader.exec_module(m); print(json.dumps([m.origin(text) for text in json.loads(sys.argv[2])]))"
        cases = {"loci.example": "https://loci.example", "https://loci.example:8443/#/x": "https://loci.example:8443", "https://loci.example:443": "https://loci.example", "http://127.0.0.1:8340": "http://127.0.0.1:8340",
                 "http://loci.example": "", "https://a:b@loci.example": "", "file:///etc/passwd": "", "javascript://x": "", "": ""}
        done = subprocess.run([sys.executable, "-c", code, str(PROGRAM), json.dumps(list(cases))], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(done.stdout), list(cases.values()))
