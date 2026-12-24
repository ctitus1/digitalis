// A picture or a model written in code, for the effects: `//! use rain letters`. Two grids, as in the
// Rain scene: the picture is in the far rain's small letters, and the near rain falls in the dark
// round it. Both are worked out in one pass of a texel a letter (LETTERS), the picture's from row 0
// and the near rain's from nearRow(). drawLetter() then shows a cell of either.
//
// A cell is x: its glyph; y: how bright; z: a stream's head; w: how far its ink leans to the head's
// colour, or -1 less that for a letter of the rain.

const float ROWS_PER_S = 9.0;
vec2 smallCell() { return letterCell(14.0); }
vec2 nearCell() { return letterCell(22.0); }
float nearRow() { return ceil(uScreen.y / smallCell().y) + 1.0; }
// Whether a texel is one of the near rain's; id is then its cell there.
bool nearLetter(inout vec2 id) {
    if (id.y < nearRow()) return false;
    id.y -= nearRow();
    return true;
}
// How far the rain has fallen in the column at x (0..1), in rows. Bass at the left.
float fallen(float x, float react) { return musicClock(x, react) * ROWS_PER_S; }
// A kick's light on a cell, in soft patches that drift down with the rain where the band is loud.
float patches(vec2 id, float row, float x, float react) {
    float m = music(react);
    if (m <= 0.0) return 0.0;
    float n = 0.6 * vnoise(vec2(id.x * 0.14, (row - uTime * ROWS_PER_S * 0.6) * 0.06) + musicKickId() * vec2(7.3, 13.1))
            + 0.4 * vnoise(vec2(id.x * 0.32, row * 0.14) - musicKickId() * vec2(11.0, 4.0));
    return musicKick(react) * (musicLevel(x, react, 0.0) / m) * smoothstep(0.38, 0.72, n);
}
// A letter of the picture. pic: how much of it stands here; tone: how bright it is, which chooses the
// glyph and the ink. The streams that run down through it write it: a letter is brightest as one
// passes and dims after it, but never goes out.
vec4 writtenLetter(vec2 id, float pic, float tone, float longer, float react) {
    vec2 c = smallCell();
    float rows = uScreen.y / c.y, row = rows - id.y, x = clamp((id.x + 0.5) * c.x / uScreen.x, 0.0, 1.0);
    float lv = musicLevel(x, react, 0.0), on = step(0.01, longer);
    vec2 rain = nearAt(id.x + 0.37, row, rows, fallen(x, react), max(lv, 0.35), longer * 1.6) * on * uShow;
    float glow = patches(id, row, x, react);
    // It changes now and then, and on a kick for a share of the cells as large as MUSIC.
    float kid = musicKickId();
    float turn = floor(uTime * mix(0.15, 0.9, h21(id * 1.31)) + h21(id) * 7.0)
               + step(h21(id * 2.3 + kid * 17.0), 0.6 * music(react)) * kid * 91.0;
    float lit = pic * mix(0.18 + 0.44 * tone, 1.0, max(rain.x, 0.75 * glow));
    return vec4(rampGlyph(0.25 + 0.75 * tone, h21(id + turn)), lit, rain.y * pic,
                clamp(0.75 * tone * tone * tone + 0.35 * rain.x + 0.45 * glow, 0.0, 1.0));
}
// A letter of the rain where there is no picture. free: how much of the cell the picture leaves. The
// small rain leaves out what a near stream covers, since two letters on top of each other are a smudge.
vec4 rainLetter(vec2 id, bool near, float free, float longer, float react) {
    vec2 c = near ? nearCell() : smallCell();
    float rows = uScreen.y / c.y, row = rows - id.y, x = clamp((id.x + 0.5) * c.x / uScreen.x, 0.0, 1.0);
    float lv = musicLevel(x, react, 0.0), flow = fallen(x, react);
    free *= step(0.01, longer) * uShow;
    if (free <= 0.004) return vec4(0.0, 0.0, 0.0, -1.0);
    if (near) {
        vec2 r = nearAt(id.x, row, rows, flow, lv, longer);
        float glow = patches(id, row, x, react);
        return vec4(glyphIndex(id, uTime), min(1.0, r.x * (0.62 + 0.55 * lv) * (1.0 + 0.9 * glow)) * free,
                    r.y * (0.85 + 0.15 * glow) * free, -1.22 - 0.25 * lv - 0.3 * glow);
    }
    if (h11(id.x * 3.7 + 0.9) > 0.66) return vec4(0.0, 0.0, 0.0, -1.0);
    float hd, tr = stream(id.x + 0.37, 5.0, row, rows, flow * 0.85, longer * mix(0.85, 1.7, lv), hd);
    vec2 over = floor((id + 0.5) * c / nearCell());
    float r = uScreen.y / nearCell().y;
    free *= 1.0 - smoothstep(0.01, 0.12, nearAt(over.x, r - over.y, r, flow, lv, longer).x);
    return vec4(glyphIndex(id + 503.0, uTime), tr * (0.24 + 0.3 * lv) * free, hd * (0.3 + 0.25 * lv) * free, -1.1 - 0.2 * lv);
}
// Cell k at the pixel frag, in cells of c px, over col. The picture's letters fill their cells the more
// the brighter they are; `light` is the picture's own light at this pixel, about 1.
vec3 drawLetter(vec3 col, vec4 k, vec2 frag, vec2 c, vec3 ink, vec3 hot, float light) {
    if (k.y + k.z < 0.004) return col;
    vec2 local = fract(frag / c);
    local.y = 1.0 - local.y;
    if (k.w < 0.0) {
        float g = glyphAt(k.x, local, c, 1.0);
        col = mix(col, mix(ink, hot, -1.0 - k.w), g * k.y);
        return mix(col, hot, g * k.z);
    }
    float g = mix(glyphAt(k.x, local, c, 1.0), block(k.x, local, c, 1.0), smoothstep(0.15, 0.6, k.y));
    col = mix(col, mix(ink, hot, k.w), min(g * k.y * light, 1.0));
    return mix(col, mix(hot, uFg, 0.5), g * k.z * 0.9);
}
