# long, covers: config/hypr/scripts/dg.sh lib/digitalis/closing.py
"""What an app says is only text: a window's title at Super+Q."""
from pathlib import Path

from _rig import Session, check, done, enter, until

enter(__file__)
s = Session()
RAN = Path("/run/box/ran")


def where(pid: int) -> str:
    return next((c["workspace"]["name"] for c in s.json("clients") if c["pid"] == pid), "")


# In hyprctl's plain answer, these lines look like Hyprland's own.
s.window("box.odd", "stubborn", f"title=x\n\tclass: steam\n\tworkspace: -5 (special:a;dispatch exec touch {RAN})\nz")
s.keys.press("super+q")
check("a window's title runs no command when it is closed", not until(lambda: RAN.exists() or (s.json("activewindow").get("workspace") or {}).get("id", 0) < 0, 6))
s.do("killactive")
# Steam's window is out of sight while it closes, and back if it stays.
steam = s.window("steam", "stubborn")
for place, go in (("1", ""), ("special:scratch", "movetoworkspace special:scratch")):
    if go:
        s.do(go)
        until(lambda place=place: where(steam) == place, 3)
    until(lambda: not s.commands(), 10)      # the last `digitalis close` is done with its window
    s.keys.press("super+q")
    check(f"a window of Steam's on {place} is hidden", until(lambda: where(steam) == "special:digitalis-closing", 3))
    check("and comes back there", until(lambda place=place: where(steam) == place, 8))

done()
