"""What the brightness keys, the idle dim and the way back from it share, in the runtime folder.

    brightness.lock    held around each change
    brightness.saved   the level from before the dim (claim_saved)
    brightness.woke    the time of the last input (woken_now)

The keys go to widgets/osd, and all else to lib/digitalis/brightness.py.
"""
from __future__ import annotations

import contextlib
import os
import time

from .env import runtime_dir

RUN = runtime_dir()
LOCK, SAVED, WOKE = RUN / "brightness.lock", RUN / "brightness.saved", RUN / "brightness.woke"


def step(cur: float, want: str) -> int:
    """Return the level that "up" or "down" leads to from `cur` %: 1 % below 10 %, 5 % above, never under 1 %."""
    by = 1.0 if cur < 10 or (want == "down" and cur <= 10.5) else 5.0
    return round(max(1.0, min(100.0, cur + by if want == "up" else cur - by)))


def claim_saved() -> float | None:
    """Take the level that the idle dim has saved, or return None if there is none.

    Several processes react to the same input: a brightness key and hypridle's restore. The rename
    lets only one of them have the level. A key then steps from it, and the restore has nothing to
    put back. The caller holds brightness.lock.
    """
    mine = SAVED.with_name(f"{SAVED.name}.{os.getpid()}")
    try:
        os.rename(SAVED, mine)
    except OSError:
        return None
    try:
        return float(mine.read_text())
    except (OSError, ValueError):
        return None
    finally:
        mine.unlink(missing_ok=True)


def woken_now() -> None:
    """Note that there was input, so that a dim that has started before stops."""
    with contextlib.suppress(OSError):
        WOKE.write_text(f"{time.clock_gettime(time.CLOCK_BOOTTIME):.3f}")
