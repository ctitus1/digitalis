#!/usr/bin/env python3
"""Field's state: calm on a hard beat, sound after days, storms in silence and on a kick. No GL."""
from __future__ import annotations

import math
import sys
from pathlib import Path

WALL = Path(__file__).resolve().parents[2] / "widgets" / "wall"
sys.path[:0] = [str(WALL), str(WALL.parent)]
import field  # noqa: E402

SILENCE = {"music": 0.0, "bass": 0.0, "ages": [99.0] * 4, "amps": [0.0] * 4}


def beat(t: float) -> dict:
    age = t % 0.5
    return {"music": 1.0, "bass": 0.5 + 0.4 * math.exp(-age * 9), "ages": [99.0] * 3 + [age], "amps": [0.0] * 3 + [0.9]}


def test_nose() -> None:
    f = field.Field(100.0)
    before = None
    for i in range(1200):
        f.step(1 / 60, beat(i / 60), 0.6)
        assert before is None or abs(f.nose - before) < 0.06, "the nose jumps"
        assert len(f.gusts) <= field.GUSTS
        before = f.nose


def test_days() -> None:
    f = field.Field(0.0)
    storms = 0
    for _ in range(200_000):
        f.step(1.0, SILENCE, 0.1)
        storms += f.storm < 1.0
        assert all(0.0 <= c < field.PASSES for c in f.clocks) and 0.0 <= f.dots < 1.0
        assert 3.5 < f.nose < 5.0
    assert 200_000 / 70 < storms < 200_000 / 30, storms


def test_storm_waits_for_a_kick() -> None:
    f = field.Field(0.0)
    f.quiet = 0.1
    for i in range(6, 29):                      # between two kicks
        f.step(1 / 60, beat(i / 60), 0.6)
        assert i == 6 or f.storm > 1.0, "a storm off the beat"
    for i in range(29, 32):
        f.step(1 / 60, beat(i / 60), 0.6)
    assert f.storm < 0.1, "no storm on the kick"


if __name__ == "__main__":
    for f in [v for k, v in dict(globals()).items() if k.startswith("test_")]:
        f()
        print("ok", f.__name__)
