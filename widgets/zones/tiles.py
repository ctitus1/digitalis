"""The tiled windows of a workspace as panes with lines between them: what an edge drag moves and
what "even out" (a double-click on a gap, Super+=, `digitalis equalize`) sets, shared by zones.py
and bin/digitalis.

Hyprland's dwindle layout is a binary tree of splits, and its IPC shows none of it: only where the
windows are. Two things are worked out from that:

  the panes   Cutting the windows' frames with full-length gaps, across and then down, gives rows
              and columns that nest (Split). Side-by-side splits nested in each other come out as
              one row, which is what evening out wants: three windows in a row get a third each,
              and a pane that is split the other way counts as one.
  the levers  The only request that moves a split is a resize of a window (resizewindowpixel), and
              Hyprland then moves the nearest split above that window on that axis (DwindleLayout
              ::resizeActiveWindow with no corner; +N px always moves the line by +N). Which line
              that is depends on the tree, so it is asked: each window is resized by a few px, the
              windows read, and the resize undone, all in one batch, which Hyprland answers
              without drawing a frame in between (probe). A window that turns out to move the line
              at its own right or left edge is that line's lever (Lever).

A split whose two sides are both splits the same way (four columns made as two pairs) has no such
window. Evening out reaches it by turning one side's split for the length of a batch (pry): its
window then answers for the split above. An edge drag leaves that case to Hyprland's own resize.

Floating windows are not part of this; a workspace with a fullscreen or maximized window is left
alone; a tab group is one pane; a pseudotiled window keeps its size (its pane is resized around
it) and is never used as a lever (Hyprland resizes a pseudotiled window itself, by the pointer).
"""
from __future__ import annotations

import json
import os
import re
import time

from place import Geo, area, has_bar, hj, hypr, logical, option, ours_to_place

PROBE = 8               # px a probe moves a line
ROUNDS = 6              # looks an evening-out may take (a line is exact once those above it are)
FLOAT_MIN = (120, 60)   # an edge drag makes a floating window no smaller (its own minimum isn't told)
EDGES_NS = "digitalis-edges"                    # our own layer over the edges (edges.py): no panel


def bar_of(k: dict, g: Geo) -> float:
    """The height of a window's title bar (none where the plugin leaves it bare: place.has_bar)."""
    return g.bar if has_bar(k) else 0


def no_warps() -> tuple[list[str], list[str]]:
    """The keywords that keep the pointer still while a batch moves focus, and those that put
    cursor:no_warps back as it was; none when it couldn't be read (a value we don't know is never
    "restored")."""
    nw = option("cursor:no_warps", None)
    if nw is None:
        return [], []
    return ["keyword cursor:no_warps 1"], [f"keyword cursor:no_warps {int(nw)}"]


def frame_time() -> float:
    """One frame of the fastest monitor, in s: an edge drag asks no more often than it can be drawn."""
    rates = [m.get("refreshRate") or 60 for m in hj("monitors") or []]
    return 1 / max(30.0, max(rates, default=60.0))


# ── asking Hyprland ───────────────────────────────────────────────────────────────────────────
_geo: tuple[float, Geo] | None = None


GRAB_IN = 8             # px of a terminal's padding that are edge to grab (never more than half the padding)
GRAB_ANY = 5            # px inside any other window's edge that are (a scrollbar there is 12-15 px wide: two thirds stay)
GRAB_BAR = 4            # ... and of the top of its title bar (the buttons and the title sit lower)
CORNER = (0.25, 40, 96, 1 / 3)   # a corner's share of a side from each end: a quarter, 40 to 96 px, a third at most


def term_pad() -> tuple[int, int, int]:
    """(x, y, title bar) px of a terminal that are edge: from the padding its text keeps."""
    try:
        import tomllib
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "palette", "spec.toml"), "rb") as f:
            t = tomllib.load(f).get("term") or {}
        return (min(GRAB_IN, int(t.get("pad_x", 0)) // 2), min(GRAB_IN, int(t.get("pad_y", 0)) // 2), GRAB_BAR)
    except (OSError, ValueError, ImportError):
        return (0, 0, 0)


def corner_len(n: float) -> float:
    share, lo, hi, most = CORNER
    return min(max(n * share, lo), hi, n * most)


def geo() -> Geo:
    """Gaps, border and title bar, how far outside a window a press still takes its edge (reach,
    Hyprland's own border grab area) and how far inside a terminal (pad); read every few seconds
    (the gaps can be turned off)."""
    global _geo
    if _geo is None or time.monotonic() - _geo[0] > 3:
        g = Geo()
        g.reach = g.border + option("general:extend_border_grab_area", 15)
        g.pad = term_pad()
        _geo = (time.monotonic(), g)
    return _geo[1]


def ask(*cmds: str) -> list:
    """One batch; the JSON answers in order (a dispatcher's "ok" is skipped)."""
    out = []
    for part in hypr("[[BATCH]]" + ";".join(cmds)).split("\n\n\n"):
        part = part.strip()
        if part[:1] in "[{" and part:
            try:
                out.append(json.loads(part))
            except ValueError:
                pass
    return out


def resize(addr: str, axis: int, dx: int, room: float) -> list[str]:
    """Requests that move a window's line by dx. Hyprland refuses a resize that would leave the
    window under 1 px, even when the window is on the side that grows: taken in steps under its
    size (room), each of which the next can count on."""
    out, left = [], int(dx)
    room = max(4, int(room))
    while left:
        step = left if left > 0 else max(left, -(room - 2))
        out.append("dispatch resizewindowpixel " + (f"{step} 0" if axis == 0 else f"0 {step}") + f",address:{addr}")
        left -= step
        if step < 0:
            room -= step                    # the window that grows as its line goes back
        if len(out) > 40:
            break
    return out


# ── the windows ───────────────────────────────────────────────────────────────────────────────
TERMS = re.compile(r"ghostty|kitty|terminator|^digitalis\.", re.I)   # classes of terminals (and ours: all terminals)
TERM_COMMS = ("ghostty", "kitty", "terminator")
_comm: dict[int, str] = {}


def is_term(k: dict) -> bool:
    """A terminal: by its class, or by the program it belongs to (a terminal started under
    another class, as `ghostty --class=...`)."""
    if TERMS.search(k.get("class") or ""):
        return True
    pid = k.get("pid") or 0
    if pid > 0 and pid not in _comm:
        try:
            with open(f"/proc/{pid}/comm") as f:
                _comm[pid] = f.read().strip().lower()
        except OSError:
            _comm[pid] = ""
        if len(_comm) > 500:
            _comm.clear()
    return _comm.get(pid, "") in TERM_COMMS


class Leaf:
    """A window: s its surface, f its frame (border and title bar), k its core: what a press is
    the window's own on, title bar included. All (x0, y0, x1, y1). The core is the surface and
    the bar less a band along each side that is edge to grab, so that two windows 12 px apart
    have more than those 12 px between them: GRAB_ANY px of any window (thin enough to leave a
    scrollbar on the edge its use), more of a terminal, whose text keeps a padding from the
    edge (Geo.pad, from palette/spec.toml), and the top GRAB_BAR px of a title bar."""
    __slots__ = ("addr", "s", "f", "k", "pseudo")

    def __init__(self, k: dict, g: Geo, inset: bool = True):
        (x, y), (w, h) = k["at"], k["size"]
        bar = bar_of(k, g)
        self.addr = k["address"]
        self.s = (x, y, x + w, y + h)
        self.f = (x - g.border, y - g.border - bar, x + w + g.border, y + h + g.border)
        ix, iy, it = (0, 0, 0) if not inset else getattr(g, "pad", (0, 0, 0)) if is_term(k) else (GRAB_ANY, GRAB_ANY, GRAB_BAR)
        ix, iy = min(ix, w // 6), min(iy, h // 6)
        self.k = (x + ix, y - bar + (min(it, bar // 4) if bar else iy), x + w - ix, y + h - iy)
        self.pseudo = bool(k.get("pseudo"))


def shown(clients: list, ws: int) -> list[dict]:
    return [k for k in clients or [] if (k.get("workspace") or {}).get("id") == ws
            and k.get("mapped", True) and not k.get("hidden") and ours_to_place(k)]


def leaves(clients: list, ws: int, g: Geo) -> list[Leaf] | None:
    """The workspace's tiled windows; None when one of its windows fills the screen over them."""
    ks = shown(clients, ws)
    if any(int(k.get("fullscreen") or 0) for k in ks):
        return None
    return [Leaf(k, g) for k in ks if not k.get("floating")]


def workspace_at(mons: list, p: tuple | None = None) -> tuple[dict | None, int | None]:
    """The monitor under a point (or the focused one) and the workspace it shows on top."""
    m = None
    if p:
        m = next((m for m in mons or [] if m["x"] <= p[0] < m["x"] + logical(m)["lw"]
                  and m["y"] <= p[1] < m["y"] + m["lh"]), None)
    else:
        m = next((m for m in mons or [] if m.get("focused")), None)
    if not m:
        return None, None
    return logical(m), (m.get("specialWorkspace") or {}).get("id") or (m.get("activeWorkspace") or {}).get("id")


def work_area(m: dict, ws: int, ls: list[Leaf], g: Geo) -> tuple[float, float, float, float]:
    """The root pane: the monitor less the bar and outer gaps. A special workspace is drawn
    smaller: there, what its windows cover."""
    if ws is not None and ws < 0 and ls:
        return (min(l.f[0] for l in ls), min(l.f[1] for l in ls), max(l.f[2] for l in ls), max(l.f[3] for l in ls))
    x, y, w, h = area(m, g)
    return (x, y, x + w, y + h)


# ── the panes ─────────────────────────────────────────────────────────────────────────────────
class Split:
    """Panes in a row (axis 0) or a column (axis 1): edges are the n + 1 coordinates along the
    axis (the box's two ends and the lines between), panes a Split, a Leaf or a list (windows no
    full-length gap separates: left as they are)."""
    __slots__ = ("axis", "box", "edges", "panes")

    def __init__(self, axis, box, edges, panes):
        self.axis, self.box, self.edges, self.panes = axis, box, edges, panes


def _groups(ls: list[Leaf], a: int) -> list[list[Leaf]]:
    ls = sorted(ls, key=lambda l: l.f[a])
    out, hi = [[ls[0]]], ls[0].f[a + 2]
    for l in ls[1:]:
        if l.f[a] >= hi - 1:
            out.append([l])
        else:
            out[-1].append(l)
        hi = max(hi, l.f[a + 2])
    return out


def _between(g1: list[Leaf], g2: list[Leaf], a: int, gi: float) -> float:
    """The line between two groups: half a gap past the frames before it (the side that has no
    title bar to guess at); a pseudotiled window's frame is not at its pane's edge."""
    if not any(l.pseudo for l in g1):
        return max(l.f[a + 2] for l in g1) + gi
    if not any(l.pseudo for l in g2):
        return min(l.f[a] for l in g2) - gi
    return (max(l.f[a + 2] for l in g1) + min(l.f[a] for l in g2)) / 2


def build(ls: list[Leaf], box: tuple, gi: float):
    if len(ls) == 1:
        return ls[0]
    for a in (0, 1):
        gs = _groups(ls, a)
        if len(gs) > 1:
            edges = [box[a]] + [_between(gs[i], gs[i + 1], a, gi) for i in range(len(gs) - 1)] + [box[a + 2]]
            panes = []
            for i, grp in enumerate(gs):
                b = list(box)
                b[a], b[a + 2] = edges[i], edges[i + 1]
                panes.append(build(grp, tuple(b), gi))
            return Split(a, box, edges, panes)
    return ls


def even(node, target: tuple, out: list) -> list:
    """Every line of the tree with where it is and where it belongs when each row and column is
    shared out evenly: (axis, now, wanted, (start, end) of the line across the axis)."""
    if not isinstance(node, Split):
        return out
    a, b, n = node.axis, 1 - node.axis, len(node.panes)
    for i, pane in enumerate(node.panes):
        t = list(target)
        t[a] = target[a] + (target[a + 2] - target[a]) * i / n
        t[a + 2] = target[a] + (target[a + 2] - target[a]) * (i + 1) / n
        if i:
            out.append((a, node.edges[i], t[a], (node.box[b], node.box[b + 2])))
        even(pane, tuple(t), out)
    return out


# ── the levers ────────────────────────────────────────────────────────────────────────────────
class Lever:
    """A window whose resize moves a line: the one at its far (right, bottom) or near edge. Its
    line runs along `members`, the windows the probe moved. turn: only with its own split turned
    for the batch (pry); the line is then the one past that split (its windows are `members`), on
    the far or the near side."""
    __slots__ = ("axis", "addr", "far", "members", "moved", "turn")

    def __init__(self, axis, addr, far, members, moved, turn=False):
        self.axis, self.addr, self.far, self.members, self.moved, self.turn = axis, addr, far, members, moved, turn

    def at(self, by: dict, gi: float) -> float | None:
        a = self.axis
        ms = [by[m] for m in self.members if m in by] if self.turn else [by[self.addr]] if self.addr in by else []
        if not ms:
            return None
        return max(l.f[a + 2] for l in ms) + gi if self.far else min(l.f[a] for l in ms) - gi

    def span(self, by: dict) -> tuple[float, float]:
        b = 1 - self.axis
        ms = [by[m] for m in self.members if m in by]
        return (min(l.f[b] for l in ms), max(l.f[b + 2] for l in ms)) if ms else (0, 0)


def probe(ls: list[Leaf], g: Geo, pairs: list[tuple[Leaf, int]], sign: int = 1) -> list[Lever]:
    """Resize each (window, axis) by PROBE px and back, reading the windows in between: one batch,
    no frame drawn. A window whose own far or near edge went the whole way is a lever."""
    if not pairs:
        return []
    cmds, d = [], sign * PROBE
    for l, a in pairs:
        cmds += resize(l.addr, a, d, l.s[a + 2] - l.s[a]) + ["j/clients"] + resize(l.addr, a, -d, l.s[a + 2] - l.s[a] + abs(d))
    res = [r for r in ask(*cmds) if isinstance(r, list)]
    by, out = {l.addr: l for l in ls}, []
    for (l, a), cl in zip(pairs, res, strict=False):      # (an answer short: those pairs found nothing)
        moved = {}
        for k in cl:
            o = by.get(k.get("address"))
            if o is not None:
                n = Leaf(k, g)
                dl, dh = n.f[a] - o.f[a], n.f[a + 2] - o.f[a + 2]
                if dl or dh:
                    moved[o.addr] = (dl, dh)
        dl, dh = moved.get(l.addr, (0, 0))
        full = PROBE - 1
        if abs(dh) >= full and abs(dl) <= 1:
            out.append(Lever(a, l.addr, True, set(moved), moved))
        elif abs(dl) >= full and abs(dh) <= 1:
            out.append(Lever(a, l.addr, False, set(moved), moved))
    return out


def levers(ls: list[Leaf], g: Geo, axes=(0, 1)) -> list[Lever]:
    """Every line a window of the workspace can move, once each. A split already at its limit
    (a pane at 5 % or 95 %) doesn't answer a probe that pushes further: those are asked the
    other way."""
    solid = [l for l in ls if not l.pseudo]
    pairs = [(l, a) for l in solid for a in axes]
    found = probe(ls, g, pairs)
    have = {(v.addr, v.axis) for v in found}
    found += probe(ls, g, [p for p in pairs if (p[0].addr, p[1]) not in have], -1)
    by, out = {l.addr: l for l in ls}, []
    for v in found:
        c, s = v.at(by, g.gi), v.span(by)
        same = False
        for o in out:
            so = o.span(by)
            if o.axis == v.axis and abs(o.at(by, g.gi) - c) <= 2 and min(s[1], so[1]) - max(s[0], so[0]) > 0:
                same = True
                break
        if not same:
            out.append(v)
    return out


def on_line(levs: list[Lever], by: dict, gi: float, a: int, c: float, span: tuple) -> list[tuple[Lever, float]]:
    """The levers whose lines are part of this one (two splits can meet in one straight line)."""
    out = []
    for v in levs:
        if v.axis != a or v.addr not in by:
            continue
        at, s = v.at(by, gi), v.span(by)
        if at is not None and abs(at - c) <= 3 and s[0] >= span[0] - 3 and s[1] <= span[1] + 3:
            out.append((v, at))
    return out


def pry(ls: list[Leaf], g: Geo, levs: list[Lever], a: int, c: float, span: tuple, focused: str | None) -> Lever | None:
    """A lever for a line no window moves: both sides of its split are splits the same way. Turn
    one side's split (togglesplit acts on the focused window's own split, so that window is
    focused for the batch, the pointer left where it is) and its window answers for the split
    above; whether that is our line is asked like any probe, with the split turned back in the
    same batch."""
    by, b = {l.addr: l for l in ls}, 1 - a
    still, back = no_warps()
    for v in levs:
        l = by.get(v.addr)
        if v.axis != a or v.turn or l is None:
            continue
        s = v.span(by)
        ms = [by[m] for m in v.members if m in by]
        lo, hi = min(m.f[a] for m in ms) - g.gi, max(m.f[a + 2] for m in ms) + g.gi
        own = abs(l.f[b] - s[0]) <= 2 and abs(l.f[b + 2] - s[1]) <= 2      # the split is the window's own
        if not own or s[0] < span[0] - 3 or s[1] > span[1] + 3 or (abs(hi - c) > 3 and abs(lo - c) > 3):
            continue
        other = [o for o in ls if o.addr not in v.members and (abs(o.f[a] - g.gi - c) <= 3 or abs(o.f[a + 2] + g.gi - c) <= 3)]
        if not other:
            continue
        room = l.s[a + 2] - l.s[a]
        res = ask(*still, f"dispatch focuswindow address:{l.addr}", "dispatch layoutmsg togglesplit",
                  *resize(l.addr, a, PROBE, room), "j/clients", *resize(l.addr, a, -PROBE, room + PROBE),
                  "dispatch layoutmsg togglesplit", *([f"dispatch focuswindow address:{focused}"] if focused else []),
                  *back)
        cl = next((r for r in res if isinstance(r, list)), [])
        now = {k["address"]: Leaf(k, g) for k in cl if k.get("address") in by}
        o = other[0]
        n = now.get(o.addr)
        if n and max(abs(n.f[a] - o.f[a]), abs(n.f[a + 2] - o.f[a + 2])) >= PROBE - 1:
            return Lever(a, l.addr, abs(hi - c) <= 3, set(v.members), {}, turn=True)
    return None


def pull(v: Lever, by: dict, dx: int, focused: str | None, warps: tuple[list[str], list[str]]) -> list[str]:
    l = by[v.addr]
    cmds = resize(v.addr, v.axis, dx, l.s[v.axis + 2] - l.s[v.axis])
    if not v.turn:
        return cmds
    still, back = warps
    return [*still, f"dispatch focuswindow address:{l.addr}", "dispatch layoutmsg togglesplit",
            *cmds, "dispatch layoutmsg togglesplit", *([f"dispatch focuswindow address:{focused}"] if focused else []),
            *back]


# ── even out ──────────────────────────────────────────────────────────────────────────────────
def equalize(p: tuple | None = None) -> str:
    """Share every row and column of a workspace's tiled windows out evenly: the workspace under
    the point, or the focused one. Returns a word on what was done."""
    g = geo()
    if not g.dwindle:
        return "the layout isn't dwindle: nothing to even out"
    res = ask("j/monitors", "j/clients", "j/activewindow")
    if len(res) < 2:
        return "no answer"
    mons, clients = res[0], res[1]
    focused = (res[2] if len(res) > 2 and isinstance(res[2], dict) else {}).get("address")
    m, ws = workspace_at(mons, p)
    if not m:
        return "no monitor"
    ls = leaves(clients, ws, g)
    if ls is None:
        return "a window fills the screen"
    if len(ls) < 2:
        return "nothing to even out"
    levs = levers(ls, g)
    warps, pried, moved, left = no_warps(), set(), 0, 0
    for _ in range(ROUNDS):
        by = {l.addr: l for l in ls}
        box = work_area(m, ws, ls, g)
        cmds, left = [], 0
        for a, now, want, span in even(build(ls, box, g.gi), box, []):
            if abs(want - now) < 1:
                continue
            on = on_line(levs, by, g.gi, a, now, span)
            key = (a, round(now), round(span[0]))
            if not on and key not in pried:
                pried.add(key)
                v = pry(ls, g, levs, a, now, span, focused)
                if v:
                    levs.append(v)
                    on = [(v, now)]
            if not on:
                left += 1
                continue
            for v, at in on:
                cmds += pull(v, by, round(want - at), focused, warps)
        if not cmds:
            break
        moved += 1
        res = ask(*cmds, "j/clients")
        cl = next((r for r in reversed(res) if isinstance(r, list)), None)
        ls = leaves(cl, ws, g) if cl is not None else None
        if not ls:
            break
    return ("evened out" if moved else "already even") + (f" ({left} line{'s' if left != 1 else ''} could not be moved)" if left else "")


# ── where a press landed ──────────────────────────────────────────────────────────────────────
def look() -> tuple:
    """The pointer, the windows, the monitors and the layers, from one request."""
    res = ask("j/cursorpos", "j/clients", "j/monitors", "j/layers")
    if len(res) < 4 or not isinstance(res[0], dict) or "x" not in res[0]:
        return None, [], [], {}
    return (float(res[0]["x"]), float(res[0]["y"])), res[1], res[2], res[3]


def _in(r: tuple, p: tuple, pad: float = 0) -> bool:
    return r[0] - pad <= p[0] < r[2] + pad and r[1] - pad <= p[1] < r[3] + pad


SHAPE = {"l": "w-resize", "r": "e-resize", "t": "n-resize", "b": "s-resize",
         "tl": "nw-resize", "tr": "ne-resize", "bl": "sw-resize", "br": "se-resize"}


def sides_of(l: Leaf, p: tuple) -> str:
    """The side or corner of a window a point outside its core is at: "l", "tr", ... A corner
    reaches corner_len along each side from the end, so most of a short side is corner and the
    middle half of a long one is edge."""
    k = l.k
    le, ri, up, dn = p[0] < k[0], p[0] >= k[2], p[1] < k[1], p[1] >= k[3]
    cx, cy = corner_len(k[2] - k[0]), corner_len(k[3] - k[1])
    v = "t" if up or ((le or ri) and p[1] < k[1] + cy) else "b" if dn or ((le or ri) and p[1] >= k[3] - cy) else ""
    h = "l" if le or ((up or dn) and p[0] < k[0] + cx) else "r" if ri or ((up or dn) and p[0] >= k[2] - cx) else ""
    return v + h


class Scene:
    """The windows, monitors and layers of one look, sorted once: hit answers for any point of it.
    inset: terminals give up the outer part of their padding as edge (when our surface is over
    it to take the press: edges.py)."""

    def __init__(self, clients: list, mons: list, layers: dict, g: Geo, inset: bool = True):
        self.g, self.mons = g, [logical(m) for m in mons or []]
        self.panels = [(l["x"], l["y"], l["x"] + l["w"], l["y"] + l["h"])           # the bar, a menu, a notification
                       for mon in (layers or {}).values() for lvl, ls in (mon.get("levels") or {}).items() if lvl != "0"
                       for l in ls if l.get("namespace") != EDGES_NS]
        self.by: dict[int, tuple | None] = {}
        for m in self.mons:
            ws = (m.get("specialWorkspace") or {}).get("id") or (m.get("activeWorkspace") or {}).get("id")
            ks = shown(clients, ws) + [k for k in clients or [] if k.get("pinned") and (k.get("workspace") or {}).get("id") != ws
                                       and k.get("mapped", True) and not k.get("hidden") and ours_to_place(k)]
            if any(int(k.get("fullscreen") or 0) for k in ks):
                self.by[m["id"]] = None
                continue
            # from the top down: Hyprland lists its windows from the bottom up (the focused one need
            # not be on top: the pointer focuses a window without raising it), pinned ones above the rest
            order = {k["address"]: i for i, k in enumerate(clients or [])}
            floats = [(k, Leaf(k, g, inset)) for k in sorted((k for k in ks if k.get("floating")),
                                                              key=lambda k: (not k.get("pinned"), -order.get(k["address"], 0)))]
            ls = [Leaf(k, g, inset) for k in ks if not k.get("floating")]
            box = (min(l.f[0] for l in ls), min(l.f[1] for l in ls), max(l.f[2] for l in ls), max(l.f[3] for l in ls)) if ls else None
            self.by[m["id"]] = (ws, floats, ls, box)

    def floats_overlap(self) -> bool:
        """Do two floating windows overlap anywhere? Only then does a focus change (which raises
        one) change where a press is whose."""
        for got in self.by.values():
            fs = [l.f for _k, l in got[1]] if got else []
            for i, a in enumerate(fs):
                for b in fs[i + 1:]:
                    if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                        return True
        return False

    def ring(self, l: Leaf) -> tuple:
        """Where a press near a window is on its edge, core excepted: reach px out from the frame's inside."""
        r = self.g.reach
        return (l.s[0] - r, l.f[1] + self.g.border - r, l.s[2] + r, l.s[3] + r)

    def slot(self, l: Leaf, box: tuple) -> tuple:
        """A tiled window's share of the screen: its frame and half of each gap to a neighbour
        (the outer gaps are no one's)."""
        gi = self.g.gi
        return (l.f[0] - gi * (l.f[0] > box[0]), l.f[1] - gi * (l.f[1] > box[1]),
                l.f[2] + gi * (l.f[2] < box[2]), l.f[3] + gi * (l.f[3] < box[3]))

    def hit(self, p: tuple) -> dict | None:
        g = self.g
        m = next((m for m in self.mons if m["x"] <= p[0] < m["x"] + m["lw"] and m["y"] <= p[1] < m["y"] + m["lh"]), None)
        if not m or not self.by.get(m["id"]) or any(_in(r, p) for r in self.panels):
            return None
        ws, floats, ls, box = self.by[m["id"]]
        for k, l in floats:
            if _in(l.k, p):
                return None
            if _in(self.ring(l), p):
                return {"kind": "float", "w": k, "sides": sides_of(l, p)}
        if any(_in(l.k, p) for l in ls):
            return None
        own = next((l for l in ls if _in(self.slot(l, box), p)), None)
        if own is None:                                     # an outer gap: the window it runs along
            own = min((l for l in ls if _in(self.ring(l), p)), default=None,
                      key=lambda l: max(l.f[0] - p[0], p[0] - l.f[2] + 1, l.f[1] - p[1], p[1] - l.f[3] + 1))
        if own is None or not _in(self.ring(own), p):
            return None
        lines, sides = [], ""
        for c in sides_of(own, p):                          # the lines at those sides of it, where a neighbour is across
            a, far = (0 if c in "lr" else 1), c in "rb"
            b = 1 - a
            edge = own.f[a + 2] + 2 * g.gi if far else own.f[a] - 2 * g.gi
            other = next((o for o in ls if o is not own and abs((o.f[a] if far else o.f[a + 2]) - edge) <= 2
                          and o.f[b] - g.gi <= p[b] < o.f[b + 2] + g.gi), None)
            if other is None:
                continue
            before, after = (own, other) if far else (other, own)
            if before.pseudo and after.pseudo:
                continue
            lines.append({"axis": a, "at": before.f[a + 2] + g.gi, "before": before, "after": after})
            sides += c
        return {"kind": "tiled", "ws": ws, "sides": sides, "lines": lines, "leaves": ls, "inner": bool(lines),
                "live": _in(own.f, p) and not _in((own.s[0], own.f[1] + g.border, own.s[2], own.s[3]), p)}

    def shape(self, p: tuple) -> str | None:
        """The cursor for a point where a press is ours: the edge or corner that will move, as
        Bibata's fans (one family: an edge's fan and bar, a corner's fan and bracket). On the
        line between two tiled windows it is the fan of the window whose half of the gap the
        pointer is in, as Hyprland's own was. "default" on a border at the outside of the tiled
        windows, where Hyprland would show an edge's fan and there is no line to move; None
        where a press is not ours."""
        h = self.hit(p)
        if not h:
            return None
        if h["sides"]:
            return SHAPE[h["sides"]]
        return "default" if h["kind"] == "tiled" and h["live"] else None

    def strips(self) -> list[tuple]:
        """Every (x0, y0, x1, y1, cursor) where shape answers: the places a press on an edge is
        ours, cut into rectangles. The lines every test of hit compares a point with cut the
        screen into cells it cannot tell apart inside; each cell round a window is asked once."""
        g, out = self.g, []
        for m in self.mons:
            got = self.by.get(m["id"])
            if not got:
                continue
            ls = [l for _k, l in got[1]] + got[2]
            mx = (m["x"], m["y"], m["x"] + int(m["lw"]), m["y"] + int(m["lh"]))
            xs, ys = {mx[0], mx[2]}, {mx[1], mx[3]}
            for l in ls:
                ring = self.ring(l)
                slot = self.slot(l, got[3]) if l in got[2] else l.f
                for q, lo, hi in ((xs, 0, 2), (ys, 1, 3)):
                    c = corner_len(l.k[hi] - l.k[lo])
                    q.update((ring[lo], ring[hi], l.k[lo], l.k[hi], l.k[lo] + c, l.k[hi] - c, l.s[lo], l.s[hi], l.f[lo], l.f[hi],
                              l.f[lo] - g.gi, l.f[hi] + g.gi, slot[lo], slot[hi]))
            for q, lo, hi in ((xs, 0, 2), (ys, 1, 3)):
                q.update(v for pn in self.panels for v in (pn[lo], pn[hi]))
            xs = sorted({int(round(v)) for v in xs if mx[0] <= v <= mx[2]})
            ys = sorted({int(round(v)) for v in ys if mx[1] <= v <= mx[3]})
            seen = set()
            for l in ls:
                ring, inner = self.ring(l), l.k
                for yi in range(len(ys) - 1):
                    y0, y1 = ys[yi], ys[yi + 1]
                    if y1 <= ring[1] or y0 >= ring[3]:
                        continue
                    run = None
                    for xi in range(len(xs) - 1):
                        x0, x1 = xs[xi], xs[xi + 1]
                        sh = None
                        if not (x1 <= ring[0] or x0 >= ring[2] or (xi, yi) in seen
                                or (x0 >= inner[0] and x1 <= inner[2] and y0 >= inner[1] and y1 <= inner[3])):
                            seen.add((xi, yi))
                            sh = self.shape(((x0 + x1) / 2, (y0 + y1) / 2))
                        if run and run[4] == sh and run[2] == x0:
                            run[2] = x1                     # the same along the row: one rectangle
                            continue
                        if run:
                            out.append(tuple(run))
                        run = [x0, y0, x1, y1, sh] if sh else None
                    if run:
                        out.append(tuple(run))
        out.sort(key=lambda t: (t[0], t[2], t[4], t[1]))    # and the same down a column: one
        merged: list[list] = []
        for t in out:
            if merged and merged[-1][0] == t[0] and merged[-1][2] == t[2] and merged[-1][4] == t[4] and merged[-1][3] == t[1]:
                merged[-1][3] = t[3]
            else:
                merged.append(list(t))
        return [tuple(t) for t in merged]


def hit(p: tuple, clients: list, mons: list, layers: dict, g: Geo, inset: bool = True) -> dict | None:
    """What a press at p took hold of, if it is ours to see to:
      {"kind": "float", "w": client, "sides": "l" | "r" | "t" | "b" | "tl" | "tr" | "bl" | "br"}
          an edge or a corner of a floating window (the strip above its title bar is its top)
      {"kind": "tiled", "ws", "sides", "lines": [{"axis", "at", "before", "after"}], "inner", "live", "leaves"}
          a gap by a tiled window: the lines there that have a window on each side (axis 0: it
          moves sideways), one for an edge and two for a corner, sides naming them as the
          window's own (the window whose half of the gap the point is in); inner when there is
          a line at all, live when Hyprland has a border of its own there
    None: on a window, a title bar, a panel, or nowhere near an edge."""
    return Scene(clients, mons, layers, g, inset).hit(p)


# ── an edge drag ──────────────────────────────────────────────────────────────────────────────
def drag_line(p0: tuple, h: dict, g: Geo, held, log=lambda *a: None) -> bool:
    """A press on a line between tiled windows, or on a corner where two meet (hit's "tiled"):
    each line follows the pointer along its own axis and nothing else moves. Hyprland's border
    resize always takes a corner of one window, and with it whatever split bounds that window
    the other way: so each line is moved here through its lever, to where the pointer is,
    measured anew each time. False when a line has no lever (Hyprland's resize takes over)."""
    ls, ws = h["leaves"], h["ws"]
    hypr("dispatch mouse 0resizewindow")                    # Hyprland's own, if the press began one
    moves = []
    for ln in h["lines"]:
        a, c0 = ln["axis"], ln["at"]
        ref, far = (ln["before"], True) if not ln["before"].pseudo else (ln["after"], False)
        cands = [l for l in ls if not l.pseudo and (abs(l.f[a + 2] + g.gi - c0) <= 2 or abs(l.f[a] - g.gi - c0) <= 2)]

        def follows(v: Lever, ref=ref, far=far) -> bool:
            d = v.moved.get(ref.addr, (0, 0))[1 if far else 0]
            return abs(d) >= PROBE - 1

        pairs = [(l, a) for l in cands]
        lev = next((v for v in probe(ls, g, pairs) if follows(v)), None) or \
            next((v for v in probe(ls, g, pairs, -1) if follows(v)), None)
        if lev is None:
            log("edge: no window moves this line; Hyprland's resize")
            if held():
                hypr("dispatch mouse 1resizewindow")
            return False
        moves.append((a, c0, ref, far, lev))
    cmds, end = [], time.monotonic() + 120
    last, pace, t_ask = False, frame_time(), 0.0
    while moves:
        time.sleep(max(0.0, t_ask + pace - time.monotonic()))     # a look a frame at most
        t_ask = time.monotonic()
        res = ask(*cmds, "j/cursorpos", "j/clients")
        cur = next((r for r in res if isinstance(r, dict) and "x" in r), None)
        cl = next((r for r in reversed(res) if isinstance(r, list)), None)
        if cur is None or cl is None:
            break
        now = leaves(cl, ws, g)
        by = {l.addr: l for l in now or []}
        cmds = []
        for a, c0, ref, far, lev in moves:
            if ref.addr not in by or lev.addr not in by:
                return True
            at = by[ref.addr].f[a + 2] + g.gi if far else by[ref.addr].f[a] - g.gi
            dx = round(c0 + (cur["x"], cur["y"])[a] - p0[a] - at)
            if dx:
                cmds += resize(lev.addr, a, dx, by[lev.addr].s[a + 2] - by[lev.addr].s[a])
        if last:
            if cmds:
                ask(*cmds)
            break
        if not held() or time.monotonic() > end:
            last = True                                 # once more: where the button came up
            continue
    return True


def drag_float(p0: tuple, h: dict, held) -> None:
    """A press on an edge or a corner of a floating window: those sides follow the pointer, the
    rest stays. Hyprland's own resize (begun with the press when our surface was not there to
    take it) is ended: it takes a corner whatever was pressed."""
    k, sides = h["w"], h["sides"]
    (x0, y0), (w0, h0) = k["at"], k["size"]
    a = f"address:{k['address']}"
    hypr("dispatch mouse 0resizewindow")
    mw, mh = min(w0, FLOAT_MIN[0]), min(h0, FLOAT_MIN[1])
    sent, end, last, pace = None, time.monotonic() + 120, False, frame_time()
    while True:
        t_ask = time.monotonic()
        cur = hj("cursorpos") or {}
        if "x" not in cur:
            break
        dx, dy = round(cur["x"] - p0[0]), round(cur["y"] - p0[1])
        x, y, w, hh = x0, y0, w0, h0
        if "r" in sides:
            w = max(mw, w0 + dx)
        if "l" in sides:
            w = max(mw, w0 - dx)
            x = x0 + w0 - w
        if "b" in sides:
            hh = max(mh, h0 + dy)
        if "t" in sides:
            hh = max(mh, h0 - dy)
            y = y0 + h0 - hh
        if (x, y, w, hh) != sent:
            sent = (x, y, w, hh)
            hypr(f"[[BATCH]]dispatch resizewindowpixel exact {w} {hh},{a};dispatch movewindowpixel exact {x} {y},{a}")
        if last:
            break
        if not held() or time.monotonic() > end:
            last = True
            continue
        time.sleep(max(0.0, t_ask + pace - time.monotonic()))     # a look a frame at most


if __name__ == "__main__":
    print(equalize())
