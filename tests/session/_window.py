"""A plain window for the rig.

usage: _window.py APP_ID [stubborn] [greedy] [magenta | stripes | glass] [keys] [title=…]

  stubborn   stays when asked to close
  greedy     wants the desktop's shortcuts for itself, like a VM or a remote desktop
  magenta    has that colour all over
  stripes    is black and white, in upright stripes of 40 px
  glass      is see-through all over
  keys       writes down each key that it gets (/run/box/keys)
  title=…    has that title
"""
import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

GLib.set_prgname(sys.argv[1])
Gtk.init()
win = Gtk.Window(title=next((w[6:] for w in sys.argv[2:] if w.startswith("title=")), sys.argv[1]), default_width=400, default_height=300)
loop = GLib.MainLoop()
win.connect("close-request", lambda *_: "stubborn" in sys.argv or loop.quit())
GROUNDS = {"magenta": "#ff00ff", "stripes": "repeating-linear-gradient(to right, #000 0 40px, #fff 40px 80px)", "glass": "transparent"}
if ground := next((GROUNDS[w] for w in sys.argv[2:] if w in GROUNDS), ""):
    css = Gtk.CssProvider()
    css.load_from_string(f"window {{ background: {ground}; }}")
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 900)
if "keys" in sys.argv:
    def note(_c, keyval, *_a) -> None:
        with open("/run/box/keys", "a") as f:
            f.write(Gdk.keyval_name(keyval) + " ")
    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", note)
    win.add_controller(keys)
win.present()
if "greedy" in sys.argv:
    GLib.timeout_add(100, lambda: win.get_surface().inhibit_system_shortcuts(None))
loop.run()
