"""Commands from outside the desktop: over ssh, from cron, a timer or a text console.

They lack what the session's programs have, such as the display and Hyprland's name. A command that
ran there would write the files, leave the screen as it is, and start programs that die at once. So
the running desktop does it, and what it says and its exit status come back.
"""
from __future__ import annotations

import contextlib
import os
import select
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

from .base import SELF, Fail
from .hypr import find_desktop, hypr_alive, hypr_ipc
from .proc import elsewhere

# They need no desktop, find it themselves (lock and sleep), or talk to whoever sits at this terminal.
STAY = ("help", "version", "docs", "update", "bootseq", "lock", "sleep")
# These show something or start a part of the desktop, and nothing else: without one, there's nothing to do.
NEED = ("launcher", "menu", "power", "clip", "emoji", "llm", "hud", "peek", "win", "keys", "overview", "snap", "equalize", "quick", "shot",
        "osd", "thaw", "menus", "auth", "modal", "close", "session", "bar")
READ_INPUT = (["theme", "live"], ["display", "apply"])
LOOK_S = 1.0            # between two looks whether the desktop still runs
START_S = 20.0          # for the first word, once Hyprland has started it


def relayed(argv: list[str]) -> int | None:
    """Have the desktop run a command, and return its exit status. None: it is to run here after all.

    Raise Fail if it needs a desktop and none runs.
    """
    if argv[0] in STAY or elsewhere():
        return None
    if not find_desktop():
        if argv[0] in NEED:
            raise Fail(f"No Digitalis desktop of yours is running, and {argv[0]} needs one.\n  Log in to it first.")
        return None
    return run(argv)


def run(argv: list[str]) -> int:
    """Have Hyprland start the command, and pass on what it prints until it ends.

    If this ends first, by Ctrl+C or because the connection is cut, so does the command.
    """
    import shutil                   # late, both: a command that stays here never needs them
    import tempfile
    folder = Path(tempfile.mkdtemp(prefix="digitalis-", dir=os.environ["XDG_RUNTIME_DIR"]))
    reads = argv[:2] in READ_INPUT
    feeder = None
    pipes: dict[int, int] = {}                  # read here -> where it goes, 0 for `end`
    end = bytearray()                           # two lines: the shell's process ID, the exit status
    done = False
    for sig in (signal.SIGHUP, signal.SIGTERM):
        if signal.getsignal(sig) == signal.SIG_DFL:         # not under nohup
            signal.signal(sig, lambda n, _frame: sys.exit(128 + n))
    try:
        for name, to in (("out", 1), ("err", 2), ("end", 0)):
            os.mkfifo(folder / name)
            pipes[os.open(folder / name, os.O_RDONLY | os.O_NONBLOCK)] = to
        if reads:
            os.mkfifo(folder / "in")
            feeder = subprocess.Popen(["sh", "-c", 'exec cat >"$0"', str(folder / "in")])
        (folder / "run").write_text(
            f"cd {shlex.quote(os.getcwd())} 2>/dev/null\nexport DIGITALIS_RELAYED=1\nat={shlex.quote(str(folder))}\n"
            'exec 3>"$at/end"\necho $$ >&3\n'       # held open: it closes if this shell is killed
            f"{shlex.join([sys.executable, SELF, *argv])} <{'\"$at/in\"' if reads else '/dev/null'} >\"$at/out\" 2>\"$at/err\" 3>&-\n"
            'echo $? >&3\n')
        try:
            hypr_ipc(f"dispatch exec {shlex.join(['sh', str(folder / 'run')])}", timeout=10)
        except OSError:
            raise Fail("The desktop doesn't answer, so nothing was done.") from None
        status = passed_on(pipes, end)
        done = True
        return status
    finally:
        # One that reads ends with its input, and first puts back what nobody kept (display apply).
        if not done and end and not reads:
            # Hyprland gives each program a group of its own.
            with contextlib.suppress(OSError, ValueError):
                os.killpg(int(end.split()[0]), signal.SIGINT)
        if feeder:
            feeder.kill()
            feeder.wait()
        # A shell that was only starting would wait forever in open(), for another end that never
        # comes. So give it one while the pipes go. What it opens later isn't there, and it ends.
        with contextlib.suppress(OSError):
            pipes[os.open(folder / "in", os.O_RDWR)] = 0
        shutil.rmtree(folder, ignore_errors=True)
        for fd in pipes:
            os.close(fd)


def passed_on(pipes: dict[int, int], end: bytearray) -> int:
    """Copy the output as it comes, what the shell says to `end`, and return the exit status, which comes last."""
    wait, began = select.poll(), time.monotonic()
    for fd in pipes:
        wait.register(fd, select.POLLIN)
    while end.count(b"\n") < 2:
        ready = wait.poll(LOOK_S * 1000)
        if not ready and not hypr_alive():
            raise Fail("The desktop ended before the command did.")
        if not end and not ready and time.monotonic() - began > START_S:       # killed before it opened a pipe
            raise Fail("The command didn't start in the desktop.")
        for fd, _event in ready:
            if part := os.read(fd, 65536):
                end += part if not pipes[fd] else b""
                write(pipes[fd], part)
            elif pipes[fd]:
                wait.unregister(fd)             # its writer has ended
            else:
                raise Fail("The command was ended before it was done.")
    for fd, to in pipes.items():                # what was printed last
        try:
            while part := os.read(fd, 65536):
                write(to, part)
        except BlockingIOError:                 # something that it left running has the pipe open
            pass
    return int(end.split()[1])


def write(to: int, part: bytes) -> None:
    while to and part:
        part = part[os.write(to, part):]
