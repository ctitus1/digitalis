"""What the tests in this folder share: a sandbox, an off-screen display and checks.

`sandbox()` gives the test its own home, config and runtime folder, before anything of Digitalis is
imported. No widget of the session hears of it, no state of the user is read or written, and no test
finds Hyprland, a session bus or a real device.

`display()` adds an off-screen GDK display (gtk4-broadwayd): real GTK windows, focus and key presses
(`keys`). It returns False where that isn't installed. Tests are plain scripts, as in tests/wall:
`check` prints a failure, and `done` gives the exit status.
"""
from __future__ import annotations

import atexit
import base64
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
fails: list[str] = []
_port = 0
_browser = None


def sandbox() -> Path:
    # It keeps the real desktop's paths for good, and a test would write the user's state.json.
    if "digitalis" in sys.modules:
        raise SystemExit("Call this before anything imports digitalis: it would write to the real desktop's files.")
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis-tests"
    base.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="s.", dir=base))
    atexit.register(shutil.rmtree, d, True)
    for sub, var in (("config", "XDG_CONFIG_HOME"), ("state", "XDG_STATE_HOME"), ("data", "XDG_DATA_HOME"),
                     ("cache", "XDG_CACHE_HOME"), ("run", "XDG_RUNTIME_DIR")):
        (d / sub).mkdir(mode=0o700)
        os.environ[var] = str(d / sub)
    os.environ.update(HOME=str(d), GTK_A11Y="none", NO_AT_BRIDGE="1", GSETTINGS_BACKEND="memory",
                      DBUS_SESSION_BUS_ADDRESS=f"unix:path={d}/none", DBUS_SYSTEM_BUS_ADDRESS=f"unix:path={d}/none")
    for var in ("WAYLAND_DISPLAY", "DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DIGITALIS_REPO"):
        os.environ.pop(var, None)
    sys.path.insert(0, str(REPO / "widgets"))
    return d


def child(*argv: str, parent: int = 0, **kw) -> subprocess.Popen:
    """Start a helper that ends with this test, however the test ends.

    The kernel's signal comes only for a parent that is lost after it was asked for. So the helper
    asks for it, then looks whether the parent still runs.
    """
    p = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "sh", "-c", '[ "$PPID" = "$0" ] && exec "$@"',
                          str(parent or os.getpid()), *argv], **kw)
    atexit.register(lambda: (p.kill(), p.wait()))
    return p


def display() -> bool:
    """Before GTK is imported."""
    global _port, _browser
    exe = shutil.which("gtk4-broadwayd")
    if exe is None:
        print("  skipped: no gtk4-broadwayd")
        return False
    with socket.socket() as s:                       # a free port: several checkouts may be testing at once
        s.bind(("127.0.0.1", 0))
        _port = s.getsockname()[1]
    n = _port % 20000 + 100
    p = child(exe, "-a", "127.0.0.1", "-p", str(_port), f":{n}", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.environ.update(GDK_BACKEND="broadway", GSK_RENDERER="broadway", BROADWAY_DISPLAY=f":{n}")
    end = time.monotonic() + 5
    while time.monotonic() < end and p.poll() is None:
        try:
            _browser = _Browser()
            return True
        except OSError:
            time.sleep(0.02)
    print("  skipped: gtk4-broadwayd didn't start")
    return False


class _Browser:
    """Be the one client of the broadway display.

    It takes what is drawn and looks at none of it. It answers the display's round trips, which
    GTK's frames wait for, and presses keys.
    """
    # an op's length after its header (op, serial), where it is fixed
    # (gdk/broadway/broadway-protocol.h)
    FIXED = {0: 3, 1: 0, 2: 10, 3: 2, 4: 2, 5: 2, 6: 2, 7: 2, 9: 4, 10: 0, 12: 2, 14: 4}

    def __init__(self) -> None:
        s = self.sock = socket.create_connection(("127.0.0.1", _port), 5)
        s.sendall((f"GET /socket HTTP/1.1\r\nHost: 127.0.0.1:{_port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Origin: http://127.0.0.1:{_port}\r\nSec-WebSocket-Protocol: broadway\r\nSec-WebSocket-Version: 13\r\n"
                   f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\n\r\n").encode())
        self.f = s.makefile("rb")
        while self.f.readline().strip():
            pass
        s.settimeout(None)
        threading.Thread(target=self.read, daemon=True).start()

    def send(self, kind: int, *args: int) -> None:
        body = struct.pack(f">{3 + len(args)}I", kind, 0, 0, *args)
        self.sock.sendall(bytes([0x82, 0x80 | len(body)]) + b"\0\0\0\0" + body)

    def read(self) -> None:
        try:
            while head := self.f.read(2):
                n = head[1] & 127
                n = int.from_bytes(self.f.read(2 if n == 126 else 8), "big") if n > 125 else n
                self.ops(self.f.read(n))
        except (OSError, ValueError, IndexError, struct.error):
            pass

    def ops(self, b: bytes) -> None:
        i = 0
        while i < len(b):
            op, i = b[i], i + 5
            if op == 16:                             # a round trip: id, tag
                self.send(14, *struct.unpack_from("<HI", b, i))
                i += 6
            elif op == 8:                            # move, resize
                i += 3 + 4 * (b[i + 2] & 1) + 4 * (b[i + 2] >> 1 & 1)
            elif op == 13:                           # a texture
                i += 8 + struct.unpack_from("<I", b, i + 4)[0]
            elif op == 15:                           # what a surface shows
                i += 6 + 4 * struct.unpack_from("<I", b, i + 2)[0]
            else:
                i += self.FIXED[op]


def keys(*presses: tuple[int, int]) -> None:
    """Press keys (keyval, modifier state) in the focused window."""
    for kv, mods in presses:
        for kind in (7, 8):                          # press, release
            _browser.send(kind, kv, mods)


def click(x: int, y: int, button: int = 1, surface: int = 1) -> None:
    """Press and release a button at a place in a window (the first one made is surface 1)."""
    at = (surface, surface, x, y, x, y, 0)
    _browser.send(2, *at)
    for kind in (3, 4):
        _browser.send(kind, *at, button)


def spin(seconds: float = 2.0, until=None) -> bool:
    """Run the main loop until `until()` holds (True), or for `seconds`."""
    from gi.repository import GLib
    ctx, end = GLib.MainContext.default(), time.monotonic() + seconds
    while time.monotonic() < end:
        while ctx.iteration(False):
            pass
        if until is not None and until():
            return True
        time.sleep(0.004)
    return until is None


def check(what: str, ok: bool) -> None:
    if not ok:
        fails.append(what)
        print("FAIL " + what)


def done() -> int:
    print(f"{len(fails)} failed" if fails else "ok")
    return 1 if fails else 0


signal.alarm(60)                                     # a test that hangs ends, whatever it hangs on
