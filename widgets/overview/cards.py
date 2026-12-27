"""The overview's cards and workspace tiles: what they stand for, where they go and how they glide.

Nothing here draws (view.py) or talks to Hyprland (overview.py).
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import place
from common import find
from gi.repository import GLib

from common import motion

if TYPE_CHECKING:
    from gi.repository import Gdk

GAP_X, GAP_Y, LABEL = 40, 26, 34          # px between cards; the title row under each
SLOT_MIN = 120                            # px that a card's place has at least, for its title
ROW_MIN = 90                              # px: with lower rows than this, all places are equal
TIGHT_X, TIGHT_Y, CELL_MIN = 24, 12, 16   # px between equal places, and the least height of a card
TINY = 8                                  # px between places without titles
EDGE_X, TOP = 72, 78                      # px: side margins; the search line above the grid
DESK_H, DESK_GAP, DESK_LABEL = 92, 18, 24 # px: the strip's tiles, gap and label row
DESK_APART = 24                           # px more between two groups of tiles
SCRATCH = "special:scratch"
HINTS = 46                                # px: the hint line at the bottom
OPEN, CLOSE, REFLOW, FADE, HOVER = .26, .22, .22, .18, .12   # s, each an ease-out curve
OFF_SHAPE = .02                           # a picture this far off its window's aspect is outdated
# Hyprland's window animations, by the event that starts them. No card can fly out of a window that
# still moves, because Hyprland gives the place where it will end up, not where it is drawn.
# An animation that hyprland.conf doesn't set takes its time from its parent.
STILL_AFTER = {b"workspacev2>>": "workspaces", b"activespecialv2>>": "specialWorkspace",
               b"openwindow>>": "windowsIn", b"closewindow>>": "windowsMove", b"movewindowv2>>": "windowsMove",
               b"changefloatingmode>>": "windowsMove", b"fullscreen>>": "windowsMove"}
ANIM_PARENT = {"windowsIn": "windows", "windowsMove": "windows", "windows": "global",
               "specialWorkspace": "workspaces", "workspaces": "global"}
SPECIAL_LABEL = {"special:scratch": "SCRATCHPAD", "special:dropdown": "DROP-DOWN"}


def now() -> float:
    return GLib.get_monotonic_time() / 1e6          # the frame clock's time base


def settles(curve: tuple, done: float = .999) -> float:
    """Return the share of an animation's time that its bezier takes to cover `done` of the way.

    Hyprland's curves have long tails. At .999, a full-screen slide is within 2 px of its end.
    """
    x0, y0, x1, y1 = curve
    for i in range(1, 1001):
        s = i / 1000
        if 3 * (1 - s) ** 2 * s * y0 + 3 * (1 - s) * s * s * y1 + s ** 3 >= done:
            return 3 * (1 - s) ** 2 * s * x0 + 3 * (1 - s) * s * s * x1 + s ** 3
    return 1.0


def moving_times(data) -> dict:
    """Return the seconds until what each animation in STILL_AFTER moves is as good as still.

    An animation that is off has 0. `data` is the answer to `hyprctl -j animations`: [animations,
    beziers].
    """
    try:
        anims = {a["name"]: a for a in data[0] if isinstance(a, dict) and "name" in a}
        curves = {b["name"]: (b["X0"], b["Y0"], b["X1"], b["Y1"]) for b in data[1] if isinstance(b, dict)}
    except (TypeError, KeyError, IndexError):
        return {}
    out = {}
    for name in set(STILL_AFTER.values()):
        n, a = name, anims.get(name)
        while a is not None and not a.get("overridden") and n in ANIM_PARENT:
            n = ANIM_PARENT[n]
            a = anims.get(n)
        if a is None:
            continue
        dur = float(a.get("speed") or 0) / 10 if a.get("enabled") else 0.0
        out[name] = dur * settles(curves.get(a.get("bezier"), (0.0, .75, .15, 1.0)))
    return out


def in_strip(ws: int, name: str) -> bool:
    """Return whether a workspace gets a tile: a numbered or a named one, but no special one.

    Hyprland numbers named workspaces from -1337 down, and special ones from -99 to -2.
    """
    return ws > 0 or (ws < -99 and not name.startswith("special"))


class Tween:
    """A number or a rectangle that glides to a target on an ease-out curve.

    A new target starts from the present value, so that nothing jumps. Every change calls
    Tween.wake, which is Overview.kick(): the frame tick runs only while something moves.
    While nothing should move (motion.still) it is there at once, or at `t` if it `waits`.
    """
    __slots__ = ("a", "b", "t0", "dur")
    wake = None

    def __init__(self, v) -> None:
        self.a = self.b = v
        self.t0, self.dur = 0.0, 0.0

    def to(self, b, dur: float, t: float | None = None, fresh: bool = False, waits: bool = False) -> None:
        if b == self.b and not fresh:
            return
        t = now() if t is None else t
        dur, still = motion.length(dur), motion.still()
        self.a, self.b, self.t0, self.dur = self.at(t), b, t, dur
        if still and not waits:
            self.t0 = 0.0                  # the next frame's time can lie before now()
        if Tween.wake is not None:
            Tween.wake()

    def set(self, v) -> None:
        self.a = self.b = v
        self.t0 = self.dur = 0.0
        if Tween.wake is not None:
            Tween.wake()

    def at(self, t: float):
        if t >= self.t0 + self.dur:
            return self.b
        if t <= self.t0:
            return self.a
        p = (t - self.t0) / self.dur
        e = 1 - (1 - p) ** 3
        if isinstance(self.b, tuple):
            return tuple(x + (y - x) * e for x, y in zip(self.a, self.b, strict=False))
        return self.a + (self.b - self.a) * e

    def busy(self, t: float) -> bool:
        return t < self.t0 + self.dur


class Card:
    """One window: where it really is, where the grid puts it and where it is drawn now.

    `addr` is "" once the window has closed. Hyprland gives a closed window's address to the next
    one, often while this card still fades.
    """

    def __init__(self, k: dict, mon: dict, here: bool):
        self.addr = k["address"]
        self.cls = k.get("class") or k.get("initialClass") or ""
        self.title = one_line(k.get("title") or self.cls or "window")
        ws = k.get("workspace") or {}
        self.ws, self.ws_name = ws.get("id", 0), ws.get("name", "")
        self.floating = bool(k.get("floating"))
        self.fs = int(k.get("fullscreen") or 0)    # Hyprland's mode: 1 maximized, 2 fullscreen
        self.pinned = bool(k.get("pinned"))
        self.covered = False               # it can't stand in for its window: see cover()
        self.mon_id = k.get("monitor")
        self.fh = k.get("focusHistoryID", 99)
        self.real = (k["at"][0] - mon["x"], k["at"][1] - mon["y"], k["size"][0], k["size"][1])
        self.here = here
        self.tex: Gdk.Texture | None = None
        self.plain = False                 # take it through shared memory: the GPU's failed
        self.flip = False
        self.ground: str | None = None     # for what isn't drawn of a terminal: capture.ground()
        self.old: tuple | None = None      # (texture, flip, ground) before a resize, under the new one
        self.asked_again = False           # its first picture failed, and redo asks for more
        self.redo = 0                      # times to take its picture again after a resize
        self.t: tuple | None = None        # where the grid puts it
        self.slot = 0.0                    # the width of its place there, for the title
        self.shown = False                 # in the grid (this workspace's, or a match)
        self.pos = Tween(tuple(self.real))
        self.alpha = Tween(0.0)
        self.lit = Tween(0.0)
        self.pic = Tween(0.0)              # the picture, over the placeholder
        self.icon_at = 0.0                 # when its icon may stand in for a late picture
        self.dim = Tween(1.0)              # lower while its window is asked to close
        self.veil = Tween(0.0)             # the ground's share, as on a window without focus
        self.r, self.a, self.hov, self.pic_a, self.d = tuple(self.real), 0.0, 0.0, 0.0, 1.0   # this frame's values
        self.closing = 0.0                 # time.monotonic() when it was asked to close
        self.gone = False                  # the window closed: fade out, then drop
        self.away = False                  # sent to a new workspace: out of the grid until resync()

    def closed(self) -> None:
        """Fade the card out and forget the address, because the window has closed."""
        self.gone, self.addr = True, ""
        self.alpha.to(0.0, FADE)

    def frame(self, t: float) -> bool:
        """Compute this frame's values. Return whether anything still moves."""
        self.r, self.a, self.hov, self.pic_a = self.pos.at(t), self.alpha.at(t), self.lit.at(t), self.pic.at(t)
        self.d = self.dim.at(t)
        if self.old is not None and self.pic_a >= .999:
            self.old = None                # the new picture is fully in
        return self.pos.busy(t) or self.alpha.busy(t) or self.lit.busy(t) or self.pic.busy(t) or self.dim.busy(t) \
            or self.veil.busy(t)

    @property
    def text(self) -> str:
        """What a search looks in."""
        return find.fold(f"{self.title} {self.cls}")

    @property
    def ghostty(self) -> bool:
        """Whether it is a Ghostty, also one that Digitalis starts under a name of its own."""
        return self.cls == "com.mitchellh.ghostty" or self.cls.startswith("digitalis.") and self.cls not in ("digitalis.wallpaper", "digitalis.screens")

    def off_shape(self) -> bool:
        """Return whether the picture has another shape than the window.

        It was then taken before a move or a swap resized the window, or while Hyprland still
        animated that.
        """
        if self.tex is None:
            return False
        ta = self.tex.get_width() / max(self.tex.get_height(), 1)
        wa = self.real[2] / max(self.real[3], 1)
        return abs(ta / max(wa, 1e-3) - 1) > OFF_SHAPE

    @property
    def ws_label(self) -> str:
        if self.ws < 0 or self.ws_name.startswith("special:"):   # sent there, but its ID isn't known yet
            name = self.ws_name.split(":", 1)[-1] or "special"
            # Digitalis's own have names; cut to 7 letters, the drop-down would read DROPDOW.
            return SPECIAL_LABEL.get(self.ws_name) or name[:7].upper()
        return str(self.ws)


def listed(k: dict) -> bool:
    """Return whether a window gets a card.

    It has to be mapped and visible, with a class or a title. The menus of X11 apps get none, nor do
    the start-up check, the drop-down's own terminal while it is there, and thaw's helper.
    """
    cls, ws = k.get("class"), (k.get("workspace") or {}).get("name")
    skip = cls == "digitalis.boot" or (cls == "digitalis.dropdown" and ws == "special:dropdown")
    return bool(k.get("mapped", True) and not k.get("hidden") and not skip
                and (k.get("class") or k.get("title")) and place.ours_to_place(k))


def one_line(title: str) -> str:
    """Return a title as one line.

    A terminal can set one with a newline, which would be drawn over the row below.
    """
    return " ".join(title.split())


def stacking(c: Card) -> tuple:
    """Return a sort key for a window's place in the stack of its workspace, lowest first.

    The order is tiled, maximized, floating, fullscreen. Among equals, the last focused is on top.
    """
    return (bool(c.fs & 2), c.floating, bool(c.fs & 1), -c.fh)


def cover(cards: list[Card], spec: int | None) -> None:
    """Set `covered` for each window that isn't on the screen as it is.

    No card can fly out of such a window, or home onto it. A fullscreen window covers its workspace,
    and a maximized one the tiles. A visible special workspace covers every window that isn't on it:
    Hyprland dims them, and it can stay visible after a switch.
    """
    full: dict[int, list[Card]] = {}
    for c in cards:
        if c.fs:
            full.setdefault(c.ws, []).append(c)
    for c in cards:
        c.covered = bool(spec) and c.ws != spec and not c.pinned
        for f in full.get(c.ws, ()):
            if f is not c and (f.fs & 2 or not c.floating):
                c.covered = True


class Desk:
    """A workspace in the strip. `ws` is 0 for the + tile, and negative for a named one or the scratchpad.

    `screen` is (x, y, width, height) of the screen it is on, from the overview's own. `on` is that
    screen's name if it is another one, and `first` whether a group of tiles begins here.
    """

    def __init__(self, ws: int, name: str = "", screen: tuple = (0, 0, 1, 1), on: str = ""):
        self.screen, self.on, self.first = screen, on, False
        self.ws, self.new = ws, ws == 0
        self.name = name
        self.current = False
        self.r = (0.0, 0.0, 0.0, 0.0)
        self.pos = Tween(self.r)          # tiles glide when one comes or goes
        self.lit = Tween(0.0)
        self.hov = 0.0

    @property
    def short(self) -> str:
        """The number, or the shortened name, for a narrow tile."""
        if self.new:
            return "NEW"
        return str(self.ws) if self.ws > 0 else SPECIAL_LABEL.get(self.name) or (self.name.split(":", 1)[-1] or "?")[:10].upper()

    @property
    def label(self) -> str:
        if self.new:
            return "NEW"
        return f"WORKSPACE {self.ws}" if self.ws > 0 else self.short

    def frame(self, t: float) -> bool:
        self.hov, self.r = self.lit.at(t), self.pos.at(t)
        return self.lit.busy(t) or self.pos.busy(t)


def on_grid(r: tuple, s: float) -> tuple:
    """Return a rectangle with its edges on whole device pixels at scale s: see common/pixels.py.

    Use it for the place where a card or a tile comes to rest. On the way there it would judder.
    """
    x, y, w, h = r
    x0, y0 = round(x * s) / s, round(y * s) / s
    return x0, y0, round((x + w) * s) / s - x0, round((y + h) * s) / s - y0


def place_desks(desks: list[Desk], W: float, H: float, t: float | None = None, scale: float = 1.0) -> float:
    """Place the strip's tiles, centred along the bottom, and return their top.

    With t, tiles that have a place already glide to the new one.
    """
    n = max(1, len(desks))
    asp = W / max(H, 1)
    gaps = (n - 1) * DESK_GAP + sum(DESK_APART for d in desks if d.first)
    dw = min(DESK_H * asp, (W - 2 * EDGE_X - gaps) / n)
    dh = dw / asp
    top = H - HINTS - DESK_LABEL - dh
    x = (W - n * dw - gaps) / 2
    placed = t is not None and any(d.r[2] > 0 for d in desks)
    for d in desks:
        x += DESK_APART if d.first else 0
        goal = on_grid((x, top, dw, dh), scale)
        if d.r[2] <= 0 and placed:
            # A tile that joins the strip grows from its middle while the others make room.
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


def arrange(cards: list[Card], W: float, H: float, bottom: float, scale: float = 1.0) -> None:
    """Place the cards in rows, in their order, so that they fill the space best.

    Sets `t` and `slot` of each card. `bottom` is the height that the strip and the hints take.
    """
    n = len(cards)
    if not n:
        return
    aw, ah = W - 2 * EDGE_X, H - TOP - bottom
    asp = [max(.3, min(3.5, c.real[2] / max(1, c.real[3]))) for c in cards]

    def fits(r: list) -> float:
        """Return the height at which a row fills the width, with no place under SLOT_MIN."""
        room = aw - GAP_X * (len(r) - 1)
        wide, least = list(r), min(SLOT_MIN, room / len(r))
        while wide:
            h = (room - least * (len(r) - len(wide))) / sum(asp[i] for i in wide)
            left = [i for i in wide if asp[i] * h >= least]
            if len(left) == len(wide):
                return h
            wide = left
        return least / max(asp[i] for i in r)        # every place has the minimum width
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
        h = min(min(fits(r) for r in split),
                (ah - GAP_Y * (len(split) - 1)) / len(split) - LABEL, H * .58)
        if h <= 20:
            continue
        score = sum(a * h * h for a in asp) * (0.97 ** len(split))
        if best is None or score > best[0]:
            best = (score, split, h)
    if best is None:
        best = (0, [list(range(n))], 40)
    _, split, h = best
    if h < ROW_MIN or any(aw - GAP_X * (len(r) - 1) < SLOT_MIN * len(r) for r in split):
        even(cards, asp, W, aw, ah, scale)
        return
    # Never bigger than the window, but at least half the row's height: a sliver gets a card too.
    size = []
    for c, a in zip(cards, asp, strict=True):
        s = max(.5, min(1.0, c.real[2] / (a * h), c.real[3] / h))
        size.append((a * h * s, h * s))
    # Lay the rows by the final sizes. By the full height, small cards would stand in wide gaps.
    high = [max(size[i][1] for i in r) for r in split]
    y = TOP + (ah - sum(high) - len(split) * LABEL - (len(split) - 1) * GAP_Y) / 2
    for r, rh in zip(split, high, strict=True):
        least = min(SLOT_MIN, (aw - GAP_X * (len(r) - 1)) / len(r))
        slots = [max(size[i][0], least) for i in r]
        x = (W - sum(slots) - GAP_X * (len(r) - 1)) / 2
        for i, w in zip(r, slots, strict=True):
            c, (cw, ch) = cards[i], size[i]
            c.t, c.slot = on_grid((x, y + (rh - ch), cw, ch), scale), w
            x += w + GAP_X
        y += rh + LABEL + GAP_Y


def even(cards: list[Card], asp: list[float], W: float, aw: float, ah: float, scale: float) -> None:
    """Place many cards in equal places, as many in each row as make the lowest one highest.

    By their shapes, one row would get all the slivers of a full workspace, too narrow for a title.
    If there are too many for titles, `slot` is 0 and view.py names only the lit card.
    """
    n = len(cards)
    for gx, gy, label, least in ((TIGHT_X, TIGHT_Y, LABEL, SLOT_MIN), (TINY, TINY, 0, 0)):
        best = None
        for cols in range(1, n + 1):
            rows = math.ceil(n / cols)
            w, h = (aw - gx * (cols - 1)) / cols, (ah - gy * (rows - 1)) / rows - label
            if h >= CELL_MIN and w >= least and (best is None or min(w / max(asp), h) > best[0]):
                best = min(w / max(asp), h), cols, w, h
        if best is not None:
            break
    _, cols, w, h = best or (0, n, aw / n - TINY, CELL_MIN)
    rows = math.ceil(n / cols)
    x0, y0 = (W - cols * w - (cols - 1) * gx) / 2, TOP + (ah - rows * (h + label) - (rows - 1) * gy) / 2
    for i, (c, a) in enumerate(zip(cards, asp, strict=True)):
        k = min(w / a, h)
        c.t = on_grid((x0 + i % cols * (w + gx), y0 + i // cols * (h + label + gy) + h - k, a * k, k), scale)
        c.slot = w if label else 0.0
