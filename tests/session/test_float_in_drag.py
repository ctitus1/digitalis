# long, covers: widgets/zones/zones.py widgets/zones/place.py
"""Super+G in the middle of a Super drag leaves the window with its title bar in reach."""
import os
import time

from _rig import SLOW, Pointer, Session, check, done, enter, until

enter(__file__)
s = Session(screen="1920x1080@1")
mouse = Pointer()
LEFT = 0x110
GAP = 10                                             # between the bar and a tile's frame


def button(down: bool) -> None:
    mouse.say(2, LEFT, down)


def floating() -> list[dict]:
    return [c for c in s.json("clients") if c["floating"]]


def in_reach() -> bool:
    return all(c["at"][1] >= top and c["at"][1] + c["size"][1] <= 1080 for c in floating())


for pause in (0, .05, .3):                           # what the key interrupts differs from time to time
    pids = [s.window("a"), s.window("b")]
    until(lambda: len(s.json("clients")) == 2)
    # The highest that a content may be: lower with a title bar, where the plugin for them is there.
    top = min(c["at"][1] for c in s.json("clients")) - GAP
    mouse.move(1400, 300)
    s.keys.key("super", True)
    button(True)
    for i in range(12):
        mouse.move(1400 - 60 * i, 300 + 10 * i)
        time.sleep(0.03)
    s.keys.press("g")
    time.sleep(pause)
    for i in range(8):
        mouse.move(740 - 30 * i, 420)
        time.sleep(0.03)
    button(False)
    s.keys.key("super", False)
    was = [(c["at"], c["size"]) for c in s.json("clients")]
    ok = until(in_reach, SLOW)
    time.sleep(0.4)                                  # nothing moves it away again
    check(f"dropped {pause} s after the key: in reach ({was} -> {[(c['at'], c['size']) for c in floating()]})", ok and in_reach())
    for p in pids:
        os.kill(p, 15)
    until(lambda: not s.json("clients"))
check(f"nothing wrong in the logs {s.troubles()}", not s.troubles())
done()
