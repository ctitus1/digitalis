"""Pasting into a password field, only while it is the field that the paste was meant for.

GTK asks the owner of the clipboard for the text, and inserts it when it comes. From a slow program
that can take many seconds. By then the field may ask for something else that it shows in the clear,
or belong to another account. So the caller gives a function `turn()`. Its value changes each time
the field gets another purpose, and is None while nothing may be pasted. A paste that arrives at
another value than it began with is dropped.
"""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402


def guard(text: Gtk.Text, turn) -> None:
    """Check each paste with turn(): by Ctrl+V, Shift+Insert, the menu or a middle click."""
    def paste(clipboard) -> None:
        begun = turn()
        if begun is None:
            return

        def got(clip, res) -> None:
            try:
                words = clip.read_text_finish(res)
            except GLib.Error:                        # the clipboard is empty, or has no text
                return
            if words and turn() == begun:
                text.emit("insert-at-cursor", words)      # replaces the selection, as GTK's own does
        clipboard.read_text_async(None, got)

    def on_paste(t: Gtk.Text) -> None:
        t.stop_emission_by_name("paste-clipboard")
        paste(t.get_clipboard())

    def on_middle(click: Gtk.GestureClick, *_a) -> None:
        click.set_state(Gtk.EventSequenceState.CLAIMED)
        if text.get_settings().get_property("gtk-enable-primary-paste"):
            text.grab_focus_without_selecting()
            paste(text.get_primary_clipboard())

    text.connect("paste-clipboard", on_paste)
    middle = Gtk.GestureClick(button=2, propagation_phase=Gtk.PropagationPhase.CAPTURE)
    middle.connect("pressed", on_middle)
    text.add_controller(middle)
