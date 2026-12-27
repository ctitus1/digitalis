// DIGITALIS · the stage of the effects on models: the ground that a model stands on, its outline, and
// the ink that light is drawn in. Made after the scenes, so that a model looks like one of them: dark
// graphite, a scanner's rings on the floor, one accent for what is lit.
uniform float uFloor, uTop, uFloorOn;       // the model's lowest and highest point; is there a floor
uniform vec3 uFH0, uFH1, uFH2;              // screen -> floor homography (mesh.py floor_homography)
uniform vec2 uFoot;                         // the model's footprint, half extents in x and z

const vec3 KEY = vec3(-0.6804, 0.6203, 0.3902);     // mesh.py's key light (view space)
const float WAVE = 1.5;                     // how fast the music travels over the model and the floor (R/s)

// How high y is on the model: 0 at its foot, 1 at its top.
float heightOf(float y) { return clamp((y - uFloor) / max(uTop - uFloor, 1e-3), 0.0, 1.0); }
// Light as ink, x 0..1: the accent's dark step, the accent, and only at the very end its bright one.
vec3 lightInk(float x) {
    x = clamp(x, 0.0, 1.0);
    return x < 0.55 ? mix(uA7, uAcc, x / 0.55) : mix(uAcc, uHead, (x - 0.55) / 0.45);
}
// How far to move p, a point of a surface with normal n, along that surface to the middle of the
// line of a field that it is nearest to. `off` is the field there less the line's, g the field's
// slope. This gathers loose samples into lines, on a wall and on a level top alike.
vec3 ontoLine(vec3 n, vec3 g, float off, float most) {
    vec3 t = g - n * dot(n, g);
    vec3 d = -t * off / max(dot(t, t), 1e-4);
    return d * min(1.0, most / max(length(d), 1e-6));
}

#ifdef FRAGMENT
// The floor under a pixel: its xz there. False above the horizon, or with the floor off.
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
// The scanner's rings round the point `at` on the floor: dots a few pixels apart, on circles that
// grow further apart. A kick and each note cross them as they cross the road of LiDAR · City, with
// the bass ahead of the camera's side. x: how much of a dot is here, y: how lit it is.
vec2 rings(vec2 p, vec2 at, float react) {
    vec2 d = p - at;
    float r = length(d);
    float k = log(max(r, 0.05) / 0.5) / 0.115, w = max(fwidth(k), 1e-4);
    float n = floor(k + 0.5), line = 1.0 - clamp(abs(k - n) / w - 0.15 * uPx, 0.0, 1.0);
    // The dots, by the angle at this ring's own radius: halves of a period that doubles, so that they
    // stay about 4 px apart near and far.
    float th = atan(d.y, d.x) / TAU, px = max(fwidth(fract(th + 0.25)) < 0.5 ? fwidth(fract(th + 0.25)) : 1.0, 1e-6);
    float turns = exp2(floor(log2(1.0 / (px * 3.6 * uPx))));
    float dots = smoothstep(0.62, 0.3, abs(fract(th * turns) - 0.5) * 2.0);
    line *= mix(0.38, 1.0, dots) * step(-0.5, k) * (1.0 - smoothstep(0.25, 0.6, w));
    if (line <= 0.0 || music(react) <= 0.0) return vec2(line, 0.0);
    vec2 was = musicHeard(abs(th) * 1.2, max(0.5 * exp(n * 0.115) - 0.5, 0.0) / WAVE, react);
    return vec2(line, clamp(was.g * 1.1 + smoothstep(0.35, 0.95, was.r) * 0.75, 0.0, 1.0));
}
// The ground behind and under a model.
vec3 stage(vec2 uv, float react) {
    vec3 col = mix(uBg, uBg2, uv.y * 0.55);
    vec2 p;
    if (!floorAt(uv, p)) return col;
    float far = length(p);
    col = mix(col, uN4, gridLine(p, 1.0) * 0.45 * exp(-far * 0.3));
    vec2 r = rings(p, vec2(0.0), react);
    float fade = exp(-far * 0.36);
    col = mix(col, mix(uN6, lightInk(0.35 + 0.65 * r.y), r.y), r.x * fade * mix(0.8, 1.0, r.y));
    vec2 q = p / max(uFoot * 1.15, vec2(0.05));
    return col * (1.0 - 0.5 * exp(-dot(q, q) * 1.5));               // the model's contact shadow
}
// A G-buffer pixel's outline. x: a line on the near side of each step in depth. y: a glow that
// starts at the outline and is gone `reach` px inside it. Fresnel alone can't tell an outline from a
// flat face that is seen at a slant, and would paint a laptop's lid from edge to edge.
vec2 outline(vec2 uv, vec4 g, float reach) {
    vec2 px = 1.0 / uScreen;
    vec4 z = vec4(texture(uGbuf, uv + vec2(px.x, 0.0)).w, texture(uGbuf, uv - vec2(px.x, 0.0)).w,
                  texture(uGbuf, uv + vec2(0.0, px.y)).w, texture(uGbuf, uv - vec2(0.0, px.y)).w);
    z = mix(vec4(1e4), z, step(vec4(1e-6), z)) / max(g.w, 1e-3) - 1.0;
    float line = smoothstep(0.02, 0.05, max(max(z.x, z.y), max(z.z, z.w))), glow = 0.0;
    if (reach > 0.0) {
        // A wide glow takes twice the taps: with twelve its steps are seen as facets.
        int n = reach > 14.0 ? 24 : 12;
        for (int i = 0; i < n; i++) {
            float a = float(i) * 2.39996, d = reach * (float(i) + 1.0) / float(n);
            float w = texture(uGbuf, uv + vec2(cos(a), sin(a)) * d * px).w;
            glow += w <= 0.0 ? 1.0 : smoothstep(1.03, 1.09, w / g.w);
        }
        glow = min(glow / (0.583 * float(n)), 1.0);
    }
    return vec2(line, glow * glow);
}
// 1 where a surface curves, less on a flat face. A flat one that is seen at a slant has the same
// fresnel all over, and would be one blot of light.
float roundness(vec3 n) { return mix(0.3, 1.0, smoothstep(0.0005, 0.005, length(fwidth(n)))); }
// How much of a background pixel the model's outline covers: it smooths the G-buffer's hard edge.
float fringe(vec2 uv) {
    vec2 px = 1.0 / uScreen;
    vec4 z = vec4(texture(uGbuf, uv + vec2(px.x, 0.0)).w, texture(uGbuf, uv - vec2(px.x, 0.0)).w,
                  texture(uGbuf, uv + vec2(0.0, px.y)).w, texture(uGbuf, uv - vec2(0.0, px.y)).w);
    return dot(step(vec4(1e-6), z), vec4(0.22));
}
// finish() without its layers and noise, for passes that draw a dense model's own triangles.
vec4 stageLit(vec3 col) {
    vec2 n = gl_FragCoord.xy / uScreen * 2.0 - 1.0;
    return vec4(col * (1.0 - 0.28 * dot(n * 0.75, n * 0.75)) * uDim, 1.0);
}
#endif
