#!/usr/bin/env python3
"""digitalis-thaw: the window you switch to is told it is no longer suspended.

Why. A Wayland compositor tells a window on a hidden workspace that it is "suspended", and takes
that back when the workspace is shown. Hyprland up to 0.54 sends a window's whole state again for
every single change, and on a workspace switch it changes two things for the window it focuses:
first "focused" (state: focused, suspended), then "not suspended" (state: focused). Both arrive in
one burst, and GTK 4 adds the states of a burst together, so that window keeps believing it is
suspended until something else makes Hyprland send its state again (a focus change, the console
opening, a window closing). Most programs never look. Ghostty 1.4 does: it stops drawing while
suspended, so the terminal you came back to stayed frozen for as long as nothing else happened.
Hyprland 0.55.0 sends one state per burst (hyprwm/Hyprland#14227); from there this has nothing to
do and exits at once.

How. Hyprland sends every window of a workspace its state again when any window on that workspace
closes. So after each switch that focuses a GTK 4 window, a window of ours opens and closes on
that workspace: 1 x 1 pixel, fully transparent, unmanaged (a tooltip to X11, so it is never tiled
or focused), there for about 10 ms. The focused window then gets a single state, "focused", and
draws again; nothing on screen changes and no focus moves. Its class is digitalis-thaw, which the
bar's tabs, the keyboard watcher (widgets/common/modal.py) and the drag zones leave out.
It is an X11 window because only those can be unmanaged: a Wayland window would need rules to keep
it out of the layout and away from the keyboard. Without XWayland there is nothing this can do,
and it says so in its log.

No GTK, no polling: it sleeps on Hyprland's event socket. Started by `digitalis session`
(`digitalis thaw [restart|stop]`); log: $XDG_RUNTIME_DIR/digitalis/thaw.log. SIGTERM quits.
DIGITALIS_THAW_TRACE=1 logs every pulse and how long it took.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import select
import signal
import socket
import sys
import time
from ctypes import POINTER, Structure, byref, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402

RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))     # Hyprland's sockets
RUN = _env.runtime_dir()
PIDFILE = RUN / "thaw.pid"
TITLE = b"digitalis-thaw"           # the window's title and its class
# Hyprland from here on sends one state per burst: 0.55.0, hyprwm/Hyprland#14227
FIXED_IN = (0, 55)
# after these a window can have been shown and focused in one go (a focus moving to another monitor
# shows nothing that was hidden: no focusedmonv2)
TRIGGERS = (b"workspacev2>>", b"activespecialv2>>", b"moveworkspacev2>>", b"movewindowv2>>")
MAP_WAIT = 0.25                     # s for Hyprland to say our window is up (it takes 5 to 10 ms)
TRACE = bool(os.environ.get("DIGITALIS_THAW_TRACE"))


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", file=sys.stderr, flush=True)


class HyprlandGone(Exception):
    pass


# ── Hyprland ────────────────────────────────────────────────────────────────
def hypr_dir() -> Path:
    return RUNTIME / "hypr" / os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")


def tell(what: str) -> bytes | None:
    """One request on Hyprland's command socket; None if it can't be had."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1.0)
            s.connect(str(hypr_dir() / ".socket.sock"))
            s.sendall(what.encode())
            buf = b""
            while chunk := s.recv(65536):
                buf += chunk
        return buf
    except OSError:
        return None


def ask(what: str):
    """The same, for an answer in JSON."""
    try:
        return json.loads(tell("j/" + what) or b"")
    except ValueError:
        return None


def hyprland_version() -> tuple[int, ...]:
    v = (ask("version") or {}).get("version") or ""
    try:
        return tuple(int(x) for x in v.split("-")[0].split(".")[:3])
    except ValueError:
        return ()


class Events:
    """Hyprland's event socket, a line at a time."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX)
        end = time.monotonic() + 10                  # at login the socket can be a moment away
        while True:
            try:
                self.sock.connect(str(hypr_dir() / ".socket2.sock"))
                break
            except OSError:
                if time.monotonic() >= end:
                    raise HyprlandGone("no event socket") from None
                time.sleep(0.2)
        self.buf = b""
        self.ready: list[bytes] = []

    def lines(self, timeout: float | None) -> list[bytes]:
        """The lines that have arrived, waiting up to `timeout` (None: for as long as it takes)
        for the first. [] when the time is up."""
        if not self.ready:
            if not select.select([self.sock], [], [], timeout)[0]:
                return []
            chunk = self.sock.recv(65536)
            if not chunk:
                raise HyprlandGone("event socket closed")
            *self.ready, self.buf = (self.buf + chunk).split(b"\n")
        out, self.ready = self.ready, []
        return out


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
    """A 1 x 1, 32-bit, fully transparent, override-redirect X11 window of type tooltip. Xlib's own
    answer to any error is to end the process: errors are ignored here instead, and a lost
    connection (XWayland restarted) only marks the window gone, to be made again at the next use."""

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
        self.dpy, self.win = None, 0                 # the connection is unusable from here on: never touched again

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
        mask = (1 << 1) | (1 << 3) | (1 << 9) | (1 << 13)                   # back pixel, border pixel, override redirect, colormap
        win = X.XCreateWindow(dpy, root, 0, 0, 1, 1, 0, 32, 1, vi.visual, mask, byref(a))
        X.XStoreName(dpy, win, TITLE)
        X.XSetClassHint(dpy, win, byref(_ClassHint(TITLE, TITLE)))   # so the bar and the rest can tell it
        kind = c_ulong(X.XInternAtom(dpy, b"_NET_WM_WINDOW_TYPE_TOOLTIP", 0))   # never given the keyboard
        X.XChangeProperty(dpy, win, X.XInternAtom(dpy, b"_NET_WM_WINDOW_TYPE", 0), 4, 32, 0, byref(kind), 1)
        X.XSync(dpy, 0)
        self.dpy, self.win = dpy, win
        return bool(self.dpy)                        # a connection lost during the sync has already cleared it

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


# ── which windows need it ───────────────────────────────────────────────────
_gtk4: dict[int, tuple[int, bool]] = {}


def uses_gtk4(pid: int) -> bool:
    """Has that process GTK 4 loaded? Remembered per process (a PID with the same start)."""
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


_ours = b""                        # "movewindowv2>>ADDRESS," of our own window: its moves are not switches


def switched(ln: bytes) -> bool:
    return ln.startswith(TRIGGERS) and not (_ours and ln.startswith(_ours))


def thaw(ev: Events, pulse: Pulse) -> bool:
    """If the focused window is a GTK 4 one, open and close our window on its workspace. True if a
    switch happened meanwhile (the caller then looks again)."""
    global _ours
    t0 = time.monotonic()
    act = ask("activewindow") or {}
    ws = act.get("workspace") or {}
    if not act.get("pid") or act.get("xwayland") or not ws.get("name") or not uses_gtk4(act["pid"]):
        return False
    # A special workspace in front that the focused window isn't on is one that has just come up
    # empty (the first Super+` : its terminal is still starting, the window underneath keeps the
    # focus). Our window opens on it, as its only window, and when it leaves, Hyprland closes the
    # workspace as empty: the drop-down flashed and was gone, and its terminal opened out of sight.
    # Nothing was hidden and shown again there, so there is nothing to wake.
    front = next((m.get("specialWorkspace") or {} for m in ask("monitors") or [] if m.get("focused")), {}).get("name")
    if front and front != ws["name"]:
        return False
    want = ws["name"].encode()
    if not pulse.show():
        return False
    again, addr, landed, end = False, b"", None, time.monotonic() + MAP_WAIT
    try:
        while landed is None and (left := end - time.monotonic()) > 0:
            for ln in ev.lines(left):
                if ln.startswith(b"openwindow>>") and ln.endswith(b"," + TITLE):
                    addr, landed = ln[12:].split(b",")[:2]
                    _ours = b"movewindowv2>>" + addr + b","
                elif switched(ln):
                    again = True
        if landed is not None and landed != want and not again:
            # Hyprland puts an unmanaged X11 window on the ordinary workspace of the monitor it is
            # on, whatever is in front: a special workspace (the drop-down terminal), or another
            # monitor's, it has to be sent to
            to = ws["name"] if ws["name"].startswith("special") else str(ws["id"]) if ws.get("id", 0) > 0 else "name:" + ws["name"]
            reply = tell(f"dispatch movetoworkspacesilent {to},address:0x{addr.decode()}")
            landed = want if reply == b"ok" else landed
    finally:
        pulse.hide()
    if landed is None:
        log("our window never appeared: nothing was woken")
    elif landed != want and not again:
        log(f"our window is on workspace {landed.decode(errors='replace')} and could not be sent to "
            f"{ws['name']}, where the focused window is: not woken")
    elif TRACE:
        log(f"woke {act.get('class')} on {ws['name']} in {(time.monotonic() - t0) * 1000:.1f} ms")
    return again


def main() -> None:
    version = hyprland_version()
    if version and version[:2] >= FIXED_IN:
        log(f"Hyprland {'.'.join(map(str, version))} sends one state per burst: nothing to do")
        return
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    PIDFILE.write_text(str(os.getpid()))
    try:
        ev = Events()
        pulse = Pulse()
        pulse.open()                                 # now, so the first switch doesn't wait for XWayland to start
        log(f"watching Hyprland {'.'.join(map(str, version)) or '?'}")
        while True:
            if any(switched(ln) for ln in ev.lines(None)):
                tries = 0
                while thaw(ev, pulse) and (tries := tries + 1) < 5:
                    pass
    except HyprlandGone as e:
        log(f"Hyprland is gone ({e}): leaving")
    finally:
        try:
            if PIDFILE.read_text().strip() == str(os.getpid()):
                PIDFILE.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
