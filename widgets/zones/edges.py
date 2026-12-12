"""The cursor over the edges and corners zones resizes: a layer surface of our own, there to ask for it.

Hyprland picks the cursor on a window's border itself, and only there: an edge's fan along an
edge, a corner's within 15 px of a corner. Zones takes the press over (tiles.py, Zones.edge) so
that an edge moves alone, a corner reaches a good way along each side, and a band inside the
window is edge too; and there Hyprland's cursor is wrong or missing:

  while an edge is dragged   Hyprland shows a border's cursor only while no button is down, or
                             during a resize of its own: the plain arrow, for the whole drag
  above a title bar          the strip there resizes from the top here, and is outside what
                             Hyprland calls the border (so is the lower half of the gap between
                             two windows, one above the other: it belongs to the lower one's bar)
  inside a window            the band along each side that is edge to grab (tiles.Leaf) is the
                             app's as far as Hyprland knows
  a corner                   ours is a quarter of each side long (tiles.CORNER)

A cursor is only ever asked for by the client the pointer is in (cursor-shape-v1), and a button
held down keeps the pointer in the surface it went down on. So there is a surface exactly where a
press is ours (tiles.Scene.strips: the same rule that decides the press), and nowhere else:
one transparent layer surface per monitor, above the windows, whose input region is those
rectangles. The pointer enters it there, it asks for that edge's or corner's shape (Bibata's
fans, the ones Hyprland asks for: n/s/e/w-resize and nw/ne/sw/se-resize), and a drag begun there
keeps both until the button comes up. Hyprland starts no resize of its own from a layer surface,
and the app under the band gets no press.

The surface is one 1 x 1 px buffer stretched over the monitor (wp_viewporter): nothing to draw,
no memory. A plain Wayland client in Python on its own connection and thread, as
widgets/common/recursor.py is: GTK only attaches a buffer to a window it has something to draw
in, and a window of nothing never maps.

A menu that hangs over a gap must still get its clicks. Hyprland keeps the pointer in a menu that
has grabbed it, so the pointer is then over a strip without having entered it: seen (Zones.tick
tells where the pointer is), the strips are taken away until the pointer has left them.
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
    """The compositor lacks a protocol this needs: nothing to retry."""


def _string(s: str) -> bytes:
    b = s.encode() + b"\0"
    return struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4)


class _Out:
    """One monitor's surface."""

    def __init__(self, wl_name: int, obj: int):
        self.wl_name, self.obj = wl_name, obj
        self.name: str | None = None
        self.surface = self.layer = self.viewport = 0
        self.size: tuple | None = None          # as configured
        self.mapped = False
        self.rects: list[tuple] = []            # (x0, y0, x1, y1, shape) in the surface's own pixels
        self.sent: list[tuple] | None = None


class Edges(threading.Thread):
    def __init__(self, log=lambda *a: None):
        super().__init__(daemon=True, name="edges")
        self.log = log
        self.lock = threading.Lock()
        self.want: tuple[list, list] | None = None   # (strips in layout pixels, monitors) to apply
        self.strips: list[tuple] = []
        self.rd, self.wr = os.pipe()
        os.set_blocking(self.wr, False)              # a nudge to the connection's thread: never waited on
        self.outs: dict[int, _Out] = {}              # by wl_output object
        self.inside: _Out | None = None              # the surface the pointer is in
        self.serial = 0
        self.pos = (0.0, 0.0)
        self.shape: str | None = None
        self.held = 0                                # buttons down on us
        self.off = False                             # taken away for a menu (see the top)
        self.miss = 0
        self.last_p: tuple | None = None
        self.shown: list | None = None               # the strips the surfaces have, and since when
        self.shown_at = 0.0
        self.ok = False

    # ── from other threads ────────────────────────────────────────────────────────────────────
    def set(self, strips: list[tuple], mons: list[dict]) -> None:
        """The strips to show, in layout pixels, and the monitors they are on."""
        with self.lock:
            self.want = (list(strips), [(m["name"], m["x"], m["y"]) for m in mons])
        self.wake(b"s")

    def pointer(self, p: tuple | None) -> None:
        """Where the pointer is now (every tick). Over a strip, moving, and not in our surface: a
        menu (or a drag begun elsewhere) holds it; the strips go until it has left them."""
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
            self.miss = 0                           # not there yet, or only just: the pointer cannot have entered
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
            pass                                     # (a wake-up is waiting already; or nobody reads: no connection)

    def live(self) -> bool:
        """The strips are there to take a press."""
        return self.ok and not self.off and self.shown is self.strips and bool(self.strips)

    # ── the connection ────────────────────────────────────────────────────────────────────────
    def run(self) -> None:
        """Connected for good: a connection that drops is made again (5 s later, then less often
        while it keeps failing, up to a minute); a compositor without the protocols this needs is
        said once, and left at that."""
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
            except Exception as e:  # noqa: BLE001 - without it the edges still resize: only the cursor is Hyprland's again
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
        shapes, seat = self.bind("wp_cursor_shape_manager_v1", 1), self.bind("wl_seat", 5)
        self.wl_pointer = self.new(self.on_pointer)
        self.send(seat, 0, struct.pack("<I", self.wl_pointer))            # wl_seat.get_pointer
        self.device = self.new()
        self.send(shapes, 1, struct.pack("<II", self.device, self.wl_pointer))
        fd = os.memfd_create(NS, os.MFD_CLOEXEC)
        try:
            os.ftruncate(fd, 4)                                           # one pixel of zeroes: transparent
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
            return                                                        # no name to tell it by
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
            o.layer = self.new(lambda op, p, o=o: self.on_layer(o, op, p))
            self.send(self.shell, 0, struct.pack("<IIII", o.layer, o.surface, o.obj, LAYER_TOP) + _string(NS))
            self.send(o.layer, 0, struct.pack("<II", 0, 0))               # set_size: the anchors give it
            self.send(o.layer, 1, struct.pack("<I", 15))                  # set_anchor: all four edges
            self.send(o.layer, 2, struct.pack("<i", -1))                  # set_exclusive_zone: under the bar too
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
            self.apply()                                                  # its strips, now that it has a size
        elif op == 1:                                                     # closed
            self.drop(o)

    def drop(self, o: _Out) -> None:
        if o.layer:
            self.send(o.layer, 7)
            self.send(o.viewport, 0)
            self.send(o.surface, 0)
            self.handlers.pop(o.layer, None)
        self.handlers.pop(o.obj, None)
        self.outs.pop(o.obj, None)
        if self.inside is o:
            self.inside, self.held = None, 0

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
                self.apply()                                              # what changed meanwhile, and the shape here now

    def ask(self) -> None:
        """The shape of the strip the pointer is in (the one a drag began in, while it lasts)."""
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
                if op == 1:                                               # delete_id: free to use again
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


if __name__ == "__main__":                       # edges.py X0,Y0,X1,Y1,SHAPE ...: those strips, until killed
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
