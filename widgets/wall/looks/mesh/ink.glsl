//! look ink
//! name "Ink"
//! about "A pen drawing: flat greys, an outline, hatching in the shade."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion none
//! cost medium
//! group print
//! use stage
//! param bands  int   2 5 3            "Tones"
//! param weight float 0.5 2.5 1.0      "Line weight"
//! param hatch  bool  on               "Hatching"
//! param line   enum  accent,fg accent "Outline ink"
//! param react  float 0.0 1.0 0.3      "Music"

// From the G-buffer (mesh.py): uGbuf is the view normal and the linear depth (0 where there is no
// model), uGaux the lambert, fresnel, cavity and height. Its discontinuities are the lines: a jump
// in depth is the silhouette (accent), a turn of the normal a crease (n10). The rest is flat tones
// of graphite, and the shade is hatched.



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
        col = mix(stage(uv, uP_react), uP_line < 0.5 ? uAcc : uFg, fringe(uv));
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
        t *= t;
        col = t < 0.5 ? mix(uBg * 0.8, uN3, t * 2.0) : mix(uN3, uN4, t * 2.0 - 1.0);
        if (uP_hatch > 0.5) {
            // Strokes at 20 degrees, a line every 6 logical px, fixed to the screen. Each darker tone
            // has more of them, and the darkest a second set across. The line gets thinner toward the
            // light. What plays goes up the model in them.
            vec2 p = slant(gl_FragCoord.xy / uPx) / 6.0;
            vec2 d = abs(fract(p) - 0.5) * 6.0 * uPx;
            float dark = 1.0 - lit, wide = 1.1 * uPx * smoothstep(0.3, 0.95, dark);
            float one = clamp(wide + 0.5 - d.y, 0.0, 1.0) * smoothstep(0.3, 0.42, dark);
            float two = clamp(wide + 0.5 - d.x, 0.0, 1.0) * smoothstep(0.62, 0.74, dark);
            vec2 was = musicHeard(0.0, a.a * (uTop - uFloor) / WAVE, uP_react);
            col = mix(col, mix(uN7, uAcc, clamp(was.g * 1.3, 0.0, 1.0)), max(one, two) * (0.75 + 0.25 * was.g));
        }
    }
    vec3 ink = uP_line < 0.5 ? mix(uAcc, uHead, k) : uFg;
    col = mix(col, uN9, crease * 0.75);
    col = mix(col, ink, sil);
    outColor = vec4(finish(col), 1.0);
}
