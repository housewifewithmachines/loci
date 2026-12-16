"""The log itself: lines that can only be added, each tied to the one before, each closed to everyone but the owner.

A line is JSON: its number, the time, the SHA-256 of the whole previous line, and the event, sealed. Sealing needs only
the public key, so whoever writes the log cannot read it back. The private key is kept locked with the log password.
Changing, removing or swapping a line breaks the chain from there on; cutting off the end does not, which is why the last
hash (`head`) should also be kept somewhere else.
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


COST, BLOCK = 2**17, 8
ONCE = bytes(12)  # every key below is used for exactly one message, so the nonce may be fixed


class WrongPassword(Exception):
    pass


def _encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _wrapping(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=COST, r=BLOCK, p=1, maxmem=256 * COST * BLOCK, dklen=32)


def _shared(secret: bytes, sender: bytes, receiver: bytes) -> ChaCha20Poly1305:
    return ChaCha20Poly1305(HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"loci log" + sender + receiver).derive(secret))


def _bound(number: int, moment: str, before: str) -> bytes:
    """What the seal also vouches for: an event cannot be moved to another line."""
    return f"{number}|{moment}|{before}".encode("ascii")


class Ledger:
    def __init__(self, folder: Path):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.key_file = folder / "key.json"
        self.public: bytes | None = None
        self.number, self.head, self.month = 0, "", ""
        if self.key_file.exists():
            self._load()

    # ---- the key -------------------------------------------------------------------------------------------------

    def create(self, password: str) -> None:
        if self.key_file.exists():
            raise FileExistsError("the log exists")
        private = X25519PrivateKey.generate()
        salt, public = secrets.token_bytes(16), private.public_key().public_bytes_raw()
        locked = ChaCha20Poly1305(_wrapping(password, salt)).encrypt(ONCE, private.private_bytes_raw(), public)
        self._write_new(self.key_file, json.dumps({"schema": 1, "public": _encode(public), "salt": _encode(salt), "locked": _encode(locked)}).encode("ascii"))
        self._load()

    def unlock(self, password: str) -> X25519PrivateKey:
        stored = json.loads(self.key_file.read_bytes())
        try:
            private = ChaCha20Poly1305(_wrapping(password, base64.b64decode(stored["salt"]))).decrypt(ONCE, base64.b64decode(stored["locked"]), self.public)
        except InvalidTag:
            raise WrongPassword from None
        return X25519PrivateKey.from_private_bytes(private)

    def _write_new(self, path: Path, content: bytes) -> None:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        self._sync_folder()

    def _sync_folder(self) -> None:
        descriptor = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def _load(self) -> None:
        self.public = base64.b64decode(json.loads(self.key_file.read_bytes())["public"])
        self.number, self.head = 0, hashlib.sha256(self.public).hexdigest()
        for line in self._lines():
            self.number, self.head = self.number + 1, hashlib.sha256(line).hexdigest()
        self.month = max((path.stem for path in self.folder.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9].jsonl")), default="")

    # ---- adding --------------------------------------------------------------------------------------------------

    def add(self, event: dict) -> int:
        """Returns after the line is on the disk. The time is the log's own: nobody else says when something was."""
        number, moment = self.number + 1, datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        sender = X25519PrivateKey.generate()
        mine = sender.public_key().public_bytes_raw()
        box = _shared(sender.exchange(X25519PublicKey.from_public_bytes(self.public)), mine, self.public)
        sealed = mine + box.encrypt(ONCE, json.dumps(event, ensure_ascii=False).encode("utf-8", "replace"), _bound(number, moment, self.head))
        line = json.dumps({"n": number, "at": moment, "before": self.head, "sealed": _encode(sealed)}, separators=(",", ":")).encode("ascii")
        # Never back to an earlier file, also not when the clock is: the order of the files is the order of the lines.
        self.month = max(self.month, moment[:7])
        path = self.folder / f"{self.month}.jsonl"
        fresh = not path.exists()
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            size = os.fstat(descriptor).st_size
            if size and os.pread(descriptor, 1, size - 1) != b"\n":
                # A power cut left half a line. It stays, as a line of its own: nothing is ever taken out.
                os.write(descriptor, b"\n")
                os.fsync(descriptor)
                os.close(descriptor)
                descriptor = -1
                self._load()
                return self.add(event)
            content = memoryview(line + b"\n")
            while content:
                content = content[os.write(descriptor, content):]
            os.fsync(descriptor)
            if fresh:
                self._sync_folder()
        except OSError:
            # Perhaps the line is there, or half of it. What the file says counts, and not what was meant to be in it.
            self._load()
            raise
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        self.number, self.head = number, hashlib.sha256(line).hexdigest()
        return number

    # ---- reading -------------------------------------------------------------------------------------------------

    def _lines(self):
        for path in sorted(self.folder.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9].jsonl")):
            with path.open("rb") as handle:
                for line in handle:
                    yield line.rstrip(b"\n")

    def check(self) -> dict:
        """Walk the chain, without any key. `broken` is the first line that does not fit, or None."""
        before, count, broken = hashlib.sha256(self.public).hexdigest(), 0, None
        for line in self._lines():
            count += 1
            try:
                known = json.loads(line)
                fits = known["before"] == before and known["n"] == count
            except (ValueError, KeyError, TypeError):
                known, fits = None, False
            # Half a line, left by a power cut, is followed by one that names it: the chain holds.
            if not fits and broken is None and known is not None:
                broken = count
            before = hashlib.sha256(line).hexdigest()
        if broken is None and (count, before) != (self.number, self.head):
            broken = count + 1  # lines are missing that this process wrote itself
        return {"lines": count, "head": before, "broken": broken}

    def hash_of(self, number: int) -> str | None:
        return next((hashlib.sha256(line).hexdigest() for place, line in enumerate(self._lines(), 1) if place == number), None)

    def open(self, line: bytes, private: X25519PrivateKey) -> dict | None:
        """One event, or None when the line was not sealed for this log or not in this place."""
        try:
            known = json.loads(line)
            sealed = base64.b64decode(known["sealed"], validate=True)
            box = _shared(private.exchange(X25519PublicKey.from_public_bytes(sealed[:32])), sealed[:32], self.public)
            return {"n": known["n"], "at": known["at"], **json.loads(box.decrypt(ONCE, sealed[32:], _bound(known["n"], known["at"], known["before"])))}
        except (ValueError, KeyError, TypeError, InvalidTag):
            return None

    def read(self, private: X25519PrivateKey, *, below: int | None = None, limit: int = 100, who: str = "", words: str = "", looked: int = 20_000) -> dict:
        """Newest first. `next` is where to go on when there is more, or when enough lines were opened for one answer."""
        entries, wanted = [], words.casefold()
        position = None
        for place, line in self._backwards(below):
            position = place
            looked -= 1
            event = self.open(line, private)
            if event is None:
                event = {"n": place, "unreadable": True}
            elif (who and event.get("who") != who) or (wanted and wanted not in json.dumps(event, ensure_ascii=False).casefold()):
                event = None
            if event:
                entries.append(event)
            if len(entries) >= limit or looked <= 0:
                break
        return {"entries": entries, "next": position if position and position > 1 else None}

    def _backwards(self, below: int | None):
        """(position, line) from the end, one month in memory at a time."""
        paths = sorted(self.folder.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9].jsonl"), reverse=True)
        place = self.number
        for path in paths:
            for line in reversed(path.read_bytes().splitlines()):
                if below is None or place < below:
                    yield place, line
                place -= 1
