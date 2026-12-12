#!/usr/bin/env python3
"""digitalis-lock: the lock screen, which is the login screen (boot/gdm) with its rain falling.

The same backdrop, glyph strips and rules of the rain as the greeter's extension (boot/gdm/rain:
sim.js, ported below), stepped 25 times a second; the same glass panel as the login prompt (the
title row with a slanted LOCKED tab and the mode, the avatar, the name, the password field, the
message and the caps-lock warning), with a desktop window's shadow round it and not under it; the
date and time at the top, as the greeter's bar has them; the DIGITALIS plate at the foot. In the
colours of the mode on screen: boot/lock.py draws the pieces (`digitalis lockart`), one folder per
set of colours.

It locks through ext-session-lock-v1 (Gtk4SessionLock, from gtk4-layer-shell): a window on every
monitor, and the compositor keeps the session locked even if this process dies. Passwords go to PAM
on a thread of their own, in a conversation the screen takes part in: what PAM says shows as it
comes, and a question after the password (a one-time code) is asked in the same field. Only
PAM_SUCCESS unlocks. The PAM service is PAM_SERVICE below.

  lock.py [--art DIR] [--preview]

  --art DIR    the pictures for the mode (without them: the same panel on plain graphite, in the
               mode's colours)
  --preview    a normal window and no lock, no PAM (a password is "wrong" after a moment): to look at

Exit status, for `digitalis lock` (bin/digitalis), which starts hyprlock unless it is 0 or 3:
  0  locked, and a password unlocked it: the session is unlocked
  1  went wrong after asking to lock, or an error nothing caught (Python's own status for one): the
     session may still be locked with nothing on it to unlock it. Hyprland keeps it locked and lets
     another lock screen take it over (misc:allow_session_lock_restore)
  2  went wrong before asking to lock: nothing is locked
  3  another lock screen holds the session already: nothing was done
Killed by a signal counts as 1.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import json
import math
import os
import pwd
import queue
import random
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gtk  # noqa: E402

try:
    gi.require_version("Gtk4SessionLock", "1.0")
    from gi.repository import Gtk4SessionLock  # noqa: E402
except (ValueError, ImportError):
    Gtk4SessionLock = None

import cairo  # noqa: E402

from common import hw  # noqa: E402

REF_W, REF_H = 2560, 1600          # the size the rain's strips are drawn for (device px)
WRONG = "Sorry, that didn’t work. Please try again."      # what the login screen says
SLOW = "That took too long. Please try again."
EXIT_UNLOCKED, EXIT_BROKEN, EXIT_NOT_LOCKED, EXIT_TAKEN = 0, 1, 2, 3      # see the top
PAM_WATCHDOG_S = 30                # PAM silent this long: the field comes back (fprintd waits 10 s)
PAM_ASK_S = 120                    # a question after the password, unanswered this long, is withdrawn
CURRENT = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "digitalis" / "current"


def log(*a) -> None:
    print("digitalis-lock:", *a, file=sys.stderr, flush=True)


def rect(x: float, y: float, w: float, h: float) -> Graphene.Rect:
    return Graphene.Rect().init(x, y, w, h)


def rgba(hexs: str, a: float = 1.0) -> Gdk.RGBA:
    c = Gdk.RGBA()
    c.parse(hexs)
    c.alpha = a
    return c


def pam_service() -> str:
    """Our own service once install has put it in (digitalis-lock: the system's common auth stack,
    without login's pam_nologin, which turns everyone but root away while a shutdown is scheduled,
    and without its 3 s pam_faildelay), else hyprlock's (auth include login), else login itself.
    Never a name with no file: Linux-PAM then uses `other`, which is pam_deny on Arch and Fedora."""
    for name in ("digitalis-lock", "hyprlock"):
        if any((Path(d) / name).is_file() for d in ("/etc/pam.d", "/usr/lib/pam.d", "/usr/etc/pam.d")):
            return name
    return "login"


PAM_SERVICE = pam_service()


# ─────────────────────────────────────────────────────────────── PAM
class Pam:
    """pam_authenticate through libpam. The conversation answers the first password prompt with the
    password typed; anything PAM says goes to `talk.show` as it comes, and any later question (a
    one-time code, a second password) to `talk.ask`, which waits for the answer typed.

    The password comes as a NUL-terminated bytearray, which the caller zeroes when the check ends;
    the one copy made here is the malloc'd reply PAM frees (pam_unix overwrites it first). Python's
    own copies (the str GTK hands over, its UTF-8 bytes) can't be wiped and stay in the heap until
    it is reused."""
    PROMPT_ECHO_OFF, PROMPT_ECHO_ON, ERROR_MSG, TEXT_INFO = 1, 2, 3, 4
    SUCCESS, BUF_ERR, AUTH_ERR, CONV_ERR = 0, 5, 7, 19
    REFRESH_CRED = 0x0010
    MAX_MSG = 32                                      # PAM_MAX_NUM_MSG

    class Message(ctypes.Structure):
        _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]

    class Response(ctypes.Structure):
        _fields_ = [("resp", ctypes.c_void_p), ("resp_retcode", ctypes.c_int)]

    CONV = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(Message)),
                            ctypes.POINTER(ctypes.POINTER(Response)), ctypes.c_void_p)

    class Conv(ctypes.Structure):
        pass

    Conv._fields_ = [("conv", CONV), ("appdata_ptr", ctypes.c_void_p)]

    def __init__(self, service: str = PAM_SERVICE):
        self.service = service.encode()
        self.pam = ctypes.CDLL(ctypes.util.find_library("pam") or "libpam.so.0")
        libc = self.libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
        libc.calloc.restype = ctypes.c_void_p
        libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
        libc.strdup.restype = ctypes.c_void_p
        libc.strdup.argtypes = [ctypes.c_void_p]
        libc.strlen.restype = ctypes.c_size_t
        libc.strlen.argtypes = [ctypes.c_void_p]
        libc.free.restype = None
        libc.free.argtypes = [ctypes.c_void_p]
        self.pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(self.Conv),
                                       ctypes.POINTER(ctypes.c_void_p)]
        for fn in ("pam_authenticate", "pam_setcred", "pam_end"):
            getattr(self.pam, fn).argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.pam.pam_strerror.restype = ctypes.c_char_p
        self.pam.pam_strerror.argtypes = [ctypes.c_void_p, ctypes.c_int]

    def _dup(self, secret: bytearray) -> int:
        """A malloc'd copy of a NUL-terminated bytearray, for PAM to free."""
        view = (ctypes.c_char * len(secret)).from_buffer(secret)
        p = self.libc.strdup(ctypes.addressof(view))
        del view                                      # (while it lives the bytearray can't change size)
        if not p:
            raise MemoryError("strdup")
        return p

    def _drop(self, arr, n: int) -> None:
        """Free replies PAM won't get (the conversation failed half-way), wiped first."""
        for i in range(n):
            p = arr[i].resp
            if p:
                ctypes.memset(p, 0, self.libc.strlen(p))
                self.libc.free(p)
        self.libc.free(ctypes.cast(arr, ctypes.c_void_p))

    def check(self, user: str, secret: bytearray, talk) -> tuple[bool, int, str, list[str]]:
        """(ok, PAM's code, its name for it, what PAM said after the last answer). Blocks: call it
        off the UI thread."""
        said: list[str] = []
        answered = [False, 0]                         # the password given yet; len(said) when last answered

        def conv(n, msgs, resp, _data) -> int:
            # An exception escaping a ctypes callback returns 0, which is PAM_SUCCESS with whatever
            # reply was half-built: everything is caught, and anything unexpected is a CONV_ERR.
            arr = None
            try:
                if not 0 < n <= self.MAX_MSG:
                    return self.CONV_ERR
                raw = self.libc.calloc(n, ctypes.sizeof(self.Response))
                if not raw:
                    return self.BUF_ERR
                arr = ctypes.cast(raw, ctypes.POINTER(self.Response))
                for i in range(n):
                    m = msgs[i].contents
                    style, text = m.msg_style, (m.msg or b"").decode(errors="replace").strip()
                    if style == self.PROMPT_ECHO_OFF and not answered[0]:
                        arr[i].resp = self._dup(secret)
                        answered[0], answered[1] = True, len(said)
                    elif style in (self.PROMPT_ECHO_OFF, self.PROMPT_ECHO_ON):
                        reply = talk.ask(text, style == self.PROMPT_ECHO_ON)
                        if reply is None:             # withdrawn (Esc, or nobody answered)
                            return self.CONV_ERR
                        try:
                            arr[i].resp = self._dup(reply)
                        finally:
                            reply[:] = bytes(len(reply))
                        answered[1] = len(said)
                    elif style in (self.ERROR_MSG, self.TEXT_INFO):
                        if text:
                            said.append(text)
                            talk.show(text, style == self.ERROR_MSG)
                    else:                             # a binary prompt or a style we don't know
                        return self.CONV_ERR
                resp[0] = arr
                arr = None                            # PAM's now: it frees the replies
                return self.SUCCESS
            except BaseException as e:  # noqa: BLE001 (see above)
                log("PAM conversation failed:", type(e).__name__)
                return self.CONV_ERR
            finally:
                if arr is not None:
                    self._drop(arr, n)

        conv_fn = self.CONV(conv)                     # kept alive in this frame until pam_end
        conv_s = self.Conv(conv_fn, None)
        handle = ctypes.c_void_p()
        rc = self.pam.pam_start(self.service, user.encode(), ctypes.byref(conv_s), ctypes.byref(handle))
        if rc != self.SUCCESS:
            return False, rc, "pam_start failed", said
        why = ""
        try:
            rc = self.pam.pam_authenticate(handle, 0)
            if rc == self.SUCCESS:
                self.pam.pam_setcred(handle, self.REFRESH_CRED)      # a refresh, its failure is no reason to stay locked
            why = (self.pam.pam_strerror(handle, rc) or b"").decode(errors="replace")
        finally:
            self.pam.pam_end(handle, rc)
        # what PAM said before the last answer was about that step (fprintd's "place your finger"):
        # the outcome is what came after it, or everything when nothing was asked (faillock refusing)
        return rc == self.SUCCESS, rc, why, said[answered[1]:] if answered[0] else said


class PreviewPam:
    """--preview: no PAM; every password is wrong after a moment, through the same thread."""

    def check(self, _user: str, _secret: bytearray, _talk) -> tuple[bool, int, str, list[str]]:
        time.sleep(0.6)
        return False, Pam.AUTH_ERR, "preview", []


class Talk:
    """The screen's end of one attempt's conversation, used from its PAM thread: everything it does
    on the screen goes through GLib.idle_add, and a question waits on a queue for the answer typed
    (None: withdrawn). The attempt's number lets the screen ignore an attempt it gave up on."""

    def __init__(self, app: "Lock", n: int):
        self.app, self.n = app, n

    def show(self, text: str, error: bool) -> None:
        GLib.idle_add(self.app.pam_says, self.n, text, error)

    def ask(self, prompt: str, echo: bool) -> bytearray | None:
        q: queue.Queue = queue.Queue(1)
        GLib.idle_add(self.app.pam_asks, self.n, prompt, echo, q)
        return q.get()


class Hint:
    """logind's LockedHint for this session: set once the lock is in place, cleared when a password
    ends it. The polkit agent (widgets/auth) holds its card back while it is set; on a Hyprland
    session nothing else sets it. Best effort: without logind there is no hint, and nothing else
    changes."""

    def __init__(self):
        self.bus = None
        self.want: bool | None = None
        Gio.bus_get(Gio.BusType.SYSTEM, None, self._got)

    def _got(self, _src, res) -> None:
        try:
            self.bus = Gio.bus_get_finish(res)
        except GLib.Error as e:
            log("no system bus, no LockedHint:", e.message)
            return
        if self.want is not None:
            self.set(self.want)

    def set(self, on: bool, wait: bool = False) -> None:
        self.want = on
        if self.bus is None:
            return
        args = ("org.freedesktop.login1", "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session",
                "SetLockedHint", GLib.Variant("(b)", (on,)), None, Gio.DBusCallFlags.NONE, 1000, None)
        try:
            if wait:                                  # on the way out: sent before the process ends
                self.bus.call_sync(*args)
            else:
                self.bus.call(*args, None, None)
        except GLib.Error as e:
            log("LockedHint:", e.message)


# ─────────────────────────────────────────────────────────────── the rain (boot/gdm/rain/sim.js)
class Sim:
    """The rain's rules, as sim.js, boot/plymouth/digitalis.script and boot/generate.py (Rain) have
    them. A stream: c, li, v, L, spd, pos, nxt, op, glow. `cols` past the login's own columns (a
    screen wider than 16:10) are filled with streams of their own."""

    def __init__(self, data: dict, rows: float, cols: int = 0, rnd=random.random):
        self.k = data["rain"]
        self.lens, self.nvar, self.ncol = data["lens"], data["nvar"], data["ncol"]
        self.rows, self.random = rows, rnd
        self.tick = 0
        self.surge = 0.0
        self.beat_n = 0
        self.st = [dict(s, L=data["lens"][s["li"]], glow=0.0) for s in data["streams"]]
        if cols > self.ncol:
            self._widen(cols)

    def _widen(self, cols: int) -> None:
        """Each extra column a copy of one of the login's, picked at random, with speeds and glyphs
        of its own: it neither starts empty (as freshly spawned streams would, raining in from the
        top) nor repeats the columns at the left edge."""
        k, r = self.k, self.random
        by_col: dict[int, list[dict]] = {}
        for s in self.st:
            by_col.setdefault(s["c"], []).append(s)
        src = list(by_col.values())
        for c in range(self.ncol, cols):
            for s in src[math.floor(r() * len(src))]:
                t = dict(s, c=c)
                t["spd"] = (k["SPD_MIN"] + r() * (k["SPD_MAX"] - k["SPD_MIN"])) / k["FPS"]
                t["v"] = t["li"] * self.nvar + math.floor(r() * self.nvar)
                self.st.append(t)
        self.ncol = cols                              # the beats fall across all of them

    def _spawn(self, s: dict) -> None:
        k, r = self.k, self.random
        s["li"] = math.floor(r() * len(self.lens))
        s["v"] = s["li"] * self.nvar + math.floor(r() * self.nvar)
        s["L"] = self.lens[s["li"]]
        s["spd"] = (k["SPD_MIN"] + r() * (k["SPD_MAX"] - k["SPD_MIN"])) / k["FPS"]
        s["nxt"] = -math.floor(r() * k["GAP"])
        s["pos"] = s["nxt"] - 0.5
        s["op"] = k["OP_MIN"] + r() * k["OP_RNG"]
        s["glow"] = 0.0

    def _beat(self) -> None:
        r = self.random
        amp = 1 if self.beat_n % 2 == 0 else 0.55
        self.beat_n += 1
        self.surge = amp
        for _ in range(2 + math.floor(r() * 2)):
            pc = r() * self.ncol
            rad = 5 + r() * 8
            for s in self.st:
                d = abs(s["c"] - pc) / rad
                if d < 1:
                    g = amp * (1 - d * d) * (1 - d * d)
                    if g > s["glow"]:
                        s["glow"] = g

    def step(self) -> None:
        self.tick += 1
        if self.tick % self.k["BEAT"] == 0:
            self._beat()
        self.surge *= 0.88
        kk = 1 + 0.4 * self.surge
        for s in self.st:
            s["pos"] += s["spd"] * kk
            if s["pos"] >= s["nxt"]:
                rr = s["nxt"]
                s["nxt"] = rr + 1
                if rr - s["L"] + 1 > self.rows:
                    self._spawn(s)
                elif self.random() < self.k["SWAP"]:
                    s["v"] = s["li"] * self.nvar + math.floor(self.random() * self.nvar)
            if s["glow"] > 0.004:
                s["glow"] *= 0.9


def palette_theme() -> dict | None:
    """The mode on screen as palette.json has it, in theme.json's shape: for a lock without its
    pictures (a hue never drawn, a failed build), so the plain panel is still in this mode's
    colours and never in another's."""
    try:
        p = json.loads((CURRENT / "palette.json").read_text())
        m = p["modes"][p["mode"]]
        colors = {k: v for k, v in m.items() if isinstance(v, str) and v.startswith("#")}
        fonts = p.get("fonts") or {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    t = {"colors": colors, "ui": fonts.get("ui", "Inter"), "display": fonts.get("display", "Barlow Semi Condensed")}
    if colors.get("primary_fill") and colors.get("primary"):          # boot/lock.py: halfway between the two
        a, b = rgba(colors["primary_fill"]), rgba(colors["primary"])
        t["win_border"] = "#%02x%02x%02x" % tuple(round(255 * (x + y) / 2) for x, y in
                                                  ((a.red, b.red), (a.green, b.green), (a.blue, b.blue)))
    return t


class Art:
    """The pictures for the mode, loaded once and shared by every monitor's window."""

    def __init__(self, d: Path | None):
        self.dir = d
        self.theme = self.rain = None
        self.bg = self.head = self.logo = None
        self.strips: list[Gdk.Texture] = []
        if d is not None:
            self._load(d)
        if self.theme is None:
            self.theme = palette_theme()

    def _load(self, d: Path) -> None:
        try:
            self.theme = json.loads((d / "theme.json").read_text())
        except (OSError, ValueError) as e:
            log("no theme:", e)
        try:
            self.rain = json.loads((d / "rain.json").read_text())
            self.bg = Gdk.Texture.new_from_filename(str(d / "bg.png"))
            n = len(self.rain["lens"]) * self.rain["nvar"]
            self.strips = [Gdk.Texture.new_from_filename(str(d / f"rain{i:02d}.png")) for i in range(n)]
        except (OSError, ValueError, KeyError, TypeError, GLib.Error) as e:
            log("no rain:", e)
            self.rain, self.strips = None, []
        for name in ("head", "logo"):
            try:
                setattr(self, name, Gdk.Texture.new_from_filename(str(d / f"{name}.png")))
            except GLib.Error as e:
                log(f"no {name}:", e)


class Backdrop(Gtk.Widget):
    """The rain as the login screen has it: the backdrop's fade, and one strip per stream, placed
    and faded by the rules. Stepped from the frame clock, so it stops when nothing is shown (a
    monitor switched off)."""

    def __init__(self, art: Art):
        super().__init__()
        self.art = art
        self.sim: Sim | None = None
        self.size = (0, 0)
        self.t0 = None
        self.steps = 0
        bg = (art.rain or {}).get("bg") or (art.theme or {}).get("colors", {}).get("bg", "#171514")
        self.bg_color = rgba(bg)
        if art.rain and art.strips:
            self.add_tick_callback(self.on_tick)

    def _layout(self, w: int, h: int) -> None:
        d = self.art.rain
        # the login's fit, in logical px per reference px (the monitor's scale cancels out of it):
        # the cells as the login has them, and on a screen wider than 16:10 more columns, not wider ones
        u = min(w / REF_W, h / REF_H)
        self.cw, self.ch = d["colw"] * u, d["cell"] * u
        self.dim = d["dim"]
        self.sim = Sim(d, h / self.ch, math.ceil(w / self.cw))
        self.size = (w, h)

    def on_tick(self, _w, clock) -> bool:
        if not self.art.rain:
            return False
        w, h = self.get_width(), self.get_height()
        if w <= 0 or h <= 0:
            return True
        if (w, h) != self.size:
            self._layout(w, h)
        t = clock.get_frame_time() / 1e6
        if self.t0 is None:
            self.t0, self.steps = t, 0
        due = int((t - self.t0) * self.art.rain["rain"]["FPS"]) - self.steps
        if due > 3:                                   # back from a pause (the screen was off): carry on from here
            self.t0, self.steps, due = t, 0, 1
        if due > 0:
            for _ in range(due):
                self.sim.step()
            self.steps += due
            self.queue_draw()
        return True

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        w, h = self.get_width(), self.get_height()
        s.append_color(self.bg_color, rect(0, 0, w, h))
        bg = self.art.bg
        if bg is not None:
            k = max(w / bg.get_width(), h / bg.get_height())          # cover, as the login's
            bw, bh = bg.get_width() * k, bg.get_height() * k
            s.append_texture(bg, rect((w - bw) / 2, (h - bh) / 2, bw, bh))
        if self.sim is None:
            return
        tex, cw, ch, dim = self.art.strips, self.cw, self.ch, self.dim
        for st in self.sim.st:
            top, hh = (st["nxt"] - st["L"]) * ch, st["L"] * ch
            if top >= h or top + hh <= 0:
                continue
            a = min(1.0, (st["op"] + (1 - st["op"]) * st["glow"]) * dim)
            s.push_opacity(a)
            s.append_texture(tex[st["v"]], rect(st["c"] * cw, top, cw, hh))
            s.pop()


class Framed(Gtk.Widget):
    """The panel with a desktop window's shadow round it (config/hypr/hyprland.conf: range 18,
    render_power 3, offset 0 6, #000000a0; the login screen's boot/gdm/rain/shadow.js) and its
    title row (head.png) over the top edge. The shadow is drawn once per size, in device pixels
    (the surface's own scale), and none of it under the panel, whose glass shows the rain."""

    def __init__(self, child: Gtk.Widget, art: Art):
        super().__init__()
        self.child, self.art = child, art
        child.set_parent(self)
        sh = (art.theme or {}).get("shadow") or {"range": 18, "power": 3, "dy": 6, "alpha": 0.627, "radius": 3}
        self.sh = sh
        self.m = math.ceil(sh["range"] + sh["dy"])
        self.tex = None
        self.tex_size = (0, 0, 0)

    def do_measure(self, orientation, for_size):
        return self.child.measure(orientation, for_size)

    def do_size_allocate(self, w, h, baseline):
        self.child.allocate(w, h, baseline, None)

    def _shadow(self, w: int, h: int, sc: int):
        sh, m = self.sh, self.m
        W, H = w + 2 * m, h + 2 * m
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * sc, H * sc)
        cr = cairo.Context(surf)
        cr.scale(sc, sc)

        def box(x, y, bw, bh, r):
            cr.new_sub_path()
            cr.arc(x + bw - r, y + r, r, -math.pi / 2, 0)
            cr.arc(x + bw - r, y + bh - r, r, 0, math.pi / 2)
            cr.arc(x + r, y + bh - r, r, math.pi / 2, math.pi)
            cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
            cr.close_path()
        # the points at one distance from a rounded box form the same box grown by it: filled from
        # the shadow's reach inwards, each in its alpha, they draw the curve exactly
        cr.set_operator(cairo.OPERATOR_SOURCE)
        d = float(sh["range"])
        while d >= 0:
            cr.set_source_rgba(0, 0, 0, sh["alpha"] * (1 - d / sh["range"]) ** sh["power"])
            box(m - d, m + sh["dy"] - d, w + 2 * d, h + 2 * d, sh["radius"] + d)
            cr.fill()
            d -= 0.25
        cr.set_operator(cairo.OPERATOR_CLEAR)          # none of it under the panel
        box(m, m, w, h, sh["radius"])
        cr.fill()
        surf.flush()
        data = GLib.Bytes.new(bytes(surf.get_data()))
        return Gdk.MemoryTexture.new(W * sc, H * sc, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, data, surf.get_stride())

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        w, h = self.get_width(), self.get_height()
        sc = max(1, self.get_scale_factor())          # 2 at a fractional 1.25: sharp, as the login's
        if (w, h, sc) != self.tex_size:
            self.tex, self.tex_size = self._shadow(w, h, sc), (w, h, sc)
        m = self.m
        s.append_texture(self.tex, rect(-m, -m, w + 2 * m, h + 2 * m))
        self.snapshot_child(self.child, s)
        if self.art.head is not None:
            hw = w
            s.append_texture(self.art.head, rect(0, 0, hw, hw * self.art.head.get_height() / self.art.head.get_width()))

    def do_dispose(self):
        if self.child is not None:
            self.child.unparent()
            self.child = None


class Pic(Gtk.Widget):
    """A picture at a set size in logical px (the art is drawn at twice the size, for a sharp edge
    at the desktop's 1.25): Gtk.Picture asks for the picture's own size and got it."""

    def __init__(self, tex: Gdk.Texture, w: float, h: float):
        super().__init__()
        self.tex, self.w, self.h = tex, w, h

    def do_measure(self, orientation, _for_size):
        n = round(self.w if orientation == Gtk.Orientation.HORIZONTAL else self.h)
        return n, n, -1, -1

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        s.append_texture(self.tex, rect(0, 0, self.get_width(), self.get_height()))


def avatar_icon(size: int) -> Gtk.Widget | None:
    """The login screen's own picture for a user without one: avatar-default-symbolic from Yaru (the
    greeter's icon theme on Ubuntu), else from the desktop's icon theme, else Adwaita's; drawn in the
    text colour like any symbolic icon. None when no theme here has it."""
    name = "avatar-default-symbolic"
    for theme_name in ("Yaru", None, "Adwaita"):
        if theme_name is None:
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        else:
            theme = Gtk.IconTheme()
            theme.set_theme_name(theme_name)
        if theme.has_icon(name):
            icon = theme.lookup_icon(name, None, size, 1, Gtk.TextDirection.NONE, 0)
            img = Gtk.Image.new_from_paintable(icon)
            img.set_pixel_size(size)
            return img
    return None


# ─────────────────────────────────────────────────────────────── the screen
def css(theme: dict | None) -> str:
    # with no colours at all, plain graphite: grey where the mode's accent would be, never one
    # mode's hue under another's
    t = theme or {}
    c = {"bg": "#171514", "surface": "#242221", "fg": "#ece8e4", "fg_dim": "#bfbbb8", "muted": "#8a8580",
         "border": "#3a3633", "border_strong": "#4a4541", "primary": "#bfbbb8", "warn": "#e0a030",
         "selection": "#bfbbb855", **t.get("colors", {})}
    ui, disp = t.get("ui", "Inter"), t.get("display", "Barlow Semi Condensed")
    glass = t.get("glass", 0.6)
    p = t.get("panel", {"inner": 360, "pad": 28, "head": 28, "border": 2, "radius": 3})
    bg = rgba(c["bg"])
    r, g, b = (round(255 * x) for x in (bg.red, bg.green, bg.blue))
    return f"""
window.lock {{ background: {c['bg']}; }}
.bar {{ padding: 0 14px; min-height: 32px; }}
.bar label {{ font-family: "{ui}"; font-weight: 700; font-size: 11pt; color: {c['fg_dim']}; }}
.bar .status {{ font-weight: 600; font-size: 10pt; color: {c['fg_dim']}; }}
.panel {{
  background: rgba({r}, {g}, {b}, {glass});
  border: {p['border']}px solid {t.get('win_border', c['primary'])};
  border-radius: {p['radius']}px;
  padding: {p['head']}px {p['pad']}px 26px {p['pad']}px;
}}
.avatar {{
  min-width: 96px; min-height: 96px;
  background: {c['surface']}; border: 1px solid {c['border_strong']}; border-radius: {p['radius']}px;
  color: {c['fg_dim']};
}}
.avatar label {{ font-family: "{disp}"; font-weight: 500; font-size: 30pt; color: {c['fg_dim']}; }}
.name {{ font-family: "{disp}"; font-weight: 500; font-size: 17.6pt; color: {c['fg']}; }}
entry.pw {{
  font-family: "{ui}"; font-size: 11pt;
  background: {c['bg']}; color: {c['fg']};
  border: 1px solid {c['border_strong']}; border-radius: 3px;
  padding: 0 16px; min-height: 40px; box-shadow: none; outline: none;
  caret-color: {c['primary']};
}}
entry.pw:focus-within {{ border-color: {c['primary']}; }}
entry.pw > text > placeholder {{ color: {c['muted']}; opacity: 1; }}
entry.pw selection {{ background: {c['selection']}; }}
entry.pw:disabled {{ color: {c['muted']}; border-color: {c['border']}; }}
.msg {{ font-family: "{ui}"; font-size: 11pt; color: {c['fg_dim']}; }}
.caps {{ font-family: "{ui}"; font-size: 11pt; color: {c['warn']}; }}
"""


def user_name() -> tuple[str, str]:
    """(login, the name the login screen shows: the account's real name, else the login)."""
    pw = pwd.getpwuid(os.getuid())
    real = (pw.pw_gecos or "").split(",")[0].strip()
    return pw.pw_name, real or pw.pw_name


def face() -> str | None:
    """The account's picture, where the login screen gets it (AccountsService), or ~/.face."""
    login = pwd.getpwuid(os.getuid()).pw_name
    for p in (Path("/var/lib/AccountsService/icons") / login, Path.home() / ".face"):
        try:
            if p.is_file() and p.stat().st_size > 0:
                return str(p)
        except OSError:
            pass
    return None


class Screen:
    """One monitor's lock screen: the rain, the bar, the panel, the plate. `plain`: the field and its
    lines alone on the backdrop's colour, for a monitor whose full screen failed to build (it must
    still unlock). Every screen's field shares one buffer, so typing goes on where the keyboard
    goes when the pointer crosses to another monitor."""

    def __init__(self, app: "Lock", monitor: Gdk.Monitor | None, plain: bool = False):
        self.app, self.monitor = app, monitor
        win = Gtk.Window(application=app)
        win.add_css_class("lock")
        win.set_decorated(False)
        self.win = win
        self.entry = Gtk.PasswordEntry()
        self.entry.add_css_class("pw")
        self.entry.set_property("placeholder-text", "Password")
        self.entry.set_size_request(264, -1)
        self.entry.set_halign(Gtk.Align.CENTER)
        self.text = self.entry.get_delegate()          # the GtkText inside: the buffer and the focus are its
        if app.buffer is not None:
            self.text.set_buffer(app.buffer)
        self.entry.connect("activate", lambda *_: app.submit(self))
        self.msg = Gtk.Label()
        self.msg.add_css_class("msg")
        self.msg.set_wrap(True)
        self.msg.set_max_width_chars(40)
        self.msg.set_justify(Gtk.Justification.CENTER)
        self.caps = Gtk.Label(label="Caps lock is on")
        self.caps.add_css_class("caps")
        self.caps.set_visible(False)
        self.clock = Gtk.Label()
        self.status = Gtk.Label()
        self.status.add_css_class("status")
        if plain:
            self._plain()
        else:
            self._full()

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        keys.connect("key-released", lambda *_: self.sync_caps())
        win.add_controller(keys)
        self.message(app.said)
        self.busy(app.busy_now())
        if app.question is not None:
            self.ask(*app.question[2:])
        win.connect("destroy", lambda *_: app.drop(self))
        self.gone_id = monitor.connect("invalidate", lambda *_: app.drop(self)) if monitor is not None else 0

    def _full(self) -> None:
        app = self.app
        over = Gtk.Overlay()
        over.set_child(Backdrop(app.art))

        bar = Gtk.CenterBox()
        bar.add_css_class("bar")
        bar.set_valign(Gtk.Align.START)
        bar.set_center_widget(self.clock)
        bar.set_end_widget(self.status)
        over.add_overlay(bar)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        panel.add_css_class("panel")
        panel.set_size_request(app.panel_w, -1)
        user = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        user.set_margin_top(24)
        av = Gtk.Box()
        av.add_css_class("avatar")
        av.set_halign(Gtk.Align.CENTER)
        pic = app.face
        if pic:
            img = Gtk.Picture.new_for_filename(pic)
            img.set_content_fit(Gtk.ContentFit.COVER)
            img.set_size_request(96, 96)
        else:
            img = avatar_icon(52)
            if img is None:                           # no icon theme has it: the initial, as a letter
                img = Gtk.Label(label=app.real_name[:1].upper())
            img.set_hexpand(True)
            img.set_vexpand(True)
        av.append(img)
        user.append(av)
        name = Gtk.Label(label=app.real_name)
        name.add_css_class("name")
        user.append(name)
        panel.append(user)
        panel.append(self.entry)
        panel.append(self.msg)
        panel.append(self.caps)
        framed = Framed(panel, app.art)
        framed.set_halign(Gtk.Align.CENTER)
        framed.set_valign(Gtk.Align.CENTER)
        over.add_overlay(framed)

        if app.art.logo is not None:
            logo = Pic(app.art.logo, app.art.logo.get_width() / 2, app.art.logo.get_height() / 2)    # drawn at twice the size
            logo.set_halign(Gtk.Align.CENTER)
            logo.set_valign(Gtk.Align.END)
            logo.set_margin_bottom(app.plate_bottom)
            over.add_overlay(logo)
        self.win.set_child(over)

    def _plain(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)
        name = Gtk.Label(label=self.app.real_name)
        name.add_css_class("name")
        for w in (self.clock, name, self.entry, self.msg, self.caps):
            box.append(w)
        self.win.set_child(box)

    def on_key(self, _c, keyval, _code, _mods) -> bool:
        self.sync_caps()
        if keyval == Gdk.KEY_Escape:
            self.app.escape()
            return True
        if self.entry.get_sensitive() and not self.typing_here():
            # without selecting what is typed (grab_focus would, and the key would replace it: the
            # password begun on the other monitor)
            self.text.grab_focus_without_selecting()
        return False

    def typing_here(self) -> bool:
        """The field has the keyboard (its text part does: the password entry itself never holds it)."""
        f = self.win.get_focus()
        return f is not None and (f is self.entry or f.is_ancestor(self.entry))

    def sync_caps(self) -> None:
        seat = self.win.get_display().get_default_seat()
        kb = seat.get_keyboard() if seat else None
        self.caps.set_visible(bool(kb and kb.get_caps_lock_state()))

    def message(self, text: str) -> None:
        """Shown or not, the line keeps its room, as the login's does: the panel never jumps."""
        self.msg.set_text(text or WRONG)
        self.msg.set_opacity(1 if text else 0)

    def busy(self, on: bool) -> None:
        self.entry.set_sensitive(not on)
        if not on and not self.typing_here():
            self.text.grab_focus_without_selecting()

    def ask(self, prompt: str, echo: bool) -> None:
        """A question after the password: its words in the empty field, shown as typed if PAM says so."""
        p = prompt.strip().rstrip(":").strip()
        self._field(p[:1].upper() + p[1:] if p else "Password", echo)

    def settle(self) -> None:
        """Back to the password."""
        self._field("Password", False)

    def _field(self, placeholder: str, visible: bool) -> None:
        # only what changes, and only while the field is off (Lock calls it then): changed under the
        # caret of a field about to lose the keyboard, GTK restarted the blink and then warned that
        # it never saw the focus go
        if self.entry.get_property("placeholder-text") != placeholder:
            self.entry.set_property("placeholder-text", placeholder)
        if self.text.get_visibility() != visible:
            self.text.set_visibility(visible)

    def shake(self) -> None:
        """The login screen's wiggle: the field swings left and right and settles, 300 ms."""
        t0 = time.monotonic()

        def step():
            t = (time.monotonic() - t0) / 0.3
            if t >= 1:
                self.entry.set_margin_start(0)
                self.entry.set_margin_end(0)
                return False
            dx = round(8 * math.sin(t * math.pi * 6) * (1 - t))
            self.entry.set_margin_start(max(0, dx) * 2)
            self.entry.set_margin_end(max(0, -dx) * 2)
            return True
        GLib.timeout_add(16, step)


class Lock(Gtk.Application):
    """Locks, keeps a Screen on every monitor, and runs the attempts. An attempt has a number: the
    field comes back when PAM answers, or after PAM_WATCHDOG_S without a word from it (PAM stuck on
    a network service); an attempt given up on that way can still unlock if it ends in success,
    since that password was right, but its failure says nothing any more."""

    def __init__(self, art_dir: Path | None, preview: bool):
        super().__init__(application_id=None, flags=0)
        self.art_dir, self.preview = art_dir, preview
        self.login, self.real_name = user_name()
        self.face = face()
        self.screens: list[Screen] = []
        self.status: int | None = None               # the exit status, once finish() has it
        self.asked = False                           # lock() was called: from here a failure may leave it locked
        self.locked = False
        self.instance = None
        self.built = False
        self.hint: Hint | None = None
        self.buffer = None
        self.panel_w = 420
        self.plate_bottom = 48
        self.attempt = 0                             # the current attempt's number
        self.checking = False                        # it runs (PAM busy, or waiting on a question)
        self.question = None                         # (attempt, queue, prompt, echo) while PAM waits for an answer
        self.typed_on: Screen | None = None          # the screen the password was typed on (it shakes)
        self.said = ""                               # the message line, on every screen
        self.watchdog = 0
        self.ask_timer = 0
        self.connect("activate", self.build)

    # ── locking ───────────────────────────────────────────────────────
    def build(self, _app) -> None:
        if self.built:                               # activated twice: once is enough
            return
        self.built = True
        self.hold()
        try:
            self.prepare()
            if self.preview:
                sc = Screen(self, None)
                self.screens.append(sc)
                sc.win.fullscreen()
                sc.win.present()
                self.tick()
                sc.text.grab_focus_without_selecting()
                return
        except Exception:  # noqa: BLE001 (a failure here must end the process, not leave it held)
            log("could not build the lock screen; nothing is locked:\n" + traceback.format_exc())
            self.finish(EXIT_NOT_LOCKED)
            return
        if Gtk4SessionLock is None or not Gtk4SessionLock.is_supported():
            log("no session lock here (Gtk4SessionLock missing or unsupported)")
            self.finish(EXIT_NOT_LOCKED)
            return
        try:
            inst = Gtk4SessionLock.Instance.new()
            inst.connect("monitor", self.on_monitor)
            inst.connect("locked", self.on_locked)
            inst.connect("failed", self.on_failed)
            inst.connect("unlocked", self.on_unlocked)
            self.instance = inst
            self.hint = Hint()
        except Exception:  # noqa: BLE001
            log("could not set up the lock; nothing is locked:\n" + traceback.format_exc())
            self.finish(EXIT_NOT_LOCKED)
            return
        self.asked = True
        if not inst.lock():
            log("the session could not be locked (the library refused)")
            self.finish(EXIT_NOT_LOCKED)

    def prepare(self) -> None:
        """Everything that can fail before the lock is asked for: the pictures, the style, PAM."""
        self.art = Art(self.art_dir)
        if self.art.theme:
            p = self.art.theme.get("panel", {})
            self.panel_w = p.get("inner", 360) + 2 * p.get("pad", 28) + 2 * p.get("border", 2)
        Gtk.Settings.get_default().set_property("gtk-cursor-aspect-ratio", 0.1)    # the login's 2 px caret
        prov = Gtk.CssProvider()
        prov.load_from_string(css(self.art.theme))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.buffer = Gtk.PasswordEntryBuffer()        # kept in memory that is never swapped and wiped when freed
        self.pam = PreviewPam() if self.preview else Pam()
        if not self.preview:
            log("PAM service:", PAM_SERVICE)
        GLib.timeout_add_seconds(1, self.tick)

    def on_monitor(self, inst, monitor: Gdk.Monitor) -> None:
        # the library makes the window that monitor's lock surface and shows it itself: presented
        # first, GTK gave it an ordinary surface and the lock surface had none to use
        for plain in (False, True):
            try:
                sc = Screen(self, monitor, plain)
            except Exception:  # noqa: BLE001 (a monitor without a surface: Hyprland's lockdead)
                log(f"lock screen for a monitor failed{' (plain)' if plain else ''}:\n" + traceback.format_exc())
                continue
            try:
                inst.assign_window_to_monitor(sc.win, monitor)
            except Exception:  # noqa: BLE001
                log("could not put the lock screen on a monitor:\n" + traceback.format_exc())
                sc.win.destroy()
                break
            self.screens.append(sc)
            self.tick()
            GLib.idle_add(lambda sc=sc: (sc.busy(self.busy_now()), False)[1])     # the field, once shown
            return
        # nothing to unlock from on this monitor; if no other has one either, step aside so another
        # lock screen can take the lock over (bin/digitalis starts hyprlock on this exit)
        if not self.screens:
            self.finish(EXIT_BROKEN)

    def drop(self, sc: Screen) -> None:
        """A monitor gone (unplugged, a DisplayPort monitor asleep) or its window destroyed."""
        if sc in self.screens:
            self.screens.remove(sc)
            if sc.gone_id and sc.monitor is not None:
                sc.monitor.disconnect(sc.gone_id)
                sc.gone_id = 0
        if self.typed_on is sc:
            self.typed_on = None

    def on_locked(self, *_a) -> None:
        self.locked = True
        log("locked")
        if self.hint:
            self.hint.set(True)

    def on_failed(self, *_a) -> None:
        if self.locked:                              # the compositor took the lock back
            log("the lock was ended by the compositor")
            self.finish(EXIT_BROKEN)
            return
        log("the session could not be locked (another lock screen holds it)")
        self.finish(EXIT_TAKEN)

    def on_unlocked(self, *_a) -> None:
        if self.hint:
            self.hint.set(False, wait=True)
        self.finish(EXIT_UNLOCKED)

    def unlock(self) -> None:
        """A password was right. "unlocked" ends the process; should it not come, ask the library
        once whether the lock is gone (0) or not (1: another lock screen takes over)."""
        if self.instance is None or self.status is not None:
            return
        self.instance.unlock()

        def check():
            if self.status is None:
                log("no \"unlocked\" from the library after unlock()")
                self.finish(EXIT_BROKEN if self.instance.is_locked() else EXIT_UNLOCKED)
            return False
        GLib.timeout_add_seconds(3, check)

    def finish(self, status: int) -> None:
        if self.status is not None:                  # "failed" and a refused lock() both say so: once is enough
            return
        self.status = status
        self.release()
        self.quit()

    def tick(self) -> bool:
        now = GLib.DateTime.new_now_local()
        text = now.format("%a %b %-d  %H:%M")
        status = battery()
        for sc in self.screens:
            sc.clock.set_text(text)
            sc.status.set_text(status)
        return True

    # ── attempts ──────────────────────────────────────────────────────
    def busy_now(self) -> bool:
        return self.checking and self.question is None

    def say(self, text: str) -> None:
        self.said = text
        for s in self.screens:
            s.message(text)

    def set_busy(self, on: bool) -> None:
        for s in self.screens:
            s.busy(on)

    def submit(self, sc: Screen) -> None:
        text = sc.entry.get_text()
        for s in self.screens:
            s.entry.set_text("")                     # one buffer, but a screen may have kept its own
        if self.question is not None:
            self.answer(text)
            return
        if self.checking or not text:
            return
        secret = bytearray(text, "utf-8")
        secret.append(0)
        del text                                     # (the str itself can't be wiped)
        self.attempt += 1
        self.checking, self.typed_on = True, sc
        self.set_busy(True)
        self.say("")
        self.arm_watchdog()
        try:
            threading.Thread(target=self.check, args=(self.attempt, secret), daemon=True).start()
        except RuntimeError as e:                    # no thread to be had
            secret[:] = bytes(len(secret))
            self.result(self.attempt, False, -1, str(e), [])

    def check(self, n: int, secret: bytearray) -> None:
        """The PAM thread. Whatever happens, the screen hears back."""
        ok, rc, why, said = False, -1, "", []
        try:
            ok, rc, why, said = self.pam.check(self.login, secret, Talk(self, n))
            log("PAM:", "success" if ok else f"{rc} ({why})")
        except BaseException as e:  # noqa: BLE001
            log("PAM failed:", type(e).__name__, e)
        finally:
            secret[:] = bytes(len(secret))
            GLib.idle_add(self.result, n, ok, rc, why, said)

    def result(self, n: int, ok: bool, _rc: int, _why: str, said: list[str]) -> bool:
        if ok:
            self.unlock()
            return False
        if n != self.attempt:                        # an attempt given up on: its failure says nothing now
            return False
        self.disarm_watchdog()
        self.end_question(None)
        self.checking = False
        for s in self.screens:
            s.settle()
        self.set_busy(False)
        # every line PAM gave as the outcome (faillock's "the account is locked", the minutes left);
        # the login's own words when it said nothing
        lines = list(dict.fromkeys(said))[-3:]
        self.say("\n".join(lines) if lines else WRONG)
        if self.typed_on is not None:
            self.typed_on.shake()
        return False

    def pam_says(self, n: int, text: str, _error: bool) -> bool:
        if n == self.attempt and self.checking:
            self.say(text)
            if self.question is None:
                self.arm_watchdog()                  # it is moving: fprintd's 10 s count afresh
        return False

    def pam_asks(self, n: int, prompt: str, echo: bool, q: queue.Queue) -> bool:
        if n != self.attempt or not self.checking or self.question is not None:
            q.put(None)
            return False
        self.disarm_watchdog()                       # waiting for you, not for PAM
        self.question = (n, q, prompt, echo)
        self.ask_timer = GLib.timeout_add_seconds(PAM_ASK_S, self.on_ask_timeout)
        for s in self.screens:
            s.ask(prompt, echo)
        self.set_busy(False)
        return False

    def answer(self, text: str) -> None:
        reply = bytearray(text, "utf-8")
        reply.append(0)
        del text
        self.end_question(reply)
        self.set_busy(True)                          # the question's words stay, greyed, until PAM answers
        self.arm_watchdog()

    def end_question(self, reply: bytearray | None) -> None:
        if self.ask_timer:
            GLib.source_remove(self.ask_timer)
            self.ask_timer = 0
        if self.question is not None:
            q, self.question = self.question[1], None
            q.put(reply)

    def on_ask_timeout(self) -> bool:
        self.ask_timer = 0
        self.end_question(None)                      # PAM fails the attempt, and the password is asked again
        self.set_busy(True)
        self.arm_watchdog()
        return False

    def escape(self) -> None:
        for s in self.screens:
            s.entry.set_text("")
        if self.question is not None:                # withdraw the question: back to the password
            self.on_ask_timeout()
            return
        if not self.checking:
            self.say("")

    def arm_watchdog(self) -> None:
        self.disarm_watchdog()
        self.watchdog = GLib.timeout_add_seconds(PAM_WATCHDOG_S, self.on_watchdog, self.attempt)

    def disarm_watchdog(self) -> None:
        if self.watchdog:
            GLib.source_remove(self.watchdog)
            self.watchdog = 0

    def on_watchdog(self, n: int) -> bool:
        self.watchdog = 0
        if n == self.attempt and self.checking and self.question is None:
            log(f"PAM said nothing for {PAM_WATCHDOG_S} s: the field is back, that attempt finishes on its own")
            self.attempt += 1                        # its result is late now (a success still unlocks)
            self.checking = False
            for s in self.screens:
                s.settle()
            self.set_busy(False)
            self.say(SLOW)
        return False


def battery() -> str:
    """The battery as the greeter's bar has it, in words: 87 %, and charging when it is."""
    b = hw.battery()
    if b is None:
        return ""
    pct, st = b
    return f"{'󰂄' if st == 'Charging' else '󰁹'} {pct}%"


def main() -> int:
    args = sys.argv[1:]
    art = None
    if "--art" in args:
        i = args.index("--art")
        if i + 1 >= len(args):
            log("--art wants a folder")
            return EXIT_NOT_LOCKED
        art = Path(args[i + 1])
        del args[i:i + 2]
    preview = "--preview" in args
    GLib.set_prgname("digitalis-lock")
    app = Lock(art, preview)
    app.run([])
    if app.status is None:                           # the loop ended without finish(): say what may be left
        return EXIT_BROKEN if app.asked else EXIT_NOT_LOCKED
    return app.status


if __name__ == "__main__":
    sys.exit(main())
