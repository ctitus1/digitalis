# long, covers: widgets/common/modal.py config/hypr/binds.conf
"""Shortcuts in local.conf work where the built-in ones do.

Also while the focus is on a window out of sight (the submap `void`), and a submap of the user's own stays.
"""
from pathlib import Path

from _rig import Session, check, done, enter, until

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
check("no copy of a key that closes a window", not [b for b in copies if "killactive" in b["arg"] or " close" in b["arg"] or " snap" in b["arg"]])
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
s.keys.press("Escape")
check("and ends as it says", until(lambda: s.submap() == "default", 2))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
