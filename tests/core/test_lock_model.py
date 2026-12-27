"""`digitalis lock` against lock screens that fail in all ways and in every order.

lock_round and lock_run in lib/digitalis/lock.py start several in a row (the desktop's, the same
with --plain, hyprlock, and again), while Hyprland answers or is silent. Time is made up. In each of
them:

  - it ends only with the session open: a password was given, or nothing was ever locked;
  - once lock screens work again, the user gets in within a few minutes;
  - a lock screen that works is never ended, if that can be seen, and otherwise not before there was
    time for a password;
  - hyprlock comes only after both of the desktop's own have failed;
  - the desktop isn't shown while one replaces another (Hyprland shows it by default), and the next
    lock is an ordinary one again.

Sleep isn't part of it, because `digitalis lock` does the same whether the machine sleeps or not.
The lock screen waits by itself: tests/surfaces/test_lock_model.py.

Run as `python3 tests/core/test_lock_model.py [HOW MANY IN A ROW]`.
"""
from __future__ import annotations

import contextlib
import itertools
import os
import subprocess
import sys
import types

from _sandbox import digitalis, run, sandbox

sandbox()
digitalis()
lock = sys.modules["digitalis.lock"]
ROW = int(sys.argv[1]) if len(sys.argv) > 1 else 3
NEVER = float("inf")

# What it does: when it says that it is ready, when it locks, when it ends (s from its start), and
# its exit status. One that works gets its password at 5 s. "slow" is a user who takes more time.
OURS = {"works": (0.5, 0.5, 5, 0), "not started": (NEVER, NEVER, 0.2, 2), "hangs": (NEVER, NEVER, NEVER, None),
        "dies once it has locked": (NEVER, 0.5, 0.5, -11), "dies later": (0.5, 0.5, 4, 1),
        "hangs once it has locked": (NEVER, 0.5, NEVER, None), "hangs later": (0.5, 0.5, NEVER, None),
        "is refused for nothing": (NEVER, NEVER, 0.1, 3), "another's is there": (NEVER, NEVER, 0.5, 3)}
HYPRLOCK = {"works": (None, 0.3, 5, 0), "slow": (None, 0.3, 70, 0), "not started": (None, NEVER, 0.1, 1),
            "hangs": (None, NEVER, NEVER, None), "dies once it has locked": (None, 0.3, 0.5, -6)}


class World:
    def __init__(self, row, silent):
        self.now, self.row, self.silent, self.ran = 0.0, list(row), list(silent), []
        self.holder, self.opened, self.other = None, False, None
        self.until, self.p, self.wrong, self.said = 0.0, None, [], []
        self.shows = True                            # Hyprland shows the desktop until a new lock has drawn

    def locked(self) -> bool:
        self.catch_up()
        return self.holder is not None

    def catch_up(self) -> None:
        """What the lock screen that runs, and somebody else's, have done by now."""
        if self.other is not None and self.now >= self.other:
            self.other = self.holder = None
        p = self.p
        if p and p.returncode is None:
            if self.now >= p.locks and not p.has_locked:
                self.holder, p.has_locked, self.opened = p, True, False
            if self.now >= p.ends:
                p.returncode = p.rc
                if p.rc == 0:                         # its password
                    self.holder, self.opened = None, True

    @property
    def quiet(self) -> bool:
        """Hyprland doesn't answer: for a minute and a half from a lock screen's start."""
        return self.now < self.until

    def session_locked(self):
        self.now += 0.01
        return None if self.quiet else self.locked()

    def sleep(self, s):
        self.now += s
        self.catch_up()

    def ipc(self, command):
        if self.quiet:
            raise TimeoutError
        if command.startswith("keyword misc:lockdead_screen_delay"):
            self.shows = not command.endswith(" 0")
        return ""

    def Popen(self, cmd, **_k):
        ours = cmd[0] != "hyprlock"
        if self.locked() and self.shows and not self.quiet:
            self.wrong.append("shows the desktop as it takes over")
        what = self.row.pop(0) if self.row else "works"
        self.ran.append(cmd[0])
        self.until = self.now + 90 if self.silent and self.silent.pop(0) else 0.0
        kinds = OURS if ours else HYPRLOCK
        ready, locks, ends, rc = kinds.get(what, kinds["not started"])
        if what == "another's is there":
            if ours and self.holder is None:
                self.holder = self.other = self.now + 20
            elif not ours or self.other is None:     # there is none, or it died: ours takes over
                ready, locks, ends, rc = kinds["works"]
        elif self.other is not None:                  # nor does any other get it
            ready, locks, ends, rc = kinds["not started"] if not ours else OURS["another's is there"]
        self.p = p = Lockscreen(self, ours, what, ready, locks, ends, rc)
        return p

    def select(self, _r, _w, _x, timeout):
        p, end = self.p, self.now + timeout
        # a beat each second once it is ready; "hangs later" has two
        beat = p.ready if not p.beats else p.beats + 1 if p.what != "hangs later" or p.beats < p.ready + 2 else NEVER
        self.now = min(max(self.now, min(beat, p.ends)), end)
        self.catch_up()
        if p.returncode is None and beat <= self.now:
            p.beats, self.read = self.now, b"1"
        elif p.returncode is not None:
            self.read = b""
        else:
            return [[], [], []]
        return [_r, [], []]

    def open(self, fd, *_a, **_k):
        os.close(fd)
        return contextlib.nullcontext(types.SimpleNamespace(read=lambda _n: self.read))


class Lockscreen:
    def __init__(self, world, ours, what, ready, locks, ends, rc):
        self.w, self.ours, self.what, self.rc, self.t0 = world, ours, what, rc, world.now
        self.ready, self.locks, self.ends = (world.now + (NEVER if t is None else t) for t in (ready, locks, ends))
        self.returncode, self.has_locked, self.beats, self.pid = None, False, 0, 0
        self.fresh = world.holder is None and not world.quiet      # that it has locked can be told, then

    def poll(self):
        self.w.catch_up()
        return self.returncode

    def wait(self, timeout=NEVER):
        if self.ends == NEVER and timeout == NEVER and self.returncode is None:
            self.w.wrong.append(f"waits for ever for one that {self.what}")
            raise EOFError
        if self.returncode is None:
            self.w.now = min(max(self.w.now, self.ends), self.w.now + timeout)
            self.w.catch_up()
        if self.returncode is None:
            raise subprocess.TimeoutExpired("", timeout)
        return self.returncode

    def kill(self):
        if self.returncode is None:
            if self.what in ("works", "slow") and self.has_locked and (self.ours or self.fresh or self.w.now - self.t0 < 60):
                self.w.wrong.append(f"ended a working {'lock screen of ours' if self.ours else 'hyprlock'}")
            self.returncode = -9


def world(row, silent) -> World:
    w = World(row, silent)
    names = {
        "subprocess": types.SimpleNamespace(Popen=w.Popen, DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired),
        "time": types.SimpleNamespace(monotonic=lambda: w.now, sleep=w.sleep, strftime=lambda _f: ""),
        "select": types.SimpleNamespace(select=w.select), "session_locked": w.session_locked,
        "open": w.open, "end_recording": lambda: None, "single_instance": lambda _n: True, "lock_log": lambda: None,
        "lock_screens": lambda _say: [(["ours"], {}), (["plain"], {}), (["hyprlock"], {})],
        "outside": lambda: False, "in_hyprland": lambda: True, "hypr_alive": lambda: True, "sh": lambda *_a, **_k: None, "hypr_ipc": w.ipc,
        "notify": lambda *_a, **_k: w.said.append(1)}
    real = {k: getattr(lock, k) for k in names if k != "open"}
    vars(lock).update(names)
    try:
        lock.cmd_lock([])
    except (EOFError, lock.Fail):
        pass
    finally:
        vars(lock).update(real)
        del lock.open
    return w


def test_every_order() -> None:
    n, kinds = 0, list(dict.fromkeys([*OURS, *HYPRLOCK]))
    for row in itertools.product(kinds, repeat=ROW):
        for silent in itertools.product((False, True), repeat=ROW):
            w = world(row, silent)
            n += 1
            here = f"{row}, Hyprland silent: {silent}"
            assert not w.wrong, f"{w.wrong[0]}: {here}"
            assert not w.locked(), f"ended with the session locked: {here}"
            assert w.shows or w.quiet, f"the next lock starts with Hyprland's picture: {here}"
            assert w.opened or w.said or "another's is there" in row, f"neither locked nor said so: {here}"
            assert w.now < 125 * (ROW + 1) + 40, f"{w.now:.0f} s: {here}"
            assert all(c == ("ours", "plain", "hyprlock")[i % 3] for i, c in enumerate(w.ran)) or "another's is there" in row, here
    print(f"  {n} orders")


run(dict(globals()))
