"""A throwaway home for the core tests, and bin/digitalis loaded as a module in it.

It can reach nothing of the running desktop: no helper programs on PATH, no Hyprland, no process to
signal.
"""
from __future__ import annotations

import atexit
import contextlib
import faulthandler
import os
import shutil
import sys
import tempfile
import traceback
from importlib.machinery import SourceFileLoader
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STUCK_S = 170           # then a test says where it stands


def sandbox() -> Path:
    """HOME, the XDG folders and PATH in a new temporary folder; returns it. Before digitalis()."""
    # It keeps the real desktop's paths for good, and a test would write the user's state.json.
    if "digitalis" in sys.modules:
        raise SystemExit("Call this before anything imports digitalis: it would write to the real desktop's files.")
    fonts = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "fonts"
    root = Path(tempfile.mkdtemp(prefix="dg-core-test-"))
    atexit.register(shutil.rmtree, root, True)
    for k, d in (("HOME", "home"), ("XDG_CONFIG_HOME", "home/.config"), ("XDG_DATA_HOME", "home/.local/share"),
                 ("XDG_CACHE_HOME", "home/.cache"), ("XDG_STATE_HOME", "home/.local/state"), ("XDG_RUNTIME_DIR", "run"), ("PATH", "bin")):
        (root / d).mkdir(parents=True, exist_ok=True)
        os.environ[k] = str(root / d)
    (root / "home/.local/share/fonts").mkdir()       # widths are measured with the installed ones
    (root / "home/.local/share/fonts/real").symlink_to(fonts)
    for k in ("HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS",
              "DIGITALIS_CURSOR_DIR", "DIGITALIS_ICON_DIR", "DIGITALIS_SESSION"):
        os.environ.pop(k, None)
    os.environ["DIGITALIS_REPO"] = str(REPO)
    if os.path.exists("/usr/bin/gresource"):        # palette/gtktheme.py reads Yaru's style sheet with it
        (root / "bin" / "gresource").symlink_to("/usr/bin/gresource")
    return root


def digitalis():
    """Return bin/digitalis as a module.

    It records what it would start or signal (dg.spawned, dg.notes).
    """
    dg = SourceFileLoader("dg_core_test", str(REPO / "bin" / "digitalis")).load_module()
    spawned, notes = [], []
    dg.spawned, dg.notes = spawned, notes
    dg.spawn = lambda *cmd, **k: spawned.append(cmd) or True
    dg.notify = lambda title, body="", **k: notes.append(title)
    # Here both would say True, and most tests are about a running desktop.
    dg.elsewhere = dg.outside = lambda: False
    dg.pids_named = lambda *names: {n: [] for n in names}
    dg.pids_of = lambda name: []
    # A lock ends the lock screens that it finds left over, the desktop's own too.
    dg.script_pids = lambda name, arg: []
    return dg


@contextlib.contextmanager
def patched(**names):
    """Have these names in digitalis() stand for something else meanwhile."""
    dg = sys.modules["dg_core_test"]
    real = {k: getattr(dg, k) for k in names}
    try:
        for k, v in names.items():
            setattr(dg, k, v)
        yield
    finally:
        for k, v in real.items():
            setattr(dg, k, v)


@contextlib.contextmanager
def unreadable(path: Path, times: int = 1 << 30, after: int = 0):
    """Make `path` unreadable `times` times, after it was read `after` times.

    It is as if no file handle were left, as Path.read_text finds it. Yields how many of each are
    left.
    """
    real, left = Path.read_text, [times, after]

    def read_text(self, *a, **k):
        if self == path and left[1] > 0:
            left[1] -= 1
        elif self == path and left[0] > 0:
            left[0] -= 1
            raise OSError(24, "Too many open files")
        return real(self, *a, **k)
    Path.read_text = read_text
    try:
        yield left
    finally:
        Path.read_text = real


def run(tests: dict) -> None:
    """Run every test_* function of a file in order.

    Exit 1 with the tracebacks of those that failed.
    """
    faulthandler.dump_traceback_later(STUCK_S)
    bad = 0
    for name, fn in list(tests.items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
            except Exception:  # noqa: BLE001
                bad += 1
                # a test's threads can leave sys.stdout redirected
                print(f"{name} failed:\n{traceback.format_exc()}", file=sys.__stderr__)
    sys.exit(1 if bad else 0)
