# long, covers: config/hypr/ lib/digitalis/session.py lib/digitalis/services.py lib/digitalis/residents.py lib/digitalis/watch.py install/packages.txt
"""A login with programs that aren't installed, and others that start slowly.

All the rest is there, once, and works.
"""
from _rig import RESIDENTS, Session, check, done, enter, running, time

enter(__file__)
s = Session(without=("mako", "cliphist", "playerctl", "cava", "nc"), slow={"waybar": 1.5, "hypridle": 1.5})
check(f"the rest is up after {time.monotonic() - s.t0:.1f} s (missing: {s.up(0)})", not s.up(0))
time.sleep(1)
twice = {n: len(running(*RESIDENTS[n])) for n in s.residents if len(running(*RESIDENTS[n])) != 1}
check(f"one of each ({twice})", not twice)
check("the launcher opens", s.open("super+ "))
s.keys.press("Escape")
check("and closes", s.modal(False))
check("Super+L locks", s.lock())
check("and it opens", s.unlock())
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
