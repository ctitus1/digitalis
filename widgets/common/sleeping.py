"""The lock that keeps the machine from going to sleep while a password opens the session.

The lock screen (widgets/lock) takes it exclusively before it unlocks, and keeps it until it exits.
`digitalis sleep` (lib/digitalis/lock.py) and the session's guard (lib/digitalis/guard.py) take it
shared before they look whether the session is locked. The command keeps it until the machine is on
its way to sleep, the guard until the machine has slept.

It is a flock, so the kernel releases it when its process ends, however that happens. A process that
is stopped (SIGSTOP) keeps it and would keep the user out: `retire()` ends that one. If the
guard's thread hangs, the watch it belongs to takes the lock back (`Guard.free`).
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import signal
import time
from pathlib import Path

from .env import runtime_dir

# A difference in slept() that counts as a sleep. Reading the clocks takes under 0.001 s.
SLEPT_S = 0.01


def boottime() -> float:
    """Return the seconds since the machine started, with the time it was suspended."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def slept() -> float | None:
    """Return how many seconds the machine has been suspended since it started.

    CLOCK_MONOTONIC and GLib's timers stand still during a sleep, CLOCK_BOOTTIME doesn't.
    The clocks are read again if anything came between the readings, such as a sleep.
    None means that they gave no answer.
    """
    with contextlib.suppress(OSError):
        for _ in range(20):
            before = boottime()
            awake = time.clock_gettime(time.CLOCK_MONOTONIC)
            if boottime() - before < 0.001:
                return before - awake
    return None


def slept_since(before: float | None) -> bool:
    """Return whether the machine has slept since slept() returned `before`. False if unknown."""
    now = slept()
    return before is not None and now is not None and now - before > SLEPT_S


def hold(wait: float = 0.0, shared: bool = False):
    """Take the lock, and return the open file that holds it. Closing the file releases the lock.

    None means that another process still has it after `wait` seconds.
    OSError means that the file can't be made, for example on a full disk.

    Args:
        wait: How many seconds to block.
        shared: Share it with others that send the machine to sleep. The lock screen doesn't.
    """
    run = runtime_dir()
    run.mkdir(parents=True, exist_ok=True, mode=0o700)
    f = open(run / "opening.lock", "a")
    end = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(f, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            if time.monotonic() >= end:
                f.close()
                return None
        except OSError:
            f.close()
            raise
        time.sleep(0.02)


def holders() -> set[int]:
    """Return the processes that hold the lock shared, from the kernel's list of locks."""
    try:
        st = os.stat(runtime_dir() / "opening.lock")
        rows = [ln.split() for ln in Path("/proc/locks").read_text().splitlines()]
    except OSError:
        return set()
    file = f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}"
    return {int(r[4]) for r in rows if r[1] == "FLOCK" and r[3] == "READ" and r[5] == file}


def stopped(pid: int, commands) -> bool:
    """Return whether a process is one of these `digitalis` commands, and stopped.

    Stopped means by SIGSTOP or a debugger. Each command is the exact list of its arguments.
    """
    proc = Path(f"/proc/{pid}")
    argv = proc.joinpath("cmdline").read_bytes().split(b"\0")[:-1]
    return (proc.stat().st_uid == os.getuid() and argv[1:2] != [] and argv[1].rpartition(b"/")[2] == b"digitalis"
            and argv[2:] in commands and proc.joinpath("stat").read_bytes().rpartition(b")")[2].split()[0] in b"Tt")


def retire(seen: tuple[int, int] | None, pids: set[int], commands=([b"sleep"], [b"idle", b"watch"])) -> tuple[int, int] | None:
    """End a stopped process, once two calls in a row have found it stopped.

    A stopped process keeps its lock and its duties from everybody else. A running one is never
    ended. The lock screen calls this for those that send the machine to sleep. The session's watch
    calls it for a stopped `digitalis lock` when no lock screen is in front (keep_lock).

    `seen` is what the last call returned. Its pidfd still means the same process if the number
    is given to another one.
    """
    if seen is not None:
        pid, fd = seen
        with contextlib.suppress(OSError):
            if pid in pids and stopped(pid, commands):
                signal.pidfd_send_signal(fd, signal.SIGKILL)
        os.close(fd)
        return None
    for pid in pids:
        with contextlib.suppress(OSError):
            fd = os.pidfd_open(pid)
            with contextlib.suppress(OSError):
                if stopped(pid, commands):
                    return pid, fd
            os.close(fd)
    return None
