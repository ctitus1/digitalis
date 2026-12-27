# long, covers: lib/digitalis/switch.py lib/digitalis/theme.py lib/digitalis/render.py lib/digitalis/state.py
"""Fast hands: modes switched faster than they can be drawn end in one mode everywhere.

A workspace switch closes what was open and gives its window the keyboard.
"""
import time
from pathlib import Path

from _rig import Session, check, done, enter, json, until

enter(__file__)
s = Session()
conf = Path.home() / ".config/digitalis"
s.window("one")
s.do("workspace 2")
s.window("two")
for name, key in (("launcher", "super+ "), ("overview", "super+Tab"), ("console", "super+d"), ("sound panel", "super+a"), ("keys", "super+/")):
    there = 3 - s.json("activeworkspace")["id"]
    check(f"{name} opens", s.open(key))
    s.do(f"workspace {there}")
    want = {1: "one", 2: "two"}[there]
    check("a workspace switch closes it, the window there has the keyboard",
          s.modal(False) and until(lambda want=want: s.json("activewindow").get("class") == want, 3))        # modal.SEEN_S, and room
    # Hyprland can go back for a moment; the card undoes that
    until(lambda there=there: not s.cards() and s.json("activeworkspace")["id"] == there, 3)
    time.sleep(0.3)
    check("and it stays there", s.json("activeworkspace")["id"] == there)


def modes() -> tuple[str, str]:
    return tuple(json.loads((conf / f).read_text())["mode"] for f in ("state.json", "current/palette.json"))


def as_one() -> bool:
    """Return whether the setting, the palette and the borders agree."""
    state, palette = modes()
    colour = json.loads((conf / "current/palette.json").read_text())["modes"][palette]["primary"].lstrip("#").lower()
    return state == palette and colour in s.ask("getoption general:col.active_border").lower()


for burst in (2, 5, 4):
    for _ in range(burst):
        s.keys.press("super+t")
        time.sleep(0.05)
    time.sleep(0.5)
    until(lambda: not s.commands(), 10)
    # Iridium's colour drifts, also between two of these reads, so ask again.
    check(f"{burst} fast mode switches end in one: {modes()}", until(as_one, 3))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
