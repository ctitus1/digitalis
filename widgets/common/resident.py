"""What each resident widget needs: signals, its PID file, new colours in one frame, spoken names.

Import it after gtk4-layer-shell has been loaded (common/env.py).

    resident.on_signal(signal.SIGTERM, app.quit)                 the first time only
    resident.on_signal(signal.SIGUSR2, self.restyle, stay=True)  each time, also after an error
    resident.write_pid("hud") … resident.drop_pid("hud")        after on_signal: who finds it sends signals
    srv = resident.listen(SOCK)      after write_pid; drop_pid("snap", SOCK) removes it too
    self.steady = resident.Steady() … with self.steady: self.load_css()
    resident.name_it(button, "Next track")                      for a button with only a glyph
"""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .keep import keep  # noqa: E402
from .runfiles import drop_pid, listen, write_pid  # noqa: E402, F401

# GLib 2.80 moved its Unix functions to GLibUnix, and the old names print a warning.
try:
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix
    signal_add, fd_add_full = GLibUnix.signal_add, GLibUnix.fd_add_full
except (ValueError, ImportError):
    signal_add, fd_add_full = GLib.unix_signal_add, GLib.unix_fd_add_full


# The opacity of a window that must be drawn but not seen: one that closes or is drawn ahead.
# It is one step of 255 and not 0, because GTK sends no frame for a window at 0. The last picture
# of a closed one stayed on the screen until it was unmapped, up to 0.6 s later.
UNSEEN = 1 / 255
# The layer's name meanwhile. Under its own name it would close the open bar panel (CLOSES in
# widgets/quick/panels/hover.py).
WARMING = "digitalis-warming"


def on_signal(sig: int, handler, stay: bool = False) -> None:
    """Run handler() on the main loop when the signal comes, the first time only.

    With stay, it runs each time, whatever it returns or raises (common/keep.py says why).
    """
    if stay:
        signal_add(GLib.PRIORITY_DEFAULT, sig, keep(lambda: (handler(), True)[1], getattr(handler, "__qualname__", None)))
    else:
        signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: (handler(), False)[1])


def name_it(widget: Gtk.Widget, text: str) -> None:
    """Tell screen readers what a control that shows only a glyph is called.

    GTK names a button after its label, so that relation is removed first.
    """
    widget.reset_relation(Gtk.AccessibleRelation.LABELLED_BY)
    widget.update_property([Gtk.AccessibleProperty.LABEL], [text])


class Steady:
    """Load new styles so that all their colours show in the same frame.

    A reload starts the transitions of a sheet again: for 120 ms the controls faded from the old
    accent, beside a frame that had the new one. This turns transitions off while the sheets load
    and for HOLD_MS afterwards, also after an error. IRIDIUM restyles about every 330 ms, so
    they stay off throughout.
    """
    HOLD_MS = 450

    def __init__(self) -> None:
        self.css: Gtk.CssProvider | None = None
        self.off_id = 0

    def __enter__(self) -> None:
        if self.css is None:
            self.css = Gtk.CssProvider()
            self.css.load_from_string("* { transition: none; }")
        if self.off_id:
            GLib.source_remove(self.off_id)
            self.off_id = 0
        else:
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def __exit__(self, *_exc) -> None:
        self.off_id = GLib.timeout_add(self.HOLD_MS, self._off)

    def _off(self) -> bool:
        self.off_id = 0
        Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), self.css)
        return False
