"""FIELD: the solar wind parts round the magnetic field of a planet, drawn as dotted lines.

Every point is worked out in the vertex shader from its number, and nothing is stored for it. The wind
takes the streamlines of a flow with a source at the planet. That keeps a hollow clear: its nose is
`k` from the planet, and its tail grows 4 k wide. The field lines are a dipole's, bent to fit inside.
The sheet is the plane of the dipole's equator, bent in the same way: it lies in the middle of the tail.

Music is the weather. Bass presses the nose in, against a spring. A kick is a gust: its light strikes
the nose at once, the dent follows within a tenth of a second, and both run down the tail. The spectrum
runs along the field lines from the poles, bass on the outer shells. It also stands round each pole as
an aurora and drifts down the sheet, bass in the middle. Now and then, in silence too, a front of light
runs up the tail to the planet, and the aurora flares (Field.storm).

Units are the planet's radii, with the planet at the origin: x downwind, y up, z to the viewer. Field
keeps the phases in doubles and wraps each after whole turns, so nothing drifts or jumps. Each packet of
light has one of ten clocks and is drawn from its number, so the picture doesn't come round again.

Entry points: Field (the state, no GL) and FieldGL (one screen's GL).
"""
from __future__ import annotations

import math

from OpenGL import GL

from base import camera
from gl import Floats, compile_program
from shaders import DITHER, FULLSCREEN_VS, HASH

NOSE = 4.2                        # the boundary's distance from the planet in calm wind
TILT = 20.0                       # degrees the magnetic axis leans, as the theme's edges do
# The camera's angle (degrees, across the screen's short side) and its distance.
FOV, DIST = 31.0, 23.5
WIND_LINES, WIND_STEP = 230, 0.092      # streamlines, and the way between two dots on one
SHELLS = (1.7, 2.4, 3.4, 4.9, 7.2, 11.0, 18.0, 34.0)   # the field lines' reach, before they are bent
MERIDIANS = 18
# Dots on a line of each shell: as close as the wind's, but no more than this.
ALONG = [min(560, int(2.76 * s * math.sqrt(1.0 - 1.0 / s) / 0.078)) for s in SHELLS]
SHEET = (64, 90)                  # rings, dots on each
AURORA = (2, 260, 8)              # poles, places round each, dots in a ray
GUSTS = 8
GUST_SPEED = 9.5                  # radii a second
GUST_END = 24.0
# Seconds for a packet of light to run its line, one clock each. The wind has the first half.
PERIODS = (6.13, 7.07, 7.79, 8.71, 9.67, 9.41, 11.83, 14.29, 16.87, 19.73)
PASSES = 1024                     # a clock's turns are counted up to this
STORM = 2.6                       # seconds for a front to come up the tail


BACK_FS = DITHER + HASH + f"const int GUSTS = {GUSTS};\n" + """
in vec2 vUV;
out vec4 outColor;
uniform vec3 uBg, uBg2, uN4, uN6, uN9, uFg, uAcc, uHead;
uniform vec2 uRes;
uniform float uDim, uNose, uTan, uSpin, uOval;
uniform vec3 uEye, uR, uU, uF, uStorm;
uniform mat3 uAxes;
uniform vec3 uGust[GUSTS];
uniform int uGusts;
const float ROWS = 50.0, PI = 3.1415927;
const vec3 SUN = vec3(-0.86, 0.17, 0.48);   // turned to the viewer a little, so that more of the day shows

float noise(vec3 p) {
    vec3 i = floor(p), f = p - i;
    f = f * f * (3.0 - 2.0 * f);
    vec4 n = i.x + i.y * 57.0 + i.z * 113.0 + vec4(0.0, 57.0, 113.0, 170.0);
    vec4 e = mix(vec4(h11(n.x), h11(n.y), h11(n.z), h11(n.w)),
                 vec4(h11(n.x + 1.0), h11(n.y + 1.0), h11(n.z + 1.0), h11(n.w + 1.0)), f.x);
    vec2 g = mix(e.xz, e.yw, f.y);
    return mix(g.x, g.y, f.z);
}
// The planet at p, a point of the unit sphere: rows of lit cells, larger on land. px is a pixel there.
vec3 planet(vec3 p, float face, float px) {
    vec3 q = p * uAxes;                                    // in its own frame
    float cs = cos(uSpin), sn = sin(uSpin);
    vec3 g = vec3(cs * q.x + sn * q.z, q.y, cs * q.z - sn * q.x);
    float row = floor(acos(clamp(g.y, -1.0, 1.0)) / PI * ROWS), co = (row + 0.5) / ROWS * PI;
    float n = max(3.0, floor(2.0 * ROWS * sin(co) + 0.5)), shift = 0.5 * mod(row, 2.0);
    float lon = (floor(atan(g.z, g.x) / (2.0 * PI) * n + shift) + 0.5 - shift) / n * 2.0 * PI;
    vec3 c = vec3(sin(co) * cos(lon), cos(co), sin(co) * sin(lon));
    float land = noise(c * 2.2 + 7.3) + 0.5 * noise(c * 4.3 + 2.0) + 0.27 * noise(c * 8.7) - 0.86
               + 0.5 * smoothstep(0.90, 0.95, abs(c.y));   // ice at the poles, inside the aurora
    float sun = dot(p, SUN), day = smoothstep(-0.10, 0.85, sun);
    float solid = smoothstep(-0.02, 0.05, land), id = h11(row * 71.0 + floor(lon * 40.0) + 9.0);
    float cell = PI / ROWS, aa = 0.75 * px / max(face, 0.16);
    float r = cell * mix(0.14, 0.21 + 0.15 * day + 0.05 * id, solid);
    float lit = smoothstep(r + aa, r - aa, length(g - c)) * smoothstep(0.0, 0.25, face);
    vec3 col = mix(uBg * 0.50, uN4, day * 0.42) * (0.75 + 0.25 * face);
    col = mix(col, mix(uN6, uFg, day * (0.45 + 0.45 * id)), lit * mix(0.10 + 0.30 * day, 0.13 + 0.87 * day, solid));
    // towns on the night side
    float town = solid * step(0.70, id) * smoothstep(0.02, -0.20, sun) * step(abs(c.y), 0.86);
    col = mix(col, uAcc, town * lit * 0.85);
    // the aurora's light on the ground
    float ring = (acos(clamp(abs(q.y), 0.0, 1.0)) - uOval) / 0.075;
    return col + uAcc * exp(-ring * ring) * (0.10 + 0.35 * uStorm.z) * (0.3 + 0.7 * lit);
}
void main() {
    vec2 ndc = vUV * 2.0 - 1.0;
    vec3 col = mix(uBg, uBg2, 0.55 * exp(-dot(ndc * vec2(0.9, 1.1), ndc * vec2(0.9, 1.1))));
    // The hollow that the field keeps clear in the wind, cut through the planet, and the wind piled
    // up along its boundary. The gusts light it as they pass.
    vec3 rd = uF + ndc.x * uTan * uRes.x / uRes.y * uR + ndc.y * uTan * uU;
    vec2 at = (uEye - rd * (uEye.z / rd.z)).xy;
    float r = length(at), press = 0.0, lit = 0.0, shape = inversesqrt(max(0.5 - 0.5 * at.x / r, 2e-3));
    // Only near the boundary does a gust show: elsewhere its sums are left out.
    float calm = r - uNose * shape;
    int gusts = calm > -0.16 * uNose * shape - 1.2 && calm < 9.0 ? uGusts : 0;
    for (int i = 0; i < gusts; i++) {
        float x = at.x - uGust[i].x + uNose;
        // one exp for both sides: a driver works out both ways of a choice
        press += uGust[i].z * exp(-x * x * (x < 0.0 ? 0.07 : 0.14));
        lit += uGust[i].y * exp(x < 0.0 ? x * 0.45 : -x * x * 1.2);
    }
    float edge = uNose * (1.0 - 0.12 * min(press, 1.2)) * shape;
    float off = (r - edge) * inversesqrt(1.0 + max(at.x + uNose, 0.0) * 0.12);
    float pile = off < 0.0 ? exp(off * 3.2) : exp(-off * 0.62);
    float along = exp(-max(at.x + uNose, 0.0) * 0.10);
    col = mix(col, uBg * 0.80, smoothstep(0.35, -0.35, off) * 0.75 * (0.35 + 0.65 * along));
    col += (uN4 * 0.42 + uAcc * 0.10 * min(lit, 1.2)) * pile * along;

    vec3 ray = normalize(rd);
    float b = -dot(uEye, ray), miss = sqrt(max(dot(uEye, uEye) - b * b, 0.0));
    float px = 2.0 * uTan * b / uRes.y, over = (miss - 1.0) / px;      // pixels outside its edge
    if (b > 0.0 && miss < 1.25) {
        vec3 p = normalize(uEye + ray * (b - sqrt(max(1.0 - miss * miss, 0.0))));
        float sun = smoothstep(-0.25, 0.9, dot(p, SUN));
        vec3 air = mix(uN6, uN9, sun);
        if (over < 1.0) {
            float face = sqrt(max(1.0 - miss * miss, 0.0));
            vec3 ball = planet(p, face, px);
            ball = mix(ball, air, pow(1.0 - face, 4.0) * (0.22 + 0.55 * sun));      // the air at its edge
            col = mix(col, ball, clamp(0.5 - over, 0.0, 1.0));
        }
        col += air * exp(-max(miss - 1.0, 0.0) * 26.0) * smoothstep(-0.5, 1.0, over) * (0.07 + 0.27 * sun);
    }
    col *= 1.0 - 0.24 * dot(ndc * 0.75, ndc * 0.75);
    outColor = vec4(dither8(col * uDim), 1.0);
}
"""

POINTS_VS = HASH + f"""
const int SHELLS = {len(SHELLS)}, MERIDIANS = {MERIDIANS};
const int RINGS = {SHEET[0]}, RING_DOTS = {SHEET[1]};
const int AUR_ROUND = {AURORA[1]}, AUR_UP = {AURORA[2]};
const int GUSTS = {GUSTS}, CLOCKS = {len(PERIODS)};
const float GUST_SPEED = {GUST_SPEED}, WIND_STEP = {WIND_STEP}, PASSES = {PASSES}.0;
const float SHELL[SHELLS] = float[SHELLS]({', '.join(str(s) for s in SHELLS)});
""" + """
uniform int uPart;               // 0 the wind, 1 a shell of the field, 2 the sheet, 3 the aurora
uniform int uShell, uAlong;      // which shell, and the dots on each line
uniform int uGusts;
uniform mat4 uVP;
uniform vec3 uEye, uFocus;       // the camera, and the way it looks
uniform mat3 uAxes;              // the planet's own frame: its magnetic axis is y
uniform float uDist, uPx, uDotPx, uDim, uShow;
uniform float uNose, uDots, uSpin, uOval;
uniform vec2 uSpan;              // where the wind begins and ends
uniform vec2 uClock[CLOCKS];     // each clock: its turn (0 to 1), and the turns before it
uniform vec3 uGust[GUSTS];       // each gust: how far down the tail it is, its light, its pressure
uniform vec3 uStorm;             // the front in the tail: where it is, its light, the aurora's flare
uniform float uMusic;
uniform sampler2D uHist;         // Audio.hist: R is the spectrum, a row for each 60th of a second
uniform float uHistHead;
uniform vec3 uN6, uN9, uFg, uA7, uAcc, uHead, uA12;
out vec4 vCol;
flat out vec3 vDot;              // in pixels: the sprite's size, the dot's radius, how soft its edge is
const float TAU = 6.2831853;

// the level of a band (0 bass, 1 treble) of one channel, `ago` seconds ago; the treble is lifted
float heard(float b, float side, float ago) {
    float x = side < 0.0 ? 19.5 - 19.0 * b : 20.5 + 19.0 * b;
    return textureLod(uHist, vec2(x / 40.0, (uHistHead - ago * 60.0 + 0.5) / 256.0), 0.0).r * (0.8 + 1.7 * b) * uMusic;
}
// how hard the gusts press at x, and how brightly their fronts shine there
vec2 gust(float x) {
    vec2 g = vec2(0.0);
    for (int i = 0; i < uGusts; i++) {
        float d = x - uGust[i].x + uNose;
        g += uGust[i].zy * exp(vec2(-d * d * (d < 0.0 ? 0.07 : 0.14), d < 0.0 ? d * 0.5 : -d * d * 2.2));
    }
    return min(g, vec2(1.2, 1.5));
}
float nose(float press) { return uNose * (1.0 - 0.12 * press); }
float front(float x) {
    float d = x - uStorm.x;
    return uStorm.y * exp(d > 0.0 ? -d * 0.55 : -d * d * 2.5);
}

// Light that runs along a line: its tail, and its head. s is the place on the line in turns, from the
// clock's number and the line's own start. Each pass has a brightness and a length; some are dark.
// It rises over the way between three dots (gap, in turns), or each would light up in one frame.
vec2 packet(float s, int clock, float start, float len, float gap) {
    vec2 c = uClock[clock];
    float v = c.x + start - s, n = mod(c.y + floor(v), PASSES), d = fract(v);
    float h = h11(n * 1.37 + start * 91.0);
    len *= 0.6 + 0.9 * h11(n * 2.11 + start * 57.0);
    return vec2(exp(-d / len), exp(-d * d / (len * len * 0.012))) * smoothstep(0.22, 0.75, h) * (0.65 + 0.35 * h) * smoothstep(0.0, 3.0 * gap, d);
}

// a streamline that comes in at distance `far` from the axis, at x: its distance there
float stream(float far, float x, float k) {
    float u = far * far + (x > 0.0 ? 4.0 : 1.0) * k * k;
    for (int i = 0; i < 6; i++) {
        float r2 = x * x + u, r = sqrt(r2);
        float g = u - far * far - 2.0 * k * k * (1.0 + x / r);
        u = max(u - g / max(1.0 + k * k * x / (r2 * r), 0.35), far * far * 0.9 + 1e-3);
    }
    return sqrt(u);
}
// a dipole's point, bent to lie inside the boundary and drawn out downwind
vec3 bend(vec3 p, float k) {
    float r = length(p), c = p.x / r;
    float edge = 0.95 * k / sqrt(max(0.5 - 0.5 * c, 1e-3));
    float t = r / edge;
    vec3 q = p / pow(1.0 + t * t * t, 1.0 / 3.0);
    // the night side: the leaning equator turns into the wind, and the field is drawn out to a tail
    float d = max(q.x + 0.2, 0.0);
    d *= d / (d + 2.2);                                   // it begins without a crease
    q.y += d * uAxes[1].x / uAxes[1].y * (1.0 - exp(-d * 0.6));
    q.yz /= 1.0 + 0.075 * d;
    q.x += 0.17 * d * d;
    return q;
}

void nothing() { gl_Position = vec4(0.0, 0.0, 2.0, 1.0); gl_PointSize = 1.0; vCol = vec4(0.0); vDot = vec3(1.0); }

void place(vec3 p, vec3 col, float a, float size) {
    // the planet hides what is behind it
    vec3 ray = p - uEye;
    float far = length(ray);
    ray /= far;
    float b = -dot(uEye, ray), miss = dot(uEye, uEye) - b * b;
    if (far > b) a *= smoothstep(0.99, 1.01, sqrt(max(miss, 0.0)));
    float depth = dot(p - uEye, uFocus), away = depth - uDist;
    // Far things sink into the ground, and those close to the eye go out of the way.
    a *= mix(1.0, 0.26, smoothstep(-2.0, 11.0, away)) * smoothstep(-13.0, -4.0, away);
    if (depth < 1.0 || a * uDim < 0.004) { nothing(); return; }
    gl_Position = uVP * vec4(p, 1.0);
    gl_Position.z = 0.0;
    // out of focus, a dot's edge softens and its light is spread
    float px = size * uDotPx * pow(uDist / depth, 0.7);
    float blur = 4.0 * uPx * max(abs(uDist / depth - 1.0) - 0.10, 0.0);
    float light = px / (px + blur);
    a *= light * light;
    vDot = vec3(ceil(px + blur + 1.0), 0.5 * px, 1.0 + blur);
    gl_PointSize = vDot.x;
    vCol = vec4(col * a * uDim, a);
}

void wind() {
    int line = gl_VertexID / uAlong, i = gl_VertexID % uAlong;
    float j = float(line), h = h11(j + 3.7), h2 = h11(j * 1.7 + 41.0);
    float far = 0.28 + 0.70 * sqrt(j), turn = j * 2.3999632;
    float x = uSpan.x + (float(i) + uDots) * WIND_STEP;
    vec2 g = gust(x);
    float rho = stream(far, x, nose(g.x));
    vec3 p = vec3(x, rho * cos(turn), rho * sin(turn));
    // light: packets of its own, and what the gusts do
    vec2 l = packet(x / 26.0, int(h * 4.999), h2, 0.10 + 0.08 * h, WIND_STEP / 26.0);
    float shock = exp(-pow((length(p) - 1.36 * uNose / sqrt(max(0.5 - 0.5 * p.x / length(p), 0.02))) * 0.9, 2.0));
    float near = exp(-far * 0.13);
    float lag = max(x + uNose, 0.0) / GUST_SPEED;
    float lv = x > -uNose * 1.5 ? heard(min(far / 11.0, 1.0), p.y, lag) * exp(-lag * 0.5) : 0.0;
    // the wind comes in waves, thicker and thinner
    float wave = 1.0 + 0.32 * sin(TAU * (x / 13.0 - uClock[1].x)) * sin(TAU * (x / 29.0 - uClock[8].x + 0.05 * p.y));
    float a = (0.30 + 0.38 * shock * near) * wave + 0.62 * l.x * (0.55 + 0.45 * h2) + 0.45 * l.y;
    float e = clamp(g.y * near * 1.3 + lv * (0.3 + lv) * near, 0.0, 1.4);
    vec3 col = mix(mix(uN6, uN9, clamp(l.x + 0.4 * shock, 0.0, 1.0)), uFg, l.y * 0.8);
    col = mix(col, mix(uAcc, uHead, clamp(e - 0.5, 0.0, 1.0)), clamp(e * 1.3, 0.0, 1.0));
    a = min(a + 0.55 * e, 1.0);
    a *= smoothstep(uSpan.x, uSpan.x + 3.0, x) * smoothstep(uSpan.y, uSpan.y - 5.0, x) * uShow;
    place(p, col, a, 1.95 + 0.5 * l.y + 0.25 * min(e, 1.0));
}

vec3 line_at(float L, float sl, float phi) {
    float cl2 = 1.0 - sl * sl, r = L * cl2, cl = sqrt(cl2);
    return uAxes * (r * vec3(cl * cos(phi), sl, cl * sin(phi)));
}
void field() {
    int m = gl_VertexID / uAlong, i = gl_VertexID % uAlong, sh = uShell;
    float L = SHELL[sh], j = float(sh * MERIDIANS + m), h = h11(j * 2.3 + 11.0), h2 = h11(j + 71.0);
    float top = sqrt(1.0 - 1.0 / L);                      // where the line leaves the planet: sin(latitude)
    float step_ = 2.0 / float(uAlong), u = (float(i) + 0.5) * step_ - 1.0;
    float phi = (float(m) + 0.5 * float(sh & 1)) / float(MERIDIANS) * TAU + uSpin;
    vec3 p = line_at(L, u * top, phi);
    vec2 g = gust(p.x);
    float k = nose(g.x);
    vec3 p2 = bend(line_at(L, (u + (u < 0.0 ? step_ : -step_)) * top, phi), k);
    p = bend(p, k);
    float from = (1.0 - abs(u)) * L * 1.38;               // along the line, from the nearer pole
    float way = h < 0.5 ? 1.0 : -1.0;
    vec2 l = packet(u * 0.5 * way, 5 + int(h2 * 4.999), h * 7.0, 0.10, 0.5 * step_);
    float b = 1.0 - (float(sh) + 0.5) / float(SHELLS);
    float lv = heard(b, cos(phi), from / 13.0) * exp(-from * 0.05);
    float st = front(p.x) * smoothstep(0.5, 2.5, p.x);
    float e = clamp(0.75 * g.y * exp(-abs(p.x) * 0.02) + 1.25 * lv * (0.35 + lv) + st, 0.0, 1.5);
    float a = 0.60 + 0.45 * l.x + 0.45 * l.y;
    vec3 col = mix(mix(uA7, uAcc, clamp(0.25 + l.x * 1.2 + e, 0.0, 1.0)), uHead, clamp(l.y + 0.8 * (e - 0.55), 0.0, 1.0));
    a = min(a + 0.6 * e, 1.0) * smoothstep(20.0, 9.0, p.x) * uShow;
    // the lines that pass through the plane of the wind stand out: nested arcs, with the rest behind
    // them as depth. The planet turns, so each has its moment
    float side = sin(phi);
    a *= 0.40 + 0.80 * exp(-side * side * 5.5) + 0.25 * min(e, 1.0);
    // the outer shells crowd at the poles: they come out of the dark there
    a *= mix(1.0, smoothstep(0.0, 1.8, from), smoothstep(2.0, 6.0, L) * 0.85);
    // Seen along its length, a line's dots fall on each other: they share the light of one row.
    vec3 way3 = p2 - p, eye = normalize(p - uEye);
    float gap = length(way3 - eye * dot(way3, eye)) / 0.045;
    a *= 0.25 + 0.75 * min(gap, 1.0);
    // So do the lines of all shells, where their common plane is seen from its edge.
    a *= 0.25 + 0.75 * smoothstep(0.03, 0.22, abs(dot(uAxes * vec3(-sin(phi), 0.0, cos(phi)), eye)));
    place(p, col, a, 1.95 + 0.7 * l.y + 0.3 * min(e, 1.0));
}

void sheet() {
    int ring = gl_VertexID / RING_DOTS, i = gl_VertexID % RING_DOTS;
    float n = (float(ring) + uDots) / float(RINGS);
    float s = (float(i) + 0.5) / float(RING_DOTS) * 2.0 - 1.0, phi = s * 1.12;
    float r = 3.2 * pow(12.0, n);
    vec3 p = bend(uAxes * (r * vec3(cos(phi), 0.0, sin(phi))), uNose);
    float lag = max(p.x - 2.0, 0.0) / 5.0;
    float lv = 0.5 * (heard(abs(s), s, lag) + heard(min(abs(s) + 0.05, 1.0), s, lag + 0.03)) * exp(-lag * 0.4);
    // it flaps
    float flap = sin(TAU * (p.x / 7.0 - uClock[3].x) + p.z * 0.35) * 0.6 + sin(TAU * (p.x / 4.3 - uClock[6].x) - p.z * 0.6) * 0.4;
    p.y += (flap * 0.22 + 0.25 * lv) * smoothstep(2.0, 7.0, p.x);
    float st = front(p.x), e = clamp(lv * (0.35 + 0.8 * lv) + st, 0.0, 1.4);
    float a = (0.30 + 0.20 * flap + 0.75 * e) * smoothstep(0.92, 0.45, abs(s)) * smoothstep(0.0, 0.15, n) * smoothstep(1.0, 0.75, n);
    place(p, mix(mix(uA7, uAcc, clamp(e * 2.0, 0.0, 1.0)), uHead, clamp(e - 0.5, 0.0, 1.0)), min(a, 1.0) * uShow, 1.65 + 0.4 * min(e, 1.0));
}

void aurora() {
    int k = gl_VertexID, up = k % AUR_UP, at = (k / AUR_UP) % AUR_ROUND;
    float pole = k / (AUR_UP * AUR_ROUND) == 0 ? 1.0 : -1.0;
    float f = float(at) / float(AUR_ROUND), phi = f * TAU;
    float bin = abs(f * 2.0 - 1.0);                        // bass on the night side, treble on the day side
    float lv = heard(bin, sin(phi), 0.0);
    float slow = 0.5 + 0.5 * sin(phi * 3.0 + uClock[6].x * TAU) * sin(phi * 7.0 - uClock[7].x * TAU);
    float flare = uStorm.z * (0.55 + 0.45 * slow);
    float ray = h11(float(at) + 3.0 + 40.0 * pole);
    float tall = 0.05 + 0.13 * slow * ray + 0.40 * lv * lv + 0.24 * flare * ray;
    float z = float(up) / float(AUR_UP - 1);
    // a curtain: one line round the pole that folds, with a second, fainter one inside it
    float inner = float(at & 1);
    float co = uOval - 0.055 * inner + 0.05 * sin(phi) + 0.022 * sin(phi * 5.0 + uClock[8].x * TAU)
             + 0.013 * sin(phi * 13.0 - uClock[9].x * TAU);
    vec3 q = vec3(sin(co) * cos(phi), pole * cos(co), sin(co) * sin(phi)) * (1.01 + z * tall);
    float a = (1.0 - z) * (1.0 - z) * (0.16 + 0.50 * slow * ray + 0.75 * lv + 0.9 * flare) * (1.0 - 0.45 * inner);
    place(uAxes * q, mix(uAcc, uA12, clamp((1.0 - z) * (0.20 + 0.7 * lv + 0.5 * flare), 0.0, 1.0)), min(a, 1.0) * uShow, 1.25);
}

void main() {
    if (uPart == 0) wind();
    else if (uPart == 1) field();
    else if (uPart == 2) sheet();
    else aurora();
}
"""

POINTS_FS = """
in vec4 vCol;
flat in vec3 vDot;
out vec4 outColor;
void main() {
    float d = length(gl_PointCoord - 0.5) * vDot.x;
    outColor = vCol * smoothstep(0.0, 1.0, (vDot.y - d) / vDot.z + 0.5);
}
"""


class Field:
    """The scene's state: the camera, the phases, the spring behind the nose, the gusts, the storms."""

    def __init__(self, t: float = 0.0):
        self.t = t
        self.clocks = [(t / p) % PASSES for p in PERIODS]       # in turns
        self.dots = 0.0                 # how far the wind's dots are to the next one's place
        self.spin = t * 0.03 % math.tau
        self.nose, self.push = NOSE, 0.0
        self.gusts: list[list[float]] = []      # [how far it has run, strength], the newest first
        self.wind = 380.0               # km/s, for the corner tag
        self.last_kick = 99.0           # its age at the last step
        self.calm = 2.0                 # seconds to the next gust in silence
        self.storm = 99.0               # the age of the last storm
        self.quiet = 14.0               # seconds to the next one

    def step(self, dt: float, f: dict, energy: float) -> None:
        """Move on by dt seconds with the audio frame f. energy is Audio.step()'s 0 to 1."""
        self.t += dt
        music = f["music"]
        rate = dt * (1.0 + 0.7 * energy)
        self.clocks = [(c + rate / p) % PASSES for c, p in zip(self.clocks, PERIODS, strict=True)]
        self.dots = (self.dots + dt * (3.2 + 4.0 * energy)) % 1.0
        self.spin = (self.spin + dt * 0.03) % math.tau
        # The newest kick that this frame brought. Audio gives the age of the last four.
        ages = [a for a, amp in zip(f["ages"], f["amps"], strict=True) if amp > 0]
        age = min(ages, default=99.0)
        kick = age < self.last_kick and age < 0.2
        if kick:
            amp = f["amps"][f["ages"].index(age)] * music
            self.gusts = [[age * GUST_SPEED, amp], *self.gusts][:GUSTS]
            self.push -= 2.4 * amp
        self.last_kick = age
        # In silence the wind has gusts of its own, slow and faint.
        self.calm -= dt
        if self.calm <= 0.0:
            self.calm = 7.0 + 8.0 * ((self.t * 0.618) % 1.0)
            if music < 0.3:
                self.gusts = [[0.0, 0.30], *self.gusts][:GUSTS]
                self.push -= 1.1
        # A storm waits for a kick while music plays.
        self.storm += dt
        self.quiet -= dt
        if self.quiet <= 0.0 and (kick or music < 0.3):
            self.storm = 0.0
            self.quiet = 32.0 + 34.0 * ((self.t * 0.618) % 1.0)
        for g in self.gusts:
            g[0] += GUST_SPEED * dt
        self.gusts = [g for g in self.gusts if g[0] < GUST_END]
        breath = 1.0 + 0.035 * math.sin(self.t * 0.113) + 0.03 * math.sin(self.t * 0.0471)
        goal = NOSE * breath * (1.0 - 0.10 * f["bass"] * music)
        for _ in range(max(1, math.ceil(dt * 120))):          # in short steps: a frame may be late
            h = dt / max(1, math.ceil(dt * 120))
            self.push += h * (46.0 * (goal - self.nose) - 6.5 * self.push)
            self.nose += h * self.push
        self.nose = min(max(self.nose, 3.1), 5.0)
        self.wind += (380.0 + 420.0 * energy - self.wind) * (1.0 - math.exp(-dt * 1.2))

    def tail(self) -> tuple[float, float, float]:
        """Return the storm as the shaders take it: where its front is, its light, the aurora's flare."""
        age = self.storm
        run = min(age / STORM, 1.0)
        light = min(age / 0.5, 1.0) * math.exp(-max(age - STORM, 0.0) / 0.5)
        late = max(age - STORM + 0.2, 0.0)
        return 1.0 + 16.0 * (1.0 - run * run), 0.9 * light, (1.0 - math.exp(-late / 0.35)) * math.exp(-late / 5.0)

    def view(self) -> dict:
        """Return the camera and the planet's frame for this moment.

        Each sways by two sines whose periods share no multiple, so a pose doesn't come back.
        """
        t = self.t
        yaw = math.radians(-9.0 + 11.0 * math.sin(t * 0.031) + 8.0 * math.sin(t * 0.0113))
        pitch = math.radians(12.0 + 5.0 * math.sin(t * 0.023 + 1.0) + 4.5 * math.sin(t * 0.0087))
        dist = DIST + 1.4 * math.sin(t * 0.0137 + 2.0) + 1.4 * math.sin(t * 0.0061)
        target = (2.75 + 0.25 * math.sin(t * 0.0173), 0.15 * math.sin(t * 0.0191), 0.0)
        eye = (target[0] + dist * math.sin(yaw) * math.cos(pitch), target[1] + dist * math.sin(pitch),
               dist * math.cos(yaw) * math.cos(pitch))
        lean = math.radians(TILT + 5.0 * math.sin(t * 0.05) + 3.0 * math.sin(t * 0.0167))
        nod = math.radians(8.0 * math.cos(t * 0.05) + 4.0 * math.sin(t * 0.0213))
        return {"eye": eye, "target": target, "dist": dist, "lean": lean, "nod": nod}


class FieldGL:
    """The GL objects of the scene on one screen. draw() needs a bound VAO."""

    def __init__(self, header: str):
        self.floats = Floats()
        self.u: dict = {}
        self.back = self.points = 0
        self.back = compile_program(header, FULLSCREEN_VS, BACK_FS)
        try:
            self.points = compile_program(header, POINTS_VS, POINTS_FS)
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        for p in (self.back, self.points):
            if p:
                GL.glDeleteProgram(p)
        self.back = self.points = 0

    def loc(self, prog: int, name: str) -> int:
        key = (prog, name)
        if key not in self.u:
            self.u[key] = GL.glGetUniformLocation(prog, name)
        return self.u[key]

    def _shared(self, prog: int, field: Field, gusts: list[float], axes: list[float], dim: float) -> None:
        """Set what both programs read."""
        GL.glUniform1i(self.loc(prog, "uGusts"), len(gusts) // 3)
        if gusts:
            GL.glUniform3fv(self.loc(prog, "uGust"), len(gusts) // 3, self.floats(gusts))
        tail = field.tail()
        GL.glUniform3f(self.loc(prog, "uStorm"), *tail)
        GL.glUniformMatrix3fv(self.loc(prog, "uAxes"), 1, GL.GL_FALSE, self.floats(axes))
        for name, value in (("uDim", dim), ("uNose", field.nose), ("uSpin", field.spin), ("uOval", 0.35 + 0.05 * tail[2])):
            GL.glUniform1f(self.loc(prog, name), value)

    def draw(self, w: float, h: float, px: float, dim: float, show: float, col: dict, f: dict, field: Field) -> None:
        """Draw one frame. The audio history has to be bound to texture unit 1.

        On an upright screen the wind blows down, so the tail has the length of the screen.

        Args:
            px: Screen pixels in a logical one.
            show: How much of what moves is shown, 0 to 1.
            col: RGB for the names in base.COLOURS.
        """
        v = field.view()
        eye, dist = v["eye"], v["dist"]
        long = max(w / h, h / w)
        right, up, fwd, th, vp = camera(eye, v["target"], long, FOV)
        if h > w:
            right, up = up, tuple(-c for c in right)
            vp = [*vp[4:8], *(-c for c in vp[0:4]), *vp[8:]]
            th *= long
        F = self.floats
        a, b = v["lean"], v["nod"]
        ay = (math.sin(a) * math.cos(b), math.cos(a) * math.cos(b), math.sin(b))
        ax = (math.cos(a), -math.sin(a), 0.0)
        az = (ax[1] * ay[2] - ax[2] * ay[1], ax[2] * ay[0] - ax[0] * ay[2], ax[0] * ay[1] - ax[1] * ay[0])
        axes = [*ax, *ay, *az]
        # A gust's light rises within a frame or two and its pressure in a tenth of a second. At
        # once, the nose would jump by 50 px.
        gusts = [x for far, amp in field.gusts for x in (
            far, amp * (1.0 - math.exp(-far / 0.2)) * (1.0 - far / GUST_END),
            amp * (1.0 - math.exp(-far / 1.0)) * (1.0 - far / GUST_END))]

        p = self.back
        GL.glUseProgram(p)
        for n in ("uBg", "uBg2", "uN4", "uN6", "uN9", "uFg", "uAcc"):
            GL.glUniform3f(self.loc(p, n), *col[n])
        GL.glUniform2f(self.loc(p, "uRes"), w, h)
        for name, vec in (("uEye", eye), ("uR", right), ("uU", up), ("uF", fwd)):
            GL.glUniform3f(self.loc(p, name), *vec)
        GL.glUniform1f(self.loc(p, "uTan"), th)
        self._shared(p, field, gusts, axes, dim)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

        p = self.points
        GL.glUseProgram(p)
        for n in ("uN6", "uN9", "uFg", "uA7", "uAcc", "uHead", "uA12"):
            GL.glUniform3f(self.loc(p, n), *col[n])
        GL.glUniformMatrix4fv(self.loc(p, "uVP"), 1, GL.GL_TRUE, F(vp))
        GL.glUniform3f(self.loc(p, "uEye"), *eye)
        GL.glUniform3f(self.loc(p, "uFocus"), *fwd)
        self._shared(p, field, gusts, axes, dim)
        # As far as the screen shows, and what lies deeper in the picture shows more.
        half = DIST * math.tan(math.radians(FOV) / 2) * long
        span = (2.75 - 1.55 * half, 2.75 + 1.65 * half)
        wind = math.ceil((span[1] - span[0]) / WIND_STEP)
        GL.glUniform2f(self.loc(p, "uSpan"), *span)
        GL.glUniform2fv(self.loc(p, "uClock"), len(PERIODS), F([x for c in field.clocks for x in (c % 1.0, float(int(c)))]))
        for name, value in (("uDist", dist), ("uPx", px), ("uDotPx", min(w, h) / 1280.0), ("uShow", show),
                            ("uDots", field.dots), ("uMusic", f["music"]), ("uHistHead", f["head"] + f.get("part", 0.0))):
            GL.glUniform1f(self.loc(p, name), value)
        GL.glUniform1i(self.loc(p, "uHist"), 1)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        part = self.loc(p, "uPart")
        shells = [(1, k, n, MERIDIANS) for k, n in enumerate(ALONG)]
        for k, shell, along, lines in ((0, 0, wind, WIND_LINES), (2, 0, SHEET[1], SHEET[0]), *shells, (3, 0, AURORA[2], AURORA[0] * AURORA[1])):
            GL.glUniform1i(part, k)
            GL.glUniform1i(self.loc(p, "uShell"), shell)
            GL.glUniform1i(self.loc(p, "uAlong"), along)
            GL.glDrawArrays(GL.GL_POINTS, 0, along * lines)
        GL.glDisable(GL.GL_BLEND)
