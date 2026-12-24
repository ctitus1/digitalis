//! look glyph
//! name "Glyph"
//! about "The picture written in falling code, with the densest characters where it's bright."
//! sources feed mesh
//! needs image
//! scale 0.25
//! motion always
//! cost light
//! group code
//! param density float 0.2 1.0 0.6 "Density"
//! param trail   float 0.0 1.0 0.5 "Trail length"
//! param react   float 0.0 1.0 0.5 "Music"
//! param ink     enum  accent,fg accent "Ink"
//! param invert  bool  off "Invert"

// Two passes, as in the code rain. The first has a texel a cell: its glyph, brightness and whether
// it is a head. The screen pass looks that up and samples the atlas. The glyph comes from the ramp,
// which sorts glyphs by their ink, so bright parts get dense ones. A stream of rain lights a cell
// and swaps its glyph; `trail` is its length. Music: a column falls faster with its band
// (musicClock), and a kick flashes patches and swaps glyphs.

const float ROWS_PER_S = 9.0;
float stream(float col, float layer, float row, float rows, float flow, out float head) {
    float s = col * 1.7 + layer * 31.7;
    float sp = mix(0.55, 1.35, h11(s));
    float len = mix(7.0, 22.0, h11(s + 3.1)) * mix(0.3, 1.6, uP_trail);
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
    vec2 uv = panelUV((id + 0.5) * c / uScreen);
    float b = srcLod(clamp(uv, 0.0, 1.0), srcLodFor(c.x)).a;
    if (uP_invert > 0.5) b = 1.0 - b;
    float lo = 0.55 - 0.45 * uP_density;
    float pic = smoothstep(lo, 0.95, b);                    // how much of the picture this cell holds
    float rows = uScreen.y / c.y, row = rows - id.y;
    float x = clamp((id.x + 0.5) / uCellGrid.x, 0.0, 1.0);
    float lv = musicLevel(x, uP_react, 0.0);
    float flow = musicClock(x, uP_react) * ROWS_PER_S;      // (one band a column: its streams keep together)
    float hd;
    float tr = stream(id.x, 0.0, row, rows, flow, hd) * step(0.01, uP_trail);
    float head = hd * step(0.01, uP_trail);
    // The picture's glyph, from the ramp by its brightness. It changes now and then, and on a kick
    // for a share of the cells as large as Music. The share is another one for each kick.
    float kid = musicKickId();
    float swap = floor(uTime * mix(0.15, 0.9, h21(id * 1.31)) + h21(id) * 7.0);
    swap += step(h21(id * 2.3 + kid * 17.0), 0.6 * music(uP_react)) * kid * 91.0;
    float g = rampGlyph(max(b, 0.15), h21(id + swap));
    // A stream has a glyph of its own where it passes a dark part.
    float rg = floor(h21(id + floor(uTime * mix(0.5, 2.0, h21(id * 0.7)))) * uGlyphs);
    // A kick's flash, in patches that drift down where this column's band is loud. Its level is
    // taken relative to what Music allows, so that the kick alone has Music's share.
    float loud = lv / max(music(uP_react), 1e-3);
    float onset = musicKick(uP_react) * loud * smoothstep(0.35, 0.8, vnoise(vec2(id.x * 0.22, (row - uTime * ROWS_PER_S * 0.6) * 0.09)));
    // Most of a stream is bright and in the ink, as in the rains, and not a grey trace.
    float lit = step(0.01, tr) * min((0.35 + 0.65 * tr) * (1.0 + 0.3 * lv), 1.0);
    float bright = max(pic * (0.55 + 0.45 * b + 0.5 * onset), lit * uShow);
    bright = min(1.0, bright + tr * pic * 0.35 * uShow);
    outColor = vec4(pic > 0.08 ? g : rg, bright, head * uShow, clamp(pic * 0.85 + (0.4 + 0.5 * tr) * step(0.01, tr) + onset * 0.5, 0.0, 1.0));
}

//! pass show screen
void main() {
    vec2 frag = gl_FragCoord.xy;
    vec2 c = cellSize();
    vec2 id = floor(frag / c);
    vec2 local = fract(frag / c);
    local.y = 1.0 - local.y;
    vec4 k = texelFetch(uPass_cells, ivec2(id), 0);
    float g = glyphAt(k.x, local, 22.0 * uPx);
    vec3 ink = uP_ink < 0.5 ? uAcc : uFg;
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6);
    col = mix(col, mix(uN9, ink, k.w), g * k.y);
    col = mix(col, uHead, g * k.z * 0.9);
    outColor = vec4(finish(col), 1.0);
}
