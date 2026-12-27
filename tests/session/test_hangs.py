# long, covers: config/hypr/scripts/ lib/digitalis/residents.py lib/digitalis/menus.py widgets/common/words.py widgets/snap/
"""A key for a program that hangs: the program is started again and does it. One that is only busy does it once, and stays.

A recording that runs while the capture tool hangs is kept, and its key only ends it.
"""
import os
import shutil
import signal
import subprocess

from _rig import RESIDENTS, Path, Session, check, done, enter, running, time, until

enter(__file__)
s = Session()
s.window()
KEYS = (("menu", "super+ "), ("overview", "super+Tab"), ("hud", "super+d"), ("quick", "super+a"), ("snap", "Print"))


def closes(name: str) -> None:
    s.keys.press("Escape")
    check(f"and {name} closes", s.modal(False) and until(lambda: not s.cards()))


for name, key in KEYS:
    was, = running(*RESIDENTS[name])
    os.kill(was, signal.SIGSTOP)
    s.keys.press(key)
    time.sleep(2.5)                      # past the first look, and short of the end
    os.kill(was, signal.SIGCONT)
    check(f"{name}, busy for a while: opens", s.modal(True) and until(s.cards) and s.has_keys())
    time.sleep(0.5)
    check("it is the same program, and it is told once", running(*RESIDENTS[name]) == [was] and s.submap() == "modal")
    closes(name)

for name, key in KEYS:
    was, = running(*RESIDENTS[name])
    os.kill(was, signal.SIGSTOP)
    t = time.monotonic()
    s.keys.press(key)
    time.sleep(0.4)
    s.keys.press(key)                    # nobody waits quietly, and it must not close it again
    ok = s.modal(True, 20) and until(s.cards) and s.has_keys()
    check(f"{name} hangs: its key opens it all the same ({time.monotonic() - t:.1f} s)", ok)
    time.sleep(0.5)
    now = running(*RESIDENTS[name])
    check(f"with one new program ({was}, {now})", len(now) == 1 and now != [was] and s.submap() == "modal")
    closes(name)

films = lambda: list((Path.home() / "Videos/Screencasts").glob("*.mp4"))
saved = lambda: "Recording saved" in subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout
mark = Path(os.environ["XDG_RUNTIME_DIR"]) / "digitalis/recording"
for n, stop in enumerate((lambda: s.keys.press("Print"), lambda: s.dg_start("shot", "stop")) if shutil.which("wf-recorder") else (), 1):
    s.dg_run("shot", "record")
    s.modal(True)
    until(s.has_keys)
    s.keys.press("c")
    time.sleep(0.3)
    s.keys.press("Return")
    check("it records", until(mark.exists, 8) and until(lambda n=n: len(films()) == n, 8))
    time.sleep(1.5)                      # a film of some length
    was, = running(*RESIDENTS["snap"])
    os.kill(was, signal.SIGSTOP)
    stop()
    check("snap hangs while it records: the film is saved, and somebody says so", until(saved, 25) and len(films()) == n and not mark.exists())
    subprocess.run(["makoctl", "dismiss", "--all"], check=False)
    time.sleep(1)
    check("and no toolbar opens", not s.cards() and s.submap() != "modal" and len(running(*RESIDENTS["snap"])) == 1)
done()
