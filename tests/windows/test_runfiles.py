"""The resident processes without GTK clean up as the widgets do (widgets/common/runfiles.py).

One that can't be reached doesn't stay.
"""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "widgets"), str(REPO / "widgets" / "thaw")]
_run = tempfile.TemporaryDirectory()
os.environ["XDG_RUNTIME_DIR"] = _run.name                 # before they look: never the session's
RUN = Path(_run.name) / "digitalis"
import thaw  # noqa: E402
from common import modal  # noqa: E402


def leaves(name: str, whole_life) -> None:
    """The next one starts between its look at whose the pid file is and the removal."""
    f, unlink = RUN / f"{name}.pid", Path.unlink
    code = ("import sys, os; sys.path.insert(0, sys.argv[1]); from common import runfiles as r; "
            "r.write_pid(sys.argv[2])")
    after: list = []

    def slow(self, *a, **k):
        if not after:
            after.append(threading.Thread(target=subprocess.run, args=([sys.executable, "-c", code, str(REPO / "widgets"), name],)))
            after[0].start()
            time.sleep(0.3)
        unlink(self, *a, **k)
    Path.unlink = slow
    try:
        whole_life()
    finally:
        Path.unlink = unlink
    after[0].join(5)
    assert f.exists() and f.read_text() != str(os.getpid()), f"{name} took the next one's pid file along"


def main() -> None:
    class Gone:
        def lines(self, _timeout):
            raise thaw.HyprlandGone("the end of the test")
    thaw.Events, thaw.hyprland_version, thaw.log = Gone, lambda: (0, 53, 3), lambda _m: None
    thaw.Pulse.open = lambda self: True
    leaves("thaw", thaw.main)
    modal._follow, modal._hypr.gone = lambda _again: None, lambda: True
    leaves("modal", modal.watch)
    # no socket to be had (a folder in its place): it ends, and says why
    (RUN / "w.sock" / "x").mkdir(parents=True)
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from common import runfiles as r; "
                        "from pathlib import Path; r.write_pid('w'); r.listen(Path(sys.argv[2])); print('stays')",
                        str(REPO / "widgets"), str(RUN / "w.sock")], capture_output=True, text=True, timeout=10)
    assert r.returncode == 1 and not r.stdout and "no socket" in r.stderr, r


if __name__ == "__main__":
    main()
