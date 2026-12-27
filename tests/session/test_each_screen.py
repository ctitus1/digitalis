# long, covers: lib/digitalis/display.py widgets/screens/
"""Three screens with settings of their own: one mirrors any other, sizes and places differ, and unplugging is safe."""
from _rig import PANEL, TV, Session, check, done, enter, until

enter(__file__)
s = Session({"wall_on": True})
DESK = "DP-9"


def screens() -> dict[str, dict]:
    return {m["name"]: m for m in s.json("monitors all")}


def bars() -> dict[str, int]:
    layers = s.json("layers")
    return {m["name"]: n for m in s.json("monitors")
            if (n := sum(x["namespace"] == "waybar" for lv in layers.get(m["name"], {"levels": {}})["levels"].values() for x in lv))}


def shows(name: str) -> str:
    """The name of the screen whose picture this one shows, its own included."""
    all_ = screens()
    of = str(all_[name].get("mirrorOf"))
    return next((n for n, m in all_.items() if str(m["id"]) == of), name) if of not in ("none", "") else name


def run(*args: str) -> None:
    r = s.dg_run("display", "screen", *args)
    check(f"display screen {' '.join(args)}: {(r.stdout + r.stderr).strip()}", r.returncode == 0)


s.plug(TV)
s.plug(DESK)
check("three screens, each with a bar", until(lambda: bars() == {PANEL: 1, TV: 1, DESK: 1}, 10))
run(TV, "res", "1280x720@60", "at", "2048x0")
run(DESK, "res", "2560x1440@60", "scale", "1.25", "at", "0x1280")
check("each has its size, scale and place", until(lambda: [(m["width"], m["scale"], m["x"], m["y"]) for m in (screens()[TV], screens()[DESK])]
                                                  == [(1280, 1.0, 2048, 0), (2560, 1.25, 0, 1280)], 5))
run(TV, "mirror", DESK)
check(f"the TV shows the desk's screen, not the panel's ({shows(TV)})", until(lambda: shows(TV) == DESK and shows(DESK) == DESK, 5))
check("and has no bar of its own", until(lambda: bars() == {PANEL: 1, DESK: 1}, 10))
run(DESK, "mirror", PANEL)
check("a mirror of a mirror shows the same as that one", until(lambda: shows(TV) == PANEL == shows(DESK), 5))
run(TV, "extend", "turn", "90")
check("out of the mirror and turned, with a bar", until(lambda: shows(TV) == TV and screens()[TV]["transform"] == 1 and bars() == {PANEL: 1, TV: 1}, 20))
run(TV, "mirror", DESK)
run(TV, "mirror", PANEL)
run(TV, "extend", "turn", "90")
check("from one mirror to another and back out", until(lambda: shows(TV) == TV and screens()[TV]["transform"] == 1, 5))
run(PANEL, "off")
check("the panel off", until(lambda: screens()[PANEL]["disabled"], 5))
s.unplug(TV)
s.unplug(DESK)
check("everything unplugged: the panel is back, with its bar", until(lambda: bars() == {PANEL: 1}, 20))
s.plug(TV)
check("the TV comes back as it was", until(lambda: TV in screens() and screens()[TV]["transform"] == 1 and screens()[TV]["width"] == 1280, 5))
s.dg_run("display", "extend")
check("Super+P's choice is for all again", until(lambda: not screens()[PANEL]["disabled"] and bars() == {PANEL: 1, TV: 1}, 20))
# A pointer of 48 needs a picture of 96 pixels at 125 %, and a theme with those.
s.unplug(TV)
large = lambda: (s.dg / "cursor.shown").read_text().split()[1].endswith("-large")
run(PANEL, "scale", "1")
s.dg_run("pointer", "48")
check("the usual pointers do at 100 %", until(lambda: "48" in (s.dg / "cursor.shown").read_text().split(), 10) and not large())
run(PANEL, "scale", "1.25")
check("the large ones come with the scale", until(large, 15))
run(PANEL, "scale", "1")
check("and go with it", until(lambda: not large(), 15))
s.dg_run("pointer", "default")
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
