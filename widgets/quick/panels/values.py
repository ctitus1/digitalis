"""What the panels' readings and choices share: put, colour and say, and Choice for commands."""
from __future__ import annotations

import re

from gi.repository import GLib, Gtk

from .core import PALETTE, bg

NONE = "—"                                    # no reading, or not yet
STATES = ("warn", "bad", "none")


def put(w: Gtk.Label, text: str, state: str = "") -> None:
    """Show a figure and its state: "warn", "bad" (labels.level) or "". NONE is always grey."""
    w.set_text(text)
    colour(w, "none" if text == NONE else state)


def colour(w: Gtk.Widget, state: str) -> None:
    """Give a figure or its meter one class of STATES, or none."""
    for c in STATES:
        (w.add_css_class if c == state else w.remove_css_class)(c)


def say(w: Gtk.Label, text: str) -> None:
    """Set a note's text. Hide the note without any. Text in `backquotes` is in the mono font."""
    mono = GLib.markup_escape_text((PALETTE.get().get("fonts") or {}).get("mono") or "monospace")
    w.set_markup(re.sub(r"`([^`]+)`", rf'<span font_family="{mono}">\1</span>', GLib.markup_escape_text(text)))
    w.set_visible(bool(text))


class Choice:
    """Runs the commands of one control one at a time, and of those that wait only the last.

    On a thread each, two quick clicks could finish in the wrong order.
    """

    def __init__(self, command, done, *held):
        """Prepare the control.

        Args:
            command: Gets the value, off the UI thread.
            done: Gets the last result or exception, on the UI thread.
            held: The controls (Seg, Toggle) that keep the user's choice meanwhile.
        """
        self.command, self.done, self.held = command, done, held
        self.busy, self.waiting = False, None

    def __call__(self, value) -> None:
        if self.busy:
            self.waiting = (value,)
            return
        self.busy = True
        bg(lambda: self.command(value), self._done)

    def _done(self, res) -> None:
        self.busy = False
        if self.waiting is not None:
            (value,), self.waiting = self.waiting, None
            self(value)
            return
        for w in self.held:
            w.waiting = 0                          # each click had counted one
        self.done(res)
