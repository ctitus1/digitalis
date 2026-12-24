"""The display that Hyprland starts on in the rig: a minimal compositor for its Wayland backend.

Hyprland can't start without a GPU's allocator (seen on 0.53). It gets one from a real
seat, which is never here, or from the compositor that it is nested in, which names the GPU.

This one names the render node it is given and nothing more: no seat, no outputs, and a window
that is never shown. The screens are headless ones (`hyprctl output create headless`).

usage: _parent.py SOCKET RENDER_NODE
"""
from __future__ import annotations

import os
import socket
import struct
import sys

GLOBALS = (("wl_compositor", 6), ("wl_shm", 1), ("xdg_wm_base", 6), ("zwp_linux_dmabuf_v1", 4))
LINEAR, ANY = 0, 0x00ffffffffffffff                  # DRM format modifiers
FORMATS = [(int.from_bytes(f, "little"), m) for m in (LINEAR, ANY) for f in (b"XR24", b"AR24", b"XB24", b"AB24")]


def array(b: bytes) -> bytes:
    return struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4)


def serve(c: socket.socket, dev: int) -> None:
    kinds = {1: "wl_display"}
    table = b"".join(struct.pack("<IIQ", f, 0, m) for f, m in FORMATS)

    def event(obj: int, op: int, body: bytes = b"", *fds: int) -> None:
        msg = struct.pack("<IHH", obj, op, 8 + len(body)) + body
        socket.send_fds(c, [msg], fds) if fds else c.sendall(msg)

    buf = b""
    while True:
        data, fds, _, _ = socket.recv_fds(c, 65536, 28)
        for fd in fds:
            os.close(fd)
        if not data:
            return
        buf += data
        while len(buf) >= 8:
            obj, op, size = struct.unpack_from("<IHH", buf)
            if len(buf) < size:
                break
            args, buf = buf[8:size], buf[size:]
            new = struct.unpack_from("<I", args, len(args) - 4)[0] if args else 0
            match kinds.get(obj), op:
                case "wl_display", 0:                # sync: its callback, done
                    event(new, 0, struct.pack("<I", 0))
                    event(1, 1, struct.pack("<I", new))
                case "wl_display", 1:                # get_registry: the globals
                    kinds[new] = "wl_registry"
                    for n, (name, version) in enumerate(GLOBALS):
                        event(new, 0, struct.pack("<I", n) + array(name.encode() + b"\0") + struct.pack("<I", version))
                case "wl_registry", 0:
                    kinds[new] = GLOBALS[struct.unpack_from("<I", args)[0]][0]
                case "zwp_linux_dmabuf_v1", 2:       # get_default_feedback: the GPU, and what it can show
                    fd = os.memfd_create("formats")
                    os.write(fd, table)
                    event(new, 1, struct.pack("<I", len(table)), fd)
                    os.close(fd)
                    dev_t = array(struct.pack("<Q", dev))
                    event(new, 2, dev_t)                                      # main_device
                    event(new, 4, dev_t)                                      # tranche_target_device
                    event(new, 5, array(struct.pack(f"<{len(FORMATS)}H", *range(len(FORMATS)))))
                    event(new, 6, struct.pack("<I", 0))                       # tranche_flags
                    event(new, 3)                                             # tranche_done
                    event(new, 0)                                             # done


if __name__ == "__main__":
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.bind(sys.argv[1])
        s.listen(1)
        try:
            serve(s.accept()[0], os.stat(sys.argv[2]).st_rdev)
        except OSError:                              # Hyprland gone in mid-sentence
            pass
