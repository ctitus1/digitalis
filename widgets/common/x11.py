"""Questions to the X server, for what Hyprland doesn't tell about XWayland's windows.

    windows()                   the X11 windows on the screen, as XWin
    match(client, windows())    those that can be this entry of `hyprctl clients`
    set_hidden(ids, True)       tell their app that they can't be seen (_NET_WM_STATE_HIDDEN)

This is a plain client in Python with a connection of its own for each call, which takes less than
1 ms. Xlib would abort the process if the X server ended. All of it raises OSError if the
server can't be asked.
"""
from __future__ import annotations

import os
import re
import socket
import struct
from typing import NamedTuple

TIMEOUT = 0.25                          # seconds for the X server to answer
SLACK = 1.5                             # px that a scaled logical size may be off by
ATOM, STRING, WM_NAME, WM_CLASS = 4, 31, 39, 67      # atoms that X11 defines
VIEWABLE = 2
GET_ATTRIBUTES, GET_GEOMETRY, QUERY_TREE, INTERN_ATOM, CHANGE_PROPERTY, GET_PROPERTY, SYNC = 3, 14, 15, 16, 18, 20, 43


class XWin(NamedTuple):
    id: int
    cls: str
    title: str
    size: tuple[int, int]
    popup: bool                         # override-redirect: a menu, a tooltip, a hover card


class _Display:
    def __init__(self) -> None:
        m = re.fullmatch(r"(?:unix)?:(\d+)(?:\.\d+)?", os.environ.get("DISPLAY", ""))
        if not m:
            raise OSError("no local X display")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(TIMEOUT)
        try:
            self.sock.connect(f"/tmp/.X11-unix/X{m[1]}")
            self.sock.sendall(struct.pack("<BxHHHHxx", ord("l"), 11, 0, 0, 0))
            ok, _major, _minor, more = struct.unpack("<BxHHH", self._read(8))
            setup = self._read(4 * more)
            if ok != 1:
                raise OSError("the X server refused the connection")
            vendor, formats = struct.unpack_from("<H", setup, 16)[0], setup[21]
            self.root = struct.unpack_from("<I", setup, 32 + vendor + -vendor % 4 + 8 * formats)[0]
        except (OSError, struct.error, IndexError) as e:
            self.sock.close()
            raise e if isinstance(e, OSError) else OSError(f"the X server's greeting: {e}") from e

    def __enter__(self) -> _Display:
        return self

    def __exit__(self, *_a) -> None:
        self.sock.close()

    def _read(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            got = self.sock.recv(n - len(out))
            if not got:
                raise OSError("the X server closed the connection")
            out += got
        return out

    def ask(self, requests: list[bytes]) -> list[bytes | None]:
        """Send requests that have a reply, all at once, and return the replies.

        None stands for one that failed, because its window has closed.
        """
        self.sock.sendall(b"".join(requests))
        out: list[bytes | None] = []
        while len(out) < len(requests):
            head = self._read(32)
            if head[0] == 1:
                out.append(head + self._read(4 * struct.unpack_from("<I", head, 4)[0]))
            elif head[0] == 0:
                out.append(None)
        return out

    def tell(self, requests: list[bytes]) -> None:
        """Send requests without a reply, and wait until they are done.

        Errors are ignored: the window has closed.
        """
        self.sock.sendall(b"".join([*requests, struct.pack("<BBH", SYNC, 0, 1)]))
        while True:
            head = self._read(32)
            if head[0] == 1:
                return

    def atoms(self, *names: str) -> list[int]:
        got = self.ask([struct.pack("<BBHHxx", INTERN_ATOM, 0, 2 + (len(n) + 3) // 4, len(n)) + n.encode() + b"\0" * (-len(n) % 4)
                        for n in names])
        if None in got:
            raise OSError("the X server has no room for a name")
        return [struct.unpack_from("<I", r, 8)[0] for r in got]


def _window_request(op: int, window: int) -> bytes:
    return struct.pack("<BBHI", op, 0, 2, window)


def _get(window: int, prop: int, kind: int = 0) -> bytes:
    return struct.pack("<BBHIIIII", GET_PROPERTY, 0, 6, window, prop, kind, 0, 256)


def _value(reply: bytes | None) -> bytes:
    if reply is None:
        return b""
    return reply[32:32 + struct.unpack_from("<I", reply, 16)[0] * reply[1] // 8]


def windows() -> list[XWin]:
    """Return the top-level X11 windows on the screen, with menus."""
    with _Display() as d:
        net_name = d.atoms("_NET_WM_NAME")[0]
        tree = d.ask([_window_request(QUERY_TREE, d.root)])[0]
        if tree is None:
            raise OSError("the X server didn't list its windows")
        ids = struct.unpack_from(f"<{struct.unpack_from('<H', tree, 16)[0]}I", tree, 32)
        got = d.ask([r for w in ids for r in (
            _window_request(GET_ATTRIBUTES, w), _window_request(GET_GEOMETRY, w),
            _get(w, WM_CLASS, STRING), _get(w, net_name), _get(w, WM_NAME))])
    out = []
    for i, w in enumerate(ids):
        attributes, geometry, cls, name, old_name = got[5 * i:5 * i + 5]
        if attributes is None or geometry is None or attributes[26] != VIEWABLE:
            continue
        out.append(XWin(w, _value(cls).rstrip(b"\0").rpartition(b"\0")[2].decode("latin-1"),
                        (_value(name) or _value(old_name)).decode("utf-8", "replace"),
                        struct.unpack_from("<HH", geometry, 16), bool(attributes[27])))
    return out


def _same_size(client: dict, w: XWin) -> bool:
    """Return whether both have the same shape, at a scale that a screen can have.

    Hyprland gives sizes in logical pixels, X11 in device pixels.
    """
    cw, ch = client["size"]
    scale = w.size[0] / max(1, cw)
    return 0.45 <= scale <= 4.2 and abs(w.size[1] - ch * scale) <= SLACK * max(1.0, scale) * max(1.0, ch / max(1, cw))


def match(client: dict, wins: list[XWin]) -> list[XWin]:
    """Return the windows this client can be: by class and shape, and by title if one has it."""
    like = [w for w in wins if w.cls == (client.get("class") or "") and _same_size(client, w)]
    return [w for w in like if w.title == (client.get("title") or "")] or like


def set_hidden(ids: list[int], hidden: bool) -> None:
    """Add _NET_WM_STATE_HIDDEN to the state of the windows, or remove it.

    The window stays where it is. Its app takes it for minimised, and stops drawing.
    """
    with _Display() as d:
        state, flag = d.atoms("_NET_WM_STATE", "_NET_WM_STATE_HIDDEN")
        todo = []
        for w, r in zip(ids, d.ask([_get(w, state, ATOM) for w in ids])):
            if r is None:
                continue
            had = [a for (a,) in struct.iter_unpack("<I", _value(r))]
            if (flag in had) != hidden:
                now = [*had, flag] if hidden else [a for a in had if a != flag]
                todo.append(struct.pack("<BBHIIIB3xI", CHANGE_PROPERTY, 0, 6 + len(now), w, state, ATOM, 32, len(now))
                            + struct.pack(f"<{len(now)}I", *now))
        if todo:
            d.tell(todo)
