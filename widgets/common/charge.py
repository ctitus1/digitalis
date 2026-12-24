"""The mark for the charger: a bolt while it charges, a plug when it's full or held at a limit.

On battery there is none. The drawings are in assets/marks. The bar is too small for them, and has
the same two as characters of its font (templates/waybar-config.jsonc).
"""
from __future__ import annotations

from pathlib import Path

from gi.repository import Gio, Gtk

MARKS = Path(__file__).resolve().parents[2] / "assets" / "marks"
STATES = {"Charging": "charging", "Full": "plugged", "Not charging": "plugged"}        # from the kernel's status


class Mark(Gtk.Image):
    """The mark as an image, hidden on battery. Its colour is that of `.charge-mark`.

    It has no name for screen readers, because the text beside it gives the state.
    """

    def __init__(self, size: int = 16) -> None:
        super().__init__(pixel_size=size, visible=False, valign=Gtk.Align.CENTER, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.add_css_class("charge-mark")
        self.state = ""

    def show_state(self, status: str) -> None:
        state = STATES.get(status, "")
        if state != self.state:
            self.state = state
            if state:
                self.set_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(str(MARKS / f"{state}-symbolic.svg"))))
            self.set_visible(bool(state))
