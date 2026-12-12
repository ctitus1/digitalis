#!/usr/bin/env python3
"""digitalis-zones: snap zones while a window is being dragged.

Drag any window, by its title bar or with Super+drag, and an overlay shows where it can land:
  screen edges   left / right half; top edge (the bar): fill the screen; corners: quarters
  top centre     a layout strip just under the bar: halves, ⅓ + ⅔, ⅔ + ⅓, three columns, quarters,
                 top / bottom, a centred ⅔ column, fill. Hover a cell to pick it.
Let go over a zone and the window takes it (place.py). With other tiled windows on the workspace
a half (or a third) goes through the layout: the window, floating or not, becomes one side of the
root split and the rest share the other side. Zones a split can't express (quarters, a middle
column), or a window alone, float it there. A floating window snapped this way gets its own size
back when it is dragged out again. The edges catch the pointer 28 px out and hold it until it is
64 px away, so a drop that wobbles still lands.

Splitting, like Foxglove's panels: a dragged window over another (tiled) window splits it on the
side the pointer is nearest (by the target's diagonals), so splits nest. The target says so while
the drag is over it, and what it says is what a drop does at that moment:
  a tiled window   goes back into the layout wherever it is let go (Hyprland does that itself), so
                   its preview shows at once: the target outlined, the half it gives up lit, the
                   label naming the half. We tell Hyprland the side beforehand (`layoutmsg
                   preselect`, which it clears once used, and we clear whenever the preview goes),
                   so it lands where the preview showed.
  a floating one   stays floating unless it is held still over the target for DWELL. Until then the
                   target shows a faint hint: outlined, the nearest half tinted, a HOLD TO SPLIT
                   chip whose rail fills as the hold runs. The hint follows the pointer from side to
                   side at once; moving on starts the hold again. Held, it becomes the same preview
                   as above, and a drop puts the window in: the target focused, the side
                   preselected, the window tiled.
The hold stays (and stays 0.45 s) because letting go of a floating window on top of tiled ones is
how it is put somewhere: a hand that stops and lets go takes a few hundred ms doing it, and none of
those drops may split. A window travelling fast (a flick on its way to an edge or the strip) shows
nothing on the windows it crosses.

New windows open in front: a tiled window would open under any floating one, so a window that was
snapped to a half while alone (floated there) joins the layout in its half when another opens on
its workspace, and a new window that would still be mostly hidden under a floating one floats,
centred, in front of it.

While a drag is on, RUN/dragging is kept fresh: the bar's hover panels stay shut under a drag.

Edges and gaps (tiles.py; Zones.edge): a press on a window's edge resizes along that edge only
(Hyprland's own border resize always takes a corner), a press on a corner both ways, and a corner
reaches a quarter of each side from its end (40 to 96 px). The edge is the gap outside the window
and a band inside it (5 px; 8 of a terminal's padding; the top 4 px of a title bar), so two
windows 12 px apart have 22 to 28 px to grab between them. A double-click on the gap between two
tiled windows evens the workspace's tiled windows out. The cursor says which a press will be:
over every strip where it is ours, edges.py keeps a surface that asks for that edge's or
corner's fan, and keeps it for as long as the drag lasts (Hyprland shows a border's cursor only
where it has a border, and none while a button is down).

Seeing a drag without reading input devices: Hyprland exposes no drag events, and the title-bar
plugin swallows the presses, so this process watches the focused window (20 Hz, ~0.03 ms a look;
5 Hz once the pointer and the window have been still for REST s; once a second, without a look,
while the session is locked or every screen is off).
A window that moves, or a tiled one that turns floating, is watched: it is a drag once it has kept
its place relative to the pointer over 8 px of pointer travel. A window a key put somewhere stands
still while the pointer moves on, and is let be. A Super+drag ends the moment the button comes up
(two binds that consume nothing report the left button on Hyprland's event socket, binds.conf). A
title-bar drag ends when a tiled window drops back into the layout, or when the window stops
following the pointer; a pointer held still is nudged by three pixels (back and forth): during a drag
the window moves with it, so a window that doesn't move has been let go. That nudge is the only way
to tell for a title-bar drag (the plugin keeps the release from the binds too), so it is kept to
where nothing else tells: never for a Super+drag until its release is overdue, and not while a
floating window is held over a tiled one for a split (the window would shake under the hint): there
one nudge comes as the hold completes, hidden in the preview that comes up, and a window that
doesn't follow it was let go before the hold was done (no split). The zone taken is the one
where the button came up (where the window stopped), not where the pointer went on to. Pushed up
into the bar, the window fills the screen. (The bar sits on the bottom layer: the title-bar plugin
takes no release over a top or overlay layer, and a drag let go over a top-layer bar never ended.)
Hyprland's own edge snapping is paused for the length of a drag (it would hold the window still and
look like a release), and the next run puts it back if this one is killed mid-drag.

Signals: SIGUSR2 re-read palette · SIGTERM quit
"""
from __future__ import annotations

import json
import math
import os
import re
import signal
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

try:                                    # GLib 2.80 moved its Unix helpers to GLibUnix; the old names warn
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix  # noqa: E402
    unix_signal_add, unix_fd_add_full = GLibUnix.signal_add, GLibUnix.fd_add_full
except (ValueError, ImportError):
    unix_signal_add, unix_fd_add_full = GLib.unix_signal_add, GLib.unix_fd_add_full

import cairo  # noqa: E402

import edges  # noqa: E402
import place  # noqa: E402
import tiles  # noqa: E402
from place import Geo, batch, has_bar, hj, hypr, option, split_plan  # noqa: E402

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
STATE = CONF / "digitalis" / "state.json"
RUN = _env.runtime_dir()

T = 1 / 3
LAYOUTS = [  # (fx, fy, fw, fh) of each cell, as fractions of the usable area
    [(0, 0, .5, 1), (.5, 0, .5, 1)],
    [(0, 0, T, 1), (T, 0, 2 * T, 1)],
    [(0, 0, 2 * T, 1), (2 * T, 0, T, 1)],
    [(0, 0, T, 1), (T, 0, T, 1), (2 * T, 0, T, 1)],
    [(0, 0, .5, .5), (.5, 0, .5, .5), (0, .5, .5, .5), (.5, .5, .5, .5)],
    [(0, 0, 1, .5), (0, .5, 1, .5)],
    [(T / 2, 0, 2 * T, 1)],
    [(0, 0, 1, 1)],
]
TW, TH, TG, TPAD = 78, 50, 10, 10                       # layout strip: tile size, gap, padding
EDGE = 28                                               # px from a screen edge that catches the pointer
HOLD = 64                                               # ... and how far it may then wander and stay caught
IDLE_MS, DRAG_MS = 50, 16
REST_MS, REST = 200, 10.0                               # idle once the pointer and the window have been still REST s
DARK_MS = 1000                                          # the session locked, or every screen off: nothing to drag
# events after which a window's edge, or a panel over one, may be somewhere else (Zones.strips)
MOVES = (b"openwindow>>", b"closewindow>>", b"movewindowv2>>", b"changefloatingmode>>", b"fullscreen>>", b"workspacev2>>",
         b"activespecialv2>>", b"focusedmonv2>>", b"activewindowv2>>", b"pin>>", b"togglegroup>>", b"moveintogroup>>",
         b"moveoutofgroup>>", b"openlayer>>", b"closelayer>>", b"monitoraddedv2>>", b"monitorremovedv2>>", b"configreloaded>>")
IDLE_SLOW_MS = 250                                      # idle under a fullscreen window (a game): nothing to drag
TOP_REACH = 10                                          # px under the bar that still count as the top edge
HELD_FRESH = 1.5                                        # s: a press older than this didn't start this drag
DWELL = 0.45                                            # s a floating window is held over another before a drop splits it
HINT_REST = 0.1                                         # s of that hold before its rail starts to fill
HINT_STEPS = 12                                         # steps the hold's rail fills in (a redraw each)
SIDES = {"l": "LEFT", "r": "RIGHT", "u": "TOP", "d": "BOTTOM"}   # a split's half of its target, as frac_label words it
DRAG_MARK = RUN / "dragging"                            # fresh while a drag is on: the bar's hover holds off
MARK_FRESH = 1.5                                        # s: how old a mark the bar still counts (quick.py)
MARK_TAIL = 0.35                                        # s the mark still counts after a drop
SNAP_FILE = RUN / "zones.snap"                          # there while edge snapping is off for a drag
DEBUG = bool(os.environ.get("DIGITALIS_ZONES_DEBUG"))
# Windows that draw their own title bar and so get none from hyprbars (the no-bar rules in
# templates/hypr-plugins.conf) are dragged by a part of themselves (Zones.grip):
# (class, title, how many px from the top drag; 0 = the whole window)
GRIPS = (
    (re.compile(r""), place.PIP, 0),                    # picture-in-picture: the video is the handle
)
GRIP_TRAVEL = 6                                         # px the pointer goes with the button down before it is a drag
DOUBLE_MS, DOUBLE_PX = 400, 5                           # two presses are a double-click (GTK's own settings, when it tells)


def log(*a) -> None:
    if DEBUG:
        print(f"{time.monotonic():.3f}", *a, file=sys.stderr, flush=True)


# orange's own colours and the display face: what the overlay draws in without a rendered palette
FALLBACK = {"primary": "#f17b00", "primary_fill": "#ff984f", "on_primary": "#171514", "fg": "#f0ece9",
            "fg_dim": "#bfbbb8", "bg": "#171514", "bg_alt": "#1d1b19", "border": "#3a3736", "border_strong": "#4a4745",
            "overlay": "#2b2827", "font": "Barlow Semi Condensed"}


def locked() -> bool:
    """The session is locked: `digitalis lock` is running (its pid file names a live one)."""
    try:
        pid = int((RUN / "lock.pid").read_text())
        return b"lock" in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except (OSError, ValueError):
        return False


def palette() -> dict:
    """The current mode's colours, plus "font": the palette's display face."""
    try:
        pal = json.loads((CURRENT / "palette.json").read_text())
    except (OSError, ValueError):
        return dict(FALLBACK)
    try:
        mode = json.loads(STATE.read_text()).get("mode")
    except (OSError, ValueError, AttributeError):
        mode = None
    modes = pal.get("modes") or {}
    m = modes.get(mode or pal.get("mode") or "orange") or modes.get("orange") or {}
    return {**FALLBACK, **m, "font": (pal.get("fonts") or {}).get("display") or FALLBACK["font"]}


def rgba(hexs: str, a: float = 1.0) -> Gdk.RGBA:
    c = Gdk.RGBA()
    c.parse(hexs or "#888888")
    c.alpha = max(0.0, min(1.0, a))
    return c


def rect(x: float, y: float, w: float, h: float) -> Graphene.Rect:
    return Graphene.Rect().init(x, y, max(0.0, w), max(0.0, h))


def frac_label(f: tuple) -> str:
    fx, fy, fw, fh = f
    if fw > .99 and fh > .99:
        return "FILL"
    size = {.25: "¼", .5: "½", round(T, 3): "⅓", round(2 * T, 3): "⅔", round(T / 2, 3): "⅙"}.get(round(fw * fh, 3), "")
    h = "" if fw > .99 else "LEFT" if fx < .01 else "RIGHT" if fx + fw > .99 else "CENTRE"
    v = "" if fh > .99 else "TOP" if fy < .01 else "BOTTOM"
    return " ".join(p for p in (v, h, size) if p)


class Drag:
    def __init__(self, w: dict, c: tuple, tiled: bool):
        self.addr, self.cls, self.ws = w["address"], w.get("class", ""), w["workspace"]["id"]
        self.tiled = tiled
        self.w0, self.c0 = tuple(w["at"]), c   # window and pointer the drag is measured from
        self.wb, self.cb = self.w0, c          # ... and the watch (before it is known to be a drag)
        self.held = False                      # the binds saw the press (a Super+drag): its release ends it
        self.held_at = 0.0
        self.t0 = time.monotonic()
        self.zone: dict | None = None          # the zone under the pointer when the window last followed it
        self.last_c = c
        self.last_t = time.monotonic()         # when last_c was read (watch)
        self.dwell_at = c                      # where the pointer settled over a split target
        self.trail: list[tuple] = []           # (time, x, y) of the last looks: how fast it travels
        self.still_since = time.monotonic()
        self.nudge: tuple | None = None        # cursor position we nudged to, awaiting the window
        self.nudge_dir = 1
        self.nudges = 0
        self.proved = 0.0                      # when the window last took a nudge (the button still down)
        self.prove = False                     # a split hold is done: prove the button is down before arming
        self.hinting = False                   # a split hold is running (its hint is up): no nudges
        self.snapped = False                   # a floating window we had snapped before this drag
        self.tiles: list[dict] = []            # the workspace's other tiled windows (split targets)
        self.tiles_at = 0.0
        self.over: str | None = None           # the window the pointer is over (a split target)
        self.over_since = 0.0
        self.armed = False                     # its split preview is showing (a drop splits)
        self.left_at = 0.0                     # when the pointer last left a target while armed
        self.presel: str | None = None         # the side we told Hyprland (tiled drags), or None


class Zones(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.mode = "idle"                      # idle | watch | drag
        self.prev: dict | None = None
        self.drag: Drag | None = None
        self.mem: dict[str, dict] = {}          # address -> {"orig": (w, h), "rect": (x, y, w, h)} we snapped
        self.cooldown = 0.0
        self.ms = IDLE_MS
        self.mon: dict | None = None
        self.mons: list[dict] = []
        self.snap_was = 1
        self.marked = 0.0
        self.slow = False                       # poll at IDLE_SLOW_MS (a fullscreen window is up)
        self.still_since = time.monotonic()     # when the pointer or the active window last changed
        self.last_c: tuple | None = None        # the pointer at the last idle look
        self.dark = False                       # locked, or every screen off: no looks at all
        self.dark_at = 0.0                      # when that was last asked
        self.floats_overlap = True              # two floating windows overlap: focus changes which is on top
        self.btn_down = self.btn_up = 0.0       # the left button, as the binds report it
        self.grip_up = threading.Event()        # set while it is up (grip)
        self.presses = 0                        # how many presses the binds have reported (edge)
        self.modpress = 0.0                     # when a press with Super was reported (binds.conf: digitalis:modpress)
        self.gap_press: tuple | None = None     # the last press on a gap between tiled windows: (when, where, workspace)
        self.double = (DOUBLE_MS / 1000, DOUBLE_PX)
        self.snap_at = 0.0                      # a snap key moved a window (and the pointer with it)
        self.pending: dict[str, int] = {}       # windows that opened out of sight: address -> workspace
        self.edges = edges.Edges(lambda *a: print("zones:", *a, file=sys.stderr, flush=True))   # the cursor on our edges
        self.edges_due = threading.Event()      # the windows may have moved: work the strips out again
        self.pal = palette()
        self.connect("activate", self.build)

    # ui ---------------------------------------------------------------------
    def build(self, _app) -> None:
        self.hold()
        css = Gtk.CssProvider()
        css.load_from_string("window.zones { background: transparent; }")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        win = Gtk.Window(application=self)
        win.add_css_class("zones")
        win.set_decorated(False)
        if LayerShell and LayerShell.is_supported():
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, "digitalis-zones")
            LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
            for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
                LayerShell.set_anchor(win, edge, True)
            LayerShell.set_exclusive_zone(win, -1)
            LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)
        self.view = View(self)
        win.set_child(self.view)
        win.set_can_target(False)
        # pointer input goes straight through: the overlay must never take the drag's pointer
        win.connect("map", lambda w: w.get_surface().set_input_region(cairo.Region()))
        self.win = win
        RUN.mkdir(parents=True, exist_ok=True)
        (RUN / "zones.pid").write_text(str(os.getpid()))
        if SNAP_FILE.exists():
            self.snap_on()                      # a run killed mid-drag left Hyprland's edge snapping off
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, self.on_reload)
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (self.quit(), False)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (self.quit(), False)[1])
        self.timer = GLib.timeout_add(self.ms, self.tick)
        st = Gtk.Settings.get_default()
        if st:
            self.double = ((st.props.gtk_double_click_time or DOUBLE_MS) / 1000, st.props.gtk_double_click_distance or DOUBLE_PX)
        threading.Thread(target=self.events, daemon=True).start()
        self.edges.start()
        threading.Thread(target=self.strips, daemon=True).start()
        self.edges_due.set()

    def strips(self) -> None:
        """Where a press on an edge is ours, for the cursor there (edges.py; a thread of its own):
        worked out again whenever the windows may have changed, and once more when they have
        settled (an event comes before the layout has answered it). Not while an edge is being
        dragged: the strips the drag began in stay until the button comes up (edges.py), and the
        drag would only be slowed."""
        again = 0.0
        while True:
            if not self.edges_due.wait(max(0.05, again - time.monotonic()) if again else None):
                again = 0.0                                     # the second look
            else:
                time.sleep(0.03)                                # a burst of events is one change
                if self.edges.held:
                    time.sleep(0.05)                            # after the drag (still due)
                    continue
                self.edges_due.clear()
                again = time.monotonic() + 0.4
            try:
                _p, clients, mons, layers = tiles.look()
                if mons:
                    sc = tiles.Scene(clients, mons, layers, tiles.geo())
                    self.floats_overlap = sc.floats_overlap()
                    self.edges.set(sc.strips(), mons)
            except Exception as e:  # noqa: BLE001 - a look that failed: the next change looks again
                print("zones: strips:", repr(e), file=sys.stderr, flush=True)

    def on_reload(self) -> bool:
        self.pal = palette()
        self.view.queue_draw()
        return True

    # sampling -----------------------------------------------------------------
    def tick(self) -> bool:
        try:
            self.step()
        except Exception as e:  # noqa: BLE001 - never die mid-drag with edge snapping off
            print("zones:", repr(e), file=sys.stderr, flush=True)
            try:
                self.finish()
            except Exception as e2:  # noqa: BLE001 - an error here would end the timer: zones gone
                print("zones: finish:", repr(e2), file=sys.stderr, flush=True)
                self.mode, self.drag, self.prev = "idle", None, None
        if self.mode != "idle":
            ms = DRAG_MS
        elif self.dark:
            ms = DARK_MS
        elif self.slow:
            ms = IDLE_SLOW_MS
        else:
            ms = REST_MS if time.monotonic() - self.still_since > REST else IDLE_MS
        if ms != self.ms:
            self.ms = ms
            self.timer = GLib.timeout_add(ms, self.tick)
            return False
        return True

    def cursor(self) -> tuple[float, float]:
        c = hj("cursorpos") or {}
        return float(c.get("x", 0)), float(c.get("y", 0))

    def look(self) -> tuple[tuple[float, float] | None, dict | None]:
        """The pointer and the active window from one request. Hyprland answers a batch in one go,
        so the two always agree (three separate requests took 13-27 ms, time in which a moving
        pointer made them disagree and the look was thrown away); one takes about 0.02 ms. A
        compositor that doesn't answer within 0.3 s is a look that failed (this is the UI thread)."""
        try:
            r = hypr("[[BATCH]]j/cursorpos;j/activewindow", timeout=0.3)
        except OSError:
            return None, None
        dec, out, i = json.JSONDecoder(), [], 0
        while len(out) < 2:
            while i < len(r) and r[i].isspace():
                i += 1
            try:
                obj, i = dec.raw_decode(r, i)
            except ValueError:
                break
            out.append(obj)
        if len(out) < 2 or not isinstance(out[0], dict) or "x" not in out[0]:
            return None, None
        return (float(out[0]["x"]), float(out[0]["y"])), (out[1] if isinstance(out[1], dict) else None)

    def darkness(self, now: float) -> bool:
        """Is the session locked or every screen off? Asked once a second at most."""
        if now - self.dark_at >= 1.0:
            self.dark_at = now
            if locked():
                self.dark = True
            else:
                mons = hj("monitors")
                self.dark = bool(mons) and all(not m.get("dpmsStatus", True) for m in mons)
        return self.dark

    def step(self) -> None:
        now = time.monotonic()
        if self.mode == "idle":
            if self.darkness(now):
                self.prev = None
                return
            c, w = self.look()
            if w and not w.get("address"):
                w = None
            p, self.prev = self.prev, w
            if c != self.last_c or (w or {}).get("address") != (p or {}).get("address"):
                self.still_since, self.last_c = now, c
            self.edges.pointer(c)
            keys = ("at", "size", "floating", "fullscreen", "pinned") + (("address",) if self.floats_overlap else ())
            if (w is None) != (p is None) or (w and any(w.get(k) != p.get(k) for k in keys)):
                self.edges_due.set()                            # no event tells of a window moved or resized
            self.slow = bool(w and int(w.get("fullscreen") or 0) >= 2)   # real fullscreen, not filled
            if not w or not p or w["address"] != p["address"] or w.get("fullscreen") or now < self.cooldown:
                return
            if w["floating"] != p["floating"] or w["at"] != p["at"]:
                log("idle: change", w["address"], p["floating"], "->", w["floating"], p["at"], "->", w["at"], w["size"])
            if w["floating"] and not p["floating"]:
                self.watch(w, tiled=True)                       # a tiled window was just picked up
            elif w["floating"] and w["size"] == p["size"] and w["at"] != p["at"]:
                self.watch(w, tiled=False)                      # a floating window is moving
            return

        d = self.drag
        if self.mode == "drag" and now - self.marked > 0.4:
            self.mark()
        c, w2 = self.look()
        if c is None:
            return
        w = w2 if w2 and w2.get("address") else None
        if not w or w["address"] != d.addr:
            log("focus moved away: end")
            return self.finish()
        if d.tiled and not w["floating"]:
            if self.mode == "watch":
                return self.finish()
            log("tiled drop")
            # dropped back into the layout: the zone where the button came up (the pointer is still
            # there; the window's own place now is the layout's). A flick reaches the edge a few ms
            # before it lets go, after the last look, so the zone shown last can be from mid-flight
            return self.release(w, c, exact=True)
        if self.mode == "watch":
            # a drag keeps the window where it was relative to a moving pointer: over 8 px of pointer,
            # the window went the same way. A window a key put somewhere stands still while the
            # pointer moves on; one Hyprland is placing (a tiled one picked up re-centres under the
            # pointer) moves without it: measure again from there
            # A pointer that jumps (no hand moves it 150 px between two looks) was put there: a
            # snap key carries it along with the window it moved, which would look just like a drag
            jump = now - self.snap_at < 0.6 or (
                math.hypot(c[0] - d.last_c[0], c[1] - d.last_c[1]) > 150 and now - d.last_t < 0.04)
            d.last_c, d.last_t = c, now
            pdx, pdy = c[0] - d.cb[0], c[1] - d.cb[1]
            wdx, wdy = w["at"][0] - d.wb[0], w["at"][1] - d.wb[1]
            if jump:
                d.wb, d.cb = tuple(w["at"]), c
            elif math.hypot(pdx, pdy) >= 8:
                if max(abs(wdx - pdx), abs(wdy - pdy)) <= 2.5:
                    log("drag", d.addr, "tiled" if d.tiled else "floating", "held" if d.held else "")
                    return self.confirm(w, c)
                if max(abs(wdx), abs(wdy)) <= 1:
                    log("watch: the window stands still under a moving pointer: not a drag")
                    return self.finish()
                d.wb, d.cb = tuple(w["at"]), c
            elif max(abs(wdx), abs(wdy)) > 1 and math.hypot(pdx, pdy) < 1:
                d.wb, d.cb = tuple(w["at"]), c
            if now - d.t0 > 6.0:
                log("watch: timed out")
                self.finish()
            return

        if d.held and self.btn_up > d.held_at:
            # the binds saw the button come up (a Super+drag). A tiled window drops back into the
            # layout with it (the branch above, next look); a floating one stops where it is
            if not d.tiled:
                log("button up: released")
                return self.release(w, self.release_point(w, c), exact=True)
            if now - self.btn_up > 0.15:
                log("button up, the window still floating: released")
                return self.release(w, c)
        wdx, wdy = w["at"][0] - d.w0[0], w["at"][1] - d.w0[1]
        cdx, cdy = c[0] - d.c0[0], c[1] - d.c0[1]
        follows = max(abs(wdx - cdx), abs(wdy - cdy)) <= 2.5
        if d.nudge is not None:
            step, wx0 = d.nudge
            if (w["at"][0] - wx0) * step <= 0:
                # the window didn't take the pointer's step with it: the button is up
                log("nudge not followed: released")
                return self.release(w, d.last_c)
            d.nudge = None                                      # still held: the window took the nudge
            d.proved, d.prove = now, False
            d.last_c = c                                        # (our pixel, not the user moving)
            self.track(w, c)
            return
        if not follows:
            still = abs(wdx) <= 1 and abs(wdy) <= 1
            if d.tiled:
                # a tiled window being dragged follows exactly; it ends by dropping into the layout.
                # Moved otherwise, Hyprland re-placed it: measure from there. Standing still while
                # the pointer goes on, it isn't being dragged (any more)
                if not still:
                    d.w0, d.c0 = tuple(w["at"]), c
                elif math.hypot(cdx, cdy) >= 24:
                    log("tiled drag: the window no longer follows the pointer: over")
                    self.finish()
                return
            log("window stopped following: released")
            return self.release(w, self.release_point(w, c), exact=True)

        moved = math.hypot(c[0] - d.last_c[0], c[1] - d.last_c[1]) > 0.5
        if moved:
            d.still_since = now
            d.nudges = 0
        d.last_c = c
        self.track(w, c)
        # held still: nudge the pointer to learn whether the button is still down (a
        # Super+drag reports its release; for it this is only a fallback). Not while a split hold
        # runs (the hint is up, not yet armed): the hold ends with one, to prove the button is down
        wait = 1.0 if d.held else 0.09 if d.nudges == 0 else 0.3
        due = d.prove or (not d.hinting and now - d.still_since > wait)
        if not d.tiled and (d.prove or not moved) and due:
            m = self.mon
            # 3 px, first towards the middle of the screen (a pointer pinned to an edge can't go
            # further out), then back. Not 2: Hyprland moves a dragged window only once the pointer
            # is a whole pixel from where it last moved it, and a hand slowing to a stop leaves the
            # pointer up to a pixel short of that point. We read its place rounded down, so a 2 px
            # step from there could come to less than one (a window held still left of the middle,
            # reached from the right, was taken for let go: every other hold-to-split ended there)
            step = (3 if c[0] < m["x"] + m["lw"] / 2 else -3) * d.nudge_dir
            d.nudge_dir = -d.nudge_dir
            d.nudges += 1
            d.still_since = now
            d.nudge = (step, w["at"][0])
            hypr(f"dispatch movecursor {round(c[0]) + step} {round(c[1])}")
            log("nudge", step, "zone", d.zone and d.zone["label"])

    def release_point(self, w: dict, c: tuple) -> tuple[float, float]:
        """Where the button came up: the window stopped there, at its offset from the pointer (the
        pointer itself may have gone on since)."""
        d = self.drag
        if not w["floating"]:
            return c
        return w["at"][0] - (d.w0[0] - d.c0[0]), w["at"][1] - (d.w0[1] - d.c0[1])

    def watch(self, w: dict, tiled: bool) -> None:
        self.drag = d = Drag(w, self.cursor(), tiled)
        # a press the binds saw and no release since: a Super+drag (a title-bar press never reaches
        # the binds). Only a fresh one: the release of a click that ends a stuck title-bar drag is
        # swallowed by the plugin, and a press left over from it must not mark the next drag
        d.held = self.btn_down > self.btn_up and time.monotonic() - self.btn_down < HELD_FRESH
        d.held_at = self.btn_down
        self.mode = "watch"

    def mark(self) -> None:
        """RUN/dragging, kept fresh while a drag may be on (the bar reads its age, so one left
        behind by a crash stops counting within 1.5 s)."""
        self.marked = time.monotonic()
        try:
            DRAG_MARK.touch()
        except OSError:
            pass

    def confirm(self, w: dict, c: tuple) -> None:
        d = self.drag
        self.mode = "drag"
        d.w0, d.c0 = tuple(w["at"]), c
        d.last_c = c
        d.still_since = time.monotonic()
        m = self.mem.get(d.addr)
        d.snapped = bool(m and not d.tiled and abs(m["rect"][2] - w["size"][0]) <= 2
                         and abs(m["rect"][3] - w["size"][1]) <= 2)
        self.mons = hj("monitors") or []
        for mo in self.mons:
            sc = mo.get("scale") or 1.0
            mo["lw"], mo["lh"] = mo["width"] / sc, mo["height"] / sc
            if mo.get("transform", 0) % 2:
                mo["lw"], mo["lh"] = mo["lh"], mo["lw"]
        self.geo = g = Geo()
        self.go, self.gi, self.border, self.bar = g.go, g.gi, g.border, g.bar
        self.snap_was = int(option("general:snap:enabled", 0))
        if self.snap_was:
            hypr("keyword general:snap:enabled 0")
            try:
                SNAP_FILE.write_text("1")
            except OSError:
                pass
        self.mark()
        self.mon = None
        self.track(w, c)
        self.view.begin()
        self.win.set_visible(True)

    def rescue(self, addr: str) -> None:
        """A floating window let go with its title bar in the bar's band would cover the bar (it
        sits on the bottom layer): bring the title bar back out, as Hyprland would for a new window."""
        if self.mode != "idle":
            return
        k = next((k for k in hj("clients") or [] if k["address"] == addr), None)
        if not k or not k["floating"] or k.get("fullscreen") or k.get("pinned") or k["workspace"]["id"] < 0:
            return
        mons = [place.logical(mo) for mo in hj("monitors") or []]
        mo = next((mo for mo in mons if mo["id"] == k.get("monitor")), None)
        if not mo:
            return
        rt = (mo.get("reserved") or [0, 0, 0, 0])[1]
        g = Geo()
        bar = g.bar if has_bar(k) else 0
        top = mo["y"] + rt
        if rt <= 0 or k["at"][1] - bar - g.border >= top:
            return
        x = min(max(k["at"][0], mo["x"] - k["size"][0] + 80), mo["x"] + mo["lw"] - 80)
        y = round(top + g.go + bar + g.border)
        log("rescue", addr, k["at"], "->", (x, y))
        hypr(f"dispatch movewindowpixel exact {round(x)} {y},address:{addr}")

    # zones --------------------------------------------------------------------
    def monitor_at(self, c: tuple) -> dict | None:
        for m in self.mons:
            if m["x"] <= c[0] < m["x"] + m["lw"] and m["y"] <= c[1] < m["y"] + m["lh"]:
                return m
        return self.mon or (self.mons[0] if self.mons else None)

    def area(self, m: dict) -> tuple[float, float, float, float]:
        return place.area(m, self.geo)

    def cell(self, m: dict, f: tuple) -> tuple[int, int, int, int]:
        return place.cell(m, f, self.geo)

    def strip_geom(self, m: dict) -> tuple[float, float, float, float]:
        n = len(LAYOUTS)
        sw = 2 * TPAD + n * TW + (n - 1) * TG
        rt = m.get("reserved", [0, 0, 0, 0])[1]
        return (m["lw"] - sw) / 2, rt + 10, sw, 2 * TPAD + TH

    def hit(self, m: dict, c: tuple, prev: dict | None = None) -> tuple[dict | None, bool, tuple | None]:
        """(zone, strip open?, (tile, cell) hovered) for the pointer at c. An edge catches the pointer
        EDGE px out; the zone it showed (prev) holds until the pointer is HOLD px away."""
        x, y = c[0] - m["x"], c[1] - m["y"]
        W, H = m["lw"], m["lh"]
        rt = m.get("reserved", [0, 0, 0, 0])[1]
        sx, sy, sw, sh = self.strip_geom(m)
        near_strip = sx - 60 <= x <= sx + sw + 60 and y <= sy + sh + 70
        top = y < max(rt, 8) + TOP_REACH        # in the bar, or just under it
        side = prev.get("side") if prev and prev["mon"]["name"] == m["name"] else None

        def z(f, how="edge", sd=None):
            return {"mon": m, "frac": f, "label": frac_label(f), "how": how, "side": sd}
        if top:
            if x < W * .12:
                return z((0, 0, .5, .5), sd="t"), near_strip, None
            if x > W * .88:
                return z((.5, 0, .5, .5), sd="t"), near_strip, None
            return z((0, 0, 1, 1), sd="t"), near_strip, None
        if near_strip and y >= sy - 4 and sx - 10 <= x <= sx + sw + 10 and y <= sy + sh + 28:
            # over the strip or just under it: the tile under the pointer, the cell nearest it
            i = min(len(LAYOUTS) - 1, max(0, int((x - sx - TPAD + TG / 2) // (TW + TG))))
            tx, ty = sx + TPAD + i * (TW + TG), sy + TPAD
            lx, ly = min(max(x - tx, 0), TW - 1), min(max(y - ty, 0), TH - 1)

            def gap(f):
                fx0, fy0, fx1, fy1 = f[0] * TW, f[1] * TH, (f[0] + f[2]) * TW, (f[1] + f[3]) * TH
                return max(fx0 - lx, 0, lx - fx1) ** 2 + max(fy0 - ly, 0, ly - fy1) ** 2
            j = min(range(len(LAYOUTS[i])), key=lambda j: gap(LAYOUTS[i][j]))
            return z(LAYOUTS[i][j], "strip"), True, (i, j)
        if near_strip and y >= sy - 4 and y <= sy + sh + 28:
            return None, True, None
        dl, dr, db = x, W - 1 - x, H - 1 - y
        left = dl <= (HOLD if side == "l" else EDGE)
        right = dr <= (HOLD if side == "r" else EDGE)
        if left or right:
            left = left and (not right or dl <= dr)
            if y < rt + (H - rt) * .2:
                f = (0 if left else .5, 0, .5, .5)
            elif y > H * .8:
                f = (0 if left else .5, .5, .5, .5)
            else:
                f = (0 if left else .5, 0, .5, 1)
            return z(f, sd="l" if left else "r"), near_strip, None
        if db <= (HOLD if side == "b" else EDGE):
            if x < W * .12:
                return z((0, .5, .5, .5), sd="b"), False, None
            if x > W * .88:
                return z((.5, .5, .5, .5), sd="b"), False, None
        return None, near_strip, None

    def track(self, w: dict, c: tuple) -> None:
        d = self.drag
        m = self.monitor_at(c)
        if m is None:
            return
        if self.mon is None or m["name"] != self.mon["name"]:
            self.mon = m
            if LayerShell:
                gm = next((g for g in Gdk.Display.get_default().get_monitors() if g.get_connector() == m["name"]), None)
                if gm:
                    LayerShell.set_monitor(self.win, gm)
        zone, strip, hover = self.hit(m, c, d.zone)
        hint = None
        if zone is None and hover is None:
            zone, hint = self.split_at(m, c)
            if zone:
                strip = False
        d.hinting = hint is not None
        if hint is None:
            d.prove = False
        if not (zone and zone["how"] == "split"):
            self.preselect(None)
        d.zone = zone
        if zone and zone["how"] == "split":
            self.preselect(zone["dir"] if d.tiled else None)
        elif zone:
            zone["rect"] = self.cell(m, zone["frac"])
            zone["ws"] = (m.get("activeWorkspace") or {}).get("id", d.ws)
            plan = split_plan(zone["frac"], self.geo)
            tiled_n = self.tiled_count(zone["ws"]) if plan else 0
            if zone["frac"] == (0, 0, 1, 1):
                zone["sub"] = ""                       # FILL says it
            elif plan and tiled_n >= 1:
                zone["sub"] = "SPLIT"
            else:
                zone["sub"] = "FLOAT"
        self.view.update(m, zone, strip, hover, self.frame_of(w), hint)

    def split_at(self, m: dict, c: tuple) -> tuple[dict | None, dict | None]:
        """What the window under the pointer shows (see the docstring): (zone, None) when a drop
        here splits it, (None, hint) while a floating window's hold runs, else (None, None)."""
        d = self.drag
        now = time.monotonic()
        if not self.geo.dwindle:
            return None, None                              # another layout: no splits of ours to offer
        if now - d.tiles_at > .15:
            ws = (m.get("activeWorkspace") or {}).get("id", d.ws)
            d.tiles = [k for k in hj("clients") or [] if k["workspace"]["id"] == ws and not k["floating"]
                       and k["address"] != d.addr and k.get("mapped", True) and not k.get("hidden")
                       and not k.get("fullscreen")]
            d.tiles_at = now
        x, y = c
        d.trail = [q for q in d.trail if now - q[0] < .15] + [(now, x, y)]
        # travelling (over 800 px/s): passing over windows, not choosing one. Nothing shows, a drop
        # now is no split of ours, and a floating window's hold starts again when it comes to rest
        fast = math.hypot(x - d.trail[0][1], y - d.trail[0][2]) > 120
        if fast:
            d.armed, d.over_since, d.dwell_at = False, now, c
        t = None
        for k in d.tiles:
            fx, fy, fw, fh = self.frame_of(k)
            if fx <= x < fx + fw and fy <= y < fy + fh:
                t, fr = k, (fx, fy, fw, fh)
                break
        if t is None:
            if d.over is not None:
                d.over, d.left_at = None, now
            return None, None
        if t["address"] != d.over:
            # straight on from another target (or back within .8 s) while armed: still armed
            keep = d.armed and (d.over is not None or now - d.left_at < .8)
            d.over = t["address"]
            if not keep:
                d.armed, d.over_since, d.dwell_at = False, now, c
        if fast:
            return None, None
        fx, fy, fw, fh = fr
        # the side by the target's diagonals: the half the pointer is nearest
        dx, dy = (x - (fx + fw / 2)) / fw, (y - (fy + fh / 2)) / fh
        side = ("r" if dx > 0 else "l") if abs(dx) >= abs(dy) else ("d" if dy > 0 else "u")
        g = self.gi
        half = {"l": (fx, fy, fw / 2 - g, fh), "r": (fx + fw / 2 + g, fy, fw / 2 - g, fh),
                "u": (fx, fy, fw, fh / 2 - g), "d": (fx, fy + fh / 2 + g, fw, fh / 2 - g)}[side]
        half = tuple(round(v) for v in half)
        if not d.armed and not d.tiled:
            if math.hypot(x - d.dwell_at[0], y - d.dwell_at[1]) > 24:
                d.over_since, d.dwell_at = now, c          # still moving across it: not a hold
            held = now - d.over_since
            if held < DWELL or (not d.held and d.proved < d.over_since + DWELL):
                # the rail starts once the pointer has rested HINT_REST: a hand still moving (it
                # leaves a 24 px circle sooner than that) would make it flicker, a redraw each time.
                # A title-bar drag says nothing when its button comes up, and no nudge shakes the
                # window while the hold runs: at its end one nudge proves the button still down
                # before the preview arms (step), so a window let go during the hold never splits
                d.prove = held >= DWELL and not d.held
                shown = max(0.0, min(1.0, (held - HINT_REST) / (DWELL - HINT_REST)))
                return None, {"frame": fr, "rect": half, "side": side, "prog": shown}
        # a tiled window needs no hold: Hyprland puts it back into the layout right here whatever
        # we show, so the preview (and the side we preselect with it) is simply the truth
        d.armed = True
        name = (t.get("class") or "window").split(".")[-1].replace("-", " ").upper()[:18]
        # the half of the target it takes, worded as the edge zones are ("LEFT ½"), its name on the chip
        return {"mon": m, "frac": None, "label": f"{SIDES[side]} ½", "how": "split", "side": None, "dir": side,
                "target": t["address"], "rect": half, "frame": fr,
                "sub": f"SPLIT · {name}"}, None

    def preselect(self, side: str | None) -> None:
        """Tell Hyprland's layout the side the dragged (tiled) window will take when let go, or
        take it back (any other letter resets it)."""
        d = self.drag
        if d is None or side == d.presel:
            return
        d.presel = side
        try:
            hypr(f"dispatch layoutmsg preselect {side or 'x'}")
        except OSError:
            pass

    def frame_of(self, w: dict) -> list[float]:
        b, bar = self.border, (self.bar if has_bar(w) else 0)
        return [w["at"][0] - b, w["at"][1] - b - bar, w["size"][0] + 2 * b, w["size"][1] + 2 * b + bar]

    def tiled_count(self, ws: int) -> int:
        if not hasattr(self, "_tc") or self._tc[0] != ws or time.monotonic() - self._tc[2] > 1:
            n = sum(1 for k in hj("clients") or [] if k["workspace"]["id"] == ws and not k["floating"]
                    and k.get("mapped", True) and not k.get("hidden") and k["address"] != self.drag.addr)
            self._tc = (ws, n, time.monotonic())
        return self._tc[1]

    # release --------------------------------------------------------------------
    def release(self, w: dict, c: tuple, exact: bool = False) -> None:
        d = self.drag
        if exact:
            try:
                self.track(w, c)                # the zone where the button came up
            except Exception as e:  # noqa: BLE001 - the zone last shown will do
                log("release: track", repr(e))
        zone = d.zone
        log("release; zone", zone and zone["label"], "snapped" if d.snapped else "")
        # a tiled window is back in the layout by now (Hyprland took the preselect, if any); one
        # left unused must not steer the next window that opens
        self.preselect(None)
        self.finish()
        self.cooldown = time.monotonic() + 0.5
        if zone:
            # a tiled window is in the layout already, moving to wherever Hyprland put it: at once
            GLib.timeout_add(0 if d.tiled else 10, lambda: (self.apply(d, zone), False)[1])
        elif d.snapped and not d.tiled:
            GLib.timeout_add(30, lambda: (self.unsnap(d, c), False)[1])

    def snap_on(self, tries: int = 3) -> bool:
        """Hyprland's edge snapping back on after a drag (retried: left off, it stays off)."""
        try:
            hypr("keyword general:snap:enabled 1")
            SNAP_FILE.unlink(missing_ok=True)
        except OSError:
            if tries > 1:
                GLib.timeout_add(300, self.snap_on, tries - 1)
        return False

    def finish(self) -> None:
        d = self.drag
        if d is not None and d.presel:
            self.preselect(None)
        self.btn_up = max(self.btn_up, self.btn_down)       # this drag's press, if any, is used up
        if d is not None and not d.tiled:
            GLib.timeout_add(250, lambda a=d.addr: (self.rescue(a), False)[1])
        if self.mode == "drag" and self.snap_was:
            self.snap_on()
        self.mode = "idle"
        self.drag = None
        self.prev = None
        self.view.end()
        self.edges_due.set()
        # the mark stays fresh a moment past the drop, not gone: away from the bar the bar's hover
        # looks only every 150 ms, and a flick into the bar can start and end between two looks.
        # Seen, the drag's end keeps the panel under a pointer left on the bar shut until it leaves
        try:
            t = time.time() - (MARK_FRESH - MARK_TAIL)
            os.utime(DRAG_MARK, (t, t))
        except OSError:
            pass

    def apply(self, d: Drag, zone: dict) -> None:
        k = next((k for k in hj("clients") or [] if k["address"] == d.addr), None)
        m = zone["mon"]
        if not k:
            return
        self._tc = (None, 0, 0)
        if zone["how"] == "split":
            return self.split_drop(d, k, zone)
        if zone["sub"] == "FLOAT":
            if d.addr not in self.mem:
                self.mem[d.addr] = {"orig": tuple(k["size"])}
            self.mem[d.addr]["rect"] = place.content(zone["rect"], {**k, "floating": True}, self.geo)
        place.put(k, zone["frac"], m, self.geo)

    def split_drop(self, d: Drag, k: dict, zone: dict) -> None:
        """The dragged window into the target's place, on the side shown. A tiled one is there
        already if Hyprland took our preselect; anything else is put in: target focused, side
        preselected, window tiled."""
        side, tgt = zone["dir"], zone["target"]
        t = next((c for c in hj("clients") or [] if c["address"] == tgt), None)
        if t is None or t["floating"]:
            return
        if not k["floating"] and self.beside(k, t, side):
            place.focus(d.addr)
            return
        if not k["floating"]:
            hypr(f"dispatch setfloating address:{d.addr}")     # landed elsewhere: out, and in again
        place.focus(tgt)
        batch(f"dispatch layoutmsg preselect {side}", f"dispatch settiled address:{d.addr}")
        place.focus(d.addr)
        self.mem.pop(d.addr, None)

    @staticmethod
    def beside(k: dict, t: dict, side: str) -> bool:
        """k sits on that side of t, sharing its span (as a split of t's old place leaves them)."""
        (kx, ky), (kw, kh) = k["at"], k["size"]
        (tx, ty), (tw, th) = t["at"], t["size"]
        if side in ("l", "r"):
            return abs(ky - ty) <= 12 and abs(kh - th) <= 12 and (kx < tx if side == "l" else kx > tx)
        return abs(kx - tx) <= 12 and abs(kw - tw) <= 12 and (ky < ty if side == "u" else ky > ty)

    def unsnap(self, d: Drag, c: tuple) -> None:
        m = self.mem.pop(d.addr, None)
        k = next((k for k in hj("clients") or [] if k["address"] == d.addr), None)
        if not m or not k or not k["floating"]:
            return
        ow, oh = m["orig"]
        (x, y), (w, _h) = k["at"], k["size"]
        rel = min(max((c[0] - x) / max(w, 1), 0.0), 1.0)
        nx = round(c[0] - rel * ow)
        a = f"address:{d.addr}"
        batch(f"dispatch resizewindowpixel exact {ow} {oh},{a}", f"dispatch movewindowpixel exact {nx} {y},{a}")

    # new windows ---------------------------------------------------------------
    def events(self) -> None:
        """Hyprland's event socket (on its own thread): the left button (binds.conf), windows
        opening and closing, workspace switches."""
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
        path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / ".socket2.sock"
        while True:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as so:
                    so.connect(str(path))
                    buf = b""
                    while chunk := so.recv(8192):
                        buf += chunk
                        *lines, buf = buf.split(b"\n")
                        for ln in lines:
                            if ln.startswith(b"custom>>digitalis:"):
                                if ln.endswith(b":snap"):
                                    self.snap_at = time.monotonic()
                                elif ln.endswith(b":press"):
                                    self.btn_down = time.monotonic()
                                    self.grip_up.clear()
                                    self.presses += 1
                                    threading.Thread(target=self.grip, daemon=True).start()
                                    threading.Thread(target=self.edge, args=(self.presses, self.btn_down), daemon=True).start()
                                elif ln.endswith(b":release"):
                                    self.btn_up = time.monotonic()
                                    self.grip_up.set()
                                elif ln.endswith(b":modpress"):
                                    self.modpress = time.monotonic()
                            elif ln.startswith(b"openwindow>>"):
                                addr = "0x" + ln[12:].split(b",", 1)[0].decode(errors="replace")
                                GLib.idle_add(lambda a=addr: (self.on_open(a), False)[1])
                            elif ln.startswith(b"closewindow>>"):
                                addr = "0x" + ln[13:].decode(errors="replace").strip()
                                GLib.idle_add(lambda a=addr: (self.forget(a), False)[1])
                            elif ln.startswith(b"workspacev2>>"):
                                GLib.timeout_add(60, lambda: (self.on_workspace(), False)[1])
                            if ln.startswith(MOVES) and not ln.endswith(b">>" + edges.NS.encode()) \
                                    and not (ln.startswith(b"activewindowv2>>") and not self.floats_overlap):
                                # (focus changes what is on top only where floating windows overlap)
                                self.edges_due.set()
            except OSError:
                pass
            time.sleep(2)

    def grip(self) -> None:
        """The left button went down (on the event thread's behalf, in a thread of its own): if that
        was on the handle of a window in GRIPS, a drag from there moves the window. Such a window
        has no title bar of ours to drag, and a picture-in-picture video dragged by itself stays
        where it is (as an X11 app's own move request does: Hyprland 0.53 says it supports
        _NET_WM_MOVERESIZE and then ignores it). So the move is started here, the way the
        title-bar plugin starts its own, once the pointer has gone GRIP_TRAVEL px with the button
        still down (a click stays a click), and ended when the button comes up. From there it is
        a drag like any other: the zones show, a drop snaps."""
        try:
            p, w = self.look()
            if not p or not w or w.get("fullscreen"):
                return
            cls, title = w.get("class") or "", w.get("title") or ""
            reach = next((h for c, t, h in GRIPS if c.search(cls) and t.search(title)), None)
            if reach is None:
                return
            (x, y), (ww, wh) = w["at"], w["size"]
            if not (x <= p[0] < x + ww and y <= p[1] < y + (reach or wh)):
                return
            end = time.monotonic() + 30
            while not self.grip_up.wait(0.008):
                if time.monotonic() > end:
                    return
                c = self.cursor()
                if math.hypot(c[0] - p[0], c[1] - p[1]) >= GRIP_TRAVEL:
                    break
            else:
                return                                          # let go before it went anywhere: a click
            log("grip: drag", w["address"], w.get("class"))
            hypr("dispatch mouse 1movewindow")
            self.grip_up.wait(300)
            hypr("dispatch mouse 0movewindow")
        except Exception as e:  # noqa: BLE001 - a look that failed is a press that drags nothing
            print("zones: grip:", repr(e), file=sys.stderr, flush=True)

    def edge(self, n: int, t: float) -> None:
        """The left button went down (press n, at t; a thread of its own, like grip): on an edge
        of a window, or in the gap between tiled ones?

        An edge drag moves that edge only, a corner drag the two that meet there. Hyprland's
        border resize (general:resize_on_border) knows corners alone: a press anywhere on a
        border takes the corner of the quarter it is in, so dragging the side of a floating
        window changed its height too, and the line between two tiled windows took the split
        across it along. So the edges follow the pointer from here (tiles.drag_line,
        tiles.drag_float), to where the pointer is each time. The press lands on our own
        surface over the edge (edges.py), from which Hyprland starts no resize; should that
        surface be away (a menu over the gap had it taken down), the band inside the window
        is the app's again and Hyprland's resize is ended as it begins.

        A double-click on the gap between tiled windows evens them out (tiles.equalize), as a
        double-click on a splitter does in Terminator: the second press of two on such a gap,
        DOUBLE_MS and DOUBLE_PX apart at most."""
        try:
            p, clients, mons, layers = tiles.look()
            # a press with Super held is Hyprland's Super+drag (move), never an edge of ours: told
            # by a bind of its own, when binds.conf has it (the press bind takes any modifier)
            if p is None or self.mode == "drag" or abs(self.modpress - t) < 0.1:
                return
            g = tiles.geo()
            # the band inside a window is an edge only while our surface is over it to take the
            # press: without it the press is the app's too
            h = tiles.hit(p, clients, mons, layers, g, inset=self.edges.live())
            was, self.gap_press = self.gap_press, None
            if not h or not h["sides"]:
                return

            def held() -> bool:
                return self.presses == n and not self.grip_up.is_set()
            # (the strips are worked out again only after a drag: a plain click moves nothing, and
            # one that raised or focused a window is told of by Hyprland's own events)
            if h["kind"] == "float":
                log("edge: floating", h["w"]["address"], h["sides"])
                tiles.drag_float(p, h, held)
                self.cooldown = time.monotonic() + 0.3
                self.edges_due.set()
                return
            if was and t - was[0] <= self.double[0] and was[2] == h["ws"] \
                    and math.hypot(p[0] - was[1][0], p[1] - was[1][1]) <= self.double[1]:
                hypr("dispatch mouse 0resizewindow")        # the resize this press began: nothing to drag
                log("gap double-click:", tiles.equalize(p))
                self.edges_due.set()
                return
            self.gap_press = (t, p, h["ws"])
            log("edge:", h["sides"], [("xy"[ln["axis"]], ln["at"]) for ln in h["lines"]])
            tiles.drag_line(p, h, g, held, log)
            self.edges_due.set()
        except Exception as e:  # noqa: BLE001 - a press that resizes nothing of ours
            print("zones: edge:", repr(e), file=sys.stderr, flush=True)
            self.edges_due.set()

    def forget(self, addr: str) -> None:
        """A window closed: its address will be reused, and must not inherit its snap memory."""
        self.mem.pop(addr, None)
        self.pending.pop(addr, None)

    def on_workspace(self) -> None:
        """A workspace came into view: windows that opened there out of sight get the same care."""
        if not self.pending:
            return
        shown = {(m.get("activeWorkspace") or {}).get("id") for m in hj("monitors") or []}
        for addr, ws in list(self.pending.items()):
            if ws in shown:
                del self.pending[addr]
                self.on_open(addr, late=True)

    def on_open(self, addr: str, tries: int = 3, late: bool = False) -> None:
        """A tiled window opens under any floating window: get it in front (see the docstring).
        Straight away (the sooner, the less it shows full size under the floating one), again a
        little later if Hyprland hasn't focused it yet; one that opened out of sight is seen to
        when its workspace is shown (late: it needn't have focus, and doesn't take it)."""
        try:
            if self.mode != "idle":
                # mid-drag: see to it once the drag is over
                GLib.timeout_add(400, lambda: (self.on_open(addr, tries, late), False)[1])
                return
            cl = hj("clients") or []
            new = next((k for k in cl if k["address"] == addr), None)
            if not new or new["floating"] or new.get("fullscreen") or new["workspace"]["id"] < 0 \
                    or new.get("pinned") or not new.get("mapped", True):
                return
            ws = new["workspace"]["id"]
            floats = [k for k in cl if k["workspace"]["id"] == ws and k["floating"] and k["address"] != addr
                      and not k.get("pinned") and k.get("mapped", True) and not k.get("hidden")
                      and not k.get("fullscreen")]
            if not floats:
                return
            mon = next((m for m in hj("monitors") or [] if m["id"] == new["monitor"]), None)
            if not mon or (mon.get("activeWorkspace") or {}).get("id") != ws:
                self.pending[addr] = ws                         # out of sight: when it is shown
                return
            was = (hj("activewindow") or {}).get("address")
            if not late and was != addr:
                # not focused (yet): rearranging takes focus, and taking it for a window that didn't
                # get it would pull the screen to it
                if tries > 1:
                    GLib.timeout_add(40, lambda: (self.on_open(addr, tries - 1), False)[1])
                return
            place.logical(mon)
            g = Geo()
            joined = False
            for k in floats:
                f = place.half_of(k, mon, g) if g.dwindle else None
                if f:
                    log("new window", addr, ": joins", k["address"], "to the layout,", frac_label(f))
                    hypr(f"dispatch settiled address:{k['address']}")
                    place.retile(k["address"], *split_plan(f))
                    self.mem.pop(k["address"], None)
                    joined = True
            if joined:
                place.focus(was if late and was else addr)
            cl = hj("clients") or []
            new = next((k for k in cl if k["address"] == addr), None)
            if not new or new["floating"]:
                return
            (nx, ny), (nw, nh) = new["at"], new["size"]

            def covered(k) -> float:
                (kx, ky), (kw, kh) = k["at"], k["size"]
                ox = max(0, min(nx + nw, kx + kw) - max(nx, kx))
                oy = max(0, min(ny + nh, ky + kh) - max(ny, ky))
                return ox * oy / max(1, nw * nh)
            still = [k for k in cl if k["workspace"]["id"] == ws and k["floating"] and k["address"] != addr
                     and not k.get("pinned") and k.get("mapped", True) and not k.get("hidden")]
            if any(covered(k) > .4 for k in still):
                ax, ay, aw, ah = place.area(mon, g)
                w, h = round(aw * .62), round(ah * .7)
                x, y, w, h = place.content((round(ax + (aw - w) / 2), round(ay + (ah - h) / 2), w, h),
                                           {**new, "floating": True}, g)
                # one already floats there (an earlier new window): cascade, a title bar's height on
                for _ in range(8):
                    if not any(abs(k["at"][0] - x) <= 8 and abs(k["at"][1] - y) <= 8 for k in still):
                        break
                    x, y = x + 32, y + 32
                log("new window", addr, ": floats in front at", x, y)
                place.float_to(addr, (x, y, w, h))
                if not late:
                    place.focus(addr)
                hypr(f"dispatch alterzorder top,address:{addr}")
        except Exception as e:  # noqa: BLE001 - a window rule gone odd must not stop the overlay
            print("zones: open:", repr(e), file=sys.stderr, flush=True)

    def quit(self) -> None:  # noqa: D401
        if self.mode == "drag" and self.snap_was:
            self.snap_on(1)
        for f in (RUN / "zones.pid", DRAG_MARK):
            try:
                f.unlink()
            except OSError:
                pass
        super().quit()


class View(Gtk.Widget):
    """The overlay: the zone preview (glides between zones), the split hint, the layout strip. The
    screen's edges show nothing until a zone is taken: the preview itself says where a drop lands."""

    def __init__(self, app: Zones):
        super().__init__()
        self.app = app
        self.m: dict | None = None
        self.zone: dict | None = None
        self.strip_open = False
        self.hover: tuple | None = None
        self.r: list[float] | None = None          # preview rect, animated (monitor-local)
        self.a = 0.0                               # preview opacity
        self.sa = 0.0                              # strip open amount
        self.ha = 0.0                              # the split hint's and the LAYOUTS tab's opacity
        self.on = False
        self.last = 0.0
        self.key = None                            # what update() last showed: a change redraws
        self.hint: dict | None = None              # a split a hold would arm: target frame, half, progress
        self.fading: dict | None = None            # the zone that showed, drawn while it fades out
        self.layouts: dict[tuple, tuple] = {}      # (text, font, spacing) -> (layout, w, h)
        # the tick runs from a drag's start until its overlay has faded (begin adds it, on_tick ends
        # it): left on, GTK's frame clock calls it 60 times a second with the window unmapped
        self.tick_id = 0
        self.sc = 1.0                              # device pixels to a logical one (do_snapshot)

    def begin(self) -> None:
        self.on = True
        self.fading = None
        self.r = None
        self.a = self.sa = self.ha = 0.0
        self.last = 0.0
        self.key = None
        if not self.tick_id:
            self.tick_id = self.add_tick_callback(self.on_tick)
        self.queue_draw()

    def end(self) -> None:
        """The drag is over: everything fades (the window is hidden once it has, in on_tick)."""
        self.on = False
        self.fading = self.zone
        self.zone = None
        self.hint = None
        self.queue_draw()

    def update(self, m: dict, zone: dict | None, strip: bool, hover: tuple | None, frame: list[float],
               hint: dict | None = None) -> None:
        if self.m is None or self.m["name"] != m["name"]:
            self.r = None
        was_hint = self.hint
        self.m, self.zone, self.strip_open, self.hover = m, zone, strip, hover
        self.hint = hint
        if zone and (self.r is None or self.a < .05):
            if was_hint and zone["how"] == "split":
                # the hint held long enough: the preview comes up where the hint was
                x, y, w, h = zone["rect"]
                self.r = [x - m["x"], y - m["y"], w, h]
            else:
                # a zone that appears grows out of the window's own frame
                self.r = [frame[0] - m["x"], frame[1] - m["y"], frame[2], frame[3]]
        # the hold's rail moves in HINT_STEPS steps: a redraw per step, not per look
        key = (m["name"], zone and (zone["label"], tuple(zone["rect"]), zone.get("sub")), strip, hover,
               hint and (hint["rect"], int(hint["prog"] * HINT_STEPS)))
        if key != self.key:
            self.key = key
            self.queue_draw()

    def on_tick(self, _w, clock) -> bool:
        if not self.get_mapped():
            if self.on:
                return True                            # shown a moment ago: the map is on its way
            self.app.win.set_visible(False)            # the drag ended before it came up
            self.tick_id = 0
            return False
        t = clock.get_frame_time() / 1e6
        dt = min(0.05, t - self.last) if self.last else 1 / 60
        self.last = t
        ease = lambda tau: 1 - math.exp(-dt / tau)  # noqa: E731

        def toward(v: float, tgt: float, tau: float, eps: float = 2e-3) -> float:
            # eased, and exactly on the target once within eps (an ease alone stops a hair short:
            # edges left on fractional pixels look soft)
            v += (tgt - v) * ease(tau)
            return tgt if abs(tgt - v) < eps else v
        was = (self.ha, self.a, self.sa, self.r)
        self.ha = toward(self.ha, 1.0 if self.on else 0.0, 0.08)
        self.a = toward(self.a, 1.0 if self.zone else 0.0, 0.06)
        self.sa = toward(self.sa, 1.0 if self.strip_open and self.on else 0.0, 0.07)
        if self.zone and self.m:
            x, y, w, h = self.zone["rect"]
            tgt = [x - self.m["x"], y - self.m["y"], w, h]
            if self.r is None:
                self.r = tgt
            self.r = [toward(a, b, 0.055, 0.25) for a, b in zip(self.r, tgt, strict=True)]
        # redraw only while something moves (a settled overlay was redrawn at 240 Hz)
        if (self.ha, self.a, self.sa, self.r) != was:
            self.queue_draw()
        if not self.on and self.ha == 0.0 and self.a == 0.0 and self.sa == 0.0:
            self.fading = None
            self.app.win.set_visible(False)                     # faded out: off the screen
            self.tick_id = 0
            return False
        return True

    # drawing ------------------------------------------------------------------
    def layout(self, txt: str, font: str, spacing: float = 0, maxw: float = 0) -> tuple:
        """(layout, width, height), made once per text and font, not every frame; cut with an
        ellipsis past maxw. Fonts are "Family, Style Size": without the comma Pango reads the
        last words of "Barlow Semi Condensed" as a stretch, finds no such family and falls back."""
        key = (txt, font, spacing, round(maxw))
        if key not in self.layouts:
            lay = self.create_pango_layout(txt)
            lay.set_font_description(Pango.FontDescription.from_string(font))
            if maxw > 0:
                lay.set_width(int(maxw * Pango.SCALE))
                lay.set_ellipsize(Pango.EllipsizeMode.END)
            if spacing:
                al = Pango.AttrList()
                al.insert(Pango.attr_letter_spacing_new(int(spacing * Pango.SCALE)))
                lay.set_attributes(al)
            ext = lay.get_pixel_extents()[1]
            if len(self.layouts) > 64:
                self.layouts.clear()
            self.layouts[key] = (lay, ext.width, ext.height)
        return self.layouts[key]

    def text(self, s: Gtk.Snapshot, txt: str, font: str, color: Gdk.RGBA, x: float, y: float,
             spacing: float = 0, center: bool = True, maxw: float = 0) -> tuple[float, float]:
        lay, w, h = self.layout(txt, font, spacing, maxw)
        s.save()
        s.translate(Graphene.Point().init(x - (w / 2 if center else 0), y - h / 2))
        s.append_layout(lay, color)
        s.restore()
        return w, h

    def snap(self, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        """A rect on whole device pixels (at 1.25 a logical pixel is 1.25 of them: a rect left
        where it falls has soft, uneven edges)."""
        sc = self.sc
        x0, y0 = round(x * sc) / sc, round(y * sc) / sc
        return x0, y0, round((x + w) * sc) / sc - x0, round((y + h) * sc) / sc - y0

    def frame(self, s: Gtk.Snapshot, x: float, y: float, w: float, h: float, t: float, c: Gdk.RGBA) -> None:
        """An outline t px wide (whole device pixels, at least one), inside the rect."""
        x, y, w, h = self.snap(x, y, w, h)
        t = max(1, round(t * self.sc)) / self.sc
        s.append_color(c, rect(x, y, w, t))
        s.append_color(c, rect(x, y + h - t, w, t))
        s.append_color(c, rect(x, y + t, t, h - 2 * t))
        s.append_color(c, rect(x + w - t, y + t, t, h - 2 * t))

    def fill(self, s: Gtk.Snapshot, c: Gdk.RGBA, x: float, y: float, w: float, h: float) -> None:
        s.append_color(c, rect(*self.snap(x, y, w, h)))

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        if not self.m:
            return
        surf = self.get_native().get_surface() if self.get_native() else None
        self.sc = (surf.get_scale() if surf is not None and hasattr(surf, "get_scale") else self.get_scale_factor()) or 1.0
        p = self.app.pal
        acc, fill, face = p["primary"], p["primary_fill"], p["font"]
        W = self.get_width()
        rt = self.m.get("reserved", [0, 0, 0, 0])[1]

        # a split on offer (a floating window over a tiled one, not yet held): the target outlined,
        # the half nearest the pointer tinted, both fainter than the preview a hold turns them into;
        # the chip says what to do and its rail how long is left
        if self.hint and self.ha > .01:
            a = self.ha
            fx, fy, fw, fh = self.hint["frame"]
            self.frame(s, fx - self.m["x"], fy - self.m["y"], fw, fh, 2, rgba(acc, .3 * a))
            x, y, w, h = self.hint["rect"]
            x, y = x - self.m["x"], y - self.m["y"]
            self.fill(s, rgba(acc, .08 * a), x, y, w, h)
            self.frame(s, x, y, w, h, 1, rgba(acc, .45 * a))
            font = f"{face}, SemiBold 10.5"
            _l, tw0, th0 = self.layout("HOLD TO SPLIT", font, 2.5, w - 48)
            cw, ch = tw0 + 20, th0 + 10
            cx, cy = round(x + w / 2 - cw / 2), round(y + h / 2 - ch / 2)
            self.fill(s, rgba(p["bg_alt"], .94 * a), cx, cy, cw, ch)
            self.frame(s, cx, cy, cw, ch, 1, rgba(p["border_strong"], a))
            self.text(s, "HOLD TO SPLIT", font, rgba(p["fg"], a), cx + cw / 2, cy + ch / 2 - 1,
                      spacing=2.5, maxw=w - 48)
            step = int(self.hint["prog"] * HINT_STEPS) / HINT_STEPS
            self.fill(s, rgba(fill, a), cx, cy + ch - 2, cw * step, 2)
        # the window a split preview splits: outlined
        if self.zone and self.zone.get("frame") and self.a > .01:
            fx, fy, fw, fh = self.zone["frame"]
            self.frame(s, fx - self.m["x"], fy - self.m["y"], fw, fh, 2, rgba(acc, .55 * self.a))

        # zone preview
        if self.r and self.a > .01:
            x, y, w, h = self.r
            a = self.a
            self.fill(s, rgba(acc, .12 * a), x, y, w, h)
            self.frame(s, x, y, w, h, 1, rgba(acc, .75 * a))
            L, t = min(26, w / 4, h / 4), 3
            br = rgba(fill, a)
            for cx, cy, sx, sy in ((x, y, 1, 1), (x + w, y, -1, 1), (x, y + h, 1, -1), (x + w, y + h, -1, -1)):
                self.fill(s, br, cx if sx > 0 else cx - L, cy if sy > 0 else cy - t, L, t)
                self.fill(s, br, cx if sx > 0 else cx - t, cy if sy > 0 else cy - L, t, L)
            z = self.zone or self.fading
            if z:
                lab, sub = z["label"], z.get("sub", "")
                mx, my = x + w / 2, y + h / 2
                tw = self.layout(lab, f"{face}, SemiBold 15")[1] + len(lab) * 2.5
                th = 30
                sl = th * math.tan(math.radians(20))          # the 20° cut of every tab
                pb = Gsk.PathBuilder.new()
                x0 = mx - tw / 2 - 16
                pb.move_to(x0, my - th / 2)
                pb.line_to(x0 + tw + 32 + sl, my - th / 2)
                pb.line_to(x0 + tw + 32, my + th / 2)
                pb.line_to(x0, my + th / 2)
                pb.close()
                s.append_fill(pb.to_path(), Gsk.FillRule.WINDING, rgba(fill, a))
                self.text(s, lab, f"{face}, SemiBold 15", rgba(p["on_primary"], a),
                          mx + sl / 2, my, spacing=2.5)
                if sub:
                    # what the drop does (SPLIT, FLOAT): on its own chip, readable over any window
                    font = f"{face}, SemiBold 10.5"
                    _l, sw0, sh0 = self.layout(sub, font, 2.5, w - 48)
                    cw, ch = sw0 + 20, sh0 + 8
                    cx, cy = mx + sl / 2 - cw / 2, my + th / 2 + 6
                    self.fill(s, rgba(p["bg_alt"], .94 * a), cx, cy, cw, ch)
                    self.frame(s, cx, cy, cw, ch, 1, rgba(p["border_strong"], a))
                    self.text(s, sub, font, rgba(p["fg"], a), mx + sl / 2, cy + ch / 2,
                              spacing=2.5, maxw=w - 48)

        # layout strip
        sx, sy, sw, sh = self.app.strip_geom(self.m) if self.app.mons else (0, 0, 0, 0)
        if self.sa > .01:
            a = self.sa
            yo = sy - 8 * (1 - a)
            self.fill(s, rgba(p["bg_alt"], .95 * a), sx, yo, sw, sh)
            self.frame(s, sx, yo, sw, sh, 1, rgba(p["border_strong"], a))
            self.fill(s, rgba(fill, a), sx, yo, sw, 2)
            for i, cells in enumerate(LAYOUTS):
                tx, ty = sx + TPAD + i * (TW + TG), yo + TPAD
                hot_tile = self.hover and self.hover[0] == i
                # every tile is the whole screen, its cells the layout's: the screen in the mode's
                # darkest tone, so a cell that doesn't fill it (the centred column) reads as a part
                # of a screen, not as a narrower tile
                self.fill(s, rgba(p["bg"], a), tx, ty, TW, TH)
                for j, (fx, fy, fw, fh) in enumerate(cells):
                    cx, cy, cw, ch = tx + fx * TW + 1.5, ty + fy * TH + 1.5, fw * TW - 3, fh * TH - 3
                    hot = hot_tile and self.hover[1] == j
                    self.fill(s, rgba(fill if hot else p["overlay"], a * (1 if hot else .95)), cx, cy, cw, ch)
                    self.frame(s, cx, cy, cw, ch, 1, rgba(acc if hot_tile else p["border"],
                                                          a * (.9 if hot_tile else 1)))
        if self.ha > .01 and self.sa < .99 and self.app.mons:
            # closed: a small tab under the bar says the strip is there (it gives way as the strip opens)
            a = self.ha * .9 * (1 - self.sa)
            tw2, th2 = 92, 18
            x0, y0 = (W - tw2) / 2, rt + 4
            self.fill(s, rgba(p["bg_alt"], .9 * a), x0, y0, tw2, th2)
            self.fill(s, rgba(acc, .8 * a), x0, y0, tw2, 2)
            self.text(s, "LAYOUTS", f"{face}, SemiBold 9.5", rgba(p["fg_dim"], a),
                      W / 2, y0 + th2 / 2 + 1, spacing=2.5)


if __name__ == "__main__":
    Zones().run([])
