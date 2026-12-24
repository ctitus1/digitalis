//! look clay
//! name "Clay"
//! about "Grey clay in soft shadow, its edges lit from below."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion none
//! cost medium
//! group solid
//! param ao     float 0.0 1.5 1.0  "Shadows"
//! param bands  int   0 6 4        "Tones"
//! param rim    float 0.0 1.0 0.6  "Rim"
//! param react  float 0.0 1.0 0.5  "Music"

// Ambient occlusion from the G-buffer alone, at half size. Eight taps on a spiral, turned by blue
// noise, ask how far a neighbouring point rises above this one's tangent plane (the "Alchemy"
// estimator). The screen pass reads it smoothed. Its tones are the key light and the sky's fill
// times the occlusion, in flat steps (0: smooth). Music: the rim at each height has that band's
// strength, bass at the feet, and a kick sends a bar of light across the model.
uniform float uFloor, uTop, uFloorOn;
uniform vec3 uFH0, uFH1, uFH2;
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
// A pixel's point in view space, from its linear depth.
vec3 viewPos(vec2 uv, float z) { return vec3((uv * 2.0 - 1.0) * z / vec2(uProj[0][0], uProj[1][1]), -z); }
#endif

//! pass ao half
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    vec4 g = texture(uGbuf, uv);
    if (g.w <= 0.0) { outColor = vec4(1.0); return; }
    vec3 p = viewPos(uv, g.w);
    // The spiral's radius: a seventh of the model's, as seen at this depth.
    vec2 rad = 0.14 * vec2(uProj[0][0], uProj[1][1]) * 0.5 / g.w;
    float turn = blue(gl_FragCoord.xy) * TAU;
    float occ = 0.0;
    for (int i = 0; i < 8; i++) {
        float t = (float(i) + 0.5) / 8.0;
        float a = turn + float(i) * 2.39996;
        vec2 o = vec2(cos(a), sin(a)) * rad * sqrt(t);
        vec4 s = texture(uGbuf, uv + o);
        if (s.w <= 0.0) continue;
        vec3 v = viewPos(uv + o, s.w) - p;
        float d2 = dot(v, v);
        occ += max(dot(g.xyz, v) - 0.004 * g.w, 0.0) / (d2 + 0.0004) * step(d2, 0.05);
    }
    outColor = vec4(clamp(1.0 - occ * 0.045, 0.0, 1.0));
}

//! pass show screen
void main() {
    vec2 uv = vUV;
    vec4 g = texture(uGbuf, uv);
    vec3 col;
    if (g.w <= 0.0) {
        col = mix(uBg, uBg2, uv.y * 0.55);
        vec2 p;
        if (floorAt(uv, p)) {
            float fade = exp(-length(p) * 0.25);
            col = mix(col, uN3, gridLine(p, 0.25) * 0.6 * fade);
            col = mix(col, uN5, gridLine(p, 1.0) * 0.5 * fade);
            vec2 q = p / max(uFoot * 1.15, vec2(0.05));
            col *= 1.0 - 0.5 * exp(-dot(q, q) * 1.5);                   // the model's contact shadow
        }
    } else {
        vec4 a = texture(uGaux, uv);
        float ao = mix(1.0, texture(uPass_ao, uv).r, min(uP_ao, 1.0));
        ao = pow(ao, 1.0 + max(uP_ao - 1.0, 0.0) * 2.0);
        vec3 nw = transpose(mat3(uView)) * g.xyz;
        float hemi = 0.5 + 0.5 * nw.y;
        float lit = clamp(0.08 + 0.64 * a.r + 0.28 * hemi, 0.0, 1.0);
        float t = lit;
        if (uP_bands > 0.5) {                                           // flat steps, a pixel of blend between
            float x = lit * uP_bands, fw = max(fwidth(x), 1e-3);
            t = (floor(x) + smoothstep(0.5 - fw, 0.5 + fw, fract(x))) / uP_bands;
        }
        // The occlusion shades the steps smoothly. In steps itself, its grain would break their
        // edges.
        t *= 0.22 + 0.78 * ao;
        col = t < 0.5 ? mix(uN3, uN6, t * 2.0) : mix(uN6, uN10, t * 2.0 - 1.0);
        col = mix(col, mix(uBg, uA5, 0.5), (1.0 - ao) * 0.55);          // the folds: a warm dark, not black
        // The rim: fresnel, lit from below in the accent. With music, each height by its band.
        float rim = pow(a.g, 2.5) * (0.35 + 0.65 * (0.5 - 0.5 * nw.y)) * uP_rim;
        rim *= 0.35 + 1.5 * musicLevel(a.a, uP_react, 0.4333);
        col = mix(col, uAcc, clamp(rim, 0.0, 1.0) * ao);
        // A kick: a bar of light that crosses the model along the 20 degree slant.
        vec2 s = slant((gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y);
        float bar = 0.0;
        for (int k = 0; k < 4; k++) {
            vec2 kk = musicKickAt(k, uP_react);
            float x = (s.x + 0.75 - kk.x * 1.9) / 0.05;
            bar += kk.y * exp(-x * x - kk.x * 2.0);
        }
        col = mix(col, uHead, clamp(bar, 0.0, 1.0) * (0.25 + 0.75 * a.r) * 0.8);
    }
    outColor = vec4(finish(col), 1.0);
}
