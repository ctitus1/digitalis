//! look scan
//! name "Scan"
//! about "The model as a LiDAR sees it, with gaps where the beams can't reach."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost heavy
//! group points
//! use stage
//! param orbit   float 0.0 1.0 0.35   "Sensor orbit"
//! param rings   enum  32,64,128 128  "Beams"
//! param density float 0.0 0.9 0.55   "Beam focus"
//! param react   float 0.0 1.0 0.6    "Music"

// A relative of LiDAR · City. mesh.py draws LOD1 into a cube map from the sensor (normal and
// distance), only when the sensor or the model has moved. A point of `returns` is a beam, a ring
// (elevation) and an azimuth. The lower rings fan out over the floor, further apart the further they
// are. The others sweep the model and keep only what hits it, dark on its faces and in the accent
// where it ends or turns. `density` is the share of the rings that go to the model. Music: as on the
// city's road, every kick and note leaves the sensor as a wave that lifts the returns and lights
// them.
uniform float uRings, uAzimuths, uPostW;
uniform vec4 uPost;                 // the sensor's post on screen: top uv, foot uv (mesh.py)

const float RANGE = 5.2;            // the sensor's reach (R): its returns fade out toward it

#ifdef FRAGMENT
// The distance (px) from p to the segment a-b.
float segment(vec2 p, vec2 a, vec2 b) {
    vec2 ab = b - a;
    float t = clamp(dot(p - a, ab) / max(dot(ab, ab), 1e-6), 0.0, 1.0);
    return length(p - a - ab * t);
}
#endif

//! pass ground screen clear
void main() {
    vec2 uv = vUV;
    vec3 col = mix(uBg, uBg2, uv.y * 0.55);
    vec2 p;
    if (floorAt(uv, p)) {
        col = mix(col, uN4, gridLine(p, 1.0) * 0.4 * exp(-length(p) * 0.25));
        // A pool of the accent round the sensor's foot.
        vec2 d = p - uSensor.xz;
        col = mix(col, uA5, 0.22 * exp(-dot(d, d) * 9.0));
    }
    // The post and the sensor's puck on it: 1 px lines, and a small n9 block with an accent tick.
    if (uPostW > 0.5) {
        vec2 f = gl_FragCoord.xy, top = uPost.xy * uScreen, foot = uPost.zw * uScreen;
        col = mix(col, uN6, line1(segment(f, top, foot) - 0.5 * uPx));
        vec2 d = abs(f - top - vec2(0.0, 2.0 * uPx)) - vec2(5.0, 3.0) * uPx;
        float puck = 1.0 - clamp(max(d.x, d.y) + 0.5, 0.0, 1.0);
        col = mix(col, uN7, puck);
        col = mix(col, uAcc, puck * step(abs(f.y - top.y - 3.0 * uPx), 1.1 * uPx));
    }
    outColor = vec4(finish(col), 1.0);
}

//! pass returns screen sensor blend=over
//! vertex
out vec4 vCol;
void nothing() { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; vCol = vec4(0.0); }
vec3 beam(float az, float el) { return vec3(sin(az) * cos(el), sin(el), cos(az) * cos(el)); }
void main() {
    float id = float(gl_VertexID);
    float ring = floor(id / uAzimuths), ai = id - ring * uAzimuths;
    vec3 s = uSensor;
    float dC = max(length(s.xz), 1.05), hs = max(s.y - uFloor, 0.05);
    float onFloor = floor(uRings * mix(0.55, 0.18, uP_density / 0.9)), onModel = uRings - onFloor;
    bool model = ring >= onFloor;
    float az, el;
    float azC = atan(-s.x, -s.z), win = asin(min(1.0, 1.05 / dC));
    if (model) {
        // Even steps over the model's box, from its foot nearby to its top: the far end's, if the
        // sensor looks down on it.
        float r = (ring - onFloor + 0.5) / onModel;
        float top = uTop + 0.03 - s.y;
        el = mix(-atan(hs, max(dC - 1.0, 0.25)), atan(top, top > 0.0 ? max(dC - 0.9, 0.25) : dC + 0.9), r);
        az = azC + ((ai + 0.5) / uAzimuths * 2.0 - 1.0) * win;
    } else {
        float r = 0.55 * pow(RANGE / 0.55, (ring + 0.5) / onFloor);
        el = -atan(hs, r);
        az = (ai + h11(id * 0.37)) / uAzimuths * TAU;
    }
    vec3 rd = beam(az, el);
    vec4 c = texture(uCube, rd);
    float tF = rd.y < -1e-4 && uFloorOn > 0.5 ? (uFloor - s.y) / rd.y : 1e9;
    bool hit = c.a > 0.0 && c.a < tF;
    if (hit != model || (!hit && tF > 1e8) || h11(id * 3.71 + floor(uTime * 6.0)) < 0.012) { nothing(); return; }
    float t = hit ? c.a : tF;
    vec3 n = hit ? normalize(c.xyz) : vec3(0.0, 1.0, 0.0);
    // An edge: a beam beside this one goes past the model, or meets it further off or turned away.
    float edge = 0.0;
    if (model) {
        float da = 0.011;
        for (int i = 0; i < 4; i++) {
            vec2 o = i == 0 ? vec2(da, 0.0) : i == 1 ? vec2(-da, 0.0) : i == 2 ? vec2(0.0, da) : vec2(0.0, -da);
            vec4 b = texture(uCube, beam(az + o.x, el + o.y));
            edge = max(edge, b.a <= 0.0 ? 1.0 : max(smoothstep(0.05, 0.12, b.a / c.a - 1.0),
                                                    smoothstep(0.2, 0.5, 1.0 - dot(normalize(b.xyz), n))));
        }
        // Dots on the faces, closed lines along the edges.
        if (edge < 0.3 && mod(ai, 3.0) > 0.5) { nothing(); return; }
    }
    vec3 p = s + rd * t;
    vec2 rel = p.xz - s.xz;
    float r = length(rel);
    // The music that left the sensor r / WAVE seconds ago, bass toward the model and treble behind.
    float side = abs(atan(sin(az - azC), cos(az - azC))) / PI;
    vec2 was = musicHeard(side, max(r - 0.3, 0.0) / WAVE, uP_react);
    float reach = smoothstep(RANGE, 1.2, r);
    float lift = (smoothstep(0.1, 0.9, was.r) * 0.10 + was.g * 0.09) * reach;
    p += (model ? n * 0.35 : n) * lift;
    vec4 cp = uProj * (uView * vec4(p, 1.0));
    gl_Position = cp;
    float sweep = mod(2.2 * musicClock(0.05, uP_react * 0.4), TAU);
    float fresh = exp(-mod(sweep - az, TAU) * 2.6);         // 1 where the beam has just been
    float hot = clamp(max(was.g * 1.25, smoothstep(0.45, 1.0, was.r) * 0.6) * reach, 0.0, 1.0);
    float face = model ? 0.25 + 0.75 * abs(dot(n, -rd)) : 0.42 + 0.2 * h11(id * 1.93);
    vec3 col = mix(uN6, uN10, face);
    col = mix(col, lightInk(0.5 + 0.2 * face), max(edge * 0.95, hot));
    col = mix(col, uHead, clamp(fresh * 0.8 + hot * was.g * 0.45, 0.0, 1.0));
    float a = model ? mix(0.6, 1.0, max(edge, hot)) : mix(0.72, 1.0, max(hot, fresh));
    a *= smoothstep(RANGE, RANGE * 0.35, r) * uDim * uShow;
    // The size by distance. Then the depth of field: a point out of focus grows to its circle of
    // confusion and spreads its light over it (alpha / size^2).
    float size = clamp(uPx * 5.6 / cp.w, 1.3 * uPx, 2.6 * uPx) * (1.0 + 0.3 * max(fresh, hot) + 0.15 * edge);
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
