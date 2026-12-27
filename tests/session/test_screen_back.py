# long, covers: widgets/common/ widgets/wall/ widgets/bar/ widgets/osd/
"""A screen goes and comes back under the same name, and every widget survives it.

One was on that screen, and one is too busy to hear of it in time. Hyprland (seen on 0.53) drops a
program's objects of the old screen as the new one comes. It ends a program that then gives one back
(hold_screens and still_there in widgets/common/env.py).
"""
import os
import signal

from _rig import RESIDENTS, TV, Session, check, done, enter, running, time, until

enter(__file__)
s = Session({"wall_on": True})
OURS = [n for n in RESIDENTS if n not in ("bar", "waybar", "mako", "hypridle", "watch", "auth-watch", "thaw", "modal", "clip")]
first = {n: running(*RESIDENTS[n]) for n in OURS}
gone = lambda: [n for n in OURS if running(*RESIDENTS[n]) != first[n]]

walls = lambda: [a["address"] for lv in s.json("layers").get(TV, {"levels": {}})["levels"].values() for a in lv if a["namespace"] == "digitalis-wall"]


def settled() -> None:
    """Wait until the wallpaper has new windows on the TV, 0.8 s after it came.

    A TV that goes and is back within the few milliseconds in which they are made still ends the
    wallpaper. Hyprland has dropped the screen before it can say so.
    """
    was, since, end = None, 0.0, time.monotonic() + 8
    while time.monotonic() < end and ((now := walls()) != was or len(now) != 2 or time.monotonic() - since < 1.2):
        if now != was:
            was, since = now, time.monotonic()
        time.sleep(0.05)


s.plug(TV)
for name, key in (("sound panel", "super+a"), ("launcher", "super+ "), ("overview", "super+Tab"), ("console", "super+d"), ("capture", "Print")):
    s.do(f"focusmonitor {TV}")
    s.do("movecursor 2500 500")
    s.open(key)
    s.keys.press("Escape")
    s.modal(False)
    until(lambda: not s.cards(), 3)
    settled()
    s.unplug(TV)
    s.plug(TV)
    time.sleep(0.2)
    s.do("focusmonitor eDP-1")
    s.do("movecursor 500 500")
    check(f"{name}: opens on the panel after the TV it was on had gone and come back", s.open(key))
    s.keys.press("Escape")
    s.modal(False)
    until(lambda: not s.cards(), 3)              # or it passes for the next one, whose Esc is then too early
check(f"none ended by it ({gone()})", not gone())

settled()
pids = [p for n in OURS for p in running(*RESIDENTS[n])]
for p in pids:
    os.kill(p, signal.SIGSTOP)
s.unplug(TV)
s.plug(TV)
time.sleep(0.2)
for p in pids:
    os.kill(p, signal.SIGCONT)
time.sleep(1.5)
check(f"nor by one that dropped out for a moment while they were busy ({gone()})", not gone())

settled()
s.lock()
lock = s.lock_screens()
for p in lock:
    os.kill(p, signal.SIGSTOP)
s.unplug(TV)
s.plug(TV)
time.sleep(0.2)
for p in lock:
    os.kill(p, signal.SIGCONT)
time.sleep(1.5)
check("nor the lock screen", s.locked() and lock and s.lock_screens() == lock)
check("   which opens", s.unlock())
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
