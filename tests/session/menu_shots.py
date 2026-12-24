"""Pictures of the menus, for looking at them by eye (no test). usage:

    BOX_KEEP=DIR python3 tests/session/menu_shots.py [-m MODE] [-s WxH@SCALE] [SCENE…]    (BOX_BRANCH=main: as they are there)
DIR/say then holds SCENE-MODE.png for each. A scene is the keys pressed one after the other (SCENES
below).
"""
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from _rig import PANEL, SAY, Session, done, enter, time, until

SCENES = {
    "menu": ["super+shift+t"], "menu-foot": ["super+shift+t", "Down", "Down", "Down", "Down", "Down"],
    "menu-mode": ["super+shift+t", "Return"], "menu-wall": ["super+shift+t", "Down", "Return"],
    "menu-fx": ["super+shift+t", "Down", "Down", "Return"], "menu-kbd": ["super+shift+t", "Down", "Down", "Down", "Return"],
    "find-argon": ["super+shift+t", *"argon"], "find-rain": ["super+shift+t", *"rain"], "find-off": ["super+shift+t", *"off"],
    "find-start": ["super+shift+t", *"start-up"], "find-none": ["super+shift+t", *"zebra"],
    "power": ["super+Escape"], "power-last": ["super+Escape", "Up"], "power-ask": ["super+Escape", *"reboot", "Return"],
    "win": ["super+m"], "win-last": ["super+m", "Up"], "win-move": ["super+m", *"move to workspace", "Return"],
    "keys": ["super+/"], "keys-end": ["super+/", "Up"], "keys-mid": ["super+/", *["Down"] * 32], "keys-find": ["super+/", *"workspace 7"],
    "keys-family": ["super+/", *"swap", "Return"], "keys-none": ["super+/", *"zebra"],
    "clip": ["super+v"], "clip-none": ["super+v", *"zebra"], "apps-none": ["super+ ", *"zebrax"],
    "manager": ["super+alt+w"], "run": ["super+ ", "ctrl+Tab"], "windows-none": ["super+ ", "ctrl+Tab", "ctrl+Tab", *"zebrax"], "emoji-none": ["super+.", *"zebrax"],
}
enter(__file__, 280)
args, mode, screen = sys.argv[1:], "sodium", "2560x1600@1.25"
while args[:1] in (["-m"], ["-s"]):
    mode, screen = (args[1], screen) if args[0] == "-m" else (mode, args[1])
    args = args[2:]
size, scale = screen.split("@")
wide, high = (round(int(n) / float(scale)) for n in size.split("x"))


class Ollama(BaseHTTPRequestHandler):
    """Two models on disk, one of them loaded."""
    def do_GET(self) -> None:
        names = ("llama3.2:latest", "qwen3:8b") if self.path.endswith("tags") else ("qwen3:8b",)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"models": [{"name": n, "size": 5 << 30} for n in names]}).encode())

    def log_message(self, *_a) -> None:
        pass


threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 11434), Ollama).serve_forever, daemon=True).start()
s = Session({"kbd": "music+keys", "kbd_on": False, "mode": mode, "wall_on": "wall" in args})
s.ask(f"keyword monitor {PANEL},{size}@60,0x0,{scale}")
for app in ("org.gnome.Nautilus", "org.gnome.TextEditor", "com.mitchellh.ghostty"):
    s.window(app)
for text in (b"https://example.org/a/long/address", b"sudo apt install cliphist", b"three words copied"):
    subprocess.run(["wl-copy", "-t", "text/plain"], input=text, check=True)
    until(lambda t=text: subprocess.run("cliphist list | head -1 | cliphist decode", shell=True, capture_output=True).stdout == t, 3)


def shoot(name: str) -> None:
    time.sleep(3.0 if name == "manager" else 0.35)        # a window, with its pictures
    across = wide if name == "manager" else min(760, wide)
    subprocess.run(["grim", "-g", f"{(wide - across) // 2},0 {across}x{high}", str(SAY / f"{name}-{mode}.png")], check=False)


for name in [a for a in args if a != "wall"] or [*SCENES, "models"]:
    if name == "models":
        s.dg_start("llm")
        s.modal(True)
    for key in SCENES.get(name, ()):
        s.keys.press(key)
        if "+" in key or key == "Return":
            time.sleep(0.4)
    shoot(name)
    s.keys.press("Escape")
    s.modal(False)
    time.sleep(0.1)
print(*(f.name for f in sorted(Path(SAY).glob("*.png"))))
print(s.troubles())
done()
