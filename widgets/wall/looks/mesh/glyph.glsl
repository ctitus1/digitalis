//! look glyph
//! name "Glyph"
//! about "The model written in characters, densest where the light falls."
//! sources mesh
//! needs gbuffer
//! scale 0.25
//! motion always
//! cost light
//! group code
//! use rain letters
//! param density float 0.2 1.0 0.6 "Density"
//! param trail   float 0.0 1.0 0.4 "Rain behind"
//! param react   float 0.0 1.0 0.5 "Music"
//! param ink     enum  accent,depth depth "Colour"

// GLYPH for a model (looks/image/glyph.glsl is for a video), from the G-buffer, in the same letters and
// the same rain (lib/letters.glsl). A letter reads the model at its centre: lit parts get dense
// glyphs, shaded parts sparse ones, and an outline is bright. The colour follows the nearness on the
// colormap, or stays the accent. Music: a column falls faster with its band and gets more streams, and
// a kick lights patches and changes letters.

float longer() { return uP_trail * 2.5; }
// How lit the model is at uv (x), and how near an outline is there (y): the pixels o away are off the
// model or well behind it.
vec2 modelAt(vec2 uv, vec2 o, vec4 g) {
    vec4 a = texture(uGaux, uv);
    vec3 nw = transpose(mat3(uView)) * g.xyz;
    float lit = clamp(0.85 * a.r + 0.35 * a.g * a.g + 0.12 * (0.5 + 0.5 * nw.y), 0.0, 1.0);
    float edge = 0.0;
    for (int i = 0; i < 4; i++) {
        vec2 d = vec2(i == 0 ? 1.0 : i == 1 ? -1.0 : 0.0, i == 2 ? 1.0 : i == 3 ? -1.0 : 0.0);
        float zn = texture(uGbuf, uv + d * o).w;
        edge = max(edge, zn <= 0.0 ? 1.0 : smoothstep(0.03, 0.08, (zn - g.w) / g.w));
    }
    return vec2(pow(lit, 1.0 / (0.4 + uP_density)), edge);
}

//! pass letters 640x288 float
void main() {
    vec2 id = floor(gl_FragCoord.xy);
    bool near = nearLetter(id);
    vec2 c = near ? nearCell() : smallCell();
    if (any(greaterThan(id * c, uScreen))) { outColor = vec4(0.0); return; }
    vec2 uv = (id + 0.5) * c / uScreen, o = c / uScreen;
    vec4 g = texture(uGbuf, uv);
    if (!near && g.w > 0.0) {
        vec2 m = modelAt(uv, o, g);
        outColor = writtenLetter(id, 0.35 + 0.65 * max(m.x, m.y), max(m.x, 0.8 * m.y), longer(), uP_react);
        return;
    }
    float free = g.w > 0.0 ? 0.0 : 1.0;
    for (int i = 0; i < 4; i++)                                     // no letter half behind the model
        if (texture(uGbuf, uv + (vec2(float(i & 1), float(i >> 1)) - 0.5) * o).w > 0.0) free = 0.0;
    outColor = rainLetter(id, near, free, longer(), uP_react);
}

//! pass show screen
void main() {
    vec2 frag = gl_FragCoord.xy, small = smallCell(), big = nearCell();
    vec4 k = texelFetch(uPass_letters, ivec2(frag / small), 0), g = texture(uGbuf, vUV);
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6), ink = uAcc;
    if (k.w >= 0.0) {
        // Nearness on the colormap's lit end. The depth goes from the model's near side to its far one.
        if (uP_ink > 0.5 && g.w > 0.0) ink = cmap(0.66 + 0.34 * clamp((length(uView[3].xyz) + 1.0 - g.w) * 0.5, 0.0, 1.0));
        if (g.w > 0.0) col = mix(col, ink, 0.12 * k.y);
    }
    // A letter across the outline is cut there.
    col = drawLetter(col, k, frag, small, ink, uHead, k.w < 0.0 ? 1.0 : g.w > 0.0 ? 1.05 : 0.12);
    col = drawLetter(col, texelFetch(uPass_letters, ivec2(frag / big) + ivec2(0, int(nearRow())), 0), frag, big, uAcc, uHead, 1.0);
    outColor = vec4(finish(col), 1.0);
}
