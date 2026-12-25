# long, covers: config/hypr/ lib/digitalis/session.py lib/digitalis/services.py lib/digitalis/residents.py lib/digitalis/watch.py widgets/ templates/
"""A login: all that `digitalis session` and hyprland.conf start is there once and logs nothing."""
from _rig import RESIDENTS, Session, check, done, enter, running, time

enter(__file__)
s = Session({"wall_on": True})
check(f"all of it is up after {time.monotonic() - s.t0:.1f} s (missing: {s.up(0)})", not s.up(0))
time.sleep(1)                                        # a second one of anything would be there by now
twice = {n: len(running(*w)) for n, w in RESIDENTS.items() if len(running(*w)) != 1}
check(f"one of each ({twice})", not twice)
check("nothing holds the keyboard", s.submap() == "default")
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
check(f"no config errors ({s.ask('configerrors').strip()})", s.ask("configerrors").strip() in ("", "no errors"))
s.window()
for name, key in (("launcher", "super+ "), ("overview", "super+Tab"), ("console", "super+d"), ("sound panel", "super+a")):
    check(f"{name} opens at the first press", s.open(key))
    s.keys.press("Escape")
    check(f"and {name} closes", s.modal(False) and s.json("activewindow").get("class") == "box.window")
done()
