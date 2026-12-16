"""Slows down guessing: after so many wrong attempts in a period, the next one has to wait."""

from __future__ import annotations

import threading
import time

from .errors import AppError


MOST = 20_000  # names that are remembered at the same time


class Throttle:
    def __init__(self, attempts: int, seconds: int, code: str, message: str):
        self.attempts, self.seconds, self.code, self.message = attempts, seconds, code, message
        self.stamps: dict[str, list[float]] = {}
        self.swept = 0.0
        self.lock = threading.Lock()

    def check(self, key: str) -> None:
        with self.lock:
            self._check(key)

    def take(self, key: str) -> None:
        """Count the attempt before it is judged, so many at the same moment do not slip through together."""
        with self.lock:
            self._check(key)
            self.stamps.setdefault(key, []).append(time.monotonic())

    def add(self, key: str) -> None:
        with self.lock:
            self.stamps.setdefault(key, []).append(time.monotonic())

    def clear(self, key: str) -> None:
        with self.lock:
            self.stamps.pop(key, None)

    def _check(self, key: str) -> None:
        now = time.monotonic()
        if len(self.stamps) > MOST and now - self.swept > 1:  # looked through as a whole only now and then, or every attempt would cost as much as all of them
            self.swept = now
            self.stamps = {name: recent for name, stamps in self.stamps.items() if (recent := [stamp for stamp in stamps if now - stamp < self.seconds])}
        if len(self.stamps) > MOST and key not in self.stamps:
            # Never forget a name that is still being held back: otherwise many new names would set it free. Then no new name now.
            raise AppError(429, self.code, self.message, {"Retry-After": str(self.seconds)})
        if key in self.stamps:
            self.stamps[key] = [stamp for stamp in self.stamps[key] if now - stamp < self.seconds]
        if len(self.stamps.get(key, ())) >= self.attempts:
            raise AppError(429, self.code, self.message, {"Retry-After": str(self.seconds)})
