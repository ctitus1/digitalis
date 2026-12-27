//! look fluid
//! name "Fluid"
//! about "The picture as ink in water, stirred by whatever moves in it."
//! sources feed mesh
//! needs image
//! scale 0.5
//! history 2 0.25
//! motion always
//! cost heavy
//! group flow
//! use tone
//! param hold   float 0.0 1.0 0.25 "Hold"
//! param stir   float 0.0 2.0 1.0 "Stir"
//! param react  float 0.0 1.0 0.6 "Music"

// Stable fluids on a 256 x 160 grid. The velocity field carries itself along (semi-Lagrangian) and
// is pushed by the clip's motion, a slow stir and the music. The pressure that cancels its
// divergence takes six Jacobi steps from the last frame's answer. The picture is dye at half size:
// it is carried along, and a little of the new frame comes in (`hold`). Music: twenty plumes rise
// from the bottom edge with their bands, and a kick throws two vortices from the centre.

const vec2 GRID = vec2(256.0, 160.0);
#ifdef FRAGMENT
vec2 curl(vec2 p, float t) {            // a divergence-free wander
    float e = 0.07;
    float a = vnoise(p + vec2(0.0, e) + t), b = vnoise(p - vec2(0.0, e) + t);
    float c = vnoise(p + vec2(e, 0.0) + t), d = vnoise(p - vec2(e, 0.0) + t);
    return vec2(a - b, d - c) / (2.0 * e);
}
vec4 jacobi(sampler2D p, sampler2D dv) {
    vec2 px = 1.0 / GRID, uv = gl_FragCoord.xy * px;
    float s = texture(p, uv + vec2(px.x, 0.0)).r + texture(p, uv - vec2(px.x, 0.0)).r
            + texture(p, uv + vec2(0.0, px.y)).r + texture(p, uv - vec2(0.0, px.y)).r;
    return vec4((s - texture(dv, uv).r) * 0.25, 0.0, 0.0, 1.0);
}
#endif

//! pass vel 256x160 float
void main() {
    vec2 px = 1.0 / GRID, uv = gl_FragCoord.xy * px;
    vec2 v = texture(uPass_proj, uv).xy;                     // last frame's, divergence-free
    // Speeds are in cells a 60th of a second. What pushes all the time counts for as long as the frame.
    float f = frames60();
    v = texture(uPass_proj, uv - v * f * px).xy * perFrame(0.992);   // carried along itself
    // The clip's motion: the change in lightness over its gradient, as in MOSH.
    float lod = srcLodFor(uScreen.x / GRID.x);
    vec2 t = 1.5 * px;
    float now = srcLod(uv, lod).a, was = past(uv, 1.0).a;
    vec2 g = vec2(srcLod(uv + vec2(t.x, 0.0), lod).a - srcLod(uv - vec2(t.x, 0.0), lod).a,
                  srcLod(uv + vec2(0.0, t.y), lod).a - srcLod(uv - vec2(0.0, t.y), lod).a);
    vec2 push = -(now - was) * g / (dot(g, g) + 0.004) * uNewFrame;
    v += clamp(push, -3.0, 3.0) * 0.5 * uP_stir;
    // The slow stir, so that it never rests.
    v += curl(uv * vec2(3.2, 2.0), uTime * 0.07) * 0.012 * uP_stir * uShow * f;
    // The music: plumes from the bottom edge, bass at the left, and a pair of vortices for a kick.
    float x = uv.x * 20.0, col = fract(x) - 0.5;
    v.y += musicLevel((floor(x) + 0.5) / 20.0, uP_react, 0.0) * exp(-col * col * 18.0) * exp(-uv.y * 5.0) * 0.9 * f;
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        float age = kk.x, amp = kk.y * exp(-age * 6.0);
        float side = mod(float(k), 2.0) * 2.0 - 1.0;
        vec2 c = vec2(0.5 + side * (0.12 + 0.2 * age), 0.42);
        vec2 d = (uv - c) * vec2(GRID.x / GRID.y, 1.0);
        v += vec2(-d.y, d.x) * side * amp * 5.0 * exp(-dot(d, d) * 60.0) * f;
    }
    // The walls.
    v *= smoothstep(0.0, 2.5, min(min(gl_FragCoord.x, GRID.x - gl_FragCoord.x), min(gl_FragCoord.y, GRID.y - gl_FragCoord.y)));
    outColor = vec4(clamp(v, -8.0, 8.0), 0.0, 1.0);
}

//! pass dv 256x160 float
void main() {
    vec2 px = 1.0 / GRID, uv = gl_FragCoord.xy * px;
    float d = texture(uPass_vel, uv + vec2(px.x, 0.0)).x - texture(uPass_vel, uv - vec2(px.x, 0.0)).x
            + texture(uPass_vel, uv + vec2(0.0, px.y)).y - texture(uPass_vel, uv - vec2(0.0, px.y)).y;
    outColor = vec4(0.5 * d, 0.0, 0.0, 1.0);
}

//! pass p1 256x160 float
void main() { outColor = jacobi(uPass_p6, uPass_dv); }
//! pass p2 256x160 float
void main() { outColor = jacobi(uPass_p1, uPass_dv); }
//! pass p3 256x160 float
void main() { outColor = jacobi(uPass_p2, uPass_dv); }
//! pass p4 256x160 float
void main() { outColor = jacobi(uPass_p3, uPass_dv); }
//! pass p5 256x160 float
void main() { outColor = jacobi(uPass_p4, uPass_dv); }
//! pass p6 256x160 float
void main() { outColor = jacobi(uPass_p5, uPass_dv); }

//! pass proj 256x160 float
void main() {
    vec2 px = 1.0 / GRID, uv = gl_FragCoord.xy * px;
    vec2 gp = vec2(texture(uPass_p6, uv + vec2(px.x, 0.0)).r - texture(uPass_p6, uv - vec2(px.x, 0.0)).r,
                   texture(uPass_p6, uv + vec2(0.0, px.y)).r - texture(uPass_p6, uv - vec2(0.0, px.y)).r);
    vec2 v = texture(uPass_vel, uv).xy - 0.5 * gp;
    outColor = vec4(v, length(v), 1.0);
}

//! pass dye feedback
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    vec3 v = texture(uPass_proj, uv).xyz;
    vec4 was = texture(uPrev, uv - v.xy * frames60() / GRID);
    vec4 fresh = src(uv);
    // How much of the new frame comes in, more where the water is still. It falls from a half to
    // 1.2 % in equal ratios, so that the slider changes how long the ink holds in even steps.
    float inlet = 0.5 * pow(0.024, uP_hold) * (1.0 - 0.7 * smoothstep(0.05, 0.6, v.z));
    inlet = 1.0 - perFrame(1.0 - inlet);                     // (as much a second at any frame rate)
    float first = 1.0 - step(0.5, was.b);                    // (.b marks a texture drawn before)
    float l = mix(was.r, fresh.a, max(inlet, first));
    // .g: how far the ink was carried since it came in.
    float far = mix(min(was.g + v.z * 0.02 * frames60(), 1.0), 0.0, max(inlet * 2.0, first));
    outColor = vec4(l, far, 1.0, 1.0);
}

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    vec4 d = texture(uPass_dye, uv);
    float sp = texture(uPass_proj, uv).z;
    float moved = clamp(d.g * 1.6 + smoothstep(0.1, 1.2, sp) * 0.5, 0.0, 1.0);
    // The ink has a surface: lit from the upper left, it shows every fold.
    vec2 t = 1.5 / uSrcSize;
    vec2 g = vec2(texture(uPass_dye, uv + vec2(t.x, 0.0)).r, texture(uPass_dye, uv + vec2(0.0, t.y)).r) - d.r;
    float lit = clamp(dot(g, vec2(-1.0, 1.0)) * 5.0, -0.5, 1.0);
    float x = deepen(d.r);
    x = clamp(x * (1.0 + 0.7 * lit) + 0.25 * max(lit, 0.0) * smoothstep(0.03, 0.3, x), 0.0, 1.0);
    vec3 col = mix(slate(x), tone(0.05 + x), 0.35 + 0.65 * moved);
    outColor = vec4(finish(col), 1.0);
}
