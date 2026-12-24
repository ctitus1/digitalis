"""media.Reel without GL.

It covers lengths (seconds, one play, N plays, a rig's programme), and time that counts only while
it is seen. A shuffle plays every item once before any again. Also a cycling item's looks, a cut
that waits for a kick (at most 2 s) while music plays, next and prev, the transition of each switch,
and the place kept across a restart and an edit. Run as `python3 tests/wall/test_reel.py`. Exit 0 is
a pass.
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "widgets" / "wall"))
sys.path.insert(0, str(ROOT / "widgets"))
os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
import media  # noqa: E402

RUN = Path(tempfile.mkdtemp(prefix="dg-reel-"))
atexit.register(shutil.rmtree, RUN, True)


class Clip:
    info = {"duration": 10.0}


class Rig:
    period = 55.0


def reel(**kw) -> dict:
    return {"name": "Test", "order": "loop", "transition": "cut", "on_kick": False, "items": [
        {"kind": "scene", "scene": "lidar", "dur": 4},
        {"kind": "feed", "clip": "a", "look": "glyph", "dur": "2x", "transition": "slant"},
        {"kind": "mesh", "model": "bunny", "look": "scan", "dur": "rig"},
        {"kind": "feed", "clip": "b", "look": "cycle", "looks": ["grade", "dither", "thermal"], "every": 3,
         "dur": "clip"}], **kw}


def test_lengths_and_time() -> None:
    r = media.Reel("t", reel(), RUN)
    assert (r.index, r.scene(), r.length()) == (0, "lidar", 4.0)
    assert r.advance(3.0, False) == "" and r.t == 0.0, "time ran while unseen"
    assert r.advance(3.9, True) == "" and r.advance(0.2, True) == "switch"
    assert (r.index, r.scene(), r.trans) == (1, "feed", ("slant", 0.7))
    assert r.length(Clip()) == 20.0 and r.item() == {"kind": "feed", "clip": "a", "look": "glyph"}
    r.step(1)
    assert r.length(Rig()) == 55.0 and r.length() == 60.0 and r.trans == ("cut", 0.0)
    r.step(1)
    assert r.length(Clip()) == 10.0
    looks = []
    for _ in range(9):                          # the tenth second ends the item: one play
        r.advance(1.0, True, Clip())
        looks.append(r.item()["look"])
    assert looks[:9] == ["grade", "grade", "dither", "dither", "dither", "thermal", "thermal", "thermal", "grade"], looks
    print("ok lengths, time while seen, transitions, cycling looks")


def test_kick_wait() -> None:
    r = media.Reel("k", reel(on_kick=True), RUN)
    r.advance(4.0, True, music=True)
    assert r.index == 0 and r.advance(1.0, True, music=True) == "", "cut without a kick"
    assert r.advance(0.1, True, music=True, kick=True) == "switch", "the kick didn't cut"
    r2 = media.Reel("k2", reel(on_kick=True), RUN)
    r2.advance(4.0, True, music=True)
    r2.advance(1.5, True, music=True)
    assert r2.advance(0.6, True, music=True) == "switch", "waited past 2 s"
    r3 = media.Reel("k3", reel(on_kick=True), RUN)
    assert r3.advance(4.1, True, music=False) == "switch", "waited for a kick in silence"
    print("ok on_kick: waits up to 2 s while music plays, not in silence")


def test_shuffle() -> None:
    items = [{"kind": "scene", "scene": s, "dur": 1} for s in ("lidar", "highway", "rain", "soundbar", "signal")]
    r = media.Reel("s", {"order": "shuffle", "items": items}, RUN)
    seen = [r.index]
    n = len(items)
    for _ in range(4 * n):
        r.step(1)
        seen.append(r.index)
    for k in range(1, len(seen) - n + 1, n):    # each round, after the first item
        assert sorted(seen[k:k + n]) == list(range(n)), seen
    assert all(a != b for a, b in zip(seen, seen[1:])), f"an item twice in a row: {seen}"
    print("ok shuffle: every item once a round, never twice in a row")


def test_place_kept() -> None:
    r = media.Reel("p", reel(), RUN)
    r.step(1)
    r.advance(1.5, True, Clip())
    r.save()
    again = media.Reel("p", reel(), RUN)
    assert (again.index, round(again.t, 2)) == (1, 1.5), (again.index, again.t)
    other = media.Reel("q", reel(), RUN)
    assert other.index == 0, "another reel took this one's place"
    r.step(-1)
    assert r.index == 0
    print("ok place kept across a restart; prev")


def test_edited_while_it_plays() -> None:
    a, b, c = ({"kind": "feed", "clip": x, "look": "grade", "dur": 60} for x in "abc")

    def edited(was: list, at: int, now: list, **kw) -> tuple:
        old = media.Reel("e", reel(items=was, **kw), RUN)
        old.index, old.t, old.look_i, old.queue = at, 50.0, 5, [0, 1]
        new = media.Reel("e", reel(items=now, **kw), RUN)
        new.go_on(old)
        return new.raw()["clip"], new.index, new.t, new.look_i, new.queue
    assert edited([a, b, c], 1, [b, c]) == ("b", 0, 50.0, 5, []), "one before it was removed"
    assert edited([b, c], 0, [a, b, c]) == ("b", 1, 50.0, 5, []), "one was put before it"
    assert edited([a, b, c], 2, [c, a, b]) == ("c", 0, 50.0, 5, []), "it was moved"
    assert edited([a, b, c], 1, [a, c]) == ("c", 1, 0.0, 0, []), "it was removed: the next, from its start"
    assert edited([a, b, c], 2, [a, b]) == ("a", 0, 0.0, 0, []), "it was removed at the end: the first"
    assert edited([a, b], 1, [c, a, {**b, "dur": 90, "look": "glyph"}]) == ("b", 2, 50.0, 5, []), "its length was changed"
    assert edited([a, b, a, c, a], 2, [a, a, b, a, c, a])[1] in (1, 3), "the nearest of several alike"
    assert edited([a, b], 1, [a, b]) == ("b", 1, 50.0, 5, [0, 1]), "only its name or transition"
    print("ok edited while it plays: the item on show plays on")


def test_names_not_ids() -> None:
    """The corner tag and the notification give the name of an item that can't play, not its id."""
    from types import SimpleNamespace
    m = SimpleNamespace(clean={"clip": "bad-one"}, title="Holiday")
    say = lambda why: media.MediaState._by_name(m, why)     # noqa: E731
    assert say("The decoder keeps stopping on bad-one.") == "The decoder keeps stopping on Holiday."
    assert say("no clip called bad-one-2") == "no clip called bad-one-2"


def test_any_switch_turns() -> None:
    from types import SimpleNamespace
    turns = lambda t, *own: media.Reel.turns(SimpleNamespace(transition=t, items=[{"transition": x} if x else {} for x in own]))  # noqa: E731
    assert turns("fade", None) and turns("cut", None, "slant") and not turns("cut", None) and not turns("fade", "cut")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
