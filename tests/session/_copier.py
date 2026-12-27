"""A program that copies: a window that puts on the clipboard what its standard input says.

Each line is {"TYPE": "text", …}, one entry for each type it offers, or {} to empty the clipboard. For image/png
the text is the width of a square picture. It writes "done" once it has the clipboard.
"""
import json
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

GLib.set_prgname(sys.argv[1])
Gtk.init()
win = Gtk.Window(title=sys.argv[1], default_width=400, default_height=300)
loop = GLib.MainLoop()
win.connect("close-request", lambda *_: loop.quit())
clip = win.get_display().get_clipboard()


def take(channel, *_) -> bool:
    line = channel.readline()
    if not line:
        return False
    offers = json.loads(line)
    clip.set_content(Gdk.ContentProvider.new_union([
        Gdk.ContentProvider.new_for_bytes(kind, picture(int(text)) if kind.endswith("/png") else GLib.Bytes.new(text.encode()))
        for kind, text in offers.items()]) if offers else None)
    print("done", flush=True)
    return True


def picture(size: int) -> GLib.Bytes:
    return Gdk.MemoryTexture.new(size, size, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(b"\x20\x90\x40" * size * size), 3 * size).save_to_png_bytes()


GLib.io_add_watch(GLib.IOChannel.unix_new(0), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, lambda *_: take(sys.stdin))
win.present()
loop.run()
