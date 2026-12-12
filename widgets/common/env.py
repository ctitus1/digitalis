"""The process environment of a resident widget: import this first, before `gi`.

- gtk4-layer-shell must be loaded before libwayland-client, or a window can't become a layer
  surface. Loading it here with ctypes, before `import gi`, is the way its docs give for Python
  (linking.md): no LD_PRELOAD, so nothing has to be stripped from the environment afterwards and no
  program we start inherits it.
- bin/digitalis starts the widgets with a few variables of their own (the GPU they may use, the
  backend). Those are for the widget's own drawing only: `child_env()` is the environment to start
  anything else with (an app from a menu, a terminal from a panel).
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

# set by bin/digitalis (widget_env) for the widget alone; never handed on
WIDGET_ONLY = ("LD_PRELOAD", "GDK_BACKEND", "PYOPENGL_PLATFORM", "VK_DRIVER_FILES", "VK_ICD_FILENAMES",
               "VK_LOADER_DRIVERS_DISABLE", "__EGL_VENDOR_LIBRARY_FILENAMES")

_layer_shell: bool | None = None


def preload_layer_shell() -> bool:
    """Load libgtk4-layer-shell into this process (once). False if it isn't installed: the widget
    then runs as an ordinary window or not at all, as it decides."""
    global _layer_shell
    if _layer_shell is None:
        try:
            ctypes.CDLL("libgtk4-layer-shell.so.0", mode=ctypes.RTLD_GLOBAL)
            _layer_shell = True
        except OSError:
            _layer_shell = False
        # an older bin/digitalis may still have started us with the preload: never pass it on
        if "libgtk4-layer-shell" in os.environ.get("LD_PRELOAD", ""):
            os.environ.pop("LD_PRELOAD", None)
    return _layer_shell


def child_env(extra: dict | None = None) -> dict:
    """The environment for a program we start: ours without the widget-only variables."""
    env = {k: v for k, v in os.environ.items() if k not in WIDGET_ONLY}
    if extra:
        env.update(extra)
    return env


def runtime_dir() -> Path:
    """$XDG_RUNTIME_DIR/digitalis. Without XDG_RUNTIME_DIR (a broken session) a private directory
    under the user's cache, never a guessable name in /tmp."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base and Path(base).is_dir():
        return Path(base) / "digitalis"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis" / "run"
