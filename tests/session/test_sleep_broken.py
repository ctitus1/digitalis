# long, covers: widgets/lock/ lib/digitalis/lock.py lib/digitalis/guard.py config/hypr/ lib/digitalis/idle.py
"""Lock screens fail while the machine is asked to sleep.

It sleeps behind the next one, or not at all.
"""
import os

from _rig import PASSWORD, SAY, check, done, enter, running, said, script, until
from _sleep import WRITABLE, Sleeper, ours

enter(__file__, writable=WRITABLE)
s = Sleeper()

ours("return 1", "return 1")
s.dg_start("sleep")
s.slept("neither of ours can start: hyprlock")
ours("return 1")
s.hold_up(3)
s.dg_start("sleep")
check("the plain one in its place", s.lock_up() and until(lambda: "Suspend" in said("logind").split("asleep")[-1]))
s.type(PASSWORD)
s.slept("unlocked while the machine still waits")
ours(plain="time.sleep(99)")
s.dg_start("lock")
check("locked", s.lock_up() and running("lock.py"))
script(SAY / "bin/hyprlock", "#!/bin/sh\nexec sleep 99\n")
ups = lambda: (s.dg / "lock.log").read_text().count("digitalis-lock: locked")  # noqa: E731
n = ups()
os.kill(running("lock.py")[0], 9)
check("killed, and both that take over hang: there is one to type in again", until(lambda: ups() > n, 15) and s.lock_up())
check("which opens", s.unlock())
until(lambda: not running("digitalis", "lock"))
ours("return 1", "return 1")
script(SAY / "bin/hyprlock", "#!/bin/sh\nexit 1\n")
p = s.dg_run("sleep", timeout=60)
check(f"no lock screen at all: stays awake, and says so ({p.returncode}, {p.stderr.strip()})",
      p.returncode == 1 and said("logind").count("asleep") == s.count and "The computer is still awake" in said("notify") and not s.locked())
(SAY / "bin/hyprlock").unlink()
ours("time.sleep(99)", "time.sleep(99)")
s.dg_start("sleep")
s.slept("both of ours hang as they start")
done()
