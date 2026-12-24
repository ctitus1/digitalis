"""The cursor over the edges and corners that zones resizes, and the surface that takes the press.

Hyprland's border resize knows only corners, so tiles.py moves edges. Hyprland's cursor doesn't
match that, and only the client under the pointer can ask for another one (cursor-shape-v1). So each
screen has a transparent layer surface above its windows. Its input region is the rectangles of
tiles.Scene.strips(), the rule that also decides a press. A held button keeps the pointer in the
surface, so the cursor stays for the whole drag. Hyprland starts no resize there, and the app
underneath gets no press.

A menu over a gap keeps its clicks: see Edges.pointer().

This is a Wayland client in plain Python with its own connection and thread, because GTK never maps
a window that draws nothing. docs/decisions/0015-edge-cursors.md has the reasons and measurements.
As a script, `edges.py X0,Y0,X1,Y1,SHAPE …` shows those strips until it is killed.
"""
from __future__ import annotations

import array
import os
import select
import socket
import struct
import threading
import time

NS = "digitalis-edges"
SHAPES = {"default": 1, "e-resize": 18, "n-resize": 19, "ne-resize": 20, "nw-resize": 21, "s-resize": 22, "se-resize": 23,
          "sw-resize": 24, "w-resize": 25}      # wp_cursor_shape_device_v1.shape
LAYER_TOP = 2
BTN_PRESSED = 1
DEBUG = bool(os.environ.get("DIGITALIS_EDGES_DEBUG"))


class Unsupported(Exception):
    """The compositor lacks a protocol that this needs. There is nothing to try again."""


def _string(s: str) -> bytes:
    b = s.encode() + b"\0"
    return struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4)


class _Out:
    """The surface of one screen."""

    def __init__(self, wl_name: int, obj: int):
        self.wl_name, self.obj = wl_name, obj
        self.name: str | None = None
        self.surface = self.layer = self.viewport = self.hypr = 0
        self.size: tuple | None = None          # as configured
        self.mapped = False
        self.rects: list[tuple] = []            # (x0, y0, x1, y1, shape) in surface pixels
        self.sent: list[tuple] | None = None


# WORKAROUND(hyprland 0.53, docs/decisions/0015-edge-cursors.md): Hyprland resizes only by a corner,
# and shows the cursor for that. Zones moves single edges, so this sets the cursor for them.
class Edges(threading.Thread):
    def __init__(self, log=lambda *a: None):
        super().__init__(daemon=True, name="edges")
        self.log = log
        self.lock = threading.Lock()
        self.want: tuple[list, list] | None = None   # (strips in layout pixels, screens), to apply next
        self.strips: list[tuple] = []
        self.rd, self.wr = os.pipe()
        # wake() must never block its caller.
        os.set_blocking(self.wr, False)
        self.outs: dict[int, _Out] = {}              # by the ID of the wl_output
        self.inside: _Out | None = None              # the surface that the pointer is in
        self.serial = 0
        self.pos = (0.0, 0.0)
        self.shape: str | None = None
        self.held = 0                                # buttons held down in it
        self.off = False                             # taken away for a menu (pointer)
        self.miss = 0
        self.last_p: tuple | None = None
        self.shown: list | None = None               # the strips that the surfaces have, and since when
        self.shown_at = 0.0
        self.ok = False

    # ── from other threads ────────────────────────────────────────────────────────────────────
    def set(self, strips: list[tuple], mons: list[dict]) -> None:
        """Set the strips to show, in layout pixels, and the screens. Any thread may call this."""
        with self.lock:
            self.want = (list(strips), [(m["name"], m["x"], m["y"]) for m in mons])
        self.wake(b"s")

    def pointer(self, p: tuple | None) -> None:
        """Say where the pointer is. Zones calls this at each look, on the main loop.

        If the pointer moves over a strip and isn't in the surface, a menu has grabbed it, or a drag
        that began elsewhere. Then the strips go until the pointer has left them.
        """
        if p is None or not self.ok:
            return
        over = any(x0 <= p[0] < x1 and y0 <= p[1] < y1 for x0, y0, x1, y1, _s in self.strips)
        moved, self.last_p = p != self.last_p, p
        if self.off:
            if not over:
                self.off = False
                self.wake(b"r")
            return
        if time.monotonic() - self.shown_at < 0.2 or self.shown is not self.strips:
            # The surfaces had no time yet for the pointer to enter them.
            self.miss = 0
        elif over and moved and self.inside is None:
            self.miss += 1
            if self.miss >= 2:
                self.off, self.miss = True, 0
                if DEBUG:
                    self.log("edges: off at", p)
                self.wake(b"r")
        elif not over or self.inside is not None:
            self.miss = 0

    def wake(self, what: bytes) -> None:
        try:
            os.write(self.wr, what)
        except BlockingIOError:
            pass                                     # a wake-up waits already, or there is no connection

    def live(self) -> bool:
        """Return whether the strips are there to take a press."""
        return self.ok and not self.off and self.shown is self.strips and bool(self.strips)

    # ── the connection ────────────────────────────────────────────────────────────────────────
    def run(self) -> None:
        """Stay connected as long as the process runs.

        A lost connection is made again after 5 s, and less often up to once a minute while it
        fails. If the compositor lacks a protocol, that is logged once and the thread ends.
        """
        pause = 5.0
        while True:
            began = time.monotonic()
            try:
                self.connect()
                self.ok = True
                with self.lock:
                    if self.want is None and self.strips:
                        self.want = (self.strips, self.mons)
                self.loop()
            except Unsupported as e:
                self.log(f"edges: {e}: the edges keep Hyprland's own cursors")
                return
            # Without this, edges still resize. Only the cursor is Hyprland's again.
            except Exception as e:  # noqa: BLE001
                self.log("edges:", repr(e))
            self.ok, self.inside, self.held = False, None, 0
            try:
                self.sock.close()
            except (OSError, AttributeError):
                pass
            pause = 5.0 if time.monotonic() - began > 60 else min(60.0, pause * 2)
            time.sleep(pause)

    mons: list = []

    def send(self, obj: int, op: int, payload: bytes = b"", fds: tuple = ()) -> None:
        msg = struct.pack("<II", obj, ((8 + len(payload)) << 16) | op) + payload
        if fds:
            self.sock.sendmsg([msg], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))])
        else:
            self.sock.sendall(msg)

    def new(self, handler=None) -> int:
        i = self.free.pop() if self.free else self.next
        if i == self.next:
            self.next += 1
        if handler:
            self.handlers[i] = handler
        return i

    def connect(self) -> None:
        path = os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ.get("WAYLAND_DISPLAY", "wayland-0"))
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        self.sock.connect(path)
        self.next, self.free, self.buf = 2, [], b""
        self.handlers: dict[int, object] = {}
        self.globals: dict[str, tuple[int, int]] = {}
        self.outs, self.pending_outs = {}, []
        self.registry = self.new(self.on_global)
        self.send(1, 1, struct.pack("<I", self.registry))                 # wl_display.get_registry
        self.roundtrip()
        need = ("wl_compositor", "wl_shm", "wl_seat", "zwlr_layer_shell_v1", "wp_cursor_shape_manager_v1", "wp_viewporter")
        missing = [n for n in need if n not in self.globals]
        if missing:
            raise Unsupported("the compositor has no " + ", ".join(missing))
        self.comp, self.shm = self.bind("wl_compositor", 4), self.bind("wl_shm", 1)
        self.shell, self.viewporter = self.bind("zwlr_layer_shell_v1", 1), self.bind("wp_viewporter", 1)
        self.hyprs = 0                                                    # without it, the surface is blended into each frame
        if self.globals.get("hyprland_surface_manager_v1", (0, 0))[1] >= 2:
            self.hyprs = self.bind("hyprland_surface_manager_v1", 2)
        shapes, seat = self.bind("wp_cursor_shape_manager_v1", 1), self.bind("wl_seat", 5)
        self.wl_pointer = self.new(self.on_pointer)
        self.send(seat, 0, struct.pack("<I", self.wl_pointer))            # wl_seat.get_pointer
        self.device = self.new()
        self.send(shapes, 1, struct.pack("<II", self.device, self.wl_pointer))
        fd = os.memfd_create(NS, os.MFD_CLOEXEC)
        try:
            os.ftruncate(fd, 4)                                           # one transparent pixel
            pool, self.buffer = self.new(), self.new()
            self.send(self.shm, 0, struct.pack("<Ii", pool, 4), (fd,))    # create_pool
        finally:
            os.close(fd)
        self.send(pool, 0, struct.pack("<IiiiiI", self.buffer, 0, 1, 1, 4, 0))   # create_buffer, ARGB8888
        self.ready = True
        for name, ver in self.pending_outs:
            self.add_output(name, ver)
        self.pending_outs = []
        self.roundtrip()

    def bind(self, iface: str, version: int, handler=None, name: int | None = None, have: int | None = None) -> int:
        if name is None:
            name, have = self.globals[iface]
        i = self.new(handler)
        self.send(self.registry, 0, struct.pack("<I", name) + _string(iface) + struct.pack("<II", min(version, have), i))
        return i

    ready = False

    def on_global(self, op: int, p: bytes) -> None:
        if op == 0:                                                       # global(name, interface, version)
            name, n = struct.unpack_from("<II", p)
            iface = p[8:8 + n - 1].decode(errors="replace")
            ver = struct.unpack_from("<I", p, 8 + n + (-n % 4))[0]
            if iface == "wl_output":
                if self.ready:
                    self.add_output(name, ver)
                else:
                    self.pending_outs.append((name, ver))
            else:
                self.globals.setdefault(iface, (name, ver))
        elif op == 1:                                                     # global_remove(name)
            name = struct.unpack_from("<I", p)[0]
            for o in [o for o in self.outs.values() if o.wl_name == name]:
                self.drop(o)
                self.send(o.obj, 0)                                       # wl_output.release

    def add_output(self, name: int, ver: int) -> None:
        if ver < 4:
            return                                                        # before version 4 it has no name
        o = _Out(name, 0)
        o.obj = self.bind("wl_output", 4, lambda op, p, o=o: self.on_output(o, op, p), name, ver)
        self.outs[o.obj] = o

    def on_output(self, o: _Out, op: int, p: bytes) -> None:
        if op == 4:                                                       # name
            n = struct.unpack_from("<I", p)[0]
            o.name = p[4:4 + n - 1].decode(errors="replace")
        elif op == 2 and o.name and not o.surface:                        # done: make its surface
            o.surface = self.new()
            self.send(self.comp, 0, struct.pack("<I", o.surface))         # create_surface
            o.viewport = self.new()
            self.send(self.viewporter, 1, struct.pack("<II", o.viewport, o.surface))
            if self.hyprs:
                o.hypr = self.new()
                self.send(self.hyprs, 0, struct.pack("<II", o.hypr, o.surface))   # get_hyprland_surface
                self.unseen(o)
            o.layer = self.new(lambda op, p, o=o: self.on_layer(o, op, p))
            self.send(self.shell, 0, struct.pack("<IIII", o.layer, o.surface, o.obj, LAYER_TOP) + _string(NS))
            self.send(o.layer, 0, struct.pack("<II", 0, 0))               # set_size: from the anchors
            self.send(o.layer, 1, struct.pack("<I", 15))                  # set_anchor: all four edges
            self.send(o.layer, 2, struct.pack("<i", -1))                  # set_exclusive_zone: also under the bar
            self.region(o, [])                                            # no input until there are strips
            self.send(o.surface, 6)                                       # commit: asks for the configure

    def on_layer(self, o: _Out, op: int, p: bytes) -> None:
        if op == 0:                                                       # configure(serial, w, h)
            serial, w, h = struct.unpack_from("<III", p)
            self.send(o.layer, 6, struct.pack("<I", serial))              # ack_configure
            if w and h:
                o.size = (w, h)
                self.send(o.viewport, 2, struct.pack("<ii", w, h))        # set_destination
            if not o.mapped:
                self.send(o.surface, 1, struct.pack("<Iii", self.buffer, 0, 0))   # attach
                o.mapped = True
            self.send(o.surface, 6)
            self.apply()                                                  # its strips, which need the size
        elif op == 1:                                                     # closed
            self.drop(o)

    def drop(self, o: _Out) -> None:
        if o.layer:
            self.send(o.layer, 7)
            self.send(o.viewport, 0)
            if o.hypr:
                self.send(o.hypr, 1)
            self.send(o.surface, 0)
            self.handlers.pop(o.layer, None)
        self.handlers.pop(o.obj, None)
        self.outs.pop(o.obj, None)
        if self.inside is o:
            self.inside, self.held = None, 0

    def unseen(self, o: _Out) -> None:
        """Tell Hyprland that no part of the surface is visible, so that it isn't blended.

        The region is in buffer pixels and lies outside the one pixel. An empty one would mean that
        nothing was said.
        """
        rg = self.new()
        self.send(self.comp, 1, struct.pack("<I", rg))                    # create_region
        self.send(rg, 1, struct.pack("<iiii", 1, 1, 1, 1))
        self.send(o.hypr, 2, struct.pack("<I", rg))                       # set_visible_region
        self.send(rg, 0)

    def region(self, o: _Out, rects: list[tuple]) -> None:
        rg = self.new()
        self.send(self.comp, 1, struct.pack("<I", rg))                    # create_region
        for x0, y0, x1, y1, _s in rects:
            self.send(rg, 1, struct.pack("<iiii", x0, y0, x1 - x0, y1 - y0))
        self.send(o.surface, 5, struct.pack("<I", rg))                    # set_input_region
        self.send(rg, 0)
        o.sent = list(rects)
        if DEBUG:
            self.log("edges: region", o.name, rects)

    def on_pointer(self, op: int, p: bytes) -> None:
        if op == 0:                                                       # enter(serial, surface, x, y)
            serial, surface, x, y = struct.unpack_from("<IIii", p)
            self.inside = next((o for o in self.outs.values() if o.surface == surface), None)
            self.serial, self.pos, self.shape, self.held = serial, (x / 256, y / 256), None, 0
            if DEBUG:
                self.log("edges: enter", self.pos)
            self.ask()
        elif op == 1:                                                     # leave
            self.inside, self.held, self.shape = None, 0, None
            if DEBUG:
                self.log("edges: leave")
        elif op == 2:                                                     # motion(time, x, y)
            _t, x, y = struct.unpack_from("<Iii", p)
            self.pos = (x / 256, y / 256)
            if not self.held:
                self.ask()
        elif op == 3:                                                     # button(serial, time, button, state)
            state = struct.unpack_from("<IIII", p)[3]
            self.held = self.held + 1 if state == BTN_PRESSED else max(0, self.held - 1)
            if not self.held:
                self.apply()                                              # what changed meanwhile, and the shape for here

    def ask(self) -> None:
        """Ask for the shape of the strip that the pointer is in. During a drag it stays."""
        o = self.inside
        if not o:
            return
        x, y = self.pos
        sh = next((s for x0, y0, x1, y1, s in o.rects if x0 <= x < x1 and y0 <= y < y1), None)
        if sh and sh != self.shape:
            self.shape = sh
            self.send(self.device, 1, struct.pack("<II", self.serial, SHAPES[sh]))   # set_shape

    def apply(self) -> None:
        with self.lock:
            want, self.want = self.want, None
        if want:
            self.strips, self.mons = want
        for o in self.outs.values():
            at = next(((x, y) for name, x, y in self.mons if name == o.name), None)
            rects = []
            if at and o.size and not self.off:
                w, h = o.size
                for x0, y0, x1, y1, s in self.strips:
                    r = (max(0, x0 - at[0]), max(0, y0 - at[1]), min(w, x1 - at[0]), min(h, y1 - at[1]), s)
                    if r[0] < r[2] and r[1] < r[3]:
                        rects.append(r)
            o.rects = rects
            if o.surface and rects != o.sent and not self.held:
                self.region(o, rects)
                self.send(o.surface, 6)
        if not self.held and all(o.sent == o.rects for o in self.outs.values() if o.surface and o.size):
            if self.shown is not self.strips:
                self.shown, self.shown_at = self.strips, time.monotonic()
        if self.inside and not self.held:
            self.ask()

    def roundtrip(self) -> None:
        done = []
        cb = self.new(lambda op, p: done.append(1))
        self.send(1, 0, struct.pack("<I", cb))                            # wl_display.sync
        end = time.monotonic() + 2
        while not done and time.monotonic() < end:
            self.dispatch(end - time.monotonic())
        self.handlers.pop(cb, None)

    def dispatch(self, timeout: float | None) -> None:
        r = select.select([self.sock, self.rd], [], [], timeout)[0]
        if self.rd in r:
            os.read(self.rd, 4096)
            if self.ready:
                self.apply()
        if self.sock not in r:
            return
        data, anc, _f, _a = self.sock.recvmsg(1 << 16, socket.CMSG_SPACE(16 * 4))
        if not data:
            raise OSError("the compositor closed the connection")
        for level, kind, cdata in anc:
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
            if obj == 1:
                if op == 0:                                               # wl_display.error
                    raise OSError("Wayland protocol error: " + p[12:].split(b"\0")[0].decode(errors="replace"))
                if op == 1:                                               # delete_id: the ID is free again
                    i = struct.unpack_from("<I", p)[0]
                    if i not in self.handlers:
                        self.free.append(i)
                continue
            h = self.handlers.get(obj)
            if h:
                h(op, p)

    def loop(self) -> None:
        self.apply()
        while True:
            self.dispatch(None)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from place import hj
    e = Edges(lambda *a: print(*a, flush=True))
    e.start()
    e.set([(int(a), int(b), int(c), int(d), s) for a, b, c, d, s in (x.split(",") for x in sys.argv[1:])], hj("monitors"))
    while True:
        time.sleep(0.05)
        c = hj("cursorpos") or {}
        e.pointer((c.get("x"), c.get("y")) if "x" in c else None)
