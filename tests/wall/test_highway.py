#!/usr/bin/env python3
"""LiDAR · Highway without a screen: the road closes on itself, and its lines cover the view."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "widgets/wall"), str(REPO / "widgets")]
import citycar  # noqa: E402
import highway as H  # noqa: E402


def test_the_road_closes() -> None:
    for table in (H.BENDS, H.CLIMBS):
        for z in (0.0, 1234.5):
            assert all(abs(a - b) < 1e-6 for a, b in zip(H.wave(table, z), H.wave(table, z + H.PERIOD), strict=True)), (table, z)
    for a, b, step, _wide in H.RANGES:                      # a line that stands still is there after a PERIOD too
        assert (b - a) % step == 0 and H.PERIOD % step == 0, step


def test_the_lines_cover_the_view() -> None:
    """In nine places of ten along the road, no scan line ends inside a 16:10 screen."""
    places = range(0, int(H.PERIOD), 60)
    views = [H.View(float(z), float(z), z * 0.7, 1.6) for z in places]
    short = sum(any(0.5 * (v.edges[1] - v.edges[0]) * (b - v.seen[2]) > wide for _a, b, _step, wide in H.RANGES) for v in views)
    assert short <= 0.1 * len(views), f"{short} of {len(views)}"


def test_the_car_stays_in_the_picture() -> None:
    for aspect in (0.5, 9 / 16, 1.0, 1.6, 21 / 9):
        for z in range(0, int(H.PERIOD), 60):
            m = H.View(float(z), float(z), z * 0.7, aspect).car
            for x in (H.EGO_X - 1.0, H.EGO_X + 1.0):
                at = [sum(m[i * 4 + j] * v for j, v in enumerate((x, 0.7, H.REAR, 1.0))) for i in (0, 3)]
                assert abs(at[0] / at[1]) < 1.0, (aspect, z, at[0] / at[1])


def test_the_first_points_are_a_car() -> None:
    points = H.by_rank(citycar.Shape().points)
    ranks = points[7::8]
    assert list(ranks) == sorted(ranks)
    part = [points[i:i + 3] for i in range(0, 8 * (len(ranks) // 3), 8)]
    assert max(p[2] for p in part) - min(p[2] for p in part) > 4.4 and max(p[1] for p in part) > 1.3


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("test_highway: ok")
