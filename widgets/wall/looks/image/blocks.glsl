//! look blocks
//! name "Blocks"
//! about "A city of blocks seen from above, tallest where the picture is bright."
//! sources feed mesh
//! needs image
//! scale 0.25
//! motion clip
//! cost medium
//! group solid
//! use tone
//! param size   float 8.0 32.0 16.0 "Block size"
//! param height float 0.0 1.0 0.5   "Height"
//! param react  float 0.0 1.0 0.5   "Music"

// A height field in blocks. The first pass has one texel a block: its height, its light, and whether a taller
// block stands between it and the light (ten steps over the grid). In the second a block's roof is
// its footprint moved up the screen by its height, with the front wall below it. So a pixel belongs
// to the lowest of five blocks that reaches it. Music: the spectrum stands along the street, bass
// in the middle, and a kick rolls a crest to the back rows.

const vec2 SUN = vec2(-0.78, -0.62);            // where the light comes from (in block grid units, toward it)
float blockPx() { return max(4.0, floor(uP_size * uPx)); }
float reach() { return 4.0 * blockPx() * (0.25 + 0.75 * uP_height); }     // the tallest block, in px

// How far the music lifts a row (0 the front, 1 the back) at x (0..1): the band there, less towards
// the back, and each kick's crest, which takes 1.2 s to the back.
float musicLift(float x, float row) {
    float swell = musicLevel(abs(x - 0.5) * 2.0, uP_react, 0.0) * (1.0 - 0.6 * row);
    float crest = 0.0;
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        float at = kk.x / 1.2, d = (row - at) / 0.06;
        crest += kk.y * exp(-d * d) * (1.0 - 0.5 * clamp(at, 0.0, 1.0));
    }
    return swell * 0.5 + min(crest, 1.0) * 0.22;
}

//! pass tiles 480x300 float
// A texel a block, from the lower left. The pass holds 8 px blocks on a 3840 px screen.
// x the height, y the picture's own part of it.
vec2 heightAt(vec2 id, vec2 grid) {
    vec2 uv = panelUV((id + 0.5) * blockPx() / uScreen);
    float l = deepen(srcLod(clamp(uv, 0.0, 1.0), srcLodFor(blockPx())).a);
    float m = music(uP_react);
    float lift = m > 0.0 ? musicLift(id.x / max(grid.x, 1.0), id.y / max(grid.y, 1.0)) : 0.0;
    return vec2(clamp(l * (1.0 - 0.35 * m) + lift, 0.0, 1.0), l);
}
void main() {
    vec2 id = floor(gl_FragCoord.xy);
    vec2 grid = ceil(uScreen / blockPx());
    if (id.x > grid.x || id.y > grid.y + 5.0) { outColor = vec4(0.0); return; }
    vec2 h = heightAt(id, grid);
    // The shadow: a taller block towards the sun, by more than the sun's slope allows.
    float lit = 1.0;
    for (int i = 1; i <= 10; i++) {
        float hi = heightAt(id + SUN * float(i), grid).x;
        lit = min(lit, 1.0 - smoothstep(0.0, 0.06, hi - h.x - float(i) * 0.055));
    }
    outColor = vec4(h.x, lit, h.y, 1.0);
}

//! pass show screen
void main() {
    float b = blockPx(), R = reach();
    vec2 frag = gl_FragCoord.xy;
    float i = floor(frag.x / b);
    float j0 = floor(frag.y / b);
    vec3 col = uBg;
    // From the lowest row that could reach this pixel to the row that the pixel stands in.
    for (int k = 4; k >= 0; k--) {
        float j = j0 - float(k);
        vec4 t = texelFetch(uPass_tiles, ivec2(i, max(j, 0.0)), 0);
        float top = j * b + t.x * R;                    // where its roof starts on screen
        if (frag.y >= top + b) continue;                // not tall enough to cover this pixel
        vec2 local = vec2(frag.x - i * b, frag.y - top);
        float edge = step(local.x, 1.0);                // a 1 px street between blocks
        if (frag.y >= top) {                            // the roof
            // The picture gives the colour. What only the music lifts is graphite.
            float up = smoothstep(0.04, 0.3, t.z);
            vec3 roof = mix(slate(0.05 + 0.45 * t.x), tone(0.14 + 0.9 * t.z), up) * mix(0.4, 1.0, t.y);
            // The two edges towards the light catch it; the other two are the street.
            float rim = max(step(local.x, 2.0), step(b - 1.0, local.y));
            roof = mix(roof, mix(uN6, uHead, up), rim * t.y * mix(0.25, 0.5, up));
            col = mix(roof, uBg, max(edge, step(local.y, 1.0)) * 0.8);
        } else {                                        // the front wall
            float below = top - frag.y, down = below / max(R, 1.0);
            vec3 wall = mix(uN3, uBg, clamp(down * 1.6, 0.0, 1.0));
            // Windows, some of them lit: a storey is 4 px high.
            float storey = max(3.0, floor(3.0 * uPx + 0.5)), pane = max(3.0, floor(b / 4.0));
            vec2 w = vec2(local.x - 1.0, below - 1.0) / vec2(pane, storey), at = floor(w);
            vec2 in_ = step(vec2(1.0) / vec2(pane, storey), fract(w));
            float on = step(0.52, h21(at + vec2(i, j) * vec2(7.0, 13.0))) * in_.x * in_.y * step(0.0, w.y);
            wall = mix(wall, tone(0.40 + 0.45 * t.x), on * (0.15 + 0.85 * t.x) * smoothstep(0.02, 0.2, t.x));
            wall = mix(wall, mix(uN7, uAcc, t.x), step(below, 1.0) * 0.9);       // the cornice
            col = mix(wall, uBg, edge * 0.8);
        }
        break;
    }
    outColor = vec4(finish(col), 1.0);
}
