"""Captures and a real lock, on a Hyprland of their own (nest.py).

Nothing is kept of a locked screen or from before it, whoever locked it, and an open overlay closes.
The lock here tells logind nothing, like hyprlock. Takes about 3 s. Skipped where it can't run.
"""
import resource
import shutil
import signal
import sys
import time

from nest import Nest, Unavailable
from test_nest import layers, say


def main() -> None:
    if not shutil.which("grim"):
        raise Unavailable("no grim")
    with Nest() as n:
        n.screen("A", "1280x800@60,0x0,1")
        kb = n.run("wtype", "-s", "30000", "-k", "Shift_L") if shutil.which("wtype") else None      # a keyboard to hold
        assert not kb or n.wait(lambda: n.ask("devices")["keyboards"], 20)
        snap = n.start("widgets/snap/snap.py")
        assert n.wait((n.rundir / "snap.pid").exists, 20), f"no snap: {n.tail()}"
        shots = n.dir / "pictures" / "Screenshots"

        def pictures() -> list:
            return [p for p in shots.glob("*.png") if p.stat().st_size]
        say(n, "snap", "screen")
        assert n.wait(pictures, 20), f"no picture: {n.tail()}"

        # no room for another thread: that capture is lost, the ones after it aren't
        room = resource.prlimit(snap.pid, resource.RLIMIT_NPROC, (1, resource.getrlimit(resource.RLIMIT_NPROC)[1]))
        for word in ("screen", "toggle shot"):
            say(n, "snap", word)
        time.sleep(0.2)
        assert len(pictures()) == 1, "(the limit didn't hold)"
        resource.prlimit(snap.pid, resource.RLIMIT_NPROC, room)
        say(n, "snap", "screen")
        assert n.wait(lambda: len(pictures()) == 2, 20), f"deaf after a capture that couldn't start: {n.tail()}"

        lock = n.lock()
        for word in ("screen", "toggle shot"):
            said = n.tail().count("no capture")
            say(n, "snap", word)
            assert n.wait(lambda said=said: n.tail().count("no capture") > said, 20), f"{word}: captured under the lock: {n.tail()}"
        lock.send_signal(signal.SIGTERM)
        assert n.wait(lambda: not (n.ask("locked") or {"locked": True})["locked"], 20), n.tail()
        time.sleep(0.1)
        assert len(pictures()) == 2 and "digitalis-snap" not in layers(n), (pictures(), layers(n))
        say(n, "snap", "toggle shot")
        assert n.wait(lambda: "digitalis-snap" in layers(n), 20), f"no overlay after the unlock: {n.tail()}"

        # Open as the screen locks: it closes, with its picture from before. It sees that it loses
        # the keyboard. On a busy machine it may not have it yet the first time, and nothing outside
        # shows that.
        for wait in (0.3, 1, 2) if kb else ():
            time.sleep(wait)
            lock = n.lock()
            gone = n.wait(lambda: "digitalis-snap" not in layers(n), 1 + 4 * wait)
            lock.send_signal(signal.SIGTERM)
            lock.wait(20)
            if gone:
                break
        else:
            assert not kb, f"the overlay outlived a lock: {n.tail()}"


if __name__ == "__main__":
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
