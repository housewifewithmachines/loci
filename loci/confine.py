"""Shut a process off from the file system, for the one that opens strange pictures. Linux does it (Landlock, since 5.13);
where it cannot, the process still has its ceiling on memory and time, and `confined` says so."""

from __future__ import annotations

import ctypes
import os
import platform
from pathlib import Path
import struct
import sys

from .system import LINUX


CREATE, ADD_RULE, RESTRICT, VERSION_ASKED, BENEATH, NO_NEW_PRIVILEGES = 444, 445, 446, 1, 1, 38
READ = 1 | 4 | 8  # execute (for libraries), read a file, read a folder
WRITE_FILE, REMOVE_FILE, MAKE_REG, REFER, TRUNCATE = 1 << 1, 1 << 5, 1 << 8, 1 << 13, 1 << 14
RIGHTS = {1: 13, 2: 14, 3: 15, 4: 15}  # how many rights each version of Landlock knows; 16 from the fifth
NET_TCP, SCOPED = 1 | 2, 1 | 2  # bind and connect TCP; abstract Unix sockets and signals
# seccomp, per machine: the audit architecture; the calls refused (socket, socketpair, io_uring_setup/enter/register, kill, tkill,
# tgkill, rt_sigqueueinfo, rt_tgsigqueueinfo, pidfd_send_signal); whether x32 numbers exist; and calls refused only for some of
# their arguments: fcntl F_SETOWN, F_SETSIG, F_SETOWN_EX and ioctl FIOSETOWN, SIOCSPGRP, through which a file sends a signal to
# another process (Landlock stops that only from Linux 6.12). Elsewhere no filter, and `confined` says no.
REFUSED = {
    "x86_64": (0xC000003E, (41, 53, 425, 426, 427, 62, 200, 234, 129, 297, 424), True, ((72, 1, (8, 10, 15)), (16, 1, (0x8901, 0x8902)))),
    "aarch64": (0xC00000B7, (198, 199, 425, 426, 427, 129, 130, 131, 138, 240, 424), False, ((25, 1, (8, 10, 15)), (29, 1, (0x8901, 0x8902)))),
}


def confined(writable: Path, *readable: str) -> bool:
    """From now on: read the system and Python (and `readable`), write in `writable`, and nothing else. There is no way back."""
    if not LINUX:  # these numbers mean something else there
        return False
    kernel = ctypes.CDLL(None, use_errno=True)
    version = kernel.syscall(CREATE, None, 0, VERSION_ASKED)
    if version < 1:
        return False
    everything = (1 << RIGHTS.get(version, 16)) - 1
    # From the fourth version Landlock can also forbid TCP (bind and connect, with no rule that allows one), and from the
    # sixth version signals and abstract Unix sockets outside this process.
    attributes = struct.pack("Q", everything) + (struct.pack("Q", NET_TCP) if version >= 4 else b"") + (struct.pack("Q", SCOPED) if version >= 6 else b"")
    rules = kernel.syscall(CREATE, ctypes.create_string_buffer(attributes, len(attributes)), len(attributes), 0)
    if rules < 0:
        return False
    try:
        system = {"/usr", "/lib", "/lib64", "/etc/ld.so.cache", sys.prefix, sys.base_prefix, *sys.path, *readable}
        # In its own folder it may make, write and replace files, and not read them, list them or start them.
        writing = everything & (WRITE_FILE | REMOVE_FILE | MAKE_REG | REFER | TRUNCATE)
        for place, rights in [*((name, READ) for name in system if name and os.path.exists(name)), (str(writable), writing)]:
            handle = os.open(place, os.O_PATH | os.O_CLOEXEC)
            try:
                allowed = rights if os.path.isdir(place) else rights & ~8
                if kernel.syscall(ADD_RULE, rules, BENEATH, ctypes.create_string_buffer(struct.pack("=Qi", allowed, handle), 12), 0):
                    return False
            finally:
                os.close(handle)
        return kernel.prctl(NO_NEW_PRIVILEGES, 1, 0, 0, 0) == 0 and kernel.syscall(RESTRICT, rules, 0) == 0 and no_new_sockets(kernel)
    finally:
        os.close(rules)


def no_new_sockets(kernel) -> bool:
    """A filter (seccomp) for what Landlock does not cover everywhere: no new socket (a Unix socket by its path is no file to
    Landlock; through one this process could reach systemd, D-Bus or the log of agents), not by socket() and not by io_uring,
    which makes sockets without it; no signal to another process (Landlock does that only from Linux 6.12); and nothing in
    another architecture's numbers, which would pass the filter unseen. What it needs it was handed before."""
    found = REFUSED.get(platform.machine())
    if not found:
        return False
    architecture, calls, x32, by_argument = found
    load, equal, greater, answer = 0x20, 0x15, 0x35, 0x06
    no, yes = 0x00050000 | 1, 0x7FFF0000  # EPERM, or as it was
    steps = [(load, 0, 0, 4), (equal, 1, 0, architecture), (answer, 0, 0, no), (load, 0, 0, 0)]
    if x32:
        steps.append((greater, 0, 1, 0x40000000))  # x32: the same architecture, other numbers
        steps.append((answer, 0, 0, no))
    for number in calls:
        steps += [(equal, 0, 1, number), (answer, 0, 0, no)]
    for number, argument, values in by_argument:
        steps.append((equal, 0, 2 * len(values) + 2, number))  # another call: past this block, with its number still loaded
        steps.append((load, 0, 0, 16 + 8 * argument))  # the low half of that argument
        for value in values:
            steps += [(equal, 0, 1, value), (answer, 0, 0, no)]
        steps.append((answer, 0, 0, yes))
    steps.append((answer, 0, 0, yes))
    filters = b"".join(struct.pack("=HBBI", *step) for step in steps)
    buffer = ctypes.create_string_buffer(filters, len(filters))
    header = struct.pack("=H6xQ", len(steps), ctypes.addressof(buffer))
    program = ctypes.create_string_buffer(header, len(header))
    return kernel.prctl(22, 2, program, 0, 0) == 0  # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
