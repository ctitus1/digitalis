//! look tear
//! name "Tear"
//! about "A hologram from a bad projector: its rows slip sideways and leave a ghost."
//! sources mesh
//! needs gbuffer
//! scale 0.5
//! motion always
//! cost medium
//! group glitch
//! use stage
//! param rows    float 2.0 8.0 3.2  "Line spacing"
//! param tear    float 0.0 1.0 0.4  "Tearing"
//! param ghost   float 0.0 1.0 0.5  "Ghost image"
//! param react   float 0.0 1.0 0.7  "Music"

// A picture made of scan rows, one every `rows` logical px, lit above and dark below. Each reads
// the G-buffer a little to the side: by a slow sway, and by short bursts of tearing in hashed
// slices. A second, fainter reading from the other side is the ghost of a badly aligned projector.
// Music: the spectrum moves the rows too, bass at the floor, and a kick throws slices far out for a
// moment.

#ifdef FRAGMENT
// The model's light at a place: (brightness, 1 where there is model).
vec2 holo(vec2 uv) {
    if (uv.x < 0.0 || uv.x > 1.0) return vec2(0.0);
    vec4 g = texture(uGbuf, uv);
    if (g.w <= 0.0) return vec2(0.0);
    vec4 a = texture(uGaux, uv);
    // (its edges glow as far as the surface is round, and not a flat face seen at a slant)
    float turn = smoothstep(0.0, 0.03, length(texture(uGbuf, uv + vec2(4.0, 0.0) / uScreen).xyz - g.xyz));
    return vec2(0.1 + 0.62 * a.r * a.r + 0.9 * a.g * a.g * turn + 0.12 * a.g, 1.0);
}
#endif

//! pass show screen
void main() {
    vec2 uv = vUV;
    float pitch = uP_rows * uPx;
    float row = floor(gl_FragCoord.y / pitch);
    float inRow = fract(gl_FragCoord.y / pitch);
    // How far this row reads to the side, in screen heights.
    float t = uTime;
    float slice = floor(uv.y * 26.0);
    float burst = step(1.0 - 0.10 * uP_tear, h21(vec2(slice, floor(t * 7.0)))) * (h21(vec2(slice * 3.1, floor(t * 7.0))) - 0.5);
    float sway = sin(uv.y * 9.0 + t * 1.3) * 0.004 + sin(row * 0.9 + t * 23.0) * 0.0012;
    float trace = (musicLevel(uv.y, uP_react, 0.25) - 0.25) * 0.07;
    float k = 0.0;
    for (int i = 0; i < 4; i++) {
        vec2 kk = musicKickAt(i, uP_react);
        k = max(k, kk.y * exp(-kk.x * 8.0));
    }
    float shove = (h21(vec2(slice, musicKickId() * 91.0)) > 0.62 ? h21(vec2(slice * 1.7, 3.0)) - 0.5 : 0.0) * 0.22 * k;
    float dx = (sway * uP_tear * 2.0 + burst * 0.09 * uP_tear + trace + shove) * uScreen.y / uScreen.x * uShow;
    vec2 at = vec2(uv.x + dx, (row + 0.5) * pitch / uScreen.y);
    vec2 h = holo(at);
    vec2 gh = holo(at + vec2(0.012 + 0.5 * abs(dx), 0.0)) * uP_ghost;
    // The vertical roll: a brighter band that climbs the picture every five seconds.
    float roll = fract(uv.y - t * 0.2);
    float lit = h.x * (1.0 + 0.6 * smoothstep(0.9, 1.0, roll)) + gh.x * 0.3;
    // A lit row is as thick as it is bright, as a beam's is, and the gaps stay dark.
    float wide = 0.13 + 0.27 * clamp(lit, 0.0, 1.0), soft = max(0.6 / max(pitch, 1.0), 0.08);
    float line = smoothstep(wide + soft, wide - soft, abs(inRow - 0.5));
    line = mix(2.0 * wide, line, smoothstep(1.2, 2.5, pitch));    // (rows finer than the pixels: their mean, not a moire)
    float flick = 0.92 + 0.08 * sin(t * 61.0 + row);
    vec3 col = stage(uv, uP_react);
    vec2 p;
    if (floorAt(uv, p)) {
        float fade = exp(-length(p) * 0.3);
        // The emitter: two rings on the floor under the model; the inner one pulses.
        float r = length(p), rw = max(fwidth(r), 1e-4);
        float foot = max(uFoot.x, uFoot.y);
        float near = 1.0 - smoothstep(0.03, 0.2, rw);                  // (not at the horizon, where a ring is a smear)
        col = mix(col, uA7, (1.0 - clamp(abs(r - foot * 1.25) / rw, 0.0, 1.0)) * 0.8 * near);
        col = mix(col, uAcc, (1.0 - clamp(abs(r - foot * (0.55 + 0.1 * sin(t * 2.0))) / rw, 0.0, 1.0)) * 0.6 * near);
    }
    float on = max(h.y, gh.y * 0.5);
    vec3 beam = lightInk(0.08 + 0.8 * lit);
    col = mix(col, uBg * 0.7, h.y * 0.8);
    col = mix(col, beam, on * clamp(0.25 + lit * 1.3, 0.0, 1.0) * line * flick);
    outColor = vec4(finish(col), 1.0);
}
