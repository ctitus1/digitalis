// The code rain's letters and streams, shared by the rains (shaders.py reads this file) and by every
// effect that writes in code: `//! use rain`. It needs h11() and h21(), uPx, uGlyphs, uAtlas and
// uAtlasGrid.

// A letter's cell, `tall` logical px high and 0.62 of that wide. A whole number of screen pixels, so
// that all letters are equally sharp. The near rain's is 22, the far rain's 14 (scenes.GlyphGrid).
vec2 letterCell(float tall) {
    return vec2(max(3.0, floor(tall * uPx * 0.62 + 0.5)), max(5.0, floor(tall * uPx + 0.5)));
}
// which glyph a cell shows; it changes now and then (at most about once a second), never every frame
float glyphIndex(vec2 id, float t) {
    float rate = mix(0.08, 1.1, h21(id * 1.71));
    return floor(h21(id + floor(t * rate + h21(id) * 10.0)) * uGlyphs);
}
// A glyph at `local` (0..1, y down) of a cell of `cell` px. `soft` is 1 for a sharp one, more for a
// blurred one.
// The slope is given by hand. Left to the GPU it is the difference to the next pixel, which across a
// cell's edge lies in another glyph: a thin box round every lit cell.
// A cell is narrower than the atlas's square, so one sample would have to blur the height as much as
// the width. Two samples side by side keep both sharp.
float glyphAt(float g, vec2 local, vec2 cell, float soft) {
    vec2 a = vec2(mod(g, uAtlasGrid.x), floor(g / uAtlasGrid.x));
    vec2 d = soft / (cell * uAtlasGrid), at = (a + clamp(local, 0.04, 0.96)) / uAtlasGrid;
    vec2 dx = vec2(d.x * 0.5, 0.0), dy = vec2(0.0, d.y * 0.8);
    return 0.5 * (textureGrad(uAtlas, at - dx * 0.5, dx, dy).r + textureGrad(uAtlas, at + dx * 0.5, dx, dy).r);
}
// A letter as a building block. In the atlas a letter fills less than half of its cell; here it fills
// most of it, and is a little bolder.
float block(float g, vec2 local, vec2 cell, float soft) {
    const vec2 FILL = vec2(0.62, 0.8);
    vec2 at = (local - 0.5) * FILL;
    return smoothstep(0.10, 0.60, glyphAt(g, 0.5 + at, cell / FILL, soft));
}
// One stream in a column: its trail at this row (0..1, brightest at the head) and whether this is the
// head. `flow` is how far the rain has fallen (rows), `longer` stretches the trail.
float stream(float col, float layer, float row, float rows, float flow, float longer, out float head) {
    float s = col * 1.7 + layer * 31.7;
    float sp = mix(0.55, 1.35, h11(s));
    float len = mix(7.0, 22.0, h11(s + 3.1)) * longer;
    float span = rows + 30.0 + 70.0 * h11(s + 7.7);
    float d = mod(flow * sp + h11(s + 5.3) * span, span) - row;
    head = 0.0;
    if (d < 0.0 || d >= len) return 0.0;
    float lit = smoothstep(0.0, 0.3, d);                                // a new letter comes up, quickly
    head = lit * (1.0 - smoothstep(0.92, 1.2, d));
    return lit * pow(1.0 - d / len, 2.0);
}
// The near rain at a cell: its trail and its head. Every column has a stream; two more fade in as its
// band gets loud (never popping in), and loud bands trail longer.
vec2 nearAt(float col, float row, float rows, float flow, float lv, float longer) {
    longer *= mix(0.85, 1.7, lv);
    float hd = 0.0;
    float inten = stream(col, 0.0, row, rows, flow, longer, hd) * (0.7 + 0.3 * lv);
    float head = hd;
    for (int L = 1; L < 3; L++) {
        float th = mix(0.12, 0.5, h11(col * 2.3 + float(L) * 9.1)) + 0.22 * float(L - 1);
        float on = smoothstep(th - 0.12, th + 0.08, lv);
        if (on > 0.001) {
            inten = max(inten, stream(col, float(L), row, rows, flow, longer, hd) * on);
            head = max(head, hd * on);
        }
    }
    return vec2(inten, head);
}
