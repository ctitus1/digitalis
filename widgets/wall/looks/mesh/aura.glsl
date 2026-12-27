//! look aura
//! name "Aura"
//! about "Rings in the shape of the model, spreading out from it."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion always
//! cost medium
//! group lines
//! use stage
//! param spacing float 10.0 60.0 26.0 "Ring spacing"
//! param reach   float 0.1 1.0 0.5    "Reach"
//! param speed   float 0.0 2.0 0.6    "Speed"
//! param react   float 0.0 1.0 0.7    "Music"

// The distance to the model's outline, by jump flooding on a 512 x 320 grid. Every cell that the
// model covers is a seed, placed on the outline itself where that crosses the cell. Eight passes,
// in steps of 128, 64 ... 1 cells, let each cell find the nearest one; seven would end the field
// 127 cells out. The screen pass measures to that seed itself, so the rings are round at any size.
// Music: what plays leaves the model and lights each ring as it passes, bass on the side toward
// the floor. A kick is a bright ring that crosses the field.

#ifdef FRAGMENT
// A step of the flood: the nearest of the seeds that this cell and its eight neighbours `step`
// cells away know. A cell holds its seed's uv in xy, and 1 in z once it has one.
vec4 flood(sampler2D from, float stepCells) {
    vec2 uv = gl_FragCoord.xy / uRes;
    vec2 asp = vec2(uRes.x / uRes.y, 1.0);
    vec4 best = vec4(0.0);
    float bd = 1e9;
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec4 s = texture(from, uv + vec2(float(i), float(j)) * stepCells / uRes);
            if (s.z < 0.5) continue;
            vec2 v = (s.xy - uv) * asp;
            float d = dot(v, v);
            if (d < bd) { bd = d; best = s; }
        }
    }
    return best;
}
#endif

//! pass seed 512x320 float
void main() {
    // 4 x 4 looks into the cell: how much of it the model covers, and on which side. A seed in the
    // middle of every cell would put the outline on a staircase, and each ring would have its steps.
    vec2 side = vec2(0.0);
    float n = 0.0;
    for (int j = 0; j < 4; j++) {
        for (int i = 0; i < 4; i++) {
            vec2 o = (vec2(float(i), float(j)) + 0.5) / 4.0 - 0.5;
            float on = step(1e-6, texture(uGbuf, (gl_FragCoord.xy + o) / uRes).w);
            side += o * on;
            n += on;
        }
    }
    float far = length(side);
    vec2 to = far > 1e-4 ? -side / far * (n / 16.0 - 0.5) : vec2(0.0);
    outColor = n > 0.0 ? vec4((gl_FragCoord.xy + to) / uRes, 1.0, 1.0) : vec4(0.0);
}
//! pass j128 512x320 float
void main() { outColor = flood(uPass_seed, 128.0); }
//! pass j64 512x320 float
void main() { outColor = flood(uPass_j128, 64.0); }
//! pass j32 512x320 float
void main() { outColor = flood(uPass_j64, 32.0); }
//! pass j16 512x320 float
void main() { outColor = flood(uPass_j32, 16.0); }
//! pass j8 512x320 float
void main() { outColor = flood(uPass_j16, 8.0); }
//! pass j4 512x320 float
void main() { outColor = flood(uPass_j8, 4.0); }
//! pass j2 512x320 float
void main() { outColor = flood(uPass_j4, 2.0); }
//! pass j1 512x320 float
void main() { outColor = flood(uPass_j2, 1.0); }

//! pass show screen
void main() {
    vec2 uv = vUV;
    vec4 g = texture(uGbuf, uv);
    vec3 col;
    // The distance and the rings' width are worked out before any branch. A derivative inside one
    // is undefined where the 2 x 2 quad lies across the model's edge.
    vec4 s = texelFetch(uPass_j1, ivec2(uv * vec2(512.0, 320.0)), 0);
    float d = length((s.xy - uv) * uScreen) / uPx;                      // logical px to the outline
    float x = d / uP_spacing - 0.25 * uR_speed * uShow;
    float w = max(fwidth(d / uP_spacing), 1e-4);
    if (g.w > 0.0) {
        vec4 a = texture(uGaux, uv);
        float lit = 0.15 + 0.85 * a.r;
        vec2 o = outline(uv, g, 22.0 * uPx);
        col = mix(uBg * 0.8, uN5, lit * lit);
        col = mix(col, mix(uA7, uAcc, o.y), o.y * (0.75 + 0.25 * musicKick(uP_react)));    // lit by its own rings
        col = mix(col, uAcc, o.x);
    } else {
        col = mix(mix(uBg, uBg2, uv.y * 0.5), uAcc, fringe(uv));
        vec2 p;
        if (floorAt(uv, p)) {
            float fade = exp(-length(p) * 0.3);
            col = mix(col, uN4, gridLine(p, 1.0) * 0.4 * fade);
        }
        if (s.z > 0.5) {
            float ring = 1.0 - clamp((0.5 - abs(fract(x) - 0.5)) / w - 0.25 * uPx, 0.0, 1.0);
            float n = floor(x + 0.25 * uR_speed * uShow);       // which ring, counted from the model
            float far = uP_reach * 0.6 * uScreen.y / uPx;
            float fade = smoothstep(far, far * 0.15, d);
            float m = music(uP_react), way = abs(atan(uv.x - s.x, s.y - uv.y)) / PI;
            vec2 was = musicHeard(way, d / far * 0.9, uP_react);
            float lv = mix(0.45, 0.15 + smoothstep(0.2, 0.95, was.r), m);
            vec3 ink = lightInk(0.75 * lv + 0.2 * was.g);
            // Every fourth ring is a step stronger, like a map's index contours.
            float index = 0.65 + 0.35 * step(mod(n, 4.0), 0.5);
            col = mix(col, ink, ring * fade * index * clamp(0.55 + lv, 0.0, 1.0));
            // A kick's ring crossing the field.
            float kr = 0.0;
            for (int k = 0; k < 4; k++) {
                vec2 kk = musicKickAt(k, uP_react);
                kr = max(kr, (clamp(2.0 - abs(d - kk.x * far * 1.1) * uPx, 0.0, 1.0) + 0.3 * smoothstep(60.0, 0.0, kk.x * far * 1.1 - d) * step(d, kk.x * far * 1.1)) * kk.y * exp(-kk.x * 2.0));
            }
            col = mix(col, lightInk(0.4 + 0.6 * kr), min(kr, 1.0) * fade);
        }
    }
    outColor = vec4(finish(col), 1.0);
}
