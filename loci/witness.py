"""The keeper of the log: a small program of its own, run as a user of its own.

Loci can ask it four things over a Unix socket: `status`, `create` (once), `tell` and `read`. There is no question that
changes or removes a line, so also someone who has taken over Loci cannot. Reading asks for the log password and is
itself written down first.

    python3 -m loci.witness --folder /var/lib/loci-witness --socket /run/loci-witness/witness.sock
    python3 -m loci.witness --folder /var/lib/loci-witness check [--head NUMBER:HASH]
    python3 -m loci.witness --socket /run/loci-witness.sock head        # to note down somewhere else
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import socket
import sys
import threading
import time

from .ledger import Ledger, WrongPassword


LARGEST = 16 * 1024**2
SHORTEST = 12
ATTEMPTS, ATTEMPT_SECONDS = 5, 60


class Refused(Exception):
    """An answer for the one who asked; the first argument is its code."""


class Keeper:
    def __init__(self, ledger: Ledger):
        self.ledger = ledger
        self.lock = threading.Lock()
        self.wrong: list[float] = []
        self.actions = {"status": self.status, "create": self.create, "tell": self.tell, "read": self.read}

    def answer(self, question: dict) -> dict:
        action = self.actions.get(question.get("ask"))
        if not action:
            raise Refused("unknown_question")
        with self.lock:
            return action(question)

    def status(self, _) -> dict:
        return {"exists": self.ledger.public is not None, "lines": self.ledger.number, "head": self.ledger.head}

    def create(self, question: dict) -> dict:
        password = question.get("password")
        if self.ledger.public is not None:
            raise Refused("exists")
        if not isinstance(password, str) or not SHORTEST <= len(password) <= 256 or len(set(password)) < 5:
            raise Refused("weak_password")
        self.ledger.create(password)
        self.ledger.add({"kind": "log", "action": "created"})
        return self.status(question)

    def tell(self, question: dict) -> dict:
        if self.ledger.public is None:
            raise Refused("no_log")
        event = question.get("event")
        if not isinstance(event, dict):
            raise Refused("no_event")
        return {"n": self.ledger.add({key: value for key, value in event.items() if key not in {"n", "at", "unreadable"}})}

    def read(self, question: dict) -> dict:
        if self.ledger.public is None:
            raise Refused("no_log")
        now = time.monotonic()
        self.wrong = [moment for moment in self.wrong if now - moment < ATTEMPT_SECONDS]
        if len(self.wrong) >= ATTEMPTS:
            raise Refused("throttled")
        reader, password = str(question.get("reader", ""))[:100], question.get("password")
        try:
            private = self.ledger.unlock(password if isinstance(password, str) and len(password) <= 256 else "")
        except WrongPassword:
            self.wrong.append(now)
            self.ledger.add({"kind": "log", "action": "refused", "reader": reader})
            raise Refused("wrong_password") from None
        below, limit = question.get("below"), question.get("limit", 100)
        below = below if type(below) is int and below > 0 else None
        who, words = (str(question.get(key) or "")[:200] for key in ("who", "words"))
        chain = self.ledger.check()
        self.ledger.add({"kind": "log", "action": "read", "reader": reader, "asked": {"below": below, "who": who, "words": words}})
        found = self.ledger.read(private, below=below, limit=limit if type(limit) is int and 1 <= limit <= 500 else 100, who=who, words=words)
        return {**found, "chain": chain}


def serve(listener: socket.socket, keeper: Keeper) -> None:
    slots = threading.BoundedSemaphore(32)
    while True:
        try:
            connection, _ = listener.accept()
        except OSError:
            return  # closed: the end
        slots.acquire()
        threading.Thread(target=_converse, args=(connection, keeper, slots), daemon=True).start()


def _converse(connection: socket.socket, keeper: Keeper, slots: threading.BoundedSemaphore) -> None:
    """One question, one answer."""
    try:
        with connection, connection.makefile("rwb") as stream:
            connection.settimeout(30)
            line = stream.readline(LARGEST + 1)
            try:
                if len(line) > LARGEST or not line.endswith(b"\n"):
                    raise Refused("too_large")
                question = json.loads(line)
                if not isinstance(question, dict):
                    raise Refused("unknown_question")
                answer = {"ok": True, **keeper.answer(question)}
            except Refused as refusal:
                answer = {"ok": False, "error": str(refusal)}
            except ValueError:
                answer = {"ok": False, "error": "unknown_question"}
            except Exception as error:
                logging.error("The log could not be written or read (%s)", type(error).__name__)
                answer = {"ok": False, "error": "failed"}
            stream.write(json.dumps(answer, ensure_ascii=False).encode("utf-8") + b"\n")
            stream.flush()
    except OSError:
        pass  # the one who asked has gone
    finally:
        slots.release()


def listen(path: Path | None) -> socket.socket:
    """The socket systemd opened for us (so its owner can be Loci, and this program another user), or one of our own."""
    if os.environ.get("LISTEN_PID") == str(os.getpid()) and os.environ.get("LISTEN_FDS") == "1":
        return socket.socket(fileno=3)
    if path is None:
        raise SystemExit("witness: name a --socket, or start it from a systemd socket unit")
    if path.is_socket():
        path.unlink()
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    previous = os.umask(0o177)
    try:
        listener.bind(str(path))
    finally:
        os.umask(previous)
    listener.listen(32)
    return listener


def main() -> int:
    parser = argparse.ArgumentParser(prog="python3 -m loci.witness", description="Keeps the log of what agents saw and did.")
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--socket", type=Path)
    parser.add_argument("command", nargs="?", choices=["check", "head"])
    parser.add_argument("--head", help="NUMBER:HASH, as it was noted somewhere else: was that line ever changed?")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if arguments.command == "head":
        return _head(arguments.socket)
    if arguments.folder is None:
        parser.error("name the --folder of the log")
    if arguments.command == "check":
        return _check(Ledger(arguments.folder), arguments.head)
    keeper = Keeper(Ledger(arguments.folder))
    logging.info("The witness is listening")
    serve(listen(arguments.socket), keeper)
    return 0


def _head(path: Path | None) -> int:
    """The last number and hash. They tell nothing about what is in the log, and everything about whether it was changed."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(30)
        connection.connect(str(path))
        connection.sendall(b'{"ask":"status"}\n')
        with connection.makefile("rb") as stream:
            answer = json.loads(stream.readline())
    if not answer.get("exists"):
        return 1
    print(f"{answer['lines']}:{answer['head']}")
    return 0


def _check(ledger: Ledger, noted: str | None) -> int:
    if ledger.public is None:
        print("There is no log here.")
        return 1
    chain = ledger.check()
    if chain["broken"]:
        print(f"BROKEN: line {chain['broken']} does not follow from the one before it.")
        return 1
    if noted:
        number, _, known = noted.partition(":")
        if not number.isdigit() or ledger.hash_of(int(number)) != known:
            print(f"BROKEN: line {number} is gone or is not what it was.")
            return 1
    print(f"Whole: {chain['lines']} lines. Head {chain['lines']}:{chain['head']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
