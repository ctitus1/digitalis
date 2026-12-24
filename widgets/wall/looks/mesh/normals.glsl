//! look normals
//! name "Normals"
//! about "Needles all over the surface, each pointing the way it faces there."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion always
//! cost medium
//! group lines
//! param spacing float 16.0 48.0 26.0 "Needle spacing"
//! param length  float 0.3 1.3 1.0    "Needle length"
//! param lines   float 0.0 1.0 0.5    "Shading lines"
//! param react   float 0.0 1.0 0.6    "Music"

// A screen pass on the G-buffer. The surface is a matcap: the view normal against a light that
// circles the eye's axis, kept dark so that the needles show. Isophotes (lines of equal light, one
// each tenth) are 1 px in the accent's dim step. A needle starts at each point of a screen grid,
// every `spacing` logical px, and is as long as the normal there leans across the screen. Music: a
// needle's length follows its height's band, bass at the feet, and a kick flares them all.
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
float segd(vec2 p, vec2 b) {                    // distance from p to the segment 0-b
    return length(p - b * clamp(dot(p, b) / max(dot(b, b), 1e-6), 0.0, 1.0));
}
#endif

//! pass show screen
void main() {
    vec2 uv = vUV, frag = gl_FragCoord.xy;
    vec4 g = texture(uGbuf, uv);
    float m = music(uP_react), kk = musicKick(uP_react);
    // The light that circles the eye's axis.
    float la = uTime * TAU / 60.0;
    vec3 L = normalize(vec3(0.75 * cos(la), 0.75 * sin(la), 0.65));
    float x = 0.5 + 0.5 * dot(g.xyz, L);
    float xs = x * 10.0;
    float iso = 1.0 - clamp(abs(fract(xs - 0.5) - 0.5) / max(fwidth(xs), 1e-4), 0.0, 1.0);
    vec3 col;
    if (g.w <= 0.0) {
        col = mix(uBg, uBg2, uv.y * 0.55);
        vec2 p;
        if (floorAt(uv, p)) {
            float fade = exp(-length(p) * 0.25);
            col = mix(col, uN3, gridLine(p, 0.25) * 0.6 * fade);
            col = mix(col, uN5, gridLine(p, 1.0) * 0.5 * fade);
            vec2 q = p / max(uFoot * 1.15, vec2(0.05));
            col *= 1.0 - 0.45 * exp(-dot(q, q) * 1.5);
        }
    } else {
        vec4 a = texture(uGaux, uv);
        col = mix(uBg2, cmap(0.1 + 0.45 * x), x * x * 0.7);   // (the colormap starts at a mid grey: from the dark up to it)
        col = mix(col, mix(uA7, uAcc, 0.35), iso * uP_lines * (0.45 + 0.55 * x));
        col = mix(col, uA7, pow(a.g, 3.0) * 0.4);               // the outline
    }
    // The needles, from each grid point around this pixel that lies on the model.
    float G = uP_spacing * uPx;
    vec2 cell = floor(frag / G);
    float ink = 0.0, tip = 0.0;
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 q = (cell + vec2(float(i), float(j)) + 0.5) * G;
            vec4 gq = texture(uGbuf, q / uScreen);
            if (gq.w <= 0.0) continue;
            float hq = texture(uGaux, q / uScreen).a;
            // At most 1.45 cells: a pixel looks one cell around its own, so a longer needle would
            // be cut.
            float len = min(G * 1.1 * uP_length * (0.45 + 1.3 * musicLevel(hq, uP_react, 0.55 / 1.3)) * (1.0 + 0.6 * kk), G * 1.45);
            vec2 b = gq.xy * len;
            vec2 d = frag - q;
            float w = 0.55 * uPx;
            ink = max(ink, 1.0 - clamp(segd(d, b) - w, 0.0, 1.0));
            tip = max(tip, 1.0 - clamp(length(d - b) - 1.4 * uPx, 0.0, 1.0));
        }
    }
    col = mix(col, mix(uAcc, uA10, 0.4), ink * 0.9 * uShow);
    col = mix(col, mix(uHead, uA12, clamp(kk, 0.0, 1.0)), tip * uShow);
    outColor = vec4(finish(col), 1.0);
}
