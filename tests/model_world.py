"""A model service that understands a handful of subjects: words of one subject lie together, and a picture is its colour."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import re
import threading
import zlib

from PIL import Image


SUBJECTS = [{"dog", "puppy", "wags", "barks"}, {"pond", "waterlily", "dig", "frog"}, {"bill", "pay", "euro", "invoice"}, {"green", "forest", "grass"}, {"red", "fire", "rose"}]
NOISE, WIDE = 24, 36  # a subject lies spread over many numbers, as in a real model: one large number is cut off


class FakeModel:
    def __init__(self):
        self.name, self.asked, self.broken = "fake-1", [], False
        self.headers = []
        self.shades = False  # a picture is as much a wood as it is green, instead of one or the other
        self.twist = None  # what a service that is not right does to its own answer
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/v1/models":  # what a service of the other protocol says it has
                    self.answer({"data": [{"id": "m"}]})
                else:
                    self.answer({"name": fake.name, "kinds": ["text", "image"]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.headers.append(dict(self.headers))
                fake.asked.append((body.get("kind"), body.get("items") or body.get("input")))
                if self.path == "/v1/embeddings":
                    self.answer({"data": [{"index": place, "embedding": vector(item)} for place, item in reversed(list(enumerate(body["input"])))]})
                else:
                    made = [picture(item, fake.shades) if body["kind"] == "image" else vector(item) for item in body["items"]]
                    self.answer({"vectors": fake.twist(made) if fake.twist else made})

            def answer(self, value):
                content = json.dumps(value).encode()
                self.send_response(500 if fake.broken else 200)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True).start()
        self.address = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def vector(text: str) -> list[float]:
    words = re.findall(r"\w+", text.lower())
    return [3.0 * sum(word in subject for word in words) / WIDE**.5 for subject in SUBJECTS for _ in range(WIDE)] + [((zlib.crc32(f"{place}{text}".encode()) % 1000) / 1000 - .5) * .2 for place in range(NOISE)]


def picture(content: str, shades: bool = False) -> list[float] | None:
    red, green, blue = Image.open(io.BytesIO(base64.b64decode(content))).convert("RGB").resize((1, 1)).getpixel((0, 0))
    if shades:
        made = vector("green forest")
        return made[:-9] + [blue / 150] + [-.2 - red / 90] * 8  # spread out, because one large number would be cut off
    return vector("grass" if green > red else "fire")
