"""A window that is floated fits its screen, on a real Hyprland of its own (nest.py).

About 4 s; skipped where it can't run.
"""
import os
import sys
import time

from nest import REPO, Nest, Unavailable

sys.path[:0] = [str(REPO / "widgets/zones"), str(REPO / "widgets")]
import place  # noqa: E402


def main() -> None:
    with Nest() as n:
        n.screen("A", "2560x1600@60,0x0,1.25")
        n.raw("keyword monitor A,addreserved,30,0,0,0")            # only a screen that is there takes it
        assert n.wait(lambda: n.ask("monitors")[0]["reserved"][1] == 30, 3)
        n.start("widgets/zones/zones.py")
        assert n.wait((n.rundir / "zones.sock").exists, 10), f"no zones: {n.tail()}"
        time.sleep(0.2)                                       # its event socket, opened just after

        def win() -> dict:
            return n.ask("activewindow") or {}

        os.environ.update({k: n.env[k] for k in ("XDG_RUNTIME_DIR", "HYPRLAND_INSTANCE_SIGNATURE")})
        g = place.Geo()

        def inside(w: dict) -> bool:                          # its whole frame: below the bar, off the other edges
            x, y, ww, wh = place.frame_rect(w, g)
            return bool(w["floating"]) and x >= 10 and y >= 30 and x + ww <= 2038 and y + wh <= 1270

        # the only window on its workspace: Hyprland floated it at the size of the whole screen
        n.start("tests/windows/win.py")
        assert n.wait(win, 10), f"no window: {n.tail()}"
        n.dispatch("togglefloating")
        assert n.wait(lambda: inside(win()), 2), win()
        # a size of its own is left alone, tiled and floated again
        n.dispatch("resizeactive exact 700 500")
        n.dispatch("togglefloating")
        n.dispatch("togglefloating")
        time.sleep(0.3)
        assert win()["floating"] and win()["size"] == [700, 500], win()
        # floated by a drag, the window stays the drag's: never sized under the pointer
        n.dispatch("togglefloating")
        n.dispatch("movecursor 900 600")
        n.dispatch("mouse 1movewindow")
        for i in range(12):
            n.dispatch(f"movecursor {900 + 5 * i} 600")
            time.sleep(0.02)
        held = win()
        assert held["floating"] and held["size"][0] > 1500, held
        time.sleep(0.2)
        assert win()["size"] == held["size"], (held, win())
        n.dispatch("mouse 0movewindow")
        # the second of two tiles: it floated a few pixels past the bottom
        n.start("tests/windows/win.py")
        assert n.wait(lambda: len(n.ask("clients") or []) == 2 and not win().get("floating"), 10), n.ask("clients")
        n.dispatch("togglefloating")
        assert n.wait(lambda: inside(win()), 2), win()


if __name__ == "__main__":
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
