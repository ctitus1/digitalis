#!/usr/bin/env python3
"""Level in templates/rhythmbox-plugin.py, the plugin's volume, against a stand-in player."""
import sys
import types
from pathlib import Path

import gi

try:
    gi.require_version("Gtk", "3.0")
    gi.require_version("Peas", "1.0")
except ValueError as e:
    print(f"  skipped: {e} (sudo apt install gir1.2-peas-1.0)")
    sys.exit(0)
from gi.repository import GLib, GObject  # noqa: E402

plugin = types.ModuleType("plugin")
source = Path(__file__).resolve().parents[2] / "templates" / "rhythmbox-plugin.py"
exec(compile(source.read_text().replace("{{current}}", "/nonexistent"), str(source), "exec"), plugin.__dict__)


class RBPlayerGstMulti(GObject.Object):
    __gtype_name__ = "RBPlayerGstMulti"
    __gsignals__ = {"playing-stream": (GObject.SignalFlags.RUN_FIRST, None, ())}


class Player(GObject.Object):
    __gsignals__ = {"playing-changed": (GObject.SignalFlags.RUN_FIRST, None, (bool,))}
    player = GObject.Property(type=GObject.Object)
    volume = GObject.Property(type=float, default=0.125)

    def __init__(self):
        super().__init__()
        self.player, self.writes = RBPlayerGstMulti(), 0

    def set_volume(self, v):
        self.writes += 1
        self.volume = v


def turn():
    while GLib.MainContext.default().iteration(False):
        pass


def fresh():
    p = Player()
    return p, plugin.Level(p)


p, level = fresh()
assert abs(level.get() - 0.5) < 1e-6, "a linear 0.125 is half way on the slider"

for k in range(20):                              # a drag: one write a turn of the loop, the last level
    level.set(0.5 + k / 100)
turn()
assert p.writes == 1 and abs(level.get() - 0.69) < 1e-6

p.volume = 0.001                                 # from outside (MPRIS): taken as the new level
assert abs(level.want - 0.001) < 1e-9

p, level = fresh()                               # a song starts, the server restores another level
p.player.emit("playing-stream")
p.volume = 0.9
turn()
assert abs(p.volume - 0.125) < 1e-6, "the chosen level comes back"

p.volume = 0.9                                   # the restore is read back, and the slider moves first
level.set(0.3)
turn()
assert abs(p.volume - 0.027) < 1e-6
level.settled()
turn()
p.volume = 0.5
assert abs(level.want - 0.5) < 1e-9, "later changes from outside still count"

p, level = fresh()                               # switched off with a write on its way: it never lands
p.player.emit("playing-stream")
level.close()
turn()
assert p.writes == 0
print("  Level: scale, drag, restore, restore against a drag, close")
