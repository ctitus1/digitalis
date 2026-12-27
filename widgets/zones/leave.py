"""A way out of fullscreen for a mouse: LEAVE FULLSCREEN, where the pointer rests at the top edge.

A fullscreen window has no title bar, and the bar is behind it. Not over a game: there the pointer
goes to the edge to scroll the map.
"""
from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

from common import env as _env
from gi.repository import Gdk, Gtk
from place import batch, hj

if TYPE_CHECKING:
    from zones import Zones

LayerShell = _env.layer_shell()

REST = 0.4                              # s at the top edge until it shows
REACH = (150, 80)                       # px beside and below it where the pointer keeps it
GAP = 8                                 # px below the edge, where a click stays the app's
GAMES = re.compile(r"^(steam_app_\d+|gamescope|.*\.exe|digitalis\.boot)$")     # as in rules.conf


class Leave:
    def __init__(self, app: Zones) -> None:
        self.app = app
        self.win: Gtk.Window | None = None
        self.addr = ""
        self.since: float | None = None         # when the pointer came to the edge
        self.at: tuple[float, float] | None = None      # where it shows

    def look(self, c: tuple | None, w: dict | None) -> None:
        """Take the pointer and the fullscreen window in front, or None if there is none, at each look."""
        if c is None or w is None or w["address"] != self.addr:
            self.hide()
            self.addr = w["address"] if w else ""
            if c is None or w is None:
                return
        if self.at:
            if abs(c[0] - self.at[0]) > REACH[0] or c[1] - self.at[1] > REACH[1] or self.bar_over(w):
                self.hide()
            return
        x, y = w["at"]
        if not (x <= c[0] < x + w["size"][0] and 0 <= c[1] - y <= 1):
            self.since = None
        elif self.since is None:
            self.since = time.monotonic()
        elif time.monotonic() - self.since >= REST and not GAMES.match(w.get("class") or "") and w.get("contentType") != "game":
            self.show(c, w)

    def hide(self) -> None:
        self.since = self.at = None
        if self.win:
            self.win.destroy()
            self.win = None

    @staticmethod
    def bar_over(w: dict) -> bool:
        """Return whether Super+Z has put the bar over the window. The top edge is then the bar's."""
        return any(ly.get("namespace") == "waybar" and ly["y"] == w["at"][1] and ly["x"] == w["at"][0] for mon in (hj("layers") or {}).values()
                   for name, ls in (mon.get("levels") or {}).items() if name in "23" for ly in ls)

    def show(self, c: tuple, w: dict) -> None:
        if not LayerShell or not LayerShell.is_supported() or self.bar_over(w):
            return
        mon = next((m for m in hj("monitors") or [] if m["id"] == w["monitor"]), None)
        out = next((g for g in Gdk.Display.get_default().get_monitors() if mon and g.get_connector() == mon["name"]), None)
        if not out:
            return
        self.at = (c[0], w["at"][1])
        win = self.win = Gtk.Window(application=self.app, decorated=False)
        win.add_css_class("leave")
        LayerShell.init_for_window(win)
        LayerShell.set_namespace(win, "digitalis-leave")
        LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
        LayerShell.set_monitor(win, out)
        LayerShell.set_exclusive_zone(win, -1)
        LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)
        for edge in (LayerShell.Edge.TOP, LayerShell.Edge.LEFT):
            LayerShell.set_anchor(win, edge, True)
        button = Gtk.Button(label="LEAVE FULLSCREEN", focusable=False)
        button.connect("clicked", self.leave)
        win.set_child(button)
        width = button.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        left = min(max(c[0] - w["at"][0] - width / 2, GAP), w["size"][0] - width - GAP)
        LayerShell.set_margin(win, LayerShell.Edge.TOP, GAP)
        LayerShell.set_margin(win, LayerShell.Edge.LEFT, round(left))
        win.present()

    def leave(self, _button) -> None:
        addr = self.addr
        self.hide()
        batch(f"dispatch focuswindow address:{addr}", "dispatch fullscreenstate 0 0")

    @staticmethod
    def css(p: dict) -> str:
        """Return the style in the colours of a mode: the chip of a drop zone, with the accent as its top rule."""
        return f"""window.leave {{ background: transparent; }}
window.leave button {{ all: unset; padding: 6px 14px 7px; background: {p["bg_alt"]}; color: {p["fg"]};
  border: 1px solid {p["border_strong"]}; border-top: 2px solid {p["primary_fill"]};
  font-family: "{p["font"]}"; font-weight: 600; font-size: 13px; letter-spacing: 2px; }}
window.leave button:hover {{ background: {p["overlay"]}; }}
window.leave button:active {{ background: {p["bg"]}; }}"""
