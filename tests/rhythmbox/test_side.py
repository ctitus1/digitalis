#!/usr/bin/env python3
"""The Rhythmbox plugin's side pane (Side in templates/rhythmbox-plugin.py), with stand-ins.

It needs no Rhythmbox, but a display: GTK 3 makes no widget without one. It shows no window.
"""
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
from gi.repository import GLib, Gtk  # noqa: E402

if not Gtk.init_check()[0]:
    print("  skipped: no display, and GTK 3 makes no widget without one")
    sys.exit(0)

plugin = types.ModuleType("plugin")
source = Path(__file__).resolve().parents[2] / "templates" / "rhythmbox-plugin.py"
exec(compile(source.read_text().replace("{{current}}", "/nonexistent"), str(source), "exec"), plugin.__dict__)


class Box:
    shown = True
    get_visible = lambda self: self.shown

    def set_visible(self, on):
        self.shown = on


class Paned:
    pos, height = None, 1
    get_allocated_height = lambda self: self.height

    def set_position(self, y):
        self.pos = y


side = plugin.Side.__new__(plugin.Side)
side.paned, side.box, side.model, side.handlers, side.placing = Paned(), Box(), Gtk.ListStore(str), [], 0
side.looking = 0
wanted = {"on": True}
side.settings = types.SimpleNamespace(get_boolean=lambda key: wanted["on"])

side.look()
assert not side.box.shown, "an empty queue takes no room"
row = side.model.append(["a song"])
side.look()
assert side.box.shown and side.paned.pos is None, "a pane that isn't laid out yet has no quarter"
side.paned.height = 800
side.sized()
loop = GLib.MainContext.default()
while side.placing:
    loop.iteration(True)
assert side.paned.pos == 600, "a quarter of the height"
side.paned.pos = 300                             # you drag the divider, and queue another song
side.model.append(["another"])
side.look()
assert side.paned.pos == 300, "a height you chose stays"
side.model.clear()
side.look()
assert not side.box.shown


class Queue:
    """Rhythmbox's own model: it says a row goes, and then counts one fewer."""
    songs = 1
    iter_n_children = lambda self, _it: self.songs


side.model = Queue()
side.look()
assert side.box.shown
side.left()                                      # its row-deleted
side.left()                                      # and one more, as for a queue cleared
side.model.songs = 0
while loop.iteration(False):
    pass
assert not side.box.shown and not side.looking, "the last song left: the pane goes"
side.model.songs = 1
side.look()
looks: list = []
side.look = lambda *_a: looks.append(1)
side.left()
side.paned.remove = side.paned.pack2 = side.box.remove = lambda *_a: None
side.queue, side.packing = None, ()
side.close()                                     # turned off before that look: it doesn't come any more
for _ in range(20):                              # GTK may have something of its own to do
    loop.iteration(False)
assert not side.looking and not looks
del side.look
side.box, side.model = Box(), Gtk.ListStore(str)
wanted["on"] = False                             # the queue as a page of its own
side.model.append(["a song"])
side.look()
assert not side.box.shown

column, cells = Gtk.TreeViewColumn(), [Gtk.CellRendererText(), Gtk.CellRendererPixbuf(), Gtk.CellRendererText(xpad=2)]
for cell in cells:
    column.pack_start(cell, False)
plugin.Side.space(types.SimpleNamespace(get_columns=lambda: [column]))
assert cells[1].props.width == 16 + 6 and column.get_spacing() == 0 and cells[0].props.width == -1, "8 px from icon to name"
