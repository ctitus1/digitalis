"""Putting a window in a part of the screen: shared by the snap-zone overlay (zones.py, a drag) and
`digitalis snap` (Super+Shift+arrows). A part is a fraction of the usable area (fx, fy, fw, fh): the
monitor less the bar and the outer gaps, with the inner gap between neighbouring parts.

A tiled window takes a half through the layout: it becomes one side of the workspace's root split
(dwindle), the split is turned and swapped as needed and the ratio set, so the others share the
rest. A floating window is sized and moved to the part. Under another layout (general:layout isn't
dwindle) nothing goes through the layout: every part is floated there."""
from __future__ import annotations

import json
import os
import re
import socket
import time
from pathlib import Path

# Which windows the title-bar plugin leaves bare: the rules in templates/hypr-plugins.conf, kept in
# step here (has_bar). The boot sequence; the drop-down terminal while it floats (tiled, it has a
# bar); picture-in-picture, by its title, as the browsers write it (English, German).
NO_BAR = ("digitalis.boot",)
NO_BAR_FLOATING = ("digitalis.dropdown",)
PIP = re.compile(r"^(Picture.in.[Pp]icture|Bild.im.Bild)$")
THAW_CLASS = "digitalis-thaw"           # widgets/thaw's 1 x 1 window, there for 10 ms: never a window to us


def has_bar(w: dict) -> bool:
    """Does the title-bar plugin draw a bar on this window?"""
    cls = w.get("class") or ""
    return not (cls in NO_BAR or (cls in NO_BAR_FLOATING and w.get("floating"))
                or PIP.search(w.get("title") or ""))


def ours_to_place(w: dict) -> bool:
    """A window as the user sees one: not thaw's, and not an X11 window that is no window to its
    app either (a menu or tooltip: XWayland, with no class at all)."""
    return w.get("class") != THAW_CLASS and not (w.get("xwayland") and not w.get("class") and not w.get("initialClass"))


def hypr(command: str, timeout: float = 1.0) -> str:
    """One request; `timeout` is for the whole answer, not each piece of it."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / ".socket.sock"
    end = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(path))
        s.sendall(command.encode())
        data = b""
        while True:
            s.settimeout(max(0.01, end - time.monotonic()))
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    return data.decode(errors="replace")


def hj(what: str):
    try:
        return json.loads(hypr("j/" + what))
    except (OSError, ValueError):
        return None


def batch(*cmds: str) -> None:
    hypr("[[BATCH]]" + ";".join(cmds))


def option(name: str, default: float | None = 0) -> float | None:
    """A number option's value; `default` when it can't be read (pass None to tell that apart)."""
    o = hj("getoption " + name) or {}
    for k in ("int", "float"):
        if k in o:
            return o[k]
    if "custom" in o:
        try:
            return float(str(o["custom"]).split()[0])
        except (ValueError, IndexError):
            pass
    return default


def sides(name: str, default: float) -> tuple[float, float, float, float]:
    """A gaps option as (top, right, bottom, left): one to four values, as CSS writes them."""
    o = hj("getoption " + name) or {}
    try:
        v = [float(x) for x in str(o["custom"]).split()] if "custom" in o else [float(o.get("int", default))]
    except (ValueError, TypeError):
        v = [default]
    v = v[:4] or [default]
    return {1: (v[0],) * 4, 2: (v[0], v[1], v[0], v[1]), 3: (v[0], v[1], v[2], v[1]), 4: tuple(v)}[len(v)]


class Geo:
    """The options that size a part, read once: outer and inner gaps, border, title bar, and
    whether the layout is dwindle (the splits a part can be made by)."""

    def __init__(self) -> None:
        self.gaps = sides("general:gaps_out", 10)      # top, right, bottom, left
        self.go = self.gaps[0]
        self.gi = option("general:gaps_in", 4)
        self.border = option("general:border_size", 2)
        self.bar = option("plugin:hyprbars:bar_height", 0)
        self.dwindle = (hj("getoption general:layout") or {}).get("str", "dwindle") == "dwindle"


def logical_width(width: int, height: int, sc: float) -> float:
    """The logical width for a scale Hyprland reports to two decimals only: 1.333… comes as 1.33,
    and 2560 / 1.33 is 1924.8, not the 1920 the compositor lays out. Fractional scales go in steps
    of 1/120 (wp-fractional-scale), and Hyprland keeps to one that divides the mode evenly: the one
    near the reported value that rounds to it and gives a whole logical size. Else width / scale."""
    for k in sorted(range(round(sc * 120) - 2, round(sc * 120) + 3), key=lambda k: abs(k - sc * 120)):
        if k > 0 and round(k / 120, 2) == round(sc, 2) and (width * 120) % k == 0 and (height * 120) % k == 0:
            return width * 120 / k
    return width / sc


def logical(m: dict) -> dict:
    """A Hyprland monitor with its size in logical pixels (lw, lh)."""
    sc = m.get("scale") or 1.0
    m["lw"] = logical_width(m["width"], m["height"], sc)
    m["lh"] = m["height"] * m["lw"] / m["width"]
    if m.get("transform", 0) % 2:
        m["lw"], m["lh"] = m["lh"], m["lw"]
    return m


def area(m: dict, g: Geo) -> tuple[float, float, float, float]:
    rl, rt, rr, rb = m.get("reserved", [0, 0, 0, 0])
    gt, gr, gb, gl = g.gaps
    return m["x"] + rl + gl, m["y"] + rt + gt, m["lw"] - rl - rr - gl - gr, m["lh"] - rt - rb - gt - gb


def cell(m: dict, f: tuple, g: Geo) -> tuple[int, int, int, int]:
    """A part's frame (border and title bar included), the inner gap off its inner sides."""
    ax, ay, aw, ah = area(m, g)
    fx, fy, fw, fh = f
    x0, x1 = ax + fx * aw, ax + (fx + fw) * aw
    y0, y1 = ay + fy * ah, ay + (fy + fh) * ah
    x0 += g.gi if fx > .01 else 0
    x1 -= g.gi if fx + fw < .99 else 0
    y0 += g.gi if fy > .01 else 0
    y1 -= g.gi if fy + fh < .99 else 0
    return round(x0), round(y0), round(x1 - x0), round(y1 - y0)


def content(r: tuple, w: dict, g: Geo) -> tuple[int, int, int, int]:
    """Window content rect for a frame rect: the border all round, the title bar on top (`w`: the
    window, or what it will be, as far as has_bar asks: class, title, floating)."""
    b, bar = g.border, (g.bar if has_bar(w) else 0)
    x, y, w, h = r
    return round(x + b), round(y + b + bar), round(w - 2 * b), round(h - 2 * b - bar)


def split_plan(f: tuple, g: Geo | None = None) -> tuple[str, bool, float] | None:
    """A part a dwindle root split can make: (orientation, window first?, window's share). None
    for any other part, or under another layout (g: the options read, when known)."""
    if g is not None and not g.dwindle:
        return None
    fx, fy, fw, fh = f
    if fy < .01 and fh > .99 and fw < .99:
        if fx < .01:
            return "h", True, fw
        if fx + fw > .99:
            return "h", False, fw
    if fx < .01 and fw > .99 and fh < .99:
        if fy < .01:
            return "v", True, fh
        if fy + fh > .99:
            return "v", False, fh
    return None


def tiled_others(addr: str, ws: int) -> int:
    """How many other tiled windows share the workspace."""
    return sum(1 for k in hj("clients") or [] if k["workspace"]["id"] == ws and not k["floating"]
               and k.get("mapped", True) and not k.get("hidden") and k["address"] != addr)


def retile(addr: str, orient: str, first: bool, share: float) -> None:
    """Make the window one side of its workspace's root split: orient h (side by side) or v
    (stacked), first = left / top, share = its fraction."""
    focus(addr)
    hypr("dispatch layoutmsg movetoroot")

    def geom():
        cl = hj("clients") or []
        me = next((k for k in cl if k["address"] == addr), None)
        if not me:
            return None, None
        ws = [k for k in cl if k["workspace"]["id"] == me["workspace"]["id"] and not k["floating"]
              and k.get("mapped", True) and not k.get("hidden")]
        x0 = min(k["at"][0] for k in ws)
        y0 = min(k["at"][1] for k in ws)
        x1 = max(k["at"][0] + k["size"][0] for k in ws)
        y1 = max(k["at"][1] + k["size"][1] for k in ws)
        return me, (x0, y0, x1, y1)

    for _ in range(2):
        me, span = geom()
        if not me:
            return
        (x, y), (w, h) = me["at"], me["size"]
        full_h = y <= span[1] + 6 and y + h >= span[3] - 6
        full_w = x <= span[0] + 6 and x + w >= span[2] - 6
        cur = "h" if full_h and not full_w else "v" if full_w and not full_h else None
        if cur == orient:
            break
        hypr("dispatch layoutmsg togglesplit")
    me, span = geom()
    if not me:
        return
    (x, y) = me["at"]
    is_first = x <= span[0] + 6 if orient == "h" else y <= span[1] + 6
    if is_first != first:
        hypr("dispatch layoutmsg swapsplit")
    r = 2 * share if first else 2 * (1 - share)
    hypr(f"dispatch splitratio exact {max(0.1, min(1.9, r)):.3f}")
    # two others share the other side across it: stacked beside a left / right half, side by side
    # under a top / bottom one (movetoroot keeps whatever split they had)
    me, _span = geom()
    if not me:
        return
    others = [k for k in hj("clients") or [] if k["workspace"]["id"] == me["workspace"]["id"]
              and not k["floating"] and k.get("mapped", True) and not k.get("hidden") and k["address"] != addr]
    if len(others) == 2:
        a, b = others
        side_by_side = abs(a["at"][1] - b["at"][1]) <= 6 and abs(a["size"][1] - b["size"][1]) <= 6
        if side_by_side != (orient == "v"):
            focus(a["address"])
            hypr("dispatch layoutmsg togglesplit")
            focus(addr)


def float_to(addr: str, rect: tuple) -> None:
    """A window floated (if it isn't) and sized and moved to a content rect."""
    a = f"address:{addr}"
    k = next((k for k in hj("clients") or [] if k["address"] == addr), None)
    x, y, w, h = rect
    # one batch: floated, sized and moved in the same frame, so it glides there from where it was
    batch(*([f"dispatch setfloating {a}"] if k and not k["floating"] else []),
          f"dispatch resizewindowpixel exact {w} {h},{a}", f"dispatch movewindowpixel exact {x} {y},{a}")


HALVES = {"l": (0, 0, .5, 1), "r": (.5, 0, .5, 1), "u": (0, 0, 1, .5), "d": (0, .5, 1, .5)}
FILL = (0, 0, 1, 1)


def matches(w: dict, r: tuple, g: Geo) -> bool:
    """A window's content rect is r, give or take the gaps."""
    (x, y), (ww, hh) = w["at"], w["size"]
    tol = 2 * g.gi + 10
    return all(abs(p - q) <= tol for p, q in zip((x, y, ww, hh), r, strict=True))


def half_of(w: dict, mon: dict, g: Geo) -> tuple | None:
    """The half of the screen a window fills, if it fills one."""
    return next((f for f in HALVES.values() if matches(w, content(cell(mon, f, g), w, g), g)), None)


def frame_rect(w: dict, g: Geo) -> tuple[float, float, float, float]:
    """A window's frame: its content, the border all round and the title bar on top."""
    b, bar = g.border, (g.bar if has_bar(w) else 0)
    (x, y), (ww, hh) = w["at"], w["size"]
    return x - b, y - b - bar, ww + 2 * b, hh + 2 * b + bar


def pointer_on(w: dict, g: Geo) -> tuple[float, float] | None:
    """Where the pointer is on a window, as fractions of its frame; None when it is off it."""
    c = hj("cursorpos") or {}
    x, y, ww, hh = frame_rect(w, g)
    px, py = (float(c.get("x", -1)) - x) / max(ww, 1), (float(c.get("y", -1)) - y) / max(hh, 1)
    return (px, py) if 0 <= px < 1 and 0 <= py < 1 else None


def carry_pointer(addr: str, rel: tuple[float, float], g: Geo) -> None:
    """The pointer to the same spot on a window a key moved out from under it, so the next touch of
    the mouse doesn't hand focus to whatever window slid in under the pointer. Focus stays put
    while it moves (the window is still on its way: what is under the pointer now isn't it)."""
    k = next((k for k in hj("clients") or [] if k["address"] == addr), None)
    if not k:
        return
    x, y, ww, hh = frame_rect(k, g)
    px = x + min(max(rel[0], .02), .98) * ww
    py = y + min(max(rel[1], .02), .98) * hh
    fm = option("input:follow_mouse", None)
    if fm is None:                       # not read: never "restore" a value we don't know
        hypr(f"dispatch movecursor {round(px)} {round(py)}")
        return
    batch("keyword input:follow_mouse 0", f"dispatch movecursor {round(px)} {round(py)}",
          f"keyword input:follow_mouse {int(fm)}")


def focus(addr: str) -> None:
    """Focus a window without the pointer jumping to it."""
    if (hj("activewindow") or {}).get("address") != addr:
        nw = option("cursor:no_warps", None)
        if nw is None:                   # not read: never "restore" a value we don't know
            hypr(f"dispatch focuswindow address:{addr}")
            return
        batch("keyword cursor:no_warps 1", f"dispatch focuswindow address:{addr}", f"keyword cursor:no_warps {int(nw)}")


def put(w: dict, f: tuple, mon: dict, g: Geo) -> None:
    """The window into part f of its monitor. The whole area is maximized (the bar and gaps stay).
    A half or other split-shaped part goes through the layout when other tiled windows share the
    workspace, a floating window joining it, so nothing ends up hidden under a floating one;
    anything else, or a window alone, is floated there."""
    addr = w["address"]
    if f == FILL:
        focus(addr)
        hypr("dispatch fullscreenstate 1 -1")
        return
    plan = split_plan(f, g)
    if plan and tiled_others(addr, w["workspace"]["id"]):
        if w["floating"]:
            hypr(f"dispatch settiled address:{addr}")
        retile(addr, *plan)
        return
    float_to(addr, content(cell(mon, f, g), {**w, "floating": True}, g))
