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
//! use stage
//! param spikes float 0.0 1.0 0.5  "Spikes"
//! param waves  float 0.0 1.0 0.5  "Waves"
//! param gloss  float 0.0 1.0 0.7  "Gloss"
//! param react  float 0.0 1.0 0.7  "Music"

// Drawn from the model itself, as black liquid metal. Every vertex is pushed out by a field that depends on its position
// alone, so vertices in the same place move alike. They move along the normal, or in a flat-shaded
// model along the line from the centre: its corners are split vertices, and the skin would tear.
// Music: the spikes, at half height in silence, grow with the bass, each height swells with its
// band, and a kick is a ripple down from the crown.
uniform float uFlat;
uniform vec3 uEye;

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

//! pass bg screen clear depth
void main() {
    outColor = vec4(finish(stage(vUV, uP_react)), 1.0);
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
    float F = pow(1.0 - nv, 4.0);
    // The room that the mirror shows is dark, with thin tubes of light round it, level above level:
    // on liquid metal they become lines that follow its shape. Up left hangs a softer key light.
    mat3 toWorld = transpose(mat3(uView));
    vec3 key = toWorld * normalize(vec3(-0.55, 0.75, 0.35)), back = toWorld * normalize(vec3(0.75, 0.15, -0.65));
    float y = R.y * 3.2 + 0.1 * uTime, fw = max(fwidth(R.y * 3.2), 1e-4);
    float thin = mix(0.14, 0.04, uP_gloss), d = abs(fract(y) - 0.5);
    float tube = (1.0 - smoothstep(thin, thin + max(fw, 0.03), d)) * smoothstep(1.1, 0.35, fw);
    tube = mix(2.0 * thin * smoothstep(0.35, 1.1, fw), 1.0, tube);         // too close together: their mean
    tube *= 0.3 + 0.7 * smoothstep(0.0006, 0.005, fw);          // a flat face shows one tube all over: dimmer
    float at = 0.5 + 0.5 * dot(normalize(R.xz + 1e-5), normalize(back.xz));
    float ring = floor(y), lv = musicLevel(fract(ring * 0.381), uP_react, 0.35);
    vec3 col = mix(uBg * 0.6, uN4, 0.5 * max(dot(N, key), 0.0) + 0.25 * smoothstep(-0.2, 1.0, R.y));
    col = mix(col, mix(uN7, uAcc, smoothstep(0.35, 0.8, at)), tube * (0.25 + 0.75 * uP_gloss) * (0.35 + 0.35 * at + 0.5 * lv));
    float kb = smoothstep(mix(0.75, 0.9, uP_gloss), 1.0, dot(R, key));
    col = mix(col, uN10, kb * (0.3 + 0.5 * uP_gloss));
    col = mix(col, uAcc, F * (0.3 + 0.4 * at) * smoothstep(0.0006, 0.005, fw));
    // The tips are lit as they rise.
    col = mix(col, lightInk(0.35 + 0.5 * vTip), smoothstep(0.25, 1.0, vTip) * 0.85 * uP_spikes);
    outColor = stageLit(col);
}
