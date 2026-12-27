"""The frames' beat against a screen's refreshes (widgets/wall/pace.py).

The made-up panel has 240 Hz and really runs at 239.995.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets" / "wall"))
from pace import Pace, Spare  # noqa: E402

REAL = 1 / 239.995


def play(pace: Pace, start: float, secs: float, fps: float = 60.0, needs: float = 0.0062, told: int = 15, jump: float = 0.0):
    """Return the percentage of frames that lasted 1/fps, and the mean time of a frame.

    The percentage counts the last half of the frames. A frame reaches the screen at the first
    refresh `needs` s (give or take 0.4 ms) after it was begun. `pace` hears when every `told`th
    frame was shown.
    """
    rnd, due, shown, gaps = random.Random(1), start, [], []
    for i in range(int(secs * fps)):
        ready = due + needs + rnd.uniform(-0.0004, 0.0004)
        at = (ready // REAL + 1) * REAL
        shown.append(at)
        if i % told == 0:
            pace.saw(due, at + jump * rnd.choice((0, 1, -2)))
        due = pace.after(due, fps)
    gaps = [round((b - a) / REAL) for a, b in zip(shown, shown[1:])][len(shown) // 2:]
    return 100 * gaps.count(round(1 / fps / REAL)) / len(gaps), (shown[-1] - shown[0]) / (len(shown) - 1)


def draw(spare: Spare, what: str, frame: float, secs: int, start: int = 0, used: float = 0.0, loads: float = 0.0) -> tuple[int, float]:
    """Look once a second while each frame takes `frame` s of a processor. Return the time and what was used."""
    used += loads
    for now in range(start, start + secs):
        spare.look(float(now), used, what)
        used += frame * spare.fps
    return start + secs, used


def test_what_the_processor_can_spare() -> None:
    """Without a graphics driver, the rate is one that leaves four fifths of the processors, and goes down once."""
    for processors, frame, want in ((24, 0.023, 30), (8, 0.043, 30), (2, 0.023, 15), (2, 0.035, 10), (2, 0.07, 5), (1, 1.0, 5)):
        spare = Spare(processors)
        at, used = draw(spare, "rain", frame, 6, loads=3.0)
        assert spare.fps == want, (processors, frame, spare.fps)
        at, used = draw(spare, "rain", frame, 30, at, used)
        assert spare.fps == want, ("it goes on down", processors, frame, spare.fps)
        draw(spare, "signal", 0.001, 10, at, used, loads=9.0)
        assert spare.fps == 30, "another scene costs less"


def test_even() -> None:
    """The beat finds a place where every frame lasts four refreshes, wherever the first one falls.

    It stays there for longer than the two clocks need to slide past each other.
    """
    for k in range(8):
        p = Pace()
        p.screen(240.0)
        even, beat = play(p, 100.0 + k * REAL / 8, 500, jump=1.0 if k % 2 else 0.0)
        assert even > 99.5, (k, even, p.moves)
        assert abs(beat * 60 - 1) < 1e-4, beat


def test_clock_alone() -> None:
    """Without the beat, the same frames come unevenly while the clocks slide past each other."""
    plain = Pace()
    assert min(play(plain, 100.0 + k * REAL / 8, 20)[0] for k in range(8)) < 80
    assert plain.at is None and plain.beat(60) == 1 / 60


def test_no_word() -> None:
    p = Pace()
    p.screen(240.0)
    assert p.after(5.0, 60) == 5.0 + p.beat(60) and abs(p.beat(60) - 1 / 60) < 1e-12
    rnd = random.Random(2)
    for i in range(400):                                    # a variable refresh rate: no two agree for long
        p.saw(i / 60, i / 60 + rnd.uniform(0.004, 0.012))
        assert abs(p.after(i / 60, 60) - (i + 1) / 60) <= Pace.STEP + 1e-9


def test_never_even() -> None:
    """No place is good on this screen, for a day. The beat keeps trying, one move a minute."""
    p = Pace()
    p.screen(240.0)
    n = 0
    for i in range(1500):
        for k in range(12):
            t = 100.0 + i * 61.0 + k / 60
            p.saw(t, (t // REAL + 2 + k % 3) * REAL)
        n = max(n, p.moves)
        assert 0.0 <= p.after(t, 60) - t < 0.02
    assert n > 1024, n


def test_other_rates() -> None:
    p = Pace()
    p.screen(144.0)
    assert not p.whole(60) and p.beat(60) == 1 / 60         # 2.4 refreshes: the clock's own beat
    p.screen(59.94)
    assert p.whole(60) == 1 and p.beat(60) == 1 / 59.94     # as the screen: none is dropped every 17 s
    p.screen(240.0)
    assert p.whole(30) == 8 and p.whole(2) == 120
    p.screen(0.0)
    assert p.beat(60) == 1 / 60
    p.saw(1.0, 1.01)
    assert p.after(1.0, 60) == 1.0 + 1 / 60


if __name__ == "__main__":
    for f in [v for k, v in dict(globals()).items() if k.startswith("test_")]:
        f()
        print("ok", f.__name__)
