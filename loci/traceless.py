"""A storage place that is there only while something is mounted on it, for the owner alone, to look at and to download.

Loci keeps nothing of it: no thumbnails, no search index, no meaning, no recent files, stars, share links, versions or
choices about reading, and browsers are told to keep nothing either. What stays is the line in the configuration.

Whoever unmounts it can first send SIGUSR1: Loci then lets go of it within a second (a download that is being sent
stops) and shows it as gone until it is mounted again."""

from __future__ import annotations

import contextvars
import os
import signal
import socket
import threading
import time
from pathlib import Path

from .errors import AppError

_lock = threading.Lock()
# What may be done with a traceless root in this request: only looking (a folder, a document, a preview, a download).
looking = contextvars.ContextVar("looking", default=False)
decoded = contextvars.ContextVar("decoded", default=None)  # the generation of the fleeting key an address of this request was read with
_released: dict[str, str] = {}  # root id -> the mount that was let go of by a signal; a new mount is there again


def _mount(path: Path) -> str | None:
    """Which mount lies on this folder, or None when nothing does. On Linux its number in /proc/self/mountinfo, new for
    every mount (the kernel may give it out again later); elsewhere the device, when it differs from that of the folder above."""
    wanted = str(path)
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as table:
            found = None
            for line in table:
                fields = line.split(" ", 5)
                if len(fields) > 4 and _unescape(fields[4]) == wanted:
                    found = fields  # the last one is the one on top
        if found is None:
            return None
        major, _, minor = found[2].partition(":")
        try:  # and it is what the path leads to: not a mount that something mounted above it covers
            if os.stat(path).st_dev != os.makedev(int(major), int(minor)):
                return None
        except (OSError, ValueError):
            return None
        return found[0]
    except OSError:
        pass
    try:
        here, above = os.stat(path), os.stat(path.parent)
    except OSError:
        return None
    return f"dev:{here.st_dev}" if here.st_dev != above.st_dev else None


def _unescape(field: str) -> str:
    return field.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")


def mounted(path: Path) -> bool:
    return _mount(path) is not None


def present(root) -> bool:
    """Whether a traceless root can be seen now. Any other root always can."""
    if not root.traceless:
        return True
    _observe(root)
    with _lock:
        return _seen.get(root.id) is not None and root.id not in _released


def _observe(root) -> None:
    """Look at what lies there, under the one lock that release() takes too, so the two never overtake each other.
    Nothing there: a release is over. Anything else than last time (gone, or mounted anew): the addresses lose their worth."""
    with _lock:
        mount = _mount(root.path)
        if mount is None:
            _released.pop(root.id, None)
        changed = root.id in _seen and _seen[root.id] != mount
        # Changed: hidden while the old addresses lose their worth, and only then the new mount is seen. The actions take
        # locks of their own, so they run outside this one.
        _seen[root.id] = None if changed else mount
    if changed:
        for action in _on_release:
            action()
        with _lock:
            if _seen.get(root.id) is None:
                _seen[root.id] = mount


def current(root) -> str | None:
    """The mount that lies there now: a sending stops when it is another than the one it began on."""
    return _mount(root.path)


_sending: set = set()  # the connections that are sending a file of a traceless place now
_on_release: list = []
_seen: dict[str, str | None] = {}  # the last mount seen on each traceless root  # what else forgets when a place is let go of (the fleeting key of the addresses)


def sending(connection) -> None:
    with _lock:
        _sending.add(connection)


def sent(connection) -> None:
    with _lock:
        _sending.discard(connection)


def on_release(action) -> None:
    _on_release.append(action)


def release(roots) -> None:
    """Let go: hidden until the watcher saw nothing mounted there, every sending stops at once, and the addresses lose their worth."""
    for root in roots:
        if root.traceless:
            with _lock:
                if (mount := _mount(root.path)) is not None:
                    _released[root.id] = mount
    with _lock:
        connections = list(_sending)
    for connection in connections:  # also a sending that waits for a slow phone: its socket closes under it
        try:
            connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
    for action in _on_release:
        action()


def watch(roots) -> None:
    """Every second a look at every traceless root, also when nobody asks: an unmount and a new mount between two
    requests (the kernel may give the same mount number again) is seen, and a release ends when the mount is gone."""
    places = [root for root in roots if root.traceless]
    if places:
        threading.Thread(target=_watch, args=(places,), name="loci-traceless", daemon=True).start()


def _watch(places) -> None:
    while True:
        for root in places:
            _observe(root)
        time.sleep(1)


def listen(roots) -> None:
    """SIGUSR1 lets go of every traceless root, and never stops Loci (which is what it would do without this). Only from
    the main thread, where Python lets a signal be handled; the work itself is done beside it."""
    if hasattr(signal, "SIGUSR1"):  # not on Windows, where a traceless place is only ever gone when it is unmounted
        signal.signal(signal.SIGUSR1, lambda *_: threading.Thread(target=release, args=(list(roots),), name="loci-release", daemon=True).start())


def check(scope) -> None:
    """A request that does more than look refuses a traceless root: no star, share link, copy, choice or anything else
    that would leave a trace of it behind."""
    if scope.traceless and not looking.get():
        raise AppError(403, "traceless", "This place can only be looked at.")
