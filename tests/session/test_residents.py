# long, covers: config/hypr/ lib/digitalis/session.py lib/digitalis/services.py lib/digitalis/residents.py lib/digitalis/watch.py widgets/common/resident.py
"""Each resident process is killed.

It starts again, once, and the keyboard is never left with a dead one. The session's watch does
that. The bar's supervisor starts the watch again, and either of them a lock screen. A resident
that was stopped on purpose stays away.
"""
import contextlib
import os
import re
from pathlib import Path

from _rig import SLOW, RESIDENTS, Session, check, done, enter, running, time, until

WATCH = "lib/digitalis/watch.py"
enter(__file__, 240, writable=(WATCH,))
lib = Path.home() / "digitalis" / WATCH              # the watch gives one that has just started 20 s first
text, n = re.subn(r"(?m)^RESIDENT_SETTLED = [\d.]+", "RESIDENT_SETTLED = 0.3", lib.read_text())
assert n == 1
lib.write_text(text)
s = Session({"wall_on": True})
s.window()


def kill(*names: str) -> dict[str, list[int]]:
    was = {n: running(*RESIDENTS[n]) for n in names}
    for pid in {p for pids in was.values() for p in pids}:
        os.kill(pid, 9)
    return was


def back(was: dict[str, list[int]], seconds: float) -> list[str]:
    """Those that aren't there again, as one new process, within `seconds`."""
    gone = lambda: [n for n, old in was.items() if not (s.ready(n) and len(now := running(*RESIDENTS[n])) == 1 and now != old)]
    end = time.monotonic() + seconds
    # On a busy computer, the two looks of settle() can be one, so it looks again.
    while gone() and time.monotonic() < end:
        with contextlib.suppress(OSError):           # the watch itself is gone
            s.look()
        until(lambda: not gone(), 1)
    return gone()


def settle() -> None:
    """All of it seen by two of the watch's looks, further apart than RESIDENT_SETTLED."""
    for _ in range(2):
        s.look()
        time.sleep(0.5)


settle()
# Another program took the PID file and removed it at its end. The lock says who runs.
LOST = ("wall", "quick", "modal", "bar", "auth")
was = {n: running(*RESIDENTS[n]) for n in LOST}
for name in LOST:
    (s.dg / f"{name}.pid").unlink()
    os.utime(s.dg / f"{name}.lock", (1, 1))              # it has run for a while
s.look()
check("five PID files are lost: written again", until(lambda: all(s.ready(n) for n in LOST), 5))
check("and they are the same ones", {n: running(*RESIDENTS[n]) for n in LOST} == was)

settle()
was = kill("waybar", "thaw", "wall", "zones", "osd", "modal", "clip", "auth", "hypridle", "mako", "overview", "hud", "quick", "snap", "menu")
del was["mako"]                                      # the session bus starts it with the next notification
time.sleep(0.2)
s.look()
missing = back(was, 15)
check(f"all of them killed: all are back, one each (missing: {missing})", not missing)

was = kill("watch")
missing = back(was, 8)
check("the watch killed: back by itself", not missing)
settle()
was = kill("bar", "waybar")
time.sleep(0.2)
s.look()
check("the bar and its supervisor killed: back", not back(was, 15))

check("locked", s.lock())
for pid in running("digitalis", "lock") + s.lock_screens():
    os.kill(pid, 9)
time.sleep(0.2)
s.look()
check("lock screen and supervisor killed: one is back, still locked", s.lock_up(8))
time.sleep(1)                                        # Hyprland said locked all along: its field takes a moment
check("and opens", s.unlock())

# last, because the watch waits longer each time
for name, key in (("menu", "super+ "), ("overview", "super+Tab"), ("hud", "super+d"), ("quick", "super+a"), ("snap", "Print")):
    check(f"{name} is up", s.open(key, 12) and until(s.cards, 5))
    kill(name)
    check(f"{name} killed while it has the keyboard: it is given back",
          s.modal(False) and until(lambda: s.json("activewindow").get("class") == "box.window", SLOW))
check("the launcher opens again by its key", s.open("super+ ", 12))
s.keys.press("Escape")
s.modal(False)

# What starts draws its first frame out of sight, and an open panel stays.
check("a panel is open", s.open("super+a", 12) and "digitalis-quick" in s.cards())
was = {n: running(*RESIDENTS[n]) for n in ("hud", "menu")}
for words in ("hud restart", "menus restart"):
    s.dg_run(*words.split())
check("the console and the menus are new", not back(was, 8))
check("the panel stays open", not until(lambda: "digitalis-quick" not in s.cards(), 1.5))
s.keys.press("super+ ")
check("a menu that opens closes it", until(lambda: s.cards() == ["digitalis-menu"], 5))
s.keys.press("Escape")
s.modal(False)

# Stopped on purpose, a widget stays away until its key.
STOPPED = (("menu", "menus stop", "super+ "), ("overview", "overview stop", "super+Tab"), ("hud", "hud stop", "super+d"),
           ("quick", "quick stop", "super+a"), ("snap", "shot quit", "Print"))
for _name, words, _key in STOPPED:
    s.dg_run(*words.split())
check("all five are stopped", until(lambda: not any(running(*RESIDENTS[n]) for n, _w, _k in STOPPED), 8))
settle()
check("the watch leaves them", not any(running(*RESIDENTS[n]) for n, _w, _k in STOPPED))
for name, _words, key in STOPPED:
    s.keys.press(key)                                # (it starts first, so longer than s.open() waits)
    check(f"{name} is back by its key", s.modal(True, 12) and until(s.cards, 5) and s.has_keys() and s.ready(name))
    s.keys.press("Escape")
    check("and closes", s.modal(False))

# Esc at once, when the shortcuts are the layer's already and the keys still go to the window behind.
for name, words, key in STOPPED[:4]:
    s.dg_run(*words.split())
    until(lambda name=name: not running(*RESIDENTS[name]), 8)
    s.keys.press(key)
    s.modal(True, 12)
    s.keys.press("Escape")
    check(f"{name} closes by an Esc before it has the keys", s.modal(False))
    s.open(key, 12)
    until(lambda name=name: len(running(*RESIDENTS[name])) == 1, 5)       # not the client too, which passes the key on
    was = running(*RESIDENTS[name])
    s.keys.press("super+ctrl+Escape")
    closed = until(lambda: not s.cards(), 5)
    check(f"{name} closes by Super+Ctrl+Esc, and still runs (closed: {closed}, before {was}, now {running(*RESIDENTS[name])})",
          closed and running(*RESIDENTS[name]) == was)
done()
