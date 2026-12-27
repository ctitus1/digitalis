# long, covers: widgets/wall/manager.py widgets/wall/manage/ widgets/zones/zones.py
"""The wallpaper manager in a session: what a large library costs, its menus, and its head as a title bar."""
import json
import struct
import time
import zlib
from pathlib import Path

from _rig import Pointer, Session, check, done, enter, until

enter(__file__)
import gi  # noqa: E402

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

N, FRAMES = 400, 12
LEFT, RIGHT = 0x110, 0x111

s = Session({"wall_on": False})
wall, thumbs = Path.home() / ".local/share/digitalis/wall", Path.home() / ".cache/digitalis/wall/thumbs"
wall.mkdir(parents=True, exist_ok=True)
thumbs.mkdir(parents=True, exist_ok=True)


def png(w: int, h: int) -> bytes:
    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + part(b"IDAT", zlib.compress((b"\0" + b"\x40\x80\xc0" * w) * h, 1)) + part(b"IEND", b""))


strip = thumbs / "one-strip.png"
strip.write_bytes(png(320 * FRAMES, 180))
clips = {f"clip-{i:03}": {"name": f"Clip {i:03}", "src": str(strip), "state": "ready", "added": 1000 - i, "size": 1,
                          "probe": {"dur": 6.0, "w": 1280, "h": 720, "fps": 30}, "poster": "", "strip": str(thumbs / f"clip-{i:03}-strip.png"),
                          "token": f"{i:016x}", "import": f"{i:016x}"} for i in range(N)}
for i in range(N):
    (thumbs / f"clip-{i:03}-strip.png").symlink_to(strip)      # a path each, so a picture each
(wall / "library.json").write_text(json.dumps({"version": 1, "clips": clips, "models": {}, "ignored": []}))


def window() -> dict | None:
    return next((c for c in s.json("clients") if c["class"] == "digitalis.wallpaper"), None)


def shows(text: str) -> bool:
    """Whether the window shows a line with these words now. A tab behind another has them too, and doesn't."""
    desk = Atspi.get_desktop(0)
    todo = [a for i in range(desk.get_child_count()) if (a := desk.get_child_at_index(i)) and a.get_name() == "digitalis.wallpaper"]
    while todo:
        node = todo.pop()
        try:
            node.clear_cache()
            if not node.get_state_set().contains(Atspi.StateType.SHOWING) and node.get_role() != Atspi.Role.APPLICATION:
                continue
            if node.get_name() == text:
                return True
            todo += [kid for i in range(node.get_child_count()) if (kid := node.get_child_at_index(i))]
        except GLib.Error:                           # it has gone meanwhile
            continue
    return False


def memory() -> int:
    """MB that the manager holds."""
    said = Path(f"/proc/{window()['pid']}/status").read_text()
    return int(next(x for x in said.splitlines() if x.startswith("VmRSS")).split()[1]) // 1024


def names() -> list[str]:
    return [c["name"] for c in json.loads((wall / "library.json").read_text())["clips"].values()]


p = Pointer()


def press(x: float, y: float, button: int = LEFT, times: int = 1) -> None:
    at = window()["at"]
    p.move(at[0] + x, at[1] + y)
    for _ in range(times):
        p.say(2, button, 1)
        p.say(2, button, 0)
        time.sleep(0.08)                              # as a finger does it


s.dg_start("wall", "manage", "videos")
check("the window opens", until(window, 15))
until(lambda: memory() > 100, 5)
for key in ["Page_Down"] * 12 + ["End"]:
    s.keys.press(key)
until(lambda: memory() > 500, 3)
check(f"{N} videos don't fill the memory ({memory()} MB)", memory() < 500)      # with every picture, 1.2 GB
s.keys.press("Home")

was, size = window()["at"], window()["size"]
p.move(was[0] + 500, was[1] + 14)
p.say(2, LEFT, 1)
for i in range(12):
    p.move(was[0] + 500 + i * 5, was[1] + 14 + i * 3)
p.say(2, LEFT, 0)
check("its head moves it", until(lambda: window()["at"] != was))
for large in (1, 0):
    for _ in range(3):                               # on a busy computer the two clicks may come too far apart
        time.sleep(0.6)                              # past the last double-click
        press(500, 14, times=2)
        if ok := until(lambda large=large: window()["fullscreen"] == large, 3):
            break
    check(f"a double-click there: fullscreen {large}", ok)

until(lambda: window()["size"] == size)              # it is on its way back to its place
time.sleep(1)
press(100, 320, RIGHT)                               # the second tile
time.sleep(1)
s.keys.press("End")
s.keys.press("Return")
time.sleep(1)

for name in ("One", "Two"):
    s.dg_run("wall", "reel", "new", name)
s.dg_run("wall", "reel", "add", "one", "rain")
s.dg_run("wall", "manage", "playlists")
check("the playlists show", until(lambda: shows("Two"), 10, 0.1))
state = Path.home() / ".config/digitalis/state.json"
before = state.read_text()
press(100, 94)
s.keys.press("F2")
time.sleep(0.5)
for key in "ace":
    s.keys.press(key)
press(100, 126)                                      # the other playlist


def playlists() -> set[str]:
    return {json.loads(f.read_text())["name"] for f in Path.home().glob(".*/**/wall/reels/*.json")}


check("a click elsewhere saves the name being typed", until(lambda: playlists() == {"ace", "Two"}))
check("a click on a playlist only shows it", state.read_text() == before)
s.keys.press("ctrl+w")
check("Ctrl+W closes it", until(lambda: window() is None, 8))
check("the menu of the second one removed it, and only it", until(lambda: len(names()) == N - 1 and "Clip 001" not in names()))
log = s.dg / "wall-manager.log"
said = log.read_text() if log.exists() else ""
check(f"the window said nothing wrong ({said[-400:]!r})", "Error" not in said and "CRITICAL" not in said)
check("nor on its way out", "still has children" not in said)
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
