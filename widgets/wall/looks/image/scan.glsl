//! look scan
//! name "Scan"
//! about "The picture as a laser scan, with the bright parts standing out towards you."
//! sources feed
//! needs image
//! scale 0.2
//! motion always
//! cost medium
//! group points
//! use tone
//! param relief   float 0.0 1.0 0.5  "Relief"
//! param density  float 0.25 1.0 1.0 "Point density"
//! param parallax float 0.0 1.0 0.5  "Camera sway"
//! param react    float 0.0 1.0 0.5  "Music"

// 480 x 240 returns on the clip's own rectangle. Each stands out towards the viewer by the
// picture's lightness, which also gives its colour. They are drawn as the LiDAR scene's round
// sprites, nearer ones larger. The eye sways a little; the picture's plane holds still and only the
// relief shifts, as through a window. Music: the spectrum lifts the columns, bass at the left, and
// a kick sends out a ring of lift.

const float GW = 480.0, GH = 240.0;
const float EYE = 3.0;                  // the eye's distance from the picture, in half screen heights
float screenAspect() { return uScreen.x / max(uScreen.y, 1.0); }
float depthRange() { return uP_relief * 0.9 * (1.0 + 0.06 * sin(uTime * 0.21)); }
vec2 eyeAt() {                          // where the eye is, off the screen's axis
    float k = uP_parallax * uShow;
    return vec2(0.62 * sin(uTime * 0.19), 0.3 * sin(uTime * 0.38 + 0.6)) * k;
}
// A point seen through the screen's window. In plane units: y -1..1 up the screen, z towards the
// viewer.
vec2 project(vec3 p) {
    vec2 e = eyeAt();
    vec2 s = e + (p.xy - e) * EYE / (EYE - p.z);
    return s / vec2(screenAspect(), 1.0);
}

//! pass ground screen
//! vertex
// The eye and the back plane are the same for all pixels. So they are worked out at the three
// corners of the screen's triangle and passed on flat.
out vec2 vUV;
flat out vec3 vEyeZb;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
    vEyeZb = vec3(eyeAt(), -0.35 * depthRange());
}
//! fragment
in vec2 vUV;
flat in vec3 vEyeZb;
// Grid lines `spacing` apart, 1 px wide; w is a screen pixel's length on the plane.
float gridLine(vec2 g, float spacing, float w) {
    vec2 a = abs(fract(g / spacing - 0.5) - 0.5) * spacing / w;
    return 1.0 - clamp(min(a.x, a.y), 0.0, 1.0);
}
void main() {
    vec2 ndc = vUV * 2.0 - 1.0;
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6);
    // A grid on the back plane, where black falls to. The plane faces the screen, so a pixel has
    // the same length everywhere on it.
    float k = (EYE - vEyeZb.z) / EYE;
    vec2 p = vEyeZb.xy + (ndc * vec2(screenAspect(), 1.0) - vEyeZb.xy) * k;
    float w = 2.0 * k / uScreen.y;
    col = mix(col, uN3, gridLine(p, 0.125, w) * 0.55);
    col = mix(col, uN4, gridLine(p, 0.5, w) * 0.7);
    outColor = vec4(finish(col), 1.0);
}

//! pass points screen points 115200 blend=over
//! vertex
out vec4 vCol;
flat out vec2 vDot;
void main() {
    float id = float(gl_VertexID);
    float gx = mod(id, GW), gy = floor(id / GW);
    // A return's place jitters within its cell, less across the rows, so that they look like scan
    // lines.
    vec2 uv = (vec2(gx, gy) + 0.5 + (h22(vec2(gx, gy)) - 0.5) * vec2(0.8, 0.4)) / vec2(GW, GH);
    if (h11(id * 0.618) > uP_density) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; vCol = vec4(0.0); vDot = vec2(1.0); return; }
    float l = srcLod(uv, 0.0).a;
    // The picture's rectangle on the screen (all of it, or its panel), slightly too large: the
    // parts that fall back move towards the eye's axis and would show the edge.
    vec2 at = mix(uPanel.xy, uPanel.zw, uv) * 2.0 - 1.0;
    float zr = depthRange();
    float over = 1.0 + 0.35 * zr / EYE + 0.02;
    vec3 p = vec3(at * vec2(screenAspect(), 1.0) * over, 0.0);
    float lift = l - 0.35;
    lift += musicLevel(uv.x, uP_react, 0.0) * 0.2;
    lift += musicRing(length(p.xy), 1.6, 0.18, 2.5, uP_react) * 0.22;
    p.z = lift * zr;
    float near = EYE / (EYE - p.z);
    gl_Position = vec4(project(p), 0.0, 1.0);
    // Bright returns are larger as well as nearer: they close up into a surface, and dark ones thin
    // out.
    vDot = roundPoint(clamp(mix(2.0, 3.7, l) * uPx * near * near, 1.2, 5.5 * uPx));
    gl_PointSize = pointSize(vDot);
    // A laser line goes down the picture every six seconds. What it has just passed is bright and cools.
    float since = fract(uTime / 6.0 - (1.0 - uv.y) * 0.8) * 6.0;
    // The line's front is soft over a few rows. A hard one is an edge across the whole picture.
    float hot = exp(-since * 1.6) * smoothstep(0.0, 0.5, since) * uShow;
    float x = deepen(l);
    vCol = vec4(mix(slate(0.10 + x), tone(0.32 + 0.62 * x + 0.3 * hot), smoothstep(0.02, 0.2, x * (1.0 + 1.2 * hot))),
                clamp(0.4 + 0.8 * x + (0.1 + x) * hot, 0.0, 1.0) * uShow);
}
//! fragment
in vec4 vCol;
flat in vec2 vDot;
void main() {
    float a = vCol.a * pointCover(vDot) * uDim;
    outColor = vec4(vCol.rgb * a, a);
}
