# long, covers: config/hypr/scripts/dg.sh widgets/zones/zones.py widgets/zones/tiles.py widgets/zones/edges.py widgets/menu/menu.py
"""A window on the scratchpad comes back by the launcher, and a click beside it puts it away again. The key that sent it there brings it back."""
import shutil
import subprocess

from _rig import SLOW, Pointer, Session, check, done, enter, skip, time, until

if not shutil.which("nautilus"):
    skip("no nautilus")
enter(__file__, seconds=120)
s = Session()
mouse = Pointer()
front = lambda: s.json("activewindow").get("class")
over = lambda: s.json("monitors")[0]["specialWorkspace"]["name"]
files = lambda: [c for c in s.json("clients") if c["class"] == "org.gnome.Nautilus"]


def click(x: float, y: float) -> None:
    """Go there as a hand does, and press. The strips of edges.py need a look or two to notice a pointer."""
    for i in range(12):
        mouse.move(960 + (x - 960) * i / 11, 540 + (y - 540) * i / 11)
        time.sleep(0.02)
    mouse.click(x, y)


subprocess.Popen(["kitty", "--class", "behind", "sleep", "1000"], stderr=subprocess.DEVNULL)
check("a window", until(lambda: front() == "behind", 20))
subprocess.Popen(["nautilus", "/"], stderr=subprocess.DEVNULL)
check("and Files", until(lambda: front() == "org.gnome.Nautilus", 30))
s.do("movetoworkspacesilent special:scratch")
check("out of sight", until(lambda: front() == "behind", SLOW) and not over())
s.open("super+ ")
for ch in "files":
    s.keys.press(ch)
until(lambda: s.card().get("selected") == "Files", SLOW)
s.keys.press("Return")
check("the launcher shows the window there is", until(lambda: over() == "special:scratch" and front() == "org.gnome.Nautilus", SLOW))
check(f"and opens no other {len(files())}", len(files()) == 1)
s.modal(False)
(x, y), (w, h) = files()[0]["at"], files()[0]["size"]
click(x + w / 2, y + h - 60)
check("a click in it leaves it", not until(lambda: not over(), 0.6))
s.keys.press("Escape")
check("and so does Esc, which is the program's", not until(lambda: not over(), 0.6))
click(x / 2, y + h / 2)
check("a click beside it puts it away", until(lambda: not over(), SLOW) and until(lambda: front() == "behind", SLOW))

where = lambda cls="org.gnome.Nautilus": next((c["workspace"]["name"] for c in s.json("clients") if c["class"] == cls), None)
back = lambda ws, cls="org.gnome.Nautilus": until(lambda: where(cls) == ws and front() == cls and not over(), SLOW)
PLACE = "a (b) c"                                       # a workspace's name can have what the key's script reads by
s.do(f"workspace name:{PLACE}")
s.keys.press("super+s")
check("the scratchpad over a workspace with a name", until(lambda: over() == "special:scratch" and front() == "org.gnome.Nautilus", SLOW))
s.keys.press("super+alt+s")
check(f"its key brings the window back to that workspace, in focus {where()}", back(PLACE))
s.keys.press("super+alt+s")
check("and sends it off again", until(lambda: where() == "special:scratch" and not over(), SLOW))
s.do("workspace 1")
s.keys.press("super+s")
until(lambda: front() == "org.gnome.Nautilus", SLOW)
s.keys.press("super+alt+`")
check("into the drop-down, which opens", until(lambda: over() == where() == "special:dropdown", SLOW) and front() == "org.gnome.Nautilus")
s.keys.press("super+alt+`")
check(f"and back to the workspace behind {where()}", back("1"))
check("where nothing is dim", until(lambda: not [c for c in s.json("clients") if "digitalis-under" in " ".join(c["tags"])], SLOW))
OWN = "digitalis.dropdown"
s.keys.press("super+`")
check("the drop-down's own terminal", until(lambda: front() == OWN, 15))
s.keys.press("super+alt+`")
check(f"comes out as well {where(OWN)}", back("1", OWN))
s.keys.press("super+`")
check("and the drop-down starts another", until(lambda: over() == "special:dropdown" and len([c for c in s.json("clients") if c["class"] == OWN]) == 2, 15))
check(f"nothing wrong in the logs {s.troubles()}", not s.troubles())
done()
