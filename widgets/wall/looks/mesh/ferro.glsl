//! look ferro
//! name "Ferro"
//! about "Liquid metal in spikes that grow with the bass."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! lod 1                    // the skin from LOD1 (mesh.py skin_lod): the dragon's 100 000, not its 300 000
//! cost medium
//! group solid
//! param spikes float 0.0 1.0 0.5  "Spikes"
//! param waves  float 0.0 1.0 0.5  "Waves"
//! param gloss  float 0.0 1.0 0.7  "Gloss"
//! param react  float 0.0 1.0 0.7  "Music"

// Drawn from the model itself. Every vertex is pushed out by a field that depends on its position
// alone, so vertices in the same place move alike. They move along the normal, or in a flat-shaded
// model along the line from the centre: its corners are split vertices, and the skin would tear.
// Music: the spikes, at half height in silence, grow with the bass, each height swells with its
// band, and a kick is a ripple down from the crown.
uniform float uFloor, uTop, uFloorOn, uFlat;
uniform vec3 uFH0, uFH1, uFH2, uEye;
uniform vec2 uFoot;

const float SPACING = 0.17;

// The push at p (model space); h is its height (0 feet .. 1 crown), tip the spike's share.
float field(vec3 p, float h, out float tip) {
    // The waves.
    float t = uTime;
    float w = sin(p.x * 2.6 + t * 0.7) * sin(p.y * 3.1 - t * 0.9) * sin(p.z * 2.3 + t * 0.5);
    w += 0.5 * sin(p.x * 5.3 - p.z * 4.1 + t * 1.3) * sin(p.y * 4.7 + t * 1.1);
    float d = w * 0.028 * uP_waves;
    // The spikes: cones around the points of a lattice through the model, as tall as the skin
    // passes near their point. The spacing is R/6 and each reaches half way to the next, so they
    // meet at zero.
    vec3 q = p / SPACING;
    float cone = pow(clamp(1.0 - length(q - floor(q + 0.5)) * 2.0, 0.0, 1.0), 2.6);
    float grow = (0.35 + 0.8 * musicLevel(0.05, uP_react, 0.1875)) * (1.0 + 0.25 * musicLevel(h, uP_react, 0.0));
    tip = cone * grow;
    d += cone * 0.2 * uP_spikes * grow;
    // Each height swells with its band; a kick's ripple runs down from the crown.
    d += 0.025 * musicLevel(h, uP_react, 0.0);
    d += 0.04 * musicRing(1.0 - h, 1.6, 0.06, 2.5, uP_react);
    return d;
}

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
#endif

//! pass bg screen clear depth
void main() {
    vec2 uv = vUV;
    vec3 col = mix(uBg, uBg2, uv.y * 0.55);
    vec2 p;
    if (floorAt(uv, p)) {
        float fade = exp(-length(p) * 0.25);
        col = mix(col, uN3, gridLine(p, 0.25) * 0.6 * fade);
        col = mix(col, uN5, gridLine(p, 1.0) * 0.5 * fade);
        vec2 q = p / max(uFoot * 1.2, vec2(0.05));
        col *= 1.0 - 0.5 * exp(-dot(q, q) * 1.4);
    }
    outColor = vec4(finish(col), 1.0);
    gl_FragDepth = 0.99999;
}

//! pass skin screen mesh depth
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec3 vW;
out vec3 vN;
out float vTip;
void main() {
    float H = max(uTop - uFloor, 1e-3);
    float h = clamp((aPos.y - uFloor) / H, 0.0, 1.0);
    vec3 n = octDecode(aNrm);
    vec3 r = normalize(aPos + vec3(1e-5));
    float tip;
    float d = field(aPos, h, tip);
    // The field's slope, by finite differences, and the normal bent by it.
    const float E = 0.004;
    float t_;
    vec3 g = vec3(field(aPos + vec3(E, 0.0, 0.0), h, t_), field(aPos + vec3(0.0, E, 0.0), h + E / H, t_),
                  field(aPos + vec3(0.0, 0.0, E), h, t_)) - d;
    g /= E;
    vN = normalize(n - (g - dot(g, n) * n));
    vW = aPos + (uFlat > 0.5 ? r : n) * d;
    vTip = tip;
    gl_Position = uProj * (uView * vec4(vW, 1.0));
}
//! fragment
in vec3 vW;
in vec3 vN;
in float vTip;
void main() {
    vec3 N = normalize(gl_FrontFacing ? vN : -vN);
    vec3 V = normalize(uEye - vW);
    if (dot(N, V) < 0.0) N = normalize(N - V * dot(N, V) * 1.02);
    vec3 R = reflect(-V, N);
    float nv = max(dot(N, V), 0.0);
    float F = 0.06 + 0.94 * pow(1.0 - nv, 5.0);
    // The studio that the mirror shows: a neutral key box up left, the accent's strip behind, the
    // floor's dull band below the horizon, and dark everywhere else.
    mat3 toWorld = transpose(mat3(uView));
    vec3 key = toWorld * normalize(vec3(-0.55, 0.75, 0.35));
    vec3 back = toWorld * normalize(vec3(0.75, 0.15, -0.65));
    float sharp = mix(0.6, 0.97, uP_gloss);
    float kb = smoothstep(sharp, mix(sharp, 1.0, 0.6), dot(R, key));
    float bb = smoothstep(sharp + 0.02, mix(sharp, 1.0, 0.7), dot(R, back));
    float fl = smoothstep(0.0, -0.25, R.y) * 0.35;
    vec3 env = uFg * kb * 1.3 + uAcc * bb * 0.75 + uN6 * fl + uBg2 * 0.3;
    vec3 col = uBg2 * 0.9 + uN4 * 0.25 * max(dot(N, key), 0.0);
    col += env * mix(0.35, 1.0, F) * (0.4 + 0.6 * uP_gloss);
    // The tips are lit as they rise.
    col = mix(col, uHead, smoothstep(0.5, 1.2, vTip) * 0.5 * uP_spikes);
    vec2 nd = gl_FragCoord.xy / uScreen * 2.0 - 1.0;
    outColor = vec4(col * (1.0 - 0.28 * dot(nd * 0.75, nd * 0.75)) * uDim, 1.0);
}
