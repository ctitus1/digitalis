"""Which module of the bar the pointer rests on, and what else opens or closes a panel.

Hover runs three threads and posts to the main loop. The UI thread reads its attributes, so a tuple
or a set in them is always replaced and never changed.

Design: docs/decisions/0030-bar-panels.md
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Gio, GLib

from common.hypr import Events
from common.panels import CLOCK_MARK, HOVER_WORDS, OWN_MARK
from common.tabs import TITLE_MARK

from .core import PALETTE, RUN, hypr

if TYPE_CHECKING:
    from .app import Quick

DWELL_MS = 650            # a rest this long opens a panel
GRACE_MS = 90             # off the module and its card this long, a panel closes
AIM_MS = 150              # the next module's panel waits. See Quick.aiming
AIM_DY = 4                # px down, at least, to count as aiming
AIM_SLOPE = 0.364         # tan(20 degrees): down over across
AIM_REACH = 16            # px of travel that give the direction
DROP_WAIT_MS = 100        # the longest a drop waits for a reading
AHEAD_MS = 150            # a rest this long starts the panel's reading
DRAG_MARK = RUN / "dragging"   # widgets/zones touches it during a window drag
OVERVIEW_MARK = RUN / "overview"   # the overview touches it while it is open
# COVERS: layers that hide the bar, so that no panel drops there. CLOSES: those that also close an
# open panel, because they take the keyboard.
COVERS = {b"digitalis-menu", b"digitalis-keys", b"digitalis-hud", b"digitalis-overview", b"digitalis-auth",
          b"digitalis-snap"}
CLOSES = {"digitalis-menu", "digitalis-keys", "digitalis-hud", "digitalis-overview"}


def logical(m: dict) -> dict:
    """Return a monitor of Hyprland with its size in logical pixels added (lw, lh)."""
    sc = m.get("scale") or 1.0
    w, h = m["width"] / sc, m["height"] / sc
    m["lw"], m["lh"] = (h, w) if m.get("transform", 0) % 2 else (w, h)
    return m


def shown_window() -> str | None:
    """Return the window to focus if focus is on a workspace that the focused monitor doesn't show.

    That happens after a switch while a panel held the keyboard. The choice is the window under the
    pointer, or else the workspace's last one. None if focus is right or the workspace is empty.
    Blocks on Hyprland.
    """
    mon = next((m for m in json.loads(hypr("j/monitors")) if m.get("focused")), None)
    if not mon:
        return None
    name = mon.get("specialWorkspace", {}).get("name") or mon["activeWorkspace"]["name"]
    if json.loads(hypr("j/activewindow")).get("workspace", {}).get("name") == name:
        return None
    c = json.loads(hypr("j/cursorpos"))
    there = [k for k in json.loads(hypr("j/clients")) if k["workspace"]["name"] == name and k.get("mapped", True)]
    there.sort(key=lambda k: (not k.get("floating"), k.get("focusHistoryID", 0)))
    for k in there:
        (x, y), (w, h) = k["at"], k["size"]
        if x <= c["x"] < x + w and y <= c["y"] < y + h:
            return k["address"]
    last = next((w["lastwindow"] for w in json.loads(hypr("j/workspaces")) if w["name"] == name), None)
    return last if last and last != "0x0" else None


class Hover:
    """Follows the pointer along the bar and tells the UI thread when the module changes.

    Waybar has no hover events. loop() compares Hyprland's pointer position with the layout that
    scanner() reads from Waybar's accessibility tree. events() listens to Hyprland.

    The tree is read over GDBus and never over libatspi, which isn't thread-safe: GTK's main loop
    serves its connection too, and both deadlock when the bar restarts. Each call has a timeout,
    and only Waybar is asked, so another app that hangs can't stop a scan.
    """

    ROOT = "/org/a11y/atspi/accessible/root"
    ACC, COMP = "org.a11y.atspi.Accessible", "org.a11y.atspi.Component"
    LABEL, WINDOW = 29, 1                   # ATSPI_ROLE_LABEL, ATSPI_COORD_TYPE_WINDOW
    TIMEOUT = 400                           # ms for each call

    def __init__(self, app: "Quick"):
        self.app = app
        self.frames: list[tuple[int, int, list]] = []       # (width, height, [(x0, x1, key, panel)])
        self.scanned = 0.0
        self.a11y: Gio.DBusConnection | None = None
        self.bar: str | None = None                         # Waybar's name on the accessibility bus
        self.roles: dict[str, int] = {}                     # path -> role of its nodes
        self.last = None
        self.mons: list[dict] = []                          # from look_around
        self.mons_at = 0.0
        self.away = False                                   # no bar is visible
        self.full: set[str] = set()                         # monitors with a fullscreen window
        self.peek: set[str] = set()                         # of those, the ones with the bar on top
        self.covered: dict[str, set] = {}                   # monitor -> layers of COVERS on it
        self.covers_read = False
        self.covers_due = True                              # read the layers again
        self.closed: frozenset = frozenset()                # COVERS whose last event was closelayer
        self.wake = threading.Event()                       # ends the pause of loop()
        self.pressed_at = -1e9                              # the left button, anywhere
        self.pos: tuple[float, float] | None = None         # the last reading
        self.pos_at = 0.0
        self.trail: tuple = ()                              # up to 10 (time, x, y), oldest first
        self.edge: tuple | None = None                      # (monitor, its x, y of the bar's bottom)
        self.dropped_at = -1e9                              # the end of the last window drag
        self.asleep = False                                 # locked, or every screen off
        self.fails = 0                                      # failed scans in a row. See scan
        self.retry_at = 0.0                                 # no scan before this time
        self.scan_due = threading.Event()                   # wakes scanner()
        self.scanning = False                               # a scan is due or running
        self.hurry_until = 0.0                              # read the pointer fast until then
        self.tell = False                                   # post the next reading in any case
        # For tests: a file with "x y" stands in for the pointer.
        self.fake = os.environ.get("DIGITALIS_FAKE_CURSOR")

    def start(self) -> None:
        threading.Thread(target=self.loop, daemon=True).start()
        threading.Thread(target=self.scanner, daemon=True).start()
        threading.Thread(target=self.events, daemon=True).start()

    def rescan(self) -> None:
        """Have scanner() read the bar's layout again.

        One reading is about 115 calls and 8 to 25 ms, or TIMEOUT for each call while the bar is
        busy. On this thread, a panel that follows the pointer would stutter.
        """
        if not self.scanning:
            self.scanning = True
            self.scan_due.set()

    def scanner(self) -> None:
        while True:
            self.scan_due.wait()
            self.scan_due.clear()
            try:
                self.scan()
            finally:
                self.scanning = False

    def hurry(self, tell: bool = False) -> None:
        """Read the pointer now, and at the fast rate for 0.5 s. The UI thread waits for the answer.

        With `tell`, the next reading is posted even if the module is the same.
        """
        self.hurry_until = time.monotonic() + 0.5
        self.tell = self.tell or tell
        self.wake.set()

    # the bar's layout ----------------------------------------------------------
    def classify(self, text: str, glyphs: set) -> tuple[str, str] | None:
        t = text.strip()
        if t.startswith(OWN_MARK):                       # only the panel in quick.local.py is for one
            first = t.strip(OWN_MARK).split()[:1]
            return (first[0], HOVER_WORDS[first[0]]) if first and first[0] in HOVER_WORDS else None
        if not t:
            return None
        if t.startswith(TITLE_MARK):                     # a song's title without PLAYING
            return "PLAYING", "media"
        if t.startswith(CLOCK_MARK):                     # the clock in a format of the user's own
            return "clock", "calendar"
        # The bar pads PAUSED to the width of PLAYING with a zero-width space (bar_text.pango_gap).
        first = t.split()[0].strip("\u200b")
        if first in HOVER_WORDS:
            return first, HOVER_WORDS[first]
        # The clock, as in "Wed 09 Dec 05:46". The words tell it from a recording's "●  0:42".
        if re.search(r"\b\d{1,2}:\d{2}$", t) and re.search(r"[^\W\d_]", t):
            return "clock", "calendar"
        if re.fullmatch(r"\d{1,3}°", t):                 # the CPU temperature
            return "TEMP", "system"
        if first in glyphs:
            return "mode", "display"
        return None

    def call(self, dest: str, path: str, iface: str, method: str, args, rtype: str):
        if self.a11y is None or self.a11y.is_closed():
            session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            addr = session.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", None,
                                     GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, self.TIMEOUT, None).unpack()[0]
            self.a11y = Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
        return self.a11y.call_sync(dest, path, iface, method, args, GLib.VariantType(rtype),
                                   Gio.DBusCallFlags.NO_AUTO_START, self.TIMEOUT, None).unpack()

    def find_bar(self) -> str | None:
        """Return Waybar's name on the accessibility bus, found by its process ID, or None."""
        want = set()
        for p in os.listdir("/proc"):
            if p.isdigit():
                try:
                    if Path(f"/proc/{p}/comm").read_bytes().strip() == b"waybar":
                        want.add(int(p))
                except OSError:
                    pass
        if not want:
            return None
        for name, _path in self.call("org.a11y.atspi.Registry", self.ROOT, self.ACC, "GetChildren", None, "(a(so))")[0]:
            try:
                pid = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)), "(u)")[0]
            except GLib.Error:
                continue
            if pid in want:
                return name
        return None

    SCAN_BACKOFF_S = 30.0     # the longest wait after failed scans

    def scan(self) -> None:
        """Read the bar's layout. After a failure, wait 2 s, then 4, 8 and so on.

        Without the wait, loop() would ask for a scan on each pass, 80 times a second.
        """
        try:
            self._scan()
            self.fails = 0
        except Exception as e:  # noqa: BLE001 - whatever the bus says, the loop goes on
            self.bar = None
            self.fails += 1
            if self.fails == 1:
                print(f"quick: can't read the bar's layout ({e}); trying again, less and less often",
                      file=sys.stderr, flush=True)
        finally:
            self.scanned = time.monotonic()
            self.retry_at = self.scanned + (min(self.SCAN_BACKOFF_S, 2.0 ** self.fails) if self.fails else 0)

    def _scan(self) -> None:
        glyphs = {m.get("glyph", "") for m in (PALETTE.get().get("modes") or {}).values()} - {""}
        if self.bar is None:
            self.roles = {}
            self.bar = self.find_bar()
            if self.bar is None:
                return                                     # no bar yet
        n, acc, comp = self.bar, self.ACC, self.COMP
        win = GLib.Variant("(u)", (self.WINDOW,))
        frames = []
        try:
            for _, fpath in self.call(n, self.ROOT, acc, "GetChildren", None, "(a(so))")[0]:
                _fx, _fy, fw, fh = self.call(n, fpath, comp, "GetExtents", win, "((iiii))")[0]
                spots = []

                def walk(path: str, depth: int = 0, spots: list = spots) -> None:
                    if depth > 14:
                        return
                    # A node's role never changes, so ask only once for each.
                    role = self.roles.get(path)
                    if role is None:
                        role = self.roles[path] = self.call(n, path, acc, "GetRole", None, "(u)")[0]
                    if role == self.LABEL:
                        x, _y, w, _h = self.call(n, path, comp, "GetExtents", win, "((iiii))")[0]
                        if x >= 0 and w > 0:
                            name = self.call(n, path, "org.freedesktop.DBus.Properties", "Get",
                                             GLib.Variant("(ss)", (acc, "Name")), "(v)")[0]
                            c = self.classify(name or "", glyphs)
                            if c:
                                spots.append((x, x + w, c[0], c[1]))
                        return
                    for _, child in self.call(n, path, acc, "GetChildren", None, "(a(so))")[0]:
                        walk(child, depth + 1, spots)
                walk(fpath)
                frames.append((fw, fh, spots))
        except GLib.Error:
            self.bar = None                 # the bar has restarted: find it at the next scan
            return
        self.frames = frames

    def frame(self, lw: float):
        """Return the bar on a monitor this wide. Each monitor has a bar in a window of its own."""
        return min(self.frames, key=lambda f: abs(f[0] - lw)) if self.frames else None

    def lookup(self, lw: float, lx: float):
        fr = self.frame(lw)
        if not fr:
            return None
        for x0, x1, key, panel in fr[2]:
            if x0 <= lx < x1:
                return key, panel, (x0 + x1) / 2, x0, x1
        return None

    def arrived(self, box: tuple, now: float) -> float:
        """Return when the pointer entered a module: where the line between two readings crosses it.

        `box` is (x0, y0, x1, y1) in the layout. The rest starts there. The reading that finds the
        pointer comes up to 150 ms later, and the panel would drop that much too late. Return `now`
        if the pointer was inside at the last reading too, as when a menu closes over the bar.
        """
        if len(self.trail) < 2:
            return now
        (tp, xp, yp), (tn, xn, yn) = self.trail[-2], self.trail[-1]
        x0, y0, x1, y1 = box
        if x0 <= xp < x1 and y0 <= yp < y1:
            return now
        enter = 0.0                                     # where the line enters the box, 0 to 1
        for p, q, lo, hi in ((xp, xn, x0, x1), (yp, yn, y0, y1)):
            if p < lo or p >= hi:
                if q == p:
                    return now
                enter = max(enter, ((lo if p < lo else hi) - p) / (q - p))
        return tp + min(1.0, enter) * (tn - tp)

    # the pointer ----------------------------------------------------------------
    def cursor(self) -> dict:
        if self.fake:
            x, y = Path(self.fake).read_text().split()[:2]
            return {"x": float(x), "y": float(y)}
        return json.loads(hypr("j/cursorpos"))

    @staticmethod
    def dragging() -> bool:
        """Return whether a window is being dragged or the overview is open.

        The pointer then crosses the bar for another reason.
        """
        for mark in (DRAG_MARK, OVERVIEW_MARK):
            try:
                if time.time() - mark.stat().st_mtime < 1.5:
                    return True
            except OSError:
                pass
        return False

    DROP_S = 1.5              # so soon after a window drag, the bar opens nothing

    STILL_S = (2.0, 30.0)     # after this rest, read every 35 ms, then every 150

    @staticmethod
    def locked() -> bool:
        """Return whether the session is locked. False if Hyprland can't say."""
        try:
            return bool(json.loads(hypr("j/locked")).get("locked"))
        except (OSError, ValueError, AttributeError):
            return False

    def look_around(self, now: float) -> None:
        """Read the monitors, and work out whether anyone can see a bar.

        `away`: every screen is off, locked, or has a fullscreen window without the bar on top.
        `asleep`: locked, or every screen off. Panels close then, and SYSTEM's graphs pause.
        """
        raw = json.loads(hypr("j/monitors"))
        self.mons = [logical(m) for m in raw]
        self.mons_at = now
        dark = bool(raw) and all(not m.get("dpmsStatus", True) for m in raw)
        asleep = dark or self.locked()
        covered = {m["name"] for m in raw if m.get("dpmsStatus", True) and self.fullscreen(m)}
        self.peek = self.peeking() & covered if covered else set()
        if covered != self.full:                    # the panels change their layer
            self.full = covered
            GLib.idle_add(lambda: (self.app.over_fullscreen(), False)[1])
        self.away = asleep or (bool(raw) and all(not m.get("dpmsStatus", True) or m["name"] in covered - self.peek
                                                 for m in raw))
        if asleep != self.asleep:
            self.asleep = asleep
            GLib.idle_add(lambda a=asleep: (self.app.on_asleep(a), False)[1])
        # A layer still covers a bar, or it closed before events() listened and the list still had
        # it. The menu does that at login, when it maps its layer once. Without another look, no
        # panel would drop until a menu opened.
        if any(self.covered.values()):
            self.covers_due = True

    @staticmethod
    def peeking() -> set[str]:
        """Return the monitors that show the bar over a fullscreen window (Super+Z).

        `digitalis peek` puts the bar on the overlay layer, which is level 3 in Hyprland's list.
        Panels work there as usual.
        """
        try:
            return {name for name, mon in json.loads(hypr("j/layers")).items()
                    if any(ls.get("namespace") == "waybar" for ls in (mon.get("levels") or {}).get("3", ()))}
        except (OSError, ValueError, AttributeError, TypeError):
            return set()

    def read_covers(self) -> None:
        """Read which layers of COVERS are over which bar. Close the panel if one of CLOSES came.

        Two layers would hold the keyboard otherwise. events() asks for this when one comes or goes.
        """
        self.covers_due = False
        # WORKAROUND(hyprland 0.53, docs/decisions/0030-bar-panels.md): the list still has a layer
        # for a moment after its closelayer event, and nothing follows to correct that. So a layer
        # counts as closed until it opens again. Take `closed` before the list: a layer that closes
        # after that sets covers_due again.
        closed = self.closed
        now = {name: {ls.get("namespace") for lv in (mon.get("levels") or {}).values() for ls in lv}
               & {c.decode() for c in COVERS} - closed for name, mon in json.loads(hypr("j/layers")).items()}
        # At the start the list can still have a menu that has just closed, so nothing on it came.
        came = set().union(*now.values()) - set().union(set(), *self.covered.values()) if self.covers_read else set()
        self.covered, self.covers_read = now, True
        if came & CLOSES:
            GLib.idle_add(lambda: (self.app.close(), False)[1], priority=GLib.PRIORITY_DEFAULT)

    def loop(self) -> None:
        was_in, blocked, was_dragging = False, False, False
        last_xy, still_since = None, 0.0
        while True:
            near = False
            hit = spot = None
            still = 0.0
            try:
                now = time.monotonic()
                if self.covers_due:
                    self.read_covers()
                if now - self.mons_at > (1 if self.away or self.peek else 3):
                    self.look_around(now)
                if self.away:
                    # No bar is visible, so look once a second, or when events() hears of a change.
                    # Also with a panel open, or it would keep the fast rate through the night.
                    was_in = was_dragging = False
                    if self.last is not None:
                        self.last = None
                        GLib.idle_add(lambda: (self.app.on_hover(None), False)[1], priority=GLib.PRIORITY_DEFAULT)
                    self.wake.wait(1.0)
                    self.wake.clear()
                    continue
                drag = self.dragging()
                if drag and not was_dragging:
                    GLib.idle_add(lambda: (self.app.on_drag(), False)[1], priority=GLib.PRIORITY_DEFAULT)
                ended = was_dragging and not drag
                was_dragging = drag
                if ended:
                    self.dropped_at = now
                mons = self.mons
                c = self.cursor()
                self.pos, self.pos_at = (c["x"], c["y"]), now
                self.trail = (*self.trail[-9:], (now, c["x"], c["y"]))     # a new tuple: the UI thread reads it
                if self.pos != last_xy:
                    last_xy, still_since = self.pos, now
                still = now - still_since
                m = next((m for m in mons if m["x"] <= c["x"] < m["x"] + m["lw"]
                          and m["y"] <= c["y"] < m["y"] + m["lh"]), None)
                if m:
                    lx, ly = c["x"] - m["x"], c["y"] - m["y"]
                    fr = self.frame(m["lw"])
                    bar_h = fr[1] if fr else 30
                    self.edge = (m["name"], m["x"], m["y"] + bar_h)
                    inside = 0 <= ly < bar_h
                    near = ly < bar_h + 90
                    # Read the layout every 2 s while the pointer moves on the bar, every 15 s while
                    # it rests there.
                    due = now >= self.retry_at and now - self.scanned > (2.0 if still < 0.5 else 15.0)
                    if inside and not was_in:
                        # A flick into the bar ends a window drag there. That is no hover.
                        blocked = now - self.dropped_at < self.DROP_S or (m["name"] not in self.peek and self.fullscreen(m))
                    elif inside and ended:
                        blocked = True      # dropped on the bar: no panel until it leaves
                        if now - self.scanned > 1.0 and now >= self.retry_at:
                            self.rescan()
                    elif inside and due:
                        self.rescan()
                    elif not self.frames and now >= self.retry_at and now - self.scanned > 5.0:
                        # No layout yet. A panel opened with a key needs it to drop under its module
                        # (Quick.readout).
                        self.rescan()
                    was_in = inside
                    if inside and not blocked and not drag and not self.covered.get(m["name"]):
                        f = self.lookup(m["lw"], lx)
                        if f:
                            hit = (f[0], f[1], f[2], m["name"])
                            spot = (m["x"] + f[3], m["y"], m["x"] + f[4], m["y"] + bar_h)
            except Exception:  # noqa: BLE001 - a hiccup (Hyprland or the bar restarting) is not fatal
                # Keep the last answer. Taken for "off the bar", one slow reading would close the
                # panel under a pointer at rest.
                hit = self.last
            if (hit and hit[:2] + hit[3:]) != (self.last and self.last[:2] + self.last[3:]) or self.tell:
                self.last, self.tell = hit, False
                # At default priority, before the redraws. idle_add's own priority comes after
                # them, and the message could wait through a whole drop.
                since = self.arrived(spot, now) if hit and spot else None
                GLib.idle_add(lambda h=hit, a=since: (self.app.on_hover(h, a), False)[1], priority=GLib.PRIORITY_DEFAULT)
                if hit and now - self.scanned > 0.5 and now >= self.retry_at:
                    # On another module. Modules move when a drawer opens or a readout changes
                    # its width, and an old layout would send the panel to the wrong place.
                    self.rescan()
            # Every 12 ms on the bar, 3 frames at 240 Hz. Less often once the pointer rests.
            hurry = time.monotonic() < self.hurry_until
            if was_in or hurry:
                pause = 0.012 if hurry or still < self.STILL_S[0] else 0.035 if still < self.STILL_S[1] else 0.15
            else:
                pause = 0.035 if (near or self.app.shown) and still < self.STILL_S[1] else 0.15
            if self.wake.wait(pause):
                self.wake.clear()

    @staticmethod
    def fullscreen(m: dict) -> bool:
        """Return whether a fullscreen window covers the monitor's bar.

        A maximised window doesn't. Hyprland's `hasfullscreen` counts it too, so read the mode.
        """
        try:
            # The monitor's workspace, and the special workspace open over it.
            shown = {m.get("activeWorkspace", {}).get("id"), (m.get("specialWorkspace") or {}).get("id") or None} - {None}
            if not any(w.get("id") in shown and w.get("hasfullscreen") for w in json.loads(hypr("j/workspaces"))):
                return False
            return any((c.get("workspace") or {}).get("id") in shown and int(c.get("fullscreen") or 0) >= 2
                       for c in json.loads(hypr("j/clients")))
        except (OSError, ValueError, TypeError):
            return False

    # Games get no nudge. Their window rules (rules.conf) have the same match.
    GAMES = re.compile(r"^(steam_app_[0-9]+|gamescope|.*\.exe)$")

    @classmethod
    def nudge_pointer(cls) -> None:
        """Send the pointer's position again to a window that went fullscreen under it.

        Blocks on Hyprland.
        """
        try:
            w = json.loads(hypr("j/activewindow"))
            if not w.get("fullscreen") or cls.GAMES.match(w.get("class", "")):
                return
            c = json.loads(hypr("j/cursorpos"))
            (wx, wy), (ww, wh) = w["at"], w["size"]
            if wx <= c["x"] < wx + ww and wy <= c["y"] < wy + wh:
                # WORKAROUND(hyprland 0.53, docs/decisions/0030-bar-panels.md): the app gets no new
                # position after the window moved. It comes later, for another reason, and YouTube
                # takes that for a mouse move and shows its controls. This moves nothing, and a
                # cursor that a key press hid stays hidden.
                hypr(f"dispatch movecursor {c['x']} {c['y']}")
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def events(self) -> None:
        """Follow Hyprland's events: layers, workspaces, fullscreen windows and mouse presses."""
        if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or self.fake:
            return
        while True:
            try:
                with contextlib.closing(Events()) as ev:
                    # Nothing is known of what closed before now. Trust the list.
                    self.closed = frozenset()
                    self.covers_due = True
                    while True:
                        lines = ev.lines()
                        closed, came = self.closed, False
                        for ln in lines:
                            kind, _, ns = ln.partition(b">>")
                            if kind in (b"openlayer", b"closelayer") and ns in COVERS:
                                closed = (closed | {ns.decode()}) if kind == b"closelayer" else (closed - {ns.decode()})
                                came = True
                        if came:
                            self.closed = closed                # a new set: loop() reads it
                            self.covers_due = True
                            self.wake.set()
                        if b"custom>>digitalis:press" in lines:     # the left button, from binds.conf
                            self.pressed_at = time.monotonic()
                        if any(ln.startswith(b"workspace>>") for ln in lines):
                            GLib.idle_add(lambda: (self.app.on_workspace(), False)[1])
                        if any(ln.startswith((b"fullscreen>>", b"workspace>>", b"focusedmon>>", b"activespecial>>"))
                               for ln in lines):
                            self.mons_at = 0.0          # look_around(): the bar may be visible again
                            self.wake.set()
                        if b"fullscreen>>1" in lines:
                            # After the fullscreen animation (windowsMove), which takes 320 ms.
                            threading.Timer(0.45, self.nudge_pointer).start()
            except OSError:
                pass
            time.sleep(2)
