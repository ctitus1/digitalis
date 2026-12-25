# long, covers: config/hypr/binds.conf widgets/common/layout.py
"""Every built-in shortcut has a key that works on a Swiss, German and French keyboard, where / [ ] = . or the digits need Shift."""
from pathlib import Path

from _rig import Session, check, done, enter, until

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
    check(f"{name}: the tiles are uneven", until(lambda: width() != even, 3))
    s.keys.press("super+ctrl+e")
    check(f"{name}: super+ctrl+e evens them out", until(lambda: width() == even, 4))
    s.keys.press("super+3")
    check(f"{name}: super+3 goes to workspace 3", until(lambda: workspace() == 3, 3))
    s.keys.press("super+1")
    check(f"{name}: and super+1 back", until(lambda: workspace() == 1, 3))
check(f"no trouble in the logs: {s.troubles()}", not s.troubles())
done()
