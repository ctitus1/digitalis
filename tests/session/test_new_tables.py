# long, covers: widgets/common/env.py widgets/osd/ widgets/quick/ widgets/hud/ widgets/menu/ widgets/overview/ widgets/snap/ widgets/auth/
"""A real screen comes or goes: no widget keeps anything of what Hyprland then sends, and none ends.

Hyprland sends a new table of dmabuf formats, which headless screens never bring about, so a relay
does (_relay.py). GTK's fault with it ends a program only by chance, one table in about 256. What it
leaves behind each time is certain: the old table stays mapped. The tests count that.
docs/decisions/0037-new-format-tables.md
"""
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

from _rig import HERE, RESIDENTS, TV, Session, check, done, enter, running, until

WATCH, TABLES = "lib/digitalis/watch.py", 160
enter(__file__, writable=(WATCH,), seconds=120)
lib = Path.home() / "digitalis" / WATCH              # the watch gives one that has just started 20 s first
text, n = re.subn(r"(?m)^RESIDENT_SETTLED = [\d.]+", "RESIDENT_SETTLED = 0.3", lib.read_text())
assert n == 1
lib.write_text(text)
s = Session({"wall_on": True})
OURS = ("wall", "zones", "osd", "auth", "overview", "hud", "quick", "snap", "menu")

place = str(s.run / os.environ["WAYLAND_DISPLAY"])
relay = subprocess.Popen([sys.executable, str(HERE / "_relay.py"), place], stdout=subprocess.PIPE)
relay.stdout.readline()                              # it listens
pids = lambda: {n: running(*RESIDENTS[n]) for n in OURS}
old = pids()
for p in {p for ps in old.values() for p in ps}:     # they start again behind the relay
    os.kill(p, signal.SIGKILL)


def back() -> bool:
    s.look()
    return all(s.ready(n) and running(*RESIDENTS[n]) != old[n] for n in OURS)


assert until(back, 25, 0.5), "the widgets didn't start again"


def kept(what: str) -> dict[str, int]:
    """Return how many tables each widget has, as open files (`fd`) or in its memory (`maps`)."""
    out = {}
    for name in OURS:
        links = [f"/proc/{p}/fd/{f}" for p in running(*RESIDENTS[name]) for f in os.listdir(f"/proc/{p}/fd")] if what == "fd" else []
        maps = "".join(Path(f"/proc/{p}/maps").read_text() for p in running(*RESIDENTS[name])) if what == "maps" else ""
        count = maps.count("digitalis-table")
        for link in links:
            try:
                count += "digitalis-table" in os.readlink(link)
            except OSError:                          # closed since it was listed
                pass
        if count:
            out[name] = count
    return out


def open_all() -> list[str]:
    """Open and close each card, so that its window has drawn. Return what didn't open."""
    failed = []
    for name, key in (("sound panel", "super+a"), ("launcher", "super+ "), ("overview", "super+Tab"), ("console", "super+d"), ("capture", "Print")):
        if not s.open(key):
            failed.append(name)
        s.keys.press("Escape")
        s.modal(False)
        until(lambda: not s.cards(), 3)
    return failed


check("each card opens", not open_all())
first = pids()
for _ in range(TABLES):
    relay.send_signal(signal.SIGUSR1)
    relay.stdout.readline()                          # all have it
check("the tables reach the widgets", until(lambda: max(kept("fd").values(), default=0) >= TABLES, 5))
check(f"GTK maps none of them ({kept('maps')})", max(kept("maps").values(), default=0) < 3)       # Mesa has one for each window
s.plug(TV)
s.unplug(TV)
check(f"a hidden window lets go of them after a screen has come or gone ({kept('fd')})", until(lambda: not kept("fd"), 6))
check("each card opens again", not open_all())
check("none ended", pids() == first)
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
