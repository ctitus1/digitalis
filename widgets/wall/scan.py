"""LiDAR · City and LiDAR · Highway: the streets of the Sound scenes, seen by the laser scanner on the car alone.

One vertex is one laser return. Its beam is traced through the same street (city.py) or road
(highway.py) from the same numbers, and what it meets first gets a point. Nothing else is drawn but
the ground and the car, so there is a shadow behind everything. The music is a spectrogram laid round
the car, which lifts the returns on the ground as it rolls outwards.
"""
from __future__ import annotations

from OpenGL import GL

import city
import highway
from gl import Floats, gl_int
from music import Audio
from shaders import AUDIO, EGO_X, FULLSCREEN_VS, HASH

RINGS, AZIMUTHS, RANGE = 64, 1800, 80.0
POINTS = RINGS * AZIMUTHS

# What a beam (from ro along rd) can meet. Each leaves T and I as they were if something is nearer.
SHAPES = """
const float RINGS = 64.0, AZ = 1800.0;
float T;                                // how far the beam goes (m)
float I;                                // how much comes back, below 0 for nothing (glass)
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
float tn, tf;
void plane(vec3 o, vec3 d, vec3 n, float at) {
    float b = dot(n, d), t = (at - dot(n, o)) / b;
    if (b < 0.0) tn = max(tn, t); else tf = min(tf, t);
}
// the new cars' shape: a body whose bonnet falls away, and a cabin with slanted glass. way: +1 drives ahead
void car(vec3 ro, vec3 rd, vec2 c, float way, float seed) {
    vec3 o = (ro - vec3(c.x, 0.0, c.y)) * vec3(1.0, 1.0, way), d = rd * vec3(1.0, 1.0, way);
    tn = -1e9; tf = 1e9;
    plane(o, d, vec3(1, 0, 0), 0.88); plane(o, d, vec3(-1, 0, 0), 0.88); plane(o, d, vec3(0, 0, 1), 2.2); plane(o, d, vec3(0, 0, -1), 2.2);
    plane(o, d, vec3(0, 1, 0), 0.86); plane(o, d, vec3(0, -1, 0), -0.22); plane(o, d, vec3(0.0, 0.98, 0.196), 1.019);
    if (tn < tf && tn > 0.0 && tn < T) {
        T = tn; vec3 q = o + d * T;
        I = q.z < -2.19 && q.y > 0.58 && q.y < 0.76 ? 0.95 : 0.36 + 0.10 * h11(seed);
    }
    tn = -1e9; tf = 1e9;
    plane(o, d, vec3(0, 1, 0), 1.32); plane(o, d, vec3(0, -1, 0), -0.84); plane(o, d, vec3(0.0, 0.89, -0.455), 1.63); plane(o, d, vec3(0.0, 0.9, 0.436), 1.232);
    plane(o, d, vec3(0.917, 0.4, 0.0), 1.041); plane(o, d, vec3(-0.917, 0.4, 0.0), 1.041);
    if (tn < tf && tn > 0.0 && tn < T) { T = tn; I = h11(seed + floor((o.z + d.z * T) * 9.0)) < 0.55 ? -1.0 : 0.32; }
}
bool between(vec3 ro, vec3 rd, float x0, float x1, out float a, out float b) {
    float p = (x0 - ro.x) / rd.x, q = (x1 - ro.x) / rd.x, t0 = max(min(p, q), 0.0), t1 = min(max(p, q), min(T, uRange));
    a = ro.z + rd.z * t0; b = ro.z + rd.z * t1;
    if (a > b) { float z = a; a = b; b = z; }
    return t0 < t1;
}
"""

# The scene says: CMAP(i), CLIP(p), GROUND (whether p lies on the ground), COVERED (behind the car that is
# followed) and trace().
RETURN = """
void main() {
    float id = float(gl_VertexID);
    float ring = floor(id / AZ), ai = id - ring * AZ;
    float s = 1.0 - pow(1.0 - ring / (RINGS - 1.0), 1.6);                 // denser near the horizon
    float el = radians(mix(-26.0, 4.0, s));
    float az = 6.2831853 * (ai + h11(id * 0.37)) / AZ;
    vec3 rd = vec3(sin(az) * cos(el), sin(el), cos(az) * cos(el));
    rd = sign(rd) * max(abs(rd), vec3(1e-5));
    vec3 ro = vec3(%s, 1.72, 0.1);
    T = 1e9; I = 0.0;
    trace(ro, rd, id);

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
        if (GROUND) {
            vec2 snd = heardAt(bf, hd);
            v = pow(snd.r, 0.75) * reach(hd) * uMusic;
            // full height from 12 m, and low again before it fades: the far rings would tangle
            p.y += v * mix(1.4, 4.5, smoothstep(3.5, 12.0, hd)) * mix(1.0, 0.2, smoothstep(12.0, 36.0, hd));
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

    gl_Position = CLIP(p);
    if (COVERED) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); vCol = vec4(0.0); gl_PointSize = 0.0; return; }
    int i0 = int(floor(x));
    vec3 c = mix(CMAP(i0), CMAP(min(i0 + 1, 15)), fract(x));
    // the mode's hue through the whole cloud (its greys alone barely changed on a mode switch):
    // tint toward the accent at the same luminance
    vec3 LUM = vec3(0.2126, 0.7152, 0.0722);
    c = mix(c, CMAP(11) * (dot(c, LUM) / max(dot(CMAP(11), LUM), 1e-3)), 0.28);
    c = mix(c, CMAP(11), lift * 0.85);                  // kicks and caps take the mode's accent (its most saturated step)
    float fade = smoothstep(uRange, uRange * 0.55, dist);
    float a = (0.82 + 0.18 * fresh) * fade * uDim;
    vCol = vec4(c * (0.85 + 0.3 * fresh + 0.3 * lift + 0.35 * v), a);
    gl_PointSize = clamp(uPx * 44.0 / gl_Position.w, 1.15 * uPx, 3.0 * uPx)
                 * (1.0 + 0.4 * fresh) * (1.0 + 0.4 * lift + 0.35 * v);
}
""".replace("%s", str(EGO_X))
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

CITY_VS = HASH + AUDIO + city.WORLD + """
uniform mat4 uMVP;
uniform float uTime, uSweep, uPx, uRange, uDim, uPhase, uLead, uWake;     // as in city.py. uPhase: where the car is in its block
uniform vec2 uCome, uRes;               // the cars that come: the first one's number, and how far ahead it is (m)
uniform vec4 uWalk;                     // the people: the first one's number and place, for each way
uniform vec3 uCmap[16];
uniform highp sampler2D uCar;           // the depth of the car that is followed
uniform ivec4 uCarBox;
out vec4 vCol;
""" + SHAPES + """
float groundI(vec3 p) {
    float ax = abs(p.x), z = p.z + uPhase, zb = mod(z, BLOCK), i = 0.08 + 0.06 * h21(floor(vec2(p.x, zb) * 5.0));
    if (zb >= 72.0) return i;
    if (ax > 7.0) return 0.17 + 0.05 * h21(floor(vec2(p.x, zb) * 1.25)) - (fract(zb / 1.44) < 0.05 ? 0.06 : 0.0);
    if ((abs(zb - 2.6) < 2.0 || abs(zb - 69.6) < 2.0) && ax < 6.8 && fract((p.x + 6.4) / 1.2) < 0.5) return 0.93;
    if ((zb > 66.0 && zb < 66.6 && p.x < 0.0 && ax < 3.5) || (zb > 5.4 && zb < 6.0 && p.x > 0.0 && ax < 3.5)) return 0.9;
    if (zb > 6.0 && zb < 66.0) {
        if (ax > 0.07 && ax < 0.19) return 0.9;
        if (ax > 3.53 && ax < 3.67 && fract((zb - 6.0) / 3.0) < 0.5) return 0.82;
    }
    return i;
}
void trace(vec3 ro, vec3 rd, float id) {
    float a, b;
    if (rd.y < -1e-4) {
        float t = -ro.y / rd.y; vec3 p = ro + rd * t;
        if (abs(p.x) > 7.0 && mod(p.z + uPhase, BLOCK) < 72.0) { t = (0.15 - ro.y) / rd.y; p = ro + rd * t; }
        T = t; I = groundI(p);
    }
    if (between(ro, rd, EGO - 0.9, EGO + 0.9, a, b))
        for (int i = 0; i < 3; i++) if (driven(100.0 + float(i), i, vec4(EGO, 1.0, 0.35, 0.0))) car(ro, rd, vec2(EGO, uLead + 31.0 * float(i)), 1.0, float(i));
    if (between(ro, rd, -EGO - 0.9, -EGO + 0.9, a, b))
        for (int i = 0; i < 5; i++) {
            float z = uCome.y + 38.0 * float(i), n = mod(uCome.x + float(i), WRAP);
            if (z > a - 2.3 && z < b + 2.3 && driven(n, i, vec4(-EGO, -1.0, 0.35, 0.0))) car(ro, rd, vec2(-EGO, z), -1.0, n);
        }
    float side = sign(rd.x);
    if (between(ro, rd, side * 4.9, side * 6.7, a, b)) {
        float k = floor((a + uPhase - 2.3) / 7.0 - 0.5), last = floor((b + uPhase + 2.3) / 7.0);
        for (int i = 0; i < 14 && k <= last; i++, k++) {
            float num = mod(uRow.x + k, WRAP), m = mod(num, 12.0), key = num * 2.0 + (side > 0.0 ? 1.0 : 0.0);
            if (m > 0.5 && m < 8.5 && rnd(key, 21.0, 0.0).x > 0.42) car(ro, rd, vec2(side * 5.8, (k + 0.5) * 7.0 - uPhase), -side, key);
        }
    }
    if (between(ro, rd, side * 7.3, side * 10.4, a, b)) {
        float k = floor((a + uPhase - 2.0) / 7.0 - 0.5), last = floor((b + uPhase + 2.0) / 7.0);
        for (int i = 0; i < 14 && k <= last; i++, k++) {                                        // posts, signs, trees
            float num = mod(uRow.x + k, WRAP), m = mod(num, 12.0), key = num * 2.0 + (side > 0.0 ? 1.0 : 0.0), z = (k + 0.5) * 7.0 - uPhase, t;
            vec3 what = rnd(key, 53.0, 0.0);
            if (m > 9.5) continue;
            bool pole = m == 0.0 || m == 9.0 || m == 2.0 || m == 5.0 || m == 8.0;
            if (pole || what.x < 0.11) { t = cyl(ro, rd, vec2(side * (pole ? 7.65 : 7.5), z), 0.12, 0.0, pole ? 7.6 : 2.9); if (t < T) { T = t; I = 0.46; } }
            else if (what.x < 0.9) {
                float tall = 3.4 + 1.6 * what.y, wide = 1.45 + 0.75 * what.z;
                t = cyl(ro, rd, vec2(side * 8.6, z), 0.18, 0.0, tall); if (t < T) { T = t; I = 0.3; }
                t = sph(ro, rd, vec3(side * 8.6, tall + 0.75 * wide, z), 0.95 * wide);
                if (t < T) { T = t; I = h11(id * 1.7) < 0.4 ? -1.0 : 0.26 + 0.1 * h11(id); }
            }
        }
        for (int w = 0; w < 2; w++) {                                                           // people
            vec2 row = w == 0 ? uWalk.xy : uWalk.zw;
            int i = int(max(floor((a - row.y) / 6.0) - 1.0, 0.0)), end = int(min((b - row.y) / 6.0, 16.0));
            for (int j = 0; j < 14 && i <= end; j++, i++) {
                float n = mod(row.x + float(i), WRAP);
                if ((mod(n, 2.0) < 0.5 ? -1.0 : 1.0) != side) continue;
                vec3 k = rnd(n, 61.0, w == 0 ? 2.0 : 0.0);
                if (k.y < 0.45) continue;
                float t = cyl(ro, rd, vec2(side * (8.3 + 1.7 * k.z), row.y + (float(i) + 0.7 * k.x) * 6.0), 0.22, 0.15, 1.7 + 0.3 * k.z);
                if (t < T) { T = t; I = 0.6; }
            }
        }
    }
    float ta = (side * 10.5 - ro.x) / rd.x, end = min(min(T, uRange), (side * 40.0 - ro.x) / rd.x);
    if (ta < end) {
        float k = floor((ro.z + rd.z * ta + uPhase) / LOT), last = floor((ro.z + rd.z * end + uPhase) / LOT), st = last >= k ? 1.0 : -1.0;
        for (int i = 0; i < 10 && (k - last) * st <= 0.0; i++, k += st) {
            Solid s = lot(mod(uRow.y + k, WRAP), side, k * LOT - uPhase, false);
            if (!s.on) continue;
            vec3 lo = vec3(side > 0.0 ? s.lo.x : -s.hi.x, 0.0, s.lo.z), hi = vec3(side > 0.0 ? s.hi.x : -s.lo.x, s.step, s.hi.z);
            float t = box(ro, rd, lo, hi);
            if (s.step < s.hi.y) t = min(t, box(ro, rd, lo + vec3(s.inset, s.step, s.inset), vec3(hi.x - s.inset, s.hi.y, hi.z - s.inset)));
            if (t >= T) continue;
            T = t;
            vec3 p = ro + rd * t, look = rnd(s.key, 31.0, 0.0);
            float floorH = 3.2 + 0.6 * floor(look.x * 2.0), bay = 1.6 + 0.5 * floor(look.y * 4.0);
            float across = abs(abs(p.x) - s.lo.x) < 0.02 ? p.z - s.lo.z : abs(p.x) - s.lo.x, fl = fract(p.y / floorH), cl = fract(across / bay);
            bool glass = p.y > floorH && fl > 0.28 && fl < 0.82 && cl > 0.18 && cl < 0.82;
            I = glass && h11(id * 0.91) < 0.85 ? -1.0 : p.y > 2.9 && p.y < 3.4 && look.y > 0.35 ? 0.7 : 0.34 + 0.14 * h21(vec2(s.key, floor(p.y / floorH)));
            break;
        }
    }
    if (T > uWake) I = -1.0;            // as the scene comes and goes
}
bool covered() {
    ivec2 at = ivec2((gl_Position.xy / gl_Position.w * 0.5 + 0.5) * uRes) - uCarBox.xy;
    return gl_Position.w > 0.0 && all(greaterThanEqual(at, ivec2(0))) && all(lessThan(at, uCarBox.zw))
        && gl_Position.z / gl_Position.w * 0.5 + 0.5 > texelFetch(uCar, at, 0).r;
}
#define CMAP(i) uCmap[i]
#define CLIP(p) (uMVP * vec4(p, 1.0))
#define GROUND (p.y < 0.2)
#define COVERED covered()
""" + RETURN


class CityScan(city.CityGL):
    """LiDAR · City on one screen."""

    SOURCES = {"ground": (FULLSCREEN_VS, "#define SWEEP\n" + city.GROUND_FS), "paste": city.CityGL.SOURCES["paste"], "scan": (CITY_VS, POINTS_FS),
               **{k: tuple("#define SWEEP\n" + s for s in city.CityGL.SOURCES[k]) for k in ("body", "line")}}

    def draw(self, app, w: float, h: float, px: float, dim: float, show: float = 1.0) -> None:
        z, t = app.ego_z, app.t
        target = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        common = self.common(app, w, h, px, dim, show)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LESS)
        box = self._car(common, w, h)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, target)
        GL.glViewport(0, 0, int(w), int(h))
        self.use("ground", common)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        self._paste(box)
        self.use("scan", common)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.car[1][0])
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glUniform1i(self.u("uCar"), 2)
        GL.glUniform4i(self.u("uCarBox"), *box)
        self._audio(app.audio_frame)
        GL.glUniform1f(self.u("uHistHead"), float(app.audio_frame["head"]))
        GL.glUniform1f(self.u("uRange"), RANGE)
        GL.glUniform1f(self.u("uLead"), self.moving[0][1][1])
        GL.glUniform2f(self.u("uCome"), *self.moving[1][1][:2])
        GL.glUniform4f(self.u("uWalk"), *(v for way in (1.0, -1.0) for v in city.row(z - way * 1.25 * t, city.WALKERS, 14.0)[:2]))
        GL.glUniform3f(self.u("uRow"), *city.block(z), 1.0)
        GL.glDrawArrays(GL.GL_POINTS, 0, POINTS)
        GL.glDisable(GL.GL_BLEND)


HIGHWAY_VS = highway.WORLD + highway.ARCH + highway.TRAFFIC.replace("float solid(", "float solid_(") + """
uniform float uBands[40], uRange, uSweep;
out vec4 vCol;
#define uMusic uHear.y
#define uHigh uHear.w
#define uHistHead floor(uHear.x)
#define uTime uClock.x
#define uPx uClock.y
#define uDim uClock.z
const float WAVE = 12.0, R0 = 3.5;
""" + AUDIO[AUDIO.index("float band(float x)"):AUDIO.index("// a ring that leaves")] + SHAPES + """
bool G = false;                              // the ground was met, which the wave lifts
float roadI(vec3 p) {
    float x = p.x, s = uCarAt.z + p.z, i = 0.08 + 0.06 * h21(floor(vec2(x, mod(s, 100.0)) * 5.0));
    if (x < -10.4 || x > 21.9 || (x > 4.4 && x < 7.6)) return 0.16 + 0.06 * h21(floor(vec2(x, mod(s, 100.0)) * 1.25));
    if (abs(x + 7.2) < 0.1 || abs(x - 3.7) < 0.09 || abs(x - 8.35) < 0.09 || abs(x - 19.25) < 0.1) return 0.9;
    if (fract(s / 12.0) < 0.25 && (abs(x + 3.55) < 0.08 || abs(x - 0.05) < 0.08 || abs(x - 12.0) < 0.08 || abs(x - 15.6) < 0.08)) return 0.88;
    return i;
}
void hit(float t, float i) { if (t < T) { T = t; I = i; } }
float bore(vec3 q) { vec2 r = vec2(abs(q.x - (q.x < 5.6 ? -3.2 : 14.1)) / (q.x < 5.6 ? 8.3 : 8.0), max(q.y, 0.0) / 6.7); return pow(r.x, 3.2) + pow(r.y, 3.2); }
void trace(vec3 ro, vec3 rd, float id) {
    float a, b, x;
    if (rd.y < -1e-4) { T = -ro.y / rd.y; I = roadI(ro + rd * T); }
    float flat_ = T;
    for (int l = 0; l < 5; l++) {
        x = uLane[l].x; float gap = uLane[l].z, base = floor((uCarAt.z - uLane[l].y) / gap) - 1.0;
        if (!between(ro, rd, x - 1.3, x + 1.3, a, b)) continue;
        int i = int(floor((uCarAt.z + a - uLane[l].y - 7.0) / gap) - base), last = int(floor((uCarAt.z + b - uLane[l].y + 7.0) / gap) - base);
        for (int n = 0; n < 6 && i <= last; n++, i++) {
            float z, seed; bool truck;
            if (!vehicle(l, i, z, seed, truck)) continue;
            if (!truck) { car(ro, rd, vec2(x, z), way(l), seed); continue; }
            vec4 f = way(l) > 0.0 ? vec4(-6.6, 3.3, 3.9, 5.9) : vec4(-3.3, 6.6, -5.9, -3.9);
            hit(box(ro, rd, vec3(x - 1.25, 1.0, z + f.x), vec3(x + 1.25, 4.0, z + f.y)), 0.42 + 0.12 * h11(seed));
            hit(box(ro, rd, vec3(x - 1.2, 0.6, z + f.z), vec3(x + 1.2, 3.7, z + f.w)), 0.38);
            hit(box(ro, rd, vec3(x - 1.2, 0.1, z - 5.6), vec3(x + 1.2, 1.0, z + 5.6)), 0.12);
        }
    }
    for (int g = 0; g < 3; g++) {                                                               // guard rails
        x = g == 0 ? -10.9 : g == 1 ? 6.0 : 22.3;
        float t = (x - ro.x) / rd.x, y = ro.y + rd.y * t;
        if (t > 0.0 && y > 0.55 && y < 0.85 && tunnel(uCarAt.z + ro.z + rd.z * t) < 0.0) hit(t, 0.62);
        float z = floor((uCarAt.z + ro.z + rd.z * t) / 4.0 + 0.5) * 4.0 - uCarAt.z;
        if (t > 0.0 && tunnel(uCarAt.z + z) < 0.0) hit(cyl(ro, rd, vec2(x, z), 0.07, 0.0, 0.6), 0.5);
    }
    float tm = (6.0 - ro.x) / rd.x, zm = uNext.w + 65.0 * max(floor((ro.z + rd.z * tm - uNext.w) / 65.0 + 0.5), 0.0);
    if (tunnel(uCarAt.z + zm) < -12.0) hit(cyl(ro, rd, vec2(6.0, zm), 0.16, 0.0, 11.6), 0.46);
    hit(box(ro, rd, vec3(-12.2, 6.9, uNext.y - 0.35), vec3(6.0, 8.0, uNext.y + 0.35)), 0.97);   // a gantry
    hit(cyl(ro, rd, vec2(-11.6, uNext.y), 0.35, 0.0, 8.0), 0.4); hit(cyl(ro, rd, vec2(6.0, uNext.y), 0.35, 0.0, 8.0), 0.4);
    hit(box(ro, rd, vec3(-64.0, 6.6, uNext.z - 6.0), vec3(72.0, 8.0, uNext.z + 6.0)), 0.36);    // a bridge
    for (int p = 0; p < 3; p++) { x = p == 0 ? -13.6 : p == 1 ? 6.0 : 25.2; hit(box(ro, rd, vec3(x - 0.55, 0.0, uNext.z - 2.6), vec3(x + 0.55, 6.6, uNext.z + 2.6)), 0.34); }

    float t0 = 0.0, z0 = uNext.x, z1 = uNext.x + TUNNEL;                                        // the tunnel, if the ray gets into it
    bool in_ = ro.z > z0 && ro.z < z1;
    if (!in_ && z0 > ro.z && rd.z > 0.0) { t0 = (z0 - ro.z) / rd.z; in_ = t0 < min(T, uRange) && bore(ro + rd * t0) < 1.0; }
    if (in_) {
        float t1 = rd.z > 0.0 ? (z1 - ro.z) / rd.z : (z0 - ro.z) / rd.z, lo = t0, hi = min(min(t1, T), uRange);
        if (bore(ro + rd * hi) > 1.0) {
            for (int i = 0; i < 12; i++) { float m = 0.5 * (lo + hi); if (bore(ro + rd * m) > 1.0) hi = m; else lo = m; }
            vec3 q = ro + rd * hi; float z = q.z - z0;
            hit(hi, fract(z / 25.0) < 0.01 ? 0.97 : q.y < 0.9 ? 0.26 : q.y < 3.8 ? (fract(z / 1.2) < 0.05 || fract(q.y / 0.6) < 0.06 ? 0.42 : 0.62) : 0.34);
        }
    } else {                                                                                    // the hills
        float te = ((rd.x > 0.0 ? 24.0 : -12.5) - ro.x) / rd.x; vec2 snd;
        if (te > 0.0 && te < min(T, uRange)) {
            float was = te, gapWas = 1.0; bool met = false;
            for (int i = 1; i <= 10; i++) {
                float t = te + (uRange - te) * pow(float(i) / 10.0, 1.7); vec3 q = ro + rd * t;
                float gap = q.y - land(uCarAt.z + q.z, q.x, q.z, snd);
                if (gap < 0.0) {
                    t = mix(was, t, gapWas / (gapWas - gap)); q = ro + rd * t;
                    if (t < T || T == flat_) { T = t; I = -1.0; I = 0.17 + 0.06 * h11(id * 3.1); G = true; }
                    met = true; break;
                }
                was = t; gapWas = gap;
            }
            if (!met && T == flat_) { T = 1e9; I = -1.0; }
        }
    }
    if (T == flat_) G = true;
}
#define CMAP(i) uCmap[i].rgb
#define CLIP(p) (uMVP * vec4(place(uCarAt.z + p.z, p.x, p.y), 1.0))
#define GROUND G
#define COVERED false
""" + RETURN


class HighwayScan(highway.HighwayGL):
    """LiDAR · Highway on one screen."""

    SOURCES = {**{k: highway.HighwayGL.SOURCES[k] for k in ("sky", "paint", "lines", "cars")}, "scan": (HIGHWAY_VS, POINTS_FS)}

    def __init__(self, header: str, build):
        self.floats = Floats()
        super().__init__(header, build)

    def draw(self, app, w: float, h: float, px: float, dim: float, vao: int, atlas: int) -> None:
        z0, rep, z = highway.origin(app.ego_z)
        self._fill(app, highway.View(app.ego_z, z, app.t, w / h), z0, rep, w, h, px, dim)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LEQUAL)
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)

        def mesh(name):
            own, _buf, count = self.meshes[name]
            GL.glUseProgram(self.p[name].id)
            GL.glBindVertexArray(own)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, count)
            GL.glBindVertexArray(vao)
        mesh("paint")
        GL.glUseProgram(self.p["sky"].id)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        p = self.p["scan"]
        GL.glUseProgram(p.id)
        GL.glUniform1fv(p.u("uBands"), Audio.BINS, self.floats(app.audio_frame["bins"]))
        GL.glUniform1f(p.u("uRange"), RANGE)
        GL.glUniform1f(p.u("uSweep"), app.sweep)
        GL.glDrawArrays(GL.GL_POINTS, 0, POINTS)
        mesh("lines")
        GL.glDisable(GL.GL_BLEND)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDisable(GL.GL_DEPTH_TEST)
