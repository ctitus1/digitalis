//! look flow
//! name "Flow"
//! about "Streams of light run round the model, every other one the opposite way."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost medium
//! group flow
//! param points  float 50000 300000 140000 "Points"
//! param streams float 8.0 60.0 26.0      "Streams"
//! param speed   float 0.0 2.0 0.8        "Speed"
//! param react   float 0.0 1.0 0.7        "Music"

// Surface samples (mesh.py draws `points` of them). A sample's place gives it a stream, a level of
// a field that climbs the model, and a way along it, the angle around the axis. It is lit by how
// lately a comet passed it. The picture depends only on the clock, so it is the same at any frame
// rate. The other samples are a faint shell. Music: a stream runs on the clock of the band at its
// height (musicClock), bass at the feet, and a kick lights every head.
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
#endif

//! pass bg screen clear
void main() {
    vec2 uv = vUV;
    vec3 col = mix(uBg, uBg2, uv.y * 0.55);
    vec2 p;
    if (floorAt(uv, p)) {
        float fade = exp(-length(p) * 0.28);
        col = mix(col, uN3, gridLine(p, 0.25) * 0.5 * fade);
        col = mix(col, uN5, gridLine(p, 1.0) * 0.45 * fade);
        vec2 q = p / max(uFoot * 1.15, vec2(0.05));
        col *= 1.0 - 0.4 * exp(-dot(q, q) * 1.5);
    }
    outColor = vec4(finish(col), 1.0);
}

//! pass streams screen samples blend=over
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec4 vCol;
void main() {
    float id = float(gl_VertexID);
    vec3 n = octDecode(aNrm), p = aPos;
    vec4 v = uView * vec4(p, 1.0);
    vec3 nv = mat3(uView) * n;
    float facing = dot(nv, normalize(-v.xyz));
    if (facing < -0.05) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; vCol = vec4(0.0); return; }
    float h = clamp((p.y - uFloor) / max(uTop - uFloor, 1e-3), 0.0, 1.0);
    // The field: streams are its levels, and the way along them is the turn around the axis.
    float warp = sin(p.x * 3.1 + p.z * 2.3) * 0.06 + sin(p.z * 4.7 - p.y * 3.3) * 0.04;
    float s = (h + warp) * uP_streams;
    float sid = floor(s), across = abs(fract(s) - 0.5);
    float along = atan(p.z, p.x) / TAU + 0.35 * sin(p.y * 5.0 + sid * 1.9) * 0.1;
    float lv = 0.1 + 1.3 * musicLevel(h, uP_react, 0.3077);
    float dir = mod(sid, 2.0) < 0.5 ? 1.0 : -1.0;
    float rate = mix(0.035, 0.11, h11(sid * 0.37 + 2.0)) * uP_speed;
    float heads = 2.0 + floor(h11(sid * 1.13) * 3.0);
    float clock = musicClock(clamp((sid + 0.5) / uP_streams, 0.0, 1.0), uP_react * 0.45);
    float ph = fract((along * dir - clock * rate) * heads + h11(sid * 7.7));
    float comet = pow(ph, 2.6);                              // 1 at a head, fading behind it
    float head = smoothstep(0.93, 1.0, ph);
    float core = smoothstep(0.5, 0.3, across);               // the stream's middle
    float lit = comet * core * clamp(0.45 + lv, 0.0, 1.3) * uShow;
    float k = musicKick(uP_react);
    vec4 cp = uProj * v;
    gl_Position = cp;
    float shell = 0.3 + 0.45 * max(dot(nv, vec3(-0.6804, 0.6203, 0.3902)), 0.0);
    vec3 col = mix(uN9, uAcc, clamp(lit * 1.6, 0.0, 1.0));
    col = mix(col, uHead, clamp(head * core + k * comet * core, 0.0, 1.0));
    float a = clamp(shell * (1.0 - 0.5 * min(lit, 1.0)) + lit, 0.0, 1.0) * uDim * smoothstep(-0.05, 0.25, facing);
    gl_PointSize = clamp(uPx * 4.8 / cp.w, 1.1 * uPx, 2.9 * uPx) * (1.0 + 0.9 * lit + 0.6 * head * core);
    vCol = vec4(col * a, a);
}
//! fragment
in vec4 vCol;
void main() {
    vec2 c = gl_PointCoord * 2.0 - 1.0;
    float r2 = dot(c, c);
    if (r2 > 1.0) discard;
    outColor = vCol * smoothstep(1.0, 0.35, r2);
}
