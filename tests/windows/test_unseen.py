"""Steam's window hears that it can't be seen, and that it can again (lib/digitalis/unseen.py)."""
import contextlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "lib"), str(REPO / "widgets"), str(REPO / "tests" / "windows")]
os.environ["DIGITALIS_REPO"] = str(REPO)
from digitalis import unseen  # noqa: E402
from common import x11  # noqa: E402
from nest import Nest, Unavailable  # noqa: E402
from test_xpopup import APP  # noqa: E402


def test_what_is_in_view() -> None:
    mons = [{"activeWorkspace": {"id": 1}, "specialWorkspace": {"id": 0}}, {"activeWorkspace": {"id": 4}, "specialWorkspace": {"id": -98}}]

    def seen(ws: int, *others: dict, **k) -> bool:
        c = {"workspace": {"id": ws}, "mapped": True, **k}
        return bool(unseen.in_view(c, [c, *others], mons))
    game = {"workspace": {"id": 1}, "fullscreen": 2}
    assert seen(1) and seen(4) and seen(-98) and seen(7, pinned=True)
    assert not seen(7) and not seen(1, hidden=True)
    assert not seen(1, game) and seen(4, game) and seen(1, game, overFullscreen=True)
    assert seen(1, {"workspace": {"id": 1}, "fullscreen": 1})        # maximised: gaps and the bar still show


def test_back_at_another_size() -> None:
    """A window is reported as visible again at its new size.

    Hyprland lists that size before the X server has it.
    """
    c = {"address": "0x1", "class": "steam", "title": "Steam", "xwayland": True, "mapped": True, "size": [1000, 1200],
         "workspace": {"id": 2}}
    state: dict[int, bool] = {}
    on = [1]
    real = unseen.hypr.answers, x11.windows, x11.set_hidden
    unseen.hypr.answers = lambda *_a, **_k: ([dict(c)], [{"activeWorkspace": {"id": on[0]}, "specialWorkspace": {"id": 0}}])
    x11.windows = lambda: [x11.XWin(9, "steam", "Steam", (1250, 1500), False)]
    x11.set_hidden = lambda ids, hidden: state.update(dict.fromkeys(ids, hidden))
    try:
        watch = unseen.Unseen()
        watch.look(hide=True)
        assert state == {9: True}
        on[0], c["size"] = 2, [2000, 1200]
        watch.look()
        assert state == {9: False} and not watch.told, "came back at another size and stayed frozen"
    finally:
        unseen.hypr.answers, x11.windows, x11.set_hidden = real


def test_no_answer_is_asked_again() -> None:
    """Hyprland is too busy to answer as the window comes back. Without another look it would stay frozen."""
    c = {"address": "0x1", "class": "steam", "title": "Steam", "xwayland": True, "mapped": True, "size": [1000, 1200], "workspace": {"id": 2}}
    state, on, busy = {}, [1], [0]
    real = unseen.hypr.answers, unseen.hypr.gone, x11.windows, x11.set_hidden, unseen.AGAIN

    def answers(*_a, **_k):
        if busy[0]:
            busy[0] -= 1
            raise TimeoutError("timed out")
        return [dict(c)], [{"activeWorkspace": {"id": on[0]}, "specialWorkspace": {"id": 0}}]
    unseen.hypr.answers, unseen.hypr.gone, unseen.AGAIN = answers, lambda: False, 0.02
    x11.windows = lambda: [x11.XWin(9, "steam", "Steam", (1250, 1500), False)]
    x11.set_hidden = lambda ids, hidden: state.update(dict.fromkeys(ids, hidden))
    try:
        watch = unseen.Unseen()
        watch.hide()
        assert state == {9: True}
        on[0], busy[0] = 2, 2
        with contextlib.suppress(TimeoutError):
            watch.heard(b"workspacev2>>2,2")
        end = time.monotonic() + 3
        while state != {9: False} and time.monotonic() < end:
            time.sleep(0.01)
        assert state == {9: False}, "in view again and still told that it isn't"
    finally:
        if watch.timer:
            watch.timer.cancel()
        unseen.hypr.answers, unseen.hypr.gone, x11.windows, x11.set_hidden, unseen.AGAIN = real


def test_told_and_told_back() -> None:
    try:
        nest = Nest(plugins=False).__enter__()
    except Unavailable as e:
        print(f"skipped: {e}")
        return
    unseen.SETTLE = 0.2
    try:
        nest.screen("A", "2560x1600@60,0x0,1.25")
        os.environ.update({k: nest.env[k] for k in ("DISPLAY", "XDG_RUNTIME_DIR", "HYPRLAND_INSTANCE_SIGNATURE")})
        nest.run(sys.executable, "-c", APP)
        assert nest.wait(lambda: len(nest.ask("clients") or []) == 2, 15), nest.tail()
        window = next(w.id for w in x11.windows() if not w.popup)

        def hidden() -> bool:
            return "HIDDEN" in subprocess.run(["xprop", "-id", str(window), "_NET_WM_STATE"], capture_output=True, text=True).stdout
        x11.set_hidden([window], True)                               # as a watch that was killed would leave it
        assert hidden()
        watch = unseen.Unseen()
        threading.Thread(target=watch.run, daemon=True).start()
        assert nest.wait(lambda: not hidden(), 10), "still told so from before"
        here = nest.ask("activeworkspace")["id"]
        nest.dispatch(f"workspace {here + 1}")
        assert nest.wait(hidden, 10), "not told on another workspace"
        nest.dispatch(f"workspace {here}")
        assert nest.wait(lambda: not hidden(), 10), "not told that it is back"
        nest.dispatch(f"workspace {here + 1}")
        assert nest.wait(hidden, 10)
        watch.stop()
        assert not hidden(), "left told so by a watch that ended"
    finally:
        nest.__exit__()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
