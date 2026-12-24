"""Camera rigs for the 3D models: where the camera is at any moment, for any model.

Pure Python, without GL, GTK or numpy. Lengths are in units of the model's bounding radius:
meshbake.py fits every model into the unit sphere about the origin, Y up.
What each rig does is in docs/reference/wallpapers.md.

- Framing: a sphere of radius MARGIN fills the tighter of the two fields of view. On a portrait
  screen a rig's fov is the horizontal one, so a model never overflows the narrow side.
- Clock: the caller integrates Rig.rate() and passes the result to Rig.at(), which returns a Pose.
  matrices() turns that into what the passes need.
- Depth of field: the circle of confusion at view depth z is aperture * |1 - focus / z| of the
  screen's height.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

KINDS = ("still", "orbit", "drift", "cinema")
MARGIN = 1.12                  # radius of the sphere to frame: the model's 1, and a margin
# The near and far planes, as distance in front of and behind the model's centre.
NEAR_FAR = 2.2
# How far beyond the centre the floor (the grid, the returns on it) is drawn.
FLOOR_REACH = 4.5

# A rig's parameters, in the form of an effect's: name, kind, lowest, highest, default, label,
# choices. The manager shows them under CAMERA. params["rig"] in an item holds the chosen values.
PARAMS = (
    ("speed", "float", 0.2, 3.0, 1.0, "Speed", ()),
    ("react", "float", 0.0, 1.0, 0.5, "Music", ()),
    ("fov", "float", 20.0, 60.0, 35.0, "Field of view", ()),
    ("azimuth", "float", -180.0, 180.0, 35.0, "Angle", ()),
    ("elevation", "float", -5.0, 60.0, 18.0, "Elevation", ()),
    ("dof", "float", 0.0, 1.0, 1.0, "Focus blur", ()),
    ("between", "enum", 0, 1, "cut", "Between shots", ("cut", "glide")),
    # A skinned model's animations (glTF): each in turn, none (the rest pose), or one by its number.
    ("anim", "enum", 0, 5, "cycle", "Animation", ("cycle", "off", "1", "2", "3", "4")),
)
SHOTS = ("establish", "push", "vertigo", "hero", "crane", "rack", "truck")
PROGRAMME = 56.0               # s: 7 shots of 6-9 s, scaled to the same total every time
HOLD = 1.5                     # s that a cut may wait for a kick
GLIDE = 1.5                    # s of a glide between shots


@dataclass
class Pose:
    eye: tuple
    target: tuple
    up: tuple
    fov: float                 # vertical, in degrees, for the projection
    focus: float = 0.0         # the sharp distance from the eye; 0: no depth of field
    # The circle of confusion far away, as a fraction of the screen's height.
    aperture: float = 0.0


# ──────────────────────────────────────────────────────────────── small vector helpers
def _add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def _mul(a, k): return (a[0] * k, a[1] * k, a[2] * k)
def _dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def _cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def _len(a): return math.sqrt(_dot(a, a))
def _lerp(a, b, w): return (a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w, a[2] + (b[2] - a[2]) * w)


def _norm(a):
    n = _len(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-12 else (0.0, 0.0, 1.0)


def _clamp(x, lo=0.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def smootherstep(x: float) -> float:
    x = _clamp(x)
    return x * x * x * (x * (x * 6.0 - 15.0) + 10.0)


def _moving(x: float, lead: float = 0.15) -> float:
    """Return 0..1 over a shot, eased like smootherstep but already moving at its start.

    The curve's first `lead` is skipped: a move that starts from rest after a cut looks hesitant.
    """
    s0 = smootherstep(lead)
    return (smootherstep(lead + (1.0 - lead) * _clamp(x)) - s0) / (1.0 - s0)


def _slerp(a, b, w):
    a, b = _norm(a), _norm(b)
    c = _clamp(_dot(a, b), -1.0, 1.0)
    th = math.acos(c)
    if th < 1e-4:
        return _norm(_lerp(a, b, w))
    s = math.sin(th)
    return _add(_mul(a, math.sin((1 - w) * th) / s), _mul(b, math.sin(w * th) / s))


def direction(az_deg: float, el_deg: float) -> tuple:
    """Return the unit vector from target to eye: azimuth about +Y from +Z (glTF's front)."""
    az, el = math.radians(az_deg), math.radians(el_deg)
    return (math.cos(el) * math.sin(az), math.sin(el), math.cos(el) * math.cos(az))


def tight_half(fov_deg: float, aspect: float) -> tuple[float, float]:
    """Return the projection's vertical fov in degrees and the tighter half-angle in radians.

    A rig's fov is the vertical one on a landscape screen and the horizontal one on a portrait one.
    """
    half = math.radians(fov_deg) / 2
    if aspect >= 1.0:
        return fov_deg, half
    return math.degrees(2 * math.atan(math.tan(half) / aspect)), half


def fit_distance(target, view_dir, half: float, centre=(0.0, 0.0, 0.0), radius: float = MARGIN) -> float:
    """Return the least distance at which a sphere is wholly inside the view cone.

    The distance is from `target`, back along view_dir (unit, target to eye); `half` is the cone's
    half-angle. With the sphere's centre on the target this is radius / sin(half), otherwise it is
    found by bisection.
    """
    o = _sub(centre, target)
    f = _mul(view_dir, -1.0)                           # the eye looks along -view_dir
    along = _dot(o, f)
    side = _len(_sub(o, _mul(f, along)))
    if side < 1e-9:
        return radius / math.sin(half) - along

    def fits(dist: float) -> bool:
        a = dist + along
        if a <= 0:
            return False
        r = math.hypot(a, side)
        return r > radius and math.atan2(side, a) + math.asin(radius / r) <= half

    lo, hi = 0.0, radius / math.sin(half) + side / math.tan(half) + abs(along) + 1.0
    while not fits(hi):
        hi *= 2.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if fits(mid):
            hi = mid
        else:
            lo = mid
    return hi


def clean_params(given: dict | None) -> dict:
    """Return the rig's parameters: defaults filled in, numbers clamped, unknown keys dropped."""
    given = given or {}
    out = {}
    for name, kind, lo, hi, default, _label, choices in PARAMS:
        v = given.get(name, default)
        if kind == "enum":
            out[name] = v if v in choices else (choices[int(v)] if isinstance(v, (int, float))
                                                and 0 <= int(v) < len(choices) else default)
        else:
            try:
                out[name] = _clamp(float(v), lo, hi)
            except (TypeError, ValueError):
                out[name] = default
    return out


def energy(audio: dict | None) -> float:
    """Return how loud the music is now, 0..1."""
    if not audio:
        return 0.0
    return _clamp(audio.get("music", 0.0) * (0.6 * audio.get("bass", 0.0) + 0.6 * audio.get("high", 0.0)))


def punch(audio: dict | None) -> float:
    """Return a kick's dolly punch, 0..1, in and out over 150 ms."""
    if not audio or audio.get("music", 0.0) < 0.05:
        return 0.0
    p = 0.0
    for age, amp in zip(audio.get("ages", ()), audio.get("amps", ())):
        if 0.0 <= age < 0.15:
            p = max(p, amp * math.sin(math.pi * age / 0.15))
    return p * audio.get("music", 0.0)


def _fresh_kick(audio: dict | None, within: float) -> bool:
    if not audio:
        return False
    return any(0.0 <= age <= within and amp > 0.3 for age, amp in zip(audio.get("ages", ()), audio.get("amps", ())))


# ──────────────────────────────────────────────────────────────── CINEMA's shots
@dataclass
class Shot:
    kind: str
    start: float               # s into the programme
    dur: float
    poi: tuple                 # the subject
    a: dict                    # the shot's own azimuths, elevations and points

    def end(self) -> float:
        return self.start + self.dur


class Rig:
    KINDS = KINDS

    def __init__(self, kind: str, pois: list[tuple] | tuple = (), params: dict | None = None, seed: int = 0,
                 bounds: tuple | None = None):
        self.kind = kind if kind in KINDS else "orbit"
        self.p = clean_params(params)
        self.seed = int(seed)
        self.pois = [tuple(float(c) for c in p[:3]) for p in (pois or ()) if len(p) >= 3]
        lo = bounds[0] if bounds else (-1.0, -1.0, -1.0)
        self.floor = float(lo[1])                      # y of the floor; the eye stays above it
        # One cycle of the rig's clock, for a playlist's `dur: rig`: a programme or a turn. 0: none.
        self.period = {"still": 0.0, "orbit": 40.0, "drift": 0.0, "cinema": PROGRAMME}[self.kind]
        self._progs: dict[int, list[Shot]] = {}
        # With music, CINEMA cuts on a kick: the programme runs _delay late, and while _hold_at is
        # set the outgoing shot holds its last pose.
        self._delay = 0.0
        self._hold_at: float | None = None
        self._last_t = -math.inf
        self._last_key: tuple | None = None
        self._released: tuple | None = None

    # music ------------------------------------------------------------------
    def rate(self, audio: dict | None = None, level: float | None = None) -> float:
        """Return how fast this rig's clock runs now: its speed, raised by the music.

        `level` is the music's energy, smoothed by the caller. Without it, energy(audio) follows
        every beat, and a camera whose pace jumps with each one stutters.
        """
        if self.kind == "still":
            return 0.0
        e = energy(audio) if level is None else _clamp(level)
        return self.p["speed"] * (1.0 + 0.5 * self.p["react"] * e)

    def moving(self) -> bool:
        return self.kind != "still"

    # poses --------------------------------------------------------------------
    def at(self, t: float, aspect: float, audio: dict | None = None) -> Pose:
        """Return the pose at rig time t (s) on a screen of this aspect (w / h)."""
        aspect = max(0.2, float(aspect))
        if self.kind == "cinema":
            pose = self._cinema(float(t), aspect, audio)
        else:
            pose = getattr(self, "_" + self.kind)(float(t), aspect)
        if self.kind != "still":
            k = punch(audio) * self.p["react"]
            if k > 0:                                    # 2% closer
                pose.eye = _add(pose.target, _mul(_sub(pose.eye, pose.target), 1.0 - 0.02 * k))
                if pose.focus:
                    pose.focus *= 1.0 - 0.02 * k
        return pose

    def _framed(self, az: float, el: float, aspect: float, target=(0.0, 0.0, 0.0), scale: float = 1.0,
                fov: float | None = None) -> Pose:
        fov = self.p["fov"] if fov is None else fov
        vfov, half = tight_half(fov, aspect)
        v = direction(az, el)
        dist = fit_distance(target, v, half) * scale
        eye = self._above_floor(_add(target, _mul(v, dist)))
        return Pose(eye, tuple(target), (0.0, 1.0, 0.0), vfov)

    def _above_floor(self, eye):
        lo = self.floor + 0.06
        return eye if eye[1] >= lo else (eye[0], lo, eye[2])

    def _still(self, t: float, aspect: float) -> Pose:
        return self._framed(self.p["azimuth"], self.p["elevation"], aspect)

    def _orbit(self, t: float, aspect: float) -> Pose:
        az = self.p["azimuth"] + 360.0 * t / 40.0
        el = 16.0 + 4.0 * math.sin(math.tau * t / 90.0)
        return self._framed(az, el, aspect)

    def _drift(self, t: float, aspect: float) -> Pose:
        # The periods are primes, so the picture never repeats.
        az = self.p["azimuth"] + 360.0 * t / 61.0 + 14.0 * math.sin(math.tau * t / 97.0)
        el = 19.0 + 13.0 * math.sin(math.tau * t / 71.0 + 0.7)
        target = (0.22 * math.sin(math.tau * t / 47.0),
                  0.12 * math.sin(math.tau * t / 29.0 + 1.3),
                  0.22 * math.sin(math.tau * t / 37.0 + 2.1))
        breath = 1.0 + 0.125 * (1.0 + math.sin(math.tau * t / 53.0 + 0.4))    # 1 to 1.25 times the fit
        return self._framed(az, el, aspect, target, breath)

    # CINEMA ---------------------------------------------------------------------
    def programme(self, cycle: int) -> list[Shot]:
        """Return the shots of programme number `cycle`: a new seeded order and new subjects."""
        prog = self._progs.get(cycle)
        if prog is not None:
            return prog
        rnd = random.Random(self.seed * 1000003 + cycle * 7919 + 17)
        kinds = ["establish"] + rnd.sample(list(SHOTS[1:]), len(SHOTS) - 1)
        durs = [6.0 + 3.0 * rnd.random() for _ in kinds]
        k = PROGRAMME / sum(durs)
        durs = [d * k for d in durs]
        pois = self.pois or [(0.0, 0.0, 0.0)]
        # Points far from the centre make the best subjects: ears, horns, spouts.
        far = sorted(pois, key=lambda p: -_len(p))
        prog, start = [], 0.0
        az = rnd.uniform(-180.0, 180.0)
        for kind, dur in zip(kinds, durs):
            sign = rnd.choice((-1.0, 1.0))
            a: dict = {"az": az, "sign": sign}
            poi = (0.0, 0.0, 0.0)
            if kind in ("push", "vertigo"):
                p = far[rnd.randrange(max(1, min(len(far), 6)))] if kind == "push" else self._near_centre(pois)
                poi = p
                # Face the subject's side of the model: the rest then seldom hides it.
                if math.hypot(p[0], p[2]) > 0.15:
                    a["az"] = math.degrees(math.atan2(p[0], p[2])) + rnd.uniform(-35.0, 35.0)
                a["el"] = rnd.uniform(10.0, 24.0)
            elif kind == "rack":
                a["pa"], a["pb"], a["az"], a["el"] = self._rack_pair(rnd, pois)
                poi = _lerp(a["pa"], a["pb"], 0.5)
            elif kind == "truck":
                a["el"] = rnd.uniform(5.0, 12.0)
            prog.append(Shot(kind, start, dur, poi, a))
            start += dur
            az = a["az"] + rnd.uniform(70.0, 150.0) * rnd.choice((-1.0, 1.0))    # the next shot is from elsewhere
        if len(self._progs) > 8:
            self._progs.clear()
        self._progs[cycle] = prog
        return prog

    @staticmethod
    def _near_centre(pois):
        return min(pois, key=_len) if pois else (0.0, 0.0, 0.0)

    def _rack_pair(self, rnd: random.Random, pois):
        """Return (point, point, azimuth, elevation) for a rack focus, one point behind the other.

        The eye looks along the line between them, 20-40 degrees off it. The pairs that are farthest
        apart come first. The first view with both points in the central half of the frame wins.
        """
        pairs = sorted(((a, b) for i, a in enumerate(pois) for b in pois[i + 1:]), key=lambda ab: -_len(_sub(*ab)))
        pairs = pairs[:6] + [((0.0, 0.05, 0.45), (0.0, -0.05, -0.45))]
        half = math.radians(self.p["fov"]) / 2
        tan = math.tan(half)
        for k, (pa, pb) in enumerate(pairs):
            if rnd.random() < 0.5:
                pa, pb = pb, pa
            ab = _sub(pa, pb)                       # from the far one (pb) to the near one (pa)
            base_az = math.degrees(math.atan2(ab[0], ab[2]))
            base_el = math.degrees(math.atan2(ab[1], math.hypot(ab[0], ab[2])))
            for _ in range(6):
                az = base_az + rnd.choice((-1, 1)) * rnd.uniform(20.0, 40.0)
                el = _clamp(base_el + rnd.uniform(-6.0, 10.0), 2.0, 45.0)
                eye, mid = self._rack_eye(pa, pb, az, el)
                m = look_at(eye, mid)
                ok = True
                for p in (pa, pb):
                    x, y, z = (sum(m[i * 4 + j] * (p[j] if j < 3 else 1.0) for j in range(4)) for i in range(3))
                    if z >= -1e-3 or max(abs(x), abs(y)) / (-z * tan) > 0.5:
                        ok = False
                if ok or k == len(pairs) - 1:
                    return pa, pb, az, el
        return pairs[-1][0], pairs[-1][1], 0.0, 12.0

    def _rack_eye(self, pa, pb, az, el):
        mid = _lerp(pa, pb, 0.5)
        v = direction(az, el)
        dist = fit_distance(mid, v, math.radians(self.p["fov"]) / 2) * 0.92
        return self._above_floor(_add(mid, _mul(v, dist))), mid

    def _shot_pose(self, s: Shot, x: float, aspect: float) -> Pose:
        """Return shot s at x = 0..1 of its length. Past 1 it holds."""
        m = _moving(x)
        a = s.a
        dof = self.p["dof"]
        if s.kind == "establish":                      # a wide arc, low
            return self._framed(a["az"] + a["sign"] * 60.0 * m, 10.0, aspect, scale=1.15)
        if s.kind == "push":                           # dolly from 1.4 d to 0.6 d toward the subject
            target = _lerp(_mul(s.poi, 0.5), s.poi, smootherstep(min(1.0, x * 1.6)))
            vfov, half = tight_half(self.p["fov"], aspect)
            d = MARGIN / math.sin(half)
            v = direction(a["az"] + a["sign"] * 8.0 * m, a["el"])
            dist = d * (1.4 + (0.6 - 1.4) * m)
            eye = self._above_floor(_add(target, _mul(v, dist)))
            focus = _len(_sub(s.poi, eye))
            return Pose(eye, target, (0.0, 1.0, 0.0), vfov, focus, 0.014 * dof * smootherstep(x * 2.0))
        if s.kind == "vertigo":                        # dolly zoom: the subject keeps its size
            half0 = tight_half(50.0, aspect)[1]
            d = MARGIN / math.sin(tight_half(self.p["fov"], aspect)[1])
            dist = d * (0.7 + (1.6 - 0.7) * m)
            k = 0.7 * d * math.tan(half0)                  # dist * tan(half) stays the same
            half = math.atan(k / dist)
            fov = math.degrees(2 * half) if aspect >= 1 else math.degrees(2 * math.atan(math.tan(half) / aspect))
            target = _lerp((0.0, 0.0, 0.0), s.poi, 0.5)
            eye = self._above_floor(_add(target, _mul(direction(a["az"], a["el"]), dist)))
            return Pose(eye, target, (0.0, 1.0, 0.0), fov)
        if s.kind == "hero":                           # low, looking up, a 40° arc as it rises
            el = -5.0 + 13.0 * m
            p = self._framed(a["az"] + a["sign"] * 40.0 * m, el, aspect, (0.0, 0.08, 0.0), 1.0)
            return p
        if s.kind == "crane":                          # from high above, down and round
            return self._framed(a["az"] + a["sign"] * 30.0 * m, 70.0 - 45.0 * m, aspect, scale=1.08)
        if s.kind == "rack":                           # still: the focus goes to the other subject and back
            vfov, half = tight_half(self.p["fov"], aspect)
            eye, mid = self._rack_eye(a["pa"], a["pb"], a["az"], a["el"])
            fa, fb = _len(_sub(a["pa"], eye)), _len(_sub(a["pb"], eye))
            u = smootherstep((x - 0.25) / 0.2) - smootherstep((x - 0.7) / 0.2)
            return Pose(eye, mid, (0.0, 1.0, 0.0), vfov, fa + (fb - fa) * u, 0.022 * dof)
        # truck: a lateral pass at 0.85 d. The aim follows a little behind.
        vfov, half = tight_half(self.p["fov"], aspect)
        d = MARGIN / math.sin(half)
        v = direction(a["az"], a["el"])
        side = _norm(_cross((0.0, 1.0, 0.0), v))
        k = a["sign"] * (m - 0.5)
        target = _mul(side, 0.25 * k * 2)
        eye = self._above_floor(_add(_add((0.0, 0.0, 0.0), _mul(v, 0.85 * d)), _mul(side, 0.5 * k * 2)))
        return Pose(eye, target, (0.0, 1.0, 0.0), vfov)

    def locate(self, te: float) -> tuple[int, int, Shot, float]:
        """Return (cycle, index, shot, seconds into it) at programme time te."""
        cycle = int(math.floor(te / PROGRAMME))
        local = te - cycle * PROGRAMME
        prog = self.programme(cycle)
        i = 0
        while i + 1 < len(prog) and local >= prog[i + 1].start:
            i += 1
        return cycle, i, prog[i], local - prog[i].start

    def _previous(self, cycle: int, i: int) -> Shot:
        return self.programme(cycle)[i - 1] if i > 0 else self.programme(cycle - 1)[-1]

    def _cinema(self, t: float, aspect: float, audio: dict | None) -> Pose:
        if t < self._last_t - 1e-6:                    # the clock went back (a rewind, a test)
            self._delay, self._hold_at, self._last_key, self._released = 0.0, None, None, None
        self._last_t = t
        # Cuts on the kick belong to the camera's Music setting too: at 0, shots cut on time.
        music = bool(audio) and audio.get("music", 0.0) > 0.3 and self.p["react"] > 0.0
        glide = self.p["between"] == "glide"
        if self._hold_at is not None:                  # waiting at a cut for the kick
            if not music or t - self._hold_at >= HOLD or _fresh_kick(audio, t - self._hold_at + 0.02):
                self._delay += t - self._hold_at
                self._released = self._last_key
                self._hold_at = None
            else:
                cycle, i = self._last_key
                prev = self._previous(cycle, i)
                return self._shot_pose(prev, 1.0, aspect)
        te = t - self._delay
        cycle, i, shot, local = self.locate(te)
        key = (cycle, i)
        if key != self._last_key:
            new_shot = self._last_key is not None
            self._last_key = key
            if new_shot and music and not glide and key != self._released and not _fresh_kick(audio, 0.05):
                self._hold_at = t                      # hold the outgoing shot until a kick, HOLD at most
                prev = self._previous(cycle, i)
                return self._shot_pose(prev, 1.0, aspect)
        pose = self._shot_pose(shot, local / shot.dur, aspect)
        if glide:
            # Blend into the next shot over GLIDE s about the boundary. The look direction is
            # slerped, so that the aim swings and doesn't cut a corner.
            to_end = shot.dur - local
            if local < GLIDE / 2 and (cycle, i) != (0, 0):
                prev = self._previous(cycle, i)
                w = 0.5 + local / GLIDE
                pose = _blend(self._shot_pose(prev, 1.0, aspect), pose, smootherstep(w))
            elif to_end < GLIDE / 2:
                nxt_cycle, nxt_i = (cycle, i + 1) if i + 1 < len(self.programme(cycle)) else (cycle + 1, 0)
                nxt = self.programme(nxt_cycle)[nxt_i]
                w = 0.5 - to_end / GLIDE
                pose = _blend(pose, self._shot_pose(nxt, 0.0, aspect), smootherstep(w))
        return pose

    def shot_at(self, t: float) -> Shot | None:
        """Return CINEMA's shot at rig time t, for the tag and tests; None for the other rigs."""
        if self.kind != "cinema":
            return None
        return self.locate(t - self._delay)[2]


def _blend(a: Pose, b: Pose, w: float) -> Pose:
    da, db = _sub(a.target, a.eye), _sub(b.target, b.eye)
    eye = _lerp(a.eye, b.eye, w)
    look = _slerp(da, db, w)
    dist = _len(da) + (_len(db) - _len(da)) * w
    return Pose(eye, _add(eye, _mul(look, dist)), (0.0, 1.0, 0.0), a.fov + (b.fov - a.fov) * w,
                a.focus + (b.focus - a.focus) * w, a.aperture + (b.aperture - a.aperture) * w)


# ──────────────────────────────────────────────────────────────── matrices
def _mat_mul(a, b):
    return [sum(a[i * 4 + k] * b[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]


def look_at(eye, target, up=(0.0, 1.0, 0.0)) -> list[float]:
    """Return a row-major view matrix (right-handed, the eye looks down -Z)."""
    f = _norm(_sub(target, eye))
    if abs(_dot(f, _norm(up))) > 0.999:               # straight up or down: any other up will do
        up = (0.0, 0.0, 1.0)
    r = _norm(_cross(f, up))
    u = _cross(r, f)
    return [r[0], r[1], r[2], -_dot(r, eye),
            u[0], u[1], u[2], -_dot(u, eye),
            -f[0], -f[1], -f[2], _dot(f, eye),
            0.0, 0.0, 0.0, 1.0]


def perspective(fov_deg: float, aspect: float, near: float, far: float) -> list[float]:
    pf = 1.0 / math.tan(math.radians(fov_deg) / 2)
    return [pf / aspect, 0.0, 0.0, 0.0,
            0.0, pf, 0.0, 0.0,
            0.0, 0.0, (far + near) / (near - far), 2 * far * near / (near - far),
            0.0, 0.0, -1.0, 0.0]


def inverse_perspective(fov_deg: float, aspect: float, near: float, far: float) -> list[float]:
    pf = 1.0 / math.tan(math.radians(fov_deg) / 2)
    a, b = (far + near) / (near - far), 2 * far * near / (near - far)
    return [aspect / pf, 0.0, 0.0, 0.0,
            0.0, 1.0 / pf, 0.0, 0.0,
            0.0, 0.0, 0.0, -1.0,
            0.0, 0.0, 1.0 / b, a / b]


def inverse_view(view: list[float]) -> list[float]:
    """Return the inverse of a rigid view matrix (rotation and translation)."""
    r = [view[0], view[1], view[2], view[4], view[5], view[6], view[8], view[9], view[10]]
    t = (view[3], view[7], view[11])
    # The inverse is R^T, -R^T t.
    rt = [r[0], r[3], r[6], r[1], r[4], r[7], r[2], r[5], r[8]]
    it = (-(rt[0] * t[0] + rt[1] * t[1] + rt[2] * t[2]),
          -(rt[3] * t[0] + rt[4] * t[1] + rt[5] * t[2]),
          -(rt[6] * t[0] + rt[7] * t[1] + rt[8] * t[2]))
    return [rt[0], rt[1], rt[2], it[0], rt[3], rt[4], rt[5], it[1], rt[6], rt[7], rt[8], it[2], 0.0, 0.0, 0.0, 1.0]


def matrices(pose: Pose, aspect: float, radius: float = 1.0) -> dict:
    """Return the pose as the passes need it.

    The matrices are 16 floats each, row-major: upload them with transpose. near and far are
    measured from the eye; the far side reaches the floor's returns.
    """
    dist = _len(pose.eye)
    near = max(0.02 * radius, dist - NEAR_FAR * radius)
    far = dist + max(NEAR_FAR, FLOOR_REACH) * radius
    view = look_at(pose.eye, pose.target, pose.up)
    proj = perspective(pose.fov, aspect, near, far)
    return {"proj": proj, "view": view, "inv_proj": inverse_perspective(pose.fov, aspect, near, far),
            "inv_view": inverse_view(view), "view_proj": _mat_mul(proj, view), "near": near, "far": far,
            "eye": tuple(pose.eye), "focus": pose.focus, "aperture": pose.aperture, "fov": pose.fov}


def project(m: dict, p) -> tuple[float, float, float, float]:
    """Project a point: (ndc x, ndc y, ndc z, w). For tests and for placing labels."""
    vp = m["view_proj"]
    x = vp[0] * p[0] + vp[1] * p[1] + vp[2] * p[2] + vp[3]
    y = vp[4] * p[0] + vp[5] * p[1] + vp[6] * p[2] + vp[7]
    z = vp[8] * p[0] + vp[9] * p[1] + vp[10] * p[2] + vp[11]
    w = vp[12] * p[0] + vp[13] * p[1] + vp[14] * p[2] + vp[15]
    if abs(w) < 1e-12:
        return (math.inf, math.inf, math.inf, w)
    return (x / w, y / w, z / w, w)
