"""POWDER: a snowboarder carving down a mountain at the theme's own slant, shown the way a robotics
panel shows a tracked object. One full-screen pass draws the sky, a sun cut by slanted bars, three
ranges of mountains (the farthest is the equaliser: its peaks rise with the music, bass at the left,
treble at the right, with caps that hold and fall), the snow with its contour lines and distance
ticks, the carve the board leaves, the rider (a silhouette lit along its edge by the sun) and the
perception overlay: a tracking box and the predicted path, a ballistic arc to a landing mark while
he is in the air. A point pass draws the snowfall and the spray.

The music plays him: its loudness sets the speed, every kick throws snow off the tail and bends
his knees, a strong kick (no more than one in a few seconds) pops him into the air, and a big one
there is a backflip. Kickers built into the slope launch him on their own, music or none.

Everything is in metres from the centre of the screen; the simulation (Powder) keeps the world in
doubles and hands the shaders small numbers, so nothing drifts after hours of riding: what scrolls
wraps where its pattern repeats exactly (the ranges' noise, the pines, the snow's dots and glints),
and the sun's bars get their phase from here.
wall.py draws it (scene "powder"); this module needs only OpenGL, so it can be drawn off screen. Its
GL helpers (compile_program, Floats) serve wall.py's scenes too."""
from __future__ import annotations

import math
from array import array

from OpenGL import GL

SLOPE_DEG = 20.0                  # the theme's slant: every slanted edge in the system is 20 degrees
VIEW_H = 10.5                     # metres of slope from the bottom of the screen to the top
DX = 0.025                        # metres between the terrain samples the shader reads
TER_W = 2048                      # samples the terrain texture holds (51 m: wider than any screen)
BODY = 18                         # capsules: the board (3), the body (13), the head
FLAKES, SPRAY, PER = 1100, 6, 140
PATH = 24
SUN_BAR, SUN_DRIFT = 0.13, 0.02  # the sun's bars: their period and how fast they rise (sun radii, per s)
SNOW_WRAP = 2200.0                # m: the snow's scroll wraps here, a whole number of its 0.16 m dots,
#                                   0.22 m glints and 5 m ticks

VS = """
out vec2 vUV;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

COMMON = """
float h11(float p) { p = fract(p * 0.1031); p *= p + 33.33; p *= p + p; return fract(p); }
float h21(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
"""

FS = COMMON + """
in vec2 vUV;
out vec4 outColor;
uniform vec2 uRes;
uniform float uPx, uDim, uTime, uScale, uMusic, uBass, uHigh, uSpeed;
uniform sampler2D uTer;
uniform float uTerX0, uTerY, uTerW;
uniform vec4 uPar;                       // the three ranges' scroll (noise units) and the snow's (m), all kept small
uniform vec3 uSun;                       // centre (m), radius (m)
uniform float uSunPh;                    // how far its bars have risen, in bars (0..1)
uniform float uLv[20];                   // the equaliser: each band against its recent loudest
uniform vec4 uKickAge, uKickAmp;
uniform vec4 uBody[18];                  // capsules a.xy, b.xy
uniform vec2 uRad[18];                   // their radius at a and at b
uniform vec4 uRider;                     // board centre xy, board angle, height above the snow
uniform vec4 uHeadUp;                    // the head's up (xy); the light's direction (zw)
uniform vec4 uBox;                       // tracking box (min xy, max xy)
uniform float uBoxA;
uniform vec2 uPath[24];
uniform float uPathN;
uniform vec4 uPathBox;                   // where the path's dots are (min xy, max xy), to skip the rest
uniform vec4 uLand;                      // landing mark xy, alpha
uniform vec4 uRing;                      // the last landing: xy, age (s), strength
uniform vec4 uGap[4];                    // where the board was in the air (x0, x1): no carve there
uniform float uTrailX;
uniform vec3 uBg, uBg2, uN3, uN4, uN5, uN6, uN7, uN9, uN10, uFg, uA5, uA7, uAcc, uA10, uHead, uA12;

const float SLANT = 0.36397;             // tan 20 degrees

float ter(float x) {
    float u = (x - uTerX0) / 0.025;
    return textureLod(uTer, vec2((u + 0.5) / uTerW, 0.5), 0.0).r + uTerY;
}
COLUMNS
float smin(float a, float b, float k) {
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}
float seg(vec2 p, int i) {
    vec4 s = uBody[i];
    vec2 pa = p - s.xy, ba = s.zw - s.xy;
    float h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-6), 0.0, 1.0);
    return length(pa - ba * h) - mix(uRad[i].x, uRad[i].y, h);
}
float board(vec2 p) { return min(seg(p, 0), min(seg(p, 1), seg(p, 2))); }
float body(vec2 p) {
    float d = seg(p, 3);
    for (int i = 4; i < 18; i++) d = smin(d, seg(p, i), 0.03);
    return d;
}
float kickPulse() {
    float w = 0.0;
    for (int k = 0; k < 4; k++) w += uKickAmp[k] * exp(-uKickAge[k] * 6.0);
    return min(w, 1.0);
}
float line(float d, float px) { return 1.0 - smoothstep(0.0, px, abs(d)); }

void main() {
    vec2 frag = vUV * uRes;
    vec2 s = vUV;                                    // 0..1 across the screen
    float aspect = uRes.x / uRes.y;
    vec2 p = (frag - 0.5 * uRes) / uScale;           // metres from the centre
    float mpp = 1.0 / uScale;                        // metres a pixel
    float music = uMusic;
    float kick = kickPulse() * music;

    // ── sky: graphite, a breath of the accent low down where the sun is
    vec3 col = mix(uBg2, uBg, smoothstep(0.25, 1.0, s.y));
    vec2 sun = uSun.xy;
    float R = uSun.z * (1.0 + 0.025 * uBass * music);
    float ds = length(p - sun);
    col = mix(col, uA5, 0.55 * exp(-max(ds - R, 0.0) / (R * 1.4)) * (0.75 + 0.25 * uBass * music));
    // stars: a few, high up, twinkling with the treble
    vec2 sc = floor(frag / (9.0 * uPx));
    float st = h21(sc);
    if (st > 0.9975 && s.y > 0.55) {
        vec2 c = (sc + 0.5) * 9.0 * uPx;
        float tw = 0.55 + 0.45 * sin(uTime * (1.0 + 3.0 * h11(st * 91.0)) + st * 40.0) + 0.6 * uHigh * music;
        col = mix(col, uN10, (1.0 - smoothstep(0.0, 1.3 * uPx, length(frag - c))) * 0.6 * tw * smoothstep(0.55, 0.8, s.y));
    }
    // ── the sun: a disc in the accent, cut by bars at the slant that thicken toward its foot
    if (ds < R + 2.0 * mpp) {
        vec2 q = (p - sun) / R;
        vec3 disc = mix(uAcc, uA10, smoothstep(-0.6, 0.9, q.y));
        disc = mix(disc, uA12, 0.35 * smoothstep(0.3, 1.0, q.y));
        float v = q.y * 0.9397 - q.x * 0.3420;        // across the bars: tilted 20 degrees
        float per = SUN_BAR;
        float f = fract((v - 0.05 * kick) / per - uSunPh);       // uSunPh: worked out in doubles
        float gap = mix(0.0, 0.58, smoothstep(0.45, -0.75, v));
        float cut = smoothstep(gap - 0.02, gap + 0.02, f) * step(0.001, gap) + step(gap, 0.001);
        float edge = 1.0 - smoothstep(R - 1.2 * mpp, R + 0.8 * mpp, ds);
        col = mix(col, disc, edge * cut);
    }

    // ── three ranges, the farthest the equaliser
    float yb = (s.y - 0.0) ;                         // height as a fraction of the screen
    float xm = p.x;                                  // metres across
    vec4 c0 = col0(frag.x), c1 = col1(frag.x);       // the ranges at this column (see COLUMNS_FS)
    float h1 = c0.x, h2 = c0.y, h3 = c0.z, lv = c0.w;
    float fpx = uPx / uRes.y;                        // a pixel, as a fraction of the height
    if (yb < h1 + 3.0 * fpx) {
        vec3 c1 = mix(uN3, uA5, 0.3);
        c1 = mix(c1, mix(uN5, uA5, 0.3), smoothstep(0.07, 0.0, h1 - yb) * smoothstep(0.5, 0.62, h1));   // snow on the high peaks
        // contour lines: the range drawn as a terrain map
        float cl = line(fract((h1 - yb) / 0.022 + 0.5) - 0.5, 1.2 * fpx / 0.022) * 0.25 * smoothstep(0.0, 0.08, h1 - yb);
        c1 = mix(c1, uN7, cl);
        float inside = smoothstep(h1 + fpx, h1 - fpx, yb);
        col = mix(col, c1, inside);
        // its ridgeline: a fine accent line that brightens with its band
        float rl = line(yb - h1, 1.3 * fpx);
        col = mix(col, mix(uA7, uA12, lv), rl * (0.55 + 0.45 * lv));
    }
    if (yb < h2 + 2.0 * fpx) {
        vec3 c2 = mix(uBg2, uN3, 0.6);
        float cl = line(fract((h2 - yb) / 0.03 + 0.5) - 0.5, 1.2 * fpx / 0.03) * 0.18 * smoothstep(0.0, 0.06, h2 - yb);
        c2 = mix(c2, uN6, cl);
        col = mix(col, c2, smoothstep(h2 + fpx, h2 - fpx, yb));
        col = mix(col, uN6, line(yb - h2, 1.2 * fpx) * 0.6);
    }
    // the near range and its pines
    {
        float tree = 0.0;
        if (c1.y > 0.0) {                                        // a pine in this column: its foot, height, where across it
            float v = (yb - c1.x) / c1.y;                        // 0 at its foot, 1 at its tip
            float w = (1.0 - v) * 0.36 * (0.85 + 0.3 * fract(v * 3.0));        // three tiers
            tree = step(0.0, v) * step(v, 1.0) * smoothstep(w + 0.02, w - 0.02, c1.z);
        }
        float inside = max(smoothstep(h3 + fpx, h3 - fpx, yb), tree);
        col = mix(col, uBg2, inside);
        col = mix(col, uN5, line(yb - h3, 1.2 * fpx) * 0.5 * (1.0 - tree));
    }

    // ── the slope
    float g = ter(p.x);
    float dd = g - p.y;                                          // metres below the snow's surface
    if (dd > -2.0 * mpp) {
        float sunSide = smoothstep(-0.2, 1.0, s.x);
        vec3 snow = mix(mix(uN5, uN6, 0.4), uN3, smoothstep(0.0, 6.0, dd));
        snow = mix(snow, uA5, 0.22 * sunSide * exp(-dd * 0.5));
        // contour rows under the surface, as dots, the way the LiDAR draws its returns: they follow
        // every roller and kicker, and run past as he rides
        float xw0 = p.x + uPar.w;
        float fc = dd / 0.5;
        float k = floor(fc + 0.5);
        float dl = (fc - k) * 0.5;
        float xd = (fract(xw0 / 0.16 + k * 0.37) - 0.5) * 0.16;
        float dotd = length(vec2(xd, dl)) / mpp;
        float dots = (1.0 - smoothstep(0.9 * uPx, 1.7 * uPx, dotd)) * step(0.5, k) * exp(-(k - 1.0) * 0.16);
        snow = mix(snow, mix(uN10, uA10, 0.35 * exp(-k * 0.4)), dots * 0.7);
        // distance ticks every 5 m, a ruler under the crest
        float xw = p.x + uPar.w;
        float tk = line(fract(xw / 5.0 + 0.5) - 0.5, 1.1 * mpp / 5.0) * step(0.12, dd) * step(dd, 0.42);
        float tk2 = line(fract(xw / 1.0 + 0.5) - 0.5, 1.0 * mpp / 1.0) * step(0.12, dd) * step(dd, 0.2);
        snow = mix(snow, uN9, max(tk * 0.55, tk2 * 0.25));
        // returns: sparse points on the snow, glinting with the treble (each picked by its number
        // within the SNOW_WRAP, so the wrap moves none)
        vec2 cellw = vec2(xw, p.y - g) / 0.22;
        float hs = h21(vec2(mod(floor(cellw.x), SNOW_CELLS), floor(cellw.y)) + 17.0);
        if (hs > 0.94) {
            vec2 c = (floor(cellw) + 0.5) * 0.22;
            float r = length(vec2(xw, p.y - g) - c) / mpp;
            snow = mix(snow, uN10, (1.0 - smoothstep(0.6, 1.6, r)) * (0.18 + 0.3 * uHigh * music) * exp(-dd * 0.35));
        }
        // the carve: a groove of light behind the board, broken where it flew
        float behind = uTrailX - p.x;
        if (behind > 0.0 && behind < 60.0 && dd > 0.0 && dd < 0.16) {
            float on = 1.0;
            for (int k = 0; k < 4; k++) on *= 1.0 - step(uGap[k].x, p.x) * step(p.x, uGap[k].y);
            float tr = exp(-behind / 16.0) * on * (1.0 - smoothstep(0.03, 0.12, dd));
            snow = mix(snow, uA10, tr * (0.55 + 0.35 * music));
        }
        // a shadow under him while he is in the air
        if (uRider.w > 0.05) {
            float sx = (p.x - uRider.x) / (0.7 + 0.25 * uRider.w);
            float sh = exp(-sx * sx * 2.0) * exp(-dd * 9.0) / (1.0 + 0.6 * uRider.w);
            snow *= 1.0 - 0.45 * sh;
        }
        // the impact ring of the last landing, running out along the snow
        if (uRing.w > 0.0) {
            float rr = length((p - uRing.xy) * vec2(1.0, 2.4));
            float w = line(rr - uRing.z * 9.0, 0.08 + 0.3 * uRing.z) * exp(-uRing.z * 2.2) * uRing.w * exp(-dd * 1.5);
            snow = mix(snow, uA12, w * 0.7);
        }
        float a = smoothstep(-mpp, mpp, dd);
        col = mix(col, snow, a);
        // the crest: the surface's edge catches the light
        float crest = line(dd - 0.6 * mpp, 1.4 * mpp);
        col = mix(col, mix(uN10, uA12, 0.25 * sunSide), crest * 0.85);
    }

    // ── the rider
    vec2 bmin = uBox.xy - 0.25, bmax = uBox.zw + 0.25;
    if (p.x > bmin.x && p.x < bmax.x && p.y > bmin.y && p.y < bmax.y) {
        float db = board(p);
        float dr = body(p);
        vec2 L = uHeadUp.zw;
        float e = 0.03;
        // the rim needs the shape a step toward the light: only worked out near an edge
        float dr2 = dr > -0.05 && dr < 1.5 * mpp ? body(p + L * e) : dr;
        float db2 = db > -0.03 && db < 1.5 * mpp ? board(p + L * e) : db;
        // a halo of the accent around him, so a dark figure reads on dark ground
        float d = min(db, dr);
        col = mix(col, uA7, 0.22 * exp(-max(d, 0.0) / (5.0 * mpp)) * step(0.0, d));
        // the board: graphite top, a base in the accent
        if (db < 1.5 * mpp) {
            float a = smoothstep(mpp, -mpp, db);
            vec2 n = vec2(-sin(uRider.z), cos(uRider.z));
            float baseSide = step(dot(p - uRider.xy, n), 0.0);
            vec3 bc = mix(uN6, uAcc, baseSide);
            float rim = clamp((db2 - db) / e, 0.0, 1.0) * (1.0 - smoothstep(0.0, 0.025, -db));
            bc = mix(bc, uA12, rim * 0.8);
            col = mix(col, bc, a);
        }
        if (dr < 1.5 * mpp && dr < db + 0.004) {
            float a = smoothstep(mpp, -mpp, dr);
            vec3 bc = mix(uBg * 0.45, uN3, 0.25 + 0.2 * smoothstep(-0.1, 0.0, dr));
            // the rim: the edge that faces the sun
            float rim = clamp((dr2 - dr) / e, 0.0, 1.0) * (1.0 - smoothstep(0.0, 0.045, -dr));
            bc = mix(bc, uA10, rim * 0.95);
            // goggles: a band across the head, the lens in the accent with a glint
            vec2 hq = p - uBody[17].xy;
            float hr = uRad[17].x;
            vec2 up = uHeadUp.xy;
            float vv = dot(hq, up) / hr, uu = dot(hq, vec2(up.y, -up.x)) / hr;
            if (length(hq) < hr * 0.97 && vv > -0.12 && vv < 0.32) {
                vec3 lens = mix(uAcc, uA12, smoothstep(0.32, -0.12, vv));
                lens = mix(lens, uFg, line(uu - vv * 0.8 - 0.25, 0.08) * 0.8);
                bc = mix(bc, lens, smoothstep(0.97, 0.9, length(hq) / hr));
            }
            col = mix(col, bc, a);
        }
    }

    // ── the perception overlay: tracking box, predicted path, landing mark
    if (uBoxA > 0.0) {
        vec2 a = uBox.xy / mpp, b = uBox.zw / mpp, q = p / mpp;      // pixels-ish (logical scale below)
        float L = 16.0 * uPx, w = 0.9 * uPx;
        float dx = min(abs(q.x - a.x), abs(q.x - b.x)), dy = min(abs(q.y - a.y), abs(q.y - b.y));
        float inX = step(a.x - w, q.x) * step(q.x, b.x + w), inY = step(a.y - w, q.y) * step(q.y, b.y + w);
        float nearX = step(min(q.x - a.x, b.x - q.x), L), nearY = step(min(q.y - a.y, b.y - q.y), L);
        float br = max((1.0 - smoothstep(w, w + uPx, dx)) * inY * nearY, (1.0 - smoothstep(w, w + uPx, dy)) * inX * nearX);
        col = mix(col, uA10, br * uBoxA);
        // its tag: a slanted block over the top-left corner, as the bar's tabs are
        vec2 t = q - vec2(a.x, b.y + 5.0 * uPx);
        float tw = 46.0 * uPx, tht = 9.0 * uPx;
        float tag = step(0.0, t.y) * step(t.y, tht) * step(0.0, t.x) * step(t.x, tw - t.y * SLANT);
        col = mix(col, uA10, tag * uBoxA * 0.9);
        // three marks in it, a label too small to read
        float mk = step(2.5 * uPx, t.y) * step(t.y, 6.5 * uPx) * step(5.0 * uPx, t.x) * step(t.x, 30.0 * uPx) * step(1.2 * uPx, mod(t.x - 5.0 * uPx, 8.0 * uPx));
        col = mix(col, uBg, tag * mk * uBoxA * 0.8);
    }
    if (uPathN > 0.0 && p.x > uPathBox.x - 0.2 && p.x < uPathBox.z + 0.2 && p.y > uPathBox.y - 0.2 && p.y < uPathBox.w + 0.2) {
        float best = 1e9, fa = 0.0;
        for (int i = 0; i < 24; i++) {
            if (float(i) >= uPathN) break;
            float dd2 = length(p - uPath[i]);
            if (dd2 < best) { best = dd2; fa = 1.0 - float(i) / uPathN; }
        }
        float dot_ = 1.0 - smoothstep(1.5 * uPx, 2.5 * uPx, best / mpp);
        col = mix(col, uA12, dot_ * (0.3 + 0.7 * fa));
    }
    if (uLand.z > 0.0) {
        float r = length(p - uLand.xy) / mpp;
        float ring = line(r - (8.0 + 2.0 * sin(uTime * 8.0)) * uPx, 1.0 * uPx);
        vec2 q = abs(p - uLand.xy) / mpp;
        float cross = (line(q.x, 0.8 * uPx) * step(q.y, 15.0 * uPx) * step(11.0 * uPx, q.y))
                    + (line(q.y, 0.8 * uPx) * step(q.x, 15.0 * uPx) * step(11.0 * uPx, q.x));
        col = mix(col, uA10, min(1.0, ring + cross) * uLand.z);
    }

    // speed: faint streaks through the air when the music drives him hard
    if (uSpeed > 0.4 && dd < 0.0) {
        float rowp = floor(frag.y / (3.0 * uPx));
        float hr = h11(rowp * 3.7);
        if (hr > 0.985) {
            float x = fract(s.x * 0.6 + uTime * (1.5 + 2.0 * hr) + hr * 13.0);
            col = mix(col, uN7, smoothstep(0.0, 0.3, x) * (1.0 - smoothstep(0.3, 0.32, x)) * (uSpeed - 0.4) * 0.6);
        }
    }

    vec2 ndc = vUV * 2.0 - 1.0;
    col *= 1.0 - 0.28 * dot(ndc * 0.75, ndc * 0.75);
    col *= uDim;
    col += (h21(frag) + h21(frag + vec2(71.17, 113.31)) - 1.0) / 255.0;
    outColor = vec4(col, 1.0);
}
""".replace("SUN_BAR", repr(SUN_BAR)).replace("SNOW_CELLS", f"{round(SNOW_WRAP / 0.22):.1f}")

NOISE = """
// periodic value noise and a mountain profile built from it (P: the period, in noise units; the
// scroll offsets are kept below 64, and each octave doubles both, so the ranges never jump)
const float PINES = 711.0 / 64.0;        // pines a noise unit (exact in binary)
float vn(float x, float P) {
    float i = floor(x), f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(h11(mod(i, P) + 0.37), h11(mod(i + 1.0, P) + 0.37), f);
}
float range(float x, float seed) {
    // a broad massif (smooth noise), and on it a jagged crest (ridged octaves: sharp peaks, soft valleys)
    float big = vn(x + seed, 64.0);
    float s = 0.72 * big * big * (3.0 - 2.0 * big), a = 0.2, fr = 2.0;
    for (int i = 0; i < 3; i++) {
        float n = vn(x * fr + seed * 1.7, 64.0 * fr);
        float r = 1.0 - abs(2.0 * n - 1.0);
        s += a * r * r;
        a *= 0.5; fr *= 2.0;
    }
    return s;
}
float band(float u) {                    // the equaliser at u (0 = bass ... 1 = treble), smooth between bands
    float x = clamp(u * 20.0 - 0.5, 0.0, 19.0);
    int i = int(min(floor(x), 18.0));
    float f = x - float(i);
    f = f * f * (3.0 - 2.0 * f);
    return mix(uLv[i], uLv[i + 1], f);
}
// row 0: the three ranges' heights (fractions of the screen) and the equaliser; row 1: the pine
// standing in this column (its foot, its height or 0 for none, how far across it the column is)
vec4 columnAt(float fx, float row) {
    float sx = fx / uRes.x;
    float xm = (fx - 0.5 * uRes.x) / uScale;
    if (row < 1.0) {
        float lv = band(sx) * uMusic;
        float r1 = range(xm * 0.10 + uPar.x, 3.1);
        float h1 = 0.28 + 0.48 * pow(smoothstep(0.05, 0.95, r1), 1.3) + 0.09 * lv;
        float r2 = range(xm * 0.18 + uPar.y, 11.7);
        float h2 = 0.22 + 0.3 * pow(smoothstep(0.05, 0.95, r2), 1.5);
        float h3 = 0.18 + 0.12 * range(xm * 0.33 + uPar.z, 23.3);
        return vec4(h1, h2, h3, lv);
    }
    // a pine every 64/711 noise units, or a gap: a whole number of them in the 64 the scroll wraps at,
    // each picked by its number among those 711, so the wrap moves no tree
    float X = (xm * 0.33 + uPar.z) * PINES;
    float id = floor(X);
    float u = fract(X) - 0.5;
    float base = 0.18 + 0.12 * range((id + 0.5) / PINES, 23.3);
    float ip = mod(id, 711.0);
    float th = h11(ip * 1.31 + 5.0) > 0.35 ? 0.025 + 0.05 * h11(ip * 7.7) : 0.0;
    return vec4(base, th, abs(u), 0.0);
}
"""

COLUMNS_FS = COMMON + """
out vec4 outColor;
uniform vec2 uRes;
uniform float uScale, uMusic;
uniform vec4 uPar;
uniform float uLv[20];
""" + NOISE + """
void main() { outColor = columnAt(floor(gl_FragCoord.x) + 0.5, floor(gl_FragCoord.y)); }
"""

COLUMNS_FETCH = """
uniform sampler2D uCols;
vec4 col0(float fx) { return texelFetch(uCols, ivec2(int(fx), 0), 0); }
vec4 col1(float fx) { return texelFetch(uCols, ivec2(int(fx), 1), 0); }
"""

COLUMNS_INLINE = NOISE + """
vec4 col0(float fx) { return columnAt(floor(fx) + 0.5, 0.0); }
vec4 col1(float fx) { return columnAt(floor(fx) + 0.5, 1.0); }
"""

POINTS_VS = COMMON + """
uniform vec2 uRes;
uniform float uPx, uScale, uTime, uMusic, uHigh;
uniform vec2 uLayer[4];                 // each depth's offset (m), kept in range
uniform vec4 uSpray[6];                 // origin xy (m from the centre now), age (s), strength
uniform vec2 uSprayDir[6];              // the board's direction when it threw them
out float vA;
out float vK;
void main() {
    int id = gl_VertexID;
    vec2 pos;
    float size, a, k;
    vec2 span = uRes / uScale + 2.0;
    if (id < 1100) {
        float f = float(id);
        int layer = id % 4;
        float z = 0.3 + 0.7 * float(layer) / 3.0;
        vec2 base = vec2(h11(f * 3.17 + 0.5), h11(f * 7.91 + 0.25)) * span;
        vec2 w = mod(base + uLayer[layer], span) - 0.5 * span;
        w.x += 0.12 * sin(uTime * (0.5 + h11(f * 1.9)) + f);
        pos = w;
        size = mix(1.1, 3.6, z * z) * uPx;
        a = mix(0.16, 0.6, z) * (0.85 + 0.4 * uHigh * uMusic);
        k = 0.0;
    } else {
        int e = (id - 1100) / 140;
        float j = float((id - 1100) - e * 140);
        vec4 sp = uSpray[e];
        if (sp.w <= 0.0 || sp.z > 1.6) {
            gl_Position = vec4(2.0, 2.0, 0.0, 1.0);
            gl_PointSize = 1.0;
            vA = 0.0; vK = 0.0;
            return;
        }
        float r1 = h11(j * 1.7 + float(e) * 13.1), r2 = h11(j * 5.3 + float(e) * 7.7), r3 = h11(j * 9.1 + float(e) * 3.3);
        vec2 dir = uSprayDir[e];
        vec2 nrm = vec2(-dir.y, dir.x);
        float ang = mix(0.12, 1.45, r1 * r1);
        vec2 v0 = (-dir * cos(ang) + nrm * sin(ang)) * (1.0 + 5.0 * r2) * (0.45 + 0.75 * sp.w);
        float t = sp.z, drag = 2.2;
        pos = sp.xy + v0 * (1.0 - exp(-drag * t)) / drag + vec2(0.0, -1.6) * t * t + (vec2(r3, r1) - 0.5) * 0.1;
        size = mix(1.4, 3.4, r3 * r3) * uPx;
        a = sp.w * (1.0 - smoothstep(0.15, 1.35, t + 0.35 * r2));
        k = 1.0;
    }
    gl_Position = vec4(pos * uScale / (0.5 * uRes), 0.0, 1.0);
    gl_PointSize = size;
    vA = a;
    vK = k;
}
"""

POINTS_FS = """
in float vA;
in float vK;
out vec4 outColor;
uniform vec3 uFg, uHead;
uniform float uDim;
void main() {
    vec2 q = gl_PointCoord * 2.0 - 1.0;
    float r = dot(q, q);
    if (r > 1.0) discard;
    float a = vA * (1.0 - r * r);
    vec3 c = mix(uFg, mix(uFg, uHead, 0.45), vK);
    outColor = vec4(c * a * uDim, a);
}
"""


def _hash(n: float) -> float:
    x = math.sin(n * 127.1 + 311.7) * 43758.5453
    return x - math.floor(x)


def _ease(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3.0 - 2.0 * u)


def _rot(v, a):
    c, s = math.cos(a), math.sin(a)
    return (v[0] * c - v[1] * s, v[0] * s + v[1] * c)


class Spring:
    """A value that follows a target, critically damped (or a little under, for a bounce)."""

    def __init__(self, v: float, w: float, z: float = 1.0):
        self.v, self.d, self.w, self.z = v, 0.0, w, z

    def step(self, target: float, dt: float) -> float:
        a = self.w * self.w * (target - self.v) - 2.0 * self.z * self.w * self.d
        self.d += a * dt
        self.v += self.d * dt
        return self.v


class Powder:
    """The run: the slope, the rider's physics and pose, and what the overlay shows."""

    G = 9.8
    SLOPE = math.tan(math.radians(SLOPE_DEG))
    KICKERS = 150.0                     # metres of slope per kicker

    def __init__(self, t: float = 0.0):
        self.t = t
        self.x = 30.0 + t * 11.0
        self.y = self.ground(self.x)
        self.vx = 11.0
        self.vy = 0.0
        self.air = False
        self.air_t = 0.0
        self.take = (0.0, 0.0, 0.0, 1.0)            # x0, y0, vy0, airtime
        self.take_ang = self.land_ang = 0.0
        self.spin = 0.0
        self.land_x = 0.0
        self.ang = math.atan(self.slope(self.x))
        self.ang_s = Spring(self.ang, 14.0)
        self.bend = Spring(0.35, 10.0, 0.45)
        self.lean = Spring(0.0, 4.0, 0.8)
        self.lean_to = 0.3
        self.grab = 0.0
        self.phase = 0.0
        self.cam_off = Spring(1.45, 2.4)            # how far above the slope's trend the camera looks
        self.cam_y = self.ground(self.x) + 1.45
        self.box_s: list[Spring] = []
        self.sprays: list[tuple] = []               # (t0, wx, wy, strength, dirx, diry)
        self.gaps: list[tuple[float, float]] = []
        self.ring = None                            # (t0, wx, wy, strength)
        self.shake = (0.0, -9.0)                    # (amplitude m, t0)
        self.seen_kick = 0.0
        self.pop_at = -99.0
        self.landed_at = -99.0
        self.last_air = 0.0
        self.caps = [0.0] * 20
        self.cap_t = [0.0] * 20
        self.grid: dict[int, float] = {}
        self.energy = 0.0
        self.music = 0.0
        self._flip_next = False
        self.base_ang = self.ang
        self.head_up = (0.0, 1.0)
        self.cx = self.x
        self.caps_now: list[tuple] = []
        self.box = (0.0, 0.0, 0.0, 0.0)

    # ── the slope ───────────────────────────────────────────────────────────
    def ground(self, x: float) -> float:
        y = -self.SLOPE * x
        y += 1.6 * math.sin(x * 0.011 + 1.0) + 0.55 * math.sin(x * 0.043 + 0.4) + 0.2 * math.sin(x * 0.13 + 2.1)
        n = math.floor(x / self.KICKERS)
        for k in (n, n + 1):                        # one kicker in every 150 m, somewhere in it
            xk = k * self.KICKERS + 45.0 + 70.0 * _hash(k)
            u = x - xk
            h = 1.0 + 0.6 * _hash(k + 0.5)
            if -8.0 < u <= 0.0:                     # the ramp, steepening to its lip
                y += h * ((u + 8.0) / 8.0) ** 2
            elif 0.0 < u < h / 1.3:                 # and a steep knuckle behind it, down to the slope
                y += h - 1.3 * u
        return y

    def slope(self, x: float) -> float:
        return (self.ground(x + 0.05) - self.ground(x - 0.05)) / 0.1

    def sample(self, i: int) -> float:
        v = self.grid.get(i)
        if v is None:
            v = self.grid[i] = self.ground(i * DX)
        return v

    # ── one frame ───────────────────────────────────────────────────────────
    def step(self, dt: float, f: dict, energy: float, aspect: float) -> None:
        """f: the audio frame (wall.py Audio.frame); energy: its slow 0..1 drive; aspect: the
        screen's width over its height (the camera keeps him at the same place across it)."""
        self.t += dt
        self.music = f.get("music", 0.0)
        self.energy = energy
        # kicks: the newest one, if it is new
        ages, amps = list(f.get("ages", [99.0] * 4)), list(f.get("amps", [0.0] * 4))
        newest = min(range(len(ages)), key=lambda i: ages[i]) if ages else -1
        if newest >= 0 and amps[newest] > 0 and ages[newest] < 0.25:
            t_k = self.t - ages[newest]
            if t_k > self.seen_kick + 0.05:
                self.seen_kick = t_k
                self.on_kick(amps[newest] * max(0.3, self.music))
        # the equaliser's caps
        lv = f.get("rlv") or [0.0] * 20
        for i in range(20):
            if lv[i] >= self.caps[i]:
                self.caps[i], self.cap_t[i] = lv[i], self.t
            elif self.t - self.cap_t[i] > 0.4:
                self.caps[i] = max(lv[i], self.caps[i] - dt * 0.4)
        # speed: the music drives him, gently
        want = 9.0 + 7.0 * energy
        self.vx += (want - self.vx) * (1.0 - math.exp(-dt * 0.7))
        n = max(1, math.ceil(dt * 240))
        for _ in range(n):
            self._physics(dt / n)
        self._pose(dt)
        self._frame(dt, aspect)
        # tidy
        self.sprays = [s for s in self.sprays if self.t - s[0] < 1.6][-SPRAY:]
        self.gaps = [g for g in self.gaps if self.x - g[1] < 70.0][-4:]
        lo = math.floor((self.x - 40.0) / DX)
        if len(self.grid) > 6000:
            self.grid = {k: v for k, v in self.grid.items() if k >= lo}

    def on_kick(self, amp: float) -> None:
        if self.air:
            return
        self.bend.d += 2.5 * amp
        self.lean_to = -self.lean_to                # a beat: he shifts his weight the other way
        self._spray(0.35 + 0.65 * amp)
        # a pop: strong kicks only, never more than one in a few seconds, never just after landing
        if amp > 0.7 and self.t - self.pop_at > 5.5 and self.t - self.landed_at > 1.5 and self.music > 0.5:
            self.pop_at = self.t
            self._flip_next = amp > 0.86 and self.energy > 0.35
            self.vy += 2.4 + 2.2 * min(1.0, (amp - 0.7) / 0.3) + 0.8 * self.energy + (1.8 if self._flip_next else 0.0)

    def _spray(self, strength: float) -> None:
        tail = _rot((-0.72, 0.02), self.ang)
        d = (math.cos(self.ang), math.sin(self.ang))
        self.sprays.append((self.t, self.x + tail[0], self.y + tail[1], min(1.0, strength), d[0], d[1]))

    def _physics(self, h: float) -> None:
        g = self.G
        if not self.air:
            nx = self.x + self.vx * h
            gy = self.ground(nx)
            by = self.y + self.vy * h - 0.5 * g * h * h
            if by > gy + 0.002:                      # the ground falls away faster than he does: airborne
                self._take_off()
                self.x, self.y = nx, by
                self.vy -= g * h
            else:
                self.vy = (gy - self.y) / h
                self.x, self.y = nx, gy
        else:
            self.air_t += h
            self.x += self.vx * h
            self.vy -= g * h
            self.y += self.vy * h
            gy = self.ground(self.x)
            if self.y <= gy:
                self._land(gy)

    def _take_off(self) -> None:
        self.air, self.air_t = True, 0.0
        x0, y0, vy0 = self.x, self.y, self.vy
        # where he comes down: the ballistic arc against the slope, solved ahead (no air control)
        t, T = 0.0, 3.0
        while t < 4.0:
            t += 1 / 120
            if y0 + vy0 * t - 0.5 * self.G * t * t <= self.ground(x0 + self.vx * t):
                T = t
                break
        self.take = (x0, y0, vy0, T)
        self.land_x = x0 + self.vx * T
        self.take_ang = self.ang
        self.land_ang = math.atan(self.slope(self.land_x))
        flip = self._flip_next or (T > 1.25 and self.energy > 0.55 and _hash(x0) > 0.55)
        self.spin = 2.0 * math.pi if flip and T > 1.15 else 0.0
        self._flip_next = False

    def _land(self, gy: float) -> None:
        m = self.slope(self.x)
        impact = -(-m * self.vx + self.vy) / math.sqrt(1.0 + m * m)
        self.gaps.append((self.take[0], self.x))
        self.last_air = self.air_t
        self.air, self.y = False, gy
        self.vy = m * self.vx
        self.landed_at = self.t
        self.ang = self.land_ang
        self.ang_s.v, self.ang_s.d = self.ang, 0.0
        s = min(1.0, max(0.2, impact / 5.0))
        self.bend.d += 3.5 * s
        self._spray(0.5 + 0.5 * s)
        self.ring = (self.t, self.x, gy, s)
        if impact > 2.5:
            self.shake = (min(0.08, impact * 0.012), self.t)

    def _pose(self, dt: float) -> None:
        if self.air:
            T = self.take[3]
            u = self.air_t / T
            self.base_ang = self.take_ang + (self.land_ang - self.take_ang) * _ease((u - 0.1) / 0.8)
            self.ang = self.base_ang + self.spin * _ease((u - 0.1) / 0.72)
            want_grab = 1.0 if T > 0.6 and 0.12 < u < 0.82 else 0.0
        else:
            self.ang = self.base_ang = self.ang_s.step(math.atan(self.slope(self.x + 0.3)), dt)
            want_grab = 0.0
        self.grab += (want_grab - self.grab) * (1.0 - math.exp(-dt * 9.0))
        target = 0.28 + 0.28 * self.energy + (0.2 if self.air else 0.0)
        self.bend.step(target, dt)
        self.bend.v = min(1.25, max(0.0, self.bend.v))
        self.lean.step(self.lean_to * (0.4 + 0.6 * self.energy) if self.music > 0.3
                       else 0.35 * math.sin(self.t * 0.6), dt)
        self.phase += dt * (1.2 + 2.6 * self.energy)

    # ── what the shaders get ────────────────────────────────────────────────
    def capsules(self) -> list[tuple]:
        """The rider in world coordinates: (ax, ay, bx, by, ra, rb), the board's three first, the
        head last."""
        b = self.bend.v
        gr = self.grab
        sq = min(1.3, b + 0.55 * gr)
        l = self.lean.v
        sw = math.sin(self.phase) * (0.5 + 0.5 * self.energy)
        P = []

        def cap(a, c, ra, rb=None):
            P.append((a, c, ra, ra if rb is None else rb))
        # the board: its middle, its tail and its nose
        cap((-0.60, 0.035), (0.60, 0.035), 0.035)
        cap((-0.60, 0.035), (-0.80, 0.105), 0.033, 0.026)
        cap((0.60, 0.035), (0.80, 0.105), 0.033, 0.026)
        fb, ff = (-0.26, 0.11), (0.26, 0.11)
        kb = (-(0.23 + 0.09 * sq), 0.47 - 0.14 * sq)
        kf = (0.23 + 0.09 * sq, 0.47 - 0.14 * sq)
        hc = (0.03 + 0.05 * l, 0.87 - 0.31 * sq)
        hb, hf = (hc[0] - 0.11, hc[1]), (hc[0] + 0.11, hc[1])
        th = -(0.06 + 0.2 * sq + 0.14 * l)              # the torso leans over the nose as he squats
        up = _rot((0.0, 1.0), th)
        cc = (hc[0] + up[0] * 0.5, hc[1] + up[1] * 0.5)
        hd = (cc[0] + up[0] * 0.25, cc[1] + up[1] * 0.25)
        sf = (cc[0] + _rot((0.17, -0.04), th)[0], cc[1] + _rot((0.17, -0.04), th)[1])
        sb = (cc[0] + _rot((-0.17, -0.04), th)[0], cc[1] + _rot((-0.17, -0.04), th)[1])
        ef = (sf[0] + 0.23, sf[1] - 0.11 + 0.07 * sw)
        hf_ = (ef[0] + 0.2, ef[1] - 0.06 + 0.05 * sw)
        eb = (sb[0] - 0.23, sb[1] - 0.09 - 0.07 * sw)
        hb_ = (eb[0] - 0.19, eb[1] - 0.1 - 0.05 * sw)
        if gr > 0.0:                                    # a grab: the front hand to the board, the back arm up
            tgt = (0.12, 0.15)
            hf_ = (hf_[0] + (tgt[0] - hf_[0]) * gr, hf_[1] + (tgt[1] - hf_[1]) * gr)
            mid = ((sf[0] + hf_[0]) / 2 + 0.14, (sf[1] + hf_[1]) / 2 + 0.02)
            ef = (ef[0] + (mid[0] - ef[0]) * gr, ef[1] + (mid[1] - ef[1]) * gr)
            eb = (eb[0] - 0.02 * gr, eb[1] + 0.16 * gr)
            hb_ = (hb_[0] - 0.06 * gr, hb_[1] + 0.36 * gr)
        cap(hb, kb, 0.095, 0.08)
        cap(hf, kf, 0.095, 0.08)
        cap(kb, fb, 0.078, 0.088)
        cap(kf, ff, 0.078, 0.088)
        cap((hc[0], hc[1] + 0.03), cc, 0.15, 0.175)
        cap(cc, hd, 0.07, 0.065)
        cap(sf, ef, 0.072, 0.062)
        cap(sb, eb, 0.072, 0.062)
        cap(ef, hf_, 0.062, 0.055)
        cap(eb, hb_, 0.062, 0.055)
        cap(hf_, hf_, 0.062)
        cap(hb_, hb_, 0.062)
        cap((hc[0] - 0.02, hc[1] - 0.02), (hc[0] + 0.02, hc[1] - 0.02), 0.13)   # the seat of his trousers
        cap(hd, hd, 0.13)
        self.head_up = _rot(up, self.ang)
        # placed on the board's foot, turned about the middle of him (a flip spins him about his
        # centre of mass, not about his feet): the middle follows the arc, the spin turns him round it
        mid = (0.0, 0.55)
        mw = _rot(mid, self.base_ang)
        ox, oy = self.x + mw[0], self.y + mw[1]
        out = []
        for a, c, ra, rb in P:
            pa = _rot((a[0] - mid[0], a[1] - mid[1]), self.ang)
            pc = _rot((c[0] - mid[0], c[1] - mid[1]), self.ang)
            out.append((ox + pa[0], oy + pa[1], ox + pc[0], oy + pc[1], ra, rb))
        return out

    def _frame(self, dt: float, aspect: float) -> None:
        """The camera and the tracking box, which follow him on springs."""
        vw = VIEW_H * aspect
        self.cx = self.x + 0.12 * vw                    # he rides a little left of centre, the slope ahead of him
        trend = sum(self.ground(self.cx + k) for k in (-6.0, -3.0, 0.0, 3.0, 6.0)) / 5.0
        above = max(0.0, self.y - self.ground(self.x) - 1.0) if self.air else 0.0
        # a spring on the offset, not on the height: one chasing a height that falls 4 m every second
        # trailed it by 3.5 m, and the slope slid off the bottom of the screen
        self.cam_y = trend + self.cam_off.step(1.45 + 0.45 * above, dt)
        self.caps_now = self.capsules()
        c = self.caps_now
        want = (min(min(q[0] - q[4], q[2] - q[5]) for q in c) - 0.16, min(min(q[1] - q[4], q[3] - q[5]) for q in c) - 0.12,
                max(max(q[0] + q[4], q[2] + q[5]) for q in c) + 0.16, max(max(q[1] + q[4], q[3] + q[5]) for q in c) + 0.16)
        want = (want[0] - self.x, want[1] - self.y, want[2] - self.x, want[3] - self.y)     # relative to him: no lag in the scroll
        if not self.box_s:
            self.box_s = [Spring(v, 12.0, 0.75) for v in want]
        self.box = tuple(s.step(v, dt) for s, v in zip(self.box_s, want, strict=True))

    def view(self, aspect: float) -> dict:
        """Everything the shaders need from the run, in metres from the screen's centre (the
        terrain as samples on a grid fixed in the world, so it never swims)."""
        vw = VIEW_H * aspect
        cx = self.cx
        cy = self.cam_y
        amp, t0 = self.shake
        age = self.t - t0
        cy += amp * math.exp(-age * 7.0) * math.sin(age * 55.0)
        n = min(TER_W, int((vw + 6.0) / DX) + 2)
        i0 = math.floor((cx - vw / 2 - 3.0) / DX)
        ref = self.sample(i0)
        ter = array("f", (self.sample(i) - ref for i in range(i0, i0 + n)))
        caps = self.caps_now or self.capsules()
        box = (self.box[0] + self.x - cx, self.box[1] + self.y - cy, self.box[2] + self.x - cx, self.box[3] + self.y - cy)
        # the sun: low on the right, half behind the far range
        sun = (vw * 0.26, VIEW_H * 0.07, VIEW_H * 0.165)
        # the path: ahead along the snow, or the arc still to fly and where it lands
        path = []
        if self.air:
            x0, y0, vy0, T = self.take
            t1 = self.air_t
            for i in range(PATH):
                tt = t1 + (T - t1) * i / (PATH - 1)
                path.append((x0 + self.vx * tt - cx, y0 + vy0 * tt - 0.5 * self.G * tt * tt - cy))
            land = (self.land_x - cx, self.ground(self.land_x) - cy, min(1.0, self.air_t * 4.0))
        else:
            for i in range(16):
                xx = self.x + 0.9 + self.vx * 0.075 * i
                path.append((xx - cx, self.ground(xx) + 0.05 - cy))
            land = (0.0, 0.0, 0.0)
        pb = (min(q[0] for q in path), min(q[1] for q in path), max(q[0] for q in path), max(q[1] for q in path))
        sprays = []
        for t0, wx, wy, st, dx, dy in self.sprays[-SPRAY:]:
            sprays.append((wx - cx, wy - cy, self.t - t0, st, dx, dy))
        ring = (0.0, 0.0, 0.0, 0.0)
        if self.ring and self.t - self.ring[0] < 1.6:
            ring = (self.ring[1] - cx, self.ring[2] - cy, self.t - self.ring[0], self.ring[3])
        gaps = [(a - cx, b - cx) for a, b in self.gaps[-4:]]
        if self.air:
            gaps.append((self.take[0] - cx, self.x - cx + 1.0))
        gaps = (gaps + [(1e5, 1e5)] * 4)[-4:]
        # snow layers: each depth drifts with the wind and moves against the camera as far as it is near
        layers = []
        span = (vw + 2.0, VIEW_H + 2.0)
        for k in range(4):
            z = 0.3 + 0.7 * k / 3.0
            ox = (-0.7 * self.t * (0.6 + 0.4 * z) - cx * z) % span[0]
            oy = (-1.1 * self.t * (0.5 + 0.5 * z) - cy * z) % span[1]
            layers.append((ox, oy))
        return {
            "cx": cx, "cy": cy, "ter": ter, "ter_x0": i0 * DX - cx, "ter_y": ref - cy,
            "par": ((cx * 0.02 * 0.14) % 64.0, (cx * 0.06 * 0.21) % 64.0, (cx * 0.15 * 0.33) % 64.0, cx % SNOW_WRAP),
            "sun": sun, "sun_phase": (self.t * SUN_DRIFT / SUN_BAR) % 1.0,
            "caps": [(c[0] - cx, c[1] - cy, c[2] - cx, c[3] - cy, c[4], c[5]) for c in caps],
            # the board's middle (its base is the side away from its up), its angle, his height over the snow
            "rider": ((caps[0][0] + caps[0][2]) / 2 - cx, (caps[0][1] + caps[0][3]) / 2 - cy, self.ang,
                      max(0.0, self.y - self.ground(self.x)) if self.air else 0.0),
            "head_up": self.head_up, "box": box, "path": path, "path_box": pb, "land": land, "ring": ring,
            "gaps": gaps, "trail_x": self.x - cx - 0.6, "sprays": sprays, "layers": layers,
            "speed": max(0.0, min(1.0, (self.vx - 9.0) / 7.0)) * self.music, "caps_eq": list(self.caps),
        }


def compile_program(header: str, vs: str, fs: str) -> int:
    """A linked program from a vertex and a fragment shader (header: the #version line and the
    precisions); RuntimeError with the driver's log if it won't build. The shaders are deleted once
    linked: the program keeps what it needs, and nothing is left behind when it is deleted."""
    def one(src, kind):
        sh = GL.glCreateShader(kind)
        GL.glShaderSource(sh, header + src)
        GL.glCompileShader(sh)
        if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
            log = GL.glGetShaderInfoLog(sh)
            GL.glDeleteShader(sh)
            raise RuntimeError(log.decode(errors="replace") if isinstance(log, bytes) else str(log))
        return sh
    v = one(vs, GL.GL_VERTEX_SHADER)
    try:
        f = one(fs, GL.GL_FRAGMENT_SHADER)
    except RuntimeError:
        GL.glDeleteShader(v)
        raise
    p = GL.glCreateProgram()
    GL.glAttachShader(p, v)
    GL.glAttachShader(p, f)
    GL.glLinkProgram(p)
    GL.glDeleteShader(v)
    GL.glDeleteShader(f)
    if not GL.glGetProgramiv(p, GL.GL_LINK_STATUS):
        log = GL.glGetProgramInfoLog(p)
        GL.glDeleteProgram(p)
        raise RuntimeError(log.decode(errors="replace") if isinstance(log, bytes) else str(log))
    return p


class Floats:
    """Float arrays for glUniform*fv, one per length, made once and refilled (glUniform copies them at
    once, so one serves every uniform of that length): a fresh ctypes array per uniform per frame was
    much of a frame's Python work."""

    def __init__(self):
        self._bufs: dict[int, object] = {}

    def __call__(self, values) -> object:
        values = values if isinstance(values, (list, tuple)) else list(values)
        n = len(values)
        buf = self._bufs.get(n)
        if buf is None:
            buf = self._bufs[n] = (GL.GLfloat * n)()
        buf[:] = values
        return buf


def _int(v) -> int:
    """One integer from glGetIntegerv, which hands a lone value back as itself or as an array of one."""
    try:
        return int(v)
    except TypeError:
        return int(v[0])


# the palette's steps each part is drawn in: name in the shader -> token in palette.json
COLOURS = {"uBg": "n1", "uBg2": "n2", "uN3": "n3", "uN4": "n4", "uN5": "n5", "uN6": "n6", "uN7": "n7",
           "uN9": "n9", "uN10": "n10", "uFg": "n12", "uA5": "a5", "uA7": "a7", "uAcc": "a9", "uA10": "a10",
           "uHead": "a11", "uA12": "a12"}


class PowderGL:
    """The scene's GL side: its programs, the terrain texture and the ranges' column texture. draw()
    needs a bound VAO; close() frees them."""

    def __init__(self, header: str):
        self.u = {}
        self.cols_size = None
        self.cols_tex = GL.glGenTextures(1)
        self.cols_fbo = GL.glGenFramebuffers(1)
        # the ranges are worked out once per column of pixels (a pass into a W x 2 float texture), not
        # for every pixel: that was most of the scene's cost. Where floats can't be drawn into, inline
        self.scene = self.cols = self.points = self.ter = None
        self.floats = Floats()
        try:
            self.baked = self._columns(64)
            self.scene = compile_program(header, VS, FS.replace("COLUMNS\n", COLUMNS_FETCH if self.baked else COLUMNS_INLINE))
            self.cols = compile_program(header, VS, COLUMNS_FS) if self.baked else None
            self.points = compile_program(header, POINTS_VS, POINTS_FS)
        except Exception:
            self.close()
            raise
        self.ter = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.ter)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_R32F, TER_W, 1, 0, GL.GL_RED, GL.GL_FLOAT, None)
        for k, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR),
                     (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)

    def _columns(self, w: int) -> bool:
        """(Re)make the column texture for a screen w pixels wide; False if it can't be drawn into.
        Leaves the framebuffer that was bound bound."""
        if self.cols_size == w:
            return True
        was = _int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        GL.glActiveTexture(GL.GL_TEXTURE4)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.cols_tex)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA32F, w, 2, 0, GL.GL_RGBA, GL.GL_FLOAT, None)
        for k, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST),
                     (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.cols_fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, self.cols_tex, 0)
        ok = GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) == GL.GL_FRAMEBUFFER_COMPLETE
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
        self.cols_size = w if ok else None
        return ok

    def close(self) -> None:
        """Free its GL objects (the context they were made in current)."""
        for p in (self.scene, self.cols, self.points):
            if p:
                GL.glDeleteProgram(p)
        texs = [t for t in (self.cols_tex, self.ter) if t]
        if texs:
            GL.glDeleteTextures(texs)
        if self.cols_fbo:
            GL.glDeleteFramebuffers(1, [self.cols_fbo])
        self.scene = self.cols = self.points = self.ter = self.cols_tex = self.cols_fbo = None
        self.u.clear()

    def loc(self, prog: int, name: str) -> int:
        k = (prog, name)
        if k not in self.u:
            self.u[k] = GL.glGetUniformLocation(prog, name)
        return self.u[k]

    def draw(self, w: float, h: float, px: float, dim: float, t: float, col: dict, f: dict, v: dict) -> None:
        """One frame: col maps COLOURS' names to rgb, f is the audio frame, v Powder.view(), t the
        shaders' clock (wall.py starts it from zero again now and then, where nobody sees it)."""
        F = self.floats
        scale = h / VIEW_H
        lv = (f.get("rlv") or [0.0] * 20)[:20]
        music = f.get("music", 0.0)
        if self.cols and self._columns(int(w)):
            was = _int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
            vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.cols_fbo)
            GL.glViewport(0, 0, int(w), 2)
            c = self.cols
            GL.glUseProgram(c)
            GL.glUniform2f(self.loc(c, "uRes"), w, h)
            GL.glUniform1f(self.loc(c, "uScale"), scale)
            GL.glUniform1f(self.loc(c, "uMusic"), music)
            GL.glUniform4f(self.loc(c, "uPar"), *v["par"])
            GL.glUniform1fv(self.loc(c, "uLv"), 20, F(lv))
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
            GL.glViewport(int(vp[0]), int(vp[1]), int(vp[2]), int(vp[3]))
        GL.glActiveTexture(GL.GL_TEXTURE4)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.cols_tex)
        GL.glActiveTexture(GL.GL_TEXTURE3)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.ter)
        ter = v["ter"]
        GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, len(ter), 1, GL.GL_RED, GL.GL_FLOAT, ter.tobytes())
        GL.glActiveTexture(GL.GL_TEXTURE0)
        p = self.scene
        GL.glUseProgram(p)
        U = lambda n: self.loc(p, n)  # noqa: E731
        GL.glUniform1i(U("uTer"), 3)
        if self.baked:
            GL.glUniform1i(U("uCols"), 4)
        GL.glUniform2f(U("uRes"), w, h)
        for n, val in (("uPx", px), ("uDim", dim), ("uTime", t), ("uScale", scale), ("uMusic", f.get("music", 0.0)),
                       ("uBass", f.get("bass", 0.0)), ("uHigh", f.get("high", 0.0)), ("uSpeed", v["speed"]),
                       ("uTerX0", v["ter_x0"]), ("uTerY", v["ter_y"]), ("uTerW", float(TER_W)),
                       ("uTrailX", v["trail_x"]), ("uBoxA", 1.0), ("uPathN", float(len(v["path"]))),
                       ("uSunPh", v["sun_phase"])):
            GL.glUniform1f(U(n), val)
        GL.glUniform4f(U("uPar"), *v["par"])
        GL.glUniform3f(U("uSun"), *v["sun"])
        GL.glUniform1fv(U("uLv"), 20, F(lv))
        GL.glUniform4f(U("uKickAge"), *f.get("ages", [99.0] * 4))
        GL.glUniform4f(U("uKickAmp"), *f.get("amps", [0.0] * 4))
        caps = v["caps"]
        GL.glUniform4fv(U("uBody"), BODY, F([c for q in caps for c in q[:4]]))
        GL.glUniform2fv(U("uRad"), BODY, F([c for q in caps for c in q[4:]]))
        GL.glUniform4f(U("uRider"), *v["rider"])
        sun = v["sun"]
        lx, ly = sun[0] - v["rider"][0], sun[1] - v["rider"][1]
        ln = math.hypot(lx, ly) or 1.0
        GL.glUniform4f(U("uHeadUp"), v["head_up"][0], v["head_up"][1], lx / ln, ly / ln)
        GL.glUniform4f(U("uBox"), *v["box"])
        path = v["path"] + [(0.0, 0.0)] * (PATH - len(v["path"]))
        GL.glUniform2fv(U("uPath"), PATH, F([c for q in path for c in q]))
        GL.glUniform4f(U("uPathBox"), *v["path_box"])
        GL.glUniform4f(U("uLand"), v["land"][0], v["land"][1], v["land"][2], 0.0)
        GL.glUniform4f(U("uRing"), *v["ring"])
        GL.glUniform4fv(U("uGap"), 4, F([c for g in v["gaps"] for c in (g[0], g[1], 0.0, 0.0)]))
        for n, rgb in col.items():
            GL.glUniform3f(U(n), *rgb)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

        q = self.points
        GL.glUseProgram(q)
        U = lambda n: self.loc(q, n)  # noqa: E731
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glUniform2f(U("uRes"), w, h)
        for n, val in (("uPx", px), ("uScale", scale), ("uTime", t), ("uMusic", f.get("music", 0.0)),
                       ("uHigh", f.get("high", 0.0)), ("uDim", dim)):
            GL.glUniform1f(U(n), val)
        GL.glUniform2fv(U("uLayer"), 4, F([c for q2 in v["layers"] for c in q2]))
        sp = (v["sprays"] + [(0.0, 0.0, 9.0, 0.0, 1.0, 0.0)] * SPRAY)[:SPRAY]
        GL.glUniform4fv(U("uSpray"), SPRAY, F([c for s in sp for c in s[:4]]))
        GL.glUniform2fv(U("uSprayDir"), SPRAY, F([c for s in sp for c in s[4:]]))
        GL.glUniform3f(U("uFg"), *col["uFg"])
        GL.glUniform3f(U("uHead"), *col["uHead"])
        GL.glDrawArrays(GL.GL_POINTS, 0, FLAKES + SPRAY * PER)
        GL.glDisable(GL.GL_BLEND)
