# long, covers: lib/digitalis/guard.py
"""lib/digitalis/guard.py releases logind's delay only once the session is locked.

logind's signals come through a real pipe from this test's own `gdbus`. The delay lock is this
test's own `systemd-inhibit`, which logind takes or refuses.
"""
from __future__ import annotations

import contextlib
import os
import threading
import time

from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()

BIN, SIGNALS, ASKED, REFUSED = (root / n for n in ("bin", "signals", "asked", "refused"))
BIN.mkdir(exist_ok=True)
os.environ["PATH"] = f"{BIN}:{os.environ['PATH']}"
for name, text in {"gdbus": f"echo 'Monitoring signals'\nexec /usr/bin/tail -n +1 -f {SIGNALS}\n",
                   "systemd-inhibit": f"echo x >> {ASKED}\n[ -e {REFUSED} ] && exit 1\nexec /bin/sleep 600\n"}.items():
    (BIN / name).write_text("#!/bin/sh\n" + text)
    (BIN / name).chmod(0o755)
dg.RUN.mkdir(parents=True, exist_ok=True)


def until(what, seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < end:
        time.sleep(0.01)
    return bool(got)


class World:
    """A guard at work, and what it sees."""

    def __init__(self) -> None:
        self.supervisor = None                       # `digitalis lock` is there
        self.locked, self.preparing, self.period, self.started, self.over = False, False, 0.0, [], False
        SIGNALS.write_text("")
        ASKED.write_text("")
        REFUSED.unlink(missing_ok=True)
        self.guard = dg.Guard([])

    def say(self, on: bool) -> None:
        self.preparing = on
        with open(SIGNALS, "a") as f:
            f.write(f"/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep ({str(on).lower()},)\n")

    def has(self) -> bool:
        return self.guard.has_lock()

    def work(self) -> None:
        while not self.over:
            self.guard.look()


@contextlib.contextmanager
def world(**attrs):
    w = World()
    vars(w).update(attrs)
    names = {"session_locked": lambda: w.locked, "preparing_for_sleep": lambda: w.preparing,
             "spawn": lambda *cmd, **_k: w.started.append(cmd[2:]) or True, "GUARD_AGAIN_S": 0.2,
             "running_pid": lambda _n: w.supervisor}
    real = {k: getattr(dg, k) for k in names}
    slept, dg.sleeping.slept = dg.sleeping.slept, lambda: w.period
    for k, v in names.items():
        setattr(dg, k, v)
    w.guard.pause = dg.GUARD_AGAIN_S
    t = threading.Thread(target=w.work, daemon=True)
    t.start()
    try:
        yield w
    finally:
        w.over = True
        w.say(False)
        t.join(10)
        assert not t.is_alive()
        w.guard.let_go()
        if w.guard.mon:
            w.guard.mon.kill()
            w.guard.mon.wait()
        dg.sleeping.slept = slept
        for k, v in real.items():
            setattr(dg, k, v)


def test_locks_before_it_lets_the_machine_go() -> None:
    with world() as w:
        assert until(w.has)
        time.sleep(0.4)
        for n in range(1, 4):                        # one sleep after another
            w.say(True)
            assert until(lambda n=n: len(w.started) == n) and w.started[-1] == ("lock",)
            w.supervisor = 1
            time.sleep(0.5)
            assert w.has() and len(w.started) == n, "let go, or asked twice, with the session open"
            w.locked = True
            assert until(lambda: not w.has())
            assert dg.sleeping.holders() and not dg.sleeping.hold(), "a password could open it now"
            w.preparing = False
            w.period += 60
            t0 = time.monotonic()
            w.say(False)
            assert until(w.has) and time.monotonic() - t0 < 0.15, f"{time.monotonic() - t0:.2f} s: not at once: the next sleep would find it without"
            assert until(lambda: not dg.sleeping.holders())
            w.locked, w.supervisor = False, None


def test_asks_again_when_that_came_to_nothing() -> None:
    """`digitalis lock` ended, and nothing is locked.

    Nor is an answer that doesn't come waited for for ever.
    """
    for state in (False, None):
        with world(locked=state) as w:
            assert until(w.has)
            w.say(True)
            assert until(lambda: len(w.started) == 3) and w.has()
            w.locked = True
            assert until(lambda: not w.has())


def test_locked_already_and_called_off() -> None:
    with world(locked=True) as w:
        assert until(w.has)
        w.say(True)
        assert until(lambda: not w.has()) and not w.started
        w.say(False)                                 # it didn't sleep after all: the clocks say nothing
        assert until(w.has) and until(lambda: not dg.sleeping.holders())


def test_one_that_hangs_gives_the_password_its_way() -> None:
    """The guard is stuck in a call with the lock that a password needs.

    The watch's loop takes that back once the sleep has been over for a while, not before, and when
    the guard is there again it has nothing left of it.
    """
    real, dg.GUARD_HUNG_S = dg.GUARD_HUNG_S, 0.4
    try:
        for where in ("asking Hyprland", "letting go"):
            for slept in (True, False):              # or the sleep was called off
                stuck, woken, gone = threading.Event(), [], []
                with world(locked=True) as w:
                    ask, let_go = dg.session_locked, w.guard.let_go
                    w.guard.wake = lambda woken=woken: woken.append(1)
                    assert until(w.has)

                    def hang(then, stuck=stuck, w=w):
                        def call():
                            if w.guard.hold:
                                stuck.wait(20)
                            return then()
                        return call
                    if where == "letting go":
                        w.guard.let_go = hang(let_go)
                    else:
                        dg.session_locked = hang(ask)
                        w.guard.let_go = lambda gone=gone, let_go=let_go: gone.append(1) or let_go()
                    try:
                        w.say(True)
                        assert until(dg.sleeping.holders) and until(lambda woken=woken: woken == [1])
                        end = time.monotonic() + 0.8
                        while time.monotonic() < end:
                            w.guard.free()
                            time.sleep(0.05)
                        assert not dg.sleeping.hold(), "opened on the way to sleep"
                        w.period += 60 * slept
                        w.preparing = False
                        t0 = time.monotonic()
                        assert until(lambda w=w: w.guard.free() or not dg.sleeping.holders(), 3) and time.monotonic() - t0 > 0.35
                        with dg.sleeping.hold() as opening:
                            assert opening
                            stuck.set()
                            assert until(lambda w=w: w.guard.hold is None) and not gone, "let go of the next sleep"
                        n = len(woken)
                        w.say(False)
                        assert until(w.has) and len(woken) == n and not dg.sleeping.holders(), (where, slept)
                        w.say(True)                  # the next sleep is seen off as ever
                        assert until(lambda w=w: not w.has()) and dg.sleeping.holders()
                        w.period += 60
                        w.say(False)
                        assert until(w.has)
                    finally:
                        stuck.set()
    finally:
        dg.GUARD_HUNG_S = real


def test_a_password_that_is_just_opening_it() -> None:
    """Hyprland still says locked, but not for long: that is no word to sleep on."""
    with world(locked=True) as w:
        assert until(w.has)
        opening = dg.sleeping.hold()
        w.say(True)
        time.sleep(0.3)
        assert w.has() and not w.started
        w.locked = False
        opening.close()
        assert until(lambda: w.started[:1] == [("lock",)]) and w.has()
        w.locked = True
        assert until(lambda: not w.has())


def test_takes_it_again_until_it_has_it() -> None:
    """Logind refuses it for as long as it is still at the last sleep."""
    with world(locked=True) as w:
        assert until(w.has)
        w.say(True)
        assert until(lambda: not w.has())
        REFUSED.touch()
        w.period += 60
        w.say(False)
        assert until(lambda: ASKED.read_text().count("x") >= 4)
        n = ASKED.read_text().count("x")
        time.sleep(1)
        assert ASKED.read_text().count("x") <= n + 2, "asked for it as often as ever"
        REFUSED.unlink()
        assert until(w.has)
        time.sleep(0.5)
        asked = ASKED.read_text().count("x")
        time.sleep(0.6)
        assert w.has() and ASKED.read_text().count("x") == asked


def test_started_or_deaf_as_the_machine_goes() -> None:
    """The word came before there was anybody to hear it, or as gdbus had just died."""
    with world(preparing=True) as w:
        assert until(lambda: w.started[:1] == [("lock",)])
        w.locked = True
        w.preparing = False
        w.period += 60
        assert until(w.has)
        time.sleep(1.5)                              # it listens, and has stopped asking
        n = len(w.started)
        w.locked, w.preparing = False, True
        w.guard.mon.kill()
        assert until(lambda: len(w.started) > n)
        w.locked = True


run(globals())
