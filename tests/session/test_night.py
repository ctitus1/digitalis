# long, covers: lib/digitalis/night.py lib/digitalis/watch.py
"""Night light in a real session: the watch holds the screens' colours while it is on, and lets go after."""
import sys

from _rig import REPO, Session, check, done, enter, until

enter(__file__)
sys.path[:0] = [str(REPO / "lib"), str(REPO / "widgets")]
from digitalis.night import Colours  # noqa: E402

s = Session()


def free() -> bool:
    """Whether another program could set the colours. Hyprland gives them to one at a time.

    So this keeps the watch out for a moment, too: ask seldom.
    """
    try:
        Colours().close()
    except OSError:
        return False
    return True


check("nobody holds the colours at first", free())
s.dg_run("night", "on")
check("on: the watch holds them", until(lambda: not free(), 15, 0.5))
s.plug("DP-7")
s.unplug("DP-7")
check("a screen came and went: it still does", until(lambda: not free(), 15, 0.5))
s.dg_run("night", "off")
check("off: they are free once it has faded", until(free, 15, 0.5))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
