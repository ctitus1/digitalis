"""Pictures of windows, for the overview: a small Wayland client in plain Python (there are no
Wayland bindings here, and a compiler isn't installed), speaking Hyprland's toplevel export
protocol (hyprland_toplevel_export_v1, the one window sharing uses). Hyprland draws the window into
a shared-memory buffer we hand it, wherever the window is: on screen, under other windows or on
another workspace (then as it last drew itself).

The wire format: each message is the object id (u32), then size << 16 | opcode (u32), then the
arguments, 4-byte aligned; strings carry their length (with the NUL) first; file descriptors go
alongside, as SCM_RIGHTS. Ids we create count up from 2 (1 is wl_display); one the compositor says
it has let go of (wl_display.delete_id) is used again, as libwayland does, so the compositor's
table of our objects stays as small as what is alive.

    cap = Capture()                        # one connection; use it from one thread
    cap.grab_many(addresses, on_picture)   # on_picture(address, Picture | None) for each window

`python3 capture.py` times a batch of every window (a check of the protocol by hand).
"""
from __future__ import annotations

import array
import os
import socket
import struct
import time
from typing import NamedTuple

# wl_shm formats, in the little-endian byte order GDK names them by
ARGB8888, XRGB8888 = 0, 1
ABGR8888, XBGR8888 = 0x34324241, 0x34324258


class Picture(NamedTuple):
    fmt: int
    width: int
    height: int
    stride: int
    data: object             # the pixels: bytes, or whatever grab_many's wrap made of the buffer
    flipped: bool            # rows bottom-up (the y_invert flag)


def _string(s: str) -> bytes:
    b = s.encode() + b"\0"
    return struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4)


def _read_string(p: bytes, at: int) -> tuple[str, int]:
    n = struct.unpack_from("<I", p, at)[0]
    s = p[at + 4:at + 4 + n - 1].decode(errors="replace")
    return s, at + 4 + n + (-n % 4)


class WaylandError(Exception):
    pass


class Capture:
    def __init__(self, timeout: float = 2.0) -> None:
        path = os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ.get("WAYLAND_DISPLAY", "wayland-0"))
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        self.timeout = timeout
        self.sock.settimeout(timeout)
        self.sock.connect(path)
        self.next = 2
        self.free: list[int] = []         # ids the compositor has let go of: used again first
        self.dead: Exception | None = None  # the connection broke mid-batch: grab_many raises it at the end
        self.buf = b""
        self.handlers: dict[int, object] = {}
        self.globals: dict[str, tuple[int, int]] = {}
        reg = self._new(self._registry)
        self._send(1, 1, struct.pack("<I", reg))                     # wl_display.get_registry
        self.registry = reg
        self.roundtrip()
        if "hyprland_toplevel_export_manager_v1" not in self.globals or "wl_shm" not in self.globals:
            raise WaylandError("the compositor offers no toplevel export")
        self.shm = self._bind("wl_shm", 1)
        self.export = self._bind("hyprland_toplevel_export_manager_v1", 1)

    # plumbing ---------------------------------------------------------------
    def _new(self, handler=None) -> int:
        if self.free:
            i = self.free.pop()
        else:
            i, self.next = self.next, self.next + 1
        if handler:
            self.handlers[i] = handler
        return i

    def _send(self, obj: int, op: int, payload: bytes = b"", fds: tuple = ()) -> None:
        msg = struct.pack("<II", obj, ((8 + len(payload)) << 16) | op) + payload
        if fds:
            self.sock.sendmsg([msg], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))])
        else:
            self.sock.sendall(msg)

    def _dispatch(self) -> None:
        """Read what has come and hand each event to its object's handler; waits for something to
        come for as long as the socket's timeout."""
        data, anc, _flags, _addr = self.sock.recvmsg(1 << 16, socket.CMSG_SPACE(16 * 4))
        if not data:
            raise WaylandError("the compositor closed the connection")
        for level, kind, cdata in anc:                                # we are never sent fds we
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:  # want; close any at once
                for fd in array.array("i", cdata[:len(cdata) - len(cdata) % 4]):
                    os.close(fd)
        self.buf += data
        while len(self.buf) >= 8:
            obj, so = struct.unpack_from("<II", self.buf)
            size, op = so >> 16, so & 0xFFFF
            if size < 8 or len(self.buf) < size:
                break
            p, self.buf = self.buf[8:size], self.buf[size:]
            if obj == 1:
                if op == 0:                                           # wl_display.error
                    oid, code = struct.unpack_from("<II", p)
                    raise WaylandError(f"protocol error on object {oid} ({code}): {_read_string(p, 8)[0]}")
                if op == 1:                                           # delete_id: free to use again
                    i = struct.unpack_from("<I", p)[0]
                    self.handlers.pop(i, None)
                    self.free.append(i)
                continue
            h = self.handlers.get(obj)
            if h:
                h(op, p)

    def _registry(self, op: int, p: bytes) -> None:
        if op == 0:                                                   # global(name, interface, version)
            name = struct.unpack_from("<I", p)[0]
            iface, at = _read_string(p, 4)
            self.globals[iface] = (name, struct.unpack_from("<I", p, at)[0])

    def _bind(self, iface: str, version: int) -> int:
        name, have = self.globals[iface]
        i = self._new()
        self._send(self.registry, 0, struct.pack("<I", name) + _string(iface) + struct.pack("<II", min(version, have), i))
        return i

    def roundtrip(self) -> None:
        done = []
        cb = self._new(lambda op, p: done.append(1))
        self._send(1, 0, struct.pack("<I", cb))                     # wl_display.sync
        while not done:
            self._dispatch()
        self.handlers.pop(cb, None)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    # capture ----------------------------------------------------------------
    def _quiet(self, obj: int, op: int) -> None:
        """A destroy request. If the connection has broken, the rest of the batch is still
        finished (each buffer's memory closed) and grab_many raises at the end, not here."""
        if self.dead is None:
            try:
                self._send(obj, op)
            except OSError as e:
                self.dead = e

    def grab_many(self, addresses: list, on_picture, timeout: float = 1.5, wrap=None) -> None:
        """Several windows at once: every request goes out before any reply is awaited, so
        Hyprland can fill them all in the same frame. on_picture(address, Picture | None) is
        called as each one finishes, in no particular order; a window that hasn't within timeout
        seconds gets None (and the connection stays usable). wrap(fd, size), if given, makes the
        Picture's data from the buffer's file instead of reading it out (the caller can map it:
        no copy of a 16 MB window); the fd is closed when it returns. Raises OSError or
        WaylandError when the connection broke: open a new one."""
        jobs: dict[int, dict] = {}
        self.dead = None

        def finish(j: dict, pic) -> None:
            if j["over"]:
                return
            j["over"] = True
            self.handlers.pop(j["frame"], None)
            try:
                if j["fd"] >= 0 and pic is True:
                    fmt, w, h, stride = j["shm"]
                    data = None
                    if wrap is not None:
                        try:
                            data = wrap(j["fd"], stride * h)
                        except Exception:                             # the caller's own: read it out instead
                            data = None
                    if data is None:
                        data = os.pread(j["fd"], stride * h, 0)
                    pic = Picture(fmt, w, h, stride, data, bool(j["flags"] & 1))
            except OSError:
                pic = None
            finally:
                if j["fd"] >= 0:                                      # whatever happens, the memory goes
                    os.close(j["fd"])
                    j["fd"] = -1
            for obj, op in ((j["buf"], 0), (j["pool"], 1), (j["frame"], 1)):
                if obj:
                    self._quiet(obj, op)
            on_picture(j["addr"], pic if isinstance(pic, Picture) else None)

        def on_frame(j: dict):
            def h(op: int, p: bytes) -> None:
                if op == 0 and j["shm"] is None:
                    j["shm"] = struct.unpack_from("<IIII", p)
                elif op == 2:
                    j["flags"] = struct.unpack_from("<I", p)[0]
                elif op == 4:
                    finish(j, None)
                elif op == 3:
                    finish(j, True)
                elif op == 6:                                         # buffer_done: hand it a buffer
                    shm = j["shm"]
                    # a window caught as it maps can be 0 x 0: a pool of size 0 is a protocol
                    # error, which would end the connection and every picture of the batch with it
                    if not shm or shm[0] not in (ARGB8888, XRGB8888, ABGR8888, XBGR8888) or not shm[1] or not shm[2]:
                        return finish(j, None)
                    fmt, w, hh, stride = shm
                    size = stride * hh
                    j["fd"] = os.memfd_create("digitalis-overview", os.MFD_CLOEXEC)
                    os.ftruncate(j["fd"], size)
                    j["pool"] = self._new()
                    self._send(self.shm, 0, struct.pack("<Ii", j["pool"], size), (j["fd"],))
                    j["buf"] = self._new()
                    self._send(j["pool"], 0, struct.pack("<IiiiiI", j["buf"], 0, w, hh, stride, fmt))
                    self._send(j["frame"], 0, struct.pack("<Ii", j["buf"], 1))
            return h
        t0 = time.monotonic()
        try:
            for a in addresses:
                j = {"addr": a, "shm": None, "flags": 0, "fd": -1, "pool": 0, "buf": 0, "over": False}
                j["frame"] = self._new(on_frame(j))
                jobs[j["frame"]] = j
                handle = (int(a, 16) if isinstance(a, str) else a) & 0xFFFFFFFF
                self._send(self.export, 0, struct.pack("<IiI", j["frame"], 0, handle))
            while any(not j["over"] for j in jobs.values()):
                left = timeout - (time.monotonic() - t0)
                if left <= 0:
                    break
                # wait no longer than the batch has left: a window that never answers costs its
                # picture, not the connection (the socket's own timeout is longer, and ended it)
                self.sock.settimeout(left)
                try:
                    self._dispatch()
                except TimeoutError:
                    break
        finally:
            self.sock.settimeout(self.timeout)
            for j in jobs.values():
                if not j["over"]:
                    finish(j, None)
        if self.dead is not None:
            raise self.dead


def _batch(cap: Capture, addresses: list) -> None:
    """One batch, timed: what `python3 capture.py` prints for each window."""
    t0, got = time.monotonic(), []
    cap.grab_many(addresses, lambda a, p: got.append((a, p and (p.width, p.height), (time.monotonic() - t0) * 1000)))
    for a, wh, ms in got:
        print(f"{a} {wh} at {ms:.1f} ms")
    print(f"next id {cap.next}, {len(cap.free)} free")


if __name__ == "__main__":
    import json
    import subprocess
    cl = json.loads(subprocess.run(["hyprctl", "-j", "clients"], capture_output=True, text=True).stdout)
    t = time.monotonic()
    cap = Capture()
    print(f"connected in {(time.monotonic() - t) * 1000:.1f} ms")
    for _ in range(2):                                       # the second batch reuses the first's ids
        _batch(cap, [c["address"] for c in cl])
    cap.close()
