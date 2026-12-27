# covers: lib/digitalis/display.py lib/digitalis/watch.py
"""A screen that the user's own local.conf moves takes its layers along, the wallpaper too when the bar is off."""
from pathlib import Path

from _rig import PANEL, Session, check, done, enter, until

enter(__file__)
s = Session({"wall_on": True, "bar": False})
conf = Path.home() / ".config/hypr/local.conf"
before = conf.read_text()


def walls() -> list[int]:
    return [x["x"] for lv in s.json("layers")[PANEL]["levels"].values() for x in lv if x["namespace"] == "digitalis-wall"]


check("the wallpaper is up", until(walls, 25))
for x in (900, 300, 0):
    conf.write_text(f"{before}\nmonitor = {PANEL}, preferred, {x}x0, 1\n")
    check(f"the screen is at {x}", until(lambda x=x: s.json("monitors")[0]["x"] == x, 8))
    check(f"and its wallpaper ({walls()})", until(lambda x=x: set(walls()) == {x}))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
