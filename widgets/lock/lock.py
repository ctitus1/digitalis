#!/usr/bin/python3
"""digitalis-lock: the lock screen, which looks like the login screen (boot/gdm).

It locks through ext-session-lock-v1 (Gtk4SessionLock), with a window on every screen. The
compositor keeps the session locked even if this process dies. Only PAM_SUCCESS unlocks.

  lock.py [--art DIR | --plain] [--ready FD] [--preview]
  --art DIR   the pictures for the mode, from boot/lock.py. Without them: the panel on graphite
  --plain     only the field and its lines on graphite, for when the first one failed
  --ready FD  write a byte there each second once this process has the lock and its loop runs
  --preview   a normal window without lock or PAM; every password is wrong

Exit status, for `digitalis lock` (lib/digitalis/lock.py):
  0  a password unlocked the session
  1  it failed after asking for the lock, or by an uncaught error. The session may still be locked.
     Another lock screen can take over (misc:allow_session_lock_restore). A signal counts as 1
  2  it failed before asking for the lock: nothing is locked
  3  another lock screen holds the session

Why: docs/decisions/0033-passwords-and-sleep.md
"""
from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import json
import math
import os
import pwd
import queue
import random
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
# Before GTK: gtk4-layer-shell has to load first.
from common import env as _env

_env.preload_layer_shell()

# GTK's own input method. The one for Wayland leaves dead keys to the compositor's, and without one
# they do nothing: the é of a password became e.
os.environ["GTK_IM_MODULE"] = "simple"

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

try:
    gi.require_version("Gtk4SessionLock", "1.0")
    from gi.repository import Gtk4SessionLock  # noqa: E402
except (ValueError, ImportError):
    Gtk4SessionLock = None

import cairo  # noqa: E402

from common import charge  # noqa: E402
from common import dark
from common import hw  # noqa: E402
from common import labels  # noqa: E402
from common import paste  # drops a paste that comes late
from common.paint import rect, rgba  # noqa: E402
from common import sleeping  # shared with `digitalis sleep`
from common.sleeping import SLEPT_S, slept  # noqa: E402
from common.which_layout import Layout  # noqa: E402

# The size that the rain's strips are drawn for, in device pixels.
REF_W, REF_H = 2560, 1600
WRONG = "Password not accepted. Try again."          # the same words in widgets/auth
REFUSED = "Answer not accepted. Try again."          # for a question after the password, such as a one-time code
SLOW = "The password check didn't finish. Try again."
EXIT_UNLOCKED, EXIT_BROKEN, EXIT_NOT_LOCKED, EXIT_TAKEN = 0, 1, 2, 3      # see the top
TRIES = "DIGITALIS_LOCK_TRIES"                       # how often connect() has started it again
PAM_WATCHDOG_S = 30                # PAM silent this long: end the attempt (fprintd waits 10)
PAM_WATCHDOG_MAX_S = 600           # that time doubles after each silence, up to this
SLEEP_WAIT_S = 40                  # wait this long for an announced sleep (logind allows 30)
PAM_LIMIT_S = 600                  # an attempt ends then, whatever PAM still says
PAM_ESC_S = 3                      # Esc can't skip the 2 s that a wrong password costs
PAM_ASK_S = 120                    # withdraw a question that nobody answers for this long
CURRENT = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "digitalis" / "current"


def seconds() -> float:
    """Return the time in seconds on the clock of GLib's timers, which stops during a sleep."""
    return GLib.get_monotonic_time() / 1e6


def log(*a) -> None:
    """Write a line to stderr. Never raises, or a full disk would stop a check with the field off.

    Don't use print(): a line that stays in sys.stderr's buffer fails again as Python ends, and the
    exit status of an unlock would be 120. See the end of the file.
    """
    with contextlib.suppress(OSError):
        os.write(2, " ".join(("digitalis-lock:", *map(str, a), "\n")).encode(errors="replace"))


def animated() -> bool:
    """Return whether the user wants motion ("Reduce motion" in GNOME's accessibility settings)."""
    return Gtk.Settings.get_default().get_property("gtk-enable-animations")


def pam_service() -> str:
    """Return the PAM service to use: the first installed of digitalis-lock, hyprlock and login.

    install.sh writes digitalis-lock: the common auth stack without pam_nologin, which refuses
    everyone but root while a shutdown is scheduled, and without the 3 s of pam_faildelay. Never
    return a name without a file: Linux-PAM then uses `other`, which denies all on Arch and Fedora.
    """
    for name in ("digitalis-lock", "hyprlock"):
        if any((Path(d) / name).is_file() for d in ("/etc/pam.d", "/usr/lib/pam.d", "/usr/etc/pam.d")):
            return name
    return "login"


PAM_SERVICE = pam_service()


# ─────────────────────────────────────────────────────────────── PAM
class Pam:
    """pam_authenticate through libpam.

    The conversation answers the first password prompt with the typed password. What PAM says goes
    to talk.show(), every later question to talk.ask(), which waits for the answer.

    Don't call pam_acct_mgmt. Its rules (expired, not at this hour) say who may open a session. This
    one is open, and a refusal would lock its owner out with the right password.

    The caller zeroes the password's bytearray. PAM frees the only copy made here. Python's own
    copies (the str from GTK, its UTF-8 bytes) can't be wiped.
    """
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
        """Return a malloc'd copy of a NUL-terminated bytearray, for PAM to free."""
        view = (ctypes.c_char * len(secret)).from_buffer(secret)
        p = self.libc.strdup(ctypes.addressof(view))
        del view                                      # while it exists, the bytearray can't change its size
        if not p:
            raise MemoryError("strdup")
        return p

    def _drop(self, arr, n: int) -> None:
        """Wipe and free the replies that PAM won't get because the conversation failed."""
        for i in range(n):
            p = arr[i].resp
            if p:
                ctypes.memset(p, 0, self.libc.strlen(p))
                self.libc.free(p)
        self.libc.free(ctypes.cast(arr, ctypes.c_void_p))

    def check(self, user: str, secret: bytearray, talk) -> tuple[bool, int, str, list[str]]:
        """Check a password. Blocks for as long as PAM takes: never call it on the UI thread.

        Returns:
            Whether it was right, PAM's code, PAM's text for the code, and what PAM said after the
            last answer.
        """
        said: list[str] = []
        answered = [False, 0]                         # [the password was given, len(said) at the last answer]

        def conv(n, msgs, resp, _data) -> int:
            # Catch everything. An exception that escapes a ctypes callback returns 0, which is
            # PAM_SUCCESS with a half-built reply.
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
                        with talk.lock:               # end() wipes the password under this lock
                            if talk.over:
                                return self.CONV_ERR
                            arr[i].resp = self._dup(secret)
                        answered[0], answered[1] = True, len(said)
                    elif style in (self.PROMPT_ECHO_OFF, self.PROMPT_ECHO_ON):
                        reply = talk.ask(text, style == self.PROMPT_ECHO_ON)
                        if reply is None:             # withdrawn, by Esc or after PAM_ASK_S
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
                    else:                             # a binary prompt or an unknown style
                        return self.CONV_ERR
                resp[0] = arr
                arr = None                            # PAM frees the replies from here on
                return self.SUCCESS
            except BaseException as e:  # noqa: BLE001  see the top of this function
                log("PAM conversation failed:", type(e).__name__)
                return self.CONV_ERR
            finally:
                if arr is not None:
                    self._drop(arr, n)

        conv_fn = self.CONV(conv)                     # keep a reference until pam_end
        conv_s = self.Conv(conv_fn, None)
        handle = ctypes.c_void_p()
        rc = self.pam.pam_start(self.service, user.encode(), ctypes.byref(conv_s), ctypes.byref(handle))
        if rc != self.SUCCESS:
            return False, rc, "pam_start failed", said
        why = ""
        try:
            rc = self.pam.pam_authenticate(handle, 0)
            if rc == self.SUCCESS:
                # Only a refresh: its failure is no reason to stay locked.
                self.pam.pam_setcred(handle, self.REFRESH_CRED)
            why = (self.pam.pam_strerror(handle, rc) or b"").decode(errors="replace")
        finally:
            self.pam.pam_end(handle, rc)
        # What PAM said before the last answer belongs to that step ("place your finger"). Return
        # what came after it, or everything if PAM asked nothing (a refusal by faillock).
        return rc == self.SUCCESS, rc, why, said[answered[1]:] if answered[0] else said


class PreviewPam:
    """Stands in for PAM in --preview: every password is wrong after 0.6 s, on the same thread."""

    def check(self, _user: str, _secret: bytearray, _talk) -> tuple[bool, int, str, list[str]]:
        time.sleep(0.6)
        return False, Pam.AUTH_ERR, "preview", []


class Talk:
    """One attempt: a password being checked, and the screen's end of PAM's conversation about it.

    PAM's thread calls show() and ask(), which reach the screen through GLib.idle_add. Only the
    attempt in Lock.talk counts. end() wipes any other at once and leaves its questions without an
    answer, because a stuck PAM may never return it.
    """

    def __init__(self, app: "Lock", secret: bytearray):
        self.app, self.secret = app, secret
        self.lock, self.over = threading.Lock(), False
        self.answers: queue.SimpleQueue = queue.SimpleQueue()
        # Only the main loop uses these:
        self.question: tuple[str, bool] | None = None    # (prompt, echo) while PAM waits for an answer
        self.more = False                        # PAM asked something after the password
        self.given()
        # PAM took the password. It opens the session unless the machine goes to sleep.
        self.right = False

    def given(self) -> None:
        """Note that PAM has an answer now, which starts its PAM_LIMIT_S again."""
        self.asked = seconds()
        self.until = self.asked + PAM_LIMIT_S

    def end(self) -> None:
        with self.lock:
            self.over = True
            self.secret[:] = bytes(len(self.secret))
        self.answers.put(None)

    def show(self, text: str, error: bool) -> None:
        GLib.idle_add(self.app.pam_says, self, text, error)

    def ask(self, prompt: str, echo: bool) -> bytearray | None:
        with self.lock:
            if self.over:
                return None
        GLib.idle_add(self.app.pam_asks, self, prompt, echo)
        return self.answers.get()


class Logind:
    """logind: the LockedHint of this session, and the word on sleep. The lock works without it.

    The administrator prompt (widgets/auth) waits while the hint is set, and nothing else sets it in
    a Hyprland session.

    on_sleep(True): the machine is about to sleep. False: it is back or stays up, which can come
    seconds after waking. None: logind can't be asked. One of them always comes at the start,
    because the signal precedes a lock that was made for a sleep.
    """

    def __init__(self, on_sleep):
        self.on_sleep = on_sleep
        self.bus = None
        self.want: bool | None = None
        self.told = False                             # a signal came: newer than the answer for _going()
        Gio.bus_get(Gio.BusType.SYSTEM, None, self._got)

    def _got(self, _src, res) -> None:
        try:
            self.bus = Gio.bus_get_finish(res)
        except GLib.Error as e:
            log("no system bus, no LockedHint:", e.message)
            self.on_sleep(None)
            return
        # By default GLib ends the process when the bus is lost.
        self.bus.set_exit_on_close(False)
        self.bus.signal_subscribe("org.freedesktop.login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
                                  "/org/freedesktop/login1", None, Gio.DBusSignalFlags.NONE, self._signal)
        self.bus.call("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.DBus.Properties", "Get",
                      GLib.Variant("(ss)", ("org.freedesktop.login1.Manager", "PreparingForSleep")), None,
                      Gio.DBusCallFlags.NONE, 5000, None, self._going)
        if self.want is not None:
            self.set(self.want)

    def _signal(self, *a) -> None:
        self.told = True
        self.on_sleep(a[5].unpack()[0])

    def _going(self, bus, res) -> None:
        try:
            going = bus.call_finish(res).unpack()[0]
        except GLib.Error as e:
            log("logind:", e.message)
            going = None
        if not self.told:
            self.on_sleep(going)

    def set(self, on: bool, wait: bool = False) -> None:
        self.want = on
        if self.bus is None:
            return
        args = ("org.freedesktop.login1", "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session",
                "SetLockedHint", GLib.Variant("(b)", (on,)), None, Gio.DBusCallFlags.NONE, 1000, None)
        try:
            if wait:                                  # on the way out: the process would end before it is sent
                self.bus.call_sync(*args)
            else:
                self.bus.call(*args, None, None)
        except GLib.Error as e:
            log("LockedHint:", e.message)


# ─────────────────────────────────────────────────────────────── the rain (boot/gdm/rain/sim.js)
class Sim:
    """The rules of the rain.

    Keep in step with boot/gdm/rain/sim.js, boot/generate.py (Rain) and
    boot/plymouth/digitalis.script.

    A stream has the keys c, li, v, L, spd, pos, nxt, op and glow. `cols` beyond the login's own
    columns, on a screen wider than 16:10, get streams of their own.
    """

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
        """Fill the extra columns, each with a copy of one of the login's at random.

        Speeds and glyphs are new, so no column repeats. New streams would start empty instead and
        rain in from the top.
        """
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
        self.ncol = cols                              # the beats use all columns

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
    """Return the mode's colours from palette.json in the form of theme.json, or None.

    For a lock without its pictures: the plain panel then has this mode's colours too.
    """
    try:
        p = json.loads((CURRENT / "palette.json").read_text())
        m = p["modes"][p["mode"]]
        colors = {k: v for k, v in m.items() if isinstance(v, str) and v.startswith("#")}
        fonts = p.get("fonts") or {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    t = {"colors": colors, "ui": fonts.get("ui", "Inter"), "display": fonts.get("display", "Barlow Semi Condensed")}
    if colors.get("primary_fill") and colors.get("primary"):          # as boot/lock.py: halfway between the two
        a, b = rgba(colors["primary_fill"]), rgba(colors["primary"])
        t["win_border"] = "#%02x%02x%02x" % tuple(round(255 * (x + y) / 2) for x, y in
                                                  ((a.red, b.red), (a.green, b.green), (a.blue, b.blue)))
    return t


class Art:
    """The pictures for the mode, loaded once for all screens."""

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
    """The falling rain of the login screen: the backdrop, and a strip for each stream.

    The frame clock steps it, from run(True) to run(False). Without animations it stands still.
    """

    def __init__(self, art: Art):
        super().__init__()
        self.art = art
        self.sim: Sim | None = None
        self.size = (0, 0)
        self.t0 = None
        self.steps = 0
        bg = (art.rain or {}).get("bg") or (art.theme or {}).get("colors", {}).get("bg", "#171514")
        self.bg_color = rgba(bg)
        self.ticks = 0
        self.run(True)

    def run(self, on: bool) -> None:
        if on and not self.ticks and self.art.rain and self.art.strips and animated():
            self.ticks = self.add_tick_callback(self.on_tick)
        elif not on and self.ticks:
            self.remove_tick_callback(self.ticks)
            self.ticks = 0

    def _layout(self, w: int, h: int) -> None:
        d = self.art.rain
        # As on the login screen, in logical px for each reference px. The screen's scale cancels
        # out. A wider screen gets more columns, not wider ones.
        u = min(w / REF_W, h / REF_H)
        self.cw, self.ch = d["colw"] * u, d["cell"] * u
        self.dim = d["dim"]
        self.sim = Sim(d, h / self.ch, math.ceil(w / self.cw))
        self.size = (w, h)

    def do_size_allocate(self, w, h, baseline):
        # Lay the rain out here and not in the first tick, or the first frame has no strips.
        if self.art.rain and self.art.strips and w > 0 and h > 0 and (w, h) != self.size:
            self._layout(w, h)

    def on_tick(self, _w, clock) -> bool:
        w, h = self.get_width(), self.get_height()
        if w <= 0 or h <= 0:
            return True
        if (w, h) != self.size:
            self._layout(w, h)
        t = clock.get_frame_time() / 1e6
        if self.t0 is None:
            self.t0, self.steps = t, 0
        due = int((t - self.t0) * self.art.rain["rain"]["FPS"]) - self.steps
        if due > 3:                                   # the screen was off: go on from here, don't catch up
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
            k = max(w / bg.get_width(), h / bg.get_height())          # cover, as at the login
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
    """The panel, with a window's shadow around it and the title row (head.png) on its top edge.

    The shadow has the values of config/hypr/hyprland.conf and boot/gdm/rain/shadow.js. It is drawn
    once for each size, in device pixels, and not under the panel, whose glass shows the rain.
    """

    def __init__(self, child: Gtk.Widget, art: Art):
        super().__init__()
        self.child, self.art = child, art
        child.set_parent(self)
        sh = (art.theme or {}).get("shadow") or {"range": 18, "power": 3, "dy": 6, "alpha": 0.627, "radius": 3}
        self.sh = sh
        self.m = math.ceil(sh["range"] + sh["dy"])
        self.tex = None
        self.tex_size = (0, 0, 0)
        self.made: dict = {}                       # the last few sizes' shadows, for messages that come and go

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
        # The points at one distance from a rounded box form that box, grown. Filled from the
        # outside in, each with its own alpha, the boxes give the exact curve.
        cr.set_operator(cairo.OPERATOR_SOURCE)
        d = float(sh["range"])
        while d >= 0:
            cr.set_source_rgba(0, 0, 0, sh["alpha"] * (1 - d / sh["range"]) ** sh["power"])
            box(m - d, m + sh["dy"] - d, w + 2 * d, h + 2 * d, sh["radius"] + d)
            cr.fill()
            d -= 0.25
        cr.set_operator(cairo.OPERATOR_CLEAR)          # nothing under the panel
        box(m, m, w, h, sh["radius"])
        cr.fill()
        surf.flush()
        data = GLib.Bytes.new(bytes(surf.get_data()))
        return Gdk.MemoryTexture.new(W * sc, H * sc, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, data, surf.get_stride())

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        w, h = self.get_width(), self.get_height()
        sc = max(1, self.get_scale_factor())          # 2 at a scale of 1.25: sharp, as at the login
        if (w, h, sc) != self.tex_size:
            key = (w, h, sc)
            tex = self.made.pop(key, None) or self._shadow(w, h, sc)
            self.made[key] = tex
            while len(self.made) > 4:
                self.made.pop(next(iter(self.made)))
            self.tex, self.tex_size = tex, key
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
    """A picture at a given size in logical px. Gtk.Picture would take the size of the file.

    The pictures are drawn at twice their size, for sharp edges at a scale of 1.25.
    """

    def __init__(self, tex: Gdk.Texture, w: float, h: float):
        super().__init__()
        self.tex, self.w, self.h = tex, w, h

    def do_measure(self, orientation, _for_size):
        n = round(self.w if orientation == Gtk.Orientation.HORIZONTAL else self.h)
        return n, n, -1, -1

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        s.append_texture(self.tex, rect(0, 0, self.get_width(), self.get_height()))


class Photo(Gtk.Widget):
    """The account's picture, cropped to a square of `side` logical px.

    A Gtk.Picture would take the size of the file, and a large one would push the field away.
    """

    def __init__(self, tex: Gdk.Texture, side: int, radius: float):
        super().__init__()
        self.tex, self.side, self.radius = tex, side, radius
        self.set_overflow(Gtk.Overflow.HIDDEN)

    def do_measure(self, _orientation, _for_size):
        return self.side, self.side, -1, -1

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        w, h, tw, th = self.get_width(), self.get_height(), self.tex.get_width(), self.tex.get_height()
        k = max(w / tw, h / th)
        # Keep the RoundedRect in a variable: PyGObject doesn't copy what init_from_rect returns,
        # and the clip would point into freed memory.
        clip = Gsk.RoundedRect()
        clip.init_from_rect(rect(0, 0, w, h), self.radius)
        s.push_rounded_clip(clip)
        s.append_scaled_texture(self.tex, Gsk.ScalingFilter.TRILINEAR, rect((w - tw * k) / 2, (h - th * k) / 2, tw * k, th * k))
        s.pop()


class Stage(Gtk.Widget):
    """Places the parts of a screen: the backdrop, the bar, the panel, and the wordmark at the foot.

    The panel is centred as if it had one line of status. More lines only add to its foot, so that
    the field doesn't move while someone types. It moves up only if its foot would leave the screen.
    The wordmark hides if the panel comes within PLATE_GAP of it. All this comes from the size given
    here, because a monitor that was just plugged in reports 0 x 0.
    """
    PLATE_GAP, EDGE = 24, 12

    def __init__(self, panel: Gtk.Widget, extra, back: Gtk.Widget | None = None, bar: Gtk.Widget | None = None,
                 plate: Gtk.Widget | None = None, plate_bottom: int = 0):
        super().__init__()
        self.panel, self.extra, self.back, self.bar, self.plate = panel, extra, back, bar, plate
        self.plate_bottom = plate_bottom
        for w in (back, bar, panel, plate):          # in drawing order
            if w is not None:
                w.set_parent(self)

    def do_measure(self, _orientation, _for_size):
        return 0, 0, -1, -1

    @classmethod
    def places(cls, height: int, panel: int, extra: int, plate_top: int | None) -> tuple[int, bool]:
        """Return the panel's top and whether the wordmark shows.

        extra: how much higher the panel is than with one line of status.
        """
        top = (height - (panel - extra)) // 2
        top = max(0, min(top, height - cls.EDGE - panel))
        return top, plate_top is not None and top + panel + cls.PLATE_GAP <= plate_top

    def do_size_allocate(self, w, h, _baseline):
        def put(child, cw, ch, x, y):
            child.allocate(cw, ch, -1, Gsk.Transform.new().translate(Graphene.Point().init(x, y)))
        natural = lambda c, o, size=-1: c.measure(o, size)[1]
        across, down = Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL
        if self.back is not None:
            put(self.back, w, h, 0, 0)
        if self.bar is not None:
            put(self.bar, max(w, self.bar.measure(across, -1)[0]), natural(self.bar, down, w), 0, 0)
        pw = natural(self.panel, across)
        ph = natural(self.panel, down, pw)
        lw = lh = 0
        if self.plate is not None:
            lw, lh = natural(self.plate, across), natural(self.plate, down)
        top, shown = self.places(h, ph, self.extra(), h - self.plate_bottom - lh if self.plate is not None else None)
        put(self.panel, pw, ph, (w - pw) // 2, top)
        if self.plate is not None:
            self.plate.set_opacity(1 if shown else 0)
            put(self.plate, lw, lh, (w - lw) // 2, h - self.plate_bottom - lh)

    def do_dispose(self):
        for w in (self.back, self.bar, self.panel, self.plate):
            if w is not None:
                w.unparent()
        self.back = self.bar = self.panel = self.plate = None


def avatar_icon(size: int) -> Gtk.Widget | None:
    """Return the login screen's picture for a user without one, or None if no theme has it.

    It comes from Yaru, GDM's icon theme on Ubuntu, else from the desktop's theme or Adwaita.
    """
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
    # Without any colours use plain grey, never the hue of another mode.
    t = theme or {}
    c = {"bg": "#171514", "surface": "#242221", "fg": "#ece8e4", "fg_dim": "#bfbbb8", "muted": "#8a8580",
         "border": "#3a3633", "border_strong": "#4a4541", "primary": "#bfbbb8", "primary_text": "#ece8e4",
         "warn": "#e0a030", "error": "#ff969c",
         "selection": "#bfbbb855", **t.get("colors", {})}
    ui, disp = t.get("ui", "Inter"), t.get("display", "Barlow Semi Condensed")
    glass = t.get("glass", 0.6)
    p = t.get("panel", {"inner": 360, "pad": 28, "head": 28, "border": 2, "radius": 3})
    bg = rgba(c["bg"])
    r, g, b = (round(255 * x) for x in (bg.red, bg.green, bg.blue))
    return f"""
window.lock {{ background: {c['bg']}; }}
.bar {{ padding: 0 14px; min-height: 31px; background: rgba({r}, {g}, {b}, {glass}); border-bottom: 1px solid {c['border']}; }}
.reading {{ font-family: "{ui}"; font-size: 13px; font-feature-settings: "tnum"; color: {c['fg']}; }}
.reading.charging {{ color: {c['primary_text']}; }}
.charge-mark {{ -gtk-icon-palette: success {c['primary_text']}; }}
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
entry.pw > text > placeholder {{ color: {c['fg_dim']}; opacity: 1; }}
entry.pw selection {{ background: {c['selection']}; }}
entry.pw:disabled {{ color: {c['muted']}; border-color: {c['border']}; }}
/* GTK's own sign for caps lock: the line under the field says it in words */
entry.pw > image.caps-lock-indicator {{ -gtk-icon-size: 1px; margin: 0; opacity: 0; }}
.msg {{ font-family: "{ui}"; font-size: 11pt; color: {c['fg_dim']}; }}
.msg.error {{ color: {c['error']}; }}
button.layout {{
  background: none; border: none; box-shadow: none; outline: none; min-height: 0; min-width: 0; padding: 2px 8px; border-radius: 3px;
  font-family: "{ui}"; font-weight: 400; font-size: 11pt; color: {c['fg_dim']};
}}
button.layout:hover {{ background: {c['surface']}; color: {c['fg']}; }}
.caps {{ font-family: "{ui}"; font-size: 11pt; color: {c['warn']}; }}
"""


def user_name() -> tuple[str, str]:
    """Return the login name, and the name the login screen shows: the real name if there is one."""
    pw = pwd.getpwuid(os.getuid())
    real = (pw.pw_gecos or "").split(",")[0].strip()
    return pw.pw_name, real or pw.pw_name


def no_password() -> bool:
    """Return whether the account has no password, as a child's may. PAM then takes an empty one.

    For others, Enter in the empty field asks nothing: it would count as a wrong password.
    """
    try:
        said = subprocess.run(["passwd", "--status"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return said.split()[1:2] == ["NP"]


def photo() -> Gdk.Texture | None:
    """Return the account's picture from AccountsService, as at the login, or from ~/.face."""
    login = pwd.getpwuid(os.getuid()).pw_name
    for p in (Path("/var/lib/AccountsService/icons") / login, Path.home() / ".face"):
        try:
            if p.is_file() and p.stat().st_size > 0:
                return Gdk.Texture.new_from_filename(str(p))
        except (OSError, GLib.Error) as e:
            log(f"no picture from {p}:", e)
    return None


class Screen:
    """The lock screen of one monitor: rain, bar, panel and wordmark.

    All fields share one buffer, so a password can begin on one monitor and end on another.
    plain: Only the field and its lines, for a monitor whose full screen failed. It must still
    unlock.
    """

    def __init__(self, app: "Lock", monitor: Gdk.Monitor | None, plain: bool = False):
        self.app, self.monitor = app, monitor
        win = Gtk.Window(application=app)
        win.add_css_class("lock")
        win.set_decorated(False)
        # Refuse GTK's inspector (Ctrl+Shift+D or I). It first opens a modal dialog, which a locked
        # screen doesn't show and which takes every key from the field for good.
        win.connect("enable-debugging", lambda w, _t: w.stop_emission_by_name("enable-debugging") or True)
        self.win = win
        self.entry = Gtk.PasswordEntry()
        self.entry.add_css_class("pw")
        self.entry.set_property("placeholder-text", "Password")
        self.entry.set_size_request(264, -1)
        self.entry.set_halign(Gtk.Align.CENTER)
        self.text = self.entry.get_delegate()          # the GtkText inside has the buffer and the focus
        if app.buffer is not None:
            self.text.set_buffer(app.buffer)
        self.entry.connect("activate", lambda *_: app.submit(self))
        self.bare_field()
        # One line under the field always keeps its room, for the message or for Caps Lock. With
        # both, Caps Lock comes below.
        self.lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.msg = Gtk.Label()
        self.msg.add_css_class("msg")
        self.msg.set_wrap(True)
        self.msg.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.msg.set_max_width_chars(40)
        self.msg.set_justify(Gtk.Justification.CENTER)
        self.caps = Gtk.Label(label="Caps Lock is on")
        self.caps.add_css_class("caps")
        self.lines.append(self.msg)
        self.lines.append(self.caps)
        self.caps_on = False
        self.layout = Layout(self.show_caps)
        self.clock = Gtk.Label()
        self.clock.add_css_class("reading")
        self.status = Gtk.Label()
        self.status.add_css_class("reading")
        self.charger = charge.Mark(16)
        self.shake_id = 0
        self.rain: Backdrop | None = None
        if plain:
            self._plain()
        else:
            self._full()

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        win.add_controller(keys)
        # The screens share the buffer, but each has its own caret, which starts at 0. Move it to
        # the end, or typing goes on in front of what was typed on the other screen.
        win.connect("notify::is-active", lambda *_: self.text.set_position(-1))
        self.message(app.said)
        self.busy(app.busy_now())
        if app.busy_now():
            self.checking(app.dots)
        if app.talk is not None and app.talk.question is not None:
            self.ask(*app.talk.question)
        win.connect("destroy", lambda *_: app.drop(self))
        self.gone_id = monitor.connect("invalidate", lambda *_: app.drop(self)) if monitor is not None else 0

    def bare_field(self) -> None:
        """Turn off what GTK adds to a text field: the menu, Show Text and the emoji picker.

        With Show Text anyone at a locked screen could read the pasted clipboard or a half-typed
        password. A lock surface shows no popover, but one that opens still takes the keys.
        """
        t = self.text
        t.action_set_enabled("misc.toggle-visibility", False)
        t.action_set_enabled("menu.popup", False)
        t.set_input_hints(t.get_input_hints() | Gtk.InputHints.NO_EMOJI)
        # An answer that PAM shows as typed would show a paste too, even one that began before.
        paste.guard(t, self.paste_turn)
        right = Gtk.GestureClick(button=3, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        right.connect("pressed", lambda g, *_: g.set_state(Gtk.EventSequenceState.CLAIMED))
        self.entry.add_controller(right)

    def paste_turn(self) -> int | None:
        self.app.awake()
        return None if self.text.get_visibility() or not self.entry.get_sensitive() else self.app.turn

    def _full(self) -> None:
        app = self.app
        bar = Gtk.CenterBox()
        bar.add_css_class("bar")
        bar.set_center_widget(self.clock)
        battery = Gtk.Box(spacing=2)
        battery.append(self.status)
        battery.append(self.charger)
        bar.set_end_widget(battery)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        panel.add_css_class("panel")
        panel.set_size_request(app.panel_w, -1)
        user = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        user.set_margin_top(24)
        av = Gtk.Box()
        av.add_css_class("avatar")
        av.set_halign(Gtk.Align.CENTER)
        img = app.photo and Photo(app.photo, 96, 2)      # inside the tile's 1 px border and its corners
        if not img:
            img = avatar_icon(52)
            if img is None:                           # no theme has it: use the initial
                img = Gtk.Label(label=app.real_name[:1].upper())
            img.set_hexpand(True)
            img.set_vexpand(True)
        av.append(img)
        user.append(av)
        user.append(self.name())
        panel.append(user)
        panel.append(self.entry)
        panel.append(self.layout)
        panel.append(self.lines)
        self.rain = Backdrop(app.art)
        logo = app.art.logo                              # drawn at twice the size
        plate = Pic(logo, logo.get_width() / 2, logo.get_height() / 2) if logo is not None else None
        self.win.set_child(Stage(Framed(panel, app.art), self.extra, self.rain, bar, plate, app.plate_bottom))

    def name(self) -> Gtk.Label:
        """Return the user's name. A long one takes two lines, and the panel keeps its width."""
        n = Gtk.Label(label=self.app.real_name, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=2, ellipsize=Pango.EllipsizeMode.END,
                      max_width_chars=24, justify=Gtk.Justification.CENTER)
        n.add_css_class("name")
        return n

    def _plain(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for w in (self.clock, self.name(), self.entry, self.layout, self.lines):
            box.append(w)
        self.win.set_child(Stage(box, self.extra))

    def extra(self) -> int:
        """Return how much higher the status is than one line. See Stage."""
        one = self.msg.create_pango_layout("X").get_pixel_size()[1]
        return max(0, self.lines.measure(Gtk.Orientation.VERTICAL, self.lines.measure(Gtk.Orientation.HORIZONTAL, -1)[1])[1] - one)

    def on_key(self, c, keyval, _code, mods) -> bool:
        self.app.awake()                             # first: what is in the field may be void
        # The compositor runs no shortcuts while locked. Without this, Super+L would type an "l".
        if mods & Gdk.ModifierType.SUPER_MASK:
            if keyval == Gdk.KEY_space:              # GNOME's key for it, also on its lock screen
                self.layout.next()
            return True
        if keyval == Gdk.KEY_Escape:
            self.app.escape()
            return True
        if self.entry.get_sensitive() and not self.typing_here():
            # grab_focus() would select what was typed, and this key would replace it.
            self.text.grab_focus_without_selecting()
            return c.forward(self.text)              # the key was on its way to the old focus
        return False

    def typing_here(self) -> bool:
        """Return whether the field has focus. Its GtkText has it, never the PasswordEntry."""
        f = self.win.get_focus()
        return f is not None and (f is self.entry or f.is_ancestor(self.entry))

    def show_caps(self, on: bool) -> None:
        self.caps_on = on
        self.show_lines()

    def message(self, _text: str) -> None:
        self.show_lines()

    def show_lines(self) -> None:
        """Show the message or the Caps Lock line. One line keeps its room, so the panel stays."""
        said = self.app.said
        self.msg.set_text(said or WRONG)
        self.msg.set_opacity(1 if said else 0)
        self.msg.set_visible(bool(said) or not self.caps_on)
        self.caps.set_visible(self.caps_on)
        (self.msg.add_css_class if self.app.bad else self.msg.remove_css_class)("error")

    def busy(self, on: bool) -> None:
        if on and self.typing_here():
            # First: a field that is turned off while it has focus isn't notified that it lost it.
            self.win.set_focus(None)
        self.entry.set_sensitive(not on)
        if not on and not self.typing_here():
            self.text.grab_focus_without_selecting()

    def ask(self, prompt: str, echo: bool) -> None:
        """Show a question that PAM asks after the password. echo: show the answer as typed."""
        p = prompt.strip().rstrip(":").strip()
        self._field(p[:1].upper() + p[1:] if p else "Answer" if echo else "Password", echo)

    def checking(self, dots: int) -> None:
        """Show as many grey dots as were typed, as a placeholder. The password itself is wiped."""
        self._field("●" * min(dots, 16) or "Password", False)       # 16: as many as fit

    def settle(self) -> None:
        """Ask for the password again."""
        self._field("Password", False)

    def _field(self, placeholder: str, visible: bool) -> None:
        # Change only what differs, and only while the field is off, as Lock does. In a field that
        # is about to lose focus, GTK restarts the caret's blinking and then logs a warning.
        if self.entry.get_property("placeholder-text") != placeholder:
            self.entry.set_property("placeholder-text", placeholder)
        if self.text.get_visibility() != visible:
            self.text.set_visibility(visible)

    def shake(self) -> None:
        """Swing the field left and right for 0.3 s, as the login screen does.

        Stepped by the frame clock: a 16 ms timer would move it unevenly at 240 Hz.
        """
        if not animated():
            return                                   # the message says it
        if self.shake_id:
            self.entry.remove_tick_callback(self.shake_id)
        start = [None]

        def step(_w, clock) -> bool:
            now = clock.get_frame_time() / 1e6
            if start[0] is None:
                start[0] = now
            t = (now - start[0]) / 0.3
            if t >= 1:
                self.entry.set_margin_start(0)
                self.entry.set_margin_end(0)
                self.shake_id = 0
                return False
            dx = round(8 * math.sin(t * math.pi * 6) * (1 - t))
            self.entry.set_margin_start(max(0, dx) * 2)
            self.entry.set_margin_end(max(0, -dx) * 2)
            return True
        self.shake_id = self.entry.add_tick_callback(step)


class Lock(Gtk.Application):
    """Locks the session, keeps a Screen on every monitor, and runs the attempts.

    Three rules, with their reasons in docs/decisions/0033-passwords-and-sleep.md:

    - What is typed, pasted, asked or checked belongs to one waking period. It is void as soon as a
      sleep is announced or has happened, so every handler calls awake() first. While an announced
      sleep is still to come, a right password waits.
    - Only the Talk in self.talk is an attempt. A right password in any other opens nothing.
    - The field is off only while an attempt runs, and then a timer runs too: self.timer, or the one
      in unlock().
    """

    def __init__(self, art_dir: Path | None, preview: bool, ready: int | None = None, plain: bool = False):
        super().__init__(application_id=None, flags=0)
        self.art_dir, self.preview, self.ready, self.plain = art_dir, preview, ready, plain
        self.login, self.real_name = user_name()
        self.photo = None if plain else photo()
        self.screens: list[Screen] = []
        self.status: int | None = None               # the exit status, set by finish()
        # lock() was called. A failure from here on may leave the session locked.
        self.asked = False
        self.locked = False
        self.dark: frozenset[str] = frozenset()      # the names of the screens that are off
        self.instance = None
        self.built = False
        self.logind: Logind | None = None
        self.buffer = None
        self.panel_w = 420
        self.plate_bottom = 48
        self.talk: Talk | None = None                # the attempt that runs
        self.timer = 0                               # GLib source: the end of what the attempt waits for
        self.patience = PAM_WATCHDOG_S               # s of silence that PAM may have next
        self.typed_on: Screen | None = None          # where the password was typed: that one shakes
        self.said, self.bad = "", False              # the message on every screen, and whether it is an error
        self.dots = 0                                # number of characters being checked
        self.turn = 0                                # changes with each emptying (widgets/common/paste.py)
        self.slept = slept()                         # slept() at the start of this waking period
        self.going = 0                               # GLib source while an announced sleep is still to come
        # PID and pidfd of a stopped process that had the sleep lock at the last look. See
        # sleeping.retire().
        self.stale: tuple[int, int] | None = None
        self.opening = None                          # the sleep lock, once a password opens the session
        self.connect("activate", self.build)

    # ── locking ───────────────────────────────────────────────────────
    def build(self, _app) -> None:
        if self.built:                               # activated a second time
            return
        self.built = True
        self.hold()
        try:
            self.prepare()
            if self.preview:
                sc = Screen(self, None, self.plain)
                self.screens.append(sc)
                sc.win.fullscreen()
                sc.win.present()
                self.tick()
                sc.text.grab_focus_without_selecting()
                return
        except Exception:  # noqa: BLE001  end the process, don't leave it on hold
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
            self.await_sleep(True)                   # until logind answers: this lock may be for a sleep
            self.logind = Logind(self.on_sleep)
        except Exception:  # noqa: BLE001
            log("could not set up the lock; nothing is locked:\n" + traceback.format_exc())
            self.finish(EXIT_NOT_LOCKED)
            return
        self.asked = True
        if not inst.lock():
            log("the session could not be locked (the library refused)")
            self.finish(EXIT_NOT_LOCKED)

    def prepare(self) -> None:
        """Do all that can fail before the lock is requested: pictures, style, PAM."""
        self.art = None if self.plain else Art(self.art_dir)
        if self.art and self.art.theme:
            p = self.art.theme.get("panel", {})
            self.panel_w = p.get("inner", 360) + 2 * p.get("pad", 28) + 2 * p.get("border", 2)
        Gtk.Settings.get_default().set_property("gtk-cursor-aspect-ratio", 0.1)    # the login screen's caret, 2 px
        Gtk.Settings.get_default().set_property("gtk-enable-primary-paste", False)  # no paste by middle click
        _env.ours()                                    # keeps the user's gtk.css out
        prov = Gtk.CssProvider()
        prov.load_from_string(css(self.art.theme if self.art else None))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.buffer = Gtk.PasswordEntryBuffer()        # never swapped, wiped when freed
        self.pam = PreviewPam() if self.preview else Pam()
        if not self.preview:
            log("PAM service:", PAM_SERVICE)
        GLib.timeout_add_seconds(1, self.tick)

    def on_monitor(self, inst, monitor: Gdk.Monitor) -> None:
        # The library makes the window this monitor's lock surface and shows it. Don't present() it:
        # GTK would give it an ordinary surface first, and the lock surface couldn't use it.
        for plain in ((True,) if self.plain else (False, True)):
            try:
                sc = Screen(self, monitor, plain)
            except Exception:  # noqa: BLE001  without a surface, Hyprland shows its own
                log(f"lock screen for a monitor failed{' (plain)' if plain else ''}:\n" + traceback.format_exc())
                continue
            sc.win.connect_after("realize", self.still_there, monitor)
            try:
                inst.assign_window_to_monitor(sc.win, monitor)
            except Exception:  # noqa: BLE001
                log("could not put the lock screen on a monitor:\n" + traceback.format_exc())
                sc.win.destroy()
                break
            if not monitor.is_valid():               # drop() came before there was anything to forget
                sc.win.destroy()
                return
            self.screens.append(sc)
            self.darken(self.dark)
            log(f"lock screen on {monitor.get_connector()}")
            self.tick()
            GLib.idle_add(lambda sc=sc: (sc.busy(self.busy_now()), False)[1])     # focus the field, once shown
            return
        # Nothing on this monitor can unlock. If no other one can, exit, so that `digitalis lock`
        # starts the next lock screen.
        if not self.screens:
            self.finish(EXIT_BROKEN)

    def darken(self, names: frozenset[str]) -> bool:
        """Let it rain on the screens that are on, and not on these."""
        self.dark = names
        for sc in self.screens:
            if sc.rain is not None and sc.monitor is not None:
                sc.rain.run(sc.monitor.get_connector() not in names)
        return False

    def still_there(self, win: Gtk.Window, monitor: Gdk.Monitor) -> None:
        """Hide the window before it is mapped if its monitor went while the window was made.

        WORKAROUND(hyprland 0.53): a lock surface for a monitor that is gone crashes Hyprland. Making
        the window takes up to half a second, so hear of what happened in that time first. One that
        goes in the last instant still crashes it.
        """
        for _ in range(20):
            asked = time.monotonic()
            win.get_display().sync()                 # another monitor may come meanwhile, and take its time
            if not monitor.is_valid() or time.monotonic() - asked < 0.02:
                break
        if not monitor.is_valid():
            log("a monitor went before it had its lock screen")
            win.set_visible(False)

    def drop(self, sc: Screen) -> None:
        """Forget a screen whose window or monitor is gone, also a DisplayPort one that sleeps."""
        if sc in self.screens:
            self.screens.remove(sc)
            if sc.gone_id and sc.monitor is not None:
                sc.monitor.disconnect(sc.gone_id)
                sc.gone_id = 0
        if self.typed_on is sc:
            self.typed_on = None

    def on_locked(self, *_a) -> None:
        self.locked = True
        if self.ready is not None:
            os.set_blocking(self.ready, False)
            self.beat()
            GLib.timeout_add_seconds(1, self.beat)
        log("locked")
        dark.follow(lambda names: GLib.idle_add(self.darken, names))
        if self.logind:
            self.logind.set(True)

    def beat(self) -> bool:
        """Write a byte to --ready: this process has the lock, and its main loop runs.

        lock_run in lib/digitalis/lock.py ends a lock screen that stops writing. So don't write if
        there are monitors and none has a field. Without a monitor, nothing is wrong.
        """
        if not self.screens and Gdk.Display.get_default().get_monitors().get_n_items():
            return True
        with contextlib.suppress(OSError):
            os.write(self.ready, b"1")
        return True

    def on_failed(self, *_a) -> None:
        if self.locked:                              # the compositor ended the lock
            log("the lock was ended by the compositor")
            self.finish(EXIT_BROKEN)
            return
        log("the session could not be locked (another lock screen holds it, or the library failed)")
        self.finish(EXIT_TAKEN)

    def on_unlocked(self, *_a) -> None:
        """End, after an unlock. The library calls this before it asks the compositor to unlock.

        Nothing here may take time, so main() clears logind's hint afterwards.
        """
        self.finish(EXIT_UNLOCKED)

    def unlock(self) -> None:
        """Unlock the session. on_unlocked() then ends the process.

        If that doesn't come within 3 s, exit by what the library says: 0 if the lock is gone, or 1,
        and another lock screen takes over.
        """
        if self.instance is None or self.status is not None:
            return
        self.instance.unlock()

        def check():
            if self.status is None:
                log("no \"unlocked\" from the library after unlock()")
                if self.instance.is_locked():
                    self.finish(EXIT_BROKEN)
                else:
                    self.on_unlocked()
            return False
        GLib.timeout_add_seconds(3, check)

    def finish(self, status: int) -> None:
        if self.status is not None:                  # "failed" and a refused lock() both end here
            return
        self.status = status
        self.release()
        self.quit()

    def tick(self) -> bool:
        self.look()
        now = GLib.DateTime.new_now_local()
        disp = ((self.art.theme if self.art else None) or {}).get("display", "Barlow Semi Condensed")
        text = f"{caps(now.format('%a %-d %b'), disp)}  {now.format('%H:%M')}"
        pct, state = (None, "") if self.plain else battery()
        status = "" if pct is None else f"{caps('BAT', disp)} {pct}%"
        for sc in self.screens:
            sc.clock.set_markup(text)
            sc.status.set_markup(status)
            sc.status.update_property([Gtk.AccessibleProperty.LABEL], [f"battery {pct}%, {labels.battery_word(state)}" if status else ""])
            (sc.status.add_css_class if state == "Charging" else sc.status.remove_css_class)("charging")
            sc.charger.show_state(state)
        return True

    # ── sleep ─────────────────────────────────────────────────────────
    def awake(self) -> bool | None:
        """Return whether this is still the same waking period, or None if the clocks don't tell.

        If it is a new one, everything typed or running is void. Call this first in every handler.
        """
        now, was = slept(), self.slept
        if now is None or was is None:
            self.slept = was if now is None else now
            return None
        if now - was < SLEPT_S:
            return True
        self.slept = now
        self.await_sleep(False)
        self.void()
        return False

    def look(self) -> None:
        """Look each second for what no event reports: a sleep that ended, a sleep lock released."""
        self.awake()
        if self.talk is not None and self.talk.right:
            self.open()

    def on_sleep(self, going: bool | None) -> bool:
        """Handle logind's word on sleep. None: it can't be asked, or SLEEP_WAIT_S is over."""
        same = self.awake()
        if going is False and same is None:          # back or not gone at all; the clocks don't tell
            self.await_sleep(False)
            self.void(SLOW if self.talk is not None else "")
        elif going:
            self.void()
            self.await_sleep(True)
        elif self.going:
            self.await_sleep(False)
            if self.talk is not None and self.talk.right:
                if going is False and same:
                    self.open()
                else:
                    log("no word on whether the machine sleeps: the password is asked again")
                    self.void(SLOW)
        return False

    def await_sleep(self, on: bool) -> None:
        if self.going:
            GLib.source_remove(self.going)
        self.going = GLib.timeout_add_seconds(SLEEP_WAIT_S, self.on_sleep, None) if on else 0

    def open(self) -> None:
        """Unlock after a right password, unless the machine is about to sleep.

        `digitalis sleep` can have the sleep lock before the sleep is announced, or for one that is
        refused. look() calls this again until the lock is free.
        """
        if self.going or self.opening is not None:
            return
        try:
            self.opening = sleeping.hold()
        except OSError as e:                         # without that lock, the owner still gets in
            log("no lock to open with:", e)
            self.opening = contextlib.nullcontext()
        # Whoever puts the machine to sleep has the lock and releases it later. One that is stopped
        # (SIGSTOP) would keep it, so end that one.
        if self.opening is None:
            self.stale = sleeping.retire(self.stale, sleeping.holders())
        # Look at the clocks once more, right before it opens.
        if self.opening is not None and self.awake() is False:
            with self.opening:
                self.opening = None
        elif self.opening is not None:
            self.set_timer(0)
            self.unlock()

    # ── attempts ──────────────────────────────────────────────────────
    def busy_now(self) -> bool:
        return self.talk is not None and self.talk.question is None

    def void(self, text: str = "") -> None:
        """End what is typed, pasted, asked or checked. Ask for the password in an empty field.

        First forget the attempt, then tell PAM that its question is withdrawn: an optional module
        may fail there, and PAM still report success.
        """
        talk, self.talk = self.talk, None
        self.set_timer(0)
        self.clear()                                 # half a code would stand in front of the password
        if talk is not None:
            talk.end()
            self.settle()
        self.say(text, bad=bool(text))               # text only ever says why it failed

    def settle(self) -> None:
        """Make every field ask for the password again."""
        self.set_busy(True)                          # off while its placeholder changes: see Screen._field
        for s in self.screens:
            s.settle()
        self.set_busy(False)

    def set_timer(self, seconds: int) -> None:
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add_seconds(seconds, self.on_timer) if seconds else 0

    def pam_time(self) -> None:
        """Set the timer for PAM's next word: self.patience, or what is left of PAM_LIMIT_S."""
        left = self.talk.until - seconds()
        if left > 0:
            self.set_timer(math.ceil(min(self.patience, left)))
        else:
            self.on_timer()

    def on_timer(self) -> bool:
        self.awake()
        if self.talk is not None:
            if self.talk.right:
                log("a password was right, but whether the machine sleeps is still open: asked for again")
            elif self.talk.question is None:
                log("no answer from PAM in its time: the field is back, that attempt is over")
                self.patience = min(2 * self.patience, PAM_WATCHDOG_MAX_S)
            self.void(SLOW)
        return False

    def say(self, text: str, bad: bool = False) -> None:
        self.said, self.bad = text, bad
        for s in self.screens:
            s.message(text)

    def set_busy(self, on: bool) -> None:
        for s in self.screens:
            s.busy(on)

    def clear(self) -> None:
        """Empty the field on every screen, and the shared buffer.

        Without a screen left, the text would otherwise wait in the buffer for the next monitor.
        """
        self.turn += 1
        if self.buffer is not None:
            self.buffer.delete_text(0, -1)
        for s in self.screens:
            s.entry.set_text("")                     # a screen may have kept a buffer of its own

    def submit(self, sc: Screen) -> None:
        self.awake()
        text = sc.entry.get_text()
        self.clear()
        talk = self.talk
        if talk is None and (text or no_password()):
            self.dots = len(text)
            self.begin(sc, self.secret(text))
        elif talk is not None and talk.question is not None:
            talk.question = None
            talk.given()
            talk.answers.put(self.secret(text))
            self.set_busy(True)                      # the question stays, greyed, until PAM answers
            self.pam_time()

    @staticmethod
    def secret(text: str) -> bytearray:
        """Return the text as a NUL-terminated bytearray, which PAM's thread can wipe."""
        b = bytearray(text, "utf-8")
        b.append(0)
        return b

    def begin(self, sc: Screen, secret: bytearray) -> None:
        self.talk, self.typed_on = Talk(self, secret), sc
        self.pam_time()
        self.set_busy(True)
        for s in self.screens:
            s.checking(self.dots)
        self.say("")
        try:
            threading.Thread(target=self.check, args=(self.talk,), daemon=True).start()
        except RuntimeError as e:                    # no thread to be had
            log("PAM not asked:", e)
            self.talk.end()
            self.result(self.talk, False, [])

    def check(self, talk: Talk) -> None:
        """Run the check on PAM's thread. The screen gets a result whatever happens."""
        ok, said = False, []
        try:
            ok, rc, why, said = self.pam.check(self.login, talk.secret, talk)
            log("PAM:", "success" if ok else f"{rc} ({why})")
        except BaseException as e:  # noqa: BLE001
            log("PAM failed:", type(e).__name__, e)
        finally:
            talk.end()
            GLib.idle_add(self.result, talk, ok, said)

    def result(self, talk: Talk, ok: bool, said: list[str]) -> bool:
        self.awake()
        if talk is not self.talk:                    # given up: it counts no more, right or wrong
            if ok:
                log("a password was right, but too late: asked for again")
            return False
        if seconds() >= talk.until:                  # its timer may come a moment late
            self.void(SLOW)
            return False
        self.set_timer(SLEEP_WAIT_S if ok else 0)
        if ok:
            talk.right = True
            self.open()
            if self.opening is None:
                log("a password was right as the machine goes to sleep: waiting to see")
            return False
        self.talk = None
        self.settle()
        # Show PAM's last lines, such as faillock's "the account is locked". Without any, say
        # what was refused.
        lines = list(dict.fromkeys(said))[-3:]
        self.say("\n".join(lines) if lines else REFUSED if talk.more else WRONG, bad=True)
        if self.typed_on is not None:
            self.typed_on.shake()
        return False

    def pam_says(self, talk: Talk, text: str, error: bool = False) -> bool:
        self.awake()
        if talk is self.talk:
            self.say(text, bad=error)
            self.pam_time()                          # PAM is alive: fprintd's 10 s start again
        return False

    def pam_asks(self, talk: Talk, prompt: str, echo: bool) -> bool:
        self.awake()
        if talk is self.talk:
            talk.question, talk.more = (prompt, echo), True
            self.set_timer(PAM_ASK_S)                # waits for the user, not for PAM
            for s in self.screens:
                s.ask(prompt, echo)
            self.set_busy(False)
        return False

    def escape(self) -> None:
        if self.opening is None and (not self.busy_now() or seconds() - self.talk.asked >= PAM_ESC_S):
            self.void()                              # back to the password


def battery() -> tuple[int | None, str]:
    """Return the battery's per cent, or None without one, and its state in the kernel's words."""
    return hw.battery() or (None, "")


def caps(text: str, family: str) -> str:
    """Return a label in the bar's style (templates/waybar-config.jsonc) as Pango markup."""
    return (f"<span font_desc='{family}, SemiBold 9.5' letter_spacing='800' alpha='78%' text_transform='uppercase'>"
            f"{GLib.markup_escape_text(text)}</span>")


def connect() -> None:
    """Start this program again if it has no connection to Hyprland, up to 5 times.

    While a monitor comes and goes, Hyprland may close the connection of a program that asks about
    it too late. GTK connects only once, at its import.
    """
    n = int(os.environ.get(TRIES, "0"))
    if Gdk.Display.get_default() is None and n < 5:
        log("no connection to Hyprland: once more")
        time.sleep(0.2)
        os.execve(sys.executable, [sys.executable, *sys.argv], {**os.environ, TRIES: str(n + 1)})
    os.environ.pop(TRIES, None)


def main() -> int:
    connect()
    args = sys.argv[1:]
    art = None
    if "--art" in args:
        i = args.index("--art")
        if i + 1 >= len(args):
            log("--art wants a folder")
            return EXIT_NOT_LOCKED
        art = Path(args[i + 1])
        del args[i:i + 2]
    ready = None
    if "--ready" in args:
        i = args.index("--ready")
        ready = int(args[i + 1])
        os.set_inheritable(ready, False)
        del args[i:i + 2]
    preview = "--preview" in args
    GLib.set_prgname("digitalis-lock")
    app = Lock(art, preview, ready, "--plain" in args)
    app.run([])
    # The loop ended without finish().
    if app.status is None:
        return EXIT_BROKEN if app.asked else EXIT_NOT_LOCKED
    if app.status == EXIT_UNLOCKED and app.logind:
        app.logind.set(False, wait=True)
    return app.status


if __name__ == "__main__":
    # Not sys.exit(): with a line left in sys.stderr and a full disk, the status would be 120.
    os._exit(main())
