"""Strict, installation-independent configuration loading."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import unicodedata

from .models import ModelService, from_config
from .system import NO_FOLLOW, is_link, real_name


ROOT_ID = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
LINK = re.compile(r"/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*/?")
DEFAULT_LIMITS = {
    "upload_bytes": 5 * 1024**3,
    "document_bytes": 8 * 1024**2,
    "json_bytes": 4 * 1024**2,
    "search_results": 500,
}


def plainly(name: str) -> str:
    """Without the difference between capitals, or between the two ways to write an é."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


@dataclass(frozen=True)
class Root:
    id: str
    label: str
    path: Path
    writable: bool
    index_content: bool
    exclude: frozenset[str] = frozenset()
    mirror: frozenset[str] = frozenset()  # folders that another program keeps; here they are only looked at and copied from
    secret: frozenset[str] = frozenset()  # folders that do not exist here, for anyone; "**/Name" is that name wherever it lies
    indexed: bool = True  # whether the search index looks here at all
    traceless: bool = False  # there only while mounted, for the owner, to look at; Loci keeps nothing of it (traceless.py)
    collections: tuple[tuple[str, str], ...] = ()  # (name, folder): places to search in with one tap, such as the albums of a photo library

    def keeps_secret(self, clean: str) -> bool:
        """Capitals do not count: a rule that is there to protect something should not fail on one."""
        parts = plainly(clean).split("/")
        return any(secret[3:] in parts if secret.startswith("**/") else parts[:secret.count("/") + 1] == secret.split("/") for secret in self.secret)


@dataclass(frozen=True)
class Config:
    data_dir: Path
    allowed_hosts: frozenset[str]
    own_login: bool
    proof_header: str
    proof_sha256: str | None
    proof_file: Path | None
    socket: Path | None
    socket_mode: int
    host: str
    port: int
    roots: dict[str, Root]
    limits: dict[str, int]
    models: dict[str, ModelService] = field(default_factory=dict)  # for search by meaning; none is used until the owner says so
    cache_dir: Path | None = None  # where what can be made again is kept; without it, with the rest in data_dir
    start_key: str = ""  # on someone's own computer: with this Loci shows `loci open` that it is the one that was started
    witness: Path | None = None  # the socket of the log; without it there is no way in for agents
    links: tuple[tuple[str, str], ...] = ()  # pages beside Loci, on the same address, in the sidebar of the owner


def _text(value: object, name: str, maximum: int = 255) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{name} must be a non-empty string of at most {maximum} characters")
    if "\x00" in value:
        raise ValueError(f"{name} contains a null byte")
    return value.strip()


def _integer(value: object, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


def _folders(value: object, root: Path, name: str) -> frozenset[str]:
    """Folders with a rule of their own. A misspelled one stops the start: silence would mean that the rule does not hold."""
    if not isinstance(value, list) or len(value) > 1000:
        raise ValueError(f"{name} must be a list of folders inside the root")
    result = set()
    for item in value:
        pure = PurePosixPath(_text(item, f"folder in {name}", 4096))
        if pure.is_absolute() or ".." in pure.parts or not pure.parts:
            raise ValueError(f"a folder in {name} must be a path inside its root")
        if not (root / pure).exists():
            raise ValueError(f"a folder in {name} does not exist")
        result.add(real_name(root, pure.as_posix()))
    return frozenset(result)


def _secrets(value: object) -> frozenset[str]:
    """Not looked at whether they are there: Loci does not touch these folders, also not for that."""
    if not isinstance(value, list) or len(value) > 1000:
        raise ValueError("secret must be a list of folders inside the root")
    result = set()
    for item in value:
        text = _text(item, "folder in secret", 4096)
        pure = PurePosixPath(text.removeprefix("**/"))
        if pure.is_absolute() or ".." in pure.parts or not pure.parts or (text.startswith("**/") and len(pure.parts) != 1) or "*" in pure.as_posix() or "\\" in text:
            raise ValueError("a folder in secret must be a path inside its root, or **/ and one name")
        result.add(("**/" if text.startswith("**/") else "") + plainly(pure.as_posix()))
    return frozenset(result)


def _collections(value: object, root: Path) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, dict) or len(value) > 8:
        raise ValueError("collections must name at most eight folders")
    return tuple((_text(name, "name of a collection", 40), *_folders([folder], root, "collections")) for name, folder in value.items())


def _access(value: object) -> tuple[str, str | None, Path | None]:
    """How a request shows that it passed the login of the proxy: a secret header, of which only the SHA-256 is known.

    "own" means that Loci asks people to log in itself; "open" that nobody does."""
    if value == "own":
        return "X-Proxy-Proof", None, None
    if value == "open":
        if os.environ.get("LOCI_ALLOW_INSECURE") != "yes":
            raise ValueError("open access requires LOCI_ALLOW_INSECURE=yes")
        return "X-Proxy-Proof", None, None
    if not isinstance(value, dict):
        raise ValueError("access must be \"own\", or name the proof header and its SHA-256")
    header = _text(value.get("header", "X-Proxy-Proof"), "access header", 64)
    if not re.fullmatch(r"[A-Za-z0-9-]+", header):
        raise ValueError("the access header is not a header name")
    if value.get("sha256_file") is not None:
        proof_file = Path(_text(value["sha256_file"], "access sha256_file", 4096)).expanduser()
        if not proof_file.is_absolute():
            raise ValueError("access sha256_file must be absolute")
        return header, None, proof_file
    digest = _text(value.get("sha256"), "access sha256", 64).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("access sha256 must be a SHA-256 hex digest")
    return header, digest, None


def _links(value: object) -> tuple[tuple[str, str], ...]:
    """Only a path on this same address: the sidebar never sends anyone to another site."""
    if not isinstance(value, list) or len(value) > 8 or not all(isinstance(item, dict) for item in value):
        raise ValueError("links must be a list of at most eight pages")
    result = tuple((_text(item.get("label"), "label of a link", 40), _text(item.get("path"), "path of a link", 200)) for item in value)
    if not all(LINK.fullmatch(place) for _, place in result):
        raise ValueError("the path of a link must look like /name/")
    return result


def load_config(path: Path | None = None, *, require_files: bool = True) -> Config:
    """Load configuration without reading any secret values into logs."""
    configured_path = str(path) if path is not None else os.environ.get("LOCI_CONFIG", "")
    if not configured_path:
        raise ValueError("LOCI_CONFIG must name a JSON configuration file")
    config_path = Path(configured_path)
    if config_path.stat().st_size > 64 * 1024:
        raise ValueError("configuration is too large")
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schema") != 1:
        raise ValueError("unsupported configuration schema")

    roots: dict[str, Root] = {}
    raw_roots = raw.get("roots")
    if not isinstance(raw_roots, list) or not 1 <= len(raw_roots) <= 32:
        raise ValueError("one to 32 roots are required")
    for item in raw_roots:
        if not isinstance(item, dict):
            raise ValueError("each root must be an object")
        root_id = _text(item.get("id"), "root id", 32)
        if not ROOT_ID.fullmatch(root_id) or root_id in roots:
            raise ValueError("root IDs must be unique lowercase identifiers")
        root_path = Path(_text(item.get("path"), "root path", 4096)).expanduser()
        if not root_path.is_absolute():
            raise ValueError("root paths must be absolute")
        if require_files and is_link(root_path):
            raise ValueError("a configured root cannot be a symlink")
        root_path = root_path.resolve(strict=require_files)
        if require_files and not root_path.is_dir():
            raise ValueError("each root must be a real directory")
        traceless = item.get("traceless") is True
        roots[root_id] = Root(
            id=root_id,
            label=_text(item.get("label"), "root label", 80),
            path=root_path,
            writable=item.get("writable") is True and not traceless,
            index_content=item.get("index_content") is True and not traceless,
            exclude=frozenset() if traceless else _folders(item.get("exclude", []), root_path, "exclude"),  # not looked at while closed
            mirror=frozenset() if traceless else _folders(item.get("mirror", []), root_path, "mirror"),
            secret=_secrets(item.get("secret", [])),
            indexed=item.get("indexed", True) is not False and not traceless,
            traceless=traceless,
            collections=() if traceless else _collections(item.get("collections", {}), root_path),
        )

    for one in roots.values():
        for other in roots.values():
            if one is not other and (one.path == other.path or other.path in one.path.parents):
                raise ValueError(f"the root {one.id} lies inside the root {other.id}; its rules would not hold by the other way in")
    hosts = raw.get("allowed_hosts")
    if not isinstance(hosts, list) or not hosts:
        raise ValueError("allowed_hosts cannot be empty")
    normalized_hosts = frozenset(_text(host, "host", 255).lower() for host in hosts)
    header, proof_hash, proof_file = _access(raw.get("access"))

    listen = raw.get("listen", {})
    if not isinstance(listen, dict):
        raise ValueError("listen must be an object")
    socket_value = listen.get("socket")
    socket_path = Path(socket_value).expanduser() if socket_value else None
    if socket_path and not socket_path.is_absolute():
        raise ValueError("socket path must be absolute")
    socket_mode = int(str(listen.get("socket_mode", "0660")), 8)
    if stat.S_IMODE(socket_mode) & 0o007:
        raise ValueError("socket must not be accessible to other users")
    host = _text(listen.get("host", "127.0.0.1"), "listen host", 255)
    host = os.environ.get("LOCI_BIND", host)
    if host not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("TCP listening is restricted to loopback; use a Unix socket behind the proxy")
    port = _integer(listen.get("port", 0), "listen port", 0, 65535)
    port_override = os.environ.get("LOCI_PORT")
    if port_override is not None:
        if not port_override.isdigit():
            raise ValueError("LOCI_PORT must be a number")
        port = _integer(int(port_override), "LOCI_PORT", 0, 65535)

    raw_limits = raw.get("limits", {})
    if not isinstance(raw_limits, dict):
        raise ValueError("limits must be an object")
    limits = {}
    for key, default in DEFAULT_LIMITS.items():
        limits[key] = _integer(raw_limits.get(key, default), key, 1, 20 * 1024**3)

    audit = raw.get("audit", {})
    if not isinstance(audit, dict) or (audit and not isinstance(audit.get("socket"), str)):
        raise ValueError("audit must name the socket of the witness")
    witness = Path(audit["socket"]) if audit else None
    if witness and not witness.is_absolute():
        raise ValueError("the socket of the witness must be absolute")

    data_dir = Path(_text(raw.get("data_dir"), "data_dir", 4096)).expanduser()
    if not data_dir.is_absolute():
        raise ValueError("data_dir must be absolute")
    data_dir = data_dir.resolve(strict=False)
    for root in roots.values():
        if data_dir == root.path or root.path in data_dir.parents:
            raise ValueError("data_dir cannot be inside a served root")
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    data_dir = data_dir.resolve(strict=True)
    cache_dir = Path(_text(raw["cache_dir"], "cache_dir", 4096)) if raw.get("cache_dir") else None
    if cache_dir:
        if not cache_dir.is_absolute():
            raise ValueError("cache_dir must be absolute, and outside every served root")
        cache_dir = cache_dir.resolve(strict=False)  # where it really is: `..` and a link do not count
        if any(cache_dir == root.path or root.path in cache_dir.parents for root in roots.values()):
            raise ValueError("cache_dir must be absolute, and outside every served root")
        cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        cache_dir = cache_dir.resolve(strict=True)
    return Config(
        data_dir=data_dir,
        allowed_hosts=normalized_hosts,
        own_login=raw.get("access") == "own",
        proof_header=header,
        proof_sha256=proof_hash,
        proof_file=proof_file,
        socket=socket_path,
        socket_mode=socket_mode,
        host=host,
        port=port,
        roots=roots,
        limits=limits,
        models=from_config(raw.get("models", [])),
        cache_dir=cache_dir,
        witness=witness,
        links=_links(raw.get("links", [])),
        start_key=_text(raw["start_key"], "start_key", 200) if raw.get("start_key") else "",
    )


def proof_matches(config: Config, supplied: str | None) -> bool:
    """Compare digests; the proof itself is never stored or logged. The file is read every time, so it can be rotated."""
    expected = config.proof_sha256
    if expected is None and config.proof_file is None:
        return True
    if not supplied or len(supplied) > 1024:
        return False
    if config.proof_file:
        try:
            descriptor = os.open(config.proof_file, os.O_RDONLY | NO_FOLLOW)
            with os.fdopen(descriptor, "rb") as handle:
                expected = handle.read(200).decode("ascii").strip().lower()
        except (OSError, UnicodeDecodeError):
            return False
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            return False
    return hmac.compare_digest(hashlib.sha256(supplied.encode("utf-8")).hexdigest(), expected)
