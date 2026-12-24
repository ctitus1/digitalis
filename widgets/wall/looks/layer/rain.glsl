//! look rain
//! name "Code rain"
//! about "Code falls in some of the columns, so the picture still shows between them."
//! role layer
//! sources feed mesh scene
//! slot 40
//! over any
//! except glyph rain soundbar
//! motion always
//! cost light
//! param amount float 0.1 1.0 0.5  "Streams"
//! param trail  float 0.2 1.0 0.6  "Trail length"
//! param ink    enum  accent,fg accent "Ink"
//! param backing float 0.0 1.0 0.0 "Dimming"
//! param react  float 0.0 1.0 0.5  "Music"

// Two steps, as in the code rain: a texel for each glyph cell (its stream, glyph and head), then
// each screen pixel looks its cell up and samples the atlas. Only some columns have a stream
// (`amount`), so the picture stays readable. Music: a column falls faster with its band
// (musicClock), bass at the left. A band's level brings in more of its columns, and a kick flashes
// the loud ones.

const float ROWS_PER_S = 9.0;
float stream(float col, float row, float rows, float flow, out float head) {
    float s = col * 1.7 + 11.3;
    float sp = mix(0.55, 1.35, h11(s));
    float len = mix(6.0, 20.0, h11(s + 3.1)) * uP_trail;
    float span = rows + 30.0 + 70.0 * h11(s + 7.7);
    float d = mod(flow * sp + h11(s + 5.3) * span, span) - row;
    head = 0.0;
    if (d < 0.0 || d >= len) return 0.0;
    head = d < 1.0 ? 1.0 : 0.0;
    return pow(1.0 - d / len, 1.3);
}

//! pass cells cells
void main() {
    vec2 id = floor(gl_FragCoord.xy);
    vec2 c = cellSize();
    float rows = uScreen.y / c.y, row = rows - id.y;
    float x = clamp((id.x + 0.5) / uCellGrid.x, 0.0, 1.0);
    float lv = musicLevel(x, uP_react, 0.0);
    float on = musicKick(uP_react) * lv / max(music(uP_react), 1e-3);   // (the kick carries Music's share)
    float flow = musicClock(x, uP_react) * ROWS_PER_S;      // (one band a column: its streams keep together)
    float has = step(h11(id.x * 0.371 + 2.9), uP_amount * (0.75 + 0.5 * lv));
    float hd;
    float tr = stream(id.x, row, rows, flow, hd) * has;
    float g = floor(h21(id + floor(uTime * mix(0.5, 2.0, h21(id * 0.7)))) * uGlyphs);
    outColor = vec4(g, tr * (0.8 + 0.3 * lv + 0.6 * on) * uShow, hd * has * uShow, 1.0);
}

//! layer
vec4 layer(vec2 frag) {
    vec2 c = cellSize();
    vec2 id = floor(frag / c);
    vec2 local = fract(frag / c);
    local.y = 1.0 - local.y;
    vec4 k = texelFetch(uPass_cells, ivec2(id), 0);
    if (k.y <= 0.003) return vec4(0.0, 0.0, 0.0, 1.0);
    float g = glyphAt(k.x, local, 22.0 * uPx);
    vec3 ink = uP_ink < 0.5 ? uAcc : uFg;
    // A glyph has its full weight down most of a stream, and the head is nearly white. There is
    // nothing behind it, so only its brightness makes it readable.
    float lit = min(k.y * 1.7, 1.0);
    float a = min(g * 1.25, 1.0) * lit;
    vec3 col = mix(mix(ink, uHead, smoothstep(0.15, 0.75, lit)), uFg, max(k.z, 0.25 * lit));
    // Only the glyphs are drawn: the picture between and behind them stays, so a cell never shows
    // as a rectangle. `backing` is a soft shade behind a stream for a bright clip, deepest down the
    // column's middle.
    float side = local.x * 2.0 - 1.0;
    float shade = uP_backing * 0.55 * min(k.y, 1.0) * (1.0 - side * side) * (1.0 - side * side);
    return vec4(col * a, (1.0 - a) * (1.0 - shade));
}
