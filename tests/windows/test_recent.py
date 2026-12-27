"""Alt+Tab by last use, and fullscreen that comes back, on a real Hyprland of its own (nest.py).

About 5 s; skipped where it can't run.
"""
import sys

from nest import Nest, Unavailable


def main() -> None:
    with Nest() as n:
        n.screen("A", "1920x1080@60,0x0,1")
        n.start("widgets/zones/zones.py")
        assert n.wait((n.rundir / "zones.sock").exists, 10), f"no zones: {n.tail()}"
        assert n.wait(n.followed, 10), f"zones doesn't follow the events: {n.tail()}"

        def front() -> str:
            return (n.ask("activewindow") or {}).get("address", "")

        def full(addr: str) -> int:
            return next((k["fullscreen"] for k in n.ask("clients") or [] if k["address"] == addr), -1)

        def opened() -> tuple:
            was = {k["address"] for k in n.ask("clients") or []}
            p = n.start("tests/windows/win.py")
            assert n.wait(lambda: front() and front() not in was, 10), f"no window: {n.tail()}"
            return p, front()

        def tab(times: int = 1, way: str = "next") -> str:
            """Hold Alt, tap Tab so often, and let go."""
            for _ in range(times):
                was = front()
                n.dispatch(f"event digitalis:switch {way}")
                assert n.wait(lambda was=was: front() != was, 3), f"Alt+Tab did nothing: {n.tail()}"
            n.dispatch("event digitalis:alt-up")
            return front()
        a, b, c = (opened()[1] for _ in range(3))
        assert tab() == b and tab() == c, "a second tap leads back"
        assert tab(2) == a, "held, it goes on to the one before"
        assert tab() == c and tab() == a, "and the windows passed on the way don't count as used"
        assert tab(1, "prev") == b, "the other way round it begins with the one unused for longest"

        # b loses fullscreen to another window, and gets it back
        n.dispatch("fullscreen 0")
        assert n.wait(lambda: full(b) == 2, 3)
        assert tab() == a and full(b) == 0
        assert tab() == b and n.wait(lambda: full(b) == 2, 3), "back with Alt+Tab"
        p, d = opened()
        assert full(b) == 0
        p.terminate()
        assert n.wait(lambda: front() == b and full(b) == 2, 3), "the window in between closed"
        # out of it on purpose: it stays so
        n.dispatch("fullscreen 0")
        assert n.wait(lambda: full(b) == 0, 3)
        assert tab() != b and tab() == b
        n.dispatch("event digitalis:none")
        assert not n.wait(lambda: full(b), 0.3), "it was taken out of fullscreen on purpose"

        # other workspaces and the scratchpad come after this one, and only once Alt is let go
        def lets_go(times: int) -> str:
            was = front()
            for _ in range(times):
                n.dispatch("event digitalis:switch next")
            n.dispatch("event digitalis:alt-up")
            n.wait(lambda: front() != was, 3)
            return front()

        def shows() -> tuple:
            m = next(m for m in n.ask("monitors") if m["focused"])
            return m["activeWorkspace"]["id"], m["specialWorkspace"]["name"]
        home = shows()[0]
        n.dispatch("workspace 8")
        assert n.wait(lambda: not front(), 3)
        e, f = (opened()[1] for _ in range(2))
        last = f
        assert tab() == e and shows()[0] == 8, "this workspace comes first"
        n.dispatch("event digitalis:switch next")
        assert n.wait(lambda: front() == last, 3)
        n.dispatch("event digitalis:switch next")
        assert not n.wait(lambda: shows()[0] != 8, 0.3), "a window elsewhere isn't shown while Alt is held"
        n.dispatch("event digitalis:alt-up")
        assert n.wait(lambda: shows()[0] == home, 3), "and it is when Alt is let go"
        there = front()
        assert lets_go(1) == e and shows()[0] == 8, "one tap leads back to where Alt was pressed"
        assert lets_go(1) == there and shows()[0] == home, "and another one there again"
        n.dispatch("workspace 9")
        assert n.wait(lambda: not front(), 3)
        assert lets_go(1) == there, "from an empty workspace to the window used last"
        n.dispatch(f"movetoworkspacesilent special:scratch,address:{e}")
        n.dispatch(f"movetoworkspacesilent special:scratch,address:{f}")
        n.dispatch("workspace 9")
        assert n.wait(lambda: not front(), 3)
        g = opened()[1]
        assert lets_go(2) == e and n.wait(lambda: shows() == (9, "special:scratch"), 3), "the scratchpad opens for a window on it"
        assert lets_go(1) == g and n.wait(lambda: shows() == (9, ""), 3), "and closes behind it"
        n.dispatch(f"movetoworkspacesilent special:term,address:{e}")
        assert all(lets_go(i) != e for i in range(1, 7)), "the drop-down has its own key"


if __name__ == "__main__":
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
