# long, covers: lib/digitalis/display.py
"""The second screen's cable is pulled and plugged in: the window in use stays in view."""
import subprocess
import sys
import time
from pathlib import Path

from _rig import PANEL, TV, Session, check, done, enter, until

enter(__file__, seconds=150)
s = Session()


def window(cls: str) -> None:
    subprocess.Popen([sys.executable, str(Path(__file__).with_name("_plain.py")), cls])
    if not until(lambda: s.json("activewindow").get("class") == cls, 20):
        raise SystemExit(f"no window {cls}")


def view() -> tuple:
    """What each screen shows, and the window with the focus."""
    return {m["name"]: m["activeWorkspace"]["id"] for m in s.json("monitors")}, s.json("activewindow").get("class")


def comes(what: str, want: tuple) -> None:
    """Check that it comes to this view and stays so. The session's watch acts 0.1 s after a change."""
    def now() -> bool:
        if view() != want:
            return False
        time.sleep(0.8)
        return view() == want
    ok = bool(until(now, 8))
    check(f"{what} {view()}", ok)


window("left")
s.plug(TV)
until(lambda: TV in view()[0])
s.do(f"focusmonitor {TV}")
window("work")
both, alone = ({PANEL: 1, TV: 2}, "work"), ({PANEL: 2}, "work")
comes("a window on each screen, the focus on the TV's", both)
s.unplug(TV)
comes("the cable pulled: the panel shows the window in use", alone)
s.plug(TV)
comes("plugged in again: it is on the TV, and the panel shows its own workspace", both)
for _ in range(3):
    s.unplug(TV)
    time.sleep(0.15)
    s.plug(TV)
    time.sleep(0.15)
comes("after a cable that flickers as well", both)
s.unplug(TV)
time.sleep(0.15)
s.plug(TV)
time.sleep(0.15)
s.unplug(TV)
comes("and if it stays out", alone)
s.do("workspace 1")
comes("on another workspace", ({PANEL: 1}, "left"))
s.plug(TV)
comes("who went elsewhere meanwhile stays there", ({PANEL: 1, TV: 2}, "left"))
s.unplug(TV)
comes("and a window in use on the panel stays in view", ({PANEL: 1}, "left"))
s.plug(TV)
until(lambda: TV in view()[0])

s.do("focuswindow class:work")
s.do("movetoworkspacesilent special:scratch,class:left")
s.do("togglespecialworkspace scratch")
over = lambda: [m["specialWorkspace"]["name"] for m in s.json("monitors")]
check("the scratchpad open on the TV", until(lambda: "special:scratch" in over()))
comes("with its window in use", ({PANEL: 1, TV: 2}, "left"))
s.unplug(TV)
check(f"is open on the panel {over(), view()}", until(lambda: over() == ["special:scratch"] and view() == ({PANEL: 2}, "left"), 8))
s.do("togglespecialworkspace scratch")
comes("put away", ({PANEL: 2}, "work"))
s.plug(TV)
comes("and plugged in again, with the panel on its own workspace", both)
s.do("movetoworkspacesilent 1,class:left")

s.dg_run("display", "external")
comes("SECOND SCREEN ONLY", ({TV: 2}, "work"))
s.unplug(TV)
comes("pulled: the panel comes on with the window in use", alone)
s.dg_run("display", "extend")
s.plug(TV)
comes("back on EXTEND", both)

check("locked", s.lock())
s.unplug(TV)
time.sleep(1)
check("pulled while it is locked: it stays locked", s.locked())
check("and after the password", s.unlock())
comes("the window in use is there", alone)
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
