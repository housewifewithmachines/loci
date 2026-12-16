"""Loci's side of the log: it can tell the witness something, and ask it to open the log for someone with the password."""

from __future__ import annotations

import json
from pathlib import Path
import socket

from .errors import AppError


PROBLEMS = {
    "no_log": (409, "There is no log yet. Make it first."),
    "exists": (409, "The log already exists."),
    "weak_password": (400, "Choose a password of at least 12 characters. A sentence is fine."),
    "wrong_password": (403, "This is not the password of the log. This attempt is written down too."),
    "throttled": (429, "Too many attempts. Wait a minute and try again."),
}


class Audit:
    def __init__(self, path: Path | None):
        self.path = path

    def ask(self, question: str, **values) -> dict:
        """One question, one answer. No answer is a refusal: without a log nothing is given to an agent."""
        if self.path is None:
            raise AppError(501, "not_installed", "The log for agents is not switched on in this installation.")
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(30)
                connection.connect(str(self.path))
                with connection.makefile("rwb") as stream:
                    stream.write(json.dumps({"ask": question, **values}, ensure_ascii=False).encode("utf-8", "replace") + b"\n")
                    stream.flush()
                    answer = json.loads(stream.readline())
        except (OSError, ValueError):
            raise AppError(503, "log_unavailable", "The log cannot be reached. Without a log an agent gets nothing.") from None
        if not answer.get("ok"):
            code = answer.get("error")
            status, message = PROBLEMS.get(code, (503, "The log could not write this down. Without a log an agent gets nothing."))
            raise AppError(status, code if code in PROBLEMS else "log_unavailable", message)
        return answer

    def tell(self, event: dict) -> int:
        return self.ask("tell", event=event)["n"]

    def status(self) -> dict:
        """For the settings: is there a witness, is there a log, and how long is it?"""
        if self.path is None:
            return {"installed": False, "reachable": False, "exists": False}
        try:
            answer = self.ask("status")
        except AppError:
            return {"installed": True, "reachable": False, "exists": False}
        return {"installed": True, "reachable": True, "exists": answer["exists"], "lines": answer["lines"], "head": answer["head"]}
