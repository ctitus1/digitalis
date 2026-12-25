"""Load widgets/quick/panels in a world of its own, for the quick-panel tests.

Its config, runtime folder and session bus are throwaway ones. It draws on a private off-screen
display (GDK's broadway) and finds no Hyprland. So nothing reaches the running desktop, its bar or
its players.
"""
from __future__ import annotations

import atexit
import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WIDGETS = REPO / "widgets"
sys.dont_write_bytecode = True


def _daemon(*cmd: str, **kw) -> subprocess.Popen:
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    atexit.register(p.wait)
    atexit.register(p.kill)
    return p


def world(bus: bool = False, display: bool = True) -> Path:
    """The throwaway world, in the environment; returns its folder.

    Ends the test as skipped where a program it needs isn't installed. Call it before anything
    imports gi.
    """
    # It keeps the real desktop's paths for good, and a test would write the user's state.json.
    if "digitalis" in sys.modules:
        raise SystemExit("Call this before anything imports digitalis: it would write to the real desktop's files.")
    for need, exe in ((bus, "dbus-daemon"), (display, "gtk4-broadwayd")):
        if need and shutil.which(exe) is None:
            print(f"skipped: no {exe}")
            raise SystemExit(0)
    fonts = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "fonts"
    root = Path(tempfile.mkdtemp(prefix="dg-quick-"))
    atexit.register(shutil.rmtree, root, True)
    for k, d in (("XDG_CONFIG_HOME", "conf"), ("XDG_DATA_HOME", "data"), ("XDG_CACHE_HOME", "cache"),
                 ("XDG_RUNTIME_DIR", "run")):
        (root / d).mkdir(mode=0o700)
        os.environ[k] = str(root / d)
    (root / "data/fonts").mkdir()                    # widths are measured with the installed ones
    (root / "data/fonts/real").symlink_to(fonts)
    for k in ("WAYLAND_DISPLAY", "DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "AT_SPI_BUS_ADDRESS", "DBUS_SESSION_BUS_ADDRESS"):
        os.environ.pop(k, None)
    os.environ.update(DIGITALIS_REPO=str(REPO), DIGITALIS_NO_HOVER="1", GTK_A11Y="none", NO_AT_BRIDGE="1",
                      GSETTINGS_BACKEND="memory", GIO_USE_VFS="local")
    if bus:
        addr = f"unix:path={root}/run/bus"
        p = _daemon("dbus-daemon", "--session", "--nofork", "--nopidfile", "--print-address=1", f"--address={addr}",
                    stdout=subprocess.PIPE)
        p.stdout.readline()                       # its address: it is listening
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = addr
    if display:
        # its web page on a unix socket, not a TCP port: nothing listens on the network, and two
        # tests at once don't meet
        _daemon("gtk4-broadwayd", f"--unixsocket={root}/run/web", ":7", stdout=subprocess.DEVNULL)
        os.environ.update(GDK_BACKEND="broadway", BROADWAY_DISPLAY=":7")
        end = time.monotonic() + 5
        while not (root / "run" / "broadway8.socket").exists() and time.monotonic() < end:
            time.sleep(0.01)
    return root


def panels(module: str):
    """A module of widgets/quick/panels, by name."""
    sys.path[:0] = [str(WIDGETS / "quick"), str(WIDGETS)]
    m = importlib.import_module(f"panels.{module}")
    if hasattr(m, "LayerShell"):
        m.LayerShell = None                          # it speaks Wayland only: a plain window here
    from gi.repository import Gtk
    Gtk.init_check()                                 # False without a display: the test needs none
    return m


class App:
    """As much of Quick as a panel built on its own asks for."""
    current, shown, asleep, mpris, tracker = None, False, False, None, None

    def __init__(self) -> None:
        self.media_listeners: list = []
        self.said: list[str] = []
        self.sub = self

    def set_text(self, text: str) -> None:
        self.said.append(text)
    set_markup = set_text

    def add_css_class(self, _cls: str) -> None: ...

    remove_css_class = add_css_class

    def panel_ready(self, _p) -> None: ...

    def set_pinned(self, _on: bool) -> None: ...

    def close(self) -> None:
        self.shown = False


def spin(until, secs: float = 3.0) -> bool:
    """Run the main loop until until() holds; False if it never did."""
    from gi.repository import GLib
    ctx, end = GLib.MainContext.default(), time.monotonic() + secs
    while time.monotonic() < end:
        while ctx.pending():
            ctx.iteration(False)
        if until():
            return True
        time.sleep(0.002)
    return False


def run(tests: dict) -> None:
    """Every test_* of a module, in order (each file is a plain script, as the wallpaper's are)."""
    for name, fn in list(tests.items()):
        if name.startswith("test_") and callable(fn):
            fn()
