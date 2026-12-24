"""The wallpaper manager's window: its size on small screens, and what a peek shows (config/hypr/rules.conf).

On a real Hyprland of its own (nest.py). Takes about 5 s. Skipped where it can't run.
"""
import re
import shutil
import subprocess
import sys

from nest import Nest, Unavailable

BAR = 30


def line(n: Nest, scale: str) -> str:
    """Return a row of the screen through the manager, each pixel as dark (.), light (#) or between (?)."""
    head, _, px = subprocess.run(["grim", "-o", "A", "-s", scale, "-t", "ppm", "-"], env=n.env, capture_output=True, check=True).stdout.partition(b"\n255\n")
    w = int(head.split()[1])
    front = next(c for c in n.ask("clients") if c["class"] == "digitalis.wallpaper")
    (x, y), (cw, ch), k = front["at"], front["size"], float(scale)
    row = px[3 * w * round((y + ch / 2) * k):][:3 * w:3]
    return "".join("." if v < 70 else "#" if v > 180 else "?" for v in row[round((x + 8) * k):round((x + cw - 8) * k)])


def peek(n: Nest) -> None:
    """Behind the see-through manager the picture is as sharp as elsewhere, and in its place.

    Hyprland's blur softens it. Over a wallpaper that moves, at a scale below 1, it also draws it
    smaller and somewhere else. This picture stands still, so it shows only the first.
    """
    n.start("tests/session/_window.py", "stripes", "stripes")
    assert n.wait(lambda: len(n.ask("clients") or []) == 1, 10), n.tail()
    n.start("tests/session/_window.py", "digitalis.wallpaper", "glass")
    assert n.wait(lambda: len(n.ask("clients") or []) == 2, 10), n.tail()
    for scale in ("1.25", "0.8"):
        n.raw(f"keyword monitor A,2560x1600@60,0x0,{scale}")
        assert n.wait(lambda s=scale: abs(n.ask("monitors")[0]["scale"] - float(s)) < .01, 5), scale

        def sharp(scale: str = scale) -> bool:
            runs = [len(m[0]) for m in re.finditer(r"\.+|#+|\?+", line(n, scale))][1:-1]
            return len(runs) >= 25 and {*runs} == {round(40 * float(scale))}
        assert n.wait(sharp, 5), (scale, line(n, scale))


def main() -> None:
    with Nest(plugins=False) as n:
        # 720 high at a scale of 1.5, then 768, then the size it was drawn for, once there is room
        # for it
        for mode, want in (("1920x1080@60,0x0,1.5", [1200, 674]), ("1366x768@60,0x0,1", [1200, 722]), ("2560x1600@60,0x0,1.25", [1200, 734])):
            n.screen("A", mode)
            assert n.wait(lambda mode=mode: f"{n.ask('monitors')[0]['width']}x" == mode[:5], 5), mode
            n.start("tests/session/_window.py", "digitalis.wallpaper")
            assert n.wait(lambda want=want: [c["size"] for c in n.ask("clients") or []] == [want], 10), (mode, n.ask("clients"), n.tail())
            m = n.ask("monitors")[0]
            assert want[1] + BAR < m["height"] / m["scale"], mode
            n.dispatch("killactive")
            assert n.wait(lambda: not n.ask("clients"), 5), "still there"
        if shutil.which("grim"):
            peek(n)


if __name__ == "__main__":
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
