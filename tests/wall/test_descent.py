#!/usr/bin/env python3
"""The way down of the scene Descent: hours of it, without GL."""
from __future__ import annotations

import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "widgets" / "wall"), str(REPO / "widgets")]

import descent  # noqa: E402

SILENCE = {"music": 0.0, "ages": [9.0] * 4, "amps": [0.0] * 4}


def seen(world: descent.Descent, aspect: float) -> tuple[float, float]:
    """Return where the rider is on the screen, from -1 to 1, if the land lay flat on its slope."""
    v = world.view(aspect)
    x, z = v["trail"][:2]
    y = -descent.FALL * 330.0 * (1.0 - math.exp(-z / 330.0)) - v["eye"]
    c = [sum(v["mvp"][r * 4 + i] * k for i, k in enumerate((x, y, z, 1.0))) for r in range(4)]
    return c[0] / c[3], c[1] / c[3]


def test_the_rider_stays_on_every_screen():
    for t in range(0, 6 * 3600, 7):
        world = descent.Descent(float(t))
        for aspect in (9 / 16, 0.625, 1.6, 16 / 9, 21 / 9, 32 / 9):
            x, y = seen(world, aspect)
            assert abs(x) < 0.96 and -0.75 < y < -0.3, (t, aspect, x, y)


def test_the_trace_is_the_way_he_came():
    world = descent.Descent(500.0)
    for _ in range(600):
        world.step(1 / 60, SILENCE, 0.0)
    want = [world.place((world.at - i) * descent.TRAIL_M)[:3] for i in range(descent.TRAIL)]
    assert world.trail == want
    rider = world.place(world.z + world.lead())
    assert 0.0 <= rider[1] - world.trail[0][1] <= descent.TRAIL_M


def test_a_long_frame_moves_on_and_no_more():
    world = descent.Descent(500.0)
    before = world.z
    world.step(2.0, SILENCE, 0.0)
    assert 15.0 < world.z - before < 25.0 and len(world.trail) == descent.TRAIL


def test_every_limb_has_its_capsule():
    bones, board = descent.Descent(80.0).bones(2000.0)
    assert len(bones) == 8 * len(descent.LIMBS) and len(board) == 6
    ups = bones[1::4]
    assert -0.6 < min(ups) and 1.0 < max(ups) < 1.6, (min(ups), max(ups))


for name, fn in list(globals().items()):
    if name.startswith("test_"):
        fn()
print("ok")
