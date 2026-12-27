# long, covers: widgets/common/modal.py widgets/common/hypr.py widgets/overview/ widgets/menu/ widgets/hud/ widgets/quick/ widgets/osd/ lib/digitalis/residents.py lib/digitalis/hypr.py lib/digitalis/relay.py
"""A key pressed while Hyprland stands still, as on a busy GPU: what it opens is there once Hyprland goes on.

It has the keyboard too, so no shortcut acts on the windows behind it. When it closes, the keyboard goes
to the window in front, also if that one has just opened.
"""
import contextlib
import os
import signal
import subprocess
from pathlib import Path

from _rig import DG, SAY, Keyboard, Session, check, done, enter, running, time, until

STILL_S = 2.3                     # longer than the widgets' requests to Hyprland wait

enter(__file__)
s = Session()
s.window("one")
hyprland, = running("Hyprland")


@contextlib.contextmanager
def standing(*others: int):
    for pid in (hyprland, *others):
        os.kill(pid, signal.SIGSTOP)
    try:
        yield
        time.sleep(STILL_S)
    finally:
        for pid in (hyprland, *others):
            os.kill(pid, signal.SIGCONT)


for name, command in (("overview", "overview"), ("launcher", "launcher"), ("console", "hud")):
    for f in SAY.glob("has-keys-*"):
        f.unlink(missing_ok=True)
    with standing():
        s.dg_start(command)       # what the key runs: it waits for the widget
    check(f"{name} opens, and has the keyboard", s.modal(True) and until(s.cards) and s.has_keys())
    s.keys.press("Escape")
    check(f"and {name} closes", s.modal(False) and until(lambda: not s.cards()))

menu, = running("menu.py")
s.open("super+ ")
with standing(menu):                  # it waits for the same GPU
    release = s.dg_start("modal", "release")
ended = release.wait(20)
check("Super+Ctrl+Esc closes a launcher that stood still too, and doesn't end it", until(lambda: not s.cards()) and running("menu.py") == [menu] and ended == 0)

s.open("super+/")
rows = s.card()["rows"]
s.keys.press("Escape")
s.modal(False)
until(lambda: not s.cards())
with standing():
    s.dg_start("keys")
check(f"the cheat sheet has its {rows} rows", rows and until(s.cards) and until(lambda: s.card()["rows"] == rows))
s.keys.press("Escape")
s.modal(False)
until(lambda: not s.cards())

with standing():
    p = subprocess.Popen([DG, "quick", "audio"], stderr=subprocess.PIPE, text=True, env={"HOME": str(Path.home()), "PATH": "/usr/bin:/bin"})
said = p.communicate(timeout=30)[1].strip()
check(f"a command from ssh or cron finds the desktop ({said})", p.returncode == 0 and until(lambda: "digitalis-quick" in s.cards()))
s.keys.press("Escape")
s.modal(False)
until(lambda: not s.cards())

s.keys = Keyboard("us,de")
s.keys.press("shift")             # Hyprland's main keyboard is the one used last
main = lambda: next(k["active_keymap"] for k in s.json("devices")["keyboards"] if k["main"])
was = main()
with standing():
    os.spawnl(os.P_WAIT, "/bin/bash", "bash", str(Path.home() / ".config/hypr/scripts/hwkeys.sh"), "layout")
check(f"the key for the next layout goes on from {was}", until(lambda: main() != was, 4))
s.keys = Keyboard()

here = lambda: (s.json("activeworkspace")["id"], s.json("activewindow").get("class"))
s.do("workspace 2")
s.window("two")
for name, key in (("overview", "super+Tab"), ("launcher", "super+ ")):
    s.do("workspace 1")
    until(lambda: here() == (1, "one"))
    s.open(key)
    s.do("workspace 2")
    with standing():
        pass
    until(lambda: not s.cards())
    check(f"a workspace switched to under the {name} stays, with its window {here()}", until(lambda: here() == (2, "two")) and not until(lambda: here() != (2, "two"), 1))

s.open("super+ ")
s.window("three")
s.keys.press("Escape")
check("a window that opened under the launcher has the keyboard after it", until(lambda: here() == (2, "three") and not s.cards(), 5))
done()
