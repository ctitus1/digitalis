# long, covers: widgets/common/modal.py widgets/quick/panels/hover.py lib/digitalis/bar.py
"""Two screens, with the pointer on one and the work on the other: the focus stays as something closes over there."""
import fcntl
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from _rig import PANEL, SLOW, TV, Pointer, Session, check, done, enter, running, until

enter(__file__, seconds=120)
s = Session()
mouse = Pointer()
s.window("left")
s.plug(TV)
until(lambda: s.layers().count("waybar") == 2, 20)
s.do(f"focusmonitor {TV}")
s.window("work")
until(lambda: s.json("activewindow").get("class") == "work")


def at() -> tuple:
    return s.json("activewindow").get("class"), next(m["name"] for m in s.json("monitors") if m["focused"])


def apart() -> None:
    """Rest the pointer on the panel and focus the window on the TV, as Enter in the overview leaves them."""
    mouse.move(600, 500)
    until(lambda: at()[1] == PANEL)
    s.ask("[[BATCH]]keyword cursor:no_warps 1;dispatch focuswindow class:work;keyword cursor:no_warps 0")
    if not until(lambda: at() == ("work", TV)):
        raise SystemExit(f"no focus on the TV: {at()}")


def closes(what: str, *names: str) -> None:
    """Check the focus once none of these layers is there, nor the scrim: it can close after its menu, and moves the focus again."""
    gone = until(lambda: not {*names, "digitalis-scrim"} & set(s.layers()), 10)
    until(lambda: at() == ("work", TV), 3)
    time.sleep(0.3)
    check(f"{what}: the window keeps the focus, and its screen too {at()}", gone and at() == ("work", TV))


def notify() -> None:
    subprocess.run(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify",
                    "susssasa{sv}i", "test", "0", "", "Hello", "", "0", "0", "500"], stdout=subprocess.DEVNULL, check=True)
    check("a notification comes", until(lambda: "notifications" in s.layers()))


apart()
notify()
closes("it goes", "notifications")

# The bar is ended as one that has locked up is: end_stuck(), without the time that it looks first.
sys.path.insert(0, str(Path.home() / "digitalis/lib"))
from digitalis import bar  # noqa: E402

apart()
pid = running("waybar")[0]
check("a bar that hangs is ended", bar.end_stuck(pid, threading.Event(), stuck_s=0))
check("and is back", until(lambda: s.layers().count("waybar") == 2 and not os.path.exists(f"/proc/{pid}"), 20))
closes("the bar started again")

for key, name in (("super+space", "digitalis-menu"), ("super+a", "digitalis-quick")):
    apart()
    check(f"{key} opens", s.open(key) and until(lambda name=name: name in s.layers()))
    s.keys.press("Escape")
    closes(f"{key} and Esc", name)
    # On a busy computer, the submap follows only once the layer has let go of the keyboard, or is gone.
    apart()
    s.open(key)
    with open(s.dg / "modal.d/.lock", "a") as busy:
        fcntl.flock(busy, fcntl.LOCK_EX)
        s.keys.press("Escape")
        check(f"{name} goes before the submap", until(lambda name=name: name not in s.layers(), SLOW) and s.submap() == "modal")
    closes(f"{key} and Esc, the submap late", name)

apart()
s.open("super+space")
mouse.move(640, 500)
check(f"the mouse focuses a screen with a menu open {at()}", until(lambda: at()[1] == PANEL))
s.keys.press("Escape")
until(lambda: "digitalis-menu" not in s.layers(), SLOW)
time.sleep(0.3)
check(f"which stays as the menu goes {at()}", at()[1] == PANEL)

# A person who goes to an empty screen stays there: the window keeps the keys, as after a layer.
s.do(f"focusmonitor {PANEL}")
s.do("workspace 5")
until(lambda: at()[1] == PANEL and s.json("activeworkspace")["id"] == 5)


def stays(what: str) -> None:
    there = until(lambda: at()[1] == PANEL) and not until(lambda: at()[1] == TV, 1)
    check(f"{what}: the screen without a window has the focus {at()}", there)


def goes(what: str) -> None:
    s.keys.press("super+5")
    stays(f"{what}, then a key")


def at_work() -> None:
    s.do("focuswindow class:work")                  # takes the pointer along
    until(lambda: at() == ("work", TV))


at_work()
notify()
until(lambda: "notifications" not in s.layers(), 10)
goes("a notification went")
at_work()
s.open("super+space")
s.keys.press("Escape")
until(lambda: "digitalis-menu" not in s.layers())
goes("a menu closed")
# The pointer rests where the key would take it, as after Enter in the overview. Then only a layer's end counts, for 1.5 s (modal._Stays).
s.ask("[[BATCH]]keyword cursor:no_warps 1;dispatch focuswindow class:work;keyword cursor:no_warps 0")
until(lambda: at() == ("work", TV))
time.sleep(2)
goes("long after a menu, the pointer there already")
at_work()
time.sleep(2)
mouse.move(620, 510)
stays("the mouse, long after a menu")


def by_the_sheet(what: str) -> None:
    s.open("super+/")
    s.has_keys()
    for ch in "workspace 5":
        s.keys.press(ch)
    until(lambda: s.card()["query"] == "workspace 5", SLOW)
    s.keys.press("Return")
    until(lambda: "digitalis-menu" not in s.layers(), SLOW)
    stays(what)


at_work()
by_the_sheet("the cheat sheet")
s.ask("[[BATCH]]keyword cursor:no_warps 1;dispatch focuswindow class:work;keyword cursor:no_warps 0")
until(lambda: at() == ("work", TV))
by_the_sheet("the cheat sheet, the pointer there already")
s.do("workspace 1")
at_work()
apart()
mouse.move(700, 500)
check(f"the mouse still focuses a screen {at()}", until(lambda: at()[1] == PANEL))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
