"""Logging out with a window that won't close: the user is asked, also with Do Not Disturb on.

"stay" leaves the session as it was. Once confirmed the session ends, and nothing that it started
outlives it.
"""
import subprocess
import time
from pathlib import Path

from _rig import DG, Session, check, done, enter, procs, running, until

enter(__file__)
s = Session({"wall_on": True})


def log() -> str:
    f = s.dg / "session-end.log"
    return f.read_text() if f.exists() else ""


def asked() -> bool:
    return "Logout is waiting for " in subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout


s.window("polite")
s.window("rude", "stubborn")
s.dg_run("session", "end", "logout")
check("it asks about the window that stays", until(asked, 9))
subprocess.run(["makoctl", "dismiss"])
check("dismissed: the end is called off", until(lambda: not running("digitalis", "session", "end"), 5))
check(f"the desktop is as it was (missing: {s.up(2)})", not s.up(0) and s.compositor.poll() is None and s.json("getoption animations:enabled")["int"] == 1)
subprocess.run(["makoctl", "reload"])                 # at the first login mako starts before its config exists
subprocess.run(["makoctl", "mode", "-a", "dnd"], stdout=subprocess.DEVNULL)
for app, urgency in (("other", "critical"), ("digitalis", "critical"), ("digitalis", "normal")):
    subprocess.run(["/usr/bin/notify-send", "-t", "60000", "-h", f"string:desktop-entry:{app}", "-u", urgency, "quiet"])
time.sleep(0.3)
check("Do Not Disturb hides the rest", "notifications" not in s.layers())
s.dg_run("session", "end", "logout")
s.dg_run("session", "end", "logout")
check("asked for with Do Not Disturb on, the question is on the screen", until(asked, 9) and until(lambda: "notifications" in s.layers(), 2))
check("asked for twice, one of them does it", len(running("digitalis", "session", "end")) == 1)
subprocess.run(["makoctl", "invoke"])
check("confirmed: Hyprland ends", until(lambda: s.compositor.poll() is not None, 12))
mine = lambda: [" ".join(a)[:90] for a in procs().values() if a and any("digitalis/" in x or x == DG or Path(x).name in ("waybar", "mako", "hypridle", "dbus-monitor", "playerctl", "cava") for x in a)
                and "tests/session" not in " ".join(a)]
until(lambda: not mine(), 4)
check(f"nothing of the desktop is left ({mine()})", not mine())
done()
