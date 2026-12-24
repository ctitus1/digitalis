//! look glyph
//! name "Glyph"
//! about "The model written in characters, densest where the light falls."
//! sources mesh
//! needs gbuffer
//! scale 0.25
//! motion always
//! cost light
//! group code
//! param density float 0.2 1.0 0.6 "Density"
//! param trail   float 0.0 1.0 0.4 "Rain behind"
//! param react   float 0.0 1.0 0.5 "Music"
//! param ink     enum  accent,depth depth "Colour"

// GLYPH for a model (looks/image/glyph.glsl is for a video), from the G-buffer. A glyph cell reads
// the model at its centre: lit parts get dense glyphs, shaded parts sparse ones. The colour follows
// the nearness on the colormap, or stays the accent. Behind the model the code rain falls at a
// fifth of its strength. Music: a column of the rain falls on its band's clock, bass at the left. A
// kick swaps glyphs once, all of them at MUSIC 1.

const float ROWS_PER_S = 9.0;
float stream(float col, float layer, float row, float rows, float flow, out float head) {
    float s = col * 1.7 + layer * 31.7;
    float sp = mix(0.55, 1.35, h11(s));
    float len = mix(7.0, 22.0, h11(s + 3.1));
    float span = rows + 30.0 + 70.0 * h11(s + 7.7);
    float d = mod(flow * sp + h11(s + 5.3) * span, span) - row;
    head = 0.0;
    if (d < 0.0 || d >= len) return 0.0;
    head = d < 1.0 ? 1.0 : 0.0;
    return pow(1.0 - d / len, 2.0);
}

//! pass cells cells
void main() {
    vec2 id = floor(gl_FragCoord.xy);
    vec2 c = cellSize();
    vec2 uv = (id + 0.5) * c / uScreen;
    vec4 g = texture(uGbuf, uv);
    vec4 a = texture(uGaux, uv);
    float rows = uScreen.y / c.y, row = rows - id.y;
    float flow = musicClock((id.x + 0.5) * c.x / uScreen.x, uP_react) * ROWS_PER_S;
    float kicked = step(h21(id * 3.7 + 0.5), music(uP_react)) * floor(musicKickId() * 97.0);
    if (g.w > 0.0) {
        vec3 nw = transpose(mat3(uView)) * g.xyz;
        float lit = clamp(0.8 * a.r + 0.3 * pow(a.g, 2.0) + 0.15 * (0.5 + 0.5 * nw.y), 0.0, 1.0);
        float b = mix(0.15, 1.0, pow(lit, 1.0 / (0.4 + uP_density)));
        float swap = floor(uTime * mix(0.15, 0.9, h21(id * 1.31)) + h21(id) * 7.0) + kicked;
        float gl = rampGlyph(b, h21(id + swap));
        // Nearness on the colormap: the depth range is from the model's near side to its far side.
        float dist = length(uView[3].xyz);
        float near = clamp((dist + 1.0 - g.w) / 2.0, 0.0, 1.0);
        // The silhouette: a cell whose neighbour is off the model or well behind it.
        vec2 o = c / uScreen;
        float edge = 0.0;
        for (int i = 0; i < 4; i++) {
            vec2 d = vec2(i == 0 ? 1.0 : i == 1 ? -1.0 : 0.0, i == 2 ? 1.0 : i == 3 ? -1.0 : 0.0);
            float zn = texture(uGbuf, uv + d * o).w;
            edge = max(edge, zn <= 0.0 ? 1.0 : step(0.06, (zn - g.w) / g.w));
        }
        outColor = vec4(gl, 0.65 + 0.35 * b, edge, near);
    } else {
        // The rain behind the model, faint.
        float hd;
        float tr = stream(id.x, 0.0, row, rows, flow, hd) * uP_trail;
        float rg = floor(h21(id + floor(uTime * mix(0.5, 2.0, h21(id * 0.7)))) * uGlyphs);
        outColor = vec4(rg, tr * 0.3 * uShow, hd * uShow * step(0.01, uP_trail) * 0.4, -1.0);
    }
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
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6);
    if (k.w >= 0.0) {
        vec3 ink = uP_ink < 0.5 ? uAcc : cmap(0.72 + 0.28 * k.w);     // (the colormap's lit end: legible)
        col = mix(col, ink, g * k.y);
        col = mix(col, uHead, g * k.z * 0.85);
    } else {
        col = mix(col, uN9, g * k.y);
        col = mix(col, uHead, g * k.z);
    }
    outColor = vec4(finish(col), 1.0);
}
