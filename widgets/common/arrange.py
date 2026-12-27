"""Where the screens lie on the desktop: their rectangles, and how one is put against the others.

Hyprland takes any place for a screen. With a gap between two the pointer can't cross, and where two
overlap both show the same windows. So each screen touches another, and none overlap.

A rectangle is (x, y, width, height) in logical pixels: the resolution divided by the scale, and
turned. A screen is a row of `digitalis display json`, or a dict with the same settings.
"""
from __future__ import annotations

from collections.abc import Iterable

Rect = tuple[int, int, int, int]
# The scales on offer, the usual ones first. Hyprland takes only one that gives whole logical pixels,
# and warns otherwise.
SCALES = ("1", "1.25", "1.5", "2", "2.5", "3", "1.6", "1.3333", "1.6667", "1.2", "1.875")
APART = 0.24                # between two of them
LEAST_TOUCH = 64            # px of edge that two neighbours share at least


def mode(res: str) -> tuple[int, int, float]:
    """Return the width, height and refresh rate of a mode such as 1920x1080@60. No rate is 0."""
    size, _, hz = res.partition("@")
    w, _, h = size.partition("x")
    try:
        return int(w), int(h), float(hz or 0)
    except ValueError:                                  # preferred, highres, highrr
        return 0, 0, 0.0


def exact(scale: str) -> float:
    """Return a scale as Hyprland uses it, in steps of 1/120."""
    try:
        return max(30, round(float(scale) * 120)) / 120
    except ValueError:
        return 1.0


def scales(res: str) -> list[str]:
    """Return the scales to offer for a resolution, 100% always among them."""
    w, h, _hz = mode(res)
    whole = lambda n, s: abs(n / exact(s) - round(n / exact(s))) < 1e-6
    # Less than 640 by 360 logical pixels is of no use to a desktop.
    fits = [s for s in SCALES if s == "1" or (whole(w, s) and whole(h, s) and w / exact(s) >= 640 and h / exact(s) >= 360)]
    out: list[str] = []
    for s in fits:
        if all(abs(float(s) - float(o)) >= APART for o in out):
            out.append(s)
    return sorted(out, key=float)


def size(v: dict) -> tuple[int, int]:
    """Return a screen's logical size from its settings."""
    w, h, _hz = mode(v.get("res") or "")
    s = exact(v.get("scale") or "1")
    w, h = round((w or 1920) / s), round((h or 1080) / s)
    return (h, w) if v.get("turn", 0) % 2 else (w, h)


def logical(m: dict) -> tuple[int, int]:
    """Return the logical size of a screen as `hyprctl monitors` lists it."""
    return size({"res": f"{m['width']}x{m['height']}", "scale": str(m["scale"]), "turn": m["transform"]})


def place(v: dict) -> tuple[int, int] | None:
    """Return where a screen's settings put it, or None."""
    x, _, y = (v.get("at") or "").partition("x")
    try:
        return int(x), int(y)
    except ValueError:
        return None


def overlap(a: Rect, b: Rect) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def touch(a: Rect, b: Rect) -> bool:
    """Return whether two screens share enough of an edge for the pointer to cross."""
    across = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    down = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    beside = a[0] + a[2] == b[0] or b[0] + b[2] == a[0]
    above = a[1] + a[3] == b[1] or b[1] + b[3] == a[1]
    return beside and down >= min(LEAST_TOUCH, a[3], b[3]) or above and across >= min(LEAST_TOUCH, a[2], b[2])


def snap(r: Rect, others: Iterable[Rect], pull: int = 0) -> Rect:
    """Return `r` moved the shortest way to a place against one of the others, over none of them.

    Within `pull` px of a neighbour's corner or middle, it lines up with that.
    """
    others = list(others)
    if not others:
        return (0, 0, r[2], r[3])
    x, y, w, h = r

    def slide(at: int, long: int, lo: int, span: int) -> list[int]:
        """Places along a neighbour's edge: the one nearest to `at`, and the ones that line up."""
        least = min(LEAST_TOUCH, long, span)
        near = min(max(at, lo - long + least), lo + span - least)
        lined = [lo, lo + span - long, lo + (span - long) // 2]
        # Further places, past the corners, for when another screen is in the way.
        far = [lo - long + least, lo + span - least]
        close = [p for p in lined if abs(p - at) <= pull]
        return (sorted(close, key=lambda p: abs(p - at))[:1] or [near]) + lined + far

    spots = []
    for ox, oy, ow, oh in others:
        spots += [(px, py) for px in (ox - w, ox + ow) for py in slide(y, h, oy, oh)]
        spots += [(px, py) for py in (oy - h, oy + oh) for px in slide(x, w, ox, ow)]
    # Against two at once: an edge of one, level with an edge of another.
    xs = {p for ox, _oy, ow, _oh in others for p in (ox - w, ox + ow)}
    ys = {p for _ox, oy, _ow, oh in others for p in (oy - h, oy + oh)}
    spots += [(px, py) for px in xs for py in ys]
    free = [(px, py, w, h) for px, py in spots
            if not any(overlap((px, py, w, h), o) for o in others) and any(touch((px, py, w, h), o) for o in others)]
    return min(free, key=lambda s: (s[0] - x) ** 2 + (s[1] - y) ** 2)


def settle(rects: dict[str, Rect], first: str = "") -> dict[str, Rect]:
    """Return the rectangles with every overlap and gap closed, and the top left corner at 0, 0.

    `first` stays where it is and the others move to it, the nearest first.
    """
    if not rects:
        return {}
    todo = dict(rects)
    first = first if first in todo else min(todo, key=lambda k: (todo[k][0] ** 2 + todo[k][1] ** 2, k))
    done = {first: todo.pop(first)}

    def away(r: Rect) -> float:
        return min(max(r[0] - o[0] - o[2], o[0] - r[0] - r[2], 0) ** 2 + max(r[1] - o[1] - o[3], o[1] - r[1] - r[3], 0) ** 2 for o in done.values())
    while todo:
        k = min(todo, key=lambda k: (away(todo[k]), k))
        r = todo.pop(k)
        fits = not any(overlap(r, o) for o in done.values()) and any(touch(r, o) for o in done.values())
        done[k] = r if fits else snap(r, done.values())
    x0, y0 = min(r[0] for r in done.values()), min(r[1] for r in done.values())
    return {k: (done[k][0] - x0, done[k][1] - y0, done[k][2], done[k][3]) for k in rects}


def arrange(screens: dict[str, dict], first: str = "") -> dict[str, Rect]:
    """Return where each screen with a desktop of its own goes. One without a place goes to the right."""
    own = {k: v for k, v in screens.items() if v.get("as", "extend") in ("", "extend")}
    placed = {k: (*at, *size(v)) for k, v in own.items() if (at := place(v)) is not None}
    for k, v in own.items():
        if k not in placed:
            right = max(placed.values(), key=lambda r: r[0] + r[2], default=(0, 0, 0, 0))
            placed[k] = (right[0] + right[2], right[1], *size(v))
    return {k: r for k, r in settle({k: placed[k] for k in own}, first).items()}
