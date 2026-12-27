"""Other programs: run them, start and stop the ones that stay, signal them, show notifications."""
from __future__ import annotations

import atexit
import contextlib
import fcntl
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .base import HOME, RUN, write_atomic
from .services import SERVICE, SUPERVISORS

from common import procs                 # base puts widgets/ on sys.path
from common.env import WIDGET_ONLY

# In the environment of a command of the user's that a change of colours runs (run_command in own.py).
# Without it, one that itself runs `digitalis theme` would start itself without end.
WITHIN = "DIGITALIS_WITHIN_RELOAD"

TERMINAL = os.environ.get("DIGITALIS_TERMINAL", "ghostty")    # keep in step with $term in hyprland.conf


# ───────────────────────────────────────────────────────────── process helpers
def sh(*cmd: str, check: bool = False, capture: bool = False, timeout: float | None = 5, **kw):
    """Run a program and wait for it. Return None if it isn't installed or takes too long.

    `timeout` is in seconds. nvidia-smi, busctl and playerctl can hang.
    """
    try:
        return subprocess.run(cmd, check=check, text=True, errors="replace", timeout=timeout,
                              stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, **kw)
    except (OSError, subprocess.TimeoutExpired):
        return None


LOG_KEEP = 256 << 10                     # bytes of a log above which open_log cuts it
_children: list[subprocess.Popen] = []


def is_quiet(seconds: float = 2) -> bool | None:
    """Return whether Do not disturb is on, or None if mako doesn't answer in so many seconds. It is mako's mode "dnd"."""
    r = sh("makoctl", "mode", capture=True, timeout=seconds)
    return "dnd" in r.stdout.split() if r and r.returncode == 0 else None


def reap() -> None:
    """Collect the children that have exited.

    A program that stays has to call this, or each remains a zombie until the next spawn().
    """
    _children[:] = [c for c in _children if c.poll() is None]


def say(text: str) -> None:
    """Print a line with the time to stderr, which is the log. Do nothing if the disk is full."""
    try:
        print(f"{time.strftime('%H:%M:%S')} {text}", file=sys.stderr, flush=True)
    except OSError:
        pass


def open_log(log: Path):
    """Open a log to append to, and add a line with the time of this start.

    The end of the last run stays readable. A file over LOG_KEEP loses all but its last LOG_KEEP / 2
    bytes.
    """
    try:
        if log.stat().st_size > LOG_KEEP:
            with open(log, "rb") as f:
                f.seek(-LOG_KEEP // 2, os.SEEK_END)
                tail = f.read()
            write_atomic(log, tail.decode(errors="replace").split("\n", 1)[-1])
    except OSError:
        pass
    f = open(log, "a")
    f.write(f"── {time.strftime('%F %T')} started\n")
    f.flush()
    return f


def spawn(*cmd: str, env: dict | None = None, log: Path | None = None, pass_fds: tuple = ()) -> bool:
    """Start a detached process. Return False if it couldn't be started.

    It gets this environment without WIDGET_ONLY and WITHIN, plus `env`. Its stderr is appended to `log`, if
    that can be opened.
    """
    reap()
    try:
        err = open_log(log) if log else subprocess.DEVNULL
    except OSError:
        log, err = None, subprocess.DEVNULL
    try:
        base = {k: v for k, v in os.environ.items() if k not in (*WIDGET_ONLY, WITHIN)}
        _children.append(subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=err, start_new_session=True, pass_fds=pass_fds,
                                          env={**base, **(env or {})}))
        if log:
            err.close()
        return True
    except OSError:
        return False


def terminal(*cmd: str, cls: str = "", title: str = "", cwd: Path | None = None, opacity: float | None = None) -> bool:
    """Open a terminal window that runs a command: TERMINAL, or kitty if that isn't installed.

    Closing it asks nothing, because the window is there for that command only. Without `opacity`,
    the terminal's own applies.
    """
    term = TERMINAL if have(TERMINAL) else "kitty"
    flags = ["-o", "confirm_os_window_close=0"] if term == "kitty" else ["--confirm-close-surface=false"]
    flags += [f"--class={cls}"] if cls else []
    flags += [f"--title={title}"] if title else []
    flags += [f"--working-directory={cwd}"] if cwd else []
    if opacity is not None:
        flags += ["-o", f"background_opacity={opacity}"] if term == "kitty" else [f"--background-opacity={opacity}"]
    return spawn(term, *flags, "-e", *cmd)


def have(cmd: str) -> bool:
    import shutil      # late: 2 ms, and most commands never need it
    return shutil.which(cmd) is not None


# The inode of the computer's own PID namespace (PROC_PID_INIT_INO in linux/proc_ns.h).
HOST_PIDS = 0xEFFFFFFC


def elsewhere() -> bool:
    """Return whether this is a try in another home, beside the account's own desktop.

    HOME or XDG_RUNTIME_DIR isn't the account's then, but the processes to be found by name are.
    None of them may be signalled. A sandbox with processes of its own is a desktop of its own.
    """
    import pwd
    try:
        if os.stat("/proc/self/ns/pid").st_ino != HOST_PIDS:
            return False
        home = pwd.getpwuid(os.getuid()).pw_dir
    except (OSError, KeyError):
        return False
    run, real = os.environ.get("XDG_RUNTIME_DIR"), f"/run/user/{os.getuid()}"
    return os.path.realpath(HOME) != os.path.realpath(home) or bool(run) and os.path.isdir(real) and os.path.realpath(run) != real


def outside() -> bool:
    """Return whether this process isn't in a Hyprland session that runs, as over ssh or from cron.

    So it is in a tmux from before the last login too. This doesn't ask Hyprland, which would cost
    each key a turn of its main thread.
    """
    name = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not name or not os.environ.get("WAYLAND_DISPLAY"):
        return True
    try:
        with open(f"{os.environ.get('XDG_RUNTIME_DIR', '')}/hypr/{name}/hyprland.lock") as f:
            return not os.path.exists(f"/proc/{int(f.readline())}")
    except (OSError, ValueError):
        return True


def signal_proc(name: str, sig: int) -> None:
    if elsewhere():
        return
    sh("pkill", f"-{sig}", "-x", name)


def pids_of(name: str) -> list[int]:
    """Return the user's processes of that name in this session.

    A desktop under test in a sandbox has its own Waybar and Hyprland. Its processes don't count.
    """
    if elsewhere():
        return []
    return [p for p in pids_named(name)[name] if in_session(p)]


def in_session(pid: int) -> bool:
    """Return whether a process shares this one's PID namespace. A sandboxed desktop has its own."""
    try:
        return os.stat(f"/proc/{pid}/ns/pid").st_ino == os.stat("/proc/self/ns/pid").st_ino
    except OSError:                                  # exited, or unreadable and so not sandboxed
        return os.path.exists(f"/proc/{pid}")


def pids_named(*names: str) -> dict[str, list[int]]:
    """Return the user's process IDs for several names, from one pass over /proc (about 2 ms).

    Each pgrep or pkill takes 3 to 5 ms, and a mode switch signals six programs. Sandboxed processes
    are included, and in a try elsewhere() there are none.
    """
    found: dict[str, list[int]] = {n: [] for n in names}
    for p in () if elsewhere() else procs.mine():
        if (name := procs.name(p)) in found:
            found[name].append(p)
    return found


def signal_pids(pids: list[int], sig: int) -> None:
    """Signal other programs. SIGUSR1, SIGUSR2 and SIGHUP go only to those that are ready for them.

    They end a process that doesn't catch, ignore or block them. A program sets its handler up to
    0.5 s after it starts, and reads its colours by itself then.
    """
    for pid in pids:
        if sig in (signal.SIGUSR1, signal.SIGUSR2, signal.SIGHUP) and not catches(pid, sig, blocked=True):
            continue
        try:
            os.kill(pid, sig)
        except OSError:
            pass


def signal_user_cava(pids: list[int] | None = None) -> None:
    """Have the user's cava read its colours again.

    The widgets' own cava, which has its config in RUN, is skipped. The signal restarts cava's
    analysis: every bar shows full for half a second and needs another second to settle.
    """
    for pid in pids_of("cava") if pids is None else pids:
        try:
            if any(a.startswith(str(RUN)) for a in procs.argv(pid)):
                continue
            os.kill(pid, signal.SIGUSR2)
        except OSError:
            pass


def notify(title: str, body: str = "", icon: str = "", urgency: str = "normal",
           tag: str = "digitalis", subject: str = "", stays: bool = False) -> str:
    """Show a notification. templates/mako knows these cards by their desktop-entry hint.

    With a body it asks for the time to read it, which counts unless the user has set a time.

    Args:
        subject: The heading, such as "Battery". The title needn't repeat it.
        tag: A new card replaces the last one with the same tag, if that had the same subject.
        stays: Until it's clicked.
    Return its number, or "" without one.
    """
    args = ["notify-send", "-p", "-a", subject or "Digitalis", "-u", urgency, "-h", "string:desktop-entry:digitalis",
            "-h", f"string:x-canonical-private-synchronous:{tag}"]
    if icon:
        args += ["-i", icon]
    if stays or body and urgency != "critical":
        from common import cards                 # late: few commands say anything
        args += ["-t", str(cards.STAYS if stays else cards.reading_time(title + body))]
    done = sh(*args, "--", title, body, capture=True)      # a title that begins with "-" is no option
    return done.stdout.strip() if done else ""


def is_ours(name: str, pid: int) -> bool:
    """Return whether `pid` runs the service `name`. Check it before you send a signal.

    A PID file can outlive its process, and the kernel gives the number to another one.
    """
    try:
        return runs(name, procs.argv(pid), os.readlink(f"/proc/{pid}/cwd"))
    except OSError:
        return False


def runs(name: str, argv: list[str], cwd: str = "/") -> bool:
    """Return whether this command line runs that service: Python, with its script and arguments.

    The script may be in any copy of the repository. Its name elsewhere among the arguments doesn't
    count: an editor may have the file open. A name that isn't in services.py runs nothing.
    """
    service = SERVICE.get(name)
    if not service or not service.script or not argv or not Path(argv[0]).name.startswith("python"):
        return False
    i = next((i for i, a in enumerate(argv) if i and not a.startswith("-")), 0)
    script, words = Path(cwd, argv[i]), [a for a in service.args if not a.startswith("-")]
    # `digitalis` is also run through a link, in ~/.local/bin.
    known = script.name == "digitalis" if name in SUPERVISORS else script.parts[-3:] == tuple(service.script.split("/"))
    return i > 0 and known and argv[i + 1:i + 1 + len(words)] == words


def copies(*names: str) -> dict[str, list[int]]:
    """Return the processes of this session that run each service and hold its lock, oldest first.

    One look at every process takes about 5 ms, so use running_pid() where a PID file will do. More
    than one is a fault: all but the last hold a lock file that was replaced. A render by the same
    script, a test with a runtime folder of its own and a sandboxed desktop don't have this lock.
    """
    from common.runfiles import holds            # late: most commands never need it
    seen: dict[str, list[tuple[bool, int, int, int]]] = {n: [] for n in names}
    scripts = {os.path.basename(SERVICE[n].script) for n in names}
    for p in procs.mine():
        argv = procs.argv(p)
        if p == os.getpid() or scripts.isdisjoint(map(os.path.basename, argv[1:])):
            continue
        try:
            cwd = os.readlink(f"/proc/{p}/cwd")
            for name in names:
                if runs(name, argv, cwd) and (how := holds(p, RUN / f"{name}.lock")) and in_session(p):
                    stat = procs.stat(p)
                    seen[name].append((how == "held", int(stat[procs.BORN]), p, int(stat[procs.PARENT])))
        except (OSError, IndexError, ValueError):
            continue
    # A program that is just starting another one is there twice until the new one has its own name.
    return {name: [pid for _held, _since, pid, parent in sorted(them) if parent not in {t[2] for t in them}] for name, them in seen.items()}


def all_of(name: str) -> list[int]:
    """Return every process of a service: copies(), and the one that the PID file names."""
    return list(dict.fromkeys([*copies(name)[name], *filter(None, [running_pid(name)])]))


def found_again(name: str) -> int | None:
    """Return the program that holds NAME.lock, and write its PID file, which was lost or wrong.

    Return None if the lock is free, or if a child of a dead one has it. Return None too if it is
    younger than START_S, because that one is about to write the file itself. A command that is no
    service, such as `digitalis sleep`, isn't looked for.
    """
    if name not in SERVICE or (lock_age(name) or 0) < START_S:
        return None
    from common.runfiles import holds, pid_files, put_pid
    pid = next((p for p in copies(name)[name] if holds(p, RUN / f"{name}.lock") == "held"), None)
    if pid:
        with contextlib.suppress(OSError), pid_files() as run:
            if not running_pid(name):
                put_pid(run, name, pid)
    return pid


def script_pids(name: str, arg: str) -> list[int]:
    """Return the processes that run widgets/*/NAME.py with this argument.

    For a program without a PID file of its own. The lock screen's names its supervisor.
    """
    def runs_it(argv: list[str]) -> bool:
        return len(argv) > 1 and Path(argv[0]).name.startswith("python") and Path(argv[1]).name == f"{name}.py" and arg in argv
    return [p for p in (() if elsewhere() else procs.mine()) if p != os.getpid() and runs_it(procs.argv(p)) and in_session(p)]


def running_pid(name: str) -> int | None:
    try:
        pid = int((RUN / f"{name}.pid").read_text())
    except (OSError, ValueError):
        return None
    return pid if pid > 1 and is_ours(name, pid) else None


def catches(pid: int, sig: int, blocked: bool = False) -> bool:
    """Return whether a process handles or ignores a signal.

    SIGUSR1 and SIGUSR2 end one that does neither. That can be a widget that is still starting, or
    an old copy from before it knew the signal. blocked: Also count a blocked signal. kitty reads
    its signals from a file descriptor and blocks them.
    """
    sets = ("SigCgt:", "SigIgn:", *(("SigBlk:",) if blocked else ()))
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith(sets) and int(line.split()[1], 16) >> (sig - 1) & 1:
                return True
    except (OSError, ValueError, IndexError):
        pass
    return False


def tell(name: str, sig: int) -> bool:
    """Signal a service. Return False if it isn't running, or not ready for SIGUSR1 or SIGUSR2."""
    pid = running_pid(name)
    if pid and sig in (signal.SIGUSR1, signal.SIGUSR2) and not catches(pid, sig):
        return False
    try:
        if pid:
            os.kill(pid, sig)
    except OSError:
        return False
    return bool(pid)


def send_word(name: str, words: str) -> bool:
    """Send a message to a widget's socket. Return False if nothing listens there.

    widgets/common/protocol.py lists the messages.
    """
    import socket                                # late: 1 ms, and most commands never need it
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            s.connect(str(RUN / f"{name}.sock"))
            s.sendall(words.encode())
        return True
    except OSError:
        return False


def osd_say(line: str) -> bool:
    return fifo_say("osd.fifo", line)


def fifo_say(name: str, line: str) -> bool:
    """Send a line to the FIFO of the volume card or the menus. Return False at once if nothing reads it.

    widgets/common/protocol.py lists the lines.
    """
    try:
        fd = os.open(RUN / name, os.O_WRONLY | os.O_NONBLOCK)      # ENXIO without a reader
    except OSError:
        return False
    try:
        os.write(fd, line.encode() + b"\n")
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def ping(name: str) -> bytes:
    """Return what to send to RUN/NAME for a sign of life (widgets/common/protocol.py)."""
    return {"menu.sock": b'{"op": "ping"}\n', "wall.sock": b'{"status": true}\n'}.get(name, b"ping")


def once_started(name: str, tell_it, wait: float = 3.0) -> bool:
    """Return what tell_it() returns, and repeat it while that program is still starting.

    That takes `wait` seconds at most. Otherwise a key pressed then would be lost: nothing listens
    yet, and a second start does nothing.
    """
    end = time.monotonic() + wait
    while not (told := tell_it()) and starting(name) and time.monotonic() < end:
        time.sleep(0.03)
    return told


def gone(pid: int) -> bool:
    """Return whether every thread of a process has ended.

    A process is a zombie as soon as its first thread ends. Until the others end too, a few ms
    later, it still holds its files and with them its single-instance lock.
    """
    f = procs.stat(pid)
    return not f or f[procs.STATE] == "Z" and int(f[procs.THREADS]) <= 1


def stop_proc(pid: int, timeout: float = 3.0, kill: bool = True) -> bool:
    """Send SIGTERM and wait until the process has ended. Return False if it still runs at the end.

    After `timeout` seconds it gets SIGKILL and one second more, unless `kill` is False.
    """
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return True
    for sig in ((signal.SIGKILL,) if kill else ()) + (None,):
        end = time.monotonic() + timeout
        while not gone(pid):
            if time.monotonic() >= end:
                break
            time.sleep(0.02)
        else:
            return True
        if sig is None:
            return False
        try:
            os.kill(pid, sig)
        except OSError:
            return True
        timeout = 1.0
    return gone(pid)


def stop_all(name: str, timeout: float = 3.0) -> bool:
    """End a service, with any copy that has lost its PID file. Return whether there was one."""
    pids = all_of(name)
    for pid in pids:
        stop_proc(pid, timeout)
    return bool(pids)


# Seconds to wait for the lock of a process that is just ending.
LOCK_FREE_S = 1.0
# Seconds in which a program that was started has written its PID file.
START_S = 10.0


def start_daemon(name: str, *cmd: str, env: dict | None = None, log: Path | None = None) -> bool:
    """Start a program that stays, unless it runs or is starting. Return whether it was started.

    The new process inherits an exclusive lock on RUN/NAME.lock and holds it until it ends, so two
    calls at once can't start two. Calls take turns on RUN/NAME.start, which isn't inherited: a call
    must never find the lock taken before the one that took it has set its time.

    One that runs without its PID file gets it back. Older copies, which hold a lock file that is
    gone, are ended.
    docs/develop/architecture.md#one-of-each
    """
    stopped_mark(name, False)
    if running_pid(name):
        return False
    RUN.mkdir(parents=True, exist_ok=True)
    with open(RUN / f"{name}.start", "w") as turn:
        fcntl.flock(turn, fcntl.LOCK_EX)
        fd = os.open(RUN / f"{name}.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            end = time.monotonic() + LOCK_FREE_S
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if running_pid(name):
                        return False
                    if time.monotonic() < end:       # its last holder may be about to end
                        time.sleep(0.02)
                        continue
                # Another call started it a moment ago and it has no PID file yet, or it has lost
                # that, or a child has outlived a dead one. Only the last lets this start go on.
                if age_of(fd) < START_S or found_again(name):
                    return False
                # Give the new process a file of its own to lock. Without a lock, a start before it
                # has written its PID file would make a second one.
                os.close(fd)
                (RUN / f"{name}.lock").unlink(missing_ok=True)
                fd = os.open(RUN / f"{name}.lock", os.O_RDWR | os.O_CREAT, 0o600)
                fcntl.flock(fd, fcntl.LOCK_EX)
                break
            for pid in copies(name)[name]:
                stop_proc(pid, SERVICE[name].stop_wait)
            os.utime(fd)                             # the start time, for the check above
            return spawn(*cmd, env=env, log=log, pass_fds=(fd,))
        finally:
            os.close(fd)


_held = []                                           # locks of single_instance, open until this process ends


def single_instance(name: str, wait: float = 0.0) -> bool:
    """Claim a supervisor's lock and write its PID file. Return False if another process has it.

    It waits up to `wait` seconds for a holder that is about to end. One that stays gets its PID file
    back if that was lost. The PID file is removed at a normal exit.
    """
    RUN.mkdir(parents=True, exist_ok=True)
    f = open(RUN / f"{name}.lock", "a")
    end = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.monotonic() >= end:
                f.close()
                if not running_pid(name):
                    found_again(name)
                return False
            time.sleep(0.05)
    _held.append(f)
    pf, me = RUN / f"{name}.pid", str(os.getpid())
    write_atomic(pf, me)

    def forget() -> None:
        try:
            if pf.read_text().strip() == me:
                pf.unlink()
        except OSError:
            pass
    atexit.register(forget)
    return True


def age_of(fd: int) -> float:
    """Return the seconds since a lock was taken: for ever if the clock has been set back since."""
    age = time.time() - os.fstat(fd).st_mtime
    return age if age >= 0 else math.inf


def lock_age(name: str) -> float | None:
    """Return the seconds since start_daemon took NAME.lock, or None if nobody holds it."""
    try:
        fd = os.open(RUN / f"{name}.lock", os.O_RDWR)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return None                                      # start_daemon hands the lock to what it starts
    except OSError:
        return age_of(fd)
    finally:
        os.close(fd)


def starting(name: str) -> bool:
    """Return whether start_daemon started it in the last START_S seconds and it still runs.

    It may not have a PID file yet. An older holder of the lock has lost it, or is a stray child.
    """
    age = lock_age(name)
    return age is not None and age < START_S


def starting_pid(name: str, wait: float = 2.0) -> int | None:
    """Wait up to `wait` seconds for the PID of a program that is starting.

    Return None if it has none by then, or at once if the program isn't starting.
    """
    if not starting(name):
        return None
    end = time.monotonic() + wait
    while time.monotonic() < end:
        pid = running_pid(name)
        if pid:
            return pid
        time.sleep(0.02)
    return None


def stopped_mark(name: str, stopped: bool) -> None:
    """Create or remove RUN/NAME.off, which says that a program was stopped on purpose.

    The session's watch doesn't start it again then. start_daemon removes the mark.
    """
    try:
        if stopped:
            RUN.mkdir(parents=True, exist_ok=True)
            (RUN / f"{name}.off").touch()
        else:
            (RUN / f"{name}.off").unlink(missing_ok=True)
    except OSError:
        pass
