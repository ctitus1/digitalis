# long, covers: lib/digitalis/display.py lib/digitalis/pins.py templates/mako
"""What is open when a screen goes, comes back, or changes what it shows: nothing is lost, and what you look at stays in view."""
import subprocess

import time

from _rig import PANEL, SLOW, TV, Session, check, done, enter, until

enter(__file__)
s = Session({"wall_on": False})


def win(cls: str) -> dict:
    return next((c for c in s.json("clients") if c["class"] == cls), {})


def shows() -> dict[str, int]:
    """The workspace of each screen that has a desktop of its own."""
    return {m["name"]: m["activeWorkspace"]["id"] for m in s.json("monitors all") if not m["disabled"] and str(m["mirrorOf"]) in ("none", "")}


def bars_lie_right() -> bool:
    """Whether each bar starts at the left edge of its screen."""
    at = {m["name"]: m["x"] for m in s.json("monitors")}
    bars = {n: [x["x"] for lv in v["levels"].values() for x in lv if x["namespace"] == "waybar"] for n, v in s.json("layers").items()}
    return bool(bars) and all(bars.get(n) == [x] for n, x in at.items())


def near(at: list[int], where: list[int]) -> bool:
    """Hyprland itself moves a window by a pixel when its screen comes."""
    return all(abs(a - b) <= 2 for a, b in zip(at, where, strict=True))


def pin(cls: str) -> None:
    s.do(f"focuswindow class:{cls}")
    s.do(f"setfloating class:{cls}")
    s.keys.press("super+o")


s.plug(TV)
s.do(f"focusmonitor {PANEL}")
s.window("work")
s.window("film")
pin("film")
check("pinned on the built-in screen, as Hyprland does it", until(lambda: win("film").get("pinned")))
# Low enough for the TV, which is less high. zones moves up what a change of screens leaves over its lower edge.
place, size = [600, 300], [900, 500]


def put() -> bool:
    """Move the window there, again if Hyprland was still placing it, and return whether it stayed."""
    if (win("film")["at"], win("film")["size"]) != (place, size):
        s.do("resizewindowpixel exact 900 500,class:film")
        s.do("movewindowpixel exact 600 300,class:film")
        return False
    time.sleep(0.2)
    return win("film")["at"] == place


check("the window is put at a known place", until(put, 8))
s.dg_run("display", "external")
check("SECOND SCREEN ONLY shows the workspace that had the focus", until(lambda: shows() == {TV: 1}))
check("with its bar in place", until(bars_lie_right, 8))
check(f"and the floating window at the same place there ({place}, {win('film')['at']})", until(lambda: win("film")["at"] == place))
s.do("workspace 4")
check("the pinned window comes along there", until(lambda: win("film")["workspace"]["id"] == 4) and not win("film")["pinned"])
s.unplug(TV)
check("the cable pulled: the session goes on, and the window is pinned on the panel", until(lambda: win("film").get("pinned") and shows().keys() == {PANEL}, 8))
check(f"at the same place there ({win('film')['at']})", until(lambda: win("film")["at"] == place))
s.plug(TV)
check("plugged in again: the TV alone", until(lambda: shows().keys() == {TV}, 8) and until(bars_lie_right, 8))
back = until(lambda: near(win("film")["at"], place), SLOW)
check(f"with the window at its place ({win('film')['at']}, {[(m['name'], m['x']) for m in s.json('monitors')]})", back)
s.dg_run("display", "panel")
s.dg_run("display", "extend")
check("and the panel again", until(lambda: win("film").get("pinned") and shows().keys() == {PANEL, TV}, 8))

here = shows()
for choice in ("external", "panel", "extend"):
    s.dg_run("display", choice)
check(f"through all choices, the panel keeps the workspace it showed ({here}, {shows()})", until(lambda: shows()[PANEL] == here[PANEL]))

s.do(f"focusmonitor {TV}")
s.window("slides")
ours = shows()
s.dg_run("display", "mirror")
check(f"DUPLICATE shows the slides ({ours}, {shows()})", until(lambda: shows() == {PANEL: ours[TV]}))
s.dg_run("display", "extend")
check("and EXTEND puts them back on the TV", until(lambda: shows() == ours))

pin("slides")
check("on the TV, no window stays pinned by Hyprland", until(lambda: "pinned" in win("slides")["tags"] and not win("slides")["pinned"]))
s.keys.press("super+o")
check("the key takes it off again", until(lambda: not win("slides")["tags"] and not win("slides")["pinned"]))
s.keys.press("super+o")
until(lambda: win("slides")["tags"])
s.unplug(TV)
check("the cable pulled: the session goes on", until(lambda: win("slides").get("pinned"), 8))
s.keys.press("super+o")

s.plug(TV)
until(lambda: shows().keys() == {PANEL, TV}, 8)
s.do(f"focusmonitor {TV}")
s.window("talk")
s.do("focuswindow class:talk")
s.do("fullscreen 0")
mode = lambda: subprocess.run(["makoctl", "mode"], capture_output=True, text=True).stdout.split()
until(lambda: "aside" in mode())
subprocess.run(["notify-send", "Hello", "A message"])
where = lambda: [n for n, v in s.json("layers").items() for lv in v["levels"].values() for x in lv if x["namespace"] == "notifications"]
check(f"a notification stays off the slides ({until(where)}, {mode()})", until(lambda: where() == [PANEL]))
s.do("fullscreen 0")
check("and is where the focus is after them", until(lambda: "aside" not in mode() and TV in where()))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
