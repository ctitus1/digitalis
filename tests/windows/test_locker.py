"""The test locker (locker.py) refuses everything but a compositor of Nest's.

No desktop is near: each run has an environment made from nothing, and the "compositor" is a socket
of this test's that must stay silent.
"""
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

LOCKER = Path(__file__).with_name("locker.py")
LISTEN = """import os, socket, sys
s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(); print(flush=True); sys.stdin.read()"""


def refused(srv: socket.socket, env: dict, why: str, fds: tuple = ()) -> None:
    try:
        p = subprocess.run([sys.executable, str(LOCKER)], env=env, pass_fds=fds, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=5)
        assert p.returncode == 1 and "would lock the desktop" in p.stderr, (why, p.returncode, p.stderr)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"{why}: it went ahead") from None
    try:
        srv.accept()
    except BlockingIOError:
        return
    raise AssertionError(f"{why}: it connected")


def main() -> None:
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "n1234"                                # as Nest names its folder
        d.mkdir()
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(str(d / "wayland-1"))
        srv.listen()
        srv.setblocking(False)
        socket.socket(socket.AF_UNIX).bind(str(d / "host"))
        bare = {"PATH": os.defpath, "HOME": t, "XDG_RUNTIME_DIR": str(d), "GDK_BACKEND": "wayland"}
        refused(srv, bare, "no display")
        for name in ("wayland-1", str(d / "wayland-1")):
            refused(srv, {**bare, "WAYLAND_DISPLAY": name}, "a display by name")
        refused(srv, {**bare, "WAYLAND_SOCKET": "77", "WAYLAND_DISPLAY": "wayland-1"}, "a connection that isn't there")
        # handed a connection: to its parent (this test), and to a sibling that isn't a nest's
        # Hyprland
        with socket.socket(socket.AF_UNIX) as c:
            c.connect(str(d / "wayland-1"))
            srv.accept()
            refused(srv, {**bare, "WAYLAND_SOCKET": str(c.fileno())}, "handed another compositor", (c.fileno(),))
        with subprocess.Popen([sys.executable, "-c", LISTEN, str(d / "other")], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
            p.stdout.readline()
            with socket.socket(socket.AF_UNIX) as c:
                c.connect(str(d / "other"))
                refused(srv, {**bare, "WAYLAND_SOCKET": str(c.fileno())}, "handed a sibling's", (c.fileno(),))
            p.stdin.close()


if __name__ == "__main__":
    main()
