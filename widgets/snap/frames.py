"""Freeze the screens for a capture: their pixels, their windows, and when those stop moving."""
from __future__ import annotations

import math
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from fractions import Fraction

from common import modal
from common.hypr import follow, request
from common.hypr import get as hj
from files import notify
from gi.repository import Gdk, GLib


def gdk_monitor(name: str) -> Gdk.Monitor | None:
    """Return GDK's monitor for a Hyprland output name, which is also its connector, or None."""
    return next((g for g in Gdk.Display.get_default().get_monitors() if g.get_connector() == name), None)


def unlocked() -> bool:
    """Ask Hyprland whether the session is unlocked. No answer counts as locked.

    logind hears of a lock only once it is up, and never of hyprlock's. If Hyprland doesn't answer,
    this tells the user why there is no capture.
    """
    for _ in range(3):                   # a busy computer can be late, and a picture would be lost
        if (locked := (hj("locked") or {}).get("locked")) is not None:
            break
    if locked:
        print("snap: the session is locked: no capture", file=sys.stderr, flush=True)
    elif locked is None:
        notify("Nothing was captured", "Hyprland didn't say whether the screen is locked.", urgency="critical")
    return locked is False


def screen_sizes() -> dict[str, tuple[int, int]]:
    """Return the size of each output in logical px, by its connector. Call it on the UI thread."""
    out = {}
    for g in Gdk.Display.get_default().get_monitors():
        geo = g.get_geometry()
        out[g.get_connector()] = (geo.width, geo.height)
    return out


class Frame:
    """One screen, frozen: its place in the layout in logical px, and its pixels.

    `pix` is the picture without the pointer, `pix_c` the one with it.
    """

    def __init__(self, mon: dict, size: tuple[int, int] | None = None):
        self.name = mon["name"]
        self.gm: Gdk.Monitor | None = None      # for the overlay; set by Snap.frozen()
        self.x, self.y = mon.get("x", 0), mon.get("y", 0)
        self.scale = float(mon.get("scale") or 1.0)
        if size is not None:
            # GDK's logical size is exact. Hyprland's JSON rounds the scale to two decimals: 2560 px
            # at 1.33 would be 1925 px wide instead of 1920, and crops would drift to the right.
            self.lw, self.lh = size
        else:
            w, h = mon.get("width", 0), mon.get("height", 0)
            if mon.get("transform", 0) % 2:
                w, h = h, w
            self.lw, self.lh = round(w / self.scale), round(h / self.scale)
        self.pw = self.ph = 0
        self.pix = self.pix_c = None        # packed RGB, rows of pw * 3 bytes
        self.tex = self.tex_c = None

    @property
    def k(self) -> float:
        """Image pixels per logical px."""
        return self.pw / self.lw if self.lw and self.pw else self.scale

    @property
    def ratio(self) -> Fraction:
        """Image pixels per logical px as a fraction: 5/4 at a scale of 1.25, 4/3 at 1.333333."""
        if self.lw and self.pw:
            return Fraction(self.pw, self.lw)
        return Fraction(self.scale).limit_denominator(120)

    def contains(self, gx: float, gy: float) -> bool:
        return self.x <= gx < self.x + self.lw and self.y <= gy < self.y + self.lh

    def textures(self) -> None:
        for raw, attr in ((self.pix, "tex"), (self.pix_c, "tex_c")):
            if raw is not None:
                setattr(self, attr, Gdk.MemoryTexture.new(self.pw, self.ph, Gdk.MemoryFormat.R8G8B8,
                                                          GLib.Bytes.new(raw), self.pw * 3))

    def drop(self) -> None:
        self.tex = self.tex_c = None


def parse_ppm(b: bytes) -> tuple[int, int, int]:
    """Parse the header of a P6 image. Return the width, the height and the offset of the pixels."""
    if b[:2] != b"P6":
        raise ValueError("not a P6 image")
    vals, i = [], 2
    while len(vals) < 3:
        while b[i:i + 1].isspace():
            i += 1
        j = i
        while not b[j:j + 1].isspace():
            j += 1
        vals.append(int(b[i:j]))
        i = j
    return vals[0], vals[1], i + 1


@contextmanager
def no_effect(frames: list[Frame]):
    """Take the screen effect off for a picture, which would have its lines and its bend in it."""
    path = (hj("getoption decoration:screen_shader") or {}).get("str") or ""
    if not path.startswith("/"):
        yield
        return
    def shader(value: str) -> None:
        for _ in range(3):                  # a busy Hyprland can be late, and the effect must come back
            try:
                if (said := request(f"keyword decoration:screen_shader {value}").strip()) == "ok":
                    return
                print(f"snap: the screen effect: {said}", file=sys.stderr, flush=True)
            except OSError as e:
                print(f"snap: the screen effect: {e!r}", file=sys.stderr, flush=True)
    shader("[[EMPTY]]")                     # Hyprland drops a value that is really empty
    try:
        time.sleep(0.03)
        grab(frames, pointer=False)         # waits for a frame. The first can still have the effect
        yield
    finally:
        shader(path)


def grab(frames: list[Frame], plain: bool = True, pointer: bool = True) -> bool:
    """Take the pixels of every frame with grim. Return False if any are missing.

    Blocks for up to 4 s. Raw PPM through a pipe saves encoding a PNG. Both pictures of a screen
    take about 45 ms.

    Args:
        plain: Take a picture without the pointer. Always taken if `pointer` is False.
        pointer: Take one with it.
    """
    procs, readers = [], []
    got: dict[int, bytes] = {}

    def read(i: int, p: subprocess.Popen) -> None:     # read every pipe at once, or a full one blocks its grim
        try:
            got[i] = p.stdout.read()
        except (OSError, ValueError):
            got[i] = b""
    try:
        for f in frames:
            for cur in ((False,) if not pointer else (True,) if not plain else (False, True)):
                cmd = ["grim", *(["-c"] if cur else []), "-t", "ppm", "-o", f.name, "-"]
                procs.append((f, cur, subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)))
        for i, (_f, _c, p) in enumerate(procs):
            t = threading.Thread(target=read, args=(i, p), daemon=True)
            t.start()
            readers.append(t)
    except (OSError, RuntimeError) as e:                   # no room for another process or thread
        print(f"snap: grim: {e!r}", file=sys.stderr, flush=True)
        for _f, _c, p in procs:                            # without a reader they would never end
            p.kill()
        for t in readers:
            t.join()                                       # its pipe ended with grim
        for _f, _c, p in procs:
            p.stdout.close()
            p.wait()
        return False
    deadline = time.monotonic() + 4
    for t in readers:
        t.join(max(0.0, deadline - time.monotonic()))
    ok = True
    for i, (f, cur, p) in enumerate(procs):
        try:
            p.wait(timeout=max(0.05, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            ok = False
            continue
        data = got.get(i, b"")
        try:
            if p.returncode != 0:
                raise ValueError("grim failed")
            w, h, off = parse_ppm(data)
            pix = data[off:off + w * h * 3]
            if len(pix) != w * h * 3:
                raise ValueError("short image")
        except (ValueError, IndexError):
            ok = False
            continue
        f.pw, f.ph = w, h
        setattr(f, "pix_c" if cur else "pix", pix)
    return ok and all((f.pix or f.pix_c) for f in frames)


# The Hyprland animations that move what a capture outlines, by the event that starts them.
# An animation that hyprland.conf doesn't set takes its speed and switch from its parent.
MOVES = {b"workspacev2>>": ("workspacesIn", "workspacesOut"), b"activespecialv2>>": ("specialWorkspaceIn", "specialWorkspaceOut"),
         b"openwindow>>": ("windowsIn", "windowsMove"), b"closewindow>>": ("windowsMove",),
         b"movewindowv2>>": ("windowsMove",), b"changefloatingmode>>": ("windowsMove",), b"fullscreen>>": ("windowsMove",)}
ANIM_PARENT = {"workspacesIn": "workspaces", "workspacesOut": "workspaces", "specialWorkspace": "workspaces",
               "specialWorkspaceIn": "specialWorkspace", "specialWorkspaceOut": "specialWorkspace",
               "windowsIn": "windows", "windowsMove": "windows", "windows": "global", "workspaces": "global"}
# The layers that hold the keyboard while they are open, and fade after they let go of it.
FADING = ("digitalis-menu", "digitalis-hud", "digitalis-overview")
SETTLE_MAX = 0.5                          # s that a capture waits for one, at most


def anim_times(anims) -> dict[str, float]:
    """Return the seconds that each animation in MOVES takes, from `hyprctl animations`.

    Hyprland gives the speed in units of 100 ms. An animation that is off takes 0 s.
    """
    rows = {a.get("name"): a for a in (anims[0] if isinstance(anims, list) and anims else []) if isinstance(a, dict)}
    out = {}
    for name in {n for names in MOVES.values() for n in names}:
        a, seen = rows.get(name), 0
        while a is not None and not a.get("overridden", True) and seen < 8:
            a, seen = rows.get(ANIM_PARENT.get(a.get("name"), "")), seen + 1
        out[name] = (float(a.get("speed") or 0) / 10 if a.get("enabled") else 0.0) if a else 0.3
    return out


class Settle(threading.Thread):
    """Follows Hyprland's events to tell when the screens will be still, on a thread of its own.

    Hyprland gives a moving window's place as where it will end up. In a picture taken before that,
    the outlines and a window capture would miss the window.
    """

    ESCAPE = b"custom>>digitalis:escape"    # from binds.conf

    def __init__(self, escape) -> None:
        """escape() is called on this thread when Esc is pressed."""
        super().__init__(daemon=True, name="snap-settle")
        self.escape, self.escaped = escape, 0.0      # and when, by time.monotonic()
        self.until = 0.0                    # time.monotonic() when the last animation ends
        self.times = anim_times(hj("animations"))
        self.thaw: set[bytes] = set()       # widgets/thaw's 10 ms windows: nothing moves for them

    def wait(self) -> float:
        """Return the seconds until the screens are still, at most SETTLE_MAX. 0 means they are."""
        return min(SETTLE_MAX, max(0.0, self.until - time.monotonic()))

    def run(self) -> None:
        follow(self.saw, name="snap: events")

    def saw(self, ln: bytes) -> None:
        if ln.startswith(self.ESCAPE):
            self.escaped = time.monotonic()
            self.escape()
            return
        if ln.startswith(b"configreloaded>>"):
            self.times = anim_times(hj("animations"))
            return
        if ln.startswith(b"openwindow>>") and ln[12:].split(b",", 3)[2:3] == [modal.THAW_CLASS.encode()]:
            self.thaw.add(ln[12:].split(b",", 1)[0])
            return
        if ln.startswith((b"closewindow>>", b"movewindowv2>>")):
            addr = ln.split(b">>", 1)[1].split(b",", 1)[0].strip()
            if addr in self.thaw:
                if ln.startswith(b"closewindow>>"):
                    self.thaw.discard(addr)
                return
        names = next((v for k, v in MOVES.items() if ln.startswith(k)), None)
        if names:
            self.until = max(self.until, time.monotonic() + max(self.times.get(n, 0.3) for n in names))


def cards_gone(escaped: float) -> None:
    """Wait until a card that was just closed has faded, 0.3 s at most. An open one stays in the picture.

    escaped: when Esc was last pressed. A busy card can still hold the keyboard shortly after it.
    """
    end = time.monotonic() + 0.3
    while (now := time.monotonic()) < end and (now < escaped + 0.5 or not modal.held_elsewhere()):
        levels = [lv for m in (hj("layers") or {}).values() for lv in m.get("levels", {}).values()]
        if not any(x.get("namespace") in FADING for lv in levels for x in lv):
            return
        time.sleep(0.02)


def visible_windows(clients: list, monitors: list) -> list[dict]:
    """Return the windows that can be seen, topmost first.

    The order is special workspace, pinned, fullscreen, floating, tiled. Within each, the window
    that had focus last comes first.
    """
    active = {(m.get("activeWorkspace") or {}).get("id") for m in monitors}
    special = {(m.get("specialWorkspace") or {}).get("id") for m in monitors} - {0, None}
    out = []
    for c in clients or []:
        if not c.get("mapped", True) or c.get("hidden"):
            continue
        wid = (c.get("workspace") or {}).get("id")
        if wid not in active and wid not in special and not c.get("pinned"):
            continue
        (x, y), (w, h) = c.get("at", (0, 0)), c.get("size", (0, 0))
        if w < 2 or h < 2:
            continue
        rank = 0 if wid in special else 1 if c.get("pinned") else 2 if c.get("fullscreen") else 3 if c.get("floating") else 4
        out.append((rank, c.get("focusHistoryID", 99), {"addr": c.get("address"), "rect": (x, y, w, h),
                                                          "cls": c.get("class") or c.get("initialClass") or "window"}))
    out.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in out]


def unit(f: Frame, even: bool) -> int:
    """Return the smallest logical step that is a whole number of pixels, or an even one.

    At a ratio of 5/4 that is 4 (5 px), or 8 (10 px) if even. Above 16, use 2.
    """
    r = f.ratio
    n = r.denominator * (2 if even and r.numerator % 2 else 1)
    return n if n <= 16 else 2


def rec_geom(f: Frame, x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
    """Turn a rectangle in pixels into the layout rectangle that a recorder takes.

    It has whole logical px and an even size in pixels, which H.264 needs. It is grown outwards and
    kept on the screen.
    """
    k = f.k
    lx0, ly0 = math.floor(x / k), math.floor(y / k)
    lx1, ly1 = math.ceil((x + w) / k), math.ceil((y + h) / k)
    us, ue = unit(f, False), unit(f, True)
    lx0, ly0 = lx0 - lx0 % us, ly0 - ly0 % us
    lw, lh = lx1 - lx0, ly1 - ly0
    lw, lh = max(ue, math.ceil(lw / ue) * ue), max(ue, math.ceil(lh / ue) * ue)
    lw, lh = min(lw, f.lw - f.lw % ue), min(lh, f.lh - f.lh % ue)
    lx0, ly0 = min(lx0, f.lw - lw), min(ly0, f.lh - lh)
    lx0, ly0 = max(0, lx0 - lx0 % us), max(0, ly0 - ly0 % us)
    return f.x + lx0, f.y + ly0, lw, lh
