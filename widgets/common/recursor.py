#!/usr/bin/env python3
"""Make Hyprland draw the mouse cursor again, in the theme it has just been given.

`hyprctl setcursor` loads a cursor theme but leaves the image on screen as it is: Hyprland only
looks a shape up when an app asks for one, and it ignores an app that asks for the shape it
already has (Renderer.cpp, setCursorFromName). So after a mode switch a pointer resting on a
window kept the old mode's colours until it happened onto something with another shape; moving it
within the window changed nothing, and nothing in Hyprland's own commands forces a redraw.

So ask, as an app would. This puts a 3 x 3 px transparent layer surface under the pointer, and the
moment the pointer enters it asks for two shapes in one message (a different one, then the arrow)
and takes the surface away again. Hyprland handles all of that between two frames: the arrow is
drawn from the new theme, the pointer goes back to the app underneath, and that app asks for its
own shape as every app does when the pointer enters it. Nothing moves, blinks or changes size; a
hand or a text cursor may show as an arrow for one frame.

Hyprland 0.57 draws a new theme's cursor as soon as it is set (hyprwm/Hyprland#16036): there this
does nothing (needed() says so). Nor while a fullscreen window is in front: a game holding the
pointer or a video's controls would see the pointer move (the warp below) and the arrow for a frame.

A small Wayland client in plain Python (no bindings, no compiler), like widgets/overview/capture.py.

    kick()        -> True if the cursor was asked for again (False: not needed, or no pointer to be
                     had, e.g. a button is held down, which keeps the pointer with the app being
                     dragged in, or a fullscreen window in front)
"""
from __future__ import annotations

import array
import json
import os
import select
import socket
import struct
import sys
import time

SHAPE_DEFAULT, SHAPE_CROSSHAIR = 1, 8          # wp_cursor_shape_device_v1.shape
OVERLAY = 3                                     # zwlr_layer_shell_v1.layer
TOP, LEFT = 1, 4                                # zwlr_layer_surface_v1.anchor
SIZE = 3
FIXED_IN = (0, 57)                              # Hyprland from here on draws a new theme's cursor at once
WARPS = 3                                       # warps at most, a frame apart, for the pointer to look at us


def _string(s: str) -> bytes:
    b = s.encode() + b"\0"
    return struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4)


def _hypr(command: str, timeout: float = 1.0) -> str:
    """One request; the timeout is for the whole answer."""
    sig = os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "hypr", sig, ".socket.sock")
    end = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(path)
        s.sendall(command.encode())
        out = b""
        while True:
            s.settimeout(max(0.01, end - time.monotonic()))
            chunk = s.recv(65536)
            if not chunk:
                break
            out += chunk
    return out.decode(errors="replace")


def _ask(*requests: str) -> list:
    """Several JSON requests in one round trip, their answers in order."""
    txt = _hypr("[[BATCH]]" + ";".join(f"j/{r}" for r in requests))
    dec, i, out = json.JSONDecoder(), 0, []
    while len(out) < len(requests):
        while i < len(txt) and txt[i].isspace():
            i += 1
        obj, i = dec.raw_decode(txt, i)
        out.append(obj)
    return out


_version: tuple | None = None


def needed() -> bool:
    """Does this Hyprland need the cursor asked for again after `setcursor` (before 0.57)?"""
    global _version
    if _version is None:
        try:
            v = str(_ask("version")[0].get("version") or "")
            _version = tuple(int(x) for x in v.split("-")[0].split(".")[:2])
        except (OSError, ValueError, KeyError, AttributeError, IndexError):
            return True                         # not known (yet): ask, as before
    return _version < FIXED_IN


def _spot() -> tuple[int, int, int, int] | None:
    """The pointer, in the focused monitor's own logical pixels (a layer surface without an output
    goes to that monitor) and in the layout's; None if the pointer is on another monitor, or a
    fullscreen window is in front."""
    c, mons, act = _ask("cursorpos", "monitors", "activewindow")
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


class _Client:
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
        for level, kind, cdata in anc:                                # a keymap, say: never wanted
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
    """Ask for the cursor again, as described at the top. Returns within `wait` seconds or so."""
    if not needed():
        return False
    spot = _spot()
    if spot is None:
        return False
    c = _Client()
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
        c.send(layer, 2, struct.pack("<i", -1))                       # set_exclusive_zone: the bar's doesn't move us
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
        c.send(surface, 3, struct.pack("<I", drawn))                  # frame: told once it is on screen
        c.send(surface, 6)                                            # commit: mapped
        # Hyprland looks for the surface under the pointer when one is mapped, but ours is still
        # fully transparent to it then (a new layer starts at alpha 0; no_anim lifts that on the
        # next frame), and a pointer at rest is not looked at again. A warp to where the pointer
        # already is makes it look, and moves nothing. Once, after that frame: every warp is a
        # motion for the app under the pointer until ours is there to take it
        soon = min(end, time.monotonic() + 0.05)
        while not any(k in state for k in ("drawn", "serial", "closed")) and time.monotonic() < soon:
            c.dispatch(soon - time.monotonic())
        for _ in range(WARPS):
            if "serial" in state or "closed" in state or time.monotonic() >= end:
                break
            _hypr(f"dispatch movecursor {gx} {gy}")
            frame = min(end, time.monotonic() + 0.017)
            while "serial" not in state and "closed" not in state and time.monotonic() < frame:
                c.dispatch(frame - time.monotonic())
        asked = "serial" in state
        if asked:
            # one write, so Hyprland reads all of it before it draws again: another shape (so the
            # arrow counts as a change), the arrow, and the surface gone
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
        c.sock.close()


if __name__ == "__main__":
    try:
        sys.exit(0 if kick() else 1)
    except (OSError, KeyError, ValueError, struct.error):
        sys.exit(1)
