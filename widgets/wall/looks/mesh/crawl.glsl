//! look crawl
//! name "Crawl"
//! about "Code rain running down the model's skin."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion always
//! cost medium
//! group code
//! use stage
//! param rows   float 10.0 48.0 18.0 "Row density"
//! param speed  float 0.2 2.0 1.0    "Speed"
//! param rest   float 0.0 1.0 0.3    "Resting code"
//! param react  float 0.0 1.0 0.6    "Music"
//! param ink    enum  accent,colormap accent "Colour"

// A pixel of the model is put back in the world and laid on a grid of glyph cells by the axis that
// its normal faces most. On the sides the cells are upright, so the streams fall down the model
// whatever way the camera looks. The streams are the code rain's, two layers in a column, and every
// cell keeps a dim glyph at rest. Music: each height's streams run at its band's level, bass at the
// feet. A kick swaps every glyph and sends a bright front up from the floor.
uniform vec3 uEye;

#ifdef FRAGMENT
// A glyph of the atlas at `local` (0..1, y down) with the given slopes (cells per screen pixel).
// With the surface's own slopes it is sharp up close and filtered far away.
float atlasGlyph(float g, vec2 local, vec2 dx, vec2 dy) {
    vec2 a = vec2(mod(g, uAtlasGrid.x), floor(g / uAtlasGrid.x));
    return textureGrad(uAtlas, (a + clamp(local, 0.04, 0.96)) / uAtlasGrid, dx / uAtlasGrid, dy / uAtlasGrid).r;
}
// One stream of a column: how lit the cell `row` cells down is (its tail), and whether it is the
// head.
float stream(float col, float layer, float row, float flow, float rows, out float head) {
    float s = col * 1.7 + layer * 31.7;
    float sp = mix(0.55, 1.35, h11(s));
    float len = mix(8.0, 24.0, h11(s + 3.1));
    float span = rows * 1.1 + 10.0 + rows * 1.2 * h11(s + 7.7);
    float d = mod(flow * sp + h11(s + 5.3) * span - row, span);
    head = 1.0 - smoothstep(0.0, 1.0, d);
    if (d >= len) return 0.0;
    return pow(1.0 - d / len, 1.3);
}
#endif

//! pass show screen
void main() {
    vec2 uv = vUV;
    vec4 g = texture(uGbuf, uv);
    // The cell coordinates first, for every pixel, because the 2 x 2 quad takes their slopes.
    mat3 toWorld = transpose(mat3(uView));
    float z = g.w > 0.0 ? g.w : 1.0;
    vec3 pv = vec3((uv * 2.0 - 1.0) * z / vec2(uProj[0][0], uProj[1][1]), -z);
    vec3 pw = uEye + toWorld * pv, nw = toWorld * g.xyz;
    vec3 an = abs(nw);
    vec2 b;                                     // across, up (world units on the face)
    float plane;
    if (an.y > an.x && an.y > an.z) { b = vec2(pw.x * sign(nw.y), -pw.z); plane = 0.0; }
    else if (an.x > an.z)            { b = vec2(-pw.z * sign(nw.x), pw.y); plane = 1.0 + step(0.0, nw.x); }
    else                             { b = vec2(pw.x * sign(nw.z), pw.y); plane = 3.0 + step(0.0, nw.z); }
    float rows = uP_rows;
    vec2 c = vec2(b.x / 0.62, b.y) * rows;     // in cells
    vec2 dx = dFdx(c), dy = dFdy(c);
    vec3 col;
    if (g.w <= 0.0) {
        outColor = vec4(finish(mix(stage(uv, uP_react), uA7, fringe(uv))), 1.0);
        return;
    }
    vec4 a = texture(uGaux, uv);
    vec2 id = floor(c);
    vec2 local = vec2(fract(c.x), 1.0 - fract(c.y));
    float kk = musicKick(uP_react);
    float h = a.a;                              // height above the floor, 0..1
    // The streams: two layers in a column, falling down the face (rows counted downward).
    float colId = id.x + plane * 101.0;
    // A column's pace is one band's, so that a stream never drifts against itself.
    float flow = uRB_speed[clockBand(h11(colId * 0.37))] * 9.0;
    float hd0, hd1;
    float t0 = stream(colId, 0.0, -id.y, flow, rows, hd0);
    float t1 = stream(colId, 1.0, -id.y, flow * 0.8, rows, hd1) * 0.7;
    float tr = max(t0, t1), head = max(hd0 * step(0.001, t0), hd1 * step(0.001, t1));
    float loud = 0.55 + 1.1 * musicLevel(h, uP_react, 0.68);
    tr *= loud;
    // A kick: a front of fresh glyphs climbing from the floor.
    float front = musicRing(h, 1.6, 0.07, 3.0, uP_react);
    // The glyph, swapped now and then (a head's often), and each for another while a strong kick
    // lasts.
    vec2 cid = id + vec2(plane * 57.0, 0.0);
    float rate = mix(0.12, 0.7, h21(cid * 1.31)) + head * 6.0;
    float swap = floor(uTime * rate + h21(cid) * 7.0) + step(0.6, kk);   // (a strong kick: another glyph while it lasts)
    float gn = floor(h21(cid + swap * 1.618) * uGlyphs);
    float ink = atlasGlyph(gn, local, dx, dy);
    // In a cell under about 5 px a glyph fades to its mean ink, so that nothing sparkles far away
    // or at grazing angles.
    float cellPx = 1.0 / max(max(length(vec2(dx.y, dy.y)), length(vec2(dx.x, dy.x)) * 0.62), 1e-4);
    float sharp = smoothstep(3.0, 6.5, cellPx);
    ink = mix(0.10, ink, sharp);
    // The skin under the code: dark, shaped by the key light and the sky.
    float lit = clamp(0.75 * a.r + 0.25 * (0.5 + 0.5 * nw.y), 0.0, 1.0);
    col = mix(uBg * 0.8, uN4, lit * lit * 0.75);
    float shade = 0.55 + 0.45 * lit;            // (the code gives its own light: the shadow side dims it, never blacks it out)
    // Resting code, a faint glow where a stream runs, its tail, then its head. The accent's steps
    // are a7 (dim), a9 (the accent), a11 (bright text) and a12 (nearly white).
    vec3 tail = uP_ink < 0.5 ? lightInk(0.12 + 0.68 * tr)
                             : cmap(0.45 + 0.55 * tr);
    // The setting first brings the resting code in, then turns it from the skin's grey to the accent.
    float lift = smoothstep(0.35, 1.0, uP_rest);
    vec3 still = uP_ink < 0.5 ? mix(mix(uN7, uA7, 0.45), uAcc, lift * 0.8) : cmap(0.35 + 0.3 * lift);
    col = mix(col, still, ink * min(uP_rest * 2.4, 1.0) * shade);
    // The glow along a stream, soft across the column. Its tail is read at the pixel's own row, not
    // the cell's, so that no boxes show.
    float hg0, hg1;
    float glow = max(stream(colId, 0.0, -c.y + 0.5, flow, rows, hg0), 0.7 * stream(colId, 1.0, -c.y + 0.5, flow * 0.8, rows, hg1)) * loud;
    col += tail * glow * (1.0 - pow(abs(local.x - 0.5) * 2.0, 2.0)) * 0.05 * shade * sharp * uShow;
    col = mix(col, tail, ink * smoothstep(0.0, 0.2, tr) * uShow);
    col = mix(col, uA12, ink * head * (0.7 + 0.3 * shade) * uShow);
    col = mix(col, uHead, ink * clamp(front, 0.0, 1.0) * 0.9);
    vec2 o = outline(uv, g, 0.0);
    col = mix(col, uA7, o.x);
    outColor = vec4(finish(col), 1.0);
}
