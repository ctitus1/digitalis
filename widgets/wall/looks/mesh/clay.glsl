//! look clay
//! name "Clay"
//! about "Grey clay in soft shadow, its edges lit from below."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion none
//! cost medium
//! group solid
//! use stage
//! param ao     float 0.0 1.5 1.0  "Shadows"
//! param bands  int   0 6 4        "Tones"
//! param rim    float 0.0 1.0 0.6  "Rim"
//! param react  float 0.0 1.0 0.5  "Music"

// Ambient occlusion from the G-buffer alone, at half size. Eight taps on a spiral, turned by blue
// noise, ask how far a neighbouring point rises above this one's tangent plane (the "Alchemy"
// estimator). The screen pass takes the mean of nine around a pixel, without those at another
// depth. Its tones are the key light and the sky's fill times the occlusion, in flat steps (0:
// smooth). Music: the rim at each height has that band's strength, bass at the feet, and a kick
// sends a bar of light across the model.

#ifdef FRAGMENT
// A pixel's point in view space, from its linear depth.
vec3 viewPos(vec2 uv, float z) { return vec3((uv * 2.0 - 1.0) * z / vec2(uProj[0][0], uProj[1][1]), -z); }
#endif

//! pass ao half float
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    vec4 g = texture(uGbuf, uv);
    if (g.w <= 0.0) { outColor = vec4(1.0, 0.0, 0.0, 1.0); return; }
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
    outColor = vec4(clamp(1.0 - occ * 0.045, 0.0, 1.0), g.w, 0.0, 1.0);
}

//! pass show screen
void main() {
    vec2 uv = vUV;
    vec4 g = texture(uGbuf, uv);
    vec3 col;
    if (g.w <= 0.0) {
        col = mix(stage(uv, uP_react), uN6, fringe(uv));
    } else {
        vec4 a = texture(uGaux, uv);
        // Eight samples a pixel leave a grain. The blue noise under them is even over a few texels,
        // so their mean has none.
        vec2 sum = vec2(1e-4);
        for (int j = -1; j <= 1; j++) {
            for (int i = -1; i <= 1; i++) {
                vec2 s = texture(uPass_ao, uv + vec2(float(i), float(j)) * 3.0 / uScreen).rg;
                sum += vec2(s.r, 1.0) * smoothstep(0.03, 0.01, abs(s.g / g.w - 1.0));
            }
        }
        float ao = sum.y > 0.5 ? sum.x / sum.y : texture(uPass_ao, uv).r;
        ao = mix(1.0, ao, min(uP_ao, 1.0));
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
        t *= t * (1.5 - 0.5 * t);                                       // dark clay: only what faces the light is pale
        col = t < 0.5 ? mix(uBg2, uN5, t * 2.0) : mix(uN5, uN9, t * 2.0 - 1.0);
        col = mix(col, mix(uBg, uA5, 0.5), (1.0 - ao) * 0.55);          // the folds: a warm dark, not black
        // The rim, lit from below in the accent. With music, each height by its band.
        vec2 o = outline(uv, g, 26.0 * uPx);
        float rim = 1.25 * o.y * (0.25 + 0.75 * smoothstep(0.5, -0.7, nw.y)) * uP_rim;
        rim *= 0.35 + 1.5 * musicLevel(a.a, uP_react, 0.4333);
        col = mix(col, uAcc, clamp(rim, 0.0, 1.0));
        // A kick: a bar of light that crosses the model along the 20 degree slant.
        vec2 s = slant((gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y);
        float bar = 0.0;
        for (int k = 0; k < 4; k++) {
            vec2 kk = musicKickAt(k, uP_react);
            float x = (s.x + 0.75 - kk.x * 1.9) / 0.05;
            bar += kk.y * exp(-x * x - kk.x * 2.0);
        }
        col = mix(col, lightInk(0.5 + 0.5 * a.r), clamp(bar, 0.0, 1.0) * (0.2 + 0.8 * a.r) * 0.85);
    }
    outColor = vec4(finish(col), 1.0);
}
