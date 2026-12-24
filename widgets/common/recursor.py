#!/usr/bin/env python3
"""Has Hyprland draw the pointer again after a mode switch, in the new cursor theme.

`hyprctl setcursor` loads a theme but doesn't redraw the pointer. kick() puts a transparent surface
of 3 x 3 px under the pointer. When the pointer enters it, this asks for a crosshair and then the
arrow, and removes the surface, all in one message. Hyprland draws no frame in between. The app
underneath then sets its own cursor again.

docs/decisions/0024-redrawing-the-pointer.md has the reasons and what else was tried.
This is a small Wayland client in plain Python, with no bindings to install. As a script it exits
with 0 if the cursor was asked for.
"""
from __future__ import annotations

import array
import os
import select
import socket
import struct
import sys
import time
from pathlib import Path

try:
    from common import hypr
except ImportError:                     # run as a script: widgets/ is the package root
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common import hypr

SHAPE_DEFAULT, SHAPE_CROSSHAIR = 1, 8          # wp_cursor_shape_device_v1.shape
OVERLAY = 3                                     # zwlr_layer_shell_v1.layer
TOP, LEFT = 1, 4                                # zwlr_layer_surface_v1.anchor
SIZE = 3
# WORKAROUND(hyprland<0.57, hyprwm/Hyprland#16036): `setcursor` doesn't redraw the pointer. From
# this version on it does, and all of kick() does nothing.
FIXED_IN = (0, 57)
WARPS = 3                                       # warps at most, one for each frame
# Seconds that a kick waits at most for a Digitalis layer to release the keyboard (_unsafe).
HOLD_MAX = 10.0


def _string(s: str) -> bytes:
    b = s.encode() + b"\0"
    return struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4)


_version: tuple | None = None


def needed() -> bool:
    """Return whether this Hyprland is older than FIXED_IN, or its version can't be read."""
    global _version
    if _version is None:
        try:
            v = str(hypr.answers("version")[0].get("version") or "")
            _version = tuple(int(x) for x in v.split("-")[0].split(".")[:2])
        except (OSError, ValueError, KeyError, AttributeError, IndexError):
            return True                         # not known yet
    return _version < FIXED_IN


def _held() -> bool:
    """Return whether a live process has a record in RUN/modal.d.

    Then a Digitalis layer holds the keyboard. Each file is named <pid>.<start> (common/modal.py).
    """
    run = os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "digitalis", "modal.d")
    try:
        names = os.listdir(run)
    except OSError:
        return False
    return any(n[:1].isdigit() and os.path.exists(f"/proc/{n.split('.')[0]}") for n in names)


def _unsafe() -> bool:
    """Return whether the surface could bring a hidden window back now.

    It could if a Digitalis layer holds the keyboard and the focused window is hidden, for example
    in a drop-down terminal that was put away. When the layer releases the keyboard, Hyprland looks
    under the pointer. A surface there that takes no keyboard makes it focus its previous window,
    and that shows the window's workspace. If the focused window is visible, this does no harm.
    """
    if not _held():
        return False
    act, mons = hypr.answers("activewindow", "monitors")
    if not isinstance(act, dict) or not act.get("address") or act.get("pinned"):
        return False
    ws = (act.get("workspace") or {}).get("id")
    shown = {(m.get(k) or {}).get("id") for m in mons for k in ("activeWorkspace", "specialWorkspace")}
    return ws not in shown


def _spot() -> tuple[int, int, int, int] | None:
    """Return where the pointer is: (x, y) on the focused screen, and (x, y) in the layout.

    All are logical pixels. A layer without an output opens on the focused screen, so the answer is
    None if the pointer is on another one. It is also None under a fullscreen window: a game or a
    video's controls would notice the warp.
    """
    c, mons, act = hypr.answers("cursorpos", "monitors", "activewindow")
    if isinstance(act, dict) and int(act.get("fullscreen") or 0) >= 2:
        return None
    for m in mons:
        if not m.get("focused"):
            continue
        sc = m.get("scale") or 1.0
        w, h = m["width"] / sc, m["height"] / sc
        if m.get("transform", 0) % 2:
            w, h = h, w
        x, y = c["x"] - m["x"], c["y"] - m["y"]
        if 0 <= x < w and 0 <= y < h:
            return int(x), int(y), int(c["x"]), int(c["y"])
    return None


class Client:
    """One connection to the compositor. lib/digitalis/brightness.py uses it too."""

    def __init__(self) -> None:
        path = os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ.get("WAYLAND_DISPLAY", "wayland-0"))
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        self.sock.settimeout(1)
        self.sock.connect(path)
        self.next = 2
        self.buf = b""
        self.handlers: dict[int, object] = {}
        self.globals: dict[str, tuple[int, int]] = {}
        self.registry = self.new(self._global)
        self.send(1, 1, struct.pack("<I", self.registry))             # wl_display.get_registry
        self.roundtrip()

    def new(self, handler=None) -> int:
        i, self.next = self.next, self.next + 1
        if handler:
            self.handlers[i] = handler
        return i

    def send(self, obj: int, op: int, payload: bytes = b"", fds: tuple = ()) -> None:
        msg = struct.pack("<II", obj, ((8 + len(payload)) << 16) | op) + payload
        if fds:
            self.sock.sendmsg([msg], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))])
        else:
            self.sock.sendall(msg)

    def dispatch(self, timeout: float) -> bool:
        if not select.select([self.sock], [], [], max(0.0, timeout))[0]:
            return False
        data, anc, _f, _a = self.sock.recvmsg(1 << 16, socket.CMSG_SPACE(16 * 4))
        if not data:
            raise OSError("the compositor closed the connection")
        for level, kind, cdata in anc:                                # such as a keymap, which nothing here needs
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                for fd in array.array("i", cdata[:len(cdata) - len(cdata) % 4]):
                    os.close(fd)
        self.buf += data
        while len(self.buf) >= 8:
            obj, so = struct.unpack_from("<II", self.buf)
            size, op = so >> 16, so & 0xFFFF
            if size < 8 or len(self.buf) < size:
                break
            p, self.buf = self.buf[8:size], self.buf[size:]
            if obj == 1 and op == 0:                                  # wl_display.error(object, code, message)
                raise OSError("Wayland protocol error: " + p[12:].split(b"\0")[0].decode(errors="replace"))
            h = self.handlers.get(obj)
            if h:
                h(op, p)
        return True

    def _global(self, op: int, p: bytes) -> None:
        if op == 0:                                                   # global(name, interface, version)
            name, n = struct.unpack_from("<II", p)
            iface = p[8:8 + n - 1].decode(errors="replace")
            self.globals.setdefault(iface, (name, struct.unpack_from("<I", p, 8 + n + (-n % 4))[0]))

    def close(self) -> None:
        self.sock.close()
        # The handlers and this object refer to each other. Uncleared, each kick left 9 KB until
        # Python's garbage collector ran.
        self.handlers.clear()

    def bind(self, iface: str, version: int, handler=None) -> int:
        name, have = self.globals[iface]
        i = self.new(handler)
        self.send(self.registry, 0, struct.pack("<I", name) + _string(iface) + struct.pack("<II", min(version, have), i))
        return i

    def roundtrip(self) -> None:
        done = []
        cb = self.new(lambda op, p: done.append(1))
        self.send(1, 0, struct.pack("<I", cb))                        # wl_display.sync
        end = time.monotonic() + 1
        while not done and time.monotonic() < end:
            self.dispatch(end - time.monotonic())
        self.handlers.pop(cb, None)


def kick(wait: float = 0.15) -> bool:
    """Ask for the cursor again, and return whether that worked.

    False means that it isn't needed, or that the pointer can't be had: a held button keeps it in
    its app, or a fullscreen window is in front. This blocks for about `wait` seconds, and up to
    HOLD_MAX more while _unsafe(). Call it from a thread. OSError means that a socket failed.
    """
    if not needed():
        return False
    # Wait for the layer to release the keyboard. Its record goes once the mode is set, but Hyprland
    # hears of that with the layer's next frame, so wait a little longer. After HOLD_MAX, leave the
    # cursor until an app asks for another shape.
    until = time.monotonic() + HOLD_MAX
    if _unsafe():
        while _unsafe():
            if time.monotonic() > until:
                return False
            time.sleep(0.05)
        time.sleep(0.1)
    spot = _spot()
    if spot is None:
        return False
    c = Client()
    try:
        need = ("wl_compositor", "wl_shm", "wl_seat", "zwlr_layer_shell_v1", "wp_cursor_shape_manager_v1")
        if any(n not in c.globals for n in need):
            return False
        comp, shm, shell = c.bind("wl_compositor", 4), c.bind("wl_shm", 1), c.bind("zwlr_layer_shell_v1", 1)
        shapes = c.bind("wp_cursor_shape_manager_v1", 1)
        seat = c.bind("wl_seat", 5)
        state: dict = {}
        surface = c.new()
        c.send(comp, 0, struct.pack("<I", surface))                   # wl_compositor.create_surface

        def on_pointer(op: int, p: bytes) -> None:
            if op == 0 and struct.unpack_from("<II", p)[1] == surface:    # enter(serial, surface, x, y)
                state["serial"] = struct.unpack_from("<I", p)[0]
        pointer = c.new(on_pointer)
        c.send(seat, 0, struct.pack("<I", pointer))                   # wl_seat.get_pointer
        device = c.new()
        c.send(shapes, 1, struct.pack("<II", device, pointer))        # get_pointer

        def on_layer(op: int, p: bytes) -> None:
            if op == 0:                                               # configure(serial, w, h)
                state["configure"] = struct.unpack_from("<I", p)[0]
            elif op == 1:                                             # closed
                state["closed"] = True
        layer = c.new(on_layer)
        c.send(shell, 0, struct.pack("<III", layer, surface, 0) + struct.pack("<I", OVERLAY) + _string("digitalis-cursor"))
        x, y, gx, gy = spot
        c.send(layer, 0, struct.pack("<II", SIZE, SIZE))              # set_size
        c.send(layer, 1, struct.pack("<I", TOP | LEFT))               # set_anchor
        c.send(layer, 2, struct.pack("<i", -1))                       # set_exclusive_zone: ignore the bar's
        c.send(layer, 3, struct.pack("<iiii", max(0, y - 1), 0, 0, max(0, x - 1)))   # set_margin
        c.send(surface, 6)                                            # commit: asks for the configure
        end = time.monotonic() + wait
        while "configure" not in state and "closed" not in state and time.monotonic() < end:
            c.dispatch(end - time.monotonic())
        if "configure" not in state:
            return False
        fd = os.memfd_create("digitalis-cursor", os.MFD_CLOEXEC)
        try:
            os.ftruncate(fd, SIZE * SIZE * 4)                         # zeroes: fully transparent ARGB
            pool, buffer = c.new(), c.new()
            c.send(shm, 0, struct.pack("<Ii", pool, SIZE * SIZE * 4), (fd,))      # create_pool
        finally:
            os.close(fd)
        c.send(pool, 0, struct.pack("<IiiiiI", buffer, 0, SIZE, SIZE, SIZE * 4, 0))   # create_buffer, ARGB8888
        c.send(layer, 6, struct.pack("<I", state["configure"]))       # ack_configure
        c.send(surface, 1, struct.pack("<Iii", buffer, 0, 0))         # attach
        drawn = c.new(lambda op, p: state.setdefault("drawn", True))
        c.send(surface, 3, struct.pack("<I", drawn))                  # frame: tells when it was drawn
        c.send(surface, 6)                                            # commit: mapped
        # Hyprland looks for the surface under the pointer when one maps, but passes over this one:
        # a new layer has alpha 0 until its next frame (no_anim). It doesn't look again for a
        # pointer at rest. A warp to the pointer's own place makes it look. Wait for that frame
        # first: before it, the app underneath gets each warp as a motion.
        soon = min(end, time.monotonic() + 0.05)
        while not any(k in state for k in ("drawn", "serial", "closed")) and time.monotonic() < soon:
            c.dispatch(soon - time.monotonic())
        for _ in range(WARPS):
            if "serial" in state or "closed" in state or time.monotonic() >= end:
                break
            now = _spot()
            if now is None:
                break
            if abs(now[2] - gx) > 1 or abs(now[3] - gy) > 1:
                # The pointer has moved, and a warp to its last place would pull it back. Move the
                # surface to where it is now, and warp there.
                x, y, gx, gy = now
                c.send(layer, 3, struct.pack("<iiii", max(0, y - 1), 0, 0, max(0, x - 1)))   # set_margin
                c.send(surface, 6)                                    # commit
            hypr.request(f"dispatch movecursor {gx} {gy}")
            frame = min(end, time.monotonic() + 0.017)
            while "serial" not in state and "closed" not in state and time.monotonic() < frame:
                c.dispatch(frame - time.monotonic())
        asked = "serial" in state
        if asked:
            # One write, so that Hyprland draws no frame in between: another shape first, so that
            # the arrow counts as a change, then the arrow. Then the surface goes.
            s = state["serial"]
            c.sock.sendall(b"".join(struct.pack("<II", obj, ((8 + len(pl)) << 16) | op) + pl for obj, op, pl in (
                (device, 1, struct.pack("<II", s, SHAPE_CROSSHAIR)),
                (device, 1, struct.pack("<II", s, SHAPE_DEFAULT)),
                (layer, 7, b""),                                      # zwlr_layer_surface_v1.destroy
                (surface, 0, b""))))                                  # wl_surface.destroy
        else:
            c.send(layer, 7)
            c.send(surface, 0)
        c.roundtrip()
        return asked
    finally:
        c.close()


if __name__ == "__main__":
    try:
        sys.exit(0 if kick() else 1)
    except (OSError, KeyError, ValueError, struct.error):
        sys.exit(1)
