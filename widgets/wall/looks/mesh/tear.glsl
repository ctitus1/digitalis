//! look tear
//! name "Tear"
//! about "A hologram from a bad projector: its rows slip sideways and leave a ghost."
//! sources mesh
//! needs gbuffer
//! scale 0.5
//! motion always
//! cost light
//! group glitch
//! param rows    float 2.0 8.0 3.2  "Line spacing"
//! param tear    float 0.0 1.0 0.4  "Tearing"
//! param ghost   float 0.0 1.0 0.5  "Ghost image"
//! param react   float 0.0 1.0 0.7  "Music"

// A picture made of scan rows, one every `rows` logical px, lit above and dark below. Each reads
// the G-buffer a little to the side: by a slow sway, and by short bursts of tearing in hashed
// slices. A second, fainter reading from the other side is the ghost of a badly aligned projector.
// Music: the spectrum moves the rows too, bass at the floor, and a kick throws slices far out for a
// moment.
uniform float uFloor, uTop, uFloorOn;
uniform vec3 uFH0, uFH1, uFH2;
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
// The model's light at a place: (brightness, 1 where there is model).
vec2 holo(vec2 uv) {
    if (uv.x < 0.0 || uv.x > 1.0) return vec2(0.0);
    vec4 g = texture(uGbuf, uv);
    if (g.w <= 0.0) return vec2(0.0);
    vec4 a = texture(uGaux, uv);
    return vec2(0.16 + 0.5 * a.r + 0.75 * a.g * a.g, 1.0);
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
    float line = smoothstep(0.0, 0.15, inRow) * smoothstep(0.78, 0.6, inRow);       // lit rows, dark gaps
    line = mix(0.62, line, smoothstep(1.2, 2.5, pitch));    // (rows finer than the pixels: their mean, not a moire)
    float flick = 0.92 + 0.08 * sin(t * 61.0 + row);
    vec3 col = mix(uBg, uBg2, uv.y * 0.5);
    vec2 p;
    if (floorAt(uv, p)) {
        float fade = exp(-length(p) * 0.3);
        col = mix(col, uN4, gridLine(p, 0.25) * 0.3 * fade);
        // The emitter: two rings on the floor under the model; the inner one pulses.
        float r = length(p), rw = max(fwidth(r), 1e-4);
        float foot = max(uFoot.x, uFoot.y);
        float near = 1.0 - smoothstep(0.03, 0.2, rw);                  // (not at the horizon, where a ring is a smear)
        col = mix(col, uA7, (1.0 - clamp(abs(r - foot * 1.25) / rw, 0.0, 1.0)) * 0.8 * near);
        col = mix(col, uAcc, (1.0 - clamp(abs(r - foot * (0.55 + 0.1 * sin(t * 2.0))) / rw, 0.0, 1.0)) * 0.6 * near);
    }
    float on = max(h.y, gh.y * 0.5);
    vec3 beam = mix(uA7, uAcc, clamp(lit * 1.2, 0.0, 1.0));
    beam = mix(beam, uHead, clamp(lit - 0.75, 0.0, 1.0) * 1.6);
    col = mix(col, beam, on * clamp(lit * 1.5, 0.0, 1.0) * line * flick);
    outColor = vec4(finish(col), 1.0);
}
