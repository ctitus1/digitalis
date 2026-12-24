//! look cloud
//! name "Cloud"
//! about "The model comes apart into drifting dust, then settles back."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost heavy
//! group points
//! use stage
//! param points  float 50000 300000 200000 "Points"
//! param breath  float 6.0 30.0 14.0       "Cycle (s)"
//! param scatter float 0.0 1.0 0.6         "Scatter"
//! param react   float 0.0 1.0 0.6         "Music"

// The model as surface samples. meshbake shuffles them so that any first N are an even subset, and
// mesh.py draws `points` of them. In each breath the model holds, loosens from the floor up, and
// settles again. The skin comes off in folds, because neighbours take the same way (three crossed
// sine fields); one point in five flies further, as sparks. A held point is grey, lit by the key
// light; a loose one is in the accent. Music: a kick runs up the model as a wave that lifts the
// points and lights them. With CINEMA's depth of field, points out of focus grow into bokeh.

//! pass bg screen clear
void main() { outColor = vec4(finish(stage(vUV, uP_react)), 1.0); }

//! pass dust screen samples blend=over
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec4 vCol;
vec3 swirl(vec3 q, float t) {
    return vec3(sin(q.y * 1.7 + t + cos(q.z * 1.3)), sin(q.z * 1.9 - t * 0.8 + cos(q.x * 1.1)),
                sin(q.x * 1.5 + t * 1.1 + cos(q.y * 1.7)));
}
void main() {
    float id = float(gl_VertexID);
    vec3 n = octDecode(aNrm), p = aPos;
    float h = heightOf(p.y);
    float spark = step(0.8, h11(id * 2.13)), own = h11(id * 0.731);
    // The breath: held, then a wave from the floor up that loosens the points and lets them settle.
    float u = fract(uTime / uP_breath + 0.15);
    float delay = 0.16 * h + 0.03 * own * spark;
    float d = smoothstep(0.48 + delay, 0.7 + delay, u) * (1.0 - smoothstep(0.8 + delay * 0.6, 0.99, u));
    float t = uTime * 0.35;
    vec3 way = swirl(p * 3.1, t) + 0.5 * swirl(p.zxy * 6.3 + 4.0, t * 1.3);
    // How loose the skin is here: it opens in patches, not everywhere at once.
    float loose = d * uP_scatter * (0.25 + 0.75 * smoothstep(-0.9, 0.9, way.x + way.z));
    vec3 off = (way * 0.125 + n * 0.12 + vec3(0.0, 0.10, 0.0)) * loose;
    off += spark * loose * (vec3(h11(id * 0.13), 1.2 * h11(id * 0.29), h11(id * 0.47)) - vec3(0.5, 0.2, 0.5)) * 0.55;
    vec2 was = musicHeard(0.0, h * (uTop - uFloor) / WAVE, uP_react);
    off += n * was.g * 0.06 * (0.4 + 0.6 * own);
    vec4 cp = uProj * (uView * vec4(p + off, 1.0));
    gl_Position = cp;
    vec3 nv = mat3(uView) * n;
    float lt = max(dot(nv, KEY), 0.0), rim = pow(1.0 - abs(nv.z), 3.0);
    float hot = clamp(loose * 1.5 + was.g * 0.9, 0.0, 1.0);
    vec3 col = mix(uN5, uN10, clamp(0.1 + lt * 0.9, 0.0, 1.0));
    col = mix(col, uAcc, rim * 0.35);
    col = mix(col, lightInk(0.3 + 0.35 * lt + 0.35 * spark * loose + 0.3 * was.g), hot);
    // The far side shows through, faint.
    float a = mix(0.16, 0.95, smoothstep(-0.15, 0.25, nv.z)) * mix(1.0, 0.75, loose) * uDim * uShow;
    float size = clamp(uPx * 4.4 / cp.w, 1.1 * uPx, 2.4 * uPx) * (1.0 + 0.25 * was.g + 0.4 * spark * loose);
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
    outColor = vCol * smoothstep(1.0, 0.45, r2);
}
