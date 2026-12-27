"""The name of an app from its window's class: "com.mitchellh.ghostty" is Ghostty. And who else is logged in."""
from __future__ import annotations

import json
import os
import pwd
import subprocess
from functools import lru_cache

import gi

# GLib 2.80 moved it to GioUnix, and the old place prints a warning.
try:
    gi.require_version("GioUnix", "2.0")
    from gi.repository import Gio, GioUnix
    DesktopAppInfo = GioUnix.DesktopAppInfo
except (ValueError, ImportError):
    from gi.repository import Gio
    DesktopAppInfo = Gio.DesktopAppInfo


@lru_cache(maxsize=64)
def desktop_file(cls: str) -> DesktopAppInfo | None:
    """Return the desktop file of the app that a window of this class belongs to.

    It is asked for by its name alone. A drag calls this, so there is no search through all of them.
    """
    for name in dict.fromkeys((cls, cls.lower(), cls.split(".")[-1].lower())):
        try:
            info = DesktopAppInfo.new(f"{name}.desktop") if name else None
        except TypeError:                   # there is none of that name
            info = None
        if info and info.get_name():
            return info
    return None


def app_name(cls: str) -> str:
    """Return the name in the app's desktop file, or else the last part of the class."""
    info = desktop_file(cls)
    return info.get_name() if info else cls.split(".")[-1].replace("-", " ").replace("_", " ")


def app_icon(cls: str) -> Gio.Icon:
    """Return the icon in the app's desktop file, or the one for a program without any."""
    info = desktop_file(cls)
    return info and info.get_icon() or Gio.ThemedIcon.new("application-x-executable")


def others_here() -> list[str]:
    """Return who else is logged in. logind lets the person at the desk shut down without asking them.

    Call it on a thread: with no answer in time it is as if there was nobody, so the time is generous.
    """
    try:
        got = json.loads(subprocess.run(["loginctl", "list-sessions", "-j"], capture_output=True, text=True, timeout=2, check=True).stdout)
        ids = {s["uid"] for s in got if s["class"].startswith("user") and s["uid"] != os.getuid()}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return []
    names = []
    for uid in sorted(ids):
        try:
            who = pwd.getpwuid(uid)
        except KeyError:
            continue
        names.append(who.pw_gecos.split(",")[0] or who.pw_name)
    return names
