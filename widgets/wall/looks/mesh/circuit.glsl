//! look circuit
//! name "Circuit"
//! about "A circuit board wrapped round the model, with current running along the tracks."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion always
//! cost medium
//! group lines
//! use stage
//! param pitch  float 8.0 40.0 18.0 "Trace density"
//! param chips  float 0.0 1.0 0.5   "Chips"
//! param flow   float 0.0 2.0 1.0   "Speed"
//! param react  float 0.0 1.0 0.6   "Music"

// A relative of Circuit · Signal. A pixel of the model is put back in the world and mapped onto the
// board by the axis that its normal faces most. Wires run side by side in bundles, up the sides and
// away along the tops, and all of a bundle steps aside together at 45 degrees. Some end in a via, and
// chips sit across a bundle. The light in a wire is a row of bits that a burst switches on as it
// passes. `pitch` sets how close the wires lie. Music: a wire has a band, bass on the left of its bundle, and
// what it played climbs the model from the floor; a kick fills every wire that it passes.
uniform vec3 uEye;

const float BUNDLE = 11.0, STEP = 13.0;     // wires and the gap beside them; the length between two jogs

#ifdef FRAGMENT
float jogOf(float cell, float seed) { return floor(h21(vec2(cell, seed)) * 5.0) - 2.0; }
// How far the wires at s along the board have stepped aside, and the direction they run in there.
float asideAt(float s, float seed, out float slope) {
    float cell = floor(s / STEP), a = jogOf(cell - 1.0, seed), b = jogOf(cell, seed), d = b - a;
    float u = s - cell * STEP;
    slope = u < abs(d) ? sign(d) : 0.0;
    return a + sign(d) * min(u, abs(d));
}
// The light in wire `lane` at s: how lit a bit there is. `up` is how far the music has come (R).
vec2 lightAt(float s, float lane, float seed, float up, float soft) {
    float key = lane * 1.37 + seed * 23.7, h = h11(key);
    // A burst by itself in most of the 40-unit stretches: a front, and bits that go out behind it.
    float q = s / 40.0 - uTime * uP_flow * (0.16 + 0.12 * h) + h * 9.0;
    float hc = h21(vec2(floor(q), key)), behind = (1.0 - fract(q)) * 40.0;
    float env = hc < 0.5 ? exp(-behind / (3.0 + 12.0 * hc)) * smoothstep(0.0, 0.5, behind) : 0.0;
    env *= 1.0 - 0.65 * music(uP_react);
    float band_ = clamp(mod(lane, BUNDLE) / 8.0, 0.0, 1.0);
    vec2 was = musicHeard(band_, up / WAVE, uP_react);
    float lv = max(env, smoothstep(0.25, 1.0, was.r) * 0.9), front = was.g * (1.0 - 0.5 * band_);
    float cell = floor(s / 1.15), f = fract(s / 1.15);
    float th = 0.08 + 0.86 * abs(2.0 * fract(h21(vec2(cell, key)) + uTime * 0.05) - 1.0);
    float bit_ = smoothstep(th - 0.08, th + 0.08, max(lv, front * 1.3));
    float shape = smoothstep(0.08 - soft, 0.08 + soft, f) * smoothstep(0.92 + soft, 0.92 - soft, f);
    float on = bit_ * mix(shape, 0.8, smoothstep(0.25, 0.6, soft)) * (0.35 + 0.65 * max(lv, front));
    return vec2(on, clamp(max(on * lv, front), 0.0, 1.0));
}
#endif

//! pass show screen
void main() {
    vec2 uv = vUV;
    vec4 g = texture(uGbuf, uv);
    if (g.w <= 0.0) {
        outColor = vec4(finish(mix(stage(uv, uP_react), uN7, fringe(uv))), 1.0);
        return;
    }
    vec4 a = texture(uGaux, uv);
    mat3 toWorld = transpose(mat3(uView));
    vec3 pv = vec3((uv * 2.0 - 1.0) * g.w / vec2(uProj[0][0], uProj[1][1]), -g.w);
    vec3 pw = uEye + toWorld * pv, nw = toWorld * g.xyz;
    // The board's side: x across the wires, y along them. A slope counts as a top, so that rough
    // ground isn't cut up into sides.
    vec3 an = abs(nw) * vec3(1.0, 1.35, 1.0);
    vec2 b;
    float seed, facing;
    if (an.y > an.x && an.y > an.z) { b = vec2(pw.x, -pw.z); seed = 0.0; facing = abs(nw.y); }
    else if (an.x > an.z)           { b = vec2(pw.z, pw.y); seed = 3.0; facing = abs(nw.x); }
    else                            { b = vec2(pw.x, pw.y); seed = 7.0; facing = abs(nw.z); }
    float dens = 1.45 * uP_pitch;
    b = b * dens + vec2(0.0, 40.0);
    float px = dens * g.w / (uProj[1][1] * 0.5 * uScreen.y);          // board units to a screen pixel, face on
    px /= max(sqrt(max(facing * abs(g.z), 0.02)), 0.25);
    float up = heightOf(pw.y) * (uTop - uFloor) + 0.35 * length(pw.xz);
    float slope, x = b.x - asideAt(b.y, seed, slope);
    float lane = floor(x), f = x - lane - 0.5, slot = mod(lane, BUNDLE), bundle = floor(lane / BUNDLE);
    float lit = 0.2 + 0.8 * a.r;
    vec3 col = mix(uBg * 0.85, uN3, lit * 0.75);
    float fine = smoothstep(0.42, 0.16, px);                 // far off a bundle becomes its mean tone
    // A wire, and where it stops: some have a break of a cell's length, with a via at both ends.
    float d = abs(f) * (slope == 0.0 ? 1.0 : 0.7071);
    float gap = h21(vec2(lane, floor(b.y / 26.0) + seed * 11.0));
    float gy = mod(b.y, 26.0) - (3.0 + 20.0 * fract(gap * 7.13)), breakLen = gap < 0.22 ? 2.6 : 0.0;
    bool wire = slot < 9.0;
    float cut = breakLen > 0.0 ? smoothstep(-px, px, abs(gy) - breakLen) : 1.0;
    float w = 0.2, cover = wire ? (smoothstep(w + px, w - px, d)) * cut : 0.0;
    cover = mix(wire ? 0.34 : 0.0, cover, fine);
    vec3 copper = mix(uN4, uN6, lit * lit);
    copper += (uN7 - uN5) * 0.8 * smoothstep(0.3, 1.0, f / w) * fine * lit;       // its lit edge
    col = mix(col, copper, cover);
    vec2 l = wire ? lightAt(b.y, lane, seed, up, px) : vec2(0.0);
    vec3 ink = lightInk(0.42 + 0.58 * l.y);
    col = mix(col, ink, clamp(l.x * cover * 1.25, 0.0, 1.0) * uShow);
    // The light round a lit wire: a soft bloom on the board, from the wire's own level.
    col += uAcc * l.x * exp(-d * d * 9.0) * 0.16 * cut * uShow;
    if (breakLen > 0.0 && wire) {
        float r = length(vec2(f, abs(gy) - breakLen));
        float disc = smoothstep(0.42 + px, 0.42 - px, r) * fine, hole = smoothstep(0.17 + px, 0.17 - px, r) * fine;
        col = mix(col, mix(uN7, uAcc, clamp(l.y * 1.4, 0.0, 1.0)), disc);
        col = mix(col, uBg, hole);
    }
    // The chips: a die across a bundle, between two jogs, with a matrix of cells that light like the
    // bits. Its pins are the wires that run under it.
    vec2 q = vec2(x - bundle * BUNDLE - 4.5, mod(b.y, STEP) - 8.0), h = vec2(3.9, 3.2);
    if (h21(vec2(bundle, floor(b.y / STEP) + seed * 5.0)) < uP_chips * 0.5) {
        vec2 o = abs(q) - h;
        float in_ = -max(o.x, o.y), body = smoothstep(-px, px, in_);
        col *= 1.0 - 0.6 * smoothstep(-0.9, 0.0, in_) * (1.0 - body);       // its shadow
        vec3 die = mix(uBg2, uN4, lit);
        vec2 c = (q + h - 0.55) / 0.67, ci = floor(c), cf = abs(fract(c) - 0.5);
        float cells = step(0.5, in_) * smoothstep(0.36 + px * 1.5, 0.36 - px * 1.5, max(cf.x, cf.y));
        float th = h21(ci + bundle * 3.1 + floor(b.y / STEP) * 7.7);
        float busy = 0.3 + 0.7 * musicLevel(th, uP_react, 0.35);
        float on = smoothstep(0.62, 0.95, fract(th + uTime * (0.05 + 0.2 * th))) * busy;
        on = max(on, musicHeard(0.0, up / WAVE, uP_react).g * th);
        die = mix(die, uN5, cells * 0.55 * fine);
        die = mix(die, lightInk(0.3 + 0.6 * on), cells * on * mix(0.5, 1.0, fine) * uShow);
        die = mix(die, uN9, smoothstep(0.07 + px, 0.07 - px, abs(in_ - 0.07)) * 0.6);
        col = mix(col, die, body);
    }
    vec2 o = outline(uv, g, 0.0);
    col = mix(col, uN9, o.x * 0.8);
    outColor = vec4(finish(col), 1.0);
}
