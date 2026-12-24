#!/usr/bin/env python3
"""Run the bar's panels, one resident GTK 4 process for the session.

Resting the pointer on a module of the bar opens its panel, and a click pins it: see Quick in
panels/app.py. Waybar has no hover events, so a thread watches the pointer: see Hover in
panels/hover.py. Reading and commands run off the UI thread.

    --open PANEL    open this panel at the start

Socket: quick.sock, with the words in widgets/common/protocol.py.
Signals: SIGUSR2 reads the stylesheet again, SIGUSR1 says that the cursor theme changed, SIGTERM
quits.
"""
from __future__ import annotations

import ctypes
import sys

from panels.app import Quick
from panels.registry import load_local_panel


def few_arenas() -> None:
    """Limit glibc to two malloc arenas for the whole process.

    By default each thread can get its own, up to 8 for each core, and it keeps what the thread
    freed. The readings here run on threads. docs/decisions/0030-bar-panels.md
    """
    try:
        ctypes.CDLL(None).mallopt(-8, 2)               # M_ARENA_MAX
    except (OSError, AttributeError):                  # not glibc
        pass


if __name__ == "__main__":
    few_arenas()
    # Worker threads give up the interpreter after 1 ms, not 5. The animation callbacks of the UI
    # thread would otherwise miss whole frames at 240 Hz.
    sys.setswitchinterval(0.001)
    first = sys.argv[sys.argv.index("--open") + 1] if "--open" in sys.argv[:-1] else None
    load_local_panel()
    Quick(first).run([])
