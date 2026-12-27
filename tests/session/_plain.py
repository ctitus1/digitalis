"""A window that asks Hyprland for no screen, for tests in which screens flicker. usage: _plain.py APP_ID

Hyprland withdraws a screen's wl_output at once and ends whoever has just asked for it ("invalid
global wl_output"). GTK and kitty ask for each one.
"""
import os
import struct
import sys

from _rig import Wire

W, H = 400, 300


def text(s: str) -> bytes:
    b = s.encode() + b"\0"
    return struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4)


w = Wire()
compositor, shm, base = (w.bind(i) for i in ("wl_compositor", "wl_shm", "xdg_wm_base"))
fd = os.memfd_create("grey")
os.write(fd, b"\x60\x60\x60\xff" * (W * H))
pool, buffer, surface, shell, top = (w.new() for _ in range(5))
w.send(shm, 0, struct.pack("<II", pool, W * H * 4), fd)
w.send(pool, 0, struct.pack("<IiiiiI", buffer, 0, W, H, W * 4, 1))
w.send(compositor, 0, struct.pack("<I", surface))
w.send(base, 2, struct.pack("<II", shell, surface))
w.send(shell, 1, struct.pack("<I", top))
w.send(top, 2, text(sys.argv[1]))                    # title, and app_id
w.send(top, 3, text(sys.argv[1]))
w.send(surface, 6)
w.sock.settimeout(None)
while True:
    while len(w.buf) >= 8 and len(w.buf) >= (n := struct.unpack_from("<H", w.buf, 6)[0]):
        obj, op, args, w.buf = *struct.unpack_from("<IH", w.buf), w.buf[8:n], w.buf[n:]
        if (obj, op) == (1, 0):
            sys.exit(f"{sys.argv[1]}: {args!r}")
        if (obj, op) == (base, 0):                   # ping
            w.send(base, 3, args)
        if (obj, op) == (shell, 0):                  # configure
            w.send(shell, 4, args)
            w.send(surface, 1, struct.pack("<Iii", buffer, 0, 0))
            w.send(surface, 2, struct.pack("<iiii", 0, 0, W, H))
            w.send(surface, 6)
        if (obj, op) == (top, 1):                    # close
            sys.exit()
    if not (more := w.sock.recv(65536)):
        sys.exit()
    w.buf += more
