"""Loci on the desktop of Windows and of a Mac: where the folders of this person are, starting in the background, and a window.

There is no service and no administrator: a process without a window of its own, that starts when someone logs in and ends when
they log out. `pythonw -m loci open` is what the Start menu runs, `-m loci open --quiet` what runs at login, `-m loci stop` the
way to end it, which the installer uses before it puts a new version in its place. On a Mac the system itself does this, from one
file in ~/Library/LaunchAgents.
"""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time
import webbrowser

from .system import MAC, NO_WINDOW


DETACHED, OWN_GROUP = 0x8, 0x200
KNOWN = ("FDD39AD0-238F-46AF-ADB4-6C85480369C7", "33E28130-4E1E-4676-835A-98395C3BC3BB", "374DE290-123F-4565-9164-39C4925E467B", "4BD8D571-6D19-48D3-BE97-422220080E43",
         "18989B1D-99B5-455B-841C-AB7C74E4DDFC", "B4BFCC3A-DB2C-424C-B029-7FE99A87C641")  # documents, pictures, downloads, music, videos, desktop
LABEL = "org.loci.Loci"
EDGE = ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")


def known_folders() -> list[Path]:
    """Asked of Windows itself: OneDrive, or the person, may have put them somewhere else."""
    found = []
    ask = ctypes.windll.shell32.SHGetKnownFolderPath
    ask.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    import uuid
    for name in KNOWN:
        place = ctypes.c_wchar_p()
        if ask(uuid.UUID(name).bytes_le, 0, None, ctypes.byref(place)) == 0 and place.value:
            found.append(Path(place.value))
        ctypes.windll.ole32.CoTaskMemFree(place)
    return found


def _number(places) -> Path:
    return places.state / "running"


def agent(places, python: str) -> dict:
    """What a Mac has to know to keep Loci running for this person, from logging in until logging out."""
    return {"Label": LABEL, "ProgramArguments": [python, "-P", "-m", "loci", "--config", str(places.config)], "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}, "ProcessType": "Interactive",
            "EnvironmentVariables": {"PYTHONPATH": str(Path(__file__).resolve().parent.parent), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}, "Umask": 0o077,
            "WorkingDirectory": str(places.state), "StandardErrorPath": str(places.state / "loci.log")}


def _launch(*arguments: str) -> int:
    return subprocess.run(["/bin/launchctl", *arguments], capture_output=True, timeout=60).returncode


def start() -> None:
    """The server, loose from what started it. What it has to say goes to a small log beside its data."""
    from .setup import Places

    places = Places()
    places.state.mkdir(parents=True, exist_ok=True)
    if MAC:
        file = places.home / "Library/LaunchAgents" / f"{LABEL}.plist"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(plistlib.dumps(agent(places, sys.executable)))
        for _ in range(20):  # the one before may need a moment to go
            if _launch("bootstrap", f"gui/{os.getuid()}", str(file)) == 0:
                return
            time.sleep(.5)
        raise OSError("launchctl did not take Loci")
    quiet = Path(sys.executable).with_name("pythonw.exe")
    with open(places.state / "loci.log", "wb") as log:
        process = subprocess.Popen([str(quiet if quiet.exists() else sys.executable), "-P", "-m", "loci", "--config", str(places.config)], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   creationflags=DETACHED | OWN_GROUP | NO_WINDOW, close_fds=True, cwd=places.state)
    _number(places).write_text(str(process.pid), encoding="ascii")


def stop() -> None:
    """Only a process that is really ours: a number can have gone to another program since."""
    from .setup import Places

    if MAC:
        _launch("bootout", f"gui/{os.getuid()}/{LABEL}")
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    try:
        number = int(_number(Places()).read_text("ascii"))
    except (OSError, ValueError):
        return
    handle = kernel.OpenProcess(0x1000 | 0x1 | 0x100000, False, number)  # ask its name, end it, wait for it
    if handle:
        name, size = ctypes.create_unicode_buffer(1024), ctypes.c_uint32(1024)
        kernel.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, name, ctypes.byref(size))
        if Path(name.value).parent == Path(sys.executable).parent:
            kernel.TerminateProcess(ctypes.c_void_p(handle), 0)
            kernel.WaitForSingleObject(ctypes.c_void_p(handle), 10000)
        kernel.CloseHandle(ctypes.c_void_p(handle))
    _number(Places()).unlink(missing_ok=True)


def show(address: str) -> None:
    """In a window without the browser around it when Edge is there, and it is on nearly every Windows; otherwise in the browser."""
    if MAC:
        from .setup import unseen
        subprocess.run(["/usr/bin/open", unseen(address)], check=False)
        return
    for place in EDGE:
        program = Path(os.environ.get(place, "")) / "Microsoft/Edge/Application/msedge.exe"
        if os.environ.get(place) and program.is_file():
            subprocess.Popen([str(program), f"--app={address}", "--window-size=1360,900"], creationflags=DETACHED, close_fds=True)
            return
    webbrowser.open(address)
