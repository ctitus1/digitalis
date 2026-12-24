#!/usr/bin/env python3
"""digitalis-thaw: wake the GTK 4 window that a workspace switch leaves suspended.

Hyprland before 0.55 tells such a window "suspended" and "not suspended" in one burst. GTK 4 adds
the two together, and Ghostty 1.4 then stays frozen. After each switch to a GTK 4 window, a
transparent 1 x 1 X11 window opens and closes on its workspace, which makes Hyprland send the state
again. Nothing visible changes and focus stays. Without XWayland this can't work; the log says so.

`digitalis session` starts it, `digitalis thaw [restart|stop]` controls it, SIGTERM ends it. It
exits at once on Hyprland 0.55 and newer. It must not load GTK or poll: it sleeps on the event
socket. Log: $XDG_RUNTIME_DIR/digitalis/thaw.log. DIGITALIS_THAW_TRACE=1 logs every pulse and how
long it took.

Why: docs/decisions/0006-waking-suspended-windows.md
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import signal
import socket
import struct
import sys
import time
from ctypes import POINTER, Structure, byref, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402
from common import hypr, runfiles  # noqa: E402

RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))     # the Wayland socket
RUN = _env.runtime_dir()
TITLE = b"digitalis-thaw"           # title and class: the bar, zones and others skip it
# WORKAROUND(hyprland<0.55, hyprwm/Hyprland#14227): older versions send several states in a burst.
# THAW_FIXED in lib/digitalis/watch.py has to be the same.
FIXED_IN = (0, 55)
# The events after which a window can have been shown and focused in one step. No focusedmonv2:
# moving to another screen shows nothing that was hidden.
TRIGGERS = (b"workspacev2>>", b"activespecialv2>>", b"moveworkspacev2>>", b"movewindowv2>>")
MAP_WAIT = 0.25                     # s for the window to appear, over all maps
MAP_TRY = 0.05                      # s for one map, which takes up to 27 ms: then map again
# The pointer asks for a switch with the left button's press (config/hypr/binds.conf) or a scroll
# over the tabs (widgets/bar/ws.sh, which takes 10 to 40 ms to dispatch it).
BY_POINTER = (b"custom>>digitalis:press", b"custom>>digitalis:scroll")
# s from such an event to the switch it belongs to
POINTER_FRESH = 0.5
# The scratchpad or the drop-down terminal was put away: no special workspace is visible now.
PUT_AWAY = b"activespecialv2>>,,"
TRACE = bool(os.environ.get("DIGITALIS_THAW_TRACE"))


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", file=sys.stderr, flush=True)


class HyprlandGone(Exception):
    pass


# ── Hyprland ────────────────────────────────────────────────────────────────
def tell(what: str) -> str | None:
    """Send one request to Hyprland and return the answer, or None if there is none."""
    try:
        return hypr.request(what)
    except OSError:
        return None


ask = hypr.get                      # the same for JSON


def hyprland_version() -> tuple[int, ...]:
    v = (ask("version") or {}).get("version") or ""
    try:
        return tuple(int(x) for x in v.split("-")[0].split(".")[:3])
    except ValueError:
        return ()


class Events:
    """Hyprland's event socket, read line by line. Reconnects if the connection drops.

    Raises HyprlandGone once that Hyprland has ended.
    """

    def __init__(self) -> None:
        self.conn = self._connect()

    @staticmethod
    def _connect() -> hypr.Events:
        end = time.monotonic() + 10                  # at login the socket can come a moment later
        while True:
            try:
                return hypr.Events()
            except OSError:
                if time.monotonic() >= end and hypr.gone():   # gone(): it could also be out of descriptors
                    raise HyprlandGone("no event socket") from None
                time.sleep(0.2)

    def lines(self, timeout: float | None) -> list[bytes]:
        """Return the next lines, waiting up to `timeout` s (None: without limit).

        [] if the time is up or only part of a line has come.
        """
        try:
            return self.conn.lines(timeout)
        except OSError as e:
            self.conn.close()
            if hypr.gone():
                raise HyprlandGone(f"event socket closed: {e}") from None
            # Hyprland still runs: it cuts off a reader that falls behind. A switch may have been
            # missed, so report one. That does nothing to a window that needs no waking.
            log("the event socket was cut off: connected again")
            self.conn = self._connect()
            return [TRIGGERS[0]]


# ── the window that opens and closes ────────────────────────────────────────
class _Attrs(Structure):
    _fields_ = [("background_pixmap", c_ulong), ("background_pixel", c_ulong), ("border_pixmap", c_ulong),
                ("border_pixel", c_ulong), ("bit_gravity", c_int), ("win_gravity", c_int), ("backing_store", c_int),
                ("backing_planes", c_ulong), ("backing_pixel", c_ulong), ("save_under", c_int), ("event_mask", c_long),
                ("do_not_propagate_mask", c_long), ("override_redirect", c_int), ("colormap", c_ulong), ("cursor", c_ulong)]


class _ClassHint(Structure):
    _fields_ = [("res_name", c_char_p), ("res_class", c_char_p)]


class _VisualInfo(Structure):
    _fields_ = [("visual", c_void_p), ("visualid", c_ulong), ("screen", c_int), ("depth", c_int), ("c_class", c_int),
                ("red_mask", c_ulong), ("green_mask", c_ulong), ("blue_mask", c_ulong), ("colormap_size", c_int),
                ("bits_per_rgb", c_int)]


_ERROR_HANDLER = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)
_IO_EXIT_HANDLER = ctypes.CFUNCTYPE(None, c_void_p, c_void_p)


class Pulse:
    """The 1 x 1 X11 window: transparent, 32-bit, override-redirect, of type tooltip.

    Xlib ends the process on an error. Here errors are ignored, and a lost connection (XWayland
    restarted) only clears the window. The next use makes it again.
    """

    def __init__(self) -> None:
        self.X = None
        self.dpy = None
        self.win = 0
        self.said = 0.0
        name = ctypes.util.find_library("X11")
        if not name:
            return
        X = self.X = ctypes.CDLL(name)
        X.XOpenDisplay.restype = c_void_p
        X.XOpenDisplay.argtypes = [c_char_p]
        X.XDefaultScreen.argtypes = [c_void_p]
        X.XRootWindow.restype = c_ulong
        X.XRootWindow.argtypes = [c_void_p, c_int]
        X.XMatchVisualInfo.argtypes = [c_void_p, c_int, c_int, c_int, POINTER(_VisualInfo)]
        X.XCreateColormap.restype = c_ulong
        X.XCreateColormap.argtypes = [c_void_p, c_ulong, c_void_p, c_int]
        X.XCreateWindow.restype = c_ulong
        X.XCreateWindow.argtypes = [c_void_p, c_ulong, c_int, c_int, c_uint, c_uint, c_uint, c_int, c_uint,
                                    c_void_p, c_ulong, POINTER(_Attrs)]
        X.XMapWindow.argtypes = X.XUnmapWindow.argtypes = [c_void_p, c_ulong]
        X.XStoreName.argtypes = [c_void_p, c_ulong, c_char_p]
        X.XSetClassHint.argtypes = [c_void_p, c_ulong, POINTER(_ClassHint)]
        X.XInternAtom.restype = c_ulong
        X.XInternAtom.argtypes = [c_void_p, c_char_p, c_int]
        X.XChangeProperty.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong, c_int, c_int, POINTER(c_ulong), c_int]
        X.XFlush.argtypes = [c_void_p]
        X.XSync.argtypes = [c_void_p, c_int]
        X.XSetErrorHandler.argtypes = [_ERROR_HANDLER]
        X.XSetErrorHandler.restype = c_void_p
        self._on_error = _ERROR_HANDLER(lambda _d, _e: 0)
        X.XSetErrorHandler(self._on_error)
        self._on_lost = _IO_EXIT_HANDLER(self._lost)

    def _lost(self, _dpy, _data) -> None:
        # The connection can't be used or closed from here on.
        self.dpy, self.win = None, 0

    def _complain(self, msg: str) -> None:
        if time.monotonic() - self.said > 600 or not self.said:
            self.said = time.monotonic()
            log(msg)

    def open(self) -> bool:
        if self.dpy:
            return True
        X = self.X
        if not X:
            self._complain("libX11 isn't there: a terminal left suspended can't be woken")
            return False
        dpy = X.XOpenDisplay(None)
        if not dpy:
            self._complain("no X display (XWayland off?): a terminal left suspended can't be woken")
            return False
        if hasattr(X, "XSetIOErrorExitHandler"):
            X.XSetIOErrorExitHandler.argtypes = [c_void_p, _IO_EXIT_HANDLER, c_void_p]
            X.XSetIOErrorExitHandler(dpy, self._on_lost, None)
        screen = X.XDefaultScreen(dpy)
        root = X.XRootWindow(dpy, screen)
        vi = _VisualInfo()
        if not X.XMatchVisualInfo(dpy, screen, 32, 4, byref(vi)):          # 4: TrueColor
            self._complain("the X server has no 32-bit visual: a terminal left suspended can't be woken")
            return False
        a = _Attrs()
        a.background_pixel = a.border_pixel = 0
        a.override_redirect = 1
        a.colormap = X.XCreateColormap(dpy, root, vi.visual, 0)
        # CWBackPixel, CWBorderPixel, CWOverrideRedirect, CWColormap
        mask = (1 << 1) | (1 << 3) | (1 << 9) | (1 << 13)
        win = X.XCreateWindow(dpy, root, 0, 0, 1, 1, 0, 32, 1, vi.visual, mask, byref(a))
        X.XStoreName(dpy, win, TITLE)
        X.XSetClassHint(dpy, win, byref(_ClassHint(TITLE, TITLE)))   # how other widgets recognise it
        kind = c_ulong(X.XInternAtom(dpy, b"_NET_WM_WINDOW_TYPE_TOOLTIP", 0))   # a tooltip never gets focus
        X.XChangeProperty(dpy, win, X.XInternAtom(dpy, b"_NET_WM_WINDOW_TYPE", 0), 4, 32, 0, byref(kind), 1)
        X.XSync(dpy, 0)
        self.dpy, self.win = dpy, win
        return bool(self.dpy)                        # _lost() clears it if the sync broke the connection

    def show(self) -> bool:
        if not self.open():
            return False
        self.X.XMapWindow(self.dpy, self.win)
        if self.dpy:
            self.X.XFlush(self.dpy)
        return bool(self.dpy)

    def hide(self) -> None:
        if self.dpy:
            self.X.XUnmapWindow(self.dpy, self.win)
        if self.dpy:
            self.X.XFlush(self.dpy)


# ── the pointer, given back ─────────────────────────────────────────────────
def _msg(obj: int, op: int, payload: bytes = b"") -> bytes:
    return struct.pack("<II", obj, (8 + len(payload)) << 16 | op) + payload


def _fixed(v: float) -> int:
    return int(round(v * 256)) & 0xFFFFFFFF


class Hand:
    """A virtual pointer (zwlr_virtual_pointer_v1), spoken as plain Wayland over the socket.

    Made at the first use and kept: Hyprland takes a new pointer device for a move of the mouse,
    which shows a pointer that was hidden for resting. A lost connection is made again at the next
    use. Connecting blocks for up to 1 s on each read.
    """

    MANAGER = b"zwlr_virtual_pointer_manager_v1"

    def __init__(self) -> None:
        self.sock: socket.socket | None = None
        self.said = 0.0
        self.moves = 0                               # nudges so far

    def _complain(self, msg: str) -> None:
        if time.monotonic() - self.said > 600 or not self.said:
            self.said = time.monotonic()
            log(msg)

    def _open(self) -> bool:
        if self.sock:
            return True
        name = os.environ.get("WAYLAND_DISPLAY", "")
        if not name:
            self._complain("no WAYLAND_DISPLAY: the bar can't be given the pointer back")
            return False
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        try:
            s.settimeout(1.0)
            s.connect(name if name.startswith("/") else str(RUNTIME / name))
            s.sendall(_msg(1, 1, struct.pack("<I", 2)) + _msg(1, 0, struct.pack("<I", 3)))   # get_registry, sync
            buf, found, done = b"", None, False
            while not done:
                chunk = s.recv(65536)
                if not chunk:
                    raise OSError("the compositor closed the connection")
                buf += chunk
                while len(buf) >= 8:
                    obj, so = struct.unpack_from("<II", buf)
                    if len(buf) < so >> 16:
                        break
                    body, buf = buf[8:so >> 16], buf[so >> 16:]
                    if obj == 2 and so & 0xFFFF == 0:                       # wl_registry.global
                        gname, n = struct.unpack_from("<II", body)
                        if body[8:8 + n - 1] == self.MANAGER:
                            found = gname
                    elif obj == 3:                                          # the sync's done
                        done = True
                    elif obj == 1 and so & 0xFFFF == 0:                     # wl_display.error
                        raise OSError("protocol error")
            if found is None:
                s.close()
                self._complain("Hyprland has no virtual pointers: the bar can't be given the pointer back")
                return False
            iface = self.MANAGER + b"\0"
            s.sendall(_msg(2, 0, struct.pack("<II", found, len(iface)) + iface + b"\0" * (-len(iface) % 4)
                           + struct.pack("<II", 1, 4))                      # bind it as 4
                      + _msg(4, 0, struct.pack("<II", 0, 5)))               # create_virtual_pointer(any seat) as 5
            s.setblocking(False)
        except OSError as e:
            s.close()
            self._complain(f"no virtual pointer ({e}): the bar can't be given the pointer back")
            return False
        self.sock = s
        return True

    def nudge(self, dy: int) -> bool:
        """Move the pointer dy px down and back in one message, and return whether that worked.

        Each move has its frame. `hyprctl dispatch movecursor` sends none, and GTK 3 then holds the
        motion back and drops the scroll that follows.
        """
        if not self._open():
            return False
        try:
            while True:
                try:
                    if not self.sock.recv(65536):
                        raise OSError("closed")
                except BlockingIOError:
                    break
            t = int(time.monotonic() * 1000) & 0xFFFFFFFF
            self.sock.sendall(_msg(5, 0, struct.pack("<III", t, 0, _fixed(dy))) + _msg(5, 4)
                              + _msg(5, 0, struct.pack("<III", t, 0, _fixed(-dy))) + _msg(5, 4))
            self.moves += 1
            return True
        except OSError:
            self.sock.close()
            self.sock = None
            return False


_by_pointer = 0.0                  # time.monotonic() of the last BY_POINTER event


def note(ln: bytes) -> None:
    global _by_pointer
    if ln in BY_POINTER:
        _by_pointer = time.monotonic()


def on_layer(mons: list) -> int | None:
    """Return the direction for a nudge, 1 or -1 px, if the pointer rests on a layer like the bar.

    None if it is over the focused window or no such layer. A layer that fills its screen doesn't
    count: that is the overlay that takes input only at the edges. The direction is towards the
    middle of the screen.
    """
    c, layers, act = ask("cursorpos") or {}, ask("layers") or {}, ask("activewindow") or {}
    if "x" not in c:
        return None
    x, y = c["x"], c["y"]
    (ax, ay), (aw, ah) = act.get("at") or (0, 0), act.get("size") or (0, 0)
    if ax <= x < ax + aw and ay <= y < ay + ah:
        return None
    for m in mons:
        sc = m.get("scale") or 1.0
        w, h = m["width"] / sc, m["height"] / sc
        if m.get("transform", 0) % 2:
            w, h = h, w
        if not (m["x"] <= x < m["x"] + w and m["y"] <= y < m["y"] + h):
            continue
        for level in ((layers.get(m["name"]) or {}).get("levels") or {}).values():
            for ls in level:
                if (ls["x"] <= x < ls["x"] + ls["w"] and ls["y"] <= y < ls["y"] + ls["h"]
                        and (ls["w"] < w or ls["h"] < h)):
                    return 1 if y - m["y"] < h / 2 else -1
    return None


def give_back(hand: Hand, mons: list) -> None:
    """Give the pointer back to the layer it rests on, if any.

    Only after a click or a scroll: a move shows the pointer that a key press hid, and a hidden
    pointer is moved before its next use anyway.
    """
    # WORKAROUND(hyprland 0.53, docs/decisions/0006-waking-suspended-windows.md): the map of any
    # window hands the pointer to the focused one, wherever it is. A put-away moves the pointer onto
    # the bar without a frame. After either, the bar would lose the next click or scroll.
    dy = on_layer(mons)
    if dy and hand.nudge(dy) and TRACE:
        log("gave the pointer back")


# ── which windows need it ───────────────────────────────────────────────────
_gtk4: dict[int, tuple[int, bool]] = {}


def uses_gtk4(pid: int) -> bool:
    """Return whether a process has GTK 4 loaded. Remembered for each PID and its start time."""
    try:
        born = os.stat(f"/proc/{pid}").st_ctime_ns
    except OSError:
        return False
    hit = _gtk4.get(pid)
    if hit and hit[0] == born:
        return hit[1]
    try:
        with open(f"/proc/{pid}/maps", "rb") as f:
            yes = b"libgtk-4.so" in f.read()
    except OSError:
        yes = False
    if len(_gtk4) > 256:
        _gtk4.clear()
    _gtk4[pid] = (born, yes)
    return yes


# "movewindowv2>>ADDRESS," of the window that thaw() opened. Its moves aren't switches.
_ours = b""


def switched(ln: bytes) -> bool:
    return ln.startswith(TRIGGERS) and not (_ours and ln.startswith(_ours))


def asked() -> bool:
    """Return whether the pointer asked for the switch just seen, and forget it."""
    global _by_pointer
    fresh, _by_pointer = time.monotonic() - _by_pointer < POINTER_FRESH, 0.0
    return fresh


def thaw(ev: Events, pulse: Pulse, hand: Hand, by_pointer: bool) -> bool:
    """Wake the focused window if it is a GTK 4 one, and give the pointer back if by_pointer.

    Blocks for up to MAP_WAIT, and for each request to Hyprland. Returns True if another switch
    came meanwhile. The caller then has to call it again.
    """
    global _ours
    t0 = time.monotonic()
    act = ask("activewindow") or {}
    ws = act.get("workspace") or {}
    if not act.get("pid") or act.get("xwayland") or not ws.get("name") or not uses_gtk4(act["pid"]):
        return False
    # The special workspace in front has just opened empty: its terminal is still starting. The
    # window would be the only one on it, and Hyprland would close the workspace when it leaves.
    # Nothing there was hidden before, so nothing needs waking.
    mons = ask("monitors") or []
    front = next((m.get("specialWorkspace") or {} for m in mons if m.get("focused")), {}).get("name")
    if front and front != ws["name"]:
        return False
    # The focused window is on a hidden workspace: Hyprland can leave focus there when a scratchpad
    # is put away (the void submap in widgets/common/modal.py). There is nothing to wake, the window
    # can't be sent there, and its map would hand the pointer to the hidden window.
    mon = next((m for m in mons if m.get("id") == act.get("monitor")), None)
    if mon is not None and ws["name"] not in ((mon.get("activeWorkspace") or {}).get("name"),
                                              (mon.get("specialWorkspace") or {}).get("name")):
        return False
    want = ws["name"].encode()
    if not pulse.show():
        return False
    shown = time.monotonic()
    again, addr, landed, maps, afresh, end = False, b"", None, 1, shown + MAP_TRY, shown + MAP_WAIT
    try:
        while landed is None and (now := time.monotonic()) < end:
            if now >= afresh:
                # WORKAROUND(hyprland 0.53, docs/decisions/0006-waking-suspended-windows.md): about
                # 1 map in 130 never shows, however long one waits. A new map does.
                pulse.hide()
                if not pulse.show():
                    break
                maps, afresh = maps + 1, now + MAP_TRY
            for ln in ev.lines(min(end, afresh) - now):
                note(ln)
                if ln.startswith(b"openwindow>>") and ln.endswith(b"," + TITLE):
                    addr, landed = ln[12:].split(b",")[:2]
                    _ours = b"movewindowv2>>" + addr + b","
                elif switched(ln):
                    again = True
        if landed is not None and landed != want and not again:
            # Hyprland opens an unmanaged X11 window on the ordinary workspace of the screen it is
            # on. Send it to a special workspace or to another screen's.
            to = ws["name"] if ws["name"].startswith("special") else str(ws["id"]) if ws.get("id", 0) > 0 else "name:" + ws["name"]
            reply = tell(f"dispatch movetoworkspacesilent {to},address:0x{addr.decode()}")
            landed = want if reply == "ok" else landed
    finally:
        pulse.hide()
    if by_pointer:
        give_back(hand, mons)
    if landed is None:
        log("our window never appeared: nothing was woken")
    elif landed != want and not again:
        log(f"our window is on workspace {landed.decode(errors='replace')} and could not be sent to "
            f"{ws['name']}, where the focused window is: not woken")
    elif TRACE:
        log(f"woke {act.get('class')} on {ws['name']} in {(time.monotonic() - t0) * 1000:.1f} ms"
            + (f" (mapped {maps} times)" if maps > 1 else ""))
    return again


def main() -> None:
    version = hyprland_version()
    if version and version[:2] >= FIXED_IN:
        log(f"Hyprland {'.'.join(map(str, version))} sends one state per burst: nothing to do")
        return
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    runfiles.write_pid("thaw")
    try:
        ev = Events()
        pulse = Pulse()
        hand = Hand()
        pulse.open()                                 # now: XWayland may have to start first
        log(f"watching Hyprland {'.'.join(map(str, version)) or '?'}")
        while True:
            lines = ev.lines(None)
            for ln in lines:
                note(ln)
            if any(switched(ln) for ln in lines):
                moves = hand.moves
                first = by_pointer = asked()
                # Repeat while switches keep coming: the window of the last one has to be woken.
                while thaw(ev, pulse, hand, by_pointer):
                    by_pointer = asked()
                # A put-away by click also takes the pointer off the bar, pulse or not. Give it
                # back, unless thaw() has just done so.
                if first and hand.moves == moves and any(ln.startswith(PUT_AWAY) for ln in lines):
                    give_back(hand, ask("monitors") or [])
    except HyprlandGone as e:
        log(f"Hyprland is gone ({e}): leaving")
    finally:
        runfiles.drop_pid("thaw")


if __name__ == "__main__":
    main()
