# long, covers: widgets/lock/ lib/digitalis/lock.py lib/digitalis/guard.py config/hypr/ widgets/common/modal.py
"""Of what is typed right after Super+L, not a letter reaches the window behind.

The user has the keyboard back soon, however the lock ends. The lock itself releases it, or
lockkeys.sh does 2 s after the key, with only Hyprland and a shell.
"""
import os
import signal
import time
from pathlib import Path

from _rig import DG, SAY, TV, Session, check, done, enter, procs, running, said, until

LOCK_PY = Path.home() / "digitalis/widgets/lock/lock.py"
enter(__file__, writable=("widgets/lock/lock.py",))
with open(Path.home() / ".config/hypr/local.conf", "a") as f:       # as people write it, on keys of their own
    f.write("\nbinddu = SUPER, F12, away, exec, $lock\nbind = SUPER, F11, exec, ~/.local/bin/digitalis lock\n")
s = Session(without=("hyprlock",))


def typed() -> str:
    """The letters the window has got since the last look."""
    got = "".join(k for k in said("keys").split() if len(k) == 1)
    (SAY / "keys").write_text("")
    return got


def free(what: str, seconds: float, held: bool = True) -> None:
    """The window has the keyboard, within that time of Super+L.

    (held: and had none of it while that was being typed.)
    """
    ok = until(lambda: s.submap() == "default", seconds - (time.monotonic() - t0))
    early = typed()
    s.keys.press("z")
    check(f"{what}: the keyboard is back ({time.monotonic() - t0:.1f} s)", ok and until(lambda: "z" in said("keys"), 1))
    if held:
        check(f"   nothing typed until then got to it ({early!r})", not early)
    typed()


def settled() -> None:
    """Nothing is left of the last lock, the shell that would have given its keys back included."""
    until(lambda: not running("digitalis", "lock") and not any("lockkeys.sh" in a for argv in procs().values() for a in argv))
    typed()


def lock_and_type(key: str = "super+l") -> None:
    global t0
    settled()
    t0 = time.monotonic()
    s.keys.press(key)
    s.do("event digitalis:modal-sync")                   # as if a window opened just then: the modal watcher looks
    for ch in "abcdefg":
        s.keys.press(ch)
        time.sleep(0.03)


check("with no window, over the launcher", s.open("super+ ") and s.lock() and s.unlock())
settled()
s.keys.press("Escape")
s.modal(False)
s.ask("dispatch movecursor 1250 12")
check("over the sound panel, the pointer on the bar", s.open("super+a") and s.lock() and s.unlock())
settled()
s.keys.press("Escape")
check("   which has the keyboard again: Esc closes it", s.modal(False, 2))

s.window("box.window", "keys")
check("a new window has focus", until(lambda: s.json("activewindow").get("class") == "box.window", 3))
s.keys.press("a")
check("the window gets what is typed", until(lambda: "a" in said("keys")))
check("over the launcher", s.open("super+ ") and s.lock() and s.unlock())
check("   which has the keyboard again after", s.modal(True) and s.cards())
s.keys.press("Escape")
s.modal(False)
for where, at in (("bar", "1250 12"), ("wallpaper beside the window", "2 700")):
    s.ask(f"dispatch movecursor {at}")
    check(f"with the pointer on the {where}", s.lock() and s.unlock())
    settled()
    s.keys.press("z")
    check("   the window has the keyboard again, and the pointer stays",
          until(lambda: "z" in said("keys"), 1) and s.json("cursorpos") == dict(zip("xy", map(int, at.split()))))
other = s.window("other")
s.plug(TV)
x, y = next(c["at"] for c in s.json("clients") if c["class"] == "other")
for where, at in (("another window", f"{x + 300} {y + 300}"), ("an empty second screen", "2500 500")):
    s.ask(f"[[BATCH]]dispatch movecursor {at};keyword cursor:no_warps 1;dispatch focuswindow class:box.window;keyword cursor:no_warps 0")
    settled()
    s.keys.press("y")
    had = until(lambda: "y" in said("keys"), 1)
    check(f"with the pointer on {where}", had and s.lock() and s.unlock())
    settled()
    s.keys.press("z")
    check("   the window that had the keyboard has it again", until(lambda: "z" in said("keys"), 1))
s.unplug(TV)
os.kill(other, signal.SIGTERM)
s.ask("dispatch movecursor 1000 700")

for key in ("super+F12", "super+F11"):
    lock_and_type(key)
    check(f"locks with {key}, a key of the user's own", s.lock_up())
    got = typed()
    check(f"   nothing typed got to the window ({got!r})", not got)
    s.keys.press("Escape")
    check("   opens", s.unlock())

for row, *words in (("Lock", "super+Escape", "lock"), ("Sleep", "super+Escape", "sleep"), ("Super+L on the cheat sheet", "super+slash", "lock")):
    settled()
    check(f"the card with {row} opens", s.open(words[0]))
    s.enter_keys(words[1:])
    s.keys.press("Return")
    until(lambda: not s.cards(), 3, every=0.002)         # until then the card has the keys
    for ch in "abcdefg":
        s.keys.press(ch)
        time.sleep(0.03)
    check(f"{row}, picked: locks", s.lock_up())
    got = typed()
    check(f"   nothing typed got to the window ({got!r})", not got)
    s.keys.press("Escape")
    check("   opens", s.unlock())

for app in ("a window", "an app that has the shortcuts for itself"):
    if app != "a window":
        s.window("greedy.window", "greedy", "keys")
        time.sleep(0.5)
    lock_and_type()
    check(f"locks over {app}", s.lock_up())
    got = typed()
    check(f"   nothing typed got to it ({got!r})", not got)
    s.keys.press("Escape")                               # what the field has got of it
    check("   opens", s.unlock())
    free("   and then", 9)
until(lambda: not running("digitalis", "lock"))

settled()
check("locks, opens", s.lock() and s.unlock())
s.keys.press("super+l")
for ch in "abcdefg":
    s.keys.press(ch)
    time.sleep(0.03)
check("and locks again at once", s.lock_up())
got = typed()
check(f"   nothing typed got to the window ({got!r})", not got)
s.keys.press("Escape")
check("   opens", s.unlock())

settled()
s.keys.press("super+l")
s.keys.press("super+ctrl+Escape")
check("Super+Ctrl+Escape gives it back at once", until(lambda: s.submap() == "default", 0.5))
check("   locks", s.lock_up() and s.unlock())
until(lambda: not running("digitalis", "lock"))

settled()
t0 = time.monotonic()
s.keys.press("super+l")
for p in until(lambda: running("digitalis", "lock"), every=0.005):
    os.kill(p, signal.SIGKILL)
check("killed as it starts, nothing is locked", not s.locked() and not s.lock_screens())
free("killed as it starts", 3)

LOCK_PY.write_text("raise SystemExit(1)\n")
lock_and_type()
check("no lock screen starts: it says so", until(lambda: "The screen is not locked" in said("notify"), 6))
free("no lock screen starts", 6, held=False)             # given up on sooner than all that is typed
until(lambda: not running("digitalis", "lock"))

LOCK_PY.write_text("import time\ntime.sleep(60)\n")
lock_and_type()
free("a lock screen that hangs as it starts", 3)
for p in running("digitalis", "lock") + running("lock.py"):
    os.kill(p, signal.SIGKILL)

Path(DG).unlink()
Path(DG).symlink_to("/bin/false")
lock_and_type()
free("no `digitalis` to run", 3)
done()
