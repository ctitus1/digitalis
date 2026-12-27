"""The files that say a resident runs and how to reach it: RUN/<name>.pid and RUN/<name>.sock.

    write_pid("snap")                 `digitalis` sends its signals to this PID. A second copy ends here
    srv = listen(SOCK)                after write_pid
    drop_pid("snap", SOCK, MARK)      at the end: all of them, unless another process has them now

A process that has to quit while it is busy may get to it only when its successor runs. The
files are the successor's then, and without them nobody could reach it. The PID file says whose they
all are, and changes hands under one lock.

No GTK here, for those that run without it (modal, thaw, kbd) or before it (wall). The other widgets
import these from common/resident.py.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import socket
import sys
from pathlib import Path

from . import procs
from .env import runtime_dir


def is_bar(pid: int) -> bool:
    """Return whether a process is the bar of Digitalis, and not a Waybar of the user's own.

    `digitalis bar` starts it without an argument, and then it reads Digitalis's files. One of the
    user's own names its files with -c.
    """
    return procs.argv(pid) == ["waybar"]


def locked() -> bool:
    """Return whether the session is locked: `digitalis lock` runs, by its PID file.

    A crash can leave the file behind, and its number can belong to another process since.
    """
    try:
        return "lock" in procs.argv(int((runtime_dir() / "lock.pid").read_text()))
    except (OSError, ValueError):
        return False


@contextlib.contextmanager
def pid_files():
    """Lock the PID files for one process. The lock has its own file, because those get replaced."""
    run = runtime_dir()
    run.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(run / "pids.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield run


def holds(pid: int, lock: Path) -> str:
    """Return how a process has a lock file locked: "held", "replaced" or "" (not at all).

    "replaced": the file it locked was removed since, so it keeps nobody out. This looks in
    /proc and not at the lock's owner: the kernel names the process that took a lock, which has
    handed it on and ended.
    """
    path = os.path.realpath(lock)
    try:
        for fd in os.listdir(f"/proc/{pid}/fd"):
            at = os.readlink(f"/proc/{pid}/fd/{fd}")
            if at not in (path, f"{path} (deleted)"):
                continue
            with open(f"/proc/{pid}/fdinfo/{fd}") as f:
                if not any(line.startswith("lock:") and " WRITE " in line for line in f):
                    continue                 # only open, as while someone waits for it
            if at != path:
                return "replaced"
            # A sandbox can have another file at the same path.
            if os.path.samestat(os.stat(f"/proc/{pid}/fd/{fd}"), os.stat(path)):
                return "held"
    except OSError:                          # it has ended, or isn't ours to look at
        pass
    return ""


def _holder(name: str, lock: Path) -> int | None:
    """Return another live process that runs NAME.py and holds this lock.

    `digitalis` hands a resident its lock at the start, so the look through /proc is only for one
    that was started in another way. A child that outlived its resident runs something else.
    """
    try:
        with open(lock) as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return None
    except BlockingIOError:
        pass
    except OSError:
        return None
    if holds(os.getpid(), lock):
        return None
    for p in procs.everyone():
        script = next((a for a in procs.argv(p)[1:] if not a.startswith("-")), "")
        if os.path.basename(script) == f"{name}.py" and holds(p, lock) == "held":
            return p
    return None


def write_pid(name: str) -> None:
    """Write this process's PID. If another live one has NAME.lock, end this process instead.

    With the file, a second one would take the signals of the first, and with the socket its
    messages. `digitalis` would lose the first one, and start a third at the second one's end.
    """
    with pid_files() as run:
        if pid := _holder(name, run / f"{name}.lock"):
            print(f"{name}: already runs as process {pid}, so this one ends. For a test, set XDG_RUNTIME_DIR to a folder of its own.",
                  file=sys.stderr, flush=True)
            os._exit(1)
        put_pid(run, name, os.getpid())


def put_pid(run: Path, name: str, pid: int) -> None:
    """Write a PID file. The caller has pid_files()."""
    # Renamed when it is whole, because it is read without the lock.
    tmp = run / f".{name}.pid.{os.getpid()}"
    tmp.write_text(str(pid))
    tmp.replace(run / f"{name}.pid")


def drop_pid(name: str, *files: Path) -> None:
    """Remove `files` and the PID file, if that has this process's PID.

    A PID file that stayed would soon name another program.
    """
    with contextlib.suppress(OSError, ValueError), pid_files() as run:
        f = run / f"{name}.pid"
        if f.read_text().strip() == str(os.getpid()):
            for x in (*files, f):
                x.unlink(missing_ok=True)


def listen(path: Path, backlog: int = 8) -> socket.socket:
    """Return the socket on which this resident takes its words, after removing one left behind.

    Without a socket nobody could reach the process, and its PID file would keep another one from
    starting. So the process then exits, and the session's watch starts a new one.
    """
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        path.unlink(missing_ok=True)
        srv.bind(str(path))
        srv.listen(backlog)
    except OSError as e:
        print(f"{path}: no socket to be had ({e}): ending", file=sys.stderr, flush=True)
        os._exit(1)
    return srv
