# long, covers: config/hypr/binds.conf config/hypr/scripts/hwkeys.sh widgets/common/layout.py widgets/osd/osd.py widgets/common/tabs.py templates/hypr-env.conf
"""Every built-in shortcut has a key that works on a Swiss, German and French keyboard, where / [ ] = . or the digits need Shift.

With several layouts a key goes to the next one, and the bar shows which one is on. A dead key makes its accent in a GTK 4 program.
"""
import json
import os
from pathlib import Path

from _rig import PANEL, SLOW, Keyboard, Session, check, done, enter, until

enter(__file__, 120)
own = Path.home() / ".config/hypr/local.conf"
base = own.read_text()
s = Session()
s.window("one")
s.window("two")
until(lambda: len(s.json("clients")) == 2)
width = lambda: sorted(c["size"][0] for c in s.json("clients"))
workspace = lambda: s.json("activeworkspace")["id"]
even = width()

for name in ("ch", "de", "fr"):
    own.write_text(f"{base}\ninput {{\n  kb_layout = {name}\n}}\n")
    s.ask("reload")
    check(f"{name} is the layout", until(lambda name=name: s.json("getoption input:kb_layout")["str"] == name, 4))
    for key, card in (("super+F1", "keys"), ("super+shift+e", "emoji")):
        s.open(key)
        check(f"{name}: {key} opens {card}", until(lambda: "digitalis-menu" in s.cards(), 4))
        s.keys.press("Escape")
        s.modal(False)
        until(lambda: "digitalis-menu" not in s.cards(), 4)
    s.do("resizeactive 200 0")
    check(f"{name}: the tiles are uneven", until(lambda: width() != even, SLOW))
    s.keys.press("super+ctrl+e")
    check(f"{name}: super+ctrl+e evens them out", until(lambda: width() == even, SLOW))
    s.keys.press("super+3")
    check(f"{name}: super+3 goes to workspace 3", until(lambda: workspace() == 3, SLOW))
    s.keys.press("super+1")
    check(f"{name}: and super+1 back", until(lambda: workspace() == 1, SLOW))


def on_bar() -> str:
    """Return which layout the bar shows, without its markup, or "" for none."""
    text = json.loads((Path(os.environ["XDG_RUNTIME_DIR"]) / f"digitalis/ws/{PANEL}/layout").read_text())["text"]
    return text.partition("</span>")[0].partition(">")[2]


check("the bar has no room for the only layout", on_bar() == "")
own.write_text(f"{base}\ninput {{\n  kb_layout = de,us,il\n}}\n")
s.ask("reload")
until(lambda: s.json("getoption input:kb_layout")["str"] == "de,us,il", 4)
s.keys = keys = Keyboard("de,us,il")               # one from before keeps its layout
main = lambda: next(k for k in s.json("devices")["keyboards"] if k["main"])


def next_layout(want: str) -> None:
    n = main()["active_layout_index"]
    for k in ("super", "shift", " "):
        keys.key(k, True)
    check(f"super+shift+space: {want}", until(lambda: main()["active_keymap"] == want, 4))
    check("and so does the bar", until(lambda: on_bar() == {"English (US)": "US", "Hebrew": "IL", "German": "DE"}[want], 4))
    keys.group = (n + 1) % 3
    for k in (" ", "shift", "super"):
        keys.key(k, False)


keys.press("shift")                                  # Hyprland's main keyboard is the one used last
for want in ("English (US)", "Hebrew", "German"):
    next_layout(want)
s.open("super")
for key in ("c", "a", "f", "=", "e"):
    keys.press(key)
check("´ and e make é in the launcher", until(lambda: s.card()["query"] == "café", 4))
keys.press("Escape")
check(f"no trouble in the logs: {s.troubles()}", not s.troubles())
done()
