# long, covers: widgets/lock/ lib/digitalis/lock.py lib/digitalis/guard.py config/hypr/
"""One lock screen replaces another: no frame shows the desktop, and none outlives the lock."""
import os
import shutil
import signal
import subprocess

from _rig import PANEL, SAY, Session, check, done, enter, running, skip, until

if not shutil.which("wf-recorder"):
    skip("no wf-recorder")
enter(__file__)
s = Session()
s.window("box.window", "magenta")
W, H = 64, 40


class Film:
    """Every frame of the screen while it runs, small.

    seen(): on how many of them the window's colour was.
    """

    def __enter__(self):
        self.file = SAY / "film"
        self.file.unlink(missing_ok=True)
        self.p = subprocess.Popen(["wf-recorder", "-D", "-o", PANEL, "-r", "60", "-c", "rawvideo", "-m", "rawvideo", "-x", "rgb24",
                                   "-F", f"scale={W}:{H}:flags=neighbor", "-f", str(self.file)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        until(lambda: self.file.exists() and self.file.stat().st_size > 3 * W * H, 5)
        return self

    def __exit__(self, *_a) -> None:
        self.p.send_signal(signal.SIGINT)
        self.p.wait()

    def seen(self) -> tuple[int, int]:
        data, n = self.file.read_bytes(), 3 * W * H
        frames = [data[i:i + n] for i in range(0, len(data) - n + 1, n)]
        return sum(f.count(b"\xff\x00\xff") > W for f in frames), len(frames)


def replaced(what: str, by: str, kill, then=lambda: None) -> None:
    was = s.lock_screens()
    with Film() as film:
        kill()
        then()
        up = until(lambda: set(s.lock_screens()) - set(was), 8) and s.lock_up(8)
    shown, of = film.seen()
    check(f"{what}: {by} is up, still locked", up and running(by))
    check(f"   the desktop is on none of {of} frames ({shown})", of > 5 and not shown)


with Film() as film:
    until(lambda: False, 0.2)
check(f"(unlocked, the film shows it: {film.seen()})", film.seen()[0])
delay = lambda: s.json("getoption misc:lockdead_screen_delay")["int"]
was = delay()
check("locks", s.lock())
replaced("the lock screen killed", "lock.py", lambda: os.kill(running("lock.py")[0], 9))
replaced("the plain one killed", "hyprlock", lambda: os.kill(running("lock.py")[0], 9))
check("opens", s.unlock())
until(lambda: not running("digitalis", "lock"))
check("Hyprland's own delay is back for the next lock", delay() == was)

check("locks", s.lock())
first = running("lock.py")
replaced("`digitalis lock` killed, and asked to lock again", "lock.py", 
         lambda: os.kill(running("digitalis", "lock")[0], 9), lambda: s.dg_start("lock"))
check("one lock screen, not two", until(lambda: len(s.lock_screens()) == 1 and running("lock.py") != first, 3))
check("opens", s.unlock())
check("none is left", until(lambda: not s.lock_screens() and not running("digitalis", "lock")))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
