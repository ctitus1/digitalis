//! look paint
//! name "Paint"
//! about "The picture in flat strokes with crisp edges, on canvas."
//! sources feed mesh
//! needs image
//! scale 0.4
//! motion clip
//! cost medium
//! group print
//! param brush  float 1.0 8.0 4.5  "Brush size"
//! param tones  int   3 12 6       "Tones"
//! param canvas float 0.0 1.0 0.5  "Canvas"
//! param react  float 0.0 1.0 0.3  "Music"

// Kuwahara's filter. Of four overlapping squares around a pixel it takes the mean of the most even
// one: a flat area becomes a stroke, and an edge stays sharp. A square is read in four bilinear
// taps at the brush's mip, at 0.4 of the screen. The screen pass sets the result in `tones` steps
// with soft borders, on a canvas. Music: the brush widens with the bass, and a kick's ring darkens
// the dark parts by a step.

//! pass strokes work new
void main() {
    vec2 px = 1.0 / uRes, uv = gl_FragCoord.xy * px;
    float r = uP_brush * (1.0 + 0.8 * musicLevel(0.0, uP_react, 0.0));
    float lod = log2(max(r * 0.5, 1.0));
    float best = 0.0, bestVar = 1e9;
    for (int q = 0; q < 4; q++) {
        vec2 dir = vec2(q == 1 || q == 3 ? 1.0 : -1.0, q >= 2 ? 1.0 : -1.0);
        float s = 0.0, s2 = 0.0;
        for (int k = 0; k < 4; k++) {
            vec2 o = vec2(k == 1 || k == 3 ? 0.75 : 0.25, k >= 2 ? 0.75 : 0.25) * r;
            float l = srcLod(uv + dir * o * px, lod).a;
            s += l; s2 += l * l;
        }
        float mean = s * 0.25, var = s2 * 0.25 - mean * mean;
        if (var < bestVar) { bestVar = var; best = mean; }
    }
    outColor = vec4(best, sqrt(max(bestVar, 0.0)), 0.0, 1.0);
}

//! pass show screen
// A cubic B-spline in four bilinear taps, so that a stroke's edge is round and shows no texels.
vec2 cubic(sampler2D t, vec2 uv) {
    vec2 size = vec2(textureSize(t, 0));
    vec2 st = uv * size - 0.5, i = floor(st), f = st - i;
    vec2 w0 = (1.0 - f) * (1.0 - f) * (1.0 - f) / 6.0, w3 = f * f * f / 6.0;
    vec2 w1 = (4.0 - 6.0 * f * f + 3.0 * f * f * f) / 6.0, w2 = 1.0 - w0 - w1 - w3;
    vec2 g0 = w0 + w1, g1 = w2 + w3;
    vec2 h0 = (i - 0.5 + w1 / g0) / size, h1 = (i + 1.5 + w3 / g1) / size;
    return mix(mix(texture(t, vec2(h1.x, h1.y)).rg, texture(t, vec2(h0.x, h1.y)).rg, g0.x),
               mix(texture(t, vec2(h1.x, h0.y)).rg, texture(t, vec2(h0.x, h0.y)).rg, g0.x), g0.y);
}
void main() {
    vec2 uv = panelUV(vUV);
    vec2 s = cubic(uPass_strokes, uv);
    float n = float(uP_tones);
    float x = clamp(s.r - 0.08 * musicRing(length(gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y, 1.0, 0.12, 2.0, uP_react), 0.0, 1.0) * n;
    // Steps with a soft edge, like paint laid beside paint.
    float st = (floor(x) + smoothstep(0.35, 0.65, fract(x))) / n;
    vec3 col = st < 0.5 ? mix(uBg2, uN6, st * 2.0) : mix(uN6, uFg, st * 2.0 - 1.0);
    col = mix(col, cmap(0.12 + 0.88 * st), 0.62);
    // The canvas: a weave at the theme's slant, lit from the upper left. Thick paint hides it.
    vec2 w = slant(gl_FragCoord.xy / (5.0 * uPx));
    float weave = sin(w.x * 3.14159) * sin(w.y * 3.14159);
    float thick = smoothstep(0.0, 0.08, s.g);
    col *= 1.0 + weave * 0.035 * uP_canvas * (1.0 - 0.6 * thick);
    // A ridge of paint where two tones meet.
    float lip = 1.0 - abs(fract(x) - 0.5) * 2.0;
    col *= 1.0 + 0.1 * smoothstep(0.75, 1.0, lip) * uP_canvas;
    outColor = vec4(finish(col), 1.0);
}
