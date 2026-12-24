//! look aura
//! name "Aura"
//! about "Rings in the shape of the model, spreading out from it."
//! sources mesh
//! needs gbuffer
//! scale 0.75
//! motion always
//! cost medium
//! group lines
//! param spacing float 10.0 60.0 26.0 "Ring spacing"
//! param reach   float 0.1 1.0 0.5    "Reach"
//! param speed   float 0.0 2.0 0.6    "Speed"
//! param react   float 0.0 1.0 0.7    "Music"

// The distance to the model's outline, by jump flooding on a 512 x 320 grid. Every cell inside the
// model is a seed. Eight passes, in steps of 128, 64 ... 1 cells, let each cell find the nearest
// one; seven would end the field 127 cells out. The screen pass measures to that seed itself, so
// the rings are round at any size. Music: ring n has band n, bass next to the model, and a kick is
// a bright ring that crosses the field.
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
    vec2 uv = gl_FragCoord.xy / uRes;
    outColor = texture(uGbuf, uv).w > 0.0 ? vec4(uv, 1.0, 1.0) : vec4(0.0);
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
    float x = d / uP_spacing - uTime * 0.25 * uP_speed * uShow;
    float w = max(fwidth(d / uP_spacing), 1e-4);
    if (g.w > 0.0) {
        vec4 a = texture(uGaux, uv);
        float lit = 0.15 + 0.85 * a.r;
        col = mix(uBg2, uN6, lit * lit);
        col = mix(col, uAcc, pow(a.g, 3.0) * 0.9);                      // its outline: the fresnel edge
    } else {
        col = mix(uBg, uBg2, uv.y * 0.5);
        vec2 p;
        if (floorAt(uv, p)) {
            float fade = exp(-length(p) * 0.3);
            col = mix(col, uN3, gridLine(p, 0.25) * 0.45 * fade);
        }
        if (s.z > 0.5) {
            float ring = 1.0 - clamp((0.5 - abs(fract(x) - 0.5)) / w, 0.0, 1.0);
            float n = floor(x + uTime * 0.25 * uP_speed * uShow);       // which ring, counted from the model
            float far = uP_reach * 0.6 * uScreen.y / uPx;
            float fade = smoothstep(far, far * 0.15, d);
            float lv = musicLevel(clamp(d / far, 0.0, 1.0), uP_react, 0.25) * 1.3 + 0.12;
            vec3 ink = mix(uA7, uAcc, clamp(lv, 0.0, 1.0));
            // Every fourth ring is a step stronger, like a map's index contours.
            float index = 0.65 + 0.35 * step(mod(n, 4.0), 0.5);
            col = mix(col, ink, ring * fade * index * clamp(0.4 + lv, 0.0, 1.0));
            // A kick's ring crossing the field.
            float kr = 0.0;
            for (int k = 0; k < 4; k++) {
                vec2 kk = musicKickAt(k, uP_react);
                kr = max(kr, clamp(1.5 - abs(d - kk.x * far * 1.4) * uPx, 0.0, 1.0) * kk.y * exp(-kk.x * 2.0));
            }
            col = mix(col, uHead, kr * fade);
        }
    }
    outColor = vec4(finish(col), 1.0);
}
