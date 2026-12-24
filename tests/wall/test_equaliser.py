"""The bars and peaks of Rain · Equaliser (music.Meter), and its grid on screens of any shape.

Run as `python3 tests/wall/test_equaliser.py`.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "widgets" / "wall"), str(ROOT / "widgets")]

from music import Meter  # noqa: E402

DT = 1 / 60


def test_a_peak_holds_then_falls_and_lands() -> None:
    m = Meter(2)
    for _ in range(12):
        f = m.frame([1.0, 0.0], 1.0, DT)
    assert f["bar"][0] > 0.95 and f["bar"][1] < 0.1, f["bar"]       # up in 0.2 s, and that band alone
    peak = f["cap"][0]
    let_go = landed = None
    for i in range(240):
        f = m.frame([0.0, 0.0], 1.0, DT)
        if f["fall"][0] > 0 and let_go is None:
            let_go = i * DT
            assert f["cap"][0] == peak, "a peak moved while it held"
        if f["splash"][0] == 0.0 and landed is None:
            landed = i * DT
    assert let_go is not None and abs(let_go - Meter.HOLD) < 0.05, let_go
    assert landed is not None and let_go + 0.5 < landed < 2.5, landed
    assert f["cap"][0] < 0.1


def test_a_nervous_band_makes_a_calm_bar() -> None:
    m = Meter(1)
    was = m.frame([0.5], 1.0, DT)["bar"][0]
    for i in range(300):
        h = m.frame([0.5 + 0.3 * (-1) ** (i // 2)], 1.0, DT)["bar"][0]
        assert i < 30 or abs(h - was) < 0.02, (i, h - was)              # 20 px of 1600
        was = h


def test_silence_moves_slowly_and_lets_nothing_go() -> None:
    m = Meter(20)
    was = m.frame([0.0] * 20, 0.0, DT)["bar"]
    for i in range(1200):
        f = m.frame([0.0] * 20, 0.0, DT)
        assert max(f["fall"]) < 0 and max(f["bar"]) < 0.3
        assert i < 60 or max(abs(a - b) for a, b in zip(f["bar"], was, strict=True)) < 0.004
        was = f["bar"]
    assert max(was) - min(was) > 0.05, "no swell"


def test_the_bars_fit_every_screen() -> None:
    from scenes import GlyphGrid
    for w, h, px in ((2560, 1600, 1.25), (1920, 1080, 1.0), (1080, 1920, 1.0), (5120, 1440, 1.0), (3840, 2160, 2.0), (320, 200, 0.16)):
        g = GlyphGrid(w, h, px)
        wide = (20 * g.pitch - 1) * g.letter[0]
        assert 0.8 * w < wide <= w and g.left >= 0, (w, h, wide)
        assert g.ground + g.full < h and g.size[1] == g.land_row + 1


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
