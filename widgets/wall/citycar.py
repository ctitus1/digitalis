"""The car in the LiDAR scenes: its body, its lines, the points a scanner would find on it, and its GLSL.

Everything is worked out from a few cross-sections, once for each screen. +z is ahead, y is up, x = 0 is the
middle, in metres. One shape serves the car that is followed (body and lines) and all others (points).
"""
from __future__ import annotations

import math
from array import array
from bisect import bisect_right

from shaders import DITHER, EGO_X

HALF = (1.06, 1.62, 2.5)            # bounds with the sensor: half width, height, half length
WHEELS = (1.44, -1.40)              # z of the axles
WHEEL_X, WHEEL_R = 0.90, 0.345
MAST_Z = -0.42                      # the sensor on the roof

# Kinds of line and of point. The shaders know them by these numbers.
LINE, SLICE, LAMP, GLOW, HEAD, SENSOR = 0.0, 1.0, 2.0, 3.0, 4.0, 5.0

# The lower body: z, half width, height of the deck in the middle, height of the shoulder, height of the sill.
BODY = ((-2.36, 0.70, 0.90, 0.80, 0.42), (-2.28, 0.84, 1.00, 0.86, 0.32), (-1.95, 0.915, 1.01, 0.89, 0.24),
        (-1.40, 0.955, 1.00, 0.885, 0.20), (-0.60, 0.93, 0.97, 0.85, 0.185), (0.40, 0.92, 0.95, 0.82, 0.185),
        (1.00, 0.93, 0.92, 0.80, 0.19), (1.50, 0.94, 0.85, 0.775, 0.20), (2.00, 0.88, 0.74, 0.69, 0.22),
        (2.26, 0.78, 0.65, 0.60, 0.25), (2.38, 0.62, 0.55, 0.52, 0.30))
# The cabin: z, height, half width of the roof, half width at the shoulder.
CABIN = ((-2.05, 0.99, 0.56, 0.62), (-1.60, 1.15, 0.585, 0.73), (-1.00, 1.305, 0.60, 0.79), (-0.40, 1.375, 0.61, 0.805),
         (0.10, 1.350, 0.605, 0.80), (0.50, 1.215, 0.60, 0.785), (1.22, 0.905, 0.56, 0.71))


# ════════════════════════════════════════════════════════════════════ GLSL
# The followed car: BODY_VS and BODY_FS fill it, dark, with a depth. LINE_VS and LINE_FS draw its lines,
# each two triangles that are widened on the screen. A scene defines the CAR_ names as its own uniforms.
# CAR_LAMP is the nearest street light, in metres from the car. CAR_BAND is its light on the roof: how far
# it moves for each metre driven, how far it reaches (m2) and how narrow it is.
BODY_VS = """
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNrm;
layout(location = 2) in float aPart;        // 0 body, 1 cabin, 2 sensor
out vec3 vPos, vNrm;
out float vPart;
void main() {
    vPos = aPos; vNrm = aNrm; vPart = aPart;
    gl_Position = CAR_MVP * vec4(aPos + vec3(EGO_X, 0.0, 0.0), 1.0);
}
""".replace("EGO_X", str(EGO_X))
BODY_FS = DITHER + """
in vec3 vPos, vNrm;
in float vPart;
out vec4 outColor;
void main() {
    vec3 n = normalize(vNrm), v = normalize(CAR_EYE - vPos - vec3(EGO_X, 0.0, 0.0));
    float rim = pow(1.0 - max(dot(n, v), 0.0), 3.0), sky = max(n.y, 0.0);
    vec3 c = CAR_BG * (vPart > 0.5 && vPart < 1.5 ? 0.55 : 0.80) + CAR_PAINT * (0.05 * sky + 0.26 * rim);
    // the street lights pass over it, one soft band after another
    float at = vPos.z - CAR_LAMP * CAR_BAND.x;
    c += CAR_PAINT * 0.30 * exp(-CAR_LAMP * CAR_LAMP / CAR_BAND.y) * sky * exp(-at * at * CAR_BAND.z);
    vec2 t = vPos.yz - vec2(0.83, -2.4);                // the tail's light on the paint round it
    c += CAR_ACC * 0.10 * exp(-dot(t, t) * 14.0);
    if (vPart > 1.5) c = CAR_BG * 0.9 + CAR_PAINT * 0.25 * rim;
    outColor = vec4(dither8(c * CAR_DIM), 1.0);
}
""".replace("EGO_X", str(EGO_X))
LINE_VS = """
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aWay;          // the line's direction here
layout(location = 2) in vec3 aNrm;
layout(location = 3) in vec4 aTag;          // side, width (px), kind (LINE ...), strength
out vec4 vCol;
out vec3 vAcross;                           // px from the middle, half the width, whether it is a glow
void main() {
    // The sensor's ring has another normal for each piece: pushed out along them, it would come apart.
    vec3 o = aPos + aNrm * (aTag.z == 5.0 ? 0.0 : 0.012) + vec3(EGO_X, 0.0, 0.0);
    vec4 a = CAR_MVP * vec4(o, 1.0), b = CAR_MVP * vec4(o + aWay * 0.02, 1.0);
    vec2 d = (b.xy / b.w - a.xy / a.w) * CAR_RES;
    d /= max(length(d), 1e-5);
    bool glow = aTag.z == 3.0;
    float wide = 0.5 * aTag.y * CAR_PX * (glow ? 1.0 + 0.5 * CAR_PULSE : 1.0);
    vAcross = vec3(aTag.x * (wide + 1.0), wide, glow ? 1.0 : 0.0);
    a.xy += vec2(-d.y, d.x) * vAcross.x * 2.0 / CAR_RES * a.w;
    a.z -= 0.0004 * a.w;
    gl_Position = a;
    // one light, high on the left behind the camera: the lines that face it are the bright ones
    float k = aTag.w;
    vec3 c = CAR_CMAP(8) * (0.40 + 0.60 * max(dot(normalize(aNrm), normalize(vec3(0.45, 0.75, -0.5))), 0.0));
    if (aTag.z == 1.0) { c = CAR_CMAP(5); k *= CAR_SCAN(aPos); }
    if (aTag.z == 2.0 || aTag.z == 5.0) c = mix(CAR_CMAP(11), CAR_CMAP(13), 0.35);
    if (glow) { c = CAR_ACC; k *= 0.34 + 0.3 * CAR_PULSE; }
    if (aTag.z == 4.0) c = CAR_CMAP(14);
    vCol = vec4(c, k * CAR_DIM);
}
""".replace("EGO_X", str(EGO_X))
LINE_FS = """
in vec4 vCol;
in vec3 vAcross;
out vec4 outColor;
void main() {
    float d = abs(vAcross.x), x = d / vAcross.y;
    float a = vCol.a * (vAcross.z > 0.5 ? exp(-x * x * 4.0) * step(x, 1.0) : clamp(vAcross.y + 0.5 - d, 0.0, 1.0));
    outColor = vec4(vCol.rgb * a, vAcross.z > 0.5 ? 0.0 : a);
}
"""


def curve(rows, z: float) -> list[float]:
    """Return a row's values at z on a smooth curve through `rows`, which never overshoots them."""
    zs = [r[0] for r in rows]
    i = min(max(bisect_right(zs, z) - 1, 0), len(rows) - 2)
    a, b = rows[i], rows[i + 1]
    h = b[0] - a[0]
    u = min(max((z - a[0]) / h, 0.0), 1.0)

    def slope(k: int, c: int) -> float:
        if k in (0, len(rows) - 1):
            j = min(k, len(rows) - 2)
            return (rows[j + 1][c] - rows[j][c]) / (zs[j + 1] - zs[j])
        left = (rows[k][c] - rows[k - 1][c]) / (zs[k] - zs[k - 1])
        right = (rows[k + 1][c] - rows[k][c]) / (zs[k + 1] - zs[k])
        return 0.0 if left * right <= 0 else 2 * left * right / (left + right)
    out = []
    for c in range(1, len(a)):
        m0, m1 = slope(i, c) * h, slope(i + 1, c) * h
        u2, u3 = u * u, u * u * u
        out.append((2 * u3 - 3 * u2 + 1) * a[c] + (u3 - 2 * u2 + u) * m0 + (3 * u2 - 2 * u3) * b[c] + (u3 - u2) * m1)
    return out


def body_at(z: float) -> list[tuple[float, float]]:
    """Return half a section of the lower body, from the floor to the middle of the deck."""
    w, top, sh, sill = curve(BODY, z)
    return [(0.0, sill), (0.80 * w, sill), (0.965 * w, sill + 0.09), (0.985 * w, sill + 0.5 * (sh - sill)), (w, sh - 0.10),
            (0.965 * w, sh), (0.80 * w, sh + 0.72 * (top - sh)), (0.42 * w, sh + 0.96 * (top - sh)), (0.0, top)]


def cabin_at(z: float) -> list[tuple[float, float]]:
    """Return half a section of the cabin, from its foot to the middle of the roof."""
    y, roof, foot = curve(CABIN, z)
    return [(foot, 0.80), (0.5 * (foot + roof) + 0.02, 0.5 * (0.86 + y)), (roof + 0.02, y - 0.055), (0.86 * roof, y - 0.018),
            (0.45 * roof, y - 0.004), (0.0, y)]


def fine(section: list) -> list:
    """Return a section with a point between each two, on a smooth curve through all of them."""
    out = []
    for i in range(len(section) - 1):
        a, b, c, d = section[max(i - 1, 0)], section[i], section[i + 1], section[min(i + 2, len(section) - 1)]
        out += [b, tuple((9.0 * (q + r) - p - s) / 16.0 for p, q, r, s in zip(a, b, c, d, strict=True))]
    return [*out, section[-1]]


def _stations(rows, n: int) -> list[float]:
    """Return n + 1 places along a loft, closer together towards its ends, where it curves most."""
    a, b = rows[0][0], rows[-1][0]
    return [a + (b - a) * (0.5 - 0.5 * math.cos(math.pi * (0.12 + 0.76 * i / n)) - 0.0351) / 0.9298 for i in range(n + 1)]


def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _normal(a, b, c) -> tuple[float, float, float]:
    u, v = _sub(b, a), _sub(c, a)
    n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    d = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) or 1.0
    return (n[0] / d, n[1] / d, n[2] / d)


class Shape:
    """The car as three float arrays: `body` (triangles), `lines` (quads) and `points`."""

    def __init__(self):
        self.tris: list = []            # (position, normal) for each corner
        # Each: a, b, direction at a, at b, normal, width in px, kind, strength.
        self.segs: list = []
        self._loft(BODY, body_at, 44, glass=False)
        self._loft(CABIN, cabin_at, 30, glass=True)
        self._mast()
        self._features()
        self.body = array("f", (c for p, n, g in self.tris for c in (*p, *n, g)))
        self.lines = array("f")
        for a, b, da, db, n, width, kind, k in self.segs:
            for p, d, side in ((a, da, -1.0), (b, db, -1.0), (b, db, 1.0), (a, da, -1.0), (b, db, 1.0), (a, da, 1.0)):
                self.lines.extend((*p, *d, *n, side, width, kind, k))
        self.points = self._scan()

    # the body --------------------------------------------------------------
    def _loft(self, rows, section, n: int, glass: bool) -> None:
        zs = _stations(rows, n)
        rings = [[(x, y, z) for x, y in fine(section(z))] for z in zs]
        g = 1.0 if glass else 0.0
        # A normal for each corner of the net, so that light runs smoothly over it.
        m = len(rings[0])
        normals = []
        for i in range(len(rings)):
            row = []
            for j in range(m):
                along = _sub(rings[min(i + 1, n)][j], rings[max(i - 1, 0)][j])
                up = _sub(rings[i][min(j + 1, m - 1)], rings[i][max(j - 1, 0)])
                row.append(_normal((0, 0, 0), up, along) if j < m - 1 else (0.0, *_unit2(along)))
            normals.append(row)
        for i in range(n):
            for j in range(m - 1):
                quad = [(rings[a][b], normals[a][b]) for a, b in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))]
                for s in (1.0, -1.0):
                    c = [((p[0] * s, p[1], p[2]), (q[0] * s, q[1], q[2]), g) for p, q in quad]
                    self.tris += [c[0], c[1], c[2], c[0], c[2], c[3]]
        for ring, nz in ((rings[0], -1.0), (rings[-1], 1.0)):            # the flat ends
            for j in range(m - 1):
                (x0, y0, z0), (x1, y1, _z) = ring[j], ring[j + 1]
                self.tris += [((x, y, z0), (0.0, 0.0, nz), g) for x, y in ((x0, y0), (x1, y1), (-x1, y1),
                                                                            (x0, y0), (-x1, y1), (-x0, y0))]

    def _mast(self) -> None:
        """Add the sensor: a low foot and a drum."""
        for r0, y0, r1, y1 in ((0.15, 1.34, 0.105, 1.43), (0.105, 1.43, 0.105, 1.56), (0.105, 1.56, 0.0, 1.575)):
            for i in range(16):
                a, b = math.tau * i / 16, math.tau * (i + 1) / 16
                at = lambda r, y, t: ((r * math.sin(t), y, MAST_Z + r * math.cos(t)), (math.sin(t), 0.3, math.cos(t)), 2.0)
                self.tris += [at(r0, y0, a), at(r0, y0, b), at(r1, y1, b), at(r0, y0, a), at(r1, y1, b), at(r1, y1, a)]

    # the lines -------------------------------------------------------------
    def _path(self, pts, n, width=1.3, kind=LINE, k=1.0, both=True) -> None:
        """Add a line through `pts`. n is one normal, or a function of a point; both draws its mirror image."""
        last = len(pts) - 1
        # Two pieces share the direction of the line where they meet, so there is no gap between them.
        ways = [_sub(pts[min(i + 1, last)], pts[max(i - 1, 0)]) for i in range(last + 1)]
        for i in (0, last):
            if both and abs(pts[i][0]) < 1e-6:          # and so do a half and its mirror image
                ways[i] = (ways[i][0], 0.0, 0.0)
        ways = [tuple(c / (math.hypot(*w) or 1.0) for c in w) for w in ways]
        for i in range(last):
            nn = n(pts[i]) if callable(n) else n
            for s in (1.0, -1.0) if both else (1.0,):
                self.segs.append((*((p[0] * s, p[1], p[2]) for p in (pts[i], pts[i + 1], ways[i], ways[i + 1], nn)), width, kind, k))

    def _along(self, rows, section, j: int, z0: float, z1: float, n: int = 40):
        """Return the line that the j-th point of a section draws from z0 to z1."""
        zs = [z0 + (z1 - z0) * i / n for i in range(n + 1)]
        return [(*section(z)[j], z) for z in zs]

    def _features(self) -> None:
        up, out = (0.35, 0.93, 0.0), (0.98, 0.2, 0.0)
        body, cabin = lambda j, a, b: self._along(BODY, body_at, j, a, b), lambda j, a, b: self._along(CABIN, cabin_at, j, a, b)
        self._path(body(5, -2.36, 2.38), (0.8, 0.6, 0.0), 1.5)                      # shoulder
        self._path(body(2, -2.30, 2.30), out, 1.0, k=0.55)                          # sill
        self._path(cabin(2, -2.0, 1.22), up, 1.5)                                   # roof rail and pillars
        self._path([(x * 1.004, y, z) for x, y, z in cabin(0, -1.75, 1.05)], out, 1.0, k=0.0)
        # The glass meets the deck where the cabin's side passes the body's.
        self._path([(curve(CABIN, z)[2] * 0.995, curve(BODY, z)[1] - 0.015, z) for z in _span(-1.85, 1.16, 30)], up, 1.0, k=0.7)
        for z, k in ((-0.02, 0.55), (-1.02, 0.55)):                                 # pillars between the windows
            s = cabin_at(z)
            self._path([(s[0][0], 0.95, z - 0.02), (s[1][0], s[1][1], z), (s[2][0], s[2][1], z + 0.03)], out, 1.0, k=k)
        for z, back in ((0.42, -1.0), (-1.18, 1.0)):                                # top edges of the windscreen and rear window
            s = cabin_at(z)
            self._path([(x, y, z + back * 0.10 * (x / s[2][0]) ** 2) for x, y in fine(s)[4:]], (0.0, 1.0, 0.0), 1.2)
        s = cabin_at(1.12)
        self._path([(x, y, 1.20 - 0.16 * (x / s[2][0]) ** 2) for x, y in s[2:]], (0.0, 1.0, 0.0), 1.2, k=0.9)
        s = cabin_at(-1.92)
        self._path([(x, y + 0.005, -1.98 + 0.10 * (x / s[2][0]) ** 2) for x, y in s[2:]], (0.0, 1.0, 0.0), 1.2, k=0.9)
        for z in (-2.36, 2.38):                                        # outlines of the ends
            self._path([(x, y, z) for x, y in fine(body_at(z))], (0.0, 0.3, -1.0 if z < 0 else 1.0), 1.2, k=0.8)
        self._path([(*p, -2.27) for p in fine(body_at(-2.27))[10:]], (0.0, 0.8, -0.6), 1.4)       # the lip of the tail
        self._path([(x, 0.0 + body_at(z)[6][1] + 0.004, z) for x, z in ((0.60, 1.30), (0.62, 1.7), (0.52, 2.05))], up, 0.9, k=0.5)
        for zc in WHEELS:
            for r, w, k in ((0.415, 1.3, 0.9), (WHEEL_R, 1.1, 0.7), (0.235, 0.9, 0.55), (0.06, 0.9, 0.5)):
                x = body_at(zc)[3][0] + 0.012 if r > 0.4 else WHEEL_X + 0.045
                circle = [(x, WHEEL_R + r * math.sin(t), zc + r * math.cos(t)) for t in _span(0.0, math.tau, 28)]
                if r > 0.4:                                                         # the arch is open below
                    circle = [(x, y, z) for x, y, z in circle if y > 0.20]
                    circle.sort(key=lambda p: math.atan2(p[1] - WHEEL_R, p[2] - zc))
                self._path(circle, (1.0, 0.0, 0.0), w, k=k)
        # Slices across the car, as thin as the scanner's own traces.
        for i in range(17):
            z = -2.12 + i * 0.27
            s = fine(body_at(z))[4:]
            inside = curve(CABIN, z)[2] if -1.95 < z < 1.15 else 0.0
            self._path([(x, y + 0.002, z) for x, y in s if x >= inside], (0.0, 1.0, 0.0), 0.8, SLICE)
            if inside:
                self._path([(x, y + 0.002, z) for x, y in fine(cabin_at(z))], (0.0, 1.0, 0.0), 0.8, SLICE)
        # The light: one strip across the tail, and a soft wide copy of it. Two short ones ahead.
        def tail(x):
            return (x, 0.835 - 0.03 * (x / 0.8) ** 2, -2.375 + 0.16 * (x / 0.8) ** 4)
        strip = [tail(x) for x in _span(0.0, 0.80, 14)]
        self._path(strip, (0.0, 0.2, -1.0), 16.0, GLOW)
        self._path(strip, (0.0, 0.2, -1.0), 3.0, LAMP)
        self._path([(x, 0.60 + 0.03 * x, 2.36 - 0.42 * (x / 0.8) ** 3) for x in _span(0.42, 0.80, 8)], (0.0, 0.2, 1.0), 2.2, HEAD)
        drum = [(0.107 * math.sin(t), 1.50, MAST_Z + 0.107 * math.cos(t)) for t in _span(0.0, math.tau, 20)]
        self._path(drum, lambda p: (p[0] * 9.0, 0.3, (p[2] - MAST_Z) * 9.0), 2.2, SENSOR, both=False)

    # the points ------------------------------------------------------------
    def _scan(self) -> array:
        """Return points along the lines and in slices over the body: position, normal, kind, rank.

        A rank from 0 to 1 says how early a point is left out as a car gets smaller.
        """
        out = array("f")
        rows = []
        for a, b, _da, _db, n, _w, kind, k in self.segs:
            if kind in (GLOW, SENSOR) or k <= 0.0:
                continue
            d = math.dist(a, b)
            step = 0.045 if kind in (LAMP, HEAD) else 0.075 if kind == LINE else 0.13
            for i in range(max(1, round(d / step))):
                u = (i + 0.5) / max(1, round(d / step))
                rows.append((*(p + (q - p) * u for p, q in zip(a, b)), *n, kind))
        for zc in WHEELS:                       # the treads, which show below the body
            for s in (-1.0, 1.0):
                for y in (0.05, 0.13, 0.21, 0.29):
                    dz = math.sqrt(max(WHEEL_R ** 2 - (WHEEL_R - y) ** 2, 0.0))
                    rows += [(s * (0.70 + 0.045 * i), y, zc + e * dz, 0.0, 0.1, e, SLICE) for i in range(6) for e in (-1.0, 1.0)]
        golden = 0.6180339887498949
        for i, r in enumerate(rows):
            rank = (i * golden) % 1.0
            out.extend((*r, rank * (0.45 if r[6] in (LAMP, HEAD) else 1.0)))
        return out


def _span(a: float, b: float, n: int) -> list[float]:
    return [a + (b - a) * i / n for i in range(n + 1)]


def _unit2(v) -> tuple[float, float]:
    """Return the normal in the middle plane of a line that runs along v: its y and z."""
    d = math.hypot(v[1], v[2]) or 1.0
    s = 1.0 if v[2] >= 0 else -1.0
    return (s * v[2] / d, -s * v[1] / d)
