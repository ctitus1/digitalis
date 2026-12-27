"""The arrangement of the screens: no overlap, no gap, whatever is dropped wherever."""
from __future__ import annotations

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets"))
from _sandbox import run
from common import arrange as A


def sound(rects: dict) -> bool:
    rs = list(rects.values())
    if any(A.overlap(a, b) for i, a in enumerate(rs) for b in rs[i + 1:]):
        return False
    seen, todo = {0}, [0]
    while todo:
        i = todo.pop()
        for j in range(len(rs)):
            if j not in seen and A.touch(rs[i], rs[j]):
                seen.add(j)
                todo.append(j)
    return len(seen) == len(rs) and min(r[0] for r in rs) == 0 == min(r[1] for r in rs)


def test_sizes() -> None:
    assert A.size({"res": "2560x1600@240", "scale": "1.25"}) == (2048, 1280)
    assert A.size({"res": "3840x2160@60", "scale": "1.5", "turn": 1}) == (1440, 2560)
    assert A.size({"res": "preferred"}) == (1920, 1080) and A.mode("highrr") == (0, 0, 0.0)
    assert "1.25" in A.scales("2560x1600@240") and "1.5" not in A.scales("2560x1600"), "1706.7 px is no width"
    assert "1.5" in A.scales("3840x2160") and A.scales("1366x768") == ["1", "2"]
    assert A.scales("2560x1600") == ["1", "1.25", "1.6", "2", "2.5"], A.scales("2560x1600")
    assert A.scales("3840x2160") == ["1", "1.25", "1.5", "2", "2.5", "3"]
    for res in ("1920x1080", "2560x1440", "3840x2160", "2560x1600", "3440x1440", "1280x720"):
        for s in A.scales(res):
            w, h, _hz = A.mode(res)
            assert (w / A.exact(s)).is_integer() or abs(w / A.exact(s) - round(w / A.exact(s))) < 1e-6, (res, s)


def test_a_drop_goes_to_the_nearest_edge() -> None:
    panel = (0, 0, 2048, 1280)
    assert A.snap((2100, 20, 1920, 1080), [panel]) == (2048, 20, 1920, 1080)
    assert A.snap((2100, 20, 1920, 1080), [panel], pull=40) == (2048, 0, 1920, 1080), "level with the top"
    assert A.snap((70, -1000, 1920, 1080), [panel], pull=50) == (64, -1080, 1920, 1080), "above, in the middle"
    assert A.snap((500, 300, 800, 600), []) == (0, 0, 800, 600)
    middle = A.snap((1900, 100, 1920, 1080), [panel, (2048, 0, 1920, 1080)])
    assert not any(A.overlap(middle, o) for o in (panel, (2048, 0, 1920, 1080)))


def test_whatever_comes_it_is_sound() -> None:
    rnd = random.Random(7)
    sizes = [(2048, 1280), (1920, 1080), (1080, 1920), (3840, 2160), (640, 360), (1366, 768)]
    for _ in range(1500):
        n = rnd.randint(1, 6)
        rects = {str(i): (rnd.randint(-5000, 5000), rnd.randint(-5000, 5000), *rnd.choice(sizes)) for i in range(n)}
        done = A.settle(rects)
        assert sound(done), (rects, done)
        assert A.settle(done) == done, "what is right stays"
        k = str(rnd.randrange(n))
        moved = dict(done)
        moved[k] = A.snap((rnd.randint(-5000, 5000), rnd.randint(-5000, 5000), *done[k][2:]), [r for i, r in done.items() if i != k], pull=80)
        assert not any(A.overlap(moved[k], r) for i, r in moved.items() if i != k)
        assert sound(A.settle(moved, k))


def test_screens_without_a_place_and_mirrors() -> None:
    got = A.arrange({"a": {"as": "extend", "res": "2560x1600", "scale": "1.25", "at": "0x0"}, "b": {"as": "", "res": "1920x1080"},
                     "c": {"as": "mirror:a", "res": "1920x1080"}, "d": {"as": "off"}})
    assert got == {"a": (0, 0, 2048, 1280), "b": (2048, 0, 1920, 1080)}
    # one gets a larger scale: its neighbour follows, with no gap
    got = A.arrange({"a": {"as": "extend", "res": "2560x1600", "scale": "2", "at": "0x0"}, "b": {"as": "extend", "res": "1920x1080", "at": "2048x0"}})
    assert got["b"][:2] == (1280, 0)
    assert A.arrange({}) == {}


run(globals())
