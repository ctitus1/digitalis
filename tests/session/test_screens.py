# long, covers: lib/digitalis/display.py lib/digitalis/bar.py widgets/osd/ config/hypr/hyprland.conf
"""Super+P's modes with a second screen at each scale, in any order.

Each screen in use has its bar, and the desktop goes on.
"""
import itertools
import os
import signal

from _rig import PANEL, SLOW, TV, Session, check, done, enter, running, time, until

enter(__file__)
s = Session({"wall_on": True})


def bars() -> dict[str, int]:
    """Screens that show a desktop of their own, and the bars that lie on each."""
    layers = s.json("layers")
    return {m["name"]: sum(x["namespace"] == "waybar" and (x["x"], x["y"]) == (m["x"], m["y"]) for lv in layers.get(m["name"], {"levels": {}})["levels"].values() for x in lv)
            for m in s.json("monitors")}


WANT = {"extend": {PANEL, TV}, "mirror": {PANEL}, "external": {TV}, "panel": {PANEL}}
s.plug(TV)
check("a screen plugged in has a bar", until(lambda: bars() == {PANEL: 1, TV: 1}, SLOW))
# A cable or a TV that drops out and is back at once. About every other time waybar locks up for
# good. `digitalis bar` starts it again after 3 s of its processor time, which is more by the clock
# on a busy machine.
for n in range(4):
    s.unplug(TV)
    s.plug(TV)
    time.sleep(0.05)
    s.unplug(TV)
    s.plug(TV)
    check(f"a screen that drops out and is back at once, {n + 1}", until(lambda: bars() == {PANEL: 1, TV: 1}, 20))
scales = itertools.cycle(("1", "1.25", "2"))
for mode in ("mirror", "extend", "mirror", "external", "panel", "extend", "external", "mirror", "panel", "external"):
    scale = next(scales)
    s.dg_run("display", "scale", scale)
    s.dg_run("display", mode)
    # Hyprland lists a mirroring screen like any other, but it has no bar. 10 s, because waybar
    # locks up in some of these (1 run in 12 on a busy machine), and `digitalis bar` starts it again
    # after 3.
    ok = until(lambda mode=mode: {m: n for m, n in bars().items() if m in WANT[mode] or n} == dict.fromkeys(WANT[mode], 1), SLOW)
    check(f"{mode} at scale {scale}: {bars()}", ok)
# The other screen alone, with nothing on it: Super+P is the way back. A screen that comes or goes can end any program, the card's too.
for pid in running("osd.py"):
    os.kill(pid, signal.SIGKILL)
s.keys.press("super+p")
check("Super+P shows its card there", until(lambda: "digitalis-osd" in s.layers(), SLOW))
until(lambda: "digitalis-osd" not in s.layers(), SLOW)
check(f"and one press changes nothing: {bars()}", bars() == {TV: 1})
s.unplug(TV)
check("the second screen unplugged while the only one: the panel is back, with its bar", until(lambda: bars() == {PANEL: 1}, SLOW))
s.window()
check("the launcher opens there", s.open("super+ "))
s.keys.press("Escape")
check("and closes", s.modal(False))
time.sleep(0.3)
troubles = s.troubles()
check(f"no trouble in the logs ({troubles})", not troubles)
done()
