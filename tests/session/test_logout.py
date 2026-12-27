# long, covers: lib/digitalis/closing.py lib/digitalis/session.py widgets/menu/
"""Logging out with a window that won't close: the user is asked, also with Do Not Disturb on.

A dismissal leaves the session as it was. Once the window has closed the session ends by itself, and
nothing that it started outlives it.
"""
import os
import re
import signal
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
rude = s.window("rude", "stubborn")
s.dg_run("session", "end", "logout")
check("it asks about the window that stays", until(asked, 9))
subprocess.run(["makoctl", "dismiss"])
check("dismissed: the end is called off", until(lambda: not running("digitalis", "session", "end"), 5))
check(f"the desktop is as it was (missing: {s.up(2)})", not s.up(0) and s.compositor.poll() is None and s.json("getoption animations:enabled")["int"] == 1)
subprocess.run(["makoctl", "mode", "-a", "dnd"], stdout=subprocess.DEVNULL)
for app, urgency in (("other", "critical"), ("digitalis", "normal")):
    subprocess.run(["/usr/bin/notify-send", "-t", "60000", "-h", f"string:desktop-entry:{app}", "-u", urgency, "quiet"])
time.sleep(0.3)                                      # the cards that mustn't show have had their time
check("Do Not Disturb hides the rest", until(lambda: "notifications" not in s.layers(), 5))
s.do("movetoworkspacesilent special:scratch,class:rude")
scratch = lambda: any(m["specialWorkspace"]["name"] for m in s.json("monitors"))
check("the window is on the scratchpad, out of sight", not scratch())
s.dg_run("session", "end", "logout")
s.dg_run("session", "end", "logout")
check("asked for with Do Not Disturb on, the question is on the screen", until(asked, 9) and until(lambda: "notifications" in s.layers(), 2))
check("asked for twice, one of them does it", len(running("digitalis", "session", "end")) == 1)
check("the window it waits for is in sight", until(scratch, 2))
subprocess.run(["makoctl", "invoke"])
check("a click ends nothing: it opens the choices", until(lambda: s.card().get("rows"), 5) and s.compositor.poll() is None)
until(lambda: s.card().get("keyboard"), 3)
s.keys.press("Return")
check("which show the window, and it waits on", until(lambda: not s.card().get("open"), 5) and until(asked, 5) and s.json("activewindow")["class"] == "rude")


def click() -> None:
    """Click the question, and not one of the other cards."""
    cards = subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout
    for n in re.findall(r"Notification (\d+): Logout is waiting", cards):
        subprocess.run(["makoctl", "invoke", "-n", n])


check("the choices again", until(lambda: click() or s.card().get("name") == "power-wait", 5))
os.kill(rude, signal.SIGTERM)                        # as an app that has saved
check("once the window has closed, with the choices still open, Hyprland ends", until(lambda: s.compositor.poll() is not None, 12))
mine = lambda: [" ".join(a)[:90] for a in procs().values() if a and any("digitalis/" in x or x == DG or Path(x).name in ("waybar", "mako", "hypridle", "dbus-monitor", "playerctl", "cava") for x in a)
                and "tests/session" not in " ".join(a)]
until(lambda: not mine(), 4)
check(f"nothing of the desktop is left ({mine()})", not mine())
done()
