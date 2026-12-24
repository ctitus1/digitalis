"""The session's guard: the screen is locked before any sleep, however that comes about.

Design: docs/develop/lock-and-sleep.md#the-sleep-guard
"""
from __future__ import annotations

import os
import select
import subprocess
import sys
import time

from .base import SELF
from .proc import running_pid, say, spawn
from .lock import preparing_for_sleep, session_locked

from common import sleeping         # base has put widgets/ on sys.path

GUARD_LOOK_S = 0.05         # s between two looks while logind waits for the guard
GUARD_AGAIN_S = 1.0         # s until it asks for the delay lock again (up to 30)
# s that it stays with a sleep that neither comes nor is called off. logind allows 30.
GUARD_LONG_S = 60.0
# s awake after a sleep until a guard that still keeps passwords out counts as hung
GUARD_HUNG_S = 10.0
SIGNALS = ("gdbus", "monitor", "--system", "--dest", "org.freedesktop.login1", "--object-path", "/org/freedesktop/login1")


class Guard:
    """Holds a delay lock of logind all the time, and releases it only when the session is locked.

    The lid, another program or a dead hypridle can all start a sleep. The guard releases the lock
    once Hyprland says locked and no password is just unlocking. From that check until the sleep is
    over, it holds opening.lock, so that the lock screen opens nothing (common/sleeping.py).

    It runs on a thread of the session's watch, because it can't wait for the watch's round. It
    trusts only what logind and Hyprland say now, so a missed signal costs a second. If it hangs,
    the watch's main loop releases opening.lock (free).
    """
    # logind waits for at most InhibitDelayMaxSec, 5 s by default, and then the computer sleeps in
    # any case. That is right: a closed laptop that stays awake in a bag is worse. While a sleep is
    # under way, and just after waking, logind refuses a delay lock, so take() asks again.

    def __init__(self, tied: list[str], wake=lambda: None) -> None:
        self.tied = tied                             # setpriv: the helpers end with this process
        self.mon: subprocess.Popen | None = None     # prints logind's signals
        self.held: subprocess.Popen | None = None    # has the delay lock
        # When it asked for the delay lock, when it may ask next, and how long to wait after that.
        self.since, self.due, self.pause = 0.0, 0.0, GUARD_AGAIN_S
        self.deaf = True                             # signals may have been missed
        # opening.lock while held, slept() at that time, and since when it could be released.
        self.hold, self.before, self.done = None, None, None
        self.wake = wake                             # tells the watch's loop that `hold` needs looking after

    def run(self) -> None:
        while True:
            try:
                self.look()
            except Exception as e:  # noqa: BLE001 - nothing may end the guard
                say(f"sleep guard: {type(e).__name__}: {e}")
                time.sleep(GUARD_AGAIN_S)

    def start(self, *cmd: str, **k) -> subprocess.Popen | None:
        try:
            return subprocess.Popen([*self.tied, *cmd], stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    **{"stdout": subprocess.DEVNULL, **k})
        except OSError:
            return None

    def has_lock(self) -> bool:
        return self.held is not None and self.held.poll() is None

    def heard(self, wait: float) -> bool | None:
        """Return logind's last word within `wait` seconds, or None if there was none.

        True if the computer is about to sleep, False if it is back or stays awake.
        """
        if self.mon is None or self.mon.poll() is not None:
            self.mon, self.deaf = self.start(*SIGNALS, stdout=subprocess.PIPE), True
        if self.mon is None:
            time.sleep(min(wait, GUARD_AGAIN_S))
            return None
        if not select.select([self.mon.stdout], [], [], wait)[0]:
            return None
        text = os.read(self.mon.stdout.fileno(), 65536)
        if not text:                                 # it has ended: start another in a moment
            self.mon.kill()
            self.mon.wait()
            self.mon.stdout.close()
            self.mon, self.deaf = None, True
            time.sleep(GUARD_LOOK_S)
        words = [ln for ln in text.splitlines() if b".PrepareForSleep " in ln]
        return b"true" in words[-1] if words else None

    def look(self) -> None:
        settled = self.has_lock() and time.monotonic() - self.since > GUARD_AGAIN_S      # a refused one ends at once
        if settled:
            self.pause = GUARD_AGAIN_S
        elif not self.has_lock() and time.monotonic() >= self.due:
            self.take()
        word = self.heard(30.0 if settled and not self.deaf else GUARD_AGAIN_S)
        if word is False:                            # after a sleep, the lock can be had again
            self.due, self.pause = 0.0, GUARD_AGAIN_S
        elif word is None and (self.deaf or not settled):
            word, self.deaf = preparing_for_sleep(), self.mon is None
        if word:
            self.see_off()
            self.due, self.pause = 0.0, GUARD_AGAIN_S

    def take(self) -> None:
        self.held = self.start("systemd-inhibit", "--what=sleep", "--who=digitalis", "--why=the session is locked first",
                               "--mode=delay", *self.tied, "sleep", "infinity")
        self.since = time.monotonic()
        self.due, self.pause = self.since + self.pause, min(self.pause * 2, 30.0)

    def let_go(self) -> None:
        if self.held is not None:
            self.held.kill()
            self.held.wait()
            self.held = None

    def free(self) -> None:
        """Release a hold that has outlived its sleep. The watch's loop calls this every 2 s.

        It closes the file, which also ends that sleep for see_off().
        """
        hold = self.hold                             # the thread may be releasing it now
        if hold is None or hold.closed:
            return
        if not (sleeping.slept_since(self.before) or preparing_for_sleep() is False):
            self.done = None
        elif self.done is None:
            self.done = time.monotonic()
        elif time.monotonic() - self.done >= GUARD_HUNG_S:
            hold.close()
            say("sleep guard: it hangs, and the sleep is over: a password opens the session again")

    def see_off(self) -> None:
        """See the computer to sleep: lock it, release the delay lock, and stay until it is back."""
        self.before, self.done, start = sleeping.slept(), None, time.monotonic()
        end, ask, pause = start + GUARD_LONG_S, start, GUARD_AGAIN_S         # `ask`: no `digitalis lock` before that time

        def slept() -> bool:
            return sleeping.slept_since(self.before)

        def over(wait: float = GUARD_LOOK_S) -> bool:
            return bool(self.hold and self.hold.closed) or self.heard(wait) is False or time.monotonic() >= end
        try:
            while True:
                try:
                    if self.hold is None and (hold := sleeping.hold(shared=True)):     # None: a password is unlocking
                        self.hold = hold
                        self.wake()
                except OSError:                      # no room for the file: rely on Hyprland alone
                    self.hold = open(os.devnull)
                locked, now = session_locked(), time.monotonic()
                if self.hold and self.hold.closed:
                    break
                if locked and self.hold:
                    self.let_go()
                    while not (slept() or over()):
                        pass
                    break
                if not locked and now >= (ask if locked is False else max(ask, start + GUARD_AGAIN_S)) and not running_pid("lock"):
                    say("sleep guard: the machine sleeps, and nothing is locked: locking")
                    spawn(sys.executable, SELF, "lock")
                    ask, pause = now + pause, min(pause * 2, 4.0)
                if slept() or over():
                    break
        finally:
            if self.hold:
                self.hold.close()
            self.hold = None
        # After a sleep, logind still says "preparing" for a moment. Don't take that for another
        # one.
        while slept() and preparing_for_sleep() and not over(GUARD_AGAIN_S):
            pass
