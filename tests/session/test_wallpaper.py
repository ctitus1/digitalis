# long, covers: widgets/wall/area.py widgets/wall/scenes.py widgets/wall/media.py widgets/wall/wall.py
"""The wallpaper as it draws in a real session, straight into its window. tests/wall draws into textures.

A playlist's transition starts from the picture that was on the screen, which can't be read back from a window.
"""
import json
import socket
import subprocess
from pathlib import Path

from _rig import SAY, Session, check, done, enter, until

enter(__file__)

from PIL import Image  # noqa: E402

reels = Path.home() / ".config/digitalis/wall/reels"
reels.mkdir(parents=True, exist_ok=True)
(reels / "t.json").write_text(json.dumps({"name": "T", "transition": "slant", "items": [
    {"kind": "scene", "scene": scene, "dur": 600} for scene in ("soundbar", "field")]}))
s = Session({"wall_on": True, "wall": "reel", "wall_reel": {"name": "t"}})
RUN = Path(s.env()["XDG_RUNTIME_DIR"]) / "digitalis"


def ask(what: dict) -> dict:
    with socket.socket(socket.AF_UNIX) as c:
        c.connect(str(RUN / "wall.sock"))
        c.sendall(json.dumps(what).encode() + b"\n")
        return json.loads(c.recv(65536))


def black(name: str) -> float:
    """The part of the screen under the bar that is pure black: no scene has any to speak of."""
    file = SAY / name
    subprocess.run(["grim", "-l", "0", "-s", "0.25", "-t", "ppm", str(file)], env=s.env(), check=True)
    with Image.open(file) as p:
        p = p.convert("RGB").crop((0, p.height // 12, p.width, p.height))
        return dict((c, n) for n, c in p.getcolors(1 << 24)).get((0, 0, 0), 0) / (p.width * p.height)


check("the playlist plays, straight into the window", until(lambda: (RUN / "wall.sock").exists() and ask({"status": 1})["fps"] > 5, 15))
check("a scene is on the screen", until(lambda: black("rest.ppm") < 0.02, 8))
for k in range(2):
    ask({"reel": "next"})
    seen = [black(f"turn-{k}-{i}.ppm") for i in range(6)]
    check(f"no black in a transition {[round(x, 2) for x in seen]}", max(seen) < 0.02)
done()
