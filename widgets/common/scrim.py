"""The dimming behind a menu or the console: a layer of its own, which fades while the card has long gone.

A closing menu must be invisible while it releases the keyboard (let_go in common/modal.py), so its own
window can't fade. This one never has the keyboard or the pointer. It takes its colour and its times from
the sheet: `window.scrim`, and there `.shown`, and `.over` while another card opens.

Import it after gtk4-layer-shell has been loaded (common/env.py).
"""
from __future__ import annotations

import os
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import env, hypr, modal, motion  # noqa: E402

GONE_MS = 300                           # longer than any fade in the sheets
# While another card opens, how often it looks whether that one dims the screen, and how often at most.
LOOK_MS, LOOKS = 20, 25
NAMESPACE = "digitalis-scrim"


def dimmed_by_another() -> bool:
    """Return whether another process has a layer up that dims the screen."""
    screens = hypr.get("layers", 0.2) or {}
    return any(x.get("namespace") in (NAMESPACE, "digitalis-overview") and x.get("pid") != os.getpid()
               for screen in screens.values() for level in screen.get("levels", {}).values() for x in level)


class Scrim:
    def __init__(self, app: Gtk.Application, card: Gtk.Window) -> None:
        self.card = card
        shell = env.layer_shell()
        win = self.win = Gtk.Window(application=app, decorated=False, focusable=False)
        win.add_css_class("scrim")
        shell.init_for_window(win)
        shell.set_namespace(win, NAMESPACE)
        shell.set_layer(win, shell.Layer.OVERLAY)
        for edge in (shell.Edge.TOP, shell.Edge.BOTTOM, shell.Edge.LEFT, shell.Edge.RIGHT):
            shell.set_anchor(win, edge, True)
        shell.set_exclusive_zone(win, -1)
        shell.set_keyboard_mode(win, shell.KeyboardMode.NONE)
        self.shell, self.on, self.timer = shell, None, 0
        self.waits: object | None = None        # for the other card, on a thread

    def show(self, monitor) -> None:
        """Dim a screen. Call it before the card is presented: of two overlay layers, the later one is above."""
        self._stop()
        if self.win.get_visible() and monitor is not self.on:
            self.win.set_visible(False)
        self.on = monitor
        if monitor is not None:
            self.shell.set_monitor(self.win, monitor)
        self.win.remove_css_class("over")
        if not self.win.get_visible():
            self.win.realize()
            modal.inert(self.win)       # before the first frame
            self.win.present()
        GLib.idle_add(self._shown)

    def _shown(self) -> bool:
        if not self.timer and not self.waits:              # closed again meanwhile
            self.win.add_css_class("shown")
        return False

    def hide(self) -> None:
        self._stop()
        if modal.handing_over():
            self.win.add_css_class("over")
            waits = self.waits = object()
            threading.Thread(target=self._look, args=(waits,), daemon=True).start()
        else:
            self._fade()

    def _look(self, waits: object) -> None:
        """Wait on a thread until the other card dims the screen: a busy Hyprland answers late, and so do its frames."""
        for _ in range(LOOKS):
            time.sleep(LOOK_MS / 1000)
            if self.waits is not waits or dimmed_by_another():
                break
        GLib.idle_add(self._seen, waits)

    def _seen(self, waits: object) -> bool:
        if self.waits is waits:                 # not shown again meanwhile
            self.waits = None
            self._fade()
        return False

    def _fade(self) -> bool:
        self.win.remove_css_class("shown")
        self.timer = GLib.timeout_add(1 if motion.still() else GONE_MS, self._gone)
        return False

    def _gone(self) -> bool:
        # A card that still releases the keyboard may open again, and this has to be under it.
        if self.card.get_visible():
            return True
        self.timer = 0
        self.win.set_visible(False)
        return False

    def _stop(self) -> None:
        self.waits = None
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
