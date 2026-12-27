# long, covers: widgets/lock/ lib/digitalis/lock.py lib/digitalis/guard.py config/hypr/ boot/lock.py
"""The real lock path: Super+L to the lock screen on Hyprland's session lock, with PAM.

What opens it, what doesn't, and what holds when parts of it are killed.
"""
import os
import subprocess
import time

from _rig import DG, PANEL, PASSWORD, TV, LockWatch, Session, check, done, enter, running, said, until

enter(__file__)
s = Session()
s.window()

check("Super+L locks", s.lock() and running("lock.py"))
for key in ("super+l", "super+shift+l", "super+v"):
    s.keys.press(key)
check("Super with a letter types nothing: the right password opens it", s.unlock())
until(lambda: not running("digitalis", "lock"))
check("Super+L locks again", s.lock() and running("lock.py"))
s.type("wrong")
check("the password is checked", until(lambda: "try" in said("pam")))
time.sleep(0.4)
check("a wrong one keeps it locked", s.locked())
s.plug(TV)
until(lambda: f"lock screen on {TV}" in (s.dg / "lock.log").read_text(errors="replace"))    # or it goes too early for Hyprland 0.53
check("a monitor plugged in stays locked", s.locked() and running("lock.py"))
s.unplug(TV)
s.unplug(PANEL)
time.sleep(0.3)
check("no monitor at all, still locked", s.locked() and running("lock.py"))
s.plug(PANEL)
time.sleep(0.6)
check("the right one opens it, on the monitor that came back", s.unlock(new_screen=True))
check("nothing of the lock is left", until(lambda: not s.lock_screens() and not running("digitalis", "lock")))
watch = LockWatch()
check("Super+L again at once", s.lock())
os.kill(running("lock.py")[0], 9)               # the next one takes 0.5 s, or 1 to 3 s on a busy machine
check("killed: another lock screen comes", until(lambda: running("lock.py", "--plain") and s.field(), 20))
os.kill(running("lock.py")[0], 9)
check("and again when that one is killed: hyprlock", until(lambda: running("hyprlock"), 20) and s.lock_up())
check(f"the session was locked all the time ({(was := watch.changes())})", was == ["locked"])
check("hyprlock opens too", s.unlock())
check(f"and only that opened it ({(was := watch.changes())})", was == ["unlocked"])
until(lambda: not running("digitalis", "lock"))

# As ssh, cron and a text console have it. The lock screen must be the session's own, not that shell's.
r = subprocess.run(["env", "-i", f"HOME={os.environ['HOME']}", "PATH=/usr/bin:/bin", DG, "lock"], capture_output=True, text=True, timeout=40)
check(f"asked for from outside the session, it is locked before that returns ({r.stderr})", r.returncode == 0 and s.locked())
check("and the password opens it", s.lock_up() and s.unlock())
until(lambda: not running("digitalis", "lock"))

# whatever is open as it locks keeps nothing of the password, and has the keyboard again after
for name, key in (("launcher", "super+ "), ("overview", "super+Tab"), ("console", "super+d"), ("capture", "Print"), ("sound panel", "super+a"),
                  ("power menu", "super+Escape")):
    check(f"{name} open", s.open(key))
    check(f"locks over it, and {PASSWORD!r} goes to the lock", s.lock() and s.unlock())
    s.keys.press("Escape")
    s.keys.press("Escape")                           # the first may have closed a search in it
    check("Esc closes it, the window has the keyboard", until(lambda: s.submap() == "default", 2)
          and s.json("activewindow").get("class") == "box.window")
# GTK 3 logs "gtk_container_forall … GTK_IS_CONTAINER" in waybar's process as a bar goes with its
# screen, which this test does twice. QUIRKS in _rig.py expects it.
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
