#!/usr/bin/python3
"""digitalis-zones: shows where a dragged window can land, puts it there, and moves edges.

- Drop zones: halves, quarters, fill, a strip of layouts, and the workspaces on the bar (hit).
- Splits: a drop on a tiled window splits it on the nearest side (split_at). A tiled window shows
  that at once, because Hyprland puts it back into the layout anyway. A floating one has to be held
  still for DWELL first: letting go over a tile is how it is put somewhere, and must not split.
- Edges and gaps (edge, tiles.py, edges.py): a drag moves that edge alone, a double-click evens out.
- New windows open in front of floating ones, and a floating one stays on its screen (on_open, tidy).
- Alt+Tab by last use, and fullscreen that comes back (recent.py). A way out of it for a mouse (leave.py).
- Palettes that stay with their main window (kin.py).

`digitalis zones off` takes the zones away. The rest goes on.

What it does is in docs/reference/windows.md. Hyprland reports no drags, so this compares the places
of the focused window and the pointer. docs/decisions/0005-seeing-a-drag.md says how, and what was
tried. During a drag, Hyprland's edge snapping is off and RUN/dragging is fresh.

Signals: SIGUSR2 reads the palette again, SIGTERM quits.
Set DIGITALIS_ZONES_DEBUG=1 to log each step of a drag.
"""
from __future__ import annotations

import math
import os
import re
import signal
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402 - first: gtk4-layer-shell must load before GTK
from common import hypr as ipc  # noqa: E402

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

import cairo  # noqa: E402

from common.apps import app_name  # noqa: E402
from common import resident, runfiles, words  # noqa: E402
from common.tabs import SPECIAL, BarSpace  # noqa: E402
from common.current import STATE, colours  # noqa: E402
from common.settings import read as read_settings  # noqa: E402
from common.still import NextInput  # noqa: E402
import edges  # noqa: E402
import kin  # noqa: E402
import leave  # noqa: E402
import place  # noqa: E402
import recent  # noqa: E402
import switcher  # noqa: E402
import tiles  # noqa: E402
from overlay import LAYOUTS, TG, TH, TPAD, TW, View, frac_label  # noqa: E402
from place import Geo, above, batch, hj, hypr, option, split_plan  # noqa: E402

LayerShell = _env.layer_shell()

HOME = Path.home()
RUN = _env.runtime_dir()
SOCK = RUN / "zones.sock"
DG = str(Path(__file__).resolve().parents[2] / "bin/dg")

EDGE = 28                                               # px from a screen's edge that catch the pointer
HOLD = 64                                               # px to which it then stays caught
# ms between two looks: while idle, in a drag, and once the pointer and the window have been still
# for REST seconds. After a look or two at that rate, it waits for the next input (NextInput).
IDLE_MS, DRAG_MS = 50, 16
HELD_MS = 250                                           # Alt+Tab held this long shows its list
REST_MS, REST = 200, 10.0
DARK_MS = 1000                                          # locked, or every screen is off
# Events after which a window's edge, or a panel over one, may be somewhere else (Zones.strips).
MOVES = (b"openwindow>>", b"closewindow>>", b"movewindowv2>>", b"changefloatingmode>>", b"fullscreen>>", b"workspacev2>>",
         b"activespecialv2>>", b"focusedmonv2>>", b"activewindowv2>>", b"pin>>", b"togglegroup>>", b"moveintogroup>>",
         b"moveoutofgroup>>", b"openlayer>>", b"closelayer>>", b"monitoraddedv2>>", b"monitorremovedv2>>", b"configreloaded>>")
IDLE_SLOW_MS = 250                                      # under a fullscreen window
TAB_PAD = 5                                             # px beside a workspace tab's text that are the tab's
TOP_REACH = 10                                          # px under the bar that still count as the top edge
INTERRUPTED = 0.15                                      # s after a drop in which a key may have caused it
HELD_FRESH = 1.5                                        # s: an older press didn't start this drag
# Seconds that a floating window is held over a tile before a drop splits it. 0.3 s caught
# ordinary pauses.
DWELL = 0.45
HINT_REST = 0.1                                         # s of that before its progress line starts
# The half of its target that a split takes, in the words of frac_label.
SIDES = {"l": "LEFT", "r": "RIGHT", "u": "TOP", "d": "BOTTOM"}
DRAG_MARK = RUN / "dragging"                            # fresh during a drag: the bar opens no panel
# Seconds that such a mark counts. widgets/quick/panels has the same number.
MARK_FRESH = 1.5
MARK_TAIL = 0.35                                        # s that it still counts after a drop
SNAP_FILE = RUN / "zones.snap"                          # there while edge snapping is off for a drag
DEBUG = bool(os.environ.get("DIGITALIS_ZONES_DEBUG"))
# Windows without a title bar are dragged by a part of themselves (Zones.grip). An entry is (class,
# title, how many px from the top), with 0 for the whole window.
GRIPS = (
    (re.compile(r""), place.PIP, 0),                    # the video
    # The wallpaper manager and the Screens window: their own head, 31 px over its rule.
    (re.compile(r"^digitalis\.(wallpaper|screens)$"), re.compile(r""), 32),
)
# Without title bars, also GNOME's apps by the header bar that they draw themselves.
OWN_HEADER = (re.compile(r"^org\.gnome\."), re.compile(r""), 46)
STEAM_TOAST = re.compile(r"^notificationtoasts")       # these have their own place, one after the other
GRIP_TRAVEL = 6                                         # px of travel that make a press a drag
# What makes two presses a double-click, if GTK doesn't tell its own settings.
DOUBLE_MS, DOUBLE_PX = 400, 5


def log(*a) -> None:
    if DEBUG:
        print(f"{time.monotonic():.3f}", *a, file=sys.stderr, flush=True)


def wanted() -> bool:
    """Return whether the zones are on (`digitalis zones`)."""
    return bool(read_settings(STATE, zones=True)["zones"])


def put_away(p: tuple | None, clients: list | None = None, mons: list | None = None, layers: dict | None = None) -> bool:
    """Put an open scratchpad or drop-down away that has no window, after Esc (p is None) or a press at p beside the panels.

    It shows nothing but a dimmed desktop, which takes no click and no key.
    """
    if p is None:
        clients, mons = ipc.answers("clients", "monitors")
        m = next((m for m in mons or [] if m.get("focused")), None)
    else:
        m = next((m for m in mons or [] if m["x"] <= p[0] < m["x"] + place.logical(m)["lw"] and m["y"] <= p[1] < m["y"] + m["lh"]), None)
        if m and any(ly["x"] <= p[0] < ly["x"] + ly["w"] and ly["y"] <= p[1] < ly["y"] + ly["h"] for name, ls in
                     ((layers or {}).get(m["name"], {}).get("levels") or {}).items() if name != "0" for ly in ls
                     if ly.get("namespace") != edges.NS):
            return False
    ws = (m or {}).get("specialWorkspace") or {}
    if not ws.get("id") or any(k["workspace"]["id"] == ws["id"] for k in clients or []):
        return False
    hypr(f"dispatch togglespecialworkspace {ws['name'].removeprefix('special:')}")
    return True


class Drag:
    def __init__(self, w: dict, c: tuple, tiled: bool, before: dict):
        self.addr, self.cls, self.ws = w["address"], w.get("class", ""), w["workspace"]["id"]
        self.tiled = tiled
        self.home = {k: before[k] for k in ("at", "size", "floating", "workspace")}    # where it was taken from
        self.over_with = False                 # given up, or carried off: a drop does nothing any more
        self.w0, self.c0 = tuple(w["at"]), c   # where the window and the pointer were at the start
        self.wb, self.cb = self.w0, c          # the same while it is watched
        self.held = False                      # the binds saw the press, so they see the release too
        self.held_at = 0.0
        self.t0 = time.monotonic()
        self.zone: dict | None = None          # the zone when the window last followed the pointer
        self.last_c = c
        self.last_t = time.monotonic()         # when last_c was read (watch)
        self.dwell_at = c                      # where the pointer came to rest over a tile
        self.trail: list[tuple] = []           # (time, x, y) of the last looks, for the speed
        self.still_since = time.monotonic()
        self.nudges = 0
        self.proved = 0.0                      # when a nudge last showed the button down
        self.prove = False                     # the hold is complete: nudge before arming
        self.hinting = False                   # a hold runs, so don't nudge
        self.snapped = False                   # a floating window that was snapped before
        self.tiles: list[dict] = []            # the other tiled windows, as split targets
        self.tiles_at = 0.0
        self.over: str | None = None           # the tile under the pointer
        self.over_since = 0.0
        self.armed = False                     # a drop splits now, and the preview shows it
        self.left_at = 0.0                     # when the pointer left a target while armed
        self.presel: str | None = None         # the side set in Hyprland (tiled drags)


class Zones(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.mode = "idle"                      # idle | watch | drag
        self.prev: dict | None = None
        self.drag: Drag | None = None
        # Snapped windows, by address: {"orig": (w, h), "rect": (x, y, w, h)}.
        self.mem: dict[str, dict] = {}
        self.cooldown = 0.0
        self.ms = IDLE_MS
        self.mon: dict | None = None
        self.mons: list[dict] = []
        self.snap_was = 1
        self.marked = 0.0
        self.slow = False                       # a fullscreen window is in front (IDLE_SLOW_MS)
        self.still_since = time.monotonic()     # when the pointer or the focused window changed
        self.last_c: tuple | None = None        # the pointer at the last look while idle
        self.input = NextInput()                # what ends a rest
        self.dark = False                       # locked, or every screen is off: no looks
        self.dark_at = 0.0                      # when that was last asked
        self.floats_overlap = True              # if not, a change of focus moves no edge
        self.btn_down = self.btn_up = 0.0       # times of the left button, from the binds
        self.grip_up = threading.Event()        # set while the button is up (grip)
        self.presses = 0                        # how many presses the binds have reported (edge)
        self.modpress = 0.0                     # when one with Super was reported
        # The last press on a gap between tiled windows: (time, place, workspace).
        self.gap_press: tuple | None = None
        self.double = (DOUBLE_MS / 1000, DOUBLE_PX)
        self.snap_at = 0.0                      # when a snap key moved a window, with the pointer
        self.unfitted: dict[str, bool] = {}     # floated during a drag: on_float()'s arguments for landed()
        self.pending: dict[str, int] = {}       # hidden new windows: address -> workspace
        self.edges = edges.Edges(lambda *a: print("zones:", *a, file=sys.stderr, flush=True))
        self.edges_due = threading.Event()      # the windows may have moved (strips)
        # Alt+Tab belongs to the events thread: it asks Hyprland, and drawing must not wait for that.
        self.jobs = ipc.Jobs()
        self.switcher = switcher.Switcher(self, lambda a: self.jobs.add(lambda: self.recent.choose(a)))
        self.recent = recent.Recent(log, self.show_switcher, lambda: GLib.idle_add(self.hide_switcher))
        self.holding = 0                        # the timer that shows or ends the list of Alt+Tab
        self.kin = kin.Kin()
        # Where each window was when nothing moved. The press on a title bar can give the focus and start
        # the drag between two looks, so the first look has no earlier place to compare.
        self.rest: dict[str, dict] = {}
        self.floated = "", 0.0                  # the window that left the layout last, and when
        self.dropped: tuple[Drag | None, float] = None, 0.0     # the last drag, and when it ended
        self.calls_lock = threading.Lock()
        self.asked = "", 0.0                    # the window that last asked for the focus, and when
        self.answered = -9.0                    # when a notification was last clicked
        self.bar_space, self.asking = BarSpace(), threading.Lock()       # it answers one thread at a time
        # For each bar: (its width, [(x, width, workspace, name)]) (read_tabs).
        self.bar_tabs: list[tuple] = []
        self.hands = 0.0                        # when a key or a drag last placed a window (tidy)
        self.zones_on = wanted()
        self.pal = colours()
        self.connect("activate", self.build)

    # ui ---------------------------------------------------------------------
    def build(self, _app) -> None:
        self.hold()
        _env.steady_icons()
        _env.steady_theme()                  # this draws nothing of the theme's
        self.css = css = Gtk.CssProvider()
        self.paint()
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
        # The overlay must never take the pointer from the drag.
        win.connect("map", lambda w: w.get_surface().set_input_region(cairo.Region()))
        self.win = win
        self.leave = leave.Leave(self)
        RUN.mkdir(parents=True, exist_ok=True)
        if SNAP_FILE.exists():
            self.snap_on()                      # the last run was killed in a drag
        resident.on_signal(signal.SIGUSR2, self.on_reload, stay=True)
        resident.on_signal(signal.SIGTERM, self.quit)
        resident.on_signal(signal.SIGINT, self.quit)
        resident.write_pid("zones")
        self.timer = GLib.timeout_add(self.ms, self.tick)
        st = Gtk.Settings.get_default()
        if st:
            self.double = ((st.props.gtk_double_click_time or DOUBLE_MS) / 1000, st.props.gtk_double_click_distance or DOUBLE_PX)
        threading.Thread(target=self.events, daemon=True).start()
        words.serve(SOCK, self.key, worker=True)
        self.edges.start()
        threading.Thread(target=self.strips, daemon=True).start()
        threading.Thread(target=self.read_tabs, daemon=True).start()     # the first time takes longest
        self.edges_due.set()
        # Every notification server sends this to all when a card is clicked.
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self.bus.signal_subscribe(None, "org.freedesktop.Notifications", "ActionInvoked", None, None, Gio.DBusSignalFlags.NONE,
                                      lambda *_a: self.called())
        except GLib.Error as e:
            print("zones: notifications:", e.message, file=sys.stderr, flush=True)

    def strips(self) -> None:
        """Keep the strips of edges.py where the edges are. This is the work of a thread.

        They are worked out after each change of the windows, and once more 0.4 s later, because an
        event comes before the layout has settled. During an edge drag they stay as they are.
        """
        again = 0.0
        while True:
            if not self.edges_due.wait(max(0.05, again - time.monotonic()) if again else None):
                again = 0.0                                     # the second look
            else:
                time.sleep(0.03)                                # a burst of events is one change
                if self.edges.held:
                    time.sleep(0.05)                            # after the drag, for it is still due
                    continue
                self.edges_due.clear()
                again = time.monotonic() + 0.4
            try:
                _p, clients, mons, layers = tiles.look()
                if mons:
                    sc = tiles.Scene(clients, mons, layers, tiles.geo())
                    self.floats_overlap = sc.floats_overlap()
                    # Keep the last place of a tile that is being picked up now.
                    self.rest = {k["address"]: self.rest[k["address"]] if self.picked_up(k["address"], 5) and k["address"] in self.rest else k
                                 for k in clients} if self.mode == "idle" else self.rest
                    self.edges.set(sc.strips(), mons)
            except Exception as e:  # noqa: BLE001 - the next change looks again
                print("zones: strips:", repr(e), file=sys.stderr, flush=True)

    def picked_up(self, addr: str, seconds: float = 1.5) -> bool:
        """Return whether a tile has left the layout in the last seconds. A busy machine is slow to look."""
        return self.floated[0] == addr and time.monotonic() - self.floated[1] < seconds

    def left_layout(self, addr: str, at: float) -> bool:
        """Note a tile that a drag has taken out of the layout. Hyprland puts its middle under the pointer.

        One that a key has floated is elsewhere, so a drag right after that is a floating window's.
        """
        try:
            clients, c = ipc.answers("clients", "cursorpos")
        except (OSError, ValueError):                       # a busy Hyprland: a drag, as far as anyone knows
            clients = c = None
        k = next((k for k in clients or [] if k["address"] == addr), None)
        held = self.btn_down > self.btn_up                  # Super and the button take it up anywhere
        if held or not k or not c or all(abs(k["at"][i] + k["size"][i] / 2 - c["xy"[i]]) < 40 for i in (0, 1)):
            self.floated = addr, at
        elif self.floated[0] == addr:
            self.floated = "", 0.0
        return False

    def paint(self) -> None:
        self.css.load_from_string("window.zones { background: transparent; }" + leave.Leave.css(self.pal))

    def on_reload(self) -> bool:
        self.pal = colours()
        self.paint()
        self.view.queue_draw()
        return True

    # sampling -----------------------------------------------------------------
    def tick(self) -> bool:
        """Look once, and set when to look again.

        A busy Hyprland answers later than the next look is due. The timer is then always due and
        GLib runs nothing of a lower priority: no window is fitted, nothing drawn. So the wait
        counts from the end of such a look.
        """
        begun = time.monotonic()
        try:
            self.step()
        except Exception as e:  # noqa: BLE001 - never end in a drag, with edge snapping off
            print("zones:", repr(e), file=sys.stderr, flush=True)
            try:
                self.finish()
            except Exception as e2:  # noqa: BLE001 - an error here would end the timer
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
        if ms in (REST_MS, DARK_MS) or ms == IDLE_SLOW_MS and time.monotonic() - self.still_since > REST:
            if self.input.ask():
                self.timer = 0                          # until there is input: on_input()
                resident.fd_add_full(GLib.PRIORITY_DEFAULT, self.input.fd, GLib.IOCondition.IN | GLib.IOCondition.HUP, self.on_input)
                return False
        if ms != self.ms or not self.timer or (time.monotonic() - begun) * 1000 >= ms:
            self.ms = ms
            self.timer = GLib.timeout_add(ms, self.tick)
            return False
        return True

    def on_input(self, *_) -> bool:
        """Look at once, and go on looking. A floating window that a program moved meanwhile isn't in a drag."""
        if self.timer:                                  # wake() was faster
            self.input.heard()
            return False
        if not self.input.heard():
            return True
        if self.prev and self.prev["floating"]:
            self.prev = None
        self.edges_due.set()                            # that no event reports either
        self.tick()                                     # it sets the timer
        return False

    def wake(self) -> bool:
        """Look every IDLE_MS again, because the left button went down.

        A drag with Super may start now, and at rest its overlay would come up to REST_MS late. The
        binds report every press but those on a title bar.
        """
        self.still_since = time.monotonic()
        if self.mode == "idle" and self.ms > IDLE_MS and not self.dark and not self.slow:
            if self.timer:
                GLib.source_remove(self.timer)
            self.ms = IDLE_MS
            self.timer = GLib.timeout_add(IDLE_MS, self.tick)
        return False

    def cursor(self) -> tuple[float, float]:
        c = hj("cursorpos") or {}
        return float(c.get("x", 0)), float(c.get("y", 0))

    def look(self) -> tuple[tuple[float, float] | None, dict | None]:
        """Return the pointer and the focused window, or (None, None) if Hyprland doesn't answer.

        One request asks for both, so that they agree while the pointer moves. This is the main
        thread, so the look ends after 0.3 s.
        """
        try:
            c, w = ipc.answers("cursorpos", "activewindow", timeout=0.3)
        except (OSError, ValueError):
            return None, None
        if not isinstance(c, dict) or "x" not in c:
            return None, None
        return (float(c["x"]), float(c["y"])), (w if isinstance(w, dict) else None)

    def darkness(self, now: float) -> bool:
        """Return whether the session is locked or every screen is off, asked once a second."""
        if now - self.dark_at >= 1.0:
            self.dark_at = now
            if runfiles.locked():
                self.dark = True
            else:
                self.dark = ipc.dark(hj("monitors"))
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
            still = c == self.last_c
            if not still or (w or {}).get("address") != (p or {}).get("address"):
                self.still_since, self.last_c = now, c
            self.edges.pointer(c)
            keys = ("at", "size", "floating", "fullscreen", "pinned") + (("address",) if self.floats_overlap else ())
            if (w is None) != (p is None) or (w and any(w.get(k) != p.get(k) for k in keys)):
                self.edges_due.set()                            # no event reports a move or a resize
            self.slow = bool(w and int(w.get("fullscreen") or 0) >= 2)   # fullscreen, not maximised
            self.leave.look(c, w if self.slow else None)
            if not w or not p or w["address"] != p["address"] or w.get("fullscreen") or now < self.cooldown:
                return
            if w["floating"] != p["floating"] or w["at"] != p["at"]:
                log("idle: change", w["address"], p["floating"], "->", w["floating"], p["at"], "->", w["at"], w["size"])
            if w["floating"] and p["floating"] and (w["at"] != p["at"] or w["size"] != p["size"]) and still and now - self.hands > 1:
                GLib.timeout_add(300, lambda a=w["address"], r=(w["at"], w["size"]): (self.tidy(a, r), False)[1])
            if not self.zones_on or w.get("class") in place.NO_BAR:     # those cards have one size, and no tile
                return
            if w["floating"] and not p["floating"]:
                self.watch(w, True, p)                          # a tiled window was picked up
            elif w["floating"] and w["size"] == p["size"] and w["at"] != p["at"] and not still:
                was = self.rest.get(w["address"]) or p
                tiled = not was["floating"] and self.picked_up(w["address"])
                new = was["floating"] and now - self.recent.came < 1        # the focus came with the press
                self.watch(w, tiled, was if tiled or new else p)            # it moves with the pointer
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
            # It is back in the layout, so its own place says nothing, but the pointer is still
            # where the button came up. A flick reaches the edge after the last look, so look for
            # the zone again.
            return self.release(w, c, exact=True)
        if self.mode == "watch":
            # In a drag, the window keeps its place at the pointer over 8 px. One that a key moved
            # stands still while the pointer goes on. One that Hyprland places, as when it centres a
            # tiled one under the pointer, moves without it: measure from there. After a jump too,
            # because no hand moves the pointer by 150 px between two looks. A snap key does.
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
            # The binds saw the release. A tiled window returns to the layout with it (above, at the
            # next look). A floating one stops where it is.
            if not d.tiled:
                log("button up: released")
                return self.release(w, self.release_point(w, c), exact=True)
            if now - self.btn_up > 0.15:
                log("button up, the window still floating: released")
                return self.release(w, c)
        wdx, wdy = w["at"][0] - d.w0[0], w["at"][1] - d.w0[1]
        cdx, cdy = c[0] - d.c0[0], c[1] - d.c0[1]
        follows = max(abs(wdx - cdx), abs(wdy - cdy)) <= 2.5
        if not follows:
            still = abs(wdx) <= 1 and abs(wdy) <= 1
            if d.tiled:
                # A tiled window in a drag follows exactly, and ends by returning to the layout. If
                # it moved otherwise, Hyprland placed it, so measure from there. If it stands still
                # while the pointer goes on, it isn't in a drag.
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
        # The pointer rests, so nudge it to learn whether the button is still down. With Super the
        # binds tell, and this is only a fallback. During the hold for a split there is no nudge,
        # but one at its end proves the button. Tiled drags need it too: a window that a key floated
        # just before looks like one, but stays floating when it is released.
        wait = 1.0 if d.held else 0.09 if d.nudges == 0 else 0.3
        due = d.prove or (not d.hinting and now - d.still_since > wait)
        if (d.prove or not moved) and due:
            m = self.mon
            # Go 3 px towards the middle, because a pointer at a screen's edge can't go outwards.
            # Not 2 px: Hyprland moves the window only when the pointer is a whole pixel from where
            # it last moved it. The place read is rounded down, so 2 px could be less than that, and
            # a held window counted as released.
            step = 3 if c[0] < m["x"] + m["lw"] / 2 else -3
            d.nudges += 1
            d.still_since = now
            took = self.nudge(c, step, w["at"][0])
            log("nudge", step, "taken" if took else "not taken", "zone", d.zone and d.zone["label"])
            if took is False:
                # The window didn't follow, so the button is up.
                return self.release(w, c)
            if took:
                d.proved, d.prove = now, False
                d.last_c = (round(c[0]), round(c[1]))           # where the warp back left it, which is no move

    def nudge(self, c: tuple, step: int, wx0: float) -> bool | None:
        """Return whether the button is still down, or None if that couldn't be asked.

        The pointer goes `step` px sideways and back in one request, with a look at the window in
        between. In a drag, the window follows each warp at once (misc:animate_mouse_windowdragging
        is off). Hyprland draws nothing until the request is done, so nobody sees it move.
        """
        # WORKAROUND(hyprland 0.53, docs/decisions/0005-seeing-a-drag.md): Hyprland reports no drag,
        # and its title bar plugin keeps the release of the button to itself.
        x, y = round(c[0]), round(c[1])
        try:
            k = next(iter(ipc.ask(f"dispatch movecursor {x + step} {y}", "j/activewindow",
                                  f"dispatch movecursor {x} {y}", timeout=0.3)), None)
        except OSError:
            return None
        if not isinstance(k, dict) or "at" not in k or k.get("address") != self.drag.addr:
            return None
        if not k.get("floating", True):
            return None                     # back in the layout: the next look sees that drop
        return (k["at"][0] - wx0) * step > 0

    def release_point(self, w: dict, c: tuple) -> tuple[float, float]:
        """Return where the button came up, from where the window stopped.

        The pointer may have moved on since.
        """
        d = self.drag
        if not w["floating"]:
            return c
        return w["at"][0] - (d.w0[0] - d.c0[0]), w["at"][1] - (d.w0[1] - d.c0[1])

    def watch(self, w: dict, tiled: bool, before: dict) -> None:
        self.drag = d = Drag(w, self.cursor(), tiled, before)
        # A press without a release that the binds saw is a drag with Super. Take only a fresh one:
        # the plugin keeps some releases to itself, and a press left over from one must not mark
        # this drag.
        d.held = self.btn_down > self.btn_up and time.monotonic() - self.btn_down < HELD_FRESH
        d.held_at = self.btn_down
        self.mode = "watch"
        if self.zones_on:
            threading.Thread(target=self.read_tabs, daemon=True).start()

    def mark(self) -> None:
        """Touch RUN/dragging, which keeps the bar's panels closed.

        The bar goes by its age, so one left by a crash stops counting after MARK_FRESH.
        """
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
        self.read_mons()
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

    def read_mons(self) -> None:
        """Read the screens with their exact logical size.

        place.logical() has the reason. A screen taken for 5 px wider got drops of the next one.
        """
        self.mons = [place.logical(mo) for mo in hj("monitors") or []]

    def read_tabs(self) -> None:
        """Ask the bars where their workspace tabs are, for a drop on one. This is the work of a thread."""
        names = {label: (f"special:{name}", {"scratch": "SCRATCHPAD", "dropdown": "DROP-DOWN"}[name]) for name, label in SPECIAL.items()}
        out = []
        with self.asking:
            bars = self.bar_space.bars()
        if bars is None:                               # it is busy or starts: keep what is known
            return
        for width, _right, left, _texts in bars:
            tabs = []
            for x, wide, text in left:
                if (got := BarSpace.TAB.match(text)) and (got[1] in names or (got[1] or "").isdigit()):       # not "+2", nor a name
                    ws, said = names.get(got[1]) or (str(int(got[1])), f"WORKSPACE {int(got[1])}")
                    tabs.append((x, wide, ws, said))
            out.append((width, tabs))
        self.bar_tabs = out

    def tab_at(self, m: dict, x: float) -> dict | None:
        """Return the zone of the workspace tab at x on this screen's bar, or None."""
        _w, tabs = min(self.bar_tabs, key=lambda b: abs(b[0] - m["lw"]), default=(0, []))
        rt = m["reserved"][1]
        for tx, wide, ws, said in tabs:
            if tx - TAB_PAD <= x < tx + wide + TAB_PAD:
                return {"mon": m, "frac": None, "label": said, "how": "workspace", "side": None, "ws": ws,
                        "rect": (m["x"] + tx - TAB_PAD, m["y"], wide + 2 * TAB_PAD, rt)}
        return None

    def landed(self, d: Drag) -> None:
        """Look after what a drag has left behind. A tile that a key floated on the way still has the size on_float() takes from it."""
        late, self.unfitted = {**self.unfitted, **({d.addr: False} if d.tiled else {})}, {}
        for addr, opened in late.items():
            self.on_float(addr, opened)
        self.rescue(d.addr)

    def rescue(self, addr: str) -> None:
        """Move a floating window down if it was dropped with its title bar over the bar.

        It would cover the bar. Hyprland does the same for a new window.
        """
        if self.mode != "idle":
            return
        k = next((k for k in hj("clients") or [] if k["address"] == addr), None)
        if not k or not k["floating"] or k.get("fullscreen") or k.get("pinned") or k["workspace"]["id"] < 0:
            return
        mons = [place.logical(mo) for mo in hj("monitors") or []]
        mo = next((mo for mo in mons if mo["id"] == k.get("monitor")), None)
        if not mo:
            return
        if place.covers(k, mo):
            return
        rt = (mo.get("reserved") or [0, 0, 0, 0])[1]
        g = Geo()
        bar = above(k, g)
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
        """Return (zone, whether the strip is open, (tile, cell) under the pointer).

        An edge catches the pointer at EDGE px, and the zone that it showed (prev) holds to HOLD px.
        """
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
            if y < rt and (tab := self.tab_at(m, x)):
                return tab, False, None
            if x < W * .12:
                return z((0, 0, .5, .5), sd="t"), near_strip, None
            if x > W * .88:
                return z((.5, 0, .5, .5), sd="t"), near_strip, None
            return z((0, 0, 1, 1), sd="t"), near_strip, None
        if near_strip and y >= sy - 4 and sx - 10 <= x <= sx + sw + 10 and y <= sy + sh + 28:
            # Over the strip or just under it: the tile at the pointer, and its nearest cell.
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
        elif zone and zone["how"] != "workspace":
            zone["rect"] = self.cell(m, zone["frac"])
            zone["ws"] = (m.get("activeWorkspace") or {}).get("id", d.ws)
            plan = split_plan(zone["frac"], self.geo)
            tiled_n = self.tiled_count(zone["ws"]) if plan else 0
            if zone["frac"] == (0, 0, 1, 1):
                zone["sub"] = ""                       # FILL says it already
            elif plan and tiled_n >= 1:
                zone["sub"] = "SPLIT"
            else:
                zone["sub"] = "FLOAT"
        self.view.update(m, zone, strip, hover, self.frame_of(w), hint)

    def split_at(self, m: dict, c: tuple) -> tuple[dict | None, dict | None]:
        """Return what the tile under the pointer shows, as (zone, hint).

        (zone, None) means that a drop splits it, (None, hint) that a floating window's hold runs,
        and (None, None) that nothing shows.
        """
        d = self.drag
        now = time.monotonic()
        if not self.geo.dwindle:
            return None, None                              # another layout has no splits to offer
        if now - d.tiles_at > .15:
            ws = (m.get("activeWorkspace") or {}).get("id", d.ws)
            d.tiles = [k for k in hj("clients") or [] if k["workspace"]["id"] == ws and not k["floating"]
                       and k["address"] != d.addr and k.get("mapped", True) and not k.get("hidden")
                       and not k.get("fullscreen")]
            d.tiles_at = now
        x, y = c
        d.trail = [q for q in d.trail if now - q[0] < .15] + [(now, x, y)]
        # Over 800 px/s, the pointer passes over windows and chooses none. Then nothing shows, a
        # drop splits nothing, and a hold starts again when it comes to rest.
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
            # Still armed if it came straight from another target, or is back within 0.8 s.
            keep = d.armed and (d.over is not None or now - d.left_at < .8)
            d.over = t["address"]
            if not keep:
                d.armed, d.over_since, d.dwell_at = False, now, c
        if fast:
            return None, None
        fx, fy, fw, fh = fr
        # The side by the target's diagonals: the half that the pointer is nearest to.
        dx, dy = (x - (fx + fw / 2)) / fw, (y - (fy + fh / 2)) / fh
        side = ("r" if dx > 0 else "l") if abs(dx) >= abs(dy) else ("d" if dy > 0 else "u")
        g = self.gi
        half = {"l": (fx, fy, fw / 2 - g, fh), "r": (fx + fw / 2 + g, fy, fw / 2 - g, fh),
                "u": (fx, fy, fw, fh / 2 - g), "d": (fx, fy + fh / 2 + g, fw, fh / 2 - g)}[side]
        half = tuple(round(v) for v in half)
        if not d.armed and not d.tiled:
            if math.hypot(x - d.dwell_at[0], y - d.dwell_at[1]) > 24:
                d.over_since, d.dwell_at = now, c          # still moving across it
            held = now - d.over_since
            if held < DWELL or (not d.held and d.proved < d.over_since + DWELL):
                # The progress line starts after HINT_REST, or it would flicker under a moving hand.
                # Without the binds, the window could have been released during the hold. So one
                # nudge has to prove the button at its end (step), before the preview arms.
                d.prove = held >= DWELL and not d.held
                shown = max(0.0, min(1.0, (held - HINT_REST) / (DWELL - HINT_REST)))
                return None, {"frame": fr, "rect": half, "side": side, "prog": shown}
        # A tiled window needs no hold: Hyprland puts it back into the layout here whatever shows.
        d.armed = True
        name = (app_name(t.get("class") or "") or "window").upper()          # cut to fit as it is drawn
        # Named like the zones at the edges ("LEFT ½"), with the target's name on the chip.
        return {"mon": m, "frac": None, "label": f"{SIDES[side]} ½", "how": "split", "side": None, "dir": side,
                "target": t["address"], "rect": half, "frame": fr,
                "sub": f"SPLIT · {name}"}, None

    def preselect(self, side: str | None) -> None:
        """Set the side that the dragged tiled window will take, or clear it with None.

        Any other letter than a side clears it in Hyprland.
        """
        d = self.drag
        if d is None or side == d.presel:
            return
        d.presel = side
        try:
            hypr(f"dispatch layoutmsg preselect {side or 'x'}")
        except OSError:
            pass

    def frame_of(self, w: dict) -> list[float]:
        b, bar = self.border, above(w, self.geo)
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
        # A tiled window is back in the layout now, and has used the side set for it. An unused one
        # would steer the next window that opens.
        self.preselect(None)
        self.finish()
        self.cooldown = time.monotonic() + 0.5
        if zone:
            # A tiled window is on its way to a place in the layout, so be quick.
            GLib.timeout_add(0 if d.tiled else 10, lambda: (self.apply(d, zone), False)[1])
        elif d.snapped and not d.tiled:
            GLib.timeout_add(30, lambda: (self.unsnap(d, c), False)[1])

    def snap_on(self, tries: int = 3) -> bool:
        """Turn Hyprland's edge snapping on again. Try 3 times, because it would stay off."""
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
        self.btn_up = max(self.btn_up, self.btn_down)       # this drag's press is used up
        # A flick can be over before it counts as a drag.
        if d is not None and (self.mode == "drag" or math.hypot(d.last_c[0] - d.c0[0], d.last_c[1] - d.c0[1]) >= 8):
            self.hands = time.monotonic()
            GLib.timeout_add(250, lambda d=d: (self.landed(d), False)[1])
        if self.mode == "drag" and self.snap_was:
            self.snap_on()
        self.mode = "idle"
        self.drag, self.dropped = None, (d, time.monotonic())
        self.prev = None
        self.view.end()
        self.edges_due.set()
        # Let the mark count for MARK_TAIL more. The bar looks only every 150 ms while the pointer
        # is away, and a flick into it can begin and end between two looks. Once seen, it keeps the
        # panel under the pointer closed until that leaves.
        try:
            t = time.time() - (MARK_FRESH - MARK_TAIL)
            os.utime(DRAG_MARK, (t, t))
        except OSError:
            pass

    def held_now(self, key: float) -> Drag | None:
        """Return the drag that a key pressed at the time `key` interrupted, or None.

        Hyprland drops the window at any key, though the button is still down, and step() may have seen that.
        """
        # WORKAROUND(hyprland 0.53): ensureMouseBindState ends a drag at each key.
        d, at = (self.drag, key) if self.drag else self.dropped
        if d is None or d.over_with or key - at > INTERRUPTED:
            return None
        d.over_with = True
        if self.drag:
            self.finish()
        self.cooldown = time.monotonic() + 0.5
        self.hands = self.snap_at = time.monotonic()
        return d

    def show_switcher(self, windows: list[dict], at: int, here: int, screen: str, now: bool) -> None:
        """Show the list of Alt+Tab, now or once Alt has been held for a moment. The events thread calls this."""
        def show() -> bool:
            self.holding = 0
            if self.recent.hold is not None:            # Alt may be up by now
                self.switcher.show(windows, at, here, screen)
                self.holding = GLib.timeout_add(int(recent.HOLD_MOST * 1000), self.lost_alt)
            return False

        def later() -> bool:
            self.stop_holding()
            if now or self.switcher.win:
                return show()
            self.holding = GLib.timeout_add(HELD_MS, show)
            return False
        GLib.idle_add(later, priority=GLib.PRIORITY_HIGH)

    def lost_alt(self) -> bool:
        """Give up a hold whose release never came, unless another one has begun since."""
        self.holding = 0
        at = self.recent.held_at
        self.jobs.add(lambda: self.recent.held_at == at and self.recent.stay())
        return False

    def stop_holding(self) -> None:
        if self.holding:
            GLib.source_remove(self.holding)
            self.holding = 0

    def hide_switcher(self) -> bool:
        if self.recent.hold is None:
            self.stop_holding()
            self.switcher.hide()
        return False

    def give_up(self, key: float) -> None:
        """Put a window that is being dragged back to where it was, for Esc."""
        if d := self.held_now(key):
            log("given up", d.addr, "back to", d.home)
            place.put_back(d.addr, d.home)

    def carry(self, ws: str, key: float) -> None:
        """Take a window that is being dragged along to the workspace you go to."""
        if d := self.held_now(key):
            log("carried", d.addr, "to", ws)
            batch(f"dispatch movetoworkspacesilent {ws},address:{d.addr}", f"dispatch focuswindow address:{d.addr}")

    def apply(self, d: Drag, zone: dict) -> None:
        if d.over_with:
            return
        k = next((k for k in hj("clients") or [] if k["address"] == d.addr), None)
        if not k:
            return
        self._tc = (None, 0, 0)
        if zone["how"] == "split":
            return self.split_drop(d, k, zone)
        if zone["how"] == "workspace":
            # A floating window goes back to where it was taken up, for here it lies over the bar.
            a = f"address:{d.addr}"
            batch(*([f"dispatch movewindowpixel exact {d.w0[0]} {d.w0[1]},{a}"] if k["floating"] else []),
                  f"dispatch movetoworkspacesilent {zone['ws']},{a}")
            return
        self.read_mons()
        m = next((m for m in self.mons if m["name"] == zone["mon"]["name"]), None)
        if m is None:
            log("drop: its screen has gone")       # unplugged since: the window stays where it is
            return
        if zone["sub"] == "FLOAT":
            if d.addr not in self.mem:
                self.mem[d.addr] = {"orig": tuple(k["size"])}
            self.mem[d.addr]["rect"] = place.content(self.cell(m, zone["frac"]), {**k, "floating": True}, self.geo)
        place.put(k, zone["frac"], m, self.geo)

    def split_drop(self, d: Drag, k: dict, zone: dict) -> None:
        """Put the dragged window beside the target, on the side that showed.

        A tiled one is there already if Hyprland used the side set for it. Any other goes in with
        one request, so that the layout moves once: focus the target, set the side, tile the window.
        The target stays unlit meanwhile (place.hop).
        """
        side, tgt = zone["dir"], zone["target"]
        t = next((c for c in hj("clients") or [] if c["address"] == tgt), None)
        if t is None or t["floating"]:
            return
        if not k["floating"] and self.beside(k, t, side):
            place.focus(d.addr)
            return
        still, back = place.hop(tgt, d.addr)
        # A tiled one that landed elsewhere has to float first.
        batch(*([] if k["floating"] else [f"dispatch setfloating address:{d.addr}"]), *still,
              f"dispatch layoutmsg preselect {side}", f"dispatch settiled address:{d.addr}", *back)
        self.mem.pop(d.addr, None)

    @staticmethod
    def beside(k: dict, t: dict, side: str) -> bool:
        """Return whether k is on that side of t and shares its span, as after a split."""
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

    def tidy(self, addr: str, seen: tuple) -> None:
        """Bring a floating window back inside its screen, if its app sized or moved it off by itself.

        A launcher that grows after its splash would have its buttons past the edge. Args:
            seen: Its place and size when that was noticed. Something later will come here again.
        """
        try:
            if self.mode != "idle" or self.edges.held or time.monotonic() - self.hands < 1:
                return
            clients, mons = ipc.answers("clients", "monitors")
            k = next((k for k in clients or [] if k["address"] == addr), None)
            if not k or (k["at"], k["size"]) != seen or not k["floating"] or k.get("fullscreen") or k.get("pinned") \
                    or not place.ours_to_place(k):
                return
            # On a hidden workspace that came from an unplugged screen, a window still has that one's number.
            mon = next((m for m in mons or [] if m["id"] == k["monitor"]), None) or next((m for m in mons or [] if m.get("focused")), None)
            if mon and (r := place.inside(k, place.logical(mon), Geo())):
                log("tidy", addr, seen, "->", r)
                place.float_to(addr, r)
        except Exception as e:  # noqa: BLE001 - as in on_open
            print("zones: tidy:", repr(e), file=sys.stderr, flush=True)

    # keys ----------------------------------------------------------------------
    def key(self, said: list[str]) -> None:
        """Place the focused window or even out the tiles, for a word from a key (zones.sock).

        This runs on the thread of the socket.
        `digitalis snap` and `digitalis equalize` do the same without zones, but Python needs 40 ms
        to start.
        """
        if said[0] == "snap" and said[1:2] and said[1] in place.HALVES:
            place.half_key(said[1])
        elif said[0] == "equalize":
            log("key:", did := tiles.equalize())
            if did == tiles.OTHER_LAYOUT:       # the command says so on a card
                os.spawnv(os.P_WAIT, DG, [DG, "equalize"])
        elif said[0] == "zones":
            self.zones_on = wanted()

    # new windows ---------------------------------------------------------------
    def called(self, addr: str = "") -> None:
        """Bring a terminal to the front that asks for it because you clicked its notification.

        A bell asks in the same way and moves nothing (the rule `bell` in config/hypr/rules.conf). The click
        and the request come in any order. Args:
            addr: The window that asks. Empty for a click.
        """
        now = time.monotonic()
        with self.calls_lock:
            if addr:
                self.asked = addr, now
            else:
                self.answered = now
            addr, at = self.asked
            if not addr or abs(at - self.answered) > 1:
                return
            self.asked = "", 0.0
        hypr(f"dispatch focuswindow address:{addr}")

    def events(self) -> None:
        """Follow Hyprland's events on this thread: the button, windows, workspaces, screens."""
        self.missed()
        ipc.follow(self.heard, self.missed, "zones: events", self.jobs)

    def missed(self) -> None:
        """Handle a gap in the events, in which a release may be lost and any window have moved.

        An edge or grip lets go. A drag finds out by itself (step).
        """
        try:
            self.recent.begin()
        except (OSError, ValueError, KeyError) as e:
            print("zones: recent:", repr(e), file=sys.stderr, flush=True)
        self.grip_up.set()
        self.edges_due.set()

    def heard(self, ln: bytes) -> None:
        came = time.monotonic()                 # before anything here waits for Hyprland
        if ln.startswith(b"custom>>digitalis:"):
            if ln.endswith(b":snap"):
                self.snap_at = self.hands = time.monotonic()
            elif ln.endswith(b":press"):
                self.btn_down = time.monotonic()
                GLib.idle_add(self.wake)
                self.grip_up.clear()
                self.presses += 1
                threading.Thread(target=self.grip, daemon=True).start()
                threading.Thread(target=self.edge, args=(self.presses, self.btn_down), daemon=True).start()
            elif ln.endswith(b":release"):
                self.btn_up = time.monotonic()
                self.grip_up.set()
            elif ln.endswith(b":menu"):
                threading.Thread(target=self.desktop_menu, daemon=True).start()
            elif step := re.search(rb":resize (-?\d+) (-?\d+)$", ln):
                self.hands = time.monotonic()
                place.resize_key(int(step[1]), int(step[2]))
            elif step := re.search(rb":move ([lrud])$", ln):
                self.hands = time.monotonic()
                place.move_key(step[1].decode())
            elif step := re.search(rb":focus ([lrud])$", ln):
                if time.monotonic() - self.recent.came > 0.05:      # movefocus, just before, found none
                    place.focus_key(step[1].decode())
            elif step := re.search(rb":switch (next|prev)$", ln):
                self.recent.cycle(1 if step[1] == b"next" else -1)
            elif ln.endswith(b":give-up"):
                if self.recent.hold is not None:
                    self.recent.stay()
                GLib.idle_add(lambda key=came: (self.give_up(key), False)[1])
            elif ln.endswith(b":put-away"):
                put_away(None)
            elif ln.endswith(b":modpress"):
                self.modpress = time.monotonic()
        elif ln.startswith(b"urgent>>"):
            self.called("0x" + ln.split(b">>", 1)[1].decode())
        elif ln.startswith(b"openwindow>>"):
            addr = "0x" + ln[12:].split(b",", 1)[0].decode(errors="replace")
            GLib.idle_add(lambda a=addr: (self.on_open(a), False)[1])
        elif ln.startswith(b"closewindow>>"):
            addr = "0x" + ln[13:].decode(errors="replace").strip()
            GLib.idle_add(lambda a=addr: (self.forget(a), False)[1])
        elif ln.startswith(b"changefloatingmode>>") and ln.endswith(b",1"):
            addr = "0x" + ln[20:].split(b",", 1)[0].decode(errors="replace")
            GLib.idle_add(self.left_layout, addr, time.monotonic(), priority=GLib.PRIORITY_HIGH)
            GLib.idle_add(lambda a=addr: (self.on_float(a), False)[1])
        elif ln.startswith(b"workspacev2>>"):
            ws, _, name = ln[13:].decode(errors="replace").partition(",")
            GLib.idle_add(lambda to=ws if int(ws) > 0 else f"name:{name}", key=came: (self.carry(to, key), False)[1])
            GLib.timeout_add(60, lambda: (self.on_workspace(), False)[1])
        elif ln.startswith(b"configreloaded>>"):
            GLib.idle_add(self.on_config)
        elif ln.startswith((b"monitoraddedv2>>", b"monitorremovedv2>>")):
            GLib.idle_add(self.on_screens, self.rest)
        self.recent.heard(ln)
        self.kin.heard(ln, self.mode == "drag")
        if ln.startswith(MOVES) and not ln.endswith(b">>" + edges.NS.encode()) \
                and not (ln.startswith(b"activewindowv2>>") and not self.floats_overlap):
            # Focus changes what is on top only where floating windows overlap.
            self.edges_due.set()

    def grip(self) -> None:
        """Move a window in GRIPS after a press on its handle. This runs on its own thread.

        It has no title bar to drag. The move begins after GRIP_TRAVEL px, so that a click stays
        a click, and ends with the button. Then it is a drag like any other, with zones.
        """
        # WORKAROUND(hyprland 0.53, docs/decisions/0005-seeing-a-drag.md): Hyprland lists
        # _NET_WM_MOVERESIZE as supported and ignores it, so an app's own move does nothing.
        try:
            p, w = self.look()
            if not p or not w or w.get("fullscreen"):
                return
            cls, title = w.get("class") or "", w.get("title") or ""
            grips = GRIPS if option("plugin:hyprbars:bar_height", 0) else (*GRIPS, OWN_HEADER)
            reach = next((h for c, t, h in grips if c.search(cls) and t.search(title)), None)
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
                return                                          # released before it moved: a click
            log("grip: drag", w["address"], w.get("class"))
            hypr("dispatch mouse 1movewindow")
            self.grip_up.wait(300)
            # WORKAROUND(hyprland 0.53): the window never hears of the release that ends such a drag,
            # and so misses the next press.
            hypr("dispatch mouse 0movewindow")
            hypr(f"dispatch sendkeystate , mouse:272, up, address:{w['address']}")
            GLib.timeout_add(250, lambda: (self.rescue(w["address"]), False)[1])
        except Exception as e:  # noqa: BLE001 - without a look, the press drags nothing
            print("zones: grip:", repr(e), file=sys.stderr, flush=True)

    def desktop_menu(self) -> None:
        """Open the Digitalis menu after a right click on the wallpaper, which takes no clicks itself."""
        try:
            p, clients, mons, layers = tiles.look()
            if p and tiles.Scene(clients, mons, layers, tiles.geo()).bare(p):
                hypr("dispatch exec ~/.config/hypr/scripts/menu.sh menu")
        except (OSError, ValueError, KeyError, TypeError) as e:
            log("desktop menu:", repr(e))

    def edge(self, n: int, t: float) -> None:
        """Handle a press (number n, at time t) on an edge or a gap. This runs on its own thread.

        tiles.drag_line() and drag_float() move only the pressed edge, or the two of a corner. The
        press lands on the surface of edges.py, where Hyprland starts no resize. If that surface is
        away, a resize of Hyprland's is ended as it begins.

        A second press on the same gap, within the time and distance of a double-click, evens the
        tiles out.
        """
        try:
            p, clients, mons, layers = tiles.look()
            # A press with Super is Hyprland's own move or resize. A bind of its own reports it,
            # because the one for presses takes any modifier. drag_line() and drag_float() would end
            # that drag.
            if p is None or self.mode == "drag" or abs(self.modpress - t) < 0.1:
                return
            if put_away(p, clients, mons, layers):
                return
            self.edges.pressed()
            # Only a press on the surface of edges.py. A menu of the app may reach out of its window. It
            # keeps the pointer until a press closes it, and only then the pointer enters the surface.
            if self.edges.inside and t - self.edges.since > 0.03 and (over := tiles.Scene(clients, mons, layers, tiles.geo()).beside(p)):
                hypr(f"dispatch togglespecialworkspace {over.removeprefix('special:')}")
                return
            if on := next((k for k in clients or [] if k["address"] == self.recent.last), None):
                (x, y), (ww, wh) = on["at"], on["size"]
                if x + 8 <= p[0] < x + ww - 8 and y <= p[1] < y + wh - 8:
                    self.jobs.add(lambda: self.recent.clicked(on["address"]))
            g = tiles.geo()
            # The band inside a window is an edge only while the surface of edges.py takes the
            # press. Otherwise the app gets it too.
            h = tiles.hit(p, clients, mons, layers, g, inset=self.edges.live())
            was, self.gap_press = self.gap_press, None
            if not h or not h["sides"]:
                return

            def held() -> bool:
                return self.presses == n and not self.grip_up.is_set()
            # Work the strips out again only after a drag. A click moves nothing, and Hyprland
            # reports a window that it raised or focused.
            if h["kind"] == "float":
                log("edge: floating", h["w"]["address"], h["sides"])
                tiles.drag_float(p, h, held)
                self.cooldown = time.monotonic() + 0.3
                self.hands = time.monotonic()
                self.edges_due.set()
                return
            if was and t - was[0] <= self.double[0] and was[2] == h["ws"] \
                    and math.hypot(p[0] - was[1][0], p[1] - was[1][1]) <= self.double[1]:
                hypr("dispatch mouse 0resizewindow")        # the resize that this press began
                log("gap double-click:", tiles.equalize(p))
                self.edges_due.set()
                return
            self.gap_press = (t, p, h["ws"])
            log("edge:", h["sides"], [("xy"[ln["axis"]], ln["at"]) for ln in h["lines"]])
            tiles.drag_line(p, h, g, held, log)
            self.edges_due.set()
        except Exception as e:  # noqa: BLE001 - such a press resizes nothing
            print("zones: edge:", repr(e), file=sys.stderr, flush=True)
            self.edges_due.set()

    def on_config(self) -> bool:
        """Turn edge snapping off again if the config was reloaded during a drag.

        A mode switch and an edit of the user's config do that. Snapping would hold the window at an
        edge, which looks like a release.
        """
        if self.mode == "drag" and self.snap_was:
            try:
                hypr("keyword general:snap:enabled 0")
            except OSError:
                pass
        return False

    def on_screens(self, before: dict[str, dict]) -> bool:
        """Read the screens again if one came or went during a drag, and drop its zone.

        A floating window that this moved comes back inside, once all of them are there. One that you
        put half off a screen stays. Args:
            before: The windows as they were.
        """
        if self.mode == "drag":
            self.read_mons()
            self.mon = self.drag.zone = None
        GLib.timeout_add(1000, self.fit_all, before)
        return False

    def fit_all(self, before: dict[str, dict]) -> bool:
        if self.mode == "watch":                    # it took the change of screen for the start of a drag
            self.finish()
            self.hands = 0.0
        for k in hj("clients") or []:
            if k["floating"] and k["address"] in before and k["at"] != before[k["address"]]["at"]:
                self.tidy(k["address"], (k["at"], k["size"]))
        return False

    def forget(self, addr: str) -> None:
        """Forget a closed window, because its address will be used again."""
        self.mem.pop(addr, None)
        self.pending.pop(addr, None)

    def on_workspace(self) -> None:
        """Handle the windows that opened on a workspace while it was hidden."""
        if not self.pending:
            return
        shown = {(m.get("activeWorkspace") or {}).get("id") for m in hj("monitors") or []}
        for addr, ws in list(self.pending.items()):
            if ws in shown:
                del self.pending[addr]
                self.on_open(addr, late=True)

    def on_open(self, addr: str, tries: int = 3, late: bool = False) -> None:
        """Bring a new tiled window in front of the floating ones.

        A window that floats in a half joins the layout in its half. If the new one is still covered
        by over 40 %, it floats in the centre. This acts at once, so that little of that shows, and
        again after 40 ms if the window has no focus yet.

        Args:
            late: The workspace was hidden when it opened. It needs no focus then, and gets none.
        """
        try:
            if self.mode != "idle":
                # Look again after the drag.
                GLib.timeout_add(400, lambda: (self.on_open(addr, tries, late), False)[1])
                return
            cl = hj("clients") or []
            new = next((k for k in cl if k["address"] == addr), None)
            if new and tries == 3 and not late:
                self.kin.opened(new)
            if not new or new.get("fullscreen") or new.get("pinned") or not new.get("mapped", True):
                return
            if new["floating"]:
                # One that opens larger than the screen has its buttons past the edge.
                self.on_float(addr, opened=True)
                return self.cascade(new, cl)
            if new["workspace"]["id"] < 0:
                return
            ws = new["workspace"]["id"]
            floats = [k for k in cl if k["workspace"]["id"] == ws and k["floating"] and k["address"] != addr
                      and place.ours_to_place(k) and not k.get("pinned") and k.get("mapped", True) and not k.get("hidden")
                      and not k.get("fullscreen")]
            if not floats:
                return place.unsqueeze(new, cl)
            mon = next((m for m in hj("monitors") or [] if m["id"] == new["monitor"]), None)
            if not mon or (mon.get("activeWorkspace") or {}).get("id") != ws:
                self.pending[addr] = ws                         # hidden, so wait until it is visible
                return
            was = (hj("activewindow") or {}).get("address")
            if not late and was != addr:
                # Without focus, or not yet. The changes below take focus, and that would bring its
                # workspace to the front.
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
                    place.retile(k["address"], *split_plan(f), before=(f"dispatch settiled address:{k['address']}",))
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
                     and place.ours_to_place(k) and not k.get("pinned") and k.get("mapped", True) and not k.get("hidden")]
            if any(covered(k) > .4 for k in still):
                ax, ay, aw, ah = place.area(mon, g)
                w, h = round(aw * .62), round(ah * .7)
                x, y, w, h = place.content((round(ax + (aw - w) / 2), round(ay + (ah - h) / 2), w, h),
                                           {**new, "floating": True}, g)
                x, y = place.stepped({**new, "at": (x, y), "size": (w, h), "floating": True}, [k["at"] for k in still], mon) or (x, y)
                log("new window", addr, ": floats in front at", x, y)
                place.float_to(addr, (x, y, w, h))
                if not late:
                    place.focus(addr)
                hypr(f"dispatch alterzorder top,address:{addr}")
        except Exception as e:  # noqa: BLE001 - an odd window must not end the overlay
            print("zones: open:", repr(e), file=sys.stderr, flush=True)

    @staticmethod
    def cascade(new: dict, clients: list) -> None:
        """Put a floating window that opened exactly over another one a step further on, so that both show."""
        if not place.ours_to_place(new) or not new.get("title") or STEAM_TOAST.search(new["title"]):
            return
        others = [k["at"] for k in clients if k["address"] != new["address"] and k["floating"] and k.get("mapped", True)
                  and not k.get("hidden") and k["workspace"]["id"] == new["workspace"]["id"] and place.ours_to_place(k)]
        mon = next((m for m in hj("monitors") or [] if m["id"] == new["monitor"]), None)
        at = place.stepped(new, others, mon)
        if at:
            hypr(f"dispatch movewindowpixel exact {at[0]} {at[1]},address:{new['address']}")

    def on_float(self, addr: str, opened: bool = False) -> None:
        """Make a window that has left the layout, or that opened floating, fit its screen.

        Hyprland floats it at the size it was first given. For the only window on a workspace that
        is the whole screen's, over the bar. Hyprland then keeps the smaller size for the next time.
        A window picked up by a drag comes at 85 % of its tile, so it fits already. A game that opens
        as large as the screen stays.
        """
        try:
            if self.mode == "drag":
                self.unfitted[addr] = opened                # landed() does it
                return
            k = next((k for k in hj("clients") or [] if k["address"] == addr), None)
            if not k or not k["floating"] or k.get("fullscreen") or opened and k.get("pinned"):
                return
            mon = next((m for m in hj("monitors") or [] if m["id"] == k["monitor"]), None)
            if mon and not (opened and place.covers(k, place.logical(mon))) \
                    and (r := place.fitted(k, place.logical(mon), Geo())) and time.monotonic() - self.snap_at > 1:    # a key has placed it since
                log("floated", addr, k["size"], "->", r)
                place.float_to(addr, r)
        except Exception as e:  # noqa: BLE001 - as in on_open
            print("zones: float:", repr(e), file=sys.stderr, flush=True)

    def quit(self) -> None:  # noqa: D401
        if self.mode == "drag" and self.snap_was:
            self.snap_on(1)
        resident.drop_pid("zones", SOCK, DRAG_MARK)
        super().quit()


if __name__ == "__main__":
    Zones().run([])
