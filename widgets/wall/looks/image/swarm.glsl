//! look swarm
//! name "Swarm"
//! about "Nearly 200,000 particles, settling wherever the picture is bright."
//! sources feed mesh
//! needs image
//! scale 0.25
//! motion always
//! cost heavy
//! group points
//! param gather float 0.0 1.0 0.4 "Gather"
//! param trails float 0.0 1.0 0.4 "Trails"
//! param react  float 0.0 1.0 0.6 "Music"

// A 512 x 384 float texture has each particle's place and velocity; one pass a frame moves them.
// The picture's lightness pulls them up its slope, a curl-noise wind and drag act on them, and now
// and then one is born somewhere else. They are drawn as points into a half-size texture that fades
// (their trails), which the screen pass maps onto the accent's ramp. Music: a kick's ring throws
// them outward, and the wind rises with the loudness.

// How much of the trails' light is kept in a frame (perFrame: the same in seconds at any rate).
// What fades goes from 45 % to 7 % in equal ratios, so that a trail's length grows in even steps
// along the slider. A dot is as much dimmer as its trail is longer. Otherwise the swarm would be
// 6.5 times brighter at full, a wash of accent over the screen.
float trailKeep() { return perFrame(1.0 - 0.45 * pow(0.07 / 0.45, uP_trails)); }

#ifdef FRAGMENT
vec2 curl(vec2 p, float t) {
    float e = 0.05;
    float a = vnoise(p + vec2(0.0, e) + t), b = vnoise(p - vec2(0.0, e) + t);
    float c = vnoise(p + vec2(e, 0.0) + t), d = vnoise(p - vec2(e, 0.0) + t);
    return vec2(a - b, d - c) / (2.0 * e);
}
#endif

//! pass sim 512x384 float32 swap
void main() {
    vec2 id = floor(gl_FragCoord.xy);
    vec4 s = texelFetch(uPrev, ivec2(id), 0);
    vec2 p = s.xy, v = s.zw;
    float seed = h21(id * 1.37 + fract(uTime * 7.31) * 289.0);
    // A new texture is all zeros, so every particle is born at first. One lives for about a second
    // where the picture is bright, and for a few frames where it is dark. More are born in bright
    // parts; the others wait off the screen for their next try. So the swarm is as thick as the
    // clip is bright.
    float dark = 1.0 - srcLod(clamp(p, 0.0, 1.0), 1.0).a;
    bool reborn = (p == vec2(0.0) && v == vec2(0.0)) || seed > perFrame(0.985 - 0.2 * dark * dark)
        || p.x < -0.02 || p.x > 1.02 || p.y < -0.02 || p.y > 1.02;
    if (reborn) {
        p = h22(id + seed * 91.7);
        v = vec2(0.0);
        float want = 0.04 + 0.96 * pow(srcLod(p, 1.0).a, 2.0);
        // (one try a frame: at 30 frames a second it counts for two, or the swarm would be thinner)
        if (h21(id * 0.71 + seed * 13.3) < perFrame(1.0 - want)) p = vec2(-1.0);
    }
    float aspect = uScreen.x / uScreen.y;
    // Up the picture's slope, read from a soft mip so that a particle feels it from further away.
    vec2 t = vec2(0.012 / aspect, 0.012);
    float gx = srcLod(p + vec2(t.x, 0.0), 2.0).a - srcLod(p - vec2(t.x, 0.0), 2.0).a;
    float gy = srcLod(p + vec2(0.0, t.y), 2.0).a - srcLod(p - vec2(0.0, t.y), 2.0).a;
    float here = srcLod(p, 1.0).a;
    vec2 acc = vec2(gx / aspect, gy) * 0.06 * uP_gather * uP_gather;
    acc += curl(p * vec2(aspect, 1.0) * 3.0 + h21(id) * 0.3, uTime * 0.12) * vec2(1.0 / aspect, 1.0)
           * 0.0045 * (1.0 - 0.75 * here * uP_gather) * (1.0 + 2.5 * musicLevel(0.0, uP_react, 0.0));
    // A kick's ring pushes what it passes away from the centre.
    vec2 d = (p - 0.5) * vec2(aspect, 1.0);
    float r = length(d);
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        float x = (r - kk.x * 1.3) / 0.07;
        acc += normalize(d + 1e-5) * vec2(1.0 / aspect, 1.0) * kk.y * exp(-x * x - kk.x * 3.0) * 0.02;
    }
    float f = frames60();                                    // (v is a step of a 60th of a second)
    v = v * perFrame(0.9) + acc * 0.016 * f;
    p += v * f;
    outColor = vec4(p, v);
}

//! pass trail half swap float
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    float keep = trailKeep();
    outColor = vec4(texture(uPrev, uv).rgb * keep, 1.0);
}

//! pass dots =trail points 196608 blend=add
//! vertex
out float vA;
void main() {
    ivec2 id = ivec2(gl_VertexID % 512, gl_VertexID / 512);
    vec4 s = texelFetch(uPass_sim, id, 0);
    vec2 at = mix(uPanel.xy, uPanel.zw, s.xy);
    gl_Position = vec4(at * 2.0 - 1.0, 0.0, 1.0);
    gl_PointSize = 1.0;
    float sp = length(s.zw * vec2(uScreen.x / uScreen.y, 1.0));
    vA = 0.5 + smoothstep(0.0, 0.004, sp);
}
//! fragment
in float vA;
void main() { outColor = vec4(vec3(0.065 * vA * (1.0 - trailKeep()) / 0.214), 1.0); }

//! pass show screen
void main() {
    float x = texture(uPass_trail, vUV).r;
    float l = src(panelUV(vUV)).a;
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6) + (uN6 - uBg) * l * 0.6;
    float lit = 1.0 - exp(-x * 1.6);
    col = mix(col, accentRamp(0.16 + 0.72 * lit), smoothstep(0.0, 0.5, lit));
    outColor = vec4(finish(col), 1.0);
}
