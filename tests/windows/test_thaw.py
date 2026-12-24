"""thaw's loop over workspace switches, with Hyprland and the X window made up."""
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "widgets" / "thaw"))
_run = tempfile.TemporaryDirectory()
os.environ["XDG_RUNTIME_DIR"] = _run.name                 # its PID file: never the session's
import thaw  # noqa: E402


def rounds(switches_in_a_row: int) -> int:
    """How often it looks again when a switch comes during each of so many wake-ups."""
    done, bursts = [], [[b"workspacev2>>3,3"]]

    class Events:
        def lines(self, _timeout):
            if bursts:
                return bursts.pop()
            raise thaw.HyprlandGone("the end of the test")
    thaw.Events, thaw.hyprland_version, thaw.log = Events, lambda: (0, 53, 3), lambda _m: None
    thaw.Pulse.open = lambda self: True
    thaw.thaw = lambda *_a: (done.append(1), len(done) <= switches_in_a_row)[1]
    thaw.main()
    return len(done)


if __name__ == "__main__":
    for n in (0, 1, 4, 12):
        assert rounds(n) == n + 1, f"{n} switches during wake-ups: only {rounds(n)} looks; the last terminal stays frozen"
