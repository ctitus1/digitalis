"""A small Wayland client in plain Python, for what GTK has no call for. Nothing to install.

    c = wayland.Client()                              connected, with what the compositor offers in c.globals
    seat = c.bind("wl_seat", 5, on_seat)              on_seat(opcode, payload) for each of its events
    c.send(seat, 0, struct.pack("<I", c.new(on_pointer)))
    while c.dispatch(seconds): …                      passes on what has come

A message is the object's ID (u32), size << 16 | opcode (u32) and the arguments, aligned to 4 bytes. A
string starts with its length, which counts the NUL. File descriptors go alongside (SCM_RIGHTS).
Any failure is an OSError, and the connection is then of no more use. One thread at a time.
"""
from __future__ import annotations

import array
import os
import select
import socket
import struct
import time


def string(s: str) -> bytes:
    b = s.encode() + b"\0"
    return struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4)


def read_string(p: bytes, at: int = 0) -> str:
    return p[at + 4:at + 3 + struct.unpack_from("<I", p, at)[0]].decode(errors="replace")


def _message(obj: int, op: int, payload: bytes = b"") -> bytes:
    return struct.pack("<II", obj, ((8 + len(payload)) << 16) | op) + payload


class Client:
    """One connection to the compositor. Override came() and went() to follow its screens."""

    def __init__(self, timeout: float = 1.0) -> None:
        """Connect, and wait up to `timeout` seconds for what the compositor offers."""
        self.timeout = timeout
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        # 1 is wl_display. An ID that is free again goes first, which keeps the compositor's table small.
        self.next, self.free = 2, []
        self.buf = b""
        self.handlers: dict[int, object] = {}
        self.globals: dict[str, tuple[int, int]] = {}        # interface -> the number and version of its first one
        try:
            self.sock.settimeout(timeout)
            self.sock.connect(os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ.get("WAYLAND_DISPLAY", "wayland-0")))
            self.registry = self.new(self._registry)
            self.send(1, 1, struct.pack("<I", self.registry))         # wl_display.get_registry
            if not self.roundtrip():
                raise TimeoutError("the compositor doesn't answer")
        except (OSError, KeyError):
            Client.close(self)
            raise

    def came(self, number: int, iface: str, version: int) -> None:
        """The compositor offers something, also during the start."""

    def went(self, number: int) -> None:
        """What had this number is gone."""

    def new(self, handler=None) -> int:
        if self.free:
            i = self.free.pop()
        else:
            i, self.next = self.next, self.next + 1
        if handler:
            self.handlers[i] = handler
        return i

    def send(self, obj: int, op: int, payload: bytes = b"", fds: tuple = ()) -> None:
        if fds:
            self.sock.sendmsg([_message(obj, op, payload)], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))])
        else:
            self.sock.sendall(_message(obj, op, payload))

    def send_all(self, *messages: tuple) -> None:
        """Send several (object, opcode, payload) in one write, so that no frame is drawn in between."""
        self.sock.sendall(b"".join(_message(*m) for m in messages))

    def bind(self, iface: str, version: int, handler=None, number: int = 0) -> int:
        """Bind the first global of an interface, in this version at most, or the one with this `number`."""
        if not number:
            number, have = self.globals[iface]
            version = min(version, have)
        i = self.new(handler)
        self.send(self.registry, 0, struct.pack("<I", number) + string(iface) + struct.pack("<II", version, i))
        return i

    def dispatch(self, timeout: float) -> bool:
        """Pass each event that has come to its object's handler. Return False if none came in `timeout` seconds."""
        if not select.select([self.sock], [], [], max(0.0, timeout))[0]:
            return False
        data, anc, _flags, _addr = self.sock.recvmsg(1 << 16, socket.CMSG_SPACE(16 * 4))
        if not data:
            raise ConnectionResetError("the compositor closed the connection")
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
                raise OSError("Wayland protocol error on object {} ({}): ".format(*struct.unpack_from("<II", p)) + read_string(p, 8))
            if obj == 1:                                              # wl_display.delete_id: free to use again
                i = struct.unpack_from("<I", p)[0]
                self.handlers.pop(i, None)
                self.free.append(i)
            elif h := self.handlers.get(obj):
                h(op, p)
        return True

    def _registry(self, op: int, p: bytes) -> None:
        number = struct.unpack_from("<I", p)[0]
        if op == 1:                                                   # global_remove
            return self.went(number)
        iface, version = read_string(p, 4), struct.unpack_from("<I", p, len(p) - 4)[0]
        self.globals.setdefault(iface, (number, version))
        self.came(number, iface, version)

    def roundtrip(self) -> bool:
        """Wait until the compositor has done all that was sent. Return False if it takes longer than the timeout."""
        done = []
        self.send(1, 0, struct.pack("<I", self.new(lambda _op, _p: done.append(1))))      # wl_display.sync
        end = time.monotonic() + self.timeout
        while not done:
            if not self.dispatch(end - time.monotonic()):
                return False
        return True

    def close(self) -> None:
        self.sock.close()
        # The handlers and this object refer to each other. Uncleared, each connection left 9 KB until
        # Python's garbage collector ran.
        self.handlers.clear()
