# long, covers: lib/digitalis/display.py widgets/osd/ config/hypr/hyprland.conf
"""Super+P's modes with a second screen at each scale, in any order.

Each screen in use has its bar, and the desktop goes on.
"""
import itertools

from _rig import PANEL, TV, Session, check, done, enter, time, until

enter(__file__)
s = Session({"wall_on": True})


def bars() -> dict[str, int]:
    """Screens that show a desktop of their own, and the bars on each."""
    layers = s.json("layers")
    return {m["name"]: sum(x["namespace"] == "waybar" for lv in layers.get(m["name"], {"levels": {}})["levels"].values() for x in lv)
            for m in s.json("monitors")}


WANT = {"extend": {PANEL, TV}, "mirror": {PANEL}, "external": {TV}, "panel": {PANEL}}
s.plug(TV)
check("a screen plugged in has a bar", until(lambda: bars() == {PANEL: 1, TV: 1}, 4))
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
    ok = until(lambda mode=mode: {m: n for m, n in bars().items() if m in WANT[mode] or n} == dict.fromkeys(WANT[mode], 1), 10)
    check(f"{mode} at scale {scale}: {bars()}", ok)
# the other screen alone, with nothing on it: Super+P is the way back
until(lambda: s.submap() == "void", 1)
s.keys.press("super+p")
check("Super+P shows its card there", until(lambda: "digitalis-osd" in s.layers(), 3))
until(lambda: "digitalis-osd" not in s.layers(), 5)
s.unplug(TV)
check("the second screen unplugged while the only one: the panel is back, with its bar", until(lambda: bars() == {PANEL: 1}, 4))
s.window()
check("the launcher opens there", s.open("super+ "))
s.keys.press("Escape")
check("and closes", s.modal(False))
time.sleep(0.3)
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
