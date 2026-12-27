# long, covers: config/hypr/ lib/digitalis/effects.py lib/digitalis/bar.py widgets/common/modal.py widgets/common/tabs.py
"""A configuration of the user's own stands beside Digitalis's.

`unbind = all` leaves what guards an open menu, a switch wins while it is on and gives back the user's
values. A Waybar of their own is left alone.
"""
import json
import os
import subprocess
from pathlib import Path

from _rig import DG, Session, check, done, enter, running, until

enter(__file__)
s = Session()
OWN = Path.home() / ".config/hypr/local.conf"
BEFORE = OWN.read_text()
GAPS = ("general:gaps_in", "general:gaps_out", "decoration:rounding")
PERF = ("animations:enabled", "decoration:blur:enabled", "decoration:shadow:enabled")


def now(names: tuple) -> list[int]:
    said = (s.json(f"getoption {n}") for n in names)
    return [int(o["int"] if "int" in o else o["custom"].split()[0]) for o in said]


def are(what: str, names: tuple, want: list[int]) -> None:
    check(f"{what}: {want}", until(lambda: now(names) == want, 5) or print(now(names)))


def run(*cmd: str) -> str:
    return subprocess.run([DG, *cmd], env=s.env(), capture_output=True, text=True, timeout=30).stdout.strip()


def tabs() -> dict[str, str]:
    """The text of each tab on the bar that says something."""
    there = Path(s.env()["XDG_RUNTIME_DIR"], "digitalis/ws").glob("*/*")
    said = {f.name: json.loads(f.read_text() or "{}").get("text", "") for f in there if f.parent.name not in ("want",) and not f.name.startswith(".")}
    return {k: v for k, v in said.items() if v}


are("without lines of one's own", GAPS, [4, 10, 3])
OWN.write_text(BEFORE + "\ngeneral:gaps_in = 8\ngeneral:gaps_out = 20\ndecoration:rounding = 12\nanimations:enabled = true\n"
               "decoration:blur:enabled = true\ndecoration:shadow:enabled = true\n")
are("one's own gaps", GAPS, [8, 20, 12])
s.keys.press("super+alt+g")
are("the key takes them away", GAPS, [0, 0, 0])
s.ask("reload")
are("also after a reload", GAPS, [0, 0, 0])
s.keys.press("super+alt+g")
are("and gives one's own back", GAPS, [8, 20, 12])
are("one's own effects", PERF, [1, 1, 1])
run("perf", "on")
are("performance mode wins", PERF, [0, 0, 0])
s.ask("reload")
are("also after a reload", PERF, [0, 0, 0])
run("perf", "off")
are("and gives them back", PERF, [1, 1, 1])

OWN.write_text(BEFORE + """
unbind = all
$mod = ALT
bindd = ALT, D, launcher, exec, $launcher
bindd = ALT, Q, close, killactive
bind = ALT, U, workspace, name:mail
bind = ALT, Y, togglespecialworkspace, music
bind = ALT, 1, workspace, 1
""")
check("unbind = all leaves the submaps", until(lambda: {b["submap"] for b in s.json("binds")} == {"", "modal", "void", "locking"} and len(s.json("binds")) < 90, 5))
check("Hyprland takes all of it", not s.ask("configerrors").strip())
s.window("draft")
check("a launcher of one's own", s.open("alt+d"))
s.keys.press("alt+q")
until(lambda: False, 0.7)
check("the close key doesn't reach the window behind it", [c["class"] for c in s.json("clients")] == ["draft"])
s.keys.press("super+ctrl+Escape")
check("Super+Ctrl+Esc takes the keyboard back", s.modal(False, 5))

until(lambda: False, 0.7)                                # until the launcher has gone, keys are held back
s.keys.press("alt+u")
check(f"a workspace with a name is on the bar: {tabs().get('more')}", until(lambda: "MAIL" in tabs().get("more", ""), 5))
s.keys.press("alt+1")
check("empty and left, it isn't", until(lambda: "more" not in tabs(), 5) or print(tabs(), s.json("workspaces")))
s.keys.press("alt+y")
check("so is a special one", until(lambda: "MUSIC" in tabs().get("more", ""), 5))
s.keys.press("alt+y")

mine = Path.home() / "mine.json"
mine.write_text('{"position": "bottom", "height": 20, "modules-left": ["clock"]}')
own = subprocess.Popen(["waybar", "-c", str(mine)], env=s.env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
bars = lambda: sum(x["namespace"] == "waybar" for m in s.json("layers").values() for lv in m["levels"].values() for x in lv)
ours = lambda: [p for p in running("waybar") if p != own.pid]
check("a bar of one's own beside ours", until(lambda: bars() == 2, 10))
was = ours()
run("bar", "restart")
check("bar restart changes only ours", until(lambda: ours() and ours() != was and bars() == 2, 15) and own.poll() is None)
was = ours()
s.ask("reload")
until(lambda: False, 3)
check("and it settles", ours() == was)
check("bar off", run("bar", "off") == "off" and until(lambda: not ours() and bars() == 1, 8))
until(lambda: False, 5)
check("   it stays off, and nothing calls that a fault", not ours() and own.poll() is None and "The bar" not in run("doctor"))
check("bar on", run("bar", "on") == "on" and until(lambda: ours() and bars() == 2, 15))
os.kill(own.pid, 15)
done()
