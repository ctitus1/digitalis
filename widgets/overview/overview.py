#!/usr/bin/env python3
"""digitalis-overview: this workspace's windows at once, and the workspaces under them, to pick
one (Super+Tab, or three fingers up).

Like Task View: the windows fly out of their places into a grid over a dimmed screen, each with its
app and title; pick one and it flies back as the screen comes back. Along the bottom, each
workspace with windows as a live miniature (this one underlined) and a + for a new one: rest the
pointer on a workspace and the grid shows its windows, click it to go there. Typing searches the
windows of every workspace (each card then says which).

Pointer: hover a window to light it, click to go to it, middle-click or its × to close it, click
the backdrop to go back. Scroll to look through the workspaces. Rearranging, as in GNOME's
overview: drag a window onto a workspace to move it there (onto the + for a new one), or onto
another window of its workspace to swap the two; let go anywhere else and it goes back.
Keys: arrows (or Tab / Shift+Tab) move, Down past the last row goes to the workspaces (Left / Right
show each, Enter goes there, Up comes back), PageUp / PageDown show the previous / next workspace,
Shift+1..0 sends the lit window to that workspace (while a search is typed they type their
characters), Enter goes, Esc or Super+Tab goes back, Delete or Ctrl+W closes the lit window (one
window a press: a held key doesn't repeat), typing searches (Backspace, Esc clears). Three fingers
down on the touchpad goes back too. A workspace switch underneath closes it: a three-finger swipe
sideways, or one a script dispatches (the workspace keys are set aside while it holds the keyboard:
common/modal.py). Named workspaces (`workspace = name:web`) have tiles of their own, after the
numbered ones; scratchpads don't.

Going to a window: the keyboard is let go first (Hyprland ignores focus changes while a layer holds
it, and keys typed as the cards fly home must reach the window), then the window is focused and
the pointer put on it, where it was on the card (focus follows the mouse: a pointer left over
another window would hand focus to that one at its next touch).

Pictures: Hyprland draws each window into memory for us (capture.py, the protocol window sharing
uses), all in one batch on a worker thread, ~30 ms for a few windows. The overview opens once the
windows on screen have theirs (so the first frame matches the screen exactly), or after 150 ms
without them; the rest fade in as they arrive. A window a move or a swap resizes is pictured again
(one batch, once Hyprland has animated it to its new size); until then its old picture is cropped
to the new shape, never stretched. Pictures are dropped when it closes.

Resident (the session starts it hidden): `digitalis overview [toggle|open|close]` talks to it over
RUN/overview.sock. While it is open RUN/overview is kept fresh, so the bar's hover panels hold off.
Signals: SIGUSR2 re-read palette · SIGTERM quit
"""
from __future__ import annotations

import json
import math
import os
import queue
import signal
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)

LAYER_LIB = _env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import modal  # noqa: E402  (a layer holding the keyboard puts Hyprland's binds aside)

try:                                    # GLib 2.80 moved its Unix helpers to GLibUnix; the old names warn
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix  # noqa: E402
    unix_signal_add = GLibUnix.signal_add
except (ValueError, ImportError):
    unix_signal_add = GLib.unix_signal_add

try:                                    # and Gio's to GioUnix
    gi.require_version("GioUnix", "2.0")
    from gi.repository import GioUnix  # noqa: E402
    DesktopAppInfo = GioUnix.DesktopAppInfo
except (ValueError, ImportError):
    DesktopAppInfo = Gio.DesktopAppInfo
import cairo  # noqa: E402  (input regions: see let_go)
gi.require_foreign("cairo")

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "zones"))
import place  # noqa: E402
from capture import ABGR8888, ARGB8888, XBGR8888, XRGB8888, Capture  # noqa: E402

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
STATE = CONF / "digitalis" / "state.json"
RUN = _env.runtime_dir()                # never a guessable name in /tmp
SOCK = RUN / "overview.sock"
MARK = RUN / "overview"

FALLBACK = {"primary": "#f17b00", "primary_fill": "#ff984f", "primary_text": "#ffb687", "on_primary": "#171514",
            "fg": "#f0ece9",
            "fg_dim": "#bfbbb8", "bg": "#171514", "bg_alt": "#1d1b19", "border": "#3a3736",
            "border_strong": "#4a4745", "overlay": "#2b2827", "muted": "#868280",
            "font": "Barlow Semi Condensed", "ui": "Inter", "mono": "JetBrainsMono Nerd Font"}
SKIP = ("digitalis.boot", "digitalis.dropdown")
FORMATS = {ARGB8888: Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, XRGB8888: Gdk.MemoryFormat.B8G8R8X8,
           ABGR8888: Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED, XBGR8888: Gdk.MemoryFormat.R8G8B8X8}

GAP_X, GAP_Y, LABEL = 40, 26, 34          # between cards; the title row under each
EDGE_X, TOP = 72, 78                      # side margins; the search line above the grid
DESK_H, DESK_GAP, DESK_LABEL = 92, 18, 24 # the workspaces strip: tile height, gap, label row
HINTS = 46                                # the hint line along the very bottom
HEARTBEAT = 400                           # ms between touches of RUN/overview while it is open
OPEN, CLOSE, REFLOW, FADE, HOVER = .26, .22, .22, .18, .12   # s, each an ease-out curve
SHOW_WAIT = 0.15                          # s to wait for the on-screen windows' pictures
CLOSE_WAIT = 1.5                          # s a card asked to close stays dim before it counts as refused
REGRAB, RETRY, TRIES = .35, .15, 3        # s: a window a move or swap resized is pictured again REGRAB on
                                          # (Hyprland's windowsMove animation, 320 ms, is over by then), then
                                          # every RETRY while its picture is the wrong shape: TRIES at most
OFF_SHAPE = .02                           # a picture this far off its window's aspect is of an old shape
PEEK = 0.22                               # s resting on a workspace before the grid shows it
DRAG_START = 8                            # px the pointer moves, button down, before a card lifts
DRAG_W, DRAG_H = 300, 220                 # a lifted card shrinks to fit this (the strip stays in view)
SCROLL_GAP = 0.18                         # s between two workspace steps by scrolling (a flick is one)
LIFT, RING = 3, 3                         # px the lit card grows on every side; the gap to its accent frame
CLOSE_BOX, CLOSE_IN = 22, 8               # the lit card's close button, and how far in from its corner
TAN20 = math.tan(math.radians(20))        # the 20° cut of every tab

# The hint line: (key, word, rank). A key sits in a chip and its word follows, dim, as on the
# capture toolbar; when the line is too wide for the screen the highest ranks go first.
HINTS_GRID = (("CLICK", "GO", 1), ("DRAG", "MOVE OR SWAP", 2), ("SHIFT+1–0", "SEND", 5),
              ("DEL", "CLOSE WINDOW", 4), ("SCROLL", "WORKSPACES", 6), ("TYPE", "SEARCH ALL", 3), ("ESC", "CLOSE", 0))
# while a card is in hand, the chips are what it can be dropped on
HINTS_DRAG = (("WORKSPACE", "MOVE THERE", 1), ("+", "NEW WORKSPACE", 3), ("WINDOW", "SWAP", 2), ("ESC", "CANCEL", 0))


def face(family: str, style: str) -> str:
    """A Pango font string. The comma ends the family: without it "Barlow Semi Condensed SemiBold"
    reads as the family "Barlow Semi" at condensed width, which isn't installed, and the text
    comes out in the fallback face."""
    return f"{family}, {style}"


def tell(*cmds: str) -> str:
    """Dispatches to Hyprland from the UI thread: an unreachable or slow Hyprland loses the
    action, not the overview (a handler that raised would leave its state half changed)."""
    try:
        if len(cmds) == 1:
            return place.hypr(cmds[0])
        place.batch(*cmds)
        return "ok"
    except OSError as e:
        print("overview: hyprland:", repr(e), file=sys.stderr, flush=True)
        return ""


def palette() -> dict:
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
    fonts = pal.get("fonts") or {}
    return {**FALLBACK, **m, "font": fonts.get("display") or FALLBACK["font"], "ui": fonts.get("ui") or "Inter",
            "mono": fonts.get("mono") or FALLBACK["mono"]}


def rgba(h: str | None, a: float = 1.0) -> Gdk.RGBA:
    c = Gdk.RGBA()
    if not h or not c.parse(h):
        c.parse("#808080")
    c.alpha = max(0.0, min(1.0, a))
    return c


def rect(x: float, y: float, w: float, h: float) -> Graphene.Rect:
    return Graphene.Rect().init(x, y, max(0.0, w), max(0.0, h))


def rrect(x: float, y: float, w: float, h: float, r: float) -> Gsk.RoundedRect:
    # init_from_rect hands back the struct it filled, borrowed from rr: once rr is gone it is
    # garbage, and a clip made from it clips everything away. Keep and return rr itself
    rr = Gsk.RoundedRect()
    rr.init_from_rect(rect(x, y, w, h), r)
    return rr


def now() -> float:
    return GLib.get_monotonic_time() / 1e6          # the frame clock's time base


def gdk_monitor(name: str) -> Gdk.Monitor | None:
    """GDK's monitor for a Hyprland output name (its connector)."""
    return next((g for g in Gdk.Display.get_default().get_monitors() if g.get_connector() == name), None)


def in_strip(ws: int, name: str) -> bool:
    """A workspace that gets a tile: a numbered one, or a named one (`workspace = name:web`, ids from
    -1337 down). Not a scratchpad ("special:...", ids -99 to -2), nor an invalid id."""
    return ws > 0 or (ws < -99 and not name.startswith("special"))


class Tween:
    """A value (a number or a rect) gliding to a target on an ease-out curve; retargeting starts
    from wherever it is, so nothing jumps. Setting one, or sending it somewhere, calls Tween.wake
    (the overview's kick): the frame tick runs only while something moves."""
    __slots__ = ("a", "b", "t0", "dur")
    wake = None

    def __init__(self, v) -> None:
        self.a = self.b = v
        self.t0, self.dur = 0.0, 0.0

    def to(self, b, dur: float, t: float | None = None, fresh: bool = False) -> None:
        if b == self.b and not fresh:
            return
        t = now() if t is None else t
        self.a, self.b, self.t0, self.dur = self.at(t), b, t, dur
        if Tween.wake is not None:
            Tween.wake()

    def set(self, v) -> None:
        self.a = self.b = v
        self.dur = 0.0
        if Tween.wake is not None:
            Tween.wake()

    def at(self, t: float):
        if self.dur <= 0 or t >= self.t0 + self.dur:
            return self.b
        p = max(0.0, (t - self.t0) / self.dur)
        e = 1 - (1 - p) ** 3
        if isinstance(self.b, tuple):
            return tuple(x + (y - x) * e for x, y in zip(self.a, self.b, strict=False))
        return self.a + (self.b - self.a) * e

    def busy(self, t: float) -> bool:
        return self.dur > 0 and t < self.t0 + self.dur


class Card:
    """One window: where it really is, where the grid puts it, and where it is drawn now."""

    def __init__(self, k: dict, mon: dict, here: bool):
        self.addr = k["address"]
        self.cls = k.get("class") or k.get("initialClass") or ""
        self.title = (k.get("title") or self.cls or "window").strip()
        ws = k.get("workspace") or {}
        self.ws, self.ws_name = ws.get("id", 0), ws.get("name", "")
        self.floating = bool(k.get("floating"))
        self.mon_id = k.get("monitor")
        self.fh = k.get("focusHistoryID", 99)
        self.real = (k["at"][0] - mon["x"], k["at"][1] - mon["y"], k["size"][0], k["size"][1])
        self.here = here
        self.tex: Gdk.Texture | None = None
        self.flip = False
        self.old: tuple | None = None      # (texture, flip) taken before a resize, under the new one as it fades in
        self.redo = 0                      # grabs left to picture it at the size a move or swap gave it
        self.t: tuple | None = None        # where the grid puts it
        self.shown = False                 # in the grid (this workspace's, or a match)
        self.pos = Tween(tuple(self.real))
        self.alpha = Tween(0.0)
        self.lit = Tween(0.0)
        self.pic = Tween(0.0)              # the picture fades in over the placeholder when it comes late
        self.r, self.a, self.hov, self.pic_a = tuple(self.real), 0.0, 0.0, 0.0   # this frame's values
        self.closing = 0.0                 # when we asked it to close (it may refuse)
        self.gone = False                  # it closed: fade out, then drop
        self.away = False                  # sent to a new workspace: out of the grid until resync says which

    def frame(self, t: float) -> bool:
        """This frame's values; True while anything still moves."""
        self.r, self.a, self.hov, self.pic_a = self.pos.at(t), self.alpha.at(t), self.lit.at(t), self.pic.at(t)
        if self.old is not None and self.pic_a >= .999:
            self.old = None                # the new picture is in: the old one goes
        return self.pos.busy(t) or self.alpha.busy(t) or self.lit.busy(t) or self.pic.busy(t)

    def off_shape(self) -> bool:
        """Its picture isn't its window's shape: taken before a move or a swap resized it (or while
        Hyprland was still animating the resize)."""
        if self.tex is None:
            return False
        ta = self.tex.get_width() / max(self.tex.get_height(), 1)
        wa = self.real[2] / max(self.real[3], 1)
        return abs(ta / max(wa, 1e-3) - 1) > OFF_SHAPE

    @property
    def ws_label(self) -> str:
        if self.ws < 0:
            return (self.ws_name.split(":", 1)[-1] or "special")[:7].upper()
        return str(self.ws)


class Desk:
    """A workspace in the strip along the bottom (ws 0: the + for a new one; below 0 a named one)."""

    def __init__(self, ws: int, name: str = ""):
        self.ws, self.new = ws, ws == 0
        self.name = name
        self.current = False
        self.r = (0.0, 0.0, 0.0, 0.0)
        self.pos = Tween(self.r)          # tiles glide when one comes or goes
        self.lit = Tween(0.0)
        self.hov = 0.0

    @property
    def short(self) -> str:
        """Its number, or its name (shortened): what the tile says when the room is tight."""
        if self.new:
            return "NEW"
        return str(self.ws) if self.ws > 0 else (self.name.split(":", 1)[-1] or "?")[:10].upper()

    @property
    def label(self) -> str:
        if self.new:
            return "NEW"
        return f"WORKSPACE {self.ws}" if self.ws > 0 else self.short

    def frame(self, t: float) -> bool:
        self.hov, self.r = self.lit.at(t), self.pos.at(t)
        return self.lit.busy(t) or self.pos.busy(t)


def place_desks(desks: list[Desk], W: float, H: float, t: float | None = None) -> float:
    """The strip's tiles (the screen's shape), centred along the bottom; returns their top. With t,
    tiles already placed glide to their new places."""
    n = max(1, len(desks))
    asp = W / max(H, 1)
    dw = min(DESK_H * asp, (W - 2 * EDGE_X - (n - 1) * DESK_GAP) / n)
    dh = dw / asp
    top = H - HINTS - DESK_LABEL - dh
    x = (W - n * dw - (n - 1) * DESK_GAP) / 2
    placed = t is not None and any(d.r[2] > 0 for d in desks)
    for d in desks:
        goal = (x, top, dw, dh)
        if d.r[2] <= 0 and placed:
            # a tile that joins a strip already up (a window dropped on +) grows from its middle
            # while the others make room, instead of landing full size on top of them
            d.r = (x + dw / 2, top, 0.0, dh)
            d.pos.set(d.r)
            d.pos.to(goal, REFLOW, t)
        elif t is None or d.r[2] <= 0:
            d.pos.set(goal)
            d.r = goal
        else:
            d.pos.to(goal, REFLOW, t)
        x += dw + DESK_GAP
    return top


def arrange(cards: list[Card], W: float, H: float, bottom: float) -> None:
    """Rows of cards, every card the same height, in order, filling the space best (above the
    bottom margin: the workspaces strip and the hints)."""
    n = len(cards)
    if not n:
        return
    aw, ah = W - 2 * EDGE_X, H - TOP - bottom
    asp = [max(.3, min(3.5, c.real[2] / max(1, c.real[3]))) for c in cards]
    best = None
    for rows in range(1, n + 1):
        target = sum(asp) / rows
        split, cur, acc = [], [], 0.0
        for i, a in enumerate(asp):
            left = rows - len(split) - 1
            if cur and acc + a / 2 > target and left > 0 and n - i >= left:
                split.append(cur)
                cur, acc = [], 0.0
            cur.append(i)
            acc += a
        split.append(cur)
        h = min(min((aw - GAP_X * (len(r) - 1)) / sum(asp[i] for i in r) for r in split),
                (ah - GAP_Y * (len(split) - 1)) / len(split) - LABEL, H * .58)
        if h <= 20:
            continue
        score = sum(a * h * h for a in asp) * (0.97 ** len(split))
        if best is None or score > best[0]:
            best = (score, split, h)
    if best is None:
        best = (0, [list(range(n))], 40)
    _, split, h = best
    block = len(split) * (h + LABEL) + (len(split) - 1) * GAP_Y
    y = TOP + (ah - block) / 2
    for r in split:
        widths = [asp[i] * h for i in r]
        x = (W - sum(widths) - GAP_X * (len(r) - 1)) / 2
        for i, w in zip(r, widths, strict=True):
            c = cards[i]
            # never bigger than the window really is (but a sliver of a window still gets a card)
            s = max(.5, min(1.0, c.real[2] / w, c.real[3] / h))
            cw, ch = w * s, h * s
            c.t = (x + (w - cw) / 2, y + (h - ch), cw, ch)
            x += w + GAP_X
        y += h + LABEL + GAP_Y


class View(Gtk.Widget):
    def __init__(self, app: "Overview"):
        super().__init__()
        self.app = app
        self.layouts: dict = {}
        self.icon_cache: dict = {}
        self.warming: list[str] = []
        self.warm_src = 0

    def layout(self, txt: str, font: str, width: float = 0, spacing: float = 0) -> tuple:
        key = (txt, font, int(width), spacing)
        if key not in self.layouts:
            lay = self.create_pango_layout(txt)
            lay.set_font_description(Pango.FontDescription.from_string(font))
            if width:
                lay.set_width(int(width) * Pango.SCALE)
                lay.set_ellipsize(Pango.EllipsizeMode.END)
            if spacing:
                al = Pango.AttrList()
                al.insert(Pango.attr_letter_spacing_new(int(spacing * Pango.SCALE)))
                lay.set_attributes(al)
            ext = lay.get_pixel_extents()[1]
            if len(self.layouts) > 256:
                self.layouts.clear()
            self.layouts[key] = (lay, ext.width, ext.height)
        return self.layouts[key]

    def text(self, s: Gtk.Snapshot, lay, x: float, y: float, color: Gdk.RGBA) -> None:
        s.save()
        s.translate(Graphene.Point().init(x, y))
        s.append_layout(lay, color)
        s.restore()

    def icon(self, cls: str):
        """The app's icon (from its desktop file, or the icon theme), or None."""
        if cls in self.icon_cache:
            return self.icon_cache[cls]
        theme = Gtk.IconTheme.get_for_display(self.get_display())
        gicon = None
        names = [cls, cls.lower(), cls.split(".")[-1].lower()]
        if cls.startswith("digitalis."):
            names.insert(0, "com.mitchellh.ghostty")
        for name in names:
            try:
                info = DesktopAppInfo.new(f"{name}.desktop")
            except TypeError:
                info = None
            if info and info.get_icon():
                gicon = info.get_icon()
                break
        if gicon is None:
            for hits in DesktopAppInfo.search(cls) or []:
                for did in hits:
                    info = DesktopAppInfo.new(did)
                    if info and info.get_icon() and cls.lower() in (info.get_startup_wm_class() or did).lower():
                        gicon = info.get_icon()
                        break
                if gicon:
                    break
        paint = None
        try:
            if gicon is not None:
                paint = theme.lookup_by_gicon(gicon, 32, 2, Gtk.TextDirection.NONE, 0)
            elif any(theme.has_icon(n) for n in names):
                paint = theme.lookup_icon(next(n for n in names if theme.has_icon(n)), None, 32, 2,
                                          Gtk.TextDirection.NONE, 0)
        except (TypeError, GLib.Error):
            paint = None
        self.icon_cache[cls] = paint
        return paint

    def icon_ready(self, cls: str):
        """The icon if it has been looked up; if not, None for this frame while it is looked up
        from idle. The first lookups read the desktop files and the icon theme (~130 ms for a
        handful of apps): a frame of the opening must never pay that."""
        if cls in self.icon_cache:
            return self.icon_cache[cls]
        self.warm([cls])
        return None

    def warm(self, classes) -> None:
        """Look these apps' icons up ahead of the frames that draw them, one per idle turn (below
        the pictures coming in, which the opening waits for)."""
        for cls in classes:
            if cls not in self.icon_cache and cls not in self.warming:
                self.warming.append(cls)
        if self.warming and not self.warm_src:
            self.warm_src = GLib.idle_add(self.warm_one, priority=GLib.PRIORITY_LOW)

    def warm_one(self) -> bool:
        if self.warming:
            self.icon(self.warming.pop(0))
            self.queue_draw()
        if self.warming:
            return True
        self.warm_src = 0
        return False

    @staticmethod
    def cover(s: Gtk.Snapshot, tex: Gdk.Texture, flip: bool, x: float, y: float, w: float, h: float,
              a: float) -> None:
        """tex filling the rect in its own shape: scaled to cover it, centred, the overflow cut off.
        A picture taken before its window was resized is then cropped, never stretched."""
        tw, th = max(tex.get_width(), 1), max(tex.get_height(), 1)
        k = max(w / tw, h / th)
        dw, dh = tw * k, th * k
        cut = dw - w > .5 or dh - h > .5          # the same shape (the usual case): no clip to push
        if cut:
            s.push_clip(rect(x, y, w, h))
        if a < .999:
            s.push_opacity(a)
        if flip:
            s.save()
            s.translate(Graphene.Point().init(0, 2 * y + h))
            s.scale(1, -1)
        s.append_scaled_texture(tex, Gsk.ScalingFilter.TRILINEAR, rect(x + (w - dw) / 2, y + (h - dh) / 2, dw, dh))
        if flip:
            s.restore()
        if a < .999:
            s.pop()
        if cut:
            s.pop()

    def picture(self, s: Gtk.Snapshot, c: Card, x: float, y: float, w: float, h: float) -> None:
        """c's picture in the rect (c.tex is there); one taken again after a resize fades in over
        the one before it."""
        if c.old is not None and c.pic_a < .999:
            self.cover(s, *c.old, x, y, w, h, 1.0)
        if c.pic_a > .004:
            self.cover(s, c.tex, c.flip, x, y, w, h, c.pic_a)

    def body(self, s: Gtk.Snapshot, c: Card, x: float, y: float, w: float, h: float, p: dict) -> None:
        """A card's face: its picture, or its app's icon while the picture is on its way."""
        s.push_rounded_clip(rrect(x, y, w, h, 3))
        s.append_color(rgba(p["bg_alt"], 1), rect(x, y, w, h))
        # under the picture, or under the one before it while a new one fades in: not needed
        ic = self.icon_ready(c.cls) if c.tex is None or (c.pic_a < .999 and c.old is None) else None
        if ic is not None:
            z = min(64, w * .3, h * .3)
            s.save()
            s.translate(Graphene.Point().init(x + (w - z) / 2, y + (h - z) / 2))
            ic.snapshot(s, z, z)
            s.restore()
        if c.tex is not None:
            self.picture(s, c, x, y, w, h)
        s.pop()

    @staticmethod
    def outline(s: Gtk.Snapshot, x: float, y: float, w: float, h: float, t: float, c: Gdk.RGBA, r: float = 0) -> None:
        """A frame t thick just inside the rect, its corners rounded by r."""
        s.append_border(rrect(x, y, w, h, r), [t, t, t, t], [c, c, c, c])

    @staticmethod
    def tab(s: Gtk.Snapshot, x: float, y: float, w: float, h: float, c: Gdk.RGBA) -> float:
        """The mode's slanted tab, as on the panels: a bar whose right end is cut at 20°. Returns
        how far the cut reaches past w."""
        sl = h * TAN20
        pb = Gsk.PathBuilder.new()
        pb.move_to(x, y)
        pb.line_to(x + w + sl, y)
        pb.line_to(x + w, y + h)
        pb.line_to(x, y + h)
        pb.close()
        s.append_fill(pb.to_path(), Gsk.FillRule.WINDING, c)
        return sl

    def hint_line(self, s: Gtk.Snapshot, p: dict, entries: tuple, W: float, mid: float, a: float) -> None:
        """Keys in chips, each followed by its word, centred on W at height mid: the capture
        toolbar's hints. Entries that don't fit the width are left out, the highest rank first."""
        kf, wf = face(p["mono"], "8.5"), face(p["font"], "SemiBold 9.5")
        pad, gap, between, ch = 5, 6, 18, 18

        def measure(es: list) -> list:
            out, x = [], 0.0
            for key, word, _rank in es:
                kl = self.layout(key, kf)
                wl = self.layout(word, wf, spacing=1.5)
                kw = kl[1] + 2 * pad
                out.append((x, kl, kw, wl))
                x += kw + gap + wl[1] + between
            return out + [x - between]

        es = list(entries)
        placed = measure(es)
        while placed[-1] > W - 2 * EDGE_X and len(es) > 1:
            es.remove(max(es, key=lambda e: e[2]))
            placed = measure(es)
        x0 = (W - placed[-1]) / 2
        for x, kl, kw, wl in placed[:-1]:
            x += x0
            self.outline(s, x, mid - ch / 2, kw, ch, 1, rgba(p["border_strong"], a), 2)
            self.text(s, kl[0], x + pad, mid - kl[2] / 2, rgba(p["fg_dim"], a))
            # the word in fg_dim, as on the capture toolbar and the menus' foot: muted is for
            # placeholders and what is off, never for something to read
            self.text(s, wl[0], x + kw + gap, mid - wl[2] / 2, rgba(p["fg_dim"], a))

    def strip(self, s: Gtk.Snapshot, p: dict, lab: float) -> None:
        """The workspaces along the bottom: each a miniature of its windows where they are. One cue
        a state: the workspace on screen is underlined, the one the grid shows has its name in full
        brightness, and the one the pointer or the keys are on has the accent frame."""
        app = self.app
        acc, disp, ui = p["primary"], p["font"], p["ui"]
        tgt = app.drag["target"] if app.drag else None
        font = face(disp, "SemiBold 10.5")
        # the names in full only where every tile has the room (ten workspaces on a small screen
        # run into each other): then the number alone, on all of them
        room = app.desks[0].pos.b[2] + DESK_GAP - 12      # where the tiles are going: no flip mid-glide
        short = max((self.layout(d.label, font, spacing=1.6)[1] for d in app.desks if not d.new), default=0) > room
        s.push_opacity(lab)
        rise = 10 * (1 - lab)
        for d in app.desks:
            x, y, w, h = d.r
            if w < 7:                          # a joining tile, just born: too thin for its 3 px corners
                continue
            y += rise
            viewing = not d.new and not app.filter and d.ws == app.view_ws
            s.push_rounded_clip(rrect(x, y, w, h, 3))
            s.append_color(rgba(p["bg_alt"], .97), rect(x, y, w, h))
            if d.new:
                pl, pw, ph = self.layout("+", face(ui, "Light 24"))
                self.text(s, pl, x + (w - pw) / 2, y + (h - ph) / 2, rgba(p["fg_dim"]))
            else:
                sc = w / max(app.mon["lw"], 1)
                for c in app.desk_cards(d.ws):
                    rx, ry, rw, rh = c.real
                    wx, wy, ww, wh = x + rx * sc, y + ry * sc, max(1.0, rw * sc), max(1.0, rh * sc)
                    s.append_color(rgba(p["overlay"]), rect(wx, wy, ww, wh))
                    if c.tex is not None:
                        self.picture(s, c, wx, wy, ww, wh)
                    self.outline(s, wx, wy, ww, wh, 1, rgba(p["border"], .9))
            if d is tgt:
                # dropping here moves the card in: the tint goes over the windows already there
                s.append_color(rgba(p.get("primary_soft") or p["overlay"], .55 * d.hov), rect(x, y, w, h))
            s.pop()
            self.outline(s, x, y, w, h, 1, rgba(p["border"]), 3)
            if d.hov > .01:
                g = RING
                self.outline(s, x - g, y - g, w + 2 * g, h + 2 * g, 2, rgba(acc, .95 * d.hov), 3 + g)
            if d.current:
                s.append_color(rgba(acc), rect(x + w * .3, y + h + 5, w * .4, 2))
            if d is tgt:
                names = ("NEW WORKSPACE", "NEW") if d.new else (f"MOVE TO {d.short}", f"TO {d.short}")
            else:
                names = ("NEW", "NEW") if d.new else (d.label, d.short)
            label = names[1] if short or self.layout(names[0], font, spacing=1.6)[1] > room else names[0]
            ll, lw, lh = self.layout(label, font, spacing=1.6)
            grown = min(1.0, w / max(d.pos.b[2], 1.0)) ** 2      # a joining tile's name comes in as it grows
            # the drop target's name in the accent's text colour (primary itself is for lines)
            self.text(s, ll, x + (w - lw) / 2, y + h + 10,
                      rgba(p["primary_text"] if d is tgt else p["fg"] if viewing else p["fg_dim"], grown))
        s.pop()

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        app = self.app
        p = app.pal
        W, H = self.get_width(), self.get_height()
        bg = app.bg
        if bg > .002:
            s.append_color(rgba(p["bg"], .965 * bg), rect(0, 0, W, H))
        lab = app.lab
        ui, disp = p["ui"], p["font"]
        acc = p["primary"]
        sel = app.sel if app.dsel is None else None     # with the keys on the workspaces, no card is the lit one
        if lab > .01 and app.desks and app.mon:
            self.strip(s, p, lab)
        drag = app.drag
        dc = drag["card"] if drag else None
        tgt = drag["target"] if drag else None
        for c in app.draw_order():
            if c.r is None or c.a < .004:
                continue
            if c is dc:
                # the slot it was lifted from
                if c.t is not None and lab > .01:
                    sx, sy, sw, sh = c.t
                    s.append_color(rgba(p["bg_alt"], .45 * lab), rect(sx, sy, sw, sh))
                    self.outline(s, sx, sy, sw, sh, 1, rgba(p["border_strong"], .7 * lab), 3)
                continue
            x0, y0, w0, h0 = c.r
            a = c.a * (0.45 if c.closing and not c.gone else 1.0)
            # depth: every card casts a soft shadow, and the lit one lifts toward you (by the same
            # few pixels whatever its size: its frame then always clears the title under it)
            x, y, w, h = app.lifted(c)
            if lab > .01:
                s.append_outset_shadow(rrect(x, y, w, h, 3), rgba("#000000", (.30 + .25 * c.hov) * a * lab),
                                       0, 3 + 6 * c.hov, 0, 12 + 16 * c.hov)
            if c.hov > .01 and lab > .01:
                # lit: an accent frame just outside the picture
                g = RING
                self.outline(s, x - g, y - g, w + 2 * g, h + 2 * g, 2, rgba(acc, .95 * c.hov * lab * a), 3 + g)
            if a < .999:
                s.push_opacity(a)
            self.body(s, c, x, y, w, h, p)
            if lab > .01:
                # a hairline frame, fading in with the grid
                self.outline(s, x, y, w, h, 1, rgba(p["border_strong"], lab * .9), 3)
                if c is tgt:
                    # dropping here swaps the two: the card tinted, SWAP on the mode's tab along
                    # its top (the middle is under the card in hand)
                    s.push_rounded_clip(rrect(x, y, w, h, 3))
                    s.append_color(rgba(p.get("primary_soft") or p["overlay"], .45 * c.hov), rect(x, y, w, h))
                    s.pop()
                    sl, sw, sh = self.layout("SWAP", face(disp, "SemiBold 11.5"), spacing=2.5)
                    bw, bh = sw + 28, 28
                    cut = bh * TAN20
                    bx, by = x + (w - bw - cut) / 2, y + 16
                    self.tab(s, bx, by, bw, bh, rgba(p["primary_fill"], c.hov))
                    self.text(s, sl, bx + 14 + cut / 2, by + (bh - sh) / 2, rgba(p["on_primary"], c.hov))
                # the close button (shown on the lit card): a small square, two strokes
                if c is sel and c.hov > .05 and app.pointer and drag is None:
                    bx, by, bs = app.close_box(c)
                    hot = app.over_close
                    ba = c.hov * lab
                    s.push_rounded_clip(rrect(bx, by, bs, bs, 3))
                    s.append_color(rgba(acc if hot else p["overlay"], .96 * ba), rect(bx, by, bs, bs))
                    s.pop()
                    self.outline(s, bx, by, bs, bs, 1, rgba(acc if hot else p["border_strong"], ba), 3)
                    s.save()
                    s.translate(Graphene.Point().init(bx + bs / 2, by + bs / 2))
                    s.rotate(45)
                    ink = rgba(p["on_primary"] if hot else p["fg"], ba)
                    s.append_color(ink, rect(-5.5, -.75, 11, 1.5))
                    s.append_color(ink, rect(-.75, -5.5, 1.5, 11))
                    s.restore()
                # the label (under the card as it sits, not as it lifts): its workspace when the grid
                # mixes them, icon, title
                ly = y0 + h0 + 9
                tx = x0
                if app.filter or c.ws != app.view_ws:
                    wl, ww, wh = self.layout(c.ws_label, face(disp, "SemiBold 10"), spacing=1.2)
                    chip_w = max(18, ww + 10)
                    s.append_color(rgba(p["bg_alt"], lab), rect(tx, ly, chip_w, 18))
                    self.outline(s, tx, ly, chip_w, 18, 1, rgba(p["border"], lab * .9), 2)
                    self.text(s, wl, tx + (chip_w - ww) / 2, ly + (18 - wh) / 2, rgba(p["fg_dim"], lab))
                    tx += chip_w + 8
                ic = self.icon_ready(c.cls)
                if ic is not None:
                    s.save()
                    s.translate(Graphene.Point().init(tx, ly + 1))
                    ic.snapshot(s, 16, 16)
                    s.restore()
                    tx += 22
                # the title is laid out for the width the card is going to, not the one it has
                # this frame: one layout a card, not one a frame of every flight
                room = (c.t[2] if c.t is not None else w0) - (tx - x0)
                if room > 24:
                    tl, tw, th = self.layout(c.title, face(ui, f"{'SemiBold' if c is sel else 'Regular'} 10.5"), room)
                    self.text(s, tl, tx, ly + (18 - th) / 2,
                              rgba(p["fg"] if c is sel else p["fg_dim"], lab))
            if a < .999:
                s.pop()
        if drag is not None:
            # the card in hand, over everything
            x, y, w, h = app.drag_rect(now())
            s.append_outset_shadow(rrect(x, y, w, h, 4), rgba("#000000", .55), 0, 14, 0, 34)
            s.push_opacity(.82 if tgt is not None else .97)       # over a target, it shows through
            self.body(s, dc, x, y, w, h, p)
            self.outline(s, x, y, w, h, 1, rgba(acc, .9), 3)
            s.pop()
        if lab > .01:
            if app.filter:
                fl, fw, fh = self.layout(app.filter, face(ui, "SemiBold 15"))
                kl, kw, kh = self.layout("SEARCH", face(disp, "SemiBold 11"), spacing=2.2)
                bw = kw + fw + 38
                bx, by = (W - bw) / 2, 26
                s.append_color(rgba(p["bg_alt"], .95 * lab), rect(bx, by, bw, 32))
                s.append_color(rgba(acc, lab), rect(bx, by + 30, bw, 2))
                self.text(s, kl, bx + 12, by + (32 - kh) / 2, rgba(p["fg_dim"], lab))
                self.text(s, fl, bx + 26 + kw, by + (32 - fh) / 2, rgba(p["fg"], lab))
            if not app.visible_cards():
                # as the panels' empty states: a sentence, and a dim hint under it
                if app.filter:
                    txt, sub = "No match", "Esc clears the search"
                else:
                    txt = "No windows here" if app.view_ws == app.cur else f"Workspace {app.ws_title(app.view_ws)} is empty"
                    sub = "Pick a workspace below"
                el, ew, eh = self.layout(txt, face(ui, "Regular 15"))
                hl, hw, hh = self.layout(sub, face(ui, "Regular 11"))
                ey = (TOP + H - app.grid_bottom - (eh + 6 + hh)) / 2
                self.text(s, el, (W - ew) / 2, ey, rgba(p["fg_dim"], lab))
                self.text(s, hl, (W - hw) / 2, ey + eh + 6, rgba(p["fg_dim"], lab))
            if drag is not None:
                hints = HINTS_DRAG
            elif app.filter:
                # Esc empties the search first, and Shift+digits type their characters
                hints = tuple(e for e in HINTS_GRID[:-1] if e[1] != "SEND") + (("ESC", "CLEAR", 0),)
            else:
                hints = HINTS_GRID
            self.hint_line(s, p, hints, W, H - HINTS / 2, lab)


class Overview(Gtk.Application):
    def __init__(self, show: bool):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.show_at_start = show
        self.pal = palette()
        self.state = "hidden"                 # hidden | waiting | open | closing
        self.gen = 0
        self.cards: list[Card] = []
        self.sel: Card | None = None
        self.pointer = False                  # the lit card was lit by the pointer (not the keys)
        self.over_close = False
        self.press: tuple | None = None
        self.filter = ""
        self.mon: dict | None = None
        self.bgt, self.labt = Tween(0.0), Tween(0.0)     # the backdrop; labels, frames and hints
        self.bg = self.lab = 0.0
        self.pending: set[str] = set()
        self.cur: int | None = None           # the workspace on screen when it opened
        self.ws_names: dict[int, str] = {}    # named workspaces' names, by id (dispatchers take the name)
        self.spec: int | None = None          # ... and the special workspace shown over it
        self.view_ws: int | None = None       # the workspace the grid shows
        self.desks: list[Desk] = []
        self.hdesk: Desk | None = None        # the workspace under the pointer
        self.dsel: Desk | None = None         # the workspace the keys are on (Down from the grid)
        self.peek_src = 0
        self.grid_bottom = 200.0
        self.ptr: tuple | None = None         # the pointer, over the overview
        self.act = ""                         # the window focused when it opened
        self.newest: str | None = None        # a window opened on this workspace while it was up
        self.target: str | None = None        # the window to end up focused
        self.target_float = False
        self.carry: tuple | None = None       # where the pointer goes for it
        self.drag: dict | None = None         # a card lifted off the grid (see lift)
        self.scroll_acc, self.scrolled = 0.0, 0.0
        self.held: set[int] = set()           # keys that are down (a press of one of them is a repeat)
        self.want_ws = None                   # the workspace to end up on, closing ("new": an empty one)
        self.close_t0 = 0.0
        self.jobs: queue.Queue = queue.Queue()
        self.regrab_src = 0                   # the timer for pictures taken again after a resize
        self.mark_src = 0                     # the heartbeat that keeps RUN/overview fresh while open
        self.layer = False
        self.connect("activate", self.build)

    # ui ---------------------------------------------------------------------
    def build(self, _app) -> None:
        self.hold()
        css = Gtk.CssProvider()
        css.load_from_string("window.overview { background: transparent; }")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        # without layer surfaces it would be a tiled window beside the user's, holding the keyboard
        # (modal's submap on, the binds set aside): it doesn't run at all, and says why
        self.layer = bool(LAYER_LIB and LayerShell is not None and LayerShell.is_supported())
        if not self.layer:
            print("overview: no layer surfaces here (gtk4-layer-shell missing, or the compositor lacks "
                  "wlr-layer-shell): not starting", file=sys.stderr, flush=True)
            self.quit()
            return
        win = Gtk.Window(application=self)
        win.add_css_class("overview")
        win.set_decorated(False)
        LayerShell.init_for_window(win)
        LayerShell.set_namespace(win, "digitalis-overview")
        LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
        for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
            LayerShell.set_anchor(win, edge, True)
        LayerShell.set_exclusive_zone(win, -1)
        modal.keyboard(win, LayerShell.KeyboardMode.NONE)
        self.view = View(self)
        self.view.set_hexpand(True)
        self.view.set_vexpand(True)
        win.set_child(self.view)
        self.win = win

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.on_motion)
        motion.connect("leave", lambda *_: self.on_motion(None, -1, -1))
        self.view.add_controller(motion)
        # one gesture for clicks and drags: a click is a drag that never went anywhere (a click
        # gesture gives up on its release once the pointer has moved)
        click = Gtk.GestureDrag()
        click.set_button(0)
        click.connect("drag-begin", self.on_press)
        click.connect("drag-end", self.on_release)
        click.connect("cancel", lambda *_: self.cancel_drag())
        self.view.add_controller(click)
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self.on_scroll)
        self.view.add_controller(scroll)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        keys.connect("key-released", lambda _c, _kv, code, _m: self.held.discard(code))
        win.add_controller(keys)
        # the animation's tick runs only while something moves (kick adds it, on_tick ends it): left
        # on, GTK's frame clock called it every frame, 240 a second here, with nothing to do
        self.tick_id = 0
        Tween.wake = self.kick

        RUN.mkdir(parents=True, exist_ok=True)
        (RUN / "overview.pid").write_text(str(os.getpid()))
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, self.on_reload)
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (self.quit(), False)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (self.quit(), False)[1])
        threading.Thread(target=self.serve, daemon=True).start()
        threading.Thread(target=self.grabber, daemon=True).start()
        threading.Thread(target=self.events, daemon=True).start()
        if self.show_at_start:
            GLib.idle_add(lambda: (self.open(), False)[1])
        else:
            GLib.idle_add(self.warm_icons)

    def warm_icons(self) -> bool:
        """At the start, hidden: the icons of the windows that are open now, so the first opening
        finds the desktop files and the icon theme already read."""
        self.view.warm(dict.fromkeys(k.get("class") or k.get("initialClass") or ""
                                     for k in place.hj("clients") or [] if isinstance(k, dict)))
        return False

    def on_reload(self) -> bool:
        self.pal = palette()
        self.view.layouts.clear()
        self.view.queue_draw()
        return True

    def quit(self) -> None:  # noqa: D401
        if not self.layer:
            super().quit()                    # never started: nothing of ours to remove
            return
        for f in (RUN / "overview.pid", SOCK, MARK):
            try:
                f.unlink()
            except OSError:
                pass
        super().quit()

    # commands -----------------------------------------------------------------
    def serve(self) -> None:
        try:
            SOCK.unlink()
        except OSError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(SOCK))
        srv.listen(4)
        while True:
            conn, _ = srv.accept()
            with conn:
                conn.settimeout(0.5)
                try:
                    msg = conn.recv(64).decode(errors="replace").strip()
                except OSError:
                    continue
            GLib.idle_add(lambda m=msg: (self.command(m), False)[1])

    def command(self, msg: str) -> None:
        if msg == "toggle":
            if self.state in ("open", "waiting"):
                self.leave(None)
            else:
                self.open()
        elif msg == "open":
            self.open()
        elif msg == "close":
            self.leave(None)

    # pictures -------------------------------------------------------------------
    def grabber(self) -> None:
        """Worker: a batch of window addresses in, a texture per window back on the UI thread."""
        cap = None
        while True:
            gen, addrs = self.jobs.get()
            if gen != self.gen:
                continue
            try:
                if cap is None:
                    cap = Capture()

                def got(addr, pic, gen=gen):
                    tex = None
                    if pic is not None:
                        try:
                            data = pic.data if isinstance(pic.data, GLib.Bytes) else GLib.Bytes.new(pic.data)
                            tex = Gdk.MemoryTexture.new(pic.width, pic.height, FORMATS[pic.fmt], data, pic.stride)
                        except (GLib.Error, KeyError, TypeError):
                            tex = None
                    GLib.idle_add(self.on_pic, gen, addr, tex, bool(pic and pic.flipped))
                cap.grab_many(addrs, got, wrap=self.mapped)
            except Exception as e:                # noqa: BLE001 (whatever it was, the thread lives on)
                # a new connection next time; this batch's cards keep their icons. Before, anything
                # but these three errors ended the thread, and every overview after had no pictures
                print("overview: capture:", repr(e), file=sys.stderr, flush=True)
                if cap:
                    cap.close()
                cap = None
                for a in addrs:
                    GLib.idle_add(self.on_pic, gen, a, None, False)

    @staticmethod
    def mapped(fd: int, _size: int) -> GLib.Bytes:
        """The buffer Hyprland drew a window into, as the texture's memory: mapped, never copied
        (a full-screen window is 16 MB, and reading it out and wrapping it copied it twice)."""
        return GLib.MappedFile.new_from_fd(fd, False).get_bytes()

    def on_pic(self, gen: int, addr: str, tex, flip: bool) -> bool:
        if gen != self.gen:
            return False
        c = next((c for c in self.cards if c.addr == addr), None)
        if c and tex is not None:
            if self.state == "waiting":
                c.pic.set(1.0)
            elif c.tex is not None:
                # taken again after a resize: it fades in over the one before
                c.old = (c.tex, c.flip)
                c.pic.set(0.0)
                c.pic.to(1.0, FADE)
            else:
                c.pic.to(1.0, FADE)
            c.tex, c.flip = tex, flip
        if c and c.redo:
            if tex is not None and not c.off_shape():
                c.redo = 0
            else:
                self.regrab_later(RETRY)      # caught mid-animation (or it failed): once more
        self.pending.discard(addr)
        if self.state == "waiting" and not self.pending:
            self.show()
        self.view.queue_draw()
        return False

    def regrab_later(self, wait: float) -> None:
        """The cards a move or swap resized pictured again, in one batch, wait s from now (one
        timer for them all: a request while one is set rides with it)."""
        if not self.regrab_src:
            self.regrab_src = GLib.timeout_add(int(wait * 1000), self.regrab)

    def regrab(self) -> bool:
        self.regrab_src = 0
        if self.state != "open":
            return False                       # closing: the cards fly home with what they have
        redo = [c for c in self.cards if c.redo and not c.gone]
        for c in redo:
            c.redo -= 1
        if redo:
            self.jobs.put((self.gen, [c.addr for c in redo]))
        return False

    # opening ----------------------------------------------------------------------
    def read(self) -> tuple | None:
        clients, mons = place.hj("clients"), place.hj("monitors")
        if clients is None or not mons:
            return None
        mon = next((m for m in mons if m.get("focused")), mons[0])
        place.logical(mon)
        gm = mon["gm"] = gdk_monitor(mon["name"])
        if gm is not None:
            # the exact logical size (xdg-output): Hyprland's JSON gives the scale to two decimals,
            # and 2560 px at "1.33" is 1924.8 logical px of a screen 1920 wide (the grid off centre)
            geo = gm.get_geometry()
            mon["lw"], mon["lh"] = geo.width, geo.height
        aws = mon.get("activeWorkspace") or {}
        cur = aws.get("id")
        if isinstance(cur, int) and cur < 0:
            self.ws_names[cur] = aws.get("name", "")
        spec = (mon.get("specialWorkspace") or {}).get("id") or None
        act = (place.hj("activewindow") or {}).get("address", "")
        cards = []
        for k in clients:
            if not k.get("mapped", True) or k.get("hidden"):
                continue
            if k.get("class") in SKIP or not (k.get("class") or k.get("title")):
                continue
            ws = (k.get("workspace") or {}).get("id")
            here = k.get("monitor") == mon["id"] and (ws in (cur, spec) or bool(k.get("pinned")))
            c = Card(k, mon, here)
            if c.ws < 0:
                self.ws_names[c.ws] = c.ws_name
            cards.append(c)
        H = mon["lh"]

        def spot(c: Card) -> tuple:
            return c.real[1] + c.real[3] / 2 > H * .55, c.real[0]      # reading order: top, then bottom
        on = sorted((c for c in cards if c.here), key=spot)
        off = sorted((c for c in cards if not c.here), key=lambda c: (c.ws < 0, abs(c.ws), spot(c)))
        return on + off, mon, act, cur, spec

    def open(self) -> None:
        if self.state in ("open", "waiting"):
            return
        if self.state == "closing":
            self.hide()
        got = self.read()
        if got is None:
            return
        cards, mon, act, cur, spec = got
        self.gen += 1
        gen = self.gen
        self.cards, self.mon, self.filter = cards, mon, ""
        self.cur, self.spec, self.view_ws = cur, spec, cur
        self.act, self.newest, self.target, self.carry = act, None, None, None
        self.want_ws = None
        self.desks, self.hdesk, self.dsel, self.ptr = [], None, None, None
        self.stop_peek()
        self.refresh_desks()
        for c in cards:
            c.shown = self.in_grid(c)
        shown = [c for c in cards if c.shown]
        arrange(shown, mon["lw"], mon["lh"], self.grid_bottom)
        self.sel = next((c for c in shown if c.addr == act), min(shown, key=lambda c: c.fh) if shown else None)
        self.pointer = self.over_close = False
        self.press = None
        self.held.clear()
        self.view.warm(dict.fromkeys(c.cls for c in cards))
        self.pending = {c.addr for c in shown}
        if cards:
            self.jobs.put((gen, [c.addr for c in cards]))     # this workspace's first: the order they're in
        self.state = "waiting"
        if mon.get("gm") is not None:
            LayerShell.set_monitor(self.win, mon["gm"])
        if not self.pending:
            self.show()
        else:
            GLib.timeout_add(int(SHOW_WAIT * 1000), lambda: (self.show() if gen == self.gen else None, False)[1])

    def refresh_desks(self) -> None:
        """The strip: this monitor's workspaces with windows (and this one), the numbered ones, then
        the named ones, then the +."""
        mon = self.mon
        ids = {c.ws for c in self.cards
               if not c.gone and not c.away and in_strip(c.ws, c.ws_name) and c.mon_id == mon["id"]}
        if isinstance(self.cur, int) and in_strip(self.cur, self.ws_names.get(self.cur, "")):
            ids.add(self.cur)
        old = {d.ws: d for d in self.desks}
        self.desks = [old.get(i) or Desk(i, self.ws_names.get(i, "")) for i in sorted(ids, key=lambda i: (i < 0, abs(i)))]
        self.desks.append(old.get(0) or Desk(0))
        for d in self.desks:
            d.current = d.ws == self.cur
        if self.hdesk not in self.desks:
            self.hdesk = None
        if self.dsel not in self.desks:
            self.dsel = None
        top = place_desks(self.desks, mon["lw"], mon["lh"], now() if self.state == "open" else None)
        self.grid_bottom = mon["lh"] - top + 30

    def ws_ref(self, ws) -> str:
        """A workspace as Hyprland's dispatchers take it: its number, "empty", or name:NAME for a
        named one (a negative number there reads as a step back from this one)."""
        if isinstance(ws, int) and ws < 0 and self.ws_names.get(ws):
            return "name:" + self.ws_names[ws]
        return str(ws)

    def ws_title(self, ws) -> str:
        """A workspace for a sentence: its number, or its name."""
        if isinstance(ws, int) and ws < 0:
            return self.ws_names.get(ws, "").split(":", 1)[-1] or str(ws)
        return str(ws)

    def in_grid(self, c: Card) -> bool:
        """The grid shows the workspace being looked at, or, while searching, every match."""
        if c.gone or c.away:
            return False
        if self.filter:
            want = self.filter.lower()
            return want in c.title.lower() or want in c.cls.lower() or want == c.ws_label.lower()
        if self.view_ws == self.cur:
            return c.here
        return c.ws == self.view_ws

    def desk_cards(self, ws: int) -> list[Card]:
        """A workspace's windows as they are stacked: tiled, then floating, the latest on top."""
        return sorted((c for c in self.cards if c.ws == ws and not c.gone and not c.away),
                      key=lambda c: (c.floating, -c.fh))

    @staticmethod
    def shrunk(t: tuple, k: float = .92) -> tuple:
        x, y, w, h = t
        return (x + w * (1 - k) / 2, y + h * (1 - k) / 2, w * k, h * k)

    def show(self) -> None:
        if self.state != "waiting":
            return
        t = now()
        for c in self.cards:
            c.lit.set(1.0 if c is self.sel else 0.0)
            if not c.shown:
                c.alpha.set(0.0)
                c.pic.set(1.0 if c.tex is not None else 0.0)
                c.frame(t)
                continue
            if c.here and c.tex is not None:
                # it stands in for the window: from exactly where the window is, out to the grid
                c.pos.set(tuple(c.real))
                c.alpha.set(1.0)
                c.pos.to(c.t, OPEN, t)
            else:
                # no picture in time, or another workspace: it grows in where it goes
                c.pos.set(self.shrunk(c.t))
                c.alpha.set(0.0)
                c.pos.to(c.t, OPEN, t)
                c.alpha.to(1.0, FADE, t + (.05 if c.here else .03))
            c.pic.set(1.0 if c.tex is not None else 0.0)
            c.frame(t)
        for d in self.desks:
            d.lit.set(0.0)
            d.frame(t)
        self.bgt.set(0.0)
        self.bgt.to(1.0, OPEN * .8, t)
        self.labt.set(0.0)
        self.labt.to(1.0, OPEN, t + OPEN * .35)
        self.bg = self.lab = 0.0
        self.state = "open"
        self.mark()
        if not self.mark_src:
            self.mark_src = GLib.timeout_add(HEARTBEAT, self.heartbeat)
        modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
        self.win.set_visible(True)
        self.set_input(True)                 # leaving made it see-through (let_go)
        self.kick()
        self.view.queue_draw()

    def mark(self) -> None:
        try:
            MARK.touch()
        except OSError:
            pass

    def heartbeat(self) -> bool:
        """RUN/overview kept fresh while it is open (the bar's hover panels hold off meanwhile): a
        timer of its own, not the frame tick, which stops when nothing moves."""
        if self.state != "open":
            self.mark_src = 0
            return False
        self.mark()
        return True

    def kick(self) -> None:
        """Something started to move (Tween.wake): the frame tick runs again until it is still."""
        if self.state in ("open", "closing") and not self.tick_id:
            self.tick_id = self.view.add_tick_callback(self.on_tick)

    # closing ----------------------------------------------------------------------
    def leave(self, card: Card | None, switch=None, fade: bool = False) -> None:
        """Close the overview: back where we were, to card's window, or to workspace switch (a
        number, or "new" for an empty one). fade: everything just fades (the screen changed under
        it). Cards bound for what will be on screen fly home; the rest fade."""
        if self.state == "waiting":
            self.gen += 1
            self.state = "hidden"
            self.cards = []
            return
        if self.state != "open":
            return
        if self.drag is not None:
            self.cancel_drag()
        self.state = "closing"
        self.stop_peek()
        t = now()
        self.close_t0 = t
        self.bgt.to(0.0, CLOSE, t)
        self.labt.to(0.0, CLOSE * .45, t)
        self.let_go(leaving=True)
        real = {}
        self.target, self.carry = None, None
        self.want_ws = None
        if not fade:
            # where every window is now, read once and before anything changes: the cards fly home
            # to there (a window may have been moved or resized by its app since the overview opened)
            mon = self.mon
            for k in place.hj("clients") or []:
                try:
                    real[k["address"]] = (k["at"][0] - mon["x"], k["at"][1] - mon["y"], k["size"][0], k["size"][1])
                except (KeyError, IndexError, TypeError):
                    continue
                if card is not None and k["address"] == card.addr:
                    card.floating = bool(k.get("floating"))
        if card is not None:
            self.target, self.target_float = card.addr, card.floating
            self.carry = self.carry_point(card, real.get(card.addr, card.real))
            dest_here, dest = card.here, card.ws
        elif switch is not None:
            # not at once: see go_ws
            self.want_ws = switch
            GLib.timeout_add(25, self.go_ws, self.gen)
            dest_here, dest = False, switch
        else:
            if not fade:
                tgt = self.newest or self.act or None
                # a window sent to another workspace meanwhile isn't where we're going back to
                k = next((c for c in self.cards if c.addr == tgt), None)
                if k is not None and (k.gone or not k.here):
                    here = [c for c in self.cards if c.here and not c.gone]
                    tgt = min(here, key=lambda c: c.fh).addr if here else None
                self.target = tgt
                self.target_float = False
            dest_here, dest = True, self.cur
        if self.target:
            GLib.timeout_add(25, self.settle, self.gen, 8)
        for c in self.cards:
            c.lit.to(0.0, CLOSE * .5, t)
            if c.gone or not c.shown:
                continue
            if not fade and c.tex is not None and (c is card or (c.here if dest_here else c.ws == dest)):
                c.pos.to(tuple(real.get(c.addr, c.real)), CLOSE, t)
                c.alpha.to(1.0, CLOSE, t)
            else:
                c.pos.to(self.shrunk(c.r, .96), CLOSE, t)
                c.alpha.to(0.0, CLOSE * .7, t)
        for d in self.desks:
            d.lit.to(0.0, CLOSE * .5, t)
        self.view.queue_draw()

    def let_go(self, leaving: bool = False) -> None:
        """The keyboard back to the windows (it goes out with the next frame). leaving: the pointer
        goes through us too, in the same frame. When a layer gives up the keyboard Hyprland gives it
        to what is under the pointer; if that is a surface that can't take it (ours, still fading
        out) it falls back to the window focused before, which may be one just sent to another
        workspace: Hyprland then went there, and leaving read as following the window away. With
        no input left here, the window under the pointer on this workspace gets it, or nothing."""
        if leaving:
            self.set_input(False)
        modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
        self.view.queue_draw()

    def set_input(self, on: bool) -> None:
        surf = self.win.get_surface()
        if surf is not None:
            rect = cairo.RectangleInt(0, 0, 1 << 15, 1 << 15) if on else cairo.RectangleInt(0, 0, 0, 0)
            surf.set_input_region(cairo.Region(rect))

    def carry_point(self, card: Card, real: tuple) -> tuple | None:
        """Where the pointer goes for card's window: the spot it is at on the card, or (chosen by
        key) the window's middle; None when it is on the window already."""
        mon = self.mon
        rx, ry, rw, rh = real
        cx, cy, cw, ch = card.r
        if self.pointer and self.ptr and cx <= self.ptr[0] <= cx + cw and cy <= self.ptr[1] <= cy + ch:
            fx, fy = (self.ptr[0] - cx) / max(cw, 1), (self.ptr[1] - cy) / max(ch, 1)
        else:
            c = place.hj("cursorpos") or {}
            gx, gy = float(c.get("x", -1)) - mon["x"], float(c.get("y", -1)) - mon["y"]
            if rx <= gx < rx + rw and ry <= gy < ry + rh:
                return None
            fx, fy = .5, .5
        fx, fy = min(max(fx, .03), .97), min(max(fy, .03), .97)
        return mon["x"] + rx + fx * rw, mon["y"] + ry + fy * rh

    def settle(self, gen: int, tries: int) -> bool:
        """Once the keyboard is let go: the pointer onto the chosen window, the window focused (and
        raised); checked, and tried again, until it is. The calls wait on Hyprland one after the
        other, so they run on a worker: the cards fly home meanwhile, and no frame waits for them."""
        if gen != self.gen or not self.target:
            return False
        carry, self.carry = self.carry, None
        self.work(self.settle_io, gen, self.target, carry, self.target_float, tries)
        return False

    def work(self, fn, *args) -> None:
        """Calls that wait on Hyprland one after the other, off the UI thread."""
        threading.Thread(target=fn, args=args, daemon=True).start()

    def go_ws(self, gen: int) -> bool:
        """Once the keyboard is let go: to the workspace chosen in the strip (or the one a swipe or
        a script switched to under the overview), and staying there. When a layer gives up the keyboard
        Hyprland focuses the window that had it before, and that window is on the workspace we
        are leaving: a switch made before then was undone a frame later. So the switch waits for
        the keyboard to be gone, and is checked, and made again, until the overview is away."""
        if gen == self.gen and self.want_ws is not None:
            self.work(self.go_ws_io, gen)
        return False

    def go_ws_io(self, gen: int) -> None:
        try:
            sent = calm = 0
            for _ in range(24):                    # 0.6 s: the close and the frames after it
                want = self.want_ws
                if gen != self.gen or want is None:
                    return
                if want == "new":
                    place.hypr("dispatch workspace empty")
                    # which one that was: from here on it is held like any other
                    self.want_ws = (place.hj("activeworkspace") or {}).get("id")
                elif (place.hj("activeworkspace") or {}).get("id") != want:
                    if sent >= 4:
                        return                     # something else wants another one: let it be
                    place.hypr(f"dispatch workspace {self.ws_ref(want)}")
                    sent, calm = sent + 1, 0
                else:
                    calm += 1
                    if calm >= 4 and self.state == "hidden":
                        return
                time.sleep(.025)
        except OSError as e:
            print("overview: workspace:", repr(e), file=sys.stderr, flush=True)

    def settle_io(self, gen: int, tgt: str, carry: tuple | None, raise_it: bool, tries: int) -> None:
        try:
            if carry is not None:
                x, y = carry
                place.hypr(f"dispatch movecursor {round(x)} {round(y)}")   # over the overview: no focus change
            for i in range(tries):
                if gen != self.gen or (place.hj("activewindow") or {}).get("address") == tgt:
                    return
                place.focus(tgt)
                if raise_it:
                    place.hypr(f"dispatch alterzorder top,address:{tgt}")
                if i < tries - 1:
                    time.sleep(.025)               # the keyboard isn't let go yet: a frame more
        except OSError as e:
            print("overview: focus:", repr(e), file=sys.stderr, flush=True)

    def reassert(self, gen: int, addr: str) -> bool:
        """The overview gone, Hyprland hands focus to the window under the pointer: the chosen one
        keeps it."""
        if gen == self.gen and self.state == "hidden" and (place.hj("activewindow") or {}).get("address") != addr:
            if any(k["address"] == addr for k in place.hj("clients") or []):
                place.focus(addr)
        return False

    def hide(self) -> None:
        self.state = "hidden"
        self.stop_peek()
        self.win.set_visible(False)
        modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
        self.cards = []                       # the pictures go with them
        self.sel = None
        self.drag = None
        self.desks, self.hdesk, self.dsel = [], None, None
        self.bg = self.lab = 0.0
        try:
            MARK.unlink()
        except OSError:
            pass
        if self.target:
            GLib.timeout_add(30, self.reassert, self.gen, self.target)

    # animation ----------------------------------------------------------------------
    def on_tick(self, _w, clock) -> bool:
        if self.state in ("hidden", "waiting"):
            self.tick_id = 0
            return False
        t = clock.get_frame_time() / 1e6
        moved = self.bgt.busy(t) or self.labt.busy(t)
        self.bg, self.lab = self.bgt.at(t), self.labt.at(t)
        for c in self.cards:
            if c.frame(t):
                moved = True
        for d in self.desks:
            if d.frame(t):
                moved = True
        if self.drag is not None and self.drag["f"].busy(t):
            moved = True
        if any(c.gone and not c.alpha.busy(t) for c in self.cards):
            self.cards = [c for c in self.cards if not (c.gone and not c.alpha.busy(t))]
        wall = time.monotonic()
        for c in self.cards:
            if c.closing and not c.gone and wall - c.closing > CLOSE_WAIT:
                c.closing = 0.0                # it didn't close (it asked something first): back to normal
                moved = True
        if self.state == "closing" and (not moved or t - self.close_t0 > CLOSE + .2):
            self.hide()
            self.tick_id = 0
            return False
        self.view.queue_draw()
        if moved or self.state == "closing":
            return True
        # open and still: this frame shows where everything came to rest, and the tick stops until
        # something moves again (kick)
        self.tick_id = 0
        return False

    # cards ----------------------------------------------------------------------
    def visible_cards(self) -> list[Card]:
        return [c for c in self.cards if not c.gone and c.shown]

    def draw_order(self) -> list[Card]:
        """Cards going out first (under), then the grid's as they are stacked."""
        return sorted(self.cards, key=lambda c: (c.shown, c.floating, -c.fh))

    def relayout(self) -> None:
        if not self.mon:
            return
        t = now()
        shown = []
        for c in self.cards:
            if c.gone:
                continue
            was, c.shown = c.shown, self.in_grid(c)
            if c.shown:
                shown.append(c)
            elif was:
                c.alpha.to(0.0, FADE, t)
                c.pos.to(self.shrunk(c.r, .96), FADE, t)
        arrange(shown, self.mon["lw"], self.mon["lh"], self.grid_bottom)
        for c in shown:
            if c.alpha.b < .5:
                c.pos.set(self.shrunk(c.t))       # coming in: it grows in where it goes
                c.pos.to(c.t, OPEN, t)
                c.alpha.to(1.0, FADE, t)
            else:
                c.pos.to(c.t, REFLOW, t)
        if self.sel not in shown:
            self.sel = (shown[0] if self.filter else min(shown, key=lambda c: c.fh)) if shown else None
            self.pointer = False
        self.relight()

    def relight(self) -> None:
        t = now()
        tgt = self.drag["target"] if self.drag else None
        for c in self.cards:
            on = c is tgt if self.drag else c is self.sel and self.dsel is None
            c.lit.to(1.0 if on else 0.0, HOVER, t)
        for d in self.desks:
            on = d is tgt if self.drag else d is self.hdesk or d is self.dsel
            d.lit.to(1.0 if on else 0.0, HOVER, t)
        self.view.queue_draw()

    # the workspaces -------------------------------------------------------------------------------
    def desk_at(self, x: float, y: float) -> Desk | None:
        for d in self.desks:
            dx, dy, dw, dh = d.r
            if dx - 4 <= x <= dx + dw + 4 and dy - 4 <= y <= dy + dh + DESK_LABEL:
                return d
        return None

    def set_view(self, ws: int) -> None:
        """The grid to another workspace's windows (they grow in; the others fade)."""
        if ws == self.view_ws or self.state != "open":
            return
        self.view_ws = ws
        self.relayout()

    def stop_peek(self) -> None:
        if self.peek_src:
            GLib.source_remove(self.peek_src)
            self.peek_src = 0

    def peek(self, d: Desk) -> bool:
        self.peek_src = 0
        if self.state == "open" and self.hdesk is d and not d.new:
            self.set_view(d.ws)
        return False

    def choose_desk(self, d: Desk) -> None:
        if d.new:
            self.leave(None, switch="new")
        elif d.ws == self.cur:
            self.leave(None)
        else:
            self.leave(None, switch=d.ws)

    def to_strip(self) -> None:
        if self.desks:
            self.dsel = next((d for d in self.desks if d.ws == self.view_ws and not d.new), self.desks[0])
            self.pointer = False
            self.relight()

    def step_view(self, n: int) -> None:
        """The grid to the previous / next workspace in the strip (scrolling, PageUp / PageDown)."""
        ids = [d.ws for d in self.desks if not d.new]
        if not ids or self.state != "open":
            return
        if self.filter:
            self.filter = ""
        i = ids.index(self.view_ws) if self.view_ws in ids else 0
        ws = ids[max(0, min(len(ids) - 1, i + n))]
        self.stop_peek()
        if self.dsel is not None:
            self.dsel = next((d for d in self.desks if d.ws == ws), self.dsel)
        if ws != self.view_ws:
            self.set_view(ws)
        else:
            self.relayout()
        self.relight()

    # rearranging ---------------------------------------------------------------------------------
    def lift(self, c: Card, sx: float, sy: float, x: float, y: float) -> None:
        """The button went down on c and the pointer moved: c lifts off the grid and follows the
        pointer, held where it was grabbed, shrinking so the workspaces stay in view."""
        cx, cy, cw, ch = c.r
        fx, fy = min(max((sx - cx) / max(cw, 1.0), 0.0), 1.0), min(max((sy - cy) / max(ch, 1.0), 0.0), 1.0)
        held = (fx, fy, min(1.0, DRAG_W / max(cw, 1.0), DRAG_H / max(ch, 1.0)))
        # f: where on the card the pointer holds it (fractions) and its scale, gliding between
        # "held where grabbed" and, over the strip, "tile-sized, just above the pointer"
        self.drag = {"card": c, "held": held, "f": Tween((fx, fy, 1.0)),
                     "x": x, "y": y, "w": cw, "h": ch, "target": None}
        self.stop_peek()
        self.hdesk = self.dsel = None
        self.sel, self.pointer, self.over_close = c, True, False
        self.drag_to(x, y)

    def drag_rect(self, t: float) -> tuple:
        d = self.drag
        fx, fy, k = d["f"].at(t)
        w, h = d["w"] * k, d["h"] * k
        return (d["x"] - fx * w, d["y"] - fy * h, w, h)

    def drop_target(self, x: float, y: float):
        """What letting go here would do: a workspace to move it to (not its own), or a window of
        its workspace, floating as it is or tiled as it is, to swap with (tiled ones only on the
        workspace on screen); or None (back it goes)."""
        c = self.drag["card"]
        d = self.desk_at(x, y)
        if d is not None:
            return d if d.new or d.ws != c.ws else None
        k = self.card_at(x, y, skip=c)
        if k is None or k.ws != c.ws or k.floating != c.floating or k.mon_id != c.mon_id:
            return None
        # tiled windows trade places through the focus (see swap), and focusing a window of a
        # workspace that isn't on screen goes to that workspace: no swap there
        if c.floating or c.ws in (self.cur, self.spec):
            return k
        return None

    def drag_to(self, x: float, y: float) -> None:
        d = self.drag
        d["x"], d["y"] = x, y
        if self.desks and y > min(k.r[1] for k in self.desks) - 70:
            # near the workspaces: a tile-sized card just above the pointer, so the tile it is
            # over and its label stay in sight
            tw, th = self.desks[0].r[2], self.desks[0].r[3]
            k = min(1.0, tw * 1.1 / max(d["w"], 1.0), th * 1.1 / max(d["h"], 1.0))
            d["f"].to((.5, 1.0 + 14 / max(d["h"] * k, 1.0), k), REFLOW)
        else:
            d["f"].to(d["held"], REFLOW)
        tgt = self.drop_target(x, y)
        if tgt is not self.drag["target"]:
            self.drag["target"] = tgt
            self.relight()
        self.view.queue_draw()

    def cancel_drag(self) -> None:
        """The card in hand goes back to its place."""
        d = self.drag
        if d is None:
            return
        c = d["card"]
        c.pos.set(self.drag_rect(now()))
        self.drag = None
        self.press = None
        if c.t is not None:
            c.pos.to(c.t, REFLOW)
        self.relight()

    def drop(self, x: float, y: float) -> None:
        d = self.drag
        if d is None:
            return
        self.drag_to(x, y)
        c, tgt = d["card"], d["target"]
        c.pos.set(self.drag_rect(now()))      # it lands from where it was in hand
        self.drag = None
        if isinstance(tgt, Desk):
            self.send(c, "empty" if tgt.new else tgt.ws, into=tgt)
        elif isinstance(tgt, Card):
            self.swap(c, tgt)
        elif c.t is not None:
            c.pos.to(c.t, REFLOW)
        self.relight()

    def send(self, c: Card, where, into: Desk | None = None) -> None:
        """c's window to workspace where (a number, or "empty" for a new one) without going there:
        the card shrinks into that workspace's tile and the grid closes up behind it."""
        if where == c.ws:
            if c.t is not None:
                c.pos.to(c.t, REFLOW)
            return
        tell(f"dispatch movetoworkspacesilent {self.ws_ref(where)},address:{c.addr}")
        t = now()
        if into is None:
            into = next((d for d in self.desks if not d.new and d.ws == where), None)
        x, y, w, h = c.r
        if into is not None:
            dx, dy, dw, dh = into.r
            k = min(dw / max(w, 1.0), dh / max(h, 1.0)) * .7
            c.pos.to((dx + (dw - w * k) / 2, dy + (dh - h * k) / 2, w * k, h * k), REFLOW, t)
        else:
            c.pos.to(self.shrunk(c.r, .6), REFLOW, t)
        c.alpha.to(0.0, REFLOW, t)
        c.shown = False
        if where == "empty":
            c.away = True                     # which workspace it got isn't known yet: resync says,
        else:                                 # and until then it mustn't come back into its old slot
            c.ws = where                      # its tile shows it at once; resync places it
            c.here = where in (self.cur, self.spec)
        if c is self.sel:
            rest = [k for k in self.visible_cards() if k is not c and k.t is not None]
            self.sel = min(rest, key=lambda k: math.dist(k.t[:2], c.t[:2])) if rest and c.t else None
            self.pointer = False
        self.relayout()
        GLib.timeout_add(60, self.resync, self.gen)

    def swap(self, a: Card, b: Card) -> None:
        """a and b trade places. Floating windows trade their places and sizes; tiled ones trade
        places in the layout, which Hyprland does only for the focused window, and it won't move
        the focus while we hold the keyboard: let go for the swap, then take it back."""
        i, j = self.cards.index(a), self.cards.index(b)
        self.cards[i], self.cards[j] = b, a   # the grid: each card takes the other's place now
        self.relayout()
        if a.floating:
            mx, my = self.mon["x"], self.mon["y"]
            cmds = []
            for w, (x, y, ww, wh) in ((a, b.real), (b, a.real)):
                cmds += [f"dispatch resizewindowpixel exact {round(ww)} {round(wh)},address:{w.addr}",
                         f"dispatch movewindowpixel exact {round(x + mx)} {round(y + my)},address:{w.addr}"]
            tell(*cmds)
            a.real, b.real = b.real, a.real
            GLib.timeout_add(60, self.resync, self.gen)
            return
        self.let_go()
        GLib.timeout_add(30, self.swap_tiled, self.gen, a.addr, b.addr)

    def swap_tiled(self, gen: int, a: str, b: str) -> bool:
        """Once the keyboard is let go: the swap, on a worker (several calls that wait on Hyprland,
        while the cards glide), then the keyboard back here."""
        if gen == self.gen:
            self.work(self.swap_tiled_io, gen, a, b, 6)
        return False

    def swap_tiled_io(self, gen: int, a: str, b: str, tries: int) -> None:
        try:
            act = (place.hj("activewindow") or {}).get("address", "")
            nw = int(place.option("cursor:no_warps", 0))
            if act != a:
                for _ in range(tries):
                    if gen != self.gen:
                        return
                    place.batch("keyword cursor:no_warps 1", f"dispatch focuswindow address:{a}",
                                f"keyword cursor:no_warps {nw}")
                    if (place.hj("activewindow") or {}).get("address") == a:
                        break
                    time.sleep(.025)          # the keyboard isn't let go yet: a frame more
                else:
                    return                    # (out of tries: the cards go back to the truth)
            back = act or a                   # the focus as it was before the swap
            place.batch("keyword cursor:no_warps 1", f"dispatch swapwindow address:{b}",
                        f"dispatch focuswindow address:{back}", f"keyword cursor:no_warps {nw}")
        except OSError as e:
            print("overview: swap:", repr(e), file=sys.stderr, flush=True)
        finally:
            GLib.idle_add(self.swapped, gen)  # whatever happened, the keyboard comes back

    def swapped(self, gen: int) -> bool:
        if gen == self.gen:
            self.take_keys()
            GLib.timeout_add(40, self.resync, gen)
        return False

    def take_keys(self) -> None:
        """The keyboard back to the overview (after a swap let it go)."""
        if self.state == "open":
            modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
            self.view.queue_draw()

    def resync(self, gen: int) -> bool:
        """After a move or a swap: every card's window as it now is (workspace, place, floating),
        and the strip and the grid to match. Hyprland is asked on a worker (a send's glide is still
        running), and the answer applied here."""
        if gen == self.gen and self.state == "open" and self.mon:
            self.work(self.resync_io, gen)
        return False

    def resync_io(self, gen: int) -> None:
        clients = place.hj("clients")
        GLib.idle_add(self.resynced, gen, clients)

    def resynced(self, gen: int, clients) -> bool:
        if gen != self.gen or self.state != "open" or not self.mon:
            return False
        ks = {k["address"]: k for k in clients or [] if isinstance(k, dict) and "address" in k}
        mon = self.mon
        for c in self.cards:
            c.away = False
            k = ks.get(c.addr)
            if c.gone or not k:
                continue
            ws = k.get("workspace") or {}
            c.ws, c.ws_name = ws.get("id", c.ws), ws.get("name", c.ws_name)
            if c.ws < 0:
                self.ws_names[c.ws] = c.ws_name
            c.floating, c.mon_id = bool(k.get("floating")), k.get("monitor")
            real = (k["at"][0] - mon["x"], k["at"][1] - mon["y"], k["size"][0], k["size"][1])
            resized, c.real = real[2:] != c.real[2:], real
            if resized or c.off_shape():
                # a swap, or the layout of the workspace it went to, resized it: its picture is of
                # the old shape, drawn cropped until a new one comes (regrab)
                c.redo = TRIES
            c.here = c.mon_id == mon["id"] and (c.ws in (self.cur, self.spec) or bool(k.get("pinned")))
        self.refresh_desks()
        self.relayout()
        if any(c.redo for c in self.cards):
            self.regrab_later(REGRAB)
        return False

    def card_at(self, x: float, y: float, skip: Card | None = None) -> Card | None:
        for c in reversed(self.draw_order()):
            if c is skip or c.gone or not c.shown:
                continue
            cx, cy, cw, ch = c.r
            if cx - 4 <= x <= cx + cw + 4 and cy - 4 <= y <= cy + ch + LABEL:
                return c
        return None

    def lifted(self, c: Card) -> tuple:
        """Where c is drawn: the lit card a few pixels bigger all round."""
        x, y, w, h = c.r
        g = LIFT * c.hov * self.lab
        return (x - g, y - g, w + 2 * g, h + 2 * g)

    def close_box(self, c: Card) -> tuple:
        """The close button's square (x, y, side), in the corner of the card as it is drawn: the
        drawing and the hit test both ask here."""
        x, y, w, _h = self.lifted(c)
        return (x + w - CLOSE_IN - CLOSE_BOX, y + CLOSE_IN, CLOSE_BOX)

    def on_close_button(self, c: Card, x: float, y: float) -> bool:
        bx, by, bs = self.close_box(c)
        return bx - 4 <= x <= bx + bs + 4 and by - 4 <= y <= by + bs + 4

    def ask_close(self, c: Card) -> None:
        c.closing = time.monotonic()
        tell(f"dispatch closewindow address:{c.addr}")
        self.view.queue_draw()
        # a window that asks something first (unsaved work) stays: its card comes back to full
        # strength then, on a tick this wakes (nothing else may be moving by then)
        GLib.timeout_add(int(CLOSE_WAIT * 1000) + 50, lambda: (self.kick(), False)[1])

    def on_closed(self, addr: str) -> bool:
        for c in self.cards:
            if c.addr == addr and not c.gone:
                if self.drag is not None and self.drag["card"] is c:
                    self.drag = None
                    self.press = None
                c.gone = True
                c.alpha.to(0.0, FADE)
                if self.state != "open":
                    continue                   # on the way out: it fades; the others keep flying home
                c.pos.to(self.shrunk(c.r, .9), FADE)
                if c is self.sel:
                    rest = [k for k in self.visible_cards() if k is not c]
                    self.sel = min(rest, key=lambda k: math.dist(k.t[:2], c.t[:2])) if rest else None
                    self.pointer = False
                self.refresh_desks()
                self.relayout()
        return False

    def on_opened(self, addr: str) -> bool:
        """A window opened while the overview is up: it joins, in its place (asked about on a
        worker, added here)."""
        if self.state == "open" and self.mon:
            self.work(self.opened_io, self.gen, addr)
        return False

    def opened_io(self, gen: int, addr: str) -> None:
        k = next((k for k in place.hj("clients") or [] if isinstance(k, dict) and k.get("address") == addr), None)
        if k is not None:
            GLib.idle_add(self.opened, gen, k)

    def opened(self, gen: int, k: dict) -> bool:
        addr = k["address"]
        if gen != self.gen or self.state != "open" or not self.mon:
            return False
        if k.get("class") in SKIP or any(c.addr == addr for c in self.cards):
            return False
        ws = (k.get("workspace") or {}).get("id")
        here = k.get("monitor") == self.mon["id"] and (ws in (self.cur, self.spec) or bool(k.get("pinned")))
        c = Card(k, self.mon, here)
        if c.ws < 0:
            self.ws_names[c.ws] = c.ws_name
        if here:
            self.newest = addr                # Esc then lands on it
        self.cards.append(c)
        self.refresh_desks()
        self.relayout()
        self.jobs.put((self.gen, [addr]))
        return False

    def on_workspace(self, ws: int, name: str = "") -> bool:
        """A workspace switch underneath (a swipe, or a script's dispatch): what the overview shows
        is gone."""
        if ws < 0 and name:
            self.ws_names[ws] = name
        if self.state in ("open", "waiting") and ws != self.cur:
            held = self.state == "open"        # we have the keyboard: letting it go would undo the switch
            self.leave(None, fade=True)
            if held:
                self.want_ws = ws              # stay where the key went (see go_ws)
                GLib.timeout_add(25, self.go_ws, self.gen)
        elif self.state == "closing" and isinstance(self.want_ws, int) and ws not in (self.cur, self.want_ws):
            self.want_ws = ws                  # switched again meanwhile: that is where to stay
        return False

    def events(self) -> None:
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
                            if ln.startswith(b"closewindow>>"):
                                GLib.idle_add(self.on_closed, "0x" + ln[13:].decode(errors="replace"))
                            elif ln.startswith(b"openwindow>>"):
                                a = "0x" + ln[12:].split(b",", 1)[0].decode(errors="replace")
                                GLib.timeout_add(120, self.on_opened, a)
                            elif ln.startswith(b"workspacev2>>"):
                                wid, _, name = ln[13:].decode(errors="replace").partition(",")
                                try:
                                    GLib.idle_add(self.on_workspace, int(wid), name)
                                except ValueError:
                                    pass
            except OSError:
                pass
            time.sleep(2)

    # input ----------------------------------------------------------------------
    def on_motion(self, _c, x: float, y: float) -> None:
        if self.state != "open":
            return
        self.ptr = (x, y) if x >= 0 else None
        if self.drag is not None:
            if x >= 0:
                self.drag_to(x, y)
            return
        pr = self.press
        if pr and pr[0] is not None and pr[1] == 1 and not pr[2] and x >= 0 \
                and math.hypot(x - pr[4], y - pr[5]) > DRAG_START:
            self.lift(pr[0], pr[4], pr[5], x, y)
            return
        d = self.desk_at(x, y) if x >= 0 else None
        if d is not self.hdesk:
            self.hdesk = d
            self.stop_peek()
            if d is not None:
                self.dsel = None                   # the pointer takes over from the keys
                if not d.new and d.ws != self.view_ws:
                    self.peek_src = GLib.timeout_add(int(PEEK * 1000), self.peek, d)
            self.relight()
        c = self.card_at(x, y) if x >= 0 and d is None else None
        oc = bool(c and self.on_close_button(c, x, y))
        if c is not None and (c is not self.sel or not self.pointer or oc != self.over_close):
            self.sel, self.pointer, self.over_close = c, True, oc
            self.relight()
        elif c is None and self.pointer:
            self.pointer = self.over_close = False
            self.view.queue_draw()

    def on_press(self, g: Gtk.GestureDrag, x: float, y: float) -> None:
        if self.state != "open":
            return
        c = self.card_at(x, y)
        d = self.desk_at(x, y) if c is None else None
        self.press = (c, g.get_current_button(), bool(c and self.on_close_button(c, x, y)), d, x, y)

    def on_release(self, g: Gtk.GestureDrag, ox: float, oy: float) -> None:
        _ok, sx, sy = g.get_start_point()
        x, y = sx + ox, sy + oy
        if self.drag is not None:
            self.press = None
            if self.state == "open":
                self.drop(x, y)
            return
        if self.state != "open" or self.press is None:
            return
        c0, btn, on_x, d0, _px, _py = self.press
        self.press = None
        if d0 is not None:
            if btn == 1 and self.desk_at(x, y) is d0:
                self.choose_desk(d0)
            return
        c = self.card_at(x, y)
        if c is not c0:
            return                             # pressed on one thing, let go on another: nothing
        if c is None:
            if btn == 1:
                self.leave(None)
            return
        if btn == 2 or (btn == 1 and on_x and self.on_close_button(c, x, y)):
            self.ask_close(c)
        elif btn == 1:
            self.leave(c)

    def on_scroll(self, ctl: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        """Scrolling looks through the workspaces: a wheel click or a touchpad stroke is one step."""
        if self.state != "open" or self.drag is not None:
            return False
        surface = ctl.get_unit() == Gdk.ScrollUnit.SURFACE
        self.scroll_acc += (dy if abs(dy) >= abs(dx) else dx) / (60.0 if surface else 1.0)
        wall = time.monotonic()
        if abs(self.scroll_acc) >= 1 and wall - self.scrolled > SCROLL_GAP:
            self.scrolled = wall
            n = 1 if self.scroll_acc > 0 else -1
            self.scroll_acc = 0.0
            self.step_view(n)
        elif wall - self.scrolled <= SCROLL_GAP:
            self.scroll_acc = 0.0             # a flick's tail doesn't make a second step
        return True

    def on_key(self, _c, keyval: int, code: int, mods: Gdk.ModifierType) -> bool:
        if self.state != "open":
            return False
        name = Gdk.keyval_name(keyval) or ""
        ctrl = bool(mods & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(mods & Gdk.ModifierType.SHIFT_MASK)
        repeat = code in self.held             # still down from an earlier press: the key repeating
        self.held.add(code)
        if self.drag is not None:
            if name == "Escape":
                self.cancel_drag()
            return True
        if shift and not ctrl and 10 <= code <= 19 and not self.filter:
            # Shift + the number row (by key, whatever the layout prints): send the lit window
            # there. Not while a search is typed: there they are ! @ # and the rest
            if self.sel is not None and self.dsel is None:
                self.send(self.sel, code - 9)
            return True
        if name in ("Page_Up", "Prior", "Page_Down", "Next"):
            self.step_view(-1 if name in ("Page_Up", "Prior") else 1)
            return True
        if name == "Escape":
            if self.filter:
                self.filter = ""
                self.relayout()
            else:
                self.leave(None)
        elif name in ("Return", "KP_Enter", "space") and not (name == "space" and self.filter):
            if self.dsel is not None:
                self.choose_desk(self.dsel)
            elif self.sel is not None:
                self.leave(self.sel)
            elif not self.visible_cards():
                self.leave(None)
        elif name in ("Delete", "KP_Delete") or (ctrl and name in ("w", "W", "q", "Q")):
            # one window a press: a held key would go on to close the next, and the next
            if self.sel is not None and self.dsel is None and not repeat and not self.sel.closing:
                self.ask_close(self.sel)
        elif name in ("Left", "Right", "Up", "Down", "KP_Left", "KP_Right", "KP_Up", "KP_Down"):
            self.move(name.replace("KP_", ""))
        elif name in ("Tab", "ISO_Left_Tab"):
            back = name == "ISO_Left_Tab" or bool(mods & Gdk.ModifierType.SHIFT_MASK)
            vis = [c for c in self.cards if c in self.visible_cards()]
            if vis:
                i = vis.index(self.sel) if self.sel in vis else -1
                self.sel = vis[(i + (-1 if back else 1)) % len(vis)]
                self.pointer = False
                self.dsel = None
                self.relight()
        elif name == "BackSpace":
            if self.filter:
                self.filter = self.filter[:-1] if not ctrl else ""
                self.relayout()
        else:
            ch = chr(Gdk.keyval_to_unicode(keyval)) if Gdk.keyval_to_unicode(keyval) else ""
            if ch and ch.isprintable() and not ctrl and not (mods & Gdk.ModifierType.SUPER_MASK):
                self.filter += ch
                self.dsel = None
                self.relayout()
        self.view.queue_draw()
        return True

    def move(self, way: str) -> None:
        if self.dsel is not None:
            # along the workspaces: each shows in the grid at once; Up goes back to the grid
            if way == "Up":
                self.dsel = None
            elif way in ("Left", "Right"):
                i = self.desks.index(self.dsel) + (1 if way == "Right" else -1)
                if 0 <= i < len(self.desks):
                    self.dsel = self.desks[i]
                    if not self.dsel.new:
                        self.set_view(self.dsel.ws)
            self.relight()
            return
        vis = self.visible_cards()
        if not vis:
            if way == "Down":
                self.to_strip()
            return
        if self.sel not in vis:
            self.sel = vis[0]
            self.relight()
            return
        sx, sy, sw, sh = self.sel.t
        ox, oy = sx + sw / 2, sy + sh / 2
        dx, dy = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}[way]
        best, score = None, None
        for c in vis:
            if c is self.sel:
                continue
            cx, cy, cw, ch = c.t
            vx, vy = cx + cw / 2 - ox, cy + ch / 2 - oy
            along = vx * dx + vy * dy
            if along <= 4:
                continue
            across = abs(vx * dy) + abs(vy * dx)
            sc = along + 2.5 * across
            if score is None or sc < score:
                best, score = c, sc
        if best is None and way == "Down":
            self.to_strip()                    # past the last row: the workspaces
            return
        if best is None and dy == 0:
            # the end of a row: wrap to the next / previous card in order
            i = vis.index(self.sel) + dx
            if 0 <= i < len(vis):
                best = vis[i]
        if best is not None:
            self.sel = best
            self.pointer = False
            self.relight()


def main() -> None:
    os.environ.setdefault("GDK_BACKEND", "wayland")
    app = Overview(show="--show" in sys.argv)
    app.run([])
    sys.exit(0 if app.layer else 1)


if __name__ == "__main__":
    main()
