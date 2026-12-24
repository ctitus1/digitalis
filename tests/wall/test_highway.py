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
    assert (H.SIGHT - H.NEAR) % H.GAP == 0 and H.PERIOD % H.GAP == 0      # a line that stands still is there after a PERIOD too


def test_the_lines_cover_the_view() -> None:
    """Nowhere along the road does a scan line end inside a 16:10 screen."""
    wide = H.HALF * (1.0 - 4 / H.ACROSS)                    # a piece or two short, as across() rounds
    for z in range(0, int(H.PERIOD), 60):
        v = H.View(float(z), float(z), z * 0.7, 1.6)
        for rel in (60.0, 150.0, H.SIGHT):
            (x, bend), (y, _climb) = H.wave(H.BENDS, z + rel), H.wave(H.CLIMBS, z + rel)
            mid, n = v.seen[0] + v.aside * (rel - v.seen[2]) - (x - v.at[0]), (1.0 + bend * bend) ** -0.5
            for end in (mid - wide, mid + wide):
                out = max(abs(end) - 26.0, 0.0)             # as place() does it
                near = (1 if end > 0 else -1) * (26.0 + 20.0 * out / (20.0 + out)) if out else end
                at = (x + n * near + end - near - v.at[0], y - v.at[1], rel - bend * n * near, 1.0)
                across, deep = (sum(v.mvp[i + k] * at[k] for k in range(4)) for i in (0, 12))
                assert deep <= 0.0 or abs(across) >= deep, (z, rel, across / deep)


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
