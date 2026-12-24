"""DESCENT: a mountain at night, known only by what an instrument measures as it glides down it.

There is no picture of snow or rock here, only contour lines and laser returns on a height field, and
the track that a rider's edge cuts into it. The music leaves the instrument with every scan and runs
down the mountain, bass on the left and treble on the right.

A frame is drawn in these steps:

1. LAND_FS, once: the relief, a tile of PERIOD metres that repeats without a seam.
2. FAN_FS, every frame: the land in front of the camera as a fan of COLS directions by ROWS distances.
   Every later step reads its heights from this texture and never works them out itself.
   A second texture holds the heights for the contours alone, because they are read between its texels.
3. MESH_VS: the fan as a mesh. First into a depth buffer of half the screen's size, for what is hidden
   behind a ridge, then onto the screen from far to near, which needs no depth buffer there.
4. FRONT_VS: the lines of the last scan and of the kicks, draped over the land.
5. POINTS_VS: the returns, which lie fixed on the land, then the rider's trace and the rider.

Units are metres and seconds. x is to the right across the slope, z down the slope, y up. What must not
repeat is a function of the way down, which Descent keeps in doubles. The shaders get small numbers.
"""
from __future__ import annotations

import ctypes
import math
from array import array

from OpenGL import GL

from base import cross, norm
from gl import Floats, compile_program, gl_int

PERIOD, TEXELS = 4096.0, 1024          # the relief's tile (m), and its texture
# The tile moves aside by this for each metre down the slope, so that every lap shows other land.
SHEAR = 0.3819660
FALL = 0.364                           # the slope, 20 degrees: metres down for each metre on
COLS, ROWS = 257, 401                  # the fan: directions, distances
NEAR, FAR = 9.0, 2600.0                # its first and last distance (m)
# The returns: lattices of SIDE x SIDE/2 ahead of the camera, each twice as wide as the one before.
LEVELS, SIDE = 6, 132
RETURNS = LEVELS * SIDE * SIDE // 2
STEP0 = 0.71                           # metres between two returns of the finest
FOV = 50.0
LEAD = 36.0                            # metres from the camera to the rider
TRAIL, TRAIL_M = 128, 0.62             # points of his trace, and the metres between two
BANDS, HIST = 20, 256                  # the sound: bands, and rows of 1/60 s
SPRAY, BODY_POINTS = 900, 8000
TALL = 1.55                            # the rider against life, so that he can be read from here
SKY_FROM = 0.50                        # there is no sky below this part of the screen's height
SWEEP = 5.6                            # seconds between two scans in silence

COLOURS = ("uBg", "uBg2", "uAcc", "uHead")           # which of base.COLOURS draw() needs

SHARED = f"""
const float PERIOD = {PERIOD}, SHEAR = {SHEAR}, NEAR = {NEAR}, FAR = {FAR};
const int COLS = {COLS}, ROWS = {ROWS};
const float FALL = {FALL};
""" + """
float h11(float p) { p = fract(p * 0.1031); p *= p + 33.33; p *= p + p; return fract(p); }
float h21(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
uniform float uFan;                      // half the fan's angle (rad)
// a direction (0..1 from left to right) and a distance as places in the fan, and back
float rowAt(float d) { return pow(max(log(d / NEAR), 0.0) / log(FAR / NEAR), 1.6667); }
float distAt(float v) { return NEAR * exp(pow(v, 0.6) * log(FAR / NEAR)); }
"""

FULL_VS = """
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

# The relief: value noise whose slope weakens the smaller octaves, so that flanks stay smooth and
# crests come out sharp, as erosion leaves them. R + G: height, 0 to about 1, in two parts because one
# 16-bit float is too coarse for it. B: soft drifts.
LAND_FS = f"const float TEXELS = {TEXELS}.0;\n" + """
out vec4 outLand;
float h2(vec2 p, float per, float s) {
    p = mod(p, per) + s;
    vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z);
}
vec3 noised(vec2 x, float per, float s) {
    vec2 p = floor(x), w = fract(x);
    vec2 u = w * w * w * (w * (w * 6.0 - 15.0) + 10.0), du = 30.0 * w * w * (w * (w - 2.0) + 1.0);
    float a = h2(p, per, s), b = h2(p + vec2(1.0, 0.0), per, s), c = h2(p + vec2(0.0, 1.0), per, s), d = h2(p + 1.0, per, s);
    float k1 = b - a, k2 = c - a, k4 = a - b - c + d;
    return vec3(a + k1 * u.x + k2 * u.y + k4 * u.x * u.y, du * vec2(k1 + k4 * u.y, k2 + k4 * u.x));
}
void main() {
    vec2 at = gl_FragCoord.xy / TEXELS;
    float a = 0.0, b = 0.5, per = 7.0;
    vec2 d = vec2(0.0);
    for (int i = 0; i < 6; i++) {
        vec3 n = noised(at * per + 0.37 * float(i), per, 17.0 * float(i));
        if (i < 3) {                                     // the large forms fold into ridges
            float q = 2.0 * n.x - 1.0, k = sqrt(q * q + 0.007);
            n = vec3(1.06 - k, -2.0 * q / k * n.yz);
        }
        d += n.yz * 0.62;
        a += b * n.x / (1.0 + dot(d, d));
        b *= 0.47; per *= 2.0;
    }
    float soft = noised(at * 48.0, 48.0, 91.0).x * 0.6 + noised(at * 96.0, 96.0, 131.0).x * 0.3 + noised(at * 192.0, 192.0, 151.0).x * 0.1;
    float coarse = floor(a * 256.0) / 256.0;
    outLand = vec4(coarse, a - coarse, soft, 1.0);
}
"""

# The sound and the scan at a place: v is its row in the fan (0..1), u its direction (0..1).
HEARD = f"const float BANDS = {BANDS}.0, HIST = {HIST}.0;\n" + """
uniform sampler2D uHeard;                // over the last 4.3 s, R: each band's level, G: its onsets, B: kicks, A: `broad`
uniform float uHeadRow, uMusic, uScan;   // uScan: how far the scan is on its way (0..1, over 1: gone)
vec4 bands(float u, float row) { return textureLod(uHeard, vec2((clamp(u, 0.0, 1.0) * (BANDS - 1.0) + 0.5) / BANDS, (uHeadRow - max(row, 1.0) + 0.5) / HIST), 0.0); }
float rowOf(float v) { return v * v * 40.0 + v * 200.0; }      // how long ago the sound there was heard
vec4 heard(float u, float v) {           // x: level, y: onset, z: kick, w: how fresh the last scan is
    float row = rowOf(v), age = uScan - v;
    vec4 s = bands(u, row);
    float fresh = age > 0.0 ? exp(-age * 3.6) * smoothstep(0.0, 0.012, age) : 0.0;
    return vec4(mix(s.r, s.a, 0.7), s.gb, fresh);
}
"""

FAN_FS = SHARED + HEARD + f"const float TEXELS = {TEXELS}.0;\n" + """
layout(location = 0) out vec4 outFan;    // R: y from the camera, G: height for the contours, B: light, A: how far it faces the camera
layout(location = 1) out float outAlt;   // the same height as G, alone, so that it can be filtered
uniform sampler2D uLand;
uniform vec2 uAt;                        // where the camera is in the tile (m)
uniform vec4 uWay;                       // the phases of the valley's bends at the camera, and the camera's x from the middle
uniform vec2 uSlow;                      // the phases of the valley's width and of its walls
uniform float uRise;                     // the camera's height for the contours (m), wrapped at 1024
uniform float uEye;                      // its y over the slope's plane here
uniform vec2 uLook;                      // the direction of the view across the slope (sin, cos)

// between texels a cubic: straight lines between them would put corners into the contours
vec2 parts(vec4 k) { return vec2(k.r + k.g, k.b); }
vec2 level(vec2 m, float lod) {
    float n = TEXELS * exp2(-lod);
    vec2 uv = m / PERIOD * n - 0.5, i = floor(uv), f = fract(uv), g = 1.0 - f;
    vec2 w0 = g * g * g / 6.0, w3 = f * f * f / 6.0;
    vec2 w1 = (4.0 + 3.0 * f * f * f - 6.0 * f * f) / 6.0, w2 = 1.0 - w0 - w1 - w3;
    vec2 s0 = w0 + w1, s1 = w2 + w3;
    vec2 a = (i - 0.5 + w1 / s0) / n, b = (i + 1.5 + w3 / s1) / n;
    return parts((textureLod(uLand, a, lod) * s0.x + textureLod(uLand, vec2(b.x, a.y), lod) * s1.x) * s0.y
               + (textureLod(uLand, vec2(a.x, b.y), lod) * s0.x + textureLod(uLand, b, lod) * s1.x) * s1.y);
}
vec2 land(vec2 m, float lod) { float l = floor(lod); return mix(level(m, l), level(m, l + 1.0), lod - l); }
float middle(float z) {                  // the valley's middle, from the camera's
    return 70.0 * (sin(z * 0.0051 + uWay.x) - sin(uWay.x)) + 26.0 * (sin(z * 0.0137 + uWay.y) - sin(uWay.y));
}

float relief(vec2 p, float wide) {       // p from the camera, wide: metres between two rows of the fan there
    vec2 on = p + vec2(p.y * SHEAR, 0.0) + uAt;
    // What is finer than the fan is left out, or the far ridges would boil as the camera comes nearer.
    vec2 t = land(on, max(log2(wide * 2.0 * TEXELS / PERIOD), 0.0));
    float near = textureLod(uLand, on * 4.0 / PERIOD, max(log2(wide * 7.0 * TEXELS / PERIOD), 0.0)).b;
    float x = p.x + uWay.w - middle(p.y), side = abs(x);
    // Each side of the valley opens and closes in its own time, and its floor widens and narrows.
    float edge = 44.0 + 26.0 * sin(p.y * 0.00137 + uSlow.x);
    float wall = smoothstep(edge, edge + 590.0, side);
    wall *= 0.66 + 0.40 * sin(p.y * 0.0023 + uWay.z + (x < 0.0 ? 0.0 : 2.3));
    wall *= 0.86 + 0.30 * sin(p.y * 0.00091 + uSlow.y + (x < 0.0 ? 0.0 : 1.1));
    float up = max(t.r - 0.16, 0.0);
    return up * 510.0 * wall + 40.0 * wall * wall + (t.g - 0.5) * mix(5.0, 17.0, smoothstep(6.0, 80.0, side))
         + (near - 0.5) * 2.6 + x * x * 0.0016 / (1.0 + side * 0.03);
}
void main() {
    vec2 at = gl_FragCoord.xy - 0.5;
    float az = (at.x / float(COLS - 1) * 2.0 - 1.0) * uFan, v = at.y / float(ROWS - 1), d = distAt(v);
    vec2 dir = vec2(sin(az) * uLook.y + cos(az) * uLook.x, cos(az) * uLook.y - sin(az) * uLook.x);
    vec2 p = dir * d;
    float h = relief(p, d - distAt(max(v - 1.0 / float(ROWS - 1), 0.0)));
    // The sound lifts the snow as it runs down the mountain. The contours go up with it: they are the
    // land's own, because a contour of the lifted land would jump sideways wherever it is flat.
    float swell = bands(az / uFan * 0.5 + 0.5, rowOf(v)).a * uMusic * min(0.5 + d * 0.022, 16.0);
    // how the land leans, from the texels beside this one
    vec2 pa = dFdx(p), pb = dFdy(p);
    float ha = dFdx(h + swell), hb = dFdy(h + swell), area = pa.x * pb.y - pa.y * pb.x;
    vec2 lean = vec2(ha * pb.y - hb * pa.y, hb * pa.x - ha * pb.x) / area;
    // The land falls away and levels out far below, so that the far side of the valley stands up again.
    float z = max(p.y, 0.0), fall = FALL * 330.0 * (1.0 - exp(-z / 330.0)) + min(p.y, 0.0) * FALL;
    vec3 n = normalize(vec3(-lean.x, 1.0, -lean.y + FALL * 0.6));
    float light = max(dot(n, normalize(vec3(-0.62, 0.42, -0.30))), 0.0);
    // how far the land stands up like a wall before the camera
    float faces = smoothstep(0.3, 0.9, abs(dFdy(h)) / max(abs(dFdy(d)), 1e-3));
    outFan = vec4(h + swell - fall - uEye, h - FALL * p.y + uRise, light, faces);
    outAlt = h - FALL * p.y + uRise;
}
"""

FETCH = """
uniform highp sampler2D uFanTex;
uniform mat4 uMVP;
uniform vec2 uLook;
vec4 fan(vec2 g) {                       // the fan between its texels; g counts them
    g = clamp(g, vec2(0.0), vec2(float(COLS) - 1.001, float(ROWS) - 1.001));
    ivec2 i = ivec2(g); vec2 f = g - vec2(i);
    return mix(mix(texelFetch(uFanTex, i, 0), texelFetch(uFanTex, i + ivec2(1, 0), 0), f.x),
               mix(texelFetch(uFanTex, i + ivec2(0, 1), 0), texelFetch(uFanTex, i + ivec2(1, 1), 0), f.x), f.y);
}
vec2 placeOf(vec2 p) {                   // a place on the ground from the camera -> the fan's texels
    vec2 q = vec2(p.x * uLook.y - p.y * uLook.x, p.x * uLook.x + p.y * uLook.y);
    return vec2((atan(q.x, q.y) / uFan * 0.5 + 0.5) * float(COLS - 1), rowAt(length(p)) * float(ROWS - 1));
}
"""

MESH_VS = SHARED + FETCH + HEARD + """
#ifndef DEPTH_ONLY
uniform vec3 uBg, uBg2, uAcc, uGrey[3];
uniform vec2 uRes, uBehind;               // uBehind: the land that the rider stands before, from the camera
uniform float uDim;
out vec3 vInk;                           // the colour of the lines here
out vec4 vFan;                           // for the contours: the place in the fan, the height there, and how much that counts
out vec4 vGround;                        // the colour between them, and how much of the ink a line gets
#endif
void main() {
    int c = gl_VertexID % COLS, r = gl_VertexID / COLS;
    vec4 k = texelFetch(uFanTex, ivec2(c, r), 0);
    float u = float(c) / float(COLS - 1), v = float(r) / float(ROWS - 1);
    float az = (u * 2.0 - 1.0) * uFan, d = distAt(v);
    vec2 dir = vec2(sin(az) * uLook.y + cos(az) * uLook.x, cos(az) * uLook.y - sin(az) * uLook.x);
    gl_Position = uMVP * vec4(dir.x * d, k.r, dir.y * d, 1.0);
#ifndef DEPTH_ONLY
    vec4 m = heard(u, v);
    float light = k.b, haze = exp(-v * v * 1.0), fresh = m.w, lit = smoothstep(0.12, 0.85, light);
    float glow = clamp((m.x * m.x * 0.9 + m.y * 0.35) * uMusic, 0.0, 1.0), kick = m.z * uMusic;
    vec3 ground = mix((uBg2 * 0.55 + uBg * 0.45) * 0.92, mix(uBg * 0.80, uBg2 * 1.10, light * light), haze);
    ground += uAcc * (0.016 * fresh + 0.022 * glow) * haze;
    float x = 0.7 * light + 0.55 * fresh + 1.1 * glow;
    vec3 ink = x < 0.7 ? mix(uGrey[0], uGrey[1], x / 0.7) : mix(uGrey[1], uGrey[2], min((x - 0.7) / 0.9, 1.0));
    ink = mix(ink, uAcc, clamp(glow * 0.75 + kick * 0.4 + fresh * 0.25, 0.0, 0.9));
    vec2 n = gl_Position.xy / max(gl_Position.w, 0.1) * 0.75;
    float seen = uDim * (1.0 - 0.28 * min(dot(n, n), 1.2));
    vInk = ink * seen;
    vFan = vec4(c, r, k.g, max(k.a, smoothstep(0.30, 0.40, v)));
    vec2 by = (dir * d - uBehind) / 3.0;
    haze *= 1.0 - 0.8 * exp(-dot(by, by));                             // quiet there, or he is lost in loud music
    vGround = vec4(ground * seen, haze * (0.15 + 0.80 * lit + 0.45 * fresh + 0.75 * glow + 0.25 * kick));
#endif
}
"""
DEPTH_FS = "out vec4 outColor;\nvoid main() { outColor = vec4(0.0); }\n"

DITHER = """
float dhash(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
vec3 dither8(vec3 c) {
    float a = dhash(gl_FragCoord.xy);
    return c + (a + fract(a * 977.3) - 1.0) / 255.0;        // the second is as good as another hash here
}
uniform vec2 uRes;
uniform float uDim, uPx;
uniform vec3 uBg, uBg2, uAcc, uHead;
float vignette() { vec2 n = gl_FragCoord.xy / uRes * 2.0 - 1.0; return 1.0 - 0.28 * dot(n * 0.75, n * 0.75); }
vec3 sky(float y) { return mix(uBg2, uBg, smoothstep(0.45, 0.95, y)) * 0.92; }
"""
SKY_FS = DITHER + """
out vec4 outColor;
void main() { outColor = vec4(dither8(sky(gl_FragCoord.y / uRes.y) * vignette() * uDim), 1.0); }
"""

MESH_FS = DITHER + """
in vec3 vInk;
in vec4 vFan;
in vec4 vGround;
out vec4 outColor;
uniform highp sampler2D uAlt;
// On land that lies flat, the mesh's own heights would give each contour a corner at every edge of a
// triangle, so they come from the texture, as a cubic between its texels. On a wall that faces the
// camera it is the other way round: there only the mesh's heights lie level on the mesh. Far away they
// do as well, for less, unless the lines are so far apart there that a corner shows.
float altitude(vec2 uv) {
    vec2 n = vec2(textureSize(uAlt, 0)), i = floor(uv), f = uv - i, g = 1.0 - f;
    vec2 w0 = g * g * g / 6.0, w3 = f * f * f / 6.0;
    vec2 w1 = (4.0 + 3.0 * f * f * f - 6.0 * f * f) / 6.0, w2 = 1.0 - w0 - w1 - w3;
    vec2 s0 = w0 + w1, s1 = w2 + w3, a = (i - 0.5 + w1 / s0) / n, b = (i + 1.5 + w3 / s1) / n;
    return (textureLod(uAlt, a, 0.0).r * s0.x + textureLod(uAlt, vec2(b.x, a.y), 0.0).r * s1.x) * s0.y
         + (textureLod(uAlt, vec2(a.x, b.y), 0.0).r * s0.x + textureLod(uAlt, b, 0.0).r * s1.x) * s1.y;
}
void main() {
    // Contours: the interval doubles until the lines are far enough apart. Those that the next interval
    // leaves out fade first, so no line ever jumps.
    float h = vFan.z, own = vFan.w * smoothstep(0.25, 0.9, length(vec2(dFdx(h), dFdy(h))) * uPx * 22.0);
    if (own < 0.999) h = mix(altitude(vFan.xy), h, own);
    float fw = max(length(vec2(dFdx(h), dFdy(h))), 1e-5);
    float want = log2(max(fw * uPx * 11.0, 0.5)), lod = floor(want), part = want - lod;
    vec3 gap = exp2(lod) * vec3(1.0, 2.0, 4.0);
    vec3 off = abs(fract(h / gap - 0.5) - 0.5) * gap / fw;        // px to the nearest line of each interval
    vec3 on = clamp((0.62 * uPx + 0.75 - off) * 0.85, 0.0, 1.0) * vec3(0.42 - 0.42 * part, 0.72 - 0.30 * part, 1.0 - 0.28 * part);
    float a = min(max(on.x, max(on.y, on.z)) * vGround.a, 1.0);
    // a cheaper dither than dither8, as this covers most of the screen
    float grain = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) - 0.5;
    outColor = vec4(mix(vGround.rgb, vInk, a) + grain / 255.0, 1.0);
}
"""

# What the depth of half size hides: at is on the screen (-1..1), z the depth there.
HIDDEN = """
uniform highp sampler2D uDepth;
bool hidden(vec4 clip, float slack) {
    vec2 at = clip.xy / clip.w * 0.5 + 0.5;
    if (any(lessThan(at, vec2(0.0))) || any(greaterThan(at, vec2(1.0)))) return true;
    float z = textureLod(uDepth, at, 0.0).r * 2.0 - 1.0;
    float there = 2.0 * CLIP_F * CLIP_N / (CLIP_F + CLIP_N - z * (CLIP_F - CLIP_N));
    return clip.w > there * (1.0 + slack) + 0.4;
}
"""

POINTS_VS = SHARED + FETCH + HEARD + HIDDEN + f"""
const int LEVELS = {LEVELS}, SIDE = {SIDE};
const float STEP0 = {STEP0};
""" + """
uniform vec2 uGround[LEVELS];            // the camera within each lattice (m), so that the returns stay on the land
uniform vec2 uCell[LEVELS];              // and which cell that is, wrapped, for what is picked at random
uniform float uPx, uTime, uDim;
uniform vec3 uAcc, uHead;
uniform vec3 uCmap[16];
out vec4 vCol;
void gone() { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; vCol = vec4(0.0); }
void main() {
    int L = gl_VertexID / (SIDE * SIDE / 2), k = gl_VertexID - L * (SIDE * SIDE / 2);
    float s = STEP0 * exp2(float(L)), n = float(SIDE);
    vec2 cell = vec2(float(k % SIDE) - n * 0.5, float(k / SIDE));
    vec2 id = mod(cell + uCell[L], 1024.0) + float(L) * 37.0;
    vec2 p = (cell + vec2(h21(id), h21(id + 511.0)) * 0.9) * s - uGround[L];
    float d = length(p), reach = n * 0.5 * s;
    vec2 g = placeOf(p);
    // Each lattice takes over where the finer one ends, and both fade there.
    float a = smoothstep(reach, reach * 0.8, d) * (L == 0 ? 1.0 : smoothstep(reach * 0.36, reach * 0.52, d));
    if (d < NEAR * 1.1 || g.x < 0.0 || g.x > float(COLS - 1) || g.y >= float(ROWS - 1) || a < 0.01) { gone(); return; }
    vec4 f = fan(g);
    float v = g.y / float(ROWS - 1), u = g.x / float(COLS - 1), pick = h21(id + 77.0);
    vec4 m = heard(u, v);
    float lv = m.x * uMusic, glow = clamp(lv * lv + m.y * uMusic * 0.5, 0.0, 1.0);
    // Where the sound passes, the loose snow gets up.
    float lift = glow * pick * pick * min(d * 0.035, 9.0);
    gl_Position = uMVP * vec4(p.x, f.r + 0.03 + lift, p.y, 1.0);
    if (hidden(gl_Position, 0.02)) { gone(); return; }
    float haze = exp(-v * v * 1.3);
    float bright = 0.30 + 0.8 * f.b * f.b + 0.9 * m.w + 0.9 * glow;
    bright *= mix(0.35, 1.0, pick);
    int i = int(clamp(3.0 + 6.0 * f.b + 4.0 * m.w, 0.0, 15.0));
    vec3 c = mix(uCmap[i], mix(uAcc, uHead, 0.5), clamp(glow * 1.2 + m.w * 0.35, 0.0, 0.9));
    vCol = vec4(c, clamp(bright * a * haze, 0.0, 1.0) * uDim);
    gl_PointSize = uPx * clamp(46.0 / d, 1.5, 2.3) * (1.0 + 0.5 * glow + 0.2 * m.w);
}
"""
POINTS_FS = """
in vec4 vCol;
out vec4 outColor;
void main() {
    vec2 c = gl_PointCoord * 2.0 - 1.0;
    float a = vCol.a * smoothstep(1.0, 0.4, dot(c, c));
    outColor = vec4(vCol.rgb * a, a);
}
"""

TRACE_VS = SHARED + FETCH + HIDDEN + f"""
const int TRAIL = {TRAIL};
""" + """
uniform vec3 uTrail[TRAIL];              // x, z from the camera, and how hard the edge holds; the newest first
uniform vec2 uRes;
uniform float uPx;
out vec3 vEdge;                          // across the line (-1..1), age (0..1), half its width (px)
out float vHold;
void main() {
    int i = min(gl_VertexID >> 1, TRAIL - 1);
    float side = (gl_VertexID & 1) == 0 ? -1.0 : 1.0;
    int j = max(i - 1, 0), k = min(i + 1, TRAIL - 1);
    vec3 a = uTrail[j], q = uTrail[i], b = uTrail[k];
    vec4 A = uMVP * vec4(a.x, fan(placeOf(a.xy)).r + 0.04, a.y, 1.0), B = uMVP * vec4(b.x, fan(placeOf(b.xy)).r + 0.04, b.y, 1.0);
    vec4 Q = uMVP * vec4(q.x, fan(placeOf(q.xy)).r + 0.04, q.y, 1.0);
    vec2 t = (B.xy / B.w - A.xy / A.w) * uRes;
    t = normalize(t + vec2(1e-5, 0.0));
    // A hairline while he changes edges, and a stroke where the edge bears his weight.
    float hold = smoothstep(0.1, 1.0, abs(q.z));
    float wide = uPx * mix(0.55, 1.25, hold) * mix(0.85, 1.3, smoothstep(40.0, 14.0, Q.w)) + 0.8;
    Q.xy += vec2(-t.y, t.x) * side * wide / uRes * 2.0 * Q.w;
    float age = float(i) / float(TRAIL - 1);
    vHold = hold;
    vEdge = vec3(side, all(lessThan(abs(Q.xy), Q.ww)) && hidden(Q, 0.03) ? 2.0 : age, wide);
    gl_Position = Q;
}
"""
# The front of the scan, and of each of the last four kicks: a line at one distance from the
# instrument, which the land bends.
FRONT_VS = SHARED + FETCH + HEARD + HIDDEN + """
uniform float uFront[5], uFrontAmp[5];
uniform vec2 uRes;
uniform float uPx, uDim;
uniform vec3 uAcc, uHead;
out vec3 vEdge;
out vec4 vCol;
vec4 at(float u, float v) {
    float az = (u * 2.0 - 1.0) * uFan, d = distAt(v);
    vec2 q = vec2(sin(az) * uLook.y + cos(az) * uLook.x, cos(az) * uLook.y - sin(az) * uLook.x) * d;
    return uMVP * vec4(q.x, fan(vec2(u * float(COLS - 1), v * float(ROWS - 1))).r + d * 0.0008, q.y, 1.0);
}
void main() {
    float u = float(gl_VertexID >> 1) / float(COLS - 1), side = (gl_VertexID & 1) == 0 ? -1.0 : 1.0, v = uFront[gl_InstanceID];
    float amp = uFrontAmp[gl_InstanceID];
    vEdge = vec3(0.0); vCol = vec4(0.0);
    if (v <= 0.0 || v >= 1.0 || amp < 0.01) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
    vec4 A = at(max(u - 1.0 / float(COLS), 0.0), v), B = at(min(u + 1.0 / float(COLS), 1.0), v), Q = at(u, v);
    vec2 t = normalize((B.xy / B.w - A.xy / A.w) * uRes + vec2(1e-5, 0.0));
    float wide = 0.6 * uPx + 1.0;
    float a = hidden(Q, 0.012) ? 0.0 : amp * exp(-v * v * 1.1) * smoothstep(1.0, 0.75, v);
    if (gl_InstanceID > 0) a *= heard(u, v).x * smoothstep(0.10, 0.34, v);
    Q.xy += vec2(-t.y, t.x) * side * wide / uRes * 2.0 * Q.w;
    vEdge = vec3(side, 0.0, wide);
    vCol = vec4(mix(uAcc, uHead, 0.35), a * uDim);
    gl_Position = Q;
}
"""
FRONT_FS = """
in vec3 vEdge;
in vec4 vCol;
out vec4 outColor;
void main() {
    float a = vCol.a * clamp(vEdge.z - abs(vEdge.x) * vEdge.z, 0.0, 1.0);
    outColor = vec4(vCol.rgb * a, a);
}
"""

TRACE_FS = """
in vec3 vEdge;
in float vHold;
out vec4 outColor;
uniform float uDim, uPx, uKick;
uniform vec3 uAcc, uHead;
void main() {
    float x = abs(vEdge.x) * vEdge.z, a = clamp(vEdge.z - x, 0.0, 1.0);
    float core = 1.0 - smoothstep(0.0, vEdge.z, x), fresh = exp(-vEdge.y * 4.5);
    float seen = pow(clamp(1.0 - vEdge.y, 0.0, 1.0), 1.4);
    a *= seen * (0.45 + 0.55 * core) * (0.55 + 0.45 * vHold);
    vec3 c = mix(uAcc, uHead, fresh * (0.55 + 0.45 * uKick)) * (0.62 + 0.38 * fresh);
    outColor = vec4(c * a * uDim, a * uDim);
}
"""

# The rider's limbs as capsules, in the order of Descent.bones(), each with its share of the points.
LIMBS = (("front boot", 5), ("front shin", 7), ("front thigh", 10), ("back boot", 5), ("back shin", 7), ("back thigh", 10),
         ("hips", 6), ("front side", 12), ("back side", 12), ("shoulders", 7), ("front arm", 5), ("front forearm", 4),
         ("back arm", 5), ("back forearm", 4), ("neck", 2), ("head", 7))
SOLID = 12                              # discs along each limb that hide what is behind him
BOARD = 700                             # points of his board
_ENDS = [sum(n for _, n in LIMBS[:i + 1]) / sum(n for _, n in LIMBS) for i in range(len(LIMBS))]

RIDER_VS = SHARED + FETCH + HIDDEN + f"""
const int TRAIL = {TRAIL}, SPRAY = {SPRAY}, LIMBS = {len(LIMBS)}, SOLID = {SOLID}, BOARD = {BOARD};
const float TALL = {TALL}, FOCAL = {0.5 / math.tan(math.radians(FOV / 2)):.5f};
const float ENDS[LIMBS] = float[LIMBS]({", ".join(f"{e:.4f}" for e in _ENDS)});
""" + """
uniform vec3 uTrail[TRAIL];
uniform vec4 uBone[2 * LIMBS];           // each limb from a to b: a.xyz + radius, b.xyz + radius, from the middle of his board
uniform vec3 uBoard[2];                  // half of his board along, and half of it across
uniform vec2 uRes;
uniform float uPx, uTime, uDim, uKick, uGrain, uShow;
uniform vec3 uBg, uBg2, uAcc, uHead;
out vec4 vCol;
void gone() { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; vCol = vec4(0.0); }
void main() {
    vec3 at, base = vec3(uTrail[0].x, fan(placeOf(uTrail[0].xy)).r, uTrail[0].y);
    float a = 1.0, size = 1.2, warm = 1.0;
    int id = gl_VertexID;
    if (id < SPRAY) {
        // The snow that the edge throws up: each grain leaves the trace and falls beside it.
        float n = float(id), r1 = h11(n * 1.31), r2 = h11(n * 2.77 + 5.0), r3 = h11(n * 4.19 + 9.0);
        float t = fract(uTime * 0.9 + r1) / 0.9;
        float i = clamp(t * uGrain, 0.0, float(TRAIL) - 2.0);
        vec3 q = mix(uTrail[int(i)], uTrail[int(i) + 1], fract(i));
        vec2 along = normalize(uTrail[max(int(i) - 1, 0)].xy - uTrail[int(i) + 2].xy + vec2(0.0, 1e-4));
        float hold = abs(q.z);
        vec2 p = q.xy + vec2(along.y, -along.x) * sign(q.z) * (0.3 + 3.6 * r2 * r2 * hold) * t + along * 1.6 * r3 * t;
        float up = (0.5 + 3.3 * r3 * (0.35 + 0.65 * r2) * hold) * t - 2.6 * t * t;
        if (up < 0.0 || hold < 0.15) { gone(); return; }
        at = vec3(p.x, fan(placeOf(p)).r + up, p.y);
        a = uShow * (0.7 + 0.3 * uKick) * hold * (1.0 - t * 0.85) * mix(0.3, 1.0, r1);
        size = mix(0.9, 1.6, r1 * r1); warm = 0.55;
        gl_Position = uMVP * vec4(at, 1.0);
    } else {
        id -= SPRAY;
        float w0 = (uMVP * vec4(base, 1.0)).w, metre = FOCAL * uRes.y / w0;       // px for a metre at his place
        if (id < LIMBS * SOLID) {
            // first the dark of his body, so that no contour shines through him
            vec4 A = uBone[id / SOLID * 2], B = uBone[id / SOLID * 2 + 1];
            vec4 m = mix(A, B, (float(id % SOLID) + 0.5) / float(SOLID));
            gl_Position = uMVP * vec4(base + m.xyz * TALL, 1.0);
            if (hidden(gl_Position, 0.05)) { gone(); return; }
            gl_PointSize = 2.1 * m.w * TALL * metre;
            vCol = vec4(mix(uBg, uBg2, 0.5) * 0.62 * uDim, 1.0);
            return;
        }
        id -= LIMBS * SOLID;
        float n = float(id), r1 = h11(n * 1.7 + 3.0), r2 = h11(n * 3.3 + 1.0), r3 = h11(n * 5.9 + 2.0);
        vec3 seen = normalize(vec3(uLook.x, -0.25, uLook.y)), moon = normalize(vec3(-0.62, 0.62, -0.35));
        if (id < BOARD) {
            float t = r1 * 2.0 - 1.0, w = r2 < 0.5 ? r3 * 2.0 - 1.0 : (r3 < 0.5 ? -1.0 : 1.0);      // half of them on its rim
            float tip = smoothstep(0.72, 1.0, abs(t));
            at = uBoard[0] * t + uBoard[1] * w * sqrt(max(1.0 - pow(abs(t), 7.0), 0.0)) * (0.88 + 0.12 * t * t) + vec3(0.0, 0.10 * tip * tip, 0.0);
            a = abs(w) == 1.0 ? 0.9 : 0.35;
        } else {
            int c = 0;
            while (c < LIMBS - 1 && r1 > ENDS[c]) c++;
            vec4 A = uBone[c * 2], B = uBone[c * 2 + 1];
            float w = 6.2831853 * r3, t = r2;
            vec3 ax = normalize(B.xyz - A.xyz + vec3(1e-4)), e1 = normalize(cross(ax, vec3(0.31, 0.22, 0.93))), e2 = cross(ax, e1);
            vec3 nor = cos(w) * e1 + sin(w) * e2;
            if (c == LIMBS - 1) { t = t * 2.0 - 1.0; nor = normalize(nor * sqrt(1.0 - t * t) + ax * t); t = 0.5; }     // the head is round
            at = mix(A.xyz, B.xyz, t) + nor * mix(A.w, B.w, t);
            float facing = -dot(nor, seen);
            if (facing < -0.05) { gone(); return; }
            // Lines of one height lie round him as they do round the mountain.
            float step_ = 3.0 * uPx / (metre * TALL), off = abs(fract(at.y / step_) - 0.5) * 2.0;
            float light = max(dot(nor, moon), 0.0), rim = pow(1.0 - max(facing, 0.0), 3.0);
            a = (0.22 + 0.80 * light + 0.30 * rim) * smoothstep(0.45, 0.85, off);
            warm = clamp(0.35 + light + 0.3 * rim, 0.0, 1.0);
        }
        gl_Position = uMVP * vec4(base + at * TALL, 1.0);
        a = min(a, 1.0);
    }
    if (hidden(gl_Position, 0.05)) { gone(); return; }
    gl_PointSize = size * uPx;
    vCol = vec4(mix(uAcc, uHead, warm), a * uDim);
}
"""


def broad(levels: list[float]) -> list[float]:
    """Return the bands' levels as a broad swell across the slope, so that one tone isn't a column."""
    pad = [levels[0]] * 2 + levels + [levels[-1]] * 2
    return [0.11 * (a + e) + 0.23 * (b + d) + 0.32 * c for a, b, c, d, e in zip(pad, pad[1:], pad[2:], pad[3:], pad[4:])]


class Descent:
    """The way down: where the instrument and the rider are, and what the music did. No GL."""

    WAYS = ((70.0, 0.0051), (26.0, 0.0137))     # the bends of the valley, as in FAN_FS

    def __init__(self, t: float = 0.0):
        self.z = 1234.0 + 11.0 * t              # the camera's way down (m)
        self.t = t
        self.speed = 10.0
        self.scan = 0.6
        self.music = 0.0
        self.kick = 0.0
        self.fronts, self.front_amps = [9.0] * 4, [0.0] * 4
        self.swell = [0.0] * BANDS
        self.hist = bytearray(BANDS * 4 * HIST)
        self.head = 0
        self.row = 0.0
        # The trace keeps to fixed places on the land, each this many steps of TRAIL_M down the slope.
        self.at = math.floor((self.z + self.lead()) / TRAIL_M)
        self.trail = [self.place((self.at - i) * TRAIL_M)[:3] for i in range(TRAIL)]    # x, z, hold; the newest first

    def middle(self, z: float) -> float:
        return sum(a * math.sin(z * w) for a, w in self.WAYS)

    def lead(self) -> float:
        """Return the metres from the camera to the rider, who draws ahead and comes back over minutes."""
        return LEAD + 3.5 * math.sin(self.t * 0.0217) + 2.0 * math.sin(self.t * 0.0571)

    def place(self, z: float) -> tuple[float, float, float, float]:
        """Return the rider's x at z, z itself, how hard his edge holds there, and where he is in his turn.

        His turns are 37 to 55 m long and never quite alike. The hold is positive when he turns left,
        and throws the snow to the right.
        """
        phase = z * 0.142 + 1.7 * math.sin(z * 0.0137 + 1.0) + 1.1 * math.sin(z * 0.00531)
        rate = 0.142 + 0.02329 * math.cos(z * 0.0137 + 1.0) + 0.00584 * math.cos(z * 0.00531)
        across = 0.84 + 0.16 * math.sin(z * 0.0071)         # how far he turns out of the fall line
        return self.middle(z) + across / rate * math.sin(phase), z, across * math.sin(phase - 0.35), phase

    def step(self, dt: float, f: dict, energy: float) -> None:
        """Go on by dt seconds. f is the audio frame, energy its slow drive (0 to 1)."""
        self.t += dt
        self.music = f.get("music", 0.0)
        self.fronts = [(math.sqrt(40000.0 + 9600.0 * max(age, 0.0)) - 200.0) / 80.0 for age in f["ages"]]     # v at `row` rows, see HEARD
        self.front_amps = [a * self.music for a in f["amps"]]
        self.kick = max((a * math.exp(-age * 5.0) for a, age in zip(f["amps"], f["ages"])), default=0.0) * self.music
        self.speed += (9.5 + 6.5 * energy - self.speed) * (1.0 - math.exp(-dt * 0.8))
        self.z += self.speed * dt
        at = math.floor((self.z + self.lead()) / TRAIL_M)
        if at > self.at:
            new = [self.place(n * TRAIL_M)[:3] for n in range(at, max(self.at, at - TRAIL), -1)]
            self.trail, self.at = (new + self.trail)[:TRAIL], at
        self.scan += dt / SWEEP * (1.0 + 0.35 * energy)
        if self.scan > 1.9:
            self.scan = 0.0
        self.row += dt * 60.0
        lv, on = f.get("rlv") or [0.0] * BANDS, f.get("rpulse") or [0.0] * BANDS
        row = bytearray(BANDS * 4)
        row[0::4] = bytes(min(255, int(v * 255)) for v in lv[:BANDS])
        row[1::4] = bytes(min(255, int(v * 255)) for v in on[:BANDS])
        row[2::4] = bytes([min(255, int(self.kick * 255))]) * BANDS
        # The land rises in 0.1 s: at the pace of the bars it would tremble.
        k = 1.0 - math.exp(-dt / 0.1)
        self.swell = [a + (b - a) * k for a, b in zip(self.swell, broad(lv[:BANDS]))]
        row[3::4] = bytes(min(255, int(v * 255)) for v in self.swell)
        for _ in range(min(int(self.row), HIST)):
            self.head = (self.head + 1) % HIST
            self.hist[self.head * BANDS * 4:(self.head + 1) * BANDS * 4] = row
        self.row %= 1.0

    def bones(self, z: float) -> tuple[list[float], list[float]]:
        """Return the rider at z as LIMBS, from the middle of his board, and his board's two half axes.

        He rides with his left foot in front, so his chest is to the right of the way he goes. In a
        right turn he stands on his toes, in a left one he sits back over his heels.
        """
        a, b, ph = self.place(z + 0.2), self.place(z - 0.2), self.place(z - 0.6)[3]
        wx, wz = a[0] - b[0], a[1] - b[1]
        n = math.hypot(wx, wz)
        wx, wz = wx / n, wz / n
        sx, sz = wz, -wx                        # to his chest's side
        turn = -math.sin(ph)                    # -1: on his heels, 1: on his toes
        toes, low = 0.5 + 0.5 * turn, 0.35 + 0.65 * abs(turn)
        lean = 0.62 * turn
        cl, sl, ct, st = math.cos(lean), math.sin(lean), math.cos(lean * 1.15), math.sin(lean * 1.15)

        def world(along: float, side: float, up: float) -> tuple[float, float, float]:
            dz = wz * along + sz * side
            return wx * along + sx * side, up - FALL * dz * max(0.0, 1.0 - 0.7 * up), dz

        def body(along: float, side: float, up: float) -> tuple[float, float, float]:       # in his own upright
            return world(along, side * cl + up * sl, up * cl - side * sl + 0.13 * abs(sl))

        def mix(a: float, b: float) -> float:
            return a + (b - a) * toes
        hip, hip_s = 0.86 - 0.25 * low, mix(-0.27, -0.04)
        knee, knee_s = 0.47 - 0.05 * low, mix(0.15, 0.24)
        # His trunk bends over his knees and stays more upright than his legs.
        up_s = hip_s + mix(0.24, 0.10) - 0.20 * turn
        shoulder = hip + 0.44 - 0.03 * low
        sway = 0.05 * math.sin(ph * 0.5 + 0.8)
        fs, bs = (0.17, up_s - 0.06, shoulder - 0.02), (-0.19, up_s + 0.05, shoulder + 0.02)
        fe, be = (0.42, fs[1] + 0.07, shoulder - 0.17 + sway), (-0.42, bs[1] + 0.10, shoulder - 0.20 - sway)
        fh = (0.66, fs[1] + 0.20, shoulder - 0.22 + 0.10 * turn + sway)
        bh = (-0.58, bs[1] + 0.28, shoulder - 0.26 - 0.10 * turn - sway)
        fk, bk = (0.29, knee_s, knee), (-0.23, knee_s + 0.02, knee - 0.02)
        limbs = [((0.27, -0.03, 0.08), 0.075, (0.27, 0.10, 0.08), 0.06), ((0.27, 0.0, 0.12), 0.075, fk, 0.085), (fk, 0.09, (0.09, hip_s, hip), 0.125),
                 ((-0.27, -0.03, 0.08), 0.075, (-0.27, 0.10, 0.08), 0.06), ((-0.27, 0.0, 0.12), 0.075, bk, 0.085), (bk, 0.09, (-0.11, hip_s, hip), 0.125),
                 ((0.08, hip_s, hip + 0.03), 0.145, (-0.10, hip_s, hip + 0.03), 0.145),
                 ((0.06, hip_s, hip + 0.04), 0.14, (0.09, fs[1], shoulder - 0.10), 0.145), ((-0.08, hip_s, hip + 0.04), 0.14, (-0.10, bs[1], shoulder - 0.08), 0.145),
                 (fs, 0.09, bs, 0.09), (fs, 0.08, fe, 0.062), (fe, 0.062, fh, 0.05), (bs, 0.08, be, 0.062), (be, 0.062, bh, 0.05),
                 ((0.0, up_s, shoulder), 0.07, (0.04, up_s + 0.03, shoulder + 0.14), 0.065),
                 ((0.05, up_s + 0.03, shoulder + 0.20), 0.122, (0.06, up_s + 0.05, shoulder + 0.24), 0.122)]
        o, tip, edge = world(0.0, 0.0, 0.0), world(0.77, 0.0, 0.0), (0.135 * ct, -0.135 * st)
        return ([v for p, r, q, t in limbs for v in (*body(*p), r, *body(*q), t)],
                [*(t - c for t, c in zip(tip, o)), sx * edge[0], edge[1] - FALL * sz * edge[0], sz * edge[0]])

    def view(self, aspect: float) -> dict:
        """Return a frame's numbers for the shaders. Places count from the camera."""
        z = self.z
        lead = self.lead()
        cx = self.middle(z + 6.0)
        # Over minutes the camera climbs and sinks.
        high = 9.8 + 1.9 * math.sin(self.t * 0.0131) + 0.7 * math.sin(self.t * 0.07)
        aim = self.middle(z + 120.0) - cx
        yaw = math.atan2(aim * 0.55, 120.0) + 0.05 * math.sin(self.t * 0.043)
        # A narrow screen would lose the rider in the valley's bends, so there the view turns with him.
        follow = min(max((1.9 - aspect) / 1.2, 0.0), 1.0)
        yaw += (math.atan2(self.middle(z + lead) - cx, lead) - yaw) * follow
        look = (math.sin(yaw), math.cos(yaw))
        # He stays at about the same height of the screen, whatever the camera does.
        th = math.tan(math.radians(FOV) / 2)
        below = math.atan2(FALL * 330.0 * (1.0 - math.exp(-lead / 330.0)) + high, lead)
        pitch = below - math.atan(th * (0.60 + 0.05 * math.sin(self.t * 0.031)))
        fwd = norm((look[0], -math.tan(pitch), look[1]))
        right = (look[1], 0.0, -look[0])                    # x is to the right here, unlike in base.camera
        up = cross(fwd, right)
        near, far = 1.0, 6000.0
        mvp = [*(c / th / aspect for c in right), 0.0, *(c / th for c in up), 0.0,
               *((far + near) / (far - near) * c for c in fwd), -2.0 * far * near / (far - near), *fwd, 0.0]
        # The newest point of the trace goes with him, between the fixed ones.
        head = self.place(z + lead)
        pts = [head, *self.trail[:TRAIL - 1]]
        cells = [STEP0 * 2 ** k for k in range(LEVELS)]
        gx = cx + z * SHEAR                     # the land is sheared, but the returns' lattices aren't
        return {
            "mvp": mvp, "look": look, "fan": math.atan(th * aspect / 0.77),       # to the lower corners
            "at": (gx % PERIOD, z % PERIOD), "way": (*(z * w % math.tau for w in (self.WAYS[0][1], self.WAYS[1][1], 0.0023)), cx - self.middle(z)),
            "behind": (head[0] - cx + 2.4 * look[0], lead + 2.4 * look[1]), "slow": (z * 0.00137 % math.tau, z * 0.00091 % math.tau), "rise": (-FALL * z) % 1024.0, "eye": high,
            "trail": [c for p in pts for c in (p[0] - cx, p[1] - z, p[2])],
            "ground": [c for s in cells for c in (cx % s, z % s)],
            "cell": [c for s in cells for c in (math.floor(cx / s) % 1024, math.floor(z / s) % 1024)],
            "bones": self.bones(z + lead), "grain": self.speed * 1.06 / TRAIL_M,
        }


class DescentGL:
    """The GL objects of the scene on one screen. draw() needs a bound VAO."""

    def __init__(self, header: str):
        self.u: dict[tuple[int, str], int] = {}
        # GLES knows only the fixed index, the largest there is. GL has it from 4.3 and as an extension.
        self.restart = GL.GL_PRIMITIVE_RESTART_FIXED_INDEX
        self.floats = Floats()
        self.texs: dict[str, int] = {}
        self.fbos: dict[str, int] = {}
        self.half = None                        # the depth buffer's size
        self.progs: dict[str, int] = {}
        self.index = 0
        self.counts: list[int] = []             # the mesh's indices, and the depth pass's
        clip = "#define CLIP_N 1.0\n#define CLIP_F 6000.0\n"
        try:
            for name, vs, fs in (("land", FULL_VS, LAND_FS), ("fan", FULL_VS, FAN_FS), ("sky", FULL_VS, SKY_FS),
                                 ("depth", "#define DEPTH_ONLY\n" + MESH_VS, DEPTH_FS), ("mesh", MESH_VS, MESH_FS),
                                 ("points", clip + POINTS_VS, POINTS_FS), ("front", clip + FRONT_VS, FRONT_FS), ("trace", clip + TRACE_VS, TRACE_FS),
                                 ("rider", clip + RIDER_VS, POINTS_FS)):
                self.progs[name] = compile_program(header, vs, fs)
            was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
            try:
                self._target("land", GL.GL_RGBA16F, TEXELS, TEXELS, GL.GL_LINEAR, GL.GL_REPEAT)
                self._target("alt", GL.GL_R32F, COLS, ROWS, GL.GL_LINEAR, GL.GL_CLAMP_TO_EDGE)
                self._target("fan", GL.GL_RGBA32F, COLS, ROWS, GL.GL_NEAREST, GL.GL_CLAMP_TO_EDGE)
                GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT1, GL.GL_TEXTURE_2D, self.texs["alt"], 0)
                GL.glDrawBuffers(2, [GL.GL_COLOR_ATTACHMENT0, GL.GL_COLOR_ATTACHMENT1])
            finally:
                GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
            # The mesh in strips of two rows, the farthest first, so that the near land is drawn over the far.
            # The depth pass takes every second row and column, which come after the whole mesh.
            strips = array("I")
            for gap in (1, 2):
                for r in range((ROWS - 1) // gap * gap - gap, -1, -gap):
                    strips.extend(n for c in range(0, COLS, gap) for n in ((r + gap) * COLS + c, r * COLS + c))
                    strips.append(0xFFFFFFFF)
                self.counts.append(len(strips) - sum(self.counts))
            self.index = GL.glGenBuffers(1)
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, self.index)
            GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, 4 * len(strips), strips.tobytes(), GL.GL_STATIC_DRAW)
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
            self.texs["heard"] = GL.glGenTextures(1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.texs["heard"])
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, BANDS, HIST, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
            self._wrap(GL.GL_LINEAR, GL.GL_REPEAT)
        except Exception:
            self.close()
            raise
        self.baked = False

    @staticmethod
    def _wrap(filt, wrap) -> None:
        for k, v in ((GL.GL_TEXTURE_MIN_FILTER, filt), (GL.GL_TEXTURE_MAG_FILTER, filt),
                     (GL.GL_TEXTURE_WRAP_S, wrap), (GL.GL_TEXTURE_WRAP_T, wrap)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)

    def _target(self, name: str, fmt, w: int, h: int, filt, wrap) -> None:
        """Make a float texture and a framebuffer that draws into it, and leave that bound."""
        self.texs[name] = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.texs[name])
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, fmt, w, h, 0, GL.GL_RED if fmt == GL.GL_R32F else GL.GL_RGBA, GL.GL_FLOAT, None)
        self._wrap(filt, wrap)
        self.fbos[name] = GL.glGenFramebuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbos[name])
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, self.texs[name], 0)
        if GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) != GL.GL_FRAMEBUFFER_COMPLETE:
            raise RuntimeError(f"no float render target for the {name}")

    def _depth(self, w: int, h: int) -> None:
        """Bind the framebuffer with the depth texture, made again for a new size."""
        if self.half == (w, h):
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbos["depth"])
            return
        if "depth" not in self.texs:
            self.texs["depth"], self.fbos["depth"] = GL.glGenTextures(1), GL.glGenFramebuffers(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.texs["depth"])
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_DEPTH_COMPONENT24, w, h, 0, GL.GL_DEPTH_COMPONENT, GL.GL_UNSIGNED_INT, None)
        self._wrap(GL.GL_NEAREST, GL.GL_CLAMP_TO_EDGE)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbos["depth"])
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_TEXTURE_2D, self.texs["depth"], 0)
        GL.glDrawBuffers(1, [GL.GL_NONE])
        GL.glReadBuffer(GL.GL_NONE)
        self.half = (w, h)

    def close(self) -> None:
        """Free the GL objects. Their context must be current."""
        for p in self.progs.values():
            GL.glDeleteProgram(p)
        if self.texs:
            GL.glDeleteTextures(list(self.texs.values()))
        if self.fbos:
            GL.glDeleteFramebuffers(len(self.fbos), list(self.fbos.values()))
        if self.index:
            GL.glDeleteBuffers(1, [self.index])
        self.progs, self.texs, self.fbos, self.index = {}, {}, {}, 0
        self.u.clear()

    def loc(self, prog: int, name: str) -> int:
        k = (prog, name)
        if k not in self.u:
            self.u[k] = GL.glGetUniformLocation(prog, name)
        return self.u[k]

    def _use(self, name: str, v: dict, shared: dict) -> int:
        p = self.progs[name]
        GL.glUseProgram(p)
        for n, val in shared.items():
            at = self.loc(p, n)
            if at < 0:
                continue
            if isinstance(val, float):
                GL.glUniform1f(at, val)
            elif isinstance(val, int):
                GL.glUniform1i(at, val)
            elif len(val) == 2:
                GL.glUniform2f(at, *val)
            else:
                GL.glUniform3f(at, *val)
        if (at := self.loc(p, "uMVP")) >= 0:
            GL.glUniformMatrix4fv(at, 1, GL.GL_TRUE, self.floats(v["mvp"]))
        return p

    def draw(self, w: float, h: float, px: float, dim: float, t: float, col: dict, cmap: list, world: Descent, show: float = 1.0) -> None:
        """Draw one frame.

        Args:
            t: The shaders' clock in seconds.
            col: RGB for each name in COLOURS.
            cmap: The mode's 16 steps from grey to its brightest.
            show: How much of the thrown snow is shown. It fades while the clock starts again.
        """
        F = self.floats
        v = world.view(w / h)
        was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        vp = [int(n) for n in GL.glGetIntegerv(GL.GL_VIEWPORT)]
        steps = [c for rgb in cmap for c in rgb]
        shared = {**col, "uRes": (w, h), "uPx": px, "uDim": dim, "uTime": t, "uFan": v["fan"], "uLook": v["look"],
                  "uMusic": world.music, "uKick": world.kick, "uScan": world.scan, "uHeadRow": world.head + world.row,
                  "uLand": 0, "uFanTex": 3, "uHeard": 4, "uDepth": 5, "uAlt": 6, "uAt": v["at"], "uRise": v["rise"],
                  "uEye": v["eye"], "uBehind": v["behind"], "uGrain": v["grain"]}
        for unit, name in ((4, "heard"), (3, "fan"), (0, "land")):
            GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.texs[name])
            if name == "heard":
                GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
                GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, BANDS, HIST, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, bytes(world.hist))
        if not self.baked:
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbos["land"])
            GL.glViewport(0, 0, TEXELS, TEXELS)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
            self._use("land", v, {})
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.texs["land"])
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
            self.baked = True
        # the land in front of the camera
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbos["fan"])
        GL.glViewport(0, 0, COLS, ROWS)
        GL.glActiveTexture(GL.GL_TEXTURE3)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        p = self._use("fan", v, shared)
        GL.glUniform4f(self.loc(p, "uWay"), *v["way"])
        GL.glUniform2f(self.loc(p, "uSlow"), *v["slow"])
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.texs["fan"])
        GL.glActiveTexture(GL.GL_TEXTURE6)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.texs["alt"])
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, self.index)
        GL.glEnable(self.restart)
        # what hides what
        GL.glActiveTexture(GL.GL_TEXTURE5)
        hw, hh = max(1, int(w) // 2), max(1, int(h) // 2)
        self._depth(hw, hh)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        GL.glViewport(0, 0, hw, hh)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
        self._use("depth", v, shared)
        GL.glDrawElements(GL.GL_TRIANGLE_STRIP, self.counts[1], GL.GL_UNSIGNED_INT, ctypes.c_void_p(4 * self.counts[0]))
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.texs["depth"])
        # the picture
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
        GL.glViewport(*vp)
        # The land always covers what is below, as its far end lies a few degrees under the horizon.
        GL.glEnable(GL.GL_SCISSOR_TEST)
        GL.glScissor(vp[0], vp[1] + int(vp[3] * SKY_FROM), vp[2], vp[3])
        self._use("sky", v, shared)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glDisable(GL.GL_SCISSOR_TEST)
        p = self._use("mesh", v, shared)
        GL.glUniform3fv(self.loc(p, "uGrey"), 3, F([c for k in (2, 7, 12) for c in cmap[k]]))
        GL.glDrawElements(GL.GL_TRIANGLE_STRIP, self.counts[0], GL.GL_UNSIGNED_INT, None)
        GL.glDisable(self.restart)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        p = self._use("points", v, shared)
        GL.glUniform3fv(self.loc(p, "uCmap"), 16, F(steps))
        GL.glUniform2fv(self.loc(p, "uGround"), LEVELS, F(v["ground"]))
        GL.glUniform2fv(self.loc(p, "uCell"), LEVELS, F(v["cell"]))
        GL.glDrawArrays(GL.GL_POINTS, 0, RETURNS)
        p = self._use("front", v, shared)
        GL.glUniform1fv(self.loc(p, "uFront"), 5, F([world.scan, *world.fronts]))
        GL.glUniform1fv(self.loc(p, "uFrontAmp"), 5, F([0.6, *world.front_amps]))
        GL.glDrawArraysInstanced(GL.GL_TRIANGLE_STRIP, 0, 2 * COLS, 5)
        p = self._use("trace", v, shared)
        GL.glUniform3fv(self.loc(p, "uTrail"), TRAIL, F(v["trail"]))
        GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 2 * TRAIL)
        p = self._use("rider", v, {**shared, "uShow": show})
        GL.glUniform3fv(self.loc(p, "uTrail"), TRAIL, F(v["trail"]))
        bones, board = v["bones"]
        GL.glUniform4fv(self.loc(p, "uBone"), 2 * len(LIMBS), F(bones))
        GL.glUniform3fv(self.loc(p, "uBoard"), 2, F(board))
        GL.glDrawArrays(GL.GL_POINTS, 0, SPRAY + SOLID * len(LIMBS) + BOARD + BODY_POINTS)
        GL.glDisable(GL.GL_BLEND)
        GL.glActiveTexture(GL.GL_TEXTURE0)
