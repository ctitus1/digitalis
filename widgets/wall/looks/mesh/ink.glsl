//! look ink
//! name "Ink"
//! about "A pen drawing: flat greys, an outline, hatching in the shade."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion none
//! cost medium
//! group print
//! param bands  int   2 5 3            "Tones"
//! param weight float 0.5 2.5 1.0      "Line weight"
//! param hatch  bool  on               "Hatching"
//! param line   enum  accent,fg accent "Outline ink"
//! param react  float 0.0 1.0 0.3      "Music"

// From the G-buffer (mesh.py): uGbuf is the view normal and the linear depth (0 where there is no
// model), uGaux the lambert, fresnel, cavity and height. Its discontinuities are the lines: a jump
// in depth is the silhouette (accent), a turn of the normal a crease (n10). The rest is flat tones
// of graphite, with hatching at 20 degrees in the darkest.
uniform float uFloor, uFloorOn;
uniform vec3 uFH0, uFH1, uFH2;      // screen -> floor homography (mesh.py floor_homography)
uniform vec2 uFoot;                 // the model's footprint, half extents in x and z

#ifdef FRAGMENT
// The floor under a pixel: its xz there; false above the horizon, or with the floor off.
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
// The drafting floor under a background pixel: grid lines (minor, major) and the model's shadow.
vec3 drafting(vec2 uv) {
    vec2 p;
    if (!floorAt(uv, p)) return vec3(0.0);
    float fade = exp(-length(p) * 0.25);
    vec2 q = p / max(uFoot * 1.1, vec2(0.05));
    return vec3(gridLine(p, 0.25) * fade, gridLine(p, 1.0) * fade, exp(-dot(q, q) * 1.8));
}
#endif


//! pass ink screen
void main() {
    vec2 uv = vUV;
    vec2 tx = 1.0 / vec2(textureSize(uGbuf, 0));
    vec4 g = texture(uGbuf, uv);
    vec4 a = texture(uGaux, uv);
    float k = musicKick(uP_react);
    vec2 o = tx * uP_weight * (1.0 + 0.8 * k);
    // Four neighbours at the line's width. A jump in depth towards any is the silhouette, drawn on
    // the near side so that 1 px stays 1 px. Opposite neighbours whose normals disagree are a
    // crease.
    vec4 e = texture(uGbuf, uv + vec2(o.x, 0.0)), w = texture(uGbuf, uv - vec2(o.x, 0.0));
    vec4 n = texture(uGbuf, uv + vec2(0.0, o.y)), s = texture(uGbuf, uv - vec2(0.0, o.y));
    float zc = g.w > 0.0 ? g.w : 1e4;
    vec4 z4 = vec4(e.w, w.w, n.w, s.w);
    z4 = mix(vec4(1e4), z4, step(vec4(1e-6), z4));
    vec4 jump = (z4 - zc) / max(zc, 1e-3);
    float far = max(max(jump.x, jump.y), max(jump.z, jump.w));
    float sil = smoothstep(0.03, 0.07, far) * step(1e-6, g.w);
    float flat_ = 1.0 - smoothstep(0.015, 0.04, max(max(abs(jump.x), abs(jump.y)), max(abs(jump.z), abs(jump.w))));
    float turn = max(1.0 - dot(e.xyz, w.xyz), 1.0 - dot(n.xyz, s.xyz));
    float crease = smoothstep(0.25, 0.55, turn) * flat_ * step(1e-6, g.w);
    vec3 col;
    if (g.w <= 0.0) {
        col = mix(uBg, uBg2, uv.y * 0.55);
        vec3 f = drafting(uv);
        col = mix(col, uN3, f.x * 0.7);
        col = mix(col, uN5, f.y * 0.6);
        col = mix(col, uBg * 0.7, f.z * 0.6);
    } else {
        // The tones: the key light and the sky's fill, in `bands` flat steps from n3 to n7. The
        // steps' edges are antialiased over a pixel.
        float hemi = 0.5 + 0.5 * (transpose(mat3(uView)) * g.xyz).y;
        float lit = clamp(0.08 + 0.72 * a.r + 0.28 * hemi, 0.0, 1.0);
        float nb = float(uP_bands);
        float x = lit * nb;
        float fw = max(fwidth(x), 1e-3);
        float st = floor(x) + smoothstep(0.5 - fw, 0.5 + fw, fract(x) - 0.5 + 0.5) * 0.0;
        st = min(floor(x - 0.5 * fw) + smoothstep(-fw, fw, fract(x) - 1.0 + 0.5 * fw), nb - 1.0);
        float t = clamp(st / max(nb - 1.0, 1.0), 0.0, 1.0);
        col = t < 0.5 ? mix(uN3, uN5, t * 2.0) : mix(uN5, uN7, t * 2.0 - 1.0);
        if (uP_hatch > 0.5 && t < 0.01) {
            // Hatching at 20 degrees, a line every 4 logical px, fixed to the screen.
            vec2 p = slant(gl_FragCoord.xy / uPx);
            float d = abs(fract(p.y / 4.0) - 0.5) * 4.0 * uPx;
            col = mix(col, uN5, line1(d - 0.5) * 0.7);
        }
    }
    vec3 ink = uP_line < 0.5 ? uHead : uFg;
    col = mix(col, uN10, crease * 0.8);
    col = mix(col, ink, sil);
    outColor = vec4(finish(col), 1.0);
}
