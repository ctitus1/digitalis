//! look spectra
//! name "Spectra"
//! about "The model sliced into rings that swell with the music, bass at the bottom."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost medium
//! group points
//! use stage
//! param points float 30000 300000 110000 "Points"
//! param slices int   12 80 40            "Slices"
//! param swell  float 0.0 1.0 0.5         "Swell"
//! param react  float 0.0 1.0 0.9         "Music"

// The surface samples, each moved along the surface to the nearest of `slices` levels of the model:
// a stack of crisp outlines, like the slices of a 3D print. The levels lean by a few degrees, so
// that a flat top is sliced too. A slice is pushed out from the model's axis and lit by a level. In
// silence that is a slow travelling wave. Music: it is the band at the slice's height, bass at the
// floor, and what a slice does runs on round the model. A kick climbs the stack.

//! pass bg screen clear
void main() { outColor = vec4(finish(stage(vUV, uP_react)), 1.0); }

//! pass rings screen samples blend=over
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec4 vCol;
const vec3 UP = vec3(0.14, 0.98, 0.14);
void main() {
    vec3 n = octDecode(aNrm), p = aPos;
    float span = max(uTop - uFloor, 0.25);
    float x = (dot(p, UP) - uFloor) / span * uP_slices, off = x - floor(x) - 0.5;
    p += ontoLine(n, UP * uP_slices / span, off, 0.12);
    float sl = clamp((floor(x) + 0.5) / uP_slices, 0.0, 1.0);          // its slice, 0..1 up the model
    float calm = 0.5 + 0.5 * sin(sl * 9.0 - uTime * 1.1);
    calm *= calm;
    float round_ = abs(atan(p.x, p.z)) / PI;                           // 0 one side .. 1 the other
    float now = smoothstep(0.3, 1.0, musicLevel(sl, uP_react, 0.0));
    vec2 was = musicHeard(sl, round_ * 0.35, uP_react), low = musicHeard(0.0, sl * span / WAVE, uP_react);
    float m = music(uP_react);
    float lv = max(calm * 0.6 * (1.0 - 0.7 * m), 0.55 * now + 0.55 * smoothstep(0.15, 0.95, was.r) * m);
    lv = clamp(lv + low.g * 0.35, 0.0, 1.2);
    p.xz *= 1.0 + uP_swell * 0.6 * lv * uShow;
    vec4 v = uView * vec4(p, 1.0), cp = uProj * v;
    gl_Position = cp;
    float front = smoothstep(-0.25, 0.3, dot(mat3(uView) * n, normalize(-v.xyz)));
    vec3 col = mix(uN6, uN10, front);
    col = mix(col, lightInk(0.2 + 0.7 * lv + 0.5 * low.g), smoothstep(0.08, 0.45, lv));
    float a = mix(0.22, 0.95, front) * uDim;
    gl_PointSize = clamp(uPx * 4.0 / cp.w, 1.1 * uPx, 2.3 * uPx) * (0.95 + 0.4 * lv);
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
