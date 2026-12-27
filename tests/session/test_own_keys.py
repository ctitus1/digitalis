# long, covers: widgets/common/modal.py config/hypr/binds.conf config/hypr/scripts/hwkeys.sh widgets/zones/tiles.py
"""Shortcuts in local.conf work where the built-in ones do.

Also while the focus is on a window out of sight (the submap `void`), and a submap of the user's own stays.
The wheel goes the way the cheat sheet says, and a right click on the wallpaper opens the menu.
"""
import time
from pathlib import Path

from _rig import Pointer, Session, check, done, enter, until

enter(__file__)
own = Path.home() / ".config/hypr/local.conf"
own.write_text(own.read_text() + """
unbind = SUPER, T
bindd = SUPER, T, terminal, exec, echo t >> /run/box/keys
bind = SUPER, Y, exec, echo 'a; b' "##1" >> /run/box/keys
bindd = SUPER CTRL, Q, close it, exec, echo hyprctl dispatch killactive
binddu = SUPER, U, mine in menus, exec, echo u >> /run/box/keys
unbind = SUPER, code:12
bind = SUPER, R, submap, own
submap = own
bind = , Escape, submap, reset
submap = reset
""")
keys = Path("/run/box/keys")
typed = lambda: keys.read_text().split("\n")[:-1] if keys.exists() else []

s = Session()


def void() -> bool:
    """Leave the focus on the terminal of a drop-down that has closed, with the pointer on the bar."""
    s.do("movecursor 900 10")
    s.keys.press("super+`")
    until(lambda: any(m["specialWorkspace"]["name"] for m in s.json("monitors")) and s.json("activewindow").get("class") == "digitalis.dropdown", 8)
    s.do("movecursor 901 10")
    s.keys.press("super+`")
    return until(lambda: s.submap() == "void", 4)


def press(key: str, want: str, times: int = 1) -> None:
    before = typed()
    s.keys.press(key)
    until(lambda: len(typed()) >= len(before) + times, 2)
    until(lambda: False, 0.2)                      # a second run would come now
    check(f"{key} in {s.submap()}: {typed()[len(before):]}", typed()[len(before):] == [want] * times)


check(f"no errors: {s.ask('configerrors').strip()}", not s.ask("configerrors").strip())
press("super+t", "t")
check("the focus is left on a window out of sight", void())
copies = [b for b in s.json("binds") if b["submap"] == "void"]
check("no copy of a key that closes or moves a window", not [b for b in copies if "killactive" in b["arg"] or " close" in b["arg"] or " snap" in b["arg"] or " take" in b["arg"]])
check("nor of one that was taken off", not [b for b in copies if b["keycode"] == 12])
for key, want in (("super+t", "t"), ("super+y", "a; b #1"), ("super+u", "u")):
    press(key, want)
copied = lambda: s.submap() == "void" and any(b["submap"] == "void" and b["key"] == "T" for b in s.json("binds"))
check("still there after a reload", s.ask("reload") == "ok" and until(copied, 3))
press("super+t", "t")
once = [(b["modmask"], b["key"], b["keycode"], b["dispatcher"], b["arg"]) for b in s.json("binds") if b["submap"] == "void"]
check("each copy once", len(once) == len(set(once)))
s.keys.press("super+2")
check("a workspace key works too", until(lambda: s.json("activeworkspace")["id"] == 2, 2))
s.window()
check("and a window ends it", until(lambda: s.submap() == "default", 3))

s.open("super+shift+t")
before = len(typed())
s.keys.press("super+t")
press("super+u", "u")
check(f"one without u waits for the menu to close: {typed()[before:]}", typed()[before:] == ["u"])
s.keys.press("Escape")
s.modal(False)

s.keys.press("super+r")
check("a submap of one's own", until(lambda: s.submap() == "own", 2))
s.window("box.other")
until(lambda: False, 0.5)                          # the watcher has seen the window by now
check("stays when a window opens", s.submap() == "own")
s.open("super")
s.keys.press("Escape")
check("comes back when a menu over it closes", until(lambda: s.submap() == "own", 3))
s.keys.press("Escape")
check("and ends as it says", until(lambda: s.submap() == "default", 2))
s.open("super")
s.keys.press("Escape")
check("and not after the next menu", s.modal(False) and s.submap() == "default")

own.write_text(own.read_text() + "submap = left_open\nbind = , Escape, submap, reset\n")
for _ in range(2):
    s.ask("reload")
press("super+t", "t")
check("a submap without its end takes no shortcut with it", not [b for b in s.json("binds") if b["submap"] == "left_open" and b["key"] != "Escape"])

mouse, zoom = Pointer(), lambda: s.json("getoption cursor:zoom_factor")["float"]
for c in s.json("clients"):
    s.do(f"closewindow address:{c['address']}")
until(lambda: not s.json("clients"), 5)


def turn(notches: int, *mods: str) -> None:
    for m in mods:
        s.keys.key(m, True)
    mouse.wheel(notches)
    for m in reversed(mods):
        s.keys.key(m, False)


def right_click(x: float, y: float, menu: bool) -> bool:
    """Return whether a right click there opens the Digitalis menu, or doesn't, as `menu` says."""
    mouse.move(x, y)
    mouse.say(2, 0x111, 1)
    mouse.say(2, 0x111, 0)
    came = until(lambda: s.submap() == "modal", 3 if menu else 0.7)
    if came:
        s.keys.press("Escape")
        s.modal(False)
    return bool(came) == menu


mouse.move(700, 500)
turn(-1, "super", "alt")
check("the wheel turned up zooms in", until(lambda: zoom() > 1.2, 3))
# Hyprland leaves out a notch within 0.3 s of the last (binds:scroll_event_delay).
time.sleep(0.35)
turn(1, "super", "alt")
check("and down goes back", until(lambda: zoom() == 1, 3))
check("a right click on the wallpaper opens the menu", right_click(700, 500, True))
s.window("box.left")
s.window("box.right")
left = min(s.json("clients"), key=lambda c: c["at"][0])
edge = left["at"][0] + left["size"][0]
check("one on a window doesn't", right_click(edge - 200, 500, False))
check("nor one in the gap between two", right_click(edge + 5, 500, False))
here = s.json("activeworkspace")["id"]
s.do(f"workspace {here + 1}")
turn(-1, "super")
check("the wheel turned up goes to the workspace before", until(lambda: s.json("activeworkspace")["id"] == here, 3))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
