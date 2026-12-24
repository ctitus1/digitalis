//! look shatter
//! name "Shatter"
//! about "The model breaks into tumbling pieces and pulls itself together again."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost medium
//! group glitch
//! use stage
//! param chunk  float 0.04 0.4 0.15 "Chunk size"
//! param force  float 0.0 1.5 0.7   "Force"
//! param wave   float 0.0 1.0 0.6   "Fracture wave"
//! param react  float 0.0 1.0 0.8   "Music"

// The model's triangles one by one: an instance of mesh.py's `shards` draw is a triangle with its
// three corners. Its centre's cell in a `chunk`-sized grid is its chunk, and all of a chunk's
// triangles make the same move, so only the seams between chunks open. They fly out from the
// model's middle with a fracture wave. Music: also with each kick and with the band at the chunk's
// height.
uniform float uFlat;

//! pass bg screen clear depth
void main() {
    outColor = vec4(finish(stage(vUV, uP_react)), 1.0);
    gl_FragDepth = 0.99999;
}

//! pass pieces screen shards depth
//! vertex
layout(location = 0) in vec3 aP0;
layout(location = 1) in vec2 aN0;
layout(location = 2) in vec3 aP1;
layout(location = 3) in vec2 aN1;
layout(location = 4) in vec3 aP2;
layout(location = 5) in vec2 aN2;
out vec3 vN;                            // view-space normal
out vec3 vV;
out vec3 vBary;
flat out vec2 vFly;                     // how far out its chunk is (0..1), the chunk's own tone
vec3 turn(vec3 v, vec3 axis, float a) { // v turned by a about axis (Rodrigues)
    float c = cos(a), s = sin(a);
    return v * c + cross(axis, v) * s + axis * dot(axis, v) * (1.0 - c);
}
void main() {
    vec3 p = gl_VertexID == 0 ? aP0 : gl_VertexID == 1 ? aP1 : aP2;
    vec3 n = uFlat > 0.5 ? normalize(cross(aP1 - aP0, aP2 - aP0))
                         : octDecode(gl_VertexID == 0 ? aN0 : gl_VertexID == 1 ? aN1 : aN2);
    vBary = vec3(gl_VertexID == 0, gl_VertexID == 1, gl_VertexID == 2);
    vec3 cell = floor((aP0 + aP1 + aP2) / (3.0 * uP_chunk));
    vec3 pivot = (cell + 0.5) * uP_chunk;
    float h1 = h21(cell.xy + cell.z * 17.3), h2 = h21(cell.zx * 1.7 + cell.y * 5.1), h3 = h21(cell.yz + cell.x * 9.7);
    float span = max(uTop - uFloor, 1e-3);
    float hgt = clamp((pivot.y - uFloor) / span, 0.0, 1.0);
    float m = music(uP_react);
    // The fracture wave: a plane that leans by 20 degrees and crosses the model in eight seconds.
    vec3 axis = normalize(vec3(cos(SLANT), sin(SLANT), 0.25));
    float d = dot(pivot, axis) - (-1.3 + 2.6 * fract(uTime / 8.0 + 0.25));
    float e = uP_wave * 0.7 * exp(-d * d / 0.03) * (1.0 - 0.6 * m) * uShow;
    // The kicks: out at once, back over half a second. Then the band at this height.
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        e += kk.y * (1.0 - exp(-kk.x * 45.0)) * exp(-kk.x * 4.5) * (0.45 + 0.75 * h1);
    }
    e += max(musicLevel(hgt, uP_react, 0.3) - 0.3, 0.0) * 0.3;
    e = min(e, 1.3) * uP_force;
    vec3 mid = vec3(0.0, uFloor + 0.5 * span, 0.0);
    vec3 out_ = normalize(pivot - mid + (vec3(h1, h2, h3) - 0.5) * 0.7 + vec3(0.0, 0.15, 0.0));
    vec3 spin = normalize(vec3(h2, h3, h1) - 0.5 + vec3(1e-4));
    float ang = e * (h3 - 0.5) * 5.0;
    p = pivot + turn(p - pivot, spin, ang) + out_ * e * (0.18 + 0.4 * h2);
    n = turn(n, spin, ang);
    vec4 v = uView * vec4(p, 1.0);
    vV = v.xyz;
    vN = mat3(uView) * n;
    vFly = vec2(clamp(e * 1.6, 0.0, 1.0), h1);
    gl_Position = uProj * v;
}
//! fragment
in vec3 vN;
in vec3 vV;
in vec3 vBary;
flat in vec2 vFly;
void main() {
    vec3 n = normalize(vN), v = normalize(-vV);
    float inside = step(dot(n, v), 0.0);
    n = mix(n, -n, inside);
    float lit = clamp(0.14 + 0.62 * max(dot(n, KEY), 0.0) + 0.24 * (0.5 + 0.5 * n.y), 0.0, 1.0);
    lit *= 1.0 - 0.18 * vFly.x * (vFly.y - 0.5) * 2.0;                  // pieces apart differ a little in tone
    lit *= lit;
    vec3 col = lit < 0.5 ? mix(uBg * 0.8, uN4, lit * 2.0) : mix(uN4, uN7, lit * 2.0 - 1.0);
    // Its outline, where a curved piece turns away.
    float rim = 1.0 - max(dot(n, v), 0.0);
    col = mix(col, uN9, smoothstep(0.72, 0.95, rim) * smoothstep(0.0, 0.02, fwidth(rim)) * 0.6 * (1.0 - inside));
    // A piece in flight: its inside in the accent's dark steps, its triangles' edges lit.
    // The glow in it is strongest where it has just come off.
    col = mix(col, mix(uBg, lightInk(0.1 + 0.3 * lit + 0.2 * vFly.y), 0.35 + 0.45 * lit), inside * (0.45 + 0.55 * vFly.x));
    vec3 fw = max(fwidth(vBary), vec3(1e-5));
    vec3 e3 = vBary / fw;
    float edge = 1.0 - clamp(min(min(e3.x, e3.y), e3.z) - 0.5, 0.0, 1.0);
    // Only where a triangle is large enough to have an edge and a middle. A dense model's are a
    // pixel or two, and lit edges would paint its pieces whole.
    edge *= smoothstep(0.4, 0.12, max(max(fw.x, fw.y), fw.z));
    col = mix(col, lightInk(0.45 + 0.4 * vFly.y), edge * vFly.x * mix(0.65, 1.0, inside));
    col = mix(col, uA7, vFly.x * (0.05 + 0.22 * step(0.7, vFly.y)) * (1.0 - inside));
    outColor = stageLit(col);
}
