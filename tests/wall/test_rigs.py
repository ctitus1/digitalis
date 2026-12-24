"""rigs.py: every rig keeps the model in view, and CINEMA keeps each shot's subject central.

The matrices are right too. Pure Python. Run with pytest or as `python3 tests/wall/test_rigs.py`.
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets" / "wall"))
import rigs  # noqa: E402

ASPECTS = (16 / 10, 16 / 9, 21 / 9, 9 / 16)


def sphere(n: int = 400, r: float = 1.0):
    """n points spread evenly over a sphere of radius r (a Fibonacci lattice)."""
    g = math.pi * (3 - math.sqrt(5))
    for i in range(n):
        y = 1 - 2 * (i + 0.5) / n
        rr = math.sqrt(1 - y * y)
        yield (r * rr * math.cos(g * i), r * y, r * rr * math.sin(g * i))


def poi_sets():
    """Points of interest as meshbake makes them: 6 extremal ones on the surface, up to 6 inside."""
    rnd = random.Random(5)
    for _ in range(6):
        pts = []
        for axis in range(3):
            for s in (-1, 1):
                p = [rnd.uniform(-0.3, 0.3) for _ in range(3)]
                p[axis] = s * rnd.uniform(0.6, 0.98)
                pts.append(tuple(p))
        for _ in range(rnd.randrange(0, 7)):
            v = [rnd.gauss(0, 1) for _ in range(3)]
            n = math.sqrt(sum(c * c for c in v))
            r = rnd.uniform(0.2, 0.95)
            pts.append(tuple(c / n * r for c in v))
        yield pts


def inside(m, p, lim=1.0):
    x, y, z, w = rigs.project(m, p)
    return w > 0 and abs(x) <= lim and abs(y) <= lim and -1.0 <= z <= 1.0


def test_whole_model_in_view():
    pts = list(sphere())
    for kind in ("still", "orbit", "drift"):
        for aspect in ASPECTS:
            rig = rigs.Rig(kind, [], {}, seed=3, bounds=((-1, -1, -1), (1, 1, 1)))
            for k in range(200):
                t = k * 7.31 + 0.13
                pose = rig.at(t, aspect)
                m = rigs.matrices(pose, aspect)
                bad = [p for p in pts if not inside(m, p)]
                assert not bad, f"{kind} {aspect:.2f} t={t:.1f}: {len(bad)} sphere points out of view"


def test_fills_the_frame():
    """Not lost in the middle either: the sphere reaches at least 80% of the tighter half-extent."""
    for kind in ("still", "orbit", "drift"):
        for aspect in ASPECTS:
            rig = rigs.Rig(kind, [], {})
            for k in range(40):
                m = rigs.matrices(rig.at(k * 3.7, aspect), aspect)
                ext = max(max(abs(rigs.project(m, p)[0]), abs(rigs.project(m, p)[1])) for p in sphere(200))
                assert ext > (0.5 if kind == "drift" else 0.8), (kind, aspect, k, ext)


def test_cinema_subject_central():
    for n, pois in enumerate(poi_sets()):
        for aspect in ASPECTS:
            rig = rigs.Rig("cinema", pois, {}, seed=n)
            for cycle in range(3):
                for shot in rig.programme(cycle):
                    subjects = [shot.poi] + ([shot.a["pa"], shot.a["pb"]] if shot.kind == "rack" else [])
                    for j in range(13):
                        x = j / 12
                        pose = rig._shot_pose(shot, x, aspect)
                        m = rigs.matrices(pose, aspect)
                        for p in subjects:
                            assert inside(m, p, 0.6), (n, aspect, cycle, shot.kind, round(x, 2), rigs.project(m, p))


def test_cinema_programme():
    rig = rigs.Rig("cinema", list(next(poi_sets())), {}, seed=1)
    for cycle in range(4):
        prog = rig.programme(cycle)
        assert [s.kind for s in prog][0] == "establish"
        assert sorted(s.kind for s in prog) == sorted(rigs.SHOTS)
        assert abs(sum(s.dur for s in prog) - rigs.PROGRAMME) < 1e-9
        assert all(5.0 < s.dur < 10.0 for s in prog)
        assert abs(prog[-1].end() - rigs.PROGRAMME) < 1e-9
    assert [s.kind for s in rig.programme(0)] != [s.kind for s in rig.programme(1)] or \
        [s.a["az"] for s in rig.programme(0)] != [s.a["az"] for s in rig.programme(1)]
    again = rigs.Rig("cinema", list(next(poi_sets())), {}, seed=1)
    assert [(s.kind, s.dur, s.a["az"]) for s in again.programme(2)] == [(s.kind, s.dur, s.a["az"]) for s in rig.programme(2)]
    assert rig.period == rigs.PROGRAMME


def test_vertigo_holds_size():
    rig = rigs.Rig("cinema", list(next(poi_sets())), {})
    shot = next(s for s in rig.programme(0) if s.kind == "vertigo")
    sizes = []
    for j in range(11):
        pose = rig._shot_pose(shot, j / 10, 16 / 10)
        dist = math.dist(pose.eye, pose.target)
        sizes.append(dist * math.tan(math.radians(pose.fov) / 2))
    assert max(sizes) / min(sizes) < 1.001, sizes
    p0, p1 = rig._shot_pose(shot, 0, 1.6), rig._shot_pose(shot, 1, 1.6)
    assert p0.fov > 45 and p1.fov < 25


def test_depth_of_field():
    rig = rigs.Rig("cinema", list(next(poi_sets())), {})
    prog = rig.programme(0)
    rack = next(s for s in prog if s.kind == "rack")
    f = [rig._shot_pose(rack, j / 20, 1.6).focus for j in range(21)]
    assert max(f) - min(f) > 0.3                     # the focus pulls
    assert all(rig._shot_pose(rack, j / 20, 1.6).aperture > 0 for j in range(21))
    est = next(s for s in prog if s.kind == "establish")
    assert rig._shot_pose(est, 0.5, 1.6).aperture == 0
    off = rigs.Rig("cinema", list(next(poi_sets())), {"dof": 0})
    assert off._shot_pose(rack, 0.5, 1.6).aperture == 0


def test_never_under_the_floor():
    for floor in (-1.0, -0.3, -0.05):
        for kind in rigs.KINDS:
            rig = rigs.Rig(kind, list(next(poi_sets())), {}, bounds=((-1, floor, -1), (1, 1, 1)))
            for k in range(300):
                assert rig.at(k * 0.37, 1.6).eye[1] >= floor + 0.05


def test_matrices_invert():
    rig = rigs.Rig("drift", [], {})
    for k in range(20):
        pose = rig.at(k * 11.0, 1.6)
        m = rigs.matrices(pose, 1.6)
        for a, b in (("proj", "inv_proj"), ("view", "inv_view")):
            prod = rigs._mat_mul(m[a], m[b])
            for i in range(4):
                for j in range(4):
                    assert abs(prod[i * 4 + j] - (1.0 if i == j else 0.0)) < 1e-9, (a, i, j, prod)
        # the eye is at the origin of view space; the target straight ahead (-Z)
        v = m["view"]
        e = [sum(v[i * 4 + k] * (list(pose.eye) + [1.0])[k] for k in range(4)) for i in range(3)]
        assert max(abs(c) for c in e) < 1e-9
        assert m["near"] > 0 and m["far"] > m["near"]


def test_still_does_not_move():
    rig = rigs.Rig("still", [], {})
    a, b = rig.at(0.0, 1.6), rig.at(123.0, 1.6, {"music": 1.0, "ages": [0.05] * 4, "amps": [1.0] * 4})
    assert a.eye == b.eye and a.target == b.target
    assert rig.rate({"music": 1, "bass": 1, "high": 1}) == 0.0
    assert not rig.moving()


def test_music_rate_and_punch():
    rig = rigs.Rig("orbit", [], {"react": 1.0, "speed": 1.0})
    assert rig.rate(None) == 1.0
    loud = {"music": 1.0, "bass": 1.0, "high": 1.0, "ages": [0.075, 99, 99, 99], "amps": [1.0, 0, 0, 0]}
    assert abs(rig.rate(loud) - 1.5) < 1e-9
    quiet = rig.at(10.0, 1.6)
    kicked = rig.at(10.0, 1.6, loud)
    d0, d1 = math.dist(quiet.eye, quiet.target), math.dist(kicked.eye, kicked.target)
    assert 0.975 < d1 / d0 < 0.99


def test_cut_waits_for_a_kick():
    pois = list(next(poi_sets()))
    rig = rigs.Rig("cinema", pois, {}, seed=2)
    b = rig.programme(0)[1].start                     # the first cut
    music = {"music": 1.0, "bass": 0.3, "high": 0.2, "ages": [99.0] * 4, "amps": [0.0] * 4}
    dt = 1 / 60
    t, seen = 0.0, []
    while t < b + 3.0:
        rig.at(t, 1.6, music)
        seen.append((t, rig._last_key, rig._hold_at is not None))
        t += dt
    held = [s for s in seen if s[2]]
    assert held, "no hold at the cut"
    span = held[-1][0] - held[0][0]
    assert 1.4 < span < 1.6, span                     # no kick: cut after HOLD on time
    rig2 = rigs.Rig("cinema", pois, {}, seed=2)
    t, cut_at = 0.0, None
    while t < b + 3.0:
        kick_t = b + 0.4
        ages = [t - kick_t if t >= kick_t else 99.0, 99.0, 99.0, 99.0]
        rig2.at(t, 1.6, dict(music, ages=ages, amps=[0.9, 0, 0, 0]))
        if cut_at is None and rig2._last_key == (0, 1) and rig2._hold_at is None and t > b:
            cut_at = t
        t += dt
    assert cut_at is not None and abs(cut_at - (b + 0.4)) < 0.05, (cut_at, b)
    # with the camera's MUSIC off, shots cut on time: no hold for a kick
    rig3 = rigs.Rig("cinema", pois, {"react": 0.0}, seed=2)
    t = 0.0
    while t < b + 3.0:
        rig3.at(t, 1.6, music)
        assert rig3._hold_at is None, t
        t += dt


def test_rate_takes_a_smoothed_level():
    """The rig's pace follows the energy its caller eased (MeshSource), not every beat's."""
    rig = rigs.Rig("orbit", [], {"react": 1.0, "speed": 1.0})
    loud = {"music": 1.0, "bass": 1.0, "high": 1.0}
    assert rig.rate(loud, 0.0) == 1.0 and abs(rig.rate(loud, 0.5) - 1.25) < 1e-9
    assert abs(rig.rate(None, 2.0) - 1.5) < 1e-9                 # clamped to 0..1
    assert rigs.Rig("orbit", [], {"react": 0.0}).rate(loud, 1.0) == 1.0


def test_glide_is_continuous():
    rig = rigs.Rig("cinema", list(next(poi_sets())), {"between": "glide"}, seed=4)
    prev = rig.at(0.0, 1.6)
    t = 0.0
    while t < rigs.PROGRAMME * 1.5:
        t += 1 / 60
        p = rig.at(t, 1.6)
        jump = math.dist(p.eye, prev.eye)
        assert jump < 0.25, (t, jump)
        prev = p


def test_clean_params():
    p = rigs.clean_params({"speed": 99, "between": "glide", "bogus": 1, "fov": "x"})
    assert p["speed"] == 3.0 and p["between"] == "glide" and "bogus" not in p and p["fov"] == 35.0
    assert rigs.clean_params({"between": 1})["between"] == "glide"
    assert rigs.clean_params(None)["react"] == 0.5


def test_fit_distance():
    half = math.radians(17.5)
    d = rigs.fit_distance((0, 0, 0), (0, 0, 1), half)
    assert abs(d - rigs.MARGIN / math.sin(half)) < 1e-9
    d2 = rigs.fit_distance((0.22, 0, 0), (0, 0, 1), half)
    assert d2 > d


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, str(e)[:300])
    sys.exit(1 if fails else 0)
