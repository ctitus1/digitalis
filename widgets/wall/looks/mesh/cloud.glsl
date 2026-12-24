//! look cloud
//! name "Cloud"
//! about "The model comes apart into drifting dust, then settles back."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost heavy
//! group points
//! param points  float 50000 300000 200000 "Points"
//! param breath  float 6.0 30.0 14.0       "Cycle (s)"
//! param scatter float 0.0 1.0 0.6         "Scatter"
//! param react   float 0.0 1.0 0.6         "Music"

// The model as surface samples. meshbake shuffles them so that any first N are an even subset, and
// mesh.py draws `points` of them. In each breath the model holds, loosens from the floor up into a
// slow swirl (three crossed sine fields), and settles again. A point is lit by the key light on its
// own normal. Music: a kick pushes every point out along its normal. With CINEMA's depth of field,
// points out of focus grow into bokeh of the same light.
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
        col = mix(col, uN4, gridLine(p, 0.25) * 0.35 * fade);
        col = mix(col, uN6, gridLine(p, 1.0) * 0.45 * fade);
    }
    outColor = vec4(finish(col), 1.0);
}

//! pass dust screen samples blend=over
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec4 vCol;
const vec3 KEY = vec3(-0.6804, 0.6203, 0.3902);      // mesh.py's key light (view space)
void main() {
    float id = float(gl_VertexID);
    vec3 n = octDecode(aNrm);
    vec3 p = aPos;
    float h = clamp((p.y - uFloor) / max(uTop - uFloor, 1e-3), 0.0, 1.0);
    // The breath: held, then a wave from the floor up that loosens the points and lets them settle.
    // The shape stays readable: dust, not an explosion.
    float u = fract(uTime / uP_breath + 0.15);
    float delay = 0.16 * h + 0.05 * h11(id * 0.731);
    float d = smoothstep(0.5 + delay, 0.68 + delay, u) * (1.0 - smoothstep(0.8 + delay * 0.6, 0.99, u));
    float loose = d * uP_scatter * (0.35 + 0.65 * h11(id * 2.13));   // some drift far, most stay near
    float t = uTime * 0.35;
    vec3 q = p * 2.3 + vec3(h11(id * 0.13), h11(id * 0.29), h11(id * 0.47)) * 0.8;
    vec3 flow = vec3(sin(q.y * 1.7 + t + cos(q.z * 1.3)), sin(q.z * 1.9 - t * 0.8 + cos(q.x * 1.1)),
                     sin(q.x * 1.5 + t * 1.1 + cos(q.y * 1.7)));
    vec3 off = (flow * 0.32 + n * 0.12 + vec3(0.0, 0.3 * h11(id * 0.91), 0.0)) * loose;
    float k = musicKick(uP_react);
    off += n * k * 0.06 * (0.5 + h11(id * 1.7));
    vec4 v = uView * vec4(p + off, 1.0);
    vec4 cp = uProj * v;
    gl_Position = cp;
    vec3 nv = mat3(uView) * n;
    float lit = 0.18 + 0.82 * max(dot(nv, KEY), 0.0);
    // Straight off the colormap. Brightened by scaling, the accent's red would clip first and the
    // light turn yellow.
    float x = mix(0.35 + 0.65 * lit, 0.2 + 0.3 * lit, loose);
    vec3 col = cmap(x);
    float a = (1.0 - 0.4 * loose) * uDim * uShow;
    // A kick makes the points a quarter larger. At 60 % the whole cloud flashed twice as bright on
    // every beat.
    float size = clamp(uPx * 5.5 / cp.w, 1.1 * uPx, 3.0 * uPx) * (1.0 + 0.25 * k);
    if (uFocus.y > 0.0) {
        float coc = uFocus.y * abs(1.0 - uFocus.x / cp.w) * uScreen.y;
        float big = max(size, min(coc, 40.0 * uPx));
        a *= (size * size) / (big * big);
        size = big;
    }
    vCol = vec4(col * a, a);
    gl_PointSize = size;
}
//! fragment
in vec4 vCol;
void main() {
    vec2 c = gl_PointCoord * 2.0 - 1.0;
    float r2 = dot(c, c);
    if (r2 > 1.0) discard;
    outColor = vCol * smoothstep(1.0, 0.35, r2);
}
