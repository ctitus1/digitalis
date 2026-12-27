"""Where windows end up: a drag given up, and a program's palettes, on a Hyprland of its own (nest.py).

About 5 s; skipped where it can't run.
"""
import os
import sys
from pathlib import Path

from nest import Nest, Unavailable

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets/zones"))


def main() -> None:
    with Nest(plugins=False) as n:
        n.screen("A", "1920x1080@60,0x0,1")
        n.start("widgets/zones/zones.py")
        assert n.wait((n.rundir / "zones.sock").exists, 10), f"no zones: {n.tail()}"
        assert n.wait(n.followed, 10), f"zones doesn't follow the events: {n.tail()}"
        os.environ.update({k: n.env[k] for k in ("XDG_RUNTIME_DIR", "HYPRLAND_INSTANCE_SIGNATURE")})
        import place

        def windows() -> dict[str, dict]:
            """Return the windows by address, the topmost last."""
            return {k["address"]: k for k in n.ask("clients") or [] if k["mapped"]}

        def opened(*args: str, more: int = 1) -> list[str]:
            was = set(windows())
            n.start("tests/windows/win.py", *args)
            assert n.wait(lambda: len(windows()) == len(was) + more, 10), f"no window: {n.tail()}"
            return [a for a in windows() if a not in was]

        # Esc while a tile is dragged: back beside one window, and beside a stack of two
        three = [opened()[0] for _ in range(3)]
        n.dispatch("splitratio exact 0.8")

        def rects() -> dict[str, tuple]:
            return {a: (*k["at"], *k["size"]) for a, k in windows().items()}
        home = rects()
        for a in three:
            before = windows()[a]
            n.dispatch(f"setfloating address:{a}")
            n.dispatch(f"movewindowpixel exact 700 500,address:{a}")
            n.dispatch(f"settiled address:{a}")
            place.put_back(a, before)
            assert n.wait(lambda: all(abs(p - q) <= 4 for k in three for p, q in zip(rects()[k], home[k], strict=True)), 3), (a, home, rects())

        # the palette of a floating window stays above it, and goes with it
        n.dispatch("workspace 2")
        both = opened("palette", more=2)
        palette = next(a for a in both if windows()[a]["title"] == "palette")
        editor = next(a for a in both if a != palette)

        def on_top() -> bool:
            """Raise the editor and give it the focus."""
            n.dispatch(f"focuswindow address:{palette}")
            n.dispatch(f"alterzorder top,address:{editor}")
            n.dispatch(f"focuswindow address:{editor}")
            return n.wait(lambda: list(windows())[-1] == palette, 0.5)
        n.dispatch(f"focuswindow address:{editor}")
        for how in ("fullscreen 1", "fullscreen 1", "setfloating"):         # maximised, restored, floating
            n.dispatch(how)
            assert how == "fullscreen 1" and not windows()[editor]["fullscreen"] or n.wait(on_top, 5), f"{how}: its palette is behind it"
        n.dispatch(f"movetoworkspace 3,address:{editor}")
        assert n.wait(lambda: windows()[palette]["workspace"]["id"] == 3, 3), "its palette stayed behind"


if __name__ == "__main__":
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
