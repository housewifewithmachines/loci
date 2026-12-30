"""A model service for `docs/MODELS.md`: offers a model of sentence-transformers to Loci, on this machine.

    python3 model_service.py --model /path/to/model --socket /run/loci-model.sock

It needs torch and sentence-transformers, which Loci itself does not; run it in an environment of its own, as a user of
its own, without a network. It never sees a file: Loci sends text, and small copies of pictures.
"""

from __future__ import annotations

import argparse
import base64
from http.server import BaseHTTPRequestHandler
import io
import json
import os
from pathlib import Path
import socket
from socketserver import ThreadingMixIn, UnixStreamServer
import sys
import threading


LARGEST = 64 * 1024**2
MOST = 64
STEP = 2


class Model:
    def __init__(self, path: str, threads: int, edge: int):
        os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(threads)
        self.model = SentenceTransformer(path, device="cpu", model_kwargs={"torch_dtype": torch.bfloat16}, local_files_only=True)
        self.edge = edge
        self.turn = threading.Condition()
        self.busy, self.questions = False, 0
        size = sum(file.stat().st_size for file in Path(path).rglob("*.safetensors"))
        self.name = f"{Path(path).name}-{size:x}-{edge}"
        self.kinds = ["text", "image"] if self._picture(_dot()) is not None else ["text"]

    def vectors(self, kind: str, items: list) -> list:
        """Someone who asks is waiting; someone who has files read is not. So reading goes in small steps, and between two
        steps a question goes first."""
        if kind == "question":
            return self._alone(True, lambda: self._encode(self.model.encode_query, items))
        if kind == "image":
            return [self._alone(False, lambda item=item: self._picture(base64.b64decode(item))) for item in items]
        return [vector for start in range(0, len(items), STEP)
                for vector in self._alone(False, lambda start=start: self._encode(self.model.encode_document, items[start:start + STEP]))]

    def _alone(self, question: bool, work):
        with self.turn:
            self.questions += question
            self.turn.wait_for(lambda: not self.busy and (question or not self.questions))
            self.questions -= question
            self.busy = True
        try:
            return work()
        finally:
            with self.turn:
                self.busy = False
                self.turn.notify_all()

    @staticmethod
    def _encode(encode, items: list[str]) -> list:
        return encode(items, batch_size=8, convert_to_numpy=True, normalize_embeddings=True).astype("float32").round(6).tolist()

    def _picture(self, content: bytes) -> list | None:
        from PIL import Image, ImageOps

        try:
            Image.MAX_IMAGE_PIXELS = 100_000_000
            image = ImageOps.exif_transpose(Image.open(io.BytesIO(content))).convert("RGB")
            image.thumbnail((self.edge, self.edge))
            return self.model.encode_document([image], batch_size=1, convert_to_numpy=True, normalize_embeddings=True)[0].astype("float32").round(6).tolist()
        except Exception as error:  # a picture that cannot be read, or a model that reads only text
            print(f"a picture was not read ({type(error).__name__})", file=sys.stderr, flush=True)
            return None


def _dot() -> bytes:
    from PIL import Image

    content = io.BytesIO()
    Image.new("RGB", (64, 64), (90, 140, 90)).save(content, "PNG")
    return content.getvalue()


class Handler(BaseHTTPRequestHandler):
    model: Model

    def do_GET(self):
        self._send(200, {"name": self.model.name, "kinds": self.model.kinds}) if self.path == "/about" else self._send(404, {})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", ""))
            if self.path != "/vectors" or not 0 < length <= LARGEST:
                raise ValueError
            asked = json.loads(self.rfile.read(length))
            kind, items = asked["kind"], asked["items"]
            if kind not in {"question", *self.model.kinds} or not isinstance(items, list) or not 0 < len(items) <= MOST or not all(isinstance(item, str) for item in items):
                raise ValueError
            self._send(200, {"vectors": self.model.vectors(kind, items)})
        except (ValueError, KeyError, TypeError):
            self._send(400, {})

    def _send(self, status: int, value: dict) -> None:
        content = json.dumps(value).encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_args) -> None:
        """Nothing of what is asked."""

    def address_string(self) -> str:
        return "local"


class Server(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True


def main() -> None:
    parser = argparse.ArgumentParser(description="Offer a model of sentence-transformers to Loci.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--socket", type=Path, help="not needed when systemd opens it")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--edge", type=int, default=896, help="pictures are made this small first")
    arguments = parser.parse_args()
    handler = type("ModelHandler", (Handler,), {"model": Model(arguments.model, arguments.threads, arguments.edge)})
    if os.environ.get("LISTEN_PID") == str(os.getpid()):
        server = Server("", handler, bind_and_activate=False)
        server.socket.close()
        server.socket = socket.socket(fileno=3)
    else:
        if not arguments.socket:
            parser.error("name a --socket")
        arguments.socket.unlink(missing_ok=True)
        server = Server(str(arguments.socket), handler)
        arguments.socket.chmod(0o600)
    print("the model is ready", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
