# long, covers: widgets/lock/ lib/digitalis/lock.py lib/digitalis/guard.py config/hypr/ boot/lock.py
"""The real lock path: Super+L to the lock screen on Hyprland's session lock, with PAM.

What opens it, what doesn't, and what holds when parts of it are killed.
"""
import os
import time

from _rig import PANEL, PASSWORD, TV, Session, check, done, enter, running, said, until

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
time.sleep(0.4)
check("a monitor plugged in stays locked", s.locked() and running("lock.py"))
s.unplug(TV)
s.unplug(PANEL)
time.sleep(0.3)
check("no monitor at all, still locked", s.locked() and running("lock.py"))
s.plug(PANEL)
time.sleep(0.6)
check("the right one opens it, on the monitor that came back", s.unlock(new_screen=True))
check("nothing of the lock is left", until(lambda: not s.lock_screens() and not running("digitalis", "lock")))
check("Super+L again at once", s.lock())
os.kill(running("lock.py")[0], 9)
check("killed: another lock screen is there within 1 s, still locked", s.lock_up(1) and running("lock.py", "--plain"))
os.kill(running("lock.py")[0], 9)
check("and again when that one is killed: hyprlock", s.lock_up(8) and running("hyprlock"))
check("which opens too", s.unlock())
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
