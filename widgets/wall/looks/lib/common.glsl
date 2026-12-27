// DIGITALIS · helpers every look's pass gets (after uniforms.glsl). Pure functions of the uniforms:
// the look decides what to draw, these draw it the theme's way. Both stages get them, except those
// that need gl_FragCoord or derivatives (dither8, finish): the runner defines VERTEX or FRAGMENT.

const float PI = 3.14159265;
const float TAU = 6.2831853;
const float SLANT = 0.34906585;         // the theme's 20 degrees (tabs, the bar's cut corners)

// ── hashes and noise (as the scenes')
float h11(float p) { p = fract(p * 0.1031); p *= p + 33.33; p *= p + p; return fract(p); }
float h21(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
vec2 h22(vec2 p) { vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973)); q += dot(q, q.yzx + 33.33);
                   return fract((q.xx + q.yz) * q.zy); }
float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(h21(i), h21(i + vec2(1.0, 0.0)), f.x), mix(h21(i + vec2(0.0, 1.0)), h21(i + vec2(1.0, 1.0)), f.x), f.y);
}

// ── colour
float luma(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
vec3 toLinear(vec3 c) { c = max(c, 0.0); return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c)); }
vec3 toSrgb(vec3 c) { c = clamp(c, 0.0, 1.0); return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c)); }
vec3 cbrt3(vec3 x) { return sign(x) * pow(abs(x), vec3(1.0 / 3.0)); }
vec3 oklab(vec3 srgb) {                 // sRGB (0-1) -> OKLab, the space the palette is built in
    vec3 c = toLinear(srgb);
    vec3 lms = cbrt3(vec3(0.4122214708 * c.r + 0.5363325363 * c.g + 0.0514459929 * c.b,
                          0.2119034982 * c.r + 0.6806995451 * c.g + 0.1073969566 * c.b,
                          0.0883024619 * c.r + 0.2817188376 * c.g + 0.6299787005 * c.b));
    return vec3(0.2104542553 * lms.x + 0.7936177850 * lms.y - 0.0040720468 * lms.z,
                1.9779984951 * lms.x - 2.4285922050 * lms.y + 0.4505937099 * lms.z,
                0.0259040371 * lms.x + 0.7827717662 * lms.y - 0.8086757660 * lms.z);
}
vec3 fromOklab(vec3 lab) {
    vec3 lms = vec3(lab.x + 0.3963377774 * lab.y + 0.2158037573 * lab.z,
                    lab.x - 0.1055613458 * lab.y - 0.0638541728 * lab.z,
                    lab.x - 0.0894841775 * lab.y - 1.2914855480 * lab.z);
    lms = lms * lms * lms;
    return toSrgb(vec3(4.0767416621 * lms.x - 3.3077115913 * lms.y + 0.2309699292 * lms.z,
                       -1.2684380046 * lms.x + 2.6097574011 * lms.y - 0.3413193965 * lms.z,
                       -0.0041960863 * lms.x - 0.7034186147 * lms.y + 1.7076147010 * lms.z));
}
vec3 oklch(vec3 srgb) { vec3 l = oklab(srgb); return vec3(l.x, length(l.yz), atan(l.z, l.y)); }
vec3 fromOklch(vec3 lch) { return fromOklab(vec3(lch.x, lch.y * cos(lch.z), lch.y * sin(lch.z))); }
vec3 oklabLinear(vec3 lab) {            // OKLab -> linear sRGB, unclipped (outside 0..1: out of gamut)
    vec3 lms = vec3(lab.x + 0.3963377774 * lab.y + 0.2158037573 * lab.z,
                    lab.x - 0.1055613458 * lab.y - 0.0638541728 * lab.z,
                    lab.x - 0.0894841775 * lab.y - 1.2914855480 * lab.z);
    lms = lms * lms * lms;
    return vec3(4.0767416621 * lms.x - 3.3077115913 * lms.y + 0.2309699292 * lms.z,
                -1.2684380046 * lms.x + 2.6097574011 * lms.y - 0.3413193965 * lms.z,
                -0.0041960863 * lms.x - 0.7034186147 * lms.y + 1.7076147010 * lms.z);
}
// An OKLCH colour as sRGB, with its chroma reduced until it fits. Clipping each channel would turn
// the hue: a saturated orange's neighbours would be yellow and red.
vec3 fromOklchFit(vec3 lch) {
    float lo = 0.0, hi = lch.y;
    vec3 c = oklabLinear(vec3(lch.x, hi * cos(lch.z), hi * sin(lch.z)));
    if (all(greaterThanEqual(c, vec3(-1e-4))) && all(lessThanEqual(c, vec3(1.0001)))) return toSrgb(c);
    for (int i = 0; i < 7; i++) {
        float m = 0.5 * (lo + hi);
        c = oklabLinear(vec3(lch.x, m * cos(lch.z), m * sin(lch.z)));
        if (all(greaterThanEqual(c, vec3(0.0))) && all(lessThanEqual(c, vec3(1.0)))) lo = m; else hi = m;
    }
    return toSrgb(oklabLinear(vec3(lch.x, lo * cos(lch.z), lo * sin(lch.z))));
}
// The shorter way round from hue a to hue b (radians, -pi..pi).
float hueDelta(float a, float b) { float d = b - a; return d - TAU * floor((d + PI) / TAU); }

// The mode's colormap (16 stops), x 0..1.
vec3 cmap(float x) {
    x = clamp(x, 0.0, 1.0) * 15.0;
    int i = int(min(floor(x), 14.0));
    return mix(uCmap[i], uCmap[i + 1], x - float(i));
}
// Background, accent, head, foreground: one hue, the mode's.
vec3 accentRamp(float x) {
    x = clamp(x, 0.0, 1.0);
    if (x < 0.5) return mix(uBg, uAcc, smoothstep(0.0, 0.5, x));
    if (x < 0.82) return mix(uAcc, uHead, (x - 0.5) / 0.32);
    return mix(uHead, uFg, (x - 0.82) / 0.18);
}

// ── the source
vec4 src(vec2 uv) { return texture(uSrc, uv); }
vec4 srcLod(vec2 uv, float lod) { return textureLod(uSrc, uv, lod); }
// The mip level whose texels are `px` screen pixels across.
float srcLodFor(float px) { return max(0.0, log2(px * uSrcSize.x / uScreen.x)); }
vec4 past(vec2 uv, float age) {         // age 0 = newest; older layers back to uPastN - 1
    float n = max(uPastN, 1.0);
    float layer = mod(uPastHead - clamp(floor(age), 0.0, n - 1.0) + n, n);
    return texture(uPast, vec3(uv, layer));
}

// ── patterns
float bayer2(vec2 a) { a = floor(a); return fract(dot(a, vec2(0.5, a.y * 0.75))); }
float bayer4(vec2 a) { return bayer2(0.5 * a) * 0.25 + bayer2(a); }
float bayer8(vec2 a) { return bayer4(0.5 * a) * 0.25 + bayer2(a); }       // 0..1, an 8x8 ordered matrix
float blue(vec2 p) { return texelFetch(uBlue, ivec2(mod(floor(p), 64.0)), 0).r; }
vec2 rot(vec2 p, float a) { float c = cos(a), s = sin(a); return vec2(c * p.x - s * p.y, s * p.x + c * p.y); }
vec2 slant(vec2 p) { return rot(p, SLANT); }
// A 1 px line at distance d (px) from something, antialiased.
float line1(float d) { return 1.0 - clamp(abs(d) - 0.5, 0.0, 1.0); }

// ── glyphs: the rain's atlas
// The slope is given by hand, as in the scenes' glyphAt. With the GPU's own, a cell's edge reads
// another glyph of the atlas and every lit cell gets a 1 px box.
float glyphAt(float g, vec2 local, float cellPx) {
    vec2 a = vec2(mod(g, uAtlasGrid.x), floor(g / uAtlasGrid.x));
    vec2 d = 1.0 / (vec2(0.62, 1.0) * cellPx * uAtlasGrid);
    return textureGrad(uAtlas, (a + clamp(local, 0.04, 0.96)) / uAtlasGrid, vec2(d.x, 0.0), vec2(0.0, d.y)).r;
}
// A glyph for a brightness (0..1) from the ramp, which sorts glyphs by their ink. `pick` (0..1)
// chooses among the eight or so with about the same ink.
float rampGlyph(float b, float pick) {
    float x = clamp(b, 0.0, 1.0) * 55.0 + 4.0;
    int i = int(clamp(floor(x + (pick - 0.5) * 9.0), 0.0, 63.0));
    return uRamp[i];
}
vec2 cellSize() { float c = 22.0 * uPx; return vec2(c * 0.62, c); }      // the rain's grid, px

// ── round points that move
// GL draws a point on the pixels whose centres it covers. One of a pixel or two then hops from
// pixel to pixel instead of gliding, and a cloud of them boils. These give it an edge that is at
// least a pixel wide, over as much light. x: the radius, y: the edge's width, in px.
vec2 roundPoint(float size) { return vec2(0.5 * sqrt(max(0.725 * size * size - 0.333, 0.16)), max(0.75, 0.165 * size)); }
float pointSize(vec2 d) { return 2.0 * d.x + d.y; }                     // for gl_PointSize
#ifdef FRAGMENT
float pointCover(vec2 d) { return clamp((d.x - length(gl_PointCoord - 0.5) * pointSize(d)) / d.y + 0.5, 0.0, 1.0); }
#endif

// ── meshes: a normal packed octahedrally into two signed shorts (the .dgmesh's nrm chunks)
vec3 octDecode(vec2 e) {
    vec3 v = vec3(e, 1.0 - abs(e.x) - abs(e.y));
    if (v.z < 0.0) v.xy = (1.0 - abs(v.yx)) * vec2(v.x >= 0.0 ? 1.0 : -1.0, v.y >= 0.0 ? 1.0 : -1.0);
    return normalize(v);
}

// ── audio
float band(float x) {                   // the 40 bins at x 0..39, blended
    x = clamp(x, 0.0, 39.0);
    int i = int(min(floor(x), 38.0));
    return mix(uBands[i], uBands[i + 1], x - float(i));
}
float level(float x) {                  // the rain's 20 bands, bass at 0 to treble at 1
    x = clamp(x, 0.0, 1.0) * 19.0;
    int i = int(min(floor(x), 18.0));
    float f = x - float(i);
    return mix(uLv[i], uLv[i + 1], f * f * (3.0 - 2.0 * f));
}
float pulse(float x) {
    x = clamp(x, 0.0, 1.0) * 19.0;
    int i = int(min(floor(x), 18.0));
    return mix(uPulse[i], uPulse[i + 1], x - float(i));
}
// The spectrum `ago` seconds back; the last 4.2 s are kept, at 60 rows a second. x is a bin 0..39
// as in band(); .r is the level, .g the kick flash. Both stages may read it.
vec2 heard(float x, float ago) {
    float row = floor(mod(uHistHead - clamp(ago, 0.0, 4.2) * 60.0 + 256.0, 256.0));
    return textureLod(uHist, vec2((clamp(x, 0.0, 39.0) + 0.5) / 40.0, (row + 0.5) / 256.0), 0.0).rg;
}
float kick() {                          // the newest kicks, decaying over ~0.2 s
    float k = 0.0;
    for (int i = 0; i < 4; i++) k = max(k, uKickAmp[i] * exp(-uKickAge[i] * 5.0));
    return k * uMusic;
}
// A ring that leaves the origin on every kick: d is the distance from it, v the ring's speed.
float kickRing(float d, float v, float width, float fade) {
    float w = 0.0;
    for (int k = 0; k < 4; k++) {
        float age = uKickAge[k];
        float x = (d - age * v) / width;
        w += uKickAmp[k] * exp(-x * x - age * fade);
    }
    return min(w, 1.2) * uMusic;
}

// ── feedback, at the pace that frames come
// A feedback look fades its trails or zooms its echoes once a frame. These make that last as long
// in seconds at 30 frames a second, on battery, as at 60. frames60() is how many 60ths of a second
// this frame stands for, 1 if uDt isn't set.
float frames60() { return uDt > 0.0 ? uDt * 60.0 : 1.0; }
// What a frame keeps of something that keeps `keep60` of itself in a 60th of a second.
float perFrame(float keep60) { return pow(clamp(keep60, 0.0, 1.0), frames60()); }

// ── the music, as far as a look's MUSIC setting lets it move things
// Everything that music moves in a look goes through these, with the look's `react` (uP_react, or
// uL_<id>_react in a layer). At 0 nothing moves with the music, at 1 fully, and only while
// something plays (uMusic eases in and out). A look doesn't read the audio uniforms or the
// functions above itself; tests/wall/test_music.py checks that for the mesh looks.
float music(float react) { return clamp(react, 0.0, 1.0) * uMusic; }
// A band's level: `rest` in silence or with MUSIC off, at full the band's own (smoothed, 0..1
// against its own recent loudest). x: 0 bass .. 1 treble.
float musicLevel(float x, float react, float rest) { return mix(rest, level(x), music(react)); }
// The newest kicks, 0..1: there at once, gone in about 0.4 s.
float musicKick(float react) { return kick() * clamp(react, 0.0, 1.0); }
// One of the last four kicks (k 0..3, oldest first): x its age (s), y its strength (0..1, 0 with
// MUSIC off). For what a kick sets going on a path of its own, such as a ring or a bar.
vec2 musicKickAt(int k, float react) { return vec2(uKickAge[k], uKickAmp[k] * music(react)); }
// A ring that leaves the origin on every kick, as in kickRing().
float musicRing(float d, float v, float width, float fade, float react) {
    return kickRing(d, v, width, fade) * clamp(react, 0.0, 1.0);
}
// What the band at x (0 bass .. 1 treble) played `ago` seconds back, up to 4.2: its level in .r, a
// kick's flash in .g. With `ago` as a distance over a speed, the music travels through the picture,
// as it does along the road of LiDAR · City. 0 in silence or with MUSIC off.
vec2 musicHeard(float x, float ago, float react) {
    vec2 was = heard(20.0 + 19.0 * clamp(x, 0.0, 1.0), max(ago, 0.0)) * (1.0 - smoothstep(3.6, 4.1, ago));
    return vec2(pow(was.r, 0.75), was.g) * music(react);
}
// A number that changes with each kick and holds between them. It is a seed for a hash (which
// slices to move, which glyphs to swap), not a strength.
float musicKickId() { return fract(dot(uKickAmp, vec4(12.9898, 78.233, 37.719, 4.581))); }
// Seconds at a pace that music sets: uTime's own in silence or with MUSIC off, up to about 2.5
// times as fast while the band at x (0 bass .. 1 treble) is loud. uTime times a rate would jump
// whenever the music changes. This never does, because the wall integrates it (uRF). Give a whole
// stream or column one x, or neighbours drift apart.
// For a clock times a setting, read uRB_NAME[clockBand(x)] instead (uniforms.glsl).
int clockBand(float x) { return int(clamp(floor(x * 20.0), 0.0, 19.0)); }
float musicClock(float x, float react) { return mix(uTime, uRF[clockBand(x)] * (1.0 / 7.65), clamp(react, 0.0, 1.0)); }

// ── the end of every look
// The panel's frame, the layers over it, the scenes' vignette, the screen's dim, and a step of
// fixed triangular noise, as the scenes' dither8, so that dark greys don't band.
#ifdef FRAGMENT
float dhash(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
vec3 dither8(vec3 c) {
    vec2 p = gl_FragCoord.xy;
    return c + (dhash(p) + dhash(p + vec2(71.17, 113.31)) - 1.0) / 255.0;
}
// Where a screen pixel is in the source's own picture: 0..1 inside the panel, or uv if it fills.
vec2 panelUV(vec2 uv) { return (uv - uPanel.xy) / max(uPanel.zw - uPanel.xy, vec2(1e-4)); }
vec3 panelFrame(vec3 col, vec2 frag) {
    if (uPanel.x <= 0.0 && uPanel.y <= 0.0) return col;
    vec2 lo = uPanel.xy * uScreen, hi = uPanel.zw * uScreen;
    vec2 uv = frag / uScreen;
    bool inside = all(greaterThanEqual(frag, lo)) && all(lessThan(frag, hi));
    if (!inside) col = mix(uBg, uBg2, uv.y * 0.6);
    // A 1 px frame in n6 just outside the picture, and corner ticks in n9 further out.
    float o = 1.0;
    vec2 dl = lo - o - frag, dh = frag - hi - o + 1.0;
    float onx = step(lo.x - o - 0.5, frag.x) * step(frag.x, hi.x + o - 0.5);
    float ony = step(lo.y - o - 0.5, frag.y) * step(frag.y, hi.y + o - 0.5);
    float edge = max(max(line1(dl.x), line1(dh.x)) * ony, max(line1(dl.y), line1(dh.y)) * onx);
    col = mix(col, uN6, edge);
    float g = 6.0 * uPx, len = 18.0 * uPx;
    vec2 c0 = lo - g, c1 = hi + g;
    vec2 near = vec2(frag.x < (lo.x + hi.x) * 0.5 ? c0.x : c1.x, frag.y < (lo.y + hi.y) * 0.5 ? c0.y : c1.y);
    vec2 dir = vec2(frag.x < (lo.x + hi.x) * 0.5 ? 1.0 : -1.0, frag.y < (lo.y + hi.y) * 0.5 ? 1.0 : -1.0);
    vec2 r = (frag - near) * dir;           // along each arm, from the corner inward
    float tick = max(line1(r.y) * step(-0.5, r.x) * step(r.x, len), line1(r.x) * step(-0.5, r.y) * step(r.y, len));
    return mix(col, uN9, tick);
}
// The layers over the look (an item's "layers"). The runner defines this after the look's code: the
// layers applied in order, or nothing (media.py Built).
vec3 layersOver(vec3 col, vec2 frag);
vec3 finish(vec3 col) {
    vec2 uv = gl_FragCoord.xy / uScreen;
    col = panelFrame(col, gl_FragCoord.xy);
    col = layersOver(col, gl_FragCoord.xy);
    vec2 ndc = uv * 2.0 - 1.0;
    col *= 1.0 - 0.28 * dot(ndc * 0.75, ndc * 0.75);
    return dither8(col * uDim);
}
#endif
