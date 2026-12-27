"""Loads a widget's style sheet with its text as large as GNOME's setting asks (`digitalis text`).

GTK scales only text that is measured in pt or em. The sheets are in px, as their boxes are, so that a
card is laid out alike everywhere. This multiplies their font sizes. The boxes grow with the text.

    sheets.load(self.css, CURRENT / "hud.css")      again by itself when the setting changes
    width = sheets.px(400)                          for a width that has to hold text

Import it after gtk4-layer-shell has been loaded (common/env.py).
"""
from __future__ import annotations

import re
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from .keep import keep  # noqa: E402

DPI = 96 * 1024                         # gtk-xft-dpi at 100 %
LIMITS = (0.8, 2.0)                     # as TEXT_LIMITS in lib/digitalis/comfort.py
SIZE = re.compile(r"((?:font-size|--[\w-]+-size)\s*:\s*)([\d.]+)px")
_loaded: dict[Gtk.CssProvider, Path] = {}
_stamps: dict[Gtk.CssProvider, tuple | None] = {}             # the files as refresh() loaded them
_told: list = []                        # whom to call after a change


def factor() -> float:
    """Return how large text is, where 1 is the usual size."""
    st = Gtk.Settings.get_default()
    dpi = st.get_property("gtk-xft-dpi") if st else 0
    return max(LIMITS[0], min(LIMITS[1], dpi / DPI)) if dpi > 0 else 1.0


def px(n: float) -> int:
    """Return a width for text that takes n px at the usual size. It never gets narrower."""
    return round(n * max(1.0, factor()))


def scaled(sheet: str) -> str:
    """Return a sheet with its font sizes at factor()."""
    f = factor()
    return sheet if f == 1 else SIZE.sub(lambda m: f"{m[1]}{float(m[2]) * f:.2f}px", sheet)


def load(css: Gtk.CssProvider, path: Path) -> bool:
    """Load a sheet, and return whether that went well. The provider keeps what it had if it didn't."""
    if css not in _loaded:
        when_changed(lambda: load(css, _loaded[css]))
    _loaded[css] = path
    try:
        css.load_from_string(scaled(path.read_text()))       # load_from_path() empties it if the file is missing
    except (OSError, UnicodeDecodeError, GLib.Error):
        return False
    return True


def refresh(css: Gtk.CssProvider, path: Path) -> bool:
    """Load a sheet if its file has changed since the last call, and return whether that was so.

    Without the file, a window still gets a dark ground and light text.
    """
    try:
        st = path.stat()
        stamp = st.st_mtime_ns, st.st_size
    except OSError:
        stamp = None
    if css in _stamps and _stamps[css] == stamp:
        return False
    if stamp is None:
        css.load_from_string("window { background: #1d1b19; color: #f0ece9; }")
    elif not load(css, path):
        return False
    _stamps[css] = stamp
    return True


def when_changed(fn) -> None:
    """Call fn() after each change of the setting."""
    if not _told and (st := Gtk.Settings.get_default()):
        st.connect("notify::gtk-xft-dpi", keep(lambda *_a: [f() for f in list(_told)] and None))
    _told.append(fn)
