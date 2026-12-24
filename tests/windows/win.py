"""A plain window, for tests in a compositor of their own."""
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402

app = Gtk.Application(application_id="digitalis.test", flags=Gio.ApplicationFlags.NON_UNIQUE)
app.connect("activate", lambda a: Gtk.ApplicationWindow(application=a, default_width=400, default_height=300).present())
app.run([])
