"""Pictures of the bar, and where each readout sits, for looking at it by eye (no test). SCREEN is one of SCREENS below. usage:

    BOX_KEEP=DIR python3 tests/session/bar_shots.py SCREEN [SCENE…]    (BOX_BRANCH=main: the bar as it is there)
DIR/say then holds a PNG and a line of layout.jsonl for each scene and screen.
"""
import json
import subprocess
import sys

from _bar import Bar, enter_bar
from _rig import SAY, done, running, until

enter_bar(__file__, 280)
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
SCREENS = {"2560x1600@1.25": (2560, 1600, 1.25), "1920x1080@1": (1920, 1080, 1), "1920x1080@1.5": (1920, 1080, 1.5)}
SONG = "Boards of Canada - Music Is Math (Remastered from the Original Tapes, Extended Edition)"
ICONS = ("firefox", "steam", "applications-system", "discord", "spotify")


def shoot(name: str, screen: str) -> None:
    w, _h, scale = SCREENS[screen]
    texts = b.settled(12, 12)
    out = SAY / f"{name}-{screen}.png"
    subprocess.run(["grim", "-g", f"0,0 {int(w / scale)}x32", str(out)], check=False)
    with open(SAY / "layout.jsonl", "a") as f:
        f.write(json.dumps({"scene": name, "screen": screen, "width": w / scale, "texts": texts}, ensure_ascii=False) + "\n")


def charger(status: str, percent: int) -> None:
    """Set the charger and start the bar again.

    No power event reaches the box, so the bar would only look after its 20 s.
    """
    b.power(status, percent)
    for pid in running("waybar"):
        subprocess.run(["kill", str(pid)], check=False)
    until(lambda: any(f"BAT {percent}%" in t.replace("\u200b", "") for *_, t in b.texts()), 10)


SCENES = {
    "few": lambda: (b.say(week=None, llm="", kbd=False), charger("Discharging", 68)),
    "usual": lambda: (b.player("", ("steam",)), b.say(week=67.0, llm="idle", kbd=True, cpu=12, igpu=18)),
    "charging": lambda: charger("Charging", 68),
    "held": lambda: charger("Not charging", 80),
    "done": lambda: charger("Full", 100),
    "busy": lambda: (b.say(cpu=100, mem=91, temp=92, igpu=100, dgpu="100%", net=["999K", "9.9M"], week=100.0), charger("Discharging", 9)),
    "calm": lambda: b.say(cpu=1, mem=5, temp=9, igpu=0, dgpu="off", net=["0K", "0K"], week=7.0),
    "song": lambda: (b.player(SONG, ICONS), b.say(cpu=12, mem=35, temp=58, igpu=18, net=["17K", "2K"], week=67.0)),
    "many": lambda: windows(),
}


def windows() -> None:
    for i in range(1, 9):
        b.do(f"workspace {i}")
        b.window(f"box.w{i}")
        b.window(f"box.v{i}")
    b.do("workspace 3")


b = Bar()
b.sound()
want = sys.argv[2:] or [*SCENES]
b.screen(*SCREENS[sys.argv[1]])
for scene in want:
    SCENES[scene]()
    b.space.tree = []
    until(lambda: False, 2.5)
    shoot(scene, sys.argv[1])
print(b.troubles())
done()
