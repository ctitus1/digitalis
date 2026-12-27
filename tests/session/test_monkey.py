# long, covers: config/hypr/ widgets/common/ widgets/menu/ widgets/quick/ widgets/overview/ widgets/hud/
"""Press keys and run commands in any order, faster than a person.

Now and then the session is locked and checked: commands finished, the keyboard free, one of each
resident process, state.json whole, a bar on every screen, nothing in the logs.

`test_monkey.py SEED STEPS` gives another run than the one of tools/check. A failure names its
seed and what came before it.
"""
import json
import random
import sys
import time
from pathlib import Path

from _rig import RESIDENTS, TV, Session, check, done, enter, running, until

enter(__file__, 300)
seed, steps = (int(a) for a in sys.argv[1:] or (3, 45))
R = random.Random(seed)
s = Session({"wall_on": True}, wait=False)
if seed % 3:                                         # else while the login is still at it
    s.up()
windows = []


def window() -> None:
    if len(windows) < 4:
        windows.append(s.window(f"w{len(windows)}"))


def tv() -> None:
    there = s.screens().get(TV)
    if not there:
        s.plug(TV)
    elif not there["disabled"] and there["mirrorOf"] == "none":
        s.unplug(TV)


KEYS = ("super+ ", "super+Escape", "super+shift+t", "super+/", "super+m", "super+v", "super+.", "super+Tab", "super+a", "super+d", "Print",
        "super+shift+s", "super+s", "super+`", "Escape", "super+t", "super+x", "super+z", "super+g", "super+f", "super+shift+Left",
        "super+shift+Right", "super+=", "super+alt+g", "super+q", "a", "super+ctrl+Escape", "super+n", "super+shift+r", "super+p",
        *(f"super+{i}" for i in range(1, 6)), *(f"super+alt+{i}" for i in range(1, 4)))
COMMANDS = ("wall toggle", "wall cycle", "zones toggle", "perf toggle", "fx off", "idle apply", "idle lock 10m", "brightness dim 15", "brightness restore",
            *(f"display {m}" for m in ("mirror", "extend", "external", "panel", "next")),
            *(f"quick {p}" for p in ("display", "network", "power", "calendar", "system", "ai", "media")),
            *(f"{x} restart" for x in ("osd", "modal", "hud", "menus", "overview", "shot", "thaw", "wall")))
ACTS = {**{k: lambda k=k: s.keys.press(k) for k in KEYS}, **{c: lambda c=c: s.dg_start(*c.split()) for c in COMMANDS},
        "a window": window, "the second screen": tv}


def wrong() -> list[str]:
    bad = []
    if not until(lambda: not s.commands(), 12):
        bad.append(f"still at it: {s.commands()}")
    s.keys.press("Escape")
    time.sleep(0.1)
    s.keys.press("Escape")
    if not s.modal(False, 1.5):
        s.keys.press("super+ctrl+Escape")            # a picker that Esc takes a step back in
        if not s.modal(False):
            bad.append("the keyboard is held")
    want = set(RESIDENTS)
    try:
        st = json.loads((Path.home() / ".config/digitalis/state.json").read_text())
        want -= {n for n, key in (("wall", "wall_on"), ("zones", "zones")) if not st.get(key, True)}
    except ValueError as e:
        bad.append(f"state.json: {e}")
    counts = lambda: {n: c for n, w in RESIDENTS.items() if (c := len(running(*w))) != (n in want)}
    if not until(lambda: not counts(), 8):
        bad.append(f"how many: {counts()}")
    bad += [x for x in s.troubles() if "Traceback" in x]

    def bare() -> list[str]:
        layers = s.json("layers")
        return [m["name"] for m in s.json("monitors")
                if not any(x["namespace"] == "waybar" for lv in layers.get(m["name"], {"levels": {}})["levels"].values() for x in lv)]
    if not until(lambda: not bare(), 4) or not s.json("monitors"):
        bad.append(f"no bar on {bare()} in {st.get('display')}: {[(m['name'], m['disabled'], m['mirrorOf']) for m in s.json('monitors all')]}")
    if s.ask("configerrors").strip() not in ("", "no errors"):
        bad.append(s.ask("configerrors"))
    return bad


did: list[str] = []
for i in range(1, steps + 1):
    did.append(R.choice(sorted(ACTS)))
    ACTS[did[-1]]()
    time.sleep(R.choice((0, 0, 0.02, 0.05, 0.15, 0.4)))
    if i % 15 == 0:
        if R.random() < 0.5:
            check(f"seed {seed}: locks and opens after {did[-6:]}", s.lock() and s.unlock())
        bad = wrong()
        if not check(f"seed {seed}, {i} steps" + (f": {bad} after {did[-16:]}" if bad else ""), not bad):
            break
done()
