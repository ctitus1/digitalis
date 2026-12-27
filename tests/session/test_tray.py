# long, covers: templates/waybar-config.jsonc templates/waybar-style.css widgets/bar/waybar-remap.c lib/digitalis/closing.py lib/digitalis/bar_modules.py
"""A tray icon with nothing to say is off the bar, and every icon's menu can quit its app."""
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageChops

from _bar import Bar, enter_bar
from _rig import SAY, Pointer, check, done, until

enter_bar(__file__, 120)
COLOURS = ("ff00ff", "00ffff", "ffff00", "0000ff", "ff0000", "00ff00")
b = Bar()
b.screen(1600, 900, 1)
p = Pointer()
PICTURE = SAY / "tray.png"
APP = Path(shutil.copy(Path(__file__).with_name("_tray.py"), Path.home()))        # what runs from the checkout isn't asked to quit


def app(colour: str, status: str, *entries: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-W", "ignore", str(APP), colour, status, *entries], stdout=subprocess.PIPE, text=True)


def picture(name: str = "") -> Image.Image:
    file = SAY / f"{name}.png" if name else PICTURE
    subprocess.run(["grim", "-o", "eDP-1", str(file)], check=True)
    return Image.open(file).convert("RGB")


def icons() -> dict[str, float]:
    """Return each colour of the tray that is on the bar, with the middle of its icon."""
    im = picture().crop((0, 0, 1600, 30))
    px = im.load()
    found: dict[str, list[int]] = {}
    for x in range(800, 1600):
        for y in (12, 15, 18):
            for c in COLOURS:
                if all(abs(a - v) < 30 for a, v in zip(px[x, y], bytes.fromhex(c))):
                    found.setdefault(c, []).append(x)
    return {c: sum(xs) / len(xs) for c, xs in found.items() if len(xs) > 12}


def count() -> str:
    return next((t for _x, _w, t in b.texts() if t.startswith("+")), "")


def menu(colour: str, name: str) -> tuple[int, int, int, int] | None:
    """Open an icon's menu, and return where it is: what the click has changed below the bar."""
    p.move(800, 600)
    time.sleep(0.3)
    before = picture()
    p.click(icons()[colour], 15)
    box = lambda: ImageChops.difference(before, picture(name)).convert("L").point(lambda v: 255 * (v > 6)).crop((1000, 34, 1600, 900)).getbbox()
    until(box, 3)
    time.sleep(0.4)
    got = box()
    return got and (got[0] + 1000, got[1] + 34, got[2] + 1000, got[3] + 34)


def pick_last(at: tuple[int, int, int, int]) -> None:
    """Click a menu's last entry, as a hand does: the pointer comes to it first."""
    for up in (30, 26, 24):
        p.move(at[0] + 60, at[3] - up)
        time.sleep(0.1)
    p.click(at[0] + 60, at[3] - 24)


check("the bar is there", until(lambda: b.texts(), 8))
places = lambda: [(round(x), t.split()[:1]) for x, _w, t in b.texts()]
b.settled()
alone = places()
quiet = [app(c, "Passive", "-", "-", "Settings") for c in COLOURS[:3]]
time.sleep(1.5)
check(f"three icons with nothing to say aren't on the bar: {icons()}", not icons())
check(f"and leave no gap there: {[p for p in places() if p not in alone]}", until(lambda: places() == alone, 3))
quiet[0].send_signal(signal.SIGUSR2)
check(f"one that starts to have something shows: {icons()}", until(lambda: list(icons()) == [COLOURS[0]], 5))
quiet[0].send_signal(signal.SIGUSR1)
check(f"and leaves no gap when it has nothing more to say: {[p for p in places() if p not in alone]}", until(lambda: places() == alone, 5))
loud = app(COLOURS[3], "Active", "Open", "-", "Preferences", "-", "-")
check("one that has is there", until(lambda: list(icons()) == [COLOURS[3]], 5))
quiet[1].send_signal(signal.SIGUSR2)
check(f"and one that starts to: {icons()}", until(lambda: set(icons()) == {COLOURS[1], COLOURS[3]}, 5))
check(f"passive ones don't count for the drawer: {count()!r}", not count())
more = [app(c, "Active", "Open", "Quit") for c in COLOURS[4:]]
quiet[0].send_signal(signal.SIGUSR2)
check(f"five: three, and a count: {icons()} {count()}", until(lambda: count() == "+2" and len(icons()) == 3, 6))
quiet[0].send_signal(signal.SIGUSR1)
check(f"four are all there: {icons()} {count()}", until(lambda: not count() and len(icons()) == 4, 6))

at = menu(COLOURS[3], "own-quit")
check(f"a menu without Quit has one at its end: {at}", at)
pick_last(at)
check("a click on it ends the app", until(lambda: loud.poll() is not None, 6))
check(f"and its icon goes: {icons()}", until(lambda: COLOURS[3] not in icons(), 4))
at = menu(COLOURS[4], "its-quit")
check(f"a menu with a Quit has one: {at}", at and at[3] - at[1] < 100)
pick_last(at)
check("which is the app's own", until(lambda: more[0].poll() is not None, 6) and more[0].stdout.read() == "Quit\n")
at = menu(COLOURS[1], "lines")
check(f"lines without entries between them don't show: {at}", at and at[3] - at[1] < 100)
p.click(800, 600)
check(f"no trouble in the logs ({b.troubles()})", not b.troubles())
for a in (*quiet, loud, *more):
    a.kill()
done()
