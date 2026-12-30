"""The first start on someone's own computer: a few questions in the browser, and then Loci runs.

It asks which folders, whether Loci may change things in them and whether it may read what is in them. Then it writes the
configuration, starts Loci as a service of this person, and goes on to the page where they choose a name and a password. It runs
once, listens only on this machine, and answers only the page that has the key from the address it printed. Nobody is root here:
Loci can reach what this person can reach, and nothing more.
"""

from __future__ import annotations

import contextlib
import argparse
from collections.abc import Callable
import hmac
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.request

from . import desktop, version
from .accounts import Accounts
from .config import DEFAULT_LIMITS, Config, load_config
from .errors import AppError
from .reading import Reading
from .store import OWNER, Store
from .system import LINUX, MAC, WINDOWS, is_link
from .web import FileResponse, Handler, Parameters, Response, create_server, json_response


STATIC = Path(__file__).with_name("static")
PAGES = {file.relative_to(STATIC).as_posix(): file for file in STATIC.rglob("*") if file.is_file()}  # nothing outside this table can be asked for
USUAL = ("DOCUMENTS", "PICTURES", "DOWNLOADS" if MAC else "DOWNLOAD", "MUSIC", "MOVIES" if MAC else "VIDEOS", "DESKTOP")
PORTS = range(8340, 8360)
MOST = 12
DOORWAY = "Open Loci.html"
_MADE_DOORWAY: Path | None = None
WAITS = 3600  # for an answer; a browser does not tell that its window was closed
WINDOW = ("/usr/lib/loci/desktop/loci-window", "/usr/local/bin/loci-window")


class Places:
    """Where everything of this person lies."""

    def __init__(self, home: Path | None = None):
        self.home = home or Path.home()
        given = (lambda name, usual: Path(os.environ.get(name) or self.home / usual)) if home is None else (lambda _name, usual: self.home / usual)
        if WINDOWS:
            self.settings = Path(os.environ["LOCALAPPDATA"]) if home is None else self.home / "AppData/Local"
            self.config, self.state = self.settings / "Loci" / "settings" / "config.json", self.settings / "Loci" / "data"
            return
        if MAC:
            self.settings = self.home / "Library/Application Support"
            self.config, self.state = self.settings / "Loci/settings/config.json", self.settings / "Loci/data"
            return
        self.settings = given("XDG_CONFIG_HOME", ".config")
        self.config = self.settings / "loci" / "config.json"
        self.state = given("XDG_DATA_HOME", ".local/share") / "loci"

    def usual(self) -> list[Path]:
        """The folders a desktop knows by name, as far as they are there."""
        if WINDOWS:
            return [path for path in dict.fromkeys(desktop.known_folders()) if path.is_dir() and not is_link(path)]
        try:
            lines = (self.settings / "user-dirs.dirs").read_text("utf-8")
        except (OSError, UnicodeError):
            lines = ""
        named = dict(re.findall(r'^XDG_(\w+)_DIR="([^"\n]+)"', lines, re.M))
        found = [Path(named.get(name, "").replace("$HOME", str(self.home)) or self.home / name.title()) for name in USUAL]
        return [path for path in dict.fromkeys(found) if path != self.home and path.is_dir() and not is_link(path)]


def free_port() -> int:
    for port in PORTS:
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise AppError(503, "no_port", "Every address that Loci could use on this computer is taken.")


def make_config(folders: object, places: Places, port: int) -> dict:
    if not isinstance(folders, list) or not 1 <= len(folders) <= MOST or not all(isinstance(folder, dict) for folder in folders):
        raise AppError(400, "invalid_selection", "Choose one to twelve folders.")
    roots, taken = [], []
    for folder in folders:
        path = Path(str(folder.get("path")))
        if not path.is_absolute() or is_link(path) or not path.is_dir() or not os.access(path, os.R_OK | os.X_OK):
            raise AppError(400, "not_folder", "‘{name}’ is not a folder that Loci can open.", name=path.name)
        path = path.resolve()
        settings = places.config.parent  # where the key of Loci itself lies
        if path == places.home or path in places.home.parents or path in places.state.parents or path == settings or path in settings.parents:
            raise AppError(400, "too_wide", "‘{name}’ is too wide: Loci keeps its own things in there. Choose the folders inside it.", name=path.name or "/")
        if other := next((other for other in taken if path == other or path in other.parents or other in path.parents), None):
            raise AppError(400, "folder_twice", "‘{one}’ and ‘{other}’ lie in each other. Choose one of the two.", one=path.name, other=other.name)
        taken.append(path)
        name = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", path.name).encode("ascii", "ignore").decode().lower()).strip("-")[:24] or "folder"
        name = name if name[0].isalpha() else f"f-{name}"
        known = {root["id"] for root in roots}
        identifier = next(each for each in (name, *(f"{name}-{number}" for number in range(2, MOST + 2))) if each not in known)
        roots.append({"id": identifier, "label": path.name[:80], "path": str(path), "writable": folder.get("writable") is True and os.access(path, os.W_OK), "index_content": folder.get("read") is True})
    return {"schema": 1, "data_dir": str(places.state), "allowed_hosts": ["127.0.0.1"], "access": "own", "listen": {"host": "127.0.0.1", "port": port}, "roots": roots, "start_key": secrets.token_urlsafe(32)}


def hold_the_port(places: Places | None = None) -> None:
    """Tell loci.socket the port of this installation, so that systemd holds it (also while Loci restarts)."""
    places = places or Places()
    try:
        port = int(json.loads(places.config.read_text("utf-8")).get("listen", {}).get("port"))
    except (OSError, ValueError, TypeError):
        return
    folder = places.settings / "systemd" / "user" / "loci.socket.d"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    wanted = f"[Socket]\nListenStream=\nListenStream=127.0.0.1:{port}\n"
    file = folder / "port.conf"
    with contextlib.suppress(OSError):
        if file.read_text("utf-8") == wanted:
            return
    new = file.with_suffix(".new")
    new.write_text(wanted, encoding="utf-8")
    new.replace(file)


def running() -> bool:
    if not LINUX:
        return False
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", "loci.service"], timeout=10).returncode == 0
    return False


def start_service() -> None:
    """Also when it runs already: then this is a newer version, that takes its place."""
    if not LINUX:
        desktop.stop()
        desktop.start()
        return
    hold_the_port()
    # Loci lets go of the port and systemd takes it: once, on the change from an earlier version; after that systemd holds it.
    steps = [["daemon-reload"], ["enable", "loci.socket"], ["enable", "loci.service"]]
    if subprocess.run(["systemctl", "--user", "is-active", "--quiet", "loci.socket"], timeout=10).returncode:
        steps += [["stop", "loci.service"], ["start", "loci.socket"]]
    for command in [*steps, ["restart", "loci.service"]]:
        done = subprocess.run(["systemctl", "--user", *command], capture_output=True, text=True, timeout=60)
        if done.returncode and command == ["start", "loci.socket"]:
            # Someone else took the port in the moment it was free: Loci starts again on its own, and says what happened.
            subprocess.run(["systemctl", "--user", "start", "loci.service"], capture_output=True, timeout=60)
            raise AppError(503, "port_taken", "Another program took the address of Loci. Loci goes on as it was; see: systemctl --user status loci.socket")
        if done.returncode:
            raise AppError(503, "not_started", "Loci could not be started: {reason}", reason=done.stderr.strip()[:300])


def answers(address: str, key: str, seconds: float = 30, *, any_version: bool = False) -> bool:
    """Whether Loci is there, and really the one of this person: someone else on this machine could have taken its place at this address,
    and would get the invitation, or the password. Only who can read the configuration knows the answer to a question never asked before. Without a key nothing is taken for Loci."""
    asked = secrets.token_hex(16)
    expected = hmac.new(key.encode(), asked.encode(), "sha256").hexdigest()
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        try:
            with urllib.request.urlopen(f"{address}/health?ask={asked}", timeout=2) as answer:
                said = json.load(answer)
                if said.get("ok") and (any_version or said.get("version") == version()) and key and hmac.compare_digest(str(said.get("proof", "")), expected):
                    return True
        except (OSError, ValueError):
            pass
        time.sleep(.2)
    return False


class Setup:
    def __init__(self, places: Places, start: Callable[[], None] = start_service):
        self.places, self.start = places, start
        self.key = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.address = ""  # of Loci itself, once it runs
        self.done = threading.Event()

    def dispatch(self, method: str, path: str, _query: Parameters, handler: Handler) -> Response | FileResponse:
        reading = method in {"GET", "HEAD"}
        if path == "/health" and reading:  # the window asks whether this is the start it was given the key of
            asked = str(_query.text("ask", ""))[:64]
            return json_response({"ok": True, "setup": True, "proof": hmac.new(self.key.encode(), asked.encode(), "sha256").hexdigest()})
        if path == "/" and reading:
            return Response(200, (STATIC / "setup.html").read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/static/") and reading:
            file = PAGES.get(path.removeprefix("/static/"))
            if file:
                return FileResponse(file, file.name, inline=True, content_type=mimetypes.guess_type(file.name)[0] or "application/octet-stream")
        if method == "POST" and path in {"/setup/begin", "/setup/folders", "/setup/finish"}:
            if not hmac.compare_digest((handler.one_header("X-Loci-Setup") or "").encode("utf-8", "replace"), self.key.encode()):
                raise AppError(403, "key", "This page does not belong to this start. Open Loci again.")
            body = handler.json_body(64 * 1024)
            return json_response({"begin": self.begin, "folders": self.folders, "finish": self.finish}[path.removeprefix("/setup/")](body))
        raise AppError(404, "not_found", "This page or action does not exist.")

    def begin(self, _body: dict) -> dict:
        forget_doorway()  # it did its work
        return {"home": str(self.places.home), "folders": [{"path": str(path), "name": path.name, "writable": os.access(path, os.W_OK)} for path in self.places.usual()]}

    def folders(self, body: dict) -> dict:
        """The folders inside one, to walk to another place."""
        path = Path(str(body.get("path") or self.places.home))
        if not path.is_absolute() or not path.is_dir():
            raise AppError(400, "not_folder", "This is not a folder.")
        try:
            inside = sorted((entry.name for entry in os.scandir(path) if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False) and not entry.is_junction()), key=str.casefold)
        except OSError:
            raise AppError(403, "unreadable", "Loci may not look in here.") from None
        return {"path": str(path), "name": path.name or "/", "parent": str(path.parent) if path != path.parent else None, "folders": inside[:2000], "writable": os.access(path, os.W_OK)}

    def finish(self, body: dict) -> dict:
        with self.lock:
            if self.address or self.places.config.exists():
                raise AppError(409, "exists", "Loci has been set up on this computer already.")
            port = free_port()
            made = make_config(body.get("folders"), self.places, port)
            self.places.config.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            new = self.places.config.with_suffix(".new")
            new.unlink(missing_ok=True)
            with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as handle:
                json.dump(made, handle, ensure_ascii=False, indent=2)
            address = f"http://127.0.0.1:{port}"
            try:
                config = load_config(new)
                new.replace(self.places.config)
                self.start()
                if not answers(address, made["start_key"]):
                    raise AppError(503, "not_started", "Loci was started, but does not answer.")
            except BaseException as error:  # what did not work leaves nothing half done: the questions can be answered again
                new.unlink(missing_ok=True)
                self.places.config.unlink(missing_ok=True)
                if isinstance(error, ValueError):
                    raise AppError(400, "invalid_config", "Loci cannot work with these folders: {reason}", reason=str(error)) from None
                raise
            store = Store(config.data_dir)
            try:
                code = Accounts(config, store, Reading(config, store)).invite(OWNER)
            finally:
                store.close()
            self.address = f"{address}/#welcome={code}"
            threading.Timer(3, self.done.set).start()  # first the answer, then away
            return {"address": self.address}


def serve(setup: Setup):
    """A server for the questions, on a port the machine picks."""
    config = Config(data_dir=setup.places.state, allowed_hosts=frozenset({"127.0.0.1"}), own_login=True, proof_header="X-Proxy-Proof", proof_sha256=None, proof_file=None, socket=None,
                    socket_mode=0o600, host="127.0.0.1", port=0, roots={}, limits=dict(DEFAULT_LIMITS), models={}, cache_dir=None, witness=None)
    server = create_server(config, setup.dispatch)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .2}, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/#key={setup.key}"


def show(address: str) -> subprocess.Popen | None:
    """In the window of Loci when this desktop has what it needs, and otherwise in the browser. Gives the window."""
    if not LINUX:
        desktop.show(address)
        return None
    for program in WINDOW:
        if os.access(program, os.X_OK) and subprocess.run([program, "--check"], capture_output=True).returncode == 0:
            return subprocess.Popen([program], env={**os.environ, "LOCI_ADDRESS": address})  # what is on a command line, everyone on this machine can read
    opener = shutil.which("wslview") or shutil.which("xdg-open")
    if opener:
        subprocess.run([opener, unseen(address)], check=False)
    return None


def unseen(address: str) -> str:
    """An address with a key in it goes to the browser by way of a page that only this person can read. Not in a hidden folder:
    a browser that is shut off from the rest (a snap) can only open what lies in plain sight."""
    if "#" not in address:
        return address
    global _MADE_DOORWAY
    page = Path.home() / f"{DOORWAY.removesuffix('.html')}-{secrets.token_hex(4)}.html"  # never the name of a page of someone's own
    _MADE_DOORWAY = page
    with os.fdopen(os.open(page, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as handle:
        handle.write(f'<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer"><title>Loci</title><meta http-equiv="refresh" content="0; url={address}"><a href="{address}">Loci</a>\n')
    return page.as_uri()


def forget_doorway() -> None:
    """Only the page this start made."""
    if _MADE_DOORWAY is not None:
        _MADE_DOORWAY.unlink(missing_ok=True)


def main(arguments: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="loci open", description="Open Loci; the first time it asks a few questions.")
    parser.add_argument("--print", action="store_true", help="only say where to go, and open nothing")
    parser.add_argument("--quiet", action="store_true", help="start Loci when it has been set up, and show nothing")
    given = parser.parse_args(arguments)
    only_print = given.print
    places = Places()
    if places.config.exists():
        told = json.loads(places.config.read_text("utf-8"))
        if not told.get("start_key"):  # made by hand, or by an earlier Loci: from now on it has one, and the running Loci learns it
            told["start_key"] = secrets.token_urlsafe(32)
            new = places.config.with_suffix(".new")
            new.unlink(missing_ok=True)
            with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as handle:
                json.dump(told, handle, ensure_ascii=False, indent=2)
            new.replace(places.config)
        address, key = f"http://127.0.0.1:{told.get('listen', {}).get('port')}", str(told["start_key"])
        if not answers(address, key, .1) and running() and not answers(address, key, 2, any_version=True):
            # It runs and is busy: it is not stopped for that, or its port would be free for a moment, for someone else on
            # this machine to take. The window waits by itself. (An older version that proves itself is replaced, below.)
            pass
        elif not answers(address, key, .1):
            try:
                start_service()
            except AppError as error:
                raise SystemExit(error.message) from None
            if not answers(address, key):
                raise SystemExit("Loci does not answer at its own address. Another program may be using it; see: systemctl --user status loci")
        if given.quiet:
            return
        if only_print:
            print(address)
        else:
            show(address)
        return
    if given.quiet:
        return
    setup = Setup(places)
    server, address = serve(setup)
    if sys.stdout:  # there is none when Windows starts it from a menu
        print(f"Open this page to begin:\n  {address}", flush=True)
    window = None if only_print else show(address)
    try:
        until = time.monotonic() + WAITS
        while not setup.done.wait(1) and time.monotonic() < until:
            if window and window.poll() is not None and not setup.address:
                return  # closed before the end: nothing was changed
    except KeyboardInterrupt:
        return
    finally:
        server.shutdown()
        forget_doorway()
    if window:
        window.terminate()
        window.wait()
        show(setup.address)


if __name__ == "__main__":
    main(sys.argv[1:])
