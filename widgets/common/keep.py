"""GLib callbacks that stay after an error in them.

PyGObject makes a callback that raises return False, and GLib then removes its source. When the last
source of a signal goes, the signal gets its default action back. For SIGUSR2, catches() in
lib/digitalis/proc.py then finds nobody listening, and the widget misses every further mode switch.
A tick callback (add_tick_callback) goes the same way, while its kept ID says that it runs, so the
animation stands still.

keep(fn) is fn for such a source. An error goes to the widget's log once, and the source stays. If
fn itself returns False, the source ends as usual.
"""
from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path

_seen: set[tuple] = set()

# After this many errors in a row, all within a second, the source is removed. A watch on a
# descriptor that stays readable would otherwise be called again at once, for ever.
SPIN = 50


def report(what: str) -> None:
    """Write the current exception to stderr, the widget's log, the first time that it occurs."""
    kind, err, tb = sys.exc_info()
    frames = traceback.extract_tb(tb)
    where = (frames[-1].filename, frames[-1].lineno) if frames else ("", 0)
    key = (what, kind, str(err)[:200], where)
    if key in _seen:
        return
    _seen.add(key)
    name = Path(sys.argv[0]).stem or "widget"
    print(f"{name}: {what}: kept going after an error (shown once):\n{traceback.format_exc()}",
          file=sys.stderr, end="", flush=True)


def keep(fn, what: str | None = None):
    """Return fn as a GLib callback that stays after an error.

    Its result is passed on, and None counts as True. `lambda: (f(), True)[1]` becomes `keep(f)`.
    """
    what = what or getattr(fn, "__qualname__", None) or repr(fn)
    errors = [0, 0.0]                    # how many in a row, and the time of the first

    def call(*args):
        try:
            res = fn(*args)
        except Exception:
            report(what)
            now = time.monotonic()
            if errors[0] == 0 or now - errors[1] > 1:
                errors[:] = [0, now]
            errors[0] += 1
            if errors[0] >= SPIN:
                print(f"{Path(sys.argv[0]).stem}: {what}: failing every time: let go", file=sys.stderr, flush=True)
                return False
            return True
        errors[0] = 0
        return True if res is None else res
    return call
