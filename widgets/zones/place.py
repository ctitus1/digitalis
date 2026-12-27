"""Puts a window into a part of the screen, for a drop (zones.py) and for `digitalis snap`.

A part is a fraction of the usable area (fx, fy, fw, fh). That area is the screen without the bar
and the outer gaps, and neighbouring parts have the inner gap between them.

A tiled window takes a half through the layout: it becomes one side of the workspace's root split,
and the others share the rest. A floating window is resized and moved. Hyprland's dwindle layout is
the only one with such splits, so under another one every part is floated.
"""
from __future__ import annotations

import re
import sys
import threading
import time
from pathlib import Path

try:
    from common import hypr as ipc
# `digitalis` loads this by its path, without widgets/ on sys.path.
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common import hypr as ipc
from common import env, xpopup  # noqa: E402

hypr, hj, ask, batch = ipc.request, ipc.get, ipc.ask, ipc.batch     # for those that place windows

# The windows without a title bar: keep these equal to the rules in templates/hypr-plugins.conf.
# They are the boot sequence, the wallpaper manager, the Screens window, the drop-down terminal while
# it floats, and picture-in-picture. Only its title shows that one, as browsers write it in English
# and German.
NO_BAR = ("digitalis.boot", "digitalis.wallpaper", "digitalis.screens")
NO_BAR_FLOATING = ("digitalis.dropdown",)
PIP = re.compile(r"^(Picture.in.[Pp]icture|Bild.im.Bild)$")
THAW_CLASS = "digitalis-thaw"           # widgets/thaw's 1 x 1 window, there for 10 ms


def has_bar(w: dict) -> bool:
    """Return whether the title bar plugin draws a bar on this window."""
    cls = w.get("class") or ""
    return not (cls in NO_BAR or (cls in NO_BAR_FLOATING and w.get("floating"))
                or PIP.search(w.get("title") or ""))


def above(w: dict, g: Geo) -> float:
    """Return the height of what a window has above its content, within its frame.

    That is its title bar, and in a group also Hyprland's groupbar.
    """
    return (g.bar if has_bar(w) else 0) + (g.group if w.get("grouped") else 0)


def ours_to_place(w: dict) -> bool:
    """Return whether the user sees this as a window: not thaw's, and no menu of an X11 app."""
    return w.get("class") != THAW_CLASS and not xpopup.is_popup(w)


def number(o: dict, default: float | None = 0) -> float | None:
    """Return the number in a `getoption` answer, or `default` if there is none."""
    for k in ("int", "float"):
        if k in o:
            return o[k]
    if "custom" in o:
        try:
            return float(str(o["custom"]).split()[0])
        except (ValueError, IndexError):
            pass
    return default


def option(name: str, default: float | None = 0) -> float | None:
    """Return an option's number, or `default` if it can't be read. None tells the two apart."""
    return number(ipc.options(name)[0], default)


def sides(o: dict, default: float) -> tuple[float, float, float, float]:
    """Return a gaps option as (top, right, bottom, left) from one to four values, as in CSS."""
    try:
        v = [float(x) for x in str(o["custom"]).split()] if "custom" in o else [float(o.get("int", default))]
    except (ValueError, TypeError):
        v = [default]
    v = v[:4] or [default]
    # Missing ones: right and bottom are as the top, left is as the right.
    for like in (0, 0, 1)[len(v) - 1:]:
        v.append(v[like])
    return tuple(v)


class Geo:
    """The options that size a part, read once: gaps, border, title bar, and the layout."""

    def __init__(self) -> None:
        bar = "group:groupbar:"
        gaps, inner, border, title, layout, *group = ipc.options(     # one round trip
            "general:gaps_out", "general:gaps_in", "general:border_size", "plugin:hyprbars:bar_height", "general:layout",
            *(bar + n for n in ("enabled", "gaps_out", "height", "gradients", "render_titles", "keep_upper_gap",
                                "indicator_height", "indicator_gap")))
        self.gaps = sides(gaps, 10)                    # top, right, bottom, left
        self.go = self.gaps[0]
        self.gi = number(inner, 4)
        self.border = number(border, 2)
        self.bar = number(title, 0)
        self.group = groupbar_height(*group)
        self.dwindle = layout.get("str") == "dwindle"  # False too if there was no answer: split nothing blindly


def groupbar_height(enabled: dict, gaps_out: dict, height: dict, gradients: dict, titles: dict, upper: dict,
                    indicator: dict, indicator_gap: dict) -> float:
    """Return the height of a group's tab bar over its window, as Hyprland lays it out.

    CHyprGroupBarDecoration has the sum. The arguments are the options of group:groupbar. A stacked
    bar has one row for each window, but counts as one row here.
    """
    if not number(enabled, 1):
        return 0
    gap = number(gaps_out, 2)
    tabs = number(height, 14) if number(gradients, 0) or number(titles, 1) else 0
    # gaps_out is below the tabs, and with keep_upper_gap also above them.
    return gap * (1 + number(upper, 1)) + number(indicator, 3) + number(indicator_gap, 0) + tabs


def logical_width(width: int, height: int, sc: float) -> float:
    """Return the logical width of a screen, from a scale that Hyprland gives to two decimals.

    1.333… comes as 1.33, and 2560 / 1.33 is 1924.8, but the screen is 1920 wide. Scales go in steps
    of 1/120 (wp-fractional-scale), and Hyprland takes only one that gives a whole size. So this
    looks for such a step that rounds to the given scale. Without one, it is width / scale.
    """
    for k in sorted(range(round(sc * 120) - 2, round(sc * 120) + 3), key=lambda k: abs(k - sc * 120)):
        if k > 0 and round(k / 120, 2) == round(sc, 2) and (width * 120) % k == 0 and (height * 120) % k == 0:
            return width * 120 / k
    return width / sc


def logical(m: dict) -> dict:
    """Add a screen's size in logical pixels (lw, lh) to it, and return it."""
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
    """Return a part's frame, with border and title bar. Its inner sides leave the inner gap."""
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
    """Return the rectangle of a window's content for that of its frame.

    `w` is the window as it will be. Only its class, title, floating and grouped count (above).
    """
    b, bar = g.border, above(w, g)
    x, y, w, h = r
    return round(x + b), round(y + b + bar), round(w - 2 * b), round(h - 2 * b - bar)


def split_plan(f: tuple, g: Geo | None = None) -> tuple[str, bool, float] | None:
    """Return how the root split makes this part: (orientation, window first?, its share).

    None means that it can't, or that another layout is in use (`g`, if given).
    """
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
    """Return how many other tiled windows share the workspace."""
    return sum(1 for k in hj("clients") or [] if k["workspace"]["id"] == ws and not k["floating"]
               and k.get("mapped", True) and not k.get("hidden") and k["address"] != addr)


def retile(addr: str, orient: str, first: bool, share: float, before: tuple[str, ...] = ()) -> None:
    """Make the window one side of its workspace's root split.

    Args:
        orient: "h" for side by side, "v" for stacked.
        first: Left or top.
        share: Its fraction of the space.
        before: Requests to send with the first step, such as settiled, so that no frame shows
            them alone.
    """
    # togglesplit, swapsplit and splitratio act on the split of the focused window. At the root,
    # that may be the window itself, or the other one of two. Otherwise the window gets focus for
    # them (hop). All of it is decided by one look after movetoroot and sent in one request, so that
    # the windows glide straight to their places.
    res = ask(*before, f"dispatch layoutmsg movetoroot address:{addr}", "j/activewindow", "j/clients")
    act = next((r.get("address") for r in res if isinstance(r, dict)), None)
    cl = next((r for r in res if isinstance(r, list)), None)
    me, span, others = _root_side(cl, addr)
    if not me:
        return
    (x, y), (w, h) = me["at"], me["size"]
    full_h = y <= span[1] + 6 and y + h >= span[3] - 6
    full_w = x <= span[0] + 6 and x + w >= span[2] - 6
    cur = "h" if full_h and not full_w else "v" if full_w and not full_h else None
    is_first = x <= span[0] + 6 if (cur or orient) == "h" else y <= span[1] + 6   # a turn keeps the order
    r = 2 * share if first else 2 * (1 - share)
    cmds = (["dispatch layoutmsg togglesplit"] if cur and cur != orient else []) + \
           (["dispatch layoutmsg swapsplit"] if is_first != first else []) + \
           [f"dispatch splitratio exact {max(0.1, min(1.9, r)):.3f}"]
    still, back = [], []
    if act != addr and not (len(others) == 1 and others[0]["address"] == act):
        still, back = hop(addr, act)
    res = ask(*still, *cmds, *back, "j/activewindow", "j/clients")
    # Two others share the other side: stacked beside a left or right half, side by side at a top or
    # bottom one. movetoroot keeps the split that they had, so turn it if needed. That needs focus
    # on one of them.
    act = next((r.get("address") for r in res if isinstance(r, dict)), None)
    me, _span, others = _root_side(next((r for r in res if isinstance(r, list)), None), addr)
    if me and len(others) == 2:
        a, b = others
        side_by_side = abs(a["at"][1] - b["at"][1]) <= 6 and abs(a["size"][1] - b["size"][1]) <= 6
        if side_by_side != (orient == "v"):
            if act in (a["address"], b["address"]):
                batch("dispatch layoutmsg togglesplit")
            else:
                still, back = hop(a["address"], act)
                batch(*still, "dispatch layoutmsg togglesplit", *back)


def _root_side(cl: list | None, addr: str) -> tuple[dict | None, tuple | None, list]:
    """Return the window, the span of its workspace's tiled windows, and the others among them."""
    me = next((k for k in cl or [] if k["address"] == addr), None)
    if not me or me["floating"]:
        return None, None, []
    ws = [k for k in cl if k["workspace"]["id"] == me["workspace"]["id"] and not k["floating"]
          and k.get("mapped", True) and not k.get("hidden")]
    span = (min(k["at"][0] for k in ws), min(k["at"][1] for k in ws),
            max(k["at"][0] + k["size"][0] for k in ws), max(k["at"][1] + k["size"][1] for k in ws))
    return me, span, [k for k in ws if k["address"] != addr]


# A tag of widgets/common/modal.py. Its rule in templates/hyprland-colors.conf gives a window the
# border of an unfocused one, also while it has focus.
BEHIND = "digitalis-behind"


def hop(addr: str, back: str | None) -> tuple[list[str], list[str]]:
    """Return the requests before and after a command that acts only on the focused window.

    Before: keep the pointer still and focus the window. After: focus `back`, if given, and restore
    cursor:no_warps. The window has the tag BEHIND meanwhile.
    """
    # WORKAROUND(hyprland 0.53, docs/decisions/0028-moving-one-line.md): a border fades from the
    # colour that was set last, not from the one on the screen. A focus there and back, even in one
    # batch, lit the border in the accent for 300 ms. The commands for splits take no window.
    nw = option("cursor:no_warps", None)
    pre = [f"dispatch tagwindow +{BEHIND} address:{addr}", f"dispatch focuswindow address:{addr}"]
    post = ([f"dispatch focuswindow address:{back}"] if back and back != addr else []) + \
        [f"dispatch tagwindow -{BEHIND} address:{addr}"]
    if nw is None:                       # not read, so don't restore a guess
        return pre, post
    return ["keyword cursor:no_warps 1", *pre], [*post, f"keyword cursor:no_warps {int(nw)}"]


# WORKAROUND(hyprland 0.53, docs/develop/windows.md#what-digitalis-adds): asked for less than an app's
# smallest size, Hyprland takes it, and a frame later enlarges the window again and moves it by half of
# that. It tells nobody the smallest size, so it shows only then. Its own resize by mouse knows it.
def settle(addr: str, rect: tuple, back: tuple | None = None, wait: float = 0.4) -> None:
    """Move a floating window back if Hyprland enlarges it to its smallest size.

    `rect` is what it has just been asked to be. A window that would then leave the screen keeps its
    right or lower edge instead. It takes up to `wait` seconds, and ends as soon as something else has moved or
    sized the window. `back` is where a window belongs that several presses of a key may have moved.
    """
    (rx, ry, w, h), (x, y) = rect, back or rect[:2]
    begun = time.monotonic()
    end, last = begun + wait, begun + wait + 2
    while time.monotonic() < min(end, last):
        if (clients := hj("clients")) is None:              # a busy Hyprland: ask again
            time.sleep(0.05)
            end += 0.05
            continue
        k = next((k for k in clients if k["address"] == addr), None)
        if not k or not k["floating"]:
            return
        (xx, yy), (ww, hh) = k["at"], k["size"]
        if ww > w + 1 or hh > h + 1:
            dx, dy = max(0, ww - w) / 2, max(0, hh - h) / 2
            if back:                                        # up to eight presses, each by its half
                ours = abs(x - xx) <= 8 * dx + 2 and abs(y - yy) <= 8 * dy + 2
            else:
                ours = abs(rx - dx - xx) <= 2 and abs(ry - dy - yy) <= 2
            if not ours:
                return
            m = next((logical(m) for m in hj("monitors") or [] if m["id"] == k["monitor"]), None)
            if m and x + ww > m["x"] + m["lw"]:
                x = max(m["x"], x + w - ww)
            if m and y + hh > m["y"] + m["lh"]:
                y = max(m["y"], y + h - hh)
            if [x, y] != k["at"]:
                try:
                    batch(f"dispatch movewindowpixel exact {round(x)} {round(y)},address:{addr}")
                except TimeoutError:                        # look whether it has arrived
                    continue
            return
        time.sleep(0.01 if time.monotonic() - begun < 0.4 else 0.05)    # a busy app answers late


# Where a window was before the keys resized it, until half a second after settle().
_kept: dict[str, list] = {}


def resize_key(dx: int, dy: int) -> None:
    """Resize the focused window by a step. The answer to the same request says what it was asked to be.

    A floating window grows as far as the edge of the usable area, so that its title bar stays in reach.
    """
    was, mon = focused()
    if was and mon and was["floating"] and (dx > 0 or dy > 0):
        ax, ay, aw, ah = area(mon, g := Geo())
        x, y, fw, fh = frame_rect(was, g)
        dx, dy = min(dx, max(0, round(ax + aw - x - fw))), min(dy, max(0, round(ay + ah - y - fh)))
        if not dx and not dy:
            return
    try:
        w = next((a for a in ask(f"dispatch resizeactive {dx} {dy}", "j/activewindow") if isinstance(a, dict) and "at" in a), None)
    except TimeoutError:                                    # a busy Hyprland does it all the same
        w = was and {**was, "size": [was["size"][0] + dx, was["size"][1] + dy]}
    if not w or not w["floating"]:
        return
    addr = w["address"]
    at = _kept[addr] = [*(_kept.get(addr) or (was or w)["at"])]     # a new list, so that only the last thread drops it

    def wait() -> None:
        settle(addr, (*w["at"], *w["size"]), tuple(at), wait=1.5)
        time.sleep(0.5)                                     # a look that came too late: the next press repairs it
        if _kept.get(addr) is at:
            del _kept[addr]

    threading.Thread(target=wait, daemon=True).start()


STEP = 40                               # px that a key moves a floating window
REPEAT = 0.12                           # s: a shorter pause is a key held down
_moved = 0.0


def focused() -> tuple[dict | None, dict | None]:
    """Return the window with the focus and its screen, with its logical size."""
    w, mons = ipc.answers("activewindow", "monitors")
    if not w or not w.get("address"):
        return None, None
    return w, next((logical(m) for m in mons or [] if m["id"] == w["monitor"]), None)


def beyond(mon: dict, side: str) -> dict | None:
    """Return the screen next to this one on a side, the nearest first."""
    mx, my = mon["x"] + mon["lw"] / 2, mon["y"] + mon["lh"] / 2
    out = []
    for m in (logical(m) for m in hj("monitors") or [] if m["id"] != mon["id"] and not m.get("disabled")):
        dx, dy = m["x"] + m["lw"] / 2 - mx, m["y"] + m["lh"] / 2 - my
        way = {"l": -dx, "r": dx, "u": -dy, "d": dy}[side]
        across = abs(dy if side in "lr" else dx)
        if way > 0 and way >= across * .5:
            out.append((way + across, m["name"], m))
    return min(out)[2] if out else None


def beside(w: dict) -> list[dict]:
    """Return the other windows that are visible on a window's workspace."""
    return [k for k in hj("clients") or [] if k["workspace"]["id"] == w["workspace"]["id"] and k["address"] != w["address"]
            and k.get("mapped", True) and not k.get("hidden") and ours_to_place(k)]


def toward(w: dict, others: list[dict], side: str) -> dict | None:
    """Return the nearest of the others on that side of a window, by their middles. A tile in the way counts by its edge."""
    a, sign = (0 if side in "lr" else 1), (1 if side in "rd" else -1)
    mid = lambda k, i: k["at"][i] + k["size"][i] / 2  # noqa: E731
    found = []
    for k in others:
        along, across = sign * (mid(k, a) - mid(w, a)), abs(mid(k, 1 - a) - mid(w, 1 - a))
        gap = k["at"][a] - w["at"][a] - w["size"][a] if sign > 0 else w["at"][a] - k["at"][a] - k["size"][a]
        if along > 0 and (w["floating"] or gap >= 0) and across < (k["size"][1 - a] + w["size"][1 - a]) / 2:
            found.append((along + across, k["address"], k))
    return min(found)[2] if found else None


def focus_key(side: str) -> None:
    """Leave a floating window for the one on that side, for Super+arrow.

    Hyprland's movefocus has run already. From a floating window it finds only floating ones.
    """
    w, _mon = focused()
    if w and w["floating"] and not w.get("fullscreen") and (k := toward(w, beside(w), side)):
        batch(f"dispatch focuswindow address:{k['address']}", f"dispatch alterzorder top,address:{k['address']}")


def move_key(side: str) -> None:
    """Move the focused window one way, for Super+Alt+arrow (l, r, u or d).

    A tile changes places with the one there, on the same screen. A floating window goes a step, at
    most to the edge. From the edge, either goes on to the screen beside it. A key held down moves no
    tile, and carries nothing over to another screen.
    """
    global _moved
    held, _moved = time.monotonic() - _moved < REPEAT, time.monotonic()
    w, mon = focused()
    if not w or not mon or w.get("fullscreen"):
        return
    a = f"address:{w['address']}"
    if w["floating"]:
        ax, ay, aw, ah = area(mon, g := Geo())
        x, y, fw, fh = frame_rect(w, g)
        dx, dy = {"l": (-STEP, 0), "r": (STEP, 0), "u": (0, -STEP), "d": (0, STEP)}[side]
        # Never past the edge, but one that is past it already may come back.
        dx = max(dx, min(0, ax - x)) if dx < 0 else min(dx, max(0, ax + aw - x - fw))
        dy = max(dy, min(0, ay - y)) if dy < 0 else min(dy, max(0, ay + ah - y - fh))
        if round(dx) or round(dy):
            hypr(f"dispatch movewindowpixel {round(dx)} {round(dy)},{a}")
            return
    elif held:
        return
    elif toward(w, [k for k in beside(w) if not k["floating"]], side):
        hypr(f"dispatch swapwindow {side}")
        return
    if not held and (to := beyond(mon, side)):
        hypr(f"dispatch movewindow mon:{to['name']}")


def stepped(w: dict, taken: list, mon: dict | None) -> tuple[int, int] | None:
    """Return a place 32 px or more further on for a window that would lie exactly on another, or None if it doesn't."""
    (x, y), (ww, wh) = w["at"], w["size"]
    if not mon or not any(abs(ox - x) <= 24 and abs(oy - y) <= 24 for ox, oy in taken):
        return None
    ax, ay, aw, ah = area(logical(mon), Geo())
    for i in range(1, 12):
        nx, ny = x + 32 * i, y + 32 * i
        if nx + ww > ax + aw or ny + wh > ay + ah:
            break
        if not any(abs(ox - nx) <= 24 and abs(oy - ny) <= 24 for ox, oy in taken):
            return nx, ny
    return None


# A tile narrower or lower than this can't be used. A new window goes to the largest tile instead.
SMALL = (280, 160)


def unsqueeze(new: dict, clients: list) -> None:
    """Move a new tile that came out too small to use beside the largest one, which it halves.

    Hyprland halves the focused tile each time, down to nothing.
    """
    tiles = [k for k in clients if k["workspace"]["id"] == new["workspace"]["id"] and not k["floating"] and k.get("mapped", True)
             and not k.get("hidden") and not k.get("fullscreen") and k["address"] != new["address"] and not k.get("grouped")]
    if new.get("grouped") or (new["size"][0] >= SMALL[0] and new["size"][1] >= SMALL[1]) or len(tiles) < 2 or not Geo().dwindle:
        return
    big = max(tiles, key=lambda k: k["size"][0] * k["size"][1])
    if big["size"][0] * big["size"][1] < 2 * new["size"][0] * new["size"][1]:
        return
    act = (hj("activewindow") or {}).get("address")
    still, back = hop(big["address"], act if act != big["address"] else new["address"])
    batch(f"dispatch setfloating address:{new['address']}", *still, f"dispatch settiled address:{new['address']}", *back)


def float_to(addr: str, rect: tuple) -> None:
    """Float a window, if it isn't floating, and give its content this rectangle."""
    a = f"address:{addr}"
    k = next((k for k in hj("clients") or [] if k["address"] == addr), None)
    x, y, w, h = rect
    # One batch, so that it glides from where it was.
    batch(*([f"dispatch setfloating {a}"] if k and not k["floating"] else []),
          f"dispatch resizewindowpixel exact {w} {h},{a}", f"dispatch movewindowpixel exact {x} {y},{a}")
    threading.Thread(target=settle, args=(addr, rect, None, 1.5)).start()     # not a daemon: `digitalis snap` waits for it


def put_back(addr: str, home: dict) -> None:
    """Put a window back to where it was before a drag: its `at`, `size`, `floating` and `workspace`.

    A tile goes back beside the window that took over its place. If that was more than one, the tile can
    only be one side of the whole workspace again, and otherwise goes where the pointer is.
    """
    a = f"address:{addr}"
    (x, y), (w, h) = home["at"], home["size"]
    if home["floating"]:
        if not next((k["floating"] for k in hj("clients") or [] if k["address"] == addr), False):
            return                                  # a tile, seen too late: this would squeeze the others
        batch(f"dispatch resizewindowpixel exact {w} {h},{a}", f"dispatch movewindowpixel exact {x} {y},{a}")
        return
    clients = next((r for r in ask("dispatch event digitalis:snap", f"dispatch setfloating {a}", "j/clients") if isinstance(r, list)), [])
    tiles = [k for k in clients if k["workspace"]["id"] == home["workspace"]["id"] and not k["floating"] and k.get("mapped", True)
             and not k.get("hidden") and k["address"] != addr]
    took = [k for k in tiles if min(x + w, k["at"][0] + k["size"][0]) - max(x, k["at"][0]) > 12
            and min(y + h, k["at"][1] + k["size"][1]) - max(y, k["at"][1]) > 12]
    if len(took) == 1 and Geo().dwindle and (at := part_of(took[0], x, y, w, h, Geo())):
        still, back = hop(took[0]["address"], addr)
        batch(*still, f"dispatch layoutmsg preselect {at[0]}", f"dispatch settiled {a}", f"dispatch splitratio exact {at[1]:.4f}", *back)
        return
    if len(took) > 1 and Geo().dwindle:
        x0, y0 = min(k["at"][0] for k in tiles), min(k["at"][1] for k in tiles)
        all_of = {**took[0], "at": (x0, y0), "size": (max(k["at"][0] + k["size"][0] for k in tiles) - x0, max(k["at"][1] + k["size"][1] for k in tiles) - y0)}
        if at := part_of(all_of, x, y, w, h, Geo()):
            first, before = at[0] in "lu", [f"dispatch settiled {a}"]
            one = min(tiles, key=lambda k: k["at"])
            if len(tiles) == 2 and (its := part_of(all_of, *one["at"], *one["size"], Geo())) and its[0] in "lu":
                # movetoroot changes the window for the other branch. From here, that keeps the order of the two.
                still, back = hop(one["address"], addr)
                before = [*still, f"dispatch layoutmsg preselect {'r' if its[0] == 'l' else 'd'}", *before, f"dispatch splitratio exact {its[1]:.4f}", *back]
            return retile(addr, "h" if at[0] in "lr" else "v", first, at[1] / 2 if first else 1 - at[1] / 2, tuple(before))
    batch(f"dispatch settiled {a}")


def part_of(k: dict, x: float, y: float, w: float, h: float, g: Geo) -> tuple[str, float] | None:
    """Return the side of a tile that a rectangle was, and the ratio of that split as `splitratio` takes it."""
    (kx, ky), (kw, kh) = k["at"], k["size"]
    near = lambda *pairs: all(abs(p - q) <= 12 for p, q in pairs)  # noqa: E731
    between = 2 * (g.gi + g.border)                         # from one's content to the other's
    across, down = 2 * (w + between) / (kw + between), 2 * (h + between + above(k, g)) / (kh + between + above(k, g))
    if near((y, ky), (h, kh)):
        return ("l", across) if near((x, kx)) else ("r", 2 - across) if near((x + w, kx + kw)) else None
    if near((x, kx), (w, kw)):
        return ("u", down) if near((y, ky)) else ("d", 2 - down) if near((y + h, ky + kh)) else None
    return None


HALVES = {"l": (0, 0, .5, 1), "r": (.5, 0, .5, 1), "u": (0, 0, 1, .5), "d": (0, .5, 1, .5)}
FILL = (0, 0, 1, 1)


def matches(w: dict, r: tuple, g: Geo) -> bool:
    """Return whether a window's content fills `r`, give or take the gaps."""
    (x, y), (ww, hh) = w["at"], w["size"]
    tol = 2 * g.gi + 10
    return all(abs(p - q) <= tol for p, q in zip((x, y, ww, hh), r, strict=True))


def fitted(w: dict, mon: dict, g: Geo) -> tuple[int, int, int, int] | None:
    """Return a rectangle for a floating window that is larger than the usable area, or None.

    It is centred. A side that is too long gets the share that a new window has (Zones.on_open).
    """
    ax, ay, aw, ah = area(mon, g)
    _x, _y, fw, fh = frame_rect(w, g)
    if fw <= aw + 1 and fh <= ah + 1:
        return None
    fw, fh = aw * .62 if fw > aw + 1 else fw, ah * .7 if fh > ah + 1 else fh
    return content((round(ax + (aw - fw) / 2), round(ay + (ah - fh) / 2), fw, fh), w, g)


def covers(w: dict, mon: dict) -> bool:
    """Return whether a floating window is as large as its screen, as a borderless fullscreen game is."""
    return w["size"][0] >= mon["lw"] - 1 and w["size"][1] >= mon["lh"] - 1


def inside(w: dict, mon: dict, g: Geo) -> tuple[int, int, int, int] | None:
    """Return the nearest rectangle for a floating window that is partly off the usable area, or None.

    One that covers the whole screen stays.
    """
    if covers(w, mon):
        return None
    if r := fitted(w, mon, g):
        return r
    ax, ay, aw, ah = area(mon, g)
    x, y, fw, fh = frame_rect(w, g)
    # The outer gaps are free: only what is past the screen or under the bar comes back.
    gt, gr, gb, gl = g.gaps
    if x >= ax - gl - 1 and y >= ay - gt - 1 and x + fw <= ax + aw + gr + 1 and y + fh <= ay + ah + gb + 1:
        return None
    return content((round(min(max(x, ax), ax + aw - fw)), round(min(max(y, ay), ay + ah - fh)), fw, fh), w, g)


def half_of(w: dict, mon: dict, g: Geo) -> tuple | None:
    """Return the half of the screen that a window fills, or None."""
    return next((f for f in HALVES.values() if matches(w, content(cell(mon, f, g), w, g), g)), None)


def frame_rect(w: dict, g: Geo) -> tuple[float, float, float, float]:
    """Return a window's frame: its content with the border and the title bar."""
    b, bar = g.border, above(w, g)
    (x, y), (ww, hh) = w["at"], w["size"]
    return x - b, y - b - bar, ww + 2 * b, hh + 2 * b + bar


def pointer_on(w: dict, g: Geo) -> tuple[float, float] | None:
    """Return where the pointer is on a window as fractions of its frame, or None if it isn't."""
    c = hj("cursorpos") or {}
    x, y, ww, hh = frame_rect(w, g)
    px, py = (float(c.get("x", -1)) - x) / max(ww, 1), (float(c.get("y", -1)) - y) / max(hh, 1)
    return (px, py) if 0 <= px < 1 and 0 <= py < 1 else None


def carry_pointer(addr: str, rel: tuple[float, float], g: Geo) -> None:
    """Move the pointer to the same spot on a window that a key has moved.

    Otherwise the next touch of the mouse would focus the window that is under it now. follow_mouse
    is off for the warp, because this window is still on its way there.
    """
    k = next((k for k in hj("clients") or [] if k["address"] == addr), None)
    if not k:
        return
    x, y, ww, hh = frame_rect(k, g)
    px = x + min(max(rel[0], .02), .98) * ww
    py = y + min(max(rel[1], .02), .98) * hh
    fm = option("input:follow_mouse", None)
    if fm is None:                       # not read, so don't restore a guess
        hypr(f"dispatch movecursor {round(px)} {round(py)}")
        return
    batch("keyword input:follow_mouse 0", f"dispatch movecursor {round(px)} {round(py)}",
          f"keyword input:follow_mouse {int(fm)}")


def focus(addr: str) -> None:
    """Focus a window, and leave the pointer where it is."""
    if (hj("activewindow") or {}).get("address") != addr:
        nw = option("cursor:no_warps", None)
        if nw is None:                   # not read, so don't restore a guess
            hypr(f"dispatch focuswindow address:{addr}")
            return
        batch("keyword cursor:no_warps 1", f"dispatch focuswindow address:{addr}", f"keyword cursor:no_warps {int(nw)}")


def put(w: dict, f: tuple, mon: dict, g: Geo) -> None:
    """Put a window into part `f` of its screen.

    FILL maximises it, with the bar and the gaps still visible. A half, or another part that a split
    can make, goes through the layout if there are other tiled windows. A floating window joins
    them, so that none of them is hidden under it. A window alone, or in any other part, is floated.
    """
    addr = w["address"]
    if f == FILL:
        focus(addr)
        hypr("dispatch fullscreenstate 1 -1")
        return
    plan = split_plan(f, g)
    if plan and tiled_others(addr, w["workspace"]["id"]):
        retile(addr, *plan, before=(f"dispatch settiled address:{addr}",) if w["floating"] else ())
        return
    float_to(addr, content(cell(mon, f, g), {**w, "floating": True}, g))


def half_key(side: str) -> None:
    """Put the focused window on a half of the screen, for Super+Shift+arrow (l, r, u or d).

    On that half already, it is maximised. From there, any arrow takes it to its half. A pointer
    that was on the window moves along to the same spot, so that the window keeps focus.
    """
    f = HALVES[side]
    try:
        if 0 <= time.time() - (env.runtime_dir() / "overview").stat().st_mtime < 1.5:
            return                                      # the overview is open, so the windows stay
    except OSError:
        pass
    w = hj("activewindow") or {}
    if not w.get("address"):
        return
    mon = next((m for m in hj("monitors") or [] if m["id"] == w["monitor"]), None)
    if not mon:
        return
    logical(mon)
    g = Geo()
    rel = pointer_on(w, g)
    try:
        hypr("dispatch event digitalis:snap")            # tells the zones that a key moves these
    except OSError:
        pass
    if int(w.get("fullscreen", 0) or 0):
        hypr("dispatch fullscreenstate 0 -1")            # leave maximised or fullscreen first
        w = hj("activewindow") or w
        put(w, f, mon, g)
    elif half_of(w, mon, g) == f:
        put(w, FILL, mon, g)                             # there already
    else:
        put(w, f, mon, g)
    if rel:
        carry_pointer(w["address"], rel, g)
