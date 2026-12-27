"""The list that Alt+Tab shows while Alt is held: every window, those of this workspace first.

recent.py decides the order and where the keys are. This draws it, in the menus' own look (menu.css). It takes no
key: Alt+Tab and the release of Alt come as events of Hyprland's. A click on a row goes there.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
from common import env as _env, sheets  # noqa: E402
from common.apps import app_icon, app_name  # noqa: E402
from gi.repository import Gdk, Gtk, Pango  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable

    from zones import Zones

LayerShell = _env.layer_shell()
CSS = Path.home() / ".config" / "digitalis" / "current" / "menu.css"
MOST = 12                               # rows at a time, with the chosen one among them
NAME = 48                               # characters of a title at most


def label(cls: str, text: str, most: int = 0, **more) -> Gtk.Label:
    """Return a label that is cut after `most` characters. 0 never cuts it."""
    if most:
        more |= {"ellipsize": Pango.EllipsizeMode.END, "max_width_chars": most}
    out = Gtk.Label(label=text, xalign=0, **more)
    out.add_css_class(cls)
    return out


def where(ws: dict) -> str:
    """Return how the launcher names a workspace too."""
    name = ws.get("name", "")
    return "Scratchpad" if name == "special:scratch" else name[8:] if name.startswith("special:") else f"Workspace {name}"


class Switcher:
    def __init__(self, app: Zones, chosen: Callable[[str], None]) -> None:
        self.app, self.chosen = app, chosen
        self.win: Gtk.Window | None = None
        self.css: Gtk.CssProvider | None = None
        self.shown: list[str] = []              # the addresses of the rows

    def hide(self) -> None:
        if self.win:
            self.win.destroy()
            self.win = None

    def show(self, windows: list[dict], at: int, here: int, screen: str) -> None:
        """Show the windows with number `at` lit. `here` is the workspace that needs no name, `screen` the port to show it on."""
        if not LayerShell or not LayerShell.is_supported():
            return
        if not self.win and not self.build(screen):
            return
        first = max(0, min(at - MOST // 2, len(windows) - MOST))
        rows = windows[first:first + MOST]
        self.status.set_label(f"{at + 1} / {len(windows)}")
        if (addresses := [k["address"] for k in rows]) != self.shown:
            self.list.remove_all()
            for k in rows:
                self.list.append(self.row(k, here))
            self.shown = addresses
        self.list.select_row(self.list.get_row_at_index(at - first))
        self.win.present()

    def build(self, screen: str) -> bool:
        display = Gdk.Display.get_default()
        out = next((m for m in display.get_monitors() if m.get_connector() == screen), None)
        if out is None:
            return False
        if self.css is None:
            self.css = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(display, self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        if not sheets.load(self.css, CSS):
            print(f"zones: switcher: {CSS} can't be read", file=sys.stderr, flush=True)
            return False
        self.shown = []
        win = self.win = Gtk.Window(application=self.app, decorated=False)
        win.add_css_class("menu-win")
        LayerShell.init_for_window(win)
        LayerShell.set_namespace(win, "digitalis-switcher")
        LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
        LayerShell.set_monitor(win, out)
        LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=40, margin_bottom=48, margin_start=36, margin_end=36,
                       width_request=min(600, out.get_geometry().width - 80))
        card.add_css_class("menu-card")
        head = Gtk.Box()
        head.add_css_class("menu-head")
        head.append(label("menu-tab", "WINDOWS"))
        self.status = label("menu-status", "", hexpand=True)
        self.status.set_xalign(1)
        head.append(self.status)
        self.list = Gtk.ListBox(can_focus=False)
        self.list.add_css_class("menu-list")
        self.list.connect("row-activated", lambda _list, row: self.chosen(self.shown[row.get_index()]))
        foot = Gtk.Box(halign=Gtk.Align.FILL)
        foot.add_css_class("menu-foot")
        foot.append(label("menu-note", "Let go of Alt to go there", hexpand=True))
        for key, does in (("TAB", "NEXT"), ("ESC", "STAY HERE")):
            hint = Gtk.Box(valign=Gtk.Align.CENTER)
            hint.add_css_class("menu-does")
            hint.append(label("menu-key", key))
            hint.append(label("menu-keyword", does))
            foot.append(hint)
        for part in (head, self.list, foot):
            card.append(part)
        win.set_child(card)
        return True

    @staticmethod
    def row(k: dict, here: int) -> Gtk.ListBoxRow:
        cls = k.get("class") or k.get("initialClass") or ""
        app, line = app_name(cls), Gtk.Box()
        title = " ".join((k.get("title") or app or "Untitled").split())
        icon = Gtk.Image(gicon=app_icon(cls), pixel_size=20)
        icon.add_css_class("menu-icon")
        line.append(icon)
        line.append(label("menu-label", title, NAME))
        if app and app.lower() != title.lower():
            line.append(label("menu-sub", app, 20))
        line.append(Gtk.Box(hexpand=True))
        if k["workspace"]["id"] != here:
            line.append(label("menu-hint", where(k["workspace"]), 20))
        return Gtk.ListBoxRow(child=line, can_focus=False)
