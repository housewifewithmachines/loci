"""Model services: programs that turn text or a picture into numbers, so that things with the same meaning lie together.

Loci brings no model. The owner runs one and names its address in the configuration; `docs/MODELS.md` has the protocol.
Two kinds are understood: "loci" (text and pictures, see model_service.py) and "openai" (text only), which Ollama,
llama.cpp, vLLM and others speak.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import http.client
import ipaddress
import json
from pathlib import Path
import re
import socket
from urllib.parse import urlsplit


TAILNET = ipaddress.ip_network("100.64.0.0/10")  # every address Tailscale gives out
NETWORK = (".ts.net", ".local", ".lan", ".internal", ".home.arpa")
LARGEST_ANSWER = 64 * 1024**2
LONGEST_VECTOR = 16_384  # numbers in one answer of a model; the models that exist give a few thousand


class Unavailable(Exception):
    """The service does not answer, or not with what was asked."""


@dataclass(frozen=True)
class ModelService:
    id: str
    label: str
    protocol: str
    address: str
    model: str = ""
    question_start: str = ""  # some models want a word before a question, and another before what is searched
    text_start: str = ""
    key_file: str = ""  # holds the key of a service that asks for one; it is read at every question and never kept or logged

    @property
    def where(self) -> str:
        """`machine`, `network` or `external`: said to the owner before anything is sent."""
        if self.address.startswith("unix:"):
            return "machine"
        host = urlsplit(self.address).hostname or ""
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return "machine" if host == "localhost" else "network" if host.endswith(NETWORK) else "external"
        return "machine" if address.is_loopback else "network" if address.is_private or address in TAILNET else "external"

    @property
    def private(self) -> bool:
        """Nobody can read along: it stays on this machine, or goes through a network that encrypts itself (Tailscale)."""
        host = urlsplit(self.address).hostname or ""
        try:
            tailnet = ipaddress.ip_address(host) in TAILNET
        except ValueError:
            tailnet = host.endswith(".ts.net")
        return self.where == "machine" or tailnet

    def about(self) -> dict:
        """What it is now: `name` changes when the model behind the address does, and then old numbers mean nothing."""
        if self.protocol == "openai":
            # That protocol has no name of its own to ask for. The least is that the model is still there under this name;
            # who replaced the service and gives that name, is not seen (SECURITY.md).
            listed = self._ask("GET", "/v1/models", None, 10).get("data")
            if not isinstance(listed, list) or not any(isinstance(item, dict) and item.get("id") in {self.model, f"{self.model}:latest"} for item in listed):
                raise Unavailable("about")
            return {"name": self.model, "kinds": ["text"]}
        answer = self._ask("GET", "/about", None, 10)
        name, kinds = answer.get("name"), answer.get("kinds")
        if not isinstance(name, str) or not name or not isinstance(kinds, list) or "text" not in kinds:
            raise Unavailable("about")
        return {"name": name[:200], "kinds": [kind for kind in ("text", "image") if kind in kinds]}

    def vectors(self, kind: str, items: list, seconds: float = 300, *, size: int | None = None) -> list:
        """One list of numbers for each item, or None for what the model cannot read. `kind`: question, text or image. `size`:
        how many numbers there have to be; an answer of any other length is no answer."""
        if self.protocol == "openai":
            start = self.question_start if kind == "question" else self.text_start
            answer = self._ask("POST", "/v1/embeddings", {"model": self.model, "input": [start + item for item in items]}, seconds)
            try:
                found = [item["embedding"] for item in sorted(answer["data"], key=lambda item: item["index"])]
            except (KeyError, TypeError) as error:
                raise Unavailable("answer") from error
        else:
            sent = [base64.b64encode(item).decode("ascii") for item in items] if kind == "image" else items
            found = self._ask("POST", "/vectors", {"kind": kind, "items": sent}, seconds).get("vectors")
        if not isinstance(found, list) or len(found) != len(items) or not all(item is None or _direction(item, size) for item in found):
            raise Unavailable("answer")
        return found

    def _ask(self, method: str, path: str, body: dict | None, seconds: float) -> dict:
        connection = self._connection(seconds)
        try:
            connection.request(method, path, json.dumps(body).encode("utf-8") if body is not None else None, {"Content-Type": "application/json", **self._key()})
            response = connection.getresponse()
            content = response.read(LARGEST_ANSWER + 1)
            if response.status != 200 or len(content) > LARGEST_ANSWER:
                raise Unavailable(str(response.status))
            answer = json.loads(content)
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise Unavailable(type(error).__name__) from None
        finally:
            connection.close()
        if not isinstance(answer, dict):
            raise Unavailable("answer")
        return answer

    def _key(self) -> dict[str, str]:
        if not self.key_file:
            return {}
        key = Path(self.key_file).read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[!-~]{1,500}", key):
            raise ValueError("key")
        return {"Authorization": f"Bearer {key}"}

    def _connection(self, seconds: float) -> http.client.HTTPConnection:
        if self.address.startswith("unix:"):
            return _UnixConnection(self.address[5:], seconds)
        parts = urlsplit(self.address)
        kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        return kind(parts.hostname, parts.port, timeout=seconds)


def _direction(item: object, size: int | None) -> bool:
    return (isinstance(item, list) and 0 < len(item) <= LONGEST_VECTOR and size in (None, len(item))
            and all(type(number) in (int, float) and -1e30 < number < 1e30 for number in item))  # also says no to what is no number at all


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, seconds: float):
        super().__init__("localhost", timeout=seconds)
        self.path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def from_config(value: object) -> dict[str, ModelService]:
    """The `models` of the configuration. What leaves the machine has to be protected on its way."""
    if not isinstance(value, list) or len(value) > 10:
        raise ValueError("models must be a list of at most ten services")
    found = {}
    for item in value:
        if not isinstance(item, dict) or not all(isinstance(item.get(key, ""), str) for key in ("id", "label", "protocol", "address", "model", "question_start", "text_start", "key_file")):
            raise ValueError("each model must be an object with texts")
        service = ModelService(item.get("id", ""), item.get("label", ""), item.get("protocol", "loci"), item.get("address", "").rstrip("/"), item.get("model", ""), item.get("question_start", ""), item.get("text_start", ""), item.get("key_file", ""))
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", service.id) or service.id in found or not service.label:
            raise ValueError("each model needs its own id, and a label")
        if service.protocol not in {"loci", "openai"} or (service.protocol == "openai" and not service.model):
            raise ValueError("the protocol of a model is \"loci\", or \"openai\" with the name of a model")
        if not re.match(r"(unix:/|https?://[^/@]+$)", service.address):
            raise ValueError("the address of a model is http(s)://host:port or unix:/path")
        if not service.address.startswith(("https://", "unix:")) and not service.private:
            raise ValueError("a model on another machine needs https, so that nobody reads along on the way")
        if service.key_file and not service.key_file.startswith("/"):
            raise ValueError("the key_file of a model must be an absolute path")
        found[service.id] = service
    return found
