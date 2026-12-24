"""TIME: the clock, the month and do not disturb. Not named calendar.py, as Python has one."""
from __future__ import annotations

import time

from gi.repository import GLib, Gtk

from common.labels import SEP

from .core import Reader, run
from .ui import lbl, no_tooltips, note, switch_row, Toggle
from .values import Choice, say
from .base import Panel


class Calendar(Panel):
    name = "calendar"
    ahead = True
    # No interval: the clock has a timer of its own. See next_second.

    def build(self) -> None:
        self.time = lbl("", "quick-big")
        self.date = lbl("", "quick-status")
        self.cal = Gtk.Calendar()
        self.cal.set_show_week_numbers(True)
        self.cal.add_css_class("quick-cal")
        # The arrow keys change the panel, so the days get no focus. Tab still reaches the buttons
        # for the month and the year.
        self.cal.set_focusable(False)
        no_tooltips(self.cal)
        b = self.cal.get_first_child().get_first_child()
        while b is not None:
            if isinstance(b, Gtk.Button):
                b.set_cursor_from_name("pointer")
            b = b.get_next_sibling()
        # Do not disturb is mako's "dnd" mode. With it, templates/mako hides every notification.
        self.dnd = Toggle(self.set_dnd)
        self.dnd.set_sensitive(False)              # until its state is known
        self.dnd_to = Choice(lambda on: run("makoctl", "mode", "-a" if on else "-r", "dnd", timeout=3), self.dnd_set, self.dnd)
        self.dnd_err = note(bad=True)
        self.dnd_reader = Reader(self.read_dnd, self.reading("dnd", self.show_dnd))
        self.dnd_note = note()
        self.second = 0                            # the timer of next_second
        for w in (self.time, self.date, self.cal, switch_row("Do not disturb", self.dnd), self.dnd_err, self.dnd_note):
            self.body.append(w)
        self.foot("World clocks, alarms and timers", lambda: self.open_app("gnome-clocks"), needs="gnome-clocks")

    @staticmethod
    def read_dnd() -> bool | None:
        ok, said = run("makoctl", "mode", timeout=3)
        return ("dnd" in said.split()) if ok else None

    def set_dnd(self, on: bool) -> None:
        self.dnd_reader.stale()
        self.dnd_to(on)

    def dnd_set(self, res) -> None:
        ok = isinstance(res, tuple) and res[0]
        say(self.dnd_err, "" if ok else "Do not disturb didn't change.")
        self.dnd_reader.stale()
        self.dnd_reader()

    def show_dnd(self, on) -> None:
        known = isinstance(on, bool)
        self.dnd.set_sensitive(known)                # without mako, there is nothing to switch
        if known:
            self.dnd.display(on)
        self.dnd_note.set_text("" if known else "The notification service isn't answering. Still trying…")
        self.dnd_note.set_visible(not known)

    def opened(self) -> None:
        # The C library reads the time zone once. This process can be as old as the session.
        time.tzset()
        y, m, d = time.localtime()[:3]
        now = GLib.DateTime.new_local(y, m, d, 12, 0, 0)
        # set_date is the new name of select_day, since 4.20. That one now prints a warning.
        (self.cal.set_date if hasattr(self.cal, "set_date") else self.cal.select_day)(now)
        self.at = 0.0
        say(self.dnd_err, "")
        self.expect("dnd")
        self.refresh()
        self.next_second()

    def next_second(self) -> None:
        """Set a timer for just after the next second begins.

        A plain 1000 ms timer drifts, so it would skip a second now and then or show one twice.
        """
        if self.second:
            GLib.source_remove(self.second)
        self.second = GLib.timeout_add(1000 - int(time.time() * 1000) % 1000 + 4, self._second)

    def _second(self) -> bool:
        self.second = 0
        if self.app.shown and self.app.current == self.name:
            try:
                self.refresh()
            finally:                           # also after an error, or the clock stops
                self.next_second()
        return False

    def closed(self) -> None:
        if self.second:
            GLib.source_remove(self.second)
            self.second = 0

    def refresh(self) -> None:
        now = time.localtime()
        self.time.set_text(time.strftime("%H:%M:%S", now))
        # No week number: the calendar has it, and its weeks begin on the locale's first day, not on
        # ISO's Monday.
        self.date.set_text(time.strftime(f"%A %-d %B %Y{SEP}day %-j", now))
        self.sub(time.strftime("%Z", now))
        if time.monotonic() - getattr(self, "at", 0.0) > 5:      # makoctl is a process: not every second
            self.at = time.monotonic()
            self.dnd_reader()
