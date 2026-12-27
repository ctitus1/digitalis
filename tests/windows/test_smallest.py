# long, covers: widgets/zones/ config/hypr/ widgets/common/hypr.py
"""A floating window that is asked for less than its app allows stays where it is, on a Hyprland of its own (nest.py).

By an edge or corner drag, by the keys and by a snap. Hyprland moved it by half of what was missing. Skipped
where it can't run.
"""
import os
import sys
import threading
import time
from pathlib import Path

from nest import Nest, Unavailable

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets/zones"))
W, H = 600, 400                         # the window's smallest size


def main() -> None:
    with Nest("windowrule = match:class .*, float on, center on", plugins=False) as n:
        n.screen("A", "2560x1600@60,0x0,1.25")
        n.start("widgets/zones/zones.py")
        n.start("tests/windows/win.py", f"{W}x{H}")
        assert n.wait(lambda: n.ask("activewindow"), 10), f"no window: {n.tail()}"
        assert n.wait((n.rundir / "zones.sock").exists, 10), f"no zones: {n.tail()}"
        os.environ.update({k: n.env[k] for k in ("XDG_RUNTIME_DIR", "HYPRLAND_INSTANCE_SIGNATURE")})
        import place
        import tiles

        def win() -> tuple[int, ...]:
            w = n.ask("activewindow")
            return (*w["at"], *w["size"])

        address = n.ask("activewindow")["address"]
        first = (500, 300, 900, 600)

        def reset() -> None:
            n.raw(f"[[BATCH]]dispatch resizewindowpixel exact {first[2]} {first[3]},address:{address};"
                  f"dispatch movewindowpixel exact {first[0]} {first[1]},address:{address}")
            time.sleep(0.25)
            assert win() == first, win()

        for sides, way, still, end in (("rb", (-1, -1), (0, 1), (500, 300, W, H)), ("r", (-1, 0), (0, 1), (500, 300, W, 600)),
                                       ("lt", (1, 1), None, (1400 - W, 900 - H, W, H))):
            reset()
            x, y = 1000, 600
            n.dispatch(f"movecursor {x} {y}")
            down = threading.Event()
            drag = threading.Thread(target=tiles.drag_float,
                                    args=((x, y), {"w": n.ask("activewindow"), "sides": sides}, lambda up=down: not up.is_set()))
            drag.start()
            seen = [True]
            in_place = lambda still=still: all(abs(win()[k] - first[k]) <= 1 for k in still or ())  # noqa: E731
            for i in range(1, 25):
                n.dispatch(f"movecursor {x + way[0] * 30 * i} {y + way[1] * 20 * i}")
                time.sleep(0.03)
                seen.append(in_place())
            # It leaves its place once, to find the smallest size, and is back before the button is let go.
            assert n.wait(in_place, 5), f"{sides}: out of its place at the end: {win()}"
            left = sum(a and not b for a, b in zip(seen, seen[1:]))
            assert left <= 1, f"{sides}: the window left its place {left} times: {seen}"
            down.set()
            drag.join(5)
            time.sleep(0.1)
            assert win() == end, (sides, win(), end)

        reset()                                             # the keys: 40 px less each time
        for _ in range(12):
            n.raw("dispatch event digitalis:resize -40 0")
            time.sleep(0.1)
        # The width stops at the eighth. They are handled in turn, so the height says when all are, and none meets the next window.
        n.raw("dispatch event digitalis:resize 0 -40")
        assert n.wait(lambda: win() == (500, 300, W, 560), 10), win()

        # a snap to less than its smallest size, at the left and at the right of the screen
        for rect, end in (((20, 60, 300, 700), (20, 60, W, 700)), ((1728, 60, 300, 700), (2028 - W, 60, W, 700))):
            reset()
            place.float_to(address, rect)
            assert n.wait(lambda end=end: win() == end, 5), (win(), end)

        reset()
        place.float_to(address, (20, 60, 700, 500))
        place.float_to(address, (900, 60, 1000, 900))
        time.sleep(0.5)
        assert win() == (900, 60, 1000, 900), f"the first of two quick snaps moved the window: {win()}"


if __name__ == "__main__":
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
