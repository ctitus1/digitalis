//! look normals
//! name "Normals"
//! about "Needles all over the surface, each pointing the way it faces there."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion always
//! cost medium
//! group lines
//! use stage
//! param spacing float 16.0 48.0 26.0 "Needle spacing"
//! param length  float 0.3 1.3 1.0    "Needle length"
//! param lines   float 0.0 1.0 0.5    "Shading lines"
//! param react   float 0.0 1.0 0.6    "Music"

// A screen pass on the G-buffer. The surface is a matcap: the view normal against a light that
// circles the eye's axis, kept dark so that the needles show. Isophotes (lines of equal light, one
// each tenth) are 1 px in the accent's dim step. A needle starts at each point of a screen grid,
// every `spacing` logical px, and is as long as the normal there leans across the screen. Music: a
// needle's length follows its height's band, bass at the feet, and a kick runs up the model and flares
// them.

#ifdef FRAGMENT
float segd(vec2 p, vec2 b) {                    // distance from p to the segment 0-b
    return length(p - b * clamp(dot(p, b) / max(dot(b, b), 1e-6), 0.0, 1.0));
}
#endif

//! pass show screen
void main() {
    vec2 uv = vUV, frag = gl_FragCoord.xy;
    vec4 g = texture(uGbuf, uv);
        // The light that circles the eye's axis.
    float la = uTime * TAU / 60.0;
    vec3 L = normalize(vec3(0.75 * cos(la), 0.75 * sin(la), 0.65));
    float x = 0.5 + 0.5 * dot(g.xyz, L);
    float xs = x * 10.0;
    float iso = 1.0 - clamp(abs(fract(xs - 0.5) - 0.5) / max(fwidth(xs), 1e-4), 0.0, 1.0);
    vec3 col;
    if (g.w <= 0.0) {
        col = mix(stage(uv, uP_react), uN7, fringe(uv));
    } else {
        vec4 a = texture(uGaux, uv);
        col = mix(uBg * 0.75, uN4, x * x);
        col = mix(col, mix(uN5, uN7, x), iso * uP_lines * (0.5 + 0.7 * x));
        col = mix(col, uN9, outline(uv, g, 0.0).x * 0.7);
    }
    // The needles, from each grid point around this pixel that lies on the model.
    float G = uP_spacing * uPx;
    vec2 cell = floor(frag / G);
    float ink = 0.0, tip = 0.0, hot = 0.0, end = 0.0;
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 q = (cell + vec2(float(i), float(j)) + 0.5) * G;
            vec4 gq = texture(uGbuf, q / uScreen);
            if (gq.w <= 0.0) continue;
            float hq = texture(uGaux, q / uScreen).a;
            vec2 was = musicHeard(0.0, hq * (uTop - uFloor) / WAVE, uP_react);
            // At most 1.45 cells: a pixel looks one cell around its own, so a longer needle would
            // be cut.
            float len = min(G * 1.1 * uP_length * (0.45 + 1.3 * musicLevel(hq, uP_react, 0.55 / 1.3)) * (1.0 + 0.7 * was.g), G * 1.45);
            vec2 b = gq.xy * len;
            vec2 d = frag - q;
            float line = 1.0 - clamp(segd(d, b) - 0.5 * uPx, 0.0, 1.0);
            if (line > ink) { ink = line; end = clamp(dot(d, b) / max(dot(b, b), 1e-3), 0.0, 1.0); hot = was.g; }
            // The tip, a dot; where the surface faces the eye there is only the dot.
            tip = max(tip, (1.0 - clamp(length(d - b) - 1.4 * uPx, 0.0, 1.0)) * (0.35 + 0.65 * smoothstep(0.1, 0.5, length(gq.xy))));
        }
    }
    // A needle goes from grey at its foot to the accent at its tip; a kick heats it to its foot.
    col = mix(col, mix(uN9, lightInk(0.4 + 0.3 * end + 0.3 * hot), max(smoothstep(0.0, 0.7, end), hot)), ink * mix(0.75, 1.0, max(end, hot)) * uShow);
    col = mix(col, lightInk(0.6 + 0.4 * hot), tip * uShow);
    outColor = vec4(finish(col), 1.0);
}
