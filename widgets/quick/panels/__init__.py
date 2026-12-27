"""The bar's panels, a module for each, and what they share. widgets/quick/quick.py runs them.

    core      paths, settings files, programs and reads off the UI thread, Hyprland's socket
    ui        the controls and rows that a panel is built from
    base      Panel, and Part, a section of the user's own in MEDIA
    values    readings with a state, and Choice for a control's commands
    hover     which module of the bar the pointer rests on
    registry  the list of panels, their names and widths, and quick.local.py
    app       the window that they all hang in
    mpris     the players on the session bus, for MEDIA and AUDIO
    wallpaper DISPLAY's wallpaper section
    screenmap the picture of how the screens lie, for SCREENS and its window (widgets/screens)
    audio, display, network, bluetooth, power, clock (TIME), media, system, ai, lighting, screens: one each

Importing this package puts widgets/ on the path, for `common`, and loads gtk4-layer-shell, which
has to come before GTK.
"""
import sys
from pathlib import Path

if (_widgets := str(Path(__file__).resolve().parents[2])) not in sys.path:
    sys.path.insert(0, _widgets)
from common import env as _env  # noqa: E402  (before GTK)

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_foreign("cairo")            # for Quick.update_region
