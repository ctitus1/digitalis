#!/usr/bin/env python3
"""The Digitalis cursor: Bibata-Modern-Classic recoloured for a mode. Pure Python, no deps.

Bibata Classic is a black body with a white outline. Here the body becomes graphite from the mode's
neutral scale and the outline its accent; the grey in between (anti-aliasing) mixes the two by
luminance and alpha is kept, so edges stay as smooth as the original. The busy spinner's coloured
quarters become four shades of the accent, so it still visibly turns.

Xcursor files are simple: a header, a table of contents, then image chunks of premultiplied ARGB32.
Grey images (all but the two spinners) are recoloured a whole channel at a time with bytes.translate
and big-int adds, which is exact because each byte lane stays in 0..255 (no carry between pixels).

  python3 palette/cursor.py build BODY EDGE LO HI     build the theme for these colours (hex), print its name
  python3 palette/cursor.py name BODY EDGE LO HI      the theme name only (Digitalis-Cursor-<hash>)
  With `large` as a sixth word, the theme with the large pictures too (Digitalis-Cursor-<hash>-large)

Themes go to ~/.icons/Digitalis-Cursor-<hash> (a cache: one per colour set, the KEEP most recently
shown kept) and ~/.icons/Digitalis-Cursor links to the current one, for apps started later.
bin/digitalis applies it on every mode switch; without Bibata nothing changes.
"""
from __future__ import annotations

import colorsys
import hashlib
import os
import re
import shutil
import struct
import sys
import time
from array import array
from pathlib import Path

SRC = Path("/usr/share/icons/Bibata-Modern-Classic")
# In ~/.icons, because libXcursor (X11 and XWayland) searches only ~/.icons, /usr/share/icons and
# /usr/share/pixmaps, unless XCURSOR_PATH is set.
ICONS = Path(os.environ.get("DIGITALIS_CURSOR_DIR", Path.home() / ".icons"))
STABLE = "Digitalis-Cursor"
SIZES = {16, 20, 22, 24, 28, 32, 40, 48, 56, 64}   # Hyprland takes 24 px times the scale rounded up: 24 and 48
# Bibata's others, for a larger pointer. They double a theme, and the 7 ms that Hyprland takes to load it on the thread
# that draws. So a theme has them only where they are needed, and LARGE at the end of its name.
LARGE_SIZES = SIZES | {72, 80, 88, 96}
LARGE = "-large"
# Raise it when the recolouring, ALIASES or HYPR_NAMES change. It is part of the hash in the name.
VERSION = 5
# How many themes to keep, by when each was last shown, beside those of the built-in modes, which
# the caller pins. One takes about 11 MB, and about 0.3 s to build.
KEEP = 4
IMAGE = 0xFFFD0002
# Names that apps ask for and Bibata lacks. An X11 app in a container (Steam's) has no other theme
# to fall back on, and shows X's own font cursor. Pictorial glyphs of X (boat, gumby) stay X's.
ALIASES = {
    "14fef782d02440884392942c11205230": "sb_h_double_arrow",       # Bibata's link is a digit short
    "all-resize": "move", "based_arrow_down": "sb_down_arrow", "based_arrow_up": "sb_up_arrow", "clock": "wait",
    "dnd-no-drop": "dnd_no_drop", "half-busy": "left_ptr_watch", "hand": "hand2", "iron_cross": "cross",
    "size-bdiag": "fd_double_arrow", "size-fdiag": "bd_double_arrow", "sizing": "bd_double_arrow",
    "up_arrow": "sb_up_arrow", "wayland_cursor": "wayland-cursor",
}
# The resize cursors are Bibata's fans: fan and bar at an edge (top_side; n-resize links to it), fan
# and bracket at a corner (top_left_corner; nw-resize links to it). widgets/zones/edges.py uses them
# where Digitalis resizes a window, and Hyprland uses them on its own borders.


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def theme_name(body: str, edge: str, lo: str, hi: str, large: bool = False) -> str:
    key = f"{VERSION}:{body}:{edge}:{lo}:{hi}:{SRC}:{_src_stamp()}".encode()
    return f"{STABLE}-{hashlib.sha1(key).hexdigest()[:8]}{LARGE * large}"


def _src_stamp() -> int:
    try:
        return int((SRC / "cursors" / "left_ptr").stat().st_mtime)
    except OSError:
        return 0


def available() -> bool:
    return (SRC / "cursors" / "left_ptr").is_file()


def built(name: str) -> bool:
    return (ICONS / name / ".complete").exists()


# ── recolouring ───────────────────────────────────────────────────────────────────────────────
class Recolour:
    def __init__(self, body: str, edge: str, lo: str, hi: str):
        self.body, self.edge = _rgb(body), _rgb(edge)
        self.lo, self.hi = _rgb(lo), _rgb(hi)
        # For each channel (r, g, b): F[a] = body * a / 255 (rounded), G[v] = |edge - body| * v /
        # 255 (floored). body * (a - v) + edge * v == F[a] +/- G[v]. With v <= a, no byte leaves 0
        # to 255.
        self.lanes = []
        for bc, ec in zip(self.body, self.edge):
            f = bytes(round(bc * a / 255) for a in range(256))
            g = bytes((abs(ec - bc) * v) // 255 for v in range(256))
            self.lanes.append((f, g, ec >= bc))
        self.memo: dict[int, int] = {0: 0}

    def grey(self, px: bytes, n: int) -> bytes | None:
        """Recolour a grey premultiplied image (b == g == r <= a) fast.

        Return None for any other.
        """
        b, g, r, a = px[0::4], px[1::4], px[2::4], px[3::4]
        if not (b == g == r):
            return None
        # Is it premultiplied? In 16-bit lanes, a + 256 - v keeps bit 8 only if v <= a.
        wa, wv = bytearray(2 * n), bytearray(2 * n)
        wa[0::2], wv[0::2] = a, r
        k = int.from_bytes(b"\x00\x01" * n, "little")
        chk = (int.from_bytes(wa, "little") + k - int.from_bytes(wv, "little")).to_bytes(2 * n, "little")
        if chk[1::2].count(0):
            return None
        out = bytearray(4 * n)
        out[3::4] = a
        for pos, (f, gt, add) in zip((2, 1, 0), self.lanes):     # lanes are r, g, b; bytes are b g r a
            fa = int.from_bytes(a.translate(f), "little")
            gv = int.from_bytes(r.translate(gt), "little")
            out[pos::4] = (fa + gv if add else fa - gv).to_bytes(n, "little")
        return bytes(out)

    def pixel(self, p: int) -> int:
        a = p >> 24
        if a == 0:
            return 0
        r, g, b = (min(255.0, ((p >> s) & 255) * 255 / a) for s in (16, 8, 0))
        lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
        out = [bc + (ec - bc) * lum for bc, ec in zip(self.body, self.edge)]
        chroma = (max(r, g, b) - min(r, g, b)) / 255
        if chroma > 0.02:                       # a spinner's quarter: a shade by its hue
            h = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)[0]
            shade = [lc + (hc - lc) * h for lc, hc in zip(self.lo, self.hi)]
            w = min(1.0, chroma / 0.35)
            out = [o + (s - o) * w for o, s in zip(out, shade)]
        r2, g2, b2 = (max(0, min(a, round(c * a / 255))) for c in out)
        return (a << 24) | (r2 << 16) | (g2 << 8) | b2

    def any(self, px: bytes) -> bytes:
        arr = array("I")
        arr.frombytes(px)
        if sys.byteorder != "little":
            arr.byteswap()
        memo = self.memo
        for p in set(arr).difference(memo):
            memo[p] = self.pixel(p)
        out = array("I", map(memo.__getitem__, arr))
        if sys.byteorder != "little":
            out.byteswap()
        return out.tobytes()


# Bibata fills the corners' fans with blue, red, green and yellow, where every other shape is black.
# They are body and outline like the rest, not quarters of a spinner.
FLAT = {"top_left_corner", "top_right_corner", "bottom_left_corner", "bottom_right_corner"}


def flat(px: bytes, rc: "Recolour") -> bytes:
    """Recolour a shape drawn in one colour with a white outline.

    The colour becomes the body and white the outline. A pixel between them mixes the two by how
    near it is to white.
    """
    arr = array("I")
    arr.frombytes(px)
    if sys.byteorder != "little":
        arr.byteswap()

    def rgb(p):
        a = p >> 24
        return tuple(min(255.0, ((p >> s) & 255) * 255 / a) for s in (16, 8, 0))
    solid = [p for p in arr if p >> 24 == 255 and max(rgb(p)) - min(rgb(p)) > 40]
    if not solid:
        return rc.any(px)
    fill = rgb(max(set(solid), key=solid.count))
    span = sum((255 - f) ** 2 for f in fill) or 1.0
    memo: dict[int, int] = {0: 0}
    for p in set(arr).difference(memo):
        a, c = p >> 24, rgb(p)
        t = max(0.0, min(1.0, sum((ci - f) * (255 - f) for ci, f in zip(c, fill)) / span))
        out = [bc + (ec - bc) * t for bc, ec in zip(rc.body, rc.edge)]
        r2, g2, b2 = (max(0, min(a, round(v * a / 255))) for v in out)
        memo[p] = (a << 24) | (r2 << 16) | (g2 << 8) | b2
    res = array("I", map(memo.__getitem__, arr))
    if sys.byteorder != "little":
        res.byteswap()
    return res.tobytes()


def recolour_file(src: Path, rc: Recolour, sizes: set = SIZES) -> bytes:
    d = src.read_bytes()
    magic, hsize, _ver, ntoc = struct.unpack_from("<4sIII", d, 0)
    if magic != b"Xcur":
        raise ValueError(f"{src}: not an Xcursor file")
    chunks = []
    for i in range(ntoc):
        typ, sub, pos = struct.unpack_from("<III", d, hsize + 12 * i)
        if typ != IMAGE or sub not in sizes:
            continue
        hs, _t, nominal, ver, w, h, xh, yh, delay = struct.unpack_from("<9I", d, pos)
        n = w * h
        px = d[pos + hs: pos + hs + 4 * n]
        new = flat(px, rc) if src.name in FLAT else rc.grey(px, n)
        if new is None:
            new = rc.any(px)
        chunks.append((nominal, struct.pack("<9I", 36, IMAGE, nominal, ver, w, h, xh, yh, delay) + new))
    if not chunks:
        raise ValueError(f"{src}: no images at the kept sizes")
    head = struct.pack("<4sIII", b"Xcur", 16, 0x10000, len(chunks))
    pos = 16 + 12 * len(chunks)
    toc, body = [], []
    for nominal, blob in chunks:
        toc.append(struct.pack("<III", IMAGE, nominal, pos))
        body.append(blob)
        pos += len(blob)
    return head + b"".join(toc) + b"".join(body)


def build(body: str, edge: str, lo: str, hi: str, large: bool = False) -> str:
    """Write the theme for these colours if it isn't cached. Return its name."""
    name = theme_name(body, edge, lo, hi, large)
    dest = ICONS / name
    if built(name):
        return name
    ICONS.mkdir(parents=True, exist_ok=True)
    tmp = ICONS / f".{name}.{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        (tmp / "cursors").mkdir(parents=True)
        rc = Recolour(body, edge, lo, hi)
        links = []
        for f in sorted((SRC / "cursors").iterdir()):
            if f.is_symlink():
                links.append((f.name, os.readlink(f)))
            elif f.is_file():
                (tmp / "cursors" / f.name).write_bytes(recolour_file(f, rc, LARGE_SIZES if large else SIZES))
        for nm, target in [*links, *ALIASES.items()]:       # Bibata's relative links, then ALIASES
            if nm != target and "/" not in target and (tmp / "cursors" / target).exists() \
                    and not (tmp / "cursors" / nm).exists():
                os.symlink(target, tmp / "cursors" / nm)
        (tmp / "index.theme").write_text(
            f"[Icon Theme]\nName={STABLE}\nComment=Bibata Modern Classic in the Digitalis colours "
            f"(body {body}, edge {edge}); generated by palette/cursor.py\nInherits={SRC.name}\n")
        (tmp / ".complete").write_text(f"{time.time()}\n")
        if dest.exists() and not built(name):  # a half-made one: replace it
            shutil.rmtree(dest, ignore_errors=True)
        try:
            tmp.rename(dest)
        except OSError:                         # another run built it: keep that one
            shutil.rmtree(tmp, ignore_errors=True)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return name


# Every name that Hyprland asks a theme for: those of the cursor-shape protocol, which apps use, and
# those for its own borders and corners.
HYPR_NAMES = """default context-menu help pointer progress wait cell crosshair text vertical-text alias copy move no-drop
not-allowed grab grabbing e-resize n-resize ne-resize nw-resize s-resize se-resize sw-resize w-resize ew-resize ns-resize
nesw-resize nwse-resize col-resize row-resize all-scroll zoom-in zoom-out dnd-ask all-resize
left_ptr top_side bottom_side left_side right_side top_left_corner top_right_corner bottom_left_corner bottom_right_corner
fleur""".split()
HYPR = "hyprland"


def for_hyprland(name: str) -> str:
    """Return the theme's name for Hyprland: a folder in it with only what Hyprland asks for.

    Hyprland reads every file of a theme and of those it inherits, on the thread that draws the
    screen. The 290 files of a whole theme with Bibata's take 36 ms, these 45 take 7 ms. Apps keep
    the whole theme. If the folder can't be made, this returns the whole theme's name.
    """
    inside = ICONS / name / HYPR
    if not (inside / "cursors").is_dir():
        tmp = ICONS / name / f".{HYPR}.{os.getpid()}"
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            (tmp / "cursors").mkdir(parents=True)
            for n in HYPR_NAMES:
                if (ICONS / name / "cursors" / n).exists():
                    os.symlink(f"../../cursors/{n}", tmp / "cursors" / n)
            tmp.rename(inside)
        except OSError:
            shutil.rmtree(tmp, ignore_errors=True)
            if not (inside / "cursors").is_dir():             # another run made it
                return name
    return f"{name}/{HYPR}"


LIVE = ("left_ptr", "hand2", "xterm")       # while the hue slider moves: arrow, hand, text


_live_links: list[tuple[str, str]] | None = None


def build_live(body: str, edge: str, lo: str, hi: str, large: bool = False) -> str:
    """Write the cursor for the hue slider while it moves, and return its name.

    It has only the arrow, hand and text shapes, which takes about 2 ms and not 300. Any other shape
    shows as the arrow. It inherits nothing: with the full theme behind it, Hyprland takes 50 ms to
    load it on its main thread, and 7 ms without. Two names take turns, because Hyprland keeps a
    theme that it has loaded by name. It has the sizes of the full theme, or the pointer would shrink.
    """
    global _live_links
    mark = ICONS / f".{STABLE}-live"
    try:
        last = mark.read_text().strip()
    except OSError:
        last = ""
    name = f"{STABLE}-live-{'b' if last.removesuffix(LARGE).endswith('-a') else 'a'}{LARGE * large}"
    dest = ICONS / name
    shutil.rmtree(dest, ignore_errors=True)
    (dest / "cursors").mkdir(parents=True)
    rc = Recolour(body, edge, lo, hi)
    for f in LIVE:
        (dest / "cursors" / f).write_bytes(recolour_file(SRC / "cursors" / f, rc, LARGE_SIZES if large else SIZES))
    if _live_links is None:                         # their aliases: default, arrow, pointer, text
        _live_links = [(f.name, os.readlink(f)) for f in (SRC / "cursors").iterdir()
                       if f.is_symlink() and os.readlink(f) in LIVE]
    for alias, target in _live_links:
        os.symlink(target, dest / "cursors" / alias)
    (dest / "index.theme").write_text(f"[Icon Theme]\nName={STABLE}\nComment=custom slider preview\n")
    mark.write_text(name)
    return name


def link_current(name: str, pinned=()) -> None:
    """Point the stable name, which later apps read from XCURSOR_THEME, at this theme, then prune.

    pinned names themes that are kept, however long ago they were shown.
    """
    try:
        os.utime(ICONS / name)                  # prune keeps those shown last
    except OSError:
        pass
    link = ICONS / STABLE
    if link.is_symlink() and os.readlink(link) == name:
        return
    if link.exists() and not link.is_symlink():
        return                                  # a real theme of that name: leave it
    tmp = ICONS / f".{STABLE}.{os.getpid()}"
    try:
        tmp.unlink()
    except OSError:
        pass
    os.symlink(name, tmp)
    tmp.replace(link)
    prune(keep=name, pinned=pinned)


def prune(keep: str, pinned=()) -> None:
    """Remove all themes but `keep`, the `pinned` ones and the KEEP - 1 shown last before it.

    Also remove what a killed build left (.Digitalis-Cursor-<hash>.<pid>). The built-in modes are
    pinned, because a switch to a mode without its theme shows the old cursor until it is built.
    """
    olds = sorted((d for d in ICONS.glob(f"{STABLE}-*") if d.is_dir() and not d.is_symlink() and d.name != keep
                   and d.name not in pinned and not d.name.startswith(f"{STABLE}-live")),
                  key=lambda d: d.stat().st_mtime, reverse=True)
    for d in olds[KEEP - 1:]:
        shutil.rmtree(d, ignore_errors=True)
    for d in ICONS.glob(f".{STABLE}-*.*"):
        m = re.fullmatch(rf"\.{STABLE}-[0-9a-f]{{8}}(?:{LARGE})?\.(\d+)", d.name)
        if m and d.is_dir() and not d.is_symlink() and not Path(f"/proc/{m.group(1)}").exists():
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) not in (6, 7) or sys.argv[1] not in ("build", "name") or sys.argv[6:] not in ([], ["large"]):
        sys.exit(__doc__)
    wanted = (*sys.argv[2:6], bool(sys.argv[6:]))
    if sys.argv[1] == "name":
        print(theme_name(*wanted))
    else:
        if not available():
            sys.exit(f"{SRC} not found (apt install bibata-cursor-theme)")
        t0 = time.monotonic()
        print(build(*wanted), f"{(time.monotonic() - t0) * 1000:.0f} ms", file=sys.stderr)
