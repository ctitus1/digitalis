# long, covers: widgets/overview/ widgets/common/modal.py widgets/quick/panels/app.py config/hypr/binds.conf
"""A workspace switch with the overview, a menu, the console or a bar panel open closes it and stays.

So does a switch straight back while the overview closes, and one to an empty workspace.
"""
from _rig import Session, check, done, enter, time, until

enter(__file__, seconds=180)
s = Session()
s.window("one")
s.do("workspace 2")
s.window("two")


def here() -> int:
    return s.json("activeworkspace")["id"]


for gap in (0.1, 0.4) * 2:               # within 50 ms Hyprland can miss the second, 1 in 16
    was = here()
    check("the overview opens", s.open("super+Tab"))
    s.do(f"workspace {3 - was}")
    s.modal(False)
    time.sleep(gap)
    s.do(f"workspace {was}")
    until(lambda: not s.cards(), 2)
    time.sleep(0.4)
    check(f"there, and back {gap} s later: it stays", here() == was)
    check("the window there has the keyboard", s.json("activewindow").get("class") == {1: "one", 2: "two"}[was])
for to in (2, 5, 1, 6, 5, 2):
    if here() == to:
        continue
    s.open("super+Tab")
    s.do(f"workspace {to}")
    until(lambda: not s.cards(), 2)
    time.sleep(0.4)
    check(f"to workspace {to}: it stays", here() == to)
# the release waits for a frame with ON_DEMAND, which a slow GPU has late
for name, key in (("launcher", "super+ "), ("console", "super+d"), ("sound panel", "super+a")):
    for to in (5, 1):
        s.open(key)
        s.do(f"workspace {to}")
        until(lambda: not s.cards(), 4)
        time.sleep(0.4)
        check(f"from the {name} to workspace {to}: it stays", here() == to)
done()
