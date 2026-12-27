"""What the resident widgets share (widgets/common/resident.py), and the menus with it.

A signal is answered every time, a process removes only its own PID file, and a restyle holds the
fades off for a moment and restores them.
"""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading

import _rig
from _rig import check, spin

tmp = _rig.sandbox()
if not _rig.display():
    sys.exit(0)
sys.path.insert(0, str(_rig.REPO / "widgets" / "menu"))
(tmp / "config" / "digitalis" / "current").mkdir(parents=True)
css = tmp / "config" / "digitalis" / "current" / "menu.css"
css.write_text(".menu-card { transition: opacity 100ms; }")
import menu  # noqa: E402
from common import resident, runfiles  # noqa: E402

real, sys.stderr = sys.stderr, open(os.devnull, "w")
came: list[int] = []


def handler():
    came.append(1)
    if len(came) == 2:
        raise ValueError("a palette caught half written")
    return False                                     # what a handler returns is no reason to go


resident.on_signal(signal.SIGUSR1, handler, stay=True)
for n in (1, 2, 3):
    os.kill(os.getpid(), signal.SIGUSR1)
    check(f"signal {n} is answered", spin(1, lambda want=n: len(came) == want))

resident.write_pid("test")
f = tmp / "run" / "digitalis" / "test.pid"
check("the pid file", f.read_text() == str(os.getpid()))
f.write_text("1")
resident.drop_pid("test")
check("another's is left alone", f.exists())
resident.write_pid("test")
resident.drop_pid("test")
check("one's own goes", not f.exists())
resident.write_pid("hud")
check("a screen reader hears a name", resident.GLib.get_prgname() == "System console")
resident.drop_pid("hud")

# The successor writes its number while this process leaves, held up between its look at the file
# and the removal. The successor's must still be there. It is already running and waits for a line,
# because its start can take longer than any wait here.
newer = subprocess.Popen([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from common import resident as r; "
                          "print('up', flush=True); sys.stdin.readline(); print('now', flush=True); r.write_pid('test')",
                          str(_rig.REPO / "widgets")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
newer.stdout.readline()
resident.write_pid("test")
looked, go = threading.Event(), threading.Event()


class Slow(type(tmp)):
    def unlink(self, *a, **k):
        looked.set()
        go.wait(20)
        super().unlink(*a, **k)


run = tmp / "run" / "digitalis"
runfiles.runtime_dir = lambda: Slow(run)
leaving = threading.Thread(target=resident.drop_pid, args=("test",))
leaving.start()
check("(we have looked, and not yet removed it)", looked.wait(10) and f.read_text() == str(os.getpid()))
newer.stdin.write("go\n")
newer.stdin.flush()
newer.stdout.readline()
with contextlib.suppress(subprocess.TimeoutExpired):
    newer.wait(0.2)
go.set()
leaving.join()
newer.wait()
runfiles.runtime_dir = lambda: run
check("nor is the newer one's, written as we leave", f.exists() and f.read_text() == str(newer.pid))

menu.App.builders = lambda self: {}
app = menu.App(None, True)
app.fifo = menu.open_fifo()
app.register(None)
app.activate()
app.open("run")
card, steady = app.win.card, app.win.steady
check("a menu opens", spin(1, app.win.win.get_mapped))
resident.Steady.HOLD_MS = 150
css.write_text(".menu-card { transition: opacity 100ms; color: red; }")
os.kill(os.getpid(), signal.SIGUSR2)
check("a mode switch restyles it with its fades held off", spin(1, lambda: steady.off_id != 0) and card.get_color().red == 1.0)
os.kill(os.getpid(), signal.SIGUSR2)
spin(0.05)
check("a second one meanwhile holds them on", steady.off_id != 0)
check("and they are given back", spin(1, lambda: steady.off_id == 0))


# the menus on their way out: their pid file, socket and FIFO go, unless a newer one of them has put
# its own there
def leaves(newer_one):
    def run_(self, _argv):
        self.server = resident.listen(menu.SOCK)
        if newer_one:
            (run / "menu.pid").write_text("1")
            menu.FIFO.unlink()
            os.mkfifo(menu.FIFO)
            menu.SOCK.unlink()
            menu.SOCK.write_text("")
    menu.App = type("App", (), {"__init__": lambda self, *a: None, "run": run_})
    menu.main()
    return [p.exists() for p in (run / "menu.pid", menu.SOCK, menu.FIFO)]


sys.argv = ["menu.py"]
app.server.close()
for newer_one, what in ((False, "the menus leave nothing behind"), (True, "and nothing of a newer one's is taken")):
    there = leaves(newer_one)
    check(f"{what} (pid file, socket, FIFO: {there})", there == [newer_one] * 3)
sys.stderr = real
sys.exit(_rig.done())
