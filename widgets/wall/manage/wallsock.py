"""The wallpaper's control socket, as the manager uses it."""
from __future__ import annotations

import json
import socket

from gi.repository import GLib

from manage.base import RUN


class WallSock:
    """A connection to RUN/wall.sock, with one JSON object a line in each direction.

    It never blocks; on_answer(reply) runs on the main loop. The one connection stays open with the
    window. A preview ends with it, so a manager that crashes can't leave the wallpaper on one.
    """

    def __init__(self, on_answer):
        self.on_answer = on_answer
        self.s: socket.socket | None = None
        self.buf = b""
        self.watch = 0

    def up(self) -> bool:
        if self.s is not None:
            return True
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.setblocking(False)
            s.connect(str(RUN / "wall.sock"))
        except OSError:
            return False
        self.s, self.buf = s, b""
        self.watch = GLib.io_add_watch(s.fileno(), GLib.PRIORITY_DEFAULT,
                                       GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR, self._readable)
        return True

    def send(self, obj: dict) -> bool:
        if not self.up():
            return False
        try:
            self.s.send(json.dumps(obj).encode() + b"\n")
            return True
        except BlockingIOError:
            return False                                # sends are throttled: the next one comes soon
        except OSError:
            self.close()
            return False

    def _readable(self, _fd, _cond) -> bool:
        try:
            data = self.s.recv(65536) if self.s else b""
        except BlockingIOError:
            return True
        except OSError:
            data = b""
        if not data:
            self.watch = 0
            self.close()
            return False
        self.buf += data
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):
                self.on_answer(obj)
        return True

    def close(self) -> None:
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        if self.s is not None:
            try:
                self.s.close()
            except OSError:
                pass
            self.s = None
