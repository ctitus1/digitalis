"""`digitalis` from outside the desktop, cut or killed as it starts: neither end is left waiting for the other."""
from __future__ import annotations

import contextlib
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

from _sandbox import digitalis, run, sandbox

root = sandbox()
digitalis()
os.environ["PATH"] += ":/usr/bin:/bin"            # sh and cat, the real ones
from digitalis import relay  # noqa: E402

real = {k: getattr(relay, k) for k in ("hypr_ipc", "passed_on", "hypr_alive", "START_S") if hasattr(relay, k)}
LATE = "import os, sys, time; time.sleep(30); os.execvp('sh', ['sh', '-c', 'exec cat >\"$0\"', sys.argv[1]])"


@contextlib.contextmanager
def desktop(**names):
    """The desktop's end is a shell started here. Yields the list that it comes in."""
    shells: list[subprocess.Popen] = []

    def start(command: str, **_k) -> str:
        shells.append(subprocess.Popen(shlex.split(command.removeprefix("dispatch exec ")), start_new_session=True))
        return "ok"
    for k, v in {"hypr_ipc": start, "hypr_alive": lambda: True, **names}.items():
        setattr(relay, k, v)
    try:
        yield shells
    finally:
        for k, v in real.items():
            setattr(relay, k, v)
        for p in shells:
            p.kill()
            p.wait()


def test_cut_before_the_input_is_there() -> None:
    """The shell waits in open() for whoever writes the input, and that one is killed first."""
    started = subprocess.Popen

    def cut(*_a) -> int:
        time.sleep(0.5)                          # the shell is at the input by now
        raise SystemExit(129)

    def slow(argv, **k):                         # the feeder isn't there yet
        return started([sys.executable, "-c", LATE, argv[-1]] if "-c" in argv else argv, **k)
    with desktop(passed_on=cut) as shells:
        relay.subprocess.Popen, was = slow, relay.subprocess.Popen
        try:
            relay.run(["theme", "live"])
        except SystemExit:
            pass
        finally:
            relay.subprocess.Popen = was
        shells[0].wait(5)
    assert not list(Path(os.environ["XDG_RUNTIME_DIR"]).glob("digitalis-*"))


def test_killed_before_its_first_word() -> None:
    """The shell never opens the pipe, so nothing there ever ends."""
    def stop(*_a) -> None:
        raise AssertionError("it still waits")
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(5)
    try:
        with desktop(hypr_ipc=lambda *_a, **_k: "ok", START_S=0.5):
            relay.run(["status"])
    except relay.Fail as e:
        assert "didn't start" in str(e), e
    finally:
        signal.alarm(0)


run(dict(globals()))
