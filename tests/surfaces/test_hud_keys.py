"""The console's cards from the keyboard (widgets/hud/hud.py).

Tab stops at a panel or a row that opens something, in both directions, and Enter opens it.
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

import _rig
from _rig import check

_rig.sandbox()
if not _rig.display():
    sys.exit(0)
sys.path.insert(0, str(_rig.REPO / "widgets" / "hud"))
import hud  # noqa: E402
from gi.repository import Gdk, Gtk  # noqa: E402

opened = []
h = SimpleNamespace(hints={}, lbl=hud.Hud.lbl, clickable=hud.Hud.clickable)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
card, _ = hud.Hud.panel(h, "MEMORY", action=lambda: opened.append("card"), hint="BTOP")
plain, inside = hud.Hud.panel(h, "POWER")
row = hud.Hud.kv(h, inside, "address", action=lambda: opened.append("row")).get_parent()
hud.Hud.kv(h, inside, "battery")
button = Gtk.Button(label="MUTE")
for w in (card, plain, button):
    box.append(w)
win = Gtk.Window(child=box)
win.present()
check("the window came up", _rig.spin(5, lambda: win.is_active() and win.get_mapped()))
win.set_focus(None)
TAB, BACK = (Gdk.KEY_Tab, 0), (Gdk.KEY_ISO_Left_Tab, int(Gdk.ModifierType.SHIFT_MASK))


def at(press, want) -> bool:
    _rig.keys(press)
    return _rig.spin(2, lambda: win.get_focus() is want)


check("Tab stops at the card first", at(TAB, card))
_rig.keys((Gdk.KEY_Return, 0))
check("and Enter opens it", _rig.spin(2, lambda: opened == ["card"]))
check("then at the row that does something", at(TAB, row))
check("not at one that doesn't, nor at the panel round them", at(TAB, button))
check("and the same way back", at(BACK, row) and at(BACK, card))
row.set_focusable(False)                             # the address, offline
check("a row that answers nothing for now is passed over", at(TAB, button))
sys.exit(_rig.done())
