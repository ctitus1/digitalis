"""SIGNAL: light running down the wires of an endless circuit board, seen from close above it.

The board is made of tiles, a few of each kind, routed once at the start (route). A column of tiles
goes on for ever in z, the way the camera drifts. Wires cross from one tile to the next at fixed
places, so any tile can follow any other. view() says which tiles are in sight.

Nothing is blurred after it's drawn. Each shader knows how far out of focus its own shape is, and
spreads the edge over as many pixels. Only the glow is a picture of its own, a quarter of the size.

The music goes down the wires as it was heard: a wire's light at a distance is its band's level when
the wave that is there now left the camera. The bass throws a front down all of them. In silence a
burst comes by now and then. A wire is a row of cells that stay in place, as the rain's letters do:
the light passes over them, and they go out slowly behind it.

A unit is about a millimetre. The camera is the origin of everything the shaders see, so their
numbers stay small, and what counts on for hours is wrapped here, in doubles.
"""
from __future__ import annotations

import math
import random

from OpenGL import GL

from gl import Floats, compile_program, gl_int
from shaders import ATLAS_COLS, DITHER, FULLSCREEN_VS, GLYPHS, HASH

TILE_W, TILE_L = 12.0, 16.0
SERIALS = 64                            # tiles after which the lights' pattern along a wire repeats
WRAP = SERIALS * TILE_L
ROW = 512                               # the most shapes of one sort in a tile: a texture row
SORTS = 4                               # wires, vias, boxes, letters
FIRST = -7                              # the column furthest left
TILES = 40                              # tiles in sight, at most
WAVE = 10.0                             # how fast the music leaves, in units a second
NOW = 5.0                               # where it starts from: the bottom of the screen
IDLE = (3.1, 4.7, 7.3)                  # and the bursts in silence
SPEED = 0.8                             # how fast the camera drifts in silence
EYE, FOV = 3.5, 34.0                    # height of the camera, its view angle
FAR = 66.0
BIT = 0.5                               # the length of a cell of light
STEP = 0.3                              # how finely its level is worked out along a wire
COLUMNS, SLOTS = 10, 48                 # columns in sight, and the wires' numbers in one
LEVELS = (COLUMNS * SLOTS, 250)         # the size of the levels' picture, from BEHIND the camera on
BEHIND = 8.0
GLOW = 4                                # how many times smaller than the screen the glow is

# Where the wires cross a tile's edge, from the bass to the treble: x, half the width.
POWER = [(0.62, 0.065)]
PAIRS = [(1.45 + 0.62 * i + 0.15 * j, 0.026) for i in range(3) for j in range(2)]
WIDE = [(4.1 + 0.25 * i, 0.034) for i in range(9)]
FINE = [(7.75 + 0.25 * i, 0.028) for i in range(14)]
LANES = POWER + PAIRS + WIDE + FINE
P0, W0, F0 = 1, 1 + len(PAIRS), 1 + len(PAIRS) + len(WIDE)
SILK, METAL = -1.0, -2.0                # in place of a wire's number: a printed line, bare pad
PAD = 200.0                             # added to the number: the bare pad at the end of that wire
PIN = 0.31                              # how far from its chip a wire meets the pin
VIA, LAMP = 0.0, 1.0
BEND = math.tan(math.pi / 8)


def short(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    """Return where a wire from a stops at a via at b: on its ring, or light would show in the hole."""
    k = 1.0 - 0.07 / math.dist(a, b)
    return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k


class Tile:
    """What lies on one tile, in its own coordinates: x from 0 to TILE_W, z from 0 to TILE_L."""

    def __init__(self, seed: int):
        self.rnd = random.Random(seed)
        self.wires: list[tuple] = []        # x0 z0 x1 z1, s0 s1 half-width number
        self.vias: list[tuple] = []         # x z radius number, s 0 0 0
        self.boxes: list[tuple] = []        # x z half-x half-z, height sort, its first wire, how many
        self.letters: list[tuple] = []      # x z size glyph, height strength 0 0
        self.local = len(LANES)                     # the next wire that ends inside the tile

    def path(self, pts: list[tuple[float, float]], hw: float, lane: float, s: list[float] | None = None) -> None:
        """Add a wire through `pts`. Light runs along s, which is z unless given."""
        s = s or [p[1] for p in pts]
        for a, b, sa, sb in zip(pts, pts[1:], s, s[1:]):
            if a != b:
                self.wires.append((*a, *b, sa, sb, hw, lane))

    def lane(self, i: int, *way: tuple[float, float]) -> None:
        """Add wire i of LANES from edge to edge by way of these points."""
        x, hw = LANES[i]
        self.path([(x, 0.0), *way, (x, TILE_L)], hw, i)

    def via(self, x: float, z: float, lane: float = -1.0, r: float = 0.085, s: float | None = None) -> None:
        self.vias.append((x, z, r, lane, z if s is None else s, 0.0, 0.0, 0.0))

    def own(self) -> int:
        """Return a number for a wire that ends inside the tile. They come round again."""
        self.local = self.local + 1 if self.local + 1 < SLOTS else len(LANES)
        return self.local

    def net(self, pts: list[tuple[float, float]], hw: float = 0.03, end: bool = True) -> int:
        """Add a wire that ends inside the tile, in a via unless `end` is False."""
        hole = pts[-1]
        if end:
            pts = [*pts[:-1], short(pts[-2], hole)]
        s, d = [pts[0][1]], 0.0
        for a, b in zip(pts, pts[1:]):
            d += math.dist(a, b)
            s.append(pts[0][1] + d)
        lane = self.own()
        self.path(pts, hw, lane, s)
        if end:
            self.via(*hole, lane, 0.08, s[-1])
        return lane

    def rect(self, x: float, z: float, hx: float, hz: float) -> None:
        c = [(x - hx, z - hz), (x + hx, z - hz), (x + hx, z + hz), (x - hx, z + hz)]
        for a, b in zip(c, c[1:] + c[:1]):
            self.wires.append((*a, *b, 0.0, 0.0, 0.012, SILK))

    def pad(self, x0: float, z0: float, x1: float, z1: float, hw: float, lane: float | None = None, s: float = 0.0) -> None:
        self.wires.append((x0, z0, x1, z1, s, s, hw, METAL if lane is None else PAD + lane))

    def lamp(self, x: float, z: float) -> None:
        self.vias.append((x, z, 0.062, self.own(), z, LAMP, 0.0, 0.0))

    def text(self, x: float, z: float, size: float, n: int, h: float = 0.0, strength: float = 0.5, kana: bool = False) -> None:
        for i in range(n):
            g = self.rnd.randrange(56) if kana and i < n - 2 else 56 + self.rnd.randrange(10)
            self.letters.append((x + i * size * 0.72, z, size, g, h, strength, 2 * x + (n - 1) * size * 0.72, 0.0))

    def part(self, x: float, z: float, along: bool, big: float = 1.0) -> None:
        """Add a two-ended part, as small as they come, along z or across it."""
        a, b = 0.2 * big, 0.11 * big
        hx, hz = (b, a) if along else (a, b)
        self.boxes.append((x, z, hx, hz, 0.11 * big, 1.0 if along else 2.0, 0.0, 0.0))

    def chip(self, x: float, z: float, hx: float, hz: float, h: float, lanes: range) -> None:
        """Add a chip. The light of `lanes` crosses the cells on it, from its pins on one side to the other."""
        self.boxes.append((x, z, hx, hz, h, 0.0, float(lanes.start), float(len(lanes))))
        self.text(x - hx + 0.75, z - hz + 0.36, 0.36, 5, h, 0.75, True)
        if hx > 2.0:
            self.text(x + hx - 1.95, z - hz + 0.36, 0.26, 7, h, 0.5)

    def rows(self) -> list[list[tuple]]:
        self.boxes.sort(key=lambda b: -b[1])            # the far ones first: a near one covers them
        return [self.wires, self.vias, self.boxes, self.letters]


def shifted(t: Tile, lanes: range, dx: float, z0: float, z1: float) -> None:
    """Take a bundle aside by dx at z0 and back at z1, its bends in line so the gaps stay even."""
    mid = sum(LANES[i][0] for i in lanes) / len(lanes)
    for i in lanes:
        x = LANES[i][0]
        k = (x - mid) * BEND * math.copysign(1.0, dx)
        t.lane(i, (x, z0 - k), (x + dx, z0 - k + abs(dx)), (x + dx, z1 + k - abs(dx)), (x, z1 + k))


def meander(t: Tile, i: int, z0: float, z1: float, amp: float, turns: int) -> None:
    """Lengthen wire i with bends, as a board does to make two wires arrive together."""
    x, _ = LANES[i]
    step = (z1 - z0) / (turns * 2)
    c, way = min(0.09, step * 0.45), [(x, z0)]
    e = math.copysign(c, amp)
    for k in range(turns):
        a = z0 + 2 * k * step
        way += [(x, a + step * 0.5 - c), (x + e, a + step * 0.5), (x + amp - e, a + step * 0.5), (x + amp, a + step * 0.5 + c),
                (x + amp, a + step * 1.5 - c), (x + amp - e, a + step * 1.5), (x + e, a + step * 1.5), (x, a + step * 1.5 + c)]
    way.append((x, z1))
    # The light has to leave the bends when its neighbours' does: spread z over the longer way.
    arc = [0.0]
    for a, b in zip(way, way[1:]):
        arc.append(arc[-1] + math.dist(a, b))
    hw = LANES[i][1]
    t.path([(x, 0.0), (x, z0)], hw, i)
    t.path(way, hw, i, [z0 + (z1 - z0) * a / arc[-1] for a in arc])
    t.path([(x, z1), (x, TILE_L)], hw, i)


def through_chip(t: Tile, lanes: range, x: float, z: float, hx: float, hz: float) -> None:
    """Lead a bundle to the pins of a chip at (x, z), and out of its other side."""
    n = len(lanes)
    for j, i in enumerate(lanes):
        lx, hw = LANES[i]
        px = x + (j - (n - 1) / 2) * min(0.34, 2 * (hx - 0.2) / max(1, n - 1))
        for side in (-1, 1):
            edge = z + side * hz
            pin, a, b = edge + side * PIN, edge + side * 0.62, edge + side * (0.62 + abs(px - lx))
            pts = [(lx, 0.0 if side < 0 else TILE_L), (lx, b), (px, a), (px, pin)]
            t.path(pts if side < 0 else pts[::-1], hw, i)
            t.pad(px, edge + side * 0.05, px, edge + side * 0.26, 0.062, i, pin)


def fan(t: Tile, x: float, z: float, hx: float, hz: float, n: int, side: int, reach: float) -> None:
    """Lead the pins of a chip's left or right side out to vias, in steps."""
    for j in range(n):
        pz = z + (j - (n - 1) / 2) * 2 * (hz - 0.3) / max(1, n - 1)
        edge = x + side * hx
        out = edge + side * (0.46 + reach * ((j * 3) % 4) / 4)
        up = 0.16 if j % 2 else -0.16
        lane = t.net([(edge + side * PIN, pz), (out, pz), (out + side * 0.16, pz + up)])
        t.pad(edge + side * 0.05, pz, edge + side * 0.26, pz, 0.062, lane, pz)


def stitched(t: Tile, x: float, z0: float, z1: float, step: float) -> None:
    for k in range(int((z1 - z0) / step) + 1):
        t.via(x, z0 + k * step, -1.0, 0.055)


def parts(t: Tile, x: float, z: float, nx: int, nz: int, dx: float, dz: float) -> None:
    """Add a block of small parts, each with a short wire to a via."""
    for a in range(nx):
        for b in range(nz):
            if t.rnd.random() < 0.12:
                continue
            px, pz = x + a * dx, z + b * dz
            t.part(px, pz, True)
            t.net([(px, pz + 0.18), (px, pz + 0.42), (px + 0.13, pz + 0.55)], 0.026)


def strew(t: Tile, x0: float, x1: float, z0: float, z1: float, n: int) -> None:
    """Fill a gap between bundles with what a board has there, in `n` steps along z."""
    step = (z1 - z0) / n
    for k in range(n):
        x, z, what = x0 + (x1 - x0) * t.rnd.uniform(0.25, 0.75), z0 + (k + 0.5) * step, t.rnd.random()
        if what < 0.30:
            t.part(x, z, t.rnd.random() < 0.7)
            t.net([(x, z + 0.18), (x, z + 0.4), (x + 0.12, z + 0.52)], 0.022)
            t.net([(x, z - 0.18), (x, z - 0.36), (x - 0.12, z - 0.48)], 0.022)
        elif what < 0.48:
            t.lamp(x, z)
            t.rect(x, z, 0.13, 0.19)
        elif what < 0.66:
            for j in range(3):
                t.via(x + (j - 1) * 0.2, z + (j - 1) * 0.2 * BEND, -1.0, 0.055)
        elif what < 0.8:
            t.text(x - 0.2, z, 0.2, 4, 0.0, 0.55, True)
        elif what < 0.93:
            a = min(1.2, step * 0.8)
            lane = t.net([(x, z - a / 2 + 0.07), (x, z), (x + 0.18, z + 0.18), (x + 0.18, z + a / 2)], 0.022)
            t.via(x, z - a / 2, lane, 0.07, z - a / 2)


def route() -> list[Tile]:
    """Return the tiles: the first few are quiet, the others carry a chip or a block of parts."""
    out = []
    pairs, wide, fine = range(P0, W0), range(W0, F0), range(F0, len(LANES))

    def plain(t: Tile, *groups) -> None:
        for g in groups:
            for i in g:
                t.lane(i)

    # 0: wires, one bundle steps aside
    t = Tile(1)
    plain(t, range(1), pairs, fine)
    shifted(t, wide, 0.75, 4.0, 13.0)
    stitched(t, 3.55, 1.0, 15.0, 1.0)
    parts(t, 4.05, 6.6, 1, 4, 0.5, 1.05)
    t.text(3.62, 12.1, 0.22, 3)
    strew(t, 6.3, 7.6, 0.5, 4.0, 3)
    strew(t, 6.3, 7.6, 12.0, 15.5, 3)
    out.append(t)
    # 1: both bundles meet and part again
    t = Tile(2)
    plain(t, range(1), pairs)
    shifted(t, wide, 0.8, 2.2, 11.0)
    shifted(t, fine, 0.35, 6.5, 14.0)
    stitched(t, 3.6, 0.5, 15.5, 0.5)
    stitched(t, 7.42, 11.6, 15.6, 0.5)
    strew(t, 3.7, 4.6, 3.6, 9.4, 5)
    strew(t, 6.3, 7.6, 12.2, 15.5, 2)
    out.append(t)
    # 2: a processor on the fine bundle, its sides let out to vias
    t = Tile(3)
    plain(t, range(1), pairs)
    x, z, hx, hz = 8.9, 8.2, 2.35, 2.35
    through_chip(t, fine, x, z, hx, hz)
    fan(t, x, z, hx, hz, 13, -1, 0.5)
    for i in wide:
        lx = LANES[i][0]
        k = (lx - LANES[W0][0]) * BEND
        t.lane(i, (lx, 2.6 + k), (lx - 0.7, 3.3 + k), (lx - 0.7, 13.2 - k), (lx, 13.9 - k))
    t.chip(x, z, hx, hz, 0.34, fine)
    t.rect(x, z, hx + 0.42, hz + 0.42)
    strew(t, 6.2, 7.5, 0.4, 4.6, 3)
    strew(t, 6.2, 7.5, 12.0, 15.6, 3)
    out.append(t)
    # 3: pairs that take the long way, and small parts
    t = Tile(4)
    plain(t, range(1), wide, fine)
    for n, i in enumerate(pairs):
        if n % 2 == 0:
            meander(t, i, 3.0 + 0.6 * n, 9.2 + 0.6 * n, -0.33, 9)
        else:
            t.lane(i)
    stitched(t, 3.6, 0.6, 15.4, 0.74)
    strew(t, 6.3, 7.6, 0.4, 15.6, 11)
    out.append(t)
    # 4: two memory chips on the wide bundle
    t = Tile(5)
    plain(t, range(1), pairs, fine)
    through_chip(t, wide, 5.2, 4.4, 1.62, 1.15)
    for i in wide:                              # from the first chip straight to the second
        t.wires = [w for w in t.wires if not (w[7] == i and w[1] > 5.6)]
    n = len(wide)
    for j, i in enumerate(wide):
        px = 5.2 + (j - (n - 1) / 2) * min(0.34, 2 * 1.42 / (n - 1))
        lx, hw = LANES[i]
        t.path([(px, 5.55 + PIN), (px, 9.95 - PIN)], hw, i)
        t.path([(px, 12.25 + PIN), (px, 12.87), (lx, 12.87 + abs(px - lx)), (lx, TILE_L)], hw, i)
        for e, s in ((9.95, -1), (12.25, 1)):
            t.pad(px, e + s * 0.05, px, e + s * 0.26, 0.062, i, e + s * PIN)
    for z in (4.4, 11.1):
        t.chip(5.2, z, 1.62, 1.15, 0.26, wide)
        t.rect(5.2, z, 1.75, 1.55)
    strew(t, 3.1, 3.55, 6.0, 9.6, 3)
    strew(t, 7.0, 7.6, 2.0, 14.0, 8)
    out.append(t)
    # 5: the wide bundle dives to another layer under a field of parts
    t = Tile(6)
    plain(t, range(1), pairs, fine)
    for j, i in enumerate(wide):
        lx, hw = LANES[i]
        a, b = 3.2 + 0.42 * (j % 3), 12.6 - 0.42 * (j % 3)
        t.path([(lx, 0.0), (lx, a - 0.07)], hw, i)
        t.path([(lx, b + 0.07), (lx, TILE_L)], hw, i)
        t.via(lx, a, i, 0.09)
        t.via(lx, b, i, 0.09)
    parts(t, 4.2, 5.4, 4, 5, 0.6, 1.2)
    t.text(4.2, 11.4, 0.24, 4)
    stitched(t, 7.4, 0.5, 15.5, 1.0)
    out.append(t)
    # 6: nothing but wires
    t = Tile(7)
    plain(t, range(1), pairs, wide, fine)
    stitched(t, 3.6, 0.5, 15.5, 1.0)
    stitched(t, 7.35, 0.5, 15.5, 1.0)
    strew(t, 6.2, 7.2, 0.4, 15.6, 8)
    out.append(t)
    return out


# Which tile lies at column c, row k of the board: the quiet ones more often, and never the same
# one twice in a column.
QUIET, BUSY = (0, 1, 6, 3), (2, 4, 5)


def _hash(a: int, b: int) -> int:
    v = (a * 0x9E3779B1 ^ b * 0x85EBCA77) & 0xFFFFFFFF
    v = ((v ^ v >> 15) * 0x2C1B3C6D) & 0xFFFFFFFF
    v = ((v ^ v >> 12) * 0x297A2D39) & 0xFFFFFFFF
    return v ^ v >> 15


def pick(c: int, k: int) -> int:
    h = _hash(c + 1000, k)
    if (k + 2 * c) % 3 == 0:
        return BUSY[(k // 3 + c + h % 2) % 3]
    return QUIET[(k + h % 2 * 2 + c) % 4]


# ════════════════════════════════════════════════════════════════════ shaders
COMMON = HASH + """
uniform vec2 uRes;
uniform vec3 uR, uU, uF;                // the camera's axes, x right, y up out of the board, z along the wires
uniform float uEye, uFl;                // its height; focal length (px)
uniform float uFocus, uBlur;            // what distance is sharp, and how fast the rest isn't (px)
const float FAR = FAR_UNITS, PAD = PAD_UNITS;
float blurAt(float z) { return max(0.75, uBlur * abs(1.0 / z - 1.0 / uFocus)); }
float fogAt(float z) { return 1.0 - smoothstep(FAR * 0.30, FAR * 0.95, z); }
// near the lens what isn't lit sinks into the dark, or it would be the strongest thing in the picture
float restAt(float iz) { return 1.0 - 0.42 * smoothstep(0.03, 0.14, iz - 1.0 / uFocus); }
"""
# The levels of light in every wire, worked out once a frame: a texel is one wire (across) for STEP
# units of it (up). Only the bits themselves are left to the wires' own pixels, which are many.
LEVELS_FS = HASH + """
out vec4 outColor;
uniform float uCamS, uIdle[3], uMusic, uHistHead, uGain[20];
uniform highp sampler2D uHist;          // R the spectrum, G a flash at each kick, the last 4.2 s of both
const float STEP = STEP_UNITS, WRAP = WRAP_UNITS, WAVE = WAVE_UNITS, LANE_N = LANE_COUNT;
void main() {
    float col = floor(gl_FragCoord.x / SLOT_COUNT), lane = floor(gl_FragCoord.x) - col * SLOT_COUNT;
    float d = gl_FragCoord.y * STEP - BEHIND_UNITS, s = d + uCamS;
    float key = lane * 1.37 + col * 23.7, h = h11(key), group = h11(floor(lane / 3.0) * 5.3 + col * 11.1);
    // a burst by itself: one in most of the 64-unit stretches, some coming, some going
    float u = (group < 0.5 ? 1.0 : -1.0) * s - (h < 0.33 ? uIdle[0] : h < 0.7 ? uIdle[1] : uIdle[2]);
    float q = u / 64.0 + h11(key + 3.3), cell = mod(floor(q), WRAP / 64.0);
    float hc = h21(vec2(cell, key + 1.9));
    float behind = 30.0 + 32.0 * h21(vec2(cell, key + 7.7)) - fract(q) * 64.0;
    float env = hc < 0.72 && behind > 0.0 ? exp(-behind / (1.6 + 10.0 * hc * hc)) * smoothstep(28.0, 20.0, behind) * smoothstep(0.0, 0.7, behind) : 0.0;
    float lv = 0.0, kick = 0.0;
    if (uMusic > 0.002) {
        bool own = lane > LANE_N - 0.5;                                      // a wire that ends inside a tile
        float band = own ? 19.0 * h : 19.0 * lane / (LANE_N - 1.0);
        float t = max(d - NOW_UNITS, 0.0) / WAVE;                                  // how long ago this light left
        float bin = mod(col, 2.0) < 0.5 ? 20.0 + band : 19.0 - band;         // the two channels take turns
        bin = (bin + 0.5) / 40.0;
        // a cell lights up at once and goes out slowly: what passed it just before still counts. A kick's
        // tail is longer than its flash
        for (int k = 0; k < 5; k++) {
            vec2 was = textureLod(uHist, vec2(bin, (uHistHead - t * 60.0 - float(k) * 4.0 + 0.5) / 256.0), 0.0).rg;
            lv = max(lv, was.r * exp(-float(k) * 0.37));
            kick = max(kick, was.g * exp(-float(k) * 0.24));
        }
        lv = pow(min(1.0, lv * uGain[int(band)]), 1.5) * (own ? 0.6 : 0.95) * exp(-max(d, 0.0) * 0.012);
        kick *= mix(1.0, 0.25, band / 19.0) * (0.55 + 0.45 * h) * exp(-t * 0.4);
        float heard = uMusic * smoothstep(3.75, 3.2, t);
        lv *= heard;
        kick *= heard;
    }
    outColor = vec4(env, lv, kick, 1.0);
}
"""
# The light at one place, for a wire's pixel and for a via. The cells don't run along with the light.
# At 30 fps they would go more than half their length in a frame, and seem to flicker or to run back.
LIGHT = """
uniform float uOut, uMusic;
uniform sampler2D uLevels;
const float BIT = BIT_UNITS, WRAP = WRAP_UNITS;
float keyOf(float lane, float col) { return lane * 1.37 + col * 23.7; }
// cells of light, on where `level` is above the cell's own threshold. u counts them, soft is the blur in cells
float cells(float u, float key, float level, float soft) {
    float h = h21(vec2(mod(floor(u), WRAP / BIT), key)), f = fract(u);
    // the threshold goes slowly up and down, so a held note doesn't stand still
    float th = 0.06 + 0.9 * abs(2.0 * fract(h + uOut / WRAP * 12.0) - 1.0);
    float e = clamp(soft, 0.04, 0.5);
    float shape = smoothstep(max(0.0, 0.10 - e), 0.10 + e, f) * smoothstep(min(1.0, 0.90 + e), 0.90 - e, f);
    return mix(smoothstep(th - 0.10, th + 0.10, level) * shape, level * 0.8, smoothstep(0.4, 1.6, soft));
}
// the light in a wire at s along the pattern and d from the camera. x: how bright, y: how hot
vec2 lightAt(float s, float d, float lane, float col, float key, float soft) {
    vec3 e = textureLod(uLevels, vec2((col * SLOT_COUNT + lane + 0.5) / LEVELS_W, (d + BEHIND_UNITS) / STEP_UNITS / LEVELS_H), 0.0).rgb;
    vec2 l = vec2(0.0);
    float lv = max(max(e.x * (1.0 - 0.6 * uMusic), e.y), e.z * 0.85);
    if (lv > 0.004) {
        l.x = cells(s / BIT, key, lv, soft) * (0.3 + 0.7 * lv);
        l.y = l.x * lv * 0.8;
    }
    // a kick's front fills the wire. Behind it the cells go out one by one
    float front = e.z * smoothstep(0.35, 0.85, e.z);
    return max(l, vec2(front, front * front));
}
"""
VERT = COMMON + """
uniform highp sampler2D uTiles;         // the shapes of each kind of tile, two texels each
uniform vec4 uAt[TILE_COUNT];           // a tile in sight: x and z of its corner, its kind + 8 if mirrored, row + 100 * column
uniform int uRow, uEach;                // which sort of shape, and how many a tile has room for
int nTile, nShape;
vec4 A, B;
vec2 org; float mir, serial, column;
void fetch() {
    int id = gl_VertexID / 6;
    nTile = id / uEach; nShape = id - nTile * uEach;
    vec4 t = uAt[nTile];
    mir = t.z > 7.5 ? 1.0 : 0.0;
    int kind = int(t.z - 8.0 * mir + 0.5);
    org = t.xy;
    column = floor(t.w / 100.0); serial = t.w - 100.0 * column;
    A = texelFetch(uTiles, ivec2(nShape * 2, kind * 4 + uRow), 0);
    B = texelFetch(uTiles, ivec2(nShape * 2 + 1, kind * 4 + uRow), 0);
}
float wx(float x) { return org.x + mix(x, 12.0 - x, mir); }
vec3 toView(vec3 p) { p.y -= uEye; return vec3(dot(p, uR), dot(p, uU), dot(p, uF)); }
vec2 toPx(vec3 v) { return uRes * 0.5 + v.xy * uFl / v.z; }
vec2 corner() { int c = gl_VertexID % 6; return vec2(c == 1 || c == 2 || c == 4 ? 1.0 : -1.0, c == 2 || c == 4 || c == 5 ? 1.0 : -1.0); }
void put(vec2 px) { gl_Position = vec4(px / uRes * 2.0 - 1.0, 0.0, 1.0); }
void nowhere() { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); }
"""
FRAG = COMMON + DITHER + """
uniform vec3 uBg, uBg2, uN3, uN4, uN5, uN6, uN7, uN9, uAcc, uHead, uHot;
uniform float uDim;
uniform sampler2D uGlow;
out vec4 outColor;
vec3 rd; float Z; vec2 P, Px, Py;       // this pixel's ray; how far and where it meets the board; that per px
bool onBoard() {
    vec2 c = (gl_FragCoord.xy - uRes * 0.5) / uFl;
    rd = uF + c.x * uR + c.y * uU;
    if (rd.y > -0.004) return false;
    Z = uEye / -rd.y;
    P = rd.xz * Z;
    vec3 rx = uR / uFl, ry = uU / uFl;
    Px = rx.xz * Z + rd.xz * (Z * Z / uEye * rx.y);
    Py = ry.xz * Z + rd.xz * (Z * Z / uEye * ry.y);
    return true;
}
float pxPer(vec2 n) { return 1.0 / max(length(vec2(dot(n, Px), dot(n, Py))), 1e-6); }   // px to a unit along n
float edge(float x) { return smoothstep(-1.0, 1.0, x); }
vec2 edge2(vec2 x) { return smoothstep(vec2(-1.0), vec2(1.0), x); }
// what changes slowly over the screen, from BLUR_FS: the glow and its heat, how light the varnish is,
// how much metal reflects
vec4 air() { return texture(uGlow, gl_FragCoord.xy / uRes); }
vec3 board(vec4 a) { return mix(uBg * 0.86, mix(uBg, uBg2, 0.4), a.b); }
vec3 glow(vec4 a) { return uAcc * a.r + uHead * a.g * 0.5; }
vec3 ink(vec2 l) { return mix(uAcc, uHot, clamp(l.y, 0.0, 1.0)); }
vec4 done(vec3 c) { return vec4(dither8(c * uDim), 1.0); }
"""
BOARD_FS = FRAG + """
void main() {
    vec4 a = air();
    outColor = done(board(a) + glow(a));
}
"""
# A straight wire stays straight on the screen, so all but its light is worked out there. Its width
# changes evenly from end to end, and so does 1 / distance.
WIRE_VS = VERT + LIGHT + """
out vec2 vAt;                           // along the wire from its first end, and across it (px)
flat out vec4 vEnd;                     // half-widths at both ends (px), 1 / distance at both
flat out vec4 vLine;                    // length (px), s at both ends, wire
flat out vec4 vCap;                     // how much shorter than wide its round ends are; column; from s to the camera's
flat out float vKey;
flat out vec2 vSkew;                    // what is square to it on the board leans on the screen: along by across
flat out float vRate;                   // cells to a px, times distance squared
// how far a round end of half-width w reaches, blurred over r (px). See WIRE_FS for its shape
float endAt(float w, float r, float cap) { return (w + r) / min(1.0, mix(cap, 1.0, smoothstep(0.2, 0.8, r / w))); }
void main() {
    fetch();
    if (B.z <= 0.0) { nowhere(); return; }
    vec2 a = vec2(wx(A.x), org.y + A.y), b = vec2(wx(A.z), org.y + A.w);
    vec3 va = toView(vec3(a.x, 0.0, a.y)), vb = toView(vec3(b.x, 0.0, b.y));
    vec2 s = B.xy, n = normalize(vec2(a.y - b.y, b.x - a.x)) * B.z;
    const float NEAR = 1.2;
    if ((va.z < NEAR && vb.z < NEAR) || (va.z > FAR * 0.88 && vb.z > FAR * 0.88)) { nowhere(); return; }
    float len = distance(a, b), k = (NEAR - va.z) / (vb.z - va.z);
    if (va.z < NEAR) { va = mix(va, vb, k); s.x = mix(s.x, s.y, k); len *= 1.0 - k; }
    else if (vb.z < NEAR) { vb = mix(va, vb, k); s.y = mix(s.x, s.y, k); len *= k; }
    vec2 pa = toPx(va), pb = toPx(vb), d = pb - pa;
    float px = max(length(d), 1e-3);
    d /= px;
    vec2 e = vec2(-d.y, d.x), iz = 1.0 / vec2(va.z, vb.z);
    vec3 vn = vec3(n.x * uR.x + n.y * uR.z, n.x * uU.x + n.y * uU.z, n.x * uF.x + n.y * uF.z);
    vec2 na = toPx(va + vn) - pa, nb = toPx(vb + vn) - pb, w = vec2(dot(na, e), dot(nb, e));
    w = vec2(w.x < 0.0 ? -1.0 : 1.0, w.y < 0.0 ? -1.0 : 1.0) * max(abs(w), 1e-3);
    vSkew = clamp(vec2(dot(na, d), dot(nb, d)) / w, -4.0, 4.0);
    w = abs(w);
    vEnd = vec4(w, iz);
    vLine = vec4(px, s, B.w);
    vCap = vec4(w / (B.z * px / len * vec2(iz.x / iz.y, iz.y / iz.x)), column, org.y);
    vRate = abs(s.y - s.x) / px * iz.x * iz.y / BIT;
    vKey = keyOf(B.w >= PAD ? B.w - PAD : B.w, column);
    vec2 c = corner();
    bool end = c.y > 0.0;
    float r = end ? w.y + blurAt(vb.z) : w.x + blurAt(va.z);
    float reach = end ? endAt(w.y, blurAt(vb.z), vCap.y) : endAt(w.x, blurAt(va.z), vCap.x);
    vAt = vec2(end ? px + reach : -reach, c.x * r);
    put(pa + d * vAt.x + e * vAt.y);
}
"""
WIRE_FS = FRAG + LIGHT + """
in vec2 vAt;
flat in vec4 vEnd, vLine, vCap;
flat in float vKey;
flat in vec2 vSkew;
flat in float vRate;
uniform int uOnlyLight;
uniform float uCamS;
void main() {
    float t = clamp(vAt.x / vLine.x, 0.0, 1.0), iz = mix(vEnd.z, vEnd.w, t), w = mix(vEnd.x, vEnd.y, t);
    float r = max(0.75, uBlur * abs(iz - 1.0 / uFocus)), past = max(-vAt.x, vAt.x - vLine.x), dist = abs(vAt.y);
    // its round end lies on the board where it's sharp, and is round on the screen where it isn't
    if (past > 0.0) dist = length(vec2(dist, past * mix(vAt.x < 0.0 ? vCap.x : vCap.y, 1.0, smoothstep(0.2, 0.8, r / w))));
    float cov = edge((w - dist) / r) - edge((-w - dist) / r);
    if (cov <= 0.002) discard;
    cov *= fogAt(1.0 / iz);
    bool pad = vLine.w >= PAD;
    float lane = pad ? vLine.w - PAD : vLine.w;
    vec2 l = vec2(0.0);
    if (lane >= 0.0) {
        // a bit's ends lie on the board, but not where it's blurred: there they'd be long thin streaks
        float lean = mix(vSkew.x, vSkew.y, t) * smoothstep(1.6, 0.5, r / w);
        t = clamp((vAt.x - vAt.y * lean) / vLine.x, 0.0, 1.0);
        iz = mix(vEnd.z, vEnd.w, t);
        float s = mix(vLine.y, vLine.z, t * vEnd.w / iz) + vCap.w;
        l = lightAt(s + uCamS, s, lane, vCap.z, vKey, max(r, 1.0) * vRate * sqrt(1.0 + lean * lean) / (iz * iz));
        l *= 1.0 - 0.58 * smoothstep(0.015, 0.09, r / uBlur);       // near the lens: large, so not loud too
    }
    if (uOnlyLight == 1) { outColor = vec4(l.x * cov, l.x * l.y * cov, 0.0, 1.0); return; }
    vec4 a = air();
    vec3 c = lane < -1.5 || pad ? mix(uN7, uN9, 0.7 * a.a) : uN6;
    if (vLine.w > -0.5 && !pad) {
        // copper under varnish, with a lit edge where it's sharp
        float rim = smoothstep(0.35, 1.0, vAt.y / max(w, 0.5)) * smoothstep(3.0, 1.0, r);
        c = mix(uN4, uN6, 0.15 + 0.75 * a.a) + (uN7 - uN5) * rim * (0.5 + 1.1 * a.a);
    }
    c = mix(board(a), c, cov * restAt(iz)) + glow(a);
    // the light: its middle is hot, its edge the mode's colour
    float core = clamp(1.0 - vAt.y * vAt.y / max(w * w, 1.0), 0.0, 1.0) * smoothstep(6.0, 1.5, r);
    vec3 li = ink(vec2(l.x, l.y * (0.6 + 0.4 * core) + 0.28 * core * l.x * l.x));
    outColor = vec4(mix(c, li, min(1.0, l.x * cov * 1.2)) * uDim, 1.0);     // no dither: a wire is too thin to show steps
}
"""
VIA_VS = VERT + LIGHT + """
flat out vec4 vAt;                      // centre (board), centre (px)
flat out vec4 vR;                       // radius, distance, light, heat
void main() {
    fetch();
    if (A.z <= 0.0) { nowhere(); return; }
    vec2 a = vec2(wx(A.x), org.y + A.y);
    vec3 v = toView(vec3(a.x, 0.0, a.y));
    if (v.z < 1.2 || v.z > FAR) { nowhere(); return; }
    vec2 px = toPx(v);
    vec2 l = A.w < 0.0 ? vec2(0.0) : lightAt(B.x + serial * 16.0, B.x + org.y, A.w, column, keyOf(A.w, column), 1.5);
    if (B.y > 0.5) {                    // a lamp breathes by itself, and takes a kick as it passes
        float h = h21(vec2(A.w + serial * 1.7, column));
        l = vec2(max(l.x, 0.30 + 0.45 * pow(0.5 + 0.5 * sin(uOut * 6.2831853 / WRAP * (floor(h * 5.0) + 3.0) + h * 40.0), 3.0)), l.y + 0.25);
    }
    vAt = vec4(a, px); vR = vec4(A.z, v.z, l);
    float r = A.z * uFl / v.z + blurAt(v.z) + 2.0;
    put(px + corner() * r);
}
"""
VIA_FS = FRAG + """
flat in vec4 vAt, vR;
uniform int uOnlyLight;
void main() {
    if (!onBoard()) discard;
    vec2 q = P - vAt.xy;
    float rho = max(length(q), 1e-4), k = pxPer(q / rho);
    float r = blurAt(vR.y), R = vR.x * uFl / vR.y;
    // sharp, a ring that lies on the board. Far out of focus, a round disc of the same light
    float o = smoothstep(0.35, 1.3, r / R);
    float dist = mix(rho * k, length(gl_FragCoord.xy - vAt.zw), o);
    float Rk = mix(vR.x * k, sqrt(R * R + r * r), o), soft = mix(r, max(0.9, Rk * 0.22), o);
    float disc = edge((Rk - dist) / soft);
    if (disc <= 0.002) discard;
    float hole = edge((vR.x * k * 0.46 - rho * k) / r) * (1.0 - o);
    float gather = min(1.0, 6.0 * R * R / (R * R + r * r)), fog = fogAt(vR.y);
    float rimmed = mix(1.0, 0.55 + 0.45 * smoothstep(0.3, 0.95, dist / Rk), o);
    float lit = vR.z * disc * fog * rimmed;
    if (uOnlyLight == 1) { outColor = vec4(lit * gather, lit * vR.w * gather, 0.0, 1.0); return; }
    vec4 a = air();
    vec3 at = board(a), c = mix(at, mix(uN6, uN9, 0.15 + 0.6 * a.a), disc * fog * rimmed * restAt(1.0 / vR.y) * mix(1.0, 0.20 * min(1.0, 2.0 * R * R / (r * r)), o));
    c = mix(c, uBg * 0.6, hole * fog) + glow(a);
    c = mix(c, max(c, ink(vec2(1.0, vR.w * 0.7 + 0.2))), lit * mix(1.0 - hole, gather * 0.8, o));
    outColor = vec4(c * uDim, 1.0);
}
"""
BOX_VS = VERT + """
flat out vec4 vBox;
flat out vec3 vDie;                     // the chip's first wire, how many, column
flat out vec4 vH;                       // height, sort, distance, mirrored
void main() {
    fetch();
    if (A.z <= 0.0) { nowhere(); return; }
    vec2 c = vec2(wx(A.x), org.y + A.y), lo = vec2(1e6), hi = vec2(-1e6);
    float z = toView(vec3(c.x, 0.0, c.y)).z;
    if (z < -1.0 || z > FAR) { nowhere(); return; }
    float r = 0.0;
    for (int i = 0; i < 8; i++) {
        vec3 v = toView(vec3(c.x + (i % 2 == 0 ? -A.z : A.z), i < 4 ? 0.0 : B.x, c.y + ((i / 2) % 2 == 0 ? -A.w : A.w)));
        v.z = max(v.z, 0.7);
        vec2 p = toPx(v);
        lo = min(lo, p); hi = max(hi, p); r = max(r, blurAt(v.z));
    }
    vBox = vec4(c, A.zw); vH = vec4(B.xy, z, mir); vDie = vec3(B.zw, column);
    put(mix(lo - r - 1.5, hi + r + 1.5, corner() * 0.5 + 0.5));
}
"""
BOX_FS = FRAG + """
flat in vec4 vBox, vH;
flat in vec3 vDie;
uniform sampler2D uLevels;
uniform float uOut, uMusic;
// The die: a grid of cells, two columns for each wire. What lights a cell is what the wire would carry
// there, so the music goes in at the pins of one side and comes out of the other. t is the place on the
// chip's top and k the px to a unit. Returns how much of the pixel is die, a cell, light, and that
// light's heat.
vec3 levelAt(float across, float along) {
    float lane = vDie.x - 0.5 + (vH.w > 0.5 ? vDie.y - across : across);
    return textureLod(uLevels, vec2((vDie.z * SLOT_COUNT + lane + 0.5) / LEVELS_W,
                                    (vBox.y + along + BEHIND_UNITS) / STEP_UNITS / LEVELS_H), 0.0).rgb;
}
// one cell's light and that light's heat
vec2 cellAt(vec2 id, vec2 hf, float up, float cell) {
    id = clamp(id, vec2(0.0), floor(2.0 * hf / cell + 0.5) - 1.0);
    vec3 l = levelAt(floor(id.x * 0.5) + 0.5, up - hf.y + (id.y + 0.5) * cell);
    float h = h21(id + vec2(vDie.z * 7.0, 3.0)), th = 0.05 + 0.75 * h, lv = max(l.x * 0.8, l.y);
    float on = max(smoothstep(th - 0.12, th + 0.2, lv) * (0.3 + 0.7 * lv), l.z * (0.45 + 0.55 * th));
    // with nothing to do it ticks over: now one cell lights up, now another
    float tick = 0.5 + 0.5 * sin(uOut * 6.2831853 / WRAP_UNITS * (12.0 + floor(31.0 * fract(h * 977.0))) + h * 391.0);
    tick *= tick * tick; tick *= tick;
    return vec2(max(on, tick * tick * tick * (0.55 - 0.4 * uMusic)), lv * lv + l.z * l.z * 0.5);
}
vec4 die(vec2 t, vec2 k, float r) {
    const float UP = 0.18;                                  // from the chip's middle: the letters are below
    vec2 hf = vBox.zw - vec2(0.42, 0.50);
    t.y -= UP;
    float cell = hf.x / vDie.y;
    hf.y = floor(hf.y / cell) * cell;
    vec2 e = (abs(t) - hf - 0.10) * k;
    float inside = edge(-max(e.x, e.y) / r);
    if (inside <= 0.002) return vec4(0.0);
    vec2 g = (t + hf) / cell, f = abs(fract(g) - 0.5), wide = r / (cell * k);     // the blur, in cells
    vec2 b = edge2((0.31 - f) / wide) * edge2((hf - abs(t)) * k / r), l;
    float m = max(wide.x, wide.y), o = smoothstep(0.7, 1.5, m);
    if (m < 0.12) l = cellAt(floor(g), hf, UP, cell);
    else {                                                  // blurred, it runs over into the cells beside it
        vec2 id = floor(g - 0.5), n = clamp((fract(g - 0.5) - 0.5) / min(2.0 * wide, vec2(1.0)) + 0.5, 0.0, 1.0);
        l = mix(mix(cellAt(id, hf, UP, cell), cellAt(id + vec2(1.0, 0.0), hf, UP, cell), n.x),
                mix(cellAt(id + vec2(0.0, 1.0), hf, UP, cell), cellAt(id + 1.0, hf, UP, cell), n.x), n.y);
    }
    if (o > 0.0) {                                          // over several, only what they have in common is left
        vec3 v = levelAt(clamp(g.x * 0.5, 0.0, vDie.y), clamp(t.y, -hf.y, hf.y) + UP);
        float lv = max(v.x * 0.8, v.y);
        l = mix(l, vec2(max(lv * lv, v.z * 0.7) + 0.03, lv * lv + v.z * v.z * 0.5), o);
    }
    return vec4(inside, b.x * b.y, l.x, l.y * (1.0 - 0.7 * smoothstep(0.2, 1.0, m)));   // and it isn't as hot
}
void main() {
    if (!onBoard()) discard;
    // the ray runs over the board from here to where it is as high as the box: the box is seen
    // where that stretch meets its footprint, a six-sided shape
    float s = 1.0 - vH.x / uEye;
    vec2 e = P * (s - 1.0), m = P + e * 0.5 - vBox.xy, ed = normalize(e);
    vec2 kk = vec2(pxPer(vec2(1.0, 0.0)), pxPer(vec2(0.0, 1.0)));
    vec2 b = (abs(m) - vBox.zw - abs(e) * 0.5) * kk;
    vec2 en = vec2(-ed.y, ed.x);
    float sl = (abs(dot(m, en)) - dot(vBox.zw, abs(en))) * pxPer(en);
    float sd = max(max(b.x, b.y), sl);
    float r = blurAt(Z);
    float cov = edge(-sd / r) * fogAt(Z);
    if (cov <= 0.002) discard;
    vec2 t = P * s - vBox.xy;
    vec2 td = (abs(t) - vBox.zw) * kk / s;
    float top = max(td.x, td.y), on = edge(-top / r);
    vec4 a = air();
    vec3 g = glow(a);
    vec3 c;
    if (vH.y < 0.5) {
        vec3 side = mix(uBg * 0.7, uN3, 0.4) + g * 1.3;
        vec3 face = mix(uN3, uN4, clamp(0.5 + 0.35 * (t.x + t.y) / vBox.z, 0.0, 1.0)) + (uN5 - uN3) * a.a * 0.7 + g * 0.35;
        c = mix(side, face, on);
        float line = edge((1.0 - abs(top + 0.8)) / max(r, 0.8)) * min(1.0, 1.4 / r);
        c = mix(c, uN9, line * (t.y > 0.0 ? 0.3 : 0.45) * (1.0 + a.a));
        // the dot that marks its first pin
        vec2 dq = (t - vec2(-vBox.z, -vBox.w) - 0.36) * kk / s;
        c = mix(c, uN6, edge((0.09 * kk.x - length(dq * vec2(1.0, kk.x / kk.y))) / r) * 0.9);
        vec4 q = die(t, kk / s, r) * vec4(on, 1.0, 1.0, 1.0);
        if (q.x > 0.0) {
            vec3 dark = mix(uBg * 0.75, uN3, 0.25 + 0.75 * a.a) + uAcc * q.z * 0.10;
            vec3 lit = mix(mix(uN4, uN6, 0.35 + 0.65 * a.a), ink(vec2(1.0, q.w)), min(1.0, q.z * 1.15));
            c = mix(c, mix(dark, lit, q.y), q.x);
        }
    } else {
        float along = vH.y < 1.5 ? (abs(t.y) - vBox.w * 0.56) * kk.y : (abs(t.x) - vBox.z * 0.56) * kk.x;
        float cap = edge(along / s / r);
        c = mix(mix(uN3 * 0.8, uN4, on), mix(uN5, mix(uN7, uN9, 0.3), on), cap) + g * 0.9;
        // small and light, it would be a smudge out of focus
        cov *= restAt(1.0 / vH.z) * mix(1.0, 0.35, smoothstep(0.15, 0.7, r / (min(vBox.z, vBox.w) * uFl / vH.z)));
    }
    outColor = vec4(dither8(c * uDim) * cov, cov);
}
"""
LETTER_VS = VERT + """
flat out vec4 vAt;                      // centre at its height, half the size, glyph
flat out vec3 vH;                       // height, strength, distance
void main() {
    fetch();
    if (A.z <= 0.0) { nowhere(); return; }
    // a mirrored tile keeps its words readable: B.z is where a word starts plus where it ends
    vec2 c = vec2(wx(A.x), org.y + A.y);
    if (mir > 0.5) c.x = org.x + 12.0 - B.z + A.x;
    float z = toView(vec3(c.x, B.x, c.y)).z;
    if (z < 1.5 || z > 34.0) { nowhere(); return; }
    vec2 lo = vec2(1e6), hi = vec2(-1e6);
    for (int i = 0; i < 4; i++) {
        vec2 p = toPx(toView(vec3(c.x + (i % 2 == 0 ? -0.5 : 0.5) * A.z, B.x, c.y + (i < 2 ? -0.5 : 0.5) * A.z)));
        lo = min(lo, p); hi = max(hi, p);
    }
    vAt = vec4(c, A.zw); vH = vec3(B.xy, z);
    put(mix(lo, hi, corner() * 0.5 + 0.5));
}
"""
LETTER_FS = FRAG + """
flat in vec4 vAt;
flat in vec3 vH;
uniform sampler2D uAtlas;
uniform vec2 uGrid;
void main() {
    if (!onBoard()) discard;
    float s = 1.0 - vH.x / uEye;
    vec2 l = (P * s - vAt.xy) / vAt.z + 0.5;
    if (any(lessThan(l, vec2(0.02))) || any(greaterThan(l, vec2(0.98)))) discard;
    vec2 at = vec2(mod(vAt.w, uGrid.x), floor(vAt.w / uGrid.x));
    float texel = 64.0 / (vAt.z * pxPer(vec2(1.0, 0.0)) / s);
    float g = textureLod(uAtlas, (at + vec2(1.0 - l.x, 1.0 - l.y)) / uGrid, log2(max(1.0, texel * blurAt(vH.z)))).r;
    float a = g * vH.y * fogAt(vH.z);
    outColor = vec4(uN9 * a * uDim, a);
}
"""
BLUR_FS = """
in vec2 vUV;
out vec4 outColor;
uniform sampler2D uTex;
uniform vec2 uStep;
uniform float uAspect, uSheen;
void main() {
    vec4 c = vec4(0.0);
    float n = 0.0;
    for (int i = -10; i <= 10; i++) {
        float x = float(i) / 10.0, w = exp(-x * x * 3.2);
        c += texture(uTex, vUV + uStep * float(i)) * w;
        n += w;
    }
    vec2 at = (vUV * 2.0 - 1.0) * vec2(0.75, 1.0) + vec2(-0.1, 0.15);
    // the reflection of a long lamp somewhere above, at the theme's slant
    float x = (vUV.x * uAspect - 0.364 * vUV.y - uSheen) * 2.6;
    outColor = vec4(c.rg / n, exp(-dot(at, at) * 1.3), exp(-x * x));
}
"""


def _fill(src: str) -> str:
    for k, v in (("FAR_UNITS", FAR), ("PAD_UNITS", PAD), ("WRAP_UNITS", WRAP), ("WAVE_UNITS", WAVE), ("LANE_COUNT", float(len(LANES))),
                 ("BIT_UNITS", BIT), ("STEP_UNITS", STEP), ("NOW_UNITS", NOW), ("SLOT_COUNT", float(SLOTS)),
                 ("BEHIND_UNITS", BEHIND), ("LEVELS_W", float(LEVELS[0])), ("LEVELS_H", float(LEVELS[1])), ("TILE_COUNT", TILES)):
        src = src.replace(k, str(v))
    return src


# Which of base.COLOURS draw() needs.
COLOURS = ("uBg", "uBg2", "uN3", "uN4", "uN5", "uN6", "uN7", "uN9", "uAcc", "uHead", "uA12")


def view(t: float, z: float, aspect: float) -> dict:
    """Return the camera after t seconds and z units of way, the tiles it sees and the lights' clocks."""
    yaw = math.radians(-24.0 + 6.0 * math.sin(t * 0.023) + 2.0 * math.sin(t * 0.061 + 1.0))
    # On an upright screen the view is wider and looks further down, or it would hold a few wires only.
    half = math.radians(FOV) / 2
    wide = max(half, math.atan(0.26 / aspect))
    pitch = math.radians(21.5 + 1.6 * math.sin(t * 0.031 + 2.0)) + wide - half
    eye = EYE + 0.35 * math.sin(t * 0.019 + 0.6)
    x = -3.8 + 1.2 * math.sin(t * 0.017)
    sy, cy, sp, cp = math.sin(yaw), math.cos(yaw), math.sin(pitch), math.cos(pitch)
    right, up, fwd = (cy, 0.0, -sy), (sy * sp, cp, cy * sp), (sy * cp, -sp, cy * cp)
    th = math.tan(wide)
    k0 = math.floor(z / TILE_L)
    tiles = []
    for k in range(k0 - 1, k0 + 6):
        for c in range(FIRST, FIRST + COLUMNS):
            x0, z0 = c * TILE_W - x, k * TILE_L - z
            if _seen(x0, z0, right, up, fwd, th * aspect, eye):
                tiles.append((-(x0 + 6.0) * fwd[0] - (z0 + 8.0) * fwd[2],
                              (x0, z0, pick(c, k) + (8.0 if c % 2 else 0.0), k % SERIALS + 100.0 * (c - FIRST))))
    tiles.sort()                                        # the far ones first, as in Tile.rows
    # The focus wanders between the near wires and the middle ground.
    focus = 12.5 + 3.5 * math.sin(t * 0.047) + 1.2 * math.sin(t * 0.113 + 2.0)
    return {"axes": (right, up, fwd), "eye": eye, "th": th, "focus": focus, "tiles": [q for _, q in tiles[-TILES:]],
            "out": (t * WAVE + z) % WRAP, "way": z % WRAP, "sheen": 0.62 + 0.85 * math.sin(t * 0.055), "idle": [(t * v) % WRAP for v in IDLE]}


def _seen(x0: float, z0: float, right, up, fwd, half: float, eye: float) -> bool:
    """Return whether a tile may be on the screen: not all of it left, right, behind or too far."""
    sides = [0, 0, 0, 0]
    for x, z in ((x0, z0), (x0 + TILE_W, z0), (x0, z0 + TILE_L), (x0 + TILE_W, z0 + TILE_L)):
        d = x * fwd[0] - eye * fwd[1] + z * fwd[2]
        s = x * right[0] + z * right[2]
        m = half * max(d, 0.0) + 0.6
        sides[0] += s < -m
        sides[1] += s > m
        sides[2] += d < 1.2
        sides[3] += d > FAR
    return 4 not in sides


class BoardGL:
    """The GL objects of the scene on one screen. draw() needs a bound VAO."""

    def __init__(self, header: str):
        self.u: dict[tuple[int, str], int] = {}
        self.progs: list[int] = []
        self.texs: list[int] = []
        self.fbos: list[int] = []
        self.size = self.level_fbo = None
        self.floats = Floats()
        try:
            self.levels, self.ground, self.wires, self.vias, self.boxes, self.letters, self.blur = (
                self._program(header, vs, fs) for vs, fs in (
                    (FULLSCREEN_VS, LEVELS_FS), (FULLSCREEN_VS, BOARD_FS), (WIRE_VS, WIRE_FS), (VIA_VS, VIA_FS),
                    (BOX_VS, BOX_FS), (LETTER_VS, LETTER_FS), (FULLSCREEN_VS, BLUR_FS)))
            self._tiles()
            was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
            self.level_tex = self._texture(GL.GL_RGBA8, *LEVELS, GL.GL_UNSIGNED_BYTE)
            self.level_fbo = self._target(self.level_tex)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
        except Exception:
            self.close()
            raise

    def _program(self, header: str, vs: str, fs: str) -> int:
        self.progs.append(compile_program(header, _fill(vs), _fill(fs)))
        return self.progs[-1]

    def _texture(self, inner: int, w: int, h: int, kind: int, data=None, smooth: bool = True) -> int:
        t = GL.glGenTextures(1)
        self.texs.append(t)
        GL.glActiveTexture(GL.GL_TEXTURE3)
        GL.glBindTexture(GL.GL_TEXTURE_2D, t)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, inner, w, h, 0, GL.GL_RGBA, kind, data)
        f = GL.GL_LINEAR if smooth else GL.GL_NEAREST
        for k, v in ((GL.GL_TEXTURE_MIN_FILTER, f), (GL.GL_TEXTURE_MAG_FILTER, f),
                     (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)
        return t

    @staticmethod
    def _target(tex: int) -> int:
        """Return a framebuffer that draws into the texture. It stays bound."""
        f = GL.glGenFramebuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, f)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, tex, 0)
        return f

    def _tiles(self) -> None:
        kinds = [t.rows() for t in route()]
        self.each = [max(len(k[s]) for k in kinds) for s in range(SORTS)]
        if max(self.each) > ROW:
            raise RuntimeError(f"a tile has {max(self.each)} shapes of a sort, and room for {ROW}")
        data = []
        for k in kinds:
            for shapes in k:
                flat = [float(v) for shape in shapes for v in shape]
                data += flat + [0.0] * (ROW * 8 - len(flat))
        self.shapes = self._texture(GL.GL_RGBA32F, ROW * 2, len(kinds) * SORTS, GL.GL_FLOAT, self.floats(data), False)

    def _glow(self, w: int, h: int) -> None:
        """Make the glow's two pictures for a screen of this size: the lights, then blurred twice."""
        if self.size == (w, h):
            return
        if self.fbos:
            GL.glDeleteFramebuffers(len(self.fbos), self.fbos)
            GL.glDeleteTextures(self.glows)
            self.texs = [t for t in self.texs if t not in self.glows]
            self.fbos = []
        self.glow_size = [(w // GLOW, h // GLOW), (w // (2 * GLOW), h // (2 * GLOW)), (w // (2 * GLOW), h // (2 * GLOW))]
        self.glows = [self._texture(GL.GL_RGBA8, *s, GL.GL_UNSIGNED_BYTE) for s in self.glow_size]
        self.fbos = [self._target(t) for t in self.glows]
        self.size = (w, h)

    def close(self) -> None:
        """Free the GL objects. Their context must be current."""
        for p in self.progs:
            GL.glDeleteProgram(p)
        if self.texs:
            GL.glDeleteTextures(self.texs)
        fbos = self.fbos + ([self.level_fbo] if self.level_fbo else [])
        if fbos:
            GL.glDeleteFramebuffers(len(fbos), fbos)
        self.progs, self.texs, self.fbos, self.size, self.level_fbo = [], [], [], None, None
        self.u.clear()

    def loc(self, prog: int, name: str) -> int:
        k = (prog, name)
        if k not in self.u:
            self.u[k] = GL.glGetUniformLocation(prog, name)
        return self.u[k]

    def _use(self, p: int, common: list[tuple]) -> None:
        """Select a program and pass it those of the frame's uniforms that it has."""
        GL.glUseProgram(p)
        for name, put, *values in common:
            at = self.loc(p, name)
            if at >= 0:
                put(at, *values)

    @staticmethod
    def _common(v: dict, music: float, w: float, h: float, col: dict, dim: float) -> list[tuple]:
        """Return the uniforms of a picture w x h px: name, GL call, values."""
        one, three = GL.glUniform1f, GL.glUniform3f
        out = [(n, three, *a) for n, a in zip(("uR", "uU", "uF"), v["axes"], strict=True)]
        out += [(n, three, *rgb) for n, rgb in col.items()]
        out += [(n, one, x) for n, x in (("uEye", v["eye"]), ("uFl", 0.5 * h / v["th"]), ("uFocus", v["focus"]), ("uBlur", 0.034 * h / v["th"]),
                                         ("uDim", dim), ("uOut", v["out"]), ("uCamS", v["way"]), ("uMusic", music))]
        out += [(n, GL.glUniform1i, unit) for n, unit in (("uAtlas", 0), ("uTiles", 3), ("uGlow", 4), ("uLevels", 5))]
        return [*out, ("uRes", GL.glUniform2f, w, h), ("uGrid", GL.glUniform2f, float(ATLAS_COLS), float(math.ceil(len(GLYPHS) / ATLAS_COLS)))]

    def _shapes(self, p: int, sort: int, v: dict) -> None:
        """Draw every shape of one sort in the tiles in sight. One call does them all."""
        n = len(v["tiles"])
        GL.glUniform4fv(self.loc(p, "uAt"), n, self.floats([c for t in v["tiles"] for c in t]))
        GL.glUniform1i(self.loc(p, "uRow"), sort)
        GL.glUniform1i(self.loc(p, "uEach"), self.each[sort])
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, n * self.each[sort] * 6)

    def _levels(self, f: dict, v: dict) -> None:
        """Draw the levels' picture and leave it on texture unit 5."""
        p = self.levels
        GL.glUseProgram(p)
        for n, x in (("uCamS", v["way"]), ("uMusic", f["music"]), ("uHistHead", float(f["head"]))):
            GL.glUniform1f(self.loc(p, n), x)
        GL.glUniform1fv(self.loc(p, "uIdle"), 3, self.floats(v["idle"]))
        GL.glUniform1fv(self.loc(p, "uGain"), 20, self.floats([0.35 + 0.65 / v for v in f["rnorm"]]))
        GL.glUniform1i(self.loc(p, "uHist"), 1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.level_fbo)
        GL.glViewport(0, 0, *LEVELS)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glActiveTexture(GL.GL_TEXTURE5)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.level_tex)
        GL.glActiveTexture(GL.GL_TEXTURE4)

    def draw(self, w: float, h: float, dim: float, col: dict, f: dict, v: dict, atlas: int) -> None:
        """Draw one frame. The music's history must be on texture unit 1 (Scenes._upload_hist).

        Args:
            col: RGB for each name in COLOURS.
            f: The audio frame.
            v: What view() returned.
            atlas: The letters' texture.
        """
        target = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        self._glow(int(w), int(h))
        col = {**{k: c for k, c in col.items() if k != "uA12"}, "uHot": col["uA12"]}
        GL.glActiveTexture(GL.GL_TEXTURE3)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.shapes)
        GL.glActiveTexture(GL.GL_TEXTURE4)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.glows[2])
        self._levels(f, v)
        # the lights alone, small. The brighter of two shapes wins, so a bend isn't brighter than its wire
        gw, gh = self.glow_size[0]
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbos[0])
        GL.glViewport(0, 0, gw, gh)
        GL.glClearColor(0.0, 0.0, 0.0, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendEquation(GL.GL_MAX)
        small = self._common(v, f["music"], float(gw), float(gh), col, 1.0)
        for p, sort in ((self.wires, 0), (self.vias, 1)):
            self._use(p, small)
            GL.glUniform1i(self.loc(p, "uOnlyLight"), 1)
            self._shapes(p, sort, v)
        GL.glDisable(GL.GL_BLEND)
        p = self.blur
        GL.glUseProgram(p)
        GL.glUniform1i(self.loc(p, "uTex"), 4)
        GL.glUniform1f(self.loc(p, "uAspect"), w / h)
        GL.glUniform1f(self.loc(p, "uSheen"), v["sheen"])
        for i, step in ((1, (0.0045, 0.0)), (2, (0.0, 0.0045 * w / h))):
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbos[i])
            GL.glViewport(0, 0, *self.glow_size[i])
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.glows[i - 1])
            GL.glUniform2f(self.loc(p, "uStep"), *step)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.glows[2])
        # the picture
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, target)
        GL.glViewport(0, 0, int(w), int(h))
        full = self._common(v, f["music"], w, h, col, dim)
        self._use(self.ground, full)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glEnable(GL.GL_BLEND)
        for p, sort in ((self.wires, 0), (self.vias, 1)):
            self._use(p, full)
            GL.glUniform1i(self.loc(p, "uOnlyLight"), 0)
            self._shapes(p, sort, v)
        GL.glBlendEquation(GL.GL_FUNC_ADD)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, atlas)
        for p, sort in ((self.boxes, 2), (self.letters, 3)):
            self._use(p, full)
            self._shapes(p, sort, v)
        GL.glDisable(GL.GL_BLEND)
