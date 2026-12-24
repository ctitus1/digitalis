"""Shared by the wallpaper tests: a throwaway XDG world, and bin/digitalis loaded as a module.

The module can't start, signal or notify anything, so a test never touches the running desktop.
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def sandbox() -> Path:
    """XDG config, data, cache and runtime dirs in a new temporary folder; returns it."""
    root = Path(tempfile.mkdtemp(prefix="dg-wall-test-"))
    atexit.register(shutil.rmtree, root, True)          # gone when the test ends, passed or not
    for k, d in (("XDG_CONFIG_HOME", "conf"), ("XDG_DATA_HOME", "data"), ("XDG_CACHE_HOME", "cache"),
                 ("XDG_RUNTIME_DIR", "run")):
        (root / d).mkdir()
        os.environ[k] = str(root / d)
    os.environ.pop("DIGITALIS_WALL_HOME", None)         # it goes before XDG_*: a real library, which tests empty
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={root}/none"     # or its notifications are real ones
    os.environ["DIGITALIS_REPO"] = str(REPO)
    return root


def digitalis():
    """bin/digitalis as a module, its side effects on the desktop replaced by records."""
    dg = SourceFileLoader("dg_under_test", str(REPO / "bin" / "digitalis")).load_module()
    # imported before sandbox(), the package has the real desktop's paths for good, and a test wrote
    # its state.json
    if not any(p.name.startswith("dg-wall-test-") for p in dg.STATE_FILE.parents):
        raise SystemExit(f"{dg.STATE_FILE}: not the test's own. Call sandbox() before anything imports digitalis.")
    dg.started, dg.told, dg.notes = [], [], []
    dg.start_daemon = lambda name, *a, **k: dg.started.append(name) or True
    dg.tell = lambda name, sig: (dg.told.append((name, sig)), False)[1]
    dg.notify = lambda title, body="", **k: dg.notes.append(title)
    dg.stop_proc = lambda pid, **k: True
    dg.running_pid = lambda name: None
    dg.starting_pid = lambda name, wait=2.0: None
    dg.hyprctl = lambda *a: None
    return dg


def wall_dir() -> None:
    d = str(REPO / "widgets" / "wall")
    if d not in sys.path:
        sys.path.insert(0, d)
