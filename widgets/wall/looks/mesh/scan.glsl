//! look scan
//! name "Scan"
//! about "The model as a LiDAR sees it, with gaps where the beams can't reach."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost heavy
//! group points
//! param orbit   float 0.0 1.0 0.35   "Sensor orbit"
//! param rings   enum  32,64,128 128  "Beams"
//! param density float 0.0 0.9 0.55   "Beam focus"
//! param react   float 0.0 1.0 0.6    "Music"

// mesh.py draws LOD1 into a cube map from the sensor (normal and distance), only when the sensor or
// the model has moved. A point of `returns` is a beam, a ring (elevation) and an azimuth: it hits
// the model in that cube, or else the floor. `density` is the share of a ring's beams that go to
// the model's window of azimuths. Music: the sweep follows the bass (musicClock), a kick rings out
// from the sensor, and the returns lift by the band at their bearing.
uniform float uFloor, uTop, uFloorOn, uRings, uAzimuths, uPostW;
uniform vec3 uFH0, uFH1, uFH2;
uniform vec4 uPost;                 // the sensor's post on screen: top uv, foot uv (mesh.py)
uniform vec2 uFoot;

const float RANGE = 4.6;            // the sensor's reach (R): its returns fade out toward it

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
    vec3 col = mix(uBg, uBg2, uv.y * 0.6);
    vec2 p;
    if (floorAt(uv, p)) {
        float fade = exp(-length(p) * 0.2);
        col = mix(col, uN4, gridLine(p, 0.25) * 0.4 * fade);
        col = mix(col, uN6, gridLine(p, 1.0) * 0.6 * fade);
        // Range rings around the sensor, every R/2 (the city's are every 10 m).
        float r = length(p - uSensor.xz);
        float rw = max(fwidth(r), 1e-4);
        float ring = 1.0 - clamp(abs(fract(r / 0.5 - 0.5) - 0.5) * 0.5 / rw, 0.0, 1.0);
        col = mix(col, uN6, ring * step(r, RANGE) * 0.35 * fade);
    }
    // The post and the sensor's puck on it: 1 px lines, and a small n9 block with an accent tick.
    if (uPostW > 0.5) {
        vec2 f = gl_FragCoord.xy, top = uPost.xy * uScreen, foot = uPost.zw * uScreen;
        col = mix(col, uN7, line1(segment(f, top, foot) - 0.5 * uPx));
        vec2 d = abs(f - top - vec2(0.0, 2.0 * uPx)) - vec2(5.0, 3.0) * uPx;
        float puck = 1.0 - clamp(max(d.x, d.y) + 0.5, 0.0, 1.0);
        col = mix(col, uN9, puck);
        col = mix(col, uHead, puck * step(abs(f.y - top.y - 3.0 * uPx), 0.6 * uPx) * step(abs(f.x - top.x), 2.0 * uPx));
    }
    outColor = vec4(finish(col), 1.0);
}

//! pass returns screen sensor blend=over
//! vertex
out vec4 vCol;
void main() {
    float id = float(gl_VertexID);
    float ring = floor(id / uAzimuths), ai = id - ring * uAzimuths;
    vec3 s = uSensor;
    // The model's window as the sensor sees it: its bearing and half-width, for the unit sphere.
    vec2 toC = -s.xz;
    float dC = max(length(toC), 1.05);
    float azC = atan(toC.x, toC.y);
    float win = asin(min(1.0, 1.08 / dC));
    float u = (ai + h11(id * 0.37)) / uAzimuths;
    float focus = uP_density;
    float az = u < focus ? azC + (u / max(focus, 1e-3) * 2.0 - 1.0) * win
                         : azC + win + (u - focus) / (1.0 - focus) * (TAU - 2.0 * win);
    // Elevations: from the floor a little way out to over the model's top. They are denser towards
    // the top, where the model is.
    float hs = max(s.y - uFloor, 0.05);
    float lo = -atan(hs, 0.5 * dC);
    float hi = atan(uTop + 0.08 - s.y, max(dC - 1.0, 0.2));
    float r = ring / max(uRings - 1.0, 1.0);
    float el = mix(lo, hi, 1.0 - pow(1.0 - r, 1.7));
    vec3 rd = vec3(sin(az) * cos(el), sin(el), cos(az) * cos(el));
    // The first return: the model (the cube), or else the floor.
    vec4 c = texture(uCube, rd);
    float tF = rd.y < -1e-4 && uFloorOn > 0.5 ? (uFloor - s.y) / rd.y : 1e9;
    float t;
    vec3 n;
    float I;
    bool model = c.a > 0.0 && c.a < tF;
    if (model) { t = c.a; n = normalize(c.xyz); I = 0.25 + 0.75 * abs(dot(n, -rd)); }
    else { t = tF; n = vec3(0.0, 1.0, 0.0); I = 0.3 + 0.1 * h11(id * 1.37); }
    if (t > RANGE || h11(id * 3.71 + floor(uTime * 10.0)) < 0.025) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; vCol = vec4(0.0); return;
    }
    vec3 p = s + rd * (t + (h11(id * 5.3) - 0.5) * 0.004);
    float sweep = mod(2.2 * musicClock(0.05, uP_react * 0.4), TAU);
    float age = mod(sweep - az, TAU) / TAU;                // 0 = just swept
    float fresh = exp(-age * 7.0);
    // Music: the returns rise with the spectrum at their bearing from the sensor, bass ahead.
    vec2 rel = p.xz - s.xz;
    float v = musicLevel(abs(atan(rel.x, rel.y)) / PI, uP_react, 0.0);
    p += n * v * (model ? 0.05 : 0.1);
    float lift = min(musicRing(length(rel), 2.4, 0.18, 1.6, uP_react), 1.0);
    vec4 cp = uProj * (uView * vec4(p, 1.0));
    gl_Position = cp;
    float x = clamp(I * (1.0 - 0.25 * t / RANGE) + 0.3 * v, 0.0, 1.0);
    vec3 col = cmap(x);
    // The mode's hue through the cloud, as in the city: its greys alone hardly change with the
    // mode.
    vec3 LUM = vec3(0.2126, 0.7152, 0.0722);
    col = mix(col, uCmap[11] * (dot(col, LUM) / max(dot(uCmap[11], LUM), 1e-3)), 0.28);
    col = mix(col, uCmap[11], lift * 0.85);
    float fade = smoothstep(RANGE, RANGE * 0.55, t);
    float a = (0.82 + 0.18 * fresh) * fade * uDim * uShow;
    // The size by distance, by the city's rule in R. Then the depth of field: a point out of focus
    // grows to its circle of confusion and spreads its light over it (alpha / size^2).
    float size = clamp(uPx * 5.2 / cp.w, 1.1 * uPx, 3.0 * uPx) * (1.0 + 0.4 * fresh) * (1.0 + 0.4 * lift);
    if (uFocus.y > 0.0) {
        float coc = uFocus.y * abs(1.0 - uFocus.x / cp.w) * uScreen.y;
        float big = max(size, min(coc, 40.0 * uPx));
        a *= (size * size) / (big * big);
        size = big;
    }
    vCol = vec4(col * (0.85 + 0.3 * fresh + 0.3 * lift) * a, a);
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
