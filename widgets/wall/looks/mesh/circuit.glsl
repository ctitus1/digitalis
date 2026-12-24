//! look circuit
//! name "Circuit"
//! about "A circuit board wrapped round the model, with current running along the tracks."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion always
//! cost medium
//! group lines
//! param pitch  float 8.0 40.0 18.0 "Trace density"
//! param chips  float 0.0 1.0 0.5   "Chips"
//! param flow   float 0.0 2.0 1.0   "Speed"
//! param react  float 0.0 1.0 0.6   "Music"

// A pixel of the model is put back in the world and mapped onto the board by the axis that its
// normal faces most. Every edge of a grid has a trace or not, by a hash of the edge, so that both
// cells agree. A cell joins its live edges at its centre. Chips are blocks on a coarser grid, read
// further along the eye's ray, so they stand off the board. `pitch` is traces per R. Music: the
// current runs on the clock of the band at its height (musicClock), and a kick flashes every via.
uniform float uFloor, uTop, uFloorOn;
uniform vec3 uFH0, uFH1, uFH2, uEye;
uniform vec2 uFoot;

#ifdef FRAGMENT
bool floorAt(vec2 uv, out vec2 xz) {
    vec3 q = vec3(uv * 2.0 - 1.0, 1.0);
    float w = dot(uFH2, q);
    xz = vec2(dot(uFH0, q), dot(uFH1, q)) / w;
    return uFloorOn > 0.5 && w > 0.0;
}
float gridLine(vec2 g, float spacing) {
    vec2 c = g / spacing;
    vec2 w = max(fwidth(c), vec2(1e-4));
    vec2 a = abs(fract(c - 0.5) - 0.5) / w;
    return (1.0 - clamp(min(a.x, a.y), 0.0, 1.0)) * (1.0 - smoothstep(0.12, 0.45, max(w.x, w.y)));
}
float segd(vec2 p, vec2 b) {                    // distance from p to the segment 0-b
    return length(p - b * clamp(dot(p, b) / dot(b, b), 0.0, 1.0));
}
// Whether the edge between cell `id` and its neighbour towards `d` has a trace.
float live(vec2 id, vec2 d) { return step(0.42, h21(id * 2.0 + d + 17.0)); }
// The routing at board coordinates g (cells): x is the distance to the nearest trace (cells), y the
// via here (0..1 by the distance to its centre), z how far along its trace, for the current.
vec3 route(vec2 g) {
    vec2 id = floor(g), f = fract(g) - 0.5;
    float e = live(id, vec2(1.0, 0.0)), w = live(id - vec2(1.0, 0.0), vec2(1.0, 0.0));
    float n = live(id, vec2(0.0, 1.0)), s = live(id - vec2(0.0, 1.0), vec2(0.0, 1.0));
    float d = 9.0;
    if (e > 0.5) d = min(d, segd(f, vec2(0.5, 0.0)));
    if (w > 0.5) d = min(d, segd(f, vec2(-0.5, 0.0)));
    if (n > 0.5) d = min(d, segd(f, vec2(0.0, 0.5)));
    if (s > 0.5) d = min(d, segd(f, vec2(0.0, -0.5)));
    float ends = e + w + n + s;
    float via = (ends == 1.0 || ends >= 3.0) ? length(f) : 9.0;
    return vec3(d, via, g.x + g.y);
}
// A chip at board coordinates g: 1 inside its body, a block of 3 x 2 cells in some cells of a 4 x 4
// grid.
float chip(vec2 g, out vec2 local, out vec2 half_) {
    vec2 c = floor(g / 4.0);
    local = g - c * 4.0 - vec2(2.0, 2.0);
    vec2 h = h22(c + 5.5);
    half_ = h.y > 0.5 ? vec2(1.45, 0.95) : vec2(0.95, 1.45);
    if (h.x > uP_chips * 0.6) return 0.0;
    vec2 q = abs(local) - half_;
    return step(max(q.x, q.y), 0.0);
}
#endif

//! pass show screen
void main() {
    vec2 uv = vUV;
    vec4 g = texture(uGbuf, uv);
    vec3 col;
    if (g.w <= 0.0) {
        col = mix(uBg, uBg2, uv.y * 0.55);
        vec2 p;
        if (floorAt(uv, p)) {
            float fade = exp(-length(p) * 0.25);
            col = mix(col, uN3, gridLine(p, 0.25) * 0.6 * fade);
            col = mix(col, uN5, gridLine(p, 1.0) * 0.5 * fade);
            vec2 q = p / max(uFoot * 1.15, vec2(0.05));
            col *= 1.0 - 0.45 * exp(-dot(q, q) * 1.5);
        }
        outColor = vec4(finish(col), 1.0);
        return;
    }
    vec4 a = texture(uGaux, uv);
    mat3 toWorld = transpose(mat3(uView));
    vec3 pv = vec3((uv * 2.0 - 1.0) * g.w / vec2(uProj[0][0], uProj[1][1]), -g.w);
    vec3 pw = uEye + toWorld * pv, nw = toWorld * g.xyz, vw = normalize(toWorld * pv);
    // The board's panel: the axis that the normal faces most. The other two are the board's u and
    // v.
    vec3 an = abs(nw);
    vec2 b, vt, lt;                             // board coords, the eye's ray and the light across the board
    vec3 key = toWorld * vec3(-0.6804, 0.6203, 0.3902);
    float nz;
    if (an.x > an.y && an.x > an.z) { b = pw.zy; vt = vw.zy; lt = key.zy; nz = an.x; }
    else if (an.y > an.z)           { b = pw.xz; vt = vw.xz; lt = key.xz; nz = an.y; }
    else                            { b = pw.xy; vt = vw.xy; lt = key.xy; nz = an.z; }
    vec2 gb = b * uP_pitch;
    float px = uP_pitch * g.w / (uProj[1][1] * 0.5 * uScreen.y);          // board cells per screen pixel
    vec3 r = route(gb);
    float kk = musicKick(uP_react);
    // The board: solder mask in the dark greys, lit by the key light.
    float lit = 0.25 + 0.75 * a.r;
    col = mix(uBg2, uN5, lit * lit);
    // Traces (0.09 cells wide, blended over a pixel), the current on them, and the vias.
    float tr = 1.0 - smoothstep(0.07 - px, 0.07 + px, r.x);
    float lv = 0.15 + 1.2 * musicLevel(a.a, uP_react, 0.29);
    float band = floor(a.a * 20.0);
    float run = pow(fract(r.z * 0.22 - musicClock((band + 0.5) / 20.0, uP_react * 0.4) * 0.6 * uP_flow + band * 0.37), 5.0);
    vec3 copper = mix(uA5, uA7, lit);
    col = mix(col, copper, tr);
    col = mix(col, uHead, tr * run * clamp(0.45 + lv, 0.0, 1.0) * uShow);
    float ring = 1.0 - smoothstep(0.17 - px, 0.17 + px, r.y);
    float hole = 1.0 - smoothstep(0.07 - px, 0.07 + px, r.y);
    col = mix(col, mix(uN9, uHead, clamp(kk * 1.5, 0.0, 1.0)), ring);
    col = mix(col, uBg, hole);
    // Chips, 0.25 cells off the board: read further along the eye's ray, their shadow towards the
    // light, and pins along their long sides.
    vec2 lc, ls, hb, hs;
    float up = 0.25 / max(nz, 0.3);
    float body = chip(gb + vt * up, lc, hb);
    if (body < 0.5) col *= 1.0 - 0.45 * chip(gb + vt * up * 0.2 - lt * 0.3, ls, hs);
    if (body > 0.5) {
        float edge = min(hb.x - abs(lc.x), hb.y - abs(lc.y));
        col = mix(uN4, uN6, lit);
        col = mix(col, uN9, 1.0 - smoothstep(0.05, 0.05 + px, edge));   // its bevel
        col = mix(col, uAcc, (1.0 - smoothstep(0.1, 0.1 + px, length(lc - vec2(-0.6, 0.55)))) * 0.9);   // pin 1
    }
    // The board's edge, by fresnel in the accent's dim step, so that its outline shows on the dark.
    col = mix(col, uA7, pow(a.g, 4.0) * 0.6);
    outColor = vec4(finish(col), 1.0);
}
