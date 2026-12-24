"""A lock screen with nothing on it, for a test's own compositor. Only a signal unlocks it.

Like hyprlock, it tells logind nothing. On a real desktop it would lock the user out. So it takes no
display by name. It locks only over a connection that it was handed (WAYLAND_SOCKET, which
libwayland then uses and nothing else).

The compositor at the other end must also be one that Nest started: a sibling process that runs from
Nest's own copy of Hyprland. Nest.lock hands it the connection, and test_locker.py checks this.
"""
import os
import signal
import socket
import struct
import sys
from pathlib import Path


def nest_at_the_other_end() -> bool:
    try:
        with socket.socket(fileno=os.dup(int(os.environ["WAYLAND_SOCKET"]))) as s:
            pid = struct.unpack("iII", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]   # who listens there
        stat = Path(f"/proc/{pid}/stat").read_text()
        parent = int(stat[stat.rindex(")") + 2:].split()[1])
        exe = Path(os.readlink(f"/proc/{pid}/exe"))
        return parent == os.getppid() and exe.name == "Hyprland" and (exe.parent / "host").is_socket()
    except (KeyError, ValueError, OSError):
        return False


if not nest_at_the_other_end():
    sys.exit("not handed a test's own compositor: this would lock the desktop, with no way in")

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets"))
from common import env  # noqa: E402

env.preload_layer_shell()
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4SessionLock", "1.0")
from gi.repository import GLib, Gtk, Gtk4SessionLock  # noqa: E402

Gtk.init()
loop, lock = GLib.MainLoop(), Gtk4SessionLock.Instance.new()
lock.connect("monitor", lambda i, m: i.assign_window_to_monitor(Gtk.Window(), m))
lock.connect("locked", lambda _i: Path(sys.argv[1]).touch())       # Nest.lock waits for it
lock.connect("unlocked", lambda _i: loop.quit())
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (lock.unlock(), False)[1])
if not lock.lock():
    sys.exit("could not lock")
loop.run()
