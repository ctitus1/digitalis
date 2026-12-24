"""LiDAR · City in numbers, without a GPU: its rows of things, its camera's view of the car, and the car's shape.

Run as `python3 tests/wall/test_city.py`.
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "widgets" / d) for d in ("wall", ".")]

import city  # noqa: E402
import citycar  # noqa: E402

PLACES = [0.0, 3.3, 11.999, 12.0, 83.9, 5000.5, city.WRAP * city.LOT - 0.01, 9.9e6 + 0.7]


def number(first: float, i: int) -> int:
    return int(first + i) % city.WRAP


def test_rows_hold_still() -> None:
    """A thing keeps its number and its place on the road as the car drives on, over the wrap too."""
    for at in PLACES:
        for behind in (8.0, -100.0):
            a, b = city.row(at, 12.0, behind), city.row(at + 7.0, 12.0, behind)
            assert -behind - 12.0 < a[1] <= -behind + 1e-6, (at, behind, a)
            things = {number(a[0], i): a[1] + i * 12.0 + at for i in range(8)}
            again = {number(b[0], i): b[1] + i * 12.0 + at + 7.0 for i in range(8)}
            both = things.keys() & again.keys()
            assert len(both) >= 7 and all(abs(things[k] - again[k]) < 1e-3 for k in both), (at, things, again)


def test_scan_meets_the_street() -> None:
    """The scanner's rays number the parked cars and the lots as the rows do that draw them."""
    for at in PLACES:
        for first, spacing in zip(city.block(at), (city.PARKED, city.LOT), strict=True):
            n, z, _ = city.row(at, spacing, 8.0)
            for i in range(8):
                place = z + (i + 0.5) * spacing + at % city.BLOCK       # from the block's start, as the shader has it
                assert number(first, math.floor(place / spacing)) == number(n, i), (at, spacing, i)


def test_nothing_pops() -> None:
    """Each row reaches further than the scan does, and a building has all its points when a nearer row takes it over."""
    far = [(float(a), float(b)) for a, b in re.findall(r"s\.far = ([\d.]+) \+ ([\d.]+) \*", city.WORLD)]
    reach = {city.BACK: sum(far[0]), city.FACADE: sum(far[1])}
    built = {k: [r for r in city.ROWS if r[0] == k] for k in reach}
    for kind, most in reach.items():
        last = built[kind][-1]
        assert -last[2] - last[1] + last[4] // 2 * last[1] >= most, (kind, last, most)
    most, near, dist = (float(x) for x in re.search(
        r"back \? [\d.]+ : ([\d.]+), d = max\(s\.lo\.z \+ ([\d.]+).*?back \? [\d.]+ : ([\d.]+)\) / d", city.POINTS_VS, re.S).groups())
    rows = built[city.FACADE]
    for r, following in zip(rows, rows[1:], strict=False):
        assert -r[2] + r[4] // 2 * r[1] == -following[2], (r, following)        # no gap between two rows
    for _k, _s, behind, count, _n in rows:
        assert count >= most * min(1.0, dist / max(-behind - city.LOT + near, 24.0)) - 1, (behind, count)


def test_view() -> None:
    """The car stays whole in the picture, below its middle, on screens of any shape."""
    for w, h in ((2560, 1600), (1920, 1080), (3440, 1440), (1200, 1920)):
        for t in range(0, 4000, 37):
            _eye, _r, _u, _f, _th, mvp = city.view(float(t), w / h)
            x, y, bw, bh = city.CityGL.car_box(mvp, w, h)
            assert x > 0 and y > 0 and x + bw < w and y + bh < 0.5 * h and bw * bh < 0.25 * w * h, (w, h, t, (x, y, bw, bh))


def test_shape() -> None:
    """Every number of the car is finite, and it lies in the bounds that its box is worked out from."""
    s = citycar.Shape()
    for data, size in ((s.body, 7), (s.lines, 13), (s.points, 8)):
        assert len(data) % size == 0 and all(map(math.isfinite, data)), size
        for i in range(0, len(data), size):
            p = data[i:i + 3]
            assert all(abs(c) <= b + 1e-6 for c, b in zip(p, citycar.HALF, strict=True)) and p[1] >= 0.0, p


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name[5:].replace("_", " "))
