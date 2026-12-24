"""LiDAR · City: a street built from a laser scanner's points, as a car drives through it.

Nothing here is a model on disk. The street is rows of things at fixed spacings: lots, trees, parked cars. A
vertex shader works out each point from its number in the row, so a frame sends no data to the GPU. The world counts
from the car: draw() works out in doubles which numbers are in sight, and the shader only sees small distances.

A frame:
  1. the buildings' and cars' boxes into a small depth texture, so that points know what hides them
  2. sky and ground over the whole screen, and the buildings as dark masses in the haze
  3. the car, in a picture of its own with a depth of its own, laid over that
  4. the points of the street, then the scanner's own: rings on the road, which the music lifts, and lines on the walls
"""
from __future__ import annotations

import ctypes
import math

from OpenGL import GL

import citycar
from base import camera
from gl import Floats, compile_program, gl_int
from music import Audio
from shaders import AUDIO, EGO_X, FULLSCREEN_VS, HASH

FOV = 46.0
WAKE_S = 1.8                    # s until the city stands, as the scene comes
BLOCK = 84.0                    # a block and its cross street (m)
# Numbers in a row wrap after WRAP, so that a hash gets small integers. It is a multiple of what a block holds of
# anything (7 lots, 12 trees, 3 towers), so the wrap changes only what is picked at random, 48 km away.
WRAP = 4032
LOT, TREE, PARKED, TOWER = 12.0, 7.0, 7.0, 28.0      # spacing of the rows (m)
AHEAD, ONCOMING, WALKERS = 31.0, 38.0, 6.0          # spacing of the moving rows (m)
RINGS, AZIMUTHS = 50, 1500
BEAMS, STEPS = 40, 1000         # the beams above the road, which draw lines on the walls
FACADE, BACK, PARK, CAR, PERSON, SCAN, ROAD = range(7)              # uKind
# What stands still, without the parked cars. Each row: kind, spacing (m), start behind the car (m, below zero is ahead),
# points of each thing, number of things. Every row reaches further than its things are
# built (Solid.far), and a building has at least the points that building() uses at its distance: else they would pop.
ROWS = ((BACK, TOWER, 14.0, 1400, 18), (FACADE, LOT, 8.0, 9000, 6), (FACADE, LOT, -28.0, 8550, 6), (FACADE, LOT, -64.0, 4400, 6),
        (FACADE, LOT, -100.0, 3000, 10), (PARK, TREE, 10.0, 900, 36), (ROAD, BLOCK, 20.0, 5200, 3))
PARKED_CARS, WALKING, PERSON_POINTS = 36, 17, 52
POINTS = RINGS * AZIMUTHS + BEAMS * STEPS + sum(count * n for _k, _s, _b, count, n in ROWS)      # without cars and people

# ════════════════════════════════════════════════════════════════════ GLSL
WORLD = """
uniform vec3 uRow;          // block() for the scanner. Else a row of things: the first one's number, its place ahead of the car (m), the spacing,
                            // which is below zero for a row from its far end
uniform int uKind;
const float RIDE = 0.85;    // how much of the wave's height a car rises with
const float LOT = 12.0, BLOCK = 84.0, WRAP = 4032.0, EGO = -1.75;

uvec3 pcg(uvec3 v) {
    v = v * 1664525u + 1013904223u;
    v.x += v.y * v.z; v.y += v.z * v.x; v.z += v.x * v.y;
    v ^= v >> 16u;
    v.x += v.y * v.z; v.y += v.z * v.x; v.z += v.x * v.y;
    return v;
}
vec3 rnd(float a, float b, float c) { return vec3(pcg(uvec3(uint(a), uint(b), uint(c))) >> 8u) / 16777216.0; }

float number(int i) { return mod(uRow.x + float(i) * sign(uRow.z), WRAP); }
// How far the scan has got with something: 0 out of reach, 1 whole. It begins at `far` and takes 34 m of the way.
float built(float z, float far) { float u = clamp((far - z) / 34.0, 0.0, 1.0); return u * u * (3.0 - 2.0 * u); }

// true if there is a car in this place of a moving row. The one ahead of ours always is.
bool driven(float n, int i, vec4 way) { return rnd(n + 9000.0, 22.0, 0.0).x >= way.z || (i == 0 && way.y > 0.0); }

// A building, seen from its own side of the street: x counts outwards from the middle of the road.
struct Solid { vec3 lo, hi; float step, inset, side, key, far; bool on; };
Solid lot(float n, float side, float z, bool back) {       // n: its number in the row, z: where the lot begins
    Solid s;
    s.side = side;
    s.key = n * 2.0 + (side > 0.0 ? 1.0 : 0.0);
    vec3 r = rnd(s.key, 11.0, back ? 1.0 : 0.0), q = rnd(s.key, 12.0, 5.0);
    if (back) {                                     // a tower behind the first row
        s.lo = vec3(30.0 + 26.0 * r.x, 0.0, z + 2.0 + 6.0 * q.x);
        s.hi = vec3(s.lo.x + 16.0 + 10.0 * q.y, 34.0 + 62.0 * r.y * r.y, s.lo.z + 15.0 + 6.0 * q.z);
        s.on = r.z > 0.22;
        s.far = 175.0 + 30.0 * q.z;
    } else {
        s.lo = vec3(10.6 + 1.6 * floor(r.x * 3.0), 0.0, z + 0.2);
        s.hi = vec3(s.lo.x + 15.0 + 9.0 * r.y, 8.0 + 25.0 * r.z * r.z, z + LOT - 0.2);
        s.on = mod(n, 7.0) < 5.5 && q.x > 0.05;
        s.far = 112.0 + 34.0 * q.y;
    }
    // a tall one steps back above its lower floors
    s.step = s.hi.y > 18.0 && q.z > 0.3 ? floor(s.hi.y * (0.35 + 0.3 * q.x) / 3.6) * 3.6 : s.hi.y;
    s.inset = 1.8;
    return s;
}
Solid solid(int inst, bool back) {
    int i = inst >> 1;
    return lot(number(i), (inst & 1) == 0 ? -1.0 : 1.0, uRow.y + float(i) * uRow.z, back);
}
"""

WAVE = """
// the road's height where the music passes: every kick and note leaves the car as a wave
vec3 wave(vec2 rel) {
    float d = length(rel);
    if (uMusic < 0.001 || d > 58.0) return vec3(0.0);
    // Averaged over neighbouring bands as well as over time: from band to band alone the ground would have cliffs.
    float bf = binAt(rel) - 0.5, rows = max(d - R0, 0.0) / WAVE * 60.0, win = 5.0 + min(d * d * 0.0227, 85.0);
    vec3 snd = vec3(0.0);
    for (int i = -3; i <= 3; i++) {
        float f = float(i), weight = 4.0 - abs(f);
        float t = max(rows + win * (fract(f * 0.618) - 0.5), 0.0);
        snd += weight * vec3(textureLod(uHist, vec2(fract((bf + f * 0.5 + 0.5) / BINS), (uHistHead - t + 0.5) / HIST), 0.0).rg, 1.0);
    }
    snd /= snd.z;
    float v = pow(snd.r, 0.75) * reach(d) * uMusic;
    float h = v * mix(0.9, 3.3, smoothstep(3.5, 13.0, d)) * mix(1.0, 0.35, smoothstep(14.0, 42.0, d));
    return vec3(h, v, snd.g * uMusic);
}
"""

GRAIN = """
// Triangular noise of one 8-bit step, from one hash: the scene is mostly darkness, where steps would show as bands.
vec3 grain(vec3 c) {
    vec3 q = fract(vec3(gl_FragCoord.xyx) * 0.1031);
    q += dot(q, q.yzx + 33.33);
    float t = fract((q.x + q.y) * q.z) * 2.0 - 1.0;
    return c + sign(t) * (1.0 - sqrt(1.0 - abs(t))) / 255.0;
}
"""
HAZE = """
uniform vec3 uBg, uBg2;
// The air: what lies far away goes into it, and it is lightest where the road ends.
vec3 air(float up) { return mix(uBg, uBg2, 0.95 * exp(-abs(up) * 7.0)); }
"""

BOX_VS = AUDIO + WORLD + WAVE + HAZE + """
uniform mat4 uMVP;
uniform vec3 uEye;
uniform vec4 uWay;          // as in POINTS_VS
uniform float uDim;
out vec3 vCol;
const int CORNER[6] = int[6](0, 1, 2, 0, 2, 3);
void main() {
    int face = gl_VertexID / 6, c = CORNER[gl_VertexID % 6];
    vec2 q = vec2(c == 1 || c == 2 ? 1.0 : 0.0, c >= 2 ? 1.0 : 0.0);
    vec3 lo, hi;
    float side = 1.0;
    bool on;
    if (uKind == 3) {                               // a car: body, then cabin
        int i = gl_InstanceID >> 1;
        side = (gl_InstanceID & 1) == 0 ? -1.0 : 1.0;
        float n = number(i), m = mod(n, 12.0), z = uRow.y + (float(i) + 0.5) * uRow.z;
        on = m > 0.5 && m < 8.5 && rnd(n * 2.0 + float(gl_InstanceID & 1), 21.0, 0.0).x > 0.42 && built(z, 105.0) > 0.9;
        bool top = face >= 3;
        float x = 5.8;
        if (uWay.x != 0.0) {
            x = uWay.x; side = 1.0; z = uRow.y + float(gl_InstanceID) * uRow.z;
            on = driven(number(gl_InstanceID), gl_InstanceID, uWay) && built(z, 125.0) > 0.9;
        }
        lo = vec3(x - (top ? 0.6 : 0.84), top ? 0.85 : 0.22, z - (top ? 1.2 : 2.2));
        hi = vec3(x + (top ? 0.6 : 0.84), top ? 1.28 : 0.85, z + (top ? 1.0 : 2.2));
        float lift = wave(vec2(x * side - EGO, z)).x * RIDE;
        lo.y += lift; hi.y += lift;
    } else {
        Solid s = solid(gl_InstanceID, uKind == 1);
        on = s.on;
        lo = s.lo; hi = s.hi;
        float top = s.hi.y * built(s.lo.z, s.far);
        if (face < 3) {                             // the upper part first: the lower one stands before it
            on = on && s.step < s.hi.y && top > s.step;
            lo += vec3(s.inset, s.step, s.inset); hi.z -= s.inset;
            hi.y = top;
        } else hi.y = min(s.step, top);
        // a little inside its own points, so that it never hides them
        lo.xz += 0.15; hi.y -= 0.1;
        side = s.side;
    }
    face = face % 3;
    vec3 p = face == 0 ? vec3(lo.x, mix(lo.y, hi.y, q.y), mix(lo.z, hi.z, q.x))
           : face == 1 ? vec3(mix(lo.x, hi.x, q.x), mix(lo.y, hi.y, q.y), lo.z)
                       : vec3(mix(lo.x, hi.x, q.x), hi.y, mix(lo.z, hi.z, q.y));
    p.x *= side;
    if (face == 2 && uKind != 3 && hi.y > uEye.y) on = false;               // a roof seen from below
    gl_Position = on && hi.y > lo.y ? uMVP * vec4(p, 1.0) : vec4(2.0, 2.0, 2.0, 1.0);
    // The nearest are darker than the air behind them, the far ones have its colour.
    float up = (p.y - uEye.y) / max(length(p.xz - uEye.xz), 1.0);
    vCol = mix(uBg * 0.80, air(up), 1.0 - exp(-length(p - uEye) * 0.0085)) * uDim;
}
"""
BOX_FS = GRAIN + """
in vec3 vCol;
out vec4 outColor;
void main() { outColor = vec4(grain(vCol), 1.0); }
"""

GROUND_FS = GRAIN + HAZE + """
in vec2 vUV;
out vec4 outColor;
uniform vec3 uEye, uR, uU, uF, uGrid2, uAcc;
uniform float uTan, uAspect, uDim, uSweep, uPulse;
void main() {
    vec2 ndc = vUV * 2.0 - 1.0;
    vec3 rd = normalize(uF + ndc.x * uTan * uAspect * uR + ndc.y * uTan * uU);
    vec3 col = air(rd.y);
    if (rd.y < -0.0005) {
        float t = -uEye.y / rd.y;
        vec3 p = uEye + rd * t;
        vec2 d = p.xz - vec2(-1.75, 0.0);
        float r = length(d);
        col = mix(uBg * 0.86, col, 1.0 - exp(-t * 0.016));
        // the scanner's beam: a thin edge that goes round, and the light it leaves behind
        if (r < 60.0) {
            float age = mod(uSweep - atan(d.x, d.y), 6.2831853) / 6.2831853;
            float front = min(age * r * 2.2, 1.0);                // over 3 m or so, for it isn't a sheet of glass
            col += uAcc * front * (0.050 * exp(-age * 22.0) + 0.014 * exp(-age * 5.0)) * smoothstep(1.2, 5.0, r) * exp(-r * 0.055);
        }
        if (r < 9.0) {              // the car's shadow, and the light of its tail on the road
            vec2 q = abs(d) - vec2(0.85, 2.25);
            float sd = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
            col *= 1.0 - 0.62 * smoothstep(0.75, -0.25, sd);
            vec2 b = (d - vec2(0.0, -3.0)) / vec2(1.7, 1.25);
            col += uAcc * exp(-dot(b, b)) * (0.10 + 0.10 * uPulse);
        }
        float ahead = d.y - 2.3;
        if (ahead > 0.0 && ahead < 45.0 && abs(d.x) < 14.0) {              // its lamps
            float beam = exp(-pow(d.x / (0.9 + ahead * 0.20), 2.0)) * smoothstep(0.0, 3.0, ahead) * exp(-ahead * 0.085);
            col += mix(uGrid2, uAcc, 0.12) * beam * 0.40;
        }
    }
    col *= 1.0 - 0.20 * dot(ndc * 0.75, ndc * 0.75);
    outColor = vec4(grain(col * uDim), 1.0);
}
"""

# One vertex is one point of the street. What it belongs to is uKind.
POINTS_VS = HASH + AUDIO + WORLD + WAVE + """
layout(location = 0) in vec3 aPos;      // a car's points (citycar.py); nothing else has data
layout(location = 1) in vec3 aNrm;
layout(location = 2) in vec2 aTag;      // kind, rank
uniform mat4 uMVP;
uniform vec3 uEye;
uniform vec2 uRes;
uniform float uTime, uSweep, uPx, uDim, uSpeed, uPhase;     // uPhase: where the car is in its block (m)
uniform vec4 uWay;                      // moving cars: lane (m), +1 ahead or -1 towards us, how many are absent, brake
uniform float uLead;                    // how far the car ahead is (m)
uniform float uWake;                    // how far from the car the city is there (m), as the scene comes and goes
uniform vec3 uCmap[16], uAcc, uHead;
uniform highp sampler2D uHides;         // the depth of buildings and parked cars, small
uniform highp sampler2D uCar;           // the depth of the car that is followed
uniform ivec4 uCarBox;
out vec4 vCol;
out float vSoft, vSize;

// What a kind of thing says about its point
vec3 P = vec3(0.0);
float X = 0.0;          // its place on the ramp of colours, 0 to 15
float A = 1.0;          // opacity
float S = 1.0;          // size, 1 = a usual return
float LIT = 0.0;        // how much of the accent it takes
bool ON = true;

const float TAU = 6.2831853;

void building(int id, bool back) {
    Solid s = solid(gl_InstanceID, back);
    float H = s.hi.y, up = H * built(s.lo.z, s.far);
    if (!s.on || up <= 0.0 || s.hi.z < -6.0) { ON = false; return; }
    vec3 look = rnd(s.key, 31.0, 0.0);
    float floorH = 3.2 + 0.6 * floor(look.x * 2.0), bay = 1.6 + 0.5 * floor(look.y * 4.0);
    float wide = s.hi.z - s.lo.z, deep = s.hi.x - s.lo.x;
    // Fewer points for a small building, and fewer the further off it is. Those that are left out are the last ones, and
    // each part's points are spread along it by the golden ratio, so any number of them lies evenly.
    float n = float(id), most = back ? 1400.0 : 9000.0, d = max(s.lo.z + 22.0, 24.0);
    if (n > most * (0.2 + 0.8 * H / (back ? 96.0 : 33.0)) * clamp((back ? 130.0 : 36.0) / d, 0.0, 1.0)) { ON = false; return; }
    // Of 8 turns through the 32 parts, 5 go to the side on the street and 3 to the one that faces the camera.
    float part = mod(n, 32.0), turn = floor(n / 32.0), t8 = mod(turn, 8.0);
    bool street = t8 < 5.0;
    turn = floor(turn / 8.0) * (street ? 5.0 : 3.0) + (street ? t8 : t8 - 5.0);
    #define ALONG(from, count) fract((turn * count + part - from) * 0.61803398875 + look.z)
    float g;
    float W = street ? wide : deep, u, v, base;
    bool window = false, edge = false;
    if (part < 4.0) { g = ALONG(0.0, 4.0); u = g < 0.5 ? 0.0 : W; v = fract(g * 2.0) * H; base = 8.0; edge = true; }           // corners
    else if (part < 7.0) { g = ALONG(4.0, 3.0); v = g < 0.5 ? s.step : H; u = fract(g * 2.0) * W; base = 7.5; edge = true; }    // the edges of the roofs
    else if (part < 15.0) {                                                                      // floors
        g = ALONG(7.0, 8.0);
        float s_ = g * floor(H / floorH); v = (floor(s_) + 1.0) * floorH; u = fract(s_) * W; base = 5.2;
    } else if (part < 21.0) {                                                                    // piers
        g = ALONG(15.0, 6.0);
        float s_ = g * floor(W / bay); u = (floor(s_) + 0.5) * W / floor(W / bay); v = fract(s_) * H; base = 4.0;
    } else if (part < 30.0 || back) {                                                            // lit windows, a raster each
        g = ALONG(21.0, 9.0);
        float which = floor(g * floor(1.0 + 0.16 * W * H / (bay * floorH)));
        vec3 w = rnd(s.key, which, street ? 41.0 : 42.0), q = rnd(n, 43.0, 0.0);
        float cols = floor(W / bay);
        u = (floor(w.x * cols) + 0.5 + 0.60 * (floor(q.x * 6.0) / 5.0 - 0.5)) * W / cols + 0.0;
        v = (1.0 + floor(w.y * (floor(H / floorH) - 1.0)) + 0.28 + 0.50 * floor(q.y * 6.0) / 5.0) * floorH;
        base = 6.0 + 5.0 * w.z;
        window = true;
    } else {                                                                                     // the shops' sign band
        g = ALONG(30.0, 2.0);
        v = 3.0 + 0.2 * mod(floor(n / 32.0), 3.0); u = g * W;
        base = fract(u / 5.7) < 0.72 && look.y > 0.35 ? 9.0 : 2.5;
    }
    if (v > H) { ON = false; return; }
    vec3 q = vec3(g, fract(g * 7.31), fract(g * 3.17));
    float in_ = v > s.step + 0.01 ? s.inset : 0.0;
    if (street) { u = clamp(u, in_, W - in_); P = vec3(s.lo.x + in_, v, s.lo.z + u); }
    else        { u = max(u, in_);            P = vec3(s.lo.x + u, v, s.lo.z + in_); }
    if (!street && !back && !edge) base *= 0.8;
    P.x *= s.side;

    // It rises as the scan reaches it, floor by floor behind a bright line, and the line's points still settle.
    float left = up - v;
    if (left < 0.0) { ON = false; return; }
    float front = up < H - 0.05 ? exp(-left * 0.55) : 0.0;
    P += (q - 0.5) * front * vec3(1.6, 1.0, 1.6);
    X = base + (street ? 0.0 : 0.4) + 2.0 * v / 33.0;
    LIT = 0.75 * front;
    S = edge ? 1.05 : 0.92;
    if (back) { A = 0.62; X = min(X, 8.0); }

    // music: each building is a meter of its own band, up to a bright floor
    if (uMusic > 0.001) {
        float lv = band(binAt(vec2(P.x - EGO, max(s.lo.z, 0.5) + 6.0)) - 0.5) * uMusic;
        float top = floor(min(lv * 1.15, 1.0) * H / floorH + 0.5) * floorH;
        float on = step(floorH * 0.5, top);
        float cap = on * exp(-pow((v - top) / 0.35, 2.0));
        X += on * step(v, top) * (window ? 3.0 : 1.2) * (back ? 0.4 : 1.0);
        LIT = max(LIT, cap * (back ? 0.35 : 0.85));
    }
}

void park(int id) {
    int i = gl_InstanceID >> 1;
    float side = (gl_InstanceID & 1) == 0 ? -1.0 : 1.0, n = number(i), m = mod(n, 12.0), key = n * 2.0 + float(gl_InstanceID & 1);
    float z = uRow.y + float(i) * uRow.z + 3.5, up = built(z, 112.0);
    vec3 r = rnd(key, float(id), 51.0), q = rnd(key, float(id), 52.0), k = rnd(key, 53.0, 0.0);
    if (m > 9.5 || up <= 0.0 || z < -9.0) { ON = false; return; }
    bool signal = m == 0.0 || m == 9.0, lamp = m == 2.0 || m == 5.0 || m == 8.0;
    if (lamp) {                                                             // a street light
        if (id >= 260) { ON = false; return; }
        if (id < 130) P = vec3(7.7 + 0.05 * (r.x - 0.5), 7.6 * float(id) / 130.0, 0.0);
        else if (id < 190) { float u = float(id - 130) / 60.0; P = vec3(7.7 - 2.3 * u, 7.6 + 0.35 * sin(u * 1.57), 0.0); }
        else { P = vec3(5.6 + 0.7 * (r.x - 0.5), 7.9, 0.22 * (r.y - 0.5)); LIT = 0.35; S = 1.15; }
        X = id < 190 ? 5.0 : 13.0;
    } else if (signal) {                                                    // traffic lights at the crossing
        bool ours = side < 0.0;                                             // an arm reaches over our half of the road
        if (id >= 420) { ON = false; return; }
        float arm = ours ? 6.0 : 2.4;
        if (id < 110) P = vec3(7.6, 5.9 * float(id) / 110.0, 0.0);
        else if (id < 220) P = vec3(7.6 - arm * float(id - 110) / 110.0, 5.9, 0.0);
        else {                                                              // two heads: a frame, and the lamp that is lit
            float h = float(id & 1), k = float((id - 220) / 2);
            vec2 c;
            if (k < 60.0) {
                float e = k - 16.0;                                         // 2 x 8 across, 2 x 22 up
                c = (e < 0.0 ? vec2(mod(k, 8.0) / 8.0, floor(k / 8.0)) : vec2(mod(e, 2.0), floor(e / 2.0) / 21.0)) - 0.5;
                X = 5.0;
            } else {
                k -= 60.0;                                                  // rings of 6, 13 and 21
                vec3 o = k < 6.0 ? vec3(k, 6.0, 0.30) : k < 19.0 ? vec3(k - 6.0, 13.0, 0.65) : vec3(k - 19.0, 21.0, 1.0);
                float turn = o.x / o.y * TAU;
                c = vec2(cos(turn), sin(turn) * 0.36) * o.z * 0.24 - vec2(0.0, 0.31);
                X = 13.0; LIT = 0.6;
            }
            P = vec3(7.6 - arm * (h > 0.5 ? 0.98 : 0.45) + 0.38 * c.x, 5.45 + 1.05 * c.y, -0.08);
            A = smoothstep(-6.0, 16.0, z);                                  // a head that passes over the camera goes early
        }
        if (id < 220) X = 5.5;
    } else {                                                                // a tree, or a sign in its place
        if (k.x < 0.11) {
            if (id >= 170) { ON = false; return; }
            if (id < 60) { P = vec3(7.5, 2.9 * float(id) / 60.0, 0.0); X = 5.0; }
            else {                                                          // a round one: its rim and a bar
                float a = float(id - 60) / 80.0 * TAU, b = float(id - 140) / 30.0 - 0.5;
                P = vec3(7.5, 2.75, -0.04) + (id < 140 ? vec3(0.36 * cos(a), 0.36 * sin(a), 0.0) : vec3(0.40 * b, 0.0, 0.0));
                X = id < 140 ? 6.0 : 9.0;
            }
        } else if (k.x > 0.90) { ON = false; return; }
        else if (float(id) > 900.0 * clamp(34.0 / max(z + 20.0, 1.0), 0.0, 1.0)) { ON = false; return; }
        else {
            float tall = 3.4 + 1.6 * k.y, wide = 1.45 + 0.75 * k.z;
            if (id < 70) { float a = r.x * TAU; P = vec3(8.6 + 0.14 * cos(a), tall * r.y, 0.14 * sin(a)); X = 3.6; }
            else {                                                          // the crown: clumps of leaves round the middle
                float j = floor(r.x * 9.0);
                vec3 c = rnd(key, j, 54.0) * 2.0 - 1.0, d = normalize(vec3(q.x, q.y, r.y) * 2.0 - 1.0 + 1e-3);
                c *= inversesqrt(max(dot(c, c), 1.0));
                float shell = 0.40 + 0.10 * q.z;
                P = vec3(8.6, tall + 0.75 * wide, 0.0) + (c * vec3(0.62, 0.55, 0.62) + d * shell) * wide;
                P.xz += 0.05 * sin(uTime * vec2(0.7, 0.9) + key + P.y);
                float top = clamp((P.y - tall) / (1.5 * wide), 0.0, 1.0);
                X = 2.0 + 6.0 * top * top + 1.4 * q.z;
                A = 0.85;
            }
        }
    }
    P.x *= side; P.z += z;
    float top = 9.0 * up, left = top - P.y;
    if (left < 0.0) { ON = false; return; }
    if (up < 0.99) LIT = max(LIT, 0.7 * exp(-left * 1.2));
}

void cars() {
    vec2 at;
    vec2 dir = vec2(1.0, 0.0);              // cos and sin of its heading
    float key, brake = 0.0, far = 105.0;
    if (uWay.x == 0.0) {                    // parked, both sides
        int i = gl_InstanceID >> 1;
        float side = (gl_InstanceID & 1) == 0 ? -1.0 : 1.0, n = number(i), m = mod(n, 12.0);
        key = n * 2.0 + float(gl_InstanceID & 1);
        at = vec2(side * 5.8, uRow.y + (float(i) + 0.5) * uRow.z);
        dir.x = -side;                      // each on its own side of the road
        if (m < 0.5 || m > 8.5 || rnd(key, 21.0, 0.0).x <= 0.42) { ON = false; return; }
    } else {
        float n = number(gl_InstanceID);
        key = n + 9000.0;
        at = vec2(uWay.x, uRow.y + float(gl_InstanceID) * uRow.z);
        dir.x = uWay.y;
        if (!driven(n, gl_InstanceID, uWay)) { ON = false; return; }
        brake = uWay.w;
        far = 125.0;
    }
    vec3 k = rnd(key, 23.0, 0.0);
    float up = built(at.y, far);
    if (up <= 0.0 || at.y < -17.0) { ON = false; return; }
    vec3 size = vec3(0.96 + 0.06 * k.x, 0.98 + 0.20 * k.y * k.y, 0.92 + 0.12 * k.z);
    vec3 n = vec3(aNrm.x * dir.x, aNrm.y, aNrm.z * dir.x);
    P = aPos * size;
    P = vec3(P.x * dir.x + at.x, P.y, P.z * dir.x + at.y);
    if (dot(n, uEye - P) < -0.15 * length(uEye - P)) { ON = false; return; }     // its far side
    float d = length(at - uEye.xz);
    if (aTag.y > clamp(26.0 / d, 0.22, 1.0) * up) { ON = false; return; }
    bool moves = uWay.x != 0.0;
    X = aTag.x == 1.0 ? 3.0 : 5.5 + (moves ? 1.5 : 0.0);
    X += 2.0 * max(n.y, 0.0);
    if (aTag.x == 2.0) { X = moves ? 12.0 : 7.0; LIT = moves ? 0.75 + 0.25 * brake : 0.0; S = moves ? 1.25 + 0.3 * brake : 1.0; }
    if (aTag.x == 4.0) { X = moves ? 15.0 : 7.0; S = moves ? 1.35 : 1.0; }
    P.y += wave(at - vec2(EGO, 0.0)).x * RIDE;
}

void person(int id) {
    float n = number(gl_InstanceID);
    float side = mod(n, 2.0) < 0.5 ? -1.0 : 1.0;
    vec3 k = rnd(n, 61.0, uWay.y + 1.0), r = rnd(n, float(id), 62.0);
    float z = uRow.y + (float(gl_InstanceID) + 0.7 * k.x) * uRow.z;
    if (k.y < 0.45 || z < -14.0 || float(id) > 52.0 * built(z, 78.0)) { ON = false; return; }
    float tall = 1.55 + 0.3 * k.z, step_ = sin((uTime * 1.9 + k.x * 7.0) * TAU * 0.5), a = r.x * TAU;
    if (id < 7) P = vec3(0.11 * cos(a), 0.94 + 0.055 * sin(a * 2.0), 0.11 * sin(a));             // head
    else if (id < 30) P = vec3(0.20 * cos(a), 0.50 + 0.36 * r.y, 0.13 * sin(a));                  // body
    else {                                                                                       // legs
        float leg = (id & 1) == 0 ? 1.0 : -1.0;
        P = vec3(0.09 * leg, 0.5 * r.y, leg * step_ * 0.24 * (1.0 - r.y));
    }
    P.y *= tall;
    P += vec3(side * (8.3 + 1.7 * k.z), 0.15, z);
    X = 10.0;
    S = 0.95;
}

// The paint and the kerbs of one block, each part a run of the points' numbers.
void street(int id) {
    float z0 = uRow.y + float(gl_InstanceID) * uRow.z, i = float(id);
    X = 11.0; S = 0.95;
    if (id < 1200) {                                                        // kerbs
        float side = id < 600 ? -1.0 : 1.0, j = mod(i, 600.0);
        P = vec3(side * 7.0, (mod(j, 2.0) < 0.5 ? 0.15 : 0.02), j * 0.12); X = 4.6;
    } else if (id < 2000) {                                                 // the double line in the middle
        float j = i - 1200.0; P = vec3(mod(j, 2.0) < 0.5 ? -0.13 : 0.13, 0.0, 6.0 + j * 0.075); X = 9.0;
    } else if (id < 2400) {                                                 // the parked cars' lane, in dashes
        float j = i - 2000.0, k = floor(j / 2.0);
        P = vec3(mod(j, 2.0) < 0.5 ? -3.6 : 3.6, 0.0, 6.0 + floor(k / 10.0) * 3.0 + mod(k, 10.0) * 0.15); X = 7.5;
    } else if (id < 3500) {                                                 // zebra crossings
        float j = i - 2400.0, stripe = floor(j / 50.0), k = mod(j, 50.0), far = step(11.0, stripe);
        P = vec3(-6.4 + 1.2 * mod(stripe, 11.0) + 0.275 * mod(k, 3.0), 0.0, (far > 0.5 ? 67.6 : 0.6) + floor(k / 3.0) * 0.24);
        X = 11.5;
    } else if (id < 3700) {                                                 // stop lines
        float j = i - 3500.0, far = step(100.0, j); j = mod(j, 100.0);
        P = vec3((far > 0.5 ? -3.4 : 0.25) + mod(j, 25.0) * 0.128, 0.0, (far > 0.5 ? 66.1 : 5.5) + floor(j / 25.0) * 0.12);
    } else if (id < 4100) {                                                 // the kerbs of the cross street
        float j = i - 3700.0, side = mod(j, 2.0) < 0.5 ? -1.0 : 1.0; j = floor(j / 2.0);
        P = vec3(side * (7.0 + mod(j, 100.0) * 0.42), 0.15, j < 100.0 ? 72.0 : 84.0); X = 4.6;
    } else if (id < 4300) {                                                 // its middle line
        float j = i - 4100.0, side = mod(j, 2.0) < 0.5 ? -1.0 : 1.0;
        P = vec3(side * (9.0 + floor(j / 2.0) * 0.33), 0.0, 78.0); X = 8.0;
    } else if (id < 5000) {                                                 // joints of the pavement
        float j = i - 4300.0, side = mod(j, 2.0) < 0.5 ? -1.0 : 1.0; j = floor(j / 2.0);
        P = vec3(side * (7.4 + mod(j, 7.0) * 0.45), 0.15, floor(j / 7.0) * 1.44); X = 2.4;
    } else {                                                                // arrows before the crossing
        float j = i - 5000.0, k = mod(j, 100.0), z = floor(k / 4.0) * 0.12;
        float w = z < 1.9 ? 0.08 : 0.42 * (3.0 - z) / 1.1;
        P = vec3(-1.75 + w * (mod(k, 4.0) / 1.5 - 1.0), 0.0, (j < 100.0 ? 56.0 : 38.0) + z);
    }
    P.z += z0;
    // it comes in point by point, further out than the rings reach
    float r = fract(i * 0.61803399), seen = (118.0 - P.z) / 40.0;
    if (r > seen || P.z < -20.0) { ON = false; return; }
    LIT = 0.8 * smoothstep(0.10, 0.0, seen - r);
    vec2 rel = P.xz - vec2(EGO, 0.0);
    // Near the car the rings show the paint (ring()): its own points would lie there like crumbs.
    if (id >= 2400 && (id < 3700 || id >= 4300)) A = smoothstep(9.0, 26.0, length(rel));
    vec3 w = wave(rel);
    P.y += w.x;
    X += 3.0 * w.y; LIT = max(LIT, 0.6 * w.z);
}

// true if a box as high as a car, centred at c, stands between the scanner and the ground at p
bool shadowed(vec2 p, vec2 c) {
    vec2 o = vec2(EGO, 0.0), d = p - o;
    float t = (c.x - o.x) / (abs(d.x) > 1e-3 ? d.x : 1e-3);                 // the ray crosses the car's middle line here
    if (t > 0.0 && t < 1.0 && abs(o.y + d.y * t - c.y) < 2.1 && 1.6 * (1.0 - t) < 0.85) return true;
    t = (c.y - 2.2 - o.y) / (abs(d.y) > 1e-3 ? d.y : 1e-3);                 // or its rear
    return t > 0.0 && t < 1.0 && abs(o.x + d.x * t - c.x) < 0.9 && 1.6 * (1.0 - t) < 0.85;
}

// Where the scanner's light meets the front or the side of a building, for a flat direction. Return how far that is
// (m), or 0 where the way is free. `s` is the building.
float wall(vec2 dir, out Solid s) {
    float side = sign(dir.x);
    for (int k = 0; k < 3; k++) {                                           // the fronts stand in one of three lines
        float x = 10.6 + 1.6 * float(k), t = (x - EGO * side) / abs(dir.x);
        float i = floor((dir.y * t + uPhase) / LOT), z = i * LOT - uPhase;
        s = lot(mod(uRow.y + i, WRAP), side, z, false);
        if (!s.on || s.lo.x > x + 0.1) continue;
        return s.lo.x > x - 0.1 ? t : s.lo.z / dir.y;
    }
    return 0.0;
}

// The beams that never reach the road: a line each across the fronts, level with the scanner's eye.
void beam(int id) {
    float i = float(id), n = floor(i / STEPS), j = i - n * STEPS, u = (floor(j * 0.5) + h11(n * 3.7)) / (0.5 * STEPS);
    float side = mod(j, 2.0) < 0.5 ? -1.0 : 1.0;
    // evenly along the street, a little closer together nearby
    vec2 dir = normalize(vec2(side * 12.0 - EGO, -14.0 + 104.0 * u * sqrt(u)));
    Solid s;
    float d = wall(dir, s), y = 1.6 + d * 0.034 * (n + 0.6) * (1.0 + 0.012 * n);
    if (d <= 0.0) { ON = false; return; }
    float up = s.hi.y * built(s.lo.z, s.far);
    if (y > min(up, 27.0)) { ON = false; return; }
    P = vec3(dir.x * d + EGO + (y > s.step ? side * s.inset : 0.0), y, dir.y * d);
    X = 2.6 + 1.8 * h11(i * 1.93);
    A = 0.80 * smoothstep(27.0, 10.0, y);
    S = 0.9;
    if (uMusic > 0.001) {                                                   // a kick goes on up the walls
        vec2 snd = heardAt(binAt(dir), d);
        X += 5.0 * snd.r * reach(d) * uMusic;
        LIT = 0.5 * snd.g * reach(d) * uMusic;
    }
}

// How much of the paint on the road there is at p, from a block's start: the crossings and the lines.
float paint(vec2 p) {
    float ax = abs(p.x);
    if (ax < 6.7 && (abs(p.y - 2.6) < 2.0 || abs(p.y - 69.6) < 2.0)) return step(fract((p.x + 6.4) / 1.2), 0.5);
    return 0.0;
}

void ring(int id) {
    float i = float(id), n = floor(i / AZ), j = i - n * AZ;
    float r = 3.4 * pow(1.0605, n);
    // the outer rings are only drawn where the camera sees them
    float half_ = mix(3.1415927, 0.85, smoothstep(9.0, 26.0, r));
    float az = ((j + h11(i * 0.37)) / AZ * 2.0 - 1.0) * half_;
    vec2 dir = vec2(sin(az), cos(az)), rel = r * dir;
    P = vec3(rel.x + EGO, 0.0, rel.y);
    float zb = mod(P.z + uPhase, BLOCK), ax = abs(P.x);
    A = 0.9 * smoothstep(66.0, 40.0, r);
    X = 2.6 + 1.6 * h11(i * 1.93);
    if (ax > 10.4) {                                                        // on the pavement, up a front, or down a side street
        Solid s;
        float d = wall(dir, s);
        if (d > 0.0 && d < r) {
            if (mod(n, 4.0) > 0.5) { ON = false; return; }                  // the beams crowd there: one in four
            P = vec3(dir.x * d + EGO, 1.6 * (1.0 - d / r), dir.y * d);
            P.y += wave(dir * d).x * 0.5;
            if (s.hi.y * built(s.lo.z, s.far) < P.y) ON = false;
            X += 0.6;
            return;
        }
        if (ax > 46.0) { ON = false; return; }
    }
    bool cross_ = zb > 72.0;
    if (ax > 7.0 && !cross_) P.y = 0.15;
    // the scanner sees no road behind the car ahead and the parked ones
    if (P.z > 0.0 && shadowed(P.xz, vec2(EGO, uLead))) { ON = false; return; }
    if (ax > 6.0) {
        float side = sign(P.x), t = (side * 5.8 - EGO) / rel.x, k = floor((rel.y * t + uPhase) / 7.0);
        float num = mod(uRow.x + k, WRAP), m = mod(num, 12.0);
        if (t > 0.0 && t < 1.0 && m > 0.5 && m < 8.5 && rnd(num * 2.0 + (side < 0.0 ? 0.0 : 1.0), 21.0, 0.0).x > 0.42
            && shadowed(P.xz, vec2(side * 5.8, (k + 0.5) * 7.0 - uPhase))) { ON = false; return; }
    }
    if (ax > 7.0) X += 0.9;
    // a pool of light under each street lamp (at 17.5, 38.5 and 59.5 m of a block)
    if (zb > 7.0 && zb < 70.0) { vec2 l = vec2(ax - 5.4, mod(zb - 7.0, 21.0) - 10.5); X += 3.6 * exp(-dot(l, l) * 0.085); }
    vec3 w = wave(rel);
    P.y += w.x;
    X = mix(X, 2.0 + 13.0 * w.y, uMusic);
    X += 5.0 * paint(vec2(P.x, zb));                                        // paint returns more light
    LIT = 0.8 * w.z;
    P.xz += dir * (h11(i * 5.3) - 0.5) * 0.016;
}

void main() {
    int id = gl_VertexID;
    if (uKind == 5) { if (id < RAYS) ring(id); else beam(id - RAYS); }
    else if (uKind == 6) street(id);
    else if (uKind == 3) cars();
    else if (uKind == 4) person(id);
    else if (uKind == 2) park(id);
    else building(id, uKind == 1);
    vCol = vec4(0.0); vSoft = vSize = 0.0;
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0;
    if (!ON) return;

    vec4 clip = uMVP * vec4(P, 1.0);
    vec2 at = clip.xy / clip.w;
    if (clip.w < 0.5 || abs(at.x) > 1.01 || abs(at.y) > 1.01) return;
    // Hidden behind a building or a parked car? The texture is small, so a wall seen along its length needs room.
    at = at * 0.5 + 0.5;
    ivec2 cells = textureSize(uHides, 0);
    float d = texelFetch(uHides, min(ivec2(at * vec2(cells)), cells - 1), 0).r;
    float wall = 240.0 / (400.3 - (2.0 * d - 1.0) * 399.7);                 // its distance (near 0.3 m, far 400 m)
    if (clip.w > wall + 0.45 + wall * wall * 0.0011) return;
    ivec2 px = ivec2(at * uRes) - uCarBox.xy;
    if (all(greaterThanEqual(px, ivec2(0))) && all(lessThan(px, uCarBox.zw))
        && clip.z / clip.w * 0.5 + 0.5 > texelFetch(uCar, px, 0).r) return;

    // the scanner's light: bright where the beam has just been
    vec2 rel = P.xz - vec2(EGO, 0.0);
    float age = mod(uSweep - atan(rel.x, rel.y), TAU) / TAU, dist = length(rel);
    if (dist > uWake) return;
    LIT += 0.9 * exp((dist - uWake) * 0.12);
    float beam = exp(-age * 26.0), after = exp(-age * 5.0);
    if (rnd(float(id), float(gl_InstanceID) + 97.0, floor(mod(uTime, 4096.0) * 24.0)).x < uHigh * 0.03 * uMusic) LIT += 0.5;
    X += 2.2 * after;
    LIT = clamp(LIT + 0.55 * beam, 0.0, 1.0);

    X = clamp(X, 0.0, 14.999);
    int i0 = int(X);
    vec3 c = mix(uCmap[i0], uCmap[i0 + 1], X - float(i0));
    // Grey at rest, with a breath of the mode's hue and no brighter for it. The accent where there is light.
    const vec3 LUM = vec3(0.2126, 0.7152, 0.0722);
    vec3 lit = mix(uAcc, uHead, 0.5);
    c = mix(c, lit * (dot(c, LUM) / max(dot(lit, LUM), 1e-3)), 0.12 + 0.70 * smoothstep(6.0, 10.0, X));
    c = mix(c, lit, LIT * 0.85);

    // near: small and sharp. Far: fainter and softer, until the air takes it.
    float w = clip.w, haze = exp(-max(w - 14.0, 0.0) / 62.0);
    float shine = 0.46 + 0.060 * X;                                        // what returns more light is also brighter
    c *= min(shine + 0.45 * after + 0.4 * LIT, 1.0 / max(c.r, max(c.g, c.b)));      // no brighter than its hue allows
    if (P.y > 2.5) A *= smoothstep(5.0, 15.0, w);                          // what passes over the camera
    vCol = vec4(c, A * uDim * mix(0.16, 1.0, haze));
    vSoft = 1.0 - haze;
    gl_Position = clip;
    float wide = (clamp(38.0 / w, 1.0, 2.3) + 0.4 * vSoft) * uPx * S * (1.0 + 0.35 * LIT + 0.15 * beam);
    // One px more than it is wide, for an edge that fades over that px: a point between two px is as bright as on one.
    gl_PointSize = vSize = wide + 1.0;
}
"""
POINTS_FS = """
in vec4 vCol;
in float vSoft, vSize;
out vec4 outColor;
void main() {
    vec2 c = gl_PointCoord * 2.0 - 1.0;
    float a = vCol.a * clamp(0.5 * vSize * (1.0 - length(c)) / mix(1.0, 1.4, vSoft), 0.0, 1.0);
    outColor = vec4(vCol.rgb * a, a);
}
"""

# ---------------------------------------------------------------- the car that is followed
# The followed car (citycar.py) with this scene's uniforms.
CAR_GL = """
uniform mat4 uMVP;
uniform vec3 uEye, uBg, uBody2, uAcc, uCmap[16];
uniform vec2 uRes;
uniform float uPx, uDim, uPulse, uSweep, uLamp;
#define CAR_MVP uMVP
#define CAR_EYE uEye
#define CAR_BG uBg
#define CAR_PAINT uBody2
#define CAR_ACC uAcc
#define CAR_CMAP(i) uCmap[i]
#define CAR_RES uRes
#define CAR_PX uPx
#define CAR_DIM uDim
#define CAR_PULSE uPulse
#define CAR_LAMP uLamp
#define CAR_BAND vec3(0.55, 90.0, 3.2)
#define CAR_SCAN(p) (0.30 + 0.45 * exp(-mod(uSweep - atan(p.x, p.z), 6.2831853) / 6.2831853 * 5.0))
"""
PASTE_FS = """
uniform highp sampler2D uPicture;
uniform ivec2 uAt;
out vec4 outColor;
void main() { outColor = texelFetch(uPicture, ivec2(gl_FragCoord.xy) - uAt, 0); }
"""


# ════════════════════════════════════════════════════════════════════ the street in numbers
def row(at: float, spacing: float, behind: float) -> tuple[float, float, float]:
    """Return uRow for a row of things `spacing` m apart, for a car that is `at` m along it.

    The first thing is the last one that begins more than `behind` m behind the car.
    """
    n = math.floor((at - behind) / spacing)
    return float(n % WRAP), n * spacing - at, spacing


def block(at: float) -> tuple[float, float]:
    """Return the numbers of the first parked car and of the first lot in the block that the car is in."""
    n = math.floor(at / BLOCK)
    return float(n * 12 % WRAP), float(n * 7 % WRAP)


def view(t: float, aspect: float):
    """Return the camera at time t, seen from the car: eye, right, up, forward, tangent, projection."""
    target = (EGO_X + 0.9 + 0.6 * math.sin(t * 0.031), 2.0 + 0.25 * math.sin(t * 0.023), 9.0)
    yaw = math.pi - 0.10 + 0.13 * math.sin(t * 0.027)
    pitch = 0.185 + 0.030 * math.sin(t * 0.019 + 1.0)
    dist = 23.5 + 1.6 * math.sin(t * 0.017 + 2.0)
    eye = (target[0] + dist * math.sin(yaw) * math.cos(pitch), target[1] + dist * math.sin(pitch),
           target[2] + dist * math.cos(yaw) * math.cos(pitch))
    fov = max(FOV, 2.0 * math.degrees(math.atan(0.56 / aspect)))        # an upright screen still has the whole car
    return eye, *camera(eye, target, aspect, fov)


class CityGL:
    """The GL objects of the scene on one screen. draw() leaves the VAO `vao` bound."""

    HIDES = 4                   # the small depth texture has one texel for this many px

    def __init__(self, header: str, vao: int):
        self.vao = vao
        self.floats = Floats()
        self.loc: dict = {}
        self.progs: dict[str, int] = {}
        self.vaos: list[int] = []
        self.bufs: list[int] = []
        self.hides = self.car = None            # (framebuffer, textures, size)
        try:
            for name, vs, fs in (("box", BOX_VS, BOX_FS), ("ground", FULLSCREEN_VS, GROUND_FS), ("points", POINTS_VS, POINTS_FS),
                                 ("body", CAR_GL + citycar.BODY_VS, CAR_GL + citycar.BODY_FS),
                                 ("line", CAR_GL + citycar.LINE_VS, citycar.LINE_FS), ("paste", FULLSCREEN_VS, PASTE_FS)):
                self.progs[name] = compile_program(
                    header, vs.replace("const float BINS", f"const float AZ = {AZIMUTHS}.0, STEPS = {STEPS}.0;\nconst int RAYS = {RINGS * AZIMUTHS};\nconst float BINS"), fs)
            shape = citycar.Shape()
            self.body = self._mesh(shape.body, (3, 3, 1))
            self.lines = self._mesh(shape.lines, (3, 3, 3, 4))
            self.cloud = self._mesh(shape.points, (3, 3, 2))
        except Exception:
            self.close()
            raise

    def _mesh(self, data, parts) -> tuple[int, int]:
        """Put floats on the GPU as attributes of these sizes. Return the VAO and how many vertices."""
        vao, buf = int(GL.glGenVertexArrays(1)), int(GL.glGenBuffers(1))
        self.vaos.append(vao)
        self.bufs.append(buf)
        GL.glBindVertexArray(vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, buf)
        raw = data.tobytes()
        GL.glBufferData(GL.GL_ARRAY_BUFFER, len(raw), raw, GL.GL_STATIC_DRAW)
        at = 0
        for i, n in enumerate(parts):
            GL.glEnableVertexAttribArray(i)
            GL.glVertexAttribPointer(i, n, GL.GL_FLOAT, False, sum(parts) * 4, ctypes.c_void_p(at * 4))
            at += n
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        GL.glBindVertexArray(self.vao)
        return vao, len(data) // sum(parts)

    def close(self) -> None:
        """Free the GL objects. Their context must be current."""
        for p in self.progs.values():
            GL.glDeleteProgram(p)
        for t in (self.hides, self.car):
            if t:
                GL.glDeleteFramebuffers(1, [t[0]])
                GL.glDeleteTextures(list(t[1]))
        if self.vaos:
            GL.glDeleteVertexArrays(len(self.vaos), self.vaos)
            GL.glDeleteBuffers(len(self.bufs), self.bufs)
        self.progs, self.vaos, self.bufs, self.hides, self.car = {}, [], [], None, None
        self.loc.clear()

    def _target(self, old, w: int, h: int, colour: bool):
        """Return a framebuffer of this size with a depth texture, and a colour one if asked for."""
        if old:
            GL.glDeleteFramebuffers(1, [old[0]])
            GL.glDeleteTextures(list(old[1]))
        kinds = [(GL.GL_DEPTH_ATTACHMENT, GL.GL_DEPTH_COMPONENT24, GL.GL_DEPTH_COMPONENT, GL.GL_UNSIGNED_INT)]
        if colour:
            kinds.append((GL.GL_COLOR_ATTACHMENT0, GL.GL_RGBA8, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE))
        fbo = int(GL.glGenFramebuffers(1))
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
        GL.glActiveTexture(GL.GL_TEXTURE2)
        texs = []
        for where, inner, outer, kind in kinds:
            t = int(GL.glGenTextures(1))
            GL.glBindTexture(GL.GL_TEXTURE_2D, t)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, inner, w, h, 0, outer, kind, None)
            for k, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST),
                         (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
                GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, where, GL.GL_TEXTURE_2D, t, 0)
            texs.append(t)
        GL.glDrawBuffers(1, [GL.GL_COLOR_ATTACHMENT0 if colour else GL.GL_NONE])
        GL.glActiveTexture(GL.GL_TEXTURE0)
        return fbo, tuple(texs), (w, h)

    # one frame ----------------------------------------------------------------
    def u(self, name: str) -> int:
        """Return where a uniform is in the program in use."""
        k = (self.prog, name)
        if k not in self.loc:
            self.loc[k] = GL.glGetUniformLocation(self.progs[self.prog], name)
        return self.loc[k]

    def use(self, name: str, common: dict) -> None:
        """Use a program and set those of the common uniforms that it has."""
        self.prog = name
        GL.glUseProgram(self.progs[name])
        for k, v in common.items():
            at = self.u(k)
            if at < 0:
                continue
            if isinstance(v, float):
                GL.glUniform1f(at, v)
            elif len(v) == 2:
                GL.glUniform2f(at, *v)
            elif len(v) == 3:
                GL.glUniform3f(at, *v)
            elif len(v) == 16:
                GL.glUniformMatrix4fv(at, 1, GL.GL_TRUE, self.floats(v))
            else:
                GL.glUniform3fv(at, len(v) // 3, self.floats(v))

    def _audio(self, f: dict) -> None:
        """Give the program in use the sound: AUDIO's uniforms."""
        GL.glUniform1i(self.u("uHist"), 1)
        GL.glUniform1f(self.u("uHistHead"), float(f["head"]))
        GL.glUniform1fv(self.u("uBands"), Audio.BINS, self.floats(f["bins"]))
        for k, v in (("uMusic", "music"), ("uHigh", "high")):
            GL.glUniform1f(self.u(k), f[v])

    def boxes(self, z: float) -> None:
        """Draw the buildings that are in sight, the far ones first."""
        for kind, spacing, near, n in ((BACK, TOWER, 14.0, 9), (FACADE, LOT, 8.0, 15)):
            GL.glUniform1i(self.u("uKind"), kind)
            first, at, _ = row(z, spacing, near)
            GL.glUniform3f(self.u("uRow"), first + n - 1, at + (n - 1) * spacing, -spacing)
            GL.glDrawArraysInstanced(GL.GL_TRIANGLES, 0, 36, n * 2)

    def draw(self, app, w: float, h: float, px: float, dim: float, show: float = 1.0) -> None:
        """Draw one frame into the bound framebuffer. The sound's history is on texture unit 1.

        `show` below 1 takes the city back to the car, as the scene goes.
        """
        z, t, f = app.ego_z, app.t, app.audio_frame
        target = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        eye, r, u, fwd, th, mvp = view(t, w / h)
        pulse = max((a * math.exp(-age * 5.0) for a, age in zip(f["amps"], f["ages"], strict=True)), default=0.0) * f["music"]
        lamp = (z - 17.5 + 10.5) % 21.0 - 10.5          # street lights are 21 m apart (POINTS_VS, park)
        gap = 16.0 + 3.5 * math.sin(t * 0.11)
        common = {"uMVP": mvp, "uEye": eye, "uR": r, "uU": u, "uF": fwd, "uTan": th, "uAspect": w / h, "uRes": (w, h), "uPx": px,
                  "uDim": dim, "uTime": app.clock(), "uSweep": app.sweep, "uPulse": pulse, "uLamp": -lamp, "uPhase": z % BLOCK,
                  **{k: app.col[k] for k in ("uBg", "uBg2", "uGrid2", "uBody2", "uAcc", "uHead")},
                  "uCmap": [c for rgb in app.cmap for c in rgb]}
        # A new scene starts its clock at zero: the car is there, and one scan finds the city round it.
        come = 1.0 if app.paused else min(app.clock() / WAKE_S, 1.0)
        common["uWake"] = 1e4 if come * show >= 1.0 else 190.0 * come ** 1.5 * show
        # The moving rows: uWay, uRow, how many. The car ahead brakes a little when the gap closes.
        self.moving = (((EGO_X, 1.0, 0.35, max(0.0, -math.cos(t * 0.11))), (100.0, gap, AHEAD), 4),
                       ((-EGO_X, -1.0, 0.35, 0.0), row(z + 11.0 * t, ONCOMING, 17.0), 5))
        # what hides what
        sw, sh = int(w) // self.HIDES, int(h) // self.HIDES
        if self.hides is None or self.hides[2] != (sw, sh):
            self.hides = self._target(self.hides, sw, sh, False)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.hides[0])
        GL.glViewport(0, 0, sw, sh)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
        self.use("box", common)
        self._audio(f)
        for kind, spacing, near, n in ((FACADE, LOT, 8.0, 15), (BACK, TOWER, 14.0, 9), (CAR, PARKED, 17.0, 18)):
            GL.glUniform1i(self.u("uKind"), kind)
            GL.glUniform4f(self.u("uWay"), 0.0, 0.0, 0.0, 0.0)
            GL.glUniform3f(self.u("uRow"), *row(z, spacing, near))
            GL.glDrawArraysInstanced(GL.GL_TRIANGLES, 0, 36, n * 2)
        for way, at, n in self.moving:
            GL.glUniform4f(self.u("uWay"), *way)
            GL.glUniform3f(self.u("uRow"), *at)
            GL.glDrawArraysInstanced(GL.GL_TRIANGLES, 0, 36, n)
        box = self._car(common, w, h)
        GL.glDisable(GL.GL_DEPTH_TEST)
        # the ground, the masses, the car
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, target)
        GL.glViewport(0, 0, int(w), int(h))
        self.use("ground", common)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        self.use("box", common)
        self.boxes(z)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        self.use("paste", {})
        GL.glUniform2i(self.u("uAt"), box[0], box[1])
        GL.glUniform1i(self.u("uPicture"), 2)
        GL.glActiveTexture(GL.GL_TEXTURE2)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.car[1][1])
        GL.glEnable(GL.GL_SCISSOR_TEST)
        GL.glScissor(*box)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glDisable(GL.GL_SCISSOR_TEST)
        # the points
        self.use("points", common)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.car[1][0])
        GL.glActiveTexture(GL.GL_TEXTURE3)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.hides[1][0])
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glUniform1i(self.u("uCar"), 2)
        GL.glUniform1i(self.u("uHides"), 3)
        GL.glUniform4i(self.u("uCarBox"), *box)
        self._audio(f)
        GL.glUniform1f(self.u("uLead"), gap)
        for kind, spacing, near, count, n in ROWS:
            GL.glUniform1i(self.u("uKind"), kind)
            GL.glUniform3f(self.u("uRow"), *row(z, spacing, near))
            GL.glDrawArraysInstanced(GL.GL_POINTS, 0, count, n)
        self._traffic(z, t)
        GL.glUniform1i(self.u("uKind"), SCAN)
        GL.glUniform3f(self.u("uRow"), *block(z), 1.0)
        GL.glDrawArrays(GL.GL_POINTS, 0, RINGS * AZIMUTHS + BEAMS * STEPS)
        GL.glDisable(GL.GL_BLEND)

    def _traffic(self, z: float, t: float) -> None:
        """Draw the cars and the people."""
        GL.glBindVertexArray(self.cloud[0])
        GL.glUniform1i(self.u("uKind"), CAR)
        GL.glUniform4f(self.u("uWay"), 0.0, 0.0, 0.0, 0.0)
        GL.glUniform3f(self.u("uRow"), *row(z, PARKED, 17.0))
        GL.glDrawArraysInstanced(GL.GL_POINTS, 0, self.cloud[1], PARKED_CARS)
        for way, at, n in self.moving:
            GL.glUniform4f(self.u("uWay"), *way)
            GL.glUniform3f(self.u("uRow"), *at)
            GL.glDrawArraysInstanced(GL.GL_POINTS, 0, self.cloud[1], n)
        GL.glBindVertexArray(self.vao)
        GL.glUniform1i(self.u("uKind"), PERSON)
        for way in (1.0, -1.0):
            GL.glUniform4f(self.u("uWay"), 1.0, way, 0.0, 0.0)
            GL.glUniform3f(self.u("uRow"), *row(z - way * 1.25 * t, WALKERS, 14.0))
            GL.glDrawArraysInstanced(GL.GL_POINTS, 0, PERSON_POINTS, WALKING)

    def _car(self, common: dict, w: float, h: float) -> tuple[int, int, int, int]:
        """Draw the car into a picture of its own. Return where that lies on the screen (px)."""
        box = self.car_box(common["uMVP"], w, h)
        if self.car is None or self.car[2][0] < box[2] or self.car[2][1] < box[3]:
            had = self.car[2] if self.car else (0, 0)       # it only grows, in steps of 128 px
            self.car = self._target(self.car, max(had[0], box[2] + 127 & ~127), max(had[1], box[3] + 127 & ~127), True)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.car[0])
        GL.glViewport(-box[0], -box[1], int(w), int(h))
        GL.glClearColor(0.0, 0.0, 0.0, 0.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
        self.use("body", common)
        GL.glBindVertexArray(self.body[0])
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, self.body[1])
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glDepthMask(GL.GL_FALSE)
        self.use("line", common)
        GL.glBindVertexArray(self.lines[0])
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, self.lines[1])
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDisable(GL.GL_BLEND)
        GL.glBindVertexArray(self.vao)
        return box

    @staticmethod
    def car_box(mvp, w: float, h: float) -> tuple[int, int, int, int]:
        """Return the box on the screen that holds the car: x, y, width, height in px."""
        (hx, top, hz), at = citycar.HALF, []
        for i in range(8):
            c = (EGO_X + (hx if i & 1 else -hx), top if i & 2 else 0.0, hz if i & 4 else -hz, 1.0)
            q = [sum(m * v for m, v in zip(mvp[k:k + 4], c, strict=True)) for k in (0, 4, 12)]
            if q[2] < 0.1:                          # beside or behind the camera: use the whole screen
                return 0, 0, int(w), int(h)
            at.append(((q[0] / q[2] * 0.5 + 0.5) * w, (q[1] / q[2] * 0.5 + 0.5) * h))
        x0, y0 = (max(0, int(min(p[i] for p in at)) - 12) for i in (0, 1))
        x1, y1 = (min(int(n), int(max(p[i] for p in at)) + 12) for i, n in ((0, w), (1, h)))
        return x0, y0, max(2, x1 - x0), max(2, y1 - y0)
