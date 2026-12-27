"""Whether things may move: one answer for GNOME's setting for less motion and for performance mode.

Both end up in GTK's own setting, gtk-enable-animations. GTK's transitions and revealers obey it by
themselves. Code that moves something itself asks still(), and ends the movement at once.

    follow()                             once, as the app starts. common/env.py does it for every widget
    seconds = motion.length(0.15)        0.0 while nothing should move

Import it after gtk4-layer-shell has been loaded (common/env.py).
"""
from __future__ import annotations

import os
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402

from . import resident, settings  # noqa: E402
from .keep import keep  # noqa: E402

KEY = "gtk-enable-animations"
_kept: list = []


def still() -> bool:
    st = Gtk.Settings.get_default()
    return st is not None and not st.get_property(KEY)


def length(seconds: float) -> float:
    """Return how long a movement of this length takes now."""
    return 0.0 if still() else seconds


def follow() -> None:
    """Switch GTK's animations off in this process for as long as performance mode is on."""
    st = Gtk.Settings.get_default()
    if st is None or _kept:
        return
    conf = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "digitalis"

    def look(*_a) -> None:
        resident.still(settings.read(conf / "state.json")["perf"])
    # `digitalis perf` writes this file after the setting (write_perf in lib/digitalis/effects.py), and hardly anybody else does.
    watch = Gio.File.new_for_path(str(conf / "current" / "perf.conf")).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
    watch.connect("changed", keep(look))
    _kept.append(watch)
    look()
