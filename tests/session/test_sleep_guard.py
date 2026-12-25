# long, covers: widgets/lock/ lib/digitalis/lock.py lib/digitalis/guard.py config/hypr/ lib/digitalis/idle.py
"""Sleeps that don't come from Digitalis (the lid), while hypridle is gone or hangs.

The session's own guard makes sure of the lock. Also what a lock screen that hangs, or a stand-in
for one, leaves behind.
"""
import os
import signal
import time

from _rig import PASSWORD, check, done, enter, running, said, until
from _sleep import WRITABLE, Sleeper, ours

enter(__file__, writable=WRITABLE)
s = Sleeper()


def held() -> bool:
    """The guard's delay lock is there (again)."""
    words = [x for x in said("logind").splitlines() if x.startswith(("Inhibit sleep digitalis", "asleep"))]
    return bool(words) and words[-1].startswith("Inhibit")


for pid in running("hypridle"):
    os.kill(pid, signal.SIGKILL)
s.keys.press("super+l")
check("Super+L without hypridle", s.lock_up() and s.unlock())
until(lambda: not running("digitalis", "lock"))
for n in range(1, 4):
    check("the guard has its delay lock", until(held, 8))
    time.sleep(1.2)
    s.lid()
    s.slept(f"the lid without hypridle, {n}")

# the watch with the guard stops for good just as it has let the machine go: it keeps the lock that
# opening needs
s.dg_start("lock")
check("locked", s.lock_up() and until(held, 8))
time.sleep(1.2)
s.hold_up(3)
s.lid()
until(lambda: not running("systemd-inhibit", "--what=sleep", "--who=digitalis"), 3)
os.kill(running("digitalis", "idle", "watch")[0], signal.SIGSTOP)
until(lambda: said("logind").count("asleep") > s.count)
s.count += 1
time.sleep(0.8)
check("a guard stopped across a sleep doesn't keep the right password out", s.locked() and s.unlock(20))
until(lambda: not running("digitalis", "lock"))

s.dg_run("idle", "apply")
until(lambda: running("hypridle") and running("digitalis", "idle", "watch"))
until(held, 8)
time.sleep(1.2)
watch, hypridle = running("digitalis", "idle", "watch"), running("hypridle")
s.dg_run("idle", "lock", "10m")
check("new settings: another hypridle, the same watch", until(lambda: running("hypridle")) and running("hypridle") != hypridle
      and running("digitalis", "idle", "watch") == watch)
time.sleep(0.5)
for pid in running("hypridle"):
    os.kill(pid, signal.SIGSTOP)
s.lid()
check("the lid with hypridle hung: locked at once", s.lock_up(4))
s.slept("and then", 30)
for pid in running("hypridle"):
    os.kill(pid, signal.SIGKILL)

# the plain one in place of the first: half a password in it, and the machine sleeps
ours(first="return 1")
until(held, 8)
time.sleep(1.2)
s.dg_start("lock")
check("the first fails, the plain one is up", s.lock_up() and until(lambda: running("lock.py", "--plain")))
plain = running("lock.py")
for ch in PASSWORD[:3]:
    s.keys.press(ch)
s.lid()
until(lambda: said("logind").count("asleep") > s.count)
time.sleep(1)
s.type(PASSWORD[3:])
time.sleep(1)
check("awake again: the other half opens nothing", s.locked() and running("lock.py") == plain)
time.sleep(2.5)                                       # PAM's wait after a wrong one
s.slept("half a password in the plain one")
ours()

s.dg_start("lock")
check("locked by ours", s.lock_up() and running("lock.py"))
hung = running("lock.py")
os.kill(hung[0], signal.SIGSTOP)
check("it hangs: another takes over, locked all the while", until(lambda: s.lock_screens() and not set(hung) & set(running("lock.py")), 12) and s.lock_up())
time.sleep(1)
check("which opens", s.unlock())

s.window("greedy.window", "greedy")
time.sleep(0.5)
check("Super+L while an app has the shortcuts for itself", s.lock() and s.unlock())
done()
