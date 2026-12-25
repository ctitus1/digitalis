# long, covers: widgets/lock/ lib/digitalis/lock.py lib/digitalis/guard.py config/hypr/ lib/digitalis/idle.py
"""The machine never sleeps with the session open.

It is tried with `digitalis sleep` and with a sleep that doesn't come from Digitalis (the lid).
logind here waits for the delay locks as the real one does, and notes what a wake-up would show.
"""
import os
import signal
import subprocess
import threading
import time

from _rig import PANEL, PASSWORD, SAY, check, done, enter, running, said, script, until
from _sleep import WRITABLE, Sleeper

enter(__file__, writable=WRITABLE)
s = Sleeper()

s.dg_start("sleep")
s.slept("digitalis sleep")
subprocess.run(["systemctl", "suspend"])
s.slept("the lid")

s.hold_up(2.5)
s.dg_start("sleep")
check("locked before the sleep", s.lock_up() and until(lambda: "Suspend" in said("logind").split("asleep")[-1]))
s.type(PASSWORD)                                    # held back until it wakes, or opened and locked again
s.slept("an unlock just after the sleep was asked for")

s.hold_up(2.5)
s.dg_start("sleep")
check("locked before the next", s.lock_up() and until(lambda: "Suspend" in said("logind").split("asleep")[-1]))
for ch in PASSWORD:
    s.keys.press(ch)
until(lambda: said("logind").count("asleep") > s.count)
tries = said("pam").count("try")
s.keys.press("Return")                               # whoever wakes it
time.sleep(0.8)
check("a password typed before the sleep isn't there to be entered after it", s.locked() and said("pam").count("try") == tries)
s.slept("typed and not entered")

# nobody holds the sleep up: logind goes at once. The password comes at every moment round the
# request
script(SAY / "bin/systemd-inhibit", "#!/bin/sh\nexit 1\n")
for pid in running("hypridle"):
    os.kill(pid, signal.SIGKILL)
for late in (0.0, 0.1, 0.2, 0.3):
    s.dg_start("lock")
    s.lock_up()
    s.dg_start("sleep")
    time.sleep(late)
    s.type(PASSWORD)
    until(lambda: said("logind").count("asleep") > s.count, 15)
    until(lambda: not s.locked(), 1)                  # typed after it woke, it opens; the next is for that lock
    s.dg_start("lock")
    s.slept(f"an unlock {late} s after it, with no delay lock to be had")
(SAY / "bin/systemd-inhibit").unlink()

s.unplug(PANEL)
time.sleep(0.3)
s.dg_start("sleep")
until(lambda: said("logind").count("asleep") > s.count, 15)
s.plug(PANEL)
s.slept("no monitor", new_screen=True)

for when in (0.0, 0.25):
    # Hyprland busy for longer than a question to it may take, from the start or in the middle
    s.dg_start("sleep")
    time.sleep(when)
    hypr = running("Hyprland")
    for pid in hypr:
        os.kill(pid, signal.SIGSTOP)
    threading.Timer(3.5, lambda hypr=hypr: [os.kill(pid, signal.SIGCONT) for pid in hypr]).start()
    s.slept(f"Hyprland silent for 3.5 s, {when} s in", 30)
done()
