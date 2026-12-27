"""The keyboard layout, named beside a password field: a password typed in the wrong one is refused.

A password shows only as dots, so nothing else would tell. With one layout, nothing shows.
"""
from __future__ import annotations

from gi.repository import Gtk, Pango

from . import hypr


class Layout(Gtk.Button):
    """The name of the layout that is on. A click, or next(), changes to the next one.

    It never takes the focus from the field. `on_caps(bool)` is called when Caps Lock changes, on
    every screen, and once at the start if it is on.
    """

    def __init__(self, on_caps=None) -> None:
        super().__init__(halign=Gtk.Align.CENTER, focusable=False, focus_on_click=False, visible=False)
        self.add_css_class("layout")
        self.set_cursor_from_name("pointer")
        row = Gtk.Box(spacing=8)
        row.append(Gtk.Image(icon_name="input-keyboard-symbolic", pixel_size=16))
        self.name = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, max_width_chars=28)
        row.append(self.name)
        self.set_child(row)
        self.names: list[str] = []
        self.on = 0
        self.connect("clicked", lambda *_: self.next())
        self.on_caps, self.caps = on_caps, False
        self.board = None
        self.watched: list[tuple] = []           # (object, ID of its signal's handler)
        self.connect("notify::root", lambda *_: self.follow())

    def follow(self) -> None:
        """Watch the seat's keyboard, which changes when one is plugged in, for as long as this is in a window."""
        while self.watched:
            what, i = self.watched.pop()
            what.disconnect(i)
        self.board = None
        seat = self.get_display().get_default_seat()
        if self.get_root() is not None and seat is not None:
            self.watched = [(seat, seat.connect(f"device-{what}", lambda *_: self.follow())) for what in ("added", "removed")]
            board = seat.get_keyboard()
            if board is not None and board.find_property("layout-names"):       # GTK before 4.18 doesn't say
                self.board = board
                self.watched += [(board, board.connect(f"notify::{p}", lambda *_: self.show_name())) for p in ("layout-names", "active-layout-index")]
                self.watched.append((board, board.connect("notify::caps-lock-state", lambda *_: self.show_caps())))
                self.show_caps()
        self.show_name()

    def show_name(self) -> None:
        self.names = list(self.board.get_property("layout-names") or ()) if self.board is not None else []
        self.on = self.board.get_property("active-layout-index") if self.names else 0
        many = len(self.names) > 1
        name = self.names[self.on] if many and 0 <= self.on < len(self.names) else ""
        self.name.set_text(name)
        self.update_property([Gtk.AccessibleProperty.LABEL], [f"Keyboard layout: {name}. Change it"])
        self.set_visible(bool(name))

    def show_caps(self) -> None:
        on = bool(self.board and self.board.get_caps_lock_state())
        if on != self.caps:
            self.caps = on
            if self.on_caps is not None:
                self.on_caps(on)

    def next(self) -> None:
        """Change to the next layout, on all keyboards, which may each have another one on."""
        if len(self.names) > 1:
            try:
                hypr.request(f"switchxkblayout all {(self.on + 1) % len(self.names)}", timeout=0.5)
            except OSError:
                pass                             # it still says which one is on
