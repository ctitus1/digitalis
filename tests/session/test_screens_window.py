# long, covers: lib/digitalis/display.py widgets/screens/ widgets/quick/panels/screenmap.py widgets/common/arrange.py
"""The Screens window with the pointer and its buttons: drag, APPLY, KEEP and GO BACK, and what comes back when it dies."""
import json
import os
import signal
import subprocess
import time
from pathlib import Path

from _rig import DG, PANEL, TV, Pointer, Session, check, done, enter, until

enter(__file__)
import gi  # noqa: E402

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

s = Session({"wall_on": False})
mouse = Pointer()                                    # before the window opens (Pointer)


def shown() -> dict[str, tuple]:
    return {m["name"]: (m["x"], m["y"], m["transform"], str(m["mirrorOf"]) not in ("none", ""), m["disabled"]) for m in s.json("monitors all")}


def window() -> dict | None:
    return next((c for c in s.json("clients") if c["class"] == "digitalis.screens"), None)


def find(name: str, node=None):
    """The control of that name in the window, or None. A list that says how many it has can be shorter by now."""
    try:
        if node is None:
            desk = Atspi.get_desktop(0)
            desk.clear_cache()                       # or a button keeps the state it had
            apps = [desk.get_child_at_index(i) for i in range(desk.get_child_count())]
            return next((hit for a in apps if a and a.get_name() == "digitalis.screens" and (hit := find(name, a))), None)
        if node.get_name() == name and node.get_role() != Atspi.Role.LABEL:
            return node
        for i in range(node.get_child_count()):
            if (kid := node.get_child_at_index(i)) and (hit := find(name, kid)):
                return hit
    except GLib.Error:
        pass
    return None


def press(name: str) -> None:
    b = until(lambda: (n := find(name)) and n.get_state_set().contains(Atspi.StateType.SENSITIVE) and n, 5)
    check(f"{name} is there to press", bool(b))
    if b:
        b.get_action_iface().do_action(0)


def open_it() -> None:
    s.do(f"focusmonitor {PANEL}")
    s.dg_run("display", "open", TV)
    check("the window opens", bool(until(lambda: window() and find("APPLY"), 10)))


def on_map(picked: str, w: int, h: int, least: int):
    """Return where a place on the desktop is on the map. It draws w x h in the middle, at one scale (ScreenMap.fit)."""
    wx, wy = window()["at"]
    r = until(lambda: find(f"Arrangement of the screens. Selected: {picked}"), 5).get_component_iface().get_extents(Atspi.CoordType.WINDOW)
    k = min((r.width - 80) / w, (r.height - 80) / h, r.height * 0.62 / least)
    left, top = wx + r.x + (r.width - w * k) / 2, wy + r.y + (r.height - h * k) / 2
    return lambda x, y: (left + x * k, top + y * k)


def applying() -> bool:
    return bool(subprocess.run(["pgrep", "-f", "display apply"], capture_output=True).stdout)


s.plug(TV)
start = shown()
open_it()
check("it is as large as its rule says", window()["size"] == [880, 654])

at = on_map(TV, 3968, 1280, 1080)                                    # side by side: 2048x1280 and 1920x1080
mouse.drag(at(3008, 540), at(2000, 0), at(970, -500))            # by its middle, to 10 px right of the panel's edge
press("APPLY")
check("dragged over the panel, the TV is above it, level with its edge", until(lambda: shown()[TV][:2] == (0, 0) and shown()[PANEL][:2] == (0, 1080), 5))
press("KEEP")
check("kept, and nothing waits any more", until(lambda: not applying(), 5) and shown()[PANEL][:2] == (0, 1080))
placed = shown()

press("DUPLICATE")
press("APPLY")
check("the TV mirrors", until(lambda: shown()[TV][3], 5))
press("GO BACK")
check("and is back where it was", until(lambda: shown() == placed, 8))

until(lambda: find("90°"), 5)
press("90°")
press("RESET")
check("RESET changes nothing on the screens", until(lambda: not find("RESET"), 3) and shown() == placed)

press("90°")
press("APPLY")
check("the TV is turned", until(lambda: shown()[TV][2] == 1, 5))
s.do("closewindow class:digitalis.screens")
check("the window is closed, so nobody can keep it: it goes back", until(lambda: window() is None and shown() == placed, 8))

open_it()
mouse.click(*on_map(TV, 2048, 2360, 1080)(1000, 2000))            # the panel, below the TV
check("a click on the map picks that screen", until(lambda: find("Arrangement of the screens. Selected: Built-in screen"), 5))
press("OFF")
press("APPLY")
check("the panel is off", until(lambda: shown()[PANEL][4], 5))
os.kill(window()["pid"], signal.SIGKILL)
check("the window died: the panel is on again", until(lambda: shown() == placed, 8))

p = subprocess.Popen([DG, "display", "apply", "2"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=s.env())
p.stdin.write(json.dumps({TV: {"as": "off"}}) + "\n")
p.stdin.flush()
check("switched off", until(lambda: shown()[TV][4], 5))
check("and nobody answers: on again by itself", until(lambda: shown() == placed, 6) and p.wait(3) == 0)

s.dg_run("display", "extend")
s.unplug(TV)
check("alone, at the corner", until(lambda: shown() == {PANEL: start[PANEL]}, 8))
log = (Path(os.environ["XDG_RUNTIME_DIR"]) / "digitalis/screens.log").read_text()
check(f"the window said nothing wrong ({log[-400:]!r})", "Error" not in log and "CRITICAL" not in log)
time.sleep(0.2)
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
