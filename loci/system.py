"""What Linux, Windows and a Mac do differently, in one place. The rest of Loci hardly knows which of them it runs on."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path, PurePosixPath
import stat
import sys
import unicodedata


WINDOWS, MAC, LINUX = sys.platform == "win32", sys.platform == "darwin", sys.platform.startswith("linux")
NO_FOLLOW = getattr(os, "O_NOFOLLOW", 0)
HIDDEN, BELOW_NORMAL, NO_WINDOW = 0x2, 0x4000, 0x08000000
# Names that Windows gives to devices, whatever comes after the dot.
DEVICES = {"con", "prn", "aux", "nul", "conin$", "conout$", *(f"{kind}{number}" for kind in ("com", "lpt") for number in "0123456789\u00b9\u00b2\u00b3")}


def open_plain(path: Path):
    """A file in a storage place, opened as what was checked: not a link at its end, and on Linux not by way of a folder that became
    a link after the check either. Whoever swaps a name in between gets a refusal, not another file."""
    # Not blocking: a pipe put in the place of a file would otherwise wait for ever here, before it can be refused.
    descriptor = os.open(path, os.O_RDONLY | NO_FOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise IsADirectoryError(f"not an ordinary file: {path}")
        if LINUX and os.readlink(f"/proc/self/fd/{descriptor}") != str(path):
            raise PermissionError(f"the path changed while it was opened: {path}")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def read_plain(path: Path) -> bytes:
    with open_plain(path) as handle:
        return handle.read()


def strange_name(name: str, windows: bool = WINDOWS) -> bool:
    """A name that Windows would read as something else: another stream of a file, a device, or the same file without its last dot."""
    return windows and (any(sign in name for sign in '<>:"|?*\\') or name.endswith((".", " ")) or name.partition(".")[0].rstrip(" ").casefold() in DEVICES)


def is_link(path: Path, info: os.stat_result | None = None) -> bool:
    """A link to another place, also the kind only Windows has (a junction), which looks like an ordinary folder to most of Python."""
    return (stat.S_ISLNK(info.st_mode) if info else os.path.islink(path)) or os.path.isjunction(path)


def walk(folder: Path):
    """Every folder below this one with the files in it. Nothing behind a link."""
    for directory, folders, files in os.walk(folder, followlinks=False):
        folders[:] = [name for name in folders if not os.path.isjunction(os.path.join(directory, name))]
        yield directory, folders, files


def _other_spellings(name: str) -> set[str]:
    """Ways to write a name that a careless disk takes for the same one: exFAT and FAT, most disks of a Mac, a share of Windows."""
    return {name.swapcase(), unicodedata.normalize("NFC", name), unicodedata.normalize("NFD", name), f"{name}.", name.rstrip(".")} - {name, "", "."}


def _really_called(folder: Path, name: str) -> str:
    """What the folder itself says the name is. Only a disk that takes two spellings for one costs more than a glance."""
    try:
        info = os.lstat(folder / name)
    except OSError:
        return name  # not there, so nothing has this name
    for other in _other_spellings(name):
        try:
            again = os.lstat(folder / other)
        except (OSError, ValueError):
            continue
        if (again.st_dev, again.st_ino) == (info.st_dev, info.st_ino):
            break
    else:
        return name
    with os.scandir(folder) as entries:
        same = [entry.name for entry in entries if entry.inode() == info.st_ino or entry.name == name]
    return name if name in same else same[0] if same else ""


def same_place(root: Path, parts: tuple[str, ...]) -> bool:
    """Some disks open `private` as well when the folder is called `Private`, and Windows also `PRIVAT~1`. A rule about a folder has to
    hold for every way to write it, so there is only one way: as it is really called."""
    if WINDOWS:
        return os.path.realpath(root.joinpath(*parts)) == os.path.join(os.path.realpath(root), *parts)
    return all(_really_called(root.joinpath(*parts[:place]), part) == part for place, part in enumerate(parts))


def real_name(root: Path, folder: str) -> str:
    """A folder inside a root as it is really called, so that a rule in the configuration holds however it was typed."""
    if WINDOWS:
        return Path(os.path.realpath(root / folder)).relative_to(os.path.realpath(root)).as_posix()
    current = root
    for part in PurePosixPath(folder).parts:
        current = current / (_really_called(current, part) or part)
    return current.relative_to(root).as_posix()


def hide(path: Path) -> None:
    """A name with a dot is hidden on Linux by itself."""
    if WINDOWS:
        ctypes.windll.kernel32.SetFileAttributesW(str(path), HIDDEN)


def child(**more: str) -> dict:
    """The environment of a process that does one job: as little as it can do with. On Windows also without a black window."""
    environment = {"PYTHONPATH": str(Path(__file__).resolve().parent.parent), "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8", "PYTHONUTF8": "1", **more}
    if not WINDOWS:
        return {"env": {"PATH": "/usr/bin", **environment}}
    environment |= {name: os.environ[name] for name in ("SYSTEMROOT", "TEMP", "TMP") if name in os.environ}
    return {"env": environment, "creationflags": NO_WINDOW}


def modest(memory: int) -> None:
    """This process from now on: at most so much memory, and after the others in the queue for the processor."""
    if not WINDOWS:
        import resource
        try:
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        except ValueError:
            if not MAC:  # a Mac refuses this one; there only the time is limited, by whoever started this process
                raise
        os.nice(5)
        return
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD), ("least", ctypes.c_size_t), ("most", ctypes.c_size_t),
                    ("processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("counters", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t), ("peak", ctypes.c_size_t * 2)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    job, limits = kernel.CreateJobObjectW(None, None), Extended()
    limits.basic.flags, limits.basic.processes, limits.process_memory = 0x100 | 0x8, 1, memory  # and it can start no other process
    if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        raise OSError(ctypes.get_last_error(), "no ceiling on memory")
    kernel.SetPriorityClass(kernel.GetCurrentProcess(), BELOW_NORMAL)
