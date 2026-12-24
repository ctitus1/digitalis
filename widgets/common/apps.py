"""The name of an app from its window's class: "com.mitchellh.ghostty" is Ghostty."""
from __future__ import annotations

from functools import lru_cache

import gi

# GLib 2.80 moved it to GioUnix, and the old place prints a warning.
try:
    gi.require_version("GioUnix", "2.0")
    from gi.repository import GioUnix
    DesktopAppInfo = GioUnix.DesktopAppInfo
except (ValueError, ImportError):
    from gi.repository import Gio
    DesktopAppInfo = Gio.DesktopAppInfo


@lru_cache(maxsize=64)
def app_name(cls: str) -> str:
    """Return the name in the app's desktop file, or else the last part of the class.

    The file is asked for by its name alone. A drag calls this, so there is no search through all
    of them.
    """
    last = cls.split(".")[-1]
    for name in dict.fromkeys((cls, cls.lower(), last.lower())):
        try:
            info = DesktopAppInfo.new(f"{name}.desktop") if name else None
        except TypeError:                   # there is none of that name
            info = None
        if info and info.get_name():
            return info.get_name()
    return last.replace("-", " ").replace("_", " ")
