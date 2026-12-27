"""The one resident window that every panel of the bar hangs in, and what opens and closes it.

Design: docs/decisions/0030-bar-panels.md
"""
from __future__ import annotations

import json
import os
import signal
import threading
import time

import cairo
from gi.repository import Gdk, Gio, GLib, Gtk

from common import env as _env, modal, pixels, recursor, resident, sheets, words
from common.keep import keep, report
from common.labels import EXIT_MS, PANEL_MS

from . import drives
from .core import CURRENT, DG, RUN, SOCK, bg, hypr, launch, unix_signal_add
from .ui import box, lbl, legacy_event, Spark, Tight
from .base import own_fault, Panel
from .mpris import Mpris
from .display import Display
from .hover import (AHEAD_MS, AIM_DY, AIM_MS, AIM_REACH, AIM_SLOPE, DROP_WAIT_MS, DWELL_MS, GRACE_MS, Hover,
                    logical, shown_window)
from .registry import BAR_ORDER, Faulty, PANELS, stand_in, TITLE, WIDTH

LayerShell = _env.layer_shell()

AGAIN_MS = 400                # a second press so soon is half of a double click


def pressed_again(gesture: Gtk.Gesture, opened: float) -> bool:
    """Return whether this press came within AGAIN_MS of `opened`, by the event's own time.

    A busy program handles a press late, so the time now says nothing.
    """
    late = (gesture.get_current_event_time() - int(opened * 1000)) & 0xFFFFFFFF
    return late < AGAIN_MS or late > 0x7FFFFFFF


class Quick(Gtk.Application):
    """The layer for all panels: one is visible at a time, and it closes when the pointer leaves.

    A panel is peeking or pinned. Peeking, it doesn't have the keyboard, and only its card takes the
    pointer, so the rest of the screen still works. Using a slider or a button leaves it peeking.
    Pinned, it holds the keyboard, and a click anywhere else closes it. A click on its module, a key
    or a focused text field pins it. stays() says what keeps a panel open without the pointer.
    """

    def __init__(self, first: str | None):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.first = first
        self.panels: dict[str, Panel] = {}
        self.current: str | None = None
        self.shown = False
        self.pinned = False
        self.asked_at = -1.0        # when a click or a key last opened a panel
        self.switched_at = -1.0     # when one panel last took another's place
        self.timer = 0
        self.hover = None           # (module key, panel, centre x, monitor), or None
        # The panel that the pointer switched to while another was open. See on_press.
        self.followed = None
        self.chosen = None          # the last panel that a click, a key or a command pinned
        self.on_card = False
        self.at = (-1.0, -1.0)      # the pointer's last place on the surface
        self.above = False          # on the overlay layer. See over_fullscreen
        self.left_card = 0.0        # when the pointer left the card, time.monotonic()
        # The key of a module just clicked shut, or under the pointer at a `close`. It opens no
        # panel until the pointer has left it.
        self.suppress = None
        self.suppress_off = 0.0     # when the pointer left that module
        self.dwell = self.grace = self.aim = self.ahead = 0
        self.margins = (4, 12, 28)  # CSS margins (top, sides, bottom), from card_rect
        self.drop_wait, self.drop_by, self.drop_at = 0, 0.0, None     # a drop that waits for a reading
        self.left = 0
        self.region_key = None
        self.unbuilt: set[str] = set()                 # panels that failed to build
        self.mpris: Mpris | None = None
        self.tracker: Hover | None = None
        self.met = False            # the pointer has been on the panel or its module
        self.giving = 0             # closes that still hold the keyboard
        self.steady_css: Gtk.CssProvider | None = None       # turns transitions off
        self.steady_off = 0
        self.giving_turn = 0
        self.button_down = False    # a button is held on the panel
        self.kicking = False        # a thread is in recursor.kick
        self.media_listeners: list = []
        self.asleep = False         # locked, or every screen off
        self.css = Gtk.CssProvider()
        self.css_dirty = False      # the stylesheet changed while hidden
        self.release = 0            # timer that frees the hidden window's buffers
        self.connect("activate", self.build)

    def load_css(self) -> None:
        self.css_dirty = False
        sheets.load(self.css, CURRENT / "hud.css")

    def restyle(self) -> None:
        """Read the changed stylesheet, or note it if no panel is visible (SIGUSR2).

        IRIDIUM's drift sends the signal several times a second, all session long.
        """
        if self.shown:
            self.recolour()
        else:
            self.css_dirty = True

    def recolour(self) -> None:
        """Load the stylesheet and draw every colour of the panel in the same frame.

        A reload restarts the 120 ms colour transitions, which only some parts have, so they are
        off meanwhile. Graphs and DISPLAY's mode names take their colours from the palette, not
        from CSS. They have to be drawn again here.
        """
        self.steady(True)
        try:
            self.load_css()
        finally:
            # Also after an error, or the transitions stay off. The time is longer than IRIDIUM's
            # pause between two restyles, about 330 ms, so they stay off during its drift.
            self.steady(False, after=450)
        for spark in list(Spark.shown):
            spark.queue_draw()
        p = self.panels.get(self.current) if self.shown else None
        if isinstance(p, Display):
            p.refresh()

    def steady(self, on: bool, after: int = 1200) -> None:
        """Turn CSS transitions off (True), or on again after `after` ms (False).

        The custom slider reloads the stylesheet for each hue. With transitions, the panel's colours
        trail behind it.
        """
        if self.steady_off:
            GLib.source_remove(self.steady_off)
            self.steady_off = 0
        display = Gdk.Display.get_default()
        if on and self.steady_css is None:
            self.steady_css = Gtk.CssProvider()
            self.steady_css.load_from_string("* { transition: none; }")
            Gtk.StyleContext.add_provider_for_display(display, self.steady_css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        elif not on and self.steady_css is not None:
            def off() -> bool:
                self.steady_off = 0
                if self.steady_css is not None:
                    Gtk.StyleContext.remove_provider_for_display(display, self.steady_css)
                    self.steady_css = None
                return False
            # The default is long enough for the reload at the end of a drag.
            self.steady_off = GLib.timeout_add(after, off)

    def build(self, _app) -> None:
        self.hold()
        _env.steady_icons()
        _env.panel_theme()                   # its colours are in hud.css
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.load_css()
        GLib.timeout_add_seconds(2, drives.follow)
        win = Gtk.Window(application=self)
        win.add_css_class("quick")
        win.set_decorated(False)
        if LayerShell and LayerShell.is_supported():
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, "digitalis-quick")
            LayerShell.set_layer(win, LayerShell.Layer.TOP)      # See over_fullscreen
            for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
                LayerShell.set_anchor(win, edge, True)
            # Zone 0 keeps the surface off the bar, so the bar can be clicked. The surface covers
            # the rest of the screen to catch the click that closes a panel.
            LayerShell.set_exclusive_zone(win, 0)
            modal.keyboard(win, LayerShell.KeyboardMode.NONE)
        root = box()
        root.set_hexpand(True)
        root.set_vexpand(True)
        self.rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                transition_duration=PANEL_MS)
        self.rev.set_halign(Gtk.Align.START)
        self.rev.set_valign(Gtk.Align.START)
        self.rev.connect("notify::child-revealed", self.on_revealed)
        card = box(True, 0, "quick-card")
        # An edge between two device pixels would be blurred. See common/pixels.py.
        card.set_layout_manager(pixels.Whole(orientation=Gtk.Orientation.VERTICAL))
        head = box(spacing=10, cls="quick-head")
        # Tight: a long status is cut and doesn't widen the card.
        head.set_layout_manager(Tight(orientation=Gtk.Orientation.HORIZONTAL, spacing=10))
        self.title = lbl("", "quick-tab")
        self.sub = lbl("", "quick-sub", 1.0, ellipsize=True)
        head.append(self.title)
        head.append(self.sub)
        # On a switch, the contents cross-fade while the card glides to its new size and place.
        self.stack = Gtk.Stack(vhomogeneous=False, hhomogeneous=False, interpolate_size=True,
                               transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=PANEL_MS)
        self.glide = None            # (start time, (left, width) from, (left, width) to)
        card.append(head)
        card.append(self.stack)
        self.card = card
        self.rev.set_child(card)
        root.append(self.rev)
        click = Gtk.GestureClick(button=0)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self.on_press)
        # Hyprland sends every click to a layer that holds the keyboard, also those on the bar, with
        # y < 0. No widget is there, so GTK gives them to the window. The root would miss them.
        win.add_controller(click)
        # A held button keeps the panel open, as when a slider is dragged past the card's edge.
        held = Gtk.EventControllerLegacy()
        held.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        held.connect("event", self.on_button)
        win.add_controller(held)
        keys = Gtk.EventControllerKey()
        # Before the focused widget: Left and Right change the panel, unless a slider or a text
        # field has the focus.
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        win.add_controller(keys)
        win.connect("map", lambda *_: GLib.idle_add(self._drop))
        # Motion on the window, not on the card. GTK sends no event when a card slides in under a
        # pointer at rest, so pointer_at() compares with where the card will be. See card_rect.
        # It captures, because a slider that is dragged keeps its motion to itself.
        motion = Gtk.EventControllerMotion()
        motion.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        motion.connect("enter", lambda _c, x, y: self.pointer_at(x, y))
        motion.connect("motion", lambda _c, x, y: self.pointer_at(x, y))
        motion.connect("leave", lambda *_: self.pointer_at(None, None))
        win.add_controller(motion)
        # The input region follows the card on every frame.
        win.connect("realize", lambda w: w.get_frame_clock().connect("after-paint", lambda *_: self.update_region()))
        win.connect("notify::focus-widget", self.on_focus)
        win.set_child(root)
        self.win = win
        self.root = root

        # Remove the cover files that an earlier version left in the runtime folder.
        bg(lambda: [f.unlink(missing_ok=True) for f in RUN.glob("art-*")])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, keep(self.restyle))
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, keep(self.recursor))
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (self.quit(), False)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (self.quit(), False)[1])
        # The pointer's size, in GNOME's settings: GTK apps follow it by themselves, Hyprland doesn't.
        Gtk.Settings.get_default().connect("notify::gtk-cursor-theme-size", lambda *_: launch(DG, "cursor"))
        # The same with the size of text, and with motion. Performance mode changes this one too (common/motion.py), and the command then has nothing to do.
        Gtk.Settings.get_default().connect("notify::gtk-xft-dpi", lambda *_: launch(DG, "text", "follow"))
        Gtk.Settings.get_default().connect("notify::gtk-enable-animations", lambda *_: launch(DG, "motion", "follow"))
        resident.write_pid("quick")
        words.serve(SOCK, self.command)
        self.mpris = Mpris()
        self.mpris.listeners.append(self.on_media)
        if os.environ.get("DIGITALIS_NO_HOVER") != "1":
            self.tracker = Hover(self)
            self.tracker.start()
        if self.first:
            GLib.idle_add(lambda: (self.command(["toggle", self.first]), False)[1])
        GLib.timeout_add(1500, lambda: (GLib.idle_add(self.build_ahead, priority=GLib.PRIORITY_LOW), False)[1])

    # ipc ----------------------------------------------------------------------
    def command(self, msg: list[str]) -> None:
        """Handle a word from the socket: close, hush NAME, peek NAME or toggle NAME.

        A toggle pins a peeking panel and closes a pinned one.
        """
        verb, name = msg[0], (msg[1] if len(msg) > 1 else "")
        self._stop("dwell")
        if verb == "close":
            self.close()
            self.suppress = self.hover[0] if self.hover else None
        elif verb == "hush" and name:
            # The module's click does something else: the mode tab changes the mode. The click opens
            # no panel and leaves an open one open. With none open, the rest starts again, so a
            # panel drops once the clicks stop for DWELL_MS. `name` is a module key or a panel,
            # because the system readout has four keys (CPU, MEM, TEMP, GPU).
            h = self.hover
            if h and h[1] and name in (h[0], h[1]) and not self.hushed(h) and not self.shown:
                self.dwell = GLib.timeout_add(DWELL_MS, self._dwell_done)
        elif verb == "peek" and name in PANELS:          # opens it as hover does
            self.open(name, pinned=False)
        elif verb == "toggle" and name in PANELS:
            if modal.refused():                          # a password prompt is open
                return
            if self.shown and self.current == name:
                if self.pinned:
                    self.close()
                    self.suppress = self.hover[0] if self.hover else None
                else:
                    self.set_pinned(True)
            else:
                at = self.hover if self.hover and self.hover[1] == name else self.readout(name)
                met = self.clicked()
                self.asked_at = time.monotonic()
                self.open(name, pinned=True, at=at, met=met)
                if met and self.tracker:
                    # A pointer that has left the bar already causes no message, because the hover
                    # thread never saw it there. Ask for one, or the panel waits for a move.
                    self.tracker.hurry(tell=True)

    def clicked(self) -> bool:
        """Return whether the toggle came from a click on the bar and not from a key.

        True if the left button went down within 0.3 s. The hover thread can be up to 150 ms behind,
        so its last reading may not have the pointer on the module yet.
        """
        t = self.tracker
        return bool(t and time.monotonic() - t.pressed_at < 0.3)

    def readout(self, name: str):
        """Return where the bar shows this panel's module, as a hover hit, or None if it doesn't.

        The hit is (key, panel, centre x, monitor) on the pointer's monitor. A panel opened with a
        key drops there. With None, it drops under the pointer.
        """
        t, where = self.tracker, self.pointer()
        if not t or not where:
            return None
        mon = where[1]
        fr = t.frame(mon["lw"])
        spots = sorted((x0, x1, key) for x0, x1, key, panel in (fr[2] if fr else ()) if panel == name)
        if not spots:
            return None
        x0, x1, key = spots[0]
        return key, name, (x0 + x1) / 2, mon["name"]

    # hover --------------------------------------------------------------------
    def hushed(self, hit) -> bool:
        """Return whether the module under the pointer is the suppressed one, by key or by panel."""
        return bool(hit and self.suppress and self.suppress in (hit[0], hit[1]))

    def typing(self) -> bool:
        """Return whether a text field in a pinned panel has the focus."""
        return self.shown and self.pinned and isinstance(self.win.get_focus(), (Gtk.Text, Gtk.Editable))

    def on_hover(self, hit, since: float | None = None) -> None:
        """Follow the pointer to a module (`hit`) or off the bar (None).

        `since` is when it reached the module (Hover.arrived). DWELL_MS counts from there.
        """
        self.hover = hit
        if self.suppress:
            # Ends on another module, or once the pointer has been off this one for 0.4 s. A gap
            # beside the label, or a label that changes its width, doesn't end it.
            now = time.monotonic()
            if (hit is not None and not self.hushed(hit)) or (self.suppress_off and now - self.suppress_off > 0.4):
                self.suppress = None
            self.suppress_off = (self.suppress_off or now) if self.suppress and hit is None else 0.0
        self._stop("dwell")
        self._stop("aim")
        self._stop("ahead")
        panel = hit[1] if hit else None
        if panel and not self.hushed(hit):
            self._stop("grace")
            if self.shown and panel == self.current:
                self.meet()
            if not self.shown:
                rested = 0 if since is None else max(0, round((time.monotonic() - since) * 1000))
                self.dwell = GLib.timeout_add(max(1, DWELL_MS - rested), self._dwell_done)
                self.ahead = GLib.timeout_add(max(1, AHEAD_MS - rested), self._ahead_done)
            elif self.current != panel and not self.typing() and not self.button_down and not self.holding():
                # Don't switch while the user types, or a half-typed password is lost. Don't switch
                # with a button held either: a slider can be dragged up over the bar, and the hover
                # thread still reads the pointer. on_button() calls this again at the release.
                if self.aiming():
                    self.aim = GLib.timeout_add(AIM_MS, self._aim_done)
                    return
                self.open(panel, pinned=self.pinned, at=hit, follow=True)
            return
        self._maybe_close()

    def aiming(self) -> bool:
        """Return whether the pointer is on its way down to the open card, across another module.

        This is the safe triangle of menus: the last move points into the card's top edge, from
        inside the triangle between its start and the card's top corners. It has to go down by
        AIM_DY px, steeper than AIM_SLOPE, or a sweep along the bar would hold the panel back.
        The last move is the newest part of the trail with AIM_REACH px of travel, 10 to 100 ms
        long. A longer one still counts the way along the bar before a turn down.
        docs/decisions/0030-bar-panels.md
        """
        t = self.tracker
        trail = t.trail if t else ()
        mon = getattr(self, "monitor", None)
        if len(trail) < 2 or not t.edge or mon is None or t.edge[0] != mon.get_connector():
            return False
        t1, x1, y1 = trail[-1]
        # The newest reading that is AIM_REACH px away. If none is within 100 ms, the oldest of
        # those (a slow pointer). If there is none in that time, the one before (after a long rest).
        back = [r for r in reversed(trail[:-1]) if t1 - r[0] >= 0.01]
        if not back:
            return False
        near = [r for r in back if t1 - r[0] <= 0.1] or back[:1]
        _, x0, y0 = next((r for r in near if (x1 - r[1]) ** 2 + (y1 - r[2]) ** 2 >= AIM_REACH ** 2), near[-1])
        if y1 - y0 < max(AIM_DY, abs(x1 - x0) * AIM_SLOPE):
            return False                                # along the bar, or barely down
        _name, mx, bottom = t.edge
        r = self.card_rect()
        a, b = (mx + r[0], bottom), (mx + r[0] + r[2], bottom)

        def side(p, q, z) -> float:
            return (q[0] - p[0]) * (z[1] - p[1]) - (q[1] - p[1]) * (z[0] - p[0])
        p0, p1 = (x0, y0), (x1, y1)
        s1, s2, s3 = side(p0, a, p1), side(a, b, p1), side(b, p0, p1)
        return (s1 >= 0 and s2 >= 0 and s3 >= 0) or (s1 <= 0 and s2 <= 0 and s3 <= 0)

    def _aim_done(self) -> bool:
        self.aim = 0
        if self.shown and not self.on_card and self.hover:
            self.on_hover(self.hover)                   # still there: switch, or keep aiming
        return False

    def on_drag(self) -> None:
        """Close a peeking panel, because a window drag began. A pinned one stays."""
        self._stop("dwell")
        if self.shown and not self.pinned:
            self.close()

    def _ahead_done(self) -> bool:
        """Start the panel's reading after AHEAD_MS of rest, so that it is in when the panel drops.

        The pointer spends less time than that on a module it only passes.
        """
        self.ahead = 0
        h = self.hover
        if self.dwell and h and h[1] and not self.shown:
            p = self.build_panel(h[1])
            if p and p.ahead:
                p.read_ahead()
        return False

    def _dwell_done(self) -> bool:
        self.dwell = 0
        h = self.hover
        if h and h[1] and not self.hushed(h) and not self.shown:
            self.open(h[1], pinned=False, at=h)
        return False

    def on_the_card(self, x: float, y: float) -> bool:
        r = self.card_rect()
        return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]

    def pointer_at(self, x: float | None, y: float | None) -> None:
        if x is not None:
            if self.on_card and (x, y) == self.at:
                return                      # the card has shrunk or moved, not the pointer
            self.at = x, y
        inside = x is not None and self.shown and self.on_the_card(x, y)
        if inside != self.on_card:
            self.card_hover(inside)

    def card_hover(self, inside: bool) -> None:
        self.on_card = inside
        if inside:
            self._stop("grace")
            self._stop("aim")                           # it arrived: don't switch
            self.meet()
        else:
            self.left_card = time.monotonic()
            if self.tracker:
                self.tracker.hurry()        # ask where it went. See _grace_done
            self._maybe_close()

    def on_button(self, c, event) -> bool:
        event = legacy_event(c, event)
        if event is None:
            return False
        kind = event.get_event_type()
        if kind == Gdk.EventType.BUTTON_PRESS:
            self.button_down = True
        elif kind == Gdk.EventType.BUTTON_RELEASE:
            self.button_down = False
            self._let_go()
        return False

    def _let_go(self) -> None:
        """Keep the panel for DWELL_MS after a drag that ended off the card, such as a slider's.

        After that, a pointer still on another module opens that one, and one off the bar closes this.
        """
        if not self.shown or self.on_card or self.hover and self.hover[1] == self.current:
            return
        self._stop("grace")
        self._stop("aim")
        if self.over():
            self.aim = GLib.timeout_add(DWELL_MS, self._aim_done)
        elif not self.stays():
            self.grace = GLib.timeout_add(DWELL_MS, self._grace_done)

    def over(self) -> bool:
        """Return whether the pointer is on the card or on a module that opens a panel.

        A suppressed module doesn't count.
        """
        h = self.hover
        return self.on_card or bool(h and h[1] and not self.hushed(h))

    def meet(self) -> None:
        """Note that the pointer reached the panel. From now on, the panel closes when it leaves."""
        if not self.met:
            self.met = True
            self.card.remove_css_class("held")

    def stays(self) -> bool:
        """Return whether the panel stays open without the pointer.

        It does while a button is held on it and while it waits for an answer (Panel.holds). A
        pinned panel also stays while the user types in it, and until the pointer first reaches it.
        """
        return self.button_down or (self.pinned and (not self.met or self.typing())) or self.holding()

    def holding(self) -> bool:
        """Return whether the visible panel waits for an answer from the user (Panel.holds)."""
        p = self.panels.get(self.current) if self.shown else None
        return bool(p and p.holds())

    def _maybe_close(self) -> None:
        if self.shown and not self.over() and not self.stays() and not self.grace:
            # Not at once: the pointer crosses a gap between the module and its card.
            self.grace = GLib.timeout_add(GRACE_MS, self._grace_done)

    def _grace_done(self) -> bool:
        self.grace = 0
        t = self.tracker
        if (self.shown and t and not self.on_card and time.monotonic() - self.left_card < 0.3
                and (t.pos_at < self.left_card or t.last != self.hover)):
            # The pointer has left the card, and the hover thread hasn't read it since. It may be
            # on this panel's own module, so wait for that reading. card_hover() asked for it.
            self.grace = GLib.timeout_add(12, self._grace_done)
            return False
        if self.shown and not self.over() and not self.stays():
            self.close()
        return False

    def _stop(self, which: str) -> None:
        src = getattr(self, which)
        if src:
            GLib.source_remove(src)
            setattr(self, which, 0)

    def recursor(self) -> None:
        """Have the cursor drawn in the new theme (SIGUSR1, sent once Hyprland has loaded it).

        On this surface, GDK asks for it. During a drag nothing else can, because the pointer
        belongs to this surface. Elsewhere, common/recursor.py does it on a thread.
        """
        surf = self.win.get_surface() if self.shown and self.win.get_mapped() else None
        seat = Gdk.Display.get_default().get_default_seat()
        ptr = seat.get_pointer() if seat else None
        # WORKAROUND(hyprland<0.57, hyprwm/Hyprland#16036): a new cursor theme is drawn only when an
        # app asks for another shape. Ask GDK where the pointer is, not the enter and leave events:
        # a panel opened again under a pointer at rest gets no enter.
        if surf is not None and ptr is not None and surf.get_device_position(ptr)[0]:
            # Another shape and back in one flush, so Hyprland never draws the first. Through the
            # widgets, this has no effect while a slider is held.
            now = surf.get_device_cursor(ptr) or surf.get_cursor() or Gdk.Cursor.new_from_name("default", None)
            other = "crosshair" if now.get_name() != "crosshair" else "default"
            surf.set_device_cursor(ptr, Gdk.Cursor.new_from_name(other, None))
            surf.set_device_cursor(ptr, now)
            Gdk.Display.get_default().flush()
            return
        if not self.kicking:
            self.kicking = True

            def kick() -> None:
                try:
                    recursor.kick()
                except Exception:  # noqa: BLE001 - a cursor left as it was is no reason to fall over
                    pass
                self.kicking = False
            threading.Thread(target=kick, daemon=True).start()

    def on_workspace(self) -> None:
        if self.shown and self.pinned:
            self.close(moved=True)

    def on_asleep(self, asleep: bool) -> None:
        """Close the panel once the session is locked or every screen is off. Pause SYSTEM's graphs.

        Called again with False, which starts the graphs.
        """
        self.asleep = asleep
        if asleep:
            self.close()
        sysp = self.panels.get("system")
        if sysp is not None:
            sysp.retime()

    def on_media(self) -> None:
        for fn in list(self.media_listeners):
            fn()

    # open / close -------------------------------------------------------------
    def monitors(self) -> list[dict]:
        """Return the monitors (see hover.logical), or [] if Hyprland doesn't answer.

        Uses the hover thread's copy if it is less than 6 s old. Otherwise it blocks on Hyprland.
        """
        t = self.tracker
        if t and t.mons and time.monotonic() - t.mons_at < 6 and self.sizes_hold(t.mons):
            return t.mons
        try:
            return [logical(m) for m in json.loads(hypr("j/monitors"))]
        except (OSError, ValueError, KeyError):
            return []

    @staticmethod
    def sizes_hold(mons: list[dict]) -> bool:
        """Return whether GTK, which hears of a new resolution at once, has the same sizes."""
        now = {g.get_connector(): g.get_geometry() for g in Gdk.Display.get_default().get_monitors()}
        return all(abs(now[m["name"]].width - m["lw"]) < 2 and abs(now[m["name"]].height - m["lh"]) < 2 for m in mons if m["name"] in now)

    def pointer(self) -> tuple[float, dict] | None:
        """Return the pointer's x on its monitor, and that monitor, or None without an answer.

        Uses the hover thread's last reading if it is less than 1 s old. Otherwise it blocks on
        Hyprland. If no monitor is under the pointer, the middle of the focused one counts.
        """
        t = self.tracker
        if t and t.pos and time.monotonic() - t.pos_at < 1.0:
            c = {"x": t.pos[0], "y": t.pos[1]}
        else:
            try:
                c = json.loads(hypr("j/cursorpos"))
            except (OSError, ValueError):
                return None
        mons = self.monitors()
        for m in mons:
            if m["x"] <= c["x"] < m["x"] + m["lw"] and m["y"] <= c["y"] < m["y"] + m["lh"]:
                return c["x"] - m["x"], m
        m = next((m for m in mons if m.get("focused")), mons[0] if mons else None)
        return (m["lw"] / 2, m) if m else None

    def place(self, width: int, at) -> int | None:
        """Move the window to the monitor of `at`, or of the pointer. Return the card's left margin.

        `at` is a hover hit: the card is centred under that module. None means that no place is
        known.
        """
        where = None
        if at:
            mon = next((m for m in self.monitors() if m["name"] == at[3]), None)
            if mon:
                where = (at[2], mon)
        where = where or self.pointer()
        if not where:
            return None
        x, mon = where
        if LayerShell:
            gm = next((g for g in Gdk.Display.get_default().get_monitors() if g.get_connector() == mon["name"]), None)
            if gm and gm != getattr(self, "monitor", None):
                LayerShell.set_monitor(self.win, gm)
                self.monitor = gm
        self.over_fullscreen(mon)
        self.screen_h = mon["lh"]
        margin = self.margins[1]                       # room for the card's shadow
        left = max(4, min(round(x - width / 2), round(mon["lw"]) - width - 4))
        # Put the card's left edge on a whole device pixel. The side margin is a whole number of
        # steps already.
        n = pixels.step(self.win)
        left = left // n * n
        return max(0, left - margin)

    def bar_gone(self, screens: set[str]) -> None:
        """Close the panel if it hangs from a bar that was put away on one of these screens."""
        gm = getattr(self, "monitor", None)
        if self.shown and gm is not None and gm.get_connector() in screens:
            self.close()

    def over_fullscreen(self, mon: dict | None = None) -> None:
        """Use the overlay layer over a fullscreen window, and the bar's top layer otherwise.

        On the top layer, a notification appears over an open panel. Called as a panel opens and
        when a window goes fullscreen or back (Hover.look_around).

        Args:
            mon: The screen to look at. Without it, the one the window is on.
        """
        if not (LayerShell and LayerShell.is_supported()):
            return
        if mon is None:
            gm = getattr(self, "monitor", None)
            mon = next((m for m in self.monitors() if gm is not None and m["name"] == gm.get_connector()), None)
            if mon is None:
                return
        t = self.tracker
        full = mon["name"] in t.full if t and t.mons else Hover.fullscreen(mon)
        if full != self.above:
            self.above = full
            LayerShell.set_layer(self.win, LayerShell.Layer.OVERLAY if full else LayerShell.Layer.TOP)

    BAR_PX = 30

    def fit(self, p: Panel, width: int) -> None:
        """Limit the panel's body to the screen's height. Beyond the limit, the body scrolls.

        The limit is what the bar, the head, the foot, the border and the shadow's margins leave.
        """
        h = getattr(self, "screen_h", 0)
        if not h:
            return
        n = pixels.step(self.win)
        top, _side, bottom = self.margins
        room = int(h - self.BAR_PX - top - bottom) // n * n        # whole device pixels
        style = self.card.get_style_context().get_border()
        room -= style.top + style.bottom + self.title.get_parent().measure(Gtk.Orientation.VERTICAL, -1)[1]
        c = p.box.get_first_child()
        while c is not None:
            if c is not p.scroller and c.get_visible():
                room -= c.measure(Gtk.Orientation.VERTICAL, width)[1]
            c = c.get_next_sibling()
        p.scroller.limit(max(80, room))

    def set_geometry(self, left: int, width: int) -> None:
        self.left, self.width = left, width
        self.rev.set_margin_start(round(left))
        self.card.set_size_request(round(width), -1)

    def glide_to(self, left: int, width: int) -> None:
        """Ease the card from its present place to (left, width) in PANEL_MS."""
        start = (self.left, getattr(self, "width", width))
        if start == (left, width):
            return
        if not Gtk.Settings.get_default().get_property("gtk-enable-animations"):
            self.glide = None
            self.set_geometry(left, width)
            return
        first = self.glide is None
        self.glide = (time.monotonic(), start, (left, width))
        if first:
            self.card.add_tick_callback(keep(self._glide_frame))

    def _glide_frame(self, _w, _clock) -> bool:
        if self.glide is None:
            return False
        t0, (l0, w0), (l1, w1) = self.glide
        k = min(1.0, (time.monotonic() - t0) * 1000 / PANEL_MS)
        e = 1 - (1 - k) ** 3
        self.set_geometry(l0 + (l1 - l0) * e, w0 + (w1 - w0) * e)
        if k >= 1.0:
            self.glide = None
            return False
        return True

    def need_width(self, p: Panel) -> int:
        """Return the card's width: WIDTH, or more if the contents need it, in whole device pixels.

        A card that is too narrow overflows its place and hangs off-centre. The panel is laid out at
        this width from now on, also while the card glides to it from another one's.
        """
        p.page.width = 0
        p.box.queue_resize()
        width = pixels.up(max(sheets.px(WIDTH[p.name]), p.box.measure(Gtk.Orientation.HORIZONTAL, -1)[0] + 2,
                            self.title.get_parent().measure(Gtk.Orientation.HORIZONTAL, -1)[0] + 2), pixels.step(self.win))
        p.page.width = width - 2                           # without the card's border
        p.box.queue_resize()
        return width

    def build_panel(self, name: str) -> Panel | None:
        """Return the panel, built at its first use, or None if building it failed.

        The reason goes to quick.log, and the next open tries again.
        """
        if name not in self.panels:
            try:
                p = PANELS[name](self)
            except (Exception, SystemExit) as e:  # noqa: BLE001
                if name == "local" and PANELS[name] is not Faulty:
                    stand_in(e, "build")
                    return self.build_panel(name)
                report(f"{name} build")
                self.unbuilt.add(name)
                return None
            self.panels[name] = p
            # On a switch, both panels keep to the card's top left corner, and its edge cuts them.
            p.box.set_halign(Gtk.Align.START)
            p.box.set_valign(Gtk.Align.START)
            self.stack.add_named(p.box, name)
        return self.panels[name]

    def build_ahead(self) -> bool:
        """Build one missing panel in each idle moment, so that no first open has to wait for it."""
        for name in PANELS:
            if name not in self.panels and name not in self.unbuilt:
                self.build_panel(name)
                return True
        return False

    def open(self, name: str, pinned: bool = True, at=None, follow: bool = False, met: bool = False) -> None:
        """Open a panel, or switch to it if another is open.

        Args:
            at: The hover hit to drop under. Without it, the pointer's place.
            follow: The pointer moved an open panel here. A click on the module then keeps it.
            met: A click on the module opened it, so it closes when the pointer leaves.
        """
        self._stop("release")
        if self.css_dirty:                  # restyled while hidden
            self.recolour()
        if self.build_panel(name) is None:
            return
        self.note_open(name, pinned, follow)
        if self.current and self.current != name and self.current in self.panels:
            self.tell(self.current, "closed")
        # A panel whose drop still waits for its reading is `shown`, but not revealed. It has
        # nothing to glide or to fade.
        switching = self.shown and self.current != name and self.rev.get_reveal_child()
        self.current = name
        self.title.set_text(TITLE[name])
        self.panels[name].show_sub()
        p = self.panels[name]
        width = self.need_width(p)
        left = self.place(width, at)
        self.fit(p, width)
        p.scroller.to_top()
        if switching:
            now = time.monotonic()
            if (now - self.switched_at) * 1000 < PANEL_MS:
                # GTK would show the panel in between at full strength before it fades. Cut instead.
                self.show_at_once(name)
            self.switched_at = now
            self.stack.set_visible_child_name(name)         # cross-fades
            self.glide_to(self.left if left is None else left, width)
        else:
            self.glide = None
            self.show_at_once(name)                         # the card isn't visible yet
            self.set_geometry(self.left if left is None else left, width)
        self.tell(name, "opened")
        self._stop("timer")
        iv = self.panels[name].interval
        if iv:
            self.timer = GLib.timeout_add(iv, keep(self.tick))
        self._stop("grace")
        if self.shown and self.rev.get_reveal_child():
            # Down, or on its way: replace the contents without a second drop.
            self.rev.set_transition_duration(0)
            self.rev.set_reveal_child(True)
            self.set_pinned(pinned)
        elif self.shown:
            # The first panel's drop still waits. This one takes its place, under its own module and
            # by the same deadline. Revealed at once, it would appear without a drop.
            self.set_pinned(pinned)
            self.drop_at = at
            if not self.drop_wait:
                wait = max(1, round((self.drop_by - time.monotonic()) * 1000))
                self.drop_wait = GLib.timeout_add(wait, self._drop_late)
            if self.win.get_mapped():
                self._drop()            # its reading may be in already
        else:
            self.shown = True
            self.on_card = False
            # True if a click or a rest on the module opened it, False for a key.
            self.met = met or bool(self.hover and self.hover[1] == name)
            self.rev.set_transition_duration(0)
            self.rev.set_reveal_child(False)
            self.set_pinned(pinned)
            # Wait for the panel's first reading, which takes 10 to 60 ms. Mapping the window takes
            # part of that time anyway.
            self._stop("drop_wait")
            self.drop_at = at
            self.drop_by = time.monotonic() + DROP_WAIT_MS / 1000
            if not p.fresh:
                self.drop_wait = GLib.timeout_add(DROP_WAIT_MS, self._drop_late)
            mapped = self.win.get_mapped()                   # still mapped from a close
            self.win.set_visible(True)
            self.win.present()
            if mapped:
                GLib.idle_add(self._drop)                    # there will be no map signal
            # Now, while there is a surface. A new one takes input on the whole screen until it has
            # a region, and that would come a frame late.
            self.update_region()

    def show_at_once(self, name: str) -> None:
        self.stack.set_visible_child_full(name, Gtk.StackTransitionType.NONE)

    def tell(self, name: str, what: str) -> None:
        """Call opened() or closed() of a panel. Log an error once and go on.

        If an error got through, close() would leave the card open with the keyboard held.
        """
        w = self.panels[name].box
        if what == "closed" and (f := self.win.get_focus()) is not None and f.is_ancestor(w):
            self.win.set_focus(None)
        while what == "closed" and w is not None:        # GTK keeps the place. Tab is to begin at the top again
            w, _none = w.get_focus_child(), w.set_focus_child(None)
        try:
            getattr(self.panels[name], what)()
        except (Exception, SystemExit) as e:  # noqa: BLE001
            if name == "local":
                own_fault(e, what)
            else:
                report(f"{name} {what}")

    def note_open(self, name: str, pinned: bool, follow: bool) -> None:
        if follow:
            self.followed = name if name != self.chosen else None
        else:
            self.followed = None
            self.chosen = name if pinned else None

    def on_focus(self, win: Gtk.Window, _pspec) -> None:
        """Pin a peeking panel when a text field in it takes the focus, so that it gets the keys."""
        if self.shown and not self.pinned and isinstance(win.get_focus(), (Gtk.Text, Gtk.Editable)):
            self.set_pinned(True)

    def set_pinned(self, pinned: bool) -> None:
        if pinned and not self.pinned:
            # Focus nothing until Tab is pressed. GTK would choose the first button, and Space would
            # press it. Keep a text field that has just taken the focus: it caused the pinning.
            if not isinstance(self.win.get_focus(), (Gtk.Text, Gtk.Editable)):
                self.win.set_focus(None)
            self.chosen = self.current
        self.pinned = pinned
        # The accent edge marks a panel that stays without the pointer. See meet().
        (self.card.add_css_class if pinned and not self.met else self.card.remove_css_class)("held")
        if LayerShell and LayerShell.is_supported():
            # close: another layer that takes the keyboard, a change of workspace and
            # Super+Ctrl+Escape close a pinned panel. read_covers() doesn't hear a menu that opens
            # on a surface it still has, because Hyprland sends no openlayer for it.
            modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE if pinned
                                         else LayerShell.KeyboardMode.NONE, close=self.close)
        self.update_region()

    def card_rect(self) -> tuple[int, int, int, int]:
        """Return where the card is once it is down, on the surface: (x, y, width, height).

        It starts at the top of the surface and has 2 px to spare on the other sides. The card's own
        bounds are wrong during a drop, because the revealer moves them up. x follows a glide, and
        the height follows the change between two panels. Bounds at rest give the margins.
        """
        top, side, bottom = self.margins
        ok, b = self.card.compute_bounds(self.win)
        if ok and self.glide is None and self.rev.get_child_revealed() and self.rev.get_reveal_child():
            ok, r = self.rev.compute_bounds(self.win)
            m = (round(b.origin.y - r.origin.y), round(b.origin.x - r.origin.x),
                 round(r.size.height - b.size.height - (b.origin.y - r.origin.y)))
            if ok and min(m) >= 0:
                self.margins = top, side, bottom = m
        w = round(getattr(self, "width", 0))
        wide = max(w + 2 * side, self.card.measure(Gtk.Orientation.HORIZONTAL, -1)[0])     # more than w in a glide
        h = self.card.measure(Gtk.Orientation.VERTICAL, wide)[1] - top - bottom
        return round(self.left) + side - 2, 0, w + 4, top + h + 2

    def update_region(self) -> None:
        """Give the surface its input region: the card while peeking, everything while pinned.

        Called on every frame. If the region lags, a pointer that moves down onto a dropping card
        reaches the window below, and the panel closes.
        """
        surf = self.win.get_surface()
        if surf is None or not self.shown:
            return                       # close() has emptied it, and it stays empty
        rect = (0, 0, 1 << 15, 1 << 15) if self.pinned else self.card_rect()
        if self.on_card and not self.pinned:
            # A card that shrinks under a pointer at rest keeps that place until the pointer moves.
            # The surface would lose the pointer, and the panel would close.
            x, y, w, h = rect
            left, right = min(x, int(self.at[0])), max(x + w, int(self.at[0]) + 1)
            rect = (left, y, right - left, max(h, int(self.at[1]) + 1 - y))
        if rect == self.region_key:
            return
        self.region_key = rect
        surf.set_input_region(cairo.Region(cairo.RectangleInt(*rect)))
        self.win.queue_draw()            # the region is sent with the next frame

    def _drop(self) -> bool:
        if self.shown and not self.rev.get_reveal_child():
            p = self.panels.get(self.current)
            if p is not None and not p.fresh and time.monotonic() < self.drop_by:
                return False                     # panel_ready() will drop it
            self._stop("drop_wait")
            if p is not None:
                # Measure again with the new reading: open() measured the last one's texts.
                width = self.need_width(p)
                if width != getattr(self, "width", width):
                    left = self.place(width, self.drop_at)
                    self.set_geometry(self.left if left is None else left, width)
                self.fit(p, width)
            self.rev.set_transition_duration(PANEL_MS)
            self.rev.set_reveal_child(True)
        return False

    def _drop_late(self) -> bool:
        self.drop_wait = 0
        return self._drop()

    def panel_ready(self, p: Panel) -> None:
        """Drop the card if it waits for this panel's reading. Before the map, `map` does it."""
        if self.shown and self.current == p.name and self.win.get_mapped():
            self._drop()

    def tick(self) -> bool:
        if not self.shown or not self.current:
            self.timer = 0
            return False
        self.panels[self.current].refresh()
        return True

    def close(self, moved: bool = False) -> None:
        """Close the panel. `moved`: the view changed, which modal may not know yet."""
        self._stop("dwell")
        self._stop("grace")
        self._stop("aim")
        self._stop("drop_wait")
        if not self.shown:
            return
        self.shown = False
        # Take no more input. The surface stays mapped until the card has moved up and the keyboard
        # is released, and it would swallow a click on the window below.
        surf = self.win.get_surface()
        if surf is not None:
            self.region_key = (0, 0, 0, 0)
            surf.set_input_region(cairo.Region(cairo.RectangleInt(0, 0, 0, 0)))
        had, self.pinned = self.pinned, False
        self.met = self.button_down = False
        self.card.remove_css_class("held")
        self._stop("timer")
        if self.current in self.panels:
            self.tell(self.current, "closed")
        self.give_back_keyboard(had, moved or modal.view_moved())
        self.rev.set_transition_duration(EXIT_MS)
        self.rev.set_reveal_child(False)
        self.hide_when_done()

    def on_revealed(self, *_a) -> None:
        self.hide_when_done()

    def hide_when_done(self) -> None:
        """Unmap the window once the card has moved up and the keyboard is released."""
        if not self.shown and not self.giving and not self.rev.get_child_revealed() and self.win.get_visible():
            self.win.set_visible(False)
            self.region_key = None
            self.release_later()

    RELEASE_S = 120           # until the hidden window frees its buffers

    def release_later(self) -> None:
        """Free the window's buffers after RELEASE_S hidden, by unrealizing it.

        They are as large as the screen, about 65 MB of graphics memory. The next open takes about
        20 ms more.
        """
        self._stop("release")

        def go() -> bool:
            self.release = 0
            if not self.shown and not self.win.get_visible() and self.win.get_realized():
                self.win.unrealize()
                self.region_key = None
            return False
        self.release = GLib.timeout_add_seconds(self.RELEASE_S, go)

    def give_back_keyboard(self, had: bool, moved: bool) -> None:
        """Release the keyboard, then hide the window. `had` is whether the panel was pinned.

        A pinned panel keeps Hyprland from changing the focus. After a switch to another workspace
        or a scratchpad, focus is still on the old window. Released in one step, Hyprland would go
        back to it and close the scratchpad. So set ON_DEMAND, wait until a frame has taken that to
        Hyprland, focus a visible window on a thread, and only then set NONE and unmap.
        docs/decisions/0004-modal-submap.md
        """
        if not (LayerShell and LayerShell.is_supported()):
            return
        if not had:
            modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
            return
        self.giving += 1
        turn = self.giving_turn = self.giving_turn + 1
        modal.keyboard(self.win, LayerShell.KeyboardMode.ON_DEMAND)

        due = [1 + moved]                          # the focus, and the frame if the view changed

        def done() -> bool:
            due[0] -= 1
            if due[0]:
                return False
            self.giving -= 1
            if turn == self.giving_turn and not self.shown:      # not opened again meanwhile
                modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
            self.hide_when_done()
            return False

        if moved:
            modal.after_seen(self.win, done)

        def work() -> None:
            try:
                modal.focus_until(shown_window)
            except (OSError, ValueError, KeyError, TypeError):
                pass
            finally:                               # also after an error, or the window stays
                GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def on_press(self, gesture: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
        if y < 0:
            # A click on the bar while pinned. See build(). Do what the bar would do: close the open
            # panel at its own module, or open another module's panel.
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            # Take the module from the click's own x. The hover thread's word can be a reading old,
            # 12 to 35 ms.
            h = self.bar_hit(x) or self.hover
            left = gesture.get_current_button() == 1
            if self.shown and left and h and h[1] and h[1] != self.current:
                self.open(h[1], pinned=True, at=h)
            elif self.shown and left and h and h[1] == self.current and self.followed == self.current:
                # The pointer brought the panel here, so this click asks for it: keep it.
                self.followed = None
                self.chosen = self.current
            elif self.shown and left and pressed_again(gesture, self.asked_at):
                pass                                # the second half of a double click
            else:
                self.close()
                # Keep the module quiet until the pointer leaves it. A late word from the hover
                # thread would start the rest, and the panel would drop again.
                self.suppress = h[0] if h and h[1] else None
            return
        if not self.on_the_card(x, y):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.close()
        # A click in a peeking panel doesn't pin it. GTK drops the drag that a press began if the
        # surface's keyboard mode or input region changes, and a slider would need a second try.

    def bar_hit(self, x: float):
        """Return the bar's module at x on this panel's monitor, as a hover hit, or None."""
        t, mon = self.tracker, getattr(self, "monitor", None)
        m = next((m for m in self.monitors() if mon is not None and m["name"] == mon.get_connector()), None)
        f = t.lookup(m["lw"], x) if t and m else None
        return (f[0], f[1], f[2], m["name"]) if f else None

    def neighbour(self, step: int):
        """Return (panel, hover hit) for the module `step` places along the bar, or None.

        Without a layout of the bar, BAR_ORDER gives the order and the hit is None.
        """
        t = self.tracker
        mon = getattr(self, "monitor", None)
        m = next((m for m in self.monitors() if mon is not None and m["name"] == mon.get_connector()), None)
        fr = t.frame(m["lw"]) if t and m else None
        spots: list[tuple] = []                     # (panel, hit), left to right
        for x0, x1, key, panel in sorted(fr[2]) if fr else ():
            if panel in PANELS and panel not in [s[0] for s in spots]:
                spots.append((panel, (key, panel, (x0 + x1) / 2, m["name"])))
        if self.current not in [s[0] for s in spots]:
            spots = [(n, None) for n in BAR_ORDER]
        names = [s[0] for s in spots]
        return spots[(names.index(self.current) + step) % len(spots)] if self.current in names else None

    def on_key(self, _c, keyval: int, _code: int, mods) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval in (Gdk.KEY_Left, Gdk.KEY_Right) and self.shown and not (mods & Gtk.accelerator_get_default_mod_mask()):
            # A slider and a text field need the arrow keys themselves.
            f = self.win.get_focus()
            if isinstance(f, (Gtk.Scale, Gtk.Text, Gtk.Editable)):
                return False
            nxt = self.neighbour(-1 if keyval == Gdk.KEY_Left else 1)
            if nxt:
                # Focus nothing. GTK would choose a control of the new panel, and the next arrow
                # would move a slider instead of changing the panel.
                self.win.set_focus(None)
                self.open(nxt[0], pinned=True, at=nxt[1])
                # A key moved the panel, so it stays until the pointer next moves onto it.
                self.met = self.on_card = False
                self.set_pinned(True)
                GLib.idle_add(lambda: (self.win.set_focus(None), False)[1])
            return True
        return False

    def quit(self) -> None:  # noqa: D401
        resident.drop_pid("quick", SOCK)           # only if this process still owns them
        super().quit()
