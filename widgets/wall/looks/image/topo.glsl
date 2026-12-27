//! look topo
//! name "Topo"
//! about "The picture as a contour map: the brighter the spot, the higher the ground."
//! sources feed mesh
//! needs image
//! scale 0.25
//! motion clip
//! cost medium
//! group lines
//! use tone
//! param levels float 6.0 40.0 18.0 "Contours"
//! param tint   float 0.0 1.0 0.5   "Tint"
//! param ink    enum  accent,fg accent "Bold lines"
//! param react  float 0.0 1.0 0.5   "Music"

// Lightness as height. The working image is a quarter of the screen and is smoothed in a pass of
// its own, so that contours are clean curves. The screen pass reads it with a cubic filter
// (bilinear would make them polygons) and draws a line, 1 px wide at any slope, at each level.
// Every fifth, or with few levels every third or second, is heavier and in the accent, and steep
// ground is hatched. Music: the bass lifts the terrain, and a kick is a ring of lift.

//! pass soft work float swap new
void main() {
    vec2 px = 1.0 / uRes, uv = gl_FragCoord.xy * px;
    // A 3 x 3 tent over the working image's first mip, about nine texels wide.
    float s = 0.0;
    for (int j = -1; j <= 1; j++)
        for (int i = -1; i <= 1; i++)
            s += srcLod(uv + vec2(float(i), float(j)) * px * 2.0, 1.0).a * (i == 0 ? 2.0 : 1.0) * (j == 0 ? 2.0 : 1.0);
    s /= 16.0;
    // A change as small as the clip's noise comes in over a few frames, or the contours of gentle
    // ground tremble with it. A larger one is there at once. (.g marks a texture drawn before.)
    // A model has no noise, and one that stands still may get no second frame. Only it has a uProj.
    vec2 was = texture(uPrev, uv).rg;
    if (was.g > 0.5 && uProj[1][1] == 0.0) s = mix(was.r, s, clamp(abs(s - was.r) / 0.015, 0.2, 1.0));
    outColor = vec4(s, 1.0, 0.0, 1.0);
}

//! pass show screen
// A cubic B-spline in four bilinear taps.
float cubic(sampler2D t, vec2 uv) {
    vec2 size = vec2(textureSize(t, 0));
    vec2 st = uv * size - 0.5, i = floor(st), f = st - i;
    vec2 w0 = (1.0 - f) * (1.0 - f) * (1.0 - f) / 6.0, w3 = f * f * f / 6.0;
    vec2 w1 = (4.0 - 6.0 * f * f + 3.0 * f * f * f) / 6.0, w2 = 1.0 - w0 - w1 - w3;
    vec2 g0 = w0 + w1, g1 = w2 + w3;
    vec2 h0 = (i - 0.5 + w1 / g0) / size, h1 = (i + 1.5 + w3 / g1) / size;
    return mix(mix(texture(t, vec2(h1.x, h1.y)).r, texture(t, vec2(h0.x, h1.y)).r, g0.x),
               mix(texture(t, vec2(h1.x, h0.y)).r, texture(t, vec2(h0.x, h0.y)).r, g0.x), g0.y);
}
void main() {
    vec2 uv = panelUV(vUV);
    float h = cubic(uPass_soft, uv);
    vec2 c = (vUV - 0.5) * vec2(uScreen.x / uScreen.y, 1.0);
    float lifted = h + 0.07 * musicLevel(0.0, uP_react, 0.0) + 0.05 * musicRing(length(c), 0.9, 0.09, 2.0, uP_react);
    // The levels are at half steps, so that black and white are never on one: a clip of flat black
    // and white would be filled with a line.
    float f = lifted * floor(uP_levels) + 0.5;
    float w = max(fwidth(f), 1e-5);
    // Px from the nearest contour. The slope has a floor, or single pixels light up along a crest.
    float d = abs(fract(f - 0.5) - 0.5) / max(w, 4e-3);
    float every = clamp(floor(uP_levels / 3.6), 2.0, 5.0);
    float idx = 1.0 - step(0.5, abs(mod(floor(f + 0.5), every)));   // is that one an index contour
    // Lines closer than 2 px merge, so they fade. A plateau that lies on a level isn't a line
    // either.
    float fade = (1.0 - smoothstep(0.3, 0.6, w)) * smoothstep(6e-4, 4e-3, w);
    float line = (1.0 - clamp(d - 0.5, 0.0, 1.0)) * fade;
    float heavy = (1.0 - clamp(d - 1.1, 0.0, 1.0)) * fade * idx;
    vec3 ground = mix(mix(uBg, uBg2, 0.5), tone(0.04 + (0.24 + 0.36 * uP_tint) * h * h), smoothstep(0.0, 0.5, uP_tint));
    ground *= 1.0 - 0.5 * smoothstep(0.08, 0.5, w) * uP_tint;        // steep ground, shaded
    vec3 col = mix(ground, mix(uN6, uN9, h), line * 0.85);
    col = mix(col, uP_ink < 0.5 ? mix(uAcc, uHead, h) : uFg, heavy);
    outColor = vec4(finish(col), 1.0);
}
