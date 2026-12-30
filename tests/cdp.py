"""A small standard-library Chrome DevTools client for local browser proof."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request


class Browser:
    def __init__(self, language="en-GB"):
        override = os.environ.get("LOCI_BROWSER")
        candidates = [Path(override)] if override else sorted(Path.home().glob(".cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"))
        executable = next((path for path in candidates if path.is_file()), None)
        if executable is None:
            raise RuntimeError("No headless Chromium found; set LOCI_BROWSER to its executable")
        self.temporary = tempfile.TemporaryDirectory(prefix="loci-browser-")
        self.port = self.free_port()
        self.process = subprocess.Popen([
            str(executable), f"--remote-debugging-port={self.port}", f"--user-data-dir={self.temporary.name}",
            "--no-sandbox", f"--lang={language}", f"--accept-lang={language}", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.socket = None
        self.reader = None
        self.number = 0
        self.errors = []
        self.requests = []
        self.fragments = []
        try:
            self.connect()
        except Exception:
            self.close()
            raise

    @staticmethod
    def free_port():
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            return probe.getsockname()[1]

    def connect(self):
        tab = None
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=1) as answer:
                    pages = json.load(answer)
                tab = next(page for page in pages if page["type"] == "page")
                break
            except (OSError, ValueError, StopIteration):
                time.sleep(.1)
        if tab is None:
            raise RuntimeError("Chromium did not expose a DevTools page")
        from urllib.parse import urlsplit
        parsed = urlsplit(tab["webSocketDebuggerUrl"])
        self.socket = socket.create_connection((parsed.hostname, parsed.port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        request = (
            f"GET {path} HTTP/1.1\r\nHost: {parsed.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.socket.sendall(request.encode())
        self.reader = self.socket.makefile("rb")
        headers = b""
        while b"\r\n\r\n" not in headers:
            chunk = self.reader.read(1)
            if not chunk or len(headers) > 16384:
                raise RuntimeError("Invalid DevTools WebSocket handshake")
            headers += chunk
        if not headers.startswith(b"HTTP/1.1 101"):
            raise RuntimeError("Chromium refused the DevTools WebSocket")
        for domain in ("Page", "Runtime", "Log", "Network"):
            self.call(domain + ".enable")

    def send(self, payload: bytes, opcode=1):
        mask = os.urandom(4)
        length = len(payload)
        header = bytes([0x80 | opcode])
        if length < 126:
            header += bytes([0x80 | length])
        elif length < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", length)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", length)
        self.socket.sendall(header + mask + bytes(value ^ mask[index % 4] for index, value in enumerate(payload)))

    def receive(self):
        while True:
            first, second = self.reader.read(2)
            opcode = first & 0x0F
            final = bool(first & 0x80)
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self.reader.read(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self.reader.read(8))[0]
            if length > 32 * 1024 * 1024:
                raise RuntimeError("DevTools message exceeded the test limit")
            mask = self.reader.read(4) if second & 0x80 else None
            payload = self.reader.read(length)
            if mask:
                payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
            if opcode == 8:
                raise RuntimeError("DevTools closed the connection")
            if opcode == 9:
                self.send(payload, 10)
                continue
            if opcode == 10:
                continue
            if opcode:
                self.fragments = [payload]
            else:
                self.fragments.append(payload)
            if final:
                return b"".join(self.fragments)

    def call(self, method, **params):
        self.number += 1
        number = self.number
        self.send(json.dumps({"id": number, "method": method, "params": params}).encode())
        while True:
            message = json.loads(self.receive())
            if message.get("method") == "Runtime.exceptionThrown":
                self.errors.append(str(message["params"]["exceptionDetails"].get("exception", {}).get("description", "exception"))[:300])
            elif message.get("method") == "Log.entryAdded" and message["params"]["entry"]["level"] == "error":
                self.errors.append(message["params"]["entry"]["text"][:200])
            elif message.get("method") == "Network.requestWillBeSent":
                self.requests.append(message["params"]["request"]["url"])
            if message.get("id") == number:
                if "error" in message:
                    raise RuntimeError(f"DevTools {method}: {message['error'].get('message', 'failed')}")
                return message.get("result", {})

    def evaluate(self, expression):
        result = self.call("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in result:
            raise RuntimeError(f"Browser evaluation failed: {result['exceptionDetails'].get('exception', {}).get('description', '')[:300]}")
        return result.get("result", {}).get("value")

    def navigate(self, url):
        self.call("Page.navigate", url=url)
        self.wait("document.readyState === 'complete'")

    def wait(self, expression, seconds=12):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if self.evaluate(f"!!({expression})"):
                return
            time.sleep(.1)
        raise AssertionError(f"Browser condition did not become true: {expression}")

    def viewport(self, width, height=900, mobile=False):
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=mobile)
        self.call("Emulation.setTouchEmulationEnabled", enabled=mobile, maxTouchPoints=5 if mobile else 1)

    def long_press(self, selector, seconds=.6):
        """A finger that stays down on the middle of an element."""
        x, y = self.evaluate(f"(() => {{ const box = document.querySelector({json.dumps(selector)}).getBoundingClientRect(); return [box.x + box.width / 2, box.y + 60]; }})()")
        self.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        time.sleep(seconds)
        self.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    def tap(self, selector):
        x, y = self.evaluate(f"(() => {{ const box = document.querySelector({json.dumps(selector)}).getBoundingClientRect(); return [box.x + box.width / 2, box.y + box.height / 2]; }})()")
        self.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        self.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    def screenshot(self, path):
        result = self.call("Page.captureScreenshot", format="png", fromSurface=True, captureBeyondViewport=False)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(base64.b64decode(result["data"]))

    def close(self):
        try:
            for stream in (self.reader, self.socket):
                if stream:
                    stream.close()
        finally:
            if self.process:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
            if hasattr(self, "temporary"):
                self.temporary.cleanup()
