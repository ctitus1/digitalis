"""One process, as /proc has it: its name, its command line, its parent and when it began.

One that has ended, or that this user can't look at, has an empty answer, never an error. PIDs are used
again: born() tells a process from a later one with the same number.
"""
from __future__ import annotations

import os
from collections.abc import Iterator

# Places in stat(). Times are in clock ticks: os.sysconf("SC_CLK_TCK").
STATE, PARENT, USER, SYSTEM, THREADS, BORN = 0, 1, 11, 12, 17, 19


def _read(pid: int | str, what: str) -> str:
    try:
        with open(f"/proc/{pid}/{what}", "rb", buffering=0) as f:
            return f.read().decode(errors="replace")
    except OSError:
        return ""


def name(pid: int | str) -> str:
    return _read(pid, "comm").rstrip("\n")


def argv(pid: int | str) -> list[str]:
    return [a for a in _read(pid, "cmdline").split("\0") if a]


def stat(pid: int | str) -> list[str]:
    """Return the fields of /proc/PID/stat after the name, which can hold spaces and brackets itself."""
    return _read(pid, "stat").rpartition(")")[2].split()


def born(pid: int | str) -> str:
    """Return a process's start time, in clock ticks since boot."""
    f = stat(pid)
    return f[BORN] if f else ""


def above(pid: int) -> Iterator[int]:
    """Yield a process, its parent and so on, without init."""
    while pid > 1:
        yield pid
        f = stat(pid)
        pid = int(f[PARENT]) if f else 0


def family(pid: int) -> set[int]:
    """Return a process and all under it."""
    kids: dict[int, list[int]] = {}
    for p in everyone():
        if f := stat(p):
            kids.setdefault(int(f[PARENT]), []).append(p)
    found, todo = set(), [pid]
    while todo:
        p = todo.pop()
        if p not in found:
            found.add(p)
            todo += kids.get(p, [])
    return found


def everyone() -> list[int]:
    return [int(p) for p in os.listdir("/proc") if p.isdigit()]


def mine() -> Iterator[int]:
    """Yield the processes of this user, also those of another session and in a sandbox."""
    uid = os.getuid()
    for p in everyone():
        try:
            if os.stat(f"/proc/{p}").st_uid == uid:
                yield p
        except OSError:                          # it has just ended
            continue
