//! look flow
//! name "Flow"
//! about "Streams of light run round the model, every other one the opposite way."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost medium
//! group flow
//! use stage
//! param points  float 50000 300000 140000 "Points"
//! param streams float 8.0 60.0 26.0      "Streams"
//! param speed   float 0.0 2.0 0.8        "Speed"
//! param react   float 0.0 1.0 0.7        "Music"

// A relative of Field · Solar Wind: thin lines of points with light running in them. Surface samples
// (mesh.py draws `points` of them) belong to the nearest level of a field that climbs the model, and
// are moved along the surface onto it, so that each level is one line and not a band. The way along
// a line is the angle round the axis. A point is lit by how lately a comet passed it. The picture
// depends only on the clock, so it is the same at any frame rate. Music: a stream runs on the clock
// of the band at its height (musicClock), bass at the feet, and a kick climbs from line to line.

//! pass bg screen clear
void main() { outColor = vec4(finish(stage(vUV, uP_react)), 1.0); }

//! pass streams screen samples blend=over
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec4 vCol;
// The field, in streams: height, leaning by the theme's 20 degrees and folded by two slow waves.
// The waves are less steep than the lean, or a level surface would have a peak where points pile up.
float field(vec3 p) {
    float y = p.y * 0.94 + p.x * 0.24 + p.z * 0.24 + sin(p.x * 3.1 + p.z * 2.3) * 0.03 + sin(p.z * 4.7 - p.y * 3.3) * 0.018;
    return (y + 2.0) * 0.5 * uP_streams;
}
void main() {
    float id = float(gl_VertexID);
    vec3 n = octDecode(aNrm), p = aPos;
    vec3 nv = mat3(uView) * n;
    float s = field(p), sid = floor(s);
    const float E = 0.01;
    vec3 g = (vec3(field(p + vec3(E, 0.0, 0.0)), field(p + vec3(0.0, E, 0.0)), field(p + vec3(0.0, 0.0, E))) - s) / E;
    p += ontoLine(n, g, s - sid - 0.5, 0.09);
    // On a peak of the field, or where a point fell short, there is a patch and not a line: 0 there.
    float s1 = field(p);
    g = (vec3(field(p + vec3(E, 0.0, 0.0)), field(p + vec3(0.0, E, 0.0)), field(p + vec3(0.0, 0.0, E))) - s1) / E;
    float line = smoothstep(0.08, 0.15, length(g - n * dot(n, g)) / uP_streams) * smoothstep(0.35, 0.12, abs(s1 - sid - 0.5));
    // Every fourth point stays apart from the line, a faint skin between them.
    bool skin = mod(id, 4.0) < 0.5;
    if (skin) p = aPos;
    vec4 v = uView * vec4(p, 1.0), cp = uProj * v;
    float facing = dot(nv, normalize(-v.xyz));
    float h = heightOf(p.y);
    float along = atan(p.z, p.x) / TAU + 0.035 * sin(p.y * 5.0 + sid * 1.9);
    float lv = musicLevel(h, uP_react, 0.35);
    float dir = mod(sid, 2.0) < 0.5 ? 1.0 : -1.0;
    float rate = mix(0.035, 0.11, h11(sid * 0.37 + 2.0)) * uP_speed;
    float heads = 1.0 + floor(h11(sid * 1.13) * 3.0);
    float clock = musicClock(clamp(h11(sid * 2.7), 0.0, 1.0), uP_react * 0.45);
    float ph = fract((along * dir - clock * rate) * heads + h11(sid * 7.7));
    // (close to the axis a small step is a large angle: no comets there)
    float comet = pow(ph, 4.0) * smoothstep(0.2, 0.65, length(p.xz)) * line, head = smoothstep(0.965, 1.0, ph);
    vec2 was = musicHeard(0.0, h * (uTop - uFloor) / WAVE, uP_react);
    float glow = clamp(comet * (0.55 + 0.9 * lv) + was.g * 0.8, 0.0, 1.0) * uShow;
    float front = smoothstep(-0.1, 0.25, facing);
    vec3 col = mix(uN6, uN9, max(dot(nv, KEY), 0.0));
    col = mix(col, lightInk(0.25 + 0.42 * glow + 0.33 * head * comet), clamp(glow * 1.6, 0.0, 1.0));
    float a = skin ? 0.38 * front : mix(0.35 + 0.37 * line, 1.0, glow) * mix(0.14, 1.0, front);
    a *= uDim;
    gl_Position = cp;
    gl_PointSize = clamp(uPx * 4.0 / cp.w, 1.1 * uPx, 2.2 * uPx) * (skin ? 0.85 : 1.0 + 0.35 * glow + 0.9 * head * comet);
    vCol = vec4(col * a, a);
}
//! fragment
in vec4 vCol;
void main() {
    vec2 c = gl_PointCoord * 2.0 - 1.0;
    float r2 = dot(c, c);
    if (r2 > 1.0) discard;
    outColor = vCol * smoothstep(1.0, 0.45, r2);
}
