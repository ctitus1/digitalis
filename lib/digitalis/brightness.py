"""The panel's brightness (`digitalis brightness`): steps, the idle dim and the way back.

The level is set through logind, which lets a session do that without root. brightnessctl
writes to sysfs instead and needs the video group.

Three files in RUN keep dims, keys and restores apart; widgets/osd uses them in the same way:
    brightness.lock    held around each change
    brightness.saved   the level from before the dim (claim_saved)
    brightness.woke    the time of the last input (woken_now)
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import struct
import time
from pathlib import Path

from .base import RUN, Fail, hw, number, usage
from .proc import sh
from .residents import osd_say

from common import recursor         # base has put widgets/ on sys.path


def backlight() -> Path | None:
    return hw().backlight()


def set_brightness(pct: float) -> float:
    """Set the panel to pct, from 1 to 100, and return the new level. 0.0 without a backlight."""
    dev = backlight()
    if not dev:
        return 0.0
    mx = int((dev / "max_brightness").read_text())
    pct = max(1.0, min(100.0, pct))
    r = sh("busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
           "org.freedesktop.login1.Session", "SetBrightness", "ssu", "backlight", dev.name, str(max(1, round(mx * pct / 100))))
    if r is None or r.returncode:
        raise Fail("The brightness didn't change. " + ("The system didn't answer." if r is None else "The system refused it."))
    return pct


def get_brightness() -> float:
    dev = backlight()
    if not dev:
        return 0.0
    return int((dev / "brightness").read_text()) * 100.0 / int((dev / "max_brightness").read_text())


BRT_DIM_S = 1.0           # the idle dim takes this long
BRT_WAKE_S = 0.2          # and the way back after any input


def ease_brightness(to: float, seconds: float, settle: bool = False, stop=None) -> None:
    """Move the panel from its present level to `to` percent. Blocks for `seconds`.

    The steps are even in the square root of the level, as the eye sees it, about 60 a second. Each
    runs busctl, which takes 3 ms.

    Args:
        settle: Ease in and out, for a dim that nobody asked for. Otherwise only ease out, so that
            a wake-up answers at once.
        stop: Called at each step. If it returns true, the level stays where it is.
    """
    dev = backlight()
    if not dev:
        return
    mx = int((dev / "max_brightness").read_text())
    a, b = max(0.0, get_brightness()) ** 0.5, max(1.0, min(100.0, to)) ** 0.5
    n = max(1, round(seconds * 60))
    t0, last = time.monotonic(), None
    for i in range(1, n + 1):
        if stop is not None and stop():
            return
        p = i / n
        e = p * p * (3 - 2 * p) if settle else 1 - (1 - p) ** 3
        raw = max(1, round(mx * (a + (b - a) * e) ** 2 / 100))
        if raw != last:
            sh("busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
               "org.freedesktop.login1.Session", "SetBrightness", "ssu", "backlight", dev.name, str(raw))
            last = raw
        wait = t0 + p * seconds - time.monotonic()
        if wait > 0 and i < n:
            time.sleep(wait)


def claim_saved() -> float | None:
    """Take the level that the idle dim has saved, or return None if there is none.

    Several processes react to the same input: a brightness key and hypridle's restore. The rename
    lets only one of them have the level. A key then steps from it, and the restore has nothing to
    put back. The caller holds brightness.lock.
    """
    saved = RUN / "brightness.saved"
    mine = saved.with_name(f"{saved.name}.{os.getpid()}")
    try:
        os.rename(saved, mine)
    except OSError:
        return None
    try:
        return float(mine.read_text())
    except (OSError, ValueError):
        return None
    finally:
        mine.unlink(missing_ok=True)


class Back:
    """Notices the first input after it was made, through Hyprland's ext-idle-notify.

    hypridle isn't enough. It skips its on-resume while something keeps the computer awake, and also
    after something did for a moment, such as the sound of a message. The panel then stayed dim.
    """

    def __init__(self) -> None:
        self.seen = False
        self.client = c = recursor.Client()
        seat, idle = c.bind("wl_seat", 1), c.bind("ext_idle_notifier_v1", 2)
        # get_input_idle_notification with a timeout of 1 ms, which ignores idle inhibitors
        c.send(idle, 2, struct.pack("<III", c.new(self.event), 1, seat))

    def event(self, op: int, _p: bytes) -> None:
        self.seen = self.seen or op == 1             # the event `resumed`

    def look(self, seconds: float = 0) -> bool:
        while not self.seen and self.client.dispatch(seconds):
            pass
        return self.seen


def woken_now() -> None:
    """Note that there was input, so that a dim that has started before stops."""
    (RUN / "brightness.woke").write_text(f"{time.clock_gettime(time.CLOCK_BOOTTIME):.3f}")


def restore() -> None:
    woken_now()
    with open(RUN / "brightness.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)             # a dim that is still easing sees the mark and stops
        # Claim it only under the lock. Otherwise a key pressed in between would step from the
        # dimmed level, and this would undo that.
        level = claim_saved()
        if level is not None:
            ease_brightness(level, BRT_WAKE_S)


def cmd_brightness(args: list[str]) -> None:
    """Handle `digitalis brightness`. hypridle uses `dim`, which stays until there is input.

    A step is 1% up to 10%, and 5% above that. The volume card shows it.
    """
    want = args[0] if args else "get"
    pct = number(args, 1)
    if (want not in ("get", "up", "down", "set", "dim", "restore") or len(args) > (2 if want in ("set", "dim") else 1)
            or (want == "set" and pct is None) or (want == "dim" and len(args) == 2 and pct is None)):
        usage(f"brightness {want}" if want in ("set", "dim") else "brightness")
    if backlight() is None:                       # a desktop's screen, which has buttons of its own
        if want == "get":
            print("none")
            return
        raise Fail("This screen has no backlight Linux can set. Use its own buttons.")
    cur = get_brightness()
    saved, woke = RUN / "brightness.saved", RUN / "brightness.woke"
    if want == "get":
        print(round(cur))
        return
    RUN.mkdir(parents=True, exist_ok=True)
    if want == "dim":
        # Stop as soon as there is input. A key has then claimed the level, or Back has seen it, or
        # a restore came after hypridle started this dim but before Python was ready. Both times are
        # on CLOCK_BOOTTIME, by which /proc counts a process's start.
        to = 15.0 if pct is None else pct
        started = int(Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19]) / os.sysconf("SC_CLK_TCK")

        def woken() -> bool:
            try:
                return float(woke.read_text()) >= started
            except (OSError, ValueError):
                return False
        back = None
        with open(RUN / "brightness.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if get_brightness() <= to or woken():
                return
            with contextlib.suppress(OSError, KeyError):         # without it, hypridle's restore remains
                back = Back()
            saved.write_text(str(round(get_brightness())))
            ease_brightness(to, BRT_DIM_S, settle=True, stop=lambda: not saved.exists() or woken() or back and back.look())
        if back:
            with contextlib.suppress(OSError):       # the session has ended
                while not back.look(3600):
                    pass
                restore()
        return
    if want == "restore":
        return restore()
    # The bar's wheel and scripts come through here; the brightness keys go to widgets/osd
    # (hwkeys.sh). Calls can overlap, so read, step and set one at a time.
    woken_now()
    with open(RUN / "brightness.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        base = claim_saved()
        cur = get_brightness() if base is None else base
        step = 1.0 if cur < 10 or (want == "down" and cur <= 10.5) else 5.0
        new = {"up": cur + step, "down": cur - step}.get(want, pct)
        new = set_brightness(round(new))
        if want in ("up", "down"):
            osd_say("brt show")
    print(round(new))
