# long, covers: widgets/common/modal.py widgets/menu/
"""A workspace is switched back to while a closing menu hands the keyboard over.

The hand-over looks for the window in front and then focuses it. Hyprland can take a second in
between, and this test makes that time long. The focus must not reach the window of the workspace
just left, which would bring that one back.
"""
from pathlib import Path

from _rig import PANEL, TV, Session, check, done, enter, time, until

MODAL = "widgets/common/modal.py"
enter(__file__, writable=(MODAL,))
gap, slow = Path("/tmp/in-the-gap"), Path("/tmp/slow")
lib = Path.home() / "digitalis" / MODAL
text, call = lib.read_text(), "def focus_in_front(addr: str) -> None:\n"
assert text.count(call) == 1
lib.write_text(text.replace(call, f'{call}    if os.path.exists("{slow}"):\n        open("{gap}", "w").close()\n        time.sleep(0.25)\n'))
s = Session()
s.window("one")
s.do("workspace 2")
s.window("two")


def here() -> tuple:
    return s.json("activeworkspace")["id"], s.json("activewindow").get("class")


slow.touch()
for name, key in (("the overview", "super+Tab"), ("the launcher", "super+ "), ("a bar panel", "super+a")) * 2:
    was = here()
    check(f"{name} opens", s.open(key))
    gap.unlink(missing_ok=True)
    s.do(f"workspace {3 - was[0]}")
    if name == "a bar panel":                        # it stays up when the workspace changes
        s.keys.press("Escape")
    check("the keyboard is handed over", until(gap.exists, 3))
    s.do(f"workspace {was[0]}")
    until(lambda: not s.cards(), 3)
    time.sleep(0.4)
    check(f"{name}: switched back in that moment, it stays {was} {here()}", here() == was)

# on to another screen in that moment, not back
s.plug(TV)
s.do(f"focusmonitor {TV}")
s.do("workspace 5")
s.window("five")
for name, key in (("the launcher", "super+ "), ("a bar panel", "super+a")):
    s.do(f"focusmonitor {PANEL}")
    until(lambda: here()[1] in ("one", "two"), 2)
    was = here()
    s.open(key)
    gap.unlink(missing_ok=True)
    s.do(f"workspace {3 - was[0]}")
    if name == "a bar panel":
        s.keys.press("Escape")
    until(gap.exists, 3)
    s.do(f"focusmonitor {TV}")
    until(lambda: not s.cards(), 3)
    time.sleep(0.4)
    check(f"{name}: on another screen in that moment, you stay there {here()}", here() == (5, "five"))
done()
