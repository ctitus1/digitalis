#!/usr/bin/env python3
"""Asking for the cursor again (widgets/common/recursor.py), up to 30 times a second.

The hue slider does that, and nothing of a connection may stay behind.
"""
import gc
import os
import socket
import struct
import sys
import tempfile
import threading
import weakref
from pathlib import Path

from _rig import REPO, run, world

world(display=False)
sys.path.insert(0, str(REPO / "widgets"))
from common import recursor  # noqa: E402

TMP = Path(tempfile.mkdtemp())


def compositor(srv: socket.socket) -> None:
    """A compositor that offers nothing.

    It answers the first roundtrip: get_registry, then sync into object 3.
    """
    c, _ = srv.accept()
    with c:
        while c.recv(4096):
            c.sendall(struct.pack("<III", 3, 12 << 16, 0))


def test_a_connection_goes_as_the_kick_ends() -> None:
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(str(TMP / "wayland-t"))
    srv.listen(1)
    threading.Thread(target=compositor, args=(srv,), daemon=True).start()
    made, real = [], recursor.Client

    def client():
        c = real()
        made.append(weakref.ref(c))
        return c
    os.environ.update(XDG_RUNTIME_DIR=str(TMP), WAYLAND_DISPLAY="wayland-t")
    recursor.needed, recursor._unsafe, recursor._spot = lambda: True, lambda: False, lambda: (5, 5, 5, 5)
    recursor.Client = client
    gc.disable()
    try:
        assert recursor.kick() is False
        assert len(made) == 1 and made[0]() is None, "the connection is still held"
    finally:
        gc.enable()


run(globals())
