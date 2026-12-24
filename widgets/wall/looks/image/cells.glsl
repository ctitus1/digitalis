//! look cells
//! name "Cells"
//! about "A mosaic. Each cell takes the brightness of the picture under it."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion clip
//! cost medium
//! group print
//! use tone
//! param size   float 12.0 80.0 32.0 "Cell size"
//! param jitter float 0.0 1.0 0.8 "Irregularity"
//! param borders bool on "Borders"
//! param react  float 0.0 1.0 0.4 "Music"

// A Voronoi diagram over a jittered grid: each pixel looks at the 3 x 3 seeds around it. A cell
// takes the picture's lightness around its seed, from the mip level of its size. Music: the bass
// opens the seams, with each cell drawing back towards its own seed. Don't scale the cells with the
// music instead: the whole grid would slide from the screen's corner in every frame. A kick's ring
// shakes the seeds that it crosses.

float cellPx() { return uP_size * uPx; }
// How hard a kick's ring shakes the seed of cell c; s is the cell's size in px.
float shake(vec2 c, float s) { return musicRing(length((c + 0.5) * s - 0.5 * uScreen) / uScreen.y, 1.0, 0.12, 2.0, uP_react); }
vec2 seedAt(vec2 c, float k) {          // the seed's place in cell c (0..1 across it)
    return 0.5 + (h22(c) - 0.5) * uP_jitter + (h22(c + 17.0) - 0.5) * 0.25 * k;
}
float cellLight(vec2 seed, float s) {   // the picture's lightness around a seed (s: the cell's px)
    vec2 uv = panelUV(seed * s / uScreen);
    return srcLod(clamp(uv, 0.0, 1.0), srcLodFor(s * 0.7)).a;
}

//! pass seeds 400x256 float
// Each cell's seed and lightness once a frame: the screen pass reads nine of them for each pixel.
void main() {
    vec2 c = floor(gl_FragCoord.xy) - 1.0;              // texel (0, 0) is cell (-1, -1)
    vec2 o = seedAt(c, shake(c, cellPx()));
    outColor = vec4(o, cellLight(c + o, cellPx()), 1.0);
}

//! pass show screen
void main() {
    float s = cellPx();
    vec2 p = gl_FragCoord.xy / s;
    vec2 g = floor(p);
    // A cell past the table, on a very large screen, is worked out here.
    bool table = all(greaterThanEqual(g, vec2(0.0))) && all(lessThan(g + 2.0, vec2(400.0, 256.0)));
    float d1 = 1e9, d2 = 1e9, lb = -1.0;
    vec2 best = vec2(0.0);
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 c = g + vec2(float(i), float(j));
            vec3 t = table ? texelFetch(uPass_seeds, ivec2(c) + 1, 0).xyz : vec3(seedAt(c, shake(c, s)), -1.0);
            float d = length(p - (c + t.xy));
            if (d < d1) { d2 = d1; d1 = d; best = c + t.xy; lb = t.z; }
            else if (d < d2) { d2 = d; }
        }
    }
    float l = lb >= 0.0 ? lb : cellLight(best, s);
    // Each cell is a tile of its own, tilted a little and lit from the upper left.
    float x = deepen(clamp(l + 0.12 * shake(floor(best), s), 0.0, 1.0));
    vec2 off = (p - best), tilt = h22(floor(best) + 5.0) - 0.5;
    float lit = dot(off, vec2(-0.7, 0.7)) * 0.55 + dot(tilt, vec2(-0.7, 0.7)) * 0.35;
    float glow = smoothstep(0.06, 0.4, x);
    x = clamp(x * (1.0 + lit) + 0.03 * (1.0 + 2.0 * lit), 0.0, 1.0);
    vec3 col = mix(slate(x), tone(0.1 + 0.95 * x), glow);
    float edge = (d2 - d1) * s;                         // px to the nearest other cell
    // The seam is up to a fifth of a cell wide. A band's level is over 0.6 or so whenever anything
    // plays, because it is measured against its own recent loudest. So the seam opens by the part
    // above a third, and moves with the beat.
    float m = music(uP_react);
    float seam = m > 0.0 ? 0.2 * s * smoothstep(0.33, 1.0, musicLevel(0.0, uP_react, 0.0) / m) * m : 0.0;
    col = mix(col, mix(uBg, uBg2, 0.5), 1.0 - smoothstep(seam - 1.0, seam, edge));
    // The border is a bevel: bright on the side of the light, as bright as its tile.
    float rim = 1.0 - smoothstep(seam + 0.8 * uPx, seam + 2.0 * uPx, edge);
    float side = smoothstep(-0.1, 0.5, dot(normalize(off + 1e-5), vec2(-0.7, 0.7)));
    col = mix(col, mix(uBg, mix(uN7, uHead, glow), side * (0.35 + 0.65 * glow)), rim * uP_borders * 0.85);
    col = mix(col, uBg, (1.0 - smoothstep(seam, seam + 1.0, edge)) * uP_borders);
    outColor = vec4(finish(col), 1.0);
}
