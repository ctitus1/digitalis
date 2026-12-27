"""Let Steam stop drawing while its window can't be seen.

An XWayland app never hears that its window is on another workspace or under a fullscreen game. This
runs as a thread of the session's watch. While a window of Steam is out of view, it gets the X11
state of a minimised one (_NET_WM_STATE_HIDDEN), and Steam's Chromium stops drawing. Otherwise it
draws at the screen's rate, which takes half a core for the front page of its store.

A window that comes into view loses the state at once, before anything else is worked out. One that
leaves gets it after SETTLE seconds, so that passing by costs nothing. Hyprland writes the whole
state anew when focus moves, which drops this one. So each event leads to another look.
"""
from __future__ import annotations

import threading

from .proc import say

from common import hypr, x11            # base puts widgets/ on sys.path

# WORKAROUND(hyprland 0.53, docs/develop/windows.md#what-digitalis-adds): an XWayland app never hears
# that its window is out of view, so Steam goes on drawing it.
CLASSES = {"steam"}
SETTLE = 1.5
AGAIN, AGAIN_MOST = 0.3, 5.0     # after a look that got no answer: twice as long each time
EVENTS = {b"workspacev2", b"focusedmonv2", b"activespecialv2", b"activewindowv2", b"movewindowv2", b"fullscreen",
          b"openwindow", b"closewindow", b"monitoraddedv2", b"monitorremoved", b"togglegroup", b"changefloatingmode"}


def in_view(c: dict, clients: list[dict], monitors: list[dict]) -> bool:
    """Return whether any part of this window is on a screen."""
    shown = {(m.get(k) or {}).get("id") for m in monitors for k in ("activeWorkspace", "specialWorkspace")} - {0, None}
    ws = c["workspace"]["id"]
    if c.get("hidden") or not c.get("mapped", True) or (ws not in shown and not c.get("pinned")):
        return False
    # 2 is a real fullscreen window. Hyprland draws only what floats over it.
    return bool(c.get("fullscreen")) or c.get("pinned") or c.get("overFullscreen") or not any(
        (o.get("fullscreen") or 0) & 2 and o["workspace"]["id"] == ws for o in clients)


class Unseen:
    def __init__(self) -> None:
        self.told: dict[str, set[int]] = {}      # Hyprland's address of a hidden window: its X11 windows
        self.timer: threading.Timer | None = None
        self.again = AGAIN                       # the wait after the next look without an answer
        self.lock = threading.Lock()
        self.there = True                        # a window of CLASSES may be open: look at every event
        self.fresh = True                        # an earlier watch may have left windows hidden

    def run(self) -> None:
        """Follow Hyprland's events. This is the thread's whole work, until Hyprland ends."""
        self.hide()
        hypr.follow(self.heard, self.see, "unseen")

    def heard(self, line: bytes) -> None:
        event, _, data = line.partition(b">>")
        if event == b"openwindow" and data.split(b",", 3)[2:3] in [[c.encode()] for c in CLASSES]:
            self.there = True
        if self.there and event in EVENTS:
            self.see()

    def see(self, hide: bool = False) -> None:
        """Look, and again if there was no answer: a window that has come back would stay frozen."""
        try:
            self.look(hide)
            self.again = AGAIN
        except (OSError, ValueError, KeyError) as e:
            if isinstance(e, OSError) and hypr.gone():
                return
            if self.again == AGAIN:
                say(f"unseen windows: {type(e).__name__}: {e}")
            wait, self.again = self.again, min(2 * self.again, AGAIN_MOST)
            self.later(wait, self.see)

    def look(self, hide: bool = False) -> None:
        with self.lock:
            clients, monitors = hypr.answers("clients", "monitors")
            mine = {c["address"]: c for c in clients if c.get("xwayland") and c.get("class") in CLASSES}
            self.there = bool(mine)
            self.told = {a: ids for a, ids in self.told.items() if a in mine}
            if not mine:
                return
            if self.fresh:
                x11.set_hidden([w.id for w in x11.windows() if w.cls in CLASSES and not w.popup], False)
                self.fresh = False
            away = {a: c for a, c in mine.items() if not in_view(c, clients, monitors)}
            # Use the X11 windows noted at the time. A window can return at another size, which
            # Hyprland lists before the X server has it. If match() missed it, it would stay frozen.
            if back := [a for a in self.told if a not in away]:
                x11.set_hidden(sorted(set().union(*(self.told[a] for a in back))), False)
                for a in back:
                    del self.told[a]
            if not away:
                return
            if hide:
                wins = [w for w in x11.windows() if not w.popup]
                shown = {w.id for a, c in mine.items() if a not in away for w in x11.match(c, wins)}
                for a, c in away.items():
                    if ids := {w.id for w in x11.match(c, wins)} - shown:
                        self.told[a] = ids
                x11.set_hidden(sorted(set().union(*self.told.values())), True)
                return
        self.later()

    def later(self, seconds: float | None = None, then=None) -> None:
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(SETTLE if seconds is None else seconds, then or self.hide)
        self.timer.daemon = True
        self.timer.start()

    def hide(self) -> None:
        self.see(hide=True)

    def stop(self) -> None:
        """Show all of them as visible again, because nothing will do it later."""
        if self.timer:
            self.timer.cancel()
        try:
            x11.set_hidden(sorted(set().union(*self.told.values())), False)
        except OSError:
            pass
