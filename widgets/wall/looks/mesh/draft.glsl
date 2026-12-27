//! look draft
//! name "Draft"
//! about "A technical drawing, with the hidden edges dashed."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion none
//! cost medium
//! group lines
//! param edges  float 0.0 1.0 0.2   "Edge density"
//! param hatch  float 3.0 10.0 5.0  "Line spacing"
//! param dims   bool  on            "Dimensions"
//! param react  float 0.0 1.0 0.5   "Music"

// The light is hatched like chalk, at 20 degrees in the half light and also at 110 in the full
// light. The lines are the model's feature edges, sharpest first, solid if visible and dashed if
// hidden. The dimensions are the model's extent on the screen, which two passes find. The 3D box's
// corners can't be used: they can lie off the screen. Music: a kick sweeps a line that inks the
// hatching again, and the loudness is a marker on the height.
uniform float uFloor, uTop, uFloorOn;
uniform vec3 uFH0, uFH1, uFH2, uBoxLo, uBoxHi;
uniform vec2 uFoot;

#ifdef FRAGMENT
bool floorAt(vec2 uv, out vec2 xz) {
    vec3 q = vec3(uv * 2.0 - 1.0, 1.0);
    float w = dot(uFH2, q);
    xz = vec2(dot(uFH0, q), dot(uFH1, q)) / w;
    return uFloorOn > 0.5 && w > 0.0;
}
float gridLine(vec2 g, float spacing) {
    vec2 c = g / spacing;
    vec2 w = max(fwidth(c), vec2(1e-4));
    vec2 a = abs(fract(c - 0.5) - 0.5) / w;
    return (1.0 - clamp(min(a.x, a.y), 0.0, 1.0)) * (1.0 - smoothstep(0.12, 0.45, max(w.x, w.y)));
}
float digitAt(vec2 q, float n) {       // the atlas's digits (mirrored there, as the rain draws them)
    if (q.x < 0.0 || q.x >= 1.0 || q.y < 0.0 || q.y >= 1.0) return 0.0;
    return glyphAt(56.0 + n, vec2(1.0 - q.x, 1.0 - q.y), 12.0 * uPx);
}
// A number of four digits at `at` (px, its lower left), 12 logical px high.
float number(vec2 frag, vec2 at, float v) {
    vec2 q = (frag - at) / (vec2(7.5, 12.0) * uPx);
    if (q.x < 0.0 || q.x >= 4.0 || q.y < 0.0 || q.y >= 1.0) return 0.0;
    float i = floor(q.x);
    float d = mod(floor(v / pow(10.0, 3.0 - i)), 10.0);
    return digitAt(vec2(fract(q.x), q.y), d);
}
#endif

//! pass xs 256x1
// Which 256ths of the screen's width the model covers. It asks one in 160 rows of the G-buffer.
void main() {
    float x = gl_FragCoord.x / 256.0, on = 0.0;
    for (int i = 0; i < 160; i++) on = max(on, step(1e-6, texture(uGbuf, vec2(x, (float(i) + 0.5) / 160.0)).w));
    outColor = vec4(on);
}
//! pass ys 1x256
void main() {
    float y = gl_FragCoord.y / 256.0, on = 0.0;
    for (int i = 0; i < 160; i++) on = max(on, step(1e-6, texture(uGbuf, vec2((float(i) + 0.5) / 160.0, y)).w));
    outColor = vec4(on);
}

//! pass sheet screen
//! vertex
out vec2 vUV;
flat out vec4 vBox;                     // the model's extent on the screen, px: x0 y0 x1 y1
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
    vec2 lo = vec2(256.0), hi = vec2(-1.0);
    for (int i = 0; i < 256; i++) {
        if (texelFetch(uPass_xs, ivec2(i, 0), 0).r > 0.5) { lo.x = min(lo.x, float(i)); hi.x = float(i); }
        if (texelFetch(uPass_ys, ivec2(0, i), 0).r > 0.5) { lo.y = min(lo.y, float(i)); hi.y = float(i); }
    }
    vBox = hi.x < lo.x || hi.y < lo.y ? vec4(-1e4) : vec4(lo, hi + 1.0) / 256.0 * uScreen.xyxy;
}
//! fragment
in vec2 vUV;
flat in vec4 vBox;
void main() {
    vec2 uv = vUV, frag = gl_FragCoord.xy;
    vec4 g = texture(uGbuf, uv);
    float m = music(uP_react), u = uPx;
    vec3 col = mix(uBg, uBg2, uv.y * 0.5);
    // The sheet: a fine square grid, like drafting film.
    vec2 gp = frag / (20.0 * u);
    float film = max(line1(abs(fract(gp.x - 0.5) - 0.5) * 20.0 * u), line1(abs(fract(gp.y - 0.5) - 0.5) * 20.0 * u));
    col = mix(col, uN3, film * 0.35);
    if (g.w > 0.0) {
        vec4 a = texture(uGaux, uv);
        vec3 nw = transpose(mat3(uView)) * g.xyz;
        float lit = clamp(0.1 + 0.65 * a.r + 0.25 * (0.5 + 0.5 * nw.y), 0.0, 1.0);
        col = mix(uBg2, uN3, 0.6);                                      // the model's own ground
        // The sweep on a kick: a line that crosses the sheet, with fresh hatching behind it.
        vec2 s0 = slant((frag - 0.5 * uScreen) / uScreen.y);
        float wet = 0.0;
        for (int k = 0; k < 4; k++) {
            vec2 kk = musicKickAt(k, uP_react);
            float x = s0.x + 0.9 - kk.x * 2.2;
            wet = max(wet, kk.y * smoothstep(0.0, -0.02, x) * exp(x * 3.5));
        }
        vec2 h = slant(frag / u);
        float pitch = uP_hatch;
        float l1 = line1(abs(fract(h.y / pitch) - 0.5) * pitch * u - 0.5);
        float l2 = line1(abs(fract(h.x / pitch) - 0.5) * pitch * u - 0.5);
        // A hatch finer than the pixels, as in a thumbnail, becomes its mean tone and not a moire.
        float fine = smoothstep(1.5, 3.0, pitch * u);
        l1 = mix(min(1.0, 1.0 / max(pitch * u, 1e-3)) * 0.8, l1, fine);
        l2 = mix(min(1.0, 1.0 / max(pitch * u, 1e-3)) * 0.8, l2, fine);
        // Light ink on a dark sheet: it is the light that is drawn.
        float half_ = smoothstep(0.3, 0.4, lit), full = smoothstep(0.6, 0.7, lit);
        vec3 ink = mix(uN7, uHead, wet);
        col = mix(col, ink, l1 * half_ * (0.5 + 0.5 * wet));
        col = mix(col, ink, l2 * full * (0.5 + 0.5 * wet));
        // The outline. A smooth model has no edge where it turns away, so its silhouette comes from
        // a jump in depth, drawn on the near side: 1 px stays 1 px.
        vec2 tx = 1.0 / vec2(textureSize(uGbuf, 0));
        vec4 z4 = vec4(texture(uGbuf, uv + vec2(tx.x, 0.0)).w, texture(uGbuf, uv - vec2(tx.x, 0.0)).w,
                       texture(uGbuf, uv + vec2(0.0, tx.y)).w, texture(uGbuf, uv - vec2(0.0, tx.y)).w);
        z4 = mix(vec4(1e4), z4, step(vec4(1e-6), z4));
        vec4 jump = (z4 - g.w) / max(g.w, 1e-3);
        float sil = smoothstep(0.03, 0.07, max(max(jump.x, jump.y), max(jump.z, jump.w)));
        col = mix(col, mix(uFg, uHead, clamp(musicKick(uP_react) * 1.2, 0.0, 1.0)), sil);
    } else if (uP_dims > 0.5 && vBox.x > -1e3) {
        // The dimensions, behind the model: brackets at the box's corners, a line below and one
        // beside it.
        vec2 lo = vBox.xy - 14.0 * u, hi = vBox.zw + 14.0 * u;
        float ink = 0.0, hot = 0.0;
        vec2 c = vec2(frag.x < 0.5 * (lo.x + hi.x) ? lo.x : hi.x, frag.y < 0.5 * (lo.y + hi.y) ? lo.y : hi.y);
        vec2 dir = vec2(frag.x < 0.5 * (lo.x + hi.x) ? 1.0 : -1.0, frag.y < 0.5 * (lo.y + hi.y) ? 1.0 : -1.0);
        vec2 r = (frag - c) * dir;
        float arm = 16.0 * u;
        ink = max(line1(r.y) * step(-0.5, r.x) * step(r.x, arm), line1(r.x) * step(-0.5, r.y) * step(r.y, arm));
        // Width: a line 26 px below the box, end ticks at 20 degrees, a tick every tenth.
        float yb = lo.y - 26.0 * u, xl = lo.x - 26.0 * u;
        float inX = step(lo.x, frag.x) * step(frag.x, hi.x), inY = step(lo.y, frag.y) * step(frag.y, hi.y);
        ink = max(ink, line1(frag.y - yb) * inX);
        float tx = (frag.x - lo.x) / max(hi.x - lo.x, 1.0) * 10.0;
        ink = max(ink, line1(abs(fract(tx - 0.5) - 0.5) / max(fwidth(tx), 1e-4)) * step(abs(frag.y - yb - 3.0 * u), 3.0 * u) * inX * 0.8);
        ink = max(ink, line1(frag.x - xl) * inY);
        float ty = (frag.y - lo.y) / max(hi.y - lo.y, 1.0) * 10.0;
        ink = max(ink, line1(abs(fract(ty - 0.5) - 0.5) / max(fwidth(ty), 1e-4)) * step(abs(frag.x - xl - 3.0 * u), 3.0 * u) * inY * 0.8);
        // The numbers: millimetres, with the model's radius as a metre.
        vec3 size = (uBoxHi - uBoxLo) * 1000.0;
        float wide = max(size.x, size.z);
        ink = max(ink, number(frag, vec2(0.5 * (lo.x + hi.x) - 15.0 * u, yb - 17.0 * u), wide) * 0.9);
        ink = max(ink, number(frag, vec2(xl - 36.0 * u, 0.5 * (lo.y + hi.y) - 6.0 * u), size.y) * 0.9);
        // The loudness on the height's line: a marker cut at 20 degrees.
        float lv = (musicLevel(0.1, uP_react, 0.0) + musicLevel(0.5, uP_react, 0.0) + musicLevel(0.9, uP_react, 0.0)) / 3.0;
        vec2 mk = frag - vec2(xl, lo.y + (hi.y - lo.y) * lv);
        hot = step(0.0, mk.x) * step(mk.x, 9.0 * u) * step(abs(mk.y) + mk.x * 0.364, 4.0 * u) * step(0.001, m);
        col = mix(col, uN9, ink * 0.75);
        col = mix(col, uAcc, hot);
    }
    outColor = vec4(finish(col), 1.0);
}

//! pass lines screen edges blend=over
//! vertex
layout(location = 0) in vec3 aPos;
out float vRun;
out float vZ;
void main() {
    vRun = dot(aPos, vec3(1.7, 2.3, 1.1)) * 34.0;          // along any edge: what its dashes count
    vec4 v = uView * vec4(aPos, 1.0);
    vZ = -v.z;
    gl_Position = uProj * v;
}
//! fragment
in float vRun;
in float vZ;
uniform float uWire;            // 1 for a crease, less for the wireframe of smooth ground (mesh.py)
void main() {
    float k = musicKick(uP_react);
    vec2 nd = gl_FragCoord.xy / uScreen * 2.0 - 1.0;
    float v = (1.0 - 0.28 * dot(nd * 0.75, nd * 0.75)) * uDim;
    // Hidden or not: the G-buffer's depth here says what is in front. That needs no depth pass and
    // no second draw of the edges.
    float z = texture(uGbuf, gl_FragCoord.xy / uScreen).w;
    if (z > 0.0 && vZ > z * 1.012 + 0.006) {
        float a = step(fract(vRun), 0.5) * 0.4 * step(1.0, uWire);
        outColor = vec4(uN7 * a * v, a);
    } else {
        vec3 col = mix(uFg, uHead, clamp(k * 1.2, 0.0, 1.0));
        outColor = vec4(col * v, 1.0) * uWire;
    }
}
