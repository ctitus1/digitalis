//! look spectra
//! name "Spectra"
//! about "The model sliced into rings that swell with the music, bass at the bottom."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost medium
//! group points
//! param points float 30000 300000 110000 "Points"
//! param slices int   12 80 40            "Slices"
//! param swell  float 0.0 1.0 0.5         "Swell"
//! param react  float 0.0 1.0 0.9         "Music"

// The surface samples, each moved to the nearest of `slices` levels of the model's height: a stack
// of outlines, like the slices of a 3D print. A slice is pushed out from the model's axis and lit
// by a level. In silence that is a slow travelling wave. Music: it is the band at the slice's
// height, bass at the floor. A kick lifts every slice a little and lights the loudest. The parts
// behind the model are fainter.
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
        // Range rings on the floor, as under the LiDAR.
        float r = length(p), rw = max(fwidth(r), 1e-4);
        float ring = 1.0 - clamp(abs(fract(r / 0.5 - 0.5) - 0.5) * 0.5 / rw, 0.0, 1.0);
        col = mix(col, uN5, ring * 0.4 * fade * (1.0 - smoothstep(0.03, 0.2, rw)));
    }
    outColor = vec4(finish(col), 1.0);
}

//! pass rings screen samples blend=over
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec4 vCol;
void main() {
    vec3 n = octDecode(aNrm), p = aPos;
    float span = max(uTop - uFloor, 1e-3);
    float h = clamp((p.y - uFloor) / span, 0.0, 1.0);
    float sl = (floor(h * uP_slices) + 0.5) / uP_slices;       // its slice, 0..1 up the model
    float calm = 0.5 + 0.5 * sin(sl * 9.0 - uTime * 1.1);
    float lv = musicLevel(sl, uP_react, 0.12 + 0.4 * calm * calm);
    float k = musicKick(uP_react);
    p.y = uFloor + sl * span + k * 0.012 * span;
    p.xz *= 1.0 + uP_swell * (0.55 * lv + 0.06 * k) * uShow;
    vec4 v = uView * vec4(p, 1.0);
    vec4 cp = uProj * v;
    gl_Position = cp;
    vec3 nv = mat3(uView) * n;
    float facing = dot(nv, normalize(-v.xyz));
    float front = smoothstep(-0.3, 0.3, facing);
    vec3 col = cmap(0.36 + 0.6 * lv);
    col = mix(col, uHead, clamp((lv - 0.75) * 2.0 + k * lv, 0.0, 1.0));
    float a = (0.45 + 0.55 * front) * (0.78 + 0.22 * lv) * uDim;
    gl_PointSize = clamp(uPx * 4.2 / cp.w, 1.1 * uPx, 2.6 * uPx) * (0.9 + 0.5 * lv);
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
