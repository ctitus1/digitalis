# covers: widgets/wall/ widgets/common/env.py
"""The wallpaper keeps nothing of a screen that went.

What it did keep was 40 KB for each time a cable was pulled. It runs here as it does on a desktop,
with a thread that counts its areas when the test asks.
"""
import os
import subprocess
import sys

from _rig import REPO, TV, Session, check, done, enter, until

enter(__file__)
COUNTED = """
import gc, sys, threading
sys.path[:0], sys.argv = [sys.argv[1]], sys.argv[1:]
import wall
from gi.repository import GLib

def count():
    gc.collect()
    print(sum(isinstance(o, wall.WallArea) for o in gc.get_objects()), len(wall.WallApp.get_default().areas), flush=True)

def asked():
    for _ in sys.stdin:
        GLib.idle_add(count)

threading.Thread(target=asked, daemon=True).start()
wall.main()
"""
s = Session()
sys.path.insert(0, str(REPO / "lib"))
from digitalis import gpu  # noqa: E402

wall = subprocess.Popen([sys.executable, "-c", COUNTED, str(REPO / "widgets/wall")], env={**os.environ, **gpu.widget_env()},
                        text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def areas() -> list[int]:
    """How many there are, and how many of them are for a screen."""
    wall.stdin.write("\n")
    wall.stdin.flush()
    return [int(n) for n in wall.stdout.readline().split()]


def shown(name: str) -> bool:
    return any(a["namespace"] == "digitalis-wall" for lv in s.json("layers").get(name, {"levels": {}})["levels"].values() for a in lv)


check("the wallpaper is up", until(lambda: shown("eDP-1"), 20))
for _ in range(3):
    s.plug(TV)
    check("it is on the TV too", until(lambda: shown(TV), 10))
    s.unplug(TV)
    check("and has heard that the TV went", until(lambda: areas()[1] == 1, 5))
until(lambda: areas() == [1, 1], 2)
check(f"it has one area, for the panel ({areas()})", areas() == [1, 1])
wall.terminate()
done()
