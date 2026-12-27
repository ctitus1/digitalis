# long, covers: templates/waybar-config.jsonc widgets/bar/ widgets/common/tabs.py config/hypr/scripts/menu.sh config/hypr/scripts/dg.sh
"""A double click on the bar leaves open what it opened, SC leads back to the scratchpad, and a long reading of one's own is cut."""
import json
import struct
import time
from pathlib import Path

from _bar import Bar, enter_bar
from _rig import Pointer, check, done, until

enter_bar(__file__, 120)
OWN = Path.home() / ".config/digitalis/bar.local.json"
OWN.write_text(json.dumps({"custom/long": {"label": "LONG", "interval": 5, "exec": "printf '%*s' 120 '' | tr ' ' m"}}))
BUTTON = 0x110
b = Bar()
b.sound()
b.dg_run("bar", "restart")
b.screen(2048, 900, 1)
p = Pointer()


def words() -> list[tuple[int, int, str]]:
    return [(x, w, t.replace("\u2064", "").replace("\u200b", "").replace("\u2060", "")) for x, w, t in b.texts()]


def place(word: str) -> float | None:
    return next((x + w / 2 for x, w, t in words() if t.startswith(word)), None)


def press(at: float = 0.0) -> None:
    """Click, and say that it was at that time (monotonic) and not now."""
    ms = int((at or time.monotonic()) * 1000)
    for later, down in ((0, 1), (30, 0)):
        p.send(p.p, 2, struct.pack("<III", (ms + later) & 0xffffffff, BUTTON, down))
        p.send(p.p, 4)                                   # a frame
        p.sync()


def clicks(word: str, gap: float) -> None:
    """Click twice. The second says that it was `gap` after the first, however busy the computer is."""
    p.move(place(word), 14)
    time.sleep(0.5)                     # so that the click before is no part of it
    first = time.monotonic()
    press(first)
    time.sleep(gap)
    press(first + gap)


check("a reading of 120 letters shows 40 and a …", until(lambda: any(t.endswith("LONG " + 40 * "m" + "…") for *_, t in words()), 12))
check(f"it comes to rest with the clock and the power button there: {b.fit().get('out')}", b.fitted(2048) and place("⏻") is not None)
b.window("box.kept")
check("no SC while the scratchpad is empty", place("SC") is None)
b.do("movetoworkspacesilent special:scratch,class:box.kept")
check("SC while a window is in it", until(lambda: place("SC") is not None, 4))
over = lambda: any(m["specialWorkspace"]["name"] == "special:scratch" for m in b.json("monitors"))
p.move(place("SC"), 14)
time.sleep(0.1)
press()
check("a click brings it back", until(over, 3))
p.move(1024, 700)
b.do("togglespecialworkspace scratch")
until(lambda: not over(), 3)
clicks("SC", 0.1)
time.sleep(1)
check("a double click leaves it open", over())
b.do("togglespecialworkspace scratch")
b.do("closewindow class:box.kept")
check("SC goes with its last window", until(lambda: place("SC") is None, 6))
check(f"no trouble in the logs ({b.troubles()})", not b.troubles())
done()
