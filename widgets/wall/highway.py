"""Sound · Highway: a night drive through the map that a survey car leaves, and its GLSL.

A survey car scans in lines across the road, and its map keeps every line where it was measured. So
the lines stand still in the world, and the camera drives through them. The land is scan lines, the
road's marks and posts are streaks, the other cars trails of light. Music leaves the car as waves
(shaders.WAVES_VS), which light up what they pass and move nothing. Nothing is traced: each vertex
works out its own place. scenes.py calls HighwayGL.draw(), and citycar.py has the shape of the cars.
LiDAR · Highway (scan.py) is the same road, seen by a laser scanner alone.
"""
from __future__ import annotations

import ctypes
import math
from array import array

from OpenGL import GL

import citycar
from base import camera, cross, dot
from shaders import ATLAS_COLS, DITHER, EGO_X, GLYPHS, HASH, WAVE_STEPS, WAVES, WAVES_FS, WAVES_VS

# The origin that the shaders count from moves on in steps of PERIOD (m), so the GPU's float32 only
# sees small numbers. With the true distance, the shading would go flat within half an hour. PERIOD
# is a whole multiple of every spacing, so a step changes nothing on the screen.
PERIOD = 9360.0
# What is random for each thing adds the origin's own count of periods, which wraps after REPS: 150 km.
REPS = 16
# Traffic comes as each lane's offset, worked out in Python's doubles and wrapped after SLOTS vehicles.
SLOTS = 256
# Traffic by lane: x (m), speed (m/s, below zero if oncoming), slot (m), seed, share of trucks. The
# car's own lane is clear ahead, and both neighbours are slower, so it overtakes them.
LANES = ((1.85, 25.0, 34.0, 11.0, 0.05), (-5.35, 20.0, 30.0, 23.0, 0.5), (10.2, -29.0, 32.0, 31.0, 0.12),
         (13.8, -34.0, 38.0, 41.0, 0.04), (17.4, -24.0, 34.0, 53.0, 0.4))
# The road's middle over the distance z: waves of (how many to a PERIOD, height in m, phase). The
# tightest bend has a radius of about 290 m, the steepest slope is 7 %.
BENDS = ((5, 45.0, 0.0), (9, 48.0, 1.9), (13, 16.0, 4.1))
CLIMBS = ((7, 9.0, 0.7), (13, 4.0, 2.2))
# The scan lines run from NEAR to SIGHT ahead of the car (m), GAP apart, and HALF to each side. It is
# one grid for all distances. Every second line fades out where they crowd together. What is new
# fades in out of the haze, long before SIGHT. GAP is over three times what the car moves in a
# frame, or the lines would seem to run backwards.
NEAR, SIGHT, GAP, HALF = -20.0, 300.0, 2.5, 350.0
ROWS = round((SIGHT - NEAR) / GAP)
ACROSS, COLUMNS = 700, 440              # pieces of a line, and quads across the dark land below
TUNNEL = 360.0                          # m, its length
STRETCH = 3120.0                        # m of road with one tunnel, somewhere in its middle
RING = 5.0                              # m between a tunnel's scan lines
BINS, HIST = 40, 256                    # Audio.BINS and Audio.HIST
FOV = 44.0
FAR = 1400.0
REAR = -2.3                             # m, the tail of the car that is followed
SHUTTER = 1 / 28                        # s: how long a streak is in time


def wave(table, z: float) -> tuple[float, float]:
    """Return the sum of a table's waves at z, and its slope."""
    k = [(math.tau * n / PERIOD, a, ph) for n, a, ph in table]
    return sum(a * math.sin(w * z + ph) for w, a, ph in k), sum(a * w * math.cos(w * z + ph) for w, a, ph in k)


def _glsl_waves(name: str, table) -> str:
    """Return the table as GLSL: vec2 NAME(z), the value and the slope as in wave()."""
    terms = "".join(f"    p = z * {math.tau * n / PERIOD:.9f} + {ph:.3f}; r += vec2({a:.3f} * sin(p), {a * math.tau * n / PERIOD:.9f} * cos(p));\n"
                    for n, a, ph in table)
    return f"vec2 {name}(float z) {{\n    float p; vec2 r = vec2(0.0);\n{terms}    return r;\n}}\n"


# ════════════════════════════════════════════════════════════════════ shaders
# One block of uniforms for all the programs, filled once a frame (HighwayGL._fill): one call
# instead of two hundred.
BLOCK = """
layout(std140) uniform Drive {
    layout(row_major) mat4 uMVP;      // from metres off the road's middle at the car, along the world's axes
    layout(row_major) mat4 uCarMVP;   // from the car's own axes
    vec4 uCarAt;           // the road's middle at the car: x, height, distance from the origin (m); PERIODs gone by
    vec4 uClock;           // the clock (s), pixels to a logical one, the dim, a streak's length (m)
    vec4 uView;            // the picture (px), one over the tangent of half its height, the horizon (0 to 1 up)
    vec4 uHear;            // the sound: the history's newest row, whether music plays, bass, treble
    vec4 uEye;             // the camera from the car, along the car's axes (m), and how strong the last kick still is
    vec4 uSeen;            // the camera again, in uMVP's axes; how far the view's middle goes aside for each metre ahead
    vec4 uNext;            // the first tunnel, gantry, bridge and mast, from the car (m)
    vec4 uRow;             // the first scan line, from the car (m)
    vec4 uLane[5];         // side, offset, slot (m), seed
    vec4 uLaneB[5];        // share of trucks, whether it drives our way
    vec4 uCmap[16];
    vec4 uBg, uBg2, uGrid, uBody, uAcc, uHead;
};
"""
WORLD = (BLOCK + HASH
         + f"const float PH = {PERIOD:.1f}, REPS = {REPS:.1f}, SLOTS = {SLOTS:.1f}, "
           f"TUNNEL = {TUNNEL:.1f}, RING = {RING:.1f}, BINS = {BINS}.0, HIST = {HIST}.0;\n"
         + _glsl_waves("bendAt", BENDS) + _glsl_waves("climbAt", CLIMBS)
         + f"const float SIGHT = {SIGHT:.1f}, GAP = {GAP:.1f}, HALF = {HALF:.1f};\n" + """
uniform sampler2D uHist;             // the sound of the last 4.3 s, as in music.py: R spectrum, G flash of a kick

// a number that stays with a thing when the origin moves on; perP of them to a PERIOD
float wi(float k, float perP) { return mod(k + uCarAt.w * perP, perP * REPS); }

// a place by its distance s along the road, metres u to the left of the middle and height y over
// the road there. Far to the side, the lines run straight on: square to a bend they would cross.
vec3 place(float s, float u, float y) {
    vec2 b = bendAt(s);
    float n = inversesqrt(1.0 + b.y * b.y), out_ = max(abs(u) - 26.0, 0.0);
    float near = out_ > 0.0 ? sign(u) * (26.0 + 20.0 * out_ / (20.0 + out_)) : u;
    return vec3(b.x + n * near + (u - near), climbAt(s).x + y, s - b.y * n * near) - uCarAt.xyz;
}

float noise(vec2 p, float cell) {
    p /= cell;
    vec2 i = floor(p), f = p - i;
    f = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);          // no kink from one cell to the next
    float n = PH / cell, y0 = wi(i.y, n), y1 = wi(i.y + 1.0, n);
    return mix(mix(h21(vec2(i.x, y0) + cell), h21(vec2(i.x + 1.0, y0) + cell), f.x),
               mix(h21(vec2(i.x, y1) + cell), h21(vec2(i.x + 1.0, y1) + cell), f.x), f.y);
}
// how far inside the tunnel s is (m, below zero outside)
float tunnel(float s) {
    float o = s - uCarAt.z - uNext.x;
    return min(o, TUNNEL - o);
}
// metres from the edge of the road's own ground
float beside(float u) { return max(max(-12.5 - u, u - 24.0), 0.0); }

// The sound as in the city: a spectrogram laid round the car, bass ahead and treble behind, that leaves it at SPEED.
// What stands in the land stays where it is. The wave lights it up as it passes: the level (0 to 1) and the flash of a kick.
const float SPEED = 12.0, NEAREST = 3.5;
vec2 heard(float u, float rel) {
    vec2 at = vec2(u - (EGO), rel), v = vec2(0.0);
    float d = length(at), rows = max(d - NEAREST, 0.0) / SPEED * 60.0, most = 2.0 + 0.45 * d, bin = 0.5 - atan(at.x, at.y) / 6.2831853;
    if (uHear.y < 0.001 || d > 58.0) return v;
    // Averaged over more the further out it is: else what stands there would flicker.
    for (int i = -2; i <= 2; i++) {
        float f = float(i), r = clamp(rows + most * (fract(f * 0.618 + 0.5) - 0.5), 1.0, HIST - 4.0);     // the newest row is uHear.x's whole part
        v += (3.0 - abs(f)) / 9.0 * textureLod(uHist, vec2(fract(bin + 0.3 * f / BINS), (uHear.x - r + 0.5) / HIST), 0.0).rg;
    }
    return vec2(pow(v.r, 0.75), v.g) * smoothstep(58.0, 38.0, d) * uHear.y;
}
// the land's height over the road
float land(float s, float u, float rel, out vec2 snd) {
    float e = beside(u), x = u + bendAt(s).x, up = climbAt(s).x;
    snd = heard(u, rel);
    if (e <= 0.0) return u > 4.4 && u < 7.6 ? 0.12 : 0.0;
    vec2 q = vec2(x, s);
    float big = noise(q, 390.0), mid = noise(q + 71.0, 120.0), fine = noise(q + 13.0, 40.0);
    float r = 2.0 * noise(q + 200.0, 180.0) - 1.0, ridge = 1.12 - sqrt(r * r + 0.0144);      // a round back, not an edge
    float open = smoothstep(0.0, 70.0, e);
    float h = open * (34.0 * (big - 0.42) + 15.0 * (mid - 0.4) - up * smoothstep(30.0, 260.0, e))
            + smoothstep(0.0, 14.0, e) * 3.6 * (fine - 0.3)
            + smoothstep(60.0, 560.0, e) * (18.0 + 190.0 * ridge * big);
    float in_ = tunnel(s);
    h += smoothstep(-70.0, 6.0, in_) * smoothstep(0.0, 18.0, e) * (12.0 + 24.0 * smoothstep(0.0, 60.0, e) * (0.4 + mid));
    // the road over the bridge lies on a dam on both sides, not so steep that the scan lines miss it
    float dam = smoothstep(38.0, 6.0, abs(rel - uNext.z)) * smoothstep(2.0, 26.0, e) * (in_ > -12.0 ? 0.0 : 1.0);
    h = max(h, mix(h, 6.7, dam));
    return h;
}

#define LIT mix(uAcc.rgb, uHead.rgb, 0.5)      // what has light on it
vec3 cm(float x) {
    x = clamp(x, 0.0, 14.99);
    vec3 c = mix(uCmap[int(x)].rgb, uCmap[int(x) + 1].rgb, fract(x));
    const vec3 LUM = vec3(0.2126, 0.7152, 0.0722);             // grey, then more and more of the accent, as in the town
    return mix(c, LIT * (dot(c, LUM) / max(dot(LIT, LUM), 1e-3)), 0.10 + 0.70 * smoothstep(6.0, 10.0, x));
}
// the dark of the ground at a distance: how far it has gone into the air, and the light of the car's lamps on it
vec2 air(float rel, float u) {
    float d = max(rel, 0.0), a = (u - (EGO)) / (d + 6.0);
    return vec2(1.0 - exp(-d * 0.016), 0.34 * smoothstep(2.0, 14.0, rel) * exp(-d * 0.03) * exp(-a * a * 16.0));
}
// Where the i-th of n places in a line across is (m to the left). They are `step` apart and stand still in the world;
// which of them there are follows the view. The number that stays with a place is `id`.
float across(float i, float n, float step, float rel, out float id) {
    float mid = uSeen.x + uSeen.w * (rel - uSeen.z) - (bendAt(uCarAt.z + rel).x - uCarAt.x);
    id = floor(mid / step) + i - 0.5 * n;
    return id * step;
}
// half a line's width, more on a screen that is wider than 16:10
float half_() { return HALF * max(uView.x / uView.y / 1.6, 1.0); }
// How far a thing has come out of the haze, 0 to 1: everything fades in over the same way, and is there from half of SIGHT on.
float near_(float d) { return smoothstep(0.96 * SIGHT, 0.5 * SIGHT, d); }
float haze(float d) { return exp(-max(d, 0.0) * 0.0015) * near_(d); }
// the car's own lights on the road ahead
float beam(float rel, float u) {
    float a = (u - (EGO)) / (rel + 6.0);
    return smoothstep(3.0, 14.0, rel) * exp(-rel * 0.018) * exp(-a * a * 14.0);
}
""".replace("(EGO)", f"({EGO_X})"))

# A dot is a disc `size` px across, on the screen exactly where it belongs: its edge is worked out for each pixel.
# Without that a dot this small would jump from pixel to pixel, and the land would crawl.
DOT = """
out vec4 vCol;
out float vR;
void disc(float size) { vR = size * 0.5; gl_PointSize = size + 1.0; }
"""
HIDDEN = "{ gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 1.0; vR = 0.0; vCol = vec4(0.0); return; }"

# The dark ground: it hides what lies behind a hill. One instance is the strip between two lines.
GROUND_VS = WORLD + f"const float COLS = {COLUMNS:.1f};\n" + """
out vec4 vAt;              // distance, side (m), how solid, how far out of the haze
out vec2 vAir;
void main() {
    // Both ends of a strip have the same columns, so that its triangles stand still in the world as well.
    int v = gl_VertexID;
    float first = uRow.x + float(gl_InstanceID) * GAP, rel = first + float(v & 1) * GAP; vec2 snd;
    float id, step_ = 2.2 * half_() / COLS, u = across(float(v >> 1), COLS, step_, first, id), s = uCarAt.z + rel;
    // the road's edges are corners of the net
    if (abs(u + 12.5) < 0.5 * step_) u = -12.5; else if (abs(u - 24.0) < 0.5 * step_) u = 24.0;
    float y = land(s, u, rel, snd);
    float e = beside(u);
    y -= 0.05 + (0.0022 * max(rel, 0.0) + 0.25) * smoothstep(0.0, 8.0, e);
    vAt = vec4(rel, u, 1.0, near_(rel));
    vAir = air(rel, u);
    gl_Position = uMVP * vec4(place(s, u, y), 1.0);
}
"""
SKY = """
// The air and the dark of the city (city.HAZE and GROUND_FS), so that both scenes have one background.
float up() {                // how far up the view goes at this pixel, 0 at the horizon
    vec2 q = (gl_FragCoord.xy - uView.xy * vec2(0.5, uView.w)) * 2.0 / (uView.y * uView.z);
    return q.y / length(vec3(q, 1.0));
}
vec3 sky(float up) { return mix(uBg.rgb, uBg2.rgb, 0.95 * exp(-abs(up) * 7.0)); }
vec3 ground(float up, float gone) { return mix(uBg.rgb * 0.86, sky(up), gone); }
float corners() { vec2 q = (gl_FragCoord.xy / uView.xy * 2.0 - 1.0) * 0.75; return 1.0 - 0.20 * dot(q, q); }
"""
GROUND_FS = BLOCK + DITHER + SKY + f"const float EGO = {EGO_X};" + """
in vec4 vAt;
in vec2 vAir;
out vec4 outColor;
void main() {
    float high = up();
    vec3 col = ground(high, vAir.x) + uGrid.rgb * vAir.y;
    float u = abs(vAt.y - EGO);
    if (u < 6.0 && vAt.x < 6.0) {
        vec2 q = vec2(u, abs(vAt.x)) - vec2(0.8, 2.2);                 // the car's shadow
        float sd = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
        col *= 1.0 - 0.6 * smoothstep(0.8, -0.2, sd);
        vec2 g = vec2(u / 1.5, (vAt.x + 3.6) / 1.7);                    // its tail lights on the road
        col += uAcc.rgb * 0.05 * exp(-dot(g, g));
    }
    col = mix(sky(high), col, vAt.w);                                   // far off, the land is the air's colour
    outColor = vec4(dither8(col * corners() * uClock.z), 1.0);
}
"""
# A lorry beside the camera or a bridge over it would fill half the screen and be gone in one frame.
# So what comes close dissolves to its returns.
BODY_FS = GROUND_FS.replace("void main() {", "void main() {\n    if (vAt.z < 1.0 && dhash(gl_FragCoord.xy) >= vAt.z) discard;")
SKY_VS = "out vec2 vUV;\nvoid main() { vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); vUV = p; gl_Position = vec4(p * 2.0 - 1.0, 1.0, 1.0); }\n"
SKY_FS = BLOCK + DITHER + SKY + """
in vec2 vUV;
out vec4 outColor;
void main() {
    float high = up();
    vec3 col = ground(high, high < -0.0005 ? 1.0 - exp(max(uEye.y, 1.0) / high * 0.016) : 1.0);
    outColor = vec4(dither8(col * corners() * uClock.z), 1.0);
}
"""

# A tunnel is two arches. Point a (0 to 1) of an arch goes from its left foot over the top.
ARCH = """
vec2 arch(int bore, float a, float grow) {
    float t = 3.14159265 * a, c = cos(t), s = sin(t);
    float mid = bore == 0 ? -3.2 : 14.1, half_ = bore == 0 ? 8.3 : 8.0;
    return vec2(mid + (half_ + grow) * sign(c) * pow(abs(c), 0.62), (6.7 + grow) * pow(max(s, 0.0), 0.62));
}
"""
TUBE_VS = WORLD + ARCH + """
out vec4 vAt;
out vec2 vAir;
void main() {
    int bore = gl_InstanceID & 1, k = (gl_InstanceID >> 1) + (gl_VertexID & 1);
    float rel = uNext.x + float(k) * 20.0;
    vec2 q = arch(bore, float(gl_VertexID >> 1) / 24.0, 0.12);
    vAt = vec4(rel, 400.0, 1.0, near_(rel));
    vAir = air(rel, 400.0);
    gl_Position = uMVP * vec4(place(uCarAt.z + rel, q.x, q.y), 1.0);
}
"""

# The bridge's deck in three strips across the valley (its near side, its underside, its far side),
# then the plates of four signs.
SIGN = """
// the middle of sign n over our lanes, and its half size (m)
const vec2 SIGN_HALF = vec2(2.9, 1.3);
vec2 sign_(int n) { return vec2((n & 1) == 0 ? -5.6 : 0.9, 7.4); }
"""
DECK_VS = WORLD + SIGN + """
out vec4 vAt;
out vec2 vAir;
void main() {
    int n = gl_InstanceID; bool b = (gl_VertexID & 1) == 1;
    float x = float(gl_VertexID >> 1) * 8.5 - 64.0, y = b ? 7.9 : 6.6, z = n == 0 ? -5.95 : 5.95, at = uNext.z;
    if (n == 1) { y = 6.6; z = b ? 5.95 : -5.95; }
    if (n > 2) {
        vec2 m = sign_(n - 3);
        x = m.x + SIGN_HALF.x * (float(gl_VertexID >> 1) / 8.0 - 1.0); y = m.y + (b ? SIGN_HALF.y : -SIGN_HALF.y);
        z = -0.55; at = uNext.y + float((n - 3) >> 1) * 240.0;
    }
    vAt = vec4(at * 0.3, 400.0, smoothstep(-9.0, 8.0, at), near_(at));
    vAir = air(vAt.x, 400.0);
    gl_Position = uMVP * vec4(place(uCarAt.z + at + z, x, y), 1.0);
    if (tunnel(uCarAt.z + at) > -12.0) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
}
"""

# What the lanes carry. A vehicle's shape is a stack of outlines, for its dark body and its returns.
TRAFFIC = """
// vehicle i of a lane, counted from one behind the car: its distance from the car, false if the slot is empty
bool vehicle(int l, int i, out float rel, out float seed, out bool truck) {
    vec4 L = uLane[l];
    float k = floor((uCarAt.z - L.y) / L.z) - 1.0 + float(i), kw = mod(k, SLOTS);
    seed = kw + L.w;
    rel = (k + 0.3 + 0.4 * h11(kw * 3.1 + L.w)) * L.z + L.y - uCarAt.z;
    truck = h11(kw * 5.7 + L.w) < uLaneB[l].x;
    return h11(kw * 1.73 + L.w) >= 0.36;
}
float solid(float rel, bool truck) { return truck ? smoothstep(12.0, 19.0, rel) : smoothstep(-15.0, -6.0, rel); }
float way(int l) { return uLaneB[l].y > 0.0 ? 1.0 : -1.0; }      // which way it drives
// The dark body, a little inside the returns: height h (0 to 1) and place t (0 to 1, from the back round the left
// side) on its outline. Side, height, along.
vec3 hull(bool truck, float h, float t) {
    // round a box of this many metres at an even pace, then its corners off
    vec2 b = truck ? vec2(1.2, 6.0) : vec2(0.88, 2.2);
    float w = t * 4.0 * (b.x + b.y) - b.x;
    vec2 r = w < b.x ? vec2(w / b.x, -1.0) : w < b.x + 2.0 * b.y ? vec2(1.0, (w - b.x) / b.y - 1.0)
           : w < 3.0 * b.x + 2.0 * b.y ? vec2(1.0 - (w - b.x - 2.0 * b.y) / b.x, 1.0) : vec2(-1.0, 1.0 - (w - 3.0 * b.x - 2.0 * b.y) / b.y);
    float o = truck ? 14.0 : 5.0;
    r /= pow(pow(abs(r.x), o) + pow(abs(r.y), o), 1.0 / o);
    if (truck) return vec3(r.x * 1.2, 0.75 + 3.15 * h, r.y * 6.0 - 0.35);
    float y = 0.24 + 1.08 * h, g = smoothstep(0.80, 0.88, y), k = clamp((y - 0.86) / 0.46, 0.0, 1.0);
    float z = mix(mix(-2.2, -1.9 + 0.9 * k, g), mix(2.2, 1.05 - 0.95 * k, g), r.y * 0.5 + 0.5);
    y -= (1.0 - g) * (y - 0.24) * 0.42 * smoothstep(0.7, 2.2, z);             // the bonnet falls away
    return vec3(r.x * mix(0.88, 0.76 - 0.2 * k, g), y, z);
}
"""
BODY_VS = WORLD + TRAFFIC + """
out vec4 vAt;
out vec2 vAir;
void main() {
    int l = gl_InstanceID % 5, i = gl_InstanceID / 5;
    float rel, seed; bool truck;
    vAt = vec4(0.0, 400.0, 1.0, 0.0);
    vAir = vec2(0.0);
    if (!vehicle(l, i, rel, seed, truck)) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
    vAt.xzw = vec3(rel * 0.5, solid(rel, truck), near_(rel));
    vAir = air(vAt.x, 400.0);
    int q = gl_VertexID / 6, c = gl_VertexID % 6;                         // 8 bands of 16, the last closes the top
    ivec2 at = ivec2(q % 16, q / 16) + ivec2(c == 1 || c == 2 || c == 4 ? 1 : 0, c == 2 || c == 4 || c == 5 ? 1 : 0);
    vec3 p = hull(truck, min(float(at.y) / 7.0, 1.0), float(at.x) / 16.0) * vec3(at.y == 8 ? 0.0 : 1.0, 1.0, at.y == 8 ? 0.2 : 1.0);
    p.xz *= way(l);
    gl_Position = uMVP * vec4(place(uCarAt.z + rel + p.z, uLane[l].x + p.x, p.y), 1.0);
}
"""

# ---------------------------------------------------------------- the returns
RINGS_VS = WORLD + ARCH + DOT + """
const int N = 340;
void main() {
    int bore = gl_InstanceID & 1, k = gl_InstanceID >> 1, more = k - int(TUNNEL / RING) - 1;
    float layer = 0.0;                              // a mouth has three more lines, outside the first
    if (more >= 0) { layer = float(more % 3 + 1); k = more < 3 ? 0 : int(TUNNEL / RING); }
    bool mouth = more >= 0 || k == 0 || k == int(TUNNEL / RING);
    float id = float(gl_VertexID) + 311.0 * float(gl_InstanceID);
    float rel = uNext.x + float(k) * RING, a = (float(gl_VertexID) + h11(id * 0.7)) / float(N);
    if (rel < -16.0 || rel > SIGHT) """ + HIDDEN + """
    vec2 q = arch(bore, a, layer * 0.28);
    vec2 snd = heard(q.x, rel);
    bool rib = k % 4 == 0;
    float I = (rib ? 6.5 : 3.0) + 2.0 * h11(id * 3.3) + 9.0 * snd.r + (mouth ? 4.0 : 0.0);
    float lift = snd.g * 0.7;
    vec3 c = mix(cm(I), LIT, lift * 0.85);
    vCol = vec4(c * (0.95 + 0.4 * lift), exp(-max(rel, 0.0) * 0.004) * (rib || mouth ? 1.0 : 0.8) * near_(rel) * uClock.z);
    gl_Position = uMVP * vec4(place(uCarAt.z + rel + (h11(id * 1.9) - 0.5) * 0.18, q.x, q.y), 1.0);
    disc(clamp(uClock.y * 40.0 / gl_Position.w, 1.2 * uClock.y, 2.6 * uClock.y));
}
"""
# A car of the traffic: the points of citycar.py, those that face the camera.
CARS_VS = WORLD + TRAFFIC + DOT + """
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNrm;
layout(location = 2) in vec2 aTag;      // its kind (citycar.LINE ...), and its rank from 0 to 1: a small car keeps the first
uniform float uFirst;                   // the first vehicle of each lane
void main() {
    int l = gl_InstanceID % 5, i = gl_InstanceID / 5 + int(uFirst);
    float rel, seed; bool truck;
    if (!vehicle(l, i, rel, seed, truck) || truck || rel > SIGHT || rel < -16.0) """ + HIDDEN + """
    float w = way(l), s = uCarAt.z + rel, id = float(gl_VertexID) + 31.0 * seed;
    vec2 b = bendAt(s); b.x = inversesqrt(1.0 + b.y * b.y);
    vec3 at = place(s + aPos.z * w, uLane[l].x + aPos.x * w, aPos.y), n = vec3(aNrm.x * w, aNrm.y, aNrm.z * w);
    n = vec3(b.x * (n.x + b.y * n.z), n.y, b.x * (n.z - b.y * n.x));
    vec3 to = uSeen.xyz - at;
    float far = length(to);
    float most = clamp(42.0 / far, 0.2, 1.0);       // the further off, the fewer: each fades
    if (dot(n, to) < -0.1 * far || aTag.y > most) """ + HIDDEN + """
    bool lamp = aTag.x == 2.0, head = aTag.x == 4.0;
    vec2 snd = heard(uLane[l].x, rel);
    float I = (aTag.x == 1.0 ? 3.0 : 6.5) + 2.0 * max(n.y, 0.0) + 1.5 * h11(id * 3.3) + 7.0 * snd.r + (head ? 7.0 : 0.0);
    vec3 c = lamp ? uAcc.rgb * 1.1 : mix(cm(I), LIT, snd.g * 0.5);
    float near = smoothstep(-15.0, -7.0, rel) * near_(rel) * (most < 1.0 ? smoothstep(most, 0.75 * most, aTag.y) : 1.0);
    vCol = vec4(c, (lamp || head ? 1.0 : 0.85) * near * exp(-max(rel, 0.0) * 0.007) * uClock.z);
    gl_Position = uMVP * vec4(at, 1.0);
    disc(clamp(uClock.y * 34.0 / gl_Position.w, 1.1 * uClock.y, 2.1 * uClock.y) * (lamp ? 1.3 : 1.0));
}
"""
# A lorry, as lines of dots: the edges of its box and its cab, the ribs of its sides, wheels, and the scanner's rows.
LORRY_LINES = 57
LORRIES_VS = WORLD + TRAFFIC + DOT + """
uniform float uFirst;
uniform int uDots;          // how many to a line
// edge i (0 to 11) of a box at f along it
vec3 edge(int i, float f, vec3 lo, vec3 hi) {
    vec2 c = vec2(float(i & 1), float((i >> 1) & 1));
    vec3 q = i < 4 ? vec3(f, c) : i < 8 ? vec3(c.x, f, c.y) : vec3(c, f);
    return mix(lo, hi, q);
}
void main() {
    int l = gl_InstanceID % 5, i = gl_InstanceID / 5 + int(uFirst), n = gl_VertexID / uDots;
    float rel, seed, id = float(gl_VertexID); bool truck;
    if (!vehicle(l, i, rel, seed, truck) || !truck || rel > SIGHT) """ + HIDDEN + """
    float f = (float(gl_VertexID % uDots) + 0.3 + 0.4 * h11(id * 0.9 + seed)) / float(uDots), I = 7.5, a = 1.0;
    const vec3 LO = vec3(-1.25, 1.0, -6.6), HI = vec3(1.25, 4.0, 3.3);
    vec3 p;
    if (n < 12) p = edge(n, f, LO, HI);
    else if (n < 24) { p = edge(n - 12, f, vec3(-1.2, 0.6, 3.9), vec3(1.2, 3.7, 5.9)); I = 6.5; }
    else if (n < 40) { int k = n - 24; p = vec3((k & 1) == 0 ? LO.x : HI.x, mix(LO.y, HI.y, f), LO.z + float((k >> 1) + 1) * 1.1); I = 3.5; a = 0.6; }
    else if (n == 40) { p = vec3(0.0, mix(LO.y, HI.y, f), LO.z); I = 5.0; }
    else if (n == 41) { p = vec3(mix(-1.2, 1.2, f), 0.6, LO.z); I = 8.0; }
    else if (n < 44) { p = vec3(n == 42 ? -1.2 : 1.2, 0.62, mix(-2.2, 3.0, f)); I = 5.0; }
    else if (n < 52) {
        int k = n - 44; float t = f * 6.2831853, z = (k >> 1) == 3 ? 4.9 : -5.6 + 1.25 * float(k >> 1);
        p = vec3((k & 1) == 0 ? -1.22 : 1.22, 0.5 + 0.48 * sin(t), z + 0.48 * cos(t)); I = 4.5; a = 0.8;
    } else {                                        // up one side, over the back, down the other
        float w = f * 22.3 - 9.9; p = vec3(clamp(w, 0.0, 2.5) - 1.25, 1.5 + 0.5 * float(n - 52), LO.z + max(max(-w, w - 2.5), 0.0));
        I = 3.0 + 1.5 * h11(id * 3.3); a = 0.6;
    }
    float w = way(l), s = uCarAt.z + rel;
    vec2 snd = heard(uLane[l].x, rel);
    vec3 c = mix(cm(I + 1.5 * h11(id * 5.3) + 7.0 * snd.r), LIT, snd.g * 0.5);
    vCol = vec4(c, a * near_(rel) * (uDots > 32 && (gl_VertexID & 1) == 1 ? smoothstep(96.0, 62.0, rel) : 1.0) * mix(0.3, 0.9, smoothstep(0.0, 26.0, rel)) * exp(-max(rel, 0.0) * 0.006) * uClock.z);
    gl_Position = uMVP * vec4(place(s + p.z * w, uLane[l].x + p.x * w, p.y), 1.0);
    disc(clamp(uClock.y * 36.0 / gl_Position.w, 1.1 * uClock.y, 2.2 * uClock.y));
}
"""
# Gantries, bridges and light masts, as lines of dots from A to B.
FRAMES_VS = WORLD + DOT + """
const int N = 120;
void main() {
    int i = gl_VertexID / N;
    float f = (float(gl_VertexID % N) + h11(float(gl_VertexID) * 0.7)) / float(N), id = float(gl_VertexID);
    vec3 A, B; float at, I = 6.0, a = 1.0;
    if (i < 96) {                                   // 3 gantries of 32: a truss over our lanes on two legs
        at = uNext.y + float(i / 32) * 240.0; i %= 32;
        if (i < 8) {
            float x = i < 4 ? -11.9 : 5.7, a = float(i & 1) * 0.6 - 0.3, b = float((i >> 1) & 1) * 0.7 - 0.35;
            A = vec3(x + a, 0.0, b); B = vec3(x + a, 8.0, b);
        } else if (i < 12) {
            float y = (i & 1) == 0 ? 6.9 : 8.0, z = i < 10 ? -0.35 : 0.35;
            A = vec3(-12.2, y, z); B = vec3(6.0, y, z); I = 8.0;
        } else {
            float k = float(i - 12) * 0.9; bool up = (i & 1) == 0;
            A = vec3(-12.0 + k, up ? 6.9 : 8.0, -0.35); B = vec3(-12.0 + k + 0.9, up ? 8.0 : 6.9, -0.35);
            if (f > 0.3) """ + HIDDEN + """
            f /= 0.3;
        }
    } else if (i < 220) {                           // a bridge: deck edges and rails, near and far, and its piers
        at = uNext.z; i -= 96;
        if (i < 112) {                              // 7 lines a side, each in 8 pieces
            float face = i < 56 ? -6.0 : 6.0, j = float(i % 7), x = float((i / 7) % 8) * 17.0 - 64.0;
            float y = j < 5.0 ? 6.6 + j * 0.33 : 8.4 + (j - 5.0) * 0.55;
            A = vec3(x, y, face); B = vec3(x + 17.0, y, face); I = j > 4.5 ? 8.5 : 6.5;
        } else {
            int k = i - 112; float x = k % 3 == 0 ? -13.6 : (k % 3 == 1 ? 6.0 : 25.2); int c = k / 3;
            A = vec3(x + (float(c & 1) - 0.5) * 1.1, 0.0, c < 2 ? -2.6 : 2.6); B = A + vec3(0.0, 6.6, 0.0); I = 5.0;
        }
        id *= 1.3;
    } else {                                        // 14 masts of 3 lines
        i -= 220; at = uNext.w + float(i / 3) * 65.0; i %= 3;
        A = i == 0 ? vec3(6.0, 0.0, 0.0) : vec3(6.0, 11.6, 0.0);
        B = i == 0 ? vec3(6.0, 11.6, 0.0) : vec3(i == 1 ? 2.6 : 9.4, 12.0, 0.0);
        I = 4.5;
    }
    float s = uCarAt.z + at;
    if (tunnel(s) > -12.0 || at > SIGHT) """ + HIDDEN + """
    vec3 p = mix(A, B, f);
    if (gl_VertexID < N * 220) a = smoothstep(68.0, 34.0, abs(p.x - 4.0));          // a bridge's rails end in the dark
    p.xz += (vec2(h11(id * 1.1), h11(id * 2.3)) - 0.5) * 0.05;
    vec2 snd = heard(p.x, at);
    float lift = snd.g * 0.6;
    vec3 c = mix(cm(I + 2.0 * h11(id * 3.3) + 4.0 * snd.r), LIT, lift);
    vCol = vec4(c, haze(at) * haze(at) * smoothstep(-13.0, 12.0, at) * a * uClock.z);
    gl_Position = uMVP * vec4(place(s + p.z, p.x, p.y), 1.0);
    disc(clamp(uClock.y * 40.0 / gl_Position.w, 1.15 * uClock.y, 2.6 * uClock.y));
}
"""
# A gantry's two signs. The paint sends the light straight back, so their letters are the brightest thing there is.
SIGNS_VS = WORLD + SIGN + f"const vec2 GLYPHS_AT = vec2({ATLAS_COLS}.0, {math.ceil(len(GLYPHS) / ATLAS_COLS)}.0);\nconst float GLYPH_N = {len(GLYPHS)}.0;" + DOT + """
uniform sampler2D uAtlas;
const int W = 108, H = 48;
void main() {
    int n = gl_InstanceID; float at = uNext.y + float(n >> 1) * 240.0, s = uCarAt.z + at, id = float(gl_VertexID);
    vec2 q = (vec2(gl_VertexID % W, gl_VertexID / W) + 0.5) / vec2(W, H);
    bool edge = q.x < 0.012 || q.x > 0.988 || q.y < 0.04 || q.y > 0.96;
    float on = edge ? 1.0 : 0.0;
    vec2 g = vec2(q.x * 5.6 - 0.3, q.y * 2.24 - 0.12), c = floor(g), f = (fract(g) - 0.5) * 0.86 + 0.5;       // five letters, two lines
    float key = wi(floor(s / 240.0), PH / 240.0) * 4.0 + float(n & 1);
    if (!edge && c.x >= 0.0 && c.x < 5.0 && c.y >= 0.0 && c.y < 2.0 && (c.y > 0.5 || c.x < 2.0 + floor(h11(key) * 3.0))) {
        float ix = floor(h11(key * 7.7 + c.x * 3.1 + c.y * 19.0) * GLYPH_N);
        vec2 cell = vec2(mod(ix, GLYPHS_AT.x), floor(ix / GLYPHS_AT.x));
        on = step(0.4, textureLod(uAtlas, (cell + 1.0 - f) / GLYPHS_AT, 0.0).r);
    }
    if (tunnel(s) > -12.0 || at > SIGHT || (on < 0.5 && h11(id * 1.9 + key) > 0.10)) """ + HIDDEN + """
    vec2 snd = heard(-1.75, at);
    vec3 col = on > 0.5 ? mix(cm(13.0), LIT, 0.25 + 0.6 * snd.g) : cm(3.0);
    vCol = vec4(col, (on > 0.5 ? 0.95 : 0.6) * smoothstep(-13.0, 16.0, at) * exp(-max(at, 0.0) * 0.0035) * near_(at) * uClock.z);
    vec2 mid = sign_(n);
    gl_Position = uMVP * vec4(place(s - 0.6, mid.x - (q.x * 2.0 - 1.0) * SIGN_HALF.x, mid.y + (q.y * 2.0 - 1.0) * SIGN_HALF.y), 1.0);
    disc(clamp(uClock.y * 46.0 / gl_Position.w, 1.0 * uClock.y, 3.2 * uClock.y));
}
"""
DOTS_FS = """
in vec4 vCol;
in float vR;
out vec4 outColor;
void main() {
    float d = length(gl_PointCoord - 0.5) * (2.0 * vR + 1.0), a = vCol.a * clamp(vR + 0.5 - d, 0.0, 1.0);
    if (a < 0.003) discard;
    outColor = vec4(vCol.rgb * a, a);
}
"""

# ---------------------------------------------------------------- streaks
# Whatever stands by the road is drawn from where it is to where it was a moment ago, seen from the
# car. One instance is one streak: a strip of four corners round the line from a to b on the screen.
STREAK = """
out vec4 vCol;
out vec4 vBar;             // along from a, across (-1 to 1) and the length, all in half widths; light left at b (2: it ends square)
void streak(vec3 a, vec3 b, vec4 col, float size, float least, float most, float tail) {
    vec4 p = uMVP * vec4(a, 1.0), q = uMVP * vec4(b, 1.0);
    if (p.w < 0.6 && q.w < 0.6) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); vCol = vec4(0.0); vBar = vec4(0.0); return; }
    if (p.w < 0.6) p = mix(q, p, (q.w - 0.6) / (q.w - p.w));
    if (q.w < 0.6) q = mix(p, q, (p.w - 0.6) / (p.w - q.w));
    vec2 half_ = uView.xy * 0.5, d = q.xy / q.w * half_ - p.xy / p.w * half_;
    float len = length(d);
    vec2 dir = len > 0.01 ? d / len : vec2(0.0, 1.0), side = vec2(-dir.y, dir.x);
    bool end = (gl_VertexID & 2) != 0;
    float s = (gl_VertexID & 1) == 0 ? -1.0 : 1.0;
    vec4 e = end ? q : p;
    float r = clamp(size * 0.5 * half_.y * uView.z / e.w, least * uClock.y * 0.5, most * uClock.y * 0.5) + 0.5;
    e.xy += (side * s + dir * (end ? 1.0 : -1.0)) * r / half_ * e.w;
    gl_Position = e;
    vCol = col;
    vBar = vec4(end ? len / r + 1.0 : -1.0, s, len / r, tail);
}
void none() { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); vCol = vec4(0.0); vBar = vec4(0.0); }
"""
STREAK_FS = """
in vec4 vCol;
in vec4 vBar;
out vec4 outColor;
void main() {
    float over = max(max(-vBar.x, vBar.x - vBar.z), 0.0);                 // past the ends: round caps
    if (over > 0.0 && vBar.w > 1.5) discard;
    float r = length(vec2(over, vBar.y));
    float a = vCol.a * smoothstep(1.0, 0.4, r) * mix(1.0, min(vBar.w, 1.0), clamp(vBar.x / max(vBar.z, 0.01), 0.0, 1.0));
    if (a < 0.003) discard;
    outColor = vec4(vCol.rgb * a, a);
}
"""
_STREAKS = WORLD + STREAK
# The land: loose dots along each scan line, which is a smooth strip of ACROSS pieces. LAND_FS puts the
# dots on it, each with a place and light of its own that stand still in the world. They are DOT_GAP m
# apart near the car. Further off every second one fades out, and then every second one of the rest,
# so they never run together into a line. GL points shimmered here.
DOT_GAP = 0.14
LAND_VS = _STREAKS + f"const float ACROSS = {ACROSS}.0, DOT_GAP = {DOT_GAP};\n" + """
out float vDot;            // the dots so far along the line
out vec2 vLoose;           // the line's own number, and how far beside it a dot can be (px)
void main() {
    float rel = uRow.x + float(gl_InstanceID) * GAP, id, step_ = 2.0 * half_() / ACROSS; vec2 snd, none_;
    float u = across(float(gl_VertexID >> 1), ACROSS, step_, rel, id), e = beside(u), s = uCarAt.z + rel, w = near_(rel) * smoothstep(0.0, 5.0, e);
    vec4 at = uMVP * vec4(place(s, u, 0.0), 1.0);           // well beside the screen: spare the noise
    if (rel > SIGHT || abs(at.x) > abs(at.w) * 1.3 + 12.0) { none(); return; }
    float y = land(s, u, rel, snd), y2 = land(s + GAP, u, rel + GAP, none_), slope = (y2 - y) / GAP;
    vec4 p = uMVP * vec4(place(s, u, y), 1.0), q = uMVP * vec4(place(s, u + step_, land(s, u + step_, rel, none_)), 1.0), r = uMVP * vec4(place(s + GAP, u, y2), 1.0);
    if (p.w < 0.6) { none(); return; }
    vec2 half_px = uView.xy * 0.5, d = (q.xy * p.w - p.xy * q.w) * half_px, dir = d / max(length(d), 1e-6), side = vec2(-dir.y, dir.x);
    // Where the lines crowd together each is fainter, so that a slope seen along its length doesn't glare.
    float apart = r.w > 0.6 ? abs(dot((r.xy / r.w - p.xy / p.w) * half_px, side)) / uClock.y : 20.0;
    float k = floor(s / GAP + 0.5);
    if (mod(k, 2.0) > 0.5) w *= smoothstep(3.0, 8.0, apart);
    w *= mix(0.42, 1.0, smoothstep(0.0, 7.0, apart)) * (0.8 + 0.2 * smoothstep(-0.12, 0.25, slope));
    // While music plays, the land near the car steps back behind the waves.
    w *= mix(1.0, 0.5 + 0.5 * smoothstep(30.0, 54.0, length(vec2(u - (EGO), rel))), uHear.y) * smoothstep(-14.0, 16.0, rel);
    // a slope that faces the car is bright
    float I = 5.5 + 11.0 * clamp(slope, 0.0, 0.55) + 9.0 * snd.r * snd.r;
    vec3 c = mix(cm(min(I, 12.0)), LIT, min(snd.g * 0.7, 1.0));
    float R = clamp(20.0 / p.w, 0.68, 1.25) * uClock.y * (1.0 + 0.4 * snd.r);
    vLoose = vec2(h11(wi(k, PH / GAP) * 0.37) * 97.0, clamp(0.16 * apart, 0.4, 5.0) * uClock.y);
    float over = (float(gl_VertexID & 1) * 2.0 - 1.0) * (R + 1.0 + vLoose.y);
    p.xy += side * over / half_px * p.w;
    gl_Position = p;
    vCol = vec4(c, 0.95 * w * haze(rel) * uClock.z);
    vBar = vec4(0.0, over, R, 0.0);                     // px across, and a dot's radius in px
    vDot = u / DOT_GAP;
}
""".replace("(EGO)", f"({EGO_X})")
LAND_FS = HASH + """
in vec4 vCol, vBar;
in float vDot;
in vec2 vLoose;
out vec4 outColor;
void main() {
    float R = vBar.z, px = 1.0 / max(length(vec2(dFdx(vDot), dFdy(vDot))), 1e-4);      // px from dot to dot
    float far = max(log2(5.0 * R / px), 0.0), each = exp2(floor(far)), loose = 0.36 * exp2(far), a = 0.0;
    float n = floor(vDot / each + 0.5);
    for (float i = -1.0; i <= 1.0; i++) {               // of every `each` dots there is one, and every second of those goes
        float id = (n + i) * each, seed = id * 0.731 + vLoose.x;
        vec2 at = vec2((id + loose * (h11(seed) * 2.0 - 1.0) - vDot) * px, (h11(seed + 41.3) * 2.0 - 1.0) * vLoose.y - vBar.y);
        float light = 0.55 + 0.55 * h11(seed + 17.9);
        if (mod(n + i, 2.0) > 0.5) light *= 1.0 - fract(far);
        a = max(a, light * clamp(R + 0.5 - length(at), 0.0, 1.0));
    }
    a *= vCol.a;
    if (a < 0.003) discard;
    outColor = vec4(vCol.rgb * a, a);
}
"""
# The ground beside the car, too close and too fast for lines: files of ticks, each with its own phase.
# In a tunnel they run along its walls.
GRIT_VS = _STREAKS + ARCH + """
void main() {
    float file = float(gl_InstanceID % 96), i = float(gl_InstanceID / 96);
    float phase = h11(file * 1.93), k = floor((uCarAt.z - 12.0) / 2.6 - phase) + i, rnd = h21(vec2(file, wi(k, PH / 2.6)));
    float rel = (k + phase) * 2.6 - uCarAt.z, t = (file + 0.5) / 48.0 - 1.0; vec2 snd;
    float u = 5.0 + 34.0 * t + 20.0 * t * t * t, s = uCarAt.z + rel, y = land(s, u, rel, snd), e = beside(u);
    if (rnd < 0.25) { none(); return; }
    if (e > 0.0 && tunnel(s) > 0.0) { vec2 q = arch(0, fract(file * 0.618034), 0.0); u = q.x; y = q.y; }
    float a = smoothstep(42.0, 14.0, rel) * (e > 0.0 ? 0.6 : 0.32) * (0.45 + 0.75 * rnd) * (1.0 - 0.7 * uHear.y);
    vec3 c = mix(cm((e > 0.0 ? 3.0 : 1.0) + 2.5 * rnd + 5.0 * beam(rel, u) + 5.0 * snd.r), LIT, snd.g * 0.6);
    streak(place(s, u, y + 0.02), place(s + uClock.w, u, y + 0.02), vec4(c, a * uClock.z), 0.022, 1.0, 1.7, 0.25);
}
"""
# Paint, rails, reflectors on posts, the tunnel's lights and the lamps of the masts.
MARKS_VS = _STREAKS + ARCH + """
const float[4] LINE = float[4](-3.55, 0.05, 12.0, 15.6);
const float[4] EDGE = float[4](-7.2, 3.7, 8.35, 19.25);
const float[4] RAIL = float[4](-10.9, 5.75, 6.25, 22.3);
void main() {
    int n = gl_InstanceID;
    float len = uClock.w, id = float(n), rel, u, y = 0.03, I, size = 0.1, a = 1.0, lift = 0.0, most = 3.8, tail = 1.0;
    vec3 tint = LIT;
    bool paint = n < 3555;
    if (n < 220) {                                  // dashes: 3 m of paint, 9 m gaps
        rel = (floor((uCarAt.z - 12.0) / 12.0) + float(n >> 2)) * 12.0 - uCarAt.z; u = LINE[n & 3]; I = 14.0; a = 0.8; len = 3.0;
    } else if (n < 3420) {                          // edge lines and guard rails, in longer pieces far out
        bool rail = n >= 1820; n -= rail ? 1820 : 220; int m = n >> 2;
        float g = m < 150 ? 1.0 : 3.0, k = m < 150 ? floor(uCarAt.z - 12.0) + float(m) : floor((uCarAt.z + 138.0) / 3.0) + float(m - 150);
        rel = k * g - uCarAt.z; u = rail ? RAIL[n & 3] : EDGE[n & 3]; y = rail ? 0.72 : y; I = rail ? 7.0 : 14.0; most = rail ? 2.4 : 3.2;
        a = rail ? 0.75 : 0.62; size = rail ? 0.05 : 0.09; len = g; tail = 2.0;
    } else if (n < 3555) {                          // reflectors on the posts, every 24 m
        n -= 3420; int l = n % 3; float k = floor((uCarAt.z - 12.0) / 24.0) + float(n / 3);
        rel = k * 24.0 - uCarAt.z; u = l == 0 ? -10.9 : (l == 1 ? 22.3 : 5.7); y = 0.95; I = 13.0;
        size = 0.13; lift = 0.55; most = 5.5; len *= 1.3;
    } else if (n < 3583) {                          // lamps
        n -= 3555; rel = uNext.w + float(n >> 1) * 65.0; u = (n & 1) == 0 ? 2.8 : 9.2; y = 11.9; I = 14.0; size = 0.34; most = 9.0; len *= 1.6;
        if (tunnel(uCarAt.z + rel) > -12.0) { none(); return; }
    } else {                                        // two strips of light along each bore
        n -= 3583; float k = float(n >> 2); rel = uNext.x + k * 6.0 + 1.0;
        vec2 q = arch((n >> 1) & 1, (n & 1) == 0 ? 0.36 : 0.64, -0.12);
        if (rel < -14.0 || rel > uNext.x + TUNNEL) { none(); return; }
        u = q.x; y = q.y; I = 13.0; size = 0.13; len += 3.0; a = 0.9;
    }
    float s = uCarAt.z + rel;
    vec2 snd = heard(u, rel);
    lift = max(lift, snd.g);
    if (rel > SIGHT) { none(); return; }
    // paint sends back what the car's lamps give it: bright ahead, dark beside us and far off
    float side = (u - (EGO)) / (max(rel, 0.0) + 10.0);
    float lit = smoothstep(-8.0, 18.0, rel) * exp(-max(rel - 18.0, 0.0) * 0.009) * exp(-side * side * 1.6);
    a *= 1.0 - 0.3 * uHear.y;                       // the ridges come before the lines along the road
    if (paint) a *= mix(0.26, 1.0, max(lit, 0.75 * max(snd.r * snd.r, snd.g)));
    I += 3.0 * beam(rel, u) + 3.0 * snd.r;
    vec3 c = mix(cm(I), tint, lift * 0.85) * (0.9 + 0.35 * lift);
    a *= haze(rel) * haze(rel);
    streak(place(s, u, y), place(s + len, u, y), vec4(c, a * uClock.z), size, 1.0, most, tail);
}
""".replace("(EGO)", f"({EGO_X})")
# The lights of the traffic: accent where they drive the car's way, pale where they come.
# Instances of both programs: 5 lanes of 27 vehicles, two lamps each.
_LAMP = """
// the lamp of this instance: its place along the road, its side and height, its colour. False: there is none
bool lamp(out float s, out vec2 at, out vec4 col, out bool ours) {
    int l = gl_InstanceID % 5; float rel, seed; bool truck;
    ours = uLaneB[l].y > 0.0;
    if (!vehicle(l, (gl_InstanceID / 5) % 27, rel, seed, truck) || rel > SIGHT) return false;
    at = vec2(uLane[l].x + float(gl_InstanceID / 135 * 2 - 1) * (truck ? 1.12 : ours ? 0.74 : 0.62), ours ? (truck ? 0.8 : 0.83) : (truck ? 0.95 : 0.62));
    s = uCarAt.z + rel + (truck ? (ours ? -6.7 : -6.0) : -2.36);
    col = vec4(ours ? uAcc.rgb * 1.08 : mix(uHead.rgb, vec3(1.0), 0.25), (ours ? 0.95 : 0.8) * exp(-max(rel, 0.0) * 0.0038) * near_(rel) * uClock.z);
    return true;
}
"""
# A trail lies where its lamp has been: towards the camera behind a car ahead, away from it behind
# one that comes. It is a ribbon in TRAIL pieces that follows the lane round a bend and over a rise. Its length is the same
# at all times, so nothing in it twitches.
TRAIL = 40
TRAILS_VS = _STREAKS + TRAFFIC + _LAMP + f"const float TRAIL = {TRAIL}.0;\n" + """
void main() {
    float s; vec2 at; vec4 col; bool ours;
    if (!lamp(s, at, col, ours)) { none(); return; }
    int n = gl_VertexID >> 1;                       // 0: the round end before the lamp, 1: the lamp
    float side = float(gl_VertexID & 1) * 2.0 - 1.0, t = max(float(n) - 1.0, 0.0) / TRAIL, len = ours ? -13.0 : 44.0;
    s += len * t;
    vec4 p = uMVP * vec4(place(s, at.x, at.y), 1.0), q = uMVP * vec4(place(s + sign(len) * 0.5, at.x, at.y), 1.0);
    // which way it runs on the screen, also for a place beside the camera
    vec2 half_ = uView.xy * 0.5, d = (q.xy * p.w - p.xy * q.w) * half_;
    vec2 dir = d / max(length(d), 1e-6);
    float r = clamp(0.055 * half_.y * uView.z / max(p.w, 0.6), 0.8 * uClock.y, 2.5 * uClock.y) + 0.5;
    p.xy += (vec2(-dir.y, dir.x) * side - (n == 0 ? dir : vec2(0.0))) * r / half_ * p.w;
    gl_Position = p;
    vCol = vec4(col.rgb, col.a * (1.0 - t) * (1.0 - 0.4 * t));
    vBar = vec4(n == 0 ? -1.0 : 0.0, side, 1.0, 1.0);
}
"""
# the soft halo round each lamp
LIGHTS_VS = _STREAKS + TRAFFIC + _LAMP + """
void main() {
    float s; vec2 at; vec4 col; bool ours;
    if (!lamp(s, at, col, ours)) { none(); return; }
    vec3 p = place(s, at.x, at.y);
    streak(p, p, vec4(col.rgb, 0.11 * col.a), ours ? 1.0 : 1.5, 5.0, 70.0, 1.0);
}
"""
# The waves lie on the road and the land, but pass over kerbs and barriers. In a tunnel they stay inside.
SOUND_VS = WORLD + """
#define S_HEAD uHear.x
#define S_MUSIC uHear.y
#define S_PX uClock.y
#define S_DIM uClock.z
#define S_RES uView.xy
#define S_CMAP(i) uCmap[i].rgb
#define S_ACC uAcc.rgb
#define S_PALE uHead.rgb
vec4 spot(vec2 at, float y, out float seen) {
    float u = at.x + (EGO), s = uCarAt.z + at.y; vec2 snd;
    seen = 1.0 - smoothstep(-4.0, 0.0, tunnel(s)) * smoothstep(-2.0, 0.0, max(-11.0 - u, u - 21.8));
    return uMVP * vec4(place(s, u, land(s, u, at.y, snd) * smoothstep(0.0, 6.0, max(-11.0 - u, u - 22.4)) + y), 1.0);
}
""".replace("(EGO)", f"({EGO_X})") + WAVES_VS
SOUND_FS = WAVES_FS.replace("HIDDEN", "false")          # the depth buffer hides them
# The car that is followed (citycar.py): dark paint that hides what is behind it, and its lines, whose
# widths are in px.
# The followed car (citycar.py) with this scene's uniforms. The masts stand 65 m apart.
CAR = BLOCK + """
#define CAR_MVP uCarMVP
#define CAR_EYE uEye.xyz
#define CAR_BG uBg.rgb
#define CAR_PAINT uBody.rgb
#define CAR_ACC uAcc.rgb
#define CAR_CMAP(i) uCmap[i].rgb
#define CAR_RES uView.xy
#define CAR_PX uClock.y
#define CAR_DIM uClock.z
#define CAR_PULSE uEye.w
#define CAR_LAMP (mod(uNext.w + 32.5, 65.0) - 32.5)
#define CAR_BAND vec3(0.4, 260.0, 1.4)
#define CAR_SCAN(p) 0.5
"""


def tunnel(z: float) -> float:
    """Return how far ahead of z (m, both from the start of the drive) the next tunnel starts.

    While z is in one, or just past it, that is below zero.
    """
    n = math.floor(z / STRETCH)
    for k in (n, n + 1):
        at = k * STRETCH + 900.0 + 1100.0 * ((k * 0.754877666) % 1.0)
        if at + TUNNEL > z - 40.0:
            break
    return at - z


def origin(drive: float) -> tuple[float, float, float]:
    """Return what the shaders count from for a car that has driven this far (m): its place, its PERIODs, the car from it."""
    n = math.floor(drive / PERIOD)
    return n * PERIOD, float(n % REPS), drive - n * PERIOD


def traffic(z0: float, t: float) -> list[float]:
    """Return the offset of each of LANES from the origin z0 at the time t.

    They are doubles that wrap after SLOTS vehicles. The shader numbers its slots from them, so no car jumps there.
    """
    return [(t * speed + seed * 97.0 - z0) % (gap * SLOTS) for _x, speed, gap, seed, _tr in LANES]


def by_rank(points: array) -> array:
    """Return a car's points (citycar.Shape.points) with the most important first, so that a part of them is a car too."""
    return array("f", (c for i in sorted(range(0, len(points), 8), key=lambda i: points[i + 7]) for c in points[i:i + 8]))


class View:
    """The camera behind the car, and the numbers of the BLOCK that depend on where the car is.

    Args:
        drive: How far the car has driven (m).
        z: The same from the origin().
        t: The time in seconds, for the camera's drift.
    """

    def __init__(self, drive: float, z: float, t: float, aspect: float):
        (x, bend), (y, climb) = wave(BENDS, z), wave(CLIMBS, z)
        self.at = (x, y, z)
        # The car's axes: to its left, up and ahead.
        n, m = math.hypot(1.0, bend), math.sqrt(1.0 + bend * bend + climb * climb)
        left, ahead = (1.0 / n, 0.0, -bend / n), (bend / m, climb / m, 1.0 / m)
        axes = (left, cross(ahead, left), ahead)
        # It looks into the bend, at the road 60 m on.
        far = self._from(z + 60.0)
        aim = tuple(dot(a, far) for a in axes)
        self.eye = (EGO_X + 0.6 + 1.7 * math.sin(t * 0.031), 5.7 + 0.7 * math.sin(t * 0.023 + 1.0), -19.0 + 1.2 * math.sin(t * 0.017))
        # On a narrow screen it turns less, or the car would leave the picture. Both are m aside for each metre ahead.
        ahead_m, back = 60.0 - self.eye[2], REAR - self.eye[2]
        turn, car = (EGO_X + 0.7 * aim[0] + 1.2 - self.eye[0]) / ahead_m, (EGO_X - self.eye[0]) / back
        room = max(0.02, math.tan(math.radians(FOV / 2)) * aspect - 1.7 / back)
        off = turn - car
        turn = car + off / (1.0 + (off / room) ** 4) ** 0.25
        look = (self.eye[0] + turn * ahead_m, -6.5 + 0.55 * aim[1], 60.0)
        *_axes, self.tan, self.car = camera(self.eye, look, aspect, FOV, FAR)
        # The scan lines run along the world's x, so in a bend the view meets them askew. These are how far the
        # view's two edges, and its middle, go aside for each metre ahead.
        heading, half = math.atan2(*(sum(axes[k][j] * _axes[2][k] for k in range(3)) for j in (0, 2))), math.atan(self.tan * aspect)
        self.edges = [math.tan(max(-1.2, min(1.2, heading + a))) for a in (-half, half)]
        self.aside = 0.5 * sum(self.edges)
        self.seen = tuple(sum(axes[k][j] * self.eye[k] for k in range(3)) for j in range(3))
        c = self.car
        self.mvp = [sum(c[i * 4 + k] * axes[k][j] for k in range(3)) if j < 3 else c[i * 4 + 3] for i in range(4) for j in range(4)]
        # The horizon, straight ahead and level.
        h = [sum(self.mvp[i * 4 + j] * v for j, v in ((0, bend), (2, 1.0))) for i in (1, 3)]
        self.horizon = 0.5 + 0.5 * h[0] / h[1]
        self.next = (tunnel(drive), *(first + step * math.ceil((z - 20.0 - first) / step) - z
                                      for first, step in ((40.0, 240.0), (500.0, 720.0), (10.0, 65.0))))
        self.first = math.ceil((z + NEAR) / GAP) * GAP - z

    def _from(self, z: float) -> tuple[float, float, float]:
        return (wave(BENDS, z)[0] - self.at[0], wave(CLIMBS, z)[0] - self.at[1], z - self.at[2])


class HighwayGL:
    """The programs of the scene on one screen. draw() needs a bound VAO and a depth buffer."""

    SOURCES = {"ground": (GROUND_VS, GROUND_FS), "tube": (TUBE_VS, GROUND_FS), "body": (BODY_VS, BODY_FS), "deck": (DECK_VS, BODY_FS), "sky": (SKY_VS, SKY_FS),
               "paint": (CAR + citycar.BODY_VS, CAR + citycar.BODY_FS), "lines": (CAR + citycar.LINE_VS, citycar.LINE_FS),
               "land": (LAND_VS, LAND_FS), "rings": (RINGS_VS, DOTS_FS), "cars": (CARS_VS, DOTS_FS), "lorries": (LORRIES_VS, DOTS_FS),
               "frames": (FRAMES_VS, DOTS_FS), "signs": (SIGNS_VS, DOTS_FS),
               "grit": (GRIT_VS, STREAK_FS), "marks": (MARKS_VS, STREAK_FS), "trails": (TRAILS_VS, STREAK_FS), "lights": (LIGHTS_VS, STREAK_FS), "sound": (SOUND_VS, SOUND_FS)}
    BIND = 3                                            # the block's binding point
    SIZE = 4 * (32 + 7 * 4 + 4 + 40 + 64 + 24)          # bytes

    def __init__(self, header: str, build):
        """`build` is scenes.build_programs."""
        self.ubo, self.p, self.meshes = 0, {}, {}
        self.p = dict(zip(self.SOURCES, build(header, *self.SOURCES.values()), strict=True))
        try:
            self._objects()
        except Exception:
            self.close()
            raise

    def _objects(self) -> None:
        """Set what stays the same in every program, and make the block and the cars' shapes."""
        for p in self.p.values():
            at = GL.glGetUniformBlockIndex(p.id, "Drive")
            if at != GL.GL_INVALID_INDEX:
                GL.glUniformBlockBinding(p.id, at, self.BIND)
            GL.glUseProgram(p.id)
            for unit, name in enumerate(("uAtlas", "uHist")):
                if p.u(name) >= 0:
                    GL.glUniform1i(p.u(name), unit)
        self.ubo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_UNIFORM_BUFFER, self.ubo)
        GL.glBufferData(GL.GL_UNIFORM_BUFFER, self.SIZE, None, GL.GL_STREAM_DRAW)
        GL.glBindBuffer(GL.GL_UNIFORM_BUFFER, 0)
        shape = citycar.Shape()
        for name, data, parts in (("paint", shape.body, (3, 3, 1)), ("lines", shape.lines, (3, 3, 3, 4)),
                                  ("cars", by_rank(shape.points), (3, 3, 2))):
            self.meshes[name] = self._mesh(data, parts)
        GL.glBindVertexArray(0)

    @staticmethod
    def _mesh(data: array, parts: tuple[int, ...]) -> tuple[int, int, int]:
        """Put floats on the GPU as attributes of these sizes. Return the VAO, its buffer and how many vertices."""
        vao, buf, stride, at = int(GL.glGenVertexArrays(1)), int(GL.glGenBuffers(1)), sum(parts), 0
        GL.glBindVertexArray(vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, buf)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, 4 * len(data), data.tobytes(), GL.GL_STATIC_DRAW)
        for i, n in enumerate(parts):
            GL.glEnableVertexAttribArray(i)
            GL.glVertexAttribPointer(i, n, GL.GL_FLOAT, False, stride * 4, ctypes.c_void_p(at * 4))
            at += n
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        return vao, buf, len(data) // stride

    def close(self) -> None:
        for p in self.p.values():
            p.close()
        if self.ubo:
            GL.glDeleteBuffers(1, [self.ubo])
            self.ubo = 0
        for vao, buf, _n in self.meshes.values():
            GL.glDeleteVertexArrays(1, [vao])
            GL.glDeleteBuffers(1, [buf])
        self.meshes = {}

    def _fill(self, app, v: View, z0: float, rep: float, w: float, h: float, px: float, dim: float) -> None:
        f, four = app.audio_frame, lambda c: (*c, 1.0)
        offs = traffic(z0, app.t)
        pulse = f["music"] * max((a * math.exp(-5.0 * age) for a, age in zip(f["amps"], f["ages"], strict=True)), default=0.0)
        data = array("f", (
            *v.mvp, *v.car, *v.at, rep, app.clock(), px, dim, app.speed * SHUTTER, w, h, 1.0 / v.tan, v.horizon,
            f["head"] + f["part"], f["music"], f["bass"], f["high"], *v.eye, pulse, *v.seen, v.aside, *v.next, v.first, 0.0, 0.0, 0.0,
            *(n for (x, _s, gap, seed, _t), off in zip(LANES, offs, strict=True) for n in (x, off, gap, seed)),
            *(n for _x, speed, _g, _s, trucks in LANES for n in (trucks, 1.0 if speed > 0 else 0.0, 0.0, 0.0)),
            *(n for c in app.cmap for n in four(c)),
            *(n for k in ("uBg", "uBg2", "uGrid", "uBody2", "uAcc", "uHead") for n in four(app.col[k])))).tobytes()
        GL.glBindBuffer(GL.GL_UNIFORM_BUFFER, self.ubo)
        GL.glBufferSubData(GL.GL_UNIFORM_BUFFER, 0, len(data), data)
        GL.glBindBuffer(GL.GL_UNIFORM_BUFFER, 0)
        GL.glBindBufferBase(GL.GL_UNIFORM_BUFFER, self.BIND, self.ubo)

    def draw(self, app, w: float, h: float, px: float, dim: float, vao: int, atlas: int) -> None:
        """Draw one frame into the bound framebuffer. The sound's history is on texture unit 1.

        `vao` is an empty one, for the programs that work out their vertices, and `atlas` the letters.
        """
        z0, rep, z = origin(app.ego_z)
        v = View(app.ego_z, z, app.t, w / h)
        self._fill(app, v, z0, rep, w, h, px, dim)
        GL.glBindTexture(GL.GL_TEXTURE_2D, atlas)
        near = v.next[0] < 800.0                        # a tunnel is in sight

        def draw(name: str, kind, count: int, times: int = 1) -> None:
            GL.glUseProgram(self.p[name].id)
            GL.glDrawArraysInstanced(kind, 0, count, times)

        def mesh(name: str, kind, share: float = 1.0, times: int = 1) -> None:
            own, _buf, count = self.meshes[name]
            GL.glBindVertexArray(own)
            draw(name, kind, int(count * share), times)
            GL.glBindVertexArray(vao)
        strip = GL.GL_TRIANGLE_STRIP
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LEQUAL)
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
        mesh("paint", GL.GL_TRIANGLES)
        draw("body", GL.GL_TRIANGLES, 16 * 8 * 6, 5 * 6)
        draw("deck", strip, 2 * 17, 3 + 4)
        if near:
            draw("tube", strip, 2 * 25, 2 * int(TUNNEL / 20.0))
        draw("ground", strip, 2 * (COLUMNS + 1), ROWS - 1)
        draw("sky", GL.GL_TRIANGLES, 3)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        draw("land", strip, 2 * (ACROSS + 1), ROWS)
        if near:
            draw("rings", GL.GL_POINTS, 340, 2 * (int(TUNNEL / RING) + 1 + 6))
        draw("frames", GL.GL_POINTS, 120 * (220 + 14 * 3))
        # The far ones have fewer dots.
        for first, times, dots, share in ((0, 5, 64, 1.0), (5, 6, 32, 0.38)):
            for name in ("lorries", "cars"):
                GL.glUseProgram(self.p[name].id)
                GL.glUniform1f(self.p[name].u("uFirst"), first)
            mesh("cars", GL.GL_POINTS, share, 5 * times)
            GL.glUseProgram(self.p["lorries"].id)
            GL.glUniform1i(self.p["lorries"].u("uDots"), dots)
            draw("lorries", GL.GL_POINTS, LORRY_LINES * dots, 5 * times)
        draw("signs", GL.GL_POINTS, 108 * 48, 4)
        draw("grit", strip, 4, 96 * 21)
        draw("marks", strip, 4, 3583 + (4 * int(TUNNEL / 6.0) if near else 0))
        draw("trails", strip, 2 * (TRAIL + 2), 2 * 135)
        draw("lights", strip, 4, 2 * 135)
        if app.audio_frame["music"] > 0.002:
            GL.glUseProgram(self.p["sound"].id)
            for sheet in (1, 0):
                GL.glUniform1i(self.p["sound"].u("uSheet"), sheet)
                draw("sound", strip, 2 * WAVE_STEPS + 2, WAVES)
        mesh("lines", GL.GL_TRIANGLES)
        GL.glDisable(GL.GL_BLEND)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDisable(GL.GL_DEPTH_TEST)
