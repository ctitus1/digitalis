"""A relay between Hyprland and its programs that can say what Hyprland says when a real screen comes or goes.

On a real seat, Hyprland then sends every program a new table of dmabuf formats, for each feedback object that it
has (resetFormatTable in its LinuxDMABUF.cpp). With headless screens it never does. This passes everything on, and at
SIGUSR1 repeats each object's own first answer, with a new file for the table.

It says "listening", then "sent" after each.

usage: _relay.py SOCKET        It takes the socket's place: what connected before stays with Hyprland.
"""
from __future__ import annotations

import os
import signal
import socket
import struct
import sys
import threading

FORMAT_TABLE, DONE = 1, 0                            # events of zwp_linux_dmabuf_feedback_v1


class Client:
    def __init__(self, program: socket.socket, hyprland: socket.socket) -> None:
        self.program, self.hyprland = program, hyprland
        self.lock = threading.Lock()                 # of what goes to the program, message by message
        self.kinds = {1: "wl_display"}
        # By feedback object: its first events, the table's content, and whether they are complete.
        self.answers: dict[int, list] = {}
        for a, b, see in ((program, hyprland, self.request), (hyprland, program, self.event)):
            threading.Thread(target=self.carry, args=(a, b, see), daemon=True).start()

    def carry(self, a: socket.socket, b: socket.socket, see) -> None:
        buf, held = b"", []
        try:
            while True:
                data, fds, _, _ = socket.recv_fds(a, 65536, 28)
                if not data:
                    break
                buf, held = buf + data, held + fds
                end = 0
                with self.lock:
                    while len(buf) - end >= 8 and len(buf) - end >= (size := struct.unpack_from("<H", buf, end + 6)[0]):
                        obj, op = struct.unpack_from("<IH", buf, end)
                        see(obj, op, buf[end + 8:end + size], held)
                        end += size
                    if end:                          # whole messages only, or a table could land inside one
                        self.send(b, buf[:end], held)
                        buf, held = buf[end:], []
        except OSError:
            pass
        for s in (self.program, self.hyprland):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    @staticmethod
    def send(s: socket.socket, data: bytes, fds: list[int]) -> None:
        sent = socket.send_fds(s, [data], fds) if fds else 0
        s.sendall(data[sent:])
        for fd in fds:
            os.close(fd)

    def request(self, obj: int, op: int, args: bytes, _fds: list[int]) -> None:
        match self.kinds.get(obj), op:
            case "wl_display", 1:                    # get_registry
                self.kinds[struct.unpack("<I", args)[0]] = "wl_registry"
            case "wl_registry", 0:                   # bind: name, interface, version, new object
                size = struct.unpack_from("<I", args, 4)[0]
                self.kinds[struct.unpack_from("<I", args, len(args) - 4)[0]] = args[8:8 + size - 1].decode()
            case "zwp_linux_dmabuf_v1", 2 | 3:       # get_default_feedback, get_surface_feedback
                new = struct.unpack_from("<I", args)[0]
                self.kinds[new] = "feedback"
                self.answers[new] = [[], b"", False]
            case ("feedback" | "zwp_linux_dmabuf_v1"), 0:
                self.kinds.pop(obj)
                self.answers.pop(obj, None)

    def event(self, obj: int, op: int, args: bytes, fds: list[int]) -> None:
        if (a := self.answers.get(obj)) and not a[2]:
            if op == FORMAT_TABLE:
                a[1] = os.pread(fds[0], struct.unpack("<I", args)[0], 0) if fds else b""
            a[0].append((op, args))
            a[2] = op == DONE

    def new_table(self) -> None:
        with self.lock:
            for obj, (events, table, whole) in list(self.answers.items()):
                if whole and table:
                    fd = os.memfd_create("digitalis-table")
                    os.write(fd, table)
                    self.send(self.program, b"".join(struct.pack("<IHH", obj, op, 8 + len(x)) + x for op, x in events), [fd])


def main(path: str) -> None:
    clients: list[Client] = []
    real = path + "-hyprland"
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGUSR1})
    os.rename(path, real)
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(path)
        s.listen(64)

        def serve() -> None:
            while True:
                program = s.accept()[0]
                hyprland = socket.socket(socket.AF_UNIX)
                hyprland.connect(real)
                clients.append(Client(program, hyprland))
        threading.Thread(target=serve, daemon=True).start()
        print("listening", flush=True)
        while True:
            signal.sigwait({signal.SIGUSR1})
            for c in list(clients):
                try:
                    c.new_table()
                except OSError:                      # the program has ended
                    clients.remove(c)
            print("sent", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
