"""Addresses without names.

An address ends up in places nobody looks after: the log of a proxy, the history of a browser. So questions travel in the
body of a request, and a picture or download, which a browser asks for by its address, has a reference: root and path,
sealed with a key that only this installation has. It holds no right of its own; whoever uses it has to be allowed there.

The seal is the synthetic-IV construction with HMAC-SHA256 from the standard library: the tag over the text is also the
start of the key stream. The same file therefore always has the same address, and a browser can keep its thumbnails.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from pathlib import Path
import secrets

from .errors import AppError
from .system import NO_FOLLOW


TAG = 16
LONGEST = 12_000


class References:
    def __init__(self, key_file: Path):
        self.key_file = key_file
        try:
            descriptor = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NO_FOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(secrets.token_bytes(64))
                handle.flush()
                os.fsync(handle.fileno())
        key = key_file.read_bytes()
        if len(key) != 64:
            raise RuntimeError("The key for references is damaged; remove it and a new one is made")
        self.sealing, self.hiding = key[:32], key[32:]
        self.forget_fleeting()

    def renew(self) -> None:
        """A new lasting key (when a place became traceless): every address made before, in a history, a log or a
        bookmark, is worth nothing from now on, also to whoever has the old key file. Logins here once more."""
        fresh = secrets.token_bytes(64)
        temporary = self.key_file.with_name(f".{self.key_file.name}.new")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | NO_FOLLOW, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(fresh)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.key_file)
        if hasattr(os, "O_DIRECTORY"):  # the new name is on the disk before anything counts on it
            folder = os.open(self.key_file.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
        self.sealing, self.hiding = fresh[:32], fresh[32:]

    def forget_fleeting(self) -> None:
        """A key that lives only in memory, for a place that leaves no trace: an address of it in a history, a log or a
        download list is worth nothing once it is let go of, or once Loci stopped, also to whoever has the key file."""
        self.generation = getattr(self, "generation", 0) + 1  # first: whoever sealed with the old key sees the change after
        self.fleeting = os.urandom(64)

    def local(self, value: str, purpose: str) -> str:
        """A second key that belongs to a login on this machine itself (see Application._who). Made from the login and the key of
        this installation, so it is nowhere stored, and is worth nothing without both."""
        made = hmac.new(self.sealing, b"\x01login\x00" + purpose.encode() + b"\x00" + value.encode("utf-8", "surrogateescape"), "sha256").digest()
        return base64.urlsafe_b64encode(made).decode("ascii").rstrip("=")

    def make(self, root: str, path: str, *, fleeting: bool = False) -> str:
        text = f"{root}\0{path}".encode("utf-8", "surrogateescape")
        sealing, hiding = (self.fleeting[:32], self.fleeting[32:]) if fleeting else (self.sealing, self.hiding)
        tag = self._tag(text, sealing)
        return base64.urlsafe_b64encode(tag + self._hidden(tag, text, hiding)).decode("ascii").rstrip("=")

    def read(self, reference: object) -> tuple[str, str]:
        root, path, _ = self.read_how(reference)
        return root, path

    def read_how(self, reference: object) -> tuple[str, str, bool]:
        """The place, and whether the address was made with the key that lives only in memory."""
        if isinstance(reference, str) and len(reference) <= LONGEST and reference.isascii():
            try:
                sealed = base64.urlsafe_b64decode(reference + "=" * (-len(reference) % 4))
            except ValueError:
                sealed = b""
            for sealing, hiding, fleeting in ((self.sealing, self.hiding, False), (self.fleeting[:32], self.fleeting[32:], True)):
                text = self._hidden(sealed[:TAG], sealed[TAG:], hiding)
                if len(sealed) > TAG and hmac.compare_digest(self._tag(text, sealing), sealed[:TAG]):
                    root, _, path = text.decode("utf-8", "surrogateescape").partition("\0")
                    return root, path, fleeting
        raise AppError(404, "not_found", "The file or folder was not found.")

    def _tag(self, text: bytes, sealing: bytes | None = None) -> bytes:
        return hmac.digest(self.sealing if sealing is None else sealing, text, "sha256")[:TAG]

    def _hidden(self, tag: bytes, text: bytes, hiding: bytes | None = None) -> bytes:
        """The text exclusive-or a stream that differs for every tag; done twice it is the text again."""
        stream = b"".join(hmac.digest(self.hiding if hiding is None else hiding, tag + number.to_bytes(4, "big"), hashlib.sha256) for number in range(len(text) // 32 + 1))
        return bytes(one ^ other for one, other in zip(text, stream))
