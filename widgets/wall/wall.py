#!/usr/bin/env python3
"""digitalis-wall: live wallpaper, drawn on the GPU behind every window.

Scenes
  lidar  (default) A simulated 64-beam LiDAR on a car driving through a procedural
         city, shown like a robotics 3D panel: point cloud coloured by return
         intensity on a sequential OKLCH colormap, ground grid, range rings, ego car.
         Every point is ray-cast in the vertex shader each frame (115 200 rays),
         so traffic moves, glass drops returns and lane paint reads bright.
  highway The same LiDAR at 30-48 m/s, overtaking traffic on a six-lane motorway (trucks in
         the slow lane, oncoming beyond a grass median). Every 520 m the surroundings change:
         sound walls, woods, warehouses or a tunnel; gantries, overpasses and light masts.
  rain   One-colour code rain played by the music: bass at the left edge, treble at the right.
         Each band's streams fall faster, trail longer and grow denser as it gets louder, and
         its onsets brighten the falling glyphs in drifting patches that re-form on every kick.
  soundbar The calm code rain with a glyph equaliser rising from the bottom.
  powder A snowboarder carving down a mountain at the theme's 20 degree slant, tracked the way a
         robotics panel tracks an object (a box, the predicted path, a ballistic arc to the landing
         mark), under a sun cut by slanted bars. The far range is the equaliser; kicks throw snow
         off his tail, strong ones pop him into the air, the biggest into a backflip, and the
         slope's own kickers launch him with or without music (powder.py).

Plays the music: cava supplies 40 stereo bins (treble -> bass -> treble). In the lidar scenes every
return on the road rises with the spectrum at its compass position (bass ahead, each channel down
its side) as heard when a wave leaving the car at 12 m/s reached it, so the rings become ridgelines
and the music rolls outward. Only returns carry it: ground
hidden behind a truck or a wall has no points and stays still. Colour climbs the colormap
with height, kicks flash out with the wave, far rings average over the time between them
(they are metres apart) and the music drives the speed. In soundbar a calm glyph equaliser
rises (smoothed, with peak caps that hold and fall) and each trail glows with its column's band.
Also reacts to CPU load (drive speed), mode switches (colours crossfade), battery (lower
fps) and fullscreen windows (near idle). Runs at 60 fps while music plays on AC, in open view;
under windows it keeps to 30. A fullscreen terminal is glass (WallApp.SEE_THROUGH): the wallpaper
shows through it, so it plays on at the rate it has under any window. The start-up sequence's
fullscreen glass (WallApp.SHOWS_WALL, the one place that names it) hides nothing: behind it the
wallpaper plays at 30, on battery too. Each screen keeps its own rate and dim: a game fullscreen on
one idles only that one, a scratchpad dims only the screen it is open on. Nothing runs (no frames,
no cava) while the session is locked, while every screen is off, or in performance mode, which
holds a dimmed still from the moment the wall starts.

Signals: SIGUSR1 pause · SIGUSR2 reload palette + scene (and the pause, from state.json) · SIGTERM quit

  wall.py --window                     test in a normal window
  wall.py --snapshot out.png --size 1920x1200 --time 42 --mode purple --scene lidar
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("PYOPENGL_PLATFORM", "egl")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)
from common import hw  # noqa: E402

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gsk, Gtk  # noqa: E402

try:                                    # GLib 2.80 moved its Unix helpers to GLibUnix; the old names warn
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix  # noqa: E402
    unix_signal_add, unix_fd_add_full = GLibUnix.signal_add, GLibUnix.fd_add_full
except (ValueError, ImportError):
    unix_signal_add, unix_fd_add_full = GLib.unix_signal_add, GLib.unix_fd_add_full

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

import OpenGL  # noqa: E402

# PyOpenGL asks the driver for its error after every call (one more round trip each, hundreds a
# frame) and raises on any: setup checks for errors itself (gl_check), and a frame isn't redrawn
# with an exception in it. Read when OpenGL.GL is first imported, so it is set here, before.
OpenGL.ERROR_CHECKING = False

from OpenGL import GL  # noqa: E402
from OpenGL.arrays import arraydatatype  # noqa: E402

import powder  # noqa: E402  (this folder: the POWDER scene)

# what GL hands back (the viewport, read pixels) as ctypes arrays and bytes: PyOpenGL's default is
# numpy, imported on the first such call for nothing else: 23 threads (OpenBLAS), 10 MB, 77 ms
arraydatatype.GLOBAL_REGISTRY.registerReturn("ctypesarrays")

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
PALETTE = CONF / "digitalis" / "current" / "palette.json"
STATE = CONF / "digitalis" / "state.json"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / "digitalis"
RUN = _env.runtime_dir()            # never a guessable name in /tmp: cava's config is written here
REPO_PALETTE = Path(__file__).resolve().parents[2] / "palette" / "digitalis.toml"

RINGS, AZIMUTHS = 64, 1800
RANGE = 80.0
EGO_X = -1.75          # right-hand traffic: facing +z, -x is the driver's right
FOV = 40.0
GLYPHS = [chr(c) for c in range(0xFF66, 0xFF9E)] + list("0123456789:.=*+-<>|")
ATLAS_COLS, CELL_PX = 10, 64

# The LiDAR scenes' world is drawn around an origin that moves on in steps of the scene's PERIOD, a
# whole number of every spacing in it (town: 84 m blocks, 12 m lots, 6.5 m parking bays, 28 m
# lights and trees, 10 m grid; highway: 520 m sections, 240 m gantries, 720 m bridges, 65 m masts,
# 12 m dashes), so a step changes nothing on screen and the GPU's float32 only ever sees small
# numbers. (Drawn from the true distance, the car's shading went flat within half an hour and the
# cloud shimmered by evening.) What is picked at random per lot, bay, tree or section adds the
# origin's own count back, wrapped after REPS periods (88 km of town, 150 km of highway); traffic
# comes as each lane's offset, worked out here in doubles and wrapped after SLOTS vehicles.
PERIOD = {"lidar": 5460.0, "highway": 9360.0}
REPS = 16
SLOTS = 256
ONCOMING = (11.0, 38.0)                 # town: the other lane's speed toward us (m/s), its slot (m)
# highway traffic, a lane each: x (m), speed (m/s, oncoming below zero), slot (m), seed, share of trucks.
# Ours is clear ahead, both neighbours are slower than us (we overtake them).
LANES = ((1.85, 25.0, 34.0, 11.0, 0.05), (-5.35, 20.0, 30.0, 23.0, 0.5), (10.2, -29.0, 32.0, 31.0, 0.12),
         (13.8, -34.0, 38.0, 41.0, 0.04), (17.4, -24.0, 34.0, 53.0, 0.4))

# The shaders' clocks (their time, the glyph rain's fall, the rain's noise seed) are float32 there and
# lose precision as they grow, so they start again from zero where nobody sees it: the screen locked
# or off, a scene switch (a cut). Never hidden for this long, they start again behind a short fade.
CLOCK_LIMITS = {"time": 16384.0, "flow": 131072.0, "seed": 4096.0}
FADE = 0.25                             # s each way: that clock restart fades out and back in

# ════════════════════════════════════════════════════════════════════ shaders
FULLSCREEN_VS = """
out vec2 vUV;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

# The scenes' dark base fades between two greys a few 8-bit levels apart (n1 to n2) and the
# vignette darkens it further: written straight to 8 bits it fell into bands ~100 px tall. One step
# of triangular noise per pixel (two hashes of the pixel, so no pattern: interleaved-gradient
# noise left a diagonal hatch), fixed in place so it never shimmers, breaks the steps up; it is
# below what an eye sees as grain, and costs a few ALU ops.
DITHER = """
float dhash(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
vec3 dither8(vec3 c) {
    vec2 p = gl_FragCoord.xy;
    return c + (dhash(p) + dhash(p + vec2(71.17, 113.31)) - 1.0) / 255.0;
}
"""

HASH = """
float h11(float p) { p = fract(p * 0.1031); p *= p + 33.33; p *= p + p; return fract(p); }
float h21(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
"""

# ---------------------------------------------------------------- lidar: ground, grid, ego car
# audio uniforms shared by the scenes: 16 enveloped bands (low -> high), the last 4 kicks
AUDIO = """
uniform float uBands[40];            // the console's 40 bins, now: left channel treble->bass, then right bass->treble
uniform float uBass, uHigh, uMusic;  // uMusic eases 0 -> 1 while something plays
uniform vec4 uKickAge, uKickAmp;     // seconds since each recent kick; its strength (0 = none)
uniform sampler2D uHist;             // the bins over the last 4.3 s, 60 rows/s: R spectrum, G kick flash
uniform float uHistHead;             // newest row
const float BINS = 40.0, HIST = 256.0;
const float WAVE = 12.0, R0 = 3.5;   // sound leaves the car at 12 m/s: 3.5 m is now, 39.5 m is 3 s ago
float band(float x) {
    x = clamp(x, 0.0, 39.0);
    int i = int(min(floor(x), 38.0));
    return mix(uBands[i], uBands[i + 1], x - float(i));
}
// the spectrum at compass position bf (0..40, continuous: neighbouring bins blend, and the two
// trebles meet behind the car) as heard at distance d from the car. R = level, G = kick flash.
vec2 heardAt(float bf, float d) {
    float rows = max(d - R0, 0.0) / WAVE * 60.0;
    // far out the beam rings are metres apart (about d*d/220 m): average the history over the
    // time the wave takes to cross that gap, so distant rings show the trend instead of aliasing
    float win = min(d * d / 220.0 / WAVE * 60.0, 90.0);
    float b = bf - 0.5, fb = floor(b), u = b - fb;
    float x = (fb + u * u * (3.0 - 2.0 * u) + 0.5) / BINS;             // smooth between bin centres
    vec2 acc = vec2(0.0);
    for (int i = 0; i < 5; i++) {
        float r = max(rows + win * (float(i) * 0.25 - 0.5), 0.0);
        acc += textureLod(uHist, vec2(x, (uHistHead - r + 0.5) / HIST), 0.0).rg;
    }
    return acc * 0.2;
}
// compass position of a point seen from the car: the console's layout wrapped around it, left
// channel down the car's left (+x) side from treble behind to bass ahead, right channel back
float binAt(vec2 rel) { return (0.5 - atan(rel.x, rel.y) / 6.2831853) * BINS; }
// how much of the level shows at distance d: full from 9 m, fading out past 40 m
float reach(float d) { return smoothstep(58.0, 38.0, d); }
// a ring that leaves the origin on every kick: d = distance from the origin, v = ring speed
float kickRing(float d, float v, float width, float fade) {
    float w = 0.0;
    for (int k = 0; k < 4; k++) {
        float age = uKickAge[k];
        float x = (d - age * v) / width;
        w += uKickAmp[k] * exp(-x * x - age * fade);
    }
    return min(w, 1.2);
}
"""

GROUND_FS = HASH + DITHER + """
in vec2 vUV;
out vec4 outColor;
uniform vec3 uCam, uR, uU, uF;
uniform float uTan, uAspect, uDim, uRange;
uniform vec3 uEgo;
uniform vec3 uCamEgo;  // the camera seen from the car (worked out in doubles): the car is traced in its own
                       // small coordinates, so its shading needs no more precision than the car itself
uniform mat4 uMVP;     // same projection as the points: the car writes real depth, points are depth-tested
uniform vec3 uBg, uBg2, uGrid, uGrid2, uBody, uBody2, uAcc;

float sdRoundBox(vec3 p, vec3 b, float r) {
    vec3 q = abs(p) - b + r;
    return length(max(q, 0.0)) + min(max(q.x, max(q.y, q.z)), 0.0) - r;
}
// ego vehicle: body + cabin (smooth union) + the sensor puck on the roof; p from the car
vec2 egoSdf(vec3 p) {
    float body  = sdRoundBox(p - vec3(0.0, 0.66, 0.0),  vec3(0.95, 0.36, 2.35), 0.24);
    float cabin = sdRoundBox(p - vec3(0.0, 1.22, -0.30), vec3(0.80, 0.30, 1.20), 0.26);
    float k = 0.22;
    float h = clamp(0.5 + 0.5 * (cabin - body) / k, 0.0, 1.0);
    float car = mix(cabin, body, h) - k * h * (1.0 - h);
    float puck = max(length(p.xz - vec2(0.0, 0.1)) - 0.17, abs(p.y - 1.62) - 0.10);
    return puck < car ? vec2(puck, 1.0) : vec2(car, 0.0);
}
vec3 egoNormal(vec3 p) {
    vec2 e = vec2(0.002, -0.002);
    return normalize(e.xyy * egoSdf(p + e.xyy).x + e.yyx * egoSdf(p + e.yyx).x +
                     e.yxy * egoSdf(p + e.yxy).x + e.xxx * egoSdf(p + e.xxx).x);
}
float gridLine(vec2 g, float spacing) {
    vec2 c = g / spacing;
    vec2 w = max(fwidth(c), vec2(1e-4));
    vec2 a = abs(fract(c - 0.5) - 0.5) / w;
    float line = 1.0 - clamp(min(a.x, a.y), 0.0, 1.0);
    return line * (1.0 - smoothstep(0.12, 0.45, max(w.x, w.y)));   // fade before it moirés
}

void main() {
    vec2 ndc = vUV * 2.0 - 1.0;
    vec3 rd = normalize(uF + ndc.x * uTan * uAspect * uR + ndc.y * uTan * uU);
    vec3 col = mix(uBg, uBg2, smoothstep(-0.35, 0.05, rd.y) * 0.6);
    gl_FragDepth = 1.0;    // only the car occludes returns; the ground never does
    float tg = 1e9;
    if (rd.y < -0.0005) {
        tg = -uCam.y / rd.y;
        vec3 p = uCam + rd * tg;
        float fade = exp(-tg * 0.016);
        col = mix(col, uGrid,  gridLine(p.xz, 2.0) * 0.45 * fade);
        col = mix(col, uGrid2, gridLine(p.xz, 10.0) * 0.75 * fade);
        float r = length(p.xz - uEgo.xz);
        float rw = max(fwidth(r), 1e-4);
        float ring = 1.0 - clamp(abs(fract(r / 10.0 - 0.5) - 0.5) * 10.0 / rw, 0.0, 1.0);
        col = mix(col, uGrid2, ring * step(r, uRange) * 0.35 * fade);
        // soft contact shadow under the car
        vec2 q = abs(p.xz - uEgo.xz) - vec2(0.85, 2.25);
        float sd = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
        col *= 1.0 - 0.5 * smoothstep(0.7, -0.25, sd);
    }
    // ego car: slab-test the bounds, then sphere-trace (from the car: the same t along the same ray)
    vec3 bmin = vec3(-1.15, 0.0, -2.7), bmax = vec3(1.15, 1.85, 2.7);
    vec3 inv = 1.0 / rd;
    vec3 t0 = (bmin - uCamEgo) * inv, t1 = (bmax - uCamEgo) * inv;
    float tn = max(max(min(t0.x, t1.x), min(t0.y, t1.y)), min(t0.z, t1.z));
    float tf = min(min(max(t0.x, t1.x), max(t0.y, t1.y)), max(t0.z, t1.z));
    if (tn < tf && tf > 0.0 && tn < tg) {
        float t = max(tn, 0.0);
        for (int i = 0; i < 56; i++) {
            vec2 d = egoSdf(uCamEgo + rd * t);
            if (d.x < 0.002) {
                vec3 p = uCamEgo + rd * t;
                vec3 n = egoNormal(p);
                float diff = max(dot(n, normalize(vec3(-0.45, 0.85, -0.35))), 0.0);
                float fres = pow(1.0 - max(dot(n, -rd), 0.0), 3.0);
                vec3 c = mix(uBody, uBody2, diff * 0.8 + 0.1) + uAcc * fres * 0.18;
                if (d.y > 0.5) c = mix(uAcc * 0.55, uAcc, diff);
                col = c;
                vec4 clip = uMVP * vec4(uEgo + p, 1.0);
                gl_FragDepth = clamp(clip.z / clip.w * 0.5 + 0.5, 0.0, 1.0);
                break;
            }
            t += d.x;
            if (t > tf) break;
        }
    }
    col *= 1.0 - 0.28 * dot(ndc * 0.75, ndc * 0.75);
    outColor = vec4(dither8(col * uDim), 1.0);
}
"""

# ---------------------------------------------------------------- lidar: one vertex = one laser return
# Positions are counted from the moving origin (see PERIOD); the constants come from the table there.
WORLD = (f"const float PC = {PERIOD['lidar']:.1f}, PH = {PERIOD['highway']:.1f}, REPS = {REPS:.1f}, "
         f"SLOTS = {SLOTS:.1f};\nconst float ONCOMING_GAP = {ONCOMING[1]:.1f};\n")
POINTS_VS = HASH + AUDIO + WORLD + """
uniform mat4 uMVP;
uniform vec3 uSensor;
uniform float uTime, uSweep, uPx, uRange, uLeadZ, uDim;
uniform float uRep;        // how many PERIODs the origin has moved on, wrapped at REPS
uniform float uOff[6];     // traffic: town's oncoming lane, then the highway's LANES (m, from the CPU)
uniform int uScene;        // 0 city, 1 highway
uniform vec3 uCmap[16];
out vec4 vCol;

const float LOT = 12.0;      // building lot length (m)
const float BLOCK = 84.0;    // 7 lots; the last one is a cross street
const float RINGS = 64.0;
const float AZ = 1800.0;

float T;   // nearest hit
float I;   // its return intensity; < 0 means no return (glass, foliage gaps)

// the number of a lot, a bay, a tree or a section in the world, from its number counted from the
// origin (perP of them to a PERIOD): what is picked at random for it stays with it when the origin moves
float wi(float k, float perP) { return mod(k + uRep * perP, perP * REPS); }
// a fine cell along the road (grain, panels): these repeat every PERIOD, too small to be noticed
float cz(float z, float perm, float P) { return mod(floor(z * perm), P * perm); }

float box(vec3 ro, vec3 rd, vec3 bmin, vec3 bmax) {
    vec3 inv = 1.0 / rd;
    vec3 t0 = (bmin - ro) * inv, t1 = (bmax - ro) * inv;
    float tn = max(max(min(t0.x, t1.x), min(t0.y, t1.y)), min(t0.z, t1.z));
    float tf = min(min(max(t0.x, t1.x), max(t0.y, t1.y)), max(t0.z, t1.z));
    return (tn > tf || tn < 0.0) ? 1e9 : tn;
}
float cyl(vec3 ro, vec3 rd, vec2 c, float r, float y0, float y1) {
    vec2 o = ro.xz - c, d = rd.xz;
    float a = dot(d, d), b = dot(o, d), cc = dot(o, o) - r * r;
    float disc = b * b - a * cc;
    if (disc < 0.0) return 1e9;
    float t = (-b - sqrt(disc)) / a;
    float y = ro.y + rd.y * t;
    return (t < 0.0 || y < y0 || y > y1) ? 1e9 : t;
}
float sph(vec3 ro, vec3 rd, vec3 c, float r) {
    vec3 o = ro - c;
    float b = dot(o, rd), disc = b * b - dot(o, o) + r * r;
    if (disc < 0.0) return 1e9;
    float t = -b - sqrt(disc);
    return t < 0.0 ? 1e9 : t;
}
void car(vec3 ro, vec3 rd, vec2 c, float seed) {
    float t = box(ro, rd, vec3(c.x - 0.9, 0.24, c.y - 2.25), vec3(c.x + 0.9, 0.98, c.y + 2.25));
    if (t < T) { T = t; I = 0.36 + 0.10 * h11(seed); }
    t = box(ro, rd, vec3(c.x - 0.78, 0.98, c.y - 1.15), vec3(c.x + 0.78, 1.46, c.y + 0.95));
    // glass, in stripes along the car (counted from its middle: they travel with it)
    if (t < T) { T = t; I = h11(seed + floor((ro.z + rd.z * t - c.y) * 9.0)) < 0.55 ? -1.0 : 0.32; }
}
bool crossing(float z) { return mod(z, BLOCK) >= 72.0; }


float groundI(vec3 p) {
    float ax = abs(p.x), zb = mod(p.z, BLOCK);
    float i = 0.08 + 0.06 * h21(vec2(floor(p.x * 5.0), cz(p.z, 5.0, PC)));   // asphalt grain
    if (zb >= 72.0) return i;                                             // intersection
    if (ax > 7.0) return 0.17 + 0.05 * h21(vec2(floor(p.x * 1.25), cz(p.z, 1.25, PC))) - (fract(p.z / 1.5) < 0.05 ? 0.06 : 0.0);
    bool walk = (zb > 67.5 && zb < 71.5) || (zb > 0.5 && zb < 4.5);
    if (walk && ax < 6.8 && fract(p.x / 1.2) < 0.5) return 0.93;          // zebra crossings
    if (zb > 66.2 && zb < 66.8 && p.x < 0.0 && ax < 3.5) return 0.9;      // stop lines
    if (zb > 5.2 && zb < 5.8 && p.x > 0.0 && ax < 3.5) return 0.9;
    if (zb > 6.0 && zb < 66.0) {
        if (ax > 0.08 && ax < 0.2) return 0.9;                            // double centre line
        if (ax > 3.42 && ax < 3.56 && fract(p.z / 6.5) < 0.82) return 0.82; // parking lane
    }
    return i;
}

// ---------------------------------------------------------------- city
void city(vec3 ro, vec3 rd, float id) {
    // ground (road at y=0, sidewalks a curb higher)
    if (rd.y < -1e-4) {
        float t = -ro.y / rd.y;
        vec3 p = ro + rd * t;
        if (abs(p.x) > 7.0 && !crossing(p.z)) { t = (0.15 - ro.y) / rd.y; p = ro + rd * t; }
        T = t; I = groundI(p);
    }
    // the car ahead, and oncoming traffic in the other lane
    car(ro, rd, vec2(-1.75, uLeadZ), 7.0);
    if (rd.x > 1e-3) {
        float tA = (0.85 - ro.x) / rd.x, tB = (2.65 - ro.x) / rd.x;
        if (tA < T) {
            float off = uOff[0];
            float zA = ro.z + rd.z * tA, zB = ro.z + rd.z * min(tB, T);
            float jA = floor((min(zA, zB) + off) / ONCOMING_GAP) - 1.0, jB = floor((max(zA, zB) + off) / ONCOMING_GAP) + 1.0;
            for (int i = 0; i < 6; i++) {
                float j = jA + float(i);
                if (j > jB) break;
                float jw = mod(j, SLOTS);
                if (h11(jw * 3.3) < 0.35) continue;
                car(ro, rd, vec2(1.75, j * ONCOMING_GAP + 12.0 * h11(jw * 7.1) - off), jw + 100.0);
            }
        }
    }
    if (abs(rd.x) > 1e-3) {
        float sx = sign(rd.x);
        // parked cars along the curb
        float tA = (sx * 4.9 - ro.x) / rd.x, tB = (sx * 6.7 - ro.x) / rd.x;
        if (tA < T) {
            float zA = ro.z + rd.z * tA, zB = ro.z + rd.z * min(tB, T);
            float jA = floor(min(zA, zB) / 6.5) - 1.0, jB = floor(max(zA, zB) / 6.5) + 1.0;
            for (int i = 0; i < 8; i++) {
                float j = jA + float(i);
                if (j > jB) break;
                float zc = j * 6.5 + 3.25, jw = wi(j, PC / 6.5);
                if (mod(zc, BLOCK) > 62.0 || mod(zc, BLOCK) < 8.0 || h21(vec2(jw, sx * 5.0 + 3.0)) < 0.45) continue;
                car(ro, rd, vec2(sx * 5.8, zc), jw * sx);
            }
        }
        // street lights
        float t = (sx * 7.6 - ro.x) / rd.x;
        if (t > 0.0 && t - 2.0 < T) {
            float j0 = floor((ro.z + rd.z * t - 5.0) / 28.0 + 0.5);
            for (int i = -1; i <= 1; i++) {
                float zc = (j0 + float(i)) * 28.0 + 5.0;
                if (crossing(zc) || crossing(zc + 4.0)) continue;
                float tc = cyl(ro, rd, vec2(sx * 7.6, zc), 0.14, 0.0, 7.5);
                if (tc < T) { T = tc; I = 0.46; }
                float x0 = sx > 0.0 ? 5.6 : -7.6;
                tc = box(ro, rd, vec3(x0, 7.3, zc - 0.16), vec3(x0 + 2.0, 7.5, zc + 0.16));
                if (tc < T) { T = tc; I = 0.5; }
            }
        }
        // trees: trunk + sparse crown
        t = (sx * 8.1 - ro.x) / rd.x;
        if (t > 0.0 && t - 3.0 < T) {
            float j0 = floor((ro.z + rd.z * t - 19.0) / 28.0 + 0.5);
            for (int i = -1; i <= 1; i++) {
                float jj = j0 + float(i), zc = jj * 28.0 + 19.0;
                if (crossing(zc) || crossing(zc + 3.0) || crossing(zc - 3.0)) continue;
                float tc = cyl(ro, rd, vec2(sx * 8.1, zc), 0.22, 0.0, 3.4);
                if (tc < T) { T = tc; I = 0.3; }
                float r = 1.6 + 0.6 * h11(wi(jj, PC / 28.0) * sx + 2.0);
                tc = sph(ro, rd, vec3(sx * 8.1, 3.2 + r * 0.8, zc), r);
                if (tc < T) { T = tc; I = h11(id * 1.7) < 0.4 ? -1.0 : 0.26 + 0.1 * h11(id); }
            }
        }
        // buildings: walk the lots this ray crosses, nearest first
        tA = (sx * 10.5 - ro.x) / rd.x;
        if (tA < min(T, uRange)) {
            float tE = min(uRange, (sx * 45.0 - ro.x) / rd.x);
            float zA = ro.z + rd.z * tA, zB = ro.z + rd.z * tE;
            float kA = floor(zA / LOT), kB = floor(zB / LOT);
            float st = kB >= kA ? 1.0 : -1.0;
            for (int i = 0; i < 10; i++) {
                float k = kA + st * float(i);
                if ((k - kB) * st > 0.0) break;
                if (mod(k, 7.0) > 5.5) continue;                                 // cross street
                vec2 key = vec2(wi(k, PC / LOT), sx);
                if (h21(key * 7.1) < 0.1) continue;                              // empty lot
                float x0 = 10.5 + 4.0 * h21(key * 1.3 + 9.0);
                float depth = 10.0 + 20.0 * h21(key * 0.7 + 21.0);
                float hb = h21(key + 40.0);
                float hgt = 7.0 + 48.0 * hb * hb;
                vec3 bmin = vec3(sx > 0.0 ? x0 : -(x0 + depth), 0.0, k * LOT + 0.7);
                vec3 bmax = vec3(sx > 0.0 ? x0 + depth : -x0, hgt, k * LOT + LOT - 0.7);
                float tb = box(ro, rd, bmin, bmax);
                if (tb < T) {
                    T = tb;
                    vec3 p = ro + rd * tb;
                    bool sideFace = abs(abs(p.x) - x0) < 0.02;
                    // window columns from the lot's own edge along the street
                    float fl = fract(p.y / 3.4), cl = fract((sideFace ? p.z - k * LOT : p.x) / 2.2);
                    bool glass = p.y > 3.2 && p.y < hgt - 0.8 && fl > 0.28 && fl < 0.82 && cl > 0.14 && cl < 0.86;
                    I = (glass && h11(id * 0.91) < 0.85) ? -1.0 : 0.34 + 0.14 * h21(vec2(key.x, floor(p.y / 3.4)));
                    break;
                }
            }
        }
    }

}

// ---------------------------------------------------------------- highway
// Three 3.6 m lanes each way. Right-hand traffic facing +z (-x is the right): ours at x = 1.85,
// -1.75 (the ego lane), -5.35; a 3.2 m grass median with a guardrail; oncoming at 10.2, 13.8,
// 17.4. Every 520 m the surroundings change: sound walls, woods, warehouses, or a twin-bore
// tunnel entered through a cutting. The beams top out at +4 degrees, so what reads is low and
// close: walls, trees, traffic; overhead structure shows only far out.
// Gantries every 240 m, overpasses every 720 m, light masts in the median every 65 m. Traffic
// in our direction is slower than us, so we pass it; oncoming traffic closes at ~60 m/s.
const float SEG = 520.0;
// 0 walls, 1 woods, 2 industry, 3 tunnel; k counted from the origin
float segType(float k) { return floor(h11(wi(k, PH / SEG) * 7.31 + 3.0) * 4.0); }
bool inTunnel(float z) {
    float k = floor(z / SEG), o = z - k * SEG;
    return segType(k) > 2.5 && o > 40.0 && o < SEG - 40.0;
}
float hwGroundI(vec3 p) {
    float x = p.x;
    if (x < -10.4 || x > 21.9 || (x > 4.4 && x < 7.6))                                // verges, median grass
        return 0.16 + 0.06 * h21(vec2(floor(x * 1.25), cz(p.z, 1.25, PH)));
    if (abs(x + 7.2) < 0.1 || abs(x - 3.7) < 0.09 || abs(x - 8.35) < 0.09 || abs(x - 19.25) < 0.1) return 0.9;
    if (fract(p.z / 12.0) < 0.25 &&                                                    // 3 m dashes, 9 m gaps
        (abs(x + 3.55) < 0.08 || abs(x - 0.05) < 0.08 || abs(x - 12.0) < 0.08 || abs(x - 15.6) < 0.08)) return 0.88;
    if (((x < -7.4 && x > -8.3) || (x > 19.4 && x < 20.3)) && fract(p.z / 0.5) < 0.35) return 0.24;   // rumble strips
    return 0.08 + 0.06 * h21(vec2(floor(x * 5.0), cz(p.z, 5.0, PH)));                  // asphalt grain
}
void truck(vec3 ro, vec3 rd, vec2 c, float seed) {
    float t = box(ro, rd, vec3(c.x - 1.28, 1.05, c.y - 6.6), vec3(c.x + 1.28, 4.0, c.y + 4.1));   // trailer
    if (t < T) { T = t; I = 0.42 + 0.12 * h11(seed); }
    t = box(ro, rd, vec3(c.x - 1.22, 0.55, c.y + 4.4), vec3(c.x + 1.22, 3.05, c.y + 6.6));        // cab
    if (t < T) { T = t; vec3 q = ro + rd * t; I = q.y > 1.9 && q.z > c.y + 6.4 ? -1.0 : 0.38; }
    t = box(ro, rd, vec3(c.x - 1.2, 0.0, c.y - 6.2), vec3(c.x + 1.2, 1.05, c.y + 6.2));           // wheels, chassis
    if (t < T) { T = t; I = 0.12; }
}
// one lane of traffic: a vehicle in most `gap`-metre slots, all moved on by `off` metres (LANES)
void lane(vec3 ro, vec3 rd, float xc, float off, float gap, float seed, float trucks) {
    float t0 = 0.0, t1 = min(T, uRange);
    if (abs(rd.x) > 1e-4) {
        float ta = (xc - 1.3 - ro.x) / rd.x, tb = (xc + 1.3 - ro.x) / rd.x;
        t0 = max(t0, min(ta, tb));
        t1 = min(t1, max(ta, tb));
    } else if (abs(ro.x - xc) > 1.3) return;
    if (t0 >= t1) return;
    float zA = ro.z + rd.z * t0 - off, zB = ro.z + rd.z * t1 - off;
    float st = zB >= zA ? 1.0 : -1.0;
    float kA = floor(zA / gap) - st, kB = floor(zB / gap) + st;            // one slot of slack for long trucks
    for (int i = 0; i < 8; i++) {
        float k = kA + st * float(i);
        if ((k - kB) * st > 0.0) break;
        float kw = mod(k, SLOTS);
        if (h11(kw * 1.73 + seed) < 0.25) continue;                       // an empty slot
        vec2 c = vec2(xc, (k + 0.3 + 0.4 * h11(kw * 3.1 + seed)) * gap + off);
        if (h11(kw * 5.7 + seed) < trucks) truck(ro, rd, c, kw + seed); else car(ro, rd, c, kw + seed);
    }
}
// a row of trees around x = xr between zmin and zmax (a section), one every ~7 m from its start;
// foliage lets some beams through. Walks every tree slot the ray crosses, so grazing beams find the
// trees they pass.
void trees(vec3 ro, vec3 rd, float xr, float zmin, float zmax, float seed, float id) {
    if (abs(rd.x) < 1e-4) return;
    float ta = (xr - 3.6 - ro.x) / rd.x, tb = (xr + 3.6 - ro.x) / rd.x;
    float t0 = max(min(ta, tb), 0.0), t1 = min(max(ta, tb), min(T, uRange));
    if (t0 >= t1) return;
    float zA = ro.z + rd.z * t0 - zmin, zB = ro.z + rd.z * t1 - zmin;
    float st = zB >= zA ? 1.0 : -1.0;
    float kA = floor(zA / 7.0) - st, kB = floor(zB / 7.0) + st;
    for (int i = 0; i < 14; i++) {
        float j = kA + st * float(i);
        if ((j - kB) * st > 0.0) break;
        float zc = zmin + j * 7.0 + 2.0 * h11(j * 1.3 + seed);
        if (zc < zmin || zc > zmax || h11(j * 2.9 + seed) < 0.15) continue;
        float xc = xr + 1.8 * (h11(j * 4.1 + seed) - 0.5), r = 1.7 + 0.9 * h11(j * 5.3 + seed);
        float tc = cyl(ro, rd, vec2(xc, zc), 0.25, 0.0, 2.2);
        if (tc < T) { T = tc; I = 0.3; }
        tc = sph(ro, rd, vec3(xc, 1.4 + r, zc), r);
        if (tc < T) { T = tc; I = h11(id * 1.7) < 0.35 ? -1.0 : 0.24 + 0.1 * h11(id); }
    }
}
// warehouses set back on the right, a plot every 70 m from the section's start: ribbed cladding,
// loading doors
void sheds(vec3 ro, vec3 rd, float zmin, float zmax, float seed) {
    if (rd.x > -1e-3) return;
    float tA = (-14.0 - ro.x) / rd.x;
    if (tA > min(T, uRange)) return;
    float tE = min(uRange, (-70.0 - ro.x) / rd.x);
    float zA = ro.z + rd.z * tA - zmin, zB = ro.z + rd.z * tE - zmin;
    float kA = floor(zA / 70.0), kB = floor(zB / 70.0), st = kB >= kA ? 1.0 : -1.0;
    for (int i = 0; i < 4; i++) {
        float k = kA + st * float(i);
        if ((k - kB) * st > 0.0) break;
        if (h11(k * 2.7 + seed) < 0.2) continue;
        float z0 = zmin + k * 70.0 + 4.0 + 8.0 * h11(k * 3.3 + seed), z1 = z0 + 30.0 + 28.0 * h11(k * 4.4 + seed);
        if (z1 < zmin || z0 > zmax) continue;
        float x1 = -14.0 - 3.0 * h11(k * 5.5 + seed), x0 = x1 - 18.0 - 22.0 * h11(k * 6.6 + seed);
        float hgt = 6.0 + 6.0 * h11(k * 7.7 + seed);
        float t = box(ro, rd, vec3(x0, 0.0, max(z0, zmin)), vec3(x1, hgt, min(z1, zmax)));
        if (t < T) {
            T = t;
            vec3 q = ro + rd * t;
            bool face = abs(q.x - x1) < 0.02;
            I = (face && q.y < 4.6 && fract(q.z / 9.0) < 0.42) ? 0.18 : (fract((face ? q.z : q.x) / 0.9) < 0.18 ? 0.44 : 0.32);
        }
    }
}
// a thin wall in the plane x = wx from za to zb whose top runs from ha to hb: the cutting
// on the way into a tunnel
void rampWall(vec3 ro, vec3 rd, float wx, float za, float zb, float ha, float hb) {
    if (abs(rd.x) < 1e-4) return;
    float t = (wx - ro.x) / rd.x;
    if (t <= 0.0 || t >= T) return;
    vec3 q = ro + rd * t;
    if (q.z < za || q.z > zb || q.y < 0.0 || q.y > mix(ha, hb, (q.z - za) / (zb - za))) return;
    T = t; I = 0.3 + 0.06 * h21(vec2(cz(q.z, 0.5, PH), floor(q.y * 2.0)));   // board-formed concrete
}
// tiled tunnel wall face: dark kerb, a bright tile band with grout joints, reflectors every 25 m
// and an emergency door every 100 m, counted from the portal at z0
float tunnelWallI(vec3 q, float z0) {
    float z = q.z - z0;
    if (fract(z / 100.0) < 0.012 && q.y < 2.2) return 0.9;
    if (q.y < 0.9) return 0.26;
    if (q.y < 1.1 && fract(z / 25.0) < 0.008) return 0.97;
    if (q.y < 3.8) return fract(z / 1.2) < 0.05 || fract(q.y / 0.6) < 0.06 ? 0.42 : 0.62;
    return 0.34;
}
// twin-bore tunnel between z0 and z1: our bore and the oncoming one either side of a solid
// core, under one roof with lighting strips and jet fans; headwalls over both portals
void tunnel(vec3 ro, vec3 rd, float z0, float z1) {
    for (int w = 0; w < 3; w++) {
        float xa = w == 0 ? -11.4 : (w == 1 ? 4.6 : 22.6), xb = w == 0 ? -11.0 : (w == 1 ? 7.6 : 23.0);
        float t = box(ro, rd, vec3(xa, 0.0, z0), vec3(xb, 5.8, z1));
        if (t < T) { T = t; I = tunnelWallI(ro + rd * t, z0); }
    }
    float t = box(ro, rd, vec3(-11.4, 5.8, z0), vec3(23.0, 6.6, z1));
    if (t < T) {
        T = t;
        vec3 q = ro + rd * t;
        I = ((abs(q.x + 1.8) < 0.7 || abs(q.x - 13.8) < 0.7) && fract(q.z / 4.0) < 0.7) ? 0.93 : 0.32;
    }
    float kf = floor((ro.z - z0) / 120.0);                                               // jet fans
    for (int i = 0; i < 2; i++) {
        float zc = z0 + (kf + float(i)) * 120.0 + 60.0;
        if (zc < z0 || zc > z1) continue;
        t = box(ro, rd, vec3(-5.6, 4.9, zc - 2.2), vec3(-3.8, 5.8, zc + 2.2));
        if (t < T) { T = t; I = 0.5; }
        t = box(ro, rd, vec3(0.6, 4.9, zc - 2.2), vec3(2.4, 5.8, zc + 2.2));
        if (t < T) { T = t; I = 0.5; }
    }
    for (int e = 0; e < 2; e++) {                                                      // headwalls
        float zf = e == 0 ? z0 - 1.0 : z1;
        t = box(ro, rd, vec3(-11.4, 5.8, zf), vec3(23.0, 9.0, zf + 1.0));
        if (t < T) { T = t; I = 0.34; }
        t = box(ro, rd, vec3(4.6, 0.0, zf), vec3(7.6, 5.8, zf + 1.0));
        if (t < T) { T = t; I = 0.4; }
    }
    rampWall(ro, rd, -11.2, z0 - 70.0, z0, 0.0, 7.5);                                 // cuttings
    rampWall(ro, rd, 22.8, z0 - 70.0, z0, 0.0, 7.5);
    rampWall(ro, rd, -11.2, z1, z1 + 70.0, 7.5, 0.0);
    rampWall(ro, rd, 22.8, z1, z1 + 70.0, 7.5, 0.0);
}
void highway(vec3 ro, vec3 rd, float id) {
    if (rd.y < -1e-4) { float t = -ro.y / rd.y; T = t; I = hwGroundI(ro + rd * t); }
    float zl = ro.z - 300.0, zh = ro.z + 300.0;
    for (int s = 0; s < 3; s++) {                                                      // guardrails, with posts
        float gx = s == 0 ? -10.55 : (s == 1 ? 6.0 : 22.0), gap = s == 1 ? 4.0 : 2.0;
        float t = box(ro, rd, vec3(gx - 0.1, 0.55, zl), vec3(gx + 0.1, 0.85, zh));
        if (t < T) { T = t; I = 0.62; }
        if (abs(rd.x) > 1e-3) {
            float tp = (gx - ro.x) / rd.x;
            if (tp > 0.0 && tp < T) {
                float zp = floor((ro.z + rd.z * tp) / gap + 0.5) * gap;
                t = box(ro, rd, vec3(gx - 0.08, 0.0, zp - 0.08), vec3(gx + 0.08, 0.6, zp + 0.08));
                if (t < T) { T = t; I = 0.5; }
            }
        }
    }
    // the surroundings, section by section (a ray spans at most two)
    float zA = ro.z, zB = ro.z + rd.z * uRange;
    float kA = floor(min(zA, zB) / SEG), kB = floor(max(zA, zB) / SEG);
    for (int i = 0; i < 2; i++) {
        float k = kA + float(i);
        if (k > kB) break;
        float type = segType(k), z0 = k * SEG, z1 = z0 + SEG, kw = wi(k, PH / SEG);
        if (type < 0.5) {
            for (int w = 0; w < 2; w++) {                                              // sound walls, 4 m panels
                float wx = w == 0 ? -12.4 : 24.2;
                float t = box(ro, rd, vec3(wx - 0.2, 0.0, z0), vec3(wx + 0.2, 4.6, z1));
                if (t < T) { T = t; vec3 q = ro + rd * t; I = fract(q.z / 4.0) < 0.04 ? 0.16 : 0.3 + 0.05 * h21(vec2(cz(q.z, 0.25, PH), floor(q.y))); }
            }
        } else {
            if (type > 2.5) tunnel(ro, rd, z0 + 80.0, z1 - 80.0);
            else {
                if (type > 1.5) sheds(ro, rd, z0, z1, kw * 3.17);
                else { trees(ro, rd, -13.6, z0, z1, kw, id); trees(ro, rd, -19.0, z0, z1, kw + 0.5, id); }
                trees(ro, rd, 25.0, z0, z1, kw + 0.25, id);
                trees(ro, rd, 30.5, z0, z1, kw + 0.75, id);
            }
        }
    }
    if (abs(rd.x) > 1e-3) {                                                            // median light masts, eight a section
        float tp = (6.0 - ro.x) / rd.x;
        if (tp > 0.0 && tp - 3.0 < T) {
            float j0 = floor((ro.z + rd.z * tp - 10.0) / 65.0 + 0.5);
            for (int i = -1; i <= 1; i++) {
                float zc = (j0 + float(i)) * 65.0 + 10.0;
                if (inTunnel(zc)) continue;
                float tc = cyl(ro, rd, vec2(6.0, zc), 0.16, 0.0, 12.0);
                if (tc < T) { T = tc; I = 0.46; }
                tc = box(ro, rd, vec3(3.3, 11.7, zc - 0.12), vec3(8.7, 11.9, zc + 0.12));
                if (tc < T) { T = tc; I = 0.5; }
            }
        }
    }
    float kg = floor((ro.z - 40.0) / 240.0);                                            // sign gantries
    for (int i = 0; i < 2; i++) {
        float zc = (kg + float(i)) * 240.0 + 40.0;
        if (inTunnel(zc)) continue;
        float t = box(ro, rd, vec3(-11.6, 6.8, zc - 0.45), vec3(5.6, 7.5, zc + 0.45));
        if (t < T) { T = t; I = 0.44; }
        t = box(ro, rd, vec3(-7.2, 5.9, zc - 0.62), vec3(-3.4, 8.7, zc - 0.47));       // signs: retroreflective
        if (t < T) { T = t; I = 0.97; }
        t = box(ro, rd, vec3(-1.1, 5.9, zc - 0.62), vec3(2.9, 8.7, zc - 0.47));
        if (t < T) { T = t; I = 0.97; }
        t = cyl(ro, rd, vec2(-11.6, zc), 0.3, 0.0, 7.5);
        if (t < T) { T = t; I = 0.4; }
        t = cyl(ro, rd, vec2(5.6, zc), 0.3, 0.0, 7.5);
        if (t < T) { T = t; I = 0.4; }
    }
    float kb = floor((ro.z - 500.0) / 720.0);                                           // overpasses
    for (int i = 0; i < 2; i++) {
        float zc = (kb + float(i)) * 720.0 + 500.0;
        if (inTunnel(zc)) continue;
        float t = box(ro, rd, vec3(-40.0, 5.8, zc - 7.0), vec3(50.0, 7.0, zc + 7.0));    // deck
        if (t < T) { T = t; vec3 q = ro + rd * t; I = q.y < 5.82 ? 0.3 + 0.08 * h21(vec2(floor(q.x * 0.5), cz(q.z, 1.0, PH))) : 0.36; }
        t = box(ro, rd, vec3(-40.0, 7.0, zc - 7.0), vec3(50.0, 8.1, zc - 6.7));          // parapets
        if (t < T) { T = t; I = 0.5; }
        t = box(ro, rd, vec3(-40.0, 7.0, zc + 6.7), vec3(50.0, 8.1, zc + 7.0));
        if (t < T) { T = t; I = 0.5; }
        for (int j = 0; j < 3; j++) {                                                  // piers
            float px = j == 0 ? -12.9 : (j == 1 ? 6.0 : 24.6);
            t = box(ro, rd, vec3(px - 0.5, 0.0, zc - 4.0), vec3(px + 0.5, 5.8, zc + 4.0));
            if (t < T) { T = t; I = 0.34; }
        }
    }
    // traffic, each lane at its own pace (LANES)
LANES}

void main() {
    float id = float(gl_VertexID);
    float ring = floor(id / AZ), ai = id - ring * AZ;
    float s = 1.0 - pow(1.0 - ring / (RINGS - 1.0), 1.6);                 // denser near the horizon
    float el = radians(mix(-26.0, 4.0, s));
    float az = 6.2831853 * (ai + h11(id * 0.37)) / AZ;
    vec3 rd = vec3(sin(az) * cos(el), sin(el), cos(az) * cos(el));
    rd = sign(rd) * max(abs(rd), vec3(1e-5));
    vec3 ro = uSensor;
    T = 1e9; I = 0.0;

    if (uScene == 1) highway(ro, rd, id); else city(ro, rd, id);

    float dist = T;
    if (I < 0.0 || dist > uRange) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; vCol = vec4(0.0); return; }
    if (h11(id * 3.71 + floor(uTime * 10.0)) < 0.025) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; vCol = vec4(0.0); return; }
    vec3 p = ro + rd * (dist + (h11(id * 5.3) - 0.5) * 0.03);
    float age = mod(uSweep - az, 6.2831853) / 6.2831853;               // 0 = just swept
    float fresh = exp(-age * 7.0);

    // music: the ground becomes a sea of sound at full resolution. Every return on the road
    // rises with the spectrum at its compass position, as heard when a wave leaving the car at
    // WAVE m/s reached it, so the music rolls outward; colour climbs the colormap with height
    // (the way a spectrogram shows level).
    // Everything standing shows the live level as a bright line at the bin's height.
    float xI = clamp(I * (1.0 - 0.25 * dist / uRange), 0.0, 1.0) * 15.0;
    float x = xI, v = 0.0, lift = 0.0;
    if (uMusic > 0.001) {
        vec2 rel = p.xz - ro.xz;
        float hd = length(rel), bf = binAt(rel);
        if (p.y < 0.2) {
            vec2 snd = heardAt(bf, hd);
            v = pow(snd.r, 0.75) * reach(hd) * uMusic;
            p.y += v * mix(1.4, 4.5, smoothstep(3.5, 12.0, hd)) * mix(1.0, 0.6, smoothstep(20.0, 50.0, hd));
            x = mix(xI, 1.5 + 13.0 * v, uMusic);
            lift = snd.g * uMusic * 0.8;
        } else {
            float lv = band(bf - 0.5) * uMusic;
            float lvl = lv * 22.0;
            lift = (p.y < lvl ? 0.08 : 0.0) + exp(-pow((p.y - lvl) / 0.6, 2.0)) * step(0.04, lv) * 0.8;
            v = lv * 0.3;
        }
    }
    if (h11(id * 2.31 + floor(uTime * 24.0)) < uHigh * 0.035 * uMusic) lift += 0.6;
    lift = min(lift, 1.0);

    // occlusion by the ego car is exact: the ground pass writes the ray-marched car's depth
    gl_Position = uMVP * vec4(p, 1.0);
    int i0 = int(floor(x));
    vec3 c = mix(uCmap[i0], uCmap[min(i0 + 1, 15)], fract(x));
    // the mode's hue through the whole cloud (its greys alone barely changed on a mode switch):
    // tint toward the accent at the same luminance
    vec3 LUM = vec3(0.2126, 0.7152, 0.0722);
    c = mix(c, uCmap[11] * (dot(c, LUM) / max(dot(uCmap[11], LUM), 1e-3)), 0.28);
    c = mix(c, uCmap[11], lift * 0.85);                  // kicks and caps take the mode's accent (its most saturated step)
    float fade = smoothstep(uRange, uRange * 0.55, dist);
    float a = (0.82 + 0.18 * fresh) * fade * uDim;
    vCol = vec4(c * (0.85 + 0.3 * fresh + 0.3 * lift + 0.35 * v), a);
    gl_PointSize = clamp(uPx * 44.0 / gl_Position.w, 1.15 * uPx, 3.0 * uPx)
                 * (1.0 + 0.4 * fresh) * (1.0 + 0.4 * lift + 0.35 * v);
}
"""
POINTS_VS = POINTS_VS.replace("LANES}", "".join(
    f"    lane(ro, rd, {x}, uOff[{i + 1}], {gap}, {seed}, {trucks});\n"
    for i, (x, _speed, gap, seed, trucks) in enumerate(LANES)) + "}")

POINTS_FS = """
in vec4 vCol;
out vec4 outColor;
void main() {
    vec2 c = gl_PointCoord * 2.0 - 1.0;
    float r2 = dot(c, c);
    if (r2 > 1.0) discard;
    float a = vCol.a * smoothstep(1.0, 0.45, r2);
    outColor = vec4(vCol.rgb * a, a);
}
"""

# ---------------------------------------------------------------- the two glyph scenes, in two passes
# Everything rain and soundbar work out, apart from the glyph's own pixels, is the same for every
# pixel of a glyph cell: which stream is passing, how loud its band is, the pulse noise, which
# glyph it shows. A cell is 27 x 17 px here, so one pass did that sum 470 times a cell. Now a first
# pass does it once per cell, into a texture of one texel a cell (151 x 59 on this panel), and the
# full-screen pass only looks its cell up and samples the atlas: 0.5 ms of GPU a frame where it
# took 2 to 2.7, for the same pixels. Where that texture can't be had, the same code runs as one
# pass (CELL is then the function itself, not the lookup).
GLYPH_GRID = """
uniform vec2 uRes;
uniform float uPx;
"""
GLYPH_INDEX = """
uniform float uTime, uGlyphs;
// which glyph a cell shows; it changes now and then (at most about once a second), never every frame
float glyphIndex(vec2 id, float t) {
    float rate = mix(0.08, 1.1, h21(id * 1.71));
    return floor(h21(id + floor(t * rate + h21(id) * 10.0)) * uGlyphs);
}
"""
CELLS_MAIN = """
out vec4 outCell;
void main() { outCell = cellAt(floor(gl_FragCoord.xy)); }
"""
SHOW_HEAD = DITHER + """
in vec2 vUV;
out vec4 outColor;
uniform float uDim;
uniform sampler2D uAtlas;
uniform vec2 uGrid;
uniform vec3 uBg, uBg2, uGlyph, uHead;
// The atlas is read with the slope a glyph has inside its cell, given by hand. Left to the GPU, the
// slope is the difference to the next pixel, and across a cell's edge that pixel is in another glyph
// somewhere else in the atlas: a huge slope, so the smallest mipmap (the whole atlas's average grey),
// and a 1 px line down the right and along the bottom of every lit cell: a thin box round each glyph.
float glyphAt(float g, vec2 local) {
    vec2 a = vec2(mod(g, uGrid.x), floor(g / uGrid.x));
    vec2 d = 1.0 / (vec2(0.62, 1.0) * 22.0 * uPx * uGrid);
    return textureGrad(uAtlas, (a + clamp(local, 0.04, 0.96)) / uGrid, vec2(d.x, 0.0), vec2(0.0, d.y)).r;
}
"""
CELL_LOOKUP = "uniform highp sampler2D uCells;\n#define CELL(id) texelFetch(uCells, ivec2(id), 0)\n"
CELL_INLINE = "#define CELL(id) cellAt(id)\n"

# ---------------------------------------------------------------- soundbar (code rain + equaliser)
SOUNDBAR_CELLS = """
uniform float uFlow;
uniform float uEq[40], uPeak[40];    // the console's bins, smoothed (quick up, slow down) and their peak caps

float eqAt(float x) {
    x = clamp(x, 0.0, 39.0);
    int i = int(min(floor(x), 38.0));
    return mix(uEq[i], uEq[i + 1], x - float(i));
}
float peakAt(float x) {
    x = clamp(x, 0.0, 39.0);
    int i = int(min(floor(x), 38.0));
    return mix(uPeak[i], uPeak[i + 1], x - float(i));
}
// a cell. x: its two glyphs, the falling one plus 128 times the equaliser's (which a cell keeps);
// y: how bright its trail is; z: the equaliser's shade there (-1 above it); w: a stream's head (1)
// plus a peak cap (2)
vec4 cellAt(vec2 id) {
    float cell = 22.0 * uPx;
    vec2 c = vec2(cell * 0.62, cell);
    float rows = uRes.y / c.y, row = rows - id.y;
    float inten = 0.0, head = 0.0;
    float sp = mix(0.5, 1.3, h11(id.x * 1.7));
    float len = mix(8.0, 26.0, h11(id.x * 3.1));
    float span = rows + len + mix(10.0, 60.0, h11(id.x * 7.7));
    float d = mod(uFlow * sp + h11(id.x * 5.3) * span, span) - row;
    if (d >= 0.0 && d < len) { inten = pow(1.0 - d / len, 2.0); head = d < 1.0 ? 1.0 : 0.0; }
    // music, calmly: each column's trail glows with its bin (smoothed), and an equaliser of
    // steady glyph cells rises from the bottom (bass in the middle, as on the console) with a
    // peak cap that holds and then drifts down. Everything moves in whole cells, nothing flickers.
    float cols = uRes.x / c.x;
    float bx = (id.x + 0.5) / cols * BINS - 0.5;
    float lv = eqAt(bx) * uMusic;
    float lvl = floor(pow(lv, 0.7) * 0.5 * rows + 0.5);
    float pk = floor(pow(peakAt(bx) * uMusic, 0.7) * 0.5 * rows + 0.5);
    float eq = id.y < lvl ? smoothstep(lvl - 5.0, lvl, id.y) * 0.75 : -1.0;
    float cap = (pk >= 1.0 && id.y == pk) ? 1.0 : 0.0;
    return vec4(glyphIndex(id, uTime) + 128.0 * glyphIndex(id, 0.0),     // equaliser cells keep their glyph
                min(1.0, inten * (0.75 + 0.6 * lv)), eq, head + 2.0 * cap);
}
"""
SOUNDBAR_SHOW = """
void main() {
    vec2 frag = vUV * uRes;
    float cell = 22.0 * uPx;
    vec2 c = vec2(cell * 0.62, cell);
    vec2 id = floor(frag / c);
    vec2 local = fract(frag / c);
    local.y = 1.0 - local.y;
    vec4 k = CELL(id);
    float gsi = floor(k.x / 128.0), gi = k.x - 128.0 * gsi;
    float cap = floor(k.w / 2.0), head = k.w - 2.0 * cap;
    float g = glyphAt(gi, local);
    float gs = glyphAt(gsi, local);
    vec3 trail = mix(uGlyph, uHead, 0.22);                              // the mode's tint in every trail
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6);
    if (k.z >= 0.0) col = mix(col, mix(trail, uHead, k.z), gs * 0.5);
    if (cap > 0.5) col = mix(col, uHead, gs * 0.85);
    col = mix(col, trail, g * k.y);
    col = mix(col, uHead, g * head * 0.9);
    vec2 ndc = vUV * 2.0 - 1.0;
    col *= 1.0 - 0.3 * dot(ndc * 0.75, ndc * 0.75);
    outColor = vec4(dither8(col * uDim), 1.0);
}
"""


# ---------------------------------------------------------------- rain (the music is the rain)
RAIN_CELLS = """
// per band, bass at the left edge to treble at the right (both channels, not mirrored): how loud it
// is against its own recent loudest (so treble is as lively as bass), and how far its rain has fallen
// in rows (integrated on the CPU: a loud band falls faster without its streams ever jumping)
uniform float uLv[20], uRF[20];
uniform float uPulse[20];   // each band's onsets: it jumped above its own smoothed level (instant, ~0.2 s fade)
uniform float uSeed;        // drifts through the noise below, faster on every kick
const float BANDS = 20.0;

float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(h21(i), h21(i + vec2(1.0, 0.0)), f.x), mix(h21(i + vec2(0.0, 1.0)), h21(i + vec2(1.0, 1.0)), f.x), f.y);
}
// one stream in a column: its trail at this row (0..1, brightest at the head) and whether this is the head
float stream(float col, float layer, float row, float rows, float flow, float lv, out float head) {
    float s = col * 1.7 + layer * 31.7;
    float sp = mix(0.55, 1.35, h11(s));
    float len = mix(7.0, 22.0, h11(s + 3.1)) * mix(0.85, 1.7, lv);      // loud bands trail longer
    float span = rows + 30.0 + 70.0 * h11(s + 7.7);
    float d = mod(flow * sp + h11(s + 5.3) * span, span) - row;
    head = 0.0;
    if (d < 0.0 || d >= len) return 0.0;
    head = d < 1.0 ? 1.0 : 0.0;
    return pow(1.0 - d / len, 2.0);
}
// a cell. x: its glyph; y: how bright its trail is; z: its head; w: how far its tint leans to the
// head's colour (the mode's tint, warmer when loud)
vec4 cellAt(vec2 id) {
    float cell = 22.0 * uPx;
    vec2 c = vec2(cell * 0.62, cell);
    float rows = uRes.y / c.y, row = rows - id.y;
    float cols = uRes.x / c.x;
    float bx = clamp((id.x + 0.5) / cols * (BANDS - 1.0), 0.0, BANDS - 1.0);
    int k = int(min(floor(bx), BANDS - 2.0));
    float f = bx - float(k);
    f = f * f * (3.0 - 2.0 * f);
    float lv = mix(uLv[k], uLv[k + 1], f);
    float flow = mix(uRF[k], uRF[k + 1], f);

    // density: every column has a stream; two more fade in as its band gets loud (never popping in)
    float hd = 0.0;
    float inten = stream(id.x, 0.0, row, rows, flow, lv, hd) * (0.7 + 0.3 * lv);
    float head = hd;
    for (int L = 1; L < 3; L++) {
        float th = mix(0.12, 0.5, h11(id.x * 2.3 + float(L) * 9.1)) + 0.22 * float(L - 1);
        float on = smoothstep(th - 0.12, th + 0.08, lv);
        if (on > 0.001) {
            inten = max(inten, stream(id.x, float(L), row, rows, flow, lv, hd) * on);
            head = max(head, hd * on);
        }
    }
    // pulse: a band's onsets brighten the glyphs already falling there, in soft patches that drift
    // with the rain and slide into a new shape on every kick: never a line, never a whole column
    float pulse = mix(uPulse[k], uPulse[k + 1], f);
    float n = 0.6 * vnoise(vec2(id.x * 0.22, (row - flow * 0.6) * 0.09) + uSeed * vec2(0.73, 1.31))
            + 0.4 * vnoise(vec2(id.x * 0.5, row * 0.21) - uSeed * vec2(1.1, 0.4));
    float glow = pulse * smoothstep(0.4, 0.8, n);
    float breath = 1.0 + 0.2 * uBass * uMusic;
    return vec4(glyphIndex(id, uTime),
                min(1.0, inten * (0.62 + 0.55 * lv) * breath * (1.0 + 0.9 * glow)),
                head * min(1.0, 0.85 + 0.25 * glow),
                0.22 + 0.25 * lv + 0.3 * glow);
}
"""
RAIN_SHOW = """
void main() {
    vec2 frag = vUV * uRes;
    float cell = 22.0 * uPx;
    vec2 c = vec2(cell * 0.62, cell);
    vec2 id = floor(frag / c);
    vec2 local = fract(frag / c);
    local.y = 1.0 - local.y;
    vec4 k = CELL(id);
    float g = glyphAt(k.x, local);
    vec3 trail = mix(uGlyph, uHead, k.w);
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6);
    col = mix(col, trail, g * k.y);
    col = mix(col, uHead, g * k.z);
    vec2 ndc = vUV * 2.0 - 1.0;
    col *= 1.0 - 0.3 * dot(ndc * 0.75, ndc * 0.75);
    outColor = vec4(dither8(col * uDim), 1.0);
}
"""


def glyph_scene(cells: str, show: str) -> tuple[str, str, str]:
    """A glyph scene's fragment shaders: the per-cell pass, the full-screen pass that reads it, and
    the two as one pass."""
    return (HASH + AUDIO + GLYPH_GRID + GLYPH_INDEX + cells + CELLS_MAIN,
            GLYPH_GRID + SHOW_HEAD + CELL_LOOKUP + show,
            HASH + AUDIO + GLYPH_GRID + GLYPH_INDEX + cells + SHOW_HEAD + CELL_INLINE + show)


# ════════════════════════════════════════════════════════════════════ helpers
def hex3(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def load_palette(path: Path) -> dict:
    pal = load_json(path)
    if not pal.get("modes"):
        import tomllib
        raw = tomllib.loads(REPO_PALETTE.read_text())
        pal = {"mode": raw["meta"]["default_mode"], "modes": raw["mode"], "fonts": raw["fonts"]}
    return pal


def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    n = math.sqrt(dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def camera(eye, target, aspect, fov_deg):
    """Basis vectors for the ray-cast pass and a row-major view-projection for the points."""
    f = norm(sub(target, eye))
    r = norm(cross(f, (0.0, 1.0, 0.0)))
    u = cross(r, f)
    near, far = 0.3, 400.0
    th = math.tan(math.radians(fov_deg) / 2)
    pf = 1 / th
    view = [r[0], r[1], r[2], -dot(r, eye),
            u[0], u[1], u[2], -dot(u, eye),
            -f[0], -f[1], -f[2], dot(f, eye),
            0, 0, 0, 1]
    proj = [pf / aspect, 0, 0, 0,
            0, pf, 0, 0,
            0, 0, (far + near) / (near - far), 2 * far * near / (near - far),
            0, 0, -1, 0]
    mvp = [sum(proj[i * 4 + k] * view[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]
    return r, u, f, th, mvp


def build_atlas() -> tuple[bytes, int, int]:
    """The glyph scenes' atlas: every glyph mirrored in a CELL_PX cell, in the palette's glyph font.
    Cached by the font file fontconfig picks and its date, so a font installed or updated later is
    drawn anew instead of its stand-in (tofu) kept; a cache that can't be read is drawn again."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    rows = math.ceil(len(GLYPHS) / ATLAS_COLS)
    w, h = ATLAS_COLS * CELL_PX, rows * CELL_PX
    try:                                          # the palette's glyph font (spec.toml [fonts] glyph)
        face = load_palette(PALETTE).get("fonts", {}).get("glyph") or "Noto Sans CJK JP"
    except Exception:  # noqa: BLE001
        face = "Noto Sans CJK JP"
    try:
        spec = subprocess.run(["fc-match", "-f", "%{file}|%{index}", f"{face}:style=Medium"],
                              capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        spec = ""
    path, _, idx = spec.partition("|")
    try:
        stamp = os.stat(path).st_mtime_ns if path else 0
    except OSError:
        stamp = 0
    key = hashlib.sha1(f"{face}|{path}|{idx}|{stamp}|{len(GLYPHS)}|{CELL_PX}".encode()).hexdigest()[:12]
    cached = CACHE / f"atlas3-{key}.png"
    try:
        with Image.open(cached) as img:
            img = img.convert("L")                # (reads it all: a cut-off file fails here)
        if img.size == (w, h):
            return img.tobytes(), w, h
    except (OSError, ValueError):                 # none yet, or cut off (a full disk, a crash)
        pass
    try:
        font = ImageFont.truetype(path, int(CELL_PX * 0.78), index=int(idx or 0))
    except (OSError, ValueError):
        font = ImageFont.load_default()
    img = Image.new("L", (w, h), 0)
    for i, ch in enumerate(GLYPHS):
        cell = Image.new("L", (CELL_PX, CELL_PX), 0)
        d = ImageDraw.Draw(cell)
        bb = d.textbbox((0, 0), ch, font=font)
        d.text(((CELL_PX - (bb[2] - bb[0])) / 2 - bb[0], (CELL_PX - (bb[3] - bb[1])) / 2 - bb[1]), ch, font=font, fill=255)
        img.paste(ImageOps.mirror(cell), ((i % ATLAS_COLS) * CELL_PX, (i // ATLAS_COLS) * CELL_PX))
    try:                                          # whole or not at all, and only the current one kept
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = cached.with_name(f".{cached.name}.{os.getpid()}")
        img.save(tmp, format="PNG")
        os.replace(tmp, cached)
        for old in CACHE.glob("atlas[0-9]-*.png"):
            if old != cached:
                old.unlink(missing_ok=True)
    except OSError as e:
        print(f"wall: glyph atlas not cached ({e})", file=sys.stderr)
    return img.tobytes(), w, h


class Audio:
    """Music, from cava: 40 bins, stereo, so the left channel runs treble -> bass and the right
    channel bass -> treble, bass in the middle.

    cava does the analysis (60 fps, noise_reduction 10). This adds an envelope with an
    instant attack and a 0.1 s release, keeps 4.3 s of history at a steady 60 rows/s for
    the lidar's spectrogram (RG8: R = bins, G = kick flash), and spots kicks: the bass
    bins jumping well above their last quarter second. Output is read straight from the
    pipe and every frame consumed, so the picture never falls behind the music.

    cava listens passively (PASSIVE): its capture alone doesn't keep the speakers' sink running, so
    with nothing playing PipeWire suspends the sound card and cava, with no samples coming, sleeps.
    (Listening the usual way it held the sink open for as long as the desktop was up: the card never
    slept, and PipeWire, its pulse server and cava each woke 190 times a second over silence.)
    A passive listener gets nothing more the moment the last player stops, so cava goes on writing
    its last frame, and one that has heard sound once never goes back to sleep (0.10.7 writes zeros
    60 times a second for good). Output that stops changing is therefore silence (STILL), and after
    QUIET seconds of it cava is replaced by a fresh one, which sleeps until there is sound.

    A fresh one over a suspended card doesn't wait for good: after 30 s its pulse input gives up
    ("Could not open pulseaudio source ... Timeout") and cava exits. Started again 3 s later, as it
    was, that was a new cava every 33 s all day long with nothing playing. So a cava that leaves
    without having heard anything is started again later each time (RETRY: 3 s, doubling to 2 min),
    and at once when a player starts playing (wake: MPRIS, from WallApp) or the wall wakes up. Its
    complaint goes to RUN/wall-cava.err and, once per new reason, to the log.

    Held (hold: performance mode, the screen locked or off) there is no cava at all and no CPU
    reading; let go, a cava starts at once."""

    BINS = 40
    HIST = 256
    RATE = 60.0
    RELEASE = 0.10
    PASSIVE = {"PULSE_PROP": "node.passive=true"}      # a stream property, through libpulse's environment
    STILL = 0.25                    # seconds of identical frames (music never repeats one): silence
    QUIET = 3.0                     # and this much of it: a fresh cava. Above cava's own sleep_timer, so
    #                                 a fresh one over a silent but open stream is asleep before this
    RETRY = (3.0, 120.0)            # s before a cava that exited is started again: first, at most
    CAVA = ("[general]\nframerate=60\nbars=40\nsleep_timer=2\n[input]\nmethod=pulse\n"
            "[output]\nmethod=raw\nraw_target=/dev/stdout\ndata_format=ascii\nascii_max_range=100\n"
            "[smoothing]\nnoise_reduction=10\n")
    ERR = RUN / "wall-cava.err"

    def __init__(self, enabled: bool):
        self.bins = [0.0] * self.BINS
        self.eq = [0.0] * self.BINS         # a calm equaliser for the rain: quick up, slow down
        self.peak = [0.0] * self.BINS       # and its peak caps: hold, then fall slowly
        self.peak_t = [0.0] * self.BINS
        half = self.BINS // 2
        self.rlv = [0.0] * half             # rain: each band (both channels, bass -> treble) against its recent loudest
        self.rnorm = [0.12] * half
        self.rflow = [0.0] * half           # and how far its rain has fallen (rows)
        self.rpulse = [0.0] * half          # and its onsets
        self.rseed = 0.0
        self.bass = self.high = self.level = self.music = 0.0
        self.kicks: list[tuple[float, float]] = []
        self.heard = -1e9           # last time anything was audible
        self.stamp = time.monotonic()
        self.hist = bytearray(self.BINS * 2 * self.HIST)
        self.head = 0
        self.rows = 0                                   # rows ever written to hist (what a GPU copy has seen)
        self.next_row = self.stamp
        self.cpu = self.value = 0.0
        self._avg = 0.0
        self._last_kick = 0.0
        self._buf = b""
        self._line = b""                                # cava's newest frame as written
        self._moved = 0.0                               # and when it last differed from the one before
        self._seen = 0.0                                # when a frame last came
        self.proc = None
        self.born = 0.0                                 # when it was started
        self.watch = 0                                  # the GLib source reading cava's pipe
        self.retry = self.RETRY[0]
        self.retry_src = 0
        self.cpu_src = 0
        self.why = ""                                   # cava's last complaint, as logged
        self.held = True                                # nothing runs until the wall lets go (hold)
        self.enabled = enabled and bool(shutil.which("cava"))
        try:
            import psutil
            self.psutil = psutil
            psutil.cpu_percent(None)
        except ImportError:
            self.psutil = None

    # cava ---------------------------------------------------------------------
    def spawn(self) -> bool:
        self.retry_src = 0
        if not self.enabled or self.held or self.proc:
            return False
        try:
            RUN.mkdir(parents=True, exist_ok=True)
            cfg = RUN / "wall-cava.conf"
            cfg.write_text(self.CAVA)
            with open(self.ERR, "wb") as err:
                # dies with us (a cava stuck on its audio thread ignores SIGTERM, and would outlive us)
                self.proc = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "cava", "-p", str(cfg)],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
                                             env={**os.environ, **self.PASSIVE})
        except OSError as e:
            self.proc = None
            self._said(f"can't start cava: {e}")
            self._later()
            return False
        self.born = time.monotonic()
        os.set_blocking(self.proc.stdout.fileno(), False)
        self._buf = self._line = b""
        self._listen(True)
        return False

    def _listen(self, on: bool) -> None:
        """Take cava's frames as they come (the fd watch), or not."""
        if not on and self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        elif on and not self.watch and self.proc:
            self.watch = unix_fd_add_full(GLib.PRIORITY_HIGH, self.proc.stdout.fileno(),
                                          GLib.IOCondition.IN | GLib.IOCondition.HUP, self._read)

    def _later(self) -> None:
        """Start a cava again after the current wait, and wait twice as long the next time."""
        if self.enabled and not self.held and not self.retry_src:
            self.retry_src = GLib.timeout_add(round(self.retry * 1000), self.spawn)
            self.retry = min(self.RETRY[1], self.retry * 2)

    def _said(self, why: str) -> None:
        if why and why != self.why:
            self.why = why
            print(f"wall: {why}", file=sys.stderr, flush=True)

    @staticmethod
    def _reap(proc) -> None:
        """Kill (raw output, nothing to flush: SIGKILL always lands) and reap, without waiting long on
        the thread that draws: one that won't go is left to subprocess's own clean-up."""
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        proc.stdout.close()

    def _gone(self) -> None:
        """cava exited (its fd watch already removed): reap it, say why, start another later (soon,
        if it had heard music)."""
        self.watch = 0
        proc, self.proc = self.proc, None
        if proc is None:
            return
        self._reap(proc)
        if self.heard >= self.born:
            self.retry = self.RETRY[0]
        try:
            why = re.sub(r"\x1b\][^\x07]*\x07|\x1b\[[0-9;?]*[A-Za-z]", "", self.ERR.read_text(errors="replace"))
        except OSError:
            why = ""
        why = " ".join(why.split()).split(" To find ")[0][:240]
        self._said(f"cava exited after {time.monotonic() - self.born:.0f} s: {why or f'status {proc.returncode}'}")
        self._later()

    def _stop(self) -> None:
        self._listen(False)
        if self.proc:
            self._reap(self.proc)
            self.proc = None

    def _fresh(self) -> None:
        """Replace a cava that has gone still (see the class) with one that sleeps until there is sound."""
        self._stop()
        self.spawn()

    def wake(self) -> None:
        """Something has started playing: a cava now, if none is running or starting."""
        if self.proc or self.held or not self.enabled:
            return
        if self.retry_src:
            GLib.source_remove(self.retry_src)
            self.retry_src = 0
        self.retry = self.RETRY[0]
        self.spawn()

    def hold(self, on: bool) -> None:
        """Held: no cava, no CPU readings (nothing is drawn, and reading 60 frames a second for it kept
        this process and cava's writer awake through every game). Let go: a cava now."""
        if on == self.held:
            return
        self.held = on
        if on:
            if self.retry_src:
                GLib.source_remove(self.retry_src)
                self.retry_src = 0
            self._stop()
            if self.cpu_src:
                GLib.source_remove(self.cpu_src)
                self.cpu_src = 0
        else:
            self.retry = self.RETRY[0]
            self.spawn()
            if not self.cpu_src:
                self.cpu_src = GLib.timeout_add_seconds(1, self._cpu)

    def _take(self, line: bytes, now: float) -> bool:
        """One frame from cava. Feeds it, or silence once it has stopped changing; True when it has
        been still for so long that cava should be replaced."""
        try:
            vals = [int(x) / 100.0 for x in line.split(b";") if x]
        except ValueError:
            return False
        if len(vals) < self.BINS:
            return False
        if line != self._line or now - self._seen > 0.75:   # (a gap: cava slept, and this is news)
            self._line, self._moved = line, now
        self._seen = now
        still = now - self._moved
        self.feed(vals[:self.BINS] if still < self.STILL else [0.0] * self.BINS, now)
        return still >= self.QUIET

    def paced(self, slow: bool, now: float) -> None:
        """Called with every frame. Under a fullscreen window there are two a second (the wallpaper
        can only show through a translucent one): then cava is read here, once a frame, for its
        newest values, and not 60 times a second for frames nobody sees. Otherwise every frame it
        writes is taken as it comes (the fd watch)."""
        if self.held:
            return
        if not slow:
            if not self.watch and self.proc:
                self._drain()
                self._listen(True)
            return
        self._listen(False)
        if not self.proc:
            return
        fd, data, gone = self.proc.stdout.fileno(), b"", False
        try:
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    gone = True
                    break
                data += chunk
        except BlockingIOError:
            pass
        except OSError:
            gone = True
        *lines, self._buf = (self._buf + data).split(b"\n")
        if gone:
            self._gone()
        elif lines and self._take(lines[-1], now):
            self._fresh()

    def _drain(self) -> None:
        """Drop what cava wrote while it wasn't read: old sound."""
        try:
            while os.read(self.proc.stdout.fileno(), 65536):
                pass
        except OSError:                                 # drained
            pass
        self._buf = b""

    def _read(self, fd, cond) -> bool:
        try:
            chunk = os.read(fd, 65536)
        except BlockingIOError:
            return True
        except OSError:
            chunk = b""
        if not chunk:
            self._gone()
            return False
        *lines, self._buf = (self._buf + chunk).split(b"\n")
        now = time.monotonic()
        if any([self._take(line, now) for line in lines]):
            self._fresh()                               # (which listens to the new one: this watch is gone)
            return False
        return True

    # features -------------------------------------------------------------------
    def feed(self, raw: list[float], now: float) -> None:
        dt = max(1e-3, now - self.stamp)
        self.stamp = now
        k = math.exp(-dt / self.RELEASE)
        self.bins = [max(r, b * k) for r, b in zip(raw, self.bins, strict=True)]
        mid = self.BINS // 2
        bass = max(raw[mid - 2:mid + 2])
        edge = raw[:6] + raw[-6:]
        self.bass = max(bass, self.bass * k)
        self.high = max(sum(edge) / len(edge), self.high * k)
        self.level = max(sum(raw) / len(raw), self.level * k)
        if self.level > 0.02:
            self.heard = now
        rise = bass - self._avg
        self._avg += (bass - self._avg) * (1.0 - math.exp(-dt / 0.25))
        if rise > 0.2 and bass > 0.35 and now - self._last_kick > 0.2:
            self._last_kick = now
            self.kicks = (self.kicks + [(now, min(1.0, 0.45 + rise))])[-4:]

    def frame(self, now: float, dt: float = 0.0) -> dict:
        """Features for a frame drawn at `now`; also rolls the history forward to `now`."""
        k = math.exp(-max(0.0, now - self.stamp) / self.RELEASE)
        cur = [b * k for b in self.bins]
        self.music += ((1.0 if self.playing(now) else 0.0) - self.music) * (1.0 - math.exp(-dt * 2.5))
        if now - self.next_row > 1.0:       # after a stall, don't replay a second of rows
            self.next_row = now
        row = bytearray(self.BINS * 2)
        row[0::2] = bytes(min(255, int(v * 255)) for v in cur)
        while self.next_row <= now:
            t = self.next_row
            flash = max((a * math.exp(-(t - tk) / 0.09) for tk, a in self.kicks if t >= tk), default=0.0)
            row[1::2] = bytes([min(255, int(flash * 255))]) * self.BINS
            self.head = (self.head + 1) % self.HIST
            self.rows += 1
            o = self.head * self.BINS * 2
            self.hist[o:o + self.BINS * 2] = row
            self.next_row += 1.0 / self.RATE
        up, down = 1.0 - math.exp(-dt / 0.05), 1.0 - math.exp(-dt / 0.32)
        for i, v in enumerate(cur):
            e = self.eq[i] = self.eq[i] + (v - self.eq[i]) * (up if v > self.eq[i] else down)
            if e >= self.peak[i]:
                self.peak[i], self.peak_t[i] = e, now
            elif now - self.peak_t[i] > 0.45:
                self.peak[i] = max(e, self.peak[i] - dt * 0.35)
        # rain: fold the stereo layout into one spectrum, bass to treble. Each band is measured against
        # its own loudest of the last few seconds, so the treble side moves as much as the bass side,
        # and drives its own fall speed; kicks surge every band forward for a beat
        half = self.BINS // 2
        dec = math.exp(-dt / 6.0)
        surge = max((a * math.exp(-(now - tk) / 0.16) for tk, a in self.kicks if now >= tk), default=0.0)
        fade = math.exp(-dt / 0.2)
        for b in range(half):
            v = max(self.eq[half - 1 - b], self.eq[half + b])
            self.rnorm[b] = max(v, self.rnorm[b] * dec, 0.12)
            lv = self.rlv[b] = min(1.0, 0.35 * v + 0.65 * v / self.rnorm[b]) * self.music
            self.rflow[b] += dt * 9.0 * (0.85 + 1.3 * lv + 0.8 * surge * self.music)
            # an onset: the band right now well above its smoothed self (instant attack, 0.2 s fade)
            hit = min(1.0, 1.8 * max(0.0, max(cur[half - 1 - b], cur[half + b]) - v) / self.rnorm[b]) * self.music
            self.rpulse[b] = max(hit, self.rpulse[b] * fade)
        self.rseed += dt * (0.25 + 4.0 * surge * self.music)
        ages = [now - t for t, _ in self.kicks] + [99.0] * (4 - len(self.kicks))
        amps = [a for _, a in self.kicks] + [0.0] * (4 - len(self.kicks))
        return {"bins": cur, "bass": self.bass * k, "high": self.high * k, "ages": ages, "amps": amps,
                "head": self.head, "music": self.music, "eq": list(self.eq), "peak": list(self.peak),
                "rlv": list(self.rlv), "rflow": list(self.rflow), "rpulse": list(self.rpulse), "rseed": self.rseed}

    def rewind(self) -> None:
        """The rain's clocks from zero (see CLOCK_LIMITS): how far each band has fallen, its noise seed."""
        self.rflow = [0.0] * len(self.rflow)
        self.rseed = 0.0

    def playing(self, now: float) -> bool:
        return now - self.heard < 2.0

    def _cpu(self) -> bool:
        if self.psutil:
            self.cpu = self.psutil.cpu_percent(None) / 100.0
        return True

    def step(self, dt: float) -> float:
        """A slow 0..1 drive for motion (speed, sweep, flow): music level or CPU load."""
        target = max(min(1.0, self.level * 1.6), self.cpu * 0.8)
        self.value += (target - self.value) * (1.0 - math.exp(-dt * (6.0 if target > self.value else 1.5)))
        return self.value

    def close(self) -> None:
        self.hold(True)
        self.enabled = False                           # no restart after this


# ════════════════════════════════════════════════════════════════════ renderer
compile_program = powder.compile_program        # one helper for every scene (it frees the shaders)
SCENES = ("lidar", "highway", "rain", "soundbar", "powder")


def gl_int(v) -> int:
    """One integer from glGetIntegerv, which hands a lone value back as itself or as an array of one."""
    try:
        return int(v)
    except TypeError:
        return int(v[0])


def gl_check(what: str) -> None:
    """Raise if GL has recorded an error since the last look (PyOpenGL's own checks are off)."""
    err = GL.glGetError()
    if err != GL.GL_NO_ERROR:
        raise RuntimeError(f"{what}: GL error 0x{err:04x}")


class Programs:
    def __init__(self, prog):
        self.id = prog
        self.loc: dict[str, int] = {}

    def u(self, name: str) -> int:
        if name not in self.loc:
            self.loc[name] = GL.glGetUniformLocation(self.id, name)
        return self.loc[name]

    def close(self) -> None:
        if self.id:
            GL.glDeleteProgram(self.id)
            self.id = 0


def build_programs(header: str, *pairs) -> list[Programs]:
    """Programs from (vertex, fragment) pairs: all of them, or none (those built are freed again)."""
    built = []
    try:
        for vs, fs in pairs:
            built.append(Programs(compile_program(header, vs, fs)))
    except Exception:
        for p in built:
            p.close()
        raise
    return built


class NativePixels(Gtk.Widget):
    """Holds the wallpaper's GLArea so it draws one pixel per screen pixel. A GtkGLArea sizes its
    framebuffer by GTK's whole-number scale, 2 on a 1.25 desktop: 4096×2560 for a 2560×1600
    screen, 2.6 times the pixels (shrunk again on every frame), which kept the Intel GPU that
    drives the panel at its limit. Laid out k = 2 / 1.25 times smaller and drawn k times larger,
    its framebuffer comes out at the screen's own size; nothing else changes. Should GTK start sizing
    it by the fractional scale, the scale it is measured to use (WallArea) takes over, and k is 1."""

    def __init__(self, child: Gtk.Widget):
        super().__init__()
        self.child = child
        self.watched = None
        self.buf_scale = None           # the GLArea's framebuffer scale, when it isn't GTK's whole number
        child.set_parent(self)
        self.connect("realize", self._on_realize)

    def buffer_scale(self) -> float:
        return self.buf_scale or float(self.get_scale_factor())

    def k(self) -> float:
        native = self.get_native()
        surface = native.get_surface() if native else None
        scale = surface.get_scale() if surface else 0.0
        return self.buffer_scale() / scale if scale > 0 else 1.0

    def _on_realize(self, _w) -> None:
        surface = self.get_native().get_surface()
        if surface is not self.watched:                 # the fractional scale often comes after the map
            self.watched = surface
            surface.connect("notify::scale", lambda *_: self.queue_allocate())

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        k = self.k()
        self.child.allocate(max(1, round(width / k)), max(1, round(height / k)), -1,
                            Gsk.Transform().scale(k, k))

    def do_snapshot(self, snapshot) -> None:
        self.snapshot_child(self.child, snapshot)

    def do_dispose(self) -> None:
        if self.child is not None:
            self.child.unparent()
            self.child = None


class Scenes:
    """The GL side of one wallpaper window: every scene's programs and the textures they read. Each
    scene is built on its own, so one a driver won't take costs only itself: another is drawn in its
    place (FALLBACK). GL only, no GTK: the window's context must be current for every call."""

    FALLBACK = ("lidar", "rain", "soundbar")             # (POWDER needs its run: never a stand-in)

    def __init__(self, header: str, gles: bool, atlas: tuple[bytes, int, int]):
        self.failed: dict[str, str] = {}
        self.floats = powder.Floats()
        self.hist_rows = None               # Audio.rows when its history was last copied to the GPU
        self.tex = self.hist_tex = self.cells_tex = self.cells_fbo = self.vao = None
        self.cells_size = None
        self.lidar = self.rain = self.soundbar = self.powder = None
        while GL.glGetError() != GL.GL_NO_ERROR:        # (none of ours)
            pass
        try:
            self._textures(atlas, gles)
            self.lidar = self._build("lidar", lambda: tuple(build_programs(
                header, (FULLSCREEN_VS, GROUND_FS), (POINTS_VS, POINTS_FS))))
            # the glyph scenes: (the per-cell program, the full-screen one), or (None, both in one)
            # where a float texture can't be drawn into
            was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
            baked = os.environ.get("DIGITALIS_WALL_ONE_PASS") != "1" and self._cell_target(8, 8)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
            if not baked:
                print("wall: glyph scenes in one pass (asked for, or no float render target)", file=sys.stderr, flush=True)
            for name, cells, show in (("rain", RAIN_CELLS, RAIN_SHOW), ("soundbar", SOUNDBAR_CELLS, SOUNDBAR_SHOW)):
                cells_fs, show_fs, one_fs = glyph_scene(cells, show)
                setattr(self, name, self._build(name, lambda c=cells_fs, s=show_fs, o=one_fs: tuple(
                    build_programs(header, (FULLSCREEN_VS, c), (FULLSCREEN_VS, s)) if baked
                    else [None, *build_programs(header, (FULLSCREEN_VS, o))])))
            self.powder = self._build("powder", lambda: powder.PowderGL(header))
        except Exception:
            self.close()
            raise

    def _textures(self, atlas, gles: bool) -> None:
        self.vao = GL.glGenVertexArrays(1)
        data, w, h = atlas
        self.tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_R8, w, h, 0, GL.GL_RED, GL.GL_UNSIGNED_BYTE, data)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        self.hist_tex = GL.glGenTextures(1)          # the audio history, sampled by the lidar's vertex shader
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.hist_tex)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RG8, Audio.BINS, Audio.HIST, 0, GL.GL_RG, GL.GL_UNSIGNED_BYTE, None)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)   # the trebles meet behind the car
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
        if not gles:
            GL.glEnable(GL.GL_PROGRAM_POINT_SIZE)
        gl_check("textures")

    def _build(self, name: str, make):
        try:
            return make()
        except Exception as e:  # noqa: BLE001  (a driver's refusal comes in many kinds)
            self.failed[name] = " ".join(str(e).split())[:400]
            print(f"wall: the {name} scene can't be drawn here: {self.failed[name]}", file=sys.stderr, flush=True)
            return None

    def ready(self) -> bool:
        return any(s is not None for s in (self.lidar, self.rain, self.soundbar, self.powder))

    def pick(self, scene: str) -> str | None:
        """The scene to draw for `scene`: itself, or else the first that can be drawn here."""
        if getattr(self, "lidar" if scene == "highway" else scene) is not None:
            return scene
        return next((s for s in self.FALLBACK if getattr(self, s) is not None), None)

    def drop(self, scene: str, why: str) -> None:
        """A scene failed while drawing: draw another in its place from now on."""
        own = "lidar" if scene == "highway" else scene
        self.failed[own] = why
        setattr(self, own, None)

    def close(self) -> None:
        """Free every GL object (the context they were made in current)."""
        for progs in (self.lidar, self.rain, self.soundbar):
            for p in progs or ():
                if p:
                    p.close()
        if self.powder:
            self.powder.close()
        texs = [t for t in (self.tex, self.hist_tex, self.cells_tex) if t]
        if texs:
            GL.glDeleteTextures(texs)
        if self.cells_fbo:
            GL.glDeleteFramebuffers(1, [self.cells_fbo])
        if self.vao:
            GL.glDeleteVertexArrays(1, [self.vao])
        self.lidar = self.rain = self.soundbar = self.powder = None
        self.tex = self.hist_tex = self.cells_tex = self.cells_fbo = self.vao = None

    def _cell_target(self, cw: int, ch: int) -> bool:
        """The texture the glyph scenes' first pass draws into, one texel a glyph cell, made (or
        made again for a new grid) and left bound as the framebuffer; False where it can't be had
        (floats that can't be rendered to: some GLES)."""
        if self.cells_size == (cw, ch):
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.cells_fbo)
            return True
        was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        if self.cells_tex is None:
            self.cells_tex = GL.glGenTextures(1)
            self.cells_fbo = GL.glGenFramebuffers(1)
        GL.glActiveTexture(GL.GL_TEXTURE2)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.cells_tex)
        # 32-bit floats: a glyph's number has to come back exact, and the levels unrounded
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA32F, cw, ch, 0, GL.GL_RGBA, GL.GL_FLOAT, None)
        for k, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST),
                     (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.cells_fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, self.cells_tex, 0)
        if GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) != GL.GL_FRAMEBUFFER_COMPLETE:
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
            self.cells_size = None
            return False
        self.cells_size = (cw, ch)
        return True

    # one frame -----------------------------------------------------------------
    def draw(self, app: "WallApp", scene: str, w: float, h: float, px: float, dim: float) -> None:
        GL.glBindVertexArray(self.vao)
        GL.glDisable(GL.GL_BLEND)
        # start every frame from a known state: the LiDAR pass leaves depth testing on, and after
        # a switch to rain its full-screen pass failed against stale depth in some of GTK's
        # buffers, so the old LiDAR frame flickered through the rain
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_TRUE)
        if scene == "powder":
            if app.powder:
                self.powder.draw(w, h, px, dim, app.clock(), {k: app.col[k] for k in powder.COLOURS},
                                 app.audio_frame, app.powder.view(w / h))
            else:
                GL.glClearColor(*(c * dim for c in app.col["uBg"]), 1.0)
                GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        elif scene in ("rain", "soundbar"):
            self._glyphs(app, scene, w, h, px, dim)
        else:
            self._lidar(app, scene, w, h, px, dim)

    def _colors(self, app: "WallApp", prog: Programs, names) -> None:
        for n in names:
            GL.glUniform3f(prog.u(n), *app.col[n])

    def _audio(self, f: dict, prog: Programs) -> None:
        F = self.floats
        GL.glUniform1fv(prog.u("uBands"), Audio.BINS, F(f["bins"]))
        if "eq" in f:
            GL.glUniform1fv(prog.u("uEq"), Audio.BINS, F(f["eq"]))
            GL.glUniform1fv(prog.u("uPeak"), Audio.BINS, F(f["peak"]))
        if "rlv" in f:
            n = len(f["rlv"])
            GL.glUniform1fv(prog.u("uLv"), n, F(f["rlv"]))
            GL.glUniform1fv(prog.u("uRF"), n, F(f["rflow"]))
            GL.glUniform1fv(prog.u("uPulse"), n, F(f["rpulse"]))
            GL.glUniform1f(prog.u("uSeed"), f["rseed"])
        GL.glUniform1i(prog.u("uHist"), 1)
        GL.glUniform1f(prog.u("uHistHead"), float(f["head"]))
        GL.glUniform1f(prog.u("uMusic"), f["music"])
        GL.glUniform1f(prog.u("uBass"), f["bass"])
        GL.glUniform1f(prog.u("uHigh"), f["high"])
        GL.glUniform4f(prog.u("uKickAge"), *f["ages"])
        GL.glUniform4f(prog.u("uKickAmp"), *f["amps"])

    def _glyphs(self, app: "WallApp", scene: str, w: float, h: float, px: float, dim: float) -> None:
        cells, show = self.rain if scene == "rain" else self.soundbar
        vp = GL.glGetIntegerv(GL.GL_VIEWPORT)

        def per_cell(p: Programs) -> None:          # what a glyph cell's sum needs
            GL.glUniform2f(p.u("uRes"), w, h)       # the screen's, in both passes
            GL.glUniform1f(p.u("uPx"), px)
            GL.glUniform1f(p.u("uTime"), app.clock())
            GL.glUniform1f(p.u("uFlow"), app.flow)
            GL.glUniform1f(p.u("uGlyphs"), float(len(GLYPHS)))
            self._audio(app.audio_frame, p)
        if cells:
            # first the cells, one texel each (the grid is the shaders' own: 22 logical px a
            # row, 0.62 of that a column), then back to GTK's framebuffer for the picture
            target = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
            cw, ch = int(w / (22.0 * px * 0.62)) + 1, int(h / (22.0 * px)) + 1
            if self._cell_target(cw, ch):
                GL.glViewport(0, 0, cw, ch)
                GL.glUseProgram(cells.id)
                per_cell(cells)
                GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, target)
            GL.glViewport(int(vp[0]), int(vp[1]), int(vp[2]), int(vp[3]))
        GL.glUseProgram(show.id)
        if cells:
            GL.glUniform2f(show.u("uRes"), w, h)
            GL.glUniform1f(show.u("uPx"), px)
            GL.glActiveTexture(GL.GL_TEXTURE2)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.cells_tex)
            GL.glUniform1i(show.u("uCells"), 2)
        else:
            per_cell(show)
        GL.glUniform1f(show.u("uDim"), dim)
        GL.glUniform2f(show.u("uGrid"), float(ATLAS_COLS), float(math.ceil(len(GLYPHS) / ATLAS_COLS)))
        self._colors(app, show, ("uBg", "uBg2", "uGlyph", "uHead"))
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glUniform1i(show.u("uAtlas"), 0)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

    def _upload_hist(self, audio: Audio) -> None:
        """Copy the rows the audio history gained since the last frame (one or two at 60 fps, in two
        pieces where its ring wraps; all of it after a gap) instead of the whole 20 KB every frame."""
        n = audio.rows - self.hist_rows if self.hist_rows is not None else audio.HIST
        self.hist_rows = audio.rows
        if n <= 0:
            return
        if n >= audio.HIST:
            spans = [(0, audio.HIST)]
        else:
            first = (audio.head - n + 1) % audio.HIST
            spans = ([(first, n)] if first + n <= audio.HIST
                     else [(first, audio.HIST - first), (0, first + n - audio.HIST)])
        rb = audio.BINS * 2
        for y, k in spans:
            GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, y, audio.BINS, k, GL.GL_RG, GL.GL_UNSIGNED_BYTE,
                               bytes(audio.hist[y * rb:(y + k) * rb]))

    def _lidar(self, app: "WallApp", scene: str, w: float, h: float, px: float, dim: float) -> None:
        F = self.floats
        z0, rep, ez = app.origin(scene)
        eye, rel, r, u, f, th, mvp = app.camera_state(w / h, ez)
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.hist_tex)
        self._upload_hist(app.audio)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        ground, points = self.lidar
        p = ground
        GL.glUseProgram(p.id)
        GL.glUniform3f(p.u("uCam"), *eye)
        GL.glUniform3f(p.u("uCamEgo"), *rel)
        GL.glUniform3f(p.u("uR"), *r)
        GL.glUniform3f(p.u("uU"), *u)
        GL.glUniform3f(p.u("uF"), *f)
        GL.glUniform1f(p.u("uTan"), th)
        GL.glUniform1f(p.u("uAspect"), w / h)
        GL.glUniform1f(p.u("uDim"), dim)
        GL.glUniform1f(p.u("uRange"), RANGE)
        GL.glUniform3f(p.u("uEgo"), EGO_X, 0.0, ez)
        GL.glUniformMatrix4fv(p.u("uMVP"), 1, GL.GL_TRUE, F(mvp))
        self._colors(app, p, ("uBg", "uBg2", "uGrid", "uGrid2", "uBody", "uBody2", "uAcc"))
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
        GL.glDepthFunc(GL.GL_ALWAYS)        # the full-screen pass always writes: far, or the car's depth
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glDepthFunc(GL.GL_LESS)          # points behind the car fail; points don't write depth
        GL.glDepthMask(GL.GL_FALSE)

        p = points
        GL.glUseProgram(p.id)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glUniformMatrix4fv(p.u("uMVP"), 1, GL.GL_TRUE, F(mvp))
        GL.glUniform3f(p.u("uSensor"), EGO_X, 1.72, ez + 0.1)
        GL.glUniform1f(p.u("uTime"), app.clock())
        GL.glUniform1f(p.u("uSweep"), app.sweep)
        GL.glUniform1f(p.u("uPx"), px)
        GL.glUniform1f(p.u("uRange"), RANGE)
        GL.glUniform1f(p.u("uLeadZ"), app.lead(ez))
        GL.glUniform1f(p.u("uRep"), rep)
        GL.glUniform1fv(p.u("uOff"), 1 + len(LANES), F(app.traffic(z0)))
        GL.glUniform1i(p.u("uScene"), 1 if scene == "highway" else 0)
        GL.glUniform1f(p.u("uDim"), dim)
        GL.glUniform3fv(p.u("uCmap"), 16, F([c for rgb in app.cmap for c in rgb]))
        self._audio(app.audio_frame, p)
        GL.glDrawArrays(GL.GL_POINTS, 0, RINGS * AZIMUTHS)
        GL.glDisable(GL.GL_BLEND)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDisable(GL.GL_DEPTH_TEST)


class WallArea(Gtk.GLArea):
    """One screen's wallpaper: draws the app's scene (Scenes) at the screen's own rate and dim."""

    def __init__(self, app: "WallApp", monitor, gles: bool = False):
        super().__init__()
        self.app = app
        self.monitor = monitor
        self.gles = gles                    # made on GLES, desktop GL having failed here (see on_realize)
        self.connector = monitor.get_connector() if monitor is not None else None   # Hyprland's name for it
        self.gl: Scenes | None = None
        self.state = "new"                  # "ok" once realized with something to draw, "failed" if not
        self.holder: NativePixels | None = None
        self.labels: tuple[Gtk.Label, Gtk.Label] | None = None     # the corner tag's key and value
        self.dim = app.dim_goal(self)
        self.next_due = 0.0                 # when its next frame is due (at its own rate, see WallApp._tick)
        self.frames = 0
        self.said: set[str] = set()         # what it has logged (each once)
        self.set_has_depth_buffer(True)
        self.set_has_stencil_buffer(False)
        self.set_auto_render(False)
        self.connect("realize", self.on_realize)
        self.connect("unrealize", self.on_unrealize)
        self.connect("render", self.on_render)

    def _say(self, msg: str) -> None:
        if msg not in self.said:
            self.said.add(msg)
            print(f"wall: {msg}", file=sys.stderr, flush=True)

    def on_realize(self, _area) -> None:
        self.make_current()
        err = self.get_error()
        if err:
            self._say(f"{'GLES' if self.gles else 'GL'} context error: {getattr(err, 'message', err)}")
            if not self.gles:                           # a driver with GLES only: this screen again on that
                GLib.idle_add(self.app.retry_gles, self)
                return
            self.state = "failed"
            self.app.area_ready()
            return
        ctx = self.get_context()
        gles = ctx.get_use_es() if ctx else False
        major, minor = ctx.get_version() if ctx else (0, 0)
        self._say(f"{'OpenGL ES' if gles else 'OpenGL'} {major}.{minor}")
        header = ("#version 300 es\nprecision highp float;\nprecision highp int;\nprecision highp sampler2D;\n"
                  if gles else "#version 330 core\n")
        try:
            self.gl = Scenes(header, gles, self.app.atlas)
        except Exception as e:  # noqa: BLE001
            self._say(f"GL setup failed: {e}")
            self.gl = None
        self.state = "ok" if self.gl and self.gl.ready() else "failed"
        self.app.area_ready()

    def on_unrealize(self, _area) -> None:
        """Free this window's GL objects in its own context: GTK 4's contexts share with the display's,
        so they would outlive the window (a set per dock and undock)."""
        if self.gl is None:
            return
        self.make_current()
        if self.get_error() is None:
            try:
                self.gl.close()
            except Exception as e:  # noqa: BLE001
                self._say(f"GL clean-up failed: {e}")
        self.gl = None

    def _clear(self, dim: float) -> None:
        GL.glClearColor(*(c * dim for c in self.app.col["uBg"]), 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)

    def _buffer_scale(self, w: float) -> None:
        """GTK sizes a GLArea's framebuffer by its whole-number scale (NativePixels counts on it). Should
        a GTK size it by another, the scale measured here takes over, rather than the wallpaper being
        drawn at 62% and stretched."""
        lw = self.get_width()
        if lw <= 0 or self.holder is None:
            return
        measured = w / lw
        if abs(measured - self.holder.buffer_scale()) > 0.02:
            self._say(f"GTK draws this GL area at {measured:g}x, not {self.holder.buffer_scale():g}x: following it")
            self.holder.buf_scale = measured
            self.holder.queue_allocate()

    def on_render(self, _area, _ctx) -> bool:
        a = self.app
        vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
        w, h = float(vp[2]), float(vp[3])
        # screen pixels per logical pixel (1.25 here): sizes in the shaders are logical, as GTK's are
        native = self.get_native()
        native_w = native.get_width() if native else 0
        px = w / native_w if native_w > 0 else float(self.get_scale_factor())
        if (w, h) != getattr(self, "vp_seen", None):         # in the log: the pixels drawn every frame
            self.vp_seen = (w, h)
            print(f"wall: drawing {w:.0f}×{h:.0f} px ({px:g} a logical px; surface scale "
                  f"{native.get_surface().get_scale():g})", file=sys.stderr, flush=True)
        self._buffer_scale(w)
        dim = self.dim * a.fade
        scene = self.gl.pick(a.scene) if self.gl else None
        if scene is None:
            self._clear(dim)
        else:
            try:
                self.gl.draw(a, scene, w, h, px, dim)
            except Exception as e:  # noqa: BLE001  (logged once; another scene from the next frame)
                self._say(f"drawing {scene} failed, drawing another: {e}")
                self.gl.drop(scene, str(e))
                self._clear(dim)
                if not self.gl.ready():
                    self.state = "failed"
                    a.area_ready()
        self.frames += 1
        if a.args.snapshot and self.frames >= 2:
            iw, ih = int(w), int(h)
            pxl = GL.glReadPixels(0, 0, iw, ih, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)
            from PIL import Image
            Image.frombytes("RGBA", (iw, ih), pxl).transpose(Image.FLIP_TOP_BOTTOM).convert("RGB").save(a.args.snapshot)
            print("snapshot", a.args.snapshot, iw, ih)
            GLib.idle_add(a.quit)
        return True


# ════════════════════════════════════════════════════════════════════ app
class WallApp(Gtk.Application):
    COLOR_KEYS = ("uBg", "uBg2", "uGrid", "uGrid2", "uBody", "uBody2", "uAcc", "uGlyph", "uHead",
                  *(k for k in powder.COLOURS if k not in ("uBg", "uBg2", "uAcc", "uHead")))
    NOTHING = {"full": False, "veiled": False, "glass": False, "special": False, "off": False}

    def __init__(self, args):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.args = args
        self.atlas = build_atlas()
        self.areas: list[WallArea] = []
        self.windows: list[Gtk.Window] = []
        self.monitors = None
        self.rebuild_src = 0
        self.t = args.time if args.time is not None else 0.0
        self.t0 = 0.0                       # the shaders' clock counts from here (clock, _rewind)
        self.ego_z = self.t * 9.0
        self.speed = 9.0
        self.sweep = (self.t * 2.2) % math.tau
        self.flow = self.t * 9.0
        # performance mode holds a dimmed still, from the start too (a wall started or restarted
        # during a game must not play behind it until the mode is toggled)
        self.paused = not args.snapshot and bool(load_json(STATE).get("perf"))
        self.lock_file = False              # widgets/lock is up (its supervisor's PID file, see _watch_lock)
        self.lock_hint = False              # logind's LockedHint (a locker that sets it)
        self.locked = False
        self.broken = False                 # no screen can draw anything (area_ready)
        self.on_battery = False
        self.mons: dict[str, dict] = {}     # what each monitor shows, by Hyprland's name (_windows_now)
        self.whole = dict(self.NOTHING)     # the same over every monitor (a window with no monitor)
        self.all_full = False
        self.fps_seen = 0.0
        self.label_s = 0                                # the second the status line was last written in
        self.due = 0.0                      # when the next frame is due (an even cadence, see _tick)
        self.gen = 0                        # the live frame chain: a new _schedule() ends the old one
        self.ticking = False                # a frame chain is running
        self.next_scene: str | None = None  # being faded to (FADE)
        self.fade = 1.0
        self.kick = threading.Event()       # wakes the environment thread
        self.audio = Audio(enabled=not args.no_audio and not args.snapshot)
        self.audio_frame = self.audio.frame(time.monotonic())
        self.powder: powder.Powder | None = None      # the run, made when the scene is first shown
        self.css = Gtk.CssProvider()
        self._enter(self.reload())
        self.col = dict(self.col_target)
        self.cmap = list(self.cmap_target)
        self.easing = False
        self.last = time.monotonic()
        self.connect("activate", self.on_activate)

    # palette / state ---------------------------------------------------------
    def reload(self) -> str:
        """The palette's mode: the colours to ease to and the tag's style. Returns the scene asked for."""
        pal = load_palette(Path(self.args.palette))
        st = load_json(STATE)
        mode = self.args.mode or st.get("mode") or pal.get("mode") or "orange"
        m = pal["modes"].get(mode) or pal["modes"].get("orange") or next(iter(pal["modes"].values()))
        self.col_target = {
            "uBg": hex3(m["n1"]), "uBg2": hex3(m["n2"]), "uGrid": hex3(m["n4"]), "uGrid2": hex3(m["n6"]),
            "uBody": hex3(m["n2"]), "uBody2": hex3(m["n7"]), "uAcc": hex3(m["a9"]),
            "uGlyph": hex3(m["n9"]), "uHead": hex3(m["a11"]),
            **{k: hex3(m[v]) for k, v in powder.COLOURS.items()},
        }
        self.cmap_target = [hex3(c) for c in m["cmap"]]
        self.easing = True
        fonts = pal.get("fonts", {})
        css = f"""
        .wall-tag {{ margin: 0 0 34px 34px; }}
        .wall-tag label {{ font-family: "{fonts.get('display', 'sans')}"; font-size: 12.5px; letter-spacing: 1.5px;
                          color: {m['fg_dim']}; }}
        .wall-tag .key {{ color: {m['on_primary']}; font-weight: 600; padding: 1px 16px 1px 9px;
                         background-image: linear-gradient(110deg, {m['primary']} 82%, transparent 82%); }}
        .wall-tag .val {{ padding-left: 8px; }}
        .wall-tag .dim {{ color: {m['fg_dim']}; }}
        """
        try:
            self.css.load_from_string(css)
        except AttributeError:
            self.css.load_from_data(css, -1)
        scene = self.args.scene or st.get("wall", "lidar")
        return scene if scene in SCENES else "lidar"

    def _enter(self, scene: str) -> None:
        self.scene = scene
        if scene == "powder" and self.powder is None:
            self.powder = powder.Powder(t=self.t)
            if self.args.snapshot:                       # a deterministic frame: ride there in silence
                quiet = Audio(enabled=False).frame(0.0)
                for _ in range(int(self.t * 60)):
                    self.powder.step(1 / 60, quiet, 0.0, 1.6)
        self._update_labels()

    def _switch(self, scene: str) -> None:
        """Show another scene, at once: the new one starts on the next frame, its clocks from zero
        (a cut, not a fade, by choice)."""
        self.next_scene = None
        self.fade = 1.0
        if scene != self.scene:
            self._enter(scene)
            self._rewind()

    def _snap_colours(self) -> None:
        self.col = dict(self.col_target)
        self.cmap = list(self.cmap_target)
        self.easing = False

    # windows ---------------------------------------------------------------
    def on_activate(self, _app) -> None:
        display = Gdk.Display.get_default()
        Gtk.StyleContext.add_provider_for_display(display, self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        if self.args.window or self.args.snapshot or LayerShell is None or not LayerShell.is_supported():
            if not (self.args.window or self.args.snapshot):
                print("wall: layer-shell unavailable, opening a normal window", file=sys.stderr)
            self._make_window(None)
        else:
            self.monitors = display.get_monitors()
            for i in range(self.monitors.get_n_items()):
                self._make_window(self.monitors.get_item(i))
            self.monitors.connect("items-changed", self._monitors_changed)
        self.hold()
        if not self.args.snapshot:
            RUN.mkdir(parents=True, exist_ok=True)
            tmp = RUN / f".wall.pid.{os.getpid()}"
            tmp.write_text(str(os.getpid()))
            os.replace(tmp, RUN / "wall.pid")
            unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self._sig_pause)
            unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, self._sig_reload)
            unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._sig_quit)
            unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, self._sig_quit)
            self._watch_lock()
            self._watch_players()
            threading.Thread(target=self._watch_environment, daemon=True).start()
        self._audio_state()
        self._schedule()

    def _make_window(self, monitor, gles: bool = False) -> None:
        win = Gtk.Window(application=self)
        win.set_title("digitalis-wall")
        win.set_decorated(False)
        if monitor is not None:
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, "digitalis-wall")
            LayerShell.set_layer(win, LayerShell.Layer.BACKGROUND)
            LayerShell.set_monitor(win, monitor)
            for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
                LayerShell.set_anchor(win, edge, True)
            LayerShell.set_exclusive_zone(win, -1)
            LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)
        else:
            w, h = (int(x) for x in self.args.size.split("x"))
            win.set_default_size(w, h)
        area = WallArea(self, monitor, gles)
        try:
            # Desktop GL, and GLES only where that can't be had (retry_gles). Allowed both, GTK takes
            # GLES here, and in its GLES context PyOpenGL's desktop entry points refuse every texture
            # upload (GL_INVALID_ENUM): the shaders have both headers, the bindings don't.
            area.set_allowed_apis(Gdk.GLAPI.GLES if gles else Gdk.GLAPI.GL)
        except AttributeError:
            pass
        overlay = Gtk.Overlay()
        area.holder = NativePixels(area)
        overlay.set_child(area.holder)
        if not self.args.snapshot and not self.args.no_tag:
            tag = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            tag.add_css_class("wall-tag")
            tag.set_halign(Gtk.Align.START)
            tag.set_valign(Gtk.Align.END)
            tag.set_can_target(False)
            key, val = Gtk.Label(), Gtk.Label()
            key.add_css_class("key")
            val.add_css_class("val")
            tag.append(key)
            tag.append(val)
            overlay.add_overlay(tag)
            area.labels = (key, val)
        win.set_child(overlay)
        if monitor is not None:
            # never under the pointer (it takes no input): Hyprland, opening a special workspace with
            # nothing on it (an empty scratchpad, the drop-down while its terminal starts) or closing
            # one over an empty desktop, lets go of the keyboard only when the pointer is over no
            # surface at all. With the wallpaper there to find, the window behind kept the keys.
            win.connect("realize", self._no_input)
        win.present()
        self.areas.append(area)
        self.windows.append(win)
        self._update_labels()

    @staticmethod
    def _no_input(win) -> None:
        import cairo
        gi.require_foreign("cairo")
        win.get_surface().set_input_region(cairo.Region())

    def _monitors_changed(self, *_) -> None:
        """Monitors came or went: once they have settled (a dock reports a removal, then an addition),
        _rebuild, once."""
        if self.rebuild_src:
            GLib.source_remove(self.rebuild_src)
        self.rebuild_src = GLib.timeout_add(800, self._rebuild)

    def _rebuild(self) -> bool:
        """Close the windows of monitors that went, open windows on those that came; the rest play on."""
        self.rebuild_src = 0
        monitors = [self.monitors.get_item(i) for i in range(self.monitors.get_n_items())]
        for win, area in list(zip(self.windows, self.areas, strict=True)):
            if not any(area.monitor is m for m in monitors) or not area.monitor.is_valid():
                self.windows.remove(win)
                self.areas.remove(area)
                win.destroy()                           # (its GL objects go in the area's unrealize)
        for m in monitors:
            if not any(a.monitor is m for a in self.areas):
                self._make_window(m)
        self.area_ready()
        self.kick.set()                                 # what each one shows, now
        return False

    def retry_gles(self, area: WallArea) -> bool:
        """Desktop GL couldn't be had for this screen: its window again, on GLES."""
        if area in self.areas:
            i = self.areas.index(area)
            self.areas.pop(i)
            self.windows.pop(i).destroy()
            self._make_window(area.monitor, gles=True)
        return False

    def area_ready(self) -> None:
        """A window has realized (or lost its last scene): when no window can draw anything at all, the
        wall rests (no frames, no cava) on the palette's background."""
        broken = bool(self.areas) and all(a.state == "failed" for a in self.areas)
        if broken != self.broken:
            self.broken = broken
            if broken:
                print("wall: nothing can be drawn here: resting on the background", file=sys.stderr, flush=True)
            for a in self.areas:
                a.queue_render()
            self._audio_state()
            self._rate_changed()

    def _update_labels(self) -> bool:
        if self.scene == "powder" and self.powder:
            pw = self.powder
            key = "TRACK"
            val = (f"rider_01  ·  {math.hypot(pw.vx, pw.vy) * 3.6:3.0f} km/h  ·  "
                   f"{'airborne' if pw.air else f'air {pw.last_air:.1f} s'}  ·  {self.fps_seen:2.0f} fps")
            if self.audio_frame["music"] > 0.5:
                val += "  ·  /audio/spectrum  20 bands"
        elif self.scene in ("rain", "soundbar"):
            key, val = "STREAM", f"/dev/tty0   {self.fps_seen:4.0f} fps"
            if self.audio_frame["music"] > 0.5:
                val += f"   ·   /audio/spectrum  {Audio.BINS // 2 if self.scene == 'rain' else Audio.BINS} bands"
        else:
            key = "LIDAR_TOP"
            val = (f"PointCloud2  ·  {RINGS * AZIMUTHS:,} rays  ·  {self.speed:4.1f} m/s  ·  "
                   f"{self.fps_seen:2.0f} fps  ·  frame map").replace(",", " ")
            if self.audio_frame["music"] > 0.5:
                val += f"  ·  /audio/spectrum  {Audio.BINS} bins"
        for a in self.areas:
            if a.labels:
                a.labels[0].set_text(key)
                a.labels[1].set_text(val)
        return True

    # the LiDAR's world -----------------------------------------------------
    def origin(self, scene: str) -> tuple[float, float, float]:
        """The origin the LiDAR scene is drawn from (see PERIOD): its distance, its count of periods
        wrapped at REPS, and the car's distance from it."""
        p = PERIOD["highway" if scene == "highway" else "lidar"]
        n = math.floor(self.ego_z / p)
        return n * p, float(n % REPS), self.ego_z - n * p

    def lead(self, ez: float) -> float:
        """The car ahead in town, from the origin."""
        return ez + 17.0 + 4.0 * math.sin(self.t * 0.09)

    def traffic(self, z0: float) -> list[float]:
        """Each lane's offset from the origin z0 (town's oncoming lane, then LANES), in doubles, wrapped
        after SLOTS vehicles: the shader numbers its slots from these, so no car jumps when they wrap."""
        t = self.t
        offs = [(z0 + t * ONCOMING[0]) % (ONCOMING[1] * SLOTS)]
        offs += [(t * speed + seed * 97.0 - z0) % (gap * SLOTS) for _x, speed, gap, seed, _tr in LANES]
        return offs

    def camera_state(self, aspect: float, ez: float):
        """The camera for the car at ez from the origin: eye, eye seen from the car, the ray-cast basis
        and the points' view-projection."""
        t = self.t
        target = (EGO_X + 1.5 * math.sin(t * 0.017), 1.2, ez + 11.0)
        yaw = math.pi - 0.16 + 0.30 * math.sin(t * 0.021)
        pitch = 0.33 + 0.05 * math.sin(t * 0.013 + 1.0)
        dist = 30.0 + 3.0 * math.sin(t * 0.011 + 2.0)
        eye = (target[0] + dist * math.sin(yaw) * math.cos(pitch),
               target[1] + dist * math.sin(pitch),
               target[2] + dist * math.cos(yaw) * math.cos(pitch))
        r, u, f, th, mvp = camera(eye, target, aspect, FOV)
        return eye, (eye[0] - EGO_X, eye[1], eye[2] - ez), r, u, f, th, mvp

    # the shaders' clocks ---------------------------------------------------
    def clock(self) -> float:
        return self.t - self.t0

    def _rewind(self) -> None:
        """The shaders' clocks from zero (CLOCK_LIMITS): their time, the glyph rain's fall, the rain's
        own. Where nobody sees it: the screen locked or off, a scene swap faded out."""
        self.t0 = self.t
        self.flow = 0.0
        self.audio.rewind()

    def _clocks_due(self) -> None:
        """Never hidden for hours, the clocks start again anyway: the LiDAR's at once (they only
        re-roll its sparkle), the others behind a short fade (FADE)."""
        if (self.clock() < CLOCK_LIMITS["time"] and self.flow < CLOCK_LIMITS["flow"]
                and max(self.audio.rflow) < CLOCK_LIMITS["flow"] and self.audio.rseed < CLOCK_LIMITS["seed"]):
            return
        if self.scene in ("lidar", "highway"):
            self._rewind()
        elif self.next_scene is None:
            self.next_scene = self.scene                # out, start again (_fade_step), in

    # timing ----------------------------------------------------------------
    def hidden(self) -> bool:
        """Nobody can see the wallpaper: the session is locked, or every screen is off."""
        return self.locked or (bool(self.mons) and all(m["off"] for m in self.mons.values()))

    def mon_state(self, area: WallArea) -> dict:
        return self.mons.get(area.connector) or self.whole if area.connector else self.whole

    def dim_goal(self, area: WallArea) -> float:
        # an open scratchpad or drop-down dims what is behind it on its screen, this too (the bar it
        # doesn't: hyprland.conf decoration, no dim_special), as Hyprland's dim did, in about the same time
        return (0.4 if self.paused else 1.0) * (0.5 if self.mon_state(area)["special"] else 1.0)

    def settling(self) -> bool:
        """Something is still easing to where it is going: colours, a fade, a screen's dim."""
        return (self.easing or self.next_scene is not None or self.fade < 1.0
                or any(a.dim != self.dim_goal(a) for a in self.areas))

    def base_fps(self) -> float:
        if self.audio.playing(time.monotonic()):         # music: smooth pulses (battery keeps the normal rate)
            return self.args.fps if self.on_battery else self.args.fps_audio
        return self.args.fps_battery if self.on_battery else self.args.fps

    def area_fps(self, area: WallArea) -> float:
        """The rate one screen's wallpaper wants, from what is on that screen."""
        st = self.mon_state(area)
        if st["off"]:
            return 0.0
        if st["full"]:
            return 2.0
        if st["glass"]:                     # a few seconds, the wallpaper its whole backdrop: on battery too
            return min(self.args.fps, self.args.fps_veiled)
        fps = self.base_fps()
        # Under windows the wallpaper shows through glass, blurred, and in the gaps, and there every
        # frame costs the most: Hyprland blurs the whole screen again for each one (its cache of the
        # blur behind tiled windows lasts until the wallpaper next changes), so the blur runs at this
        # rate too. Music's 60 fps is for the wallpaper in open view.
        return min(fps, self.args.fps_veiled) if st["veiled"] else fps

    def area_rate(self, area: WallArea) -> float:
        """The rate a screen is drawn at now: its own; while the pause settles, the settling rate."""
        if self.args.snapshot:
            return 30.0
        if self.mon_state(area)["off"]:
            return 0.0
        return self.fps() if self.paused else self.area_fps(area)

    def fps(self) -> float:
        """The frame chain's rate: the fastest any screen wants; none while nobody can see it or nothing
        can be drawn; paused, only until its dim and colours have settled."""
        if self.args.snapshot:
            return 30
        if self.broken or self.hidden():
            return 0
        if self.paused:
            return min(self.args.fps, 30) if self.settling() else 0
        return max((self.area_fps(a) for a in self.areas), default=self.base_fps())

    def _schedule(self) -> None:
        self.gen += 1                       # (pause + resume before the old chain noticed: two chains)
        fps = self.fps()
        self.ticking = fps > 0
        if fps > 0:
            self.due = time.monotonic() + 1.0 / fps
            self._arm(fps)
        elif self.hidden():
            if self.next_scene is not None:             # a fade nobody will see: done
                self._enter(self.next_scene)
                self.next_scene = None
            self.fade = 1.0
            if not self.paused:                         # (a paused still is shown again as it was)
                self._rewind()

    def _arm(self, fps: float) -> None:
        GLib.timeout_add(max(0, round((self.due - time.monotonic()) * 1000)), self._tick, (fps, self.gen))

    def _advance(self, dt: float, now: float) -> None:
        """The world moves on by dt."""
        e = self.audio.step(dt)
        self.audio_frame = self.audio.frame(now, dt)
        self.t += dt
        # the music drives the speed: 8-15 m/s in town, 30-48 m/s on the highway (faster than its traffic)
        self.speed = 30.0 + 18.0 * e if self.scene == "highway" else 8.0 + 7.0 * e
        self.ego_z += dt * self.speed
        self.sweep = (self.sweep + dt * (2.2 + 2.0 * e)) % math.tau
        self.flow += dt * 9.0 * (1.0 + 0.8 * e)
        if self.scene == "powder" and self.powder:
            aw = self.areas[0] if self.areas else None
            aspect = aw.get_width() / aw.get_height() if aw and aw.get_height() > 0 else 1.6
            self.powder.step(dt, self.audio_frame, e, aspect)
        self._clocks_due()

    def _fade_step(self, dt: float) -> None:
        if self.next_scene is not None:
            self.fade = max(0.0, self.fade - dt / FADE)
            if self.fade <= 0.0:
                scene, self.next_scene = self.next_scene, None
                self._enter(scene)
                self._rewind()                          # (faded out: nobody sees the clocks start again)
        elif self.fade < 1.0:
            self.fade = min(1.0, self.fade + dt / FADE)

    def _ease(self, dt: float) -> None:
        """Colours toward the mode's (a crossfade of about a second, then left alone), each screen's dim
        toward its goal."""
        if self.easing:
            k = 1 - math.exp(-dt * 2.5)

            def toward(c, g):
                return tuple(a + (b - a) * k for a, b in zip(c, g, strict=True))
            pairs = [(self.col[n], self.col_target[n]) for n in self.COLOR_KEYS]
            pairs += list(zip(self.cmap, self.cmap_target, strict=True))
            self.col = {n: toward(self.col[n], self.col_target[n]) for n in self.COLOR_KEYS}
            self.cmap = [toward(c, g) for c, g in zip(self.cmap, self.cmap_target, strict=True)]
            if max(abs(b - a) for c, g in pairs for a, b in zip(c, g, strict=True)) * (1 - k) < 1 / 512:
                self._snap_colours()
        k = 1 - math.exp(-dt * 8.0)
        for a in self.areas:
            goal = self.dim_goal(a)
            a.dim += (goal - a.dim) * k
            if abs(goal - a.dim) < 0.004:
                a.dim = goal

    def _tick(self, sched) -> bool:
        """One frame. Frames are due at an even 1/fps cadence kept against the clock (a plain
        int(1000 / fps) ms timer ran at 16 ms + its dispatch delay for 60 fps, so at 240 Hz frames
        fell 3 or 4 refreshes apart, unevenly: a hitch in the motion). Each screen is drawn at its
        own rate (area_rate) on the ticks of the fastest."""
        fps_at_schedule, gen = sched
        if gen != self.gen:
            return False
        now = time.monotonic()
        dt = min(0.25, now - self.last)
        self.last = now
        if dt > 0:
            self.fps_seen += (1.0 / dt - self.fps_seen) * 0.1
        if not self.args.snapshot:
            self.audio.paced(self.all_full and not self.paused, now)
            if not self.paused:
                self._advance(dt, now)
        self._fade_step(dt)
        self._ease(dt)
        if int(now) != self.label_s and not self.args.snapshot:
            # the status line, once a second, with a frame: on a timer of its own a changed word
            # was one more commit of the whole surface, and one more blur for Hyprland to redo
            self.label_s = int(now)
            self._update_labels()
        for a in self.areas:
            rate = self.area_rate(a)
            if rate > 0 and now + 0.5 / fps_at_schedule >= a.next_due:
                a.next_due = max(a.next_due + 1.0 / rate, now)
                a.queue_render()
        if self.fps() != fps_at_schedule:
            self._schedule()
            return False
        self.due += 1.0 / fps_at_schedule
        if self.due < now:                  # fell behind (a stall): start the cadence again from here
            self.due = now + 1.0 / fps_at_schedule
        self._arm(fps_at_schedule)
        return False

    def _rate_changed(self) -> bool:
        """The next frame at the new rate now: leaving a fullscreen game, the old chain would wait
        out its 0.5 s idle frame first. The clock restarts from here, so the motion goes on from
        where it was instead of jumping by the idle gap."""
        if self.args.snapshot:
            return False
        self.last = time.monotonic()
        self._schedule()
        return False

    def _audio_state(self) -> None:
        """cava runs only while the wallpaper plays where it can be seen."""
        self.audio.hold(self.paused or self.hidden() or self.broken)

    # environment -----------------------------------------------------------
    # Hyprland events after which a fullscreen window may have come or gone from view
    FS_EVENTS = {"workspace", "workspacev2", "focusedmon", "focusedmonv2", "fullscreen", "openwindow",
                 "closewindow", "movewindow", "movewindowv2", "changefloatingmode", "activespecial",
                 "activespecialv2", "monitoradded", "monitoraddedv2", "monitorremoved", "monitorremovedv2"}

    def _hypr_dir(self) -> Path | None:
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        return (Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig) if sig else None

    VEIL = 0.75                             # of a screen under windows: veiled
    # Fullscreen windows that are a sheet of clear glass over the wallpaper, by class: the start-up
    # sequence (digitalis bootseq; fullscreen, unblurred, by its rule in hypr/rules.conf). Counted
    # as fullscreen it left the rain at 2 fps behind its own text.
    SHOWS_WALL = frozenset({"digitalis.boot"})
    # Windows the wallpaper shows through, by class: the terminals, glass at [term]'s opacity 0.60
    # (palette/spec.toml; the classes as widgets/common/tabs.py's TERM, and Terminator). Fullscreen,
    # such a window is still a window over the wallpaper, not a game or a film in front of it:
    # counted as fullscreen it left the rain crawling at 2 fps behind the text.
    SEE_THROUGH = re.compile(r".*ghostty.*|kitty|[Tt]erminator|digitalis\..*")

    @staticmethod
    def _covered(mon: dict, wins: list[dict]) -> float:
        """How much of a monitor its windows cover, 0-1, counted on a 32 x 20 grid (they overlap)."""
        scale = mon.get("scale") or 1
        w, h = mon["width"] / scale, mon["height"] / scale
        if int(mon.get("transform") or 0) % 2:
            w, h = h, w
        cells = set()
        for k in wins:
            x0, y0 = (k["at"][0] - mon["x"]) / w * 32, (k["at"][1] - mon["y"]) / h * 20
            x1, y1 = x0 + k["size"][0] / w * 32, y0 + k["size"][1] / h * 20
            cells.update((x, y) for x in range(max(0, round(x0)), min(32, round(x1)))
                         for y in range(max(0, round(y0)), min(20, round(y1))))
        return len(cells) / 640

    def _windows_now(self) -> dict[str, dict]:
        """What each monitor shows, by Hyprland's name for it (GDK's connector). full: a real fullscreen
        window (a game, a video) is on it, so the wallpaper there is hidden and idles. A maximized window
        doesn't count (Hyprland's hasfullscreen counts it): the gaps and translucent windows still show
        the wallpaper, and at 2 fps it visibly crawled. Nor does a see-through one (a terminal) or a
        SHOWS_WALL window. veiled: windows cover most of it. glass: a SHOWS_WALL window is in view.
        special: a scratchpad or drop-down is open on it. off: its screen is off (DPMS)."""
        d = self._hypr_dir()
        if d is None:
            return {}
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1)
            s.connect(str(d / ".socket.sock"))
            s.sendall(b"[[BATCH]]j/monitors;j/clients")
            data = b""
            while chunk := s.recv(65536):
                data += chunk
        dec, txt, i, out = json.JSONDecoder(), data.decode(errors="replace"), 0, []
        while len(out) < 2:
            while i < len(txt) and txt[i].isspace():
                i += 1
            obj, i = dec.raw_decode(txt, i)
            out.append(obj)
        mons, clients = out
        clients = [k for k in clients if k.get("mapped", True) and not k.get("hidden")]
        glass = {k["workspace"]["id"] for k in clients if k.get("class") in self.SHOWS_WALL}
        full = {k["workspace"]["id"] for k in clients
                if int(k.get("fullscreen") or 0) >= 2 and k.get("class") not in self.SHOWS_WALL
                and not self.SEE_THROUGH.fullmatch(k.get("class") or "")}
        shown = {}
        for m in mons:
            special = (m.get("specialWorkspace") or {}).get("id") or None
            ws = {m["activeWorkspace"]["id"], special}
            mine = [k for k in clients if k["workspace"]["id"] in ws and k.get("monitor") == m["id"]]
            shown[m["name"]] = {"full": bool(ws & full), "veiled": self._covered(m, mine) >= self.VEIL,
                                "glass": bool(ws & glass) and not ws & full, "special": bool(special),
                                "off": not m.get("dpmsStatus", True)}
        return shown

    def _environment(self) -> dict:
        """AC or battery and what each monitor shows. Read on a thread (this ran hyprctl, a fork + exec,
        on the thread that draws every frame)."""
        env = {"battery": False, "mons": {}}
        try:
            env["battery"] = hw.on_battery()
        except OSError:
            pass
        try:
            env["mons"] = self._windows_now()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            pass
        return env

    def _apply_env(self, env: dict) -> bool:
        """On GTK's thread: a change of rate takes effect at once."""
        before, was_hidden = self.fps(), self.hidden()
        self.on_battery = env["battery"]
        self.mons = env["mons"]
        ms = list(self.mons.values())
        self.all_full = bool(ms) and all(m["full"] for m in ms)
        self.whole = {"full": self.all_full, "veiled": bool(ms) and all(m["veiled"] for m in ms),
                      "glass": any(m["glass"] for m in ms), "special": any(m["special"] for m in ms),
                      "off": bool(ms) and all(m["off"] for m in ms)}
        self.lock_file = self._lock_running()           # (a lock that crashed leaves its PID file)
        self._lock_changed()
        if self.fps() != before or self.hidden() != was_hidden:
            self._audio_state()
            self._rate_changed()
        return False

    def _watch_environment(self) -> None:
        """Re-read on Hyprland's events (a workspace switch, a window going fullscreen or away), and
        every 2 s regardless (AC, a screen turned off: Hyprland's events say nothing of DPMS; a missed
        event). In performance mode only on events: nothing is drawn until it ends."""
        def listen() -> None:
            while True:
                d = self._hypr_dir()
                try:
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                        s.connect(str(d / ".socket2.sock"))
                        buf = b""
                        while chunk := s.recv(4096):
                            buf += chunk
                            *lines, buf = buf.split(b"\n")
                            if any(ln.split(b">>", 1)[0].decode(errors="replace") in self.FS_EVENTS for ln in lines):
                                self.kick.set()
                except (OSError, TypeError):
                    pass
                time.sleep(2)                   # Hyprland restarting, or no Hyprland: try again

        if self._hypr_dir() is not None:
            threading.Thread(target=listen, daemon=True).start()
        while True:
            GLib.idle_add(self._apply_env, self._environment())
            self.kick.wait(None if self.paused else 2.0)
            self.kick.clear()

    # the lock ----------------------------------------------------------------
    def _watch_lock(self) -> None:
        """Rest while the session is locked: Hyprland goes on asking a covered wallpaper for frames under
        the lock screen (only DPMS stops that). widgets/lock's supervisor (`digitalis lock`) holds
        RUN/lock.pid for as long as the lock is up, watched here (inotify, no polling); logind's
        LockedHint, a property signal, covers any locker that sets it."""
        self.lock_file = self._lock_running()
        try:
            self.lock_mon = Gio.File.new_for_path(str(RUN / "lock.pid")).monitor_file(Gio.FileMonitorFlags.NONE, None)
            self.lock_mon.connect("changed", self._on_lock_file)
        except GLib.Error as e:
            print(f"wall: can't watch the lock ({e.message}): seen every 2 s", file=sys.stderr)
        Gio.bus_get(Gio.BusType.SYSTEM, None, self._on_system_bus)
        self._lock_changed()

    @staticmethod
    def _lock_running() -> bool:
        """Is widgets/lock up? Its supervisor's PID file, and that PID really being `digitalis lock` (a
        file left by a crash, or its number handed to another process, is no lock)."""
        try:
            pid = int((RUN / "lock.pid").read_text())
            argv = [a.decode(errors="ignore") for a in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if a]
        except (OSError, ValueError):
            return False
        return any(Path(a).name == "digitalis" and argv[i + 1:i + 2] == ["lock"] for i, a in enumerate(argv))

    def _on_lock_file(self, *_) -> None:
        self.lock_file = self._lock_running()
        self._lock_changed()

    def _lock_changed(self) -> None:
        locked = self.lock_file or self.lock_hint
        if locked != self.locked:
            self.locked = locked
            print(f"wall: {'locked: resting' if locked else 'unlocked'}", file=sys.stderr, flush=True)
            self._audio_state()
            self._rate_changed()

    def _on_system_bus(self, _src, res) -> None:
        try:
            self.system_bus = Gio.bus_get_finish(res)
        except GLib.Error:
            return                                      # no system bus: the PID file alone
        self.system_bus.call("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                             "GetSession", GLib.Variant("(s)", ("auto",)), GLib.VariantType("(o)"),
                             Gio.DBusCallFlags.NONE, 5000, None, self._on_session)

    def _on_session(self, bus, res) -> None:
        try:
            self.session_path = bus.call_finish(res).unpack()[0]
        except GLib.Error:
            return                                      # not in a logind session
        bus.signal_subscribe("org.freedesktop.login1", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                             self.session_path, "org.freedesktop.login1.Session", Gio.DBusSignalFlags.NONE,
                             self._on_session_props)
        self._get_hint()

    def _get_hint(self) -> None:
        self.system_bus.call("org.freedesktop.login1", self.session_path, "org.freedesktop.DBus.Properties", "Get",
                             GLib.Variant("(ss)", ("org.freedesktop.login1.Session", "LockedHint")),
                             GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 5000, None, self._on_hint)

    def _on_hint(self, bus, res) -> None:
        try:
            self.lock_hint = bool(bus.call_finish(res).unpack()[0])
        except GLib.Error:
            return
        self._lock_changed()

    def _on_session_props(self, _bus, _sender, _path, _iface, _signal, params) -> None:
        _i, changed, invalidated = params.unpack()
        if "LockedHint" in changed:
            self.lock_hint = bool(changed["LockedHint"])
            self._lock_changed()
        elif "LockedHint" in invalidated:
            self._get_hint()

    # players -----------------------------------------------------------------
    def _watch_players(self) -> None:
        """A player that starts playing (MPRIS, on the session bus) brings a cava at once, so music is
        heard without waiting out cava's retry (see Audio)."""
        if self.audio.enabled:
            Gio.bus_get(Gio.BusType.SESSION, None, self._on_session_bus)

    def _on_session_bus(self, _src, res) -> None:
        try:
            self.session_bus = Gio.bus_get_finish(res)
        except GLib.Error:
            return
        self.session_bus.signal_subscribe(None, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                          "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player",
                                          Gio.DBusSignalFlags.NONE, self._on_player)

    def _on_player(self, _bus, _sender, _path, _iface, _signal, params) -> None:
        _i, changed, _invalidated = params.unpack()
        if changed.get("PlaybackStatus") == "Playing":
            self.audio.wake()

    # signals ---------------------------------------------------------------
    def set_paused(self, on: bool) -> None:
        """Performance mode: hold a dimmed still (frames go on until the dim has settled, then stop) with
        cava gone; or play again."""
        if on == self.paused:
            return
        self.paused = on
        self._audio_state()
        if not on:
            self.kick.set()                             # the environment again (not polled while paused)
        self._rate_changed()

    def _sig_pause(self) -> bool:
        self.set_paused(True)
        return True

    def _sig_reload(self) -> bool:
        scene = self.reload()
        if not self.ticking:                # no frames to ease over (paused, locked): the new colours now
            self._snap_colours()
        self._switch(scene)
        self.set_paused(bool(load_json(STATE).get("perf")))
        self._update_labels()
        for a in self.areas:
            a.queue_render()
        return True

    def _sig_quit(self) -> bool:
        self.quit()
        return False

    def quit(self) -> None:  # noqa: D401
        self.audio.close()
        try:
            if (RUN / "wall.pid").read_text().strip() == str(os.getpid()):
                (RUN / "wall.pid").unlink()
        except OSError:
            pass
        super().quit()


def main() -> None:
    ap = argparse.ArgumentParser(description="digitalis live wallpaper")
    ap.add_argument("--window", action="store_true", help="normal window instead of a wallpaper layer")
    ap.add_argument("--snapshot", help="render one frame to this PNG and exit")
    ap.add_argument("--size", default="1280x800")
    ap.add_argument("--time", type=float, default=None, help="start time (s) for deterministic frames")
    ap.add_argument("--mode", help="palette mode (default: current)")
    ap.add_argument("--scene", choices=SCENES, help="default: state.json 'wall'")
    ap.add_argument("--palette", default=str(PALETTE))
    ap.add_argument("--fps", type=float, default=30)
    ap.add_argument("--fps-battery", type=float, default=15)
    ap.add_argument("--fps-audio", type=float, default=60, help="while music plays, on AC")
    ap.add_argument("--fps-veiled", type=float, default=30,
                    help="the most while windows cover the wallpaper (the blur behind them runs at this rate)")
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--no-tag", action="store_true", help="hide the corner telemetry tag")
    WallApp(ap.parse_args()).run([])


if __name__ == "__main__":
    main()
