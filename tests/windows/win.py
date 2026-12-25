"""A plain window, for tests in a compositor of their own. win.py 600x400 has that as its smallest size."""
import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402


def activate(app: Gtk.Application) -> None:
    win = Gtk.ApplicationWindow(application=app, default_width=400, default_height=300)
    if sys.argv[1:]:
        box = Gtk.Box()
        box.set_size_request(*(int(v) for v in sys.argv[1].split("x")))
        win.set_child(box)
    win.present()


app = Gtk.Application(application_id="digitalis.test", flags=Gio.ApplicationFlags.NON_UNIQUE)
app.connect("activate", activate)
app.run([])
