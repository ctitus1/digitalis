"""TIME: the clock, the month and do not disturb. Not named calendar.py, as Python has one."""
from __future__ import annotations

import contextlib
import re
import time

from gi.repository import Gio, GLib, Gtk

from common.labels import SEP

from .core import bg, Reader, run
from .ui import box, lbl, no_tooltips, note, press, switch_row, Toggle
from .values import Choice, say
from .base import Panel

MAKO = "org.freedesktop.Notifications"

class Calendar(Panel):
    name = "calendar"
    ahead = True
    # No interval: the clock has a timer of its own. See next_second.

    def build(self) -> None:
        self.time = lbl("", "quick-big")
        self.date = lbl("", "quick-status")
        # Back from another day, month or year. The row has its height without it too.
        self.today = press(lbl("TODAY", "panel-hint"), self.to_today, "quick-link")
        self.date.set_hexpand(True)
        when = box(cls="quick-date")
        when.append(self.date)
        when.append(self.today)
        self.cal = Gtk.Calendar()
        for part in ("day", "month", "year"):
            self.cal.connect(f"notify::{part}", lambda *_: self.today.set_visible(self.shown_day() != self.day))
        self.to_today()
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
        self.quiet = False                         # it is on, here or with a key
        self.modes = Reader(self.read_dnd, self.show_modes)
        Gio.bus_watch_name(Gio.BusType.SESSION, MAKO, Gio.BusNameWatcherFlags.NONE, self.mako_came, None)
        with contextlib.suppress(GLib.Error):      # no session bus
            Gio.bus_get_sync(Gio.BusType.SESSION, None).signal_subscribe(
                MAKO, "org.freedesktop.DBus.Properties", "PropertiesChanged", None, "fr.emersion.Mako", Gio.DBusSignalFlags.NONE,
                lambda *a: self.modes() if "Modes" in a[5].unpack()[2] else None)
        self.dnd_err = note(bad=True)
        self.dnd_reader = Reader(self.read_dnd, self.reading("dnd", self.show_dnd))
        self.dnd_note = note()
        self.missed_note = note()
        self.missed_note.set_hexpand(True)
        self.missed = box(spacing=8, cls="quick-missed")
        self.missed.append(self.missed_note)
        self.missed.append(press(lbl("SHOW", "panel-hint"), self.show_missed, "quick-link"))
        self.before: int | None = None             # the newest notification as it was switched on
        self.waiting: list[int] = []               # those that came since, unseen
        self.second = 0                            # the timer of next_second
        for w in (self.time, when, self.cal, switch_row("Do not disturb", self.dnd), self.dnd_err, self.dnd_note, self.missed):
            self.body.append(w)
        self.foot("World clocks, alarms and timers", lambda: self.open_app("gnome-clocks"), needs="gnome-clocks")

    def shown_day(self) -> tuple[int, int, int]:
        """Return the day that is picked in the calendar: year, month, day."""
        return self.cal.get_date().get_ymd()

    def to_today(self) -> None:
        y, m, d = self.day = time.localtime()[:3]
        now = GLib.DateTime.new_local(y, m, d, 12, 0, 0)
        # set_date is the new name of select_day, since 4.20. That one now prints a warning.
        (self.cal.set_date if hasattr(self.cal, "set_date") else self.cal.select_day)(now)
        self.today.set_visible(False)

    @staticmethod
    def read_dnd() -> tuple[bool, list[int], list[int]] | None:
        """Return whether it is on, and the numbers of the notifications gone and on the screen."""
        ok, said = run("makoctl", "mode", timeout=3)
        gone, there = ([int(n) for n in re.findall(r"^Notification (\d+):", run("makoctl", what, timeout=3)[1], re.M)] for what in ("history", "list"))
        return ("dnd" in said.split(), gone, there) if ok else None

    def show_modes(self, res) -> None:
        """Follow the switch wherever it is used, so that the count begins with it."""
        if isinstance(res, tuple):
            self.quiet = res[0]
            self.show_dnd(res)

    def mako_came(self, *_a) -> None:
        """Switch do not disturb on again in a mako that has started anew, which knows nothing of it.

        At the start of the panels, only ask: it can be on already.
        """
        if self.quiet:
            self.dnd_to(True)
        else:
            self.modes()

    def set_dnd(self, on: bool) -> None:
        self.dnd_reader.stale()
        self.dnd_to(on)

    def dnd_set(self, res) -> None:
        ok = isinstance(res, tuple) and res[0]
        say(self.dnd_err, "" if ok else "Do not disturb didn't change.")
        self.dnd_reader.stale()
        self.dnd_reader()

    def show_dnd(self, res) -> None:
        known = isinstance(res, tuple)
        self.dnd.set_sensitive(known)                # without mako, there is nothing to switch
        if known:
            on, gone, there = res
            self.dnd.display(on)
            self.count(on, gone, there)
        self.dnd_note.set_text("" if known else "The notification service isn't answering. Still trying…")
        self.dnd_note.set_visible(not known)

    def count(self, on: bool, gone: list[int], there: list[int]) -> None:
        """Say how many notifications came while do not disturb was on.

        mako lets them time out unseen, and then they are in its history. What is still on its list
        comes up by itself at the end.
        """
        newest = max([*gone, *there], default=0)
        if on and self.before is None or self.before is not None and newest < self.before:
            self.before = newest                                 # switched on just now, or mako is a new one
        self.waiting = [n for n in gone if (n > self.before if self.before is not None else n in self.waiting)]
        if not on:
            self.before = None
        n = len(self.waiting)
        self.missed_note.set_text(f"{n} notification{'s' if n != 1 else ''} came meanwhile")
        self.missed_note.set_visible(True)
        self.missed.set_visible(bool(n) and not on)

    def show_missed(self) -> None:
        """Bring back what came, as Super+Shift+N does one at a time."""
        want, self.waiting = set(self.waiting), []
        self.app.close()                           # they come up in its place

        def go() -> None:
            # The newest comes back first. What timed out since lies on top of them.
            gone = (self.read_dnd() or (False, [], []))[1]
            for _ in range(max((i for i, n in enumerate(gone, 1) if n in want), default=0)):
                run("makoctl", "restore", timeout=3)
        bg(go)

    def opened(self) -> None:
        # The C library reads the time zone once. This process can be as old as the session.
        time.tzset()
        self.to_today()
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
        if now[:3] != self.day and self.shown_day() == self.day:         # past midnight
            self.to_today()
        self.time.set_text(time.strftime("%H:%M:%S", now))
        # No week number: the calendar has it, and its weeks begin on the locale's first day, not on
        # ISO's Monday.
        self.date.set_text(time.strftime(f"%A %-d %B %Y{SEP}day %-j", now))
        self.sub(time.strftime("%Z", now))
        if time.monotonic() - getattr(self, "at", 0.0) > 5:      # makoctl is a process: not every second
            self.at = time.monotonic()
            self.dnd_reader()
