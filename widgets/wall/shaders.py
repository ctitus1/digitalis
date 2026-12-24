"""The rains' GLSL, the letters, and what the scenes' shaders have in common.

scenes.py draws the rains. Every other scene has a module of its own, and the effects of videos and
models are in looks/.
"""
from __future__ import annotations

from pathlib import Path

EGO_X = -1.75          # right-hand traffic: facing +z, -x is the driver's right
GLYPHS = [chr(c) for c in range(0xFF66, 0xFF9E)] + list("0123456789:.=*+-<>|")
ATLAS_COLS, CELL_PX = 10, 64


# ════════════════════════════════════════════════════════════════════ shaders
FULLSCREEN_VS = """
out vec2 vUV;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

# The scenes' dark base fades between two greys only a few 8-bit levels apart, which would show as
# bands about 100 px tall. Triangular noise of one step breaks them up. It stays fixed for each
# pixel, so that it doesn't shimmer, and comes from two hashes: interleaved-gradient noise left a
# diagonal hatch.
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

# The audio uniforms that the scenes share, filled from Audio.frame() in music.py.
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

# The waves of the Sound scenes. Each line is the spectrum of one moment, laid round the car (bass ahead,
# treble behind). It keeps that shape while it rolls outwards, so nothing in it flickers. One leaves
# every 16 rows of the history, which has 256 of them, so a line always reads the same row.
# The scene says where things are: S_HEAD (the history's newest row), S_MUSIC, S_PX, S_DIM, S_RES,
# S_CMAP(i), S_ACC, S_PALE and vec4 spot(vec2 from the car, height, out float seen).
WAVES, WAVE_STEPS = 15, 400             # lines, and pieces in each
WAVES_VS = f"const float STEPS = {WAVE_STEPS}.0;\n" + """
uniform bool uSheet;                    // the light that hangs from a line, or the line itself
out vec4 vCol;
out float vAcross;                      // the line: -1 to 1. The sheet: 0 at the ground to 1
vec2 moment(float turn, float row) {    // the level and the kick at a place of the round (0 to 1), eased between the bands
    float b = turn * 40.0 - 0.5, i = floor(b), u = b - i;
    float x = (i + u * u * (3.0 - 2.0 * u) + 0.5) / 40.0;
    vec2 v = vec2(0.0);
    for (int k = 0; k < 3; k++) v += textureLod(uHist, vec2(fract(x), (row - float(k) + 0.5) / 256.0), 0.0).rg;
    return v / 3.0;
}
void main() {
    float rows = mod(S_HEAD, 16.0) + 16.0 * float(gl_InstanceID), row = floor(S_HEAD - rows + 0.5), d = 3.5 + rows * 0.2;
    // It swells as it leaves the car, and lies down again before it is gone.
    float tall = 3.3 * smoothstep(3.0, 11.0, d) * mix(1.0, 0.18, smoothstep(14.0, 44.0, d));
    float show = smoothstep(3.6, 6.5, d) * smoothstep(48.0, 16.0, d) * S_MUSIC;
    float turn = float(gl_VertexID >> 1) / STEPS, seen, seen2, side = float(gl_VertexID & 1);
    float a = (0.5 - turn) * 6.2831853, a2 = a - 6.2831853 / STEPS;
    vec2 v = moment(turn, row), v2 = moment(turn + 1.0 / STEPS, row);
    float level = pow(v.r, 0.75), level2 = pow(v2.r, 0.75);
    vec4 p = spot(d * vec2(sin(a), cos(a)), 0.05 + tall * level, seen), q = spot(d * vec2(sin(a2), cos(a2)), 0.05 + tall * level2, seen2);
    vec3 lit = mix(S_ACC, S_PALE, 0.35);
    vec3 c = mix(mix(S_CMAP(5), lit, smoothstep(0.02, 0.40, level)), S_PALE, 0.75 * smoothstep(0.5, 0.95, level) + 0.25 * v.g);
    show *= seen * S_DIM;
    if (show < 0.004 || p.w < 0.6 || q.w < 0.6) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); vCol = vec4(0.0); vAcross = 0.0; return; }
    if (uSheet) {
        vCol = vec4(lit, show * (0.02 + 0.17 * level) * mix(0.25, 1.0, smoothstep(9.0, 22.0, p.w))); vAcross = side;
        gl_Position = side > 0.5 ? p : spot(d * vec2(sin(a), cos(a)), 0.03, seen);
        return;
    }
    vec2 way = q.xy / q.w * S_RES - p.xy / p.w * S_RES;
    way = dot(way, way) > 1e-6 ? normalize(way) : vec2(1.0, 0.0);
    vAcross = side * 2.0 - 1.0;
    float wide = clamp(46.0 / p.w, 1.2, 2.6) * S_PX * (0.8 + 0.6 * level + 0.3 * v.g);     // half of it, with its glow, is 2.5 times this
    p.xy += vec2(-way.y, way.x) * vAcross * 2.5 * wide / S_RES * p.w;
    vCol = vec4(c, show * (0.34 + 0.66 * smoothstep(0.0, 0.35, level)));
    gl_Position = p;
}
"""
# `HIDDEN` is the scene's own test for what stands before the line.
WAVES_FS = """
in vec4 vCol;
in float vAcross;
out vec4 outColor;
uniform bool uSheet;
void main() {
    if (HIDDEN) discard;
    float x = abs(vAcross) * 2.5;
    float a = uSheet ? vAcross * vAcross : smoothstep(1.0, 0.35, x) + 0.20 * exp(-x * x * 0.7) * (1.0 - abs(vAcross));
    a = min(a, 1.0) * vCol.a;
    outColor = vec4(vCol.rgb * a, a);
}
"""

# ------------------------------------------------------------- the two glyph scenes, in two passes
# Apart from the glyph's own pixels, all is the same for a whole glyph cell. A first pass works it out
# into a texture of one texel a cell: the near rain's from row 0, the far rain's from uFarRow. The
# full-screen pass looks it up. That takes 0.5 ms of GPU a frame for the rain and 1.8 for the
# equaliser, a single pass 2.8 and 3.8. Without such a texture, CELL is the function itself.
GLYPH_GRID = """
uniform vec2 uRes;
uniform float uPx;
uniform vec2 uCell, uFar;            // a cell of the near rain and of the far one (whole px)
uniform float uFarRow;
"""
# The letters and the streams are in a library of the effects, so that a video written in code has the
# same rain as the scenes.
GLYPH_LIB = """
uniform float uGlyphs;
uniform sampler2D uAtlas;
uniform vec2 uAtlasGrid;
""" + (Path(__file__).parent / "looks" / "lib" / "rain.glsl").read_text()
CELLS_MAIN = """
out vec4 outCell;
void main() { outCell = cellAt(floor(gl_FragCoord.xy)); }
"""
SHOW_HEAD = DITHER + """
in vec2 vUV;
out vec4 outColor;
uniform float uDim;
uniform float uShow;                 // the glyphs: faded out and in for a clock restart (FADE)
uniform vec3 uBg, uBg2, uGlyph, uHead;
"""
CELL_LOOKUP = """
uniform highp sampler2D uCells;
uniform float uTime, uBass, uMusic;  // in a single pass, the cells' half has them
#define CELL(id) texelFetch(uCells, ivec2(id), 0)
"""
CELL_INLINE = "#define CELL(id) cellAt(id)\n"

# ---------------------------------------------------------------- soundbar (an equaliser on wet ground)
# The 20 bands stand on a line, bass on the left. Rain falls behind them and in the gaps between. Each
# of its columns lands on a place of its own, makes a ring there and is mirrored.
# The cell texture goes on after the far rain. The bars' letters start at uBarRow, top row first. The
# row uLandRow has the last landing of each column of the near rain.
SOUNDBAR_GRID = """
#ifndef BARS                          // once, where both halves are one shader
#define BARS
uniform vec4 uBars;                  // the first bar's left edge, the ground line, a letter's size (px)
uniform vec4 uBarN;                  // letters from bar to bar, uBarRow, uLandRow, the height of a full bar (px)
uniform float uHorizon;              // px
#endif
"""
SOUNDBAR_CELLS = SOUNDBAR_GRID + """
uniform float uFlow;
// a column's stream: how far it has fallen, its length and its cycle (rows), and its speed
vec4 streamOf(float s, float rows, bool far) {
    float len = mix(8.0, 26.0, h11(s * 1.8 + 0.3)), sp = mix(0.5, 1.3, h11(s));
    float span = rows + len + mix(10.0, far ? 40.0 : 60.0, h11(s * 4.5 + 0.7));
    return vec4(mod(uFlow * sp * (far ? 0.9 : 1.0) + h11(s + 5.3) * span, span), len, span, sp);
}
// Two letters on top of each other are a smudge, so the far rain leaves out what the near rain covers:
// what is left of a far letter `d` rows behind a near stream's head, `len` long (rows)
float hidden(float d, float len) {
    return d < -0.8 || d >= len ? 1.0 : 1.0 - smoothstep(0.01, 0.12, pow(1.0 - max(d, 0.0) / len, 2.0));
}
// a cell. x: its glyph; y: how bright; z: a stream's head; w: where the column meets the ground (px).
// A cell of the landings. x: seconds since; y: how strong; z: how far down the screen's depth; w: as above
vec4 cellAt(vec2 id) {
    if (id.y >= uBarN.y && id.y < uBarN.z) {
        // the bars' letters: rain runs down through them, so that they shimmer slowly. The last
        // PEAK_ROWS are the peak's, with its trail
        vec2 at = vec2(id.x, id.y - uBarN.y);                          // rows from the bar's top
        float run = 0.0;
        for (int i = 0; i < 2; i++) {
            float s = at.x * 1.9 + float(i) * 41.3, span = mix(16.0, 34.0, h11(s + 2.3));
            float d = mod(uFlow * mix(0.35, 0.8, h11(s)) + h11(s + 5.1) * span - at.y, span);
            run = max(run, smoothstep(0.0, 0.6, d) * pow(1.0 - d / span, 3.0));
        }
        return vec4(glyphIndex(at + 311.0, uTime * 0.6), run, 0.0, 0.0);
    }
    bool land = id.y >= uBarN.z, far = !land && id.y >= uFarRow;
    vec2 c = far ? uFar : uCell;
    if (far) id.y -= uFarRow;
    float s = id.x * 1.7 + (far ? 97.3 : 0.0);
    float rows = uRes.y / c.y;
    vec4 st = streamOf(s, rows, far);
    float len = st.y;
    // where it lands: behind the bars, or in front of them if it falls through a gap
    float place = h11(s + 11.9);
    float ground = mix(uBars.y + 0.15 * (uHorizon - uBars.y), uHorizon, far ? 0.55 + 0.45 * place : 0.8 * place);
    if (!far) {
        float x = (id.x + 0.5) * c.x - uBars.x, wide = uBarN.x * uBars.z;
        float in_ = mod(x, wide) - (uBarN.x - 1.0) * uBars.z;
        bool gap = x < -c.x || x > 20.0 * wide || (in_ > 0.3 * c.x && in_ < uBars.z - 0.3 * c.x);
        if (gap && place > 0.25) ground = uBars.y * mix(0.12, 0.85, fract(place * 7.0));
    }
    ground = c.y * floor(ground / c.y);
    float at = (uRes.y - ground) / c.y;                                  // the row it lands on
    if (land) {
        float since = st.x - at;
        if (since < 0.0) since += st.z;                                  // the drop before this one
        return vec4(since / (9.0 * st.w), 1.0, clamp(1.0 - ground / uHorizon, 0.0, 1.0), ground);
    }
    float d = st.x - (rows - id.y);
    if (d < 0.0 || d >= len) return vec4(0.0, 0.0, 0.0, ground);
    float in1 = smoothstep(0.0, 0.35, d);
    if (far) {                                                           // the near rain hides it, a letter at a time
        vec2 over = floor((id + 0.5) * uFar / uCell);
        vec4 near = streamOf(over.x * 1.7, uRes.y / uCell.y, false);
        in1 *= hidden(near.x - (uRes.y / uCell.y - over.y), near.y);
    }
    return vec4(glyphIndex(id + (far ? 503.0 : 0.0), uTime), pow(1.0 - d / len, 2.0) * in1,
                in1 * (1.0 - smoothstep(0.9, 1.25, d)), ground);
}
"""
PEAK_ROWS = 4                        # of cells, for a peak's letter and its trail
SOUNDBAR_SHOW = SOUNDBAR_GRID + f"const float PEAK = {PEAK_ROWS:.1f};\n" + """
uniform float uBar[20], uCap[20], uFall[20];     // a band's height, its peak, and seconds since that let go
uniform vec2 uSplash[20];                        // since its drops landed (s), and how hard

float hash1(float p) { p = fract(p * 0.1031); p *= p + 33.33; p *= p + p; return fract(p); }

// A ring on the ground round `at`, `age` seconds old. y counts as four times as far, for the angle.
float ring(vec2 d, float age, float size) {
    float r = length(d * vec2(1.0, 4.0)), grow = size * (1.0 - exp(-age * 2.4));
    float edge = (r - grow) / (1.6 * uPx + 0.05 * grow);
    return exp(-edge * edge) * exp(-age * 3.0);
}

// How much of a rain letter at `at` (its middle, px) the bars leave. They hide it whole: an edge
// through a letter leaves crumbs beside the bar.
float clearOf(vec2 at, vec2 cell) {
    float ink = 0.3 * cell.x, wide = uBarN.x * uBars.z, x = at.x - uBars.x + ink, b = floor(x / wide);
    if (b < 0.0 || b > 19.0 || x - b * wide > wide - uBars.z + 2.0 * ink) return 1.0;
    return smoothstep(-0.5, 0.3, (at.y - uBars.y - uBar[int(b)] * uBarN.w) / cell.y);
}

// The rain of one layer at p. The column's own ground mirrors it.
vec2 rainAt(vec2 p, vec2 cell, float row0, float mirror) {
    vec2 id = floor(p / cell);
    float ground = CELL(vec2(id.x, row0)).w, k = 1.0;
    if (p.y < ground) {
        k = mirror * exp(-(ground - p.y) / (0.05 * uRes.y));
        p.y = 2.0 * ground - p.y;
        id.y = floor(p.y / cell.y);
    }
    if (k < 0.01) return vec2(0.0);
    vec4 c = CELL(id + vec2(0.0, row0));
    if (c.y < 0.004) return vec2(0.0);
    if (p.y > uBars.y && k == 1.0) k = clearOf((id + 0.5) * cell, cell);
    if (k < 0.01) return vec2(0.0);
    vec2 local = fract(p / cell);
    return glyphAt(c.x, vec2(local.x, 1.0 - local.y), cell, k < 1.0 ? 1.6 : 1.0) * k * c.yz;
}

// The bars at a height y over the ground: how much letter (x), how near its colour is to the head's
// (y), and how much of the rain it hides (z).
vec3 barAt(float x, float y, float soft) {
    float col = floor((x - uBars.x) / uBars.z), b = floor(col / uBarN.x), in_ = col - b * uBarN.x;
    if (b < 0.0 || b > 19.0 || in_ > uBarN.x - 1.5) return vec3(0.0);
    int i = int(b);
    float full = uBarN.w, top = uBar[i] * full, peak = uBarN.z - PEAK;      // the peak's first row of cells
    float lx = fract((x - uBars.x) / uBars.z);
    float awake = mix(0.7, 1.0, uMusic) * uShow, warm = mix(0.45, 1.0, uMusic);     // in silence dim, and in the accent alone
    if (y < top) {
        // The letters hang from the top and move with it, so a bar rises out of the ground whole. Like
        // a stream it is brightest at its head; its foot is lost in the ground.
        float from = (top - y) / uBars.w;
        vec4 c = CELL(vec2(col, min(uBarN.y + floor(from), peak - 1.0)));
        float near = exp(-from / 2.8);
        float hit = uSplash[i].y * exp(-uSplash[i].x * 6.0) * exp(-from / 1.2);
        float lit = awake * (0.11 + 0.12 * y / full + 0.32 * c.y + 0.6 * near) + 0.3 * hit;
        return vec3(block(c.x, vec2(lx, fract(from)), uBars.zw, soft) * min(lit, 1.0) * smoothstep(0.0, 1.8 * uBars.w, y),
                    clamp(warm * (0.05 + 0.75 * near + 0.25 * c.y) + hit, 0.0, 1.0), 1.0);
    }
    // The peak: a row of letters on the bar. Let go, each falls on its own, with a short trail.
    float t = max(0.0, uFall[i] - 0.2 * hash1(col * 3.7 + 1.0));
    float at = uCap[i] * full - 0.8 * full * t * t + 2.0 * uPx;
    float n = floor((y - at) / uBars.w), v = min(1.0, t * 2.2);
    if (n < 0.0 || n >= PEAK || at < top - 0.6 * uBars.w) return vec3(0.0);
    float k = awake * (n < 1.0 ? 1.0 : v * 0.5 * pow(0.5, n - 1.0));
    if (k < 0.01) return vec3(0.0);
    return vec3(block(CELL(vec2(col, peak + n)).x, vec2(lx, 1.0 - fract((y - at) / uBars.w)), uBars.zw, soft) * k, warm * (1.0 - 0.3 * n), min(1.0, 4.0 * k));
}

void main() {
    vec2 p = floor(vUV * uRes) + 0.5;
    float down = uBars.y - p.y;                                           // px below the bars' ground line
    vec3 trail = mix(uGlyph, uHead, 0.22);
    // the air, and a little light where it meets the ground
    float mist = exp(-abs(p.y - uHorizon) / (0.10 * uRes.y));
    vec3 col = mix(uBg, uBg2, clamp(0.45 * vUV.y + 0.9 * mist, 0.0, 1.0));
    col = mix(col, uGlyph, 0.022 * mist);

    // rings on the ground, and how far they push what is mirrored in it
    float rings = 0.0;
    if (p.y < uHorizon) {
        float c0 = floor(p.x / uCell.x);
        for (float i = -5.0; i <= 5.0; i += 1.0) {
            float c = c0 + i;
            if (c < 0.0 || c * uCell.x > uRes.x) continue;
            vec4 l = CELL(vec2(c, uBarN.z));
            if (l.x < 1.6) rings += ring(p - vec2((c + 0.5) * uCell.x, l.w), l.x, uCell.x * mix(2.0, 5.0, l.z)) * mix(0.35, 0.8, l.z);
        }
        rings *= uShow;
        float wide = uBarN.x * uBars.z, b0 = floor((p.x - uBars.x) / wide);
        for (float i = -1.0; i <= 1.0; i += 1.0) {
            float b = b0 + i;
            if (b < 0.0 || b > 19.0) continue;
            vec2 s = uSplash[int(b)];
            if (s.x < 1.6) rings += s.y * ring(p - vec2(uBars.x + (b + 0.5) * wide - 0.5 * uBars.z, uBars.y - 0.1 * uBars.w), s.x, 0.75 * wide);
        }
    }

    vec3 bar;
    float shade = 1.0;
    if (down > 0.0) {
        float deep = down / uBars.y;
        float sway = (sin(down * 0.045 / uPx - uTime * 1.3) + sin(down * 0.021 / uPx + uTime * 0.7)) * uPx
                     * deep * (2.0 + 5.0 * uBass * uMusic) + rings * 7.0 * uPx;
        bar = barAt(p.x + sway, down * 1.35 + rings * 5.0 * uPx, 1.8 + 5.0 * deep);
        shade = 0.36 * pow(1.0 - deep, 2.0);
    } else {
        bar = barAt(p.x, -down, 1.0);
    }

    float solid = bar.z * (down > 0.0 ? 2.0 * shade : 1.0);
    vec2 back = rainAt(p, uFar, uFarRow, 0.25) * 0.4;
    col = mix(col, trail, back.x * uShow * (1.0 - solid));
    col = mix(col, uHead, back.y * 0.6 * uShow * (1.0 - solid));
    vec2 rain = rainAt(p, uCell, 0.0, 0.45);
    col = mix(col, trail, rain.x * 0.8 * uShow * (1.0 - solid));
    col = mix(col, uHead, rain.y * 0.9 * uShow * (1.0 - solid));
    col = mix(col, mix(trail, uHead, bar.y), bar.x * shade);
    col = mix(col, trail, min(1.0, rings) * 0.5 * (down > 0.0 ? 1.0 : 1.0 - solid));     // behind the bars, or before them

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
// a column's place in the bands: how loud there (x), how far fallen (y), its band (z), how far to the next (w)
vec4 bandAt(float col, float cols) {
    float bx = clamp((col + 0.5) / cols * (BANDS - 1.0), 0.0, BANDS - 1.0);
    int k = int(min(floor(bx), BANDS - 2.0));
    float f = bx - float(k);
    f = f * f * (3.0 - 2.0 * f);
    return vec4(mix(uLv[k], uLv[k + 1], f), mix(uRF[k], uRF[k + 1], f), float(k), f);
}
// a cell. x: its glyph; y: how bright its trail is; z: its head; w: how far its tint leans to the
// head's colour (the mode's tint, warmer when loud)
vec4 cellAt(vec2 id) {
    bool far = id.y >= uFarRow;
    if (far) id.y -= uFarRow;
    vec2 c = far ? uFar : uCell;
    float rows = uRes.y / c.y, row = rows - id.y;
    float cols = uRes.x / c.x;
    vec4 band = bandAt(id.x, cols);
    float lv = band.x, flow = band.y, f = band.w;
    int k = int(band.z);

    if (far) {                      // one stream in two columns of three, small and slow, and the same music
        if (h11(id.x * 3.7 + 0.9) > 0.66) return vec4(0.0);
        float hd = 0.0, inten = stream(id.x + 0.37, 5.0, row, rows, flow * 0.85, mix(0.85, 1.7, lv), hd);
        if (inten <= 0.0) return vec4(0.0);
        // Two letters on top of each other are a smudge: it leaves out what a near stream covers.
        vec2 over = floor((id + 0.5) * uFar / uCell);
        float r = uRes.y / uCell.y;
        vec4 b = bandAt(over.x, uRes.x / uCell.x);
        float free = 1.0 - smoothstep(0.01, 0.12, nearAt(over.x, r - over.y, r, b.y, b.x, 1.0).x);
        return vec4(glyphIndex(id + 503.0, uTime), inten * (0.24 + 0.3 * lv) * free, hd * (0.3 + 0.25 * lv) * free, 0.1 + 0.2 * lv);
    }

    vec2 lit = nearAt(id.x, row, rows, flow, lv, 1.0);
    float inten = lit.x, head = lit.y;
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
    vec2 frag = floor(vUV * uRes) + 0.5;
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6);
    for (int i = 0; i < 2; i++) {                                       // the far rain, then the near
        vec2 c = i == 0 ? uFar : uCell;
        vec4 k = CELL(floor(frag / c) + vec2(0.0, i == 0 ? uFarRow : 0.0));
        if (k.y + k.z < 0.004) continue;                                // most of the screen
        vec2 local = fract(frag / c);
        float g = glyphAt(k.x, vec2(local.x, 1.0 - local.y), c, 1.0);
        col = mix(col, mix(uGlyph, uHead, k.w), g * k.y * uShow);
        col = mix(col, uHead, g * k.z * uShow);
    }
    vec2 ndc = vUV * 2.0 - 1.0;
    col *= 1.0 - 0.3 * dot(ndc * 0.75, ndc * 0.75);
    outColor = vec4(dither8(col * uDim), 1.0);
}
"""


# A scene of letters: what works out its cells, and what draws them.
GLYPH_SCENES = {"rain": (RAIN_CELLS, RAIN_SHOW), "soundbar": (SOUNDBAR_CELLS, SOUNDBAR_SHOW)}


def glyph_scene(cells: str, show: str) -> tuple[str, str, str]:
    """Return a glyph scene's fragment shaders: per cell, full-screen, and both as one pass."""
    time = "uniform float uTime;\n"
    return (HASH + AUDIO + GLYPH_GRID + GLYPH_LIB + time + cells + CELLS_MAIN,
            HASH + GLYPH_GRID + GLYPH_LIB + SHOW_HEAD + CELL_LOOKUP + show,
            HASH + AUDIO + GLYPH_GRID + GLYPH_LIB + time + cells + SHOW_HEAD + CELL_INLINE + show)
