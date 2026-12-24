"""Which windows hold the idle timers off (config/hypr/rules.conf).

On a real Hyprland of its own (nest.py). Takes about 4 s. Skipped where it can't run.
"""
import shutil
import sys

from nest import Nest, Unavailable

CLIP = "av://lavfi:testsrc=size=320x180:rate=10"


def main() -> None:
    with Nest(plugins=False) as n:
        n.screen("A", "1280x800@60,0x0,1")

        def holds(cls: str) -> bool | None:
            return next((c["inhibitingIdle"] for c in n.ask("clients") or [] if c["class"] == cls), None)

        def full(cls: str) -> bool:
            n.dispatch(f"focuswindow class:^({cls})$")
            n.dispatch("fullscreenstate 2 -1")
            return n.wait(lambda: any(c["class"] == cls and c["fullscreen"] == 2 for c in n.ask("clients") or []), 2)

        # Each on its own workspace, because a second window on one takes the first out of
        # fullscreen.
        for ws, (cls, tiled, fullscreen) in enumerate((("com.mitchellh.ghostty", False, False), ("digitalis.dropdown", False, False),
                                                       ("org.example.Viewer", False, True), ("steam_app_1", True, True)), 1):
            n.dispatch(f"workspace {ws}")
            n.start("tests/session/_window.py", cls)
            assert n.wait(lambda cls=cls: holds(cls) is not None, 10), f"no window: {n.tail()}"
            assert holds(cls) is tiled, f"{cls} tiled: {holds(cls)}"
            assert full(cls) and holds(cls) is fullscreen, f"{cls} fullscreen: {holds(cls)}"

        # mpv asks for itself: while it plays, and not once it is paused
        if shutil.which("mpv"):
            for ws, paused in ((5, False), (6, True)):
                n.dispatch(f"workspace {ws}")
                p = n.run("mpv", "--no-config", "--no-audio", "--vo=wlshm", "--loop=inf", f"--pause={'yes' if paused else 'no'}", CLIP)
                assert n.wait(lambda: holds("mpv") is not None, 10), f"no mpv: {n.tail()}"
                assert full("mpv") and n.wait(lambda paused=paused: holds("mpv") is not paused, 2), f"mpv, paused {paused}: {holds('mpv')}"
                p.terminate()
                p.wait(5)
                n.wait(lambda: holds("mpv") is None, 3)


if __name__ == "__main__":
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
